"""Counterexamples for the new office adapter. No server needed."""

import copy
import unittest
from dataclasses import asdict, replace

from recue.live import cases, transfer
from recue.live.adapter import OfficeClient, plan
from recue.live.analysis import assess, trace_check
from recue.live.client import prompts, request_hash, now_ms
from recue.live.runtime import replay_live


def ordinary(i, body):
    return cases.Signal(0, f"u{i}", f"u{i}", "office", body, "松林", f"B{i}", "group")


class TransferDesign(unittest.TestCase):
    def test_only_office_text_changes(self):
        self.assertEqual(len(transfer.manifest()), 36)
        for i in range(12):
            for b in "ABC":
                old, goals = cases.build(i, b)
                new, changed = transfer.build(i, b)
                self.assertEqual(len(old), len(new))
                self.assertEqual(goals, changed)
                for x, y in zip(old, new):
                    self.assertEqual(x, replace(y, body=x.body))
                    self.assertEqual(x.body != y.body, x.source == "office")

    def test_pairs_reverse_and_all_use_same_scheduler(self):
        blocks = list(transfer.schedule(2))
        self.assertEqual([s for _,s,_ in blocks], [1, 2, 2, 1])
        self.assertEqual(transfer.METHOD, dict(original="direct", dense="recue", direct="direct",
                                               indexed="recue", recue="recue", alone="alone"))
        orders = {}
        for r, n, rows in blocks:
            self.assertEqual(len(rows), 192)
            for i,b,arm in rows:
                if arm != "alone":
                    orders.setdefault((r,n,i,b), []).append(arm)
                else:
                    self.assertEqual(b, "A")
        for (r,n,i,b), seq in orders.items():
            self.assertEqual(set(seq), set(transfer.ARMS))
            self.assertEqual(seq, orders[1-r,n,i,b][::-1])

    def test_script_id_does_not_enter_prompt(self):
        events, _ = transfer.build(1, "C")
        for e in events:
            if e.source == "office":
                p = prompts("route", [e])
                mapped = plan("direct", p)
                self.assertEqual(mapped, plan("recue", p))
                self.assertEqual(mapped, plan("indexed", p))
                self.assertEqual(p, plan("dense", p).prompt)
                self.assertEqual(mapped.prompt[1], "1. "+e.body)
                self.assertEqual(mapped.kept, (0,))


class OfficePlanTests(unittest.TestCase):
    def test_sparse_position_round_trip(self):
        items = [ordinary(1,"早上好。"), ordinary(2,"主线失败。"), ordinary(3,"我也去。"),
                 ordinary(4,"主构建报错。")]
        prompt = prompts("route", items)
        p = plan("recue", prompt)
        self.assertEqual(p.kept, (1,3))
        self.assertEqual(p.prompt[1], "1. 主线失败。\n2. 主构建报错。")
        self.assertEqual(p.labels("2"), "NNNF")
        self.assertEqual(p.labels("1、2"), "NFNF")
        self.assertEqual(p.labels("0"), "NNNN")
        self.assertEqual(plan("indexed", prompt).labels("3"), "NNFN")
        for invalid in ("01", "0,1", "1,1", "3", "F", "1条", ""):
            self.assertEqual(p.labels(invalid), "?")

    def test_unusual_failure_can_fall_outside_symptom_list(self):
        x = ordinary(1, "主线又亮了黄灯，今晚的包发不出去了。")
        self.assertIsNotNone(plan("recue", prompts("route", [x])).prompt)
        group = prompts("route", [x, ordinary(2, "好的。")])
        self.assertIsNone(plan("recue", group).prompt)
        self.assertIsNotNone(plan("indexed", group).prompt)

    def test_local_batch_has_no_http_or_charge(self):
        class MustNotCall:
            def infer(self, *args):
                raise AssertionError("unexpected HTTP")
        events = tuple(ordinary(i,"今天同步时间不变。") for i in range(6))
        run = replay_live(events, "recue", 1, OfficeClient(MustNotCall(),"recue"))
        run.update(arm="recue", activity=[2,0], poll_errors=0,
                   inputs=cases.digest([asdict(e) for e in events]))
        facts, _, _ = assess(run, events, {"goals":[]})
        self.assertEqual(facts["calls"], 0)
        self.assertEqual(facts["local_batches"], 1)
        self.assertEqual(facts["screened"], 6)
        self.assertEqual(facts["tokens"], 0)
        self.assertEqual(facts["peak_http"], 0)
        for k,bad in (("raw","0"), ("prompt",1), ("request","fake"), ("text","NNNNNF")):
            modified = copy.deepcopy(run)
            modified["calls"][0][k] = bad
            with self.subTest(k=k), self.assertRaises(ValueError):
                trace_check(modified, events)

    def test_ambiguous_batch_retries_every_item_and_charges_the_original(self):
        class Fixed:
            def infer(self, prompt, origin):
                response = "2,2" if "\n" in prompt[1] else ("1" if "仍然失败" in prompt[1] else "0")
                start = now_ms(origin)
                return dict(start=start, first=start, end=now_ms(origin), request=request_hash(prompt),
                            cached=0, prompt=11, output=2, finish="stop", text=response)
        events = tuple(ordinary(i, txt) for i,txt in enumerate(
            ("通过。", "主构建仍然失败。", "早安。", "失败已恢复。", "晚点聊。", "谢谢。")))
        run = replay_live(events, "recue", 1, OfficeClient(Fixed(), "recue"))
        run.update(arm="recue", activity=[1,2], poll_errors=0,
                   inputs=cases.digest([asdict(e) for e in events]))
        goal = dict(job="B1", project="松林", claim="build_failed", rule="p1",
                    refs=["u1"], start=0, deadline=4000)
        counts, _, issues = assess(run, events, {"goals":[goal]})
        self.assertEqual(counts["retries"], 6)
        self.assertEqual(counts["hit"], 1)
        self.assertEqual(counts["tokens"], 7*13)
        self.assertEqual(issues, [])
        self.assertEqual(run["calls"][0]["raw"], "2,2")
        self.assertEqual(run["calls"][0]["text"], "?")
        bad = copy.deepcopy(run)
        bad["calls"][0]["kept"] = [2, 3]
        with self.assertRaises(ValueError):
            trace_check(bad, events)


if __name__ == "__main__":
    unittest.main()
