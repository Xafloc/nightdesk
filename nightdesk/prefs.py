"""The owner's look, kept on the server so every tab and device starts with it.

The theme choice travels: `theme` (a theme id or "auto") and the day and night picks Auto uses, and the
seasons: `seasonal` (on, off, shuffle or a scene id), `shuffle_every` (minutes) and `shuffle_hold` (a scene picked while
shuffling, `<until, epoch seconds>-<id>`: shown until the next change, then shuffling carries on). Motion stays per browser. The page keeps a local copy too, so it draws the right theme before
this answers. Ids are checked only for shape here; the page knows the theme list and falls back to Noir.
"""
from __future__ import annotations

import json
import re

from . import clock
from .db import DB

KEYS = ("theme", "theme_light", "theme_dark", "seasonal", "shuffle_every", "shuffle_hold")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")


def look(db: DB) -> dict:
    """The saved choices; a key never chosen is absent, not a default."""
    out = {}
    for k in KEYS:
        v = clock.get(db, "look_" + k)
        if v:
            out[k] = v
    return out


FOLD_KEY = "board_folds"
_SECTION = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
NEVER_FOLDED = {"waiting-on-you"}    # a decision must never hide behind a fold
MAX_FOLDS = 60


def folds(db: DB) -> dict:
    """Which board sections the owner folded (True) or opened (False); a section never touched is absent."""
    try:
        v = json.loads(clock.get(db, FOLD_KEY) or "{}")
    except ValueError:
        return {}
    return {k: bool(x) for k, x in v.items() if isinstance(k, str) and _SECTION.match(k)} if isinstance(v, dict) else {}


def save_fold(db: DB, section, folded) -> dict:
    if not isinstance(section, str) or not _SECTION.match(section):
        raise ValueError("not a section")
    if section in NEVER_FOLDED:
        raise ValueError("Waiting on you stays open")
    cur = folds(db)
    cur[section] = bool(folded)
    if len(cur) > MAX_FOLDS:
        raise ValueError("too many sections")
    clock.put(db, FOLD_KEY, json.dumps(cur, sort_keys=True))
    return cur


def save(db: DB, changes: dict) -> dict:
    """Store the given keys. Unknown keys and badly formed ids are refused, nothing half-saved."""
    clean = {}
    for k, v in (changes or {}).items():
        if k not in KEYS or not isinstance(v, str) or not _ID.match(v):
            raise ValueError(f"not a look setting: {k}")
        clean[k] = v
    for k, v in clean.items():
        clock.put(db, "look_" + k, v)
    return look(db)
