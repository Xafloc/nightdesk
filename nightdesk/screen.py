"""The host screen: the desktop the agents' browser runs on, shown in the page.

Some things only the owner can do happen in a browser on this machine: signing in to a store,
a two-factor code. The host screen lets them do it from the page, wherever they are.

It is off until the owner turns it on in Admin. Opening it starts x11vnc for that one viewer:
attached to the display the agents' Chrome is on, listening only on a unix socket in a private
folder (no TCP port at all), and it exits when the viewer leaves. Nightdesk relays it over the
signed-in, same-origin WebSocket; the RFB client runs in the page.

Other remote desktops on the machine are left alone: x11vnc only reads the screen and sends
input like a second keyboard and mouse. It must not change key repeat, the clipboard, the
screen size or power settings, and every option that would is turned off below.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import control

START_WAIT = 6.0
# Options, each for a reason. Changing one can affect whoever else is using the desktop.
FLAGS = [
    "-rfbport", "0", "-rfbportv6", "0", "-no6", "-noipv6",   # no TCP listener on any address family
    "-once", "-timeout", "20",              # one viewer, then exit; exit if nobody connects
    "-repeat",                              # never switch off the display's key auto-repeat
    "-nosel", "-noprimary", "-nosetprimary", "-noclipboard", "-nosetclipboard",   # no clipboard sharing
    "-ncache", "0",                         # no off-screen cache tricks
    "-nocursorshape", "-nocursorpos",       # the pointer is drawn into the picture
    "-nowf", "-nopw", "-xkb", "-quiet",
]
CHROME = ("chrome", "chromium", "chromium-browser", "google-chrome")
_lock = threading.Lock()
_open: dict = {}


def x11vnc() -> str | None:
    # X11 and /proc only: on macOS there is no x11vnc display to share (docs/PLATFORMS.md).
    return shutil.which("x11vnc") if sys.platform.startswith("linux") else None


def _environ(pid: str, proc: Path) -> dict:
    try:
        raw = (proc / pid / "environ").read_bytes()
    except OSError:
        return {}
    out = {}
    for part in raw.split(b"\0"):
        k, _, v = part.partition(b"=")
        if k in (b"DISPLAY", b"XAUTHORITY"):
            out[k.decode()] = v.decode(errors="replace")
    return out


def _from_parents(pid: str, proc: Path) -> dict:
    for _ in range(8):
        try:
            stat = (proc / pid / "stat").read_text()
            pid = stat[stat.rindex(")") + 2:].split()[1]
        except (OSError, ValueError, IndexError):
            return {}
        if pid in ("0", "1"):
            return {}
        env = _environ(pid, proc)
        if env.get("DISPLAY"):
            return env
    return {}


def find_display(proc: Path = Path("/proc"), uid: int | None = None) -> dict | None:
    """The display the owner's Chrome draws on (that is the browser agents drive), else any
    display one of the owner's own processes uses. Never guessed beyond that."""
    uid = os.getuid() if uid is None else uid
    best = None
    try:
        entries = list(proc.iterdir())
    except OSError:
        return None   # no /proc (macOS): no display to find
    for d in entries:
        if not d.name.isdigit():
            continue
        try:
            if d.stat().st_uid != uid:
                continue
            comm = (d / "comm").read_text().strip()
        except OSError:
            continue
        env = _environ(d.name, proc)
        if comm in CHROME:
            # Chrome rewrites its own environment block; its parents still show the display.
            env = env if env.get("DISPLAY") else _from_parents(d.name, proc)
            if env.get("DISPLAY"):
                return {"display": env["DISPLAY"], "xauthority": env.get("XAUTHORITY"), "via": comm}
            continue
        if env.get("DISPLAY") and best is None:
            best = {"display": env["DISPLAY"], "xauthority": env.get("XAUTHORITY"), "via": comm}
    return best


def browser() -> str | None:
    """The agents' browser (Chrome, where the Claude extension runs), by its command."""
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        path = shutil.which(name)
        if path:
            return path
    return None


def argv(display: dict, sock: Path) -> list[str]:
    a = [x11vnc() or "x11vnc", "-display", display["display"]]
    if display.get("xauthority"):
        a += ["-auth", display["xauthority"]]
    return a + ["-unixsock", str(sock)] + FLAGS


def tcp_listeners(pid: int, proc: Path = Path("/proc")) -> int:
    """How many TCP sockets the process is listening on. Must be 0."""
    try:
        inodes = {os.readlink(proc / str(pid) / "fd" / f)[8:-1] for f in os.listdir(proc / str(pid) / "fd")
                  if os.readlink(proc / str(pid) / "fd" / f).startswith("socket:[")}
    except OSError:
        return 0
    n = 0
    for table in ("tcp", "tcp6"):
        try:
            lines = (proc / "net" / table).read_text().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            f = line.split()
            if len(f) > 9 and f[3] == "0A" and f[9] in inodes:   # 0A = LISTEN
                n += 1
    return n


def status(enabled: bool) -> dict:
    d = find_display()
    return {"enabled": enabled, "installed": bool(x11vnc()), "display": d and d["display"], "via": d and d["via"],
            "open": bool(_open)}


def start(data: Path) -> tuple[subprocess.Popen, Path]:
    """Start x11vnc for one viewer. Refuses if one is already open."""
    if not x11vnc():
        raise control.Refused("x11vnc is not installed on this machine (sudo apt install x11vnc)."
                              if sys.platform.startswith("linux") else
                              "The host screen works on Linux only for now.")
    d = find_display()
    if d is None:
        raise control.Refused("No desktop display was found: nothing of yours is running on a screen.")
    with _lock:
        if _open:
            raise control.Refused("The host screen is already open in another tab or device. Close it there first.")
        folder = data / "screen"
        folder.mkdir(mode=0o700, exist_ok=True)
        os.chmod(folder, 0o700)                 # only this user may reach the socket
        sock = folder / "rfb.sock"
        sock.unlink(missing_ok=True)
        with open(folder / "x11vnc.log", "w") as log:
            p = subprocess.Popen(argv(d, sock), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log,
                                 start_new_session=True, close_fds=True)
        _open["proc"] = p
    deadline = time.time() + START_WAIT
    while time.time() < deadline and p.poll() is None and not sock.exists():
        time.sleep(0.1)
    if p.poll() is not None or not sock.exists():
        stop(p, sock)
        raise control.Refused(f"x11vnc did not start on display {d['display']}. See {folder / 'x11vnc.log'}.")
    if tcp_listeners(p.pid):
        stop(p, sock)
        raise control.Refused("x11vnc opened a network port, so it was stopped. The host screen stays closed.")
    return p, sock


def stop(p: subprocess.Popen, sock: Path) -> None:
    """Stop the x11vnc this viewer started, by its own process group, never by name."""
    try:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGTERM)
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait(3)
    except ProcessLookupError:
        pass
    finally:
        sock.unlink(missing_ok=True)
        with _lock:
            if _open.get("proc") is p:
                _open.clear()


async def bridge(websocket, sock: Path, still_allowed=None) -> None:
    """Relay bytes between the page and x11vnc's socket until either side closes."""
    reader, writer = await asyncio.open_unix_connection(str(sock))

    async def to_browser():
        while data := await reader.read(262144):
            await websocket.send_bytes(data)

    async def from_browser():
        while True:
            msg = await websocket.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes"):
                writer.write(msg["bytes"])
                await writer.drain()

    async def watch():
        while still_allowed is None or await asyncio.to_thread(still_allowed):
            await asyncio.sleep(10)

    tasks = [asyncio.create_task(to_browser()), asyncio.create_task(from_browser()), asyncio.create_task(watch())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        writer.close()
