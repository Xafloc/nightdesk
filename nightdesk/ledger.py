"""The ledger: the only place session status changes.

Functions take a sqlite3 connection and never commit; the caller owns the
transaction (see DB.__enter__).

Status transitions (SPEC section 3):

  none      + SessionStart              -> live, new run
  none      + any other event           -> live, row built from what the event carries
  live      + prompt / stop / notice    -> live, last_seen and activity updated
  live      + SessionEnd                -> ended
  live      + no live process (poll)    -> lost
  ended/lost/killed + SessionStart      -> live, new run
  ended/lost + later event with a pid   -> live (hooks installed mid-session)
  killed is terminal against everything except SessionStart.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from . import ids

# Columns a caller may fill. A non-null value is never replaced by null, and
# an existing value is kept unless the column is listed in OVERWRITE.
FILLABLE = (
    "name", "name_source", "cwd", "model", "transcript_path", "entrypoint", "source",
    "started_at", "turns", "first_message", "summary", "context_tokens", "tmux_target",
)

ACTIVITY_BY_EVENT = {
    "UserPromptSubmit": "working",
    "PostCompact": "working",
    "Stop": "idle",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def ensure_session(conn: sqlite3.Connection, agent: str, agent_session_id: str, *,
                   status_if_new: str = "live", overwrite: tuple[str, ...] = (),
                   **fields) -> tuple[str, bool]:
    """Create the row if missing and fill what is known. Returns (session_id, created)."""
    unknown = set(fields) - set(FILLABLE)
    if unknown:
        raise ValueError(f"not fillable: {sorted(unknown)}")
    sid = ids.session_id(agent, agent_session_id)
    cur = conn.execute(
        "INSERT OR IGNORE INTO sessions(session_id, agent, agent_session_id, status) VALUES (?,?,?,?)",
        (sid, agent, agent_session_id, status_if_new),
    )
    created = cur.rowcount == 1
    for col, val in fields.items():
        if val is None:
            continue
        if col in overwrite:
            conn.execute(f"UPDATE sessions SET {col}=? WHERE session_id=?", (val, sid))
        else:
            conn.execute(f"UPDATE sessions SET {col}=COALESCE({col}, ?) WHERE session_id=?", (val, sid))
    return sid, created


def touch(conn, sid: str, ts: str | None):
    if ts:
        conn.execute(
            "UPDATE sessions SET last_seen=MAX(COALESCE(last_seen, ''), ?) WHERE session_id=?", (ts, sid))
        conn.execute(
            "UPDATE sessions SET started_at=? WHERE session_id=? AND (started_at IS NULL OR started_at > ?)",
            (ts, sid, ts))


def set_activity(conn, sid: str, activity: str | None, ts: str | None):
    conn.execute("UPDATE sessions SET activity=?, activity_at=? WHERE session_id=?", (activity, ts, sid))


def open_run(conn, sid: str, pid, proc_start, boot_id, launch_token, ts) -> bool:
    """Returns True when this is a run we had not seen before."""
    if pid is None or proc_start is None:
        return False
    cur = conn.execute(
        "INSERT OR IGNORE INTO runs(session_id, pid, proc_start, boot_id, launch_token, started_at)"
        " VALUES (?,?,?,?,?,?)",
        (sid, int(pid), int(proc_start), boot_id, launch_token, ts),
    )
    return cur.rowcount == 1


def close_run(conn, run_id: int, ts: str):
    conn.execute("UPDATE runs SET ended_at=? WHERE run_id=? AND ended_at IS NULL", (ts, run_id))


def open_runs(conn, sid: str | None = None) -> list[sqlite3.Row]:
    if sid is None:
        return conn.execute("SELECT * FROM runs WHERE ended_at IS NULL").fetchall()
    return conn.execute("SELECT * FROM runs WHERE ended_at IS NULL AND session_id=?", (sid,)).fetchall()


def set_live(conn, sid: str):
    conn.execute(
        "UPDATE sessions SET status='live', ended_at=NULL, end_reason=NULL WHERE session_id=?", (sid,))


def set_ended(conn, sid: str, status: str, reason: str | None, ts: str):
    conn.execute(
        "UPDATE sessions SET status=?, end_reason=?, ended_at=?, activity=NULL, activity_at=? WHERE session_id=?",
        (status, reason, ts, ts, sid))


def mark_lost(conn, sid: str, ts: str) -> bool:
    """The poll's verdict. Only a live session can be lost."""
    cur = conn.execute(
        "UPDATE sessions SET status='lost', ended_at=?, activity=NULL, activity_at=?"
        " WHERE session_id=? AND status='live'", (ts, ts, sid))
    return cur.rowcount == 1


def _status(conn, sid: str):
    row = conn.execute("SELECT status, ended_at FROM sessions WHERE session_id=?", (sid,)).fetchone()
    return (row["status"], row["ended_at"]) if row else (None, None)


def apply_event(conn: sqlite3.Connection, ev: dict) -> bool:
    """Apply one hook event. Returns False for a duplicate, which changes nothing."""
    agent = ev["agent"]
    asid = ev["agent_session_id"]
    name = ev["event"]
    ts = ev.get("ts") or now_iso()
    payload = ev.get("payload") or {}

    sid = ids.session_id(agent, asid)
    cur = conn.execute(
        "INSERT OR IGNORE INTO events(event_id, session_id, agent, event, ts, payload, ingested_at)"
        " VALUES (?,?,?,?,?,?,?)",
        (ev["event_id"], sid, agent, name, ts, json.dumps(payload)[:200_000], now_iso()),
    )
    if cur.rowcount == 0:
        return False

    before, ended_at = _status(conn, sid)
    session_name = ev.get("session_name")
    ensure_session(
        conn, agent, asid,
        cwd=ev.get("cwd"), transcript_path=ev.get("transcript_path"),
        name=session_name, name_source="user" if session_name else None,
        tmux_target=ev.get("tmux_target"),
        overwrite=("tmux_target",),
    )
    touch(conn, sid, ts)
    pid, pstart, boot = ev.get("agent_pid"), ev.get("agent_proc_start"), ev.get("boot_id")

    if name == "SessionStart":
        conn.execute("UPDATE sessions SET source=? WHERE session_id=?", (ev.get("source"), sid))
        set_live(conn, sid)
        set_activity(conn, sid, "idle", ts)
        open_run(conn, sid, pid, pstart, boot, ev.get("launch_token"), ts)
        prev_sid = None
        if pid is not None and pstart is not None:
            # this process's current conversation, kept per process (pid and start), so /clear knows exactly which
            # conversation it replaces, whatever other processes did meanwhile
            key = f"proc_conv_{int(pid)}_{int(pstart)}"
            r = conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
            prev_sid = r[0] if r and r[0] != sid else None
            if r is None and ev.get("source") == "clear":   # a process started before this was kept: its latest event
                p = conn.execute(
                    "SELECT e.session_id FROM events e WHERE e.session_id<>? AND e.session_id IN"
                    " (SELECT session_id FROM runs WHERE pid=? AND proc_start=?) ORDER BY e.ts DESC, e.rowid DESC LIMIT 1",
                    (sid, int(pid), int(pstart))).fetchone()
                prev_sid = p[0] if p else None
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (key, sid))
        if ev.get("source") == "clear" and prev_sid:
            # /clear: the same process goes on under a new id. A worker's Remote Control record goes with it, or the
            # new id would resume with the project setting (control.remote_of). Claude Code ends the old id first,
            # so its run may be closed already: the previous id is found by the process, open or not. Only /clear:
            # a /resume opens another conversation, which is not this worker.
            conn.execute("INSERT OR IGNORE INTO kv(key, value) SELECT ?, value FROM kv WHERE key=?",
                         (f"remote_control_{sid}", f"remote_control_{prev_sid}"))
            conn.execute("INSERT OR IGNORE INTO kv(key, value) SELECT ?, value FROM kv WHERE key=?",
                         (f"tier_{sid}", f"tier_{prev_sid}"))      # the same process keeps its model and effort
            conn.execute("INSERT OR IGNORE INTO kv(key, value) SELECT ?, value FROM kv WHERE key=?",
                         (f"tier_pending_{sid}", f"tier_pending_{prev_sid}"))   # and a tier switch still waiting:
            conn.execute("DELETE FROM kv WHERE key=?", (f"tier_pending_{prev_sid}",))   # moved, not left armed
            conn.execute("INSERT OR IGNORE INTO kv(key, value) SELECT ?, value FROM kv WHERE key=?",
                         (f"desk_follows_{sid}", f"desk_follows_{prev_sid}"))   # a desk still follows its role, or not
            g = conn.execute("SELECT value FROM kv WHERE key=?", (f"guard_{prev_sid}",)).fetchone()
            if g:                         # its guard rules and launch blocks, but never a one-time rewrite approval:
                try:                      # that belongs to the session it was given for
                    gv = {**json.loads(g[0]), "rewrite_item": None}
                    conn.execute("INSERT OR IGNORE INTO kv(key, value) VALUES (?, ?)", (f"guard_{sid}", json.dumps(gv)))
                except (ValueError, TypeError):
                    pass
        if pid is not None and pstart is not None:
            # /clear starts a new session id inside the same process: the old id's run is over.
            for run in conn.execute(
                "SELECT run_id, session_id FROM runs WHERE ended_at IS NULL AND pid=? AND proc_start=?"
                " AND session_id<>?", (int(pid), int(pstart), sid),
            ).fetchall():
                close_run(conn, run["run_id"], ts)
                if not open_runs(conn, run["session_id"]):
                    if _status(conn, run["session_id"])[0] == "live":
                        set_ended(conn, run["session_id"], "ended", ev.get("source") or "replaced", ts)
        return True

    if name == "SessionEnd":
        for run in open_runs(conn, sid):
            if pid is None or run["pid"] == int(pid):
                close_run(conn, run["run_id"], ts)
        if before != "killed":
            set_ended(conn, sid, "ended", ev.get("source"), ts)
        return True

    # Every other event is evidence of life, when it comes with a process to check.
    if before in ("ended", "lost") and pid is not None and (ended_at is None or ts > ended_at):
        set_live(conn, sid)
    if before != "killed":
        open_run(conn, sid, pid, pstart, boot, ev.get("launch_token"), ts)

    activity = ACTIVITY_BY_EVENT.get(name)
    if name == "Notification":
        kind = payload.get("notification_type")
        activity = {"permission_prompt": "waiting", "idle_prompt": "idle"}.get(kind)
    if activity and _status(conn, sid)[0] == "live":
        set_activity(conn, sid, activity, ts)
    return True
