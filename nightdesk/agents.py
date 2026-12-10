"""Named agents and their desks.

A named agent is a Claude Code agent file (`~/.claude/agents/<name>.md`). Nightdesk ships
templates for a few roles and installs them on request, never over an existing file.

A role desk is a standing session created *as* that agent (`claude --agent <name>`). The agent
is fixed when the conversation is created, so a desk is always resumed, never re-created as
another agent. Its first turn is one shared greeting from Nightdesk; agent files never carry an
auto-submitted prompt of their own.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from . import control, ledger, standing, tmuxctl
from .config import Settings
from .db import DB
from .paths import REPO, data_dir

TEMPLATES = REPO / "templates" / "agents"
GREETING = ("Nightdesk has just called you to your desk. Greet the owner in one short line, "
            "then wait for them. Do not start any work.")
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
FIRST = "chief"   # sits first in the office


def nd_command() -> str:
    """The `nd` that agents should run: the one beside this Python, which is always this install."""
    beside = Path(sys.executable).parent / "nd"
    return str(beside) if beside.exists() else "nd"


def agents_dir(adapter) -> Path:
    return Path(adapter.config_dir) / "agents"


def office_dir() -> Path:
    """Where role desks run. One folder, so Claude Code asks to trust it only once."""
    return data_dir() / "office"


def templates() -> list[dict]:
    out = []
    for f in sorted(TEMPLATES.glob("*.md")):
        text = f.read_text()
        m = re.search(r"^description:\s*(.+)$", text, re.M)
        out.append({"template": f.stem, "description": m.group(1).strip() if m else ""})
    return out


def install(adapter, template: str, name: str | None = None) -> dict:
    """Copy a template into the agents folder. Refuses to replace an existing agent file."""
    src = TEMPLATES / f"{template}.md"
    if not re.fullmatch(r"[a-z0-9-]+", template or "") or not src.is_file():
        raise control.Refused("There is no such template.")
    if template == "blank" and not name:
        raise control.Refused("Give the new agent a name, like 'builder'.")
    name = (name or template).strip().lower()
    if not NAME.match(name) or name == "change-me":
        raise control.Refused("An agent name is lower case letters, digits and dashes, like 'builder'.")
    folder = agents_dir(adapter)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{name}.md"
    if dest.exists():
        raise control.Refused(f"An agent called {name} already exists ({dest}). Nightdesk does not replace it.")
    text = src.read_text().replace("{{ND}}", nd_command())
    text = re.sub(r"^name:\s*.+$", f"name: {name}", text, count=1, flags=re.M)
    if re.search(r"^initialPrompt:", text, re.M):
        raise control.Refused("That template has an initialPrompt, which would run work nobody asked for.")
    tmp = dest.with_suffix(".md.tmp")
    tmp.write_text(text)
    os.replace(tmp, dest)
    return {"name": name, "path": str(dest)}


def desks(db: DB, adapter, ws=None) -> list[dict]:
    """The office: role desks first (the chief, then A to Z), then project desks in the owner's
    order. An installed agent with no desk yet is shown dark, ready to be called in."""
    from .queries import office
    rows = office(db, ws)
    roles = {r["role"]: r for r in rows if r.get("role")}
    installed = adapter.named_agents()
    out = []
    order = sorted(set(installed) | set(roles), key=lambda r: (r != FIRST, r))
    for role in order:
        if ws is not None and role not in roles:
            continue   # a desk never called in belongs to no workspace yet
        d = roles.get(role) or {"name": role.capitalize(), "agent": adapter.name, "session_id": None,
                                "workspace_id": None, "lit": False, "activity": None, "problem": None}
        out.append({**d, "role": role, "installed": role in installed})
    out += [r for r in rows if not r.get("role")]
    return out


def call(db: DB, data: Path, tmux: tmuxctl.Tmux, adapter, settings: Settings, role: str) -> dict:
    """Bring a named agent to its desk: resume its standing conversation, or start one."""
    row = next((r for r in standing.rows(db) if r["role"] == role), None)
    if row is not None:
        sid = ledger_id(adapter, row["agent_session_id"])
        s = db.query("SELECT status FROM sessions WHERE session_id=?", (sid,))
        if s and s[0]["status"] in ("live", "starting"):
            return {"session_id": sid, "already": True}
        out = control.resume(db, data, tmux, adapter, settings, sid)
        return {**out, "resumed": True}
    if role not in adapter.named_agents():
        raise control.Refused(f"There is no agent file called {role}. Install it from Admin first.")
    folder = office_dir()
    folder.mkdir(parents=True, exist_ok=True)
    name = role.capitalize()
    if any(r["name"].lower() == name.lower() for r in standing.rows(db)):
        name = f"{name} desk"
    out = control.launch(db, data, tmux, adapter, settings, cwd=str(folder), name=name, prompt=GREETING,
                         agent_name=role, check_root=False)
    standing.add(db, adapter.name, out["agent_session_id"], name, str(folder), role=role)
    control.log_action(data, f"desk created role={role} session={out['agent_session_id']}")
    return {**out, "created": True}


def ledger_id(adapter, asid: str) -> str:
    from .ids import session_id
    return session_id(adapter.name, asid)
