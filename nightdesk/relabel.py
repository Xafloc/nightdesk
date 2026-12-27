"""A session's name and its parent, changed after the fact (`nd session SESSION --rename NAME | --detach`).

The name is Nightdesk's label (sessions.name, name_source 'user'), so it sticks: Claude Code's own name inside the
session is unchanged. A name another desk or running session already has is refused, so mail addressed by name
(mail.resolve) can never reach the wrong session. A desk keeps its desk name: it is its tmux session and how it is
restored. Detaching clears parent_session_id: the session is then filed like any session in its project, not as a
worker of the session that started it.
"""
from . import control
from .control import Refused
from .db import DB
from .moves import _clean_name


def rename(db: DB, data, sid: str, name, by: str) -> str:
    label = _clean_name(name)
    if db.query("SELECT 1 FROM standing st JOIN sessions s ON s.agent = st.agent AND s.agent_session_id = st.agent_session_id"
                " WHERE s.session_id=?", (sid,)):
        raise Refused("That session is a desk; a desk keeps its name (it is its tmux session and how it comes back).")
    taken = db.query("SELECT 1 FROM standing WHERE name=? COLLATE NOCASE UNION ALL SELECT 1 FROM sessions"
                     " WHERE name=? COLLATE NOCASE AND status IN ('live','starting') AND session_id != ?", (label, label, sid))
    if taken:
        raise Refused(f"{label!r} is already a desk's or a running session's name; mail by that name would be ambiguous.")
    with db as conn:
        conn.execute("UPDATE sessions SET name=?, name_source='user' WHERE session_id=?", (label, sid))
    control.log_action(data, f"session {sid} named {label!r} by {by}")
    return label


def detach(db: DB, data, sid: str, by: str) -> dict:
    """Make a worker the owner's: clear its parent, and its worker Remote Control record, so it resumes with the
    project's setting (control.remote_of). A worker with no parent (a night task the owner queued, a review or
    handoff the owner started) still has the record cleared. {"detached": had a parent, "remote": record cleared}."""
    had = db.query("SELECT parent_session_id FROM sessions WHERE session_id=?", (sid,))
    if not had:
        raise Refused("There is no such session.")
    from . import guard
    with db as conn:
        remote = conn.execute("DELETE FROM kv WHERE key=?", (f"remote_control_{sid}",)).rowcount > 0
        # owner, item 620: the owner's takeover lifts the launch's own limits; a session detaching itself (or another)
        # lifts nothing, or a night task could free itself to push
        blocks = guard.lift_blocks(conn, sid, data) if by == "owner" else False
        if had[0]["parent_session_id"]:
            conn.execute("UPDATE sessions SET parent_session_id=NULL WHERE session_id=?", (sid,))
    if blocks:
        control.log_action(data, f"session {sid} taken over by {by}: its launch's limits lifted")
    if not had[0]["parent_session_id"]:
        return {"detached": False, "remote": remote, "blocks": blocks}
    control.log_action(data, f"session {sid} detached from {had[0]['parent_session_id']} by {by}")
    return {"detached": True, "remote": remote, "blocks": blocks}
