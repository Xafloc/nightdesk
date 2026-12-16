"""A session that asks for /login: restarted with the long-lived token, or the owner is told once.

Nothing is ever typed into a login prompt and no sign-in code passes through Nightdesk. With the token
file in place (`claude_token`), a session shows "Please run /login" for one of two reasons:

- Its process runs without the token: it started before the token file was saved, or it started on the
  owner's stored claude.ai login (the default while that login is usable, so Remote Control works) and
  that login has stopped working.
  It is ended and resumed (the conversation is kept) and comes back with the token, but only when that
  is safe: live, idle for a moment, no question or dialog on screen, no background command, and an
  empty input box, so nothing the owner typed is lost. Until then the owner sees one note saying why.
  Each session is restarted at most once per saved token.
- The token itself is missing, unusable, or was refused (a session started after it still asks). Then
  one host-screen line goes on the board: make a new token. It closes itself when a new, usable token
  file is saved, and the sessions waiting on it are then restarted as above.
"""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path

from . import board, claude_token, clock, control, mail, procs, tmuxctl, updates
from .db import DB

# What Claude Code shows when it has no working sign-in: an error line, "<what went wrong> · Please run
# /login", at the start of a line (often after "⎿"). Prose that merely mentions /login (a session talking
# about sign-ins) does not match: it has no error phrase followed by "·". Read from the bottom only.
LOGIN = re.compile(r"^\s*(?:⎿\s*)?(?:API Error\b|Invalid API key|OAuth token|Not logged in|Authentication|"
                   r"Your session|Login|Token)[^\n]*?·\s*(?:Please )?run /login\b", re.I | re.M)
TAIL = 15            # lines from the bottom: an old message scrolled up is not the session's state
SETTLE = 20          # seconds idle before a restart: a signed-out session cannot be doing anything
KV_ALERT = "login_alert"


def _kv_get(db: DB, key: str):
    try:
        return json.loads(clock.get(db, key) or "null")
    except ValueError:
        return None


def _kv_put(db: DB, key: str, value) -> None:
    clock.put(db, key, json.dumps(value))


def shows_login(screen: str) -> bool:
    lines = [l for l in screen.splitlines() if l.strip()][-TAIL:]
    return bool(LOGIN.search("\n".join(lines)))


def token_saved_at() -> float | None:
    """When a usable token file was saved, or None when there is no usable one."""
    if not claude_token.state()["set"]:
        return None
    try:
        return claude_token.path().stat().st_mtime
    except OSError:
        return None


def why_not(db: DB, tmux: tmuxctl.Tmux, adapter, sid: str, pane, now: float) -> str | None:
    """Why a signed-out session must not be restarted now, or None if it is safe."""
    s = db.query("SELECT status, activity, activity_at FROM sessions WHERE session_id=?", (sid,))
    if not s or s[0]["status"] != "live":
        return "not running"
    if s[0]["activity"] not in ("idle", None):
        return "busy"
    at = s[0]["activity_at"]
    try:
        idle = now - datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp() if at else None
    except ValueError:
        idle = None
    if idle is not None and idle < SETTLE:
        return "it changed a moment ago"
    if db.query("SELECT 1 FROM prompts WHERE session_id=?", (sid,)):
        return "a question is on its screen"
    screen = tmux.capture(pane.pane_id, 12)
    if updates.SHELLS.search(screen):
        return "a background command is running"
    if control.dialog_open(screen):
        return "a dialog is open"
    if not tmuxctl.input_is_empty(tmux.capture_styled(pane.pane_id, 20)):
        return "something is typed in its input box"
    return None


def signed_out(db: DB, tmux: tmuxctl.Tmux, adapter) -> list[dict]:
    """Live sessions inside Nightdesk whose screen asks for /login."""
    out = []
    for r in db.query("SELECT session_id FROM sessions WHERE status='live' AND agent=?", (adapter.name,)):
        try:
            _, pane = control.prove(db, tmux, adapter, r["session_id"])
        except control.Refused:
            continue
        if shows_login(tmux.capture(pane.pane_id, 40)):
            out.append({"sid": r["session_id"], "pane": pane, "pid": pane.pid, "started": procs.started_at(pane.pid),
                        "name": mail.label(db, r["session_id"])})
    return out


def _alert(db: DB, names: list[str], why: str) -> int | None:
    """One host-screen line while the token does not work. Returns its item, new or existing."""
    a = _kv_get(db, KV_ALERT)
    if a and a.get("item"):
        it = db.query("SELECT state FROM items WHERE id=?", (a["item"],))
        if it and it[0]["state"] == "open":
            return a["item"]
    shown = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
    item = board.add(db, "task", f"The Claude token is not working ({why}): {shown} asked for /login. On the host screen, "
                     "run claude setup-token and save the new token to the token file (the chief has the line).",
                     by="board", screen=True)
    try:
        saved = claude_token.path().stat().st_mtime
    except OSError:
        saved = None
    _kv_put(db, KV_ALERT, {"item": item, "file_mtime": saved})
    return item


def _settle_alert(db: DB, saved: float | None) -> int | None:
    """A new usable token file has been saved since the alert: the line is done."""
    a = _kv_get(db, KV_ALERT)
    if not a or not a.get("item") or saved is None or saved == a.get("file_mtime"):
        return None
    if db.query("SELECT 1 FROM items WHERE id=? AND state='open'", (a["item"],)):
        board.finish(db, a["item"], by="board")
    _kv_put(db, KV_ALERT, None)
    return a["item"]


def tick(db: DB, data: Path, tmux: tmuxctl.Tmux, adapters: dict, settings_, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    adapter = adapters.get("claude")
    if adapter is None:
        return {}
    saved = token_saved_at()
    out = {"restarted": [], "waiting": [], "alert": None, "settled": _settle_alert(db, saved)}
    stuck = signed_out(db, tmux, adapter)
    if not stuck:
        return out
    broken = []
    for s in stuck:
        restarted_for = _kv_get(db, f"login_restarted:{s['sid']}")
        older = saved is not None and s["started"] is not None and s["started"] < saved
        without = procs.env_has(s["pid"], claude_token.VAR) is False      # on the stored login, not the token
        if saved is None or not (older or without) or restarted_for == saved:
            broken.append(s["name"])           # no token, or it had this token and still asks
            continue
        why = why_not(db, tmux, adapter, s["sid"], s["pane"], now)
        if why:
            if _kv_get(db, f"login_told:{s['sid']}") != saved:
                board.add(db, "note", f"{s['name']} asked for /login. Nightdesk will restart it with the Claude token "
                          f"(conversation kept) once it is safe; now: {why}.", by="board", session_id=s["sid"])
                _kv_put(db, f"login_told:{s['sid']}", saved)
            out["waiting"].append({"name": s["name"], "why": why})
            continue
        _kv_put(db, f"login_restarted:{s['sid']}", saved)     # claimed before acting: never twice per token
        try:
            control.end(db, data, tmux, adapter, s["sid"])
            control.resume(db, data, tmux, adapter, settings_, s["sid"], with_token=True)
        except control.Refused as e:
            out["waiting"].append({"name": s["name"], "why": str(e)})
            continue
        control.log_action(data, f"login: restarted session={s['sid']} with the Claude token")
        board.add(db, "task", f"Restarted {s['name']} with the Claude token: it had asked for /login. "
                  "Its conversation is kept.", by="board", done=True, session_id=s["sid"])
        out["restarted"].append(s["name"])
    if broken:
        st = claude_token.state()
        why = st["problem"] or ("there is no token file" if not st["set"] else "it was refused")
        out["alert"] = _alert(db, broken, why)
    return out
