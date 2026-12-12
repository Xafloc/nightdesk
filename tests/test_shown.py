"""nd show: a session shows the owner a picture in its Interact window.

PNG or JPEG by the bytes only, a size cap, stored by hash, served only when signed in with
its exact type and nosniff, and no request input ever becomes a path."""
import hashlib
import os
import struct
import subprocess
import sys
import zlib
from pathlib import Path

from starlette.testclient import TestClient

from nightdesk import auth, ledger, shown
from nightdesk.db import DB
from nightdesk.ids import session_id
from nightdesk.server import create_app
from tests.util import TempCase

ORIGIN = {"origin": "http://localhost"}


def png(w=2, h=2) -> bytes:
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    raw = b"".join(b"\x00" + b"\x10\x20\x30" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


class KindTest(TempCase):
    def test_png_and_jpeg_by_their_bytes(self):
        self.assertEqual(shown.kind_of(png()), "png")
        self.assertEqual(shown.kind_of(JPEG), "jpeg")

    def test_anything_else_is_refused_whatever_it_is_called(self):
        for data in (b"<svg onload=alert(1)>", b"GIF89a....", b"<html><script>x</script>", b"\x89PNG\r\n\x1a\nnotihdr!",
                     b"RIFF\x00\x00\x00\x00WEBPVP8 "):
            with self.assertRaises(shown.NotAPicture):
                shown.kind_of(data)

    def test_size_cap_and_empty(self):
        with self.assertRaises(shown.NotAPicture):
            shown.save(self.db, self.data, "s", b"")
        big = png() + b"\x00" * (shown.MAX_BYTES + 1)
        with self.assertRaises(shown.NotAPicture):
            shown.save(self.db, self.data, "s", big)


class StoreTest(TempCase):
    def test_stored_once_by_the_hash_of_its_bytes(self):
        data = png()
        a = shown.save(self.db, self.data, "s1", data, "first")
        b = shown.save(self.db, self.data, "s1", data, "again")
        self.assertNotEqual(a, b)
        files = list((self.data / "shown").iterdir())
        self.assertEqual([f.name for f in files], [hashlib.sha256(data).hexdigest() + ".png"])
        self.assertEqual(oct(files[0].stat().st_mode & 0o777), "0o600")
        self.assertEqual([p["caption"] for p in shown.for_session(self.db, "s1")], ["first", "again"])
        self.assertEqual(shown.for_session(self.db, "other"), [])

    def test_a_row_whose_hash_is_not_a_hash_is_never_opened(self):
        (self.data / "secret.png").write_bytes(png())
        with self.db.lock:
            self.db.conn.execute("INSERT INTO shown(id, session_id, hash, kind, caption, ts) VALUES (9,'s','../secret','png','','x')")
            self.db.conn.commit()
        self.assertIsNone(shown.load(self.db, self.data, 9))

    def test_a_file_changed_under_us_is_not_served(self):
        pid = shown.save(self.db, self.data, "s", png())
        f = next((self.data / "shown").iterdir())
        f.write_bytes(b"<html>")
        self.assertIsNone(shown.load(self.db, self.data, pid))

    def test_prune_forgets_old_rows_and_deletes_files_nobody_names(self):
        old, new = png(2, 2), png(3, 3)
        shown.save(self.db, self.data, "s", old)
        shown.save(self.db, self.data, "s", new)
        with self.db.lock:
            self.db.conn.execute("UPDATE shown SET ts='2000-01-01T00:00:00.000Z' WHERE hash=?", (hashlib.sha256(old).hexdigest(),))
            self.db.conn.commit()
        self.assertEqual(shown.prune(self.db, self.data), 1)
        self.assertEqual([f.name for f in (self.data / "shown").iterdir()], [hashlib.sha256(new).hexdigest() + ".png"])


class ServeTest(TempCase):
    def setUp(self):
        super().setUp()
        self.app = create_app(self.db, data=self.data, config=self.config, adapters={}, background=False)
        self.client = TestClient(self.app, base_url="http://localhost")

    def sign_in(self):
        auth.set_passphrase(self.config, "correct horse battery")
        self.assertEqual(self.client.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN).status_code, 200)

    def test_only_a_signed_in_owner_sees_it(self):
        pid = shown.save(self.db, self.data, "s", png())
        self.assertEqual(self.client.get(f"/api/shown/{pid}").status_code, 401)

    def test_served_with_its_exact_type_and_nosniff(self):
        p1 = shown.save(self.db, self.data, "s", png())
        p2 = shown.save(self.db, self.data, "s", JPEG)
        self.sign_in()
        for pid, ctype in ((p1, "image/png"), (p2, "image/jpeg")):
            r = self.client.get(f"/api/shown/{pid}")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.headers["content-type"], ctype)
            self.assertEqual(r.headers["x-content-type-options"], "nosniff")
            self.assertIn("default-src 'none'", r.headers["content-security-policy"])
            self.assertTrue(r.headers["cache-control"].startswith("private"))

    def test_only_a_row_number_is_accepted(self):
        shown.save(self.db, self.data, "s", png())
        self.sign_in()
        for path in ("/api/shown/999", "/api/shown/..%2F..%2Fnightdesk.sqlite", "/api/shown/abc", "/api/shown/1.png"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_the_conversation_lists_the_sessions_pictures(self):
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "claude", "abc", name="Demo", name_source="user", turns=1)
        shown.save(self.db, self.data, sid, png(), "the new headers")
        shown.save(self.db, self.data, "someone-else", JPEG)
        self.sign_in()
        d = self.client.get(f"/api/sessions/{sid}/turns").json()
        self.assertEqual([p["caption"] for p in d["shown"]], ["the new headers"])


class CliTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")

    def nd(self, *args, session="sess-1"):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_SESSION_ID"}
        env.update(NIGHTDESK_DATA=str(self.data), NIGHTDESK_CONFIG=str(self.config))
        if session:
            env["CLAUDE_CODE_SESSION_ID"] = session
        return subprocess.run([sys.executable, "-m", "nightdesk", *args], capture_output=True, text=True, env=env,
                              timeout=30, stdin=subprocess.DEVNULL)

    def test_a_session_shows_a_picture(self):
        f = self.tmp / "shot.png"
        f.write_bytes(png())
        p = self.nd("show", str(f), "--caption", "the board")
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = shown.for_session(self.db, session_id("claude", "sess-1"))
        self.assertEqual([r["caption"] for r in rows], ["the board"])

    def test_a_file_named_png_that_is_not_one_is_refused(self):
        f = self.tmp / "evil.png"
        f.write_text("<svg onload=alert(1)>")
        p = self.nd("show", str(f))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("Only PNG and JPEG", p.stderr)
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM shown")[0][0], 0)


class PageTest(TempCase):
    def test_the_page_asks_by_row_number_and_the_hook_tells_sessions(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "web" / "static" / "app.js").read_text()
        self.assertIn('"/api/shown/" + p.id', js)
        self.assertIn("show FILE", (root / "hooks" / "nightdesk_hook.py").read_text())
        self.assertIn("ND show FILE", (root / "templates" / "agents" / "chief.md").read_text())
