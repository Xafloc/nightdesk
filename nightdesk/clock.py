"""The clock: routines, timed launches, the night shift, the NIGHT and AFK switches, autopilot
and checkpoints.

Everything that runs on a clock is a row in `jobs`; each run is a row in `job_runs`, and a
routine's health is read from those. A job is claimed (its next time written) before it
fires, so it can never fire twice.
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import agents, board, control, ledger, mail, readings, standing, tmuxctl
from .config import Settings
from .db import DB
from .queries import NOISE_SQL

Refused = control.Refused
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
HM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
DEFAULTS = {
    "night_mode": "auto",        # auto (by the hours below) | on | off
    "night_start": "22:00",
    "night_end": "07:00",        # also when the morning report is asked for
    "night_budget": "30",        # percent of the weekly limit night work may use in one night
    "afk": "0",
    "autopilot": "0",
    "autopilot_start": "07:00",
    "autopilot_end": "22:00",
    "autopilot_gap": "20",       # minutes between wakes of the chief
    "autopilot_ceiling": "90",   # autopilot rests while the weekly limit is at least this % used
    "checkpoint_pct": "75",      # 0 turns checkpoints off
    "notify": "1",               # notifications for new whiteboard lines
    "notify_questions": "1",     # and for a session left waiting on a question
    "quiet": "1",
    "host_screen": "0",
    "updates": "0",              # Nightdesk keeps Claude Code up to date: one update a night (updates.py)
    "updates_at": "04:30",          # the host screen in the page (x11vnc on demand); off until the owner turns it on
    "quiet_start": "22:00",      # quiet hours hold every notification channel
    "quiet_end": "07:00",
}
COMMAND_TIMEOUT = 30 * 60
LATE_GRACE = 15 * 60
STALE_READING = 12 * 3600
NIGHT_IDLE_DONE = 3 * 60         # a night worker idle this long after replying is finished
NIGHT_WAIT_GIVE_UP = 30 * 60     # one stuck at a question this long is set aside
NIGHT_START_GIVE_UP = 10 * 60    # one still starting this long is stuck at a question before it began
WAIT_NOTE_AFTER = 3 * 60
CHECKPOINT_GIVE_UP = 15 * 60
# Commands a night worker may never run. A guard, not a sandbox: the task's instructions say the same.
NIGHT_BLOCK = ["Bash(git push *)", "Bash(gh pr create *)", "Bash(gh pr merge *)", "Bash(gh release *)",
               "Bash(npm publish *)", "Bash(docker push *)", "Bash(az *)", "Bash(aws *)", "Bash(gcloud *)",
               "Bash(kubectl *)", "Bash(terraform apply *)", "Bash(ssh *)", "Bash(scp *)", "Bash(rsync *)"]
_procs: dict[int, subprocess.Popen] = {}


# ---- settings and switches ---------------------------------------------------

def get(db: DB, key: str) -> str:
    r = db.query("SELECT value FROM kv WHERE key=?", (key,))
    return r[0][0] if r else DEFAULTS.get(key, "")


def put(db: DB, key: str, value) -> None:
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (key, str(value)))


def settings(db: DB) -> dict:
    return {k: get(db, k) for k in DEFAULTS}


def update_settings(db: DB, changes: dict) -> dict:
    for k, v in changes.items():
        if k not in DEFAULTS:
            raise Refused(f"Unknown setting {k}.")
        v = str(v).strip()
        if k.endswith(("_start", "_end", "_at")) and not HM.match(v):
            raise Refused("Write times as HH:MM, like 22:00.")
        if k == "night_mode" and v not in ("auto", "on", "off"):
            raise Refused("NIGHT is auto, on or off.")
        if k in ("afk", "autopilot", "notify", "notify_questions", "quiet", "host_screen", "updates") and v not in ("0", "1"):
            raise Refused("A switch is on or off.")
        if k == "autopilot_gap" and not (v.isdigit() and 5 <= int(v) <= 240):
            raise Refused("The gap between wakes is 5 to 240 minutes.")
        if k in ("night_budget", "checkpoint_pct", "autopilot_ceiling") and not (v.isdigit() and 0 <= int(v) <= 100):
            raise Refused("A percentage is a whole number from 0 to 100.")
        put(db, k, v)
    return settings(db)


def _minutes(hm: str) -> int:
    h, m = hm.split(":")
    return int(h) * 60 + int(m)


def in_window(start: str, end: str, now: float | None = None) -> bool:
    t = datetime.fromtimestamp(time.time() if now is None else now)
    m, a, b = t.hour * 60 + t.minute, _minutes(start), _minutes(end)
    return a <= m < b if a <= b else (m >= a or m < b)   # a window may run past midnight


def night_on(db: DB, now: float | None = None) -> bool:
    mode = get(db, "night_mode")
    if mode in ("on", "off"):
        return mode == "on"
    return in_window(get(db, "night_start"), get(db, "night_end"), now)


def switches(db: DB, now: float | None = None) -> dict:
    return {"night": night_on(db, now), "night_mode": get(db, "night_mode"), "afk": get(db, "afk") == "1",
            "autopilot": get(db, "autopilot") == "1", "night_start": get(db, "night_start"),
            "night_end": get(db, "night_end"), "autopilot_gap": int(get(db, "autopilot_gap")),
            "autopilot_note": get(db, "autopilot_note") or None, "host_screen": get(db, "host_screen") == "1"}


def write_switch_file(db: DB, data: Path) -> None:
    """The hooks read this file (they never read the database) to tell sessions about AFK and
    NIGHT once per change."""
    sw = switches(db)
    path = data / "switches.json"
    try:
        old = json.loads(path.read_text())
    except (OSError, ValueError):
        old = {}
    state = {"afk": sw["afk"], "night": sw["night"]}
    version = old.get("v", 0) + (1 if {k: old.get(k) for k in state} != state else 0)
    new = {"v": version, **state, "nd": agents.nd_command(), "chief": board.chief_session(db) is not None,
           "handoffs": str(data / "handoffs")}
    if new != old:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(new))
        os.replace(tmp, path)


# ---- jobs --------------------------------------------------------------------

def next_due(job, after: float) -> float | None:
    sched = job["sched"]
    if sched == "every":
        return after + max(1, int(job["every_min"])) * 60
    if sched == "once":
        return job["once_at"] if job["once_at"] and job["once_at"] > after - 1 else None
    if sched != "daily":
        return None
    h, m = (int(x) for x in job["at_time"].split(":"))
    allowed = [d for d in (job["days"] or "").split(",") if d] or DAYS
    base = datetime.fromtimestamp(after)
    for i in range(0, 8):
        cand = (base + timedelta(days=i)).replace(hour=h, minute=m, second=0, microsecond=0)
        if cand.timestamp() > after and DAYS[cand.weekday()] in allowed:
            return cand.timestamp()
    return None


def add_job(db: DB, *, name: str, kind: str, by: str, target: str | None = None, text: str | None = None,
            sched: str = "manual", at_time: str | None = None, days: str | None = None, every_min: int | None = None,
            once_at: float | None = None, night_ok: bool = False, model: str | None = None, effort: str | None = None,
            system: str | None = None, settings_: Settings | None = None, now: float | None = None,
            tier: str | None = None) -> int:
    now = time.time() if now is None else now
    name = " ".join(str(name or "").split())[:80]
    if not name:
        raise Refused("Give the routine a name.")
    if system in ("news", "update"):
        raise Refused("That routine is kept by Nightdesk.")
    if kind not in ("desk", "launch", "command", "night"):
        raise Refused("A routine calls a desk, launches a session, runs a command, or is night work.")
    if kind == "command" and by != "owner":
        raise Refused("Only the owner can schedule a command. A session can queue night work instead.")
    if kind == "command" and not (target or "").strip():
        raise Refused("Write the command to run.")
    if kind in ("launch", "night"):
        target = control.check_folder(target or "", settings_ or Settings())
        if not (text or "").strip() and kind == "night":
            raise Refused("Say what the night task should do.")
    if kind == "desk" and not (text or "").strip():
        raise Refused("Write the line the desk is called in with.")
    if kind == "night":
        sched = "night"
    if sched not in ("daily", "every", "once", "manual", "night"):
        raise Refused("Unknown schedule.")
    if sched == "daily":
        if not HM.match(at_time or ""):
            raise Refused("Write the time as HH:MM.")
        days = ",".join(d for d in (days or "").lower().replace(" ", "").split(",") if d)
        if any(d not in DAYS for d in days.split(",") if d):
            raise Refused("Days are mon, tue, wed, thu, fri, sat, sun.")
    if sched == "every" and not (every_min and 5 <= int(every_min) <= 7 * 1440):
        raise Refused("Every is between 5 minutes and a week.")
    if sched == "once" and not (once_at and once_at > now):
        raise Refused("Pick a time in the future.")
    row = {"sched": sched, "at_time": at_time, "days": days, "every_min": every_min, "once_at": once_at}
    with db as conn:
        cur = conn.execute(
            "INSERT INTO jobs(name, kind, target, text, model, effort, sched, at_time, days, every_min, once_at,"
            " night_ok, next_due, system, created_by, created_at, tier) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (name, kind, target, (text or "").strip() or None, model, effort, sched, at_time, days, every_min,
             once_at, int(bool(night_ok)), next_due(row, now), system, by, ledger.now_iso(), tier))
        return cur.lastrowid


def ensure_morning_report(db: DB) -> None:
    """The chief is asked for the morning report when the night ends. Kept in step with the hours."""
    at = get(db, "night_end")
    text = ("Good morning. Write the morning report: run `{nd} night report` and `{nd} registers`, add what "
            "needs the owner to the whiteboard as Waiting on you, put what got done under Done, say how many "
            "decision-register items are open, and write the draft of the day. Keep it short.").format(nd=agents.nd_command())
    rows = db.query("SELECT * FROM jobs WHERE system='morning'")
    if not rows:
        add_job(db, name="Morning report", kind="desk", by="owner", target="Chief", text=text, sched="daily",
                at_time=at, night_ok=True, system="morning")
    elif rows[0]["at_time"] != at or rows[0]["text"] != text:
        r = dict(rows[0], at_time=at)
        with db as conn:
            conn.execute("UPDATE jobs SET at_time=?, text=?, next_due=? WHERE id=?",
                         (at, text, next_due(r, time.time()), r["id"]))


def get_job(db: DB, jid: int):
    r = db.query("SELECT * FROM jobs WHERE id=?", (int(jid),))
    if not r:
        raise Refused("There is no such routine.")
    return r[0]


def forget_refusals(conn, jid: int) -> None:
    """A night task's refused starts are its own: removed, turned on again or re-armed, it starts with none (an id
    can be reused once a task is deleted)."""
    conn.execute("DELETE FROM kv WHERE key IN (?, ?)", (f"night_refused:{int(jid)}", f"night_retry_at:{int(jid)}"))


def remove_job(db: DB, jid: int) -> None:
    j = get_job(db, jid)
    if j["system"]:
        raise Refused("Nightdesk keeps that routine. Pause it instead.")
    with db as conn:
        conn.execute("DELETE FROM job_runs WHERE job_id=?", (jid,))
        conn.execute("DELETE FROM jobs WHERE id=?", (jid,))
        forget_refusals(conn, jid)


def set_enabled(db: DB, jid: int, on: bool) -> None:
    j = get_job(db, jid)
    with db as conn:
        conn.execute("UPDATE jobs SET enabled=?, next_due=? WHERE id=?",
                     (int(on), next_due(j, time.time()) if on else j["next_due"], jid))
        if on:
            forget_refusals(conn, jid)


def _start_run(db: DB, jid: int, status="running", result=None, session_id=None, now=None) -> int:
    now = time.time() if now is None else now
    with db as conn:
        return conn.execute("INSERT INTO job_runs(job_id, started_at, ended_at, status, result, session_id)"
                            " VALUES (?,?,?,?,?,?)", (jid, now, None if status == "running" else now, status, result,
                                                      session_id)).lastrowid


def _end_run(db: DB, rid: int, status: str, result: str | None) -> None:
    with db as conn:
        conn.execute("UPDATE job_runs SET status=?, result=?, ended_at=? WHERE id=?",
                     (status, (result or "")[:500] or None, time.time(), rid))


def fire(db: DB, data: Path, tmux: tmuxctl.Tmux, adapters: dict, settings_: Settings, job, now=None) -> int:
    """Run one job now. Returns the run id. A failure is recorded as the run's result, except a night task's refused
    start: that is raised (Refused) and writes no run, since the task stays queued with its reason (#187)."""
    now = time.time() if now is None else now
    kind = job["kind"]
    if kind == "night":
        try:
            return _start_night(db, data, tmux, adapters, settings_, job, now)
        except Refused:
            raise
        except Exception as e:   # a job must never take the clock down; a crash waits and shows, as a refusal does
            why = f"It could not start: {type(e).__name__}: {e}"
            if db.query("SELECT enabled FROM jobs WHERE id=? AND enabled=1", (job["id"],)):
                put(db, f"night_refused:{job['id']}", why)
                put(db, f"night_retry_at:{job['id']}", str(now + NIGHT_RETRY_AFTER))
            return _start_run(db, job["id"], "failed", why, now=now)
    try:
        if job["system"] == "news":
            from . import news
            return news.fire(db, data, adapters, job, now)
        if job["system"] == "update":
            from . import updates
            return updates.fire(db, adapters, job, now)
        if kind == "desk":
            return _fire_desk(db, data, tmux, adapters, settings_, job, now)
        if kind == "launch":
            if (note := untrusted_note(adapters["claude"], job["target"])) and night_on(db, now):
                return _start_run(db, job["id"], "failed", note, now=now)
            out = control.launch(db, data, tmux, adapters["claude"], settings_, cwd=job["target"], name=job["name"],
                                 prompt=job["text"], model=job["model"], effort=job["effort"], tier=job["tier"],
                                 role="project")   # its picked tier, else the project's or the role's
            return _start_run(db, job["id"], "ok", f"Started session {out['session_id'][:8]}", out["session_id"], now)
        if kind == "command":
            return _fire_command(db, data, job, now)
    except Refused as e:
        return _start_run(db, job["id"], "failed", str(e), now=now)
    except Exception as e:   # a job must never take the clock down
        return _start_run(db, job["id"], "failed", f"{type(e).__name__}: {e}", now=now)
    return _start_run(db, job["id"], "failed", "Unknown kind of job.", now=now)


def _desk_row(db: DB, name: str):
    name = (name or "").strip().lower()
    return next((r for r in standing.rows(db) if r["name"].lower() == name or (r["role"] or "").lower() == name), None)


def _fire_desk(db, data, tmux, adapters, settings_, job, now) -> int:
    row = _desk_row(db, job["target"])
    if row is None:
        return _start_run(db, job["id"], "failed", f"There is no desk called {job['target']}.", now=now)
    sid = agents.ledger_id(adapters[row["agent"]], row["agent_session_id"])
    status = db.query("SELECT status FROM sessions WHERE session_id=?", (sid,))
    note = ""
    if not status or status[0]["status"] not in ("live", "starting"):
        if row["role"]:
            agents.call(db, data, tmux, adapters[row["agent"]], settings_, row["role"])
        else:
            control.resume(db, data, tmux, adapters[row["agent"]], settings_, sid)
        note = " It was away, so it was called in first."
    mail.send(db, sid, job["text"], sender="board", kind="clock")
    mail.deliver(db, tmux, adapters)
    return _start_run(db, job["id"], "ok", f"Called {row['name']}.{note}", sid, now)


def _fire_command(db, data, job, now) -> int:
    logs = data / "logs" / "jobs"
    logs.mkdir(parents=True, exist_ok=True)
    rid = _start_run(db, job["id"], now=now)
    log = logs / f"{job['id']}-{rid}.log"
    with open(log, "wb") as f:
        # The owner wrote this command (sessions may not schedule commands), so a shell runs it.
        p = subprocess.Popen(["bash", "-lc", job["target"]], stdout=f, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, start_new_session=True, cwd=os.path.expanduser("~"),
                             env=tmuxctl.clean_env())
    _procs[rid] = p
    with db as conn:
        conn.execute("UPDATE job_runs SET pid=?, log_path=? WHERE id=?", (p.pid, str(log), rid))
    return rid


def _last_line(path: str | None) -> str:
    try:
        lines = [l for l in Path(path).read_text(errors="replace").splitlines() if l.strip()]
        return lines[-1][:300] if lines else "(no output)"
    except OSError:
        return "(no log)"


def reap_commands(db: DB, now=None) -> None:
    now = time.time() if now is None else now
    for r in db.query("SELECT r.* FROM job_runs r JOIN jobs j ON j.id=r.job_id WHERE r.status='running' AND j.kind='command'"
                      " AND j.system IS NULL"):
        p = _procs.get(r["id"])
        if p is None:   # the server restarted while it ran
            _end_run(db, r["id"], "failed", "Nightdesk restarted while this ran, so its result is unknown.")
            continue
        code = p.poll()
        if code is None:
            if now - r["started_at"] > COMMAND_TIMEOUT:
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                _end_run(db, r["id"], "failed", f"Stopped after {COMMAND_TIMEOUT // 60} minutes.")
                _procs.pop(r["id"], None)
            continue
        _end_run(db, r["id"], "ok" if code == 0 else "failed",
                 _last_line(r["log_path"]) if code == 0 else f"exit {code}: {_last_line(r['log_path'])}")
        _procs.pop(r["id"], None)


def fire_due(db: DB, data, tmux, adapters, settings_, now=None) -> list[int]:
    now = time.time() if now is None else now
    fired = []
    night = night_on(db, now)
    for job in db.query("SELECT * FROM jobs WHERE enabled=1 AND sched IN ('daily','every','once')"
                        " AND next_due IS NOT NULL AND next_due <= ?", (now,)):
        nxt = next_due(job, now) if job["sched"] != "once" else None
        with db as conn:   # claim first: written before it fires, so it can never fire twice
            if conn.execute("UPDATE jobs SET next_due=? WHERE id=? AND next_due=?",
                            (nxt, job["id"], job["next_due"])).rowcount != 1:
                continue
            if job["sched"] == "once":
                conn.execute("UPDATE jobs SET enabled=0 WHERE id=?", (job["id"],))
        if night and not job["night_ok"]:
            _start_run(db, job["id"], "skipped", "NIGHT was on, and this routine is not allowed at night.", now=now)
            continue
        fired.append(fire(db, data, tmux, adapters, settings_, job, now))
    return fired


# ---- health ------------------------------------------------------------------

def health(job, last, now=None) -> tuple[str, str]:
    """(state, sentence). Read from the job's own runs, never from the scheduler's hopes."""
    now = time.time() if now is None else now
    if job["kind"] == "night":
        # queued while enabled: a night task is turned off the moment it starts, so an enabled one (new, refused and
        # waiting, or an upkeep task armed again this week) is lined up, whatever an earlier run said
        if job["enabled"] and (last is None or last["status"] != "running"):
            return "queued", "Waiting for the night shift."
        if last is None:                    # off and never run: an upkeep routine unticked before its first night
            return "paused", "Taken off the queue."
        return {"running": ("running", "Working on it now."), "ok": ("healthy", last["result"] or "Done."),
                "failed": ("failed", last["result"] or "Failed.")}.get(last["status"], ("unknown", ""))
    if not job["enabled"]:
        return "paused", "Paused."
    if last is not None and last["status"] == "running":
        return "running", "Running now."
    if last is not None and last["status"] == "failed":
        return "failed", last["result"] or "The last run failed."
    if job["sched"] in ("daily", "every") and job["next_due"] and job["next_due"] < now - LATE_GRACE:
        return "late", "It should have run by now and has not."
    if job["sched"] == "manual":
        return "manual", "Runs when you press Run."
    if last is None:
        return "waiting", "Has not run yet."
    if last["status"] == "skipped":
        return "healthy", last["result"] or "Skipped."
    return "healthy", last["result"] or "Ran."


def describe(job) -> str:
    s = job["sched"]
    if s == "daily":
        days = job["days"] or ""
        when = ("every day" if not days or len(days.split(",")) == 7 else "weekdays" if days == "mon,tue,wed,thu,fri"
                else days.replace(",", " "))
        return f"{when} at {job['at_time']}"
    if s == "every":
        m = int(job["every_min"])
        return f"every {m // 60} h" if m % 60 == 0 else f"every {m} min"
    if s == "once":
        return "once, " + datetime.fromtimestamp(job["once_at"]).strftime("%a %d %b %H:%M")
    if s == "night":
        return "next night"
    return "manual"


def overview(db: DB, now=None) -> dict:
    now = time.time() if now is None else now
    out = []
    for j in db.query("SELECT * FROM jobs ORDER BY (system IS NULL), sched='night', id"):
        last = db.query("SELECT * FROM job_runs WHERE job_id=? ORDER BY id DESC LIMIT 1", (j["id"],))
        last = last[0] if last else None
        state, sentence = health(j, last, now)
        out.append({"id": j["id"], "name": j["name"], "kind": j["kind"], "target": j["target"], "text": j["text"],
                    "schedule": describe(j), "sched": j["sched"], "enabled": bool(j["enabled"]), "system": j["system"],
                    "night_ok": bool(j["night_ok"]), "next_due": j["next_due"], "health": state, "result": sentence,
                    "tier": j["tier"], "model": j["model"], "effort": j["effort"],
                    "last_ran": last["started_at"] if last else None, "session_id": last["session_id"] if last else None,
                    "created_by": mail.label(db, j["created_by"]),
                    "refused": get(db, f"night_refused:{j['id']}") or None if j["kind"] == "night" else None})
    routines = [r for r in out if r["kind"] != "night"]
    bad = [r for r in routines if r["health"] in ("failed", "late")]
    return {"routines": routines, "night": [r for r in out if r["kind"] == "night"],
            "healthy": len([r for r in routines if r["health"] not in ("failed", "late")]), "total": len(routines),
            "bad": [r["name"] for r in bad], "switches": switches(db, now), "settings": settings(db),
            "night_note": night_note_now(db)}


# ---- the night shift ----------------------------------------------------------

def _night_rules(db: DB, cwd: str) -> tuple[list[str], str]:
    from .queries import FOLDER_WS
    r = db.query(f"SELECT w.allow_push FROM workspaces w WHERE w.id = {FOLDER_WS.format(col='?')}", (cwd,))
    allow_push = bool(r and r[0][0])
    block = [b for b in NIGHT_BLOCK if not (allow_push and b == "Bash(git push *)")]
    push = ("You may push the night branch to its remote, never to the default branch." if allow_push
            else "Do not push; that is blocked.")
    return block, push


def night_branch(job, now: float | None = None) -> str:
    day = datetime.fromtimestamp(time.time() if now is None else now).strftime("%Y-%m-%d")
    return "night/" + day + "-" + re.sub(r"[^a-z0-9]+", "-", job["name"].lower()).strip("-")[:30]


def _night_prompt(job, push: str, branch: str | None = None) -> str:
    branch = branch or night_branch(job)
    return ("[Nightdesk night shift]\nYou are working overnight while the owner sleeps. Work only in this folder. "
            f"You may read, edit, run tests, and commit to a local branch named {branch}. {push} Do not deploy, "
            "publish, send anything to anyone, or touch credentials or money; several of those commands are blocked. "
            "If you need the owner, stop and say exactly what you need. When you finish, end with a short summary of "
            "what you did and what is left.\n\nThe task:\n" + job["text"])


def untrusted_note(adapter, cwd: str) -> str | None:
    """A sentence when Claude Code would stop to ask whether to trust this folder."""
    if getattr(adapter, "folder_trusted", None) and adapter.folder_trusted(cwd) is False:
        return (f"Claude Code has not been told to trust {cwd} yet, and nobody is there to answer that question. "
                "Start a session there once from New session and answer it; the task stays queued until then.")
    return None


NIGHT_RETRY_AFTER = 600                 # a refused night task waits this long, behind the others; never set aside


def _start_night(db, data, tmux, adapters, settings_, job, now) -> int:
    block, push = _night_rules(db, job["target"])
    branch = night_branch(job, now)
    from . import upkeep
    start = {"branch": branch, **upkeep.start_point(job["target"])}   # so the morning can count its own commits
    try:
        out = control.launch(db, data, tmux, adapters["claude"], settings_, cwd=job["target"], name="Night: " + job["name"],
                             prompt=_night_prompt(job, push, branch), model=job["model"], effort=job["effort"],
                             disallowed=block, worker=True, role="night",
                             parent_session_id=job["created_by"] if job["created_by"] not in ("owner", "board") else None)
    except control.Refused as e:          # never set aside: it waits behind the rest of the queue (#187)
        why = f"It could not start: {e}"
        put(db, f"night_refused:{job['id']}", why)          # shown under Lined up, with Remove
        put(db, f"night_retry_at:{job['id']}", str(now + NIGHT_RETRY_AFTER))
        raise control.Refused(why)          # the note shows it while it waits (night_note_now), and drops it after
    with db as conn:
        conn.execute("DELETE FROM kv WHERE key IN (?, ?)", (f"night_refused:{job['id']}", f"night_retry_at:{job['id']}"))
        conn.execute("UPDATE jobs SET enabled=0 WHERE id=?", (job["id"],))   # a night task runs once (upkeep re-arms weekly)
    rid = _start_run(db, job["id"], "running", None, out["session_id"], now)
    put(db, f"night_start:{rid}", json.dumps(start))
    return rid


def _budget_ok(db: DB, now: float) -> tuple[bool, str]:
    u = readings.usage(db, "claude", now)
    week = next((w for w in u["windows"] if w["key"] == "seven_day"), None)
    if week is None or week["used_pct"] is None or u["age_seconds"] is None or u["age_seconds"] > STALE_READING:
        return False, "Night work did not start: there is no recent reading of the weekly limit, and Nightdesk never guesses."
    night_key = datetime.fromtimestamp(now - 12 * 3600).strftime("%Y-%m-%d")   # one key per night
    start = get(db, "night_start_pct:" + night_key)
    if not start:
        put(db, "night_start_pct:" + night_key, week["used_pct"])
        start = str(week["used_pct"])
    used = week["used_pct"] - float(start)
    budget = float(get(db, "night_budget"))
    if used >= budget:
        return False, f"Night work stopped: it used {used:.0f}% of the weekly limit tonight, the budget is {budget:.0f}%."
    if week["used_pct"] >= 95:
        return False, f"Night work stopped: the weekly limit is at {week['used_pct']:.0f}%."
    return True, ""


def night_shift(db: DB, data, tmux, adapters, settings_, now=None) -> str | None:
    """Finish what is done, then start the next queued task if it is night and the budget allows.
    One night task runs at a time."""
    now = time.time() if now is None else now
    def end(r, status, result):
        _end_run(db, r["id"], status, result)
        job = db.query("SELECT * FROM jobs WHERE id=?", (r["job_id"],))
        if job and (job[0]["system"] or "").startswith("upkeep:"):
            try:
                from . import upkeep
                upkeep.finished(db, job[0], r["id"], r["session_id"], status, result)
            except Exception:
                pass                     # a report must never stop the night shift
    running = db.query("SELECT r.*, s.status AS s_status, s.activity, s.activity_at FROM job_runs r JOIN jobs j ON j.id=r.job_id"
                       " LEFT JOIN sessions s ON s.session_id=r.session_id WHERE j.kind='night' AND r.status='running'")
    busy = False
    for r in running:
        last = db.query("SELECT text FROM turns WHERE session_id=? AND role='assistant' ORDER BY id DESC LIMIT 1",
                        (r["session_id"],))
        result = (last[0]["text"] if last else "")[-400:] or None
        since = _age(r["activity_at"], now)
        started = _age(datetime.fromtimestamp(r["started_at"]).astimezone().isoformat(), now)
        if r["s_status"] == "starting" and started is not None and started >= NIGHT_START_GIVE_UP:
            end(r, "failed", "Stopped at a question before it started (often Claude Code asking whether to "
                     "trust the folder). It is left open for the morning: open its terminal to see.")
        elif r["s_status"] not in ("live", "starting") and r["s_status"] is not None:
            end(r, "ok" if last else "failed", result or "The session ended without a reply.")
        elif r["activity"] == "idle" and last and since is not None and since >= NIGHT_IDLE_DONE:
            end(r, "ok", result)
            try:
                control.end(db, data, tmux, adapters["claude"], r["session_id"])
            except Refused:
                pass
        elif r["activity"] == "waiting" and since is not None and since >= NIGHT_WAIT_GIVE_UP:
            end(r, "failed", "Stopped at a question it needs the owner for. It is left open for the morning.")
        else:
            busy = True
    if busy or not night_on(db, now):
        return None
    queued = db.query("SELECT * FROM jobs WHERE kind='night' AND enabled=1"   # the owner's own tasks before upkeep
                      " ORDER BY (COALESCE(system, '') LIKE 'upkeep:%'), id")
    notes = [n for n in (untrusted_note(adapters["claude"], j["target"]) for j in queued) if n]
    ready = [j for j in queued if not untrusted_note(adapters["claude"], j["target"])
             and float(get(db, f"night_retry_at:{j['id']}") or 0) <= now]     # a refused start waits its turn
    ready.sort(key=lambda j: bool(get(db, f"night_refused:{j['id']}")))      # and goes behind the others
    if not ready:
        put(db, "night_note", " ".join(dict.fromkeys(notes)))
        return notes[0] if notes else None
    ok, why = _budget_ok(db, now)
    if not ok:
        put(db, "night_note", why)
        return why
    put(db, "night_note", " ".join(dict.fromkeys(notes)))
    try:
        fire(db, data, tmux, adapters, settings_, ready[0], now)
    except Refused as e:                    # it waits its turn again (night_note_now says why); the queue goes on
        return str(e)
    return ready[0]["name"]


def _age(iso: str | None, now: float) -> float | None:
    if not iso:
        return None
    try:
        return now - datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def night_note_now(db: DB) -> str | None:
    """The night's note as it stands: what the shift wrote, plus each queued task's refused start, read now. A task
    that has since started, or was removed, is no longer named (its refusal keys are gone)."""
    lines = [get(db, "night_note")] + [
        f"{j['name']}: {why} It tries again after the others."
        for j in db.query("SELECT id, name FROM jobs WHERE kind='night' AND enabled=1 ORDER BY id")
        if (why := get(db, f"night_refused:{j['id']}"))]
    return " ".join(dict.fromkeys(x for x in lines if x)) or None


def night_report(db: DB, since_hours: float = 16, now=None) -> dict:
    now = time.time() if now is None else now
    rows = db.query("SELECT r.*, j.name, j.kind FROM job_runs r JOIN jobs j ON j.id=r.job_id WHERE r.started_at >= ?"
                    " ORDER BY r.id", (now - since_hours * 3600,))
    queued = db.query("SELECT name FROM jobs WHERE kind='night' AND enabled=1 ORDER BY id")
    return {"runs": [{"name": r["name"], "kind": r["kind"], "status": r["status"], "result": r["result"],
                      "session": mail.label(db, r["session_id"]) if r["session_id"] else None,
                      "started": datetime.fromtimestamp(r["started_at"]).strftime("%H:%M")} for r in rows],
            "still_queued": [q["name"] for q in queued], "note": night_note_now(db)}


# ---- autopilot, AFK and checkpoints --------------------------------------------

AUTOPILOT_SETTLE = 60             # a turn that ended this recently may be one of a flurry; wait a tick
AUTOPILOT_LOOKBACK = 3 * 3600


def pulse(db: DB, chief: str | None, since: float, now: float) -> dict:
    """What changed among the sessions since a moment: free to compute, no model involved.
    This is what the chief is woken about; the chief itself never polls."""
    def recent(iso):
        a = _age(iso, now)
        return a is not None and a <= now - since
    finished, newest = [], None
    for e in db.query("SELECT session_id, ts FROM events WHERE event='Stop' ORDER BY rowid DESC LIMIT 400"):
        if e["session_id"] == chief or not recent(e["ts"]):
            continue
        if e["session_id"] not in finished:
            finished.append(e["session_id"])
        a = _age(e["ts"], now)
        newest = a if newest is None else min(newest, a)
    night = {r[0] for r in db.query("SELECT r.session_id FROM job_runs r JOIN jobs j ON j.id=r.job_id"
                                    " WHERE j.kind='night' AND r.session_id IS NOT NULL")}
    finished = [s for s in finished if s not in night]      # night work is the morning report's
    waiting = [r[0] for r in db.query("SELECT session_id FROM sessions WHERE status='live' AND activity='waiting'"
                                      " AND session_id IS NOT ?", (chief,))]
    lost = [r["session_id"] for r in db.query(f"SELECT s.session_id, s.ended_at FROM sessions s WHERE s.status='lost'"
                                              f" AND s.ended_at IS NOT NULL AND s.session_id IS NOT ? AND NOT {NOISE_SQL}",
                                              (chief,)) if recent(r["ended_at"])]
    failed = [r["name"] for r in db.query("SELECT j.name FROM job_runs r JOIN jobs j ON j.id=r.job_id"
                                          " WHERE r.status='failed' AND r.ended_at >= ?", (since,))]
    return {"finished": finished, "waiting": waiting, "lost": lost, "failed": failed, "newest_stop_age": newest}


def autopilot(db: DB, tmux, adapters, now=None) -> str | None:
    """Nightdesk watches the sessions all the time (free); it wakes the chief only when
    something changed, no more often than the set gap, within the autopilot hours, while the
    chief is idle and the weekly limit is below the ceiling."""
    now = time.time() if now is None else now
    if get(db, "autopilot") != "1" or not in_window(get(db, "autopilot_start"), get(db, "autopilot_end"), now):
        return None
    chief = board.chief_session(db)
    last = float(get(db, "autopilot_last") or 0)
    if chief is None or now - last < int(get(db, "autopilot_gap")) * 60:
        return None
    c = db.query("SELECT status, activity FROM sessions WHERE session_id=?", (chief,))
    if not c or c[0]["status"] != "live" or c[0]["activity"] != "idle":
        return None                         # busy, at a question, or not at its desk: try again next tick
    u = readings.usage(db, "claude", now)
    week = next((w for w in u["windows"] if w["key"] == "seven_day"), None)
    if week and week["used_pct"] is not None and week["used_pct"] >= float(get(db, "autopilot_ceiling")):
        put(db, "autopilot_note", f"Resting: the weekly limit is at {week['used_pct']:.0f}%.")
        return None
    since = max(last, now - AUTOPILOT_LOOKBACK)
    p = pulse(db, chief, since, now)
    if not (p["finished"] or p["waiting"] or p["lost"] or p["failed"]):
        return None
    if not (p["waiting"] or p["lost"] or p["failed"]) and p["newest_stop_age"] is not None \
            and p["newest_stop_age"] < AUTOPILOT_SETTLE:
        return None
    names = lambda ids: ", ".join(mail.label(db, s) for s in ids[:12]) + (f" and {len(ids) - 12} more" if len(ids) > 12 else "")
    parts = []
    if p["finished"]:
        parts.append("finished a turn: " + names(p["finished"]))
    if p["waiting"]:
        parts.append("waiting on a permission prompt: " + names(p["waiting"]))
    if p["lost"]:
        parts.append("stopped unexpectedly: " + names(p["lost"]))
    if p["failed"]:
        parts.append("routines that failed: " + ", ".join(dict.fromkeys(p["failed"])))
    text = (f"Autopilot. Since {datetime.fromtimestamp(since).strftime('%H:%M')}: " + "; ".join(parts) + ". "
            "Look only at what changed (nd read NAME --turns 2), keep the whiteboard current, and add to Waiting on "
            "you only what really needs the owner. Do not start new work unasked. If nothing needs anything, reply "
            "with one line.")
    put(db, "autopilot_last", now)
    put(db, "autopilot_note", "Last woke the chief at " + datetime.fromtimestamp(now).strftime("%H:%M") + ".")
    mail.send(db, chief, text, sender="board", kind="clock")
    mail.deliver(db, tmux, adapters)
    return text


def _rc_box(db: DB, tmux, adapters, sid: str) -> bool:
    """True when what the session waits on is Claude Code's Remote Control box, not a prompt."""
    from . import control, standing
    if tmux is None or not adapters:
        return False
    row = db.query("SELECT agent FROM sessions WHERE session_id=?", (sid,))
    adapter = adapters.get(row[0]["agent"]) if row else None
    if adapter is None:
        return False
    try:
        _, pane = control.prove(db, tmux, adapter, sid)
        return standing.rc_dialog(tmux.capture(pane.pane_id, 30))
    except Exception:
        return False


def watch_waiting(db: DB, now=None, tmux=None, adapters=None) -> list[int]:
    """While the owner is away or it is night, a session stuck at a permission prompt gets a
    note on the whiteboard, once. Claude Code's Remote Control box also reads as waiting; it is no
    prompt, and Nightdesk closes it itself (`standing.close_rc_dialogs`), so it gets no note."""
    now = time.time() if now is None else now
    if not (get(db, "afk") == "1" or night_on(db, now)):
        return []
    added = []
    for s in db.query("SELECT session_id, activity_at FROM sessions WHERE status='live' AND activity='waiting'"):
        age = _age(s["activity_at"], now)
        if age is None or age < WAIT_NOTE_AFTER:
            continue
        if db.query("SELECT 1 FROM items WHERE kind='note' AND state='open' AND session_id=? AND created_by='board'",
                    (s["session_id"],)):
            continue
        if _rc_box(db, tmux, adapters, s["session_id"]):
            continue
        added.append(board.add(db, "note", f"{mail.label(db, s['session_id'])} is waiting on a permission prompt.",
                               by="board", session_id=s["session_id"],
                               detail="Open its terminal to answer it. It has been waiting since "
                                      + datetime.fromtimestamp(now - age).strftime("%H:%M") + "."))
    return added


def checkpoints(db: DB, data: Path, tmux: tmuxctl.Tmux, adapters: dict, now=None) -> list[str]:
    """At the set context level: ask the session for a handoff note, then compact it. The hook
    hands the note back after the compact."""
    now = time.time() if now is None else now
    pct = int(get(db, "checkpoint_pct") or 0)
    if pct <= 0:
        return []
    acted = []
    folder = data / "handoffs"
    folder.mkdir(exist_ok=True)
    rows = db.query("SELECT s.session_id, s.agent, s.agent_session_id, s.activity, r.ctx_pct, c.state, c.asked_at"
                    " FROM sessions s JOIN readings r ON r.agent=s.agent AND r.agent_session_id=s.agent_session_id"
                    " LEFT JOIN checkpoints c ON c.agent_session_id=s.agent_session_id WHERE s.status='live'")
    for r in rows:
        asid, state = r["agent_session_id"], r["state"]
        handoff = folder / f"{asid}.md"
        if state in (None, "done", "gave_up"):
            if r["ctx_pct"] is None or r["ctx_pct"] < pct or r["activity"] != "idle":
                if state == "done" and r["ctx_pct"] is not None and r["ctx_pct"] < pct - 20:
                    with db as conn:   # compacted well below the mark: ready for the next one
                        conn.execute("DELETE FROM checkpoints WHERE agent_session_id=?", (asid,))
                continue
            if state in ("done", "gave_up"):
                continue
            try:
                control.prove(db, tmux, adapters[r["agent"]], r["session_id"])
            except (Refused, KeyError):
                continue   # not reachable from here (outside Nightdesk)
            mail.send(db, r["session_id"],
                      f"Checkpoint: your context is at {r['ctx_pct']:.0f}%. Write a short handoff note to {handoff}: what "
                      "you are working on, what is done, what is next, and the files that matter. Then stop. Nightdesk will "
                      "compact this conversation, and you will carry on from that note.", sender="board", kind="clock")
            with db as conn:
                conn.execute("INSERT INTO checkpoints(agent_session_id, state, asked_at, updated_at, pct) VALUES (?,?,?,?,?)"
                             " ON CONFLICT(agent_session_id) DO UPDATE SET state='asked', asked_at=excluded.asked_at,"
                             " updated_at=excluded.updated_at, pct=excluded.pct", (asid, "asked", now, now, r["ctx_pct"]))
            acted.append(asid)
        elif state == "asked":
            written = handoff.exists() and handoff.stat().st_mtime >= r["asked_at"]
            if written and r["activity"] == "idle":
                try:
                    _, pane = control.prove(db, tmux, adapters[r["agent"]], r["session_id"])
                    tmux.type_command(pane.pane_id, "/compact Keep only what the handoff note does not already say.")
                except (Refused, KeyError, tmuxctl.TmuxError, ValueError):
                    continue
                with db as conn:
                    conn.execute("UPDATE checkpoints SET state='compacting', updated_at=? WHERE agent_session_id=?", (now, asid))
                acted.append(asid)
            elif now - r["asked_at"] > CHECKPOINT_GIVE_UP:
                with db as conn:
                    conn.execute("UPDATE checkpoints SET state='gave_up', updated_at=? WHERE agent_session_id=?", (now, asid))
        elif state == "compacting" and (r["ctx_pct"] is None or r["ctx_pct"] < pct - 20):
            with db as conn:
                conn.execute("UPDATE checkpoints SET state='done', updated_at=? WHERE agent_session_id=?", (now, asid))
    return acted


def _news():
    from . import news
    return news


def _updates():
    from . import updates
    return updates


def _tiers():
    from . import tiers
    return tiers


def _asks():
    from . import asks
    return asks


def _held():
    from . import held
    return held


def _logins():
    from . import logins
    return logins


def _monitor():
    from . import monitor
    return monitor


def _reviewq():
    from . import reviewq
    return reviewq


def _cleanup():
    from . import cleanup
    return cleanup


def _upkeep():
    from . import upkeep
    return upkeep


def _handoff():
    from . import handoff
    return handoff


def _failover():
    from . import failover
    return failover


def _loops():
    from . import loops
    return loops


def _notify():
    from . import notify          # notify reads the clock's settings; import late to avoid a cycle
    return notify


def tick(db: DB, data: Path, tmux: tmuxctl.Tmux, adapters: dict, settings_: Settings, now=None) -> dict:
    """One pass of the clock. Each part is separate, so one failing never stops the others."""
    now = time.time() if now is None else now
    out = {}
    for name, fn in (("switches", lambda: write_switch_file(db, data)),
                     ("morning", lambda: ensure_morning_report(db)),
                     ("brief", lambda: (_news().ensure_job(db), _news().reap(db))),
                     ("due", lambda: fire_due(db, data, tmux, adapters, settings_, now)),
                     ("commands", lambda: reap_commands(db, now)),
                     ("upkeep", lambda: _upkeep().arm(db, now)),
                     ("worktrees", lambda: _cleanup().post(db, now)),
                     ("archive", lambda: _cleanup().sweep(db, data, now)),
                     ("night", lambda: night_shift(db, data, tmux, adapters, settings_, now)),
                     ("loops", lambda: _loops().run(db, now)),
                     ("monitor", lambda: _monitor().drain(db, data)),
                     ("handoffs", lambda: _handoff().drain(db, data)),
                     ("reviews", lambda: _reviewq().dispatch(db, data, tmux, adapters, settings_, now)),
                     ("failover", lambda: _failover().notice(db, now)),
                     ("asks", lambda: _asks().scan(db, now)),
                     ("updates", lambda: _updates().tick(db, data, tmux, adapters, settings_, now)),
                     ("tiers", lambda: _tiers().apply_pending(db, data, tmux, adapters, settings_, now)),
                     ("logins", lambda: _logins().tick(db, data, tmux, adapters, settings_, now)),
                     ("autopilot", lambda: autopilot(db, tmux, adapters, now)),
                     ("waiting", lambda: watch_waiting(db, now, tmux, adapters)),
                     ("own_window", lambda: board.settle_own_window(db)),
                     ("chase", lambda: board.chase(db, now)),
                     ("held", lambda: _held().scan(db, tmux, adapters, now)),
                     ("checkpoints", lambda: checkpoints(db, data, tmux, adapters, now)),
                     ("notify", lambda: _notify().scan(db, now))):
        try:
            out[name] = fn()
        except Exception as e:
            out[name] = f"error: {e!r}"
    return out
