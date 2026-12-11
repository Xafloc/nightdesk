"""The search box works on every tab: the whiteboard (every day, every state) and the heatmap."""
from nightdesk import board, ledger, queries
from tests.util import TempCase


class SearchTabsTest(TempCase):
    def test_whiteboard_search_finds_every_line_and_the_owners_chat(self):
        a = board.add(self.db, "decision", "Re-upload the CY2027 Plan Crosswalk?", by="chief", detail="On /admin/ma-exit")
        b = board.add(self.db, "note", "The crosswalk is public on cms.gov.", by="chief")
        c = board.add(self.db, "decision", "Merge the site?", by="chief")
        board.press(self.db, a, "chat", text="just do a one-row update")
        board.press(self.db, a, "yes")
        board.withdraw(self.db, c, "chief")
        r = board.search(self.db, "CROSSWALK")
        self.assertEqual([i["id"] for i in r["results"]], [b, a])                  # newest first, any state
        self.assertEqual(r["results"][1]["chats"][0]["text"], "just do a one-row update")
        self.assertEqual([i["id"] for i in board.search(self.db, "one-row update")["results"]], [a])   # the CHAT text
        self.assertEqual([i["id"] for i in board.search(self.db, "crosswalk ma-exit")["results"]], [a])  # every word
        self.assertEqual(board.search(self.db, "merge")["results"][0]["state"], "withdrawn")
        self.assertEqual(board.search(self.db, "  ")["results"], [])

    def test_heatmap_counts_only_prompts_with_the_words(self):
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "claude", "s-1", name="Site", name_source="user", turns=2, cwd="/w/site")
            for i, (ts, text) in enumerate((("2026-03-01T10:00:00Z", "fix the crosswalk upload"),
                                            ("2026-03-02T10:00:00Z", "deploy the site"))):
                conn.execute("INSERT INTO turns(session_id, uuid, role, ts, text) VALUES (?,?,?,?,?)", (sid, f"u{i}", "user", ts, text))
        self.assertEqual(queries.heatmap(self.db, 2026)["turns"], 2)
        h = queries.heatmap(self.db, 2026, None, "crosswalk")
        self.assertEqual((h["turns"], h["active_days"], h["q"]), (1, 1, "crosswalk"))
        self.assertEqual(queries.heatmap(self.db, 2026, None, 'crosswalk" OR "x')["turns"], 0)   # words, never FTS syntax
