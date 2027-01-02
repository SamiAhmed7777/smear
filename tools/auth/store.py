"""Transactional, per-site owner authentication state. No HTTP or mail transport.

All public methods except bootstrap are safe to call from the trusted adapter;
callers provide a trustworthy peer bucket, never an untrusted forwarded header.
The hosting adapter owns cookies, TLS, CSRF and HTTP response equalization.
"""
import contextlib
import dataclasses
import hashlib
import hmac
import os
import pathlib
import re
import secrets
import sqlite3
import stat
import time
from typing import Protocol
from urllib.parse import urlsplit

from .nostr import verify_event

TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_\x60{|}~-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\Z")
MAIL_TTL = 600
CHALLENGE_TTL = 120
SESSION_TTL = 43200
FRESH_TTL = 300
GENERIC = "If the address or recovery details are eligible, a sign-in link will be sent."


class AuthError(Exception):
    """Public adapter maps to a generic auth failure; no identifiers included."""


class Mailer(Protocol):
    def __call__(self, recipient: str, token: str, purpose: str) -> None:
        """Queue only; asynchronous sending is mandatory for public HTTP use."""


@dataclasses.dataclass(frozen=True)
class AuthSession:
    token: str = dataclasses.field(repr=False)
    expires_at: int


def _new_secret():
    return secrets.token_urlsafe(32)


def _digest(raw):
    if not isinstance(raw, str) or not TOKEN.fullmatch(raw):
        return None
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _email(raw):
    # Conservative ASCII syntax. The local part is deliberately not case-folded.
    if not isinstance(raw, str) or len(raw) > 254 or not EMAIL.fullmatch(raw):
        return None
    local, host = raw.rsplit("@", 1)
    if local.startswith(".") or local.endswith(".") or ".." in local:
        return None
    if any(not part or len(part) > 63 or part[0] == "-" or part[-1] == "-" for part in host.split(".")):
        return None
    return local + "@" + host.lower()


class AuthStore:
    def __init__(self, path, *, origin, mailer: Mailer, clock=time.time):
        # Origin is deployment configuration, not inferred from Host headers.
        parsed = urlsplit(origin)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment or parsed.netloc != parsed.hostname:
            raise ValueError("configure a bare HTTPS origin")
        self.origin = origin
        self.path = pathlib.Path(path).absolute()
        self.mailer = mailer
        self.clock = clock
        # Refuse symlinks and world/group-readable Unix DBs. Hosting must also
        # protect directory, journals, backups and Windows ACLs.
        try:
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
        mode = self.path.lstat().st_mode
        if not stat.S_ISREG(mode) or (os.name == 'posix' and mode & 0o077):
            raise ValueError("auth database must be a private regular file")
        with self._tx() as db:
            db.execute("CREATE TABLE IF NOT EXISTS config(origin TEXT NOT NULL UNIQUE)")
            row = db.execute("SELECT origin FROM config").fetchone()
            if row and row[0] != origin:
                raise ValueError("database belongs to another site")
            if not row:
                db.execute("INSERT INTO config VALUES (?)", (origin,))
            db.execute("CREATE TABLE IF NOT EXISTS owner(singleton INTEGER PRIMARY KEY CHECK(singleton=1), email TEXT NOT NULL, verified INTEGER NOT NULL, epoch INTEGER NOT NULL, nostr TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS mail_tokens(hash TEXT PRIMARY KEY, purpose TEXT NOT NULL, target TEXT NOT NULL, expires INTEGER NOT NULL, epoch INTEGER NOT NULL, bound_session TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY, issued INTEGER NOT NULL, expires INTEGER NOT NULL, epoch INTEGER NOT NULL, method TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS recovery(hash TEXT PRIMARY KEY, epoch INTEGER NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS challenges(hash TEXT PRIMARY KEY, purpose TEXT NOT NULL, expires INTEGER NOT NULL, epoch INTEGER NOT NULL, session_hash TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS rate(scope TEXT NOT NULL, bucket TEXT NOT NULL, window INTEGER NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(scope,bucket,window))")

    @contextlib.contextmanager
    def _tx(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def _now(self):
        return int(self.clock())

    def _owner(self, db):
        return db.execute("SELECT * FROM owner WHERE singleton=1").fetchone()

    def bootstrap(self, email):
        """Offline owner provisioning, never expose this method to HTTP."""
        address = _email(email)
        if address is None:
            raise ValueError("invalid configured email")
        with self._tx() as db:
            if self._owner(db):
                raise AuthError("owner already configured")
            db.execute("INSERT INTO owner VALUES(1, ?, 0, 0, NULL)", (address,))

    def _clean(self, db, now):
        for table in ("mail_tokens", "sessions", "challenges"):
            db.execute(f"DELETE FROM {table} WHERE expires<=?", (now,))
        db.execute("DELETE FROM rate WHERE window<?", (now // 60 - 2,))

    def _rate(self, db, scope, peer, address, now):
        # Persist even refusals. Global first bounds distinct client/address rows.
        # Transport must use actual peer / trusted proxy context, not a request field.
        if not isinstance(peer, str) or not peer or len(peer) > 128:
            return False
        buckets = [("global", 60), ("peer:" + peer, 10), ("address:" + (address or "invalid"), 3)]
        for bucket, limit in buckets:
            key = hashlib.sha256(bucket.encode()).hexdigest()
            win = now // 60
            db.execute("INSERT INTO rate VALUES(?,?,?,1) ON CONFLICT(scope,bucket,window) DO UPDATE SET count=count+1", (scope,key,win))
            n = db.execute("SELECT count FROM rate WHERE scope=? AND bucket=? AND window=?", (scope,key,win)).fetchone()[0]
            if n > limit:
                return False
        return True

    def _mail_token(self, db, purpose, target, epoch, now, bound_session=None):
        token = _new_secret()
        db.execute("INSERT INTO mail_tokens VALUES(?,?,?,?,?,?)", (_digest(token),purpose,target,now+MAIL_TTL,epoch,bound_session))
        return token

    def _queue(self, address, token, purpose):
        if token is not None:
            # Never log exceptions/tokens, recipient or delivery status. Public
            # adapter should enqueue off request path to avoid timing disclosure.
            try:
                self.mailer(address, token, purpose)
            except Exception:
                pass
        return GENERIC

    def request_login(self, email, *, peer):
        address = _email(email)
        token = None
        with self._tx() as db:
            now = self._now(); self._clean(db, now)
            allowed = self._rate(db, "login", peer, address, now)
            owner = self._owner(db)
            if allowed and address is not None and owner and hmac.compare_digest(address, owner["email"]):
                token = self._mail_token(db, "login", address, owner["epoch"], now)
        return self._queue(address, token, "login")

    def _session(self, db, owner, method, now, *, issued=None, expires=None):
        raw = _new_secret()
        issued = now if issued is None else issued
        expires = now + SESSION_TTL if expires is None else expires
        db.execute("INSERT INTO sessions VALUES(?,?,?,?,?)", (_digest(raw),issued,expires,owner["epoch"],method))
        return AuthSession(raw,expires)

    def _session_row(self, db, raw, now):
        digest = _digest(raw)
        if not digest:
            return None
        return db.execute("SELECT s.* FROM sessions s JOIN owner o ON s.epoch=o.epoch WHERE s.hash=? AND s.expires>? AND o.verified=1", (digest,now)).fetchone()

    def authenticated(self, session):
        with self._tx() as db:
            return bool(self._session_row(db,session,self._now()))

    def logout(self, session):
        with self._tx() as db:
            db.execute("DELETE FROM sessions WHERE hash=?", (_digest(session),))

    def _fresh(self, db, session, now, *, email_only=False):
        row = self._session_row(db,session,now)
        if not row or not 0 <= now-row["issued"] <= FRESH_TTL or email_only and row["method"] != "email":
            raise AuthError("fresh authentication required")
        return row

    def _revoke(self, db, owner, *, email=None, clear_nostr=False):
        db.execute("UPDATE owner SET email=?, epoch=epoch+1, verified=1, nostr=? WHERE singleton=1", (email or owner["email"], None if clear_nostr else owner["nostr"]))
        for table in ("mail_tokens","sessions","recovery","challenges"):
            db.execute(f"DELETE FROM {table}")
        return self._owner(db)

    def consume_email(self, token, *, purpose):
        """Only explicit POST confirmation should call this; GET never consumes."""
        digest = _digest(token)
        if not digest or purpose not in {"login", "recover", "change"}:
            raise AuthError("authentication failed")
        with self._tx() as db:
            now = self._now(); self._clean(db,now)
            owner = self._owner(db)
            row = db.execute("SELECT * FROM mail_tokens WHERE hash=? AND expires>? AND purpose=?",(digest,now,purpose)).fetchone()
            if not row or not owner or row["epoch"] != owner["epoch"]:
                raise AuthError("authentication failed")
            if purpose == "login" and row["target"] != owner["email"]:
                raise AuthError("authentication failed")
            if purpose == "change" and not db.execute("SELECT 1 FROM sessions WHERE hash=? AND epoch=? AND expires>?",(row["bound_session"],owner["epoch"],now)).fetchone():
                raise AuthError("authentication failed")
            db.execute("DELETE FROM mail_tokens WHERE hash=?",(digest,))
            if purpose in ("recover","change"):
                owner = self._revoke(db,owner,email=row["target"],clear_nostr=purpose=="recover")
            else:
                db.execute("UPDATE owner SET verified=1 WHERE singleton=1")
                owner = self._owner(db)
            return self._session(db,owner,"email",now)

    def recovery_codes(self, session):
        """Return eight one-use 256-bit offline codes, rotate old set atomically."""
        with self._tx() as db:
            now = self._now(); self._fresh(db,session,now,email_only=True)
            owner = self._owner(db)
            db.execute("DELETE FROM recovery")
            codes = [_new_secret() for _ in range(8)]
            db.executemany("INSERT INTO recovery VALUES(?,?)", [(_digest(c),owner["epoch"]) for c in codes])
            # Cancel prior pending recovery attempts on rotation.
            db.execute("DELETE FROM mail_tokens WHERE purpose='recover'")
            return codes

    def request_recovery(self, old_email, new_email, code, *, peer):
        old, new, digest = _email(old_email), _email(new_email), _digest(code)
        token = None
        with self._tx() as db:
            now = self._now(); self._clean(db,now)
            allowed = self._rate(db,"recover",peer,old,now)
            owner = self._owner(db)
            if allowed and owner and owner["verified"] and old and new and old != new and old == owner["email"] and digest:
                changed = db.execute("DELETE FROM recovery WHERE hash=? AND epoch=?", (digest,owner["epoch"])).rowcount
                if changed == 1:
                    # Reserve/consume code now, not at email completion: prevents parallel use.
                    token = self._mail_token(db,"recover",new,owner["epoch"],now)
        return self._queue(new,token,"recover")

    def request_email_change(self, session, new_email, *, peer):
        new = _email(new_email); token = None
        with self._tx() as db:
            now = self._now(); self._clean(db,now)
            self._fresh(db,session,now)
            owner = self._owner(db)
            if self._rate(db,"change",peer,new,now) and new and new != owner["email"]:
                token = self._mail_token(db,"change",new,owner["epoch"],now,_digest(session))
        return self._queue(new,token,"change")

    def issue_nostr_challenge(self, *, peer, session=None):
        """Login or link challenge; linking requires recent verified email login."""
        purpose = "link" if session is not None else "nostr"
        with self._tx() as db:
            now = self._now(); self._clean(db,now)
            if not self._rate(db,"challenge",peer,peer,now):
                raise AuthError("authentication failed")
            owner = self._owner(db)
            if purpose == "link":
                self._fresh(db,session,now,email_only=True)
            raw = _new_secret()
            db.execute("INSERT INTO challenges VALUES(?,?,?,?,?)", (_digest(raw),purpose,now+CHALLENGE_TTL,owner["epoch"] if owner else -1,_digest(session)))
            url = self.origin + "/auth/nostr/" + purpose
            return {"challenge":raw,"url":url,"method":"POST","payload":hashlib.sha256(raw.encode("ascii")).hexdigest(),"expires_at":now+CHALLENGE_TTL}

    def consume_nostr(self, challenge, event, *, purpose, session=None):
        digest = _digest(challenge)
        if not digest or purpose not in {"nostr","link"}:
            raise AuthError("authentication failed")
        now = self._now()
        proven = verify_event(event,url=self.origin+"/auth/nostr/"+purpose,challenge=challenge.encode("ascii"),now=now)
        if proven is None:
            raise AuthError("authentication failed")
        with self._tx() as db:
            now = self._now(); self._clean(db,now)
            row = db.execute("SELECT * FROM challenges WHERE hash=? AND purpose=? AND expires>?",(digest,purpose,now)).fetchone()
            owner = self._owner(db)
            if not row or not owner or not owner["verified"] or row["epoch"] != owner["epoch"]:
                raise AuthError("authentication failed")
            if purpose == "link":
                initiating = self._fresh(db,session,now,email_only=True)
                if row["session_hash"] != _digest(session):
                    raise AuthError("authentication failed")
                db.execute("DELETE FROM challenges WHERE hash=?",(digest,))
                # Rotating a linked identity also revokes other sessions and pending flows.
                db.execute("UPDATE owner SET nostr=? WHERE singleton=1",(proven,))
                owner = self._revoke(db,self._owner(db))
                return self._session(db,owner,"email",now,issued=initiating["issued"],expires=initiating["expires"])
            if owner["nostr"] is None or not hmac.compare_digest(owner["nostr"],proven):
                raise AuthError("authentication failed")
            db.execute("DELETE FROM challenges WHERE hash=?",(digest,))
            return self._session(db,owner,"nostr",now)
