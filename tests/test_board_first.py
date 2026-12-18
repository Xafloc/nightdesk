"""The whiteboard first: it is the landing tab, each decision says how long it has waited (oldest first), and a
decision whose asking session has stopped says so."""
import re

from nightdesk import board, ledger
from nightdesk.paths import REPO
from tests.util import TempCase

APP = (REPO / "web" / "static" / "app.js").read_text()


class BoardFirstTest(TempCase):
    def setUp(self):
        super().setUp()
        with self.db as conn:
            self.s, _ = ledger.ensure_session(conn, "claude", "conv-lamp", cwd="/home/x/lamp", name="Lamp", name_source="user")
            conn.execute("UPDATE sessions SET status='live', activity='idle' WHERE session_id=?", (self.s,))

    def test_an_open_decision_carries_its_askers_state_and_the_oldest_comes_first(self):
        a = board.add(self.db, "decision", "Ship the lamp page?", by=self.s, session_id=self.s)
        b = board.add(self.db, "decision", "Rename the lamp repo?", by=self.s, session_id=self.s)
        waiting = board.view(self.db)["waiting"]
        self.assertEqual([i["id"] for i in waiting][:2], [a, b])
        self.assertEqual((waiting[0]["asker_name"], waiting[0]["asker_activity"]), ("Lamp", "idle"))
        self.assertTrue(waiting[0]["created_at"])

    def test_a_role_desk_is_not_shown_as_held(self):
        from nightdesk import standing
        with self.db as conn:
            chief, _ = ledger.ensure_session(conn, "claude", "conv-chief", cwd="/home/x/office", name="Chief", name_source="user")
        standing.add(self.db, "claude", "conv-chief", "Chief", "/home/x/office", role="chief")
        n = board.add(self.db, "rule", "Always say yes to patch updates?", by=chief)
        it = next(i for i in board.view(self.db)["waiting"] if i["id"] == n)
        self.assertIsNone(it.get("asker_name"))

    def test_an_owner_question_has_no_asker(self):
        n = board.add(self.db, "decision", "Plant the beans?", by="owner")
        it = next(i for i in board.view(self.db)["waiting"] if i["id"] == n)
        self.assertIsNone(it.get("asker_name"))

    def test_the_page_lands_on_the_whiteboard_and_shows_the_wait(self):
        self.assertIn('const LANDING = ["chief", "sprint"];', APP)
        self.assertRegex(APP, r'return LANDING\.includes\(t\) \? t : "chief";')
        self.assertIn("tab: landingTab()", APP)
        line = APP[APP.index("function waitingLine"):APP.index("function laterMenu")]
        self.assertIn("waitedChip(it)", line)
        self.assertTrue(re.search(r'held = !it\.screen && \(a === "idle" \|\| a === "waiting"\)', APP))
