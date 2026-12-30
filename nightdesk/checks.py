"""Recorded checks on a commit (docs/UPKEEP.md sections 1 and 3): verify runs and code reviews.

A verify skill is instructions for an agent, not a command, so Nightdesk never runs one. The session that ran it
records what happened with `nd verify pass|fail "WHAT IT SAW"`, against the commit its folder is on; a folder with
uncommitted changes is refused, since the run would not prove any commit. A review session records its result with
`nd reviewed PR --findings N "SUMMARY"`, against its worktree's head. `nd checks PR` shows the chief what was
recorded on the PR's head commit, and the PR's size against `GROK_REVIEW_LINES` (owner, item 562: a Grok review too
above 400 changed lines). Records are facts about who said what on which commit; they are never edited.
"""
from __future__ import annotations

import os
import subprocess

from . import control, ledger
from .control import Refused
from .db import DB

GROK_REVIEW_LINES = 400                 # over this, a second review too (rule 7), by the agent the settings name
SECOND_KIND = {"grok": "grok", "claude": "claude"}      # the reviewer desk that runs a second review by each agent
WORDS = {"grok": "Grok", "claude": "Claude Code"}


def second_reviewer(db: DB, repo: str, info: dict) -> tuple[str, str | None]:
    """Who gives the second review (rule 7) and, when the settings could not be met, why. [roles] review2 names the
    agent (Grok by default). With [reviews] other_than_author, an agent other than the one that built the PR: its
    branch (agent/<agent>/...) names a guest, else the project's primary agent built it."""
    from . import allow, registry, tiers
    cfg, error = tiers.in_force_with_error(db)
    agent = tiers.review_provider(cfg)
    # never a silent fallback: a settings error is said, and the author rule below still runs on what is in force
    said = f"{error.rstrip('.')}; the second reviewer comes from the settings in force" if error else None
    if not cfg.get("other_than_author"):
        return agent, said
    parts = str(info.get("headRefName") or "").split("/")
    named = parts[1] if len(parts) >= 3 and parts[0] == "agent" else None
    if parts and parts[0] == "night":       # a night task's branch: the night shift always runs Claude Code
        named = "claude"
    author = named if named in registry.known() else allow.primary(db, repo)   # agent/mail/... is no agent's
    if agent != author:
        return agent, said
    others = [a for a in registry.adapters() if a != author and a in allow.allowed(db, repo) and a in SECOND_KIND]
    if not others:
        same = (f"no agent other than {WORDS.get(author, author)}, which built it, is enabled and allowed in "
                "this project, so the second review is by the same agent")
        return agent, "; ".join(x for x in (said, same) if x)
    return sorted(others, key=lambda a: a != "claude")[0], said


TEXT_MAX = 1000


def _git(cwd: str, *args) -> str | None:
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def repo_of(cwd: str) -> str | None:
    """The main repository a folder belongs to, a worktree's included (its common git folder's parent)."""
    common = _git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return None
    common = common.rstrip("/")
    if os.path.basename(common) == ".git":
        return os.path.realpath(os.path.dirname(common))
    # A submodule (<super>/.git/modules/<name>), a bare clone or a separate git folder: the first entry git's worktree
    # list gives, which is the same from every worktree of it; else the common git folder itself.
    first = (_git(cwd, "worktree", "list", "--porcelain") or "").split("\n", 1)[0]
    if first.startswith("worktree "):
        return os.path.realpath(first[len("worktree "):])
    return os.path.realpath(common)


def project_repo(cwd: str) -> str | None:
    """The checkout a folder's project is: the main repository's working tree when it has one (from any of its
    worktrees), else the folder's own top (a bare clone's worktree, a submodule). What the allow-list and the
    worktree records are keyed by; `repo_of` is only the key of the checks themselves."""
    main = repo_of(cwd)
    if main and os.path.exists(os.path.join(main, ".git")):
        return main
    top = _git(cwd, "rev-parse", "--show-toplevel")
    return os.path.realpath(top) if top else None


def _text(text) -> str:
    t = " ".join(str(text or "").split())
    if not t:
        raise Refused("Say what it checked and what it saw.")
    if len(t) > TEXT_MAX:
        raise Refused(f"Keep it under {TEXT_MAX} characters; the detail belongs in your mail.")
    from .leaks import refuse_secrets
    refuse_secrets(t, "the record")
    return t


def _project(db: DB, cwd: str) -> str | None:
    from .allow import project_of
    return project_of(db, cwd)


def _agent(db: DB, sid: str) -> str | None:
    r = db.query("SELECT agent FROM sessions WHERE session_id=?", (sid,))
    return r[0]["agent"] if r else None


def record_verify(db: DB, data, caller: str, cwd: str, result: str, text) -> dict:
    if result not in ("pass", "fail"):
        raise Refused("Say pass or fail.")
    t = _text(text)
    sha = _git(cwd, "rev-parse", "HEAD")
    repo = repo_of(cwd)
    if not sha or not repo:
        raise Refused("Run it inside the git repository you verified.")
    dirty = _git(cwd, "status", "--porcelain", "--untracked-files=no")
    if dirty is None:
        raise Refused("git could not say whether this folder has uncommitted changes, so nothing is recorded.")
    if dirty:
        raise Refused("This folder has uncommitted changes, so a verify run here proves no commit. Commit, verify the "
                      "commit, then record it.")
    with db as conn:
        cur = conn.execute("INSERT INTO checks(kind, repo, sha, pr, result, findings, text, session_id, agent, at, project)"
                           " VALUES ('verify',?,?,NULL,?,NULL,?,?,?,?,?)",
                           (repo, sha, result, t, caller, _agent(db, caller), ledger.now_iso(), _project(db, cwd)))
    control.log_action(data, f"verify {result} recorded on {sha[:9]} in {repo!r} by {caller}")
    return {"id": cur.lastrowid, "sha": sha, "repo": repo, "result": result}


def record_review(db: DB, data, caller: str, cwd: str, pr: int, findings, text) -> dict:
    from . import review
    rv = review.of(db, caller)
    if not rv or int(rv.get("pr") or 0) != int(pr):
        raise Refused(f"Only the review session Nightdesk started for #{pr} (nd review) records its review.")
    try:
        n = int(findings)
    except (TypeError, ValueError):
        raise Refused("Say how many findings: --findings N (0 for none).")
    if n < 0:
        raise Refused("Findings cannot be fewer than none.")
    t = _text(text)
    sha, where = rv.get("head"), rv.get("worktree")
    if not sha or not where:
        raise Refused("This review was started before Nightdesk kept its head commit; start it again with nd review.")
    here = _git(cwd, "rev-parse", "HEAD")
    if here != sha:
        raise Refused(f"This folder is on {(here or 'no commit')[:9]}, not the reviewed head {sha[:9]}. Record it from "
                      f"the review's worktree ({where}) without moving it.")
    repo = repo_of(where)
    if not repo:
        raise Refused("The review's worktree is gone.")
    with db as conn:
        cur = conn.execute("INSERT INTO checks(kind, repo, sha, pr, result, findings, text, session_id, agent, at, project)"
                           " VALUES ('review',?,?,?,?,?,?,?,?,?,?)",
                           (repo, sha, int(pr), "pass" if n == 0 else "findings", n, t, caller,
                            rv.get("by") or _agent(db, caller), ledger.now_iso(), _project(db, where)))
    control.log_action(data, f"review of #{pr} recorded on {sha[:9]} by {caller}: {n} finding(s)")
    return {"id": cur.lastrowid, "sha": sha, "repo": repo, "findings": n}


def on(db: DB, repo: str, sha: str) -> list[dict]:
    return [dict(r) for r in db.query("SELECT * FROM checks WHERE repo=? AND sha=? ORDER BY id", (repo, sha))]


def latest_verify(db: DB, repo: str | None) -> dict | None:
    if not repo:
        return None
    r = db.query("SELECT * FROM checks WHERE kind='verify' AND repo=? ORDER BY id DESC LIMIT 1",
                 (os.path.realpath(repo),))
    return dict(r[0]) if r else None


def running_reviews(db: DB, pr: int, repo: str) -> list[dict]:
    """Review sessions Nightdesk started for this PR in this repository that are still running."""
    import json
    out = []
    for r in db.query("SELECT s.session_id, s.activity, k.value, s.cwd FROM kv k JOIN sessions s ON k.key = 'review_' || s.session_id"
                      " WHERE k.key LIKE 'review_%' AND s.status IN ('starting', 'live')"):
        try:
            v = json.loads(r["value"])
        except ValueError:
            continue
        if int(v.get("pr") or 0) != int(pr) or repo_of(r["cwd"] or v.get("worktree") or "") != repo:
            continue
        # A reviewer stays open after its work: one that recorded its review, or whose turn is over (idle after a
        # reply, or ended its turn in failure), is not running a review any more.
        if v.get("head") and db.query("SELECT 1 FROM checks WHERE kind='review' AND session_id=? AND pr=? AND sha=?",
                                      (r["session_id"], int(pr), v["head"])):
            continue
        if r["activity"] == "idle" and db.query("SELECT 1 FROM turns WHERE session_id=? AND role='assistant' LIMIT 1",
                                                (r["session_id"],)):
            continue
        out.append({**v, "session_id": r["session_id"]})
    return out


def size(repo: str, base: str | None, head: str) -> int | None:
    if not base:
        return None                                   # an unknown base is an unknown size, never 0
    out = _git(repo, "diff", "--numstat", f"{base}..{head}")
    if out is None:
        return None
    n = 0
    for ln in out.splitlines():
        a, d, *_ = ln.split("\t") + ["", ""]
        n += (int(a) if a.isdigit() else 0) + (int(d) if d.isdigit() else 0)
    return n


def verify_skills_at(repo: str, sha: str) -> list[str] | None:
    """The verify skills in a commit's tree (not the checkout's files), as `cards.verify_skills` finds them on disk:
    into submodules (nested too), never through a link. A submodule is read from the git folder that holds its
    objects (`<common git folder>/modules/<path>`), so it works from a worktree where it was never checked out. One
    never initialised here has nothing on disk either, so it adds nothing. None when the tree, or a submodule that
    exists here, cannot be read and nothing was found: unknown, never "none"."""
    from .cards import VERIFY_DEPTH, VERIFY_REL, VERIFY_SKIP
    tail = VERIFY_REL.as_posix()

    def entries(gitdir: str, at: str):
        try:
            res = subprocess.run(["git", f"--git-dir={gitdir}", "ls-tree", "-r", "-z", at], capture_output=True,
                                 timeout=20)
        except (OSError, subprocess.SubprocessError):
            return None
        if res.returncode != 0:
            return None
        out = []
        for e in res.stdout.decode("utf-8", "surrogateescape").split("\0"):
            meta, _, path = e.partition("\t")
            if path:
                mode, _, rest = meta.partition(" ")
                out.append((mode, rest.split(" ")[-1], path))
        return out

    def ok(parts: list[str]) -> bool:
        return len(parts) <= VERIFY_DEPTH and not any(x in VERIFY_SKIP or x == ".claude" for x in parts)

    common = _git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if not common:
        return None
    found, unread = [], False

    def walk(gitdir: str, at: str, prefix: list[str]) -> bool:
        nonlocal unread
        listing = entries(gitdir, at)
        if listing is None:
            return False
        for mode, obj, path in listing:
            parts = [x for x in path.split("/") if x]
            if mode == "160000":                         # a submodule
                if not ok(prefix + parts):
                    continue
                sub = os.path.join(gitdir, "modules", path)
                if not os.path.isdir(sub):
                    continue                             # never initialised here: nothing on disk either
                if not walk(sub, obj, prefix + parts):
                    unread = True
                continue
            if mode == "120000" or (path != tail and not path.endswith("/" + tail)):
                continue                                 # a link is not followed on disk either
            if ok(prefix + [x for x in path[: -len(tail)].split("/") if x]):
                found.append("/".join(prefix + parts))
        return True

    if not walk(common, sha, []):
        return None
    if unread and not found:
        return None
    return sorted(found, key=lambda p: (p.count("/"), p))


def start_missing(db: DB, data, tmux, adapters: dict, settings, cwd: str, pr: int, caller: str) -> list[str]:
    """`nd checks PR --start`: queue the reviews the PR's current head still lacks for the reviewer desks
    (reviewq.py): a code review when none is recorded, and a Grok review too above GROK_REVIEW_LINES (or when the size
    is unknown), where the project allows Grok. Returns one sentence per review."""
    from . import allow, reviewq
    s = status(db, cwd, pr)
    repo = project_repo(cwd) or repo_of(cwd)
    if s.get("range_unknown"):
        return ["Size unknown (its base cannot be read here): no review can be queued, since a review needs the PR's "
                "range. Say so when you ask for the go."]
    said = []

    def queue(kind: str) -> None:
        try:                                     # one refusal never hides the other
            it = reviewq.enqueue(db, cwd, pr, kind, caller)
            said.append(("" if it["new"] else "Already queued. ") + reviewq.waiting_line(db, it))
        except Refused as e:
            said.append(f"Not queued: {e}")
    if any(r["code_review"] for r in s["reviews"]):
        said.append("A code review is already recorded on the head commit.")
    else:
        queue("code-review")
    if s["grok_review_needed"]:
        agent, who = s["second_agent"], WORDS.get(s["second_agent"], s["second_agent"])
        why = (f"The PR's size is unknown, so a {who} review is needed too" if s["lines"] is None
               else f"Over {GROK_REVIEW_LINES} changed lines, so a {who} review is needed too")
        if s.get("second_note"):
            said.append(f"Note: {s['second_note']}.")
        if s["second_recorded"]:
            said.append(why + ", and one is already recorded on the head commit.")
        elif agent not in adapters or agent not in allow.allowed(db, repo) or agent not in SECOND_KIND:
            said.append(why + f", but {who} is not enabled or not allowed in this project: say so when you ask for "
                        "the go.")
        else:
            said.append(why + ".")
            queue(SECOND_KIND[agent])
    return said

def status(db: DB, cwd: str, pr: int) -> dict:
    """What is recorded on the PR's head commit, for the chief (`nd checks PR`)."""
    from . import cards, review
    repo = repo_of(cwd)
    if not repo:
        raise Refused("Run it from inside the repository the pull request belongs to.")
    info = review.pr_info(repo, pr)
    head = info["headRefOid"]
    # a verify run is about the commit; a review is about this PR's change, so another PR's review of the same
    # commit (a feature PR whose head a release PR shares) does not count here
    got = [c for c in on(db, repo, head) if c["kind"] == "verify" or c["pr"] == int(pr)]
    lines = size(repo, info["base_sha"], head)
    skills = verify_skills_at(repo, head)
    from . import reviewq
    queued = [q for q in reviewq.items(db) if q["pr"] == int(pr) and q["head"] == head]
    second, second_note = second_reviewer(db, project_repo(cwd) or repo, info)   # the project's allow-list and primary
    reviews = [{**c, "code_review": bool((review.of(db, c["session_id"]) or {}).get("code_review"))}
               for c in got if c["kind"] == "review"]
    return {"second_agent": second, "second_note": second_note,
            # a second review is one by that agent that is not the /code-review (which counts as the first)
            "second_recorded": any(r["agent"] == second and not r["code_review"] for r in reviews),"pr": pr, "title": info["title"], "head": head, "queued": queued, "lines": lines, "verify_skills": skills,
            "verify": [c for c in got if c["kind"] == "verify"],
            "reviews": reviews,
            "range_unknown": not info.get("base_sha"),
            "grok_review_needed": (lines is None and bool(info.get("base_sha"))) or (lines is not None and lines > GROK_REVIEW_LINES)}


def status_lines(s: dict) -> list[str]:
    out = [f"#{s['pr']} {s['title']}: head {s['head'][:9]}, "
           + (f"{s['lines']} changed lines" if s["lines"] is not None else "size unknown") + "."]
    if s["verify_skills"] is None:
        out.append("Verify: could not read the head commit's files, so whether it has a verify skill is unknown.")
    elif not s["verify_skills"]:
        out.append("Verify: the project has no verify skill.")
    elif not s["verify"]:
        out.append("Verify: nothing recorded on the head commit.")
    for v in s["verify"]:
        out.append(f"Verify {v['result'].upper()} by {v['agent'] or '?'} at {v['at'][:16]}: {v['text']}")
    if not s["reviews"]:
        out.append("Review: nothing recorded on the head commit.")
    for r in s["reviews"]:
        what = "Code review (/code-review)" if r.get("code_review") else "Review"
        out.append(f"{what} by {r['agent'] or '?'} at {r['at'][:16]}: {r['findings']} finding(s). {r['text']}")
    if s.get("range_unknown"):
        out.append(f"Size unknown (its base cannot be read here): a {WORDS.get(s.get('second_agent'), 'Grok')} review "
                   "is not possible, and neither is a code "
                   "review, which needs the PR's range. Rule 7 lets the chief approve without a review that cannot happen,"
                   " saying so in the Done line.")
    elif s["lines"] is None:
        out.append(f"Size unknown, so a {WORDS.get(s.get('second_agent'), 'Grok')} review is needed too (rule 7 reads an "
                   "unknown size as over the line)" + (" (recorded)." if s.get("second_recorded") else ", and none is recorded."))
    for q in s.get("queued", []):
        what = {"code-review": "Code review", "grok": "Grok review", "claude": "Claude Code second review"}
        out.append(f"{what.get(q['kind'], q['kind'])} {q['state']} for the head commit"
                   + (f" since {q['started_at'][:16]}" if q["started_at"] else "") + ".")
    if s["grok_review_needed"] and s["lines"] is not None:
        who = WORDS.get(s.get("second_agent"), "Grok")
        out.append(f"Over {GROK_REVIEW_LINES} changed lines: a {who} review is needed too"
                   + (" (recorded)." if s.get("second_recorded") else ", and none is recorded."))
    if s.get("second_note") and (s["grok_review_needed"] or "settings in force" in s["second_note"]):
        out.append(f"Note: {s['second_note']}.")     # the same-agent note only where a second review is due
    return out
