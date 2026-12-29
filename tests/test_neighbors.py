import unittest

from recue.live.neighbors import counts, first_pass
from recue.live.cases import Signal


class Relabeling(unittest.TestCase):
    def test_condition_on_observed_valid_submissions(self):
        events=[Signal(0,x,x,"office","主线编译失败","松林",x,"group") for x in ("a","b","c")]
        original=dict(kind="route",retry=False,ids=["a","b","c"],kept=[0,2],
                      text="FNN",raw="1",request="h")
        row=dict(scenario="test",calls=[original,dict(original,confirm=True),
                                          dict(original,retry=True),dict(original,text="?")])
        groups=first_pass([(row,events)])
        self.assertEqual([x["line"] for x in groups[events[0].body]],[1,2])
        measured,examples=counts(groups)
        self.assertEqual((measured["changed"],measured["same_prompt_flips"]),(1,1))
        self.assertEqual(len(examples),1)
        groups[events[0].body][0]["request"]="new"
        new,_=counts(groups)
        self.assertEqual((new["changed"],new["same_prompt_flips"]),(1,0))


if __name__=="__main__":
    unittest.main()
