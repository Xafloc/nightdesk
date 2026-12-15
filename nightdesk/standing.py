"""Standing sessions: the conversations Nightdesk brings back after a reboot.

The `standing` table is the only list. Restore runs once when the server
starts, and on request (`nd standing up`). It does not run on a timer, so a
session the owner closed on purpose stays closed until the next boot.
"""
from __future__ import annotations

import os
import re
import secrets
import time

from . import claude_token, ledger, tmuxctl
from .db import DB

MAX_ATTEMPTS = 3


def _session_env(db: DB) -> dict:
    from .updates import session_env      # lazily: updates imports control, which imports this
    return session_env(db)


def add(db: DB, agent: str, agent_session_id: str, name: str, cwd: str, remote_control: bool = True,
        role: str | None = None):
    tmuxctl.session_name(name)  # validates the name
    if name.startswith("-"):
        raise ValueError("A standing session's name cannot start with a dash.")
    with db as conn:
        pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM standing").fetchone()[0]
        conn.execute(
            "INSERT INTO standing(agent_session_id, agent, name, cwd, remote_control, position, role)"
            " VALUES (?,?,?,?,?,?,?) ON CONFLICT(agent_session_id) DO UPDATE SET name=excluded.name,"
            " cwd=excluded.cwd, remote_control=excluded.remote_control, attempts=0, last_error=NULL,"
            " role=COALESCE(standing.role, excluded.role)",
            (agent_session_id, agent, name, cwd, int(remote_control), pos, role))
        ledger.ensure_session(conn, agent, agent_session_id, status_if_new="ended", cwd=cwd,
                              name=name, name_source="user", overwrite=("name", "name_source"))


def remove(db: DB, key: str) -> int:
    with db as conn:
        return conn.execute("DELETE FROM standing WHERE agent_session_id=? OR name=?", (key, key)).rowcount


def rows(db: DB) -> list:
    return db.query("SELECT * FROM standing ORDER BY position, name")


def restore(db: DB, tmux: tmuxctl.Tmux, adapters: dict, log=print) -> list[dict]:
    """Start every standing session that is not already running. Returns one result per row."""
    results = []
    live = {}
    for adapter in adapters.values():
        live.update({(adapter.name, asid): info for asid, info in adapter.live().items()})
    for row in rows(db):
        asid, name = row["agent_session_id"], row["name"]
        tname = tmuxctl.session_name(name)
        res = {"name": name, "agent_session_id": asid}
        adapter = adapters.get(row["agent"])
        if adapter is None:
            res.update(action="skipped", reason=f"no adapter for agent '{row['agent']}'")
        elif (row["agent"], asid) in live:
            res.update(action="running", reason=f"already running as pid {live[(row['agent'], asid)].pid}")
        elif tmux.has(tname):
            res.update(action="running", reason=f"tmux session {tname} exists")
        elif not os.path.isdir(row["cwd"]):
            res.update(action="failed", reason=f"folder is missing: {row['cwd']}")
        elif row["attempts"] >= MAX_ATTEMPTS:
            res.update(action="gave_up",
                       reason=f"{row['attempts']} starts did not stay up; run `nd standing reset` to retry")
        else:
            token = secrets.token_hex(8)
            try:
                tmux.new_session(
                    tname, row["cwd"],
                    claude_token.wrap(adapter.resume_argv(asid, name=name, remote_control=bool(row["remote_control"]))),
                    env={"NIGHTDESK_LAUNCH_TOKEN": token, "NIGHTDESK_SESSION_NAME": name, **_session_env(db)})
                res.update(action="started", reason=f"tmux session {tname}")
            except Exception as e:
                res.update(action="failed", reason=str(e))
            with db as conn:
                # Counted now, cleared by the liveness poll once the session is seen alive.
                conn.execute(
                    "UPDATE standing SET attempts=attempts+1, last_attempt=?, last_error=?"
                    " WHERE agent_session_id=?",
                    (ledger.now_iso(), None if res["action"] == "started" else res["reason"], asid))
        log(f"standing {name}: {res['action']} ({res['reason']})")
        results.append(res)
    return results


DISCONNECTED = "Remote Control disconnected"
RECONNECT_EVERY = 600
_last_reconnect: dict[str, float] = {}


def reconnect_remote(db: DB, tmux: tmuxctl.Tmux, adapters: dict, now: float | None = None) -> list[str]:
    """Standing sessions that should have Remote Control but lost it.

    A resumed session can only reattach to its old Remote Control link for a few hours; after
    that its screen says to run /remote-control. Nightdesk types that slash command for it,
    only when the session is idle, its input box is empty and no dialog is open, and at most
    once every ten minutes per session. It runs inside Claude Code and costs no tokens."""
    from . import control
    now = time.time() if now is None else now
    done = []
    for row in rows(db):
        if not row["remote_control"]:
            continue
        adapter = adapters.get(row["agent"])
        info = adapter.live().get(row["agent_session_id"]) if adapter else None
        if info is None or info.remote_control or info.activity != "idle":
            continue
        if now - _last_reconnect.get(row["agent_session_id"], 0) < RECONNECT_EVERY:
            continue
        pane = tmux.pane_for_pid(info.pid)
        if pane is None:
            continue
        screen = tmux.capture(pane.pane_id, 60)
        if DISCONNECTED not in screen or control.DIALOG.search(screen) \
                or not tmuxctl.input_is_empty(tmux.capture_styled(pane.pane_id)):   # a grey suggestion is not a draft
            continue
        _last_reconnect[row["agent_session_id"]] = now
        tmux.type_command(pane.pane_id, "/remote-control")
        control.log_action(_data_dir(), f"remote-control reconnect desk={row['name']}")
        done.append(row["name"])
    return done


def _data_dir():
    from .paths import data_dir
    return data_dir()
