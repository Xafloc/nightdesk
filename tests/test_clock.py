"""Phase 6: the clock. Times are passed in, so nothing here waits for a real clock."""
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from datetime import datetime, timedelta

from nightdesk import board, clock, control, ledger, mail, readings, standing, tmuxctl
from nightdesk.config import Settings
from nightdesk.db import DB
from nightdesk.paths import REPO
from tests.test_control import FakeAdapter
from tests.util import TempCase


def at(h, m=0, days=0):
    base = datetime.now().replace(hour=h, minute=m, second=0, microsecond=0) + timedelta(days=days)
    return base.timestamp()


class Adapter(FakeAdapter):
    def __init__(self):
        self.calls = []
        self.untrusted = set()

    def folder_trusted(self, cwd):
        return cwd not in self.untrusted

    def launch_argv(self, asid, **kw):
        self.calls.append(kw)
        return ["sleep", "300"]


class ClockTest(TempCase):
    def setUp(self):
        super().setUp()
        self.settings = Settings(launch_roots=(str(self.tmp),), remote_control=False)
        self.tmux = tmuxctl.Tmux(f"nd-test-{os.getpid()}")
        self.a = Adapter()
        (self.data / "launches").mkdir(exist_ok=True)

    def tearDown(self):
        self.tmux.kill_server()
        super().tearDown()

    def test_windows_and_night_switch(self):
        self.assertTrue(clock.in_window("22:00", "07:00", at(23)))
        self.assertTrue(clock.in_window("22:00", "07:00", at(3)))
        self.assertFalse(clock.in_window("22:00", "07:00", at(12)))
        self.assertTrue(clock.in_window("08:00", "20:00", at(12)))
        self.assertFalse(clock.night_on(self.db, at(12)))
        clock.update_settings(self.db, {"night_mode": "on"})
        self.assertTrue(clock.night_on(self.db, at(12)))
        for bad in ({"night_start": "25:00"}, {"night_mode": "sometimes"}, {"night_budget": "120"}, {"nope": "1"}):
            with self.assertRaises(control.Refused):
                clock.update_settings(self.db, bad)

    def test_schedules(self):
        row = {"sched": "daily", "at_time": "07:30", "days": "", "every_min": None, "once_at": None}
        self.assertEqual(clock.next_due(row, at(6)), at(7, 30))
        self.assertEqual(clock.next_due(row, at(8)), at(7, 30, 1))
        sat = next(d for d in range(1, 8) if (datetime.now() + timedelta(days=d)).weekday() == 5)
        row["days"] = "sat"
        self.assertEqual(clock.next_due(row, at(8)), at(7, 30, sat))
        self.assertEqual(clock.next_due({"sched": "every", "every_min": 30}, 1000.0), 2800.0)
        self.assertIsNone(clock.next_due({"sched": "manual"}, 1000.0))
        self.assertEqual(clock.describe({**row, "days": ""}), "every day at 07:30")

    def test_a_job_is_claimed_before_it_fires_so_it_never_fires_twice(self):
        out = self.tmp / "out.txt"
        jid = clock.add_job(self.db, name="Note", kind="command", by="owner", target=f"echo ran | tee -a {out}",
                            sched="every", every_min=60, now=at(10))
        with self.db as conn:
            conn.execute("UPDATE jobs SET next_due=? WHERE id=?", (at(10, 30), jid))
        first = clock.fire_due(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, now=at(11))
        second = clock.fire_due(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, now=at(11))
        self.assertEqual((len(first), second), (1, []))
        for _ in range(50):
            clock.reap_commands(self.db, now=at(11) + 5)
            if self.db.query("SELECT status FROM job_runs")[0][0] != "running":
                break
            time.sleep(0.1)
        o = clock.overview(self.db, now=at(11))
        r = o["routines"][0]
        self.assertEqual((r["health"], r["result"]), ("healthy", "ran"))
        self.assertEqual(out.read_text(), "ran\n")
        self.assertEqual(self.db.query("SELECT next_due FROM jobs WHERE id=?", (jid,))[0][0], at(12))

    def test_health_reads_the_runs(self):
        jid = clock.add_job(self.db, name="Broken", kind="command", by="owner", target="exit 3", sched="manual")
        rid = clock.fire(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, clock.get_job(self.db, jid))
        for _ in range(50):
            clock.reap_commands(self.db)
            if self.db.query("SELECT status FROM job_runs WHERE id=?", (rid,))[0][0] != "running":
                break
            time.sleep(0.1)
        o = clock.overview(self.db)
        self.assertEqual((o["routines"][0]["health"], o["healthy"], o["bad"]), ("failed", 0, ["Broken"]))
        late = clock.add_job(self.db, name="Late one", kind="command", by="owner", target="true", sched="every",
                             every_min=60)
        with self.db as conn:
            conn.execute("UPDATE jobs SET next_due=? WHERE id=?", (time.time() - 3 * 3600, late))
        self.assertIn("Late one", clock.overview(self.db)["bad"])

    def test_who_may_schedule_what(self):
        with self.assertRaises(control.Refused):
            clock.add_job(self.db, name="x", kind="command", by="some-session", target="rm -rf ~", sched="manual")
        for kw in (dict(kind="launch", target="/etc", text="hi"), dict(kind="night", target=str(self.tmp), text=""),
                   dict(kind="desk", target="Chief", text=""), dict(kind="command", target="true", sched="daily", at_time="7am"),
                   dict(kind="command", target="true", sched="every", every_min=1),
                   dict(kind="command", target="true", sched="once", once_at=time.time() - 5)):
            with self.assertRaises(control.Refused):
                clock.add_job(self.db, name="x", by="owner", settings_=self.settings, **kw)

    def test_night_rules_and_skipping(self):
        clock.add_job(self.db, name="Day only", kind="command", by="owner", target="true", sched="every", every_min=60,
                      now=at(10))
        with self.db as conn:
            conn.execute("UPDATE jobs SET next_due=?", (at(22, 30),))
        clock.update_settings(self.db, {"night_mode": "on"})
        clock.fire_due(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, now=at(23))
        self.assertEqual(self.db.query("SELECT status FROM job_runs")[0][0], "skipped")

    def reading(self, used, age=60):
        (self.data / "status" / "x.json").write_text(json.dumps({
            "v": 1, "read_at": time.time() - age, "agent": "claude", "agent_session_id": "x",
            "rate_limits": {"seven_day": {"used_percentage": used, "resets_at": time.time() + 86400}}}))
        readings.ingest(self.db, self.data)

    @unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
    def test_night_shift_budget_blocks_and_one_at_a_time(self):
        clock.update_settings(self.db, {"night_mode": "on", "night_budget": "10"})
        a = clock.add_job(self.db, name="Fix links", kind="night", by="owner", target=str(self.tmp), text="Fix the links.",
                          settings_=self.settings)
        b = clock.add_job(self.db, name="Tidy", kind="night", by="owner", target=str(self.tmp), text="Tidy up.",
                          settings_=self.settings)
        why = clock.night_shift(self.db, self.data, self.tmux, {"claude": self.a}, self.settings)
        self.assertIn("never guesses", why)                                       # no reading: nothing starts
        self.assertEqual(self.a.calls, [])
        self.reading(40)
        self.assertEqual(clock.night_shift(self.db, self.data, self.tmux, {"claude": self.a}, self.settings), "Fix links")
        kw = self.a.calls[-1]
        self.assertIn("Bash(git push *)", kw["disallowed"])
        self.assertTrue(kw["prompt"].startswith("[Nightdesk night shift]") and kw["prompt"].endswith("Fix the links."))
        self.assertIsNone(clock.night_shift(self.db, self.data, self.tmux, {"claude": self.a}, self.settings))  # one at a time
        self.assertEqual(len(self.a.calls), 1)
        run = self.db.query("SELECT * FROM job_runs WHERE job_id=?", (a,))[0]
        with self.db as conn:   # the worker replied and has been idle a while
            conn.execute("INSERT INTO turns(session_id, uuid, role, ts, text) VALUES (?,?,?,?,?)",
                         (run["session_id"], "t1", "assistant", "t", "Fixed 4 links. Nothing left."))
            ledger.set_live(conn, run["session_id"])
            conn.execute("UPDATE sessions SET activity='idle', activity_at=? WHERE session_id=?",
                         ((datetime.now().astimezone() - timedelta(minutes=5)).isoformat(), run["session_id"]))
        self.reading(55)                                                           # 15 points used tonight > 10 budget
        why = clock.night_shift(self.db, self.data, self.tmux, {"claude": self.a}, self.settings)
        self.assertIn("budget", why)
        rep = clock.night_report(self.db)
        self.assertEqual([(r["name"], r["status"]) for r in rep["runs"]], [("Fix links", "ok")])
        self.assertEqual(rep["still_queued"], ["Tidy"])
        self.assertIn("Fixed 4 links", rep["runs"][0]["result"])

    @unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
    def test_an_untrusted_folder_waits_and_a_stuck_start_is_set_aside(self):
        clock.update_settings(self.db, {"night_mode": "on"})
        self.reading(10)
        other = self.tmp / "other"
        other.mkdir()
        clock.add_job(self.db, name="New repo", kind="night", by="owner", target=str(other), text="x", settings_=self.settings)
        clock.add_job(self.db, name="Old repo", kind="night", by="owner", target=str(self.tmp), text="y", settings_=self.settings)
        self.a.untrusted.add(str(other))
        self.assertEqual(clock.night_shift(self.db, self.data, self.tmux, {"claude": self.a}, self.settings), "Old repo")
        self.assertIn("trust", clock.get(self.db, "night_note"))
        self.assertIn("New repo", clock.night_report(self.db)["still_queued"])
        run = self.db.query("SELECT * FROM job_runs")[0]                      # Old repo never reported in
        later = run["started_at"] + clock.NIGHT_START_GIVE_UP + 5
        clock.night_shift(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, now=later)
        r = self.db.query("SELECT status, result FROM job_runs WHERE id=?", (run["id"],))[0]
        self.assertEqual(r["status"], "failed")
        self.assertIn("before it started", r["result"])

    def test_night_push_follows_the_workspace(self):
        from nightdesk import workspaces
        w = workspaces.create(self.db, "Mine")["id"]
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s", cwd=str(self.tmp), turns=1)
        workspaces.assign_project(self.db, self.data, str(self.tmp), w)
        block, push = clock._night_rules(self.db, str(self.tmp))
        self.assertIn("Bash(git push *)", block)
        workspaces.update(self.db, w, allow_push=True)
        block, push = clock._night_rules(self.db, str(self.tmp))
        self.assertNotIn("Bash(git push *)", block)
        self.assertIn("never to the default branch", push)

    def test_desk_call_and_morning_report(self):
        clock.ensure_morning_report(self.db)
        clock.ensure_morning_report(self.db)
        jobs = self.db.query("SELECT * FROM jobs WHERE system='morning'")
        self.assertEqual((len(jobs), jobs[0]["at_time"], jobs[0]["night_ok"]), (1, "07:00", 1))
        clock.update_settings(self.db, {"night_end": "06:30"})
        clock.ensure_morning_report(self.db)
        self.assertEqual(self.db.query("SELECT at_time FROM jobs WHERE system='morning'")[0][0], "06:30")
        with self.assertRaises(control.Refused):
            clock.remove_job(self.db, jobs[0]["id"])
        rid = clock.fire(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, jobs[0])
        self.assertIn("no desk called Chief", self.db.query("SELECT result FROM job_runs WHERE id=?", (rid,))[0][0])
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "claude", "chief-1", turns=1)
        standing.add(self.db, "claude", "chief-1", "Chief", str(self.tmp), role="chief")
        rid = clock.fire(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, jobs[0])
        self.assertEqual(self.db.query("SELECT status FROM job_runs WHERE id=?", (rid,))[0][0], "ok")
        m = self.db.query("SELECT * FROM messages ORDER BY id DESC LIMIT 1")[0]
        self.assertTrue(mail.framed(self.db, m).startswith("[Nightdesk clock]\nGood morning."))

    def test_autopilot_wakes_the_chief_for_changes_with_a_gap(self):
        with self.db as conn:
            chief, _ = ledger.ensure_session(conn, "claude", "chief-1", turns=1)
            other, _ = ledger.ensure_session(conn, "claude", "site", name="Website", name_source="user", turns=1)
            conn.execute("UPDATE sessions SET activity='idle' WHERE session_id=?", (chief,))
        standing.add(self.db, "claude", "chief-1", "Chief", str(self.tmp), role="chief")
        noon = at(12)
        stop = lambda t, eid: self.db.conn.execute(
            "INSERT INTO events(event_id, session_id, agent, event, ts, ingested_at) VALUES (?, ?, 'claude', 'Stop', ?, 't')",
            (eid, other, datetime.fromtimestamp(t).astimezone().isoformat()))
        self.assertIsNone(clock.autopilot(self.db, self.tmux, {}, noon))            # off
        clock.update_settings(self.db, {"autopilot": "1"})
        self.assertIsNone(clock.autopilot(self.db, self.tmux, {}, noon))            # nothing changed
        with self.db:
            stop(noon - 20, "e0")
        self.assertIsNone(clock.autopilot(self.db, self.tmux, {}, noon))            # settling: may be a flurry
        text = clock.autopilot(self.db, self.tmux, {}, noon + 60)
        self.assertIn("Website", text)
        with self.db:
            stop(noon + 300, "e1")
        self.assertIsNone(clock.autopilot(self.db, self.tmux, {}, noon + 600))      # within the gap
        self.assertIn("Website", clock.autopilot(self.db, self.tmux, {}, noon + 60 + 20 * 60))
        with self.db as conn:
            stop(at(14) - 300, "e3")
            conn.execute("UPDATE sessions SET activity='working' WHERE session_id=?", (chief,))
        self.assertIsNone(clock.autopilot(self.db, self.tmux, {}, at(14)))          # chief busy: next tick
        with self.db as conn:
            conn.execute("UPDATE sessions SET activity='idle' WHERE session_id=?", (chief,))
        self.assertIsNotNone(clock.autopilot(self.db, self.tmux, {}, at(14)))
        with self.db:
            stop(at(23) - 300, "e2")
        self.assertIsNone(clock.autopilot(self.db, self.tmux, {}, at(23)))          # outside the hours

    def test_autopilot_settings_are_checked(self):
        for bad in ({"autopilot_gap": "2"}, {"autopilot_gap": "x"}, {"autopilot_ceiling": "101"}):
            with self.assertRaises(clock.Refused):
                clock.update_settings(self.db, bad)
        self.assertEqual(clock.update_settings(self.db, {"autopilot_gap": "15"})["autopilot_gap"], "15")

    def test_waiting_sessions_get_a_note_once_when_away(self):
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "claude", "site", name="Website", name_source="user", turns=1)
            conn.execute("UPDATE sessions SET activity='waiting', activity_at=? WHERE session_id=?",
                         ((datetime.now().astimezone() - timedelta(minutes=10)).isoformat(), sid))
        clock.update_settings(self.db, {"night_mode": "off"})
        self.assertEqual(clock.watch_waiting(self.db), [])                          # owner is here
        clock.update_settings(self.db, {"afk": "1"})
        self.assertEqual(len(clock.watch_waiting(self.db)), 1)
        self.assertEqual(clock.watch_waiting(self.db), [])                          # once
        self.assertEqual(board.waiting_count(self.db), 0)                           # a note, not a decision

    def test_switch_file_and_the_hook_say_it_once(self):
        def hook(event="UserPromptSubmit", source=None):
            env = {k: v for k, v in os.environ.items() if not k.startswith(("NIGHTDESK_LAUNCH", "NIGHTDESK_SESSION", "TMUX"))}
            env["NIGHTDESK_DATA"] = str(self.data)
            payload = {"session_id": "abc-1", "hook_event_name": event}
            if source:
                payload["source"] = source
            p = subprocess.run([sys.executable, "-I", str(REPO / "hooks" / "nightdesk_hook.py")], input=json.dumps(payload),
                               capture_output=True, text=True, env=env, timeout=10)
            return json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""
        clock.update_settings(self.db, {"night_mode": "off"})
        clock.write_switch_file(self.db, self.data)
        self.assertEqual(hook(), "")
        clock.update_settings(self.db, {"afk": "1"})
        clock.write_switch_file(self.db, self.data)
        self.assertIn("away from the computer", hook())
        self.assertEqual(hook(), "")                                               # once per change
        clock.update_settings(self.db, {"afk": "0"})
        clock.write_switch_file(self.db, self.data)
        self.assertIn("the owner is back", hook())
        (self.data / "handoffs").mkdir(exist_ok=True)
        (self.data / "handoffs" / "abc-1.md").write_text("next: tests")
        self.assertIn("handoff note", hook("SessionStart", "compact"))
        start = hook("SessionStart", "startup")                                    # every session learns the board
        self.assertIn("put it on their whiteboard", start)
        self.assertIn(" board ask ", start)
        self.assertNotIn("whiteboard", hook())                                     # at its start, not every prompt


if __name__ == "__main__":
    unittest.main()
