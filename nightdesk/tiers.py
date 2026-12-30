"""Model tiers and roles (#187, owner item 647).

A tier is a plain word (light, normal, hard, premium) that each provider maps to a model and an effort level, one line
each in config.toml. A role (the chief, project sessions, workers, night tasks, quick chat and the morning brief, the
two reviewers) names a tier, which each agent reads from its own table. "default" adds no flag: the agent's own choice,
as before tiers existed. The second reviewer is Grok until the review settings are built (#187 phase D), which will let
it name a provider.

    [tiers]
    provider = "claude"             # the agent New session starts with
    [tiers.claude]
    normal = "sonnet medium"        # a model, then an effort level (optional)
    [roles]
    night = "normal"

A model or effort the owner named outright always wins over a role's tier; with a tier named outright, a model or
effort named beside it replaces only that half. A session's tier, model and effort are recorded when it starts (kv
`tier_<sid>`), so a resume or a restore starts it with the same ones, and the page shows the tier on its card.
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
    "night": "normal",                  # night tasks, unless the task names its own model or effort
    "quick": "light",                   # quick chat
    "news": "light",                    # the morning brief, unless its model was picked in Admin
    "review1": DEFAULT,                 # the first reviewer (Claude Code's /code-review)
    "review2": DEFAULT,                 # the second reviewer, over 400 changed lines: Grok, for now
}
ROLE_WORDS = {"chief": "the chief", "project": "project sessions", "worker": "workers", "night": "night tasks",
              "quick": "quick chat", "news": "the morning brief", "review1": "the first reviewer",
              "review2": "the second reviewer"}
PROVIDER_ROLES: tuple[str, ...] = ()   # roles that name which agent does them: none until the review settings (D)
SECOND_REVIEWER = "grok"                # fixed until then (checks.py, reviewq.py)

# Claude Code's own model aliases: accepted by `--model` though its catalogue lists full ids only.
CLAUDE_ALIASES = ("haiku", "sonnet", "opus", "fable")


class TierError(ValueError):
    """A tier, role or table line that cannot be used, said in words for the owner."""


def parse_line(text) -> tuple[str, str | None]:
    """'sonnet medium' -> ('sonnet', 'medium'); 'haiku' -> ('haiku', None)."""
    if not isinstance(text, str):
        raise TierError(f"A tier line is text, a model then an effort level if any: {text!r}.")
    words = text.split()
    if not 1 <= len(words) <= 2:
        raise TierError(f"A tier line is a model, then an effort level if any: {text!r}.")
    return words[0], (words[1] if len(words) == 2 else None)


def parse_role(role: str, text, providers) -> tuple[str | None, str]:
    """'normal' -> (None, 'normal'); for the second reviewer, 'grok hard' -> ('grok', 'hard')."""
    if not isinstance(text, str):
        raise TierError(f"[roles] {role} is text, a tier: {text!r}.")
    words = text.lower().split()
    if len(words) == 1:
        provider, tier = None, words[0]
    elif len(words) == 2 and role in PROVIDER_ROLES:
        provider, tier = words
    elif len(words) == 2:
        raise TierError(f"[roles] {role} names a tier only ({text!r}): it runs on whichever agent does that work, "
                        "with that agent's tier. The second reviewer is Grok until the review settings are built.")
    else:
        raise TierError(f"[roles] {role} is a tier, not {text!r}.")
    if provider is not None and provider not in providers:
        raise TierError(f"There is no provider called {provider!r}.")
    if tier not in TIERS + (DEFAULT,):
        raise TierError(f"A tier is light, normal, hard, premium or default, not {tier!r}.")
    return provider, tier


def load(data: dict) -> dict:
    """config.toml's [tiers] and [roles] over the defaults. Raises TierError on anything it cannot use."""
    tables = {p: dict(t) for p, t in TABLES.items()}
    section = data.get("tiers", {})
    if not isinstance(section, dict):
        raise TierError("[tiers] should be a section: provider, then one [tiers.<provider>] table each.")
    provider = section.get("provider", "claude")
    if not isinstance(provider, str):
        raise TierError(f"[tiers] provider is the name of an agent, not {provider!r}.")
    provider = provider.lower()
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
    given = data.get("roles", {})
    if not isinstance(given, dict):
        raise TierError("[roles] should be a section: one role per line.")
    for role, text in given.items():
        if role not in ROLES:
            raise TierError(f"There is no role called {role!r}; the roles are {', '.join(ROLES)}.")
        parse_role(role, text, tables)
        roles[role] = text.lower()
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


def role_tier(cfg: dict, role: str) -> str:
    return parse_role(role, cfg["roles"].get(role, DEFAULT), cfg["tables"])[1]


def review_provider(cfg: dict) -> str:
    """Which agent the second reviewer is: Grok, until the review settings are built (#187 phase D)."""
    return SECOND_REVIEWER


def launch_opts(cfg: dict, agent: str, *, tier: str | None, model: str | None, effort: str | None,
                role: str | None) -> tuple[str | None, str | None, str | None]:
    """(tier to record, model, effort) for a start. The owner's own words win: a model or effort named with no tier
    is used as is and a role adds nothing; with a tier named, either one replaces only its half. With nothing named,
    the role's tier. A model and effort that are exactly a tier's line are recorded as that tier."""
    if tier and tier != DEFAULT:
        t_model, t_effort = resolve(cfg, agent, tier)
        return tier, model or t_model, effort or t_effort
    if model or effort:
        same = [t for t, line in cfg["tables"].get(agent, {}).items() if line == (model, effort)]
        return (same[0] if same else None), model, effort
    if tier == DEFAULT:
        return None, None, None
    if role:
        r = role_tier(cfg, role)
        if r != DEFAULT:
            m, e = resolve(cfg, agent, r)
            return r, m, e
    return None, None, None


def describe(cfg: dict) -> dict:
    """What the page and `nd tiers` show."""
    return {"provider": cfg["provider"],
            "tables": {p: {t: " ".join(x for x in line if x) for t, line in table.items()}
                       for p, table in cfg["tables"].items()},
            "roles": [{"role": r, "words": ROLE_WORDS[r], "tier": role_tier(cfg, r),
                       "provider": review_provider(cfg) if r == "review2" else None} for r in ROLES]}


def role_opts(role: str, provider: str = "claude") -> tuple[str | None, str | None]:
    """The model and effort a role's tier names for a provider, read from config.toml now. (None, None) when the role
    is on default or the file cannot be read or used: the caller keeps its own choice, and nothing is raised."""
    cfg = current()
    try:
        return resolve(cfg, provider, role_tier(cfg, role)) if cfg else (None, None)
    except TierError:
        return None, None


# ---- what a session was started with ---------------------------------------------------------------------------

def record(db, sid: str, tier: str | None, model: str | None, effort: str | None, dropped: str | None = None) -> None:
    """Kept so a resume or a restore starts the session with the same model and effort. Nothing to keep is no row.
    `seen`: the full model id the transcript shows, now or (for a new session) from its first turn (importer.py); a
    different one later means the owner changed it in the session (/model), and that one is kept instead.
    `dropped`: what was left out and why, for the card (a role's effort Claude Code's levels could not confirm)."""
    with db as conn:
        if tier or model or effort or dropped:
            seen = conn.execute("SELECT model FROM sessions WHERE session_id=?", (sid,)).fetchone()
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)",
                         (f"tier_{sid}", json.dumps({"tier": tier, "model": model, "effort": effort,
                                                     "seen": seen[0] if seen else None, "dropped": dropped})))
        else:
            conn.execute("DELETE FROM kv WHERE key=?", (f"tier_{sid}",))


def saw(conn, sid: str, model: str) -> None:
    """The importer read a turn's model: a tier record learns the first full model id the session ran on, so a resume
    can tell a model the owner picked later with /model from the one it started with (resume_opts)."""
    if model and not str(model).startswith("<"):
        conn.execute("UPDATE kv SET value=json_set(value, '$.seen', ?) WHERE key=? AND json_valid(value)"
                     " AND json_extract(value, '$.seen') IS NULL", (model, f"tier_{sid}"))


def of(db, sid: str) -> dict | None:
    rows = db.query("SELECT value FROM kv WHERE key=?", (f"tier_{sid}",))
    if not rows:
        return None
    try:
        d = json.loads(rows[0]["value"])
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def resume_opts(db, sid: str, cfg: dict | None = None, agent: str = "claude") -> dict:
    """The model and effort flags a resume or a restore passes on: the ones the session was started with, except a
    model the transcript shows was picked in the session since (/model). A chief desk with no record gets the chief
    role's tier, so `[roles] chief` reaches a desk made before tiers."""
    d = of(db, sid)
    if d is None:
        if cfg is None or not db.query("SELECT 1 FROM standing st JOIN sessions s ON s.agent_session_id ="
                                       " st.agent_session_id WHERE s.session_id=? AND st.role='chief'", (sid,)):
            return {}
        try:
            t = role_tier(cfg, "chief")
            m, e = resolve(cfg, agent, t)
        except TierError:
            return {}
        if m or e:                          # recorded once, so a model picked later with /model survives
            record(db, sid, t, m, e)
        return {k: v for k, v in (("model", m), ("effort", e)) if v}
    out = {k: d[k] for k in ("model", "effort") if d.get(k)}
    now = db.query("SELECT model FROM sessions WHERE session_id=?", (sid,))
    now = now[0]["model"] if now else None
    if now and not str(now).startswith("<") and d.get("seen") and now != d["seen"]:
        out["model"] = now                  # changed in the session since its first turn (/model): the owner's choice
    return out


def current() -> dict | None:
    """config.toml's tiers now, for code that has no Settings at hand; None when it cannot be read or used."""
    try:
        from . import config, paths
        s = config.load(paths.config_dir())
        return None if s.tiers_error else s.tiers
    except (Exception, SystemExit):         # config.load exits on a host it refuses: never here
        return None
