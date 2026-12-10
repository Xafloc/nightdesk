import unittest

from nightdesk import ids, ledger, liveness
from tests.util import TempCase, event


class FakeAdapter:
    name = "claude"

    def __init__(self):
        self.sessions = {}

    def live(self):
        return self.sessions


class Info:
    def __init__(self, pid, start, activity="idle", name=None, cwd="/work/demo"):
        self.pid, self.proc_start, self.activity, self.name, self.cwd = pid, start, activity, name, cwd


class LedgerTest(TempCase):
    def apply(self, *events):
        with self.db as conn:
            return [ledger.apply_event(conn, e) for e in events]

    def poll(self, adapter=None, alive_pids=()):
        return liveness.poll(self.db, {"claude": adapter or FakeAdapter()},
                             alive=lambda pid, start, boot: (pid, start) in alive_pids,
                             boot_id=lambda: "boot-a")

    def test_start_prompt_stop_end(self):
        sid = ids.session_id("claude", "s1")
        self.apply(event("SessionStart", source="startup"))
        self.assertEqual(self.status(sid), "live")
        self.apply(event("UserPromptSubmit", ts="2026-01-01T00:00:01.000Z"))
        self.assertEqual(self.db.query("SELECT activity FROM sessions")[0][0], "working")
        self.apply(event("Stop", ts="2026-01-01T00:00:02.000Z"))
        self.assertEqual(self.db.query("SELECT activity FROM sessions")[0][0], "idle")
        self.apply(event("SessionEnd", ts="2026-01-01T00:00:03.000Z", source="prompt_input_exit"))
        row = self.db.query("SELECT status, end_reason, activity FROM sessions")[0]
        self.assertEqual(tuple(row), ("ended", "prompt_input_exit", None))
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM runs WHERE ended_at IS NULL")[0][0], 0)

    def test_duplicate_event_changes_nothing(self):
        e = event("SessionStart")
        self.assertEqual(self.apply(e, e), [True, False])
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM events")[0][0], 1)

    def test_stop_before_start_creates_a_live_row(self):
        self.apply(event("Stop"))
        self.assertEqual(self.status(ids.session_id("claude", "s1")), "live")

    def test_resume_on_same_id_opens_a_second_run(self):
        sid = ids.session_id("claude", "s1")
        self.apply(event("SessionStart"), event("SessionEnd", ts="2026-01-01T00:01:00.000Z"))
        self.apply(event("SessionStart", ts="2026-01-01T00:02:00.000Z", pid=200, start=9, source="resume"))
        self.assertEqual(self.status(sid), "live")
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM runs WHERE session_id=?", (sid,))[0][0], 2)

    def test_clear_ends_the_old_id_in_the_same_process(self):
        old, new = ids.session_id("claude", "s1"), ids.session_id("claude", "s2")
        self.apply(event("SessionStart"))
        self.apply(event("SessionStart", asid="s2", ts="2026-01-01T00:05:00.000Z", source="clear"))
        self.assertEqual(self.status(old), "ended")
        self.assertEqual(self.status(new), "live")

    def test_crash_becomes_lost(self):
        sid = ids.session_id("claude", "s1")
        self.apply(event("SessionStart"))
        self.poll(alive_pids={(100, 5)})
        self.assertEqual(self.status(sid), "live")
        self.poll(alive_pids=set())
        self.assertEqual(self.status(sid), "lost")

    def test_recycled_pid_is_not_the_session(self):
        sid = ids.session_id("claude", "s1")
        self.apply(event("SessionStart"))
        self.poll(alive_pids={(100, 777)})       # same pid, different start time
        self.assertEqual(self.status(sid), "lost")

    def test_event_after_lost_revives_but_not_after_killed(self):
        sid = ids.session_id("claude", "s1")
        self.apply(event("SessionStart"))
        self.poll()
        self.assertEqual(self.status(sid), "lost")
        self.apply(event("Stop", ts="2099-01-01T00:00:00.000Z"))
        self.assertEqual(self.status(sid), "live")
        with self.db as conn:
            ledger.set_ended(conn, sid, "killed", "end button", "2099-01-02T00:00:00.000Z")
        self.apply(event("Stop", ts="2099-01-03T00:00:00.000Z"))
        self.assertEqual(self.status(sid), "killed")

    def test_witness_discovers_and_revives(self):
        a = FakeAdapter()
        a.sessions = {"w1": Info(300, 11, "working", name="demo")}
        self.poll(a, alive_pids={(300, 11)})
        row = self.db.query("SELECT status, activity, name FROM sessions")[0]
        self.assertEqual(tuple(row), ("live", "working", "demo"))
        a.sessions = {}
        self.poll(a)
        self.assertEqual(self.db.query("SELECT status FROM sessions")[0][0], "lost")
        a.sessions = {"w1": Info(301, 12)}
        self.poll(a, alive_pids={(301, 12)})
        self.assertEqual(self.db.query("SELECT status FROM sessions")[0][0], "live")

    def test_witness_does_not_revive_a_killed_session_with_the_same_process(self):
        sid = ids.session_id("claude", "s1")
        self.apply(event("SessionStart"))
        with self.db as conn:
            ledger.set_ended(conn, sid, "killed", "end button", "2026-01-01T01:00:00.000Z")
        a = FakeAdapter()
        a.sessions = {"s1": Info(100, 5)}        # still dying
        self.poll(a, alive_pids={(100, 5)})
        self.assertEqual(self.status(sid), "killed")

    def test_null_never_overwrites_a_value(self):
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "s1", cwd="/a", model="m1")
            ledger.ensure_session(conn, "claude", "s1", cwd=None, model=None)
            ledger.ensure_session(conn, "claude", "s1", cwd="/b")
        self.assertEqual(tuple(self.db.query("SELECT cwd, model FROM sessions")[0]), ("/a", "m1"))


if __name__ == "__main__":
    unittest.main()
