"""The server: background loops plus the HTTP API and the page."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from pathlib import Path
from urllib.parse import urlparse

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from . import auth, importer, inbox, liveness, queries, readings, registry, standing, tmuxctl
from .config import Settings
from .db import DB
from .paths import REPO

log = logging.getLogger("nightdesk")
WEB = REPO / "web"

DRAIN_SECONDS = 2
LIVENESS_SECONDS = 5
LIVE_IMPORT_SECONDS = 20
FULL_IMPORT_SECONDS = 900
OPEN_PATHS = ("/", "/api/state", "/api/login", "/manifest.webmanifest")


def create_app(db: DB, *, data: Path, config: Path, adapters: dict, settings: Settings | None = None,
               background: bool = True) -> Starlette:
    settings = settings or Settings()
    limiter = auth.Limiter()
    health = {"started_at": time.time(), "import": "not started", "last_drain": None,
              "last_poll": None, "errors": {}}

    # ---- background loops ------------------------------------------------

    async def loop(name: str, seconds: float, fn):
        while True:
            try:
                result = await asyncio.to_thread(fn)
                health["errors"].pop(name, None)
                if name == "drain":
                    health["last_drain"] = time.time()
                elif name == "liveness":
                    health["last_poll"] = time.time()
                elif name == "import":
                    health["import"] = result
            except Exception as e:
                if health["errors"].get(name) != repr(e):   # log an error when it changes
                    log.exception("%s loop failed", name)
                health["errors"][name] = repr(e)
            await asyncio.sleep(seconds)

    def import_live():
        for row in db.query("SELECT agent, transcript_path FROM sessions WHERE status='live'"
                            " AND transcript_path IS NOT NULL"):
            adapter = adapters.get(row["agent"])
            if adapter:
                importer.import_file(db, adapter, Path(row["transcript_path"]))

    def startup_once():
        liveness.poll(db, adapters)
        if settings.restore_standing:
            standing.restore(db, tmuxctl.Tmux(settings.tmux_socket), adapters, log=log.info)
        inbox.prune_processed(data)

    @contextlib.asynccontextmanager
    async def lifespan(app):
        tasks = []
        if background:
            await asyncio.to_thread(startup_once)
            tasks = [
                asyncio.create_task(loop("drain", DRAIN_SECONDS, lambda: inbox.drain(db, data))),
                asyncio.create_task(loop("liveness", LIVENESS_SECONDS, lambda: liveness.poll(db, adapters))),
                asyncio.create_task(loop("import", FULL_IMPORT_SECONDS,
                                         lambda: importer.import_all(db, adapters, progress=log.info))),
                asyncio.create_task(loop("import_live", LIVE_IMPORT_SECONDS, import_live)),
                asyncio.create_task(loop("readings", LIVENESS_SECONDS, lambda: readings.ingest(db, data))),
            ]
        yield
        for t in tasks:
            t.cancel()

    # ---- the gate --------------------------------------------------------

    def authed(request: Request) -> bool:
        return auth.check_session(db, request.cookies.get(auth.COOKIE))

    def same_origin(request: Request) -> bool:
        origin = request.headers.get("origin")
        if not origin:
            return False
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
        return urlparse(origin).netloc == host

    async def gate(request: Request, call_next):
        path = request.url.path
        if request.method not in ("GET", "HEAD") and not same_origin(request):
            return JSONResponse({"error": "This request did not come from the Nightdesk page."}, 403)
        if path.startswith("/static/"):
            resp = await call_next(request)
            resp.headers["Cache-Control"] = "no-cache"   # no build step: always revalidate
            return resp
        if path in OPEN_PATHS:
            return await call_next(request)
        if not authed(request):
            return JSONResponse({"error": "Sign in first."}, 401)
        return await call_next(request)

    # ---- routes ----------------------------------------------------------

    async def index(request):
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-store"})

    async def manifest(request):
        return FileResponse(WEB / "manifest.webmanifest", media_type="application/manifest+json")

    async def state(request):
        return JSONResponse({"configured": auth.is_configured(config), "authed": authed(request)})

    async def login(request: Request):
        if not auth.is_configured(config):
            return JSONResponse({"error": "No passphrase is set yet. Run `nd passwd` on the host."}, 409)
        if limiter.blocked():
            return JSONResponse({"error": "Too many wrong tries. Wait five minutes."}, 429)
        try:
            body = await request.json()
            passphrase = str(body.get("passphrase", ""))
        except Exception:
            return JSONResponse({"error": "Send a passphrase."}, 400)
        ok = await asyncio.to_thread(auth.verify, config, passphrase)
        if not ok:
            limiter.fail()
            log.warning("failed sign-in")
            return JSONResponse({"error": "That passphrase is not right."}, 401)
        token = auth.create_session(db, request.headers.get("user-agent"))
        resp = JSONResponse({"ok": True})
        secure = (request.headers.get("x-forwarded-proto") or request.url.scheme) == "https"
        resp.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True,
                        samesite="strict", secure=secure, path="/")
        return resp

    async def logout(request: Request):
        auth.end_session(db, request.cookies.get(auth.COOKIE))
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(auth.COOKIE, path="/")
        return resp

    def _int(request, key, default):
        try:
            return int(request.query_params.get(key, default))
        except ValueError:
            return default

    async def api_sessions(request: Request):
        p = request.query_params
        result = await asyncio.to_thread(
            queries.sessions, db, q=p.get("q", ""), scope=p.get("scope", "all"),
            noise=p.get("noise") == "1", limit=_int(request, "limit", 100),
            offset=_int(request, "offset", 0), sort=p.get("sort", ""), desc=p.get("dir") != "asc")
        return JSONResponse(result)

    async def api_session(request: Request):
        d = await asyncio.to_thread(queries.session, db, request.path_params["sid"],
                                    _int(request, "turns", 12))
        if d is None:
            return JSONResponse({"error": "No such session."}, 404)
        adapter = adapters.get(d["agent"])
        d["resume_hint"] = adapter.resume_hint(d["agent_session_id"]) if adapter else None
        return JSONResponse(d)

    async def api_search(request: Request):
        q = request.query_params.get("q", "")
        hits = await asyncio.to_thread(queries.search, db, q, _int(request, "limit", 50))
        return JSONResponse({"hits": hits})

    async def api_live(request: Request):
        return JSONResponse(await asyncio.to_thread(queries.live_summary, db))

    def shell():
        """Everything the page frame needs in one small answer."""
        agents = [{"name": name, "display": row.get("display", name),
                   "short": row.get("display_short", name.upper()), "usage": readings.usage(db, name)}
                  for name, row in registry.rows().items()]
        return {**queries.live_summary(db), "agents": agents, "office": queries.office(db)}

    async def api_shell(request: Request):
        return JSONResponse(await asyncio.to_thread(shell))

    async def api_standing(request: Request):
        return JSONResponse({"standing": [dict(r) for r in standing.rows(db)]})

    async def api_health(request: Request):
        now = time.time()
        age = lambda t: None if t is None else round(now - t, 1)   # noqa: E731
        return JSONResponse({
            "uptime_seconds": round(now - health["started_at"]),
            "drain_age_seconds": age(health["last_drain"]),
            "poll_age_seconds": age(health["last_poll"]),
            "import": health["import"], "errors": health["errors"],
            "inbox_waiting": sum(1 for _ in (data / "inbox").glob("*.json")),
        })

    routes = [
        Route("/", index),
        Route("/manifest.webmanifest", manifest),
        Route("/api/state", state),
        Route("/api/login", login, methods=["POST"]),
        Route("/api/logout", logout, methods=["POST"]),
        Route("/api/sessions", api_sessions),
        Route("/api/sessions/{sid}", api_session),
        Route("/api/search", api_search),
        Route("/api/live", api_live),
        Route("/api/shell", api_shell),
        Route("/api/standing", api_standing),
        Route("/api/health", api_health),
        Mount("/static", StaticFiles(directory=WEB / "static"), name="static"),
    ]
    return Starlette(routes=routes, lifespan=lifespan,
                     middleware=[Middleware(BaseHTTPMiddleware, dispatch=gate)])
