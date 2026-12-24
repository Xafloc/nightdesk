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
        self.assertIn(f"then check out {head(wt['path'])[:9]} (branch {wt['branch']}) with nothing uncommitted, run "
                      "/verify there", text)
        from nightdesk.agents import nd_command
        self.assertIn(f"`{nd_command()} verify pass|fail", text)                       # the full path (finding 7)
        _, out = self.code_review()                                                     # a review report: no /verify
        self.assertNotIn("/verify", handoff.report(self.db, out["session_id"], None, "Looks fine.", 0))


class ReviewFindingsTest(ChecksBase):
    """The first real /code-review of these checks (PR #149) found eleven problems; each has a test here."""

    def test_1_a_merged_pr_reviews_its_own_commits_not_an_empty_range(self):
        base, tip = self.base, self.head

        def fake_run(repo, *argv, timeout=60):
            if argv[:3] == ("gh", "pr", "view"):
                import json
                return json.dumps({"number": 9, "title": "t", "url": "u", "headRefOid": tip, "baseRefName": "main",
                                   "author": {}, "commits": [{"oid": tip}]})
            if argv[:2] == ("git", "fetch"):
                return ""
            if argv[:2] == ("git", "merge-base"):
                return tip                                   # the base branch already contains the head
            return subprocess.run(list(argv), cwd=repo, capture_output=True, text=True).stdout.strip()
        with mock.patch.object(review, "pr_info", ORIGINAL_PR_INFO), mock.patch.object(review, "_run", fake_run):
            info = review.pr_info(str(self.repo), 9)
        self.assertEqual(info["base_sha"], base)
        self.assertEqual(checks.size(str(self.repo), info["base_sha"], tip), 450)

    def test_2_a_review_is_recorded_on_the_reviewed_head_only(self):
        _, out = self.code_review()
        git(out["worktree"], "checkout", "-q", self.base)                    # moved off the reviewed commit
        with self.assertRaisesRegex(Refused, "not the reviewed head"):
            checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "fine")
        with self.assertRaisesRegex(Refused, "not the reviewed head"):
            checks.record_review(self.db, self.data, out["session_id"], str(self.repo / ".."), 7, 0, "fine")
        git(out["worktree"], "checkout", "-q", self.head)
        r = checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "fine")
        self.assertEqual(r["sha"], self.head)

    def test_3_a_failed_git_status_is_not_a_clean_tree(self):
        real = checks._git
        with mock.patch.object(checks, "_git", lambda cwd, *a: None if a[:1] == ("status",) else real(cwd, *a)):
            with self.assertRaisesRegex(Refused, "could not say"):
                checks.record_verify(self.db, self.data, self.builder, str(self.repo), "pass", "x")

    def test_4_verify_skills_are_read_from_the_pr_head(self):
        git(self.repo, "checkout", "-q", "-b", "add-skill")
        for d in (".claude/skills/verify", "node_modules/x/.claude/skills/verify"):
            (self.repo / d).mkdir(parents=True)
            (self.repo / d / "SKILL.md").write_text("x")
        commit(self.repo, ".claude/skills/verify/SKILL.md", "x", "skill")                # node_modules: never ours
        self.info["headRefOid"] = head(self.repo)
        git(self.repo, "checkout", "-q", "main")                              # the checkout has no skill
        self.assertFalse((self.repo / ".claude/skills/verify/SKILL.md").exists())
        s = checks.status(self.db, str(self.repo), 7)
        self.assertEqual(s["verify_skills"], [".claude/skills/verify/SKILL.md"])

    def test_5_a_moved_project_keeps_its_records(self):
        from nightdesk import moves
        checks.record_verify(self.db, self.data, self.builder, str(self.repo), "pass", "ok")
        new = self.repo.parent / "beta"
        self.repo.rename(new)
        moves.move(self.db, self.data, str(self.repo.resolve().parent / "alpha"), str(new))
        self.assertEqual(cards.card(self.db, cwd=str(new.resolve()))["last_verify"]["sha"], self.head)

    def test_9_a_submodule_is_its_own_repository(self):
        sub = self.root / "lib"
        sub.mkdir()
        git(sub, "init", "-q", "-b", "main")
        commit(sub, "x.txt", "x\n", "lib")
        subprocess.run(["git", "-C", str(self.repo), "-c", "protocol.file.allow=always", "submodule", "add", "-q",
                        str(sub), "libs/a"], check=True, capture_output=True)
        self.assertEqual(checks.repo_of(str(self.repo / "libs" / "a")), str((self.repo / "libs" / "a").resolve()))
        self.assertEqual(checks.repo_of(str(self.repo)), str(self.repo.resolve()))

    def test_10_a_project_folder_that_is_a_worktree_shows_its_main_repositorys_runs(self):
        checks.record_verify(self.db, self.data, self.builder, str(self.repo), "pass", "ok")
        wt = worktrees.create(self.db, str(self.repo), "claude", "side")
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, '2026-12-24T00:00:00Z')", (wt["path"],))
        self.assertEqual(cards.card(self.db, cwd=wt["path"])["last_verify"]["sha"], self.head)

    def test_11_the_owner_asking_mails_the_chief_not_the_owner(self):
        pr = {"number": 7, "title": "Fix", "url": "u", "headRefOid": "b" * 40, "base_sha": "a" * 40}
        for code_review in (True, False):
            p = review.prompt_for(pr, "claude", None, "/x/nd", code_review)
            self.assertIn('/x/nd mail send --to Chief "..."', p)
            self.assertNotIn('--to "the owner"', p)
        rec = Recorder()
        review.start(self.db, self.data, self.tmux, {"claude": rec, "grok": object()}, self.settings,
                     pr=7, cwd=str(self.repo), caller="owner", code_review=True)
        self.assertIn("--to Chief", rec.kw["prompt"])
        self.assertNotIn('--to "the owner"', rec.kw["prompt"])


ORIGINAL_PR_INFO = review.pr_info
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
