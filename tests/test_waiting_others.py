"""Waiting on others: a line the work needs from someone outside the office, chased once after its days."""
import os
import re
import subprocess
import sys
import time

from nightdesk import board, control, ledger, standing
from nightdesk.db import DB
from tests.util import TempCase

DAY = 86400


class WaitingOthersTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")
        with self.db as conn:
            self.chief, _ = ledger.ensure_session(conn, "claude", "chief-conv-1", name="Chief", name_source="user", turns=1)
            self.web, _ = ledger.ensure_session(conn, "claude", "shop-conv-7", cwd=str(self.tmp), name="ShopWeb",
                                                name_source="user", turns=1)
        standing.add(self.db, "claude", "chief-conv-1", "Chief", str(self.tmp), role="chief")

    def mails(self):
        return [r["text"] for r in self.db.query("SELECT text FROM messages WHERE to_session_id=? ORDER BY id", (self.chief,))]

    def test_a_waiting_line_has_its_own_section_not_in_process(self):
        n = board.add_waiting(self.db, "Morgan: where the setup guide belongs", "Morgan", by=self.chief,
                              session_id=self.web)
        t = board.add(self.db, "task", "ShopWeb: dark mode", by=self.chief)
        v = board.view(self.db)
        self.assertEqual([i["id"] for i in v["in_process"]], [t])
        [w] = v["waiting_others"]
        self.assertEqual((w["id"], w["waiting_on"], w["session_name"], w["chase_days"], w["chase"]),
                         (n, "Morgan", "ShopWeb", 3.0, False))
        with self.assertRaises(control.Refused):
            board.add_waiting(self.db, "Something", "  ", by=self.chief)
        with self.assertRaises(control.Refused):
            board.add_waiting(self.db, "Something", "Morgan", by=self.chief, chase=0)

    def test_chase_once_then_rearm(self):
        n = board.add_waiting(self.db, "Morgan: where the steps belong", "Morgan", by=self.chief, chase=2)
        now = time.time()
        self.assertEqual(board.chase(self.db, now + DAY), [])
        self.assertEqual(board.chase(self.db, now + 2 * DAY + 60), [n])
        self.assertEqual(board.chase(self.db, now + 3 * DAY), [])          # told once, never again
        told = [m for m in self.mails() if "due a chase" in m]
        self.assertEqual(len(told), 1)
        self.assertIn(f"item {n}, on Morgan", told[0])
        self.assertIn("Ask the owner whether to nudge", told[0])
        self.assertTrue(board.chase_due(board.get(self.db, n), now + 2 * DAY + 60))
        self.assertEqual(board.rearm(self.db, n, 5), 5)
        it = board.get(self.db, n)
        self.assertIsNone(it["chased_at"])
        self.assertFalse(board.chase_due(it, now + 4 * DAY))
        self.assertEqual(board.chase(self.db, now + 6 * DAY), [n])          # re-armed: it can be told again

    def test_closes_by_done_or_follow_up(self):
        a = board.add_waiting(self.db, "Morgan: the steps", "Morgan", by=self.chief)
        b = board.add_waiting(self.db, "Sam: the logo", "Sam", by=self.chief)
        board.finish(self.db, a, self.chief)
        self.assertEqual(board.get(self.db, a)["state"], "done")
        board.add(self.db, "note", "Sam sent the logo.", by=self.chief, follows=b)
        self.assertEqual(board.get(self.db, b)["state"], "done")
        self.assertEqual(board.view(self.db)["waiting_others"], [])
        with self.assertRaises(control.Refused):
            board.rearm(self.db, a, 3)                                       # closed lines are not re-armed

    def test_the_owner_presses_done_and_the_chief_can_verify(self):
        n = board.add_waiting(self.db, "Morgan: the steps", "Morgan", by=self.chief)
        board.press(self.db, n, "done")
        self.assertEqual(board.get(self.db, n)["state"], "done")
        self.assertIn(f"closed Waiting on others item {n} (on Morgan)", self.mails()[-1])
        self.assertIn("press verify", self.mails()[-1])
        self.assertIn("the owner marked it done", board.verify(self.db, n))
        t = board.add(self.db, "task", "Someone else's work", by=self.chief)
        with self.assertRaises(control.Refused):                            # an ordinary In process line still is not theirs
            board.press(self.db, t, "done")

    def test_nd_board_waiting_and_show(self):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
        env.update(NIGHTDESK_DATA=str(self.data), NIGHTDESK_CONFIG=str(self.config), CLAUDE_CODE_SESSION_ID="chief-conv-1")
        self.db.conn.commit()
        run = lambda *a: subprocess.run([sys.executable, "-m", "nightdesk", *a], capture_output=True, text=True, env=env,
                                        timeout=30)
        p = run("board", "waiting", "Morgan: where the steps belong", "--on", "Morgan", "--session", "ShopWeb", "--chase", "4")
        self.assertEqual(p.returncode, 0, p.stderr)
        n = int(re.search(r"Item (\d+)", p.stdout).group(1))
        it = board.get(self.db, n)
        self.assertEqual((it["waiting_on"], it["session_id"], it["chase_days"]), ("Morgan", self.web, 4.0))
        p = run("board", "show")
        block = p.stdout.split("## Waiting on others (1)")[1].split("##")[0]
        self.assertIn(f"{n}  Morgan: where the steps belong  [on Morgan, since ", block)
        self.assertIn("ShopWeb]", block)
        self.assertNotIn("Morgan", p.stdout.split("## In process")[1].split("##")[0])
        p = run("board", "waiting", str(n), "--chase", "7")
        self.assertIn("7 days", p.stdout)
        self.assertEqual(board.get(self.db, n)["chase_days"], 7.0)
        p = run("board", "waiting", "No one named")
        self.assertNotEqual(p.returncode, 0)
