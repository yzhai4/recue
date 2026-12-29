import unittest
from tools.recount import quantiles


class PercentilePrecision(unittest.TestCase):
    def test_round_once_after_selecting_the_observation(self):
        sample = 1504.4625 - 1446
        self.assertNotEqual(round(sample,3),round(round(sample,6),3))
        self.assertEqual(quantiles([sample,100])["p50"],sample)
        self.assertEqual(quantiles([sample,100])["p95"],100)
        self.assertIsNone(quantiles([])["p50"])
