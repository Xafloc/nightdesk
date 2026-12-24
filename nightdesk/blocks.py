"""Auto-mode blocks, kept and rounded up weekly (docs/UPKEEP.md section 5; owner, item 562).

Claude Code shows recent blocks in /permissions but keeps no log a program can read, so Nightdesk keeps its own: each
block it sees on a session's screen (`prompts.refresh`) is one `blocks` row, the command shortened and passed through
the leak check (a key-shaped one is stored as withheld), kept `KEEP_DAYS` (decision 5). The owner allowing one from
the page marks it allowed (`prompts.press`).

On Sunday night `roundup` groups the week's blocks per project into rules of the form `Bash(<program> <word> *)`.
It proposes a rule only when the owner allowed every one of at least `MIN_TIMES` blocks, never for a program that runs
arbitrary code (`NEVER`), never for a compound command, and never one that covers anything Nightdesk itself denies
(the night blocks, guard.py's rules). The proposal is one board decision per project. On the owner's YES, `nd blocks
apply --item N` mails the project's own session the exact lines, to add through its branch and PR flow. Nightdesk
never edits a settings file.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import time
from datetime import datetime

from . import board, control, ledger
from .control import Refused
from .db import DB

KEEP_DAYS = 30
MIN_TIMES = 3
WINDOW_DAYS = 7
REPROPOSE_DAYS = 28
COMMAND_MAX = 300
NEVER = {"bash", "sh", "zsh", "fish", "dash", "eval", "exec", "source", ".", "sudo", "su", "doas", "env", "xargs",
         "nohup", "timeout", "time", "nice", "watch", "python", "python3", "node", "deno", "bun", "perl", "ruby", "php",
         "ssh", "scp", "rsync", "rm", "dd", "chmod", "chown", "curl", "wget", "nc", "osascript",
         # programs that run whatever they are given (a package's script, a file, another program)
         "command", "builtin", "uv", "uvx", "npx", "pnpx", "bunx", "pipx", "find", "docker", "podman", "awk", "gawk",
         "sed", "tee", "parallel", "script", "expect", "lua", "Rscript", "julia", "java", "dotnet", "go", "cargo-script"}
_COMPOUND = re.compile(r"&|\|\||[;|`]|\$\(|>|<|\n|…")   # a single & runs two commands; … is a cut-off command
_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def command_of(p: dict) -> str:
    """The blocked command from a prompt `prompts.extract_any` read."""
    if p.get("kind") == "review":
        return (p.get("command") or "").strip()
    lines = (p.get("text") or "").splitlines()
    return "\n".join(l.strip() for l in lines[1:-1] if l.strip()).strip()     # line breaks kept: they split commands


def _shorten(cmd: str) -> str:
    from .leaks import refuse_secrets
    try:
        refuse_secrets(cmd, "the command")
    except Refused:
        return "(withheld: it looked like it held a key)"
    cmd = "\n".join(" ".join(ln.split()) for ln in cmd.splitlines() if ln.strip())
    return cmd if len(cmd) <= COMMAND_MAX else cmd[:COMMAND_MAX - 1] + "…"     # the mark makes it propose nothing


def record(db: DB, sid: str, p: dict, now: float | None = None) -> None:
    """One row per block seen (the same block on screen again is the same row)."""
    if p.get("kind") not in ("blocked", "review"):
        return
    now = time.time() if now is None else now
    cwd = db.query("SELECT cwd FROM sessions WHERE session_id=?", (sid,))
    with db as conn:
        conn.execute("INSERT INTO blocks(session_id, cwd, command, hash, seen_at) VALUES (?,?,?,?,?)",
                     (sid, cwd[0]["cwd"] if cwd else None, _shorten(command_of(p)), p["hash"], now))


def mark_allowed(db: DB, sid: str, hash_: str, now: float | None = None) -> None:
    now = time.time() if now is None else now
    with db as conn:
        conn.execute("UPDATE blocks SET allowed_at=? WHERE id = (SELECT MAX(id) FROM blocks WHERE session_id=? AND hash=?)"
                     " AND allowed_at IS NULL", (now, sid, hash_))


def pattern(cmd: str) -> str | None:
    """`Bash(<program> <word> *)` for a plain command, or None when no safe rule fits it."""
    if not cmd or cmd.startswith("(withheld") or _COMPOUND.search(cmd):
        return None
    try:
        words = shlex.split(cmd)
    except ValueError:
        return None
    if not words or _ASSIGN.match(words[0]):
        return None                          # FOO=bar cmd: a rule cannot carry the assignment
    prog = words[0]
    if "/" in prog or os.path.basename(prog).lower() in NEVER or prog.lower().startswith("python"):
        return None
    if len(words) > 1 and re.fullmatch(r"[A-Za-z][A-Za-z0-9:._-]*", words[1]):
        return f"Bash({prog} {words[1]} *)"
    return None                              # no plain subcommand to narrow it: never the whole program


def _prefix(rule: str) -> str | None:
    m = re.fullmatch(r"Bash\((.*?)\s*\*?\)", rule.strip())
    return m.group(1).strip() if m else None


def denied_by(rule: str) -> str | None:
    """A rule Nightdesk denies that this allow rule would cover or overlap."""
    from . import clock, guard
    p = _prefix(rule)
    for d in [*clock.NIGHT_BLOCK, *guard.CLAUDE_REWRITE, *guard.CLAUDE_GUEST]:
        q = _prefix(d.replace(":*)", " *)"))
        if p is None or q is None:
            continue
        if q.startswith(p) or p.startswith(q):
            return d
    return None


def _repo(cwd: str | None) -> str | None:
    if not cwd:
        return None
    from .checks import project_repo
    return project_repo(cwd) if os.path.isdir(cwd) else None


def proposals(db: DB, now: float | None = None) -> dict[str, list[dict]]:
    """{project folder: [{"rule", "times", "sample"}]} from the last WINDOW_DAYS of blocks."""
    now = time.time() if now is None else now
    groups: dict[tuple, list] = {}
    for b in db.query("SELECT * FROM blocks WHERE seen_at >= ?", (now - WINDOW_DAYS * 86400,)):
        rule = pattern(b["command"])
        where = _repo(b["cwd"]) or (b["cwd"] and os.path.realpath(b["cwd"]))
        if rule and where:
            groups.setdefault((where, rule), []).append(b)
        elif where:
            groups.setdefault((where, None), []).append(b)       # counted, so an unsafe repeat is not hidden
    out: dict[str, list[dict]] = {}
    for (where, rule), bs in sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        if rule is None:
            continue
        if len(bs) < MIN_TIMES or any(b["allowed_at"] is None for b in bs) or denied_by(rule):
            continue
        from .clock import get
        last = get(db, f"allow_proposed:{where}:{rule}")
        if last and now - float(last) < REPROPOSE_DAYS * 86400:
            continue
        out.setdefault(where, []).append({"rule": rule, "times": len(bs), "sample": bs[-1]["command"],
                                          "session_id": bs[-1]["session_id"]})
    return out


def roundup(db: DB, now: float | None = None) -> list[int]:
    """Clock: drop blocks older than KEEP_DAYS, and on Sunday night post one decision per project with rules to add."""
    from . import weekly
    now = time.time() if now is None else now
    with db as conn:
        conn.execute("DELETE FROM blocks WHERE seen_at < ?", (now - KEEP_DAYS * 86400,))
    if not weekly.due(db, "blocks", now):
        return []
    items = []
    for where, rules in proposals(db, now).items():
        name = os.path.basename(where.rstrip("/"))
        detail = (f"Auto mode blocked each of these in {where} at least {MIN_TIMES} times this week, and you allowed "
                  "every one. On YES, the project's own session is mailed the lines to add to its "
                  "`.claude/settings.json` (permissions.allow), through its usual branch and pull request; Nightdesk "
                  "edits no settings file.\n\n"
                  + "\n".join(f"- `{r['rule']}`: blocked {r['times']} times, allowed {r['times']}; e.g. `{r['sample']}`"
                              for r in rules))
        n = len(rules)
        item = board.add(db, "decision", f"Add {n} allow rule{'s' if n != 1 else ''} to {name}'s Claude Code settings?",
                         by="board", detail=detail, session_id=rules[-1]["session_id"],   # files it in its workspace
                         recommendation="Yes, if these are commands you are always happy for it to run there",
                         reasoning="You allowed every one of them by hand this week.")
        with db as conn:
            conn.execute("INSERT INTO kv(key, value) VALUES (?, ?)",
                         (f"allow_proposal_{item}", json.dumps({"cwd": where, "rules": [r["rule"] for r in rules]})))
            for r in rules:
                conn.execute("INSERT INTO kv(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                             (f"allow_proposed:{where}:{r['rule']}", str(now)))
        items.append(item)
    return items


def _project_session(db: DB, repo: str) -> str | None:
    """The project's desk if it has one, else its most recently active live session (not a review or night worker)."""
    from .ids import session_id
    for d in db.query("SELECT agent, agent_session_id, cwd FROM standing WHERE role IS NULL"):
        if d["cwd"] and os.path.isdir(d["cwd"]) and _repo(d["cwd"]) == repo:
            return session_id(d["agent"], d["agent_session_id"])
    rows = db.query("SELECT session_id, cwd, name FROM sessions WHERE status='live' AND agent='claude'"
                    " ORDER BY COALESCE(activity_at, '') DESC")
    for r in rows:                       # a session in a subfolder or a worktree of the project counts too
        if (r["cwd"] and os.path.isdir(r["cwd"]) and _repo(r["cwd"]) == repo
                and not (r["name"] or "").startswith(("Night:", "Review", "Code review"))):
            return r["session_id"]
    return None


def apply(db: DB, data, item: int, caller: str) -> str:
    """`nd blocks apply --item N`: after the owner's YES, mail the project's session the exact lines to add."""
    from . import mail, weekly
    r = db.query("SELECT value FROM kv WHERE key=?", (f"allow_proposal_{item}",))
    if not r:
        raise Refused(f"Board item {item} is not an allow-rule proposal.")
    p = json.loads(r[0]["value"])
    to = _project_session(db, p["cwd"])
    if to is None:          # checked first, so the owner's YES is not used up on nobody
        raise Refused(f"No live session or desk works in {p['cwd']} to make the change. Start one there, then run "
                      "this again.")
    weekly.yes_ok(db, item, caller, f"allow_applied_{item}", "passes on allow rules")
    lines = "\n".join(f'  "{x}"' for x in p["rules"])
    text = (f"The owner said YES on board item {item}. In {p['cwd']}/.claude/settings.json, add each of these strings to "
            "the existing `permissions.allow` array (create the file, `permissions` or `allow` only if missing). Keep "
            "every entry already there, `deny` and every other setting unchanged; do not replace the array:\n\n"
            + lines + "\n\n"
            "Do this on a branch and open a pull request through the usual rules. Do not touch settings.local.json or the "
            f"user's ~/.claude/settings.json. Reply with the PR number, and Nightdesk's chief closes item {item}.")
    mail.send(db, to, text, sender="board", kind="board", item_id=item)
    weekly.mark_used(db, f"allow_applied_{item}", caller)     # used only once the mail is on its way
    control.log_action(data, f"allow rules for {p['cwd']!r} mailed to {to} (board item {item}, by {caller})")
    return f"Mailed {mail.label(db, to)} the {len(p['rules'])} rule(s) to add through a pull request."
