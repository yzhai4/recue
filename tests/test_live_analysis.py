"""Offline checks. No inference or latency claims from these fixtures."""

import copy
import unittest
from collections import Counter
from dataclasses import asdict, replace

from recue.live.analysis import Group, answer_ok, assess, distribution, trace_check
from recue.live.cases import PROFILES, build, cases, digest, manifest
from recue.live.client import now_ms, request_hash
from recue.live.runner import schedule
from recue.live.runtime import local_action, replay_live


class PairedDesign(unittest.TestCase):
    def test_inputs_are_matched(self):
        self.assertEqual(len(manifest()), 36)
        for i in range(len(cases())):
            shared = None
            for b, n in zip("ABC", (4, 2, 3)):
                events, key = build(i, b)
                self.assertEqual(len(key["goals"]), n)
                self.assertEqual(len(key["questions"]), 3)
                self.assertEqual(len(events), 16 if PROFILES[i % 4] == "quiet" else 64)
                self.assertEqual(len(events), len({s.id for s in events}))
                self.assertEqual([s.t for s in events], sorted(s.t for s in events))
                stripped = [replace(e, body="") if e.source == "edit" else e for e in events]
                if shared:
                    self.assertEqual(shared, stripped)
                shared = stripped
                by_id = {s.id: s for s in events}
                for s in events:
                    if s.id != s.ref:
                        src = by_id[s.ref]
                        self.assertLess(src.t, s.t)
                        self.assertEqual(src, replace(s, t=src.t, id=src.id))

    def test_work_per_block_and_reverse_order(self):
        blocks = list(schedule(2))
        self.assertEqual([n for _, n, _ in blocks], [1, 2, 2, 1])
        order = {}
        for r, slots, items in blocks:
            self.assertEqual(len(items), 156)
            model_items = Counter()
            for i, b, method in items:
                events, _ = build(i, b)
                if method == "alone":
                    self.assertEqual(b, "A")
                    continue
                order.setdefault((r, slots, i, b), []).append(method)
                for e in events:
                    model_items[method] += local_action(e, method, e.id != e.ref) == "model"
            self.assertEqual(model_items, dict(direct=1872, dedup=1440, filtered=972, recue=972))
        for (r, n, i, b), values in order.items():
            self.assertEqual(values, order[1-r, n, i, b][::-1])


class ScoreTest(unittest.TestCase):
    def test_conservative_questions(self):
        self.assertFalse(answer_ok("M19 已恢复，之前 OOM。", {"job":"M19"}))
        self.assertFalse(answer_ok("有内存溢出。", {"job":"M19"}))
        self.assertTrue(answer_ok("M19 状态是 oom。", {"job":"M19"}))
        self.assertTrue(answer_ok("一共 18 次。", {"number":18}))
        self.assertFalse(answer_ok("需要18次，共19次。", {"number":18}))
        self.assertTrue(answer_ok("14：35。", {"time":"14:35"}))
        self.assertFalse(answer_ok("14:35 或 14:45。", {"time":"14:35"}))

    def test_zero_denominator_and_nearest_rank(self):
        self.assertEqual(distribution(range(1, 21))["p95"], 19)
        self.assertIsNone(distribution([])["p95"])
        g = Group()
        g.add(Counter(required=1), {})
        self.assertIsNone(g.metrics()["false_pct"])
        self.assertEqual(g.metrics()["recall_pct"], 0.0)
        g.add(Counter(visible=1, false=1), {})
        self.assertEqual(g.metrics()["false_pct"], 100.0)

    def test_receipts_and_charges(self):
        class Dummy:
            def infer(self, prompt, origin):
                start = now_ms(origin)
                return dict(start=start, first=start, end=now_ms(origin), request=request_hash(prompt),
                            cached=0, prompt=1, output=1, finish="stop", text="N")
        events, truth = build(0, "A")
        events = tuple(replace(s, t=0) for s in events)
        row = replay_live(events, "direct", 1, Dummy())
        row.update(activity=[1, 1], poll_errors=0, inputs=digest([asdict(e) for e in events]))
        counts, _, issues = assess(row, events, truth)
        self.assertEqual(counts["tokens"], 2*len(events))
        self.assertEqual(counts["miss"], 4)
        self.assertEqual(counts["visible"], 0)
        self.assertEqual(len(issues), 8)
        for op in ("fake", "partial", "cost", "clock", "prompt", "samples", "retry"):
            with self.subTest(op=op), self.assertRaises(ValueError):
                modified = copy.deepcopy(row)
                first = modified["calls"][0]
                if op == "fake":
                    modified["alerts"].append({})
                elif op == "partial":
                    modified["calls"].pop()
                elif op == "cost":
                    first["prompt"] = 0
                elif op == "clock":
                    first["start"] = -1
                elif op == "prompt":
                    first["request"] = "wrong"
                elif op == "samples":
                    modified["activity"] = [0, 0]
                else:
                    first["retry"] = True
                trace_check(modified, events)


if __name__ == "__main__":
    unittest.main()
