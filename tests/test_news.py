"""The morning brief: a web-only print-mode run whose answer Nightdesk posts as a note."""
import json
import sys
import time
from unittest import mock

from nightdesk import board, clock, news, notify
from nightdesk.adapters.claude import Adapter
from nightdesk.control import Refused
from tests.util import TempCase

ANSWER = ("TLDR: A new coding agent shipped.\n\n## AI coding agents\n- **Agent X 2.0**: faster. [Blog](https://example.com/x)\n\n"
          "## Anthropic\n- Nothing notable.")


class FakeAdapter:
    quick_answer = Adapter.quick_answer

    def __init__(self, answer=ANSWER):
        self.answer, self.seen = answer, []

    def news_argv(self, model="sonnet", effort=None):
        out = json.dumps({"subtype": "success", "is_error": False, "result": self.answer})
        self.seen.append(model)
        return [sys.executable, "-c", f"import sys; sys.stdin.read(); print({out!r})"]


class NewsTest(TempCase):
    def setUp(self):
        super().setUp()
        news.ensure_job(self.db)

    def test_the_real_argv_may_only_use_the_web(self):
        argv = Adapter().news_argv("sonnet")
        self.assertEqual(argv[argv.index("--tools") + 1], "WebSearch,WebFetch")
        self.assertEqual(argv[argv.index("--allowedTools") + 1], "WebSearch,WebFetch")
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
        self.assertIn("--no-session-persistence", argv)

    def test_one_system_routine_on_weekdays(self):
        news.ensure_job(self.db)
        rows = self.db.query("SELECT * FROM jobs WHERE system='news'")
        self.assertEqual(len(rows), 1)
        self.assertEqual(clock.describe(rows[0]), "weekdays at 07:30")
        with self.assertRaises(Refused):
            clock.remove_job(self.db, rows[0]["id"])

    def test_a_run_posts_a_note_and_replaces_yesterdays(self):
        a = FakeAdapter()
        j = news.job(self.db)
        rid = news.fire(self.db, self.data, {"claude": a}, j, time.time(), wait=True)
        run = self.db.query("SELECT * FROM job_runs WHERE id=?", (rid,))[0]
        self.assertEqual(run["status"], "ok")
        notes = self.db.query("SELECT * FROM items WHERE kind='note' AND state='open'")
        self.assertEqual(notes[0]["summary"], "Morning brief: A new coding agent shipped.")
        self.assertIn("## AI coding agents", notes[0]["detail"])
        self.assertEqual(board.waiting_count(self.db), 0)                    # a note, not a decision
        news.fire(self.db, self.data, {"claude": a}, j, time.time(), wait=True)
        self.assertEqual(len(self.db.query("SELECT 1 FROM items WHERE kind='note' AND state='open'")), 1)
        self.assertEqual(clock.health(j, run)[0], "healthy")

    def test_a_failed_answer_is_recorded_not_posted(self):
        a = FakeAdapter(answer="")
        rid = news.fire(self.db, self.data, {"claude": a}, news.job(self.db), time.time(), wait=True)
        self.assertEqual(self.db.query("SELECT status FROM job_runs WHERE id=?", (rid,))[0][0], "failed")
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM items")[0][0], 0)

    def test_settings_are_checked(self):
        news.update(self.db, topics_="Agents\n\n  Healthcare billing  \n", model_="haiku", at_time="06:45", days="mon,wed")
        v = news.view(self.db)
        self.assertEqual(v["topics"], ["Agents", "Healthcare billing"])
        self.assertEqual((v["model"], v["at_time"], v["days"]), ("haiku", "06:45", "mon,wed"))
        for bad in ({"topics_": ""}, {"topics_": ["x"] * 9}, {"model_": "gpt"}, {"at_time": "7"}, {"days": "funday"}, {"days": ""}):
            with self.assertRaises(Refused, msg=bad):
                news.update(self.db, **bad)
        a = FakeAdapter()
        news.fire(self.db, self.data, {"claude": a}, news.job(self.db), time.time(), wait=True)
        self.assertEqual(a.seen, ["haiku"])

    def test_lookback_covers_the_weekend(self):
        j = news.job(self.db)
        now = time.time()
        self.assertEqual(news.lookback_hours(self.db, now), 24)
        clock._start_run(self.db, j["id"], "ok", "x", now=now - 72 * 3600)
        self.assertEqual(news.lookback_hours(self.db, now), 72)

    def test_a_restart_mid_run_is_recorded_and_the_command_reaper_leaves_it_alone(self):
        j = news.job(self.db)
        rid = clock._start_run(self.db, j["id"])
        clock.reap_commands(self.db)
        self.assertEqual(self.db.query("SELECT status FROM job_runs WHERE id=?", (rid,))[0][0], "running")
        news.reap(self.db)
        self.assertEqual(self.db.query("SELECT status FROM job_runs WHERE id=?", (rid,))[0][0], "failed")

    def test_the_notification_is_titled_morning_brief(self):
        ch = mock.MagicMock(); ch.configured.return_value = True; ch.send.return_value = (1, ""); ch.name = "fake"
        with mock.patch.object(notify, "CHANNELS", [ch]):
            notify.scan(self.db, time.time())
            news.post(self.db, ANSWER)
            clock.update_settings(self.db, {"quiet": "0"})
            notify.scan(self.db, time.time())
        self.assertEqual(ch.send.call_args[0][1:3], ("Morning brief", "A new coding agent shipped."))
