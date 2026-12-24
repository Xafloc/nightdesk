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
         "grok": {"agent": "grok", "name": "Grok Reviewer"}}
IDLE_GIVE_UP = 30 * 60
MAX_RUN = 2 * 3600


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


def enqueue(db: DB, cwd: str, pr: int, kind: str, caller: str) -> dict:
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
    same = db.query("SELECT * FROM review_queue WHERE repo=? AND pr=? AND head=? AND kind=? AND state IN ('queued','running')",
                    (repo, int(pr), head, kind))
    if same:
        return {**dict(same[0]), "new": False}
    with db as conn:
        cur = conn.execute("INSERT INTO review_queue(pr, repo, cwd, head, kind, caller, state, created_at)"
                           " VALUES (?,?,?,?,?,?, 'queued', ?)", (int(pr), repo, cwd, head, kind, caller, ledger.now_iso()))
    return {**dict(db.query("SELECT * FROM review_queue WHERE id=?", (cur.lastrowid,))[0]), "new": True}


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


def _finish(db: DB, data, tmux, adapters, it: dict, state: str, note: str) -> None:
    from . import board, mail
    sid = it["session_id"]
    row = db.query("SELECT agent, cwd, status FROM sessions WHERE session_id=?", (sid,)) if sid else []
    if row and row[0]["status"] in ("live", "starting") and row[0]["agent"] in adapters:
        try:
            control.end(db, data, tmux, adapters[row[0]["agent"]], sid)
        except Refused as e:
            note = (note + f" Its session could not be ended ({e}), so its worktree was kept: end it by hand.").strip()
            state = "failed"
            left = ""
            it = {**it, "worktree": None}          # never remove a folder a reviewer may still be working in
    left = _remove_worktree(db, it["worktree"], it["head"])
    if left:
        note = (note + " " + left[0].upper() + left[1:] + ".").strip()
    with db as conn:
        conn.execute("UPDATE review_queue SET state=?, note=?, ended_at=? WHERE id=?", (state, note or None, ledger.now_iso(), it["id"]))
    if state == "failed":
        text = (f"The {SLOTS[it['kind']]['name']} desk did not finish its review of #{it['pr']} at {it['head'][:9]}: "
                f"{note} Queue it again with nd review {it['pr']}"
                + (" --by grok" if it["kind"] == "grok" else " --code-review") + " if it is still needed.")
        for to in dict.fromkeys((board.chief_session(db), it["caller"] if it["caller"] != "owner" else None)):
            if to:
                try:
                    mail.send(db, to, text, sender="board", kind="clock")
                except Refused:
                    pass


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


def _key(repo: str) -> str:
    from .checks import repo_of
    return repo_of(repo) or repo


def _since(iso: str | None, now: float) -> float | None:
    from datetime import datetime
    try:
        return now - datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return None


def dispatch(db: DB, data, tmux, adapters: dict, settings, now: float | None = None) -> list[str]:
    """Clock: settle each slot's running review, then start its next one. Returns what it did, one line each."""
    from . import review
    now = time.time() if now is None else now
    did = []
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
            elif recorded:
                busy = True                      # recorded, but its turn (and Grok's mailed report) is not over yet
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
        nxt = db.query("SELECT * FROM review_queue WHERE kind=? AND state='queued' ORDER BY id LIMIT 1", (kind,))
        if not nxt:
            continue
        it = dict(nxt[0])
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
        covered = db.query("SELECT 1 FROM checks c WHERE c.kind='review' AND c.pr=? AND c.sha=? AND c.repo IN (?, ?)"
                           " AND c.agent=?", (it["pr"], now_head, it["repo"], _key(it["repo"]), slot["agent"]))
        other = db.query("SELECT 1 FROM review_queue WHERE pr=? AND repo=? AND kind=? AND head=? AND state='running'"
                         " AND id<>?", (it["pr"], it["repo"], kind, now_head, it["id"]))
        if covered or other:
            with db as conn:
                conn.execute("UPDATE review_queue SET state='cancelled', note=?, ended_at=? WHERE id=?",
                             ("the PR's current head is already reviewed" if covered else "already being reviewed",
                              ledger.now_iso(), it["id"]))
            did.append(f"#{it['pr']} {kind}: cancelled (head already covered)")
            continue
        try:
            out = review.start(db, data, tmux, adapters, settings, pr=it["pr"], cwd=cwd, caller=it["caller"],
                               by=slot["agent"], code_review=(kind == "code-review"),
                               name=f"{slot['name']} #{it['pr']}")
        except Refused as e:
            _finish(db, data, tmux, adapters, it, "failed", f"It could not start: {e}")
            did.append(f"#{it['pr']} {kind}: could not start ({e})")
            continue
        now_head = (review.of(db, out["session_id"]) or {}).get("head") or it["head"]
        with db as conn:
            conn.execute("UPDATE review_queue SET session_id=?, worktree=?, head=? WHERE id=?",
                         (out["session_id"], out["worktree"], now_head, it["id"]))
            if now_head != it["head"]:           # the PR moved on while it waited: this review covers the new head
                conn.execute("UPDATE review_queue SET state='cancelled', note='covered by an earlier item', ended_at=?"
                             " WHERE pr=? AND repo=? AND kind=? AND head=? AND state='queued' AND id<>?",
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
