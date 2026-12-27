"""The weekly worktree survey (docs/UPKEEP.md section 5). Nightdesk never removes a worktree by itself: the survey
only lists candidates in one board decision, and `nd worktrees prune --item N` moves exactly those to an archive
folder beside each, after the owner's YES, each one checked again first. `sweep` deletes them `ARCHIVE_DAYS` later,
checked again, and only while that YES still stands. Never `--force`; a branch goes only with `git branch -d` (merged
only), when its archived worktree is deleted.

A candidate is a worktree Nightdesk made (its `worktrees` table) with no live session or desk inside it, nothing
uncommitted, untracked, ignored, hidden from git (skip-worktree, assume-unchanged) or in an uninitialised submodule's
folder, a commit already in the project's working branch, and no change for `IDLE_DAYS` (`REVIEW_IDLE_DAYS` for a
review worktree). The working branch is govkit's, else the remote's default; never whatever HEAD is. Only the
`agent/...` branch Nightdesk created with that worktree is deleted, and only with `git branch -d`.
"""
from __future__ import annotations

import json
import re
import os
import subprocess
import time
from datetime import datetime

from . import board, control, ledger, leaks
from .control import Refused
from .db import DB

IDLE_DAYS = 7
REMOVE_TIMEOUT = 600
REVIEW_IDLE_DAYS = 2
MAX_LISTED = 30
FAIL_TRIES = 3


def _run(cwd: str, *args, timeout: int = 20) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, errors="surrogateescape",
                              timeout=timeout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _git(cwd: str, *args, timeout: int = 20) -> str | None:
    p = _run(cwd, *args, timeout=timeout)
    return p.stdout.strip() if p is not None and p.returncode == 0 else None


def _linked(repo: str) -> list[dict] | None:
    """Linked worktrees of a repository (not the main one), from git's own list; None when git could not say."""
    out = _git(repo, "worktree", "list", "--porcelain")
    if out is None:
        return None
    if not out:
        return []
    items, cur = [], {}
    for ln in out.splitlines() + [""]:
        if not ln:
            if cur:
                items.append(cur)
            cur = {}
        elif ln.startswith("worktree "):
            cur["path"] = ln[9:]
        elif ln.startswith("branch "):
            cur["branch"] = ln[7:].removeprefix("refs/heads/")
        elif ln.startswith(("locked", "prunable", "bare", "detached")):
            cur[ln.split()[0]] = True
    return [w for w in items[1:] if w.get("path")]


def _working_branch(repo: str) -> str | None:
    try:
        gk = json.loads(open(os.path.join(repo, "govkit.json")).read())
        b = (gk.get("branches") or {}).get("working")
        if b and _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{b}"):
            return b
    except (OSError, ValueError, AttributeError):
        pass
    # the remote's default branch, as a local branch; never whatever HEAD happens to be checked out
    d = _git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    b = d.split("/", 1)[1] if d and "/" in d else None
    return b if b and _git(repo, "rev-parse", "--verify", "--quiet", f"refs/heads/{b}") else None




TOOL_FILES = {                            # what each tool writes in its cache folder, by exact known name
    ".pytest_cache": (re.compile(r"(README\.md|\.gitignore|CACHEDIR\.TAG|v/cache/(lastfailed|nodeids|stepwise))"),),
    ".mypy_cache": (re.compile(r"(\.gitignore|CACHEDIR\.TAG|missing_stubs|cache\.db|\d+\.\d+/cache\.db"
                               r"|\d+\.\d+/@plugins_snapshot\.json"
                               r"|\d+\.\d+/[A-Za-z0-9_./-]+\.(data|meta)\.(json|ff))"),),
    ".ruff_cache": (re.compile(r"(\.gitignore|CACHEDIR\.TAG|\d+\.\d+\.\d+/\d+)"),),
}


def _cache_file(rel: str) -> bool:
    """One file, relative to the worktree, that a tool generated: *.pyc or *.pyo directly in a __pycache__ folder,
    or a file a known tool writes in its own cache folder, by name. Anything else (an .env, notes) is not."""
    parts = [p for p in rel.split("/") if p]
    if len(parts) >= 2 and parts[-2] == "__pycache__":
        return parts[-1].endswith((".pyc", ".pyo"))
    for k, name in enumerate(parts[:-1]):
        if name in TOOL_FILES:
            return bool(TOOL_FILES[name][0].fullmatch("/".join(parts[k + 1:])))
    return False


def _cache(entry: str, root: str | None = None) -> bool:
    """An ignored entry that only a tool regenerates: it does not keep a worktree (`git worktree remove` deletes it).
    A folder entry counts only when every file inside it does; one that cannot be read does not."""
    rel = entry.strip().strip('"')
    if not rel.endswith("/"):
        return _cache_file(rel)
    if root is None:
        return False
    top = os.path.join(root, rel)
    try:
        for d, dirs, files in os.walk(top, onerror=_raise):
            for f in files:
                if not _cache_file(os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")):
                    return False
    except OSError:
        return False
    return True


def _raise(e):
    raise e


REFLOG_MAX = 1000

def _unreachable_reflog(path: str) -> str | None:
    """Commits this worktree's HEAD visited that no branch, tag or other ref reaches. Its own reflog holds them, and
    git worktree remove deletes that reflog (commits made on a detached HEAD, then left)."""
    log = _git(path, "reflog", "show", "--format=%H", f"-n{REFLOG_MAX}", "HEAD")
    if log is None:
        return "git could not read its HEAD history"
    shas = list(dict.fromkeys(x for x in log.split() if x))
    if len(log.split()) >= REFLOG_MAX:
        return f"its HEAD history is longer than {REFLOG_MAX} entries, too long to check"
    own = _git(path, "for-each-ref", "--format=%(refname)", "refs/worktree", "refs/bisect", "refs/rewritten")
    if own is None:
        return "git could not list its own refs"
    if own:                               # checked first: with reflogs off or expired, these are all that hold a commit
        return "it has refs of its own (refs/worktree, bisect or rewritten), which removing deletes"
    if not shas:
        return None
    out = _run(path, "rev-list", "-n1", *shas, "--not", "--all", timeout=60)
    if out is None or out.returncode != 0:
        return "git could not check its HEAD history"
    if out.stdout.strip():
        return "its HEAD history holds commits no branch or tag reaches"
    return None


def _hidden(path: str) -> str | None:
    """Files git would not report: skip-worktree or assume-unchanged entries, and anything inside the folder of a
    submodule that is not initialised (git status does not look there). None when there are none."""
    out = _run(path, "ls-files", "-v", "-z")
    if out is None or out.returncode != 0:
        return "git could not list its files"
    for e in out.stdout.split("\0"):
        if e[:1] == "S" or (e[:1].islower() and e[1:2] == " "):
            return "has files git is told to ignore changes in (skip-worktree or assume-unchanged)"
    # submodules are the index's gitlinks (mode 160000), read with -z so a path with spaces stays whole
    st = _run(path, "ls-files", "--stage", "-z")
    if st is None or st.returncode != 0:
        return "git could not read its submodules"
    for e in st.stdout.split("\0"):
        meta, _, sub = e.partition("\t")
        if not meta.startswith("160000 ") or not sub:
            continue
        folder = os.path.join(path, sub)
        try:
            if os.path.lexists(os.path.join(folder, ".git")):
                # populated: git worktree remove refuses it without --force, which we never pass
                return f"has a checked-out submodule ({sub}), which git removes only by force"
            if os.path.lexists(folder) and (not os.path.isdir(folder) or os.listdir(folder)):
                return f"has files in {sub}, a submodule that is not initialised"
        except OSError:
            return f"could not read {sub}, a submodule's folder"
    return None


def _last_change(path: str) -> float | None:
    gd = _git(path, "rev-parse", "--absolute-git-dir")
    times = []
    for f in ((os.path.join(gd, "index"), os.path.join(gd, "logs", "HEAD"), os.path.join(gd, "HEAD")) if gd else ()):
        try:
            times.append(os.stat(f).st_mtime)
        except OSError:
            pass
    return max(times) if times else None


def _inside(c: str | None, path: str) -> bool:
    if not c:
        return False
    c = os.path.realpath(c)
    return c == path or c.startswith(path + os.sep)


def _last_session(db: DB, path: str) -> float | None:
    """The newest time a session was seen in this folder or ended there: reading and talking change no git file."""
    from datetime import datetime
    newest = None
    for r in db.query("SELECT cwd, last_seen, ended_at FROM sessions WHERE cwd IS NOT NULL"):
        if not _inside(r["cwd"], path):
            continue
        for v in (r["last_seen"], r["ended_at"]):
            try:
                t = datetime.fromisoformat(v.replace("Z", "+00:00")).timestamp() if v else None
            except ValueError:
                t = None
            if t is not None and (newest is None or t > newest):
                newest = t
    return newest


def last_use(db: DB, path: str) -> float | None:
    """The later of git's last change and a session's last sign of life there; None when neither is known."""
    times = [t for t in (_last_change(path), _last_session(db, path)) if t is not None]
    return max(times) if times else None


def _archived_use(db: DB, path: str) -> float | None:
    """When an archived worktree was last used: the newest HEAD reflog entry's own time (what git did there, which
    git gc and reflog expire keep, unlike the file's mtime) and a session's last sign of life there. 0 when there is
    neither; None when git cannot read the reflog."""
    p = _run(path, "log", "-g", "-1", "--date=unix", "--format=%gd")
    if p is None or p.returncode != 0:
        return None
    m = re.search(r"@\{(\d+)\}", p.stdout)
    times = [float(m.group(1)) if m else 0.0, _last_session(db, path) or 0.0]
    return max(times)


def _status_reason(path: str) -> str | None:
    """None when git status shows nothing that removing would lose; else why. Run in the survey and again just
    before removing (git worktree remove deletes ignored files without --force)."""
    st = _run(path, "--no-optional-locks", "-c", "status.showUntrackedFiles=all", "status", "--porcelain",
              "--ignored", "--untracked-files=all")
    if st is None or st.returncode != 0:
        return "git could not read it"
    if st.stderr.strip():                 # git exits 0 on a folder it cannot open, warning only here
        return "git could not read all of it (" + (st.stderr.strip().splitlines()[-1][:120]) + ")"
    lines = [ln for ln in st.stdout.strip().splitlines() if not (ln.startswith("!!") and _cache(ln[3:], path))]
    if any(ln.startswith("!!") for ln in lines):
        return "has ignored files (an .env or local data, say), which removing would delete"
    if lines:
        return "has uncommitted or untracked work"
    return None


def why_kept(db: DB, repo: str, w: dict, live: list[str], now: float, archived_at: float | None = None) -> str | None:
    """None if the worktree can go; otherwise the reason it stays, in a few words. A check that fails keeps it.
    With `archived_at` it is an archived worktree (its record proves it is ours) that must not have been used since."""
    try:
        return _why_kept(db, repo, w, live, now, archived_at)
    except Exception as e:                  # one odd worktree never stops the survey of the rest
        return f"could not be checked ({type(e).__name__})"


def _why_kept(db: DB, repo: str, w: dict, live: list[str], now: float, archived_at: float | None = None) -> str | None:
    path = os.path.realpath(w["path"])
    if archived_at is None and os.path.isdir(path) and not _ours(db, path):
        return "not the worktree Nightdesk made (another was made at the same path)"
    if not os.path.isdir(path):
        return "folder is gone (git worktree prune tidies that)"
    if w.get("locked"):
        return "locked"
    if UNREAD in live:
        return _unknown_text(live)
    if any(c == path or c.startswith(path + os.sep) for c in live):
        return "a session is running in it"
    if any(os.path.realpath(d["cwd"] or "") in (path,) or os.path.realpath(d["cwd"] or "").startswith(path + os.sep)
           for d in db.query("SELECT cwd FROM standing")):
        return "a desk works in it"                     # a stopped desk is restored there
    # a night job is disabled while it waits for its day, so any night job counts, and every upkeep tick
    if any(_inside(j["target"], path) for j in db.query("SELECT target FROM jobs WHERE (enabled=1 AND kind='launch')"
                                                          " OR kind='night'")):
        return "a launch or night routine starts there"
    if any(_inside(u["cwd"], path) for u in db.query("SELECT cwd FROM upkeep")):
        return "weekly upkeep is ticked for it"
    if any(_inside(p["cwd"], path) for p in db.query("SELECT cwd FROM plans WHERE started_session_id IS NULL")):
        return "an Up next card would start there"
    last = last_use(db, path)            # read before git status, which may refresh the index
    dirty = _status_reason(path)
    if dirty:
        return dirty
    gd = _git(path, "rev-parse", "--absolute-git-dir")
    if gd is None:
        return "git could not find its git folder"
    if os.path.isdir(os.path.join(gd, "modules")):
        return "its git folder holds submodule data (modules/), which git removes only by force"
    busy = [n for n in IN_PROGRESS if os.path.lexists(os.path.join(gd, n))]
    if busy:                              # a rebase's autostash lives only in its own folder, for one
        return f"a git operation is in progress in it ({busy[0]})"
    hidden = _hidden(path)
    if hidden:
        return hidden
    branch, working = w.get("branch"), _working_branch(repo)
    review_wt = (branch or "").startswith("review/")
    if not working:
        return "its project's working branch is unknown (no govkit.json branch, no remote default)"
    head = _git(path, "rev-parse", "HEAD")
    if not head:
        return "git could not read its commit"
    lost = _unreachable_reflog(path)
    if lost:
        return lost
    # its commit must already be in the working branch, by commit, not by branch name (a review too: a review
    # worktree sits at a pull request's head, which is only safe to drop once that head is merged)
    ref = f"refs/heads/{working}"         # never a tag or other ref of the same short name
    anc = _run(repo, "merge-base", "--is-ancestor", head, ref)
    if anc is None or anc.returncode not in (0, 1):
        return "git could not compare it with the working branch"
    if anc.returncode == 1:
        ahead = _git(repo, "rev-list", "--count", f"{ref}..{head}")
        return (f"its pull request's head is not merged into {working} yet" if review_wt
                else f"has {ahead or 'unknown'} commit(s) not in {working}")
    if archived_at is not None:          # in the archive: anything since it was moved there keeps it
        used = _archived_use(db, path)
        if used is None:
            return "when it was last used is unknown"
        if used > archived_at + ARCHIVE_SLACK:
            return "used since it was archived"
        return None
    idle = REVIEW_IDLE_DAYS if review_wt else IDLE_DAYS
    if last is None or now - last < idle * 86400:
        return f"used in the last {idle} days"
    return None


AMBIGUOUS = object()


def _workspace_of(db: DB, repo: str, worktree: str | None = None):
    """The workspace of the project a repository belongs to: the nearest project row at or above it, and any project
    registered on a folder inside it, all compared by real path (a row stored through a link still matches).
    AMBIGUOUS when those disagree, so a line is never filed in the wrong workspace."""
    repo = os.path.realpath(repo)
    above, inside = None, []
    for r in db.query("SELECT cwd, workspace_id FROM projects WHERE cwd IS NOT NULL"):
        rp = os.path.realpath(r["cwd"])
        if rp == repo or repo.startswith(rp.rstrip(os.sep) + os.sep):
            if above is None or len(rp) > len(above[0]):
                above = (rp, {r["workspace_id"]})
            elif rp == above[0]:
                above[1].add(r["workspace_id"])      # two rows, one real folder (a link): every one counts
        elif rp.startswith(repo + os.sep):
            inside.append(r["workspace_id"])
    ws = set(inside) | (above[1] if above else set())
    if worktree:                          # a worktree folder (or one inside it) filed on its own counts too
        wt = os.path.realpath(worktree)
        for r in db.query("SELECT cwd, workspace_id FROM projects WHERE cwd IS NOT NULL"):
            rp = os.path.realpath(r["cwd"])
            if rp == wt or rp.startswith(wt + os.sep):
                ws.add(r["workspace_id"])
        # and a session there filed on its own (queries.SESSION_WS's override)
        for r in db.query("SELECT cwd, workspace_id FROM sessions WHERE workspace_id IS NOT NULL AND cwd IS NOT NULL"):
            if _inside(r["cwd"], wt):
                ws.add(r["workspace_id"])
    if len(ws) > 1:
        return AMBIGUOUS
    return ws.pop() if ws else None

def _proc_cwds(db: DB) -> list[str]:
    """The current folder of each live agent process (proven by pid, start time and boot) and of its children and
    grandchildren (a session's shells): a session started elsewhere may have moved into a worktree since."""
    from . import procs
    out, named, others, unknown = [], [], [], False
    # lsof per process on macOS: hung reads must not hold the clock. The limit starts only once something is unknown
    # (the survey is blocked then anyway, and more time only names more), so a readable scan is never cut short.
    deadline, skip_fail_time = None, 0.0  # failed reads of skipped children have their own limit (SCAN_BUDGET of
    # time spent on them alone), so one stray failure never cuts an otherwise readable scan
    # every open run, whatever its session's status: a session being ended is marked killed first, and its process
    # can outlive the wait
    for r in db.query("SELECT r.pid, r.proc_start, r.boot_id, s.status FROM runs r JOIN sessions s USING(session_id)"
                      " WHERE r.ended_at IS NULL"):
        ok = procs.alive(r["pid"], r["proc_start"], r["boot_id"])
        if ok is not True:
            if r["boot_id"] is not None and procs.boot_id() not in (None, r["boot_id"]):
                continue                 # an earlier boot: that process is gone
            st = procs.proc_start(r["pid"])
            if st is not None and r["proc_start"] is not None and st != int(r["proc_start"]):
                continue                 # its pid now belongs to another process: gone
            if (procs.MACOS and r["status"] in ("live", "starting")) or (not procs.MACOS and os.path.exists(f"/proc/{int(r['pid'])}")):
                unknown = True           # there, or cannot tell: its folder is unknown
                others.append("a session's process could not be proven")
            continue
        pids, todo = [], [r["pid"]]
        while todo:                      # every descendant: a job's shell can cd anywhere, at any depth
            if unknown and deadline is None:
                deadline = time.monotonic() + SCAN_BUDGET
            if deadline is not None and time.monotonic() > deadline:   # ps per process on macOS: out of time
                return _unknown(named, others + ["time ran out reading sessions' folders"])
            p = todo.pop()
            pids.append(p)
            if len(pids) > MAX_PROCS:
                unknown = True
                others.append(f"a session has over {MAX_PROCS} processes")
                break
            kids = _children(p)
            if kids is None:
                unknown = True
                others.append("a session's child processes could not be listed")
                break
            todo += [k for k in kids if k not in pids]
        for p in pids:
            if unknown and deadline is None:
                deadline = time.monotonic() + SCAN_BUDGET
            if deadline is not None and time.monotonic() > deadline:   # out of time: the rest are unknown
                return _unknown(named, others + ["time ran out reading sessions' folders"])
            t0 = time.monotonic()
            c = _cwd_of(p)
            comm = _comm_of(p) if c is UNREAD or c is LSOF_FAILED else None
            if c in (UNREAD, LSOF_FAILED) and p != r["pid"] and comm and _skippable(comm):
                if c is LSOF_FAILED:     # hung reads must not add up: the time they took has its own limit
                    skip_fail_time += time.monotonic() - t0
                    if skip_fail_time > SCAN_BUDGET:
                        return _unknown(named, others + ["time ran out: lsof kept failing on skipped processes"])
                continue                 # a known daemon, or one the owner listed, under a session (never the agent)
            if c is LSOF_FAILED:
                unknown = True
                others.append(_lsof_failed(comm, p))
                continue
            if c is UNREAD:
                # one live folder unknown: nothing can be shown to be unused; every one is named, so the owner
                # can fix them all at once rather than one a week
                unknown = True
                if p == r["pid"]:
                    named.append(f"{UNREAD}:{comm or '?'} (pid {p}, {OWN_AGENT})")
                elif comm:
                    named.append(f"{UNREAD}:{comm} (pid {p})")
                else:                    # no name to give: never advised as a setting
                    others.append("a process whose name could not be read")
                continue
            if c:
                out.append(os.path.realpath(c))
    return _unknown(named, others) if unknown else out


def _lsof_failed(comm, pid) -> str:
    """lsof failed on a process: named so the owner knows which, as information only. It is never advised as a
    setting, since nothing says it hides its folder."""
    return f"lsof could not read the folder of {comm} (pid {pid})" if comm else "lsof could not read a process's folder"


def _unknown(named: list[str], others: list[str]) -> list[str]:
    """The unknown marker, every named process, and why anything else is unknown (UNNAMED + the reason): a note that
    names only some must not read as the whole cause."""
    return [UNREAD] + named + [UNNAMED + o for o in dict.fromkeys(others)] + ([] if named or others else [UNNAMED])


UNREAD = "\0unread"
LSOF_FAILED = UNREAD + "!"                # _cwd_of on macOS: lsof itself failed, so nothing says the process hides
UNNAMED = UNREAD + "?"                    # + a reason: something unknown that no process name explains
MAX_PROCS = 2000
MAX_NAMED = 20                            # hidden processes shown in a note; every one is counted and its name advised
SCAN_BUDGET = 60                          # seconds a scan goes on once a folder is unknown (or lsof failed)
IN_PROGRESS = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG",
               "sequencer", "AUTO_MERGE")


def _children(pid: int) -> list[int] | None:
    """Direct children of a process; None when they cannot be read (procs.children says [] for that too)."""
    from . import procs
    if procs.MACOS:
        try:
            out = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        if out.returncode != 0:
            return None
        rows = [ln.split() for ln in out.stdout.splitlines()]
        return [int(a) for a, b in (r for r in rows if len(r) == 2) if b == str(int(pid))]
    try:
        tasks = os.listdir(f"/proc/{int(pid)}/task")
    except FileNotFoundError:
        return []                         # gone
    except OSError:
        return None
    kids = []
    for t in tasks:
        try:
            with open(f"/proc/{int(pid)}/task/{t}/children") as f:
                kids += [int(x) for x in f.read().split()]
        except FileNotFoundError:
            if os.path.isdir(f"/proc/{int(pid)}/task/{t}"):
                return None               # the thread is there but the kernel has no children file
            continue                      # that thread ended
        except (OSError, ValueError):
            return None
    return kids


def _cwd_of(pid: int):
    """A process's current folder; None when it has gone; UNREAD when it is there but its folder cannot be read."""
    from . import procs
    if not procs.MACOS:
        try:
            return os.readlink(f"/proc/{pid}/cwd")
        except FileNotFoundError:
            return None
        except OSError:
            return UNREAD
    try:                                  # macOS has no /proc: lsof names the cwd ('n' field)
        p = subprocess.run(["lsof", "-a", "-p", str(int(pid)), "-d", "cwd", "-Fn"], capture_output=True, text=True,
                           errors="surrogateescape", timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None if procs.proc_start(pid) is None else LSOF_FAILED
    name = next((ln[1:] for ln in p.stdout.splitlines() if ln.startswith("n")), None)
    if name and name.startswith("/"):
        return name
    if procs.proc_start(pid) is None:
        return None
    # hidden only when lsof ran and listed the process without a folder; anything else is lsof failing, never a
    # process to name (naming it would advise skipping an ordinary program)
    listed = p.returncode in (0, 1) and f"p{int(pid)}" in p.stdout.splitlines()
    return UNREAD if listed else LSOF_FAILED


def _live(db: DB) -> list[str]:
    out = [os.path.realpath(r["cwd"]) for r in db.query("SELECT cwd FROM sessions WHERE status IN ('live','starting')"
                                                         " AND cwd IS NOT NULL")] + _proc_cwds(db) + _own_cwds()
    if UNREAD not in out:
        return out
    # a session's own agent may be named only by _own_cwds (its run unproven, or not reached in time): marked here,
    # so the advice is never a setting that cannot skip it and would hide others of that name
    from . import procs
    boot = procs.boot_id()
    runs = set()                          # a pid alone is never proof: its start and boot must agree (or be unreadable)
    for r in db.query("SELECT pid, proc_start, boot_id FROM runs WHERE ended_at IS NULL"):
        if r["boot_id"] is not None and boot is not None and r["boot_id"] != boot:
            continue                      # an earlier boot: that pid is someone else now
        st = procs.proc_start(r["pid"])
        if st is not None and r["proc_start"] is not None and st != int(r["proc_start"]):
            continue                      # reused
        runs.add(str(r["pid"]))
    marked = []
    for c in out:
        m = re.match(re.escape(UNREAD) + r":.* \(pid (\d+)\)$", c) if c.startswith(UNREAD + ":") else None
        marked.append(c[:-1] + f", {OWN_AGENT})" if m and m.group(1) in runs else c)
    return marked


def _own_cwds() -> list[str]:
    """The current folder of every process this user runs, wherever it came from: a nohup or setsid job outlives its
    session and leaves the process tree. Other users' processes cannot work in our worktrees' files unseen by us and
    are skipped. One of ours that will not show its folder is unknown (UNREAD), unless it is a known daemon that hides
    itself (`HIDDEN_DAEMONS`, by its comm); one that has gone is skipped."""
    from . import procs
    uid, out = os.getuid(), []
    if procs.MACOS:
        try:
            p = subprocess.run(["lsof", "-a", "-u", str(uid), "-d", "cwd", "-Fpn"], capture_output=True, text=True,
                               errors="surrogateescape", timeout=20)
        except (OSError, subprocess.SubprocessError):
            return _unknown([], ["lsof could not list processes' folders"])
        if p.returncode not in (0, 1):
            return _unknown([], ["lsof could not list processes' folders"])
        seen, pid = {}, None                  # -Fpn: a "p<pid>" line, then "n<folder>"
        for ln in p.stdout.splitlines():
            if ln.startswith("p"):
                pid = ln[1:]
            elif ln.startswith("n") and pid and ln[1:].startswith("/"):
                # only a path is a folder: lsof writes an error ("cwd|rtd info error: ...") where it cannot read one,
                # and that process is left for the re-read below, never counted as somewhere else
                seen[pid] = os.path.realpath(ln[1:])
        try:                                  # every process of ours; one lsof did not show is unknown
            ps = subprocess.run(["ps", "-U", str(uid), "-o", "pid=,comm="], capture_output=True, text=True,
                                errors="surrogateescape", timeout=20)
        except (OSError, subprocess.SubprocessError):
            return _unknown([], ["ps could not list processes"])
        if ps.returncode != 0:
            return _unknown([], ["ps could not list processes"])
        missing = []
        for ln in ps.stdout.splitlines():
            parts = ln.strip().split(None, 1)
            if not parts or parts[0] in seen or parts[0] == str(os.getpid()):
                continue
            comm = os.path.basename(parts[1]) if len(parts) > 1 else None
            if comm and (_skippable(comm) or comm in ("ps", "lsof")):
                continue
            if procs.proc_start(int(parts[0])) is None:
                continue                      # gone since
            missing.append((parts[0], comm))
        if p.returncode == 1 and (not seen or len(missing) > len(seen)):
            # lsof gave up part way: the missing ones are lsof's failure, not processes hiding their folders, and
            # naming them would advise skipping ordinary programs
            return _unknown([], ["lsof could not read most processes' folders"])
        named, others = [], []
        deadline = None                   # one lsof each, 10 s timeout: from the first unknown, hung ones stop
        for pid_s, comm in missing:       # each one lsof left out, read again on its own before it is named
            if deadline is None and (named or others):
                deadline = time.monotonic() + SCAN_BUDGET   # a healthy re-read is never cut
            if deadline is not None and time.monotonic() > deadline:
                others.append("time ran out reading processes' folders")
                break
            c = _cwd_of(int(pid_s))
            if c is None:
                continue                  # gone since
            if c is LSOF_FAILED:
                others.append(_lsof_failed(comm, pid_s))
                continue
            if c is not UNREAD:
                seen[pid_s] = os.path.realpath(c)
            elif comm:
                named.append(f"{UNREAD}:{comm} (pid {pid_s})")
            else:
                others.append("a process whose name could not be read")
        return _unknown(named, others) if named or others else list(seen.values())
    try:
        pids = [n for n in os.listdir("/proc") if n.isdigit()]
    except OSError:
        return _unknown([], ["the process list could not be read"])
    named, others, unknown = [], [], False
    for n in pids:
        try:
            if os.stat(f"/proc/{n}").st_uid != uid:
                continue
            out.append(os.path.realpath(os.readlink(f"/proc/{n}/cwd")))
        except FileNotFoundError:
            continue                      # ended meanwhile
        except OSError:
            try:
                comm = open(f"/proc/{n}/comm", errors="replace").read().strip()   # cut at 15 bytes: maybe mid-character
            except FileNotFoundError:
                continue
            except OSError:
                unknown = True            # nameless: still unknown, and the rest are still named
                others.append("a process whose name could not be read")
                continue
            if not comm:                  # a blank name (prctl, or only spaces): nothing to name or advise
                unknown = True
                others.append("a process whose name could not be read")
                continue
            if _skippable(comm):
                continue                  # a known daemon that hides itself, or one the owner listed
            named.append(f"{UNREAD}:{comm} (pid {n})")   # its folder is unknown: nothing can be shown unused
            unknown = True
    return _unknown(named, others) if unknown else out


def _skippable(comm: str) -> bool:
    return comm in HIDDEN_DAEMONS or comm in _skip_setting()


def _comm_of(pid: int) -> str | None:
    """A process's name as /proc/PID/comm (Linux) or ps (macOS) gives it; None when it cannot be read."""
    from . import procs
    if not procs.MACOS:
        try:
            return open(f"/proc/{int(pid)}/comm", errors="replace").read().strip() or None
        except (OSError, ValueError):
            return None
    try:
        p = subprocess.run(["ps", "-o", "comm=", "-p", str(int(pid))], capture_output=True, text=True,
                           errors="surrogateescape", timeout=10)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    name = p.stdout.strip()
    return os.path.basename(name) if p.returncode == 0 and name else None


def _skip_setting() -> tuple[str, ...]:
    """`[worktrees] skip_processes` in config.toml: the owner's own processes that hide their folder."""
    try:
        from . import config, paths
        return config.load(paths.config_dir()).worktree_skip_processes
    except (OSError, ValueError, SystemExit):
        return ()


HIDDEN_DAEMONS = {"ssh-agent", "gpg-agent", "systemd", "(sd-pam)"}


def _ended(db: DB, path: str) -> int:
    """Ended sessions that worked in this folder: Claude Code resumes a conversation only from its own folder, so
    once the worktree is gone they cannot be resumed."""
    n = 0
    for r in db.query("SELECT cwd FROM sessions WHERE status NOT IN ('live','starting') AND cwd IS NOT NULL"):
        c = os.path.realpath(r["cwd"])
        n += c == path or c.startswith(path + os.sep)
    return n


def _own_branch(db: DB, w: dict) -> str | None:
    """The agent/... branch Nightdesk created with this worktree, if the worktree is still on it; else None."""
    r = db.query("SELECT branch FROM worktrees WHERE path=?", (w["path"],))
    b = r[0]["branch"] if r else None
    return b if b and b.startswith("agent/") and b == w.get("branch") else None


def _declined(db: DB) -> dict:
    """Worktrees the owner said NO to removing: path -> (item, its last use when listed). Not offered again until
    used since, so a NO is not asked again every Sunday."""
    out: dict = {}
    for k in db.query("SELECT key, value FROM kv WHERE key LIKE 'worktree_survey_%' ORDER BY key"):
        try:
            n = int(k["key"].rsplit("_", 1)[-1])
            # a NO stays a NO when the line is closed afterwards (`nd board done N` keeps the answer)
            if not db.query("SELECT 1 FROM items WHERE id=? AND state IN ('answered','done') AND answer='no'", (n,)):
                continue
            for w in json.loads(k["value"]):
                old = out.get(w["path"])
                if old is None or n > old[0]:
                    out[w["path"]] = (n, w.get("last"))
        except (ValueError, KeyError, TypeError):
            continue                      # a row it cannot read declines nothing: the worktree is asked about again
    return out


def _pending(db: DB) -> bool:
    """An earlier survey line not settled: open, parked, or answered YES and never acted on."""
    for k in db.query("SELECT key FROM kv WHERE key LIKE 'worktree_survey_%'"):
        n = int(k["key"].rsplit("_", 1)[-1])
        it = db.query("SELECT state, answer FROM items WHERE id=?", (n,))
        if not it:
            continue
        if it[0]["state"] in ("open", "parked"):
            return True
        if it[0]["state"] == "answered" and it[0]["answer"] == "yes" and not db.query("SELECT 1 FROM kv WHERE key IN (?, ?)",
                                                      (f"worktree_pruned_{n}", f"worktree_tried_{n}")):
            return True
    return False


SAME_WORKTREE = 300                       # worktrees.create writes its row right after `git worktree add`
CLOCK_SLACK = 5


def _ours(db: DB, path: str) -> bool:
    """The worktree at this path is the one Nightdesk made, not another made later at the same path: git writes its
    admin folder's `commondir` once, when the worktree is added, so its time matches the row's created_at."""
    from datetime import datetime
    r = db.query("SELECT created_at FROM worktrees WHERE path=?", (os.path.realpath(path),)) or \
        db.query("SELECT created_at FROM worktrees WHERE path=?", (path,))
    gd = _git(path, "rev-parse", "--absolute-git-dir")
    if not r or not gd:
        return False
    try:
        made = datetime.fromisoformat(r[0]["created_at"].replace("Z", "+00:00")).timestamp()
        added = os.stat(os.path.join(gd, "commondir")).st_mtime
    except (OSError, ValueError, AttributeError):
        return False
    # added before the row, and not long before: one added again later at that path is always newer than the row
    return -CLOCK_SLACK <= made - added <= SAME_WORKTREE


def survey(db: DB, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    live = _live(db)
    declined = _declined(db)
    gone, kept = [], []
    ours = {r["path"] for r in db.query("SELECT path FROM worktrees")}
    failed = []
    for repo in sorted({os.path.realpath(r["repo"]) for r in db.query("SELECT repo FROM worktrees")}):
        if not os.path.isdir(repo):
            continue
        linked = _linked(repo)
        if linked is None:
            failed.append(repo)          # git could not list them: not the same as having none
            continue
        listed = {os.path.realpath(w["path"]) for w in linked}
        with db as conn:                 # a row git no longer lists is gone: its path may be reused by the owner
            for r in conn.execute("SELECT path FROM worktrees WHERE repo IN (?, ?)", (repo, repo)).fetchall():
                if os.path.realpath(r[0]) not in listed and not os.path.lexists(r[0]):
                    conn.execute("DELETE FROM worktrees WHERE path=?", (r[0],))
        for w in linked:
            if os.path.realpath(w["path"]) not in ours or not _ours(db, w["path"]):
                continue                 # only worktrees Nightdesk made: never the owner's own, never a release branch
            why = why_kept(db, repo, w, live, now)
            path = os.path.realpath(w["path"])
            row = {"repo": repo, "path": path, "branch": w.get("branch"), "last": last_use(db, path),
                   "ended": _ended(db, path)}
            d = declined.get(path)
            if not why and d and (row["last"] or 0) <= (d[1] or 0) + 1:
                why = f"you said no to removing it (item {d[0]}); it is offered again once it is used"
            (kept if why else gone).append({**row, "why": why} if why else row)
    return {"remove": gone, "kept": kept, "failed": failed, "unread": UNREAD in live,
            "unread_by": _blockers(live), "unread_others": _others(live) if UNREAD in live else []}


def post(db: DB, now: float | None = None) -> int | None:
    """Clock: on Sunday from noon, one board decision listing the worktrees that can go, if any. The week is claimed
    only once the survey has finished. A repository git cannot list is tried again on the next `FAIL_TRIES` ticks
    (often a passing lock); after that the line lists what could be read and names the repositories that could not."""
    from . import weekly
    try:
        _retry_notes(db)
    except Exception:
        import logging
        logging.getLogger("nightdesk").exception("worktree survey notes not retried")
    if not weekly.due(db, "worktrees", now, claim=False):
        return None
    if _pending(db):
        weekly.due(db, "worktrees", now)  # an earlier line is still open: this week is skipped, not asked again
        return None                       # on every tick after the owner answers it on Sunday afternoon
    s = survey(db, now)
    if s["failed"] or s.get("unread"):
        t = datetime.fromtimestamp(time.time() if now is None else now).isocalendar()
        key = f"worktree_fails_{t[0]}-W{t[1]:02d}"
        from .clock import get
        tries = int(get(db, key) or 0) + 1
        with db as conn:
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (key, str(tries)))
        if tries < FAIL_TRIES:
            return None                   # try again next tick
    if not weekly.due(db, "worktrees", now):            # claim it now (compare-and-set): another tick may have won
        return None
    # one line per workspace, so a private workspace's worktrees are never listed beside another's
    groups: dict = {}
    for kind in ("remove", "kept"):
        for w in s[kind]:
            ws = _workspace_of(db, w["repo"], w["path"])
            if ws is AMBIGUOUS:
                if kind == "remove":
                    w = {**w, "why": "its project's folders are filed in different workspaces"}
                    kind_to = "kept"
                else:
                    kind_to = kind
                groups.setdefault(AMBIGUOUS, {"remove": [], "kept": [], "failed": []})[kind_to].append(w)
            else:
                groups.setdefault(ws, {"remove": [], "kept": [], "failed": []})[kind].append(w)
    for repo in s.get("failed") or []:
        ws = _workspace_of(db, repo)
        groups.setdefault(ws, {"remove": [], "kept": [], "failed": []})["failed"].append(repo)
    first, lined = None, set()            # the workspaces that actually got a line
    for ws, g in groups.items():
        if ws is AMBIGUOUS or not g["remove"]:
            continue                      # nothing to offer there
        try:
            item = _post_line(db, g, ws)
        except Exception:
            if lined:
                _blocked_notes(db, s, groups, now, lined)   # the week stays claimed: its notes must not be lost
                raise
            # No line was written: the week is given back and tried on the next tick. The notes wait, since that tick
            # may write the line, until the board has refused it FAIL_TRIES times (each note is still written once).
            # Any error here writes the notes now rather than risk a silent week; _blocked_notes never raises.
            import logging
            refusals = FAIL_TRIES
            try:
                weekly.release(db, "worktrees", now)
            except Exception:
                logging.getLogger("nightdesk").exception("worktree survey week not given back")
            else:
                try:
                    refusals = _count_refusal(db, now)
                except Exception:
                    logging.getLogger("nightdesk").exception("worktree survey refusal not counted")
                    refusals = FAIL_TRIES
            if refusals >= FAIL_TRIES:
                _blocked_notes(db, s, groups, now, lined)
            raise
        lined.add(ws)
        first = first or item
    _blocked_notes(db, s, groups, now, lined)   # after the decisions; a refused note never stops them
    return first


OWN_AGENT = "a session's own agent"


def _blockers(live: list[str]) -> list[str]:
    """Every process named as hiding its folder, once each by pid: a session's own agent is also one of this user's
    processes: the real name and the session's-agent mark are both kept."""
    by_pid: dict = {}
    for c in live:
        if not c.startswith(UNREAD + ":"):
            continue
        who = c[len(UNREAD) + 1:]
        m = re.search(r"\(pid (\d+)", who)
        key = m.group(1) if m else who
        old = by_pid.get(key)            # a session's own agent is also one of this user's processes
        by_pid[key] = who if old is None else _merge(old, who)
    return list(by_pid.values())


def _merge(old: str, new: str) -> str:
    """One pid named twice: a real name over "?", and the session's-agent mark kept from either."""
    nameless = lambda w: w.startswith("?") or w.startswith(" ") or w.startswith("(")
    name = new if not nameless(new) else old
    if OWN_AGENT in (old + new) and OWN_AGENT not in name:
        name = name.rsplit(")", 1)[0] + f", {OWN_AGENT})"
    return name


def _others(live: list[str]) -> list[str]:
    """Why something is unknown beyond the named processes; a bare unknown with nothing named is one such reason."""
    out = [c[len(UNNAMED):] for c in live if c.startswith(UNNAMED)]
    out = [o for o in dict.fromkeys(out) if o]
    if not out and UNREAD in live and (any(c == UNNAMED for c in live) or not _blockers(live)):
        out = ["a live session's current folder could not be read"]
    return out


def _unknown_text(live: list[str], when: str = "") -> str:
    """Why nothing can be shown unused: every named process, then anything else that could not be read."""
    who, others = _blockers(live), _others(live)
    parts = []
    if len(who) == 1:
        parts.append(f"process {who[0]} hid its current folder{when}" if when else
                     f"process {who[0]} hides its current folder")
    elif who:
        parts.append(f"processes {_listed(who)} " + (f"hid their current folders{when}" if when else
                                                       "hide their current folders"))
    if others:
        parts.append(("also " if who else "") + _listed(others, sep="; ") + when)
    text = "; ".join(parts) or "a live session's current folder could not be read" + when
    return text + (", so nothing can be shown unused; " + _unread_fix(who) if who else "")


def _listed(who: list[str], most: int = 10, sep: str = ", ") -> str:
    more = len(who) - most
    return sep.join(who[:most]) + (f" and {more} more" if more > 0 else "")


def _unread_fix(who) -> str:
    """What the owner can do about processes that hide their folders: the setting only where it applies, with the
    exact names to add."""
    if isinstance(who, str):
        who = [who]
    who = who or []
    agents = [w for w in who if OWN_AGENT in w]
    names = sorted({w.split(" (pid", 1)[0].strip() for w in who if OWN_AGENT not in w} - {"?", ""})
    fixes = []
    if agents:
        fixes.append(("end or restart that session" if len(agents) == 1 else "end or restart those sessions")
                     + " (the setting never skips a session's own agent)")
    if names:
        listed = ", ".join(f'"{n}"' for n in names)
        fixes.append(("if it never works in a worktree, add its name" if len(names) == 1 else
                      "if they never work in a worktree, add their names") + f" ({listed}) to [worktrees] "
                     "skip_processes in config.toml")
    return "; ".join(fixes) if fixes else "it is tried again next Sunday"


def _blocked_notes(db: DB, s: dict, groups: dict, now: float | None, lined: set = frozenset()) -> None:
    """Never a silent week: once the retries are spent, say on the board what held the survey back. Each note is
    written once a week (a kv marker per note, set as it is written); one that is refused is skipped and logged,
    never stopping the decision lines or the others. A repository git could not list gets a note unless its
    workspace's line was written (`lined`): that line names it. Paths go in the detail, filed in their own workspace; a
    repository filed in two workspaces is mentioned without its path."""
    import logging
    t = datetime.fromtimestamp(time.time() if now is None else now).isocalendar()
    week = f"{t[0]}-W{t[1]:02d}"
    notes = []
    if s.get("unread") and (s["kept"] or s["remove"]):  # only when it actually held a worktree back
        who = s.get("unread_by") or []
        if isinstance(who, str):
            who = [who]
        others = s.get("unread_others") or []
        fix = _unread_fix(who)
        notes.append(("unread", None, "The Sunday worktree survey offered nothing this week: "
                      + ("a running process hides its current folder" if len(who) == 1 else
                         f"{len(who)} running processes hide their current folders" if who else
                         "it could not tell which folders running processes are in")
                      + (", and others could not be read" if who and others else "") + ". Nothing was removed.",
                      (f"The process: {who[0]}. " if len(who) == 1 else
                       f"The processes: {_listed(who, MAX_NAMED)}. " if who else "")
                      + (f"Also: {_listed(others, MAX_NAMED, '; ')} (tried again next Sunday). " if who and others else
                         f"Why: {_listed(others, MAX_NAMED, '; ')}. " if others else "")
                      + fix[0].upper() + fix[1:] + "."))
    for ws, g in groups.items():
        if g["failed"] and ws not in lined:
            n, private = len(g["failed"]), ws is AMBIGUOUS
            notes.append((f"failed-{'x' if private else ws}", None if private else ws,
                          f"The Sunday worktree survey could not list the worktrees of {n} "
                          f"repositor{'ies' if n != 1 else 'y'} (git did not answer three times). Nothing there was "
                          "removed; it is tried again next Sunday.",
                          "Its folders are filed in more than one workspace, so it is not named here: see nd worktrees."
                          if private else "\n".join(g["failed"])))
    for name, ws, summary, detail in notes:
        detail = detail.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
        claimed = False
        try:
            if not _claim_note(db, f"worktree_note_{week}_{name}"):
                continue                  # claimed first, so a later tick never writes it twice
            claimed = True
            board.add(db, "note", summary, by="board", workspace_id=ws, detail=detail)
        except Exception:
            logging.getLogger("nightdesk").exception("worktree survey note %s not written", name)
            if claimed and not leaks.find(summary + "\n" + detail):
                # refused: kept to try again on the next ticks (_retry_notes); never one refused as key-shaped, which
                # would be refused again and must never be stored
                try:
                    with db as conn:
                        conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)",
                                     (f"worktree_retry_note_{week}_{name}",
                                      json.dumps({"ws": ws, "summary": summary, "detail": detail, "tries": 1,
                                                  "kept_at": ledger.now_iso()})))
                except Exception:
                    logging.getLogger("nightdesk").exception("worktree survey note %s not kept for a retry", name)


NOTE_TRIES = 3                            # a refused note is tried this many times in all, one per tick


def _retry_notes(db: DB) -> None:
    """Clock: write the survey notes the board refused, one try per tick, up to NOTE_TRIES in all; then give up
    and log it (a note the board always refuses must not be tried forever)."""
    import logging
    for k in db.query("SELECT key, value FROM kv WHERE key LIKE 'worktree_retry_note_%'"):
        try:
            n = json.loads(k["value"])
            if n.get("kept_at") and db.query(    # the same note: summary, detail and workspace all match
                    "SELECT 1 FROM items WHERE kind='note' AND created_by='board' AND summary=? AND detail IS ?"
                    " AND workspace_id IS ? AND created_at>=?",
                    (n["summary"].strip(), (n["detail"] or "").strip() or None, n["ws"], n["kept_at"])):
                with db as conn:          # already written (a restart between writing it and forgetting it)
                    conn.execute("DELETE FROM kv WHERE key=?", (k["key"],))
                continue
            board.add(db, "note", n["summary"], by="board", workspace_id=n["ws"], detail=n["detail"])
        except Exception:
            try:
                n = json.loads(k["value"])
                tries = int(n.get("tries", 1)) + 1
            except (ValueError, TypeError, AttributeError):
                n, tries = {}, NOTE_TRIES
            logging.getLogger("nightdesk").exception("worktree survey note %s refused again (%d of %d)", k["key"],
                                                     tries, NOTE_TRIES)
            with db as conn:
                if tries >= NOTE_TRIES:
                    conn.execute("DELETE FROM kv WHERE key=?", (k["key"],))
                else:
                    conn.execute("UPDATE kv SET value=? WHERE key=?", (json.dumps({**n, "tries": tries}), k["key"]))
            continue
        with db as conn:
            conn.execute("DELETE FROM kv WHERE key=?", (k["key"],))

def _count_refusal(db: DB, now: float | None) -> int:
    """How many times this week the board refused the survey's first line, counting this one."""
    t = datetime.fromtimestamp(time.time() if now is None else now).isocalendar()
    key = f"worktree_line_fails_{t[0]}-W{t[1]:02d}"
    from .clock import get
    n = int(get(db, key) or 0) + 1
    with db as conn:
        conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (key, str(n)))
    return n


def _claim_note(db: DB, key: str) -> bool:
    with db as conn:
        return conn.execute("INSERT OR IGNORE INTO kv(key, value) VALUES (?, '1')", (key,)).rowcount == 1


def _post_line(db: DB, s: dict, ws) -> int:
    rm = s["remove"][:MAX_LISTED]
    ended = sum(w["ended"] for w in rm)
    branches = [w for w in rm if _own_branch(db, w)]
    detail = ("Each was made by Nightdesk, is clean (nothing uncommitted, untracked, ignored or hidden from git), has its "
              "commit already in its project's working branch, has no session or desk in it, and has not changed for a "
              "week (two days for a review worktree). On YES, `nd worktrees prune --item N` checks each again and moves "
              f"it to an archive folder beside it (`{ARCHIVE_DIR}`, `git worktree move`: its files, refs and "
              f"history stay). A Sunday {ARCHIVE_DAYS} days later checks it all again and deletes it with `git worktree "
              "remove` (never --force)"
              + (f", then `git branch -d` on the {len(branches)} agent/... branch{'es' if len(branches) != 1 else ''} "
                 "Nightdesk created with them (merged only). Other branches stay." if branches else
                 ". No branch is deleted.")
              + (f"\n\n{ended} ended session{'s' if ended != 1 else ''} worked in these folders. Claude Code resumes a "
                 "conversation only from its own folder, so they cannot be resumed once it is archived (on YES), unless "
                 "the worktree is moved back."
                 if ended else "")
              + "\n\n" + "\n".join(f"- {w['path']} ({w['branch'] or 'detached'})"
                                     + (f", {w['ended']} ended session{'s' if w['ended'] != 1 else ''}" if w["ended"] else "")
                                     for w in rm)
              + (f"\n\nKept: " + "; ".join(f"{os.path.basename(k['path'])}: {k['why']}"
                 for k in s["kept"][:10]) if s["kept"] else "")
              + (f"\n\nNot surveyed (git could not list its worktrees): " + ", ".join(s["failed"])
                 if s.get("failed") else ""))
    detail = detail.encode("utf-8", "surrogateescape").decode("utf-8", "replace")   # git's undecodable names
    n = len(rm)
    item = board.add(db, "decision", f"Archive {n} old worktree{'s' if n != 1 else ''} Nightdesk made, to be deleted "
                     f"after {ARCHIVE_DAYS} days "
                     "(clean, merged, unused for a week)?",
                     workspace_id=ws,
                     by="board", detail=detail, recommendation="Yes",
                     reasoning="Nothing in them is unsaved or unmerged." + (
                         " Their ended sessions cannot be resumed once the worktrees are archived, on YES." if ended else ""))
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?, ?)", (f"worktree_survey_{item}", json.dumps(rm)))
    return item


def prune(db: DB, data, item: int, caller: str, now: float | None = None) -> list[str]:
    """`nd worktrees prune --item N`: after the owner's YES, move each listed worktree, checked again, to the archive
    (`git worktree move`: its files, refs and reflogs stay); `sweep` deletes it `ARCHIVE_DAYS` later, checked again."""
    from . import weekly
    r = db.query("SELECT value FROM kv WHERE key=?", (f"worktree_survey_{item}",))
    if not r:
        raise Refused(f"Board item {item} is not a worktree survey.")
    weekly.yes_ok(db, item, caller, f"worktree_pruned_{item}", "removes worktrees")
    weekly.mark_used(db, f"worktree_tried_{item}", caller)       # acted on, even if this run is cut short
    now = time.time() if now is None else now
    it = db.query("SELECT workspace_id FROM items WHERE id=?", (item,))
    ws = it[0]["workspace_id"] if it else None
    said, blocked = [], None
    for w in json.loads(r[0]["value"]):
        if blocked:                      # blocked twice in a row: lasting; the rest are held without a slow rescan
            said.append(f"Kept {w['path']}: {blocked}.")
            continue
        live = _live(db)                 # again for each: removals are slow
        if UNREAD in live:
            live = _live(db)             # one more look for this same worktree: a passing failure must not keep it
        if UNREAD in live:
            blocked = _unknown_text(live)
        linked = _linked(w["repo"])
        listed = {x.get("path") and os.path.realpath(x["path"]): x for x in linked or []}
        cur = listed.get(w["path"])
        why = ("git could not list its repository's worktrees" if linked is None else
               "no longer a worktree of its repository" if cur is None else why_kept(db, w["repo"], cur, live, now))
        if why and not why.startswith("used in the last"):      # the week counted when it was listed
            said.append(f"Kept {w['path']}: {why}.")
            continue
        if w.get("last") is not None and (last_use(db, w["path"]) or 0) > w["last"] + 1:
            said.append(f"Kept {w['path']}: it was used again after it was listed.")
            continue
        now_live = _live(db)
        if UNREAD in now_live:
            now_live = _live(db)         # one more look, as above
        if UNREAD in now_live:
            blocked = _unknown_text(now_live, " just before removing")
            said.append(f"Kept {w['path']}: {blocked}.")
            continue
        if any(_inside(c, w["path"]) for c in now_live):
            said.append(f"Kept {w['path']}: a session started in it while it was being checked.")
            continue                     # read once more after the slow git checks, just before removing
        dirty = _status_reason(w["path"])          # again, last: a file made during the slower checks
        if dirty:
            said.append(f"Kept {w['path']}: {dirty} (seen just before removing).")
            continue
        b = _own_branch(db, {**w, "branch": cur.get("branch")})     # read before its row goes
        dest = _archive_path(w["repo"], w["path"])
        with db as conn:                 # recorded before the move, so a crash or timeout after git's rename never
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (ARCHIVED + dest, json.dumps(  # loses it
                {"repo": w["repo"], "was": w["path"], "branch": b, "at": now, "item": item, "ws": ws})))
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            p = subprocess.run(["git", "-C", w["repo"], "worktree", "move", w["path"], dest], capture_output=True,
                               text=True, errors="replace", timeout=REMOVE_TIMEOUT)
            ok = p.returncode == 0
            err = (p.stderr.strip().splitlines() or [""])[-1][:200]
        except subprocess.TimeoutExpired:
            said.append(f"Kept {w['path']}: moving it took over {REMOVE_TIMEOUT // 60} minutes and was stopped. Look at "
                        f"it and at {dest} before the next survey.")
            continue
        except OSError as e:
            ok, err = False, str(e)[:200]
        if not ok:
            said.append(f"Kept {w['path']}: git would not move it" + (f" ({err})." if err else "."))
            if not os.path.lexists(dest):
                with db as conn:         # nothing was moved: no record (the sweep drops a stray one anyway)
                    conn.execute("DELETE FROM kv WHERE key=?", (ARCHIVED + dest,))
            continue
        with db as conn:                 # the record, written above, lets the sweep find it and proves it is ours
            conn.execute("DELETE FROM worktrees WHERE path=?", (w["path"],))
        said.append(f"Archived {w['path']} to {dest}; it is deleted no sooner than {deletion_day(now)}, once it is "
                    "checked again.")
        control.log_action(data, f"worktree archived {w['path']!r} to {dest!r} (board item {item}, by {caller})")
    moved = [x for x in said if x.startswith("Archived")]
    if moved:
        weekly.mark_used(db, f"worktree_pruned_{item}", caller)  # used only once something was moved
    _report(db, f"Old worktrees: {len(moved)} moved to the archive, {sum(x.startswith('Kept') for x in said)} kept.",
            (f"They are deleted no sooner than {deletion_day(now)} ({ARCHIVE_DAYS} days or more, on a Sunday), after the "
             "same checks; until then each is a "
             "working folder with its git history (`nd worktrees` lists them).\n\n" if moved else "") + "\n".join(said),
            ws, follows=item)
    return said


REPORT_MAX = board.MAX_TEXT - 500       # room for the line that says how many were left out


def _capped(detail: str) -> str:
    """Whole lines up to the board's limit, then how many were left out: a long report is shortened, never refused."""
    if len(detail) <= REPORT_MAX:
        return detail
    lines, out, size = detail.split("\n"), [], 0
    for ln in lines:
        if size + len(ln) + 1 > REPORT_MAX:
            break
        out.append(ln)
        size += len(ln) + 1
    left = len(lines) - len(out)
    return "\n".join(out) + f"\n... and {left} more line{'s' if left != 1 else ''} (nd worktrees and the actions log have them all)."


def _report(db: DB, summary: str, detail: str, ws, follows: int | None = None) -> None:
    """A Done line for prune or the sweep: counts in the summary (it has a length limit), paths in the detail. A
    refused one is logged and kept for `_retry_notes` (as a note), never raised after work was done."""
    import logging
    detail = _capped(detail.encode("utf-8", "surrogateescape").decode("utf-8", "replace"))
    try:
        board.add(db, "task", summary, by="board", done=True, follows=follows, workspace_id=ws, detail=detail)
        return
    except Exception:
        logging.getLogger("nightdesk").exception("worktree report not written: %s", summary)
    if leaks.find(summary + "\n" + detail):
        return                            # refused as key-shaped: never stored
    try:
        with db as conn:
            conn.execute("INSERT INTO kv(key, value) VALUES (?, ?)", (f"worktree_retry_note_report-{time.time_ns()}",
                         json.dumps({"ws": ws, "summary": summary, "detail": detail, "tries": 1,
                                     "kept_at": ledger.now_iso()})))
    except Exception:
        logging.getLogger("nightdesk").exception("worktree report not kept for a retry: %s", summary)


ARCHIVED = "worktree_archived:"
ARCHIVE_DAYS = 30
ARCHIVE_DIR = ".nightdesk-archive"
ARCHIVE_SLACK = 300                       # seconds: the move itself, and clocks a little apart


def deletion_day(at: float) -> str:
    """The first day the sweep can delete a worktree archived at `at`: the Sunday on which it is `ARCHIVE_DAYS` old
    (the sweep runs all that Sunday from noon, and age counts to the second), else the Sunday after. Never earlier
    than the day it names."""
    from datetime import timedelta
    from . import weekly
    d = datetime.fromtimestamp(at + ARCHIVE_DAYS * 86400)
    days = (weekly.DAY - d.weekday()) % 7
    return (d + timedelta(days=days)).strftime("%A %Y-%m-%d")


def _archive_path(repo: str, path: str) -> str:
    """Beside the worktree itself (the same file system, so git moves it in place, wherever it was made):
    <worktree's parent>/.nightdesk-archive/<name>, numbered when that name is taken."""
    base = os.path.join(os.path.dirname(os.path.realpath(path)), ARCHIVE_DIR)
    dest = os.path.join(base, os.path.basename(path))
    n = 2
    while os.path.lexists(dest):
        dest = os.path.join(base, f"{os.path.basename(path)}-{n}")
        n += 1
    return dest


def archived(db: DB) -> list[tuple[str, dict]]:
    """Every archived worktree's path and record (repo, was, branch, at, item, ws); a record that cannot be read is
    listed with an empty record, so it is shown and never deleted."""
    out = []
    for k in db.query("SELECT key, value FROM kv WHERE key LIKE ? ORDER BY key", (ARCHIVED + "%",)):
        try:
            v = json.loads(k["value"])
            if not isinstance(v, dict):
                v = {}
        except ValueError:
            v = {}
        out.append((k["key"][len(ARCHIVED):], v))
    return out


def sweep(db: DB, data, now: float | None = None) -> list[str]:
    """Clock, Sundays: delete archived worktrees `ARCHIVE_DAYS` after they were moved (the owner's YES on the survey
    line covered it, and its Done line said when). Each is checked again first, as in the survey, and must not have
    been used since it was archived; `git worktree remove` without --force; a refusal or a reason keeps it and says
    so. Then `git branch -d` on the agent/... branch recorded when it was archived, only if it is still on it."""
    from . import weekly
    now = time.time() if now is None else now
    due = [(d, v) for d, v in archived(db)
           if v.get("repo") and isinstance(v.get("at"), (int, float)) and now - v["at"] >= ARCHIVE_DAYS * 86400]
    if not due or not weekly.due(db, "worktree_archive", now):
        return []
    said, by_ws = [], {}
    for dest, v in due:
        said_one = _sweep_one(db, data, dest, v, now)
        said.append(said_one)
        by_ws.setdefault(_sweep_workspace(db, dest, v), []).append(said_one)
    for ws, lines in by_ws.items():       # one line per workspace, as the survey
        summary = (f"Archived worktrees: {sum(x.startswith('Deleted') for x in lines)} deleted after {ARCHIVE_DAYS} days,"
                   f" {sum(x.startswith('Kept') for x in lines)} kept.")
        if ws is AMBIGUOUS:               # filed in two workspaces, or nowhere it can be checked: no paths
            _report(db, summary, "Their folders are not named here, since where they are filed could not be settled "
                    "(two workspaces, or a project that no longer matches): see nd worktrees.", None)
        else:
            _report(db, summary, "\n".join(lines), ws)
    return said


def _sweep_workspace(db: DB, dest: str, v: dict):
    """Where an archived worktree's Done line goes, with its paths: every workspace it could belong to (the project's
    now, through the archive folder or the folder it was made in, and the one recorded when it was archived). One
    gives that workspace; two different ones, or no project found and none recorded, give AMBIGUOUS (no paths)."""
    found, any_project, unfiled = set(), False, False
    try:
        for folder in (dest, v.get("was")):
            w = _workspace_of(db, v["repo"], folder)
            if w is AMBIGUOUS:
                return AMBIGUOUS
            if w is not None:
                found.add(w)
            else:
                unfiled = True
        repo = os.path.realpath(v["repo"])
        any_project = any(repo == os.path.realpath(r["cwd"]) or repo.startswith(os.path.realpath(r["cwd"]).rstrip(os.sep) + os.sep)
                          for r in db.query("SELECT cwd FROM projects WHERE cwd IS NOT NULL"))
    except Exception:
        return AMBIGUOUS
    rec = v.get("ws")
    if rec is not None:
        if not db.query("SELECT 1 FROM workspaces WHERE id=?", (rec,)):
            rec = None                    # deleted since (and its id may be reused): it says nothing
        elif not found and unfiled and any_project:
            return AMBIGUOUS              # unfiled now, filed then: the project left that workspace
        else:
            found.add(rec)
    if len(found) > 1:
        return AMBIGUOUS
    if found:
        return found.pop()
    return None if any_project else AMBIGUOUS   # unfiled, as the survey would file it; or nothing to go by


def _yes_taken_back(db: DB, item) -> str | None:
    """The deletion rests on the owner's YES on the survey line: None while it still stands (answered or closed with
    YES), else why not. The owner can reopen the line and answer NO during the 30 days."""
    if not isinstance(item, int):
        return "its board line is unknown, so the owner's YES cannot be checked"
    r = db.query("SELECT state, answer FROM items WHERE id=?", (item,))
    if not r:
        return f"its board line (item {item}) is gone, so the owner's YES cannot be checked"
    if r[0]["state"] in ("answered", "done") and r[0]["answer"] == "yes":
        return None
    return f"the YES on item {item} was taken back" + (" (now NO)" if r[0]["answer"] == "no" else "")


def _sweep_one(db: DB, data, dest: str, v: dict, now: float) -> str:
    try:
        repo = v["repo"]
        linked = _linked(repo)
        if linked is None:
            return f"Kept {dest}: git could not list its repository's worktrees."
        cur = next((x for x in linked if x.get("path") and os.path.realpath(x["path"]) == os.path.realpath(dest)), None)
        if cur is None:
            if not os.path.lexists(dest):
                with db as conn:
                    conn.execute("DELETE FROM kv WHERE key=?", (ARCHIVED + dest,))
                return f"Gone already: {dest}."
            return f"Kept {dest}: it is no longer a worktree of its repository, so it is left as it is."
        taken_back = _yes_taken_back(db, v.get("item"))
        if taken_back:
            return f"Kept {dest}: {taken_back}."
        live = _live(db)
        if UNREAD in live:
            live = _live(db)              # one more look: a passing failure must not keep it for another week
        why = why_kept(db, repo, cur, live, now, archived_at=v["at"])
        if why:
            return f"Kept {dest}: {why}."
        now_live = _live(db)              # again, after the slow git checks, just before deleting
        if UNREAD in now_live or any(_inside(c, os.path.realpath(dest)) for c in now_live):
            return f"Kept {dest}: " + (_unknown_text(now_live, " just before deleting") if UNREAD in now_live
                                       else "a session started in it while it was being checked") + "."
        dirty = _status_reason(dest)
        if dirty:
            return f"Kept {dest}: {dirty} (seen just before deleting)."
        try:
            p = subprocess.run(["git", "-C", repo, "worktree", "remove", dest], capture_output=True, text=True,
                               errors="replace", timeout=REMOVE_TIMEOUT)
        except subprocess.TimeoutExpired:
            return (f"Kept {dest}: deleting it took over {REMOVE_TIMEOUT // 60} minutes and was stopped, so part of it "
                    "may already be deleted. Look at it before next Sunday.")
        except OSError as e:
            return f"Kept {dest}: git could not be run ({type(e).__name__}); it stays until it can be."
        if p.returncode != 0:
            err = (p.stderr.strip().splitlines() or [""])[-1][:200]
            return f"Kept {dest}: git would not delete it ({err or 'refused'}); it stays until it can be."
    except Exception as e:                # one odd record never stops the sweep of the rest, and keeps its worktree
        return f"Kept {dest}: could not be checked ({type(e).__name__})."
    return _after_delete(db, data, dest, v, cur)


def _after_delete(db: DB, data, dest: str, v: dict, cur: dict) -> str:
    """After git deleted the worktree: forget its record, delete its branch, log it. Each step on its own, so a
    failure here never reads as the worktree being kept, and never skips the rest."""
    import logging
    notes = []
    try:
        with db as conn:
            conn.execute("DELETE FROM kv WHERE key=?", (ARCHIVED + dest,))
    except Exception as e:                # next Sunday finds the folder gone and drops it
        logging.getLogger("nightdesk").exception("archive record of %s not cleared", dest)
        notes.append(f"its record could not be cleared ({type(e).__name__}); next Sunday drops it")
    try:
        control.log_action(data, f"archived worktree deleted {dest!r} (board item {v.get('item')})")
    except Exception:
        logging.getLogger("nightdesk").exception("archive deletion of %s not logged", dest)
    b = v.get("branch")
    if b and cur.get("branch") != b:
        b = None                          # it moved to another branch since: that one is not ours to delete
    try:
        bd = _run(v["repo"], "branch", "-d", b) if b else None
    except Exception:
        bd = None
    if b is None:
        line = f"Deleted {dest}"
    elif bd is not None and bd.returncode == 0:
        line = f"Deleted {dest} and branch {b}"
    else:
        why_b = ((bd.stderr.strip().splitlines() or [""])[-1][:200] if bd is not None else "git did not answer")
        line = f"Deleted {dest}; branch {b} was kept: {why_b or 'git refused'}"
    return line + ("; " + "; ".join(notes) if notes else "") + "."
