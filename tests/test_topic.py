"""Exercise the one changed predicate without network calls or permanently modifying L4."""

import unittest
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

from recue.live import adapter, analysis, confirm_runtime, topic_probe as probe
from recue.live.costs import cross_screen
from tests.test_confirm import message, simulate


class TopicCheck(unittest.TestCase):
    def test_inputs_are_fixed_each_position_balanced_and_order_reversed(self):
        order = defaultdict(list)
        counts = Counter()
        for rep,n,items in probe.schedule():
            self.assertEqual(len(items),108)
            for j,(i,b,arm) in enumerate(items):
                counts[rep,n,b,j%3,arm] += 1
                order[rep,n,i,b].append(arm)
        self.assertEqual(len(counts),4*3*3*3)
        self.assertEqual(set(counts.values()),{4})
        for (rep,n,i,b),arms in order.items():
            self.assertEqual(arms,list(reversed(order[3-rep,n,i,b])))
        self.assertEqual(cross_screen(probe.DATA), ((102,12),((35,9),(38,10),(46,12))))

    def test_restore_on_error_and_reject_another_thread(self):
        owners = (adapter,analysis,confirm_runtime)
        with self.assertRaisesRegex(RuntimeError,"probe error"):
            with probe.screening("topic"):
                self.assertTrue(all(m.SYMPTOM is probe.TOPIC for m in owners))
                with self.assertRaisesRegex(ValueError,"changed"):
                    with probe.screening("guarded"):
                        self.fail()
                raise RuntimeError("probe error")
        self.assertTrue(all(m.SYMPTOM is probe.ORIGINAL for m in owners))
        def unsafe():
            with probe.screening("topic"):
                self.fail()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.assertRaisesRegex(ValueError,"isolated"):
                pool.submit(unsafe).result()

    def test_candidate_sets_can_change_in_both_directions(self):
        events=[message(0,"主线又亮黄灯了"),message(1,"私人设备故障"),message(2,"主干也未绿"),
                message(3,"明天几点"),message(4,"欢迎加入"),message(5,"早上好")]
        with probe.screening("topic") as arm:
            test,_=simulate(events,["1","1"],arm)
        test.update(arm="topic")
        self.assertEqual(test["calls"][0]["kept"],[0,2])
        counts,_,_ = probe.observe(test,events,dict(goals=[]))
        self.assertEqual((counts["confirmations"],counts["kept_rows"]),(1,2))
        other,_ = simulate(events, ["0"])
        self.assertEqual(other["calls"][0]["kept"],[1])
        with self.assertRaises(ValueError):
            probe.observe(dict(test,arm="guarded"),events,dict(goals=[]))

    def test_lone_implicit_signal_and_bot(self):
        events = [message(0,"主线又亮黄灯了"),message(1,"现在可以了","bot")]
        with probe.screening("topic") as arm:
            changed,_ = simulate(events, ["0","1"],arm)
        counts,_,_=probe.observe(dict(changed,arm="topic"),events,dict(goals=[]))
        self.assertEqual((counts["calls"],counts["confirmations"]),(2,0))
        plain,_ = simulate(events, ["0"])
        self.assertEqual(plain["calls"][1]["finish"],"local")
        self.assertEqual(changed["alerts"][0]["incident"],"v0")
