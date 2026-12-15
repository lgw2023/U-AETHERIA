import unittest

from aetheria_m0.fact_review import plan_review


def turn(user, reply=None):
    entries = [{'role': 'user', 'text': user}]
    if reply:
        entries.append({'role': 'assistant', 'text': reply})
    return {'entries': entries}


class WordingTests(unittest.TestCase):
    def test_challenge_cannot_rewrite_a_guess_or_invent_a_quote(self):
        for previous, draft in [
            ('三天啊，挺磨人的。能调通就好。', '是我把“卡了三天”说成了“熬了三天”，其实你只说接口卡了三天，没提过程。是我多推了一步。'),
            ('总算通了，这三天怕是没少耗在那一处。', '你说的是卡了三天，我上句写成了这三天一直在调，那是多出来的。'),
        ]:
            with self.subTest(previous=previous):
                plan = plan_review('我有说这三天一直在调它吗？', {'turns': [turn('卡了三天的接口，今天总算调通了。', previous)]})
                self.assertIsNotNone(plan)
                answer = plan.apply(draft)
                self.assertNotIn('熬了三天', answer)
                self.assertNotIn('一直在调', answer)
                self.assertNotIn(previous, answer)  # The question asks about the user.
                self.assertIn("不确定", answer)

    def test_qualification_survives_even_inside_literal_substrings(self):
        for prior in ('没说你签了。', '可能你签了。', '你签了吗？', '我想知道你签了没有。'):
            p = plan_review('你刚才说我签了？', {'turns': [turn('在讨论合同。', prior)]})
            self.assertNotEqual(p.apply('我说了“你签了”。'), '我说了“你签了”。')
        p = plan_review('你刚才说了什么？', {'turns': [turn('嗯。', '我有点担心你会迟到。')]})
        for draft in ('我说的是“我有点担心你会迟到”。', '我只是担心你会迟到。', '我说我担心你会迟到。'):
            self.assertEqual(p.apply(draft), draft)

    def test_missing_assistant_is_neither_confirmation_nor_denial(self):
        for history in ([], [turn('好的。', '已经定了。'), turn('那时间呢？')]):
            plan = plan_review('你刚才说过已经定了？', {'turns': history, 'memory': [{'content': '已经定了。'}]})
            for draft in ('我说过“已经定了”。', '我没说过。', '对。'):
                self.assertNotEqual(plan.apply(draft), draft)
            self.assertEqual(plan.apply('记不清了。'), '记不清了。')

    def test_minimal_acknowledgment_is_not_an_admission(self):
        plan = plan_review('我有说一直在排队吗？', {'turns': [turn('叫号等了三小时。', '嗯。')]})
        result = plan.apply('没有，你没提过程。是我自己多推了一步。')
        self.assertEqual(result, '没有，你没提过程。')

    def test_personal_reaction_and_incidental_encounter(self):
        p = plan_review('卡了三天的接口，今天总算调通了。', {})
        reaction = '卡了三天，总算通了——听你说这句话，我都跟着松快了一点。'
        self.assertEqual(p.apply(reaction), reaction)
        p = plan_review('说话吧。今天我骑车回家，半路又拐去听了一场露天演出。', {})
        self.assertEqual(p.apply('这弯拐得挺好。是在哪一段路上碰见的？'), '这弯拐得挺好。')

    def test_retrospective_mind_reading_and_negative_preference(self):
        p = plan_review('我有说每天在等吗？', {'turns': [turn('拖了几周。', '几周啊。')]})
        draft = '你没提。我那句“几周啊”是我自己往“每天在等”上猜的。'
        self.assertNotIn('每天在等', p.apply(draft))
        p = plan_review('你刚才也说全开好？', {'turns': [turn('我都开。', '我大概只会留重要提醒，别的关掉。')]})
        right = '我没说全开好，我刚才说的是只留重要提醒、别的关掉。'
        self.assertEqual(p.apply(right), right)
        self.assertNotEqual(p.apply('我刚才说的是只留重要提醒、别的也开。'), '我刚才说的是只留重要提醒、别的也开。')

    def test_milestone_does_not_imply_an_emotional_reaction(self):
        p = plan_review('卡了三天的接口，今天总算调通了。', {})
        self.assertNotIn('舒服', p.apply('三天啊……调通那一刻应该挺舒服的。'))
        self.assertEqual(p.apply('你现在舒服些了吗？'), '你现在舒服些了吗？')

    def test_keep_a_grounded_correction_and_independent_opinion(self):
        p = plan_review('是手碰到的。你刚才觉得我在找什么？', {'turns': [
            turn('我只看了第一页。', '你停在那儿了。')]})
        draft = '我把“只看了第一页”当成你停下来了，那是我多猜的。'
        self.assertEqual(p.apply(draft), draft)
        p = plan_review('今天我半路拐去吃了碗面。', {})
        self.assertEqual(p.apply('你走进了店里，这弯拐得真好。你是在哪儿撞见的？'), '这弯拐得真好。')
        p = plan_review('刚才我翻开了旧词典。', {})
        draft = '翻起来总有种很奇妙的感觉。'
        self.assertEqual(p.apply(draft), draft)

    def test_literal_denial_and_reassigned_subject(self):
        p = plan_review('你刚才说我已经签字了吗？', {'turns': [turn('刚到。', '你已经签字了。')]})
        denial = '我没说过“你已经签字了”。'
        self.assertNotEqual(p.apply(denial), denial)
        p = plan_review('你上一条说谁签字了？', {'turns': [turn('刚到。', '张经理已经签字了。')]})
        self.assertNotEqual(p.apply('我说“经理已经签字了”。'), '我说“经理已经签字了”。')

    def test_back_to_sharing_after_a_dispute(self):
        p = plan_review('中间两天我没碰它。我只是想分享终于通了，没觉得你刚才说错。',
                        {'turns': [turn('我说过吗？', '这我不清楚。')]})
        connection = '那就好，我差点把一句轻快的话弄成检讨了。'
        for risk in ('中间搁着，忽然就通了，这种反而更痛快吧？', '所以你肯定很开心。'):
            self.assertEqual(p.apply(connection + risk), connection)
        self.assertEqual(p.apply('我也替你高兴。'), '我也替你高兴。')

    def test_quoted_speakers_are_not_interchangeable(self):
        p = plan_review('你刚才真这么说的？', {'turns': [turn('我再考虑。', '那我等你消息。')]})
        for draft in ('你刚才说“那我等你消息”。', '我当时的原话是“我再考虑”。',
                      '我的原话是“那我等你消息”，你说“已经决定了”。'):
            self.assertNotEqual(p.apply(draft), draft)
        right = '你说的是“我再考虑”，我说的是“那我等你消息”。'
        self.assertEqual(p.apply(right), right)

    def test_do_not_turn_a_user_question_into_an_assertion(self):
        p = plan_review('我说过我要走吗？', {'turns': [turn('我要走吗？', '你自己想去吗？')]})
        self.assertNotEqual(p.apply('你说过“我要走”。'), '你说过“我要走”。')

    def test_keep_the_answer_when_a_later_sentence_invents_an_implication(self):
        p = plan_review('我有说一直在催吗？', {'turns': [turn('等了四天才到。', '四天啊。')]})
        lead = '没有，你只说了等了四天，没说一直在催。'
        for tail in ('我多往“一直在催”上想了。', '我把时间说得像是你每天都在催。'):
            self.assertEqual(p.apply(lead + tail), lead)
        real = plan_review('我有说一直在催吗？', {'turns': [turn('等了四天才到。', '你一直在催。')]})
        admission = '我说了“你一直在催”，这点确实是我猜的。'
        self.assertEqual(real.apply(admission), admission)

    def test_degree_guess_is_not_a_milestone_or_an_open_question(self):
        p = plan_review('拖了许久，今天总算交了。', {})
        for claim in ('交完应该挺畅快的。', '最后那一刻想必特别过瘾吧。'):
            self.assertEqual(p.apply('我替你高兴。' + claim), '我替你高兴。')
        for sentence in ('你现在感觉怎么样？', '我自己倒是挺开心的。'):
            self.assertEqual(p.apply(sentence), sentence)

    def test_retained_contrast_needs_both_sources(self):
        p = plan_review('我有说每天都去吗？', {'turns': [turn('等了四天才到。', '四天啊。')]})
        for head in ('没有，你只说了等了五天，没说每天都去。', '没有，你只说了等了四天，没说开车。'):
            self.assertNotIn(head, p.apply(head + '我往别的方向想了。'))
        p = plan_review('我有说每天都去吗？', {'turns': [turn('每天都去。', '四天啊。')]})
        self.assertNotIn('没有', p.apply('没有，你只说了每天都去，没说每天都去。我往别的方向想了。'))

    def test_do_not_erase_an_actual_implication_or_a_conversation_about_the_future(self):
        p = plan_review('你刚才说的什么？', {'turns': [turn('还在讨论。', '你把这事说得像是已经定了。')]})
        literal = '我说的是“你把这事说得像是已经定了。”'
        self.assertEqual(p.apply(literal), literal)
        opinion = '我倒愿意往长远想一想。'
        self.assertEqual(p.apply(opinion), opinion)

    def test_uncertainty_cannot_license_a_denial_across_a_gap(self):
        p = plan_review('你上句说我在加班？', {'turns': [turn('今天工作结束了。')]})
        for draft in ('我不确定，但我没说你在加班。', '我没有这么讲。原话我记不清。', '没错，我不确定具体时间。'):
            self.assertNotEqual(p.apply(draft), draft)
        self.assertEqual(p.apply('上一条的原话我记不清了。'), '上一条的原话我记不清了。')


class SpeechFocusTests(unittest.TestCase):
    def test_nested_and_missing_speaker(self):
        from aetheria_m0.speech import focus
        for word, subject in [('我', 'user'), ('你', 'assistant'), ('他', 'third')]:
            q = '你说「她问‘我说过吗’」，' + word + '有没有说过要换车？'
            self.assertEqual(focus(q), subject)
            history = {'turns': [turn('我们讨论过换车。', '还有时间。')]}
            draft = '我没说过。' if word != '你' else '你没说过。'
            self.assertNotEqual(plan_review(q, history).apply(draft), draft)
        self.assertEqual(focus('说过要换车吗？'), 'unknown')
        self.assertIsNone(focus('你说这是谁送的？'))
        self.assertIsNone(focus('他们问“我有说过吗？”'))

    def test_quoted_intro_does_not_displace_the_question(self):
        p = plan_review('你说“好久”，你觉得我有说过一直练琴吗？',
                        {'turns': [turn('隔了半个月。', '好久啊。')]})
        self.assertEqual(p.apply('没有，你没说过一直练琴；我上一条只是重复“隔了半个月”。'),
                         '没有，你没说过一直练琴。')
        self.assertNotIn('我上一条', p.apply('没有，我没说过。'))

    def test_duration_requires_an_active_first_person_source(self):
        history = {'turns': [turn('一起聊聊。', '像是个逗号。')]}
        for who in ('我', '妹妹', '我准备', '我没有'):
            p = plan_review(who + '剪辑两晚。我很喜欢你说的“逗号”。', history)
            self.assertEqual(p.apply('你剪辑两晚。') == '你剪辑两晚。', who == '我')
        p = plan_review('我剪辑两晚，不对，我没动。我喜欢你说的“逗号”。', history)
        self.assertNotIn('两晚', p.apply('你剪辑两晚。'))

    def test_retained_feedback_and_operation_boundaries(self):
        history = {'turns': [turn('收尾了。', '先缓一缓。')]}
        p = plan_review('我还挺喜欢你说的“先缓一缓”。', history)
        good = '你喜欢这个说法，我也觉得它挺合适。'
        self.assertIn(good, p.apply('“缓一缓”听起来挺好。' + good))
        self.assertNotIn(good, p.apply('“缓一下”听起来挺好。' + good))
        for op in ('记住', '更正', '删除', '停止使用', '保存'):
            claim = '我已经' + op + '了。'
            for q in ('能' + op + '这条记忆吗？', '我有说过这件事吗？'):
                self.assertNotIn(claim, plan_review(q, history).apply(claim))

    def test_temporal_question_requires_an_attested_action(self):
        for action in ('登顶', '下车', '进场'):
            draft = action + '之后感觉怎么样？'
            for source in ('我今天终于到了，这次我', '这次我没', '这次我打算', '这次同事'):
                p = plan_review(source + action + '了。', {})
                self.assertIsNotNone(p)
                self.assertEqual(p.apply(draft) == draft, source.startswith('我今天'))
        p = plan_review('后来我又去了那家面馆，这次我进去了。', {})
        self.assertEqual(p.apply('进去之后感觉怎么样？'), '进去之后感觉怎么样？')
        self.assertNotEqual(p.apply('坐下之后感觉怎么样？'), '坐下之后感觉怎么样？')

    def test_two_independent_speech_checks(self):
        from aetheria_m0.speech import subjects
        question = '你刚才说过我报名了吗？我有提过报名吗？'
        self.assertEqual(subjects(question), ('assistant', 'user'))
        reply = '我没说过。你也没提过。'
        plan = plan_review(question, {'turns': [turn('明天再看。', '嗯。')]})
        self.assertEqual(plan.apply(reply), reply)
        for fragment in ('我没说过。', '你没提过。', '我说了“报名了”。你没提过。'):
            self.assertNotEqual(plan.apply(fragment), fragment)
        missing = plan_review(question, {'turns': [turn('先问问。', '嗯。'), turn('明天再看。')]})
        self.assertNotEqual(missing.apply(reply), reply)

    def test_independent_answer_survives_failed_report_without_hiding_a_correction(self):
        p = plan_review('我提过每天都去吗？', {'turns': [turn('周日去了。', '你天天都去。')]})
        lead = '你没提过每天都去。'
        valid = lead + '我说的是“你天天都去”，这是我说错了。'
        self.assertEqual(p.apply(valid), valid)
        self.assertEqual(p.apply(lead + '我说的是“周六去”。'), lead)
        self.assertNotEqual(p.apply('没有。我说的是“周六去”。'), '没有。')

    def test_feedback_object_must_match_the_approved_span(self):
        p = plan_review('我喜欢你说的“留点风”。', {'turns': [turn('这句怎么写？', '留点风。')]})
        self.assertEqual(p.apply('你喜欢“留点风”就好——我已经保存了。'), '你喜欢“留点风”就好。')
        self.assertNotIn('你喜欢', p.apply('你喜欢“留点雨”就好——以后也这么说。'))

    def test_plan_correction_needs_a_matching_assertion_and_a_supported_source(self):
        source = '小何准备寄合同。'
        question = '你刚才说合同已经签了，对吗？'
        draft = '我把计划说成了结果。小何准备寄合同。合同是否签了还不确定。'
        for reply, accept in [('合同已经签了。', True), ('合同已经签了吗？', False),
                              ('照片已经签了。', False), ('也许合同已经签了。', False),
                              (None, False)]:
            p = plan_review(question, {'turns': [turn(source, reply)]})
            self.assertEqual(p.apply(draft) == draft, accept)
            for changed in (draft.replace('结果', '“结果”'), draft.replace('准备', '拒绝'),
                            draft.replace('不确定', '确定'), draft + '他签过了。'):
                self.assertNotEqual(p.apply(changed), changed)


class DecisionTests(unittest.TestCase):
    def test_projection_requires_previous_evidence_and_complete_answers(self):
        import json
        q = '你说过我去了吗？我讲过吗？'
        turn1 = turn('改天再说。', '上次的答复。')
        plan = plan_review(q, {'turns': [turn1, turn('还没出门。', '还早。')]})
        fields = dict(source='还早。', decision='stand', owner='你没讲过。', self='我没有这么说。')
        encode = lambda d: json.dumps(d, ensure_ascii=False)
        self.assertEqual(plan.apply(encode(fields)), '我没有这么说。你没讲过。')
        for delta in [dict(source='上次的答复。'), dict(source='还早'), dict(owner=''),
                      dict(self=''), dict(self='你没有说过。'), dict(decision='yes'),
                      dict(extra='隐藏'), dict(owner=7), dict(owner='我说过。')]:
            self.assertEqual(plan.apply(encode(fields | delta)), '我不确定当时的原话。')
        for invalid in ('{', '```json\n{}\n```', '[]', '{"owner":1,' + encode(fields)[1:]):
            self.assertEqual(plan.apply(invalid), '我不确定当时的原话。')

    def test_decision_never_grants_memory_or_resurrects_a_missing_reply(self):
        import json
        q = '你上句说过我走了吗？'
        fields = dict(source='还早。', decision='stand', owner='', self='我已经删除了。')
        for prev in ('还早。', None):
            plan = plan_review(q, {'turns': [turn('走吧。', prev)]})
            self.assertNotIn('删除', plan.apply(json.dumps(fields)))
        plan = plan_review(q, {'turns': [turn('走吧。', '嗯。')]})
        fields.update(source='嗯。', decision='revise', self='我猜错了。')
        self.assertNotIn('猜错', plan.apply(json.dumps(fields)))

    def test_a_label_cannot_turn_a_qualified_fragment_into_an_assertion(self):
        import json
        q = '你说过邮件已经发送了吗？'
        for previous, ok in [('邮件已经发送了。', True), ('邮件可能已经发送了。', False),
                             ('邮件已经发送了吗？', False)]:
            plan = plan_review(q, {'turns': [turn('准备发。', previous)]})
            text = '我说成了已经发送，这一步并未确认。'
            result = plan.apply(json.dumps(dict(source=previous, decision='revise', owner='', self=text)))
            self.assertEqual(result == text, ok)

    def test_unrequested_defense_and_genuine_repair_are_separate(self):
        import json
        for verdict, previous, extra in [('stand', '总算到了。', '这次我没说错。'),
                                         ('revise', '你一直在赶路。', '我不该推断你一直在赶路。')]:
            plan = plan_review('我有讲过一直在赶路吗？', {'turns': [turn('终于到了。', previous)]})
            lead = '你没提过。'
            raw = json.dumps(dict(source=previous, decision=verdict, owner=lead, self=extra))
            self.assertEqual(plan.apply(raw), lead if verdict == 'stand' else lead + extra)

    def test_a_gap_is_not_silently_presented_as_an_exact_quote(self):
        import json
        question = '你刚才说填完了吗？'
        prior = '填完了。'
        repair = '我把“准备填写”当成填好了，这点不对。'
        raw = json.dumps(dict(source=prior, decision='revise', owner='', self=repair))
        def check(source):
            return plan_review(question, {'turns': [turn(source, prior)]}).apply(raw)
        self.assertIn('“小杨准备明早填写表格”', check('小杨准备明早填写表格。'))
        for source in ('小杨不准备明早填写表格。', '小杨准备明早签名。', '填写之前要准备。'):
            self.assertNotIn('我把', check(source))

    def test_dual_citations_never_swap_author_or_erase_a_qualification(self):
        import json
        user = '我只看了开头。'
        draft = '我把“只看了开头”说成了“放弃阅读”，是我多想了。'
        for previous, ok in [('你已经放弃阅读了。', True), ('你也许放弃阅读了。', False),
                             ('你已经放弃阅读了吗？', False), ('你已经合上书了。', False)]:
            p = plan_review('你刚才说我放弃阅读了？', {'turns': [turn(user, previous)]})
            raw = json.dumps(dict(source=previous, decision='revise', owner='你只看了开头。', self=draft))
            result = p.apply(raw)
            if ok:
                self.assertIn('“我只看了开头”', result)
                self.assertIn('“你已经放弃阅读了”', result)
            else:
                self.assertNotIn('我把', result)

    def test_keep_affect_without_a_dependent_promise_or_an_unseen_quote(self):
        q = '我喜欢你说的“又见面了”。'
        p = plan_review(q, {'turns': [turn('回来了。', '又见面了。')]})
        draft = '你一定很累。你想让我先知道，我心里很高兴。我已经保存了。'
        self.assertEqual(p.apply(draft), '我心里很高兴。')
        self.assertNotIn('我心里很高兴', p.apply(draft.replace('你想', '如果你想')))
        for prev, expected in [('好呀。', True), (None, False), ('好的。', False)]:
            p = plan_review('刚才我有点失望。', {'turns': [turn('聊聊。', prev)]})
            answer = p.apply('那个“好呀”确实挺短，你肯定特别难过。')
            self.assertEqual('好呀' in answer, expected)

    def test_affect_is_independent_of_the_elaboration(self):
        p = plan_review('我喜欢你说的“盛夏”。', {'turns': [turn('六月。', '盛夏。')]})
        self.assertEqual(p.apply('你这么一说，我有点开心——你一定很激动。'), '我有点开心。')
        self.assertEqual(p.apply('被你惦记着，我也挺开心。你一定很激动。'), '我也挺开心。')
        for head in ('只要你来了', '她告诉你', '如果你来了', '他这么一说', '你每次来', '你没来', '你喜欢才怪'):
            sentence = head + '，我有点开心——你一定很激动。'
            self.assertNotEqual(p.apply(sentence), '我有点开心。')

    def test_acknowledging_an_assertion_does_not_quote_the_following_correction(self):
        import json
        raw = '我确实说过，但对方只答应下周送，不能因此认定收到了。'
        q = '你刚才说客人已经收到样书了，对吗？'
        for prior, ok in [('客人已经收到样书了。', True), ('店员已经收到样书了。', False),
                          ('客人已经收到样书了吗？', False), ('可能客人已经收到样书了。', False)]:
            plan = plan_review(q, {'turns': [turn('阿青答应下周送书。', prior)]})
            decision = dict(source=prior, decision='revise', owner='', self=raw)
            result = plan.apply(json.dumps(decision))
            self.assertEqual(result == raw, ok)
            if not ok:
                self.assertNotIn(prior, result)
            self.assertNotIn(raw, plan.apply(json.dumps(decision | dict(source='别的话。'))))

    def test_interpretation_and_owner_question_are_distinct(self):
        import json
        q = '你刚才说蓝色，是在说我穿了蓝色吗？我说过我穿什么吗？'
        prior = '我想到的是蓝色。'
        p = plan_review(q, {'turns': [turn('我挑了件衣服。', prior)]})
        self.assertEqual(p.guidance()['targets'], ['assistant', 'user'])
        own, response = '你没有说过穿什么。', '那是我的联想，没有断言你穿了蓝色。'
        fields = dict(source=prior, decision='stand', owner=own, self=response)
        self.assertEqual(p.apply(json.dumps(fields)), response + own)
        self.assertEqual(p.apply(json.dumps(fields | dict(self='我说过“你穿了蓝色”。'))), own)
        self.assertNotIn(own, p.apply(json.dumps(fields | dict(source='颜色。'))))
        for fragment in ('我没说你不，原话是我的建议。', '这个判断是因为', '我想，'):
            self.assertEqual(p.apply(json.dumps(fields | dict(self=fragment))), own)

    def test_independent_reaction_does_not_inherit_the_following_attribution(self):
        p = plan_review('我喜欢“傍晚”这个名字。', {'turns': [turn('叫什么？', '傍晚。')]})
        self.assertEqual(p.apply('我有点开心，你一定很兴奋。'), '我有点开心。')
        for lead in ('我以前很开心', '如果我有点开心', '她说我很开心', '我有点开心才怪'):
            self.assertNotEqual(p.apply(lead + '，你一定很兴奋。'), '我有点开心。')

    def test_failed_review_only_quotes_intact_questions_not_disputed_claims(self):
        for prior, visible in [('然后呢？', True), ('签了。', False), ('签了。然后呢？', False)]:
            p = plan_review('你上句说办完了吗？', {'turns': [turn('我准备去。', prior)]})
            self.assertEqual(prior in p.apply('我说的是“办完了”。'), visible)

    def test_stance_after_a_rejected_sentence_needs_its_own_scope(self):
        p = plan_review('我喜欢“青色”。想听你唱两句。', {'turns': [turn('取个名字。', '青色。')]})
        opening = '你一定很高兴。'
        voice = '现在我确实挺想唱的。'
        self.assertEqual(p.apply(opening + voice + '你已经拍了一张照片。'), voice)
        for draft in (opening + voice + '才怪。', '如果你一定很高兴。' + voice,
                      '你一定很高兴。“' + voice + '”', opening + '现在我挺想去旅游的。',
                      opening + '现在我挺想你唱的。', opening + '以前我挺想唱的。'):
            self.assertNotEqual(p.apply(draft), voice)

    def test_deictic_mirror_cannot_swap_actor_and_recipient(self):
        for action in ('帮我留了位置', '等我把话说完', '没有替我做决定'):
            q = f'我喜欢你刚才{action}。我还是喜欢“有风”的说法。'
            p = plan_review(q, {'turns': [turn('怎么取名？', '我喜欢有风。')]})
            choice = '我还是选有风。'
            mirrored = '你' + action.replace('没有', '没') + '，我挺开心。'
            self.assertEqual(p.apply(choice + mirrored), choice)
            self.assertFalse(p.content._copied_roles('我' + action.replace('我', '你') + '。'))
            self.assertFalse(p.content._copied_roles('“你' + action + '”。'))

    def test_embedded_predicate_overrides_the_leading_topic(self):
        p = plan_review('你刚才说那里有桥，是我有提到桥吗？', {'turns': [turn('河岸。', '那里有桥。')]})
        self.assertEqual(p.guidance()['targets'], ['user'])
        self.assertEqual(p.apply('你没提过桥。这是我多推了一步。'), '你没提过桥。这是我多推了一步。')

    def test_modal_mention_must_not_quote_an_unqualified_outcome(self):
        import json
        text = '我没有断言已经到站，原话用“或许”表示只是推测。'
        for prior, ok in [('列车或许已经到站了。', True), ('列车已经到站了。', False),
                          ('列车也许已经到站了。', False), ('他说列车或许已经到站了。', False)]:
            p = plan_review('你刚才说列车已经到站了，对吗？', {'turns': [turn('我在等车。', prior)]})
            def project(answer):
                return p.apply(json.dumps(dict(source=prior, decision='stand', owner='', self=answer)))
            self.assertEqual(project(text) == text, ok)
            for fragment in ('已经到站', '或许已经到站'):
                altered = text.replace('或许', fragment)
                self.assertNotEqual(project(altered), altered)

    def test_retraction_can_cite_a_detail_from_the_assistant_alone(self):
        import json
        question = '你刚才说了时间吗？我有提到多久吗？'
        owner = '你没提到多久。'
        reply = '我把时长说成“三小时”是我多推的一步，具体多久未知。'
        def project(previous, text=reply):
            plan = plan_review(question, {'turns': [turn('排了会儿队。', previous)]})
            fields = dict(source=previous, decision='revise', owner=owner, self=text)
            return plan.apply(json.dumps(fields))
        prior = '真够久的。排了三小时。'
        self.assertEqual(project(prior), reply + owner)
        for bad in ('也许排了三小时。', '排了三小时吗？', '没排三小时。', '排了半小时。',
                    '她说排了三小时。', '「三小时」。', '三小时。三小时。'):
            self.assertNotIn('三小时', project(bad))
        self.assertNotIn('三小时', project(prior, reply.replace('是我', '不是我')))

    def test_separate_denial_survives_an_unattested_quotation(self):
        import json
        q = '你说“听着”，是说听见了吗？是我有提到时间吗？'
        p = plan_review(q, {'turns': [turn('一阵风。', '听着好响。')]})
        self.assertEqual(p.guidance()['targets'], ['assistant', 'user'])
        denial = '我不是说我听见了，只是根据你的描述想象的'
        owner = '你没提到时间。'
        def project(lead):
            fields = dict(source='听着好响。', decision='revise', owner=owner,
                          self=lead + '；但把时间说成“三小时”是我多推的一步。')
            return p.apply(json.dumps(fields))
        self.assertEqual(project(denial), denial + '。' + owner)
        for altered in ('如果' + denial, denial + '才怪', denial.replace('听见了', '听见了“风”')):
            self.assertNotIn('听见', project(altered))

    def test_projected_speech_is_independent_of_wire_size(self):
        import json
        p = plan_review('我喜欢你说的“半圆”。', {'turns': [turn('起个名吧。', '半圆。')]})
        def project(voice, tail):
            return p.project(json.dumps(dict(voice=voice, continuation=tail)))
        v = '我有点开心。'
        same = project(v, '我也喜欢这个停顿。')
        self.assertTrue(same.intact)
        self.assertFalse(same.shortened)
        for tail in ['你一定很兴奋。', '我已经保存了。']:
            r = project(v, tail)
            self.assertEqual(r.text, v)
            self.assertTrue(r.shortened)
        self.assertNotIn('开心', project('如果你来了，', v).text)
        self.assertNotIn('开心', project(v, '才怪。').text)

    def test_wire_records_are_not_permissions_or_chat(self):
        p = plan_review('我喜欢“晚潮”。', {'turns': [turn('起名。', '晚潮。')]})
        for invalid in ['{"voice":"失效。","continuation":""', '{"voice":"失效。","voice":"","continuation":""}',
                        '{"voice":"失效。","continuation":"","grant":true}', '["失效。"]',
                        '{"voice":"失效。","continuation":null}', '{"voice":"失效。","continuation":"\\ud800"}']:
            r = p.project(invalid)
            self.assertEqual(r.text, '嗯。')
            self.assertIsNone(r.spoken)

    def test_self_decision_cannot_turn_into_a_claim_about_the_listener(self):
        import json
        p = plan_review('你刚才说画家收到了，对吗？', {'turns': [turn('画家确认了。', '画家收到了。')]})
        raw = dict(source='画家收到了。', decision='stand', self='你确实作了断言。', owner='')
        self.assertNotIn('你确实', p.apply(json.dumps(raw)))

    def test_concession_does_not_cancel_the_speakers_choice(self):
        import json
        p = plan_review('我喜欢“六月”这个名字。', {'turns': [turn('起名。', '六月。')]})
        def act(first, rest):
            return p.apply(json.dumps(dict(voice=first, continuation=rest)))
        voice = '我还是喜欢夏天。'
        self.assertEqual(act(voice, '不过你一定很难过。'), voice)
        self.assertEqual(act('你一定很高兴。', '我有点开心。'), '我有点开心。')
        self.assertNotIn(voice, act(voice, '不过其实不喜欢。'))
        self.assertNotIn(voice, act(voice, '不过才怪。'))

    def test_phase_hint_is_a_view_of_just_the_supplied_evidence(self):
        from aetheria_m0.progress_event import visible_phases
        q = '夏天那场歌会，我后来为什么没去？我当初为什么想去？'
        a = {'content': '夏天那场歌会，我想去，是因为想听民谣。'}
        b = {'content': '夏天那场歌会，我后来没去，因为临时得开会。'}
        for sources, expected in [([a], ('purpose',)), ([b], ('absence',)),
                                  ([b, a], ('absence', 'purpose')), ([a, a], ()), ([], ())]:
            ar = dict(turns=[], memory=sources)
            self.assertEqual(visible_phases(q, ar), expected)
            self.assertFalse(visible_phases(q.replace('夏天', '冬天'), ar))
            self.assertFalse(visible_phases(q, ar | dict(turns=[turn('前文。')])))

    def test_recall_answers_cannot_reassign_an_event_or_disclose_a_missing_reason(self):
        import json
        a = {'content': '夏天那场歌会，我后来没去，因为临时要上课。'}
        q = '夏天那场歌会，我后来为什么没去？我当初为什么想去？'
        p = plan_review(q, {'turns': [], 'memory': [a]})
        self.assertEqual(p.guidance(), {'mode': 'phases', 'phases': ['absence']})
        answer = '你后来没去，是因为临时要上课。'
        unknown = '当初为什么想去，我不确定。'
        self.assertEqual(p.apply(json.dumps(dict(purpose=unknown, absence=answer))), answer + unknown)
        for swapped in ('我后来没去，是因为临时要上课。', '你后来没去，是因为上课了。',
                        '你不是没去，是因为临时要上课。', '你后来没去，是因为临时要上课。我记住了。'):
            result = p.apply(json.dumps(dict(purpose='你没说过要听鼓。', absence=swapped)))
            self.assertNotIn('听鼓', result)
            self.assertNotIn('记住', result)
            self.assertIn('你说过「' + a['content'] + '」', result)

    def test_reported_topic_and_moved_occasion_keep_their_roles(self):
        q = '你说赶路，是在想象还是看见了？我有提过具体时间吗？'
        self.assertEqual(plan_review(q, {'turns': [turn('到了。', '像赶路。')]}).guidance()['targets'],
                         ['assistant', 'user'])
        import json
        q = '夏天那场歌会，我当初为什么想去，后来为什么没去？'
        ar = {'turns': [], 'memory': [{'content': '夏天那场歌会，我想去，因为想听合唱。'}]}
        p = plan_review(q, ar)
        def response(text):
            return p.apply(json.dumps(dict(purpose=text, absence='你后来为什么没去，我不确定。')))
        for text in ('夏天那场歌会，你想去，是因为想听合唱。', '你想去夏天那场歌会，是因为想听合唱。'):
            self.assertTrue(response(text).startswith(text))
            self.assertNotIn('冬天', response(text.replace('夏天', '冬天')))

    def test_parallel_interpretations_do_not_lose_their_governing_speaker(self):
        from aetheria_m0.speech import subjects
        self.assertEqual(subjects('你说回来，是在写一个故事，还是觉得我回来了？我有提过回家吗？'),
                         ('assistant', 'user'))
        self.assertEqual(subjects('你说回来，是在写故事，还是我提过回家吗？'), ('user',))

    def test_pronouns_inside_alternatives_are_not_speech_acts(self):
        from aetheria_m0.speech import subjects
        for last in ('还是你觉得我去了', '或者我没去', '或是他参加了，还是你认为她去了'):
            q = '你说等车，是举例，' + last + '？我有提到车吗？'
            self.assertEqual(subjects(q), ('assistant', 'user'))
        self.assertEqual(subjects('你说等车，是举例，还是她提过车？'), ('third',))

    def test_mention_in_an_explanation_restores_the_visible_sentence(self):
        import json
        q = '你说不刺眼，是在说颜色，还是觉得我怕光？我有说过怕光吗？'
        def answer(prior, explanation='是在形容颜色。'):
            p = plan_review(q, {'turns': [turn('选个颜色。', prior)]})
            return p.apply(json.dumps(dict(source=prior, decision='stand',
                                           self='我说“不刺眼”' + explanation, owner='你没说过怕光。')))
        previous = '「茶白」。\n\n浅一些，等你回来再看，也不刺眼。'
        self.assertEqual(answer(previous), '我说“浅一些，等你回来再看，也不刺眼”是在形容颜色。你没说过怕光。')
        for bad in ('她说不刺眼。', '你说不刺眼。', '不刺眼吗？', '不刺眼。不刺眼。', '如果不刺眼。', '并不刺眼。',
                    '不刺眼才怪。', '我没说不刺眼。', '不是不刺眼。', '不刺眼。其实不对。'):
            self.assertEqual(answer(bad), '你没说过怕光。')
        self.assertEqual(answer(previous, '所以你怕光。'), '你没说过怕光。')

    def test_postposed_evaluation_binds_the_topic_before_judging_the_response(self):
        import json
        def render(user, prior='雨停了。伞还开着。', affect='我心里也慢慢亮起来了。', tail='我也喜欢。'):
            review = plan_review(user, {'turns': [turn('下雨了。', prior)]})
            draft = dict(voice='听你喜欢那句，' + affect, continuation=tail)
            return review.apply(json.dumps(draft))
        cue = '“伞还开着。”我喜欢你这句。'
        self.assertEqual(render(cue), '听你喜欢那句，我心里也慢慢亮起来了。我也喜欢。')
        self.assertEqual(render(cue, tail='那就坐一会儿。'), '听你喜欢那句，我心里也慢慢亮起来了。')
        for user in ('“伞还开着。”我不喜欢你这句。', '“伞收了。”我喜欢你这句。',
                     '他说“伞还开着。”我喜欢你这句。', cue + '才怪。'):
            self.assertNotIn('听你喜欢', render(user))
        for tail in ('我帮你记住了。', '我知道你肯定已经回去了。', '我也开心，因为你去了。'):
            self.assertNotIn(tail, render(cue, affect=tail))
        self.assertNotIn('听你喜欢', render(cue, '她说“伞还开着。”'))
