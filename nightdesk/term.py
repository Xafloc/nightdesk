"""The in-page terminal: a pty running `tmux attach`, relayed over a WebSocket.

Closing the browser tab ends only the attach client. The session in tmux, and
the agent in it, keep running.
"""
from __future__ import annotations

import asyncio
import fcntl
import json
import os
import pty
import signal
import struct
import subprocess
import termios

from . import tmuxctl


def _resize(fd: int, cols: int, rows: int):
    cols, rows = max(20, min(int(cols), 500)), max(5, min(int(rows), 200))
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


async def bridge(websocket, argv: list[str], read_only: bool = False, still_allowed=None):
    """Run argv on a pty and pump bytes both ways until either side closes."""
    master, slave = pty.openpty()
    _resize(master, 120, 32)
    env = tmuxctl.clean_env()
    env["TERM"] = "xterm-256color"
    proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env,
                            start_new_session=True, close_fds=True)
    os.close(slave)
    os.set_blocking(master, False)
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[bytes | None] = asyncio.Queue()

    def readable():
        try:
            data = os.read(master, 65536)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        queue.put_nowait(data or None)
        if not data:
            loop.remove_reader(master)

    loop.add_reader(master, readable)

    async def to_browser():
        while True:
            data = await queue.get()
            if data is None:
                break
            await websocket.send_bytes(data)

    async def from_browser():
        while True:
            msg = await websocket.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes") is not None:
                if not read_only:
                    os.write(master, msg["bytes"])
            elif msg.get("text"):
                try:
                    m = json.loads(msg["text"])
                except ValueError:
                    continue
                if m.get("t") == "r":
                    _resize(master, m.get("c", 120), m.get("r", 32))
                elif m.get("t") == "i" and not read_only:
                    os.write(master, str(m.get("d", "")).encode())

    async def watch():
        # Signing out, or a new passphrase, ends an open terminal too.
        while still_allowed is None or await asyncio.to_thread(still_allowed):
            await asyncio.sleep(10)

    tasks = [asyncio.create_task(to_browser()), asyncio.create_task(from_browser()), asyncio.create_task(watch())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        try:
            loop.remove_reader(master)
        except Exception:
            pass
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGHUP)   # the attach client only
            except ProcessLookupError:
                pass
        try:
            await asyncio.to_thread(proc.wait, 3)
        except Exception:
            proc.kill()
        os.close(master)
