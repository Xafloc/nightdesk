import json
import unittest

from nightdesk import ledger, queries, readings
from tests.util import TempCase


class ReadingsTest(TempCase):
    def write(self, asid, read_at, ctx=None, limits=None):
        (self.data / "status" / f"{asid}.json").write_text(json.dumps({
            "v": 1, "read_at": read_at, "agent": "claude", "agent_session_id": asid,
            "model": {"id": "m", "display_name": "M"}, "context_window": ctx, "rate_limits": limits}))

    def test_zero_tokens_means_not_measured_yet(self):
        self.write("a", 100.0, ctx={"used_percentage": 0, "total_input_tokens": 0, "context_window_size": 1000})
        self.write("b", 100.0, ctx={"used_percentage": 26, "total_input_tokens": 260, "context_window_size": 1000})
        self.assertEqual(readings.ingest(self.db, self.data), 2)
        got = {r["agent_session_id"]: (r["ctx_pct"], r["ctx_tokens"])
               for r in self.db.query("SELECT * FROM readings")}
        self.assertEqual(got, {"a": (None, None), "b": (26, 260)})
        self.assertEqual(readings.ingest(self.db, self.data), 0)      # unchanged files are not re-read

    def test_usage_is_the_vendors_number_or_nothing(self):
        self.assertEqual(readings.usage(self.db, "claude")["windows"], [])
        now = 1_000_000.0
        self.write("a", now - 30, limits={
            "five_hour": {"used_percentage": 40, "resets_at": now + 9000},      # half of 5 h left
            "seven_day": {"used_percentage": 3, "resets_at": now - 5},          # already over
            "mystery_cap": {"used_percentage": 9, "resets_at": now + 50}})
        self.write("b", now - 10)                                              # newer, but carries no limits
        readings.ingest(self.db, self.data)
        u = readings.usage(self.db, "claude", now=now)
        self.assertEqual(u["age_seconds"], 30)
        by = {w["key"]: w for w in u["windows"]}
        self.assertEqual((by["five_hour"]["used_pct"], by["five_hour"]["elapsed_pct"]), (40, 50.0))
        self.assertEqual((by["seven_day"]["state"], by["seven_day"]["used_pct"]), ("not_started", None))
        self.assertEqual((by["mystery_cap"]["used_pct"], by["mystery_cap"]["elapsed_pct"]), (9, None))
        self.assertEqual([w["key"] for w in u["windows"]], ["five_hour", "seven_day", "mystery_cap"])

    def test_a_reading_without_limits_keeps_the_last_real_ones(self):
        self.write("a", 100.0, limits={"five_hour": {"used_percentage": 40, "resets_at": 9e9}})
        readings.ingest(self.db, self.data)
        self.write("a", 200.0)
        readings.ingest(self.db, self.data)
        self.assertIsNotNone(self.db.query("SELECT rate_limits FROM readings")[0][0])

    def test_sessions_carry_the_reported_percentage_and_sort_by_it(self):
        with self.db as conn:
            for asid in ("a", "b", "c"):
                ledger.ensure_session(conn, "claude", asid, turns=1, cwd="/w/" + asid)
        self.write("a", 1.0, ctx={"used_percentage": 10, "total_input_tokens": 5})
        self.write("b", 1.0, ctx={"used_percentage": 70, "total_input_tokens": 5})
        readings.ingest(self.db, self.data)
        rows = queries.sessions(self.db, sort="context")["sessions"]
        self.assertEqual([(r["project"], r["context_pct"]) for r in rows], [("b", 70), ("a", 10), ("c", None)])
        self.assertEqual(queries.sessions(self.db, sort="drop table")["total"], 3)   # unknown sort is ignored

    def test_garbage_file_is_skipped(self):
        (self.data / "status" / "x.json").write_text("{nope")
        self.assertEqual(readings.ingest(self.db, self.data), 0)


if __name__ == "__main__":
    unittest.main()
