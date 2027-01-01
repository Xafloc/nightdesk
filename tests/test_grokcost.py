"""Grok review costs (owner item 801): Grok's own usage records, diff-only reviews, the per-review cap, the monthly
budget that hands reviews to Claude Code, and re-reviews of only the new commits."""
import json
import os
import subprocess
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from nightdesk import allow, checks, control, grok_runner, grokcost, ledger, registry, review, reviewq
from nightdesk.control import Refused
from tests.test_checks import ChecksBase, commit, head
from tests.test_review import Recorder
from tests.util import TempCase


def usage(root: Path, cwd: str, sid: str, turns) -> Path:
    d = root / "sessions" / cwd.replace("/", "%2F") / sid
    d.mkdir(parents=True, exist_ok=True)
    (d / "usage.json").write_text(json.dumps({"sessionId": sid, "turns": [
        {"turnNumber": i + 1, "endedAt": at, "inputTokens": 1000, "outputTokens": 10, "cachedReadTokens": 900,
         "modelCalls": 2, "costUsdTicks": int(usd / 1e-10)} for i, (at, usd) in enumerate(turns)]}))
    return d / "usage.json"


def iso(days_ago=0.0):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()


class SyncTest(TempCase):
    def test_each_finished_turn_is_copied_once_in_dollars(self):
        root = self.tmp / "dotgrok"
        f = usage(root, "/work/a", "s1", [(iso(0.1), 2.5), (iso(0.05), 0.25)])
        self.assertEqual(grokcost.sync(self.db, root), 2)
        self.assertEqual(grokcost.sync(self.db, root), 0)                       # unchanged: not read again
        rows = self.db.query("SELECT cwd, usd, tokens, cache_read, calls FROM grok_turns ORDER BY turn")
        self.assertEqual([round(r["usd"], 4) for r in rows], [2.5, 0.25])
        self.assertEqual((rows[0]["cwd"], rows[0]["tokens"], rows[0]["cache_read"], rows[0]["calls"]), ("/work/a", 110, 900, 2))
        usage(root, "/work/a", "s1", [(iso(0.1), 2.5), (iso(0.05), 0.25), (iso(0), 1.0)])   # a new turn
        self.assertEqual(grokcost.sync(self.db, root), 1)
        (f.parent.parent / "s2").mkdir()
        (f.parent.parent / "s2" / "usage.json").write_text("not json")          # odd files are skipped, never an error
        self.assertEqual(grokcost.sync(self.db, root), 0)
        self.assertEqual(grokcost.sync(self.db, self.tmp / "nothing-here"), 0)

    def test_the_usage_card_reads_grok_s_own_records(self):
        self.assertIsNone(grokcost.totals(self.db))                             # nothing yet: the card keeps its own
        root = self.tmp / "dotgrok"
        usage(root, "/work/a", "s1", [(iso(3), 1.0), (iso(0.01), 0.5)])
        grokcost.sync(self.db, root)
        t = {x["label"]: x for x in grokcost.totals(self.db)}
        self.assertEqual((t["5h"]["turns"], t["5h"]["cost"]), (1, 0.5))
        self.assertEqual((t["7d"]["turns"], t["7d"]["cost"]), (2, 1.5))


class BudgetTest(TempCase):
    def test_the_month_counts_only_review_worktrees_and_only_this_month(self):
        root = self.tmp / "dotgrok"
        with self.db as conn:        # the worktree and its row are gone once reviewed: the queue item keeps its path
            conn.execute("INSERT INTO review_queue(pr, repo, head, kind, caller, state, created_at, worktree) VALUES"
                         " (1, '/work/r', 'h', 'grok', 'owner', 'done', ?, '/work/r.grok-pr-1')", (iso(),))
        usage(root, "/work/r.grok-pr-1", "s1", [(iso(0), 3.0)])
        usage(root, "/work/r", "s2", [(iso(0), 9.0)])                           # not a review
        usage(root, "/work/r.grok-pr-1", "s3", [("2001-01-01T00:00:00+00:00", 50.0)])   # another month
        grokcost.sync(self.db, root)
        self.assertEqual(grokcost.month_reviews(self.db), 3.0)
        self.assertFalse(grokcost.over_budget(self.db))
        grokcost.save(self.db, budget_usd=3)
        self.assertTrue(grokcost.over_budget(self.db))
        self.assertEqual(grokcost.review_cost(self.db, "/work/r.grok-pr-1", iso(1)), 3.0)
        self.assertIsNone(grokcost.review_cost(self.db, "/work/elsewhere"))

    def test_settings_are_checked_and_the_cap_sets_a_full_review_s_steps(self):
        self.assertEqual((grokcost.budget(self.db), grokcost.cap(self.db)), (40.0, 1.0))
        self.assertEqual(grokcost.steps(self.db), 11)                           # $1 at $0.085 a step
        for bad in ("lots", -1, 20000):
            with self.assertRaises(Refused):
                grokcost.save(self.db, budget_usd=bad)
        out = grokcost.save(self.db, budget_usd="25", cap_usd=0.5)
        self.assertEqual((out["review_budget"], out["review_cap"], out["review_steps"]), (25.0, 0.5, 5))


class RunnerTest(TempCase):
    def runner(self, **kw):
        a = mock.Mock(grok="grok", cwd=str(self.tmp), session_id="s", model=None, effort=None, permission_mode="plan",
                      deny=[], data=str(self.data), **kw)
        r = grok_runner.Runner.__new__(grok_runner.Runner)
        r.a, r.transcript, r.run_dir = a, str(self.tmp / "none.jsonl"), str(self.tmp)
        return r

    def test_a_diff_review_is_one_call_with_no_tools(self):
        argv = self.runner(review="diff", max_turns=1).argv("hi")
        self.assertEqual(argv[argv.index("--max-turns") + 1], "1")
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertIn("--no-subagents", argv)
        deep = self.runner(review="deep", max_turns=11).argv("hi")
        self.assertEqual(deep[deep.index("--max-turns") + 1], "11")
        self.assertNotIn("--tools", deep)                                       # a full review keeps its tools

    def test_a_long_prompt_goes_in_a_private_file(self):
        big = "x" * (grok_runner.ARG_MAX + 1)
        argv = self.runner(review="diff", max_turns=1).argv(big)
        path = argv[argv.index("--prompt-file") + 1]
        self.assertNotIn("-p", argv)
        self.assertEqual(Path(path).read_text(), big)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_a_review_forces_headless_mode(self):
        with mock.patch.object(grok_runner.Runner, "loop", lambda self: None), \
             mock.patch.object(grok_runner.AcpRunner, "loop", side_effect=AssertionError("ACP has no step limit")):
            grok_runner.main(["--data", str(self.data), "--session-id", "s", "--grok", "grok", "--name", "n",
                              "--mode", "acp", "--review", "diff", "--max-turns", "1", "--cwd", str(self.tmp)])


class Grok(Recorder):
    name = "grok"
    typed = False

    def __init__(self):
        super().__init__()
        self.sent = []

    def send(self, asid, text, **kw):
        self.sent.append(text)

    def executable(self):
        return "/usr/bin/true"


class DiffReviewTest(ChecksBase):
    def setUp(self):
        super().setUp()
        self.g = Grok()
        self.ads = {"claude": Recorder(), "grok": self.g}
        allow.save(self.db, self.data, str(self.repo), ["grok"])
        for p in (mock.patch.object(registry, "adapters", lambda: self.ads),
                  mock.patch.object(control, "end", lambda *a, **k: {})):
            p.start()
            self.addCleanup(p.stop)

    def start(self, **kw):
        return review.start(self.db, self.data, self.tmux, self.ads, self.settings, pr=7, cwd=str(self.repo),
                            caller=self.builder, by="grok", **kw)

    def test_the_diff_and_its_callers_are_in_the_prompt_and_grok_gets_one_call(self):
        out = self.start(mode="diff")
        p = self.g.sent[-1]
        for want in ("[Nightdesk diff-only review]", "You have no tools", "FINDINGS: N", "+line 449", "# Files", "b.txt"):
            self.assertIn(want, p)
        self.assertEqual((self.g.kw["review"], self.g.kw["max_turns"]), ("diff", 1))
        self.assertEqual(review.of(self.db, out["session_id"])["mode"], "diff")
        self.assertTrue(p.startswith("[Nightdesk diff-only review]"))          # no guest preamble before it
        self.info["number"] = 11
        review.start(self.db, self.data, self.tmux, self.ads, self.settings, pr=11, cwd=str(self.repo),
                     caller=self.builder, by="grok", mode="deep", max_turns=11)
        self.assertIn("nd report --tests", self.g.sent[-1])                    # a full review keeps it

    def test_a_re_review_covers_only_the_new_commits(self):
        first = self.head
        commit(self.repo, "c.txt", "def fixed_thing():\n    return 1\n", "fix")
        self.info["headRefOid"] = head(self.repo)
        out = self.start(mode="diff", since={"sha": first, "findings": 2})
        p = self.g.sent[-1]
        self.assertIn(f"`git diff {first[:9]}..", p)
        self.assertIn("reported 2 finding(s)", p)
        self.assertNotIn("+line 449", p)                                        # the earlier commits are not in it
        self.assertEqual(review.of(self.db, out["session_id"])["since"], first)
        # rewritten history: the whole PR again
        self.info["number"] = 9
        out = review.start(self.db, self.data, self.tmux, self.ads, self.settings, pr=9, cwd=str(self.repo),
                           caller=self.builder, by="grok", mode="diff", since={"sha": "0" * 40, "findings": 1})
        self.assertIn("+line 449", self.g.sent[-1])

    def test_the_reply_s_count_is_recorded_and_nothing_else_is(self):
        out = self.start(mode="diff")
        sid = out["session_id"]
        self.assertIsNone(review.record_diff(self.db, self.data, sid, "Looks fine, no count.", 0))
        self.assertIsNone(review.record_diff(self.db, self.data, sid, "FINDINGS: 1", 1))          # a failed turn
        rec = review.record_diff(self.db, self.data, sid, "1. b.txt:3 wrong.\n\nFINDINGS: 1", 0)
        self.assertEqual((rec["findings"], rec["sha"]), (1, self.head))
        self.assertIsNone(review.record_diff(self.db, self.data, sid, "FINDINGS: 0", 0))          # once
        deep = self.start(mode="deep", max_turns=11)
        self.assertEqual((self.g.kw["review"], self.g.kw["max_turns"]), ("deep", 11))
        self.assertIsNone(review.record_diff(self.db, self.data, deep["session_id"], "FINDINGS: 0", 0))

    def test_changed_names_and_their_callers(self):
        diff = "@@ -1,3 +1,4 @@ def alpha(x):\n+def beta(y):\n+    return gamma(y)\n"
        self.assertEqual(review.changed_names(diff), ["alpha", "beta"])
        commit(self.repo, "u.py", "def beta(y):\n    return 1\n\nbeta(2)\nx = alphabeta(3)\nbeta\n", "use")
        found = review.callers_of(str(self.repo), ["beta"])
        self.assertIn("u.py:4:beta(2)", found)                              # a call with arguments (Reviewer #221)
        self.assertNotIn("alphabeta", found)                                # another name that contains it
        self.assertNotIn("u.py:6:", found)                                  # a mention, not a call

    def test_a_diff_review_keeps_the_owner_s_review_tier_effort(self):
        self.start(mode="diff")
        self.assertIsNone(self.g.kw.get("effort"))                          # no override (Reviewer #221)

    def test_a_failed_grok_turn_is_handed_over_with_its_cause(self):
        out = self.start(mode="diff")
        self.assertIsNone(review.record_diff(self.db, self.data, out["session_id"], "[grok exited with code 1]\nnot signed in", 1))
        it = {"session_id": out["session_id"], "worktree": out["worktree"], "started_at": iso(), "pr": 7}
        self.assertIn("its Grok turn failed (exit 1: not signed in)", reviewq._grok_stop(self.db, self.data, it, None, time.time()))


class QueueTest(DiffReviewTest):
    def tick(self, now=None):
        return reviewq.dispatch(self.db, self.data, self.tmux, self.ads, self.settings, now)

    def test_grok_reviews_are_diff_only_unless_asked_deep(self):
        self.assertEqual(reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)["level"], "diff")
        self.info["number"] = 8
        self.assertEqual(reviewq.enqueue(self.db, str(self.repo), 8, "grok", self.builder, level="deep")["level"], "deep")

    def test_past_the_month_s_budget_claude_code_reviews_instead(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["grok"])
        reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)
        with mock.patch.object(grokcost, "month_reviews", lambda db, now=None: 41.0):
            self.assertEqual(self.tick(), ["#7 grok: handed to Claude Code (budget)"])
        rows = {r["kind"]: r for r in map(dict, self.db.query("SELECT * FROM review_queue WHERE pr=7"))}
        self.assertEqual(rows["grok"]["state"], "cancelled")
        self.assertEqual((rows["code-review"]["state"], rows["code-review"]["head"]), ("queued", self.head))
        told = self.db.query("SELECT text FROM messages WHERE text LIKE '%went to Claude Code%'")
        self.assertTrue(told and "budget is spent" in told[0]["text"])

    def test_a_review_past_the_cap_is_ended_and_handed_to_claude_code(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["grok"])
        reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder, level="deep")
        self.assertEqual(self.tick(), ["#7 grok: started"])
        it = dict(self.db.query("SELECT * FROM review_queue WHERE kind='grok'")[0])
        with self.db as conn:
            ledger.set_live(conn, it["session_id"])           # its one turn is over (idle, reply drained)
            conn.execute("UPDATE sessions SET activity='idle', activity_at=? WHERE session_id=?", (iso(0), it["session_id"]))
            conn.execute("INSERT INTO grok_turns(path, turn, ended_at, cwd, usd) VALUES ('u', 1, ?, ?, 1.2)",
                         (iso(0), os.path.realpath(it["worktree"])))
        out = self.tick()
        self.assertTrue(out and "handed to Claude Code" in out[0] and "$1.00 per-review cap" in out[0])
        self.assertEqual(self.db.query("SELECT state FROM review_queue WHERE kind='grok'")[0]["state"], "failed")
        self.assertEqual(self.db.query("SELECT state FROM review_queue WHERE kind='code-review'")[0]["state"], "queued")

    def test_a_re_review_starts_from_the_last_grok_review(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["grok"])
        with self.db as conn:
            conn.execute("INSERT INTO checks(kind, repo, sha, pr, result, findings, text, session_id, agent, at)"
                         " VALUES ('review', ?, ?, 7, 'findings', 2, 't', 's', 'grok', ?)",
                         (checks.repo_of(str(self.repo)), self.base, iso()))
        reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)
        self.tick()
        self.assertIn("reported 2 finding(s)", self.g.sent[-1])


class LongReplyTest(TempCase):
    def test_a_long_reply_keeps_its_last_lines_and_a_review_keeps_all(self):
        text = "x" * 50_000 + "\nFINDINGS: 3"
        self.assertTrue(grok_runner.clip(text).endswith("FINDINGS: 3"))
        self.assertLessEqual(len(grok_runner.clip(text)), grok_runner.CLIP)
        self.assertEqual(grok_runner.result_of(json.dumps({"text": text}), grok_runner.REVIEW_CLIP)["text"], text)

    def test_a_long_report_is_mailed_in_parts_under_the_limit(self):
        from nightdesk import handoff, mail
        text = "".join(f"{i}. file.py:{i} a finding worth reading\n" for i in range(2000)) + "y" * 45_000
        ps = handoff.parts(text)
        self.assertGreater(len(ps), 2)
        self.assertTrue(all(len(p) <= mail.MAX_CHARS for p in ps))
        self.assertTrue(ps[0].startswith(f"(part 1 of {len(ps)})"))
        self.assertEqual("".join(p.split("\n", 1)[1] for p in ps), text)
        self.assertEqual(handoff.parts("short"), ["short"])

    def test_a_review_folder_behind_a_link_still_counts(self):
        real = self.tmp / "real" / "r.grok-pr-1"
        real.mkdir(parents=True)
        (self.tmp / "link").symlink_to(self.tmp / "real")
        with self.db as conn:
            conn.execute("INSERT INTO review_queue(pr, repo, head, kind, caller, state, created_at, worktree) VALUES"
                         " (1, 'r', 'h', 'grok', 'owner', 'done', ?, ?)", (iso(), str(self.tmp / "link" / "r.grok-pr-1")))
            conn.execute("INSERT INTO grok_turns(path, turn, ended_at, cwd, usd) VALUES ('u', 1, ?, ?, 2.0)",
                         (iso(), os.path.realpath(real)))
        self.assertEqual(grokcost.month_reviews(self.db), 2.0)
        self.assertEqual(grokcost.review_cost(self.db, str(self.tmp / "link" / "r.grok-pr-1")), 2.0)


class RetryTest(QueueTest):
    def test_a_failed_turn_is_tried_once_more_then_goes_to_claude_code(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["grok"])
        reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)
        self.tick()
        r = dict(self.db.query("SELECT * FROM review_queue WHERE kind='grok' AND state='running'")[0])
        with self.db as conn:
            ledger.set_live(conn, r["session_id"])
        review.record_diff(self.db, self.data, r["session_id"], "network down", 2)
        self.assertEqual(self.tick(), ["#7 grok: failed, queued once more"])
        again = dict(self.db.query("SELECT * FROM review_queue WHERE kind='grok' AND state='queued'")[0])
        self.assertEqual(again["attempts"], 0)                              # start retries are apart (Reviewer #221)
        self.assertTrue(reviewq._retried(self.db, again))
        self.assertGreater(again["not_before"], time.time() + 60)
        self.assertIn("queued once more", self.db.query("SELECT text FROM messages ORDER BY id DESC LIMIT 1")[0]["text"])
        self.assertFalse(self.db.query("SELECT 1 FROM review_queue WHERE kind='code-review'"))
        self.tick(time.time() + reviewq.RETRY_AFTER + 1)                     # the retry starts
        r2 = dict(self.db.query("SELECT * FROM review_queue WHERE kind='grok' AND state='running'")[0])
        with self.db as conn:
            ledger.set_live(conn, r2["session_id"])
        review.record_diff(self.db, self.data, r2["session_id"], "network down", 2)
        out = self.tick(time.time() + reviewq.RETRY_AFTER + 2)
        self.assertTrue(out and "handed to Claude Code" in out[0])
        self.assertEqual(self.db.query("SELECT state FROM review_queue WHERE kind='code-review'")[0]["state"], "queued")


class SecondReviewTest(QueueTest):
    """Reviewer #221's second round."""

    def test_deep_is_never_answered_by_a_diff_only_review(self):
        diff = reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)
        deep = reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder, level="deep")
        self.assertEqual((deep["id"], deep["level"]), (diff["id"], "deep"))     # a waiting diff-only one is upgraded
        self.assertEqual(reviewq.requeue_command(deep), "nd review 7 --by grok --deep")
        with self.db as conn:
            conn.execute("UPDATE review_queue SET state='running' WHERE id=?", (deep["id"],))
        self.assertTrue(reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)["new"])   # diff beside a deep

    def test_a_resumed_review_keeps_its_step_limit(self):
        from nightdesk.adapters import grok
        a = grok.Adapter(data=self.data, config_dir=self.tmp)
        sid = "0b9f5a52-0000-4000-8000-000000000000"
        a.launch_argv(sid, name="r", review="deep", max_turns=11, read_only=True)
        argv = a.resume_argv(sid)
        self.assertEqual(argv[argv.index("--review") + 1:argv.index("--review") + 4], ["deep", "--max-turns", "11"])
        self.assertNotIn("--review", a.resume_argv("0b9f5a52-0000-4000-8000-000000000001"))

    def test_no_diff_no_review(self):
        with mock.patch.object(review, "_git_out", lambda cwd, *a: None):
            with self.assertRaisesRegex(Refused, "nothing to review"):
                review.diff_prompt(self.info, str(self.repo), None)

    def test_a_refused_record_is_the_hand_over_s_cause(self):
        out = self.start(mode="diff")
        with mock.patch.object(checks, "record_review", side_effect=Refused("The review's worktree is gone.")):
            self.assertIsNone(review.record_diff(self.db, self.data, out["session_id"], "FINDINGS: 0", 0))
        it = {"session_id": out["session_id"], "worktree": out["worktree"], "started_at": iso(), "pr": 7}
        self.assertIn("could not be recorded (The review's worktree is gone.)",
                      reviewq._grok_stop(self.db, self.data, it, None, time.time()))

    def test_a_refused_cap_changes_nothing(self):
        with self.assertRaises(Refused):
            grokcost.save(self.db, budget_usd=10, cap_usd=500)
        self.assertEqual(grokcost.budget(self.db), 40.0)


class MergedBaseTest(DiffReviewTest):
    def test_a_merge_since_the_last_review_means_the_whole_pr_again(self):
        first = self.head
        subprocess.run(["git", "-C", str(self.repo), "checkout", "-q", "-b", "side", self.base], check=True)
        commit(self.repo, "other.txt", "someone else's work\n", "other")
        subprocess.run(["git", "-C", str(self.repo), "checkout", "-q", "-"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=T", "-c", "user.email=t@example.invalid", "merge", "-q", "--no-edit", "side"], check=True)
        self.info["headRefOid"] = head(self.repo)
        out = self.start(mode="diff", since={"sha": first, "findings": 1})
        self.assertIsNone(review.of(self.db, out["session_id"])["since"])
        self.assertIn(f"`git diff {self.base[:9]}..", self.g.sent[-1])


class ThirdReviewTest(QueueTest):
    """Reviewer #221's third round."""

    def test_a_removed_function_s_callers_are_looked_up(self):
        self.assertIn("old_name", review.changed_names("@@ -1,2 +1,1 @@\n-def old_name(x):\n+def new_name(x):\n"))

    def test_a_git_that_hangs_is_none_never_an_exception(self):
        with mock.patch.object(review.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 60)):
            self.assertIsNone(review._git_out(str(self.repo), "diff"))
            with self.assertRaisesRegex(Refused, "nothing to review"):
                review.diff_prompt(self.info, str(self.repo), None)

    def test_a_half_written_usage_file_is_read_again(self):
        root = self.tmp / "dotgrok"
        f = usage(root, "/work/a", "s1", [(iso(0), 1.0)])
        good = f.read_text()
        f.write_text(good[:20])
        self.assertEqual(grokcost.sync(self.db, root), 0)
        f.write_text(good)
        os.utime(f, ns=(1, 1))                       # even with a size and time seen before... a new stamp is needed
        self.assertEqual(grokcost.sync(self.db, root), 1)

    def test_the_retry_mark_is_written_with_the_retry(self):
        r = {"pr": 7, "repo": str(self.repo), "cwd": str(self.repo), "head": self.head, "caller": "owner", "level": "diff",
             "callers": None}
        with mock.patch("nightdesk.mail.send", side_effect=RuntimeError("mail broke")):
            with self.assertRaises(RuntimeError):
                reviewq._retry_grok(self.db, r, "its Grok turn failed (x).", time.time())
        self.assertTrue(reviewq._retried(self.db, r))

    def test_a_deep_review_that_moved_on_never_joins_a_diff_only_one(self):
        diff = reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)
        moved = {"pr": 7, "repo": diff["repo"], "cwd": str(self.repo), "head": "0" * 40, "kind": "grok",
                 "caller": self.builder, "level": "deep", "callers": None}
        reviewq._requeue_moved(self.db, moved, self.head)
        # the waiting diff-only one becomes the deep one (enqueue's upgrade): a deep review still runs
        self.assertEqual([r["level"] for r in self.db.query(
            "SELECT level FROM review_queue WHERE pr=7 AND state='queued'")], ["deep"])


class FourthReviewTest(DiffReviewTest):
    def test_a_diff_over_100k_characters_still_reaches_grok(self):
        commit(self.repo, "big.txt", "".join(f"changed line number {i} with some words\n" for i in range(4000)), "big")
        self.info["headRefOid"] = head(self.repo)
        self.start(mode="diff")
        self.assertGreater(len(self.g.sent[-1]), 100_000)

    def test_a_re_review_is_not_asked_to_confirm_fixes_it_cannot_see(self):
        first = self.head
        commit(self.repo, "c.txt", "fix\n", "fix")
        self.info["headRefOid"] = head(self.repo)
        self.start(mode="diff", since={"sha": first, "findings": 2, "text": "Diff-only review: 2 finding(s). b.txt:3 off by one."})
        p = self.g.sent[-1]
        self.assertIn("b.txt:3 off by one", p)
        self.assertNotIn("check that each fix is right", p)


class EndedAtTest(TempCase):
    def test_any_time_form_is_stored_as_utc_and_odd_ones_are_skipped(self):
        self.assertEqual(grokcost._utc("2027-01-01T02:00:00+02:00"), "2027-01-01T00:00:00+00:00")
        self.assertEqual(grokcost._utc("2027-01-01T00:00:00Z"), "2027-01-01T00:00:00+00:00")
        self.assertEqual(grokcost._utc(1798761600), "2027-01-01T00:00:00+00:00")
        self.assertEqual(grokcost._utc(1798761600000), "2027-01-01T00:00:00+00:00")
        for bad in (None, "", "soon", True, [1]):
            self.assertIsNone(grokcost._utc(bad))
        # Grok's own form, nanoseconds and all, as on this machine
        self.assertTrue(grokcost._utc("2027-01-01T00:42:46.317950524+00:00").startswith("2027-01-01T00:42:46"))


class CoverTest(unittest.TestCase):
    def test_a_deep_review_covers_a_diff_only_one_never_the_other_way(self):
        self.assertTrue(reviewq._covers("deep", "diff"))
        self.assertTrue(reviewq._covers("diff", "diff"))
        self.assertFalse(reviewq._covers("diff", "deep"))
        self.assertEqual(reviewq._mode_of({"mode": None}), "deep")             # before modes: a full review


class DeepLimitTest(QueueTest):
    def test_a_deep_review_is_told_its_steps_and_one_that_ends_unrecorded_goes_to_claude_code(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["grok"])
        reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder, level="deep")
        self.tick()
        self.assertIn("at most 11 steps", self.g.sent[-1])
        self.assertIn("by step 9 at the latest", self.g.sent[-1])
        r = dict(self.db.query("SELECT * FROM review_queue WHERE kind='grok'")[0])
        with self.db as conn:
            ledger.set_live(conn, r["session_id"])
            conn.execute("UPDATE sessions SET activity='idle', activity_at=? WHERE session_id=?", (iso(0.01), r["session_id"]))
            conn.execute("INSERT INTO turns(uuid, session_id, role, ts, text) VALUES ('u1', ?, 'assistant', ?, 'ran out')",
                         (r["session_id"], iso(0.01)))
        out = self.tick()
        self.assertTrue(out and "handed to Claude Code" in out[0] and "step limit" in out[0])
        self.assertEqual(self.db.query("SELECT state FROM review_queue WHERE kind='code-review'")[0]["state"], "queued")


class LastRoundTest(QueueTest):
    def test_the_count_line_may_wear_markdown(self):
        for line in ("FINDINGS: 2", "`FINDINGS: 2`", "**FINDINGS: 2**", "- FINDINGS: 2", "**FINDINGS:** 2", "FINDINGS: 2."):
            self.assertEqual(review.FINDINGS.findall("a review\n" + line), ["2"], line)
        self.assertEqual(review.FINDINGS.findall("we found FINDINGS: 2 here"), [])       # only a line of its own

    def test_nothing_new_since_the_last_review_means_the_whole_pr(self):
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                        "commit", "-q", "--allow-empty", "-m", "rerun ci"], check=True)
        first, self.info["headRefOid"] = self.head, head(self.repo)
        p = review.diff_prompt(self.info, str(self.repo), None, since=first, earlier=0)
        self.assertIn("+line 449", p)
        self.assertNotIn("An earlier review", p)

    def test_a_deep_review_s_failed_turn_is_retried_with_its_cause(self):
        out = self.start(mode="deep", max_turns=11)
        review.record_diff(self.db, self.data, out["session_id"], "[grok exited with code 1]\nnot signed in", 1)
        it = {"session_id": out["session_id"], "worktree": out["worktree"], "started_at": iso(), "pr": 7}
        self.assertTrue(reviewq._grok_stop(self.db, self.data, it, None, time.time()).startswith(reviewq.TURN_FAILED))

    def test_the_cap_waits_for_the_reply_to_be_drained(self):
        out = self.start(mode="diff")
        with self.db as conn:
            ledger.set_live(conn, out["session_id"])
            conn.execute("UPDATE sessions SET activity='working' WHERE session_id=?", (out["session_id"],))
            conn.execute("INSERT INTO grok_turns(path, turn, ended_at, cwd, usd) VALUES ('u', 1, ?, ?, 5.0)",
                         (iso(0), os.path.realpath(out["worktree"])))
        s = self.db.query("SELECT status, activity, activity_at FROM sessions WHERE session_id=?", (out["session_id"],))
        it = {"session_id": out["session_id"], "worktree": out["worktree"], "started_at": iso(1), "pr": 7}
        self.assertIsNone(reviewq._grok_stop(self.db, self.data, it, s, time.time()))   # still working: not yet


class FollowUpTest(QueueTest):
    """The #221 follow-up (#159): nothing paid twice, nothing cut, nothing stalled."""

    def test_a_review_out_of_steps_goes_to_claude_code_not_a_retry(self):
        out = self.start(mode="deep", max_turns=11)
        review.record_diff(self.db, self.data, out["session_id"], "[grok exited with code 1]\nError: max turns reached", 1,
                           review.STEP_LIMIT)
        it = {"session_id": out["session_id"], "worktree": out["worktree"], "started_at": iso(), "pr": 7}
        why = reviewq._grok_stop(self.db, self.data, it, None, time.time())
        self.assertIn("used all its steps", why)
        self.assertFalse(why.startswith(reviewq.TURN_FAILED))                  # so no retry

    def test_the_runner_passes_grok_s_stop_reason(self):
        self.assertEqual(grok_runner.result_of(json.dumps({"text": "", "stopReason": "max_turn_requests"}))["stop"],
                         "max_turn_requests")

    def test_a_review_s_report_is_at_most_a_few_messages(self):
        from nightdesk import handoff, mail
        out = self.start(mode="diff")
        words = "".join(f"{i}. b.txt:{i} a finding\n" for i in range(1500))      # ~35k characters: kept whole
        rep = handoff.report(self.db, out["session_id"], None, words, 0)
        self.assertIn(words.strip(), rep)
        self.assertGreater(len(handoff.parts(rep)), 1)
        huge = handoff.report(self.db, out["session_id"], None, words * 20, 0)   # past the cap: cut, and said so
        self.assertLessEqual(len(handoff.parts(huge)), handoff.REVIEW_PARTS)
        self.assertIn("cut at", huge)
        self.assertTrue(all(len(p) <= mail.MAX_CHARS for p in handoff.parts(huge)))

    def test_the_prompt_file_goes_with_the_turn(self):
        r = grok_runner.Runner.__new__(grok_runner.Runner)
        r.a = mock.Mock(grok="/bin/true", cwd=str(self.tmp), session_id="s9", model=None, effort=None,
                        permission_mode=None, deny=[], review="diff", max_turns=1, read_only=True)
        r.transcript, r.run_dir, r.child = str(self.tmp / "none.jsonl"), str(self.tmp), None
        r.run("x" * (grok_runner.ARG_MAX + 10))
        self.assertFalse((self.tmp / "prompt-s9.txt").exists())

    def test_a_hunk_heading_never_reaches_the_next_line(self):
        self.assertEqual(review.changed_names("@@ -1,2 +1,2 @@\n import os\n-x = 1\n+x = 2\n"), [])

    def test_a_diff_only_review_never_cancels_a_queued_deep_one(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["grok"])
        old = self.head
        reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)               # diff, at the old head
        commit(self.repo, "n.txt", "new\n", "new")
        self.info["headRefOid"] = head(self.repo)
        with self.db as conn:                                                             # a deep one at the new head
            conn.execute("INSERT INTO review_queue(pr, repo, cwd, head, kind, caller, state, created_at, level)"
                         " SELECT pr, repo, cwd, ?, 'grok', caller, 'queued', created_at, 'deep' FROM review_queue"
                         " WHERE pr=7", (self.info["headRefOid"],))
        self.tick()
        self.assertEqual(self.db.query("SELECT state FROM review_queue WHERE level='deep'")[0]["state"], "queued")
        self.assertNotEqual(old, self.info["headRefOid"])

    def test_the_budget_never_hands_over_an_already_reviewed_head(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["grok"])
        it = reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)
        out = self.start(mode="deep", max_turns=11)
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "clean")
        with mock.patch.object(grokcost, "month_reviews", lambda db, now=None: 99.0):
            self.tick()
        self.assertFalse(self.db.query("SELECT 1 FROM review_queue WHERE kind='code-review'"))
        self.assertEqual(self.db.query("SELECT state FROM review_queue WHERE id=?", (it["id"],))[0]["state"], "cancelled")

    def test_old_medium_rows_are_diff_only(self):
        with self.db as conn:
            conn.execute("INSERT INTO review_queue(pr, repo, head, kind, caller, state, created_at, level) VALUES"
                         " (7, 'r', 'h', 'grok', 'owner', 'queued', ?, 'medium')", (iso(),))
        self.tick()
        self.assertEqual(self.db.query("SELECT level FROM review_queue WHERE head='h'")[0]["level"], "diff")

    def test_after_a_cut_diff_the_re_review_adds_the_files_it_never_saw(self):
        commit(self.repo, "zz.txt", "late file\n", "late")
        self.info["headRefOid"] = head(self.repo)
        with mock.patch.object(review, "DIFF_MAX", 300):
            out = self.start(mode="diff")
        rv = review.of(self.db, out["session_id"])
        self.assertTrue(rv["truncated"])
        self.assertIn("zz.txt", rv["unseen"])
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 1, "one")
        first = self.info["headRefOid"]
        commit(self.repo, "fix.txt", "fix\n", "fix")
        self.info["headRefOid"] = head(self.repo)
        since = reviewq._earlier(self.db, {"pr": 7, "repo": str(self.repo), "head": self.info["headRefOid"]})
        self.assertEqual((since["sha"], "zz.txt" in since["unseen"]), (first, True))
        self.info["number"] = 12
        review.start(self.db, self.data, self.tmux, self.ads, self.settings, pr=12, cwd=str(self.repo),
                     caller=self.builder, by="grok", mode="diff", since=since)
        p = self.g.sent[-1]
        self.assertIn("+late file", p)                                          # the file the first one never saw
        self.assertIn("+fix", p)                                                # and the new commit
        self.assertIn("b.txt", rv["unseen"])                                    # cut part-way: counted as unseen

    def test_the_seen_list_is_written_only_when_a_file_changed(self):
        root = self.tmp / "dotgrok"
        usage(root, "/work/a", "s1", [(iso(0), 1.0)])
        grokcost.sync(self.db, root)
        with mock.patch.object(grokcost.json, "dumps", side_effect=AssertionError("written with nothing changed")):
            self.assertEqual(grokcost.sync(self.db, root), 0)
        usage(root, "/work/a", "s1", [(iso(0), 1.0), (iso(0), 2.0)])              # a change is still written
        with mock.patch.object(grokcost.json, "dumps", side_effect=AssertionError("written")):
            with self.assertRaises(AssertionError):
                grokcost.sync(self.db, root)

    def test_call_sites_stop_at_their_time_budget(self):
        with mock.patch.object(review, "CALLERS_SECONDS", -1):
            self.assertIn("left out: over -1 seconds", review.callers_of(str(self.repo), ["beta", "alpha"]))


class FollowUpReviewTest(QueueTest):
    def test_a_quoted_phrase_is_no_step_limit(self):
        out = self.start(mode="diff")
        rec = review.record_diff(self.db, self.data, out["session_id"],
                                 "The runner prints 'max turns reached' there.\n\nFINDINGS: 0", 0, "end_turn")
        self.assertEqual(rec["findings"], 0)                                     # recorded, not handed over

    def test_the_budget_is_checked_again_at_the_head_github_gives(self):
        reviewq.set_slots(self.db, self.data, True, "owner", ["grok"])
        it = reviewq.enqueue(self.db, str(self.repo), 7, "grok", self.builder)      # head A
        out = self.start(mode="deep", max_turns=11)
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "clean at A")
        commit(self.repo, "m.txt", "moved\n", "moved")
        self.info["headRefOid"] = head(self.repo)                                  # GitHub now says B
        with mock.patch.object(grokcost, "month_reviews", lambda db, now=None: 99.0):
            self.assertIn("#7 grok: handed to Claude Code (budget)", self.tick())
        self.assertEqual(len(self.g.sent), 1)                                        # no Grok review was started for B
        self.assertEqual(self.db.query("SELECT head FROM review_queue WHERE kind='code-review'")[0]["head"],
                         self.info["headRefOid"])


class MailFloodTest(QueueTest):
    """Reviewer #223: a long review never floods mail, and a retry never resends."""

    def done_file(self, sid_asid, text):
        d = self.data / "grok" / "done"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"1-{sid_asid}.json").write_text(json.dumps({"sessionId": sid_asid, "exit": 0, "text": text, "ts": iso()}))

    def test_a_long_review_is_three_messages_at_most_and_a_retry_resends_nothing(self):
        from nightdesk import handoff
        out = self.start(mode="deep", max_turns=11)
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (out["session_id"],))[0][0]
        self.done_file(asid, "".join(f"{i}. b.txt:{i} a finding worth reading\n" for i in range(8000)))
        with mock.patch.object(registry, "known", lambda: {"claude": {}, "grok": {}}):
            handoff.drain(self.db, self.data)
        per = self.db.query("SELECT to_session_id, COUNT(*) n FROM messages WHERE sender=? GROUP BY 1", (out["session_id"],))
        self.assertTrue(per and all(r["n"] <= handoff.REVIEW_PARTS for r in per))
        self.assertFalse(list((self.data / "grok" / "done").glob("*.json")))   # handled

    def test_the_hourly_limit_waits_and_the_next_tick_sends_only_the_rest(self):
        from nightdesk import handoff, mail
        out = self.start(mode="deep", max_turns=11)
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (out["session_id"],))[0][0]
        self.done_file(asid, "".join(f"{i}. b.txt:{i} a finding worth reading\n" for i in range(1500)))
        real, calls = mail.send, {"n": 0}
        def limited(db, to, text, **kw):
            calls["n"] += 1
            if calls["n"] == 2:
                raise Refused("This session has sent 30 messages in the last hour, the most allowed.")
            return real(db, to, text, **kw)
        with mock.patch.object(registry, "known", lambda: {"claude": {}, "grok": {}}), \
             mock.patch.object(mail, "send", limited):
            handoff.drain(self.db, self.data)
            self.assertTrue(list((self.data / "grok" / "done").glob("*.json")))   # waits for the next tick
            handoff.drain(self.db, self.data)
        sent = [(r["to_session_id"], r["text"]) for r in
                self.db.query("SELECT to_session_id, text FROM messages WHERE sender=? ORDER BY id", (out["session_id"],))]
        self.assertEqual(len(sent), len(set(sent)))                               # nothing sent twice to anyone
        self.assertFalse(any("were not sent" in t for _, t in sent))
        self.assertFalse(list((self.data / "grok" / "done").glob("*.json")))   # and then handled


class Review225Test(MailFloodTest):
    """Reviewer #225."""

    def test_a_retry_sends_the_same_text_even_after_the_worktree_is_gone(self):
        from nightdesk import handoff, mail
        out = self.start(mode="deep", max_turns=11)
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (out["session_id"],))[0][0]
        self.done_file(asid, "".join(f"{i}. b.txt:{i} a finding worth reading\n" for i in range(1500)))
        real, calls = mail.send, {"n": 0}
        def limited(db, to, text, **kw):
            calls["n"] += 1
            if calls["n"] == 2:
                raise Refused("This session has sent 30 messages in the last hour, the most allowed.")
            return real(db, to, text, **kw)
        with mock.patch.object(registry, "known", lambda: {"claude": {}, "grok": {}}), \
             mock.patch.object(mail, "send", limited):
            handoff.drain(self.db, self.data)
            first = [r["text"] for r in self.db.query("SELECT text FROM messages WHERE sender=?", (out["session_id"],))]
            with mock.patch.object(handoff, "report", side_effect=AssertionError("rebuilt")):
                handoff.drain(self.db, self.data)                                  # the kept text, not a new one
        texts = [r["text"] for r in self.db.query("SELECT text FROM messages WHERE sender=? ORDER BY id", (out["session_id"],))]
        self.assertTrue(all(t in texts for t in first))
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'report_text:%' OR key LIKE 'report_sent:%'"))

    def test_the_fallback_waits_out_the_hourly_limit(self):
        from nightdesk import handoff, mail
        out = self.start(mode="deep", max_turns=11)
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (out["session_id"],))[0][0]
        self.done_file(asid, "short")
        with mock.patch.object(registry, "known", lambda: {"claude": {}, "grok": {}}), \
             mock.patch.object(mail, "send", side_effect=Refused("sent 30 messages in the last hour")):
            for _ in range(handoff.SEND_TRIES + 3):
                handoff.drain(self.db, self.data)
        self.assertTrue(list((self.data / "grok" / "done").glob("*.json")))    # still waiting, never given up

    def test_an_old_cut_record_without_unseen_files_means_the_whole_pr(self):
        out = self.start(mode="diff")
        with self.db as conn:
            rv = review.of(self.db, out["session_id"]); rv.pop("unseen", None); rv["truncated"] = True
            conn.execute("UPDATE kv SET value=? WHERE key=?", (json.dumps(rv), f"review_{out['session_id']}"))
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "x")
        self.assertIsNone(reviewq._earlier(self.db, {"pr": 7, "repo": str(self.repo), "head": "f" * 40}))

    def test_unseen_files_past_the_limit_are_carried_and_never_twice(self):
        first = self.head
        commit(self.repo, "b.txt", "".join(f"line {i}\n" for i in range(450)) + "extra\n", "more b")
        self.info["headRefOid"] = head(self.repo)
        meta = {}
        with mock.patch.object(review, "UNSEEN_MAX", 1):
            p = review.diff_prompt(self.info, str(self.repo), None, since=first, earlier=1, unseen=["b.txt", "later.txt"],
                                   meta=meta)
        self.assertIn("later.txt", meta["unseen"])                              # carried to the next re-review
        self.assertEqual(p.count("diff --git a/b.txt b/b.txt"), 1)             # b.txt once, in the marked section
        self.assertIn("could not see ----", p)
