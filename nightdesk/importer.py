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

    scan = adapter.scan(path, offset)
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
        conn.execute(
            "INSERT INTO import_state(path, agent, size, mtime, offset, session_id, skipped)"
            " VALUES (?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET size=excluded.size,"
            " mtime=excluded.mtime, offset=excluded.offset, session_id=excluded.session_id,"
            " skipped=excluded.skipped",
            (key, adapter.name, st.st_size, st.st_mtime, scan.offset, sid,
             json.dumps(skipped) if skipped else None),
        )
    return sid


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
    return {"files": seen, "changed": changed, "failed": failed}
