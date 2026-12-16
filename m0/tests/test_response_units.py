"""The same public reply must have the same scope across storage paths."""
import unittest

from aetheria_m0.fact_review import plan_review
from m0.tests.test_expression_scope import history, speech


class ResponseUnits(unittest.TestCase):
    def test_current_inner_response_can_outlive_the_interpretation(self):
        ar = history('给这个码头取个名字。', '我想叫它“慢一点”。')
        p = plan_review('“慢一点”，我听了有点难过。今天我送走了家里最后一盆花。', ar)
        voice = '原来这几个字说到了你自己，我读着心里也颤了一下。'
        tail = '你肯定已经跟她告别了。'
        result = p.project(speech(voice, tail))
        self.assertEqual(result.text, '我读着心里也颤了一下。')
        self.assertEqual(result.spoken, voice + tail)
        self.assertTrue(result.shortened)

    def test_words_not_events(self):
        ar = history('你觉得这段音乐听起来怎么样？', '我觉得像是给影子留了一把伞。')
        q = '“给影子留了一把伞”让我想到家里那间房。昨天我把钥匙交给新房客了。'
        p = plan_review(q, ar)
        for item in ('给影子留了一把伞', '昨天我把钥匙交给新房客了'):
            line = '我有点在意“' + item + '”。'
            self.assertEqual(p.apply(speech(line, '你一定很后悔。')), line)
            self.assertNotIn(item, p.apply(speech(line, '不过我收回。')))
        for item in ('给人留了一把伞', '我把钥匙交给新房客', '新房客很开心'):
            self.assertNotIn(item, p.apply(speech('我有点在意“' + item + '”。')))

    def test_independent_answer_to_an_invited_choice(self):
        p = plan_review('我反对，我想改成“回音”。你要投哪一个？',
                        history('店起个什么名？', '那就叫「回声」。'))
        raw = '{"voice":"我还是投「回声」。"}'
        self.assertEqual(p.project(raw).text, '我还是投「回声」。')
        self.assertTrue(p.project(raw).intact)
        for bad in (raw.replace('回声', '海棠'), raw.replace('我', '他'),
                    raw.replace('。', '。你肯定喜欢。'), raw[:-1] + ',"extra":"甲"}'):
            self.assertEqual(p.apply(bad), '嗯。')

    def test_a_safe_response_can_follow_an_unsupported_assertion(self):
        p = plan_review('那句“少一个也行”，我今天才知道为什么听了会难过。', dict(turns=[]))
        line = '“少一个也行”，我听着心里一紧。'
        self.assertEqual(p.apply(speech('他们肯定故意排挤你。', line)), line)
        for lead in ('要是你这么想。', '除非是真的。', '如果是真的。', '我刚才在开玩笑。'):
            self.assertNotIn(line, p.apply(speech(lead, line)))
        for change in ('你', '妈妈', '我以前', '我听见你'):
            self.assertNotIn(change + '听着心里一紧', p.apply(speech('他们故意的。', line.replace('我', change))))
