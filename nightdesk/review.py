"""Cross-model review (docs/SECOND-AGENT.md, section 3): one agent builds, the other reviews the pull request.

`nd review PR [--by AGENT]` starts the reviewer in its own worktree at the PR's head commit, read-only (Grok: plan
mode with edits, commits and GitHub refused; Claude Code: those tools disallowed). Default reviewer: the agent that
did not build (a Claude session's PR goes to Grok, a Grok session's to Claude). The review is mailed to the builder
(the session that asked) and the chief, never posted to GitHub (owner, item 527). The project must allow the
reviewer (allow.py), and a metered reviewer needs its budget (budget.py), as for any session.
"""
from __future__ import annotations

import json
import re
import shlex
import subprocess
import time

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
                        "number,title,url,headRefOid,headRefName,baseRefName,author,commits,mergeCommit"))
    _run(repo, "git", "fetch", "--quiet", "origin", f"pull/{pr}/head", d["baseRefName"], timeout=180)
    d["base_sha"] = _run(repo, "git", "merge-base", f"origin/{d['baseRefName']}", d["headRefOid"])
    own = [c.get("oid") for c in (d.pop("commits", None) or []) if isinstance(c, dict) and c.get("oid")]
    first = own[0] if own else None
    merge = (d.pop("mergeCommit", None) or {}).get("oid")
    if d["base_sha"] == d["headRefOid"]:
        # Already merged: the base branch now contains the head, so the merge base is the head and the range is
        # empty. With a merge commit, the PR's change is what its head adds to the base as it was then (the merge's
        # first parent), which holds even when the base was merged into the PR branch on the way. Otherwise (a squash
        # or a rebase), its first commit's parent.
        # When neither can be read (a root commit, a shallow clone, gh giving no commits), the base is unknown (None):
        # the size reads unknown and nd review refuses, never an empty range read as "no change".
        base = None
        try:
            parents = _run(repo, "git", "rev-list", "--parents", "-n", "1", merge).split()[1:] if merge else []
            if len(parents) == 2 and merge != d["headRefOid"]:
                # (a merge commit that is the head itself landed by fast-forward: its first parent is not the base)
                base = _run(repo, "git", "merge-base", parents[0], d["headRefOid"])
            elif first:
                base = _own_base(repo, own)
        except Refused:
            base = None
        d["base_sha"] = base if base and base != d["headRefOid"] else None
    return d


def head_now(repo: str, pr: int) -> str | None:
    """The PR's head commit as GitHub has it now, or None when gh cannot say. One light call (no fetch), for the
    review queue's check that a running review is still on the current head."""
    try:
        return _run(repo, "gh", "pr", "view", str(pr), "--json", "headRefOid", "-q", ".headRefOid", timeout=20) or None
    except Refused:
        return None


def _own_base(repo: str, own: list[str]) -> str | None:
    """Where a landed PR's own change starts, from its own commits (gh lists only those): the parent of its first
    commit, or a base commit it merged in later, whichever is newest. A branch that merged its base in and then
    landed by fast-forward is measured from the base it last merged, so the base's lines are not counted as its own.
    None when the candidates are not in one line of history (unknown, never a guess)."""
    mine = set(own)
    cands = [_run(repo, "git", "rev-parse", f"{own[0]}^")]
    for c in own:
        for p in _run(repo, "git", "rev-list", "--parents", "-n", "1", c).split()[1:]:
            if p not in mine and p not in cands:
                cands.append(p)
    newest = cands[0]
    for c in cands[1:]:
        if subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", newest, c]).returncode == 0:
            newest = c
        elif subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", c, newest]).returncode != 0:
            return None
    return newest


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


def _mail_to(caller: tuple | None, chief: tuple | None, nd: str) -> str:
    """Where a Claude reviewer mails its review, by session id (a name can be ambiguous or missing): the builder and
    the chief. The owner reads the chief's board, not mail, so a review the owner asked for goes to the chief alone;
    with no chief desk it stays as the reviewer's last reply, which the owner reads in its window. Each is
    (session id, label)."""
    to = [c for c in (caller, chief) if c]
    if not to:
        return ("nobody: there is no chief desk, so end with the review as your last reply, where the owner reads it "
                "in your window")
    return " and ".join(f"`{nd} mail send --to {shlex.quote(sid[:12])} \"...\"` ({label})" for sid, label in to)


LEVELS = ("low", "medium", "high")


def prompt_for(pr: dict, reviewer: str, caller: tuple | None, nd: str, code_review: bool = False,
               chief: tuple | None = None, level: str = "medium", max_turns: int | None = None) -> str:
    """`caller` is (session id, label), or None when the owner asked at a terminal; `chief` the same for the chief."""
    rng = f"{pr['base_sha'][:9]}..{pr['headRefOid'][:9]}"
    built = caller[1] if caller else "the owner"
    nd = shlex.quote(nd)                         # every command below is one the reader can paste
    record = (f" Then record the result once, from this worktree: `{nd} reviewed {pr['number']} --findings N \"one-line "
              "summary\"` (N is how many findings; 0 for none). The chief checks that record against the PR's head commit.")
    if code_review:
        return (f"[Nightdesk review] Run /code-review {level if level in LEVELS else 'medium'} on pull request #{pr['number']}: {pr['title']!r} "
                f"({pr['url']}), asked for by {built}. You are in a read-only worktree at its head commit; the change "
                f"is `git diff {rng}`. Do not pass --fix or --comment: do not edit files, commit, or post anything to "
                f"GitHub. When it is done, mail the findings, each with file:line, with {_mail_to(caller, chief, nd)}."
                + record)
    tail = ("When you are done, your last reply is mailed to them and to the chief by Nightdesk."
            if reviewer != "claude" else
            f"When you are done, mail your review with {_mail_to(caller, chief, nd)}.")
    return (f"[Nightdesk review] Review pull request #{pr['number']}: {pr['title']!r} ({pr['url']}), built by "
            f"{built}. You are in a read-only worktree at its head commit; the change is `git diff {rng}`.\n\n"
            # owner item 770: Grok reviews took 14 minutes (median) against /code-review's 4, mostly on a full test run
            # CI already makes and a tour of the codebase
            "Read the change, and the direct callers of each function it changes; do not tour the rest of the "
            "codebase. Do not run the project's full test suite: its CI runs it. If a test would settle a doubt, run "
            "only the tests for the files this change touches"
            + (f", through `{nd} report --tests \"COMMAND\"`" if reviewer != "claude" else "")
            + ". Report each problem with file:line, how serious it is, and why, and say what you checked and what you "
            "did not. Do not edit files, commit, or post anything to GitHub, and skip any session-close or tracker "
            "routine: this is a review. "
            # a deep Grok review's step limit (owner item 801, Reviewer #221): said, so it records before it runs out
            + (f"You have at most {max_turns} steps (model calls) in all, then you are stopped: read only what matters, "
               f"and record your review by step {max(2, max_turns - 2)} at the latest, even if unfinished (say what you "
               "did not get to). " if max_turns else "")
            + tail + record)


UNSEEN_MAX = 200           # files the earlier review never saw, added to one re-review; the rest to the next
DIFF_MAX = 240_000          # characters of diff a diff-only review carries (about 60k tokens); past it, the rest named
CALLERS_MAX = 30_000       # characters of call sites
CALLERS_SECONDS = 30       # git grep time for all of them
# the count line, bare or in markdown (`FINDINGS: 2`, **FINDINGS: 2**, "- FINDINGS: 2"): a model often dresses it
FINDINGS = re.compile(r"^[\s>*_`#-]*FINDINGS[*_`]*:[*_`\s]*(\d+)[\s*_`.]*$", re.M)
# added, kept and removed lines: a removed or renamed function's old name finds the callers it left behind
_DEF = re.compile(r"^[-+ ]\s*(?:async\s+)?(?:def|function|class)\s+([A-Za-z_][A-Za-z0-9_]*)|"
                  r"^[-+ ]\s*(?:const|let)\s+([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:async\s*)?\(", re.M)
_HUNK = re.compile(r"^@@[^@\n]*@@[ \t]*(?:async[ \t]+)?(?:def|function|class)?[ \t]*([A-Za-z_][A-Za-z0-9_]*)", re.M)


def _git_out(cwd: str, *args: str, timeout: int = 60) -> str | None:
    """git's output, or None when it failed, timed out or could not start (Reviewer #221: never an exception)."""
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, errors="surrogateescape",
                           timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout if p.returncode == 0 else None


def changed_names(diff: str) -> list[str]:
    """The functions and classes a diff changes: each hunk's heading and any definition it adds or touches."""
    names = []
    for m in _HUNK.finditer(diff):
        names.append(m.group(1))
    for m in _DEF.finditer(diff):
        names.append(m.group(1) or m.group(2))
    skip = {"if", "for", "while", "return", "def", "function", "class", "const", "let", "self", "async"}
    return [n for n in dict.fromkeys(names) if n and n not in skip and len(n) > 2][:20]


def callers_of(cwd: str, names: list[str], per: int = 8) -> str:
    """Where each changed name is used in the tree at the reviewed head (git grep), a few lines each."""
    out, size, until = [], 0, time.monotonic() + CALLERS_SECONDS
    for n in names:
        if time.monotonic() > until:        # it runs inside the clock's dispatch: a slow tree never stalls a tick
            out.append(f"(call sites of {n} and the rest left out: over {CALLERS_SECONDS} seconds)")
            break
        # a fixed-string grep, then a word-boundary call match here: `git grep -w "name("` misses `name(1)` (Reviewer #221)
        call = re.compile(r"\b" + re.escape(n) + r"\s*\(")
        hits = (_git_out(cwd, "grep", "-n", "-I", "-F", "--", n, timeout=20) or "").splitlines()
        lines = [h[:240] for h in hits if call.search(h.split(":", 2)[-1])][:per]
        if not lines:
            continue
        block = f"## {n}\n" + "\n".join(lines) + "\n"
        if size + len(block) > CALLERS_MAX:
            out.append(f"(call sites of {n} and the rest left out: over {CALLERS_MAX} characters)")
            break
        out.append(block)
        size += len(block)
    return "\n".join(out)


def _unseen(diff: str, limit: int) -> list[str]:
    """The files of a diff that a cut at `limit` characters hides, whole or in part."""
    out = []
    for m in re.finditer(r"^diff --git a/(.+?) b/", diff, re.M):
        nxt = diff.find("\ndiff --git ", m.start() + 1)
        if (len(diff) if nxt < 0 else nxt) > limit:
            out.append(m.group(1))
    return out


def diff_prompt(pr: dict, cwd: str, caller: tuple | None, since: str | None = None, earlier: int | None = None,
                earlier_text: str | None = None, meta: dict | None = None, unseen: list[str] | None = None) -> str:
    """A diff-only review (owner item 801): one model call, no tools. The change (or, after an earlier review on
    `since`, only what came after it) and the call sites of what it changes are in the prompt; the reply ends with
    `FINDINGS: N`, which Nightdesk records (record_diff)."""
    base = since or pr["base_sha"]
    rng = f"{base[:9]}..{pr['headRefOid'][:9]}"
    stat = _git_out(cwd, "diff", "--stat=160", f"{base}..{pr['headRefOid']}") or ""
    unseen = list(dict.fromkeys(unseen or []))
    shown, rest = unseen[:UNSEEN_MAX], unseen[UNSEEN_MAX:]       # the rest is carried to the next re-review
    # the files the earlier review never saw come whole below, so the delta leaves them out (no file twice)
    skip = [f":(exclude,literal){p}" for p in shown] if since and shown else []
    diff = _git_out(cwd, "diff", "-U6", "--no-color", "--no-renames", f"{base}..{pr['headRefOid']}",
                    *(["--", "."] + skip if skip else []))
    if since and diff == "" and not unseen:   # nothing new since the last review (an empty commit): the whole PR
        return diff_prompt(pr, cwd, caller, meta=meta)
    if since and shown:                  # the earlier review's diff was cut (Reviewer #223): the files it never saw
        more = _git_out(cwd, "diff", "-U6", "--no-color", "--no-renames", f"{pr['base_sha']}..{pr['headRefOid']}",
                        "--", *[f":(literal){p}" for p in shown])
        if more:
            diff = (diff or "") + f"\n# ---- The whole PR's diff of {len(shown)} file(s) the earlier review could not see ----\n" + more
            stat = stat + f"(and, from the whole PR, {len(shown)} file(s) the earlier review could not see)\n"
    if not diff:                        # never "below in full" over nothing: an empty diff would be recorded clean
        raise Refused(f"git could not give the diff {rng} here, so there is nothing to review.")
    cut = ""
    if meta is not None:                             # a later re-review adds the files this one could not see
        meta["truncated"] = len(diff) > DIFF_MAX
        meta["unseen"] = list(dict.fromkeys((_unseen(diff, DIFF_MAX) if meta["truncated"] else []) + rest))
    if len(diff) > DIFF_MAX:
        cut = (f"\n\n[The diff is {len(diff):,} characters; only the first {DIFF_MAX:,} are here. Say in your review "
               "which files you could not see.]")
        diff = diff[:DIFF_MAX]
    built = caller[1] if caller else "the owner"
    # a re-review sees only the new commits, and of the earlier review only its record: it is asked about the new
    # commits, never to confirm fixes it cannot see (Reviewer #221); the builder answers the earlier findings
    follow = (f" An earlier review covered the PR up to {since[:9]} and reported {earlier} finding(s)"
              + (f" (its record: {earlier_text.strip()[:400]!r})" if earlier_text and earlier_text.strip() else "")
              + "; this is only what was pushed after it, usually fixes. Review these commits for problems of their "
              "own; where they plainly answer the record above, you may say so."
              + (" After them comes, marked, the whole PR's diff of the files that earlier review could not see (its "
                 "diff was cut): review those as the PR's own change." if unseen else "") if since else "")
    return (f"[Nightdesk diff-only review] Pull request #{pr['number']}: {pr['title']!r} ({pr['url']}), built by "
            f"{built}. The change is `git diff {rng}`, below in full, with the call sites of what it changes.{follow}\n\n"
            "You have no tools and one reply: everything you need is here. Review it for real problems: wrong "
            "behaviour, lost or corrupted data, security, a broken caller, a missing test for risky logic. Give each with "
            "file:line, how serious it is, and why. Say what the diff alone could not tell you. No style notes. Keep the "
            "whole reply under 15,000 characters.\n\n"
            "End your reply with one line on its own, exactly `FINDINGS: N`, where N is how many problems you reported "
            "(0 for none). Nightdesk records the review from that line.\n\n"
            f"# Files\n{stat}\n# Diff\n{diff}{cut}\n\n# Call sites at the head\n{callers_of(cwd, changed_names(diff)) or '(none found)'}\n")


STEP_LIMIT = "max_turn_requests"      # Grok's stopReason at --max-turns (exit 1, "Error: max turns reached")


def record_diff(db: DB, data, sid: str, text: str, exit_code, stop: str | None = None) -> dict | None:
    """A diff-only review's reply, recorded as its review (handoff.drain). None when it is not one, is recorded
    already, failed, or gave no `FINDINGS: N` line (the queue then hands it to Claude Code)."""
    rv = of(db, sid)
    if not rv or rv.get("mode") not in ("diff", "deep"):
        return None
    # Grok's own stop reason, or its error line on a failed exit: never the phrase quoted in a reply (Reviewer #223)
    if stop == STEP_LIMIT or (exit_code not in (0, None) and "max turns reached" in (text or "")):
        # out of steps is no failure to retry: the same limit would stop it again (paid twice); it goes to Claude Code
        with db as conn:
            conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (f"review_unrecorded_{sid}", "it used all its steps before recording a review"))
        return None
    if exit_code not in (0, None):      # either mode: retried once with its cause (reviewq._grok_stop, _retry_grok)
        last = next((ln.strip() for ln in reversed((text or "").splitlines()) if ln.strip()), "no words")
        with db as conn:
            conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (f"review_failed_{sid}", f"exit {exit_code}: {last[:300]}"))
        return None
    if rv.get("mode") != "diff":        # a deep review records itself (nd reviewed)
        return None
    if db.query("SELECT 1 FROM checks WHERE kind='review' AND session_id=? AND pr=?", (sid, rv.get("pr"))):
        return None
    found = FINDINGS.findall(text or "")
    if not found:
        return None
    n = int(found[-1])
    first = next((ln.strip() for ln in (text or "").splitlines() if ln.strip() and not FINDINGS.match(ln)), "")
    summary = f"Diff-only review: {n} finding(s)." + (f" {first[:200]}" if n else "")
    from .checks import record_review
    try:
        return record_review(db, data, sid, rv["worktree"], rv["pr"], n, summary)
    except Refused as e:                 # said as the hand-over's cause (reviewq._grok_stop), never "no FINDINGS"
        with db as conn:
            conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (f"review_unrecorded_{sid}", str(e)[:300]))
        return None


def _unused_worktree(db: DB, repo: str, reviewer: str, pr: int, head: str) -> dict | None:
    """A review worktree for this PR and reviewer, made at this head, that no session ever ran in (an earlier start
    was refused after making it) and that is still clean: used again rather than making another."""
    import os
    for w in db.query("SELECT * FROM worktrees WHERE repo=? AND agent=? AND base_sha=? AND branch LIKE ?",
                      (os.path.realpath(repo), reviewer, head, f"review/{reviewer}/pr-{pr}%")):
        p = w["path"]
        # (a start refused at launch leaves a 'starting' row with no turns; the duplicate check runs before this, so
        # a review really starting here right now has already been refused)
        if not os.path.isdir(p):
            continue
        # used: a live session, one with turns, or one still starting that Nightdesk recorded as a review (another
        # kind of review by the same agent may be at its first question there)
        if db.query("SELECT 1 FROM sessions s WHERE s.cwd=? AND (s.status='live' OR EXISTS (SELECT 1 FROM turns t WHERE"
                    " t.session_id=s.session_id) OR (s.status='starting' AND EXISTS (SELECT 1 FROM kv k WHERE"
                    " k.key='review_' || s.session_id))) LIMIT 1", (p,)):
            continue
        st = subprocess.run(["git", "-C", p, "status", "--porcelain"], capture_output=True, text=True)
        at = subprocess.run(["git", "-C", p, "rev-parse", "HEAD"], capture_output=True, text=True)
        if st.returncode == 0 and st.stdout == "" and at.returncode == 0 and at.stdout.strip() == head:
            return dict(w)
    return None


def start(db: DB, data, tmux, adapters: dict, settings, *, pr: int, cwd: str, caller: str, by: str | None = None,
          code_review: bool = False, name: str | None = None, level: str = "medium", mode: str | None = None,
          since: dict | None = None, max_turns: int | None = None) -> dict:
    """`code_review`: Claude Code runs its own /code-review medium on the PR (docs/UPKEEP.md section 3), whoever built it."""
    repo = worktrees.repo_of(cwd)
    if not repo:
        raise Refused("Run it from inside the repository the pull request belongs to.")
    crow = db.query("SELECT agent, name FROM sessions WHERE session_id=?", (caller,)) if caller != "owner" else []
    caller_agent = crow[0]["agent"] if crow else None
    caller_label = None if caller == "owner" else ((crow[0]["name"] if crow and crow[0]["name"] else None) or caller)
    from . import board, mail
    chief_sid = board.chief_session(db)
    chief = (chief_sid, mail.label(db, chief_sid)) if chief_sid and chief_sid != caller else None
    who = (caller, caller_label) if caller != "owner" else None
    if code_review and by not in (None, "claude"):
        raise Refused("/code-review is Claude Code's: leave out --by, or use --by claude.")
    reviewer = "claude" if code_review else reviewer_for(caller_agent, by, adapters)
    from .checks import project_repo
    allow.check(db, project_repo(cwd) or repo, reviewer)   # the project's own choice, from any worktree of it
    info = pr_info(repo, pr)
    if not info.get("base_sha"):
        raise Refused(f"Could not work out what #{pr} changes (its range is empty or unknown), so there is nothing to "
                      "review. Is it merged with a history git cannot read here?")
    from .checks import repo_of, running_reviews
    same = [r for r in running_reviews(db, pr, repo_of(repo) or repo)
            if r.get("head") == info["headRefOid"] and bool(r.get("code_review")) == code_review and r.get("by") == reviewer]
    if same:
        from . import mail
        r0 = same[0]
        to = [mail.label(db, r0["caller"]) if r0.get("caller") not in (None, "owner") else None, "the chief"]
        raise Refused(f"A review of #{pr} at {info['headRefOid'][:9]} by {reviewer} is already running "
                      f"({mail.label(db, r0['session_id'])}). It is mailed to {' and '.join(x for x in to if x)}; "
                      "a new head commit gets a new review. If it is stuck, end that session and ask again.")
    display = registry.known().get(reviewer, {}).get("display", reviewer)
    name = name or f"{'Code review' if code_review else 'Review'} #{pr} ({display})"
    wt = _unused_worktree(db, project_repo(cwd) or repo, reviewer, pr, info["headRefOid"]) or \
        worktrees.create(db, repo, reviewer, f"pr-{pr}", base=info["headRefOid"], prefix="review")
    from .agents import nd_command
    adapter = adapters[reviewer]
    # a Grok review (owner item 801): diff-only by default, one call with no tools; deep with a step limit
    mode = mode if reviewer == "grok" and mode in ("diff", "deep") else None
    since_sha = (since or {}).get("sha") if mode == "diff" else None
    if since_sha and _git_out(wt["path"], "merge-base", "--is-ancestor", since_sha, info["headRefOid"],
                              timeout=20) is None:
        since_sha = None                     # rewritten history (or git could not say): the whole PR again
    if since_sha and _git_out(wt["path"], "rev-list", "--merges", f"{since_sha}..{info['headRefOid']}") != "":
        since_sha = None                     # a merge since (the base brought in): its commits are not the PR's own,
                                             # so the whole PR again (Reviewer #221); unreadable counts as a merge
    meta = {}
    text = (diff_prompt(info, wt["path"], who, since_sha, (since or {}).get("findings"), (since or {}).get("text"), meta,
                        (since or {}).get("unseen") if since_sha else None)
            if mode == "diff"
            else prompt_for(info, reviewer, who, nd_command(), code_review, chief, level,
                            max_turns if mode == "deep" else None))
    out = control.launch(db, data, tmux, adapter, settings, cwd=wt["path"], name=name, prompt=text,
                         parent_session_id=caller if caller != "owner" else None, worktree=wt, read_only=True,
                         worker=True, role="review1" if code_review else "review2",
                         review={"mode": mode, "max_turns": 1 if mode == "diff" else max_turns} if mode else None)
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (f"review_{out['session_id']}", json.dumps({"pr": pr, "url": info["url"], "by": reviewer,
                                                                 "caller": caller, "at": ledger.now_iso(),
                                                                 "code_review": code_review, "head": info["headRefOid"],
                                                                 "worktree": wt["path"], "mode": mode,
                                                                 "since": since_sha,
                                                                 "truncated": bool(meta.get("truncated")),
                                                                 "unseen": meta.get("unseen") or []})))
    return {**out, "reviewer": reviewer, "worktree": wt["path"], "pr": pr}


def of(db: DB, sid: str) -> dict | None:
    r = db.query("SELECT value FROM kv WHERE key=?", (f"review_{sid}",))
    try:
        return json.loads(r[0]["value"]) if r else None
    except ValueError:
        return None
