"""Decision registers kept on GitHub by govkit's tracker module, shown on the Chief page.

A project has one when its repository's govkit.json turns the tracker on and names the
register's issue number. Nightdesk reads the register (`gh issue view`, read only) and lists
its open decisions and the things only the owner can do. It never edits a register itself:
the owner's answer goes to the project's own session (or the chief), which records it there,
so the register stays the record and nobody invents the owner's answer."""
from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

from . import mail, queries
from .db import DB
from .plugins import repo_root

REFRESH_SECONDS = 600
_cache: dict = {"at": 0.0, "items": []}
ROW_SEP = re.compile(r"^\|\s*[-:| ]+\|\s*$")
GITHUB = re.compile(r"(?:git@github\.com:|https://github\.com/)([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?/?$")


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse(body: str) -> dict:
    """{"actions": [...], "decisions": [...]} from a register's two open tables."""
    sec, out = None, {"actions": [], "decisions": []}
    for line in (body or "").splitlines():
        if line.startswith("### "):
            t = line[4:].strip().lower()
            sec = "actions" if t.startswith("things only an owner") else "decisions" if t.startswith("open decisions") else None
            continue
        if not sec or not line.startswith("|") or ROW_SEP.match(line):
            continue
        c = _cells(line)
        if c and c[0] in ("#", "ID"):
            continue
        if sec == "actions" and len(c) >= 2 and c[1]:
            out["actions"].append({"num": c[0], "action": c[1], "why": c[2] if len(c) > 2 else "",
                                   "blocks": c[3] if len(c) > 3 else ""})
        elif sec == "decisions" and len(c) >= 2 and c[1]:
            out["decisions"].append({"id": c[0], "question": c[1], "decide_by": c[2] if len(c) > 2 else "",
                                     "recommendation": c[3] if len(c) > 3 else ""})
    return out


def _github_repo(root: Path) -> str | None:
    try:
        url = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"], capture_output=True,
                             text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = GITHUB.match(url)
    return m.group(1) if m else None


def discover(db: DB) -> list[dict]:
    """Projects whose repository keeps a govkit decision register."""
    seen, out = set(), []
    for p in queries.projects(db):
        root = repo_root(p["cwd"])
        if not root or root in seen:
            continue
        seen.add(root)
        try:
            g = json.loads((root / "govkit.json").read_text())
        except (OSError, ValueError):
            continue
        t = (g.get("guardrails") or {}).get("tracker") or {}
        num = (t.get("issues") or {}).get("register")
        repo = _github_repo(root) if t.get("enabled") and isinstance(num, int) else None
        if repo:
            out.append({"root": str(root), "repo": repo, "issue": num, "project": root.name,
                        "workspace_id": p.get("workspace_id")})
    return out


def fetch(entry: dict) -> dict:
    try:
        r = subprocess.run(["gh", "issue", "view", str(entry["issue"]), "--repo", entry["repo"], "--json", "body,url,state"],
                           capture_output=True, text=True, timeout=30)
        d = json.loads(r.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {**entry, "error": "Could not read it from GitHub (is `gh` signed in?).", "actions": [], "decisions": []}
    return {**entry, "url": d.get("url"), "state": d.get("state"), "error": None, **parse(d.get("body") or "")}


def refresh(db: DB, force: bool = False) -> list[dict]:
    """Read every register again, at most every ten minutes unless forced."""
    if not force and _cache["items"] and time.time() - _cache["at"] < REFRESH_SECONDS:
        return _cache["items"]
    items = [fetch(e) for e in discover(db)]
    _cache.update(at=time.time(), items=items)
    return items


def view(db: DB, ws=None) -> dict:
    items = [i for i in _cache["items"] if queries.ws_match(ws, i.get("workspace_id"))]
    return {"registers": items, "read_at": _cache["at"] or None,
            "open": sum(len(i["decisions"]) for i in items), "actions": sum(len(i["actions"]) for i in items)}


def new_decisions(db: DB) -> list[tuple[dict, dict]]:
    """Open decisions not seen before (remembered in kv), for one notification each."""
    from .clock import get, put
    seen = set(json.loads(get(db, "registers_seen") or "[]"))
    first = not get(db, "registers_seen")
    fresh = []
    for reg in _cache["items"]:
        for d in reg["decisions"]:
            key = f"{reg['repo']}#{reg['issue']}:{d['id']}"
            if key not in seen:
                seen.add(key)
                if not first:
                    fresh.append((reg, d))
    put(db, "registers_seen", json.dumps(sorted(seen)))
    return fresh


def _desk_for(db: DB, root: str) -> str | None:
    """The live session working in this repository: its standing desk first, else the latest."""
    rows = db.query("SELECT s.session_id, s.cwd, st.name AS desk FROM sessions s LEFT JOIN standing st"
                    " ON st.agent = s.agent AND st.agent_session_id = s.agent_session_id"
                    " WHERE s.status='live' ORDER BY (st.name IS NULL), s.last_seen DESC")
    for r in rows:
        if r["cwd"] and str(repo_root(r["cwd"])) == root:
            return r["session_id"]
    return None


def answer(db: DB, repo: str, issue: int, item: str, text: str, kind: str) -> dict:
    """The owner decided a register item. Mail it to the project's session (or the chief), which
    records it in the register on GitHub and acts on it."""
    from . import board, control
    reg = next((r for r in _cache["items"] if r["repo"] == repo and r["issue"] == issue), None)
    if reg is None:
        raise control.Refused("That register is not one Nightdesk knows. Refresh and try again.")
    rows = (reg["decisions"] if kind == "decision" else reg["actions"] if kind == "action"
            else reg["decisions"] + reg["actions"])          # a chat may be about either
    row = next((r for r in rows if (r.get("id") or r.get("num")) == item), None)
    if row is None:
        raise control.Refused("That item is no longer open in the register.")
    text = (text or "").strip()
    if kind == "decision" and not text:
        raise control.Refused("Write your decision.")
    if kind == "chat" and not text:
        raise control.Refused("Write your question or the change you want.")
    to = _desk_for(db, reg["root"]) or board.chief_session(db)
    if to is None:
        raise control.Refused("Neither a session in that project nor the chief is at a desk to record it.")
    if kind == "decision":
        msg = (f"[Nightdesk: the owner decided {item} in the decision register {repo}#{issue}]\n"
               f"Question: {row['question']}\nThe owner's decision: {text}\n\n"
               f"Record it: in issue #{issue} of {repo}, move the {item} row from Open decisions to Decided with "
               f"today's date and this answer (gh issue edit {issue} --repo {repo} --body-file ...), remove the "
               f"needs-decision label from issues that waited on it, then act on it.")
    elif kind == "chat":
        from .agents import nd_command
        what = row.get("question") or row.get("action") or ""
        msg = (f"[Nightdesk: the owner asks about {item} in the decision register {repo}#{issue}]\n"
               f"Item: {what}\nThe owner: {text}\n\n"
               f"This is a question or a change, not a decision. Answer the owner on their whiteboard: "
               f"{nd_command()} board note \"<your answer, starting with {item}>\" (or board ask if it needs "
               f"their yes). If the item itself should change, edit its row in issue #{issue} of {repo} and say so.")
    else:
        msg = (f"[Nightdesk: the owner says item {item} in the decision register {repo}#{issue} is done]\n"
               f"Item: {row['action']}" + (f"\nThe owner adds: {text}" if text else "") + "\n\n"
               f"Record it: remove that row from 'Things only an owner can do' in issue #{issue} of {repo}, "
               f"and carry on with anything it was blocking.")
    mid = mail.send(db, to, msg, sender="owner", kind="reply")
    _cache["at"] = 0.0                                   # read the register again soon
    return {"to": mail.label(db, to), "session_id": to, "message_id": mid}
