"""Picking a scene while Shuffle is on shows it until the next change, and shuffling carries on (owner, item 490)."""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

SCRIPT = r"""
const fs = require("fs"), noop = () => {}, store = {};
global.window = {}; global.setInterval = noop;
global.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); } };
global.document = { createElement: () => ({ getContext: () => ({ fillRect: noop }), toDataURL: () => "" }),
  documentElement: { dataset: {} }, querySelector: () => null, querySelectorAll: () => [],
  getElementById: () => null, addEventListener: noop, hidden: false };
(0, eval)(fs.readFileSync("web/static/packs.js", "utf8"));
(0, eval)(fs.readFileSync("web/static/season.js", "utf8") + "\n;globalThis.__Season = Season;");
const Season = __Season, out = {};
document.documentElement.dataset.season = "shuffle";   // after loading: a load draws, and there is no page here
store["nightdesk.shuffle_every"] = "60";
const t = Date.UTC(2027, 2, 3, 10, 20);                  // 20 minutes into an hour's slot
const end = Season.slotEnd(t), slot = Season.slot(t);
out.endInSlot = Season.slot(end - 1) === slot && Season.slot(end) === slot + 1;
const shuffled = Season.resolve(t), other = Object.keys(window.NIGHTDESK_SCENES).find((k) => k !== shuffled);
out.other = !!other;
store["nightdesk.shuffle_hold"] = Season.holdFor(other, t);
out.hold = store["nightdesk.shuffle_hold"];
out.holdShape = /^[a-z0-9][a-z0-9-]{0,23}$/.test(out.hold);          // what the server accepts (prefs._ID)
out.during = Season.resolve(t) === other && Season.resolve(end - 1000) === other;
out.after = Season.resolve(end + 1000) === Season.pickFor(slot + 1);    // shuffling carries on
document.documentElement.dataset.season = "on";
out.notShuffling = Season.resolve(t) !== other || other === "";          // a hold means nothing unless shuffling
document.documentElement.dataset.season = "shuffle";
store["nightdesk.shuffle_hold"] = "9999999999-nosuchscene";
out.unknown = Season.resolve(t) === shuffled;
store["nightdesk.shuffle_hold"] = "garbage";
out.garbage = Season.resolve(t) === shuffled;
store["nightdesk.shuffle_hold"] = "9999999999-winter";                 // a season, not a pack: shown too
out.season = Season.resolve(t) === "winter";
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "needs node")
class ShuffleHoldTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        r = subprocess.run(["node", "-e", SCRIPT], cwd=REPO, capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise AssertionError(r.stderr)
        cls.out = json.loads(r.stdout)

    def test_the_hold_lasts_until_the_next_change(self):
        self.assertTrue(self.out["other"])
        self.assertTrue(self.out["endInSlot"])
        self.assertTrue(self.out["during"])

    def test_shuffling_carries_on_afterwards(self):
        self.assertTrue(self.out["after"])

    def test_the_saved_value_is_one_the_server_accepts(self):
        self.assertTrue(self.out["holdShape"], self.out["hold"])

    def test_a_bad_or_unknown_hold_is_ignored(self):
        self.assertTrue(self.out["unknown"])
        self.assertTrue(self.out["garbage"])
        self.assertTrue(self.out["notShuffling"])
        self.assertTrue(self.out["season"])

    def test_the_page_holds_while_shuffling_and_says_when_a_scene_is_pinned(self):
        js = (REPO / "web/static/app.js").read_text()
        fn = js[js.index("const shuffling = seasonal"):js.index("Choose Shuffle scenes to rotate again.")]
        self.assertIn('if (!shuffling) return set("seasonal", k);', fn)          # not shuffling: a pick pins, as before
        self.assertIn('post("/api/look", { shuffle_hold: v })', fn)              # every device shows the pick
        self.assertIn("window.Season.take(k)", fn)
        self.assertNotIn('set("shuffle_hold"', fn)                               # set() would redraw with no takeover


if __name__ == "__main__":
    unittest.main()
