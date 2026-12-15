"""The Done panel spans days and names each line's project; folded board sections are remembered."""
import pathlib
from datetime import date, timedelta

from starlette.testclient import TestClient

from nightdesk import auth, board, control, ledger, prefs, standing
from nightdesk.db import DB
from nightdesk.server import create_app
from tests.util import TempCase

ORIGIN = {"origin": "http://localhost"}
WEB = pathlib.Path(__file__).resolve().parent.parent / "web" / "static"


def at(day: date) -> str:
    return f"{day.isoformat()}T12:00:00.000Z"


class DoneAndFoldsTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")
        shop = self.tmp / "shop"
        shop.mkdir()
        with self.db as conn:
            self.chief, _ = ledger.ensure_session(conn, "claude", "chief-conv-1", cwd=str(self.tmp / "office"),
                                                  name="Chief", name_source="user", turns=1)
            self.shop, _ = ledger.ensure_session(conn, "claude", "shop-conv-2", cwd=str(shop), name="Shop",
                                                 name_source="user", turns=1)
        standing.add(self.db, "claude", "chief-conv-1", "Chief", str(self.tmp / "office"), role="chief")
        self.today = date.fromisoformat(board.today())

    def done(self, text, day, **kw):
        n = board.add(self.db, "task", text, done=True, **kw)
        with self.db as conn:
            conn.execute("UPDATE items SET done_at=? WHERE id=?", (at(day), n))
        return n

    def test_lines_over_a_span_of_days_with_their_project(self):
        a = self.done("Shop: checkout fixed", self.today, by=self.shop)                       # posted by the session
        b = self.done("Shop: logo swapped", self.today - timedelta(days=2), by=self.chief, session_id=self.shop)
        c = self.done("Overnight: Claude Code updated", self.today - timedelta(days=1), by="board")
        d = self.done("Chief: sorted the inbox", self.today - timedelta(days=10), by=self.chief)
        r = board.done_lines(self.db)
        self.assertEqual([i["id"] for i in r["lines"]], [a])
        self.assertEqual(r["lines"][0]["project"], "shop")
        week = board.done_lines(self.db, start=(self.today - timedelta(days=6)).isoformat(), end=self.today.isoformat())
        self.assertEqual([i["id"] for i in week["lines"]], [a, c, b])                          # newest first
        self.assertEqual({i["id"]: i["project"] for i in week["lines"]}, {a: "shop", b: "shop", c: board.OFFICE})
        self.assertEqual(week["projects"], ["shop", board.OFFICE])
        self.assertEqual(week["lines"][1]["day"], (self.today - timedelta(days=1)).isoformat())
        back = board.done_lines(self.db, start=self.today.isoformat(), end=(self.today - timedelta(days=30)).isoformat())
        self.assertIn(d, [i["id"] for i in back["lines"]])                                     # a reversed span is swapped
        self.assertEqual(board.done_lines(self.db, start="2000-01-01")["from"],
                         (self.today - timedelta(days=board.MAX_DONE_DAYS - 1)).isoformat())   # capped
        with self.assertRaises(control.Refused):
            board.done_lines(self.db, start="last week")
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, name, created_at) VALUES (?,?,?)", (str(self.tmp / "shop"), "Storefront",
                                                                                      at(self.today)))
        self.assertEqual(board.done_lines(self.db)["lines"][0]["project"], "Storefront")      # the project's own name

    def test_folds_are_saved_and_waiting_on_you_never_folds(self):
        self.assertEqual(prefs.folds(self.db), {})
        prefs.save_fold(self.db, "done", True)
        prefs.save_fold(self.db, "parked", False)
        self.assertEqual(prefs.folds(self.db), {"done": True, "parked": False})
        for bad in ("waiting-on-you", "Done Today", "", None, "x" * 41):
            with self.assertRaises(ValueError):
                prefs.save_fold(self.db, bad, True)

    def test_the_page_reads_and_saves_them(self):
        app = create_app(self.db, data=self.data, config=self.config, adapters={}, background=False)
        c = TestClient(app, base_url="http://localhost")
        self.assertEqual(c.post("/api/board/fold", json={"section": "done", "folded": True}, headers=ORIGIN).status_code, 401)
        auth.set_passphrase(self.config, "correct horse battery")
        c.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        self.assertEqual(c.post("/api/board/fold", json={"section": "done", "folded": True}).status_code, 403)
        self.assertEqual(c.post("/api/board/fold", json={"section": "done", "folded": True}, headers=ORIGIN).status_code, 200)
        self.assertEqual(c.post("/api/board/fold", json={"section": "waiting-on-you", "folded": True},
                                headers=ORIGIN).status_code, 409)
        a = self.done("Shop: checkout fixed", self.today - timedelta(days=3), by=self.shop)
        v = c.get("/api/board").json()
        self.assertEqual(v["folds"], {"done": True})
        self.assertEqual(v["done_range"]["lines"], [])
        frm = (self.today - timedelta(days=6)).isoformat()
        v = c.get(f"/api/board?done_from={frm}&done_to={self.today.isoformat()}").json()
        self.assertEqual([i["id"] for i in v["done_range"]["lines"]], [a])
        self.assertEqual(c.get("/api/board?done_from=nonsense").json()["done_range"]["from"], self.today.isoformat())

    def test_the_page_has_no_read_ticks_and_keeps_waiting_on_you_open(self):
        js = (WEB / "app.js").read_text()
        self.assertNotIn("Mark as read", js)
        self.assertIn('const NEVER_FOLDED = ["waiting-on-you"]', js)
        self.assertIn("/api/board/fold", js)
        self.assertIn("done_from=", js)
