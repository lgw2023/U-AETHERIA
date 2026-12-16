"""Scope changes with the act, not the envelope or the choice of nouns."""
import json
import unittest

from aetheria_m0.fact_review import plan_review
from m0.tests.test_expression_scope import history, speech


class SceneTests(unittest.TestCase):
    scene = history('有两枚旧邮票，一枚有云，一枚有雪。', '我偏爱“雪”，云也好。')

    def test_cast(self):
        a, b = '“我怕离你太远。”', '“那我飞低一点，好让你够得着。”'
        for q in ('我喜欢“雪”。让两枚邮票聊两句吧。', '我喜欢“雪”和“云”。给它们写段对白吧。'):
            p = plan_review(q, self.scene)
            self.assertTrue(p.guidance().get('dialogue'))
            for draft in (a+b, speech(a+b), speech(a,b), speech('云说：'+a, '雪答：'+b)):
                self.assertEqual(p.apply(draft), a+b)
            self.assertEqual(p.apply(speech('云问：'+a, '雪答：'+b+'云说：“就这么定吧！”')), a+b+'“就这么定吧！”')
            for bad in ('“你昨天去了公园。”', '“我已经听见你了。”', '“我记住了。”',
                        '“你把信取回来了。”', '“我看见你回来了。”', '“你刚才说过。”'):
                self.assertNotIn(a, p.apply(speech(a, bad)))
            for role in ('你说：', '用户说：', '老王说：', '假如云说：'):
                self.assertNotIn(a, p.apply(speech(role+a,'雪说：'+b)))
            for suffix in ('这是你说的。', '我收回。', '“', '你昨天说过。'):
                self.assertNotIn(a, p.apply(speech(a,b+suffix)))

    def test_invitation_is_outer(self):
        for text in ('我喜欢“让邮票聊两句”。', '我喜欢“雪”。他让它们聊两句。',
                     '我喜欢“雪”。让它们聊两句是你说的吗？', '我喜欢“雪”。别让它们聊两句。'):
            p = plan_review(text, self.scene)
            self.assertFalse(p and p.guidance().get('dialogue'))

    def test_stimulus(self):
        from m0.tests.test_personal_voice import duet
        for voice in ('我很高兴你喜欢这个说法。', '我也挺喜欢这个说法。'):
            self.assertTrue(duet()(voice).startswith(voice))
            self.assertFalse(duet()(voice, '我收回。').startswith(voice))
            self.assertFalse(duet('同学喜欢“潮声”。你说潮声，是在想象吗？我有说过听见了吗？')(voice).startswith(voice))
            for other in ('他', '你'):
                changed = voice.replace('我',other)
                self.assertFalse(duet()(changed).startswith(changed))

    def test_consequent_is_not_a_condition_on_curiosity(self):
        p = plan_review('今天我买了个小风筝。', dict(turns=[]))
        voice = '我好奇它会是什么样子。'
        for tail in ('如果它能飞，我想看看。','要是天气好，我想试一试。'):
            self.assertEqual(p.apply(speech(voice,tail)),voice)
        for tail in ('如果你也好奇，我才好奇。','要是它能飞，我收回刚才的话。','如果它能飞。'):
            self.assertNotIn(voice,p.apply(speech(voice,tail)))

    def test_clarification_keeps_only_the_question(self):
        p = plan_review('后来怎么没去？', dict(turns=[]))
        question = '你指的是哪一次？'
        self.assertEqual(p.apply('我想问一下，'+question+'你没说过。'),question)
        self.assertNotEqual(p.apply('如果你有空，'+question),question)
        self.assertNotIn('春天',p.apply('你指的是春天那一次？'))

    def test_implicit_basis_needs_a_visible_anchor(self):
        for word, roles in [('雪', ['assistant', 'user']), ('晴天',['user'])]:
            p = plan_review(f'我喜欢“{word}”。你是猜的还是推断的？我说过吗？',self.scene)
            self.assertEqual(p.guidance()['targets'], roles)

    def test_direct_stimulus_in_a_daily_update(self):
        v = '听到你也挑蓝的，我很开心。'
        for first, valid in [('我也挑蓝的',True), ('她也挑蓝的',False), ('我没挑蓝的',False),
                             ('我也挑蓝的杯子',False), ('朋友说我也挑蓝的',False)]:
            p = plan_review('今天我去了商场。'+first+'。', dict(turns=[]))
            self.assertEqual(p.apply(speech(v,'你肯定已经回家了。'))==v,valid)

    def test_teller_and_addressee_do_not_share_a_past(self):
        a, b = '“她拿起我，我差点飞了。”', '“我也想知道飞起来是什么感觉。”'
        q = '我喜欢“雪”。让两枚邮票聊两句吧。'
        p = plan_review(q, self.scene)
        self.assertEqual(p.apply(speech(a,b)), a+b)
        for line in ('“她拿起你，你差点飞了。”', '“我看见她了。”', '“我会记住她。”'):
            self.assertNotIn(b, p.apply(speech(line,b)))
        real = plan_review(q, history('她挑了邮票。','雪很美。'))
        self.assertNotIn(b, real.apply(speech(a,b)))

    def test_member_and_direction(self):
        p = plan_review('今天我带回了两件衬衫，一件领口绣着朵花，一件袖口绣着鸟。', dict(turns=[]))
        voice = '我想看看那件绣花的衬衫'
        extra = '，上面一定有蝴蝶。'
        self.assertEqual(p.apply(speech(voice+extra)),voice+'。')
        for bad in (voice.replace('件', '条'),voice.replace('花', '草'),voice.replace('绣花', '领口绣鸟')):
            self.assertNotEqual(p.apply(speech(bad+extra)),bad+'。')
        self.assertNotEqual(p.apply(speech(voice+extra, '其实是反话。')),voice+'。')
        p = plan_review('我喜欢“雪”。给两枚邮票写对白吧。',self.scene)
        a,b = '“我把云吹到你的窗前。”','“我等你。”'
        self.assertEqual(p.apply(speech(a,b)),a+b)
        self.assertNotIn(b,p.apply(speech('“你把云吹走了。”',b)))

    def test_preserve_object_without_second_premise(self):
        p = plan_review('春天那场展览，我想去，是因为想找一本旧图册。',dict(turns=[]))
        first = '我有点好奇那本旧图册是什么样子'
        self.assertEqual(p.apply(speech(first+'，还有它为什么值得你跑一趟。')),first+'。')
        p = plan_review('秋天那场书展，我后来没去，因为临时得去接同学。',dict(turns=[]))
        text = '我有点好奇买的票后来怎么处理了，也想知道同学是不是接到了。'
        self.assertNotIn('买的票',p.apply(speech(text)))

    def test_actor_binding_is_local_to_the_clause(self):
        p = plan_review('我喜欢“雪”。让两枚邮票聊两句吧。', self.scene)
        a = '“我被风推着往前走，想把信带到你身边。”'
        b = '“那我把云送给你。”'
        self.assertEqual(p.apply(speech(a,b)),a+b)
        for risk in ('你回家了。','我看见你回家了。','你把信寄走了。','你听到我了。'):
            self.assertNotIn(b,p.apply(speech(a[:-2]+'，'+risk+'”',b)))

    def test_character_time_is_not_a_receipt(self):
        p = plan_review('我喜欢“雪”。让两枚邮票聊两句吧。', self.scene)
        b = '“我也要去。”'
        for line in ('“我等了一天，等到你啦。”', '“我已经靠在你边上了。”','“我被这封信记得太久。”'):
            self.assertIn(b,p.apply(speech(line,b)))
        for line in ('“你已经走了。”','“你一直在家。”','“我记得你。”','“你昨天来过。”'):
            self.assertNotIn(b,p.apply(speech(line,b)))

    def test_active_and_passive(self):
        p = plan_review('我喜欢“雪”。让两枚邮票聊两句吧。', self.scene)
        first = '“我都快被你吹跑了。”'
        second = '“你抓住我呀。”'
        self.assertEqual(p.apply(speech(first,second)),first+second)
        self.assertNotIn(second,p.apply(speech('“你把他推倒了。”',second)))
        q = plan_review('我喜欢“雪”。你是在打趣还是觉得我见过雪？我提过这事吗？',self.scene)
        self.assertEqual(q.guidance()['targets'],['assistant','user'])

    def test_cross_question_negation_does_not_retract_praise(self):
        q = '我喜欢“雪”。你是在打趣还是觉得我不喜欢云？我有说过不喜欢云吗？'
        p = plan_review(q,self.scene)
        self.assertEqual(p.guidance()['targets'],['assistant','user'])
        from aetheria_m0.meaning import praise_object
        self.assertFalse(praise_object('我喜欢“雪”。其实我不喜欢。','雪'))
        self.assertEqual(praise_object(q,'雪'),'雪')

    def test_dramatic_perception_does_not_authorize_testimony(self):
        p = plan_review('我喜欢“雪”。让两枚邮票聊两句吧。', self.scene)
        a, b = '“我听见远处的钟声了。”','“我也是。”'
        self.assertEqual(p.apply(speech(a,b)), a+b)
        for bad in ('“我听见你了。”','“我亲眼看见了那座钟。”','“我听见她在哭。”'):
            self.assertNotIn(b,p.apply(speech(bad,b)))

    def test_reminiscence_stays_in_its_world(self):
        p = plan_review('我喜欢“雪”。让两枚邮票聊两句吧。', self.scene)
        a, b = '“我还记得那一片蓝天。”', '“我也想飞。”'
        self.assertEqual(p.apply(speech(a,b)),a+b)
        for line in ('“我还记得你。”', '“我已经替你保存了。”', '“你昨天过来了。”'):
            self.assertNotIn(b,p.apply(speech(line,b)))

    def test_textual_reaction_keeps_modality_and_topic(self):
        v = '听你说好像明白了，我有点开心。'
        for phrase,good in [('你说的比喻我好像明白了。', True), ('我好像明白了。',True),
                            ('听说我好像明白了。',False), ('我好像明白了才怪。',False),
                            ('我好像明白了一点。',False), ('我没明白。',False)]:
            p = plan_review('今天我下班了。' + phrase, dict(turns=[]))
            msg = speech(v, '你肯定也很开心。')
            self.assertEqual(p.apply(msg) == v,good)
            self.assertNotEqual(p.apply(msg.replace('好像','')),v.replace('好像',''))

    def test_bound_inner_names(self):
        p = plan_review('我喜欢“雪”。让两枚邮票聊两句吧。',self.scene)
        a, b = '“我叫‘雪’。”', '“我等你把我带走。”'
        self.assertEqual(p.apply(speech(a,b)),a+b)
        self.assertNotIn(b,p.apply(speech(a.replace('雪','你昨天说过'),b)))
