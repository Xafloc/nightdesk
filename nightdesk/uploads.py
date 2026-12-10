"""Files the owner attaches to a message: screenshots, images, documents.

A file is stored under <data>/uploads/ and named by the hash of its bytes, so
the same screenshot is stored once. The session is told the path and reads the
file itself; nothing here is ever executed or served back.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
from pathlib import Path

MAX_BYTES = 25 * 1024 * 1024
KEEP_DAYS = 30
IMAGE_SIGNATURES = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF8", "gif"), (b"RIFF", "webp"))
IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp", "heic", "heif"}


class TooBig(ValueError):
    pass


def _ext(filename: str, data: bytes) -> str:
    for sig, ext in IMAGE_SIGNATURES:
        if data.startswith(sig) and (ext != "webp" or data[8:12] == b"WEBP"):
            return ext            # trust the bytes over the name
    m = re.search(r"\.([A-Za-z0-9]{1,8})$", filename or "")
    return m.group(1).lower() if m else "bin"


def save(data_dir: Path, data: bytes, filename: str = "") -> dict:
    if not data:
        raise ValueError("That file is empty.")
    if len(data) > MAX_BYTES:
        raise TooBig(f"That file is over {MAX_BYTES // (1024 * 1024)} MB.")
    folder = data_dir / "uploads"
    folder.mkdir(mode=0o700, exist_ok=True)
    ext = _ext(filename, data)
    path = folder / f"{hashlib.sha256(data).hexdigest()[:32]}.{ext}"
    if not path.exists():
        tmp = path.with_suffix(path.suffix + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    else:
        os.utime(path)            # used again: keep it from being pruned
    label = re.sub(r"[^\w .()-]+", "_", os.path.basename(filename or ""))[:80] or path.name
    return {"path": str(path), "name": label, "size": len(data), "image": ext in IMAGE_EXTS}


def prune(data_dir: Path, keep_days: int = KEEP_DAYS) -> int:
    folder = data_dir / "uploads"
    if not folder.is_dir():
        return 0
    cutoff = time.time() - keep_days * 86400
    n = 0
    for e in os.scandir(folder):
        if e.is_file() and e.stat().st_mtime < cutoff:
            os.unlink(e.path)
            n += 1
    return n
