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

    def test_a_file_named_png_that_is_not_one_is_never_a_picture(self):
        f = self.tmp / "evil.png"
        f.write_text("<svg onload=alert(1)>")
        p = self.nd("show", str(f))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("(file)", p.stdout)                                       # a download only, never drawn
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM shown")[0][0], 0)
        self.assertEqual([tuple(r) for r in self.db.query("SELECT kind, name FROM media")], [("file", "evil.png")])


class PageTest(TempCase):
    def test_the_page_asks_by_row_number_and_the_hook_tells_sessions(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "web" / "static" / "app.js").read_text()
        self.assertIn('"/api/shown/" + p.id', js)
        self.assertIn("show FILE", (root / "hooks" / "nightdesk_hook.py").read_text())
        self.assertIn("ND show FILE", (root / "templates" / "agents" / "chief.md").read_text())


PDF_BYTES = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"


class DocumentTest(TempCase):
    def test_kinds_by_bytes_and_name(self):
        self.assertEqual(shown.doc_kind(PDF_BYTES, "anything.bin"), "pdf")           # a PDF by its bytes
        self.assertEqual(shown.doc_kind(b"# Plan\n", "plan.md"), "md")
        self.assertEqual(shown.doc_kind(b"# Plan\n", "PLAN.Markdown"), "md")
        self.assertEqual(shown.doc_kind("café notes".encode(), "notes.txt"), "txt")
        for data, name, why in ((b"print(1)", "x.py", "Only PNG and JPEG"), (b"a\x00b", "x.txt", "not plain text"),
                                (b"\xff\xfe\x00", "x.md", "not plain text"), (b"\xc3\x28", "x.txt", "not UTF-8")):
            with self.assertRaisesRegex(shown.NotAPicture, why):
                shown.doc_kind(data, name)

    def test_names_are_plain_and_keep_the_right_extension(self):
        self.assertEqual(shown.safe_name("/x/../../etc/passwd", "txt"), "passwd.txt")
        self.assertEqual(shown.safe_name('/x/a"b;<c>.md', "md"), "a_b_c.md")
        self.assertEqual(shown.safe_name("/x/!!!.md", "md"), "document.md")
        self.assertEqual(shown.safe_name("/x/report.exe", "pdf"), "report.pdf")

    def test_stored_by_hash_capped_and_a_key_is_refused(self):
        did = shown.save_doc(self.db, self.data, "s", b"# Plan\nShip it.\n", "/w/plan.md", "the plan")
        data, ctype, kind, name = shown.load_doc(self.db, self.data, did)
        self.assertEqual((data, kind, name), (b"# Plan\nShip it.\n", "md", "plan.md"))
        self.assertTrue((self.data / "shown" / (hashlib.sha256(data).hexdigest() + ".md")).exists())
        with self.assertRaisesRegex(shown.NotAPicture, "empty"):
            shown.save_doc(self.db, self.data, "s", b"", "e.txt")
        with self.assertRaisesRegex(shown.NotAPicture, "over 10 MB"):
            shown.save_doc(self.db, self.data, "s", b"a" * (shown.MAX_BYTES + 1), "big.txt")
        key = ("sk-" + "ant-" + "Q" * 30).encode()
        with self.assertRaisesRegex(shown.NotAPicture, "Anthropic key"):
            shown.save_doc(self.db, self.data, "s", b"token: " + key, "leak.txt")
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM shared")[0][0], 1)

    def test_prune_forgets_old_documents_and_their_files(self):
        did = shown.save_doc(self.db, self.data, "s", PDF_BYTES, "/w/report.pdf")
        f = self.data / "shown" / (hashlib.sha256(PDF_BYTES).hexdigest() + ".pdf")
        self.assertTrue(f.exists())
        with self.db as conn:
            conn.execute("UPDATE shared SET ts='2000-01-01T00:00:00.000Z' WHERE id=?", (did,))
        shown.prune(self.db, self.data)
        self.assertFalse(f.exists())
        self.assertIsNone(shown.load_doc(self.db, self.data, did))


class DocumentServeTest(ServeTest):
    def test_text_is_plain_inline_and_downloads_by_name_pdf_only_downloads(self):
        t = shown.save_doc(self.db, self.data, "s", b"# Plan\n<script>alert(1)</script>\n", "/w/plan.md")
        p = shown.save_doc(self.db, self.data, "s", PDF_BYTES, "/w/report.pdf")
        self.assertEqual(self.client.get(f"/api/shared/{t}").status_code, 401)
        self.sign_in()
        r = self.client.get(f"/api/shared/{t}")
        self.assertEqual((r.status_code, r.headers["content-type"], r.headers["content-disposition"]),
                         (200, "text/plain; charset=utf-8", "inline"))
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertIn("sandbox", r.headers["content-security-policy"])
        r = self.client.get(f"/api/shared/{t}?download=1")
        self.assertEqual(r.headers["content-disposition"], 'attachment; filename="plan.md"')
        r = self.client.get(f"/api/shared/{p}")
        self.assertEqual((r.headers["content-type"], r.headers["content-disposition"]),
                         ("application/pdf", 'attachment; filename="report.pdf"'))
        for path in ("/api/shared/999", "/api/shared/..%2Fnightdesk.sqlite", "/api/shared/abc"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_the_conversation_lists_the_sessions_documents(self):
        with self.db as conn:
            sid, _ = ledger.ensure_session(conn, "claude", "abc", name="Demo", name_source="user", turns=1)
        shown.save_doc(self.db, self.data, sid, b"notes", "/w/notes.txt", "my notes")
        shown.save_doc(self.db, self.data, "someone-else", b"other", "/w/other.txt")
        self.sign_in()
        d = self.client.get(f"/api/sessions/{sid}/turns").json()
        self.assertEqual([(x["name"], x["caption"], x["kind"]) for x in d["shared"]], [("notes.txt", "my notes", "txt")])


class DocumentCliTest(CliTest):
    def test_a_session_shares_a_document_and_other_files_are_downloads(self):
        f = self.tmp / "plan.md"
        f.write_text("# Plan\n\n- ship it\n")
        p = self.nd("show", str(f), "--caption", "the plan")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Shown as document", p.stdout)
        rows = shown.docs_for_session(self.db, session_id("claude", "sess-1"))
        self.assertEqual([(r["name"], r["caption"]) for r in rows], [("plan.md", "the plan")])
        g = self.tmp / "tool.sh"
        g.write_text("echo hi")
        p = self.nd("show", str(g))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.db.query("SELECT kind FROM media")[0][0], "file")


class DocumentPageTest(TempCase):
    def test_text_is_drawn_safely_with_copy_and_download(self):
        js = (Path(__file__).resolve().parent.parent / "web" / "static" / "app.js").read_text()
        fn = js[js.index("function sharedDoc("):js.index("function md(text)")]
        self.assertIn('el("pre", "doctext", t)', fn)            # textContent, never innerHTML
        self.assertNotIn("innerHTML", fn)
        self.assertIn("navigator.clipboard.writeText", fn)
        self.assertIn('"/api/shared/" + x.id + "?download=1"', fn)
        self.assertIn('x.kind === "pdf"', fn)


class FilesListTest(TempCase):
    def test_a_projects_files_from_every_session_newest_first(self):
        proj, other = str(self.tmp / "orchard"), str(self.tmp / "pears")
        with self.db as conn:
            a, _ = ledger.ensure_session(conn, "claude", "a", cwd=proj, name="Orchard", name_source="user", turns=1)
            b, _ = ledger.ensure_session(conn, "claude", "b", cwd=proj, name="Orchard 2", name_source="user", turns=1)
            c, _ = ledger.ensure_session(conn, "claude", "c", cwd=other, name="Pears", name_source="user", turns=1)
        shown.save(self.db, self.data, a, png(), "the board")
        shown.save_doc(self.db, self.data, b, b"# Plan\n", "/w/plan.md", "the plan")
        shown.save_doc(self.db, self.data, c, b"not ours", "/w/pears.txt")
        with self.db as conn:                                                # the plan came later
            conn.execute("UPDATE shared SET ts='2999-01-01T00:00:00.000Z' WHERE name='plan.md'")
        files = shown.files_for_project(self.db, proj)
        self.assertEqual([(f["type"], f["name"] or f["caption"], f["session_name"]) for f in files],
                         [("doc", "plan.md", "Orchard 2"), ("picture", "the board", "Orchard")])
        self.assertEqual(shown.files_for_project(self.db, str(self.tmp / "nowhere")), [])

    def test_the_card_and_the_interact_window_list_them(self):
        from nightdesk import cards
        proj = self.tmp / "orchard"
        proj.mkdir()
        with self.db as conn:
            a, _ = ledger.ensure_session(conn, "claude", "a", cwd=str(proj), name="Orchard", name_source="user", turns=1)
        shown.save_doc(self.db, self.data, a, b"notes", "/w/notes.txt")
        c = cards.card(self.db, "orchard")
        self.assertEqual([f["name"] for f in c["files"]], ["notes.txt"])
        self.assertIn("Shared by its sessions (1, newest first):", cards.lines(c))
        js = (Path(__file__).resolve().parent.parent / "web" / "static" / "app.js").read_text()
        self.assertIn('btn("Files · " + nfiles', js)                      # the Interact header
        self.assertIn("filesList(c.files, true)", js)                      # the project card
        fn = js[js.index("function filesList("):js.index("function sharedDoc(")]
        self.assertNotIn("innerHTML", fn)
        self.assertIn('"/api/shared/" + f.id + "?download=1"', fn)


class DocViewerTest(TempCase):
    def test_the_viewer_fills_its_window_and_keeps_its_buttons_in_the_footer(self):
        root = Path(__file__).resolve().parent.parent
        js = (root / "web" / "static" / "app.js").read_text()
        css = (root / "web" / "static" / "app.css").read_text()
        fn = js[js.index("function docViewer("):js.index("function sharedDoc(")]
        self.assertIn('modal(f.name, "wide docwin")', fn)
        for b in ('m.foot.appendChild(btn("Copy"', "m.foot.appendChild(dl)", 'm.foot.appendChild(btn("Close"'):
            self.assertIn(b, fn)                                          # beside Close, never scrolled away
        self.assertNotIn("innerHTML", fn)
        self.assertIn(".modal.wide.docwin .mbody > .docview { flex: 1 1 auto;", css)
        self.assertIn("max-height: none; overflow: auto;", css)          # not the 9-line cap on turns
        self.assertIn('btn("Open", "tiny", () => docViewer(f))', js)
