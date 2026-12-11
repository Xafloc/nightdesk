"""Open loops: mail from the chief or the owner is watched until it comes back."""
import time
import uuid

from nightdesk import board, control, ledger, loops, mail, standing
from nightdesk.db import DB
from tests.util import TempCase


class LoopsTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")
        with self.db as conn:
            self.chief, _ = ledger.ensure_session(conn, "claude", "chief-conv-1", name="Chief", name_source="user", turns=1)
            self.app, _ = ledger.ensure_session(conn, "claude", "app-conv-2", cwd=str(self.tmp), name="MobileApp",
                                                name_source="user", turns=1)
        standing.add(self.db, "claude", "chief-conv-1", "Chief", str(self.tmp), role="chief")
        self.live(self.app, "idle")
        self.assertEqual(loops.run(self.db), {"opened": 0, "told": 0, "mail": False})   # first pass sets the start

    def live(self, sid, activity, at=None):
        with self.db as conn:
            conn.execute("UPDATE sessions SET status='live', activity=?, activity_at=? WHERE session_id=?",
                         (activity, at or ledger.now_iso(), sid))

    def deliver(self, mid):
        with self.db as conn:
            conn.execute("UPDATE messages SET state='delivered', delivered_at=? WHERE id=?", (ledger.now_iso(), mid))

    def stop(self, sid):
        with self.db as conn:
            conn.execute("INSERT INTO events(event_id, session_id, agent, event, ts, ingested_at) VALUES (?,?,?,?,?,?)",
                         (str(uuid.uuid4()), sid, "claude", "Stop", ledger.now_iso(), ledger.now_iso()))

    def to_chief(self):
        return [r["text"] for r in self.db.query("SELECT text FROM messages WHERE to_session_id=? AND kind='clock'",
                                                 (self.chief,))]

    def test_an_answer_closes_the_loop_and_shows_on_the_item(self):
        n = board.add(self.db, "decision", "Sign in to the store?", by=self.chief)
        board.press(self.db, n, "yes")
        m = mail.send(self.db, self.app, "Owner said yes, go ahead", sender=self.chief, kind="mail", item_id=n)
        self.deliver(m)
        self.assertEqual(loops.run(self.db)["opened"], 1)
        it = next(i for i in board.view(self.db)["answered"] if i["id"] == n)
        self.assertEqual([t["state"] for t in it["trail"]], ["open"])
        self.deliver(mail.send(self.db, self.chief, "Still signed out.", sender=self.app, kind="mail"))
        self.stop(self.app)
        self.assertEqual(loops.run(self.db, time.time() + 600)["told"], 0)         # it answered: nothing to tell
        it = next(i for i in board.view(self.db)["answered"] if i["id"] == n)
        self.assertEqual(it["trail"][0]["state"], "answered")
        self.assertEqual(self.to_chief(), [])

    def test_finishing_without_an_answer_tells_the_chief_once(self):
        n = board.add(self.db, "decision", "Upload the build?", by=self.chief)
        # No --item: the chief's own words name it.
        self.deliver(mail.send(self.db, self.app, f"Owner pressed YES on board item {n}. Upload it.",
                               sender=self.chief, kind="mail"))
        loops.run(self.db)
        self.stop(self.app)
        self.assertEqual(loops.run(self.db)["told"], 0)                            # within the grace period
        out = loops.run(self.db, time.time() + 120)
        self.assertEqual((out["told"], out["mail"]), (1, True))
        self.assertIn(f"MobileApp finished its turn after your mail about item {n}", self.to_chief()[0])
        self.assertEqual(loops.run(self.db, time.time() + 300)["told"], 0)         # told once
        self.assertEqual(len(self.to_chief()), 1)

    def test_owner_reply_to_a_session_reaches_the_chief_when_it_finishes(self):
        self.deliver(mail.send(self.db, self.app, "Can you also bump the version?"))   # the page: owner, reply
        loops.run(self.db)
        self.stop(self.app)
        loops.run(self.db, time.time() + 120)
        self.assertIn('the owner wrote to MobileApp directly ("Can you also bump the version?")', self.to_chief()[0])

    def test_question_stopped_and_quiet_are_told(self):
        self.deliver(mail.send(self.db, self.app, "Do the thing", sender=self.chief, kind="mail"))
        loops.run(self.db)
        self.live(self.app, "waiting")
        self.assertEqual(loops.run(self.db)["told"], 0)
        loops.run(self.db, time.time() + loops.WAIT_AFTER + 5)
        self.assertIn("stopped at a question", self.to_chief()[-1])
        self.live(self.app, "working")
        self.deliver(mail.send(self.db, self.app, "And the other thing", sender=self.chief, kind="mail"))
        loops.run(self.db)
        loops.run(self.db, time.time() + loops.QUIET_AFTER + 5)
        self.assertIn("still busy 90 minutes", self.to_chief()[-1])
        self.deliver(mail.send(self.db, self.app, "Last one", sender=self.chief, kind="mail"))
        loops.run(self.db)
        with self.db as conn:
            conn.execute("UPDATE sessions SET status='lost' WHERE session_id=?", (self.app,))
        loops.run(self.db)
        self.assertIn("stopped running", self.to_chief()[-1])

    def test_fyi_broadcasts_queued_and_mail_to_the_chief_open_no_loop(self):
        self.deliver(mail.send(self.db, self.app, "Thanks, nothing more.", sender=self.chief, kind="mail", fyi=True))
        self.deliver(mail.send(self.db, self.app, "Everyone: stand by.", kind="broadcast"))
        self.deliver(mail.send(self.db, self.chief, "From the owner"))
        queued = mail.send(self.db, self.app, "Later", sender=self.chief, kind="mail")
        self.assertEqual(loops.run(self.db)["opened"], 0)
        self.deliver(queued)                                                        # delivered later: picked up then
        self.assertEqual(loops.run(self.db)["opened"], 1)
        with self.assertRaises(control.Refused):
            mail.send(self.db, self.app, "x", sender=self.chief, kind="mail", item_id=9999)

    def test_a_follow_up_links_to_the_answered_item(self):
        n = board.add(self.db, "decision", "Sign in to the store?", by=self.chief)
        board.press(self.db, n, "yes")
        f = board.add(self.db, "decision", "Still signed out. Sign in in its tab?", by=self.chief, follows=n)
        v = board.view(self.db)
        self.assertEqual(next(i for i in v["waiting"] if i["id"] == f)["follows"], n)
        self.assertEqual([x["id"] for x in next(i for i in v["answered"] if i["id"] == n)["followed_by"]], [f])
        self.assertEqual(next(i for i in v["waiting"] if i["id"] == f)["follows_item"],
                         {"id": n, "summary": "Sign in to the store?", "state": "answered", "answer": "yes"})
        with self.assertRaises(control.Refused):
            board.add(self.db, "decision", "Orphan?", by=self.chief, follows=9999)
