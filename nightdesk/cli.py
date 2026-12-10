"""`nd`: the Nightdesk command line."""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import sys
from pathlib import Path

from . import auth, config as config_mod, hooks_install, importer, inbox, liveness, paths, queries
from . import registry, standing, tmuxctl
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
                     remote_control=not args.no_remote_control)
        print(f"{args.name} is now a standing session.")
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
        f.write("# Written by `nd env capture`. Read by the Nightdesk systemd units.\n" + "\n".join(lines) + "\n")
    os.replace(tmp, target)
    print(f"Saved {', '.join(k for k in ENV_KEYS if os.environ.get(k))} to {target}.")
    print("Restart Nightdesk to use it: systemctl --user restart nightdesk")


def _saved_path() -> str | None:
    f = paths.config_dir() / "env"
    if f.exists():
        for line in f.read_text().splitlines():
            if line.startswith("PATH="):
                return line[5:]
    return None


def cmd_doctor(args):
    import shutil
    data, cfg = paths.data_dir(), paths.config_dir()
    checks = [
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

    s = sub.add_parser("env", help="save this shell's PATH for the services (capture) or show it")
    s.add_argument("action", choices=["capture", "show"])
    s.set_defaults(fn=cmd_env)

    sub.add_parser("doctor", help="check the installation").set_defaults(fn=cmd_doctor)

    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
