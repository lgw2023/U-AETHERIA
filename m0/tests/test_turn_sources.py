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

    def test_paired_admitted_sources_never_cross_a_missing_reply(self):
        x = '你收到了聘书，你今天交了钥匙，我很开心。'
        q = '我今天交了钥匙。'
        entries = [dict(role='user', text='我收到了聘书。'), dict(role='assistant', text='恭喜。')]
        for history, valid in ((entries, True), (entries[:1], False),
                               ([dict(role='user', text='你好吗？'), dict(role='assistant', text='我收到了聘书。')], False)):
            p = plan_review(q, dict(turns=[dict(entries=history)]))
            self.assertEqual(p.apply(x) == x, valid)

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS lexical tagging')
    def test_unverified_story_cannot_supply_its_own_cause(self):
        p = plan_review('今天我领回了小狗。', dict(turns=[]))
        whole = '医生已经向我保证它彻底好了。你从小就盼着这件事了。'
        self.assertEqual(p.apply(whole), '嗯。')

    def test_excluded_and_malformed_inputs(self):
        from aetheria_m0.lexical import words
        for text in ('', 'a\0b', '🧦', '句' * 121):
            self.assertEqual(words(text), ())
        q = '我今天拿到了车票。'
        a = plan_review(q, dict(turns=[]))
        b = plan_review(q, dict(turns=[], memory=[dict(content='我拿到了另一张票。')]))
        self.assertNotEqual(a.sources.revision, b.sources.revision)
        self.assertIsNone(b.sources.bind('你拿到了另一张票'))
        self.assertNotIn('车票', str(a.guidance()))

    @unittest.skipUnless(sys.platform == 'darwin', 'macOS lexical tagging')
    def test_cross_turn_reaction_survives_without_adopting_the_image_as_fact(self):
        q = '我今天在医院听到这话可能就不哭了。'
        prior = '冰箱在等你开门。'
        opening = '那句话从冰箱挪到医院，分量就完全不一样了，我听着心里发沉。'
        question = '你在病房里的时候也这么想吗？'
        def answer(previous, tail):
            ar = dict(turns=[dict(entries=[dict(role='user', text='继续。'),
                                           dict(role='assistant', text=previous)])])
            return plan_review(q, ar).apply(json.dumps(dict(voice=opening, continuation=tail)))
        self.assertEqual(answer(prior, question), '我听着心里发沉。')
        for invalid in ('如果这是真的。', '我收回。', '才怪。'):
            self.assertNotIn('心里发沉', answer(prior, invalid))
        self.assertNotIn('心里发沉', answer('嗯。', question))
