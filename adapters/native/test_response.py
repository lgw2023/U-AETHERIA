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
