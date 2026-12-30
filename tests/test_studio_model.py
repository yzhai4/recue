"""Exercise inference lifecycle and accounting without a model or a network call."""

import json
import os
import threading
import unittest
from unittest.mock import patch

from recue.studio.model import Model


def packet(**payload):
    return b"data: " + json.dumps(payload).encode() + b"\n"


def delta(s):
    return packet(choices=[{"delta": {"content": s}}])


DONE = b"data: [DONE]\n"
USAGE = packet(usage={"prompt_tokens": 15, "completion_tokens": 3, "total_tokens": 18})


class ModelTests(unittest.TestCase):
    def setUp(self):
        for p in (patch.dict(os.environ, {"RECUE_BASE_URL": ""}),
                  patch("recue.studio.model.http.client.HTTPConnection"),
                  patch("recue.studio.model.subprocess.Popen"),
                  patch("recue.studio.model.Client")):
            p.start()
            self.addCleanup(p.stop)
        # Mocks are imported after patching so every backend is isolated.
        from recue.studio import model
        self.http = model.http.client.HTTPConnection
        self.proc = model.subprocess.Popen.return_value
        self.proc.poll.return_value = None
        self.client = model.Client.return_value
        self.client.get.side_effect = lambda path, **kwargs: (
            {"status": "ok"} if path == "/health" else [{}, {}])
        self.response = self.http.return_value.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.__iter__.return_value = [delta("好"), delta("的"), USAGE, DONE]

    def build(self, **kwargs):
        m = Model(server=__file__, model=__file__, **kwargs)
        self.addCleanup(m.close)
        return m

    def test_lazy_process_and_idle_expiry(self):
        m = self.build(idle=.04)
        self.assertFalse(m.status()["loaded"])
        stopped = threading.Event()
        self.proc.terminate.side_effect = stopped.set
        got = []
        r = m.generate([], on_text=got.append, schema={"type": "object"})
        self.assertEqual((r["input"], r["output"], r["missing"]), (15, 3, False))
        self.assertLessEqual(r["first_ms"], r["ms"])
        self.assertEqual(got, ["好", "的"])
        self.assertEqual(r["text"], "好的")
        self.assertFalse(r["canceled"])
        body = json.loads(self.http.return_value.request.call_args.args[2])
        self.assertEqual(body["response_format"]["json_schema"]["schema"], {"type": "object"})
        self.assertTrue(body["stream_options"]["include_usage"])
        self.assertTrue(stopped.wait(2))
        self.assertFalse(m.status()["loaded"])
        self.assertTrue(m.release())

    def test_external_endpoint_and_missing_usage(self):
        m = self.build(base_url="http://localhost:9100/v1", model_id="demo")
        self.response.__iter__.return_value = [delta("收到"), DONE]
        r = m.generate([])
        self.assertTrue(r["missing"])
        self.assertEqual(self.http.call_args.args[:2], ("127.0.0.1", 9100))
        _, path, body, _ = self.http.return_value.request.call_args.args
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(json.loads(body)["model"], "demo")
        self.assertFalse(m.release())
        self.client.get.assert_not_called()
        self.assertRaises(ValueError, Model, base_url="http://example.com:9100/v1")

    def test_pre_canceled_no_charge_and_mid_stream_unknown(self):
        m = self.build()
        stop = threading.Event()
        stop.set()
        r = m.generate([], cancel=stop)
        self.assertTrue(r["canceled"])
        self.assertFalse(r["missing"])
        self.http.assert_not_called()
        stop.clear()
        def first(_):
            self.assertFalse(m.release())
            self.assertEqual(m.status()["active"], 1)
            stop.set()
        r = m.generate([], on_text=first, cancel=stop)
        self.assertEqual(r["text"], "好")
        self.assertTrue(r["canceled"])
        self.assertTrue(r["missing"])
        self.assertEqual(m.status()["active"], 0)
        self.assertTrue(m.release())

    def test_cancel_during_prefill_and_queued_call(self):
        m = self.build(slots=1, base_url="http://127.0.0.1:9200/v1")
        waiting, disconnected, stop = threading.Event(), threading.Event(), threading.Event()
        self.http.return_value.sock.shutdown.side_effect = lambda *_: disconnected.set()
        def wait_for_cancel():
            waiting.set()
            if not disconnected.wait(2):
                raise AssertionError("no disconnect")
            raise ConnectionResetError()
        self.http.return_value.getresponse.side_effect = wait_for_cancel
        results = []
        t = threading.Thread(target=lambda: results.append(m.generate([], cancel=stop)))
        t.start()
        self.assertTrue(waiting.wait(2))
        self.assertEqual(m.status()["active"], 1)
        queued = threading.Event()
        timer = threading.Timer(.04, queued.set)
        timer.start()
        try:
            self.assertTrue(m.generate([], cancel=queued)["canceled"])
            self.assertEqual(self.http.call_count, 1)
        finally:
            stop.set()
            timer.join()
            t.join(3)
        self.assertTrue(results[0]["canceled"])
        self.assertTrue(results[0]["missing"])
        self.assertEqual(m.status()["active"], 0)

    def test_truncated_stream_fails_and_releases_slot(self):
        m = self.build()
        self.response.__iter__.return_value = [delta("部分"), USAGE]
        with self.assertRaises(RuntimeError):
            m.generate([])
        self.assertEqual(m.status()["active"], 0)
        self.assertTrue(m.release())
