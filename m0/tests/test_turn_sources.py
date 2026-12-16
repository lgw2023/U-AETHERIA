import json
import sys
import unittest

from aetheria_m0.fact_review import plan_review


class TurnSourcesTests(unittest.TestCase):
    def test_two_questions_after_unquoted_appreciation(self):
        previous = '明早我还想配一首新的歌。'
        archive = dict(turns=[dict(entries=[dict(role='user', text='明天唱什么？'),
                                            dict(role='assistant', text=previous)])])
        plan = plan_review('我喜欢你把明早也留给音乐。你是想象他跟我一起，还是认为他来了？我说过他在哪儿吗？', archive)
        self.assertEqual(plan.guidance()['targets'], ['assistant', 'user'])

    def test_conjunction_and_independent_reactions(self):
        a, b = '我今天领到了窑工证。', '我把第一只碗送给了师父。'
        x, y = '你今天领到了窑工证，我也挺高兴。', '你把第一只碗送给了师父，我替你开心。'
        for source, want in [(a+b, x+y), (a+b.replace('师父', '哥哥'), x),
                             (a.replace('我', '同事')+b, y), (a.replace('领到了','没领到')+b,y),
                             (a.replace('我今天','我打算今天')+b,y), (a+b.replace('一','二'),x)]:
            p = plan_review(source, dict(turns=[]))
            for draft in (x+y, json.dumps(dict(voice=x, continuation=y))):
                self.assertEqual(p.apply(draft), want, source)

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS lexical tagging')
    def test_aspect_is_not_a_new_event(self):
        x = '你今天领到窑工证，我也挺高兴。'
        for q in ('我今天领到了窑工证。','今天我领到了窑工证。'):
            p = plan_review(q, dict(turns=[]))
            for tail in ('','你从小就盼着这件事了。','你小时候也参加过这种比赛。'):
                for draft in (x+tail, json.dumps(dict(voice=x, continuation=tail))):
                    self.assertEqual(p.apply(draft), x)
        for q in ('我今天没领到窑工证。','我昨天领到了窑工证。','我今天想领到窑工证。',
                  '我今天听说她领到了窑工证。','我今天领到了两张窑工证。'):
            p = plan_review(q, dict(turns=[]))
            self.assertNotIn(x, p.apply(x) if p else '')

    def test_qualification_and_tail(self):
        x = '你今天领到了窑工证，我也挺高兴。'
        p = plan_review('我今天领到了窑工证。', dict(turns=[]))
        for tail in ('你从小就盼着这件事了。','你小时候也参加过这种比赛。'):
            self.assertEqual(p.apply(x+tail), x)
        for tail in ('我收回。','才怪。','如果这是真的。'):
            self.assertNotIn(x, p.apply(x+tail))
