"""Waiting on you in a session's own window (owner via the chief): a session stopped at a question or permission
check shows under Waiting on you with a button to its window, and goes when the session moves on."""
import json
import time
from datetime import datetime, timedelta, timezone

from nightdesk import board, ledger, prompts
from nightdesk.board import Refused
from nightdesk.db import DB
from nightdesk.paths import REPO
from tests.util import TempCase


class InWindow(TempCase):
    def setUp(self):
        super().setUp()
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")
        with self.db as conn:
            self.site, _ = ledger.ensure_session(conn, "claude", "site-conv-7", cwd=str(self.tmp), name="Orchard Site",
                                                 name_source="user", turns=3)
            conn.execute("UPDATE sessions SET status='live', activity='waiting' WHERE session_id=?", (self.site,))

    def prompt(self, text="Bash command\n\n  git push origin dev\n\nDo you want to proceed?\n❯ 1. Yes\n  2. No\n",
               h="h1"):
        with self.db as conn:
            conn.execute("INSERT OR REPLACE INTO prompts(session_id, text, options, hash, first_seen, notified)"
                         " VALUES (?,?,?,?,?,0)", (self.site, text, json.dumps([{"key": "1", "label": "Yes"},
                                                                               {"key": "2", "label": "No"}]),
                                                   h, time.time() - 90))

    def set(self, **cols):
        with self.db as conn:
            for k, v in cols.items():
                conn.execute(f"UPDATE sessions SET {k}=? WHERE session_id=?", (v, self.site))

    def test_a_question_on_screen_is_a_line_until_it_goes(self):
        self.prompt()
        v = board.view(self.db)
        self.assertEqual(v["waiting"], [])
        [line] = v["in_window"]
        self.assertEqual(line["session_name"], "Orchard Site")
        self.assertEqual(line["session_id"], self.site)
        self.assertEqual(line["summary"], "git push origin dev")   # the action it is stopped at
        self.assertNotIn("id", line)                       # no board item: nothing to press, nothing to go stale
        self.assertEqual(board.waiting_count(self.db), 1)   # the Chief tab glows for it
        with self.db as conn:
            conn.execute("DELETE FROM prompts")             # prompts.refresh drops it once the screen moves on
        self.assertEqual(board.view(self.db)["in_window"], [])
        self.assertEqual(board.waiting_count(self.db), 0)

    def test_an_own_window_ask_replaces_the_read_line_and_has_no_yes_or_no(self):
        self.prompt()
        n = board.add(self.db, "decision", "Push the release tag", by=self.site, session_id=self.site, own_window=True)
        v = board.view(self.db)
        self.assertEqual(v["waiting"], [])                  # never a YES or NO line
        self.assertEqual([i.get("id") for i in v["in_window"]], [n])
        self.assertEqual(board.waiting_count(self.db), 1)   # counted once, not twice

    def test_only_a_sessions_own_question(self):
        with self.assertRaises(Refused):
            board.add(self.db, "decision", "Push it", by="owner", own_window=True)
        with self.assertRaises(Refused):
            board.add(self.db, "task", "Push it", by=self.site, session_id=self.site, own_window=True)

    def turn(self, role="user", later=True, text="yes, go ahead"):
        ts = ledger.now_iso() if later else "2000-01-01T00:00:00.000Z"
        with self.db as conn:
            conn.execute("INSERT INTO turns(session_id, uuid, role, ts, text) VALUES (?,?,?,?,?)",
                         (self.site, f"u{time.time_ns()}", role, ts, text))

    def test_it_closes_when_a_message_comes_in_after_it(self):
        self.turn(later=False)                              # the turn that posted it, and older ones
        n = board.add(self.db, "decision", "Push the release tag", by=self.site, session_id=self.site, own_window=True)
        self.assertEqual(board.settle_own_window(self.db), [])
        self.set(activity="idle")                           # stopped, or the question drawn late: still open
        self.assertEqual(board.settle_own_window(self.db), [])
        self.set(activity="working")                        # its own turn carrying on is no message
        self.assertEqual(board.settle_own_window(self.db), [])
        self.turn(role="assistant")                         # nor is its own reply
        self.assertEqual(board.settle_own_window(self.db), [])
        self.assertEqual(board.get(self.db, n)["state"], "open")
        time.sleep(0.002)
        self.turn()                                         # the owner's approval, typed in
        self.assertEqual(board.settle_own_window(self.db), [n])
        self.assertEqual(board.get(self.db, n)["state"], "done")
        self.assertEqual(board.view(self.db)["in_window"], [])

    def test_a_question_answered_on_screen_closes_it_and_done_leaves_it_out(self):
        n = board.add(self.db, "decision", "Push the release tag", by=self.site, session_id=self.site, own_window=True)
        self.assertEqual(board.settle_own_window(self.db), [])   # no question seen yet: nothing to judge
        self.prompt()                                       # the block is drawn on its screen
        self.assertEqual(board.settle_own_window(self.db), [])
        self.assertEqual(board.settle_own_window(self.db), [])
        with self.db as conn:
            conn.execute("DELETE FROM prompts")             # allowed with Ctrl+X o: no message, the block goes
        self.assertEqual(board.settle_own_window(self.db), [n])
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'own_window_q_%'"))
        self.assertEqual(board.view(self.db)["done"], [])   # approved or refused: the board cannot say
        self.assertNotIn(n, [r["id"] for r in board.done_lines(self.db)["lines"]])

    def test_only_the_owners_own_message_answers_it(self):
        n = board.add(self.db, "decision", "Push the release tag", by=self.site, session_id=self.site, own_window=True)
        time.sleep(0.002)
        for text in ('<pasted_content id="4411">\n[Nightdesk mail from Chief]\nAny news on the tag?\n</pasted_content id="4411">',
                     "[Nightdesk mail from Tidewater]\nDone on my side.", "[Nightdesk clock]\nStill there?",
                     "[Nightdesk whiteboard]\nItem 9 answered.", "[Nightdesk health monitor: automated findings]\nDisk 91%"):
            self.turn(text=text)
            self.assertEqual(board.settle_own_window(self.db), [], text)   # typed into it, but not the owner's
        self.turn(text="[Nightdesk mail from the owner's terminal]\nGo ahead.")
        self.assertEqual(board.settle_own_window(self.db), [n])
        for text, mine in (("go", True), ("I approve the command auto mode just blocked. Please run it now.", True),
                           ("[Nightdesk broadcast from the owner]\nBack at 9.", True),
                           ('<pasted_content id="7">\n[Nightdesk clock]\nx\n</pasted_content id="7">', False)):
            self.assertEqual(board.owner_turn(text), mine, text)

    def test_a_wait_nothing_could_read_still_has_a_line(self):
        old = lambda mins: (datetime.now(timezone.utc) - timedelta(minutes=mins)).isoformat()   # noqa: E731
        self.set(activity_at=old(1))
        self.assertEqual(board.view(self.db)["in_window"], [])     # a moment's wait, or Remote Control's box
        self.set(activity_at=old(10))
        [line] = board.view(self.db)["in_window"]
        self.assertEqual((line["session_name"], line["prompt"]), ("Orchard Site", "unread"))
        self.assertIn("could not read", line["summary"])
        self.assertEqual(board.waiting_count(self.db), 1)
        self.prompt()                                       # once a question is read, it is that line alone
        [line] = board.view(self.db)["in_window"]
        self.assertNotEqual(line["prompt"], "unread")
        self.assertEqual(line["summary"], "git push origin dev")
        self.set(activity="idle")
        with self.db as conn:
            conn.execute("DELETE FROM prompts")
        self.assertEqual(board.view(self.db)["in_window"], [])      # idle is no wait

    def test_a_second_step_on_the_same_screen_is_its_own_line_and_rings(self):
        from unittest import mock
        from nightdesk import clock, notify
        n = board.add(self.db, "decision", "Push the release tag", by=self.site, session_id=self.site, own_window=True)
        self.prompt(h="first")
        self.assertEqual(board.settle_own_window(self.db), [])
        ch = mock.MagicMock(); ch.name = "fake"; ch.configured.return_value = True; ch.send.return_value = (1, "")
        clock.update_settings(self.db, {"quiet": "0", "notify": "1", "notify_questions": "1"})
        with mock.patch.object(notify, "CHANNELS", [ch]):
            self.assertEqual(notify.questions(self.db), 0)   # the ask's own question: its board line was the ping
            self.prompt(text="Bash command\n\n  rm -rf dist\n\nDo you want to proceed?\n❯ 1. Yes\n  2. No\n", h="second")
            self.assertEqual(notify.questions(self.db), 1)   # another step rings, even before the clock's tick
        self.assertEqual(board.settle_own_window(self.db), [n])   # the first step is over
        [line] = board.view(self.db)["in_window"]
        self.assertEqual((line.get("id"), line["summary"]), (None, "rm -rf dist"))

    def test_with_nothing_read_it_stays_up(self):
        # Stuck at something unreadable looks like a dialog already gone: a missed wait costs more than a stale line.
        old = lambda mins: (datetime.now(timezone.utc) - timedelta(minutes=mins)).isoformat()   # noqa: E731
        n = board.add(self.db, "decision", "Push the release tag", by=self.site, session_id=self.site, own_window=True)
        for activity in ("waiting", "idle"):
            self.set(activity=activity, activity_at=old(10))
            self.assertEqual(board.settle_own_window(self.db), [])
        self.assertEqual([i.get("id") for i in board.view(self.db)["in_window"]], [n])
        time.sleep(0.002)
        self.turn(text="never mind, skip it")               # the owner's own word ends it
        self.assertEqual(board.settle_own_window(self.db), [n])

    def test_a_cursor_move_keeps_the_screen_lines_wait_and_its_one_ping(self):
        from unittest import mock
        from nightdesk import control
        yes = "Bash command\n\n  git push origin dev\n\nDo you want to proceed?\n❯ 1. Yes\n  2. No\n"
        no = yes.replace("❯ 1. Yes\n  2. No", "  1. Yes\n❯ 2. No")
        opts = [{"key": "1", "label": "Yes"}, {"key": "2", "label": "No"}]
        reads = iter([{"text": yes, "options": opts, "hash": "a"}, {"text": no, "options": opts, "hash": "b"},
                      {"text": no.replace("git push origin dev", "rm -rf dist"), "options": opts, "hash": "c"}])
        adapters = {"claude": object()}
        with mock.patch.object(prompts, "_read", lambda *a: next(reads)), \
             mock.patch.object(control, "prove", lambda *a: None):
            prompts.refresh(self.db, None, adapters, 1000.0)
            prompts.mark_notified(self.db, self.site)
            prompts.refresh(self.db, None, adapters, 2000.0)      # Down pressed: same question
            r = self.db.query("SELECT first_seen, notified FROM prompts")[0]
            self.assertEqual((r["first_seen"], r["notified"]), (1000.0, 1))
            prompts.refresh(self.db, None, adapters, 3000.0)      # another step: its own wait and ping
            r = self.db.query("SELECT first_seen, notified FROM prompts")[0]
            self.assertEqual((r["first_seen"], r["notified"]), (3000.0, 0))

    def test_a_wait_nothing_could_read_rings_once(self):
        from unittest import mock
        from nightdesk import clock, notify
        ch = mock.MagicMock(); ch.name = "fake"; ch.configured.return_value = True; ch.send.return_value = (1, "")
        clock.update_settings(self.db, {"quiet": "0", "notify": "1", "notify_questions": "1"})
        self.set(activity_at=(datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat())
        with mock.patch.object(notify, "CHANNELS", [ch]):
            self.assertEqual(notify.questions(self.db), 1)
            self.assertEqual(ch.send.call_args[0][1:3], ("Orchard Site needs you",
                                                         "Waiting on something Nightdesk could not read."))
            self.assertEqual(notify.questions(self.db), 0)           # once per wait
            self.set(activity_at=(datetime.now(timezone.utc) - timedelta(minutes=4)).isoformat())
            self.assertEqual(notify.questions(self.db), 1)           # a new wait rings again

    def test_no_yes_or_no_from_the_board(self):
        n = board.add(self.db, "decision", "Push the release tag", by=self.site, session_id=self.site, own_window=True)
        for action in ("yes", "no", "later"):
            with self.assertRaises(Refused):
                board.press(self.db, n, action, later="hour")
        self.assertFalse(self.db.query("SELECT 1 FROM presses"))

    def test_an_ended_session_closes_it(self):
        n = board.add(self.db, "decision", "Push the release tag", by=self.site, session_id=self.site, own_window=True)
        self.set(status="ended")
        self.assertEqual(board.settle_own_window(self.db), [n])

    def test_sessions_are_told_and_the_clock_settles(self):
        self.assertIn("--session-own-window", (REPO / "nightdesk" / "cli.py").read_text())
        self.assertIn("--session-own-window", (REPO / "hooks" / "nightdesk_hook.py").read_text())
        for t in ("chief", "support", "blank"):
            self.assertIn("board ask \"THE STEP\" --session-own-window",
                          (REPO / "templates" / "agents" / f"{t}.md").read_text())
        self.assertIn('("own_window", lambda: board.settle_own_window(db))', (REPO / "nightdesk" / "clock.py").read_text())
        js = (REPO / "web" / "static" / "app.js").read_text()
        self.assertIn('inWin.forEach((it) => b.appendChild(windowLine(it)));', js)
        self.assertIn('btn("Open its window", "primary", () => interact(it.session_id))', js)


if __name__ == "__main__":
    import unittest
    unittest.main()
