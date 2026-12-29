"""Check the pressure diagnostic without running a minute-long inference job."""
import unittest
from collections import Counter

from recue.live.cases import digest
from recue.live.pressure import expired_goals, schedule, settings, stimulus
from recue.live.runtime import State


class SustainedInput(unittest.TestCase):
    def test_timing_vocab_and_no_easy_deduplication(self):
        events, truth = stimulus()
        self.assertEqual(settings(events,truth)["inputs"],
                         "9613f1b26304285f442917cb715a8e6ca7775614b537307ed03438d2b35e0b33")
        self.assertEqual(len(events), 1218)
        self.assertEqual(len({s.ref for s in events}), len(events))
        self.assertTrue(all(s.ref == s.id for s in events))
        office = [s for s in events if s.source == "office"]
        self.assertEqual([s.t for s in office], list(range(25,60000,50)))
        self.assertEqual(len({s.job for s in office}), 1200)
        self.assertEqual({s.project for s in office}, {"松林"})
        self.assertEqual(len({s.body for s in office}), 132)
        self.assertEqual([s.t for s in events if s.source == "chat"], list(range(2500,60000,5000)))
        self.assertEqual(len(truth["questions"]), 12)
        by_id = {s.id:s for s in events}
        goals = Counter(by_id[x["refs"][-1]].channel for x in truth["goals"])
        self.assertEqual(goals, {"bot":12,"group":12,"telemetry":2})
        self.assertEqual(digest(truth), digest(stimulus()[1]))

    def test_ideal_decisions_never_alert_for_restored_job(self):
        events, truth = stimulus()
        jobs = {x["job"] for x in truth["goals"]}
        self.assertNotIn("M132", jobs)
        agent = State()
        for item in events:
            agent.observe(item)
            if item.source == "chat":
                if item.job:
                    self.assertIn("oom", agent.snapshot(item))
            else:
                label = {"mic_asr":"M", "edit":"A", "host":"O" if item.body=="oom" else "N",
                         "office":"F" if item.job in jobs else "N"}[item.source]
                agent.apply(item, label)
            agent.commit(item.t)
        self.assertFalse(agent.expired)
        self.assertEqual({x["job"] for x in agent.alerts}, jobs)
        self.assertEqual(len(agent.alerts),26)
        first = next(x for x in agent.alerts if x["job"] == "M117")
        self.assertEqual(first["t"],30000)

    def test_only_correct_but_late_is_an_expired_target(self):
        _, truth = stimulus()
        goal = truth["goals"][0]
        end = goal["deadline"]
        late = dict(goal, incident=goal["refs"][-1], t=end+1)
        bad = [dict(late, rule="old"), dict(late, t=end),
               dict(late, incident="stale"), dict(late, job="B0")]
        self.assertEqual(expired_goals(bad, truth), set())
        self.assertEqual(expired_goals(bad+[late, late],truth), {goal["job"]})

    def test_four_restarts_with_reversed_pairs(self):
        order = list(schedule())
        self.assertEqual([n for _,n,_ in order], [1,2,2,1])
        for slots in (1,2):
            a,b = [methods for _,n,methods in order if n == slots]
            self.assertEqual(a,b[::-1])
            self.assertEqual(set(a), {"direct","recue","guarded"})


if __name__ == "__main__":
    unittest.main()
