import io
import json
import types
import unittest
from unittest.mock import patch
import wave

from recue.studio import streams


class StudioStreamsTest(unittest.TestCase):
    def test_voice_payload_and_transcript_are_bound(self):
        data = streams.VOICE_WAV.read_bytes()
        with wave.open(io.BytesIO(data), "rb") as f:
            self.assertEqual((f.getframerate(), f.getnchannels(), f.getsampwidth()), (16000, 1, 2))
            self.assertEqual(f.getnframes(), 76581)
            self.assertTrue(any(f.readframes(f.getnframes())))
        event = streams.sample("voice")
        self.assertIn("北厅", event["text"])
        self.assertIn("4.79", event["evidence"])
        self.assertIn(streams.VOICE_SHA256[:12], event["evidence"])
        for bad in (data[:-1], data[:50] + bytes([data[50] ^ 1]) + data[51:], b""):
            with self.assertRaises(ValueError):
                streams._voice(bad)

    def test_live_numeric_adapter_omits_machine_identifiers(self):
        usage = types.SimpleNamespace(free=17 << 30, total=32 << 30)
        with patch.object(streams.shutil, "disk_usage", return_value=usage), \
                patch.object(streams.os, "getloadavg", create=True, return_value=(2.5, 4.5, 3)):
            event = streams.sample("system")
            self.assertEqual(event["source"], "system")
            self.assertIn("17.0 GiB", event["text"])
            self.assertIn("32.0 GiB", event["text"])
            self.assertIn("2.50", event["text"])
            self.assertNotIn(str(streams.Path.cwd()), str(event))
            with patch.object(streams.os, "getloadavg", side_effect=OSError):
                self.assertNotIn("平均负载", streams.sample("system")["text"])
        self.assertIn("GiB", streams.sample("system")["text"])

    def test_demos_are_fresh_unlabelled_and_ordered(self):
        for name in ("daily", "storm", "repeat", "urgent", "mixed"):
            events = streams.scenario(name)
            self.assertEqual(events[0]["at"], 0)
            self.assertTrue(all(x["at"] < y["at"] for x, y in zip(events, events[1:])))
            for e in events:
                self.assertEqual(set(e), {"source", "at", "text", "key", "urgent", "evidence"})
            events[0]["text"] = "mutated"
            self.assertNotEqual(streams.scenario(name)[0]["text"], "mutated")
        rows = streams.scenario("repeat")
        self.assertEqual(len({s["key"] for s in rows}), 1)
        self.assertEqual(len({s["text"] for s in rows}), 2)
        self.assertEqual({s["source"] for s in streams.scenario("mixed")},
                         {"office", "system", "voice"})
        with self.assertRaises(ValueError):
            streams.sample("unsupported")
        with self.assertRaises(ValueError):
            streams.scenario("unsupported")

    def test_deterministic_benchmark_does_not_sample_local_metadata(self):
        with patch.object(streams.shutil, "disk_usage", side_effect=AssertionError):
            a, b = streams.benchmark(), streams.benchmark()
        self.assertEqual(a, json.loads(json.dumps(b)))
        self.assertEqual(len(a), 80)
        self.assertEqual(len({s["case_id"] for s in a}), 80)
        self.assertEqual({s["scene"] for s in a}, {"daily", "storm", "repeat", "urgent"})
        self.assertEqual({s["expect"] for s in a}, {"alert", "digest", "ignore", "record"})
        self.assertEqual({s["source"] for s in a}, {"voice", "system", "office"})
        self.assertEqual(a[-1]["at"], 17.6)
        self.assertTrue(all(x["at"] < y["at"] for x, y in zip(a, a[1:])))
        distinct = set()
        for e in a:
            version = (e["source"], e["key"], e["text"])
            if version in distinct:
                self.assertEqual(e["expect"], "ignore")
            distinct.add(version)
        self.assertEqual(len(distinct), 68)
        self.assertEqual(len({e["key"] for e in a if e["expect"] == "alert"}), 7)
        self.assertEqual({e["expect"] for e in a if e["urgent"]}, {"alert", "record", "ignore"})

    def test_edit_changes_future_calendar_decisions(self):
        questions = streams.turns()
        self.assertEqual([q["kind"] for q in questions], ["chat", "edit", "chat"])
        self.assertEqual([q["answer"] for q in questions], ["16:15", "会议改期", "8"])
        edit = questions[1]["at"]
        agenda = [(s["at"], s["expect"]) for s in streams.benchmark() if "会议改期" in s["text"]]
        self.assertTrue(all(abs(at - edit) > 2 for at, route in agenda))
        self.assertEqual([route for at, route in agenda if at < edit], ["digest"])
        self.assertEqual([route for at, route in agenda if at > edit].count("alert"), 3)


if __name__ == "__main__":
    unittest.main()
