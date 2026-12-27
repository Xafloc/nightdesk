"""tmux tests run on a throwaway socket, never the real one, and launch `sleep`, never an agent."""
import os
import shutil
import time
import unittest
from unittest import mock

from nightdesk import config, registry, standing, tmuxctl
from tests.util import TempCase


class FakeAdapter:
    name = "claude"

    def __init__(self):
        self.running = {}

    def live(self):
        return self.running

    name = "claude"

    def resume_argv(self, asid, name=None, remote_control=True, disallowed=None):
        self.last_disallowed = disallowed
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

    def test_restore_never_gives_the_claude_token_to_another_agent(self):
        from nightdesk import standing as st
        from unittest import mock
        st.add(self.db, "grok", "grok-desk", "Grokdesk", str(self.tmp))
        g = FakeAdapter()
        g.name = "grok"
        wrapped = []
        with mock.patch.object(st.claude_token, "wrap", lambda argv, **kw: wrapped.append(argv) or argv):
            st.restore(self.db, self.tmux, {"grok": g}, log=lambda *x: None)
        self.assertEqual(wrapped, [])

    def test_restore_gives_a_desk_every_block_its_launch_had(self):
        from nightdesk import guard, ids, standing as st
        st.add(self.db, "claude", "desk-blocks", "Blocks", str(self.tmp))
        guard.record(self.db, ids.session_id("claude", "desk-blocks"), False, None, str(self.tmp),
                     blocks=["Bash(git push *)"])
        a = FakeAdapter()
        st.restore(self.db, self.tmux, {"claude": a}, log=lambda *x: None)
        self.assertIn("Bash(git push *)", a.last_disallowed)
        for b in guard.CLAUDE_REWRITE:                    # the guard rules, which restore never gave before
            self.assertIn(b, a.last_disallowed)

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


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class ReconnectTest(TempCase):
    """A standing session that lost Remote Control gets /remote-control typed, once, only when safe."""

    def setUp(self):
        super().setUp()
        self.tmux = tmuxctl.Tmux(f"nd-test-{os.getpid()}")
        standing._last_reconnect.clear()

    def tearDown(self):
        self.tmux.kill_server()
        super().tearDown()

    def run_case(self, screen, activity="idle", remote=False):
        out = self.tmp / "typed.txt"
        if out.exists():
            out.unlink()
        name = f"nd-r{len(self.tmux.panes())}"
        self.tmux.new_session(name, str(self.tmp), ["sh", "-c", f"printf '{screen}'; cat > {out}"])
        time.sleep(0.4)
        pane = next(p for p in self.tmux.panes() if p.session == name)
        info = type("I", (), {"pid": pane.pid, "remote_control": remote, "activity": activity})()

        class A:
            name = "claude"
            def live(self):
                return {"conv": info}
        with self.db as conn:
            conn.execute("DELETE FROM standing")
        standing.add(self.db, "claude", "conv", "Desk", str(self.tmp))
        done = standing.reconnect_remote(self.db, self.tmux, {"claude": A()})
        time.sleep(0.9)
        return done, (out.read_text() if out.exists() else "")

    def test_only_when_safe(self):
        lost = "Remote Control disconnected - run /remote-control\\n❯ \\n"
        self.assertEqual(self.run_case(lost), (["Desk"], "/remote-control\n"))
        standing._last_reconnect.clear()
        self.assertEqual(self.run_case(lost, activity="working"), ([], ""))          # busy
        self.assertEqual(self.run_case(lost, remote=True), ([], ""))                 # already connected
        self.assertEqual(self.run_case("all fine\\n❯ \\n"), ([], ""))                # never lost it
        self.assertEqual(self.run_case("Remote Control disconnected\\n❯ half-typed\\n"), ([], ""))   # the owner is typing
        self.assertEqual(self.run_case("Remote Control disconnected\\n❯ 1. Yes\\n  2. No\\n"), ([], ""))  # a dialog
        self.assertEqual(self.run_case(lost)[0], ["Desk"])
        self.assertEqual(self.run_case(lost)[0], [])                                  # not again within ten minutes

    def test_never_for_a_session_on_the_long_lived_token(self):
        lost = "Remote Control disconnected - run /remote-control\\n❯ \\n"
        with mock.patch("nightdesk.procs.env_has", return_value=True):
            self.assertEqual(self.run_case(lost), ([], ""))
        standing._last_reconnect.clear()
        refused = ("Remote Control disconnected\\n❯ /remote-control\\n  ⎿  Remote Control requires a full-scope "
                   "login token. Long-lived tokens are limited\\n❯ \\n")
        with mock.patch("nightdesk.procs.env_has", return_value=None):              # macOS: the screen decides
            self.assertEqual(self.run_case(refused), ([], ""))
        standing._last_reconnect.clear()
        with mock.patch("nightdesk.procs.env_has", return_value=False):             # Linux, off the token: an old
            self.assertEqual(self.run_case(refused)[0], ["Desk"])                    # refusal in the history is not it

    def test_type_command_refuses_anything_but_a_slash_command(self):
        for bad in ("hello", "/x\nrm -rf /"):
            with self.assertRaises(ValueError):
                self.tmux.type_command("%0", bad)
