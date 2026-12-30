import unittest

from starlette.testclient import TestClient

from nightdesk import auth, ledger
from nightdesk.server import create_app
from tests.util import TempCase, event

ORIGIN = {"origin": "http://localhost"}


class ServerTest(TempCase):
    def setUp(self):
        super().setUp()
        self.app = create_app(self.db, data=self.data, config=self.config, adapters={}, background=False)
        self.client = TestClient(self.app, base_url="http://localhost")

    def sign_in(self):
        auth.set_passphrase(self.config, "correct horse battery")
        r = self.client.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        self.assertEqual(r.status_code, 200)

    def test_only_the_signed_in_page_lifts_a_sessions_starting_limits(self):
        from nightdesk import guard
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "night-1", status_if_new="live", cwd=str(self.tmp))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='night-1'").fetchone()[0]
        guard.record(self.db, sid, False, None, str(self.tmp), blocks=["Bash(git push *)"])
        self.sign_in()
        self.assertEqual(self.client.get(f"/api/sessions/{sid}").json()["limits"], ["pushing"])
        self.assertEqual(self.client.get(f"/api/sessions/{sid}/turns").json()["session"]["limits"], ["pushing"])
        r = self.client.post(f"/api/sessions/{sid}/lift-limits", json={}, headers=ORIGIN).json()
        self.assertEqual((r["lifted"], r["running"]), (True, True))   # it keeps them until its next start
        self.assertEqual(self.client.get(f"/api/sessions/{sid}").json()["limits"], [])
        for b in guard.CLAUDE_REWRITE:                                # the no-rewrite rules stay
            self.assertIn(b, guard.resume_rules(self.db, sid, "claude", True, str(self.tmp))["disallowed"])

    def test_a_review_the_queue_still_runs_cannot_be_taken_over(self):
        from nightdesk import guard
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "rev-1", status_if_new="live", cwd=str(self.tmp))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='rev-1'").fetchone()[0]
            conn.execute("INSERT INTO review_queue(pr, repo, cwd, head, kind, caller, state, session_id, created_at)"
                         " VALUES (1, ?, ?, 'abc', 'code-review', 'owner', 'running', ?, ?)",
                         (str(self.tmp), str(self.tmp), sid, ledger.now_iso()))
        guard.record(self.db, sid, False, None, str(self.tmp), blocks=["Edit"])
        self.sign_in()
        for path, body in ((f"/api/sessions/{sid}/lift-limits", {}), (f"/api/sessions/{sid}/standing", {"on": True})):
            r = self.client.post(path, json=body, headers=ORIGIN)
            self.assertEqual(r.status_code, 409, path)
            self.assertIn("review queue still runs this review", r.json()["error"])
        self.assertTrue(guard.has_limits(self.db, sid))

    def test_a_night_task_still_running_cannot_be_taken_over(self):
        from nightdesk import guard
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "night-2", status_if_new="live", cwd=str(self.tmp))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='night-2'").fetchone()[0]
            j = conn.execute("INSERT INTO jobs(kind, name, target, sched, enabled, created_by, created_at)"
                             " VALUES ('night', 'tidy', ?, 'night', 0, 'owner', ?)", (str(self.tmp), ledger.now_iso())).lastrowid
            conn.execute("INSERT INTO job_runs(job_id, started_at, status, session_id) VALUES (?, 1, 'running', ?)", (j, sid))
        guard.record(self.db, sid, False, None, str(self.tmp), blocks=["Bash(git push *)"])
        self.sign_in()
        for path, body in ((f"/api/sessions/{sid}/lift-limits", {}), (f"/api/sessions/{sid}/standing", {"on": True})):
            r = self.client.post(path, json=body, headers=ORIGIN)
            self.assertEqual(r.status_code, 409, path)
            self.assertIn("night shift still runs this task", r.json()["error"])

    def test_nothing_is_readable_without_signing_in(self):
        for path in ("/api/sessions", "/api/live", "/api/search?q=x", "/api/health", "/api/sessions/abc",
                     "/api/standing", "/api/shell"):
            self.assertEqual(self.client.get(path).status_code, 401, path)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/api/state").json(), {"configured": False, "authed": False})

    def test_control_routes_need_a_signed_in_browser(self):
        for path in ("/api/launch", "/api/plans", "/api/sessions/x/resume", "/api/sessions/x/end",
                     "/api/sessions/x/reply", "/api/sessions/x/archive", "/api/messages/1/cancel",
                     "/api/sessions/x/lift-limits"):
            self.assertEqual(self.client.post(path, json={}, headers=ORIGIN).status_code, 401, path)
            self.assertEqual(self.client.post(path, json={}).status_code, 403, path)     # and never cross-site
        for path in ("/api/options", "/api/plans", "/api/sessions/x/turns", "/api/projects", "/api/heatmap",
                     "/api/tokens"):
            self.assertEqual(self.client.get(path).status_code, 401, path)
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/ws/term/x", headers=ORIGIN):
                pass

    def test_plans_and_refusals_through_the_api(self):
        self.sign_in()
        r = self.client.post("/api/plans", json={"name": "", "cwd": str(self.tmp)}, headers=ORIGIN)
        self.assertEqual((r.status_code, "name" in r.json()["error"]), (409, True))
        r = self.client.post("/api/plans", json={"name": "Tidy", "cwd": "/definitely/not/here"}, headers=ORIGIN)
        self.assertEqual(r.status_code, 409)
        r = self.client.post("/api/sessions/nope/reply", json={"text": "hi"}, headers=ORIGIN)
        self.assertEqual((r.status_code, r.json()["error"]), (409, "There is no such session."))
        self.assertEqual(self.client.post("/api/sessions/nope/end", json={}, headers=ORIGIN).status_code, 404)
        self.assertEqual(self.client.post("/api/sessions/nope/adopt", json={}, headers=ORIGIN).status_code, 404)
        up = self.client.post("/api/uploads", content=b"\x89PNG\r\n\x1a\nabc", headers={**ORIGIN, "x-filename": "a%20b.png"})
        self.assertEqual((up.status_code, up.json()["name"], up.json()["image"]), (200, "a b.png", True))
        self.assertEqual(self.client.post("/api/uploads", content=b"", headers=ORIGIN).status_code, 400)
        self.assertEqual(self.client.get("/api/projects").json(), {"projects": []})
        self.assertEqual(self.client.get("/api/heatmap?year=2026").json()["turns"], 0)
        self.assertEqual(self.client.get("/api/tokens").json()["weeks"], [])

    def test_keep_at_a_desk(self):
        import os
        from nightdesk import standing
        work = self.tmp / "work"
        os.mkdir(work)
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "claude", "conv-1", cwd=str(work), turns=1)
            other, _ = ledger.ensure_session(conn, "claude", "conv-2", cwd=str(work), turns=1)
        self.sign_in()
        r = self.client.post(f"/api/sessions/{sid}/standing", json={"on": True}, headers=ORIGIN).json()
        self.assertEqual((r["standing"], r["name"]), (True, "work"))
        r = self.client.post(f"/api/sessions/{other}/standing", json={"on": True}, headers=ORIGIN).json()
        self.assertEqual(r["name"], "work 2")                                  # names stay unique
        self.assertTrue(self.client.get(f"/api/sessions/{sid}").json()["standing"])
        self.client.post(f"/api/sessions/{sid}/standing", json={"on": False}, headers=ORIGIN)
        self.assertEqual([x["name"] for x in standing.rows(self.db)], ["work 2"])

    def test_login_needs_a_passphrase_to_exist(self):
        r = self.client.post("/api/login", json={"passphrase": "anything"}, headers=ORIGIN)
        self.assertEqual(r.status_code, 409)

    def test_wrong_passphrase_and_lockout(self):
        auth.set_passphrase(self.config, "correct horse battery")
        for _ in range(auth.MAX_FAILURES):
            r = self.client.post("/api/login", json={"passphrase": "wrong"}, headers=ORIGIN)
            self.assertEqual(r.status_code, 401)
        r = self.client.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        self.assertEqual(r.status_code, 429)

    def test_posts_from_another_origin_are_refused(self):
        auth.set_passphrase(self.config, "correct horse battery")
        body = {"passphrase": "correct horse battery"}
        self.assertEqual(self.client.post("/api/login", json=body).status_code, 403)
        self.assertEqual(self.client.post("/api/login", json=body,
                                          headers={"origin": "http://evil.example"}).status_code, 403)

    def test_sessions_after_sign_in_then_sign_out(self):
        with self.db as conn:
            ledger.apply_event(conn, event("SessionStart"))
            ledger.apply_event(conn, event("UserPromptSubmit", ts="2026-01-01T00:00:01.000Z"))
        self.sign_in()
        cookie = self.client.cookies.get(auth.COOKIE)
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM web_sessions WHERE token_hash=?", (cookie,))[0][0], 0,
                         "the raw token must not be stored")
        live = self.client.get("/api/live").json()["live"]
        self.assertEqual([(s["status"], s["activity"], s["project"]) for s in live], [("live", "working", "demo")])
        sid = live[0]["session_id"]
        d = self.client.get(f"/api/sessions/{sid}").json()
        self.assertEqual(d["resume_hint"], None)
        self.assertIsNone(d["context_tokens"])       # unknown stays unknown
        self.assertEqual(self.client.get("/api/sessions/nope").status_code, 404)
        shell = self.client.get("/api/shell").json()
        self.assertEqual(shell["agents"][0]["usage"]["windows"], [])    # no reading is an empty list, not zeros
        self.assertEqual(shell["office"], [])
        self.assertEqual(self.client.get("/static/theme.css").headers["cache-control"], "no-cache")
        self.client.post("/api/logout", headers=ORIGIN)
        self.assertEqual(self.client.get("/api/live").status_code, 401)

    def test_short_passphrase_is_refused(self):
        with self.assertRaises(ValueError):
            auth.set_passphrase(self.config, "short")

    def test_auth_file_is_private(self):
        auth.set_passphrase(self.config, "correct horse battery")
        self.assertEqual(auth.auth_file(self.config).stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()


class TierSwitchTest(TempCase):
    sign_in = ServerTest.sign_in

    def setUp(self):
        super().setUp()
        from tests.test_control import FakeAdapter
        self.app = create_app(self.db, data=self.data, config=self.config, adapters={"claude": FakeAdapter()},
                              background=False)
        self.client = TestClient(self.app, base_url="http://localhost")

    def test_only_the_signed_in_page_switches_a_tier_and_never_a_queued_review(self):
        from nightdesk import tiers
        with self.db as conn:
            ledger.ensure_session(conn, "claude", "t-1", status_if_new="ended", cwd=str(self.tmp))
            sid = conn.execute("SELECT session_id FROM sessions WHERE agent_session_id='t-1'").fetchone()[0]
        self.assertNotEqual(self.client.post(f"/api/sessions/{sid}/tier", json={"tier": "hard"}, headers=ORIGIN)
                            .status_code, 200)                                # signed out
        self.sign_in()
        r = self.client.post(f"/api/sessions/{sid}/tier", json={"tier": "hard"}, headers=ORIGIN).json()
        self.assertEqual(r["applied"], "next start")
        self.assertEqual(tiers.of(self.db, sid)["model"], "opus")
        info = self.client.get(f"/api/sessions/{sid}/turns").json()["session"]["tier_info"]
        self.assertEqual((info["tier"], info["pending"], info["table"]["hard"]), ("hard", True, "opus high"))   # waits for its next start
        self.assertEqual(self.client.post(f"/api/sessions/{sid}/tier", json={"tier": "huge"}, headers=ORIGIN)
                         .status_code, 409)
        with self.db as conn:
            conn.execute("INSERT INTO review_queue(pr, repo, cwd, head, kind, caller, state, session_id, created_at)"
                         " VALUES (1, ?, ?, 'abc', 'code-review', 'owner', 'running', ?, 't')", (str(self.tmp), str(self.tmp), sid))
        r = self.client.post(f"/api/sessions/{sid}/tier", json={"tier": "light"}, headers=ORIGIN)
        self.assertEqual(r.status_code, 409)
        self.assertIn("review queue", r.json()["error"])


class ModelsRouteTest(TempCase):
    sign_in = ServerTest.sign_in

    def setUp(self):
        super().setUp()
        from tests.test_control import FakeAdapter
        self.app = create_app(self.db, data=self.data, config=self.config, adapters={"claude": FakeAdapter()},
                              background=False)
        self.client = TestClient(self.app, base_url="http://localhost")

    def test_only_the_signed_in_page_sets_models_and_a_projects_tier(self):
        body = {"settings": {"roles": {"night": "hard"}}}
        self.assertNotEqual(self.client.post("/api/models", json=body, headers=ORIGIN).status_code, 200)
        self.sign_in()
        self.assertEqual(self.client.post("/api/models", json=body, headers=ORIGIN).status_code, 200)
        d = self.client.get("/api/models").json()
        self.assertEqual(next(r for r in d["in_force"]["roles"] if r["role"] == "night")["tier"], "hard")
        self.assertEqual(self.client.post("/api/models", json={"settings": {"roles": {"night": "huge"}}},
                                          headers=ORIGIN).status_code, 409)
        with self.db as conn:
            conn.execute("INSERT INTO projects(cwd, created_at) VALUES (?, 't')", (str(self.tmp),))
        r = self.client.post("/api/projects/tier", json={"cwd": str(self.tmp), "tier": "light"}, headers=ORIGIN)
        self.assertEqual(r.json()["tier"], "light")
