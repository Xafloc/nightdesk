"""Model tiers and roles (#187): config.toml's tables, a launch by tier, and the same model and effort on resume."""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path

from nightdesk import config, control, ledger, procs, queries, tiers, tmuxctl
from nightdesk.config import Settings
from tests.test_control import FakeAdapter
from tests.util import TempCase


class _AllIdle(dict):
    """adapter.live() as Claude Code would give it with every session idle; empty to `in` (no copy is running)."""
    def get(self, key, default=None):
        from types import SimpleNamespace
        return SimpleNamespace(activity="idle")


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
        d = tiers.load({"roles": {"review2": "claude hard"}, "reviews": {"other_than_author": True}})
        self.assertEqual((tiers.review_provider(d), tiers.role_tier(d, "review2"), d["other_than_author"]),
                         ("claude", "hard", True))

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
                            ({"roles": {"review2": "gemini hard"}}, "no provider called"),
                            ({"reviews": {"other_than_author": "yes"}}, "true or false"),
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

    def test_the_brief_goes_back_to_its_tier_from_admin(self):
        from nightdesk import news
        from nightdesk.db import DB
        with tempfile.TemporaryDirectory() as d:
            db = DB(Path(d) / "x.sqlite")
            news.ensure_job(db)
            news.update(db, model_="opus")
            self.assertTrue(news.view(db)["picked"])
            news.update(db, model_="tier")                                          # Its tier
            self.assertFalse(news.view(db)["picked"])

    def test_a_misspelled_line_is_named_and_never_reaches_claude_p(self):
        from tests.test_control import FakeAdapter
        a = FakeAdapter()                                                          # lists model-a; low, medium, high
        d = tiers.load({"tiers": {"Claude": {"light": "hiaku", "normal": "sonnet hihg"}}})
        self.assertEqual(tiers.resolve(d, "claude", "light"), ("hiaku", None))   # [tiers.Claude] is claude's
        found = tiers.problems(d, a)
        self.assertTrue(any("light" in p and "'hiaku'" in p for p in found))
        self.assertTrue(any("normal" in p and "'hihg'" in p for p in found))
        kept, tiers._IN_FORCE = tiers._IN_FORCE, d
        try:
            self.assertEqual(tiers.role_opts("quick", adapter=a), (None, None))   # quick chat keeps haiku
            tiers._IN_FORCE = tiers.load({"tiers": {"claude": {"light": "sonnet hihg"}}})
            self.assertEqual(tiers.role_opts("quick", adapter=a), ("sonnet", None))   # only the bad half goes
        finally:
            tiers._IN_FORCE = kept

    def test_with_claude_codes_lists_unreadable_only_its_aliases_reach_claude_p(self):
        from tests.test_control import FakeAdapter
        a = FakeAdapter()
        a.models, a.efforts = (lambda: []), (lambda: [])
        kept = tiers._IN_FORCE
        try:
            tiers._IN_FORCE = tiers.load({"tiers": {"claude": {"light": "hiaku hihg"}}})
            self.assertEqual(tiers.role_opts("quick", adapter=a), (None, None))   # quick chat keeps haiku
            tiers._IN_FORCE = tiers.load({"tiers": {"claude": {"light": "sonnet hihg"}}})
            self.assertEqual(tiers.role_opts("quick", adapter=a), ("sonnet", None))
        finally:
            tiers._IN_FORCE = kept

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
            kept, tiers._IN_FORCE = tiers._IN_FORCE, None                        # no server copy: read the file
            try:
                (Path(d) / "config.toml").write_text("not [valid toml")
                with db as conn:
                    conn.execute("DELETE FROM kv WHERE key='news_model'")
                self.assertEqual(news.model_and_effort(db), ("haiku", None))          # unreadable: the default Light
                (Path(d) / "config.toml").write_text('[tiers.claude]\nlight = "claude-haiku-5-5 low"\n')
                self.assertEqual(news.model_and_effort(db), ("claude-haiku-5-5", "low"))   # a full id, its effort
                (Path(d) / "config.toml").write_text('[tiers.claude]\nlight = "a b c"\n')
                self.assertEqual(news.model_and_effort(db), ("haiku", None))          # a bad line: the defaults
                tiers.use(tiers.load({"tiers": {"claude": {"light": "sonnet low"}}}))
                self.assertEqual(news.model_and_effort(db), ("sonnet", "low"))        # the server's copy wins
            finally:
                tiers._IN_FORCE = kept
                if old is None:
                    os.environ.pop("NIGHTDESK_CONFIG")
                else:
                    os.environ["NIGHTDESK_CONFIG"] = old


class OwnModelTableTest(unittest.TestCase):
    def test_an_own_model_is_written_agent_colon_model_and_fits_only_its_agent(self):
        self.assertEqual(tiers.parse_custom("claude:sonnet HIGH"), ("claude", "sonnet", "high"))
        self.assertEqual(tiers.parse_custom("Grok:grok-4.7"), ("grok", "grok-4.7", None))
        self.assertIsNone(tiers.parse_custom("hard"))
        for bad in ("claude:", ":opus", "claude:opus high extra"):
            with self.assertRaises(tiers.TierError):
                tiers.parse_custom(bad)
        cfg = tiers.load({"roles": {"chief": "claude:opus max", "review2": "claude:sonnet"}})
        self.assertEqual(tiers.role_tier(cfg, "chief"), "claude:opus max")
        self.assertEqual(tiers.resolve(cfg, "claude", "claude:opus max"), ("opus", "max"))
        self.assertEqual(tiers.resolve(cfg, "grok", "claude:opus max"), (None, None))
        self.assertEqual(tiers.review_provider(cfg), "claude")                    # its model names its agent
        roles = {r["role"]: r for r in tiers.describe(cfg)["roles"]}
        self.assertEqual(roles["chief"]["custom"], {"provider": "claude", "model": "opus", "effort": "max"})
        self.assertIsNone(roles["night"]["custom"])
        self.assertIn("support", roles)
        with self.assertRaises(tiers.TierError):
            tiers.load({"roles": {"chief": "nobody:opus"}})
        self.assertTrue(tiers.fits("normal", "grok") and tiers.fits("grok:x", "grok") and not tiers.fits("grok:x", "claude"))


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
        self.a.live = lambda: _AllIdle()             # Claude Code's own reading: idle, for every session asked about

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

    def test_an_effort_the_model_does_not_take_is_refused_in_words(self):
        self.a.efforts_for = lambda m: ["low"] if m == "sonnet" else None     # an agent that lists them per model
        with self.assertRaisesRegex(control.Refused, "sonnet does not take the effort 'high': it takes low"):
            self.launch(model="sonnet", effort="high")

    def test_a_tier_applies_at_the_start_and_a_resume_passes_no_flags(self):
        res = self.launch(tier="normal")
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), ("sonnet", "high"))   # an alias Claude takes
        self.assertEqual({k: v for k, v in tiers.of(self.db, res["session_id"]).items() if k not in ("seen", "dropped")},
                         {"tier": "normal", "model": "sonnet", "effort": "high"})
        row = next(r for r in queries.sessions(self.db)["sessions"] if r["session_id"] == res["session_id"]) \
            if isinstance(queries.sessions(self.db), dict) else queries.sessions(self.db)[0]
        self.assertEqual(row["tier"], "normal")                                   # shown on its card
        self.ended(res["session_id"])
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"])
        self.assertNotIn("model", self.a.last_resume)                             # Claude Code keeps its saved model
        self.assertNotIn("effort", self.a.last_resume)                            # and the owner's own /model, /effort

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

    def test_a_launch_follows_the_page_settings_and_the_projects_tier_at_once(self):
        tiers.save_settings(self.db, self.data, {"roles": {"night": "hard"}})         # no restart
        self.launch(name="night", role="night")
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), ("opus", "high"))
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, 't')", (str(self.work),))
        tiers.save_project_tier(self.db, self.data, str(self.work), "light")
        self.launch(name="night2", role="night")
        self.assertEqual(self.a.last["model"], "haiku")                             # the project's card wins
        self.launch(name="mine", role="project", tier="normal")
        self.assertEqual(self.a.last["model"], "sonnet")                            # a tier picked still wins

    def test_a_saved_setting_that_stopped_working_is_left_out_alone_and_said_on_the_card(self):
        self.settings.tiers = tiers.load({"tiers": {"foo": {"light": "foo-1"}}})
        tiers.save_settings(self.db, self.data, {"tiers": {"provider": "foo"}, "roles": {"night": "hard"}},
                            self.settings.tiers)
        self.settings.tiers = tiers.load({})                       # [tiers.foo] taken out of config.toml
        res = self.launch(name="night", role="night")
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), ("opus", "high"))   # the rest still applies
        note = tiers.of(self.db, res["session_id"])["dropped"]
        self.assertIn("tiers.provider = 'foo' is not used", note)

    def test_a_timed_start_takes_its_picked_tier_else_the_projects(self):
        from nightdesk import clock
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, 't')", (str(self.work),))
        tiers.save_project_tier(self.db, self.data, str(self.work), "light")
        picked = clock.add_job(self.db, name="t1", kind="launch", by="owner", target=str(self.work), tier="hard",
                               settings_=self.settings)
        auto = clock.add_job(self.db, name="t2", kind="launch", by="owner", target=str(self.work), settings_=self.settings)
        clock.fire(self.db, self.data, self.tmux, {"claude": self.a}, self.settings,
                   self.db.query("SELECT * FROM jobs WHERE id=?", (picked,))[0])
        self.assertEqual(self.a.last["model"], "opus")                             # Hard, picked in New session
        clock.fire(self.db, self.data, self.tmux, {"claude": self.a}, self.settings,
                   self.db.query("SELECT * FROM jobs WHERE id=?", (auto,))[0])
        self.assertEqual(self.a.last["model"], "haiku")                            # Auto: the project's card

    def test_a_subfolders_card_sets_and_shows_its_projects_tier(self):
        sub = self.work / "pkg"
        sub.mkdir()
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, agents, created_at) VALUES (?, '[\"grok\"]', 't')", (str(self.work),))
        out = tiers.save_project_tier(self.db, self.data, str(sub), "hard")
        self.assertEqual((out["cwd"], out["inherited"]), (str(self.work), True))   # set on the parent project
        self.assertFalse(self.db.query("SELECT 1 FROM projects WHERE cwd=?", (str(sub),)))   # no tier-only row
        self.assertEqual(tiers.project_tier(self.db, str(sub)), "hard")
        from nightdesk import allow
        self.assertIn("grok", allow.allowed(self.db, str(sub)))                     # the parent's agents still reach it

    def test_a_subfolder_given_its_own_row_later_keeps_its_parents_tier(self):
        sub = self.work / "pkg"
        sub.mkdir()
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, 't')", (str(self.work),))
        tiers.save_project_tier(self.db, self.data, str(self.work), "light")
        with self.db as conn:                       # filed on its own, a note, its agents: a row with no tier
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, 't')", (str(sub),))
        self.assertEqual(tiers.project_tier(self.db, str(sub)), "light")
        from nightdesk import cards
        card = cards.card(self.db, cwd=str(sub))
        self.assertEqual((card["tier"], card["tier_own"], card["tier_from"], card["tier_project"]),
                         ("light", None, str(self.work), None))                 # the card says where it comes from

    def test_a_project_inside_another_gets_its_own_tier_and_never_changes_its_siblings(self):
        a, b = self.work / "a", self.work / "b"
        a.mkdir()
        b.mkdir()
        with self.db as conn:
            for p in (self.work, a, b):
                conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, 't')", (str(p),))
        tiers.save_project_tier(self.db, self.data, str(self.work), "light")
        out = tiers.save_project_tier(self.db, self.data, str(a), "premium")
        self.assertEqual((out["cwd"], out["saved"], out["tier"], out["tier_own"], out["tier_from"]),
                         (str(a), "premium", "premium", "premium", None))
        self.assertEqual([tiers.project_tier(self.db, str(p)) for p in (self.work, a, b)], ["light", "premium", "light"])
        out = tiers.save_project_tier(self.db, self.data, str(a), None)        # Its roles: back to the one above
        self.assertEqual((out["tier"], out["tier_own"], out["tier_from"]), ("light", None, str(self.work)))
        tiers.save_project_tier(self.db, self.data, str(a), "hard")            # the next pick is its own again
        self.assertEqual([tiers.project_tier(self.db, str(p)) for p in (self.work, a, b)], ["light", "hard", "light"])

    def test_a_plain_subfolder_sets_its_projects_tier_and_says_so(self):
        sub = self.work / "src"
        sub.mkdir()
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, 't')", (str(self.work),))
        out = tiers.save_project_tier(self.db, self.data, str(sub), "normal")
        self.assertEqual((out["cwd"], out["inherited"], out["tier_project"], out["tier"]),
                         (str(self.work), True, str(self.work), "normal"))
        self.assertFalse(self.db.query("SELECT 1 FROM projects WHERE cwd=?", (str(sub),)))

    def test_the_card_redraws_from_what_the_save_returns(self):
        js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text()
        self.assertIn("Object.assign(c, { tier: r.tier, tier_own: r.tier_own, tier_project: r.tier_project, "
                      "tier_from: r.tier_from });", js)
        self.assertIn("a tier picked here applies to the whole project", js)

    def test_what_claude_code_does_not_list_is_refused_even_when_its_list_is_unreadable(self):
        self.settings.tiers = tiers.load({"tiers": {"claude": {"hard": "opus ludicrous"}}})
        with self.assertRaises(control.Refused):
            self.launch(tier="hard")
        self.a.models = lambda: []                                                # the catalogue cannot be read
        with self.assertRaises(control.Refused):
            self.launch(name="typo", model="sonet")
        self.launch(name="alias", model="opus")                                   # its own alias still starts

    def come_alive(self, res, activity="idle"):
        pane = next(p for p in self.tmux.panes() if p.session == res["tmux_session"])
        with self.db as conn:
            ledger.open_run(conn, res["session_id"], pane.pid, procs.proc_start(pane.pid), procs.boot_id(), None, "t")
            ledger.set_live(conn, res["session_id"])
            ledger.set_activity(conn, res["session_id"], activity, "t")
            t = self.tmp / f"{res['session_id']}.jsonl"                           # a saved conversation to resume
            t.write_text("{}\n")
            conn.execute("UPDATE sessions SET transcript_path=? WHERE session_id=?", (str(t), res["session_id"]))
        return pane

    # ---- a model of the owner's own instead of a tier (owner: "select the model and the tier") ----

    def test_a_role_or_project_can_name_its_own_model_for_its_own_agent(self):
        with self.assertRaises(control.Refused):                                  # Grok is not set up here
            tiers.save_settings(self.db, self.data, {"roles": {"night": "grok:grok-x"}}, adapters={"claude": self.a})
        tiers.save_settings(self.db, self.data, {"roles": {"support": "claude:model-a high", "night": "grok:grok-x"}})
        res = self.launch(name="desk", role="support")
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), ("model-a", "high"))
        self.assertEqual(tiers.of(self.db, res["session_id"])["tier"], None)      # its card says custom, with the model
        self.launch(name="night", role="night")                                   # Grok's model: Claude adds no flag
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), (None, None))
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, 't')", (str(self.work),))
        tiers.save_project_tier(self.db, self.data, str(self.work), "claude:model-a low", adapters={"claude": self.a})
        self.launch(name="p", role="project")
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), ("model-a", "low"))
        self.launch(name="p2", role="project", tier="normal")                     # a tier picked at the start wins
        self.assertEqual(self.a.last["model"], "sonnet")
        tiers.save_project_tier(self.db, self.data, str(self.work), "grok:grok-x")   # not for Claude: its role's tier
        self.launch(name="w", role="night")
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), (None, None))   # night is grok's own model
        tiers.save_settings(self.db, self.data, {"roles": {"night": "hard"}}, adapters={"claude": self.a})
        self.launch(name="w2", role="night")
        self.assertEqual(self.a.last["model"], "opus")

    def test_an_own_model_its_agent_does_not_list_is_refused_when_saved(self):
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, 't')", (str(self.work),))
        for bad in ("claude:model-z", "claude:model-a huge", "nobody:model-a", "claude:", "claude:a b c"):
            with self.assertRaises(control.Refused, msg=bad):
                tiers.save_project_tier(self.db, self.data, str(self.work), bad, adapters={"claude": self.a})
            with self.assertRaises(control.Refused, msg=bad):
                tiers.save_settings(self.db, self.data, {"roles": {"chief": bad}}, adapters={"claude": self.a})
        self.assertEqual(tiers.page_settings(self.db), {})
        # one saved earlier is kept as it is: an unrelated change is never refused over it, even when the model list
        # cannot be read now (only aliases pass) (#200's review)
        tiers.save_settings(self.db, self.data, {"roles": {"review1": "claude:model-a high"}}, adapters={"claude": self.a})
        with mock.patch.object(self.a, "models", lambda: []):
            tiers.save_settings(self.db, self.data, {"roles": {"review1": "claude:model-a high", "night": "hard"}},
                                adapters={"claude": self.a})
            with self.assertRaises(control.Refused):                              # a changed one is still checked
                tiers.save_settings(self.db, self.data, {"roles": {"review1": "claude:model-a low"}},
                                    adapters={"claude": self.a})
        self.assertEqual(tiers.page_settings(self.db)["roles"], {"review1": "claude:model-a high", "night": "hard"})
        tiers.save_project_tier(self.db, self.data, str(self.work), "Claude:opus", adapters={"claude": self.a})
        self.assertEqual(tiers.tier_view(self.db, str(self.work))["tier_own"], "claude:opus")   # written one way

    def test_a_session_switches_to_an_own_model_of_its_agent_only(self):
        res = self.launch(tier="light")
        self.ended(res["session_id"])
        with self.assertRaises(tiers.TierError):
            tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"], "grok:grok-x", 0)
        with self.assertRaises(tiers.TierError):
            tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"], "claude:model-z", 0)
        out = tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"], "claude:model-a high", 0)
        self.assertEqual(out["applied"], "next start")
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"])
        self.assertEqual((self.a.last_resume["model"], self.a.last_resume["effort"]), ("model-a", "high"))

    def test_a_saved_choice_moves_the_desk_of_that_role_and_no_other(self):
        from nightdesk import standing
        res = self.launch(name="Support", role="support")
        chief = self.launch(name="Chief", role="chief")
        asid = lambda r: self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?",
                                       (r["session_id"],))[0][0]
        standing.add(self.db, "claude", asid(res), "Support", str(self.work), role="support")
        standing.add(self.db, "claude", asid(chief), "Chief", str(self.work), role="chief")
        self.ended(res["session_id"])
        self.ended(chief["session_id"])
        before = tiers.effective(self.db, self.settings.tiers)[0]
        tiers.save_settings(self.db, self.data, {"roles": {"support": "claude:model-a high"}}, self.settings.tiers,
                            adapters={"claude": self.a})
        said = tiers.move_desks(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, before, 0)
        self.assertEqual(said, ["Support: starts on it next time."])              # the chief's did not change
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"])
        self.assertEqual((self.a.last_resume["model"], self.a.last_resume["effort"]), ("model-a", "high"))
        before = tiers.effective(self.db, self.settings.tiers)[0]
        tiers.save_settings(self.db, self.data, {"roles": {"support": "claude:model-a high", "chief": "grok:grok-x"}},
                            self.settings.tiers)
        said = tiers.move_desks(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, before, 0)
        self.assertEqual(len(said), 1)
        self.assertIn("cannot apply to it", said[0])                              # said, never raised

    def test_a_redefined_tier_moves_its_desk_and_a_save_never_ends_a_running_one(self):
        from nightdesk import standing
        tiers.save_settings(self.db, self.data, {"roles": {"chief": "hard"}}, self.settings.tiers)
        res = self.launch(name="Chief", role="chief")                     # made on its role's tier
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (res["session_id"],))[0][0]
        standing.add(self.db, "claude", asid, "Chief", str(self.work), role="chief")
        pane = self.come_alive(res)
        before = tiers.effective(self.db, self.settings.tiers)[0]
        tiers.save_settings(self.db, self.data, {"roles": {"chief": "hard"}, "tiers": {"claude": {"hard": "model-a high"}}},
                            self.settings.tiers)                          # the same word, a new meaning
        said = tiers.move_desks(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, before, 0)
        self.assertEqual(said, ["Chief: moves once its turn is over."])
        self.assertIsNotNone(procs.proc_start(pane.pid))                  # only marked: the clock moves it
        self.assertTrue(self.db.query("SELECT 1 FROM kv WHERE key=?", (f"tier_pending_{res['session_id']}",)))
        self.assertEqual(tiers.switch_opts(self.db, res["session_id"]), {"model": "model-a", "effort": "high"})
        before = tiers.effective(self.db, self.settings.tiers)[0]          # nothing it starts on changed: no line
        tiers.save_settings(self.db, self.data, {"roles": {"chief": "hard", "night": "light"},
                                                 "tiers": {"claude": {"hard": "model-a high"}}}, self.settings.tiers)
        self.assertEqual(tiers.move_desks(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, before, 0), [])

    def test_a_desk_moved_with_its_own_tier_button_keeps_it_when_its_roles_tier_is_redefined(self):
        from nightdesk import standing
        tiers.save_settings(self.db, self.data, {"roles": {"chief": "hard"}}, self.settings.tiers)
        res = self.launch(name="Chief", role="chief")
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (res["session_id"],))[0][0]
        standing.add(self.db, "claude", asid, "Chief", str(self.work), role="chief")
        self.ended(res["session_id"])
        tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"], "light", 0)   # by hand
        tiers.set_follows(self.db, res["session_id"], tiers.BY_HAND)      # as the page's Tier button route marks it
        before = tiers.effective(self.db, self.settings.tiers)[0]
        tiers.save_settings(self.db, self.data, {"roles": {"chief": "hard"}, "tiers": {"claude": {"hard": "model-a high"}}},
                            self.settings.tiers)
        said = tiers.move_desks(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, before, 0)
        self.assertEqual(said, ["Chief keeps the tier picked with its own Tier button."])
        self.assertEqual(tiers.switch_opts(self.db, res["session_id"]), {"model": "haiku"})   # still the Light it was given

    def _desk(self, name, role):
        from nightdesk import standing
        res = self.launch(name=name, role=role)
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (res["session_id"],))[0][0]
        standing.add(self.db, "claude", asid, name, str(self.work), role=role)
        self.ended(res["session_id"])
        return res["session_id"]

    def _save(self, roles):
        before = tiers.effective(self.db, self.settings.tiers)[0]
        tiers.save_settings(self.db, self.data, {"roles": roles}, self.settings.tiers)
        return tiers.move_desks(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, before, 0)

    def test_a_default_desk_never_counts_as_on_a_model_it_never_ran_on(self):
        sid = self._desk("Chief", "chief")                                # Default: no record at all
        self.settings = Settings(launch_roots=(str(self.tmp),), remote_control=False,   # config.toml names a model,
                                 tiers=tiers.load({"roles": {"chief": "claude:model-a high"}}))   # never applied
        said = self._save({"chief": "claude:model-a low"})
        self.assertEqual(said, ["Chief keeps the model it is on: it was not on its role's previous choice."])
        self.assertEqual(tiers.switch_opts(self.db, sid), {})              # not moved: no restart for nothing

    def test_a_desk_that_follows_its_role_keeps_following_through_same_line_and_other_agent_saves(self):
        sid = self._desk("Chief", "chief")
        tiers.set_follows(self.db, sid, tiers.FOLLOWS)                     # as agents.call marks a desk it makes
        self.assertEqual(self._save({"chief": "hard"}), ["Chief: starts on it next time."])
        self.assertEqual(self._save({"chief": "claude:opus high"}), [])    # Hard's own line: nothing to move
        self.assertEqual(self._save({"chief": "claude:model-a low"}), ["Chief: starts on it next time."])
        said = self._save({"chief": "grok:grok-x"})                        # another agent's: said, still following
        self.assertIn("cannot apply to it", said[0])
        self.assertEqual(self._save({"chief": "light"}), ["Chief: starts on it next time."])
        self.assertEqual(tiers.switch_opts(self.db, sid), {"model": "haiku"})

    def test_an_unmarked_desk_off_its_role_is_judged_once_and_never_taken_later(self):
        sid = self._desk("Chief", "chief")                                # made before marks: none
        tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, sid, "light", 0)   # set to Light by hand
        said = self._save({"chief": "hard"})                              # Default -> Hard: it was not on Default
        self.assertEqual(said, ["Chief keeps the model it is on: it was not on its role's previous choice."])
        self.assertEqual(tiers.follows_mark(self.db, sid), tiers.KEPT)     # judged once, remembered
        self.assertEqual(self._save({"chief": "light"}),
                         ["Chief keeps the model it is on: it was not on its role's previous choice."])
        self.assertEqual(self._save({"chief": "hard"}),
                         ["Chief keeps the model it is on: it was not on its role's previous choice."])
        self.assertEqual(tiers.switch_opts(self.db, sid), {"model": "haiku"})   # still the Light it was given

    def test_a_refused_move_still_follows_its_role(self):
        sid = self._desk("Chief", "chief")                                # on Default, its role's choice
        said = self._save({"chief": "premium"})                           # max: an effort the agent does not list
        self.assertIn("was not moved", said[0])                           # said on the save and its card
        self.assertEqual(tiers.follows_mark(self.db, sid), tiers.FOLLOWS)  # it is the role's desk: the next save moves it
        self.assertEqual(self._save({"chief": "hard"}), ["Chief: starts on it next time."])

    def test_a_refused_desk_move_is_tried_again_at_the_next_save(self):
        sid = self._desk("Chief", "chief")
        tiers.set_follows(self.db, sid, tiers.FOLLOWS)
        from unittest import mock
        real = tiers.switch
        with mock.patch.object(tiers, "switch", side_effect=tiers.TierError("tmux did not answer.")):
            said = self._save({"chief": "hard"})
        self.assertEqual(said, ["Chief was not moved: tmux did not answer. The next Models save tries again."])
        self.assertEqual(tiers.switch_opts(self.db, sid), {})
        self.assertIs(tiers.switch, real)
        said = self._save({"chief": "hard", "night": "light"})           # an unrelated save: the chief is retried
        self.assertEqual(said, ["Chief: starts on it next time."])
        self.assertEqual(tiers.switch_opts(self.db, sid), {"model": "opus", "effort": "high"})
        self.assertEqual(self._save({"chief": "hard", "night": "hard"}), [])   # done: not moved again

    def test_a_tier_picked_by_hand_stays_whatever_the_role_does_default_too(self):
        sid = self._desk("Chief", "chief")
        tiers.set_follows(self.db, sid, tiers.BY_HAND)                     # the owner pressed Default on its card
        self.assertEqual(self._save({"chief": "hard"}), ["Chief keeps the tier picked with its own Tier button."])
        self.assertEqual(tiers.switch_opts(self.db, sid), {})
        import inspect
        from nightdesk import agents, server
        self.assertIn("tiers.set_follows(db, sid, tiers.BY_HAND)", inspect.getsource(server))   # the Tier button
        self.assertIn("tiers.set_follows(db, out[\"session_id\"], tiers.FOLLOWS)", inspect.getsource(agents))

    def test_a_desk_is_on_its_role_by_the_tier_name_it_recorded_not_by_model_and_effort(self):
        on = tiers.on_role
        self.assertTrue(on({"tier": "hard", "model": "opus", "effort": None, "dropped": "x"}, "hard"))   # effort dropped
        self.assertFalse(on({"tier": "hard", "model": "opus", "effort": "high"}, "claude:opus high"))   # same line, picked
        self.assertTrue(on({"tier": None, "model": "opus", "effort": "high"}, "claude:opus high"))      # the role's model
        self.assertFalse(on(None, "claude:opus high"))                                                  # Default, not it
        self.assertTrue(on(None, "default") and on({"tier": "default", "model": None}, "default"))
        self.assertFalse(on({"tier": "light", "model": "haiku"}, "default"))
        self.assertFalse(on({"tier": "light", "model": "haiku"}, "hard"))

    def test_a_refused_project_model_names_what_was_given_and_support_defaults_to_claude_code(self):
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, 't')", (str(self.work),))
        with self.assertRaises(control.Refused) as e:
            tiers.save_project_tier(self.db, self.data, str(self.work), "huge", adapters={"claude": self.a})
        self.assertIn("'huge'", str(e.exception))
        self.assertNotIn("None", str(e.exception))
        out = tiers.role_defaults(self.db, {"claude": self.a})
        self.assertEqual(out["support"], out["chief"])
        self.assertEqual(out["night"], out["chief"])                    # night tasks run on Claude Code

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

    def test_an_empty_chat_or_an_empty_tier_is_never_moved(self):
        later = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp() + 60
        res = self.launch(tier="light")
        pane = self.come_alive(res)
        with self.db as conn:                                                      # nothing saved yet to resume
            conn.execute("UPDATE sessions SET transcript_path=NULL, activity_at='2027-01-01T00:00:00Z'"
                         " WHERE session_id=?", (res["session_id"],))
        out = tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"], "hard", later)
        self.assertIn("no saved conversation", out["why"])
        self.assertIsNotNone(procs.proc_start(pane.pid))
        with self.assertRaises(tiers.TierError):
            tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"], "", later)

    def test_a_switch_picked_while_it_starts_waits_for_the_next_start(self):
        res = self.launch(tier="light")
        sid = res["session_id"]
        used = tiers.switch_opts(self.db, sid)                                     # the start read nothing waiting
        tiers.record(self.db, sid, "hard", "opus", "high")                        # then a switch came in
        tiers._pending(self.db, sid, True)
        tiers.started(self.db, sid, used)
        self.assertEqual(tiers.switch_opts(self.db, sid), {"model": "opus", "effort": "high"})   # still waiting

    def test_a_tmux_timeout_while_moving_is_said_not_raised_past_the_clock(self):
        import subprocess
        from unittest import mock
        later = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp() + 60
        res = self.launch(tier="light")
        sid = res["session_id"]
        self.come_alive(res)
        with self.db as conn:
            conn.execute("UPDATE sessions SET activity_at='2027-01-01T00:00:00Z' WHERE session_id=?", (sid,))
        tiers.record(self.db, sid, "hard", "opus", "high")
        tiers._pending(self.db, sid, True)
        with mock.patch.object(control, "end", side_effect=subprocess.TimeoutExpired("tmux", 15)):
            did = tiers.apply_pending(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, later)
        self.assertEqual(did, [sid[:8] + " failed"])
        self.assertTrue(self.db.query("SELECT 1 FROM kv WHERE key=?", (f"tier_failed_{sid}",)))
        self.assertEqual(tiers.switch_opts(self.db, sid), {"model": "opus", "effort": "high"})   # a Resume takes it

    def test_a_tier_picked_during_a_move_wins_and_an_unknown_status_holds(self):
        from unittest import mock
        later = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp() + 60
        res = self.launch(tier="light")
        sid = res["session_id"]
        self.come_alive(res)
        with self.db as conn:
            conn.execute("UPDATE sessions SET activity_at='2027-01-01T00:00:00Z' WHERE session_id=?", (sid,))
        real_end = control.end
        def end_then_pick(*a, **k):                                               # Premium picked while it ends
            out = real_end(*a, **k)
            tiers.record(self.db, sid, "premium", "opus", "max")
            tiers._pending(self.db, sid, True)
            return out
        with mock.patch.object(control, "end", end_then_pick):
            tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, sid, "hard", later)
        self.assertEqual((self.a.last_resume["model"], self.a.last_resume["effort"]), ("opus", "max"))
        self.a.live = lambda: {self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (sid,))[0][0]:
                               mock.Mock(activity=None)}                          # a status word Nightdesk does not know
        res2 = self.launch(name="other", tier="light")
        self.come_alive(res2)
        with self.db as conn:
            conn.execute("UPDATE sessions SET activity_at='2027-01-01T00:00:00Z' WHERE session_id=?", (res2["session_id"],))
        asid2 = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (res2["session_id"],))[0][0]
        self.a.live = lambda: {asid2: mock.Mock(activity=None)}
        out = tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res2["session_id"], "hard", later)
        self.assertEqual(out["why"], "busy")
        self.a.live = lambda: {}                                                   # its status file cannot be read
        out = tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, res2["session_id"], "normal", later)
        self.assertEqual(out["why"], "busy")

    def test_mail_waiting_at_the_last_check_holds_the_move(self):
        from unittest import mock
        later = datetime(2027, 1, 1, tzinfo=timezone.utc).timestamp() + 60
        res = self.launch(tier="light")
        sid = res["session_id"]
        pane = self.come_alive(res)
        with self.db as conn:
            conn.execute("UPDATE sessions SET activity_at='2027-01-01T00:00:00Z' WHERE session_id=?", (sid,))
        real = tiers._why_wait
        calls = []
        def first_clear_then_mail(*a, **k):                                        # mail arrives after the first check
            calls.append(1)
            if len(calls) == 2:
                with self.db as conn:
                    conn.execute("INSERT INTO messages(ts, sender, to_session_id, kind, text, state)"
                                 " VALUES ('t', 'owner', ?, 'reply', 'hello', 'queued')", (sid,))
            return real(*a, **k)
        with mock.patch.object(tiers, "_why_wait", first_clear_then_mail):
            out = tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, sid, "hard", later)
        self.assertEqual((out["applied"], out["why"]), ("after this turn", "mail is waiting for it"))
        self.assertIsNotNone(procs.proc_start(pane.pid))                            # not ended

    def test_two_starts_racing_never_open_a_second_copy(self):
        from unittest import mock
        res = self.launch(tier="light")
        sid = res["session_id"]
        self.ended(sid)
        real = control.starting_panes
        def another_start_claims_first(*a, **k):                                   # a Resume click lands meanwhile
            with self.db as conn:
                conn.execute("UPDATE sessions SET status='starting' WHERE session_id=?", (sid,))
            return real(*a, **k)
        with mock.patch.object(control, "starting_panes", another_start_claims_first):
            with self.assertRaises(control.Refused) as cm:
                control.resume(self.db, self.data, self.tmux, self.a, self.settings, sid)
        self.assertIn("second copy", str(cm.exception))
        self.assertEqual(self.tmux.panes(), [])                                    # nothing was started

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

    def test_a_switch_passes_its_flags_once_and_a_later_resume_passes_none(self):
        res = self.launch(tier="light")
        sid = res["session_id"]
        self.ended(sid)
        tiers.switch(self.db, self.data, self.tmux, self.a, self.settings, sid, "hard", 0)
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, sid)        # the owner's own Resume
        self.assertEqual((self.a.last_resume["model"], self.a.last_resume["effort"]), ("opus", "high"))
        self.ended(sid)
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, sid)        # any later start
        self.assertNotIn("model", self.a.last_resume)                             # Claude keeps it, and any /model
        self.assertEqual(tiers.of(self.db, sid)["tier"], "hard")                  # the card still says so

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
        self.assertEqual(tiers.switch_opts(self.db, sid), {"model": "opus", "effort": "high"})   # a Resume takes it
        self.assertEqual(tiers.apply_pending(self.db, self.data, self.tmux, {"claude": self.a}, self.settings,
                                             later), [])                           # said once, never retried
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
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key=?", (f"tier_pending_{res['session_id']}",)))   # moved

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

    def test_a_refused_night_task_waits_behind_the_others_and_is_never_set_aside(self):
        from nightdesk import clock
        self.settings.tiers = tiers.load({"tiers": {"claude": {"normal": "sonnet ludicrous"}}})
        for name in ("first", "second"):
            clock.add_job(self.db, name=name, kind="night", by="owner", target=str(self.work), text="do it",
                          settings_=self.settings)
        first, second = self.db.query("SELECT * FROM jobs ORDER BY id")
        now = time.time()
        for _ in range(4):                                                         # as often as it likes
            with self.assertRaises(control.Refused):
                clock._start_night(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, first, now)
        self.assertEqual(self.db.query("SELECT enabled FROM jobs WHERE id=?", (first["id"],))[0][0], 1)  # never set aside
        self.assertFalse(self.db.query("SELECT 1 FROM job_runs WHERE job_id=?", (first["id"],)))         # nor "failed"
        row = next(r for r in clock.overview(self.db, now)["night"] if r["id"] == first["id"])
        self.assertEqual(row["health"], "queued")                                  # still Lined up, with Remove
        self.assertIn("effort level", row["refused"])
        self.assertIn("first", clock.night_note_now(self.db))
        self.assertGreater(float(clock.get(self.db, f"night_retry_at:{first['id']}")), now)   # waits its turn
        self.settings.tiers = tiers.load({})
        clock._start_night(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, second, now)
        self.assertEqual(self.a.last["model"], "sonnet")                          # the others go on

    def test_through_the_night_shift_a_refused_task_stays_lined_up_with_its_note(self):
        from unittest import mock
        from nightdesk import clock
        self.settings.tiers = tiers.load({"tiers": {"claude": {"normal": "sonnet ludicrous"}}})
        jid = clock.add_job(self.db, name="first", kind="night", by="owner", target=str(self.work), text="do it",
                            settings_=self.settings)
        now = time.time()
        with mock.patch.object(clock, "night_on", lambda db, now: True), \
                mock.patch.object(clock, "_budget_ok", lambda db, now: (True, "")):
            out = clock.night_shift(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, now)
            self.assertIn("could not start", out)
            self.assertFalse(self.db.query("SELECT 1 FROM job_runs WHERE job_id=?", (jid,)))   # no "failed" run
            row = next(r for r in clock.overview(self.db, now)["night"] if r["id"] == jid)
            self.assertEqual(row["health"], "queued")                              # still under Lined up
            clock.night_shift(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, now + 30)
            self.assertIn("first", clock.night_note_now(self.db))                  # the next tick keeps the reason
            self.settings.tiers = tiers.load({})                                   # fixed: its retry starts it
            clock.night_shift(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, now + 700)
            self.assertNotIn("first", clock.night_note_now(self.db) or "")        # no stale "could not start"

    def test_a_start_that_crashes_shows_its_error_and_waits_like_a_refusal(self):
        from unittest import mock
        from nightdesk import clock
        jid = clock.add_job(self.db, name="crashy", kind="night", by="owner", target=str(self.work), text="do it",
                            settings_=self.settings)
        job = self.db.query("SELECT * FROM jobs WHERE id=?", (jid,))[0]
        now = time.time()
        with mock.patch.object(control, "launch", side_effect=RuntimeError("disk full")):
            clock.fire(self.db, self.data, self.tmux, {"claude": self.a}, self.settings, job, now)
        row = next(r for r in clock.overview(self.db, now)["night"] if r["id"] == jid)
        self.assertEqual(row["health"], "queued")
        self.assertIn("disk full", row["refused"])                                  # the error still shows
        self.assertIn("disk full", clock.night_note_now(self.db))
        self.assertGreater(float(clock.get(self.db, f"night_retry_at:{jid}")), now)  # not retried every tick

    def test_a_night_task_armed_again_is_lined_up_not_last_weeks_result(self):
        from nightdesk import clock
        jid = clock.add_job(self.db, name="weekly", kind="night", by="owner", target=str(self.work), text="do it",
                            settings_=self.settings)
        rid = clock._start_run(self.db, jid, "ok", "Done last week.", now=time.time() - 7 * 86400)
        row = next(r for r in clock.overview(self.db)["night"] if r["id"] == jid)
        self.assertEqual(row["health"], "queued")                                  # enabled: lined up again
        with self.db as conn:
            conn.execute("UPDATE jobs SET enabled=0 WHERE id=?", (jid,))
        row = next(r for r in clock.overview(self.db)["night"] if r["id"] == jid)
        self.assertEqual((row["health"], row["result"]), ("healthy", "Done last week."))

    def test_an_upkeep_task_unticked_before_its_first_night_leaves_the_lists(self):
        from nightdesk import clock
        jid = clock.add_job(self.db, name="upkeep", kind="night", by="owner", target=str(self.work), text="do it",
                            settings_=self.settings)
        clock.put(self.db, f"night_refused:{jid}", "It could not start: x")
        with self.db as conn:
            conn.execute("UPDATE jobs SET enabled=0 WHERE id=?", (jid,))       # what upkeep.save does on an untick
            clock.forget_refusals(conn, jid)
        row = next(r for r in clock.overview(self.db)["night"] if r["id"] == jid)
        self.assertEqual(row["health"], "paused")                              # not Lined up, not Last nights
        self.assertIsNone(clock.night_note_now(self.db))

    def test_a_new_night_task_never_inherits_a_removed_ones_refusals(self):
        from nightdesk import clock
        jid = clock.add_job(self.db, name="old", kind="night", by="owner", target=str(self.work), text="do it",
                            settings_=self.settings)
        clock.put(self.db, f"night_refused:{jid}", "2")
        clock.put(self.db, f"night_retry_at:{jid}", str(time.time() + 600))
        clock.remove_job(self.db, jid)
        new = clock.add_job(self.db, name="new", kind="night", by="owner", target=str(self.work), text="do it",
                            settings_=self.settings)
        self.assertEqual(new, jid)                                                # SQLite gave the id again
        self.assertEqual((clock.get(self.db, f"night_refused:{new}"), clock.get(self.db, f"night_retry_at:{new}")),
                         ("", ""))
        clock.put(self.db, f"night_refused:{new}", "2")
        clock.set_enabled(self.db, new, False)
        clock.set_enabled(self.db, new, True)                                     # turned on again: a fresh start
        self.assertEqual(clock.get(self.db, f"night_refused:{new}"), "")

    def test_a_roles_effort_is_dropped_when_claude_codes_levels_cannot_be_read(self):
        self.a.efforts = lambda: []                                               # `claude --help` failed
        res = self.launch(name="night", role="night")
        self.assertEqual((self.a.last["model"], self.a.last["effort"]), ("sonnet", None))
        row = next(r for r in queries.sessions(self.db)["sessions"] if r["session_id"] == res["session_id"])
        self.assertIn("effort high left out", row["tier_note"])                   # said on the card
        with self.assertRaises(control.Refused):                                  # the owner's own effort: refused
            self.launch(name="mine", effort="high")


class GrokTiersTest(TempCase):
    def test_default_on_a_grok_session_keeps_its_model(self):
        from nightdesk.adapters import grok
        a = grok.Adapter(data=self.data, config_dir=self.tmp)
        with self.db as conn:
            ledger.ensure_session(conn, "grok", "g-2", status_if_new="ended", cwd=str(self.tmp))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='g-2'").fetchone()[0]
        tiers.record(self.db, sid, "hard", "grok-4.7", None)
        tiers.switch(self.db, self.data, None, a, Settings(), sid, "light", 0)          # waits for its next start
        tiers.switch(self.db, self.data, None, a, Settings(), sid, "default", 0)        # then cancelled
        self.assertEqual(tiers.resume_opts(self.db, sid, "grok"), {"model": "grok-4.7"})   # the model it runs on

    def test_a_grok_resume_keeps_its_model_and_its_effort(self):
        from nightdesk.adapters import grok
        a = grok.Adapter(data=self.data, config_dir=self.tmp)
        argv = a.resume_argv("0b9f5a52-0000-4000-8000-000000000000", model="grok-4.7", effort="high")
        self.assertEqual(argv[-4:], ["--model", "grok-4.7", "--effort", "high"])
        self.assertNotIn("--effort", a.resume_argv("0b9f5a52-0000-4000-8000-000000000000", model="grok-4.7"))
        tiers.record(self.db, "g-3", "hard", "grok-4.7", "xhigh")
        self.assertEqual(tiers.resume_opts(self.db, "g-3", "grok"), {"model": "grok-4.7", "effort": "xhigh"})

    def test_only_grok_gets_its_model_again_on_resume(self):
        tiers.record(self.db, "g-1", "hard", "grok-4.7", None)
        tiers.record(self.db, "c-1", "hard", "opus", "high")
        self.assertEqual(tiers.resume_opts(self.db, "g-1", "grok"), {"model": "grok-4.7"})   # Grok keeps none
        self.assertEqual(tiers.resume_opts(self.db, "c-1", "claude"), {})                      # Claude keeps its own


class PageSettingsTest(TempCase):
    def test_one_unusable_setting_never_takes_the_others_with_it_and_a_save_keeps_it(self):
        with_foo = tiers.load({"tiers": {"foo": {"light": "foo-1"}}})
        tiers.save_settings(self.db, self.data, {"tiers": {"provider": "foo"}, "roles": {"night": "light"}}, with_foo)
        base = tiers.load({})                                                         # the foo table is gone
        cfg, err = tiers.effective(self.db, base)
        self.assertEqual((cfg["provider"], tiers.role_tier(cfg, "night")), ("claude", "light"))
        self.assertIn("tiers.provider = 'foo' is not used", err)
        self.assertIn("The rest of your settings are", err)
        _, bad = tiers.overlay(base, tiers.page_settings(self.db))
        self.assertEqual([(b["path"], b["value"]) for b in bad], [("tiers.provider", "foo")])
        # the form sends it back unchanged with another change: kept, never a reason to refuse the rest
        tiers.save_settings(self.db, self.data, {"tiers": {"provider": "foo"}, "roles": {"night": "hard"}}, base)
        self.assertEqual(tiers.page_settings(self.db), {"tiers": {"provider": "foo"}, "roles": {"night": "hard"}})
        from nightdesk.control import Refused
        with self.assertRaises(Refused):                                              # a new bad one still refused
            tiers.save_settings(self.db, self.data, {"tiers": {"provider": "foo"}, "roles": {"night": "huge"}}, base)
        tiers.save_settings(self.db, self.data, {"roles": {"night": "hard"}}, base)   # dropped by the owner
        self.assertIsNone(tiers.effective(self.db, base)[1])

    def test_the_model_picker_opens_on_the_agent_that_runs_it(self):
        js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text()
        self.assertIn('r.role === "review2" ? { start: st.review2 }', js)    # rule 9: no reviewer chips; either agent's model
        self.assertIn('{ start: c.primary || "claude" }', js)         # a project's card: its primary agent
        self.assertIn('if (opts.only && cur && cur.provider !== opts.only) cur = null;', js)
        self.assertIn('const CLAUDE_ROLES = ["chief", "support", "night", "quick", "news", "review1"];', js)   # night: Claude
        self.assertIn('onProvider.push(() => { if (!mp.choice()) redraw(); });', js)   # follows New session, untyped
        self.assertIn('(s.tier || (s.tier_model ? "custom" : "tier"))', js)          # a card says custom

    def test_the_form_keeps_an_unused_setting_and_cards_say_what_they_start_on(self):
        js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text()
        self.assertIn('post("/api/models", { settings: withKept(settings()) })', js)
        self.assertIn('"opens in " + p.project + " · " + startsOn(p)', js)
        self.assertIn('+ " · " + startsOn(r)));', js)
        from nightdesk import clock
        with self.db as conn:
            conn.execute("INSERT INTO jobs(name, kind, sched, tier, created_by, created_at)"
                         " VALUES ('t', 'launch', 'manual', 'premium', 'owner', 't')")
        self.assertEqual(clock.overview(self.db)["routines"][0]["tier"], "premium")

    def test_a_save_is_refused_while_config_toml_cannot_be_read(self):
        from nightdesk.control import Refused
        base = tiers.load({})
        tiers.save_settings(self.db, self.data, {"roles": {"night": "normal"}}, base)
        with self.assertRaisesRegex(Refused, "fix config.toml"):                     # the defaults are the base now
            tiers.save_settings(self.db, self.data, {"roles": {"chief": "hard"}}, base, "config.toml: bad line.")
        self.assertEqual(tiers.page_settings(self.db), {"roles": {"night": "normal"}})   # nothing dropped
        tiers.save_settings(self.db, self.data, {}, base, "config.toml: bad line.")   # Use config.toml's still works
        self.assertEqual(tiers.page_settings(self.db), {})
        js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text()
        self.assertIn('if (!d.save_refused) acts.appendChild(btn("Save"', js)
        self.assertIn('if (!d.save_refused && Object.keys(d.saved || {}).length) acts.appendChild(btn("Use config.toml\'s"', js)

    def test_the_page_and_the_help_describe_auto_as_launch_opts_resolves_it(self):
        import subprocess
        js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text()
        start = js.index("const tierWord")
        fns = js[start:js.index("function planCard")]
        out = subprocess.run(["node", "-e", "const shortModel = (m) => m;\n" + fns + "\nconsole.log(JSON.stringify(["
                              "startsOn({tier: null, effort: 'low'}), startsOn({tier: 'default', model: 'sonnet'}),"
                              "startsOn({tier: 'premium', model: 'sonnet'}), startsOn({tier: null}), startsOn({tier: 'default'})]))"],
                             capture_output=True, text=True, timeout=20)
        import json as _json
        self.assertEqual(_json.loads(out.stdout), ["low only", "sonnet only", "Premium sonnet", "Auto", "Default"])
        self.assertEqual(tiers.launch_opts(tiers.load({}), "claude", tier=None, model=None, effort="low", role="night"),
                         (None, None, "low"))                              # what "low only" says
        self.assertNotIn('trow.title = "A model or effort picked below replaces only that half of the tier";', js)
        cli = (Path(__file__).resolve().parent.parent / "nightdesk/cli.py").read_text()
        self.assertIn("with default or no --tier, --model or --effort is used on its own", cli)

    def test_admin_settings_lie_over_config_toml_and_go_back_to_it(self):
        base = tiers.load({"tiers": {"claude": {"normal": "sonnet high"}}})
        self.assertEqual(tiers.effective(self.db, base), (base, None))                # nothing saved: config.toml
        tiers.save_settings(self.db, self.data, {"tiers": {"claude": {"light": "sonnet low"}}, "roles": {"night": "hard"},
                                                 "reviews": {"other_than_author": True}})
        cfg, err = tiers.effective(self.db, base)
        self.assertIsNone(err)
        self.assertEqual(tiers.resolve(cfg, "claude", "light"), ("sonnet", "low"))   # the page's line
        self.assertEqual(tiers.resolve(cfg, "claude", "normal"), ("sonnet", "high"))  # config.toml's kept
        self.assertEqual((tiers.role_tier(cfg, "night"), cfg["other_than_author"]), ("hard", True))
        from nightdesk.control import Refused
        with self.assertRaises(Refused):                                              # checked whole, never kept
            tiers.save_settings(self.db, self.data, {"roles": {"night": "huge"}})
        self.assertEqual(tiers.role_tier(tiers.effective(self.db, base)[0], "night"), "hard")
        withcodex = tiers.load({"tiers": {"codex": {"normal": "m1"}}})              # config.toml's own table
        tiers.save_settings(self.db, self.data, {"tiers": {"provider": "codex"}}, withcodex)
        self.assertEqual(tiers.effective(self.db, withcodex)[0]["provider"], "codex")
        tiers.save_settings(self.db, self.data, {})                                    # Use config.toml's
        self.assertEqual(tiers.effective(self.db, base), (base, None))

    def test_cards_and_timed_starts_saved_before_tiers_keep_no_flag(self):
        import sqlite3
        from nightdesk.db import DB
        path = self.tmp / "old.sqlite"
        DB(path).conn.close()
        c = sqlite3.connect(path)
        for table in ("plans", "jobs"):
            c.execute(f"ALTER TABLE {table} DROP COLUMN tier")            # as before #187
        c.executemany("INSERT INTO plans(name, cwd, model, effort, created_at, started_session_id) VALUES (?,?,?,?,'t',?)",
                      [("bare", "/w", None, None, None), ("opus", "/w", "opus", None, None), ("high", "/w", "", "high", None),
                       ("started", "/w", None, None, "s1")])
        c.executemany("INSERT INTO jobs(name, kind, sched, model, effort, created_by, created_at) VALUES (?,?,?,?,?,'owner','t')",
                      [("bare", "launch", "daily", None, None), ("sonnet", "launch", "daily", "sonnet", None),
                       ("night", "night", "night", None, None)])
        c.commit()
        c.close()
        db = DB(path)
        tier = lambda t: {r["name"]: r["tier"] for r in db.query(f"SELECT name, tier FROM {t}")}
        self.assertEqual(tier("plans"), {"bare": "default", "opus": None, "high": None, "started": None})
        self.assertEqual(tier("jobs"), {"bare": "default", "sonnet": None, "night": None})
        DB(path)                                                          # run again: nothing changes
        self.assertEqual(tier("plans")["bare"], "default")

    def test_the_tier_migration_looks_again_under_the_lock(self):
        import sqlite3
        from unittest import mock
        from nightdesk import db as dbmod
        path = self.tmp / "race.sqlite"
        dbmod.DB(path).conn.close()
        other = sqlite3.connect(path)
        other.execute("ALTER TABLE plans DROP COLUMN tier")
        other.commit()

        class Racing(sqlite3.Connection):       # another process adds it between the first look and the lock
            raced = False

            def execute(self, sql, *a):
                if sql == "BEGIN IMMEDIATE" and not Racing.raced:
                    Racing.raced = True
                    other.execute("ALTER TABLE plans ADD COLUMN tier TEXT")
                    other.commit()
                return super().execute(sql, *a)
        real = sqlite3.connect
        with mock.patch.object(dbmod.sqlite3, "connect", lambda *a, **k: real(*a, factory=Racing, **k)):
            dbmod.DB(path)                                                # no "duplicate column name"
        other.close()
        self.assertTrue(Racing.raced)

    def test_a_save_keeps_the_effort_of_a_line(self):
        # every line has an effort dropdown now, and it always offers the line's own effort (tests/test_model_pick.py)
        from pathlib import Path
        js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text()
        self.assertIn('[mi.value.trim(), es.value].filter(Boolean).join(" ")', js)
        self.assertIn("effortField(a, m0 || \"\", e0 || \"\")", js)

    def test_only_the_page_writes_the_models_settings_or_a_projects_tier(self):
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent / "nightdesk"
        for name in ("save_settings", "save_project_tier"):
            callers = [p.name for p in root.rglob("*.py") if re.search(rf"tiers\.{name}\b", p.read_text())]
            self.assertEqual(callers, ["server.py"], name)

    def test_a_projects_tier_comes_before_the_roles_and_never_for_the_chief(self):
        d = tiers.load({})
        opts = lambda **kw: tiers.launch_opts(d, "claude", **{"tier": None, "model": None, "effort": None, **kw})
        self.assertEqual(opts(role="night", project="hard"), ("hard", "opus", "high"))
        self.assertEqual(opts(role="project", project="default"), (None, None, None))
        self.assertEqual(opts(role="chief", project="hard"), (None, None, None))      # the chief: its own role
        self.assertEqual(opts(role="project", project="hard", tier="light"), ("light", "haiku", None))   # named wins
        from nightdesk.control import Refused
        with self.assertRaises(Refused):
            tiers.save_project_tier(self.db, self.data, str(self.tmp), "huge")
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, 't')", (str(self.tmp),))
        tiers.save_project_tier(self.db, self.data, str(self.tmp), "hard")
        self.assertEqual(tiers.project_tier(self.db, str(self.tmp)), "hard")
        tiers.save_project_tier(self.db, self.data, str(self.tmp), None)
        self.assertIsNone(tiers.project_tier(self.db, str(self.tmp)))


class DefaultShownTest(unittest.TestCase):
    """What "Default" (no flag) starts each agent on, read from the agent's own settings (owner item 715)."""

    def setUp(self):
        import json
        self.json = json
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        from unittest import mock
        env = mock.patch.dict(os.environ)                   # a machine that exports ANTHROPIC_MODEL changes nothing
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("ANTHROPIC_MODEL", None)

    def claude(self, settings=None, catalogue=("claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6"), side=()):
        from nightdesk.adapters import claude
        d = self.tmp / "dotclaude"
        (d / "cache" / "model-catalog").mkdir(parents=True, exist_ok=True)
        (d / "cache" / "model-catalog" / "x-cc.json").write_text(self.json.dumps(
            {"catalog": {"config": {"models": [{"id": m, "section": "main"} for m in catalogue]
                                    + [{"id": m, "section": "more"} for m in side]}}}))
        (d / "settings.json").unlink(missing_ok=True)
        if settings is not None:
            (d / "settings.json").write_text(self.json.dumps(settings))
        return claude.Adapter(config_dir=d)

    def test_claude_names_its_settings_model_and_says_when_effort_is_its_own(self):
        out = tiers.default_shown(None, "claude", self.claude({"model": "opus", "permissions": {"allow": ["x"]}}))
        self.assertEqual(out["label"], "Opus 5.6")                       # the alias as the catalogue's newest Opus
        self.assertIn("Claude Code's own for that model", out["title"])
        out = tiers.default_shown(None, "claude", self.claude({"model": "claude-sonnet-5-6", "effortLevel": "high"}))
        self.assertEqual(out["label"], "Sonnet 5.6 high")
        out = tiers.default_shown(None, "claude", self.claude())          # no settings.json: the plan's default
        self.assertEqual(out["label"], "plan's model")
        self.assertIn("No model is set", out["title"])

    def test_grok_names_its_server_default_and_never_reads_the_sign_in(self):
        from nightdesk.adapters import grok
        d = self.tmp / "dotgrok"
        d.mkdir()
        a = grok.Adapter(data=self.tmp / "data", config_dir=d)
        self.assertEqual(tiers.default_shown(None, "grok", a)["label"], "unknown")     # nothing to read: unknown
        (d / "settings_cache.json").write_text(self.json.dumps(
            {"payload": self.json.dumps({"settings": {"default_model": "grok-9"}}), "signature": "s"}))
        (d / "models_cache.json").write_text(self.json.dumps(
            {"models": {"grok-9": {"info": {"name": "Grok 9", "reasoning_effort": "high"}}}}))
        (d / "auth.json").write_text("not json, and never read")
        opened = []
        real = open
        def watch(path, *a, **k):
            opened.append(str(path))
            return real(path, *a, **k)
        from unittest import mock
        with mock.patch("builtins.open", watch):
            out = tiers.default_shown(None, "grok", a)
        self.assertEqual(out["label"], "Grok 9 high")
        self.assertFalse([p for p in opened if "auth" in p])

    def test_an_odd_file_or_a_failing_read_is_unknown_never_an_error(self):
        from nightdesk.adapters import grok
        d = self.tmp / "dotgrok2"
        d.mkdir()
        (d / "settings_cache.json").write_text(self.json.dumps(
            {"payload": self.json.dumps({"settings": {"default_model": "grok-9"}})}))
        for info in (None, "text", [1]):
            (d / "models_cache.json").write_text(self.json.dumps({"models": {"grok-9": {"info": info}}}))
            self.assertEqual(tiers.default_shown(None, "grok", grok.Adapter(data=self.tmp, config_dir=d))["label"], "grok-9")
        (d / "settings_cache.json").write_text(self.json.dumps({"payload": self.json.dumps(["x"])}))
        self.assertEqual(tiers.default_shown(None, "grok", grok.Adapter(data=self.tmp, config_dir=d))["label"], "unknown")

        class Broken:
            def default_choice(self, **kw):
                raise RuntimeError("boom")
        self.assertEqual(tiers.default_shown(None, "claude", Broken())["label"], "unknown")

    def test_claude_reads_the_environment_then_the_project_then_the_user(self):
        from unittest import mock
        a = self.claude({"model": "opus"})
        proj = self.tmp / "proj"
        (proj / ".claude").mkdir(parents=True)
        out = tiers.default_shown(None, "claude", a, cwd=str(proj))
        self.assertIn("From your user setting", out["title"])
        (proj / ".claude" / "settings.json").write_text(self.json.dumps({"model": "claude-sonnet-5-6"}))
        self.assertEqual(tiers.default_shown(None, "claude", a, cwd=str(proj))["label"], "Sonnet 5.6")
        (proj / ".claude" / "settings.local.json").write_text(self.json.dumps({"model": "claude-opus-5-5"}))
        out = tiers.default_shown(None, "claude", a, cwd=str(proj))
        self.assertEqual(out["label"], "Opus 5.5")
        self.assertIn("this project's settings.local.json", out["title"])
        self.assertEqual(tiers.default_shown(None, "claude", a)["label"], "Opus 5.6")          # no folder: the user's
        with mock.patch.dict(os.environ, {"ANTHROPIC_MODEL": "claude-sonnet-5-6"}):
            out = tiers.default_shown(None, "claude", a, cwd=str(proj))
        self.assertEqual(out["label"], "Sonnet 5.6")
        self.assertIn("ANTHROPIC_MODEL", out["title"])

    def test_the_newest_main_model_names_an_alias_and_env_in_settings_is_said_not_guessed(self):
        a = self.claude({"model": "opus"}, catalogue=("claude-opus-5", "claude-opus-5-5", "claude-opus-4-8", "claude-opus-5-6"),
                        side=("claude-opus-9-9",))
        out = tiers.default_shown(None, "claude", a)
        self.assertEqual(out["label"], "Opus 5.6")                             # by version, main models only
        self.assertIn("today Opus 5.6", out["title"])
        self.assertIn("A project's .claude settings or an env override can change this.", out["title"])
        out = tiers.default_shown(None, "claude", self.claude({"model": "claude-opus-5-5"}))
        self.assertNotIn("today", out["title"])                                # a full id needs no "today"
        for env in ({"ANTHROPIC_MODEL": "x"}, {"ANTHROPIC_DEFAULT_OPUS_MODEL": "y"}):
            out = tiers.default_shown(None, "claude", self.claude({"model": "opus", "env": env}))
            self.assertEqual(out["label"], "set by env in settings.json")
        out = tiers.default_shown(None, "claude", self.claude({"model": "opus", "env": {"OTHER": "1"}}))
        self.assertEqual(out["label"], "Opus 5.6")

    def test_each_role_shows_what_it_really_runs_on_default(self):
        from nightdesk import news, quick
        a = self.claude({"model": "opus"}, catalogue=("claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"))
        out = tiers.role_defaults(None, {"claude": a})
        self.assertEqual((out["quick"]["label"], out["news"]["label"]), ("Haiku 5.5", "Sonnet 5.6"))
        self.assertEqual((quick.NO_TIER_MODEL, news.NO_TIER_MODEL), ("haiku", "sonnet"))
        self.assertEqual(out["chief"]["label"], "Opus 5.6")                    # always Claude Code, whatever the provider
        self.assertEqual(out["review1"]["label"], "Opus 5.6")
        self.assertNotIn("project", out)                                       # these follow the agent picked on the page

    def test_the_page_shows_it_beside_each_default_chip(self):
        js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text()
        self.assertIn('c.textContent = d.label ? "Default · " + d.label : "Default"', js)       # New session
        self.assertIn('.join(", ") + ". Hover a Default chip for where it comes from."', js)
        self.assertIn('const dfltOf = (role) => (d.role_defaults || {})[role] || dfl(role === "review2" ? st.review2 : st.provider);', js)
        self.assertIn('(v) => { st.provider = v; relabel(); onProvider.forEach((f) => f()); }', js)                           # redrawn on the agent chip
        self.assertIn('if (v === "default" && x.label) b.textContent = "Default · " + x.label;', js)   # a project's card
        srv = (Path(__file__).resolve().parent.parent / "nightdesk/server.py").read_text()
        self.assertIn('"default": tiers.default_shown(db, name, a)', srv)
        self.assertIn('"defaults": {n: tiers.default_shown(db, n, a) for n, a in adapters.items()}', srv)
        self.assertIn('"role_defaults": tiers.role_defaults(db, adapters)', srv)
        self.assertIn('tiers.default_shown(db, c.get("primary") or "claude", a, cwd=c["cwd"])', srv)


class GrokCatalogueTest(TempCase):
    """Grok's own model list (models_cache.json): offered in dropdowns, each model's efforts checked, the effort sent."""
    CACHE = {"models": {
        "grok-4.7": {"info": {"name": "Grok 4.7", "reasoning_effort": "high", "supports_reasoning_effort": True,
                              "reasoning_efforts": [{"value": v} for v in ("xhigh", "high", "medium", "low")]}},
        "grok-4.5": {"info": {"name": "Grok 4.5", "reasoning_effort": "high",
                              "reasoning_efforts": [{"id": v} for v in ("high", "medium", "low")]}},
        "grok-secret": {"info": {"name": "Hidden", "hidden": True}},
        "grok-plain": {"info": {"supports_reasoning_effort": False, "reasoning_efforts": [{"value": "high"}]}},
        "grok-odd": "not a model"}}

    def adapter(self, cache=CACHE):
        import json
        from nightdesk.adapters import grok
        d = self.tmp / "dotgrok"
        d.mkdir(exist_ok=True)
        if cache is not None:
            (d / "models_cache.json").write_text(json.dumps(cache) if not isinstance(cache, str) else cache)
        return grok.Adapter(data=self.data, config_dir=d)

    def test_it_lists_grok_s_models_and_each_one_s_efforts(self):
        a = self.adapter()
        self.assertEqual([m["id"] for m in a.models()], ["grok-4.7", "grok-4.5", "grok-plain"])   # hidden left out
        self.assertEqual(a.models()[0]["label"], "Grok 4.7")
        self.assertEqual(a.models()[2]["label"], "grok-plain")                                   # no name: its id
        self.assertEqual(a.efforts(), ["low", "medium", "high", "xhigh"])                        # lowest first
        self.assertEqual(a.efforts_for("grok-4.5"), ["low", "medium", "high"])
        self.assertEqual(a.efforts_for("grok-plain"), [])                                        # takes none
        self.assertIsNone(a.efforts_for("grok-9"))
        self.assertEqual(a.effort_default("grok-4.7"), "high")

    def test_an_unreadable_list_offers_and_checks_nothing(self):
        for cache in (None, "not json", {"models": ["x"]}, {"nothing": 1}):
            with self.subTest(cache=cache):
                a = self.adapter(cache)
                (a.config_dir / "models_cache.json").unlink(missing_ok=True) if cache is None else None
                self.assertEqual((a.models(), a.efforts()), ([], []))
                self.assertEqual(tiers.check_custom({"grok": a}, "grok:grok-9"), "grok:grok-9")

    def test_a_model_of_its_own_is_checked_against_that_model_s_efforts(self):
        ad = {"grok": self.adapter()}
        self.assertEqual(tiers.check_custom(ad, "grok:grok-4.7 xhigh"), "grok:grok-4.7 xhigh")
        with self.assertRaisesRegex(tiers.TierError, "Model 'grok-4.5' takes no effort 'xhigh' \\(it takes low, medium, high\\)"):
            tiers.check_custom(ad, "grok:grok-4.5 xhigh")
        with self.assertRaisesRegex(tiers.TierError, "not one grok lists"):
            tiers.check_custom(ad, "grok:grok-9")

    def test_the_runner_passes_the_effort_to_grok(self):
        import argparse
        from nightdesk import grok_runner
        a = argparse.Namespace(grok="grok", cwd=str(self.tmp), session_id="s", model="grok-4.7", effort="xhigh",
                               permission_mode=None, deny=[])
        r = grok_runner.Runner.__new__(grok_runner.Runner)
        r.a, r.transcript = a, str(self.tmp / "none.jsonl")
        argv = r.argv("hello")
        self.assertEqual(argv[argv.index("--reasoning-effort") + 1], "xhigh")
        a.effort = None
        self.assertNotIn("--reasoning-effort", r.argv("hello"))
        launch = self.adapter().launch_argv("0b9f5a52-0000-4000-8000-000000000000", name="g", model="grok-4.7", effort="low")
        self.assertEqual(launch[-4:], ["--model", "grok-4.7", "--effort", "low"])
