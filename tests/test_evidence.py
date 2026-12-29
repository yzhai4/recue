import unittest
from collections import Counter
from itertools import permutations, product

from recue.evidence import INDEX, METHODS, choose, decide, read_plan, report, sufficient_sets


class EvidenceTests(unittest.TestCase):
    def test_all_partial_states_against_exhaustive_completions(self):
        # Independent full labels for each of the 16 worlds, ordered from 0000 to 1111.
        labels = "0000010100111111"
        worlds = list(product((False, True), repeat=4))
        for partial in product((None, False, True), repeat=4):
            known = {k: v for k, v in zip("ABCD", partial) if v is not None}
            possible = {
                label == "1" for bits, label in zip(worlds, labels)
                if all(v is None or v == bit for v, bit in zip(partial, bits))
            }
            expected = next(iter(possible)) if len(possible) == 1 else None
            self.assertIs(decide(known), expected, known)
            if expected is not None:
                for method in METHODS:
                    self.assertEqual(choose(method, known), ())

    def test_known_condition_simplifies_rule(self):
        # If A is false, only B and D remain relevant. A single false one suffices.
        groups = list(sufficient_sets({"A": False}))
        self.assertCountEqual(groups, [set("BD"), set("B"), set("D")])

    def test_same_headers_blind_reads(self):
        for method, expected in (("coverage", ["retry", "handoff"]),
                                 ("decisive", ["retry", "save"])):
            for value in (True, False):
                opened = []

                class Archive:
                    def __getitem__(self, name):
                        opened.append(name)
                        if name not in expected:
                            raise AssertionError("unselected record opened")
                        header = next(h for h in INDEX if h.name == name)
                        return dict.fromkeys(header.fields, value)

                plan = choose(method, {})
                self.assertIs(read_plan({}, plan, Archive()), value)
                self.assertEqual(opened, expected)

    def test_opposing_cases_and_totals(self):
        data = report()
        self.assertEqual(data["paired"], dict(both=4, coverage_only=4, decisive_only=4, neither=4))
        rows = data["rows"]
        by_bits = {r["ABCD"]: (r["coverage"], r["decisive"]) for r in rows}
        self.assertEqual(len(by_bits), 16)
        self.assertEqual(by_bits["1010"], (True, None))
        self.assertEqual(by_bits["1100"], (None, True))
        self.assertEqual(by_bits["0001"], (None, False))
        self.assertEqual(by_bits["0100"], (False, None))
        counts = Counter((x is not None, y is not None) for x, y in by_bits.values())
        self.assertEqual(counts, dict.fromkeys(product((True, False), repeat=2), 4))

    def test_budget_and_order(self):
        for index in permutations(INDEX):
            for budget in (0, 1, 2):
                data = report(budget, index)
                for method in METHODS:
                    self.assertEqual(len(data["plans"][method]), budget)
                    for row in data["rows"]:
                        if budget < 2:
                            self.assertIsNone(row[method])
                        elif row[method] is not None:
                            self.assertIs(row[method], row["truth"])
        tied = report(index=(INDEX[0], INDEX[2], INDEX[1]))["plans"]
        self.assertEqual(tied["decisive"], tied["coverage"])

    def test_reject_bad_records_and_plans(self):
        for bad_budget in (-1, 3, True, 1.5):
            with self.assertRaises(ValueError):
                choose("coverage", {}, bad_budget)
        for body in ({"A": "false"}, {"A": False, "B": True}, {}, {"A": False}):
            with self.assertRaises(ValueError):
                read_plan({"A": True}, INDEX[:1], {"retry": body})
