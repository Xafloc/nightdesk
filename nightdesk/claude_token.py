"""The owner's long-lived Claude token (from `claude setup-token`), for the sessions Nightdesk starts.

The token lives in `<config>/claude-token`, mode 600, outside any repository. The owner puts it
there; Nightdesk never writes, copies, logs or refreshes it.

The token is the fallback, not the default: it is inference-only, and Claude Code refuses Remote
Control to a session running on it. So a session starts on the owner's stored claude.ai login while
that login is usable, judged only by its expiry fields (`stored_login_until`), and through the
wrapper only when there is none (or it has expired, or the expiry cannot be read, as on macOS where
it lives in the Keychain), or when `logins.py` restarts a session that asked for /login
(`wrap(..., force=True)`). Through the wrapper, the token is read inside the session's own process
(`with_token.py`) and never appears on a command line or in tmux. Without the token file, sessions
start exactly as before.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from . import paths
from .with_token import read_token

WRAPPER = Path(__file__).resolve().parent / "with_token.py"
VAR = "CLAUDE_CODE_OAUTH_TOKEN"
MARGIN = 24 * 3600      # a login that lapses within a day is treated as lapsed: sessions run for days


def path() -> Path:
    return paths.config_dir() / "claude-token"


def credentials_file() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")) / ".credentials.json"


def stored_login_until() -> float | None:
    """When the owner's stored claude.ai login stops working (epoch seconds), or None when there is
    none or it cannot be read. Only the expiry fields are kept; the file is never written, and its
    tokens are never returned, logged or copied."""
    try:
        with open(credentials_file(), encoding="utf-8") as f:
            o = json.load(f).get("claudeAiOauth")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(o, dict) or not o.get("refreshToken"):
        return None
    ms = o.get("refreshTokenExpiresAt") or o.get("expiresAt")
    return ms / 1000 if isinstance(ms, (int, float)) and not isinstance(ms, bool) else None


def stored_login_usable(now: float | None = None) -> bool:
    until = stored_login_until()
    return until is not None and until > (time.time() if now is None else now) + MARGIN


def wrap(argv: list[str], force: bool = False) -> list[str]:
    """The command to start a session with: on the stored login while it is usable (Remote Control
    needs it), else through the wrapper when a token file exists. `force` is the /login fallback."""
    if not path().exists() and not path().is_symlink():
        return argv
    if not force and stored_login_usable():
        return argv
    return [sys.executable, "-I", str(WRAPPER), str(path()), "--", *argv]


def state() -> dict:
    """For `nd doctor`: whether the file is there and usable. Never the token itself."""
    p = path()
    if not p.exists() and not p.is_symlink():
        return {"path": str(p), "set": False, "problem": None}
    token, why = read_token(str(p))
    return {"path": str(p), "set": bool(token), "problem": why,
            "used": "as the /login fallback only" if stored_login_usable() else "for every new session"}
