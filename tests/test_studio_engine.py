"""Exercise persistence and receipt races without a model download."""
import tempfile
import threading
import unittest

from recue.studio.engine import Studio
from recue.studio import rules


class Local:
    def __init__(self):
        self.entered = threading.Event()
        self.proceed = threading.Event()
        self.calls = []

    def generate(self, messages, cancel, on_text=None, schema=None, **kwargs):
        self.calls.append(messages)
        self.entered.set()
        while not cancel.is_set() and not self.proceed.wait(.01):
            pass
        if schema == rules.EDIT_SCHEMA:
            text = '{"rule":"宠物复诊，立即提醒。其他消息，静默记录。","clarification":""}'
        elif schema:
            text = '{"route":"alert"}'
        else:
            text = "已回答"
            if not cancel.is_set():
                on_text(text)
        return dict(text=text, input=8, output=4, missing=False, first_ms=4, ms=15)

    def close(self):
        self.proceed.set()

    def status(self):
        return dict(active=0, slots=2, loaded=False, model="mock")

    def release(self):
        return True


class Checks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.model = Local()
        self.app = Studio(self.tmp.name, model=self.model)
        self.addCleanup(self.app.close)

    def send(self, text="发布受阻，请检查主线", key="build"):
        return self.app.signal("office", text, key=key)

    def done(self):
        self.model.proceed.set()
        self.assertTrue(self.app.wait_idle(2))
        return self.app.state()

    def test_superseded_in_flight(self):
        previous = self.send()
        self.assertTrue(self.model.entered.wait(1))
        self.send("主线已恢复正常")
        s = self.done()
        self.assertEqual(s["events"][0]["id"], previous)
        self.assertFalse(s["messages"])
        self.assertEqual([e["tokens"] for e in s["events"]], [12, 0])
        self.assertEqual(s["tokens"], 12)

    def test_retract_in_flight(self):
        item = self.send()
        self.assertTrue(self.model.entered.wait(1))
        self.app.retract(item)
        s = self.done()
        self.assertEqual(s["messages"], [])
        self.assertEqual(s["events"][0]["route"], "ignore")

    def test_edit_during_inference_revalidates(self):
        self.send()
        self.assertTrue(self.model.entered.wait(1))
        self.app.chat("恢复默认规则")
        with self.app.cv:
            self.assertTrue(self.app.cv.wait_for(lambda: self.app.version == 2, 1))
        s = self.done()
        self.assertEqual(len(s["calls"]), 2)
        self.assertEqual(s["events"][0]["tokens"], 24)
        self.assertEqual([m["version"] for m in s["messages"] if m["role"] == "alert"], [2])

    def test_local_edit_and_unrestricted_fallback(self):
        self.app.chat("以后也通知我会议改期")
        self.assertTrue(self.app.wait_idle(1))
        self.assertEqual(self.model.calls, [])
        self.assertIn("会议改期，立即提醒", self.app.rule)
        self.app.chat("请把宠物复诊通知改成立即提醒")
        s = self.done()
        self.assertIn("宠物复诊", s["rule"])
        self.assertEqual(s["tokens"],12)
        self.assertEqual([m["engine"] for m in s["messages"] if "engine" in m], ["local","model"])

    def test_forced_baseline_and_recovery(self):
        self.app.close()
        self.app = Studio(self.tmp.name, model=self.model, mode="direct")
        self.addCleanup(self.app.close)
        self.send()
        self.send()
        s = self.done()
        self.assertEqual(len(s["calls"]), 2)
        self.assertEqual(len(s["messages"]), 1)
        self.app.close()
        copy = Studio(self.tmp.name, model=Local())
        self.addCleanup(copy.close)
        copy.signal("office", "发布受阻，请检查主线", key="build")
        self.assertTrue(copy.wait_idle(1))
        self.assertEqual(copy.state()["messages"], s["messages"])
        self.assertEqual(copy.state()["tokens"],24)

    def test_stop_and_digest(self):
        self.app.chat("给我讲个故事")
        self.assertTrue(self.model.entered.wait(1))
        self.assertTrue(self.app.stop())
        self.assertTrue(self.app.wait_idle(2))
        self.assertIn("已停止", self.app.state()["messages"][-1]["text"])
        self.send("例会改到周三", "m1")
        self.assertTrue(self.app.wait_idle(2))
        self.assertEqual(self.app.digest(),1)
        self.assertEqual(self.app.digest(),0)
        self.assertEqual(self.app.state()["messages"][-1]["role"], "digest")
