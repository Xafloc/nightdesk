"""Plugins from a session's window: Claude Code does the installing; Nightdesk checks the ask."""
import unittest

from nightdesk import control, ledger, plugins, tmuxctl
from tests.util import TempCase


class FakeClaude:
    def __init__(self):
        self.calls, self.markets = [], [{"name": "claude-plugins-official"}]
        self.installed = [{"id": "docs-kit@docs-kit-marketplace", "scope": "user", "enabled": True, "version": "0.4.1"},
                          {"id": "other@claude-plugins-official", "scope": "local", "enabled": True, "projectPath": "/elsewhere"}]

    def plugin_catalog(self):
        return {"installed": self.installed,
                "available": [{"pluginId": "lint-helper@claude-plugins-official", "description": "Lints things", "installCount": 9},
                              {"pluginId": "lint-pro@claude-plugins-official", "description": "Lints more", "installCount": 90}]}

    def marketplaces(self):
        return self.markets

    def marketplace_add(self, source):
        self.calls.append(("market", source))
        self.markets.append({"name": "govkit-marketplace"})
        return True, "Added."

    def plugin_action(self, action, plugin, scope, cwd):
        self.calls.append((action, plugin, scope, cwd))
        return True, "Done."


class PluginsTest(TempCase):
    def setUp(self):
        super().setUp()
        plugins._cache["data"] = None
        self.c = FakeClaude()
        with self.db as conn:
            self.sid, _ = ledger.ensure_session(conn, "claude", "a", cwd="/work/site", turns=1)

    def test_view_shows_what_applies_here_suggestions_and_search(self):
        v = plugins.view(self.db, self.c, self.sid, q="lint")
        self.assertEqual([p["id"] for p in v["installed"] if p["applies"]], ["docs-kit@docs-kit-marketplace"])
        self.assertEqual([r["id"] for r in v["results"]], ["lint-pro@claude-plugins-official", "lint-helper@claude-plugins-official"])
        self.assertEqual(v["suggested"][0]["id"], "govkit@govkit-marketplace")

    def test_a_suggestion_adds_its_marketplace_first(self):
        plugins.act(self.db, self.c, self.sid, "install", "govkit@govkit-marketplace", "user")
        self.assertEqual(self.c.calls, [("market", "techsilon-oss/govkit"), ("install", "govkit@govkit-marketplace", "user", None)])

    def test_project_scopes_run_in_the_sessions_folder(self):
        plugins.act(self.db, self.c, self.sid, "install", "lint-pro@claude-plugins-official", "local")
        self.assertEqual(self.c.calls[-1], ("install", "lint-pro@claude-plugins-official", "local", "/work/site"))

    def test_refusals(self):
        for action, plugin, scope in (("install", "rm -rf /", "user"), ("install", "x@y", "everywhere"),
                                      ("explode", "lint-pro@claude-plugins-official", "user"),
                                      ("install", "unknown@somewhere", "user")):          # not in any catalog
            with self.assertRaises(control.Refused, msg=(action, plugin, scope)):
                plugins.act(self.db, self.c, self.sid, action, plugin, scope)
        with self.assertRaises(control.Refused):
            plugins.act(self.db, self.c, None, "install", "lint-pro@claude-plugins-official", "project")   # no folder
        self.assertEqual([c for c in self.c.calls if c[0] == "market"], [])


class InputTest(unittest.TestCase):
    def test_a_grey_suggestion_is_not_a_draft(self):
        self.assertTrue(tmuxctl.input_is_empty("\x1b[39m❯\xa0\x1b[2myes, push it\x1b[0m\n"))
        self.assertTrue(tmuxctl.input_is_empty("\x1b[38;5;246m❯\xa0\x1b[39m\n"))
        self.assertFalse(tmuxctl.input_is_empty("\x1b[39m❯\xa0half a message\x1b[0m\n"))
        self.assertFalse(tmuxctl.input_is_empty("no input line here"))


class SetupTest(TempCase):
    def test_installed_is_not_set_up_until_the_marker_is_in_the_repo(self):
        repo = self.tmp / "site"
        (repo / ".git").mkdir(parents=True)
        (repo / "web").mkdir()
        st = plugins.setup_state("govkit@govkit-marketplace", str(repo / "web"))    # a subfolder of the repo
        self.assertEqual((st["done"], st["command"], st["root"]), (False, "/govkit-init", str(repo)))
        (repo / "govkit.json").write_text("{}")
        self.assertTrue(plugins.setup_state("govkit@govkit-marketplace", str(repo / "web"))["done"])
        self.assertIsNone(plugins.setup_state("lint-pro@claude-plugins-official", str(repo)))   # nothing to set up

    def test_setup_refusals(self):
        repo = self.tmp / "site"
        (repo / ".git").mkdir(parents=True)
        (repo / "govkit.json").write_text("{}")
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "claude", "s", cwd=str(repo), turns=1)
        with self.assertRaises(control.Refused):
            plugins.set_up(self.db, None, None, sid, "govkit@govkit-marketplace")      # already set up
        with self.assertRaises(control.Refused):
            plugins.set_up(self.db, None, None, sid, "lint-pro@claude-plugins-official")
        with self.assertRaises(control.Refused):
            plugins.type_slash(self.db, None, None, sid, "/x; rm -rf ~")
