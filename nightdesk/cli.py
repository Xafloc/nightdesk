"""`nd`: the Nightdesk command line."""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import sys
import time
from pathlib import Path

from . import auth, config as config_mod, hooks_install, importer, inbox, liveness, paths, queries
from . import platforms, registry, standing, tmuxctl
from .db import DB


def _db() -> DB:
    paths.ensure_dirs()
    return DB(paths.db_path())


def _claude_settings() -> Path:
    root = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return Path(root) / "settings.json"


def _confirm(question: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        print("Not a terminal, and --yes was not given. Nothing changed.")
        return False
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


# ---- commands -------------------------------------------------------------

def cmd_serve(args):
    import uvicorn

    from .server import create_app
    data = paths.ensure_dirs()
    settings = config_mod.load(paths.config_dir())
    if args.port:
        settings.port = args.port
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(data / "logs" / "server.log"), logging.StreamHandler()])
    if not auth.is_configured(paths.config_dir()):
        logging.getLogger("nightdesk").warning(
            "No passphrase is set. The page will not let anyone in until you run `nd passwd`.")
    app = create_app(_db(), data=data, config=paths.config_dir(), adapters=registry.adapters(),
                     settings=settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning",
                proxy_headers=True, forwarded_allow_ips="127.0.0.1")


def cmd_passwd(args):
    paths.ensure_dirs()
    first = getpass.getpass("New Nightdesk passphrase: ")
    if first != getpass.getpass("Again: "):
        sys.exit("The two did not match. Nothing changed.")
    try:
        auth.set_passphrase(paths.config_dir(), first)
    except ValueError as e:
        sys.exit(f"Not set: {e}.")
    auth.end_all_sessions(_db())
    print("Passphrase set. Every browser has been signed out.")


def cmd_hooks(args):
    data = paths.ensure_dirs()
    path = _claude_settings()
    before = hooks_install.read_settings(path)
    if args.action == "status":
        st = hooks_install.installed(before)
        print(f"settings file: {path}")
        print(f"hook events installed: {len(st['events'])} of {len(hooks_install.EVENTS)}")
        if st["missing"]:
            print(f"missing: {', '.join(st['missing'])}")
        print("status line: " + ("Nightdesk's" if st["statusline"] else
                                 "someone else's (left alone)" if st["other_statusline"] else "none"))
        return
    notes: list[str] = []
    if args.action == "install":
        after, notes = hooks_install.plan_install(
            before, command=hooks_install.hook_command(),
            statusline=None if args.no_statusline else hooks_install.statusline_command())
    else:
        after = hooks_install.plan_uninstall(before)
    if after == before:
        print("Nothing to change.")
        return
    print(hooks_install.diff(before, after))
    for n in notes:
        print(f"note: {n}")
    if not _confirm(f"\nApply this change to {path}?", args.yes):
        print("Nothing changed.")
        return
    backup = hooks_install.write_settings(path, after, data / "backups")
    print(f"Done. Backup of the previous file: {backup}" if backup else "Done.")
    if args.action == "install":
        print("Undo at any time with: nd hooks uninstall")


def cmd_import(args):
    db = _db()
    print(json.dumps(importer.import_all(db, registry.adapters(), progress=print)))


def cmd_status(args):
    db = _db()
    data = paths.data_dir()
    adapters = registry.adapters()
    print(json.dumps(inbox.drain(db, data)))
    print(json.dumps(liveness.poll(db, adapters)))
    for s in queries.live_summary(db)["live"]:
        ctx = "ctx unknown" if s["context_tokens"] is None else f"ctx {s['context_tokens']:,} tokens"
        print(f"  {s['activity'] or 'unknown':8} {(s['name'] or s['summary'] or '(unnamed)')[:44]:44} "
              f"{s['project'] or '?':28} {ctx}")


def cmd_standing(args):
    db = _db()
    settings = config_mod.load(paths.config_dir())
    adapters = registry.adapters()
    if args.action == "list":
        for r in standing.rows(db):
            extra = f"  [{r['last_error']}]" if r["last_error"] else ""
            print(f"{r['name']:20} {r['agent_session_id']}  {r['cwd']}{extra}")
    elif args.action == "add":
        if not (args.id and args.name and args.cwd):
            sys.exit("usage: nd standing add --id <session id> --name <name> --cwd <folder>")
        if not os.path.isdir(args.cwd):
            sys.exit(f"No such folder: {args.cwd}")
        standing.add(db, "claude", args.id, args.name, os.path.abspath(args.cwd),
                     remote_control=not args.no_remote_control)   # a launch's limits stay: lifted only on the page
        from . import guard, ids
        print(f"{args.name} is now a standing session."
              + (" The limits it was started with (no pushing, or read-only) stay: lift them from its Interact window on the page."
                 if guard.has_limits(db, ids.session_id("claude", args.id)) else ""))
    elif args.action == "rm":
        n = standing.remove(db, args.key or "")
        print("Removed. A running session was not touched." if n else "No standing session by that name or id.")
    elif args.action == "reset":
        with db as conn:
            conn.execute("UPDATE standing SET attempts=0, last_error=NULL")
        print("Attempt counters cleared.")
    elif args.action == "up":
        standing.restore(db, tmuxctl.Tmux(settings.tmux_socket), adapters)


def cmd_adopt(args):
    from . import control
    db = _db()
    settings = config_mod.load(paths.config_dir())
    adapters = registry.adapters()
    liveness.poll(db, adapters)
    key = args.key.lower()
    matches = [s for s in queries.live_summary(db)["live"]
               if s["session_id"].startswith(key) or s["agent_session_id"].startswith(key)
               or key in (s["name"] or "").lower() or key == (s["project"] or "").lower()]
    if len(matches) != 1:
        sys.exit(f"{len(matches)} running sessions match {args.key!r}. Give a name, a project, or the start of an id "
                 "that matches exactly one. See `nd status`.")
    s = matches[0]
    label = s["name"] or s["summary"] or s["project"]
    if not _confirm(f"Move “{label}” into Nightdesk? Its current process is ended and the same conversation "
                    "is resumed in tmux.", args.yes):
        print("Nothing changed.")
        return
    try:
        out = control.adopt(db, paths.data_dir(), tmuxctl.Tmux(settings.tmux_socket), adapters["claude"], settings,
                            s["session_id"])
    except control.Refused as e:
        sys.exit(str(e))
    print(f"Moved. It is resuming in tmux session {out['tmux_session']}.")


def cmd_workspace(args):
    from . import control, workspaces
    db = _db()
    data = paths.data_dir()
    ov = workspaces.overview(db, include_archived=True)
    by_name = {w["name"].lower(): w["id"] for w in ov["workspaces"]}

    def wid(name):
        if name.lower() in ("none", "unassigned"):
            return None
        if name.lower() not in by_name:
            sys.exit(f"There is no workspace called {name!r}. See `nd workspace list`.")
        return by_name[name.lower()]
    try:
        if args.action == "list":
            for w in ov["workspaces"]:
                print(f"{w['name']:28} {w['projects']:3} projects  {w['live']:2} live{'  (archived)' if w['archived'] else ''}")
            print(f"{'Unassigned':28} {ov['unassigned']['projects']:3} projects  {ov['unassigned']['live']:2} live")
        elif args.action == "add":
            for name in args.names:
                workspaces.create(db, name)
                print(f"Added {name}.")
        elif args.action == "assign":
            if len(args.names) < 2:
                sys.exit("usage: nd workspace assign <workspace|none> <folder> [<folder> ...]")
            w = wid(args.names[0])
            for folder in args.names[1:]:
                workspaces.assign_project(db, data, os.path.realpath(os.path.expanduser(folder)), w)
                print(f"{folder} -> {args.names[0]}")
    except control.Refused as e:
        sys.exit(str(e))


ENV_KEYS = ("PATH", "LANG", "LC_ALL")


def cmd_env(args):
    """Save this shell's PATH for the services. systemd starts them with a bare PATH, and every
    session Nightdesk starts inherits the service's environment, so without this a session
    would lack the owner's tools, and `claude` itself might not be found."""
    paths.ensure_dirs()
    target = paths.config_dir() / "env"
    lines = [f"{k}={os.environ[k]}" for k in ENV_KEYS if os.environ.get(k)]
    if args.action == "show":
        print(target.read_text() if target.exists() else "Nothing saved yet. Run `nd env capture` from your usual shell.")
        return
    tmp = target.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("# Written by `nd env capture`. Read by the Nightdesk boot service (systemd or launchd).\n" + "\n".join(lines) + "\n")
    os.replace(tmp, target)
    print(f"Saved {', '.join(k for k in ENV_KEYS if os.environ.get(k))} to {target}.")
    print("Restart Nightdesk to use it: " + platforms.restart_hint())


def _saved_path() -> str | None:
    f = paths.config_dir() / "env"
    if f.exists():
        for line in f.read_text().splitlines():
            if line.startswith("PATH="):
                return line[5:]
    return None


def _me() -> str:
    """Who is running this command: a Claude Code session (its own id is in the environment of
    every command it runs), or the owner at a terminal."""
    from .ids import session_id
    asid = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if asid:
        return session_id("claude", asid)
    # A second agent's commands: its runner sets these for Grok (grok_runner.py), like Claude Code's own id above.
    agent, other = os.environ.get("NIGHTDESK_AGENT"), os.environ.get("NIGHTDESK_AGENT_SESSION_ID")
    if agent and other and agent != "claude" and agent in registry.known():
        return session_id(agent, other)
    if _at_terminal():
        return "owner"
    # Not a session we can name, and not a person at a terminal: never assume the owner.
    raise SystemExit("Run this from a terminal, or from inside a Claude Code session.")


def _at_terminal() -> bool:
    """A person at a terminal. A session's tool calls never have one."""
    return (not os.environ.get("CLAUDE_CODE_SESSION_ID") and not os.environ.get("NIGHTDESK_AGENT_SESSION_ID")
            and os.isatty(2))


def _owner_only(what: str) -> None:
    if not _at_terminal():
        raise SystemExit(f"Only the owner {what}, from the page or a terminal.")


def _refusal(fn):
    from . import control

    def run(args):
        try:
            fn(args)
        except control.Refused as e:
            sys.exit(str(e))
    return run


@_refusal
def cmd_live(args):
    from . import mail
    db = _db()
    rows = queries.live_summary(db)["live"]
    if not rows:
        print("Nothing is running.")
    for s in rows:
        ctx = "?" if s["context_pct"] is None else f"{round(s['context_pct'])}%"
        print(f"{mail.label(db, s['session_id'])[:28]:28}  {s['activity'] or 'unknown':8} ctx {ctx:>4}  "
              f"{s['project'] or '?':28} {s['session_id'][:8]}")


@_refusal
def cmd_sessions(args):
    db = _db()
    r = queries.sessions(db, q=args.q or "", limit=args.limit)
    for s in r["sessions"]:
        title = (s["name"] or s["summary"] or (s["first_message"] or "").split("\n")[0] or "(nothing typed)")[:44]
        print(f"{s['status']:7} {title:44} {s['project'] or '?':26} {(s['last_seen'] or '')[:16]} {s['session_id'][:8]}")
    print(f"{len(r['sessions'])} of {r['total']}")


@_refusal
def cmd_read(args):
    from . import mail
    from .adapters.claude import mark_pasted
    db = _db()
    sid = mail.resolve(db, args.key)
    d = queries.conversation(db, sid, args.turns)
    print(f"# {mail.label(db, sid)} ({d['session']['status']}, {d['session']['project']})\n")
    for t in d["turns"]:
        who = "OWNER OR SENDER" if t["role"] == "user" else "SESSION"
        text = mark_pasted(t["text"]) if t["role"] == "user" else t["text"]   # pasted, not typed
        text = text if len(text) <= args.chars else text[:args.chars] + " …"
        print(f"--- {who} {t['ts'] or ''}\n{text}\n")


@_refusal
def cmd_mail(args):
    from . import control, mail
    db = _db()
    if args.action == "send":
        text = " ".join(args.text) if args.text else sys.stdin.read()
        to = mail.resolve(db, args.to or "")
        me = _me()
        # Always framed: only the signed-in page sends the owner's own, unframed replies.
        mid = mail.send(db, to, text, sender=me, kind="mail", item_id=args.item, fyi=args.fyi)
        control.log_action(paths.data_dir(), f"mail {mid} from={me} to={to}")
        print(f"Queued for {mail.label(db, to)}. It is typed in as their next turn when they are idle.")
    else:
        for m in reversed(mail.log(db, limit=args.limit)["messages"]):
            print(f"{m['ts'][:16]} {m['sender_name']} -> {m['to_name']} [{m['kind']}, {m['state']}]\n  {m['text'][:300]}")


def cmd_tiers(args):
    """What each tier means per provider, and which tier each role uses (config.toml's [tiers] and [roles])."""
    from . import tiers
    settings = config_mod.load(paths.config_dir())
    cfg, admin_error = tiers.effective(_db(), settings.tiers)
    for e in (settings.tiers_error, admin_error):
        if e:
            print(e)
    d = tiers.describe(cfg)
    print("In force: config.toml's [tiers], [roles] and [reviews], with what you set in Admin, Models over them "
          "(the page applies at once; a config.toml edit needs a restart).")
    print(f"Default provider (New session starts on it): {d['provider']}")
    claude = registry.adapters().get("claude")
    for p in (tiers.problems(cfg, claude) if claude else []):
        print("Claude Code would refuse: " + p)
    for p, table in d["tables"].items():
        print(f"{p}: " + ", ".join(f"{t} = {table[t]}" for t in tiers.TIERS if t in table))
    print("Roles:")
    for r in d["roles"]:
        print(f"  {r['words']}: " + (f"{r['provider']} " if r["provider"] and not r.get("custom") else "") + r["tier"])


@_refusal
def cmd_launch(args):
    from . import control
    db = _db()
    settings = config_mod.load(paths.config_dir())
    adapters = registry.adapters()
    me = _me()
    prompt = " ".join(args.prompt) if args.prompt else None
    out = control.launch(db, paths.data_dir(), tmuxctl.Tmux(settings.tmux_socket), adapters["claude"], settings,
                         cwd=args.cwd, name=args.name, prompt=prompt, model=args.model, effort=args.effort,
                         parent_session_id=None if me == "owner" or args.for_owner else me,
                         allow_rewrite=args.allow_rewrite, caller=me, worker=not (me == "owner" or args.for_owner),
                         tier=args.tier, role="project" if me == "owner" or args.for_owner else "worker")
    print(f"Started {args.name} (session {out['session_id'][:8]})" + ("" if me == "owner" or args.for_owner else
          ", as your worker") + ". It is on the board with an End button.")


@_refusal
def cmd_session(args):
    """Rename a session (Nightdesk's label) or detach a worker from the session that started it."""
    from . import mail, relabel
    db = _db()
    if args.rename is None and not args.detach:
        sys.exit("Say what to change: nd session SESSION --rename NAME, --detach, or both.")
    sid, me = mail.resolve(db, " ".join(args.session)), _me()
    if args.detach:
        d = relabel.detach(db, paths.data_dir(), sid, me)
        print(("Detached: it is now filed like any session in its project." if d["detached"]
               else "It was not anyone's worker.")
              + (" It resumes with the project's Remote Control setting from now on." if d["remote"] else "")
              + (" The limits it was started with (no pushing, or read-only) stay: the owner lifts them from the session's"
                 " Interact window on the page (Lift its starting limits)." if d.get("blocks") else ""))
    if args.rename is not None:
        print(f"Named it {relabel.rename(db, paths.data_dir(), sid, args.rename, me)}.")


@_refusal
def cmd_agents(args):
    from . import agents
    adapter = registry.adapters()["claude"]
    if args.action == "list":
        have = set(adapter.named_agents())
        for t in agents.templates():
            print(f"{t['template']:10} {'installed' if t['template'] in have else 'available':10} {t['description'][:80]}")
        others = sorted(have - {t["template"] for t in agents.templates()})
        if others:
            print("also installed:", ", ".join(others))
    elif args.action == "update":
        names = [args.template] if args.template else agents.recorded()   # no name: every agent Nightdesk installed
        if not names:
            print("Nightdesk has not installed any agents.")
        for n in names:
            out = agents.update(adapter, n)
            print(f"{out['name']}: {out['result']}.")
    else:
        out = agents.install(adapter, args.template, args.name)
        print(f"Installed {out['name']} at {out['path']}. Edit that file to make the role your own.")


@_refusal
def cmd_desk(args):
    from . import agents
    db = _db()
    if args.has:                          # for install.sh: does this role have a desk already?
        sys.exit(0 if agents.has_desk(db, args.role) else 1)
    settings = config_mod.load(paths.config_dir())
    tmux, adapter = tmuxctl.Tmux(settings.tmux_socket), registry.adapters()["claude"]
    if args.install:
        missing = hooks_install.installed(hooks_install.read_settings(_claude_settings()))["missing"]
        if missing:
            sys.exit("Install the hooks first (.venv/bin/nd hooks install): without them Nightdesk cannot see the "
                     "chief's turns. Then run: .venv/bin/nd desk " + args.role + " --install")
        out = agents.call_in(db, paths.data_dir(), tmux, adapter, settings, args.role)
    else:
        out = agents.call(db, paths.data_dir(), tmux, adapter, settings, args.role)
    if out.get("installed"):
        print(f"Installed the {args.role} agent at {out['installed']}. Edit that file to make the role your own.")
    print("Already at its desk." if out.get("already") else "Called in. It greets you in one line and waits.")


@_refusal
def cmd_report(args):
    """A session runs its tests through Nightdesk, which keeps the result for the handoff report (handoff.py)."""
    from . import handoff
    db = _db()
    me = _me()
    if me == "owner":
        sys.exit("nd report is for sessions: it records a session's test runs for its handoff report.")
    row = db.query("SELECT cwd FROM sessions WHERE session_id=?", (me,))
    cwd = (row[0]["cwd"] if row else None) or os.getcwd()
    out = handoff.run_tests(db, me, os.getcwd() if os.path.isdir(os.getcwd()) else cwd, args.tests)
    sys.stdout.write(out["output"])
    print(f"\n[nd report] exit {out['exit']} after {out['seconds']} s; recorded for your handoff report.")
    sys.exit(out["exit"] if 0 <= out["exit"] < 256 else 1)


@_refusal
def cmd_handoff(args):
    """A Claude session hands a task to a second agent in the same project: its own worktree, its report back."""
    from . import control, handoff, registry
    db = _db()
    me = _me()
    adapters = registry.adapters()
    if args.to not in adapters or args.to == "claude":
        sys.exit("Hand off to one of: " + ", ".join(a for a in adapters if a != "claude") + ".")
    row = db.query("SELECT name, cwd FROM sessions WHERE session_id=?", (me,)) if me != "owner" else []
    cwd = (row[0]["cwd"] if row else None) or os.getcwd()
    who = (row[0]["name"] if row else None) or "the owner"
    task = " ".join(args.task).strip()
    if not task:
        sys.exit("Say what the task is.")
    settings = config_mod.load(paths.config_dir())
    display = registry.known()[args.to].get("display", args.to)
    out = control.launch(db, paths.data_dir(), tmuxctl.Tmux(settings.tmux_socket), adapters[args.to], settings,
                         cwd=cwd, name=args.name or f"{display}: {task[:40]}",
                         prompt=handoff.nd_handoff_prompt(task, who, cwd),
                         parent_session_id=me if me != "owner" else None, worker=True, role="worker")
    print(f"Handed to {display} as {out['tmux_session']}. Its report comes back to you by mail; rerun its tests "
          "before relying on it.")


@_refusal
def cmd_review(args):
    """Another agent reviews a pull request, read-only, in its own worktree; the review is mailed, never posted."""
    from . import reviewq
    db = _db()
    me = _me()
    if args.by not in (None, "claude", "grok"):
        sys.exit("Review by claude (a /code-review) or grok.")
    if args.by == "grok" and args.code_review:
        sys.exit("/code-review is Claude Code's: use --code-review or --by grok, not both.")
    built_by = (db.query("SELECT agent FROM sessions WHERE session_id=?", (me,)) or [{"agent": None}])[0]["agent"]
    if args.code_review or args.by == "claude":
        kind = "code-review"
    elif args.by == "grok" or built_by == "claude":
        kind = "grok"                            # the other agent reviews by default
    else:
        kind = "code-review"                     # a Grok session's PR, or the owner's: Claude Code's /code-review
    if args.deep and kind != "grok":
        sys.exit("--deep is for a Grok review; Claude Code's /code-review takes --level.")
    it = reviewq.enqueue(db, os.getcwd(), args.pr, kind, me, level="deep" if args.deep else args.level)
    print(("" if it["new"] else "Already queued. ") + reviewq.waiting_line(db, it)
          + " The review is mailed to you and the chief; answer each point.")


@_refusal
def cmd_reviewers(args):
    """The two reviewer desks: called in or out (the owner or the chief), and their queue."""
    from . import reviewq
    db = _db()
    if args.action in ("on", "off"):
        kinds = reviewq.set_slots(db, paths.data_dir(), args.action == "on", _me(), args.kind or None)
        print(f"Reviewer desk(s) {', '.join(kinds)} {'called in' if args.action == 'on' else 'called out'}.")
    for ln in reviewq.lines(db):
        print(ln)


@_refusal
def cmd_verify(args):
    """Record a verify run on the commit this folder is on (docs/UPKEEP.md section 1). Nightdesk never runs the skill."""
    from . import checks
    out = checks.record_verify(_db(), paths.data_dir(), _me(), os.getcwd(), args.result, " ".join(args.text))
    print(f"Recorded: verify {out['result']} on {out['sha'][:9]} in {out['repo']}.")


@_refusal
def cmd_reviewed(args):
    """A review session records its result on its worktree's head (docs/UPKEEP.md section 3)."""
    from . import checks
    out = checks.record_review(_db(), paths.data_dir(), _me(), os.getcwd(), args.pr, args.findings, " ".join(args.text))
    print(f"Recorded: review of #{args.pr} on {out['sha'][:9]}, {out['findings']} finding(s)."
          + (f" It replaces your earlier record on this commit; nd checks shows only this one." if out.get("replaces") else ""))


@_refusal
def cmd_checks(args):
    """What is recorded on a pull request's head commit against rule 9: verify runs and reviews."""
    from . import checks
    db = _db()
    cwd = os.getcwd()
    if args.project:
        from . import cards
        cwd = cards._find(db, args.project)["cwd"]
    if args.start:
        settings = config_mod.load(paths.config_dir())
        for ln in checks.start_missing(db, paths.data_dir(), tmuxctl.Tmux(settings.tmux_socket), registry.adapters(),
                                       settings, cwd, args.pr, _me(), sensitive=args.sensitive):
            print(ln)
        return
    for ln in checks.status_lines(checks.status(db, cwd, args.pr, sensitive=args.sensitive)):
        print(ln)


@_refusal
def cmd_worktrees(args):
    """The weekly worktree survey: list what could go and the archive, or archive them after the owner's YES on its line."""
    from . import cleanup
    db = _db()
    def say(text):                           # git's undecodable names must not crash the listing
        print(text.encode("utf-8", "surrogateescape").decode("utf-8", "replace"))
    if args.action == "prune":
        if args.item is None:
            sys.exit("Say which board line: --item N.")
        for ln in cleanup.prune(db, paths.data_dir(), args.item, _me()):
            say(ln)
        return
    s = cleanup.survey(db)
    for w in s["remove"]:
        say(f"could go: {w['path']} ({w['branch'] or 'detached'})"
              + (f", {w['ended']} ended session(s) that could not be resumed after" if w["ended"] else ""))
    for w in s["kept"]:
        say(f"kept:     {w['path']}: {w['why']}")
    for repo in s["failed"]:
        say(f"unread:   {repo}: git could not list its worktrees")
    if s.get("unread"):
        say("A live session's current folder could not be read, so every worktree is kept for now.")
    arch = cleanup.archived(db)
    for dest, v in arch:
        at = v.get("at")
        when = cleanup.deletion_day(at) if isinstance(at, (int, float)) else "an unknown day"
        say(f"archived: {dest} (was {v.get('was') or 'unknown'}): deleted no sooner than {when}, once checked again")
    if not s["remove"] and not s["kept"] and not s["failed"] and not arch:
        say("No worktrees Nightdesk made.")


@_refusal
def cmd_failover(args):
    """After the owner's YES on a board item, a stuck Claude session's task continues on a second agent."""
    from . import failover
    db = _db()
    settings = config_mod.load(paths.config_dir())
    out = failover.start(db, paths.data_dir(), tmuxctl.Tmux(settings.tmux_socket), registry.adapters(), settings,
                         session=args.session, to=args.to, item=args.item, caller=_me())
    print(f"{out['from']}'s task continues on {out['to']} as {out['tmux_session']}, in its own worktree. Its report "
          f"goes to {out['from']} when Claude is running again.")


@_refusal
def cmd_board(args):
    """The whiteboard, for sessions (usually the chief). Sessions write lines; only the owner presses."""
    from . import board, mail
    db = _db()
    me = _me()
    text = " ".join(args.text).strip() if args.text else ""
    sid = mail.resolve(db, args.session) if args.session else None
    if sid is None and me != "owner" and me != board.chief_session(db) and args.action in ("ask", "doing", "todo", "rule", "waiting"):
        sid = me          # a project session asking for itself: its line names it, and answers find it
    if sid is None and args.action == "ask" and args.own_window and me != "owner":
        sid = me          # the chief's own window too: only a session's own question is answered there
    ws = None
    if args.workspace:
        from . import workspaces
        names = {w["name"].lower(): w["id"] for w in workspaces.overview(db, True)["workspaces"]}
        if args.workspace.lower() not in names:
            sys.exit(f"There is no workspace called {args.workspace!r}.")
        ws = names[args.workspace.lower()]
    a = args.action
    if a == "show":
        v = board.view(db)
        def block(title, items, extra=lambda i: ""):
            print(f"## {title} ({len(items)})")
            for i in items:
                print(f"  {i['id']:>4}  {i['summary']}{extra(i)}")
        block("Waiting on you", v["waiting"], lambda i: "  [rule]" if i["kind"] == "rule" else "")
        print(f"## Waiting on you in a session's own window ({len(v['in_window'])})")
        for i in v["in_window"]:
            print(f"  {i['id'] if i.get('id') else '-':>4}  {i['session_name']}: {i['summary']}")
        block("Parked", v["parked"])
        def after(i):
            t = [f"{x['to_name']}: {x['words']}" for x in i["trail"][:1]] + [f"see {x['id']}" for x in i["followed_by"]]
            return f"  ({'; '.join(t)})" if t else ""
        block("You said you'd do", v["yours"], after)
        block("Answered today", v["answered"], lambda i: f"  -> {i['answer'].upper()}{after(i)}")
        signing = set(v["signing_in"])
        def proc(i):
            if i["id"] in signing:
                return (f"  [signing in on the host screen; closes with nd board done {i['id']}, or a done line"
                        f" --follows {i['id']}]")
            return f"  -> {i['answer'].upper()}{after(i)}" if i["state"] == "answered" else after(i)
        block("In process", v["following"] + v["in_process"], proc)
        def waits(i):
            since = (i["created_at"] or "")[:10]
            who = f"  [on {i['waiting_on']}, since {since}" + (f", {i['session_name']}" if i.get("session_name") else "")
            return who + (", chase?]" if i["chase"] else "]") + after(i)
        block("Waiting on others", v["waiting_others"], waits)
        block("Done today", v["done"])
        block("Notes", v["notes"])
        import time
        from . import releases
        rel = releases.pending(db)
        code = [r for r in rel if r["kind"] == "code"]       # docs-only waiting is on each project's card
        if code:
            print(f"## Not released yet ({len(code)})")
        for r in code:
            at = r["code_oldest_at"] or r["oldest_at"]
            age = f"waiting {(time.time() - at) / 86400:.1f} days" if at else "waiting since unknown"
            print(f"        {r['project']}: {r['code']} code change(s) on {r['working']}, not in {r['release']}  [{age}]")
        if v["draft"]:
            print("## Draft of the day\n" + v["draft"]["text"])
        return
    if a == "waiting":
        if text.isdigit():
            days = board.rearm(db, int(text), args.chase)
            print(f"Item {text}: the chase clock starts again, {days:g} days from now.")
            return
        if not text or not args.on:
            sys.exit("Write the line and who it waits on, e.g. nd board waiting \"Sam: the signed contract\" --on Sam"
                     " [--session NAME] [--follows N] [--chase DAYS]. Re-arm one: nd board waiting N --chase DAYS.")
        n = board.add_waiting(db, text, args.on, by=me, session_id=sid, workspace_id=ws, follows=args.follows,
                              chase=args.chase, detail=args.detail)
        print(f"Item {n} is on the board under Waiting on others.")
        return
    if a in ("ask", "doing", "todo", "note", "rule") or (a == "done" and not text.isdigit()):
        kind = {"ask": "decision", "doing": "task", "todo": "task", "note": "note", "rule": "rule", "done": "task"}[a]
        if not text:
            sys.exit("Write the line, e.g. nd board ask \"Archive the two old test folders?\" --recommend yes --why ...")
        n = board.add(db, kind, text, by=me, detail=args.detail, recommendation=args.recommend, reasoning=args.why,
                      session_id=sid, workspace_id=ws, done=(a == "done"), follows=args.follows, screen=args.screen,
                      yours=(a == "todo" or args.yours), own_window=(a == "ask" and args.own_window))
        print(f"Item {n} is on the board.")
    elif a == "done":
        board.finish(db, int(text), me)
        print(f"Item {text} moved to Done today.")
    elif a == "withdraw":
        board.withdraw(db, int(text), me)
        print(f"Item {text} withdrawn.")
    elif a == "draft":
        board.set_draft(db, text or sys.stdin.read())
        print("Draft of the day updated.")


@_refusal
def cmd_press(args):
    from . import board
    print(board.verify(_db(), args.item))


def cmd_screen(args):
    """The display the owner sees on the host screen, as shell exports, so a sign-in a session
    starts (gcloud auth login, a CLI that opens a browser) opens there, in the agents' Chrome."""
    import shlex
    from . import screen
    d = screen.find_display()
    if d is None:
        sys.exit("No desktop display was found: nothing of the owner's is running on a screen.")
    out = f"export DISPLAY={shlex.quote(d['display'])}"
    if d.get("xauthority"):
        out += f" XAUTHORITY={shlex.quote(d['xauthority'])}"
    # The agents' browser, so a sign-in opens as a tab there and not in another installed browser
    # that https links may point at. BROWSER is honoured by xdg-open and Python's webbrowser.
    browser = screen.browser()
    if browser:
        out += f" BROWSER={shlex.quote(browser)}"
    print(out)


def cmd_show(args):
    """A session shows the owner a file: a picture (PNG, JPEG) or document (.md, .txt, .pdf) as before; audio or
    video (played in the page); anything else as a download. It appears in its Interact conversation and in Files."""
    import os
    from . import shown
    me = _me()
    if me == "owner":
        sys.exit("nd show is for sessions: the file appears in that session's Interact window.")
    try:
        size = os.stat(args.file).st_size
        with open(args.file, "rb") as f:
            head = f.read(64)
    except OSError as e:
        sys.exit(f"Could not read {args.file}: {e.strerror or e}")
    small = size <= shown.MAX_BYTES
    try:
        shown.kind_of(head)
        is_picture = small
    except shown.NotAPicture:
        is_picture = False
    is_doc = small and not is_picture and (head.startswith(shown.PDF)
                                           or os.path.splitext(args.file)[1].lower() in shown.TEXT_EXT)
    try:
        if is_picture or is_doc:
            with open(args.file, "rb") as f:
                data = f.read(shown.MAX_BYTES + 1)
        if is_picture:
            pid = shown.save(_db(), paths.data_dir(), me, data, args.caption or "")
            print(f"Shown as picture {pid}: the owner sees it in your Interact window on the Nightdesk page.")
        elif is_doc:
            did = shown.save_doc(_db(), paths.data_dir(), me, data, args.file, args.caption or "")
            print(f"Shown as document {did}: the owner can read, copy and download it in your Interact window on the "
                  "Nightdesk page.")
        else:
            mid, kind = shown.save_media(_db(), paths.data_dir(), me, args.file, args.caption or "")
            how = ("play and download it" if kind != "file" else "download it")
            print(f"Shown as file {mid} ({kind}): the owner can {how} in your Interact window and in Files on the "
                  "Nightdesk page.")
    except shown.NotAPicture as e:
        sys.exit(str(e))


@_refusal
def cmd_rules(args):
    from . import board
    db = _db()
    rows, old = board.rules(db), board.retired_rules(db)
    if not rows and not old:
        print("No rules yet. Propose one with: nd board rule \"...\" --detail \"the rule in full\" --why \"...\"")
    for r in rows:
        print(f"{r['id']:>3}. {r['text']}  (agreed on the board, item {r['item_id']})")
    for r in old:   # one short line each: no longer in force
        why = f"retired by rule {r['retired_by']}" if r["retired_by"] else "taken back on the board"
        print(f"{r['id']:>3}. ({why}, {r['retired_at'][:10]}; agreed on the board, item {r['item_id']})")


@_refusal
def cmd_night(args):
    """Night work: queue a task for tonight, list the queue, or read what happened."""
    from . import clock
    db = _db()
    if args.action == "add":
        text = " ".join(args.text).strip()
        me = _me()
        if me != "owner":
            # A session may queue night work only in its own folder (or below it).
            own = db.query("SELECT cwd FROM sessions WHERE session_id=?", (me,))
            home = os.path.realpath(own[0]["cwd"]) if own and own[0]["cwd"] else None
            want = os.path.realpath(os.path.expanduser(args.cwd or ""))
            if not home or os.path.commonpath([home, want]) != home:
                sys.exit("A session may queue night work only in its own folder. Ask the owner for anywhere else.")
        jid = clock.add_job(db, name=args.name or text[:50], kind="night", by=me, target=args.cwd, text=text,
                            model=args.model, effort=args.effort, settings_=config_mod.load(paths.config_dir()))
        print(f"Queued for the night shift as #{jid}. It runs after {clock.get(db, 'night_start')}, "
              "one task at a time, within the usage budget.")
    elif args.action == "list":
        for r in clock.overview(db)["night"]:
            print(f"#{r['id']:<4} {r['health']:8} {r['name']}  ({r['target']})")
    else:
        rep = clock.night_report(db, args.hours)
        for r in rep["runs"]:
            where = f" [{r['session']}]" if r["session"] else ""
            print(f"{r['started']} {r['status']:7} {r['name']}{where}\n    {(r['result'] or '').strip()[:300]}")
        if not rep["runs"]:
            print("Nothing ran in that time.")
        if rep["still_queued"]:
            print("Still queued: " + ", ".join(rep["still_queued"]))
        if rep["note"]:
            print("Note: " + rep["note"])


@_refusal
def cmd_projects(args):
    """Every project in one line each, or one project's card. Sessions may suggest a note (--suggest); only the
    owner, on the page, makes it the note."""
    from . import cards
    db = _db()
    if args.suggest is not None:
        if not args.name:
            sys.exit('Name the project: nd projects NAME --suggest "what it is, who it is for, what a new session should know"')
        r = cards.suggest(db, paths.data_dir(), " ".join(args.name), args.suggest, _me())
        print(f"Suggested a note for {r['project']}. The owner sees it in the project's card and decides; it is not "
              "the note until they save it.")
        return
    if args.move or args.rename is not None or args.workspace is not None:
        from . import moves, workspaces
        if not args.name:
            sys.exit("Name the project: nd projects NAME [--move NEWPATH] [--rename NAME] [--workspace WS]")
        who, cwd = _me(), cards._find(db, " ".join(args.name))["cwd"]
        if args.move or args.rename is not None:
            r = moves.move(db, paths.data_dir(), cwd, args.move, args.rename, who)
            done = ", ".join(f"{v} {k}" for k, v in r["counts"].items() if v) or "no other records"
            if r["cwd"] != r["old"]:
                print(f"Moved {r['old']} to {r['cwd']}: {done}. The note, history and card came along.")
            if r["name"]:
                print(f"Named it {r['name']}.")
            cwd = r["cwd"]
        if args.workspace is not None:
            workspaces.file_by_name(db, paths.data_dir(), cwd, args.workspace, who)
            print(f"Filed it in {args.workspace if args.workspace.lower() not in ('none', 'unassigned', '') else 'Unassigned'}.")
        return
    if args.name:
        print("\n".join(cards.lines(cards.card(db, " ".join(args.name)))))
        return
    ws = {r["id"]: r["name"] for r in db.query("SELECT id, name FROM workspaces")}
    notes = {r["cwd"] for r in db.query("SELECT cwd FROM projects WHERE note IS NOT NULL AND note != ''")}
    drafts = {r["cwd"] for r in db.query("SELECT cwd FROM projects WHERE suggested IS NOT NULL")}
    ps = sorted(queries.projects(db), key=lambda p: p["last_worked"] or p["started"] or "", reverse=True)
    for p in ps:
        print(f"{p['project'][:26]:26} {ws.get(p['workspace_id'], 'Unassigned')[:14]:14} "
              f"{(p['last_worked'] or '')[:10] or 'not yet':10} {p['sessions']:>4} sess"
              f"{' ' + str(p['live']) + ' live' if p['live'] else '':8} {'note' if p['cwd'] in notes else 'drft' if p['cwd'] in drafts else '    '} {p['cwd']}")
    print(f"{len(ps)} projects. `nd projects NAME` shows one project's card.")


def cmd_registers(args):
    """Open decisions and owner-only actions in the projects' govkit decision registers."""
    from . import registers
    db = _db()
    items = registers.refresh(db, force=True)
    if not items:
        print("No project keeps a govkit decision register.")
    for r in items:
        print(f"{r['project']}  ({r['repo']}#{r['issue']})" + (f"  {r['error']}" if r.get("error") else ""))
        for d in r["decisions"]:
            print(f"  {d['id']}  {d['question']}" + (f"  [by: {d['decide_by']}]" if d["decide_by"] else ""))
        for a in r["actions"]:
            print(f"  owner action {a['num']}: {a['action']}")
        if not (r["decisions"] or r["actions"]):
            print("  nothing open")


@_refusal
def cmd_switch(args):
    from . import clock
    db = _db()
    _owner_only("sets NIGHT, AFK and autopilot")
    key = {"night": "night_mode", "afk": "afk", "autopilot": "autopilot"}[args.which]
    if args.which == "night":
        if args.state not in ("auto", "on", "off"):
            sys.exit("NIGHT is auto, on or off.")
        value = args.state
    else:
        if args.state not in ("on", "off"):
            sys.exit("That switch is on or off.")
        value = "1" if args.state == "on" else "0"
    clock.update_settings(db, {key: value})
    clock.write_switch_file(db, paths.data_dir())
    print(json.dumps(clock.switches(db)))


@_refusal
def cmd_jobs(args):
    from . import clock
    o = clock.overview(_db())
    print(f"{o['healthy']} of {o['total']} routines healthy" + (f" (not: {', '.join(o['bad'])})" if o["bad"] else ""))
    for r in o["routines"]:
        print(f"#{r['id']:<4} {r['health']:8} {r['name']:28} {r['schedule']:24} {r['result'][:70]}")


def cmd_doctor(args):
    import shutil
    data, cfg = paths.data_dir(), paths.config_dir()
    checks = platforms.facts() + [
        ("data folder", str(data), data.is_dir()),
        ("config folder", str(cfg), cfg.is_dir()),
        ("passphrase set", "", auth.is_configured(cfg)),
        ("tmux", shutil.which("tmux") or "not found", bool(shutil.which("tmux"))),
        ("claude", shutil.which("claude") or "not found", bool(shutil.which("claude"))),
    ]
    saved = _saved_path()
    svc = shutil.which("claude", path=saved) if saved else None
    checks.append(("service PATH saved", "" if saved else "run `nd env capture`", bool(saved)))
    checks.append(("claude for services", svc or "not on the saved PATH", bool(svc)))
    try:
        st = hooks_install.installed(hooks_install.read_settings(_claude_settings()))
        checks.append(("hooks installed", f"{len(st['events'])}/{len(hooks_install.EVENTS)} events",
                       not st["missing"]))
        checks.append(("status line", "", st["statusline"]))
    except Exception as e:
        checks.append(("hooks installed", f"could not read settings: {e}", False))
    from . import claude_token
    t = claude_token.state()          # never the token: only whether the file is there and usable
    checks.append(("claude token", (t["problem"] or f"{t['path']} (used {t['used']})") if t["set"] or t["problem"] else "not set (optional)",
                   not t["problem"]))
    for name, detail, ok in checks:
        print(f"{'ok ' if ok else 'NO '} {name:18} {detail}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="nd", description="Nightdesk: a home for your Claude Code agents.")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the server (this machine only)")
    s.add_argument("--port", type=int)
    s.set_defaults(fn=cmd_serve)

    sub.add_parser("passwd", help="set the passphrase for the web page").set_defaults(fn=cmd_passwd)

    s = sub.add_parser("hooks", help="install or remove the Claude Code hooks")
    s.add_argument("action", choices=["install", "uninstall", "status"])
    s.add_argument("--yes", action="store_true", help="apply without asking")
    s.add_argument("--no-statusline", action="store_true", help="do not add the status line command")
    s.set_defaults(fn=cmd_hooks)

    sub.add_parser("import", help="import transcripts now").set_defaults(fn=cmd_import)
    sub.add_parser("status", help="drain events, check liveness, list live sessions").set_defaults(fn=cmd_status)

    s = sub.add_parser("standing", help="sessions brought back after a reboot")
    s.add_argument("action", choices=["list", "add", "rm", "up", "reset"])
    s.add_argument("key", nargs="?")
    s.add_argument("--id")
    s.add_argument("--name")
    s.add_argument("--cwd")
    s.add_argument("--no-remote-control", action="store_true")
    s.set_defaults(fn=cmd_standing)

    s = sub.add_parser("adopt", help="move a session running elsewhere into Nightdesk's tmux")
    s.add_argument("key", help="a name, a project, or the start of a session id")
    s.add_argument("--yes", action="store_true")
    s.set_defaults(fn=cmd_adopt)

    s = sub.add_parser("workspace", help="list, add, or file project folders into workspaces")
    s.add_argument("action", choices=["list", "add", "assign"])
    s.add_argument("names", nargs="*")
    s.set_defaults(fn=cmd_workspace)

    s = sub.add_parser("live", help="what is running and what each session is doing")
    s.set_defaults(fn=cmd_live)

    s = sub.add_parser("sessions", help="find sessions")
    s.add_argument("--q", default="")
    s.add_argument("--limit", type=int, default=30)
    s.set_defaults(fn=cmd_sessions)

    s = sub.add_parser("read", help="read the last turns of a session")
    s.add_argument("key", help="a desk name, a session name, or the start of a session id")
    s.add_argument("--turns", type=int, default=6)
    s.add_argument("--chars", type=int, default=2000)
    s.set_defaults(fn=cmd_read)

    s = sub.add_parser("mail", help="message another session (send) or read the log (log)")
    s.add_argument("action", choices=["send", "log"])
    s.add_argument("--to")
    s.add_argument("--limit", type=int, default=20)
    s.add_argument("--item", type=int, help="the board item this mail is about; its answer shows there")
    s.add_argument("--fyi", action="store_true", help="no answer expected, so none is waited for")
    s.add_argument("text", nargs="*")
    s.set_defaults(fn=cmd_mail)

    s = sub.add_parser("tiers", help="model tiers per provider, and the tier each role uses")
    s.set_defaults(fn=cmd_tiers)

    s = sub.add_parser("launch", help="start a session in tmux (from a session: a worker)")
    s.add_argument("--name", required=True)
    s.add_argument("--cwd", required=True)
    s.add_argument("--tier", choices=("light", "normal", "hard", "premium", "default"),
                   help="the model and effort from the tier table (nd tiers); with light to premium, --model or --effort replaces "
                        "that half; with default or no --tier, --model or --effort is used on its own")
    s.add_argument("--model")
    s.add_argument("--effort")
    s.add_argument("prompt", nargs="*")
    s.add_argument("--prompt", dest="prompt_opt")
    s.add_argument("--for-owner", action="store_true",
                   help="the owner asked for this session: it is not your worker, it is filed like any session")
    s.add_argument("--allow-rewrite", type=int, metavar="ITEM",
                   help="this session may rewrite history or force-push: only on the owner's YES on board item ITEM")
    s.set_defaults(fn=cmd_launch)

    s = sub.add_parser("session", help="rename a session, or detach a worker from the session that started it")
    s.add_argument("session", nargs="+", help="its name, or the start of its id")
    s.add_argument("--rename", metavar="NAME")
    s.add_argument("--detach", action="store_true")
    s.set_defaults(fn=cmd_session)

    s = sub.add_parser("agents", help="named agents: list templates, or install one")
    s.add_argument("action", choices=["list", "install", "update"])
    s.add_argument("template", nargs="?")
    s.add_argument("--name")
    s.set_defaults(fn=cmd_agents)

    s = sub.add_parser("report", help="run a test command and record the result for your handoff report")
    s.add_argument("--tests", required=True, help="the test command, run in your folder")
    s.set_defaults(fn=cmd_report)

    s = sub.add_parser("handoff", help="hand a task to a second agent (its own worktree; its report comes back)")
    s.add_argument("--to", required=True, help="the agent, e.g. grok")
    s.add_argument("--name", help="the new session's name")
    s.add_argument("task", nargs="+")
    s.set_defaults(fn=cmd_handoff)

    s = sub.add_parser("review", help="another agent reviews a pull request, read-only; mailed to you and the chief")
    s.add_argument("pr", type=int)
    s.add_argument("--by", help="claude (a /code-review) or grok; default: the agent that did not build it")
    s.add_argument("--level", choices=["low", "medium", "high"], default="medium",
                   help="how hard /code-review looks: low keeps only high-confidence bugs (default medium)")
    s.add_argument("--code-review", action="store_true", help="queue a /code-review by the Reviewer desk (the default for --by claude)")
    s.add_argument("--deep", action="store_true", help="a full Grok review (it reads the tree; step-limited by the per-review cap) instead of the diff-only default")
    s.set_defaults(fn=cmd_review)

    s = sub.add_parser("reviewers", help="the reviewer desks and their queue; on/off calls them in or out (owner or chief)")
    s.add_argument("action", nargs="?", choices=["show", "on", "off"], default="show")
    s.add_argument("--kind", action="append", choices=["code-review", "grok", "claude"])
    s.set_defaults(fn=cmd_reviewers)

    s = sub.add_parser("verify", help="record a verify run on this folder's commit: pass or fail, and what it saw")
    s.add_argument("result", choices=["pass", "fail"])
    s.add_argument("text", nargs="+")
    s.set_defaults(fn=cmd_verify)

    s = sub.add_parser("reviewed", help="a review session records its result: --findings N and a summary")
    s.add_argument("pr", type=int)
    s.add_argument("--findings", required=True)
    s.add_argument("text", nargs="+")
    s.set_defaults(fn=cmd_reviewed)

    s = sub.add_parser("worktrees", help="worktrees Nightdesk made that could go (show), or move them to the 30-day archive after the owner's YES (prune --item N)")
    s.add_argument("action", nargs="?", choices=["show", "prune"], default="show")
    s.add_argument("--item", type=int)
    s.set_defaults(fn=cmd_worktrees)

    s = sub.add_parser("checks", help="verify runs and reviews recorded on a pull request's head commit")
    s.add_argument("pr", type=int)
    s.add_argument("--project", help="the project the PR belongs to (default: this folder's repository)")
    s.add_argument("--start", action="store_true", help="queue the reviews rule 9 needs that its head still lacks")
    s.add_argument("--sensitive", action="store_true",
                   help="it changes sign-in, security, permissions or data migrations: a second review is needed too")
    s.set_defaults(fn=cmd_checks)

    s = sub.add_parser("failover", help="after the owner's YES on item N, continue a stuck Claude session on another agent")
    s.add_argument("session")
    s.add_argument("--to", required=True)
    s.add_argument("--item", type=int, required=True, help="the board item the owner answered YES")
    s.set_defaults(fn=cmd_failover)

    s = sub.add_parser("desk", help="call a named agent to its desk")
    s.add_argument("role")
    s.add_argument("--install", action="store_true", help="install the agent from its template first if missing")
    s.add_argument("--has", action="store_true", help="exit 0 if this role has a desk, 1 if not; prints nothing")
    s.set_defaults(fn=cmd_desk)

    s = sub.add_parser("board", help="the whiteboard: show, ask, doing, todo, waiting, done, note, rule, withdraw, draft")
    s.add_argument("action", choices=["show", "ask", "doing", "todo", "waiting", "done", "note", "rule", "withdraw", "draft"])
    s.add_argument("text", nargs="*")
    s.add_argument("--detail", help="what sits behind the 'more' pill")
    s.add_argument("--recommend", help="your recommendation (a decision)")
    s.add_argument("--why", help="your reasoning")
    s.add_argument("--session", help="the session the line is about")
    s.add_argument("--workspace", help="the workspace it belongs to (default: the session's)")
    s.add_argument("--follows", type=int, help="the item this line follows up")
    s.add_argument("--on", help="waiting: who the line waits on")
    s.add_argument("--chase", type=float, help="waiting: days before it is due a chase (default 3)")
    s.add_argument("--yours", action="store_true",
                   help="a YES hands the work to the owner: it goes on their to-do list (ask)")
    s.add_argument("--screen", action="store_true",
                   help="the owner must do it in the agents' browser on this machine (a sign-in): adds an Open host screen button")
    s.add_argument("--session-own-window", dest="own_window", action="store_true",
                   help="ask: the owner answers in your own window (your permission check stopped a step): an Open its"
                        " window button instead of YES or NO; it closes when you move on")
    s.set_defaults(fn=cmd_board)

    s = sub.add_parser("screen", help="nd screen env: the host screen's display, to start a sign-in on it")
    s.add_argument("verb", choices=["env"])
    s.set_defaults(fn=cmd_screen)

    s = sub.add_parser("press", help="check the owner's press on a board item: nd press verify N")
    s.add_argument("verb", choices=["verify"])
    s.add_argument("item", type=int)
    s.set_defaults(fn=cmd_press)

    sub.add_parser("rules", help="the triage rules the owner has agreed").set_defaults(fn=cmd_rules)
    s = sub.add_parser("show", help="show the owner a picture (PNG, JPEG) or a document (.md, .txt, .pdf) in your Interact window")
    s.add_argument("file")
    s.add_argument("--caption", help="one line under the picture")
    s.set_defaults(fn=cmd_show)

    s = sub.add_parser("night", help="the night shift: add a task, list the queue, or report what ran")
    s.add_argument("action", choices=["add", "list", "report"])
    s.add_argument("text", nargs="*")
    s.add_argument("--cwd", help="the folder the task works in")
    s.add_argument("--name")
    s.add_argument("--model")
    s.add_argument("--effort")
    s.add_argument("--hours", type=float, default=16, help="report: how far back")
    s.set_defaults(fn=cmd_night)

    s = sub.add_parser("switch", help="set NIGHT (auto|on|off), AFK or autopilot (on|off)")
    s.add_argument("which", choices=["night", "afk", "autopilot"])
    s.add_argument("state")
    s.set_defaults(fn=cmd_switch)

    sub.add_parser("routines", help="routines and their health").set_defaults(fn=cmd_jobs)

    s = sub.add_parser("env", help="save this shell's PATH for the services (capture) or show it")
    s.add_argument("action", choices=["capture", "show"])
    s.set_defaults(fn=cmd_env)

    s = sub.add_parser("projects", help="every project in a line, or one project's card (nd projects NAME)")
    s.add_argument("name", nargs="*")
    s.add_argument("--suggest", metavar="TEXT", help="draft the owner's note for this project; they decide on the page")
    s.add_argument("--move", metavar="NEWPATH", help="the project's folder moved here: every record follows it")
    s.add_argument("--rename", metavar="NAME", help="the project's new name")
    s.add_argument("--workspace", metavar="WS", help="file the project in this workspace (or none)")
    s.set_defaults(fn=cmd_projects)
    sub.add_parser("registers", help="open decisions in the projects' govkit decision registers").set_defaults(fn=cmd_registers)
    sub.add_parser("doctor", help="check the installation").set_defaults(fn=cmd_doctor)

    # Older argparse (before Python 3.13.x/3.14) leaves free text that follows an option, as in
    # `nd night add --cwd DIR "task"`, unparsed. Fold such words back into the command's text.
    args, extra = p.parse_known_args(argv)
    if extra:
        field = next((f for f in ("text", "prompt", "names") if isinstance(getattr(args, f, None), list)), None)
        if field is None or any(x.startswith("-") for x in extra):
            p.error("unrecognized arguments: " + " ".join(extra))
        setattr(args, field, getattr(args, field) + extra)
    if getattr(args, "prompt_opt", None):
        args.prompt = [args.prompt_opt]
    platforms.refuse(args.cmd)
    args.fn(args)


if __name__ == "__main__":
    main()
