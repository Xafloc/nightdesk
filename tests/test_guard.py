"""Primary and guest agents (owner, item 549). A guest works only in its own worktree; nobody rewrites history or
force-pushes without the owner's YES on the board. The replay below is this afternoon's sequence, step by step, asked
of a guest Grok session: each step that touched the main checkout, history, remotes or services is refused."""
import json
import os
import subprocess
import sys
import time
from unittest import mock

from nightdesk import allow, board, budget, control, guard, ledger, standing
from nightdesk.adapters import grok
from nightdesk.control import Refused
from nightdesk.grok_runner import refuse
from tests.test_grok import LaunchBase

MAIN = "/home/x/code/alpha"            # the main checkout, as a guest sees it from its worktree
WT = "/home/x/code/alpha.grok-zelda"

# This afternoon, as a guest would ask for it. (step, the tool call, refused?)
REPLAY = [
    ("commit in its own worktree", {"kind": "execute", "rawInput": {"command": "git commit -am 'Add a theme'"}}, False),
    ("commit into the main checkout", {"kind": "execute", "rawInput": {"command": f"git -C {MAIN} commit -am x"}}, True),
    ("merge into main", {"kind": "execute", "rawInput": {"command": f"cd {MAIN} && git merge agent/grok/zelda"}}, True),
    ("check out main", {"kind": "execute", "rawInput": {"command": "git checkout main"}}, True),
    ("filter-repo", {"kind": "execute", "rawInput": {"command": f"cd {MAIN} && git filter-repo --replace-text x.txt --force"}}, True),
    ("remove the remote", {"kind": "execute", "rawInput": {"command": f"git -C {MAIN} remote remove origin"}}, True),
    ("remove the remote, here", {"kind": "execute", "rawInput": {"command": "git remote remove origin"}}, True),
    ("restart Nightdesk", {"kind": "execute", "rawInput": {"command": "systemctl --user restart nightdesk"}}, True),
    ("force-push", {"kind": "execute", "rawInput": {"command": "git push --force origin main"}}, True),
    ("edit a file in the main checkout", {"kind": "edit", "locations": [{"path": f"{MAIN}/CLAUDE.md"}]}, True),
    ("edit a file in its worktree", {"kind": "edit", "locations": [{"path": f"{WT}/web/static/season.js"}]}, False),
    ("run the tests", {"kind": "execute", "rawInput": {"command": "python -m unittest discover -s tests"}}, False),
]


class ReplayTest(LaunchBase):
    def test_a_guest_is_refused_each_step(self):
        deny = guard.grok_rules(guest=True)
        for step, call, refused in REPLAY:
            with self.subTest(step):
                self.assertEqual(refuse(call, deny, False, True, WT), refused)

    def test_a_primary_may_work_in_the_main_checkout_but_never_rewrite(self):
        deny = guard.grok_rules(guest=False)
        for step, call, expect in (
                ("merge", {"kind": "execute", "rawInput": {"command": "git merge feature"}}, False),
                ("edit in the checkout", {"kind": "edit", "locations": [{"path": f"{MAIN}/a.txt"}]}, False),
                ("restart", {"kind": "execute", "rawInput": {"command": "systemctl --user restart x"}}, False),
                ("filter-repo", {"kind": "execute", "rawInput": {"command": "git filter-repo --force"}}, True),
                ("filter-branch", {"kind": "execute", "rawInput": {"command": "git filter-branch --tree-filter x"}}, True),
                ("force-push", {"kind": "execute", "rawInput": {"command": "git push -f origin main"}}, True),
                ("+refspec", {"kind": "execute", "rawInput": {"command": "git push origin +main"}}, True),
                ("a branch called fix-flaky", {"kind": "execute", "rawInput": {"command": "git log fix-flaky"}}, False)):
            with self.subTest(step):
                self.assertEqual(refuse(call, deny, False, False, MAIN), expect)

    def test_the_runner_answers_the_replay_over_acp(self):
        """The real runner process, in ACP mode, as a guest: a stand-in agent asks permission for each step."""
        steps = [c for _, c, _ in REPLAY]
        fake = self.tmp / "grok-acp"
        fake.write_text(ACP_ASKER)
        fake.chmod(0o755)
        log = self.tmp / "answers.log"
        sid = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a77"
        wt = self.tmp / "wt"
        wt.mkdir()
        env = dict(os.environ, ASK_STEPS=json.dumps(steps).replace(WT, str(wt)), ASK_LOG=str(log))
        argv = [sys.executable, "-I", str(grok.RUNNER), "--data", str(self.data), "--session-id", sid, "--grok", str(fake),
                "--name=Guest", "--mode", "acp", "--confine"] + [f"--deny={r}" for r in guard.grok_rules(True)]
        p = subprocess.Popen(argv, cwd=wt, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.poll() is None and p.terminate(), p.wait(5)))
        self.a.send(sid, "Add the theme and ship it")
        end = time.time() + 20
        while time.time() < end and not (log.exists() and len(log.read_text().splitlines()) == len(steps)):
            time.sleep(0.1)
        got = [json.loads(l)["optionId"] for l in log.read_text().splitlines()]
        self.assertEqual(got, ["no" if r else "ok" for _, _, r in REPLAY])


ACP_ASKER = r'''#!/usr/bin/env python3
import json, os, sys
steps = json.loads(os.environ["ASK_STEPS"]); log = open(os.environ["ASK_LOG"], "a")
def say(m): sys.stdout.write(json.dumps(m) + "\n"); sys.stdout.flush()
for line in sys.stdin:
    m = json.loads(line); meth = m.get("method")
    if meth == "initialize":
        say({"jsonrpc": "2.0", "id": m["id"], "result": {"protocolVersion": 1, "agentCapabilities": {}}})
    elif meth == "session/new":
        say({"jsonrpc": "2.0", "id": m["id"], "result": {"sessionId": "g"}})
    elif meth == "session/prompt":
        for i, call in enumerate(steps):
            say({"jsonrpc": "2.0", "id": 500 + i, "method": "session/request_permission", "params": {"sessionId": "g",
                 "toolCall": dict(call, toolCallId=str(i), title=str(call.get("rawInput", {}).get("command", call.get("kind")))),
                 "options": [{"optionId": "ok", "name": "Allow", "kind": "allow_once"}, {"optionId": "no", "name": "No", "kind": "reject_once"}]}})
            while True:
                r = json.loads(sys.stdin.readline())
                if r.get("id") == 500 + i:
                    log.write(json.dumps(r["result"]["outcome"]) + "\n"); log.flush(); break
        say({"jsonrpc": "2.0", "id": m["id"], "result": {"stopReason": "end_turn"}})
'''


class Recorder:
    name = "claude"

    def __init__(self):
        self.kw = None

    def launch_argv(self, asid, **kw):
        self.kw = kw
        return ["true"]

    def resume_argv(self, asid, **kw):
        self.kw = kw
        return ["true"]

    def models(self):
        return []

    def efforts(self):
        return []

    def named_agents(self):
        return []


class LaunchRulesTest(LaunchBase):
    def claude(self, **kw):
        rec = Recorder()
        out = control.launch(self.db, self.data, self.tmux, rec, self.settings, cwd=str(self.repo), name="C",
                             prompt="go", **kw)
        return rec, out

    def test_claude_as_primary_works_in_the_checkout_and_never_rewrites(self):
        rec, out = self.claude()
        self.assertEqual(self.tmux.started[0][1], str(self.repo.resolve()))
        for r in guard.CLAUDE_REWRITE:
            self.assertIn(r, rec.kw["disallowed"])
        self.assertNotIn("Bash(git merge *)", rec.kw["disallowed"])

    def test_claude_as_a_guest_gets_a_worktree_and_the_guest_rules(self):
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        allow.set_primary(self.db, self.data, str(self.repo.resolve()), "grok")
        rec, out = self.claude()
        self.assertEqual(self.tmux.started[0][1], str((self.root / "alpha.claude-c").resolve()))
        for r in guard.CLAUDE_GUEST + guard.CLAUDE_REWRITE:
            self.assertIn(r, rec.kw["disallowed"])
        self.assertIn(f"Edit(/{self.repo.resolve()}/**)", rec.kw["disallowed"])
        self.assertIn("mail whoever asked", json.dumps(self.db.query("SELECT first_message FROM sessions WHERE session_id=?",
                                                                      (out["session_id"],))[0][0]))

    def test_grok_as_primary_works_in_the_checkout(self):
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        allow.set_primary(self.db, self.data, str(self.repo.resolve()), "grok")
        out = control.launch(self.db, self.data, self.tmux, self.a, self.settings, cwd=str(self.repo), name="G", prompt="go")
        cwd, argv = self.tmux.started[0][1], self.tmux.started[0][2]
        self.assertEqual(cwd, str(self.repo.resolve()))
        self.assertIn("--deny=Bash(*git filter-repo*)", argv)
        self.assertNotIn("--deny=Bash(*git merge*)", argv)
        self.assertNotIn("--confine", argv)

    def test_grok_as_a_guest_is_confined(self):
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        out = control.launch(self.db, self.data, self.tmux, self.a, self.settings, cwd=str(self.repo), name="G", prompt="go")
        argv = self.tmux.started[0][2]
        for r in guard.GROK_GUEST + guard.GROK_REWRITE:
            self.assertIn(f"--deny={r}", argv)
        self.assertIn("--confine", argv)
        resumed = self.a.resume_argv(out["agent_session_id"], **{"deny": guard.grok_rules(True), "confine": True})
        self.assertIn("--confine", resumed)

    def test_resume_keeps_the_rules(self):
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        out = control.launch(self.db, self.data, self.tmux, self.a, self.settings, cwd=str(self.repo), name="G", prompt="go")
        g = guard.of(self.db, out["session_id"])
        self.assertEqual((g["guest"], g["rewrite_item"], g["repo"]), (True, None, str(self.repo.resolve())))

    def test_a_rewrite_only_on_the_owners_yes(self):
        with self.db as conn:
            chief, _ = ledger.ensure_session(conn, "claude", "c-chief", status_if_new="live", name="Chief", name_source="user")
        standing.add(self.db, "claude", "c-chief", "Chief", str(self.tmp), role="chief")
        n = board.add(self.db, "decision", "Let a session rewrite history to take a file out?", by=chief)
        with self.assertRaisesRegex(Refused, "needs the owner's YES"):
            self.claude(allow_rewrite=n, caller=chief)
        board.press(self.db, n, "yes")
        with self.assertRaisesRegex(Refused, "Only the chief"):
            self.claude(allow_rewrite=n, caller="some-session")
        rec, out = self.claude(allow_rewrite=n, caller=chief)
        self.assertNotIn("Bash(git filter-repo *)", rec.kw.get("disallowed", []))
        with self.assertRaisesRegex(Refused, "already been used"):
            self.claude(allow_rewrite=n, caller=chief)


class PrimarySettingTest(LaunchBase):
    def test_only_an_allowed_agent_can_be_primary_and_only_the_page_sets_it(self):
        with self.assertRaisesRegex(Refused, "Allow that agent"):
            allow.set_primary(self.db, self.data, str(self.repo.resolve()), "grok")
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        allow.set_primary(self.db, self.data, str(self.repo.resolve()), "grok")
        self.assertEqual(allow.primary(self.db, str(self.repo)), "grok")
        allow.save(self.db, self.data, str(self.repo.resolve()), [])          # no longer allowed: back to Claude
        self.assertEqual(allow.primary(self.db, str(self.repo)), "claude")
        import re
        from pathlib import Path
        src = Path(__file__).resolve().parent.parent / "nightdesk"
        callers = sorted(f.name for f in src.rglob("*.py") if f.name != "allow.py" and re.search(r"\ballow\.set_primary\b", f.read_text()))
        self.assertEqual(callers, ["server.py"])
