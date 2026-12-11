"""Login. One owner, one passphrase, stored only as a scrypt hash."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .db import DB

SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1, "dklen": 32}
SCRYPT_MAXMEM = 128 * 1024 * 1024
MIN_LENGTH = 10
SESSION_DAYS = 30
COOKIE = "nightdesk"
MAX_FAILURES = 5
WINDOW_SECONDS = 300


def auth_file(config: Path) -> Path:
    return config / "auth.json"


def _hash(passphrase: str, salt: bytes, params: dict) -> bytes:
    return hashlib.scrypt(passphrase.encode(), salt=salt, maxmem=SCRYPT_MAXMEM, **params)


def set_passphrase(config: Path, passphrase: str):
    if len(passphrase) < MIN_LENGTH:
        raise ValueError(f"use at least {MIN_LENGTH} characters")
    salt = secrets.token_bytes(16)
    record = {"v": 1, "salt": salt.hex(), "hash": _hash(passphrase, salt, SCRYPT).hex(), "params": SCRYPT}
    path = auth_file(config)
    tmp = path.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(record, f)
    os.replace(tmp, path)


def is_configured(config: Path) -> bool:
    return auth_file(config).is_file()


def verify(config: Path, passphrase: str) -> bool:
    try:
        with open(auth_file(config)) as f:
            rec = json.load(f)
        want = bytes.fromhex(rec["hash"])
        got = _hash(passphrase, bytes.fromhex(rec["salt"]), rec["params"])
    except (OSError, ValueError, KeyError):
        return False
    return hmac.compare_digest(want, got)


class Limiter:
    """Slow down guessing. One owner, so the count is global, not per address."""

    def __init__(self, clock=time.monotonic):
        self.failures: list[float] = []
        self.clock = clock

    def blocked(self) -> bool:
        cutoff = self.clock() - WINDOW_SECONDS
        self.failures = [t for t in self.failures if t > cutoff]
        return len(self.failures) >= MAX_FAILURES

    def fail(self):
        self.failures.append(self.clock())

    def forgive(self):
        """The attempt just counted was right."""
        if self.failures:
            self.failures.pop()


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def create_session(db: DB, label: str | None = None) -> str:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    with db as conn:
        conn.execute("DELETE FROM web_sessions WHERE expires_at < ?", (_iso(now),))
        conn.execute("INSERT INTO web_sessions(token_hash, created_at, expires_at, label) VALUES (?,?,?,?)",
                     (_digest(token), _iso(now), _iso(now + timedelta(days=SESSION_DAYS)), (label or "")[:200]))
    return token


def check_session(db: DB, token: str | None) -> bool:
    if not token:
        return False
    rows = db.query("SELECT expires_at FROM web_sessions WHERE token_hash=?", (_digest(token),))
    return bool(rows) and rows[0]["expires_at"] > _iso(datetime.now(timezone.utc))


def end_session(db: DB, token: str | None):
    if token:
        with db as conn:
            conn.execute("DELETE FROM web_sessions WHERE token_hash=?", (_digest(token),))


def end_all_sessions(db: DB):
    with db as conn:
        conn.execute("DELETE FROM web_sessions")
