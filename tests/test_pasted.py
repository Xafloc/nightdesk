"""Claude Code's <pasted_content> wrappers are its markup, never shown as what the person wrote."""
from nightdesk import importer, queries
from nightdesk.adapters.claude import Adapter, unwrap_pasted
from tests.test_importer import assistant, user
from tests.util import TempCase

WRAPPED = '<pasted_content id="ab12">\n[Nightdesk mail from Chief]\nItem 7: the zebra crossing is fixed.\n</pasted_content id="ab12">'


class UnwrapTest(TempCase):
    def test_unwrap(self):
        self.assertEqual(unwrap_pasted(WRAPPED), "[Nightdesk mail from Chief]\nItem 7: the zebra crossing is fixed.")
        mixed = 'see this:\n<pasted_content id="1">\nlog line\n</pasted_content id="1">\nwhy?'
        self.assertEqual(unwrap_pasted(mixed), "see this:\nlog line\nwhy?")
        self.assertEqual(unwrap_pasted("<pasted_content>x</pasted_content>"), "x")
        # text that only talks about the tag, or other angle brackets, is left alone
        self.assertEqual(unwrap_pasted("I see pasted_content in the view"), "I see pasted_content in the view")
        self.assertEqual(unwrap_pasted("a <b> c"), "a <b> c")
        self.assertIsNone(unwrap_pasted(None))

    def _transcript(self):
        claude = self.tmp / "claude"; proj = claude / "projects" / "-work-demo"; proj.mkdir(parents=True)
        (proj / "sess-1.jsonl").write_text(user("u1", WRAPPED) + assistant("a1", "Understood."))
        importer.import_all(self.db, {"claude": Adapter(claude)})
        return self.db.query("SELECT session_id FROM sessions")[0][0]

    def test_import_stores_unwrapped(self):
        sid = self._transcript()
        text = self.db.query("SELECT text FROM turns WHERE role='user'")[0][0]
        self.assertNotIn("pasted_content", text)
        self.assertTrue(text.startswith("[Nightdesk mail from Chief]"))
        self.assertNotIn("pasted_content", self.db.query("SELECT first_message FROM sessions")[0][0])
        self.assertEqual(queries.conversation(self.db, sid)["turns"][0]["text"], text)

    def test_old_rows_shown_unwrapped(self):
        sid = self._transcript()
        with self.db as c:       # a turn imported before the importer unwrapped
            c.execute("UPDATE turns SET text=? WHERE role='user'", (WRAPPED,))
            c.execute("UPDATE sessions SET first_message=?", (WRAPPED,))
        conv = queries.conversation(self.db, sid)
        self.assertEqual(conv["turns"][0]["text"], "[Nightdesk mail from Chief]\nItem 7: the zebra crossing is fixed.")
        self.assertNotIn("pasted_content", conv["session"]["first_message"])
        self.assertNotIn("pasted_content", queries.session(self.db, sid)["recent_turns"][0]["text"])

    def test_search_snippet_has_no_tag(self):
        self._transcript()
        with self.db as c:
            c.execute("INSERT INTO turns(session_id, uuid, role, ts, text) SELECT session_id, 'u9', 'user', started_at, ?"
                      " FROM sessions", (WRAPPED.replace("Item 7", "Pelican"),))
        hits = queries.search(self.db, "pelican")
        self.assertTrue(hits)
        for h in hits:
            self.assertNotIn("pasted_content", h["snippet"])
            self.assertNotIn('id="', h["snippet"])
