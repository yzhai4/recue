"""Regression tests for paired claims. Never offset new losses against recovered targets."""

import unittest
from copy import deepcopy
from collections import Counter

from recue.live.cases import Signal
from recue.live.comparison import pair, outcomes, explain, sensitivity


class PairedChanges(unittest.TestCase):
    def setUp(self):
        self.inputs = [Signal(0, str(i), str(i), "office", "主构建不通过", "松林", "B"+str(i), "group")
                       for i in (1,2,3)]
        self.truth = {"goals":[dict(job=x.job, refs=[x.ref], claim="build_failed", project=x.project,
                                    rule="p1", start=0, deadline=4000) for x in self.inputs]}
        self.good = [dict(g,incident=g["refs"][-1], t=500) for g in self.truth["goals"]]
        run = dict(rep=1,scenario="test",inputs="fixed",slots=1,calls=[],expired=[])
        self.data = dict(direct=dict(run, alerts=self.good[:2]),
                         guarded=dict(run, alerts=[dict(self.good[0],t=400),self.good[2]]))

    def test_budget_uses_total_not_average_and_does_not_round_to_pass(self):
        x=sensitivity({"a":Counter(baseline=50000,measured=10001,lost=2),
                       "b":Counter(baseline=500,measured=100,new_false=3),
                       "c":Counter(baseline=1500,measured=300,lost=1)})
        self.assertEqual((x["a"]["remaining_pct"],x["a"]["budget_ok"]),(20,True))
        self.assertEqual((x["b"]["lost"],x["b"]["new_false"]),(3,0))
        self.assertFalse(x["c"]["budget_ok"])
        self.assertEqual(round(x["c"]["remaining_pct"],2),20)

    def test_equal_totals_can_conceal_new_miss(self):
        counts,delta,changed = pair(self.data,self.inputs,self.truth,"direct")
        self.assertEqual((counts["lost"],counts["gained"],counts["same_set"],counts["both"]), (1,1,0,1))
        self.assertEqual([x["task"] for x in changed], ["B2","B3"])
        self.assertEqual(delta,[-100])
        for key in ("rep","scenario","inputs","slots"):
            rows = deepcopy(self.data)
            rows["guarded"][key] = "other"
            with self.assertRaisesRegex(ValueError, "not a pair"):
                pair(rows,self.inputs,self.truth,"direct")

    def test_wrong_scope_and_late_or_duplicate_notifications_are_false(self):
        for bad in (dict(rule="p2"), dict(t=4001), dict(t=-1), dict(refs=["3"]),
                    dict(project="星河"), dict(incident="3"), dict(claim="other")):
            hits,wrong = outcomes({"alerts":[dict(self.good[0],**bad)]},self.truth)
            self.assertFalse(hits)
            self.assertEqual(sum(wrong.values()),1)
        self.data["guarded"]["alerts"] = [self.good[0]]*3
        self.data["direct"]["alerts"] = [self.good[0]]*2
        counts,_,_ = pair(self.data,self.inputs,self.truth,"direct")
        self.assertEqual((counts["lost"],counts["new_false"],counts["fixed_false"]), (0,1,0))

    def test_filter_cannot_be_called_a_model_rejection(self):
        lookup = {s.id:s for s in self.inputs}
        row = self.data["guarded"]
        goal = self.truth["goals"][1]
        row["calls"] = [dict(ids=["1","2"],text="NN",kept=[0])]
        self.assertEqual(explain(row,goal,lookup),"screen_batch")
        row["calls"][0].update(kept=[0,1])
        self.assertEqual(explain(row,goal,lookup),"multi_negative")
        row["calls"][0].update(text="NF")
        row["calls"].append(dict(ids=["2"],kept=[0],confirm=True,text="N"))
        self.assertEqual(explain(row,goal,lookup),"confirmation_rejected")
        row["calls"][-1]["text"]="F"
        self.assertEqual(explain(row,goal,lookup),"state_or_rule")
        row["expired"] = [dict(self.good[1],t=4001)]
        self.assertEqual(explain(row,goal,lookup),"expired")


if __name__ == "__main__":
    unittest.main()
