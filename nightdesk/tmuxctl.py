"""tmux, on Nightdesk's own socket.

Nightdesk never touches the user's default tmux server. Each agent session gets
its own tmux session, so each viewer can have its own window size.
"""
from __future__ import annotations

import os
import re
import subprocess
import time
import uuid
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


# Set inside every session Nightdesk starts. A session started from inside one (a worker) must
# not inherit its parent's identity, and tmux must not think it is being nested.
INHERITED = ("NIGHTDESK_LAUNCH_TOKEN", "NIGHTDESK_SESSION_NAME", "TMUX", "TMUX_PANE")


def clean_env() -> dict[str, str]:
    env = registry.scrubbed_env()
    for k in INHERITED:
        env.pop(k, None)
    return env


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
                           env=clean_env(), timeout=15)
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

    def pane_for_pid(self, pid: int) -> Pane | None:
        """The pane whose own process is `pid`, if it is on this socket."""
        return next((p for p in self.panes() if p.pid == int(pid) and not p.dead), None)

    def capture(self, pane_id: str, lines: int = 40) -> str:
        return self._run("capture-pane", "-p", "-t", pane_id, "-S", f"-{lines}", check=False).stdout

    def capture_styled(self, pane_id: str, lines: int = 20) -> str:
        """Like capture, with the colour and style escape sequences kept."""
        return self._run("capture-pane", "-e", "-p", "-t", pane_id, "-S", f"-{lines}", check=False).stdout

    def paste_and_enter(self, pane_id: str, text: str):
        """Put text into the pane as one bracketed paste, then press Enter.
        The text travels on stdin and is never parsed by a shell or by tmux."""
        buf = f"nd-{os.getpid()}-{uuid.uuid4().hex[:8]}"   # one per call: never shared between two deliveries
        p = subprocess.run(["tmux", "-L", self.socket, "load-buffer", "-b", buf, "-"], input=text,
                           text=True, capture_output=True, env=clean_env(), timeout=15)
        if p.returncode != 0:
            raise TmuxError(p.stderr.strip() or "could not load the text into tmux")
        self._run("paste-buffer", "-p", "-d", "-b", buf, "-t", pane_id)
        time.sleep(0.25)   # let the agent's input box take the paste before Enter arrives
        self._run("send-keys", "-t", pane_id, "Enter")

    def send_key(self, pane_id: str, key: str):
        """One named key (Enter, Up, Escape, ...) or one digit. Never text: tmux reads a key name."""
        if not (key.isdigit() and len(key) == 1) and key not in ("Up", "Down", "Left", "Right", "Enter", "Escape", "Tab", "C-x", "o"):
            raise ValueError("not an allowed key")
        self._run("send-keys", "-t", pane_id, key)

    def type_text(self, pane_id: str, text: str):
        """Type one line of plain text as keystrokes (no Enter). For a question's own text field;
        control characters and newlines are never sent."""
        clean = " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", text).split())
        if clean:
            self._run("send-keys", "-t", pane_id, "-l", clean)

    def type_command(self, pane_id: str, command: str):
        """Type a slash command as keystrokes, then Enter. For slash commands only: anything the
        person says goes through mail, which pastes."""
        if not command.startswith("/") or "\n" in command:
            raise ValueError("only a one-line slash command may be typed")
        self._run("send-keys", "-t", pane_id, "-l", command)
        time.sleep(0.6)   # let the command picker settle before Enter, or it may take the Enter
        self._run("send-keys", "-t", pane_id, "Enter")

    def attach_argv(self, session: str, read_only: bool = False) -> list[str]:
        return ["tmux", "-L", self.socket, "attach-session", "-t", f"={session}"] + (["-r"] if read_only else [])


_SGR = re.compile(r"\x1b\[([0-9;]*)m")


def input_is_empty(styled: str) -> bool:
    """True when Claude Code's input line holds nothing the person typed. Its suggested prompt is
    drawn dim (SGR 2) and does not count; any text in normal weight does."""
    line = next((l for l in reversed(styled.splitlines()) if "\u276f" in _SGR.sub("", l)), None)
    if line is None:
        return False
    after = line.split("\u276f", 1)[1]
    dim, typed = False, ""
    pos = 0
    for m in _SGR.finditer(after):
        if not dim:
            typed += after[pos:m.start()]
        codes = (m.group(1) or "0").split(";")
        if "2" in codes:
            dim = True
        if "0" in codes or "22" in codes:
            dim = False if "2" not in codes else dim
        pos = m.end()
    if not dim:
        typed += after[pos:]
    return not typed.replace("\xa0", " ").strip()
