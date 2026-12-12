"""The health monitor's outbox: findings from a script on this machine, mailed to Support.

A systemd timer (Support's own monitor) cannot use `nd mail`: `nd` names its caller, and a timer
is neither a session nor a person at a terminal. Instead it writes small text files into
<data>/monitor/outbox/, and the clock drains them into one message to the Support desk, from the
fixed sender 'monitor'. Nothing else is ever mailed from here, and no one else receives it.

The folder is Nightdesk's own (0700). It is read only while it is a real directory owned by this
user and not writable by anyone else. Only regular files named *.txt are read, never through a
symlink, a few at a time and a few KB each; each one read is moved to outbox/done/ (kept a week),
anything refused to outbox/refused/.
"""
from __future__ import annotations

import os
import re
import stat
import time
from pathlib import Path

from . import mail
from .db import DB

SENDER = "monitor"
MAX_FILE = 4 * 1024           # bytes read from one file
MAX_FILES = 5                 # files per drain; the rest wait for the next one
KEEP_DONE_DAYS = 7
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}\.txt$")


def outbox(data: Path) -> Path:
    return Path(data) / "monitor" / "outbox"


def ensure(data: Path) -> Path:
    box = outbox(data)
    for d in (box.parent, box, box / "done", box / "refused"):
        d.mkdir(mode=0o700, exist_ok=True)
    return box


def _safe_dir(p: Path) -> bool:
    try:
        st = os.lstat(p)
    except OSError:
        return False
    return stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and not (st.st_mode & 0o022)


def support_desk(db: DB) -> str | None:
    r = db.query("SELECT s.session_id FROM standing st JOIN sessions s ON s.agent = st.agent"
                 " AND s.agent_session_id = st.agent_session_id WHERE st.role = 'support'")
    return r[0]["session_id"] if r else None


def _move(box: Path, name: str, to: str) -> None:
    try:
        os.replace(box / name, box / to / f"{int(time.time())}-{name}")
    except OSError:
        pass


def drain(db: DB, data: Path) -> int:
    """Mail what the monitor wrote to Support, as one message. Returns how many files were sent."""
    box = outbox(data)
    if not box.exists():
        ensure(data)
        return 0
    if not (_safe_dir(box.parent) and _safe_dir(box)):
        return 0                                   # someone else could have written here: read nothing
    to = support_desk(db)
    if to is None:
        return 0                                   # no Support desk: the files wait
    names = sorted(e.name for e in os.scandir(box) if e.name.endswith(".txt"))[:MAX_FILES]
    parts, sent = [], []
    for name in names:
        if not NAME.match(name):
            _move(box, name, "refused")
            continue
        try:
            fd = os.open(box / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:                            # a symlink (ELOOP) or gone
            _move(box, name, "refused")
            continue
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
                _move(box, name, "refused")
                continue
            raw = os.read(fd, MAX_FILE + 1)
        finally:
            os.close(fd)
        text = raw[:MAX_FILE].decode("utf-8", "replace").strip()
        if len(raw) > MAX_FILE:
            text += "\n[cut: the file was longer than 4 KB]"
        if text:
            parts.append(f"--- {name}\n{text}")
        sent.append(name)
    if not parts:
        for name in sent:
            _move(box, name, "done")
        return 0
    mail.send(db, to, "\n\n".join(parts), sender=SENDER, kind="monitor", fyi=True)
    for name in sent:
        _move(box, name, "done")
    return len(sent)


def prune(data: Path, keep_days: int = KEEP_DONE_DAYS) -> int:
    cutoff, n = time.time() - keep_days * 86400, 0
    for sub in ("done", "refused"):
        d = outbox(data) / sub
        if not _safe_dir(d):
            continue
        for e in os.scandir(d):
            if e.is_file(follow_symlinks=False) and e.stat(follow_symlinks=False).st_mtime < cutoff:
                os.unlink(e.path)
                n += 1
    return n
