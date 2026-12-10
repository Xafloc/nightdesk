"""Saying something to a session.

A reply from the owner is typed into the session's own input box, but only
when the session is idle: typing into a permission prompt could answer it.
Otherwise the message waits in the queue and is delivered when the session
next goes idle. The `messages` table is the record of everything sent.
"""
from __future__ import annotations

import re

from . import control, ledger, tmuxctl
from .db import DB

MAX_CHARS = 20_000
# A numbered choice list on screen means a dialog has the keyboard, not the input box.
DIALOG = re.compile(r"^\s*[❯>]\s*\d+\.\s", re.M)


def send(db: DB, to_sid: str, text: str, *, sender: str = "owner", kind: str = "reply") -> int:
    text = (text or "").strip()
    if not text:
        raise control.Refused("There is nothing to send.")
    if len(text) > MAX_CHARS:
        raise control.Refused(f"That message is over {MAX_CHARS:,} characters.")
    if not db.query("SELECT 1 FROM sessions WHERE session_id=?", (to_sid,)):
        raise control.Refused("There is no such session.")
    with db as conn:
        cur = conn.execute("INSERT INTO messages(ts, sender, to_session_id, kind, text, state) VALUES (?,?,?,?,?,'queued')",
                           (ledger.now_iso(), sender, to_sid, kind, text))
        return cur.lastrowid


def _hold(db: DB, msg_id: int, why: str):
    with db as conn:
        conn.execute("UPDATE messages SET note=? WHERE id=? AND note IS NOT ?", (why, msg_id, why))


def deliver(db: DB, tmux: tmuxctl.Tmux, adapters: dict) -> int:
    """Deliver the oldest queued message of each idle session. One per session per pass,
    so each lands as its own turn."""
    delivered = 0
    seen: set[str] = set()
    for m in db.query("SELECT m.*, s.agent, s.status, s.activity FROM messages m JOIN sessions s"
                      " ON s.session_id = m.to_session_id WHERE m.state='queued' ORDER BY m.id"):
        sid = m["to_session_id"]
        if sid in seen:
            continue
        seen.add(sid)
        if m["status"] != "live":
            _hold(db, m["id"], "The session is not running. It will be delivered when it is resumed.")
            continue
        if m["activity"] != "idle":
            _hold(db, m["id"], "The session is busy or waiting on a prompt. It will be delivered when it is idle.")
            continue
        try:
            _, pane = control.prove(db, tmux, adapters[m["agent"]], sid)
        except (control.Refused, KeyError) as e:
            why = str(e)
            if "not running inside Nightdesk" in why:
                why = ("This session runs outside Nightdesk, so nothing can be typed into it. "
                       "Move it into Nightdesk and the message will be delivered.")
            _hold(db, m["id"], why)
            continue
        if DIALOG.search(tmux.capture(pane.pane_id, 30)):
            _hold(db, m["id"], "A dialog is open in the session. It will be delivered when the dialog is closed.")
            continue
        try:
            tmux.paste_and_enter(pane.pane_id, m["text"])
        except tmuxctl.TmuxError as e:
            _hold(db, m["id"], f"tmux could not type it: {e}")
            continue
        with db as conn:
            conn.execute("UPDATE messages SET state='delivered', delivered_at=?, note=NULL WHERE id=?",
                         (ledger.now_iso(), m["id"]))
            # The session is about to work; do not hand it a second message before it reports back.
            ledger.set_activity(conn, sid, "working", ledger.now_iso())
        delivered += 1
    return delivered


def pending(db: DB, sid: str) -> list[dict]:
    return [dict(r) for r in db.query(
        "SELECT id, ts, text, note FROM messages WHERE to_session_id=? AND state='queued' ORDER BY id", (sid,))]


def cancel(db: DB, msg_id: int) -> bool:
    with db as conn:
        return conn.execute("UPDATE messages SET state='cancelled' WHERE id=? AND state='queued'", (msg_id,)).rowcount == 1
