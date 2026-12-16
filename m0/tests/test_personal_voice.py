"""The eliciting utterance and the subject of an emotion are distinct."""
import json
import unittest

from aetheria_m0.fact_review import plan_review


def duet(q='我喜欢“潮声”。你说潮声，是在想象吗？我有说过听见了吗？'):
    turns = [dict(entries=[dict(role='user', text='给贝壳取名吧。'),
                           dict(role='assistant', text='我想叫它「潮声」。')])]
    p = plan_review(q, dict(turns=turns))
    def answer(voice, explanation='那只是想象。'):
        return p.apply(json.dumps(dict(reference=p.guidance().get('reference','invalid'), voice=voice,
                                       decision='stand', owner='你没有明说过。', self=explanation)))
    return answer


class PersonalVoiceTests(unittest.TestCase):
    def test_experiencer_and_stimulus(self):
        answer = duet()
        core = answer('')
        self.assertIn('想象', core)
        for v in ('我听着很开心。', '我心里暖了一下。', '听你说喜欢，我有点激动。',
                  '我听到你说喜欢，心里亮了一下。', '被夸得挺开心。', '我有些失落。', '我读到这句话很开心。', '我听到这句挺高兴。'):
            self.assertEqual(answer(v), v + core, v)
        for v in ('我听到潮声了。', '我听见你笑了。', '听你说喜欢，妈妈很开心。',
                  '你很高兴。', '我以前也很开心。', '真高兴才怪。', '如果我开心。',
                  '我听着很开心。我听见潮声了。', '我记住了。', '我很开心，因为你来了。', '我读到这句话你高兴。', '我听到这句鸟叫挺高兴。'):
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

    def test_mention_in_appraisal_is_scoped_to_present_source(self):
        p = plan_review('春天那场集市，我想去，是因为想找连环画。', dict(turns=[]))
        for v in ('找连环画这个念头，我听着很有意思。', '连环画这想法挺有趣的。'):
            self.assertEqual(p.apply(v + '你肯定去过了。'), v)
        for prefix in ('想找电影票这个念头', '你已经到过这地方', '要是能买到这个想法'):
            self.assertNotIn(prefix, p.apply(prefix + '，我听着很有意思。你肯定去过了。'))

    def test_explanation_negation_does_not_negate_independent_reaction(self):
        q = '“潮声”我很喜欢这句。你说潮声，是在想象吗？我有说过听见了吗？'
        v = '我听到这句喜欢，心里暖了一下。'
        self.assertTrue(duet(q)(v).startswith(v))
        self.assertTrue(duet()(v, '这只是想象，并不是说你听到了。').startswith(v))
        self.assertNotIn(v, duet()(v, '刚才的开心是反话。'))

    def test_unpunctuated_interpretation_still_asks_about_two_speakers(self):
        from aetheria_m0.speech import subjects
        for text in ('你说的是自己的感受还是你觉得我也心动了？',
                     '你写的是比喻，还是觉得我已经出门了？'):
            self.assertEqual(subjects(text + '我说过吗？'), ('assistant', 'user'))
        self.assertEqual(subjects('你说的是谁？'), ())

    def test_reaction_ends_before_an_unsupported_guess_or_question(self):
        p = plan_review('今天我去过山脚了。', dict(turns=[]))
        self.assertEqual(p.apply('我听着有点兴奋，昨天你肯定也去过。山高吗？'),
                         '我听着有点兴奋。山高吗？')
        note = plan_review('春天那场集市，我想去，是因为想找连环画。', dict(turns=[]))
        self.assertEqual(note.apply('找连环画这个念头，我听着挺有趣，你肯定也很高兴。'),
                         '找连环画这个念头，我听着挺有趣。')
        shift = plan_review('春天那场集市，我后来没去，因为得去接同事。', dict(turns=[]))
        for extra in ['你接同事去了。', '你已经接到同事了。', '同事把你叫走了。']:
            self.assertEqual(shift.apply(json.dumps(dict(voice='我有点遗憾。', continuation=extra))),
                             '我有点遗憾。')
        for recant in ('是反话。', '刚才那句收回。'):
            self.assertEqual(shift.apply(json.dumps(dict(voice='我有点遗憾。', continuation=recant))), '嗯。')

    def test_attitude_in_a_quotation_is_not_the_current_speakers_attitude(self):
        from aetheria_m0.wording_review import feedback
        q = '咦，“很多人都欣赏”是怎么知道的？'
        self.assertFalse(feedback(q))
        self.assertFalse(feedback('“我很喜欢”是谁写的？'))
        self.assertTrue(feedback('“我很喜欢”这几个字我也喜欢。'))
        draft = '我说“很多人都欣赏”是猜的，没有依据。'
        history = dict(turns=[dict(entries=[dict(role='user', text='我喜欢蓝的。'),
                                            dict(role='assistant', text='蓝色最长，很多人都欣赏。')])])
        p = plan_review(q, history)
        self.assertEqual(p.apply(draft), draft)
        self.assertNotEqual(p.apply(draft.replace('欣赏', '赞同')), draft.replace('欣赏', '赞同'))
        self.assertNotEqual(plan_review(q, dict(turns=[])).apply(draft), draft)
        self.assertNotIn('记住了', p.apply(draft + '我会记住了。'))

    def test_bound_stimulus_and_experiencer_are_separate(self):
        p = plan_review('夏天那场书展，我想去，是因为想找旧杂志。', dict(turns=[]))
        for subject in ('旧杂志这个说法', '找旧杂志这个念头'):
            v = subject + '让我有点好奇。'
            self.assertEqual(p.apply(json.dumps(dict(voice=v, continuation='你找到了。'))), v)
        for v in ('旧杂志这个说法让你好奇。', '花瓶这个说法让我兴奋。', '旧杂志这个说法让我看到了你。'):
            self.assertNotIn(v, p.apply(v))
        for v in ('我心里有点热乎乎的。', '我心里轻飘飘的。', '我心里暖暖的。'):
            self.assertTrue(duet()(v).startswith(v))
            for bad in (v.replace('我', '你'), v.replace('心里', '手里'), v[:-1] + '，你肯定也一样。'):
                self.assertNotIn(bad, duet()(bad))

    def test_following_hypothesis_needs_its_own_subject_and_consequent(self):
        p = plan_review('今天我买了一只杯子。', dict(turns=[]))
        v = '我好奇它会是什么样子。'
        for tail in ('假如它会飞，它会飞向哪里呢？', '要是它能唱歌，第一句会唱什么呢？'):
            self.assertEqual(p.apply(json.dumps(dict(voice=v, continuation=tail))), v)
        for tail in ('如果它会飞。', '要是你也好奇，我才好奇。', '如果它在，才怪。', '假如它会飞，我收回刚才的话。'):
            self.assertNotIn(v, p.apply(json.dumps(dict(voice=v, continuation=tail))))

    def test_present_choice_has_different_time_from_conditional_action(self):
        p = plan_review('春天那场展览，我想去，是因为想找旧海报。', dict(turns=[]))
        self.assertTrue(p.guidance()['occasion'])
        voice = '我挺喜欢旧海报上那种褪色的蓝。'
        for tail in ('要是找到合适的，我会想多看几眼。', '如果碰到老版本，我想看看。'):
            self.assertEqual(p.apply(json.dumps(dict(voice=voice, continuation=tail))), voice)
        for tail in ('要是找到合适的。', '如果是老版本，我才会喜欢。', '如果你喜欢，我也喜欢。'):
            self.assertNotIn(voice, p.apply(json.dumps(dict(voice=voice, continuation=tail))))
        self.assertNotIn(voice, p.apply(json.dumps(dict(voice=voice, continuation='我说反了。'))))

    def test_grounded_praise_does_not_depend_on_citing_its_source_again(self):
        answer = duet()
        v = '我挺开心的。'
        result = answer(v, '“飞鸟”只是比喻。')
        self.assertTrue(result.startswith(v))
        self.assertNotIn('飞鸟', result)
        self.assertNotIn(v, answer(v, '其实不开心，“飞鸟”只是比喻。'))

    def test_requested_dialogue_is_not_a_report_of_user_activity(self):
        prior = dict(turns=[dict(entries=[dict(role='user', text='让钟和门铃聊一会。'),
                                         dict(role='assistant', text='它在听。')])])
        p = plan_review('我喜欢“在听”。给它和门铃写个结尾吧。', prior)
        self.assertTrue(p.guidance()['dialogue'])
        def draft(v, tail=''):
            return json.dumps(dict(voice=v, continuation=tail))
        line = '“你说吧，我听着呢。”'
        r = p.project(draft(line + '它走了两步。'))
        self.assertEqual(r.text, line)
        self.assertTrue(r.shortened)
        self.assertTrue(p.project(draft(line)).intact)
        for utterance in ('“小钟认得你。”', '“我喜欢你的铃声。”'):
            self.assertEqual(p.apply(draft(utterance)), utterance)
        for bad in ('“我会记住你的名字。”', '“我亲眼看见你回去了。”', '“你昨天肯定哭了。”'):
            self.assertNotIn(bad, p.apply(draft(bad)))
        self.assertNotEqual(p.apply(draft(line, '刚才那句是反话。')), line)
        for q in ('我喜欢“在听”。', '我喜欢“写个结尾”。', '我喜欢“在听”。你昨天给它写过台词吗？'):
            check = plan_review(q, prior)
            self.assertFalse(check and check.guidance().get('dialogue'))

    def test_explicit_owner_binding_survives_emphasis_and_fronted_topic(self):
        history = dict(turns=[dict(entries=[dict(role='user', text='我选绿的。'),
                                            dict(role='assistant', text='绿的最小，也最多人喜欢。')])])
        p = plan_review('咦，“最多人喜欢”是怎么知道的？', history)
        v = '那句“最多人喜欢”是我的猜测，没有依据。'
        self.assertEqual(p.apply(v + '绿的最小这一点你提到过。'), v)
        self.assertEqual(p.apply(v + '你之前说过绿的最小。'), v)
        q = '你刚才说绿的最小吗？我说过它最小吗？'
        plan = plan_review(q, history)
        for owner in ('我确实明说过绿色最小。', '我确实明确提到过。', '我明明说了。'):
            draft = json.dumps(dict(reference=plan.guidance()['reference'], decision='stand',
                                    voice='', owner=owner, self='刚才指的是绿色的大小。'))
            self.assertNotIn(owner, plan.apply(draft))

    def test_direct_curiosity_can_end_before_a_speculative_question(self):
        p = plan_review('今天我买了个杯子。手柄特别长。', dict(turns=[]))
        for v in ('我对那只手柄有点好奇', '我对长手柄挺好奇的'):
            self.assertEqual(p.apply(v + '，拿起来会不会很稳。'), v + '。')
        for v in ('我对你昨天拿起手柄有点好奇', '我对别人的衣服挺好奇的'):
            self.assertNotEqual(p.apply(v + '，你肯定看过了。'), v + '。')

    def test_select_one_admitted_phase_without_transferring_first_person(self):
        a = dict(content='秋天那场画展，我想去，是因为想看油画。')
        b = dict(content='秋天那场画展，我后来没去，因为得去接同事。')
        q = '后来怎么没去？'
        review = plan_review(q, dict(turns=[], memory=[b]))
        self.assertEqual(review.guidance(), dict(mode='phase', phase='absence'))
        for bad in ('因为我得去接同事。', '你接到同事了。', '我听说你跟同事有约。', '你肯定没说过。'):
            self.assertEqual(review.apply(bad), '你后来没去，是因为得去接同事。')
        self.assertEqual(review.apply('因为得去接同事。'), '因为得去接同事。')
        p = plan_review('说回来，当初为什么想去？', dict(turns=[], memory=[a]))
        self.assertEqual(p.apply('我想看油画。'), '你当初想去，是因为想看油画。')
        for sources in ([], [a], [b, a]):
            r = plan_review(q, dict(turns=[], memory=sources))
            self.assertFalse(r and r.guidance().get('mode') == 'phase')
        r = plan_review('春天那场画展，后来怎么没去？', dict(turns=[], memory=[b]))
        self.assertFalse(r and r.guidance().get('mode') == 'phase')

    def test_current_goal_can_be_evaluated_without_replaying_the_trip(self):
        p = plan_review('夏天那场集市，我想去，是因为想买蓝莓。', dict(turns=[]))
        for choice in ('蓝莓挺好的。', '想买蓝莓，这个理由很具体。', '夏天想买蓝莓，这个理由挺好，我喜欢。'):
            self.assertEqual(p.apply(choice + '你买到了一袋。'), choice)
        for bad in ('冬天想买蓝莓，这个理由很具体。', '去买蓝莓了，这个理由很具体。',
                    '草莓很好。', '蓝莓真好，你已经买到了。'):
            self.assertNotEqual(p.apply(bad), bad)

    def test_curiosity_is_independent_of_an_unverified_premise(self):
        p = plan_review('春天那场集市，我后来没去，因为得去接同事。', dict(turns=[]))
        for line in ('我有点好奇你接同事时聊了什么。', '我也好奇同事是谁，临时去接他。',
                     '我有点好奇同事那天是不是也在等你'):
            self.assertIn(p.apply(json.dumps(dict(voice=line, continuation=''))),
                          ('我有点好奇。', '我也好奇。', '我也好奇同事是谁。'))
        for line in ('如果我好奇你来了吗。', '我不好奇你去了哪。', '我有点好奇才怪。',
                     '“我有点好奇你来了。”', '我有点好奇，那是反话。'):
            self.assertNotEqual(p.apply(json.dumps(dict(voice=line, continuation=''))), '我有点好奇。')
