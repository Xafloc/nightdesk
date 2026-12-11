"""Phase 5: the whiteboard. Presses come only from the signed-in page; the chief verifies them."""
import os
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

from starlette.testclient import TestClient

from nightdesk import auth, board, control, ledger, mail, standing, workspaces
from nightdesk.db import DB
from nightdesk.paths import REPO
from nightdesk.server import create_app
from tests.util import TempCase

ORIGIN = {"origin": "http://localhost"}


class BoardTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")
        with self.db as conn:
            self.chief, _ = ledger.ensure_session(conn, "claude", "chief-conv-1", name="Chief", name_source="user", turns=1)
            self.site, _ = ledger.ensure_session(conn, "claude", "site-conv-22", cwd=str(self.tmp), name="Website",
                                                 name_source="user", turns=1)
        standing.add(self.db, "claude", "chief-conv-1", "Chief", str(self.tmp), role="chief")

    def mails(self):
        return [r["text"] for r in self.db.query("SELECT text FROM messages WHERE to_session_id=? ORDER BY id", (self.chief,))]

    def test_lines_get_permanent_numbers_and_land_in_their_sections(self):
        a = board.add(self.db, "decision", "Archive the two old test folders?", by=self.chief, recommendation="Yes",
                      reasoning="Nothing reads them.", detail="tmp-a and tmp-b, 2 GB")
        b = board.add(self.db, "task", "Website: dark mode", by=self.chief, session_id=self.site)
        c = board.add(self.db, "note", "The backup stopped on Sunday.", by=self.chief)
        d = board.add(self.db, "task", "Sorted the inbox", by=self.chief, done=True)
        self.assertEqual([a, b, c, d], sorted([a, b, c, d]))
        v = board.view(self.db)
        self.assertEqual([i["id"] for i in v["waiting"]], [a])
        self.assertEqual([i["id"] for i in v["in_process"]], [b])
        self.assertEqual(v["in_process"][0]["session_name"], "Website")
        self.assertEqual([i["id"] for i in v["notes"]], [c])
        self.assertEqual([i["id"] for i in v["done"]], [d])
        self.assertEqual(board.waiting_count(self.db), 1)               # notes never count as waiting
        board.finish(self.db, b, self.chief)
        board.withdraw(self.db, a, self.chief)
        v = board.view(self.db)
        self.assertEqual((len(v["waiting"]), sorted(i["id"] for i in v["done"])), (0, [b, d]))
        n = board.add(self.db, "decision", "Again?", by=self.chief)
        self.assertGreater(n, d)                                          # numbers are never reused
        with self.assertRaises(control.Refused):
            board.add(self.db, "decision", "   ", by=self.chief)

    def test_press_record_mail_and_verify(self):
        n = board.add(self.db, "decision", "Restart the backup job?", by=self.chief)
        self.assertIn("has not answered", board.verify(self.db, n))
        self.assertIn("No press has been recorded", board.verify(self.db, n))
        out = board.press(self.db, n, "yes")
        self.assertEqual(out["chief"], "Recorded and sent to the chief.")
        self.assertIn(f"press verify {n}", self.mails()[-1])
        self.assertTrue(mail.framed(self.db, self.db.query("SELECT * FROM messages ORDER BY id DESC LIMIT 1")[0])
                        .startswith("[Nightdesk whiteboard]"))
        v = board.verify(self.db, n)
        self.assertIn("answered YES by the owner", v)
        self.assertRegex(v, r"\n  \S+ YES")
        with self.assertRaises(control.Refused):
            board.press(self.db, n, "no")                                 # already answered
        board.press(self.db, n, "reopen")
        self.assertEqual(board.get(self.db, n)["state"], "open")
        board.press(self.db, n, "chat", text="Only if it is quiet.")
        self.assertIn("Only if it is quiet.", self.mails()[-1])
        self.assertEqual(board.get(self.db, n)["state"], "open")         # CHAT is not an answer
        for bad in (("dismiss", {}), ("chat", {"text": " "}), ("later", {"later": "someday"}), ("explode", {})):
            with self.assertRaises(control.Refused):
                board.press(self.db, n, bad[0], **bad[1])

    def test_later_parks_and_comes_back(self):
        n = board.add(self.db, "decision", "Renew the domain?", by=self.chief)
        now = time.time()
        board.press(self.db, n, "later", later="hour", now=now)
        it = board.get(self.db, n)
        self.assertEqual((it["state"], round(it["parked_until"] - now)), ("parked", 3600))
        self.assertIn("parked by the owner", board.verify(self.db, n))
        self.assertEqual(board.unpark(self.db, now=now + 60), [])
        self.assertEqual(board.unpark(self.db, now=now + 3601), [n])
        self.assertEqual(board.get(self.db, n)["state"], "open")
        self.assertIn(f"item {n}", self.mails()[-1])
        board.press(self.db, n, "later", later="tomorrow", now=now)
        until = time.localtime(board.get(self.db, n)["parked_until"])
        self.assertEqual((until.tm_hour, until.tm_min), (board.MORNING_HOUR, 0))

    def test_a_rule_exists_only_after_yes(self):
        n = board.add(self.db, "rule", "Dependabot patch bumps", by=self.chief,
                      detail="Merge patch-level dependency updates when tests pass, without asking.")
        self.assertEqual(board.rules(self.db), [])
        self.assertEqual(board.view(self.db)["waiting"][0]["kind"], "rule")
        board.press(self.db, n, "yes")
        self.assertEqual([r["text"] for r in board.rules(self.db)],
                         ["Merge patch-level dependency updates when tests pass, without asking."])
        board.press(self.db, n, "reopen")                                 # taking it back retires the rule
        self.assertEqual(board.rules(self.db), [])

    def test_notes_and_no_chief(self):
        n = board.add(self.db, "note", "Yes, the cert renews on its own.", by=self.chief)
        board.press(self.db, n, "reply", text="Thanks, and the staging one?")
        self.assertIn("staging one", self.mails()[-1])
        board.press(self.db, n, "dismiss")
        self.assertEqual(board.view(self.db)["notes"], [])
        standing.remove(self.db, "chief-conv-1")
        m = board.add(self.db, "decision", "Anyone there?", by="owner")
        self.assertIn("No chief has a desk", board.press(self.db, m, "yes")["chief"])
        self.assertIn("answered YES", board.verify(self.db, m))           # still recorded

    def test_workspace_filter_and_days(self):
        w = workspaces.create(self.db, "Client")["id"]
        workspaces.assign_project(self.db, self.data, str(self.tmp), w)
        a = board.add(self.db, "decision", "About the website", by=self.chief, session_id=self.site)
        b = board.add(self.db, "decision", "About everything", by=self.chief)
        other = workspaces.create(self.db, "Home")["id"]
        self.assertEqual(board.get(self.db, a)["workspace_id"], w)        # from the session's workspace
        self.assertEqual([i["id"] for i in board.view(self.db, w)["waiting"]], [a, b])
        self.assertEqual([i["id"] for i in board.view(self.db, other)["waiting"]], [b])
        self.assertEqual([i["id"] for i in board.view(self.db, "none")["waiting"]], [b])
        board.press(self.db, b, "no")
        self.assertEqual([i["id"] for i in board.view(self.db)["answered"]], [b])
        self.assertEqual(board.view(self.db, day="2000-01-01")["answered"], [])
        self.assertIn(board.today(), board.view(self.db)["days"])

    def test_no_command_a_session_can_run_records_a_press(self):
        """Presses are written only by board.press, and only the signed-in page calls it."""
        callers = []
        for f in (REPO / "nightdesk").rglob("*.py"):
            src = f.read_text()
            if f.name != "board.py" and re.search(r"board\.press\(", src):
                callers.append(f.name)
            if f.name != "board.py" and re.search(r"INSERT INTO presses", src):
                callers.append(f.name + " (direct insert)")
        self.assertEqual(callers, ["server.py"])
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
        env.update(NIGHTDESK_DATA=str(self.data), NIGHTDESK_CONFIG=str(self.config), CLAUDE_CODE_SESSION_ID="chief-conv-1")
        self.db.conn.commit()
        run = lambda *a: subprocess.run([sys.executable, "-m", "nightdesk", *a], capture_output=True, text=True, env=env, timeout=30)
        p = run("board", "ask", "Delete the old logs?", "--recommend", "yes", "--why", "90 days old")
        self.assertEqual(p.returncode, 0, p.stderr)
        n = int(re.search(r"Item (\d+)", p.stdout).group(1))
        self.assertEqual(board.get(self.db, n)["created_by"], self.chief)
        p = run("press", "verify", str(n))
        self.assertIn("has not answered", p.stdout)
        p = run("press", "yes", str(n))                                   # there is no such command
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM presses")[0][0], 0)

    def test_presses_through_the_page(self):
        app = create_app(self.db, data=self.data, config=self.config, adapters={}, background=False)
        c = TestClient(app, base_url="http://localhost")
        n = board.add(self.db, "decision", "Ship it?", by=self.chief)
        self.assertEqual(c.post(f"/api/items/{n}/press", json={"action": "yes"}, headers=ORIGIN).status_code, 401)
        self.assertEqual(c.post(f"/api/items/{n}/press", json={"action": "yes"}).status_code, 403)
        auth.set_passphrase(self.config, "correct horse battery")
        c.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        r = c.post(f"/api/items/{n}/press", json={"action": "later", "later": "week"}, headers=ORIGIN)
        self.assertEqual(r.status_code, 200, r.text)
        v = c.get("/api/board").json()
        self.assertEqual([i["id"] for i in v["parked"]], [n])
        self.assertEqual(c.get("/api/shell").json()["waiting"], 0)
        r = c.post(f"/api/items/{n}/press", json={"action": "reopen"}, headers=ORIGIN)
        self.assertEqual(c.get("/api/shell").json()["waiting"], 1)
        d = board.add(self.db, "task", "Done thing", by=self.chief, done=True)
        c.post(f"/api/items/{d}/read", json={"read": True}, headers=ORIGIN)
        self.assertEqual(board.get(self.db, d)["read"], 1)
        self.assertEqual(c.post("/api/board/poke", json={}, headers=ORIGIN).status_code, 200)


if __name__ == "__main__":
    unittest.main()
