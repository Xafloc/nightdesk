"""Read-side queries shared by the API and the CLI."""
from __future__ import annotations

import hashlib
import os

from .db import DB

# The one definition of "noise": sessions hidden unless asked for.
#   - not started from the interactive CLI (headless and SDK runs);
#   - nothing was ever typed into it and it is not running now;
#   - archived by the owner.
NOISE_SQL = """(
  s.archived = 1
  OR (s.entrypoint IS NOT NULL AND s.entrypoint <> 'cli')
  OR (COALESCE(s.turns, 0) = 0 AND s.status NOT IN ('live', 'starting'))
)"""

LIST_COLUMNS = """s.session_id, s.agent, s.agent_session_id, s.name, s.name_source, s.cwd, s.model,
  s.status, s.end_reason, s.activity, s.activity_at, s.started_at, s.last_seen, s.ended_at,
  s.turns, s.first_message, s.summary, s.context_tokens, s.tmux_target, s.entrypoint,
  EXISTS(SELECT 1 FROM standing st WHERE st.agent_session_id = s.agent_session_id) AS standing"""


def _row(r) -> dict:
    d = dict(r)
    d["project"] = os.path.basename(d["cwd"].rstrip("/")) if d.get("cwd") else None
    d["standing"] = bool(d.get("standing"))
    return d


def sessions(db: DB, *, q: str = "", scope: str = "all", noise: bool = False,
             limit: int = 100, offset: int = 0) -> dict:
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
    rows = db.query(
        f"SELECT {LIST_COLUMNS} FROM sessions s WHERE {clause}"
        " ORDER BY (s.status IN ('live','starting')) DESC, s.last_seen DESC LIMIT ? OFFSET ?",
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
        "SELECT s.session_id, s.name, s.summary, s.cwd, s.status, s.activity, s.context_tokens,"
        " s.last_seen FROM sessions s WHERE s.status IN ('live','starting')"
        f" AND NOT {NOISE_SQL} ORDER BY s.last_seen DESC")
    live = [_row(r) for r in rows]
    total = db.query("SELECT COUNT(*), MAX(last_seen) FROM sessions")[0]
    digest = hashlib.sha1(repr((total[0], total[1], [(r["session_id"], r["status"]) for r in live]))
                          .encode()).hexdigest()[:12]
    return {"digest": digest, "live": live}
