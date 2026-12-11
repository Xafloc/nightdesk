"""Questions a session is waiting on: permission prompts, multiple-choice questions, plan
approvals. Claude Code tells us *that* a session is waiting (a Notification hook); this module
reads *what* it is asking from the session's own screen, keeps it for the page, sends one
notification if it stays unanswered, and lets the owner answer with single keys.

Keys go in only through `press`, only from the signed-in page, only from a short list, and only
if the screen still shows the question the owner was looking at."""
from __future__ import annotations

import hashlib
import json
import re
import time

from . import control, mail, tmuxctl
from .db import DB

RULE = re.compile(r"^\s*[─━]{12,}\s*$")
OPTION = re.compile(r"^\s*(?:[❯›>]\s*)?(\d{1,2})\.\s+(\S.*?)\s*$")
DIVIDER = re.compile(r"^[\s─━╌┄┈═\-_]{8,}$")
FOOTER = re.compile(r"(to navigate|to select|esc to cancel|enter to confirm)", re.I)
KEYS = {str(n) for n in range(1, 10)} | {"Up", "Down", "Left", "Right", "Enter", "Escape", "Tab", "allow"}
# Auto mode refused a tool call and Claude Code offers a shortcut to allow it once. It is not a
# numbered dialog and the session is idle, not waiting, so it is looked for separately.
BLOCKED = re.compile(r"Blocked by auto mode", re.I)
ALLOW_HINT = re.compile(r"ctrl\+x o to allow once", re.I)
LATER_OUTPUT = re.compile(r"^\s*[●⏺✻✽✢✳✶]")
NOTIFY_AFTER = 20          # seconds a question stays unanswered before the phone is told
MAX_LINES = 40


def extract(screen: str) -> dict | None:
    """The dialog at the bottom of a Claude Code screen, or None if there is none."""
    lines = [l.rstrip() for l in (screen or "").splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    first_opt = next((i for i, l in enumerate(lines) if OPTION.match(l) and control.DIALOG.search(
        "\n".join(lines[max(0, i - 6):i + 8]))), None)
    if first_opt is None:
        return None
    # It must be the last thing on screen: below the last option only its description lines
    # (indented), the key hints, or blank lines. Anything else means it was already answered.
    last_opt = max(i for i, l in enumerate(lines) if OPTION.match(l))
    for l in lines[last_opt + 1:]:
        if l.strip() and not (l.startswith("     ") or FOOTER.search(l)):
            return None
    start = next((i + 1 for i in range(first_opt, -1, -1) if RULE.match(lines[i])), max(0, first_opt - 14))
    body = lines[start:][-MAX_LINES:]
    while body and not body[0].strip():
        body.pop(0)
    options = []
    for l in body:
        m = OPTION.match(l)
        if m and not FOOTER.search(l):
            options.append({"key": m.group(1), "label": m.group(2)})
    text = "\n".join(body)
    return {"text": text, "kind": "dialog", "options": options[:9], "hash": hashlib.sha1(text.encode()).hexdigest()[:16]}


def extract_blocked(screen: str) -> dict | None:
    """Auto mode's "Blocked ... ctrl+x o to allow once and retry", if it is still current."""
    lines = [l.rstrip() for l in (screen or "").splitlines()]
    idx = max((i for i, l in enumerate(lines) if BLOCKED.search(l)), default=None)
    if idx is None:
        return None
    hint = next((j for j in range(idx, min(idx + 8, len(lines))) if ALLOW_HINT.search(lines[j])), None)
    if hint is None or any(LATER_OUTPUT.match(l) for l in lines[hint + 1:]):
        return None                                   # answered, or the conversation moved on
    body = [l.strip().lstrip("•●").strip() for l in lines[idx:hint + 1] if l.strip()]
    text = "\n".join(body)
    return {"text": text, "kind": "blocked", "options": [{"key": "allow", "label": "Allow once and retry"}],
            "hash": hashlib.sha1(text.encode()).hexdigest()[:16]}


def extract_any(screen: str) -> dict | None:
    return extract(screen) or extract_blocked(screen)


def question_line(text: str) -> str:
    """The most telling line of a dialog, for a notification."""
    if BLOCKED.search(text):
        cmd = next((l.strip() for l in text.splitlines()[1:] if l.strip() and not ALLOW_HINT.search(l)), "")
        return ("Blocked by auto mode: " + cmd)[:180] if cmd else "Blocked by auto mode."
    for l in text.splitlines():
        s = l.strip().lstrip("│|").strip()
        if not s or OPTION.match(l) or FOOTER.search(s) or DIVIDER.match(s):
            continue
        if len(re.split(r"\s{2,}", s)) >= 3 and not re.search(r"[.?!:]", s):
            continue                                  # the row of question tabs
        if len(s.split()) <= 2 and s[:1].isupper() and not s.endswith("?"):
            continue                                  # a tab row or a heading such as "Bash command"
        return s[:180]
    return "It is asking a question."


def _read(db: DB, tmux: tmuxctl.Tmux, adapter, sid: str) -> dict | None:
    _, pane = control.prove(db, tmux, adapter, sid)
    return extract_any(tmux.capture(pane.pane_id, 60))


def refresh(db: DB, tmux: tmuxctl.Tmux, adapters: dict, now: float | None = None) -> list[str]:
    """Called every few seconds. Keeps one row per session that has a question on screen.
    Returns the ids of sessions whose question is new."""
    now = time.time() if now is None else now
    waiting = db.query("SELECT session_id, agent FROM sessions WHERE status='live' AND activity IN ('waiting','idle')")
    seen, new = set(), []
    for s in waiting:
        adapter = adapters.get(s["agent"])
        if adapter is None:
            continue
        try:
            p = _read(db, tmux, adapter, s["session_id"])
        except (control.Refused, tmuxctl.TmuxError):
            continue                                   # not ours to read (outside Nightdesk)
        if p is None:
            continue
        seen.add(s["session_id"])
        old = db.query("SELECT hash FROM prompts WHERE session_id=?", (s["session_id"],))
        if old and old[0]["hash"] == p["hash"]:
            continue
        with db as conn:
            conn.execute("INSERT INTO prompts(session_id, text, options, hash, first_seen, notified) VALUES (?,?,?,?,?,0)"
                         " ON CONFLICT(session_id) DO UPDATE SET text=excluded.text, options=excluded.options,"
                         " hash=excluded.hash, first_seen=CASE WHEN prompts.hash=excluded.hash THEN prompts.first_seen"
                         " ELSE excluded.first_seen END, notified=CASE WHEN prompts.hash=excluded.hash THEN prompts.notified ELSE 0 END",
                         (s["session_id"], p["text"], json.dumps(p["options"]), p["hash"], now))
        new.append(s["session_id"])
    with db as conn:
        for r in conn.execute("SELECT session_id FROM prompts").fetchall():
            if r[0] not in seen:
                conn.execute("DELETE FROM prompts WHERE session_id=?", (r[0],))
    return new


def current(db: DB, sid: str) -> dict | None:
    r = db.query("SELECT * FROM prompts WHERE session_id=?", (sid,))
    if not r:
        return None
    opts = json.loads(r[0]["options"])
    return {"text": r[0]["text"], "options": opts, "hash": r[0]["hash"], "since": r[0]["first_seen"],
            "kind": "blocked" if any(o["key"] == "allow" for o in opts) else "dialog"}


def due(db: DB, now: float | None = None) -> list:
    """Questions unanswered for NOTIFY_AFTER seconds that have not been notified."""
    now = time.time() if now is None else now
    return db.query("SELECT * FROM prompts WHERE notified=0 AND first_seen <= ?", (now - NOTIFY_AFTER,))


def mark_notified(db: DB, sid: str) -> None:
    with db as conn:
        conn.execute("UPDATE prompts SET notified=1 WHERE session_id=?", (sid,))


def press(db: DB, tmux: tmuxctl.Tmux, adapter, sid: str, key: str, seen: str) -> dict:
    """Press one key in answer to the question the owner is looking at. Refused if the screen no
    longer shows that question. Returns the screen's question afterwards (or none)."""
    if key not in KEYS:
        raise control.Refused("That key cannot be sent from the page.")
    _, pane = control.prove(db, tmux, adapter, sid)
    p = extract_any(tmux.capture(pane.pane_id, 60))
    if p is None:
        raise control.Refused("There is no question on its screen now.")
    if p["hash"] != seen:
        raise control.Refused("The question on its screen changed. Look again before answering.")
    if (key == "allow") != (p["kind"] == "blocked"):
        raise control.Refused("That answer does not fit the question on its screen.")
    if key == "allow":
        tmux.send_key(pane.pane_id, "C-x")
        time.sleep(0.2)
        tmux.send_key(pane.pane_id, "o")
    else:
        tmux.send_key(pane.pane_id, key)
    time.sleep(0.5)
    after = extract_any(tmux.capture(pane.pane_id, 60))
    with db as conn:
        if after is None:
            conn.execute("DELETE FROM prompts WHERE session_id=?", (sid,))
        else:
            conn.execute("UPDATE prompts SET text=?, options=?, hash=? WHERE session_id=?",
                         (after["text"], json.dumps(after["options"]), after["hash"], sid))
    return {"prompt": after, "label": mail.label(db, sid)}
