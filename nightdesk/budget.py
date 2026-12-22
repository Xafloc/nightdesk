"""A weekly spending ceiling per metered agent (docs/SECOND-AGENT.md, section 6). Set only by the owner, from the page.

Spend is what the agent itself reported for each turn (`agent_spend`, filled by handoff.drain). A turn whose cost
was not reported is unknown, never zero: it holds new work until the owner looks (Carry on in Admin), because an
unknown cost could be any size. With no budget set, the agent does not run at all.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from . import ledger
from .control import Refused
from .db import DB

WEEK = timedelta(days=7)


def _key(agent: str) -> str:
    return f"budget_{agent}_usd_week"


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


def record(db: DB, agent: str, session_id: str | None, ts: str, cost) -> None:
    with db as conn:
        conn.execute("INSERT INTO agent_spend(agent, session_id, ts, cost_usd) VALUES (?,?,?,?)",
                     (agent, session_id, ts, float(cost) if isinstance(cost, (int, float)) else None))


def status(db: DB, agent: str, now: float | None = None) -> dict:
    since = (datetime.fromtimestamp(time.time() if now is None else now, timezone.utc) - WEEK).isoformat()
    seen = db.query("SELECT value FROM kv WHERE key=?", (f"budget_{agent}_seen",))
    seen_at = seen[0]["value"] if seen else ""
    rows = db.query("SELECT ts, cost_usd FROM agent_spend WHERE agent=? AND ts>=?", (agent, since))
    spent = round(sum(r["cost_usd"] for r in rows if r["cost_usd"] is not None), 4)
    unknown = sum(1 for r in rows if r["cost_usd"] is None and r["ts"] > seen_at)
    return {"agent": agent, "budget": get(db, agent), "spent": spent, "turns": len(rows), "unknown": unknown}


def check(db: DB, agent: str, display: str = "") -> None:
    """Refuse a new turn when there is no budget, the week's is used, or a cost is unknown."""
    st, who = status(db, agent), display or agent
    if st["budget"] is None:
        raise Refused(f"{who} has no weekly budget yet. Only the owner sets one, in Admin, Agents.")
    if st["unknown"]:
        raise Refused(f"{st['unknown']} of {who}'s turns this week did not report their cost, so the budget cannot be "
                      "checked. The owner can look and press Carry on in Admin, Agents.")
    if st["spent"] >= st["budget"]:
        raise Refused(f"{who} has used this week's budget (${st['spent']:.2f} of ${st['budget']:.2f}).")
