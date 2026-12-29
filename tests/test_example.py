import unittest

from recue.live.example import fraction, select


class QuickExample(unittest.TestCase):
    def test_control_branch_changes_only_the_rule(self):
        profile,(events,first) = select("willow","A")
        _,(again,second) = select("willow","B")
        self.assertEqual((profile,len(events),len(first["goals"]),len(second["goals"])),
                         ("burst",64,4,2))
        self.assertEqual([x.source for x,y in zip(events,again) if x!=y],["edit"])

    def test_misses_cannot_be_reported_as_zero_interruption(self):
        self.assertEqual(fraction(0,0),"—")
        self.assertEqual(fraction(1,4),"1/4 (25.00%)")
        with self.assertRaisesRegex(SystemExit,"willow"):
            select("unknown","A")


if __name__ == "__main__":
    unittest.main()
