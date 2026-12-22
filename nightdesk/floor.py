"""The Night Office: what each running session is doing, for the lit building on the page.

Two readings per live session, both cheap and both the agent's own:
- `beat`: seconds since its transcript was last written. A session busy with tools writes every
  few seconds, so this is its heartbeat. Unknown is None, never 0.
- `doing`: its last action in a few words ("running the tests", "editing app.js"), read from the
  end of the transcript, only while it is working, and cached until the file changes.

Claude Code's transcript format is undocumented: anything unexpected gives None, never a guess.
"""
from __future__ import annotations

import json
import os
import time

from .db import DB

TAIL = 96 * 1024
_cache: dict[str, tuple[float, int, str | None]] = {}


def _short(text: str, n: int = 40) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def label(name: str, inp: dict) -> str:
    """One tool call in a few plain words."""
    inp = inp if isinstance(inp, dict) else {}
    base = lambda k: os.path.basename(str(inp.get(k) or "").rstrip("/")) or "a file"   # noqa: E731
    if name == "Bash":
        if inp.get("description"):
            d = str(inp["description"]).strip()
            return _short(d[:1].lower() + d[1:])
        words = [w for w in str(inp.get("command") or "").split() if "=" not in w][:2]
        return _short("running " + " ".join(words)) if words else "running a command"
    if name in ("Edit", "MultiEdit", "Write", "NotebookEdit"):
        return _short(("writing " if name == "Write" else "editing ") + base("file_path" if "file_path" in inp else "notebook_path"))
    if name == "Read":
        return _short("reading " + base("file_path"))
    if name in ("Grep", "Glob"):
        return "searching the code"
    if name == "WebSearch":
        return "searching the web"
    if name == "WebFetch":
        return "reading a web page"
    if name in ("Task", "Agent"):
        return "briefing a sub-agent"
    if name == "TodoWrite":
        return "planning"
    if name == "AskUserQuestion":
        return "asking you a question"
    if name.startswith("mcp__"):
        server = name.split("__")[1] if name.count("__") >= 2 else name[5:]
        return "using the browser" if "chrome" in server or "browser" in server.lower() else _short("using " + server.replace("_", " "))
    return _short(name.lower())


def last_action(path: str) -> str | None:
    """The newest thing the session did, from the end of its transcript."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    hit = _cache.get(path)
    if hit and hit[0] == st.st_mtime and hit[1] == st.st_size:
        return hit[2]
    out = None
    try:
        with open(path, "rb") as f:
            f.seek(max(0, st.st_size - TAIL))
            lines = f.read().decode("utf-8", "replace").splitlines()
        for line in reversed(lines):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("type") == "tool" and e.get("name"):       # a Grok runner's tool line (grok_runner.py, ACP mode)
                out = label(str(e.get("name")), e.get("input") if isinstance(e.get("input"), dict) else {})
                break
            if e.get("type") != "assistant" or not isinstance(e.get("message"), dict):
                continue
            content = e["message"].get("content")
            if not isinstance(content, list) or not content:
                continue
            tools = [c for c in content if isinstance(c, dict) and c.get("type") == "tool_use"]
            if tools:
                out = label(str(tools[-1].get("name") or ""), tools[-1].get("input") or {})
            elif any(isinstance(c, dict) and c.get("type") == "text" for c in content):
                out = "writing"
            elif any(isinstance(c, dict) and c.get("type") == "thinking" for c in content):
                out = "thinking"
            else:
                continue
            break
    except OSError:
        out = None
    _cache[path] = (st.st_mtime, st.st_size, out)
    if len(_cache) > 500:
        _cache.pop(next(iter(_cache)))
    return out


def last_text(path: str) -> str | None:
    """The session's last words to the owner: the text of its newest reply, if the newest reply
    has text. None if unknown."""
    try:
        size = os.stat(path).st_size
        with open(path, "rb") as f:
            f.seek(max(0, size - TAIL))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") != "assistant" or not isinstance(e.get("message"), dict):
            continue
        content = e["message"].get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
            if texts:
                return "\n".join(texts)
            if any(isinstance(c, dict) and c.get("type") == "tool_use" for c in content):
                return None            # it ended on a tool call, not on words to the owner
    return None


def enrich(db: DB, live: list[dict], now: float | None = None) -> list[dict]:
    """Add beat, doing and parent to each live session, in place."""
    if not live:
        return live
    now = time.time() if now is None else now
    ids = [s["session_id"] for s in live]
    q = ",".join("?" * len(ids))
    meta = {r["session_id"]: r for r in db.query(
        f"SELECT session_id, transcript_path, parent_session_id, activity_at FROM sessions WHERE session_id IN ({q})", ids)}
    for s in live:
        m = meta.get(s["session_id"])
        path = m["transcript_path"] if m else None
        try:
            s["beat"] = round(max(0.0, now - os.stat(path).st_mtime), 1) if path else None
        except OSError:
            s["beat"] = None
        s["doing"] = last_action(path) if path and s.get("activity") == "working" else None
        s["parent"] = m["parent_session_id"] if m else None
        s["activity_at"] = m["activity_at"] if m else None
    return live
