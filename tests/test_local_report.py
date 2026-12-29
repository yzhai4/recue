"""Regression cases for admission checks and time aggregation."""

import unittest
from dataclasses import asdict, replace

from recue.live.analysis import compare_pairs, trace_check
from recue.live.cases import Signal, digest
from recue.live.client import prompts, request_hash


class ReportChecks(unittest.TestCase):
    def test_deltas_use_pairs_and_reject_prompt_mismatch(self):
        def observation(first, request="match"):
            return dict(first=first, complete=first+5, wait=0, request=request, text="好的")

        pairs = {
            ("1", 1, "s-A", "e1"):dict(direct=observation(11), recue=observation(10)),
            ("1", 2, "s-A", "e1"):dict(direct=observation(90), recue=observation(99))
        }
        result = compare_pairs(pairs)["1"]["recue_minus_direct"]
        self.assertEqual(result["ms"]["first"]["p50"], -1)
        self.assertEqual(result["ms"]["complete"]["p95"], 9)
        self.assertEqual(result["earlier_first"], 1)
        pairs["1",1,"s-A","e1"]["recue"]["request"] = "not paired"
        with self.assertRaisesRegex(ValueError, "prompts differ"):
            compare_pairs(pairs)

    def test_full_local_work_still_occupies_a_worker(self):
        a = Signal(0, "q", "q", "chat", "时间？")
        b = Signal(1, "b", "b", "office", "收到。", "松林", "B1", "group")
        c = replace(b, t=2, id="c", ref="c", job="B2")
        events = [a,b,c]
        chat = dict(seq=0, kind="chat", ids=["q"], start=.1, end=80, applied=81,
                    text="12:00", raw="12:00", first=30, request=request_hash(prompts("chat",[a])),
                    retry=False, kept=[], prompt=4, output=3, cached=0, finish="stop")
        local = dict(seq=1, kind="route", ids=["b","c"], start=65, end=66, applied=67,
                     text="NN", raw=None, first=None, request=None, retry=False, kept=[],
                     prompt=0, output=0, cached=None, finish="local", server_ms=None)
        run = dict(method="recue", arm="recue", slots=1, inputs=digest([asdict(e) for e in events]),
                   arrivals=[0,1,2], actions={"model":3}, calls=[local,chat], end=90,
                   admitted_peak=1, activity=[1,2], invalid=0, alerts=[], expired=[], mode=None)
        with self.assertRaisesRegex(ValueError, "admission cap"):
            trace_check(run, events)
        run.update(slots=2, admitted_peak=2, activity=[1,2,0])
        self.assertEqual(trace_check(run, events), 1)
        local.update(start=3)
        with self.assertRaisesRegex(ValueError, "partial batch"):
            trace_check(run, events)


if __name__ == "__main__":
    unittest.main()
