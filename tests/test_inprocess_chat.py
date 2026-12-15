"""CHAT on In process lines: ask the chief (a press) or the session doing the work (a reply naming the item)."""
from starlette.testclient import TestClient

from nightdesk import auth, board, ledger
from nightdesk.config import Settings
from nightdesk.paths import REPO
from nightdesk.server import create_app
from tests.util import TempCase

ORIGIN = {"origin": "http://localhost"}


class InProcessChatTest(TempCase):
    def setUp(self):
        super().setUp()
        with self.db as conn:
            self.sid, _ = ledger.ensure_session(conn, "claude", "app-conv-1", cwd=str(self.tmp), name="Orchard",
                                                name_source="user", turns=1)
        self.item = board.add(self.db, "task", "Orchard: building the made-up harvest planner", session_id=self.sid, by=self.sid)
        self.client = TestClient(create_app(self.db, data=self.data, config=self.config, adapters={},
                                            settings=Settings(tmux_socket="nd-test-chat-none"), background=False),
                                 base_url="http://localhost")
        auth.set_passphrase(self.config, "correct horse battery")
        self.client.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)

    def test_asking_the_session_names_the_item_and_where_to_answer(self):
        r = self.client.post(f"/api/sessions/{self.sid}/reply", json={"text": "How far along is it?", "item": self.item}, headers=ORIGIN)
        self.assertEqual(r.status_code, 200, r.text)
        m = self.db.query("SELECT text, kind, item_id, sender FROM messages WHERE id=?", (r.json()["message_id"],))[0]
        self.assertEqual((m["kind"], m["item_id"], m["sender"]), ("reply", self.item, "owner"))
        self.assertTrue(m["text"].startswith(f"About whiteboard item {self.item} (Orchard: building the made-up harvest planner):"))
        self.assertIn("How far along is it?", m["text"])
        self.assertIn(f'board note "..." --follows {self.item}', m["text"])

    def test_a_bad_item_or_an_empty_question_is_refused(self):
        for body in ({"text": "hi", "item": 99999}, {"text": "hi", "item": "x"}, {"text": "  ", "item": self.item}):
            self.assertEqual(self.client.post(f"/api/sessions/{self.sid}/reply", json=body, headers=ORIGIN).status_code, 409, body)
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM messages")[0][0], 0)

    def test_a_plain_reply_is_unchanged(self):
        r = self.client.post(f"/api/sessions/{self.sid}/reply", json={"text": "Carry on."}, headers=ORIGIN)
        m = self.db.query("SELECT text, item_id FROM messages WHERE id=?", (r.json()["message_id"],))[0]
        self.assertEqual((m["text"], m["item_id"]), ("Carry on.", None))

    def test_asking_the_chief_is_the_chat_press_tasks_already_allow(self):
        out = board.press(self.db, self.item, "chat", text="Is this still needed?")
        self.assertEqual(out["action"], "chat")
        self.assertEqual(board.get(self.db, self.item)["state"], "open")      # a chat changes nothing about the line

    def test_in_process_lines_have_chat(self):
        js = (REPO / "web/static/app.js").read_text()
        sect = js[js.index('chalkSection("In process"'):js.index('chalkSection("Not released yet"')]
        self.assertEqual(sect.count('chatBox(it, wrap, "chat", true)'), 2)       # answered lines and open tasks
        yours = js[js.index('chalkSection("You said you\'d do"'):js.index("const rg = boardState.regs")]
        self.assertIn('chatBox(it, wrap, "chat", true)', yours)
        self.assertIn('"/api/sessions/" + it.session_id + "/reply", { text: t.value, item: it.id }', js)
