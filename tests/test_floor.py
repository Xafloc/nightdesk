"""The Night Office: heartbeat and current action per running session; the season sprites."""
import json
import os
import re
import time
from pathlib import Path

from nightdesk import floor, ledger, queries
from nightdesk.db import DB
from nightdesk.paths import REPO
from tests.util import TempCase


def tool(name, **inp):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}}


class FloorTest(TempCase):
    def test_labels_say_what_a_tool_call_does_in_a_few_words(self):
        self.assertEqual(floor.label("Bash", {"command": "npm test", "description": "Run the test suite"}), "run the test suite")
        self.assertEqual(floor.label("Bash", {"command": "API_KEY=abc npm run build --prod"}), "running npm run")
        self.assertEqual(floor.label("Edit", {"file_path": "/w/site/app.js"}), "editing app.js")
        self.assertEqual(floor.label("Write", {"file_path": "/w/new.md"}), "writing new.md")
        self.assertEqual(floor.label("Read", {"file_path": "/w/a.py"}), "reading a.py")
        self.assertEqual(floor.label("WebSearch", {"query": "x"}), "searching the web")
        self.assertEqual(floor.label("mcp__claude-in-chrome__navigate", {}), "using the browser")
        self.assertEqual(floor.label("mcp__github__create_pr", {}), "using github")
        self.assertEqual(floor.label("Bash", {}), "running a command")
        self.assertLessEqual(len(floor.label("Bash", {"description": "x" * 200})), 40)

    def test_last_action_reads_the_end_of_the_transcript_and_never_guesses(self):
        t = self.tmp / "t.jsonl"
        t.write_text("\n".join(json.dumps(e) for e in [
            {"type": "user", "message": {"content": "go"}}, tool("Read", file_path="/a/b.py"), tool("Edit", file_path="/a/b.py"),
            {"type": "user", "message": {"content": [{"type": "tool_result"}]}}]) + "\n")
        self.assertEqual(floor.last_action(str(t)), "editing b.py")
        with t.open("a") as f:
            f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Done."}]}}) + "\nnot json\n")
        os.utime(t, (time.time() + 5, time.time() + 5))
        self.assertEqual(floor.last_action(str(t)), "writing")
        t.write_text("garbage\n{\"type\": \"user\"}\n")
        os.utime(t, (time.time() + 9, time.time() + 9))
        self.assertIsNone(floor.last_action(str(t)))
        self.assertIsNone(floor.last_action(str(self.tmp / "missing.jsonl")))

    def test_enrich_adds_beat_doing_and_parent_to_live_sessions(self):
        t = self.tmp / "s.jsonl"
        t.write_text(json.dumps(tool("Bash", command="pytest", description="Run tests")) + "\n")
        with self.db as conn:
            boss, _ = ledger.ensure_session(conn, "claude", "boss-1", name="Boss", name_source="user", turns=1)
            sid, _ = ledger.ensure_session(conn, "claude", "w-1", name="Worker", name_source="user", turns=1,
                                           transcript_path=str(t), cwd=str(self.tmp))
            conn.execute("UPDATE sessions SET status='live', activity='working', parent_session_id=? WHERE session_id=?", (boss, sid))
            conn.execute("UPDATE sessions SET status='live', activity='idle' WHERE session_id=?", (boss,))
        live = floor.enrich(self.db, queries.live_summary(self.db)["live"], now=os.stat(t).st_mtime + 3)
        w = next(s for s in live if s["session_id"] == sid)
        self.assertEqual((w["beat"], w["doing"], w["parent"]), (3.0, "run tests", boss))
        b = next(s for s in live if s["session_id"] == boss)
        self.assertEqual((b["beat"], b["doing"]), (None, None))          # no transcript: unknown, not 0


class SpriteTest(TempCase):
    def test_every_sprite_uses_only_its_palette(self):
        src = (REPO / "web/static/season.js").read_text()
        pal = set(re.findall(r"\b([a-zA-Z]): \"#[0-9a-f]{6}\"", src[src.index("PAL: {"):src.index("},", src.index("PAL: {"))]))
        rows = re.findall(r'"([.a-zA-Z]{5,})"', src[src.index("const S = {}"):src.index("// ---- the seasons")])
        self.assertGreater(len(rows), 100)
        bad = {c for r in rows for c in r if c != "." and c not in pal}
        self.assertEqual(bad, set())
        for sid in re.findall(r"^  (\w+): \{ label:", src, re.M):           # every season has a label and a calendar day
            self.assertIn(f'"{sid}"', (REPO / "web/static/theme.js").read_text(), sid)


class ScenePackTest(TempCase):
    """Scene packs (web/static/packs.js): every sprite in the palette, every scene drawable and able to fight."""

    def test_every_pack_is_drawable_and_can_fight(self):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        script = r"""
        const fs = require("fs"); global.window = {}; global.document = { createElement: () => ({}) };
        eval(fs.readFileSync("web/static/packs.js", "utf8"));
        const season = fs.readFileSync("web/static/season.js", "utf8");
        const pal = new Set([...season.slice(season.indexOf("PAL: {"), season.indexOf("},", season.indexOf("PAL: {"))).matchAll(/\b([a-zA-Z]): "#[0-9a-f]{6}"/g)].map((m) => m[1]));
        const seasonSprites = new Set([...season.matchAll(/^S\.(\w+) =/gm)].map((m) => m[1]));
        const { sprites, scenes } = window.NIGHTDESK_PACKS, out = { bad: [], missing: [], packs: Object.keys(scenes).length };
        for (const [k, frames] of Object.entries(sprites))
          frames.forEach((f) => f.forEach((r) => [...r].forEach((c) => { if (c !== "." && !pal.has(c)) out.bad.push(k + ":" + c); })));
        const has = (s) => s in sprites || seasonSprites.has(s);
        for (const [id, d] of Object.entries(scenes)) {
          if (!d.label || !has(d.champ) || !pal.has(d.shot)) out.missing.push(id + " label/champ/shot");
          [].concat(d.sky || [], d.street || [], d.deco || [], d.fall ? [d.fall] : [], d.rise ? [d.rise] : [])
            .forEach((a) => { if (!has(a.s)) out.missing.push(id + ":" + a.s); });
        }
        console.log(JSON.stringify(out));
        """
        r = subprocess.run([node, "-e", script], cwd=REPO, capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(out["bad"], [])
        self.assertEqual(out["missing"], [])
        self.assertGreaterEqual(out["packs"], 25)

    def test_shuffle_is_the_same_everywhere_and_the_battle_respects_motion_off(self):
        src = (REPO / "web/static/season.js").read_text()
        pick = src[src.index("  pickFor(slot)"):src.index("  resolve(now)")]
        self.assertNotIn("Math.random", pick)                    # from the time alone: every device agrees
        self.assertIn("[15, 60, 240, 1440]", src)
        tick = src[src.index("  tick()"):src.index("  preview()")]
        self.assertIn('dataset.motion !== "off"', tick)          # Motion off: the scene simply changes
        self.assertIn("document.hidden", tick)                    # no battle nobody can see
        self.assertIn('<script src="/static/packs.js"></script>\n<script src="/static/season.js"></script>',
                      (REPO / "web/index.html").read_text())      # packs load first
