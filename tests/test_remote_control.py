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
                         ["pushing", "opening and merging pull requests", "publishing and releases",
                          "deploying and cloud tools", "remote hosts"])
        guard.record(self.db, "review", False, None, None, blocks=list(control.READ_ONLY_DISALLOWED))
        self.assertEqual(guard.limit_groups(self.db, "review"),       # Bash(gh:*) is every gh command, said so
                         ["pushing", "every GitHub command (gh)", "editing files and commits"])
        guard.record(self.db, "gh", False, None, None, blocks=["Bash(gh *)"])
        self.assertEqual(guard.limit_groups(self.db, "gh"), ["every GitHub command (gh)"])
        from nightdesk import ledger                                        # a read-only Grok review: its own list
        with self.db as conn:
            ledger.ensure_session(conn, "grok", "grok-ro", status_if_new="ended", cwd=str(self.tmp))
            gsid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='grok-ro'").fetchone()[0]
        (self.data / "grok" / "readonly").mkdir(parents=True)
        (self.data / "grok" / "readonly" / "grok-ro").write_text("")
        self.assertEqual(guard.limit_groups(self.db, gsid, self.data),
                         ["every GitHub command (gh)", "editing files and commits"])
        guard.record(self.db, "odd", False, None, None, blocks=["Bash(make deploy *)"])
        self.assertEqual(guard.limit_groups(self.db, "odd"), ["other: Bash(make deploy *)"])
        self.assertEqual(guard.limit_groups(self.db, "none"), [])

    def test_force_pushes_are_caught_and_ordinary_pushes_are_not(self):
        import fnmatch
        from nightdesk import guard
        def caught(rules, cmd):              # a Bash rule's pattern over the whole command, `*` matching anything
            return any(fnmatch.fnmatchcase(cmd, r[5:-1]) for r in rules if r.startswith("Bash("))
        force = ["git push --force origin main", "git push -f origin main", "git push origin main --force",
                 "git push origin main -f", "git push origin +main", "git push --force-with-lease=main origin main",
                 "git push origin main --force-with-lease=main", "git push -uf origin main", "git push -fu origin main",
                 "git push origin main -uf", "git push origin main -fu", "git push -vf origin main",
                 "git push --force-with-lease origin main", "git push -uvf origin main", "git push -4f origin main",
                 "git push origin main -6f", 'git push origin "+main"', "git push origin '+main'",
                 "git push +main", "git push +HEAD:main", 'git push "+main"', "git push '+main'",
                 'git push "+HEAD:main"',
                 "git push -df origin branch", "git push origin branch -udf"]
        fine = ["git push origin main", "git push -u origin main", "git push origin feature-fix",
                "git push --follow-tags origin main", "git push origin main --tags", "git push -v origin main",
                "git push -4 origin main", "git push origin 'main'", 'git push origin "main"', "git push -uv origin main",
                "git push -d origin branch"]
        for rules in (guard.CLAUDE_REWRITE, guard.GROK_REWRITE):
            for c in force:
                self.assertTrue(caught(rules, c), (c, rules is guard.CLAUDE_REWRITE))
            for c in fine:
                self.assertFalse(caught(rules, c), (c, rules is guard.CLAUDE_REWRITE))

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
