"""Release entries (owner, item 514): each version's CHANGELOG section, with links to files made absolute."""
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("release_notes", REPO / "scripts/release_notes.py")
rn = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rn)
TEXT = """# Changelog

## 0.2.1

- **Two.** See [SPEC.md](SPEC.md) and [the site](https://example.com) and [below](#x).

## 0.2.0 (first public release)

- One.

## 0.1.9
"""


class NotesTest(unittest.TestCase):
    def test_a_section_up_to_the_next_heading(self):
        self.assertTrue(rn.notes(TEXT, "0.2.1").startswith("- **Two.**"))
        self.assertEqual(rn.notes(TEXT, "0.2.0"), "- One.")             # a suffix after the version is allowed

    def test_missing_or_empty_is_none(self):
        self.assertIsNone(rn.notes(TEXT, "0.3.0"))
        self.assertIsNone(rn.notes(TEXT, "0.1.9"))
        self.assertIsNone(rn.notes(TEXT, "0.2"))                         # never a prefix of another version

    def test_file_links_point_at_the_tag(self):
        out = rn.absolute(rn.notes(TEXT, "0.2.1"), "https://github.com/o/r/", "v0.2.1")
        self.assertIn("[SPEC.md](https://github.com/o/r/blob/v0.2.1/SPEC.md)", out)
        self.assertIn("(https://example.com)", out)
        self.assertIn("(#x)", out)

    def test_every_tag_has_notes(self):
        tags = subprocess.run(["git", "tag", "-l", "v*"], cwd=REPO, capture_output=True, text=True).stdout.split()
        text = (REPO / "CHANGELOG.md").read_text()
        self.assertEqual([t for t in tags if not rn.notes(text, t[1:])], [])

    def test_the_cli_exits_1_without_notes(self):
        r = subprocess.run([sys.executable, str(REPO / "scripts/release_notes.py"), "9.9.9"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)


if __name__ == "__main__":
    unittest.main()
