"""Claude Code adapter.

Facts this module relies on, and how sure we are of each, are listed in
WORKLOG.md. The transcript format and the per-process status files are not
documented by Anthropic, so every reader here tolerates missing and unknown
fields and returns None where it cannot know.
"""
from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from .. import procs

NAME = "claude"
MAX_TURN_CHARS = 20_000
# A cheap test on the raw line before paying for json.loads; lines can be megabytes.
WANTED = (b'"type":"user"', b'"type":"assistant"', b'"type":"ai-title"', b'"type":"system"',
          b'"type":"custom-title"')
# User entries that are machinery, not something the person typed.
NOT_PROSE_PREFIXES = ("<command-", "<local-command", "<task-notification", "<system-reminder",
                      "<bash-", "Caveat: The messages below")
STATUS_TO_ACTIVITY = {"busy": "working", "idle": "idle", "waiting": "waiting"}


@dataclass
class LiveInfo:
    agent_session_id: str
    pid: int
    proc_start: int
    cwd: str | None
    name: str | None
    activity: str | None
    remote_control: bool


@dataclass
class Scan:
    """What one pass over (part of) a transcript found."""
    offset: int
    agent_session_id: str | None = None
    turns: list[dict] = field(default_factory=list)      # {uuid, role, ts, text}
    prompts: int = 0
    first_message: str | None = None
    first_ts: str | None = None
    last_ts: str | None = None
    cwd: str | None = None
    model: str | None = None
    summary: str | None = None
    custom_title: str | None = None
    entrypoint: str | None = None
    context_tokens: int | None = None
    context_known: bool = False        # True when this pass saw a usage figure or a compact
    skipped: dict[str, int] = field(default_factory=dict)


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        return "\n".join(p for p in parts if p)
    return ""


class Adapter:
    name = NAME

    def __init__(self, config_dir: str | os.PathLike | None = None):
        self.config_dir = Path(config_dir or os.environ.get("CLAUDE_CONFIG_DIR")
                               or os.path.expanduser("~/.claude"))

    # ---- executable ------------------------------------------------------

    def executable(self) -> str | None:
        return shutil.which("claude")

    def is_agent_process(self, pid: int) -> bool:
        """True only when pid's executable is the same binary `claude` resolves to,
        or another version from the same install folder."""
        exe = procs.exe(pid)
        mine = self.executable()
        if not exe or not mine:
            return False
        real = os.path.realpath(mine)
        return exe == real or os.path.dirname(exe) == os.path.dirname(real)

    # ---- live sessions ---------------------------------------------------

    def live(self) -> dict[str, LiveInfo]:
        """Sessions Claude Code itself says are running, each checked against /proc."""
        out: dict[str, LiveInfo] = {}
        folder = self.config_dir / "sessions"
        try:
            entries = list(os.scandir(folder))
        except OSError:
            return out
        for e in entries:
            if not e.name.endswith(".json"):
                continue
            try:
                with open(e.path) as f:
                    d = json.load(f)
                pid, start, asid = int(d["pid"]), int(d["procStart"]), d["sessionId"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if d.get("kind") != "interactive":
                continue
            if procs.proc_start(pid) != start:
                continue  # stale file from a dead or recycled pid
            out[asid] = LiveInfo(
                agent_session_id=asid, pid=pid, proc_start=start, cwd=d.get("cwd"),
                name=d.get("name") if d.get("nameSource") != "derived" else None,
                activity=STATUS_TO_ACTIVITY.get(d.get("status")),
                remote_control=bool(d.get("bridgeSessionId")),
            )
        return out

    # ---- transcripts -----------------------------------------------------

    def transcripts(self) -> Iterator[Path]:
        """Main-session transcripts. Sub-agent transcripts live one level deeper and are skipped."""
        root = self.config_dir / "projects"
        try:
            projects = [p for p in os.scandir(root) if p.is_dir()]
        except OSError:
            return
        for proj in projects:
            try:
                for f in os.scandir(proj.path):
                    if f.name.endswith(".jsonl") and f.is_file():
                        yield Path(f.path)
            except OSError:
                continue

    def scan(self, path: Path, offset: int = 0) -> Scan:
        """Read complete lines from `offset` to the end of the file."""
        s = Scan(offset=offset)
        with open(path, "rb") as f:
            f.seek(offset)
            for line in f:
                if not line.endswith(b"\n"):
                    break  # a line still being written; pick it up next time
                s.offset += len(line)
                if not any(w in line for w in WANTED):
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    s.skipped["unparseable"] = s.skipped.get("unparseable", 0) + 1
                    continue
                if isinstance(d, dict):
                    self._entry(d, s)
        return s

    def _entry(self, d: dict, s: Scan):
        t = d.get("type")
        if s.agent_session_id is None and d.get("sessionId"):
            s.agent_session_id = d["sessionId"]
        if t == "ai-title":
            s.summary = d.get("aiTitle") or s.summary
            return
        if t == "custom-title":
            s.custom_title = d.get("customTitle") or s.custom_title
            return
        if t == "system":
            if d.get("subtype") == "compact_boundary":
                # The context before this point is gone, and no new figure exists yet.
                s.context_tokens, s.context_known = None, True
            return
        if t not in ("user", "assistant"):
            return  # the cheap test matched text inside some other entry
        if d.get("isSidechain"):
            return
        ts = d.get("timestamp")
        if ts:
            s.first_ts = s.first_ts or ts
            s.last_ts = ts
        s.cwd = s.cwd or d.get("cwd")
        s.entrypoint = s.entrypoint or d.get("entrypoint")
        msg = d.get("message") if isinstance(d.get("message"), dict) else {}

        if t == "assistant":
            synthetic = str(msg.get("model") or "").startswith("<")   # e.g. "<synthetic>" notices
            if msg.get("model") and not synthetic:
                s.model = msg["model"]
            u = msg.get("usage")
            if isinstance(u, dict) and not synthetic:   # a synthetic entry carries zeros, not a reading
                try:
                    s.context_tokens = (int(u.get("input_tokens") or 0)
                                        + int(u.get("cache_creation_input_tokens") or 0)
                                        + int(u.get("cache_read_input_tokens") or 0))
                    s.context_known = True
                except (TypeError, ValueError):
                    pass
            text = _text_of(msg.get("content")).strip()
            if text and d.get("uuid"):
                s.turns.append({"uuid": d["uuid"], "role": "assistant", "ts": ts,
                                "text": text[:MAX_TURN_CHARS]})
            return

        # user
        if d.get("isMeta") or d.get("isCompactSummary") or d.get("isVisibleInTranscriptOnly"):
            if d.get("isCompactSummary"):
                s.context_tokens, s.context_known = None, True
            return
        text = _text_of(msg.get("content")).strip()
        if not text or text.startswith(NOT_PROSE_PREFIXES):
            return
        s.prompts += 1
        s.first_message = s.first_message or text[:500]
        if d.get("uuid"):
            s.turns.append({"uuid": d["uuid"], "role": "user", "ts": ts, "text": text[:MAX_TURN_CHARS]})

    # ---- launching -------------------------------------------------------

    def resume_argv(self, agent_session_id: str, *, name: str | None = None,
                    remote_control: bool = True) -> list[str]:
        argv = [self.executable() or "claude", "--resume", agent_session_id]
        if remote_control:
            argv.append("--remote-control")
            if name:
                argv.append(name)
        return argv

    def resume_hint(self, agent_session_id: str) -> str:
        return f"claude --resume {agent_session_id}"
