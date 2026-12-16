"""A session asking for /login: restarted with the token when safe, or one host-screen line for the owner."""
import os
import time
from types import SimpleNamespace
from unittest import mock

from nightdesk import board, claude_token, control, ledger, logins, tmuxctl
from tests.util import TempCase

ERROR = "● Working on it.\n  ⎿  Invalid API key · Please run /login\n\n❯ \n  Opus · ctx 20%"
CALM = "● Done.\n❯ \n  Opus · ctx 20%"
TOKEN = "made-up-test-value-for-a-token-0000000000"


def iso(t):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class DetectTest(TempCase):
    def test_the_real_error_lines_match(self):
        for line in ("  ⎿  Invalid API key · Please run /login",
                     '  ⎿  API Error: 401 {"type":"error","error":{"type":"authentication_error"}} · Please run /login',
                     "Login reached its time limit · Please run /login",
                     "OAuth token has expired · Please run /login"):
            self.assertTrue(logins.shows_login("● Hi\n" + line + "\n❯ "), line)

    def test_a_session_talking_about_login_does_not(self):
        for prose in ('  With the token, a session only shows "Please run /login" if it started before the token.',
                      '● I recommend YES on how Nightdesk handles "Please run /login".', "Please run /login"):
            self.assertFalse(logins.shows_login(prose + "\n❯ "), prose)

    def test_an_old_error_scrolled_up_is_not_the_state(self):
        screen = "  ⎿  Invalid API key · Please run /login\n" + "\n".join(f"line {i}" for i in range(20)) + "\n❯ "
        self.assertFalse(logins.shows_login(screen))


class FallbackTest(TempCase):
    def setUp(self):
        super().setUp()
        now = time.time()
        with self.db as conn:
            self.a, _ = ledger.ensure_session(conn, "claude", "conv-a", cwd=str(self.tmp), name="Orchard", name_source="user", turns=1)
            self.b, _ = ledger.ensure_session(conn, "claude", "conv-b", cwd=str(self.tmp), name="Pears", name_source="user", turns=1)
            conn.execute("UPDATE sessions SET status='live', activity='idle', activity_at=?", (iso(now - 300),))
        self.adapter = SimpleNamespace(name="claude")
        self.tmux = mock.MagicMock()
        self.tmux.capture.side_effect = lambda pane, n=40: self.screens[pane]
        self.tmux.capture_styled.return_value = "❯ "
        self.screens = {"%a": ERROR, "%b": CALM}
        self.started = {1: now - 3600, 2: now - 3600}          # both processes older than the token
        panes = {self.a: SimpleNamespace(pane_id="%a", pid=1), self.b: SimpleNamespace(pane_id="%b", pid=2)}
        for p in (mock.patch.object(control, "prove", side_effect=lambda db, t, ad, sid: ({}, panes[sid])),
                  mock.patch.object(logins.procs, "started_at", side_effect=lambda pid: self.started[pid])):
            p.start(); self.addCleanup(p.stop)
        self.file = self.config / "claude-token"

    def save_token(self, at=None):
        self.file.write_text(TOKEN)
        os.chmod(self.file, 0o600)
        if at:
            os.utime(self.file, (at, at))

    def tick(self):
        with mock.patch.object(control, "end") as end, mock.patch.object(control, "resume") as resume:
            out = logins.tick(self.db, self.data, self.tmux, {"claude": self.adapter}, None)
        return out, end, resume

    def test_a_session_started_before_the_token_is_restarted_once(self):
        self.save_token()
        out, end, resume = self.tick()
        self.assertEqual(out["restarted"], ["Orchard"])
        end.assert_called_once(); resume.assert_called_once()
        done = [i["summary"] for i in board.view(self.db)["done"]]
        self.assertTrue(any("Restarted Orchard with the Claude token" in d for d in done))
        out, end, _ = self.tick()                                   # still asking with this token: not again
        self.assertEqual(out["restarted"], [])
        end.assert_not_called()
        self.assertIsNotNone(out["alert"])                          # the token itself is the problem now

    def test_a_draft_or_a_dialog_keeps_it_and_the_owner_is_told_once(self):
        self.save_token()
        self.tmux.capture_styled.return_value = "❯ half a sentence I was typing"
        out, end, _ = self.tick()
        self.assertEqual(out["waiting"], [{"name": "Orchard", "why": "something is typed in its input box"}])
        end.assert_not_called()
        self.tick()
        notes = self.db.query("SELECT summary FROM items WHERE kind='note' AND summary LIKE 'Orchard asked for /login%'")
        self.assertEqual(len(notes), 1)

    def test_no_token_means_one_host_screen_line_that_closes_when_a_token_is_saved(self):
        out, end, _ = self.tick()
        end.assert_not_called()
        it = board.get(self.db, out["alert"])
        self.assertTrue(it["screen"])
        self.assertIn("there is no token file", it["summary"])
        self.assertIn("Orchard", it["summary"])
        self.assertEqual(self.tick()[0]["alert"], out["alert"])     # one line, not one per tick
        self.save_token()
        out2, end, _ = self.tick()
        self.assertEqual(out2["settled"], out["alert"])
        self.assertEqual(board.get(self.db, out["alert"])["state"], "done")
        self.assertEqual(out2["restarted"], ["Orchard"])            # and the stuck session gets the token

    def test_a_session_started_after_the_token_and_still_asking_means_the_token_was_refused(self):
        self.save_token(at=time.time() - 7200)                      # saved before the process started
        out, end, _ = self.tick()
        end.assert_not_called()
        self.assertIn("it was refused", board.get(self.db, out["alert"])["summary"])

    def test_a_session_on_the_stored_login_that_asks_falls_back_to_the_token(self):
        self.save_token(at=time.time() - 7200)                      # token older than the process
        with mock.patch.object(logins.procs, "env_has", return_value=False):   # started on the stored login
            out, end, resume = self.tick()
        self.assertEqual(out["restarted"], ["Orchard"])
        self.assertTrue(resume.call_args.kwargs.get("with_token"))   # forced onto the token
        with mock.patch.object(logins.procs, "env_has", return_value=True):    # back with the token, still asking
            out, end, _ = self.tick()
        end.assert_not_called()
        self.assertIn("it was refused", board.get(self.db, out["alert"])["summary"])

    def test_nothing_happens_when_no_session_asks(self):
        self.screens["%a"] = CALM
        self.save_token()
        out, end, _ = self.tick()
        self.assertEqual((out["restarted"], out["waiting"], out["alert"]), ([], [], None))
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM items")[0][0], 0)

    def test_the_clock_runs_it(self):
        from nightdesk import paths
        src = (paths.REPO / "nightdesk" / "clock.py").read_text()
        self.assertIn('("logins", lambda: _logins().tick(db, data, tmux, adapters, settings_, now))', src)
