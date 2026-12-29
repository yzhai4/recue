import unittest

from recue.live.example import fraction, select


class QuickExample(unittest.TestCase):
    def test_control_branch_changes_only_the_rule(self):
        profile,(events,first) = select("willow","A")
        _,(again,second) = select("willow","B")
        self.assertEqual((profile,len(events),len(first["goals"]),len(second["goals"])),
                         ("burst",64,4,2))
        self.assertEqual([x.source for x,y in zip(events,again) if x!=y],["edit"])

    def test_original_and_fresh_comparison_share_timing_but_not_wording(self):
        _,(a,goals) = select("receipt","C","confirm")
        _,(b,new) = select("harbor","C","fresh")
        self.assertEqual(goals,new)
        self.assertEqual(len(a),64)
        for x,y in zip(a,b):
            self.assertEqual(x.t,y.t)
            self.assertEqual(x.body != y.body,x.source=="office")
        with self.assertRaisesRegex(SystemExit,"harbor"):
            select("receipt","C","fresh")

    def test_misses_cannot_be_reported_as_zero_interruption(self):
        self.assertEqual(fraction(0,0),"—")
        self.assertEqual(fraction(1,4),"1/4 (25.00%)")
        with self.assertRaisesRegex(SystemExit,"willow"):
            select("unknown","A")


if __name__ == "__main__":
    unittest.main()
