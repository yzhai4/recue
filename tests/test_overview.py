import csv
import io
import unittest
from pathlib import Path

from recue.live.analysis import read_json
from recue.live.overview import HEAD, export, row


RESULTS = Path(__file__).resolve().parents[1] / "results"


class OverviewTest(unittest.TestCase):
    def test_csv_has_one_row_per_comparison_and_units(self):
        rows = list(csv.DictReader(io.StringIO(export(RESULTS).decode("utf-8-sig"))))
        self.assertEqual(len(set(HEAD)), len(HEAD))
        self.assertEqual(len(rows), 6)
        self.assertEqual(len({(r["数据目录"],r["并发"]) for r in rows}), len(rows))
        for r in rows:
            self.assertNotIn(None, r)
            self.assertEqual(int(r["每法应报数"]),
                             int(r["逐条按时"])+int(r["挽回"])+int(r["共同漏报"]))
            self.assertEqual(int(r["初筛＋复核按时"]), int(r["逐条按时"])-int(r["新增漏报"])+int(r["挽回"]))
            direct, selected = (int(r[k]) for k in ("逐条总Token","初筛＋复核总Token"))
            self.assertAlmostEqual(float(r["节省率(%)"]),100*(1-selected/direct),places=4)

    def test_one_token_over_budget_cannot_round_into_a_pass(self):
        path = RESULTS / "confirm-v1"
        groups = read_json(path/"summary.json")["slots"]["1"]["all"]
        checks = read_json(path/"paired.json")["slots"]["1"]["all"]
        groups["direct"]["tokens"] = 10000000
        groups["guarded"]["tokens"] = 2000001
        checks.update(headroom=-1,passes=False)
        actual = dict(zip(HEAD,row("confirm-v1","原文案","1",groups,checks)))
        self.assertEqual(actual["节省率(%)"],"80.0000")
        self.assertEqual(actual["三项同时通过"],"否")
        checks["passes"] = True
        with self.assertRaisesRegex(ValueError,"joint result"):
            row("confirm-v1","原文案","1",groups,checks)
