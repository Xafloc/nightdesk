"""Questions asked only in a session's own window reach the chief, once."""
import json
import time
import uuid
from datetime import datetime, timezone

from nightdesk import asks, board, ledger, standing
from nightdesk.db import DB
from tests.util import TempCase


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class AsksTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")
        self.t = self.tmp / "t.jsonl"
        with self.db as conn:
            self.chief, _ = ledger.ensure_session(conn, "claude", "chief-1", name="Chief", name_source="user", turns=1)
            self.sid, _ = ledger.ensure_session(conn, "claude", "web-1", name="Website", name_source="user", turns=1,
                                                cwd=str(self.tmp), transcript_path=str(self.t))
            conn.execute("UPDATE sessions SET status='live', activity='idle' WHERE session_id=?", (self.sid,))
        standing.add(self.db, "claude", "chief-1", "Chief", str(self.tmp), role="chief")
        self.assertEqual(asks.scan(self.db), [])                                # sets the starting point

    def reply(self, text):
        self.t.write_text(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}) + "\n")

    def event(self, name, t):
        with self.db as conn:
            conn.execute("INSERT INTO events(event_id, session_id, agent, event, ts, ingested_at) VALUES (?,?,?,?,?,?)",
                         (str(uuid.uuid4()), self.sid, "claude", name, iso(t), iso(t)))

    def to_chief(self):
        return [r[0] for r in self.db.query("SELECT text FROM messages WHERE to_session_id=? AND kind='clock'", (self.chief,))]

    def test_the_question_a_reply_ends_on(self):
        self.assertEqual(asks.question("Done.\n\n**Should I merge pull request #13?**"), "Should I merge pull request #13?")
        self.assertIsNone(asks.question("Done. Nothing waits on you."))
        self.assertIsNone(asks.question("Is it? I checked.\nAll good."))
        self.assertIsNone(asks.question(None))

    def test_an_unanswered_question_reaches_the_chief_once_after_a_while(self):
        now = time.time()
        self.reply("Built and tested.\n\nShould I merge pull request #13 and restart Nightdesk?")
        self.event("Stop", now - 30)
        self.assertEqual(asks.scan(self.db, now), [])                           # too fresh: the owner may be there
        found = asks.scan(self.db, now + asks.WAIT)
        self.assertEqual([f["question"] for f in found], ["Should I merge pull request #13 and restart Nightdesk?"])
        self.assertIn('Website: "Should I merge pull request #13', self.to_chief()[0])
        self.assertEqual(asks.scan(self.db, now + 2 * asks.WAIT), [])           # once

    def test_answered_on_the_board_or_not_a_question_is_left_alone(self):
        now = time.time()
        self.reply("Should I deploy?")
        self.event("Stop", now - 400)
        self.event("UserPromptSubmit", now - 300)                               # the owner answered in the window
        self.assertEqual(asks.scan(self.db, now), [])
        self.event("Stop", now - 290)
        board.add(self.db, "decision", "Deploy the site?", by=self.sid, session_id=self.sid)
        self.assertEqual(asks.scan(self.db, now), [])                           # already on the board
        self.reply("All done, nothing needs you.")
        self.event("Stop", now - 280)
        board.withdraw(self.db, board.view(self.db)["waiting"][0]["id"], self.sid)
        self.assertEqual(asks.scan(self.db, now), [])
        self.assertEqual(self.to_chief(), [])
