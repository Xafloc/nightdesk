"""Questions asked only in a session's own window.

A session that ends its turn asking the owner something ("Merge and deploy?") is idle and quiet:
unless the owner happens to open that window, the question waits unseen. Each session is told at
start to put such questions on the whiteboard; this is the safety net for when it does not.

A turn that ended with a question to the owner, left unanswered for WAIT seconds, with no open
board line for that session, is reported to the chief once, who puts it on the board. Free to
detect; only the chief's reply costs.
"""
from __future__ import annotations

import time
from datetime import datetime

from . import board, floor, mail
from .db import DB
from .queries import NOISE_SQL

WAIT = 180


def _ts(iso):
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


def question(text: str | None) -> str | None:
    """The question the reply ends on, if it ends on one."""
    lines = [l.strip().strip("*_> ").strip() for l in (text or "").splitlines() if l.strip()]
    if not lines:
        return None
    last = lines[-1]
    return (last[:240] + ("…" if len(last) > 240 else "")) if last.endswith("?") else None


def _kv(db, key):
    r = db.query("SELECT value FROM kv WHERE key=?", (key,))
    return r[0][0] if r else None


def _put(db, key, value):
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def scan(db: DB, now: float | None = None) -> list[dict]:
    now = time.time() if now is None else now
    start = _kv(db, "asks_from")
    top = db.query("SELECT COALESCE(MAX(id), 0) FROM events")[0][0]
    if start is None:                         # the first run only sets the starting point
        _put(db, "asks_from", top)
        return []
    chief = board.chief_session(db)
    stops = db.query("SELECT id, session_id, ts FROM events WHERE id > ? AND event='Stop' ORDER BY id", (int(start),))
    found, mark = [], int(start)
    for e in stops:
        t = _ts(e["ts"])
        if t is not None and now - t < WAIT:
            break                             # too fresh: looked at again on a later pass
        mark = e["id"]
        sid = e["session_id"]
        if sid == chief:
            continue
        later = db.query("SELECT 1 FROM events WHERE session_id=? AND id > ? AND event IN ('Stop','UserPromptSubmit') LIMIT 1",
                         (sid, e["id"]))
        if later:
            continue                          # answered, or it went on working
        s = db.query(f"SELECT s.status, s.activity, s.transcript_path FROM sessions s WHERE s.session_id=? AND NOT {NOISE_SQL}", (sid,))
        if not s or s[0]["status"] != "live" or s[0]["activity"] != "idle":
            continue
        if db.query("SELECT 1 FROM items WHERE session_id=? AND kind IN ('decision','rule') AND state IN ('open','parked')", (sid,)):
            continue                          # already on the board
        q = question(floor.last_text(s[0]["transcript_path"])) if s[0]["transcript_path"] else None
        if q:
            found.append({"session_id": sid, "name": mail.label(db, sid), "question": q})
    _put(db, "asks_from", mark)
    if found and chief:
        text = ("Asked in its own window, not on the board, and unanswered for 3 minutes or more: " +
                " ".join(f'({i}) {f["name"]}: "{f["question"]}"' for i, f in enumerate(found, 1)) +
                " If it needs the owner, put it on the board with --session NAME (read the session first: "
                "nd read NAME --turns 1). If it does not, reply with one line.")
        mail.send(db, chief, text, sender="board", kind="clock")
    return found
