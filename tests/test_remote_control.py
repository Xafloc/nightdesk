"""Remote Control by kind of session: on for project sessions, off for short-lived workers (owner, via the chief)."""
import inspect
import unittest

from nightdesk import cli, clock, config, failover, review
from tests.util import TempCase


class RemoteControlSettingTest(TempCase):
    def test_defaults_project_on_workers_off(self):
        s = config.load(self.config)
        self.assertIs(s.remote_control, True)
        self.assertIs(s.remote_control_workers, False)

    def test_the_config_key_turns_workers_on(self):
        (self.config / "config.toml").write_text("[launch]\nremote_control = false\nremote_control_workers = true\n")
        s = config.load(self.config)
        self.assertIs(s.remote_control, False)
        self.assertIs(s.remote_control_workers, True)


def _cli_fn(name):
    """A cli command's own text (they are wrapped by `_refusal`, so getsource on the name gives the wrapper)."""
    src = inspect.getsource(cli)
    start = src.index(f"def {name}(")
    end = src.find("\ndef ", start + 1)
    return src[start:end]


class DeskRemoteControlTest(TempCase):
    def test_a_desk_gets_remote_control_only_when_the_setting_is_on_too(self):
        from nightdesk import standing
        row = {"remote_control": 1}
        self.assertIs(standing.remote_allowed(row), True)                  # default config: on
        (self.config / "config.toml").write_text("[launch]\nremote_control = false\n")
        self.assertIs(standing.remote_allowed(row), False)                 # the setting off wins over the column
        self.assertIs(standing.remote_allowed({"remote_control": 0}), False)

    def test_a_desk_made_while_the_setting_is_off_gets_it_once_the_setting_is_on(self):
        from nightdesk import agents, server
        self.assertNotIn("remote_control=settings.remote_control", inspect.getsource(agents.call))
        self.assertNotIn("remote_control=settings.remote_control", inspect.getsource(server))
        from nightdesk import standing
        row = {"remote_control": 1}                                        # the column's default, as new desks keep
        (self.config / "config.toml").write_text("[launch]\nremote_control = false\n")
        self.assertIs(standing.remote_allowed(row), False)
        (self.config / "config.toml").write_text("[launch]\nremote_control = true\n")
        self.assertIs(standing.remote_allowed(row), True)


class WorkerCallersTest(unittest.TestCase):
    """Every short-lived start passes worker=True; the page's New session, Up next, launch routines and the chief's
    own desk do not (they are project or standing sessions)."""

    def test_review_desks_night_tasks_handoffs_and_failovers_are_workers(self):
        self.assertIn("worker=True", inspect.getsource(review.start))
        self.assertIn("worker=True", inspect.getsource(clock._start_night))
        self.assertIn("worker=True", inspect.getsource(failover.start))
        self.assertIn("worker=True", _cli_fn("cmd_handoff"))

    def test_nd_launch_is_a_worker_only_when_a_session_starts_it(self):
        src = _cli_fn("cmd_launch")
        self.assertIn('worker=not (me == "owner" or args.for_owner)', src)


class LimitWordsTest(TempCase):
    def test_the_owner_reads_what_the_limits_stop_in_plain_groups(self):
        from nightdesk import clock, control, guard
        guard.record(self.db, "night", False, None, None, blocks=list(clock.NIGHT_BLOCK))
        self.assertEqual(guard.limit_groups(self.db, "night"),
                         ["pushing", "publishing and releases", "deploying and cloud tools", "remote hosts"])
        guard.record(self.db, "review", False, None, None, blocks=list(control.READ_ONLY_DISALLOWED))
        self.assertEqual(guard.limit_groups(self.db, "review"),
                         ["pushing", "publishing and releases", "editing files and commits"])
        guard.record(self.db, "odd", False, None, None, blocks=["Bash(make deploy *)"])
        self.assertEqual(guard.limit_groups(self.db, "odd"), ["other: Bash(make deploy *)"])
        self.assertEqual(guard.limit_groups(self.db, "none"), [])

    def test_force_push_rules_cover_the_flag_anywhere_and_a_plus_refspec(self):
        from nightdesk import guard
        for r in ("Bash(git push * --force*)", "Bash(git push * -f*)", "Bash(git push * +*)"):
            self.assertIn(r, guard.CLAUDE_REWRITE)
        for r in ("Bash(*git push*--force*)", "Bash(*git push* -f*)", "Bash(*git push* +*)"):
            self.assertIn(r, guard.GROK_REWRITE)


class TakeoverIsTheOwnersTest(unittest.TestCase):
    def test_only_the_owner_lifts_a_launchs_limits(self):
        from nightdesk import server
        self.assertIn("by_owner=True", inspect.getsource(server))           # the page: signed in, same origin
        for fn in ("cmd_standing", "cmd_session"):                          # a terminal never lifts them
            self.assertNotIn("by_owner", _cli_fn(fn))
            self.assertNotIn("lift_blocks", _cli_fn(fn))
        from nightdesk import relabel
        self.assertNotIn("lift_blocks", inspect.getsource(relabel))
        self.assertIn("lift-limits", inspect.getsource(server))


if __name__ == "__main__":
    unittest.main()
