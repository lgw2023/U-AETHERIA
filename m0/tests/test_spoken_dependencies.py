import json
import sys
import unittest

from aetheria_m0.fact_review import plan_review


class SpokenDependencies(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "system segmentation")
    def test_mention_is_not_endorsement(self):
        p = plan_review('今天我第一次说了这句话。其实我有点难为情。', {})
        feeling = '听到“有点难为情”，我心里也跟着软了一下。'
        for tail in ('你小时候就盼着这件事了。', '她当时怎么安慰你的？'):
            for raw in (feeling + tail, json.dumps(dict(voice=feeling, continuation=tail))):
                self.assertEqual(p.apply(raw), feeling)
        for tail in ('我收回。', '才怪。', '如果这是真的。'):
            self.assertNotIn(feeling, p.apply(feeling + tail))
        other = plan_review('今天我第一次说了这句话。其实我有点高兴。', {})
        self.assertNotIn(feeling, other.apply(feeling + '她当时怎么安慰你的？'))

    @unittest.skipUnless(sys.platform == 'darwin', 'system segmentation')
    def test_result_complement_moves_with_predicate(self):
        a = '你今天寄出了画册，我有点意外。'
        b = '你拿到了两张票，我也挺高兴。'
        for source, expected in [('今天我把画册寄出了。', a+b), ('今天我把画册寄回了。', b),
                                 ('今天我想把画册寄出了。', b), ('昨天我把画册寄出了。', b)]:
            p = plan_review(source + '我拿到了两张票。', {})
            self.assertEqual(p.apply(a+b), expected)

    @unittest.skipUnless(sys.platform == 'darwin', 'system segmentation')
    def test_standing_invitation_has_no_occurrence(self):
        p = plan_review('我们第一次一起去那家茶馆，我只在门外等了一会儿。', {})
        a = '我只能在文字里认识那家茶馆，门外那会儿的事，都得听你讲。'
        self.assertTrue(p.apply(a + '你想说就说。').startswith(a))
        for t in ('你想说就说了。', '你想说就说你去过。', '你从小就爱说。'):
            self.assertNotIn(t, p.apply(a+t))
