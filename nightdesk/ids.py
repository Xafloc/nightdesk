"""Session identity. Decided once, never changed (SPEC section 3)."""
from __future__ import annotations

import uuid

# Fixed forever. The hook script carries a copy of this value.
NIGHTDESK_NS = uuid.UUID("5b339555-771c-465d-b9ec-9370460af65d")


def session_id(agent: str, agent_session_id: str) -> str:
    return str(uuid.uuid5(NIGHTDESK_NS, f"{agent}:{agent_session_id}"))
