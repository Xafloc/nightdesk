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
  Only the owner lifts those launch blocks, on the signed-in page (the session's "Lift its starting limits", or "Keep
  at a desk"); a terminal cannot prove it is the owner, so `--detach` keeps them. The guard rules stay (item 620).
What this cannot stop is written down in docs/SECOND-AGENT.md: a command hidden in a script, a session Nightdesk did
not start, anything an agent's shell can do as the owner's Unix user.
"""
from __future__ import annotations

import json

from . import ledger
from .control import Refused
from .db import DB

# git push's one-letter options that can be bundled before -f (-uf, -uvf, -4f, ...), one or two of them. Rules are a
# guard against the usual force-push forms, not a sandbox: a longer bundle, or a command run some other way, gets past
# them (docs/SECOND-AGENT.md); branch protection on GitHub is what really stops a force push.
_CLUSTERS = tuple(dict.fromkeys([a for a in "uvqnd46"] + [a + b for a in "uvqnd46" for b in "uvqnd46"]))   # d: -df

# Grok's rule syntax, a glob over the whole command. A leading * catches `cd elsewhere && git ...`.
GROK_REWRITE = ("Bash(*git filter-repo*)", "Bash(*git filter-branch*)", "Bash(*git push*--force*)",
                "Bash(*git push* -f*)", "Bash(*git push* +*)", "Bash(*git reflog expire*)", "Bash(*bfg *)",
                "Bash(*git push* \"+*)", "Bash(*git push* '+*)",
                *(f"Bash(*git push* -{x}f*)" for x in _CLUSTERS))     # -f joined with push's other short options
GROK_GUEST = ("Bash(*git merge*)", "Bash(*git rebase*)", "Bash(*git reset*)", "Bash(*git checkout main*)",
              "Bash(*git checkout dev*)", "Bash(*git switch*)", "Bash(*git branch -f*)", "Bash(*git branch -D*)",
              "Bash(*git -C *)", "Bash(*git --git-dir*)", "Bash(*git --work-tree*)", "Bash(*git remote*)",
              "Bash(*git worktree*)", "Bash(*git update-ref*)", "Bash(*systemctl*)", "Bash(*launchctl*)")

# Claude Code's `--disallowedTools` form (as the night shift uses): a command prefix.
CLAUDE_REWRITE = ("Bash(git filter-repo *)", "Bash(git filter-branch *)", "Bash(git push --force *)",
                  "Bash(git push -f *)", "Bash(git push --force-with-lease *)", "Bash(git reflog expire *)",
                  # the flag or a +refspec later in the command: Claude Code matches `*` anywhere in a Bash rule
                  # (checked on 2.1.358: --force later, +refspec and -f were refused; the same push unblocked went)
                  "Bash(git push * --force*)", "Bash(git push * -f*)", "Bash(git push * +*)",
                  # straight after push with no space before the rest (--force-with-lease=main, -fu), and -f joined
                  # with push's other one-letter options (-uf, -vf, ...), at the start or later
                  "Bash(git push --force*)", "Bash(git push -f*)", "Bash(git push * \"+*)", "Bash(git push * '+*)",
                  "Bash(git push +*)", "Bash(git push \"+*)", "Bash(git push '+*)",     # +refspec with no remote
                  *(f"Bash(git push -{x}f*)" for x in _CLUSTERS), *(f"Bash(git push * -{x}f*)" for x in _CLUSTERS))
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


LIMIT_GROUPS = (                          # plain words for what a launch's blocks stop, in the order shown
    ("pushing", ("git push",)),
    ("opening and merging pull requests", ("gh pr",)),
    ("publishing and releases", ("gh release", "npm publish", "docker push", "twine", "cargo publish")),
    ("every GitHub command (gh)", ()),    # a blanket gh rule: api, secrets, sign-in and the rest, not only the two above
    ("deploying and cloud tools", ("az", "aws", "gcloud", "kubectl", "terraform", "helm")),
    ("remote hosts", ("ssh", "scp", "rsync")),
    ("editing files and commits", ("Edit", "Write", "NotebookEdit", "MultiEdit", "git commit", "git reset",
                                   "git checkout")),
)


def limit_groups(db: DB, sid: str, data=None) -> list[str]:
    """What the session's starting limits stop, in plain groups, from its recorded blocks (and Grok's read-only
    marker). What the owner reads before lifting them. Empty when there are none."""
    g = of(db, sid) or {}
    blocks = list(g.get("blocks") or [])
    s = db.query("SELECT agent FROM sessions WHERE session_id=?", (sid,))
    if s and s[0]["agent"] == "grok" and has_limits(db, sid, data):     # Grok's read-only marker: its own deny list
        from .adapters.grok import READ_ONLY_DENY
        blocks += list(READ_ONLY_DENY)
    out = []
    for b in blocks:
        body = b[5:-1] if b.startswith("Bash(") and b.endswith(")") else b
        body = body.split(":")[0].rstrip(" *").strip()
        if body == "gh":                  # every gh command, not only pull requests and releases (chief, #184)
            names = ["every GitHub command (gh)"]
        else:
            names = [next((label for label, heads in LIMIT_GROUPS
                           if any(body == h or body.startswith(h + " ") for h in heads)), f"other: {b}")]
        for name in names:
            if name not in out:
                out.append(name)
    order = [label for label, _ in LIMIT_GROUPS]
    return sorted(out, key=lambda n: order.index(n) if n in order else len(order))


def has_limits(db: DB, sid: str, data=None) -> bool:
    """Whether the session still has limits its launch gave it (a night task's list, a review's read-only list, or
    Grok's read-only marker), which only the owner can lift, from the session's Interact window on the page."""
    import os
    g = of(db, sid)
    if g and g.get("blocks"):
        return True
    s = db.query("SELECT agent, agent_session_id FROM sessions WHERE session_id=?", (sid,))
    if s and s[0]["agent"] == "grok" and s[0]["agent_session_id"] and "/" not in s[0]["agent_session_id"]:
        from .paths import data_dir
        return os.path.isfile(os.path.join(str(data or data_dir()), "grok", "readonly", s[0]["agent_session_id"]))
    return False


def lift_blocks(conn, sid: str, data=None) -> bool:
    """The owner took the session over on the signed-in page (its Interact window's "Lift its starting limits", or "Keep at a
    desk"; owner, items 620 and the chief's ruling): the blocks its launch had (a night task's, a review's read-only
    list) are lifted. Never from a terminal: nothing there proves it is the owner. The guard rules stay: no history rewrite or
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
