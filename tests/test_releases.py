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

    def commit(self, msg):
        (self.repo / "f.txt").write_text(msg + str(time.time()))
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
