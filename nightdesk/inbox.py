"""Drain hook event files from the inbox into the ledger."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import ledger
from .db import DB

REQUIRED = ("event_id", "agent", "agent_session_id", "event")
KEEP_DAYS = 14


def drain(db: DB, data: Path) -> dict:
    """Apply every complete event file, oldest first. Returns counts."""
    inbox = data / "inbox"
    events = []
    bad = []
    for entry in os.scandir(inbox):
        if not entry.name.endswith(".json"):
            continue  # .tmp files are still being written
        try:
            with open(entry.path) as f:
                ev = json.load(f)
            if not isinstance(ev, dict) or any(not ev.get(k) for k in REQUIRED):
                raise ValueError("missing required field")
            events.append((ev.get("ts") or "", entry.path, ev))
        except (OSError, ValueError) as e:
            bad.append((entry.path, repr(e)))
    events.sort(key=lambda t: t[0])

    day = time.strftime("%Y-%m-%d")
    done_dir = data / "processed" / day
    applied = dupes = 0
    if events or bad:
        done_dir.mkdir(parents=True, exist_ok=True)
    if events:
        with db as conn:
            for _, _, ev in events:
                if ledger.apply_event(conn, ev):
                    applied += 1
                else:
                    dupes += 1
        # Only after the commit: a crash before this point replays the files,
        # and replays are ignored as duplicates.
        for _, path, _ in events:
            os.replace(path, done_dir / os.path.basename(path))
    if bad:
        bad_dir = done_dir / "bad"
        bad_dir.mkdir(exist_ok=True)
        for path, _ in bad:
            try:
                os.replace(path, bad_dir / os.path.basename(path))
            except OSError:
                pass
    return {"applied": applied, "duplicates": dupes, "bad": len(bad)}


def prune_processed(data: Path, keep_days: int = KEEP_DAYS) -> int:
    """Delete audit copies older than keep_days. The events table keeps the record."""
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - keep_days * 86400))
    removed = 0
    root = data / "processed"
    if not root.is_dir():
        return 0
    for day in os.scandir(root):
        if day.is_dir() and day.name < cutoff:
            for dirpath, _, files in os.walk(day.path, topdown=False):
                for name in files:
                    os.unlink(os.path.join(dirpath, name))
                    removed += 1
                os.rmdir(dirpath)
    return removed
