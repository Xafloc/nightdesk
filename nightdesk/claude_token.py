"""The owner's long-lived Claude token (from `claude setup-token`), for the sessions Nightdesk starts.

The token lives in `<config>/claude-token`, mode 600, outside any repository. The owner puts it
there; Nightdesk never writes, copies, logs or refreshes it. When the file exists, a session's
command is wrapped so the token is read inside the session's own process (`with_token.py`) and
never appears on a command line or in tmux. Without the file, sessions start exactly as before.
"""
from __future__ import annotations

import sys
from pathlib import Path

from . import paths
from .with_token import read_token

WRAPPER = Path(__file__).resolve().parent / "with_token.py"


def path() -> Path:
    return paths.config_dir() / "claude-token"


def wrap(argv: list[str]) -> list[str]:
    """The command to start a session with: through the wrapper when a token file exists."""
    if not path().exists() and not path().is_symlink():
        return argv
    return [sys.executable, "-I", str(WRAPPER), str(path()), "--", *argv]


def state() -> dict:
    """For `nd doctor`: whether the file is there and usable. Never the token itself."""
    p = path()
    if not p.exists() and not p.is_symlink():
        return {"path": str(p), "set": False, "problem": None}
    token, why = read_token(str(p))
    return {"path": str(p), "set": bool(token), "problem": why}
