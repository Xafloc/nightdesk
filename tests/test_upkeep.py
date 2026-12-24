"""Weekly upkeep (docs/UPKEEP.md section 2): the owner's ticks on the card, armed weekly, run by the night shift,
reported as a Done line or a branch for the chief to hand on."""
import json
import os
import re
import shutil
import subprocess
import time
import unittest
from datetime import datetime, timedelta

from starlette.testclient import TestClient

from nightdesk import auth, board, cards, clock, ledger, moves, tmuxctl, upkeep
from nightdesk.config import Settings
from nightdesk.control import Refused
from nightdesk.paths import REPO
from nightdesk.server import create_app
from tests.test_clock import Adapter
from tests.util import TempCase

GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
                          env=GIT_ENV).stdout.strip()


def on(day_index, hour):
    """A time this week on a weekday (0 = Monday) at an hour."""
    now = datetime.now().replace(minute=0, second=0, microsecond=0)
    return (now - timedelta(days=now.weekday() - day_index)).replace(hour=hour).timestamp()


class UpkeepTest(TempCase):
    def setUp(self):
        super().setUp()
        self.proj = self.tmp / "orchard"
        self.proj.mkdir()
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, name, created_at) VALUES (?,?,?)", (str(self.proj), None, ledger.now_iso()))

    def test_routines_are_well_formed_and_never_ask_to_ship(self):
        rs = upkeep.routines()
        self.assertEqual(len({r["id"] for r in rs}), len(rs))
        for r in rs:
            self.assertIn(r["ends"], ("pr", "pr-or-done", "branch"))
            self.assertTrue(r["label"] and r["text"])
            self.assertNotRegex(r["text"].lower(), r"\b(git push|open a pull request|merge|deploy|publish)\b")

    def test_nothing_is_ticked_by_default_and_save_checks_its_input(self):
        self.assertEqual(upkeep.chosen(self.db, str(self.proj)), {"routines": [], "day": "sun"})
        for bad, day in ((["nope"], "sun"), ("dead-code", "sun"), (["dead-code"], "someday")):
            with self.assertRaises(Refused):
                upkeep.save(self.db, self.data, str(self.proj), bad, day)
        with self.assertRaises(Refused):
            upkeep.save(self.db, self.data, str(self.tmp / "unknown"), ["dead-code"], "sun")
        out = upkeep.save(self.db, self.data, str(self.proj), ["docs-current", "dead-code", "dead-code"], "Wednesday")
        self.assertEqual(out, {"cwd": str(self.proj), "routines": ["dead-code", "docs-current"], "day": "wed"})

    def test_drafting_routines_are_offered_only_while_there_is_something_to_draft(self):
        ids = lambda v, t: [c["id"] for c in upkeep.for_card(self.db, str(self.proj), v, t)["choices"]]
        self.assertIn("verify-draft", ids([], None))
        self.assertIn("security-doc", ids([], None))
        self.assertNotIn("verify-draft", ids([".claude/skills/verify/SKILL.md"], True))
        self.assertNotIn("security-doc", ids([], True))
        upkeep.save(self.db, self.data, str(self.proj), ["verify-draft"], "sun")
        self.assertIn("verify-draft", ids(["x"], True))                 # a ticked one stays visible, to untick

    def test_armed_once_a_week_from_noon_on_its_day(self):
        upkeep.save(self.db, self.data, str(self.proj), ["dead-code"], "wed")
        self.assertEqual(upkeep.arm(self.db, on(1, 20)), [])            # Tuesday
        self.assertEqual(upkeep.arm(self.db, on(2, 9)), [])             # Wednesday morning: still last night
        keys = upkeep.arm(self.db, on(2, 13))
        self.assertEqual(len(keys), 1)
        job = self.db.query("SELECT * FROM jobs WHERE system=?", (keys[0],))[0]
        self.assertEqual((job["kind"], job["target"], job["enabled"], job["created_by"]), ("night", str(self.proj), 1, "owner"))
        self.assertIn("Nothing to change:", job["text"])
        self.assertEqual(upkeep.arm(self.db, on(2, 22)), [])            # once a week
        with self.db as conn:
            conn.execute("UPDATE jobs SET enabled=0")                  # it ran
        self.assertEqual(upkeep.arm(self.db, on(2, 13) + 7 * 86400), keys)
        self.assertEqual(self.db.query("SELECT COUNT(*) n, MAX(enabled) e FROM jobs")[0][:], (1, 1))

    def test_a_draft_is_not_armed_once_the_project_has_one(self):
        upkeep.save(self.db, self.data, str(self.proj), ["verify-draft"], "mon")
        f = self.proj / ".claude" / "skills" / "verify" / "SKILL.md"
        f.parent.mkdir(parents=True)
        f.write_text("x")
        self.assertEqual(upkeep.arm(self.db, on(0, 13)), [])

    def test_unticking_takes_a_queued_task_off_the_queue(self):
        upkeep.save(self.db, self.data, str(self.proj), ["dead-code"], "mon")
        key = upkeep.arm(self.db, on(0, 13))[0]
        upkeep.save(self.db, self.data, str(self.proj), [], "mon")
        self.assertEqual(self.db.query("SELECT enabled FROM jobs WHERE system=?", (key,))[0]["enabled"], 0)

    def test_the_card_and_its_text_show_the_choice(self):
        upkeep.save(self.db, self.data, str(self.proj), ["flaky-tests"], "fri")
        c = cards.card(self.db, cwd=str(self.proj))
        self.assertEqual((c["upkeep"]["chosen"], c["upkeep"]["day"]), (["flaky-tests"], "fri"))
        self.assertIn("Weekly upkeep: Fix flaky tests (on fri night).", "\n".join(cards.lines(c)))

    def test_a_moved_project_keeps_its_upkeep(self):
        upkeep.save(self.db, self.data, str(self.proj), ["dead-code"], "mon")
        key = upkeep.arm(self.db, on(0, 13))[0]
        new = self.tmp / "grove"
        self.proj.rename(new)
        moves.move(self.db, self.data, str(self.proj), str(new))
        self.assertEqual(upkeep.chosen(self.db, str(new))["routines"], ["dead-code"])
        job = self.db.query("SELECT target, system FROM jobs")[0]
        self.assertEqual((job["target"], job["system"]), (str(new), upkeep.system_key(str(new), "dead-code")))
        self.assertNotEqual(job["system"], key)

    def test_only_the_page_writes_upkeep(self):
        callers = [f.name for f in (REPO / "nightdesk").rglob("*.py")
                   if f.name != "upkeep.py" and re.search(r"\bupkeep\.save[(,]", f.read_text())]
        self.assertEqual(callers, ["server.py"])
        cli = (REPO / "nightdesk/cli.py").read_text() + (REPO / "nightdesk/mail.py").read_text()
        self.assertNotIn("projects/upkeep", cli)

    def test_the_route_needs_sign_in_and_this_origin(self):
        client = TestClient(create_app(self.db, data=self.data, config=self.config, adapters={},
                                       settings=Settings(launch_roots=(str(self.tmp),)), background=False),
                            base_url="http://localhost")
        body = {"cwd": str(self.proj), "routines": ["dead-code"], "day": "sun"}
        self.assertEqual(client.post("/api/projects/upkeep", json=body, headers={"origin": "http://localhost"}).status_code, 401)
        auth.set_passphrase(self.config, "correct horse battery")
        client.post("/api/login", json={"passphrase": "correct horse battery"}, headers={"origin": "http://localhost"})
        self.assertEqual(client.post("/api/projects/upkeep", json=body, headers={"origin": "http://evil.example"}).status_code, 403)
        r = client.post("/api/projects/upkeep", json=body, headers={"origin": "http://localhost"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(upkeep.chosen(self.db, str(self.proj))["routines"], ["dead-code"])


class UpkeepRunTest(TempCase):
    """The night shift runs upkeep after the owner's own tasks, and its end becomes a Done line."""
    def setUp(self):
        super().setUp()
        self.proj = self.tmp / "orchard"
        self.proj.mkdir()
        git(self.proj, "init", "-q", "-b", "dev")
        git(self.proj, "commit", "-q", "--allow-empty", "-m", "start")
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, name, created_at) VALUES (?,?,?)", (str(self.proj), None, ledger.now_iso()))
        self.settings = Settings(launch_roots=(str(self.tmp),), remote_control=False)
        self.tmux = tmuxctl.Tmux(f"nd-test-{os.getpid()}")
        self.a = Adapter()
        (self.data / "launches").mkdir(exist_ok=True)
        (self.data / "status").mkdir(exist_ok=True)
        (self.data / "status" / "x.json").write_text(json.dumps({
            "v": 1, "read_at": time.time() - 60, "agent": "claude", "agent_session_id": "x",
            "rate_limits": {"seven_day": {"used_percentage": 10, "resets_at": time.time() + 86400}}}))
        from nightdesk import readings
        readings.ingest(self.db, self.data)
        clock.update_settings(self.db, {"night_mode": "on", "night_budget": "50"})

    def tearDown(self):
        self.tmux.kill_server()
        super().tearDown()

    def finish(self, text):
        run = self.db.query("SELECT * FROM job_runs WHERE status='running'")[0]
        with self.db as conn:
            conn.execute("INSERT INTO turns(session_id, uuid, role, ts, text) VALUES (?,?,?,?,?)",
                         (run["session_id"], "t" + str(run["id"]), "assistant", "t", text))
            ledger.set_live(conn, run["session_id"])
            conn.execute("UPDATE sessions SET activity='idle', activity_at=? WHERE session_id=?",
                         ((datetime.now().astimezone() - timedelta(minutes=5)).isoformat(), run["session_id"]))
        return run

    @unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
    def test_owner_tasks_first_then_upkeep_with_a_done_line_or_a_branch(self):
        upkeep.save(self.db, self.data, str(self.proj), ["dead-code", "docs-current"], DAYS_TODAY())
        upkeep.arm(self.db, datetime.now().replace(hour=13).timestamp())
        clock.add_job(self.db, name="Owner task", kind="night", by="owner", target=str(self.proj), text="x",
                      settings_=self.settings)
        go = lambda: clock.night_shift(self.db, self.data, self.tmux, {"claude": self.a}, self.settings)
        self.assertEqual(go(), "Owner task")
        self.finish("Done.")
        first = go()
        self.assertTrue(first.startswith("Upkeep: "), first)
        start = json.loads(clock.get(self.db, "night_start:2"))
        self.assertEqual(start["base"], "dev")
        # the worker found nothing: one Done line in its words
        self.finish("Nothing to change: scanned 14 files.")
        second = go()
        self.assertTrue(second.startswith("Upkeep: "))
        lines = [r["summary"] for r in self.db.query("SELECT summary FROM items WHERE state='done' ORDER BY id")]
        self.assertTrue(any("Nothing to change: scanned 14 files." in s for s in lines), lines)
        # the second one leaves a commit on its night branch: the Done line names the branch
        branch = json.loads(clock.get(self.db, "night_start:3"))["branch"]
        git(self.proj, "checkout", "-q", "-b", branch)
        git(self.proj, "commit", "-q", "--allow-empty", "-m", "docs: fix drift")
        self.finish("Fixed two stale commands in the README.")
        go()
        last = self.db.query("SELECT summary FROM items WHERE state='done' ORDER BY id DESC LIMIT 1")[0]["summary"]
        self.assertIn(f"left 1 commit on {branch} for review", last)


def DAYS_TODAY():
    return upkeep.DAYS[datetime.now().weekday()]
