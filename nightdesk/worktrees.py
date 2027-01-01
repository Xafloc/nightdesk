"""One git worktree per session of a second agent (docs/SECOND-AGENT.md, section 2): never a shared tree.

A worktree is made beside its repository, `<parent>/<repo>.<agent>-<slug>`, on a new branch `agent/<agent>/<slug>`
from the repository's current commit, so it sits under the same launch root and passes the same folder checks.
Its record (table `worktrees`) ties it to its project (allow.py) and keeps the base for the handoff report's diff.
Nightdesk never removes one by itself: the branch may hold work nobody has merged.
"""
from __future__ import annotations

import os
import re
import subprocess
import time

from . import ledger
from .control import Refused
from .db import DB


def _git(cwd: str, *args: str, timeout: int = 30) -> str:
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Refused(f"git {args[0] if args else ''} took longer than {timeout} seconds; nothing was started. Try again.")
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused(f"git could not run: {e}")
    if p.returncode != 0:
        raise Refused("git said: " + ((p.stderr or p.stdout).strip().splitlines() or ["(nothing)"])[-1])
    return p.stdout.strip()


def repo_of(cwd: str) -> str | None:
    try:
        return _git(cwd, "rev-parse", "--show-toplevel")
    except (Refused, OSError, subprocess.SubprocessError):
        return None


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:30].strip("-")
    return s or "task"


def create(db: DB, cwd: str, agent: str, name: str, *, base: str | None = None, prefix: str = "agent",
           unique: bool = False) -> dict:
    """A fresh worktree for one session, from `base` (default: the repository's current commit). Refuses outside
    git: a second agent never works in a shared folder. `unique` (a review): a path never used before, the commit and
    a time in its name, so no session finds an earlier session's work there (#159: a /code-review result from the
    previous review of the same PR, in the same reused folder, was recorded as the next one's)."""
    repo = repo_of(cwd)
    if not repo:
        raise Refused(f"{os.path.basename(cwd) or cwd} is not a git repository. A second agent works on its own branch "
                      "in its own worktree, so it needs one.")
    # The base is the caller's own commit (a handoff from a builder's worktree carries the builder's work). The new
    # worktree is made beside the caller's checkout, as always (inside the folders sessions may start in), and
    # recorded as belonging to the project's main checkout, so allow.project_of finds the project from it too.
    base = _git(repo, "rev-parse", "--verify", (base or "HEAD") + "^{commit}")
    from .checks import project_repo
    owner = project_repo(cwd) or os.path.realpath(repo)
    parent, stem = os.path.dirname(repo), os.path.basename(repo)
    s = slug(name)
    if unique:
        s = f"{s}-{base[:7]}-{_stamp()}"
    for n in range(1, 100):
        tail = s if n == 1 else f"{s}-{n}"
        path, branch = os.path.join(parent, f"{stem}.{agent}-{tail}"), f"{prefix}/{agent}/{tail}"
        if os.path.exists(path):
            continue
        if subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"],
                          capture_output=True).returncode == 0:
            continue
        break
    else:
        raise Refused("Too many worktrees with that name already. Choose another session name.")
    _git(repo, "worktree", "add", "-b", branch, path, base, timeout=120)
    path = os.path.realpath(path)
    with db as conn:
        conn.execute("INSERT INTO worktrees(path, repo, branch, base_sha, agent, created_at) VALUES (?,?,?,?,?,?)",
                     (path, owner, branch, base, agent, ledger.now_iso()))
    return {"path": path, "repo": owner, "branch": branch, "base": base}


def _stamp() -> str:
    """Milliseconds since the epoch in base 36: short, and never the same twice in one place."""
    n, out = time.time_ns() // 1_000_000, ""
    while n:
        n, r = divmod(n, 36)
        out = "0123456789abcdefghijklmnopqrstuvwxyz"[r] + out
    return out


def of(db: DB, cwd: str) -> dict | None:
    """The worktree record for a folder inside one, or None."""
    p = os.path.realpath(cwd or "")
    for r in db.query("SELECT * FROM worktrees"):
        if p == r["path"] or p.startswith(r["path"] + os.sep):
            return dict(r)
    return None
