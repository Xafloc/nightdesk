"""The chief's whiteboard.

Sessions write it through `nd board ...`; the board gives every line a permanent number. Only
the owner, signed in to the page, presses buttons, and every press is recorded in `presses`.
A press is then mailed to the chief, which must check it with `nd press verify <n>` before
acting, because any session can send mail that claims to be a press.
"""
from __future__ import annotations

import os
import re
import time
from datetime import date, datetime, timedelta

from . import control, ledger, mail, standing
from .db import DB
from .leaks import refuse_secrets

Refused = control.Refused
MAX_SUMMARY = 300
MAX_TEXT = 20_000
LATER = {"hour": "in an hour", "tomorrow": "tomorrow morning", "week": "in a week"}
MORNING_HOUR = 8
CHASE_DAYS = 3          # Waiting on others: days before a line is marked 'chase?'
MAX_WHO = 80


def _clean(text, limit, what) -> str:
    text = " ".join(str(text or "").split()) if limit == MAX_SUMMARY else str(text or "").strip()
    if not text:
        raise Refused(f"Write the {what}.")
    if len(text) > limit:
        raise Refused(f"The {what} is over {limit:,} characters.")
    refuse_secrets(text, "the " + what)
    return text


def _opt(text) -> str | None:
    text = str(text or "").strip()
    if len(text) > MAX_TEXT:
        raise Refused(f"That text is over {MAX_TEXT:,} characters.")
    refuse_secrets(text, "the text")
    return text or None


def today() -> str:
    return date.today().isoformat()


def _local_day(iso: str | None) -> str | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().date().isoformat()
    except ValueError:
        return None


def _workspace_of(db: DB, sid: str | None) -> int | None:
    if not sid:
        return None
    from .queries import SESSION_WS
    r = db.query(f"SELECT {SESSION_WS} FROM sessions s WHERE s.session_id=?", (sid,))
    return r[0][0] if r else None


def add(db: DB, kind: str, summary, *, by: str, detail=None, recommendation=None, reasoning=None,
        session_id: str | None = None, workspace_id: int | None = None, done: bool = False,
        follows: int | None = None, screen: bool = False, yours: bool = False, own_window: bool = False) -> int:
    if kind not in ("decision", "task", "note", "rule"):
        raise Refused("Unknown kind of board line.")
    if own_window and (kind != "decision" or not session_id):
        raise Refused("Only a session's own question can be answered in its window.")
    summary = _clean(summary, MAX_SUMMARY, "one-line summary")
    if follows is not None:
        follows = get(db, follows)["id"]   # refuses an item that does not exist
    now = ledger.now_iso()
    ws = workspace_id if workspace_id is not None else _workspace_of(db, session_id)
    with db as conn:
        cur = conn.execute(
            "INSERT INTO items(kind, state, summary, detail, recommendation, reasoning, session_id, workspace_id,"
            " created_by, created_at, updated_at, done_at, follows, screen, yours, own_window)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (kind, "done" if done else "open", summary, _opt(detail), _opt(recommendation), _opt(reasoning),
             session_id, ws, by, now, now, now if done else None, follows, int(bool(screen)), int(bool(yours)),
             int(bool(own_window))))
        if done:
            _settle_parent(conn, follows, now)
        _settle_waiting(conn, follows, now)
        return cur.lastrowid


def _settle_waiting(conn, parent: int | None, ts: str) -> None:
    """A line that follows up a Waiting on others line means the answer came: it closes."""
    if parent is None:
        return
    conn.execute("UPDATE items SET state='done', done_at=?, updated_at=? WHERE id=? AND kind='task'"
                 " AND state='open' AND waiting_on IS NOT NULL", (ts, ts, parent))


def _chase_days(days) -> float:
    try:
        d = float(CHASE_DAYS if days is None else days)
    except (TypeError, ValueError):
        raise Refused("Give the chase as a number of days, e.g. --chase 3.") from None
    if not 0 < d <= 365:
        raise Refused("The chase must be between a few hours and a year, in days (e.g. 0.5, 3, 14).")
    return d


def add_waiting(db: DB, what, on, *, by: str, session_id: str | None = None, workspace_id: int | None = None,
                follows: int | None = None, chase: float | None = None, detail=None) -> int:
    """A line under Waiting on others: something the work needs from someone outside the office."""
    who = _clean(on, MAX_WHO, "name of who it waits on (--on)")
    days = _chase_days(chase)
    n = add(db, "task", what, by=by, detail=detail, session_id=session_id, workspace_id=workspace_id, follows=follows)
    with db as conn:
        conn.execute("UPDATE items SET waiting_on=?, chase_days=?, chase_from=created_at WHERE id=?", (who, days, n))
    return n


def rearm(db: DB, item_id: int, chase: float | None) -> float:
    """Start the chase clock again on a Waiting on others line (after a nudge, say)."""
    it = get(db, item_id)
    if not is_waiting(it):
        raise Refused(f"Item {item_id} is not an open Waiting on others line.")
    days = _chase_days(chase if chase is not None else it["chase_days"])
    with db as conn:
        ts = ledger.now_iso()
        conn.execute("UPDATE items SET chase_days=?, chase_from=?, chased_at=NULL, updated_at=? WHERE id=?",
                     (days, ts, ts, item_id))
    return days


def is_waiting(it) -> bool:
    """An open Waiting on others line."""
    return it["kind"] == "task" and it["state"] == "open" and bool(it["waiting_on"])


def _since(iso: str | None) -> float | None:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def chase_due(it, now: float | None = None) -> bool:
    now = time.time() if now is None else now
    start = _since(it["chase_from"] or it["created_at"])
    return start is not None and now >= start + float(it["chase_days"] or CHASE_DAYS) * 86400


def chase(db: DB, now: float | None = None) -> list[int]:
    """Clock: a Waiting on others line past its chase days is marked 'chase?' and the chief told, once.
    Claimed with a compare-and-set before the message, so two ticks never tell twice."""
    now = time.time() if now is None else now
    due = [r for r in db.query("SELECT * FROM items WHERE kind='task' AND state='open' AND waiting_on IS NOT NULL"
                               " AND chased_at IS NULL ORDER BY id") if chase_due(r, now)]
    told = []
    for r in due:
        with db as conn:
            got = conn.execute("UPDATE items SET chased_at=? WHERE id=? AND chased_at IS NULL",
                               (ledger.now_iso(), r["id"])).rowcount
        if got:
            told.append(r)
    chief = chief_session(db)
    if told and chief:
        from .agents import nd_command
        nd = nd_command()
        lines = [f"Waiting on others, due a chase: item {r['id']}, on {r['waiting_on']}: {r['summary']}"
                 f" (since {_local_day(r['created_at'])})" for r in told]
        mail.send(db, chief, "\n".join(lines) + "\n\nAsk the owner whether to nudge. To wait longer: "
                  f"{nd} board waiting N --chase DAYS. When the answer comes: {nd} board done N, or a line --follows N.",
                  sender="board", kind="board")
    return [r["id"] for r in told]


def _settle_parent(conn, parent: int | None, ts: str) -> None:
    """A follow-up just finished: the host-screen sign-in it followed is over too, so it leaves
    In process for Done instead of coming back as 'signing in'."""
    if parent is None:
        return
    conn.execute("UPDATE items SET state='done', done_at=?, updated_at=? WHERE id=? AND screen=1"
                 " AND kind='decision' AND state='answered' AND answer='yes'", (ts, ts, parent))


def get(db: DB, item_id: int):
    r = db.query("SELECT * FROM items WHERE id=?", (int(item_id),))
    if not r:
        raise Refused(f"There is no item {item_id}.")
    return r[0]


def is_todo(it) -> bool:
    """The owner's own to-do: a line posted as theirs, or a YES that handed the work to them."""
    if not it["yours"]:
        return False
    return (it["kind"] == "task" and it["state"] == "open") or \
        (it["kind"] in ("decision", "rule") and it["state"] == "answered" and it["answer"] == "yes")


def is_own_window(it) -> bool:
    """An open question the asking session takes in its own window: no YES or NO here, an Open its window button."""
    return bool(it["own_window"]) and it["kind"] == "decision" and it["state"] == "open"


# Words Nightdesk types into a session for someone other than the owner (mail.framed): they are no answer to an
# own-window question. Mail typed as a paste arrives inside <pasted_content> tags.
NOT_OWNER = re.compile(r"^(?:<pasted_content[^>]*>\s*)?\[Nightdesk (?!mail from the owner's terminal\]|broadcast from"
                       r" the owner\])")


def owner_turn(text: str | None) -> bool:
    """A message in a session's turns that is the owner's own: typed in its window, a page reply, the page's
    approval, or the owner's mail or broadcast. Not the chief's or a session's mail, the clock, the board, a monitor."""
    return not NOT_OWNER.match((text or "").lstrip())


GONE_AFTER = 60   # seconds a session sits stopped with no question on screen before its own-window line is over


def own_window_question(db: DB, item_id: int) -> str | None:
    """The question first seen on screen while an own-window line was open, by `prompts.identity`: the one it stands for."""
    r = db.query("SELECT value FROM kv WHERE key=?", (f"own_window_q_{item_id}",))
    return r[0]["value"] if r else None


def settle_own_window(db: DB) -> list[int]:
    """Clock: an own-window question closes once its session moves on: the owner's own message reached the session
    after the line was posted (`owner_turn`: the chief's mail or a clock nudge typed into a blocked, idle session is
    no answer; `turns` holds only real messages, never tool results), a question the clock saw on its screen while the
    line was open has gone or been replaced by another (kv own_window_q_<id>, its telling line, recorded by
    prompts.stand_for as the screen is read and here: moving the cursor is the same question; Ctrl+X o and numbered dialogs
    add no message; a second step then shows and is notified as its own line), no question at all while the session
    has sat idle or waiting GONE_AFTER since the line was posted (it came after its dialog had gone: the wait is over,
    or unreadable, which prompts.waiting_lines shows by itself), or the session is no longer running. A closed line is kept out of Done: the board cannot tell whether the step was approved."""
    closed = []
    from . import prompts
    for it in db.query("SELECT i.id, i.session_id, i.created_at, p.text AS qtext, p.options AS qopts, p.session_id AS qsid,"
                       " (s.status IS NULL OR s.status NOT IN ('live','starting')) AS gone, s.activity, s.activity_at"
                       " FROM items i LEFT JOIN sessions s ON s.session_id = i.session_id"
                       " LEFT JOIN prompts p ON p.session_id = i.session_id"
                       " WHERE i.own_window=1 AND i.kind='decision' AND i.state='open'"):
        key = f"own_window_q_{it['id']}"
        had = own_window_question(db, it["id"])
        it = dict(it, q=prompts.identity(it["qtext"], it["qopts"]) if it["qsid"] else None)
        answered = any(owner_turn(t["text"]) for t in db.query(
            "SELECT text FROM turns WHERE session_id=? AND role='user' AND ts > ?", (it["session_id"], it["created_at"])))
        same = it["q"] == had if had else True         # the question it stands for, or none seen yet
        stopped = _since(it["activity_at"])
        never = (not it["q"] and not had and it["activity"] in ("idle", "waiting") and stopped is not None
                 and stopped >= (_since(it["created_at"]) or 0) and time.time() - stopped >= GONE_AFTER)
        if not (it["gone"] or answered or never) and same:
            if it["q"] and not had:
                with db as conn:
                    conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?,?)", (key, it["q"]))
            continue
        ts = ledger.now_iso()
        with db as conn:
            if conn.execute("UPDATE items SET state='done', done_at=?, updated_at=? WHERE id=? AND state='open'",
                            (ts, ts, it["id"])).rowcount:
                closed.append(it["id"])
            conn.execute("DELETE FROM kv WHERE key=?", (key,))
    return closed


def screen_running(it) -> bool:
    """A YES on a host-screen line: the session is doing the sign-in, the owner may watch or finish
    it on the host screen. It stays under In process, with its button, until a session closes it
    (nd board done N), a follow-up line replaces it, or a line that follows it is done (which
    closes it too: `nd board done "..." --follows N`)."""
    return bool(it["screen"]) and it["kind"] == "decision" and it["state"] == "answered" and it["answer"] == "yes"


def _work(f) -> bool:
    """A follow-up that is the office's own work: not the owner's to-do (it has its own section), not a
    Waiting on others line (its own section too), and not a note."""
    return f["kind"] in ("task", "decision", "rule") and not f.get("yours") and not f.get("waiting_on")


def follow_pending(r) -> bool:
    """Whether what an answered line started is still going on: mail about it awaits an answer, or work that
    follows it is open. Once a session has reported its work done (a done task follows it) and no other work
    is open, the line leaves In process; an owner's to-do or a note that follows it does not hold it there."""
    after = r.get("followed_by", [])
    if any(f["state"] in ("open", "parked") and _work(f) for f in after):
        return True
    reported = any(f["kind"] == "task" and f["state"] == "done" and _work(f) for f in after)
    return not reported and any(t.get("state") == "open" for t in r.get("trail", []))


def finish(db: DB, item_id: int, by: str) -> None:
    """A session marks an In process line done, one of the owner's to-dos the owner said is done,
    a host-screen sign-in that is over, or an answered ask whose work is finished. The owner's answer and
    press stay as they were; only the line moves to Done."""
    it = get(db, item_id)
    answered = it["kind"] == "decision" and it["state"] == "answered"
    if not ((it["kind"] == "task" and it["state"] == "open") or is_todo(it) or screen_running(it) or answered):
        raise Refused(f"Item {item_id} is not an open In process line, an answered ask, a sign-in under way, "
                      "or one of the owner's to-dos.")
    with db as conn:
        ts = ledger.now_iso()
        conn.execute("UPDATE items SET state='done', done_at=?, updated_at=? WHERE id=?", (ts, ts, item_id))
        _settle_parent(conn, it["follows"], ts)


def withdraw(db: DB, item_id: int, by: str) -> None:
    """A session takes back a line it no longer needs. Never one the owner has answered."""
    it = get(db, item_id)
    if it["state"] not in ("open", "parked"):
        raise Refused(f"Item {item_id} is {it['state']}; it can no longer be withdrawn.")
    with db as conn:
        conn.execute("UPDATE items SET state='withdrawn', updated_at=? WHERE id=?", (ledger.now_iso(), item_id))


def set_draft(db: DB, text) -> None:
    text = _clean(text, MAX_TEXT, "draft")
    with db as conn:
        conn.execute("INSERT INTO drafts(day, text, updated_at) VALUES (?,?,?) ON CONFLICT(day) DO UPDATE SET"
                     " text=excluded.text, updated_at=excluded.updated_at", (today(), text, ledger.now_iso()))


def chief_session(db: DB) -> str | None:
    from .ids import session_id
    row = next((r for r in standing.rows(db) if r["role"] == "chief"), None)
    return session_id(row["agent"], row["agent_session_id"]) if row else None


def _later_until(choice: str, now: float) -> float:
    if choice == "hour":
        return now + 3600
    base = datetime.fromtimestamp(now).replace(hour=MORNING_HOUR, minute=0, second=0, microsecond=0)
    days = 1 if choice == "tomorrow" else 7
    return (base + timedelta(days=days)).timestamp()


def press(db: DB, item_id: int, action: str, *, text: str | None = None, later: str | None = None,
          now: float | None = None) -> dict:
    """The owner pressed a button. Called only from the signed-in web page."""
    now = time.time() if now is None else now
    it = get(db, item_id)
    allowed = {
        "decision": {"yes", "no", "later", "chat", "reopen", "done"},
        "rule": {"yes", "no", "later", "chat", "reopen"},
        "note": {"dismiss", "reply"},
        "task": {"chat", "done"},
    }[it["kind"]]
    if action not in allowed:
        raise Refused("That button does not apply to this line.")
    if action in ("yes", "no", "later") and it["own_window"]:
        raise Refused(f"Item {item_id} is answered in {mail.label(db, it['session_id'])}'s own window: open it there.")
    if action == "done" and not (is_todo(it) or is_waiting(it)):
        raise Refused(f"Item {item_id} is not one of your to-dos or a Waiting on others line.")
    if action in ("yes", "no", "later") and it["state"] not in ("open", "parked"):
        raise Refused(f"Item {item_id} is already {it['state']}.")
    if action == "reopen" and it["state"] not in ("answered", "parked"):
        raise Refused(f"Item {item_id} is not answered or parked.")
    if action in ("chat", "reply"):
        text = _clean(text, MAX_TEXT, "message")
    until = None
    if action == "later":
        if later not in LATER:
            raise Refused("Say when it should come back: in an hour, tomorrow, or in a week.")
        until = _later_until(later, now)
    ts = ledger.now_iso()
    with db as conn:
        conn.execute("INSERT INTO presses(item_id, action, text, until, ts) VALUES (?,?,?,?,?)",
                     (item_id, action, text, until, ts))
        if action in ("yes", "no"):
            conn.execute("UPDATE items SET state='answered', answer=?, answered_at=?, updated_at=? WHERE id=?",
                         (action, ts, ts, item_id))
            if action == "yes" and it["kind"] == "rule":
                cur = conn.execute("INSERT INTO rules(text, item_id, created_at) VALUES (?,?,?)",
                                   (it["detail"] or it["summary"], item_id, ts))
                retire_replaced(conn, cur.lastrowid, it["detail"] or it["summary"], ts)
        elif action == "later":
            conn.execute("UPDATE items SET state='parked', parked_until=?, updated_at=? WHERE id=?", (until, ts, item_id))
        elif action == "reopen":
            conn.execute("UPDATE items SET state='open', answer=NULL, answered_at=NULL, parked_until=NULL, updated_at=?"
                         " WHERE id=?", (ts, item_id))
            for (rid,) in conn.execute("SELECT id FROM rules WHERE item_id=? AND retired_at IS NULL", (item_id,)).fetchall():
                # a rule taken back gives back the rules it had replaced
                conn.execute("UPDATE rules SET retired_at=NULL, retired_by=NULL WHERE retired_by=?", (rid,))
            conn.execute("UPDATE rules SET retired_at=? WHERE item_id=? AND retired_at IS NULL", (ts, item_id))
        elif action == "dismiss":
            conn.execute("UPDATE items SET state='dismissed', updated_at=? WHERE id=?", (ts, item_id))
        elif action == "done":
            conn.execute("UPDATE items SET state='done', done_at=?, updated_at=? WHERE id=?", (ts, ts, item_id))
            _settle_parent(conn, it["follows"], ts)
    tell = _tell_chief(db, it, action, text, until)
    return {"item": item_id, "action": action, "chief": tell}


def _tell_chief(db: DB, it, action: str, text: str | None, until: float | None) -> str:
    """Mail the press to the chief's desk. Returns what happened, for the page."""
    chief = chief_session(db)
    if chief is None:
        return "No chief has a desk yet, so nobody was told. The press is recorded on the board."
    if action == "dismiss":
        return "Recorded."
    from .agents import nd_command
    words = {"yes": "pressed YES on", "no": "pressed NO on", "later": "parked", "chat": "wrote about",
             "reopen": "brought back", "reply": "replied to the note", "done": "marked as done, themselves,"}[action]
    line = f"The owner {words} item {it['id']}: {it['summary']}"
    if action == "later" and until:
        line += f" (it comes back {datetime.fromtimestamp(until).strftime('%a %d %b %H:%M')})"
    if text:
        line += f"\n\nWhat they wrote:\n{text}"
    if action == "done" and it["waiting_on"]:
        line = f"The owner closed Waiting on others item {it['id']} (on {it['waiting_on']}): {it['summary']}"
    if action in ("yes", "no", "done"):
        line += f"\n\nBefore you act, check it on the board: {nd_command()} press verify {it['id']}"
    if action == "yes" and it["yours"]:
        line += "\n\nThis hands the work to the owner: it is now on their to-do list, not yours."
    mail.send(db, chief, line, sender="board", kind="board")
    return "Recorded and sent to the chief."


def unpark(db: DB, now: float | None = None) -> list[int]:
    """LATER items whose time has come go back to Waiting on you."""
    now = time.time() if now is None else now
    due = [r["id"] for r in db.query("SELECT id FROM items WHERE state='parked' AND parked_until <= ?", (now,))]
    if due:
        with db as conn:
            conn.executemany("UPDATE items SET state='open', parked_until=NULL, updated_at=? WHERE id=? AND state='parked'",
                             [(ledger.now_iso(), i) for i in due])
        chief = chief_session(db)
        if chief:
            mail.send(db, chief, "Back on the board from LATER: " + ", ".join(f"item {i}" for i in due) + ".",
                      sender="board", kind="board")
    return due


def verify(db: DB, item_id: int) -> str:
    """The board's own record of an item, for the chief to check a press against."""
    it = get(db, item_id)
    presses = db.query("SELECT action, text, until, ts FROM presses WHERE item_id=? ORDER BY id", (item_id,))
    lines = [f"Item {it['id']} ({it['kind']}): {it['summary']}"]
    if it["state"] == "answered":
        lines.append(f"State: answered {it['answer'].upper()} by the owner on the board at {it['answered_at']}.")
    elif it["state"] == "parked":
        lines.append(f"State: parked by the owner until {datetime.fromtimestamp(it['parked_until']).isoformat(timespec='minutes')}. "
                     "Not answered.")
    elif it["state"] == "open":
        lines.append("State: waiting. The owner has not answered it.")
    elif it["state"] == "done" and (it["yours"] or it["waiting_on"]):
        lines.append(f"State: done; the owner marked it done on the board at {it['done_at']}.")
    else:
        lines.append(f"State: {it['state']}.")
    if presses:
        lines.append("Presses recorded on the board:")
        lines += [f"  {p['ts']} {p['action'].upper()}" + (f": {p['text']}" if p["text"] else "") for p in presses]
    else:
        lines.append("No press has been recorded for this item.")
    lines.append("Act on a YES or NO only if it appears above.")
    return "\n".join(lines)


def rules(db: DB) -> list[dict]:
    """The rules in force."""
    return [dict(r) for r in db.query("SELECT id, text, item_id, created_at FROM rules WHERE retired_at IS NULL ORDER BY id")]


def retired_rules(db: DB) -> list[dict]:
    """Rules no longer in force, with the rule that replaced each (None when taken back on the board)."""
    return [dict(r) for r in db.query("SELECT id, item_id, retired_at, retired_by FROM rules WHERE retired_at IS NOT NULL"
                                      " ORDER BY id")]


# Only the start of the agreed text counts: "Replaces rule 4." or "Replaces rules 2 and 4." The owner pressed YES on
# exactly those words, so the old rule's retirement is agreed too. A mention elsewhere in the text retires nothing.
_REPLACES = re.compile(r"^\s*Replaces rules? (\d+(?:(?:, | and |, and )\d+)*)\b")


def replaced_ids(text: str) -> list[int]:
    m = _REPLACES.match(text or "")
    return [int(n) for n in re.findall(r"\d+", m.group(1))] if m else []


def retire_replaced(conn, rule_id: int, text: str, ts: str) -> list[int]:
    """Retire the older rules in force that `rule_id`'s text says it replaces; return their ids."""
    done = []
    for n in replaced_ids(text):
        if n < rule_id and conn.execute("UPDATE rules SET retired_at=?, retired_by=? WHERE id=? AND retired_at IS NULL",
                                        (ts, rule_id, n)).rowcount:
            done.append(n)
    return done


def settle_replaced(db: DB) -> list[int]:
    """Rules agreed before replacing was understood (rule 5 replaced rule 4, item 508): retire what they replace."""
    done = []
    with db as conn:
        for r in conn.execute("SELECT id, text FROM rules WHERE retired_at IS NULL ORDER BY id").fetchall():
            done += retire_replaced(conn, r[0], r[1], ledger.now_iso())
    return done


def _asker(it) -> str | None:
    """The session a line came from: the one it names, else its poster when that is a session."""
    return it["session_id"] or (it["created_by"] if it["created_by"] not in (None, "board", "owner", "chief") else None)


def _role_desk(db: DB, sid: str | None) -> bool:
    return bool(sid and db.query("SELECT 1 FROM standing st JOIN sessions s ON s.agent = st.agent AND s.agent_session_id"
                                 " = st.agent_session_id WHERE s.session_id=? AND st.role IS NOT NULL", (sid,)))


def session_word(db: DB, sid: str | None) -> str | None:
    """What a session is doing, in the page's words: working, idle, waiting, starting, ended. None if unknown."""
    if not sid:
        return None
    s = db.query("SELECT status, activity FROM sessions WHERE session_id=?", (sid,))
    if not s:
        return None
    if s[0]["status"] in ("ended", "lost", "killed"):
        return "ended"
    if s[0]["status"] == "starting":
        return "starting"
    return s[0]["activity"] if s[0]["activity"] in ("working", "idle", "waiting") else None


def screen_done(db: DB, item_id: int) -> dict:
    """The owner says the host-screen step on a --screen line is finished. Not a press: no item changes
    and nothing is recorded in `presses`. The asking session gets it as the owner's own reply about the
    line (so it opens a loop, like CHAT's "Ask <session>"), and the chief a notice."""
    from .agents import nd_command
    it = get(db, item_id)
    if not it["screen"] or it["state"] not in ("open", "answered"):
        raise Refused("That line does not ask for the host screen.")
    asker = _asker(it)
    if asker and not db.query("SELECT 1 FROM sessions WHERE session_id=?", (asker,)):
        asker = None
    told = []
    if asker:
        mail.send(db, asker, f"The owner says the host-screen step for whiteboard item {it['id']} ({it['summary']}) is "
                  "finished. Check it worked and carry on. Report on my whiteboard: "
                  f"{nd_command()} board done \"...\" --follows {it['id']} (or board note ... --follows {it['id']} if "
                  "something is still needed).", item_id=it["id"])
        told.append(mail.label(db, asker))
    chief = chief_session(db)
    if chief and chief != asker:
        mail.send(db, chief, f"The owner pressed Done on screen for item {it['id']}: {it['summary']}. "
                  + (f"{told[0]} was told to check it and carry on." if told else "No session asked for it, so nobody else was told."),
                  sender="board", kind="board")
        told.append("the chief")
    if not told:
        raise Refused("No session or chief to tell.")
    return {"told": told, "session": told[0] if asker else None}


def _row(db: DB, r) -> dict:
    d = dict(r)
    if d.get("session_id"):
        d["session_name"] = mail.label(db, d["session_id"])
    # The asking session's state: for a host-screen line, and for an open decision or rule (the page marks one whose
    # asker is idle or stopped at a question: your answer may be what it waits on).
    # A role desk (the chief) is idle by design, so a decision it asked is not shown as holding it up.
    if (d.get("screen") and d.get("state") in ("open", "answered")) or (d.get("kind") in ("decision", "rule")
                                                                         and d.get("state") == "open"
                                                                         and not _role_desk(db, _asker(r))):
        a = _asker(r)
        d["asker_name"] = mail.label(db, a) if a else None
        d["asker_activity"] = session_word(db, a)
    d["by_name"] = mail.label(db, d["created_by"])
    return d


def view(db: DB, ws=None, day: str | None = None) -> dict:
    """Everything the board page shows. `day` picks which day's Done and answered lines to show."""
    day = day or today()
    clause, params = _ws_clause(ws)
    rows = [_row(db, r) for r in db.query(f"SELECT * FROM items WHERE {clause} ORDER BY id", params)]
    _link(db, rows)
    on_day = lambda iso: _local_day(iso) == day   # noqa: E731
    out = {
        "day": day, "today": today(),
        "waiting": [r for r in rows if r["kind"] in ("decision", "rule") and r["state"] == "open" and not r["own_window"]],
        "parked": [r for r in rows if r["state"] == "parked"],
        "answered": [r for r in rows if r["state"] == "answered" and on_day(r["answered_at"]) and not is_todo(r)],
        # A follow-up replaces a sign-in for good, whether it is still open or already finished;
        # only one taken back (withdrawn, dismissed) hands the button back.
        "signing_in": [r["id"] for r in rows if screen_running(r)
                       and not any(f["state"] not in ("withdrawn", "dismissed") for f in r.get("followed_by", []))],
        "yours": [r for r in rows if is_todo(r)],
        "in_process": [r for r in rows if r["kind"] == "task" and r["state"] == "open" and not r["yours"]
                       and not r["waiting_on"]],
        "waiting_others": [dict(r, chase=chase_due(r)) for r in rows if is_waiting(r)],
        "done": [r for r in rows if r["state"] == "done" and on_day(r["done_at"]) and not r["own_window"]],
        "notes": [r for r in rows if r["kind"] == "note" and r["state"] == "open"],
        "rules": rules(db),
    }
    # Waiting on you in a session's own window (owner via the chief): its own --session-own-window asks, then every
    # session stopped at a question or permission check on screen (prompts table; it goes when the screen moves on).
    from . import prompts
    own = [r for r in rows if is_own_window(r)]
    out["in_window"] = own + prompts.waiting_lines(db, ws, skip={r["session_id"] for r in own})
    # Answered lines still In process: today's answers whose mail awaits an answer or whose follow-up is
    # open, and a sign-in under way from any day (it stays until it is closed). The page and
    # `nd board show` both list exactly these.
    signing = set(out["signing_in"])
    out["following"] = [r for r in rows if r["state"] == "answered" and not is_todo(r)
                        and (r["id"] in signing or (on_day(r["answered_at"]) and follow_pending(r)))]
    d = db.query("SELECT text, updated_at FROM drafts WHERE day=?", (day,))
    out["draft"] = dict(d[0]) if d else None
    days = {_local_day(r["done_at"]) for r in rows if r["done_at"]} | {_local_day(r["answered_at"]) for r in rows if r["answered_at"]}
    out["days"] = sorted((x for x in days if x), reverse=True)[:60]
    chief = chief_session(db)
    if chief:
        s = db.query("SELECT status, activity FROM sessions WHERE session_id=?", (chief,))
        out["chief"] = {"session_id": chief, "lit": bool(s) and s[0]["status"] in ("live", "starting"),
                        "activity": s[0]["activity"] if s else None}
    else:
        out["chief"] = None
    return out


def _ws_clause(ws) -> tuple[str, list]:
    if ws is None:
        return "1=1", []
    if ws == "none":
        return "workspace_id IS NULL", []
    return "(workspace_id = ? OR workspace_id IS NULL)", [int(ws)]   # a line tied to no workspace shows in every one


MAX_DONE_DAYS = 92
OFFICE = "Office"


def _day_arg(s: str | None, default: str) -> date:
    try:
        return date.fromisoformat(str(s)) if s else date.fromisoformat(default)
    except ValueError:
        raise Refused("Give days as YYYY-MM-DD.") from None


def done_lines(db: DB, ws=None, start: str | None = None, end: str | None = None) -> dict:
    """Finished lines between two local days (inclusive), newest first, each with the project it came from: the
    folder of the session it names or that posted it. Lines from the chief, another role desk or Nightdesk itself
    are the Office's."""
    e = _day_arg(end, today())
    s = _day_arg(start, e.isoformat())
    if s > e:
        s, e = e, s
    if (e - s).days >= MAX_DONE_DAYS:
        s = e - timedelta(days=MAX_DONE_DAYS - 1)
    clause, params = _ws_clause(ws)
    floor = (s - timedelta(days=1)).isoformat()      # done_at is UTC; the local day is checked below
    rows = [_row(db, r) for r in db.query(f"SELECT * FROM items WHERE state='done' AND own_window=0 AND done_at >= ? AND {clause}"
                                          " ORDER BY done_at DESC, id DESC", [floor, *params])]
    rows = [r for r in rows if s.isoformat() <= (_local_day(r["done_at"]) or "") <= e.isoformat()]
    from .ids import session_id
    desks = {session_id(r["agent"], r["agent_session_id"]) for r in standing.rows(db) if r["role"]}
    sids = {x for r in rows for x in (r.get("session_id"), r["created_by"]) if x}
    cwd = {}
    if sids:
        marks = ",".join("?" * len(sids))
        cwd = {r["session_id"]: r["cwd"] for r in db.query(
            f"SELECT session_id, cwd FROM sessions WHERE session_id IN ({marks})", list(sids))}
    names = {r["cwd"]: r["name"] for r in db.query("SELECT cwd, name FROM projects WHERE name IS NOT NULL")}
    for r in rows:
        sid = r.get("session_id") or r["created_by"]
        folder = cwd.get(sid) if sid not in desks else None
        r["day"] = _local_day(r["done_at"])
        r["project"] = (names.get(folder) or os.path.basename(folder.rstrip("/")) or folder) if folder else OFFICE
    projects = sorted({r["project"] for r in rows} - {OFFICE}, key=str.lower) + \
        ([OFFICE] if any(r["project"] == OFFICE for r in rows) else [])
    return {"from": s.isoformat(), "to": e.isoformat(), "lines": rows, "projects": projects}


def _link(db: DB, rows: list[dict]) -> None:
    """What happened after each line: the loops opened about it (mail waiting for an answer)
    and the lines that follow it up."""
    from . import loops
    trails = loops.for_items(db, [r["id"] for r in rows])
    after: dict[int, list[dict]] = {}
    for r in db.query("SELECT id, follows, kind, state, summary, yours, waiting_on FROM items WHERE follows IS NOT NULL"
                      " ORDER BY id"):
        after.setdefault(r["follows"], []).append({"id": r["id"], "kind": r["kind"], "state": r["state"],
                                                    "summary": r["summary"], "yours": r["yours"],
                                                    "waiting_on": r["waiting_on"]})
    earlier = {r["follows"] for r in rows if r.get("follows")}
    if earlier:
        q = ",".join("?" * len(earlier))
        earlier = {r["id"]: dict(r) for r in db.query(f"SELECT id, summary, state, answer FROM items WHERE id IN ({q})",
                                                       list(earlier))}
    for r in rows:
        if r.get("follows"):
            r["follows_item"] = earlier.get(r["follows"]) if earlier else None
        r["trail"] = trails.get(r["id"], [])
        r["followed_by"] = after.get(r["id"], [])


def search(db: DB, q: str, ws=None, limit: int = 100) -> dict:
    """Every line the board ever had, any day and any state, whose words (or the owner's CHAT and
    reply texts about it) contain all of the words typed. Newest first."""
    words = [w.lower() for w in str(q or "").split() if w][:8]
    if not words:
        return {"q": "", "results": [], "total": 0}
    text = ("lower(COALESCE(i.summary,'') || ' ' || COALESCE(i.detail,'') || ' ' || COALESCE(i.recommendation,'') || ' ' ||"
            " COALESCE(i.reasoning,'') || ' ' || COALESCE((SELECT group_concat(p.text, ' ') FROM presses p WHERE p.item_id=i.id), ''))")
    where = " AND ".join(f"instr({text}, ?) > 0" for _ in words)
    params: list = list(words)
    if ws == "none":
        where += " AND i.workspace_id IS NULL"
    elif ws is not None:
        where += " AND (i.workspace_id = ? OR i.workspace_id IS NULL)"
        params.append(int(ws))
    total = db.query(f"SELECT COUNT(*) FROM items i WHERE {where}", params)[0][0]
    rows = [_row(db, r) for r in db.query(f"SELECT i.* FROM items i WHERE {where} ORDER BY i.id DESC LIMIT ?",
                                          params + [max(1, min(limit, 300))])]
    for r in rows:
        r["chats"] = [dict(p) for p in db.query("SELECT action, text, ts FROM presses WHERE item_id=? AND text IS NOT NULL"
                                                 " ORDER BY id", (r["id"],))]
    return {"q": " ".join(words), "results": rows, "total": total}


def waiting_count(db: DB) -> int:
    """The Chief tab's number: open questions, own-window ones included, and every other line view()'s in_window
    shows (a question read from a session's screen, or a session waiting on something unreadable)."""
    from . import prompts
    own = {r[0] for r in db.query("SELECT session_id FROM items WHERE own_window=1 AND kind='decision'"
                                  " AND state='open'")}
    return (db.query("SELECT COUNT(*) FROM items WHERE kind IN ('decision','rule') AND state='open'")[0][0]
            + len(prompts.waiting_lines(db, None, skip=own)))


def set_read(db: DB, item_id: int, read: bool) -> None:
    it = get(db, item_id)
    if it["state"] != "done":
        raise Refused("Only a Done line can be ticked as read.")
    with db as conn:
        conn.execute("UPDATE items SET read=? WHERE id=?", (int(bool(read)), item_id))
