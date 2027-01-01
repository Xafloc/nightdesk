"""One Grok Build session, kept alive in a tmux pane (docs/SECOND-AGENT.md, phase 1).

Grok's headless mode runs one turn and exits, so a session between turns would have no process. This runner is the
session's process instead: it waits for prompts in its inbox folder, runs each one as a headless turn on the same
Grok session id, prints the exchange to its pane, and keeps a record Nightdesk reads:

  <data>/grok/run/<pid>.json         its state: session id, folder, name, busy or idle (written whole, renamed)
  <data>/grok/inbox/<id>/*.json      prompts waiting, oldest first: {"text", "from_session", "msg_id"}
  <data>/grok/transcripts/<id>.jsonl the turns: one line per prompt and per reply
  <data>/grok/done/*.json            one file per finished turn, for the handoff report (handoff.py)

Standard library only, run with -I: it never imports Nightdesk. Nothing is ever typed into a screen.
Grok's flags come from its user guide (14-headless-mode): -p, -s, --resume, --cwd, --output-format json, -m,
--permission-mode, --deny. Its JSON result's field names are not all documented, so they are read defensively.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone

POLL = 1.0
CLIP = 32768          # the longest reply kept, as Grok's own Stop hook clips it
REVIEW_CLIP = 400_000  # a review's reply (owner item 801, Reviewer #221): kept whole, mailed in parts
TAIL = 2000            # the last characters kept when a reply is shortened
ARG_MAX = 100_000                  # a prompt of more bytes goes in a file (--prompt-file); Linux takes 128 KB an argument


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def write_whole(path: str, data: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def append(path: str, data: dict) -> None:
    with open(path, "a") as f:
        f.write(json.dumps(data) + "\n")


def started(transcript: str) -> bool:
    """Grok has this session once one turn finished cleanly; until then each turn starts it with -s."""
    try:
        with open(transcript) as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("type") == "assistant" and d.get("exit") == 0:
                    return True
    except OSError:
        pass
    return False


def write_text(path: str, text: str) -> None:
    """A prompt file, private: created 600, replaced whole."""
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def clip(text: str, limit: int = CLIP) -> str:
    """The reply kept: its start and, past the limit, its last lines too (a review's `FINDINGS: N` comes last)."""
    if len(text) <= limit:
        return text
    return text[:limit - TAIL - 40] + "\n[… shortened by Nightdesk …]\n" + text[-TAIL:]


def result_of(out: str, limit: int = CLIP) -> dict:
    """Grok's --output-format json result: the reply text, usage and cost, whichever names it uses."""
    try:
        d = json.loads(out)
    except ValueError:
        return {"text": clip(out.strip(), limit), "usage": None, "cost": None, "model": None}
    if not isinstance(d, dict):
        return {"text": clip(str(d), limit), "usage": None, "cost": None, "model": None}
    text = next((d[k] for k in ("result", "text", "message", "content", "response") if isinstance(d.get(k), str)), "")
    cost = d.get("total_cost_usd")
    return {"text": clip(text, limit), "stop": d.get("stopReason") if isinstance(d.get("stopReason"), str) else None,
            "usage": d.get("usage") if isinstance(d.get("usage"), dict) else None,
            "cost": float(cost) if isinstance(cost, (int, float)) else None,
            "model": d.get("model") if isinstance(d.get("model"), str) else None}


class Runner:
    def __init__(self, a):
        self.a = a
        root = os.path.join(a.data, "grok")
        self.run_dir, self.done_dir = os.path.join(root, "run"), os.path.join(root, "done")
        self.inbox = os.path.join(root, "inbox", a.session_id)
        tdir = os.path.join(root, "transcripts")
        for d in (self.run_dir, self.done_dir, self.inbox, tdir):
            os.makedirs(d, mode=0o700, exist_ok=True)
        self.transcript = os.path.join(tdir, a.session_id + ".jsonl")
        self.state = os.path.join(self.run_dir, f"{os.getpid()}.json")
        self.child: subprocess.Popen | None = None

    def set(self, status: str) -> None:
        write_whole(self.state, {"pid": os.getpid(), "sessionId": self.a.session_id, "cwd": self.a.cwd,
                                 "name": self.a.name, "status": status, "updatedAt": now()})

    def stop(self, *_):
        if self.child and self.child.poll() is None:
            self.child.terminate()
        try:
            os.unlink(self.state)
        except OSError:
            pass
        sys.exit(0)

    def next_prompt(self) -> tuple[str, dict] | None:
        try:
            names = sorted(n for n in os.listdir(self.inbox) if n.endswith(".json"))
        except OSError:
            return None
        for n in names:
            path = os.path.join(self.inbox, n)
            try:
                with open(path) as f:
                    item = json.load(f)
                if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
                    return path, item
            except (OSError, ValueError):
                pass
            os.replace(path, path + ".bad")          # never read twice, never lost
        return None

    def argv(self, text: str) -> list[str]:
        a = self.a
        if len(text.encode("utf-8")) > ARG_MAX:   # a diff-only review carries the diff: past one argument's limit, a file
            path = os.path.join(self.run_dir, f"prompt-{a.session_id}.txt")
            write_text(path, text)
            argv = [a.grok, "--prompt-file", path, "--output-format", "json", "--cwd", a.cwd]
        else:
            argv = [a.grok, "-p", text, "--output-format", "json", "--cwd", a.cwd]
        # a review (owner item 801): a step limit, and a diff-only one has no tools at all, so it is one model call
        if getattr(a, "max_turns", None):
            argv += ["--max-turns", str(a.max_turns)]
        if getattr(a, "review", None) == "diff":
            argv += ["--tools", "", "--no-subagents", "--disable-web-search"]
        argv += ["--resume", a.session_id] if started(self.transcript) else ["-s", a.session_id]
        if a.model:
            argv += ["-m", a.model]
        if getattr(a, "effort", None):
            argv += ["--reasoning-effort", a.effort]
        if a.permission_mode:
            argv += ["--permission-mode", a.permission_mode]
        for rule in a.deny:
            argv += ["--deny", rule]
        return argv

    def turn(self, path: str, item: dict) -> None:
        text, frm = item["text"], item.get("from_session")
        self.set("busy")
        append(self.transcript, {"type": "user", "uuid": str(uuid.uuid4()), "ts": now(), "sessionId": self.a.session_id,
                                 "cwd": self.a.cwd, "text": text, "fromSession": frm, "msgId": item.get("msg_id")})
        print(f"\n── {item.get('from_label') or 'prompt'} · {now()[11:19]} " + "─" * 30, flush=True)
        print(text[:4000] + ("\n[…]" if len(text) > 4000 else ""), flush=True)
        print("── Grok is working…", flush=True)
        code, r, err = self.run(text)
        if code != 0:
            tail = "\n".join((err or "").strip().splitlines()[-8:])
            r["text"] = (r["text"] + "\n\n" if r["text"] else "") + f"[grok exited with code {code}]" + (f"\n{tail}" if tail else "")
        ts = now()
        append(self.transcript, {"type": "assistant", "uuid": str(uuid.uuid4()), "ts": ts, "sessionId": self.a.session_id,
                                 "cwd": self.a.cwd, "text": r["text"], "exit": code, "usage": r["usage"],
                                 "costUsd": r["cost"], "model": r["model"] or self.a.model,
                                 **({"acpSessionId": r["acp"]} if r.get("acp") else {})})
        write_whole(os.path.join(self.done_dir, f"{int(time.time() * 1000)}-{self.a.session_id}.json"),
                    {"sessionId": self.a.session_id, "cwd": self.a.cwd, "fromSession": frm, "msgId": item.get("msg_id"),
                     "exit": code, "text": r["text"], "costUsd": r["cost"], "usage": r["usage"], "ts": ts,
                     "stopReason": r.get("stop")})
        os.replace(path, path + ".done")
        print(f"── Grok · {ts[11:19]} " + "─" * 30, flush=True)
        print(r["text"] or "(no reply text)", flush=True)
        self.set("idle")

    def env(self) -> dict:
        extra = {}
        if self.a.read_only:
            # a review runs no one's hooks: Claude Code's (govkit's session-close and tracker hooks) only cost it turns
            # spent declining them (owner item 770). Grok's own hooks (~/.grok) still run.
            extra["GROK_CLAUDE_HOOKS_ENABLED"] = "false"
        return dict(os.environ, GROK_DISABLE_AUTOUPDATER="1", NIGHTDESK_AGENT="grok",
                    NIGHTDESK_AGENT_SESSION_ID=self.a.session_id, **extra)

    def run(self, text: str) -> tuple[int, dict, str]:
        """Headless: one `grok -p` per turn. Returns (exit code, result, stderr)."""
        try:
            self.child = subprocess.Popen(self.argv(text), cwd=self.a.cwd, env=self.env(), stdin=subprocess.DEVNULL,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            out, err = self.child.communicate()
            code = self.child.returncode
        except OSError as e:
            out, err, code = "", f"could not start grok: {e}", 127
        self.child = None
        try:                                     # the prompt file held the whole diff: gone once the turn is over
            os.unlink(os.path.join(self.run_dir, f"prompt-{self.a.session_id}.txt"))
        except OSError:
            pass
        limit = REVIEW_CLIP if getattr(self.a, "review", None) else CLIP   # a review's findings are paid for: all kept
        return code, (result_of(out, limit) if out.strip() else {"text": "", "usage": None, "cost": None, "model": None}), err

    def loop(self) -> None:
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGHUP, self.stop)
        self.set("idle")
        print(f"Nightdesk · Grok Build session {self.a.name} in {self.a.cwd}. Prompts arrive from Nightdesk."
              + (" Read-only: a review." if self.a.read_only else ""), flush=True)
        while True:
            nxt = self.next_prompt()
            if nxt:
                self.turn(*nxt)
            else:
                time.sleep(POLL)


# ---- ACP mode (docs/SECOND-AGENT.md, phase 4) -----------------------------------------------------------------
# One long-lived `grok agent [--model M] stdio`, spoken to in ACP: JSON-RPC 2.0, one JSON object per line
# (agentclientprotocol.com, protocol v1). The runner offers no file-system or terminal capability, so Grok does those
# itself. Grok's agent mode takes no --permission-mode or --deny, so it asks us (`session/request_permission`) and the
# runner answers from the same rules: deny rules refuse, a read-only session refuses edits, everything else is allowed
# once. Never "always". Cost comes from `usage_update` when Grok sends one (not confirmed for Grok); otherwise unknown.

def _rule_match(rule: str, call: dict) -> bool:
    """A deny rule in Grok's own syntax, matched against one ACP tool call: `Edit`, `Write`, `Bash(git push*)`."""
    import fnmatch
    kind = (call.get("kind") or "").lower()
    raw = call.get("rawInput") if isinstance(call.get("rawInput"), dict) else (call.get("input") if isinstance(call.get("input"), dict) else {})
    if "(" in rule and rule.endswith(")"):
        tool, pat = rule[:rule.index("(")], rule[rule.index("(") + 1:-1]
        if tool == "Bash" and kind in ("execute", ""):
            cmd = str(raw.get("command") or raw.get("cmd") or call.get("title") or "")
            return fnmatch.fnmatchcase(cmd.strip(), pat)
        return False
    if rule in ("Edit", "Write"):
        return kind in ("edit", "delete", "move")
    return (call.get("name") or call.get("title") or "") == rule


def _outside(call: dict, root: str) -> bool:
    """A change aimed outside `root` (a guest's worktree): any path in the call's locations or input that is not in it."""
    if (call.get("kind") or "") not in ("edit", "delete", "move", ""):
        return False
    raw = call.get("rawInput") if isinstance(call.get("rawInput"), dict) else {}
    paths = [l.get("path") for l in (call.get("locations") or []) if isinstance(l, dict)]
    paths += [raw.get(k) for k in ("path", "file_path", "filePath", "target", "destination")]
    root = os.path.realpath(root)
    for p in paths:
        if isinstance(p, str) and p:
            full = os.path.realpath(p if os.path.isabs(p) else os.path.join(root, p))
            if full != root and not full.startswith(root + os.sep):
                return True
    return False


def refuse(call: dict, deny, read_only: bool, confine: bool, cwd: str) -> bool:
    """The runner's answer to one ACP permission request: True refuses it (deny rules, a review's edits, a guest's
    edits outside its worktree). guard.py holds the rules; tests replay real command sequences through this."""
    return (any(_rule_match(r, call) for r in deny)
            or (read_only and (call.get("kind") or "") in ("edit", "delete", "move"))
            or (confine and _outside(call, cwd)))


class Acp:
    def __init__(self, argv: list[str], cwd: str, env: dict, on_note):
        import threading
        self.p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=None, text=True, bufsize=1)
        self.next_id, self.waiting, self.on_note = 0, {}, on_note
        self.lock = threading.Lock()
        threading.Thread(target=self._read, daemon=True).start()

    def _send(self, msg: dict) -> None:
        with self.lock:
            self.p.stdin.write(json.dumps(msg) + "\n")
            self.p.stdin.flush()

    def _read(self) -> None:
        for line in self.p.stdout:
            try:
                m = json.loads(line)
            except ValueError:
                continue
            if not isinstance(m, dict):
                continue
            if "id" in m and ("result" in m or "error" in m) and "method" not in m:
                box = self.waiting.get(m["id"])
                if box is not None:
                    box.append(m)
            elif "method" in m:
                reply = self.on_note(m["method"], m.get("params") or {}, "id" in m)
                if "id" in m:
                    self._send({"jsonrpc": "2.0", "id": m["id"], **({"result": reply} if reply is not None else
                               {"error": {"code": -32601, "message": "Method not found"}})})
        for box in self.waiting.values():          # the agent is gone: wake everyone waiting
            box.append({"error": {"code": -32000, "message": "grok agent exited"}})

    def request(self, method: str, params: dict, timeout: float | None = None) -> dict:
        self.next_id += 1
        rid, box = self.next_id, []
        self.waiting[rid] = box
        self._send({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        end = None if timeout is None else time.time() + timeout
        while not box:
            if end and time.time() > end:
                del self.waiting[rid]
                raise TimeoutError(method)
            time.sleep(0.02)
        del self.waiting[rid]
        m = box[0]
        if "error" in m:
            raise RuntimeError((m["error"] or {}).get("message") or "error")
        return m.get("result") or {}

    def close(self) -> None:
        if self.p.poll() is None:
            self.p.terminate()


class AcpRunner(Runner):
    def __init__(self, a):
        super().__init__(a)
        self.acp: Acp | None = None
        self.acp_sid: str | None = None
        self.chunks: list[str] = []
        self.cost: float | None = None

    def stop(self, *_):
        if self.acp:
            self.acp.close()
        super().stop()

    def previous_acp_session(self) -> str | None:
        last = None
        try:
            with open(self.transcript) as f:
                for line in f:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    last = d.get("acpSessionId") or last
        except OSError:
            pass
        return last

    def note(self, method: str, params: dict, is_request: bool):
        if method == "session/update":
            u = params.get("update") or {}
            kind = u.get("sessionUpdate")
            if kind == "agent_message_chunk":
                t = ((u.get("content") or {}).get("text")) or ""
                if self.replaying:
                    return None
                self.chunks.append(t)
                print(t, end="", flush=True)
            elif kind == "tool_call" and not self.replaying:
                title = u.get("title") or u.get("name") or "a tool"
                raw = u.get("rawInput") if isinstance(u.get("rawInput"), dict) else u.get("input")
                append(self.transcript, {"type": "tool", "ts": now(), "sessionId": self.a.session_id,
                                         "name": u.get("name") or u.get("kind") or "tool", "title": title,
                                         "input": raw if isinstance(raw, dict) else None})
                print(f"\n  · {title}", flush=True)
            elif kind == "usage_update":
                c = u.get("cost") if isinstance(u.get("cost"), dict) else None
                if c and isinstance(c.get("amount"), (int, float)) and str(c.get("currency") or "USD").upper() == "USD":
                    self.cost = float(c["amount"])   # as reported; if cumulative, this over-counts (the safe side)
            return None
        if method == "session/request_permission":
            call = params.get("toolCall") or {}
            opts = params.get("options") or []
            deny = refuse(call, self.a.deny, self.a.read_only, self.a.confine, self.a.cwd)
            want = ("reject_once",) if deny else ("allow_once",)
            pick = next((o for o in opts if o.get("kind") in want), None)
            print(f"\n  · {'refused' if deny else 'allowed'}: {call.get('title') or call.get('kind') or 'a tool'}", flush=True)
            if pick is None:
                return {"outcome": {"outcome": "cancelled"}}
            return {"outcome": {"outcome": "selected", "optionId": pick["optionId"]}}
        return None                         # any other request: "method not found"

    replaying = False

    def connect(self) -> None:
        argv = [self.a.grok, "agent"] + (["--model", self.a.model] if self.a.model else []) + (
            ["--reasoning-effort", self.a.effort] if getattr(self.a, "effort", None) else []) + ["stdio"]
        self.acp = Acp(argv, self.a.cwd, self.env(), self.note)
        init = self.acp.request("initialize", {"protocolVersion": 1, "clientCapabilities": {
            "fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
            "clientInfo": {"name": "nightdesk", "title": "Nightdesk", "version": "1"}}, timeout=60)
        prev = self.previous_acp_session()
        if prev and (init.get("agentCapabilities") or {}).get("loadSession"):
            self.replaying = True
            try:
                self.acp.request("session/load", {"sessionId": prev, "cwd": self.a.cwd, "mcpServers": []}, timeout=300)
                self.acp_sid = prev
            finally:
                self.replaying = False
        else:
            if prev:
                print("── Grok cannot reload its earlier conversation here; this is a fresh one.", flush=True)
            self.acp_sid = self.acp.request("session/new", {"cwd": self.a.cwd, "mcpServers": []}, timeout=120)["sessionId"]

    def run(self, text: str) -> tuple[int, dict, str]:
        self.chunks, self.cost = [], None
        try:
            if self.acp is None or self.acp.p.poll() is not None:
                self.connect()
            res = self.acp.request("session/prompt", {"sessionId": self.acp_sid,
                                                      "prompt": [{"type": "text", "text": text}]})
        except (OSError, RuntimeError, TimeoutError, KeyError) as e:
            self.acp = None
            return 1, {"text": "".join(self.chunks)[:CLIP], "usage": None, "cost": self.cost, "model": None}, f"ACP: {e}"
        stop = res.get("stopReason")
        print("", flush=True)
        return (0 if stop in ("end_turn", None) else 2), {
            "text": "".join(self.chunks)[:CLIP] + ("" if stop in ("end_turn", None) else f"\n[stopped: {stop}]"),
            "usage": None, "cost": self.cost, "model": self.a.model, "acp": self.acp_sid}, ""


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="One Grok Build session for Nightdesk.")
    p.add_argument("--data", required=True)
    p.add_argument("--session-id", required=True)
    p.add_argument("--cwd", default=None, help="default: the folder tmux started the pane in")
    p.add_argument("--grok", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--model")
    p.add_argument("--effort", help="Grok's --reasoning-effort, one of the levels the model lists")
    p.add_argument("--permission-mode")
    p.add_argument("--deny", action="append", default=[])
    p.add_argument("--read-only", action="store_true", help="a review: edits are refused (ACP) and shown in the pane")
    p.add_argument("--mode", choices=("headless", "acp"), default="headless")
    p.add_argument("--confine", action="store_true", help="a guest: refuse edits outside its own folder (ACP mode)")
    p.add_argument("--review", choices=("diff", "deep"), help="a review: headless, with --max-turns; diff has no tools")
    p.add_argument("--max-turns", type=int)
    a = p.parse_args(argv)
    if a.review:
        a.mode = "headless"                # a step limit needs grok -p (ACP has no --max-turns)
    a.cwd = os.path.realpath(a.cwd or os.getcwd())
    try:
        (AcpRunner if a.mode == "acp" else Runner)(a).loop()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
