import json
import unittest

from aetheria_m0.fact_review import plan_review


def review(previous, user='帮画起个名字。', q='你说“晴”，是在取名还是说天晴了？我有提过天气吗？'):
    entries = [dict(role='user', text=user), dict(role='assistant', text=previous)]
    return plan_review(q, dict(turns=[dict(entries=entries)]))


class TestMeaning(unittest.TestCase):
    title = '我想叫它「初晴」。'
    explain = '“晴”是取名的联想，并没有断言天晴了。'
    owner = '你没提过天气。'

    def answer(self, source, explanation, user='帮画起个名字。'):
        return review(source, user).apply(json.dumps(dict(
            source=source, decision='stand', self=explanation, owner=self.owner)))

    def test_title_is_not_a_report(self):
        self.assertEqual(self.answer(self.title, self.explain), self.explain + self.owner)
        for source in ['她叫它「初晴」。', '如果让我选，我不会叫它「初晴」。',
                       '叫它「初晴」吗？', self.title + '外面天晴了。', '我叫它「初晴」，天晴了。', self.title + '我收回这个名字。',
                       self.title + '也可以叫「晚晴」。', '你说天晴了。', '我觉得天晴了。']:
            self.assertNotIn(self.explain, self.answer(source, self.explain), source)
        for extra in ['你等了很久。', '我看见了。', '我已经保存了。', '不过天晴了。']:
            self.assertNotIn(extra, self.answer(self.title, self.explain + extra))
        for wrong in ['“晴”是在断言天晴了。', '“晴”是你的联想。', '“晴”是我亲眼看到的。']:
            self.assertNotIn(wrong, self.answer(self.title, wrong))

    def test_visible_reference_is_not_authority(self):
        p = review(self.title)
        ref = p.guidance()['reference']
        record = json.dumps(dict(reference=ref, decision='stand', self=self.explain, owner=self.owner))
        self.assertEqual(p.apply(record), self.explain + self.owner)
        for changed in [review(self.title, '我说天晴了。'), review('同事叫它「初晴」。'),
                        review(self.title, q='你说“晴”，是在取名吗？我有提过天气吗？')]:
            self.assertNotIn(self.explain, changed.apply(record))
        self.assertNotIn(self.explain, p.apply(record[:-1] + ', "reference":"x"}'))

    def test_optional_scene_and_actual_claim(self):
        p = review('那是咱们的船。', q='我喜欢你说的“咱们”。')
        voice = '我也很开心。'
        tail = '我还想，明早风也许停了，船头那点红安静地等我们走过去。'
        for text in [voice + '\n\n' + tail, json.dumps(dict(voice=voice, continuation=tail))]:
            self.assertTrue(p.project(text).intact)
        for extra in ['你肯定失望了。', '我替你保存了。', '我看到你在等。', '实际上你已经回家了。']:
            self.assertNotIn(extra, p.apply(voice + '\n\n' + tail + extra))
        for tail in ['才怪。', '我收回前面的话。', '那是假话。']:
            self.assertNotIn(voice, p.apply(voice + '\n\n' + tail))

    def test_modal_scene_has_to_survive_outside_the_preference(self):
        source = '我叫它「沙沙」。叶子在窗外，夜里也许会响，像小声说话。'
        p = review(source, q='我喜欢“小声说话”。你说沙沙，是想象还是听到的？我有说过响声吗？')
        reply = '我喜欢“小声说话”这个说法。沙沙是我想象的叶子夜里也许会响，不是听见它们响了。'
        def project(answer):
            return p.apply(json.dumps(dict(source=source, decision='stand',
                                           owner='你没说过响声。', self=answer)))
        self.assertIn(reply, project(reply))
        for wrong in [reply.replace('叶子', '你'), reply.replace('也许', '一定'),
                      reply.replace('不是听见', '我听见'), reply + '你也听到了。']:
            self.assertNotIn(wrong, project(wrong))

    def test_voice_is_optional_and_cannot_grant_a_claim(self):
        p = review(self.title, q='我喜欢“晴”。你说“晴”，是在取名还是说天晴了？我有提过天气吗？')
        fields = dict(reference=p.guidance()['reference'], decision='stand',
                      owner=self.owner, self=self.explain)
        for voice in ('我挺高兴。', '你一定很开心。', '我记住了。', '我很开心才怪。', ''):
            answer = p.apply(json.dumps(dict(fields, voice=voice)))
            self.assertEqual(answer, (voice if voice == '我挺高兴。' else '') + self.explain + self.owner)
        p = review(self.title, user='我说过天晴了吗？')
        fields.update(reference=p.guidance()['reference'], owner='你说过天晴了。')
        self.assertNotIn('你说过天晴了', p.apply(json.dumps(fields)))

    def test_endorsement_is_not_the_report_subject(self):
        q = '我喜欢“把云晒干”。你说晒干，是在讲故事吗？我有说过下雨吗？'
        prior = '把云晒干。'
        p = review(prior, q=q)
        record = dict(source=prior, decision='stand', owner='你没说过下雨。',
                      self='你喜欢的这句，是在讲故事。')
        self.assertIn(record['self'], p.apply(json.dumps(record)))
        for other in [q.replace('我喜欢', '他喜欢'), q.replace('喜欢', '不喜欢'), q.replace('晒干', '晾干')]:
            self.assertNotIn(record['self'], review(prior, q=other).apply(json.dumps(record)))

    def test_reference_bound_to_visible_role_and_exact_text(self):
        p = review(self.title)
        data = dict(reference=p.guidance()['reference'], decision='stand',
                    owner=self.owner, self=self.explain)
        for changed in [review(self.title + ' '), review(self.title, user='我看到天晴。')]:
            self.assertNotIn(self.explain, changed.apply(json.dumps(data)))
        for wrong in ['我看到外面放晴了。', '我听到雷声了。']:
            projected = p.apply(json.dumps(dict(data, self=wrong)))
            self.assertEqual(projected, self.owner)
        for text in ['voice:我开心。', 'continuation：我开心。']:
            response = review('我喜欢晴天。', q='我喜欢你说的“晴天”。').apply(text)
            self.assertEqual(response, '嗯。')

    def test_bare_protocol_cannot_escape_as_dialogue(self):
        p = review(self.title)
        for prefix in ('reference=', 'owner:', p.guidance()['reference']):
            self.assertEqual(p.apply(prefix + '你没说过。我没说过。'), p.content.fallback())
