"""Web push (RFC 8030) with message encryption (RFC 8291) and VAPID (RFC 8292).

The key pair lives in <data>/push/vapid.pem, readable only by the owner. Subscriptions come
from the signed-in page and are sent only to the known push services below."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import struct
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .. import paths
from ..db import DB

# Browsers' push services. Anything else is refused, so a subscription cannot point Nightdesk
# at an arbitrary address.
PUSH_HOSTS = ("push.apple.com", "fcm.googleapis.com", "push.services.mozilla.com", "notify.windows.com")
SUBJECT = "mailto:nightdesk@example.com"   # VAPID contact; never the owner's address (kv push_subject overrides)
TIMEOUT = 15


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64u(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def _point(pub: ec.EllipticCurvePublicKey) -> bytes:
    return pub.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def encrypt(payload: bytes, p256dh: str, auth: str, *, as_key: ec.EllipticCurvePrivateKey | None = None,
            salt: bytes | None = None) -> bytes:
    """RFC 8291 aes128gcm, one record. `as_key` and `salt` are only passed by the tests."""
    ua_public = unb64u(p256dh)
    auth_secret = unb64u(auth)
    as_key = as_key or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    as_public = _point(as_key.public_key())
    shared = as_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + ua_public + as_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + struct.pack("!IB", 4096, len(as_public)) + as_public + body


def _vapid_path(data: Path) -> Path:
    return data / "push" / "vapid.pem"


def vapid_key(data: Path) -> ec.EllipticCurvePrivateKey:
    p = _vapid_path(data)
    if p.exists():
        return serialization.load_pem_private_key(p.read_bytes(), None)
    key = ec.generate_private_key(ec.SECP256R1())
    p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    return key


def public_key(data: Path) -> str:
    return b64u(_point(vapid_key(data).public_key()))


def _jwt(key: ec.EllipticCurvePrivateKey, aud: str, now: float, subject: str = SUBJECT) -> str:
    head = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
    claims = b64u(json.dumps({"aud": aud, "exp": int(now) + 12 * 3600, "sub": subject}, separators=(",", ":")).encode())
    r, s = decode_dss_signature(key.sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
    return f"{head}.{claims}.{b64u(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}"


def allowed_endpoint(endpoint: str) -> bool:
    u = urlparse(endpoint or "")
    host = (u.hostname or "").lower()
    return u.scheme == "https" and any(host == h or host.endswith("." + h) for h in PUSH_HOSTS)


def subscribe(db: DB, sub: dict, device: str) -> int:
    endpoint = str(sub.get("endpoint") or "")
    keys = sub.get("keys") or {}
    if not allowed_endpoint(endpoint):
        raise ValueError("That push address is not one of the browsers' push services.")
    try:
        if len(unb64u(keys["p256dh"])) != 65 or len(unb64u(keys["auth"])) != 16:
            raise ValueError
    except (KeyError, ValueError, TypeError):
        raise ValueError("The subscription's keys are not valid.")
    with db as conn:
        conn.execute("INSERT INTO push_subs(endpoint, p256dh, auth, device, created_at) VALUES (?,?,?,?,?)"
                     " ON CONFLICT(endpoint) DO UPDATE SET p256dh=excluded.p256dh, auth=excluded.auth,"
                     " device=excluded.device", (endpoint, keys["p256dh"], keys["auth"], device[:80], time.time()))
        return conn.execute("SELECT id FROM push_subs WHERE endpoint=?", (endpoint,)).fetchone()[0]


def unsubscribe(db: DB, *, sid: int | None = None, endpoint: str | None = None) -> None:
    with db as conn:
        if sid is not None:
            conn.execute("DELETE FROM push_subs WHERE id=?", (sid,))
        if endpoint:
            conn.execute("DELETE FROM push_subs WHERE endpoint=?", (endpoint,))


def devices(db: DB) -> list[dict]:
    return [{"id": r["id"], "device": r["device"], "created_at": r["created_at"], "last_ok": r["last_ok"],
             "last_error": r["last_error"], "service": urlparse(r["endpoint"]).hostname}
            for r in db.query("SELECT * FROM push_subs ORDER BY id")]


def post(endpoint: str, body: bytes, key, now: float, urgency: str = "high", subject: str = SUBJECT) -> int:
    if not allowed_endpoint(endpoint):
        raise urllib.error.URLError("not a push service")
    u = urlparse(endpoint)
    req = urllib.request.Request(endpoint, data=body, method="POST", headers={
        "TTL": "86400", "Urgency": urgency, "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
        "Authorization": f"vapid t={_jwt(key, f'{u.scheme}://{u.netloc}', now, subject)}, k={b64u(_point(key.public_key()))}"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


class WebPush:
    name = "web push"

    def configured(self, db: DB) -> bool:
        return bool(db.query("SELECT 1 FROM push_subs LIMIT 1"))

    def send(self, db: DB, title: str, body: str, link: str, *, tag: str = "nightdesk") -> tuple[int, str]:
        data = paths.data_dir()
        key = vapid_key(data)
        payload = json.dumps({"title": title, "body": body, "url": link, "tag": tag}).encode()
        sent, problems, now = 0, [], time.time()
        r = db.query("SELECT value FROM kv WHERE key='push_subject'")
        subject = r[0][0] if r and r[0][0] else SUBJECT
        for s in db.query("SELECT * FROM push_subs ORDER BY id"):
            try:
                status = post(s["endpoint"], encrypt(payload, s["p256dh"], s["auth"]), key, now, subject=subject)
            except (OSError, urllib.error.URLError) as e:
                status, err = None, str(getattr(e, "reason", e))
            with db as conn:
                if status in (200, 201, 202):
                    sent += 1
                    conn.execute("UPDATE push_subs SET last_ok=?, last_error=NULL WHERE id=?", (now, s["id"]))
                elif status in (404, 410):      # the browser dropped this subscription
                    conn.execute("DELETE FROM push_subs WHERE id=?", (s["id"],))
                    problems.append(f"{s['device']}: gone, removed")
                else:
                    msg = f"HTTP {status}" if status else err
                    conn.execute("UPDATE push_subs SET last_error=? WHERE id=?", (msg, s["id"]))
                    problems.append(f"{s['device']}: {msg}")
        return sent, "; ".join(problems)
