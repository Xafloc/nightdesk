"""tmux tests run on a throwaway socket, never the real one, and launch `sleep`, never an agent."""
import os
import shutil
import time
import unittest

from nightdesk import config, registry, standing, tmuxctl
from tests.util import TempCase


class FakeAdapter:
    name = "claude"

    def __init__(self):
        self.running = {}

    def live(self):
        return self.running

    def resume_argv(self, asid, name=None, remote_control=True):
        return ["sleep", "300"]


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class TmuxTest(TempCase):
    def setUp(self):
        super().setUp()
        self.tmux = tmuxctl.Tmux(f"nd-test-{os.getpid()}")
        self.assertNotEqual(self.tmux.socket, tmuxctl.DEFAULT_SOCKET)

    def tearDown(self):
        self.tmux.kill_server()
        super().tearDown()

    def test_launch_list_kill(self):
        name = tmuxctl.session_name("My Project.v2: test")
        self.assertEqual(name, "nd-My-Project-v2-test")
        self.tmux.new_session(name, str(self.tmp), ["sleep", "300"], env={"NIGHTDESK_SESSION_NAME": "x y"})
        self.assertTrue(self.tmux.has(name))
        self.assertFalse(self.tmux.has("nd-My"))            # exact match only, never a prefix
        for _ in range(40):                                  # the pane reports 'tmux' until exec finishes
            panes = [p for p in self.tmux.panes() if p.session == name]
            if panes and panes[0].command == "sleep":
                break
            time.sleep(0.05)
        self.assertEqual((len(panes), panes[0].command, panes[0].dead), (1, "sleep", False))
        self.tmux.kill_session(name)
        self.assertFalse(self.tmux.has(name))

    def test_a_prompt_is_never_parsed_by_a_shell(self):
        marker = self.tmp / "pwned"
        self.tmux.new_session("nd-inject", str(self.tmp), ["sleep", f"300; touch {marker}"])
        time.sleep(0.5)
        self.assertFalse(marker.exists())

    def test_restore_starts_only_what_is_not_running(self):
        a = FakeAdapter()
        standing.add(self.db, "claude", "id-one", "one", str(self.tmp))
        standing.add(self.db, "claude", "id-two", "two", str(self.tmp))
        standing.add(self.db, "claude", "id-gone", "gone", str(self.tmp / "missing"))
        a.running = {"id-two": type("I", (), {"pid": 4242})()}
        res = {r["name"]: r["action"] for r in standing.restore(self.db, self.tmux, {"claude": a}, log=lambda m: None)}
        self.assertEqual(res, {"one": "started", "two": "running", "gone": "failed"})
        self.assertTrue(self.tmux.has("nd-one"))
        self.assertFalse(self.tmux.has("nd-two"))
        again = {r["name"]: r["action"] for r in standing.restore(self.db, self.tmux, {"claude": a}, log=lambda m: None)}
        self.assertEqual(again["one"], "running")           # never a second copy

    def test_restore_gives_up_after_repeated_failures(self):
        a = FakeAdapter()
        standing.add(self.db, "claude", "id-one", "one", str(self.tmp))
        for _ in range(standing.MAX_ATTEMPTS):
            standing.restore(self.db, self.tmux, {"claude": a}, log=lambda m: None)
            self.tmux.kill_session("nd-one")
        res = standing.restore(self.db, self.tmux, {"claude": a}, log=lambda m: None)
        self.assertEqual(res[0]["action"], "gave_up")


class SafetyTest(unittest.TestCase):
    def test_env_markers_are_scrubbed(self):
        env = registry.scrubbed_env({"CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli", "CLAUDE_PID": "1",
                                     "CLAUDE_CONFIG_DIR": "/keep", "PATH": "/bin", "ANTHROPIC_API_KEY": "k"})
        self.assertEqual(sorted(env), ["ANTHROPIC_API_KEY", "CLAUDE_CONFIG_DIR", "PATH"])

    def test_refuses_to_listen_beyond_this_machine(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            Path(d, "config.toml").write_text('[server]\nhost = "0.0.0.0"\n')
            with self.assertRaises(SystemExit):
                config.load(Path(d))


if __name__ == "__main__":
    unittest.main()
