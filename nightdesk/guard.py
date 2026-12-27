"""Primary and guest agents (owner, item 549; docs/SECOND-AGENT.md, "Primary and guests").

Each project has one primary agent (`allow.primary`, Claude Code unless the owner chose another), which works in the
main checkout. Every other agent there is a guest: Nightdesk starts it in its own worktree, and it may not touch other
trees, rewrite history, change remotes or restart services. It hands back a branch and a report (handoff.py).

For every agent, primary included: no history rewrites and no force-pushes, unless the owner approved one on the
board for that session (`nd launch --allow-rewrite N`, checked by `rewrite_ok`).

The rules are given in each agent's own syntax and enforced where Nightdesk has a hand on the controls:
- Grok: `--deny` rules on each headless turn; in ACP mode the runner itself answers each permission request from the
  same rules (`grok_runner._rule_match`), and refuses a guest's edits outside its worktree (`--confine`).
- Claude Code: `--disallowedTools` on every session Nightdesk starts, resumes or restores, with every block its launch
  had (`record(..., blocks=)`, `resume_rules`), and through `/clear` (the ledger carries the record to the new id).
  The owner's takeover (`--detach`, or making it a desk) lifts those launch blocks; the guard rules stay (item 620).
What this cannot stop is written down in docs/SECOND-AGENT.md: a command hidden in a script, a session Nightdesk did
not start, anything an agent's shell can do as the owner's Unix user.
"""
from __future__ import annotations

import json

from . import ledger
from .control import Refused
from .db import DB

# Grok's rule syntax, a glob over the whole command. A leading * catches `cd elsewhere && git ...`.
GROK_REWRITE = ("Bash(*git filter-repo*)", "Bash(*git filter-branch*)", "Bash(*git push*--force*)",
                "Bash(*git push* -f*)", "Bash(*git push* +*)", "Bash(*git reflog expire*)", "Bash(*bfg *)")
GROK_GUEST = ("Bash(*git merge*)", "Bash(*git rebase*)", "Bash(*git reset*)", "Bash(*git checkout main*)",
              "Bash(*git checkout dev*)", "Bash(*git switch*)", "Bash(*git branch -f*)", "Bash(*git branch -D*)",
              "Bash(*git -C *)", "Bash(*git --git-dir*)", "Bash(*git --work-tree*)", "Bash(*git remote*)",
              "Bash(*git worktree*)", "Bash(*git update-ref*)", "Bash(*systemctl*)", "Bash(*launchctl*)")

# Claude Code's `--disallowedTools` form (as the night shift uses): a command prefix.
CLAUDE_REWRITE = ("Bash(git filter-repo *)", "Bash(git filter-branch *)", "Bash(git push --force *)",
                  "Bash(git push -f *)", "Bash(git push --force-with-lease *)", "Bash(git reflog expire *)")
CLAUDE_GUEST = ("Bash(git merge *)", "Bash(git rebase *)", "Bash(git reset *)", "Bash(git checkout main *)",
                "Bash(git checkout dev *)", "Bash(git switch *)", "Bash(git branch -f *)", "Bash(git branch -D *)",
                "Bash(git -C *)", "Bash(git --git-dir *)", "Bash(git --work-tree *)", "Bash(git remote *)",
                "Bash(git worktree *)", "Bash(git update-ref *)", "Bash(systemctl *)", "Bash(launchctl *)")


def grok_rules(guest: bool, rewrite_ok: bool = False) -> list[str]:
    return ([] if rewrite_ok else list(GROK_REWRITE)) + (list(GROK_GUEST) if guest else [])


def claude_rules(guest: bool, rewrite_ok: bool = False, repo: str | None = None) -> list[str]:
    out = ([] if rewrite_ok else list(CLAUDE_REWRITE)) + (list(CLAUDE_GUEST) if guest else [])
    if guest and repo:            # no edits in the main checkout (Claude Code's absolute-path form; not confirmed)
        out += [f"Edit(/{repo}/**)", f"Write(/{repo}/**)"]
    return out


def rewrite_ok(db: DB, item_id: int | None, caller: str | None) -> bool:
    """An owner-approved rewrite: a board decision answered YES with a press recorded, used once, asked for by the chief
    or the owner. None means no approval asked for."""
    if item_id is None:
        return False
    from . import board
    if caller not in ("owner", board.chief_session(db)):
        raise Refused("Only the chief, or the owner at a terminal, starts a session allowed to rewrite history.")
    it = db.query("SELECT kind, state, answer FROM items WHERE id=?", (item_id,))
    pressed = db.query("SELECT 1 FROM presses WHERE item_id=? AND action='yes'", (item_id,))
    if not it or it[0]["kind"] != "decision" or it[0]["state"] != "answered" or it[0]["answer"] != "yes" or not pressed:
        raise Refused(f"A history rewrite needs the owner's YES on board item {item_id}, pressed on the board.")
    if db.query("SELECT 1 FROM kv WHERE key=?", (f"rewrite_item_{item_id}",)):
        raise Refused(f"Board item {item_id} has already been used for a rewrite.")
    return True


def record(db: DB, sid: str, guest: bool, rewrite_item: int | None, repo: str | None,
           blocks: list[str] | None = None) -> None:
    """`blocks`: the launch's own --disallowedTools beyond these rules (the night shift's list, a review's read-only
    list), so a resume or a restore gives the session every block it started with (`resume_rules`)."""
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (f"guard_{sid}", json.dumps({"guest": guest, "rewrite_item": rewrite_item, "repo": repo,
                                                  "blocks": list(blocks or []), "at": ledger.now_iso()})))
        if rewrite_item is not None:
            conn.execute("INSERT OR IGNORE INTO kv(key, value) VALUES (?, ?)", (f"rewrite_item_{rewrite_item}", sid))


def resume_rules(db: DB, sid: str, adapter_name: str, typed: bool, cwd: str | None) -> dict:
    """The rules a resumed or restored session starts with: the guard rules, plus every block its launch had. One
    builder for `control.resume` and `standing.restore`, so no path starts a session with fewer blocks."""
    from . import worktrees
    g = of(db, sid)
    if g is None:                         # started before records were kept: a worktree makes it a guest
        wt = worktrees.of(db, cwd) if cwd else None
        g = {"guest": wt is not None, "rewrite_item": None, "repo": (wt or {}).get("repo")}
    rewrite = bool(g.get("rewrite_item"))
    if not typed:                         # a second agent (Grok): its own rule syntax
        return {"deny": grok_rules(g["guest"], rewrite), "confine": g["guest"]}
    rules = claude_rules(g["guest"], rewrite, g.get("repo") if g["guest"] else None)
    return {"disallowed": list(dict.fromkeys(list(g.get("blocks") or []) + rules))}


def under_a_session(db: DB, pid: int | None = None) -> bool:
    """True when this process (or `pid`) runs under a session Nightdesk knows: any ancestor is an open run's agent
    process (pid and start time). A session's shell can drop its id from the environment and fake a terminal, so
    "the owner at a terminal" also needs this. A parent chain that cannot be read counts as under a session."""
    import os
    from . import procs
    runs = {(int(r["pid"]), int(r["proc_start"])) for r in db.query(
        "SELECT pid, proc_start FROM runs WHERE ended_at IS NULL AND pid IS NOT NULL AND proc_start IS NOT NULL")}
    p = procs.parent(os.getpid() if pid is None else pid)
    for _ in range(128):
        if p is None:
            return True                   # cannot tell: never lift
        if p <= 1:
            return False
        if (p, procs.proc_start(p)) in runs:
            return True
        p = procs.parent(p)
    return True


def lift_blocks(conn, sid: str, data=None) -> bool:
    """The owner took the session over (`nd session --detach`, or made it a desk; owner, item 620): the blocks its
    launch had (a night task's, a review's read-only list) are lifted. The guard rules stay: no history rewrite or
    force push, and a guest's rules. Grok's read-only marker for that session goes too. True if anything was lifted."""
    import os
    lifted = False
    r = conn.execute("SELECT value FROM kv WHERE key=?", (f"guard_{sid}",)).fetchone()
    if r:
        try:
            g = json.loads(r[0])
        except ValueError:
            g = None
        if isinstance(g, dict) and g.get("blocks"):
            conn.execute("UPDATE kv SET value=? WHERE key=?", (json.dumps({**g, "blocks": []}), f"guard_{sid}"))
            lifted = True
    s = conn.execute("SELECT agent, agent_session_id FROM sessions WHERE session_id=?", (sid,)).fetchone()
    if s and s[0] == "grok" and s[1] and "/" not in s[1] and not s[1].startswith("."):
        from .paths import data_dir
        marker = os.path.join(str(data or data_dir()), "grok", "readonly", s[1])
        if os.path.isfile(marker) and not os.path.islink(marker):
            os.remove(marker)
            lifted = True
    return lifted


def of(db: DB, sid: str) -> dict | None:
    r = db.query("SELECT value FROM kv WHERE key=?", (f"guard_{sid}",))
    try:
        return json.loads(r[0]["value"]) if r else None
    except ValueError:
        return None
