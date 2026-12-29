"""Check that consistency cannot be mistaken for correct delivery."""

import unittest
from dataclasses import replace

from recue.live.branches import score, triplet
from recue.live.cases import build


def trial(b, skip=False, twice=False, mode=None, alter=False):
    events, truth = build(0, b)
    if alter:
        events = (replace(events[0], t=1), *events[1:])
    alerts = [dict(g, incident=g["refs"][-1], t=g["deadline"]) for g in truth["goals"]]
    if skip:
        alerts.pop(0)
    if twice:
        alerts.append(alerts[0])
    return score(dict(mode=mode or b, alerts=alerts), events, truth)


class MatchedEdits(unittest.TestCase):
    def test_stable_wrong_is_not_success(self):
        for change in ({"skip": True}, {"twice": True}):
            t = triplet({b: trial(b, **change) for b in "ABC"})
            self.assertEqual((t["host"], t["stable"], t["stable_wrong"], t["joint"]), (1, 1, 1, 0))

    def test_one_bad_branch_blocks_joint_success(self):
        group = {b: trial(b) for b in "ABC"}
        self.assertEqual(triplet(group)["joint"], 1)
        t = triplet(dict(group, C=trial("C", twice=True)))
        self.assertEqual((t["A"], t["B"], t["C"], t["stable"], t["joint"]), (1, 1, 0, 0, 0))
        t = triplet(dict(group, A=trial("A", mode="B")))
        self.assertEqual((t["host"], t["parsed"], t["joint"]), (1, 0, 0))

    def test_reject_missing_branch_or_other_signal_change(self):
        group = {b: trial(b) for b in "AC"}
        with self.assertRaisesRegex(ValueError, "incomplete"):
            triplet(group)
        with self.assertRaisesRegex(ValueError, "confounded"):
            triplet(dict(group, B=trial("B", alter=True)))
