"""The macOS jobs run nightly on dev and by hand, not on every pull request (owner, item 470)."""
import importlib.util
import contextlib
import io
import re
import subprocess
import sys
import unittest
from unittest import mock
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("mac_gate", REPO / "scripts/mac_gate.py")
mac_gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mac_gate)

RUN = {"conclusion": "success", "headSha": "a1b2c3d4e5", "url": "https://example.test/run/1"}


class WorkflowsTest(unittest.TestCase):
    """Read as text: the project has no YAML parser, and a test is no reason to add one."""

    def read(self, name):
        return (REPO / ".github/workflows" / name).read_text()

    def test_pull_requests_run_linux_only(self):
        wf = self.read("test.yml")
        self.assertNotIn("macos-latest", wf)
        self.assertNotIn("runner.os", wf)
        self.assertNotIn("smoke-macos", wf)
        self.assertIn("    runs-on: ubuntu-latest\n", wf)
        self.assertIn('python: ["3.11", "3.13"]', wf)

    def test_the_mac_jobs_run_nightly_on_dev_and_by_hand(self):
        wf = self.read("mac.yml")
        on = wf.split("\non:\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn('cron: "0 8 * * *"', on)
        self.assertIn("workflow_dispatch:", on)
        self.assertNotIn("pull_request", on)
        self.assertNotIn("push", on)
        jobs = wf.split("\njobs:\n", 1)[1]
        self.assertEqual(re.findall(r"^  ([a-z-]+):$", jobs, re.M), ["nightly", "test", "smoke-macos"])
        # The schedule only starts a run on dev, so each test run is recorded against the dev commit it tested.
        nightly = jobs.split("\n  test:", 1)[0]
        self.assertIn("if: github.event_name == 'schedule'", nightly)
        self.assertIn("actions: write", nightly)
        self.assertIn('gh workflow run mac.yml --ref dev -R "$GITHUB_REPOSITORY"', nightly)
        self.assertIn('python3 scripts/mac_retry.py "$id" --repo "$GITHUB_REPOSITORY"', nightly)
        self.assertIn("contents: read", nightly)
        self.assertIn("timeout-minutes: 240", nightly)
        self.assertNotIn("macos-latest", nightly)
        rest = jobs.split("\n  test:", 1)[1]
        self.assertEqual(rest.count("if: github.event_name == 'workflow_dispatch'"), 2)
        self.assertEqual(rest.count("runs-on: macos-latest"), 2)
        self.assertIn('python: ["3.11", "3.13"]', rest)


class GateTest(unittest.TestCase):
    def test_a_passing_run_with_nothing_after_it_qualifies(self):
        ok, why = mac_gate.verdict(RUN, [])
        self.assertTrue(ok)
        self.assertIn("a1b2c3d", why)

    def test_docs_after_the_tested_commit_do_not_count(self):
        ok, why = mac_gate.verdict(RUN, ["CHANGELOG.md", "docs/PROJECT-HUB.md", "WORKLOG.md"])
        self.assertTrue(ok)
        self.assertIn("docs changed since", why)

    def test_code_after_the_tested_commit_is_named(self):
        ok, why = mac_gate.verdict(RUN, ["README.md", "install.sh", "web/static/app.css"])
        self.assertFalse(ok)
        self.assertIn("install.sh, web/static/app.css", why)
        self.assertNotIn("README.md", why)

    def test_a_failed_or_missing_run_does_not_qualify(self):
        self.assertFalse(mac_gate.verdict(dict(RUN, conclusion="failure"), [])[0])
        self.assertFalse(mac_gate.verdict(dict(RUN, conclusion="cancelled"), [])[0])
        ok, why = mac_gate.verdict(None, [])
        self.assertFalse(ok)
        self.assertIn("gh workflow run mac.yml", why)

    def test_github_unreadable_is_unknown_never_a_pass(self):
        err = subprocess.CalledProcessError(1, ["gh"], stderr="HTTP 404: workflow mac.yml not found\n")
        out = io.StringIO()
        with mock.patch.object(mac_gate, "latest_run", side_effect=err), mock.patch.object(sys, "argv", ["mac_gate"]), \
                contextlib.redirect_stdout(out):
            self.assertEqual(mac_gate.main(), 2)
        self.assertIn("unknown", out.getvalue())
        self.assertIn("HTTP 404", out.getvalue())


spec2 = importlib.util.spec_from_file_location("mac_retry", REPO / "scripts/mac_retry.py")
mac_retry = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(mac_retry)

OK = {"name": "test (3.11)", "conclusion": "success", "steps": [{}] * 11}
NO_MAC = {"name": "smoke-macos", "conclusion": "cancelled", "steps": []}
SKIP = {"name": "nightly", "conclusion": "skipped", "steps": []}


class RetryTest(unittest.TestCase):
    """Only a job GitHub never gave a Mac is retried, and only a few times."""

    def test_a_passed_run_passes(self):
        self.assertEqual(mac_retry.decide("success", [OK, SKIP], 0)[0], "pass")

    def test_a_job_that_never_got_a_mac_is_retried(self):
        verdict, why = mac_retry.decide("failure", [OK, NO_MAC, SKIP], 0)
        self.assertEqual(verdict, "retry")
        self.assertIn("smoke-macos", why)

    def test_retries_stop(self):
        self.assertEqual(mac_retry.decide("failure", [OK, NO_MAC], mac_retry.RETRIES - 1)[0], "retry")
        verdict, why = mac_retry.decide("failure", [OK, NO_MAC], mac_retry.RETRIES)
        self.assertEqual(verdict, "fail")
        self.assertIn("still no Mac", why)

    def test_a_real_failure_is_never_retried(self):
        failed = {"name": "test (3.13)", "conclusion": "failure", "steps": [{}] * 8}
        self.assertEqual(mac_retry.decide("failure", [failed, NO_MAC], 0), ("fail", "failed: test (3.13)"))
        # cancelled after it started (someone pressed cancel, or a timeout): not a missing Mac
        started = {"name": "smoke-macos", "conclusion": "cancelled", "steps": [{}] * 3}
        self.assertEqual(mac_retry.decide("cancelled", [OK, started], 0)[0], "fail")


if __name__ == "__main__":
    unittest.main()
