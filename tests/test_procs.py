"""Process facts on whatever system the tests run on (Linux here, macOS in CI)."""
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

from nightdesk import ids, paths, procs
from nightdesk.adapters import claude
from tests.util import TempCase


class RealProcesses(unittest.TestCase):
    def test_this_process(self):
        me = os.getpid()
        start = procs.proc_start(me)
        self.assertIsInstance(start, int)
        self.assertEqual(procs.proc_start(me), start)                 # the same every time
        self.assertTrue(procs.alive(me, start, procs.boot_id()))
        self.assertFalse(procs.alive(me, start + 1, procs.boot_id()))
        self.assertFalse(procs.alive(me, start, "another-boot"))

    def test_boot_id(self):
        b = procs.boot_id()
        self.assertTrue(b)
        self.assertEqual(procs.boot_id(), b)

    def test_executable(self):
        exe = procs.exe(os.getpid())
        if sys.platform == "darwin":
            # A framework Python runs Python.app/Contents/MacOS/Python, not the bin/ link.
            self.assertTrue(os.path.isfile(exe), exe)
            self.assertIn("python", os.path.basename(exe).lower())
        else:
            self.assertEqual(os.path.realpath(exe), os.path.realpath(sys.executable))

    def test_a_child_that_ends(self):
        p = subprocess.Popen(["sleep", "30"])
        try:
            start = procs.proc_start(p.pid)
            self.assertIsNotNone(start)
            self.assertNotEqual(start, procs.proc_start(os.getpid()))
        finally:
            p.kill()
            p.wait()
        self.assertIsNone(procs.proc_start(p.pid))
        self.assertFalse(procs.alive(p.pid, start, None))

    def test_no_such_process(self):
        self.assertIsNone(procs.proc_start(2 ** 22 + 12345))
        self.assertIsNone(procs.exe(2 ** 22 + 12345))

    @unittest.skipUnless(sys.platform == "darwin", "macOS only")
    def test_macos_start_is_the_epoch_in_microseconds(self):
        start = procs.proc_start(os.getpid())
        self.assertLess(abs(start / 1e6 - time.time()), 3600)       # began within the last hour


class HookAgrees(TempCase):
    """The hook keeps its own copy of the process facts; ledger rows mix both, so they must agree."""

    def test_hook_reads_what_procs_reads(self):
        e = {k: v for k, v in os.environ.items()
             if k not in ("NIGHTDESK_LAUNCH_TOKEN", "NIGHTDESK_SESSION_NAME", "TMUX", "TMUX_PANE")}
        e.update({"CLAUDE_PID": str(os.getpid()), "NIGHTDESK_DATA": str(self.data)})
        payload = {"session_id": "abc", "hook_event_name": "SessionStart", "source": "startup"}
        subprocess.run([sys.executable, "-I", str(paths.REPO / "hooks" / "nightdesk_hook.py")],
                       input=json.dumps(payload), text=True, capture_output=True, env=e, timeout=10)
        ev = json.loads(next((self.data / "inbox").glob("*.json")).read_text())
        self.assertEqual(ev["agent_proc_start"], procs.proc_start(os.getpid()))
        self.assertEqual(ev["boot_id"], procs.boot_id())


class SessionFileProof(unittest.TestCase):
    """Which process a ~/.claude/sessions/<pid>.json names, on each platform."""

    def test_linux_needs_the_same_start(self):
        with mock.patch.object(procs, "MACOS", False), mock.patch.object(procs, "proc_start", return_value=500):
            self.assertEqual(claude._proven_start(7, {"procStart": "500"}), 500)
            self.assertIsNone(claude._proven_start(7, {"procStart": "499"}))
            with self.assertRaises(KeyError):
                claude._proven_start(7, {})

    def test_macos_process_must_not_be_younger_than_the_session(self):
        started_ms = 1_800_000_000_000
        with mock.patch.object(procs, "MACOS", True):
            with mock.patch.object(procs, "proc_start", return_value=(started_ms - 300) * 1000):
                self.assertEqual(claude._proven_start(7, {"startedAt": started_ms}), (started_ms - 300) * 1000)
            with mock.patch.object(procs, "proc_start", return_value=(started_ms + 60_000) * 1000):
                self.assertIsNone(claude._proven_start(7, {"startedAt": started_ms}))   # a recycled pid
            with mock.patch.object(procs, "proc_start", return_value=1):
                self.assertIsNone(claude._proven_start(7, {}))                       # nothing to compare
                self.assertIsNone(claude._proven_start(7, {"startedAt": "soon"}))
                self.assertIsNone(claude._proven_start(7, {"startedAt": True}))
            with mock.patch.object(procs, "proc_start", return_value=None):
                self.assertIsNone(claude._proven_start(7, {"startedAt": started_ms}))  # gone

    def test_macos_procstart_as_ps_writes_it(self):
        text = "Sat Dec 12 22:42:30 2026"
        sec = claude._mac_lstart(text)
        self.assertEqual(time.strftime("%a %b %d %H:%M:%S %Y", time.localtime(sec)), text)
        self.assertEqual(claude._mac_lstart("Sat Dec  5 01:02:03 2026"),
                         int(time.mktime((2026, 12, 5, 1, 2, 3, 0, 0, -1))))       # space-padded day
        for bad in (None, 12, "", "yesterday"):
            self.assertIsNone(claude._mac_lstart(bad))
        with mock.patch.object(procs, "MACOS", True):
            with mock.patch.object(procs, "proc_start", return_value=sec * 1_000_000 + 407_376):
                self.assertEqual(claude._proven_start(7, {"procStart": text}), sec * 1_000_000 + 407_376)
            with mock.patch.object(procs, "proc_start", return_value=(sec + 1) * 1_000_000):
                # written start wins over startedAt: a second off is another process
                self.assertIsNone(claude._proven_start(7, {"procStart": text, "startedAt": (sec + 5) * 1000}))


if __name__ == "__main__":
    unittest.main()
