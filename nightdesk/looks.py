"""Looks: which 8-bit animation each project's window shows in the Night Office.

A project (its folder) gets one at random the first time it is seen, from the looks used least,
so neighbours rarely match. The owner changes it with the pencil on the window. A session with no
folder is keyed by its own id. A role desk (the chief, support) is keyed by its role, so two desks
working in the same folder still have their own windows; the first one keeps the folder's look. The sprites themselves are in web/static/looks.js; the ids below
must match them (a test checks).
"""
from __future__ import annotations

import random

from . import control, ledger
from .db import DB

LOOKS = ("typist", "robot", "cat", "wizard", "chef", "astronaut", "hamster", "coffee", "rocket", "printer", "dj",
         "painter", "octopus", "dog", "ufo", "smith", "flask", "knight", "plant", "fish", "bird", "train", "guitar",
         "bee", "crane", "drummer", "frog", "owl")


def key_of(s: dict) -> str:
    if s.get("role"):
        return "role:" + s["role"]
    return (s.get("cwd") or "").rstrip("/") or "session:" + s["session_id"]


def _roles(db: DB) -> dict:
    """session_id -> role, for the role desks."""
    return {r["session_id"]: r["role"] for r in db.query(
        "SELECT s.session_id, st.role FROM standing st JOIN sessions s ON s.agent = st.agent"
        " AND s.agent_session_id = st.agent_session_id WHERE st.role IS NOT NULL")}


def for_live(db: DB, live: list[dict], rng: random.Random | None = None) -> None:
    """Give each live session its project's look, choosing one for a project seen for the first time."""
    if not live:
        return
    rng = rng or random
    roles = _roles(db)
    for s in live:
        if s["session_id"] in roles:
            s["role"] = roles[s["session_id"]]
    keys = {key_of(s) for s in live}
    q = ",".join("?" * len(keys))
    have = {r["key"]: r["look"] for r in db.query(f"SELECT key, look FROM looks WHERE key IN ({q})", list(keys))}
    missing = sorted(keys - set(have))
    if missing:
        used = {k: 0 for k in LOOKS}
        for r in db.query("SELECT look, COUNT(*) AS n FROM looks GROUP BY look"):
            if r["look"] in used:
                used[r["look"]] = r["n"]
        folder_of = {key_of(s): (s.get("cwd") or "").rstrip("/") for s in live if s.get("role")}
        taken = {r["look"] for r in db.query("SELECT look FROM looks WHERE key LIKE 'role:%'")}
        # The chief first, so it keeps the look its folder already had.
        missing.sort(key=lambda k: (k != "role:chief", k))
        with db as conn:
            for k in missing:
                seed = db.query("SELECT look FROM looks WHERE key=?", (folder_of[k],)) if k in folder_of else []
                if seed and seed[0]["look"] not in taken:
                    pick = seed[0]["look"]
                else:
                    pool = {x: n for x, n in used.items() if x not in taken} or used
                    low = min(pool.values())
                    pick = rng.choice([x for x, n in pool.items() if n == low])
                if k.startswith("role:"):
                    taken.add(pick)
                conn.execute("INSERT OR IGNORE INTO looks(key, look, chosen_by, at) VALUES (?,?,?,?)",
                             (k, pick, "random", ledger.now_iso()))
                used[pick] += 1
        have.update({r["key"]: r["look"] for r in db.query(f"SELECT key, look FROM looks WHERE key IN ({q})", list(keys))})
    for s in live:
        s["look"] = have.get(key_of(s), LOOKS[0])
        s["look_key"] = key_of(s)


def choose(db: DB, key: str, look: str) -> dict:
    """The owner picks a look for a project. Only a known look, for a project already seen."""
    if look not in LOOKS:
        raise control.Refused("There is no such look.")
    key = str(key or "").strip()
    if not db.query("SELECT 1 FROM looks WHERE key=?", (key,)):
        raise control.Refused("That project has no window yet.")
    with db as conn:
        conn.execute("UPDATE looks SET look=?, chosen_by='owner', at=? WHERE key=?", (look, ledger.now_iso(), key))
    return {"key": key, "look": look}
