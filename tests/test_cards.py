"""Project cards: built when read, the owner's note behind the sign-in, and the hook's copy."""
import json
import os
import re
import subprocess
import sys
import unittest

from starlette.testclient import TestClient

from nightdesk import auth, cards, ledger
from nightdesk.config import Settings
from nightdesk.control import Refused
from nightdesk.paths import REPO
from nightdesk.server import create_app
from tests.util import TempCase

ORIGIN = {"origin": "http://localhost"}
HOOK = REPO / "hooks" / "nightdesk_hook.py"


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"})


class Sql:
    def sql(self, q, args=()):
        with self.db as conn:
            conn.execute(q, args)


class CardTest(Sql, TempCase):
    def setUp(self):
        super().setUp()
        self.proj = self.tmp / "orchard"
        self.proj.mkdir()
        self.sql("INSERT INTO projects(cwd, name, created_at) VALUES (?,?,?)", (str(self.proj), None, ledger.now_iso()))

    def test_a_card_reads_the_opening_of_readme_and_claude_md(self):
        (self.proj / "README.md").write_text(
            "# Orchard\n\n[![ci](https://x.invalid/b.svg)](https://x.invalid)\n\nA planner for a made-up "
            "[fruit farm](https://example.invalid).\nIt tracks trees.\n\n## Install\n\nnpm i\n")
        (self.proj / "CLAUDE.md").write_text(
            "@AGENTS.md\n\n# Orchard runbook\n\nLast worked on: 2026-01-01.\n\n<!-- hidden -->\n```sh\nrm -rf /\n```\n"
            "Work on dev; main via PR.\n\n## Tests\n\nrun them\n")
        c = cards.card(self.db, "orchard")
        self.assertEqual(c["about"], [{"from": "README.md", "text": "A planner for a made-up fruit farm. It tracks trees."},
                                      {"from": "CLAUDE.md", "text": "Work on dev; main via PR."}])
        self.assertIsNone(c["git"])
        self.assertIn("Git: not a repository.", cards.lines(c))

    def test_nothing_to_read_says_so_and_the_note_comes_first(self):
        c = cards.card(self.db, cwd=str(self.proj))
        self.assertEqual(c["about"], [])
        self.assertIn("nothing says what this project is", "\n".join(cards.lines(c)))
        cards.save_note(self.db, self.data, str(self.proj), "  A farm planner.\r\nFor the made-up Orchard Co.  \n")
        text = cards.lines(cards.card(self.db, "orchard"))
        self.assertEqual(text[3:6], ["Owner's note:", "  A farm planner.", "  For the made-up Orchard Co."])

    def test_git_facts_and_a_remote_without_its_credentials(self):
        git(self.proj, "init", "-q", "-b", "dev")
        (self.proj / "a.txt").write_text("a")
        git(self.proj, "add", "a.txt")
        git(self.proj, "commit", "-q", "-m", "one")
        git(self.proj, "tag", "v1.2.3")
        git(self.proj, "remote", "add", "origin", "https://someone:ghp_secret@github.com/example/orchard.git")
        (self.proj / "govkit.json").write_text(json.dumps({"branches": {"working": "dev", "release": "main"},
                                                         "guardrails": {"tracker": {"enabled": True, "issues": {"register": 4}}}}))
        g = cards.card(self.db, "orchard")["git"]
        self.assertEqual((g["branch"], g["last_tag"], g["working"], g["release"], g["register"]), ("dev", "v1.2.3", "dev", "main", 4))
        self.assertEqual(g["remote"], "https://github.com/example/orchard.git")
        self.assertNotIn("secret", "\n".join(cards.lines(cards.card(self.db, "orchard"))))
        self.assertEqual(cards.remote_url("git@github.com:example/o.git"), "git@github.com:example/o.git")

    def test_finding_a_project_by_name_refuses_unknown_and_ambiguous(self):
        other = self.tmp / "orchard-two"
        other.mkdir()
        self.sql("INSERT INTO projects(cwd, created_at) VALUES (?,?)", (str(other), ledger.now_iso()))
        self.assertEqual(cards.card(self.db, "orchard")["cwd"], str(self.proj))       # an exact folder name wins
        with self.assertRaisesRegex(Refused, "matches 2 projects"):
            cards.card(self.db, "orch")
        with self.assertRaisesRegex(Refused, "No project matches"):
            cards.card(self.db, "pear")

    def test_the_note_is_bounded_and_the_hook_copy_follows_it(self):
        with self.assertRaisesRegex(Refused, "under 2000"):
            cards.save_note(self.db, self.data, str(self.proj), "x" * 2001)
        with self.assertRaisesRegex(Refused, "does not know"):
            cards.save_note(self.db, self.data, str(self.tmp / "nowhere"), "hi")
        f = self.data / "cards" / (cards.key_of(str(self.proj)) + ".txt")
        cards.save_note(self.db, self.data, str(self.proj), "A farm planner.")
        self.assertEqual(f.read_text(), "A farm planner.")
        self.assertEqual(f.stat().st_mode & 0o777, 0o600)
        cards.save_note(self.db, self.data, str(self.proj), "   ")
        self.assertFalse(f.exists())
        self.assertIsNone(self.db.query("SELECT note FROM projects WHERE cwd=?", (str(self.proj),))[0][0])
        # On start the copies are rebuilt from the database: a stray file goes, a missing one comes back.
        self.sql("UPDATE projects SET note='Restored.' WHERE cwd=?", (str(self.proj),))
        (self.data / "cards" / "0123456789abcdef.txt").write_text("stale")
        cards.sync_files(self.db, self.data)
        self.assertEqual(sorted(p.name for p in (self.data / "cards").iterdir()), [f.name])
        self.assertEqual(f.read_text(), "Restored.")

    def test_a_session_may_draft_the_note_but_only_the_owner_saves_it(self):
        out = cards.suggest(self.db, self.data, "orchard", "A farm planner for a made-up orchard.", by="owner")
        self.assertEqual(out["project"], "orchard")
        c = cards.card(self.db, "orchard")
        self.assertEqual((c["note"], c["suggested"]["text"]), ("", "A farm planner for a made-up orchard."))
        self.assertFalse((self.data / "cards").exists())                      # a draft never reaches the hook
        self.assertIn("Suggested note, from owner (the owner has not saved it):", cards.lines(c))
        cards.save_note(self.db, self.data, str(self.proj), "A farm planner, as I put it.")
        c = cards.card(self.db, "orchard")
        self.assertEqual((c["note"], c["suggested"]), ("A farm planner, as I put it.", None))   # decided: draft gone
        with self.assertRaisesRegex(Refused, "Write the suggested note"):
            cards.suggest(self.db, self.data, "orchard", "  ", by="owner")
        with self.assertRaisesRegex(Refused, "Anthropic key"):
            cards.suggest(self.db, self.data, "orchard", "token " + "sk-" + "ant-" + "Q" * 30, by="owner")
        with self.assertRaisesRegex(Refused, "No project matches"):
            cards.suggest(self.db, self.data, "pear", "A pear thing.", by="owner")

    def run_hook(self, source, cwd):
        r = subprocess.run([sys.executable, "-I", str(HOOK)], capture_output=True, text=True, timeout=20,
                           input=json.dumps({"session_id": "s-1", "hook_event_name": "SessionStart", "source": source, "cwd": cwd}),
                           env={**os.environ, "NIGHTDESK_DATA": str(self.data)})
        self.assertEqual(r.returncode, 0)
        return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout.strip() else ""

    def test_a_new_conversation_in_the_folder_is_handed_the_note(self):
        hook = HOOK.read_text()
        fn = re.search(r"def card_key\(cwd\):\n(?:    .*\n)+", hook).group(0)
        ns = {}
        exec("import hashlib\n" + fn, ns)
        for cwd in ("/a/b", "/srv/projects/Ünïcode folder", str(self.proj)):
            self.assertEqual(ns["card_key"](cwd), cards.key_of(cwd))
        cards.save_note(self.db, self.data, str(self.proj), "A farm planner for a made-up orchard.")
        sub = self.proj / "web"
        sub.mkdir()
        for source, cwd in (("startup", str(self.proj)), ("clear", str(sub))):
            ctx = self.run_hook(source, cwd)
            self.assertIn("the owner's note on this project", ctx)
            self.assertIn("A farm planner for a made-up orchard.", ctx)
        self.assertNotIn("farm planner", self.run_hook("resume", str(self.proj)))   # it already had it
        self.assertNotIn("farm planner", self.run_hook("startup", str(self.tmp)))   # a parent is not the project
        self.assertNotIn("farm planner", self.run_hook("startup", "relative/path"))


class CardRoutesTest(Sql, TempCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(create_app(self.db, data=self.data, config=self.config, adapters={},
                                            settings=Settings(launch_roots=(str(self.tmp),)), background=False),
                                 base_url="http://localhost")
        self.proj = self.tmp / "orchard"
        self.proj.mkdir()
        self.sql("INSERT INTO projects(cwd, created_at) VALUES (?,?)", (str(self.proj), ledger.now_iso()))

    def test_the_note_is_written_only_signed_in_and_from_this_origin(self):
        q = {"cwd": str(self.proj), "note": "A farm planner."}
        self.assertEqual(self.client.get("/api/projects/card", params={"cwd": str(self.proj)}).status_code, 401)
        self.assertEqual(self.client.post("/api/projects/card", json=q, headers=ORIGIN).status_code, 401)
        auth.set_passphrase(self.config, "correct horse battery")
        self.client.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        self.assertEqual(self.client.post("/api/projects/card", json=q).status_code, 403)          # another origin
        self.assertEqual(self.client.post("/api/projects/card", json=q, headers=ORIGIN).json()["note"], "A farm planner.")
        self.assertEqual(self.client.get("/api/projects/card", params={"cwd": str(self.proj)}).json()["card"]["note"], "A farm planner.")
        self.assertEqual(self.client.get("/api/projects/card", params={"cwd": "/nope"}).status_code, 409)
        # New project takes a note; a note too long is refused before any folder is made.
        r = self.client.post("/api/projects", json={"parent": str(self.tmp), "folder": "pear", "note": "x" * 2001}, headers=ORIGIN)
        self.assertEqual(r.status_code, 409)
        self.assertFalse((self.tmp / "pear").exists())
        r = self.client.post("/api/projects", json={"parent": str(self.tmp), "folder": "pear", "note": "Pears, made up."}, headers=ORIGIN)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(cards.card(self.db, "pear")["note"], "Pears, made up.")

    def test_only_the_page_writes_a_note(self):
        callers = [p.relative_to(REPO).as_posix() for p in (REPO / "nightdesk").rglob("*.py")
                   if "save_note(" in p.read_text() or "SET note" in p.read_text() and "projects" in p.read_text()]
        self.assertEqual(sorted(callers), ["nightdesk/cards.py", "nightdesk/server.py"])
        cli = (REPO / "nightdesk" / "cli.py").read_text()
        fn = cli[cli.index("def cmd_projects"):cli.index("def cmd_registers")]
        self.assertNotIn("save_note", fn)
        self.assertIn("ND projects [NAME]", (REPO / "templates" / "agents" / "chief.md").read_text())
        self.assertNotIn("SET note", (REPO / "nightdesk" / "cards.py").read_text().split("def suggest")[1].split("def card")[0])
        js = (REPO / "web/static/app.js").read_text()
        self.assertIn("It is not your note until you press Save note", js)


class CardLayoutTest(unittest.TestCase):
    """The card (owner: "it still says Save note, but we're saving more than just the note"): the note has its own
    Save, settings say they save when picked, the footer only closes, and an unsaved note is asked about, never lost."""
    JS = (REPO / "web/static/app.js").read_text()

    def card(self):
        js = self.JS
        return js[js.index("async function projectCard(cwd) {"):js.index("function projectChecks(body, c)")]

    def test_the_footer_only_closes_and_the_note_saves_itself_by_its_own_button(self):
        fn = self.card()
        self.assertIn('const done = btn("Done", "primary", () => m.close()); m.foot.appendChild(done);', fn)
        self.assertNotIn("m.foot.appendChild(btn(\"Save note\"", fn)
        self.assertIn('const sb = btn("Save note", "tiny primary", () => saveNote(note.value));', fn)
        self.assertIn('cardSection(m.body, "Settings", "each change saves as soon as you pick it")', fn)

    def test_closing_with_an_unsaved_note_keeps_the_card_open_while_it_asks(self):
        # Reviewer #219: asking after the card was gone lost the note on Escape or a failed save
        fn = self.card()
        self.assertIn("if ((note.value === saved && !(pending && note.value !== start)) || untouched()) return true;", fn)
        self.assertIn('if (a === "save") { if (await saveNote(note.value) && note.value === saved) m.close(true); else note.focus(); }', fn)
        self.assertIn('else if (a === "discard") m.close(true);', fn)
        self.assertIn("} finally { asking = false; } }); }", fn)      # one question at a time, until its save ends
        self.assertNotIn("m.onclose", fn)
        self.assertIn('const untouched = () => !!(sg && !c.note && saved === "" && note.value === start);', fn)

    @unittest.skipUnless(__import__("shutil").which("node"), "node not installed")
    def test_a_guard_holds_the_window_and_the_question_defaults_to_keep_editing(self):
        js = self.JS
        fns = js[js.index("function modal(title, cls) {"):js.index("function confirmBox(")]
        ask = js[js.index("function unsavedNote(project) {"):js.index("async function projectCard(cwd) {")]
        harness = r"""
class N { constructor(t) { this.t = t; this.kids = []; this.on = {}; this.isConnected = false; this.style = {}; }
  appendChild(c) { this.kids.push(c); c.isConnected = true; return c; } append(...cs) { cs.forEach((c) => this.appendChild(c)); }
  setAttribute() {} addEventListener(n, f) { this.on[n] = f; } remove() { this.isConnected = false; } focus() {} }
const el = (t, c, x) => { const n = new N(t); n.className = c; n.textContent = x; return n; };
const document = { body: new N("body"), addEventListener() {}, removeEventListener() {}, querySelector() { return null; } };
const innerWidth = 400, localStorage = { getItem() { return null; } }; const refreshView = () => {};
""" + fns + ask + r"""
(async () => {
  const out = {};
  const m = modal("card"); let allow = false; m.guard = () => allow;
  m.close(); out.held = m.veil.isConnected;
  m.close(true); out.forced = m.veil.isConnected;
  const last = () => document.body.kids[document.body.kids.length - 1];
  const pick = async (i) => { const p = unsavedNote("demo"); const q = last();
    if (i === null) q.on.mousedown({ target: q });          // the backdrop (Escape closes the same way)
    else q.kids[0].kids[2].kids[i].on.click(); return p; };
  out.labels = (() => { unsavedNote("demo"); const q = document.body.kids[document.body.kids.length - 1]; return q.kids[0].kids[2].kids.map((b) => b.textContent); })();
  out.away = await pick(null); out.keep = await pick(0); out.discard = await pick(1); out.save = await pick(2);
  console.log(JSON.stringify(out));
})();
"""
        import json, subprocess
        r = json.loads(subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True).stdout)
        self.assertTrue(r["held"])                       # a guard saying no keeps the window, and what is typed in it
        self.assertFalse(r["forced"])
        self.assertEqual(r["labels"], ["Keep editing", "Discard changes", "Save note"])
        self.assertEqual((r["away"], r["keep"], r["discard"], r["save"]), ("keep", "keep", "discard", "save"))

    def test_settings_come_before_what_is_read_from_the_folder(self):
        fn = self.card()
        self.assertLess(fn.index("projectTier(ss, c);"), fn.index('cardSection(m.body, "From the folder"'))


    def test_a_save_keeps_what_was_typed_while_it_was_on_its_way(self):
        # Reviewer #219: the box changes only if it still holds what was sent; `saved` is what the server stored
        fn = self.card()
        self.assertIn("pending = false; if (note.value === text) note.value = stored;", fn)
        self.assertIn('const stored = typeof r.note === "string" ? r.note : text;', fn)

    def test_the_card_never_restyles_the_whiteboard(self):
        # the board's panels are .csec/.chead; the card's sections have their own classes
        css = (REPO / "web/static/app.css").read_text()
        card = css[css.index("/* A project's card:"):]
        self.assertNotRegex(card, r"(^|[\s,}])\.(csec|chead)\b")
        self.assertIn('el("section", "pcsec"', self.JS)

    def test_the_reviewer_chips_say_always_and_the_toast_does_not(self):
        js = self.JS
        self.assertIn('{ id: "claude", display: "Claude Code" }].concat(choices)', js)
        self.assertIn('el("button", "pchip", a.id ? "Always " + a.display : a.display)', js)


    def test_a_waiting_suggestion_can_always_be_dropped(self):
        # Reviewer #219: Save note is the one way to drop a session's suggestion, so it stays usable while one waits
        fn = self.card()
        self.assertIn("sb.disabled = !d && !pending;", fn)
        self.assertIn("saved = stored; pending = false;", fn)
        self.assertIn("A suggestion is waiting: Save note keeps the box as it is and drops it.", fn)
