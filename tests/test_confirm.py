"""Counterexamples for the actual verification queue. All replies here are test doubles."""

import copy
import time
import unittest
from dataclasses import asdict, replace

from recue.live.adapter import plan
from recue.live.analysis import assess, trace_check
from recue.live.cases import Signal, digest
from recue.live.client import now_ms, prompts, request_hash
from recue.live.confirm_runtime import replay
from recue.live.confirmation import CONFIRM, FRESH
from recue.live import transfer


def message(i, text, channel="group", t=0):
    return Signal(t, f"v{i}",f"v{i}","office",text,"松林",f"B{i}",channel)


def batch():
    return [message(i, s) for i,s in enumerate(("收到。","主线失败","谢谢。","个人分支失败",
                                                 "已收到。","收到。"))]


class Stub:
    def __init__(self, answers):
        self.answers = list(answers)
        self.requests = []

    def infer(self, prompt, origin):
        begin = now_ms(origin)
        self.requests.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer,tuple):
            delay,answer = answer
            time.sleep(delay)
        return dict(start=begin,first=begin,end=now_ms(origin),request=request_hash(prompt),
                    text=answer,finish="stop",prompt=20,output=2,cached=0,server_ms=[None,None])


def simulate(events, answers, arm="guarded", slots=1):
    client = Stub(answers)
    row = replay(events,arm,slots,client)
    row.update(arm=arm, inputs=digest([asdict(x) for x in events]), activity=[1]*(slots+1),poll_errors=0)
    trace_check(row,events)
    assert not client.answers
    return row,client.requests


class VerificationTests(unittest.TestCase):
    def test_two_selected_facts_are_asked_separately_and_billed(self):
        events = batch()
        row, requests = simulate(events, ["1,2","1","0"])
        self.assertEqual([x["ids"] for x in row["calls"][1:]], [["v1"],["v3"]])
        self.assertEqual([x["parent"] for x in row["calls"]],[None,0,0])
        for i,j in [(1,1),(2,3)]:
            self.assertEqual(requests[i],plan("direct",prompts("route",[events[j]])).prompt)
        self.assertEqual([a["job"] for a in row["alerts"]],["B1"])
        self.assertEqual(row["alerts"][0]["t"],row["calls"][1]["applied"])
        stats,_,_ = assess(row,events,{"goals":[]})
        self.assertEqual((stats["calls"],stats["confirmations"],stats["confirmation_tokens"],
                          stats["tokens"],stats["retries"]),(3,2,44,66,0))
        for field,bad in [("parent",23), ("confirm",False), ("retry",True), ("request","reuse")]:
            changed = copy.deepcopy(row)
            changed["calls"][1][field] = bad
            with self.assertRaises(ValueError):
                trace_check(changed,events)
        missing = copy.deepcopy(row)
        missing["calls"].pop()
        with self.assertRaisesRegex(ValueError,"missing confirmation"):
            trace_check(missing,events)

    def test_one_retained_line_does_not_trigger_confirmation(self):
        events = batch()
        events[3] = message(3,"明天几点？")
        row, _ = simulate(events, ["1"])
        self.assertEqual(row["calls"][0]["kept"],[1])
        self.assertEqual(row["alerts"][0]["job"],"B1")
        self.assertEqual(row["calls"][0]["confirm"],False)

    def test_bot_and_single_suppression(self):
        body = "主线又亮黄灯了，今晚的包发不出去了。"
        events = [message(1,body),message(2,body,"bot")]
        row, requests = simulate(events, ["1"])
        self.assertEqual([a["job"] for a in row["alerts"]],["B2"])
        self.assertEqual(row["calls"][-1]["finish"],"local")
        self.assertEqual(len(requests),1)
        control,_ = simulate(events, ["1","1"],"verify")
        self.assertEqual(len(control["alerts"]),2)

    def test_malformed_multi_routes_to_retries_not_recursive_confirmation(self):
        row, _ = simulate(batch(), ["1,1","0","1","0","0","0","0"])
        self.assertEqual(row["invalid"],1)
        self.assertEqual(sum(c["retry"] for c in row["calls"]),6)
        self.assertFalse(any(c["confirm"] for c in row["calls"]))
        malformed,_ = simulate(batch(),["1","?"])
        self.assertEqual(malformed["invalid"],1)
        self.assertFalse(malformed["alerts"])
        self.assertTrue(malformed["calls"][1]["confirm"])

    def test_chat_arriving_during_batch_goes_before_confirmation(self):
        events = batch()+[Signal(3,"chat","chat","chat","请帮我算一下次数。")]
        row, _ = simulate(events,[(.025,"1"),"15次","1"])
        self.assertEqual([c["kind"] for c in row["calls"]],["route","chat","route"])
        self.assertTrue(row["calls"][2]["confirm"])
        self.assertGreaterEqual(row["alerts"][0]["t"],row["calls"][1]["applied"])

    def test_no_provisional_notification_on_rejection_or_unconfirmed_tampering(self):
        row, _ = simulate(batch(),["1","0"])
        self.assertFalse(row["alerts"])
        premature,_ = simulate(batch(),["1","1"])
        premature["alerts"][0]["t"] = premature["calls"][0]["applied"]
        with self.assertRaisesRegex(ValueError,"reconstruct"):
            trace_check(premature,batch())

    def test_factorial_controls_and_disjoint_text(self):
        self.assertEqual(CONFIRM.manifest(),transfer.manifest())
        self.assertEqual(digest(FRESH.manifest()),
                         "6e75a11beade69a63efff17061df88db16b17dae07b0d9f5ce7897443a1c3bff")
        for arm, count in ((CONFIRM,864),(FRESH,576)):
            segments = list(arm.schedule(2))
            self.assertEqual(sum(len(rows) for _,_,rows in segments),count)
            order = {}
            for rep,n,rows in segments:
                for i,b,method in rows:
                    order.setdefault((rep,n,i,b),[]).append(method)
            for (rep,n,i,b),names in order.items():
                self.assertEqual(set(names),set(arm.arms))
                self.assertEqual(names,order[1-rep,n,i,b][::-1])
        for i in range(12):
            a,truth=CONFIRM.build(i,"A")
            b,new=FRESH.build(i,"A")
            self.assertEqual(truth,new)
            self.assertEqual(a,tuple(replace(y,body=x.body) for x,y in zip(a,b)))
            self.assertTrue(all(x.body != y.body for x,y in zip(a,b) if x.source=="office"))


if __name__ == "__main__":
    unittest.main()
