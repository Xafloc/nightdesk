"""The in-page terminal scrolls with a finger (owner, iOS): a drag becomes wheel events while tmux takes the mouse."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web" / "static"
JS = (WEB / "app.js").read_text()
CSS = (WEB / "app.css").read_text()

HARNESS = r"""
class WheelEvent { constructor(type, o) { Object.assign(this, o, { type }); } }
const fired = [];
function holderOf() { const h = { on: {} }; h.addEventListener = (n, f, o) => { h.on[n] = { f, o }; }; return h; }
function touch(y) { return { touches: [{ clientX: 10, clientY: y }], prevented: false, stopped: false,
  preventDefault() { this.prevented = true; }, stopPropagation() { this.stopped = true; } }; }
function run(mode, ys) {
  fired.length = 0;
  const h = holderOf(), t = { rows: 20, modes: { mouseTrackingMode: mode }, element: {
    querySelector: () => ({ clientHeight: 340 }), dispatchEvent: (e) => fired.push([e.deltaY, e.deltaMode]) } };
  touchScroll(h, t);
  const moves = [];
  h.on.touchstart.f(touch(ys[0]));
  for (const y of ys.slice(1)) { const e = touch(y); h.on.touchmove.f(e); moves.push(e.prevented); }
  h.on.touchend.f({});
  return { fired: fired.slice(), prevented: moves, passive: h.on.touchmove.o.passive };
}
const slow = []; for (let y = 300; y >= 100; y -= 2) slow.push(y);
console.log(JSON.stringify([run("vt200", [300, 296, 280, 200, 190, 100, 300]), run("none", [300, 250, 200]), run("any", [300, 303]),
  run("drag", slow), run("drag", [300, 100])]));
"""


class TouchScroll(unittest.TestCase):
    def test_terminal_wires_it(self):
        self.assertIn("t.open(holder); fit.fit(); touchScroll(holder, t);", JS)

    def test_the_browser_never_takes_the_drag(self):
        # Under the slop nothing is prevented yet: without this, iOS can claim the gesture and cancel the touch.
        rule = re.search(r"\.termbox \{[^}]*\}", CSS).group(0)
        self.assertIn("touch-action: none", rule)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_drag_becomes_wheel_only_with_mouse_events(self):
        fn = re.search(r"const TOUCH_SLOP = \d+, ROWS_PER_NOTCH = \d+;\nfunction touchScroll\(holder, t\) \{.*?\n\}\n", JS, re.S).group(0)
        out = subprocess.run(["node", "-e", fn + HARNESS], capture_output=True, text=True, check=True)
        tracked, plain, tap, slow, fast = json.loads(out.stdout)
        # Rows are 17 px, so a notch (tmux's 5 lines) is 85 px of travel, the rest kept; up the screen = down the text.
        self.assertEqual(tracked["fired"], [[1, 1], [1, 1], [-1, 1], [-1, 1]])
        self.assertEqual(tracked["prevented"], [False, True, True, True, True, True])
        # Speed does not change the distance: 200 px is two notches whether in 2 px steps or in one move.
        self.assertEqual(slow["fired"], [[1, 1], [1, 1]])
        self.assertEqual(fast["fired"], [[1, 1], [1, 1]])
        self.assertFalse(tracked["passive"])            # preventDefault must work, or the page scrolls instead
        self.assertEqual(plain["fired"], [])             # xterm's own touch scrolling is left alone
        self.assertEqual(plain["prevented"], [False, False])
        self.assertEqual(tap["fired"], [])               # a tap is a tap


if __name__ == "__main__":
    unittest.main()
