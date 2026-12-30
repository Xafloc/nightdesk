"""Claude Code updates, once a night, and sessions moved onto the new version without losing context.

Every Claude Code session runs its own updater; with a dozen sessions they all try at once, one
wins and the rest show "Auto-update failed". With this switched on (Admin, Clock), sessions
Nightdesk starts get DISABLE_AUTOUPDATER=1 and one routine runs `claude update` at night.

A running session keeps the version it started with. A session on an older version than the one
installed is moved by ending it and resuming its conversation (`--resume`), exactly as standing
desks come back after a reboot: the whole conversation is kept. It is moved only when it is safe:
idle for at least IDLE_FOR, no question on its screen, no background command running, no mail
waiting for it, and running inside Nightdesk. Others are tried again on later ticks, within the
night window. Nothing is moved when nothing is newer.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from . import control, ledger, mail, procs, tmuxctl
from .db import DB

SYSTEM = "update"
TIMEOUT = 300
IDLE_FOR = 10 * 60
PER_TICK = 2                       # sessions moved per clock tick, so a slow one never piles up
WINDOW_HOURS = 3                   # after the update time, moving stale sessions is allowed
SHELLS = re.compile(r"·\s*\d+\s+(?:background\s+)?(?:shells?|tasks?)\b|\d+\s+shells?\s+still running", re.I)
DEFAULTS = {"updates": "0", "updates_at": "04:30"}
_lock = threading.Lock()
_running: set[int] = set()


def _kv(db: DB, key: str) -> str:
    r = db.query("SELECT value FROM kv WHERE key=?", (key,))
    return r[0][0] if r else DEFAULTS.get(key, "")


def enabled(db: DB) -> bool:
    return _kv(db, "updates") == "1"


def session_env(db: DB) -> dict[str, str]:
    """Added to every session Nightdesk starts while it keeps Claude Code up to date itself."""
    return {"DISABLE_AUTOUPDATER": "1"} if enabled(db) else {}


def job(db: DB):
    r = db.query("SELECT * FROM jobs WHERE system=?", (SYSTEM,))
    return r[0] if r else None


def ensure_job(db: DB) -> None:
    """The routine exists while the switch is on, at the owner's time; it is paused when off."""
    from .clock import next_due
    j, on, at = job(db), enabled(db), _kv(db, "updates_at")
    row = {"sched": "daily", "at_time": at, "days": None, "every_min": None, "once_at": None}
    with db as conn:
        if j is None and on:
            conn.execute("INSERT INTO jobs(name, kind, target, text, model, sched, at_time, days, night_ok, next_due, system,"
                         " created_by, created_at) VALUES ('Claude Code update','command',NULL,NULL,NULL,'daily',?,NULL,1,?,?,"
                         "'owner',?)", (at, next_due(row, time.time()), SYSTEM, ledger.now_iso()))
        elif j is not None and (bool(j["enabled"]) != on or j["at_time"] != at):
            conn.execute("UPDATE jobs SET enabled=?, at_time=?, next_due=? WHERE id=?",
                         (int(on), at, next_due(row, time.time()) if on else None, j["id"]))


# ---- versions ----------------------------------------------------------------------------

def running_version(pid: int) -> str | None:
    """The version a session's process runs: its executable is versions/<version>."""
    exe = procs.exe(pid)
    if not exe:
        return None
    exe = exe.removesuffix(" (deleted)")
    return os.path.basename(exe) if "/versions/" in exe else None


def installed_version(adapter) -> str | None:
    exe = adapter.executable() if adapter else None
    if not exe:
        return None
    try:
        real = os.path.realpath(exe)
    except OSError:
        return None
    return os.path.basename(real) if "/versions/" in real else None


def _key(v: str | None) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-]", v or "")) if v else ()


def stale(db: DB, adapter) -> list[dict]:
    """Live sessions running an older version than the one installed."""
    new = installed_version(adapter)
    if not new:
        return []
    out = []
    for asid, info in (adapter.live() or {}).items():
        v = running_version(info.pid)
        if v and _key(v) < _key(new):
            from .ids import session_id
            out.append({"session_id": session_id(adapter.name, asid), "pid": info.pid, "running": v, "installed": new})
    return out


def why_not(db: DB, tmux: tmuxctl.Tmux, adapter, sid: str, now: float, idle_for: float = IDLE_FOR) -> str | None:
    """Why this session must not be moved right now, or None if it is safe. `idle_for`: how long it must have been
    idle (an owner's own tier switch waits only for the turn to end)."""
    s = db.query("SELECT status, activity, activity_at FROM sessions WHERE session_id=?", (sid,))
    if not s or s[0]["status"] != "live":
        return "not running"
    if s[0]["activity"] != "idle":
        return "busy"
    at = s[0]["activity_at"]
    try:
        idle = now - datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp() if at else None
    except ValueError:
        idle = None
    if idle_for and (idle is None or idle < idle_for):
        return "in use recently"
    if db.query("SELECT 1 FROM prompts WHERE session_id=?", (sid,)):
        return "a question is on its screen"
    if db.query("SELECT 1 FROM messages WHERE to_session_id=? AND state='queued'", (sid,)):
        return "mail is waiting for it"
    try:
        _, pane = control.prove(db, tmux, adapter, sid)
    except control.Refused:
        return "not running inside Nightdesk"
    screen = tmux.capture(pane.pane_id, 12)
    if SHELLS.search(screen):
        return "a background command is running"
    if control.dialog_open(screen):
        return "a dialog is open"
    return None


def move(db: DB, data: Path, tmux: tmuxctl.Tmux, adapter, settings_, sid: str) -> str:
    """End the session and resume its conversation on the installed version."""
    control.end(db, data, tmux, adapter, sid)
    control.resume(db, data, tmux, adapter, settings_, sid)
    control.log_action(data, f"update: moved session={sid} to the installed Claude Code")
    return mail.label(db, sid)


def move_stale(db: DB, data: Path, tmux: tmuxctl.Tmux, adapters: dict, settings_, now: float | None = None,
               limit: int = PER_TICK) -> dict:
    now = time.time() if now is None else now
    adapter = adapters.get("claude")
    if adapter is None:
        return {"moved": [], "waiting": []}
    moved, waiting = [], []
    for s in stale(db, adapter):
        why = why_not(db, tmux, adapter, s["session_id"], now)
        if why:
            waiting.append({"name": mail.label(db, s["session_id"]), "why": why, "running": s["running"]})
            continue
        if len(moved) >= limit:
            waiting.append({"name": mail.label(db, s["session_id"]), "why": "next", "running": s["running"]})
            continue
        try:
            moved.append(move(db, data, tmux, adapter, settings_, s["session_id"]))
        except control.Refused as e:
            waiting.append({"name": mail.label(db, s["session_id"]), "why": str(e), "running": s["running"]})
    return {"moved": moved, "waiting": waiting}


def in_window(db: DB, now: float) -> bool:
    at = _kv(db, "updates_at")
    try:
        h, m = (int(x) for x in at.split(":"))
    except ValueError:
        return False
    d = datetime.fromtimestamp(now)
    start = d.replace(hour=h, minute=m, second=0, microsecond=0).timestamp()
    if start > now:
        start -= 86400
    return now - start <= WINDOW_HOURS * 3600


# ---- the routine ---------------------------------------------------------------------------

def parse(out: str) -> tuple[str, str | None]:
    """(what happened, the new version if one was installed)."""
    text = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", out or "")
    m = re.search(r"up to date \(([\w.\-]+)\)", text, re.I)
    if m:
        return f"Up to date ({m.group(1)}).", None
    m = re.search(r"(?:updated|update).*?from\s+([\w.\-]+)\s+to\s+(?:version\s+)?([\w.\-]+)", text, re.I)
    if m:
        return f"Updated {m.group(1)} → {m.group(2)}.", m.group(2)
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return (lines[-1][:300] if lines else "No output."), None


def _run(db: DB, adapter, rid: int) -> None:
    from .clock import _end_run
    try:
        p = subprocess.run([adapter.executable() or "claude", "update"], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, env=tmuxctl.clean_env(), timeout=TIMEOUT, cwd=str(Path.home()))
        what, _ = parse(p.stdout + "\n" + p.stderr)
        _end_run(db, rid, "ok" if p.returncode == 0 else "failed", what if p.returncode == 0 else
                 (what or f"claude update exited {p.returncode}"))
    except subprocess.TimeoutExpired:
        _end_run(db, rid, "failed", f"claude update did not finish within {TIMEOUT // 60} minutes.")
    except Exception as e:                          # never take the clock down
        _end_run(db, rid, "failed", f"{type(e).__name__}: {e}")
    finally:
        with _lock:
            _running.discard(rid)


def fire(db: DB, adapters: dict, job_row, now: float, *, wait: bool = False) -> int:
    from .clock import _start_run
    adapter = adapters.get("claude")
    if adapter is None:
        return _start_run(db, job_row["id"], "failed", "Claude Code is not set up here.", now=now)
    if any(_running):
        return _start_run(db, job_row["id"], "skipped", "An update is already running.", now=now)
    rid = _start_run(db, job_row["id"], now=now)
    with _lock:
        _running.add(rid)
    if wait:
        _run(db, adapter, rid)
    else:
        threading.Thread(target=_run, args=(db, adapter, rid), name=f"update-{rid}", daemon=True).start()
    return rid


def reap(db: DB) -> None:
    from .clock import _end_run
    j = job(db)
    if j is None:
        return
    for r in db.query("SELECT id FROM job_runs WHERE job_id=? AND status='running'", (j["id"],)):
        with _lock:
            alive = r["id"] in _running
        if not alive:
            _end_run(db, r["id"], "failed", "Nightdesk restarted during the update; its result is unknown.")


def _moved(db: DB) -> list[str]:
    import json
    try:
        return json.loads(_kv(db, "updates_moved") or "[]")
    except ValueError:
        return []


def _set_moved(db: DB, names: list[str]) -> None:
    import json
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES ('updates_moved', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (json.dumps(names),))


def report(db: DB, adapter, waiting: list[dict]) -> int | None:
    """One Done line for the night: who was moved, and who is still behind and why."""
    from . import board
    names = _moved(db)
    if not names:
        return None
    line = (f"Claude Code update: moved {', '.join(names)} to {installed_version(adapter) or 'the new version'}, "
            "conversations kept")
    waiting = [w for w in waiting if w["name"] not in names]       # a moved session's old process may linger a moment
    if waiting:
        line += "; still on the old one: " + ", ".join(f"{w['name']} ({w['why']})" for w in waiting[:6])
    _set_moved(db, [])
    return board.add(db, "task", line[:300], by="board", done=True)


def tick(db: DB, data: Path, tmux: tmuxctl.Tmux, adapters: dict, settings_, now: float | None = None) -> dict:
    """From the clock: keep the routine in step with the switch, and in the night window move
    sessions that are behind. When everyone is current, or the window closes, the night's moves
    go on the board as one Done line."""
    now = time.time() if now is None else now
    ensure_job(db)
    reap(db)
    adapter = adapters.get("claude")
    if not enabled(db) or not in_window(db, now):
        if _moved(db) and adapter:
            report(db, adapter, [{"name": mail.label(db, s["session_id"]), "why": why_not(db, tmux, adapter, s["session_id"], now) or "window closed"}
                                 for s in stale(db, adapter)])
        return {}
    out = move_stale(db, data, tmux, adapters, settings_, now)
    if out["moved"]:
        _set_moved(db, _moved(db) + out["moved"])
    if _moved(db) and not out["waiting"]:
        out["reported"] = report(db, adapter, [])
    return out


def view(db: DB, adapters: dict, tmux: tmuxctl.Tmux, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    adapter = adapters.get("claude")
    j = job(db)
    last = db.query("SELECT * FROM job_runs WHERE job_id=? ORDER BY id DESC LIMIT 1", (j["id"],)) if j else []
    behind = []
    if adapter:
        for s in stale(db, adapter):
            behind.append({"name": mail.label(db, s["session_id"]), "running": s["running"],
                           "why": why_not(db, tmux, adapter, s["session_id"], now)})
    return {"enabled": enabled(db), "at": _kv(db, "updates_at"), "installed": installed_version(adapter),
            "last": dict(last[0]) if last else None, "behind": behind}
