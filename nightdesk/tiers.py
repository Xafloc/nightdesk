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
`tier_<sid>`) and shown on its card. A tier applies at a start only: a resume keeps what the conversation was on.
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
    "chief": DEFAULT,                   # when a chief desk is first made; a desk is only ever resumed after that
    "project": DEFAULT,                 # `nd launch` from a terminal with nothing named (New session's Default: no flag)
    "worker": DEFAULT,                  # one another session starts (nd launch from a session, a handoff)
    "night": "normal",                  # night tasks, unless the task names its own model or effort
    "quick": "light",                   # quick chat
    "news": "light",                    # the morning brief, unless its model was picked in Admin
    "review1": DEFAULT,                 # the first reviewer (Claude Code's /code-review)
    "review2": DEFAULT,                 # the second reviewer, over 400 changed lines: Grok, for now
}
ROLE_WORDS = {"chief": "the chief (when its desk is made)", "project": "nd launch from a terminal", "worker": "workers", "night": "night tasks",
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
        table = tables.setdefault(p.lower(), {})     # an agent's name, as the provider is: [tiers.Claude] is claude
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


_IN_FORCE: dict | None = None             # the tiers the server loaded at start (use), so every path agrees


def use(cfg: dict) -> None:
    """The server's own copy: quick chat and the brief read this, as launches do, not config.toml as edited since.
    Nightdesk reads [tiers] and [roles] when it starts; a change needs a restart."""
    global _IN_FORCE
    _IN_FORCE = cfg


def in_force() -> dict:
    """The server's copy when there is one; otherwise config.toml now (defaults when a line cannot be used)."""
    if _IN_FORCE is not None:
        return _IN_FORCE
    try:
        from . import config, paths
        return config.load(paths.config_dir()).tiers
    except (Exception, SystemExit):         # config.load exits on a host it refuses: never here
        return load({})


def role_opts(role: str, provider: str = "claude", adapter=None) -> tuple[str | None, str | None]:
    """The model and effort a role's tier names for a provider, in force now. (None, None) on default. With
    `adapter`, a model or effort it does not list is left out (quick chat and the brief keep their own model then):
    never passed to `claude -p` unchecked. Nothing is raised."""
    cfg = in_force()
    try:
        model, effort = resolve(cfg, provider, role_tier(cfg, role))
    except TierError:
        return None, None
    if adapter is not None and (model or effort):
        listed, levels = _lists(adapter, effort)
        if model and not listed and model not in CLAUDE_ALIASES:
            return None, None                # nothing to check it against: only Claude Code's own aliases pass
        if effort and not levels:
            effort = None
        bad = problems_of(adapter, model, effort, (listed, levels))
        if any(b.startswith("model") for b in bad):
            return None, None
        if bad:
            effort = None
    return model, effort


def _lists(adapter, effort) -> tuple[set, list]:
    """Claude Code's models and (when an effort needs checking) its levels, each read once; empty when unreadable."""
    try:
        listed = {m["id"] for m in adapter.models()} if hasattr(adapter, "models") else set()
        levels = adapter.efforts() if effort and hasattr(adapter, "efforts") else []
    except Exception:
        listed, levels = set(), []
    return listed, levels


def problems_of(adapter, model: str | None, effort: str | None, lists: tuple | None = None) -> list[str]:
    """What Claude Code would refuse in one tier line: words, not raised. `lists`: models and levels read already."""
    out = []
    if getattr(adapter, "name", "claude") != "claude":
        return out
    listed, levels = lists if lists is not None else _lists(adapter, effort)
    if model and listed and model not in listed and model not in CLAUDE_ALIASES:
        out.append(f"model {model!r} is not one Claude Code lists")
    if effort and levels and effort not in levels:
        out.append(f"effort {effort!r} is not one of Claude Code's levels ({', '.join(levels)})")
    return out


def problems(cfg: dict, adapter) -> list[str]:
    """Each Claude tier line Claude Code would refuse, in words, for `nd tiers` and New session."""
    out = []
    lists = _lists(adapter, True)           # read once for every line
    for tier, (model, effort) in cfg["tables"].get(adapter.name, {}).items():
        for p in problems_of(adapter, model, effort, lists):
            out.append(f"[tiers.{adapter.name}] {tier}: {p}.")
    return out


# ---- what a session was started with ---------------------------------------------------------------------------
# A tier applies when a session starts (and, phase C, on an explicit switch). Claude Code keeps the model a
# conversation was saved on across --resume, and a /model or /effort change inside it is Claude Code's own, so a
# resume, a restore or a /clear passes no model or effort flag. Grok keeps no saved model: each turn is a headless
# run with the runner's --model, so a Grok resume passes the recorded model again.

def record(db, sid: str, tier: str | None, model: str | None, effort: str | None, dropped: str | None = None) -> None:
    """What the session was started (or switched) on, for its card; and, for Grok, the model its resume passes.
    Nothing to keep is no row. `dropped`: what was left out and why (a role's effort Claude Code could not confirm)."""
    with db as conn:
        if tier or model or effort or dropped:
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)",
                         (f"tier_{sid}", json.dumps({"tier": tier, "model": model, "effort": effort,
                                                     "dropped": dropped})))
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


def resume_opts(db, sid: str, agent: str = "claude") -> dict:
    """The flags a resume or a restore passes: none for Claude Code (it keeps the saved model, and the owner's own
    /model or /effort); the recorded model for Grok, which keeps none."""
    if agent == "claude":
        return {}
    d = of(db, sid) or {}
    return {"model": d["model"]} if d.get("model") else {}
