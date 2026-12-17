"""Files the owner attaches to a message: screenshots, images, documents.

A file is stored under <data>/uploads/ and named by the hash of its bytes, so
the same screenshot is stored once. The session is told the path and reads the
file itself; nothing here is ever executed or served back.

A file is written to disk as it arrives (`Incoming`), never held whole in memory: up
to MAX_BYTES (nd show's limit), and never leaving less than FREE_AFTER free on the disk.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import time
from pathlib import Path

MAX_BYTES = 500 * 1024 * 1024          # the same as nd show (shown.MAX_MEDIA)
FREE_AFTER = 2 * 1024 ** 3             # never fill the disk (shown.FREE_AFTER)
FREE_CHECK_EVERY = 16 * 1024 * 1024    # re-read the free space after this many bytes
KEEP_DAYS = 30
INCOMING = ".incoming-"                # a file still arriving; left behind only by a crash
IMAGE_SIGNATURES = ((b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg"), (b"GIF8", "gif"), (b"RIFF", "webp"))
IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp", "heic", "heif"}


class TooBig(ValueError):
    pass


class NoRoom(ValueError):
    pass


def too_big() -> str:
    return f"That file is over the {MAX_BYTES // (1024 * 1024)} MB upload limit."


def no_room() -> str:
    return f"There is not enough free disk space for that file (Nightdesk keeps {FREE_AFTER // 1024 ** 3} GB free)."


class Incoming:
    """One upload, written to a private temporary file as its chunks arrive and hashed on the way."""

    def __init__(self, data_dir: Path, declared: int = 0):
        if declared > MAX_BYTES:
            raise TooBig(too_big())
        self.folder = data_dir / "uploads"
        self.folder.mkdir(mode=0o700, exist_ok=True)
        if shutil.disk_usage(self.folder).free - declared < FREE_AFTER:
            raise NoRoom(no_room())
        self.tmp = self.folder / f"{INCOMING}{secrets.token_hex(8)}"
        self.f = os.fdopen(os.open(self.tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "wb")
        self.h, self.size, self.head, self._checked = hashlib.sha256(), 0, b"", 0

    def write(self, chunk: bytes) -> None:
        if not chunk:
            return
        self.size += len(chunk)
        if self.size > MAX_BYTES:
            raise TooBig(too_big())
        if self.size - self._checked >= FREE_CHECK_EVERY:
            self._checked = self.size
            if shutil.disk_usage(self.folder).free < FREE_AFTER:
                raise NoRoom(no_room())
        if len(self.head) < 16:
            self.head += chunk[:16 - len(self.head)]
        self.h.update(chunk)
        self.f.write(chunk)

    def abort(self) -> None:
        try:
            self.f.close()
        finally:
            self.tmp.unlink(missing_ok=True)

    def finish(self, filename: str = "") -> dict:
        try:
            self.f.close()
            if not self.size:
                raise ValueError("That file is empty.")
            ext = _ext(filename, self.head)
            path = self.folder / f"{self.h.hexdigest()[:32]}.{ext}"
            if path.exists():
                os.utime(path)            # used again: keep it from being pruned
            else:
                os.replace(self.tmp, path)
        finally:
            self.tmp.unlink(missing_ok=True)
        label = re.sub(r"[^\w .()-]+", "_", os.path.basename(filename or ""))[:80] or path.name
        return {"path": str(path), "name": label, "size": self.size, "image": ext in IMAGE_EXTS}


def _ext(filename: str, data: bytes) -> str:
    for sig, ext in IMAGE_SIGNATURES:
        if data.startswith(sig) and (ext != "webp" or data[8:12] == b"WEBP"):
            return ext            # trust the bytes over the name
    m = re.search(r"\.([A-Za-z0-9]{1,8})$", filename or "")
    return m.group(1).lower() if m else "bin"


def save(data_dir: Path, data: bytes, filename: str = "") -> dict:
    """A whole file already in memory (tests, small callers); the page streams through Incoming."""
    if not data:
        raise ValueError("That file is empty.")
    inc = Incoming(data_dir, len(data))
    try:
        inc.write(data)
    except BaseException:
        inc.abort()
        raise
    return inc.finish(filename)


def prune(data_dir: Path, keep_days: int = KEEP_DAYS) -> int:
    folder = data_dir / "uploads"
    if not folder.is_dir():
        return 0
    now = time.time()
    cutoff = now - keep_days * 86400
    n = 0
    for e in os.scandir(folder):
        if not e.is_file(follow_symlinks=False):
            continue
        stale = now - 86400 if e.name.startswith(INCOMING) else cutoff     # a crash's leftover goes after a day
        if e.stat(follow_symlinks=False).st_mtime < stale:
            os.unlink(e.path)
            n += 1
    return n
