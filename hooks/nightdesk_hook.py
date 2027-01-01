#!/usr/bin/env python3
"""Nightdesk hook: turn one Claude Code hook event into one file in the inbox.

Rules this script must keep:
  * standard library only, and no import from the nightdesk package;
  * never talks to the server or the database;
  * never blocks or breaks the session: every path ends in exit code 0 and
    prints nothing on stdout;
  * anything it cannot work out is null, never guessed.
"""
import hashlib
import json
import os
import sys
import time
import uuid

T0 = time.monotonic()
AGENT = "claude"
# Copy of nightdesk.ids.NIGHTDESK_NS. Fixed forever.
NIGHTDESK_NS = uuid.UUID("5b339555-771c-465d-b9ec-9370460af65d")
# Events whose `source` or `reason` field we lift to the top level.
SOURCE_FIELD = {"SessionStart": "source", "SessionEnd": "reason", "PreCompact": "trigger",
                "PostCompact": "trigger"}


def data_dir():
    # Copy of nightdesk.paths.data_dir().
    if os.environ.get("NIGHTDESK_DATA"):
        return os.environ["NIGHTDESK_DATA"]
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "nightdesk")


MACOS = sys.platform == "darwin"


def _mac_libc():
    import ctypes
    import ctypes.util
    return ctypes.CDLL(ctypes.util.find_library("c") or "/usr/lib/libc.dylib")


def _mac_start(pid):
    # Copy of nightdesk.procs._mac_start: p_starttime of kinfo_proc, in microseconds.
    import ctypes
    import struct
    mib = (ctypes.c_int * 4)(1, 14, 1, int(pid))
    buf = ctypes.create_string_buffer(1024)
    size = ctypes.c_size_t(len(buf))
    if _mac_libc().sysctl(mib, 4, buf, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0 or size.value < 648:
        return None
    sec, usec = struct.unpack_from("=qi", buf.raw, 0)
    return sec * 1000000 + usec if sec > 0 else None


_PS = None


def _mac_ps():
    """{pid: (ppid, argv0)} from one `ps` call; macOS has no /proc."""
    global _PS
    if _PS is None:
        _PS = {}
        import subprocess
        out = subprocess.run(["/bin/ps", "-A", "-o", "pid=,ppid=,args="], capture_output=True,
                             text=True, timeout=2).stdout
        for line in out.splitlines():
            parts = line.split(None, 2)
            if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
                _PS[int(parts[0])] = (int(parts[1]), (parts[2].split() or [""])[0] if len(parts) > 2 else "")
    return _PS


def proc_start(pid):
    try:
        if MACOS:
            return _mac_start(pid)
        with open("/proc/%d/stat" % pid) as f:
            stat = f.read()
        return int(stat[stat.rindex(")") + 2:].split()[19])
    except Exception:
        return None


def parent(pid):
    try:
        if MACOS:
            return _mac_ps()[pid][0]
        with open("/proc/%d/stat" % pid) as f:
            stat = f.read()
        return int(stat[stat.rindex(")") + 2:].split()[1])
    except Exception:
        return None


def looks_like_agent(pid):
    try:
        if MACOS:
            return os.path.basename(_mac_ps()[pid][1]) == "claude"
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            argv0 = f.read().split(b"\0")[0].decode("utf-8", "replace")
        return os.path.basename(argv0) == "claude"
    except Exception:
        return False


def agent_process():
    """(pid, start) of the Claude Code process this hook runs under, or (None, None)."""
    env_pid = os.environ.get("CLAUDE_PID")
    if env_pid and env_pid.isdigit():
        start = proc_start(int(env_pid))
        if start is not None:
            return int(env_pid), start
    pid = os.getppid()
    for _ in range(12):
        if not pid or pid <= 1:
            break
        if looks_like_agent(pid):
            return pid, proc_start(pid)
        pid = parent(pid)
    return None, None


def boot_id():
    try:
        if MACOS:
            import ctypes
            buf = ctypes.create_string_buffer(256)
            size = ctypes.c_size_t(len(buf))
            if _mac_libc().sysctlbyname(b"kern.bootsessionuuid", buf, ctypes.byref(size), None, ctypes.c_size_t(0)) == 0:
                return buf.value.decode("ascii", "replace").strip() or None
            return None
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except Exception:
        return None


def tmux_target():
    """'<socket path>|<pane id>' when running inside tmux, else None."""
    tmux, pane = os.environ.get("TMUX"), os.environ.get("TMUX_PANE")
    if not tmux or not pane:
        return None
    return "%s|%s" % (tmux.split(",")[0], pane)


def log(root, line):
    try:
        with open(os.path.join(root, "logs", "hook.log"), "a") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%S") + " " + line + "\n")
    except Exception:
        pass


def card_key(cwd):
    """Must match nightdesk.cards.key_of (a test checks)."""
    return hashlib.sha256(cwd.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def card_note(root, cwd):
    """The owner's note on the project this folder belongs to (the nearest folder with one), or None."""
    if not cwd or not os.path.isabs(cwd):
        return None
    d = os.path.normpath(cwd)
    for _ in range(12):
        try:
            with open(os.path.join(root, "cards", card_key(d) + ".txt")) as f:
                return f.read(4000).strip() or None
        except Exception:
            pass
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up
    return None


def say_once(root, event, asid, source, cwd=None):
    """At the start of a session or a prompt, tell the session once about a change to the AFK or
    NIGHT switches; at the start of a new conversation, hand it the owner's note on its project; after
    a checkpoint's compact, hand back its handoff note. Prints at most one JSON object (Claude Code
    reads only the first)."""
    if event not in ("SessionStart", "UserPromptSubmit"):
        return
    lines = []
    try:
        with open(os.path.join(root, "switches.json")) as f:
            sw = json.load(f)
    except Exception:
        sw = None
    safe = "".join(c for c in asid if c.isalnum() or c == "-")
    if sw:
        marker = os.path.join(root, "status", safe + ".switches")
        try:
            with open(marker) as f:
                seen = json.load(f)
        except Exception:
            seen = {}
        if seen.get("v") != sw.get("v"):
            nd = sw.get("nd") or "nd"
            if sw.get("afk") or sw.get("night"):
                who = ('send it to the chief with `%s mail send --to Chief "..."`' % nd) if sw.get("chief") \
                    else "say it in your reply"
                lines.append("Nightdesk: the owner is %s. Do not stop to wait for them in this window: carry on with "
                             "what is safe, and if something needs them, %s." %
                             ("asleep (NIGHT is on)" if sw.get("night") else "away from the computer (AFK)", who))
            elif seen.get("afk") or seen.get("night"):
                lines.append("Nightdesk: the owner is back.")
            try:
                with open(marker + ".tmp", "w") as f:
                    json.dump({"v": sw.get("v"), "afk": sw.get("afk"), "night": sw.get("night")}, f)
                os.rename(marker + ".tmp", marker)
            except Exception:
                pass
    if event == "SessionStart" and sw and sw.get("nd"):
        # Questions asked only in a session's own window get lost: the owner looks at the board.
        lines.append('Nightdesk: when you need the owner to decide or do something (a merge, a sign-in, a '
                     'choice), put it on their whiteboard as well as in your reply: `%s board ask "ONE '
                     'QUESTION THEY CAN ANSWER YES OR NO" --recommend "..." --why "..."`. Their answer comes '
                     'back to you through the chief. When your permission check stops a step the owner must '
                     'approve, post `%s board ask "THE STEP" --session-own-window` in the same turn. When you produce something the owner should see, hear or keep (a '
                     'screenshot, a document, audio, a video, an export), run `%s show FILE --caption "..."`: it '
                     'appears in your Interact window and in Files on their page, to read, play or download. '
                     'Never a file holding a secret.' % (sw["nd"], sw["nd"], sw["nd"]))
        # A background wait on `pgrep -f "text"` matches its own command line, never ends, and once kept a
        # session's mail and its update waiting for a day.
        lines.append('Nightdesk: to wait in the background for another process, wait on its PID '
                     '(`while kill -0 PID 2>/dev/null; do sleep 10; done`). `pgrep -f "some text"` inside a loop '
                     'matches the loop itself and never ends; if you must, use `pgrep -f "[s]ome text"`.')
    if event == "SessionStart" and source in ("startup", "clear"):
        note = card_note(root, cwd)
        if note:
            lines.append("Nightdesk: the owner's note on this project, from its project card (their own words, "
                         "written on the Nightdesk page):\n" + note)
    if event == "SessionStart" and source == "compact":
        handoff = os.path.join((sw or {}).get("handoffs") or os.path.join(root, "handoffs"), safe + ".md")
        if os.path.exists(handoff):
            lines.append("Nightdesk: this conversation was just compacted at a checkpoint. Read your handoff note at "
                         "%s first, and carry on from it." % handoff)
    if lines:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": "\n".join(lines)}}))


def main():
    # Grok Build runs Claude Code's hooks too, by default (its [compat.claude] setting), and always sets
    # GROK_HOOK_EVENT. Its sessions are not Claude's: until Nightdesk has a Grok adapter they are dropped here,
    # never filed as Claude sessions (docs/SECOND-AGENT.md, phase 0).
    if os.environ.get("GROK_HOOK_EVENT"):
        return
    root = data_dir()
    inbox = os.path.join(root, "inbox")
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except Exception as e:
        log(root, "bad stdin: %r" % e)
        return
    asid = payload.get("session_id")
    event = payload.get("hook_event_name")
    if not asid or not event:
        log(root, "skipped: no session_id or hook_event_name")
        return
    if not os.path.isdir(inbox):
        return  # Nightdesk is not set up for this user; stay silent.

    pid, start = agent_process()
    now = time.time()
    event_id = str(uuid.uuid4())
    ev = {
        "v": 1,
        "event_id": event_id,
        "session_id": str(uuid.uuid5(NIGHTDESK_NS, "%s:%s" % (AGENT, asid))),
        "agent": AGENT,
        "event": event,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now)) + ".%03dZ" % (int(now * 1000) % 1000),
        "agent_session_id": asid,
        "transcript_path": payload.get("transcript_path"),
        "cwd": payload.get("cwd"),
        "source": payload.get(SOURCE_FIELD.get(event, "")),
        "launch_token": os.environ.get("NIGHTDESK_LAUNCH_TOKEN") or None,
        "session_name": os.environ.get("NIGHTDESK_SESSION_NAME") or None,
        "agent_pid": pid,
        "agent_proc_start": start,
        "boot_id": boot_id(),
        "tmux_target": tmux_target(),
        "subagent": bool(payload.get("agent_id")),
        "hook_ms": None,
        "payload": payload,
    }
    # Prompts and replies are imported from the transcript; do not keep a second copy here.
    for bulky in ("prompt", "last_assistant_message", "message"):
        if isinstance(payload.get(bulky), str) and len(payload[bulky]) > 500:
            payload[bulky] = payload[bulky][:500]
    ev["hook_ms"] = round((time.monotonic() - T0) * 1000, 1)
    tmp = os.path.join(inbox, event_id + ".json.tmp")
    with open(tmp, "w") as f:
        json.dump(ev, f)
    os.rename(tmp, os.path.join(inbox, event_id + ".json"))
    log(root, "%s %s pid=%s %sms" % (event, asid, pid, ev["hook_ms"]))
    say_once(root, event, asid, ev["source"], payload.get("cwd"))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # never let a hook failure reach the session
        try:
            log(data_dir(), "error: %r" % e)
        except Exception:
            pass
    sys.exit(0)
