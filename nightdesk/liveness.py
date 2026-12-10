"""Liveness is a poll, never an event.

SessionEnd does not fire on a crash, a kill or a reboot, so every few seconds
we ask two witnesses: the agent's own record of what is running, and /proc.
"""
from __future__ import annotations

from . import ledger, procs
from .db import DB


def poll(db: DB, adapters: dict, *, alive=procs.alive, boot_id=procs.boot_id) -> dict:
    ts = ledger.now_iso()
    boot = boot_id()
    witnessed: dict[tuple[str, str], object] = {}
    for adapter in adapters.values():
        try:
            for asid, info in adapter.live().items():
                witnessed[(adapter.name, asid)] = info
        except Exception:
            continue  # a witness with no opinion; the pid check below still runs

    revived = lost = 0
    with db as conn:
        live_pids: dict[tuple[int, int], str] = {}
        for (agent, asid), info in witnessed.items():
            sid, _ = ledger.ensure_session(
                conn, agent, asid, cwd=info.cwd,
                name=info.name, name_source="agent" if info.name else None)
            if info.name:
                conn.execute(
                    "UPDATE sessions SET name=?, name_source='agent' WHERE session_id=?"
                    " AND name_source IS NOT 'user'", (info.name, sid))
            live_pids[(info.pid, info.proc_start)] = sid
            status = conn.execute("SELECT status FROM sessions WHERE session_id=?", (sid,)).fetchone()[0]
            new_run = ledger.open_run(conn, sid, info.pid, info.proc_start, boot, None, ts)
            # A killed or ended session comes back only with a process we have not seen before.
            if status == "lost" or (status in ("ended", "killed", "starting") and new_run):
                ledger.set_live(conn, sid)
                ledger.touch(conn, sid, ts)
                revived += 1
                status = "live"
            if status == "live":
                # The agent's own word on busy or idle is fresher than the last hook event.
                conn.execute(
                    "UPDATE sessions SET activity=?, activity_at=? WHERE session_id=?"
                    " AND activity IS NOT ?", (info.activity, ts, sid, info.activity))
            conn.execute("UPDATE standing SET attempts=0, last_error=NULL WHERE agent_session_id=?"
                         " AND attempts<>0", (asid,))

        for run in ledger.open_runs(conn):
            sid = run["session_id"]
            carried_by = live_pids.get((run["pid"], run["proc_start"]))
            if carried_by is not None and carried_by != sid:
                ledger.close_run(conn, run["run_id"], ts)   # same process, new session id (/clear)
            elif alive(run["pid"], run["proc_start"], run["boot_id"]) is False:
                ledger.close_run(conn, run["run_id"], ts)

        for row in conn.execute(
            "SELECT session_id FROM sessions s WHERE status='live' AND NOT EXISTS"
            " (SELECT 1 FROM runs r WHERE r.session_id=s.session_id AND r.ended_at IS NULL)"
        ).fetchall():
            if ledger.mark_lost(conn, row["session_id"], ts):
                lost += 1
    return {"witnessed": len(witnessed), "revived": revived, "lost": lost}
