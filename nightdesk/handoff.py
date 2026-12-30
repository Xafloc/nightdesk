"""Handoff between agents (docs/SECOND-AGENT.md, section 2).

When a second agent's turn finishes, its runner leaves a file in <data>/<agent>/done/. `drain` (clock) records the
turn's cost (budget.py) and mails a report to the sessions that need to know: the session that asked, the session
that started it (parent), and the project's desks. The report is built by Nightdesk from git, not written by the
agent: branch, base, commits and diff stat; the tests Nightdesk ran for it (`nd report --tests`); and the agent's own
words last, marked as unchecked. The receiver is asked to rerun the tests in its own tree, never to trust a summary.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

from . import budget, ledger, mail, registry, worktrees
from .db import DB

DONE_KEEP_DAYS = 7
TEST_TIMEOUT = 15 * 60
TAIL_LINES = 20


def _git(cwd: str, *args: str) -> str:
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=30)
        return p.stdout.strip() if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def preamble(db: DB, cwd: str, nd: str, by_mail: bool = False) -> str:
    """Said once, at the start of a second agent's session: where it works and how its work is reported."""
    nd = shlex.quote(nd)
    wt = worktrees.of(db, cwd)
    where = (f"You are working in {wt['path']}, a git worktree on branch {wt['branch']}, made for this task from "
             f"{wt['base_sha'][:9]}. Other agents work in their own trees; stay in "
             "this one.") if wt else f"You are working in {cwd}."
    if by_mail:                   # a guest Claude Code session: it reports by mail itself
        return (f"[Nightdesk] {where} You are a guest here: commit on this branch only; never merge, reset, rewrite "
                "history, change remotes, push or restart services, and never change the main checkout. When you finish, "
                f"mail whoever asked (`{nd} mail send --to NAME \"...\"`) the branch, what changed, the tests you ran and "
                "their results, and any open questions.")
    return (f"[Nightdesk] {where} Commit your work on this branch; never push, merge or release. "
            f"Run each test command through `{nd} report --tests \"COMMAND\"` so Nightdesk runs it and records the "
            "result for the handoff report. When you finish, your last reply goes to whoever asked, with Nightdesk's "
            "own record of the diff and the tests: end it with any open questions.")


def run_tests(db: DB, sid: str, cwd: str, cmd: str, timeout: int = TEST_TIMEOUT) -> dict:
    """Run a session's test command in its own folder and keep the result. The session's own command, run as it."""
    cmd = (cmd or "").strip()
    if not cmd:
        raise ValueError("no command")
    t0 = time.time()
    try:
        p = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        code, out = p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as e:
        code, out = 124, ((e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")) + \
            f"\n[stopped after {timeout} s]"
    tail = "\n".join(out.strip().splitlines()[-TAIL_LINES:])
    with db as conn:
        conn.execute("INSERT INTO test_runs(session_id, cwd, cmd, exit, tail, ts) VALUES (?,?,?,?,?,?)",
                     (sid, cwd, cmd, code, tail, ledger.now_iso()))
    return {"exit": code, "tail": tail, "seconds": round(time.time() - t0, 1), "output": out}


WORDS_MAX = 14_000             # under mail.MAX_CHARS with room for the git record
CMD_MAX = 200                  # a listed test command, shortened


def report(db: DB, sid: str, since: str | None, text: str, exit_code: int | None) -> str:
    s = db.query("SELECT name, cwd, agent FROM sessions WHERE session_id=?", (sid,))
    s = dict(s[0]) if s else {"name": "?", "cwd": "", "agent": "?"}
    display = registry.known().get(s["agent"], {}).get("display", s["agent"])
    from . import review
    rv = review.of(db, sid)
    lines = [f"[Review of pull request #{rv['pr']} by {display} ({rv['url']}); Nightdesk adds the record from git]"
             if rv else f"[Handoff report from {display} session {s['name']!r}, built by Nightdesk from git]"]
    wt = worktrees.of(db, s["cwd"] or "")
    if wt:
        head = _git(wt["path"], "rev-parse", "HEAD")
        commits = _git(wt["path"], "rev-list", "--count", f"{wt['base_sha']}..HEAD") or "?"
        lines.append(f"Branch {wt['branch']} in {wt['path']}, from {wt['base_sha'][:9]}; now {head[:9] or '?'}, "
                     f"{commits} commit(s).")
        stat = _git(wt["path"], "diff", "--stat", f"{wt['base_sha']}..HEAD").splitlines()
        if stat:
            lines += ["Diff (base..HEAD):"] + ["  " + x for x in stat[:40]] + (["  …"] if len(stat) > 40 else [])
        dirty = [x for x in _git(wt["path"], "status", "--porcelain").splitlines() if x]
        lines.append(f"Uncommitted changes: {len(dirty)} file(s)." if dirty else "Nothing uncommitted.")
    else:
        lines.append(f"Folder {s['cwd']} (not a Nightdesk worktree).")
    runs = db.query("SELECT cmd, exit, tail FROM test_runs WHERE session_id=? AND ts>=? ORDER BY id",
                    (sid, since or "")) if since is not None else []
    if runs:
        lines.append("Tests Nightdesk ran for it (nd report --tests):")
        for r in runs:
            cmd = r["cmd"] if len(r["cmd"]) <= CMD_MAX else r["cmd"][:CMD_MAX - 1] + "…"
            lines.append(f"  {'passed' if r['exit'] == 0 else 'FAILED'} (exit {r['exit']}): {cmd}")
    else:
        lines.append("Tests: none were run through nd report, so nothing here is tested.")
    if exit_code not in (0, None):
        lines.append(f"The turn ended with an error (exit {exit_code}).")
    words = (text or "(no reply)").strip()
    tail = []
    if wt:
        from .agents import nd_command
        from .checks import verify_skills_at
        tip = _git(wt["path"], "rev-parse", "HEAD")
        verify = verify_skills_at(wt["path"], tip) if tip and not rv else []   # the commit handed over, not a checkout
        at = tip[:12] if tip else wt["branch"]
        lines += ["", f"Before relying on it: look at `git diff {wt['base_sha'][:12]}..{at}` in your own tree, "
                      "run the tests yourself, "
                      + (f"then check out {at} (branch {wt['branch']}) with nothing uncommitted, run /verify there (the "
                         f"commit has a verify skill), and record it with `{shlex.quote(nd_command())} verify pass|fail "
                         "\"WHAT IT SAW\"` from that checkout, " if verify else "")
                      + ("" if verify is not None else "(whether that commit has a verify skill could not be read), ")
                      + "and reply with what you got."]
        tail, lines = lines[-2:], lines[:-2]
    # The record is built first; the agent's words get what is left under the mail limit, so they are never dropped.
    from .mail import MAX_CHARS
    room = MAX_CHARS - len("\n".join(lines + tail)) - 200
    room = max(1000, min(WORDS_MAX, room))
    if len(words) > room:                        # a long review was once cut off here and its findings lost
        words = words[:room] + f"\n[… cut at {room:,} characters: the rest is in its window]"
    return "\n".join(lines + ["", "Its own words (not checked by Nightdesk):", words] + tail)


def recipients(db: DB, sid: str, from_session: str | None) -> list[str]:
    out: list[str] = []
    known = {r["session_id"] for r in db.query("SELECT session_id FROM sessions")}
    prow = db.query("SELECT parent_session_id FROM sessions WHERE session_id=?", (sid,))
    for cand in (from_session, prow[0]["parent_session_id"] if prow else None):
        if cand and cand in known and cand != sid and cand not in out:
            out.append(cand)
    from . import board, review
    if review.of(db, sid):                       # a review also goes to the chief (owner, item 527)
        chief = board.chief_session(db)
        if chief and chief in known and chief not in out and chief != sid:
            out.append(chief)
    s = db.query("SELECT cwd FROM sessions WHERE session_id=?", (sid,))
    wt = worktrees.of(db, s[0]["cwd"] or "") if s else None
    if wt:
        from .ids import session_id
        for d in db.query("SELECT agent, agent_session_id, cwd FROM standing WHERE role IS NULL"):
            if os.path.realpath(d["cwd"] or "") == wt["repo"]:
                did = session_id(d["agent"], d["agent_session_id"])
                if did in known and did not in out and did != sid:
                    out.append(did)
    return out


SIGNIN = re.compile(r"not signed in|grok login|authenticat", re.I)


def signin(db: DB, agent: str, sid: str, ok: bool, text: str) -> int | None:
    """A turn that failed because the agent is not signed in puts one host-screen line on the owner's board; the next
    turn that succeeds closes it. Signing in is the owner's alone (docs/SECOND-AGENT.md): Nightdesk never does it."""
    key = f"signin_item_{agent}"
    row = db.query("SELECT value FROM kv WHERE key=?", (key,))
    open_item = int(row[0]["value"]) if row and row[0]["value"] else None
    if open_item and not db.query("SELECT 1 FROM items WHERE id=? AND state IN ('open','answered')", (open_item,)):
        open_item = None
    if ok:
        if open_item:
            from . import board
            board.finish(db, open_item, by="board")
            with db as conn:
                conn.execute("DELETE FROM kv WHERE key=?", (key,))
        return None
    if open_item or not SIGNIN.search(text or ""):
        return open_item
    from . import board
    display = registry.known().get(agent, {}).get("display", agent)
    name = (db.query("SELECT name FROM sessions WHERE session_id=?", (sid,)) or [{"name": None}])[0]["name"] or display
    item = board.add(db, "task", f"{display} is not signed in, so {name} could not run its turn. On the host screen, open a "
                     f"terminal, run `{agent} login` and finish the sign-in in the browser there; then send the prompt "
                     "again. This line closes itself after its next turn works.", by="board", screen=True, session_id=sid)
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, str(item)))
    return item


REPORT_GIVE_UP = 70 * 60   # past the mail cap's hour, so a cap refusal always gets a retry after it rolls over


def _like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def board_max() -> int:
    from . import board
    return board.MAX_SUMMARY


def _give_up(db: DB, data: Path, agent: str, sid: str, name: str, missed: list) -> bool:
    """A report some recipients could not be mailed: retried for REPORT_GIVE_UP, then one board line names the
    session and how many missed it (names and reasons in its detail), so a report is never lost silently. True once
    it is given up; a refused line is logged and tried again on the next tick."""
    key = f"report_retry:{agent}:{name}"
    with db as conn:
        conn.execute("INSERT OR IGNORE INTO kv(key, value) VALUES (?, ?)", (key, str(time.time())))
    first = float(db.query("SELECT value FROM kv WHERE key=?", (key,))[0]["value"])
    if time.time() - first < REPORT_GIVE_UP:
        return False
    names = {r["session_id"]: r["name"] for r in db.query(
        "SELECT session_id, COALESCE(name, session_id) name FROM sessions WHERE session_id IN (%s)"
        % ",".join("?" * (len(missed) + 1)), [sid] + [to for to, _ in missed])}
    display = registry.known().get(agent, {}).get("display", agent)
    me = names.get(sid, sid)
    clip = lambda n, k: n if len(n) <= k else n[:k - 1] + "…"
    who = ", ".join(clip(names.get(to, to), 24) for to, _ in missed)
    line = lambda w: (f"{clip(me, 40)} ({clip(display, 20)}) finished a turn whose report could not be mailed to "
                      f"{len(missed)} recipient(s){w} for over an hour, so it was given up. Read it with `nd read`; "
                      "the detail says who and why.")
    summary = line(f" ({who})")
    if len(summary) > board_max():
        summary = line("")                      # a count only: the names are in the detail
    detail = f"Session: {me}. " + "; ".join(f"{names.get(to, to)}: {why}" for to, why in missed)
    try:
        from . import board
        board.add(db, "note", summary[:board_max()], by="board", session_id=sid, detail=detail[:4000])
    except Exception as e:          # not said yet: logged, and tried again next tick, never dropped silently
        from .control import log_action
        log_action(data, f"report of {me} ({name}) not mailed to {len(missed)} and its board note refused: {e}")
        return False
    return True


def drain(db: DB, data: Path, limit: int = 20) -> int:
    """Finished turns of every second agent. A done file's first pass does everything once: records its cost, runs
    signin, builds its report (kept in kv) and moves handoff_since to the turn's own time. Its mail then goes to each
    recipient once; a refused send keeps the file, and later ticks mail the kept report only to who missed it, until
    REPORT_GIVE_UP. Held files do not count toward `limit`."""
    sent = 0
    for agent in [a for a in registry.known() if a != "claude"]:
        d = Path(data) / agent / "done"
        if not d.is_dir():
            continue
        handled = d / "handled"
        handled.mkdir(exist_ok=True, mode=0o700)
        fresh = 0
        for f in sorted(d.glob("*.json")):
            held = f"report_held:{agent}:{f.name}"
            kept = db.query("SELECT value FROM kv WHERE key=?", (held,))
            if not kept and fresh >= limit:
                continue                    # the rest wait for the next tick; held files keep retrying
            try:
                fd = os.open(f, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                with os.fdopen(fd) as fh:
                    t = json.load(fh)
                from .ids import session_id
                sid = session_id(agent, str(t["sessionId"]))
            except (OSError, ValueError, KeyError, TypeError):
                os.replace(f, handled / (f.name + ".bad"))
                continue
            if kept:
                held_report = json.loads(kept[0]["value"])
            else:
                fresh += 1
                prev = db.query("SELECT value FROM kv WHERE key=?", (f"handoff_since_{sid}",))
                since = prev[0]["value"] if prev else ""
                held_report = {"text": report(db, sid, since, str(t.get("text") or ""), t.get("exit")), "since": since}
                with db as conn:            # once: the cost, the report, and where the next turn's report starts
                    budget.record(db, agent, sid, str(t.get("ts") or ledger.now_iso()), t.get("costUsd"), t.get("usage"),
                                  conn=conn)
                    conn.execute("INSERT INTO kv(key, value) VALUES (?, ?)", (held, json.dumps(held_report)))
                    conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                 (f"handoff_since_{sid}", str(t.get("ts") or ledger.now_iso())))
                    # sessions started before 0.1.82 had no path until the full import found it
                    conn.execute("UPDATE sessions SET transcript_path=? WHERE session_id=? AND transcript_path IS NULL",
                                 (str(Path(data) / agent / "transcripts" / f"{t['sessionId']}.jsonl"), sid))
                signin(db, agent, sid, t.get("exit") == 0, str(t.get("text") or ""))
            missed = []
            for to in recipients(db, sid, t.get("fromSession")):
                got = f"report_mailed:{agent}:{f.name}:{to}"     # a retry mails only who did not get it yet
                if db.query("SELECT 1 FROM kv WHERE key=?", (got,)):
                    continue
                try:
                    try:
                        mail.send(db, to, held_report["text"], sender=sid, kind="mail", fyi=True)
                    except Exception as e:  # key-shaped words, too long: the report goes without its words
                        mail.send(db, to, report(db, sid, held_report["since"], f"(its words were not sent: {e})",
                                                 t.get("exit")), sender=sid, kind="mail", fyi=True)
                except Exception as e:      # the hourly limit, a database error: kept, and tried again next tick
                    missed.append((to, str(e)))
                    continue
                with db as conn:
                    conn.execute("INSERT OR IGNORE INTO kv(key, value) VALUES (?, '1')", (got,))
                sent += 1
            if missed and not _give_up(db, data, agent, sid, f.name, missed):
                continue                    # the done file stays: the next tick retries
            os.replace(f, handled / f.name)
            with db as conn:
                conn.execute("DELETE FROM kv WHERE key=? OR key=? OR key LIKE ? ESCAPE '\\'",
                             (held, f"report_retry:{agent}:{f.name}", _like(f"report_mailed:{agent}:{f.name}:") + "%"))
        cutoff = time.time() - DONE_KEEP_DAYS * 86400
        for old in handled.glob("*"):
            try:
                if old.stat().st_mtime < cutoff:
                    old.unlink()
            except OSError:
                pass
    return sent


def nd_handoff_prompt(task: str, who: str, cwd: str) -> str:
    """What a Claude session's `nd handoff --to <agent>` hands over: the task, and where its work stands."""
    branch = _git(cwd, "rev-parse", "--abbrev-ref", "HEAD") or "?"
    head = _git(cwd, "rev-parse", "--short", "HEAD") or "?"
    dirty = len([x for x in _git(cwd, "status", "--porcelain").splitlines() if x])
    return (f"[Handoff from {who}] {task.strip()}\n\nIts work is on branch {branch} at {head}"
            + (f" ({dirty} uncommitted file(s) there are not in your worktree)" if dirty else "")
            + ". Your worktree starts from that commit.")

