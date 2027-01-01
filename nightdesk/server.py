"""The server: background loops plus the HTTP API and the page."""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import logging
import os
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles

from . import auth, control, importer, inbox, liveness, mail, prefs, queries, readings, registry, standing, term, tmuxctl, uploads
from . import agents, allow, board, budget, cards, grokcost, clock, floor, looks, news, releases, updates, notify, plugins, prompts, quick, registers, screen, shown, monitor, tiers, upkeep, workspaces, claude_default
from .channels import ntfy as ntfy_channel, webpush
from .adapters import grok as grok_adapter
from .config import Settings
from .ledger import now_iso as ledger_now
from .db import DB
from .paths import REPO

log = logging.getLogger("nightdesk")
WEB = REPO / "web"

DRAIN_SECONDS = 2
LIVENESS_SECONDS = 5
LIVE_IMPORT_SECONDS = 20
FULL_IMPORT_SECONDS = 900
MAX_BODY = 2 * 1024 * 1024        # JSON bodies; uploads have their own limit
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; script-src 'self';"
                               " connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none';"
                               " frame-ancestors 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
OPEN_PATHS = ("/", "/api/state", "/api/login", "/manifest.webmanifest", "/sw.js")


def create_app(db: DB, *, data: Path, config: Path, adapters: dict, settings: Settings | None = None,
               background: bool = True) -> Starlette:
    settings = settings or Settings()
    tiers.use(settings.tiers, settings.tiers_error)   # quick chat and the brief use this server's tiers, as launches do
    limiter = auth.Limiter()
    login_lock = asyncio.Lock()
    tmux = tmuxctl.Tmux(settings.tmux_socket)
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

    def wait_for_network(seconds: float = 90) -> bool:
        """At boot the network may not be up yet. Sessions brought back before it is would start
        without Remote Control, so give it a little time first."""
        import socket
        deadline = time.time() + seconds
        while True:
            try:
                socket.getaddrinfo("api.anthropic.com", 443)
                return True
            except OSError:
                if time.time() > deadline:
                    log.warning("network not reachable after %ss; restoring sessions anyway", int(seconds))
                    return False
                time.sleep(3)

    def startup_once():
        liveness.poll(db, adapters)
        if settings.restore_standing:
            wait_for_network()
            standing.restore(db, tmux, adapters, log=log.info)
        inbox.prune_processed(data)
        uploads.prune(data)
        shown.prune(db, data)
        monitor.ensure(data)
        monitor.prune(data)
        cards.sync_files(db, data)
        board.settle_replaced(db)   # a rule agreed as "Replaces rule N." retires rule N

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
                asyncio.create_task(loop("mail", DRAIN_SECONDS, lambda: mail.deliver(db, tmux, adapters))),
                asyncio.create_task(loop("registers", 60, lambda: (registers.refresh(db), notify.registers(db)))),
                asyncio.create_task(loop("prompts", 3, lambda: (prompts.refresh(db, tmux, adapters), notify.questions(db)))),
                asyncio.create_task(loop("unpark", 60, lambda: board.unpark(db))),
                asyncio.create_task(loop("clock", 30, lambda: clock.tick(db, data, tmux, adapters, settings))),
                asyncio.create_task(loop("remote", 60, lambda: standing.remote_tick(db, tmux, adapters))),
                asyncio.create_task(loop("expire", 30, lambda: control.expire_unstarted(db, tmux=tmux, adapters=adapters))),
            ]
        yield
        for t in tasks:
            t.cancel()

    # ---- the gate --------------------------------------------------------

    def authed(request: Request) -> bool:
        return auth.check_session(db, request.cookies.get(auth.COOKIE))

    def host_allowed(headers) -> bool:
        """Refuse names Nightdesk was not set up for, so a web page that re-points its own
        domain at this machine (DNS rebinding) is turned away. IP addresses and localhost are
        always fine: a rebinding attack needs a domain name."""
        raw = (headers.get("x-forwarded-host") or headers.get("host") or "").strip().lower()
        name = raw[1:raw.index("]")] if raw.startswith("[") and "]" in raw else raw.rsplit(":", 1)[0] if raw.count(":") == 1 else raw
        if not name:
            return False
        if name == "localhost" or name.endswith(".localhost"):
            return True
        try:
            ipaddress.ip_address(name)
            return True
        except ValueError:
            pass
        return any(name == h or (h.startswith("*.") and name.endswith(h[1:])) for h in settings.allowed_hosts)

    def same_origin(request: Request) -> bool:
        origin = request.headers.get("origin")
        if not origin:
            return False
        host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
        return urlparse(origin).netloc == host

    async def gate(request: Request, call_next):
        path = request.url.path
        if not host_allowed(request.headers):
            return JSONResponse({"error": "Unknown host name. Add it to [server] allowed_hosts in config.toml."}, 421)
        length = request.headers.get("content-length")
        if path != "/api/uploads" and length and length.isdigit() and int(length) > MAX_BODY:
            return JSONResponse({"error": "That request is too large."}, 413)
        if request.method not in ("GET", "HEAD") and not same_origin(request):
            return JSONResponse({"error": "This request did not come from the Nightdesk page."}, 403)
        if path.startswith("/static/") or path == "/":
            resp = await call_next(request)
            resp.headers["Cache-Control"] = "no-cache"   # no build step: always revalidate, so a deploy shows at once
        elif path in OPEN_PATHS or authed(request):
            resp = await call_next(request)
        else:
            resp = JSONResponse({"error": "Sign in first."}, 401)
        for k, v in SECURITY_HEADERS.items():
            resp.headers.setdefault(k, v)
        return resp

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
        try:
            body = await request.json()
            passphrase = str(body.get("passphrase", ""))[:1024]
        except Exception:
            return JSONResponse({"error": "Send a passphrase."}, 400)
        # One guess at a time, counted before it is checked, so a burst of parallel tries
        # cannot all slip in before the first failure is recorded.
        async with login_lock:
            if limiter.blocked():
                return JSONResponse({"error": "Too many wrong tries. Wait five minutes."}, 429)
            limiter.fail()
            ok = await asyncio.to_thread(auth.verify, config, passphrase)
            if ok:
                limiter.forgive()
        if not ok:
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

    def mark_managed(rows: list[dict]):
        """managed = Nightdesk can reach it (terminal, reply, end). None for a session that is not running.
        A session that is starting gets a note saying what it is waiting on, read from its screen."""
        inside = control.managed_ids(db, tmux) if any(r["status"] == "live" for r in rows) else set()
        for r in rows:
            r["managed"] = r["session_id"] in inside if r["status"] == "live" else None
            if r["status"] == "starting" and r.get("agent") in adapters:
                panes = control.starting_panes(db, tmux, adapters[r["agent"]], r["agent_session_id"])
                r["managed"] = bool(panes)
                r["starting_note"] = control.starting_note(tmux, panes[0]) if panes else \
                    "Starting, but its tmux session is gone. It will be marked as not started."

    def ws_param(request):
        """?ws= is empty (every workspace), "none" (Unassigned) or a workspace id."""
        v = request.query_params.get("ws", "")
        if v == "none":
            return "none"
        try:
            return int(v)
        except ValueError:
            return None

    def _int(request, key, default):
        try:
            return int(request.query_params.get(key, default))
        except ValueError:
            return default

    async def api_sessions(request: Request):
        p = request.query_params
        def build():
            result = queries.sessions(
                db, q=p.get("q", ""), scope=p.get("scope", "all"), noise=p.get("noise") == "1",
                limit=_int(request, "limit", 100), offset=_int(request, "offset", 0),
                sort=p.get("sort", ""), desc=p.get("dir") != "asc", ws=ws_param(request))
            mark_managed(result["sessions"])
            return result
        return JSONResponse(await asyncio.to_thread(build))

    def tier_info(sid: str, agent: str) -> dict:
        """A session's tier for the Interact window: what it runs on, whether a switch waits, and its agent's table."""
        return {**(tiers.of(db, sid) or {}),
                "pending": bool(db.query("SELECT 1 FROM kv WHERE key=?", (f"tier_pending_{sid}",))),
                "failed": next((r[0] for r in db.query("SELECT value FROM kv WHERE key=?", (f"tier_failed_{sid}",))), None),
                "table": tiers.describe(tiers.effective(db, settings.tiers)[0])["tables"].get(agent, {})}

    async def api_session(request: Request):
        d = await asyncio.to_thread(queries.session, db, request.path_params["sid"],
                                    _int(request, "turns", 12))
        if d is None:
            return JSONResponse({"error": "No such session."}, 404)
        await asyncio.to_thread(mark_managed, [d])
        adapter = adapters.get(d["agent"])
        d["resume_hint"] = adapter.resume_hint(d["agent_session_id"]) if adapter else None
        from . import guard
        d["limits"] = await asyncio.to_thread(guard.limit_groups, db, d["session_id"], data)   # its launch's own limits
        d["tier_info"] = await asyncio.to_thread(tier_info, d["session_id"], d["agent"])
        return JSONResponse(d)

    async def api_session_tier(request: Request):
        """The owner switches a session's tier (#187): only here, signed in and same origin, since a tier spends the
        owner's plan. Nightdesk never types /model or /effort (they save the owner's default); it ends and resumes the
        session on the new flags once its turn is over."""
        sid = request.path_params["sid"]
        b = await body_of(request)
        tier = str(b.get("tier") or "")

        def do():
            rows = db.query("SELECT agent FROM sessions WHERE session_id=?", (sid,))
            if not rows or rows[0]["agent"] not in adapters:
                raise control.Refused("There is no such session.")
            from . import reviewq
            if reviewq.owns(db, sid):
                raise control.Refused("The review queue runs this review on its own tier (nd tiers, review roles).")
            if db.query("SELECT 1 FROM job_runs WHERE session_id=? AND status='running'", (sid,)):
                raise control.Refused("The night shift runs this task on its own tier (nd tiers, the night role).")
            try:
                out = tiers.switch(db, data, tmux, adapters[rows[0]["agent"]], settings, sid, tier, time.time())
            except tiers.TierError as e:
                raise control.Refused(str(e))
            tiers.set_follows(db, sid, tiers.BY_HAND)   # a desk picked by hand no longer follows its role's choice
            control.log_action(data, f"session {sid}: tier {tier} chosen by the owner on the page ({out['applied']})")
            return out
        return await act(do)

    async def api_session_lift_limits(request: Request):
        """The owner lifts the limits a session was started with (owner, item 620): only here, signed in and same
        origin, since a terminal cannot prove it is the owner. The no-rewrite and guest rules stay."""
        sid = request.path_params["sid"]

        def do():
            from . import guard
            rows = db.query("SELECT status FROM sessions WHERE session_id=?", (sid,))
            if not rows:
                raise control.Refused("There is no such session.")
            from . import reviewq
            if reviewq.owns(db, sid):
                raise control.Refused("The review queue still runs this review: it ends it and removes its folder once "
                                      "the review is in, so it cannot be taken over. Wait for the review, then start a "
                                      "session of your own there.")
            if db.query("SELECT 1 FROM job_runs WHERE session_id=? AND status='running'", (sid,)):
                raise control.Refused("The night shift still runs this task: it ends it once the task is done, so it "
                                      "cannot be taken over yet. Wait until it is done, then lift its limits.")
            with db as conn:
                lifted = guard.lift_blocks(conn, sid, data)
            if lifted:
                control.log_action(data, f"session {sid}: its launch's limits lifted by the owner on the page")
            return {"lifted": lifted, "running": rows[0]["status"] in ("live", "starting")}
        return await act(do)

    async def api_search(request: Request):
        q = request.query_params.get("q", "")
        hits = await asyncio.to_thread(queries.search, db, q, _int(request, "limit", 50), ws_param(request))
        return JSONResponse({"hits": hits})

    async def api_live(request: Request):
        return JSONResponse(await asyncio.to_thread(queries.live_summary, db, ws_param(request)))

    # ---- control (phase 2) -------------------------------------------------

    async def body_of(request: Request) -> dict:
        try:
            b = await request.json()
            return b if isinstance(b, dict) else {}
        except Exception:
            return {}

    async def act(fn, *args, **kwargs):
        """Run a control action off the event loop; a refusal becomes a sentence for the page."""
        try:
            return JSONResponse({"ok": True, **(await asyncio.to_thread(fn, *args, **kwargs) or {})})
        except control.Refused as e:
            return JSONResponse({"error": str(e)}, 409)

    def adapter_for(sid: str):
        rows = db.query("SELECT agent FROM sessions WHERE session_id=?", (sid,))
        return adapters.get(rows[0]["agent"]) if rows else None

    async def api_options(request: Request):
        cfg, cfg_error = tiers.effective(db, settings.tiers)
        def build():
            known = registry.known()
            return {"agents": [{"name": name, "models": a.models(), "efforts": a.efforts(),
                                "named_agents": a.named_agents(), "display": known.get(name, {}).get("display", name),
                                "vendor": known.get(name, {}).get("vendor"), "second": getattr(a, "typed", True) is False,
                                "installed": bool(a.executable()) if hasattr(a, "executable") else None,
                                "default": tiers.default_shown(db, name, a)}     # what Default (no flag) starts on
                               for name, a in adapters.items()],
                    "roots": list(settings.launch_roots), "folders": queries.folders(db, ws_param(request)),
                    "tiers": tiers.describe(cfg), "tiers_error": " ".join(x for x in (settings.tiers_error, cfg_error) if x) or None,
                    "tiers_problems": tiers.problems(cfg, adapters["claude"]) if "claude" in adapters else []}
        return JSONResponse(await asyncio.to_thread(build))

    def _tier_of(b: dict) -> str | None:
        """The tier the page picked: a tier word or 'default' (no flag); nothing picked is None (the project's or the
        role's applies at the start)."""
        t = b.get("tier") or None
        if t is not None and t not in tiers.TIERS + (tiers.DEFAULT,):
            raise control.Refused(f"A tier is light, normal, hard, premium or default, not {t!r}.")
        return t

    async def api_launch(request: Request):
        b = await body_of(request)
        adapter = adapters.get(str(b.get("agent") or next(iter(adapters), "")))
        if adapter is None:
            return JSONResponse({"error": "No such agent."}, 400)
        def do():
            res = control.launch(db, data, tmux, adapter, settings, cwd=str(b.get("cwd") or ""),
                                 name=str(b.get("name") or ""), prompt=b.get("prompt") and str(b["prompt"]),
                                 model=b.get("model") or None, effort=b.get("effort") or None,
                                 agent_name=b.get("agent_name") or None, tier=b.get("tier") or None, role="project")
            workspaces.file_new_folder(db, control.check_folder(str(b.get("cwd") or ""), settings), b.get("workspace_id"))
            return res
        return await act(do)

    async def api_resume(request: Request):
        sid = request.path_params["sid"]
        adapter = adapter_for(sid)
        if adapter is None:
            return JSONResponse({"error": "No such session."}, 404)
        return await act(control.resume, db, data, tmux, adapter, settings, sid)

    async def api_adopt(request: Request):
        sid = request.path_params["sid"]
        adapter = adapter_for(sid)
        if adapter is None:
            return JSONResponse({"error": "No such session."}, 404)
        return await act(control.adopt, db, data, tmux, adapter, settings, sid)

    async def api_upload(request: Request):
        """One attached file, sent as the raw request body and written to disk as it arrives."""
        try:
            declared = int(request.headers.get("content-length") or 0)
        except ValueError:
            declared = 0
        try:
            inc = await asyncio.to_thread(uploads.Incoming, data, declared)
        except uploads.TooBig as e:
            return JSONResponse({"error": str(e)}, 413)
        except uploads.NoRoom as e:
            return JSONResponse({"error": str(e)}, 507)
        try:
            async for chunk in request.stream():
                await asyncio.to_thread(inc.write, chunk)
            saved = await asyncio.to_thread(inc.finish, unquote(request.headers.get("x-filename", "")))
        except uploads.TooBig as e:
            await asyncio.to_thread(inc.abort)
            return JSONResponse({"error": str(e)}, 413)
        except uploads.NoRoom as e:
            await asyncio.to_thread(inc.abort)
            return JSONResponse({"error": str(e)}, 507)
        except ValueError as e:
            await asyncio.to_thread(inc.abort)
            return JSONResponse({"error": str(e)}, 400)
        except BaseException:              # the browser went away mid-upload: leave nothing behind
            await asyncio.to_thread(inc.abort)
            raise
        return JSONResponse(saved)

    async def api_end(request: Request):
        sid = request.path_params["sid"]
        adapter = adapter_for(sid)
        if adapter is None:
            return JSONResponse({"error": "No such session."}, 404)
        return await act(control.end, db, data, tmux, adapter, sid)

    async def api_reply(request: Request):
        b = await body_of(request)
        sid = request.path_params["sid"]

        def do():
            text, item = str(b.get("text") or ""), None
            if b.get("item") is not None:
                # Asked from a whiteboard line: say which, and where the answer belongs.
                try:
                    it = board.get(db, int(b["item"]))
                except (TypeError, ValueError):
                    raise control.Refused("That is not a whiteboard item.")
                if not text.strip():
                    raise control.Refused("There is nothing to send.")
                item = it["id"]
                text = (f"About whiteboard item {item} ({it['summary']}):\n\n{text.strip()}\n\n"
                        f"Please answer on my whiteboard: {agents.nd_command()} board note \"...\" --follows {item}")
            mid = mail.send(db, sid, text, item_id=item)
            control.log_action(data, f"reply session={sid} message={mid}" + (f" item={item}" if item else ""))
            mail.deliver(db, tmux, adapters)
            row = db.query("SELECT state, note FROM messages WHERE id=?", (mid,))[0]
            return {"message_id": mid, "state": row["state"], "note": row["note"]}
        return await act(do)

    async def api_cancel_message(request: Request):
        ok = await asyncio.to_thread(mail.cancel, db, int(request.path_params["mid"]))
        return JSONResponse({"ok": ok})

    async def api_shown(request: Request):
        # Behind the gate (signed in). The row number is the only input; the file comes from the row.
        got = await asyncio.to_thread(shown.load, db, data, int(request.path_params["pid"]))
        if got is None:
            return JSONResponse({"error": "No such picture."}, 404)
        body, ctype = got
        return Response(body, media_type=ctype, headers={
            "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400",
            "Content-Disposition": "inline", "Content-Security-Policy": "default-src 'none'; sandbox"})

    async def api_shared(request: Request):
        # Behind the gate (signed in). The row number is the only input; the file and its name come from the row.
        got = await asyncio.to_thread(shown.load_doc, db, data, int(request.path_params["did"]))
        if got is None:
            return JSONResponse({"error": "No such document."}, 404)
        body, ctype, kind, name = got
        download = kind == "pdf" or request.query_params.get("download") == "1"   # a PDF is never opened here
        return Response(body, media_type=ctype if download else "text/plain; charset=utf-8", headers={
            "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400",
            "Content-Disposition": f'attachment; filename="{name}"' if download else "inline",
            "Content-Security-Policy": "default-src 'none'; sandbox"})

    async def api_media(request: Request):
        # Behind the gate (signed in). The row number is the only input; the file, its type and name come from the
        # row, and its bytes are proven before they are served. Ranges are honoured, so video can seek.
        got = await asyncio.to_thread(shown.media_path, db, data, int(request.path_params["mid"]))
        if got is None:
            return JSONResponse({"error": "No such file."}, 404)
        path, ctype, kind, name = got
        download = kind == "file" or request.query_params.get("download") == "1"
        return FileResponse(path, media_type=ctype, filename=name if download else None,
                            content_disposition_type="attachment" if download else "inline", headers={
                                "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400",
                                "Content-Security-Policy": "default-src 'none'; sandbox"})

    async def api_files(request: Request):
        return JSONResponse({"files": await asyncio.to_thread(shown.all_files, db, ws_param(request))})

    async def api_turns(request: Request):
        sid = request.path_params["sid"]
        def fresh():
            # Read whatever the session has written since the last pass, so the view is current.
            row = db.query("SELECT agent, transcript_path FROM sessions WHERE session_id=? AND status='live'", (sid,))
            if row and row[0]["transcript_path"] and row[0]["agent"] in adapters:
                try:
                    importer.import_file(db, adapters[row[0]["agent"]], Path(row[0]["transcript_path"]))
                except Exception:
                    log.exception("could not refresh the transcript")
            d = queries.conversation(db, sid, _int(request, "limit", 30), _int(request, "before", 0))
            if d:
                mark_managed([d["session"]])
                from . import guard           # the Interact window's "Lift its starting limits" reads this
                d["session"]["limits"] = guard.limit_groups(db, sid, data)
                d["session"]["tier_info"] = tier_info(sid, d["session"]["agent"])
                d["shown"] = shown.for_session(db, sid)
                d["shared"] = shown.docs_for_session(db, sid)
                d["media"] = shown.media_for_session(db, sid)
            return d
        d = await asyncio.to_thread(fresh)
        if d is None:
            return JSONResponse({"error": "No such session."}, 404)
        d["pending"] = mail.pending(db, sid)
        return JSONResponse(d)

    async def api_plans(request: Request):
        if request.method == "GET":
            return JSONResponse({"plans": queries.plans(db, ws_param(request))})
        b = await body_of(request)

        def add():
            name = " ".join(str(b.get("name") or "").split())[:control.MAX_NAME_CHARS]
            if not name:
                raise control.Refused("Give the card a name.")
            cwd = control.check_folder(str(b.get("cwd") or ""), settings)
            with db as conn:
                cur = conn.execute(
                    "INSERT INTO plans(name, cwd, prompt, model, effort, agent_name, created_at, tier)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    (name, cwd, (str(b.get("prompt") or "").strip() or None), b.get("model") or None,
                     b.get("effort") or None, b.get("agent_name") or None, ledger_now(), _tier_of(b)))
            workspaces.file_new_folder(db, cwd, b.get("workspace_id"))
            return {"id": cur.lastrowid}
        return await act(add)

    async def api_plan(request: Request):
        pid = int(request.path_params["pid"])
        rows = db.query("SELECT * FROM plans WHERE id=? AND started_session_id IS NULL", (pid,))
        if not rows:
            return JSONResponse({"error": "That card is gone."}, 404)
        p = rows[0]
        if request.method == "DELETE":
            with db as conn:
                conn.execute("DELETE FROM plans WHERE id=?", (pid,))
            return JSONResponse({"ok": True})

        def start():
            adapter = next(iter(adapters.values()))
            res = control.launch(db, data, tmux, adapter, settings, cwd=p["cwd"], name=p["name"], prompt=p["prompt"],
                                 model=p["model"], effort=p["effort"], agent_name=p["agent_name"], tier=p["tier"],
                                 role="project")   # its picked tier, else the project's or the role's
            with db as conn:
                conn.execute("UPDATE plans SET started_session_id=? WHERE id=?", (res["session_id"], pid))
            return res
        return await act(start)

    async def api_archive(request: Request):
        with db as conn:
            n = conn.execute("UPDATE sessions SET archived=1 WHERE session_id=? AND status NOT IN ('live','starting')",
                             (request.path_params["sid"],)).rowcount
        return JSONResponse({"ok": bool(n)} if n else {"error": "Only a session that has ended can be filed."},
                            200 if n else 409)

    async def ws_term(websocket):
        """The in-page terminal. The HTTP gate does not cover WebSockets, so check here."""
        origin = websocket.headers.get("origin") or ""
        host = websocket.headers.get("x-forwarded-host") or websocket.headers.get("host") or ""
        token = websocket.cookies.get(auth.COOKIE)
        if not host_allowed(websocket.headers) or urlparse(origin).netloc != host or not auth.check_session(db, token):
            await websocket.close(code=4401)
            return
        sid = websocket.path_params["sid"]
        read_only = websocket.query_params.get("mode") == "ro"
        try:
            adapter = adapter_for(sid)
            if adapter is None:
                raise control.Refused("There is no such session.")
            _, pane = await asyncio.to_thread(control.prove, db, tmux, adapter, sid)
        except control.Refused as e:
            await websocket.accept()
            await websocket.send_text(json.dumps({"error": str(e)}))
            await websocket.close(code=4409)
            return
        await websocket.accept()
        control.log_action(data, f"terminal {'view' if read_only else 'attach'} session={sid}")
        await term.bridge(websocket, tmux.attach_argv(pane.session, read_only), read_only,
                          still_allowed=lambda: auth.check_session(db, token))

    async def api_looks(request: Request):
        b = await body_of(request)
        return await act(looks.choose, db, str(b.get("key") or ""), str(b.get("look") or ""))

    async def api_updates(request: Request):
        if request.method == "GET":
            return JSONResponse(await asyncio.to_thread(updates.view, db, adapters, tmux))
        b = await body_of(request)
        if b.get("action") == "move":      # the owner's button: move idle sessions that are behind, now
            return await act(lambda: updates.move_stale(db, data, tmux, adapters, settings, limit=20))
        if b.get("action") == "run":
            j = updates.job(db)
            if j is None:
                return JSONResponse({"error": "Turn on Claude Code updates first."}, 409)
            return await act(lambda: {"run": updates.fire(db, adapters, j, __import__("time").time())})
        return JSONResponse({"error": "Unknown action."}, 409)

    async def api_screen(request: Request):
        return JSONResponse(await asyncio.to_thread(screen.status, clock.get(db, "host_screen") == "1"))

    async def ws_screen(websocket):
        """The host screen. Same gate as the terminal, plus the owner's Admin switch."""
        origin = websocket.headers.get("origin") or ""
        host = websocket.headers.get("x-forwarded-host") or websocket.headers.get("host") or ""
        token = websocket.cookies.get(auth.COOKIE)
        if not host_allowed(websocket.headers) or urlparse(origin).netloc != host or not auth.check_session(db, token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        try:
            if clock.get(db, "host_screen") != "1":
                raise control.Refused("The host screen is off. Turn it on in Admin, Host screen.")
            proc, sock = await asyncio.to_thread(screen.start, data)
        except control.Refused as e:
            await websocket.send_text(json.dumps({"error": str(e)}))
            await websocket.close(code=4409)
            return
        control.log_action(data, f"host screen open pid={proc.pid}")
        try:
            await screen.bridge(websocket, sock, still_allowed=lambda: auth.check_session(db, token)
                                and clock.get(db, "host_screen") == "1")
        finally:
            await asyncio.to_thread(screen.stop, proc, sock)
            control.log_action(data, f"host screen closed pid={proc.pid}")
            try:
                await websocket.close()
            except Exception:
                pass

    async def api_projects(request: Request):
        if request.method == "GET":
            return JSONResponse({"projects": await asyncio.to_thread(queries.projects, db, ws_param(request))})
        b = await body_of(request)

        def create():
            note = cards._clean_note(b.get("note"))       # refused before any folder is made
            r = workspaces.create_project(db, data, settings, b.get("workspace_id"), path=b.get("path"),
                                          parent=b.get("parent"), folder=b.get("folder"), name=b.get("name"))
            if note:
                cards.save_note(db, data, r["cwd"], note)
            return r
        return await act(create)

    def agent_models() -> dict:
        """What a model of the owner's own can be, per agent (Admin, Models; a project's card): the models and effort
        levels it lists, Claude Code's aliases too, each model's name (`labels`) and, for an agent that lists them per
        model (Grok), the efforts each takes (`per_model`) and its own default (`default_effort`). The page offers
        only these, in dropdowns; `models` empty means the list could not be read."""
        out = {}
        for n, a in adapters.items():
            ms = a.models() or []
            if n == "claude":       # its own names (Opus 5.6), its aliases first: they follow each new release
                labels = {m["id"]: tiers._pretty(m["id"]) for m in ms}
                labels.update({x: "Always the newest " + x.capitalize() for x in tiers.CLAUDE_ALIASES})
                ids = list(tiers.CLAUDE_ALIASES) + [m["id"] for m in ms]
            else:
                labels, ids = {m["id"]: m.get("label") or m["id"] for m in ms}, [m["id"] for m in ms]
            row = {"models": ids, "labels": labels, "efforts": a.efforts() or []}
            if hasattr(a, "efforts_for"):
                row["per_model"] = {m["id"]: tiers.model_efforts(a, m["id"]) or [] for m in ms}
                row["default_effort"] = {m["id"]: a.effort_default(m["id"]) for m in ms} if hasattr(a, "effort_default") else {}
            out[n] = row
        return out

    async def api_agent_models(request: Request):
        """Each agent's models and effort levels, read when a project card's Model… opens (never with the card: Claude
        Code's levels come from `claude --help`, which can take seconds until cached)."""
        return JSONResponse(await asyncio.to_thread(agent_models))

    async def api_project_card(request: Request):
        cwd = request.query_params.get("cwd", "") if request.method == "GET" else None
        if request.method == "GET":
            def read():
                c = cards.card(db, cwd=cwd)
                a = adapters.get(c.get("primary") or "claude")       # what Default starts this project's agent on
                c["tier_default"] = tiers.default_shown(db, c.get("primary") or "claude", a, cwd=c["cwd"]) if a else None
                # what each tier runs each agent on, for its chip's title: "claude: claude-opus-5-6 high; grok: grok-4.7"
                tables = tiers.describe(tiers.effective(db, settings.tiers)[0])["tables"]
                c["tier_lines"] = {t: "; ".join(f"{p}: {tb[t]}" for p, tb in tables.items() if tb.get(t))
                                   for t in tiers.TIERS}
                return {"card": c}
            return await act(read)
        b = await body_of(request)
        return await act(cards.save_note, db, data, str(b.get("cwd") or ""), b.get("note"))

    async def api_project_agents(request: Request):
        """The owner allows agents besides Claude Code in one project (allow.py). The page is its only writer."""
        b = await body_of(request)
        if "primary" in b:
            return await act(allow.set_primary, db, data, str(b.get("cwd") or ""), b.get("primary"))
        if "reviewer" in b:
            return await act(allow.set_reviewer, db, data, str(b.get("cwd") or ""), b.get("reviewer") or None)
        return await act(allow.save, db, data, str(b.get("cwd") or ""), b.get("agents"))

    async def api_project_tier(request: Request):
        """The owner's tier for new sessions in one project (tiers.py). The page is its only writer."""
        b = await body_of(request)
        return await act(tiers.save_project_tier, db, data, str(b.get("cwd") or ""), b.get("tier") or None,
                         adapters=adapters)

    async def api_models(request: Request):
        """Admin, Models: the tier tables, the roles and the review settings (tiers.py). The page is the only writer:
        a tier spends the owner's plan. What is saved lies over config.toml and applies at once."""
        if request.method == "POST":
            b = await body_of(request)

            def save():
                before = tiers.effective(db, settings.tiers)[0]
                out = tiers.save_settings(db, data, {} if b.get("reset") else b.get("settings"), settings.tiers,
                                          settings.tiers_error, adapters=adapters)
                # a desk is only ever resumed: a changed choice for its role marks it to move once its turn is over.
                # The save has stood by now, so anything failing here is said, never an error for the page
                try:
                    desks = tiers.move_desks(db, data, tmux, adapters, settings, before, time.time())
                except Exception as e:
                    desks = [f"The desks were not marked to move ({type(e).__name__}); each desk's Tier button can."]
                return {**out, "desks": desks}
            return await act(save)
        def read():
            cfg, unused = tiers.overlay(settings.tiers, tiers.page_settings(db))
            err = tiers.unused_words(unused)
            claude = adapters.get("claude")
            return {"in_force": tiers.describe(cfg), "base": tiers.describe(settings.tiers),
                    "saved": tiers.page_settings(db), "unused": unused,
                    "defaults": {n: tiers.default_shown(db, n, a) for n, a in adapters.items()},
                    "claude_default": claude_default.view(db, claude) if claude else None,
                    "role_defaults": tiers.role_defaults(db, adapters),
                    "save_refused": tiers.CONFIG_FIRST if settings.tiers_error else None, "error": " ".join(x for x in (settings.tiers_error, err) if x) or None,
                    "problems": tiers.problems(cfg, claude) if claude else [], "agents": list(adapters),
                    "tiers": list(tiers.TIERS), "roles": [{"role": r, "words": tiers.ROLE_WORDS[r]} for r in tiers.ROLES],
                    "claude_models": [m["id"] for m in claude.models()] + list(tiers.CLAUDE_ALIASES) if claude else [],
                    "claude_efforts": claude.efforts() if claude else [],
                    "agent_models": agent_models(),
                    "news_picked": news.view(db).get("picked") and news.model(db)}
        return JSONResponse(await asyncio.to_thread(read))

    async def api_claude_default(request: Request):
        """Claude Code's own default model, the `model` line in its settings.json (claude_default.py, owner item
        725). The page is the only writer: it changes the owner's own Claude Code settings."""
        claude = adapters.get("claude")
        if not claude:
            return JSONResponse({"error": "Claude Code is not set up here."}, 409)
        b = await body_of(request)
        if b.get("undo") is True:
            return await act(claude_default.undo, db, data, claude)
        return await act(claude_default.set_model, db, data, claude, b.get("model"))

    async def api_project_upkeep(request: Request):
        """The owner's weekly upkeep for one project (upkeep.py). The page is its only writer."""
        b = await body_of(request)
        return await act(upkeep.save, db, data, str(b.get("cwd") or ""), b.get("routines"), b.get("day"))

    async def api_second_agents(request: Request):
        """Admin, Agents: each second agent's install, budget, spend and settings. Budget changes are the owner's."""
        if request.method == "POST":
            b = await body_of(request)
            agent = str(b.get("agent") or "")
            if agent not in registry.known() or agent == "claude":
                return JSONResponse({"error": "No such agent."}, 400)
            if b.get("carry_on") is True:
                return await act(budget.carry_on, db, agent)
            if "mode" in b:
                return await act(budget.set_mode, db, agent, b.get("mode"))
            if agent == "grok" and ("review_budget" in b or "review_cap" in b):   # owner item 801
                return await act(grokcost.save, db, budget_usd=b.get("review_budget"), cap_usd=b.get("review_cap"))
            return await act(budget.set_budget, db, agent, b.get("usd"))

        def build():
            out = []
            for name, row in registry.known().items():
                if name == "claude":
                    continue
                a = adapters.get(name)
                exe = a.executable() if a is not None and hasattr(a, "executable") else None
                compat = None
                cfg = getattr(a, "config_dir", None)
                if cfg is not None:
                    import tomllib
                    try:
                        with open(Path(cfg) / "config.toml", "rb") as f:
                            c = tomllib.load(f).get("compat", {}).get("claude", {})
                        compat = {k: c.get(k) for k in ("hooks", "skills", "settings") if k in c}
                    except (OSError, ValueError):
                        compat = None
                allowed = sum(1 for r in db.query("SELECT cwd FROM projects WHERE agents IS NOT NULL")
                              if name in allow.allowed(db, r["cwd"]))
                out.append({"agent": name, "display": row.get("display", name), "vendor": row.get("vendor"),
                            "enabled": bool(row.get("enabled", True)), "installed": bool(exe), "path": exe,
                            "budget": budget.status(db, name), "compat_claude": compat, "projects": allowed,
                            "claude_extras": grok_adapter.claude_extras() if name == "grok" else [],
                            "permission_mode": settings.grok_permission_mode if name == "grok" else None,
                            "deny": list(settings.grok_deny) if name == "grok" else [],
                            "reviews": grokcost.view(db) if name == "grok" else None})
            return {"agents": out}
        return JSONResponse(await asyncio.to_thread(build))

    async def api_project_move(request: Request):
        b = await body_of(request)
        return await act(workspaces.assign_project, db, data, str(b.get("cwd") or ""), b.get("workspace_id"))

    async def api_session_standing(request: Request):
        """Make a session a desk (brought back after a reboot) or stop it being one."""
        sid = request.path_params["sid"]
        b = await body_of(request)

        def do():
            rows = db.query("SELECT * FROM sessions WHERE session_id=?", (sid,))
            if not rows:
                raise control.Refused("There is no such session.")
            s = rows[0]
            if not b.get("on"):
                standing.remove(db, s["agent_session_id"])
                control.log_action(data, f"desk removed session={s['agent_session_id']}")
                return {"standing": False}
            if not s["cwd"] or not os.path.isdir(s["cwd"]):
                raise control.Refused("That session's folder is gone, so it cannot be brought back.")
            from . import reviewq
            if reviewq.owns(db, sid):
                raise control.Refused("The review queue still runs this review: it ends it and removes its folder once "
                                      "the review is in, so it cannot be kept at a desk.")
            if db.query("SELECT 1 FROM job_runs WHERE session_id=? AND status='running'", (sid,)):
                raise control.Refused("The night shift still runs this task: it ends it once the task is done, so it "
                                      "cannot be kept at a desk yet.")
            base = (s["name"] if s["name_source"] == "user" and s["name"] else None) or os.path.basename(s["cwd"].rstrip("/"))
            taken = {r["name"].lower() for r in standing.rows(db) if r["agent_session_id"] != s["agent_session_id"]}
            name, n = " ".join(base.split())[:40] or "desk", 2
            while name.lower() in taken:
                name, n = f"{base[:36]} {n}", n + 1
            try:
                lifted = standing.add(db, s["agent"], s["agent_session_id"], name, s["cwd"], by_owner=True)  # signed in
            except ValueError as e:
                raise control.Refused(str(e))
            control.log_action(data, f"desk added session={s['agent_session_id']} name={name!r}"
                                     + (" (its launch's limits lifted by the owner on the page)" if lifted else ""))
            # the limits go at its next start: a running session keeps the arguments it was started with
            return {"standing": True, "name": name,
                    "limits": ("next_start" if s["status"] in ("live", "starting") else "lifted") if lifted else None}
        return await act(do)

    async def api_session_workspace(request: Request):
        b = await body_of(request)
        return await act(workspaces.assign_session, db, data, request.path_params["sid"], b.get("workspace_id"))

    async def api_messages(request: Request):
        p = request.query_params
        return JSONResponse(await asyncio.to_thread(mail.log, db, kind=p.get("kind", ""), q=p.get("q", ""),
                                                    limit=_int(request, "limit", 200)))

    async def api_broadcast(request: Request):
        b = await body_of(request)

        def do():
            text = str(b.get("text") or "").strip()
            ids = [str(x) for x in (b.get("sessions") or []) if x]
            if not ids:
                raise control.Refused("Tick at least one session.")
            if not text:
                raise control.Refused("There is nothing to send.")
            sent = [mail.send(db, sid, text, kind="broadcast") for sid in ids]
            control.log_action(data, f"broadcast to {len(sent)} sessions")
            mail.deliver(db, tmux, adapters)
            return {"queued": len(sent)}
        return await act(do)

    async def api_agents(request: Request):
        claude = adapters.get("claude")
        if claude is None:
            return JSONResponse({"error": "Claude Code is not set up on this machine."}, 409)
        if request.method == "GET":
            def build():
                installed = claude.named_agents()
                desks = {r["role"]: r["name"] for r in standing.rows(db) if r["role"]}
                return {"templates": agents.templates(), "installed": installed, "desks": desks,
                        "folder": str(agents.agents_dir(claude)), "office": str(agents.office_dir())}
            return JSONResponse(await asyncio.to_thread(build))
        b = await body_of(request)
        return await act(agents.install, claude, str(b.get("template") or ""), b.get("name") or None)

    async def api_desk_call(request: Request):
        b = await body_of(request)
        fn = agents.call_in if b.get("install") is True else agents.call     # Call the chief: install it if missing
        return await act(fn, db, data, tmux, adapters["claude"], settings, request.path_params["role"])

    async def api_board(request: Request):
        ws = ws_param(request)

        def build():
            q = request.query_params
            out = board.view(db, ws, q.get("day") or None)
            try:
                out["done_range"] = board.done_lines(db, ws, q.get("done_from") or None, q.get("done_to") or None)
            except control.Refused:          # a badly formed day: today's
                out["done_range"] = board.done_lines(db, ws)
            out["folds"] = prefs.folds(db)
            rows = releases.pending(db)
            out["unreleased"] = [r for r in rows if ws is None or (ws == "none" and r["workspace_id"] is None)
                                 or (ws not in (None, "none") and str(r["workspace_id"]) == str(ws))]
            return out
        return JSONResponse(await asyncio.to_thread(build))

    async def api_board_fold(request: Request):
        """The owner folds or opens a board section; remembered for every tab and device."""
        b = await body_of(request)

        def do():
            try:
                return {"folds": prefs.save_fold(db, b.get("section"), b.get("folded"))}
            except ValueError as e:
                raise control.Refused(f"That section cannot be folded ({e}).")
        return await act(do)

    async def api_board_search(request: Request):
        return JSONResponse(await asyncio.to_thread(board.search, db, request.query_params.get("q", "")[:200], ws_param(request)))

    async def api_press(request: Request):
        b = await body_of(request)
        item = request.path_params["iid"]

        def do():
            out = board.press(db, item, str(b.get("action") or ""), text=b.get("text"), later=b.get("later"))
            control.log_action(data, f"press item={item} action={out['action']}")
            mail.deliver(db, tmux, adapters)
            return out
        return await act(do)

    async def api_screen_done(request: Request):
        # Not a press: the owner's own word to the asking session, like CHAT's "Ask <session>".
        item = request.path_params["iid"]

        def do():
            out = board.screen_done(db, item)
            control.log_action(data, f"screen done item={item} told={','.join(out['told'])}")
            mail.deliver(db, tmux, adapters)
            return out
        return await act(do)

    async def api_read(request: Request):
        b = await body_of(request)
        return await act(board.set_read, db, request.path_params["iid"], bool(b.get("read")))

    async def api_poke(request: Request):
        def do():
            chief = board.chief_session(db)
            if chief is None:
                raise control.Refused("No chief has a desk yet. Install it in Admin, then call it in from the office.")
            mail.send(db, chief, "The owner poked you. Look over the whiteboard and the sessions, bring it up to date, "
                      "and tell them in one line what needs them.", sender="board", kind="board")
            mail.deliver(db, tmux, adapters)
            return {}
        return await act(do)

    async def api_clock(request: Request):
        if request.method == "GET":
            return JSONResponse(await asyncio.to_thread(clock.overview, db))
        b = await body_of(request)

        def update():
            out = {"settings": clock.update_settings(db, b), "switches": clock.switches(db)}
            clock.write_switch_file(db, data)   # sessions hear about it at their next prompt
            control.log_action(data, f"clock settings {b}")
            return out
        return await act(update)

    async def api_jobs(request: Request):
        b = await body_of(request)

        def add():
            once_at = None
            if b.get("in_minutes"):
                once_at = time.time() + float(b["in_minutes"]) * 60
            elif b.get("once_at"):
                once_at = float(b["once_at"])
            jid = clock.add_job(db, name=b.get("name"), kind=str(b.get("kind") or ""), by="owner", target=b.get("target"),
                                text=b.get("text"), sched=str(b.get("sched") or "manual"), at_time=b.get("at_time"),
                                days=b.get("days"), every_min=b.get("every_min"), once_at=once_at,
                                night_ok=bool(b.get("night_ok")), model=b.get("model") or None,
                                effort=b.get("effort") or None, tier=_tier_of(b), settings_=settings)
            control.log_action(data, f"routine added id={jid} kind={b.get('kind')}")
            return {"id": jid}
        return await act(add)

    async def api_job(request: Request):
        jid = request.path_params["jid"]
        b = await body_of(request)

        def do():
            what = b.get("action")
            if what == "run":
                job = clock.get_job(db, jid)
                rid = clock.fire(db, data, tmux, adapters, settings, job)
                r = db.query("SELECT status, result FROM job_runs WHERE id=?", (rid,))[0]
                return {"status": r["status"], "result": r["result"]}
            if what in ("pause", "resume"):
                clock.set_enabled(db, jid, what == "resume")
                return {}
            if what == "delete":
                clock.remove_job(db, jid)
                return {}
            raise control.Refused("Unknown action.")
        control.log_action(data, f"routine {jid} {b.get('action')}")
        return await act(do)

    async def api_workspaces(request: Request):
        if request.method == "GET":
            return JSONResponse(await asyncio.to_thread(workspaces.overview, db, True))
        b = await body_of(request)
        return await act(workspaces.create, db, b.get("name"), b.get("colour"))

    async def api_workspace(request: Request):
        wid = request.path_params["wid"]
        b = await body_of(request)
        if b.get("delete"):
            return await act(workspaces.delete, db, wid)
        if b.get("move"):
            return await act(workspaces.move, db, wid, int(b["move"]))
        return await act(workspaces.update, db, wid, name=b.get("name"), colour=b.get("colour"),
                         archived=b.get("archived"), allow_push=b.get("allow_push"), private=b.get("private"))

    async def api_heatmap(request: Request):
        year = _int(request, "year", time.localtime().tm_year)
        return JSONResponse(await asyncio.to_thread(queries.heatmap, db, year, ws_param(request),
                                                    request.query_params.get("q", "")[:200]))

    async def api_tokens(request: Request):
        def build():
            agents = [{"name": n, "display": r.get("display", n), "usage": readings.usage(db, n)}
                      for n, r in registry.rows().items()]
            return {"weeks": queries.token_weeks(db, _int(request, "weeks", 12), ws_param(request)), "agents": agents}
        return JSONResponse(await asyncio.to_thread(build))

    agents_mod = agents

    def routines_light():
        o = clock.overview(db)
        return {"healthy": o["healthy"], "total": o["total"], "bad": o["bad"]}

    def shell(ws=None):
        """Everything the page frame needs in one small answer."""
        agents = [{"name": name, "display": row.get("display", name),
                   "short": row.get("display_short", name.upper()), "usage": readings.usage(db, name),
                   # a second agent has no status line: its own per-turn totals instead (budget.totals)
                   # Grok's from its own records when there are any (grokcost: every Grok turn on this machine)
                   **({"totals": (grokcost.totals(db) if name == "grok" else None) or budget.totals(db, name)}
                      if name != "claude" else {})}
                  for name, row in registry.rows().items()]
        claude = adapters.get("claude")
        office = agents_mod.desks(db, claude, ws) if claude else queries.office(db, ws)
        live = queries.live_summary(db, ws)
        floor.enrich(db, live["live"])          # heartbeat and current action, for the lit building
        looks.for_live(db, live["live"])        # each project's 8-bit animation
        return {**live, "agents": agents, "office": office, "waiting": board.waiting_count(db),
                "switches": clock.switches(db), "routines": routines_light(),
                **workspaces.overview(db)}

    async def api_shell(request: Request):
        return JSONResponse(await asyncio.to_thread(shell, ws_param(request)))

    async def api_standing(request: Request):
        return JSONResponse({"standing": [dict(r) for r in standing.rows(db)]})

    async def sw(request):
        # The service worker must be served from the root to cover the whole page. It holds no data.
        return FileResponse(WEB / "sw.js", media_type="text/javascript",
                            headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})

    async def api_notify(request: Request):
        def build():
            return {"public_key": webpush.public_key(data), "devices": webpush.devices(db),
                    "ntfy_url": ntfy_channel.topic_url(db), "recent": notify.recent(db, 10),
                    "quiet_now": notify.quiet(db)}
        return JSONResponse(await asyncio.to_thread(build))

    async def api_notify_subscribe(request: Request):
        b = await body_of(request)

        def do():
            try:
                sid = webpush.subscribe(db, b.get("subscription") or {}, str(b.get("device") or "a browser"))
            except ValueError as e:
                raise control.Refused(str(e))
            notify.remember_origin(db, request.headers.get("origin"))
            control.log_action(data, f"push subscribe id={sid}")
            return {"id": sid}
        return await act(do)

    async def api_notify_unsubscribe(request: Request):
        b = await body_of(request)

        def do():
            webpush.unsubscribe(db, sid=int(b["id"]) if str(b.get("id") or "").isdigit() else None,
                                endpoint=b.get("endpoint") or None)
            control.log_action(data, "push unsubscribe")
        return await act(do)

    async def api_notify_test(request: Request):
        def do():
            notify.remember_origin(db, request.headers.get("origin"))
            out = notify.send(db, "Nightdesk test", "Notifications reach this device.", "/#chief", tag="test")
            if not out["channels"]:
                raise control.Refused("No channel is set up yet. Turn on notifications on a device first.")
            return out
        return await act(do)

    async def api_notify_ntfy(request: Request):
        b = await body_of(request)

        def do():
            url = str(b.get("url") or "").strip()
            if url and not ntfy_channel.valid_url(url):
                raise control.Refused("Give the full https address of an ntfy topic, like https://ntfy.sh/a-long-random-name.")
            clock.put(db, "ntfy_url", url)
            control.log_action(data, "ntfy " + ("set" if url else "cleared"))
        return await act(do)

    async def api_look(request: Request):
        """The owner's theme choice, shared by every tab and device (signed in, like every other setting)."""
        if request.method == "GET":
            return JSONResponse(await asyncio.to_thread(prefs.look, db))
        b = await body_of(request)

        def do():
            try:
                return {"look": prefs.save(db, b)}
            except ValueError:
                raise control.Refused("That is not a theme setting.")
        return await act(do)

    async def api_news(request: Request):
        if request.method == "GET":
            return JSONResponse(await asyncio.to_thread(news.view, db))
        b = await body_of(request)

        def do():
            out = news.update(db, topics_=b.get("topics"), at_time=b.get("at_time"), days=b.get("days"), model_=b.get("model"))
            control.log_action(data, "morning brief settings")
            return out
        return await act(do)

    async def api_keys(request: Request):
        """The owner answers a session's on-screen question, one key at a time."""
        sid = request.path_params["sid"]
        b = await body_of(request)

        def do():
            adapter = adapter_for(sid)
            if adapter is None:
                raise control.Refused("There is no such session.")
            key = str(b.get("key") or "")
            out = prompts.press(db, tmux, adapter, sid, key, str(b.get("seen") or ""))
            control.log_action(data, f"key {key} session={sid}")
            return out
        return await act(do)

    async def api_plugins(request: Request):
        claude = adapters.get("claude")
        if claude is None:
            return JSONResponse({"error": "Claude Code is not set up on this machine."}, 409)
        sid = request.query_params.get("sid") or None
        if request.method == "GET":
            return JSONResponse(await asyncio.to_thread(plugins.view, db, claude, sid, request.query_params.get("q", ""),
                                                        request.query_params.get("fresh") == "1"))
        b = await body_of(request)

        def do():
            if b.get("action") == "reload":
                out = plugins.reload(db, tmux, claude, str(b.get("sid") or ""))
            elif b.get("action") == "setup":
                out = plugins.set_up(db, tmux, claude, str(b.get("sid") or ""), str(b.get("plugin") or ""))
            else:
                out = plugins.act(db, claude, b.get("sid") or None, str(b.get("action") or ""),
                                  str(b.get("plugin") or ""), str(b.get("scope") or ""))
            control.log_action(data, f"plugin {b.get('action')} {b.get('plugin', '')} scope={b.get('scope', '')} sid={b.get('sid', '')}")
            return out
        return await act(do)

    async def api_question(request: Request):
        """Read a multiple-choice question's tabs from the screen, so the page can show a form."""
        sid = request.path_params["sid"]
        b = await body_of(request)

        def do():
            adapter = adapter_for(sid)
            if adapter is None:
                raise control.Refused("There is no such session.")
            return prompts.scan(db, tmux, adapter, sid, str(b.get("seen") or ""))
        return await act(do)

    async def api_answer(request: Request):
        """The owner answers a session's multiple-choice question as a form."""
        sid = request.path_params["sid"]
        b = await body_of(request)

        def do():
            adapter = adapter_for(sid)
            if adapter is None:
                raise control.Refused("There is no such session.")
            out = prompts.answer(db, tmux, adapter, sid, b.get("answers"), str(b.get("seen") or ""))
            control.log_action(data, f"answered question session={sid} {out['submitted']}")
            return out
        return await act(do)

    async def api_registers(request: Request):
        if request.method == "GET":
            def build():
                if request.query_params.get("fresh") == "1":
                    registers.refresh(db, force=True)
                return registers.view(db, ws_param(request))
            return JSONResponse(await asyncio.to_thread(build))
        b = await body_of(request)

        def do():
            kind = b.get("kind") if b.get("kind") in ("decision", "chat") else "action"
            out = registers.answer(db, str(b.get("repo") or ""), int(b.get("issue") or 0), str(b.get("item") or ""),
                                   str(b.get("text") or ""), kind)
            control.log_action(data, f"register {kind} {b.get('repo')}#{b.get('issue')} {b.get('item')} -> {out['to']}")
            mail.deliver(db, tmux, adapters)
            return out
        return await act(do)

    async def api_quick(request: Request):
        b = await body_of(request)
        return await act(quick.ask, adapters["claude"], data, b.get("messages"), None, db)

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
        Route("/api/projects", api_projects, methods=["GET", "POST"]),
        Route("/api/projects/move", api_project_move, methods=["POST"]),
        Route("/api/projects/card", api_project_card, methods=["GET", "POST"]),
        Route("/api/projects/agents", api_project_agents, methods=["POST"]),
        Route("/api/projects/upkeep", api_project_upkeep, methods=["POST"]),
        Route("/api/projects/tier", api_project_tier, methods=["POST"]),
        Route("/api/models", api_models, methods=["GET", "POST"]),
        Route("/api/models/agents", api_agent_models, methods=["GET"]),
        Route("/api/models/claude-default", api_claude_default, methods=["POST"]),
        Route("/api/agents/second", api_second_agents, methods=["GET", "POST"]),
        Route("/api/workspaces", api_workspaces, methods=["GET", "POST"]),
        Route("/api/messages", api_messages),
        Route("/api/board", api_board),
        Route("/api/board/search", api_board_search),
        Route("/api/board/fold", api_board_fold, methods=["POST"]),
        Route("/api/clock", api_clock, methods=["GET", "POST"]),
        Route("/api/jobs", api_jobs, methods=["POST"]),
        Route("/api/jobs/{jid:int}", api_job, methods=["POST"]),
        Route("/api/board/poke", api_poke, methods=["POST"]),
        Route("/api/items/{iid:int}/press", api_press, methods=["POST"]),
        Route("/api/items/{iid:int}/read", api_read, methods=["POST"]),
        Route("/api/items/{iid:int}/screen-done", api_screen_done, methods=["POST"]),
        Route("/api/broadcast", api_broadcast, methods=["POST"]),
        Route("/api/agents", api_agents, methods=["GET", "POST"]),
        Route("/api/desks/{role}/call", api_desk_call, methods=["POST"]),
        Route("/api/workspaces/{wid:int}", api_workspace, methods=["POST"]),
        Route("/api/sessions/{sid}/workspace", api_session_workspace, methods=["POST"]),
        Route("/api/sessions/{sid}/standing", api_session_standing, methods=["POST"]),
        Route("/api/sessions/{sid}/lift-limits", api_session_lift_limits, methods=["POST"]),
        Route("/api/sessions/{sid}/tier", api_session_tier, methods=["POST"]),
        Route("/api/heatmap", api_heatmap),
        Route("/api/tokens", api_tokens),
        Route("/api/options", api_options),
        Route("/api/launch", api_launch, methods=["POST"]),
        Route("/api/plans", api_plans, methods=["GET", "POST"]),
        Route("/api/plans/{pid:int}", api_plan, methods=["POST", "DELETE"]),
        Route("/api/sessions/{sid}/resume", api_resume, methods=["POST"]),
        Route("/api/sessions/{sid}/end", api_end, methods=["POST"]),
        Route("/api/sessions/{sid}/adopt", api_adopt, methods=["POST"]),
        Route("/api/uploads", api_upload, methods=["POST"]),
        Route("/api/shown/{pid:int}", api_shown),
        Route("/api/shared/{did:int}", api_shared),
        Route("/api/media/{mid:int}", api_media),
        Route("/api/files", api_files),
        Route("/api/sessions/{sid}/reply", api_reply, methods=["POST"]),
        Route("/api/sessions/{sid}/archive", api_archive, methods=["POST"]),
        Route("/api/sessions/{sid}/turns", api_turns),
        Route("/api/messages/{mid:int}/cancel", api_cancel_message, methods=["POST"]),
        WebSocketRoute("/ws/term/{sid}", ws_term),
        WebSocketRoute("/ws/screen", ws_screen),
        Route("/api/screen", api_screen),
        Route("/api/looks", api_looks, methods=["POST"]),
        Route("/api/updates", api_updates, methods=["GET", "POST"]),
        Route("/api/standing", api_standing),
        Route("/api/health", api_health),
        Route("/sw.js", sw),
        Route("/api/look", api_look, methods=["GET", "POST"]),
        Route("/api/notify", api_notify),
        Route("/api/notify/subscribe", api_notify_subscribe, methods=["POST"]),
        Route("/api/notify/unsubscribe", api_notify_unsubscribe, methods=["POST"]),
        Route("/api/notify/test", api_notify_test, methods=["POST"]),
        Route("/api/notify/ntfy", api_notify_ntfy, methods=["POST"]),
        Route("/api/quick", api_quick, methods=["POST"]),
        Route("/api/plugins", api_plugins, methods=["GET", "POST"]),
        Route("/api/registers", api_registers, methods=["GET", "POST"]),
        Route("/api/sessions/{sid}/keys", api_keys, methods=["POST"]),
        Route("/api/sessions/{sid}/answer", api_answer, methods=["POST"]),
        Route("/api/sessions/{sid}/question", api_question, methods=["POST"]),
        Route("/api/news", api_news, methods=["GET", "POST"]),
        Mount("/static", StaticFiles(directory=WEB / "static"), name="static"),
    ]
    return Starlette(routes=routes, lifespan=lifespan,
                     middleware=[Middleware(BaseHTTPMiddleware, dispatch=gate)])
