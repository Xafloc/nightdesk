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


class TokenTest(ImporterTest):
    def reply(self, uuid, mid, ts, tokens=(1, 2, 3, 4), **extra):
        return line(type="assistant", uuid=uuid, sessionId="sess-1", timestamp=ts,
                    message={"id": mid, "model": "claude-test-1", "content": [{"type": "text", "text": "ok " + uuid}],
                             "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1],
                                       "cache_read_input_tokens": tokens[2], "cache_creation_input_tokens": tokens[3]}},
                    **extra)

    def totals(self):
        return {(r["kind"]): (r["input"], r["output"], r["cache_read"], r["cache_write"], r["replies"])
                for r in self.db.query("SELECT kind, SUM(input) input, SUM(output) output, SUM(cache_read) cache_read,"
                                       " SUM(cache_write) cache_write, SUM(replies) replies FROM token_days GROUP BY kind")}

    def test_a_reply_written_as_several_lines_is_counted_once(self):
        ts = "2026-03-04T12:00:00.000Z"
        self.file.write_text(user("u1", "go") + self.reply("a1", "msg-1", ts) + self.reply("a2", "msg-1", ts))
        self.run_import()
        self.assertEqual(self.totals(), {"main": (1, 2, 3, 4, 1)})
        with open(self.file, "a") as f:                       # the same reply continues in the next pass
            f.write(self.reply("a3", "msg-1", ts) + self.reply("a4", "msg-2", ts, tokens=(10, 20, 30, 40)))
        self.run_import()
        self.assertEqual(self.totals(), {"main": (11, 22, 33, 44, 2)})

    def test_sub_agents_are_counted_apart_and_weeks_add_up(self):
        from nightdesk import queries
        self.file.write_text(user("u1", "go") + self.reply("a1", "m1", "2026-03-04T12:00:00.000Z", tokens=(100, 50, 7, 50)))
        sub = self.proj / "sess-1" / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-x.jsonl").write_text(self.reply("s1", "sm1", "2026-03-05T12:00:00.000Z", tokens=(10, 20, 9, 70)))
        self.run_import()
        self.assertEqual(self.totals(), {"main": (100, 50, 7, 50, 1), "sub": (10, 20, 9, 70, 1)})
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM sessions")[0][0], 1)     # filed under the parent
        self.assertEqual(self.db.query("SELECT COUNT(*) FROM turns")[0][0], 2)        # sub-agent prose is not kept
        w = queries.token_weeks(self.db)
        self.assertEqual(len(w), 1)
        self.assertEqual((w[0]["start"], w[0]["tokens"], w[0]["output"], w[0]["cache_read"], w[0]["sub_tokens"]),
                         ("2026-03-02", 300, 70, 16, 100))
        self.assertEqual([(p["project"], p["share"]) for p in w[0]["projects"]], [("demo", 100.0)])
        self.run_import()
        self.assertEqual(self.totals()["sub"], (10, 20, 9, 70, 1))                    # a second pass adds nothing

    def test_projects_and_heatmap(self):
        from nightdesk import queries
        self.file.write_text(user("u1", "one", ts="2026-03-04T12:00:00.000Z") + user("u2", "two", ts="2026-03-04T13:00:00.000Z")
                             + user("u3", "three", ts="2026-05-01T12:00:00.000Z"))
        self.run_import()
        p = queries.projects(self.db)
        self.assertEqual([(x["project"], x["sessions"], x["turns"]) for x in p], [("demo", 1, 3)])
        h = queries.heatmap(self.db, 2026)
        self.assertEqual((h["turns"], h["sessions"], h["active_days"], h["busiest"]["turns"], h["years"]), (3, 1, 2, 2, [2026]))
        self.assertEqual(queries.heatmap(self.db, 2020)["turns"], 0)
