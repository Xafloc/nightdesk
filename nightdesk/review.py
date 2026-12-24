"""Cross-model review (docs/SECOND-AGENT.md, section 3): one agent builds, the other reviews the pull request.

`nd review PR [--by AGENT]` starts the reviewer in its own worktree at the PR's head commit, read-only (Grok: plan
mode with edits, commits and GitHub refused; Claude Code: those tools disallowed). Default reviewer: the agent that
did not build (a Claude session's PR goes to Grok, a Grok session's to Claude). The review is mailed to the builder
(the session that asked) and the chief, never posted to GitHub (owner, item 527). The project must allow the
reviewer (allow.py), and a metered reviewer needs its budget (budget.py), as for any session.
"""
from __future__ import annotations

import json
import subprocess

from . import allow, control, ledger, registry, worktrees
from .control import Refused
from .db import DB


def _run(cwd: str, *argv: str, timeout: int = 60) -> str:
    try:
        p = subprocess.run(list(argv), cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused(f"{argv[0]} could not run: {e}")
    if p.returncode != 0:
        raise Refused(f"{argv[0]} said: " + ((p.stderr or p.stdout).strip().splitlines() or ["(nothing)"])[-1])
    return p.stdout.strip()


def pr_info(repo: str, pr: int) -> dict:
    """The PR's title, head and base, read with gh (the owner's login), then fetched so git has the commits."""
    d = json.loads(_run(repo, "gh", "pr", "view", str(pr), "--json",
                        "number,title,url,headRefOid,baseRefName,author,commits"))
    _run(repo, "git", "fetch", "--quiet", "origin", f"pull/{pr}/head", d["baseRefName"], timeout=180)
    d["base_sha"] = _run(repo, "git", "merge-base", f"origin/{d['baseRefName']}", d["headRefOid"])
    first = ((d.pop("commits", None) or [{}])[0] or {}).get("oid")
    if d["base_sha"] == d["headRefOid"] and first:
        # Already merged: the base branch now contains the head, so the merge base is the head and the range is
        # empty. The PR's own change starts at its first commit's parent.
        try:
            d["base_sha"] = _run(repo, "git", "rev-parse", f"{first}^")
        except Refused:
            pass
    return d


def reviewer_for(caller_agent: str | None, by: str | None, adapters: dict) -> str:
    if by:
        if by not in adapters:
            raise Refused("Review by one of: " + ", ".join(adapters) + ".")
        return by
    if caller_agent == "claude":
        others = [a for a in adapters if a != "claude"]
        if not others:
            raise Refused("There is no second agent to review with. Choose one with --by.")
        return others[0]
    if caller_agent and caller_agent != "claude":
        return "claude"
    raise Refused("Say who reviews it: --by claude or --by " + "/".join(a for a in adapters if a != "claude") + ".")


def _mail_to(caller_label: str | None, nd: str) -> str:
    """Where a Claude reviewer mails its review: the builder and the chief, or only the chief when the owner asked
    (the owner reads the chief's board, not mail)."""
    if caller_label is None:
        return f"`{nd} mail send --to Chief \"...\"` (the owner asked for it; the chief passes it on)"
    return f"`{nd} mail send --to \"{caller_label}\" \"...\"` and the same to the chief (`--to Chief`)"


def prompt_for(pr: dict, reviewer: str, caller_label: str | None, nd: str, code_review: bool = False) -> str:
    """`caller_label` None: the owner asked, at a terminal."""
    rng = f"{pr['base_sha'][:9]}..{pr['headRefOid'][:9]}"
    built = caller_label or "the owner"
    record = (f" Then record the result once, from this worktree: `{nd} reviewed {pr['number']} --findings N \"one-line "
              "summary\"` (N is how many findings; 0 for none). The chief checks that record against the PR's head commit.")
    if code_review:
        return (f"[Nightdesk review] Run /code-review medium on pull request #{pr['number']}: {pr['title']!r} "
                f"({pr['url']}), asked for by {built}. You are in a read-only worktree at its head commit; the change "
                f"is `git diff {rng}`. Do not pass --fix or --comment: do not edit files, commit, or post anything to "
                f"GitHub. When it is done, mail the findings, each with file:line, with {_mail_to(caller_label, nd)}."
                + record)
    tail = ("When you are done, your last reply is mailed to them and to the chief by Nightdesk."
            if reviewer != "claude" else
            f"When you are done, mail your review with {_mail_to(caller_label, nd)}.")
    return (f"[Nightdesk review] Review pull request #{pr['number']}: {pr['title']!r} ({pr['url']}), built by "
            f"{built}. You are in a read-only worktree at its head commit; the change is `git diff {rng}`.\n\n"
            "Read the change and the code around it. Run the project's tests yourself"
            + (f" through `{nd} report --tests \"COMMAND\"`" if reviewer != "claude" else "")
            + ". Report each problem with file:line, how serious it is, and why, and say what you checked and what you "
            "did not. Do not edit files, commit, or post anything to GitHub. " + tail + record)


def start(db: DB, data, tmux, adapters: dict, settings, *, pr: int, cwd: str, caller: str, by: str | None = None,
          code_review: bool = False) -> dict:
    """`code_review`: Claude Code runs its own /code-review medium on the PR (docs/UPKEEP.md section 3), whoever built it."""
    repo = worktrees.repo_of(cwd)
    if not repo:
        raise Refused("Run it from inside the repository the pull request belongs to.")
    crow = db.query("SELECT agent, name FROM sessions WHERE session_id=?", (caller,)) if caller != "owner" else []
    caller_agent = crow[0]["agent"] if crow else None
    caller_label = None if caller == "owner" else ((crow[0]["name"] if crow and crow[0]["name"] else None) or caller)
    if code_review and by not in (None, "claude"):
        raise Refused("/code-review is Claude Code's: leave out --by, or use --by claude.")
    reviewer = "claude" if code_review else reviewer_for(caller_agent, by, adapters)
    allow.check(db, repo, reviewer)
    info = pr_info(repo, pr)
    display = registry.known().get(reviewer, {}).get("display", reviewer)
    name = f"{'Code review' if code_review else 'Review'} #{pr} ({display})"
    wt = worktrees.create(db, repo, reviewer, f"pr-{pr}", base=info["headRefOid"], prefix="review")
    from .agents import nd_command
    adapter = adapters[reviewer]
    out = control.launch(db, data, tmux, adapter, settings, cwd=wt["path"], name=name,
                         prompt=prompt_for(info, reviewer, caller_label, nd_command(), code_review),
                         parent_session_id=caller if caller != "owner" else None, worktree=wt, read_only=True)
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (f"review_{out['session_id']}", json.dumps({"pr": pr, "url": info["url"], "by": reviewer,
                                                                 "caller": caller, "at": ledger.now_iso(),
                                                                 "code_review": code_review, "head": info["headRefOid"],
                                                                 "worktree": wt["path"]})))
    return {**out, "reviewer": reviewer, "worktree": wt["path"], "pr": pr}


def of(db: DB, sid: str) -> dict | None:
    r = db.query("SELECT value FROM kv WHERE key=?", (f"review_{sid}",))
    try:
        return json.loads(r[0]["value"]) if r else None
    except ValueError:
        return None
