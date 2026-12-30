"""Weekly upkeep (docs/UPKEEP.md section 2): routines the owner ticks on a project's card, run overnight.

The wording of each routine is in `templates/upkeep.json`; the owner's ticks are the `upkeep` table, written only by
`save`, from the signed-in page (a test checks), so no session can sign a project up for work. Nothing is ticked by
default (owner, item 562).

`arm` (clock) turns each tick into one night task (`jobs`, kind 'night', `system='upkeep:<key>:<id>'`) once a week,
from noon on the chosen day, so it runs that night. The night shift runs it like any night task: one at a time,
within the night budget, the owner's own queued tasks first. A night that runs out of budget leaves it queued for
the next night. `finished` turns its end into one Done line, and, when it left commits on its night branch, a note to
the chief to hand that branch to the project's session for a pull request through the usual rules. No upkeep worker
pushes, opens a pull request, merges or deploys (the night shift's own blocks).
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import control, ledger
from .db import DB
from .paths import REPO

Refused = control.Refused
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DEFAULT_DAY = "sun"
ARM_FROM_HOUR = 12            # armed from noon on its day, so it runs that night, not the night before
SYSTEM_PREFIX = "upkeep:"


def routines() -> list[dict]:
    raw = json.loads((REPO / "templates" / "upkeep.json").read_text())
    return [r for r in raw["routines"] if isinstance(r, dict) and r.get("id")]


def _by_id() -> dict:
    return {r["id"]: r for r in routines()}


def _known(db: DB, cwd: str) -> bool:
    return bool(cwd and (db.query("SELECT 1 FROM projects WHERE cwd=?", (cwd,))
                         or db.query("SELECT 1 FROM sessions WHERE cwd=? LIMIT 1", (cwd,))))


def chosen(db: DB, cwd: str) -> dict:
    rows = db.query("SELECT routine, day FROM upkeep WHERE cwd=? ORDER BY routine", (cwd,))
    return {"routines": [r["routine"] for r in rows], "day": rows[0]["day"] if rows else DEFAULT_DAY}


def offered(r: dict, verify: list | None, threat_model) -> bool:
    """Whether the card offers a routine: the two drafting ones only while there is something to draft."""
    need = r.get("offered")
    if need == "no-verify":
        return not verify
    if need == "no-threat-model":
        return threat_model is not True
    return True


def for_card(db: DB, cwd: str, verify: list | None, threat_model) -> dict:
    c = chosen(db, cwd)
    return {"day": c["day"], "chosen": c["routines"],
            "choices": [{"id": r["id"], "label": r["label"], "ends": r["ends"]}
                        for r in routines() if offered(r, verify, threat_model) or r["id"] in c["routines"]]}


def system_key(cwd: str, rid: str) -> str:
    from .cards import key_of
    return f"{SYSTEM_PREFIX}{key_of(cwd)}:{rid}"


def save(db: DB, data: Path, cwd: str, chosen_ids, day) -> dict:
    """The owner's ticks for one project. Page only: no CLI or mail path calls this."""
    if not isinstance(chosen_ids, list) or not all(isinstance(x, str) for x in chosen_ids):
        raise Refused("Choose routines from the list.")
    known = _by_id()
    bad = sorted(set(chosen_ids) - set(known))
    if bad:
        raise Refused("Nightdesk has no upkeep routine called " + ", ".join(bad) + ".")
    day = str(day or DEFAULT_DAY).lower()[:3]
    if day not in DAYS:
        raise Refused("Choose a day of the week.")
    if not _known(db, cwd):
        raise Refused("Nightdesk does not know that project.")
    now = ledger.now_iso()
    want = sorted(set(chosen_ids))
    with db as conn:
        old = {r["routine"] for r in conn.execute("SELECT routine FROM upkeep WHERE cwd=?", (cwd,))}
        conn.execute("DELETE FROM upkeep WHERE cwd=?", (cwd,))
        for rid in want:
            conn.execute("INSERT INTO upkeep(cwd, routine, day, chosen_at) VALUES (?,?,?,?)", (cwd, rid, day, now))
        from .clock import forget_refusals
        for rid in old - set(want):      # an unticked routine that is queued and not running is taken off the queue
            conn.execute("UPDATE jobs SET enabled=0 WHERE system=? AND id NOT IN"
                         " (SELECT job_id FROM job_runs WHERE status='running')", (system_key(cwd, rid),))
            for (jid,) in conn.execute("SELECT id FROM jobs WHERE system=?", (system_key(cwd, rid),)).fetchall():
                forget_refusals(conn, jid)   # nor does it keep saying it could not start
    control.log_action(data, f"upkeep for {cwd!r}: {', '.join(want) or 'none'} on {day}")
    return {"cwd": cwd, "routines": want, "day": day}


def _week(now: float) -> str:
    y, w, _ = datetime.fromtimestamp(now).isocalendar()
    return f"{y}-W{w:02d}"


def arm(db: DB, now: float | None = None) -> list[str]:
    """Queue each ticked routine once a week, from noon on its day. Returns the system keys armed."""
    from . import cards
    from .clock import get, put
    from .plugins import repo_root
    now = time.time() if now is None else now
    t = datetime.fromtimestamp(now)
    today = DAYS[t.weekday()]
    if t.hour < ARM_FROM_HOUR:
        return []
    known = _by_id()
    armed = []
    for row in db.query("SELECT cwd, routine, day FROM upkeep WHERE day=? ORDER BY cwd, routine", (today,)):
        r = known.get(row["routine"])
        if not r or not os.path.isdir(row["cwd"]):
            continue
        key = system_key(row["cwd"], r["id"])
        if get(db, "upkeep_week:" + key) == _week(now):
            continue
        put(db, "upkeep_week:" + key, _week(now))
        root = repo_root(row["cwd"])
        pd = cards.project_docs(root) if root else {"threat_model": None}
        if not offered(r, cards.verify_skills(root) if root else [], pd["threat_model"]):
            continue                      # nothing left to draft: the project has one now
        name = f"Upkeep: {r['label']} ({os.path.basename(row['cwd'].rstrip('/'))})"
        text = (f"[Weekly upkeep: {r['label']}]\n{r['text']}\n\nIf nothing is worth changing, commit nothing and end with "
                "one line beginning \"Nothing to change:\" saying what you checked.")
        with db as conn:
            conn.execute("INSERT INTO jobs(name, kind, target, text, sched, night_ok, enabled, system, created_by, created_at)"
                         " VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(system) DO UPDATE SET name=excluded.name,"
                         " target=excluded.target, text=excluded.text, enabled=1",
                         (name, "night", row["cwd"], text, "night", 1, 1, key, "owner", ledger.now_iso()))
            from .clock import forget_refusals      # a new week starts with no refused starts
            for (jid,) in conn.execute("SELECT id FROM jobs WHERE system=?", (key,)).fetchall():
                forget_refusals(conn, jid)
        armed.append(key)
    return armed


def _git(cwd: str, *args) -> str | None:
    try:
        p = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.strip() if p.returncode == 0 else None


def start_point(cwd: str) -> dict:
    """Where a night task started: its branch and commit, so its own commits can be counted in the morning."""
    return {"base": _git(cwd, "rev-parse", "--abbrev-ref", "HEAD"), "sha": _git(cwd, "rev-parse", "HEAD")}


def finished(db: DB, job, run_id: int, session_id: str | None, status: str, result: str | None) -> int | None:
    """One Done line for a finished upkeep task; a note to the chief when it left commits to review."""
    from . import board, mail
    from .clock import get
    if not (job["system"] or "").startswith(SYSTEM_PREFIX):
        return None
    try:
        start = json.loads(get(db, f"night_start:{run_id}") or "{}")
    except ValueError:
        start = {}
    branch, sha, base = start.get("branch"), start.get("sha"), start.get("base")
    cwd = job["target"]
    project = os.path.basename((cwd or "").rstrip("/"))
    label = job["name"].split(": ", 1)[-1].rsplit(" (", 1)[0]
    n = None
    if branch and sha and _git(cwd, "rev-parse", "--verify", "--quiet", branch):
        c = _git(cwd, "rev-list", "--count", f"{sha}..{branch}")
        n = int(c) if c and c.isdigit() else None
    last = " ".join((result or "").split())[-240:]
    if n:
        line = f"Upkeep, {project}: {label} left {n} commit{'s' if n != 1 else ''} on {branch} for review."
        chief = board.chief_session(db)
        if chief:
            try:
                mail.send(db, chief, f"Weekly upkeep in {cwd}: {label} left {n} commit(s) on branch {branch} (from "
                          f"{base or 'its starting branch'}). Hand it to the project's session: review it, run its "
                          "tests (and /verify where it has one), and open a pull request to its working branch through "
                          f"the usual rules. The worker's last words, unchecked: {last or '(none)'}",
                          sender="board", kind="clock")
            except Refused:
                pass
    elif status == "ok":
        line = f"Upkeep, {project}: {label}: {last or 'finished with nothing to report.'}"
    else:
        line = f"Upkeep, {project}: {label} did not finish: {last or 'no reason given.'}"
    return board.add(db, "task", line[:300], by="board", done=True, session_id=session_id)
