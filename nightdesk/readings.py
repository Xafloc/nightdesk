"""Context and usage readings, as the agent itself reported them.

The status line script drops one small file per session into <data>/status/.
Nothing here is estimated: a figure the vendor did not report stays None.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from .db import DB

# How long each named window lasts. A window we do not know gets no "time" bar.
WINDOW_SECONDS = {"five_hour": 5 * 3600, "seven_day": 7 * 86400}
WINDOW_LABELS = {"five_hour": "5h", "seven_day": "7d"}
STALE_FILE_DAYS = 30


def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def ingest(db: DB, data: Path) -> int:
    """Load new or changed reading files. Returns how many were stored."""
    folder = data / "status"
    stored = 0
    known = {(r["agent"], r["agent_session_id"]): r["read_at"]
             for r in db.query("SELECT agent, agent_session_id, read_at FROM readings")}
    rows = []
    cutoff = time.time() - STALE_FILE_DAYS * 86400
    for e in os.scandir(folder):
        if not e.name.endswith(".json"):
            continue
        try:
            if e.stat().st_mtime < cutoff:
                os.unlink(e.path)   # the database keeps the last reading
                continue
            with open(e.path) as f:
                d = json.load(f)
            agent, asid, read_at = d["agent"], d["agent_session_id"], float(d["read_at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if known.get((agent, asid)) == read_at:
            continue
        model = d.get("model") if isinstance(d.get("model"), dict) else {}
        cw = d.get("context_window") if isinstance(d.get("context_window"), dict) else {}
        rl = d.get("rate_limits") if isinstance(d.get("rate_limits"), dict) and d["rate_limits"] else None
        ctx_tokens = _num(cw.get("total_input_tokens"))
        # Before a session's first reply the agent reports 0 tokens and 0%. That is "not
        # measured yet", not an empty context, so it is stored as unknown.
        ctx_pct = _num(cw.get("used_percentage")) if ctx_tokens else None
        rows.append((agent, asid, read_at, model.get("id"), model.get("display_name"),
                     ctx_pct, ctx_tokens or None,
                     _num(cw.get("context_window_size")), json.dumps(rl) if rl else None))
    if rows:
        with db as conn:
            conn.executemany(
                "INSERT INTO readings(agent, agent_session_id, read_at, model_id, model_name, ctx_pct,"
                " ctx_tokens, ctx_size, rate_limits) VALUES (?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(agent, agent_session_id) DO UPDATE SET read_at=excluded.read_at,"
                " model_id=excluded.model_id, model_name=excluded.model_name, ctx_pct=excluded.ctx_pct,"
                " ctx_tokens=excluded.ctx_tokens, ctx_size=excluded.ctx_size,"
                # a reading taken before the first API response has no limits; keep the last real one
                " rate_limits=COALESCE(excluded.rate_limits, readings.rate_limits)", rows)
        stored = len(rows)
    return stored


def usage(db: DB, agent: str, now: float | None = None) -> dict:
    """The newest usage reading for one agent CLI. `windows` is empty when there is none."""
    now = time.time() if now is None else now
    rows = db.query("SELECT read_at, rate_limits FROM readings WHERE agent=? AND rate_limits IS NOT NULL"
                    " ORDER BY read_at DESC LIMIT 1", (agent,))
    if not rows:
        return {"read_at": None, "age_seconds": None, "windows": []}
    try:
        limits = json.loads(rows[0]["rate_limits"])
    except ValueError:
        limits = {}
    windows = []
    for key, w in limits.items():
        if not isinstance(w, dict):
            continue
        used, resets = _num(w.get("used_percentage")), _num(w.get("resets_at"))
        if used is None and resets is None:
            continue
        length = WINDOW_SECONDS.get(key)
        win = {"key": key, "label": WINDOW_LABELS.get(key, key.replace("_", " ")),
               "used_pct": used, "resets_at": resets, "elapsed_pct": None, "state": "running"}
        if resets is not None and resets <= now:
            # The window this figure belonged to is over, and a new one has not been reported.
            win.update(state="not_started", used_pct=None)
        elif resets is not None and length:
            win["elapsed_pct"] = round(max(0.0, min(100.0, 100.0 * (1 - (resets - now) / length))), 1)
        windows.append(win)
    order = list(WINDOW_SECONDS)
    windows.sort(key=lambda w: (order.index(w["key"]) if w["key"] in order else len(order), w["key"]))
    return {"read_at": rows[0]["read_at"], "age_seconds": round(now - rows[0]["read_at"]), "windows": windows}
