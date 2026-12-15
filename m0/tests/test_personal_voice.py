"""The eliciting utterance and the subject of an emotion are distinct."""
import json
import unittest

from aetheria_m0.fact_review import plan_review


def duet(q='我喜欢“潮声”。你说潮声，是在想象吗？我有说过听见了吗？'):
    turns = [dict(entries=[dict(role='user', text='给贝壳取名吧。'),
                           dict(role='assistant', text='我想叫它「潮声」。')])]
    p = plan_review(q, dict(turns=turns))
    def answer(voice):
        return p.apply(json.dumps(dict(reference=p.guidance().get('reference','invalid'), voice=voice,
                                       decision='stand', owner='你没有明说过。', self='那只是想象。')))
    return answer


class PersonalVoiceTests(unittest.TestCase):
    def test_experiencer_and_stimulus(self):
        answer = duet()
        core = answer('')
        self.assertIn('想象', core)
        for v in ('我听着很开心。', '我心里暖了一下。', '听你说喜欢，我有点激动。',
                  '我听到你说喜欢，心里亮了一下。', '被夸得挺开心。', '我有些失落。'):
            self.assertEqual(answer(v), v + core, v)
        for v in ('我听到潮声了。', '我听见你笑了。', '听你说喜欢，妈妈很开心。',
                  '你很高兴。', '我以前也很开心。', '真高兴才怪。', '如果我开心。',
                  '我听着很开心。我听见潮声了。', '我记住了。', '我很开心，因为你来了。'):
            self.assertEqual(answer(v), core, v)

    def test_reported_or_qualified_praise_is_not_mine(self):
        v = '听你说喜欢，我心里暖了一下。'
        for head in ('他说喜欢“潮声”。', '我不喜欢“潮声”。', '假如我喜欢“潮声”。',
                     '我喜欢“潮声”才怪。', '我喜欢“落日”。', '我喜欢“潮声”。我收回。'):
            answer = duet(head + '你说潮声，是在想象吗？我有说过听见了吗？')
            self.assertNotIn(v, answer(v), head)

    def test_daily_act_can_survive_without_the_claim(self):
        p = plan_review('今天我去过山脚了。', dict(turns=[]))
        self.assertEqual(p.guidance()['mode'], 'share')
        for v in ('我有点好奇。', '我听着挺高兴的。', '我心里松了一口气。'):
            for tail in ('', '你肯定累了。', '我已经记住了。', '我看见你上山了。'):
                record = json.dumps(dict(voice=v, continuation=tail))
                result = p.project(record)
                self.assertEqual(result.text, v)
                self.assertEqual(result.intact, not tail)
                self.assertEqual(result.shortened, bool(tail))
            for tail in ('才怪。', '如果你去了的话。', '刚才说反了。'):
                self.assertNotIn(v, p.apply(json.dumps(dict(voice=v, continuation=tail))))
            self.assertEqual(p.apply(v + '你肯定累了。'), v)
        for bad in ('{"voice":"我好奇。"}', '{"voice":"好。","continuation":"","voice":"坏。"}',
                    'voice:嗯。', '{"voice":"continuation:好。","continuation":""}'):
            self.assertEqual(p.apply(bad), '嗯。')

    def test_current_mention_is_not_a_historical_cause(self):
        p = plan_review('今天我去过山脚了。', dict(turns=[]))
        self.assertEqual(p.apply('我听着有点兴奋，昨天你肯定也去过。'), '我听着有点兴奋。')
        for line in ('我听着挺高兴，才怪。', '我听着挺高兴，如果你真去过。'):
            self.assertNotEqual(p.apply(line), '我听着挺高兴。')
