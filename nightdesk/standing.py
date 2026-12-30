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


def remote_allowed(row) -> bool:
    """A desk gets Remote Control only when its own column and `[launch] remote_control` are both on: the column
    defaults to on, so the setting must be able to turn it off. A config that cannot be read allows nothing."""
    if not row["remote_control"]:
        return False
    try:
        from . import config, paths
        return bool(config.load(paths.config_dir()).remote_control)
    except BaseException:                 # config.load exits on a bad host setting: never on by default
        return False


def add(db: DB, agent: str, agent_session_id: str, name: str, cwd: str, remote_control: bool = True,
        role: str | None = None, by_owner: bool = False):
    """`by_owner`: the owner made it a desk on the signed-in page, which lifts its launch's own limits (owner, item
    620). Never from a terminal or a session: nothing there proves it is the owner."""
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
        from . import ids                 # a desk now: its worker record goes when the desk may have Remote Control;
        k = f"remote_control_{ids.session_id(agent, agent_session_id)}"   # a desk set off keeps an "off" record, so
        if remote_control:                # it stays off after /clear or nd standing rm (control.remote_of)
            conn.execute("DELETE FROM kv WHERE key=?", (k,))
        else:
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, '0')", (k,))
        lifted = False
        if by_owner:                      # the owner's takeover lifts its launch's own limits (owner, item 620)
            from . import guard
            lifted = guard.lift_blocks(conn, ids.session_id(agent, agent_session_id))
    return lifted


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
                from . import guard, ids, tiers  # every block its launch had, and the guard rules, as control.resume
                rsid = ids.session_id(row["agent"], asid)
                rules = guard.resume_rules(db, rsid, row["agent"], getattr(adapter, "typed", True) is not False,
                                           row["cwd"])
                waiting = tiers.switch_opts(db, rsid)
                opts = {**tiers.resume_opts(db, rsid, row["agent"]), **waiting}   # and a waiting switch, once
                argv = adapter.resume_argv(asid, name=name, remote_control=remote_allowed(row), **rules, **opts)
                tmux.new_session(
                    tname, row["cwd"],
                    claude_token.wrap(argv) if row["agent"] == "claude" else argv,   # never another agent
                    env={"NIGHTDESK_LAUNCH_TOKEN": token, "NIGHTDESK_SESSION_NAME": name, **_session_env(db)})
                tiers.started(db, rsid, waiting)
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
FULL_SCOPE = "Remote Control requires a full-scope login"     # a session on the long-lived token
RECONNECT_EVERY = 600
_last_reconnect: dict[str, float] = {}

# Claude Code's own "Remote Control isn't connected" box (Continue / Disconnect this session). It asks
# nothing that matters: Esc closes it ("esc to close") and changes nothing. Read from the bottom only.
RC_DIALOG_AFTER = 60     # seconds on screen before Nightdesk closes it, so the owner can read one they opened
_rc_seen: dict[str, float] = {}


def rc_dialog(screen: str) -> bool:
    """True only for the exact shape of that box as the last thing on screen."""
    lines = [l.strip() for l in screen.splitlines() if l.strip()][-8:]
    if not lines or "esc to close" not in lines[-1]:
        return False
    text = "\n".join(lines)
    return ("Remote Control isn't connected" in text and "Disconnect this session" in text
            and any(l.startswith("\u276f") and l[1:].strip() == "Continue" for l in lines)
            and not any(w in text for w in ("Yes", "No,", "Allow", "allow")))


def _live(adapters: dict):
    """(agent_session_id, info) for every live session of an agent whose screen Nightdesk reads (Claude Code)."""
    for adapter in adapters.values():
        if getattr(adapter, "typed", True) is not False:
            yield from adapter.live().items()


def close_rc_dialogs(tmux: tmuxctl.Tmux, adapters: dict, now: float | None = None) -> list[str]:
    """Press Esc in a Remote Control box that has stayed on screen RC_DIALOG_AFTER seconds. Nothing else."""
    from . import control
    now = time.time() if now is None else now
    closed, seen = [], set()
    for asid, info in _live(adapters):
        pane = tmux.pane_for_pid(info.pid)
        if pane is None or not rc_dialog(tmux.capture(pane.pane_id, 30)):
            continue
        seen.add(asid)
        first = _rc_seen.setdefault(asid, now)
        if now - first < RC_DIALOG_AFTER:
            continue
        if not rc_dialog(tmux.capture(pane.pane_id, 30)):       # read again just before the key
            continue
        tmux.send_key(pane.pane_id, "Escape")
        _rc_seen.pop(asid, None)
        control.log_action(_data_dir(), f"remote-control dialog closed session={asid}")
        closed.append(asid)
    for k in [k for k in _rc_seen if k not in seen]:
        _rc_seen.pop(k, None)
    return closed


def remote_tick(db: DB, tmux: tmuxctl.Tmux, adapters: dict, now: float | None = None) -> dict:
    out = {}
    for name, fn in (("dialogs", lambda: close_rc_dialogs(tmux, adapters, now)),
                     ("reconnect", lambda: reconnect_remote(db, tmux, adapters, now))):
        try:
            out[name] = fn()
        except Exception as e:      # one failing never stops the other
            out[name] = f"error: {e!r}"
    return out


def reconnect_remote(db: DB, tmux: tmuxctl.Tmux, adapters: dict, now: float | None = None) -> list[str]:
    """Standing sessions that should have Remote Control but lost it.

    A resumed session can only reattach to its old Remote Control link for a few hours; after
    that its screen says to run /remote-control. Nightdesk types that slash command for it,
    only when the session is idle, its input box is empty and no dialog is open, and at most
    once every ten minutes per session. It runs inside Claude Code and costs no tokens.
    Never for a session running on the long-lived token: Claude Code refuses it Remote Control
    (and, in a session that had a link, opens a dialog instead)."""
    from . import claude_token, control, procs
    now = time.time() if now is None else now
    done = []
    for row in rows(db):
        if not remote_allowed(row):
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
        on_token = procs.env_has(info.pid, claude_token.VAR)
        if on_token:
            continue
        screen = tmux.capture(pane.pane_id, 60)
        # A resumed conversation redraws its history, refusals included, so the refusal on screen counts only
        # where the environment cannot be read (macOS); there the variable itself is the answer.
        if DISCONNECTED not in screen or (on_token is None and FULL_SCOPE in screen) or rc_dialog(screen) \
                or control.dialog_open(screen) \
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
