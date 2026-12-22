"""The scene in the sky, by name (owner, 2026-12-22): a caption when a shuffled scene arrives, the name on a tap or
hover over the sky with Keep this one or Back to shuffle, and a Now showing row in Admin > Look."""
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


class SceneTagTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        js = (REPO / "web/static/app.js").read_text()
        cls.tag = js[js.index("const sceneTag = {"):js.index("sceneTag.init();")]
        cls.now = js[js.index("function sceneNow()"):js.index("const sceneTag = {")]
        cls.js = js
        cls.css = (REPO / "web/static/app.css").read_text()

    def test_season_js_reports_every_draw(self):
        s = (REPO / "web/static/season.js").read_text()
        draw = s[s.index("  draw(forceId) {"):s.index("if (!def) return;")]
        self.assertIn("if (window.NIGHTDESK_ON_SCENE) window.NIGHTDESK_ON_SCENE(Season.shown);", draw)   # before any return
        self.assertIn("window.NIGHTDESK_ON_SCENE = sceneTag.drawn;", self.tag)

    def test_a_caption_only_when_shuffling_brings_a_new_scene(self):
        drawn = self.tag[self.tag.index("drawn(id) {"):self.tag.index("init() {")]
        for need in ("was && id && id !== was", "wasShuffle", 'mode === "shuffle"', 'dataset.motion !== "off"'):
            self.assertIn(need, drawn)
        self.assertIn("setTimeout(sceneTag.hide, 4000)", self.tag)          # a caption goes away by itself

    def test_the_name_and_for_how_long(self):
        for need in ('"as you picked, until "', '"until "', "S.slotEnd(Date.now())", '"today\'s season"', '"pinned"'):
            self.assertIn(need, self.now)

    def test_keep_pins_it_and_back_resumes_shuffle(self):
        self.assertIn('"Keep this one"', self.tag)
        self.assertIn('setLook("seasonal", info.id)', self.tag)
        self.assertIn('setLook("seasonal", "shuffle")', self.tag)
        self.assertIn("e.stopPropagation()", self.tag)                      # the tap on a button does not close the tag
        # setLook saves for every device, like Admin's own buttons
        fn = self.js[self.js.index("function setLook("):self.js.index("function sceneNow()")]
        self.assertIn('post("/api/look", { [k]: v })', fn)
        self.assertIn("const set = (k, v) => setLook(k, v);", self.js)

    def test_signed_in_only_and_never_wider_than_the_page(self):
        self.assertIn('if ($("app").hidden) return;', self.tag)
        rule = re.search(r"\.scenetag \{([^}]*)\}", self.css).group(1)
        for need in ("max-width: calc(100% - 20px)", "min-width: 0", "pointer-events: none", "opacity: 0"):
            self.assertIn(need, rule)
        self.assertIn(".scenetag.open { pointer-events: auto; }", self.css)

    def test_admin_says_what_is_showing_in_every_mode(self):
        self.assertIn('row("Now showing"', self.js)
        self.assertIn('"Nothing: seasons are off."', self.js)


if __name__ == "__main__":
    unittest.main()
