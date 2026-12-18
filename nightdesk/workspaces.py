"""Workspaces group projects that share rules: personal work, a client, an employer.

A project is a folder on disk; its workspace is recorded in `projects`. A session belongs to
its project's workspace unless it was moved on its own, which sets sessions.workspace_id.
Nothing is ever guessed into a workspace: a folder no one has filed is Unassigned.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from . import control, ledger
from .config import Settings
from .db import DB
from .queries import NOISE_SQL, OFFICE_SQL, SESSION_WS

Refused = control.Refused
NAME_MAX = 40
COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
FOLDER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,79}$")
COLOURS = ["#3b9eff", "#41c98a", "#b07cf7", "#e8c33c", "#ff6fa5", "#39c5cf", "#c9976b"]


def _name(name) -> str:
    name = " ".join(str(name or "").split())[:NAME_MAX]
    if not name:
        raise Refused("Give the workspace a name.")
    return name


def _wid(wid) -> int | None:
    """None, "", "none" mean Unassigned. Anything else must be an existing workspace."""
    if wid in (None, "", "none"):
        return None
    try:
        return int(wid)
    except (TypeError, ValueError):
        raise Refused("There is no such workspace.")


def _check(db: DB, wid: int | None):
    if wid is not None and not db.query("SELECT 1 FROM workspaces WHERE id=?", (wid,)):
        raise Refused("There is no such workspace.")


def overview(db: DB, include_archived: bool = False) -> dict:
    live = {r[0]: r[1] for r in db.query(
        f"SELECT {SESSION_WS} AS w, COUNT(*) FROM sessions s WHERE s.status IN ('live','starting')"
        f" AND NOT {NOISE_SQL} AND NOT {OFFICE_SQL} GROUP BY w")}
    projects = {r[0]: r[1] for r in db.query(
        "SELECT workspace_id, COUNT(*) FROM projects WHERE workspace_id IS NOT NULL GROUP BY workspace_id")}
    rows = db.query("SELECT * FROM workspaces" + ("" if include_archived else " WHERE archived=0")
                    + " ORDER BY position, id")
    unfiled = db.query(
        f"SELECT COUNT(DISTINCT s.cwd) FROM sessions s WHERE s.cwd IS NOT NULL AND NOT {NOISE_SQL} AND NOT {OFFICE_SQL}"
        " AND NOT EXISTS (SELECT 1 FROM projects p WHERE p.cwd = s.cwd AND p.workspace_id IS NOT NULL)")[0][0]
    return {"workspaces": [{"id": r["id"], "name": r["name"], "colour": r["colour"], "archived": bool(r["archived"]),
                            "allow_push": bool(r["allow_push"]), "private": bool(r["private"]),
                            "live": live.get(r["id"], 0), "projects": projects.get(r["id"], 0)} for r in rows],
            "unassigned": {"live": live.get(None, 0), "projects": unfiled}}


def create(db: DB, name, colour=None) -> dict:
    name = _name(name)
    with db as conn:
        if conn.execute("SELECT 1 FROM workspaces WHERE name = ?", (name,)).fetchone():
            raise Refused(f"There is already a workspace called {name}.")
        if not (colour and COLOUR.match(str(colour))):
            used = {r[0] for r in conn.execute("SELECT colour FROM workspaces")}
            colour = next((c for c in COLOURS if c not in used), COLOURS[0])
        pos = conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM workspaces").fetchone()[0]
        cur = conn.execute("INSERT INTO workspaces(name, colour, position, created_at) VALUES (?,?,?,?)",
                           (name, colour, pos, ledger.now_iso()))
    return {"id": cur.lastrowid}


def update(db: DB, wid, *, name=None, colour=None, archived=None, allow_push=None, private=None) -> dict:
    wid = _wid(wid)
    _check(db, wid)
    with db as conn:
        if name is not None:
            name = _name(name)
            if conn.execute("SELECT 1 FROM workspaces WHERE name = ? AND id <> ?", (name, wid)).fetchone():
                raise Refused(f"There is already a workspace called {name}.")
            conn.execute("UPDATE workspaces SET name=? WHERE id=?", (name, wid))
        if colour is not None:
            if not COLOUR.match(str(colour)):
                raise Refused("A colour is written like #3b9eff.")
            conn.execute("UPDATE workspaces SET colour=? WHERE id=?", (colour, wid))
        if archived is not None:
            conn.execute("UPDATE workspaces SET archived=? WHERE id=?", (int(bool(archived)), wid))
        if private is not None:      # notifications say only that something waits in this workspace
            conn.execute("UPDATE workspaces SET private=? WHERE id=?", (int(bool(private)), wid))
        if allow_push is not None:   # night work in this workspace may push its own branch
            conn.execute("UPDATE workspaces SET allow_push=? WHERE id=?", (int(bool(allow_push)), wid))
    return {"id": wid}


def move(db: DB, wid, delta: int) -> dict:
    wid = _wid(wid)
    _check(db, wid)
    with db as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM workspaces ORDER BY position, id")]
        i = ids.index(wid)
        j = max(0, min(len(ids) - 1, i + (1 if delta > 0 else -1)))
        ids[i], ids[j] = ids[j], ids[i]
        conn.executemany("UPDATE workspaces SET position=? WHERE id=?", [(n, x) for n, x in enumerate(ids)])
    return {"id": wid}


def delete(db: DB, wid) -> dict:
    wid = _wid(wid)
    _check(db, wid)
    n_proj = db.query("SELECT COUNT(*) FROM projects WHERE workspace_id=?", (wid,))[0][0]
    n_sess = db.query("SELECT COUNT(*) FROM sessions WHERE workspace_id=?", (wid,))[0][0]
    if n_proj or n_sess:
        raise Refused(f"That workspace still holds {n_proj} project(s) and {n_sess} session(s) moved on their own. "
                      "Move them out first, or archive it instead.")
    with db as conn:
        conn.execute("DELETE FROM workspaces WHERE id=?", (wid,))
    return {"deleted": wid}


def _known_folder(db: DB, cwd: str) -> bool:
    return bool(db.query("SELECT 1 FROM projects WHERE cwd=?", (cwd,))
                or db.query("SELECT 1 FROM sessions WHERE cwd=? LIMIT 1", (cwd,)))


def assign_project(db: DB, data: Path, cwd: str, wid) -> dict:
    """File a project in a workspace (or Unassigned). Its sessions follow, except any that
    were moved on their own."""
    wid = _wid(wid)
    _check(db, wid)
    if not cwd or not _known_folder(db, cwd):
        raise Refused("Nightdesk does not know that project.")
    with db as conn:
        conn.execute("INSERT INTO projects(cwd, workspace_id, created_at) VALUES (?,?,?)"
                     " ON CONFLICT(cwd) DO UPDATE SET workspace_id=excluded.workspace_id",
                     (cwd, wid, ledger.now_iso()))
    control.log_action(data, f"project {cwd!r} -> workspace {wid}")
    return {"cwd": cwd, "workspace_id": wid}


def file_by_name(db: DB, data: Path, cwd: str, workspace: str, by: str) -> dict:
    """`nd projects NAME --workspace WS`: the same filing as the page, by the workspace's name ("none" for
    Unassigned). A private workspace hides its lines from notifications, so only the owner at a terminal files a
    project into one or out of one."""
    want = " ".join(str(workspace or "").split())
    if want.lower() in ("", "none", "unassigned"):
        wid = None
    else:
        rows = db.query("SELECT id FROM workspaces WHERE name=? COLLATE NOCASE AND archived=0", (want,))
        if not rows:
            names = ", ".join(r["name"] for r in db.query("SELECT name FROM workspaces WHERE archived=0 ORDER BY position, id"))
            raise Refused(f"There is no workspace called {want!r}. Workspaces: {names or 'none yet'}, or none.")
        wid = rows[0]["id"]
    if by != "owner":
        cur = db.query("SELECT w.private FROM projects p JOIN workspaces w ON w.id = p.workspace_id WHERE p.cwd=?", (cwd,))
        new = db.query("SELECT private FROM workspaces WHERE id=?", (wid,)) if wid is not None else []
        if (cur and cur[0]["private"]) or (new and new[0]["private"]):
            raise Refused("Filing a project into or out of a private workspace is the owner's to do, on the page.")
    return assign_project(db, data, cwd, wid)


def assign_session(db: DB, data: Path, sid: str, wid) -> dict:
    """Move one session on its own. None puts it back with its project."""
    wid = _wid(wid)
    _check(db, wid)
    with db as conn:
        if conn.execute("UPDATE sessions SET workspace_id=? WHERE session_id=?", (wid, sid)).rowcount != 1:
            raise Refused("There is no such session.")
    control.log_action(data, f"session {sid} -> workspace {wid if wid is not None else 'its project'}")
    return {"session_id": sid, "workspace_id": wid}


def file_new_folder(db: DB, cwd: str, wid) -> None:
    """A launch in a folder Nightdesk has not filed: put it in the workspace it was launched
    from. A folder already filed somewhere stays where it is."""
    try:
        wid = _wid(wid)
        _check(db, wid)
    except Refused:
        return
    if wid is None:
        return
    with db as conn:
        conn.execute("INSERT INTO projects(cwd, workspace_id, created_at) VALUES (?,?,?)"
                     " ON CONFLICT(cwd) DO UPDATE SET workspace_id=excluded.workspace_id"
                     " WHERE projects.workspace_id IS NULL", (cwd, wid, ledger.now_iso()))


def create_project(db: DB, data: Path, settings: Settings, wid, *, path: str | None = None,
                   parent: str | None = None, folder: str | None = None, name: str | None = None) -> dict:
    """Register a project: an existing folder, or a new folder made under `parent`."""
    wid = _wid(wid)
    _check(db, wid)
    if folder:
        folder = folder.strip()
        if not FOLDER.match(folder) or ".." in folder:
            raise Refused("Name the folder with letters, digits, dots, dashes, underscores or spaces, "
                          "starting with a letter or digit.")
        base = control.check_folder(parent or "", settings)
        cwd = os.path.join(base, folder)
        if os.path.exists(cwd):
            raise Refused(f"{cwd} already exists. Choose Existing folder to use it.")
        os.mkdir(cwd, 0o755)
        control.log_action(data, f"mkdir {cwd!r}")
    else:
        cwd = control.check_folder(path or "", settings)
    label = " ".join(str(name or "").split())[:80] or None
    with db as conn:
        conn.execute("INSERT INTO projects(cwd, name, workspace_id, created_at) VALUES (?,?,?,?)"
                     " ON CONFLICT(cwd) DO UPDATE SET workspace_id=excluded.workspace_id,"
                     " name=COALESCE(excluded.name, projects.name)", (cwd, label, wid, ledger.now_iso()))
    control.log_action(data, f"project {cwd!r} registered in workspace {wid}")
    return {"cwd": cwd, "workspace_id": wid}
