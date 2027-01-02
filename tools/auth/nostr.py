"""Strict challenge-bound NIP-98 subset; signature checking uses libsecp256k1."""
import hashlib
import hmac
import json
import re

HEX32 = re.compile(r"[0-9a-f]{64}\Z")
HEX64 = re.compile(r"[0-9a-f]{128}\Z")


def verify_event(event, *, url, challenge, now):
    """Return proven x-only public key or None. Never handles a private key.

    The HTTP adapter must pass the actual exact challenge request-body bytes;
    Smear intentionally requires NIP-98's optional payload tag for this flow.
    No relay or network access. Fail closed if the optional verifier is absent.
    """
    if not isinstance(event, dict) or set(event) != {"id", "pubkey", "created_at", "kind", "tags", "content", "sig"}:
        return None
    if type(event["created_at"]) is not int or not now - 60 <= event["created_at"] <= now + 5:
        return None
    if type(event["kind"]) is not int or event["kind"] != 27235 or event["content"] != "":
        return None
    if not all(isinstance(event[x], str) for x in ("id", "pubkey", "sig")):
        return None
    if not HEX32.fullmatch(event["id"]) or not HEX32.fullmatch(event["pubkey"]) or not HEX64.fullmatch(event["sig"]):
        return None
    expected = {"u": url, "method": "POST", "payload": hashlib.sha256(challenge).hexdigest()}
    tags = event["tags"]
    if not isinstance(tags, list) or len(tags) != 3 or any(not isinstance(t, list) or len(t) != 2 or not all(isinstance(x, str) for x in t) for t in tags):
        return None
    if len({t[0] for t in tags}) != 3 or dict(tags) != expected:
        return None
    try:
        data = [0, event["pubkey"], event["created_at"], event["kind"], tags, event["content"]]
        digest = hashlib.sha256(json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).digest()
        if not hmac.compare_digest(digest.hex(), event["id"]):
            return None
        from coincurve import PublicKeyXOnly
        key = PublicKeyXOnly(bytes.fromhex(event["pubkey"]))
        if key.verify(bytes.fromhex(event["sig"]), digest):
            return event["pubkey"]
    except (ImportError, ValueError, TypeError, UnicodeError):
        return None
    return None
