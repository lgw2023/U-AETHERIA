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
