"""Model tiers and roles (#187, owner item 647).

A tier is a plain word (light, normal, hard, premium) that each provider maps to a model and an effort level, one line
each in config.toml. A role (the chief, project sessions, workers, night tasks, quick chat and the morning brief, the
two reviewers) names a provider and a tier. "default" adds no flag: the agent's own choice, as before tiers existed.

    [tiers]
    provider = "claude"
    [tiers.claude]
    normal = "sonnet medium"        # model, then an effort level (optional)
    [roles]
    night = "normal"                # a tier, or "grok hard": a provider, then a tier

A session's tier, model and effort are recorded when it starts (kv `tier_<sid>`), so a resume or a restore starts it
with the same ones, and the page shows the tier on its card.
"""
from __future__ import annotations

import json

TIERS = ("light", "normal", "hard", "premium")
DEFAULT = "default"                     # no tier: no --model or --effort flag at all

# What each tier means per provider, until config.toml says otherwise. Claude Code takes these model aliases itself.
# Grok's effort levels are not listed by Grok, so its tiers name a model only.
TABLES = {
    "claude": {"light": ("haiku", None), "normal": ("sonnet", "medium"), "hard": ("opus", "high"),
               "premium": ("opus", "max")},
    "grok": {"light": ("grok-4.7-build-fast", None), "normal": ("grok-4.7", None), "hard": ("grok-4.7", None),
             "premium": ("grok-4.7", None)},
}

# Who uses which tier, until config.toml says otherwise. "default" keeps what each did before tiers.
ROLES = {
    "chief": DEFAULT,
    "project": DEFAULT,                 # a session the owner starts from the page or a terminal
    "worker": DEFAULT,                  # one another session starts (nd launch from a session, a handoff)
    "night": "normal",                  # night tasks and launch routines, unless the routine names its own model
    "quick": "light",                   # quick chat
    "news": "light",                    # the morning brief
    "review1": DEFAULT,                 # the first reviewer (Claude Code's /code-review)
    "review2": "grok default",          # the second reviewer, over 400 changed lines
}
ROLE_WORDS = {"chief": "the chief", "project": "project sessions", "worker": "workers", "night": "night tasks",
              "quick": "quick chat", "news": "the morning brief", "review1": "the first reviewer",
              "review2": "the second reviewer"}

# Claude Code's own model aliases: accepted by `--model` though its catalogue lists full ids only.
CLAUDE_ALIASES = ("haiku", "sonnet", "opus", "fable")


class TierError(ValueError):
    """A tier, role or table line that cannot be used, said in words for the owner."""


def parse_line(text: str) -> tuple[str, str | None]:
    """'sonnet medium' -> ('sonnet', 'medium'); 'haiku' -> ('haiku', None)."""
    words = str(text).split()
    if not 1 <= len(words) <= 2:
        raise TierError(f"A tier line is a model, then an effort level if any: {text!r}.")
    return words[0], (words[1] if len(words) == 2 else None)


def parse_role(text: str, providers) -> tuple[str | None, str]:
    """'normal' -> (None, 'normal'): the default provider; 'grok hard' -> ('grok', 'hard')."""
    words = str(text).lower().split()
    if len(words) == 1:
        provider, tier = None, words[0]
    elif len(words) == 2:
        provider, tier = words
    else:
        raise TierError(f"A role is a tier, or a provider then a tier: {text!r}.")
    if provider is not None and provider not in providers:
        raise TierError(f"There is no provider called {provider!r}.")
    if tier not in TIERS + (DEFAULT,):
        raise TierError(f"A tier is light, normal, hard, premium or default, not {tier!r}.")
    return provider, tier


def load(data: dict) -> dict:
    """config.toml's [tiers] and [roles] over the defaults. Raises TierError on a line it cannot use."""
    tables = {p: dict(t) for p, t in TABLES.items()}
    section = data.get("tiers", {}) or {}
    provider = str(section.get("provider", "claude")).lower()
    for p, lines in section.items():
        if p == "provider":
            continue
        if not isinstance(lines, dict):
            raise TierError(f"[tiers.{p}] should list tiers, one per line.")
        table = tables.setdefault(p, {})
        for tier, line in lines.items():
            if tier not in TIERS:
                raise TierError(f"[tiers.{p}] has {tier!r}; the tiers are light, normal, hard and premium.")
            table[tier] = parse_line(line)
    if provider not in tables:
        raise TierError(f"The default provider {provider!r} has no tier table.")
    roles = dict(ROLES)
    for role, text in (data.get("roles", {}) or {}).items():
        if role not in ROLES:
            raise TierError(f"There is no role called {role!r}; the roles are {', '.join(ROLES)}.")
        parse_role(text, tables)
        roles[role] = str(text).lower()
    return {"provider": provider, "tables": tables, "roles": roles}


def resolve(cfg: dict, provider: str, tier: str | None) -> tuple[str | None, str | None]:
    """The model and effort a tier means for a provider; (None, None) for default or no tier."""
    if not tier or tier == DEFAULT:
        return None, None
    if tier not in TIERS:
        raise TierError(f"A tier is light, normal, hard, premium or default, not {tier!r}.")
    line = cfg["tables"].get(provider, {}).get(tier)
    if line is None:
        raise TierError(f"There is no {tier} tier for {provider}.")
    return line


def for_role(cfg: dict, role: str) -> tuple[str, str]:
    """(provider, tier) for a role: its own provider, else the default one."""
    provider, tier = parse_role(cfg["roles"].get(role, DEFAULT), cfg["tables"])
    return provider or cfg["provider"], tier


def describe(cfg: dict) -> dict:
    """What the page and `nd tiers` show."""
    return {"provider": cfg["provider"],
            "tables": {p: {t: " ".join(x for x in line if x) for t, line in table.items()}
                       for p, table in cfg["tables"].items()},
            "roles": [{"role": r, "words": ROLE_WORDS[r], "provider": for_role(cfg, r)[0], "tier": for_role(cfg, r)[1]}
                      for r in ROLES]}


# ---- what a session was started with ---------------------------------------------------------------------------

def record(db, sid: str, tier: str | None, model: str | None, effort: str | None) -> None:
    """Kept so a resume or a restore starts the session with the same model and effort. Nothing to keep is no row."""
    with db as conn:
        if tier or model or effort:
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)",
                         (f"tier_{sid}", json.dumps({"tier": tier, "model": model, "effort": effort})))
        else:
            conn.execute("DELETE FROM kv WHERE key=?", (f"tier_{sid}",))


def of(db, sid: str) -> dict | None:
    rows = db.query("SELECT value FROM kv WHERE key=?", (f"tier_{sid}",))
    if not rows:
        return None
    try:
        d = json.loads(rows[0]["value"])
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def resume_opts(db, sid: str) -> dict:
    """The model and effort flags a resume or a restore passes on: the ones the session was started with."""
    d = of(db, sid) or {}
    return {k: d[k] for k in ("model", "effort") if d.get(k)}



def role_model(role: str, provider: str = "claude") -> str | None:
    """The model a role's tier names for a provider, read from config.toml now; None when the role is on default, on
    another provider, or the file has a line Nightdesk cannot use (the caller keeps its own choice)."""
    from . import config, paths
    s = config.load(paths.config_dir())
    if s.tiers_error:
        return None
    p, tier = for_role(s.tiers, role)
    return resolve(s.tiers, provider, tier)[0] if p == provider else None


# ---- switching a live chat's tier (phase C) ---------------------------------------------------------------------
# Claude Code's own /model and /effort would also save the choice as the owner's default for every new session, so
# Nightdesk never types them. A switch records the new tier and moves the session as an update does: ended and
# resumed on the same conversation with the new flags, once it is idle and nothing would be cut off (updates.why_not).
# Until then it is pending (kv `tier_pending_<sid>`), and the clock moves it after its current turn.

def switch(db, data, tmux, adapter, settings, sid: str, tier: str, now: float) -> dict:
    """The owner picks a tier for a session. Returns {"tier", "applied": "now" | "after this turn" | "next start",
    "why"}."""
    rows = db.query("SELECT status FROM sessions WHERE session_id=?", (sid,))
    if not rows:
        raise TierError("There is no such session.")
    model, effort = resolve(settings.tiers, adapter.name, tier)
    listed = {m["id"] for m in adapter.models()}
    if model and listed and model not in listed and not (adapter.name == "claude" and model in CLAUDE_ALIASES):
        raise TierError(f"The {tier} tier names {model!r}, which this agent does not list.")
    if effort and adapter.efforts() and effort not in adapter.efforts():
        raise TierError(f"The {tier} tier names the effort {effort!r}, which this agent does not list.")
    if effort and not adapter.efforts():
        effort = None
    record(db, sid, None if tier == DEFAULT else tier, model, effort)
    if rows[0]["status"] not in ("live", "starting"):
        _pending(db, sid, False)
        return {"tier": tier, "applied": "next start", "why": None}
    _pending(db, sid, True)
    why = _move_if_safe(db, data, tmux, adapter, settings, sid, now)
    if why == "not running inside Nightdesk":   # nothing Nightdesk can end and resume: it takes the tier when it does
        _pending(db, sid, False)
        return {"tier": tier, "applied": "next start", "why": why}
    return {"tier": tier, "applied": "now" if why is None else "after this turn", "why": why}


def _pending(db, sid: str, on: bool) -> None:
    with db as conn:
        if on:
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, '1')", (f"tier_pending_{sid}",))
        else:
            conn.execute("DELETE FROM kv WHERE key=?", (f"tier_pending_{sid}",))


def _move_if_safe(db, data, tmux, adapter, settings, sid: str, now: float) -> str | None:
    """Move it now if nothing would be cut off; otherwise say why it waits."""
    from . import control, updates
    why = updates.why_not(db, tmux, adapter, sid, now, idle_for=0)
    if why is None:
        control.end(db, data, tmux, adapter, sid)
        control.resume(db, data, tmux, adapter, settings, sid)
        control.log_action(data, f"tier: session={sid} moved to its new tier")
        _pending(db, sid, False)
    return why


def apply_pending(db, data, tmux, adapters: dict, settings, now: float) -> list[str]:
    """Clock: each session waiting for its new tier is moved once its turn is over. One that has stopped starts on
    the new tier at its next start anyway, so its wait is dropped."""
    did = []
    for r in db.query("SELECT substr(k.key, 14) AS sid, s.status, s.agent FROM kv k JOIN sessions s"
                      " ON s.session_id = substr(k.key, 14) WHERE k.key LIKE 'tier_pending_%'"):
        if r["status"] not in ("live", "starting"):
            _pending(db, r["sid"], False)
            continue
        adapter = adapters.get(r["agent"])
        if adapter is None:
            continue
        if _move_if_safe(db, data, tmux, adapter, settings, r["sid"], now) is None:
            did.append(r["sid"][:8])
    with db as conn:                    # a wait whose session row is gone
        conn.execute("DELETE FROM kv WHERE key LIKE 'tier_pending_%' AND substr(key, 14) NOT IN"
                     " (SELECT session_id FROM sessions)")
    return did
