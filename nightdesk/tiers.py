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


# ---- switching a live chat's tier (phase C) ---------------------------------------------------------------------
# Claude Code's own /model and /effort would also save the choice as the owner's default for every new session, so
# Nightdesk never types them. A switch records the new tier and moves the session as an update does: ended and
# resumed on the same conversation with the new flags, once nothing would be cut off. Until then it is pending (kv
# `tier_pending_<sid>`), and the clock moves it after its current turn. A move that fails says why on the page
# (kv `tier_failed_<sid>`).

SETTLE = 20                             # seconds idle first: a turn just sent may not be in the database yet
PER_TICK = 2                            # moves per clock tick, as updates.move_stale


def switch(db, data, tmux, adapter, settings, sid: str, tier: str, now: float) -> dict:
    """The owner picks a tier for a session. Returns {"tier", "applied": "now" | "after this turn" | "next start" |
    "kept", "why"}."""
    rows = db.query("SELECT status FROM sessions WHERE session_id=?", (sid,))
    if not rows:
        raise TierError("There is no such session.")
    if tier == DEFAULT:
        # no flag: a resumed conversation keeps the model it was on, so moving it now would change nothing. Kept as
        # an explicit record, so a chief desk is not then given its role's tier (resume_opts)
        record(db, sid, DEFAULT, None, None)
        _pending(db, sid, False)
        _failed(db, sid, None)
        return {"tier": tier, "applied": "kept", "why": "Default adds no flag: it keeps the model it is on, and "
                "only a new session starts on the agent's own default"}
    model, effort = resolve(settings.tiers, adapter.name, tier)
    if adapter.name == "claude" or adapter.models():
        listed = {m["id"] for m in adapter.models()}
        if model and model not in listed and not (adapter.name == "claude" and model in CLAUDE_ALIASES):
            raise TierError(f"The {tier} tier names {model!r}, which this agent does not list.")
    if effort and effort not in adapter.efforts():
        if adapter.name == "claude" or adapter.efforts():
            raise TierError(f"The {tier} tier names the effort {effort!r}, which this agent does not list.")
        effort = None
    record(db, sid, tier, model, effort)
    _failed(db, sid, None)
    if rows[0]["status"] not in ("live", "starting"):
        _pending(db, sid, False)
        return {"tier": tier, "applied": "next start", "why": None}
    _pending(db, sid, True)
    from .control import Refused
    try:
        why = _move_if_safe(db, data, tmux, adapter, settings, sid, now)
    except Refused as e:
        raise TierError(str(e))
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
    why = updates.why_not(db, tmux, adapter, sid, now, idle_for=SETTLE)
    if why or getattr(adapter, "typed", True) is False:
        return why
    asid = db.query("SELECT agent_session_id FROM sessions WHERE session_id=?", (sid,))[0][0]
    info = adapter.live().get(asid)
    if info is not None and info.activity not in ("idle", None):
        return "busy"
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
    if not _claim(db, sid):
        return "it is already being moved"
    try:
        control.end(db, data, tmux, adapter, sid)
    except control.Refused as e:         # end may have stopped it before refusing: say so, never a silent stop
        why = (f"Ending it for its new tier did not finish: {e} If it has stopped, resume it from its card; it starts "
               "on the new tier.")
        _failed(db, sid, why)
        raise control.Refused(why)
    try:
        control.resume(db, data, tmux, adapter, settings, sid, with_token=token)
    except control.Refused as e:
        why = f"It was ended for its new tier but did not start again: {e} Resume it from its card."
        _failed(db, sid, why)
        raise control.Refused(why)
    control.log_action(data, f"tier: session={sid} moved to its new tier")
    return None


def started(db, sid: str, opts: dict) -> None:
    """A start (resume, restore) used the record's flags `opts`: a switch waiting for it is done, an old failure note
    goes, the model it now runs on is the record's, and `seen` starts again so the importer learns the first model
    of this start (a later /model is then told apart, and a tier picked mid-turn is not mistaken for one)."""
    with db as conn:
        conn.execute("DELETE FROM kv WHERE key IN (?, ?)", (f"tier_pending_{sid}", f"tier_failed_{sid}"))
        row = conn.execute("SELECT value FROM kv WHERE key=?", (f"tier_{sid}",)).fetchone()
        if not row:
            return
        try:
            d = json.loads(row[0])
        except ValueError:
            return
        if opts.get("model"):
            d["model"] = opts["model"]
        d["seen"] = None
        conn.execute("UPDATE kv SET value=? WHERE key=?", (json.dumps(d), f"tier_{sid}"))


def apply_pending(db, data, tmux, adapters: dict, settings, now: float, limit: int = PER_TICK) -> list[str]:
    """Clock: each session waiting for its new tier is moved once its turn is over, `limit` a tick. One that has
    stopped starts on the new tier at its next start anyway, so its wait is dropped. A move that is refused is
    dropped and said on the page; the others go on."""
    from .control import Refused
    did = []
    for r in db.query("SELECT substr(k.key, 14) AS sid, s.status, s.agent FROM kv k JOIN sessions s"
                      " ON s.session_id = substr(k.key, 14) WHERE k.key LIKE 'tier_pending_%'"):
        if len(did) >= limit:
            break
        if r["status"] not in ("live", "starting"):
            _pending(db, r["sid"], False)
            continue
        adapter = adapters.get(r["agent"])
        if adapter is None:
            continue
        try:
            if _move_if_safe(db, data, tmux, adapter, settings, r["sid"], now) is None:
                did.append(r["sid"][:8])
        except Refused as e:
            _pending(db, r["sid"], False)
            _failed(db, r["sid"], str(e) if str(e).startswith("It was ended") else
                    f"Its new tier was not applied: {e} It starts on the new tier when it is next resumed.")
            did.append(r["sid"][:8] + " failed")
    with db as conn:                    # a wait whose session row is gone
        conn.execute("DELETE FROM kv WHERE key LIKE 'tier_pending_%' AND substr(key, 14) NOT IN"
                     " (SELECT session_id FROM sessions)")
    return did
