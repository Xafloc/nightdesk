"""A session's name and parent changed after the fact, and launch --for-owner."""
from nightdesk import ledger, mail, relabel
from nightdesk.control import Refused
from tests.util import TempCase


class RelabelTest(TempCase):
    def setUp(self):
        super().setUp()
        with self.db as conn:
            self.boss, _ = ledger.ensure_session(conn, "claude", "conv-boss", cwd="/home/x/office", name="Boss", name_source="user")
            self.kid, _ = ledger.ensure_session(conn, "claude", "conv-kid", cwd="/home/x/tunes", name="Tunes", name_source="user")
            self.other, _ = ledger.ensure_session(conn, "claude", "conv-other", cwd="/home/x/garden", name="Garden", name_source="user")
            conn.execute("UPDATE sessions SET parent_session_id=? WHERE session_id=?", (self.boss, self.kid))
            conn.execute("INSERT INTO standing(agent, agent_session_id, name, cwd) VALUES ('claude', 'conv-boss', 'Boss', '/home/x/office')")

    def row(self, sid):
        return self.db.query("SELECT name, name_source, parent_session_id FROM sessions WHERE session_id=?", (sid,))[0]

    def test_rename_sticks_and_mail_finds_the_new_name(self):
        self.assertEqual(relabel.rename(self.db, self.data, self.kid, "  Tune   Sync ", "owner"), "Tune Sync")
        self.assertEqual((self.row(self.kid)["name"], self.row(self.kid)["name_source"]), ("Tune Sync", "user"))
        self.assertEqual(mail.resolve(self.db, "tune sync"), self.kid)
        self.assertIn("Tune Sync", (self.data / "logs" / "actions.log").read_text())

    def test_a_name_that_would_misroute_mail_is_refused(self):
        for taken in ("Boss", "garden"):                     # a desk's name; a running session's name
            with self.assertRaises(Refused):
                relabel.rename(self.db, self.data, self.kid, taken, "owner")
        with self.assertRaises(Refused):
            relabel.rename(self.db, self.data, self.boss, "Chief of Tunes", "owner")   # a desk keeps its name
        self.assertEqual(self.row(self.kid)["name"], "Tunes")

    def test_detach_clears_the_parent_once(self):
        self.assertEqual(relabel.detach(self.db, self.data, self.kid, "some-session"), {"detached": True, "remote": False, "blocks": False})
        self.assertIsNone(self.row(self.kid)["parent_session_id"])
        self.assertEqual(relabel.detach(self.db, self.data, self.kid, "some-session"), {"detached": False, "remote": False, "blocks": False})

    def test_detach_clears_a_parentless_workers_remote_control_record(self):
        with self.db as conn:                            # a night task the owner queued: a worker with no parent
            conn.execute("UPDATE sessions SET parent_session_id=NULL WHERE session_id=?", (self.kid,))
            conn.execute("INSERT INTO kv(key, value) VALUES (?, '0')", (f"remote_control_{self.kid}",))
        self.assertEqual(relabel.detach(self.db, self.data, self.kid, "owner"), {"detached": False, "remote": True, "blocks": False})
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key=?", (f"remote_control_{self.kid}",)))
        with self.assertRaises(Refused):
            relabel.detach(self.db, self.data, "no-such-session", "owner")


class LaunchForOwnerTest(TempCase):
    """From inside a session, nd launch starts a worker of that session; --for-owner starts one with no parent."""
    def run_launch(self, *extra):
        from unittest import mock
        from nightdesk import cli, control
        seen = {}
        def fake(db, data, tmux, adapter, settings, **kw):
            seen.update(kw)
            return {"session_id": "abcdef123456"}
        with mock.patch.object(control, "launch", fake), mock.patch.object(cli, "_me", lambda: "boss-session-id"), \
                mock.patch.object(cli.registry, "adapters", lambda: {"claude": object()}):
            cli.main(["launch", "--name", "Tunes", "--cwd", str(self.tmp), *extra, "go"])
        return seen["parent_session_id"]

    def test_a_worker_by_default_and_no_parent_for_the_owner(self):
        self.assertEqual(self.run_launch(), "boss-session-id")
        self.assertIsNone(self.run_launch("--for-owner"))
