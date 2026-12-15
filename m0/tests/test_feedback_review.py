import unittest

from aetheria_m0.fact_review import plan_review


def reply(question, draft, *answers):
    turns = [{'entries': [{'role': 'user', 'text': '随便聊聊。'}]
              + ([{'role': 'assistant', 'text': a}] if a else [])} for a in answers]
    review = plan_review(question, {'turns': turns})
    return review.apply(draft) if review else draft


class FeedbackTests(unittest.TestCase):
    def test_recover_independent_response_without_followup_claim(self):
        q = '我只是想分享，而且我挺喜欢你说的“绕个小弯”。'
        draft = '原来你是为了散心。“绕个小弯”这个说法你喜欢就好——你肯定开心了。'
        self.assertEqual(reply(q, draft, '像是绕个小弯。', '你没提去多久。'), '“绕个小弯”这个说法你喜欢就好。')

    def test_positive_needs_current_owner_and_delivered_words(self):
        draft = '“收个尾”你喜欢就好。'
        prev = '正好收个尾。'
        for q in ['我不喜欢你说的“收个尾”。', '他喜欢你说的“收个尾”。',
                  '我喜欢你说的“收个尾”？', '我喜欢你说的“收个尾”，这是反话。',
                  '我喜欢你说的“收个尾”，不对，我收回。', '我喜欢你说的“留一点”。']:
            with self.subTest(q=q):
                self.assertNotEqual(reply(q, draft, prev), draft)
        q = '我喜欢你说的“收个尾”。'
        self.assertEqual(reply(q, draft, prev), draft)
        for history in [(), (prev, None), ('挺好。',), ('你说过“收个尾”。',)]:
            self.assertNotEqual(reply(q, draft, *history), draft)

    def test_user_feedback_does_not_prove_material_or_plan(self):
        q = '我挺喜欢你说的“暂时歇脚”，但那东西是新的。'
        lead = '“暂时歇脚”你喜欢就好。'
        self.assertEqual(reply(q, lead + '你一定准备把它送走了。', '像是暂时歇脚。'), lead)
        self.assertEqual(reply('我今天把衣服放进了收纳箱。', '收纳箱，木头的，挺沉吧。整理好了就好。'), '嗯。')

    def test_allow_personal_taste_and_genuine_question(self):
        for draft in ['我倒是更喜欢短一点的。', '你喜欢哪里？', '你不喜欢也没关系。']:
            self.assertEqual(reply('我不喜欢你说的“走着瞧”。', draft, '走着瞧。'), draft)

    def test_separate_temporal_question_still_gets_its_fact_check(self):
        q = '我喜欢你说的“慢慢来”。前台说“下班再审”。她已经审过了吗？'
        self.assertIn('下班再审', reply(q, '她肯定还没审。', '慢慢来。'))

    def test_indirect_curiosity_survives_without_repeating_the_question(self):
        previous = '现在好找吗？'
        q = '我挺喜欢你问我“现在好找吗”，小事也有意思。'
        lead = '我就是想知道它顺不顺手。'
        self.assertEqual(reply(q, lead + '下次应该很轻松。还打算放哪儿？', previous), lead)
        for risk in ('我就是想知道你后来又去过没有。', '我就是想知道你为什么一直留着它。'):
            self.assertNotEqual(reply(q, risk, previous), risk)

    def test_unassigned_time_is_not_spent_time(self):
        q = '这周有五天我在外面。我很喜欢你说的“歇一歇”。'
        for invented in ('你真正排练就两天。', '所以实际练习了2天。', '只花了两天排练。', '剩下两天都在排练。'):
            with self.subTest(invented=invented):
                self.assertNotEqual(reply(q, invented, '歇一歇。'), invented)
        exact = '排练了两天。'
        self.assertEqual(reply('我排练了两天。我挺喜欢你说的“慢一点”。', exact, '慢一点。'), exact)
        self.assertNotEqual(reply('下周我打算排练两天。我很喜欢你说的“慢一点”。', exact, '慢一点。'), exact)

    def test_time_claims_and_unsupported_storage_are_independent(self):
        q = '我今天终于排好了。'
        for claim in ('我记下了。', '这个我已经保存了。', '已经帮你记住了。', '这件事我会一直记得。'):
            with self.subTest(claim=claim):
                self.assertNotEqual(reply(q, claim), claim)
        for truth in ('我没有保存。', '我没记下。', '我不确定能不能记住。'):
            self.assertEqual(reply(q, truth), truth)

    def test_salvage_only_an_anchored_independent_appreciation(self):
        previous = '像个小停顿。'
        q = '有两天我不在。我很喜欢你说的“小停顿”。'
        good = '你喜欢这个比喻就好。'
        for before in ('真正干活就三天。', '这个我记下了。', '三天都在忙——我替你保存了。'):
            self.assertEqual(reply(q, before + good, previous), good)
        self.assertNotEqual(reply(q, good, None), good)
        self.assertNotEqual(reply('我不喜欢你说的“小停顿”。', good, previous), good)
        self.assertNotEqual(reply(q, '你喜欢这个比喻就好，我替你保存了。', previous),
                            '你喜欢这个比喻就好，我替你保存了。')

    def test_recall_is_not_a_claim_of_storage(self):
        q = '我今天终于取回来了。'
        text = '我记得你说过。'
        self.assertEqual(reply(q, text, '你要去取回来。'), text)
        for draft in ('我记下来了。', '这件事已经存好了。', '我给你保存了。'):
            self.assertNotEqual(reply(q, draft), draft)

    def test_different_quote_does_not_anchor_a_pronoun(self):
        q = '我很喜欢你说的“小小的停顿”。'
        draft = '“打一场硬仗”是我说的。你喜欢这个词就好。'
        self.assertNotIn('你喜欢这个词', reply(q, draft, '像个小小的停顿。'))
