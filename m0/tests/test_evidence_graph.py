import json
import unittest

from aetheria_m0.fact_review import plan_review


def deliver(source, voice, tail='', turns=()):
    return plan_review(source, dict(turns=turns)).project(json.dumps(
        dict(voice=voice, continuation=tail), ensure_ascii=False))


class EvidenceGraphTests(unittest.TestCase):
    def test_two_independent_premises_are_not_the_later_guess(self):
        user = '我今天交了钥匙。我明天要去上课。'
        feeling = '你今天交了钥匙，你明天要去上课，我替你高兴。'
        guess = '你肯定已经搬家了。'
        result = deliver(user, feeling, guess)
        self.assertEqual(result.text, feeling)
        self.assertEqual(result.spoken, feeling + guess)
        self.assertTrue(result.shortened)
        for counter in ('我今天没交钥匙。我明天要去上课。',
                        '我今天交了钥匙。她明天要去上课。',
                        '我今天交了钥匙。我下周要去上课。'):
            self.assertNotIn(feeling, deliver(counter, feeling, guess).text)

    def test_distinct_objects_of_the_same_feeling_do_not_prove_an_observation(self):
        user = '我今天收下了两张卡片。“春分”和“白露”都在。'
        voice = '我喜欢“春分”和“白露”。'
        tail = '你一定准备把它们全寄走。'
        self.assertEqual(deliver(user, voice, tail).text, voice)
        for missing in ('春分', '白露'):
            self.assertNotIn(voice, deliver(user.replace(missing, '别的'), voice, tail).text)
        for invalid in ('我亲眼看见“春分”和“白露”。', '她喜欢“春分”和“白露”。'):
            self.assertNotIn(invalid, deliver(user, invalid, tail).text)
        for qualifier in ('我收回。','如果你真的买了。','其实这是反话。'):
            self.assertNotIn(voice, deliver(user, voice, qualifier).text)

    def test_free_reaction_survives_a_later_independent_question(self):
        source = '我今天终于走完了这条街。'
        feeling = '我心里有点发酸。'
        tail = '你上次住院的时候也这样吗？'
        self.assertEqual(deliver(source, feeling, tail).text, feeling)
        for modifier in ('如果这是真的。','我收回。','才怪。','不过这是反话。'):
            self.assertNotEqual(deliver(source, feeling, modifier).text, feeling)

    def test_self_contained_conditional_has_its_own_consequent(self):
        source = '我今天终于走完了这条街。'
        v = '我心里有点发酸。'
        self.assertEqual(deliver(source, v, '如果你愿意，我想听听后来发生了什么。').text, v)
        for tail in ('如果你愿意。', '如果你也难过，我才难过。', '如果你愿意，我收回。'):
            self.assertNotIn(v, deliver(source, v, tail).text)

    def test_attention_to_distinct_details_survives_but_cannot_invent_them(self):
        user = '我今天在屋顶的花盆里发现了一颗糖。'
        v = '屋顶花盆里的那颗糖，这个细节我挺喜欢的。'
        tail = '不是因为它甜，而是你每天都会去找它。'
        self.assertEqual(deliver(user, v, tail).text, v)
        for changed in ('我今天在屋顶的花盆里没有发现糖。', '我今天在屋顶的水池里发现了一颗糖。',
                        '我今天在屋顶的花盆里发现了一支笔。'):
            self.assertNotIn(v, deliver(changed, v, tail).text)
        for rest in ('不，我收回。', '这只是反话。', '如果这是真的。'):
            self.assertNotIn(v, deliver(user, v, rest).text)

    def test_an_unrelated_guess_cannot_silence_a_later_complete_reaction(self):
        user = '今天我终于拿到了自己的钥匙。“新家”有了“钥匙”和“窗”。'
        voice = '你已经住进去一周了。'
        # A bare emotion after a gap may still refer to the guess.
        self.assertNotEqual(deliver(user, voice, '我也替你高兴。').text, '我也替你高兴。')
        tail = '我喜欢“钥匙”和“窗”。'
        self.assertEqual(deliver(user, voice, tail).text, tail)
        for dependent in ('你要是已经搬完。', '她说。', '我收回。'):
            self.assertNotEqual(deliver(user, dependent, tail).text, tail)

    def test_one_quoted_word_does_not_make_an_observation_a_fact(self):
        s = '今天我终于把冰箱里的“红梅”和“绿豆”取出来了。'
        for v in ('我喜欢“红梅”和“绿豆”，你已经吃过了。', '我喜欢“红梅”，她喜欢“绿豆”。'):
            self.assertNotIn(v, deliver(s, v).text)

    def test_reaction_must_not_lose_its_object_after_clipping(self):
        user = '我今天终于拿到了通知。我原本想知道结果。'
        self.assertNotEqual(deliver(user, '我想知道你看到通知以后怎么想。', '我收回。').text, '我想知道。')

    def test_beneficiary_is_not_a_source_for_a_new_fact(self):
        user = '今天我终于收到了一张自己的照片。'
        v = '我替你高兴。'
        tail = '如果你愿意，我想知道是谁拍的。'
        self.assertEqual(deliver(user, v, tail).text, v)
        self.assertNotEqual(deliver(user, '我替你决定了。', tail).text, '我替你决定了。')

    def test_topic_alignment_may_not_hide_new_modifiers(self):
        q = '我今天在屋顶的花盆里发现了一颗糖。'
        for topic in ('屋顶蓝花盆里的那颗糖', '屋顶花盆里的两颗糖', '花盆里的屋顶糖'):
            line = topic + '，这个细节我挺喜欢的。'
            self.assertNotEqual(deliver(q, line, '不是因为它甜，而是你每天都会去找它。').text, line)
