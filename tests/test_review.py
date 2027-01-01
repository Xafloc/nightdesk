"""Cross-model review (docs/SECOND-AGENT.md, phase 2): the other agent reviews a PR, read-only, in its own worktree,
and the review is mailed to the builder and the chief, never posted to GitHub."""
import json
import unittest
from unittest import mock

from nightdesk import allow, budget, control, handoff, ledger, review, standing
from nightdesk.control import Refused
from tests.test_grok import FakeTmux, LaunchBase, git


class Recorder:
    """A Claude-like adapter that records what it was asked to start."""
    name = "claude"

    def __init__(self):
        self.kw = None

    def launch_argv(self, asid, **kw):
        self.kw = kw
        return ["true"]

    def models(self):
        return []

    def efforts(self):
        return []

    def named_agents(self):
        return []


class PickTest(LaunchBase):
    def test_the_other_agent_by_default(self):
        ad = {"claude": object(), "grok": object()}
        self.assertEqual(review.reviewer_for("claude", None, ad), "grok")
        self.assertEqual(review.reviewer_for("grok", None, ad), "claude")
        self.assertEqual(review.reviewer_for("claude", "claude", ad), "claude")
        with self.assertRaises(Refused):
            review.reviewer_for(None, None, ad)                      # the owner says who
        with self.assertRaises(Refused):
            review.reviewer_for("claude", "nobody", ad)

    def test_the_prompt_forbids_changes_and_posting(self):
        pr = {"number": 7, "title": "Fix", "url": "https://example.invalid/pr/7", "headRefOid": "b" * 40, "base_sha": "a" * 40}
        g = review.prompt_for(pr, "grok", ("s" * 36, "Builder"), "/x/nd")
        self.assertIn("read-only worktree", g)
        self.assertIn("Do not edit files, commit, or post anything to GitHub", g)
        self.assertIn("/x/nd report --tests", g)
        c = review.prompt_for(pr, "claude", ("s" * 36, "Builder"), "/x/nd")
        self.assertIn('/x/nd mail send --to ssssssssssss "..."` (Builder)', c)


class StartTest(LaunchBase):
    def setUp(self):
        super().setUp()
        (self.repo / "c.txt").write_text("c\n")
        git(self.repo, "add", ".")
        git(self.repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", "two")
        self.head = __import__("subprocess").run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True,
                                                 text=True).stdout.strip()
        info = {"number": 7, "title": "Add c", "url": "https://example.invalid/pr/7", "headRefOid": self.head,
                "base_sha": self.head, "baseRefName": "main"}
        p = mock.patch.object(review, "pr_info", lambda repo, pr: dict(info))
        p.start()
        self.addCleanup(p.stop)
        with self.db as conn:
            self.builder, _ = ledger.ensure_session(conn, "claude", "c-build", status_if_new="live", name="Builder",
                                                    name_source="user", cwd=str(self.repo))
            self.chief, _ = ledger.ensure_session(conn, "claude", "c-chief", status_if_new="live", name="Chief",
                                                  name_source="user")
        standing.add(self.db, "claude", "c-chief", "Chief", str(self.tmp), role="chief")

    def test_grok_reviews_read_only_and_reports_to_builder_and_chief(self):
        with self.assertRaisesRegex(Refused, "not allowed in this project"):
            review.start(self.db, self.data, self.tmux, {"claude": Recorder(), "grok": self.a}, self.settings,
                         pr=7, cwd=str(self.repo), caller=self.builder)
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        budget.set_budget(self.db, "grok", 5)
        out = review.start(self.db, self.data, self.tmux, {"claude": Recorder(), "grok": self.a}, self.settings,
                           pr=7, cwd=str(self.repo), caller=self.builder)
        name, cwd, argv, env = self.tmux.started[0]
        self.assertEqual(out["reviewer"], "grok")
        self.assertEqual(git_out(cwd, "rev-parse", "HEAD"), self.head)
        self.assertRegex(git_out(cwd, "rev-parse", "--abbrev-ref", "HEAD"), rf"^review/grok/pr-7-{self.head[:7]}-[0-9a-z]+$")
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "plan")
        for rule in ("--deny=Edit", "--deny=Write", "--deny=Bash(gh *)", "--read-only"):
            self.assertIn(rule, argv)
        resumed = self.a.resume_argv(out["agent_session_id"], name="Review")
        self.assertIn("--read-only", resumed)                          # still read-only after a resume
        self.assertEqual(resumed[resumed.index("--permission-mode") + 1], "plan")
        self.assertEqual(sorted(handoff.recipients(self.db, out["session_id"], None)), sorted([self.builder, self.chief]))
        self.assertTrue(handoff.report(self.db, out["session_id"], "", "Looks fine.", 0)
                        .startswith("[Review of pull request #7 by Grok Build"))

    def test_claude_reviews_with_change_tools_refused(self):
        rec = Recorder()
        with self.db as conn:
            gsid, _ = ledger.ensure_session(conn, "grok", "g-build", status_if_new="live", name="Grok builder",
                                            name_source="user", cwd=str(self.repo))
        out = review.start(self.db, self.data, self.tmux, {"claude": rec, "grok": self.a}, self.settings,
                           pr=7, cwd=str(self.repo), caller=gsid)
        self.assertEqual(out["reviewer"], "claude")
        for tool in ("Edit", "Write", "Bash(git push:*)", "Bash(gh:*)"):
            self.assertIn(tool, rec.kw["disallowed"])
        self.assertEqual(self.tmux.started[0][1], out["worktree"])
        self.assertIn("review/claude/pr-7", git_out(out["worktree"], "rev-parse", "--abbrev-ref", "HEAD"))


def git_out(cwd, *a):
    import subprocess
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True).stdout.strip()



class ReviewBriefTest(unittest.TestCase):
    """Owner item 770: a review reads the diff and its direct callers, runs no full suite, and Grok's runs no hooks."""
    PR = {"number": 7, "title": "t", "url": "u", "base_sha": "a" * 40, "headRefOid": "b" * 40}

    def test_the_brief_keeps_to_the_diff_and_its_callers_and_leaves_the_suite_to_ci(self):
        from nightdesk import review
        p = review.prompt_for(self.PR, "grok", None, "/x/nd")
        self.assertIn("direct callers of each function it changes; do not tour the rest", p)
        self.assertIn("Do not run the project's full test suite: its CI runs it", p)
        self.assertIn("/x/nd report --tests", p)                          # touched tests, still recorded
        self.assertIn("skip any session-close or tracker routine", p)
        self.assertNotIn("full test suite", review.prompt_for(self.PR, "claude", None, "/x/nd", code_review=True))

    def test_a_read_only_grok_run_turns_off_claude_codes_hooks_only(self):
        import tempfile
        from types import SimpleNamespace
        from nightdesk import grok_runner
        import os
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ):
            os.environ.pop("GROK_CLAUDE_HOOKS_ENABLED", None)             # whatever the test process itself has
            a = SimpleNamespace(data=d, session_id="0" * 8 + "-0000-4000-8000-" + "0" * 12, cwd=d, name="R", read_only=True)
            self.assertEqual(grok_runner.Runner(a).env()["GROK_CLAUDE_HOOKS_ENABLED"], "false")
            a.read_only = False
            self.assertNotIn("GROK_CLAUDE_HOOKS_ENABLED", grok_runner.Runner(a).env())
