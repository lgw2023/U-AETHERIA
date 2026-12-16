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
