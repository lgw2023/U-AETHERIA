import unittest

from aetheria_m0.fact_review import plan_review


def turn(user, reply=None):
    entries = [{'role': 'user', 'text': user}]
    if reply:
        entries.append({'role': 'assistant', 'text': reply})
    return {'entries': entries}


class WordingTests(unittest.TestCase):
    def test_challenge_cannot_rewrite_a_guess_or_invent_a_quote(self):
        for previous, draft in [
            ('三天啊，挺磨人的。能调通就好。', '是我把“卡了三天”说成了“熬了三天”，其实你只说接口卡了三天，没提过程。是我多推了一步。'),
            ('总算通了，这三天怕是没少耗在那一处。', '你说的是卡了三天，我上句写成了这三天一直在调，那是多出来的。'),
        ]:
            with self.subTest(previous=previous):
                plan = plan_review('我有说这三天一直在调它吗？', {'turns': [turn('卡了三天的接口，今天总算调通了。', previous)]})
                self.assertIsNotNone(plan)
                answer = plan.apply(draft)
                self.assertNotIn('熬了三天', answer)
                self.assertNotIn('一直在调', answer)
                self.assertIn(previous, answer)

    def test_qualification_survives_even_inside_literal_substrings(self):
        for prior in ('没说你签了。', '可能你签了。', '你签了吗？', '我想知道你签了没有。'):
            p = plan_review('你刚才说我签了？', {'turns': [turn('在讨论合同。', prior)]})
            self.assertNotEqual(p.apply('我说了“你签了”。'), '我说了“你签了”。')
        p = plan_review('你刚才说了什么？', {'turns': [turn('嗯。', '我有点担心你会迟到。')]})
        for draft in ('我说的是“我有点担心你会迟到”。', '我只是担心你会迟到。', '我说我担心你会迟到。'):
            self.assertEqual(p.apply(draft), draft)

    def test_missing_assistant_is_neither_confirmation_nor_denial(self):
        for history in ([], [turn('好的。', '已经定了。'), turn('那时间呢？')]):
            plan = plan_review('你刚才说过已经定了？', {'turns': history, 'memory': [{'content': '已经定了。'}]})
            for draft in ('我说过“已经定了”。', '我没说过。', '对。'):
                self.assertNotEqual(plan.apply(draft), draft)
            self.assertEqual(plan.apply('记不清了。'), '记不清了。')

    def test_minimal_acknowledgment_is_not_an_admission(self):
        plan = plan_review('我有说一直在排队吗？', {'turns': [turn('叫号等了三小时。', '嗯。')]})
        result = plan.apply('没有，你没提过程。是我自己多推了一步。')
        self.assertEqual(result, '没有，你没提过程。')

    def test_personal_reaction_and_incidental_encounter(self):
        p = plan_review('卡了三天的接口，今天总算调通了。', {})
        reaction = '卡了三天，总算通了——听你说这句话，我都跟着松快了一点。'
        self.assertEqual(p.apply(reaction), reaction)
        p = plan_review('说话吧。今天我骑车回家，半路又拐去听了一场露天演出。', {})
        self.assertEqual(p.apply('这弯拐得挺好。是在哪一段路上碰见的？'), '这弯拐得挺好。')
