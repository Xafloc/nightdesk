"""Questions a session waits on: read from its screen, shown on the page, answered by key."""
import json
import os
import shutil
import sys
import time
import unittest
from unittest import mock

from nightdesk import clock, control, ledger, mail, notify, prompts, tmuxctl, workspaces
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
REVIEW = """\
● Running the apply once.
  Did not run 1 call
  ⎿  $ timeout 300 node ./dedupe-apply.js 2>&1 | tail -30
  ⎿  Blocked by auto mode · /permissions to review
     │ Auto mode: [Destructive or Unwanted Actions]
● This command deletes the 5 duplicate rows.
✻ Cogitated for 12s · done 10:20 AM
• Blocked by auto mode: Destructive or Unwanted Actions · /permissions to review
                                                        ✘ Auto-update failed · Run claude doctor
────────────────────────────────────────────────────────────────────────────
❯  
────────────────────────────────────────────────────────────────────────────
  Opus 5.5 · ctx 21% · 5h 14%
"""
# Claude Code 2.1.352: one question, a heading instead of tabs, and a rule with the session's name
# under it. The rule hid the question from the page: it read as a permission prompt with no options.
ONE_QUESTION = """\
● Pushed. The project is public on GitHub.
✻ Brewed for 7m 18s · done 3:31 PM
❯ Rename the project to something more meaningful
────────────────────────────────────────────────────────────────────────────
  Ask · Repo name
  │ The project is already public on GitHub. Which name should it have?
  ❯ 1. tune-sync (Recommended)
       Says what it does.
    2. singalong
       Short and friendly.
    3. Type something else
  ↑/↓ to navigate · enter to select · esc to cancel
──────────────────────────────────────────────────────────────── Demo ─
"""
# Claude Code 2.1.352, a new git repository: no numbers, and the cursor starts on "No, exit".
TRUST = """\
────────────────────────────────────────────────────────────────────────────
 Accessing workspace:

 /home/x/Projects/new-repo

 Quick safety check: Is this a project you created or one you trust? (Like your own code, a well-known open source
 project, or work from your team). If not, take a moment to review what's in this folder first.

 Claude Code'll be able to read, edit, and execute files here.

 Files here can run code and change settings without asking. Security guide

 ❯ No, exit
   Yes, I trust this folder

 enter to confirm · esc to cancel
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

    def test_one_question_above_a_named_rule(self):
        p = prompts.extract(ONE_QUESTION)
        self.assertEqual([o["label"] for o in p["options"]], ["tune-sync (Recommended)", "singalong", "Type something else"])
        self.assertNotIn("Demo", p["text"])
        self.assertNotIn("Brewed", p["text"])
        self.assertEqual(prompts.question_line(p["text"]),
                         "The project is already public on GitHub. Which name should it have?")
        self.assertEqual(prompts.headers(p["text"]), [])              # no tabs: answered with one key
        answered = ONE_QUESTION.replace("  ↑/↓", "● Renamed it.\n  ↑/↓")
        self.assertIsNone(prompts.extract(answered))                   # output after it: answered
        boxed = ONE_QUESTION + "> \n" + "─" * 60 + "\n"
        self.assertIsNone(prompts.extract(boxed))                      # the input box is back

    def test_the_folder_trust_question(self):
        p = prompts.extract_any(TRUST)
        self.assertEqual(p["kind"], "trust")
        self.assertEqual([o["key"] for o in p["options"]], ["trust", "untrust"])
        self.assertEqual(prompts.kind_of(p["options"]), "trust")
        self.assertIn("/home/x/Projects/new-repo", p["text"])
        self.assertIn("trust this folder", prompts.question_line(p["text"]))
        self.assertIsNone(prompts.extract(TRUST))                      # not a numbered dialog
        later = TRUST.replace(" enter to confirm", "● Ready.\n enter to confirm")
        self.assertIsNone(prompts.extract_any(later))                  # answered: output after it
        moved = TRUST.replace(" ❯ No, exit\n   Yes", "   No, exit\n ❯ Yes")
        self.assertEqual(prompts._cursor_on(moved), "Yes, I trust this folder")
        self.assertEqual(prompts._cursor_on(TRUST), "No, exit")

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

    def test_a_block_on_a_long_command_is_still_found(self):
        # A blocked script (a heredoc and a database write) pushes the allow hint far below the
        # "Blocked" line. Seen in a real session: the block went unnoticed and the card read idle.
        script = ["  │ cat > ./tmp.mjs <<'EOF'"] + [f"  │ line {i} of the script" for i in range(50)] + \
                 ["  │ EOF", "  │ node ./tmp.mjs && npx tsx scripts/apply-migration.ts fix.sql"]
        screen = BLOCKED.replace("  cd ~/code/site && git push -q origin main && git log --oneline -1 origin/main", "\n".join(script))
        p = prompts.extract_any(screen)
        self.assertEqual(p["kind"], "blocked")
        self.assertEqual(prompts.question_line(p["text"]), "Blocked by auto mode: cat > ./tmp.mjs <<'EOF'")
        lines = p["text"].splitlines()
        self.assertLessEqual(len(lines), prompts.MAX_LINES)                   # shortened in the middle
        self.assertIn("…", lines)
        self.assertTrue(lines[-1].startswith("ctrl+x o"))
        self.assertIn("apply-migration.ts", p["text"])                       # the end of the command is kept
        self.assertFalse(any(l.startswith("│") for l in lines))
        self.assertEqual(p["hash"], prompts.extract_any(screen)["hash"])     # the same screen, the same question

    def test_a_block_with_no_allow_once_is_approved_in_the_conversation(self):
        p = prompts.extract_any(REVIEW)
        self.assertEqual((p["kind"], p["command"]), ("review", "timeout 300 node ./dedupe-apply.js 2>&1 | tail -30"))
        self.assertEqual(p["options"], [{"key": "approve", "label": "Approve it and retry"}])
        self.assertEqual(prompts.kind_of(p["options"]), "review")
        self.assertEqual(prompts.question_line(p["text"]), "Blocked by auto mode: timeout 300 node ./dedupe-apply.js 2>&1 | tail -30")
        self.assertIn("dedupe-apply.js", prompts.approval(p["command"]))
        self.assertIsNone(prompts.extract_any(REVIEW.replace("────", "● Ran it. 5 rows merged.\n────", 1)))   # it moved on

    def test_no_question(self):
        self.assertIsNone(prompts.extract(IDLE))
        self.assertIsNone(prompts.extract("1. a numbered list in a reply\n2. is not a question"))


class ApproveTest(TempCase):
    def test_approve_sends_the_owners_reply_and_only_for_that_block(self):
        screen = {"now": REVIEW}
        tmux = mock.MagicMock(); tmux.capture.side_effect = lambda *a, **k: screen["now"]
        pane = FakePane("%1")
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "claude", "asid-r", name="Lantern", name_source="user", turns=1)
        with mock.patch.object(control, "prove", lambda *a: ({}, pane)), \
                mock.patch.object(mail, "deliver") as deliver:
            h = prompts.extract_any(REVIEW)["hash"]
            with self.assertRaises(control.Refused):
                prompts.press(self.db, tmux, object(), sid, "allow", h)            # no allow-once here
            out = prompts.press(self.db, tmux, object(), sid, "approve", h)
            self.assertTrue(out["sent"])
            m = self.db.query("SELECT sender, kind, text FROM messages WHERE to_session_id=?", (sid,))[0]
            self.assertEqual((m["sender"], m["kind"]), ("owner", "reply"))
            self.assertIn("I approve the command auto mode just blocked: timeout 300 node", m["text"])
            deliver.assert_called_once()
            tmux.send_key.assert_not_called()                                      # no key pressed
            screen["now"] = BLOCKED
            with self.assertRaises(control.Refused):
                prompts.press(self.db, tmux, object(), sid, "approve", prompts.extract_any(BLOCKED)["hash"])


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

    def test_a_failed_read_keeps_the_question(self):
        # Waiting on you reads this table: one unreadable pass must not drop the line and restart its wait.
        prompts.refresh(self.db, self.tmux, {"claude": object()}, 1000.0)
        with mock.patch.object(control, "prove", side_effect=tmuxctl.TmuxError("busy")):
            self.assertEqual(prompts.refresh(self.db, self.tmux, {"claude": object()}, 2000.0), [])
        self.assertEqual(prompts.current(self.db, self.sid)["since"], 1000.0)
        with mock.patch.object(control, "prove", side_effect=control.Refused("no pane")):
            prompts.refresh(self.db, self.tmux, {"claude": object()}, 3000.0)
        self.assertIsNone(prompts.current(self.db, self.sid))     # a pane that cannot be proven: its line goes
        prompts.refresh(self.db, self.tmux, {"claude": object()}, 1000.0)
        with self.db as conn:                       # a session no longer waiting or idle is not read: its row goes
            conn.execute("UPDATE sessions SET activity='working' WHERE session_id=?", (self.sid,))
        prompts.refresh(self.db, self.tmux, {"claude": object()})
        self.assertIsNone(prompts.current(self.db, self.sid))

    def test_an_own_window_ask_was_the_notification(self):
        ch = mock.MagicMock(); ch.name = "fake"; ch.configured.return_value = True; ch.send.return_value = (1, "")
        clock.update_settings(self.db, {"quiet": "0"})
        from nightdesk import board
        board.add(self.db, "decision", "Remove the build folder", by=self.sid, session_id=self.sid, own_window=True)
        with mock.patch.object(notify, "CHANNELS", [ch]):
            now = time.time()
            prompts.refresh(self.db, self.tmux, {"claude": object()}, now)
            self.assertEqual(notify.questions(self.db, now + 25), 0)   # the board line already told the owner
            self.assertEqual(notify.questions(self.db, now + 60), 0)
        ch.send.assert_not_called()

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


FRUIT = """\
────────────────────────────────────────────────────────────────────────────
  Ask  Fruit ✔   Color   Submit

  Which fruit do you want?
  ❯ 1. [✔] Apple
           Crisp and sweet
    2. [ ] Banana
           Banana
    3. [ ] Cherry
           Cherry
    4. [ ] Type something else
       Next

  ↑/↓ to navigate · ←/→ to switch · space to toggle · esc to cancel
"""
COLOR = """\
────────────────────────────────────────────────────────────────────────────
  Ask  Fruit ✔   Color ✔   Submit

  Which color do you want?
    1. Red
       Red
  ❯ 2. Blue ✔
       Blue
    3. Type something else

  ↑/↓ to navigate · ←/→ to switch · enter to select · esc to cancel
"""
SUBMIT = """\
────────────────────────────────────────────────────────────────────────────
  Ask  Fruit ✔   Color ✔   Submit

  Fruit:  Apple, Cherry
  Color:  Green, darker
  ❯ 1. Submit answers
    2. Cancel

  ↑/↓ to navigate · ←/→ to switch · enter to select · esc to cancel
"""


class FormTest(unittest.TestCase):
    """Screens captured from Claude Code 2.1 answering a two-question AskUserQuestion."""
    def test_tabs_headers_and_each_question(self):
        text = prompts.extract(FRUIT)["text"]
        self.assertEqual(prompts.headers(text), ["Fruit", "Color"])
        self.assertEqual(prompts.tab_row(text), prompts.tab_row(prompts.extract(COLOR)["text"]))   # same question, other tab
        q = prompts.read_question(text)
        self.assertEqual((q["question"], q["multiSelect"]), ("Which fruit do you want?", True))
        self.assertEqual([o["label"] for o in q["options"]], ["Apple", "Banana", "Cherry"])   # "Type something else" is not an option
        self.assertEqual(q["options"][0]["description"], "Crisp and sweet")
        self.assertEqual(q["options"][1]["description"], "")                                  # a description equal to its label is dropped
        c = prompts.read_question(prompts.extract(COLOR)["text"])
        self.assertEqual((c["multiSelect"], [o["label"] for o in c["options"]]), (False, ["Red", "Blue"]))
        self.assertIsNone(prompts.tab_row(prompts.extract(PERMISSION)["text"]))                # a permission prompt is not a form

    def test_the_submit_summary_is_what_gets_compared(self):
        self.assertEqual(prompts._summary(SUBMIT), {"Fruit": "Apple, Cherry", "Color": "Green, darker"})
        form = [{"header": "Fruit", "multiSelect": True, "options": [{"label": x} for x in ("Apple", "Banana", "Cherry")]},
                {"header": "Color", "multiSelect": False, "options": [{"label": x} for x in ("Red", "Blue")]}]
        ans = prompts.check_answers(form, [{"choices": ["Cherry", "Apple"]}, {"choices": [], "other": "Green,\n darker"}])
        self.assertEqual(prompts._expected_summary(form, ans), prompts._summary(SUBMIT))   # option order, cleaned text

    def test_answers_are_checked_against_the_form(self):
        form = [{"header": "Fruit", "multiSelect": True, "options": [{"label": "Apple"}]},
                {"header": "Color", "multiSelect": False, "options": [{"label": "Red"}, {"label": "Blue"}]}]
        for bad in ([{"choices": ["Apple"]}],                                              # not every question
                    [{"choices": []}, {"choices": ["Red"]}],                               # multi needs one
                    [{"choices": ["Kiwi"]}, {"choices": ["Red"]}],                         # not an option
                    [{"choices": ["Apple"]}, {"choices": ["Red", "Blue"]}],                # single takes one
                    [{"choices": ["Apple"], "other": "x"}, {"choices": ["Red"]}]):         # own text on multi: terminal
            with self.assertRaises(control.Refused, msg=bad):
                prompts.check_answers(form, bad)


class _FormPane:
    """Claude Code 2.1.358's three-question form as tmux shows it: ← → change tab only while the cursor is on an
    option; on "Type something else" (a text field) they do nothing and the footer changes. ↑ ↓ move the cursor, a
    digit picks and moves on, and Submit answers' row is 1."""
    HEADS = ("Alpha", "Beta", "Gamma")

    def __init__(self, cursor=4):
        self.tab, self.cur, self.picked, self.sent = 0, cursor, {}, []
        self.pane_id = "%1"

    def screen(self):
        row = "  Ask  " + "   ".join(h + (" ✔" if h in self.picked else "") for h in self.HEADS) + "   Submit"
        if self.tab == len(self.HEADS):
            body = [f"  {h}:  {self.picked.get(h, '')}" for h in self.HEADS] + ["  ❯ 1. Submit answers", "    2. Cancel"]
            foot = "  ↑/↓ to navigate · ←/→ to switch · enter to select · esc to cancel"
        else:
            h = self.HEADS[self.tab]
            body = [f"  Pick {h}: Red, Green, or Blue?"]
            for n, label in enumerate(("Red", "Green", "Blue", "Type something else"), 1):
                body += [f"  {'❯' if n == self.cur else ' '} {n}. {label}"] + ([f"       Choose {label} for {h}"] if n < 4 else [])
            foot = ("  ↑/↓ to navigate · enter to submit · ctrl+g to edit in Vim · esc to cancel" if self.cur == 4
                    else "  ↑/↓ to navigate · ←/→ to switch · enter to select · esc to cancel")
        return "\n".join(["─" * 76, row, ""] + body + ["", foot, ""])

    def capture(self, pane_id, lines=60):
        return self.screen()

    def send_key(self, pane_id, key):
        self.sent.append(key)
        on_q = self.tab < len(self.HEADS)
        if key in ("Left", "Right") and not (on_q and self.cur == 4):
            self.tab = max(0, min(len(self.HEADS), self.tab + (1 if key == "Right" else -1)))
            self.cur = 1
        elif key == "Up" and on_q:
            self.cur = max(1, self.cur - 1)
        elif key == "Down" and on_q:
            self.cur = min(4, self.cur + 1)
        elif key.isdigit() and on_q and int(key) <= 3:
            self.picked[self.HEADS[self.tab]] = ("Red", "Green", "Blue")[int(key) - 1]
            self.tab, self.cur = self.tab + 1, 1
        elif key == "1" and not on_q:
            self.submitted = dict(self.picked)


class FormTextFieldTest(TempCase):
    """The owner's form showed one question three times and would not submit: the cursor sat on "Type something
    else", where ← and → never change tab (owner's board, via the chief)."""
    def setUp(self):
        super().setUp()
        with self.db as conn:
            self.sid, _ = ledger.ensure_session(conn, "claude", "asid-f", name="Form", name_source="user",
                                                status_if_new="live")
        self.pane = _FormPane(cursor=4)
        for p in (mock.patch.object(control, "prove", lambda db, tmux, adapter, sid: ({}, self.pane)),
                  mock.patch.object(prompts.time, "sleep", lambda s: None)):
            p.start()
            self.addCleanup(p.stop)

    def seen(self):
        p = prompts.extract(self.pane.screen())
        with self.db as conn:
            conn.execute("INSERT OR REPLACE INTO prompts(session_id, text, options, hash, first_seen) VALUES (?,?,?,?,?)",
                         (self.sid, p["text"], json.dumps(p["options"]), p["hash"], 0))
        return p["hash"]

    def test_each_question_is_read_once_and_the_form_submits_from_the_text_field(self):
        self.assertTrue(prompts.in_text_field(self.pane.screen()))
        out = prompts.scan(self.db, self.pane, object(), self.sid, self.seen())
        self.assertEqual([q["question"] for q in out["form"]],
                         ["Pick Alpha: Red, Green, or Blue?", "Pick Beta: Red, Green, or Blue?",
                          "Pick Gamma: Red, Green, or Blue?"])
        self.assertEqual(self.pane.sent[0], "Up")                          # out of the text field before any ←
        self.pane.cur = 4                                                  # the owner leaves it there again
        prompts.answer(self.db, self.pane, object(), self.sid, [{"choices": ["Green"]}, {"choices": ["Red"]},
                                                                  {"choices": ["Blue"]}],
                       prompts.extract(self.pane.screen())["hash"])       # the page reads the screen again
        self.assertEqual(self.pane.submitted, {"Alpha": "Green", "Beta": "Red", "Gamma": "Blue"})
        self.assertNotIn("Escape", self.pane.sent)                         # Esc would cancel the whole question

    def test_tabs_that_do_not_move_are_refused_not_shown_as_repeats(self):
        self.pane.send_key = lambda pane_id, key: self.pane.sent.append(key)   # a screen that ignores every key
        with self.assertRaises(control.Refused) as e:
            prompts.scan(self.db, self.pane, object(), self.sid, self.seen())
        self.assertIn("did not move", str(e.exception))


class TrustPressTest(TempCase):
    """A real pane draws the trust list like Claude Code: the cursor starts on "No, exit", arrows move it, Enter
    picks. The answer must reach "Yes" before Enter, never quit by accident."""
    def setUp(self):
        super().setUp()
        self.tmux = tmuxctl.Tmux(f"nd-trust-{os.getpid()}")
        self.out = self.tmp / "picked.txt"
        head = TRUST.split(" ❯ No, exit")[0]
        script = self.tmp / "trust.py"
        script.write_text(
            "import os, sys, tty\n"
            f"HEAD = {head!r}\n"
            "def draw(on):\n"
            "    sys.stdout.write('\\x1b[2J\\x1b[H' + HEAD + (' ❯ No, exit\\n   Yes, I trust this folder\\n' if on == 0 else"
            " '   No, exit\\n ❯ Yes, I trust this folder\\n') + '\\n enter to confirm · esc to cancel\\n'); sys.stdout.flush()\n"
            "fd = sys.stdin.fileno(); tty.setcbreak(fd); on = 0; draw(on)\n"
            "while True:\n"
            "    b = os.read(fd, 8)\n"
            "    if b in (b'\\x1b[B', b'\\x1bOB'): on = 1\n"
            "    elif b in (b'\\x1b[A', b'\\x1bOA'): on = 0\n"
            "    elif b in (b'\\r', b'\\n'):\n"
            f"        open({str(self.out)!r}, 'w').write(['no', 'yes'][on]); print('● picked'); break\n"
            "    draw(on)\n"
            "import time; time.sleep(60)\n")
        self.tmux.new_session("nd-trust", str(self.tmp), [sys.executable, str(script)])
        self.pane = next(p for p in self.tmux.panes() if p.session == "nd-trust")
        with self.db as conn:
            self.sid, _ = ledger.ensure_session(conn, "claude", "asid-t", name="New repo", name_source="user",
                                                status_if_new="starting")
        p = mock.patch.object(control, "prove", lambda db, tmux, adapter, sid: ({}, self.pane))
        p.start()
        self.addCleanup(p.stop)
        for _ in range(50):
            if "trust this folder" in self.tmux.capture(self.pane.pane_id):
                break
            time.sleep(0.1)

    def tearDown(self):
        self.tmux.kill_server()
        super().tearDown()

    def test_a_starting_session_shows_it_and_yes_moves_before_enter(self):
        prompts.refresh(self.db, self.tmux, {"claude": object()})
        q = prompts.current(self.db, self.sid)
        self.assertEqual(q["kind"], "trust")                              # read while still starting
        for wrong in ("1", "Enter", "allow"):
            with self.assertRaises(control.Refused):
                prompts.press(self.db, self.tmux, object(), self.sid, wrong, q["hash"])
        prompts.press(self.db, self.tmux, object(), self.sid, "trust", q["hash"])
        for _ in range(30):
            if self.out.exists():
                break
            time.sleep(0.1)
        self.assertEqual(self.out.read_text(), "yes")
        self.assertIsNone(prompts.current(self.db, self.sid))
