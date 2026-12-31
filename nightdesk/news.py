"""The morning brief: a short TL;DR of news on the owner's topics, on the whiteboard as a
sticky note (which also sends a notification).

It is one `claude -p` run that may only search and read the web. It is not a session: it runs
no commands, touches no files, cannot stop at a question, and saves no transcript. Nightdesk
posts its answer; yesterday's brief is withdrawn when today's arrives. It is a system routine
(`jobs.system = 'news'`), so it shows on the routines panel with its health."""
from __future__ import annotations

import json
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from . import board, ledger, tmuxctl
from .control import Refused
from .db import DB

SYSTEM = "news"
BY = "news"
DEFAULT_TOPICS = ["AI coding agents: new tools, releases and how people use them",
                  "Anthropic and Claude: model releases, product and policy news"]
MODELS = ("haiku", "sonnet", "opus")
NO_TIER_MODEL = "sonnet"     # what the brief runs on when nothing is picked and its role tier is Default
MAX_TOPICS, MAX_TOPIC = 8, 160
TIMEOUT = 10 * 60
_running: set[int] = set()          # run ids with a live thread in this process
_lock = threading.Lock()


def _kv(db: DB, key: str, default: str = "") -> str:
    r = db.query("SELECT value FROM kv WHERE key=?", (key,))
    return r[0][0] if r and r[0][0] is not None else default


def _put(db: DB, key: str, value: str) -> None:
    with db as conn:
        conn.execute("INSERT INTO kv(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def topics(db: DB) -> list[str]:
    try:
        t = json.loads(_kv(db, "news_topics", "null"))
    except ValueError:
        t = None
    return t if isinstance(t, list) and t else list(DEFAULT_TOPICS)


def model(db: DB) -> str:
    """The owner's pick in Admin always; else the morning brief's role tier (tiers.py); else sonnet."""
    return model_and_effort(db)[0]


def model_and_effort(db: DB, adapter=None) -> tuple[str, str | None]:
    m = _kv(db, "news_model", "")
    if m in MODELS:
        return m, None                      # picked in Admin: the owner's choice, never a role's
    from . import tiers
    r_model, r_effort = tiers.role_opts("news", adapter=adapter, db=db)   # an unlisted model falls back to sonnet
    return (r_model, r_effort) if r_model else (NO_TIER_MODEL, None)


def job(db: DB):
    r = db.query("SELECT * FROM jobs WHERE system=?", (SYSTEM,))
    return r[0] if r else None


def ensure_job(db: DB) -> None:
    """Weekdays at 07:30 unless the owner changed it. Created once; never re-enabled behind the owner's back."""
    if job(db) is not None:
        return
    from .clock import next_due
    row = {"sched": "daily", "at_time": "07:30", "days": "mon,tue,wed,thu,fri", "every_min": None, "once_at": None}
    with db as conn:
        conn.execute("INSERT INTO jobs(name, kind, target, text, model, sched, at_time, days, night_ok, next_due, system,"
                     " created_by, created_at) VALUES ('Morning brief','command',NULL,NULL,NULL,'daily',?,?,0,?,?,'owner',?)",
                     (row["at_time"], row["days"], next_due(row, time.time()), SYSTEM, ledger.now_iso()))


def update(db: DB, *, topics_=None, at_time=None, days=None, model_=None) -> dict:
    from .clock import DAYS, HM, next_due
    j = job(db)
    if j is None:
        raise Refused("The morning brief routine is missing; restart Nightdesk.")
    if topics_ is not None:
        if isinstance(topics_, str):
            topics_ = topics_.splitlines()
        t = [" ".join(str(x).split()) for x in topics_ if str(x).strip()]
        if not t:
            raise Refused("Give the brief at least one topic.")
        if len(t) > MAX_TOPICS or any(len(x) > MAX_TOPIC for x in t):
            raise Refused(f"Up to {MAX_TOPICS} topics, each under {MAX_TOPIC} characters.")
        _put(db, "news_topics", json.dumps(t))
    if model_ == "tier":                    # back to the brief's tier in Admin, Models: the pick is dropped
        with db as conn:
            conn.execute("DELETE FROM kv WHERE key='news_model'")
    elif model_ is not None:
        if model_ not in MODELS:
            raise Refused("The model is haiku, sonnet or opus.")
        _put(db, "news_model", model_)
    if at_time is not None or days is not None:
        at = j["at_time"] if at_time is None else str(at_time).strip()
        d = j["days"] if days is None else ",".join(x for x in str(days).lower().replace(" ", "").split(",") if x)
        if not HM.match(at or ""):
            raise Refused("Write the time as HH:MM.")
        if not d or any(x not in DAYS for x in d.split(",")):
            raise Refused("Pick at least one day.")
        row = dict(j, at_time=at, days=d)
        with db as conn:
            conn.execute("UPDATE jobs SET at_time=?, days=?, next_due=? WHERE id=?",
                         (at, d, next_due(row, time.time()) if j["enabled"] else j["next_due"], j["id"]))
    return view(db)


def view(db: DB) -> dict:
    j = job(db)
    last = db.query("SELECT * FROM job_runs WHERE job_id=? ORDER BY id DESC LIMIT 1", (j["id"],)) if j else []
    return {"topics": topics(db), "model": model(db), "models": list(MODELS), "picked": _kv(db, "news_model", "") in MODELS, "job_id": j["id"] if j else None,
            "at_time": j["at_time"] if j else None, "days": (j["days"] or "") if j else "", "enabled": bool(j["enabled"]) if j else False,
            "last": {"status": last[0]["status"], "result": last[0]["result"], "at": last[0]["started_at"]} if last else None}


def lookback_hours(db: DB, now: float) -> int:
    j = job(db)
    r = db.query("SELECT MAX(started_at) FROM job_runs WHERE job_id=? AND status='ok'", (j["id"],)) if j else [[None]]
    last = r[0][0]
    hours = (now - last) / 3600 if last else 24
    return int(min(96, max(24, round(hours))))


def prompt(ts: list[str], hours: int, today: str) -> str:
    lines = "\n".join(f"- {t}" for t in ts)
    return (f"Today is {today}. Write the owner's morning brief: the news from the last {hours} hours on these topics.\n\n"
            f"{lines}\n\n"
            "Search the web for each topic. Keep only what is new in that window and would matter to someone who works "
            "in the field; skip rumours, listicles and anything older. Fewer, better items beat many.\n\n"
            "Reply in exactly this shape, in Markdown, and nothing else:\n"
            "TLDR: <the single most important thing today, one line under 160 characters>\n\n"
            "## <topic, shortened>\n"
            "- **<headline>**: <one sentence on why it matters>. [<source>](<url>)\n\n"
            "One section per topic, at most four items each. If a topic had nothing worth reading, write one bullet: "
            "\"Nothing notable.\" Every item must have a link you actually opened or saw in search results.")


def parse(text: str) -> tuple[str, str]:
    """(one-line summary, markdown detail)."""
    lines = (text or "").strip().splitlines()
    tldr, rest = None, []
    for l in lines:
        if tldr is None and l.strip().upper().startswith("TLDR:"):
            tldr = l.strip()[5:].strip()
        else:
            rest.append(l)
    detail = "\n".join(rest).strip()
    if not tldr:
        tldr = "today's news on your topics"
    return tldr[: board.MAX_SUMMARY - 20], detail or (text or "").strip()


def post(db: DB, text: str) -> int:
    tldr, detail = parse(text)
    for r in db.query("SELECT id FROM items WHERE kind='note' AND created_by=? AND state='open'", (BY,)):
        board.withdraw(db, r["id"], BY)            # yesterday's brief makes way
    return board.add(db, "note", "Morning brief: " + tldr, by=BY, detail=detail)


def _run(db: DB, data: Path, adapter, rid: int, argv: list[str], text: str) -> None:
    from .clock import _end_run
    try:
        folder = data / "news"
        folder.mkdir(parents=True, exist_ok=True)
        p = subprocess.run(argv, input=text, capture_output=True, text=True, cwd=folder,
                           env=tmuxctl.clean_env(), timeout=TIMEOUT)
        answer, problem = adapter.quick_answer(p.stdout)
        if answer is None or not answer.strip():
            _end_run(db, rid, "failed", problem or (p.stderr.strip()[:300] or "No answer."))
            return
        item = post(db, answer)
        _end_run(db, rid, "ok", f"Posted as item {item}: " + parse(answer)[0])
    except subprocess.TimeoutExpired:
        _end_run(db, rid, "failed", f"No answer within {TIMEOUT // 60} minutes.")
    except Exception as e:                          # never take the clock down
        _end_run(db, rid, "failed", f"{type(e).__name__}: {e}")
    finally:
        with _lock:
            _running.discard(rid)


def fire(db: DB, data: Path, adapters: dict, job_row, now: float, *, wait: bool = False) -> int:
    from .clock import _start_run
    if any(_running):
        return _start_run(db, job_row["id"], "skipped", "A brief is already being written.", now=now)
    adapter = adapters.get("claude")
    if adapter is None:
        return _start_run(db, job_row["id"], "failed", "Claude Code is not set up here.", now=now)
    m, e = model_and_effort(db, adapter)        # before the run is marked running: nothing here may leave it stuck
    argv = adapter.news_argv(m, e)
    rid = _start_run(db, job_row["id"], now=now)
    with _lock:
        _running.add(rid)
    args = (db, data, adapter, rid, argv,
            prompt(topics(db), lookback_hours(db, now), datetime.fromtimestamp(now).strftime("%A %d %B %Y")))
    if wait:
        _run(*args)
    else:
        threading.Thread(target=_run, args=args, name=f"news-{rid}", daemon=True).start()
    return rid


def reap(db: DB) -> None:
    """A run left 'running' with no thread in this process was cut off by a restart."""
    from .clock import _end_run
    j = job(db)
    if j is None:
        return
    for r in db.query("SELECT id FROM job_runs WHERE job_id=? AND status='running'", (j["id"],)):
        with _lock:
            alive = r["id"] in _running
        if not alive:
            _end_run(db, r["id"], "failed", "Nightdesk restarted while the brief was being written.")
