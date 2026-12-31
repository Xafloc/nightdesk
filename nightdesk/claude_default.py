"""Claude Code's own default model, set from Admin, Models (owner item 725).

"Default" in Nightdesk adds no flag, so Claude Code starts on the `model` in its settings.json. The owner can change
that line from the page. It is Claude Code's file, and the change reaches every Claude Code session, inside
Nightdesk or not, so this module is careful:

- only the top-level "model" value is touched; every other byte of the file stays as it was;
- only a model id Claude Code's own catalogue lists, or one of its aliases, is accepted;
- the file is backed up first (`<data>/backups/claude-settings.<time>.json`, 600), then written atomically
  (a temp file beside it, fsync, rename), with the same mode; a link is followed and its target written;
- undo puts the backup back as it was if the file is unchanged since the write, else puts back only the old model
  line; it refuses rather than guess.

The page is the only writer (`server.api_claude_default`; a test checks): it changes the owner's own settings.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

from .db import DB

UNDO_KEY = "claude_default_undo"


def _refuse(text: str):
    from .control import Refused
    raise Refused(text)


def _scan_string(text: str, i: int) -> int:
    """Index just past the JSON string that starts at text[i] (a quote)."""
    i += 1
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == '"':
            return i + 1
        i += 1
    raise ValueError("unterminated string")


def _skip_value(text: str, i: int) -> int:
    """Index just past the JSON value that starts at text[i] (after whitespace)."""
    c = text[i]
    if c == '"':
        return _scan_string(text, i)
    if c in "{[":
        depth = 0
        while i < len(text):
            c = text[i]
            if c == '"':
                i = _scan_string(text, i)
                continue
            if c in "{[":
                depth += 1
            elif c in "}]":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        raise ValueError("unterminated value")
    j = i
    while j < len(text) and text[j] not in ",}] \t\r\n":
        j += 1
    return j


def _ws(text: str, i: int) -> int:
    while i < len(text) and text[i] in " \t\r\n":
        i += 1
    return i


def model_span(text: str) -> tuple[int, int] | None:
    """Where the top-level "model" value sits in settings.json's text (start, end), or None when there is none.
    Nested "model" keys (inside env, permissions, ...) are never matched."""
    i = _ws(text, 0)
    if i >= len(text) or text[i] != "{":
        raise ValueError("not a JSON object")
    i = _ws(text, i + 1)
    while i < len(text) and text[i] != "}":
        if text[i] != '"':
            raise ValueError("a key was expected")
        k_end = _scan_string(text, i)
        key = json.loads(text[i:k_end])
        i = _ws(text, k_end)
        if text[i] != ":":
            raise ValueError("a colon was expected")
        v_start = _ws(text, i + 1)
        v_end = _skip_value(text, v_start)
        if key == "model":
            return v_start, v_end
        i = _ws(text, v_end)
        if i < len(text) and text[i] == ",":
            i = _ws(text, i + 1)
    return None


def with_model(text: str, model: str | None, raw: str | None = None) -> str:
    """settings.json's text with only its top-level model changed (None takes the line out; `raw` puts back a value
    exactly as its JSON text was, whatever its type). Checked: the result parses, and equals the old object with only
    "model" changed."""
    if raw is not None:
        value = json.loads(raw)
        model = raw                      # placed as written below
    old = json.loads(text)
    span = model_span(text)
    if model is None:
        if span is None:
            return text
        # take out `"model": value` and one comma next to it, nothing else
        k_start = text.rfind('"model"', 0, span[0])
        end = _ws(text, span[1])
        if end < len(text) and text[end] == ",":
            new = text[:k_start] + text[_ws(text, end + 1):]
        else:                       # the last key: take out the comma before it instead
            j = k_start - 1
            while j >= 0 and text[j] in " \t\r\n":
                j -= 1
            new = (text[:j] + text[span[1]:]) if j >= 0 and text[j] == "," else (text[:k_start] + text[span[1]:])
    elif span is None:
        brace = text.index("{")
        body_empty = text[_ws(text, brace + 1)] == "}"
        new = text[:brace + 1] + f'\n  "model": {raw if raw is not None else json.dumps(model)}' + ("\n" if body_empty else ",") + text[brace + 1:]
    else:
        new = text[:span[0]] + (raw if raw is not None else json.dumps(model)) + text[span[1]:]
    want = dict(old)
    if model is None:
        want.pop("model", None)
    else:
        want["model"] = value if raw is not None else model
    if json.loads(new) != want:
        raise ValueError("the edit changed more than the model line")
    return new


def settings_path(adapter) -> Path:
    folder = getattr(adapter, "config_dir", None)
    if folder is None:
        _refuse("Nightdesk does not know where Claude Code keeps its settings here.")
    return Path(folder) / "settings.json"


def _target(path: Path) -> Path:
    """The real file (a link is followed, so a dotfiles link stays a link). Ours, a regular file."""
    real = Path(os.path.realpath(path))
    st = os.stat(real)
    if not os.path.isfile(real) or st.st_uid != os.getuid():
        _refuse("Claude Code's settings.json is not a regular file of yours, so Nightdesk leaves it alone.")
    return real


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _write(real: Path, data: bytes, expect: bytes) -> None:
    """Atomic: a temp file beside it, fsync, rename; same mode. Refused if the file changed since it was read."""
    mode = os.stat(real).st_mode & 0o777
    fd, tmp = tempfile.mkstemp(prefix=".settings.", suffix=".nightdesk", dir=real.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        # Checked just before the rename. A write by Claude Code between this read and the rename would still be
        # lost: a small window, which only a lock Claude Code also takes could close, and it takes none.
        if real.read_bytes() != expect:
            _refuse("Claude Code's settings.json changed just now (Claude Code may have written it). Try again.")
        os.replace(tmp, real)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def view(db: DB, adapter) -> dict | None:
    """What the page shows: the model in settings.json now, the models Claude Code lists, and whether Undo can
    run. None when Nightdesk does not know where Claude Code keeps its settings."""
    if getattr(adapter, "config_dir", None) is None:
        return None
    path = settings_path(adapter)
    try:
        model = json.loads(path.read_text()).get("model")
        error = None
    except FileNotFoundError:
        model, error = None, None
    except (OSError, ValueError, AttributeError) as e:
        model, error = None, f"Claude Code's settings.json cannot be read ({type(e).__name__}), so it cannot be changed here."
    undo = db.query("SELECT value FROM kv WHERE key=?", (UNDO_KEY,))
    return {"model": model if isinstance(model, str) else None, "error": error,
            "choices": choices(adapter), "path": str(path),
            "can_undo": bool(undo)}


def choices(adapter) -> list[str]:
    """What Set accepts: Claude Code's own aliases (they follow its newest models) and the ids its catalogue lists."""
    from .tiers import CLAUDE_ALIASES
    return list(CLAUDE_ALIASES) + [m["id"] for m in adapter.models()]


def _forget(backup) -> None:
    """A backup no Undo points to any more is removed: it may hold keys the owner has since rotated."""
    try:
        p = Path(backup)
        if p.name.startswith("claude-settings.") and p.is_file() and not p.is_symlink():
            p.unlink()
    except OSError:
        pass


def _prune(keep: Path) -> None:
    """Only the backup Undo points to is kept: older copies may hold keys the owner has since rotated."""
    for old in keep.parent.glob("claude-settings.*.json"):
        if old != keep and old.is_file() and not old.is_symlink():
            try:
                old.unlink()
            except OSError:
                pass


def _backup(data: Path, raw: bytes) -> Path:
    """The file as it was, private from the first byte (600, in a 700 folder) under a name no other backup has."""
    folder = Path(data) / "backups"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(folder, 0o700)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    for n in range(1000):
        path = folder / (f"claude-settings.{stamp}.json" if n == 0 else f"claude-settings.{stamp}-{n}.json")
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except FileExistsError:
            continue
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        return path
    _refuse("No free backup name was found, so settings.json was left alone.")


def _in_words(fn):
    """A file the system refuses (gone, a broken link, no permission) is said in words, never a bare error."""
    def run(*a, **k):
        try:
            return fn(*a, **k)
        except OSError as e:
            _refuse(f"Claude Code's settings.json could not be read or written ({e.strerror or type(e).__name__}), "
                    "so it was left as it was.")
    run.__doc__ = fn.__doc__
    return run


@_in_words
def set_model(db: DB, data: Path, adapter, model) -> dict:
    """The owner picks Claude Code's default model (page only). Only a model Claude Code lists; only that line."""
    from .control import log_action
    if not isinstance(model, str) or model not in set(choices(adapter)):
        from .tiers import CLAUDE_ALIASES
        _refuse(f"Pick a model Claude Code lists, or one of its aliases ({', '.join(CLAUDE_ALIASES)}).")
    path = settings_path(adapter)
    if not path.exists():
        _refuse("Claude Code has no settings.json yet. Start Claude Code once, then set it here.")
    real = _target(path)
    before = real.read_bytes()
    try:
        text = before.decode("utf-8")
        new = with_model(text, model).encode("utf-8")
        old_model = json.loads(text).get("model")
        span = model_span(text)
    except (UnicodeDecodeError, ValueError) as e:
        _refuse(f"Claude Code's settings.json could not be edited safely ({e}), so it was left alone.")
    if new == before:
        return {"model": model, "changed": False}
    backup = _backup(data, before)
    try:
        _write(real, new, before)
    except BaseException:
        _forget(backup)                 # nothing was changed, so this copy has no use: it may hold keys
        raise
    with db as conn:
        conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (UNDO_KEY, json.dumps(
            {"backup": str(backup), "wrote": _sha(new), "model": model,
             "old_raw": text[span[0]:span[1]] if span else None})))   # the old value exactly as written, any type
    _prune(backup)
    log_action(data, f"claude default model: {old_model!r} -> {model!r} in {real} (backup {backup})")
    return {"model": model, "changed": True, "backup": str(backup)}


@_in_words
def undo(db: DB, data: Path, adapter) -> dict:
    """Back to what settings.json said before the last change made here. The backup as it was, if the file is
    unchanged since; otherwise only the model line goes back, so Claude Code's own later changes stay, and only while
    the model is still the one Nightdesk wrote: a model the owner chose since (/model writes the same line) is the owner's."""
    from .control import log_action
    rows = db.query("SELECT value FROM kv WHERE key=?", (UNDO_KEY,))
    if not rows:
        _refuse("There is nothing to undo.")
    rec = json.loads(rows[0]["value"])
    real = _target(settings_path(adapter))
    now = real.read_bytes()
    if _sha(now) == rec["wrote"] and os.path.isfile(rec["backup"]):
        _write(real, Path(rec["backup"]).read_bytes(), now)
        how = "the backup put back"
    else:
        try:
            text = now.decode("utf-8")
            current = json.loads(text).get("model")
        except (UnicodeDecodeError, ValueError, AttributeError) as e:
            _refuse(f"settings.json changed since and cannot be read safely ({e}). The backup is {rec['backup']}.")
        if current != rec.get("model"):
            with db as conn:            # nothing of ours left to undo: the model there now is someone else's choice
                conn.execute("DELETE FROM kv WHERE key=?", (UNDO_KEY,))
            _forget(rec["backup"])
            _refuse(f"The model in settings.json is now {current!r}, not the {rec.get('model')!r} set here, so Undo "
                    "leaves it alone, and its backup is removed.")
        try:
            raw = rec.get("old_raw")
            new = (with_model(text, None, raw=raw) if raw is not None else with_model(text, None)).encode("utf-8")
        except (UnicodeDecodeError, ValueError) as e:
            _refuse(f"settings.json changed since, and its model line could not be put back safely ({e}). "
                    f"The backup is {rec['backup']}.")
        _write(real, new, now)
        how = "the model line put back (the file changed since, so the rest was kept)"
    with db as conn:
        conn.execute("DELETE FROM kv WHERE key=?", (UNDO_KEY,))
    _forget(rec["backup"])
    log_action(data, f"claude default model: undone, {how}")
    back = json.loads(rec["old_raw"]) if rec.get("old_raw") else None
    return {"model": back if isinstance(back, str) else None, "how": how}
