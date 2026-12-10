import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from nightdesk import ids, inbox, paths
from tests.util import TempCase

HOOKS = paths.REPO / "hooks"


class HookTest(TempCase):
    def run_hook(self, stdin: str, script="nightdesk_hook.py", env=None):
        e = {k: v for k, v in os.environ.items()            # tests may themselves run inside a Nightdesk session
             if k not in ("NIGHTDESK_LAUNCH_TOKEN", "NIGHTDESK_SESSION_NAME", "TMUX", "TMUX_PANE", "CLAUDE_PID")}
        e.update(env or {})
        return subprocess.run([sys.executable, "-I", str(HOOKS / script)], input=stdin, text=True,
                              capture_output=True, env=e, timeout=10)

    def test_event_file_is_written_and_drained(self):
        payload = {"session_id": "abc", "hook_event_name": "SessionStart", "source": "startup",
                   "cwd": "/work/demo", "transcript_path": "/x/abc.jsonl"}
        p = self.run_hook(json.dumps(payload), env={"CLAUDE_PID": str(os.getpid())})
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        files = list((self.data / "inbox").glob("*.json"))
        self.assertEqual(len(files), 1)
        ev = json.loads(files[0].read_text())
        self.assertEqual(ev["session_id"], ids.session_id("claude", "abc"))
        self.assertEqual(ev["source"], "startup")
        self.assertEqual(ev["agent_pid"], os.getpid())
        self.assertIsInstance(ev["agent_proc_start"], int)
        self.assertEqual(inbox.drain(self.db, self.data), {"applied": 1, "duplicates": 0, "bad": 0})
        self.assertEqual(self.db.query("SELECT status, cwd FROM sessions")[0][:], ("live", "/work/demo"))
        self.assertEqual(list((self.data / "inbox").glob("*")), [])

    def test_garbage_never_breaks_the_session(self):
        for stdin in ("", "not json", "[1,2]", "{}", '{"session_id": "x"}'):
            p = self.run_hook(stdin)
            self.assertEqual((p.returncode, p.stdout), (0, ""), stdin)
        self.assertEqual(list((self.data / "inbox").glob("*.json")), [])

    def test_missing_data_folder_is_silent(self):
        p = self.run_hook(json.dumps({"session_id": "a", "hook_event_name": "Stop"}),
                          env={"NIGHTDESK_DATA": str(self.tmp / "nowhere")})
        self.assertEqual((p.returncode, p.stdout), (0, ""))

    def test_unknown_values_are_null_not_missing(self):
        self.run_hook(json.dumps({"session_id": "abc", "hook_event_name": "Stop"}))
        ev = json.loads(next((self.data / "inbox").glob("*.json")).read_text())
        for key in ("transcript_path", "cwd", "source", "launch_token", "session_name", "tmux_target"):
            self.assertIn(key, ev)
            self.assertIsNone(ev[key])

    def test_bad_event_file_is_set_aside(self):
        (self.data / "inbox" / "junk.json").write_text("{nope")
        self.assertEqual(inbox.drain(self.db, self.data)["bad"], 1)
        self.assertEqual(len(list((self.data / "processed").glob("*/bad/junk.json"))), 1)

    def test_hooks_use_only_the_standard_library_and_match_the_package(self):
        for script in ("nightdesk_hook.py", "nightdesk_statusline.py"):
            src = (HOOKS / script).read_text()
            self.assertNotIn("nightdesk import", src)
            self.assertNotIn("import nightdesk", src)
        self.assertIn(str(ids.NIGHTDESK_NS), (HOOKS / "nightdesk_hook.py").read_text())
        out = subprocess.run(
            [sys.executable, "-I", "-c",
             "import runpy,sys; m=runpy.run_path(sys.argv[1]); print(m['data_dir']())",
             str(HOOKS / "nightdesk_hook.py")],
            capture_output=True, text=True, env={"HOME": "/home/x", "XDG_DATA_HOME": "/d"})
        self.assertEqual(out.stdout.strip(), "/d/nightdesk")
        self.assertEqual(str(paths.data_dir()), str(self.data))

    def test_statusline_records_a_reading(self):
        d = {"session_id": "abc", "model": {"display_name": "Test"},
             "context_window": {"used_percentage": 41.6},
             "rate_limits": {"five_hour": {"used_percentage": 12, "resets_at": 1}}}
        p = self.run_hook(json.dumps(d), script="nightdesk_statusline.py")
        self.assertEqual(p.stdout.strip(), "Test · ctx 42% · 5h 12%")
        reading = json.loads((self.data / "status" / "abc.json").read_text())
        self.assertEqual(reading["rate_limits"]["five_hour"]["used_percentage"], 12)
        p = self.run_hook("garbage", script="nightdesk_statusline.py")
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "claude"))


if __name__ == "__main__":
    unittest.main()
