"""Notifications: what is worth one, what it may say, and when it may be sent.

A notification carries a title, a short summary and a link to the page. A line from a private
workspace is shown only as "something waits in <workspace>". Quiet hours hold every channel;
what arrived meanwhile goes out as one notice when they end. Channels are in
`nightdesk.channels`."""
from __future__ import annotations

import time
from urllib.parse import urlparse

from . import clock
from .channels import CHANNELS
from .db import DB

MAX_LINES = 4
KEEP_NOTICES = 500


def quiet(db: DB, now: float | None = None) -> bool:
    return clock.get(db, "quiet") == "1" and clock.in_window(clock.get(db, "quiet_start"), clock.get(db, "quiet_end"), now)


def absolute(db: DB, link: str) -> str:
    origin = clock.get(db, "page_origin")
    return origin.rstrip("/") + link if origin and link.startswith("/") else link


def remember_origin(db: DB, origin: str | None) -> None:
    u = urlparse(origin or "")
    if u.scheme in ("http", "https") and u.netloc:
        clock.put(db, "page_origin", f"{u.scheme}://{u.netloc}")


def send(db: DB, title: str, body: str, link: str = "/#chief", *, tag: str = "nightdesk", now: float | None = None) -> dict:
    """Send on every configured channel and record it. The caller has already decided it may."""
    now = time.time() if now is None else now
    results, total = [], 0
    for ch in CHANNELS:
        if not ch.configured(db):
            continue
        try:
            n, detail = ch.send(db, title, body, absolute(db, link), tag=tag)
        except Exception as e:          # one broken channel never stops the others
            n, detail = 0, f"failed: {e!r}"
        total += n
        results.append({"channel": ch.name, "sent": n, "detail": detail})
    detail = "; ".join(f"{r['channel']}: {r['sent']} sent" + (f" ({r['detail']})" if r["detail"] else "") for r in results)
    with db as conn:
        conn.execute("INSERT INTO notices(at, title, body, sent, detail) VALUES (?,?,?,?,?)",
                     (now, title, body, total, detail or "no channel is set up"))
        conn.execute("DELETE FROM notices WHERE id <= (SELECT MAX(id) FROM notices) - ?", (KEEP_NOTICES,))
    return {"sent": total, "channels": results}


def _line(db: DB, item) -> str:
    if item["workspace_id"] is not None:
        w = db.query("SELECT name, private FROM workspaces WHERE id=?", (item["workspace_id"],))
        if w and w[0]["private"]:
            return f"Something in {w[0]['name']} needs you."
    return item["summary"]


def compose(db: DB, rows, held: bool) -> tuple[str, str]:
    asks = [r for r in rows if r["kind"] in ("decision", "rule")]
    notes = [r for r in rows if r["kind"] == "note"]
    if len(rows) == 1 and rows[0]["created_by"] == "news":
        return ("Morning brief" if not held else "While it was quiet: morning brief"), \
            rows[0]["summary"].removeprefix("Morning brief: ")
    if len(rows) == 1:
        title = "Waiting on you" if asks else "A note on the whiteboard"
    else:
        bits = ([f"{len(asks)} waiting on you"] if asks else []) + ([f"{len(notes)} note" + ("s" if len(notes) > 1 else "")] if notes else [])
        title = " · ".join(bits)
    if held:
        title = "While it was quiet: " + title[0].lower() + title[1:]
    lines = list(dict.fromkeys(_line(db, r) for r in rows))
    body = "\n".join(lines[:MAX_LINES]) + (f"\nand {len(lines) - MAX_LINES} more" if len(lines) > MAX_LINES else "")
    return title, body


def scan(db: DB, now: float | None = None) -> dict | None:
    """Called by the clock. Notifies about whiteboard lines added since the last scan that still
    need the owner: decisions, rule proposals and sticky notes."""
    now = time.time() if now is None else now
    top = db.query("SELECT COALESCE(MAX(id), 0) FROM items")[0][0]
    last = clock.get(db, "notify_last_item")
    if last == "":                       # first run: nothing that was already there is news
        clock.put(db, "notify_last_item", top)
        return None
    last = int(last)
    if top <= last:
        return None
    if clock.get(db, "notify") != "1":
        clock.put(db, "notify_last_item", top)
        return None
    if quiet(db, now):
        clock.put(db, "notify_held", "1")
        return None                      # held, not lost: sent when quiet hours end
    held = clock.get(db, "notify_held") == "1"
    rows = db.query("SELECT * FROM items WHERE id > ? AND id <= ? AND state='open' AND kind IN ('decision','rule','note')"
                    " ORDER BY id", (last, top))
    clock.put(db, "notify_last_item", top)
    clock.put(db, "notify_held", "0")
    if not rows:
        return None
    title, body = compose(db, rows, held)
    return send(db, title, body, "/#chief", tag="waiting", now=now)


def recent(db: DB, limit: int = 20) -> list[dict]:
    return [dict(r) for r in db.query("SELECT * FROM notices ORDER BY id DESC LIMIT ?", (limit,))]


def _ping(db: DB, sid: str, body: str, now: float) -> None:
    """One question's notification: its session and its telling line, or only the workspace when it is private."""
    from . import mail, queries
    w = db.query(f"SELECT w.name, w.private FROM sessions s JOIN workspaces w ON w.id = {queries.SESSION_WS}"
                 " WHERE s.session_id=?", (sid,))
    if w and w[0]["private"]:
        title, body = "A question is waiting", f"A session in {w[0]['name']} needs you."
    else:
        title = f"{mail.label(db, sid)} needs you"
    send(db, title, body, f"/#q={sid}", tag="q-" + sid, now=now)


def questions(db: DB, now: float | None = None) -> int:
    """One notification for each question a session has left on screen for a little while.
    Quiet hours hold it; if it is still there when they end, it is sent then."""
    from . import board, prompts
    now = time.time() if now is None else now
    if clock.get(db, "notify") != "1" or clock.get(db, "notify_questions") != "1" or quiet(db, now):
        return 0
    n = 0
    for r in prompts.due(db, now):
        sid = r["session_id"]
        own = db.query("SELECT id FROM items WHERE own_window=1 AND kind='decision' AND state='open' AND session_id=?",
                       (sid,))
        if own and board.own_window_question(db, own[0]["id"]) in (None, prompts.identity(r["text"], r["options"])):
            prompts.mark_notified(db, sid)   # the question its own-window ask stands for was notified as a board
            continue                         # line: one wait, one message. Another step is its own.
        _ping(db, sid, prompts.question_line(r["text"]), now)
        prompts.mark_notified(db, sid)
        n += 1
    # A wait nothing could read (prompts.waiting_lines' fallback, the old away-mode note's job) rings once per wait.
    own = {x[0] for x in db.query("SELECT session_id FROM items WHERE own_window=1 AND kind='decision' AND state='open'")}
    for line in prompts.waiting_lines(db, None, skip=own, now=now):
        if line["prompt"] != "unread":
            continue
        key, mark = f"notified_unread_{line['session_id']}", str(line["since"])
        if clock.get(db, key) == mark:
            continue
        _ping(db, line["session_id"], "Waiting on something Nightdesk could not read.", now)
        clock.put(db, key, mark)
        n += 1
    return n


def registers(db: DB, now: float | None = None) -> int:
    """One notification for each decision that appears in a project's decision register.
    Quiet hours hold them: they are not marked seen until they can be sent."""
    from . import registers as regs
    now = time.time() if now is None else now
    if clock.get(db, "notify") != "1" or quiet(db, now):
        return 0
    n = 0
    for reg, d in regs.new_decisions(db):
        w = db.query("SELECT name, private FROM workspaces WHERE id=?", (reg.get("workspace_id"),)) if reg.get("workspace_id") else []
        if w and w[0]["private"]:
            title, body = "A decision is waiting", f"A decision waits in {w[0]['name']}."
        else:
            title, body = f"{reg['project']}: a decision for you", f"{d['id']} {d['question']}"[:180]
        send(db, title, body, "/#chief", tag="reg-" + reg["repo"], now=now)
        n += 1
    return n
