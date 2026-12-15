"""The long-lived Claude token: read inside the session's own process, never on a command line."""
import os
import subprocess
import sys

from nightdesk import claude_token, with_token
from nightdesk.paths import REPO
from tests.util import TempCase

FAKE = "made-up-test-value-for-a-token-0000000000"     # not a real token


class TokenTest(TempCase):
    def setUp(self):
        super().setUp()
        self.file = self.config / "claude-token"

    def put(self, text, mode=0o600):
        self.file.write_text(text)
        os.chmod(self.file, mode)

    def test_the_file_must_be_ours_private_and_one_token(self):
        self.assertEqual(with_token.read_token(str(self.file)), (None, "there is no token file"))
        self.put(FAKE + "\n")
        self.assertEqual(with_token.read_token(str(self.file)), (FAKE, None))
        for mode in (0o640, 0o604, 0o644):
            os.chmod(self.file, mode)
            token, why = with_token.read_token(str(self.file))
            self.assertIsNone(token)
            self.assertIn("mode 600", why)
        for junk in ("two words here and more", "Your token: " + FAKE, "x" * 10, "ünïcode-" + "a" * 30):
            self.put(junk)
            token, why = with_token.read_token(str(self.file))
            self.assertIsNone(token, junk)
            self.assertNotIn(junk[:8], why)              # the reason never repeats the file's content
        real = self.tmp / "elsewhere"
        real.write_text(FAKE)
        os.chmod(real, 0o600)
        self.file.unlink()
        self.file.symlink_to(real)
        self.assertIsNone(with_token.read_token(str(self.file))[0])            # a link is refused
        self.file.unlink()
        self.file.mkdir()
        self.assertIsNone(with_token.read_token(str(self.file))[0])

    def test_without_a_file_sessions_start_exactly_as_before(self):
        argv = ["claude", "--resume", "abc"]
        self.assertEqual(claude_token.wrap(argv), argv)
        self.assertEqual(claude_token.state(), {"path": str(self.file), "set": False, "problem": None})

    def test_with_a_file_the_command_names_the_file_never_the_token(self):
        self.put(FAKE)
        argv = claude_token.wrap(["claude", "--session-id", "abc", "--name=x"])
        self.assertEqual(argv[1:], ["-I", str(REPO / "nightdesk" / "with_token.py"), str(self.file), "--",
                                    "claude", "--session-id", "abc", "--name=x"])
        self.assertNotIn(FAKE, " ".join(argv))
        self.assertEqual(claude_token.state(), {"path": str(self.file), "set": True, "problem": None})
        os.chmod(self.file, 0o644)
        self.assertFalse(claude_token.state()["set"])
        self.assertNotIn(FAKE, repr(claude_token.state()))

    def run_wrapped(self):
        probe = "import os; v = os.environ.get('CLAUDE_CODE_OAUTH_TOKEN'); print('match' if v == %r else ('none' if v is None else 'other'))" % FAKE
        return subprocess.run([sys.executable, "-I", str(claude_token.WRAPPER), str(self.file), "--", sys.executable, "-c", probe],
                              capture_output=True, text=True, timeout=20, env={k: v for k, v in os.environ.items()
                                                                                 if k != "CLAUDE_CODE_OAUTH_TOKEN"})

    def test_the_wrapper_hands_the_token_to_the_command_it_becomes(self):
        self.put(FAKE)
        r = self.run_wrapped()
        self.assertEqual((r.returncode, r.stdout.strip(), r.stderr), (0, "match", ""))
        os.chmod(self.file, 0o644)                    # unusable: it still starts, without it, and says why
        r = self.run_wrapped()
        self.assertEqual(r.stdout.strip(), "none")
        self.assertIn("starting without the long-lived Claude token", r.stderr)
        self.assertNotIn(FAKE, r.stderr)

    def test_every_session_start_goes_through_the_wrapper(self):
        for f, n in (("control.py", 2), ("standing.py", 1)):
            src = (REPO / "nightdesk" / f).read_text()
            self.assertEqual(src.count("tmux.new_session("), n, f)
            self.assertEqual(src.count("claude_token.wrap("), n, f)
        # The token variable is a CLAUDE_CODE_* marker, so it never reaches tmux or a nested launch.
        from nightdesk import tmuxctl
        os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = FAKE
        try:
            self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", tmuxctl.clean_env())
        finally:
            del os.environ["CLAUDE_CODE_OAUTH_TOKEN"]
        wrapper = (REPO / "nightdesk" / "with_token.py").read_text()
        self.assertNotIn("import nightdesk", wrapper)       # stdlib only: it runs with -I
        self.assertNotIn("open(path, \"w", wrapper)
