"""Shared test helpers. Tests never touch real data: every test gets temp folders."""
import os
import tempfile
import unittest
import uuid
from pathlib import Path

from nightdesk.db import DB


class TempCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()   # macOS: /var is a link to /private/var
        self.data = self.tmp / "data"
        self.config = self.tmp / "config"
        for sub in ("inbox", "processed", "status", "logs", "backups"):
            (self.data / sub).mkdir(parents=True)
        self.config.mkdir()
        self._env = {k: os.environ.get(k) for k in ("NIGHTDESK_DATA", "NIGHTDESK_CONFIG", "CLAUDE_CONFIG_DIR",
                                                     "NIGHTDESK_AGENT", "NIGHTDESK_AGENT_SESSION_ID")}
        for k in ("NIGHTDESK_AGENT", "NIGHTDESK_AGENT_SESSION_ID"):    # a test run from inside a second agent's turn
            os.environ.pop(k, None)
        os.environ["NIGHTDESK_DATA"] = str(self.data)
        os.environ["NIGHTDESK_CONFIG"] = str(self.config)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.tmp / "claude")    # never the owner's real sign-in
        self.db = DB(self.data / "test.sqlite")

    def tearDown(self):
        self.db.close()
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def status(self, sid):
        return self.db.query("SELECT status FROM sessions WHERE session_id=?", (sid,))[0][0]


def event(name, asid="s1", ts="2026-01-01T00:00:00.000Z", pid=100, start=5, **extra):
    ev = {"v": 1, "event_id": str(uuid.uuid4()), "agent": "claude", "agent_session_id": asid,
          "event": name, "ts": ts, "agent_pid": pid, "agent_proc_start": start, "boot_id": "boot-a",
          "cwd": "/work/demo", "transcript_path": None, "source": None, "payload": {}}
    ev.update(extra)
    return ev
