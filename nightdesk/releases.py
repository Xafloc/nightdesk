"""Unreleased work: commits on a project's working branch that its release branch does not have.

Read from each repository's own git, locally: nothing is fetched or changed. A project is
included when its govkit.json names its branches (`branches.working`, `branches.release`). A
commit counts as released when the release branch has it, locally or as last fetched from origin,
so a stale fetch can only overstate, never hide, what is waiting.
"""
from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from . import queries
from .db import DB
from .plugins import repo_root

TTL = 120
_cache: dict = {"at": 0.0, "rows": []}


def _git(root: Path, *args) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def _ref(root: Path, name: str) -> bool:
    return _git(root, "rev-parse", "--verify", "--quiet", name) not in (None, "")


def check(root: Path) -> dict | None:
    """One repository's unreleased work, or None when there is none or it cannot be read."""
    try:
        b = json.loads((root / "govkit.json").read_text()).get("branches") or {}
    except (OSError, ValueError):
        return None
    work, rel = b.get("working"), b.get("release")
    if not work or not rel or work == rel or not _ref(root, work):
        return None
    released = [r for r in (rel, f"origin/{rel}") if _ref(root, r)]
    if not released:
        return None
    rng = ["--no-merges", work, "--not", *released]          # a sync merge is not work waiting
    n = int(_git(root, "rev-list", "--count", *rng) or 0)
    if not n:
        return None
    times = (_git(root, "log", "--format=%ct", *rng) or "").split()
    subjects = (_git(root, "log", "--format=%s", "-n", "3", *rng) or "").splitlines()
    unpushed = int(_git(root, "rev-list", "--count", "--no-merges", f"origin/{work}..{work}") or 0) if _ref(root, f"origin/{work}") else None
    return {"project": root.name, "root": str(root), "working": work, "release": rel, "count": n,
            "oldest_at": int(times[-1]) if times else None, "latest": subjects[:3], "unpushed": unpushed}


def pending(db: DB, now: float | None = None) -> list[dict]:
    now = time.time() if now is None else now
    if now - _cache["at"] < TTL:
        return _cache["rows"]
    seen, rows = set(), []
    live = {r["cwd"]: r["session_id"] for r in db.query(
        "SELECT cwd, session_id FROM sessions WHERE status='live' AND cwd IS NOT NULL ORDER BY last_seen")}
    for p in queries.projects(db):
        root = repo_root(p["cwd"])
        if not root or root in seen or not (root / ".git").exists():
            continue
        seen.add(root)
        r = check(root)
        if r:
            r["workspace_id"] = p.get("workspace_id")
            r["session_id"] = next((sid for cwd, sid in live.items() if cwd == str(root) or cwd.startswith(str(root) + "/")), None)
            rows.append(r)
    rows.sort(key=lambda r: r["oldest_at"] or 0)
    _cache.update(at=now, rows=rows)
    return rows
