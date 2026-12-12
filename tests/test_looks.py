"""Looks: each project's 8-bit animation in the Night Office."""
import random
import re

from nightdesk import control, looks
from nightdesk.paths import REPO
from tests.util import TempCase


class LooksTest(TempCase):
    def test_a_new_project_gets_a_look_from_the_least_used_and_keeps_it(self):
        live = [{"session_id": f"s{i}", "cwd": f"/w/p{i}"} for i in range(len(looks.LOOKS))]
        looks.for_live(self.db, live, random.Random(1))
        self.assertEqual(sorted(s["look"] for s in live), sorted(looks.LOOKS))     # all different before any repeats
        again = [{"session_id": "other", "cwd": "/w/p3/"}]                         # same folder, another session
        looks.for_live(self.db, again)
        self.assertEqual(again[0]["look"], live[3]["look"])
        none = [{"session_id": "abc", "cwd": None}]
        looks.for_live(self.db, none)
        self.assertEqual(none[0]["look_key"], "session:abc")

    def test_the_owner_picks_one(self):
        live = [{"session_id": "s1", "cwd": "/w/site"}]
        looks.for_live(self.db, live)
        looks.choose(self.db, "/w/site", "owl")
        looks.for_live(self.db, live)
        self.assertEqual(live[0]["look"], "owl")
        for key, look in (("/w/site", "unicorn"), ("/w/never-seen", "owl")):
            with self.assertRaises(control.Refused):
                looks.choose(self.db, key, look)

    def test_role_desks_in_one_folder_get_their_own_windows_and_the_chief_keeps_its_look(self):
        from nightdesk import ledger, standing
        with self.db as conn:
            chief, _ = ledger.ensure_session(conn, "claude", "c1", cwd="/w/office", turns=1)
            support, _ = ledger.ensure_session(conn, "claude", "s1", cwd="/w/office", turns=1)
        standing.add(self.db, "claude", "c1", "Chief", "/w/office", role="chief")
        with self.db.lock:                                    # the look the chief had, by folder, before roles
            self.db.conn.execute("INSERT INTO looks(key, look, chosen_by, at) VALUES ('/w/office','owl','owner','x')")
            self.db.conn.commit()
        standing.add(self.db, "claude", "s1", "Support", "/w/office", role="support")
        live = [{"session_id": chief, "cwd": "/w/office"}, {"session_id": support, "cwd": "/w/office"}]
        looks.for_live(self.db, live, random.Random(3))
        self.assertEqual([s["look_key"] for s in live], ["role:chief", "role:support"])
        self.assertEqual(live[0]["look"], "owl")                                    # the chief keeps its look
        self.assertNotEqual(live[1]["look"], "owl")                                 # support gets its own
        looks.choose(self.db, "role:support", "bee")                                # the pencil works per desk
        looks.for_live(self.db, live)
        self.assertEqual((live[0]["look"], live[1]["look"]), ("owl", "bee"))

    def test_ids_match_the_sprites_and_use_only_the_palette(self):
        src = (REPO / "web/static/looks.js").read_text()
        ids = re.findall(r"^  (\w+): \{ label:", src, re.M)
        self.assertEqual(tuple(ids), looks.LOOKS)
        self.assertGreaterEqual(len(ids), 20)
        season = (REPO / "web/static/season.js").read_text()
        pal = set(re.findall(r"\b([a-zA-Z]): \"#[0-9a-f]{6}\"", season[season.index("PAL: {"):season.index("},", season.index("PAL: {"))]))
        rows = re.findall(r'"([.a-zA-Z]{6,})"', re.sub(r'label: "[^"]*"', "", src))
        self.assertEqual({c for r in rows for c in r if c != "."} - pal, set())
        for i, block in enumerate(src.split(" label: ")[1:]):                      # every look animates: 2+ frames
            self.assertGreaterEqual(block.count("],"), 1, ids[i])
