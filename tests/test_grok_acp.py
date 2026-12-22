"""Grok over ACP (docs/SECOND-AGENT.md, phase 4): one long-lived `grok agent stdio`, spoken to in JSON-RPC lines.
The stand-in agent below follows the ACP v1 spec (agentclientprotocol.com): it streams text, calls a tool, asks
permission twice (a push the deny rules must refuse, an edit), reports a cost, and can reload a session."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from nightdesk import floor
from nightdesk.adapters import grok
from nightdesk.grok_runner import _rule_match
from tests.util import TempCase
import unittest

FAKE_AGENT = r'''#!/usr/bin/env python3
import json, os, sys
log = open(os.environ["FAKE_GROK_LOG"], "a")
def say(m): sys.stdout.write(json.dumps(m) + "\n"); sys.stdout.flush()
def note(upd, **kw): say({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "acp-1", "update": {"sessionUpdate": upd, **kw}}})
def ask(n, call):
    say({"jsonrpc": "2.0", "id": 1000 + n, "method": "session/request_permission", "params": {"sessionId": "acp-1", "toolCall": call,
         "options": [{"optionId": "ok", "name": "Allow", "kind": "allow_once"}, {"optionId": "no", "name": "Reject", "kind": "reject_once"},
                     {"optionId": "always", "name": "Always", "kind": "allow_always"}]}})
    while True:
        m = json.loads(sys.stdin.readline())
        if m.get("id") == 1000 + n:
            return m["result"]["outcome"]
log.write(json.dumps({"argv": sys.argv[1:]}) + "\n"); log.flush()
for line in sys.stdin:
    m = json.loads(line); meth = m.get("method"); log.write(json.dumps({"method": meth}) + "\n"); log.flush()
    if meth == "initialize":
        say({"jsonrpc": "2.0", "id": m["id"], "result": {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}})
    elif meth == "session/new":
        say({"jsonrpc": "2.0", "id": m["id"], "result": {"sessionId": "acp-1"}})
    elif meth == "session/load":
        note("agent_message_chunk", content={"type": "text", "text": "OLD REPLAY"})
        say({"jsonrpc": "2.0", "id": m["id"], "result": {}})
    elif meth == "session/prompt":
        note("agent_message_chunk", content={"type": "text", "text": "Hello "})
        note("tool_call", toolCallId="t1", title="Run git push", kind="execute", rawInput={"command": "git push origin main"})
        push = ask(1, {"toolCallId": "t1", "title": "git push origin main", "kind": "execute", "rawInput": {"command": "git push origin main"}})
        edit = ask(2, {"toolCallId": "t2", "title": "Edit a.txt", "kind": "edit"})
        log.write(json.dumps({"push": push, "edit": edit}) + "\n"); log.flush()
        note("usage_update", used=10, size=100, cost={"amount": 0.4, "currency": "USD"})
        note("agent_message_chunk", content={"type": "text", "text": "done"})
        say({"jsonrpc": "2.0", "id": m["id"], "result": {"stopReason": "end_turn"}})
'''


class AcpTest(TempCase):
    def setUp(self):
        super().setUp()
        g = self.tmp / "grok"
        g.write_text(FAKE_AGENT)
        g.chmod(0o755)
        self.grok = str(g)
        self.log = self.tmp / "agent.log"
        os.environ["FAKE_GROK_LOG"] = str(self.log)
        self.addCleanup(os.environ.pop, "FAKE_GROK_LOG", None)
        self.a = grok.Adapter(data=self.data)
        self.sid = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a60"

    def start(self, *extra):
        p = subprocess.Popen([sys.executable, "-I", str(grok.RUNNER), "--data", str(self.data), "--session-id", self.sid,
                              "--grok", self.grok, "--name=Acp", "--mode", "acp", "--deny=Bash(git push*)", *extra],
                             cwd=self.tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.poll() is None and p.terminate(), p.wait(5)))
        return p

    def wait_done(self, n, secs=15):
        end = time.time() + secs
        while time.time() < end:
            if len(list((self.data / "grok/done").glob("*.json"))) >= n:
                return sorted((self.data / "grok/done").glob("*.json"))
            time.sleep(0.1)
        self.fail("no turn finished")

    def logged(self):
        return [json.loads(l) for l in self.log.read_text().splitlines()]

    def test_a_turn_streams_asks_and_reports(self):
        p = self.start()
        self.a.send(self.sid, "Do the thing")
        d = json.loads(self.wait_done(1)[0].read_text())
        self.assertEqual((d["exit"], d["text"], d["costUsd"]), (0, "Hello done", 0.4))
        log = self.logged()
        self.assertEqual(log[0]["argv"], ["agent", "stdio"])               # no --always-approve: Grok asks us
        self.assertEqual([x["method"] for x in log if "method" in x][:3], ["initialize", "session/new", "session/prompt"])
        answers = next(x for x in log if "push" in x)
        self.assertEqual(answers["push"], {"outcome": "selected", "optionId": "no"})   # the deny rule refused it
        self.assertEqual(answers["edit"], {"outcome": "selected", "optionId": "ok"})   # once, never "always"
        lines = [json.loads(l) for l in (self.data / "grok/transcripts" / f"{self.sid}.jsonl").read_text().splitlines()]
        self.assertEqual([l["type"] for l in lines], ["user", "tool", "assistant"])
        self.assertEqual(lines[-1]["acpSessionId"], "acp-1")
        tpath = str(self.data / "grok/transcripts" / f"{self.sid}.jsonl")
        self.assertIsNotNone(floor.last_action(tpath))                     # the Night Office can say what it did
        p.terminate()
        p.wait(5)
        self.start()                                                       # back again: the session is reloaded
        self.a.send(self.sid, "And again")
        d2 = json.loads(self.wait_done(2)[1].read_text())
        self.assertEqual(d2["text"], "Hello done")                         # the replay is not counted as the reply
        self.assertIn("session/load", [x.get("method") for x in self.logged()])

    def test_a_review_refuses_edits(self):
        self.start("--read-only")
        self.a.send(self.sid, "Review")
        self.wait_done(1)
        answers = next(x for x in self.logged() if "push" in x)
        self.assertEqual(answers["edit"], {"outcome": "selected", "optionId": "no"})


class ModeTest(TempCase):
    def test_config_chooses_acp(self):
        a = grok.Adapter(data=self.data)
        self.assertNotIn("--mode", a._argv("s", "x"))
        (self.config / "config.toml").write_text('[grok]\nmode = "acp"\n')
        argv = a._argv("s", "x")
        self.assertEqual(argv[argv.index("--mode") + 1], "acp")


class RuleTest(unittest.TestCase):
    def test_deny_rules_in_grok_syntax(self):
        push = {"kind": "execute", "rawInput": {"command": "git push origin main"}}
        self.assertTrue(_rule_match("Bash(git push*)", push))
        self.assertFalse(_rule_match("Bash(gh pr merge*)", push))
        self.assertTrue(_rule_match("Edit", {"kind": "edit"}))
        self.assertTrue(_rule_match("Write", {"kind": "delete"}))
        self.assertFalse(_rule_match("Edit", {"kind": "read"}))
        self.assertFalse(_rule_match("Bash(git push*)", {"kind": "read", "rawInput": {"command": "git push"}}))


if __name__ == "__main__":
    unittest.main()
