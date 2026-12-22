"""Mail held by a false dialog, and mail held too long: one board line naming why and any background command."""
import os
import shutil
import subprocess
import sys
import time
import unittest

from nightdesk import board, control, held, ledger, mail, procs, tmuxctl
from nightdesk.config import Settings
from tests.test_control import FakeAdapter
from tests.util import TempCase

RULE = "─" * 60
# Lantern's screen on 2026-12-15 (words changed): the owner's earlier message began "Yes", the prompt is empty.
IDLE_AFTER_YES = f"""\
  Want me to commit and push the changes to development?

✻ Worked for 16s · done 4:59 PM

❯ Yes, what do I tell the reviewer?

  Ran 2 shell commands

● I committed and pushed the trimmed file.

✻ Baked for 4s · done 6:28 PM

{RULE} Lantern ─
❯
{RULE}
  Opus 5.5 · ctx 19% · 5h 3%
  ⏵⏵ auto mode on (shift+tab to cycle)
"""
NUMBERED_EARLIER = IDLE_AFTER_YES.replace("❯ Yes, what do I tell the reviewer?", "❯ 1. Fix the login page first")
PERMISSION = f"""\
● Bash(rm -rf build)

{RULE}
 Bash command

   rm -rf build

 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and don't ask again
   3. No, and tell Claude what to do differently (esc)
"""
DRAFT = IDLE_AFTER_YES.replace("❯ \n", "❯ half a sentence the owner typed\n  and its second line\n")


class DialogTest(unittest.TestCase):
    def test_the_owners_earlier_words_are_not_a_dialog(self):
        self.assertTrue(control.DIALOG.search(IDLE_AFTER_YES))           # the old check matched the scrollback
        self.assertFalse(control.dialog_open(IDLE_AFTER_YES))
        self.assertFalse(control.dialog_open(NUMBERED_EARLIER))
        self.assertFalse(control.dialog_open(DRAFT))
        self.assertTrue(control.input_box_at_bottom(IDLE_AFTER_YES))

    def test_a_real_dialog_still_is(self):
        self.assertTrue(control.dialog_open(PERMISSION))
        self.assertFalse(control.input_box_at_bottom(PERMISSION))
        self.assertTrue(control.dialog_open("Allow it?\n❯ Yes\n  No\n"))
        self.assertFalse(control.dialog_open("❯ 1. old option\n" + "output line\n" * 40))   # far up the scrollback


class CommandTest(unittest.TestCase):
    def test_the_command_is_read_out_of_claude_codes_wrapper(self):
        cl = ("/bin/bash -c source /home/x/.claude/shell-snapshots/snapshot-bash-1.sh 2>/dev/null || true && { y; } && "
              "eval 'until ! pgrep -f \"firebase login --reauth\"; do sleep 10; done' < /dev/null && pwd -P >| /tmp/claude-ab-cwd")
        self.assertEqual(held.command_of(cl), 'until ! pgrep -f "firebase login --reauth"; do sleep 10; done')
        quoted = "/bin/bash -c source /h/.claude/shell-snapshots/s.sh && eval 'tr '\"'\"'a'\"'\"' b' && pwd -P >| /tmp/claude-7d-cwd"
        self.assertEqual(held.command_of(quoted), "tr 'a' b")
        self.assertIsNone(held.command_of("node mcp-server.js"))
        self.assertIsNone(held.command_of(None))
        self.assertTrue(held.command_of(cl.replace("sleep 10", "x" * 400)).endswith("…"))
        self.assertEqual((held.span(65), held.span(3 * 3600 + 120), held.span(5 * 86400)), ("1 min", "3 h 02 min", "5 days"))

    def test_children_are_found(self):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            self.assertIn(p.pid, procs.children(os.getpid()))
        finally:
            p.kill()
            p.wait()


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class HeldTest(TempCase):
    def setUp(self):
        super().setUp()
        (self.data / "launches").mkdir()
        self.tmux = tmuxctl.Tmux(f"nd-held-{os.getpid()}")
        self.a = FakeAdapter()
        work = self.tmp / "work"
        work.mkdir()
        self.settings = Settings(launch_roots=(str(self.tmp),), remote_control=False)
        self.work = work

    def tearDown(self):
        self.tmux.kill_server()
        super().tearDown()

    def start(self, argv, activity="idle"):
        self.a.argv = argv
        res = control.launch(self.db, self.data, self.tmux, self.a, self.settings, cwd=str(self.work), name="Lantern")
        pane = next(p for p in self.tmux.panes() if p.session == res["tmux_session"])
        with self.db as conn:
            ledger.open_run(conn, res["session_id"], pane.pid, procs.proc_start(pane.pid), procs.boot_id(), None, "t")
            ledger.set_live(conn, res["session_id"])
            ledger.set_activity(conn, res["session_id"], activity, "t")
        time.sleep(0.4)
        return res["session_id"]

    def test_mail_is_typed_at_an_empty_prompt_with_a_yes_in_the_scrollback(self):
        screen = self.work / "screen.txt"
        screen.write_text(IDLE_AFTER_YES)
        sid = self.start(["sh", "-c", f"cat {screen}; cat > {self.work / 'typed.txt'}"])
        mail.send(self.db, sid, "hello")
        self.assertEqual(mail.deliver(self.db, self.tmux, {"claude": self.a}), 1)

    def test_one_line_after_half_an_hour_naming_the_shell_then_settled(self):
        screen = self.work / "screen.txt"
        screen.write_text(PERMISSION)
        sid = self.start(["sh", "-c", f"cat {screen}; sleep 300"])
        mid = mail.send(self.db, sid, "hello")
        self.assertEqual(mail.deliver(self.db, self.tmux, {"claude": self.a}), 0)    # a real dialog: held
        now = time.time()
        self.assertEqual(held.scan(self.db, self.tmux, {"claude": self.a}, now)["posted"], [])   # too soon
        cmd = "until false; do sleep 10; done"
        orig = held.background_commands
        held.background_commands = lambda pid, now: [(cmd, 19 * 3600 + 5 * 60)]
        try:
            out = held.scan(self.db, self.tmux, {"claude": self.a}, now + held.HELD_AFTER + 5)
            again = held.scan(self.db, self.tmux, {"claude": self.a}, now + 2 * held.HELD_AFTER)
        finally:
            held.background_commands = orig
        [item] = out["posted"]
        self.assertEqual(again["posted"], [])                                            # once
        it = board.get(self.db, item)
        self.assertEqual(it["session_id"], sid)
        self.assertIn("Mail for Lantern held 30 min (1 message): a background command has run 19 h 05 min", it["summary"])
        self.assertIn("dialog", it["detail"])
        self.assertIn(f"`{cmd}`", it["detail"])
        self.assertIn([item], [[i["id"] for i in board.view(self.db)["in_process"]]])
        mail.cancel(self.db, mid)
        self.assertEqual(held.scan(self.db, self.tmux, {"claude": self.a}, now + 3 * held.HELD_AFTER)["settled"], [sid])
        self.assertEqual(board.get(self.db, item)["state"], "done")

    def test_a_long_working_turn_gets_no_line(self):
        sid = self.start(["sleep", "300"], activity="working")
        mail.send(self.db, sid, "hello")
        mail.deliver(self.db, self.tmux, {"claude": self.a})
        self.assertEqual(held.scan(self.db, self.tmux, {"claude": self.a}, time.time() + 2 * held.HELD_AFTER)["posted"], [])
