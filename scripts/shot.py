#!/usr/bin/env python3
"""Take a screenshot of a Nightdesk page with headless Chrome, read-only.

Every request that is not a GET is refused at the network layer, so a
screenshot run can never press a real button.

  scripts/shot.py URL OUT.png [--width 1600] [--height 1000] [--cookie VALUE] [--mobile]
"""
import argparse
import asyncio
import base64
import json
import shutil
import subprocess
import tempfile
import urllib.request
from urllib.parse import urlparse

import websockets


async def shoot(args):
    chrome = next((p for p in map(shutil.which, ("google-chrome", "chromium", "chromium-browser")) if p), None)
    if not chrome:
        raise SystemExit("No Chrome or Chromium found.")
    profile = tempfile.mkdtemp(prefix="nd-shot-")
    proc = subprocess.Popen([chrome, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profile}",
                             "--no-first-run", "--hide-scrollbars", "--disable-gpu", "about:blank"],
                            stderr=subprocess.PIPE, text=True)
    try:
        port = None
        for line in proc.stderr:
            if "DevTools listening on" in line:
                port = urlparse(line.split()[-1]).port
                break
        tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json"))
        ws_url = next(t["webSocketDebuggerUrl"] for t in tabs if t["type"] == "page")
        async with websockets.connect(ws_url, max_size=64 * 1024 * 1024) as ws:
            n = 0
            blocked = []
            console = []

            async def call(method, **params):
                nonlocal n
                n += 1
                mine = n
                await ws.send(json.dumps({"id": mine, "method": method, "params": params}))
                while True:
                    msg = json.loads(await ws.recv())
                    if msg.get("method") == "Fetch.requestPaused":
                        req = msg["params"]
                        if req["request"]["method"] == "GET":
                            n += 1
                            await ws.send(json.dumps({"id": n, "method": "Fetch.continueRequest",
                                                      "params": {"requestId": req["requestId"]}}))
                        else:
                            blocked.append(req["request"]["method"] + " " + req["request"]["url"])
                            n += 1
                            await ws.send(json.dumps({"id": n, "method": "Fetch.failRequest", "params": {
                                "requestId": req["requestId"], "errorReason": "BlockedByClient"}}))
                    elif msg.get("method") == "Log.entryAdded":
                        e = msg["params"]["entry"]
                        if e.get("level") in ("error", "warning"):
                            console.append(f"{e['level']}: {e.get('text', '')[:300]}")
                    elif msg.get("method") == "Runtime.consoleAPICalled" and msg["params"].get("type") in ("error", "warning"):
                        console.append(msg["params"]["type"] + ": " + " ".join(str(a.get("value", a.get("description", ""))) for a in msg["params"].get("args", []))[:500])
                    elif msg.get("method") == "Runtime.exceptionThrown":
                        d = msg["params"]["exceptionDetails"]
                        console.append("exception: " + (d.get("exception", {}).get("description") or d.get("text", ""))[:300])
                    elif msg.get("id") == mine:
                        return msg.get("result", {})

            await call("Fetch.enable", patterns=[{"urlPattern": "*"}])
            await call("Page.enable")
            if args.console:
                await call("Log.enable")
                await call("Runtime.enable")
            await call("Emulation.setDeviceMetricsOverride", width=args.width, height=args.height,
                       deviceScaleFactor=2 if args.mobile else 1, mobile=args.mobile)
            if args.cookie:
                u = urlparse(args.url)
                await call("Network.setCookie", name="nightdesk", value=args.cookie, domain=u.hostname, path="/")
            await call("Page.navigate", url=args.url)
            for _ in range(int(args.wait * 10)):          # keep answering paused requests while the page settles
                try:
                    await asyncio.wait_for(call("Runtime.evaluate", expression="1"), 0.5)
                except asyncio.TimeoutError:
                    pass
                await asyncio.sleep(0.1)
            if args.eval:
                res = await call("Runtime.evaluate", expression=args.eval)
                if res.get("exceptionDetails"):
                    d = res["exceptionDetails"]
                    console.append("eval exception: " + (d.get("exception", {}).get("description") or d.get("text", ""))[:500])
                for _ in range(max(1, int(args.settle * 5))):   # let what the script opened finish drawing
                    await asyncio.sleep(0.2)
                    await call("Runtime.evaluate", expression="1")
            shot = await call("Page.captureScreenshot", format="png", captureBeyondViewport=args.full)
            with open(args.out, "wb") as f:
                f.write(base64.b64decode(shot["data"]))
            if blocked:
                print("blocked:", *blocked, sep="\n  ")
            if args.console:
                print("console:", *(console or ["(nothing)"]), sep="\n  ")
    finally:
        proc.terminate()
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--console", action="store_true", help="print console errors and warnings (CSP violations too)")
    p.add_argument("url")
    p.add_argument("out")
    p.add_argument("--width", type=int, default=1600)
    p.add_argument("--height", type=int, default=1000)
    p.add_argument("--cookie")
    p.add_argument("--mobile", action="store_true")
    p.add_argument("--full", action="store_true", help="capture the whole page, not just the viewport")
    p.add_argument("--wait", type=float, default=2.5)
    p.add_argument("--settle", type=float, default=0.8, help="seconds to wait after --eval")
    p.add_argument("--eval", help="JavaScript to run before the capture (read-only checks)")
    asyncio.run(shoot(p.parse_args()))
