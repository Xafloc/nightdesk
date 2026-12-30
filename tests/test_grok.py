"""Grok Build as a worker (docs/SECOND-AGENT.md, phase 1). `grok` itself is a stand-in script here, written from
its user guide: it prints the headless JSON result and records the arguments it was given."""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from nightdesk import allow, budget, control, handoff, ledger, mail, worktrees
from nightdesk.adapters import grok
from nightdesk.config import Settings
from nightdesk.control import Refused
from nightdesk.ids import session_id
from tests.util import TempCase

REPO = Path(__file__).resolve().parent.parent
FAKE_GROK = r'''#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_GROK_LOG"], "a") as f:
    f.write(json.dumps({"argv": sys.argv[1:], "auto": os.environ.get("GROK_DISABLE_AUTOUPDATER"),
                        "agent": os.environ.get("NIGHTDESK_AGENT"), "cwd": os.getcwd()}) + "\n")
p = sys.argv[sys.argv.index("-p") + 1]
if "FAIL" in p:
    print("boom", file=sys.stderr); sys.exit(3)
print(json.dumps({"type": "result", "result": "done: " + p[-20:], "usage": {"input_tokens": 10, "output_tokens": 5},
                  "total_cost_usd": None if "NOCOST" in p else 0.25, "model": "grok-test"}))
'''


def git(cwd, *a):
    subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True)


class Base(TempCase):
    def setUp(self):
        super().setUp()
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        g = self.bin / "grok"
        g.write_text(FAKE_GROK)
        g.chmod(0o755)
        self.log = self.tmp / "grok.log"
        os.environ["FAKE_GROK_LOG"] = str(self.log)
        self.addCleanup(os.environ.pop, "FAKE_GROK_LOG", None)
        self.a = grok.Adapter(data=self.data, config_dir=self.tmp / "dotgrok")
        self.a.executable = lambda: str(g)

    def calls(self):
        return [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []


class RunnerTest(Base):
    def start(self, sid, cwd):
        p = subprocess.Popen([sys.executable, "-I", str(grok.RUNNER), "--data", str(self.data), "--session-id", sid,
                              "--grok", str(self.bin / "grok"), "--name=Trial", "--permission-mode", "acceptEdits",
                              "--deny=Bash(git push*)"], cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (p.poll() is None and p.terminate(), p.wait(5)))
        return p

    def wait(self, pred, secs=10):
        end = time.time() + secs
        while time.time() < end:
            if pred():
                return True
            time.sleep(0.1)
        return False

    def test_turns_run_on_one_session_and_are_recorded(self):
        sid = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"
        work = self.tmp / "work"
        work.mkdir()
        p = self.start(sid, work)
        self.assertTrue(self.wait(lambda: sid in self.a.live()))
        self.assertEqual(self.a.live()[sid].activity, "idle")
        self.assertTrue(self.a.is_agent_process(p.pid))
        self.a.send(sid, "first task", from_session="asker-1", msg_id=7)
        self.assertTrue(self.wait(lambda: len(list((self.data / "grok/done").glob("*.json"))) == 1))
        self.a.send(sid, "second task")
        self.assertTrue(self.wait(lambda: len(list((self.data / "grok/done").glob("*.json"))) == 2))
        c = self.calls()
        self.assertIn("-s", c[0]["argv"])                     # the first turn creates the session
        self.assertIn("--resume", c[1]["argv"])               # later turns continue it
        self.assertIn(sid, c[1]["argv"])
        self.assertEqual(c[0]["argv"][c[0]["argv"].index("--permission-mode") + 1], "acceptEdits")
        self.assertIn("Bash(git push*)", c[0]["argv"])
        self.assertEqual((c[0]["auto"], c[0]["agent"], c[0]["cwd"]), ("1", "grok", str(work.resolve())))
        done = sorted((self.data / "grok/done").glob("*.json"))
        d = json.loads(done[0].read_text())
        self.assertEqual((d["fromSession"], d["msgId"], d["exit"], d["costUsd"]), ("asker-1", 7, 0, 0.25))
        self.assertEqual(d["usage"], {"input_tokens": 10, "output_tokens": 5})   # kept for the usage card
        s = self.a.scan(next(self.a.transcripts()))
        self.assertEqual(s.agent_session_id, sid)
        self.assertEqual([t["role"] for t in s.turns], ["user", "assistant", "user", "assistant"])
        self.assertEqual(s.prompts, 2)
        self.assertEqual(s.model, "grok-test")
        self.assertEqual(sum(v[0] for v in s.tokens.values()), 20)
        p.terminate()
        p.wait(5)
        self.assertTrue(self.wait(lambda: sid not in self.a.live()))

    def test_a_failed_turn_is_reported_and_the_next_starts_again(self):
        sid = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5c"
        self.start(sid, self.tmp)
        self.a.send(sid, "please FAIL")
        self.assertTrue(self.wait(lambda: len(list((self.data / "grok/done").glob("*.json"))) == 1))
        d = json.loads(next((self.data / "grok/done").glob("*.json")).read_text())
        self.assertEqual(d["exit"], 3)
        self.assertIn("[grok exited with code 3]", d["text"])
        self.a.send(sid, "again")
        self.assertTrue(self.wait(lambda: len(self.calls()) == 2))
        self.assertIn("-s", self.calls()[1]["argv"])           # nothing finished cleanly yet

    def test_a_state_file_for_another_process_proves_nothing(self):
        (self.data / "grok/run").mkdir(parents=True)
        (self.data / "grok/run/1.json").write_text(json.dumps({"pid": os.getpid(), "sessionId": "x", "status": "idle"}))
        self.assertEqual(self.a.live(), {})


class MacCmdlineTest(unittest.TestCase):
    def test_macos_reads_the_command_line_with_ps(self):
        from nightdesk import procs
        seen = {}

        def run(argv, **kw):
            seen["argv"] = argv
            return subprocess.CompletedProcess(argv, 0, stdout="/usr/bin/python3 -I runner.py --session-id x\n")
        with mock.patch.object(procs, "MACOS", True), mock.patch("subprocess.run", run):
            self.assertEqual(procs.cmdline(42), "/usr/bin/python3 -I runner.py --session-id x")
        self.assertEqual(seen["argv"], ["ps", "-ww", "-o", "command=", "-p", "42"])
        gone = lambda argv, **kw: subprocess.CompletedProcess(argv, 1, stdout="")
        with mock.patch.object(procs, "MACOS", True), mock.patch("subprocess.run", gone):
            self.assertIsNone(procs.cmdline(42))


class FakeTmux:
    def __init__(self):
        self.started = []

    def has(self, name):
        return False

    def new_session(self, name, cwd, argv, env=None):
        self.started.append((name, cwd, argv, env))


class LaunchBase(Base):
    def setUp(self):
        super().setUp()
        (self.data / "launches").mkdir(exist_ok=True)
        self.root = self.tmp / "code"
        self.repo = self.root / "alpha"
        self.repo.mkdir(parents=True)
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "a.txt").write_text("a\n")
        git(self.repo, "add", ".")
        git(self.repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", "commit", "-qm", "one")
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, '2026-12-22T00:00:00Z')", (str(self.repo.resolve()),))
        self.settings = Settings(launch_roots=(str(self.root),), remote_control=False)
        self.tmux = FakeTmux()

    def launch(self, **kw):
        return control.launch(self.db, self.data, self.tmux, self.a, self.settings, cwd=str(self.repo), name="Fix it",
                              prompt="Fix the bug", **kw)


class LaunchTest(LaunchBase):
    def test_refused_until_allowed_installed_and_budgeted(self):
        with self.assertRaisesRegex(Refused, "not allowed in this project"):
            self.launch()
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        budget.set_mode(self.db, "grok", "cap")                         # paying per use: a cap is needed
        with self.assertRaisesRegex(Refused, "no weekly budget"):
            self.launch()
        self.a.executable = lambda: None
        with self.assertRaisesRegex(Refused, "not installed"):
            self.launch()
        self.assertEqual(self.tmux.started, [])

    def test_a_worktree_the_prompt_in_the_inbox_and_no_claude_token(self):
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        budget.set_budget(self.db, "grok", 5)
        out = self.launch()
        name, cwd, argv, env = self.tmux.started[0]
        self.assertEqual(cwd, str((self.root / "alpha.grok-fix-it").resolve()))
        self.assertEqual(argv[:3], [sys.executable, "-I", str(grok.RUNNER)])
        self.assertNotIn("with_token", " ".join(argv))
        wt = worktrees.of(self.db, cwd)
        self.assertEqual(wt["branch"], "agent/grok/fix-it")
        self.assertEqual(allow.project_of(self.db, cwd), str(self.repo.resolve()))   # the worktree is the project's
        inbox = list((self.data / "grok/inbox" / out["agent_session_id"]).glob("*.json"))
        item = json.loads(inbox[0].read_text())
        self.assertTrue(item["text"].startswith("[Nightdesk] You are working in " + cwd))
        self.assertIn("report --tests", item["text"])
        self.assertTrue(item["text"].endswith("Fix the bug"))
        self.launch()                                                    # a second one gets its own tree
        self.assertEqual(self.tmux.started[1][1], str((self.root / "alpha.grok-fix-it-2").resolve()))

    def test_outside_git_is_refused(self):
        plain = self.root / "plain"
        plain.mkdir()
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, agents, created_at) VALUES (?, '[\"grok\"]', '2026-12-22T00:00:00Z')",
                         (str(plain.resolve()),))
        budget.set_budget(self.db, "grok", 5)
        with self.assertRaisesRegex(Refused, "not a git repository"):
            control.launch(self.db, self.data, self.tmux, self.a, self.settings, cwd=str(plain), name="X", prompt="y")


class DeliverTest(Base):
    def setUp(self):
        super().setUp()
        self.asid = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5d"
        with self.db as conn:
            self.sid, _ = ledger.ensure_session(conn, "grok", self.asid, status_if_new="live", cwd=str(self.tmp))
            conn.execute("UPDATE sessions SET activity='idle' WHERE session_id=?", (self.sid,))
            self.asker, _ = ledger.ensure_session(conn, "claude", "c-1", status_if_new="live", name="Asker",
                                                  name_source="user")
        row = dict(self.db.query("SELECT * FROM sessions WHERE session_id=?", (self.sid,))[0])
        p = mock.patch.object(control, "prove", lambda db, tmux, adapter, sid: (row, object()))
        p.start()
        self.addCleanup(p.stop)

    def inbox(self):
        return sorted((self.data / "grok/inbox" / self.asid).glob("*.json"))

    def test_mail_goes_to_the_inbox_not_the_screen(self):
        budget.set_budget(self.db, "grok", 5)
        mid = mail.send(self.db, self.sid, "Please add a test", sender=self.asker, kind="mail")
        self.assertEqual(mail.deliver(self.db, None, {"grok": self.a}), 1)
        item = json.loads(self.inbox()[0].read_text())
        self.assertEqual((item["from_session"], item["msg_id"]), (self.asker, mid))
        self.assertIn("[Nightdesk mail from Asker]", item["text"])
        self.assertEqual(self.db.query("SELECT activity FROM sessions WHERE session_id=?", (self.sid,))[0][0], "working")

    def test_no_budget_holds_it(self):
        budget.set_mode(self.db, "grok", "cap")
        mail.send(self.db, self.sid, "Please add a test", sender=self.asker, kind="mail")
        self.assertEqual(mail.deliver(self.db, None, {"grok": self.a}), 0)
        self.assertEqual(self.inbox(), [])
        self.assertIn("no weekly budget", self.db.query("SELECT note FROM messages")[0][0])


class VisibleTest(LaunchBase):
    def test_the_transcript_is_known_at_launch(self):
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        out = self.launch()
        path = self.db.query("SELECT transcript_path FROM sessions WHERE session_id=?", (out["session_id"],))[0][0]
        self.assertEqual(path, str(self.data / "grok/transcripts" / f"{out['agent_session_id']}.jsonl"))

    def test_not_signed_in_reaches_the_board_once_and_closes_itself(self):
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        out = self.launch()
        done = self.data / "grok/done"
        done.mkdir(parents=True)
        fail = {"sessionId": out["agent_session_id"], "fromSession": None, "exit": 1, "ts": ledger.now_iso(),
                "text": "Not signed in. To authenticate without a browser, run:\n  grok login --device-code"}
        for n in (1, 2):
            (done / f"{n}-a.json").write_text(json.dumps(fail))
            handoff.drain(self.db, self.data)
        items = self.db.query("SELECT id, summary, state FROM items")
        self.assertEqual(len(items), 1)                                  # once, not per failed turn
        self.assertIn("run `grok login`", items[0]["summary"])
        (done / "3-a.json").write_text(json.dumps(dict(fail, exit=0, text="ok")))
        handoff.drain(self.db, self.data)
        self.assertEqual(self.db.query("SELECT state FROM items")[0][0], "done")

    def test_other_failures_post_nothing(self):
        self.assertIsNone(handoff.signin(self.db, "grok", "s", False, "[grok exited with code 3] boom"))
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM items")[0][0], 0)


class ClaudeExtrasTest(TempCase):
    def test_only_what_goes_beyond_nightdesks_hook(self):
        d = self.tmp / "claudecfg"
        d.mkdir()
        self.assertEqual(grok.claude_extras(d), [])
        ours = {"hooks": [{"command": "/usr/bin/python3 /x/hooks/nightdesk_hook.py || true"}]}
        (d / "settings.json").write_text(json.dumps({"hooks": {"Stop": [ours], "SessionStart": [ours]},
                                                     "permissions": {"allow": [], "defaultMode": "auto"}}))
        self.assertEqual(grok.claude_extras(d), [])                 # only Nightdesk's hook: no note
        (d / "settings.json").write_text(json.dumps({"hooks": {"Stop": [ours, {"hooks": [{"command": "other.sh"}]}]},
                                                     "permissions": {"allow": ["Bash(ls)", "Read"], "deny": ["Bash(rm*)"]},
                                                     "env": {"SECRET": "never-read"}}))
        (d / "skills" / "one").mkdir(parents=True)
        out = grok.claude_extras(d)
        self.assertEqual(out, ["1 other hook", "2 allow rules", "1 deny rule", "1 skill folder"])
        self.assertNotIn("never-read", " ".join(out))

    def test_the_page_shows_a_plain_note_only_with_extras(self):
        js = (REPO / "web/static/app.js").read_text()
        self.assertIn('if (a.installed && !off && (a.claude_extras || []).length)', js)
        self.assertNotIn("Grok still reads Claude Code's settings", js)


class BudgetTest(TempCase):
    def test_a_plan_is_the_default_and_holds_nothing(self):
        self.assertEqual(budget.mode(self.db, "grok"), "plan")
        budget.check(self.db, "grok")                                   # no budget needed
        budget.record(self.db, "grok", "s", ledger.now_iso(), None)      # an unpriced turn holds nothing on a plan
        budget.record(self.db, "grok", "s", ledger.now_iso(), 99.0)
        budget.check(self.db, "grok")
        self.assertEqual(budget.status(self.db, "grok")["turns"], 2)    # still shown
        with self.assertRaises(Refused):
            budget.set_mode(self.db, "grok", "free")

    def test_the_card_shows_grok_s_own_tokens_and_cost_over_5_hours_and_7_days(self):
        """Owner item 698: Grok's own per-turn figures, summed; no percent (Grok reports no plan limit)."""
        from datetime import datetime, timedelta, timezone
        now = time.time()
        at = lambda hours: (datetime.fromtimestamp(now, timezone.utc) - timedelta(hours=hours)).isoformat()
        usage = {"input_tokens": 12512, "output_tokens": 31, "cache_creation_input_tokens": 0,
                 "cache_read_input_tokens": 7040, "reasoning_tokens": 30, "total_tokens": 19583}
        budget.record(self.db, "grok", "s", at(1), 0.02873, usage)                # this afternoon
        budget.record(self.db, "grok", "s", at(30), 0.5, {"input_tokens": 1000, "output_tokens": 10})   # yesterday
        budget.record(self.db, "grok", "s", at(2), None, None)                    # reported nothing
        five, week = budget.totals(self.db, "grok", now)
        self.assertEqual((five["label"], five["turns"], five["tokens"], five["cache_read"]), ("5h", 2, 12543, 7040))
        self.assertEqual((five["cost"], five["unknown_tokens"], five["unknown_cost"]), (0.0287, 1, 1))   # never 0 for it
        self.assertEqual((week["turns"], week["tokens"], week["cost"]), (3, 13553, 0.5287))
        self.assertNotIn("used_pct", five)                                         # no limit: no bar

    def test_a_turn_whose_report_mail_is_refused_is_counted_once(self):
        from nightdesk.ids import session_id
        d = self.data / "grok" / "done"
        d.mkdir(parents=True, exist_ok=True)
        (d / "1-turn.json").write_text(json.dumps({"sessionId": "11111111-1111-4111-8111-111111111111", "exit": 0,
                                                   "text": "x", "costUsd": 0.5, "usage": {"input_tokens": 9,
                                                   "output_tokens": 1}, "ts": ledger.now_iso()}))
        with mock.patch.object(handoff, "recipients", lambda *a: ["someone"]), \
                mock.patch.object(mail, "send", side_effect=Refused("This session has sent 30 messages")):
            handoff.drain(self.db, self.data)
            handoff.drain(self.db, self.data)                                   # the next tick: not counted again
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM agent_spend")[0]["n"], 1)

    def _capped_turn(self, me="Grok Helper", one="Reader One", two="Reader Two"):
        """A Grok session at the hourly mail cap with a finished turn, and two readers of its report."""
        asid = "22222222-2222-4222-8222-222222222222"
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "grok", asid, status_if_new="live", name=me, name_source="user")
            a, _ = ledger.ensure_session(conn, "claude", "c-a", status_if_new="live", name=one, name_source="user")
            b, _ = ledger.ensure_session(conn, "claude", "c-b", status_if_new="live", name=two, name_source="user")
            for _ in range(mail.AGENT_PER_HOUR - 1):          # one short of the cap: the first report fills it
                conn.execute("INSERT INTO messages(ts, sender, to_session_id, kind, text, state) VALUES (?,?,?,?,?,?)",
                             (ledger.now_iso(), sid, a, "mail", "earlier", "delivered"))
        d = self.data / "grok" / "done"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"1-{asid}.json"
        f.write_text(json.dumps({"sessionId": asid, "exit": 0, "text": "the review", "costUsd": 0.1, "ts": ledger.now_iso()}))
        return sid, a, b, f

    def _turn(self, n, asid="22222222-2222-4222-8222-222222222222", text="later turn", ts=None):
        f = self.data / "grok" / "done" / f"{n}-{asid}.json"
        f.write_text(json.dumps({"sessionId": asid, "exit": 0, "text": text, "costUsd": 0.1, "ts": ts or ledger.now_iso()}))
        return f

    def _reports(self, to):
        return self.db.query("SELECT COUNT(*) n FROM messages WHERE to_session_id=? AND text LIKE '%the review%'",
                             (to,))[0]["n"]

    def test_a_report_refused_at_the_mail_cap_is_kept_and_retried_only_for_who_missed_it(self):
        sid, a, b, f = self._capped_turn()
        with mock.patch.object(handoff, "recipients", lambda *x: [a, b]):
            handoff.drain(self.db, self.data)
            self.assertTrue(f.exists())                                       # kept: reviewq sees the turn not over
            self.assertEqual((self._reports(a), self._reports(b)), (1, 0))
            handoff.drain(self.db, self.data)                                 # still capped: nothing new, still kept
            self.assertTrue(f.exists())
            with self.db as conn:                                             # an hour on, the cap has room again
                conn.execute("UPDATE messages SET ts='2020-01-01T00:00:00.000Z' WHERE sender=?", (sid,))
            handoff.drain(self.db, self.data)
        self.assertFalse(f.exists())
        self.assertEqual((self._reports(a), self._reports(b)), (1, 1))        # Reader One was not mailed twice
        self.assertEqual(self.db.query("SELECT COUNT(*) n FROM agent_spend")[0]["n"], 1)
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'report_%'"))
        self.assertFalse(self.db.query("SELECT 1 FROM items"))

    def test_a_report_still_refused_after_an_hour_is_given_up_on_the_board(self):
        sid, a, b, f = self._capped_turn()
        with mock.patch.object(handoff, "recipients", lambda *x: [a, b]):
            handoff.drain(self.db, self.data)
            with self.db as conn:
                conn.execute("UPDATE kv SET value=? WHERE key LIKE 'report_retry:%'",
                             (str(time.time() - handoff.REPORT_GIVE_UP - 1),))
            handoff.drain(self.db, self.data)
        self.assertFalse(f.exists())                                          # given up, and said so
        line = self.db.query("SELECT summary, detail, session_id FROM items")
        self.assertEqual(len(line), 1)
        self.assertIn("Grok Helper", line[0]["summary"])
        self.assertIn("Reader Two", line[0]["summary"])
        self.assertNotIn("Reader One", line[0]["summary"])
        self.assertIn("in the last hour", line[0]["detail"])
        self.assertEqual(line[0]["session_id"], sid)
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key LIKE 'report_%'"))

    def test_a_held_turn_runs_signin_once_and_keeps_the_report_it_built_first(self):
        sid, a, b, f = self._capped_turn()
        calls = []
        with mock.patch.object(handoff, "recipients", lambda *x: [a, b]), \
                mock.patch.object(handoff, "signin", lambda *x: calls.append(x)):
            handoff.drain(self.db, self.data)
            turn_ts = json.loads(f.read_text())["ts"]
            self.assertEqual(self.db.query("SELECT value FROM kv WHERE key=?", (f"handoff_since_{sid}",))[0][0], turn_ts)
            with self.db as conn:                       # the next turn runs tests while this report is held
                conn.execute("INSERT INTO test_runs(session_id, cmd, exit, ts) VALUES (?, 'later-tests', 0, ?)",
                             (sid, ledger.now_iso()))
                conn.execute("UPDATE messages SET ts='2020-01-01T00:00:00.000Z' WHERE sender=?", (sid,))
            handoff.drain(self.db, self.data)
        self.assertFalse(f.exists())
        self.assertEqual(len(calls), 1)                                       # no second sign-in check, no false line
        late = self.db.query("SELECT text FROM messages WHERE to_session_id=? AND text LIKE '%the review%'", (b,))[0][0]
        self.assertNotIn("later-tests", late)                                 # the report built when the turn ended

    def test_held_files_never_hold_back_newer_turns_or_their_cost(self):
        sid, a, b, f = self._capped_turn()
        g = self._turn(2)
        with mock.patch.object(handoff, "recipients", lambda *x: [a, b]):
            handoff.drain(self.db, self.data, limit=1)
            self.assertEqual(self.db.query("SELECT COUNT(*) FROM agent_spend")[0][0], 1)   # the limit: one new file
            handoff.drain(self.db, self.data, limit=1)                        # the held one does not count
        self.assertTrue(f.exists() and g.exists())                            # both held at the cap
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM agent_spend")[0][0], 2)

    def test_the_give_up_line_fits_the_board_with_long_names_and_a_refused_one_is_logged(self):
        long = lambda w: (w + " ") * 16                                       # 80-odd characters each
        sid, a, b, f = self._capped_turn(me=long("helper").strip(), one=long("one").strip(), two=long("two").strip())
        (self.data / "logs").mkdir(parents=True, exist_ok=True)
        with mock.patch.object(handoff, "recipients", lambda *x: [a, b]):
            handoff.drain(self.db, self.data)
            with self.db as conn:
                conn.execute("UPDATE kv SET value=? WHERE key LIKE 'report_retry:%'",
                             (str(time.time() - handoff.REPORT_GIVE_UP - 1),))
            from nightdesk import board
            with mock.patch.object(board, "add", side_effect=Refused("no")):
                handoff.drain(self.db, self.data)
            self.assertTrue(f.exists())                                       # not said yet: kept
            self.assertIn("board note refused", (self.data / "logs" / "actions.log").read_text())
            handoff.drain(self.db, self.data)
        self.assertFalse(f.exists())
        line = self.db.query("SELECT summary, detail FROM items")[0]
        self.assertLessEqual(len(line["summary"]), 300)
        self.assertIn("1 recipient(s) (two two", line["summary"])              # short names, clipped
        self.assertIn(long("two").strip(), line["detail"])

    def test_a_half_done_spend_migration_heals_on_the_next_start(self):
        import sqlite3
        from nightdesk.db import DB
        path = self.tmp / "half.sqlite"
        c = sqlite3.connect(path)
        c.execute("CREATE TABLE agent_spend(id INTEGER PRIMARY KEY, agent TEXT NOT NULL, session_id TEXT, ts TEXT NOT NULL,"
                  " cost_usd REAL, tokens INTEGER)")                           # stopped after the first ALTER
        c.commit()
        c.close()
        db = DB(path)
        self.assertIn("cache_read", {r[1] for r in db.query("PRAGMA table_info(agent_spend)")})
        budget.totals(db, "grok")                                               # the card reads again

    def test_none_set_spent_and_unknown(self):
        budget.set_mode(self.db, "grok", "cap")
        with self.assertRaisesRegex(Refused, "no weekly budget"):
            budget.check(self.db, "grok", "Grok Build")
        budget.set_budget(self.db, "grok", 1)
        budget.check(self.db, "grok")
        budget.record(self.db, "grok", "s", ledger.now_iso(), 0.6)
        budget.check(self.db, "grok")
        budget.record(self.db, "grok", "s", ledger.now_iso(), None)
        with self.assertRaisesRegex(Refused, "did not report their cost"):
            budget.check(self.db, "grok")
        budget.carry_on(self.db, "grok")
        budget.check(self.db, "grok")
        budget.record(self.db, "grok", "s", ledger.now_iso(), 0.5)
        with self.assertRaisesRegex(Refused, "used this week's budget"):
            budget.check(self.db, "grok")
        self.assertEqual(budget.status(self.db, "grok")["spent"], 1.1)
        for bad in ("x", -1, 0, 20000):
            with self.assertRaises(Refused):
                budget.set_budget(self.db, "grok", bad)


class HandoffTest(LaunchBase):
    def test_the_report_comes_from_git_and_reaches_the_asker(self):
        allow.save(self.db, self.data, str(self.repo.resolve()), ["grok"])
        budget.set_budget(self.db, "grok", 5)
        with self.db as conn:
            asker, _ = ledger.ensure_session(conn, "claude", "c-2", status_if_new="live", name="Asker", name_source="user")
        out = self.launch(parent_session_id=asker)
        wt = self.tmux.started[0][1]
        (Path(wt) / "b.txt").write_text("b\n")
        git(wt, "add", ".")
        git(wt, "-c", "user.name=G", "-c", "user.email=g@example.invalid", "commit", "-qm", "two")
        gsid = out["session_id"]
        handoff.run_tests(self.db, gsid, wt, "true")
        done = self.data / "grok/done"
        done.mkdir(parents=True)
        (done / "1-x.json").write_text(json.dumps({"sessionId": out["agent_session_id"], "fromSession": None, "exit": 0,
                                                    "text": "All fixed, trust me.", "costUsd": 0.3, "ts": ledger.now_iso()}))
        self.assertEqual(handoff.drain(self.db, self.data), 1)
        m = self.db.query("SELECT * FROM messages")[0]
        self.assertEqual((m["to_session_id"], m["sender"]), (asker, gsid))
        for need in ("built by Nightdesk from git", "agent/grok/fix-it", "1 commit(s)", "b.txt",
                     "passed (exit 0): true", "Its own words (not checked by Nightdesk):", "All fixed, trust me.",
                     "run the tests yourself"):
            self.assertIn(need, m["text"])
        self.assertEqual(budget.status(self.db, "grok")["spent"], 0.3)
        self.assertEqual(list(done.glob("*.json")), [])                  # handled once


class OwnerOnlyTest(unittest.TestCase):
    def test_only_the_page_sets_a_budget(self):
        import re
        callers = sorted(f.name for f in (REPO / "nightdesk").rglob("*.py")
                         if f.name != "budget.py" and re.search(r"\bbudget\.(set_budget|carry_on|set_mode)\b", f.read_text()))
        self.assertEqual(callers, ["server.py"])


class IdentityTest(unittest.TestCase):
    def test_a_grok_session_is_known_by_its_runner_variables(self):
        from nightdesk import cli
        with mock.patch.dict(os.environ, {"NIGHTDESK_AGENT": "grok", "NIGHTDESK_AGENT_SESSION_ID": "g-9"}, clear=False):
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            self.assertEqual(cli._me(), session_id("grok", "g-9"))
            self.assertFalse(cli._at_terminal())
        with mock.patch.dict(os.environ, {"NIGHTDESK_AGENT": "nobody", "NIGHTDESK_AGENT_SESSION_ID": "g-9"}):
            os.environ.pop("CLAUDE_CODE_SESSION_ID", None)
            with mock.patch.object(cli, "_at_terminal", lambda: False), self.assertRaises(SystemExit):
                cli._me()


class ScreensTest(unittest.TestCase):
    def test_grok_panes_are_never_read_as_dialogs(self):
        p = (REPO / "nightdesk/prompts.py").read_text()
        self.assertIn('getattr(adapter, "typed", True) is False', p)
        s = (REPO / "nightdesk/standing.py").read_text()
        self.assertIn('getattr(adapter, "typed", True) is not False', s)

    def test_the_page_hides_claude_options_for_grok(self):
        js = (REPO / "web/static/app.js").read_text()
        self.assertIn("copts.hidden = second;", js)
        self.assertIn('m.foot.querySelectorAll(".claudeonly")', js)
        self.assertIn("async function secondAgentsAdmin(body)", js)


if __name__ == "__main__":
    unittest.main()
