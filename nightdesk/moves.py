"""A project folder that moved, or a project's new name: every record that holds the path follows it.

Nightdesk never moves files. `move` follows a move that already happened: the new folder must exist and the old one
must be gone or be a link to the new one. Everything that keys on the folder changes in one transaction: the
project row (name, workspace, the owner's note and any draft), sessions (and their sub-folders), standing desks,
launches, queued cards, routines that launch there, and the window's look. Transcripts stay where Claude Code
wrote them; resuming one from the new folder is checked by the adapter (`resume_problem`).
"""
import os

from . import cards, control, ledger
from .control import Refused
from .db import DB

NAME_MAX = 60
PROJECT_FIELDS = ("name", "workspace_id", "note", "suggested", "suggested_by", "suggested_at", "agents", "primary_agent", "tier",
                  "reviewer")


def _clean_name(name) -> str:
    n = " ".join(str(name or "").split())
    if not n or len(n) > NAME_MAX:
        raise Refused(f"A project name is 1 to {NAME_MAX} characters on one line.")
    from .leaks import refuse_secrets
    refuse_secrets(n, "the name")
    return n


def _new_folder(old: str, new: str) -> str:
    new = os.path.abspath(os.path.expanduser(new)).rstrip("/") or "/"
    if new == old:
        raise Refused("That is already the project's folder.")
    if new.startswith(old + "/"):
        raise Refused("The new folder is inside the old one. Name the folder the project now lives in.")
    if os.path.islink(new) or not os.path.isdir(new):
        raise Refused(f"{new} is not a folder. Move the folder first; Nightdesk follows a move, it never moves files.")
    if os.path.lexists(old) and os.path.realpath(old) != os.path.realpath(new):
        raise Refused(f"{old} is still there and is not a link to {new}. Move the folder first; Nightdesk follows a "
                      "move, it never moves files.")
    return new


def _swap(conn, table: str, col: str, old: str, new: str, extra: str = "", ignore: bool = False) -> int:
    """Rewrite `col` where it is the old folder or inside it. substr() keeps the rest of a sub-folder's path."""
    n = len(old)
    cur = conn.execute(
        f"UPDATE {'OR IGNORE ' if ignore else ''}{table} SET {col} = ? || substr({col}, ?)"
        f" WHERE ({col} = ? OR substr({col}, 1, ?) = ?){extra}", (new, n + 1, old, n + 1, old + "/"))
    return cur.rowcount


def _archived(conn, old: str, new: str) -> int:
    """Archived worktrees (`cleanup.ARCHIVED` kv records) follow their repository and the folder they were made in,
    so the sweep still finds the project's workspace. The archive folder itself is beside the repository and stays."""
    import json
    from .cleanup import ARCHIVED
    n = 0
    for key, value in conn.execute("SELECT key, value FROM kv WHERE key LIKE ?", (ARCHIVED + "%",)).fetchall():
        try:
            v = json.loads(value)
        except ValueError:
            continue
        if not isinstance(v, dict):
            continue
        changed = False
        for f in ("repo", "was"):
            p = v.get(f)
            if isinstance(p, str) and (p == old or p.startswith(old + "/")):
                v[f], changed = new + p[len(old):], True
        if changed:
            conn.execute("UPDATE kv SET value=? WHERE key=?", (json.dumps(v), key))
            n += 1
    return n


def _merge_project(conn, old: str, new: str) -> None:
    """The project row for the old folder becomes the new folder's. A row already there (sessions may have run in
    the new folder first) keeps its own values and takes the old row's where it has none; two different notes or
    names are a conflict the owner settles."""
    rows = {r["cwd"]: dict(r) for r in conn.execute("SELECT * FROM projects WHERE cwd IN (?, ?)", (old, new))}
    if old not in rows:
        return
    if new not in rows:
        conn.execute("UPDATE projects SET cwd=? WHERE cwd=?", (new, old))
        return
    a, b = rows[old], rows[new]
    for f in ("name", "workspace_id", "note"):
        if a[f] not in (None, "") and b[f] not in (None, "") and a[f] != b[f]:
            raise Refused(f"Both folders already have a project {f.replace('_id', '')} and they differ. Settle it on "
                          "the page first.")
    merged = {f: b[f] if b[f] not in (None, "") else a[f] for f in PROJECT_FIELDS}
    conn.execute("UPDATE projects SET " + ", ".join(f"{f}=?" for f in PROJECT_FIELDS) + " WHERE cwd=?",
                 (*[merged[f] for f in PROJECT_FIELDS], new))
    conn.execute("DELETE FROM projects WHERE cwd=?", (old,))


def move(db: DB, data, name: str, new: str | None = None, rename: str | None = None, by: str = "owner") -> dict:
    """Follow a moved project folder (`new`), give it a name (`rename`), or both. Returns what changed."""
    if not new and rename is None:
        raise Refused("Say where it moved (--move NEWPATH), its new name (--rename NAME), or both.")
    p = cards._find(db, name)
    old = p["cwd"].rstrip("/") or "/"
    label = _clean_name(rename) if rename is not None else None
    folder = _new_folder(old, new) if new else old
    counts = {}
    with db as conn:
        if folder != old:
            _merge_project(conn, old, folder)
            counts["projects"] = _swap(conn, "projects", "cwd", old, folder, ignore=True)   # sub-folder projects
            counts["sessions"] = _swap(conn, "sessions", "cwd", old, folder)
            counts["desks"] = _swap(conn, "standing", "cwd", old, folder)
            counts["launches"] = _swap(conn, "launches", "cwd", old, folder)
            counts["cards"] = _swap(conn, "plans", "cwd", old, folder)
            counts["routines"] = _swap(conn, "jobs", "target", old, folder, " AND kind IN ('launch', 'night')")
            counts["upkeep"] = _swap(conn, "upkeep", "cwd", old, folder, ignore=True)
            # checks follow by the project folder they were recorded for, as everything else does, and then take the
            # new folder's repository key (checks.repo_of, a real path); whatever links the old place went through.
            counts["checks"] = _swap(conn, "checks", "project", old, folder)
            counts["reviews"] = _swap(conn, "review_queue", "repo", old, folder) + _swap(conn, "review_queue", "cwd", old, folder)
            counts["archived"] = _archived(conn, old, folder)
            from .checks import repo_of
            new_key = repo_of(folder)
            if new_key:
                for (proj,) in conn.execute("SELECT DISTINCT project FROM checks WHERE project = ? OR substr(project, 1, ?) = ?",
                                            (folder, len(folder) + 1, folder + "/")).fetchall():
                    conn.execute("UPDATE checks SET repo=? WHERE project=?", (repo_of(proj) or new_key, proj))
            # rows recorded before 0.1.88 have no project: match their repository key by every name the old place had
            for o in dict.fromkeys((old, os.path.join(os.path.realpath(os.path.dirname(old)), os.path.basename(old)))):
                if new_key and o != new_key:
                    counts["checks"] += _swap(conn, "checks", "repo", o, new_key, " AND project IS NULL")
            from .upkeep import SYSTEM_PREFIX, system_key   # an upkeep task's key names its folder: it follows too
            for j in conn.execute("SELECT id, target, system FROM jobs WHERE system LIKE ?", (SYSTEM_PREFIX + "%",)).fetchall():
                want = system_key(j["target"], j["system"].rsplit(":", 1)[-1])
                if want != j["system"]:
                    conn.execute("UPDATE OR IGNORE jobs SET system=? WHERE id=?", (want, j["id"]))
            if conn.execute("SELECT 1 FROM looks WHERE key=?", (folder,)).fetchone():
                conn.execute("DELETE FROM looks WHERE key=?", (old,))
            else:
                conn.execute("UPDATE looks SET key=? WHERE key=?", (folder, old))
        if label is not None:
            if conn.execute("SELECT 1 FROM projects WHERE cwd=?", (folder,)).fetchone():
                conn.execute("UPDATE projects SET name=? WHERE cwd=?", (label, folder))
            else:
                conn.execute("INSERT INTO projects(cwd, name, created_at) VALUES (?,?,?)", (folder, label, ledger.now_iso()))
    cards.sync_files(db, data)
    control.log_action(data, f"project {old} -> {folder}" + (f" named {label!r}" if label else "") + f" by {by}: "
                       + ", ".join(f"{k} {v}" for k, v in counts.items()))
    return {"old": old, "cwd": folder, "name": label, "counts": counts}
