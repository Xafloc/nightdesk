"""Audio, video and other files a session shows the owner (nd show; table `media`): kinds from the bytes, a
streamed copy by hash, key-shaped text refused, the bytes proven before they are served, and one Files list."""
import hashlib
import os
from unittest import mock

from starlette.testclient import TestClient

from nightdesk import auth, ledger, shown
from nightdesk.db import DB
from nightdesk.server import create_app
from tests.util import TempCase

ORIGIN = {"origin": "http://localhost"}
M4A = b"\x00\x00\x00\x20ftypM4A \x00\x00\x02\x00" + b"\x00" * 200
MP4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00" + b"\x01" * 300


class KindTest(TempCase):
    def test_kinds_come_from_the_bytes(self):
        cases = {"m4a": M4A, "mp4": MP4, "mov": b"\x00\x00\x00\x14ftypqt  \x00\x00", "mp3": b"ID3\x04\x00" + b"\x00" * 20,
                 "wav": b"RIFF\x24\x00\x00\x00WAVEfmt ", "ogg": b"OggS\x00\x02", "flac": b"fLaC\x00\x00",
                 "webm": b"\x1a\x45\xdf\xa3\x9f\x42\x86"}
        for kind, head in cases.items():
            self.assertEqual(shown.media_kind(head), kind)
        self.assertEqual(shown.media_kind(b"\xff\xfb\x90\x64" + b"\x00" * 8), "mp3")          # a bare frame
        for other in (b"\x00\x00\x00\x18ftypheic\x00\x00", b"PK\x03\x04zip", b"<html>", b"RIFF\x00\x00\x00\x00WEBPVP8"):
            self.assertEqual(shown.media_kind(other), "file")

    def test_download_names_are_plain(self):
        self.assertEqual(shown.file_name("/x/Where The Magic Lives.mp4", "mp4"), "Where The Magic Lives.mp4")
        self.assertEqual(shown.file_name("/x/song.bin", "m4a"), "song.m4a")                  # the bytes decide
        self.assertEqual(shown.file_name("/x/../a<b>?.tar.gz", "file"), "a_b_.tar.gz")
        self.assertEqual(shown.file_name("/x/.env", "file"), "env")


class SaveTest(TempCase):
    def setUp(self):
        super().setUp()
        with self.db as conn:
            self.sid, _ = ledger.ensure_session(conn, "claude", "song-conv", cwd=str(self.tmp / "karaoke"), name="Songs",
                                                name_source="user", turns=1)

    def put(self, name, data):
        p = self.tmp / name
        p.write_bytes(data)
        return str(p)

    def test_stored_once_by_hash_private_and_listed(self):
        mid, kind = shown.save_media(self.db, self.data, self.sid, self.put("take one.m4a", M4A), "first take")
        self.assertEqual(kind, "m4a")
        stored = self.data / "shown" / (hashlib.sha256(M4A).hexdigest() + ".m4a")
        self.assertEqual(stored.read_bytes(), M4A)
        self.assertEqual(stored.stat().st_mode & 0o777, 0o600)
        shown.save_media(self.db, self.data, self.sid, self.put("again.m4a", M4A))
        self.assertEqual(len([e for e in os.listdir(self.data / "shown") if not e.startswith(".")]), 1)
        rows = shown.media_for_session(self.db, self.sid)
        self.assertEqual([(r["name"], r["size"], r["caption"]) for r in rows],
                         [("take one.m4a", len(M4A), "first take"), ("again.m4a", len(M4A), "")])
        self.assertEqual(shown.media_path(self.db, self.data, mid)[1:3], ("audio/mp4", "m4a"))

    def test_refusals(self):
        with self.assertRaises(shown.NotAPicture):
            shown.save_media(self.db, self.data, self.sid, self.put("empty.mp4", b""))
        link = self.tmp / "link.mp4"
        link.symlink_to(self.put("real.mp4", MP4))
        with self.assertRaises(shown.NotAPicture):
            shown.save_media(self.db, self.data, self.sid, str(link))                      # never through a link
        with mock.patch.object(shown, "MAX_MEDIA", 100), self.assertRaises(shown.NotAPicture):
            shown.save_media(self.db, self.data, self.sid, self.put("big.mp4", MP4))
        with mock.patch.object(shown, "FREE_AFTER", 1 << 62), self.assertRaises(shown.NotAPicture):
            shown.save_media(self.db, self.data, self.sid, self.put("ok.mp4", MP4))
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM media")[0][0], 0)
        self.assertEqual([e for e in os.listdir(self.data / "shown")], [])                # nothing half-written left

    def test_a_secret_in_a_plain_file_is_refused_even_across_chunks(self):
        key = "gh" + "p_" + "A" * 40                                                       # made up, built at run time
        data = b"x" * 999 + b" " + key.encode() + b" tail"
        with mock.patch.object(shown, "CHUNK", 1010), self.assertRaises(shown.NotAPicture) as e:
            shown.save_media(self.db, self.data, self.sid, self.put("export.csv", data))  # the key spans two chunks
        self.assertIn("GitHub", str(e.exception))
        self.assertNotIn(key, str(e.exception))
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM media")[0][0], 0)

    def test_a_changed_file_is_never_served(self):
        mid, _ = shown.save_media(self.db, self.data, self.sid, self.put("clip.mp4", MP4))
        path = shown.media_path(self.db, self.data, mid)[0]
        os.chmod(path, 0o600)
        path.write_bytes(MP4[:-1] + b"\x02")                                                # same size, other bytes
        self.assertIsNone(shown.media_path(self.db, self.data, mid))
        self.assertIsNone(shown.media_path(self.db, self.data, 999))

    def test_pruned_after_thirty_days(self):
        shown.save_media(self.db, self.data, self.sid, self.put("old.mp4", MP4))
        stale = self.data / "shown" / ".incoming-1-1"
        stale.write_bytes(b"half")
        os.utime(stale, (1, 1))
        with self.db as conn:
            conn.execute("UPDATE media SET ts='2020-01-01T00:00:00.000Z'")
        self.assertEqual(shown.prune(self.db, self.data), 1)
        self.assertEqual(os.listdir(self.data / "shown"), [])


class ServeTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")
        with self.db as conn:
            self.sid, _ = ledger.ensure_session(conn, "claude", "song-conv", cwd=str(self.tmp / "karaoke"), name="Songs",
                                                name_source="user", turns=1)
        (self.tmp / "song.m4a").write_bytes(M4A)
        (self.tmp / "notes.zip").write_bytes(b"PK\x03\x04" + b"z" * 50)
        self.audio, _ = shown.save_media(self.db, self.data, self.sid, str(self.tmp / "song.m4a"), "chorus")
        self.zip, _ = shown.save_media(self.db, self.data, self.sid, str(self.tmp / "notes.zip"))
        self.c = TestClient(create_app(self.db, data=self.data, config=self.config, adapters={}, background=False),
                            base_url="http://localhost")

    def login(self):
        auth.set_passphrase(self.config, "correct horse battery")
        self.c.post("/api/login", json={"passphrase": "correct horse battery"}, headers=ORIGIN)

    def test_only_signed_in(self):
        self.assertEqual(self.c.get(f"/api/media/{self.audio}").status_code, 401)
        self.assertEqual(self.c.get("/api/files").status_code, 401)

    def test_audio_plays_inline_with_ranges_and_other_files_only_download(self):
        self.login()
        r = self.c.get(f"/api/media/{self.audio}")
        self.assertEqual((r.status_code, r.content), (200, M4A))
        self.assertEqual(r.headers["content-type"], "audio/mp4")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertIn("sandbox", r.headers["content-security-policy"])
        self.assertNotIn("attachment", r.headers.get("content-disposition", ""))
        r = self.c.get(f"/api/media/{self.audio}", headers={"Range": "bytes=0-9"})
        self.assertEqual((r.status_code, r.content), (206, M4A[:10]))                       # video can seek
        r = self.c.get(f"/api/media/{self.audio}?download=1")
        self.assertIn('attachment; filename="song.m4a"', r.headers["content-disposition"])
        r = self.c.get(f"/api/media/{self.zip}")
        self.assertEqual(r.headers["content-type"], "application/octet-stream")
        self.assertIn("attachment", r.headers["content-disposition"])                        # never opened here
        self.assertEqual(self.c.get("/api/media/9999").status_code, 404)

    def test_one_files_list_for_the_office(self):
        self.login()
        files = self.c.get("/api/files").json()["files"]
        self.assertEqual([(f["type"], f["name"], f["session_name"], f["project"]) for f in files],
                         [("media", "notes.zip", "Songs", "karaoke"), ("media", "song.m4a", "Songs", "karaoke")])
        t = self.c.get(f"/api/sessions/{self.sid}/turns").json()
        self.assertEqual([m["name"] for m in t["media"]], ["song.m4a", "notes.zip"])


class CliTest(TempCase):
    def test_nd_show_sends_audio_to_media(self):
        import subprocess, sys
        self.db.close()
        self.db = DB(self.data / "nightdesk.sqlite")
        f = self.tmp / "Heaven.m4a"
        f.write_bytes(M4A)
        env = {k: v for k, v in os.environ.items()}
        env.update(NIGHTDESK_DATA=str(self.data), NIGHTDESK_CONFIG=str(self.config), CLAUDE_CODE_SESSION_ID="sess-9")
        p = subprocess.run([sys.executable, "-m", "nightdesk", "show", str(f), "--caption", "final mix"],
                           capture_output=True, text=True, env=env, timeout=30, stdin=subprocess.DEVNULL)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("(m4a)", p.stdout)
        self.assertEqual([tuple(r) for r in self.db.query("SELECT kind, name, caption FROM media")],
                         [("m4a", "Heaven.m4a", "final mix")])
