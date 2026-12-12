"""Which operating system this is, and what Nightdesk can do on it.

The one place that answers "can Nightdesk run here?". Standard library only, and nothing
POSIX-only at import time, so the answer can be given on any system before anything else loads.

Supported: Linux, Windows through WSL2 (which is Linux), and macOS. Native Windows and anything
else are refused with a sentence that says why and what to do; the plan is in docs/PLATFORMS.md.
"""
from __future__ import annotations

import os
import shutil
import sys

SUPPORTED = ("linux", "wsl", "macos")
NAMES = {"linux": "Linux", "wsl": "Linux on WSL2", "macos": "macOS", "windows": "Windows",
         "other": "this system"}
# Commands that only describe the machine; they answer on every system.
ANYWHERE = ("doctor",)


def kind(sysname: str | None = None, osrelease: str | None = None) -> str:
    """linux, wsl, macos, windows or other."""
    sysname = sys.platform if sysname is None else sysname
    if sysname.startswith("linux"):
        if osrelease is None:
            try:
                with open("/proc/sys/kernel/osrelease") as f:
                    osrelease = f.read()
            except OSError:
                osrelease = ""
        return "wsl" if "microsoft" in osrelease.lower() else "linux"
    if sysname == "darwin":
        return "macos"
    if sysname in ("win32", "cygwin", "msys"):
        return "windows"
    return "other"


def supported(k: str | None = None) -> bool:
    return (k or kind()) in SUPPORTED


def why_not(k: str | None = None) -> str | None:
    """None where Nightdesk runs; otherwise what to tell the person, in plain words."""
    k = k or kind()
    if k in SUPPORTED:
        return None
    head = f"Nightdesk runs on Linux and macOS, and this is {NAMES.get(k, NAMES['other'])}."
    why = " It keeps sessions in tmux and proves which process is which from the kernel."
    if k == "windows":
        todo = (" On Windows, install WSL2 (`wsl --install` in an administrator terminal), then"
                " install Claude Code and Nightdesk inside it.")
    else:
        todo = " Run it on a Linux or macOS machine and open the page from here."
    return head + why + todo + " Plan: docs/PLATFORMS.md."


def refuse(command: str | None) -> None:
    """Stop with the sentence above, unless this system is supported or the command only reports."""
    if command in ANYWHERE:
        return
    msg = why_not()
    if msg:
        sys.exit(msg)


def facts(k: str | None = None) -> list[tuple[str, str, bool]]:
    """(name, detail, ok) lines for `nd doctor`: what this machine gives Nightdesk."""
    k = k or kind()
    from . import procs
    proof = procs.proc_start(os.getpid()) is not None and procs.boot_id() is not None
    via = "sysctl" if k == "macos" else "/proc"
    svc = shutil.which("launchctl") if k == "macos" else shutil.which("systemctl")
    rows = [
        ("platform", NAMES.get(k, NAMES["other"]) + ("" if k in SUPPORTED else " (not supported)"),
         k in SUPPORTED),
        ("process proof", via if proof else "cannot prove which process is which here", proof),
        ("boot service", svc or "none found: start `nd serve` another way", bool(svc)),
    ]
    if k == "macos":
        rows.append(("host screen", "Linux only for now", True))
    else:
        rows.append(("host screen", shutil.which("x11vnc") or "x11vnc not found (optional)", True))
    return rows


def restart_hint() -> str:
    if kind() == "macos":
        return "launchctl kickstart -k gui/$(id -u)/com.nightdesk.server"
    return "systemctl --user restart nightdesk"
