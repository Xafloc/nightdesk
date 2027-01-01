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
KEYS = {str(n) for n in range(1, 10)} | {"Up", "Down", "Left", "Right", "Enter", "Escape", "Tab", "allow", "approve",
                                         "trust", "untrust"}
# Claude Code 2.1.352 asks whether to trust a folder (a new git repository, for one) with an unnumbered list: the
# cursor starts on "No, exit", so a bare Enter quits. Its two answers move the cursor to the chosen line, then Enter.
TRUST_Q = re.compile(r"one you trust\b|trust this folder|Do you trust the files", re.I)
TRUST_YES, TRUST_NO = re.compile(r"^Yes, I trust this folder\b"), re.compile(r"^No, exit\b")
CURSOR = re.compile(r"^\s*❯\s+(\S.*?)\s*$")
# Auto mode refused a tool call and Claude Code offers a shortcut to allow it once. It is not a
# numbered dialog and the session is idle, not waiting, so it is looked for separately.
BLOCKED = re.compile(r"Blocked by auto mode", re.I)
ALLOW_HINT = re.compile(r"ctrl\+x o to allow once", re.I)
# A block with no allow-once shortcut ("· /permissions to review"): no key approves it. The owner
# approves in the conversation instead, and the session retries.
REVIEW = re.compile(r"Blocked by auto mode.*/permissions to review", re.I)
COMMAND = re.compile(r"^\s*(?:⎿\s*)?\$\s+(\S.*)$")
LATER_OUTPUT = re.compile(r"^\s*[●⏺✻✽✢✳✶]")
NOTIFY_AFTER = 20          # seconds a question stays unanswered before the phone is told
MAX_LINES = 40
# A single question's heading (Claude Code 2.1.352): "Ask · Repo name". Not the question itself.
ONE_ASK = re.compile(r"^Ask\s+·\s+\S")
BLOCK_SPAN = 80            # a blocked command can be long (a script, a heredoc): look this far for its hint
CAPTURE = 140              # lines of screen read for a question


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
    # (indented), the key hints, blank lines, or a closing rule (Claude Code 2.1.352 draws one under
    # a question, carrying the session's name: "──── Desk ─"). Anything else means it was answered.
    last_opt = max(i for i, l in enumerate(lines) if OPTION.match(l))
    for l in lines[last_opt + 1:]:
        if l.strip() and not (l.startswith("     ") or FOOTER.search(l) or control._BOX_RULE.match(l)):
            return None
    while lines and control._BOX_RULE.match(lines[-1]):
        lines.pop()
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
    """Auto mode's "Blocked ... ctrl+x o to allow once and retry", if it is still current.

    The blocked command sits between the two lines and can be long, so the hint is looked for up
    to BLOCK_SPAN lines below the "Blocked" line. A long body is shortened in the middle."""
    lines = [l.rstrip() for l in (screen or "").splitlines()]
    idx = max((i for i, l in enumerate(lines) if BLOCKED.search(l)), default=None)
    if idx is None:
        return None
    hint = next((j for j in range(idx, min(idx + BLOCK_SPAN, len(lines))) if ALLOW_HINT.search(lines[j])), None)
    if hint is None and REVIEW.search(lines[idx]):
        return _review(lines, idx)
    if hint is None or any(LATER_OUTPUT.match(l) for l in lines[hint + 1:]):
        return None                                   # answered, or the conversation moved on
    body = [l.strip().lstrip("•●│|").strip() for l in lines[idx:hint + 1] if l.strip().lstrip("│|").strip()]
    if len(body) > MAX_LINES:
        body = body[:MAX_LINES - 6] + ["…"] + body[-5:]
    text = "\n".join(body)
    return {"text": text, "kind": "blocked", "options": [{"key": "allow", "label": "Allow once and retry"}],
            "hash": hashlib.sha1(text.encode()).hexdigest()[:16]}


def _review(lines: list[str], idx: int) -> dict | None:
    """The "· /permissions to review" form: the newest block, if nothing came after it. The blocked
    command is the last "$ ..." line above it."""
    if any(LATER_OUTPUT.match(l) for l in lines[idx + 1:]):
        return None
    cmd = next((m.group(1).strip() for l in reversed(lines[max(0, idx - 40):idx]) if (m := COMMAND.match(l))), "")
    head = lines[idx].strip().lstrip("•●").strip()
    text = head.split("·")[0].strip() + ("\n" + cmd if cmd else "") + "\nNo key approves this one. Approve it and the session retries."
    return {"text": text, "kind": "review", "command": cmd,
            "options": [{"key": "approve", "label": "Approve it and retry"}],
            "hash": hashlib.sha1(text.encode()).hexdigest()[:16]}


def kind_of(options: list[dict]) -> str:
    keys = {o.get("key") for o in options}
    return ("blocked" if "allow" in keys else "review" if "approve" in keys else "trust" if "trust" in keys
            else "dialog")


def approval(cmd: str) -> str:
    """What the owner's Approve button says in the session's conversation."""
    shown = (cmd[:300] + "…") if len(cmd) > 300 else cmd
    return ("I approve the command auto mode just blocked" + (f": {shown}" if shown else "") +
            ". Please run it now. (Sent from the Nightdesk page.)")


def extract_trust(screen: str) -> dict | None:
    """The folder-trust question, if it is the last thing on screen."""
    lines = [l.rstrip() for l in (screen or "").splitlines()]
    while lines and (not lines[-1].strip() or control._BOX_RULE.match(lines[-1]) or FOOTER.search(lines[-1])):
        lines.pop()
    choices = [i for i, l in enumerate(lines) if TRUST_YES.match(l.strip().lstrip("❯").strip())
               or TRUST_NO.match(l.strip().lstrip("❯").strip())]
    if len(choices) != 2 or choices[-1] != len(lines) - 1 or choices[1] != choices[0] + 1:
        return None
    start = max((i for i in range(choices[0]) if RULE.match(lines[i])), default=max(0, choices[0] - 14)) + 1
    body = [l for l in lines[start:choices[0]] if l.strip()]
    if not any(TRUST_Q.search(l) for l in body):
        return None
    text = "\n".join(l.strip() for l in body)
    return {"text": text, "kind": "trust", "hash": hashlib.sha1(text.encode()).hexdigest()[:16],
            "options": [{"key": "trust", "label": "Yes, I trust this folder"}, {"key": "untrust", "label": "No, exit"}]}


def _cursor_on(screen: str) -> str:
    """The trust list's line the cursor is on."""
    hit = [m.group(1) for l in screen.splitlines() if (m := CURSOR.match(l))
           and (TRUST_YES.match(m.group(1)) or TRUST_NO.match(m.group(1)))]
    return hit[-1] if hit else ""


def extract_any(screen: str) -> dict | None:
    return extract(screen) or extract_trust(screen) or extract_blocked(screen)


def question_line(text: str) -> str:
    """The most telling line of a dialog, for a notification."""
    if TRUST_Q.search(text) and not BLOCKED.search(text):
        return "Claude Code asks whether to trust this folder before it starts."
    if BLOCKED.search(text):
        cmd = next((l.strip() for l in text.splitlines()[1:] if l.strip() and not ALLOW_HINT.search(l)), "")
        return ("Blocked by auto mode: " + cmd)[:180] if cmd else "Blocked by auto mode."
    for l in text.splitlines():
        s = l.strip().lstrip("│|").strip()
        if not s or OPTION.match(l) or FOOTER.search(s) or DIVIDER.match(s) or ONE_ASK.match(s):
            continue
        if len(re.split(r"\s{2,}", s)) >= 3 and not re.search(r"[.?!:]", s):
            continue                                  # the row of question tabs
        if len(s.split()) <= 2 and s[:1].isupper() and not s.endswith("?"):
            continue                                  # a tab row or a heading such as "Bash command"
        return s[:180]
    return "It is asking a question."


def _read(db: DB, tmux: tmuxctl.Tmux, adapter, sid: str) -> dict | None:
    _, pane = control.prove(db, tmux, adapter, sid)
    return extract_any(tmux.capture(pane.pane_id, CAPTURE))


def refresh(db: DB, tmux: tmuxctl.Tmux, adapters: dict, now: float | None = None) -> list[str]:
    """Called every few seconds. Keeps one row per session that has a question on screen.
    Returns the ids of sessions whose question is new."""
    now = time.time() if now is None else now
    # A session still starting can be stopped at a question before Claude Code reports in (the folder-trust
    # question, for one): it is read too, through the pane its launch recorded (control.prove).
    waiting = db.query("SELECT session_id, agent, transcript_path FROM sessions WHERE (status='live' AND activity IN"
                       " ('waiting','idle')) OR status='starting'")
    seen, new = set(), []
    for s in waiting:
        adapter = adapters.get(s["agent"])
        if adapter is None or getattr(adapter, "typed", True) is False:
            continue          # a second agent's pane shows its replies, never a question to answer
        try:
            p = _read(db, tmux, adapter, s["session_id"])
        except tmuxctl.TmuxError:
            seen.add(s["session_id"])   # tmux failed this once: a question already read stays (the Waiting on you
            continue                    # line would flicker and its wait restart)
        except control.Refused:
            continue                    # no pane proven (gone, or outside Nightdesk): its question goes
        if p is None:
            continue
        seen.add(s["session_id"])
        old = db.query("SELECT hash FROM prompts WHERE session_id=?", (s["session_id"],))
        if old and old[0]["hash"] == p["hash"]:
            continue
        # A form read earlier stays while the same question is on screen (moving between its
        # tabs or ticking boxes changes the screen, not the question).
        prev = db.query("SELECT text, options, form FROM prompts WHERE session_id=?", (s["session_id"],))
        form = prev[0]["form"] if prev and prev[0]["form"] and tab_row(prev[0]["text"]) == tab_row(p["text"]) else None
        opts = json.dumps(p["options"])
        # The same question redrawn (the owner moved the cursor) keeps its wait and its one notification.
        same = int(bool(prev) and identity(prev[0]["text"], prev[0]["options"]) == identity(p["text"], opts))
        with db as conn:
            conn.execute("INSERT INTO prompts(session_id, text, options, hash, first_seen, notified, form) VALUES (?,?,?,?,?,0,?)"
                         " ON CONFLICT(session_id) DO UPDATE SET text=excluded.text, options=excluded.options, form=excluded.form,"
                         " hash=excluded.hash, first_seen=CASE WHEN ? THEN prompts.first_seen ELSE excluded.first_seen END,"
                         " notified=CASE WHEN ? THEN prompts.notified ELSE 0 END",
                         (s["session_id"], p["text"], opts, p["hash"], now, form, same, same))
        new.append(s["session_id"])
    for sid in seen:
        stand_for(db, sid)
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
            "kind": kind_of(opts)}


def identity(text: str | None, options: str | None = None) -> str:
    """Which question this is, for an own-window line: its telling line (the command) and its options' labels, never
    the screen's hash, which changes when the owner moves the cursor."""
    try:
        labels = [o.get("label", "") for o in json.loads(options or "[]")]
    except (ValueError, TypeError, AttributeError):
        labels = []
    return question_line(text or "") + "\x1f" + "\x1f".join(labels)


def stand_for(db: DB, sid: str) -> None:
    """The question on a session's screen becomes the one its open own-window ask stands for, if it has none yet
    (kv own_window_q_<id>). Done where the screen is read, every few seconds, so a dialog answered quickly is still
    seen; board.settle_own_window does the same on its tick."""
    q = db.query("SELECT text, options FROM prompts WHERE session_id=?", (sid,))
    if not q:
        return
    for it in db.query("SELECT id FROM items WHERE own_window=1 AND kind='decision' AND state='open' AND session_id=?",
                       (sid,)):
        with db as conn:
            conn.execute("INSERT OR IGNORE INTO kv(key, value) VALUES (?,?)",
                         (f"own_window_q_{it['id']}", identity(q[0]["text"], q[0]["options"])))


UNREAD_WAIT = 180   # a session waiting this long with no question read from its screen still gets a line


def _epoch(iso) -> float | None:
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def waiting_lines(db: DB, ws=None, skip=(), now: float | None = None) -> list[dict]:
    """Sessions stopped at a question or permission check in their own window, for Waiting on you (owner via the
    chief). Read from this table, so a line goes as soon as the screen moves on. A live session that has said it is
    waiting for UNREAD_WAIT with no question read (a dialog this module cannot parse, after a Claude Code change) gets
    a line too, saying so: the owner's wait is never missed. The wait also keeps out Remote Control's box, which reads
    as waiting and which standing.close_rc_dialogs closes after a minute."""
    from .queries import OFFICE_SQL, ws_clause
    now = time.time() if now is None else now
    clause, params = ws_clause(ws, office=OFFICE_SQL)
    out = []
    for r in db.query(f"SELECT p.session_id, p.text, p.options, p.first_seen FROM prompts p JOIN sessions s"
                      f" ON s.session_id = p.session_id WHERE {clause} ORDER BY p.first_seen", params):
        if r["session_id"] in skip:
            continue
        out.append({"session_id": r["session_id"], "session_name": mail.label(db, r["session_id"]),
                    "summary": question_line(r["text"]), "prompt": kind_of(json.loads(r["options"])),
                    "since": r["first_seen"]})
    for r in db.query(f"SELECT s.session_id, s.activity_at FROM sessions s WHERE s.status='live' AND"
                      f" s.activity='waiting' AND NOT EXISTS(SELECT 1 FROM prompts p WHERE p.session_id = s.session_id)"
                      f" AND {clause}", params):
        since = _epoch(r["activity_at"])
        if r["session_id"] in skip or since is None or now - since < UNREAD_WAIT:
            continue
        out.append({"session_id": r["session_id"], "session_name": mail.label(db, r["session_id"]),
                    "summary": "something on its screen Nightdesk could not read", "prompt": "unread", "since": since})
    return out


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
    p = extract_any(tmux.capture(pane.pane_id, CAPTURE))
    if p is None:
        raise control.Refused("There is no question on its screen now.")
    if p["hash"] != seen:
        raise control.Refused("The question on its screen changed. Look again before answering.")
    if ((key == "allow") != (p["kind"] == "blocked") or (key == "approve") != (p["kind"] == "review")
            or (key in ("trust", "untrust")) != (p["kind"] == "trust")):
        raise control.Refused("That answer does not fit the question on its screen.")
    if key in ("trust", "untrust"):
        want = TRUST_YES if key == "trust" else TRUST_NO
        for _ in range(3):                             # two lines: at most a couple of moves
            on = _cursor_on(tmux.capture(pane.pane_id, CAPTURE))
            if want.match(on):
                break
            tmux.send_key(pane.pane_id, "Down" if key == "trust" else "Up")
            time.sleep(0.25)
        else:
            raise control.Refused("Could not move to that answer. Answer it in the terminal.")
        tmux.send_key(pane.pane_id, "Enter")
        key = None
    if key == "approve":
        # No key approves this block: the owner's approval goes into the conversation as their
        # own reply, typed now (the session is idle, no dialog is open), and the session retries.
        mail.send(db, sid, approval(p.get("command", "")), sender="owner", kind="reply")
        mail.deliver(db, tmux, {adapter.name: adapter} if getattr(adapter, "name", None) else {"claude": adapter})
        return {"prompt": None, "label": mail.label(db, sid), "sent": True}
    if key == "allow":
        tmux.send_key(pane.pane_id, "C-x")
        time.sleep(0.2)
        tmux.send_key(pane.pane_id, "o")
    elif key:
        tmux.send_key(pane.pane_id, key)
    time.sleep(0.5)
    after = extract_any(tmux.capture(pane.pane_id, CAPTURE))
    with db as conn:
        if after is None:
            conn.execute("DELETE FROM prompts WHERE session_id=?", (sid,))
        else:
            conn.execute("UPDATE prompts SET text=?, options=?, hash=? WHERE session_id=?",
                         (after["text"], json.dumps(after["options"]), after["hash"], sid))
    return {"prompt": after, "label": mail.label(db, sid)}



# ---- answering a multiple-choice question as a form ------------------------------------------
# Claude Code does not write a pending question to the transcript until it is answered, so the
# form is read from the screen: ← and → move between the question's tabs without changing any
# answer (they do not wrap). Observed in Claude Code 2.1: one tab per question and a Submit tab. In a
# multi-select a digit toggles that option's box and stays; → goes to the next tab. In a
# single-select a digit picks the option and moves on by itself; the digit after the last option
# opens a text field ("Type something else"), Enter confirms it. The Submit tab lists each
# answer as "Header:  a, b". Esc cancels the whole question, so it is never sent here.
# While the cursor is on "Type something else" (Claude Code 2.1.358), that line is a text field: ← and → move inside
# it and never change tab, and the footer reads "enter to submit · ctrl+g to edit in Vim" instead of "←/→ to
# switch". ↑ leaves it (anything typed there stays), so every tab move first steps out of it (`_tab`). A form whose
# tabs read the same question twice was not moved: it is refused, never shown as one question several times.

STEP_WAIT = 0.6
TABS = re.compile(r"^\s*Ask\s{2,}(.+?)\s{2,}Submit\s*$")
CHECKED = re.compile(r"^\s*(?:[❯›>]\s*)?(\d{1,2})\.\s+\[(.)\]\s+(.*?)\s*$")


TEXT_FIELD = re.compile(r"ctrl\+g to edit|enter to submit", re.I)


def in_text_field(screen: str) -> bool:
    """The cursor is on a question's own-answer line, where ← and → do not change tab."""
    foot = [l for l in _body(screen) if FOOTER.search(l) or TEXT_FIELD.search(l)]
    return bool(foot) and bool(TEXT_FIELD.search(foot[-1]))


def _tab(tmux, pane, key: str, wait: float) -> None:
    """← or → to another tab, stepping out of an own-answer text field first (↑, at most twice)."""
    for _ in range(2):
        if not in_text_field(_screen(tmux, pane)):
            break
        tmux.send_key(pane.pane_id, "Up"); time.sleep(0.25)
    tmux.send_key(pane.pane_id, key); time.sleep(wait)


def tab_row(text: str) -> str | None:
    """The question's tabs ("Ask  Fruit ✔  Color  Submit") without the answered marks, or None
    when the dialog is not a multiple-choice question."""
    first = next((l for l in (text or "").splitlines() if l.strip()), "")
    if not TABS.match(first):
        return None
    return " ".join(w for w in re.split(r"\s{2,}", first.replace("✔", "").strip()) if w)


def headers(text: str) -> list[str]:
    row = tab_row(text) or ""
    parts = [w.strip() for w in re.split(r"\s{2,}", next((l for l in text.splitlines() if l.strip()), "").replace("✔", "")) if w.strip()]
    return [w for w in parts if w not in ("Ask", "Submit")] if row else []


def read_question(text: str) -> dict | None:
    """One question tab: its text, options (with descriptions), and whether it is multi-select.
    Claude Code always adds a last option for typing your own answer; it is not listed."""
    lines = text.splitlines()[1:]
    opts, qtext, cur = [], [], None
    for l in lines:
        m = OPTION.match(l)
        if m:
            label = m.group(2)
            box = re.match(r"^\[(.)\]\s+(.*)$", label)
            cur = {"label": (box.group(2) if box else label).removesuffix(" ✔").strip(), "description": "", "box": bool(box)}
            opts.append(cur)
        elif not opts:
            t = l.strip().lstrip("│|").strip()
            if t:
                qtext.append(t)
        elif cur and l.startswith("     ") and l.strip() != "Next" and not FOOTER.search(l):
            cur["description"] = (cur["description"] + " " + l.strip()).strip()
    if len(opts) < 2 or not qtext:
        return None
    multi = any(o["box"] for o in opts)
    return {"question": " ".join(qtext), "multiSelect": multi,
            "options": [{"label": o["label"], "description": o["description"] if o["description"] != o["label"] else ""}
                        for o in opts[:-1]]}


def scan(db: DB, tmux: tmuxctl.Tmux, adapter, sid: str, seen: str) -> dict:
    """Read every question of the dialog on screen by moving through its tabs, and leave it on
    the first one. Keys sent: only ← and →. Returns the form and the screen's new hash."""
    _, pane = control.prove(db, tmux, adapter, sid)
    screen = _screen(tmux, pane)
    p = extract(screen)
    if p is None or p["hash"] != seen:
        raise control.Refused("The question on its screen changed. Look again.")
    hs = headers(p["text"])
    if not hs:
        raise control.Refused("That is not a multiple-choice question.")
    for _ in range(len(hs) + 1):                       # to the first tab
        _tab(tmux, pane, "Left", 0.25)
    time.sleep(STEP_WAIT)
    form = []
    for h in hs:
        q = read_question((extract(_screen(tmux, pane)) or {}).get("text", ""))
        if q is None:
            raise control.Refused(f"Could not read the question “{h}”. Answer it in the terminal.")
        if form and (q["question"], q["options"]) == (form[-1]["question"], form[-1]["options"]):
            raise control.Refused("Its tabs did not move, so its questions could not be read one by one. "
                                  "Answer it in the terminal.")
        form.append({"header": h, **q})
        _tab(tmux, pane, "Right", STEP_WAIT)
    for _ in range(len(hs) + 1):                       # back to the first tab
        _tab(tmux, pane, "Left", 0.25)
    time.sleep(STEP_WAIT)
    now = extract(_screen(tmux, pane))
    if now is None:
        raise control.Refused("The question left the screen while it was being read.")
    with db as conn:
        conn.execute("UPDATE prompts SET text=?, options=?, hash=?, form=? WHERE session_id=?",
                     (now["text"], json.dumps(now["options"]), now["hash"], json.dumps(form), sid))
    return {"form": form, "hash": now["hash"], "text": now["text"]}


def _screen(tmux, pane) -> str:
    return tmux.capture(pane.pane_id, 60)


def _body(screen: str) -> list[str]:
    p = extract(screen)
    return p["text"].splitlines() if p else []


def _on_question(screen: str, q: dict) -> bool:
    return any(q["question"] and q["question"] in l for l in _body(screen))


def _on_submit(screen: str) -> bool:
    return any("Submit answers" in l for l in _body(screen))


def _clean(text: str) -> str:
    return " ".join(_CONTROL.sub(" ", str(text or "")).split())[:500]


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def check_answers(form: list[dict], answers) -> list[dict]:
    """[{"choices": [labels], "other": str|None}] per question, checked against the form."""
    if not isinstance(answers, list) or len(answers) != len(form):
        raise control.Refused("Answer every question.")
    out = []
    for q, a in zip(form, answers):
        labels = [o["label"] for o in q["options"]]
        choices = [c for c in (a or {}).get("choices") or [] if c in labels]
        other = _clean((a or {}).get("other")) or None
        if len(choices) != len((a or {}).get("choices") or []):
            raise control.Refused("An answer is not one of the question's options.")
        if q["multiSelect"]:
            if other:
                raise control.Refused("Writing your own answer to a multiple-choice question is done in its terminal.")
            if not choices:
                raise control.Refused(f"Choose at least one answer for “{q['header']}”.")
        elif len(choices) + (1 if other else 0) != 1:
            raise control.Refused(f"Choose one answer for “{q['header']}”.")
        out.append({"choices": choices, "other": other})
    return out


def _expected_summary(form, answers) -> dict[str, str]:
    return {q["header"]: (a["other"] if a["other"] else ", ".join(c for c in (o["label"] for o in q["options"]) if c in a["choices"]))
            for q, a in zip(form, answers)}


def _summary(screen: str) -> dict[str, str]:
    out = {}
    for l in _body(screen):
        m = re.match(r"^\s*([^:]{1,40}):\s{1,}(.+?)\s*$", l)
        if m and "Submit" not in l:
            out[m.group(1).strip()] = m.group(2).strip()
    return out


def answer(db: DB, tmux: tmuxctl.Tmux, adapter, sid: str, answers, seen: str) -> dict:
    """Fill in and submit a session's multiple-choice question as the owner chose, checking the
    screen after every step. Stops without submitting at the first thing that does not match."""
    r = db.query("SELECT form FROM prompts WHERE session_id=?", (sid,))
    if not r or not r[0]["form"]:
        raise control.Refused("There is no multiple-choice question to answer for that session now.")
    form = json.loads(r[0]["form"])
    answers = check_answers(form, answers)
    _, pane = control.prove(db, tmux, adapter, sid)
    screen = _screen(tmux, pane)
    p = extract(screen)
    if p is None or p["hash"] != seen:
        raise control.Refused("The question on its screen changed. Look again before answering.")
    stop = "Nothing was submitted; finish it in the terminal."
    for _ in range(len(form) + 1):                      # back to the first question
        if _on_question(screen, form[0]):
            break
        _tab(tmux, pane, "Left", STEP_WAIT); screen = _screen(tmux, pane)
    if not _on_question(screen, form[0]):
        raise control.Refused("Could not find its first question on screen. " + stop)
    for i, (q, a) in enumerate(zip(form, answers)):
        if not _on_question(screen, q):
            raise control.Refused(f"Expected the question “{q['header']}” on screen. " + stop)
        labels = [o["label"] for o in q["options"]]
        if q["multiSelect"]:
            for n, label in enumerate(labels, 1):
                ticked = next((m.group(2) != " " for l in _body(screen) if (m := CHECKED.match(l)) and m.group(1) == str(n)), None)
                if ticked is None:
                    raise control.Refused(f"Could not read the boxes for “{q['header']}”. " + stop)
                if ticked != (label in a["choices"]):
                    tmux.send_key(pane.pane_id, str(n)); time.sleep(STEP_WAIT); screen = _screen(tmux, pane)
            _tab(tmux, pane, "Right", 0)
        elif a["other"]:
            tmux.send_key(pane.pane_id, str(len(labels) + 1)); time.sleep(STEP_WAIT)
            tmux.type_text(pane.pane_id, a["other"]); time.sleep(0.3)
            tmux.send_key(pane.pane_id, "Enter")
        else:
            tmux.send_key(pane.pane_id, str(labels.index(a["choices"][0]) + 1))
        time.sleep(STEP_WAIT); screen = _screen(tmux, pane)
    for _ in range(3):                                   # a single-select that was already answered stays put
        if _on_submit(screen):
            break
        _tab(tmux, pane, "Right", STEP_WAIT); screen = _screen(tmux, pane)
    if not _on_submit(screen):
        raise control.Refused("Could not reach its Submit step. " + stop)
    want, got = _expected_summary(form, answers), _summary(screen)
    if any(got.get(h) != v for h, v in want.items()):
        raise control.Refused("Its summary does not match your answers ("
                              + "; ".join(f"{h}: {got.get(h, '?')}" for h in want) + "). " + stop)
    sub = next((m.group(1) for l in _body(screen) if (m := OPTION.match(l)) and m.group(2).startswith("Submit answers")), None)
    if sub is None:
        raise control.Refused("Could not find “Submit answers”. " + stop)
    tmux.send_key(pane.pane_id, sub); time.sleep(STEP_WAIT)
    after = extract_any(_screen(tmux, pane))
    with db as conn:
        conn.execute("DELETE FROM prompts WHERE session_id=?", (sid,))
    return {"submitted": want, "prompt": after}
