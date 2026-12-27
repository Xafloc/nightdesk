"""Process facts: Linux reads /proc, macOS asks the kernel through sysctl.

A pid alone proves nothing, because pids are recycled. A process is identified by
(pid, start time, boot id). The start time's unit is the platform's own and only ever compared
with a value read the same way on the same machine:
  Linux: clock ticks since boot, field 22 of /proc/<pid>/stat (the same number Claude Code writes);
  macOS: microseconds since the epoch, p_starttime of the kernel's kinfo_proc.
Anything that cannot be read is None, never a guess.
"""
from __future__ import annotations

import os
import sys

MACOS = sys.platform == "darwin"


# ---- macOS: libc's sysctl and proc_pidpath through ctypes --------------------------------

_libc = None


def _mac_libc():
    global _libc
    if _libc is None:
        import ctypes
        import ctypes.util
        lib = ctypes.CDLL(ctypes.util.find_library("c") or "/usr/lib/libc.dylib", use_errno=True)
        sz = ctypes.POINTER(ctypes.c_size_t)
        lib.sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p, sz,
                               ctypes.c_void_p, ctypes.c_size_t]
        lib.sysctlbyname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, sz, ctypes.c_void_p, ctypes.c_size_t]
        lib.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        _libc = lib
    return _libc


# CTL_KERN, KERN_PROC, KERN_PROC_PID. struct kinfo_proc begins with extern_proc, whose first
# member is a union holding p_starttime (struct timeval: 64-bit seconds, 32-bit microseconds).
_KINFO = (1, 14, 1)
_KINFO_SIZE = 648


def _mac_start(pid: int) -> int | None:
    import ctypes
    import struct
    lib = _mac_libc()
    mib = (ctypes.c_int * 4)(*_KINFO, int(pid))
    buf = ctypes.create_string_buffer(1024)
    size = ctypes.c_size_t(len(buf))
    if lib.sysctl(mib, 4, buf, ctypes.byref(size), None, 0) != 0 or size.value < _KINFO_SIZE:
        return None   # no such process (the kernel returns an empty answer)
    sec, usec = struct.unpack_from("=qi", buf.raw, 0)
    if sec <= 0:
        return None
    return sec * 1_000_000 + usec


def _mac_sysctl_text(name: str) -> str | None:
    import ctypes
    lib = _mac_libc()
    buf = ctypes.create_string_buffer(256)
    size = ctypes.c_size_t(len(buf))
    if lib.sysctlbyname(name.encode(), buf, ctypes.byref(size), None, 0) != 0:
        return None
    return buf.value.decode("ascii", "replace").strip() or None


def _mac_boot_id() -> str | None:
    # The same source as the hook's copy; if they differed, every session would look rebooted.
    return _mac_sysctl_text("kern.bootsessionuuid")


def _mac_exe(pid: int) -> str | None:
    import ctypes
    buf = ctypes.create_string_buffer(4096)
    n = _mac_libc().proc_pidpath(int(pid), buf, len(buf))
    return buf.value.decode("utf-8", "replace") if n > 0 else None


# ---- the three facts -----------------------------------------------------------------------

def boot_id() -> str | None:
    if MACOS:
        try:
            return _mac_boot_id()
        except Exception:
            return None
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return None


def parent(pid: int) -> int | None:
    """The parent process id; None when it cannot be read."""
    if MACOS:
        import subprocess
        try:
            p = subprocess.run(["ps", "-o", "ppid=", "-p", str(int(pid))], capture_output=True, text=True, timeout=10)
            return int(p.stdout.strip()) if p.returncode == 0 and p.stdout.strip() else None
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
    try:
        with open(f"/proc/{int(pid)}/stat") as f:
            stat = f.read()
        return int(stat[stat.rindex(")") + 2:].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def proc_start(pid: int) -> int | None:
    """When the process started, in this platform's unit. None when it does not exist."""
    if MACOS:
        try:
            return _mac_start(int(pid))
        except Exception:
            return None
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


def started_at(pid: int) -> float | None:
    """When the process started, as seconds since the epoch. None when it cannot be told."""
    start = proc_start(pid)
    if start is None:
        return None
    if MACOS:
        return start / 1_000_000                      # microseconds since the epoch
    try:
        with open("/proc/stat") as f:
            btime = next(int(l.split()[1]) for l in f if l.startswith("btime "))
        return btime + start / os.sysconf("SC_CLK_TCK")   # clock ticks after boot
    except (OSError, ValueError, StopIteration):
        return None


def exe(pid: int) -> str | None:
    if MACOS:
        try:
            return _mac_exe(int(pid))
        except Exception:
            return None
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


def children(pid: int) -> list[int]:
    """Direct children of a process. Empty when they cannot be read."""
    if MACOS:
        import subprocess
        try:
            out = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        return [int(a) for a, b in (l.split() for l in out.splitlines() if len(l.split()) == 2) if int(b) == int(pid)]
    kids: list[int] = []
    try:
        tasks = os.listdir(f"/proc/{int(pid)}/task")
    except (OSError, ValueError):
        return []
    for t in tasks:
        try:
            with open(f"/proc/{int(pid)}/task/{t}/children") as f:
                kids += [int(x) for x in f.read().split()]
        except (OSError, ValueError):
            continue
    return kids


def cmdline(pid: int) -> str | None:
    """The command line, arguments joined by spaces. None when it cannot be read. On macOS, from `ps` (no /proc):
    the Grok runner is proved by its command line (adapters/grok.py)."""
    if MACOS:
        import subprocess
        try:
            p = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(int(pid))], capture_output=True, text=True,
                               timeout=5)
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        return p.stdout.strip() or None if p.returncode == 0 else None
    try:
        with open(f"/proc/{int(pid)}/cmdline", "rb") as f:
            return f.read().replace(b"\0", b" ").decode("utf-8", "replace").strip() or None
    except (OSError, ValueError):
        return None


def env_has(pid: int, name: str) -> bool | None:
    """Whether a process's environment has the variable `name` set. Only the answer leaves this
    function, never a value. None when it cannot be read (another user's process, or macOS)."""
    if MACOS:
        return None
    try:
        with open(f"/proc/{int(pid)}/environ", "rb") as f:
            raw = f.read()
    except (OSError, ValueError):
        return None
    key = name.encode() + b"="
    return any(e.startswith(key) for e in raw.split(b"\0"))
