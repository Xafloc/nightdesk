"""Text that looks like a secret: refused before it is stored, mailed or typed anywhere.

Board lines and chats, the owner's replies and all mail pass through `refuse_secrets`. A key pasted by
mistake then never reaches the database, a session's screen or its transcript. The message says what
it looked like, never the text itself. The shapes are the published prefixes of common keys; plain
words like "sk-ant-" with nothing after them, hashes and ids do not match.
"""
from __future__ import annotations

import re

from .control import Refused

SHAPES = [
    ("an Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}")),
    ("an OpenAI key", re.compile(r"\bsk-(?!ant-)(?:proj-|svcacct-|admin-)?[A-Za-z0-9_\-]{32,}")),
    ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})")),
    ("an AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}")),
    ("a Stripe secret key", re.compile(r"\b[sr]k_live_[0-9A-Za-z]{20,}")),
    ("a private key", re.compile(r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----")),
]


def find(text: str | None) -> list[str]:
    """What kinds of secret the text seems to hold, in order, each once. Empty when none."""
    if not text:
        return []
    return [name for name, rx in SHAPES if rx.search(text)]


def refuse_secrets(text: str | None, where: str = "it") -> None:
    kinds = find(text)
    if kinds:
        raise Refused(f"That looks like {' and '.join(kinds)}, so {where} was not sent or saved. A key belongs only in "
                      "its own file or a password manager, never in chat, mail or the board. If it was a real key, "
                      "revoke it and make a new one.")
