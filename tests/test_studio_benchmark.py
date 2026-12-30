"""Exercise accounting with isolated synthetic receipts. No inference server."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from recue.studio import benchmark as bench


def fixture():
    cases = [dict(at=x, text=f"Signal {x}", source="office", key=f"Q-{x}",
                  case_id=f"item-{x}", scene="daily", expect=expect)
             for x, expect in enumerate(("alert", "alert", "ignore", "digest"))]
    turns = [dict(at=2.5, kind="chat", text="two plus six", answer="8"),
             dict(at=8.0, kind="edit", text="edit", answer="meeting")]
    events = [dict(id=f"e{i}", at=100 + i, route=c["expect"], text=c["text"], source=c["source"])
              for i, c in enumerate(cases)]
    msgs = [dict(role="alert", event_id="e0", at=101.0),
            dict(role="alert", event_id="e1", at=106.001),
            dict(role="alert", event_id="e2", at=102.5),
            dict(role="digest", event_ids=["e3"], at=107.5, text="summary"),
            dict(role="assistant", reply_to="u1", text="8", kind="chat", first_ms=90, ms=250),
            dict(role="assistant", reply_to="u2", text="ok", kind="edit", ms=100)]
    calls = [dict(input=8, output=2, kind="route", event_id=e["id"]) for e in events]
    calls.extend([dict(input=8, output=2, kind="chat", event_id="u1"),
                  dict(input=8, output=2, kind="edit", event_id="u2"),
                  dict(input=8, output=2, kind="retry", event_id="e2")])
    raw = dict(event_ids=[e["id"] for e in events], user_ids=["u1", "u2"], messages=msgs,
               model=dict(model="test", slots=1), drained=True, rule="meeting", version=2,
               events=events, calls=calls, tokens=70, input=56, output=14, peak=1, missing=0,
               wall_ms=8001, max_submit_lag_ms=0)
    return raw, cases, turns


class ScoringTests(unittest.TestCase):
    def test_visible_receipts_and_full_accounting(self):
        d = bench.assess(*fixture(), 1, "direct")
        self.assertEqual((d["signal_tokens"], d["other_tokens"], d["tokens"]), (50, 20, 70))
        self.assertEqual(d["late"], ["item-1"])
        self.assertEqual(d["missed_rate"], .5)
        self.assertEqual(d["unwanted_rate"], 2 / 3)
        self.assertEqual(d["missing_digest"], [])
        self.assertEqual(d["chat_ok"], 1)
        self.assertEqual(d["chat_first_p95_ms"], 90)
        self.assertEqual(d["errors"], [])

    def test_recovery_never_cancels_new_miss_or_repeated_interruption(self):
        raw, cases, turns = fixture()
        d = bench.assess(raw, cases, turns, 1, "direct")
        raw["messages"].pop(0)
        raw["messages"][0]["at"] = 102.0
        raw["messages"].append(dict(role="alert", event_id="e2", at=103.0))
        raw["messages"][3]["text"] = "18"
        r = bench.assess(raw, cases, turns, 1, "recue")
        pair = bench.compare(d, r)
        self.assertEqual(pair["added_misses"], ["item-0"])
        self.assertEqual(pair["recovered"], ["item-1"])
        self.assertEqual(pair["added_unwanted"], ["item-2"])
        self.assertEqual(pair["avoided"], ["item-1"])
        self.assertEqual(r["chat_ok"], 0)
        self.assertFalse(pair["budget_met"])

    def test_missing_usage_invalidates_ratio(self):
        raw, cases, turns = fixture()
        base = bench.assess(raw, cases, turns, 1, "direct")
        raw["missing"] = 1
        r = bench.assess(raw, cases, turns, 1, "recue")
        self.assertIsNone(bench.compare(base, r)["budget_met"])
        raw["tokens"] += 1
        with self.assertRaisesRegex(ValueError, "ledger"):
            bench.assess(raw, cases, turns, 1, "recue")

    def test_omitted_delivery_and_unattributed_post(self):
        raw, cases, turns = fixture()
        raw["calls"][0]["event_id"] = "e1"
        self.assertTrue(bench.assess(raw, cases, turns, 1, "direct")["errors"])
        raw["messages"][0]["event_id"] = "missing"
        with self.assertRaisesRegex(ValueError, "Unattributed"):
            bench.assess(raw, cases, turns, 1, "recue")

    def test_offline_rebuild(self):
        raw, cases, turns = fixture()
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            bench._save(out / "input.json", dict(slots=[1], cases=cases, turns=turns))
            for mode in ("direct", "recue"):
                bench._save(out / f"{mode}-1.json", raw)
            bench.main(["--out", str(out), "--rescore"])
            summary = json.loads((out / "summary.json").read_text(encoding="utf8"))
            self.assertEqual(summary["comparisons"][0]["ratio"], 1)
            report = (out / "report.md").read_text(encoding="utf8")
            self.assertIn("100.00%", report)
            width = None
            for line in report.splitlines():
                if line.startswith("|"):
                    self.assertEqual(line.count("|"), width or line.count("|"))
                    width = line.count("|")
                else:
                    width = None

    def test_no_fixture_labels_in_requests(self):
        raw, cases, turns = fixture()
        elapsed, seen, digests = [0.0], [], []

        class TestStudio:
            def signal(self, **fields):
                seen.append(fields)
                return f"e{len(seen)-1}"

            def chat(self, text):
                return "u1" if text == turns[0]["text"] else "u2"

            def wait_idle(self, timeout):
                return True

            def digest(self):
                digests.append(elapsed[0])

            def state(self, full):
                return deepcopy(raw)

        observed = bench.replay(TestStudio(), cases, turns, 10, clock=lambda: elapsed[0],
                                sleep=lambda n: elapsed.__setitem__(0, elapsed[0] + n))
        self.assertEqual(digests, [7.5, 8])
        self.assertEqual(len(seen), len(cases))
        self.assertTrue(all(set(item) == {"text", "source", "key"} for item in seen))
        self.assertEqual(observed["user_ids"], raw["user_ids"])
        self.assertEqual(observed["event_ids"], raw["event_ids"])


if __name__ == "__main__":
    unittest.main()
