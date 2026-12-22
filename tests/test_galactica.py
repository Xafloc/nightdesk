"""The Battlestar Galactica theme and scene: every sprite in the palette, the jump (FTL), the Centurions' sweeping
eye, the flak barrage, the firefight, action stations, and its day."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

SCRIPT = r"""
const fs = require("fs"), noop = () => {};
global.window = {}; global.localStorage = { getItem: () => null }; global.setInterval = noop;
global.document = { createElement: () => ({ getContext: () => ({ fillRect: noop }), toDataURL: () => "" }),
  documentElement: { dataset: {} }, querySelector: () => null, querySelectorAll: () => [], getElementById: () => null,
  addEventListener: noop, hidden: false };
(0, eval)(fs.readFileSync("web/static/packs.js", "utf8"));
(0, eval)(fs.readFileSync("web/static/season.js", "utf8") + "\n;globalThis.__S = S; globalThis.__P = Pixel;");
const S = __S, P = __P, scene = window.NIGHTDESK_SCENES.galactica, out = { bad: [], missing: [] };
const pal = new Set(Object.keys(P.PAL));
for (const [k, frames] of Object.entries(S)) frames.forEach((f) => f.forEach((r) => [...r].forEach((c) => {
  if (c !== "." && !pal.has(c)) out.bad.push(k + ":" + c); })));
for (const a of [].concat(scene.sky, scene.street, scene.deco)) if (!(a.s in S)) out.missing.push(a.s);
const packSprites = Object.keys(window.NIGHTDESK_PACKS.sprites);
out.clash = [].concat(scene.sky, scene.street, scene.deco).map((a) => a.s).filter((k) => packSprites.includes(k));
out.scene = [scene.label, scene.champ in S, scene.shot in P.PAL, "galactica" in window.NIGHTDESK_SEASONS];
out.ftl = scene.sky.filter((a) => a.ftl).map((a) => a.s);
out.eye = S.centurions.map((f) => f[2].indexOf("r"));                  // the lead Centurion's eye, frame by frame
out.flak = S.galactica.map((f) => f.join("").split("w").length - 1);   // bright bursts in each frame
out.firefight = S.firefight.map((f) => [f[8].includes("y"), f[8].includes("r")]);   // the line of fire
out.frames = Object.fromEntries(["galactica", "viper", "raider", "dogfight", "ftlraptor", "fleet", "basestar", "centurions",
  "firefight", "pilots"].map((k) => [k, S[k].length]));
(0, eval)(fs.readFileSync("web/static/theme.js", "utf8"));
out.heights = [];   // every street sprite's height in px; the test compares them with the room app.css leaves
for (const [id, sc] of Object.entries(Object.assign({}, window.NIGHTDESK_SEASONS, window.NIGHTDESK_SCENES)))
  for (const a of sc.street || []) out.heights.push([id + ":" + a.s, Math.max(...S[a.s].map((f) => f.length)) * a.scale]);
const T = window.NIGHTDESK_THEME;
out.days = ["2027-09-17", "2027-09-16", "2027-09-18", "2027-09-08"].map((d) => T.season(new Date(d + "T12:00:00")));
console.log(JSON.stringify(out));
"""


class GalacticaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        node = shutil.which("node")
        if not node:
            raise unittest.SkipTest("node is not installed")
        r = subprocess.run([node, "-e", SCRIPT], cwd=REPO, capture_output=True, text=True, timeout=30)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    def test_every_sprite_uses_only_the_palette(self):
        self.assertEqual(self.out["bad"], [])
        self.assertEqual(self.out["missing"], [])
        self.assertEqual(self.out["clash"], [])              # a pack's sprite of the same name would replace ours
        self.assertTrue(all(n >= 2 for n in self.out["frames"].values()), self.out["frames"])   # everything moves

    def test_every_street_sprite_fits_the_street(self):
        # The page is border-box: the street's top border is inside its height, and walkers stand above its bottom.
        css = (REPO / "web/static/app.css").read_text()
        self.assertIn("* { box-sizing: border-box; }", css)
        street = re.search(r"\.street \{([^}]*)\}", css).group(1)
        height = int(re.search(r"height: (\d+)px;", street).group(1))
        border = int(re.search(r"border-top: (\d+)px", street).group(1))
        walk = int(re.search(r"\.walkers \.walk \{ bottom: (\d+)px;", css).group(1))
        stand = int(re.search(r"\.walkers \.stand \{ bottom: (\d+)px;", css).group(1))
        room = height - border - max(walk, stand)
        self.assertEqual(room, 28)   # the tallest street sprites (Star Wars, Galactica) are 14 rows at scale 2
        tall = [f"{k}:{h}" for k, h in self.out["heights"] if h > room]
        self.assertEqual(tall, [])

    def test_it_is_a_scene_with_a_champion_and_a_shot(self):
        self.assertEqual(self.out["scene"], ["Battlestar Galactica", True, True, False])

    def test_the_battlestar_and_a_raptor_jump(self):
        self.assertEqual(self.out["ftl"], ["galactica", "ftlraptor"])
        css = (REPO / "web/static/app.css").read_text()
        for k in (".season .fly.ftl {", "@keyframes ftl", "@keyframes ftlflash"):
            self.assertIn(k, css)
        self.assertIn('(a.ftl ? " ftl" : "")', (REPO / "web/static/season.js").read_text())

    def test_the_centurions_eye_sweeps_and_the_flak_changes(self):
        eye = self.out["eye"]
        self.assertEqual(len(set(eye)), 5)                   # five places across the visor
        self.assertLess(eye[0], eye[4])                      # out to the far side, then back
        self.assertEqual(eye[1], eye[7])
        self.assertTrue(all(n > 0 for n in self.out["flak"]))
        self.assertEqual(self.out["firefight"], [[True, False], [True, False], [False, True], [False, True]])

    def test_the_theme_is_listed_with_its_day_and_action_stations(self):
        theme = (REPO / "web/static/theme.js").read_text()
        self.assertIn('{ id: "galactica", label: "Battlestar Galactica", swatch: "#e8a33d" }', theme)
        self.assertFalse(re.search(r"light: true", theme[theme.index('id: "galactica"'):].split("\n")[0]))
        self.assertEqual(self.out["days"], ["galactica", "autumn", "autumn", "startrek"])
        css = (REPO / "web/static/themes/galactica.css").read_text()
        self.assertIn("--wait: #ff3b30;", css)
        self.assertNotIn("--bad: #ff3b30;", css)
        self.assertIn("@keyframes dradis", css)
        self.assertIn("max-width: 820px", css)                # DRADIS stays off a phone's masthead

    def test_the_exception_names_battlestar_galactica(self):
        rules = (REPO / "CLAUDE.md").read_text()
        self.assertIn("Battlestar Galactica", rules)
        self.assertIn("`galactica` theme and season, September 17", rules)


if __name__ == "__main__":
    unittest.main()
