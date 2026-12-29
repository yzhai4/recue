"""Matching a total is insufficient to establish a match of confirmation requests."""

import unittest

from recue.live.cases import Signal
from recue.live.forecast import compare


class ForecastTests(unittest.TestCase):
    def setUp(self):
        items = [Signal(0, str(i), str(i), "office", "主线失败", "松林", "B"+str(i), "group")
                 for i in (1, 2)]
        goal = dict(project="松林", job="B1", claim="build_failed", refs=["1"], rule="v",
                    start=0, deadline=4000)
        match = dict(goal, incident="1", t=500)
        base = dict(inputs="same", rep=1, slots=1, scenario="demo")
        single = [dict(ids=[x.id], prompt=89, output=2, text="N", request=x.id) for x in items]
        batch = dict(kind="route", retry=False, ids=["1","2"], kept=[0,1], text="FN", prompt=105, output=2)
        self.args = (dict(base, alerts=[match], calls=[batch]),
                     dict(base, alerts=[], calls=single),
                     dict(base, alerts=[], calls=[dict(batch, text="NF"), dict(single[1], confirm=True)]),
                     items, {"goals":[goal]})

    def test_equal_bills_but_different_candidates(self):
        counts, detail = compare(*self.args)
        self.assertEqual((counts["equal_cost"], counts["equal_outcome"], counts["shared"]), (1,1,0))
        self.assertEqual(detail[1:3], ("B1", "B2"))

    def test_replay_must_match_and_confirm_prompt_must_be_single(self):
        self.args[2]["inputs"] = "mismatch"
        with self.assertRaisesRegex(ValueError, "different source"):
            compare(*self.args)
        self.args[2]["inputs"] = "same"
        self.args[2]["calls"][1]["request"] = "changed"
        with self.assertRaisesRegex(ValueError, "changed confirmation"):
            compare(*self.args)
