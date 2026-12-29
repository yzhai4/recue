"""Exercise the one changed predicate without network calls or permanently modifying L4."""

import unittest
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from types import SimpleNamespace

from recue.live import adapter, analysis, confirm_runtime, topic_probe as probe
from recue.live.costs import cross_screen
from tests.test_confirm import message, simulate


class TopicCheck(unittest.TestCase):
    def test_restore_a_completed_launch_only_if_all_receipts_agree(self):
        with TemporaryDirectory() as temp:
            out = Path(temp)
            logfile, trace = out/"r1-n1.log", out/"r1-n1.jsonl.gz"
            logfile.write_bytes(b"server")
            trace.write_bytes(b"request receipts")
            warm = [dict(text="56", cached=0)] * 2
            probe.checkpoint(out/"r1-n1.warm.json", warm)
            block = dict(key="r1-n1", warm=warm, runs=108, saturated=7,
                         sha256=probe.digest_file(trace))
            probe.checkpoint(out/"r1-n1.block.json",
                             dict(block=block, log_sha256=probe.digest_file(logfile)))
            self.assertEqual(probe.recover(out, "r1-n1", 108), block)
            self.assertFalse(list(out.glob("*.partial")))
            with self.assertRaisesRegex(ValueError, "changed checkpoint"):
                probe.recover(out, "r1-n1", 3)
            for file in (trace, logfile):
                original = file.read_bytes()
                file.write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "changed checkpoint"):
                    probe.recover(out, "r1-n1", 108)
                file.write_bytes(original)
            probe.checkpoint(out/"r1-n1.warm.json", [])
            with self.assertRaisesRegex(ValueError, "changed checkpoint"):
                probe.recover(out, "r1-n1", 108)

    def test_unfinished_launch_is_preserved_and_never_counted(self):
        with TemporaryDirectory() as temp:
            out = Path(temp)
            all_files = ["r2-n2"+s for s in (".warm.json", ".log", ".jsonl.gz", ".block.partial")]
            for f in all_files+["r1-n1.log"]:
                (out/f).write_bytes(f.encode())
            with patch("builtins.print"):
                self.assertIsNone(probe.recover(out, "r2-n2", 108))
            paths = list(out.glob("interrupted-r2-n2-*"))
            self.assertEqual(len(paths), 1)
            self.assertTrue((out/"r1-n1.log").exists())
            for f in all_files:
                self.assertFalse((out/f).exists())
                self.assertEqual((paths[0]/f).read_bytes(), f.encode())

    def test_resume_refuses_a_complete_run_or_different_environment(self):
        with TemporaryDirectory() as temp, patch.object(probe, "environment", return_value={}), \
                patch.object(probe, "specification", return_value={"seed": 123}), \
                patch.object(probe, "launch") as start:
            out = Path(temp)
            args = SimpleNamespace(out=out, server=out, model=out, smoke=False, resume=True)
            for env in ({"version":"another"}, {}):
                probe.checkpoint(out/"manifest.json", dict(start_utc="start", seed=123, environment=env))
                if not env:
                    probe.checkpoint(out/"complete.json", {})
                with self.assertRaisesRegex(ValueError, "cannot resume"):
                    probe.run(args)
            start.assert_not_called()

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
