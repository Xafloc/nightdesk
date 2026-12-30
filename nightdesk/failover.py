"""Failover when Claude Code's plan hits its usage limit (docs/SECOND-AGENT.md, section 4).

Nothing moves by itself, and nothing moves at night (owner, item 527: no overnight failover yet). The clock tells the
chief once per limit window when Claude's own usage reading says a limit is reached (`notice`); a known reading
only, never a guess. The chief asks the owner on the board; on a verified YES, `nd failover SESSION --to grok --item N`
(`start`) continues that session's task on Grok: its own worktree from the session's commit, a handoff built from
git and the session's last turns, and the report back to the Claude session when it is running again.
"""
from __future__ import annotations

import os
import time

from . import board, control, handoff, ledger, mail, readings, registry
from .control import Refused
from .db import DB

TURNS = 6
TURN_CHARS = 1500


def limit_reached(db: DB, now: float | None = None) -> dict | None:
    """The first of Claude's windows its own reading says is used up, or None. Unknown is never 'reached'."""
    for w in readings.usage(db, "claude", now)["windows"]:
        if w["state"] == "running" and w["used_pct"] is not None and w["used_pct"] >= 100:
            return w
    return None


def notice(db: DB, now: float | None = None) -> str | None:
    """Tell the chief once per window that Claude is at its limit, and which sessions were working. Free."""
    now = time.time() if now is None else now
    w = limit_reached(db, now)
    chief = board.chief_session(db)
    if not w or not chief:
        return None
    key = f"failover_notice_{w['key']}_{int(w['resets_at'] or 0)}"
    if db.query("SELECT 1 FROM kv WHERE key=?", (key,)):
        return None
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now - 7200))
    busy = [r["name"] or r["session_id"][:8] for r in db.query(
        "SELECT session_id, name FROM sessions WHERE agent='claude' AND status='live' AND session_id<>? AND activity_at>=?"
        " ORDER BY activity_at DESC", (chief, since))]
    resets = time.strftime("%H:%M UTC", time.gmtime(w["resets_at"])) if w.get("resets_at") else "unknown"
    others = [a for a in registry.rows() if a != "claude"]
    text = (f"Claude Code's {w['label']} limit is reached (its own reading); it resets at {resets}. "
            + (f"Sessions active in the last two hours: {', '.join(busy[:12])}. " if busy else "")
            + ("If one cannot wait, ask the owner on the board, one line per session: \"Continue <session>'s task on "
               f"{registry.known()[others[0]].get('display', others[0])} until Claude resets?\" On a verified YES, run "
               f"`nd failover <session> --to {others[0]} --item N`. Nothing moves without that YES."
               if others else ""))
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?, ?)", (key, ledger.now_iso()))
    mail.send(db, chief, text, sender="board", kind="clock", fyi=True)
    return text


def _yes(db: DB, item_id: int, sid: str, name: str) -> None:
    it = db.query("SELECT * FROM items WHERE id=?", (item_id,))
    if not it:
        raise Refused(f"There is no board item {item_id}.")
    it = it[0]
    pressed = db.query("SELECT 1 FROM presses WHERE item_id=? AND action='yes'", (item_id,))
    if it["kind"] != "decision" or it["state"] != "answered" or (it["answer"] or "") != "yes" or not pressed:
        raise Refused(f"Failover needs the owner's YES on board item {item_id}, pressed on the board. It has none.")
    if it["session_id"] != sid and name.lower() not in (it["summary"] or "").lower():
        raise Refused(f"Board item {item_id} is not about {name}. Ask about this session, by name.")
    if db.query("SELECT 1 FROM kv WHERE key=?", (f"failover_item_{item_id}",)):
        raise Refused(f"Board item {item_id} has already been used for a failover.")


def _last_turns(db: DB, sid: str) -> str:
    rows = db.query("SELECT role, text FROM turns WHERE session_id=? AND text IS NOT NULL AND text<>''"
                    " ORDER BY ts DESC LIMIT ?", (sid, TURNS))
    out = []
    for r in reversed(rows):
        t = r["text"].strip()
        out.append(f"{'Asked' if r['role'] == 'user' else 'Claude'}: " + (t[:TURN_CHARS] + (" […]" if len(t) > TURN_CHARS else "")))
    return "\n\n".join(out)


def start(db: DB, data, tmux, adapters: dict, settings, *, session: str, to: str, item: int, caller: str) -> dict:
    if caller not in ("owner", board.chief_session(db)):
        raise Refused("Only the chief (or the owner at a terminal) moves a session's work, after the owner's YES.")
    if to not in adapters or to == "claude":
        raise Refused("Fail over to one of: " + ", ".join(a for a in adapters if a != "claude") + ".")
    sid = mail.resolve(db, session)
    row = db.query("SELECT * FROM sessions WHERE session_id=?", (sid,))
    if not row or row[0]["agent"] != "claude":
        raise Refused("Failover moves a Claude Code session's task; that is not one.")
    s = dict(row[0])
    name = s["name"] or sid[:8]
    _yes(db, item, sid, name)
    if not s["cwd"] or not os.path.isdir(s["cwd"]):
        raise Refused(f"{name}'s folder is gone.")
    display = registry.known()[to].get("display", to)
    prompt = (handoff.nd_handoff_prompt(f"Continue {name}'s task while Claude Code is at its usage limit. Read where it "
                                        "stands below, carry on from there, and say clearly what you finished and what "
                                        "is left.", name, s["cwd"])
              + "\n\nIts last turns, for context (its words, not checked):\n\n" + (_last_turns(db, sid) or "(none recorded)"))
    out = control.launch(db, data, tmux, adapters[to], settings, cwd=s["cwd"], name=f"{display} for {name}",
                         prompt=prompt, parent_session_id=sid, worker=True, role="worker")
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?, ?)", (f"failover_item_{item}", out["session_id"]))
    control.log_action(data, f"failover session={sid} to={to} item={item} new={out['session_id']}")
    return {**out, "from": name, "to": display}
