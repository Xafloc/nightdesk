"""Claude Code's Remote Control box: closed with Esc by its exact shape, and never called a permission prompt."""
import time
from types import SimpleNamespace
from unittest import mock

from nightdesk import clock, control, ledger, prompts, standing
from tests.util import TempCase

RULE = "▔" * 60
BOX = "\n".join([
    "✻ Baked for 14s · done Tuesday 12:22 PM",
    "∷ Remote Control disconnected — Claude.ai login expired — run /login, then /remote-control",
    RULE,
    "  Remote Control",
    "  × Remote Control isn't connected.",
    "  Claude.ai login expired — run /login, then /remote-control",
    "    Disconnect this session   Can archive it now and stop a later --resume reconnecting it",
    "  ❯ Continue",
    "  ↑/↓ to navigate · enter to select · esc to close",
])
PERMISSION = "\n".join([
    "  Bash command", "    rm -rf build", "  Do you want to proceed?",
    "  ❯ 1. Yes", "    2. No, and tell Claude what to do differently", "  Esc to cancel",
])


class ShapeTest(TempCase):
    def test_the_box_and_nothing_else(self):
        self.assertTrue(standing.rc_dialog(BOX))
        self.assertTrue(standing.rc_dialog("older output\n" * 30 + BOX + "\n\n"))
        self.assertFalse(standing.rc_dialog(PERMISSION))
        self.assertFalse(standing.rc_dialog(BOX + "\n● Later output\n❯ "))              # answered: scrolled up
        self.assertFalse(standing.rc_dialog(BOX.replace("❯ Continue", "  Continue\n  ❯ Disconnect")))
        self.assertFalse(standing.rc_dialog(BOX.replace("Continue", "1. Yes")))
        self.assertFalse(standing.rc_dialog("● I saw \"Remote Control isn't connected\" earlier.\n❯ "))


class Info(SimpleNamespace):
    pass


class CloseTest(TempCase):
    def setUp(self):
        super().setUp()
        standing._rc_seen.clear()
        self.screen = {"%1": BOX}
        self.tmux = mock.MagicMock()
        self.tmux.pane_for_pid.side_effect = lambda pid: SimpleNamespace(pane_id=f"%{pid}", pid=pid)
        self.tmux.capture.side_effect = lambda pane, n=30: self.screen[pane]
        self.adapters = {"claude": SimpleNamespace(live=lambda: {"conv": Info(pid=1, remote_control=False, activity="waiting")})}

    def test_closed_with_esc_after_a_minute_on_screen_once(self):
        t = 1000.0
        self.assertEqual(standing.close_rc_dialogs(self.tmux, self.adapters, t), [])          # first seen
        self.tmux.send_key.assert_not_called()
        self.assertEqual(standing.close_rc_dialogs(self.tmux, self.adapters, t + 30), [])     # the owner may be reading
        self.assertEqual(standing.close_rc_dialogs(self.tmux, self.adapters, t + 61), ["conv"])
        self.tmux.send_key.assert_called_once_with("%1", "Escape")

    def test_never_any_other_screen(self):
        self.screen["%1"] = PERMISSION
        for t in (0, 100, 200):
            self.assertEqual(standing.close_rc_dialogs(self.tmux, self.adapters, t), [])
        self.tmux.send_key.assert_not_called()

    def test_a_box_that_went_away_starts_the_minute_again(self):
        standing.close_rc_dialogs(self.tmux, self.adapters, 0)
        self.screen["%1"] = "● Done.\n❯ "
        standing.close_rc_dialogs(self.tmux, self.adapters, 30)
        self.screen["%1"] = BOX
        self.assertEqual(standing.close_rc_dialogs(self.tmux, self.adapters, 70), [])
        self.tmux.send_key.assert_not_called()


class NoteTest(TempCase):
    def test_the_box_is_not_a_question(self):
        # It reads as waiting; read as a question it would be a Waiting on you line (board.view's in_window).
        self.assertIsNone(prompts.extract_any(BOX))
        self.assertIsNotNone(prompts.extract_any(PERMISSION))

    def test_the_clock_and_server_run_them(self):
        from nightdesk import paths
        self.assertIn("standing.remote_tick(db, tmux, adapters)", (paths.REPO / "nightdesk" / "server.py").read_text())
