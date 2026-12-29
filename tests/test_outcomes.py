import unittest
from types import SimpleNamespace

from recue.live.outcomes import initial_screen, pair_scores


class MatchedAlerts(unittest.TestCase):
    def test_equal_recall_can_hide_changed_targets(self):
        actual = {"a":17, "b":None, "c":12, "d":None, "e":14}
        prior = {"a":18, "b":3, "c":None, "d":None, "e":10}
        result = pair_scores(actual, prior)
        self.assertEqual([result[k] for k in ("both", "gained", "lost", "neither", "earlier")],
                         [2, 1, 1, 1, 1])
        self.assertEqual(result["ms"]["change"]["p50"], -1)
        self.assertEqual(result["ms"]["change"]["p95"], 4)

    def test_disallow_unmatched_inputs_and_no_synthetic_zero(self):
        with self.assertRaises(ValueError):
            pair_scores({"a":0}, {"b":0})
        result = pair_scores({"a":0}, {"a":None})
        self.assertEqual(result["gained"], 1)
        self.assertIsNone(result["ms"]["change"]["p95"])

    def test_first_pass_distinguishes_excluded_positive_and_model_error(self):
        signals = {k: SimpleNamespace(channel="group", ref="src"+k) for k in "abc"}
        batch = dict(kind="route", ids=list("abc"), kept=[2], retry=False)
        run = {"calls":[batch, dict(batch, retry=True), dict(batch, ids=["a"], kept=[0])]}
        tally = initial_screen(run, signals, {"srca", "srcc"})
        self.assertEqual(dict(tally), {"batch_rows":3, "skipped":2, "important":2, "hidden":1})
        signals["b"].channel = "bot"
        with self.assertRaises(ValueError):
            initial_screen(run, signals, {"srca"})


if __name__ == "__main__":
    unittest.main()
