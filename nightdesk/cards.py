"""Project cards: what a project is, in a few lines, for the chief and for new sessions.

A card is built when it is read, from what the project already has: the opening of its CLAUDE.md
(or README.md), its git (branch, last tag, unreleased work), its govkit.json (branches and decision
register), and Nightdesk's own session counts. Nothing is copied or kept, so it cannot go stale.

The one stored part is the owner's note (`projects.note`), written only from the signed-in page:
what the project is for, for a folder that has nothing to read yet. A session may draft it
(`suggest`, `projects.suggested`): the page offers the draft in the note box, marked as a suggestion,
and it becomes the note only when the owner saves. The hook never hands a draft to a session. A session that starts in that
folder is handed the note by the hook, from `<data>/cards/<key>.txt`, which `save_note` keeps in step.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from . import allow, control, ledger, queries, releases, shown, tiers
from .db import DB
from .plugins import repo_root

Refused = control.Refused
NOTE_MAX = 2000
ABOUT_MAX = 600


def key_of(cwd: str) -> str:
    """The file name for a folder's note. The hook computes the same (a test checks)."""
    return hashlib.sha256(cwd.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def _clean_note(text) -> str:
    lines = [ln.rstrip() for ln in str(text or "").replace("\r\n", "\n").split("\n")]
    note = "\n".join(lines).strip()
    if len(note) > NOTE_MAX:
        raise Refused(f"Keep the note under {NOTE_MAX} characters; the detail belongs in the project's own CLAUDE.md.")
    return note


_IMPORT = re.compile(r"^@[A-Za-z0-9][A-Za-z0-9._/-]*\.md$")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_USERINFO = re.compile(r"^([a-z][a-z0-9+.-]*://)[^/@]*@", re.I)


def _read(root: Path, name: str) -> str | None:
    """A text file at the top of the repository, never one a link points outside it."""
    try:
        f = (root / name).resolve()
        if root.resolve() not in f.parents:
            return None
        return f.read_text(errors="replace")[:20000]
    except OSError:
        return None


def remote_url(url: str | None) -> str | None:
    """The origin URL without any user name or token in it."""
    return _USERINFO.sub(r"\1", url) if url else url


def _opening(raw: str) -> str:
    """The opening section's first paragraphs of a markdown file, short. Headings, comments, badges,
    tables, code and 'Last worked on' lines are skipped."""
    raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    paras, cur, fence = [], [], False
    for ln in raw.splitlines():
        s = ln.strip()
        if s.startswith("```"):
            fence = not fence
            continue
        if fence:
            continue
        if (not s or s.startswith(("#", "|", "![", "[![", ">")) or _IMPORT.match(s)      # "@AGENTS.md": an import
                or s.lower().startswith("last worked on")):
            if cur:
                paras.append(" ".join(cur))
                cur = []
            if s.startswith("#") and paras:
                break                        # the opening section only
            continue
        cur.append(_LINK.sub(r"\1", s))
    if cur:
        paras.append(" ".join(cur))
    text = ""
    for p in paras:
        if len(text) + len(p) > ABOUT_MAX and text:
            break
        text = (text + "\n\n" + p).strip()
    return text[:ABOUT_MAX].rstrip() + ("…" if len(text) > ABOUT_MAX else "") if text else ""


def about(root: Path | None) -> list[dict]:
    """The opening prose of README.md (what the project is) and CLAUDE.md (how to work there), each
    as {"from", "text"}."""
    found = []
    if not root:
        return found
    for name in ("README.md", "CLAUDE.md"):
        raw = _read(root, name)
        text = _opening(raw) if raw is not None else ""
        if text:
            found.append({"from": name, "text": text})
    return found


# The project's own product, design and security documents (upkeep design, docs/UPKEEP.md section 4): docs/<NAME>.md,
# else <NAME>.md at the top. A missing one is shown as missing, never as empty.
PROJECT_DOCS = ("PRODUCT", "DESIGN", "SECURITY")
# A threat model is a SECURITY.md heading that names threats or what is not protected. Presence only: the card never
# rates one.
THREAT_HEADING = re.compile(r"^#{1,6}\s+.*\b(threat|threats|threat model|attack|attacker|"
                            r"what (it|this|we) (does|do) not protect|not protected|out of scope)\b", re.I | re.M)


def project_docs(root: Path | None) -> dict:
    """{"docs": [{"name", "path" or None, "text"}], "threat_model": True/False/None (None: no SECURITY.md)}."""
    out, threat = [], None
    for name in PROJECT_DOCS:
        path, raw = None, None
        if root:
            for rel in (f"docs/{name}.md", f"{name}.md"):
                raw = _read(root, rel)
                if raw is not None:
                    path = rel
                    break
        out.append({"name": name, "path": path, "text": _opening(raw) if raw else ""})
        if name == "SECURITY":
            threat = bool(THREAT_HEADING.search(raw)) if raw is not None else None
    return {"docs": out, "threat_model": threat}


# Verify skills (docs/UPKEEP.md section 1): `.claude/skills/verify/SKILL.md` at the top or in any folder below it,
# as Claude Code finds nested skills. The walk is bounded and skips folders that are never the project's own.
VERIFY_REL = Path(".claude") / "skills" / "verify" / "SKILL.md"
VERIFY_SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "target", "vendor", ".next",
               ".cache", "Pods", "DerivedData", ".tox", ".mypy_cache", ".pytest_cache", "coverage"}
VERIFY_DEPTH = 4
VERIFY_MAX_DIRS = 4000


def verify_skills(root: Path | None) -> list[str]:
    """The project's verify skills as paths relative to the repository, the top one first. Links are not followed."""
    if not root:
        return []
    found, seen, todo = [], 0, [(Path(root), 0)]
    while todo and seen < VERIFY_MAX_DIRS:
        d, depth = todo.pop(0)
        seen += 1
        f = d / VERIFY_REL
        try:
            if f.is_file() and not f.is_symlink():
                found.append(str(f.relative_to(root)))
        except OSError:
            pass
        if depth >= VERIFY_DEPTH:
            continue
        try:
            kids = sorted(e for e in d.iterdir() if e.is_dir() and not e.is_symlink()
                          and e.name not in VERIFY_SKIP and e.name != ".claude")
        except OSError:
            continue
        todo += [(k, depth + 1) for k in kids]
    return found


def _git_facts(root: Path) -> dict | None:
    if not (root / ".git").exists():
        return None
    g = releases._git
    out = {"branch": g(root, "rev-parse", "--abbrev-ref", "HEAD"),
           "last_tag": g(root, "describe", "--tags", "--abbrev=0"),
           "remote": remote_url(g(root, "remote", "get-url", "origin"))}
    try:
        gk = json.loads((root / "govkit.json").read_text())
    except (OSError, ValueError):
        gk = None
    if isinstance(gk, dict):
        b = gk.get("branches") or {}
        out["working"], out["release"] = b.get("working"), b.get("release")
        t = (gk.get("guardrails") or {}).get("tracker") or {}
        reg = (t.get("issues") or {}).get("register")
        out["register"] = reg if t.get("enabled") and isinstance(reg, int) else None
        u = releases.check(root)
        out["unreleased"] = u["count"] if u else 0
        out["unreleased_code"], out["unreleased_docs"] = (u["code"], u["docs"]) if u else (0, 0)
    return out


def _find(db: DB, name: str) -> dict:
    """A project by its name, folder name or path. Ambiguous or unknown: a refusal that says so."""
    want = (name or "").strip()
    if not want:
        raise Refused("Name a project.")
    ps = queries.projects(db)
    exact = [p for p in ps if want in (p["cwd"], p["cwd"].rstrip("/"))]
    if exact:
        return exact[0]
    low = want.lower()
    hits = [p for p in ps if low in (p["project"].lower(), os.path.basename(p["cwd"].rstrip("/")).lower())]
    if not hits:
        hits = [p for p in ps if low in p["project"].lower() or low in p["cwd"].lower()]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise Refused(f"No project matches {want!r}. `nd projects` lists them.")
    raise Refused(f"{want!r} matches {len(hits)} projects: " + ", ".join(sorted(p['project'] for p in hits)[:8])
                  + ". Use more of the name or the full path.")


def _note(db: DB, cwd: str) -> str:
    rows = db.query("SELECT note FROM projects WHERE cwd=?", (cwd,))
    return (rows[0]["note"] or "") if rows else ""


def _suggestion(db: DB, cwd: str) -> dict | None:
    rows = db.query("SELECT suggested, suggested_by, suggested_at FROM projects WHERE cwd=?", (cwd,))
    if not rows or not rows[0]["suggested"]:
        return None
    by = rows[0]["suggested_by"]
    try:
        from . import mail
        who = mail.label(db, by) if by and by != "owner" else by
    except Exception:
        who = by
    return {"text": rows[0]["suggested"], "by": who, "at": rows[0]["suggested_at"]}


def suggest(db: DB, data: Path, name: str, text, by: str) -> dict:
    """A session's draft of the owner's note. It is shown to the owner, never used as the note."""
    draft = _clean_note(text)
    if not draft:
        raise Refused("Write the suggested note.")
    from .leaks import refuse_secrets
    refuse_secrets(draft, "the suggestion")
    p = _find(db, name)
    with db as conn:
        conn.execute("INSERT INTO projects(cwd, suggested, suggested_by, suggested_at, created_at) VALUES (?,?,?,?,?)"
                     " ON CONFLICT(cwd) DO UPDATE SET suggested=excluded.suggested, suggested_by=excluded.suggested_by,"
                     " suggested_at=excluded.suggested_at", (p["cwd"], draft, by, ledger.now_iso(), ledger.now_iso()))
    control.log_action(data, f"project {p['cwd']!r} note suggested by {by} ({len(draft)} chars)")
    return {"cwd": p["cwd"], "project": p["project"]}


def card(db: DB, name: str | None = None, *, cwd: str | None = None) -> dict:
    p = _find(db, cwd or name or "")
    root = repo_root(p["cwd"]) if p["exists"] else None
    ws = db.query("SELECT name FROM workspaces WHERE id=?", (p["workspace_id"],)) if p["workspace_id"] else []
    return {"project": p["project"], "cwd": p["cwd"], "exists": p["exists"],
            "workspace": ws[0]["name"] if ws else None, "workspace_id": p["workspace_id"],
            "note": _note(db, p["cwd"]), "suggested": _suggestion(db, p["cwd"]), "about": about(root),
            "repo": str(root) if root and root != Path(p["cwd"]) else None,
            "git": _git_facts(root) if root else None,
            "sessions": p["sessions"], "live": p["live"], "started": p["started"], "last_worked": p["last_worked"],
            "files": shown.files_for_project(db, p["cwd"]),
            "agents": allow.allowed(db, p["cwd"]), "agent_choices": allow.choices(),
            "primary": allow.primary(db, p["cwd"]),
            # as launches read it: the nearest project at or above the folder (a sub-folder shares its parent's)
            "tier": tiers.project_tier(db, p["cwd"]),
            "tier_from": (lambda k: k if k and k != p["cwd"] else None)(tiers.tier_owner(db, p["cwd"])
                                                                         or allow.project_of(db, p["cwd"])),
            **_checks(db, p["cwd"], root)}


def _checks(db: DB, cwd: str, root: Path | None) -> dict:
    from . import upkeep
    v, pd = verify_skills(root), project_docs(root)
    from .checks import latest_verify
    from .checks import repo_of
    last = latest_verify(db, repo_of(str(root))) if root else None
    return {"verify": v, **pd, "upkeep": upkeep.for_card(db, cwd, v, pd["threat_model"]),
            "last_verify": {k: last[k] for k in ("result", "sha", "at", "agent", "text")} if last else None}


def save_note(db: DB, data: Path, cwd: str, text) -> dict:
    """The owner's note on a project. Signed-in page only: no CLI or mail path writes it."""
    note = _clean_note(text)
    from .leaks import refuse_secrets
    refuse_secrets(note, "the note")
    if not cwd or not (db.query("SELECT 1 FROM projects WHERE cwd=?", (cwd,))
                       or db.query("SELECT 1 FROM sessions WHERE cwd=? LIMIT 1", (cwd,))):
        raise Refused("Nightdesk does not know that project.")
    with db as conn:
        conn.execute("INSERT INTO projects(cwd, note, created_at) VALUES (?,?,?)"
                     " ON CONFLICT(cwd) DO UPDATE SET note=excluded.note", (cwd, note or None, ledger.now_iso()))
        # The owner has decided: a draft they saw is settled, whether they kept it, changed it or cleared it.
        conn.execute("UPDATE projects SET suggested=NULL, suggested_by=NULL, suggested_at=NULL WHERE cwd=?", (cwd,))
    write_file(data, cwd, note)
    control.log_action(data, f"project {cwd!r} note {'saved' if note else 'cleared'} ({len(note)} chars)")
    return {"cwd": cwd, "note": note}


def write_file(data: Path, cwd: str, note: str) -> None:
    """The copy the hook reads. Written whole and renamed into place; removed when the note is."""
    d = Path(data) / "cards"
    f = d / (key_of(cwd) + ".txt")
    if not note:
        try:
            f.unlink()
        except FileNotFoundError:
            pass
        return
    d.mkdir(mode=0o700, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(note)
    os.chmod(tmp, 0o600)
    os.replace(tmp, f)


def sync_files(db: DB, data: Path) -> None:
    """On start: the hook's copies match the database (a restore or a hand edit cannot leave one stale)."""
    want = {key_of(r["cwd"]): r["note"] for r in db.query("SELECT cwd, note FROM projects WHERE note IS NOT NULL AND note != ''")}
    d = Path(data) / "cards"
    if d.is_dir():
        for f in d.glob("*.txt"):
            if f.stem not in want:
                f.unlink()
    for r in db.query("SELECT cwd, note FROM projects WHERE note IS NOT NULL AND note != ''"):
        write_file(data, r["cwd"], r["note"])


def lines(c: dict) -> list[str]:
    """A card as text, for `nd projects NAME`."""
    out = [f"{c['project']}  ({c['cwd']})" + ("" if c["exists"] else "  [folder gone]")]
    out.append(f"Workspace: {c['workspace'] or 'Unassigned'}. Sessions: {c['sessions']}"
               + (f", {c['live']} live" if c["live"] else "") + (f". Last worked {c['last_worked'][:10]}" if c["last_worked"] else ". Not worked in yet") + ".")
    if c["note"]:
        out += ["", "Owner's note:", *("  " + ln for ln in c["note"].splitlines())]
    for a in c["about"]:
        out += ["", f"From {a['from']}:", *("  " + ln for ln in a["text"].splitlines())]
    if c.get("suggested"):
        sg = c["suggested"]
        out += ["", f"Suggested note, from {sg['by'] or 'a session'} (the owner has not saved it):",
                *("  " + ln for ln in sg["text"].splitlines())]
    if not c["note"] and not c["about"]:
        out += ["", "No note and no CLAUDE.md or README.md yet: nothing says what this project is."]
    if c.get("files"):
        out += ["", f"Shared by its sessions ({len(c['files'])}, newest first):"]
        for f in c["files"][:10]:
            what = f["name"] or (f"picture {f['id']}" + (f": {f['caption']}" if f["caption"] else ""))
            out.append(f"  {f['ts'][:10]}  {what}  (from {f['session_name']})")
    g = c["git"]
    if g:
        bits = [f"on {g['branch']}" if g.get("branch") else None,
                f"last tag {g['last_tag']}" if g.get("last_tag") else "no tags",
                f"flow {g['working']} -> {g['release']}" if g.get("working") and g.get("release") else None,
                (f"{g['unreleased']} unreleased commit(s)" + (", docs only" if g.get("unreleased_code") == 0 else
                 f" ({g['unreleased_code']} code, {g['unreleased_docs']} docs)" if g.get("unreleased_docs") else ""))
                if g.get("unreleased") else None,
                f"decision register #{g['register']}" if g.get("register") else None,
                g.get("remote")]
        out += ["", "Git: " + "; ".join(b for b in bits if b) + "."]
    elif c["exists"]:
        out += ["", "Git: not a repository."]
    v = c.get("verify")
    if v is not None and c["exists"]:
        out += ["", "Verify skill: " + (", ".join(v) if v else "none (.claude/skills/verify/SKILL.md)") + "."]
        lv = c.get("last_verify")
        if lv:
            out.append(f"Last verify run: {lv['result']} on {lv['sha'][:9]}, {lv['at'][:16]}, by {lv['agent'] or '?'}.")
    if c.get("docs") and c["exists"]:
        have = [f"{d['name']} ({d['path']})" for d in c["docs"] if d["path"]]
        miss = [d["name"] for d in c["docs"] if not d["path"]]
        out.append("Docs: " + ("; ".join(have) if have else "none") + (f"; missing {', '.join(miss)}" if miss else "") + ".")
        u = c.get("upkeep") or {}
        names = {x["id"]: x["label"] for x in u.get("choices", [])}
        out.append("Weekly upkeep: " + (", ".join(names.get(r, r) for r in u["chosen"]) + f" (on {u['day']} night)"
                                        if u.get("chosen") else "none chosen (the owner ticks it on the card)") + ".")
        if c.get("threat_model") is not True:
            out.append("No threat model: " + ("there is no SECURITY.md." if c.get("threat_model") is None
                       else "SECURITY.md has no section on threats or what it does not protect against."))
    return out
