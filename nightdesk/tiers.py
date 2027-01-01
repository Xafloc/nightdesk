"""Model tiers and roles (#187, owner item 647).

A tier is a plain word (light, normal, hard, premium) that each provider maps to a model and an effort level, one line
each in config.toml. A role (the chief's and support desks, project sessions, workers, night tasks, quick chat and the
morning brief, Claude Code's /code-review and the other review) names a tier, which each agent reads from its own
table, or a model of its own (`agent:model effort`). "default" adds no flag: the agent's own choice, as before tiers
existed. review2 may still name a provider, read so old configs load; since rule 9 (owner item 765) who reviews is
`checks.reviewers`, per project, and that provider picks no one.

    [tiers]
    provider = "claude"             # the agent New session starts with
    [tiers.claude]
    normal = "sonnet medium"        # a model, then an effort level (optional)
    [roles]
    night = "normal"

A model or effort the owner named outright always wins over a role's tier; with a tier named outright, a model or
effort named beside it replaces only that half. A session's tier, model and effort are recorded when it starts (kv
`tier_<sid>`) and shown on its card. A tier applies at a start, and once more when the owner switches it from the
page; any other resume keeps what the conversation was on.
"""
from __future__ import annotations

import json
import re
import os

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
    "chief": DEFAULT,                   # the chief's desk: when it is made, and moved to a new choice saved in Admin
    "support": DEFAULT,                 # the support desk, the same way
    "project": DEFAULT,                 # sessions the owner starts with nothing picked: New session on Auto, Queue,
                                        # Timer, `nd launch` (Default, picked, adds no flag)
    "worker": DEFAULT,                  # one another session starts (nd launch from a session, a handoff)
    "night": "normal",                  # night tasks, unless the task names its own model or effort
    "quick": "light",                   # quick chat
    "news": "light",                    # the morning brief, unless its model was picked in Admin
    "review1": DEFAULT,                 # a review by Claude Code's /code-review (the Reviewer desk)
    "review2": DEFAULT,                 # a review by Grok, or Claude Code's plain second review (rule 9: who reviews
                                        # is checks.reviewers; a provider named here is no longer used)
}
ROLE_WORDS = {"chief": "the chief's desk", "support": "the support desk",
              "project": "sessions you start (New session on Auto, Queue, Timer, nd launch)", "worker": "workers", "night": "night tasks",
              "quick": "quick chat", "news": "the morning brief", "review1": "a review by Claude Code (/code-review)",
              "review2": "a review by Grok, or Claude Code's second review"}
DESK_ROLES = ("chief", "support")       # standing desks: a changed choice moves the running desk (move_desks)
PROVIDER_ROLES: tuple[str, ...] = ("review2",)   # the only role that names which agent does it (#187 phase D)
SECOND_REVIEWER = "grok"                # the second reviewer when review2 names no provider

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


def parse_custom(text, providers=None) -> tuple[str, str, str | None] | None:
    """A model of the owner's own instead of a tier: 'claude:sonnet high' -> ('claude', 'sonnet', 'high'),
    'grok:grok-4.7' -> ('grok', 'grok-4.7', None). None when the text is not one (a tier, or default)."""
    words = text.split() if isinstance(text, str) else []
    if not words or ":" not in words[0]:
        return None
    provider, _, model = words[0].partition(":")
    provider = provider.lower()
    if not provider or not model or len(words) > 2:
        raise TierError(f"A model of your own is written agent:model, then an effort level if any: {text!r}.")
    if providers is not None and provider not in providers:
        raise TierError(f"There is no provider called {provider!r}.")
    return provider, model, (words[1].lower() if len(words) == 2 else None)


def custom_text(provider: str, model: str, effort: str | None = None) -> str:
    return f"{provider}:{model}" + (f" {effort}" if effort else "")


def is_tier(choice) -> bool:
    """A tier or default, as opposed to a model of the owner's own (parse_custom)."""
    return choice in TIERS + (DEFAULT,)


def fits(choice: str | None, agent: str) -> bool:
    """Whether a choice can apply to this agent: any tier does (each agent has its table); a model only its own."""
    c = parse_custom(choice) if choice else None
    return c is None or c[0] == agent


def parse_role(role: str, text, providers) -> tuple[str | None, str]:
    """'normal' -> (None, 'normal'); for the second reviewer, 'grok hard' -> ('grok', 'hard'). A model of the owner's
    own, 'claude:opus high', is (provider, the choice as written): any role may name one."""
    if not isinstance(text, str):
        raise TierError(f"[roles] {role} is text, a tier: {text!r}.")
    custom = parse_custom(text, providers)
    if custom:
        return custom[0], custom_text(*custom)
    words = text.lower().split()
    if len(words) == 1:
        provider, tier = None, words[0]
    elif len(words) == 2 and role in PROVIDER_ROLES:
        provider, tier = words
    elif len(words) == 2:
        raise TierError(f"[roles] {role} names a tier only ({text!r}): it runs on whichever agent does that work, "
                        "with that agent's tier. Only review2 also names a provider (the second reviewer).")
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
        _, choice = parse_role(role, text, tables)
        roles[role] = choice if parse_custom(text) else text.lower()
    reviews = data.get("reviews", {})
    if not isinstance(reviews, dict):
        raise TierError("[reviews] should be a section: other_than_author = true or false.")
    other = reviews.get("other_than_author", False)
    if not isinstance(other, bool):
        raise TierError(f"[reviews] other_than_author is true or false, not {other!r}.")
    return {"provider": provider, "tables": tables, "roles": roles, "other_than_author": other}


def resolve(cfg: dict, provider: str, tier: str | None) -> tuple[str | None, str | None]:
    """The model and effort a tier means for a provider; (None, None) for default or no tier."""
    if not tier or tier == DEFAULT:
        return None, None
    custom = parse_custom(tier, cfg["tables"])
    if custom:                          # a model of the owner's own: only for its own agent (fits)
        return (custom[1], custom[2]) if custom[0] == provider else (None, None)
    if tier not in TIERS:
        raise TierError(f"A tier is light, normal, hard, premium or default, not {tier!r}.")
    line = cfg["tables"].get(provider, {}).get(tier)
    if line is None:
        raise TierError(f"There is no {tier} tier for {provider}.")
    return line


def role_tier(cfg: dict, role: str) -> str:
    return parse_role(role, cfg["roles"].get(role, DEFAULT), cfg["tables"])[1]


def review_provider(cfg: dict) -> str:
    """The agent review2 names (its provider, or its own model's agent), else Grok. Shown in Admin only: since rule 9
    (owner item 765) who reviews is checks.reviewers, per project, and this no longer picks a reviewer."""
    return parse_role("review2", cfg["roles"].get("review2", ROLES["review2"]), cfg["tables"])[0] or SECOND_REVIEWER


def launch_opts(cfg: dict, agent: str, *, tier: str | None, model: str | None, effort: str | None,
                role: str | None, project: str | None = None) -> tuple[str | None, str | None, str | None]:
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
        # the project's own tier, set on its card, comes before the role's (for its sessions, workers, night tasks)
        # (a model of the project's own, for another agent than this one, leaves this one on its role's)
        r = project if project and role in PROJECT_ROLES and fits(project, agent) else role_tier(cfg, role)
        if r != DEFAULT and fits(r, agent):     # a role's own model for another agent: no flag for this one
            m, e = resolve(cfg, agent, r)
            return (r if is_tier(r) else None), m, e
    return None, None, None


def describe(cfg: dict) -> dict:
    """What the page and `nd tiers` show."""
    return {"provider": cfg["provider"], "other_than_author": cfg.get("other_than_author", False),
            "tables": {p: {t: " ".join(x for x in line if x) for t, line in table.items()}
                       for p, table in cfg["tables"].items()},
            "roles": [{"role": r, "words": ROLE_WORDS[r], "tier": role_tier(cfg, r), "custom": custom_of(role_tier(cfg, r)),
                       "provider": review_provider(cfg) if r == "review2" else None} for r in ROLES]}


def custom_of(choice) -> dict | None:
    """A model of the owner's own, for the page: {"provider", "model", "effort"}; None for a tier."""
    try:
        c = parse_custom(choice)
    except TierError:
        return None
    return {"provider": c[0], "model": c[1], "effort": c[2]} if c else None


def model_efforts(adapter, model: str | None) -> list[str] | None:
    """The efforts one model takes, for an agent that lists them per model (Grok); None when not known."""
    if not model or not hasattr(adapter, "efforts_for"):
        return None
    try:
        return adapter.efforts_for(model)
    except Exception:
        return None


def check_custom(adapters: dict, choice) -> str | None:
    """A model of the owner's own checked against what its agent lists, as a start would: the choice written the one
    way (custom_text), or None for a tier. Raises TierError in words."""
    c = parse_custom(choice, None if adapters is None else adapters)
    if not c:
        return None
    provider, model, effort = c
    adapter = (adapters or {}).get(provider)
    if adapters is not None and adapter is None:
        raise TierError(f"{provider} is not set up here.")
    if adapter is not None:
        bad = problems_of(adapter, model, effort)
        if adapter.name != "claude":
            listed = {m["id"] for m in (adapter.models() or [])}
            if listed and model not in listed:
                bad.append(f"model {model!r} is not one {provider} lists")
            levels = adapter.efforts() or []
            per = adapter.efforts_for(model) if listed and model in listed and hasattr(adapter, "efforts_for") else None
            if effort and not levels:
                bad.append(f"{provider} takes no effort level here")
            elif effort and per is not None and effort not in per:
                bad.append(f"model {model!r} takes no effort {effort!r}" + (f" (it takes {', '.join(per)})" if per else ""))
            elif effort and effort not in levels:
                bad.append(f"effort {effort!r} is not one of {provider}'s levels")
        elif not _lists(adapter, None)[0] and model not in CLAUDE_ALIASES:
            bad.append("Claude Code's model list cannot be read, so only its aliases (" + ", ".join(CLAUDE_ALIASES)
                       + ") can be checked")
        if bad:
            raise TierError("; ".join(bad).capitalize() + ".")
    return custom_text(provider, model, effort)


def _pretty(model: str) -> str:
    """claude-opus-5-6 -> Opus 5.6; anything else as it is."""
    m = re.fullmatch(r"claude-([a-z]+)-(\d+)-(\d+)(?:-\d{8})?", model or "")
    return f"{m.group(1).capitalize()} {m.group(2)}.{m.group(3)}" if m else model


def alias_name(adapter, model: str) -> str:
    """A Claude Code alias (opus, sonnet, haiku, fable) named as the newest of its family among Claude Code's main
    models, by version (claude-opus-5-6 over claude-opus-5-5 over claude-opus-5); a full id made readable."""
    if model in CLAUDE_ALIASES:
        def version(mid):
            m = re.fullmatch(rf"claude-{model}-(\d+)(?:-(\d+))?(?:-\d{{8}})?", mid)
            return (int(m.group(1)), int(m.group(2) or 0)) if m else None
        listed = [(version(m["id"]), m["id"]) for m in (adapter.models() or []) if m.get("main") and version(m["id"])]
        return _pretty(max(listed)[1]) if listed else model.capitalize()
    return _pretty(model)


def default_shown(db, agent: str, adapter, cwd: str | None = None) -> dict:
    """What "Default" (no flag) starts this agent on, for the page: {"label", "title"}. Read from the agent's own
    settings, never guessed: for Claude Code, ANTHROPIC_MODEL, else the folder's own settings when `cwd` is known,
    else the user's settings.json (the title says which); Grok's server-sent default. Anything that cannot be read,
    or that fails, is said as unknown: a page never fails over it."""
    try:
        return _default_shown(agent, adapter, cwd)
    except Exception as e:          # an odd file must never stop New session or Admin from opening
        return {"label": "unknown", "title": f"Its default could not be read ({type(e).__name__})."}


def _default_shown(agent: str, adapter, cwd: str | None) -> dict:
    fn = getattr(adapter, "default_choice", None)
    c = (fn(cwd=cwd) if agent == "claude" else fn()) if fn else {}
    c = c or {}
    model, effort = c.get("model"), c.get("effort")
    if agent == "claude":
        later = "" if cwd else " A project's .claude settings or an env override can change this."
        if c.get("env_model"):          # an env block in settings.json names the model: said, never guessed
            return {"label": "set by env in settings.json",
                    "title": f"An env entry in {c['env_model']} sets the model, so Claude Code's own default is "
                             "whatever it names." + later}
        name = alias_name(adapter, model) if model else None
        where = c.get("source") or "your user setting"
        title = ((f"From {where}: {model!r}" + (f", today {name}" if model in CLAUDE_ALIASES else "") + ". ") if model
                 else "No model is set (your user setting or this project's): your plan's default model. ")
        title += f"Effort: {effort} (settings)." if effort else "Effort: Claude Code's own for that model (it does not say which)."
        return {"label": " ".join(x for x in (name or "plan's model", effort) if x), "title": title + later}
    if not model:
        return {"label": "unknown", "title": "Its default model could not be read."}
    name = c.get("name") or model
    return {"label": " ".join(x for x in (name, effort) if x),
            "title": f"Its own default: {name}" + (f" at {effort} reasoning" if effort else "") + ", as its server sent it."}


def role_defaults(db, adapters: dict) -> dict:
    """Default for each role, as that role really runs with no tier: quick chat and the brief name their own model
    (quick.NO_TIER_MODEL, news.NO_TIER_MODEL), the desks, night tasks and the /code-review are always Claude Code; the
    others (sessions, workers, review2) follow their agent, which the page picks."""
    from . import news, quick
    claude = adapters.get("claude")
    out = {}
    if claude:
        cd = default_shown(db, "claude", claude)
        out.update({"chief": cd, "support": cd, "night": cd, "review1": cd})   # always Claude Code (the night shift too)
        for role, m, why in (("quick", quick.NO_TIER_MODEL, "Quick chat"), ("news", news.NO_TIER_MODEL, "The brief")):
            try:
                n = alias_name(claude, m)
            except Exception:
                n = m
            out[role] = {"label": n, "title": f"{why} runs with no settings of yours, so with no tier it uses {m!r} ({n})."}
    return out


_IN_FORCE: dict | None = None             # the tiers the server loaded at start (use), so every path agrees
_IN_FORCE_ERROR: str | None = None


def use(cfg: dict, error: str | None = None) -> None:
    """The server's own copy: quick chat and the brief read this, as launches do, not config.toml as edited since.
    Nightdesk reads [tiers] and [roles] when it starts; a change needs a restart. `error`: why the defaults are used."""
    global _IN_FORCE, _IN_FORCE_ERROR
    _IN_FORCE, _IN_FORCE_ERROR = cfg, error


def in_force() -> dict:
    """The server's copy when there is one; otherwise config.toml now (defaults when a line cannot be used)."""
    return in_force_with_error()[0]


def in_force_with_error(db=None) -> tuple[dict, str | None]:
    """in_force, and why the defaults are used instead of config.toml, if they are (said where settings are used).
    With `db`, the owner's settings from Admin, Models are laid over it (effective)."""
    if _IN_FORCE is not None:
        base, error = _IN_FORCE, _IN_FORCE_ERROR
    else:
        try:
            from . import config, paths
            s = config.load(paths.config_dir())
            base, error = s.tiers, s.tiers_error
        except (Exception, SystemExit) as e:    # config.load exits on a host it refuses: never here
            base, error = load({}), f"config.toml could not be read ({type(e).__name__}); the default tiers are used."
    if db is None:
        return base, error
    cfg, admin_error = effective(db, base)
    return cfg, " ".join(x for x in (error, admin_error) if x) or None


# ---- the owner's settings from the page (Admin, Models; a project's card) ---------------------------------------
# Laid over config.toml, which gives the starting values: a page change applies at once, with no restart. The page
# is the only writer (server.api_models, server.api_project_tier): a tier spends the owner's plan, so no session sets
# one. Stored in kv `model_settings` in config.toml's own shape ({"tiers": ..., "roles": ..., "reviews": ...}).

SETTINGS_KEY = "model_settings"
PROJECT_ROLES = ("project", "worker", "night")   # who a project's own tier applies to; never the chief or reviewers


def to_raw(cfg: dict) -> dict:
    """A loaded configuration back in config.toml's shape, so the owner's settings can be laid over it."""
    tables = {p: {t: " ".join(x for x in line if x) for t, line in table.items()} for p, table in cfg["tables"].items()}
    return {"tiers": {"provider": cfg["provider"], **tables}, "roles": dict(cfg["roles"]),
            "reviews": {"other_than_author": bool(cfg.get("other_than_author", False))}}


def _merge(base: dict, over: dict) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in base.items()}
    for k, v in (over or {}).items():
        out[k] = _merge(out.get(k, {}), v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def page_settings(db) -> dict:
    import json as _json
    rows = db.query("SELECT value FROM kv WHERE key=?", (SETTINGS_KEY,))
    try:
        d = _json.loads(rows[0]["value"]) if rows else {}
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


def _leaves(over: dict, path: tuple = ()) -> list[tuple[tuple, object]]:
    """Each setting the owner saved, as (path, value): ("tiers", "provider"), ("roles", "night"), ..."""
    out = []
    for k, v in (over or {}).items():
        out.extend(_leaves(v, path + (k,)) if isinstance(v, dict) else [(path + (k,), v)])
    return out


def _tree(leaves) -> dict:
    out: dict = {}
    for path, v in leaves:
        node = out
        for k in path[:-1]:
            node = node.setdefault(k, {})
        node[path[-1]] = v
    return out


def overlay(base: dict, over: dict) -> tuple[dict, list[dict]]:
    """config.toml's tiers (`base`) with the owner's settings laid over, each kept only if it can be used: one that
    cannot (a provider whose table was taken out of config.toml, say) is left out alone, never the rest with it.
    Returns the tiers and the settings left out ({"path", "value", "error"})."""
    raw = to_raw(base)
    try:
        return load(_merge(raw, over)), []
    except TierError:
        pass
    # tables before the provider that names one, the tiers before the roles that use them
    order = lambda lv: (lv[0][0] != "tiers", lv[0][:2] == ("tiers", "provider"))
    kept, bad = [], []
    for leaf in sorted(_leaves(over), key=order):
        try:
            load(_merge(raw, _tree(kept + [leaf])))
            kept.append(leaf)
        except TierError as e:
            bad.append({"path": ".".join(leaf[0]), "value": leaf[1], "error": str(e)})
    return load(_merge(raw, _tree(kept))), bad


def unused_words(bad: list[dict]) -> str | None:
    if not bad:
        return None
    return ("Admin, Models: " + "; ".join(f"{b['path']} = {b['value']!r} is not used ({b['error'].rstrip('.')})"
                                          for b in bad) + ". The rest of your settings are.")


def effective(db, base: dict) -> tuple[dict, str | None]:
    """config.toml's tiers (`base`) with the owner's page settings laid over (overlay). A setting that cannot be used
    is left out on its own and said; it stays saved, so a later config.toml change can make it work again."""
    over = page_settings(db)
    if not over:
        return base, None
    cfg, bad = overlay(base, over)
    return cfg, unused_words(bad)


CONFIG_FIRST = ("config.toml's tier settings cannot be read, so Nightdesk is on its built-in ones: fix config.toml "
                "and restart Nightdesk first. A Save now would leave out what you saved before.")


def save_settings(db, data, over, base: dict | None = None, base_error: str | None = None,
                  adapters: dict | None = None) -> dict:
    """The owner's Models settings from Admin (page only). `over` is in config.toml's shape; {} goes back to it.
    Checked over what it will lie on before it is kept; a setting already saved and already unusable, sent back
    unchanged, is kept as it is (the form keeps it until the owner drops it), never a reason to refuse the rest."""
    from .control import Refused, log_action
    import json as _json
    if not isinstance(over, dict):
        raise Refused("The settings are a table of tiers, roles and reviews.")
    if base_error and over:      # the form saves only what differs from the base: on the built-in one, a saved
        raise Refused(CONFIG_FIRST)   # value equal to a default would be dropped. "Use config.toml's" ({}) still works.
    base = base or load({})
    stale = {(tuple(b["path"].split(".")), _json.dumps(b["value"])) for b in overlay(base, page_settings(db))[1]}
    fresh = [lv for lv in _leaves(over) if (lv[0], _json.dumps(lv[1])) not in stale]
    try:
        load(_merge(to_raw(base), _tree(fresh)))
        saved = dict(_leaves(page_settings(db)))
        for path, value in fresh:           # a role's own model, new or changed: one its agent lists, as a start
            if path[0] == "roles" and saved.get(path) != value:   # would check. One already saved is kept as it
                check_custom(adapters, value)                      # is, never a reason to refuse the rest
    except TierError as e:
        raise Refused(str(e))
    with db as conn:
        if over:
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (SETTINGS_KEY, _json.dumps(over)))
        else:
            conn.execute("DELETE FROM kv WHERE key=?", (SETTINGS_KEY,))
    log_action(data, "models: the owner's settings " + ("saved" if over else "cleared: config.toml's are used"))
    return {"saved": bool(over)}


def tier_owner(db, cwd: str) -> str | None:
    """The project folder whose card sets this folder's tier: its own project (`allow.project_of`), else the nearest
    folder above it with a tier set. A sub-folder that later gets a row of its own (filed, a note, its agents) keeps
    its parent's tier until a tier is set on it. None when no folder on the way up sets one."""
    from . import allow
    p = allow.project_of(db, cwd)
    if not p:
        return None
    rows = {r["cwd"] for r in db.query("SELECT cwd FROM projects WHERE tier IS NOT NULL AND tier <> ''")}
    while True:
        if p in rows:
            return p
        parent = os.path.dirname(p)
        if parent == p:
            return None
        p = parent


def project_tier(db, cwd: str) -> str | None:
    """The tier the owner set on this folder's project card, or the nearest one above it (None: its roles' tiers)."""
    key = tier_owner(db, cwd)
    rows = db.query("SELECT tier FROM projects WHERE cwd=?", (key,)) if key else []
    return rows[0]["tier"] if rows and rows[0]["tier"] else None


def save_project_tier(db, data, cwd: str, tier, adapters: dict | None = None) -> dict:
    """The owner sets a project's tier, or a model of its own (`agent:model effort`, parse_custom), for new sessions
    there (page only). None goes back to the roles' tiers."""
    from . import ledger
    from .control import Refused, log_action
    from . import allow
    if tier is not None and not is_tier(tier):
        given = tier
        try:
            tier = check_custom(adapters, tier)
        except TierError as e:
            raise Refused(str(e))
        if tier is None:
            raise Refused(f"A tier is light, normal, hard, premium or default, or a model of its own, not {given!r}.")
    # set on the project the folder belongs to (its own row, else the nearest above): a folder that is a project of
    # its own gets its own tier and never changes its parent's or its siblings'. A tier-only row for a plain sub-folder
    # would cut it off from its parent's allowed agents and primary agent (allow.project_of stops at the nearest row).
    key = (allow.project_of(db, cwd) or cwd) if cwd else ""
    if not key or not (db.query("SELECT 1 FROM projects WHERE cwd=?", (key,))
                       or db.query("SELECT 1 FROM sessions WHERE cwd=? LIMIT 1", (key,))):
        raise Refused("Nightdesk does not know that project.")
    with db as conn:
        conn.execute("INSERT INTO projects(cwd, tier, created_at) VALUES (?,?,?)"
                     " ON CONFLICT(cwd) DO UPDATE SET tier=excluded.tier", (key, tier, ledger.now_iso()))
    log_action(data, f"project {key!r} tier set to {tier or 'its roles'}")
    return {"cwd": key, "saved": tier, "inherited": key != cwd, **tier_view(db, cwd)}   # the card redraws from it


def tier_view(db, cwd: str) -> dict:
    """What a project card shows about a folder's tier, as launches read it: `tier` in force (None: the roles'),
    `tier_own` set on its project, `tier_project` (the project it is part of, when not itself) and `tier_from` (the
    folder above whose tier it uses, when its project sets none)."""
    from . import allow
    own = allow.project_of(db, cwd)
    owner = tier_owner(db, cwd)
    row = db.query("SELECT tier FROM projects WHERE cwd=?", (own,)) if own else []
    return {"tier": project_tier(db, cwd), "tier_own": (row[0]["tier"] or None) if row else None,
            "tier_project": own if own and own != cwd else None,
            "tier_from": owner if owner and owner != own else None}


def role_opts(role: str, provider: str = "claude", adapter=None, db=None) -> tuple[str | None, str | None]:
    """The model and effort a role's tier names for a provider, in force now (with `db`, the owner's page settings
    too). (None, None) on default. With `adapter`, a model or effort it does not list is left out (quick chat and the
    brief keep their own model then): never passed to `claude -p` unchecked. Nothing is raised."""
    cfg = in_force_with_error(db)[0]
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
    for role, text in cfg["roles"].items():          # a role's own model
        c = custom_of(text)
        if c and c["provider"] == adapter.name:
            for p in problems_of(adapter, c["model"], c["effort"], lists):
                out.append(f"[roles] {role}: {p}.")
    return out


# ---- what a session was started with ---------------------------------------------------------------------------
# A tier applies when a session starts, and on the start after a switch from the page (switch_opts). Claude Code keeps the model a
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
    /model or /effort); the recorded model and effort for Grok, which keeps neither."""
    if agent == "claude":
        return {}
    d = of(db, sid) or {}
    return {k: d[k] for k in ("model", "effort") if d.get(k)}



# ---- switching a live chat's tier (phase C) ---------------------------------------------------------------------
# Claude Code's own /model and /effort would also save the choice as the owner's default for every new session, so
# Nightdesk never types them. A switch records the new tier and moves the session as an update does: ended and
# resumed on the same conversation with the new flags, once nothing would be cut off. Until then it is pending (kv
# `tier_pending_<sid>`), and the clock moves it after its current turn. A move that fails says why on the page
# (kv `tier_failed_<sid>`).

SETTLE = 50                             # seconds idle first: past loops.FINISH_GRACE, so an open loop closes as
                                        # finished before the move, never as "stopped" during it
PER_TICK = 2                            # moves per clock tick, as updates.move_stale


def switch(db, data, tmux, adapter, settings, sid: str, tier: str, now: float, move: bool = True) -> dict:
    """The owner picks a tier for a session. Returns {"tier", "applied": "now" | "after this turn" | "next start" |
    "kept", "why"}. `tier` may be a model of the owner's own (`agent:model effort`), for this session's agent only.
    `move=False` only records it and leaves the move to the clock (apply_pending): nothing is ended here."""
    custom = None if is_tier(tier) else parse_custom(tier)
    if not is_tier(tier) and not custom:
        raise TierError(f"A tier is light, normal, hard, premium or default, not {tier!r}.")
    if custom and custom[0] != adapter.name:
        raise TierError(f"{custom[1]} is a {custom[0]} model, and this session runs on {adapter.name}.")
    what = f"The {tier} tier names" if not custom else "You picked"
    rows = db.query("SELECT status FROM sessions WHERE session_id=?", (sid,))
    if not rows:
        raise TierError("There is no such session.")
    if tier == DEFAULT:
        # no flag: a resumed conversation keeps the model it was on, so moving it now would change nothing. Kept as
        # an explicit record, so a chief desk is not then given its role's tier (resume_opts)
        rec = of(db, sid) or {}
        waiting = bool(db.query("SELECT 1 FROM kv WHERE key=?", (f"tier_pending_{sid}",)))
        # Grok keeps no model itself: the one it runs on, not a cancelled switch's
        keep = None if adapter.name == "claude" else (rec.get("applied") if waiting and "applied" in rec
                                                      else rec.get("model"))
        record(db, sid, DEFAULT, keep, None)
        _pending(db, sid, False)
        _failed(db, sid, None)
        return {"tier": tier, "applied": "kept", "why": "Default adds no flag: it keeps the model it is on, and "
                "only a new session starts on the agent's own default"}
    model, effort = resolve(effective(db, settings.tiers)[0], adapter.name, tier)
    if adapter.name == "claude" or adapter.models():
        listed = {m["id"] for m in adapter.models()}
        if model and model not in listed and not (adapter.name == "claude" and model in CLAUDE_ALIASES):
            raise TierError(f"{what} {model!r}, which this agent does not list.")
    if effort and effort not in adapter.efforts():
        if adapter.name == "claude" or adapter.efforts():
            raise TierError(f"{what} the effort {effort!r}, which this agent does not list.")
        effort = None
    if effort and (per := model_efforts(adapter, model)) is not None and effort not in per:
        raise TierError(f"{what} the effort {effort!r}, which {model} does not take.")
    rec = of(db, sid) or {}
    waiting = bool(db.query("SELECT 1 FROM kv WHERE key=?", (f"tier_pending_{sid}",)))
    applied = rec.get("applied") if waiting and "applied" in rec else rec.get("model")   # what it runs on now
    record(db, sid, None if custom else tier, model, effort)   # a model of its own reads as custom on its card
    with db as conn:                        # kept aside while the switch waits, so Default can go back to it
        conn.execute("UPDATE kv SET value=json_set(value, '$.applied', ?) WHERE key=?", (applied, f"tier_{sid}"))
    _failed(db, sid, None)
    _pending(db, sid, True)                 # its flags go with the next start, whichever it is (switch_opts)
    if rows[0]["status"] not in ("live", "starting"):
        return {"tier": tier, "applied": "next start", "why": None}
    if not move:
        return {"tier": tier, "applied": "after this turn", "why": "the clock moves it"}
    from .control import Refused
    try:
        why = _move_if_safe(db, data, tmux, adapter, settings, sid, now)
    except Refused as e:
        raise TierError(str(e))
    if why == "not running inside Nightdesk":   # nothing Nightdesk can end and resume: its next start takes the tier
        return {"tier": tier, "applied": "next start", "why": why}
    return {"tier": tier, "applied": "now" if why is None else "after this turn", "why": why}


def _pending(db, sid: str, on: bool) -> None:
    with db as conn:
        if on:
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, '1')", (f"tier_pending_{sid}",))
        else:
            conn.execute("DELETE FROM kv WHERE key=?", (f"tier_pending_{sid}",))


def _failed(db, sid: str, why: str | None) -> None:
    with db as conn:
        if why:
            conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (f"tier_failed_{sid}", why))
        else:
            conn.execute("DELETE FROM kv WHERE key=?", (f"tier_failed_{sid}",))


def _why_wait(db, tmux, adapter, sid: str, now: float) -> str | None:
    """updates.why_not with a short settle instead of ten minutes, plus what an owner at the keyboard would lose: a
    draft in the input box, or a turn Claude Code already runs that the database has not seen yet."""
    from . import control, tmuxctl, updates
    try:                                     # outside Nightdesk first: then nothing here can move it, busy or not
        control.prove(db, tmux, adapter, sid)
    except control.Refused:
        return "not running inside Nightdesk"
    s = db.query("SELECT transcript_path FROM sessions WHERE session_id=?", (sid,))
    path = s[0]["transcript_path"] if s else None
    if getattr(adapter, "typed", True) is not False and not (path and os.path.isfile(path)):
        return "it has no saved conversation yet, so it could not be resumed"   # an empty chat, or just after /clear
    why = updates.why_not(db, tmux, adapter, sid, now, idle_for=SETTLE)
    if why or getattr(adapter, "typed", True) is False:
        return why
    asid = db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (sid,))[0][0]
    info = adapter.live().get(asid)
    if info is None or info.activity != "idle":
        return "busy"                       # an unknown status word, or a status file it cannot read, holds too
    _, pane = control.prove(db, tmux, adapter, sid)
    if not tmuxctl.input_is_empty(tmux.capture_styled(pane.pane_id, 20)):
        return "something is typed in its input box"
    return None


def _claim(db, sid: str) -> bool:
    """Take the pending mark: only the one who deletes it moves the chat (the page and the clock run apart)."""
    with db as conn:
        return conn.execute("DELETE FROM kv WHERE key=?", (f"tier_pending_{sid}",)).rowcount > 0


def _move_if_safe(db, data, tmux, adapter, settings, sid: str, now: float) -> str | None:
    """Move it now if nothing would be cut off and it can be resumed; otherwise say why it waits. Raises Refused
    when it cannot be resumed (asked before it is ended), or when ending or resuming it then failed."""
    from . import claude_token, control, procs
    why = _why_wait(db, tmux, adapter, sid, now)
    if why is not None:
        return why
    s = db.query("SELECT * FROM sessions WHERE session_id=?", (sid,))[0]
    control.resume_blockers(db, adapter, s)          # before it is ended: never a chat left stopped by a switch
    _, pane = control.prove(db, tmux, adapter, sid)
    token = adapter.name == "claude" and procs.env_has(pane.pid, claude_token.VAR) is True   # keep the token
    from . import mail
    with mail._DELIVERING:               # no mail is typed between the last check and the end: it would be cut off
        why = _why_wait(db, tmux, adapter, sid, now)
        if why is not None:
            return why
        if not _claim(db, sid):
            return "it is already being moved"
        try:
            control.end(db, data, tmux, adapter, sid)
        except Exception as e:           # end may have stopped it before refusing (or tmux timed out): say so
            why = (f"Ending it for its new tier did not finish: {e} If it has stopped, resume it from its card; it "
                   "starts on the new tier.")
            _pending(db, sid, True)      # so that resume takes the new tier
            _failed(db, sid, why)
            raise control.Refused(why)
    _pending(db, sid, True)              # resume reads the newest switch itself: one picked during the end wins
    try:
        control.resume(db, data, tmux, adapter, settings, sid, with_token=token)
    except Exception as e:
        why = f"It was ended for its new tier but did not start again: {e} Resume it from its card."
        _pending(db, sid, True)
        _failed(db, sid, why)
        raise control.Refused(why)
    control.log_action(data, f"tier: session={sid} moved to its new tier")
    return None


def switch_opts(db, sid: str) -> dict:
    """The flags of a switch still waiting for this session's next start: whichever start comes first (the switch's
    own move, the owner's Resume, a restore) passes them once, and `started` then clears the wait."""
    if not db.query("SELECT 1 FROM kv WHERE key=?", (f"tier_pending_{sid}",)):
        return {}
    d = of(db, sid) or {}
    return {k: d[k] for k in ("model", "effort") if d.get(k)}


def started(db, sid: str, used: dict) -> None:
    """A resume or a restore started with `used`, the switch_opts it read: that switch is done and an old failure
    note goes. A switch picked while it was starting (other flags now) keeps waiting for the next start."""
    if switch_opts(db, sid) != used:
        return
    with db as conn:
        conn.execute("DELETE FROM kv WHERE key IN (?, ?)", (f"tier_pending_{sid}", f"tier_failed_{sid}"))


def apply_pending(db, data, tmux, adapters: dict, settings, now: float, limit: int = PER_TICK) -> list[str]:
    """Clock: each running session waiting for its new tier is moved once its turn is over, `limit` a tick. One that
    has stopped keeps its wait: its next start takes the new tier. A move that is refused is said on the page; the
    others go on."""
    did = []
    for r in db.query("SELECT substr(k.key, 14) AS sid, s.status, s.agent FROM kv k JOIN sessions s"
                      " ON s.session_id = substr(k.key, 14) WHERE k.key LIKE 'tier_pending_%'"
                      " AND NOT EXISTS (SELECT 1 FROM kv f WHERE f.key = 'tier_failed_' || s.session_id)"):   # said: no retry
        if len(did) >= limit:
            break
        if r["status"] not in ("live", "starting"):
            continue                    # stopped: its next start takes the new tier (switch_opts)
        adapter = adapters.get(r["agent"])
        if adapter is None:
            continue
        try:
            if _move_if_safe(db, data, tmux, adapter, settings, r["sid"], now) is None:
                did.append(r["sid"][:8])
        except Exception as e:              # the wait stays for its next start; the note stops the retries
            text = str(e)
            _failed(db, r["sid"], text if text.startswith(("It was ended", "Ending it")) else
                    f"Its new tier was not applied: {text} It starts on the new tier when it is next resumed.")
            did.append(r["sid"][:8] + " failed")
    with db as conn:                    # a wait whose session row is gone
        conn.execute("DELETE FROM kv WHERE key LIKE 'tier_pending_%' AND substr(key, 14) NOT IN"
                     " (SELECT session_id FROM sessions)")
    return did


def on_role(rec: dict | None, prev: str) -> bool:
    """Whether a desk is still on its role's previous choice `prev`, by the tier name it recorded, never by model and
    effort (an effort dropped at its start, or a tier that resolves to the same line, says nothing about who chose it).
    A tier: recorded under that name. Default: nothing recorded, or default. A model of the role's own: recorded with
    no tier name (custom; the Tier button records only tier names)."""
    t = (rec or {}).get("tier")
    if is_tier(prev) and prev != DEFAULT:
        return t == prev
    if prev == DEFAULT:
        return t in (None, DEFAULT) and not (rec or {}).get("model")
    return t is None and bool((rec or {}).get("model"))   # no record at all is Default, never a model it never ran on


# Whether a desk follows its role (kv `desk_follows_<sid>`): "role" once Nightdesk made or moved it on its role's
# choice, "hand" once the owner picked its tier with its own Tier button (Default too). A desk with no mark (made before
# marks were kept) is judged once by the tier name it recorded (on_role) and marked either way: "role" when on its
# role's choice, "kept" when not (it keeps its model, without claiming the owner pressed its Tier button).
FOLLOWS, BY_HAND, KEPT = "role", "hand", "kept"


def follows_mark(db, sid: str) -> str | None:
    rows = db.query("SELECT value FROM kv WHERE key=?", (f"desk_follows_{sid}",))
    return rows[0]["value"] if rows else None


def set_follows(db, sid: str, how: str) -> None:
    with db as conn:
        conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, ?)", (f"desk_follows_{sid}", how))


def follows_role(db, sid: str, prev: str) -> bool:
    mark = follows_mark(db, sid)
    return mark == FOLLOWS if mark else on_role(of(db, sid), prev)


def move_desks(db, data, tmux, adapters: dict, settings, before: dict, now: float) -> list[str]:
    """After Admin, Models is saved: each standing desk (DESK_ROLES) whose role now gives it another model or effort
    (its choice changed, or the tier it names was redefined) is switched to it, as its own Tier button would, but only
    marked: the clock moves it once its turn is over (apply_pending), so the page's Save never ends a chat itself.
    Desks are only ever resumed, so without this a new choice would never reach them. Returns one sentence per desk;
    a desk that cannot take it (a model for another agent) is said, never raised."""
    from . import agents, standing
    after = effective(db, settings.tiers)[0]
    out = []
    for row in standing.rows(db):
        role = row["role"]
        adapter = adapters.get(row["agent"])
        if role not in DESK_ROLES or adapter is None:
            continue
        choice = role_tier(after, role)
        sid = agents.ledger_id(adapter, row["agent_session_id"])
        prev = role_tier(before, role)
        try:                                # what it would start on, before and after: a redefined tier counts
            same = resolve(before, adapter.name, prev) == resolve(after, adapter.name, choice)
        except TierError:
            same = prev == choice
        mark = follows_mark(db, sid)
        if not follows_role(db, sid, prev):  # picked by hand, or judged off its role's choice: it keeps its model
            if not mark:                     # judged once, and remembered
                mark = KEPT
                set_follows(db, sid, KEPT)
            if not same:
                out.append(f"{row['name']} keeps the tier picked with its own Tier button." if mark == BY_HAND
                           else f"{row['name']} keeps the model it is on: it was not on its role's previous choice.")
            continue
        set_follows(db, sid, FOLLOWS)        # it follows its role from here on, whatever this save does to it
        if not fits(choice, adapter.name):
            if prev != choice:
                out.append(f"{row['name']} runs on {adapter.name}, so a {custom_of(choice)['provider']} model "
                           "cannot apply to it: it keeps the model it is on.")
            continue
        retry = bool(db.query("SELECT 1 FROM kv WHERE key=?", (f"desk_retry_{sid}",)))
        if same and not retry:              # nothing new for it, and no refused move still owed
            continue
        try:
            r = switch(db, data, tmux, adapter, settings, sid, choice, now, move=False)
        except Exception as e:              # the save stands; the desk says why on its card, and the next save tries again
            with db as conn:
                conn.execute("INSERT OR REPLACE INTO kv(key, value) VALUES (?, '1')", (f"desk_retry_{sid}",))
            out.append(f"{row['name']} was not moved: {e} The next Models save tries again.")
            continue
        with db as conn:
            conn.execute("DELETE FROM kv WHERE key=?", (f"desk_retry_{sid}",))
        out.append(f"{row['name']}: " + {"now": "moved now (same conversation).",
                                         "after this turn": "moves once its turn is over.",
                                         "next start": "starts on it next time.",
                                         "kept": "Default adds no flag, so it keeps the model it is on."}[r["applied"]])
    return out
