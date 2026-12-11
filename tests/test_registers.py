"""govkit decision registers on the Chief page: read only; answers go to the project's session."""
import json
import subprocess
import time
from unittest import mock

from nightdesk import clock, control, ledger, mail, notify, registers, standing, workspaces
from tests.util import TempCase

BODY = """This issue is the **decision register**.

### Things only an owner can do
| # | Action | Why it matters | Blocks |
|---|--------|----------------|--------|
| 1 | Protect `main` and `v*` tags | Evidence pack reports them unprotected | Clean evidence |

### Open decisions
| ID | Question | Decide by | Recommendation |
|----|----------|-----------|----------------|
| D-001 | Move the tag or tag v0.1.1? | The next release | Tag v0.1.1 |

### Decided
| ID | Question | Decided on | Answer |
|----|----------|------------|--------|
| D-000 | Old | 2026-01-01 | Yes |
"""


class RegistersTest(TempCase):
    def setUp(self):
        super().setUp()
        registers._cache.update(at=0.0, items=[])
        self.repo = self.tmp / "site"
        (self.repo / "web").mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin", "git@github.com:acme/site.git"], check=True)
        (self.repo / "govkit.json").write_text(json.dumps({"guardrails": {"tracker": {"enabled": True, "issues": {"register": 7}}}}))
        with self.db as conn:
            self.site, _ = ledger.ensure_session(conn, "claude", "s1", cwd=str(self.repo / "web"), name="Site", name_source="user", turns=3)
            self.chief, _ = ledger.ensure_session(conn, "claude", "c1", cwd=str(self.tmp), name="Chief", name_source="user", turns=3)
        standing.add(self.db, "claude", "c1", "Chief", str(self.tmp), role="chief")

    def test_parse_reads_only_the_open_tables(self):
        p = registers.parse(BODY)
        self.assertEqual(p["actions"], [{"num": "1", "action": "Protect `main` and `v*` tags",
                                         "why": "Evidence pack reports them unprotected", "blocks": "Clean evidence"}])
        self.assertEqual([d["id"] for d in p["decisions"]], ["D-001"])                  # Decided is not open
        self.assertEqual(registers.parse("no tables here"), {"actions": [], "decisions": []})

    def test_discover_finds_the_register_from_a_subfolder_of_the_repo(self):
        found = registers.discover(self.db)
        self.assertEqual([(f["repo"], f["issue"], f["project"]) for f in found], [("acme/site", 7, "site")])

    def load(self):
        with mock.patch.object(registers, "fetch", lambda e: {**e, "url": "u", "error": None, **registers.parse(BODY)}):
            return registers.refresh(self.db, force=True)

    def test_a_decision_goes_to_the_projects_session_with_the_edit_to_make(self):
        self.load()
        out = registers.answer(self.db, "acme/site", 7, "D-001", "Tag v0.1.1", "decision")
        self.assertEqual(out["to"], "Site")
        m = self.db.query("SELECT * FROM messages ORDER BY id DESC LIMIT 1")[0]
        self.assertEqual((m["to_session_id"], m["sender"]), (self.site, "owner"))
        self.assertIn("The owner's decision: Tag v0.1.1", m["text"])
        self.assertIn("gh issue edit 7 --repo acme/site", m["text"])

    def test_a_chat_asks_the_projects_session_to_answer_on_the_whiteboard(self):
        self.load()
        for item in ("1", "D-001"):                                       # an owner's action or a decision
            out = registers.answer(self.db, "acme/site", 7, item, "Can this wait a week?", "chat")
            self.assertEqual((out["to"], out["session_id"]), ("Site", self.site))
            m = self.db.query("SELECT * FROM messages ORDER BY id DESC LIMIT 1")[0]
            self.assertIn("The owner: Can this wait a week?", m["text"])
            self.assertIn("not a decision", m["text"])
            self.assertIn(" board note ", m["text"])
            self.assertIn("issue #7 of acme/site", m["text"])
        self.assertIn("Item: Protect `main`", self.db.query("SELECT text FROM messages ORDER BY id LIMIT 1")[0][0])
        with self.assertRaises(control.Refused):
            registers.answer(self.db, "acme/site", 7, "1", "   ", "chat")       # a chat needs words

    def test_with_no_session_in_the_project_the_chief_records_it(self):
        w = workspaces.create(self.db, "Work")["id"]                        # a filed project stays listed
        self.db.conn.execute("INSERT INTO projects(cwd, workspace_id, created_at) VALUES (?,?,'t')", (str(self.repo / "web"), w))
        self.db.conn.execute("UPDATE sessions SET status='ended' WHERE session_id=?", (self.site,)); self.db.conn.commit()
        self.load()
        self.assertEqual(registers.answer(self.db, "acme/site", 7, "1", "", "action")["to"], "Chief")

    def test_refusals(self):
        self.load()
        for args in (("acme/other", 7, "D-001", "x", "decision"), ("acme/site", 7, "D-999", "x", "decision"),
                     ("acme/site", 7, "D-001", "  ", "decision")):
            with self.assertRaises(control.Refused, msg=args):
                registers.answer(self.db, *args)

    def test_one_notification_per_new_decision_after_the_first_look(self):
        ch = mock.MagicMock(); ch.name = "f"; ch.configured.return_value = True; ch.send.return_value = (1, "")
        clock.update_settings(self.db, {"quiet": "0"})
        self.load()
        with mock.patch.object(notify, "CHANNELS", [ch]):
            self.assertEqual(notify.registers(self.db), 0)                    # first look: what is there is not news
            registers._cache["items"][0]["decisions"].append({"id": "D-002", "question": "Rename it?", "decide_by": "", "recommendation": ""})
            self.assertEqual(notify.registers(self.db), 1)
            self.assertEqual(ch.send.call_args[0][1:3], ("site: a decision for you", "D-002 Rename it?"))
            self.assertEqual(notify.registers(self.db), 0)
