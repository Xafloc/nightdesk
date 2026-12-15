"""Pictures and documents a session shows the owner: `nd show FILE` puts one in its Interact conversation.

Documents (.md, .txt, .pdf) are kept in their own table, `shared`: text must be UTF-8 with no NUL bytes and
nothing key-shaped in it (leaks.py); a PDF is known by its bytes. The page shows text inline with Copy and
Download, and offers a PDF as a download only (its viewer cannot run under the sandbox these are served with).

Only PNG and JPEG, decided by the bytes, never the file name. Stored once under <data>/shown/,
named by the SHA-256 of the bytes. The page asks for a picture by its row number only: the
file name is built from the hash and kind this module wrote, so nothing a request carries ever
becomes a path. Served only behind the sign-in gate, with its exact type and nosniff.
"""
from __future__ import annotations

import hashlib
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from .db import DB

MAX_BYTES = 10 * 1024 * 1024
KEEP_DAYS = 30
TYPES = {"png": "image/png", "jpeg": "image/jpeg"}
DOC_TYPES = {"md": "text/markdown; charset=utf-8", "txt": "text/plain; charset=utf-8", "pdf": "application/pdf"}
DOC_EXT = {"md": "md", "txt": "txt", "pdf": "pdf"}
TEXT_EXT = {".md": "md", ".markdown": "md", ".txt": "txt"}
PDF = b"%PDF-"
HASH = re.compile(r"^[0-9a-f]{64}$")
PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8\xff"


class NotAPicture(ValueError):
    pass


def kind_of(data: bytes) -> str:
    """'png' or 'jpeg' from the bytes themselves; anything else is refused."""
    if data.startswith(PNG) and data[12:16] == b"IHDR":
        return "png"
    if data.startswith(JPEG) and len(data) > 4:
        return "jpeg"
    raise NotAPicture("Only PNG and JPEG pictures can be shown.")


def doc_kind(data: bytes, filename: str) -> str:
    """'pdf' from the bytes; 'md' or 'txt' from the name, for UTF-8 text. Anything else is refused."""
    if data.startswith(PDF):
        return "pdf"
    kind = TEXT_EXT.get(os.path.splitext(filename or "")[1].lower())
    if not kind:
        raise NotAPicture("Only PNG and JPEG pictures, and .md, .txt or .pdf documents, can be shown.")
    if b"\x00" in data:
        raise NotAPicture("That file is not plain text.")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise NotAPicture("That file is not UTF-8 text.")
    return kind


def safe_name(filename: str, kind: str) -> str:
    """A download name made only of plain characters, with the right extension."""
    base = os.path.splitext(os.path.basename(filename or ""))[0]
    base = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip(" ._")[:80] or "document"
    return f"{base}.{DOC_EXT[kind]}"


def _folder(data_dir: Path) -> Path:
    f = Path(data_dir) / "shown"
    f.mkdir(mode=0o700, exist_ok=True)
    return f


def _file(data_dir: Path, digest: str, kind: str) -> Path:
    if not HASH.match(digest) or kind not in TYPES:
        raise ValueError("not a stored picture")
    return Path(data_dir) / "shown" / f"{digest}.{'png' if kind == 'png' else 'jpg'}"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def save(db: DB, data_dir: Path, session_id: str, data: bytes, caption: str = "") -> int:
    if not data:
        raise NotAPicture("That file is empty.")
    if len(data) > MAX_BYTES:
        raise NotAPicture(f"That picture is over {MAX_BYTES // (1024 * 1024)} MB.")
    kind = kind_of(data)
    digest = hashlib.sha256(data).hexdigest()
    _folder(data_dir)
    path = _file(data_dir, digest, kind)
    if not path.exists():
        tmp = path.with_suffix(path.suffix + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    else:
        os.utime(path)
    caption = re.sub(r"\s+", " ", caption or "").strip()[:300]
    with db.lock:
        cur = db.conn.execute("INSERT INTO shown(session_id, hash, kind, caption, ts) VALUES (?,?,?,?,?)",
                              (session_id, digest, kind, caption, now()))
        db.conn.commit()
        return int(cur.lastrowid)


def _doc_file(data_dir: Path, digest: str, kind: str) -> Path:
    if not HASH.match(digest) or kind not in DOC_TYPES:
        raise ValueError("not a stored document")
    return Path(data_dir) / "shown" / f"{digest}.{DOC_EXT[kind]}"


def _write(path: Path, data: bytes) -> None:
    if path.exists():
        os.utime(path)
        return
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def save_doc(db: DB, data_dir: Path, session_id: str, data: bytes, filename: str, caption: str = "") -> int:
    from .leaks import find
    if not data:
        raise NotAPicture("That file is empty.")
    if len(data) > MAX_BYTES:
        raise NotAPicture(f"That document is over {MAX_BYTES // (1024 * 1024)} MB.")
    kind = doc_kind(data, filename)
    kinds = find(data.decode("utf-8" if kind != "pdf" else "latin-1", errors="replace"))
    if kinds:
        raise NotAPicture(f"That document seems to hold {' and '.join(kinds)}, so it was not shown. Take the key out first.")
    digest = hashlib.sha256(data).hexdigest()
    _folder(data_dir)
    _write(_doc_file(data_dir, digest, kind), data)
    caption = re.sub(r"\s+", " ", caption or "").strip()[:300]
    with db.lock:
        cur = db.conn.execute("INSERT INTO shared(session_id, hash, kind, name, size, caption, ts) VALUES (?,?,?,?,?,?,?)",
                              (session_id, digest, kind, safe_name(filename, kind), len(data), caption, now()))
        db.conn.commit()
        return int(cur.lastrowid)


def docs_for_session(db: DB, session_id: str, limit: int = 40) -> list[dict]:
    rows = db.query("SELECT id, kind, name, size, caption, ts FROM shared WHERE session_id=? ORDER BY id DESC LIMIT ?",
                    (session_id, limit))
    return [dict(r) for r in reversed(rows)]


def load_doc(db: DB, data_dir: Path, did: int) -> tuple[bytes, str, str, str] | None:
    """(bytes, content type, kind, download name) for document row `did`; None if there is none."""
    row = db.query("SELECT hash, kind, name FROM shared WHERE id=?", (int(did),))
    if not row:
        return None
    try:
        data = _doc_file(data_dir, row[0]["hash"], row[0]["kind"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != row[0]["hash"]:
            return None
    except (OSError, ValueError):
        return None
    return data, DOC_TYPES[row[0]["kind"]], row[0]["kind"], row[0]["name"]


def files_for_project(db: DB, cwd: str, limit: int = 60) -> list[dict]:
    """Every picture and document the sessions in one project folder showed the owner, newest first."""
    pics = db.query("SELECT 'picture' AS type, h.id, h.kind, NULL AS name, NULL AS size, h.caption, h.ts, h.session_id"
                    " FROM shown h JOIN sessions s ON s.session_id = h.session_id WHERE s.cwd = ?"
                    " ORDER BY h.id DESC LIMIT ?", (cwd, limit))
    docs = db.query("SELECT 'doc' AS type, d.id, d.kind, d.name, d.size, d.caption, d.ts, d.session_id"
                    " FROM shared d JOIN sessions s ON s.session_id = d.session_id WHERE s.cwd = ?"
                    " ORDER BY d.id DESC LIMIT ?", (cwd, limit))
    from . import mail
    out = sorted((dict(r) for r in [*pics, *docs]), key=lambda r: r["ts"], reverse=True)[:limit]
    names: dict = {}
    for r in out:
        if r["session_id"] not in names:
            names[r["session_id"]] = mail.label(db, r["session_id"])
        r["session_name"] = names[r["session_id"]]
    return out


def for_session(db: DB, session_id: str, limit: int = 40) -> list[dict]:
    rows = db.query("SELECT id, caption, ts FROM shown WHERE session_id=? ORDER BY id DESC LIMIT ?",
                    (session_id, limit))
    return [dict(r) for r in reversed(rows)]


def load(db: DB, data_dir: Path, pid: int) -> tuple[bytes, str] | None:
    """The picture with row number `pid`, and its content type; None if there is none."""
    row = db.query("SELECT hash, kind FROM shown WHERE id=?", (int(pid),))
    if not row:
        return None
    try:
        path = _file(data_dir, row[0]["hash"], row[0]["kind"])
        data = path.read_bytes()
        # The file must still be the bytes that were checked: same hash, same kind.
        if hashlib.sha256(data).hexdigest() != row[0]["hash"] or kind_of(data) != row[0]["kind"]:
            return None
    except (OSError, ValueError):
        return None
    return data, TYPES[row[0]["kind"]]


def prune(db: DB, data_dir: Path, keep_days: int = KEEP_DAYS) -> int:
    """Forget pictures older than keep_days; delete a file once no row names it."""
    cutoff = datetime.fromtimestamp(time.time() - keep_days * 86400, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    with db.lock:
        n = db.conn.execute("DELETE FROM shown WHERE ts < ?", (cutoff,)).rowcount
        n += db.conn.execute("DELETE FROM shared WHERE ts < ?", (cutoff,)).rowcount
        db.conn.commit()
    keep = {(r["hash"], r["kind"]) for r in db.query("SELECT DISTINCT hash, kind FROM shown")}
    keep |= {(r["hash"], r["kind"]) for r in db.query("SELECT DISTINCT hash, kind FROM shared")}
    folder = Path(data_dir) / "shown"
    if folder.is_dir():
        for e in os.scandir(folder):
            m = re.match(r"^([0-9a-f]{64})\.(png|jpg|md|txt|pdf)$", e.name)
            if m and (m.group(1), "jpeg" if m.group(2) == "jpg" else m.group(2)) not in keep:
                os.unlink(e.path)
    return n
