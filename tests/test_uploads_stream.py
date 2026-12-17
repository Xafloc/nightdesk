"""Big uploads: written to disk as they arrive, with a size limit and a free-space floor, leaving nothing behind."""
import os
import re
import time
from collections import namedtuple
from pathlib import Path
from unittest import mock

from starlette.testclient import TestClient

from nightdesk import uploads
from nightdesk.server import create_app
from tests.util import TempCase

ORIGIN = {"origin": "http://localhost"}
Usage = namedtuple("Usage", "total used free")


class StreamTest(TempCase):
    def leftovers(self):
        return [n for n in os.listdir(self.data / "uploads") if n.startswith(uploads.INCOMING)]

    def test_chunks_are_written_and_hashed_as_they_arrive(self):
        inc = uploads.Incoming(self.data, 0)
        for part in (b"\x89PNG\r\n", b"\x1a\n", b"rest" * 1000):
            inc.write(part)
        r = inc.finish("shot.png")
        self.assertTrue(r["path"].endswith(".png") and r["image"])         # the type comes from the first bytes
        self.assertEqual(r["size"], 8 + 4000)
        self.assertEqual(r, uploads.save(self.data, b"\x89PNG\r\n\x1a\n" + b"rest" * 1000, "shot.png"))
        self.assertEqual(self.leftovers(), [])

    def test_the_limit_and_the_free_space_floor(self):
        self.assertEqual(uploads.MAX_BYTES, 500 * 1024 * 1024)
        with self.assertRaises(uploads.TooBig) as e:
            uploads.Incoming(self.data, uploads.MAX_BYTES + 1)              # refused before a byte is written
        self.assertIn("500 MB upload limit", str(e.exception))
        with mock.patch.object(uploads, "MAX_BYTES", 10):
            inc = uploads.Incoming(self.data, 0)
            with self.assertRaises(uploads.TooBig):
                inc.write(b"x" * 11)                                         # a body longer than it said
            inc.abort()
        low = Usage(10, 0, uploads.FREE_AFTER + 5)
        with mock.patch.object(uploads.shutil, "disk_usage", return_value=low), self.assertRaises(uploads.NoRoom):
            uploads.Incoming(self.data, 10)
        inc = uploads.Incoming(self.data, 0)
        with mock.patch.object(uploads, "FREE_CHECK_EVERY", 4), \
                mock.patch.object(uploads.shutil, "disk_usage", return_value=Usage(10, 0, 1)), \
                self.assertRaises(uploads.NoRoom):
            inc.write(b"12345")                                              # the disk filled up meanwhile
        inc.abort()
        self.assertEqual(self.leftovers(), [])

    def test_a_crash_leftover_is_pruned_after_a_day_and_kept_files_after_thirty(self):
        folder = self.data / "uploads"
        folder.mkdir(mode=0o700, exist_ok=True)
        old, fresh, kept = folder / (uploads.INCOMING + "a"), folder / (uploads.INCOMING + "b"), folder / "abc.png"
        for f in (old, fresh, kept):
            f.write_bytes(b"x")
        day_old = time.time() - 2 * 86400
        os.utime(old, (day_old, day_old))
        os.utime(kept, (day_old, day_old))
        self.assertEqual(uploads.prune(self.data), 1)
        self.assertEqual(sorted(os.listdir(folder)), sorted([fresh.name, kept.name]))

    def test_the_page_and_the_server_agree_on_the_limit(self):
        js = (Path(__file__).resolve().parent.parent / "web/static/app.js").read_text()
        self.assertEqual(int(re.search(r"UPLOAD_MAX_MB = (\d+)", js).group(1)) * 1024 * 1024, uploads.MAX_BYTES)


class UploadRouteTest(TempCase):
    def setUp(self):
        super().setUp()
        self.client = TestClient(create_app(self.db, data=self.data, config=self.config, adapters={}, background=False),
                                 base_url="http://localhost")

    def sign_in(self):
        from nightdesk import auth
        auth.set_passphrase(self.config, "correct horse battery")
        r = self.client.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)
        self.assertEqual(r.status_code, 200)

    def test_signed_in_and_same_origin_still_required(self):
        self.assertEqual(self.client.post("/api/uploads", content=b"abc", headers=ORIGIN).status_code, 401)
        self.sign_in()
        self.assertEqual(self.client.post("/api/uploads", content=b"abc",
                                          headers={"origin": "http://elsewhere.example"}).status_code, 403)

    def test_bigger_than_the_old_limit_and_streamed(self):
        self.sign_in()
        body = os.urandom(1024) * (30 * 1024)                                # 30 MB: over the old 25 MB limit
        r = self.client.post("/api/uploads", content=body, headers={**ORIGIN, "x-filename": "clip.mp4"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["size"], r.json()["name"]), (len(body), "clip.mp4"))
        self.assertEqual(Path(r.json()["path"]).stat().st_size, len(body))

    def test_too_big_and_no_room_say_so_and_leave_nothing(self):
        self.sign_in()
        with mock.patch.object(uploads, "MAX_BYTES", 100):
            r = self.client.post("/api/uploads", content=b"x" * 101, headers=ORIGIN)
        self.assertEqual(r.status_code, 413)
        self.assertIn("MB upload limit", r.json()["error"])
        with mock.patch.object(uploads.shutil, "disk_usage", return_value=Usage(10, 0, 1)):
            r = self.client.post("/api/uploads", content=b"x" * 10, headers=ORIGIN)
        self.assertEqual(r.status_code, 507)
        self.assertIn("free disk space", r.json()["error"])
        self.assertEqual([n for n in os.listdir(self.data / "uploads") if n.startswith(uploads.INCOMING)], [])
