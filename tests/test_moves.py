"""Following a moved project folder: every record follows, nothing is lost, and a resume that would fail says so."""
import os
import time

from nightdesk import cards, ledger, moves
from nightdesk.adapters.claude import Adapter
from nightdesk.control import Refused
from tests.util import TempCase


class MoveTest(TempCase):
    def setUp(self):
        super().setUp()
        self.old = self.tmp / "projects" / "tunebox"
        self.new = self.tmp / "projects" / "tune-sync"
        self.new.mkdir(parents=True)
        os.symlink(self.new, self.old)                     # the folder moved; a link was left behind
        o, n = str(self.old), str(self.new)
        with self.db as conn:
            conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Home', ?)", (ledger.now_iso(),))
            conn.execute("INSERT INTO projects(cwd, name, workspace_id, created_at, note) VALUES (?,?,1,?,?)",
                         (o, None, ledger.now_iso(), "Makes sing-along videos."))
            self.sid, _ = ledger.ensure_session(conn, "claude", "conv-1", cwd=o, name="Tunebox")
            self.sub, _ = ledger.ensure_session(conn, "claude", "conv-2", cwd=o + "/render")
            self.other, _ = ledger.ensure_session(conn, "claude", "conv-3", cwd=o + "-old")   # a sibling, not inside
            conn.execute("INSERT INTO launches(token, agent, agent_session_id, kind, name, cwd, tmux_session,"
                         " requested_at, requested_epoch) VALUES ('t1','claude','conv-1','launch','Tunebox',?,'nd-T',?,?)",
                         (o, ledger.now_iso(), time.time()))
            conn.execute("INSERT INTO standing(agent, agent_session_id, name, cwd) VALUES ('claude','conv-1','Tunebox',?)", (o,))
            conn.execute("INSERT INTO jobs(name, kind, target, sched, created_by, created_at) VALUES"
                         " ('nightly', 'night', ?, 'night', 'owner', ?)", (o, ledger.now_iso()))
            conn.execute("INSERT INTO looks(key, look, chosen_by, at) VALUES (?, 'typist', 'random', ?)", (o, ledger.now_iso()))

    def one(self, q, args=()):
        r = self.db.query(q, args)
        return r[0][0] if r else None

    def test_every_record_follows_the_folder(self):
        r = moves.move(self.db, self.data, "tunebox", str(self.new), rename="Tune Sync")
        n = str(self.new)
        self.assertEqual(r["counts"]["sessions"], 2)
        self.assertEqual(self.one("SELECT cwd FROM sessions WHERE session_id=?", (self.sid,)), n)
        self.assertEqual(self.one("SELECT cwd FROM sessions WHERE session_id=?", (self.sub,)), n + "/render")
        self.assertEqual(self.one("SELECT cwd FROM sessions WHERE session_id=?", (self.other,)), str(self.old) + "-old")
        self.assertEqual(self.one("SELECT cwd FROM launches"), n)
        self.assertEqual(self.one("SELECT cwd FROM standing"), n)
        self.assertEqual(self.one("SELECT target FROM jobs"), n)
        self.assertEqual(self.one("SELECT key FROM looks"), n)
        p = self.db.query("SELECT * FROM projects")
        self.assertEqual(len(p), 1)
        self.assertEqual((p[0]["cwd"], p[0]["name"], p[0]["workspace_id"], p[0]["note"]),
                         (n, "Tune Sync", 1, "Makes sing-along videos."))
        self.assertTrue((self.data / "cards" / (cards.key_of(n) + ".txt")).exists())      # the hook's copy moved
        self.assertFalse((self.data / "cards" / (cards.key_of(str(self.old)) + ".txt")).exists())
        self.assertIn("tune-sync", (self.data / "logs" / "actions.log").read_text())

    def test_it_follows_a_move_but_never_makes_one(self):
        os.unlink(self.old)
        self.old.mkdir()                                   # the old folder is still a real folder
        with self.assertRaises(Refused):
            moves.move(self.db, self.data, "tunebox", str(self.new))
        with self.assertRaises(Refused):
            moves.move(self.db, self.data, "tunebox", str(self.tmp / "nowhere"))
        self.assertEqual(self.one("SELECT count(*) FROM sessions WHERE cwd=?", (str(self.new),)), 0)

    def test_a_row_already_at_the_new_folder_is_merged_and_a_clash_refused(self):
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, name, created_at) VALUES (?, 'Tune Sync', ?)", (str(self.new), ledger.now_iso()))
        moves.move(self.db, self.data, str(self.old), str(self.new))
        p = self.db.query("SELECT * FROM projects")
        self.assertEqual((len(p), p[0]["name"], p[0]["note"]), (1, "Tune Sync", "Makes sing-along videos."))

    def test_a_merged_row_keeps_the_owners_reviewer_and_tier(self):
        with self.db as conn:                       # Grok on #205: the reviewer was dropped by a two-row merge
            conn.execute("UPDATE projects SET reviewer='grok', tier='hard' WHERE cwd=?", (str(self.old),))
            conn.execute("INSERT INTO projects(cwd, name, created_at) VALUES (?, 'Tune Sync', ?)", (str(self.new), ledger.now_iso()))
        moves.move(self.db, self.data, str(self.old), str(self.new))
        p = self.db.query("SELECT * FROM projects")
        self.assertEqual((len(p), p[0]["reviewer"], p[0]["tier"]), (1, "grok", "hard"))

    def test_two_different_notes_are_not_merged(self):
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at, note) VALUES (?, ?, 'Another note.')", (str(self.new), ledger.now_iso()))
        with self.assertRaises(Refused):
            moves.move(self.db, self.data, str(self.old), str(self.new))
        self.assertEqual(self.one("SELECT cwd FROM sessions WHERE session_id=?", (self.sid,)), str(self.old))   # rolled back

    def test_a_rename_alone_and_a_bad_name(self):
        moves.move(self.db, self.data, "tunebox", rename="  Tune   Box  ")
        self.assertEqual(self.one("SELECT name FROM projects"), "Tune Box")
        with self.assertRaises(Refused):
            moves.move(self.db, self.data, "Tune Box", rename="x" * 61)
        with self.assertRaises(Refused):
            moves.move(self.db, self.data, "Tune Box")


class ResumeProblemTest(TempCase):
    def setUp(self):
        super().setUp()
        self.a = Adapter(self.tmp / "claude")
        self.old, self.new = "/home/x/Projects/tunebox", "/home/x/Projects/tune-sync"
        self.rec = self.a.conversation_dir(self.old) / "c1.jsonl"
        self.rec.parent.mkdir(parents=True)
        self.rec.write_text("x" * 4096)

    def test_the_folder_name_is_claude_codes(self):
        self.assertEqual(self.a.conversation_dir("/home/x/My.Project_2").name, "-home-x-My-Project-2")

    def test_same_folder_is_fine(self):
        self.assertIsNone(self.a.resume_problem(self.old, "c1", str(self.rec)))

    def test_a_moved_conversation_without_a_copy_is_refused(self):
        self.assertIn("only from the folder it ran in", self.a.resume_problem(self.new, "c1", str(self.rec)))

    def test_a_stale_copy_is_refused_and_a_current_one_is_fine(self):
        copy = self.a.conversation_dir(self.new) / "c1.jsonl"
        copy.parent.mkdir(parents=True)
        copy.write_text("x" * 1024)
        os.utime(copy, (time.time() - 600, time.time() - 600))
        self.assertIn("lose the newest turns", self.a.resume_problem(self.new, "c1", str(self.rec)))
        copy.write_text("x" * 4096)
        self.assertIsNone(self.a.resume_problem(self.new, "c1", str(self.rec)))


class WorkspaceByNameTest(TempCase):
    def setUp(self):
        super().setUp()
        from nightdesk import workspaces
        self.ws = workspaces
        self.cwd = str(self.tmp / "orchard")
        with self.db as conn:
            conn.execute("INSERT INTO workspaces(name, created_at) VALUES ('Home', ?)", (ledger.now_iso(),))
            conn.execute("INSERT INTO workspaces(name, created_at, private) VALUES ('Vault', ?, 1)", (ledger.now_iso(),))
            ledger.ensure_session(conn, "claude", "conv-9", cwd=self.cwd)

    def wid(self):
        r = self.db.query("SELECT workspace_id FROM projects WHERE cwd=?", (self.cwd,))
        return r[0][0] if r else None

    def test_filing_by_name_and_back_to_unassigned(self):
        self.ws.file_by_name(self.db, self.data, self.cwd, "home", "some-session")
        self.assertEqual(self.wid(), 1)
        self.ws.file_by_name(self.db, self.data, self.cwd, "none", "some-session")
        self.assertIsNone(self.wid())
        with self.assertRaises(Refused):
            self.ws.file_by_name(self.db, self.data, self.cwd, "Nowhere", "some-session")

    def test_only_the_owner_files_into_or_out_of_a_private_workspace(self):
        with self.assertRaises(Refused):
            self.ws.file_by_name(self.db, self.data, self.cwd, "Vault", "some-session")
        self.ws.file_by_name(self.db, self.data, self.cwd, "Vault", "owner")
        with self.assertRaises(Refused):
            self.ws.file_by_name(self.db, self.data, self.cwd, "Home", "some-session")
        self.assertEqual(self.wid(), 2)
