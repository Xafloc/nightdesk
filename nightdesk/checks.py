"""Recorded checks on a commit (docs/UPKEEP.md sections 1 and 3): verify runs and code reviews.

A verify skill is instructions for an agent, not a command, so Nightdesk never runs one. The session that ran it
records what happened with `nd verify pass|fail "WHAT IT SAW"`, against the commit its folder is on; a folder with
uncommitted changes is refused, since the run would not prove any commit. A review session records its result with
`nd reviewed PR --findings N "SUMMARY"`, against its worktree's head. `nd checks PR` shows the chief what was
recorded on the PR's head commit, and the PR's size against `GROK_REVIEW_LINES` (owner, item 562: a Grok review too
above 400 changed lines). Records are facts about who said what on which commit; they are never edited.
"""
from __future__ import annotations

import os
import subprocess

from . import control, ledger
from .control import Refused
from .db import DB

GROK_REVIEW_LINES = 400
TEXT_MAX = 1000


def _git(cwd: str, *args) -> str | None:
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def repo_of(cwd: str) -> str | None:
    """The main repository a folder belongs to, a worktree's included (its common git folder's parent)."""
    common = _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return os.path.realpath(os.path.dirname(common.rstrip("/"))) if common else None


def _text(text) -> str:
    t = " ".join(str(text or "").split())
    if not t:
        raise Refused("Say what it checked and what it saw.")
    if len(t) > TEXT_MAX:
        raise Refused(f"Keep it under {TEXT_MAX} characters; the detail belongs in your mail.")
    from .leaks import refuse_secrets
    refuse_secrets(t, "the record")
    return t


def _agent(db: DB, sid: str) -> str | None:
    r = db.query("SELECT agent FROM sessions WHERE session_id=?", (sid,))
    return r[0]["agent"] if r else None


def record_verify(db: DB, data, caller: str, cwd: str, result: str, text) -> dict:
    if result not in ("pass", "fail"):
        raise Refused("Say pass or fail.")
    t = _text(text)
    sha = _git(cwd, "rev-parse", "HEAD")
    repo = repo_of(cwd)
    if not sha or not repo:
        raise Refused("Run it inside the git repository you verified.")
    if _git(cwd, "status", "--porcelain", "--untracked-files=no"):
        raise Refused("This folder has uncommitted changes, so a verify run here proves no commit. Commit, verify the "
                      "commit, then record it.")
    with db as conn:
        cur = conn.execute("INSERT INTO checks(kind, repo, sha, pr, result, findings, text, session_id, agent, at)"
                           " VALUES ('verify',?,?,NULL,?,NULL,?,?,?,?)",
                           (repo, sha, result, t, caller, _agent(db, caller), ledger.now_iso()))
    control.log_action(data, f"verify {result} recorded on {sha[:9]} in {repo!r} by {caller}")
    return {"id": cur.lastrowid, "sha": sha, "repo": repo, "result": result}


def record_review(db: DB, data, caller: str, cwd: str, pr: int, findings, text) -> dict:
    from . import review
    rv = review.of(db, caller)
    if not rv or int(rv.get("pr") or 0) != int(pr):
        raise Refused(f"Only the review session Nightdesk started for #{pr} (nd review) records its review.")
    try:
        n = int(findings)
    except (TypeError, ValueError):
        raise Refused("Say how many findings: --findings N (0 for none).")
    if n < 0:
        raise Refused("Findings cannot be fewer than none.")
    t = _text(text)
    sha, repo = _git(cwd, "rev-parse", "HEAD"), repo_of(cwd)
    if not sha or not repo:
        raise Refused("Run it inside the review's worktree.")
    with db as conn:
        cur = conn.execute("INSERT INTO checks(kind, repo, sha, pr, result, findings, text, session_id, agent, at)"
                           " VALUES ('review',?,?,?,?,?,?,?,?,?)",
                           (repo, sha, int(pr), "pass" if n == 0 else "findings", n, t, caller,
                            rv.get("by") or _agent(db, caller), ledger.now_iso()))
    control.log_action(data, f"review of #{pr} recorded on {sha[:9]} by {caller}: {n} finding(s)")
    return {"id": cur.lastrowid, "sha": sha, "repo": repo, "findings": n}


def on(db: DB, repo: str, sha: str) -> list[dict]:
    return [dict(r) for r in db.query("SELECT * FROM checks WHERE repo=? AND sha=? ORDER BY id", (repo, sha))]


def latest_verify(db: DB, repo: str | None) -> dict | None:
    if not repo:
        return None
    r = db.query("SELECT * FROM checks WHERE kind='verify' AND repo=? ORDER BY id DESC LIMIT 1",
                 (os.path.realpath(repo),))
    return dict(r[0]) if r else None


def size(repo: str, base: str, head: str) -> int | None:
    out = _git(repo, "diff", "--numstat", f"{base}..{head}")
    if out is None:
        return None
    n = 0
    for ln in out.splitlines():
        a, d, *_ = ln.split("\t") + ["", ""]
        n += (int(a) if a.isdigit() else 0) + (int(d) if d.isdigit() else 0)
    return n


def _running_reviews(db: DB, pr: int, repo: str) -> list[dict]:
    """Review sessions Nightdesk started for this PR that are still running."""
    out = []
    for r in db.query("SELECT k.key, k.value, s.status, s.cwd FROM kv k JOIN sessions s ON k.key = 'review_' || s.session_id"
                      " WHERE k.key LIKE 'review_%' AND s.status IN ('starting', 'live')"):
        try:
            v = __import__("json").loads(r["value"])
        except ValueError:
            continue
        if int(v.get("pr") or 0) == int(pr) and repo_of(r["cwd"] or "") == repo:
            out.append(v)
    return out


def start_missing(db: DB, data, tmux, adapters: dict, settings, cwd: str, pr: int, caller: str) -> list[str]:
    """`nd checks PR --start`: the reviews the PR's head still lacks, started now. A code review by Claude Code when
    none is recorded or running; a Grok review too above GROK_REVIEW_LINES, when the project allows Grok. Returns what
    it started or why not, one sentence each."""
    from . import allow, review
    s = status(db, cwd, pr)
    repo = repo_of(cwd)
    running = _running_reviews(db, pr, repo)
    said = []
    if any(r.get("code_review") for r in running):
        said.append("A code review of this PR is already running.")
    elif any(r["agent"] == "claude" for r in s["reviews"]):
        said.append("A Claude Code review is already recorded on the head commit.")
    else:
        out = review.start(db, data, tmux, adapters, settings, pr=pr, cwd=cwd, caller=caller, code_review=True)
        said.append(f"Started a code review ({out['tmux_session']}), read-only in {out['worktree']}.")
    if s["grok_review_needed"]:
        if any(r.get("by") == "grok" for r in running):
            said.append("A Grok review of this PR is already running.")
        elif any(r["agent"] == "grok" for r in s["reviews"]):
            said.append("A Grok review is already recorded on the head commit.")
        elif "grok" not in adapters or "grok" not in allow.allowed(db, repo):
            said.append(f"Over {GROK_REVIEW_LINES} changed lines, but Grok is not enabled or not allowed in this project, "
                        "so there is no second-model review: say so when you ask for the go.")
        else:
            out = review.start(db, data, tmux, adapters, settings, pr=pr, cwd=cwd, caller=caller, by="grok")
            said.append(f"Over {GROK_REVIEW_LINES} changed lines: started a Grok review too ({out['tmux_session']}).")
    return said


def status(db: DB, cwd: str, pr: int) -> dict:
    """What is recorded on the PR's head commit, for the chief (`nd checks PR`)."""
    from . import cards, review
    repo = repo_of(cwd)
    if not repo:
        raise Refused("Run it from inside the repository the pull request belongs to.")
    info = review.pr_info(repo, pr)
    head = info["headRefOid"]
    got = on(db, repo, head)
    lines = size(repo, info["base_sha"], head)
    skills = cards.verify_skills(__import__("pathlib").Path(repo))
    return {"pr": pr, "title": info["title"], "head": head, "lines": lines, "verify_skills": skills,
            "verify": [c for c in got if c["kind"] == "verify"], "reviews": [c for c in got if c["kind"] == "review"],
            "grok_review_needed": lines is not None and lines > GROK_REVIEW_LINES}


def status_lines(s: dict) -> list[str]:
    out = [f"#{s['pr']} {s['title']}: head {s['head'][:9]}, "
           + (f"{s['lines']} changed lines" if s["lines"] is not None else "size unknown") + "."]
    if not s["verify_skills"]:
        out.append("Verify: the project has no verify skill.")
    elif not s["verify"]:
        out.append("Verify: nothing recorded on the head commit.")
    for v in s["verify"]:
        out.append(f"Verify {v['result'].upper()} by {v['agent'] or '?'} at {v['at'][:16]}: {v['text']}")
    if not s["reviews"]:
        out.append("Review: nothing recorded on the head commit.")
    for r in s["reviews"]:
        out.append(f"Review by {r['agent'] or '?'} at {r['at'][:16]}: {r['findings']} finding(s). {r['text']}")
    if s["grok_review_needed"]:
        have = any(r["agent"] == "grok" for r in s["reviews"])
        out.append(f"Over {GROK_REVIEW_LINES} changed lines: a Grok review is needed too"
                   + (" (recorded)." if have else ", and none is recorded."))
    return out
