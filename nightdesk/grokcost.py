"""What Grok costs, from Grok's own records (owner item 801, after Grok reviews used most of the owner's credits).

Grok writes `usage.json` in each of its session folders (`~/.grok/sessions/<folder, url-encoded>/<id>/`): per turn,
tokens and `costUsdTicks` (a ten-billionth of a dollar; one test turn of $0.022896 said 228960000). `sync` (clock)
copies each finished turn once into `grok_turns`. Never the sign-in files.

Reviews (reviewq): a weekly budget (`REVIEW_BUDGET`, Admin, Agents; owner item 812: Grok's pool resets weekly, and
no file Nightdesk may read says on which day, so the week starts Monday 00:00 UTC) past which Grok reviews go to Claude Code's
reviewer, and a per-review cap (`REVIEW_CAP`) that sizes a full review's step limit and hands a review that cost more
to Claude Code. A review's cost is what Grok recorded in its worktree's folder.
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

from .control import Refused
from .db import DB

TICK = 1e-10                   # costUsdTicks to dollars
REVIEW_BUDGET = 10.0           # dollars a week (from Monday 00:00 UTC) of Grok reviews, the owner's default
BUDGET_KEY = "grok_review_weekly"   # not the old monthly key: a monthly figure must not become a weekly one
REVIEW_CAP = 1.0               # dollars a review
PER_CALL = 0.085               # measured: 77 full reviews, $265.55 over 3,225 model calls (Dec 2026)
MAX_FILES = 2000               # usage files read a tick at most (only changed ones are parsed)


def _root(config_dir=None) -> Path:
    return Path(config_dir) if config_dir else Path.home() / ".grok"


def sync(db: DB, config_dir=None) -> int:
    """Copy every finished Grok turn not yet copied. Returns how many were added. A file is read only when its size or
    time changed since the last read; an unreadable or odd one is skipped, never an error."""
    base = _root(config_dir) / "sessions"
    try:
        folders = list(os.scandir(base))
    except OSError:
        return 0
    seen = {}
    r = db.query("SELECT value FROM kv WHERE key='grokcost_seen'")
    try:
        seen = json.loads(r[0]["value"]) if r else {}
    except ValueError:
        seen = {}
    added, read, now_seen = 0, 0, {}
    for f in folders:
        if not f.is_dir(follow_symlinks=False):
            continue
        cwd = unquote(f.name)
        try:
            subs = list(os.scandir(f.path))
        except OSError:
            continue
        for s in subs:
            path = os.path.join(s.path, "usage.json")
            try:
                st = os.stat(path, follow_symlinks=False)
            except OSError:
                continue
            stamp = f"{st.st_size}:{st.st_mtime_ns}"
            if seen.get(path) == stamp:
                now_seen[path] = stamp
                continue
            if read >= MAX_FILES:
                continue                     # changed, not read this tick: read it next tick
            read += 1
            try:
                with open(path) as fh:
                    turns = json.load(fh).get("turns") or []
            except (OSError, ValueError, AttributeError):
                continue                     # half written, perhaps: not marked seen, so read again next tick
            now_seen[path] = stamp
            rows = []
            for t in turns if isinstance(turns, list) else []:
                ended = _utc(t.get("endedAt")) if isinstance(t, dict) else None
                if not ended or not isinstance(t.get("turnNumber"), int):
                    continue
                ticks = t.get("costUsdTicks")
                rows.append((path, t["turnNumber"], ended, cwd,
                             ticks * TICK if isinstance(ticks, (int, float)) else None,
                             # the counting rules: cache reads beside, not in (Grok's input includes them)
                             (t.get("inputTokens") or 0) - (t.get("cachedReadTokens") or 0) + (t.get("outputTokens") or 0)
                             if isinstance(t.get("inputTokens"), int) else None,
                             t.get("cachedReadTokens") if isinstance(t.get("cachedReadTokens"), int) else None,
                             t.get("modelCalls") if isinstance(t.get("modelCalls"), int) else None))
            with db as conn:
                for row in rows:
                    added += conn.execute("INSERT OR IGNORE INTO grok_turns(path, turn, ended_at, cwd, usd, tokens,"
                                          " cache_read, calls) VALUES (?,?,?,?,?,?,?,?)", row).rowcount
    if now_seen != seen:                  # written only when a file changed, not every tick
        with db as conn:
            conn.execute("INSERT INTO kv(key, value) VALUES ('grokcost_seen', ?) ON CONFLICT(key) DO UPDATE SET"
                         " value=excluded.value", (json.dumps(now_seen),))
    return added


def _utc(v) -> str | None:
    """A turn's end as UTC ISO text, which every query compares as text (Reviewer #221): ISO with any offset, or epoch
    seconds or milliseconds. None for anything else (the turn is skipped, never counted at a wrong time)."""
    try:
        if isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, timezone.utc).isoformat()
        if isinstance(v, str) and v:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    except (ValueError, OverflowError, OSError):
        return None
    return None


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def week_start(now: float | None = None) -> str:
    """This budget week's start: the latest Monday 00:00 UTC."""
    d = datetime.fromtimestamp(time.time() if now is None else now, timezone.utc)
    d = d.replace(hour=0, minute=0, second=0, microsecond=0)
    return (d - timedelta(days=d.weekday())).isoformat()


def review_cost(db: DB, cwd: str, since: str | None = None) -> float | None:
    """What Grok recorded in a review's worktree (its turns since `since`). None when it recorded nothing yet."""
    r = db.query("SELECT COUNT(*) n, SUM(usd) usd FROM grok_turns WHERE cwd IN (?, ?) AND ended_at>=?",
                 (os.path.realpath(cwd), cwd, since or ""))[0]
    return round(r["usd"], 4) if r["n"] and r["usd"] is not None else None


def _review_folders(db: DB) -> list[str]:
    """Every folder a Grok review ran in: the queue keeps each item's worktree, and each review session's record
    (review.start) names its own, after the worktree itself and its row are gone."""
    out = {r["worktree"] for r in db.query("SELECT worktree FROM review_queue WHERE kind='grok' AND worktree IS NOT NULL")}
    for r in db.query(r"SELECT value FROM kv WHERE key LIKE 'review\_%' ESCAPE '\'"):
        try:
            v = json.loads(r["value"])
        except ValueError:
            continue
        if isinstance(v, dict) and v.get("by") == "grok" and isinstance(v.get("worktree"), str):
            out.add(v["worktree"])
    out |= {w["path"] for w in db.query("SELECT path FROM worktrees WHERE agent='grok' AND branch LIKE 'review/grok/%'")}
    return sorted({os.path.realpath(x) for x in out} | out)   # the runner's folder is real; a record may be a link


def week_reviews(db: DB, now: float | None = None) -> float:
    """Grok's review spend this week (from Monday 00:00 UTC): every turn in a Grok review worktree Nightdesk made."""
    folders = _review_folders(db)
    if not folders:
        return 0.0
    q = ",".join("?" * len(folders))
    r = db.query(f"SELECT SUM(usd) usd FROM grok_turns WHERE ended_at>=? AND cwd IN ({q})", (week_start(now), *folders))
    return round(r[0]["usd"] or 0.0, 2)


def _num(db: DB, key: str, default: float) -> float:
    r = db.query("SELECT value FROM kv WHERE key=?", (key,))
    try:
        return float(r[0]["value"]) if r else default
    except ValueError:
        return default


def budget(db: DB) -> float:
    return _num(db, BUDGET_KEY, REVIEW_BUDGET)


def cap(db: DB) -> float:
    return _num(db, "grok_review_cap", REVIEW_CAP)


def save(db: DB, *, budget_usd=None, cap_usd=None) -> dict:
    """Admin, Agents (the owner): the weekly review budget and the per-review cap. 0 budget sends every review to
    Claude Code's reviewer."""
    out = {}
    for key, v, lo, hi in ((BUDGET_KEY, budget_usd, 0.0, 10000.0), ("grok_review_cap", cap_usd, 0.05, 100.0)):
        if v is None:
            continue
        try:
            x = round(float(v), 2)
        except (TypeError, ValueError):
            raise Refused("Give an amount in dollars, like 10 or 1.50.")
        if not lo <= x <= hi:
            raise Refused(f"Give an amount between ${lo:g} and ${hi:g}.")
        out[key] = x
    with db as conn:                    # both checked first: a refused one changes neither
        for key, x in out.items():
            conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                         (key, str(x)))
    return {"ok": True, **view(db)}


def view(db: DB, now: float | None = None) -> dict:
    return {"review_budget": budget(db), "review_cap": cap(db), "review_spent": week_reviews(db, now),
            "review_since": week_start(now),
            "review_steps": steps(db)}


def over_budget(db: DB, now: float | None = None) -> bool:
    return week_reviews(db, now) >= budget(db)


def steps(db: DB) -> int:
    """A full review's step limit (Grok's --max-turns): what the cap buys at the measured cost of one model call."""
    return max(3, int(cap(db) / PER_CALL))


def totals(db: DB, now: float | None = None) -> list[dict] | None:
    """The usage card's figures for Grok, from Grok's own records: every Grok turn on this machine, inside Nightdesk
    or not, over 5 hours and 7 days. None until a turn has been copied (the card then keeps Nightdesk's own)."""
    if not db.query("SELECT 1 FROM grok_turns LIMIT 1"):
        return None
    now = time.time() if now is None else now
    out = []
    for label, secs in (("5h", 5 * 3600), ("7d", 7 * 86400)):
        rows = db.query("SELECT usd, tokens, cache_read FROM grok_turns WHERE ended_at>=?", (_iso(now - secs),))
        out.append({"label": label, "turns": len(rows),
                    "tokens": sum(r["tokens"] for r in rows if r["tokens"] is not None),
                    "cache_read": sum(r["cache_read"] for r in rows if r["cache_read"] is not None),
                    "cost": round(sum(r["usd"] for r in rows if r["usd"] is not None), 4),
                    "unknown_tokens": sum(1 for r in rows if r["tokens"] is None),
                    "unknown_cost": sum(1 for r in rows if r["usd"] is None), "source": "grok"})
    return out
