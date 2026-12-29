"""Show late attempts independently of delivered notifications in the pressure viewer."""

import unittest
from pathlib import Path

from recue.live.analysis import read_json
from recue.live.minute import paired_windows, observation
from recue.live.comparison import identity
from recue.live.pressure import stimulus


class MinuteTests(unittest.TestCase):
    def test_last_group_wait_and_per_round_pairing(self):
        root = Path(__file__).resolve().parents[1]/"results"/"pressure-v1"
        groups = paired_windows(root, read_json(root/"summary.json"))
        for n, rounds in groups.items():
            for windows in rounds.values():
                self.assertEqual([w["asked"] for w in windows], list(range(2500, 60000, 5000)))
                self.assertEqual([w["at"]//5000 for w in windows], list(range(12)))
                self.assertEqual(len({w["job"] for w in windows}), 12)
                self.assertEqual(sum(w["direct"]["status"] == "late" for w in windows), 5 if n == "1" else 0)
                self.assertEqual(sum(w["guarded"]["status"] == "late" for w in windows), 0)
                for w in windows:
                    self.assertIn(w["guarded"]["status"], ("hit", "miss"))
                    if w["direct"]["status"] == "late":
                        self.assertGreater(w["direct"]["elapsed"], 4000)
                        self.assertEqual(w["guarded"]["status"], "hit")
        case = groups["1"]["1"][-1]
        self.assertEqual((case["job"],case["at"]), ("B2197",59875))
        self.assertEqual(case["direct"]["wait"], 8224.08)
        self.assertEqual(case["direct"]["elapsed"], 8280.233)
        self.assertEqual(case["guarded"]["elapsed"], 127.197)

    def test_no_receipt_and_expiration_are_different(self):
        events, truth = stimulus()
        q = next(x for x in events if x.source == "chat")
        goal = next(x for x in truth["goals"] if x["job"] == "B1035")
        item = next(x for x in events if x.job == goal["job"])
        row = dict(expired=[], calls=[
            dict(kind="chat", ids=[q.id], text="15", first=q.t+3, applied=q.t+9),
            dict(kind="route", ids=[item.id], start=item.t+10)])
        missed = observation(row,q,item,goal,{})
        self.assertEqual((missed["status"],missed["elapsed"]), ("miss",None))
        key = identity(goal)
        self.assertEqual(observation(row,q,item,goal,{key:4000})["status"],"hit")
        row["expired"].append(dict(goal,t=goal["deadline"]+1))
        self.assertEqual(observation(row,q,item,goal,{})["status"], "late")
        with self.assertRaisesRegex(ValueError, "late or delivered"):
            observation(row,q,item,goal,{key:3000})
