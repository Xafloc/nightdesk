"""The weekly worktree survey (docs/UPKEEP.md section 5). Nightdesk never removes a worktree by itself: the survey
only lists candidates in one board decision, and `nd worktrees prune --item N` removes exactly those, after the
owner's YES, each one checked again first. Never `--force`; a branch goes only with `git branch -d` (merged only).

A candidate is a linked worktree of a known project's repository with no live session inside it, nothing uncommitted
or untracked, a branch with no commits beyond the repository's working branch, and no change for `IDLE_DAYS`
(`REVIEW_IDLE_DAYS` for a read-only review worktree, branch `review/...`).
"""
from __future__ import annotations

import json
import os
import subprocess
import time

from . import board, control, ledger
from .control import Refused
from .db import DB

IDLE_DAYS = 7
REVIEW_IDLE_DAYS = 2
MAX_LISTED = 30


def _git(cwd: str, *args) -> str | None:
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def _linked(repo: str) -> list[dict]:
    """Linked worktrees of a repository (not the main one), from git's own list."""
    out = _git(repo, "worktree", "list", "--porcelain")
    if not out:
        return []
    items, cur = [], {}
    for ln in out.splitlines() + [""]:
        if not ln:
            if cur:
                items.append(cur)
            cur = {}
        elif ln.startswith("worktree "):
            cur["path"] = ln[9:]
        elif ln.startswith("branch "):
            cur["branch"] = ln[7:].removeprefix("refs/heads/")
        elif ln.startswith(("locked", "prunable", "bare", "detached")):
            cur[ln.split()[0]] = True
    return [w for w in items[1:] if w.get("path")]


def _working_branch(repo: str) -> str | None:
    try:
        gk = json.loads(open(os.path.join(repo, "govkit.json")).read())
        b = (gk.get("branches") or {}).get("working")
        if b and _git(repo, "rev-parse", "--verify", "--quiet", b):
            return b
    except (OSError, ValueError, AttributeError):
        pass
    return _git(repo, "rev-parse", "--abbrev-ref", "HEAD")


def _last_change(path: str) -> float | None:
    gd = _git(path, "rev-parse", "--absolute-git-dir")
    times = []
    for f in ((os.path.join(gd, "index"), os.path.join(gd, "logs", "HEAD"), os.path.join(gd, "HEAD")) if gd else ()):
        try:
            times.append(os.stat(f).st_mtime)
        except OSError:
            pass
    return max(times) if times else None


def _repos(db: DB) -> list[str]:
    """Main repositories of known projects, and every repository Nightdesk made a worktree from."""
    seen = []
    for r in db.query("SELECT repo FROM worktrees UNION SELECT cwd FROM projects"):
        p = r[0]
        if not p or not os.path.isdir(p):
            continue
        top = _git(p, "rev-parse", "--show-toplevel")
        common = _git(p, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if top and common and os.path.realpath(os.path.dirname(common)) == os.path.realpath(top):
            top = os.path.realpath(top)
            if top not in seen:
                seen.append(top)
    return seen


def why_kept(db: DB, repo: str, w: dict, live: list[str], now: float) -> str | None:
    """None if the worktree can go; otherwise the reason it stays, in a few words."""
    path = os.path.realpath(w["path"])
    if not os.path.isdir(path):
        return "folder is gone (git worktree prune tidies that)"
    if w.get("locked"):
        return "locked"
    if any(c == path or c.startswith(path + os.sep) for c in live):
        return "a session is running in it"
    if _git(path, "status", "--porcelain") != "":
        return "has uncommitted or untracked work"
    branch, working = w.get("branch"), _working_branch(repo)
    if branch and working and branch != working:
        ahead = _git(repo, "rev-list", "--count", f"{working}..{branch}")
        if ahead is None or ahead != "0":
            return f"has {ahead or 'unknown'} commit(s) not in {working}"
    idle = REVIEW_IDLE_DAYS if (branch or "").startswith("review/") else IDLE_DAYS
    last = _last_change(path)
    if last is None or now - last < idle * 86400:
        return f"changed in the last {idle} days"
    return None


def survey(db: DB, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    live = [os.path.realpath(r["cwd"]) for r in db.query("SELECT cwd FROM sessions WHERE status IN ('live','starting')"
                                                          " AND cwd IS NOT NULL")]
    gone, kept = [], []
    for repo in _repos(db):
        for w in _linked(repo):
            why = why_kept(db, repo, w, live, now)
            row = {"repo": repo, "path": os.path.realpath(w["path"]), "branch": w.get("branch")}
            (kept if why else gone).append({**row, "why": why} if why else row)
    return {"remove": gone, "kept": kept}


def post(db: DB, now: float | None = None) -> int | None:
    """Clock: on Sunday night, one board decision listing the worktrees that can go, if any."""
    from . import weekly
    if not weekly.due(db, "worktrees", now):
        return None
    s = survey(db, now)
    if not s["remove"]:
        return None
    rm = s["remove"][:MAX_LISTED]
    detail = ("Each is clean (nothing uncommitted or untracked), has no commits beyond its project's working branch, "
              "has no session in it, and has not changed for a week (two days for a review worktree). On YES, "
              "`nd worktrees prune --item N` checks each again and runs `git worktree remove` (never --force), then "
              "`git branch -d` on its branch (merged only).\n\n"
              + "\n".join(f"- {w['path']} ({w['branch'] or 'detached'})" for w in rm)
              + (f"\n\nKept, with work in them or still in use: " + "; ".join(f"{os.path.basename(k['path'])}: {k['why']}"
                 for k in s["kept"][:10]) if s["kept"] else ""))
    n = len(rm)
    item = board.add(db, "decision", f"Remove {n} old worktree{'s' if n != 1 else ''} (clean, merged, unused for a week)?",
                     by="board", detail=detail, recommendation="Yes", reasoning="Nothing in them is unsaved or unmerged.")
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?, ?)", (f"worktree_survey_{item}", json.dumps(rm)))
    return item


def prune(db: DB, data, item: int, caller: str, now: float | None = None) -> list[str]:
    """`nd worktrees prune --item N`: remove the listed worktrees after the owner's YES, each checked again."""
    from . import weekly
    r = db.query("SELECT value FROM kv WHERE key=?", (f"worktree_survey_{item}",))
    if not r:
        raise Refused(f"Board item {item} is not a worktree survey.")
    weekly.yes_once(db, item, caller, f"worktree_pruned_{item}", "removes worktrees")
    now = time.time() if now is None else now
    live = [os.path.realpath(x["cwd"]) for x in db.query("SELECT cwd FROM sessions WHERE status IN ('live','starting')"
                                                          " AND cwd IS NOT NULL")]
    said = []
    for w in json.loads(r[0]["value"]):
        listed = {x.get("path") and os.path.realpath(x["path"]): x for x in _linked(w["repo"])}
        cur = listed.get(w["path"])
        why = "no longer a worktree of its repository" if cur is None else why_kept(db, w["repo"], cur, live, now)
        if why and not why.startswith("changed in the last"):      # the week counted when it was listed
            said.append(f"Kept {w['path']}: {why}.")
            continue
        if _git(w["repo"], "worktree", "remove", w["path"]) is None:
            said.append(f"Kept {w['path']}: git would not remove it.")
            continue
        with db as conn:
            conn.execute("DELETE FROM worktrees WHERE path=?", (w["path"],))
        b = w.get("branch")
        gone = b and b != _working_branch(w["repo"]) and _git(w["repo"], "branch", "-d", b) is not None
        said.append(f"Removed {w['path']}" + (f" and branch {b}." if gone else "."))
        control.log_action(data, f"worktree removed {w['path']!r} (board item {item}, by {caller})")
    board.add(db, "task", f"Old worktrees: {sum(s.startswith('Removed') for s in said)} removed, "
              f"{sum(s.startswith('Kept') for s in said)} kept.", by="board", done=True, follows=item)
    return said
