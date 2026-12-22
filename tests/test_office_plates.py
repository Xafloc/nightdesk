"""The Night Office folds to name plates (owner, 2026-12-22): the bare strip of lights was unreadable, and the size
switch sat apart from what it changed. The street's summary is now the fold control, like a board panel's title."""
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HTML = (REPO / "web/index.html").read_text()
JS = (REPO / "web/static/floor.js").read_text()
CSS = (REPO / "web/static/app.css").read_text()


class PlatesTest(unittest.TestCase):
    def test_the_summary_is_the_fold_button(self):
        street = re.search(r'<div class="street" id="street">.*?</div>', HTML).group(0)
        self.assertIn('<button class="towersize" id="towersize" type="button" aria-controls="floors">', street)
        self.assertIn('<span class="streettext" id="streettext"></span></button>', street)   # the words are the button
        self.assertNotIn("smaller", JS)
        self.assertNotIn("bigger", JS)

    def test_the_chevron_and_state_follow_the_size(self):
        apply = JS[JS.index("function applySize()"):JS.index("applySize();\n})();")]
        self.assertIn('full ? "\\u25BE" : "\\u25B8"', apply)                  # the board panels' ▾ and ▸
        self.assertIn('setAttribute("aria-expanded", String(full))', apply)

    def test_folded_windows_keep_their_names(self):
        hidden = [l for l in CSS.splitlines() if l.startswith('.tower[data-size="compact"]') and "display: none" in l]
        self.assertTrue(hidden)
        self.assertFalse(any(".nm" in l for l in hidden))
        self.assertIn('.tower[data-size="compact"] .win .nm { font-size: 11px; }', CSS)
        self.assertIn('.tower[data-size="compact"] .win.waiting .winopen { border-color: var(--wait); }', CSS)

    def test_walkers_pass_behind_the_words(self):
        rule = CSS[CSS.index(".towersize {"):CSS.index("}", CSS.index(".towersize {"))]
        self.assertIn("background: inherit", rule)
        self.assertIn("z-index: 1", rule)


if __name__ == "__main__":
    unittest.main()
