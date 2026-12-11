"""Questions a session waits on: read from its screen, shown on the page, answered by key."""
import os
import shutil
import sys
import time
import unittest
from unittest import mock

from nightdesk import clock, control, ledger, notify, prompts, tmuxctl, workspaces
from tests.util import TempCase

ASK = """\
● Everything is built. Two decisions are left.

────────────────────────────────────────────────────────────────────────────
  Ask  Session links  Publish  Submit

 │ 14+ commit messages end with a 'Claude-Session' link. Strip those lines?
 ❯ 1. Strip them (Recommended)
      Rewrite local history to drop the lines.
   2. Keep them
      Publish the history as it is.
   3. Type something else

 ↑/↓ to navigate · ←/→ to switch · enter to select · esc to cancel
"""
PERMISSION = """\
● Bash(rm -rf build)

────────────────────────────────────────────────────────────────────────────
 Bash command

   rm -rf build
   Remove the build folder

 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and don't ask again for rm commands in this folder
   3. No, and tell Claude what to do differently (esc)
"""
REAL_PERMISSION = """\
❯ Use the Bash tool to run exactly: touch made-by-probe.txt
  ⎿  $ touch made-by-probe.txt
────────────────────────────────────────────────────────────────────────────
 Bash command
 Create empty file made-by-probe.txt
╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
 touch made-by-probe.txt
╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌╌
 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and always allow access to /home/x/work from this project
   3. Yes, and switch to auto mode · auto mode handles these prompts for you
   4. No
 tab to amend · ctrl+x r to report unwanted prompt · esc to cancel
"""
BLOCKED = """\
  committed and running on your machine. Next: say yes to the waiting push.

• Blocked by auto mode: Destructive or Unwanted Actions
  cd ~/code/site && git push -q origin main && git log --oneline -1 origin/main
  ctrl+x o to allow once and retry
                                                        ✘ Auto-update failed · Run claude doctor
────────────────────────────────────────────────────────────────────────────
❯ push it and move the v0.1.0 tag
────────────────────────────────────────────────────────────────────────────
  Opus 5.5 · ctx 41% · 5h 22%
"""
IDLE = """\
● Done. The tests pass.

────────────────────────────────────────────────────────────────────────────
> 
────────────────────────────────────────────────────────────────────────────
  ? for shortcuts
"""


class ExtractTest(unittest.TestCase):
    def test_a_multiple_choice_question(self):
        p = prompts.extract(ASK)
        self.assertEqual([o["key"] for o in p["options"]], ["1", "2", "3"])
        self.assertEqual(p["options"][0]["label"], "Strip them (Recommended)")
        self.assertTrue(p["text"].lstrip().startswith("Ask  Session links"))
        self.assertNotIn("Everything is built", p["text"])
        self.assertIn("Strip those lines?", prompts.question_line(p["text"]))

    def test_a_permission_prompt(self):
        p = prompts.extract(PERMISSION)
        self.assertEqual(len(p["options"]), 3)
        self.assertEqual(prompts.question_line(p["text"]), "rm -rf build")

    def test_a_real_claude_code_permission_prompt(self):
        # Captured from Claude Code 2.1 on a throwaway socket. Option numbers differ from prompt to
        # prompt (here 4 is No), which is why the page shows each option's own label.
        p = prompts.extract(REAL_PERMISSION)
        self.assertEqual([o["label"] for o in p["options"]][3], "No")
        self.assertEqual(prompts.question_line(p["text"]), "Create empty file made-by-probe.txt")
        self.assertTrue(p["text"].lstrip().startswith("Bash command"))

    def test_an_auto_mode_block_waiting_for_allow_once(self):
        p = prompts.extract_any(BLOCKED)
        self.assertEqual(p["kind"], "blocked")
        self.assertEqual(p["options"], [{"key": "allow", "label": "Allow once and retry"}])
        self.assertEqual(prompts.question_line(p["text"]),
                         "Blocked by auto mode: cd ~/code/site && git push -q origin main && git log --oneline -1 origin/main")
        moved_on = BLOCKED.replace("────", "● Pushed. main is now at 0dc205f.\n────", 1)
        self.assertIsNone(prompts.extract_any(moved_on))                # allowed, or the next turn began

    def test_no_question(self):
        self.assertIsNone(prompts.extract(IDLE))
        self.assertIsNone(prompts.extract("1. a numbered list in a reply\n2. is not a question"))


class FakePane:
    def __init__(self, pane_id):
        self.pane_id, self.session = pane_id, "x"


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class PressTest(TempCase):
    """A real pane on a throwaway socket shows a dialog and records the keys it gets."""
    def setUp(self):
        super().setUp()
        self.tmux = tmuxctl.Tmux(f"nd-test-{os.getpid()}")
        self.keys = self.tmp / "keys.txt"
        script = self.tmp / "dialog.py"
        script.write_text(
            "import sys, tty, termios\n"
            f"print({PERMISSION!r}, flush=True)\n"
            "fd = sys.stdin.fileno(); tty.setcbreak(fd)\n"
            f"ch = sys.stdin.read(1)\nopen({str(self.keys)!r}, 'w').write(ch)\n"
            "print('answered', ch, flush=True)\nimport time; time.sleep(60)\n")
        self.tmux.new_session("nd-dialog", str(self.tmp), [sys.executable, str(script)])
        self.pane = next(p for p in self.tmux.panes() if p.session == "nd-dialog")
        with self.db as conn:
            self.sid, _ = ledger.ensure_session(conn, "claude", "asid-1", name="Website", name_source="user", turns=1)
            conn.execute("UPDATE sessions SET activity='waiting' WHERE session_id=?", (self.sid,))
        p = mock.patch.object(control, "prove", lambda db, tmux, adapter, sid: ({}, self.pane))
        p.start()
        self.addCleanup(p.stop)
        for _ in range(50):
            if "Do you want to proceed" in self.tmux.capture(self.pane.pane_id):
                break
            time.sleep(0.1)

    def tearDown(self):
        self.tmux.kill_server()
        super().tearDown()

    def test_refresh_press_and_a_stale_screen_is_refused(self):
        self.assertEqual(prompts.refresh(self.db, self.tmux, {"claude": object()}), [self.sid])
        q = prompts.current(self.db, self.sid)
        self.assertEqual(q["options"][2]["key"], "3")
        with self.assertRaises(control.Refused):
            prompts.press(self.db, self.tmux, object(), self.sid, "1", "not-what-you-saw")
        with self.assertRaises(control.Refused):
            prompts.press(self.db, self.tmux, object(), self.sid, "rm -rf /", q["hash"])     # keys only
        with self.assertRaises(control.Refused):
            prompts.press(self.db, self.tmux, object(), self.sid, "allow", q["hash"])   # not an auto-mode block
        out = prompts.press(self.db, self.tmux, object(), self.sid, "3", q["hash"])
        self.assertEqual(self.keys.read_text(), "3")
        self.assertIsNone(out["prompt"])
        self.assertIsNone(prompts.current(self.db, self.sid))

    def test_one_notification_after_a_while_and_private_workspaces_say_less(self):
        ch = mock.MagicMock(); ch.name = "fake"; ch.configured.return_value = True; ch.send.return_value = (1, "")
        clock.update_settings(self.db, {"quiet": "0"})
        with mock.patch.object(notify, "CHANNELS", [ch]):
            now = time.time()
            prompts.refresh(self.db, self.tmux, {"claude": object()}, now)
            self.assertEqual(notify.questions(self.db, now + 5), 0)                  # maybe answering already
            self.assertEqual(notify.questions(self.db, now + 25), 1)
            self.assertEqual(notify.questions(self.db, now + 60), 0)                 # once
            title, body, link = ch.send.call_args[0][1:4]
            self.assertEqual((title, body), ("Website needs you", "rm -rf build"))
            self.assertTrue(link.endswith("/#q=" + self.sid))
            w = workspaces.create(self.db, "Client")["id"]
            workspaces.update(self.db, w, private=True)
            self.db.conn.execute("UPDATE sessions SET workspace_id=? WHERE session_id=?", (w, self.sid))
            self.db.conn.execute("UPDATE prompts SET notified=0")
            self.db.conn.commit()
            notify.questions(self.db, now + 90)
            self.assertEqual(ch.send.call_args[0][1:3], ("A question is waiting", "A session in Client needs you."))


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class AllowOnceTest(TempCase):
    def test_allow_once_sends_ctrl_x_then_o(self):
        tmux = tmuxctl.Tmux(f"nd-test-a-{os.getpid()}")
        self.addCleanup(tmux.kill_server)
        keys = self.tmp / "keys.txt"
        script = self.tmp / "blocked.py"
        script.write_text("import sys, tty\n"
                          f"print({BLOCKED!r}, flush=True)\n"
                          "tty.setraw(sys.stdin.fileno())\n"
                          f"ks = sys.stdin.read(2)\nopen({str(keys)!r}, 'w').write(repr(ks))\n"
                          "print('\\r\\n● Allowed. Pushing.', flush=True)\nimport time; time.sleep(60)\n")
        tmux.new_session("nd-blocked", str(self.tmp), [sys.executable, str(script)])
        pane = next(p for p in tmux.panes() if p.session == "nd-blocked")
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "claude", "asid-b", name="Site", name_source="user", turns=1)
            conn.execute("UPDATE sessions SET activity='idle' WHERE session_id=?", (sid,))
        with mock.patch.object(control, "prove", lambda db, t, a, s: ({}, pane)):
            for _ in range(50):
                if "allow once" in tmux.capture(pane.pane_id):
                    break
                time.sleep(0.1)
            self.assertEqual(prompts.refresh(self.db, tmux, {"claude": object()}), [sid])
            q = prompts.current(self.db, sid)
            self.assertEqual(q["kind"], "blocked")
            with self.assertRaises(control.Refused):
                prompts.press(self.db, tmux, object(), sid, "1", q["hash"])          # digits do not fit
            out = prompts.press(self.db, tmux, object(), sid, "allow", q["hash"])
        self.assertEqual(keys.read_text(), repr("\x18o"))
        self.assertIsNone(out["prompt"])
