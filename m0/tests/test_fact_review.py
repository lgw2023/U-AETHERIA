import unittest

from aetheria_m0.fact_review import plan_review


def archive(*messages, memory=()):
    return {"turns": [{"entries": [{"role": role, "text": text}]} for role, text in messages],
            "memory": [{"content": text, "type": "summary"} for text in memory]}


class FactReviewTests(unittest.TestCase):
    def test_temporal_claims_and_unknowns(self):
        plan = plan_review('前台说“材料收到了，下班再审”。她已经审过了吗？', archive())
        for wrong in ('她还没审。', '已经审过了。', '她说下班再审，说明现在还没开始审。',
                      '不能这么说。她肯定还没审，但没法证明别的。', '对，已经审过。'):
            with self.subTest(wrong=wrong):
                result = plan.apply(wrong)
                self.assertNotEqual(result, wrong)
                self.assertIn('下班再审', result)
        for right in ('只说下班再审，之前审过没有还不知道。', '不能断定她没审。',
                      '没审过也有可能，审过也有可能。', '她没有说“还没审”。',
                      '未必。她可能已经审过，也可能还没审。', '并不代表她已经审过了。'):
            self.assertEqual(plan.apply(right), right)

    def test_split_predicate_and_source(self):
        a = archive(('user', '我提议让店员开箱。'), ('assistant', '他应该已经开过箱了。'))
        p = plan_review('店员答复“明早开箱”。所以箱子他已经开过箱了？', a)
        self.assertNotEqual(p.apply('他还没开箱。'), '他还没开箱。')
        self.assertIsNone(plan_review('他已经开过箱了？', a))
        self.assertIsNone(plan_review('店员说“明早开箱”。他已经签收了？', a))

    def test_admitted_user_history_only(self):
        q = '所以她还没核对，对吗？'
        p = plan_review(q, archive(('user', '她说“明早核对”。'), ('assistant', '她还没核对。')))
        self.assertNotEqual(p.apply('对，她还没核对。'), '对，她还没核对。')
        self.assertIsNone(plan_review(q, archive(('assistant', '她说“明早核对”。'))))
        self.assertIsNone(plan_review(q, archive()))
        self.assertIsNone(plan_review(q, archive(('user', '她说“明早核对”。'), memory=('她昨晚核对过了。',))))

    def test_counterevidence_and_other_speakers(self):
        q = '小吴说“明天校对”。小吴已经校对过了吗？'
        for prior in ('小吴昨晚校对过了。', '小吴说还没校对。', '已经校对过一轮。'):
            self.assertIsNone(plan_review(q, archive(('user', prior))))
        self.assertIsNotNone(plan_review(q, archive(('user', '小王昨晚校对过了。'))))
        self.assertIsNone(plan_review('小吴说“明天校对”。小王已经校对过了吗？', archive()))
        self.assertIsNone(plan_review('小吴说“还没校对，明天校对”。已经校对过了？', archive()))

    def test_no_wait_for_unrelated_and_clear_results(self):
        for q in ('今天下班再去。', '他周末去过了吗？', '如果她明天去，那她去过了吗？',
                  '他说“明天还书吗？”现在已经还书了？', '她昨晚上填完了。填过了吗？',
                  '老师说“还没批，明天批”。已经批过了吗？', '他说明早过来。换你会怎么做？',
                  '你觉得我现在该怎么选？', '我去拿个东西。', '那家咖啡馆，我当时进去了吗？'):
            with self.subTest(q=q):
                self.assertIsNone(plan_review(q, archive()))

    def test_responsibility_is_not_action(self):
        a = archive(('user', '我只负责登记。'), ('assistant', '你没有搬过。'))
        p = plan_review('那我有没有搬？', a)
        self.assertNotEqual(p.apply('你没搬，你只负责登记。'), '你没搬，你只负责登记。')
        self.assertEqual(p.apply('你只说负责登记，搬过没有我不知道。'), '你只说负责登记，搬过没有我不知道。')
        self.assertIsNone(plan_review('不过我后来也搬过。那我有没有搬？', a))
