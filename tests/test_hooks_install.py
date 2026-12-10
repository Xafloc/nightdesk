import json
import unittest

from nightdesk import hooks_install as hi
from tests.util import TempCase

MINE = {
    "model": "x",
    "permissions": {"allow": ["Bash(ls:*)"]},
    "hooks": {
        "Stop": [{"hooks": [{"type": "command", "command": "my-own-stop.sh"}]}],
        "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "guard.sh"}]}],
    },
}


class HooksInstallTest(TempCase):
    def install(self, settings, statusline="python3 /r/hooks/nightdesk_statusline.py"):
        return hi.plan_install(settings, command="python3 /r/hooks/nightdesk_hook.py || true",
                               statusline=statusline)

    def test_install_keeps_everything_else_and_uninstall_restores_it(self):
        after, notes = self.install(MINE)
        self.assertEqual(notes, [])
        self.assertEqual(after["model"], "x")
        self.assertEqual(after["permissions"], MINE["permissions"])
        self.assertEqual(after["hooks"]["PreToolUse"], MINE["hooks"]["PreToolUse"])
        self.assertEqual(after["hooks"]["Stop"][0], MINE["hooks"]["Stop"][0])
        self.assertEqual(len(after["hooks"]["Stop"]), 2)
        self.assertEqual(hi.installed(after)["missing"], [])
        self.assertTrue(hi.installed(after)["statusline"])
        self.assertEqual(hi.plan_uninstall(after), MINE)

    def test_install_twice_is_the_same_as_once(self):
        once, _ = self.install(MINE)
        twice, _ = self.install(once)
        self.assertEqual(once, twice)

    def test_empty_settings_round_trip(self):
        after, _ = self.install({})
        self.assertEqual(hi.plan_uninstall(after), {})

    def test_existing_status_line_is_left_alone(self):
        s = {"statusLine": {"type": "command", "command": "mine.sh"}}
        after, notes = self.install(s)
        self.assertEqual(after["statusLine"], s["statusLine"])
        self.assertEqual(len(notes), 1)
        self.assertEqual(hi.plan_uninstall(after), s)

    def test_strange_shapes_are_refused(self):
        with self.assertRaises(ValueError):
            self.install({"hooks": []})
        with self.assertRaises(ValueError):
            self.install({"hooks": {"Stop": "nope"}})

    def test_write_backs_up_and_keeps_mode(self):
        path = self.tmp / "settings.json"
        path.write_text(json.dumps(MINE))
        path.chmod(0o600)
        after, _ = self.install(MINE)
        backup = hi.write_settings(path, after, self.data / "backups")
        self.assertEqual(json.loads(backup.read_text()), MINE)
        self.assertEqual(hi.read_settings(path), after)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_command_cannot_return_a_blocking_exit_code(self):
        self.assertTrue(hi.hook_command().endswith("|| true"))


if __name__ == "__main__":
    unittest.main()
