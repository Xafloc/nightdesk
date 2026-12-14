"""The owner's look, kept on the server so every tab and device starts with it.

The theme choice travels: `theme` (a theme id or "auto") and the day and night picks Auto uses, and the
seasons: `seasonal` (on, off, shuffle or a scene id) and `shuffle_every` (minutes). Motion stays per browser. The page keeps a local copy too, so it draws the right theme before
this answers. Ids are checked only for shape here; the page knows the theme list and falls back to Noir.
"""
from __future__ import annotations

import re

from . import clock
from .db import DB

KEYS = ("theme", "theme_light", "theme_dark", "seasonal", "shuffle_every")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")


def look(db: DB) -> dict:
    """The saved choices; a key never chosen is absent, not a default."""
    out = {}
    for k in KEYS:
        v = clock.get(db, "look_" + k)
        if v:
            out[k] = v
    return out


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
