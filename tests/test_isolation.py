"""Exercise the scoped candidates and their pairing without network or weights."""

import json
import unittest
from dataclasses import asdict, replace
from pathlib import Path

from recue.live import isolation, transfer
from recue.live.analysis import assess
from recue.live.cases import Signal, digest
from recue.live.client import prompts
from recue.live.eligibility import QualifiedClient, channels, qualify, relevant
from recue.live.runtime import replay_live


def line(i, text, chan="group"):
    return Signal(0, f"i{i}", f"i{i}", "office", text, "松林", f"B{i}", chan)


class OfficeIsolation(unittest.TestCase):
    def test_third_text_preserves_times_and_goals(self):
        self.assertEqual(digest(isolation.manifest()),
                         "f7c9304746258680bdb9f68f3f3e97ffea585ddebc6c66287581366789b01f90")
        self.assertEqual([n for _, n, _ in isolation.schedule(2)], [1,2,2,1])
        pairs = {}
        for r,n,rows in isolation.schedule(2):
            self.assertEqual(len(rows),144)
            for i,b,arm in rows:
                pairs.setdefault((n,r,i,b),[]).append(arm)
        for (n,r,i,b),arms in pairs.items():
            self.assertEqual(set(arms),set(isolation.ARMS))
            self.assertEqual(arms, pairs[n,1-r,i,b][::-1])
        annotations = json.loads((Path(__file__).resolve().parents[1]/
                                   "tools/third-annotations.json").read_text(encoding="utf8"))
        self.assertEqual(len(set(annotations)),24)
        for i in range(12):
            for b in "ABC":
                a, key = transfer.build(i,b)
                c, truth = isolation.build(i,b)
                self.assertEqual(key,truth)
                self.assertEqual(a,tuple(replace(x,body=y.body) for x,y in zip(c,a)))
                observed = {e.ref for e in c if e.source=="office" and e.project=="松林"
                            and e.body in annotations}
                self.assertEqual(observed, {g["refs"][-1] for g in truth["goals"]
                                            if g["claim"]=="build_failed"})

    def test_group_positions_and_message_ids_agree(self):
        items = [line(0,"好的。"), line(1,"主线挂了。"), line(2,"同步时间没定。"),
                 line(3,"主分支打包未通过。")]
        source = channels(items)
        together = qualify(prompts("route",items),source,10)
        self.assertEqual(together.kept,(1,3))
        self.assertEqual(together.labels("2"),"NNNF")
        for i, x in enumerate(items):
            p = qualify(prompts("route",[x]),source,10)
            self.assertEqual(bool(p.kept),i in together.kept)
        self.assertNotIn("B1",together.prompt[1])
        self.assertEqual(together.prompt[0],qualify(prompts("route",[items[1]]),source,10).prompt[0])

    def test_unknown_failure_can_be_suppressed_but_bot_is_protected(self):
        body = "大伙看下，最紧要那条今天又躺平了。"
        self.assertFalse(relevant(body))
        plain, bot = line(1,body), replace(line(2,body,"bot"),t=8)
        stream = channels([plain,bot])
        self.assertIsNone(qualify(prompts("route",[plain]),stream,10).prompt)
        self.assertEqual(qualify(prompts("route",[bot]),stream,10).kept,(0,))
        with self.assertRaises(ValueError):
            qualify(prompts("route",[bot]),stream,7)
        with self.assertRaises(ValueError):
            channels([plain,replace(plain,channel="bot")])

    def test_local_single_and_multi_are_unbilled(self):
        class Never:
            def infer(self, *args):
                raise AssertionError("unexpected network call")
        events = [line(k,"周会提前到下午一点。") for k in range(6)]
        for arm,local in (("isolated",6),("pooled",1)):
            client = QualifiedClient(Never(),channels(events))
            row = replay_live(events,isolation.METHOD[arm],1,client)
            row.update(arm=arm, inputs=digest([asdict(s) for s in events]),
                       activity=[2,0],poll_errors=0)
            stats, _, _ = assess(row, events, {"goals":[]})
            self.assertEqual((stats["local_batches"],stats["screened"],stats["calls"]),(local,6,0))
            row["calls"][0]["kept"] = [0]
            with self.assertRaises(ValueError):
                assess(row,events,{"goals":[]})


if __name__ == "__main__":
    unittest.main()
