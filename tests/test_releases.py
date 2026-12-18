"""Unreleased work: the working branch ahead of the release branch, read from local git."""
import json
import subprocess
import time

from nightdesk import releases
from tests.util import TempCase


class ReleasesTest(TempCase):
    def git(self, *a):
        subprocess.run(["git", "-C", str(self.repo), *a], check=True, capture_output=True,
                       env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
                            "GIT_COMMITTER_EMAIL": "t@example.com", "PATH": "/usr/bin:/bin", "HOME": str(self.tmp)})

    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "site"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.repo / "govkit.json").write_text(json.dumps({"branches": {"working": "dev", "release": "main"}}))
        self.git("add", ".")
        self.git("commit", "-q", "-m", "start")
        self.git("checkout", "-q", "-b", "dev")

    def commit(self, msg, name="f.py"):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(msg + str(time.time()))
        self.git("add", ".")
        self.git("commit", "-q", "-m", msg)

    def test_counts_what_the_release_branch_lacks(self):
        self.assertIsNone(releases.check(self.repo))                              # level: nothing waiting
        self.commit("first")
        self.commit("second")
        r = releases.check(self.repo)
        self.assertEqual((r["count"], r["working"], r["release"], r["latest"][0]), (2, "dev", "main", "second"))
        self.assertIsNone(r["unpushed"])                                          # no origin: unknown, not 0
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "dev", "-m", "release")
        self.git("checkout", "-q", "dev")
        self.assertIsNone(releases.check(self.repo))                              # released
        self.git("merge", "-q", "--no-ff", "main", "-m", "sync main into dev")    # a sync merge is not work
        self.assertIsNone(releases.check(self.repo))

    def test_no_branches_named_or_no_release_branch_means_not_shown(self):
        (self.repo / "govkit.json").write_text("{}")
        self.commit("x")
        self.assertIsNone(releases.check(self.repo))
        (self.repo / "govkit.json").write_text(json.dumps({"branches": {"working": "dev", "release": "nope"}}))
        self.assertIsNone(releases.check(self.repo))

    def test_docs_only_work_is_quiet_and_code_is_counted_alone(self):
        self.commit("hub notes", "docs/PROJECT-HUB.md")
        self.commit("ignore drafts", ".gitignore")
        self.commit("logo source", "assets/logo.afdesign")
        r = releases.check(self.repo)
        self.assertEqual((r["kind"], r["count"], r["code"], r["docs"]), ("docs", 3, 0, 3))
        self.assertIsNone(r["code_oldest_at"])
        self.commit("the fix", "app/main.py")
        self.commit("runbook", "CLAUDE.md")
        r = releases.check(self.repo)
        self.assertEqual((r["kind"], r["count"], r["code"], r["docs"]), ("code", 5, 1, 4))
        self.assertEqual(r["code_latest"], ["the fix"])
        self.assertGreaterEqual(r["code_oldest_at"], r["oldest_at"])

    def test_a_commit_touching_code_and_docs_is_code(self):
        (self.repo / "docs").mkdir()
        (self.repo / "docs" / "a.md").write_text("a")
        (self.repo / "run.sh").write_text("echo")
        self.git("add", ".")
        self.git("commit", "-q", "-m", "both")
        self.assertEqual(releases.check(self.repo)["kind"], "code")

    def test_which_paths_are_docs(self):
        for p in ("docs/x.py", "README.md", "notes.txt", ".gitignore", "sub/.gitignore", ".claude/skills/a/SKILL.md",
                  "assets/logo.afdesign", "LICENSE"):
            self.assertTrue(releases.is_docs(p), p)
        for p in ("app.py", "eas.json", "assets/logo.svg", "scripts/build.mts", "Dockerfile", "web/docs.js"):
            self.assertFalse(releases.is_docs(p), p)


class DocsOnlyNotOnTheBoardTest(ReleasesTest):
    """Docs-only work waiting is shown on the project's card, never on the whiteboard or in nd board show."""
    def card_git(self):
        from nightdesk import cards
        return cards._git_facts(self.repo)

    def board_show(self, rows):
        import contextlib
        import io
        from unittest import mock
        from nightdesk import cli
        out = io.StringIO()
        with mock.patch.object(releases, "pending", lambda db: rows), mock.patch.object(cli, "_me", lambda: "owner"), \
                contextlib.redirect_stdout(out):
            cli.main(["board", "show"])
        return out.getvalue()

    def test_the_card_says_docs_only_or_splits_the_count(self):
        self.commit("hub notes", "docs/PROJECT-HUB.md")
        g = self.card_git()
        self.assertEqual((g["unreleased"], g["unreleased_code"], g["unreleased_docs"]), (1, 0, 1))
        from nightdesk import cards
        self.assertIn("1 unreleased commit(s), docs only", "\n".join(cards.lines({
            "project": "site", "cwd": str(self.repo), "exists": True, "workspace": None, "note": "", "suggested": None,
            "about": {}, "repo": None, "git": g, "sessions": 0, "live": 0, "started": None, "last_worked": None,
            "files": []})))
        self.commit("parser", "src/parse.py")
        g = self.card_git()
        self.assertEqual((g["unreleased"], g["unreleased_code"], g["unreleased_docs"]), (2, 1, 1))

    def test_board_show_lists_code_and_hides_the_section_without_it(self):
        docs = {"project": "Wikiwise", "kind": "docs", "code": 0, "docs": 2}
        code = {"project": "Site", "kind": "code", "code": 3, "docs": 1, "working": "dev", "release": "main",
                "code_oldest_at": time.time() - 86400, "oldest_at": None}
        out = self.board_show([code, docs])
        self.assertIn("## Not released yet (1)", out)
        self.assertIn("Site: 3 code change(s) on dev, not in main", out)
        self.assertNotIn("Wikiwise", out)
        self.assertNotIn("only docs", out)
        self.assertNotIn("Not released yet", self.board_show([docs]))

    def test_the_page_draws_code_only_and_no_section_without_it(self):
        from nightdesk.paths import REPO
        js = (REPO / "web" / "static" / "app.js").read_text()
        part = js[js.index("Work finished in a project but not released"):js.index("// Done: every project")]
        self.assertIn("if (v.day === v.today && codeRel.length)", part)
        self.assertNotIn("docsRel", part)
        self.assertNotIn("only docs changes waiting", part)
