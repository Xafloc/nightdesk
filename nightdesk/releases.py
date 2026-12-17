"""Unreleased work: commits on a project's working branch that its release branch does not have.

Read from each repository's own git, locally: nothing is fetched or changed. A project is
included when its govkit.json names its branches (`branches.working`, `branches.release`). A
commit counts as released when the release branch has it, locally or as last fetched from origin,
so a stale fetch can only overstate, never hide, what is waiting.

Each commit's kind comes from the paths it changes, never its message: a commit that touches only docs, notes,
ignore files, agent skills or design sources is `docs`; anything else is `code`. A project with only docs waiting is
folded into one quiet line; only code counts towards "waiting more than a day".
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


DOC_DIRS = {"docs", "doc", ".claude", ".github/ISSUE_TEMPLATE"}
DOC_EXT = {".md", ".mdx", ".txt", ".rst", ".adoc"}
DOC_NAMES = {".gitignore", ".gitattributes", "LICENSE", "LICENCE", "NOTICE", "AUTHORS", "CODEOWNERS"}
DESIGN_EXT = {".afdesign", ".afphoto", ".afpub", ".psd", ".ai", ".sketch", ".fig", ".xcf", ".kra"}


def is_docs(path: str) -> bool:
    """A path that changes nothing a user runs or sees: docs, notes, ignore files, agent skills, design sources."""
    p = Path(path)
    if p.parts and (p.parts[0] in DOC_DIRS or "/".join(p.parts[:2]) in DOC_DIRS):
        return True
    return p.name in DOC_NAMES or p.suffix.lower() in DOC_EXT | DESIGN_EXT


def _commits(root: Path, rng: list) -> list[dict]:
    """Newest first: each commit's time, subject and kind, from the paths it changes."""
    out = _git(root, "log", "--format=%x01%ct %s", "--name-only", *rng)
    rows = []
    for block in (out or "").split("\x01")[1:]:
        head, _, rest = block.partition("\n")
        ts, _, subject = head.partition(" ")
        files = [f for f in rest.splitlines() if f.strip()]
        rows.append({"at": int(ts) if ts.isdigit() else None, "subject": subject,
                     "kind": "docs" if files and all(is_docs(f) for f in files) else "code"})
    return rows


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
    commits = _commits(root, rng)
    code = [c for c in commits if c["kind"] == "code"]
    unpushed = int(_git(root, "rev-list", "--count", "--no-merges", f"origin/{work}..{work}") or 0) if _ref(root, f"origin/{work}") else None
    return {"project": root.name, "root": str(root), "working": work, "release": rel, "count": n,
            "oldest_at": commits[-1]["at"] if commits else None, "latest": [c["subject"] for c in commits[:3]],
            "code": len(code), "docs": len(commits) - len(code), "kind": "code" if code or not commits else "docs",
            "code_oldest_at": code[-1]["at"] if code else None, "code_latest": [c["subject"] for c in code[:3]],
            "unpushed": unpushed}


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
    rows.sort(key=lambda r: (r["kind"] != "code", r["code_oldest_at"] or r["oldest_at"] or 0))
    _cache.update(at=now, rows=rows)
    return rows
