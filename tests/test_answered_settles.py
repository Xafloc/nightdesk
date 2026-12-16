"""An answered ask leaves In process once its work is reported done; nd board done N can close it."""
from nightdesk import board, control, ledger, standing
from nightdesk.db import DB
from tests.util import TempCase


class SettleTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")
        with self.db as conn:
            self.chief, _ = ledger.ensure_session(conn, "claude", "chief-conv-1", name="Chief", name_source="user", turns=1)
            self.desk, _ = ledger.ensure_session(conn, "claude", "kite-conv-3", cwd=str(self.tmp), name="Kite",
                                                 name_source="user", turns=1)
        standing.add(self.db, "claude", "chief-conv-1", "Chief", str(self.tmp), role="chief")
        self.ask = board.add(self.db, "decision", "Kite: let it delete an old export on this machine?", by=self.chief,
                             session_id=self.desk)
        board.press(self.db, self.ask, "yes")

    def following(self):
        return [r["id"] for r in board.view(self.db)["following"]]

    def test_open_work_keeps_it_then_a_done_report_releases_it(self):
        work = board.add(self.db, "task", "Kite: deleting the export", by=self.desk, session_id=self.desk, follows=self.ask)
        self.assertEqual(self.following(), [self.ask])
        board.finish(self.db, work, by=self.desk)
        self.assertEqual(self.following(), [])

    def test_an_owner_todo_or_a_note_does_not_hold_it(self):
        todo = board.add(self.db, "task", "Your laptop: delete the copy there too", by=self.chief, follows=self.ask, yours=True)
        board.add(self.db, "note", "Done here; one copy is on the owner's laptop.", by=self.desk, follows=self.ask)
        board.add(self.db, "task", "Kite: deleted the export", by=self.desk, session_id=self.desk, follows=self.ask, done=True)
        v = board.view(self.db)
        self.assertEqual([r["id"] for r in v["following"]], [])
        self.assertEqual([r["id"] for r in v["yours"]], [todo])                # the to-do keeps its own section

    def test_mail_awaiting_an_answer_holds_it_until_the_work_is_reported(self):
        r = {"followed_by": [], "trail": [{"state": "open"}]}
        self.assertTrue(board.follow_pending(r))
        r["followed_by"].append({"kind": "task", "state": "done", "yours": 0, "waiting_on": None})
        self.assertFalse(board.follow_pending(r))
        r["followed_by"].append({"kind": "task", "state": "open", "yours": 0, "waiting_on": None})
        self.assertTrue(board.follow_pending(r))                                 # more work still open

    def test_board_done_closes_an_answered_ask_and_keeps_the_answer(self):
        board.add(self.db, "task", "Your laptop: delete the copy there too", by=self.chief, follows=self.ask, yours=True)
        presses = self.db.query("SELECT COUNT(*) FROM presses")[0][0]
        board.finish(self.db, self.ask, by=self.chief)
        it = board.get(self.db, self.ask)
        self.assertEqual((it["state"], it["answer"]), ("done", "yes"))
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM presses")[0][0], presses)
        self.assertNotIn(self.ask, self.following())
        still_open = board.add(self.db, "decision", "Ship it?", by=self.chief)
        with self.assertRaises(control.Refused):                                # an unanswered ask is the owner's
            board.finish(self.db, still_open, by=self.chief)
