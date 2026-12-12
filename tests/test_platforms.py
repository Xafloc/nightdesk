import ast
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from nightdesk import cli, platforms

ROOT = Path(__file__).resolve().parent.parent


class Kind(unittest.TestCase):
    def test_names(self):
        self.assertEqual(platforms.kind("linux", "6.1.0-deb12-amd64"), "linux")
        self.assertEqual(platforms.kind("linux", "5.15.153.1-microsoft-standard-WSL2"), "wsl")
        self.assertEqual(platforms.kind("darwin"), "macos")
        self.assertEqual(platforms.kind("win32"), "windows")
        self.assertEqual(platforms.kind("cygwin"), "windows")
        self.assertEqual(platforms.kind("freebsd14"), "other")

    def test_supported(self):
        self.assertTrue(platforms.supported("linux"))
        self.assertTrue(platforms.supported("wsl"))
        self.assertTrue(platforms.supported("macos"))
        for k in ("windows", "other"):
            self.assertFalse(platforms.supported(k))

    def test_this_machine_is_supported(self):
        # The tests run on Linux; the live install must never refuse itself.
        self.assertIsNone(platforms.why_not())


class Refusal(unittest.TestCase):
    def test_sentences(self):
        self.assertIsNone(platforms.why_not("linux"))
        self.assertIsNone(platforms.why_not("macos"))
        win = platforms.why_not("windows")
        self.assertIn("wsl --install", win)
        self.assertIn("docs/PLATFORMS.md", platforms.why_not("other"))

    def test_every_command_refuses_on_windows_but_doctor(self):
        with mock.patch.object(platforms, "kind", return_value="windows"):
            with self.assertRaises(SystemExit) as e:
                cli.main(["live"])
            self.assertIn("WSL2", str(e.exception.code))
            with mock.patch.object(cli, "cmd_doctor") as doctor:
                cli.main(["doctor"])
            doctor.assert_called_once()

    def test_linux_runs_on(self):
        with mock.patch.object(platforms, "kind", return_value="linux"):
            platforms.refuse("serve")

    def test_doctor_lines(self):
        rows = platforms.facts("windows")
        self.assertEqual(rows[0][0], "platform")
        self.assertFalse(rows[0][2])
        mac = dict((n, d) for n, d, _ in platforms.facts("macos"))
        self.assertEqual(mac["host screen"], "Linux only for now")
        self.assertTrue(platforms.facts("linux")[0][2])


class ImportSafety(unittest.TestCase):
    def test_platforms_imports_nothing_posix_only(self):
        tree = ast.parse((ROOT / "nightdesk" / "platforms.py").read_text())
        names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                 for a in n.names} | {n.module.split(".")[0] for n in ast.walk(tree)
                                      if isinstance(n, ast.ImportFrom) and n.module}
        self.assertFalse(names & {"fcntl", "pty", "termios", "pwd", "grp", "resource"}, names)

    def test_cli_does_not_load_the_terminal(self):
        # The refusal must be reachable: the CLI may not pull in pty/termios through term.py.
        out = subprocess.run([sys.executable, "-c",
                              "import sys, nightdesk.cli; print('nightdesk.term' in sys.modules)"],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(out, "False")

    def test_installer_refuses_other_systems(self):
        sh = (ROOT / "install.sh").read_text()
        self.assertLess(sh.index('case "$OS" in'), sh.index("need python3"))
        for word in ("Linux|Darwin)", "MINGW*", "docs/PLATFORMS.md", "launchctl bootstrap"):
            self.assertIn(word, sh)


if __name__ == "__main__":
    unittest.main()
