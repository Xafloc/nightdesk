"""Handoff between agents (docs/SECOND-AGENT.md, section 2).

When a second agent's turn finishes, its runner leaves a file in <data>/<agent>/done/. `drain` (clock) records the
turn's cost (budget.py) and mails a report to the sessions that need to know: the session that asked, the session
that started it (parent), and the project's desks. The report is built by Nightdesk from git, not written by the
agent: branch, base, commits and diff stat; the tests Nightdesk ran for it (`nd report --tests`); and the agent's own
words last, marked as unchecked. The receiver is asked to rerun the tests in its own tree, never to trust a summary.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

from . import budget, ledger, mail, registry, worktrees
from .control import Refused
from .db import DB

log = logging.getLogger("nightdesk")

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
REVIEW_PARTS = 3               # a review's report in at most this many messages (mail.AGENT_PER_HOUR is 30 a sender)
SEND_TRIES = 5                 # a report part refused this many ticks: its words are given up, said in one message
HOURLY = "in the last hour"    # mail.send's words for a sender past AGENT_PER_HOUR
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
    if rv:                                       # a review's findings are paid for: up to REVIEW_PARTS messages, well
        # (room for the split at line ends, which leaves each part short by at most a line)
        room = max(room, REVIEW_PARTS * (MAX_CHARS - 40) - len("\n".join(lines + tail)) - 6000)   # under the hourly limit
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


def parts(text: str, size: int | None = None) -> list[str]:
    """A report cut at line ends into messages mail accepts, each marked (part i of n); one part when it fits."""
    size = size or mail.MAX_CHARS - 40
    if len(text) <= size:
        return [text]
    pieces = []
    for line in text.splitlines(keepends=True):     # a single line past the limit is cut where it must be
        pieces.extend(line[i:i + size] for i in range(0, len(line), size))
    out, cur = [], ""
    for piece in pieces:
        if cur and len(cur) + len(piece) > size:
            out.append(cur)
            cur = ""
        cur += piece
    out.append(cur)
    return [f"(part {i} of {len(out)})\n{p}" for i, p in enumerate(out, 1)]


def _progress(db: DB, key: str, done_n: int, tries: int) -> None:
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, json.dumps([done_n, tries])))


def drain(db: DB, data: Path, limit: int = 20) -> int:
    """Finished turns of every second agent: record the cost, mail the report. Each file is handled once."""
    sent = 0
    for agent in [a for a in registry.known() if a != "claude"]:
        d = Path(data) / agent / "done"
        if not d.is_dir():
            continue
        handled = d / "handled"
        handled.mkdir(exist_ok=True, mode=0o700)
        for f in sorted(d.glob("*.json"))[:limit]:
            try:
                fd = os.open(f, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
                with os.fdopen(fd) as fh:
                    t = json.load(fh)
                from .ids import session_id
                sid = session_id(agent, str(t["sessionId"]))
            except (OSError, ValueError, KeyError, TypeError):
                os.replace(f, handled / (f.name + ".bad"))
                continue
            mark = f"spend_recorded:{agent}:{f.name}"   # once per turn, however often a failed mail retries the file
            if not db.query("SELECT 1 FROM kv WHERE key=?", (mark,)):
                with db as conn:
                    budget.record(db, agent, sid, str(t.get("ts") or ledger.now_iso()), t.get("costUsd"), t.get("usage"),
                                  conn=conn)
                    conn.execute("INSERT OR IGNORE INTO kv(key, value) VALUES (?, '1')", (mark,))
            signin(db, agent, sid, t.get("exit") == 0, str(t.get("text") or ""))
            from . import review           # a diff-only review has no tools: Nightdesk records it from its reply
            review.record_diff(db, data, sid, str(t.get("text") or ""), t.get("exit"), t.get("stopReason"))
            with db as conn:          # sessions started before 0.1.82 had no path until the full import found it
                conn.execute("UPDATE sessions SET transcript_path=? WHERE session_id=? AND transcript_path IS NULL",
                             (str(Path(data) / agent / "transcripts" / f"{t['sessionId']}.jsonl"), sid))
            prev = db.query("SELECT value FROM kv WHERE key=?", (f"handoff_since_{sid}",))
            since = prev[0]["value"] if prev else ""
            # built once per file and kept (Reviewer #225): a retry sends the same parts, never a rebuilt, shifted text
            tkey = f"report_text:{agent}:{f.name}"
            kept = db.query("SELECT value FROM kv WHERE key=?", (tkey,))
            if kept:
                text = kept[0]["value"]
            else:
                text = report(db, sid, since, str(t.get("text") or ""), t.get("exit"))
                with db as conn:
                    conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (tkey, text))
            pending = False
            for to in recipients(db, sid, t.get("fromSession")):
                # each recipient's progress is kept (Reviewer #223): a retry never sends a part twice, a refused part
                # waits for the next tick (the hourly limit passes), and after SEND_TRIES the words are given up once
                key = f"report_sent:{agent}:{f.name}:{to}"
                got = db.query("SELECT value FROM kv WHERE key=?", (key,))
                done_n, tries = (json.loads(got[0]["value"]) if got else [0, 0])
                if done_n < 0:
                    continue                 # this recipient has it (or its words were given up and it was told)
                from .leaks import find
                ps = parts(text) if not find(text) else []     # key-shaped words: never sent, the fallback instead
                try:
                    for i, part in enumerate(ps):
                        if i < done_n:
                            continue
                        mail.send(db, to, part, sender=sid, kind="mail", fyi=True)
                        done_n = i + 1
                        _progress(db, key, done_n, tries)
                    if not ps:
                        raise Refused("its words look like a key, so they were not sent")
                    _progress(db, key, -1, tries)
                    sent += 1
                except Exception as e:
                    if ps and HOURLY in str(e):   # the sender's hourly limit: it passes, so wait without counting
                        _progress(db, key, done_n, tries)
                        pending = True
                        continue
                    tries += 1
                    if tries < SEND_TRIES and ps:
                        _progress(db, key, done_n, tries)
                        pending = True
                        continue
                    try:                     # the report without its words, once; a refusal here is never raised
                        note = (f"(its words were not sent: {e}" + (f"; {done_n} of {len(ps)} parts went" if done_n else "")
                                + ")")
                        mail.send(db, to, report(db, sid, since, note, t.get("exit")), sender=sid, kind="mail", fyi=True)
                        sent += 1
                    except Exception as e2:
                        if HOURLY in str(e2) or tries < SEND_TRIES:   # the hourly limit passes: wait, uncounted
                            _progress(db, key, done_n, tries)
                            pending = True
                            continue
                        log.warning("handoff: report for %s to %s given up: %s", sid, to, e2)
                    _progress(db, key, -1, tries)
            if pending:
                continue                     # the file stays for the next tick; recipients already done are skipped
            with db as conn:
                conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                             (f"handoff_since_{sid}", ledger.now_iso()))
            os.replace(f, handled / f.name)
            with db as conn:
                pre = f"report_sent:{agent}:{f.name}:"   # by prefix, never LIKE: _ and % in a name are not wildcards
                conn.execute("DELETE FROM kv WHERE key IN (?, ?) OR substr(key, 1, ?)=?", (mark, tkey, len(pre), pre))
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

