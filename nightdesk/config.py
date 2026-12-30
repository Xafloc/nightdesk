"""Settings. config.toml in the config folder is the only source; every key is optional."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import tiers as _tiers

LOOPBACK = ("127.0.0.1", "::1", "localhost")


@dataclass
class Settings:
    host: str = "127.0.0.1"
    port: int = 4747
    tmux_socket: str = "nightdesk"
    restore_standing: bool = True
    # Sessions may only be launched in folders under one of these. Default: the home folder.
    launch_roots: tuple[str, ...] = ()
    remote_control: bool = True
    # Workers: review desks, night tasks, and sessions another session starts (nd launch, handoff, failover). They
    # are short-lived and nobody reaches them from the Claude apps, so Remote Control is off for them by default.
    remote_control_workers: bool = False
    # Host names the page may be reached by, besides localhost and IP addresses. A leading "*."
    # matches any name ending in the rest. Anything else is refused (DNS rebinding).
    allowed_hosts: tuple[str, ...] = ("*.ts.net",)
    # Grok Build sessions (docs/SECOND-AGENT.md): Grok ignores Claude Code's permission rules for Nightdesk's
    # sessions (owner), so its own mode and deny rules come from here. Never push, merge or release.
    grok_permission_mode: str = "acceptEdits"
    grok_mode: str = "headless"         # or "acp": one long-lived `grok agent stdio` (docs/SECOND-AGENT.md, phase 4)
    grok_deny: tuple[str, ...] = ("Bash(git push*)", "Bash(gh pr merge*)", "Bash(gh release*)", "Bash(git remote*)")
    # The Sunday worktree survey (cleanup.py): more process names (as in /proc/PID/comm) that hide their folder and
    # work in no worktree, beside the built-in ssh-agent, gpg-agent and systemd. Empty by default.
    worktree_skip_processes: tuple[str, ...] = ()
    # Model tiers and roles (tiers.py, #187): [tiers] and [roles]. A line Nightdesk cannot use keeps the defaults
    # and says why (tiers_error), rather than stopping the server.
    tiers: dict = field(default_factory=lambda: _tiers.load({}))
    tiers_error: str | None = None


def load(config: Path) -> Settings:
    tiers = _tiers
    s = Settings()
    path = config / "config.toml"
    if path.is_file():
        with open(path, "rb") as f:
            data = tomllib.load(f)
        try:
            s.tiers = tiers.load(data)
        except tiers.TierError as e:
            s.tiers_error = f"config.toml: {e} The default tiers are used until it is fixed."
        server = data.get("server", {})
        s.host = str(server.get("host", s.host))
        s.port = int(server.get("port", s.port))
        if "allowed_hosts" in server:
            s.allowed_hosts = tuple(str(h).lower() for h in server["allowed_hosts"])
        s.tmux_socket = str(data.get("tmux", {}).get("socket", s.tmux_socket))
        s.restore_standing = bool(data.get("standing", {}).get("restore_at_start", s.restore_standing))
        launch = data.get("launch", {})
        s.launch_roots = tuple(str(Path(r).expanduser()) for r in launch.get("roots", ()))
        s.remote_control = bool(launch.get("remote_control", s.remote_control))
        s.remote_control_workers = bool(launch.get("remote_control_workers", s.remote_control_workers))
        grok = data.get("grok", {})
        s.grok_permission_mode = str(grok.get("permission_mode", s.grok_permission_mode))
        if grok.get("mode") in ("headless", "acp"):
            s.grok_mode = grok["mode"]
        if "deny" in grok:
            s.grok_deny = tuple(str(r) for r in grok["deny"])
        s.worktree_skip_processes = tuple(str(n) for n in data.get("worktrees", {}).get("skip_processes", ()))
    if not s.launch_roots:
        s.launch_roots = (str(Path.home()),)
    if s.host not in LOOPBACK:
        raise SystemExit(
            f"Refusing to listen on {s.host}. Nightdesk can type into your sessions, so it only "
            "listens on this machine. Reach it from elsewhere through a private network, for "
            "example `tailscale serve`. See README.")
    return s
