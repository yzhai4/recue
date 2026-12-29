"""Tests use made-up answers. They never generate archive data."""
import unittest
from collections import defaultdict
from recue.live.client import request_hash
from recue.live.context import catalog, grade, ORDER, question, schedule, summarize, settings, reading


class PositionCheck(unittest.TestCase):
    def test_blind_controls_and_reverse(self):
        inputs,goals=catalog()
        self.assertEqual(settings(inputs)["inputs"],
                         "277bdc112e1f48c7dd89f2280d366b623eb232673b3309530657ccc8aa1b6081")
        self.assertEqual(len(inputs),72)
        self.assertEqual(sum(t in goals for t in inputs.values()),21)
        (_,first),(_,last)=schedule(inputs)
        self.assertEqual(first,last[::-1])
        self.assertEqual(len(set(first)),504)
        self.assertEqual(len({request_hash(question(inputs[p,k],order).prompt)
                              for p,k,order in first}),504)

    def test_read_the_target_line_only(self):
        body=next(iter(catalog()[0].values()))
        prompt=question(body,"PTN").prompt
        call=dict(prompt=1,output=1,request=request_hash(prompt),cached=0,finish="stop",text="1")
        for reply,expected in [("1","N"),("1,2","F"),("3","N"),("0","N"),("3,3","?")]:
            self.assertEqual(grade(body,"PTN",dict(call,text=reply)),expected)
        with self.assertRaisesRegex(ValueError,"wrong prompt"):
            grade(body,"NTP",call)

    def test_invalid_pairs_are_not_counted_as_negative(self):
        index,goals=catalog()
        records=defaultdict(dict)
        for block,rows in schedule(index):
            for p,k,o in rows:
                records[block,p,k][o]="F" if o[0]=="T" else "N"
        records["r1","fresh","t01"]["NT"]="?"
        scores,pairs,details=summarize(index,goals,records)
        self.assertEqual(pairs["fresh r1"]["TN/NT"]["valid"],35)
        self.assertEqual(pairs["fresh r1"]["TN/NT"]["flips"],35)
        self.assertEqual(pairs["fresh r1"]["NT/PT"]["flips"],0)
        self.assertEqual(scores["fresh r1"]["NT"]["invalid"],1)
        self.assertEqual(scores["fresh r1"]["NT"]["correct"]+scores["fresh r1"]["NT"]["invalid"],
                         27+int(index["fresh","t01"] in goals))
        report=reading(dict(charges=dict(calls=1008,prompt=1,output=1),identical_replies=503,
                            conditions=scores,paired=pairs,details=details))
        self.assertIn("35/35",report.decode())


if __name__=="__main__":
    unittest.main()
