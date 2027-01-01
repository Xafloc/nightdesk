"""Waiting on you in a session's own window (owner via the chief): a session stopped at a question or permission
check shows under Waiting on you with a button to its window, and goes when the session moves on."""
import json
import time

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

    def test_it_closes_when_the_session_moves_on(self):
        self.set(activity="working")                        # still in the turn that posted it
        n = board.add(self.db, "decision", "Push the release tag", by=self.site, session_id=self.site, own_window=True)
        self.assertEqual(board.settle_own_window(self.db), [])
        self.set(activity="idle")                           # stopped: remembered, not judged
        self.assertEqual(board.settle_own_window(self.db), [])
        self.assertEqual(board.settle_own_window(self.db), [])   # still the same stop
        self.assertEqual(board.get(self.db, n)["state"], "open")
        self.set(activity="working")                        # the owner approved: it carries on
        self.assertEqual(board.settle_own_window(self.db), [n])
        self.assertEqual(board.get(self.db, n)["state"], "done")
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'own_window_seen_%'"))
        self.assertEqual(board.view(self.db)["in_window"], [])

    def test_a_quick_turn_between_ticks_still_counts(self):
        self.set(activity="idle")
        n = board.add(self.db, "decision", "Push the release tag", by=self.site, session_id=self.site, own_window=True)
        board.settle_own_window(self.db)
        self.set(turns=4)                                   # approved, worked and stopped again within a tick
        self.assertEqual(board.settle_own_window(self.db), [n])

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
