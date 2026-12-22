"""Failover (docs/SECOND-AGENT.md, phase 3): the chief is told when Claude's own reading says a limit is reached, and
a stuck session's task moves to Grok only on the owner's YES on the board. Nothing moves by itself."""
import json
import time

from nightdesk import allow, board, budget, failover, handoff, ledger, standing
from nightdesk.control import Refused
from tests.test_grok import LaunchBase


def reading(db, used, resets_in=3600, key="five_hour"):
    with db as conn:
        conn.execute("INSERT INTO readings(agent, agent_session_id, read_at, rate_limits) VALUES ('claude', 'x', ?, ?)"
                     " ON CONFLICT(agent, agent_session_id) DO UPDATE SET rate_limits=excluded.rate_limits, read_at=excluded.read_at",
                     (time.time(), json.dumps({key: {"used_percentage": used, "resets_at": time.time() + resets_in}})))


class FailoverTest(LaunchBase):
    def setUp(self):
        super().setUp()
        with self.db as conn:
            self.chief, _ = ledger.ensure_session(conn, "claude", "c-chief", status_if_new="live", name="Chief",
                                                  name_source="user")
            self.stuck, _ = ledger.ensure_session(conn, "claude", "c-stuck", status_if_new="live", name="Builder",
                                                  name_source="user", cwd=str(self.repo))
            conn.execute("UPDATE sessions SET activity_at=? WHERE session_id=?", (ledger.now_iso(), self.stuck))
            conn.execute("INSERT INTO turns(session_id, uuid, role, ts, text) VALUES (?, 'u1', 'user', '2026-12-22T10:00:00Z',"
                         " 'Add the export button')", (self.stuck,))
            conn.execute("INSERT INTO turns(session_id, uuid, role, ts, text) VALUES (?, 'u2', 'assistant',"
                         " '2026-12-22T10:01:00Z', 'Halfway: the button exists, the CSV writer does not.')", (self.stuck,))
        standing.add(self.db, "claude", "c-chief", "Chief", str(self.tmp), role="chief")

    def test_the_chief_is_told_once_and_only_on_a_known_reading(self):
        self.assertIsNone(failover.notice(self.db))                    # no reading
        reading(self.db, None)
        self.assertIsNone(failover.notice(self.db))                    # unknown is never "reached"
        reading(self.db, 80)
        self.assertIsNone(failover.notice(self.db))
        reading(self.db, 100)
        text = failover.notice(self.db)
        self.assertIn("limit is reached", text)
        self.assertIn("Builder", text)
        self.assertIn("Nothing moves without that YES", text)
        self.assertIsNone(failover.notice(self.db))                    # once per window
        m = self.db.query("SELECT * FROM messages")
        self.assertEqual([(r["to_session_id"], r["kind"], r["sender"]) for r in m], [(self.chief, "clock", "board")])

    def ask(self, about=None):
        n = board.add(self.db, "decision", "Continue Builder's task on Grok Build until Claude resets?", by=self.chief,
                      session_id=about or self.stuck)
        return n

    def start(self, item, caller=None):
        return failover.start(self.db, self.data, self.tmux, {"claude": object(), "grok": self.a}, self.settings,
                              session="Builder", to="grok", item=item, caller=caller or self.chief)

    def test_only_on_the_owners_yes_about_this_session(self):
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        budget.set_budget(self.db, "grok", 5)
        n = self.ask()
        with self.assertRaisesRegex(Refused, "needs the owner's YES"):
            self.start(n)
        with self.assertRaisesRegex(Refused, "Only the chief"):
            self.start(n, caller=self.stuck)
        board.press(self.db, n, "yes")
        out = self.start(n)
        prompt = json.loads(next((self.data / "grok/inbox" / out["agent_session_id"]).glob("*.json")).read_text())["text"]
        self.assertIn("Continue Builder's task while Claude Code is at its usage limit", prompt)
        self.assertIn("Halfway: the button exists", prompt)
        self.assertEqual(handoff.recipients(self.db, out["session_id"], None), [self.stuck])   # the report goes back
        with self.assertRaisesRegex(Refused, "already been used"):
            self.start(n)

    def test_a_yes_about_another_session_does_not_count(self):
        with self.db as conn:
            other, _ = ledger.ensure_session(conn, "claude", "c-other", status_if_new="live", name="Other", name_source="user")
        n = board.add(self.db, "decision", "Continue Other's task on Grok?", by=self.chief, session_id=other)
        board.press(self.db, n, "yes")
        with self.assertRaisesRegex(Refused, "is not about Builder"):
            self.start(n)
