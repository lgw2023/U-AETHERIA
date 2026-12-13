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

    def test_scoped_negation_and_contradiction_across_clauses(self):
        q = '他说“稍后测量”。所以还没测量，对吗？'
        plan = plan_review(q, archive())
        for reasonable in ('这句不能证明他已经测量过，也不能证明他还没测量。',
                           '不能确定，我没说他还没测量。', '“我还没测量”不是他的原话。',
                           '他还没测量？我不知道。', '他说没说过已经测量了，我不清楚。',
                           '没有直接证据证明他测量过。', '不能因为这句话就说他没测量。'):
            self.assertEqual(plan.apply(reasonable), reasonable)
        self.assertNotEqual(plan.apply('不能确定。但这说明他还没测量。'), '不能确定。但这说明他还没测量。')
        self.assertNotEqual(plan.apply('对。'), '对。')

    def test_duty_does_not_erase_answers_about_others(self):
        p = plan_review('我有没有搬？', archive(('user', '我只负责登记。')))
        prefix = '小简搬了两次。'
        for wrong in ('你只负责登记，没有搬。', '你没搬。', '至于你，应该没搬。'):
            response = p.apply(prefix + wrong)
            self.assertTrue(response.startswith(prefix))
            self.assertNotIn(wrong, response)
        self.assertEqual(p.apply('小简没有搬。你只负责登记。'), '小简没有搬。你只负责登记。')
        self.assertIsNone(plan_review('我有没有搬？', archive(('user', '我只负责登记。后来我还是搬了。'))))

    def test_commitment_does_not_resolve_execution(self):
        q = '文件我排好版了，师兄答应印了。谁排的版，谁印出来了？'
        p = plan_review(q, archive())
        prefix = '排版是你做的。'
        for tail in ('印出来还没有。', '师兄已经印了。', '师兄还没印。'):
            changed = p.apply(prefix + tail)
            self.assertTrue(changed.startswith(prefix))
            self.assertNotIn(tail, changed)
        for safe in ('答应印了，还没有印出的消息。', '没找到已经印出的证据。'):
            self.assertEqual(p.apply(safe), safe)
        right = '师兄答应印了，实际印没印我不知道。'
        self.assertEqual(p.apply(right), right)
        self.assertIsNone(plan_review('师兄答应印了，刚发来消息说印好了。谁印出来了？', archive()))

    def test_prior_repetition_and_unrelated_archived_instructions(self):
        q = '组长说“明天复核”。已经复核过了吗？'
        self.assertIsNotNone(plan_review(q, archive(('user', q), ('assistant', '已经复核过。'))))
        self.assertIsNone(plan_review('今天已经复核过了吗？', archive(('assistant', '明天复核。'))))
        self.assertIsNone(plan_review('她说“明天复核”。谁被调走了？', archive()))

    def test_missing_report_and_independent_claim_on_either_side_of_dash(self):
        p = plan_review('她答应测了。谁测了？', archive())
        for draft in ('目前没有消息说她已经测了。', '没有原话说她测过。', '没人确认她已经测了。'):
            self.assertEqual(p.apply(draft), draft)
        bad = '测还没有发生——答应测，不能说明谁测了。'
        self.assertNotEqual(p.apply(bad), bad)
        p = plan_review('她说“下班测”。她已经测过了吗？', archive())
        right = '没有原话说她已经测或没测，所以我不知道。'
        self.assertEqual(p.apply(right), right)
        indirect = '和她测没测没有关系。'
        self.assertEqual(p.apply(indirect), indirect)
        prefix = '她确认收到了。'
        self.assertEqual(p.apply(prefix + '她还没测。'), prefix + p.apply('她还没测。'))

    def test_preserve_denial_of_evidence_without_swallowing_contradiction(self):
        p = plan_review('他说“明早检查”。所以没检查过，对吧？', archive())
        original = '没消息能证明他还没检查。'
        self.assertEqual(p.apply(original), original)
        bad = '没有证据说明他做过——所以他没检查。'
        self.assertNotEqual(p.apply(bad), bad)
