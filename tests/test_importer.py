import json
import unittest

from nightdesk import importer, queries
from nightdesk.adapters.claude import Adapter
from tests.util import TempCase


def line(**d):
    return json.dumps(d, separators=(",", ":")) + "\n"


def user(uuid, text, ts="2026-01-01T00:00:00.000Z", **extra):
    return line(type="user", uuid=uuid, sessionId="sess-1", timestamp=ts, cwd="/work/demo",
                entrypoint="cli", message={"role": "user", "content": text}, **extra)


def assistant(uuid, text, ts="2026-01-01T00:00:05.000Z", tokens=(10, 20, 30)):
    return line(type="assistant", uuid=uuid, sessionId="sess-1", timestamp=ts,
                message={"role": "assistant", "model": "claude-test-1",
                         "content": [{"type": "tool_use", "id": "t"}, {"type": "text", "text": text}],
                         "usage": {"input_tokens": tokens[0], "cache_creation_input_tokens": tokens[1],
                                   "cache_read_input_tokens": tokens[2]}})


class ImporterTest(TempCase):
    def setUp(self):
        super().setUp()
        self.claude = self.tmp / "claude"
        self.proj = self.claude / "projects" / "-work-demo"
        self.proj.mkdir(parents=True)
        self.file = self.proj / "sess-1.jsonl"
        self.adapter = Adapter(self.claude)

    def run_import(self):
        return importer.import_all(self.db, {"claude": self.adapter})

    def test_import_then_incremental(self):
        self.file.write_text(
            line(type="mode", mode="normal", sessionId="sess-1")
            + user("u1", "fix the zebra crossing bug")
            + user("u-meta", "ignored", isMeta=True)
            + user("u-cmd", "<command-name>/clear</command-name>")
            + line(type="user", uuid="u-tool", sessionId="sess-1",
                   message={"role": "user", "content": [{"type": "tool_result", "content": "x"}]})
            + assistant("a1", "Fixed the crossing.")
            + line(type="ai-title", aiTitle="Zebra fix", sessionId="sess-1")
            + line(type="something-new", note='contains "type":"user" in text', sessionId="sess-1"))
        self.assertEqual(self.run_import(), {"files": 1, "changed": 1, "failed": 0})
        s = self.db.query("SELECT * FROM sessions")[0]
        self.assertEqual((s["status"], s["turns"], s["summary"], s["model"], s["context_tokens"], s["cwd"],
                          s["entrypoint"], s["first_message"]),
                         ("ended", 1, "Zebra fix", "claude-test-1", 60, "/work/demo", "cli",
                          "fix the zebra crossing bug"))
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM turns")[0][0], 2)
        self.assertEqual(self.run_import()["changed"], 0)

        with open(self.file, "a") as f:
            f.write(user("u2", "now the pelican one", ts="2026-01-02T00:00:00.000Z"))
            f.write('{"type":"assistant","uuid":"a2","half written')      # no newline yet
        self.assertEqual(self.run_import()["changed"], 1)
        s = self.db.query("SELECT turns, last_seen FROM sessions")[0]
        self.assertEqual((s["turns"], s["last_seen"]), (2, "2026-01-02T00:00:00.000Z"))
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM turns")[0][0], 3)

    def test_compact_makes_context_unknown(self):
        self.file.write_text(user("u1", "hello") + assistant("a1", "hi")
                             + line(type="system", subtype="compact_boundary", sessionId="sess-1"))
        self.run_import()
        self.assertIsNone(self.db.query("SELECT context_tokens FROM sessions")[0][0])

    def test_synthetic_entries_are_not_a_context_reading(self):
        self.file.write_text(user("u1", "hello") + assistant("a1", "hi") + line(
            type="assistant", uuid="a2", sessionId="sess-1",
            message={"model": "<synthetic>", "content": [{"type": "text", "text": "limit reached"}],
                     "usage": {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}))
        self.run_import()
        self.assertEqual(tuple(self.db.query("SELECT context_tokens, model FROM sessions")[0]), (60, "claude-test-1"))

    def test_search_and_noise(self):
        self.file.write_text(user("u1", "fix the zebra crossing bug") + assistant("a1", "Done."))
        (self.proj / "empty.jsonl").write_text(line(type="mode", mode="normal", sessionId="empty"))
        (self.proj / "sub").mkdir()
        (self.proj / "sub" / "agent.jsonl").write_text(user("x1", "sub agent work"))
        self.assertEqual(self.run_import()["files"], 2)       # the nested file is not a main transcript
        self.assertEqual(queries.sessions(self.db)["total"], 1)
        self.assertEqual(queries.sessions(self.db, noise=True)["total"], 2)
        hits = queries.search(self.db, 'zebra "crossing')       # stray quote must not be FTS syntax
        self.assertEqual(len(hits), 1)
        self.assertIn("\x02zebra\x03", hits[0]["snippet"])
        self.assertEqual(queries.search(self.db, "walrus"), [])
        self.assertEqual(queries.sessions(self.db, q="zebra")["total"], 1)

    def test_unparseable_line_is_counted_not_fatal(self):
        self.file.write_text('{"type":"user" broken\n' + user("u1", "still here"))
        self.run_import()
        self.assertEqual(self.db.query("SELECT turns FROM sessions")[0][0], 1)
        self.assertEqual(json.loads(self.db.query("SELECT skipped FROM import_state")[0][0]), {"unparseable": 1})


if __name__ == "__main__":
    unittest.main()
