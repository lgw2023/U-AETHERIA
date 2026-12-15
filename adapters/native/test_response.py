from unittest import TestCase
from .response import choose, Response, PROFILES


class Meaning(TestCase):
    def test_safety(self):
        for s in ('真好，但是我不接受。','“太好了！”他说。','你说了「真好」。','太好了？','真好，我很难过。',
                  '真好，遗憾的是没赶上。','好呀，可是我拒绝。','我不想再试了。','真好？好在哪里？','太好了，你失业了。','真好，才怪。',
                  '可能吧。','已经收到。','真好，后来他去世了。','做得好？','……','真好，我无法同意。'):
            self.assertEqual(choose(s)[0], 'Neutral', s)

    def test_poses(self):
        seen = set()
        for key, text in zip(PROFILES, ('下午两点出发。','我陪你慢慢来。','做得好！','你喜欢什么呢？')):
            plan = Response('job', text)
            self.assertEqual(plan.kind, key)
            for i in range(24):
                plan.update(.03, 0, 0)
                v = dict(face=[0]*5, blink=0, breath=.4)
                plan.apply(v)
                self.assertNotIn('mouth', v)
            seen.add((v['tilt'], v['nod'], v['face'][4]))
            for i in range(100):
                plan.update(.03, .03*i, .68)
                v.update(mouth=[.68,0])
                plan.apply(v)
                self.assertEqual(v['mouth'][0], .68)
        self.assertEqual(len(seen), 4)


class DialogueVariation(TestCase):
    def test_scope(self):
        from .response import Recent
        for experiment in (False, True):
            history = Recent()
            outcomes = []
            for i in range(20):
                plan = Response('x', '做得好，终于完成了。', history, experiment)
                outcomes.append(plan.variant)
                self.assertLessEqual(len(history.records), 6)
            self.assertGreaterEqual(len(set(outcomes)), 3)
            self.assertEqual('offer' in outcomes, experiment)
            self.assertLessEqual(outcomes.count('offer'), 3)

    def test_tail_and_text(self):
        for suffix in ['但是我不同意。','可是后来失败了。','“才怪”。','难道真是这样？']:
            self.assertEqual(choose('太好了！'+'云。'*80+suffix)[0], 'Neutral')
        for text, kind in [('先歇一下。','GentleConcern'),('安心了。','SoftDelight'),('首先确定颜色。','Focused')]:
            plan = Response(None, text)
            self.assertEqual(plan.kind, kind)
            for _ in range(50):
                v = dict(face=[0]*5, blink=0, breath=.4)
                plan.update(.03,0,0)
                plan.apply(v)
                self.assertNotIn('mouth', v)

class WholeReply(TestCase):
    def test_context(self):
        for text, kind in [
            ("恭喜，白忙了一场。", "Neutral"),
            ("好呀，前面的一切都作废了。", "Neutral"),
            ("累了就先歇一会儿吧。", "GentleConcern"),
            ("真好，刚才保存的画全清空了。", "Neutral"),
            ("太好了，计划取消了。", "Neutral"),
            ("真好，加班取消了。", "SoftDelight"),
            ("太好了，这次没有出错。", "SoftDelight"),
            ("太好了，比赛结束了，我们赢了！", "Pleased"),
            ("他说“累了就歇会儿”。", "Neutral"),
            ("累了就先歇，但这不是安慰。", "Neutral"),
        ]:
            self.assertEqual(choose(text)[0], kind, text)

    def test_statement_interest_and_preference(self):
        for text, expected in [
            ("我想听听后面的故事。", "Curious"),
            ("我很好奇那幅画的颜色。", "Curious"),
            ("我喜欢傍晚的风。", "Warm"),
            ("我喜欢的颜色变了。", "Neutral"),
            ("你说我喜欢猫。", "Neutral"),
            ("我喜欢晴天，后来下起雨了。", "Neutral"),
            ("我不想听听这个故事。", "Neutral"),
            ("我喜欢这座桥吗？", "Curious"),
            ("我喜欢失败的滋味。", "Neutral"),
        ]:
            self.assertEqual(choose(text)[0], expected, text)
