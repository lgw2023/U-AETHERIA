import unittest

from aetheria_m0.fact_review import plan_review


def check(text, draft, *history, memory=()):
    archive = {'turns': [{'entries': [{'role': role, 'text': line}]} for role, line in history],
               'memory': [{'type': 'summary', 'content': s} for s in memory]}
    plan = plan_review(text, archive)
    return plan.apply(draft) if plan else draft


class SharingTests(unittest.TestCase):
    def test_no_implicit_earlier_event_or_unreported_action(self):
        q = '后来我又去了那个展馆，这次我进去了。'
        for extra in ('上回没进，这回推门了。', '上一次你只在外面。', '终于鼓起勇气进去了。',
                      '你上回没进去，这回是什么让你改主意的？', '推开门的时候闻到了什么？'):
            with self.subTest(extra=extra):
                self.assertNotEqual(check(q, extra), extra)
        self.assertEqual(check(q, '上次没去。里面怎么样？'), '里面怎么样？')

    def test_direction_and_evidence(self):
        q = '这次我又去了那个展馆。'
        reply = '上次你没进去。'
        source = '上次我没进去。'
        self.assertEqual(check(q, reply, ('user', source)), reply)
        self.assertEqual(check(q, reply, memory=[source]), reply)
        for role, previous in [('assistant', reply), ('user', '上次我进去了。'),
                               ('user', '上次我没进去吗？'), ('user', '上次他没进去。')]:
            with self.subTest(previous=previous):
                self.assertNotEqual(check(q, reply, (role, previous)), reply)
        self.assertNotEqual(check(q, reply, ('user', source), ('user', '说错了，上次我进去了。')), reply)

    def test_mixed_feelings_and_explicit_reason(self):
        q = '今天我把柜子里的旧东西整理完了。'
        for extra in ('你终于松了口气。', '舍不得吧。', '你是不是特别怀念那段日子？',
                      '是因为舍不得才留下的吧？', '看来你还是很在意。', '东西都归了位，肯定挺累的。'):
            self.assertNotEqual(check(q, extra), extra, extra)
        q = '今天整理完了，我挺开心，也有点难过。'
        self.assertEqual(check(q, '开心和难过可以同时在。'), '开心和难过可以同时在。')
        self.assertEqual(check('我因为舍不得才留着的。', '因为舍不得才留着。'), '因为舍不得才留着。')
        self.assertNotEqual(check('我留下了那张纸。', '难怪你舍不得。',
                                  ('user','我没有舍不得。')), '难怪你舍不得。')

    def test_keep_real_curiosity_and_separate_own_reaction(self):
        q = '刚才经过那个院子，我只在外面停了一会儿。'
        for safe in ('后来呢？', '我有点好奇，是什么让你停下来的？', '我喜欢你说的那个名字。',
                     '嗯。', '你看见什么了吗？', '那会儿感觉怎么样？', '我听着也有点开心。'):
            self.assertEqual(check(q, safe), safe)
        for bad in ('你看了看里面。', '里面还是老样子吗？', '你是为了看一眼才停下来的。'):
            self.assertNotEqual(check(q, bad), bad)
        self.assertEqual(check(q, '你一定很失落。后来呢？'), '后来呢？')
        self.assertEqual(check(q, '嗯。你肯定很开心。'), '嗯。')

    def test_stream_budget(self):
        for s in ('程序跑通了。','晚安。','分析一下我刚才的改动。','帮我写一段故事，我今天又去了那个院子。',
                  '如果我又去了那里。', '我还没决定。你觉得呢？','我去倒杯水。'):
            self.assertIsNone(plan_review(s, {}), s)
