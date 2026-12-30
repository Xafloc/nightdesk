"""How a second agent is paid for, and the owner's limit (docs/SECOND-AGENT.md, section 6). Set only from the page.

Two ways (owner, 2026-12-22: "I have a Grok plan ... it just spends until I get blocked, kind of like Claude"):
- plan (the default): a subscription with its own usage pool. The agent runs until its plan stops it, like Claude
  Code; Nightdesk holds nothing back. Reported costs are kept and shown, for information only.
- cap: pay per use (an API key). A weekly dollar ceiling: with none set the agent does not run, and a turn whose
  cost was not reported is unknown, never zero, and holds new work until the owner looks (Carry on in Admin).
Spend is what the agent itself reported for each turn (`agent_spend`, filled by handoff.drain).
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from . import ledger
from .control import Refused
from .db import DB

WEEK = timedelta(days=7)


MODES = ("plan", "cap")


def _key(agent: str) -> str:
    return f"budget_{agent}_usd_week"


def mode(db: DB, agent: str) -> str:
    r = db.query("SELECT value FROM kv WHERE key=?", (f"budget_{agent}_mode",))
    return r[0]["value"] if r and r[0]["value"] in MODES else "plan"


def set_mode(db: DB, agent: str, value) -> dict:
    """Plan or pay per use. Page only (server.api_second_agents)."""
    if value not in MODES:
        raise Refused("Choose plan or pay per use.")
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (f"budget_{agent}_mode", value))
    return status(db, agent)


def get(db: DB, agent: str) -> float | None:
    r = db.query("SELECT value FROM kv WHERE key=?", (_key(agent),))
    try:
        return float(r[0]["value"]) if r and r[0]["value"] not in (None, "") else None
    except ValueError:
        return None


def set_budget(db: DB, agent: str, usd) -> dict:
    """The owner's ceiling. Page only (server.api_agent_budget). Empty clears it, and the agent stops."""
    if usd in (None, ""):
        with db as conn:
            conn.execute("DELETE FROM kv WHERE key=?", (_key(agent),))
        return status(db, agent)
    try:
        v = round(float(usd), 2)
    except (TypeError, ValueError):
        raise Refused("A budget is an amount in US dollars, like 10.")
    if not 0 < v <= 10000:
        raise Refused("A weekly budget is more than 0 and at most 10,000 dollars.")
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (_key(agent), str(v)))
    return status(db, agent)


def carry_on(db: DB, agent: str) -> dict:
    """The owner has seen the turns whose cost is unknown; they no longer hold new work."""
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (f"budget_{agent}_seen", ledger.now_iso()))
    return status(db, agent)


def record(db: DB, agent: str, session_id: str | None, ts: str, cost, usage=None, conn=None) -> None:
    """One finished turn's cost and tokens, as the agent itself reported them (Grok's --output-format json `usage`);
    anything it did not report is NULL, never 0."""
    tokens = cache_read = None
    if isinstance(usage, dict):
        parts = [usage.get(k) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens")]
        if all(isinstance(p, int) for p in parts[:2]):
            tokens = sum(p for p in parts if isinstance(p, int))   # input + output + cache writes
        cache_read = usage.get("cache_read_input_tokens") if isinstance(usage.get("cache_read_input_tokens"), int) else None
    row = (agent, session_id, ts, float(cost) if isinstance(cost, (int, float)) else None, tokens, cache_read)
    sql = "INSERT INTO agent_spend(agent, session_id, ts, cost_usd, tokens, cache_read) VALUES (?,?,?,?,?,?)"
    if conn is not None:            # the caller's transaction (handoff.drain: with the turn's other first-pass marks)
        conn.execute(sql, row)
        return
    with db as c:
        c.execute(sql, row)


def totals(db: DB, agent: str, now: float | None = None) -> list[dict]:
    """Tokens and cost over the last 5 hours and 7 days, from the agent's own per-turn figures (owner item 698).
    No percent: the agent reports no plan limit. A turn with no figure is counted as unknown, never as 0."""
    now = time.time() if now is None else now
    out = []
    for label, secs in (("5h", 5 * 3600), ("7d", 7 * 86400)):
        since = datetime.fromtimestamp(now - secs, timezone.utc).isoformat()
        rows = db.query("SELECT cost_usd, tokens, cache_read FROM agent_spend WHERE agent=? AND ts>=?", (agent, since))
        out.append({"label": label, "turns": len(rows),
                    "tokens": sum(r["tokens"] for r in rows if r["tokens"] is not None),
                    "cache_read": sum(r["cache_read"] for r in rows if r["cache_read"] is not None),
                    "cost": round(sum(r["cost_usd"] for r in rows if r["cost_usd"] is not None), 4),
                    "unknown_tokens": sum(1 for r in rows if r["tokens"] is None),
                    "unknown_cost": sum(1 for r in rows if r["cost_usd"] is None)})
    return out


def status(db: DB, agent: str, now: float | None = None) -> dict:
    since = (datetime.fromtimestamp(time.time() if now is None else now, timezone.utc) - WEEK).isoformat()
    seen = db.query("SELECT value FROM kv WHERE key=?", (f"budget_{agent}_seen",))
    seen_at = seen[0]["value"] if seen else ""
    rows = db.query("SELECT ts, cost_usd FROM agent_spend WHERE agent=? AND ts>=?", (agent, since))
    spent = round(sum(r["cost_usd"] for r in rows if r["cost_usd"] is not None), 4)
    unknown = sum(1 for r in rows if r["cost_usd"] is None and r["ts"] > seen_at)
    return {"agent": agent, "mode": mode(db, agent), "budget": get(db, agent), "spent": spent, "turns": len(rows),
            "unknown": unknown}


def check(db: DB, agent: str, display: str = "") -> None:
    """On a plan: nothing (the plan stops the agent itself). Pay per use: refuse a new turn when there is no budget,
    the week's is used, or a cost is unknown."""
    st, who = status(db, agent), display or agent
    if st["mode"] == "plan":
        return
    if st["budget"] is None:
        raise Refused(f"{who} has no weekly budget yet. Only the owner sets one, in Admin, Agents.")
    if st["unknown"]:
        raise Refused(f"{st['unknown']} of {who}'s turns this week did not report their cost, so the budget cannot be "
                      "checked. The owner can look and press Carry on in Admin, Agents.")
    if st["spent"] >= st["budget"]:
        raise Refused(f"{who} has used this week's budget (${st['spent']:.2f} of ${st['budget']:.2f}).")
