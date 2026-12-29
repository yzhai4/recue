import unittest
from recue.adaptive import evaluate, report, STRATEGY


class AdaptiveCheck(unittest.TestCase):
    def test_optimal_selection_in_toy_problem(self):
        fixed,policies=report()
        self.assertEqual(list(fixed.values()),[8]*3)
        self.assertEqual((len(policies),max(policies.values()),policies[STRATEGY]),(24,12,12))
        self.assertEqual(max(n for p,n in policies.items() if p.first!="CD"),8)

    def test_unneeded_segment_is_never_read(self):
        self.assertEqual(evaluate({"CD":{"C":False,"D":True},"B":{"B":False}},STRATEGY),
                         (False,2))
        self.assertEqual(evaluate({"CD":{"C":True,"D":False},"A":{"A":True}},STRATEGY),
                         (True,2))
        self.assertEqual(evaluate({"CD":{"C":False,"D":False},"A":{"A":True},"B":{"B":True}},
                                  STRATEGY),(True,3))
        with self.assertRaises(ValueError):
            STRATEGY.choose({"A":True,"C":False,"D":True})


if __name__=="__main__":
    unittest.main()
