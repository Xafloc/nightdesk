"""Done on screen: the owner says the host-screen step is finished. Not a press; the asking session and the chief are told."""
from starlette.testclient import TestClient

from nightdesk import auth, board, control, ledger, standing
from nightdesk.db import DB
from nightdesk.server import create_app
from tests.util import TempCase

ORIGIN = {"origin": "http://localhost"}


class ScreenDoneTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")
        with self.db as conn:
            self.chief, _ = ledger.ensure_session(conn, "claude", "chief-conv-1", name="Chief", name_source="user", turns=1)
            self.app_s, _ = ledger.ensure_session(conn, "claude", "app-conv-7", cwd=str(self.tmp), name="Lantern",
                                                  name_source="user", turns=1)
            conn.execute("UPDATE sessions SET status='live', activity='working' WHERE session_id=?", (self.app_s,))
        standing.add(self.db, "claude", "chief-conv-1", "Chief", str(self.tmp), role="chief")

    def to(self, sid):
        return self.db.query("SELECT text, kind, item_id FROM messages WHERE to_session_id=? ORDER BY id", (sid,))

    def test_tells_the_asking_session_and_the_chief_and_changes_nothing(self):
        n = board.add(self.db, "decision", "Sign in to the store console on the host screen?", by=self.app_s,
                      session_id=self.app_s, screen=True)
        before = dict(board.get(self.db, n))
        out = board.screen_done(self.db, n)
        self.assertEqual(out["told"], ["Lantern", "the chief"])
        m = self.to(self.app_s)
        self.assertEqual(len(m), 1)
        self.assertEqual((m[0]["kind"], m[0]["item_id"]), ("reply", n))            # the owner's own word: it opens a loop
        self.assertIn("host-screen step for whiteboard item %d" % n, m[0]["text"])
        self.assertIn("--follows %d" % n, m[0]["text"])
        self.assertIn("Done on screen for item %d" % n, self.to(self.chief)[0]["text"])
        self.assertEqual(dict(board.get(self.db, n)), before)                       # the line itself is unchanged
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM presses")[0][0], 0)    # and it is not a press

    def test_the_board_shows_who_asked_and_what_it_is_doing(self):
        n = board.add(self.db, "decision", "Approve the sign-in on the host screen?", by=self.app_s,
                      session_id=self.app_s, screen=True)
        it = next(i for i in board.view(self.db)["waiting"] if i["id"] == n)
        self.assertEqual((it["asker_name"], it["asker_activity"]), ("Lantern", "working"))
        with self.db as conn:
            conn.execute("UPDATE sessions SET status='ended' WHERE session_id=?", (self.app_s,))
        it = next(i for i in board.view(self.db)["waiting"] if i["id"] == n)
        self.assertEqual(it["asker_activity"], "ended")
        plain = board.add(self.db, "decision", "Ship it?", by=self.app_s, session_id=self.app_s)
        it = next(i for i in board.view(self.db)["waiting"] if i["id"] == plain)
        self.assertEqual(it["asker_name"], "Lantern")      # an open decision carries it too (the page shows it only
                                                           # when the asker is idle or stopped: test_board_first)

    def test_only_open_host_screen_lines(self):
        plain = board.add(self.db, "decision", "Ship it?", by=self.app_s, session_id=self.app_s)
        with self.assertRaises(control.Refused):
            board.screen_done(self.db, plain)
        done = board.add(self.db, "task", "Signed in", by=self.app_s, session_id=self.app_s, screen=True, done=True)
        with self.assertRaises(control.Refused):
            board.screen_done(self.db, done)
        board_made = board.add(self.db, "task", "The Claude token is not working", by="board", screen=True)
        self.assertEqual(board.screen_done(self.db, board_made)["told"], ["the chief"])   # no session asked: the chief only

    def test_through_the_page_only_signed_in_and_same_origin(self):
        n = board.add(self.db, "decision", "Sign in on the host screen?", by=self.app_s, session_id=self.app_s, screen=True)
        c = TestClient(create_app(self.db, data=self.data, config=self.config, adapters={}, background=False),
                       base_url="http://localhost")
        self.assertEqual(c.post(f"/api/items/{n}/screen-done", json={}, headers=ORIGIN).status_code, 401)
        auth.set_passphrase(self.config, "correct horse battery")
        c.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        self.assertEqual(c.post(f"/api/items/{n}/screen-done", json={}).status_code, 403)
        r = c.post(f"/api/items/{n}/screen-done", json={}, headers=ORIGIN)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["told"], ["Lantern", "the chief"])
