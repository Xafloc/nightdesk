"""Read-side queries shared by the API and the CLI."""
from __future__ import annotations

import hashlib
import os
import tempfile

from .db import DB

# The one definition of "noise": sessions hidden unless asked for.
#   - not started from the interactive CLI (headless and SDK runs);
#   - nothing was ever typed into it and it is not running now;
#   - it ran in the system's temporary folder (test and scratch sessions) and is over;
#   - archived by the owner.
_TMP = tempfile.gettempdir().rstrip("/").replace("'", "''")
NOISE_SQL = f"""(
  s.archived = 1
  OR (s.cwd LIKE '{_TMP}/%' AND s.status NOT IN ('live', 'starting'))
  OR (s.entrypoint IS NOT NULL AND s.entrypoint <> 'cli')
  OR (COALESCE(s.turns, 0) = 0 AND s.status NOT IN ('live', 'starting'))
)"""

LIST_COLUMNS = """s.session_id, s.agent, s.agent_session_id, s.name, s.name_source, s.cwd, s.model,
  s.status, s.end_reason, s.activity, s.activity_at, s.started_at, s.last_seen, s.ended_at,
  s.turns, s.first_message, s.summary, s.context_tokens, s.tmux_target, s.entrypoint,
  EXISTS(SELECT 1 FROM standing st WHERE st.agent_session_id = s.agent_session_id) AS standing,
  (SELECT r.ctx_pct FROM readings r WHERE r.agent = s.agent
     AND r.agent_session_id = s.agent_session_id) AS context_pct"""

# What the Sessions table may be sorted by. Anything else falls back to the default.
SORTS = {
    "name": "COALESCE(s.name, s.summary, s.first_message)", "status": "s.status", "project": "s.cwd",
    "model": "s.model", "turns": "s.turns", "context": "COALESCE(context_pct, -1)",
    "created": "s.started_at", "modified": "s.last_seen",
}


def _row(r) -> dict:
    d = dict(r)
    d["project"] = os.path.basename(d["cwd"].rstrip("/")) if d.get("cwd") else None
    d["standing"] = bool(d.get("standing"))
    return d


def sessions(db: DB, *, q: str = "", scope: str = "all", noise: bool = False,
             limit: int = 100, offset: int = 0, sort: str = "", desc: bool = True) -> dict:
    where, params = ["1=1"], []
    if not noise:
        where.append(f"NOT {NOISE_SQL}")
    if scope == "live":
        where.append("s.status IN ('live', 'starting')")
    q = q.strip()
    if q:
        like = f"%{q}%"
        where.append("(s.name LIKE ? OR s.summary LIKE ? OR s.first_message LIKE ? OR s.cwd LIKE ?"
                     " OR s.agent_session_id LIKE ?)")
        params += [like] * 5
    clause = " AND ".join(where)
    total = db.query(f"SELECT COUNT(*) FROM sessions s WHERE {clause}", params)[0][0]
    if sort in SORTS:
        order = f"{SORTS[sort]} {'DESC' if desc else 'ASC'} NULLS LAST, s.last_seen DESC"
    else:
        order = "(s.status IN ('live','starting')) DESC, s.last_seen DESC"
    rows = db.query(
        f"SELECT {LIST_COLUMNS} FROM sessions s WHERE {clause}"
        f" ORDER BY {order} LIMIT ? OFFSET ?",
        params + [max(1, min(limit, 500)), max(0, offset)])
    return {"total": total, "sessions": [_row(r) for r in rows]}


def session(db: DB, sid: str, turns: int = 12) -> dict | None:
    rows = db.query(f"SELECT {LIST_COLUMNS}, s.transcript_path, s.source FROM sessions s"
                    " WHERE s.session_id=?", (sid,))
    if not rows:
        return None
    d = _row(rows[0])
    last = db.query("SELECT role, ts, text FROM turns WHERE session_id=? ORDER BY id DESC LIMIT ?",
                    (sid, max(0, min(turns, 200))))
    d["recent_turns"] = [dict(r) for r in reversed(last)]
    d["runs"] = [dict(r) for r in db.query(
        "SELECT pid, started_at, ended_at FROM runs WHERE session_id=? ORDER BY run_id DESC LIMIT 5", (sid,))]
    return d


def fts_query(q: str) -> str:
    """Treat everything the person typed as plain words, never as FTS syntax."""
    return " ".join('"' + t.replace('"', '""') + '"' for t in q.split())


def search(db: DB, q: str, limit: int = 50) -> list[dict]:
    match = fts_query(q)
    if not match:
        return []
    rows = db.query(
        "SELECT t.session_id, t.role, t.ts, snippet(turns_fts, 0, char(2), char(3), ' … ', 16) AS snippet,"
        f" {LIST_COLUMNS} FROM turns_fts JOIN turns t ON t.id = turns_fts.rowid"
        " JOIN sessions s ON s.session_id = t.session_id"
        " WHERE turns_fts MATCH ? ORDER BY t.ts DESC LIMIT ?",
        (match, max(1, min(limit, 200))))
    return [_row(r) for r in rows]


def live_summary(db: DB) -> dict:
    """A small payload for the page's poll and for agents: who is live and what each is doing."""
    rows = db.query(
        "SELECT s.session_id, s.agent_session_id, s.name, s.summary, s.cwd, s.status, s.activity,"
        " s.context_tokens, s.last_seen, (SELECT r.ctx_pct FROM readings r WHERE r.agent = s.agent"
        " AND r.agent_session_id = s.agent_session_id) AS context_pct"
        " FROM sessions s WHERE s.status IN ('live','starting')"
        f" AND NOT {NOISE_SQL} ORDER BY s.last_seen DESC")
    live = [_row(r) for r in rows]
    total = db.query("SELECT COUNT(*), MAX(last_seen) FROM sessions")[0]
    digest = hashlib.sha1(repr((total[0], total[1], [(r["session_id"], r["status"]) for r in live]))
                          .encode()).hexdigest()[:12]
    return {"digest": digest, "live": live}


def office(db: DB) -> list[dict]:
    """One desk per standing session, in the owner's order. Lit when its session is live."""
    rows = db.query(
        "SELECT st.name, st.agent, s.session_id, s.status, s.activity, st.last_error FROM standing st"
        " LEFT JOIN sessions s ON s.agent = st.agent AND s.agent_session_id = st.agent_session_id"
        " ORDER BY st.position, st.name")
    return [{"name": r["name"], "agent": r["agent"], "session_id": r["session_id"],
             "lit": r["status"] in ("live", "starting"), "activity": r["activity"],
             "problem": r["last_error"]} for r in rows]


def conversation(db: DB, sid: str, limit: int = 30, before: int = 0) -> dict | None:
    """Prose turns, oldest first, ending just before turn id `before` (0 = the newest)."""
    head = session(db, sid, turns=0)
    if head is None:
        return None
    limit = max(1, min(limit, 200))
    rows = db.query(
        "SELECT id, role, ts, text FROM turns WHERE session_id=? AND (?=0 OR id<?) ORDER BY id DESC LIMIT ?",
        (sid, before, before, limit + 1))
    more = len(rows) > limit
    head.pop("recent_turns", None)
    return {"session": head, "turns": [dict(r) for r in reversed(rows[:limit])], "earlier": more}


def plans(db: DB) -> list[dict]:
    out = []
    for r in db.query("SELECT * FROM plans WHERE started_session_id IS NULL ORDER BY id DESC"):
        d = dict(r)
        d["project"] = os.path.basename(d["cwd"].rstrip("/"))
        d["words"] = len((d["prompt"] or "").split())
        out.append(d)
    return out


def folders(db: DB, limit: int = 40) -> list[dict]:
    """Folders sessions have run in, most recent first: the shortcuts in the New session panel."""
    rows = db.query(
        "SELECT cwd, MAX(last_seen) AS seen, COUNT(*) AS n FROM sessions s WHERE cwd IS NOT NULL"
        f" AND NOT {NOISE_SQL} GROUP BY cwd ORDER BY seen DESC LIMIT ?", (limit,))
    return [{"cwd": r["cwd"], "project": os.path.basename(r["cwd"].rstrip("/")), "sessions": r["n"]}
            for r in rows if os.path.isdir(r["cwd"])]


def projects(db: DB) -> list[dict]:
    """One entry per folder sessions have run in."""
    rows = db.query(
        "SELECT s.cwd, MIN(s.started_at) AS started, MAX(s.last_seen) AS last_worked, COUNT(*) AS sessions,"
        " SUM(s.status IN ('live','starting')) AS live, SUM(COALESCE(s.turns, 0)) AS turns"
        f" FROM sessions s WHERE s.cwd IS NOT NULL AND NOT {NOISE_SQL} GROUP BY s.cwd")
    return [{"cwd": r["cwd"], "project": os.path.basename(r["cwd"].rstrip("/")) or r["cwd"],
             "started": r["started"], "last_worked": r["last_worked"], "sessions": r["sessions"],
             "live": r["live"] or 0, "turns": r["turns"], "exists": os.path.isdir(r["cwd"])} for r in rows]


def heatmap(db: DB, year: int) -> dict:
    """Prompts typed per local day in one year."""
    rows = db.query(
        "SELECT date(t.ts, 'localtime') AS d, COUNT(*) AS n, COUNT(DISTINCT t.session_id) AS s FROM turns t"
        " JOIN sessions s ON s.session_id = t.session_id WHERE t.role='user' AND t.ts IS NOT NULL"
        f" AND strftime('%Y', t.ts, 'localtime') = ? AND NOT {NOISE_SQL} GROUP BY d", (f"{year:04d}",))
    days = {r["d"]: {"turns": r["n"], "sessions": r["s"]} for r in rows if r["d"]}
    sessions_n = db.query(
        "SELECT COUNT(DISTINCT t.session_id) FROM turns t JOIN sessions s ON s.session_id = t.session_id"
        f" WHERE t.role='user' AND strftime('%Y', t.ts, 'localtime') = ? AND NOT {NOISE_SQL}", (f"{year:04d}",))[0][0]
    years = [int(r[0]) for r in db.query(
        "SELECT DISTINCT strftime('%Y', ts, 'localtime') FROM turns WHERE ts IS NOT NULL ORDER BY 1") if r[0]]
    busiest = max(days.items(), key=lambda kv: kv[1]["turns"], default=(None, None))
    return {"year": year, "years": years, "days": days, "turns": sum(d["turns"] for d in days.values()),
            "sessions": sessions_n, "active_days": len(days),
            "busiest": {"day": busiest[0], "turns": busiest[1]["turns"]} if busiest[0] else None}


def token_weeks(db: DB, weeks: int = 12) -> list[dict]:
    """Tokens per week (Monday to Sunday, local time), by project, newest week first.

    `tokens` is what was newly processed: input + output + cache writes. Cache reads, the
    re-reading of context already paid for once, are reported beside it and not added in.
    """
    from datetime import date, timedelta
    rows = db.query(
        "SELECT td.day, td.kind, s.cwd, SUM(td.input) AS i, SUM(td.output) AS o, SUM(td.cache_read) AS cr,"
        " SUM(td.cache_write) AS cw, SUM(td.replies) AS n FROM token_days td JOIN sessions s"
        " ON s.session_id = td.session_id GROUP BY td.day, td.kind, s.cwd")
    by_week: dict[str, dict] = {}
    for r in rows:
        try:
            d = date.fromisoformat(r["day"])
        except (TypeError, ValueError):
            continue
        start = (d - timedelta(days=d.weekday())).isoformat()
        w = by_week.setdefault(start, {"start": start, "end": (d - timedelta(days=d.weekday()) + timedelta(days=6)).isoformat(),
                                       "tokens": 0, "output": 0, "cache_read": 0, "replies": 0, "sub_tokens": 0,
                                       "projects": {}})
        project = os.path.basename((r["cwd"] or "").rstrip("/")) or "unknown folder"
        new = r["i"] + r["o"] + r["cw"]
        p = w["projects"].setdefault(project, {"project": project, "tokens": 0, "output": 0, "cache_read": 0, "replies": 0})
        for target in (w, p):
            target["tokens"] += new
            target["output"] += r["o"]
            target["cache_read"] += r["cr"]
            target["replies"] += r["n"]
        if r["kind"] == "sub":
            w["sub_tokens"] += new
    out = []
    for start in sorted(by_week, reverse=True)[:weeks]:
        w = by_week[start]
        plist = sorted(w["projects"].values(), key=lambda p: -p["tokens"])
        for p in plist:
            p["share"] = round(100.0 * p["tokens"] / w["tokens"], 1) if w["tokens"] else None
        w["projects"] = plist
        out.append(w)
    return out
