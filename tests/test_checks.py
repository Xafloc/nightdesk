"""Recorded checks (docs/UPKEEP.md sections 1 and 3): verify runs and reviews on a commit, Claude's /code-review as a
read-only review, and what the chief sees for a PR's head."""
import subprocess
from pathlib import Path
from unittest import mock

from nightdesk import cards, checks, handoff, ledger, review, standing, worktrees
from nightdesk.control import Refused
from tests.test_grok import LaunchBase, git
from tests.test_review import Recorder


def head(cwd):
    return subprocess.run(["git", "-C", str(cwd), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def commit(repo, name, text, msg):
    (repo / name).write_text(text)
    git(repo, "add", ".")
    git(repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", msg)


class ChecksBase(LaunchBase):
    def setUp(self):
        super().setUp()
        self.base = head(self.repo)
        commit(self.repo, "b.txt", "".join(f"line {i}\n" for i in range(450)), "big")
        self.head = head(self.repo)
        self.info = {"number": 7, "title": "Add b", "url": "https://example.invalid/pr/7", "headRefOid": self.head,
                     "base_sha": self.base, "baseRefName": "main"}
        p = mock.patch.object(review, "pr_info", lambda repo, pr: dict(self.info))
        p.start()
        self.addCleanup(p.stop)
        with self.db as conn:
            self.builder, _ = ledger.ensure_session(conn, "claude", "c-build", status_if_new="live", name="Builder",
                                                    name_source="user", cwd=str(self.repo))
            ledger.ensure_session(conn, "claude", "c-chief", status_if_new="live", name="Chief", name_source="user")
        standing.add(self.db, "claude", "c-chief", "Chief", str(self.tmp), role="chief")

    def code_review(self, rec=None):
        rec = rec or Recorder()
        return rec, review.start(self.db, self.data, self.tmux, {"claude": rec, "grok": object()}, self.settings,
                                 pr=7, cwd=str(self.repo), caller=self.builder, code_review=True)


class ChecksTest(ChecksBase):
    def test_code_review_is_claude_read_only_and_asks_for_a_record(self):
        rec, out = self.code_review()
        self.assertEqual(out["reviewer"], "claude")                     # even for a Claude-built PR
        p = rec.kw["prompt"]
        for want in ("Run /code-review medium on pull request #7", "Do not pass --fix or --comment", "reviewed 7 --findings N"):
            self.assertIn(want, p)
        for tool in ("Edit", "Write", "Bash(gh:*)"):
            self.assertIn(tool, rec.kw["disallowed"])
        self.assertEqual(head(out["worktree"]), self.head)
        self.assertTrue(review.of(self.db, out["session_id"])["code_review"])
        with self.assertRaisesRegex(Refused, "Claude Code's"):
            review.start(self.db, self.data, self.tmux, {"claude": Recorder(), "grok": object()}, self.settings,
                         pr=7, cwd=str(self.repo), caller=self.builder, code_review=True, by="grok")

    def test_only_the_review_session_records_its_review_on_its_head(self):
        _, out = self.code_review()
        with self.assertRaisesRegex(Refused, "Only the review session"):
            checks.record_review(self.db, self.data, self.builder, str(self.repo), 7, 0, "fine")
        with self.assertRaisesRegex(Refused, "Only the review session"):
            checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 8, 0, "wrong PR")
        for bad in ("many", -1):
            with self.assertRaises(Refused):
                checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, bad, "x")
        r = checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, "2", "Two edge cases.")
        self.assertEqual((r["sha"], r["findings"], r["repo"]), (self.head, 2, str(self.repo.resolve())))

    def test_verify_is_recorded_on_a_clean_commit_only(self):
        with self.assertRaisesRegex(Refused, "Say pass or fail"):
            checks.record_verify(self.db, self.data, self.builder, str(self.repo), "maybe", "x")
        with self.assertRaisesRegex(Refused, "Say what it checked"):
            checks.record_verify(self.db, self.data, self.builder, str(self.repo), "pass", "  ")
        (self.repo / "a.txt").write_text("changed\n")
        with self.assertRaisesRegex(Refused, "uncommitted changes"):
            checks.record_verify(self.db, self.data, self.builder, str(self.repo), "pass", "Clicked through checkout.")
        git(self.repo, "checkout", "-q", "--", "a.txt")
        (self.repo / "scratch.log").write_text("untracked is fine\n")
        r = checks.record_verify(self.db, self.data, self.builder, str(self.repo), "pass", "Clicked through checkout.")
        self.assertEqual(r["sha"], self.head)
        lv = cards.card(self.db, cwd=str(self.repo.resolve()))["last_verify"]
        self.assertEqual((lv["result"], lv["sha"]), ("pass", self.head))

    def test_a_worktree_records_against_its_main_repository(self):
        wt = worktrees.create(self.db, str(self.repo), "claude", "side")
        self.assertEqual(checks.repo_of(wt["path"]), str(self.repo.resolve()))

    def test_status_shows_what_is_on_the_head_and_asks_for_grok_when_large(self):
        s = checks.status(self.db, str(self.repo), 7)
        self.assertEqual(s["lines"], 450)
        self.assertTrue(s["grok_review_needed"])
        text = "\n".join(checks.status_lines(s))
        self.assertIn("Verify: the project has no verify skill.", text)
        self.assertIn("Review: nothing recorded", text)
        self.assertIn("a Grok review is needed too, and none is recorded", text)
        _, out = self.code_review()
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "No findings.")
        commit(self.repo, "c.txt", "c\n", "later")                     # a record on an older commit does not count
        self.info["headRefOid"] = head(self.repo)
        self.assertEqual(checks.status(self.db, str(self.repo), 7)["reviews"], [])

    def test_the_handoff_points_at_verify_when_the_project_has_one(self):
        skill = self.repo / ".claude" / "skills" / "verify" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("x")
        wt = worktrees.create(self.db, str(self.repo), "grok", "task")
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "grok", "g1", status_if_new="live", name="G", name_source="user",
                                           cwd=wt["path"])
        text = handoff.report(self.db, sid, None, "Done.", 0)
        self.assertIn("then run /verify (the project has a verify skill)", text)


class StartMissingTest(ChecksBase):
    def test_start_adds_a_code_review_once_and_says_when_grok_cannot_review(self):
        rec = Recorder()
        ad = {"claude": rec}
        said = checks.start_missing(self.db, self.data, self.tmux, ad, self.settings, str(self.repo), 7, self.builder)
        self.assertTrue(said[0].startswith("Started a code review"), said)
        self.assertIn("Grok is not enabled or not allowed", said[1])           # 450 lines, no Grok here
        self.assertIn("/code-review medium", rec.kw["prompt"])
        again = checks.start_missing(self.db, self.data, self.tmux, ad, self.settings, str(self.repo), 7, self.builder)
        self.assertEqual(again[0], "A code review of this PR is already running.")
        self.assertEqual(len(self.tmux.started), 1)

    def test_a_recorded_review_on_the_head_is_enough(self):
        _, out = self.code_review()
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "No findings.")
        with self.db as conn:
            conn.execute("UPDATE sessions SET status='ended' WHERE session_id=?", (out["session_id"],))
        said = checks.start_missing(self.db, self.data, self.tmux, {"claude": Recorder()}, self.settings,
                                    str(self.repo), 7, self.builder)
        self.assertEqual(said[0], "A Claude Code review is already recorded on the head commit.")

    def test_the_chief_template_checks_before_approving(self):
        from nightdesk.paths import REPO
        t = (REPO / "templates" / "agents" / "chief.md").read_text()
        self.assertIn("Before you approve a merge or release under a rule, run `ND checks PR --project NAME`", t)
        self.assertIn("run `ND press verify N` and act only if it shows that press", t)


class MergedRangeTest(LaunchBase):
    def test_a_merged_pr_reviews_its_own_commits_not_an_empty_range(self):
        base = head(self.repo)
        commit(self.repo, "d.txt", "d\n", "the PR")
        tip = head(self.repo)
        calls = []

        def fake_run(repo, *argv, timeout=60):
            calls.append(argv)
            if argv[:3] == ("gh", "pr", "view"):
                import json
                return json.dumps({"number": 9, "title": "t", "url": "u", "headRefOid": tip, "baseRefName": "main",
                                   "author": {}, "commits": [{"oid": tip}]})
            if argv[:2] == ("git", "fetch"):
                return ""
            if argv[:2] == ("git", "merge-base"):
                return tip                                  # the base branch already contains the head
            return subprocess.run(list(argv), cwd=repo, capture_output=True, text=True).stdout.strip()
        with mock.patch.object(review, "_run", fake_run):
            info = review.pr_info(str(self.repo), 9)        # main already holds the PR: merge-base is its head
        self.assertEqual(info["base_sha"], base)
        self.assertNotIn("commits", info)
