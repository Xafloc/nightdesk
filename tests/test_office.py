"""Phase 4: named agents, desks, the message bus. tmux parts use a throwaway socket and `sleep`."""
import os
import pty
import shutil
import subprocess
import sys
import unittest

from nightdesk import agents, control, ids, ledger, mail, procs, queries, standing, tmuxctl
from nightdesk.config import Settings
from tests.test_control import FakeAdapter
from tests.util import TempCase


class Adapter(FakeAdapter):
    def __init__(self, config_dir):
        self.config_dir = config_dir
        self.calls = []

    def named_agents(self):
        d = self.config_dir / "agents"
        return sorted(f.stem for f in d.glob("*.md")) if d.is_dir() else []

    def launch_argv(self, asid, **kw):
        self.calls.append(("launch", kw))
        return ["sleep", "300"]

    def resume_argv(self, asid, **kw):
        self.calls.append(("resume", kw))
        return ["sleep", "300"]


class AgentsTest(TempCase):
    def setUp(self):
        super().setUp()
        self.a = Adapter(self.tmp / "claude")

    def test_templates_never_carry_an_initial_prompt(self):
        names = [t["template"] for t in agents.templates()]
        self.assertEqual(sorted(names), ["blank", "chief", "support"])
        for f in agents.TEMPLATES.glob("*.md"):
            self.assertNotRegex(f.read_text(), r"(?m)^initialPrompt:")

    def test_install_fills_in_nd_and_never_replaces(self):
        out = agents.install(self.a, "chief")
        text = open(out["path"]).read()
        self.assertNotIn("{{ND}}", text)
        self.assertIn(agents.nd_command(), text)
        self.assertRegex(text, r"(?m)^name: chief$")
        with self.assertRaises(control.Refused):
            agents.install(self.a, "chief")
        with self.assertRaises(control.Refused):
            agents.install(self.a, "blank")                              # a blank needs a name
        out = agents.install(self.a, "blank", "builder")
        self.assertRegex(open(out["path"]).read(), r"(?m)^name: builder$")
        for bad in ("../x", "Builder!", ""):
            with self.assertRaises(control.Refused):
                agents.install(self.a, "blank", bad or "change-me")
        with self.assertRaises(control.Refused):
            agents.install(self.a, "../../etc/passwd")
        self.assertEqual(self.a.named_agents(), ["builder", "chief"])
        self.assertEqual(agents.update(self.a, "chief")["result"], "already up to date")
        path = self.a.config_dir / "agents" / "chief.md"
        path.write_text(path.read_text().replace("You are the owner's chief", "You are MY chief"))
        out = agents.update(self.a, "chief")
        self.assertIn("left alone", out["result"])                          # the owner's edit is kept
        self.assertIn("MY chief", path.read_text())
        with self.assertRaises(control.Refused):
            agents.update(self.a, "nobody")


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class DeskTest(TempCase):
    def setUp(self):
        super().setUp()
        self.a = Adapter(self.tmp / "claude")
        (self.data / "launches").mkdir()
        self.tmux = tmuxctl.Tmux(f"nd-test-{os.getpid()}")
        self.settings = Settings(launch_roots=(str(self.tmp / "nowhere"),), remote_control=False)

    def tearDown(self):
        self.tmux.kill_server()
        super().tearDown()

    def call(self, role):
        return agents.call(self.db, self.data, self.tmux, self.a, self.settings, role)

    def test_call_creates_once_then_resumes_as_the_same_agent(self):
        with self.assertRaises(control.Refused):
            self.call("chief")                                            # not installed
        agents.install(self.a, "chief")
        agents.install(self.a, "support")
        office = agents.desks(self.db, self.a)
        self.assertEqual([(d["role"], d["lit"]) for d in office], [("chief", False), ("support", False)])
        out = self.call("chief")
        self.assertTrue(out["created"])
        kind, kw = self.a.calls[-1]
        self.assertEqual((kind, kw["agent_name"], kw["prompt"]), ("launch", "chief", agents.GREETING))
        self.assertTrue(str(agents.office_dir()).startswith(str(self.data)))     # outside the launch roots, allowed
        self.assertEqual([(r["name"], r["role"]) for r in standing.rows(self.db)], [("Chief", "chief")])
        self.assertTrue(self.call("chief")["already"])                    # starting: no second copy
        pane = next(p for p in self.tmux.panes() if p.session == out["tmux_session"])
        with self.db as conn:
            ledger.open_run(conn, out["session_id"], pane.pid, procs.proc_start(pane.pid), procs.boot_id(), None, "t")
            ledger.set_live(conn, out["session_id"])
        control.end(self.db, self.data, self.tmux, self.a, out["session_id"])
        again = self.call("chief")
        self.assertTrue(again["resumed"])
        self.assertEqual(self.a.calls[-1][0], "resume")                    # never re-created as another agent
        self.assertEqual(len(standing.rows(self.db)), 1)

    def test_worker_records_its_parent(self):
        work = self.tmp / "nowhere"
        work.mkdir()
        with self.db as conn:
            parent, _ = ledger.ensure_session(conn, "claude", "parent-conv", name="Chief", name_source="user", turns=1)
        out = control.launch(self.db, self.data, self.tmux, self.a, self.settings, cwd=str(work), name="Fix links",
                             parent_session_id=parent)
        row = queries.session(self.db, out["session_id"])
        self.assertEqual((row["parent_session_id"], row["parent_name"]), (parent, "Chief"))


class MailTest(TempCase):
    def setUp(self):
        super().setUp()
        from nightdesk.db import DB
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")     # the file the `nd` command opens
        with self.db as conn:
            self.chief, _ = ledger.ensure_session(conn, "claude", "aaaaaaaa-1111", name="Chief", name_source="user", turns=1)
            self.site, _ = ledger.ensure_session(conn, "claude", "bbbbbbbb-2222", name="Website", name_source="user", turns=1)
            self.old, _ = ledger.ensure_session(conn, "claude", "cccccccc-3333", name="Website", name_source="user", turns=1)
            ledger.set_ended(conn, self.old, "ended", None, "t")
        standing.add(self.db, "claude", "aaaaaaaa-1111", "Chief", str(self.tmp), role="chief")

    def test_resolve(self):
        self.assertEqual(mail.resolve(self.db, "chief"), self.chief)
        self.assertEqual(mail.resolve(self.db, "website"), self.site)       # the running one wins
        self.assertEqual(mail.resolve(self.db, self.site[:8]), self.site)
        self.assertEqual(mail.resolve(self.db, "bbbbbbbb"), self.site)       # the Claude id works too
        for bad in ("", "nobody", "abc"):
            with self.assertRaises(control.Refused):
                mail.resolve(self.db, bad)
        with self.db as conn:
            ledger.set_live(conn, self.old)
        with self.assertRaises(control.Refused) as cm:
            mail.resolve(self.db, "website")
        self.assertIn("2 sessions", str(cm.exception))

    def test_framing_limits_and_log(self):
        mail.send(self.db, self.site, "hello there")
        m_owner = self.db.query("SELECT * FROM messages ORDER BY id DESC LIMIT 1")[0]
        self.assertEqual(mail.framed(self.db, m_owner), "hello there")       # the owner's words go in as they are
        mail.send(self.db, self.site, "status?", sender=self.chief, kind="mail")
        m = self.db.query("SELECT * FROM messages ORDER BY id DESC LIMIT 1")[0]
        text = mail.framed(self.db, m)
        self.assertTrue(text.startswith("[Nightdesk mail from Chief]\nstatus?"))
        self.assertIn(agents.nd_command() + ' mail send --to Chief "..."', text)   # a path that works without PATH
        mail.send(self.db, self.site, "all stop", kind="broadcast")
        b = self.db.query("SELECT * FROM messages ORDER BY id DESC LIMIT 1")[0]
        self.assertTrue(mail.framed(self.db, b).startswith("[Nightdesk broadcast from the owner]"))
        with self.assertRaises(control.Refused):
            mail.send(self.db, self.chief, "me", sender=self.chief, kind="mail")
        with self.assertRaises(control.Refused):
            mail.send(self.db, self.site, "x", kind="shout")
        for _ in range(mail.AGENT_PER_HOUR - 1):
            mail.send(self.db, self.site, "again", sender=self.chief, kind="mail")
        with self.assertRaises(control.Refused) as cm:
            mail.send(self.db, self.site, "one too many", sender=self.chief, kind="mail")
        self.assertIn("most allowed", str(cm.exception))
        log = mail.log(self.db, kind="broadcast")
        self.assertEqual((log["total"], log["messages"][0]["sender_name"], log["messages"][0]["to_name"]),
                         (1, "the owner", "Website"))
        self.assertEqual(mail.log(self.db, q="status")["total"], 1)
        self.assertEqual(mail.log(self.db)["counts"]["mail"], mail.AGENT_PER_HOUR)

    def test_cli_knows_which_session_is_sending(self):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
        env.update(NIGHTDESK_DATA=str(self.data), NIGHTDESK_CONFIG=str(self.config))
        self.db.conn.commit()
        run = lambda extra, *args: subprocess.run([sys.executable, "-m", "nightdesk", *args], capture_output=True,
                                                  text=True, env={**env, **extra}, timeout=30)
        p = run({"CLAUDE_CODE_SESSION_ID": "aaaaaaaa-1111"}, "mail", "send", "--to", "Website", "ready?")
        self.assertEqual(p.returncode, 0, p.stderr)
        p = run({}, "mail", "send", "--to", "Website", "no terminal, no session")
        self.assertNotEqual(p.returncode, 0)                        # never assumed to be the owner
        self.assertIn("from a terminal", p.stderr)
        master, slave = pty.openpty()                               # a person at a terminal
        try:
            p = subprocess.run([sys.executable, "-m", "nightdesk", "mail", "send", "--to", "Website", "from a terminal"],
                               stdout=subprocess.PIPE, stderr=slave, text=True, env=env, timeout=30)
        finally:
            os.close(slave); os.close(master)
        self.assertEqual(p.returncode, 0)
        rows = self.db.query("SELECT sender, kind FROM messages ORDER BY id")
        # The owner's terminal mail is framed too: only the signed-in page sends unframed replies.
        self.assertEqual([tuple(r) for r in rows], [(ids.session_id("claude", "aaaaaaaa-1111"), "mail"), ("owner", "mail")])
        self.assertTrue(mail.framed(self.db, self.db.query("SELECT * FROM messages ORDER BY id DESC LIMIT 1")[0])
                        .startswith("[Nightdesk mail from the owner's terminal]"))
        p = run({}, "mail", "send", "--to", "nobody", "x")
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("No session is called", p.stderr)
        p = run({}, "live")
        self.assertIn("Chief", p.stdout)


if __name__ == "__main__":
    unittest.main()
