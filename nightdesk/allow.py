"""Which agents may work in a project (owner, item 527; docs/SECOND-AGENT.md).

Claude Code is always allowed. Any other agent only where the owner allowed it, per project, from the project's card
on the page (signed in, same origin): `server.api_project_agents` is the only caller of `save`, and no CLI or mail
path writes it (a test checks). Nightdesk excludes nothing by name: what a project may share with which vendor is the
owner's call, and the page says plainly where the code goes.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import control, ledger, registry
from .control import Refused
from .db import DB

ALWAYS = "claude"


def choices() -> list[dict]:
    """The agents an owner can allow: every one in agents.toml but Claude Code, ready or not."""
    return [{"id": k, "display": v.get("display", k), "vendor": v.get("vendor"), "ready": bool(v.get("enabled", True))}
            for k, v in registry.known().items() if k != ALWAYS]


def project_of(db: DB, cwd: str) -> str | None:
    """The project folder a path belongs to: the folder itself, else its nearest parent with a project row."""
    p = os.path.normpath(cwd or "")
    if not p or p == ".":
        return None
    from . import worktrees
    for _ in range(5):                # a worktree belongs to the project it came from, even one made from a worktree
        wt = worktrees.of(db, p)
        if not wt or wt["repo"] == p:
            break
        p = wt["repo"]
    rows = {r["cwd"] for r in db.query("SELECT cwd FROM projects")}
    while True:
        if p in rows:
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent


def allowed(db: DB, cwd: str) -> list[str]:
    """Claude Code, plus whatever the owner allowed for this folder's project. Unknown or unreadable is Claude only."""
    extra: list[str] = []
    proj = project_of(db, cwd)
    if proj:
        raw = db.query("SELECT agents FROM projects WHERE cwd=?", (proj,))[0]["agents"]
        try:
            val = json.loads(raw) if raw else []
        except ValueError:
            val = []
        names = {c["id"] for c in choices()}
        extra = [a for a in val if isinstance(a, str) and a in names] if isinstance(val, list) else []
    return [ALWAYS] + sorted(set(extra))


def primary(db: DB, cwd: str) -> str:
    """The agent that works in this project's main checkout (owner, item 549). Claude Code unless the owner chose
    another one that the project also allows; anything else reads as Claude Code."""
    proj = project_of(db, cwd)
    if not proj:
        return ALWAYS
    r = db.query("SELECT primary_agent FROM projects WHERE cwd=?", (proj,))
    p = r[0]["primary_agent"] if r else None
    return p if p and p in allowed(db, cwd) else ALWAYS


def reviewer(db: DB, cwd: str) -> str | None:
    """Who reviews this project's pull requests (rule 9, owner item 765): an agent the owner chose on its card, or
    None for the default, an agent other than the one that wrote the change (checks.reviewers)."""
    proj = project_of(db, cwd)
    r = db.query("SELECT reviewer FROM projects WHERE cwd=?", (proj,)) if proj else []
    return (r[0]["reviewer"] or None) if r else None


def set_reviewer(db: DB, data: Path, cwd: str, agent) -> dict:
    """The owner's choice of reviewer for one project: an agent, or None (not the author). Page only
    (server.api_project_agents). An agent not allowed here can be chosen; `nd checks` then says it cannot review."""
    if agent is not None and agent not in [ALWAYS] + [c["id"] for c in choices()]:
        raise Refused("Choose the reviewer from the list.")
    if not cwd or not db.query("SELECT 1 FROM projects WHERE cwd=?", (cwd,)):
        raise Refused("Nightdesk does not know that project.")
    with db as conn:
        conn.execute("UPDATE projects SET reviewer=? WHERE cwd=?", (agent, cwd))
    control.log_action(data, f"project {cwd!r} reviewer set to {agent or 'not the author'}")
    return {"cwd": cwd, "agents": allowed(db, cwd), "primary": primary(db, cwd), "reviewer": reviewer(db, cwd)}


def set_primary(db: DB, data: Path, cwd: str, agent) -> dict:
    """The owner's choice of primary agent for one project. Page only (server.api_project_agents)."""
    if agent not in [ALWAYS] + [c["id"] for c in choices()]:
        raise Refused("Choose the primary agent from the list.")
    if agent != ALWAYS and agent not in allowed(db, cwd):
        raise Refused("Allow that agent in this project first; then it can be the primary.")
    if not cwd or not db.query("SELECT 1 FROM projects WHERE cwd=?", (cwd,)):
        raise Refused("Nightdesk does not know that project.")
    with db as conn:
        conn.execute("UPDATE projects SET primary_agent=? WHERE cwd=?", (None if agent == ALWAYS else agent, cwd))
    control.log_action(data, f"project {cwd!r} primary agent set to {agent}")
    return {"cwd": cwd, "agents": allowed(db, cwd), "primary": primary(db, cwd)}


def check(db: DB, cwd: str, agent: str) -> None:
    """Refuse to start an agent the owner has not allowed in this project."""
    if agent in allowed(db, cwd):
        return
    display = registry.known().get(agent, {}).get("display", agent)
    raise Refused(f"{display} is not allowed in this project. Only the owner can allow it, on the project's card.")


def save(db: DB, data: Path, cwd: str, agents) -> dict:
    """The owner's choice for one project. Page only."""
    if not isinstance(agents, list) or not all(isinstance(a, str) for a in agents):
        raise Refused("Choose agents from the list.")
    names = {c["id"] for c in choices()}
    bad = [a for a in agents if a not in names]
    if bad:
        raise Refused("Nightdesk does not know an agent called " + ", ".join(sorted(bad)) + ".")
    if not cwd or not (db.query("SELECT 1 FROM projects WHERE cwd=?", (cwd,))
                       or db.query("SELECT 1 FROM sessions WHERE cwd=? LIMIT 1", (cwd,))):
        raise Refused("Nightdesk does not know that project.")
    value = json.dumps(sorted(set(agents))) if agents else None
    with db as conn:
        conn.execute("INSERT INTO projects(cwd, agents, created_at) VALUES (?,?,?)"
                     " ON CONFLICT(cwd) DO UPDATE SET agents=excluded.agents", (cwd, value, ledger.now_iso()))
    control.log_action(data, f"project {cwd!r} agents set to {[ALWAYS] + sorted(set(agents))}")
    return {"cwd": cwd, "agents": allowed(db, cwd), "primary": primary(db, cwd)}
