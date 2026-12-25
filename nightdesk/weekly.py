"""Sunday chores (docs/UPKEEP.md section 5; owner, item 562, decision 4): one schedule and one way of acting, a
board decision, then a command that runs only on the owner's recorded YES, once. The worktree survey is the only
one so far."""
from __future__ import annotations

import time
from datetime import datetime

from .control import Refused
from .db import DB

DAY = 6                    # Sunday
FROM_HOUR = 12             # from noon, so the lines wait for Monday morning


def due(db: DB, what: str, now: float | None = None, claim: bool = True) -> bool:
    """True once per ISO week, on Sunday from noon, for one chore. With `claim` it also claims the week
    (compare-and-set) and says True only to the caller that claimed it; without, it only looks."""
    from .clock import get
    now = time.time() if now is None else now
    t = datetime.fromtimestamp(now)
    if t.weekday() != DAY or t.hour < FROM_HOUR:
        return False
    y, w, _ = t.isocalendar()
    week, key = f"{y}-W{w:02d}", f"weekly_{what}"
    prev = get(db, key)
    if prev == week:
        return False
    if not claim:
        return True
    with db as conn:
        cur = conn.execute("UPDATE kv SET value=? WHERE key=? AND value=?", (week, key, prev)) if prev else \
            conn.execute("INSERT OR IGNORE INTO kv(key, value) VALUES (?,?)", (key, week))
        return cur.rowcount == 1


def yes_ok(db: DB, item_id: int, caller: str, used_key: str, what: str) -> None:
    """`yes_once` without using it up: for work that marks it used (`mark_used`) only once it has happened."""
    from . import board
    if caller not in ("owner", board.chief_session(db)):
        raise Refused(f"Only the chief, or the owner at a terminal, {what}, after the owner's YES.")
    it = db.query("SELECT kind, state, answer FROM items WHERE id=?", (item_id,))
    pressed = db.query("SELECT 1 FROM presses WHERE item_id=? AND action='yes'", (item_id,))
    if not it or it[0]["kind"] != "decision" or it[0]["state"] != "answered" or it[0]["answer"] != "yes" or not pressed:
        raise Refused(f"That needs the owner's YES on board item {item_id}, pressed on the board.")
    if db.query("SELECT 1 FROM kv WHERE key=?", (used_key,)):
        raise Refused(f"Board item {item_id} has already been used.")


def mark_used(db: DB, used_key: str, caller: str) -> None:
    with db as conn:
        conn.execute("INSERT OR IGNORE INTO kv(key, value) VALUES (?, ?)", (used_key, caller))


def yes_once(db: DB, item_id: int, caller: str, used_key: str, what: str) -> None:
    """The owner's YES on a board decision, pressed on the board, from the chief or the owner, not used before."""
    from . import board
    if caller not in ("owner", board.chief_session(db)):
        raise Refused(f"Only the chief, or the owner at a terminal, {what}, after the owner's YES.")
    it = db.query("SELECT kind, state, answer FROM items WHERE id=?", (item_id,))
    pressed = db.query("SELECT 1 FROM presses WHERE item_id=? AND action='yes'", (item_id,))
    if not it or it[0]["kind"] != "decision" or it[0]["state"] != "answered" or it[0]["answer"] != "yes" or not pressed:
        raise Refused(f"That needs the owner's YES on board item {item_id}, pressed on the board.")
    with db as conn:
        cur = conn.execute("INSERT OR IGNORE INTO kv(key, value) VALUES (?, ?)", (used_key, caller))
        if cur.rowcount != 1:
            raise Refused(f"Board item {item_id} has already been used.")


def release(db: DB, what: str, now: float | None = None) -> None:
    """Give back this week's claim on a chore whose work did not finish, so the next tick tries again."""
    now = time.time() if now is None else now
    y, w, _ = datetime.fromtimestamp(now).isocalendar()
    with db as conn:
        conn.execute("DELETE FROM kv WHERE key=? AND value=?", (f"weekly_{what}", f"{y}-W{w:02d}"))
