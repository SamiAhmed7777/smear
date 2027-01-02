"""Offline acceptance of the reference auth API. No real mail or accounts."""
import concurrent.futures
import copy
import hashlib
import json
import pathlib
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from auth import AuthError, AuthStore
from auth.store import GENERIC
try:
    from coincurve import PrivateKey
except ImportError:
    PrivateKey = None


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "auth.db"
        self.now = 1_700_000_000
        self.mail = []
        self.store = AuthStore(self.path,origin="https://site.example.invalid",mailer=lambda *args:self.mail.append(args),clock=lambda:self.now)
        self.store.bootstrap("owner@example.invalid")
    def tearDown(self):
        self.tmp.cleanup()
    def login(self):
        self.store.request_login("owner@example.invalid",peer="local-fixture")
        return self.store.consume_email(self.mail[-1][1],purpose="login")
    def test_generic_unknown_or_known_and_no_auto_registration(self):
        self.assertEqual(self.store.request_login("stranger@example.invalid",peer="x"),GENERIC)
        self.assertEqual(self.mail,[])
        self.assertEqual(self.store.request_login("owner@example.invalid",peer="y"),GENERIC)
        self.assertEqual(self.mail[-1][0],"owner@example.invalid")
        with self.assertRaises(AuthError): self.store.bootstrap("stranger@example.invalid")
    def test_login_expiry_replay_wrong_purpose_and_no_plaintext_storage(self):
        self.store.request_login("owner@example.invalid",peer="x")
        raw=self.mail[-1][1]
        with self.assertRaises(AuthError): self.store.consume_email(raw,purpose="recover")
        auth=self.store.consume_email(raw,purpose="login")
        self.assertTrue(self.store.authenticated(auth.token))
        self.assertNotIn(auth.token,repr(auth))
        with self.assertRaises(AuthError): self.store.consume_email(raw,purpose="login")
        self.assertNotIn(raw.encode(),self.path.read_bytes())
        self.assertNotIn(auth.token.encode(),self.path.read_bytes())
        self.store.request_login("owner@example.invalid",peer="x")
        self.now+=600
        with self.assertRaises(AuthError): self.store.consume_email(self.mail[-1][1],purpose="login")
        self.store.logout(auth.token)
        self.assertFalse(self.store.authenticated(auth.token))
    def test_atomic_concurrent_link_consumption(self):
        self.store.request_login("owner@example.invalid",peer="x")
        raw=self.mail[-1][1]
        def consume(_):
            try: return self.store.consume_email(raw,purpose="login")
            except AuthError: return None
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            seen=list(pool.map(consume,range(2)))
        self.assertEqual(sum(x is not None for x in seen),1)
    def test_rate_limit_survives_reopen(self):
        for _ in range(4): self.assertEqual(self.store.request_login("owner@example.invalid",peer="x"),GENERIC)
        self.assertEqual(len(self.mail),3)
        other=AuthStore(self.path,origin=self.store.origin,mailer=lambda *args:self.mail.append(args),clock=lambda:self.now)
        self.assertEqual(other.request_login("owner@example.invalid",peer="y"),GENERIC)
        self.assertEqual(len(self.mail),3)
        self.now+=60
        other.request_login("owner@example.invalid",peer="y")
        self.assertEqual(len(self.mail),4)
    def test_recovery_requires_offline_code_and_new_email_possession(self):
        auth=self.login(); codes=self.store.recovery_codes(auth.token)
        self.assertEqual(len(codes),8)
        self.assertEqual(len(set(codes)),8)
        for raw in codes: self.assertNotIn(raw.encode(),self.path.read_bytes())
        before=len(self.mail)
        self.assertEqual(self.store.request_recovery("owner@example.invalid","new@example.invalid","bad",peer="x"),GENERIC)
        self.assertEqual(len(self.mail),before)
        self.store.request_recovery("owner@example.invalid","new@example.invalid",codes[0],peer="x")
        raw=self.mail[-1][1]
        self.assertTrue(self.store.authenticated(auth.token))
        self.assertEqual(self.mail[-1][0],"new@example.invalid")
        before=len(self.mail)
        self.store.request_recovery("owner@example.invalid","other@example.invalid",codes[0],peer="x")
        self.assertEqual(len(self.mail),before)
        with self.assertRaises(AuthError): self.store.consume_email(raw,purpose="login")
        replacement=self.store.consume_email(raw,purpose="recover")
        self.assertTrue(self.store.authenticated(replacement.token))
        self.assertFalse(self.store.authenticated(auth.token))
        with self.assertRaises(AuthError): self.store.consume_email(raw,purpose="recover")
        self.now+=60
        self.store.request_recovery("new@example.invalid","other@example.invalid",codes[1],peer="x")
        self.assertEqual(len(self.mail),before)
    def test_no_recovery_before_email_is_verified_and_recent_login_required(self):
        with self.assertRaises(AuthError): self.store.recovery_codes("invalid")
        auth=self.login(); codes=self.store.recovery_codes(auth.token)
        self.assertEqual(len(codes),8)
        self.now+=301
        with self.assertRaises(AuthError): self.store.recovery_codes(auth.token)
        with self.assertRaises(AuthError): self.store.request_email_change(auth.token,"new@example.invalid",peer="x")
    def test_email_change_requires_new_email_confirmation_and_live_initiating_session(self):
        auth=self.login(); self.store.request_email_change(auth.token,"new@example.invalid",peer="x")
        raw=self.mail[-1][1]
        self.store.logout(auth.token)
        with self.assertRaises(AuthError): self.store.consume_email(raw,purpose="change")
        auth=self.login(); self.store.request_email_change(auth.token,"new@example.invalid",peer="x")
        replacement=self.store.consume_email(self.mail[-1][1],purpose="change")
        self.assertTrue(self.store.authenticated(replacement.token))
        self.assertFalse(self.store.authenticated(auth.token))
    def test_site_origin_and_private_file(self):
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
        with self.assertRaises(ValueError): AuthStore(self.path,origin="https://other.example.invalid",mailer=lambda *a:None)
    @unittest.skipIf(PrivateKey is None,"coincurve optional verifier unavailable")
    def test_nostr_link_login_challenge_binding_replay_and_revocation(self):
        key=PrivateKey(); unknown=PrivateKey(); auth=self.login()
        def event(ch,key=key,now=None,url=None,method="POST",payload=None):
            e={"pubkey":key.public_key_xonly.format().hex(),"created_at":self.now if now is None else now,"kind":27235,"content":"","tags":[["u",url or ch["url"]],["method",method],["payload",payload or ch["payload"]]]}
            digest=hashlib.sha256(json.dumps([0,e["pubkey"],e["created_at"],e["kind"],e["tags"],e["content"]],separators=(",",":"),ensure_ascii=False).encode()).digest()
            e["id"]=digest.hex(); e["sig"]=key.sign_schnorr(digest).hex(); return e
        unlinked=self.store.issue_nostr_challenge(peer="early")
        with self.assertRaises(AuthError): self.store.consume_nostr(unlinked["challenge"],event(unlinked),purpose="nostr")
        link=self.store.issue_nostr_challenge(peer="link",session=auth.token)
        with self.assertRaises(AuthError): self.store.consume_nostr(link["challenge"],event(link,url="https://bad.example.invalid/auth/nostr/link"),purpose="link",session=auth.token)
        with self.assertRaises(AuthError): self.store.consume_nostr(link["challenge"],event(link,method="GET"),purpose="link",session=auth.token)
        with self.assertRaises(AuthError): self.store.consume_nostr(link["challenge"],event(link,payload="a"*64),purpose="link",session=auth.token)
        with self.assertRaises(AuthError): self.store.consume_nostr(link["challenge"],event(link,now=self.now-61),purpose="link",session=auth.token)
        tampered=event(link); tampered["sig"]="0"*128
        with self.assertRaises(AuthError): self.store.consume_nostr(link["challenge"],tampered,purpose="link",session=auth.token)
        fresh=self.store.consume_nostr(link["challenge"],event(link),purpose="link",session=auth.token)
        self.assertTrue(self.store.authenticated(fresh.token))
        self.assertFalse(self.store.authenticated(auth.token))
        ch=self.store.issue_nostr_challenge(peer="login")
        with self.assertRaises(AuthError): self.store.consume_nostr(ch["challenge"],event(ch,unknown),purpose="nostr")
        proof=event(ch)
        nostr=self.store.consume_nostr(ch["challenge"],proof,purpose="nostr")
        self.assertTrue(self.store.authenticated(nostr.token))
        with self.assertRaises(AuthError): self.store.consume_nostr(ch["challenge"],proof,purpose="nostr")
        with self.assertRaises(AuthError): self.store.recovery_codes(nostr.token)
        # Offline code recovery clears the previous Nostr link and all sessions.
        codes=self.store.recovery_codes(fresh.token)
        self.store.request_recovery("owner@example.invalid","new@example.invalid",codes[0],peer="recover")
        self.store.consume_email(self.mail[-1][1],purpose="recover")
        self.assertFalse(self.store.authenticated(nostr.token))
        ch=self.store.issue_nostr_challenge(peer="second-login")
        with self.assertRaises(AuthError): self.store.consume_nostr(ch["challenge"],event(ch),purpose="nostr")
    @unittest.skipIf(PrivateKey is None,"coincurve optional verifier unavailable")
    def test_nostr_link_requires_same_session_and_unexpired_challenge(self):
        a=self.login(); b=self.login(); key=PrivateKey()
        def sign(ch):
            e={"pubkey":key.public_key_xonly.format().hex(),"created_at":self.now,"kind":27235,"content":"","tags":[["u",ch["url"]],["method","POST"],["payload",ch["payload"]]]}
            digest=hashlib.sha256(json.dumps([0,e["pubkey"],e["created_at"],e["kind"],e["tags"],e["content"]],separators=(",",":"),ensure_ascii=False).encode()).digest()
            e["id"]=digest.hex(); e["sig"]=key.sign_schnorr(digest).hex(); return e
        ch=self.store.issue_nostr_challenge(peer="link",session=a.token)
        with self.assertRaises(AuthError): self.store.consume_nostr(ch["challenge"],sign(ch),purpose="link",session=b.token)
        self.now+=120
        with self.assertRaises(AuthError): self.store.consume_nostr(ch["challenge"],sign(ch),purpose="link",session=a.token)
        ch=self.store.issue_nostr_challenge(peer="link",session=a.token)
        linked=self.store.consume_nostr(ch["challenge"],sign(ch),purpose="link",session=a.token)
        self.assertEqual(linked.expires_at,a.expires_at)
        self.now+=181
        with self.assertRaises(AuthError): self.store.recovery_codes(linked.token)

    def test_nostr_fails_closed_without_crypto(self):
        from auth.nostr import verify_event
        if PrivateKey is None:
            self.assertIsNone(verify_event({},url="https://site.example.invalid",challenge=b"x",now=self.now))
            return
        key=PrivateKey(); raw=b"test"
        e={"pubkey":key.public_key_xonly.format().hex(),"created_at":self.now,"kind":27235,"content":"","tags":[["u","https://site.example.invalid"],["method","POST"],["payload",hashlib.sha256(raw).hexdigest()]]}
        digest=hashlib.sha256(json.dumps([0,e["pubkey"],self.now,27235,e["tags"],""],separators=(",",":")).encode()).digest()
        e.update(id=digest.hex(),sig=key.sign_schnorr(digest).hex())
        with patch.dict("sys.modules",{"coincurve":None}):
            self.assertIsNone(verify_event(e,url="https://site.example.invalid",challenge=raw,now=self.now))

if __name__=="__main__": unittest.main()
