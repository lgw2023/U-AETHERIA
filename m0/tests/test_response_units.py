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

    def test_decouple_textual_object_from_scope_of_its_words(self):
        text = '今天我在最后一班车上发了会儿呆。我想回去，但我怕又扑空。'
        p = plan_review(text, dict(turns=[]))
        target = '我想回去，但我怕又扑空。'
        v = '读到“' + target + '”，我心里也有点难受。'
        self.assertEqual(p.apply(speech(v, '你一定去了很多次。')), v)
        for bad in ('我想回去', '我又扑空了', '我想回去，但我又扑空。'):
            self.assertNotIn(bad, p.apply(speech(v.replace(target, bad))))
        for tail in ('要是你也这么想。','才怪。','我收回。', '但是这是反话。'):
            self.assertNotIn(v, p.apply(speech(v, tail)))

    def test_no_implicit_ownership_of_a_preceding_voice(self):
        ar = history('别管我，我来试试。', '我有点担心。')
        p = plan_review('今天我接受了这个工作。我有点担心。', ar)
        v = '听你说起这些，我心里忽然亮了一下，接下来的事我都猜到了。'
        self.assertEqual(p.apply(speech(v)), '我心里忽然亮了一下。')
        for lead in ('别人说', '我以前说过', '如果你再提起', '你回来了才会', '妈妈觉得', '我猜他知道'):
            self.assertNotIn('我心里忽然亮了一下', p.apply(speech(v.replace('听你说起这些', lead))))

    def test_named_object_cannot_grant_witness_or_prediction(self):
        p = plan_review('我反对，我想改成“回音”。你要投哪一个？',
                        history('店起个什么名？', '那就叫「回声」。'))
        for subject in ('我证明你叫', '我亲眼见过', '我听他讲过', '我永远记住'):
            self.assertEqual(p.apply('{"voice":"' + subject + '「回声」。"}'), '嗯。')

    def test_echo_cannot_reassign_an_actor_or_drop_a_condition(self):
        p = plan_review('“慢一点”，我听了有点难过。今天我送走了家里最后一盆花。',
                        history('叫啥', '叫“慢一点”。'))
        reaction = '我读着心里也颤了一下。'
        for lead in ('他跟你说', '假如你说', '你才告诉我', '你说如果', '他以前说给你的', '只要你说', '我根本没听你说'):
            self.assertNotEqual(p.apply(speech(lead + '，' + reaction)), reaction)

    def test_one_sentence_can_be_the_object_of_a_figurative_reading(self):
        statement = '我上次还在问她怎么写，她今天来问我了。'
        p = plan_review('今天我收到一张明信片。' + statement, dict(turns=[]))
        voice = '“' + statement + '”读起来，像两个人隔着一张桌子换了座位。'
        for tail in ('她一直很羡慕你。', '你一定觉得自己很了不起。'):
            self.assertEqual(p.apply(speech(voice, tail)), voice)
        for changed in ('她今天来问我了。', statement.replace('写','画')):
            self.assertNotIn(changed, p.apply(speech(voice.replace(statement, changed))))
        for raw in ('所以你一直在教她。', '我亲眼看见了你们。', '说明你已经辞职了。'):
            self.assertNotIn(raw, p.apply(speech('“' + statement + '”' + raw)))

    def test_independent_acts_inside_an_elaboration(self):
        ar = history('画什么呢？', '给门口画个月亮吧。')
        p = plan_review('我有点害怕。我第一次一个人过节。', ar)
        line = '我很在意“我第一次一个人过节”。'
        for lead in ('你一定哭了。', '你肯定不开心。'):
            self.assertEqual(p.apply(speech(lead, line + '你一定每天都不开心。')), line)
            self.assertNotIn(line, p.apply(speech(lead, line + '我是说反话。')))

    def test_supported_opening_cannot_authorize_another_speaker(self):
        p = plan_review('“我想回家”，我今天突然有点难受。', history('写一行台词。', '我想回家。'))
        v = '我有点在意“我想回家”。'
        for t in ('你其实想留在这里。', '“我想回家”是她亲口告诉我的。', '她其实最想躲开我。'):
            self.assertEqual(p.apply(speech(v, t)), v)

    def test_position_of_the_experience_is_not_its_dependency(self):
        p = plan_review('我今天在花房里写了一句“终于轮到我了”。', dict(turns=[]))
        effect = '我心里忽然一紧'
        assertion = '你一定等了很久'
        for line in (effect + '——' + assertion, effect + '，' + assertion,
                     '听你说“终于轮到我了”，' + effect + '，' + assertion,
                     '读到“终于轮到我了”——' + effect + '——' + assertion):
            self.assertIn(effect, p.apply(speech(line + '。')), line)
            self.assertNotIn(assertion, p.apply(speech(line + '。')))
        for lead in ('她说', '听他说', '你说如果', '要是听到', '我没说', '有人写道'):
            self.assertNotEqual(p.apply(speech(lead+'“终于轮到我了”，'+effect+'。')), effect+'。')
        for tail in ('除非我弄错了。', '才怪。','这可是假设。', '假如我相信的话。'):
            self.assertNotEqual(p.apply(speech(effect+'——'+tail)), effect+'。')

    def test_mention_does_not_lift_a_clause_out_of_a_condition(self):
        v = '听你说“打算下周回来”，我心里动了一下。'
        for source in ('我没说打算下周回来。', '要是打算下周回来就好了。', '同学说他打算下周回来。'):
            p = plan_review('我今天有点累。' + source, dict(turns=[]))
            if p:
                self.assertNotEqual(p.apply(speech(v)), '我心里动了一下。')

    def test_experiencer_is_not_the_beneficiary_or_a_reporter(self):
        p = plan_review('今天我终于拿到了证书。我没敢给家里看。', dict(turns=[]))
        for predicate in ('有点替你难受', '心里发酸', '替你急得慌', '心里也有点发紧'):
            line = '我读着' + predicate + '。'
            self.assertEqual(p.apply(speech(line, '他们肯定早就知道了。')), line)
        for body in ('你替我难受', '我听着你心里发酸', '我替你收下了', '我读着心里发紧才怪',
                     '我听着你说他急得慌', '我听着有点替你害怕她回来'):
            self.assertNotIn(body, p.apply(speech(body+'。', '你一定哭了。')))

    def test_quoted_source_is_bound_inside_the_predicate(self):
        p = plan_review('我今天到家了。我终于找到了。', dict(turns=[]))
        for stem in ('我读到', '我听你说', '我听到你说'):
            line = stem+'“我终于找到了”也跟着松了口气。'
            self.assertEqual(p.apply(speech(line, '你一定已经找到她了。')),line)
        from aetheria_m0.response_units import reaction_unit
        for v in ('我读着心里发短信。', '我听他讲“我终于找到了”松了口气。','我听见“我终于找到了”很高兴。',
                  '我读到“我终于找到了”就知道你喜欢她。'):
            self.assertIsNone(reaction_unit(v))
        self.assertNotIn('终于找到你',p.apply(speech('我读到“终于找到你”有点难过。')))
