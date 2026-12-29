"""Test the timing intervention without a server."""

import unittest
from dataclasses import asdict

from recue.live import probe
from recue.live.client import CHAT, now_ms, prompts, request_hash
from recue.live.runtime import State, replay_live


class ProbeTest(unittest.TestCase):
    def test_same_requests_and_reversed_pairs(self):
        first, second = [list(probe.order(r)) for r in (1,2)]
        self.assertEqual(set(first),set(second))
        self.assertEqual(len(set(first)),72)
        for i,j,k in first:
            self.assertNotEqual(first.index((i,j,k)) % 2, second.index((i,j,k)) % 2)
            events,_ = probe.stimulus(i,j)
            q = events[0]
            self.assertTrue(all(e.t==60 and e.channel=="group" for e in events[1:]))
            state = State()
            for old in probe.transfer.build(i,"A")[0]:
                if old.ref not in state.original:
                    state.observe(old)
                if old.id == q.id:
                    self.assertEqual(prompts("chat",[q]), prompts("chat",[old],state.snapshot(old)))
                    break
            else:
                self.fail("missing original question")

    def test_probe_result_rebuild_and_gate_violation(self):
        class Fixed:
            def infer(self, prompt, origin):
                text = "20 次" if prompt[0]==CHAT else "0"
                start = now_ms(origin)
                return dict(start=start, first=start, end=now_ms(origin), request=request_hash(prompt),
                            cached=0, prompt=12, output=4, finish="stop", text=text)
        events, truth = probe.stimulus(0,1)
        row = replay_live(events, "direct", 2, probe.StartGate(Fixed(), True))
        row.update(condition="hold", arm="direct", inputs=probe.digest([asdict(e) for e in events]),
                   activity=[1,1,0], poll_errors=0)
        counts, times, raw = probe.inspect(row, events, truth)
        self.assertEqual((counts["calls"], counts["tokens"],len(raw)), (5,80,5))
        self.assertGreaterEqual(times["background_start"][0],0)
        self.assertEqual(counts["miss"],1)
        chat = next(c for c in row["calls"] if c["kind"]=="chat")
        bg = next(c for c in row["calls"] if c["kind"]=="route")
        # Construct an internally consistent two-slot trace, but violate the hold policy.
        chat["end"] = chat["applied"] = bg["start"]+.000001
        row["calls"].sort(key=lambda c:c["applied"])
        with self.assertRaisesRegex(ValueError,"background bypassed gate"):
            probe.inspect(row, events, truth)


if __name__ == "__main__":
    unittest.main()
