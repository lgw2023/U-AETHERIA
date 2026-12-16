import json
import unittest
from aetheria_m0.fact_review import plan_review
from aetheria_m0.turn_sources import coordinates


class CoordinateTests(unittest.TestCase):
    def test_personal_and_quoted_roles(self):
        hints = coordinates('我爸说“我也要去”。我把两张票送给了他。', {'turns': []})
        self.assertTrue(hints)
        self.assertNotIn('爸', str(hints))
        self.assertNotIn('票', str(hints))
        self.assertNotEqual(hints, coordinates('我爸说“我也要去”。他把两张票送给了我。', {}))

    def test_closed_experience_keeps_its_source(self):
        def deliver(source, tail=''):
            p = plan_review(source, {'turns': []})
            self.assertIsNotNone(p)
            return p.apply(json.dumps(dict(voice='听到搬家这事取消了，我心里有点空，院子里那棵树还等你呢。', continuation=tail)))
        current = '今天我刚回来，我把搬家这事取消了。'
        self.assertEqual(deliver(current), '我心里有点空。')
        for subject in ('我没把', '我差点把', '朋友把', '我想把',
                        '他以为我把', '朋友让我把', '爸爸怀疑我把', '大家都误以为我把'):
            self.assertNotIn('心里', deliver(current.replace('我把', subject)))
        # Conditional prompts currently stream. Check the evidence layer separately.
        from aetheria_m0.fact_review import _NEG, _MODAL, _QUERY, _REPAIR
        from aetheria_m0.turn_sources import TurnSources
        conditional = current.replace('我把', '假如我把')
        self.assertIsNone(plan_review(conditional, {}))
        sources = TurnSources.build(conditional, {}, negative=_NEG, conditional=_MODAL, question=_QUERY, repair=_REPAIR)
        self.assertIsNone(sources.focus('听到搬家这事取消了，我心里有点空，院子里那棵树还等你呢。'))
        for tail in ('我收回。', '才怪。', '如果你真的取消了的话。'):
            self.assertNotIn('心里', deliver(current, tail))

    def test_mention_is_not_a_direct_quote(self):
        value = '听你说“以后不用等了”，我心里酸了一下——那间屋子一直空着。'
        def deliver(source):
            return plan_review(source, {'turns': []}).apply(value)
        self.assertEqual('我心里酸了一下。', deliver('我今天去了车站。她跟我说以后不用等了。'))
        for q in ('她让我说以后不用等了。', '她没跟我说以后不用等了。', '她差点跟我说以后不用等了。', '招牌上写着以后不用等了。'):
            self.assertNotIn('心里', deliver('我今天去了车站。' + q))

    def test_present_offer_and_reading_cannot_certify_a_neighbour(self):
        p = plan_review('我今天总算拿到了第一张合照。', {'turns': []})
        for line, expected in [('我听到这儿心里软了一下。', '我心里软了一下。'),
                               ('我想听你讲。', '我想听你讲。')]:
            self.assertEqual(p.apply(line+'你从小就盼着这件事了。'), expected)
            self.assertEqual(p.apply(line+'才怪。'), '嗯。')
        for line in ('我听到他心里软了一下。', '我听到楼下心里软了一下。',
                     '我想听你讲那次逃课的事。', '我想听你说过。', '我想听你讲你爸的葬礼。'):
            self.assertIsNone(p.sources.personal_act(line))
