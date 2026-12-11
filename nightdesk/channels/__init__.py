"""Notification channels. Each is one module with a class that has a `name`, `configured(db)`
and `send(db, title, body, link) -> (sent, detail)`, plus one line in CHANNELS. Nothing else in
Nightdesk knows which channels exist. A channel receives only a title, a short body and a link
back to the page; what may go in those is decided in `nightdesk.notify`, not here."""
from __future__ import annotations

from .ntfy import Ntfy
from .webpush import WebPush

CHANNELS = [WebPush(), Ntfy()]
