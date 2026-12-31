"""Claude Code's own default model from Admin, Models (owner item 725): only the model line, backed up, atomic."""
import json
import os
import re
from pathlib import Path

from nightdesk import claude_default
from nightdesk.adapters import claude
from nightdesk.control import Refused
from tests.util import TempCase

ORIGINAL = ('{\n  "env": {"model": "keep-me", "X": "1"},\n  "model": "opus",\n'
            '  "permissions": {"allow": ["Bash(ls:*)"]},   "theme":"dark",\n  "note": "caf\\u00e9 ✓"\n}\n')


class ClaudeDefaultTest(TempCase):
    def setUp(self):
        super().setUp()
        self.cfg = self.tmp / "dotclaude"
        (self.cfg / "cache" / "model-catalog").mkdir(parents=True)
        (self.cfg / "cache" / "model-catalog" / "x-cc.json").write_text(json.dumps(
            {"catalog": {"config": {"models": [{"id": m, "section": "main"} for m in
                                               ("claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6")]}}}))
        self.settings = self.cfg / "settings.json"
        self.settings.write_text(ORIGINAL)
        os.chmod(self.settings, 0o640)
        self.a = claude.Adapter(config_dir=self.cfg)

    def test_only_the_top_level_model_changes_and_every_other_byte_stays(self):
        new = claude_default.with_model(ORIGINAL, "claude-opus-5-5")
        self.assertEqual(new, ORIGINAL.replace('"model": "opus"', '"model": "claude-opus-5-5"'))
        self.assertIn('"env": {"model": "keep-me"', new)                       # a nested "model" is never matched
        no_model = '{"theme": "dark",\n "a": [1, {"model": 2}]}'
        added = claude_default.with_model(no_model, "claude-opus-5-5")
        self.assertEqual(json.loads(added), {"model": "claude-opus-5-5", "theme": "dark", "a": [1, {"model": 2}]})
        self.assertTrue(added.endswith(no_model[1:]))                           # the rest exactly as it was
        self.assertEqual(json.loads(claude_default.with_model("{}", "x")), {"model": "x"})
        for text in ('{"model": "x", "b": 1}', '{"b": 1, "model": "x"}', '{"model": "x"}'):
            out = claude_default.with_model(text, None)                          # undo of a model that was not there
            self.assertNotIn("model", json.loads(out))
        with self.assertRaises(ValueError):
            claude_default.with_model("[1]", "x")

    def test_set_backs_up_writes_atomically_and_keeps_the_mode(self):
        out = claude_default.set_model(self.db, self.data, self.a, "claude-opus-5-5")
        self.assertTrue(out["changed"])
        self.assertEqual(self.settings.read_text(), ORIGINAL.replace('"opus"', '"claude-opus-5-5"', 1))
        self.assertEqual(os.stat(self.settings).st_mode & 0o777, 0o640)
        backup = Path(out["backup"])
        self.assertEqual(backup.read_text(), ORIGINAL)
        self.assertEqual(os.stat(backup).st_mode & 0o777, 0o600)
        self.assertFalse([p for p in self.cfg.iterdir() if p.name.endswith(".nightdesk")])   # no temp left behind
        self.assertTrue(claude_default.view(self.db, self.a)["can_undo"])
        self.assertEqual(claude_default.view(self.db, self.a)["model"], "claude-opus-5-5")

    def test_only_a_model_claude_code_lists(self):
        for bad in ("claude-opus-9", "opus-ish", "", None, 5):
            with self.assertRaises(Refused):
                claude_default.set_model(self.db, self.data, self.a, bad)
        self.assertEqual(self.settings.read_text(), ORIGINAL)

    def test_undo_puts_the_backup_back_or_only_the_model_line(self):
        claude_default.set_model(self.db, self.data, self.a, "claude-opus-5-5")
        claude_default.undo(self.db, self.data, self.a)
        self.assertEqual(self.settings.read_text(), ORIGINAL)                    # unchanged since: exactly as it was
        with self.assertRaises(Refused):
            claude_default.undo(self.db, self.data, self.a)                      # nothing more to undo
        claude_default.set_model(self.db, self.data, self.a, "claude-opus-5-5")
        later = self.settings.read_text().replace('"theme":"dark"', '"theme":"light"')   # Claude Code wrote since
        self.settings.write_text(later)
        out = claude_default.undo(self.db, self.data, self.a)
        self.assertIn("the rest was kept", out["how"])
        self.assertEqual(self.settings.read_text(), later.replace('"claude-opus-5-5"', '"opus"', 1))

    def test_a_link_is_followed_and_stays_a_link(self):
        real = self.tmp / "dotfiles-settings.json"
        real.write_text(ORIGINAL)
        self.settings.unlink()
        self.settings.symlink_to(real)
        claude_default.set_model(self.db, self.data, self.a, "claude-sonnet-5-6")
        self.assertTrue(self.settings.is_symlink())
        self.assertEqual(json.loads(real.read_text())["model"], "claude-sonnet-5-6")

    def test_a_change_meanwhile_is_never_overwritten(self):
        before = self.settings.read_bytes()
        self.settings.write_text(ORIGINAL.replace("dark", "light"))
        with self.assertRaises(Refused):
            claude_default._write(self.settings, b"{}", before)
        self.assertIn("light", self.settings.read_text())

    def test_only_the_page_writes_it(self):
        root = Path(__file__).resolve().parent.parent / "nightdesk"
        for name in ("set_model", "undo"):
            callers = [p.name for p in root.rglob("*.py") if re.search(rf"claude_default\.{name}\b", p.read_text())]
            self.assertEqual(callers, ["server.py"], name)
        js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text()
        self.assertIn("Changing it here changes Claude Code's default outside Nightdesk too", js)

    def test_undo_never_overwrites_a_model_chosen_since(self):
        claude_default.set_model(self.db, self.data, self.a, "claude-opus-5-5")
        mine = self.settings.read_text().replace('"claude-opus-5-5"', '"claude-sonnet-5-6"', 1)   # /model since
        self.settings.write_text(mine)
        with self.assertRaisesRegex(Refused, "leaves it alone"):
            claude_default.undo(self.db, self.data, self.a)
        self.assertEqual(self.settings.read_text(), mine)
        self.assertFalse(claude_default.view(self.db, self.a)["can_undo"])     # nothing of ours left to undo

    def test_backups_are_private_from_the_first_byte_and_never_share_a_name(self):
        from unittest import mock
        folder = self.data / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        os.chmod(folder, 0o755)
        old = os.umask(0)                                                       # a permissive umask changes nothing
        try:
            with mock.patch.object(claude_default.time, "strftime", return_value="20270101-000000"):
                one = claude_default.set_model(self.db, self.data, self.a, "claude-opus-5-5")["backup"]
                two = claude_default.set_model(self.db, self.data, self.a, "claude-sonnet-5-6")["backup"]
        finally:
            os.umask(old)
        self.assertNotEqual(one, two)                                           # never the same name
        self.assertFalse(Path(one).exists())                                    # only the one Undo points to is kept:
        self.assertIn('"claude-opus-5-5"', Path(two).read_text())               # old copies may hold rotated keys
        self.assertEqual(os.stat(two).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)

    def test_a_file_the_system_refuses_is_said_in_words(self):
        claude_default.set_model(self.db, self.data, self.a, "claude-opus-5-5")
        self.settings.unlink()
        self.settings.symlink_to(self.tmp / "gone.json")                        # a broken link
        with self.assertRaisesRegex(Refused, "could not be read or written"):
            claude_default.undo(self.db, self.data, self.a)

    def test_an_odd_old_value_is_put_back_exactly(self):
        self.settings.write_text('{"model": null, "theme": "dark"}')
        claude_default.set_model(self.db, self.data, self.a, "claude-opus-5-5")
        self.settings.write_text(self.settings.read_text().replace('"dark"', '"light"'))   # changed since
        claude_default.undo(self.db, self.data, self.a)
        self.assertEqual(self.settings.read_text(), '{"model": null, "theme": "light"}')

    def test_the_page_names_the_real_file_and_what_overrides_it(self):
        js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text()
        self.assertIn('"Claude Code\'s own default model, from " + cd.path', js)
        self.assertIn("unless a project's own settings or ANTHROPIC_MODEL name another", js)

    def test_an_alias_can_be_set_so_the_default_follows_new_models(self):
        claude_default.set_model(self.db, self.data, self.a, "claude-opus-5-5")
        claude_default.set_model(self.db, self.data, self.a, "opus")
        self.assertEqual(json.loads(self.settings.read_text())["model"], "opus")
        self.assertEqual(claude_default.view(self.db, self.a)["choices"][:3], ["haiku", "sonnet", "opus"])
        self.assertEqual(len(list((self.data / "backups").glob("claude-settings.*.json"))), 1)
        js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text()
        self.assertIn("Set and Undo reload this form: save other changes here first.", js)

    def test_a_backup_goes_when_nothing_points_to_it(self):
        from unittest import mock
        backups = lambda: list((self.data / "backups").glob("claude-settings.*.json"))
        claude_default.set_model(self.db, self.data, self.a, "claude-opus-5-5")
        claude_default.undo(self.db, self.data, self.a)
        self.assertEqual(backups(), [])                                         # undone: no copy left
        claude_default.set_model(self.db, self.data, self.a, "claude-opus-5-5")
        self.settings.write_text(self.settings.read_text().replace('"claude-opus-5-5"', '"claude-sonnet-5-6"', 1))
        with self.assertRaisesRegex(Refused, "its backup is removed"):
            claude_default.undo(self.db, self.data, self.a)
        self.assertEqual(backups(), [])                                         # refused, record dropped: copy gone
        real_write = claude_default._write
        def racing(real, data, expect):                                         # Claude Code wrote it meanwhile
            real.write_text(real.read_text() + " ")
            return real_write(real, data, expect)
        with mock.patch.object(claude_default, "_write", racing), self.assertRaises(Refused):
            claude_default.set_model(self.db, self.data, self.a, "claude-opus-5-6")
        self.assertEqual(backups(), [])                                         # nothing changed: no orphan copy

    def test_the_refusal_names_every_alias(self):
        with self.assertRaisesRegex(Refused, "haiku, sonnet, opus, fable"):
            claude_default.set_model(self.db, self.data, self.a, "nope")
