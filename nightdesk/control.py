"""Launch, resume and end agent sessions in tmux.

Rules (SPEC section 3):
  * no shell ever parses a name, a folder or a prompt;
  * a running session is never given a second copy;
  * ending requires proof that the process is the one we mean, and says
    plainly which check failed when it cannot be given.
"""
from __future__ import annotations

import os
import re
import secrets
import sys
import time
import uuid
from pathlib import Path

from . import claude_token, ledger, procs, tmuxctl
from .config import Settings
from .db import DB

MAX_PROMPT_CHARS = 100_000      # one argv element; the kernel's limit is about 128 KB
MAX_PROMPT_BYTES = 120_000      # the same, in UTF-8 bytes (the kernel counts bytes), with the guest preamble in it
PREAMBLE_ROOM = 8_000           # what a guest's handoff preamble may add, so a refusal comes before any worktree


def _prompt_problem(prompt: str, room: int = 0) -> str | None:
    """Why the kernel would refuse this prompt as one argument, in a sentence; None when it is fine."""
    if "\0" in prompt:
        return "That prompt holds a NUL character, which a program's arguments cannot carry. Remove it and send it again."
    if len(prompt.encode("utf-8")) > MAX_PROMPT_BYTES - room:
        return (f"That prompt is over {(MAX_PROMPT_BYTES - room) // 1000} KB once written out. Put the long part in a "
                "file and point the session at it.")
    return None
MAX_NAME_CHARS = 80
START_GRACE_SECONDS = 120


# A numbered choice list on screen means a dialog has the keyboard, not the input box.
DIALOG = re.compile(r"^\s*[❯>]\s*\d+\.\s|^\s*❯\s+(No|Yes)\b", re.M)
# The input box: a rule line, the ❯ line (and any further lines of a draft), a rule line. Claude Code hides it while
# a dialog is open. A rule may carry the session's name ("──── Lantern ─").
_BOX_RULE = re.compile(r"^\s*[─━]{3,}(?:[^─━]{1,80}[─━]+)?\s*$")
_OPTION_LINE = re.compile(r"^\s*[❯>]\s*\d+\.\s")
DIALOG_TAIL = 25     # a dialog is the last thing on screen; above that is scrollback


def input_box_at_bottom(screen: str) -> bool:
    lines = [l.rstrip() for l in (screen or "").splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    lo = max(1, len(lines) - 15)
    for i in range(len(lines) - 1, lo - 1, -1):
        if lines[i].lstrip().startswith("❯") and not _OPTION_LINE.match(lines[i]) and _BOX_RULE.match(lines[i - 1]) \
                and any(_BOX_RULE.match(l) for l in lines[i + 1:i + 10]):
            return True
    return False


def dialog_open(screen: str) -> bool:
    """A numbered (or Yes/No) dialog is open: never when the input box is drawn at the bottom, and only from the
    last lines on screen. The owner's own earlier words in the scrollback ("❯ Yes, and ...") once
    matched DIALOG and held a session's mail for a day."""
    if input_box_at_bottom(screen):
        return False
    lines = [l for l in (screen or "").rstrip().splitlines()]
    return bool(DIALOG.search("\n".join(lines[-DIALOG_TAIL:])))


class Refused(Exception):
    """The action was not carried out. The message is a sentence for the person."""


def _session_env(db: DB) -> dict:
    from .updates import session_env
    return session_env(db)


def log_action(data: Path, line: str):
    try:
        with open(data / "logs" / "actions.log", "a") as f:
            f.write(f"{ledger.now_iso()} {' '.join(str(line).split())[:2000]}\n")   # one line, always
    except OSError:
        pass


# A reviewing Claude session (review.py) may read and run, not change: these tools are refused.
READ_ONLY_DISALLOWED = ("Edit", "Write", "NotebookEdit", "MultiEdit", "Bash(git commit:*)", "Bash(git push:*)",
                        "Bash(git reset:*)", "Bash(git checkout:*)", "Bash(gh:*)")


def check_folder(cwd: str, settings: Settings) -> str:
    real = os.path.realpath(os.path.expanduser(cwd or ""))
    if not os.path.isdir(real):
        raise Refused(f"There is no folder at {cwd!r}.")
    for root in settings.launch_roots or (str(Path.home()),):
        root_real = os.path.realpath(root)
        try:
            if os.path.commonpath([real, root_real]) == root_real:
                return real
        except ValueError:
            continue
    raise Refused("That folder is outside the folders Nightdesk may start sessions in "
                  f"({', '.join(settings.launch_roots or (str(Path.home()),))}).")


def _free_tmux_name(tmux: tmuxctl.Tmux, name: str, asid: str) -> str:
    base = tmuxctl.session_name(name)
    return base if not tmux.has(base) else f"{base}-{asid[:6]}"


def _clean_name(name: str) -> str:
    name = " ".join((name or "").split())[:MAX_NAME_CHARS]
    if not name:
        raise Refused("Give the session a name.")
    if name.startswith("-"):
        raise Refused("A session name cannot start with a dash.")   # it would be read as an option
    tmuxctl.session_name(name)
    return name


def launch(db: DB, data: Path, tmux: tmuxctl.Tmux, adapter, settings: Settings, *, cwd: str, name: str,
           prompt: str | None = None, model: str | None = None, effort: str | None = None,
           agent_name: str | None = None, parent_session_id: str | None = None,
           check_root: bool = True, disallowed: list[str] | None = None, worktree: dict | None = None,
           read_only: bool = False, allow_rewrite: int | None = None, caller: str | None = None,
           worker: bool = False, tier: str | None = None, role: str | None = None,
           review: dict | None = None) -> dict:
    """`tier` (light, normal, hard, premium, default) picks the model and effort from config.toml's table for this
    agent; `role` gives the tier its role has when none is asked for. A model or effort named outright wins.
    `worker`: a short-lived session (a review desk, a night task, one another session starts), which gets
    `[launch] remote_control_workers` (off by default) instead of `remote_control`; recorded so a resume keeps it."""
    try:
        name = _clean_name(name)
    except ValueError as e:
        raise Refused(str(e))
    # check_root is False only for Nightdesk's own folders (the office), never for user input.
    cwd = check_folder(cwd, settings) if check_root else os.path.realpath(cwd)
    from . import allow
    allow.check(db, cwd, adapter.name)      # an agent other than Claude Code only where the owner allowed it
    second = getattr(adapter, "typed", True) is False    # a second agent: budget, prompts by inbox
    from . import guard
    # The project's primary agent works in the main checkout; any other is a guest in its own worktree (item 549).
    # Nightdesk's own folders (the office desks) have no project and are always the primary's.
    project_cwd = allow.project_of(db, cwd) or cwd
    guest = worktree is not None or (check_root and adapter.name != allow.primary(db, cwd))
    rewrite = guard.rewrite_ok(db, allow_rewrite, caller)
    if second:
        from . import budget, registry
        display = registry.known().get(adapter.name, {}).get("display", adapter.name)
        if not adapter.executable():
            raise Refused(f"{display} is not installed on this machine. The owner installs and signs it in.")
        budget.check(db, adapter.name, display)
    prompt = (prompt or "").strip() or None
    # one argv element for Claude Code; a second agent's prompt goes to its inbox as a file (a diff-only review carries
    # its diff), so only a NUL is refused there (Reviewer #221)
    if prompt and not second and len(prompt) > MAX_PROMPT_CHARS:
        raise Refused(f"That prompt is over {MAX_PROMPT_CHARS:,} characters. Put the long part in a file "
                      "and point the session at it.")
    if prompt and (why := _prompt_problem(prompt, -10**9 if second else
                                          PREAMBLE_ROOM if worktree is not None or check_root else 0)):
        raise Refused(why)                  # by bytes, before anything is made; the kernel counts bytes
    from . import tiers
    from_role = bool(role) and not (tier or model or effort)     # nothing named: whatever comes is the role's
    try:                                    # the owner's own words win over a role; a tier fills only what is unnamed
        cfg, dropped = tiers.effective(db, settings.tiers)    # config.toml, with the owner's Admin settings over it;
        # a saved setting that cannot be used is left out, and said on the card
        tier, model, effort = tiers.launch_opts(cfg, adapter.name, tier=tier, model=model, effort=effort, role=role,
                                                project=tiers.project_tier(db, cwd))
    except tiers.TierError as e:
        raise Refused(str(e))
    # Options must be ones the agent itself lists (Claude Code's own aliases too), and an effort one that model takes
    # where the agent lists them per model (Grok). Claude Code always lists them, so an unreadable list refuses, as
    # before tiers; Grok's list unreadable: it takes what config.toml names, and no effort flag.
    who = "Claude Code" if adapter.name == "claude" else adapter.name.capitalize()
    if adapter.name == "claude" or adapter.models():
        listed = {m["id"] for m in adapter.models()}
        if model and model not in listed and not (adapter.name == "claude" and model in tiers.CLAUDE_ALIASES):
            raise Refused(f"{who} does not list a model called {model!r}.")
    levels = adapter.efforts() if effort else []    # read once: a failed --help read is not cached
    if effort and (per := tiers.model_efforts(adapter, model)) is not None and effort not in per:
        raise Refused(f"{model} does not take the effort {effort!r}"
                      + (f": it takes {', '.join(per)}." if per else ": it takes no effort level."))
    if effort and effort not in levels:
        if levels or (adapter.name == "claude" and not from_role):
            raise Refused(f"{who} does not list an effort level called {effort!r}.")
        if adapter.name == "claude":   # said on the card: the tier ran without its effort
            dropped = " ".join(x for x in (f"effort {effort} left out: Claude Code's effort levels could not be read.",
                                           dropped) if x)
        effort = None           # unreadable list (or none by design): a role's effort is dropped, never refused
    if agent_name and agent_name not in adapter.named_agents():
        raise Refused(f"There is no agent file named {agent_name!r}.")

    asid = str(uuid.uuid4())
    token = secrets.token_hex(8)
    tname = _free_tmux_name(tmux, name, asid)
    if guest:
        from . import handoff, worktrees
        from .agents import nd_command
        wt = worktree or worktrees.create(db, cwd, adapter.name, name)          # never the shared tree
        cwd = wt["path"]
        # a diff-only review has no tools: the preamble's "commit", "run tests through nd report" would only contradict it
        if prompt and not (review and review.get("mode") == "diff"):
            prompt = handoff.preamble(db, cwd, nd_command(), by_mail=not second) + "\n\n" + prompt
    # the final prompt, the preamble in it; a second agent's goes to its inbox as a file (a diff-only review carries
    # its diff), so only a NUL is refused there
    if prompt and (why := _prompt_problem(prompt, room=-10**9 if second else 0)):
        raise Refused(why)
    if prompt:
        (data / "launches" / f"{token}.prompt.txt").write_text(prompt, encoding="utf-8")   # the record of what was asked
    known_path = getattr(adapter, "transcript_for", None)
    with db as conn:
        sid, _ = ledger.ensure_session(conn, adapter.name, asid, status_if_new="starting", cwd=cwd,
                                       name=name, name_source="user", first_message=prompt and prompt[:500])
        if known_path:                  # a second agent's runner writes it; read it from the first turn
            conn.execute("UPDATE sessions SET transcript_path=? WHERE session_id=?", (str(known_path(asid)), sid))
        if parent_session_id:
            conn.execute("UPDATE sessions SET parent_session_id=? WHERE session_id=?", (parent_session_id, sid))
        conn.execute("INSERT INTO launches(token, agent, agent_session_id, kind, name, cwd, tmux_session,"
                     " requested_at, requested_epoch) VALUES (?,?,?,?,?,?,?,?,?)",
                     (token, adapter.name, asid, "launch", name, cwd, tname, ledger.now_iso(), time.time()))
    if read_only and not second:            # Claude Code: the tools that change files or the repository are refused
        disallowed = list(disallowed or []) + list(READ_ONLY_DISALLOWED)
    tiers.record(db, sid, tier, model, effort, dropped)   # for its card (and a Grok resume's model)
    guard.record(db, sid, guest, allow_rewrite if rewrite else None, project_cwd,
                 blocks=list(disallowed or []) if not second else None)   # the night list, read-only: kept for resume
    remote = settings.remote_control_workers if worker else settings.remote_control
    if worker:                            # recorded for workers only: project sessions follow the current setting
        with db as conn:
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (f"remote_control_{sid}", "1" if remote else "0"))
    if second:
        extra = {"deny": guard.grok_rules(guest, rewrite), "confine": guest}
        if review:                          # a Grok review: {"mode": "diff"|"deep", "max_turns": N} (grokcost)
            extra.update({"review": review.get("mode"), "max_turns": review.get("max_turns")})
    else:
        disallowed = list(disallowed or []) + guard.claude_rules(guest, rewrite, project_cwd if guest else None)
        extra = {}
    argv = adapter.launch_argv(asid, name=name, prompt=prompt, model=model, effort=effort,
                               agent_name=agent_name, remote_control=remote,
                               **({"disallowed": disallowed} if disallowed else {}),
                               **({"read_only": True} if read_only and second else {}), **extra)
    if second and prompt:
        adapter.send(asid, prompt, from_session=parent_session_id, from_label="prompt")
    if prompt and argv and argv[-1] == prompt:
        # the prompt is read from its file by with_prompt.py, never put on tmux's command line: tmux caps that near
        # 16 KB, and the session's rules already take part of it
        from . import with_prompt
        argv = [sys.executable, "-I", str(Path(with_prompt.__file__).resolve()),
                str((data / "launches" / f"{token}.prompt.txt").resolve()), "--", *argv[:-1], with_prompt.MARK]   # the
        # pane starts in the project's folder, so a relative data folder must not leave a relative path
    try:
        tmux.new_session(tname, cwd, claude_token.wrap(argv) if adapter.name == "claude" else argv, env={"NIGHTDESK_LAUNCH_TOKEN": token, "NIGHTDESK_SESSION_NAME": name,
                                                **_session_env(db)})
    except Exception as e:
        with db as conn:
            ledger.set_ended(conn, sid, "lost", "could not start", ledger.now_iso())
        raise Refused(f"tmux could not start the session: {e}")
    log_action(data, f"launch name={name!r} cwd={cwd!r} session={asid} tmux={tname}")
    return {"session_id": sid, "agent_session_id": asid, "tmux_session": tname}


def remote_of(db: DB, sid: str, settings: Settings) -> bool:
    """Remote Control for a session being resumed: a standing desk's own column first (it may have begun as a
    worker), else what it was started with (a worker keeps it off), else the project setting (sessions started
    before this was recorded, or a worker the owner took over with --detach)."""
    d = db.query("SELECT st.remote_control FROM standing st JOIN sessions s ON s.agent_session_id = st.agent_session_id"
                 " WHERE s.session_id=?", (sid,))
    if d:                                 # its column, and the setting: both must be on
        return bool(d[0]["remote_control"]) and settings.remote_control
    r = db.query("SELECT value FROM kv WHERE key=?", (f"remote_control_{sid}",))
    if r:                                 # a worker: the record can only keep it off; on only while workers may have it
        return r[0]["value"] == "1" and settings.remote_control_workers
    return settings.remote_control


def resume_blockers(db: DB, adapter, s) -> None:
    """What would refuse a resume whether or not the session runs now: the agent not allowed there, its folder gone,
    a copy Claude Code cannot resume, a second agent's budget. Raises Refused. A tier switch asks before it ends."""
    from . import allow
    allow.check(db, s["cwd"] or "", adapter.name)
    if not s["cwd"] or not os.path.isdir(s["cwd"]):
        raise Refused(f"The session's folder is gone: {s['cwd'] or 'unknown'}.")
    problem = getattr(adapter, "resume_problem", None)
    why = problem(s["cwd"], s["agent_session_id"], s["transcript_path"]) if problem else None
    if why:
        raise Refused(why)
    if getattr(adapter, "typed", True) is False:
        from . import budget, registry
        budget.check(db, adapter.name, registry.known().get(adapter.name, {}).get("display", adapter.name))


def resume(db: DB, data: Path, tmux: tmuxctl.Tmux, adapter, settings: Settings, sid: str,
           with_token: bool = False, model: str | None = None, effort: str | None = None) -> dict:
    """Start the conversation again. `with_token`: on the long-lived token even while the stored
    login is usable (the /login fallback, `logins.py`). `model`, `effort`: only a tier switch passes them, once
    (tiers.py); any other resume passes none, and Claude Code keeps what the conversation was on."""
    rows = db.query("SELECT * FROM sessions WHERE session_id=?", (sid,))
    if not rows:
        raise Refused("There is no such session.")
    s = rows[0]
    resume_blockers(db, adapter, s)
    if s["status"] in ("live", "starting"):
        raise Refused("That session is already running. Nightdesk never opens a second copy of one conversation.")
    if s["agent_session_id"] in adapter.live():
        raise Refused("Claude Code says that conversation is already running somewhere on this machine.")
    held = starting_panes(db, tmux, adapter, s["agent_session_id"])
    if held:
        raise Refused(f"Nightdesk already started this conversation (tmux session {held[0].session}) and it has not "
                      "finished starting. Claude Code may be asking a question there: open its terminal to answer it, "
                      "or end it.")
    name = s["name"] if s["name_source"] == "user" and s["name"] else os.path.basename(s["cwd"].rstrip("/")) or "session"
    try:
        name = _clean_name(name)
    except (ValueError, Refused):
        name = "session"
    token = secrets.token_hex(8)
    tname = _free_tmux_name(tmux, name, s["agent_session_id"])
    with db as conn:
        # one claim: of two starts racing (a Resume click, a tier move, a restore), only the one that changes the row
        # goes on, so one conversation is never started twice
        if conn.execute("UPDATE sessions SET status='starting', ended_at=NULL, end_reason=NULL WHERE session_id=?"
                        " AND status NOT IN ('live', 'starting')", (sid,)).rowcount == 0:
            raise Refused("That session is already running. Nightdesk never opens a second copy of one conversation.")
        conn.execute("INSERT INTO launches(token, agent, agent_session_id, kind, name, cwd, tmux_session,"
                     " requested_at, requested_epoch) VALUES (?,?,?,?,?,?,?,?,?)",
                     (token, adapter.name, s["agent_session_id"], "resume", name, s["cwd"], tname,
                      ledger.now_iso(), time.time()))
    try:
        from . import guard
        rules = guard.resume_rules(db, sid, adapter.name, getattr(adapter, "typed", True) is not False, s["cwd"])
        from . import tiers
        waiting = tiers.switch_opts(db, sid)
        opts = {**tiers.resume_opts(db, sid, adapter.name), **waiting,
                **{k: v for k, v in (("model", model), ("effort", effort)) if v}}
        argv = adapter.resume_argv(s["agent_session_id"], name=name, remote_control=remote_of(db, sid, settings),
                                   **rules, **opts)
        tmux.new_session(tname, s["cwd"],
                         claude_token.wrap(argv, force=with_token) if adapter.name == "claude" else argv,
                         env={"NIGHTDESK_LAUNCH_TOKEN": token, "NIGHTDESK_SESSION_NAME": name, **_session_env(db)})
        tiers.started(db, sid, waiting)  # a waiting switch is done
    except Exception as e:
        with db as conn:
            ledger.set_ended(conn, sid, "lost", "could not start", ledger.now_iso())
        raise Refused(f"tmux could not start the session: {e}")
    log_action(data, f"resume session={s['agent_session_id']} tmux={tname}")
    return {"session_id": sid, "tmux_session": tname}


def starting_panes(db: DB, tmux: tmuxctl.Tmux, adapter, agent_session_id: str) -> list[tmuxctl.Pane]:
    """Panes Nightdesk started for this conversation that are still there, newest first. Before
    Claude Code reports in, these are the only way to reach a session that is starting."""
    names = [r["tmux_session"] for r in db.query(
        "SELECT tmux_session FROM launches WHERE agent=? AND agent_session_id=? AND tmux_session IS NOT NULL"
        " ORDER BY requested_epoch DESC", (adapter.name, agent_session_id))]
    if not names:
        return []
    panes = {p.session: p for p in tmux.panes() if not p.dead}
    return [panes[n] for n in names if n in panes and adapter.is_agent_process(panes[n].pid)]


def starting_note(tmux: tmuxctl.Tmux, pane: tmuxctl.Pane) -> str:
    screen = tmux.capture(pane.pane_id, 40)
    if "trust" in screen.lower() and "folder" in screen.lower():
        return "Claude Code is asking whether to trust this folder. Open its terminal to answer."
    if dialog_open(screen):
        return "Claude Code is asking a question. Open its terminal to answer."
    return "Starting. If this takes more than a few seconds, open its terminal to see why."


def expire_unstarted(db: DB, now: float | None = None, tmux: tmuxctl.Tmux | None = None,
                     adapters: dict | None = None) -> int:
    """A session still 'starting' long after it was asked for, whose pane is gone, never came up.
    One whose pane is still there is waiting on something, often a question: it stays 'starting'."""
    now = time.time() if now is None else now
    n = 0
    stale = db.query(
        "SELECT s.session_id, s.agent, s.agent_session_id FROM sessions s WHERE s.status='starting' AND NOT EXISTS"
        " (SELECT 1 FROM launches l WHERE l.agent=s.agent AND l.agent_session_id=s.agent_session_id"
        " AND l.requested_epoch > ?)", (now - START_GRACE_SECONDS,))
    for r in stale:
        adapter = (adapters or {}).get(r["agent"])
        if tmux is not None and adapter is not None and starting_panes(db, tmux, adapter, r["agent_session_id"]):
            continue
        with db as conn:
            ledger.set_ended(conn, r["session_id"], "lost", "did not start", ledger.now_iso())
        n += 1
    return n


def managed_ids(db: DB, tmux: tmuxctl.Tmux) -> set[str]:
    """Sessions whose process is a pane on Nightdesk's tmux socket: the ones it can reach."""
    pids = {p.pid for p in tmux.panes() if not p.dead}
    if not pids:
        return set()
    return {r["session_id"] for r in db.query("SELECT session_id, pid FROM runs WHERE ended_at IS NULL")
            if r["pid"] in pids}


def adopt(db: DB, data: Path, tmux: tmuxctl.Tmux, adapter, settings: Settings, sid: str,
          wait_seconds: float = 20) -> dict:
    """Move a session that is running somewhere else (a terminal tab, an SSH login) into
    Nightdesk's tmux: end that process, then resume the same conversation here.

    Proof needed before the process is touched: Claude Code's own status file names this
    conversation for that pid, the start time matches, and the executable is Claude Code.
    The session must be idle, so no turn is cut off. Nothing is ever forced.
    """
    rows = db.query("SELECT * FROM sessions WHERE session_id=?", (sid,))
    if not rows:
        raise Refused("There is no such session.")
    s = rows[0]
    if sid in managed_ids(db, tmux):
        raise Refused("That session already runs inside Nightdesk.")
    info = adapter.live().get(s["agent_session_id"])
    if info is None:
        raise Refused("Claude Code does not report that conversation as running, so there is nothing to move. "
                      "Use Resume instead.")
    if procs.proc_start(info.pid) != info.proc_start:
        raise Refused(f"Process {info.pid} is no longer the one Claude Code recorded for this session "
                      "(its start time changed). Nothing was touched.")
    if not adapter.is_agent_process(info.pid):
        raise Refused(f"Could not confirm that process {info.pid} is the Claude Code program: "
                      + ("Nightdesk cannot find the claude command (run `nd doctor`)." if not adapter.executable()
                         else f"it runs {procs.exe(info.pid) or 'an unknown program'}, not {adapter.executable()}.")
                      + " Nothing was touched.")
    if info.activity != "idle":
        raise Refused("That session is busy or waiting on a prompt. Move it when it is idle, so no turn is cut off.")
    if not s["cwd"] or not os.path.isdir(s["cwd"]):
        raise Refused(f"The session's folder is gone: {s['cwd'] or 'unknown'}.")

    with db as conn:   # claimed first, so the poll and the SessionEnd hook cannot undo it
        ledger.set_ended(conn, sid, "killed", "moved into Nightdesk", ledger.now_iso())
    log_action(data, f"adopt session={s['agent_session_id']} pid={info.pid}")
    try:
        os.kill(info.pid, 15)
    except ProcessLookupError:
        pass
    deadline = time.time() + wait_seconds
    while procs.proc_start(info.pid) == info.proc_start:
        if time.time() > deadline:
            with db as conn:
                ledger.set_live(conn, sid)
            raise Refused(f"Process {info.pid} was asked to stop and is still running after {int(wait_seconds)} "
                          "seconds. It was not forced, and nothing else was changed.")
        time.sleep(0.2)
    with db as conn:
        for run in ledger.open_runs(conn, sid):
            ledger.close_run(conn, run["run_id"], ledger.now_iso())
    out = resume(db, data, tmux, adapter, settings, sid)
    out["old_pid"] = info.pid
    return out


def prove(db: DB, tmux: tmuxctl.Tmux, adapter, sid: str) -> tuple[dict, tmuxctl.Pane]:
    """Find the one pane on our tmux socket that is this session. Raises Refused with the failed check."""
    rows = db.query("SELECT * FROM sessions WHERE session_id=?", (sid,))
    if not rows:
        raise Refused("There is no such session.")
    s = dict(rows[0])
    if s["status"] == "starting":
        panes = starting_panes(db, tmux, adapter, s["agent_session_id"])
        if panes:
            return s, panes[0]
        raise Refused("That session is still starting and Nightdesk cannot find its pane.")
    if s["status"] != "live":
        raise Refused("That session is not running.")
    runs = db.query("SELECT * FROM runs WHERE session_id=? AND ended_at IS NULL", (sid,))
    if not runs:
        raise Refused("Nightdesk has no record of a process for that session.")
    for run in runs:
        if procs.alive(run["pid"], run["proc_start"], run["boot_id"]) is not True:
            continue
        if not adapter.is_agent_process(run["pid"]):
            raise Refused(f"Process {run['pid']} is not the Claude Code program, so Nightdesk will not touch it."
                          + ("" if adapter.executable() else " (Nightdesk cannot find the claude command: run `nd doctor`.)"))
        pane = tmux.pane_for_pid(run["pid"])
        if pane is None:
            raise Refused("That session is not running inside Nightdesk's tmux (it was started somewhere else), "
                          "so Nightdesk cannot reach it. Use its own window.")
        return s, pane
    raise Refused("The process recorded for that session is no longer the same one (its start time changed).")


def end(db: DB, data: Path, tmux: tmuxctl.Tmux, adapter, sid: str, wait_seconds: float = 10) -> dict:
    s, pane = prove(db, tmux, adapter, sid)
    pid, start = pane.pid, procs.proc_start(pane.pid)
    with db as conn:   # claim before the kill, so the poll and late events cannot undo it
        ledger.set_ended(conn, sid, "killed", "ended from Nightdesk", ledger.now_iso())
    log_action(data, f"end session={s['agent_session_id']} pid={pid} tmux={pane.session}")
    try:
        tmux.kill_session(pane.session)
    except tmuxctl.TmuxError as e:
        raise Refused(f"tmux would not close the session: {e}")
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if procs.proc_start(pid) != start:
            with db as conn:
                for run in ledger.open_runs(conn, sid):
                    ledger.close_run(conn, run["run_id"], ledger.now_iso())
            return {"ended": True, "pid": pid}
        time.sleep(0.2)
    raise Refused(f"Nightdesk closed the tmux session, but process {pid} is still running after "
                  f"{int(wait_seconds)} seconds. It was not forced.")
