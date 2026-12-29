"""Counterexamples for a scoped policy, deadlines and receipt validation."""

import unittest
from copy import deepcopy
from itertools import permutations, product
from unittest.mock import patch

from recue.engine import replay
from recue.scenario import BRANCHES, stream
from recue.scoring import assess, goals, grade, score


def fault(t, ref, job, state):
    return dict(id=ref, t=t, source="host", data=dict(job=job, state=state))


def inject(*extras, branch="A", remove=()):
    records = [r for r in stream(branch) if r["id"] not in remove]
    return sorted(records + list(extras), key=lambda r: r["t"])


def jobs(trace):
    return [(m["job"], m["t"]) for m in trace["alerts"]]


class ReplayTests(unittest.TestCase):
    def test_only_changed_event_is_the_edit(self):
        for b in "ABC":
            self.assertEqual([r for r in stream(b) if r["t"] != 10], list(stream("D")))
        self.assertEqual(len({next(r["data"] for r in stream(b) if r["t"] == 10)
                              for b in "ABC"}), 3)

    def test_deliveries_and_no_edit_control(self):
        expected = {
            "A": [("M17", 11), ("B21", 13), ("M52", 14)],
            "B": [("B21", 13)],
            "C": [("B21", 13), ("M52", 14)],
            "D": [("B21", 13), ("M31", 14)],
        }
        for b, wanted in expected.items():
            result = replay(stream(b))
            self.assertEqual(jobs(result), wanted)
            self.assertFalse(score(b, result["alerts"]))
            self.assertEqual([m["job"] for m in result["log"] if m["action"] == "cancel"],
                             [] if b == "D" else ["M31"])
            self.assertEqual(result["answers"][0]["state"], "oom")

    def test_engine_needs_no_file_io(self):
        rows = list(stream("A"))
        with patch("pathlib.Path.open", side_effect=AssertionError("read file")), \
             patch("builtins.open", side_effect=AssertionError("read file")):
            self.assertEqual(len(replay(rows)["alerts"]), 3)

    def test_past_unchanged_by_future(self):
        logs = [replay(stream(b))["log"] for b in BRANCHES]
        prefixes = [[event for event in log if event["t"] < 10] for log in logs]
        self.assertTrue(all(p == prefixes[0] for p in prefixes))

    def test_same_tick_recovery_beats_edit_in_both_orders(self):
        event = fault(10, "r", "M17", "ok")
        for pair in permutations([event, next(r for r in stream("A") if r["id"] == "u2")]):
            result = replay(inject(*pair, remove=("u2",)))
            self.assertEqual(jobs(result), [("B21", 13), ("M52", 14)])

    def test_last_moment_cancellation_and_sunk_cost(self):
        for extra in (fault(11, "r", "M17", "ok"),
                      dict(t=11, id="u3", source="chat", data="星河：只记录。"),
                      dict(t=11, id="a2", source="mic_asr", data="云杉负责任务 M17。")):
            result = replay(inject(extra))
            self.assertIn({"slot": 1, "kind": "alert", "label": "M17", "start": 10, "end": 11},
                          result["spans"])
            self.assertNotIn("M17", [a["job"] for a in result["alerts"]])
            self.assertIn("discard", [m["action"] for m in result["log"]])

    def test_already_delivered_is_not_retracted(self):
        after = replay(inject(fault(12, "r", "M17", "ok")))
        self.assertIn(("M17", 11), jobs(after))

    def test_repeat_is_not_recurrence(self):
        baseline = replay(stream("A"))
        storm = replay(stream("A", repeat=10000))
        self.assertEqual(storm.pop("repeated"), 10001)
        self.assertEqual(baseline.pop("repeated"), 1)
        self.assertEqual(storm, baseline)
        result = replay(inject(fault(12, "r", "M17", "ok"), fault(13, "again", "M17", "oom")))
        self.assertEqual([a["incident"] for a in result["alerts"] if a["job"] == "M17"],
                         ["s1", "again"])

    def test_overdue_assignment_is_not_sent(self):
        extra = dict(id="late", source="mic_asr", t=20, data="星河负责任务 M17、M52。")
        result = replay(inject(extra, remove=("a1",)))
        self.assertEqual(jobs(result), [("B21", 13)])
        self.assertCountEqual([m["job"] for m in result["log"] if m["action"] == "expired"],
                              ["M17", "M52"])

    def test_office_cannot_edit_rules(self):
        result = replay(inject(dict(id="note", t=10, source="office", data="星河：只记录。")))
        self.assertEqual(jobs(result), jobs(replay(stream("A"))))
        self.assertIn(dict(t=10, action="ignore", ref="note"), result["log"])

    def test_reject_conflicting_job_id_and_source(self):
        for extra in (
            dict(id="x", t=10, source="office", data="云杉项目的主构建 B21 已失败。"),
            dict(id="x", t=10, source="office", data="星河项目的主构建 M17 已失败。"),
            dict(id="x", t=12, source="mic_asr", data="星河负责任务 B21。"),
            fault(12, "x", "B21", "ok"),
        ):
            with self.assertRaises(ValueError):
                replay(inject(extra))

    def test_stop_settles_but_never_dispatches_new_work(self):
        for t in (8, 9, 11):
            rows = [r for r in stream("A") if r["t"] <= t]
            result = replay(rows + [dict(t=t, id="end", source="clock", data="stop")])
            self.assertTrue(result["unfinished"])
            self.assertTrue(all(s["start"] < t for s in result["spans"]))
            if t == 11:
                self.assertEqual(jobs(result), [("M17", 11)])
            else:
                self.assertEqual(result["pending"], 1)

    def test_window_edges_and_strict_future(self):
        # M00 falls exactly on the left edge after its onset moves to -20.
        result = replay(inject(fault(-20, "edge", "M00", "oom"), remove=("s0",)))
        self.assertIn("M00", [a["job"] for a in result["alerts"]])
        for branch, wanted in (("A", True), ("C", False)):
            result = replay(inject(fault(10, "same", "M17", "oom"), branch=branch,
                                   remove=("s1",)))
            self.assertEqual("M17" in [a["job"] for a in result["alerts"]], wanted)

    def test_capacity_and_work_conservation(self):
        for branch, slots, block, recovery in product(BRANCHES, (1, 2), range(1, 8), (0, 1)):
            result = replay(stream(branch, recover=recovery), slots=slots, block=block)
            self.assertEqual(result["pending"], 0)
            self.assertFalse(result["unfinished"])
            used = set()
            work = 0
            for span in result["spans"]:
                self.assertIn(span["slot"], range(1, slots + 1))
                for t in range(span["start"], span["end"]):
                    cell = span["slot"], t
                    self.assertNotIn(cell, used)
                    used.add(cell)
                    work += span["kind"] == "work"
            self.assertEqual(work, 7)
            if slots == 2 or block == 1:
                self.assertFalse(score(branch, result["alerts"], recovery))
            self.assertEqual(result["answers"][0]["state"], "ok" if recovery else "oom")

    def test_contention_is_visible(self):
        busy = replay(stream("A"), block=7)
        self.assertEqual(jobs(busy), [("M52", 18)])
        self.assertEqual(busy["answers"][0]["wait"], 5)
        self.assertCountEqual(score("A", busy["alerts"]), ["B21 漏报", "M17 漏报"])
        self.assertEqual(replay(stream("A"), block=7, slots=2)["answers"][0]["wait"], 0)

    def test_refuse_invalid_input(self):
        base = list(stream("A"))
        for seq in ([], base[:-1], base + base, [base[0]] + base,
                    [dict(base[0], t=False)] + base[1:],
                    [dict(base[0], t=4)] + base[1:],
                    [dict(base[0], data="星河：未知。")] + base[1:]):
            with self.assertRaises(ValueError):
                replay(seq)
        for kwargs in (dict(slots=0), dict(slots=True), dict(block=0), dict(block=8)):
            with self.assertRaises(ValueError):
                replay(base, **kwargs)


class GraderTests(unittest.TestCase):
    def setUp(self):
        self.good = {b: replay(stream(b))["alerts"] for b in BRANCHES}

    def test_required_branches_and_complete_output(self):
        self.assertFalse(assess(self.good))
        for invalid in (None, {}, {"A": self.good["A"]}, {b: [] for b in BRANCHES}):
            self.assertTrue(assess(invalid))
        self.assertTrue(assess(self.good, recover=True))
        self.assertFalse(assess({b: replay(stream(b, recover=True))["alerts"] for b in BRANCHES},
                                recover=True))

    def test_closed_windows(self):
        for endpoint in (0, 1):
            traces = deepcopy(self.good)
            for b, rows in traces.items():
                for row in rows:
                    row["t"] = goals(b)[row["incident"]]["window"][endpoint]
                rows.sort(key=lambda r: r["t"])
            self.assertFalse(assess(traces))

    def test_reject_bad_receipts(self):
        bad = (dict(t=True), dict(t=9), dict(t=17), dict(t=float("nan")),
               dict(incident=[]), dict(incident="s2"), dict(rule="u1"), dict(job="M19"),
               dict(project="云杉"), dict(claim="disk_error"), dict(refs=["a1", "s2"]),
               dict(refs=["s1", "s1"]), dict(refs=[None]), dict(refs=[]), dict(extra=False))
        for update in bad:
            traces = deepcopy(self.good)
            traces["A"][0].update(update)
            self.assertEqual(set(assess(traces)), {"A"}, update)
        for events in (None, [None], [self.good["D"][1]] + self.good["A"],
                       self.good["A"][::-1], self.good["A"] * 2):
            self.assertTrue(score("A", events))
        for b in "BC":
            self.assertTrue(score(b, self.good["A"]))

    def test_future_references_and_recurrence(self):
        first = self.good["A"][0]
        second = dict(first, t=16, incident="s9", refs=["a1", "s9"])
        wanted = goals("A")["s1"]
        targets = dict(s1=wanted, s9=dict(wanted, incident="s9", refs=["a1", "s9"]))
        arrived = dict(a1=1, s1=3, u2=10, s9=15)
        self.assertFalse(grade([first, second], targets, arrived))
        self.assertIn("M17 引用了未来证据或规则", grade([first, second], targets, dict(arrived, s9=17)))
