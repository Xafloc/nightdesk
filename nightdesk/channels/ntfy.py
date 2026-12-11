"""ntfy (https://ntfy.sh or a self-hosted server): one POST per notification to a topic URL the
owner sets in the page. Off until a URL is set."""
from __future__ import annotations

import urllib.error
import urllib.request
from urllib.parse import urlparse

from ..db import DB

TIMEOUT = 15


def topic_url(db: DB) -> str:
    r = db.query("SELECT value FROM kv WHERE key='ntfy_url'")
    return r[0][0] if r and r[0][0] else ""


def valid_url(url: str) -> bool:
    u = urlparse(url)
    return u.scheme == "https" and bool(u.hostname) and len(u.path.strip("/")) >= 1 and "@" not in u.netloc


class Ntfy:
    name = "ntfy"

    def configured(self, db: DB) -> bool:
        return bool(topic_url(db))

    def send(self, db: DB, title: str, body: str, link: str, *, tag: str = "nightdesk") -> tuple[int, str]:
        url = topic_url(db)
        if not valid_url(url):
            return 0, "the ntfy address is not a valid https topic URL"
        headers = {"Title": title.encode("ascii", "replace").decode(), "Tags": "bell"}
        if link.startswith("https://"):
            headers["Click"] = link
        req = urllib.request.Request(url, data=body.encode(), method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return (1, "") if r.status < 300 else (0, f"HTTP {r.status}")
        except urllib.error.HTTPError as e:
            return 0, f"HTTP {e.code}"
        except (OSError, urllib.error.URLError) as e:
            return 0, str(getattr(e, "reason", e))
