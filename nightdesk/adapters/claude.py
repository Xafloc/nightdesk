"""Claude Code adapter.

Facts this module relies on, and how sure we are of each, are listed in
WORKLOG.md. The transcript format and the per-process status files are not
documented by Anthropic, so every reader here tolerates missing and unknown
fields and returns None where it cannot know.
"""
from __future__ import annotations

import json
import os
import time
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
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
# Claude Code's own word for what a session is doing. "shell" (seen in 2.1.346) is a finished turn with a
# background shell still running ("1 shell still running" on screen): the prompt is free, so it is idle.
# Anything not listed stays unknown, and mail waits for it.
STATUS_TO_ACTIVITY = {"busy": "working", "idle": "idle", "waiting": "waiting", "shell": "idle"}


# A recycled pid starts after the session it once belonged to. On macOS, allow this much
# between the process starting and Claude Code writing its own start time.
MAC_START_SLACK_MS = 2000


def _mac_lstart(text) -> int | None:
    """Claude Code on macOS writes procStart as `ps -o lstart` does: local time to the second,
    "Sat Dec 12 22:42:30 2026" (seen in CI, Claude Code 2.1). Seconds since the epoch, or None."""
    if not isinstance(text, str):
        return None
    try:
        return int(time.mktime(time.strptime(" ".join(text.split()), "%a %b %d %H:%M:%S %Y")))
    except (ValueError, OverflowError):
        return None


def _proven_start(pid: int, d: dict) -> int | None:
    """The start time of the process a session file names, only if it is that process.

    Linux: Claude Code writes the process's start in clock ticks (`procStart`), which must equal
    /proc's. macOS: it writes the start as `ps` shows it, to the second, which must equal the
    kernel's start to the second. If that ever cannot be read, the process must at least have
    started no later than the session's `startedAt` (a recycled pid starts after it).
    """
    now = procs.proc_start(pid)
    if now is None:
        return None
    if procs.MACOS:
        written = _mac_lstart(d.get("procStart"))
        if written is not None:
            return now if now // 1_000_000 == written else None
        started = d.get("startedAt")
        if isinstance(started, bool) or not isinstance(started, (int, float)):
            return None
        return now if now // 1000 <= started + MAC_START_SLACK_MS else None
    return now if now == int(d["procStart"]) else None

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
    # (local day, kind) -> [input, output, cache_read, cache_write, replies]
    tokens: dict[tuple[str, str], list[int]] = field(default_factory=dict)
    last_msg: str | None = None        # the last reply counted, so one reply is never counted twice


# Claude Code wraps pasted text (and Nightdesk mail, which arrives as a paste) in these tags when it
# writes the transcript. They are the only record of what the owner typed versus what was pasted
# (mail, logs, someone else's words), so the stored text keeps them. Readers show a marker instead.
PASTE_OPEN = re.compile(r'<pasted_content(?:\s+id="[^"\n]*")?\s*>')
PASTE_CLOSE = re.compile(r'</pasted_content(?:\s+id="[^"\n]*")?\s*>')


def mark_pasted(text: str | None) -> str | None:
    """For plain-text readers (nd read, titles): the tags become [pasted] ... [/pasted]."""
    if not text or "pasted_content" not in text:
        return text
    return PASTE_CLOSE.sub("[/pasted]", PASTE_OPEN.sub("[pasted]", text))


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
        self._efforts: list[str] | None = None

    # ---- executable ------------------------------------------------------

    # Where the installers put it, for when PATH does not say (a service started by systemd
    # gets a bare PATH). The first that exists wins.
    CANDIDATES = ("~/.local/bin/claude", "~/.claude/local/claude", "~/.npm-global/bin/claude",
                  "/usr/local/bin/claude", "/opt/homebrew/bin/claude", "/usr/bin/claude")

    def executable(self) -> str | None:
        found = shutil.which("claude")
        if found:
            return found
        for c in self.CANDIDATES:
            path = os.path.expanduser(c)
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
        return None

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
                pid, asid = int(d["pid"]), d["sessionId"]
                start = _proven_start(pid, d)
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if d.get("kind") != "interactive" or d.get("entrypoint") == "sdk-cli":
                continue  # print mode (claude -p, quick chat, SDK apps) writes this file too; not a session
            if start is None:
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

    def subagent_transcripts(self) -> Iterator[tuple[Path, str]]:
        """(file, parent conversation id) for sub-agent transcripts: projects/<slug>/<id>/subagents/*.jsonl"""
        root = self.config_dir / "projects"
        try:
            projects = [p for p in os.scandir(root) if p.is_dir()]
        except OSError:
            return
        for proj in projects:
            try:
                parents = [d for d in os.scandir(proj.path) if d.is_dir()]
            except OSError:
                continue
            for parent in parents:
                try:
                    for f in os.scandir(os.path.join(parent.path, "subagents")):
                        if f.name.endswith(".jsonl") and f.is_file():
                            yield Path(f.path), parent.name
                except OSError:
                    continue

    def _count(self, d: dict, s: Scan, kind: str):
        """Add one reply's token figures. Claude Code writes a reply as several lines that
        repeat the same figures, so a reply is counted once, by its message id."""
        msg = d.get("message") if isinstance(d.get("message"), dict) else {}
        u, mid = msg.get("usage"), msg.get("id")
        if not isinstance(u, dict) or not mid or mid == s.last_msg or str(msg.get("model") or "").startswith("<"):
            return
        s.last_msg = mid
        try:
            day = datetime.fromisoformat(str(d.get("timestamp")).replace("Z", "+00:00")).astimezone().date().isoformat()
            nums = [int(u.get(k) or 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                 "cache_creation_input_tokens")]
        except (TypeError, ValueError):
            return
        slot = s.tokens.setdefault((day, kind), [0, 0, 0, 0, 0])
        for i, n in enumerate(nums):
            slot[i] += n
        slot[4] += 1

    def scan(self, path: Path, offset: int = 0, *, last_msg: str | None = None,
             tokens_only_as: str | None = None) -> Scan:
        """Read complete lines from `offset` to the end of the file. With tokens_only_as,
        only token figures are collected, all filed under that kind."""
        s = Scan(offset=offset, last_msg=last_msg)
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
                if not isinstance(d, dict):
                    continue
                if tokens_only_as:
                    if d.get("type") == "assistant":
                        self._count(d, s, tokens_only_as)
                else:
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
        if t == "assistant":
            self._count(d, s, "sub" if d.get("isSidechain") else "main")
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

    # ---- what the agent itself offers ------------------------------------

    def models(self) -> list[dict]:
        """Models from Claude Code's own catalogue cache. Empty when it cannot be read;
        the page then offers only "default"."""
        folder = self.config_dir / "cache" / "model-catalog"
        try:
            files = sorted((f for f in os.scandir(folder) if f.name.endswith("-cc.json")),
                           key=lambda f: f.stat().st_mtime, reverse=True)
            with open(files[0].path) as f:
                listed = json.load(f)["catalog"]["config"]["models"]
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            return []
        out = []
        for m in listed:
            if isinstance(m, dict) and isinstance(m.get("id"), str):
                out.append({"id": m["id"], "label": m["id"].removeprefix("claude-"),
                            "main": m.get("section") == "main"})
        return out

    def default_choice(self, cwd: str | None = None) -> dict:
        """What Claude Code starts on with no --model or --effort flag, as far as Nightdesk can read it: the
        ANTHROPIC_MODEL in the environment sessions inherit, else the folder's own .claude/settings.local.json and
        .claude/settings.json (when a folder is known), else the user's settings.json. Only `model` and `effortLevel`
        are read. `source` says which one; managed settings are not read."""
        def read(path):
            try:
                with open(path) as f:
                    d = json.load(f)
            except (OSError, ValueError):
                return {}
            return d if isinstance(d, dict) else {}
        pick = lambda d, k: d.get(k) if isinstance(d.get(k), str) and d.get(k).strip() else None
        chain = []
        if cwd:
            chain += [(read(Path(cwd) / ".claude" / "settings.local.json"), "this project's settings.local.json"),
                      (read(Path(cwd) / ".claude" / "settings.json"), "this project's settings.json")]
        chain.append((read(self.config_dir / "settings.json"), "your user setting"))
        model = source = effort = env_model = None
        for d, where in chain:
            if model is None and pick(d, "model"):
                model, source = pick(d, "model"), where
            effort = effort or pick(d, "effortLevel")
            block = d.get("env") if isinstance(d.get("env"), dict) else {}
            if env_model is None and any(k == "ANTHROPIC_MODEL" or (k.startswith("ANTHROPIC_DEFAULT_") and k.endswith("_MODEL"))
                                         for k in block):
                env_model = where        # its env block names or remaps the model: outranks `model`
        env = os.environ.get("ANTHROPIC_MODEL", "").strip()
        if env:
            model, source = env, "ANTHROPIC_MODEL in Nightdesk's environment"
        return {"model": model, "effort": effort, "source": source, "env_model": None if env else env_model}

    def efforts(self) -> list[str]:
        """Effort levels as `claude --help` lists them. Empty when they cannot be read. A failed read is remembered
        for a minute only: one bad read must not refuse every night task until a restart, and a hanging --help must
        not hold every page load."""
        if not self._efforts and time.time() - getattr(self, "_efforts_failed_at", 0) >= 60:
            self._efforts_failed_at = time.time()
            try:
                text = subprocess.run([self.executable() or "claude", "--help"], capture_output=True,
                                      text=True, timeout=20).stdout
                m = re.search(r"--effort\s+<\w+>.*?\(([^)]*)\)", text, re.S)
                if m:
                    self._efforts = [w.strip() for w in m.group(1).split(",") if w.strip().isalnum()] or None
            except (OSError, subprocess.SubprocessError):
                pass
        return self._efforts or []

    def folder_trusted(self, cwd: str) -> bool | None:
        """Whether Claude Code has been told to trust this folder. None when it cannot be read.
        Read only. Claude Code asks again when a folder becomes a git repository, and nobody is
        there to answer at night, so unattended work checks this first."""
        try:
            with open(os.path.expanduser("~/.claude.json") if not os.environ.get("CLAUDE_CONFIG_DIR")
                      else os.path.join(os.environ["CLAUDE_CONFIG_DIR"], ".claude.json")) as f:
                projects = json.load(f).get("projects") or {}
        except (OSError, ValueError, AttributeError):
            return None
        entry = projects.get(os.path.realpath(cwd)) or projects.get(cwd) or {}
        return bool(entry.get("hasTrustDialogAccepted"))

    def named_agents(self) -> list[str]:
        """Agent files the owner has defined for every project."""
        try:
            return sorted(f.name[:-3] for f in os.scandir(self.config_dir / "agents") if f.name.endswith(".md"))
        except OSError:
            return []

    # ---- launching -------------------------------------------------------

    def launch_argv(self, agent_session_id: str, *, name: str, prompt: str | None = None,
                    model: str | None = None, effort: str | None = None, agent_name: str | None = None,
                    remote_control: bool = True, disallowed: list[str] | None = None) -> list[str]:
        """A new conversation with an id we choose. An absent option adds no flag:
        the session then gets whatever Claude Code would give it."""
        argv = [self.executable() or "claude", "--session-id", agent_session_id]
        if disallowed:
            # This option takes a list, so it must be followed by another option, never by the prompt.
            argv += ["--disallowedTools", ",".join(disallowed)]
        argv += [f"--name={name}"]                 # one token: a name can never become an option
        if model:
            argv += ["--model", model]
        if effort:
            argv += ["--effort", effort]
        if agent_name:
            argv += ["--agent", agent_name]
        if remote_control:
            # Its value is optional, so a value that looks like an option would be read as one.
            argv += ["--remote-control"] + ([] if name.startswith("-") else [name])
        if prompt:
            argv += ["--", prompt] if prompt.startswith("-") else [prompt]
        return argv

    def resume_argv(self, agent_session_id: str, *, name: str | None = None,
                    remote_control: bool = True, disallowed: list[str] | None = None, model: str | None = None,
                    effort: str | None = None) -> list[str]:
        argv = [self.executable() or "claude", "--resume", agent_session_id]
        if model:                           # only a tier switch passes these; any other resume passes none
            argv += ["--model", model]
        if effort:
            argv += ["--effort", effort]
        if disallowed:      # a list option: another option must follow before anything positional
            argv += ["--disallowedTools", ",".join(disallowed)]
        if remote_control:
            argv.append("--remote-control")
            if name and not name.startswith("-"):   # a name from a transcript is not trusted
                argv.append(name)
        return argv

    def quick_argv(self, system: str, model: str = "haiku", effort: str | None = None) -> list[str]:
        """One answer, no tools, no settings files (so no hooks: it is not a session), nothing
        saved. The question goes on stdin; the answer comes back as JSON."""
        return [self.executable() or "claude", "-p", "--model", model, *(["--effort", effort] if effort else []),
                "--tools", "", "--setting-sources", "",
                "--strict-mcp-config", "--no-session-persistence", "--output-format", "json",
                "--append-system-prompt", system]

    def news_argv(self, model: str = "sonnet", effort: str | None = None) -> list[str]:
        """Like quick_argv, but it may search and read the web, and nothing else."""
        return [self.executable() or "claude", "-p", "--model", model, *(["--effort", effort] if effort else []),
                "--tools", "WebSearch,WebFetch",
                "--allowedTools", "WebSearch,WebFetch", "--setting-sources", "", "--strict-mcp-config",
                "--no-session-persistence", "--output-format", "json"]

    def quick_answer(self, out: str) -> tuple[str | None, str | None]:
        """(answer, problem) from quick_argv's JSON."""
        try:
            d = json.loads(out)
        except ValueError:
            return None, "The answer could not be read."
        if d.get("is_error") or d.get("subtype", "success") != "success":
            return None, str(d.get("result") or d.get("subtype") or "It failed.")[:400]
        return str(d.get("result") or ""), None

    # ---- plugins -----------------------------------------------------------
    # Claude Code installs and records plugins itself; Nightdesk only runs its commands.

    def _plugin_cmd(self, args: list[str], cwd: str | None = None, timeout: int = 180) -> tuple[dict | None, str]:
        try:
            p = subprocess.run([self.executable() or "claude", "plugin", *args], capture_output=True, text=True,
                               cwd=cwd or os.path.expanduser("~"), timeout=timeout,
                               env={k: v for k, v in os.environ.items() if not k.startswith(("NIGHTDESK_", "TMUX"))})
        except FileNotFoundError:
            return None, "Claude Code was not found."
        except subprocess.TimeoutExpired:
            return None, "Claude Code did not finish in time."
        lines = [l for l in p.stdout.splitlines() if l.strip()]
        try:
            out = json.loads(lines[-1]) if lines else None
        except ValueError:
            out = None
        problem = (p.stderr.strip().splitlines() or [""])[-1].lstrip("✘ ").strip()
        return out, problem or ("" if out else f"It failed (exit {p.returncode}).")

    def plugin_catalog(self) -> dict:
        """{"installed": [...], "available": [...]} as Claude Code lists them."""
        try:
            p = subprocess.run([self.executable() or "claude", "plugin", "list", "--json", "--available"],
                               capture_output=True, text=True, timeout=60, cwd=os.path.expanduser("~"))
            d = json.loads(p.stdout)
            return {"installed": d.get("installed") or [], "available": d.get("available") or []}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return {"installed": [], "available": []}

    def marketplaces(self) -> list[dict]:
        try:
            p = subprocess.run([self.executable() or "claude", "plugin", "marketplace", "list", "--json"],
                               capture_output=True, text=True, timeout=60)
            return json.loads(p.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return []

    def plugin_action(self, action: str, plugin: str, scope: str, cwd: str | None) -> tuple[bool, str]:
        """install | uninstall | enable | disable. Never accepts a marketplace-declared command
        on the owner's behalf: if Claude Code asks for that, the owner does it in a terminal."""
        out, problem = self._plugin_cmd([action, plugin, "--scope", scope, "--json"], cwd)
        if out and out.get("outcome") == "ok":
            return True, out.get("message") or "Done."
        if out and out.get("shownCommand"):
            return False, (f"This plugin runs a command from its marketplace when installed. Review it and install it "
                           f"in a terminal: claude plugin install {plugin} --scope {scope}")
        return False, (out or {}).get("message") or problem

    def marketplace_add(self, source: str) -> tuple[bool, str]:
        out, problem = self._plugin_cmd(["marketplace", "add", source, "--json"])
        if out and out.get("outcome") in ("ok", None) and not problem:
            return True, out.get("message") or "Added."
        return False, (out or {}).get("message") or problem

    # Claude Code keeps a conversation under projects/<its folder, every character but a letter or digit turned into
    # "-"> and resumes it only from that folder ("This conversation is from a different directory"). Checked against
    # every recorded session in Claude Code 2.1.352. A project that moved (moves.py) leaves its older conversations
    # under the old folder's name, or a copy that stopped being written when the conversation went on elsewhere.
    def conversation_dir(self, cwd: str) -> Path:
        return self.config_dir / "projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd)

    def resume_problem(self, cwd: str, agent_session_id: str, transcript_path: str | None) -> str | None:
        """Why resuming this conversation from `cwd` would fail or lose turns, or None."""
        if not transcript_path or not cwd:
            return None
        rec, here = Path(transcript_path), self.conversation_dir(cwd) / f"{agent_session_id}.jsonl"
        if rec == here or not rec.exists():
            return None
        if not here.exists():
            return (f"This conversation is saved under another folder's name ({rec.parent.name}), and Claude Code "
                    f"resumes it only from the folder it ran in, not {cwd}.")
        a, b = rec.stat(), here.stat()
        if a.st_mtime > b.st_mtime and a.st_size > b.st_size:
            return (f"The copy of this conversation for {cwd} stops {(a.st_size - b.st_size) // 1024} KB short of the "
                    "one Claude Code last wrote, so resuming it would lose the newest turns.")
        return None

    def resume_hint(self, agent_session_id: str) -> str:
        return f"claude --resume {agent_session_id}"
