"""Grok Build (xAI's `grok` CLI), docs/SECOND-AGENT.md phase 1.

A Grok session is `nightdesk/grok_runner.py` in a tmux pane: it runs each prompt as a headless `grok -p` turn on one
session id, and writes its state, transcript and finished turns under <data>/grok/. This adapter reads those files;
it never reads Grok's own credentials, and it never types into a screen (`typed = False`: mail is handed over with
`send`). Facts about Grok come from its user guide; anything unconfirmed is marked there and read defensively here.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
import uuid
from pathlib import Path
from typing import Iterator

from .. import procs
from ..paths import data_dir
from .claude import LiveInfo, Scan

RUNNER = Path(__file__).resolve().parent.parent / "grok_runner.py"
# A review (review.py): Grok may read and run tests, not change the tree or reach GitHub. Rule syntax from its guide.
READ_ONLY_DENY = ("Edit", "Write", "Bash(git commit*)", "Bash(git reset*)", "Bash(git checkout*)", "Bash(gh *)")
EFFORT_ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max")   # the order the page offers them in
SID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def claude_extras(claude_dir: str | os.PathLike | None = None) -> list[str]:
    """What Grok would pick up from Claude Code's settings beyond Nightdesk's own hook (which ignores Grok's runs):
    other hooks, permission rules, skills. Kinds and counts only; the file's other keys are never read out."""
    d = Path(claude_dir or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    out: list[str] = []
    try:
        s = json.loads((d / "settings.json").read_text())
    except (OSError, ValueError):
        s = {}
    if isinstance(s, dict):
        hooks = s.get("hooks") if isinstance(s.get("hooks"), dict) else {}
        other = sum(1 for groups in hooks.values() if isinstance(groups, list) for g in groups if isinstance(g, dict)
                    for h in (g.get("hooks") or []) if isinstance(h, dict) and "nightdesk_hook.py" not in str(h.get("command", "")))
        if other:
            out.append(f"{other} other hook{'s' if other != 1 else ''}")
        perm = s.get("permissions") if isinstance(s.get("permissions"), dict) else {}
        for k in ("allow", "ask", "deny"):
            n = len(perm.get(k) or []) if isinstance(perm.get(k), list) else 0
            if n:
                out.append(f"{n} {k} rule{'s' if n != 1 else ''}")
    try:
        n = sum(1 for e in os.scandir(d / "skills") if not e.name.startswith("."))
    except OSError:
        n = 0
    if n:
        out.append(f"{n} skill folder{'s' if n != 1 else ''}")
    return out


def _iso_day(ts: str | None) -> str:
    return (ts or "")[:10] or time.strftime("%Y-%m-%d")


class Adapter:
    name = "grok"
    typed = False          # nothing is typed into its pane; `send` writes to the runner's inbox
    worktree = True        # each session works in its own git worktree (worktrees.py)

    def __init__(self, data: str | os.PathLike | None = None, config_dir: str | os.PathLike | None = None):
        self.data = Path(data) if data else None
        self.config_dir = Path(config_dir) if config_dir else Path(os.environ.get("GROK_HOME") or Path.home() / ".grok")

    @property
    def root(self) -> Path:
        return (self.data or data_dir()) / "grok"

    def executable(self) -> str | None:
        for c in (shutil.which("grok"), str(Path.home() / ".local/bin/grok"), str(self.config_dir / "bin/grok")):
            if c and os.path.isfile(c) and os.access(c, os.X_OK):
                return c
        return None

    def is_agent_process(self, pid: int) -> bool:
        """The runner: Nightdesk's own script, so it is proved by its command line."""
        cmd = procs.cmdline(pid) or ""
        return str(RUNNER) in cmd

    # ---- live sessions ---------------------------------------------------

    def live(self) -> dict[str, LiveInfo]:
        out: dict[str, LiveInfo] = {}
        try:
            entries = list(os.scandir(self.root / "run"))
        except OSError:
            return out
        for e in entries:
            if not e.name.endswith(".json"):
                continue
            try:
                with open(e.path) as f:
                    d = json.load(f)
                pid, asid = int(d["pid"]), str(d["sessionId"])
            except (OSError, ValueError, KeyError, TypeError):
                continue
            cmd = procs.cmdline(pid) or ""
            start = procs.proc_start(pid)
            # Proof: that pid is this runner, for this session id. A stale file from a dead pid is removed.
            if start is None or str(RUNNER) not in cmd or f"--session-id {asid}" not in cmd:
                if start is None:
                    try:
                        os.unlink(e.path)
                    except OSError:
                        pass
                continue
            out[asid] = LiveInfo(agent_session_id=asid, pid=pid, proc_start=start, cwd=d.get("cwd"),
                                 name=None, activity={"busy": "working", "idle": "idle"}.get(d.get("status")),
                                 remote_control=False)
        return out

    # ---- transcripts -----------------------------------------------------

    def transcripts(self) -> Iterator[Path]:
        d = self.root / "transcripts"
        if d.is_dir():
            yield from sorted(d.glob("*.jsonl"))

    def transcript_for(self, agent_session_id: str) -> Path:
        """Known before the session starts, so its turns are read at once (server.import_live, Interact)."""
        return self.root / "transcripts" / f"{agent_session_id}.jsonl"

    def subagent_transcripts(self) -> Iterator[tuple[Path, str]]:
        return iter(())

    def scan(self, path: Path, offset: int = 0, *, last_msg: str | None = None,
             tokens_only_as: str | None = None) -> Scan:
        """The runner's own transcript: {"type": "user"|"assistant", uuid, ts, text, usage, costUsd}."""
        s = Scan(offset=offset, last_msg=last_msg)
        with open(path, "rb") as f:
            f.seek(offset)
            for line in f:
                if not line.endswith(b"\n"):
                    break
                s.offset += len(line)
                try:
                    d = json.loads(line)
                except ValueError:
                    s.skipped["unparseable"] = s.skipped.get("unparseable", 0) + 1
                    continue
                if not isinstance(d, dict) or d.get("type") not in ("user", "assistant"):
                    continue
                s.agent_session_id = s.agent_session_id or d.get("sessionId")
                s.cwd = s.cwd or d.get("cwd")
                ts, text = d.get("ts"), str(d.get("text") or "")
                s.first_ts = s.first_ts or ts
                s.last_ts = ts or s.last_ts
                if d["type"] == "assistant":
                    if d.get("model"):
                        s.model = d["model"]
                    u = d.get("usage") if isinstance(d.get("usage"), dict) else None
                    if u and d.get("uuid") != s.last_msg:
                        n = lambda k: int(u.get(k) or 0) if isinstance(u.get(k), (int, float)) else 0
                        row = s.tokens.setdefault((_iso_day(ts), tokens_only_as or "main"), [0, 0, 0, 0, 0])
                        row[0] += n("input_tokens")
                        row[1] += n("output_tokens")
                        row[2] += n("cache_read_input_tokens")
                        row[3] += n("cache_creation_input_tokens")
                        row[4] += 1
                        s.last_msg = d.get("uuid")
                if tokens_only_as:
                    continue
                if d["type"] == "user":
                    s.prompts += 1
                    s.first_message = s.first_message or text[:500]
                s.turns.append({"uuid": d.get("uuid") or str(uuid.uuid4()), "role": d["type"], "ts": ts, "text": text})
        return s

    # ---- options ---------------------------------------------------------

    def catalogue(self) -> dict:
        """The models Grok lists (models_cache.json, written by Grok from its server; never the sign-in files), each
        {"label", "efforts", "effort"}: its name, the reasoning efforts it takes (Grok's own order) and its default.
        Hidden ones are left out. Empty when the file cannot be read: then nothing is offered or checked."""
        try:
            with open(self.config_dir / "models_cache.json") as f:
                listed = json.load(f)["models"]
        except (OSError, ValueError, KeyError, TypeError):
            return {}
        out = {}
        for mid, m in (listed.items() if isinstance(listed, dict) else ()):
            info = m.get("info") if isinstance(m, dict) else None
            if not isinstance(mid, str) or not mid or not isinstance(info, dict) or info.get("hidden") is True:
                continue
            efforts = []
            if info.get("supports_reasoning_effort") is not False:
                for e in info.get("reasoning_efforts") or []:
                    v = e.get("value") or e.get("id") if isinstance(e, dict) else None
                    if isinstance(v, str) and v.isalnum() and v not in efforts:
                        efforts.append(v)
            d = info.get("reasoning_effort")
            out[mid] = {"label": info["name"] if isinstance(info.get("name"), str) and info["name"] else mid,
                        "efforts": efforts, "effort": d if isinstance(d, str) and d in efforts else None}
        return out

    def models(self) -> list[dict]:
        """Grok's own list (catalogue); "Default" adds no flag."""
        return [{"id": mid, "label": c["label"], "main": True} for mid, c in self.catalogue().items()]

    def efforts(self) -> list[str]:
        """Every effort some listed model takes, lowest first."""
        seen = {e for c in self.catalogue().values() for e in c["efforts"]}
        return sorted(seen, key=lambda e: (EFFORT_ORDER.index(e) if e in EFFORT_ORDER else len(EFFORT_ORDER), e))

    def efforts_for(self, model: str) -> list[str] | None:
        """The efforts one model takes, lowest first; None when Grok does not list that model."""
        c = self.catalogue().get(model)
        return None if c is None else [e for e in self.efforts() if e in c["efforts"]]

    def effort_default(self, model: str) -> str | None:
        return (self.catalogue().get(model) or {}).get("effort")

    def default_choice(self) -> dict:
        """What Grok starts on with no --model flag: the default model its server sent (settings_cache.json's
        `default_model`) and that model's default reasoning effort and name (models_cache.json). Never the sign-in
        files. None for anything that cannot be read."""
        out = {"model": None, "effort": None, "name": None}
        try:
            with open(self.config_dir / "settings_cache.json") as f:
                payload = json.loads(json.load(f)["payload"])
            m = payload["settings"]["default_model"] if isinstance(payload, dict) and isinstance(payload.get("settings"), dict) else None
            out["model"] = m if isinstance(m, str) and m else None
        except (OSError, ValueError, KeyError, TypeError):
            return out
        try:
            with open(self.config_dir / "models_cache.json") as f:
                info = json.load(f)["models"][out["model"]]["info"]
            if not isinstance(info, dict):
                return out
            out["effort"] = info.get("reasoning_effort") if isinstance(info.get("reasoning_effort"), str) else None
            out["name"] = info.get("name") if isinstance(info.get("name"), str) else None
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return out

    def named_agents(self) -> list[str]:
        return []

    def folder_trusted(self, cwd: str) -> bool | None:
        return None         # headless turns need no folder trust (only project hooks do, and those are not used)

    # ---- starting and resuming ---------------------------------------------

    def _argv(self, agent_session_id: str, name: str, read_only: bool = False, deny: list[str] | None = None,
              confine: bool = False) -> list[str]:
        from ..config import load
        from ..paths import config_dir
        s = load(config_dir())
        exe = self.executable() or "grok"
        argv = [sys.executable, "-I", str(RUNNER), "--data", str(self.data or data_dir()),
                "--session-id", agent_session_id, "--grok", exe, f"--name={name}"]   # the folder: where tmux starts it
        if s.grok_mode == "acp":
            argv += ["--mode", "acp"]           # Grok asks; the runner answers from the deny rules below
        mode = "plan" if read_only else s.grok_permission_mode
        if mode:
            argv += ["--permission-mode", mode]
        for rule in list(s.grok_deny) + (list(READ_ONLY_DENY) if read_only else []) + list(deny or []):
            argv += [f"--deny={rule}"]
        if confine:
            argv += ["--confine"]           # a guest: no edits outside its own worktree (ACP mode)
        if read_only:
            argv += ["--read-only"]          # the runner keeps it across a resume
        return argv

    def launch_argv(self, agent_session_id: str, *, name: str, prompt: str | None = None, model: str | None = None,
                    effort: str | None = None, agent_name: str | None = None, remote_control: bool = True,
                    disallowed: list[str] | None = None, read_only: bool = False, deny: list[str] | None = None,
                    confine: bool = False, review: str | None = None, max_turns: int | None = None) -> list[str]:
        """The runner; the first prompt goes to its inbox (control.launch calls `send` before starting it).
        `read_only` (a review): plan mode, and edits, commits, pushes and GitHub refused, on top of config.toml's."""
        if read_only:                        # remembered, so a resume is read-only too
            d = self.root / "readonly"
            d.mkdir(parents=True, exist_ok=True, mode=0o700)
            (d / agent_session_id).touch()
        argv = self._argv(agent_session_id, name, read_only=read_only, deny=deny, confine=confine)
        if model:
            argv += ["--model", model]
        if effort:
            argv += ["--effort", effort]
        if review in ("diff", "deep"):           # owner item 801: headless, a step limit; diff has no tools
            argv += self._review_args(review, max_turns)
            d = self.root / "review"            # remembered, so a resume keeps the limit (Reviewer #221)
            d.mkdir(parents=True, exist_ok=True, mode=0o700)
            (d / agent_session_id).write_text(json.dumps({"mode": review, "max_turns": max_turns}))
        return argv

    def resume_argv(self, agent_session_id: str, *, name: str | None = None, remote_control: bool = True,
                    deny: list[str] | None = None, confine: bool = False, model: str | None = None,
                    effort: str | None = None) -> list[str]:
        ro = SID.match(agent_session_id) is not None and (self.root / "readonly" / agent_session_id).exists()
        argv = self._argv(agent_session_id, name or "Grok", read_only=ro, deny=deny, confine=confine)
        rv = None
        if SID.match(agent_session_id):
            try:
                rv = json.loads((self.root / "review" / agent_session_id).read_text())
            except (OSError, ValueError):
                rv = None
        extra = self._review_args(rv.get("mode"), rv.get("max_turns")) if isinstance(rv, dict) else []
        return argv + (["--model", model] if model else []) + (["--effort", effort] if effort else []) + extra

    @staticmethod
    def _review_args(mode, max_turns) -> list[str]:
        if mode not in ("diff", "deep"):
            return []
        return ["--review", mode] + (["--max-turns", str(int(max_turns))] if max_turns else [])

    def send(self, agent_session_id: str, text: str, *, from_session: str | None = None, msg_id: int | None = None,
             from_label: str | None = None) -> None:
        """Hand one prompt to the runner: a file in its inbox, written whole and renamed into place."""
        if not SID.match(agent_session_id):
            raise ValueError("not a session id")
        d = self.root / "inbox" / agent_session_id
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        name = f"{time.time_ns()}-{msg_id or 0}.json"
        tmp = d / (name + ".tmp")
        tmp.write_text(json.dumps({"text": text, "from_session": from_session, "msg_id": msg_id,
                                   "from_label": from_label}))
        os.replace(tmp, d / name)

    # These keep the Claude-shaped callers working.
    def conversation_dir(self, cwd: str) -> Path:
        return self.root / "transcripts"

    def resume_problem(self, cwd: str, agent_session_id: str, transcript_path: str | None) -> str | None:
        if not self.executable():
            return "The grok command is not installed on this machine (docs/SECOND-AGENT.md: the owner installs it)."
        return None

    def resume_hint(self, agent_session_id: str) -> str:
        return f"grok --resume {agent_session_id}"
