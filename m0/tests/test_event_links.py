import json
import unittest

from aetheria_m0.fact_review import plan_review
from aetheria_m0.turn_sources import coordinates


def review(q, raw, previous=''):
    turns = [dict(entries=[dict(role='user', text=previous),
                           dict(role='assistant', text='我在听。')])] if previous else []
    plan = plan_review(q, dict(turns=turns))
    return plan.apply(raw) if plan else raw


class LinkTests(unittest.TestCase):
    def test_interval_belongs_to_predicate_not_sibling(self):
        previous = '我练了八年滑雪。今天卖掉了雪板。'
        q = '你会舍不得吗？'
        good = '你练了八年滑雪。'
        self.assertEqual(review(q, good, previous), good)
        for draft in ('雪板陪了你八年。', '雪板陪你练了八年。', '你妹妹练了八年滑雪。'):
            self.assertNotIn('八年', review(q, draft, previous))
        self.assertEqual(review(q, '雪板陪了你八年。', '雪板陪了我八年。'), '雪板陪了你八年。')
        self.assertNotIn('八年', review(q, good, '我没练了八年滑雪。'))

    def test_mention_is_not_a_report(self):
        for verb in ('说', '讲'):
            draft = '听你说“下周不用去拍照了”，我心里空了一下——桥上肯定有人在等你。'
            for who in ('她跟我', '他对我'):
                source = '我今天回来。' + who + verb + '下周不用去拍照了。'
                self.assertEqual(review(source, draft), '我心里空了一下。')
                self.assertEqual(review(source, draft+'我收回。'), '嗯。')
            for who in ('她以为我', '她没跟我', '他让我', '她问我'):
                self.assertEqual(review('我今天回来。'+who+verb+'下周不用去拍照了。', draft), '嗯。')

    def test_textual_response_has_no_claim_about_the_scene(self):
        q = '我今天把擦琴的那块布也寄走了。'
        lead = '连擦琴的那块布也寄走了，'
        body = '我听着有点舍不得。'
        tail = '你从小就盼着这件事了。'
        packet = lambda s: json.dumps(dict(voice=lead+s, continuation=tail))
        self.assertEqual(review(q, packet(body)), body)
        for s in ('我听着你妹妹在哭。', body+'才怪。', body+'我收回。'):
            self.assertNotEqual(review(q, packet(s)), body)

    def test_direction(self):
        q = '今天我把三张照片寄给了姐姐。'
        line = '你今天把三张照片寄给了姐姐，我很高兴。'
        self.assertEqual(review(q, line), line)
        for other in ('今天姐姐把三张照片寄给了我。', q.replace('姐姐','妹妹'), q.replace('三','两')):
            self.assertNotIn('寄给', review(other, line))

    def test_connected_attitude_keeps_its_own_reason(self):
        q = '我今天取回了相册。'
        line = '我有点难过，因为你今天取回了相册。'
        self.assertEqual(review(q, line+'你从小就盼着它了。'), line)
        self.assertNotIn('因为', review(q.replace('取回','寄出'), line))
        self.assertNotIn('因为', review(q, line+'我收回。'))

    def test_praise_is_about_shared_words_only(self):
        q = '我喜欢你说“还给她”。可是她真的想知道吗？'
        prior = '我愿意还给她。'
        a = dict(turns=[dict(entries=[dict(role='user', text='你怎么想？'),
                                     dict(role='assistant', text=prior)])])
        p = plan_review(q, a)
        raw = '我喜欢那个说法，因为她从小就在等你。'
        self.assertEqual(p.apply(raw), '我喜欢那个说法。')
        self.assertNotIn('喜欢', p.apply(raw+'我收回。'))

    def test_changed_duration_and_fronting(self):
        q = '你觉得怎么样？'
        source = '我练了八年滑雪。'
        for raw in ('你练了五年滑雪。', '八年里它陪着你练习。'):
            self.assertNotEqual(review(q, raw, source), raw)
        self.assertEqual(review(q, '我舍不得。雪板陪了你八年。', source), '我舍不得。')
        self.assertNotIn('舍不得', review(q, '我舍不得。雪板陪了你八年。我收回。', source))

    def test_worker_receives_positions_only(self):
        hints = coordinates('我练了八年滑雪。今天卖掉了雪板。', {})
        self.assertIn(['duration', 'current', -1, 0, 1, 2, 3, 5], hints)
        self.assertNotIn('滑雪', str(hints))

    def test_fallback_preserves_action_span_without_lexical_tags(self):
        from unittest.mock import patch
        source = '我做了十二年巧克力，今天把小秤送给学徒了。'
        with patch('aetheria_m0.event_links.words', return_value=()):
            self.assertIn(['duration','current',-1,0,1,2,3,6], coordinates(source, {}))
            claim = '我觉得它是你十二年手艺的见证者。'
            self.assertNotEqual(review('你说的是什么？', claim, source), claim)
            ok = '你做了十二年巧克力。'
            self.assertEqual(review('你怎么看？', ok, source), ok)

    def test_reading_adjunct_keeps_the_experience(self):
        q = '我今天把合照寄走了。'
        first = '我听着这话，心里有点发沉。'
        self.assertEqual(review(q, first+'你从小就盼着这一天了。'), first)
        self.assertNotEqual(review(q, first+'我收回。'), first)

    def test_implicit_beneficiary_does_not_replace_actor(self):
        source = '我给人修了八年钟。'
        claim = '你修了八年钟。'
        self.assertEqual(review('你怎么看？', claim, source), claim)
        self.assertNotEqual(review('你怎么看？', claim, '我没修了八年钟。'), claim)

    def test_interval_in_intent_or_correction_does_not_establish_experience(self):
        claim = '你练了五年拳击。'
        for earlier in ('我打算练五年拳击。', '我练了五年拳击。说错了，只学了三年。',
                        '假如我练了五年拳击。'):
            self.assertNotEqual(review('你怎么看？', claim, earlier), claim)
        self.assertNotEqual(review('说错了，只学了三年。', claim, '我练了五年拳击。'), claim)
        self.assertEqual(review('你怎么看？', claim, '我练了五年拳击。说错地点了。'), claim)
