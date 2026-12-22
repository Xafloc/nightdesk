"""A first visit (feedback, 2026-12-22): with no chief and nothing on the board the page opens on Now, not an empty
Chief board; the README's install steps include the chief, and Try it and Install come before the theme pictures."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from nightdesk import board, ledger, standing
from nightdesk.db import DB
from tests.util import TempCase

REPO = Path(__file__).resolve().parent.parent
JS = (REPO / "web/static/app.js").read_text()


def board_lists():
    m = re.search(r"const BOARD_LISTS = \[([^\]]*)\];", JS)
    return re.findall(r'"([a-z_]+)"', m.group(1))


class EmptyBoardTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")

    def test_the_page_checks_every_list_the_board_has(self):
        v = board.view(self.db)
        lists = {k for k, x in v.items() if isinstance(x, list)} - {"days"}
        self.assertEqual(set(board_lists()), lists)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_empty_only_without_a_chief_and_without_lines(self):
        fn = JS[JS.index("const BOARD_LISTS"):JS.index("function emptyBoard")]
        fn += re.search(r"function emptyBoard\(v\) \{.*\}\n", JS).group(0)
        views = [board.view(self.db)]
        with self.db as conn:
            chief, _ = ledger.ensure_session(conn, "claude", "chief-conv-9", name="Chief", name_source="user", turns=1)
        standing.add(self.db, "claude", "chief-conv-9", "Chief", str(self.tmp), role="chief")
        views.append(board.view(self.db))                                  # a chief, nothing on the board
        script = fn + "const vs = JSON.parse(require('fs').readFileSync(0, 'utf8'));" \
                      "console.log(JSON.stringify(vs.map(emptyBoard)));"
        line = dict(views[0], notes=[{"id": 1}])                           # no chief, one note
        out = subprocess.run(["node", "-e", script], input=json.dumps(views + [line], default=str),
                             capture_output=True, text=True, check=True).stdout
        self.assertEqual(json.loads(out), [True, False, False])


class LandingTest(unittest.TestCase):
    def test_the_move_to_now_is_never_saved(self):
        read = JS[JS.index("async function refreshBoard()"):JS.index("async function loadBoard()")]
        self.assertIn('if (state.tab === "chief" && emptyBoard(v)) { state.tab = "sprint";', read)
        self.assertNotIn("goTab(", read)                                   # goTab would save Now as the landing
        self.assertIn('firstLook: !LANDING.includes(localStorage.getItem("nightdesk.tab"))', JS)

    def test_a_link_or_a_click_ends_the_first_look(self):
        go = JS[JS.index("function goTab("):JS.index("function drawUsage(")]
        self.assertIn("state.firstLook = false;", go)
        self.assertIn("{ state.tab = fromHash; state.firstLook = false; }", JS)


class ReadmeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = (REPO / "README.md").read_text()

    def test_the_install_steps_include_the_chief(self):
        steps = self.readme[self.readme.index("## Install"):self.readme.index("### Reaching it")]
        self.assertIn("nd desk chief --install", steps)
        self.assertIn("then offers the chief", steps)

    def test_try_and_install_come_before_the_theme_pictures(self):
        first_theme = self.readme.index("docs/screenshots/seasons.png")
        self.assertLess(self.readme.index("## Try the demo"), first_theme)
        self.assertLess(self.readme.index("## Install"), first_theme)
        self.assertNotIn("without installing anything", self.readme)
        themes = self.readme[self.readme.rindex("<details>", 0, first_theme):]
        self.assertLess(themes.index("galactica.png"), themes.index("</details>"))

    def test_the_spec_says_what_is_built(self):
        spec = (REPO / "SPEC.md").read_text()
        self.assertNotIn("Nothing is built", spec)
        self.assertIn("Linux machine or Mac", spec[:600])


if __name__ == "__main__":
    unittest.main()
