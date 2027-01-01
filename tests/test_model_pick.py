"""Models are picked from dropdowns, never typed (owner: "make it fool proof"): each agent's own list, each model's
own efforts (Grok lists them per model), and a saved value kept even when the list no longer has it."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

JS = (Path(__file__).resolve().parent.parent / "web" / "static" / "app.js").read_text()

DOM = r"""
class Node {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.on = {}; this.style = {}; this.hidden = false; this._v = ""; }
  appendChild(c) { this.children.push(c); return c; }
  append(...cs) { cs.forEach((c) => this.appendChild(c)); }
  replaceChildren(...cs) { this.children = cs; }
  addEventListener(n, f) { (this.on[n] = this.on[n] || []).push(f); }
  fire(n) { (this.on[n] || []).forEach((f) => f()); }
  setAttribute() {}
  get options() { return this.children.filter((c) => c.tagName === "OPTION"); }
  get value() { return this._v; }
  set value(v) { this._v = this.tagName === "SELECT" ? (this.options.some((o) => o.value === v) ? v : "") : v; }
}
function el(tag, cls, text) { const n = new Node(tag); if (text !== undefined) n.textContent = text; return n; }
const opts = (s) => s.options.map((o) => [o.value, o.textContent]);
"""

RUN = r"""
const am = {
  claude: { models: ["claude-opus-5-6", "opus"], labels: { "claude-opus-5-6": "opus-5-6" }, efforts: ["low", "high", "max"] },
  grok: { models: ["grok-4.7", "grok-4.5"], labels: { "grok-4.7": "Grok 4.7", "grok-4.5": "Grok 4.5" }, efforts: ["low", "medium", "high", "xhigh"],
          per_model: { "grok-4.7": ["low", "medium", "high", "xhigh"], "grok-4.5": ["low", "medium", "high"] },
          default_effort: { "grok-4.7": "high", "grok-4.5": "high" } },
  blind: { models: [], labels: {}, efforts: [] } };
const out = {};
let seen = null;
const p = modelPick(am, { provider: "grok", model: "grok-4.7", effort: "xhigh" }, (v) => { seen = v; });
const [ag, mi, es] = p.children;
out.kinds = [ag.tagName, mi.tagName, es.tagName];
out.models = opts(mi); out.efforts = opts(es); out.choice = p.choice();
mi.value = "grok-4.5"; mi.fire("change"); const es2 = p.children[2];
out.after = { efforts: opts(es2), effort: es2.value, choice: p.choice(), seen };
ag.value = "blind"; ag.fire("change");
out.blind = { kind: p.children[1].tagName, choice: p.choice(), effortHidden: p.children[2].hidden };
const kept = modelPick(am, { provider: "grok", model: "grok-9", effort: null }, null);
out.kept = { models: opts(kept.children[1]), choice: kept.choice() };
const none = modelPick(am, null, null, { start: "claude" });
out.none = { agent: none.children[0].value, choice: none.choice(), first: opts(none.children[1])[0] };
console.log(JSON.stringify(out));
"""


class ModelPick(unittest.TestCase):
    def fn(self):
        return re.search(r"const modelLabel = .*?\n(?=function projectTier)", JS, re.S).group(0)

    @unittest.skipUnless(shutil.which("node"), "node not installed")
    def test_dropdowns_offer_each_models_own_efforts(self):
        out = subprocess.run(["node", "-e", DOM + self.fn() + RUN], capture_output=True, text=True, check=True)
        r = json.loads(out.stdout)
        self.assertEqual(r["kinds"], ["SELECT", "SELECT", "SELECT"])             # nothing typed
        self.assertEqual(r["models"], [["", "Pick a model…"], ["grok-4.7", "Grok 4.7 · grok-4.7"], ["grok-4.5", "Grok 4.5 · grok-4.5"]])
        self.assertEqual(r["efforts"][0], ["", "Its default effort (high)"])
        self.assertEqual([v for v, _ in r["efforts"]], ["", "low", "medium", "high", "xhigh"])
        self.assertEqual(r["choice"], "grok:grok-4.7 xhigh")
        # Grok 4.5 takes no xhigh: it is not offered, and the choice drops it rather than keep one Grok would refuse
        self.assertEqual([v for v, _ in r["after"]["efforts"]], ["", "low", "medium", "high"])
        self.assertEqual(r["after"]["choice"], "grok:grok-4.5")
        self.assertEqual(r["after"]["seen"], "grok:grok-4.5")
        # a list that cannot be read: typing, said in its title; an empty box saves nothing
        self.assertEqual(r["blind"], {"kind": "INPUT", "choice": "", "effortHidden": True})
        # a saved model the list no longer has stays, marked, so a redraw never drops it
        self.assertIn(["grok-9", "grok-9 (not listed now)"], r["kept"]["models"])
        self.assertEqual(r["kept"]["choice"], "grok:grok-9")
        self.assertEqual(r["none"], {"agent": "claude", "choice": "", "first": ["", "Pick a model…"]})

    def test_admin_tier_lines_use_the_same_dropdowns(self):
        self.assertIn("const mi = modelField(a, m0 || \"\", prov), es = effortField(a, m0 || \"\", e0 || \"\");", JS)
        self.assertNotIn("claudemodels", JS)
        self.assertNotIn('mi.placeholder = "model";', JS)

    def test_the_card_says_what_each_choice_means(self):
        for words in ("Admin's choice", "Default", "Light to Premium", "Exact model…"):
            self.assertIn(f'["{words}", ', JS)
        self.assertIn("c.tier_lines", JS)


if __name__ == "__main__":
    unittest.main()
