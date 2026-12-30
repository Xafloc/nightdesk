"""Copy what matters from transcripts on disk into the database.

Claude Code may delete old transcript files, so the database keeps its own copy
of the prose. Imports are incremental: each file is read from the byte offset
where the last pass stopped.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import ledger
from .db import DB


def import_file(db: DB, adapter, path: Path) -> str | None:
    """Import new lines from one transcript. Returns the session id, or None if unchanged."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = str(path)
    row = db.query("SELECT * FROM import_state WHERE path=?", (key,))
    state = row[0] if row else None
    if state and state["size"] == st.st_size and state["mtime"] == st.st_mtime:
        return None
    offset = state["offset"] if state else 0
    if offset > st.st_size:
        offset = 0  # the file was rewritten; turns are keyed by uuid, so a re-read is safe

    scan = adapter.scan(path, offset, last_msg=state["last_msg"] if state and offset else None)
    asid = scan.agent_session_id or path.stem
    skipped = dict(json.loads(state["skipped"])) if state and state["skipped"] else {}
    for k, v in scan.skipped.items():
        skipped[k] = skipped.get(k, 0) + v

    with db as conn:
        sid, _ = ledger.ensure_session(
            conn, adapter.name, asid, status_if_new="ended",
            transcript_path=key, cwd=scan.cwd, entrypoint=scan.entrypoint,
            first_message=scan.first_message, started_at=scan.first_ts,
            model=scan.model, summary=scan.summary,
            overwrite=("model", "summary"),
        )
        if scan.model:
            from . import tiers
            tiers.saw(conn, sid, scan.model)
        if scan.custom_title:
            conn.execute(
                "UPDATE sessions SET name=?, name_source='user' WHERE session_id=?"
                " AND (name IS NULL OR name_source IS NOT 'user')", (scan.custom_title, sid))
        conn.executemany(
            "INSERT OR IGNORE INTO turns(session_id, uuid, role, ts, text) VALUES (?,?,?,?,?)",
            [(sid, t["uuid"], t["role"], t["ts"], t["text"]) for t in scan.turns],
        )
        if scan.prompts:
            n = conn.execute(
                "SELECT COUNT(*) FROM turns WHERE session_id=? AND role='user'", (sid,)).fetchone()[0]
            conn.execute("UPDATE sessions SET turns=? WHERE session_id=?", (n, sid))
        if scan.context_known:
            conn.execute("UPDATE sessions SET context_tokens=? WHERE session_id=?",
                         (scan.context_tokens, sid))
        ledger.touch(conn, sid, scan.first_ts)
        ledger.touch(conn, sid, scan.last_ts)
        _add_tokens(conn, sid, scan)
        _save_state(conn, key, adapter.name, st, scan, sid, skipped)
    return sid


def _add_tokens(conn, sid: str, scan):
    conn.executemany(
        "INSERT INTO token_days(session_id, day, kind, input, output, cache_read, cache_write, replies)"
        " VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(session_id, day, kind) DO UPDATE SET"
        " input=input+excluded.input, output=output+excluded.output, cache_read=cache_read+excluded.cache_read,"
        " cache_write=cache_write+excluded.cache_write, replies=replies+excluded.replies",
        [(sid, day, kind, *nums) for (day, kind), nums in scan.tokens.items()])


def _save_state(conn, key: str, agent: str, st, scan, sid: str, skipped: dict | None = None):
    conn.execute(
        "INSERT INTO import_state(path, agent, size, mtime, offset, session_id, skipped, last_msg)"
        " VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET size=excluded.size,"
        " mtime=excluded.mtime, offset=excluded.offset, session_id=excluded.session_id,"
        " skipped=excluded.skipped, last_msg=excluded.last_msg",
        (key, agent, st.st_size, st.st_mtime, scan.offset, sid, json.dumps(skipped) if skipped else None,
         scan.last_msg))


def import_subagent_file(db: DB, adapter, path: Path, parent_asid: str) -> bool:
    """A sub-agent's transcript: only its token figures are kept, filed under the parent session."""
    try:
        st = os.stat(path)
    except OSError:
        return False
    key = str(path)
    row = db.query("SELECT * FROM import_state WHERE path=?", (key,))
    state = row[0] if row else None
    if state and state["size"] == st.st_size and state["mtime"] == st.st_mtime:
        return False
    offset = state["offset"] if state and state["offset"] <= st.st_size else 0
    scan = adapter.scan(path, offset, last_msg=state["last_msg"] if state and offset else None, tokens_only_as="sub")
    with db as conn:
        sid, _ = ledger.ensure_session(conn, adapter.name, parent_asid, status_if_new="ended")
        _add_tokens(conn, sid, scan)
        _save_state(conn, key, adapter.name, st, scan, sid)
    return True


def import_all(db: DB, adapters: dict, progress=None) -> dict:
    seen = changed = failed = 0
    for adapter in adapters.values():
        for path in adapter.transcripts():
            seen += 1
            try:
                if import_file(db, adapter, path):
                    changed += 1
            except Exception as e:  # one bad file must not stop the import
                failed += 1
                if progress:
                    progress(f"import failed for {path.name}: {e!r}")
            if progress and seen % 25 == 0:
                progress(f"import: {seen} files read")
        for path, parent in getattr(adapter, "subagent_transcripts", lambda: ())():
            try:
                import_subagent_file(db, adapter, path, parent)
            except Exception as e:
                failed += 1
                if progress:
                    progress(f"import failed for {path.name}: {e!r}")
    return {"files": seen, "changed": changed, "failed": failed}
