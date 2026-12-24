"""A project card's checks (docs/UPKEEP.md sections 1 and 4): verify skills, product/design/security documents and
the threat-model flag. Read from disk when the card is read; presence only."""
from nightdesk import cards, ledger
from tests.util import TempCase


def write(path, text="x\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class CardChecksTest(TempCase):
    def setUp(self):
        super().setUp()
        self.proj = self.tmp / "orchard"
        (self.proj / ".git").mkdir(parents=True)
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, name, created_at) VALUES (?,?,?)",
                         (str(self.proj), None, ledger.now_iso()))

    def test_verify_skills_are_found_at_the_top_and_nested_top_first(self):
        write(self.proj / "packages" / "api" / ".claude" / "skills" / "verify" / "SKILL.md")
        write(self.proj / ".claude" / "skills" / "verify" / "SKILL.md")
        write(self.proj / "node_modules" / "dep" / ".claude" / "skills" / "verify" / "SKILL.md")   # never ours
        write(self.proj / ".claude" / "skills" / "deploy" / "SKILL.md")                            # another skill
        self.assertEqual(cards.verify_skills(self.proj),
                         [".claude/skills/verify/SKILL.md", "packages/api/.claude/skills/verify/SKILL.md"])

    def test_no_verify_skill_and_no_folder(self):
        self.assertEqual(cards.verify_skills(self.proj), [])
        self.assertEqual(cards.verify_skills(None), [])

    def test_a_linked_skill_is_not_followed(self):
        outside = self.tmp / "elsewhere" / ".claude" / "skills" / "verify" / "SKILL.md"
        write(outside)
        (self.proj / "linked").symlink_to(self.tmp / "elsewhere")
        self.assertEqual(cards.verify_skills(self.proj), [])

    def test_docs_from_docs_folder_then_top_and_missing_shown_as_missing(self):
        write(self.proj / "docs" / "PRODUCT.md", "# Product\n\nA ledger for a small orchard.\n")
        write(self.proj / "DESIGN.md", "# Design\n\nOne page, no build step.\n")
        d = cards.project_docs(self.proj)
        got = {x["name"]: (x["path"], x["text"]) for x in d["docs"]}
        self.assertEqual(got["PRODUCT"], ("docs/PRODUCT.md", "A ledger for a small orchard."))
        self.assertEqual(got["DESIGN"], ("DESIGN.md", "One page, no build step."))
        self.assertEqual(got["SECURITY"], (None, ""))
        self.assertIsNone(d["threat_model"])

    def test_threat_model_is_a_heading_that_names_threats(self):
        write(self.proj / "SECURITY.md", "# Security\n\nReport problems by mail.\n")
        self.assertFalse(cards.project_docs(self.proj)["threat_model"])
        write(self.proj / "SECURITY.md", "# Security\n\n## What it does not protect against\n\nA stolen laptop.\n")
        self.assertTrue(cards.project_docs(self.proj)["threat_model"])
        write(self.proj / "SECURITY.md", "# Security\n\n## Threat model\n")
        self.assertTrue(cards.project_docs(self.proj)["threat_model"])
        write(self.proj / "SECURITY.md", "# Security\n\nThe threat model is elsewhere.\n")   # prose, not a heading
        self.assertFalse(cards.project_docs(self.proj)["threat_model"])

    def test_the_card_and_its_text_carry_the_checks(self):
        write(self.proj / "docs" / "SECURITY.md", "# Security\n\nPlain.\n")
        c = cards.card(self.db, cwd=str(self.proj))
        self.assertEqual(c["verify"], [])
        self.assertFalse(c["threat_model"])
        text = "\n".join(cards.lines(c))
        self.assertIn("Verify skill: none", text)
        self.assertIn("missing PRODUCT, DESIGN", text)
        self.assertIn("No threat model: SECURITY.md has no section", text)
