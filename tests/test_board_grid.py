"""The whiteboard is a grid of framed panels: Waiting on you spans the top, each panel scrolls inside."""
import pathlib
import re
import unittest

WEB = pathlib.Path(__file__).resolve().parent.parent / "web" / "static"


class BoardGridTest(unittest.TestCase):
    def setUp(self):
        self.css = (WEB / "app.css").read_text()
        self.js = (WEB / "app.js").read_text()

    def test_the_board_uses_the_grid_and_the_search_page_does_not(self):
        self.assertIn('el("div", "ccol cgrid")', self.js)
        self.assertNotIn('"chalk searchres"); const col = el("div", "ccol cgrid")', self.js)

    def test_sections_get_a_key_and_light_only_when_they_have_lines(self):
        self.assertIn('"csec s-" + key', self.js)
        self.assertIn('count > 0 ? " hot"', self.js)

    def test_waiting_spans_the_top_and_panels_scroll_inside(self):
        self.assertIn(".cgrid > .s-waiting-on-you { column-span: all; }", self.css)
        self.assertIn("break-inside: avoid", self.css)
        body = re.search(r"\.cgrid > \.csec > \.cbody \{([^}]*)\}", self.css).group(1)
        self.assertIn("overflow-y: auto", body)
        self.assertIn("max-height", body)

    def test_every_section_title_has_a_place(self):
        rank = re.search(r"const RANK = \[([^\]]*)\]", self.js).group(1)
        titles = ["Waiting on you", "You said you'd do", "Waiting on others", "In process", "Not released yet",
                  "In your projects' registers", "Done today", "Done", "Parked", "Draft of the day", "Rules agreed"]
        for t in titles:
            key = re.sub(r"^-|-$", "", re.sub(r"[^a-z]+", "-", t.lower()))
            self.assertIn('"' + key + '"', rank, t)

    def test_the_frame_comes_from_the_theme(self):
        rule = re.search(r"\.cgrid > \.csec \{(.*?)\}", self.css, re.S).group(1)
        self.assertIn("var(--accent)", rule)
        self.assertEqual(set(re.findall(r"#[0-9a-fA-F]{3,8}\b", rule)) - {"#000"}, set())

    def test_headers_use_the_page_type_not_handwriting(self):
        self.assertNotIn("var(--hand)", self.css)
        chead = re.search(r"\.chead \{([^}]*)\}", self.css).group(1)
        self.assertIn("var(--display)", chead)
        self.assertIn("uppercase", chead)
        self.assertIn(".csec.hot > summary .chead::before", self.css)


if __name__ == "__main__":
    unittest.main()
