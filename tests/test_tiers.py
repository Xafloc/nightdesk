"""Model tiers and roles (#187): config.toml's tables, a launch by tier, and the same model and effort on resume."""
import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

from nightdesk import config, control, ledger, procs, queries, tiers, tmuxctl
from nightdesk.config import Settings
from tests.test_control import FakeAdapter
from tests.util import TempCase


class TableTest(unittest.TestCase):
    def test_defaults_and_one_line_changes(self):
        d = tiers.load({})
        self.assertEqual(d["provider"], "claude")
        self.assertEqual(tiers.resolve(d, "claude", "light"), ("haiku", None))
        self.assertEqual(tiers.resolve(d, "claude", "normal"), ("sonnet", "medium"))
        self.assertEqual(tiers.resolve(d, "claude", "premium"), ("opus", "max"))
        self.assertEqual(tiers.resolve(d, "claude", "default"), (None, None))
        self.assertEqual(tiers.role_tier(d, "night"), "normal")
        self.assertEqual(tiers.role_tier(d, "quick"), "light")
        self.assertEqual(tiers.role_tier(d, "project"), "default")                # as before tiers
        self.assertEqual(tiers.review_provider(d), "grok")
        d = tiers.load({"tiers": {"provider": "grok", "claude": {"normal": "opus high"}},
                        "roles": {"night": "hard", "review2": "hard"}})
        self.assertEqual(tiers.resolve(d, "claude", "normal"), ("opus", "high"))  # one line changed
        self.assertEqual(tiers.resolve(d, "claude", "light"), ("haiku", None))   # the rest kept
        self.assertEqual((d["provider"], tiers.role_tier(d, "night"), tiers.review_provider(d)), ("grok", "hard", "grok"))

    def test_lines_it_cannot_use_say_why(self):
        for data, words in [({"tiers": {"claude": {"huge": "opus"}}}, "the tiers are"),
                            ({"tiers": {"claude": {"light": "a b c"}}}, "a model, then"),
                            ({"tiers": {"claude": {"light": 3}}}, "is text"),
                            ({"tiers": {"provider": "nobody"}}, "no tier table"),
                            ({"tiers": "claude"}, "should be a section"),              # not a table: no crash
                            ({"tiers": {"claude": "haiku"}}, "should list tiers"),
                            ({"roles": "normal"}, "should be a section"),
                            ({"roles": {"janitor": "light"}}, "no role called"),
                            ({"roles": {"night": "grok hard"}}, "names a tier only"),
                            ({"roles": {"review2": "claude hard"}}, "Grok until the review settings"),
                            ({"roles": {"night": "extreme"}}, "A tier is")]:
            with self.assertRaises(tiers.TierError) as cm:
                tiers.load(data)
            self.assertIn(words, str(cm.exception))

    def test_a_bad_config_keeps_the_defaults_and_says_so(self):
        for text in ('[tiers.claude]\nlight = "a b c"\n', 'roles = "normal"\n', 'tiers = "claude"\n'):
            with tempfile.TemporaryDirectory() as d:
                (Path(d) / "config.toml").write_text(text)
                s = config.load(Path(d))
            self.assertIn("default tiers are used", s.tiers_error)
            self.assertEqual(tiers.resolve(s.tiers, "claude", "light"), ("haiku", None))

    def test_the_owners_own_choice_wins_and_a_tier_fills_only_the_unnamed_half(self):
        d = tiers.load({})
        opts = lambda **kw: tiers.launch_opts(d, "claude", **{"tier": None, "model": None, "effort": None,
                                                                "role": None, **kw})
        self.assertEqual(opts(role="night"), ("normal", "sonnet", "medium"))
        self.assertEqual(opts(role="night", model="opus"), (None, "opus", None))        # a night job's --model
        self.assertEqual(opts(role="night", effort="low"), (None, None, "low"))         # its --effort alone
        self.assertEqual(opts(tier="hard", effort="max"), ("hard", "opus", "max"))      # keeps Hard's model
        self.assertEqual(opts(tier="hard", model="sonnet"), ("hard", "sonnet", "high"))
        self.assertEqual(opts(tier="default", role="night"), (None, None, None))       # Default is no flag
        self.assertEqual(opts(model="sonnet", effort="medium"), ("normal", "sonnet", "medium"))   # Queue, Timer
        self.assertEqual(opts(role="project"), (None, None, None))

    def test_the_brief_keeps_the_model_picked_in_admin_and_a_broken_config_never_sticks(self):
        from nightdesk import news
        from nightdesk.db import DB
        with tempfile.TemporaryDirectory() as d:
            db = DB(Path(d) / "x.sqlite")
            with db as conn:
                conn.execute("INSERT INTO kv(key, value) VALUES ('news_model', 'opus')")
            self.assertEqual(news.model_and_effort(db), ("opus", None))               # Admin's pick wins
            os.environ["NIGHTDESK_CONFIG"], old = d, os.environ.get("NIGHTDESK_CONFIG")
            try:
                (Path(d) / "config.toml").write_text("not [valid toml")
                with db as conn:
                    conn.execute("DELETE FROM kv WHERE key='news_model'")
                self.assertEqual(news.model_and_effort(db), ("sonnet", None))         # unreadable: no raise
                (Path(d) / "config.toml").write_text('[tiers.claude]\nlight = "claude-haiku-5-5 low"\n')
                self.assertEqual(news.model_and_effort(db), ("claude-haiku-5-5", "low"))   # a full id, its effort
            finally:
                if old is None:
                    os.environ.pop("NIGHTDESK_CONFIG")
                else:
                    os.environ["NIGHTDESK_CONFIG"] = old


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class LaunchByTierTest(TempCase):
    def setUp(self):
        super().setUp()
        (self.data / "launches").mkdir()
        self.tmux = tmuxctl.Tmux(f"nd-tier-{os.getpid()}")
        self.a = FakeAdapter()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.settings = Settings(launch_roots=(str(self.tmp),), remote_control=False,
                                 tiers=tiers.load({"tiers": {"claude": {"normal": "sonnet high"}}}))
        from unittest import mock                    # the stand-in pane draws no input box: read it as empty
        p = mock.patch.object(tmuxctl, "input_is_empty", lambda styled: True)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        self.tmux.kill_server()
        super().tearDown()

    def launch(self, **kw):
        kw.setdefault("cwd", str(self.work))
        kw.setdefault("name", "demo")
        return control.launch(self.db, self.data, self.tmux, self.a, self.settings, **kw)

    def ended(self, sid):
        self.tmux.kill_server()
        with self.db as conn:
            ledger.set_ended(conn, sid, "ended", "test", "t")

    def test_a_tier_starts_its_model_and_resume_keeps_it(self):
        res = self.launch(tier="normal")
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), ("sonnet", "high"))   # an alias Claude takes
        self.assertEqual({k: v for k, v in tiers.of(self.db, res["session_id"]).items() if k not in ("seen", "dropped")},
                         {"tier": "normal", "model": "sonnet", "effort": "high"})
        row = next(r for r in queries.sessions(self.db)["sessions"] if r["session_id"] == res["session_id"]) \
            if isinstance(queries.sessions(self.db), dict) else queries.sessions(self.db)[0]
        self.assertEqual(row["tier"], "normal")                                   # shown on its card
        with self.db as conn:                                                     # its turns show the same model
            conn.execute("UPDATE sessions SET model='claude-sonnet-5-6' WHERE session_id=?", (res["session_id"],))
            tiers.saw(conn, res["session_id"], "claude-sonnet-5-6")
        self.ended(res["session_id"])
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"])
        self.assertEqual((self.a.last_resume["model"], self.a.last_resume["effort"]), ("sonnet", "high"))

    def test_a_model_picked_in_the_session_survives_resume(self):
        res = self.launch(tier="normal")
        with self.db as conn:                                                     # its first turn, then /model opus
            tiers.saw(conn, res["session_id"], "claude-sonnet-5-6")
            tiers.saw(conn, res["session_id"], "claude-opus-5-6")                 # only the first is kept
            conn.execute("UPDATE sessions SET model='claude-opus-5-6' WHERE session_id=?", (res["session_id"],))
        self.ended(res["session_id"])
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"])
        self.assertEqual(self.a.last_resume["model"], "claude-opus-5-6")

    def test_a_named_model_wins_and_a_role_gives_the_tier(self):
        res = self.launch(tier="normal", model="model-a")
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), ("model-a", "high"))
        self.assertEqual(tiers.of(self.db, res["session_id"])["tier"], "normal")
        self.launch(name="night", role="night")
        self.assertEqual(self.a.last["model"], "sonnet")                          # night: Normal
        self.launch(name="night2", role="night", model="model-a")                 # a night job's own --model
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), ("model-a", None))
        res = self.launch(name="plain", role="project")
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), (None, None))   # default: no flag
        self.assertIsNone(tiers.of(self.db, res["session_id"]))
        self.launch(name="plain2", tier="default", role="night")                  # the page's Default chip
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), (None, None))

    def test_what_claude_code_does_not_list_is_refused_even_when_its_list_is_unreadable(self):
        self.settings.tiers = tiers.load({"tiers": {"claude": {"hard": "opus ludicrous"}}})
        with self.assertRaises(control.Refused):
            self.launch(tier="hard")
        self.a.models = lambda: []                                                # the catalogue cannot be read
        with self.assertRaises(control.Refused):
            self.launch(name="typo", model="sonet")
        self.launch(name="alias", model="opus")                                   # its own alias still starts

    def test_a_chief_desk_made_before_tiers_gets_the_chief_role_on_resume(self):
        self.settings.tiers = tiers.load({"roles": {"chief": "hard"}})
        res = self.launch(name="Chief", tier="default")
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (res["session_id"],))[0][0]
        with self.db as conn:
            conn.execute("INSERT INTO standing(agent, agent_session_id, name, cwd, role) VALUES ('claude', ?, 'Chief', ?,"
                         " 'chief')", (asid, str(self.work)))
        self.ended(res["session_id"])
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"])
        self.assertEqual((self.a.last_resume["model"], self.a.last_resume["effort"]), ("opus", "high"))
        self.assertEqual(tiers.of(self.db, res["session_id"])["tier"], "hard")   # recorded: a later /model survives

    def come_alive(self, res, activity="idle"):
        pane = next(p for p in self.tmux.panes() if p.session == res["tmux_session"])
        with self.db as conn:
            ledger.open_run(conn, res["session_id"], pane.pid, procs.proc_start(pane.pid), procs.boot_id(), None, "t")
            ledger.set_live(conn, res["session_id"])
            ledger.set_activity(conn, res["session_id"], activity, "t")
        return pane

    def test_switching_a_stopped_chat_takes_effect_at_its_next_start(self):
        res = self.launch(tier="light")
        self.tmux.kill_server()
        with self.db as conn:
            ledger.set_ended(conn, res["session_id"], "ended", "test", "t")
        out = tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"], "hard", 0)
        self.assertEqual(out["applied"], "next start")
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"])
        self.assertEqual(self.a.last_resume["model"], "opus")

    def test_a_busy_chat_moves_after_its_turn_and_never_gets_model_typed(self):
        res = self.launch(tier="light")
        pane = self.come_alive(res, activity="working")
        out = tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"], "normal", 0)
        self.assertEqual((out["applied"], out["why"]), ("after this turn", "busy"))
        self.assertIsNotNone(procs.proc_start(pane.pid))                            # not cut off mid-turn
        self.assertEqual(tiers.apply_pending(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, 0), [])
        with self.db as conn:
            ledger.set_activity(conn, res["session_id"], "idle", "2027-01-01T00:00:00Z")
        later = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp()
        self.assertEqual(tiers.apply_pending(self.db, self.data, self.tmux, {"claude": self.a}, self.settings,
                                             later + 5), [])                       # idle a moment: let it settle
        moved = tiers.apply_pending(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, later + 60)
        self.assertEqual(moved, [res["session_id"][:8]])
        self.assertIsNone(procs.proc_start(pane.pid))                               # ended, then resumed
        self.assertEqual((self.a.last_resume["model"], self.a.last_resume["effort"]), ("sonnet", "high"))
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'tier_pending_%'"))
        import inspect
        self.assertNotIn('"/model', inspect.getsource(tiers))                      # never typed: it saves a default


    def test_a_switch_never_leaves_a_chat_stopped_and_default_keeps_its_model(self):
        res = self.launch(tier="light")
        pane = self.come_alive(res)
        with self.db as conn:
            conn.execute("UPDATE sessions SET activity_at='2027-01-01T00:00:00Z' WHERE session_id=?", (res["session_id"],))
        later = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp() + 60
        self.a.resume_problem = lambda cwd, asid, path: "Claude Code cannot resume this copy."
        with self.assertRaises(tiers.TierError) as cm:                             # asked before it is ended
            tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"], "hard", later)
        self.assertIn("cannot resume", str(cm.exception))
        self.assertIsNotNone(procs.proc_start(pane.pid))                            # still running
        out = tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"], "default", later)
        self.assertEqual(out["applied"], "kept")                                    # no flag: nothing to move
        self.assertEqual((tiers.of(self.db, res["session_id"])["tier"], tiers.resume_opts(self.db, res["session_id"])),
                         ("default", {}))                                           # explicit: no role tier later
        self.assertIsNotNone(procs.proc_start(pane.pid))

    def test_a_draft_in_the_input_box_holds_the_move(self):
        res = self.launch(tier="light")
        self.come_alive(res)
        with self.db as conn:
            conn.execute("UPDATE sessions SET activity_at='2027-01-01T00:00:00Z' WHERE session_id=?", (res["session_id"],))
        later = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp() + 60
        from unittest import mock
        with mock.patch.object(tmuxctl, "input_is_empty", lambda styled: False):
            out = tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"], "hard", later)
        self.assertEqual((out["applied"], out["why"]), ("after this turn", "something is typed in its input box"))

    def test_a_tier_picked_mid_turn_is_kept_and_a_later_model_command_wins(self):
        res = self.launch(tier="hard")                                             # opus
        sid = res["session_id"]
        with self.db as conn:                                                      # its first turn is still running
            tiers.saw(conn, sid, "claude-opus-5-6")
            conn.execute("UPDATE sessions SET model='claude-opus-5-6' WHERE session_id=?", (sid,))
        tiers.record(self.db, sid, "light", "haiku", None)                         # Light picked meanwhile
        self.ended(sid)
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, sid)
        self.assertEqual(self.a.last_resume["model"], "haiku")                    # the move, not taken for /model
        with self.db as conn:                                                      # its first turn after the move
            tiers.saw(conn, sid, "claude-haiku-5-5")
            conn.execute("UPDATE sessions SET model='claude-opus-5-6' WHERE session_id=?", (sid,))   # then /model opus
        self.ended(sid)
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, sid)
        self.assertEqual(self.a.last_resume["model"], "claude-opus-5-6")          # the owner's later choice

    def test_a_start_finishes_a_waiting_switch_and_clears_an_old_failure(self):
        res = self.launch(tier="light")
        sid = res["session_id"]
        tiers._pending(self.db, sid, True)
        tiers._failed(self.db, sid, "It was ended for its new tier but did not start again.")
        self.ended(sid)
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, sid)
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key IN (?, ?)", (f"tier_pending_{sid}", f"tier_failed_{sid}")))

    def test_a_refused_end_is_said_and_only_one_mover_wins(self):
        later = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp() + 60
        res = self.launch(tier="light")
        sid = res["session_id"]
        self.come_alive(res)
        with self.db as conn:
            conn.execute("UPDATE sessions SET activity_at='2027-01-01T00:00:00Z' WHERE session_id=?", (sid,))
        from unittest import mock
        with mock.patch.object(control, "end", side_effect=control.Refused("It is still running after 10 s.")):
            with self.assertRaises(tiers.TierError) as cm:
                tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, sid, "hard", later)
        self.assertIn("did not finish", str(cm.exception))
        self.assertIn("did not finish", self.db.query("SELECT value FROM kv WHERE key=?", (f"tier_failed_{sid}",))[0][0])
        self.assertFalse(tiers._claim(self.db, sid))                               # nothing left to take
        tiers._pending(self.db, sid, True)
        self.assertTrue(tiers._claim(self.db, sid))
        self.assertFalse(tiers._claim(self.db, sid))                               # the second mover gets nothing

    def test_clear_carries_the_tier(self):
        res = self.launch(tier="normal")
        old = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?",
                            (res["session_id"],))[0]["agent_session_id"]
        proc = {"agent_pid": 999991, "agent_proc_start": 7, "boot_id": "b", "cwd": str(self.work)}
        tiers._pending(self.db, res["session_id"], True)                         # a switch still waiting
        with self.db as conn:
            ledger.apply_event(conn, {"agent": "claude", "agent_session_id": old, "event": "SessionStart",
                                      "event_id": "t-0", "source": "startup", "ts": "2027-01-01T00:00:00.000Z", **proc})
            ledger.apply_event(conn, {"agent": "claude", "agent_session_id": "after-clear", "event": "SessionStart",
                                      "event_id": "t-1", "source": "clear", "ts": "2027-01-01T00:00:06.000Z", **proc})
        new = self.db.query("SELECT session_id FROM sessions WHERE agent_session_id='after-clear'")[0]["session_id"]
        self.assertEqual(tiers.of(self.db, new)["model"], "sonnet")              # the same process, the same model
        self.assertTrue(self.db.query("SELECT 1 FROM kv WHERE key=?", (f"tier_pending_{new}",)))   # still to move

    def test_one_refused_move_is_said_on_the_page_and_the_others_go_on(self):
        later = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp() + 60
        a, b = self.launch(name="a", tier="light"), self.launch(name="b", tier="light")
        for r in (a, b):
            self.come_alive(r)
            with self.db as conn:
                conn.execute("UPDATE sessions SET activity_at='2027-01-01T00:00:00Z' WHERE session_id=?", (r["session_id"],))
            tiers.record(self.db, r["session_id"], "hard", "opus", "high")
            tiers._pending(self.db, r["session_id"], True)
        self.a.resume_problem = lambda cwd, asid, path: "Claude Code cannot resume this copy." if asid == \
            self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (a["session_id"],))[0][0] else None
        did = tiers.apply_pending(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, later)
        self.assertEqual(sorted(did), sorted([a["session_id"][:8] + " failed", b["session_id"][:8]]))
        failed = self.db.query("SELECT value FROM kv WHERE key=?", (f"tier_failed_{a['session_id']}",))[0][0]
        self.assertIn("cannot resume", failed)
        self.assertEqual(self.status(a["session_id"]) if hasattr(self, "status") else
                         self.db.query("SELECT status FROM sessions WHERE session_id=?", (a["session_id"],))[0][0], "live")

    def test_a_refused_night_task_tries_again_and_never_holds_up_the_queue(self):
        from nightdesk import clock
        self.settings.tiers = tiers.load({"tiers": {"claude": {"normal": "sonnet ludicrous"}}})
        for name in ("first", "second"):
            clock.add_job(self.db, name=name, kind="night", by="owner", target=str(self.work), text="do it",
                          settings_=self.settings)
        first, second = self.db.query("SELECT * FROM jobs ORDER BY id")
        now = time.time()
        rid = clock._start_night(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, first, now)
        run = self.db.query("SELECT status, result FROM job_runs WHERE id=?", (rid,))[0]
        self.assertEqual(run["status"], "failed")
        self.assertIn("tries again", run["result"])
        self.assertEqual(self.db.query("SELECT enabled FROM jobs WHERE id=?", (first["id"],))[0][0], 1)  # not set aside
        self.assertGreater(float(clock.get(self.db, f"night_retry_at:{first['id']}")), now)   # waits its turn
        for k in (2, 3):
            rid = clock._start_night(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, first, now)
        self.assertIn("could not start, 3 times", self.db.query("SELECT result FROM job_runs WHERE id=?", (rid,))[0][0])
        self.assertEqual(self.db.query("SELECT enabled FROM jobs WHERE id=?", (first["id"],))[0][0], 0)
        self.settings.tiers = tiers.load({})
        clock._start_night(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, second, now)
        self.assertEqual(self.a.last["model"], "sonnet")

    def test_a_roles_effort_is_dropped_when_claude_codes_levels_cannot_be_read(self):
        self.a.efforts = lambda: []                                               # `claude --help` failed
        res = self.launch(name="night", role="night")
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), ("sonnet", None))
        row = next(r for r in queries.sessions(self.db)["sessions"] if r["session_id"] == res["session_id"])
        self.assertIn("effort high left out", row["tier_note"])                   # said on the card
        with self.assertRaises(control.Refused):                                  # the owner's own effort: refused
            self.launch(name="mine", effort="high")


class GrokTiersTest(TempCase):
    def test_a_grok_resume_keeps_its_model_and_gets_no_effort_flag(self):
        from nightdesk.adapters import grok
        a = grok.Adapter(data=self.data, config_dir=self.tmp)
        argv = a.resume_argv("0b9f5a52-0000-4000-8000-000000000000", model="grok-4.7", effort="high")
        self.assertEqual(argv[-2:], ["--model", "grok-4.7"])
        self.assertNotIn("high", argv)
