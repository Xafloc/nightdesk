"""Read-side queries shared by the API and the CLI."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile

from .adapters.claude import mark_pasted
from .db import DB

# The one definition of "noise": sessions hidden unless asked for.
#   - not started from the interactive CLI (headless and SDK runs);
#   - nothing was ever typed into it and it is not running now;
#   - it ran in the system's temporary folder (test and scratch sessions) and is over;
#   - archived by the owner.
_TMP = tempfile.gettempdir().rstrip("/").replace("'", "''")
NOISE_SQL = f"""(
  s.archived = 1
  OR (COALESCE(s.cwd, '') LIKE '{_TMP}/%' AND s.status NOT IN ('live', 'starting'))
  OR (s.entrypoint IS NOT NULL AND s.entrypoint <> 'cli')
  OR (COALESCE(s.turns, 0) = 0 AND s.status NOT IN ('live', 'starting'))
)"""

# A session's workspace: its own, if it was moved on its own; otherwise its project's.
SESSION_WS = "COALESCE(s.workspace_id, (SELECT pw.workspace_id FROM projects pw WHERE pw.cwd = s.cwd))"
# A folder's workspace (plans and projects have no workspace of their own).
FOLDER_WS = "(SELECT pw.workspace_id FROM projects pw WHERE pw.cwd = {col})"


# A role desk (the chief) works for the whole office, not one workspace: it shows under every
# workspace and is never counted as Unassigned.
OFFICE_SQL = ("EXISTS(SELECT 1 FROM standing so WHERE so.agent = s.agent"
              " AND so.agent_session_id = s.agent_session_id AND so.role IS NOT NULL)")


def ws_clause(ws, expr: str = SESSION_WS, office: str | None = None) -> tuple[str, list]:
    """ws is None (every workspace), "none" (Unassigned) or a workspace id. `office`, when given, is
    a condition for rows that belong to the whole office and match every workspace."""
    if ws is None:
        return "1=1", []
    c, p = (f"{expr} IS NULL", []) if ws == "none" else (f"{expr} = ?", [int(ws)])
    return (f"(({c}) OR {office})", p) if office else (c, p)


def ws_match(ws, wsid) -> bool:
    return ws is None or (wsid is None if ws == "none" else wsid == ws)


LIST_COLUMNS = """s.session_id, s.agent, s.agent_session_id, s.name, s.name_source, s.cwd, s.model,
  s.status, s.end_reason, s.activity, s.activity_at, s.started_at, s.last_seen, s.ended_at,
  s.turns, s.first_message, s.summary, s.context_tokens, s.tmux_target, s.entrypoint,
  EXISTS(SELECT 1 FROM standing st WHERE st.agent_session_id = s.agent_session_id) AS standing,
  (SELECT r.ctx_pct FROM readings r WHERE r.agent = s.agent
     AND r.agent_session_id = s.agent_session_id) AS context_pct,
  s.workspace_id AS workspace_override, s.parent_session_id,
  (SELECT COALESCE(pst.name, ps.name, ps.summary) FROM sessions ps LEFT JOIN standing pst
     ON pst.agent = ps.agent AND pst.agent_session_id = ps.agent_session_id
     WHERE ps.session_id = s.parent_session_id) AS parent_name,
  (SELECT st2.role FROM standing st2 WHERE st2.agent_session_id = s.agent_session_id) AS role,
  (SELECT json_extract(t.value, '$.tier') FROM kv t WHERE t.key = 'tier_' || s.session_id) AS tier,
  (SELECT json_extract(t.value, '$.dropped') FROM kv t WHERE t.key = 'tier_' || s.session_id) AS tier_note,
  (SELECT json_extract(t.value, '$.model') FROM kv t WHERE t.key = 'tier_' || s.session_id) AS tier_model,
  """ + SESSION_WS + " AS workspace_id"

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
    if d.get("first_message"):
        d["first_message"] = mark_pasted(d["first_message"])
    return d


def sessions(db: DB, *, q: str = "", scope: str = "all", noise: bool = False,
             limit: int = 100, offset: int = 0, sort: str = "", desc: bool = True, ws=None) -> dict:
    where, params = ["1=1"], []
    if not noise:
        where.append(f"NOT {NOISE_SQL}")
    c, p = ws_clause(ws, office=OFFICE_SQL)
    where.append(c)
    params += p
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
    q = db.query("SELECT text, options, hash, form FROM prompts WHERE session_id=?", (sid,))
    d["prompt"] = _prompt(q[0]) if q else None
    last = db.query("SELECT role, ts, text FROM turns WHERE session_id=? ORDER BY id DESC LIMIT ?",
                    (sid, max(0, min(turns, 200))))
    d["recent_turns"] = [dict(r) for r in reversed(last)]
    d["runs"] = [dict(r) for r in db.query(
        "SELECT pid, started_at, ended_at FROM runs WHERE session_id=? ORDER BY run_id DESC LIMIT 5", (sid,))]
    return d


# A search snippet shows a paste as [pasted], and drops a piece of a tag the snippet cut in half.
SNIPPET_OPEN = re.compile(r'<pasted_content(?:\s+id="[^"]*")?\s*>')
SNIPPET_CLOSE = re.compile(r'</pasted_content(?:\s+id="[^"]*")?\s*>')
SNIPPET_PIECE = re.compile(r'</?pasted_content[^>]*>?|^[^<>]*?id="[0-9a-f]*">')


def _snippet(text: str) -> str:
    text = SNIPPET_CLOSE.sub("[/pasted]", SNIPPET_OPEN.sub("[pasted]", text or ""))
    return SNIPPET_PIECE.sub("[pasted]", text)


def fts_query(q: str) -> str:
    """Treat everything the person typed as plain words, never as FTS syntax."""
    return " ".join('"' + t.replace('"', '""') + '"' for t in q.split())


def search(db: DB, q: str, limit: int = 50, ws=None) -> list[dict]:
    match = fts_query(q)
    if not match:
        return []
    c, p = ws_clause(ws)
    rows = db.query(
        "SELECT t.session_id, t.role, t.ts, snippet(turns_fts, 0, char(2), char(3), ' … ', 16) AS snippet,"
        f" {LIST_COLUMNS} FROM turns_fts JOIN turns t ON t.id = turns_fts.rowid"
        " JOIN sessions s ON s.session_id = t.session_id"
        f" WHERE turns_fts MATCH ? AND {c} ORDER BY t.ts DESC LIMIT ?",
        [match, *p, max(1, min(limit, 200))])
    out = []
    for r in rows:
        d = _row(r)
        d["snippet"] = _snippet(d["snippet"])
        out.append(d)
    return out


def _prompt(q) -> dict:
    opts = json.loads(q["options"])
    return {"text": q["text"], "options": opts, "hash": q["hash"],
            "kind": "blocked" if any(o["key"] == "allow" for o in opts) else "review" if any(o["key"] == "approve" for o in opts) else "dialog",
            "form": json.loads(q["form"]) if q["form"] else None}


def live_summary(db: DB, ws=None) -> dict:
    """A small payload for the page's poll and for agents: who is live and what each is doing."""
    c, p = ws_clause(ws, office=OFFICE_SQL)
    rows = db.query(
        "SELECT s.session_id, s.agent_session_id, s.name, s.summary, s.cwd, s.status, s.activity,"
        " s.context_tokens, s.last_seen, (SELECT r.ctx_pct FROM readings r WHERE r.agent = s.agent"
        " AND r.agent_session_id = s.agent_session_id) AS context_pct,"
        f" {SESSION_WS} AS workspace_id FROM sessions s WHERE s.status IN ('live','starting')"
        f" AND NOT {NOISE_SQL} AND {c} ORDER BY s.last_seen DESC", p)
    live = [_row(r) for r in rows]
    asks = {r["session_id"]: r for r in db.query("SELECT session_id, text, options, hash, form FROM prompts")}
    for r in live:
        q = asks.get(r["session_id"])
        r["prompt"] = _prompt(q) if q else None
    total = db.query("SELECT COUNT(*), MAX(last_seen) FROM sessions")[0]
    digest = hashlib.sha1(repr((total[0], total[1], [(r["session_id"], r["status"], (r["prompt"] or {}).get("hash"))
                                                     for r in live]))
                          .encode()).hexdigest()[:12]
    return {"digest": digest, "live": live}


def office(db: DB, ws=None) -> list[dict]:
    """One desk per standing session, in the owner's order. Lit when its session is live."""
    c, p = ws_clause(ws, office="st.role IS NOT NULL")
    rows = db.query(
        "SELECT st.name, st.agent, st.role, s.session_id, s.status, s.activity, st.last_error,"
        f" {SESSION_WS} AS workspace_id FROM standing st"
        " LEFT JOIN sessions s ON s.agent = st.agent AND s.agent_session_id = st.agent_session_id"
        f" WHERE {c} ORDER BY st.position, st.name", p)
    return [{"name": r["name"], "agent": r["agent"], "role": r["role"], "session_id": r["session_id"], "workspace_id": r["workspace_id"],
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


def plans(db: DB, ws=None) -> list[dict]:
    out = []
    expr = FOLDER_WS.format(col="pl.cwd")
    c, p = ws_clause(ws, expr)
    for r in db.query(f"SELECT pl.*, {expr} AS workspace_id FROM plans pl WHERE pl.started_session_id IS NULL"
                      f" AND {c} ORDER BY pl.id DESC", p):
        d = dict(r)
        d["project"] = os.path.basename(d["cwd"].rstrip("/"))
        d["words"] = len((d["prompt"] or "").split())
        out.append(d)
    return out


def folders(db: DB, ws=None, limit: int = 40) -> list[dict]:
    """Project folders that still exist, most recent first: the shortcuts in the New session panel."""
    ps = [p for p in projects(db, ws) if p["exists"]]
    ps.sort(key=lambda p: p["last_worked"] or p["started"] or "", reverse=True)
    return [{"cwd": p["cwd"], "project": p["project"], "sessions": p["sessions"]} for p in ps[:limit]]


def projects(db: DB, ws=None) -> list[dict]:
    """One entry per project: every folder sessions have run in, plus folders registered as
    projects before any session ran there."""
    agg = {r["cwd"]: r for r in db.query(
        "SELECT s.cwd, MIN(s.started_at) AS started, MAX(s.last_seen) AS last_worked, COUNT(*) AS sessions,"
        " SUM(s.status IN ('live','starting')) AS live, SUM(COALESCE(s.turns, 0)) AS turns"
        f" FROM sessions s WHERE s.cwd IS NOT NULL AND NOT {NOISE_SQL} GROUP BY s.cwd")}
    reg = {r["cwd"]: r for r in db.query("SELECT * FROM projects")}
    out = []
    for cwd in set(agg) | {c for c, r in reg.items() if r["workspace_id"] is not None or c not in agg}:
        a, r = agg.get(cwd), reg.get(cwd)
        wsid = r["workspace_id"] if r else None
        if not ws_match(ws, wsid):
            continue
        out.append({"cwd": cwd, "project": (r and r["name"]) or os.path.basename(cwd.rstrip("/")) or cwd,
                    "workspace_id": wsid, "started": a["started"] if a else r["created_at"],
                    "last_worked": a["last_worked"] if a else None, "sessions": a["sessions"] if a else 0,
                    "live": (a["live"] or 0) if a else 0, "turns": a["turns"] if a else 0,
                    "exists": os.path.isdir(cwd)})
    return out


def heatmap(db: DB, year: int, ws=None, q: str = "") -> dict:
    """Prompts typed per local day in one year; with `q`, only prompts containing those words."""
    c, p = ws_clause(ws)
    match = fts_query(q or "")
    if match:
        c, p = f"({c}) AND t.id IN (SELECT rowid FROM turns_fts WHERE turns_fts MATCH ?)", [*p, match]
    rows = db.query(
        "SELECT date(t.ts, 'localtime') AS d, COUNT(*) AS n, COUNT(DISTINCT t.session_id) AS s FROM turns t"
        " JOIN sessions s ON s.session_id = t.session_id WHERE t.role='user' AND t.ts IS NOT NULL"
        f" AND strftime('%Y', t.ts, 'localtime') = ? AND NOT {NOISE_SQL} AND {c} GROUP BY d", [f"{year:04d}", *p])
    days = {r["d"]: {"turns": r["n"], "sessions": r["s"]} for r in rows if r["d"]}
    sessions_n = db.query(
        "SELECT COUNT(DISTINCT t.session_id) FROM turns t JOIN sessions s ON s.session_id = t.session_id"
        f" WHERE t.role='user' AND strftime('%Y', t.ts, 'localtime') = ? AND NOT {NOISE_SQL} AND {c}",
        [f"{year:04d}", *p])[0][0]
    years = [int(r[0]) for r in db.query(
        "SELECT DISTINCT strftime('%Y', ts, 'localtime') FROM turns WHERE ts IS NOT NULL ORDER BY 1") if r[0]]
    busiest = max(days.items(), key=lambda kv: kv[1]["turns"], default=(None, None))
    return {"year": year, "years": years, "days": days, "turns": sum(d["turns"] for d in days.values()), "q": q or "",
            "sessions": sessions_n, "active_days": len(days),
            "busiest": {"day": busiest[0], "turns": busiest[1]["turns"]} if busiest[0] else None}


def token_weeks(db: DB, weeks: int = 12, ws=None) -> list[dict]:
    """Tokens per week (Monday to Sunday, local time), by project, newest week first.

    `tokens` is what was newly processed: input + output + cache writes. Cache reads, the
    re-reading of context already paid for once, are reported beside it and not added in.
    """
    from datetime import date, timedelta
    c, p = ws_clause(ws)
    rows = db.query(
        "SELECT td.day, td.kind, s.cwd, SUM(td.input) AS i, SUM(td.output) AS o, SUM(td.cache_read) AS cr,"
        " SUM(td.cache_write) AS cw, SUM(td.replies) AS n FROM token_days td JOIN sessions s"
        f" ON s.session_id = td.session_id WHERE {c} GROUP BY td.day, td.kind, s.cwd", p)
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
