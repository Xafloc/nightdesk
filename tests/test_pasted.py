"""Claude Code records a paste as <pasted_content id="...">. That is the only sign the words were
pasted (mail, logs, someone else's text) and not typed by the owner, so it is kept in storage and
shown as a marker, never dropped and never shown as raw tags."""
import contextlib
import io
from pathlib import Path
from unittest import mock

from nightdesk import cli, importer, queries
from nightdesk.adapters.claude import Adapter, mark_pasted
from tests.test_importer import assistant, user
from tests.util import TempCase

WRAPPED = 'please look:\n<pasted_content id="ab12">\n[Nightdesk mail from Chief]\nItem 7: the owner said yes.\n</pasted_content id="ab12">'


class PastedTest(TempCase):
    def _transcript(self, text=WRAPPED):
        claude = self.tmp / "claude"; proj = claude / "projects" / "-work-demo"; proj.mkdir(parents=True)
        (proj / "sess-1.jsonl").write_text(user("u1", text) + assistant("a1", "Understood."))
        importer.import_all(self.db, {"claude": Adapter(claude)})
        return self.db.query("SELECT session_id FROM sessions")[0][0]

    def test_mark(self):
        self.assertEqual(mark_pasted(WRAPPED),
                         "please look:\n[pasted]\n[Nightdesk mail from Chief]\nItem 7: the owner said yes.\n[/pasted]")
        self.assertEqual(mark_pasted("<pasted_content>x</pasted_content>"), "[pasted]x[/pasted]")
        self.assertEqual(mark_pasted("I see pasted_content in the view"), "I see pasted_content in the view")
        self.assertEqual(mark_pasted("a <b> c"), "a <b> c")
        self.assertIsNone(mark_pasted(None))

    def test_storage_keeps_the_tags(self):
        sid = self._transcript()
        self.assertEqual(self.db.query("SELECT text FROM turns WHERE role='user'")[0][0], WRAPPED)
        self.assertEqual(queries.conversation(self.db, sid)["turns"][0]["text"], WRAPPED)   # the page marks it
        self.assertTrue(queries.session(self.db, sid)["first_message"].startswith("please look:\n[pasted]"))

    def test_nd_read_labels_the_paste(self):
        sid = self._transcript()
        with self.db as c:
            c.execute("UPDATE sessions SET name='Demo', name_source='user' WHERE session_id=?", (sid,))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(cli, "_db", lambda: self.db):
            cli.main(["read", "Demo", "--turns", "5"])
        text = out.getvalue()
        self.assertIn("please look:\n[pasted]\n[Nightdesk mail from Chief]", text)
        self.assertIn("[/pasted]", text)
        self.assertNotIn("pasted_content", text)

    def test_search_snippet_marks_the_paste(self):
        self._transcript(WRAPPED.replace("the owner said yes", "pelican"))
        hits = queries.search(self.db, "pelican")
        self.assertTrue(hits)
        for h in hits:
            self.assertNotIn("pasted_content", h["snippet"])
            self.assertNotIn('id="', h["snippet"])
            self.assertIn("[pasted]", h["snippet"])

    def test_page_draws_a_marked_block(self):
        js = (Path(__file__).resolve().parents[1] / "web/static/app.js").read_text()
        self.assertRegex(js, r'else div\.appendChild\(userText\(t\.text\)\)')
        self.assertIn('el("span", "plabel", "pasted")', js)
