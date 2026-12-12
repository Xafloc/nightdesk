"""Claude Code updates once a night; sessions behind are moved without losing their conversation."""
import time
from types import SimpleNamespace
from unittest import mock

from nightdesk import clock, control, ledger, mail, updates
from nightdesk.ids import session_id
from tests.util import TempCase


def iso(t):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class FakeAdapter:
    name = "claude"

    def __init__(self, live):
        self._live = live

    def live(self):
        return self._live

    def executable(self):
        return "/home/x/.local/bin/claude"


class UpdatesTest(TempCase):
    def test_reads_what_claude_update_says(self):
        self.assertEqual(updates.parse("Current version: 2.1.345\nClaude Code is up to date (2.1.345)\n"), ("Up to date (2.1.345).", None))
        self.assertEqual(updates.parse("Successfully updated from 2.1.345 to version 2.1.350"), ("Updated 2.1.345 → 2.1.350.", "2.1.350"))
        self.assertEqual(updates.parse("\x1b[31mError: permission denied\x1b[0m")[0], "Error: permission denied")

    def test_the_routine_follows_the_switch_and_sessions_get_no_updater_of_their_own(self):
        self.assertEqual(updates.session_env(self.db), {})
        updates.ensure_job(self.db)
        self.assertIsNone(updates.job(self.db))                                  # off: no routine
        clock.update_settings(self.db, {"updates": "1", "updates_at": "03:15"})
        updates.ensure_job(self.db)
        j = updates.job(self.db)
        self.assertEqual((j["enabled"], j["at_time"], j["kind"]), (1, "03:15", "command"))
        self.assertEqual(updates.session_env(self.db), {"DISABLE_AUTOUPDATER": "1"})
        clock.update_settings(self.db, {"updates": "0"})
        updates.ensure_job(self.db)
        self.assertEqual(updates.job(self.db)["enabled"], 0)                     # paused, not deleted
        with self.assertRaises(control.Refused):
            clock.update_settings(self.db, {"updates_at": "late"})

    def test_a_running_update_is_not_reaped_as_a_lost_command(self):
        clock.update_settings(self.db, {"updates": "1"})
        updates.ensure_job(self.db)
        rid = clock._start_run(self.db, updates.job(self.db)["id"])
        updates._running.add(rid)
        try:
            clock.reap_commands(self.db)
            updates.reap(self.db)
            self.assertEqual(self.db.query("SELECT status FROM job_runs WHERE id=?", (rid,))[0][0], "running")
        finally:
            updates._running.discard(rid)
        updates.reap(self.db)
        self.assertEqual(self.db.query("SELECT status FROM job_runs WHERE id=?", (rid,))[0][0], "failed")

    def test_versions_from_the_process_and_the_install(self):
        with mock.patch.object(updates.procs, "exe", return_value="/home/x/.local/share/claude/versions/2.1.340"):
            self.assertEqual(updates.running_version(1), "2.1.340")
        with mock.patch.object(updates.procs, "exe", return_value="/usr/bin/node"):
            self.assertIsNone(updates.running_version(1))                       # not a native install: unknown
        with mock.patch("os.path.realpath", return_value="/home/x/.local/share/claude/versions/2.1.345"):
            self.assertEqual(updates.installed_version(FakeAdapter({})), "2.1.345")
        self.assertLess(updates._key("2.1.99"), updates._key("2.1.340"))


class MoveTest(TempCase):
    def setUp(self):
        super().setUp()
        old = time.time() - 3600
        self.ids = {}
        with self.db as conn:
            for asid, name in (("a-1", "Ready"), ("b-2", "Busy"), ("c-3", "Asking"), ("d-4", "Current")):
                sid, _ = ledger.ensure_session(conn, "claude", asid, name=name, name_source="user", turns=1)
                conn.execute("UPDATE sessions SET status='live', activity=?, activity_at=? WHERE session_id=?",
                             ("working" if name == "Busy" else "idle", iso(old), sid))
                self.ids[name] = sid
            conn.execute("INSERT INTO prompts(session_id, text, options, hash, first_seen, notified) VALUES (?,?,?,?,?,1)",
                         (self.ids["Asking"], "Allow?", "[]", "h", old))
        live = {a: SimpleNamespace(pid=n) for n, a in enumerate(("a-1", "b-2", "c-3", "d-4"), 100)}
        self.adapter = FakeAdapter(live)
        versions = {100: "2.1.340", 101: "2.1.340", 102: "2.1.340", 103: "2.1.345"}
        self.tmux = mock.MagicMock(); self.tmux.capture.return_value = "● Done.\n❯ \n  Opus · ctx 20%"
        for p in (mock.patch.object(updates, "running_version", side_effect=lambda pid: versions[pid]),
                  mock.patch.object(updates, "installed_version", return_value="2.1.345"),
                  mock.patch.object(control, "prove", return_value=({}, SimpleNamespace(pane_id="%1")))):
            p.start(); self.addCleanup(p.stop)

    def test_only_safe_sessions_behind_are_moved(self):
        self.assertEqual(sorted(s["session_id"] for s in updates.stale(self.db, self.adapter)),
                         sorted(self.ids[n] for n in ("Ready", "Busy", "Asking")))
        with mock.patch.object(control, "end") as end, mock.patch.object(control, "resume") as resume:
            out = updates.move_stale(self.db, self.data, self.tmux, {"claude": self.adapter}, None)
        self.assertEqual(out["moved"], ["Ready"])
        end.assert_called_once(); resume.assert_called_once()                    # ended, then its conversation resumed
        why = {w["name"]: w["why"] for w in out["waiting"]}
        self.assertEqual(why, {"Busy": "busy", "Asking": "a question is on its screen"})

    def test_a_background_command_mail_or_recent_use_keeps_it_where_it_is(self):
        sid, now = self.ids["Ready"], time.time()
        self.tmux.capture.return_value = "● Started the sign-in.\n❯ \n  ⏵⏵ auto mode on · 1 shell · ↓ to manage"
        self.assertEqual(updates.why_not(self.db, self.tmux, self.adapter, sid, now), "a background command is running")
        self.tmux.capture.return_value = "❯ "
        mail.send(self.db, sid, "hello")
        self.assertEqual(updates.why_not(self.db, self.tmux, self.adapter, sid, now), "mail is waiting for it")
        with self.db as conn:
            conn.execute("UPDATE messages SET state='cancelled'")
            conn.execute("UPDATE sessions SET activity_at=? WHERE session_id=?", (iso(now - 60), sid))
        self.assertEqual(updates.why_not(self.db, self.tmux, self.adapter, sid, now), "in use recently")

    def test_the_nights_moves_are_one_done_line(self):
        from nightdesk import board
        clock.update_settings(self.db, {"updates": "1", "updates_at": "04:30"})
        from datetime import datetime
        night = datetime.now().replace(hour=5, minute=0).timestamp()
        with self.db as conn:                                                    # idle since well before that night
            conn.execute("UPDATE sessions SET activity_at=?", (iso(night - 7200),))
        with mock.patch.object(control, "end"), mock.patch.object(control, "resume"):
            out = updates.tick(self.db, self.data, self.tmux, {"claude": self.adapter}, None, night)
        self.assertEqual(out["moved"], ["Ready"])
        self.assertEqual(board.view(self.db)["done"], [])                       # others still waiting: not yet
        day = datetime.now().replace(hour=14, minute=0).timestamp()
        updates.tick(self.db, self.data, self.tmux, {"claude": self.adapter}, None, day)   # the window closed
        done = [i["summary"] for i in board.view(self.db)["done"]]
        self.assertEqual(len(done), 1)
        self.assertIn("moved Ready to 2.1.345, conversations kept", done[0])
        self.assertIn("still on the old one: Busy (busy)", done[0])
        updates.tick(self.db, self.data, self.tmux, {"claude": self.adapter}, None, day + 60)
        self.assertEqual(len(board.view(self.db)["done"]), 1)                   # once

    def test_moves_only_in_the_night_window(self):
        clock.update_settings(self.db, {"updates": "1", "updates_at": "04:30"})
        from datetime import datetime
        day = datetime.now().replace(hour=14, minute=0).timestamp()
        night = datetime.now().replace(hour=5, minute=10).timestamp()
        self.assertFalse(updates.in_window(self.db, day))
        self.assertTrue(updates.in_window(self.db, night))
