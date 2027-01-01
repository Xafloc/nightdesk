"""Recorded checks (docs/UPKEEP.md sections 1 and 3): verify runs and reviews on a commit, Claude's /code-review as a
read-only review, and what the chief sees for a PR's head."""
import os
import subprocess
from pathlib import Path
from unittest import mock

from nightdesk import board, cards, checks, handoff, ledger, review, standing, worktrees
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

    def test_status_shows_what_is_on_the_head_against_rule_9_whatever_the_size(self):
        s = checks.status(self.db, str(self.repo), 7)
        self.assertEqual(s["lines"], 450)                                 # size no longer asks for a second review
        text = "\n".join(checks.status_lines(s))
        self.assertIn("Verify: the project has no verify skill.", text)
        self.assertIn("Review: nothing recorded", text)
        self.assertIn("Rule 9: written by Claude Code; the review is by Claude Code, and none is recorded.", text)
        self.assertIn("say so in the approval", text)                     # only Claude Code is allowed here
        self.assertIn("A second review is needed only if it changes sign-in", text)
        self.assertNotIn("Grok review is needed", text)
        _, out = self.code_review()
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "No findings.")
        commit(self.repo, "c.txt", "c\n", "later")                     # a record on an older commit does not count
        self.info["headRefOid"] = head(self.repo)
        self.assertEqual(checks.status(self.db, str(self.repo), 7)["reviews"], [])

    def test_the_handoff_points_at_verify_when_the_project_has_one(self):
        skill = self.repo / ".claude" / "skills" / "verify" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        commit(self.repo, ".claude/skills/verify/SKILL.md", "x", "skill")              # on the commit handed over
        wt = worktrees.create(self.db, str(self.repo), "grok", "task")
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "grok", "g1", status_if_new="live", name="G", name_source="user",
                                           cwd=wt["path"])
        text = handoff.report(self.db, sid, None, "Done.", 0)
        self.assertIn(f"then check out {head(wt['path'])[:12]} (branch {wt['branch']}) with nothing uncommitted, run "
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
        self.assertNotEqual(checks.repo_of(str(self.repo / "libs" / "a")), checks.repo_of(str(self.repo)))
        self.assertEqual(checks.repo_of(str(self.repo)), str(self.repo.resolve()))

    def test_10_a_project_folder_that_is_a_worktree_shows_its_main_repositorys_runs(self):
        checks.record_verify(self.db, self.data, self.builder, str(self.repo), "pass", "ok")
        wt = worktrees.create(self.db, str(self.repo), "claude", "side")
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, '2026-12-24T00:00:00Z')", (wt["path"],))
        self.assertEqual(cards.card(self.db, cwd=wt["path"])["last_verify"]["sha"], self.head)

    def test_11_the_owner_asking_mails_the_chief_by_its_session(self):
        chief = board.chief_session(self.db)
        rec = Recorder()
        review.start(self.db, self.data, self.tmux, {"claude": rec, "grok": object()}, self.settings,
                     pr=7, cwd=str(self.repo), caller="owner", code_review=True)
        self.assertIn(f"mail send --to {chief[:12]} ", rec.kw["prompt"])                 # by id, found by role
        self.assertNotIn("the owner\"", rec.kw["prompt"])
        self.assertNotIn(self.builder[:12], rec.kw["prompt"])

    def test_154_6_with_no_chief_the_review_stays_in_its_window(self):
        pr = {"number": 7, "title": "Fix", "url": "u", "headRefOid": "b" * 40, "base_sha": "a" * 40}
        p = review.prompt_for(pr, "claude", None, "/x/nd", True, None)
        self.assertIn("there is no chief desk, so end with the review as your last reply", p)
        p = review.prompt_for(pr, "claude", ("s" * 36, "Builder"), "/x/nd", True, ("c" * 36, "Desk A"))
        self.assertIn("--to " + "s" * 12, p)
        self.assertIn("--to " + "c" * 12, p)

    def test_154_1_every_worktree_of_a_submodule_shares_one_key(self):
        sub = self.root / "lib"
        sub.mkdir()
        git(sub, "init", "-q", "-b", "main")
        commit(sub, "x.txt", "x\n", "lib")
        subprocess.run(["git", "-C", str(self.repo), "-c", "protocol.file.allow=always", "submodule", "add", "-q",
                        str(sub), "libs/a"], check=True, capture_output=True)
        main = self.repo / "libs" / "a"
        side = self.root / "lib-side"
        git(main, "worktree", "add", "-q", "-b", "side", str(side))
        self.assertEqual(checks.repo_of(str(side)), checks.repo_of(str(main)))           # one key, from either
        self.assertNotEqual(checks.repo_of(str(main)), checks.repo_of(str(self.repo)))

    def test_154_2_a_merged_pr_that_merged_its_base_counts_only_its_own_change(self):
        git(self.repo, "checkout", "-q", "-b", "pr", self.base)
        commit(self.repo, "mine.txt", "".join(f"m{i}\n" for i in range(10)), "the PR's own change")
        own = head(self.repo)
        git(self.repo, "checkout", "-q", "main")                                   # main moves on (the 450 lines)
        git(self.repo, "checkout", "-q", "pr")
        git(self.repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "merge", "-q", "--no-edit", "main")
        tip = head(self.repo)
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "merge", "-q", "--no-ff", "--no-edit", "pr")
        merge = head(self.repo)

        def fake_run(repo, *argv, timeout=60):
            if argv[:3] == ("gh", "pr", "view"):
                import json
                return json.dumps({"number": 9, "title": "t", "url": "u", "headRefOid": tip, "baseRefName": "main",
                                   "author": {}, "commits": [{"oid": own}, {"oid": tip}], "mergeCommit": {"oid": merge}})
            if argv[:2] == ("git", "fetch"):
                return ""
            if argv[:2] == ("git", "merge-base") and argv[2].startswith("origin/"):
                return tip
            p = subprocess.run(list(argv), cwd=repo, capture_output=True, text=True)
            if p.returncode:
                raise Refused(p.stderr)
            return p.stdout.strip()
        with mock.patch.object(review, "pr_info", ORIGINAL_PR_INFO), mock.patch.object(review, "_run", fake_run):
            info = review.pr_info(str(self.repo), 9)
        self.assertEqual(checks.size(str(self.repo), info["base_sha"], tip), 10)       # not the 450 merged in

    def test_154_3_an_unreadable_tree_is_unknown_not_no_skill(self):
        self.info["headRefOid"] = "f" * 40                                          # git cannot read this commit
        with mock.patch.object(checks, "size", lambda *a: 1):
            s = checks.status(self.db, str(self.repo), 7)
        self.assertIsNone(s["verify_skills"])
        self.assertIn("whether it has a verify skill is unknown", "\n".join(checks.status_lines(s)))

    def test_154_4_a_move_under_a_linked_parent_keeps_the_records(self):
        from nightdesk import moves
        link = self.tmp / "linked"
        link.symlink_to(self.root)
        with self.db as conn:
            conn.execute("UPDATE projects SET cwd=?", (str(link / "alpha"),))
        checks.record_verify(self.db, self.data, self.builder, str(self.repo), "pass", "ok")
        (self.root / "alpha").rename(self.root / "gamma")
        moves.move(self.db, self.data, str(link / "alpha"), str(link / "gamma"))
        self.assertEqual(checks.latest_verify(self.db, str((self.root / "gamma").resolve()))["sha"], self.head)

    def test_154_5_a_skill_under_a_non_ascii_folder_is_found(self):
        d = self.repo / "café" / ".claude" / "skills" / "verify"
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text("x")
        commit(self.repo, "café/.claude/skills/verify/SKILL.md", "x", "skill")
        self.assertEqual(checks.verify_skills_at(str(self.repo), head(self.repo)), ["café/.claude/skills/verify/SKILL.md"])


    def test_154b_5_an_unreadable_base_is_unknown_and_review_refuses(self):
        def fake_run(repo, *argv, timeout=60):
            if argv[:3] == ("gh", "pr", "view"):
                import json
                return json.dumps({"number": 9, "title": "t", "url": "u", "headRefOid": self.head, "baseRefName": "main",
                                   "author": {}, "commits": [], "mergeCommit": None})
            if argv[:2] == ("git", "fetch"):
                return ""
            return self.head                                              # merge-base: the head (merged)
        with mock.patch.object(review, "pr_info", ORIGINAL_PR_INFO), mock.patch.object(review, "_run", fake_run):
            info = review.pr_info(str(self.repo), 9)
        self.assertIsNone(info["base_sha"])
        self.assertIsNone(checks.size(str(self.repo), None, self.head))
        self.info["base_sha"] = None
        s = checks.status(self.db, str(self.repo), 7)
        self.assertIsNone(s["lines"])
        text = "\n".join(checks.status_lines(s))
        self.assertIn("Size unknown (its base cannot be read here): no review is possible", text)
        self.assertNotIn("Over 400", text)
        with self.assertRaisesRegex(Refused, "range is empty or unknown"):
            self.code_review()

    def test_154b_6_commands_in_the_prompt_are_shell_quoted(self):
        pr = {"number": 7, "title": "Fix", "url": "u", "headRefOid": "b" * 40, "base_sha": "a" * 40}
        p = review.prompt_for(pr, "claude", ("abc$(x)defghij", 'Bad "name" `x`'), "/x y/nd", True, None)
        self.assertIn("`'/x y/nd' mail send --to 'abc$(x)defgh' ", p)

    def test_154b_7_no_second_review_of_the_same_head_while_one_runs(self):
        self.code_review()
        with self.assertRaisesRegex(Refused, "already running"):
            self.code_review()
        self.assertEqual(len(self.tmux.started), 1)
        commit(self.repo, "e.txt", "e\n", "a new head")
        self.info["headRefOid"] = head(self.repo)
        self.code_review()                                                # a new head gets a new review
        self.assertEqual(len(self.tmux.started), 2)


    def test_154c_1_a_head_that_is_a_merge_commit_landed_by_fast_forward(self):
        git(self.repo, "checkout", "-q", "-b", "dev", self.base)
        commit(self.repo, "f1.txt", "".join(f"a{i}\n" for i in range(20)), "feature one")
        first = head(self.repo)
        git(self.repo, "checkout", "-q", "-b", "feat")
        commit(self.repo, "f2.txt", "b\n", "feature two")
        f2 = head(self.repo)
        git(self.repo, "checkout", "-q", "dev")
        git(self.repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "merge", "-q", "--no-ff", "--no-edit", "feat")
        tip = head(self.repo)                                       # the release PR's head: a merge commit

        def fake_run(repo, *argv, timeout=60):
            if argv[:3] == ("gh", "pr", "view"):
                import json
                return json.dumps({"number": 9, "title": "t", "url": "u", "headRefOid": tip, "baseRefName": "main",
                                   "author": {}, "commits": [{"oid": first}, {"oid": f2}, {"oid": tip}],
                                   "mergeCommit": {"oid": tip}})
            if argv[:2] == ("git", "fetch"):
                return ""
            if argv[:2] == ("git", "merge-base") and argv[2].startswith("origin/"):
                return tip                                          # fast-forwarded: main is the head
            p = subprocess.run(list(argv), cwd=repo, capture_output=True, text=True)
            if p.returncode:
                raise Refused(p.stderr)
            return p.stdout.strip()
        with mock.patch.object(review, "pr_info", ORIGINAL_PR_INFO), mock.patch.object(review, "_run", fake_run):
            info = review.pr_info(str(self.repo), 9)
        self.assertEqual(info["base_sha"], self.base)
        self.assertEqual(checks.size(str(self.repo), info["base_sha"], tip), 21)    # both features, not just the last

    def test_154c_2_a_reviewer_that_recorded_its_review_no_longer_blocks_a_new_one(self):
        _, out = self.code_review()
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "Clean.")
        self.code_review()                                           # the first one is open but finished
        self.assertEqual(len(self.tmux.started), 2)


    def test_grok_1_a_fast_forward_after_merging_the_base_counts_only_its_own_change(self):
        git(self.repo, "checkout", "-q", "-b", "pr", self.base)
        commit(self.repo, "mine.txt", "".join(f"m{i}\n" for i in range(10)), "the PR's own change")
        own = head(self.repo)
        git(self.repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "merge", "-q", "--no-edit", "main")
        tip = head(self.repo)                                       # then main fast-forwards to this

        def fake_run(repo, *argv, timeout=60):
            if argv[:3] == ("gh", "pr", "view"):
                import json
                return json.dumps({"number": 9, "title": "t", "url": "u", "headRefOid": tip, "baseRefName": "main",
                                   "author": {}, "commits": [{"oid": own}, {"oid": tip}], "mergeCommit": {"oid": tip}})
            if argv[:2] == ("git", "fetch"):
                return ""
            if argv[:2] == ("git", "merge-base") and argv[2].startswith("origin/"):
                return tip
            p = subprocess.run(list(argv), cwd=repo, capture_output=True, text=True)
            if p.returncode:
                raise Refused(p.stderr)
            return p.stdout.strip()
        with mock.patch.object(review, "pr_info", ORIGINAL_PR_INFO), mock.patch.object(review, "_run", fake_run):
            info = review.pr_info(str(self.repo), 9)
        self.assertEqual(info["base_sha"], self.head)                 # main as it was merged in
        self.assertEqual(checks.size(str(self.repo), info["base_sha"], tip), 10)        # not 460

    def test_grok_2_the_handoff_reads_the_skill_on_the_handed_off_commit(self):
        skill = self.repo / ".claude" / "skills" / "verify" / "SKILL.md"
        skill.parent.mkdir(parents=True)
        skill.write_text("x")                                        # only on disk in the main checkout
        wt = worktrees.create(self.db, str(self.repo), "grok", "task")
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "grok", "g2", status_if_new="live", name="G", name_source="user",
                                           cwd=wt["path"])
        self.assertNotIn("/verify", handoff.report(self.db, sid, None, "Done.", 0))

    def test_grok_3_skill_lookup_matches_the_disk_walk_for_submodules_and_links(self):
        sub = self.root / "lib"
        sub.mkdir()
        git(sub, "init", "-q", "-b", "main")
        (sub / ".claude/skills/verify").mkdir(parents=True)
        commit(sub, ".claude/skills/verify/SKILL.md", "x", "lib skill")
        subprocess.run(["git", "-C", str(self.repo), "-c", "protocol.file.allow=always", "submodule", "add", "-q",
                        str(sub), "libs/a"], check=True, capture_output=True)
        link_dir = self.repo / "tools" / ".claude" / "skills" / "verify"
        link_dir.mkdir(parents=True)
        (link_dir / "SKILL.md").symlink_to(self.repo / "a.txt")
        git(self.repo, "add", ".")
        git(self.repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", "submodule and link")
        at = checks.verify_skills_at(str(self.repo), head(self.repo))
        self.assertEqual(at, ["libs/a/.claude/skills/verify/SKILL.md"])
        self.assertEqual(cards.verify_skills(self.repo), at)

    def test_grok_4_every_command_in_the_prompts_is_quoted(self):
        pr = {"number": 7, "title": "Fix", "url": "u", "headRefOid": "b" * 40, "base_sha": "a" * 40}
        for reviewer, cr in (("grok", False), ("claude", False), ("claude", True)):
            p = review.prompt_for(pr, reviewer, ("s" * 36, "B"), "/x y/nd", cr, None)
            self.assertNotIn("`/x y/nd", p)
            self.assertIn("'/x y/nd' reviewed 7", p)
        self.assertIn("'/x y/nd' report --tests", handoff.preamble(self.db, str(self.repo), "/x y/nd"))


    def _submodule(self, at="libs/a", skill_in=""):
        sub = self.root / ("lib-" + at.replace("/", "-"))
        sub.mkdir()
        git(sub, "init", "-q", "-b", "main")
        if skill_in is not None:
            d = sub / skill_in / ".claude/skills/verify"
            d.mkdir(parents=True)
            commit(sub, f"{skill_in + '/' if skill_in else ''}.claude/skills/verify/SKILL.md", "x", "skill")
        else:
            commit(sub, "x.txt", "x\n", "no skill")
        return sub

    def _add(self, where, sub, at):
        subprocess.run(["git", "-C", str(where), "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), at],
                       check=True, capture_output=True)
        git(where, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", "add " + at)

    def test_r4_1_a_submodule_skill_is_found_from_a_worktree_that_never_checked_it_out(self):
        self._add(self.repo, self._submodule(), "libs/a")
        wt = worktrees.create(self.db, str(self.repo), "grok", "task")
        self.assertEqual(checks.verify_skills_at(wt["path"], head(wt["path"])), ["libs/a/.claude/skills/verify/SKILL.md"])

    def test_r4_2_a_nested_submodule_skill_is_found_as_on_disk(self):
        inner = self._submodule("nest", skill_in="")
        outer = self._submodule("outer", skill_in=None)
        self._add(outer, inner, "extra/nest")
        self._add(self.repo, outer, "libs/a")
        subprocess.run(["git", "-C", str(self.repo), "-c", "protocol.file.allow=always", "submodule", "update", "--init",
                        "--recursive", "-q"], check=True, capture_output=True)
        want = ["libs/a/extra/nest/.claude/skills/verify/SKILL.md"]
        self.assertEqual(cards.verify_skills(self.repo), want)
        self.assertEqual(checks.verify_skills_at(str(self.repo), head(self.repo)), want)

    def test_r4_3_an_uninitialised_submodule_without_a_skill_is_none_not_unknown(self):
        self._add(self.repo, self._submodule(skill_in=None), "libs/a")
        wt = worktrees.create(self.db, str(self.repo), "grok", "task")
        self.assertEqual(checks.verify_skills_at(wt["path"], head(wt["path"])), [])

    def test_r4_4_records_follow_a_move_whatever_links_the_old_place_went_through(self):
        from nightdesk import moves
        # the parent folder moved and a link was left in its place
        home = self.tmp / "home"
        (home / "Projects").mkdir(parents=True)
        repo = home / "Projects" / "beta"
        self.repo.rename(repo)
        with self.db as conn:
            conn.execute("UPDATE projects SET cwd=?", (str(repo),))
        checks.record_verify(self.db, self.data, self.builder, str(repo), "pass", "ok")
        (home / "Projects").rename(home / "Code")
        (home / "Projects").symlink_to(home / "Code")
        moves.move(self.db, self.data, str(repo), str(home / "Code" / "beta"))
        self.assertEqual(checks.latest_verify(self.db, str((home / "Code" / "beta").resolve()))["sha"], self.head)

    def test_r4_5_a_project_that_is_itself_a_link_takes_its_records(self):
        from nightdesk import moves
        link = self.tmp / "alias"
        link.symlink_to(self.repo)
        with self.db as conn:
            conn.execute("UPDATE projects SET cwd=?", (str(link),))
        checks.record_verify(self.db, self.data, self.builder, str(link), "pass", "ok")
        renamed = self.repo.parent / "delta"
        self.repo.rename(renamed)
        link.unlink()
        link.symlink_to(renamed)
        moves.move(self.db, self.data, str(link), str(renamed))
        self.assertEqual(checks.latest_verify(self.db, str(renamed.resolve()))["sha"], self.head)

    def test_r4_6_a_reviewer_whose_turn_is_over_does_not_block_and_a_refusal_names_who(self):
        _, out = self.code_review()
        with self.assertRaisesRegex(Refused, r"already running \(.*\)\. It is mailed to Builder and the chief"):
            self.code_review()
        with self.db as conn:
            conn.execute("INSERT INTO turns(session_id, uuid, role, ts, text) VALUES (?,?,?,?,?)",
                         (out["session_id"], "t1", "assistant", "t", "I could not finish."))
            ledger.set_live(conn, out["session_id"])
            conn.execute("UPDATE sessions SET activity='idle' WHERE session_id=?", (out["session_id"],))
        self.code_review()                                       # finished without recording: no longer blocks
        self.assertEqual(len(self.tmux.started), 2)


class ReviewStartTest(ChecksBase):
    """review.start, worktrees.create and checks.project_repo, as the queue's dispatcher uses them."""
    def test_d2_1_a_starting_review_of_another_kind_keeps_its_worktree(self):
        out = review.start(self.db, self.data, self.tmux, {"claude": Recorder(), "grok": object()}, self.settings,
                           pr=7, cwd=str(self.repo), caller=self.builder, by="claude")       # still 'starting'
        _, cr = self.code_review()
        self.assertNotEqual(cr["worktree"], out["worktree"])

    def test_d2_3_a_broken_or_moved_worktree_is_not_reused(self):
        wt = worktrees.create(self.db, str(self.repo), "claude", "pr-7", base=self.head, prefix="review")
        git(wt["path"], "checkout", "-q", self.base)                    # no longer at the head
        self.assertIsNone(review._unused_worktree(self.db, str(self.repo), "claude", 7, self.head))
        git(wt["path"], "checkout", "-q", self.head)
        self.assertEqual(review._unused_worktree(self.db, str(self.repo), "claude", 7, self.head)["path"], wt["path"])
        (Path(wt["path"]) / ".git").write_text("gitdir: /nowhere\n")      # git cannot run there
        self.assertIsNone(review._unused_worktree(self.db, str(self.repo), "claude", 7, self.head))

    def test_d2_4_another_prs_review_of_the_same_commit_does_not_count(self):
        _, out = self.code_review()
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "Fine.")
        self.assertEqual(len(checks.status(self.db, str(self.repo), 7)["reviews"]), 1)
        self.info["number"] = 8
        self.assertEqual(checks.status(self.db, str(self.repo), 8)["reviews"], [])

    def test_d3_1_a_grok_review_starts_from_a_builders_worktree(self):
        from nightdesk import allow
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        builder_wt = worktrees.create(self.db, str(self.repo), "claude", "feature")   # where PRs are built
        out = review.start(self.db, self.data, self.tmux, {"claude": Recorder(), "grok": self.a}, self.settings,
                           pr=7, cwd=builder_wt["path"], caller=self.builder, by="grok")
        self.assertEqual(worktrees.of(self.db, out["worktree"])["repo"], str(self.repo.resolve()))
        self.assertEqual(allow.project_of(self.db, out["worktree"]), str(self.repo.resolve()))

    def test_d3_2_a_git_timeout_is_a_refusal_not_a_traceback(self):
        real = subprocess.run
        def slow(argv, *a, **kw):
            if "worktree" in argv and "add" in argv:
                raise subprocess.TimeoutExpired(argv, 120)
            return real(argv, *a, **kw)
        with mock.patch.object(worktrees.subprocess, "run", slow):
            with self.assertRaisesRegex(Refused, "git worktree took longer than 120 seconds"):
                self.code_review()

    def test_d4_1_a_worktree_made_from_a_builders_worktree_starts_from_the_builders_commit(self):
        b = worktrees.create(self.db, str(self.repo), "claude", "feature")
        commit(Path(b["path"]), "work.txt", "w\n", "the builder's work")
        g = worktrees.create(self.db, b["path"], "grok", "handoff")          # what nd handoff does
        self.assertEqual(g["base"], head(b["path"]))
        self.assertEqual(os.path.dirname(g["path"]), os.path.dirname(b["path"]))   # beside the caller, as before

    def test_d4_3_the_project_of_a_submodule_or_bare_worktree_is_its_checkout(self):
        sub = self.root / "libx"
        sub.mkdir()
        git(sub, "init", "-q", "-b", "main")
        commit(sub, "x.txt", "x\n", "lib")
        subprocess.run(["git", "-C", str(self.repo), "-c", "protocol.file.allow=always", "submodule", "add", "-q",
                        str(sub), "libs/a"], check=True, capture_output=True)
        self.assertEqual(checks.project_repo(str(self.repo / "libs" / "a")), str((self.repo / "libs" / "a").resolve()))
        bare = self.root / "app.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(self.repo), str(bare)], check=True, capture_output=True)
        tree = self.root / "app-main"
        git(bare, "worktree", "add", "-q", str(tree), "main")
        self.assertEqual(checks.project_repo(str(tree)), str(tree.resolve()))
        self.assertEqual(checks.project_repo(str(self.repo)), str(self.repo.resolve()))

    def test_d4_2_a_leftover_review_worktree_is_reused_from_a_builders_worktree(self):
        b = worktrees.create(self.db, str(self.repo), "claude", "feature")
        left = worktrees.create(self.db, b["path"], "claude", "pr-7", base=self.head, prefix="review")
        self.assertEqual(review._unused_worktree(self.db, checks.project_repo(b["path"]), "claude", 7, self.head)["path"],
                         left["path"])


ORIGINAL_PR_INFO = review.pr_info


class StartMissingTest(ChecksBase):
    """`nd checks --start` queues for the reviewer desks (reviewq.py); it never starts a session itself."""
    def test_start_queues_one_review_once_whatever_the_size(self):
        said = checks.start_missing(self.db, self.data, self.tmux, {"claude": Recorder()}, self.settings,
                                    str(self.repo), 7, self.builder)
        self.assertIn("say so in the approval", said[0])                  # Claude Code wrote it; no other agent here
        self.assertIn("Queued for the Reviewer desk, which is not called in yet", said[1])
        self.assertEqual(len(said), 2)                                    # 450 lines: no second review by size
        again = checks.start_missing(self.db, self.data, self.tmux, {"claude": Recorder()}, self.settings,
                                     str(self.repo), 7, self.builder)
        self.assertTrue(again[1].startswith("Already queued."), again)
        self.assertEqual(self.tmux.started, [])
        self.assertEqual(len(self.db.query("SELECT * FROM review_queue")), 1)

    def test_a_new_head_gets_its_own_item(self):
        checks.start_missing(self.db, self.data, self.tmux, {"claude": Recorder()}, self.settings, str(self.repo), 7, self.builder)
        commit(self.repo, "g.txt", "g\n", "a new head")
        self.info["headRefOid"] = head(self.repo)
        checks.start_missing(self.db, self.data, self.tmux, {"claude": Recorder()}, self.settings, str(self.repo), 7, self.builder)
        self.assertEqual(len(self.db.query("SELECT * FROM review_queue")), 2)

    def test_a_recorded_review_by_the_right_agent_on_the_head_is_enough(self):
        _, out = self.code_review()
        checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "No findings.")
        said = checks.start_missing(self.db, self.data, self.tmux, {"claude": Recorder()}, self.settings,
                                    str(self.repo), 7, self.builder)
        self.assertEqual(said[1], "The review by Claude Code is already recorded on the head commit.")

    def test_the_reviewer_is_not_the_author_unless_the_project_says_so(self):
        from nightdesk import allow
        cwd = str(self.repo.resolve())
        allow.save(self.db, self.data, cwd, ["grok"])
        both = {"claude": Recorder(), "grok": self.a}
        s = checks.status(self.db, str(self.repo), 7)                     # Claude Code (the primary) wrote it
        self.assertEqual((s["author"], s["first"], s["first_kind"], s["note"]), ("claude", "grok", "grok", None))
        said = checks.start_missing(self.db, self.data, self.tmux, both, self.settings, str(self.repo), 7, self.builder)
        self.assertEqual([r["kind"] for r in self.db.query("SELECT kind FROM review_queue")], ["grok"])
        self.info["headRefName"] = "agent/grok/feature"                   # Grok wrote it: Claude Code's /code-review
        s = checks.status(self.db, str(self.repo), 7)
        self.assertEqual((s["author"], s["first"], s["first_kind"]), ("grok", "claude", "code-review"))
        self.info["headRefName"] = "night/2027-01-01-tidy"                # the night shift runs Claude Code
        self.assertEqual(checks.status(self.db, str(self.repo), 7)["first"], "grok")
        allow.set_reviewer(self.db, self.data, cwd, "claude")             # the owner's choice on the card wins
        s = checks.status(self.db, str(self.repo), 7)
        self.assertEqual(s["first"], "claude")
        self.assertIn("which wrote it", s["note"])
        allow.set_reviewer(self.db, self.data, cwd, None)
        self.assertIsNone(allow.reviewer(self.db, cwd))
        with self.assertRaises(Refused):
            allow.set_reviewer(self.db, self.data, cwd, "nobody")
        import re
        src = Path(checks.__file__).resolve().parent                      # the page is its only writer
        callers = sorted(f.name for f in src.rglob("*.py") if f.name != "allow.py"
                         and re.search(r"\ballow\.set_reviewer\b", f.read_text()))
        self.assertEqual(callers, ["server.py"])

    def test_a_second_review_only_when_the_change_is_sensitive(self):
        from nightdesk import allow
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        both = {"claude": Recorder(), "grok": self.a}
        checks.start_missing(self.db, self.data, self.tmux, both, self.settings, str(self.repo), 7, self.builder)
        self.assertEqual(len(self.db.query("SELECT * FROM review_queue")), 1)   # not sensitive: one review
        said = checks.start_missing(self.db, self.data, self.tmux, both, self.settings, str(self.repo), 7, self.builder,
                                    sensitive=True)
        self.assertEqual(sorted(r["kind"] for r in self.db.query("SELECT kind FROM review_queue")),
                         ["code-review", "grok"])                          # Claude wrote, Grok reviews, no third: Claude
        s = checks.status(self.db, str(self.repo), 7, sensitive=True)
        self.assertEqual((s["second"], s["second_kind"]), ("claude", "code-review"))
        self.assertTrue(any("A second review (sign-in" in x for x in checks.status_lines(s)))
        self.info["headRefName"] = "agent/grok/x"                          # Grok wrote, Claude's /code-review first:
        s = checks.status(self.db, str(self.repo), 7, sensitive=True)      # the second is the Second Reviewer's
        self.assertEqual((s["first_kind"], s["second_kind"]), ("code-review", "claude"))

    def test_an_unknown_base_goes_to_the_owner_and_queues_nothing(self):
        self.info["base_sha"] = None
        said = checks.start_missing(self.db, self.data, self.tmux, {"claude": Recorder()}, self.settings,
                                    str(self.repo), 7, self.builder)
        self.assertEqual(len(said), 1)
        self.assertIn("no review can be queued", said[0])
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM review_queue")[0]["n"], 0)

    def test_the_chief_template_checks_before_approving(self):
        from nightdesk.paths import REPO
        t = (REPO / "templates" / "agents" / "chief.md").read_text()
        self.assertIn("Before you approve a merge or release under a rule, run `ND checks PR --project NAME`", t)
        self.assertIn("run `ND press verify N` and act only if it shows that press", t)
        self.assertIn("second review a sensitive change needs, is missing", t)
        self.assertIn("say so in your approval", t)
        self.assertIn("A verify run that FAILED on the head is a NO", t)


class FreshReviewFolderTest(ChecksBase):
    """#159: every review starts in a folder no session used before, so no earlier review's result is found there."""

    def test_two_reviews_of_one_head_never_share_a_path_even_after_removal(self):
        a = worktrees.create(self.db, str(self.repo), "claude", "pr-7", base=self.head, prefix="review", unique=True)
        git(self.repo, "worktree", "remove", a["path"])
        git(self.repo, "branch", "-D", a["branch"])
        b = worktrees.create(self.db, str(self.repo), "claude", "pr-7", base=self.head, prefix="review", unique=True)
        self.assertNotEqual(a["path"], b["path"])
        self.assertIn(f"pr-7-{self.head[:7]}-", b["path"])
        plain = worktrees.create(self.db, str(self.repo), "claude", "task", base=self.head)
        self.assertTrue(plain["path"].endswith(".claude-task"))            # other worktrees keep their names


    def test_a_folder_an_ended_review_ran_in_is_never_reused(self):
        from nightdesk import ledger as L
        a = worktrees.create(self.db, str(self.repo), "claude", "pr-7", base=self.head, prefix="review", unique=True)
        with self.db as conn:                                # ended, and no turns imported yet
            L.ensure_session(conn, "claude", "c-old-review", status_if_new="ended", cwd=a["path"])
        self.assertIsNone(review._unused_worktree(self.db, str(self.repo), "claude", 7, self.head))
        b = worktrees.create(self.db, str(self.repo), "claude", "pr-70", base=self.head, prefix="review", unique=True)
        self.assertNotEqual(review._unused_worktree(self.db, str(self.repo), "claude", 7, self.head), b)   # not #70's


class RecordOnceTest(ChecksBase):
    """#159: one review per session and head, the latest record; the brief says record once, when finished."""

    def test_a_later_record_replaces_the_earlier_in_nd_checks(self):
        _, out = self.code_review()
        first = checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 2, "a partial pass")
        self.assertEqual(first["replaces"], 0)
        second = checks.record_review(self.db, self.data, out["session_id"], out["worktree"], 7, 0, "finished: clean")
        self.assertEqual(second["replaces"], 1)
        s = checks.status(self.db, str(self.repo), 7)
        self.assertEqual([(r["findings"], r["superseded"]) for r in s["reviews"]], [(0, 1)])
        text = "\n".join(checks.status_lines(s))
        self.assertIn("finished: clean", text)
        self.assertNotIn("a partial pass", text)
        self.assertIn("1 earlier one(s) from the same session left out", text)
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM checks WHERE kind='review'")[0]["n"], 2)   # never edited

    def test_two_sessions_each_count(self):
        rows = [{"id": 1, "kind": "review", "session_id": "a", "sha": "h"}, {"id": 2, "kind": "review", "session_id": "b",
                "sha": "h"}, {"id": 3, "kind": "verify", "session_id": "c", "sha": "h"}]
        self.assertEqual([r["id"] for r in checks.latest_reviews(rows)], [1, 2, 3])

    def test_the_brief_says_record_once_after_it_finished(self):
        rec, _ = self.code_review()
        p = rec.kw["prompt"]
        self.assertIn("only after your review has finished", p)
        self.assertIn("wait for its own finished result", p)

    def test_a_step_limited_review_may_record_unfinished_and_nobody_is_told_to_record_again(self):
        p = review.prompt_for(dict(self.info), "grok", None, "nd", max_turns=11)
        self.assertIn("by the step limit given below, finished or not", p)
        self.assertNotIn("only after your review has finished", p)
        self.assertNotIn("record again:", p)
        self.assertIn("only after your review has finished", review.prompt_for(dict(self.info), "grok", None, "nd"))
