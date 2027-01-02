"""Private, durable local Smear project snapshots; standard-library SQLite only."""
import contextlib
import json
import os
import pathlib
import sqlite3
import stat

MAX_SNAPSHOT_BYTES = 24 * 1024 * 1024
SCHEMA = 1
APP_ID = 0x534D4541  # SME A


class ProjectStore:
    def __init__(self, filename):
        self.path = pathlib.Path(filename).expanduser().absolute()
        parent = self.path.parent
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        mode = parent.lstat().st_mode
        if not stat.S_ISDIR(mode) or (os.name == "posix" and mode & 0o077):
            raise ValueError("Project database needs a private, non-symlink directory (0700).")
        if os.name == "posix" and parent.stat().st_uid != os.getuid():
            raise ValueError("Project directory must belong to the current user.")
        # O_EXCL makes initial creation exclusive. Never truncate an existing file.
        created = False
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(fd)
            created = True
        except FileExistsError:
            pass
        mode = self.path.lstat().st_mode
        if not stat.S_ISREG(mode) or (os.name == "posix" and (mode & 0o077 or self.path.stat().st_uid != os.getuid())):
            raise ValueError("Project database must be a private regular file (0600).")
        with self.transaction(write=created) as db:
            if created:
                db.execute(f"PRAGMA application_id={APP_ID}")
                db.execute("CREATE TABLE project (singleton INTEGER PRIMARY KEY CHECK(singleton=1), schema INTEGER NOT NULL, revision INTEGER NOT NULL CHECK(revision>=0), working TEXT, published TEXT)")
                db.execute("INSERT INTO project VALUES(1, 1, 0, NULL, NULL)")
            else:
                if db.execute("PRAGMA application_id").fetchone()[0] != APP_ID:
                    raise ValueError("Not a Smear project database; original retained.")
                self.read(db)

    @contextlib.contextmanager
    def transaction(self, *, write):
        db = sqlite3.connect(self.path.as_uri()+"?mode=rw", uri=True, timeout=10, isolation_level=None)
        try:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    @staticmethod
    def read(db):
        row = db.execute("SELECT schema, revision, working, published FROM project WHERE singleton=1").fetchone()
        if row is None or row[0] != SCHEMA or type(row[1]) is not int or row[1] < 0:
            raise ValueError("Invalid project store.")
        _, revision, working, public = row
        if (working is None) != (public is None):
            raise ValueError("Incomplete project snapshot.")
        if working is None:
            if revision != 0:
                raise ValueError("Missing saved project.")
            return None, None, revision
        if not isinstance(working, str) or not isinstance(public, str) or len(working.encode("utf-8")) + len(public.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Invalid stored snapshot.")
        working, public = json.loads(working), json.loads(public)
        if not isinstance(working, dict) or not isinstance(public, dict):
            raise ValueError("Invalid stored document.")
        if any(p.get("status") != "published" for p in public.get("pages", [])):
            raise ValueError("Stored public snapshot contains drafts.")
        return working, public, revision

    @staticmethod
    def write(db, *, expected, working, public, revision):
        if revision != expected + 1 or revision >= 2**63:
            raise ValueError("Invalid project revision.")
        data = [json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in (working, public)]
        if sum(len(x.encode("utf-8")) for x in data) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Saved project too large.")
        cur = db.execute("UPDATE project SET revision=?, working=?, published=? WHERE singleton=1 AND schema=? AND revision=?",
                         (revision, *data, SCHEMA, expected))
        if cur.rowcount != 1:
            raise ValueError("Project changed during save.")
