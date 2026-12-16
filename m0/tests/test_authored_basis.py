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
            return record(source, first + focus, end)
        self.assertEqual(p.apply(generate(lead, core)), core)
        forged = json.dumps(dict(basis=source, core='我很高兴。', voice=lead, continuation=''))
        self.assertEqual(p.apply(forged), '嗯。')
        for first, last in [('要是你点头。',''), ('', '其实不对。'), ('', '我收回。')]:
            self.assertIn(p.apply(generate(first, core, last)), (first + core + last, "嗯。"))

    def test_return_to_the_same_topic_does_not_revive_the_intervening_claim(self):
        q = '我今天坐上火车去报到了。'
        p = plan_review(q, dict(turns=[]))
        opener = '我有点舍不得。'
        closing = '我觉得“' + q + '”像是新书的第一页。'
        gap = '你一定激动坏了。'
        self.assertEqual(p.apply(record(q, opener, gap + closing)), opener + closing)
        for blocked in ('我收回。', '其实不对。', '如果是真的。'):
            self.assertNotIn(closing, p.apply(record(q, opener, gap + blocked + closing)))
        self.assertNotIn(closing, p.apply(record('', opener, gap + closing)))

    def test_an_experiencer_is_not_a_character_offset(self):
        source = '她说要等到最后，可车已经开了。'
        p = plan_review('我今天去了车站。' + source, dict(turns=[]))
        line = '“' + source + '”——这一句让我停了一下。'
        self.assertEqual(p.apply(record(source, line, '她一定是故意的。')), line)
        # A model cannot point to a subclause in order to change the source.
        self.assertNotEqual(p.apply(record('可车已经开了。', line, '她一定是故意的。')), line)
        for owner in ('你', '他', '她'):
            self.assertNotEqual(p.apply(record(source, line.replace('让我', '让'+owner),
                                                '她一定是故意的。')), line.replace('让我','让'+owner))

    def test_neither_malformed_pointer_nor_protocol_prose_can_be_spoken(self):
        q = '我今天忘带钥匙了。'
        p = plan_review(q, dict(turns=[]))
        for malformed in ('basis: abc, voice: abc', 'basis 是没有钥匙。', '{"basis":"abc"}'):
            self.assertNotIn('basis', p.apply(malformed))

    def test_internal_boundary_cannot_turn_a_question_or_retraction_into_a_reaction(self):
        source = '我以前以为不用再来了。今天我自己回来了。'
        p = plan_review(source, dict(turns=[]))
        start = '“' + source + '”'
        independent = start + '这一句让我有点发愣'
        boundary = '——你一定等了很久。'
        self.assertEqual(p.apply(record(source, independent + boundary)), independent + '。')
        for rest in ('——要是这一切都是真的。', '——才怪。', '——不过我收回。'):
            self.assertNotEqual(p.apply(record(source, independent + rest)), independent + '。')
        curiosity = start + '我有点好奇'
        self.assertNotEqual(p.apply(record(source, curiosity+'——你到底等了多少年？')), curiosity + '。')

    def test_quoted_text_can_ground_a_complete_experience_before_a_separate_guess(self):
        q = '我以前没收过贺卡。今天终于收到了一张。'
        p = plan_review(q, dict(turns=[]))
        actual = '“' + q + '”——听你这么说，我心里也软了一下'
        self.assertEqual(p.apply(record(q, actual + '；你一定是等了很久。')), actual + '。')
        self.assertNotIn('软了一下', p.apply(record(q, actual + '；不过我收回。')))

    def test_internal_literal_requires_a_whole_unqualified_constituent(self):
        source = '我今天走到了楼顶，我才第一次看到海。'
        p = plan_review(source, dict(turns=[]))
        label = '“我才第一次看到海”'
        line = label + '这句让我愣住了。'
        self.assertEqual(p.apply(record(source, line, '你肯定哭了。')), line)
        for changed in ('“第一次看到海”', '“我才第一次看到山”'):
            self.assertNotIn(changed, p.apply(record(source,line.replace(label,changed),'你一定早哭了。')))
