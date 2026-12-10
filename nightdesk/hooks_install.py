"""Install and remove Nightdesk's hooks in Claude Code's settings.json.

The plan functions are pure (settings in, settings out) so they can be tested
without touching a real file. Nightdesk's entries are recognised by the script
name in their command, so uninstall removes exactly those and nothing else.
"""
from __future__ import annotations

import copy
import difflib
import json
import os
import shlex
import sys
import time
from pathlib import Path

from .paths import REPO

EVENTS = ("SessionStart", "UserPromptSubmit", "Stop", "Notification", "PreCompact", "PostCompact",
          "SubagentStart", "SubagentStop", "SessionEnd")
HOOK_MARK = "nightdesk_hook.py"
STATUS_MARK = "nightdesk_statusline.py"
TIMEOUT_SECONDS = 5


def hook_command(python: str | None = None) -> str:
    """`|| true` matters: a missing script must not turn into a blocking exit code."""
    script = REPO / "hooks" / HOOK_MARK
    return f"{shlex.quote(python or _python())} {shlex.quote(str(script))} 2>/dev/null || true"


def statusline_command(python: str | None = None) -> str:
    script = REPO / "hooks" / STATUS_MARK
    return f"{shlex.quote(python or _python())} {shlex.quote(str(script))} 2>/dev/null || echo claude"


def _python() -> str:
    # The system interpreter, not a virtualenv's: hooks use only the standard library
    # and must keep working if the virtualenv is rebuilt.
    for p in ("/usr/bin/python3", "/usr/local/bin/python3", "/opt/homebrew/bin/python3"):
        if os.path.exists(p):
            return p
    return sys.executable


def _is_ours(handler, mark: str) -> bool:
    return isinstance(handler, dict) and mark in str(handler.get("command", ""))


def plan_uninstall(settings: dict) -> dict:
    out = copy.deepcopy(settings)
    hooks = out.get("hooks")
    if isinstance(hooks, dict):
        for event in list(hooks):
            groups = hooks[event]
            if not isinstance(groups, list):
                continue
            kept = []
            for group in groups:
                if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                    handlers = [h for h in group["hooks"] if not _is_ours(h, HOOK_MARK)]
                    if not handlers and len(group["hooks"]) > 0:
                        continue  # the group held only our handler
                    group = {**group, "hooks": handlers}
                kept.append(group)
            if kept:
                hooks[event] = kept
            else:
                del hooks[event]
        if not hooks:
            del out["hooks"]
    if _is_ours(out.get("statusLine"), STATUS_MARK):
        del out["statusLine"]
    return out


def plan_install(settings: dict, *, command: str, statusline: str | None) -> tuple[dict, list[str]]:
    """Returns (new settings, notes). Idempotent: installing twice changes nothing more."""
    notes: list[str] = []
    out = plan_uninstall(settings)  # drop any older copy of our entries first
    if "hooks" in out and not isinstance(out["hooks"], dict):
        raise ValueError("settings.json has a 'hooks' value that is not an object; not touching it")
    hooks = out.setdefault("hooks", {})
    for event in EVENTS:
        if event in hooks and not isinstance(hooks[event], list):
            raise ValueError(f"settings.json hooks.{event} is not a list; not touching it")
        hooks.setdefault(event, []).append(
            {"hooks": [{"type": "command", "command": command, "timeout": TIMEOUT_SECONDS}]})
    if statusline:
        if "statusLine" in out:
            notes.append("You already have a status line; leaving it alone. Usage numbers will be "
                         "unknown until Nightdesk's status line command is added to it.")
        else:
            out["statusLine"] = {"type": "command", "command": statusline}
    return out, notes


def diff(before: dict, after: dict) -> str:
    a = json.dumps(before, indent=2).splitlines()
    b = json.dumps(after, indent=2).splitlines()
    return "\n".join(difflib.unified_diff(a, b, "settings.json (now)", "settings.json (after)", lineterm=""))


def read_settings(path: Path) -> dict:
    if not path.exists():
        return {}
    with open(path) as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not hold a JSON object; not touching it")
    return data


def write_settings(path: Path, settings: dict, backup_dir: Path) -> Path | None:
    """Back up the current file, then replace it atomically, keeping its permissions."""
    backup = None
    mode = 0o600
    if path.exists():
        mode = path.stat().st_mode & 0o777
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / f"settings.{time.strftime('%Y%m%d-%H%M%S')}.json"
        backup.write_bytes(path.read_bytes())
        os.chmod(backup, 0o600)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".nightdesk.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        json.dump(settings, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    return backup


def installed(settings: dict) -> dict:
    hooks = settings.get("hooks") if isinstance(settings.get("hooks"), dict) else {}
    have = [e for e in EVENTS if any(
        _is_ours(h, HOOK_MARK) for g in hooks.get(e, []) if isinstance(g, dict)
        for h in g.get("hooks", []))]
    return {"events": have, "missing": [e for e in EVENTS if e not in have],
            "statusline": _is_ours(settings.get("statusLine"), STATUS_MARK),
            "other_statusline": "statusLine" in settings and not _is_ours(settings.get("statusLine"), STATUS_MARK)}
