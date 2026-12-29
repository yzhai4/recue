import unittest

from recue.live.replies import check_text


class ShortReplyChecks(unittest.TestCase):
    def test_task_number_and_negation(self):
        question = "M117 目前怎么样？请带上编号。"
        state = {"M117":"oom"}
        self.assertTrue(check_text(question,"1. M117 状态=oom，表示内存不足。",state)[1])
        for wrong in ("M1170 状态=oom。", "M117 没有 OOM", "M117 从 OOM 恢复了。",
                      "M117 状态=oom。已经恢复。"):
            self.assertFalse(check_text(question,wrong,state)[1])

    def test_numeric_contradiction_and_wrong_factors(self):
        q = "今天要跑 3 组实验，每组 5 次，不算预热，总共多少次？"
        self.assertTrue(check_text(q,"1. 3 组 × 5 次 = 15 次。\n答案：15",{})[1])
        for wrong in ("总共16次，不能是15次","1. 3 × 6 = 15 次。","15 次。答案：16"):
            self.assertFalse(check_text(q,wrong,{})[1])

    def test_time_is_recomputed(self):
        q = "实验 23:45 启动，运行 25 分钟。几点结束？按 HH:MM 回答。"
        self.assertEqual(check_text(q, "00：10",{}),("00:10",True))
        self.assertFalse(check_text(q, "23:10",{})[1])


if __name__ == "__main__":
    unittest.main()
