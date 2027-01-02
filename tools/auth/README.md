# Smear owner access — offline Python reference module

This is a **separate local reference**, not an Internet-facing login service,
production security certification, or replacement for Studio's loopback-only
origin/token check. It remains outside exported static websites. Native Blood
integration is still a future acceptance step. Mail is injected as a queue
callback; there is no SMTP setup, DNS, account provisioning service or delivery.

## Policy and flows

* A trusted operator provisions exactly one owner email per site using `bootstrap`;
  the first email magic link verifies possession. No public signup, usernames,
  password database, or account search. Email addresses are conservatively
  ASCII-validated; local-part case is preserved. Each site uses a separate
  private database tied to its configured canonical HTTPS origin. The login path
  can be public without relying on obscurity.
* `request_login` returns a generic message for eligible, unknown, malformed and
  throttled addresses. Existing eligible owner requests enqueue an opaque
  256-bit one-use secret expiring in ten minutes. Only its SHA-256 digest is
  stored. An actual HTTP integration must use a generic fixed response and
  queue mail asynchronously (including dummy work for non-eligible requests);
  this API's equal text alone does not prove timing indistinguishability.
* `consume_email` is for an explicit **POST** confirmation only, with the
  matching purpose. A GET/link preview or email scanner must never consume it.
  The reference atomically consumes each secret and creates an opaque,
  server-side session with a twelve-hour absolute expiry; `logout` invalidates
  the token. The token is excluded from the session object's repr.
* A recent verified email session (five minutes) may generate eight randomly
  generated, high-entropy one-use offline recovery codes. The user saves those
  privately when displayed, never on a public site or in email. Rotation
  invalidates old codes and pending recovery offers. Recovery requires the
  existing owner email, a valid offline code, and successful **new email**
  verification. The offline code is consumed at initiation even if delivery
  fails, so users should keep the spare codes. Successful recovery revokes all
  sessions, pending tokens, linked Nostr and remaining offline codes; the owner
  should generate fresh codes after signing in. There is no support override,
  secret question, unverified email replacement or self-registration backdoor.
* A fresh email or linked Nostr session may request a new email, bound to that
  live initiating session. Confirmation at the new email revokes previous
  sessions, pending challenges and offline codes. This retains the verified
  Nostr link; offline-code recovery clears it. A fresh email session alone may
  *link* a Nostr public key, only with actual signature proof. Linking rotates
  existing sessions and recovery codes. Generate replacement codes afterwards.
* Optional Nostr login uses a strict subset of [NIP-98 HTTP Auth](https://github.com/nostr-protocol/nips/blob/master/98.md)
  and [NIP-01 event serialization](https://github.com/nostr-protocol/nips/blob/master/01.md).
  The signed event is ephemeral and never published to a relay. The exact
  configured HTTPS URL, POST method, and SHA-256 of the random, exact challenge
  body are mandatory tags. Challenge expires in two minutes; event timestamps
  must be within the permitted freshness window. The server verifies the
  derived event ID and actual BIP-340 signature via `coincurve`/libsecp256k1,
  never implements curve arithmetic and never handles a Nostr private key. If
  the verifier is unavailable, Nostr fails closed; email remains usable.
  Challenges are purpose-bound; linking is bound to its initiating session.
  No key is automatically trusted or linked just from a supplied pubkey.

## Test locally

From repository root, Python 3.12+ and no additional dependencies are needed
for email/session/recovery tests. Nostr tests use the optional pinned verifier:

```sh
python3 -m venv .venv-auth
. .venv-auth/bin/activate
python -m pip install -r tools/auth/requirements-nostr.txt
python -m unittest discover -s tools -p test_auth.py -v
```

Tests use synthetic `.invalid` addresses and a fake delivery queue. Nostr key
pairs are ephemeral test fixtures; signatures are actually verified with
libsecp256k1 on the optional path. No real email, user credentials, or relays.

## Before any hosted integration

* Require HTTPS, fixed explicit origin, a trusted proxy boundary, generic
  rate-limited responses and an asynchronous bounded mail queue; throttle both
  token issuance and all confirmation/proof endpoints by trusted source and
  aggregate capacity. The module includes persistent issuance rate limits, not
  an Internet-wide abuse/prevention service. Test timing, scanner/prefetch,
  delivery, replay, throttling, TLS and multiple workers before opening routes.
* Keep DB, journals and backups outside public site root, with owner-only
  permissions/ACLs. Use a private directory owned by the runtime and a verified
  backup/recovery process. Secrets must not appear in URLs sent as ordinary HTTP
  query strings, analytics, logs or browser history; a fragment + explicit
  confirmation page can submit a token in POST body. Use no-referrer and no
  external assets on auth pages. Link generation must use trusted configured
  origin, never user-provided Host or redirect URL.
* Set session cookies with `Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/`, no
  `Domain`, preferably `__Host-` prefix; enforce origin-based and token-based
  CSRF defenses on state changes, do not accept query-string session tokens,
  rotate cookies on authentication, and apply the session check to every admin
  operation. Protect all admin routes, not merely their navigation link.
* Verify that signed Nostr events bind the actual exact HTTP body and route;
  adapt browser-extension/hardware/remote signing through documented signer
  interfaces, never by exporting a private key. Require transport request and
  header size limits before JSON/base64 parsing or cryptographic verification.
* Provision/change email only via a secure administrative ceremony with tested
  delivery, review dependency pins/hashes and perform independent security
  review plus actual UI/HTTP end-to-end acceptance. Keep the preview local;
  these tests do not justify deployment or production security claims.
