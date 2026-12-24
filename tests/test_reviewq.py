"""The review queue and its two desk slots: one card per reviewer, a fresh read-only session per review, ended and
cleaned up once it has recorded."""
import os
from datetime import datetime, timedelta, timezone
from unittest import mock

from nightdesk import checks, control, ledger, reviewq
from nightdesk.control import Refused
from tests.test_checks import ChecksBase, head
from tests.test_review import Recorder


class ReviewQueueTest(ChecksBase):
    def setUp(self):
        super().setUp()
        self.rec = Recorder()
        self.ads = {"claude": self.rec}
        p = mock.patch.object(control, "end", lambda db, data, tmux, adapter, sid, **kw: self.ended.append(sid) or {})
        p.start()
        self.addCleanup(p.stop)
        self.ended = []

    def tick(self, now=None):
        return reviewq.dispatch(self.db, self.data, self.tmux, self.ads, self.settings, now)

    def test_only_the_owner_or_the_chief_calls_the_desks_in(self):
        with self.assertRaisesRegex(Refused, "Only the owner, or the chief"):
            reviewq.set_slots(self.db, self.data, True, self.builder)
        self.assertEqual(reviewq.set_slots(self.db, self.data, True, "owner"), ["code-review", "grok"])
        self.assertTrue(reviewq.slot_on(self.db, "code-review"))

    def test_a_queued_review_waits_until_the_desk_is_called_in(self):
        it = reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.assertTrue(it["new"])
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.tmux.started, [])
        self.assertIn("not called in yet", reviewq.waiting_line(self.db, it))

    def test_one_review_at_a_time_named_after_the_desk(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.info["number"] = 8
        reviewq.enqueue(self.db, str(self.repo), 8, "code-review", self.builder)
        self.assertEqual(self.tick(), ["#7 code-review: started"])
        self.assertEqual(self.rec.kw["name"], "Reviewer")
        self.assertIn("/code-review medium", self.rec.kw["prompt"])
        self.assertEqual(self.tick(), [])                                  # busy: #8 waits
        self.assertEqual(len(self.tmux.started), 1)

    def test_a_recorded_review_ends_the_session_removes_the_worktree_and_starts_the_next(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.tick()
        it = self.db.query("SELECT * FROM review_queue WHERE pr=7")[0]
        self.assertTrue(os.path.isdir(it["worktree"]))
        os.makedirs(os.path.join(it["worktree"], "tests", "__pycache__"))      # a test run's caches
        checks.record_review(self.db, self.data, it["session_id"], it["worktree"], 7, 0, "Clean.")
        self.assertEqual(self.tick(), ["#7 code-review: done"])
        self.assertEqual(self.ended, [it["session_id"]])
        self.assertFalse(os.path.exists(it["worktree"]))
        self.assertEqual(self.db.query("SELECT state FROM review_queue WHERE pr=7")[0]["state"], "done")
        self.info["number"] = 9
        reviewq.enqueue(self.db, str(self.repo), 9, "code-review", self.builder)
        self.assertEqual(self.tick(), ["#9 code-review: started"])

    def test_a_reviewer_that_replies_and_sits_idle_is_ended_and_the_chief_told(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.tick()
        it = self.db.query("SELECT * FROM review_queue WHERE pr=7")[0]
        old = (datetime.now(timezone.utc) - timedelta(minutes=40)).isoformat()
        with self.db as conn:
            conn.execute("INSERT INTO turns(session_id, uuid, role, ts, text) VALUES (?,?,?,?,?)",
                         (it["session_id"], "t1", "assistant", "t", "Done, but I forgot to record."))
            ledger.set_live(conn, it["session_id"])
            conn.execute("UPDATE sessions SET activity='idle', activity_at=? WHERE session_id=?", (old, it["session_id"]))
        self.assertEqual(self.tick(), ["#7 code-review: failed (idle)"])
        self.assertEqual(self.ended, [it["session_id"]])
        m = self.db.query("SELECT text FROM messages ORDER BY id DESC LIMIT 1")[0]["text"]
        self.assertIn("did not finish its review of #7", m)

    def test_no_duplicate_of_a_queued_or_running_item(self):
        a = reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        b = reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.assertEqual((a["id"], b["new"]), (b["id"], False))

    def test_grok_needs_to_be_allowed_in_the_project(self):
        with self.assertRaisesRegex(Refused, "not allowed in this project"):
            reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)
