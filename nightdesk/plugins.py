"""Claude Code plugins, from a session's window: what is installed, suggestions, the catalogs of
the marketplaces Claude Code knows, and install, enable, disable, uninstall.

Claude Code does the work (`claude plugin ...`); Nightdesk never edits plugin files or settings
itself. Only plugins in a known marketplace or in the suggestions file can be installed from the
page, and a new marketplace only from the suggestions file. Scopes are Claude Code's: user
(every session), project (this project, recorded in its repository), local (this project, on
this machine only)."""
from __future__ import annotations

import json
import re
import time

from . import control, tmuxctl
from .db import DB
from .paths import REPO

PLUGIN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}@[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
SCOPES = ("user", "project", "local")
ACTIONS = ("install", "uninstall", "enable", "disable")
CACHE_SECONDS = 120
_cache: dict = {"at": 0.0, "data": None}


def suggestions() -> list[dict]:
    try:
        d = json.loads((REPO / "templates" / "plugins.json").read_text())
        return [s for s in d.get("suggested", []) if PLUGIN_ID.match(str(s.get("id", "")))]
    except (OSError, ValueError):
        return []


def catalog(adapter, fresh: bool = False) -> dict:
    if fresh or _cache["data"] is None or time.time() - _cache["at"] > CACHE_SECONDS:
        _cache["data"], _cache["at"] = adapter.plugin_catalog(), time.time()
    return _cache["data"]


def _session_cwd(db: DB, sid: str | None) -> str | None:
    if not sid:
        return None
    r = db.query("SELECT cwd FROM sessions WHERE session_id=?", (sid,))
    return r[0]["cwd"] if r and r[0]["cwd"] else None


def view(db: DB, adapter, sid: str | None, q: str = "", fresh: bool = False) -> dict:
    cwd = _session_cwd(db, sid)
    c = catalog(adapter, fresh)
    def here(p):                                   # installed for every session, or for this project
        return p.get("scope") == "user" or (cwd and p.get("projectPath") == cwd)
    installed = [{"id": p["id"], "version": p.get("version"), "scope": p.get("scope"), "enabled": bool(p.get("enabled")),
                  "project": p.get("projectPath"), "applies": bool(here(p))} for p in c["installed"]]
    have = {p["id"]: p for p in installed if p["applies"]}
    sugg = [{**s, "installed": have.get(s["id"])} for s in suggestions()]
    words = [w for w in q.lower().split() if w]
    found = []
    if words:
        for a in c["available"]:
            text = (a.get("pluginId", "") + " " + (a.get("description") or "")).lower()
            if all(w in text for w in words):
                found.append({"id": a["pluginId"], "description": (a.get("description") or "")[:300],
                              "installs": a.get("installCount"), "installed": have.get(a["pluginId"])})
        found.sort(key=lambda x: -(x["installs"] or 0))
    return {"cwd": cwd, "installed": installed, "suggested": sugg, "results": found[:40],
            "catalog_size": len(c["available"]), "scopes": list(SCOPES)}


def act(db: DB, adapter, sid: str | None, action: str, plugin: str, scope: str) -> dict:
    if action not in ACTIONS:
        raise control.Refused("Unknown plugin action.")
    if not PLUGIN_ID.match(plugin or ""):
        raise control.Refused("That is not a plugin id (name@marketplace).")
    if scope not in SCOPES:
        raise control.Refused("The scope is user, project or local.")
    cwd = _session_cwd(db, sid)
    if scope != "user" and not cwd:
        raise control.Refused("That session has no project folder; install it for every session instead.")
    if action == "install":
        known = {a["pluginId"] for a in catalog(adapter)["available"]} | {p["id"] for p in catalog(adapter)["installed"]}
        sugg = next((s for s in suggestions() if s["id"] == plugin), None)
        if plugin not in known:
            if sugg is None:
                raise control.Refused("That plugin is not in any marketplace Claude Code knows.")
            market = plugin.split("@", 1)[1]
            if market not in {m.get("name") for m in adapter.marketplaces()}:
                ok, msg = adapter.marketplace_add(sugg["marketplace"])
                if not ok:
                    raise control.Refused("Could not add its marketplace: " + msg)
    ok, msg = adapter.plugin_action(action, plugin, scope, cwd if scope != "user" else None)
    _cache["data"] = None
    if not ok:
        raise control.Refused(msg)
    return {"message": msg}


def reload(db: DB, tmux, adapter, sid: str) -> dict:
    """Type /reload-plugins into an idle session whose input box is empty, so a new plugin loads
    without a restart. Refused while it works, waits on a question, or has a draft typed."""
    s, pane = control.prove(db, tmux, adapter, sid)
    if s.get("activity") != "idle":
        raise control.Refused("It is busy. Try again when it is idle, or restart it.")
    screen = tmux.capture(pane.pane_id, 60)
    if control.DIALOG.search(screen) or not tmuxctl.input_is_empty(tmux.capture_styled(pane.pane_id)):
        raise control.Refused("Its screen has a question or a half-typed message. Load the plugin from its terminal.")
    tmux.type_command(pane.pane_id, "/reload-plugins")
    return {"message": "Typed /reload-plugins."}
