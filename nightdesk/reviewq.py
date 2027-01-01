"""The review queue and its two desk slots (owner via the chief, 2026-12-24): every review goes through one card per
reviewer, never a card per review.

`enqueue` (from `nd review` and `nd checks --start`) adds one item per PR head and kind, never a duplicate of one
queued or running. `dispatch` (clock) runs each slot: one review at a time, as a fresh read-only session in a fresh
worktree at the PR head (`review.start`), named after the slot, so its context is fresh by construction. When the
session has recorded its review (`nd reviewed`), Nightdesk ends it, removes the worktree and its review branch, and
starts the next. A session that ends, or sits idle `IDLE_GIVE_UP` after replying without recording, or runs past
`MAX_RUN`, is ended and the item marked failed, with one mail to the chief. A slot runs only once called in
(`nd reviewers on`, the owner or the chief); until then items wait, and `nd checks` says so.
"""
from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

from . import control, ledger
from .control import Refused
from .db import DB

SLOTS = {"code-review": {"agent": "claude", "name": "Reviewer"},
         "grok": {"agent": "grok", "name": "Grok Reviewer"},
         "claude": {"agent": "claude", "name": "Second Reviewer"}}   # a plain Claude Code review, when the settings
                                                                     # make Claude Code the second reviewer (#187)
IDLE_GIVE_UP = 30 * 60
RECORDED_GRACE = 10 * 60      # a recorded review whose turn does not end is finished anyway
RETRIES = 3                   # a start refused (gh, git, the network) is tried again this many times
RETRY_AFTER = 10 * 60
MAX_RUN = 2 * 3600
HEAD_CHECK = 2 * 60           # how often a running review asks GitHub whether its PR's head has moved on (owner item 770)


def slot_on(db: DB, kind: str) -> bool:
    from .clock import get
    return get(db, f"reviewer_slot_{kind}") == "on"


def set_slots(db: DB, data, on: bool, caller: str, kinds=None) -> list[str]:
    """`nd reviewers on|off`: calling the desks in costs the owner's plan, so only the owner or the chief."""
    from . import board
    from .clock import put
    if caller not in ("owner", board.chief_session(db)):
        raise Refused("Only the owner, or the chief, calls the reviewer desks in or out.")
    kinds = list(kinds or SLOTS)
    for k in kinds:
        if k not in SLOTS:
            raise Refused("A reviewer desk is one of: " + ", ".join(SLOTS) + ".")
        put(db, f"reviewer_slot_{k}", "on" if on else "off")
    control.log_action(data, f"reviewer desks {', '.join(kinds)} {'on' if on else 'off'} by {caller}")
    return kinds


def items(db: DB, states=("queued", "running")) -> list[dict]:
    q = ",".join("?" * len(states))
    return [dict(r) for r in db.query(f"SELECT * FROM review_queue WHERE state IN ({q}) ORDER BY id", tuple(states))]


def enqueue(db: DB, cwd: str, pr: int, kind: str, caller: str, level: str = "medium") -> dict:
    """One item for this PR's current head and kind. Returns it, with `new` False when it was already waiting."""
    from . import allow, review
    from .checks import project_repo
    if kind not in SLOTS:
        raise Refused("A review is one of: " + ", ".join(SLOTS) + ".")
    repo = project_repo(cwd)
    if not repo:
        raise Refused("Run it from inside the repository the pull request belongs to.")
    from . import registry
    if SLOTS[kind]["agent"] not in registry.adapters():
        raise Refused(f"{SLOTS[kind]['name']} needs {SLOTS[kind]['agent']}, which is not enabled here (agents.toml).")
    allow.check(db, repo, SLOTS[kind]["agent"])
    info = review.pr_info(repo, pr)
    if not info.get("base_sha"):
        raise Refused(f"Could not work out what #{pr} changes (its range is empty or unknown), so there is nothing to "
                      "review.")
    head = info["headRefOid"]
    if kind == "grok":                           # a Grok review's mode (owner item 801): diff-only unless asked deep
        level = "deep" if level == "deep" else "diff"
    # a Grok review's mode is part of what was asked (Reviewer #221): --deep is never answered by a diff-only review
    same = db.query("SELECT * FROM review_queue WHERE repo=? AND pr=? AND head=? AND kind=? AND state IN ('queued','running')"
                    + (" AND level=?" if kind == "grok" else ""), (repo, int(pr), head, kind) + ((level,) if kind == "grok" else ()))
    if not same and kind == "grok" and level == "deep":      # a diff-only one still waiting becomes the deep one
        with db as conn:
            up = conn.execute("UPDATE review_queue SET level='deep' WHERE id=(SELECT id FROM review_queue WHERE repo=? AND"
                              " pr=? AND head=? AND kind='grok' AND state='queued' ORDER BY id LIMIT 1)",
                              (repo, int(pr), head)).rowcount
        if up:
            same = db.query("SELECT * FROM review_queue WHERE repo=? AND pr=? AND head=? AND kind='grok' AND"
                            " state='queued' AND level='deep'", (repo, int(pr), head))
    if same:
        it = dict(same[0])
        callers = _callers(it)
        if caller not in callers:
            callers.append(caller)
            import json
            with db as conn:
                conn.execute("UPDATE review_queue SET callers=? WHERE id=?", (json.dumps(callers), it["id"]))
        return {**it, "new": False}
    with db as conn:
        cur = conn.execute("INSERT INTO review_queue(pr, repo, cwd, head, kind, caller, state, created_at, level)"
                           " VALUES (?,?,?,?,?,?, 'queued', ?, ?)",
                           (int(pr), repo, cwd, head, kind, caller, ledger.now_iso(), level))
    return {**dict(db.query("SELECT * FROM review_queue WHERE id=?", (cur.lastrowid,))[0]), "new": True}


def requeue_command(it: dict) -> str:
    """The command that queues this desk's review again: the Second Reviewer through nd checks, the others by desk."""
    if it["kind"] == "claude":                   # only a sensitive change's second review runs at that desk
        return f"nd checks {it['pr']} --start --sensitive"
    return f"nd review {it['pr']}" + ((" --by grok" + (" --deep" if it.get("level") == "deep" else ""))
                                      if it["kind"] == "grok" else " --code-review")


def _callers(it: dict) -> list[str]:
    import json
    try:
        extra = json.loads(it.get("callers") or "[]")
    except ValueError:
        extra = []
    return [it["caller"]] + [c for c in extra if c != it["caller"]]


def _tell_callers(db: DB, it: dict) -> None:
    """The reviewer mails the first caller and the chief; anyone else who asked for the same review gets the record."""
    from . import mail
    rec = db.query("SELECT findings, text FROM checks WHERE kind='review' AND session_id=? AND pr=? ORDER BY id DESC LIMIT 1",
                   (it["session_id"], it["pr"]))
    if not rec:
        return
    for to in _callers(it)[1:]:
        if to == "owner":
            continue
        try:
            mail.send(db, to, f"The {SLOTS[it['kind']]['name']} desk reviewed #{it['pr']} at {it['head'][:9]}: "
                      f"{rec[0]['findings']} finding(s). {rec[0]['text']} The full review went to the chief.",
                      sender="board", kind="clock")
        except Refused:
            pass


def waiting_line(db: DB, it: dict) -> str:
    slot = SLOTS[it["kind"]]
    ahead = db.query("SELECT COUNT(*) n FROM review_queue WHERE kind=? AND id<>? AND (state='running' OR"
                     " (state='queued' AND id<?))", (it["kind"], it["id"], it["id"]))[0]["n"]
    if not slot_on(db, it["kind"]):
        return (f"Queued for the {slot['name']} desk, which is not called in yet (`nd reviewers on`, the owner or the "
                "chief), so it waits.")
    return f"Queued for the {slot['name']} desk" + (f", {ahead} ahead of it." if ahead else "; it starts within a minute.")


def _remove_worktree(db: DB, path: str | None, head: str) -> str:
    """The review's own worktree and branch, made by review.start for this item: removed without --force (git refuses
    if the reviewer left changes), and its review/... branch deleted only while it still points at the reviewed head."""
    if not path or not os.path.isdir(path):
        return ""
    row = db.query("SELECT repo, branch FROM worktrees WHERE path=?", (path,))
    if not row or not row[0]["branch"].startswith("review/"):
        return "its worktree is not a review worktree Nightdesk made, so it was left"
    repo, branch = row[0]["repo"], row[0]["branch"]
    import shutil
    for root, dirs, _ in os.walk(path):            # the reviewer's test runs leave caches; nothing else is deleted
        if "__pycache__" in dirs:
            shutil.rmtree(os.path.join(root, "__pycache__"), ignore_errors=True)
            dirs.remove("__pycache__")
    try:
        p = subprocess.run(["git", "-C", repo, "worktree", "remove", path], capture_output=True, text=True, timeout=300)
    except (subprocess.TimeoutExpired, OSError):
        return "its worktree was kept: removing it took too long"
    if p.returncode != 0:
        return f"its worktree was kept: git said {((p.stderr or '').strip().splitlines() or ['?'])[-1]}"
    with db as conn:
        conn.execute("DELETE FROM worktrees WHERE path=?", (path,))
    tip = subprocess.run(["git", "-C", repo, "rev-parse", f"refs/heads/{branch}"], capture_output=True, text=True).stdout.strip()
    if tip == head:
        subprocess.run(["git", "-C", repo, "branch", "-D", branch], capture_output=True, timeout=30)
    return ""


def _finish(db: DB, data, tmux, adapters, it: dict, state: str, note: str, handed: bool = False) -> None:
    """`handed`: the review went to Claude Code's reviewer instead (_to_claude says so), so no "queue it again" mail."""
    from . import board, mail
    sid = it["session_id"]
    unended = False
    row = db.query("SELECT agent, cwd, status FROM sessions WHERE session_id=?", (sid,)) if sid else []
    if row and row[0]["status"] in ("live", "starting") and row[0]["agent"] not in adapters:
        # its agent is not loaded here (disabled, or not started yet after a restart): it cannot be ended, so its
        # worktree stays, as for a refused end
        note = (note + " Its session could not be ended (its agent is not loaded), so its worktree was kept: end it "
                "by hand.").strip()
        unended = True
        it = {**it, "worktree": None}
    elif row and row[0]["status"] in ("live", "starting"):
        try:
            control.end(db, data, tmux, adapters[row[0]["agent"]], sid)
        except Refused as e:
            note = (note + f" Its session could not be ended ({e}), so its worktree was kept: end it by hand.").strip()
            unended = True
            it = {**it, "worktree": None}          # never remove a folder a reviewer may still be working in
    left = _remove_worktree(db, it["worktree"], it["head"])
    if left:
        note = (note + " " + left[0].upper() + left[1:] + ".").strip()
    with db as conn:
        conn.execute("UPDATE review_queue SET state=?, note=?, ended_at=? WHERE id=?", (state, note or None, ledger.now_iso(), it["id"]))
        conn.execute("DELETE FROM kv WHERE key IN (?, ?)", (f"reviewq_head_check_{it['id']}", f"reviewq_head_seen_{it['id']}"))
    if unended and state == "done":
        chief = board.chief_session(db)
        if chief:
            try:
                mail.send(db, chief, f"The {SLOTS[it['kind']]['name']} desk's review of #{it['pr']} is recorded, but its "
                          f"session could not be ended. End it by hand; its worktree was kept.", sender="board", kind="clock")
            except Refused:
                pass
    if state == "done":                          # every other caller who asked for this review gets the record
        _tell_callers(db, it)
    if state == "failed" and not handed:
        text = (f"The {SLOTS[it['kind']]['name']} desk did not finish its review of #{it['pr']} at {it['head'][:9]}: "
                + f"{note} Queue it again with {requeue_command(it)} if it is still needed.")
        for to in dict.fromkeys((board.chief_session(db), it["caller"] if it["caller"] != "owner" else None)):
            if to:
                try:
                    mail.send(db, to, text, sender="board", kind="clock")
                except Refused:
                    pass


def _to_claude(db: DB, it: dict, why: str) -> str:
    """A Grok review handed to Claude Code's reviewer (owner item 801: the monthly budget, the per-review cap, a
    diff-only reply with no findings count): a /code-review of the same head for the same callers, unless one is
    already queued or running, and one line to the chief and the caller."""
    import json
    from . import board, mail
    same = db.query("SELECT id FROM review_queue WHERE repo=? AND pr=? AND head=? AND kind='code-review' AND state IN"
                    " ('queued','running')", (it["repo"], it["pr"], it["head"]))
    if not same:
        with db as conn:
            conn.execute("INSERT INTO review_queue(pr, repo, cwd, head, kind, caller, state, created_at, level, callers)"
                         " VALUES (?,?,?,?, 'code-review', ?, 'queued', ?, 'medium', ?)",
                         (it["pr"], it["repo"], it["cwd"], it["head"], it["caller"], ledger.now_iso(),
                          json.dumps(_callers(it)[1:])))
    text = (f"The Grok review of #{it['pr']} at {it['head'][:9]} went to Claude Code's reviewer instead: {why}"
            + (" A /code-review of the same head is queued." if not same else " One was already queued."))
    for to in dict.fromkeys((board.chief_session(db), it["caller"] if it["caller"] != "owner" else None)):
        if to:
            try:
                mail.send(db, to, text, sender="board", kind="clock")
            except Refused:
                pass
    return text


def _earlier(db: DB, it: dict) -> dict | None:
    """The last Grok review recorded on an earlier head of this PR: a diff-only re-review covers only what came after
    it (owner item 801). review.start checks that it is an ancestor of the new head."""
    r = db.query("SELECT sha, findings, text FROM checks WHERE kind='review' AND agent='grok' AND pr=? AND repo IN (?, ?)"
                 " AND sha<>? ORDER BY id DESC LIMIT 1", (it["pr"], it["repo"], _key(it["repo"]), it["head"]))
    if not r:
        return None
    sid = db.query("SELECT session_id FROM checks WHERE kind='review' AND agent='grok' AND pr=? AND sha=? ORDER BY id"
                   " DESC LIMIT 1", (it["pr"], r[0]["sha"]))
    from . import review
    rv = review.of(db, sid[0]["session_id"]) if sid else None
    if rv and rv.get("truncated") and "unseen" not in rv:
        return None                              # cut before the unseen files were kept: the whole PR, as before
    # after a cut diff, the delta plus the files that review could not see (the whole PR again would be cut the same
    # way and pay more for nothing new, Reviewer #223)
    return {"sha": r[0]["sha"], "findings": r[0]["findings"], "text": r[0]["text"],
            "unseen": list((rv or {}).get("unseen") or [])}


def _asks_trust(db: DB, sid: str) -> bool:
    """The session's screen shows the folder-trust question (prompts.refresh keeps it, kind 'trust')."""
    import json
    r = db.query("SELECT options FROM prompts WHERE session_id=?", (sid,))
    try:
        return bool(r) and any(o.get("key") == "trust" for o in json.loads(r[0]["options"]))
    except ValueError:
        return False


def _turn_over(db: DB, data, sid: str, s) -> bool:
    """The reviewer's turn has ended, and a Grok turn's report has been mailed (handoff.drain takes its done file):
    ending it earlier would cut off the review's own words."""
    if not s or s[0]["status"] not in ("live", "starting"):
        return True
    if s[0]["activity"] != "idle":
        return False
    row = db.query("SELECT agent, agent_session_id FROM sessions WHERE session_id=?", (sid,))
    if row and row[0]["agent"] != "claude":
        done = Path(data) / row[0]["agent"] / "done"
        if done.is_dir() and any(done.glob(f"*-{row[0]['agent_session_id']}.json")):
            return False
    return True


DIFF_SETTLE = 90             # a diff-only review's reply drained this long ago with no record: it gave no count


TURN_FAILED = "its Grok turn failed"


def _retry_key(r: dict) -> str:
    """One turn retry per PR head and mode, marked apart from `attempts` (refused starts)."""
    return f"grok_retried:{r['repo']}:{r['pr']}:{r['head']}:{r.get('level') or 'diff'}"


def _retried(db: DB, r: dict) -> bool:
    return bool(db.query("SELECT 1 FROM kv WHERE key=?", (_retry_key(r),)))


def _level_mode(it: dict) -> str:
    return "deep" if it.get("level") == "deep" else "diff"


def _grok_covered(db: DB, it: dict, head: str) -> bool:
    """A Grok review recorded on this head covers this item (its mode, or deep for a diff-only one)."""
    from . import review
    return any(_covers(_mode_of(review.of(db, c["session_id"])), _level_mode(it)) for c in db.query(
        "SELECT session_id FROM checks WHERE kind='review' AND agent='grok' AND pr=? AND sha=? AND repo IN (?, ?)",
        (it["pr"], head, it["repo"], _key(it["repo"]))))


def _covers(done: str, asked: str) -> bool:
    """A recorded Grok review covers a request of its mode, and a deep one covers a diff-only one too (the chief, on
    Reviewer #221: Grok is never paid twice for one head); a diff-only one never answers --deep."""
    return done == asked or (done == "deep" and asked == "diff")


def _mode_of(rv: dict | None) -> str:
    """A recorded Grok review's mode; one from before modes was a full review."""
    return (rv or {}).get("mode") or "deep"


def _retry_grok(db: DB, r: dict, why: str, now: float) -> str:
    """A Grok review whose turn failed (not a missing count, not the cap) is queued once more, `RETRY_AFTER` later;
    a second failure goes to Claude Code. The chief and the caller are told."""
    import json
    from . import board, mail
    with db as conn:
        conn.execute("INSERT INTO review_queue(pr, repo, cwd, head, kind, caller, state, created_at, level, callers,"
                     " attempts, not_before, note) VALUES (?,?,?,?, 'grok', ?, 'queued', ?, ?, ?, 0, ?, ?)",
                     (r["pr"], r["repo"], r["cwd"], r["head"], r["caller"], ledger.now_iso(), r.get("level") or "diff",
                      json.dumps(_callers(r)[1:]), now + RETRY_AFTER, f"retry after: {why}"))
        conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, '1')", (_retry_key(r),))   # with the row
    text = (f"The Grok review of #{r['pr']} at {r['head'][:9]} failed: {why} It is queued once more in "
            f"{RETRY_AFTER // 60} minutes; if that fails too, Claude Code's reviewer takes it.")
    for to in dict.fromkeys((board.chief_session(db), r["caller"] if r["caller"] != "owner" else None)):
        if to:
            try:
                mail.send(db, to, text, sender="board", kind="clock")
            except Refused:
                pass
    return "failed, queued once more"


def _grok_stop(db: DB, data, r: dict, s, now: float) -> str | None:
    """Why a running Grok review stops and goes to Claude Code, or None: it cost more than the per-review cap (what
    Grok recorded in its worktree), or a diff-only review's reply gave no `FINDINGS: N` line."""
    from . import grokcost, review
    # only once its turn is over and its reply drained (Grok writes usage.json before the runner's done file): never
    # end a review whose paid reply is about to be recorded
    over = _turn_over(db, data, r["session_id"], s)
    cost = grokcost.review_cost(db, r["worktree"] or "", r["started_at"]) if r.get("worktree") and over else None
    if cost is not None and cost >= grokcost.cap(db):
        return (f"it reached the ${grokcost.cap(db):.2f} per-review cap (${cost:.2f} as Grok recorded it) without "
                "recording a review.")
    rv = review.of(db, r["session_id"]) or {}
    unrec = db.query("SELECT value FROM kv WHERE key=?", (f"review_unrecorded_{r['session_id']}",))
    if unrec:                                # it gave a count, but the record was refused: that, not a missing line
        return f"its reply could not be recorded ({unrec[0]['value']})."
    bad = db.query("SELECT value FROM kv WHERE key=?", (f"review_failed_{r['session_id']}",))
    if bad:                                  # the Grok turn itself failed (sign-in, network): its cause, not a count
        return f"{TURN_FAILED} ({bad[0]['value']})."
    if (rv.get("mode") in ("diff", "deep") and s and s[0]["activity"] == "idle"
            and _turn_over(db, data, r["session_id"], s)
            and db.query("SELECT 1 FROM turns WHERE session_id=? AND role='assistant' LIMIT 1", (r["session_id"],))
            and (_since(s[0]["activity_at"], now) or 0) >= DIFF_SETTLE):
        # a Grok review is one turn: once it has ended unrecorded it will not record (a deep one ran out of steps)
        return ("its diff-only reply gave no FINDINGS line, so Nightdesk could not record it." if rv.get("mode") == "diff"
                else "its full review ended (at its step limit, or without recording) with no review recorded.")
    return None


def _key(repo: str) -> str:
    from .checks import repo_of
    return repo_of(repo) or repo


def _recorded_at(db: DB, r: dict) -> str | None:
    row = db.query("SELECT MIN(at) a FROM checks WHERE kind='review' AND session_id=? AND pr=? AND sha=?",
                   (r["session_id"], r["pr"], r["head"]))
    return row[0]["a"] if row else None


def _since(iso: str | None, now: float) -> float | None:
    from datetime import datetime
    try:
        return now - datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return None


def _moved_on(db: DB, r: dict, now: float) -> str | None:
    """The head a running review's PR has moved to, or None (owner item 770: a review of a replaced head does not
    count, so it stops rather than spend 10-15 minutes). GitHub decides (`review.head_now`), every HEAD_CHECK. A
    review queued for another head of the PR only asks it at once: a queue row's head can be older than the live one
    (a waiting row is moved to the live head only when it starts), so it is never proof (#208's review). A failed
    read is no answer, never a move."""
    key, seen_key = f"reviewq_head_check_{r['id']}", f"reviewq_head_seen_{r['id']}"
    # any kind counts: a row queued for another head says the PR may have moved, whichever desk it is for
    newest = db.query("SELECT MAX(id) AS n FROM review_queue WHERE repo=? AND pr=? AND head<>? AND id>? AND"
                      " state='queued'", (r["repo"], r["pr"], r["head"], r["id"]))[0]["n"]
    seen = db.query("SELECT value FROM kv WHERE key=?", (seen_key,))
    forced = bool(newest) and (not seen or int(seen[0]["value"] or 0) < newest)   # one read per new row, then the cap
    last = db.query("SELECT value FROM kv WHERE key=?", (key,))
    try:
        if not forced and last and now - float(last[0]["value"]) < HEAD_CHECK:
            return None
    except ValueError:
        pass
    with db as conn:
        conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (key, str(now)))
        if forced:
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (seen_key, str(newest)))
    from . import review
    head = review.head_now(r["repo"], r["pr"])
    return head if head and head != r["head"] else None


def _requeue_moved(db: DB, r: dict, head: str) -> list[str]:
    """A review stopped because its PR moved on: its callers move to a review of the new head, queued for them when
    none of its kind is queued or running yet (the chief's call on #208), and each is told in one line. Never raises."""
    import json
    from . import mail
    callers = _callers(r)                    # everyone who asked: each is told, and each gets the new record
    grok = r["kind"] == "grok"               # a Grok review's mode is its own (Reviewer #221): deep never joins diff
    have = db.query("SELECT * FROM review_queue WHERE repo=? AND pr=? AND kind=? AND head=? AND state IN ('queued','running')"
                    + (" AND level=?" if grok else "") + " ORDER BY id LIMIT 1",
                    (r["repo"], r["pr"], r["kind"], head) + ((r.get("level") or "diff",) if grok else ()))
    if have:                                 # someone queued the new head already: its callers join that one
        it = dict(have[0])
        with db as conn:
            conn.execute("UPDATE review_queue SET callers=? WHERE id=?",
                         (json.dumps(list(dict.fromkeys(_callers(it) + callers))), it["id"]))
        text = (f"#{r['pr']} moved on to {head[:9]}, so its {SLOTS[r['kind']]['name']} review of {r['head'][:9]} was "
                "stopped; the review of the new head already queued will reach you too.")
        for to in callers:
            if to and to != "owner" and to not in _callers(it):
                try:
                    mail.send(db, to, text, sender="board", kind="clock")
                except Refused:
                    pass
        return [f"#{r['pr']} {r['kind']}: its callers joined the new head's review"]
    cwd = r["cwd"] if r["cwd"] and os.path.isdir(r["cwd"]) else r["repo"]
    try:
        it = enqueue(db, cwd, r["pr"], r["kind"], r["caller"], r.get("level") or "medium")
        with db as conn:
            conn.execute("UPDATE review_queue SET callers=? WHERE id=?",
                         (json.dumps(list(dict.fromkeys(_callers(it) + callers))), it["id"]))
        text = (f"#{r['pr']} moved on to {it['head'][:9]}, so its {SLOTS[r['kind']]['name']} review of {r['head'][:9]} "
                "was stopped and one of the new head is queued in its place.")
    except Refused as e:
        text = (f"#{r['pr']} moved on to {head[:9]}, so its {SLOTS[r['kind']]['name']} review of {r['head'][:9]} was "
                f"stopped, and the new head could not be queued ({e}): queue it with {requeue_command(r)}.")
    for to in callers:
        if to and to != "owner":
            try:
                mail.send(db, to, text, sender="board", kind="clock")
            except Refused:
                pass
    return [f"#{r['pr']} {r['kind']}: " + ("requeued for its new head" if "is queued" in text else "not requeued")]


def dispatch(db: DB, data, tmux, adapters: dict, settings, now: float | None = None) -> list[str]:
    """Clock: settle each slot's running review, then start its next one. Returns what it did, one line each."""
    from . import review
    now = time.time() if now is None else now
    did = []
    with db as conn:                             # Grok rows queued before modes (level 'medium') are diff-only ones
        conn.execute("UPDATE review_queue SET level='diff' WHERE kind='grok' AND level NOT IN ('diff','deep')"
                     " AND state IN ('queued','running')")
    for kind, slot in SLOTS.items():
        run = db.query("SELECT * FROM review_queue WHERE kind=? AND state='running' ORDER BY id", (kind,))
        busy = False
        for r in map(dict, run):
            s = db.query("SELECT status, activity, activity_at FROM sessions WHERE session_id=?", (r["session_id"],))
            recorded = db.query("SELECT 1 FROM checks WHERE kind='review' AND session_id=? AND pr=? AND sha=?",
                                (r["session_id"], r["pr"], r["head"]))
            if recorded and _turn_over(db, data, r["session_id"], s):
                _finish(db, data, tmux, adapters, r, "done", "")
                did.append(f"#{r['pr']} {kind}: done")
            elif recorded and (_since(_recorded_at(db, r), now) or 0) >= RECORDED_GRACE:
                _finish(db, data, tmux, adapters, r, "done",
                        f"It recorded its review, but its turn had not ended {RECORDED_GRACE // 60} minutes later "
                        "(a prompt on screen, or a report not drained), so it was ended.")
                did.append(f"#{r['pr']} {kind}: done (ended after its record)")
            elif recorded:
                busy = True                      # recorded, but its turn (and Grok's mailed report) is not over yet
            elif kind == "grok" and (why := _grok_stop(db, data, r, s, now)):
                _finish(db, data, tmux, adapters, r, "failed", why, handed=True)
                if why.startswith(TURN_FAILED) and not _retried(db, r):
                    did.append(f"#{r['pr']} {kind}: {_retry_grok(db, r, why, now)}")   # sign-in, network: once more
                else:
                    _to_claude(db, r, why)
                    did.append(f"#{r['pr']} {kind}: handed to Claude Code ({why})")
            elif (moved := _moved_on(db, r, now)):
                _finish(db, data, tmux, adapters, r, "cancelled",
                        f"The PR moved on to {moved[:9]}, so a review of {r['head'][:9]} would not count.")
                did.append(f"#{r['pr']} {kind}: cancelled (its head moved on)")
                did.extend(_requeue_moved(db, r, moved))
            elif _asks_trust(db, r["session_id"]):
                # nobody answers a trust question for an unattended review (it hung a session before, 0.1.63)
                _finish(db, data, tmux, adapters, r, "failed",
                        "Claude Code stopped to ask whether to trust its worktree, and nobody answers that for an "
                        "unattended review. Trust the repository's folder once from New session, then queue it again.")
                did.append(f"#{r['pr']} {kind}: failed (trust)")
            elif not s or s[0]["status"] not in ("live", "starting"):
                _finish(db, data, tmux, adapters, r, "failed", "Its session ended without recording a review.")
                did.append(f"#{r['pr']} {kind}: failed (ended)")
            elif (s[0]["activity"] == "idle" and (_since(s[0]["activity_at"], now) or 0) >= IDLE_GIVE_UP
                  and db.query("SELECT 1 FROM turns WHERE session_id=? AND role='assistant' LIMIT 1", (r["session_id"],))):
                _finish(db, data, tmux, adapters, r, "failed",
                        f"It replied and then sat idle for {IDLE_GIVE_UP // 60} minutes without recording a review.")
                did.append(f"#{r['pr']} {kind}: failed (idle)")
            elif (_since(r["started_at"], now) or 0) >= MAX_RUN:
                _finish(db, data, tmux, adapters, r, "failed", f"It ran for over {MAX_RUN // 3600} hours.")
                did.append(f"#{r['pr']} {kind}: failed (too long)")
            else:
                busy = True
        if busy or not slot_on(db, kind) or slot["agent"] not in adapters:
            continue
        nxt = db.query("SELECT * FROM review_queue WHERE kind=? AND state='queued' AND COALESCE(not_before, 0) <= ?"
                       " ORDER BY id LIMIT 1", (kind, now))
        if not nxt:
            continue
        it = dict(nxt[0])
        if kind == "grok":
            from . import grokcost
            if _grok_covered(db, it, it["head"]):     # already reviewed: cancelled below, never handed to Claude Code
                pass
            elif grokcost.over_budget(db, now):      # the month's Grok review budget is spent: Claude Code reviews
                with db as conn:
                    took = conn.execute("UPDATE review_queue SET state='cancelled', note=?, ended_at=? WHERE id=? AND"
                                        " state='queued'", ("the month's Grok review budget is spent",
                                                            ledger.now_iso(), it["id"])).rowcount
                if took:
                    _to_claude(db, it, f"this month's Grok review budget is spent (${grokcost.month_reviews(db, now):.2f}"
                               f" of ${grokcost.budget(db):.2f}, Admin, Agents).")
                    did.append(f"#{it['pr']} {kind}: handed to Claude Code (budget)")
                continue
        with db as conn:                         # claim before starting, so two ticks never start it twice
            claimed = conn.execute("UPDATE review_queue SET state='running', started_at=? WHERE id=? AND state='queued'",
                                   (ledger.now_iso(), it["id"])).rowcount
        if not claimed:
            continue
        cwd = it["cwd"] if it["cwd"] and os.path.isdir(it["cwd"]) else it["repo"]   # a builder's worktree may be gone
        try:
            now_head = review.pr_info(it["repo"], it["pr"])["headRefOid"]
        except Refused:
            now_head = it["head"]
        # covered only by a review of this kind: the /code-review and a Claude Code second review share an agent
        covered = [c for c in db.query(
            "SELECT c.session_id FROM checks c WHERE c.kind='review' AND c.pr=? AND c.sha=? AND c.repo IN (?, ?)"
            " AND c.agent=?", (it["pr"], now_head, it["repo"], _key(it["repo"]), slot["agent"]))
            if bool((review.of(db, c["session_id"]) or {}).get("code_review")) == (kind == "code-review")
            and (kind != "grok" or _covers(_mode_of(review.of(db, c["session_id"])), _level_mode(it)))]
        if kind == "grok" and not covered and _grok_covered(db, it, now_head):
            covered = [True]
        other = db.query("SELECT 1 FROM review_queue WHERE pr=? AND repo=? AND kind=? AND head=? AND state='running'"
                         " AND id<>?" + (" AND level=?" if kind == "grok" else ""),
                         (it["pr"], it["repo"], kind, now_head, it["id"]) + ((it.get("level"),) if kind == "grok" else ()))
        if covered or other:
            with db as conn:
                conn.execute("UPDATE review_queue SET state='cancelled', note=?, ended_at=? WHERE id=?",
                             ("the PR's current head is already reviewed" if covered else "already being reviewed",
                              ledger.now_iso(), it["id"]))
            did.append(f"#{it['pr']} {kind}: cancelled (head already covered)")
            continue
        if kind == "grok":                       # again, at the head GitHub gives now: a new head is a new paid review
            from . import grokcost
            if grokcost.over_budget(db, now):
                with db as conn:
                    conn.execute("UPDATE review_queue SET state='cancelled', note=?, ended_at=? WHERE id=?",
                                 ("the month's Grok review budget is spent", ledger.now_iso(), it["id"]))
                _to_claude(db, {**it, "head": now_head}, f"this month's Grok review budget is spent "
                           f"(${grokcost.month_reviews(db, now):.2f} of ${grokcost.budget(db):.2f}, Admin, Agents).")
                did.append(f"#{it['pr']} {kind}: handed to Claude Code (budget)")
                continue
        try:
            grok = {}
            if kind == "grok":                   # owner item 801: diff-only (re-reviews only the new commits), or deep
                from . import grokcost
                mode = "deep" if it.get("level") == "deep" else "diff"
                grok = {"mode": mode, "since": _earlier(db, {**it, "head": now_head}) if mode == "diff" else None,
                        "max_turns": grokcost.steps(db) if mode == "deep" else None}
            out = review.start(db, data, tmux, adapters, settings, pr=it["pr"], cwd=cwd, caller=it["caller"],
                               by=slot["agent"], code_review=(kind == "code-review"),
                               name=f"{slot['name']} #{it['pr']}", level=it.get("level") or "medium", **grok)
        except Refused as e:
            tries = (it.get("attempts") or 0) + 1
            if tries < RETRIES:                  # often gh, git or the network: try again later
                with db as conn:
                    conn.execute("UPDATE review_queue SET state='queued', attempts=?, not_before=?, note=? WHERE id=?",
                                 (tries, now + RETRY_AFTER, f"Start {tries} refused: {e}", it["id"]))
                did.append(f"#{it['pr']} {kind}: could not start ({e}); will try again")
            else:
                _finish(db, data, tmux, adapters, it, "failed", f"It could not start, {tries} times: {e}")
                did.append(f"#{it['pr']} {kind}: could not start ({e})")
            continue
        now_head = (review.of(db, out["session_id"]) or {}).get("head") or it["head"]
        with db as conn:
            conn.execute("UPDATE review_queue SET session_id=?, worktree=?, head=? WHERE id=?",
                         (out["session_id"], out["worktree"], now_head, it["id"]))
            if now_head != it["head"]:           # the PR moved on while it waited: this review covers the new head
                # (a diff-only Grok review never covers a queued --deep one: _covers)
                conn.execute("UPDATE review_queue SET state='cancelled', note='covered by an earlier item', ended_at=?"
                             " WHERE pr=? AND repo=? AND kind=? AND head=? AND state='queued' AND id<>?"
                             + (" AND level<>'deep'" if kind == "grok" and _level_mode(it) == "diff" else ""),
                             (ledger.now_iso(), it["pr"], it["repo"], kind, now_head, it["id"]))
        did.append(f"#{it['pr']} {kind}: started")
    return did


def lines(db: DB) -> list[str]:
    out = []
    for kind, slot in SLOTS.items():
        out.append(f"{slot['name']} desk: {'called in' if slot_on(db, kind) else 'not called in (nd reviewers on)'}.")
        for it in items(db):
            if it["kind"] == kind:
                out.append(f"  #{it['pr']} at {it['head'][:9]}: {it['state']}" + (f" since {it['started_at'][:16]}" if it["started_at"] else ""))
    return out


def owns(db: DB, sid: str) -> bool:
    """The review queue still runs this session: it ends it and removes its worktree once the review is recorded,
    so the owner cannot take it over (lift its limits, keep it at a desk) until then."""
    return bool(db.query("SELECT 1 FROM review_queue WHERE session_id=? AND state='running'", (sid,)))
