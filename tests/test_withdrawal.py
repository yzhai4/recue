import unittest
from dataclasses import replace

from recue.live.cases import Signal
from recue.live.intake import validate
from recue.live.runtime import State
from recue.live.withdrawal import Dispatch, Withdrawal, check, deliver


class WithdrawalBoundary(unittest.TestCase):
    def setUp(self):
        self.failure=Signal(0,"e1","e1","office","主线打包失败","松林","B1","group")
        self.recovery=replace(self.failure,id="e2",ref="e2",t=50,body="主线已恢复")

    def test_unsupported_source_and_revision_do_not_enter_cli_benchmark(self):
        validate([self.failure,replace(self.failure,id="duplicate",t=100)])
        with self.assertRaisesRegex(ValueError,"multiple office revisions"):
            validate([self.failure,self.recovery])
        with self.assertRaisesRegex(ValueError,"changed content"):
            validate([self.failure,replace(self.recovery,ref="e1")])
        for source in ("edit","chat","host","mic_asr"):
            with self.assertRaisesRegex(ValueError,"only office"):
                validate([replace(self.failure,source=source)])

    def test_structured_update_is_needed_to_suppress_in_flight_work(self):
        # First reproduce the limitation of the archived single-revision classifier.
        state=State()
        state.observe(self.failure)
        state.observe(self.recovery)
        state.apply(self.recovery,"N")
        state.apply(self.failure,"F")
        state.commit(70)
        self.assertEqual([a["incident"] for a in state.alerts],["e1"])
        row=dict(alerts=state.alerts,calls=[dict(confirm=True,text="F",ids=["e1"],start=30,end=70)])
        self.assertEqual(check(row),1)
        withdrawal=Withdrawal(50,"松林","B1","e1","withdrawn")
        self.assertFalse(deliver(state.alerts,[withdrawal]))
        for patch in [dict(incident="e2"),dict(project="云杉"),dict(job="B2"),dict(t=71)]:
            self.assertEqual(deliver(state.alerts,[replace(withdrawal,**patch)]),state.alerts)

    def test_a_new_revision_can_still_be_sent(self):
        gate=Dispatch()
        gate.withdraw(Withdrawal(50,"松林","B1","e1","recovered"))
        old=dict(t=50,project="松林",job="B1",incident="e1")
        new=dict(old,t=60,incident="e3")
        self.assertFalse(gate.deliver(old))
        self.assertTrue(gate.deliver(new))
        self.assertFalse(gate.deliver(new))
        with self.assertRaisesRegex(ValueError,"clock"):
            gate.deliver(old)


if __name__=="__main__":
    unittest.main()
