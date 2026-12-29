import unittest

from recue.live.cases import Signal
from recue.live.costs import classify, slice_bill


def call(keys, amount, kept=None, **options):
    return dict(ids=keys, kind="route", prompt=amount, output=0, retry=False,
                finish="stop" if amount else "local", kept=kept or [], **options)


class ClosedBills(unittest.TestCase):
    def test_retransmit_before_scope_and_keywords_only_for_group(self):
        events = [Signal(0,"e1","e1","office","天气晴","云杉","B1","group"),
                  Signal(1,"e2","e1","office","天气晴","云杉","B1","group"),
                  Signal(2,"e3","e3","office","天气晴","松林","B2","bot"),
                  Signal(3,"e4","e4","office","天气晴","松林","B3","group")]
        self.assertEqual(classify(events), dict(e1="scope", e2="repeat", e3="bot", e4="symptom"))

    def test_confirmations_charged_and_missing_retained_row_rejected(self):
        events = [Signal(i,str(i),str(i),"office",text,"松林","B"+str(i),"group")
                  for i,text in enumerate(("失败", "挂了", "发不出去了"))]
        goals = {"goals":[{"refs":["2"]}]}
        rows = dict(direct={"calls":[call([s.id],12,[0]) for s in events]},
                    guarded={"calls":[call(["0","1","2"],15,[0,1]),call(["1"],12,[0],confirm=True)]})
        t = slice_bill(rows, events, goals)
        self.assertEqual((t["direct"],t["symptom"],t["batch_diff"],t["guarded_confirm"],
                          t["guarded"],t["dropped_goals"]), (36,12,9,12,27,1))
        rows["guarded"]["calls"][0]["kept"] = [0,2]
        with self.assertRaisesRegex(ValueError, "different first-pass"):
            slice_bill(rows,events,goals)
