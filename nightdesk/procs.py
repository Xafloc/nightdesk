"""Process facts read from /proc. Linux only for now.

A pid alone proves nothing, because pids are recycled. A process is identified by
(pid, start time in clock ticks since boot, boot id).
"""
from __future__ import annotations

import os


def boot_id() -> str | None:
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return None


def proc_start(pid: int) -> int | None:
    """Field 22 of /proc/<pid>/stat. None when the process does not exist."""
    try:
        with open(f"/proc/{int(pid)}/stat") as f:
            stat = f.read()
    except (OSError, ValueError):
        return None
    try:
        # The command name (field 2) may contain spaces and brackets.
        return int(stat[stat.rindex(")") + 2:].split()[19])
    except (ValueError, IndexError):
        return None


def exe(pid: int) -> str | None:
    try:
        return os.readlink(f"/proc/{int(pid)}/exe")
    except (OSError, ValueError):
        return None


def alive(pid: int | None, start: int | None, boot: str | None) -> bool | None:
    """True or False when it can be proven; None when there is nothing to compare."""
    if pid is None or start is None:
        return None
    if boot is not None and boot_id() not in (None, boot):
        return False
    now = proc_start(pid)
    if now is None:
        return False
    return now == int(start)
