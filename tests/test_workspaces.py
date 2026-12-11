import os

from nightdesk import control, ledger, queries, workspaces as ws
from nightdesk.config import Settings
from tests.util import TempCase


class WorkspaceTest(TempCase):
    def setUp(self):
        super().setUp()
        self.a, self.b = str(self.tmp / "alpha"), str(self.tmp / "beta")
        os.mkdir(self.a), os.mkdir(self.b)
        with self.db as conn:
            self.s1, _ = ledger.ensure_session(conn, "claude", "one", cwd=self.a, turns=2)
            self.s2, _ = ledger.ensure_session(conn, "claude", "two", cwd=self.a, turns=2)
            self.s3, _ = ledger.ensure_session(conn, "claude", "three", cwd=self.b, turns=2)

    def ids(self, w):
        return sorted(r["session_id"] for r in queries.sessions(self.db, ws=w)["sessions"])

    def test_create_rename_order_archive_delete(self):
        work = ws.create(self.db, "  Work  ")["id"]
        home = ws.create(self.db, "Home")["id"]
        with self.assertRaises(control.Refused):
            ws.create(self.db, "work")                                    # names are unique, ignoring case
        with self.assertRaises(control.Refused):
            ws.create(self.db, "   ")
        names = [w["name"] for w in ws.overview(self.db)["workspaces"]]
        self.assertEqual(names, ["Work", "Home"])
        colours = {w["colour"] for w in ws.overview(self.db)["workspaces"]}
        self.assertEqual(len(colours), 2)                                 # each gets its own colour
        ws.move(self.db, home, -1)
        self.assertEqual([w["name"] for w in ws.overview(self.db)["workspaces"]], ["Home", "Work"])
        ws.update(self.db, work, name="Office", colour="#123456", archived=True)
        self.assertEqual([w["name"] for w in ws.overview(self.db)["workspaces"]], ["Home"])
        self.assertEqual(ws.overview(self.db, True)["workspaces"][1]["colour"], "#123456")
        with self.assertRaises(control.Refused):
            ws.update(self.db, home, colour="red")
        ws.assign_project(self.db, self.data, self.a, home)
        with self.assertRaises(control.Refused) as cm:
            ws.delete(self.db, home)                                      # not while it holds a project
        self.assertIn("Move them out first", str(cm.exception))
        ws.delete(self.db, work)
        self.assertEqual(len(ws.overview(self.db, True)["workspaces"]), 1)

    def test_sessions_follow_their_project_unless_moved_on_their_own(self):
        work, home = ws.create(self.db, "Work")["id"], ws.create(self.db, "Home")["id"]
        self.assertEqual(self.ids("none"), sorted([self.s1, self.s2, self.s3]))   # nothing guessed
        ws.assign_project(self.db, self.data, self.a, work)
        self.assertEqual(self.ids(work), sorted([self.s1, self.s2]))
        ws.assign_session(self.db, self.data, self.s2, home)
        self.assertEqual((self.ids(work), self.ids(home)), ([self.s1], [self.s2]))
        ws.assign_project(self.db, self.data, self.a, home)                        # the moved one stays put
        self.assertEqual(self.ids(home), sorted([self.s1, self.s2]))
        ws.assign_session(self.db, self.data, self.s2, None)                       # back with its project
        self.assertIsNone(self.db.query("SELECT workspace_id FROM sessions WHERE session_id=?", (self.s2,))[0][0])
        self.assertEqual(self.ids(None), sorted([self.s1, self.s2, self.s3]))
        self.assertEqual([p["cwd"] for p in queries.projects(self.db, home)], [self.a])
        self.assertEqual([p["cwd"] for p in queries.projects(self.db, "none")], [self.b])
        with self.assertRaises(control.Refused):
            ws.assign_project(self.db, self.data, "/never/seen", work)
        with self.assertRaises(control.Refused):
            ws.assign_session(self.db, self.data, self.s1, 999)
        self.assertIn("project", (self.data / "logs" / "actions.log").read_text())

    def test_new_project_folder_and_launch_filing(self):
        home = ws.create(self.db, "Home")["id"]
        settings = Settings(launch_roots=(str(self.tmp),))
        out = ws.create_project(self.db, self.data, settings, home, parent=str(self.tmp), folder="new-thing")
        self.assertTrue(os.path.isdir(out["cwd"]))
        p = queries.projects(self.db, home)
        self.assertEqual([(x["project"], x["sessions"]) for x in p], [("new-thing", 0)])   # listed before any session
        for kw, expect in [(dict(parent=str(self.tmp), folder="new-thing"), "already exists"),
                           (dict(parent=str(self.tmp), folder="../escape"), "Name the folder"),
                           (dict(parent=str(self.tmp), folder=".hidden"), "Name the folder"),
                           (dict(parent="/", folder="x"), "outside"),
                           (dict(path="/etc"), "outside")]:
            with self.assertRaises(control.Refused) as cm:
                ws.create_project(self.db, self.data, settings, home, **kw)
            self.assertIn(expect, str(cm.exception))
        self.assertFalse(os.path.exists("/x"))
        ws.create_project(self.db, self.data, settings, home, path=self.b, name="Beta site")
        self.assertIn("Beta site", [x["project"] for x in queries.projects(self.db, home)])
        ws.file_new_folder(self.db, self.a, home)
        self.assertEqual(self.ids(home), sorted([self.s1, self.s2, self.s3]))
        other = ws.create(self.db, "Other")["id"]
        ws.file_new_folder(self.db, self.a, other)                                 # already filed: stays
        self.assertEqual(self.ids(other), [])
        self.assertEqual([f["cwd"] for f in queries.folders(self.db, home)].count(out["cwd"]), 1)

    def test_filters_reach_every_view(self):
        home = ws.create(self.db, "Home")["id"]
        ws.assign_project(self.db, self.data, self.b, home)
        self.assertEqual([r["session_id"] for r in queries.live_summary(self.db, home)["live"]], [self.s3])
        self.assertEqual(queries.heatmap(self.db, 2026, home)["turns"], 0)
        self.assertEqual(queries.token_weeks(self.db, 4, home), [])
        self.assertEqual(queries.plans(self.db, home), [])
        ov = ws.overview(self.db)
        self.assertEqual((ov["workspaces"][0]["projects"], ov["unassigned"]["projects"]), (1, 1))


class OfficeDeskTest(WorkspaceTest):
    """The chief works for the whole office: it shows under every workspace, never as Unassigned."""

    def test_a_role_desk_shows_in_every_workspace_and_is_not_counted(self):
        from nightdesk import standing
        office = str(self.tmp / "office"); os.mkdir(office)
        with self.db as conn:
            chief, _ = ledger.ensure_session(conn, "claude", "c1", cwd=office, name="Chief", name_source="user", turns=2)
            conn.execute("UPDATE sessions SET status='live' WHERE session_id IN (?, ?)", (chief, self.s3))
        standing.add(self.db, "claude", "c1", "Chief", office, role="chief")
        home = ws.create(self.db, "Home")["id"]
        ws.assign_project(self.db, self.data, self.b, home)
        for w in (home, "none"):
            self.assertIn(chief, self.ids(w))
            self.assertIn(chief, [r["session_id"] for r in queries.live_summary(self.db, ws=w)["live"]])
            self.assertEqual([d["name"] for d in queries.office(self.db, ws=w)], ["Chief"])
        self.assertNotIn(self.s1, self.ids(home))                       # ordinary sessions still filter
        o = ws.overview(self.db)
        alpha_live = self.db.query("SELECT COUNT(*) FROM sessions WHERE cwd=? AND status IN ('live','starting')", (self.a,))[0][0]
        self.assertEqual((o["unassigned"]["live"], [w["live"] for w in o["workspaces"]]), (alpha_live, [1]))
        self.assertEqual(o["unassigned"]["projects"], 1)                 # alpha; the chief's folder is not counted
        standing.add(self.db, "claude", "two", "Builder", self.a)       # a plain desk (no role) still filters
        self.assertEqual([d["name"] for d in queries.office(self.db, ws=home)], ["Chief"])
