"""Launch, resume, end and reply, on a throwaway tmux socket with `sleep` and `cat` as stand-ins."""
import inspect
import json
import os
import shutil
import subprocess
import time
import unittest

from nightdesk import control, ledger, mail, procs, tmuxctl
from nightdesk.config import Settings
from tests.util import TempCase


class FakeAdapter:
    name = "claude"
    genuine = True
    argv = ["sleep", "300"]

    def live(self):
        return {}

    def launch_argv(self, asid, **kw):
        self.last = kw
        return list(self.argv)

    def resume_argv(self, asid, **kw):
        self.last_resume = kw
        return list(self.argv)

    def models(self):
        return [{"id": "model-a", "label": "a", "main": True}]

    def efforts(self):
        return ["low", "medium", "high"]

    def named_agents(self):
        return []

    def is_agent_process(self, pid):
        return self.genuine

    def executable(self):
        return "/usr/bin/claude-test"


@unittest.skipUnless(shutil.which("tmux"), "tmux is not installed")
class ControlTest(TempCase):
    def setUp(self):
        super().setUp()
        (self.data / "launches").mkdir()
        self.tmux = tmuxctl.Tmux(f"nd-test-{os.getpid()}")
        self.a = FakeAdapter()
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.settings = Settings(launch_roots=(str(self.tmp),), remote_control=False)

    def tearDown(self):
        self.tmux.kill_server()
        super().tearDown()

    def launch(self, **kw):
        kw.setdefault("cwd", str(self.work))
        kw.setdefault("name", "demo")
        return control.launch(self.db, self.data, self.tmux, self.a, self.settings, **kw)

    def come_alive(self, res, activity="idle"):
        """Do what the SessionStart hook would do: tie the pane's process to the session."""
        pane = next(p for p in self.tmux.panes() if p.session == res["tmux_session"])
        with self.db as conn:
            ledger.open_run(conn, res["session_id"], pane.pid, procs.proc_start(pane.pid), procs.boot_id(), None, "t")
            ledger.set_live(conn, res["session_id"])
            ledger.set_activity(conn, res["session_id"], activity, "t")
        return pane

    def test_workers_start_with_remote_control_off_and_keep_it_on_resume(self):
        self.settings.remote_control = True                 # the project setting, as on a real install
        proj = self.launch(name="proj")
        self.assertIs(self.a.last["remote_control"], True)
        work = self.launch(name="worker", worker=True)
        self.assertIs(self.a.last["remote_control"], False)  # remote_control_workers is off by default
        self.assertIs(control.remote_of(self.db, proj["session_id"], self.settings), True)
        self.assertIs(control.remote_of(self.db, work["session_id"], self.settings), False)
        self.assertIs(control.remote_of(self.db, "no-such-session", self.settings), True)   # unrecorded: as before
        self.settings.remote_control = False             # the owner changes the project setting:
        self.assertIs(control.remote_of(self.db, proj["session_id"], self.settings), False)   # project sessions follow
        self.assertIs(control.remote_of(self.db, work["session_id"], self.settings), False)   # the worker keeps its own
        self.settings.remote_control = True
        self.settings.remote_control_workers = True
        w2 = self.launch(name="worker2", worker=True)
        self.assertIs(self.a.last["remote_control"], True)
        self.assertIs(control.remote_of(self.db, w2["session_id"], self.settings), True)
        self.settings.remote_control_workers = False     # turned off later: it reaches workers started while on
        self.assertIs(control.remote_of(self.db, w2["session_id"], self.settings), False)

    def test_a_resumed_session_keeps_every_block_its_launch_had(self):
        night = ["Bash(git push *)", "Bash(gh pr merge *)"]
        res = self.launch(name="night", disallowed=list(night))
        rev = self.launch(name="review", read_only=True)
        from nightdesk import guard
        for r, want in ((res, night), (rev, list(control.READ_ONLY_DISALLOWED))):
            rules = guard.resume_rules(self.db, r["session_id"], "claude", True, str(self.work))["disallowed"]
            for b in want + list(guard.CLAUDE_REWRITE):
                self.assertIn(b, rules)
        with self.db as conn:
            conn.execute("UPDATE sessions SET status='ended' WHERE session_id=?", (res["session_id"],))
        self.tmux.kill_session(res["tmux_session"])
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"])
        for b in night:
            self.assertIn(b, self.a.last_resume["disallowed"])

    def test_clear_after_resuming_back_takes_the_conversation_the_process_ran_last(self):
        self.settings.remote_control = True
        work = self.launch(name="worker", worker=True, disallowed=["Bash(git push *)"])
        pane = self.come_alive(work)
        from nightdesk import ledger as L, guard
        old = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?",
                            (work["session_id"],))[0]["agent_session_id"]
        proc = {"agent_pid": pane.pid, "agent_proc_start": procs.proc_start(pane.pid), "boot_id": procs.boot_id(),
                "cwd": str(self.work)}
        seq = [(old, "SessionEnd", None, "2027-01-01T00:00:01.000Z"), ("other-b", "SessionStart", "resume", "2027-01-01T00:00:02.000Z"),
               ("other-b", "SessionEnd", None, "2027-01-01T00:00:03.000Z"), (old, "SessionStart", "resume", "2027-01-01T00:00:04.000Z"),
               (old, "SessionEnd", None, "2027-01-01T00:00:05.000Z"), ("after-clear", "SessionStart", "clear", "2027-01-01T00:00:06.000Z")]
        with self.db as conn:
            for n, (asid, ev, src, ts) in enumerate(seq):
                L.apply_event(conn, {"agent": "claude", "agent_session_id": asid, "event": ev, "event_id": f"seq-{n}",
                                     "ts": ts, **({"source": src} if src else {}), **proc})
        new = self.db.query("SELECT session_id FROM sessions WHERE agent_session_id='after-clear'")[0]["session_id"]
        self.assertIs(control.remote_of(self.db, new, self.settings), False)      # the worker's, not B's
        self.assertIn("Bash(git push *)", guard.resume_rules(self.db, new, "claude", True, str(self.work))["disallowed"])

    def test_clear_never_carries_a_rewrite_approval_and_follows_this_process_only(self):
        work = self.launch(name="worker", worker=True, disallowed=["Bash(git push *)"])
        pane = self.come_alive(work)
        from nightdesk import ledger as L, guard
        with self.db as conn:                            # approved for this session only
            v = json.loads(conn.execute("SELECT value FROM kv WHERE key=?", (f"guard_{work['session_id']}",)).fetchone()[0])
            conn.execute("UPDATE kv SET value=? WHERE key=?", (json.dumps({**v, "rewrite_item": 7}), f"guard_{work['session_id']}"))
        old = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (work["session_id"],))[0]["agent_session_id"]
        proc = {"agent_pid": pane.pid, "agent_proc_start": procs.proc_start(pane.pid), "boot_id": procs.boot_id(),
                "cwd": str(self.work)}
        with self.db as conn:
            L.apply_event(conn, {"agent": "claude", "agent_session_id": old, "event": "SessionStart", "event_id": "p-0",
                                 "source": "startup", "ts": "2027-01-01T00:00:00.000Z", **proc})
            # another process's conversation writes an event just before this one's /clear
            L.apply_event(conn, {"agent": "claude", "agent_session_id": "elsewhere", "event": "SessionStart",
                                 "event_id": "x-0", "source": "startup", "ts": "2027-01-01T00:00:05.000Z",
                                 "agent_pid": 999993, "agent_proc_start": 1, "boot_id": procs.boot_id()})
            L.apply_event(conn, {"agent": "claude", "agent_session_id": "after-clear-2", "event": "SessionStart",
                                 "event_id": "p-1", "source": "clear", "ts": "2027-01-01T00:00:06.000Z", **proc})
        new = self.db.query("SELECT session_id FROM sessions WHERE agent_session_id='after-clear-2'")[0]["session_id"]
        g = guard.of(self.db, new)
        self.assertIsNone(g["rewrite_item"])             # the approval stays with the session it was given for
        self.assertIn("Bash(git push *)", g["blocks"])
        for b in guard.CLAUDE_REWRITE:
            self.assertIn(b, guard.resume_rules(self.db, new, "claude", True, str(self.work))["disallowed"])

    def test_a_desk_set_off_stays_off_after_clear_or_removal(self):
        self.settings.remote_control = True
        work = self.launch(name="worker", worker=True)
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (work["session_id"],))[0]["agent_session_id"]
        from nightdesk import standing
        standing.add(self.db, "claude", asid, "Desk", str(self.work), remote_control=False)
        standing.remove(self.db, asid)
        self.assertIs(control.remote_of(self.db, work["session_id"], self.settings), False)

    def test_no_terminal_takeover_lifts_limits_only_the_page(self):
        from nightdesk import guard, relabel, standing
        night = self.launch(name="night", disallowed=["Bash(git push *)"], worker=True)
        rev = self.launch(name="review", read_only=True, worker=True)
        for by in ("owner", night["session_id"]):                # the owner at a terminal, or the session itself
            res = relabel.detach(self.db, self.data, night["session_id"], by)
            self.assertIs(res["blocks"], True)                   # still there, and the CLI says where to lift them
            self.assertIn("Bash(git push *)",
                          guard.resume_rules(self.db, night["session_id"], "claude", True, str(self.work))["disallowed"])
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (rev["session_id"],))[0]["agent_session_id"]
        standing.add(self.db, "claude", asid, "Kept review", str(self.work))         # a terminal's nd standing add
        self.assertIs(guard.has_limits(self.db, rev["session_id"]), True)
        standing.add(self.db, "claude", asid, "Kept review", str(self.work), by_owner=True)   # the page's Keep at a desk
        self.assertIs(guard.has_limits(self.db, rev["session_id"]), False)
        rules = guard.resume_rules(self.db, rev["session_id"], "claude", True, str(self.work))["disallowed"]
        for b in guard.CLAUDE_REWRITE:                           # no history rewrite or force push, still
            self.assertIn(b, rules)

    def test_a_takeover_lifts_a_grok_reviews_read_only_marker_only(self):
        from nightdesk import guard, ledger as L
        with self.db as conn:
            L.ensure_session(conn, "grok", "grok-review-1", status_if_new="ended", cwd=str(self.work))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='grok-review-1'").fetchone()[0]
        d = self.data / "grok" / "readonly"
        d.mkdir(parents=True)
        (d / "grok-review-1").write_text("")
        (d / "another").write_text("")
        with self.db as conn:
            self.assertIs(guard.lift_blocks(conn, sid, self.data), True)
        self.assertFalse((d / "grok-review-1").exists())
        self.assertTrue((d / "another").exists())

    def test_a_desk_has_no_worker_record(self):
        self.settings.remote_control = True
        work = self.launch(name="worker", worker=True)
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (work["session_id"],))[0]["agent_session_id"]
        from nightdesk import standing
        standing.add(self.db, "claude", asid, "Desk", str(self.work))
        self.assertFalse(self.db.query("SELECT 1 FROM kv WHERE key=?", (f"remote_control_{work['session_id']}",)))
        standing.remove(self.db, asid)
        self.assertIs(control.remote_of(self.db, work["session_id"], self.settings), True)   # no longer a worker

    def test_a_worker_that_runs_clear_keeps_remote_control_off(self):
        self.settings.remote_control = True
        work = self.launch(name="worker", worker=True)
        pane = self.come_alive(work)
        from nightdesk import ledger as L
        old_asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?",
                                 (work["session_id"],))[0]["agent_session_id"]
        proc = {"agent_pid": pane.pid, "agent_proc_start": procs.proc_start(pane.pid), "boot_id": procs.boot_id(),
                "cwd": str(self.work)}
        with self.db as conn:                            # Claude Code's order: the old id ends, then the new one starts
            L.apply_event(conn, {"agent": "claude", "agent_session_id": old_asid, "event": "SessionEnd",
                                 "event_id": "clear-0", "payload": {"reason": "clear"}, **proc})
            L.apply_event(conn, {"agent": "claude", "agent_session_id": "after-clear", "event": "SessionStart",
                                 "event_id": "clear-1", "source": "clear", **proc})
            L.apply_event(conn, {"agent": "claude", "agent_session_id": "a-resumed-one", "event": "SessionStart",
                                 "event_id": "resume-1", "source": "resume", **proc})
        new = self.db.query("SELECT session_id FROM sessions WHERE agent_session_id='after-clear'")[0]["session_id"]
        self.assertIs(control.remote_of(self.db, new, self.settings), False)
        other = self.db.query("SELECT session_id FROM sessions WHERE agent_session_id='a-resumed-one'")[0]["session_id"]
        self.assertIs(control.remote_of(self.db, other, self.settings), True)   # /resume: another conversation

    def test_a_desk_that_began_as_a_worker_and_a_detached_worker_get_remote_control_back(self):
        self.settings.remote_control = True
        work = self.launch(name="worker", worker=True, parent_session_id=None)
        sid = work["session_id"]
        asid = self.db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (sid,))[0]["agent_session_id"]
        from nightdesk import standing
        standing.add(self.db, "claude", asid, "Desk", str(self.work), remote_control=True)
        self.assertIs(control.remote_of(self.db, sid, self.settings), True)        # the desk's own column wins
        standing.add(self.db, "claude", asid, "Desk", str(self.work), remote_control=False)
        self.assertIs(control.remote_of(self.db, sid, self.settings), False)
        standing.add(self.db, "claude", asid, "Desk", str(self.work), remote_control=True)
        self.settings.remote_control = False             # the owner turned Remote Control off: no desk gets it
        self.assertIs(control.remote_of(self.db, sid, self.settings), False)
        self.settings.remote_control = True
        w2 = self.launch(name="worker2", worker=True)
        with self.db as conn:
            conn.execute("UPDATE sessions SET parent_session_id=? WHERE session_id=?", (sid, w2["session_id"]))
        from nightdesk import relabel
        self.assertIs(control.remote_of(self.db, w2["session_id"], self.settings), False)
        relabel.detach(self.db, self.data, w2["session_id"], "owner")                # now the owner's
        self.assertIs(control.remote_of(self.db, w2["session_id"], self.settings), True)

    @unittest.skipUnless(os.path.isdir("/proc"), "no /proc here")
    def test_a_long_prompt_with_the_full_night_list_still_starts(self):
        from nightdesk import clock, guard, procs as P
        class PromptAdapter(FakeAdapter):                # puts the prompt last on its command, as Claude Code's does
            def launch_argv(self, asid, **kw):
                self.last = kw
                rules = kw.get("disallowed") or []
                return ["sh", "-c", "sleep 300", "x", "--disallowedTools", ",".join(rules), kw["prompt"]]
        a = PromptAdapter()
        prompt = "Tidy the notes. " + "x" * 15_000
        res = control.launch(self.db, self.data, self.tmux, a, self.settings, cwd=str(self.work), name="long",
                             prompt=prompt, disallowed=list(clock.NIGHT_BLOCK))
        pane = next(p for p in self.tmux.panes() if p.session == res["tmux_session"])
        args, deadline = [], time.time() + 10
        while time.time() < deadline:                    # with_prompt.py execs the command in place
            with open(f"/proc/{pane.pid}/cmdline", "rb") as f:
                args = f.read().split(b"\0")
            if args and args[0] == b"sh":
                break
            time.sleep(0.2)
        self.assertEqual(args[0], b"sh")
        self.assertTrue(prompt.encode() in args, "the whole prompt reached the session, from its file")
        self.assertNotIn(b"@nightdesk-prompt-from-file", args)
        for b in guard.CLAUDE_REWRITE:
            self.assertIn(b, a.last["disallowed"])

    def test_a_prompt_the_kernel_would_refuse_is_refused_at_launch(self):
        for prompt, said in (("й" * 80_000, "KB once written out"), ("a\0b", "NUL")):
            with self.assertRaisesRegex(control.Refused, said):
                self.launch(name="big", prompt=prompt)
        self.assertFalse(self.db.query("SELECT 1 FROM sessions WHERE name='big'"))   # refused before anything was made

    def test_the_prompt_file_path_is_absolute_and_a_failed_start_says_why(self):
        import subprocess as sp, sys as _sys
        from nightdesk import with_prompt
        f = self.tmp / "p.txt"
        f.write_text("hello", encoding="utf-8")
        r = sp.run([_sys.executable, "-I", with_prompt.__file__, str(f), "--", "/no/such/program", with_prompt.MARK],
                   capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("Nightdesk could not start this session", r.stderr)
        self.assertIn(".resolve()", inspect.getsource(control.launch))

    def test_launch_then_end(self):
        res = self.launch(prompt="do the thing; rm -rf /", model="model-a", effort="high")
        self.assertEqual(self.status(res["session_id"]), "starting")
        self.assertEqual(self.a.last["prompt"], "do the thing; rm -rf /")       # one argv element, untouched
        self.assertEqual(len(list((self.data / "launches").glob("*.prompt.txt"))), 1)
        pane = self.come_alive(res)
        out = control.end(self.db, self.data, self.tmux, self.a, res["session_id"])
        self.assertEqual(out, {"ended": True, "pid": pane.pid})
        self.assertIsNone(procs.proc_start(pane.pid))                           # the consequence, not the call
        self.assertEqual(self.status(res["session_id"]), "killed")
        self.assertIn("end session=", (self.data / "logs" / "actions.log").read_text())

    def test_refusals_say_why(self):
        cases = [
            (dict(cwd="/"), "outside the folders"),
            (dict(cwd=str(self.tmp / "nope")), "no folder"),
            (dict(name="   "), "name"),
            (dict(model="made-up"), "does not list a model"),
            (dict(effort="ludicrous"), "does not list an effort"),
            (dict(agent_name="ghost"), "no agent file"),
            (dict(prompt="x" * (control.MAX_PROMPT_CHARS + 1)), "characters"),
        ]
        for kw, expect in cases:
            with self.assertRaises(control.Refused) as cm:
                self.launch(**kw)
            self.assertIn(expect, str(cm.exception))
        self.assertEqual(self.tmux.panes(), [])                                 # nothing was started
        (self.tmp / "link").symlink_to("/")
        with self.assertRaises(control.Refused):
            self.launch(cwd=str(self.tmp / "link"))                             # a link out of the root is still out

    def test_never_a_second_copy(self):
        res = self.launch()
        with self.assertRaises(control.Refused) as cm:
            control.resume(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"])
        self.assertIn("already running", str(cm.exception))
        self.assertEqual(len(self.tmux.panes()), 1)
        again = self.launch()                                                    # same name: a distinct tmux session
        self.assertNotEqual(again["tmux_session"], res["tmux_session"])

    def test_end_refuses_without_proof(self):
        res = self.launch()
        self.a.genuine = False
        with self.assertRaises(control.Refused):                                # starting, but not the agent program
            control.end(self.db, self.data, self.tmux, self.a, res["session_id"])
        self.a.genuine = True
        pane = self.come_alive(res)
        self.a.genuine = False
        with self.assertRaises(control.Refused) as cm:
            control.end(self.db, self.data, self.tmux, self.a, res["session_id"])
        self.assertIn("not the Claude Code program", str(cm.exception))
        self.a.genuine = True
        with self.db as conn:                                                   # a process outside our tmux
            sid, _ = ledger.ensure_session(conn, "claude", "elsewhere")
            ledger.open_run(conn, sid, os.getpid(), procs.proc_start(os.getpid()), procs.boot_id(), None, "t")
        with self.assertRaises(control.Refused) as cm:
            control.end(self.db, self.data, self.tmux, self.a, sid)
        self.assertIn("not running inside Nightdesk's tmux", str(cm.exception))
        self.assertIsNotNone(procs.proc_start(pane.pid))                        # and nothing was killed
        self.assertEqual(self.status(res["session_id"]), "live")

    def test_resume_an_ended_session_and_expire_one_that_never_starts(self):
        res = self.launch()
        self.come_alive(res)
        control.end(self.db, self.data, self.tmux, self.a, res["session_id"])
        control.resume(self.db, self.data, self.tmux, self.a, self.settings, res["session_id"])
        self.assertEqual(self.status(res["session_id"]), "starting")
        self.assertEqual(control.expire_unstarted(self.db), 0)
        self.assertEqual(control.expire_unstarted(self.db, now=time.time() + 500), 1)
        row = self.db.query("SELECT status, end_reason FROM sessions WHERE session_id=?", (res["session_id"],))[0]
        self.assertEqual(tuple(row), ("lost", "did not start"))

    def test_reply_is_typed_only_into_an_idle_session(self):
        out = self.work / "typed.txt"
        self.a.argv = ["sh", "-c", f"cat > {out}"]
        res = self.launch()
        self.come_alive(res, activity="working")
        sid = res["session_id"]
        mid = mail.send(self.db, sid, "hello $(touch pwned) `id`\nsecond line")
        self.assertEqual(mail.deliver(self.db, self.tmux, {"claude": self.a}), 0)
        self.assertIn("busy", mail.pending(self.db, sid)[0]["note"])
        with self.db as conn:   # a state Nightdesk does not know: still held, and the note says so
            conn.execute("UPDATE sessions SET activity=NULL WHERE session_id=?", (sid,))
        self.assertEqual(mail.deliver(self.db, self.tmux, {"claude": self.a}), 0)
        self.assertIn("cannot tell", mail.pending(self.db, sid)[0]["note"])
        with self.db as conn:
            ledger.set_activity(conn, sid, "idle", "t")
        self.assertEqual(mail.deliver(self.db, self.tmux, {"claude": self.a}), 1)
        time.sleep(0.4)
        self.assertEqual(out.read_text(), "hello $(touch pwned) `id`\nsecond line\n")
        self.assertFalse((self.work / "pwned").exists())
        self.assertEqual(mail.pending(self.db, sid), [])
        self.assertEqual(self.db.query("SELECT state FROM messages WHERE id=?", (mid,))[0][0], "delivered")
        mail.send(self.db, sid, "one more")                                     # the session now counts as working
        self.assertEqual(mail.deliver(self.db, self.tmux, {"claude": self.a}), 0)

    def test_reply_waits_while_a_dialog_is_open(self):
        self.a.argv = ["sh", "-c", "printf 'Do you want to proceed?\\n❯ 1. Yes\\n  2. No\\n'; sleep 300"]
        res = self.launch()
        self.come_alive(res)
        time.sleep(0.4)
        mid = mail.send(self.db, res["session_id"], "hello")
        self.assertEqual(mail.deliver(self.db, self.tmux, {"claude": self.a}), 0)
        self.assertIn("dialog", mail.pending(self.db, res["session_id"])[0]["note"])
        self.assertTrue(mail.cancel(self.db, mid))
        self.assertFalse(mail.cancel(self.db, mid))

    def test_empty_and_oversized_messages_are_refused(self):
        res = self.launch()
        for text in ("", "   \n", "x" * (mail.MAX_CHARS + 1)):
            with self.assertRaises(control.Refused):
                mail.send(self.db, res["session_id"], text)
        with self.assertRaises(control.Refused):
            mail.send(self.db, "no-such", "hi")


if __name__ == "__main__":
    unittest.main()


class UploadsTest(TempCase):
    def test_stored_by_hash_and_typed_by_bytes(self):
        from nightdesk import uploads
        png = b"\x89PNG\r\n\x1a\n" + b"x" * 50
        a = uploads.save(self.data, png, "../../etc/passwd.exe")
        b = uploads.save(self.data, png, "second name.png")
        self.assertEqual(a["path"], b["path"])                      # the same bytes are stored once
        self.assertTrue(a["path"].endswith(".png") and a["image"])  # the bytes decide, not the name
        self.assertEqual(os.path.dirname(a["path"]), str(self.data / "uploads"))
        self.assertEqual(os.stat(a["path"]).st_mode & 0o777, 0o600)
        self.assertEqual(a["name"], "passwd.exe")
        doc = uploads.save(self.data, b"hello", "notes.TXT")
        self.assertEqual((doc["path"][-4:], doc["image"]), (".txt", False))
        with self.assertRaises(ValueError):
            uploads.save(self.data, b"", "empty.png")
        from unittest import mock
        with mock.patch.object(uploads, "MAX_BYTES", 10), self.assertRaises(uploads.TooBig):
            uploads.save(self.data, b"x" * 11, "big.bin")
        os.utime(a["path"], (1, 1))
        self.assertEqual(uploads.prune(self.data), 1)


class AdoptRefusalsTest(TempCase):
    """Adopt touches a process outside tmux, so every way it can decline is tested without one."""

    class A(FakeAdapter):
        def __init__(self):
            self.running = {}

        def live(self):
            return self.running

    def setUp(self):
        super().setUp()
        self.tmux = tmuxctl.Tmux(f"nd-test-{os.getpid()}")
        self.a = self.A()
        with self.db as conn:
            self.sid, _ = ledger.ensure_session(conn, "claude", "conv", cwd=str(self.tmp))

    def tearDown(self):
        self.tmux.kill_server()
        super().tearDown()

    def adopt(self):
        return control.adopt(self.db, self.data, self.tmux, self.a, Settings(launch_roots=(str(self.tmp),)), self.sid)

    def info(self, **kw):
        base = dict(pid=os.getpid(), proc_start=procs.proc_start(os.getpid()), activity="idle")
        base.update(kw)
        return type("Info", (), base)()

    def test_refuses_and_touches_nothing(self):
        for running, genuine, expect in [
            ({}, True, "nothing to move"),
            ({"conv": self.info(proc_start=1)}, True, "start time changed"),
            ({"conv": self.info()}, False, "Could not confirm"),
            ({"conv": self.info(activity="working")}, True, "busy"),
            ({"conv": self.info(activity=None)}, True, "busy"),
        ]:
            self.a.running, self.a.genuine = running, genuine
            with self.assertRaises(control.Refused) as cm:
                self.adopt()
            self.assertIn(expect, str(cm.exception))
            self.assertEqual(self.status(self.sid), "live")          # the row was not claimed
        self.assertIsNotNone(procs.proc_start(os.getpid()))          # and this test process is still here


class ExecutableTest(TempCase):
    def test_found_without_path(self):
        from nightdesk.adapters.claude import Adapter
        home = self.tmp / "home"
        (home / ".local" / "bin").mkdir(parents=True)
        exe = home / ".local" / "bin" / "claude"
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)
        old = {k: os.environ.get(k) for k in ("PATH", "HOME")}
        os.environ.update(PATH="/nonexistent", HOME=str(home))
        try:
            self.assertEqual(Adapter(self.tmp).executable(), str(exe))
            exe.chmod(0o644)                                  # not executable: not used
            self.assertIn(Adapter(self.tmp).executable(), (None, "/usr/local/bin/claude", "/usr/bin/claude", "/opt/homebrew/bin/claude"))
        finally:
            for k, v in old.items():
                os.environ[k] = v


def _question_before_start(self):
    """A session can stop at a question before Claude Code reports in. It must stay reachable,
    must not be given up on while its pane lives, and must never get a second copy."""
    if True:
        self.a.argv = ["sh", "-c", "printf 'Is this a project you created or one you trust?\\n ❯ No, exit\\n   Yes, I trust this folder\\n'; sleep 300"]
        res = self.launch()
        sid = res["session_id"]
        time.sleep(0.4)
        s, pane = control.prove(self.db, self.tmux, self.a, sid)                 # reachable while starting
        self.assertEqual(pane.session, res["tmux_session"])
        self.assertIn("trust this folder", control.starting_note(self.tmux, pane))
        later = time.time() + 500
        self.assertEqual(control.expire_unstarted(self.db, now=later, tmux=self.tmux, adapters={"claude": self.a}), 0)
        self.assertEqual(self.status(sid), "starting")
        with self.db as conn:                                                     # even if something marks it lost
            ledger.set_ended(conn, sid, "lost", "test", ledger.now_iso())
        with self.assertRaises(control.Refused) as cm:
            control.resume(self.db, self.data, self.tmux, self.a, self.settings, sid)
        self.assertIn("has not finished starting", str(cm.exception))
        self.assertEqual(len(self.tmux.panes()), 1)
        with self.db as conn:
            conn.execute("UPDATE sessions SET status='starting' WHERE session_id=?", (sid,))
        control.end(self.db, self.data, self.tmux, self.a, sid)                    # and it can be cancelled
        self.assertEqual(self.tmux.panes(), [])
        with self.db as conn:
            conn.execute("UPDATE sessions SET status='starting' WHERE session_id=?", (sid,))
        self.assertEqual(control.expire_unstarted(self.db, now=later, tmux=self.tmux, adapters={"claude": self.a}), 1)


ControlTest.test_question_before_start = _question_before_start


def _typed_once_when_delivered_twice_at_once(self):
    """The reply route and the background loop can deliver at the same moment. Typed once."""
    import threading
    out = self.work / "typed.txt"
    self.a.argv = ["sh", "-c", f"cat > {out}"]
    res = self.launch()
    self.come_alive(res)
    mail.send(self.db, res["session_id"], "only once")
    go = threading.Barrier(3)
    counts = []

    def run():
        go.wait()
        counts.append(mail.deliver(self.db, self.tmux, {"claude": self.a}))
    threads = [threading.Thread(target=run) for _ in range(3)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    time.sleep(0.4)
    self.assertEqual(sorted(counts), [0, 0, 1])
    self.assertEqual(out.read_text(), "only once\n")


ControlTest.test_typed_once_when_delivered_twice_at_once = _typed_once_when_delivered_twice_at_once
