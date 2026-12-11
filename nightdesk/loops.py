"""Open loops: mail that expects something back.

When the chief mails a session, or the owner writes to one from the page, the answer should
come back. Nightdesk watches each such message, for free, until the recipient mails the chief.
If instead the recipient finishes its turn without answering, stops at a question, stops
running, or stays busy a long time, the chief is told at once, so nothing waits unseen in a
session nobody is looking at. A loop tied to a board item shows on that item.

Mail sent with --fyi expects nothing and opens no loop. Broadcasts and mail to the chief do not
either: the chief is the one who would be told.
"""
from __future__ import annotations

import re
import time
from datetime import datetime

from . import board, ledger, mail
from .db import DB

FINISH_GRACE = 45          # seconds after a Stop before a turn counts as finished without an answer
WAIT_AFTER = 120           # seconds at a question before the chief is told
QUIET_AFTER = 90 * 60      # still busy this long after the mail: the chief is told once
ITEM_REF = re.compile(r"\bitem (\d{1,7})\b", re.I)
STATES = {"open": "waiting for its answer", "answered": "answered", "finished": "finished without answering",
          "waiting": "stopped at a question", "stopped": "stopped running", "quiet": "still busy, no answer yet"}


def _ts(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _kv(db: DB, key: str) -> str | None:
    r = db.query("SELECT value FROM kv WHERE key=?", (key,))
    return r[0][0] if r else None


def _put(db: DB, key: str, value) -> None:
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, str(value)))


def item_of(db: DB, m) -> int | None:
    """The board item a message is about: the one it was sent with, else the first one the
    chief's own words name ("item 23"), if that item exists."""
    if m["item_id"] is not None:
        return m["item_id"]
    hit = ITEM_REF.search(m["text"] or "")
    if hit and db.query("SELECT 1 FROM items WHERE id=?", (int(hit.group(1)),)):
        return int(hit.group(1))
    return None


def open_new(db: DB, chief: str | None) -> list[int]:
    """Open a loop for each newly delivered message that expects an answer. The first run only
    sets the starting point, so older mail is never reported."""
    start = _kv(db, "loops_from")
    top = db.query("SELECT COALESCE(MAX(id), 0) FROM messages")[0][0]
    if start is None:
        _put(db, "loops_from", top)
        return []
    rows = db.query("SELECT * FROM messages WHERE id > ? AND state='delivered' AND fyi=0 AND to_session_id IS NOT ?"
                    " ORDER BY id", (int(start), chief))
    opened = []
    with db as conn:
        for m in rows:
            mine = (m["sender"] == chief and m["kind"] == "mail") or (m["sender"] == "owner" and m["kind"] == "reply")
            if mine and chief is not None:
                conn.execute("INSERT OR IGNORE INTO loops(message_id, to_session_id, sender, item_id, opened_at, state)"
                             " VALUES (?,?,?,?,?,'open')",
                             (m["id"], m["to_session_id"], m["sender"], item_of(db, m), m["delivered_at"] or m["ts"]))
                opened.append(m["id"])
    # Move past delivered mail only: a queued message is looked at again once it is delivered.
    queued = db.query("SELECT MIN(id) FROM messages WHERE id > ? AND state='queued'", (int(start),))[0][0]
    _put(db, "loops_from", (queued - 1) if queued else top)
    return opened


def _close(db: DB, mid: int, state: str, answer_id: int | None = None) -> None:
    with db as conn:
        conn.execute("UPDATE loops SET state=?, closed_at=?, answer_id=? WHERE message_id=? AND state='open'",
                     (state, ledger.now_iso(), answer_id, mid))


def check(db: DB, chief: str | None, now: float | None = None) -> list[dict]:
    """Close each open loop that has an outcome. Returns the ones the chief must hear about."""
    now = time.time() if now is None else now
    told = []
    for lp in db.query("SELECT l.*, m.text FROM loops l JOIN messages m ON m.id=l.message_id WHERE l.state='open'"
                       " ORDER BY l.message_id"):
        sid, opened = lp["to_session_id"], _ts(lp["opened_at"]) or now
        ans = db.query("SELECT id FROM messages WHERE sender=? AND to_session_id=? AND id > ? ORDER BY id LIMIT 1",
                       (sid, chief, lp["message_id"])) if chief else []
        if ans:
            _close(db, lp["message_id"], "answered", ans[0]["id"])
            continue
        s = db.query("SELECT status, activity, activity_at FROM sessions WHERE session_id=?", (sid,))
        state = None
        if not s or s[0]["status"] in ("ended", "lost", "killed"):
            state = "stopped"
        elif s[0]["activity"] == "waiting" and (_ts(s[0]["activity_at"]) or now) >= opened \
                and now - (_ts(s[0]["activity_at"]) or now) >= WAIT_AFTER:
            state = "waiting"
        elif s[0]["activity"] == "idle":
            stops = [t for t in (_ts(r["ts"]) for r in db.query(
                "SELECT ts FROM events WHERE session_id=? AND event='Stop' ORDER BY id DESC LIMIT 5", (sid,)))
                if t is not None and t >= opened]
            if stops and now - max(stops) >= FINISH_GRACE:
                state = "finished"
        if state is None and now - opened >= QUIET_AFTER:
            state = "quiet"
        if state:
            _close(db, lp["message_id"], state)
            told.append({**dict(lp), "state": state})
    return told


def _line(db: DB, lp: dict) -> str:
    who = mail.label(db, lp["to_session_id"])
    about = f" about item {lp['item_id']}" if lp["item_id"] else ""
    if lp["sender"] == "owner":
        quote = " ".join((lp["text"] or "").split())
        quote = quote[:80] + ("…" if len(quote) > 80 else "")
        cause = f'the owner wrote to {who} directly ("{quote}")'
    else:
        cause = f"your mail{about} to {who}"
    return {
        "finished": f"{who} finished its turn after {cause} and has not answered you. Read it: nd read {who} --turns 1",
        "waiting": f"{who} stopped at a question after {cause}. The owner has been notified of the question.",
        "stopped": f"{who} stopped running after {cause}.",
        "quiet": f"{who} is still busy {QUIET_AFTER // 60} minutes after {cause}, with no answer yet.",
    }[lp["state"]]


def tell(db: DB, chief: str | None, told: list[dict]) -> str | None:
    if not told or chief is None:
        return None
    text = ("Open loops. " + " ".join(f"({i}) {_line(db, lp)}" for i, lp in enumerate(told, 1)) +
            " Close each one: if the owner must act, add it to the board with --follows and the item number; "
            "if the session needs a nudge, mail it; if all is well, reply with one line.")
    mail.send(db, chief, text, sender="board", kind="clock")
    return text


def run(db: DB, now: float | None = None) -> dict:
    """One pass, from the clock: open new loops, close finished ones, tell the chief."""
    chief = board.chief_session(db)
    opened = open_new(db, chief)
    told = check(db, chief, now)
    return {"opened": len(opened), "told": len(told), "mail": bool(tell(db, chief, told))}


def for_items(db: DB, ids: list[int]) -> dict[int, list[dict]]:
    """Each item's loops, newest first, for the board."""
    if not ids:
        return {}
    out: dict[int, list[dict]] = {}
    q = ",".join("?" * len(ids))
    for r in db.query(f"SELECT * FROM loops WHERE item_id IN ({q}) ORDER BY message_id DESC", ids):
        out.setdefault(r["item_id"], []).append({
            "to": r["to_session_id"], "to_name": mail.label(db, r["to_session_id"]), "state": r["state"],
            "words": STATES[r["state"]], "opened_at": r["opened_at"], "closed_at": r["closed_at"]})
    return out
