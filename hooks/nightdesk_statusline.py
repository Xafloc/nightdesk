#!/usr/bin/env python3
"""Nightdesk status line: record what Claude Code reports about context and
usage limits, then print one short line.

Claude Code passes these figures on stdin; this is the documented source for
them. Standard library only; never fails loudly.
"""
import json
import os
import sys
import time


def data_dir():
    # Copy of nightdesk.paths.data_dir().
    if os.environ.get("NIGHTDESK_DATA"):
        return os.environ["NIGHTDESK_DATA"]
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "nightdesk")


def main():
    d = json.loads(sys.stdin.read() or "{}")
    asid = d.get("session_id")
    status_dir = os.path.join(data_dir(), "status")
    if asid and os.path.isdir(status_dir):
        reading = {
            "v": 1,
            "read_at": time.time(),
            "agent": "claude",
            "agent_session_id": asid,
            "model": d.get("model"),
            "context_window": d.get("context_window"),
            "rate_limits": d.get("rate_limits"),
            "cost": d.get("cost"),
        }
        name = "".join(c for c in asid if c.isalnum() or c == "-")
        tmp = os.path.join(status_dir, name + ".json.tmp")
        with open(tmp, "w") as f:
            json.dump(reading, f)
        os.rename(tmp, os.path.join(status_dir, name + ".json"))

    model = d.get("model") or {}
    parts = [model.get("display_name") or model.get("id") or "claude"] if isinstance(model, dict) else [str(model)]
    pct = (d.get("context_window") or {}).get("used_percentage")
    if pct is not None:
        parts.append("ctx %d%%" % round(pct))
    five = ((d.get("rate_limits") or {}).get("five_hour") or {}).get("used_percentage")
    if five is not None:
        parts.append("5h %d%%" % round(five))
    print(" · ".join(parts))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("claude")
    sys.exit(0)
