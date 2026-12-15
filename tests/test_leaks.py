"""Secrets pasted by mistake are refused before they are stored, mailed or typed anywhere.

Every key-shaped value here is assembled at run time from made-up parts, so the repository never
holds text that looks like a real key.
"""
from nightdesk import board, leaks, ledger, mail, quick
from nightdesk.control import Refused
from tests.util import TempCase


def made_up():
    a, z = "A" * 40, "7" * 40
    return {
        "an Anthropic key": "sk-" + "ant-" + "oat01-" + a,
        "an OpenAI key": "sk-" + "proj-" + a,
        "a GitHub token": "gh" + "p_" + a,
        "an AWS access key": "AK" + "IA" + "Q" * 16,
        "a Slack token": "xo" + "xb-" + z,
        "a Google API key": "AI" + "za" + "B" * 35,
        "a Stripe secret key": "sk" + "_live_" + a,
        "a private key": "-----BEGIN " + "OPENSSH PRIVATE" + " KEY-----",
    }


class ShapesTest(TempCase):
    def test_each_shape_is_found_and_named(self):
        for name, value in made_up().items():
            self.assertIn(name, leaks.find("here it is: " + value + " thanks"), name)

    def test_ordinary_text_is_not_a_secret(self):
        for text in ("Look for 'sk-ant-' in the press log, never print it.",
                     "commit 9f3f2370c1d5e6a7b8c9d0e1f2a3b4c5d6e7f8a9 and uuid 40eb82cd-0b67-58a8-a105-a3485fb72c5e",
                     "sha256 " + "e" * 64, "task-runner-skip-the-ask-step", "AKIAQ short", "ghp_short", "",
                     "Nightdesk 0.1.38 deployed: uvicorn 0.57 and idna 3.22"):
            self.assertEqual(leaks.find(text), [], text)

    def test_an_anthropic_key_is_named_once(self):
        self.assertEqual(leaks.find(made_up()["an Anthropic key"]), ["an Anthropic key"])
        self.assertEqual(leaks.find(made_up()["an OpenAI key"]), ["an OpenAI key"])

    def test_the_refusal_names_the_kind_never_the_text(self):
        value = made_up()["an Anthropic key"]
        with self.assertRaises(Refused) as cm:
            leaks.refuse_secrets("token " + value, "the message")
        self.assertIn("looks like an Anthropic key", str(cm.exception))
        self.assertIn("revoke it", str(cm.exception))
        self.assertNotIn(value[:12], str(cm.exception))


class GuardTest(TempCase):
    def setUp(self):
        super().setUp()
        with self.db as conn:
            self.sid, _ = ledger.ensure_session(conn, "claude", "app-conv-1", cwd=str(self.tmp), name="Orchard",
                                                name_source="user", turns=1)
        self.item = board.add(self.db, "task", "Orchard: a made-up line", session_id=self.sid, by=self.sid)
        self.key = made_up()["an Anthropic key"]

    def test_a_board_chat_with_a_key_is_refused_and_nothing_is_kept(self):
        with self.assertRaisesRegex(Refused, "Anthropic key"):
            board.press(self.db, self.item, "chat", text="here is the token: " + self.key)
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM presses")[0][0], 0)
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM messages")[0][0], 0)

    def test_board_lines_mail_and_quick_chat_refuse_a_key(self):
        with self.assertRaisesRegex(Refused, "GitHub token"):
            board.add(self.db, "note", "pushed with " + made_up()["a GitHub token"], by=self.sid)
        with self.assertRaisesRegex(Refused, "private key"):
            board.add(self.db, "decision", "Rotate the deploy key?", detail="old one:\n" + made_up()["a private key"], by=self.sid)
        with self.assertRaisesRegex(Refused, "Anthropic key"):
            mail.send(self.db, self.sid, "use " + self.key)                      # the owner's reply from the page
        with self.assertRaisesRegex(Refused, "AWS access key"):
            mail.send(self.db, self.sid, "creds " + made_up()["an AWS access key"], sender="board", kind="board")
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM messages")[0][0], 0)
        with self.assertRaisesRegex(Refused, "Anthropic key"):
            quick.transcript([{"role": "user", "text": "is this valid? " + self.key}])

    def test_ordinary_board_and_mail_still_work(self):
        board.press(self.db, self.item, "chat", text="Look for sk-ant- in the logs, counts only.")
        mail.send(self.db, self.sid, "Carry on.")
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM presses")[0][0], 1)
