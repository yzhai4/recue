"""Do not accept a plausible total if the per-request charges or slots differ."""

import unittest

from tools.ledger import check


class LedgerChecks(unittest.TestCase):
    def test_charges_and_real_overlap(self):
        rows = [dict(slot=0, task=10, start_us=1, end_us=11, prompt=20, output=2, total=22),
                dict(slot=1, task=19, start_us=6, end_us=10, prompt=10, output=2, total=12)]
        calls = [dict(prompt=10, output=2),dict(prompt=20, output=2)]
        self.assertEqual(check(rows, 2, calls), dict(requests=2, tokens=34, peak=2, simultaneous_us=4))
        with self.assertRaisesRegex(ValueError, "usage"):
            check(rows, 2, [dict(prompt=15,output=2)]*2)
        with self.assertRaisesRegex(ValueError, "overlap"):
            check([rows[0],dict(rows[1],slot=0)], 2, calls)
        with self.assertRaisesRegex(ValueError, "occupancy"):
            check([rows[0],dict(rows[1],start_us=11,end_us=14)], 2, calls)
