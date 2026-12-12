"""Pictures a session shows the owner: `nd show FILE` puts one in its Interact conversation.

Only PNG and JPEG, decided by the bytes, never the file name. Stored once under <data>/shown/,
named by the SHA-256 of the bytes. The page asks for a picture by its row number only: the
file name is built from the hash and kind this module wrote, so nothing a request carries ever
becomes a path. Served only behind the sign-in gate, with its exact type and nosniff.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from .db import DB

MAX_BYTES = 10 * 1024 * 1024
KEEP_DAYS = 30
TYPES = {"png": "image/png", "jpeg": "image/jpeg"}
HASH = re.compile(r"^[0-9a-f]{64}$")
PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8\xff"


class NotAPicture(ValueError):
    pass


def kind_of(data: bytes) -> str:
    """'png' or 'jpeg' from the bytes themselves; anything else is refused."""
    if data.startswith(PNG) and data[12:16] == b"IHDR":
        return "png"
    if data.startswith(JPEG) and len(data) > 4:
        return "jpeg"
    raise NotAPicture("Only PNG and JPEG pictures can be shown.")


def _folder(data_dir: Path) -> Path:
    f = Path(data_dir) / "shown"
    f.mkdir(mode=0o700, exist_ok=True)
    return f


def _file(data_dir: Path, digest: str, kind: str) -> Path:
    if not HASH.match(digest) or kind not in TYPES:
        raise ValueError("not a stored picture")
    return Path(data_dir) / "shown" / f"{digest}.{'png' if kind == 'png' else 'jpg'}"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def save(db: DB, data_dir: Path, session_id: str, data: bytes, caption: str = "") -> int:
    if not data:
        raise NotAPicture("That file is empty.")
    if len(data) > MAX_BYTES:
        raise NotAPicture(f"That picture is over {MAX_BYTES // (1024 * 1024)} MB.")
    kind = kind_of(data)
    digest = hashlib.sha256(data).hexdigest()
    _folder(data_dir)
    path = _file(data_dir, digest, kind)
    if not path.exists():
        tmp = path.with_suffix(path.suffix + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    else:
        os.utime(path)
    caption = re.sub(r"\s+", " ", caption or "").strip()[:300]
    with db.lock:
        cur = db.conn.execute("INSERT INTO shown(session_id, hash, kind, caption, ts) VALUES (?,?,?,?,?)",
                              (session_id, digest, kind, caption, now()))
        db.conn.commit()
        return int(cur.lastrowid)


def for_session(db: DB, session_id: str, limit: int = 40) -> list[dict]:
    rows = db.query("SELECT id, caption, ts FROM shown WHERE session_id=? ORDER BY id DESC LIMIT ?",
                    (session_id, limit))
    return [dict(r) for r in reversed(rows)]


def load(db: DB, data_dir: Path, pid: int) -> tuple[bytes, str] | None:
    """The picture with row number `pid`, and its content type; None if there is none."""
    row = db.query("SELECT hash, kind FROM shown WHERE id=?", (int(pid),))
    if not row:
        return None
    try:
        path = _file(data_dir, row[0]["hash"], row[0]["kind"])
        data = path.read_bytes()
        # The file must still be the bytes that were checked: same hash, same kind.
        if hashlib.sha256(data).hexdigest() != row[0]["hash"] or kind_of(data) != row[0]["kind"]:
            return None
    except (OSError, ValueError):
        return None
    return data, TYPES[row[0]["kind"]]


def prune(db: DB, data_dir: Path, keep_days: int = KEEP_DAYS) -> int:
    """Forget pictures older than keep_days; delete a file once no row names it."""
    cutoff = datetime.fromtimestamp(time.time() - keep_days * 86400, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    with db.lock:
        n = db.conn.execute("DELETE FROM shown WHERE ts < ?", (cutoff,)).rowcount
        db.conn.commit()
    keep = {(r["hash"], r["kind"]) for r in db.query("SELECT DISTINCT hash, kind FROM shown")}
    folder = Path(data_dir) / "shown"
    if folder.is_dir():
        for e in os.scandir(folder):
            m = re.match(r"^([0-9a-f]{64})\.(png|jpg)$", e.name)
            if m and (m.group(1), "png" if m.group(2) == "png" else "jpeg") not in keep:
                os.unlink(e.path)
    return n
