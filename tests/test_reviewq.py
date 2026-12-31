"""The review queue and its two desk slots: one card per reviewer, a fresh read-only session per review, ended and
cleaned up once it has recorded."""
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from nightdesk import checks, control, ledger, reviewq
from nightdesk.control import Refused
from tests.test_checks import ChecksBase, commit, head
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

    def idle(self, sid, minutes=1):
        when = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
        with self.db as conn:
            ledger.set_live(conn, sid)
            conn.execute("UPDATE sessions SET activity='idle', activity_at=? WHERE session_id=?", (when, sid))

    def tick(self, now=None):
        return reviewq.dispatch(self.db, self.data, self.tmux, self.ads, self.settings, now)

    def test_only_the_owner_or_the_chief_calls_the_desks_in(self):
        with self.assertRaisesRegex(Refused, "Only the owner, or the chief"):
            reviewq.set_slots(self.db, self.data, True, self.builder)
        self.assertEqual(reviewq.set_slots(self.db, self.data, True, "owner"), ["code-review", "grok", "claude"])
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
        self.assertEqual(self.rec.kw["name"], "Reviewer #7")          # one card per slot, one name per review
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
        self.assertEqual(self.tick(), [])                                  # recorded, but its turn is not over
        self.idle(it["session_id"])
        self.assertEqual(self.tick(), ["#7 code-review: done"])
        self.assertEqual(self.ended, [it["session_id"]])
        self.assertFalse(os.path.exists(it["worktree"]))
        self.assertEqual(self.db.query("SELECT state FROM review_queue WHERE pr=7")[0]["state"], "done")
        self.info["number"] = 9
        reviewq.enqueue(self.db, str(self.repo), 9, "code-review", self.builder)
        self.assertEqual(self.tick(), ["#9 code-review: started"])

    def _running(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.tick()
        return dict(self.db.query("SELECT * FROM review_queue WHERE pr=7")[0])

    def test_a_review_of_a_replaced_head_stops_at_once_when_a_newer_one_is_queued(self):
        it = self._running()                                              # owner item 770: stale runs cost 12-15 min
        commit(self.repo, "n.txt", "n\n", "a newer head")
        self.info["headRefOid"] = head(self.repo)
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)   # its new head, queued
        with self.db as conn:                                             # a check just made: no 2-minute wait now
            conn.execute("INSERT INTO kv(key, value) VALUES (?, '0')", (f"reviewq_head_check_{it['id']}",))
        with mock.patch("nightdesk.review.head_now", lambda repo, pr: self.info["headRefOid"]):   # GitHub decides
            did = self.tick(1)
        self.assertIn("#7 code-review: cancelled (its head moved on)", did)
        self.assertEqual(self.ended, [it["session_id"]])
        new = dict(self.db.query("SELECT * FROM review_queue WHERE pr=7 AND id<>?", (it["id"],))[0])
        import subprocess                                                 # its worktree was removed; the new review's
        at = subprocess.run(["git", "-C", new["worktree"], "rev-parse", "HEAD"], capture_output=True, text=True)
        self.assertEqual(at.stdout.strip(), self.info["headRefOid"])      # (named by the PR) is on the new head
        row = self.db.query("SELECT state, note FROM review_queue WHERE id=?", (it["id"],))[0]
        self.assertEqual(row["state"], "cancelled")
        self.assertIn("would not count", row["note"])
        self.assertIn("#7 code-review: started", did)                     # the new head's review starts in its place
        self.assertNotIn("#7 code-review: requeued for its new head", did)   # one was queued already

    def test_a_waiting_row_forces_one_github_read_then_the_two_minute_cap_holds(self):
        it = self._running()                                              # #208's second review: never every tick
        now = datetime.now(timezone.utc).timestamp()
        asked = []

        def queue_other():
            with self.db as conn:
                conn.execute("INSERT INTO review_queue(pr, repo, cwd, head, kind, caller, state, created_at)"
                             " VALUES (7, ?, ?, ?, 'grok', ?, 'queued', 't')", (it["repo"], it["cwd"], "e" * 40, self.builder))
        with mock.patch("nightdesk.review.head_now", lambda repo, pr: asked.append(pr) or it["head"]):
            self.tick(now)                                                # the first, unforced read
            queue_other()
            self.tick(now + 30)                                           # a new row: one read at once
            self.tick(now + 60)                                           # still waiting: the cap holds
            self.tick(now + 90)
            queue_other()
            self.tick(now + 100)                                          # another new row: one more read
        self.assertEqual(asked, [7, 7, 7])

    def test_a_stopped_review_is_requeued_for_everyone_who_asked(self):
        with self.db as conn:
            other, _ = ledger.ensure_session(conn, "claude", "c-other2", status_if_new="live", name="Other", name_source="user")
        it = self._running()
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", other)  # a second caller of the same review
        commit(self.repo, "q.txt", "q\n", "pushed")
        self.info["headRefOid"] = head(self.repo)
        with mock.patch("nightdesk.review.head_now", lambda repo, pr: self.info["headRefOid"]):
            self.tick(datetime.now(timezone.utc).timestamp() + 400)
        new = self.db.query("SELECT * FROM review_queue WHERE pr=7 AND id<>?", (it["id"],))[0]
        self.assertEqual(reviewq._callers(dict(new)), [self.builder, other])
        for to in (self.builder, other):
            self.assertTrue(self.db.query("SELECT 1 FROM messages WHERE to_session_id=? AND text LIKE '%was stopped%'", (to,)))
        self.assertEqual(reviewq.requeue_command({"pr": 7, "kind": "grok"}), "nd review 7 --by grok")
        self.assertEqual(reviewq.requeue_command({"pr": 7, "kind": "code-review"}), "nd review 7 --code-review")
        self.assertEqual(reviewq.requeue_command({"pr": 7, "kind": "claude"}), "nd checks 7 --start --sensitive")

    def test_a_stopped_reviews_callers_join_a_review_of_the_new_head_already_queued(self):
        with self.db as conn:
            other, _ = ledger.ensure_session(conn, "claude", "c-other3", status_if_new="live", name="Other", name_source="user")
        it = self._running()
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", other)  # joined the review that gets stopped
        commit(self.repo, "r.txt", "r\n", "pushed")
        self.info["headRefOid"] = head(self.repo)
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)   # the new head, queued by the builder
        with mock.patch("nightdesk.review.head_now", lambda repo, pr: self.info["headRefOid"]):
            did = self.tick(datetime.now(timezone.utc).timestamp() + 400)
        self.assertIn("#7 code-review: its callers joined the new head's review", did)
        new = self.db.query("SELECT * FROM review_queue WHERE pr=7 AND head=?", (self.info["headRefOid"],))
        self.assertEqual(len(new), 1)                                     # no second review of the new head
        self.assertEqual(reviewq._callers(dict(new[0])), [self.builder, other])
        told = lambda to: self.db.query("SELECT 1 FROM messages WHERE to_session_id=? AND text LIKE '%already queued%'", (to,))
        self.assertTrue(told(other))                                      # told it will reach them
        self.assertFalse(told(self.builder))                              # who queued it knows

    def test_a_newer_row_naming_an_older_head_never_stops_the_live_review(self):
        it = self._running()                                              # #208's review: a false cancel
        live = it["head"]                                                 # the review runs on the live head, and
        with self.db as conn:                                             # later rows name an intermediate head:
            for state in ("done", "queued"):                              # one finished, one waiting to be retargeted
                conn.execute("INSERT INTO review_queue(pr, repo, cwd, head, kind, caller, state, created_at)"
                             " VALUES (7, ?, ?, ?, 'grok', ?, ?, 't')", (it["repo"], it["cwd"], "e" * 40, self.builder, state))
        with mock.patch("nightdesk.review.head_now", lambda repo, pr: live):
            did = self.tick()
        self.assertFalse([d for d in did if "code-review: cancelled" in d])
        self.assertEqual(self.db.query("SELECT state FROM review_queue WHERE id=?", (it["id"],))[0]["state"], "running")
        self.assertEqual(self.ended, [])

    def test_a_push_with_nothing_queued_is_seen_on_github_at_most_every_two_minutes(self):
        it = self._running()
        now = datetime.now(timezone.utc).timestamp()
        asked = []
        with mock.patch("nightdesk.review.head_now", lambda repo, pr: asked.append(pr) or it["head"]):
            self.assertEqual(self.tick(now), [])                          # still its head
            self.assertEqual(self.tick(now + 30), [])                     # not asked again so soon
        self.assertEqual(asked, [7])
        with mock.patch("nightdesk.review.head_now", lambda repo, pr: None):   # gh cannot say: no answer, not a move
            self.assertEqual(self.tick(now + 200), [])
        commit(self.repo, "p.txt", "p\n", "pushed, nothing queued")
        self.info["headRefOid"] = head(self.repo)
        with mock.patch("nightdesk.review.head_now", lambda repo, pr: self.info["headRefOid"]):
            did = self.tick(now + 400)
        self.assertEqual(did[:2], ["#7 code-review: cancelled (its head moved on)", "#7 code-review: requeued for its new head"])
        q = self.db.query("SELECT head, caller FROM review_queue WHERE pr=7 AND id<>?", (it["id"],))
        self.assertEqual([(r["head"], r["caller"]) for r in q], [(self.info["headRefOid"], self.builder)])   # same caller
        told = self.db.query("SELECT text FROM messages WHERE text LIKE '%was stopped and one of the new head is queued%'")
        self.assertEqual(len(told), 1)                                    # the caller, in one line
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key=?", (f"reviewq_head_check_{it['id']}",)))   # tidied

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

    def test_r1_a_grok_review_is_not_ended_before_its_report_is_mailed(self):
        from nightdesk import allow
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        self.ads["grok"] = self.a
        reviewq.set_slots(self.db, self.data, True, "owner", ["grok"])
        reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)
        self.tick()
        it = self.db.query("SELECT * FROM review_queue WHERE pr=7")[0]
        checks.record_review(self.db, self.data, it["session_id"], it["worktree"], 7, 1, "One finding.")
        self.idle(it["session_id"])
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (it["session_id"],))[0][0]
        done = self.data / "grok" / "done"
        done.mkdir(parents=True, exist_ok=True)
        f = done / f"123-{asid}.json"
        f.write_text("{}")                                               # the turn's report, not drained yet
        self.assertEqual(self.tick(), [])
        f.unlink()                                                        # handoff.drain took it
        self.assertEqual(self.tick(), ["#7 grok: done"])

    def test_r1_a_start_that_fails_is_told_and_a_gone_folder_falls_back(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        it = reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        with self.db as conn:
            conn.execute("UPDATE review_queue SET cwd=? WHERE id=?", (str(self.tmp / "gone"), it["id"]))
        self.assertEqual(self.tick(), ["#7 code-review: started"])         # fell back to the repository
        with mock.patch("nightdesk.review.start", side_effect=Refused("gh is down")):
            self.info["number"] = 8
            reviewq.enqueue(self.db, str(self.repo), 8, "code-review", self.builder)
            r = self.db.query("SELECT * FROM review_queue WHERE pr=7")[0]
            checks.record_review(self.db, self.data, r["session_id"], r["worktree"], 7, 0, "ok")
            self.idle(r["session_id"])
            out = self.tick()
            self.assertIn("#8 code-review: could not start (gh is down); will try again", out)
            import time as _t
            later = _t.time() + reviewq.RETRY_AFTER + 1
            self.tick(later)                                              # second try
            out = self.tick(later + reviewq.RETRY_AFTER + 1)              # third: given up
        self.assertIn("#8 code-review: could not start (gh is down)", out)
        texts = [m["text"] for m in self.db.query("SELECT text FROM messages")]
        self.assertTrue(any("did not finish its review of #8" in t and "gh is down" in t for t in texts), texts)

    def test_r1_a_moved_head_is_reviewed_once(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        first = self.head
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        from tests.test_checks import commit
        commit(self.repo, "z.txt", "z\n", "new head")
        self.info["headRefOid"] = head(self.repo)
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.tick()                                                       # the first item reviews the new head
        states = {r["id"]: r["state"] for r in self.db.query("SELECT id, state FROM review_queue")}
        self.assertEqual(sorted(states.values()), ["cancelled", "running"])

    def test_r1_a_disabled_agent_is_refused_at_once(self):
        from nightdesk import allow, registry
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        with mock.patch.object(registry, "adapters", lambda: {"claude": self.rec}):
            with self.assertRaisesRegex(Refused, "not enabled here"):
                reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)

    def test_r1_a_slow_worktree_removal_is_kept_not_stuck(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.tick()
        it = self.db.query("SELECT * FROM review_queue WHERE pr=7")[0]
        checks.record_review(self.db, self.data, it["session_id"], it["worktree"], 7, 0, "ok")
        self.idle(it["session_id"])
        import subprocess
        real = subprocess.run
        def slow(argv, *a, **kw):
            if "remove" in argv:
                raise subprocess.TimeoutExpired(argv, 300)
            return real(argv, *a, **kw)
        with mock.patch.object(reviewq.subprocess, "run", slow):
            self.assertEqual(self.tick(), ["#7 code-review: done"])
        self.assertIn("took too long", self.db.query("SELECT note FROM review_queue WHERE pr=7")[0]["note"])

    def test_r1_queued_reviews_follow_a_moved_project(self):
        from nightdesk import moves
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        new = self.repo.parent / "beta"
        self.repo.rename(new)
        moves.move(self.db, self.data, str(self.repo.resolve().parent / "alpha"), str(new))
        r = self.db.query("SELECT repo, cwd FROM review_queue")[0]
        self.assertEqual((r["repo"], r["cwd"]), (str(new.resolve()), str(new.resolve())))

    def test_r1_a_review_stopped_at_the_trust_question_is_failed_at_once(self):
        import json, time
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.tick()
        it = self.db.query("SELECT * FROM review_queue WHERE pr=7")[0]
        with self.db as conn:
            conn.execute("INSERT INTO prompts(session_id, text, options, hash, first_seen) VALUES (?,?,?,?,?)",
                         (it["session_id"], "Do you trust the files in this folder?",
                          json.dumps([{"key": "trust", "label": "Yes"}, {"key": "untrust", "label": "No"}]), "h", time.time()))
        self.assertEqual(self.tick(), ["#7 code-review: failed (trust)"])
        self.assertEqual(self.ended, [it["session_id"]])

    def test_g4_a_queued_item_whose_head_is_already_reviewed_is_cancelled(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        _, out = self.code_review()
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "Clean.")
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.assertEqual(self.tick(), ["#7 code-review: cancelled (head already covered)"])

    def test_a_code_review_does_not_cover_a_claude_second_review(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["claude"])
        _, out = self.code_review()                                         # the first review, by Claude Code
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "Clean.")
        reviewq.enqueue(self.db, str(self.repo), 7, "claude", self.builder)   # the second, also Claude Code
        did = self.tick()
        self.assertNotIn("#7 claude: cancelled (head already covered)", did)
        self.assertEqual(self.db.query("SELECT state FROM review_queue WHERE kind='claude'")[0]["state"], "running")

    def test_g6_the_wait_line_counts_a_running_review(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.tick()
        self.info["number"] = 8
        it = reviewq.enqueue(self.db, str(self.repo), 8, "code-review", self.builder)
        self.assertIn("1 ahead of it", reviewq.waiting_line(self.db, it))

    def test_a_long_review_reaches_the_mail_whole_or_says_where_the_rest_is(self):
        from nightdesk import handoff
        long = "finding\n" * 1500                                       # 12,000 characters
        text = handoff.report(self.db, self.builder, None, long, 0)
        self.assertIn(long.strip(), text)
        cut = handoff.report(self.db, self.builder, None, "x" * 20_000, 0)
        self.assertIn("cut at 14,000 characters: the rest is in its window", cut)

    def test_c1_a_recorded_review_whose_turn_never_ends_is_finished_after_a_grace(self):
        import time as _t
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.tick()
        it = self.db.query("SELECT * FROM review_queue WHERE pr=7")[0]
        checks.record_review(self.db, self.data, it["session_id"], it["worktree"], 7, 0, "ok")
        with self.db as conn:                                             # still working (a prompt on screen, say)
            ledger.set_live(conn, it["session_id"])
            conn.execute("UPDATE sessions SET activity='waiting' WHERE session_id=?", (it["session_id"],))
        self.assertEqual(self.tick(), [])
        self.assertEqual(self.tick(_t.time() + reviewq.RECORDED_GRACE + 5), ["#7 code-review: done (ended after its record)"])

    def test_c5_a_recorded_review_stays_done_when_its_session_cannot_be_ended(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.tick()
        it = self.db.query("SELECT * FROM review_queue WHERE pr=7")[0]
        checks.record_review(self.db, self.data, it["session_id"], it["worktree"], 7, 0, "ok")
        self.idle(it["session_id"])
        with mock.patch.object(control, "end", side_effect=Refused("it did not exit")):
            self.tick()
        r = self.db.query("SELECT state, note FROM review_queue WHERE pr=7")[0]
        self.assertEqual(r["state"], "done")
        self.assertTrue(os.path.isdir(it["worktree"]))                    # kept: the reviewer may still run
        texts = [m["text"] for m in self.db.query("SELECT text FROM messages")]
        self.assertTrue(any("End it by hand" in t for t in texts), texts)

    def test_c7_every_caller_gets_the_record(self):
        with self.db as conn:
            other, _ = ledger.ensure_session(conn, "claude", "c-other", status_if_new="live", name="Other", name_source="user")
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        again = reviewq.enqueue(self.db, str(self.repo), 7, "code-review", other)
        self.assertFalse(again["new"])
        self.tick()
        it = self.db.query("SELECT * FROM review_queue WHERE pr=7")[0]
        checks.record_review(self.db, self.data, it["session_id"], it["worktree"], 7, 2, "Two findings.")
        self.idle(it["session_id"])
        self.tick()
        m = self.db.query("SELECT text FROM messages WHERE to_session_id=? ORDER BY id DESC LIMIT 1", (other,))[0]["text"]
        self.assertIn("2 finding(s). Two findings.", m)

    def test_c10_the_words_fit_with_a_long_record(self):
        from nightdesk import handoff, mail
        with self.db as conn:
            for i in range(60):
                conn.execute("INSERT INTO test_runs(session_id, cwd, cmd, exit, tail, ts) VALUES (?,?,?,?,?,?)",
                             (self.builder, "x", "pytest " + "y" * 500, 0, "", "2026-12-24T00:00:00Z"))
        text = handoff.report(self.db, self.builder, "", "z" * 30_000, 0)
        self.assertLessEqual(len(text), mail.MAX_CHARS)
        self.assertIn("Its own words", text)
        self.assertIn("the rest is in its window", text)

    def test_the_level_reaches_the_prompt(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder, level="low")
        self.tick()
        self.assertIn("Run /code-review low on pull request #7", self.rec.kw["prompt"])

    def test_c6_a_reviewer_whose_agent_is_not_loaded_keeps_its_worktree(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["code-review"])
        reviewq.enqueue(self.db, str(self.repo), 7, "code-review", self.builder)
        self.tick()
        it = self.db.query("SELECT * FROM review_queue WHERE pr=7")[0]
        checks.record_review(self.db, self.data, it["session_id"], it["worktree"], 7, 0, "ok")
        self.idle(it["session_id"])
        reviewq.dispatch(self.db, self.data, self.tmux, {}, self.settings)     # claude not loaded
        self.assertTrue(os.path.isdir(it["worktree"]))
        self.assertEqual(self.ended, [])
        self.assertIn("its agent is not loaded", self.db.query("SELECT note FROM review_queue WHERE pr=7")[0]["note"])


class QueueRebuildTest(unittest.TestCase):
    def test_an_old_queue_is_rebuilt_for_claude_with_every_row_and_id(self):
        """#187, owner item 692: SQLite cannot change a CHECK, so the table is copied; every row and id kept."""
        import sqlite3
        import tempfile
        from pathlib import Path
        from nightdesk.db import DB, SCHEMA
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "old.sqlite"
            old = sqlite3.connect(path)
            start = SCHEMA.index("CREATE TABLE IF NOT EXISTS review_queue(")
            table = SCHEMA[start:SCHEMA.index(");", start) + 2].replace(",'claude'", "")
            self.assertIn("('code-review','grok')", table)
            old.execute(table)
            for i, (kind, state) in enumerate([("code-review", "done"), ("grok", "running"), ("grok", "queued")], 5):
                old.execute("INSERT INTO review_queue(id, pr, repo, head, kind, caller, state, created_at, level, callers)"
                            " VALUES (?, 7, '/r', 'abc', ?, 'owner', ?, 't', 'high', '[\"x\"]')", (i, kind, state))
            old.commit()
            old.close()
            db = DB(path)
            rows = [tuple(r) for r in db.query("SELECT id, kind, state, level, callers FROM review_queue ORDER BY id")]
            self.assertEqual(rows, [(5, "code-review", "done", "high", '["x"]'), (6, "grok", "running", "high", '["x"]'),
                                    (7, "grok", "queued", "high", '["x"]')])
            with db as conn:
                conn.execute("INSERT INTO review_queue(pr, repo, head, kind, caller, state, created_at)"
                             " VALUES (8, '/r', 'def', 'claude', 'owner', 'queued', 't')")
            self.assertFalse(db.query("SELECT 1 FROM sqlite_master WHERE name='review_queue_old'"))
            db.close()
            again = DB(path)                                                # a second start changes nothing
            self.assertEqual(again.query("SELECT COUNT(*) n FROM review_queue")[0]["n"], 4)
