"""The agent registry: agents.toml is the only list of agent CLIs."""
from __future__ import annotations

import importlib
import os
import tomllib
from functools import lru_cache

from .paths import REPO


@lru_cache(maxsize=1)
def rows() -> dict[str, dict]:
    with open(REPO / "agents.toml", "rb") as f:
        data = tomllib.load(f)
    return {k: v for k, v in sorted(data.items(), key=lambda kv: kv[1].get("order", 99))
            if v.get("enabled", True)}


def known() -> dict[str, dict]:
    """Every agent CLI in agents.toml, enabled or not: the per-project allow-list (allow.py) can name an agent
    before Nightdesk runs it."""
    with open(REPO / "agents.toml", "rb") as f:
        data = tomllib.load(f)
    return dict(sorted(data.items(), key=lambda kv: kv[1].get("order", 99)))


def adapters() -> dict[str, object]:
    return {name: importlib.import_module(row["adapter"]).Adapter() for name, row in rows().items()}


def env_markers() -> list[str]:
    out: list[str] = []
    for row in rows().values():
        out.extend(row.get("env_markers", []))
    return out


def scrubbed_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """A copy of the environment without any agent's 'you are nested' markers."""
    env = dict(os.environ if env is None else env)
    markers = env_markers()
    exact = {m for m in markers if not m.endswith("*")}
    prefixes = tuple(m[:-1] for m in markers if m.endswith("*"))
    return {k: v for k, v in env.items()
            if k not in exact and not (prefixes and k.startswith(prefixes))}
