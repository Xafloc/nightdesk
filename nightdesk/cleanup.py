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
REMOVE_TIMEOUT = 600
REVIEW_IDLE_DAYS = 2
MAX_LISTED = 30


def _git(cwd: str, *args, timeout: int = 20) -> str | None:
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=timeout)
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
    if any(os.path.realpath(d["cwd"] or "") in (path,) or os.path.realpath(d["cwd"] or "").startswith(path + os.sep)
           for d in db.query("SELECT cwd FROM standing")):
        return "a desk works in it"                     # a stopped desk is restored there
    last = _last_change(path)            # read before git status, which may refresh the index
    status = _git(path, "--no-optional-locks", "-c", "status.showUntrackedFiles=all", "status", "--porcelain",
                  "--ignored", "--untracked-files=all")
    if status is None:
        return "git could not read it"
    if any(ln.startswith("!!") for ln in status.splitlines()):
        return "has ignored files (an .env or local data, say), which removing would delete"
    if status != "":
        return "has uncommitted or untracked work"
    branch, working = w.get("branch"), _working_branch(repo)
    head = _git(path, "rev-parse", "HEAD")
    rec = db.query("SELECT base_sha FROM worktrees WHERE path=?", (path,))
    review_wt = (branch or "").startswith("review/")
    if review_wt and rec and head == rec[0]["base_sha"]:
        pass                                           # a read-only review at the PR head: nothing of its own
    elif head and working and head != _git(repo, "rev-parse", working):
        # its own commits, by commit, not by branch name: a detached worktree has none
        if subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", head, working]).returncode != 0:
            ahead = _git(repo, "rev-list", "--count", f"{working}..{head}")
            return f"has {ahead or 'unknown'} commit(s) not in {working}"
    elif not head or not working:
        return "git could not read its commit or the working branch"
    idle = REVIEW_IDLE_DAYS if review_wt else IDLE_DAYS
    if last is None or now - last < idle * 86400:
        return f"changed in the last {idle} days"
    return None


def _one_workspace(db: DB, folders: list[str]) -> int | None:
    """The workspace of these projects when they share one, so a private workspace's line is worded for it."""
    from .queries import FOLDER_WS
    ws = set()
    for f in folders:
        r = db.query(f"SELECT {FOLDER_WS.format(col='?')} AS w", (f,))
        ws.add(r[0]["w"] if r else None)
    return ws.pop() if len(ws) == 1 else None


def survey(db: DB, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    live = [os.path.realpath(r["cwd"]) for r in db.query("SELECT cwd FROM sessions WHERE status IN ('live','starting')"
                                                          " AND cwd IS NOT NULL")]
    gone, kept = [], []
    ours = {r["path"] for r in db.query("SELECT path FROM worktrees")}
    for repo in _repos(db):
        for w in _linked(repo):
            if os.path.realpath(w["path"]) not in ours:
                continue                 # only worktrees Nightdesk made: never the owner's own, never a release branch
            why = why_kept(db, repo, w, live, now)
            row = {"repo": repo, "path": os.path.realpath(w["path"]), "branch": w.get("branch"),
                   "last": _last_change(os.path.realpath(w["path"]))}
            (kept if why else gone).append({**row, "why": why} if why else row)
    return {"remove": gone, "kept": kept}


def post(db: DB, now: float | None = None) -> int | None:
    """Clock: on Sunday night, one board decision listing the worktrees that can go, if any."""
    from . import weekly
    if not weekly.due(db, "worktrees", now):
        return None
    for k in db.query("SELECT key FROM kv WHERE key LIKE 'worktree_survey_%'"):   # last week's line still open: no new one
        n = int(k["key"].rsplit("_", 1)[-1])
        it = db.query("SELECT state, answer FROM items WHERE id=?", (n,))
        pending = it and (it[0]["state"] in ("open", "parked") or (it[0]["answer"] == "yes" and not db.query(
            "SELECT 1 FROM kv WHERE key=?", (f"worktree_pruned_{n}",))))
        if pending:
            return None                  # last week's line not settled (open, parked, or a YES not acted on yet)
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
                     workspace_id=_one_workspace(db, [w["repo"] for w in rm]),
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
    weekly.yes_ok(db, item, caller, f"worktree_pruned_{item}", "removes worktrees")
    now = time.time() if now is None else now
    live = [os.path.realpath(x["cwd"]) for x in db.query("SELECT cwd FROM sessions WHERE status IN ('live','starting')"
                                                          " AND cwd IS NOT NULL")]
    said = []
    for w in json.loads(r[0]["value"]):
        live = [os.path.realpath(x["cwd"]) for x in db.query("SELECT cwd FROM sessions WHERE status IN ('live','starting')"
                                                              " AND cwd IS NOT NULL")]   # again for each: removals are slow
        listed = {x.get("path") and os.path.realpath(x["path"]): x for x in _linked(w["repo"])}
        cur = listed.get(w["path"])
        why = "no longer a worktree of its repository" if cur is None else why_kept(db, w["repo"], cur, live, now)
        if why and not why.startswith("changed in the last"):      # the week counted when it was listed
            said.append(f"Kept {w['path']}: {why}.")
            continue
        if w.get("last") is not None and (_last_change(w["path"]) or 0) > w["last"] + 1:
            said.append(f"Kept {w['path']}: it was used again after it was listed.")
            continue
        try:
            p = subprocess.run(["git", "-C", w["repo"], "worktree", "remove", w["path"]], capture_output=True, text=True,
                               timeout=REMOVE_TIMEOUT)
            ok = p.returncode == 0
        except subprocess.TimeoutExpired:
            said.append(f"Kept {w['path']}: removing it took over {REMOVE_TIMEOUT // 60} minutes and was stopped; part of "
                        "it may be gone. Look at it before the next survey.")
            continue
        except OSError:
            ok = False
        if not ok:
            said.append(f"Kept {w['path']}: git would not remove it.")
            continue
        with db as conn:
            conn.execute("DELETE FROM worktrees WHERE path=?", (w["path"],))
        b = w.get("branch")
        gone = b and b != _working_branch(w["repo"]) and _git(w["repo"], "branch", "-d", b) is not None
        said.append(f"Removed {w['path']}" + (f" and branch {b}." if gone else "."))
        control.log_action(data, f"worktree removed {w['path']!r} (board item {item}, by {caller})")
    if any(s.startswith("Removed") for s in said):
        weekly.mark_used(db, f"worktree_pruned_{item}", caller)  # used only once something was removed
    board.add(db, "task", f"Old worktrees: {sum(s.startswith('Removed') for s in said)} removed, "
              f"{sum(s.startswith('Kept') for s in said)} kept.", by="board", done=True, follows=item)
    return said
