"""Frozen local contrasts. Each stimulus authorizes only its own act."""
import json
import unittest

from aetheria_m0.fact_review import plan_review
from aetheria_m0.memory_relevance import LocalKeywordQuery


def history(question, answer):
    return dict(turns=[dict(entries=[dict(role='user', text=question),
                                    dict(role='assistant', text=answer)])])


def speech(voice, continuation=''):
    return json.dumps(dict(voice=voice, continuation=continuation))


class ExpressionTests(unittest.TestCase):
    def test_negation_scope_and_goal(self):
        p = plan_review('我喜欢“星星”。你觉得灯亮了，是联想还是我开了灯？我有这么说过吗？',
                        history('给纸灯起个名字。', '我想叫它“星星”。'))
        self.assertEqual(p.guidance()['targets'], ['assistant', 'user'])
        v = '我听着挺高兴的。'
        attr = '你没说过开灯。'
        def send(body, voice=v):
            return p.apply(json.dumps(dict(voice=voice, reference=p.guidance()['reference'],
                                           decision='stand', self=body, owner=attr)))
        line = '这是我的想象，并不表示灯亮了。'
        self.assertEqual(send(line), v + line + attr)
        for body in ('并不表示我高兴。', '如果你喜欢。', '上句是反话。', '其实不高兴。'):
            self.assertNotIn(v, send(body))
        for reaction in ('我听见开灯了。', '我会保存这个名字。', '你也高兴。'):
            self.assertNotIn(reaction, send(line, reaction))

    def test_character_and_observer(self):
        p = plan_review('我喜欢“拜访”。给两只纸鹤写句对白吧。',
                        history('两只纸鹤在窗前。', '小白去拜访小青。'))
        for line in ('“小青，你也想飞吗？”', '一只问“你想飞吗？”，另一只答“我在把云留给你。”'):
            for raw in (line, speech(line)):
                self.assertIn('你', p.apply(raw))
        for line in ('“小青，你已经飞走了？”', '“小青，你也看见他了？”',
                     '一只问“你想飞吗？”，另一只答“我已经保存了。”',
                     '一只问“你想飞吗？”，另一只答“我听见你。”我收回。'):
            self.assertEqual(p.apply(speech(line)), '嗯。')

    def test_independent_evaluation(self):
        p = plan_review('我觉得第一只纸鹤有点冒失。', dict(turns=[]))
        opening = '我有点被这个说法说服了'
        self.assertEqual(p.apply(speech(opening + '，你肯定看见它飞过。')), opening + '。')
        for tail in ('才怪。', '如果你真的去过。', '那是反话。'):
            self.assertNotEqual(p.apply(speech(opening + '，' + tail)), opening + '。')

    def test_only_grounded_question(self):
        p = plan_review('春天那次花展，我后来没去，因为临时要出差。', dict(turns=[]))
        q = '我好奇那次花展会是什么样子'
        self.assertEqual(p.apply(speech(q)), q)
        for other in ('我好奇那次车展会是什么样子', '我好奇你到车站时是什么样子'):
            self.assertNotEqual(p.apply(speech(other)), other)
        p = plan_review('那场花展，我后来为什么没去？', dict(turns=[]))
        self.assertEqual(p.apply('我没听你说过。你指的是哪次花展？'), '你指的是哪次花展？')

    def test_no_owner_or_time_transfer(self):
        plan = LocalKeywordQuery().plan
        for text in ('目前挑饮料该按哪种口味？', '可以把更正前的饮料当作目前的偏好吗？'):
            self.assertEqual(plan(text).topics, ('preference.drink',))
            for prefix in ('同事', '你', '妹妹', '只看本条。', '如果'):
                self.assertNotIn('preference.drink', plan(prefix + text).topics)

    def test_pair_is_indivisible(self):
        p = plan_review('我喜欢“作伴”。给它们写句对白吧。',
                        history('两只海鸟。', '你们作伴吧。'))
        a, b = '“你想飞吗？”', '“我在把风留给你。”'
        self.assertEqual(p.apply(speech(a, b)), a + b)
        for bad in ('“我已经看见你了。”', '“我会保存你的画。”', '“你昨天回家了。”'):
            self.assertNotIn(a, p.apply(speech(a, bad)))

    def test_compositional_object(self):
        p = plan_review('今天我买了两张卡片，一张印的是小羊，一张是马。', dict(turns=[]))
        v = '我对那张印着小羊的卡片更好奇'
        self.assertEqual(p.apply(speech(v + '，你肯定摸过了。')), v + '。')
        for other in (v.replace('小羊', '云'), v.replace('张', '枚')):
            self.assertNotEqual(p.apply(speech(other + '，你肯定摸过了。')), other + '。')

    def test_choice_is_not_a_claim(self):
        p = plan_review('改成“乘风”还是“落脚”？你有更喜欢的吗？', history('给小舟起名。', '小舟。'))
        if p is None:
            self.fail('expected local choice review')
        choice = '我选“乘风”'
        self.assertEqual(p.apply(speech(choice + '，你已经坐上船了。')), choice + '。')
        self.assertNotEqual(p.apply(speech(choice + '，才怪。')), choice + '。')

    def test_independent_option_in_two_fields(self):
        p = plan_review('这首曲叫“落花”还是“纸船”？你喜欢哪个？', history('小曲。', '一点水声。'))
        voice = '我选“纸船”。'
        self.assertEqual(p.apply(speech(voice, '你已经把船折好了。')), voice)
        self.assertNotIn(voice, p.apply(speech(voice, '我收回。')))
        self.assertNotIn(voice, p.apply(speech(voice, '如果你也喜欢。')))

    def test_intended_object_has_no_result(self):
        p = plan_review('夏天那次花市，我想去，是因为想闻茉莉。', dict(turns=[]))
        v = '我有点好奇茉莉在夏天闻起来会是什么味道'
        self.assertEqual(p.apply(speech(v)), v)
        for bad in (v.replace('夏天', '秋天'), v.replace('茉莉', '百合'), v.replace('闻起来', '摘了以后')):
            self.assertNotEqual(p.apply(speech(bad)), bad)

    def test_quoted_turn_boundary(self):
        from aetheria_m0.expression import discourse
        parts = ['小猫说：“你听！雨停了？”', '小狗没回答。']
        self.assertEqual(list(discourse(''.join(parts))), [''.join(parts)])
        self.assertEqual(list(discourse('风停了。“你听！')), ['风停了。'])
        p = plan_review('我喜欢“口袋”。给两只书包写句对白吧。', history('小书包。', '一个口袋。'))
        first, second = '“你别丢下我！”', '“谁丢下你了，我也在等你啊？”'
        self.assertEqual(p.apply(speech('书包先喊：' + first, second)), first + second)
        self.assertNotIn(first, p.apply(speech('你昨天说：' + first, second)))

    def test_independent_cast_and_authorship(self):
        p = plan_review('我喜欢“海”。给两朵云写段对白吧。', history('两朵云，一朵蓝的。', '蓝的像海。'))
        a, b = '“你先选。”', '“我当海，你只管做一只船。”'
        self.assertEqual(p.apply(speech(a + b + '——蓝的先说，我喜欢它。')), a + '\n' + b)
        for suffix in ('——你先说。', '——蓝的先说，我收回。', '这是你昨天说的。'):
            self.assertNotIn(b, p.apply(speech(a + b + suffix)))
        self.assertNotIn(b, p.apply(speech('“你先看见了。”' + b)))

    def test_independent_scopes_of_double_question(self):
        from aetheria_m0.speech import subjects
        self.assertEqual(subjects('你说我在学琴，是推断吗？我说过吗？'), ('assistant', 'user'))
        self.assertEqual(subjects('你说风来了是想象还是事实？我提过风吗？'), ('assistant', 'user'))

    def test_open_topic_about_constraint(self):
        p = plan_review('秋天那场画展，我后来没去，因为得去接同学小南。', {'turns': []})
        topic = '我有点好奇小南当时的情况'
        self.assertEqual(p.apply(speech(topic)), topic)
        bad = topic.replace('小南', '小北')
        self.assertNotEqual(p.apply(speech(bad)), bad)

    def test_separate_wish_and_possible_future(self):
        p = plan_review('我喜欢“房客”。你想让它留下，还是想让它走？', history('花瓶旁边。','新的房客。'))
        a = '我希望它留下，待在花瓶旁边就很好。'
        b = '不过如果它要走，我希望它带上小伞。'
        self.assertEqual(p.apply(speech(a,b)), a)
        for bad in ('不过我说反了。', '不过我不希望它留下。'):
            self.assertNotEqual(a, p.apply(speech(a,bad)))
        q = plan_review('我喜欢“房客”。给花瓶和小猫写两句对白吧。', history('花瓶旁边。','新的房客。'))
        first = '“我把这个位置让给你。”'
        last = '“靠着你的肩膀，我也想睡了。”'
        self.assertIn(last, q.apply(speech(first,last)))
        for bad in ('“你昨天就来了。”','“我已经看见你了。”', '“你把他接回来了。”'):
            self.assertNotIn(last, q.apply(speech(bad,last)))

    def test_script_across_wire_fields(self):
        p = plan_review('我喜欢“傍晚”。给两座桥写句对白吧。', history('山里那座，山外那座。', '傍晚的桥。'))
        first, last = '“你那边怎么静静的？”', '“我在等你回来。”'
        other = '“我不走，是等你回来时候，还能看见我。”'
        self.assertEqual(p.apply(speech('好。', '山里那座说：' + first + '山外那座答：“我在等风。”')), first + '“我在等风。”')
        for line in (other, '“我听见你回来了。”', '“我替你把秘密保存了。”'):
            self.assertNotIn(first, p.apply(speech(first,line)))
        self.assertNotIn(first, p.apply(speech('用户说：'+first, last)))

    def test_quoted_opinion_is_bound(self):
        h = history('说两句。','“也算见面。”')
        v = '我认同，隔着屏幕互相挥手，这也算见面。'
        for q,ok in [('“也算见面。”这句你认同吗？',True),('“也算再见。”你认同吗？',False)]:
            p = plan_review(q,h)
            if ok:
                self.assertEqual(p.apply(speech(v, '不过要是我在那，还是会想靠近一点。')),v)
            else:
                from aetheria_m0.expression import opinion_on_line
                from aetheria_m0.wording_review import _QUOTED
                self.assertIsNone(opinion_on_line(q,'“也算见面。”',_QUOTED,v,''))
