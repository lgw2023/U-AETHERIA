import sys
import json
import unittest
from aetheria_m0.fact_review import plan_review


@unittest.skipUnless(sys.platform == "darwin", "System Chinese segmentation")
class RoleTests(unittest.TestCase):
    def test_same_result_different_order(self):
        a = '你今天注销了邮箱，我心里沉了一下。'
        b = '你把两张车票寄给了阿云，我也挺高兴。'
        other = '我把两张车票寄给了阿云。'
        for source in ['今天我把邮箱注销了。','我今天注销了邮箱。']:
            self.assertEqual(plan_review(source+other, {}).apply(a+b), a+b)
        for source in ['今天我没把邮箱注销。','今天我想把邮箱注销了。','今天我把账号注销了。',
                       '今天小程把邮箱注销了。','昨天我把邮箱注销了。','今天我只注销了邮箱。']:
            self.assertEqual(plan_review(source+other, {}).apply(a+b), b, source)
        for source in [other.replace('两','三'),other.replace('阿云','阿苏'),'阿云把两张车票寄给了我。']:
            self.assertEqual(plan_review('今天我把邮箱注销了。'+source, {}).apply(a+b), a)

    def test_ellipsis_in_the_stimulus(self):
        line = '听到你真的注销了，我心里沉了一下。'
        for text, valid in [('今天我把用了十年的邮箱注销了。', True),
                            ('今天我把邮箱注销了。我把会员卡注销了。', False),
                            ('我打算注销了。', False), ('我今天没注销。',False),
                            ('我听说小雨注销了。',False)]:
            p = plan_review(text,{})
            self.assertEqual(bool(p and p.apply(line)==line),valid,text)

    def test_new_participant_in_question(self):
        a='我心里沉了一下。'
        b='他怎么安慰你的？'
        p=plan_review('我今天把钥匙交给了搭档。',{})
        self.assertEqual(p.apply(json.dumps(dict(voice=a, continuation=b))),a)
        for tail in ['我收回。','才怪。','如果这是真的。']:
            self.assertNotIn(a,p.apply(a+b+tail))

    def test_multiple_addressees(self):
        ar=dict(turns=[dict(entries=[dict(role='user',text='我今天没闻到香味。'),
                                     dict(role='assistant',text='香味躲起来了。')])])
        q='“躲起来”我很喜欢。你说它藏起来了，你真觉得还有味道吗，还是另有所指？我刚才说我闻见了什么？'
        self.assertEqual(plan_review(q,ar).guidance()['targets'],['assistant','user'])

    def test_scope_and_sibling_acts(self):
        text = '今天我把用了十年的邮箱注销了。'
        statement = '听到你真的注销了，我心里沉了一下。'
        p = plan_review(text, {})
        for tail, want in [('我想知道，你是在点确认前写的吗？', statement),
                           ('你从小就盼着这件事了。', statement),
                           ('如果这是真的。', ''), ('我收回。', '')]:
            for raw in (statement + tail, json.dumps(dict(voice=statement, continuation=tail))):
                self.assertEqual(p.apply(raw) == statement, bool(want), raw)

    def test_instrument_is_not_a_person(self):
        from aetheria_m0.episode import references
        self.assertFalse(list(references('光是窗外的吉他声和你这会儿的高兴。')))
        self.assertEqual(list(references('你说剩下的他自己写。')), ['他'])
