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
