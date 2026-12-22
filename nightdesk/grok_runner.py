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


def result_of(out: str) -> dict:
    """Grok's --output-format json result: the reply text, usage and cost, whichever names it uses."""
    try:
        d = json.loads(out)
    except ValueError:
        return {"text": out.strip()[:CLIP], "usage": None, "cost": None, "model": None}
    if not isinstance(d, dict):
        return {"text": str(d)[:CLIP], "usage": None, "cost": None, "model": None}
    text = next((d[k] for k in ("result", "text", "message", "content", "response") if isinstance(d.get(k), str)), "")
    cost = d.get("total_cost_usd")
    return {"text": text[:CLIP], "usage": d.get("usage") if isinstance(d.get("usage"), dict) else None,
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
        argv = [a.grok, "-p", text, "--output-format", "json", "--cwd", a.cwd]
        argv += ["--resume", a.session_id] if started(self.transcript) else ["-s", a.session_id]
        if a.model:
            argv += ["-m", a.model]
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
        env = dict(os.environ, GROK_DISABLE_AUTOUPDATER="1", NIGHTDESK_AGENT="grok",
                   NIGHTDESK_AGENT_SESSION_ID=self.a.session_id)
        try:
            self.child = subprocess.Popen(self.argv(text), cwd=self.a.cwd, env=env, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            out, err = self.child.communicate()
            code = self.child.returncode
        except OSError as e:
            out, err, code = "", f"could not start grok: {e}", 127
        self.child = None
        r = result_of(out) if out.strip() else {"text": "", "usage": None, "cost": None, "model": None}
        if code != 0:
            tail = "\n".join((err or "").strip().splitlines()[-8:])
            r["text"] = (r["text"] + "\n\n" if r["text"] else "") + f"[grok exited with code {code}]" + (f"\n{tail}" if tail else "")
        ts = now()
        append(self.transcript, {"type": "assistant", "uuid": str(uuid.uuid4()), "ts": ts, "sessionId": self.a.session_id,
                                 "cwd": self.a.cwd, "text": r["text"], "exit": code, "usage": r["usage"],
                                 "costUsd": r["cost"], "model": r["model"] or self.a.model})
        write_whole(os.path.join(self.done_dir, f"{int(time.time() * 1000)}-{self.a.session_id}.json"),
                    {"sessionId": self.a.session_id, "cwd": self.a.cwd, "fromSession": frm, "msgId": item.get("msg_id"),
                     "exit": code, "text": r["text"], "costUsd": r["cost"], "ts": ts})
        os.replace(path, path + ".done")
        print(f"── Grok · {ts[11:19]} " + "─" * 30, flush=True)
        print(r["text"] or "(no reply text)", flush=True)
        self.set("idle")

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


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description="One Grok Build session for Nightdesk.")
    p.add_argument("--data", required=True)
    p.add_argument("--session-id", required=True)
    p.add_argument("--cwd", default=None, help="default: the folder tmux started the pane in")
    p.add_argument("--grok", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--model")
    p.add_argument("--permission-mode")
    p.add_argument("--deny", action="append", default=[])
    p.add_argument("--read-only", action="store_true", help="a review: shown in the pane; the rules are in --deny")
    a = p.parse_args(argv)
    a.cwd = os.path.realpath(a.cwd or os.getcwd())
    try:
        Runner(a).loop()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
