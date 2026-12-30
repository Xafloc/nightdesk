"""Quick chat: a short question answered by the small model with no tools, so it costs little
and does not touch the chief's context. Nothing is saved: the page holds the conversation and
sends it back each time."""
from __future__ import annotations

import subprocess
from pathlib import Path

from . import tmuxctl
from .control import Refused

TIMEOUT = 120
MAX_TURNS = 24
MAX_CHARS = 40_000
SYSTEM = ("You answer quick questions from the owner of a Nightdesk board, in a small chat window on the "
          "page, often on a phone. You have no tools and cannot see their sessions or files: say so if a question "
          "needs them, and suggest asking the chief. Be brief and plain. Markdown is rendered.")


NO_TIER_MODEL = "haiku"     # what quick chat runs on when its role tier is Default (Admin, Models shows it)


def transcript(messages: list) -> str:
    if not isinstance(messages, list) or not messages:
        raise Refused("Ask something first.")
    msgs = [m for m in messages if isinstance(m, dict) and m.get("role") in ("user", "assistant")
            and isinstance(m.get("text"), str) and m["text"].strip()][-MAX_TURNS:]
    if not msgs or msgs[-1]["role"] != "user":
        raise Refused("Ask something first.")
    if len(msgs) == 1:
        text = msgs[0]["text"].strip()
    else:
        text = ("The conversation so far, oldest first. Answer the last message.\n\n"
                + "\n\n".join(("Owner: " if m["role"] == "user" else "You: ") + m["text"].strip() for m in msgs))
    if len(text) > MAX_CHARS:
        raise Refused("That conversation is too long for a quick chat. Start a new one.")
    from .leaks import refuse_secrets
    refuse_secrets(text, "the question")
    return text


def ask(adapter, data: Path, messages: list, model: str | None = None, db=None) -> dict:
    """`model`: quick chat's role tier (tiers.py, Light: haiku, with its effort) unless one is named."""
    effort = None
    if model is None:
        from . import tiers
        model, effort = tiers.role_opts("quick", adapter=adapter, db=db)   # never an unlisted model to claude -p
        model = model or NO_TIER_MODEL
    text = transcript(messages)
    folder = data / "quick"          # an empty folder: no project instructions are picked up
    folder.mkdir(parents=True, exist_ok=True)
    try:
        p = subprocess.run(adapter.quick_argv(SYSTEM, model, effort), input=text, capture_output=True, text=True,
                           cwd=folder, env=tmuxctl.clean_env(), timeout=TIMEOUT)
    except FileNotFoundError:
        raise Refused("Claude Code was not found on this machine.")
    except subprocess.TimeoutExpired:
        raise Refused(f"No answer within {TIMEOUT} seconds.")
    answer, problem = adapter.quick_answer(p.stdout)
    if answer is None:
        raise Refused(problem or (p.stderr.strip()[:300] or "It failed."))
    return {"text": answer}
