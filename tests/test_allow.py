"""Phase 0 of a second agent (owner, item 527; docs/SECOND-AGENT.md): Grok Build's runs of Claude Code's hooks are
dropped, and each project allows agents besides Claude Code only by the owner's choice on the page."""
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

from starlette.testclient import TestClient

from nightdesk import allow, auth, control, moves, paths, registry
from nightdesk.config import Settings
from nightdesk.control import Refused
from nightdesk.server import create_app
from tests.test_control import FakeAdapter
from tests.util import TempCase

REPO = Path(__file__).resolve().parent.parent
ORIGIN = {"origin": "http://localhost"}


class GrokAdapter(FakeAdapter):
    name = "grok"


class AllowTest(TempCase):
    def setUp(self):
        super().setUp()
        self.proj = self.tmp / "work" / "alpha"
        (self.proj / "sub").mkdir(parents=True)
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, '2026-12-22T00:00:00Z')", (str(self.proj),))

    def test_claude_only_until_the_owner_says_otherwise(self):
        self.assertEqual(allow.allowed(self.db, str(self.proj)), ["claude"])
        self.assertEqual(allow.allowed(self.db, "/nowhere/known"), ["claude"])
        allow.check(self.db, str(self.proj), "claude")
        with self.assertRaisesRegex(Refused, "Grok Build is not allowed in this project"):
            allow.check(self.db, str(self.proj), "grok")

    def test_allowed_for_one_project_and_its_sub_folders(self):
        out = allow.save(self.db, self.data, str(self.proj), ["grok"])
        self.assertEqual(out["agents"], ["claude", "grok"])
        allow.check(self.db, str(self.proj / "sub"), "grok")
        with self.assertRaises(Refused):
            allow.check(self.db, str(self.tmp / "work"), "grok")              # the parent is another place
        allow.save(self.db, self.data, str(self.proj), [])
        self.assertEqual(allow.allowed(self.db, str(self.proj)), ["claude"])

    def test_only_known_agents_and_known_projects(self):
        for bad in (["nope"], "grok", [1], None):
            with self.assertRaises(Refused):
                allow.save(self.db, self.data, str(self.proj), bad)
        with self.assertRaises(Refused):
            allow.save(self.db, self.data, str(self.tmp / "unknown"), ["grok"])

    def test_no_exclusions_by_name(self):
        src = (REPO / "nightdesk/allow.py").read_text()
        self.assertNotRegex(src, r"(?i)\b(client|patient|private|sensitive)\b.*(refuse|deny|block)")

    def test_launch_and_resume_check_it(self):
        settings = Settings(launch_roots=[str(self.tmp / "work")], remote_control=False)
        with self.assertRaisesRegex(Refused, "not allowed in this project"):
            control.launch(self.db, self.data, None, GrokAdapter(), settings, cwd=str(self.proj), name="Trial")

    def test_a_moved_project_keeps_its_choice(self):
        allow.save(self.db, self.data, str(self.proj), ["grok"])
        new = self.tmp / "work" / "beta"
        self.proj.rename(new)
        with self.db as conn:
            moves._merge_project(conn, str(self.proj), str(new))
        self.assertEqual(allow.allowed(self.db, str(new)), ["claude", "grok"])

    def test_the_page_is_the_only_writer(self):
        callers = []
        for f in (REPO / "nightdesk").rglob("*.py"):
            if f.name != "allow.py" and re.search(r"\ballow\.save\b", f.read_text()):
                callers.append(f.name)
        self.assertEqual(callers, ["server.py"])
        server = (REPO / "nightdesk/server.py").read_text()
        self.assertEqual(len(re.findall(r"\ballow\.save\b", server)), 1)
        cli = (REPO / "nightdesk/cli.py").read_text() + (REPO / "nightdesk/mail.py").read_text()
        self.assertNotIn("allow.save", cli)
        self.assertNotIn("projects/agents", cli)


class RouteTest(TempCase):
    def setUp(self):
        super().setUp()
        self.proj = str(self.tmp / "gamma")
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, '2026-12-22T00:00:00Z')", (self.proj,))
        self.client = TestClient(create_app(self.db, data=self.data, config=self.config, adapters={}, background=False),
                                 base_url="http://localhost")

    def test_a_card_opens_without_reading_effort_levels(self):
        from tests.test_control import FakeAdapter
        a, asked = FakeAdapter(), []
        real = a.efforts
        a.efforts = lambda: asked.append(1) or real()            # claude --help: seconds until cached
        client = TestClient(create_app(self.db, data=self.data, config=self.config, adapters={"claude": a},
                                       background=False), base_url="http://localhost")
        auth.set_passphrase(self.config, "correct horse battery")
        client.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        card = client.get("/api/projects/card", params={"cwd": self.proj}).json()["card"]
        self.assertNotIn("agent_models", card)
        self.assertEqual(asked, [])
        got = client.get("/api/models/agents").json()                 # read when Model… opens
        self.assertIn("model-a", got["claude"]["models"])
        self.assertEqual(asked, [1])

    def test_signed_in_and_same_origin(self):
        body = {"cwd": self.proj, "agents": ["grok"]}
        self.assertEqual(self.client.post("/api/projects/agents", json=body, headers=ORIGIN).status_code, 401)
        auth.set_passphrase(self.config, "correct horse battery")
        self.client.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        self.assertNotEqual(self.client.post("/api/projects/agents", json=body,
                                             headers={"origin": "http://evil.example"}).status_code, 200)
        self.assertEqual(allow.allowed(self.db, self.proj), ["claude"])
        r = self.client.post("/api/projects/agents", json=body, headers=ORIGIN)
        self.assertEqual(r.json()["agents"], ["claude", "grok"])
        card = self.client.get("/api/projects/card", params={"cwd": self.proj}).json()["card"]
        self.assertEqual(card["agents"], ["claude", "grok"])
        self.assertEqual([c["id"] for c in card["agent_choices"]], ["grok"])
        self.assertTrue(card["agent_choices"][0]["ready"])


class RegistryTest(unittest.TestCase):
    def test_grok_is_known_and_run(self):
        self.assertIn("grok", registry.known())
        self.assertIn("grok", registry.rows())
        self.assertEqual(registry.known()["grok"]["vendor"], "xAI")


class HookGuardTest(TempCase):
    def run_hook(self, payload, env):
        e = {k: v for k, v in os.environ.items()
             if k not in ("NIGHTDESK_LAUNCH_TOKEN", "NIGHTDESK_SESSION_NAME", "TMUX", "TMUX_PANE", "CLAUDE_PID",
                          "GROK_HOOK_EVENT")}
        e.update(env)
        return subprocess.run([sys.executable, "-I", str(paths.REPO / "hooks/nightdesk_hook.py")], input=json.dumps(payload),
                              text=True, capture_output=True, env=e, timeout=10)

    def test_a_grok_run_of_the_claude_hook_files_nothing(self):
        payload = {"session_id": "g-1", "hook_event_name": "SessionStart", "cwd": "/work/demo"}
        p = self.run_hook(payload, {"GROK_HOOK_EVENT": "SessionStart"})
        self.assertEqual((p.returncode, p.stdout), (0, ""))
        self.assertEqual(list((self.data / "inbox").glob("*.json")) if (self.data / "inbox").exists() else [], [])
        p = self.run_hook(payload, {})                                         # the same event from Claude Code is filed
        self.assertEqual(len(list((self.data / "inbox").glob("*.json"))), 1)


class PageTest(unittest.TestCase):
    def test_the_warning_is_always_on_the_setting(self):
        js = (REPO / "web/static/app.js").read_text()
        fn = js[js.index("function projectAgents(body, c)"):js.index("async function newProject(known)")]
        self.assertIn("Allowing it sends this project's code, and anything its sessions read in this folder, to", fn)
        self.assertIn('post("/api/projects/agents", { cwd: c.cwd, agents: [...next] })', fn)
        self.assertIn("projectAgents(m.body, c);", js)


if __name__ == "__main__":
    unittest.main()
