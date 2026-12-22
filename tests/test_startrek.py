"""The Star Trek theme and season: every sprite (drawn and generated) in the palette, away teams visible with
Motion off, the tribble heap, warp and cloak, red alert, and its day."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# season.js run under node with just enough of a page to load it; S and Pixel are handed out at the end.
SCRIPT = r"""
const fs = require("fs"), noop = () => {};
global.window = {}; global.localStorage = { getItem: () => null }; global.setInterval = noop;
global.document = { createElement: () => ({ getContext: () => ({ fillRect: noop }), toDataURL: () => "" }),
  documentElement: { dataset: {} }, querySelector: () => null, querySelectorAll: () => [], getElementById: () => null,
  addEventListener: noop, hidden: false };
(0, eval)(fs.readFileSync("web/static/packs.js", "utf8"));
(0, eval)(fs.readFileSync("web/static/season.js", "utf8") + "\n;globalThis.__S = S; globalThis.__P = Pixel; globalThis.__Z = Season;");
const S = __S, P = __P, scene = window.NIGHTDESK_SCENES.startrek, out = { bad: [], missing: [], ragged: [] };
const pal = new Set(Object.keys(P.PAL));
for (const [k, frames] of Object.entries(S)) frames.forEach((f) => f.forEach((r) => [...r].forEach((c) => {
  if (c !== "." && !pal.has(c)) out.bad.push(k + ":" + c); })));
for (const a of [].concat(scene.sky, scene.street, scene.deco)) if (!(a.s in S)) out.missing.push(a.s);
out.beamFrames = [S.awayclassic.length, S.awaynext.length, S.awaystation.length];
out.firstShowsTeam = [S.awayclassic, S.awaynext, S.awaystation].every((f) => f[0].join("").replace(/\./g, "").length > 40);
out.someBlank = [S.awayclassic, S.awaynext, S.awaystation].every((f) => f.some((fr) => !/[^.]/.test(fr.join(""))));
out.firing = [S.awayclassic, S.awaynext, S.awaystation].map((f) => [0, 1, 2, 3].map((i) => f[i].join("").includes("o")));
const heap = (n) => P.pile(S.tribble, n, scene.street.find((a) => a.pile).pile);
out.heap = [1, 6, 7, 12].map((n) => { const h = heap(n); return [h[0].length, h.length]; });   // [rows, frames]
const sizes = []; const real = Date.prototype.getHours;
for (let hr = 0; hr < 24; hr++) { Date.prototype.getHours = () => hr; sizes.push(__Z.heapSize()); }
Date.prototype.getHours = real; out.sizes = sizes;
out.where = ["starwars", "startrek"].map((k) => [k in window.NIGHTDESK_SEASONS, k in window.NIGHTDESK_SCENES,
  window.NIGHTDESK_SCENES[k].champ in S, window.NIGHTDESK_SCENES[k].shot in P.PAL]);
out.packs = Object.keys(window.NIGHTDESK_SCENES).length;
out.foe = S.hostile && S.hostile.length;
out.flags = { warp: scene.sky.filter((a) => a.warp).map((a) => a.s), cloak: scene.sky.filter((a) => a.cloak).map((a) => a.s) };
console.log(JSON.stringify(out));
"""


class StarTrekTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node is not installed")
        r = subprocess.run([node, "-e", SCRIPT], cwd=REPO, capture_output=True, text=True, timeout=30)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    def test_every_sprite_drawn_or_generated_uses_only_the_palette(self):
        self.assertEqual(self.out["bad"], [])
        self.assertEqual(self.out["missing"], [])

    def test_away_teams_stand_in_frame_zero_and_fire_in_frames_two_and_three(self):
        self.assertEqual(self.out["beamFrames"], [10, 10, 10])
        self.assertTrue(self.out["firstShowsTeam"])          # Motion off shows frame 0: the team, not empty street
        self.assertTrue(self.out["someBlank"])               # frame 9: beamed out
        self.assertEqual(self.out["firing"], [[False, False, True, True]] * 3)

    def test_away_teams_beam_in_somewhere_new_and_stop_with_the_scene(self):
        js = (REPO / "web/static/season.js").read_text()
        away = js[js.index("Season.away = async function"):js.index("window.Season = Season;")]
        self.assertIn("x = 6 + R() *", away)                 # a new spot every round
        self.assertIn("while (e.isConnected)", away)         # a redrawn scene ends the loop
        self.assertIn("foe.remove()", away)                  # the alien does not pile up
        self.assertIn("if (a.away && !still) Season.away(", js)   # never with Motion off

    def test_the_tribbles_multiply_through_the_day(self):
        sizes = self.out["sizes"]
        self.assertEqual((sizes[0], sizes[23]), (1, 12))
        self.assertEqual(sizes, sorted(sizes))
        heights = [h[0] for h in self.out["heap"]]
        self.assertEqual(heights[0], heights[1])             # six fit on the ground
        self.assertGreater(heights[2], heights[1])           # the seventh climbs on top
        self.assertTrue(all(h[1] == 2 for h in self.out["heap"]))   # two frames: the heap wriggles

    def test_the_franchises_are_scenes_not_seasons(self):
        # Listed under Scenes and shuffled with the packs (a champion and a shot each), never under Show one now.
        self.assertEqual(self.out["where"], [[False, True, True, True]] * 2)
        self.assertGreaterEqual(self.out["packs"], 27)
        self.assertEqual(self.out["foe"], 2)                 # their own alien, not the Alien Invasion pack's
        app = (REPO / "web/static/app.js").read_text()
        self.assertIn("|| scenes[T.season(new Date())]", app)   # the calendar still names them on their day

    def test_a_ship_goes_to_warp_and_a_bird_of_prey_cloaks(self):
        self.assertEqual(self.out["flags"], {"warp": ["enterprised"], "cloak": ["birdofprey"]})
        css = (REPO / "web/static/app.css").read_text()
        for k in ("@keyframes warp", "@keyframes streak", "@keyframes cloak", ".season .fly.warp {", ".season .fly.cloak {"):
            self.assertIn(k, css)
        js = (REPO / "web/static/season.js").read_text()
        self.assertIn('(a.warp ? " warp" : "")', js)
        self.assertIn('(a.cloak ? " cloak" : "")', js)

    def test_the_theme_is_listed_with_its_day_and_red_alert(self):
        theme = (REPO / "web/static/theme.js").read_text()
        self.assertIn('{ id: "startrek", label: "Star Trek", swatch: "#ff9900" }', theme)
        self.assertIn('if (m === 9 && day === 8) return "startrek";', theme)
        self.assertLess(theme.index('return "startrek"'), theme.index('return "halloween"'))   # before autumn takes September
        css = (REPO / "web/static/themes/startrek.css").read_text()
        self.assertRegex(css, r"--wait: #ff3b30;")
        self.assertNotRegex(css, r"--bad: #ff3b30;")         # red alert is not an error
        self.assertIn(".masthead::before", css)             # the corner bar
        self.assertFalse(re.search(r"light: true", theme[theme.index('id: "startrek"'):].split("\n")[0]))

    def test_the_exception_names_star_trek(self):
        rules = (REPO / "CLAUDE.md").read_text()
        self.assertIn("Star Trek", rules)
        self.assertIn("`startrek` theme and season, September 8", rules)


if __name__ == "__main__":
    unittest.main()
