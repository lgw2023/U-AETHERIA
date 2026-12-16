"""Grounding is checked independently from the worker's account of its reply."""
import json
import unittest

from aetheria_m0.fact_review import plan_review


def record(basis, voice, continuation=''):
    return json.dumps(dict(basis=basis, voice=voice, continuation=continuation),
                      ensure_ascii=False)


class AuthoredBasis(unittest.TestCase):
    def test_only_authored_speech_counts_for_receipts(self):
        source = '我今天路过那座桥了。'
        p = plan_review(source, dict(turns=[]))
        first = '我有点高兴。'
        result = p.project(record(source, first))
        self.assertEqual(result.text, first)
        self.assertEqual(result.spoken, first)
        self.assertTrue(result.intact)
        self.assertNotIn(source, result.text)

    def test_exact_stimulus_is_an_argument_not_a_claim_by_the_companion(self):
        source = '我以前从来没觉得它特别。'
        p = plan_review('今天我收到了最后一张画。' + source, dict(turns=[]))
        voice = '“' + source + '”我倒觉得这很像散场时的灯。'
        tail = '你肯定已经把它挂上了。'
        result = p.project(record(source, voice, tail))
        self.assertEqual(result.text, voice)
        self.assertTrue(result.shortened)
        self.assertEqual(result.spoken, voice + tail)
        for unbound in ('我以前从来没觉得它特别好。', '', '今天我收到了最后一张画。'):
            self.assertNotEqual(p.apply(record(unbound, voice, tail)), voice)
        for rest in ('我收回。', '但是这是反话。', '要是我没猜错。'):
            self.assertNotEqual(p.apply(record(source, voice, rest)), voice)

    def test_grounding_has_no_required_position_in_the_sentence(self):
        q = '我今天到门口才发现东西早就没了。'
        p = plan_review(q, dict(turns=[]))
        tail = '你肯定已经去了很多次。'
        for v in ('我更喜欢“' + q + '”那点迟疑。', '“' + q + '”，我心里像多了个洞。'):
            self.assertEqual(p.apply(record(q, v, tail)), v)
        for v in ('我亲眼看到“' + q + '”。', '我昨天听她说“' + q + '”。',
                  '“' + q + '”你肯定天天在那里等。', '我也想知道“' + q + '”他是不是走了。'):
            self.assertNotIn(v, p.apply(record(q, v, tail)))

    def test_contrastive_core_is_authored_and_globally_scoped(self):
        source = '我今天收起了最后一张贴纸。'
        p = plan_review(source, dict(turns=[]))
        lead = '你一定难过极了。'
        core = '我觉得“' + source + '”像给一整年合上了盖子。'
        def generate(first, focus, end=''):
            return json.dumps(dict(basis=source, core=focus, voice=first + core, continuation=end))
        self.assertEqual(p.apply(generate(lead, core)), core)
        self.assertNotEqual(p.apply(generate(lead, '我很高兴。')), '我很高兴。')
        for first, last in [('要是你点头。',''), ('', '其实不对。'), ('', '我收回。')]:
            self.assertIn(p.apply(generate(first, core, last)), (first + core + last, "嗯。"))
