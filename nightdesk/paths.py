"""Where Nightdesk keeps things. Runtime data never lives in the repository.

The hook scripts are standalone and repeat the data_dir() rule; tests/test_hook.py
checks that the two stay in step.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

DATA_SUBDIRS = ("inbox", "processed", "status", "mail", "launches", "logs", "backups", "uploads")


def data_dir() -> Path:
    if os.environ.get("NIGHTDESK_DATA"):
        return Path(os.environ["NIGHTDESK_DATA"])
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return Path(base) / "nightdesk"


def config_dir() -> Path:
    if os.environ.get("NIGHTDESK_CONFIG"):
        return Path(os.environ["NIGHTDESK_CONFIG"])
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(base) / "nightdesk"


def ensure_dirs() -> Path:
    d = data_dir()
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    for sub in DATA_SUBDIRS:
        (d / sub).mkdir(exist_ok=True)
    c = config_dir()
    c.mkdir(parents=True, exist_ok=True)
    os.chmod(c, 0o700)
    return d


def db_path() -> Path:
    return data_dir() / "nightdesk.sqlite"
