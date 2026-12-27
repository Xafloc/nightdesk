"""The host screen: x11vnc on demand, no network port, other remote desktops left alone."""
import json
import os
from pathlib import Path
from unittest import mock

from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from nightdesk import auth, board, clock, control, screen
from nightdesk.server import create_app
from tests.util import TempCase

ORIGIN = {"origin": "http://localhost"}


def fake_proc(root: Path, pid: int, comm: str, env: dict, uid_ok=True):
    d = root / str(pid)
    d.mkdir(parents=True)
    (d / "comm").write_text(comm + "\n")
    (d / "environ").write_bytes(b"\0".join(f"{k}={v}".encode() for k, v in env.items()) + b"\0")
    return d


class ScreenTest(TempCase):
    def test_options_open_no_port_and_change_nothing_on_the_desktop(self):
        a = screen.argv({"display": ":1", "xauthority": "/home/x/.Xauthority-gpu"}, Path("/d/screen/rfb.sock"))
        self.assertEqual(a[1:5], ["-display", ":1", "-auth", "/home/x/.Xauthority-gpu"])
        joined = " ".join(a)
        for need in ("-rfbport 0", "-rfbportv6 0", "-no6", "-noipv6", "-unixsock /d/screen/rfb.sock", "-once",
                     "-repeat", "-nosel", "-noclipboard", "-nosetclipboard", "-noprimary", "-nosetprimary", "-ncache 0"):
            self.assertIn(need, joined)
        # Options that would change the desktop for whoever else is using it, or open it up.
        for never in ("-norepeat", "-xrandr", "-forcedpms", "-clientdpms", "-nodpms", "-passwd", "-forever",
                      "-shared", "-listen", "-localhost", "-6", "-scale", "-solid", "-blackout", "-clip"):
            self.assertNotIn(never, a)

    def test_finds_the_display_chrome_is_on(self):
        root = self.tmp / "proc"
        fake_proc(root, 10, "xfce4-panel", {"DISPLAY": ":0"})
        fake_proc(root, 20, "chrome", {"DISPLAY": ":1", "XAUTHORITY": "/h/.Xauthority-gpu", "SECRET": "no"})
        fake_proc(root, 30, "bash", {"HOME": "/h"})
        self.assertEqual(screen.find_display(root), {"display": ":1", "xauthority": "/h/.Xauthority-gpu", "via": "chrome"})
        (root / "20" / "environ").write_bytes(b"HOME=/h\0")
        self.assertEqual(screen.find_display(root)["display"], ":0")       # any of the owner's displays, else nothing
        self.assertIsNone(screen.find_display(root, uid=os.getuid() + 1))   # never another user's
        # Chrome with its environment rewritten: the display comes from its parent.
        fake_proc(root, 40, "xfce4-panel", {"DISPLAY": ":5", "XAUTHORITY": "/h/.Xa"})
        c = fake_proc(root, 41, "chrome", {})
        (c / "stat").write_text("41 (chrome) S 40 41 41 0 -1")
        self.assertEqual(screen.find_display(root), {"display": ":5", "xauthority": "/h/.Xa", "via": "chrome"})

    def test_counts_tcp_listeners_of_the_process(self):
        root = self.tmp / "proc"
        fd = root / "77" / "fd"
        fd.mkdir(parents=True)
        os.symlink("socket:[555]", fd / "3")
        os.symlink("/dev/null", fd / "4")
        (root / "net").mkdir()
        head = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"
        (root / "net" / "tcp").write_text(head)
        (root / "net" / "tcp6").write_text(head + "   0: 00000000000000000000000000000000:170C 00000000000000000000000000000000:0000 0A "
                                           "00000000:00000000 00:00000000 00000000  1000        0 555 1\n")
        self.assertEqual(screen.tcp_listeners(77, root), 1)
        (root / "net" / "tcp6").write_text(head)
        self.assertEqual(screen.tcp_listeners(77, root), 0)

    def test_start_refusals(self):
        with mock.patch.object(screen, "x11vnc", return_value=None):
            with self.assertRaisesRegex(control.Refused, "not installed|Linux only"):
                screen.start(self.data)
        with mock.patch.object(screen, "x11vnc", return_value="/usr/bin/x11vnc"), \
                mock.patch.object(screen, "find_display", return_value=None):
            with self.assertRaisesRegex(control.Refused, "No desktop display"):
                screen.start(self.data)
        with mock.patch.object(screen, "x11vnc", return_value="/usr/bin/x11vnc"), \
                mock.patch.object(screen, "find_display", return_value={"display": ":1"}), \
                mock.patch.dict(screen._open, {"proc": object()}):
            with self.assertRaisesRegex(control.Refused, "already open"):
                screen.start(self.data)

    def test_websocket_needs_sign_in_and_the_switch(self):
        app = create_app(self.db, data=self.data, config=self.config, adapters={}, background=False)
        client = TestClient(app, base_url="http://localhost")
        with self.assertRaises(WebSocketDisconnect):
            with client.websocket_connect("/ws/screen", headers=ORIGIN):
                pass
        self.assertEqual(client.get("/api/screen").status_code, 401)
        auth.set_passphrase(self.config, "correct horse battery")
        client.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        me = {**ORIGIN, "host": "localhost", "cookie": f"{auth.COOKIE}={client.cookies.get(auth.COOKIE)}"}
        with self.assertRaises(WebSocketDisconnect):                       # wrong origin
            with client.websocket_connect("/ws/screen", headers={**me, "origin": "http://evil.example"}):
                pass
        self.assertFalse(client.get("/api/screen").json()["enabled"])
        with client.websocket_connect("/ws/screen", headers=me) as ws:  # off: says so, starts nothing
            self.assertIn("off", json.loads(ws.receive_text())["error"])
        clock.update_settings(self.db, {"host_screen": "1"})
        self.assertTrue(clock.switches(self.db)["host_screen"])
        with mock.patch.object(screen, "start", side_effect=control.Refused("No desktop display was found.")):
            with client.websocket_connect("/ws/screen", headers=me) as ws:
                self.assertIn("No desktop display", json.loads(ws.receive_text())["error"])

    def test_a_sign_in_stays_in_process_with_its_button_until_a_session_closes_it(self):
        n = board.add(self.db, "decision", "Lantern will open Google's sign-in on the host screen. Go ahead?", by="owner", screen=True)
        self.assertEqual(board.view(self.db)["signing_in"], [])                # not before YES
        board.press(self.db, n, "yes")
        self.assertEqual(board.view(self.db)["signing_in"], [n])               # YES: under way, button kept
        f = board.add(self.db, "decision", "It timed out. Try the sign-in again?", by="owner", screen=True, follows=n)
        self.assertEqual(board.view(self.db)["signing_in"], [])                # a follow-up took over
        board.withdraw(self.db, f, "owner")
        self.assertEqual(board.view(self.db)["signing_in"], [n])
        board.finish(self.db, n, "owner")                                      # the session reports it worked
        self.assertEqual((board.view(self.db)["signing_in"], board.get(self.db, n)["state"]), ([], "done"))

    def test_a_sign_in_under_way_is_in_process_on_any_day_and_in_nd_board_show(self):
        import contextlib, io
        from types import SimpleNamespace
        from nightdesk import cli
        n = board.add(self.db, "decision", "Sign in to the store console?", by="owner", screen=True)
        board.press(self.db, n, "yes")
        with self.db as conn:                                                  # answered yesterday
            conn.execute("UPDATE items SET answered_at='2020-01-01T09:00:00.000Z' WHERE id=?", (n,))
        v = board.view(self.db)
        self.assertEqual([i["id"] for i in v["following"]], [n])
        self.assertEqual(v["answered"], [])                                    # not one of today's answers
        out = io.StringIO()
        with mock.patch.object(cli, "_db", return_value=self.db), mock.patch.object(cli, "_me", return_value="owner"), \
                contextlib.redirect_stdout(out):
            cli.cmd_board(SimpleNamespace(action="show", text=[], session=None, workspace=None))
        shown = out.getvalue()
        proc = shown[shown.index("## In process"):shown.index("## Done today")]
        self.assertIn(f"{n:>4}  Sign in to the store console?", proc)
        self.assertIn(f"closes with nd board done {n}, or a done line --follows {n}", proc)
        board.finish(self.db, n, "owner")
        self.assertEqual(board.view(self.db)["following"], [])

    def test_the_page_lists_what_the_board_view_decides(self):
        from nightdesk.paths import REPO
        js = (REPO / "web/static/app.js").read_text()
        self.assertIn("const following = v.following || [];", js)

    def test_a_finished_follow_up_closes_the_sign_in_and_it_does_not_come_back(self):
        n = board.add(self.db, "decision", "Look at the new headers on the host screen. Happy?", by="owner", screen=True)
        board.press(self.db, n, "yes")
        f = board.add(self.db, "task", "Releasing the new headers", by="owner", follows=n)
        self.assertEqual(board.view(self.db)["signing_in"], [])                # the follow-up took over
        board.finish(self.db, f, "owner")                                      # the work behind it is done
        self.assertEqual(board.get(self.db, n)["state"], "done")
        self.assertEqual(board.view(self.db)["signing_in"], [])                # not back as 'signing in'

    def test_a_done_line_that_follows_a_sign_in_closes_it(self):
        n = board.add(self.db, "decision", "Sign in to the store console?", by="owner", screen=True)
        board.press(self.db, n, "yes")
        board.add(self.db, "task", "Signed in; the release is submitted", by="owner", done=True, follows=n)
        self.assertEqual(board.get(self.db, n)["state"], "done")

    def test_an_answered_follow_up_keeps_the_sign_in_from_coming_back(self):
        n = board.add(self.db, "decision", "Sign in to the registrar?", by="owner", screen=True)
        board.press(self.db, n, "yes")
        f = board.add(self.db, "decision", "Approve the second admin too?", by="owner", follows=n)
        board.press(self.db, f, "yes")
        self.assertEqual(board.view(self.db)["signing_in"], [])

    def test_finishing_an_ordinary_follow_up_leaves_other_lines_alone(self):
        n = board.add(self.db, "decision", "Archive the old folders?", by="owner")
        board.press(self.db, n, "yes")
        f = board.add(self.db, "task", "Archiving", by="owner", follows=n)
        board.finish(self.db, f, "owner")
        self.assertEqual(board.get(self.db, n)["state"], "answered")

    def test_nd_screen_env_gives_the_display_for_a_sign_in(self):
        import contextlib, io
        from nightdesk import cli
        out = io.StringIO()
        with mock.patch.object(screen, "find_display", return_value={"display": ":1", "xauthority": "/h/.Xa b"}), \
                mock.patch.object(screen, "browser", return_value="/usr/bin/google-chrome"), contextlib.redirect_stdout(out):
            cli.cmd_screen(None)
        self.assertEqual(out.getvalue().strip(), "export DISPLAY=:1 XAUTHORITY='/h/.Xa b' BROWSER=/usr/bin/google-chrome")
        with mock.patch.object(screen, "find_display", return_value=None), self.assertRaises(SystemExit):
            cli.cmd_screen(None)

    def test_a_board_line_can_ask_for_the_host_screen(self):
        n = board.add(self.db, "decision", "Sign in to the store on the host screen?", by="owner", screen=True)
        self.assertEqual(board.view(self.db)["waiting"][0]["screen"], 1)
        self.assertEqual(board.get(self.db, n)["screen"], 1)
        board.press(self.db, n, "yes")                                      # YES before signing in
        self.assertEqual(board.view(self.db)["answered"][0]["screen"], 1)   # the page keeps the button
        js = (Path(__file__).resolve().parents[1] / "web/static/app.js").read_text()
        self.assertEqual([i["id"] for i in board.view(self.db)["following"]], [n])   # In process, with its button
        self.assertIn("const following = v.following || [];", js)


class ScreenViewerTest(TempCase):
    """The viewer zooms itself (the browser's own pinch and pan are turned off over the picture, or a finger would
    both scroll the page and drag on the screen). Checked live on a throwaway display (WORKLOG, 2026-12-26)."""

    WEB = Path(__file__).resolve().parent.parent / "web" / "static"

    def test_the_picture_handles_every_touch_itself(self):
        css = (self.WEB / "app.css").read_text()
        rule = next(line for line in css.splitlines() if line.startswith(".scrbox {"))
        self.assertIn("touch-action: none", rule)            # the whole box: a finger may land beside the picture
        self.assertNotIn("pan-x", css.split("/* The host screen */")[1].split(".toasts")[0])

    def test_zoom_steps_pinch_and_pan(self):
        js = (self.WEB / "screen.js").read_text()
        for part in ('btn("−"', 'btn("+"', "ZOOM_MAX", "ZOOM_STEP", 'g.kind === "pinch"', 'g.kind === "pan"',
                     "box.scrollLeft = g.sl - (e.clientX - g.px)", "HOLD_MS", "new ResizeObserver", "e.ctrlKey", "g.s0 * m2.d / g.d0", "Math.min(1, box.clientWidth / W"):
            self.assertIn(part, js)
        self.assertNotIn("Actual size", js)          # replaced by the steps and Fit
