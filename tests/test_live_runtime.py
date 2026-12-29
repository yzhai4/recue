"""Offline counterexamples for streaming, admission and delayed model decisions."""

import json
import time
import unittest
from dataclasses import replace

from recue.live.cases import Signal
from recue.live.client import read_stream
from recue.live.server import Sampler
from recue.live.runtime import BATCH_MS, BATCH_SIZE, Scheduler, State, local_action, replay_live


def stream(text="F", total=13, detail=None, timing=None):
    def data(**fields):
        return b"data: " + json.dumps(fields).encode()

    usage = dict(prompt_tokens=11, completion_tokens=2, total_tokens=total)
    if detail is not None:
        usage["prompt_tokens_details"] = dict(cached_tokens=detail)
    return [
        data(choices=[dict(delta=dict(content=" "))]),
        data(choices=[dict(delta=dict(content=text))]),
        data(choices=[dict(delta={}, finish_reason="stop")],
             timings={} if timing is None else dict(cache_n=timing)),
        data(choices=[], usage=usage),
        b"data: [DONE]",
    ]


def office(i=1):
    return Signal(0, f"o{i}", f"o{i}", "office", "主线构建失败。", "松林", f"B{i}", "group")


class StreamTests(unittest.TestCase):
    def test_bill_arrives_after_finish_and_missing_cache_is_unknown(self):
        reply = read_stream(stream(), time.perf_counter_ns())
        self.assertEqual((reply["prompt"], reply["output"], reply["text"]), (11, 2, " F"))
        self.assertLessEqual(reply["first"], reply["end"])
        self.assertIsNone(reply["cached"])
        blank = read_stream(stream("", timing=0), time.perf_counter_ns())
        self.assertIsNone(blank["first"])
        self.assertEqual(blank["cached"], 0)

    def test_reject_missing_bill_missing_done_and_unbalanced_totals(self):
        lines = stream()
        for bad in (lines[:-2] + lines[-1:], lines[:-1], stream(total=12)):
            with self.subTest(lines=bad), self.assertRaises(RuntimeError):
                read_stream(bad, time.perf_counter_ns())

    def test_neither_cache_counter_can_mask_the_other(self):
        for detail, timing in ((0, 8), (8, 0)):
            with self.subTest(detail=detail), self.assertRaisesRegex(RuntimeError, "cache"):
                read_stream(stream(detail=detail, timing=timing), time.perf_counter_ns())


class StateTests(unittest.TestCase):
    def test_retransmission_finishes_first_without_extending_deadline(self):
        original = office()
        retry = replace(original, t=3900, id="copy")
        for at, sent in ((4000, 1), (4001, 0)):
            state = State()
            state.observe(original)
            for item in (retry, original):
                state.apply(item, "F")
                state.commit(at)
            self.assertEqual((len(state.alerts), len(state.expired)), (sent, 1-sent))
            self.assertEqual((state.alerts + state.expired)[0]["refs"], [original.id])

    def test_late_approval_after_recovery_cannot_authorize_recurrence(self):
        state = State()
        assignment = Signal(0, "m", "m", "mic_asr", "星河负责任务 M1。")
        edit = Signal(1, "e", "e", "edit", "只报新增")
        for item, label in ((assignment, "M"), (edit, "C")):
            state.observe(item)
            state.apply(item, label)
        old = Signal(2, "a", "a", "host", "oom", job="M1")
        new = replace(old, t=4, id="b", ref="b")
        state.observe(old)
        state.observe(replace(old, t=3, id="r", ref="r", body="ok"))
        state.apply(old, "O")
        state.commit(3)
        state.observe(new)
        state.commit(4)
        self.assertEqual(state.alerts, [])
        state.apply(new, "O")
        state.commit(5)
        self.assertEqual([a["refs"] for a in state.alerts], [["m", "b"]])

    def test_only_latest_edit_can_unfreeze_or_replace_rule(self):
        old = Signal(0, "u1", "u1", "edit", "补报")
        latest = Signal(1, "u2", "u2", "edit", "只记日志")
        for first, second in (((old, "A"), (latest, "B")), ((latest, "B"), (old, "A"))):
            state = State()
            state.observe(old)
            state.observe(latest)
            state.apply(*first)
            self.assertEqual(state.edit_pending, first[0] == old)
            state.apply(*second)
            self.assertFalse(state.edit_pending)
            self.assertEqual((state.mode, state.core.rules["星河"].revision), ("B", latest.ref))


class AdmissionTests(unittest.TestCase):
    def test_only_contract_fields_bypass_classification(self):
        host = Signal(0, "h", "h", "host", "oom", job="M1")
        mic = Signal(0, "m", "m", "mic_asr", "星河负责任务 M1。")
        for method in ("filtered", "recue"):
            for item, action in ((mic, "M"), (replace(mic, body="也许星河负责。"), "model"),
                                 (host, "O"), (replace(host, body="ok"), "N"),
                                 (replace(office(), project="云杉"), "out_of_scope"),
                                 (office(), "model")):
                self.assertEqual(local_action(item, method, False), action)
                self.assertEqual(local_action(item, method, True), "duplicate")
        self.assertEqual(local_action(host, "direct", True), "model")
        self.assertEqual(local_action(host, "dedup", False), "model")
        self.assertEqual(local_action(host, "dedup", True), "duplicate")

    def test_waiting_for_batch_does_not_block_chat_or_bot(self):
        queue = Scheduler("recue")
        queue.put(office())
        self.assertEqual(queue.next(0), ([], BATCH_MS))
        bot = replace(office(2), t=1, channel="bot")
        chat = Signal(2, "q", "q", "chat", "进展？")
        queue.put(bot)
        queue.put(chat)
        for expected in (chat, bot):
            work, _ = queue.next(2)
            self.assertEqual([w.item for w in work], [expected])
        self.assertEqual(queue.next(BATCH_MS-1), ([], BATCH_MS))
        self.assertEqual(queue.next(BATCH_MS)[0][0].item, office())

    def test_full_batch_leaves_overflow_and_excludes_retry(self):
        queue = Scheduler("recue")
        for i in range(BATCH_SIZE + 1):
            queue.put(office(i))
        queue.put(office(99), retry=True)
        self.assertEqual([w.item for w in queue.next(0)[0]], [office(i) for i in range(BATCH_SIZE)])
        self.assertEqual([w.item for w in queue.next(BATCH_MS)[0]], [office(BATCH_SIZE)])
        self.assertEqual([w.item for w in queue.next(BATCH_MS)[0]], [office(99)])

    def test_malformed_batch_is_charged_and_retried_once_per_item(self):
        class FakeClient:
            def infer(self, prompt, origin):
                # One label is invalid for a batch. Only B2 should trigger an alert.
                text = "F" if "B2 " in prompt[1] else "N"
                return read_stream(stream(text, detail=0), origin)

        events = [office(i) for i in range(BATCH_SIZE)]
        result = replay_live(events, "recue", 1, FakeClient())
        initial, *retries = result["calls"]
        self.assertEqual(result["invalid"], 1)
        self.assertEqual(initial["ids"], [e.id for e in events])
        self.assertFalse(initial["retry"])
        self.assertEqual([c["ids"] for c in retries if c["retry"]], [[e.id] for e in events])
        self.assertEqual(sum(c["prompt"] + c["output"] for c in result["calls"]),
                         (1 + BATCH_SIZE) * 13)
        self.assertEqual([a["job"] for a in result["alerts"]], ["B2"])



class OccupancyTests(unittest.TestCase):
    class Probe:
        def __init__(self, reply):
            self.reply = reply

        def get(self, path, timeout):
            return self.reply

    def test_missing_or_malformed_slot_proof_aborts(self):
        for slots in ([{"is_processing":True}], [{"is_processing":0}] * 2, [{}] * 2):
            monitor = Sampler(self.Probe(slots), 2)
            with self.subTest(reply=slots), self.assertRaises(RuntimeError):
                with monitor:
                    monitor.worker.join(timeout=1)

    def test_two_active_slots_are_counted(self):
        monitor = Sampler(self.Probe([{"is_processing":True}] * 2), 2)
        with monitor:
            until = time.monotonic()+2
            while not monitor.counts[-1] and time.monotonic() < until:
                time.sleep(.005)
        self.assertGreater(monitor.counts[2], 0)
        self.assertEqual(monitor.errors, 0)
