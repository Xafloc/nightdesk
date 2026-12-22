"""Call the chief (owner, item 521): ./install.sh --service offers it once at a terminal, and an empty Chief tab has a
Call the chief button. Both install the chief agent from its template when there is neither a desk nor a file."""
import os
import pty
import re
import select
import shutil
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from nightdesk import agents, standing
from tests.test_office import Adapter
from tests.util import TempCase

REPO = Path(__file__).resolve().parent.parent
INSTALL = (REPO / "install.sh").read_text()
JS = (REPO / "web/static/app.js").read_text()


class CallInTest(TempCase):
    def setUp(self):
        super().setUp()
        self.a = Adapter(self.tmp / "claude")
        self.calls = []
        p = mock.patch.object(agents, "call", lambda db, data, tmux, adapter, settings, role:
                              self.calls.append(role) or {"session_id": "s1"})
        p.start()
        self.addCleanup(p.stop)

    def test_no_desk_and_no_file_installs_then_calls(self):
        out = agents.call_in(self.db, self.data, None, self.a, None, "chief")
        self.assertTrue((self.tmp / "claude/agents/chief.md").is_file())
        self.assertEqual(out["installed"], str(self.tmp / "claude/agents/chief.md"))
        self.assertEqual(self.calls, ["chief"])

    def test_an_existing_file_is_kept(self):
        d = self.tmp / "claude/agents"
        d.mkdir(parents=True)
        (d / "chief.md").write_text("mine")
        out = agents.call_in(self.db, self.data, None, self.a, None, "chief")
        self.assertIsNone(out["installed"])
        self.assertEqual((d / "chief.md").read_text(), "mine")
        self.assertEqual(self.calls, ["chief"])

    def test_a_desk_without_a_file_is_only_called(self):
        standing.add(self.db, "claude", "conv-chief", "Chief", str(self.tmp), role="chief")
        self.assertTrue(agents.has_desk(self.db, "chief"))
        out = agents.call_in(self.db, self.data, None, self.a, None, "chief")
        self.assertIsNone(out["installed"])
        self.assertFalse((self.tmp / "claude/agents/chief.md").exists())

    def test_an_unknown_role_is_refused(self):
        from nightdesk import control
        with self.assertRaises(control.Refused):
            agents.call_in(self.db, self.data, None, self.a, None, "no-such-role")
        self.assertEqual(self.calls, [])


class CliTest(TempCase):
    def nd(self, *argv):
        from nightdesk import cli
        with mock.patch.object(cli, "_db", lambda: self.db), mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.tmp)}):
            try:
                cli.main(["desk", *argv])
            except SystemExit as e:
                return e.code
        return 0

    def test_has_says_whether_a_desk_exists(self):
        self.assertEqual(self.nd("chief", "--has"), 1)
        standing.add(self.db, "claude", "conv-chief", "Chief", str(self.tmp), role="chief")
        self.assertEqual(self.nd("chief", "--has"), 0)

    def test_install_waits_for_the_hooks(self):
        with mock.patch.object(agents, "call_in", side_effect=AssertionError("called")):
            code = self.nd("chief", "--install")
        self.assertIn("Install the hooks first", str(code))


class PageTest(unittest.TestCase):
    def test_both_buttons_call_with_install(self):
        fn = JS[JS.index("function callChief()"):JS.index("async function refreshBoard()")]
        self.assertIn('post("/api/desks/chief/call", { install: true })', fn)
        board = JS[JS.index("function drawBoard(v)"):]
        board = board[:board.index('const chalk = el("div", "chalk")')]
        self.assertIn('btn("Call the chief", "tiny primary", () => callChief())', board)
        self.assertNotIn('goTab("admin")', board)                   # no detour through Admin any more
        self.assertIn("runs as a Claude Code session on your plan", board)

    def test_the_server_installs_only_when_asked(self):
        src = (REPO / "nightdesk/server.py").read_text()
        call = src[src.index("async def api_desk_call"):src.index("async def api_board(")]
        self.assertIn('agents.call_in if b.get("install") is True else agents.call', call)


@unittest.skipUnless(shutil.which("sh"), "no sh")
class InstallerTest(TempCase):
    """offer_chief from install.sh, run with a fake nd and claude that log their arguments."""

    def setUp(self):
        super().setUp()
        fn = re.search(r"^offer_chief\(\) \{\n.*?^\}\n", INSTALL, re.M | re.S).group(0)
        (self.tmp / ".venv/bin").mkdir(parents=True)
        self.log = self.tmp / "log"
        nd = self.tmp / ".venv/bin/nd"
        nd.write_text('#!/bin/sh\necho "nd $*" >> "$LOG"\n[ "$3" = --has ] && exit "${HAS:-1}"\nexit 0\n')
        nd.chmod(0o755)
        (self.tmp / "bin").mkdir()
        claude = self.tmp / "bin/claude"
        claude.write_text("#!/bin/sh\nexit 0\n")
        claude.chmod(0o755)
        (self.tmp / "run.sh").write_text("set -eu\n" + fn + "offer_chief\necho done\n")
        self.env = dict(os.environ, LOG=str(self.log), PATH=f"{self.tmp / 'bin'}:/usr/bin:/bin")

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def run_plain(self, **env):
        return subprocess.run(["sh", "run.sh"], cwd=self.tmp, env={**self.env, **env}, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=20)

    def run_tty(self, answer: str) -> str:
        """stdin and stdout on a pseudo-terminal, as a person at a terminal; answer the question once it shows."""
        master, slave = pty.openpty()
        p = subprocess.Popen(["sh", "run.sh"], cwd=self.tmp, env=self.env, stdin=slave, stdout=slave, stderr=slave)
        os.close(slave)
        out, sent, end = b"", False, time.time() + 20
        while time.time() < end:
            r, _, _ = select.select([master], [], [], 0.2)
            if r:
                try:
                    chunk = os.read(master, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                out += chunk
            if not sent and b"[Y/n]" in out:
                os.write(master, answer.encode() + b"\n")
                sent = True
            if p.poll() is not None and not r:
                break
        p.wait(timeout=5)
        os.close(master)
        return out.decode(errors="replace")

    def test_without_a_terminal_it_never_asks_or_calls(self):
        r = self.run_plain()
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("[Y/n]", r.stdout)
        self.assertIn("nd desk chief --install", r.stdout)               # says how to do it later
        self.assertEqual(self.calls(), ["nd desk chief --has"])

    def test_a_chief_desk_means_no_question(self):
        r = self.run_plain(HAS="0")
        self.assertEqual(r.stdout.strip(), "done")
        self.assertEqual(self.calls(), ["nd desk chief --has"])

    def test_enter_at_a_terminal_installs_and_calls(self):
        out = self.run_tty("")
        self.assertIn("[Y/n]", out)
        self.assertEqual(self.calls(), ["nd desk chief --has", "nd desk chief --install"])
        self.assertIn("trust", out)
        self.assertIn("done", out)

    def test_no_at_a_terminal_calls_nothing(self):
        out = self.run_tty("n")
        self.assertEqual(self.calls(), ["nd desk chief --has"])
        self.assertIn("Later:", out)
        self.assertIn("done", out)

    def test_both_service_endings_offer_it_after_the_service_starts(self):
        self.assertEqual(INSTALL.count("\n  offer_chief\n  exit 0"), 2)
        mac = INSTALL[INSTALL.index('= Darwin ]; then\n  # launchd'):]
        self.assertLess(mac.index("launchctl bootstrap"), mac.index("offer_chief"))
        linux = INSTALL[INSTALL.index("need systemctl"):]
        self.assertLess(linux.index("enable --now nightdesk-tmux.service"), linux.index("offer_chief"))


if __name__ == "__main__":
    unittest.main()
