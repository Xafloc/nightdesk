"""Phase 7: notifications (web push encryption, channels, quiet hours, private workspaces),
quick chat, and themes."""
import json
import re
import sys
import time
import unittest
from datetime import datetime
from unittest import mock

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from starlette.testclient import TestClient

from nightdesk import auth, board, clock, notify, quick, workspaces
from nightdesk.channels import webpush
from nightdesk.control import Refused
from nightdesk.paths import REPO
from nightdesk.server import create_app
from tests.util import TempCase

ORIGIN = {"origin": "http://localhost"}
UA_PUBLIC = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"
APPLE = "https://web.push.apple.com/QGx-example"


def at(h, m=0):
    return datetime.now().replace(hour=h, minute=m, second=0, microsecond=0).timestamp()


class FakeChannel:
    name = "fake"

    def __init__(self):
        self.sent = []

    def configured(self, db):
        return True

    def send(self, db, title, body, link, tag="x"):
        self.sent.append((title, body, link))
        return 1, ""


class PushTest(TempCase):
    def test_encryption_matches_the_worked_example_in_rfc_8291(self):
        k = ec.derive_private_key(int.from_bytes(webpush.unb64u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
        out = webpush.encrypt(webpush.unb64u("V2hlbiBJIGdyb3cgdXAsIEkgd2FudCB0byBiZSBhIHdhdGVybWVsb24"), UA_PUBLIC, AUTH,
                              as_key=k, salt=webpush.unb64u("DGv6ra1nlYgDCS1FRnbzlw"))
        self.assertEqual(webpush.b64u(out),
                         "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8w"
                         "EqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")

    def test_vapid_key_is_kept_private_and_the_token_verifies(self):
        key = webpush.vapid_key(self.data)
        self.assertEqual((self.data / "push" / "vapid.pem").stat().st_mode & 0o777, 0o600)
        self.assertEqual(webpush.public_key(self.data), webpush.public_key(self.data))     # stable
        jwt = webpush._jwt(key, "https://web.push.apple.com", time.time())
        head, claims, sig = jwt.split(".")
        raw = webpush.unb64u(sig)
        key.public_key().verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                                f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
        c = json.loads(webpush.unb64u(claims))
        self.assertEqual(c["aud"], "https://web.push.apple.com")
        self.assertEqual(c["sub"], webpush.SUBJECT)               # names the software, never the owner

    def test_only_browser_push_services_are_accepted(self):
        good = {"endpoint": APPLE, "keys": {"p256dh": UA_PUBLIC, "auth": AUTH}}
        self.assertTrue(webpush.subscribe(self.db, good, "iPhone"))
        for bad in ("http://web.push.apple.com/x", "https://example.com/push", "https://push.apple.com.evil.net/x",
                    "https://127.0.0.1/x", ""):
            with self.assertRaises(ValueError, msg=bad):
                webpush.subscribe(self.db, {**good, "endpoint": bad}, "x")
        with self.assertRaises(ValueError):
            webpush.subscribe(self.db, {"endpoint": APPLE, "keys": {"p256dh": "AAAA", "auth": AUTH}}, "x")
        self.assertEqual(len(webpush.devices(self.db)), 1)

    def test_a_subscription_the_browser_dropped_is_removed(self):
        webpush.subscribe(self.db, {"endpoint": APPLE, "keys": {"p256dh": UA_PUBLIC, "auth": AUTH}}, "iPhone")
        with mock.patch.object(webpush, "post", return_value=410):
            sent, detail = webpush.WebPush().send(self.db, "t", "b", "/")
        self.assertEqual(sent, 0)
        self.assertIn("gone", detail)
        self.assertEqual(webpush.devices(self.db), [])
        webpush.subscribe(self.db, {"endpoint": APPLE, "keys": {"p256dh": UA_PUBLIC, "auth": AUTH}}, "iPhone")
        with mock.patch.object(webpush, "post", return_value=201):
            self.assertEqual(webpush.WebPush().send(self.db, "t", "b", "/")[0], 1)
        self.assertIsNotNone(webpush.devices(self.db)[0]["last_ok"])


class NotifyTest(TempCase):
    def setUp(self):
        super().setUp()
        self.ch = FakeChannel()
        p = mock.patch.object(notify, "CHANNELS", [self.ch])
        p.start()
        self.addCleanup(p.stop)
        board.add(self.db, "decision", "An old line", by="x")
        clock.update_settings(self.db, {"quiet_start": "22:00", "quiet_end": "07:00"})

    def test_new_waiting_lines_are_sent_once_and_old_ones_never(self):
        self.assertIsNone(notify.scan(self.db, at(12)))                 # first run: the old line is not news
        board.add(self.db, "decision", "Ship the site?", by="x")
        board.add(self.db, "task", "Working on it", by="x")             # In process lines are not notified
        notify.scan(self.db, at(12))
        self.assertEqual(self.ch.sent, [("Waiting on you", "Ship the site?", "/#chief")])
        notify.scan(self.db, at(12, 1))
        self.assertEqual(len(self.ch.sent), 1)
        self.assertEqual(notify.recent(self.db)[0]["sent"], 1)

    def test_quiet_hours_hold_then_send_one_notice(self):
        notify.scan(self.db, at(12))
        board.add(self.db, "decision", "First", by="x")
        board.add(self.db, "note", "Website is waiting on a permission prompt.", by="board")
        self.assertIsNone(notify.scan(self.db, at(23)))
        self.assertEqual(self.ch.sent, [])
        board.add(self.db, "decision", "Second", by="x")
        notify.scan(self.db, at(7, 5))
        self.assertEqual(len(self.ch.sent), 1)
        title, body, _ = self.ch.sent[0]
        self.assertEqual(title, "While it was quiet: 2 waiting on you · 1 note")
        self.assertEqual(body.splitlines(), ["First", "Website is waiting on a permission prompt.", "Second"])

    def test_a_private_workspace_shows_only_its_name(self):
        notify.scan(self.db, at(12))
        w = workspaces.create(self.db, "Client A")["id"]
        workspaces.update(self.db, w, private=True)
        board.add(self.db, "decision", "Refund patient Jane Doe $400?", by="x", workspace_id=w)
        notify.scan(self.db, at(12))
        self.assertEqual(self.ch.sent[0][1], "Something in Client A needs you.")
        self.assertNotIn("Jane", json.dumps(notify.recent(self.db)))

    def test_lines_answered_before_quiet_hours_end_are_not_sent(self):
        notify.scan(self.db, at(12))
        i = board.add(self.db, "decision", "Gone by morning", by="x")
        notify.scan(self.db, at(23))
        board.withdraw(self.db, i, "x")
        notify.scan(self.db, at(8))
        self.assertEqual(self.ch.sent, [])

    def test_notifications_off_skips_without_a_backlog(self):
        notify.scan(self.db, at(12))
        clock.update_settings(self.db, {"notify": "0"})
        board.add(self.db, "decision", "Unsent", by="x")
        notify.scan(self.db, at(12))
        clock.update_settings(self.db, {"notify": "1"})
        notify.scan(self.db, at(12))
        self.assertEqual(self.ch.sent, [])


class QuickAdapter:
    """Runs a stand-in for `claude -p` that echoes what it was given."""
    def __init__(self, reply=None, error=False):
        self.reply, self.error = reply, error

    def quick_argv(self, system, model="haiku", effort=None):
        out = json.dumps({"type": "result", "subtype": "success", "is_error": self.error,
                          "result": self.reply if self.reply is not None else "__ECHO__"})
        code = ("import sys,json,os; t=sys.stdin.read(); o=json.loads(%r);"
                "o['result']=o['result'].replace('__ECHO__', t + '|' + os.path.basename(os.getcwd()));print(json.dumps(o))") % out
        return [sys.executable, "-c", code]

    from nightdesk.adapters.claude import Adapter as _C
    quick_answer = _C.quick_answer


class QuickTest(TempCase):
    def test_the_real_argv_has_no_tools_no_settings_and_saves_nothing(self):
        from nightdesk.adapters.claude import Adapter as ClaudeAdapter
        argv = ClaudeAdapter().quick_argv("sys")
        self.assertEqual(argv[argv.index("--tools") + 1], "")
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
        for flag in ("-p", "--no-session-persistence", "--strict-mcp-config"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--model") + 1], "haiku")

    def test_a_question_and_a_follow_up(self):
        r = quick.ask(QuickAdapter(), self.data, [{"role": "user", "text": "What is 2+2?"}])
        self.assertEqual(r["text"], "What is 2+2?|quick")                 # asked from the empty quick folder
        r = quick.ask(QuickAdapter(), self.data, [{"role": "user", "text": "a"}, {"role": "assistant", "text": "b"},
                                                  {"role": "user", "text": "c"}])
        self.assertIn("Owner: a\n\nYou: b\n\nOwner: c", r["text"])

    def test_refusals(self):
        for msgs in ([], None, [{"role": "assistant", "text": "hi"}], [{"role": "user", "text": "  "}],
                     [{"role": "user", "text": "x" * 50_000}]):
            with self.assertRaises(Refused):
                quick.ask(QuickAdapter(), self.data, msgs)
        with self.assertRaises(Refused):
            quick.ask(QuickAdapter(reply="rate limited", error=True), self.data, [{"role": "user", "text": "q"}])


class RoutesTest(TempCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(create_app(self.db, data=self.data, config=self.config, adapters={"claude": QuickAdapter("hello")},
                                            background=False), base_url="http://localhost")

    def test_service_worker_is_open_and_the_rest_needs_signing_in(self):
        r = self.client.get("/sw.js")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["service-worker-allowed"], "/")
        self.assertEqual(self.client.get("/api/notify").status_code, 401)
        self.assertEqual(self.client.post("/api/quick", json={}, headers=ORIGIN).status_code, 401)

    def test_signed_in(self):
        auth.set_passphrase(self.config, "correct horse battery")
        self.client.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        self.assertEqual(len(webpush.unb64u(self.client.get("/api/notify").json()["public_key"])), 65)
        r = self.client.post("/api/notify/subscribe", json={"subscription": {"endpoint": "https://evil.example/x",
                             "keys": {"p256dh": UA_PUBLIC, "auth": AUTH}}}, headers=ORIGIN)
        self.assertEqual(r.status_code, 409)
        r = self.client.post("/api/notify/subscribe", json={"subscription": {"endpoint": APPLE, "keys": {"p256dh": UA_PUBLIC, "auth": AUTH}},
                             "device": "iPhone"}, headers={"origin": "http://localhost"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(clock.get(self.db, "page_origin"), "http://localhost")
        self.assertEqual(self.client.post("/api/notify/ntfy", json={"url": "http://ntfy.sh/x"}, headers=ORIGIN).status_code, 409)
        self.assertEqual(self.client.post("/api/quick", json={"messages": [{"role": "user", "text": "hi"}]}, headers=ORIGIN).json()["text"], "hello")

    def test_the_theme_is_saved_on_the_server_behind_the_sign_in(self):
        self.assertEqual(self.client.get("/api/look").status_code, 401)
        self.assertEqual(self.client.post("/api/look", json={"theme": "paper"}, headers=ORIGIN).status_code, 401)
        auth.set_passphrase(self.config, "correct horse battery")
        self.client.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        self.assertEqual(self.client.get("/api/look").json(), {})                      # never chosen: nothing, not a default
        self.assertEqual(self.client.post("/api/look", json={"theme": "paper"}).status_code, 403)   # another origin
        r = self.client.post("/api/look", json={"theme": "auto", "theme_light": "ledger"}, headers=ORIGIN)
        self.assertEqual(r.json()["look"], {"theme": "auto", "theme_light": "ledger"})
        self.assertEqual(self.client.get("/api/look").json(), {"theme": "auto", "theme_light": "ledger"})
        # Only the three theme keys, only plain ids, and nothing half-saved.
        for bad in ({"motion": "off"}, {"theme": "../x"}, {"theme": "<b>"}, {"theme": 3}, {"theme_dark": "noir", "evil": "x"}):
            self.assertEqual(self.client.post("/api/look", json=bad, headers=ORIGIN).status_code, 409, bad)
        self.assertEqual(self.client.get("/api/look").json(), {"theme": "auto", "theme_light": "ledger"})
        r = self.client.post("/api/look", json={"seasonal": "shuffle", "shuffle_every": "240"}, headers=ORIGIN)
        self.assertEqual(r.json()["look"]["seasonal"], "shuffle")
        self.assertEqual(r.json()["look"]["shuffle_every"], "240")
        # A scene picked while shuffling: "<until, epoch seconds>-<id>", the same for every device.
        r = self.client.post("/api/look", json={"shuffle_hold": "1798000000-galactica"}, headers=ORIGIN)
        self.assertEqual(r.json()["look"]["shuffle_hold"], "1798000000-galactica")
        self.assertEqual(self.client.post("/api/look", json={"shuffle_hold": "1798000000-<b>"}, headers=ORIGIN).status_code, 409)

    def test_pull_to_reload_only_in_the_installed_app_and_never_over_a_draft(self):
        js = (REPO / "web/static/app.js").read_text()
        fn = js[js.index("function pullToReload("):js.index("pullToReload();\n")]
        self.assertIn('display-mode: standalone', fn)              # a browser tab keeps its own reload
        self.assertIn("!modalOpen()", fn)                           # not over a dialog (Interact, the terminal)
        self.assertIn("scrolledInside(e.target)", fn)               # not while a panel is scrolled down
        self.assertIn("window.scrollY <= 0", fn)
        self.assertIn('querySelectorAll("textarea")', fn)           # a reply being typed is never thrown away
        self.assertIn("location.reload()", fn)                     # a full reload, so a deploy arrives
        self.assertIn("{ passive: true }", fn)                      # never blocks scrolling

    def test_the_page_follows_the_saved_theme_and_keeps_a_local_copy(self):
        js = (REPO / "web/static/app.js").read_text()
        self.assertIn('const LOOK_KEYS = ["theme", "theme_light", "theme_dark", "seasonal", "shuffle_every", "shuffle_hold"]', js)
        self.assertIn('api("/api/look")', js)
        self.assertIn("syncLook(); drawFrame()", js)                 # on every sign-in and page load
        self.assertIn('localStorage.getItem("nightdesk." + k)', (REPO / "web/static/theme.js").read_text())   # drawn before the answer


class ThemeTest(unittest.TestCase):
    def test_every_listed_theme_is_one_file_setting_the_core_colours(self):
        js = (REPO / "web/static/theme.js").read_text()
        ids = re.findall(r'\{ id: "(\w+)", label:', js)
        self.assertIn("noir", ids)
        for t in ids:
            if t == "noir":
                continue
            css = (REPO / f"web/static/themes/{t}.css").read_text()
            self.assertIn(f':root[data-theme="{t}"]', css)
            for var in ("--bg", "--panel", "--ink", "--accent", "--accent-soft", "--accent-glow", "--line"):
                self.assertIn(var + ":", css, (t, var))

    def test_no_hard_coded_accent_left_in_the_components(self):
        self.assertNotIn("255, 90, 31", (REPO / "web/static/app.css").read_text())

    def test_light_themes_set_what_a_light_page_needs(self):
        js = (REPO / "web/static/theme.js").read_text()
        light = re.findall(r'\{ id: "(\w+)", label: "[^"]+", swatch: "[^"]+", light: true \}', js)
        self.assertGreaterEqual(len(light), 3)
        for t in light:
            css = (REPO / f"web/static/themes/{t}.css").read_text()
            for var in ("--on-accent", "--ink-strong", "--code-bg", "--empty", "--grain", "--well", "--deep", "--shadow", "--veil", "--board"):
                self.assertIn(var + ":", css, (t, var))

    def test_auto_follows_the_device_between_a_day_and_a_night_theme(self):
        js = (REPO / "web/static/theme.js").read_text()
        self.assertIn('prefers-color-scheme: light', js)
        self.assertIn('"theme_light"', js)
        self.assertIn('"theme_dark"', js)
        self.assertNotIn('id: "auto"', js)   # auto is a mode, not a theme file

    def test_light_themes_soften_the_sky_and_the_window_glass(self):
        css = (REPO / "web/static/theme.css").read_text()
        app = (REPO / "web/static/app.css").read_text()
        self.assertIn(":root[data-light] .masthead {", css)
        self.assertIn("--bg: var(--sky)", css)            # a dusk grey from the theme, not black
        for v in ("--sky:", "--glass:", "--glass-2:", "--glass-edge:"):
            self.assertIn(v, css)
        self.assertNotIn(":is(.masthead, .tower)", css)   # the building follows the light theme by day
        # Dark themes keep black glass: the panes read the variables with Noir's values as fallbacks.
        self.assertIn("var(--glass, #09090b)", app)
        self.assertNotIn("inset 0 0 0 3px #050506", app)

    def test_components_take_shadows_and_code_blocks_from_the_theme(self):
        app = (REPO / "web/static/app.css").read_text()
        for gone in ("rgba(0, 0, 0, .78)", "rgba(255,255,255,.035)", ".md pre { background: #000", ".md strong { color: #fff"):
            self.assertNotIn(gone, app)


if __name__ == "__main__":
    unittest.main()


class PrintModeIsNotASessionTest(TempCase):
    def test_liveness_skips_print_mode_and_autopilot_skips_noise(self):
        import os as _os
        from nightdesk import ledger, procs, standing
        from nightdesk.adapters.claude import Adapter
        cfg = self.tmp / "claude"
        (cfg / "sessions").mkdir(parents=True)
        me, start = _os.getpid(), procs.proc_start(_os.getpid())
        for name, entry in (("a", "cli"), ("b", "sdk-cli")):
            (cfg / "sessions" / f"{name}.json").write_text(json.dumps(
                {"pid": me, "procStart": str(start), "sessionId": "conv-" + name, "kind": "interactive", "entrypoint": entry,
                 "startedAt": int(time.time() * 1000)}))
        self.assertEqual(list(Adapter(cfg).live()), ["conv-a"])
        # Claude Code's status words: "shell" is a finished turn with a background shell, so idle;
        # a word it has never used stays unknown.
        for word, want in (("busy", "working"), ("idle", "idle"), ("waiting", "waiting"), ("shell", "idle"), ("pondering", None)):
            (cfg / "sessions" / "a.json").write_text(json.dumps(
                {"pid": me, "procStart": str(start), "sessionId": "conv-a", "kind": "interactive", "entrypoint": "cli",
                 "startedAt": int(time.time() * 1000), "status": word}))
            self.assertEqual(Adapter(cfg).live()["conv-a"].activity, want, word)
        with self.db as conn:
            chief, _ = ledger.ensure_session(conn, "claude", "chief-1", turns=3)
            ghost, _ = ledger.ensure_session(conn, "claude", "ghost", turns=0)
            real, _ = ledger.ensure_session(conn, "claude", "real", name="Website", name_source="user", turns=4)
            ts = datetime.fromtimestamp(time.time() - 60).astimezone().isoformat()
            for sid in (chief, ghost, real):
                conn.execute("UPDATE sessions SET status='lost', ended_at=? WHERE session_id=?", (ts, sid))
        self.assertEqual(clock.pulse(self.db, chief, time.time() - 3600, time.time())["lost"], [real])
