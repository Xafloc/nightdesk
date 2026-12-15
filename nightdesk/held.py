"""Mail held too long: one whiteboard line instead of silence.

A session's oldest queued message waiting HELD_AFTER or more while the session runs gets one In process line,
naming why it is held (the hold note mail.deliver wrote) and any background command Claude Code is still running
for it, with how long it has run. The line finishes itself once that session's queue is empty, or it has ended.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime

from . import board, clock, control, mail, procs, tmuxctl
from .db import DB

HELD_AFTER = 30 * 60
KEY = "held_line:"
# Claude Code runs a Bash tool call as: bash -c '<its setup> && eval '<command>' && pwd -P >| /tmp/claude-…-cwd'
_EVAL = re.compile(r"&& eval '(.*)'(?:\s*<\s*/dev/null)?\s*&& pwd -P >\| \S+-cwd\s*$", re.S)
MAX_CMD = 160


def command_of(cmdline: str | None) -> str | None:
    """The command a session asked for, out of Claude Code's shell wrapper; None for anything else."""
    if not cmdline or "shell-snapshots" not in cmdline:
        return None
    m = _EVAL.search(cmdline)
    if not m:
        return None
    cmd = " ".join(m.group(1).replace("'\"'\"'", "'").split())
    return cmd if len(cmd) <= MAX_CMD else cmd[:MAX_CMD - 1] + "…"


def background_commands(pid: int, now: float) -> list[tuple[str, float]]:
    """Commands the agent process is still running (its Bash children), oldest first, with seconds run."""
    out = []
    for c in procs.children(pid):
        cmd = command_of(procs.cmdline(c))
        start = procs.started_at(c)
        if cmd and start:
            out.append((cmd, max(0.0, now - start)))
    return sorted(out, key=lambda x: -x[1])


def span(seconds: float) -> str:
    m = int(seconds // 60)
    if m < 60:
        return f"{m} min"
    h, m = divmod(m, 60)
    return f"{h} h {m:02d} min" if h < 48 else f"{h // 24} days"


def _age(iso: str, now: float) -> float | None:
    try:
        return now - datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _get(db: DB, sid: str):
    try:
        return json.loads(clock.get(db, KEY + sid) or "null")
    except ValueError:
        return None


def _keys(db: DB) -> list[str]:
    return [r[0][len(KEY):] for r in db.query("SELECT key FROM kv WHERE substr(key, 1, ?) = ? AND value != 'null'",
                                                     (len(KEY), KEY))]


def scan(db: DB, tmux: tmuxctl.Tmux, adapters: dict, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    out = {"posted": [], "settled": []}
    held = {r["to_session_id"]: r for r in db.query(
        "SELECT m.to_session_id, MIN(m.ts) AS since, COUNT(*) AS n, s.status, s.activity, s.agent,"
        " (SELECT note FROM messages x WHERE x.to_session_id=m.to_session_id AND x.state='queued' ORDER BY x.id LIMIT 1)"
        " AS note FROM messages m JOIN sessions s ON s.session_id=m.to_session_id WHERE m.state='queued'"
        " GROUP BY m.to_session_id")}
    for sid in _keys(db):                         # settle: delivered, or the session is gone
        h = held.get(sid)
        if h is None or h["status"] != "live":
            item = _get(db, sid)
            try:
                board.finish(db, int(item), "board")
            except (control.Refused, TypeError, ValueError):
                pass
            clock.put(db, KEY + sid, "null")
            out["settled"].append(sid)
    for sid, h in held.items():
        age = _age(h["since"], now)
        if h["status"] != "live" or age is None or age < HELD_AFTER or _get(db, sid):
            continue
        if h["activity"] == "working":            # a long turn holds mail by design; it lands when the turn ends
            continue
        name = mail.label(db, sid)
        why = h["note"] or "Not delivered yet."
        cmds = []
        try:
            _, pane = control.prove(db, tmux, adapters[h["agent"]], sid)
            cmds = background_commands(pane.pid, now)
        except (control.Refused, KeyError):
            pass
        n = h["n"]
        summary = f"Mail for {name} held {span(age)} ({n} message{'s' if n != 1 else ''})"
        if cmds:
            summary += f": a background command has run {span(cmds[0][1])}"
        detail = f"Why it is held: {why}"
        if cmds:
            detail += "\n\nBackground commands it is still running:\n" + "\n".join(
                f"- `{c}` ({span(s)})" for c, s in cmds)
            detail += ("\n\nA command that waits with `pgrep -f PATTERN` matches its own command line and never ends; "
                       "the session can stop it, or Open its terminal.")
        item = board.add(db, "task", summary, by="board", session_id=sid, detail=detail)
        clock.put(db, KEY + sid, json.dumps(item))
        out["posted"].append(item)
    return out
