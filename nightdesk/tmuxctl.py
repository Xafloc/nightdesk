"""tmux, on Nightdesk's own socket.

Nightdesk never touches the user's default tmux server. Each agent session gets
its own tmux session, so each viewer can have its own window size.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

from . import registry

DEFAULT_SOCKET = "nightdesk"
PREFIX = "nd-"


@dataclass
class Pane:
    session: str
    pane_id: str
    pid: int
    dead: bool
    command: str


class TmuxError(RuntimeError):
    pass


def session_name(name: str) -> str:
    """tmux session names may not contain '.' or ':'; keep them plain."""
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-")
    if not slug:
        raise ValueError("a session needs a name with at least one letter or digit")
    return PREFIX + slug[:48]


class Tmux:
    def __init__(self, socket: str = DEFAULT_SOCKET):
        self.socket = socket

    def _run(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        # The tmux server inherits the environment of whoever starts it, and
        # every pane inherits from the server: scrub agent markers here.
        p = subprocess.run(["tmux", "-L", self.socket, *args], capture_output=True, text=True,
                           env=registry.scrubbed_env(), timeout=15)
        if check and p.returncode != 0:
            raise TmuxError(p.stderr.strip() or f"tmux {args[0]} failed")
        return p

    def has(self, name: str) -> bool:
        return self._run("has-session", "-t", f"={name}", check=False).returncode == 0

    def new_session(self, name: str, cwd: str, argv: list[str], env: dict[str, str] | None = None):
        """Start `argv` in a new detached session. argv is executed directly:
        no shell ever parses it."""
        if not argv:
            raise ValueError("nothing to run")
        if len(argv) == 1:
            # tmux hands a single argument to a shell. Two arguments are
            # executed directly, so run it through `env`, which changes nothing.
            argv = ["env", argv[0]]
        cmd = ["new-session", "-d", "-s", name, "-c", cwd, "-x", "200", "-y", "50"]
        for k, v in (env or {}).items():
            cmd += ["-e", f"{k}={v}"]
        self._run(*cmd, "--", *argv)

    def panes(self) -> list[Pane]:
        p = self._run("list-panes", "-a", "-F",
                      "#{session_name}\t#{pane_id}\t#{pane_pid}\t#{pane_dead}\t#{pane_current_command}",
                      check=False)
        if p.returncode != 0:
            return []  # no server running means no panes
        out = []
        for line in p.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) == 5 and parts[2].isdigit():
                out.append(Pane(parts[0], parts[1], int(parts[2]), parts[3] == "1", parts[4]))
        return out

    def kill_session(self, name: str):
        self._run("kill-session", "-t", f"={name}")

    def kill_server(self):
        self._run("kill-server", check=False)
