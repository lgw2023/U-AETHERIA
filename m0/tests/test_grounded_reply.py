"""Only admitted text can anchor an embedded reply."""
import json
import unittest

from aetheria_m0.fact_review import plan_review
from m0.tests.test_expression_scope import history, speech


class GroundedReplyTests(unittest.TestCase):
    def test_stance_has_its_own_experiencer(self):
        user = '你在意的是有选择的余地。其实我这次也有点犹豫。'
        v = '我确实很在意“有选择的余地”这件事。'
        p = plan_review(user, dict(turns=[]))
        for raw in (v, speech(v), speech(v, '你肯定已经答应了。'), v + '你肯定已经答应了。'):
            self.assertEqual(p.apply(raw), v)
        for tail in ('其实是反话。', '只有你也这么想才算。', '但我收回。', '如果你也在意。'):
            self.assertNotIn(v, p.apply(speech(v, tail)))
        for q in ('你不在意的是有选择的余地。', '如果你在意的是有选择的余地。', '他说你在意的是有选择的余地。'):
            shifted = plan_review(q + '其实我这次也有点犹豫。', dict(turns=[]))
            if shifted:
                self.assertNotIn(v, shifted.apply(speech(v)))

    def test_mention_of_relayed_words_is_not_a_witness_claim(self):
        v = '听到“又问了一遍”这句，我心里稍微松了一点。'
        q = '后来店员说，她又问了一遍。我也不知道真假。'
        p = plan_review(q, dict(turns=[]))
        for tail in ('', '她肯定已经回来了。', '到底是真是假，我没法确认；不过她肯定已经回来了。'):
            self.assertTrue(p.apply(speech(v, tail)).startswith(v))
        for other in ('没又问了一遍', '想再问一遍', '又问了一遍才怪', '可能又问了一遍'):
            changed = plan_review(q.replace('又问了一遍', other), dict(turns=[]))
            self.assertNotIn(v, changed.apply(speech(v)))
        for bad in ('她亲口告诉我', '我亲眼看见', '你说过'):
            self.assertNotIn('又问了一遍', p.apply(speech(v.replace('听到', bad))))

    def test_only_negation_of_the_reaction_retracts_it(self):
        q = '我喜欢“夜航”。你说窗外，是在想象还是认为我看见了海？我跟你说过我住在哪里吗？'
        p = plan_review(q, history('给小船起个名字吧。', '我想叫它“夜航”。'))
        self.assertEqual(p.guidance()['targets'], ['assistant', 'user'])
        v = '我读了心里挺高兴。'
        owner = '你没跟我说过住在哪里。'
        def send(explanation, voice=v):
            return p.apply(json.dumps(dict(reference=p.guidance()['reference'], decision='stand',
                                           owner=owner, self=explanation, voice=voice)))
        body = '这是想象，并不是在判断你实际看见了什么。'
        self.assertEqual(send(body), v + body + owner)
        for wrong in ('我也喜欢这个说法，昨天你来过。', '我很高兴，如果你也喜欢。'):
            self.assertNotIn('我', send(body, wrong).split(body)[0])
        for change in ('并不是在说我很高兴。', '其实不高兴。', '才怪。'):
            self.assertNotIn(v, send(change))

    def test_correction_keeps_the_denial_not_a_simulated_literal(self):
        q = '你刚才说看过名单，真看过吗？我只是转述了大概吧。'
        said = '我只看过你说的“报名名单”，具体要求我不知道。'
        ar = history('组长发了名单。', said)
        p = plan_review(q, ar)
        denial = '没有，我并没看过名单'
        correction = '说“看过”是我说过头了。'
        draft = denial + '，只听了你转述“组长已经发了名单”。' + correction
        self.assertEqual(p.apply(draft), denial + '。' + correction)
        for other in ('我没看过名单。', '你看过名单。', '你说我看过名单。', '要是我看过名单就好了。', '我看过名单吗？'):
            self.assertNotIn(correction, plan_review(q, history('发了名单。', other)).apply(draft))
        self.assertNotIn(correction, p.apply(draft + '刚才是反话。'))

    def test_praise_object_can_survive_an_unverified_elaboration(self):
        from m0.tests.test_personal_voice import duet
        v = '我挺喜欢这个说法'
        self.assertTrue(duet()(v + '，想起来有点得意。').startswith(v + '。'))
        for tail in ('，如果你也喜欢。', '，才怪。', '，但其实并不喜欢。', '，除非你反对。'):
            self.assertNotIn(v, duet()(v + tail))
        self.assertNotIn(v, duet()(v + '，我知道了。', '我收回。'))

    def test_later_reaction_need_not_borrow_a_claim_from_a_lost_sentence(self):
        p = plan_review('我刚才以为火车来了，结果只是风。', dict(turns=[]))
        v = '我也跟着紧张了一下'
        self.assertEqual(p.apply('原来那不是火车，是风。' + v + '，以为真要出发了。'), v + '。')
        for bad in ('他也跟着紧张了一下', '我也跟着走了一段', '我看见你紧张了'):
            self.assertNotIn(bad, p.apply('原来那不是火车，是风。' + bad + '，以为真要出发了。'))

    def test_contrast_preserves_both_targets_and_the_literal_inside_an_analogy(self):
        q = '我喜欢“借住”。不过你是给花盆编了个旅馆，还是觉得它真是旅馆？我提过旅馆吗？'
        def answer(previous):
            p = plan_review(q, history('窗边的花盆里住了一只蜗牛。', previous))
            self.assertEqual(p.guidance()['targets'], ['assistant', 'user'])
            return p.apply(json.dumps(dict(source=previous, decision='stand', owner='你没提过旅馆。',
                                           self='这句话把花盆比作“借住”的旅馆，是打比方，并没有说真有旅馆。')))
        self.assertIn('打比方', answer('花盆就成了“借住”的旅馆。'))
        self.assertNotIn('打比方', answer('你说花盆就成了“借住”的旅馆。'))

    def test_report_a_hypothesis_without_deciding_whether_it_happened(self):
        q = '这是真的发生过吗？我刚才说的是哪种情况？'
        h = '也许对面还在排练'
        def read(line, quote=h):
            p = plan_review(q, history(line, '对面还在排练。'))
            return p.apply('没发生过。你刚才说的是“' + quote + '”，那是假设；我把“他们还在排练”当真了。')
        self.assertEqual(read('刚听见有响声。可' + h + '呢，你觉得呢？'), '你刚才说的是“' + h + '”，那是假设。')
        for shift in ('小唐说', '我不同意', '假如', '我不认为', '他们猜'):
            self.assertNotIn(h, read(shift + h + '。'))
        self.assertNotIn('对面还在排练', read(h + '。', h[2:]))
        self.assertNotIn(h, read(h + '才怪。'))

    def test_an_open_question_about_the_goal_cannot_import_its_own_example(self):
        p = plan_review('春天那场陶艺展，我想去，是因为想看一只青花瓷碗。', dict(turns=[]))
        first = '我想知道，青花瓷碗在你心里是什么样子的'
        self.assertEqual(p.apply(speech(first + '——是上次你买的那只，还是别的什么。')), first + '。')
        for obj in ('花瓷碗', '青花瓷盘', '你买的青花瓷碗'):
            self.assertNotIn(obj, p.apply(speech(first.replace('青花瓷碗', obj) + '。')))
        self.assertNotIn(first, p.apply(speech(first + '——才怪。')))

    def test_beneficiary_does_not_own_the_experience(self):
        q = '新车到了。我其实有点开心，盼这个颜色盼了很久。'
        def respond(first, more=''):
            return plan_review(q, dict(turns=[])).apply(speech(first, more))
        v = '我听着也替你高兴'
        self.assertEqual(respond(v + '，盼了那么久。', '你昨天开车回来了。'), v + '，盼了那么久。')
        self.assertNotIn('等了那么久', respond(v + '，等了那么久。'))
        for added in ('才怪。', '要是你也这么想。', '其实我收回。'):
            self.assertNotIn(v, respond(v + '。', added))
        for bad in ('我看见你开心。', '我知道你替我高兴。', '我听她说你很开心。'):
            self.assertNotIn(bad, respond(bad))

    def test_illustration_answers_both_speakers(self):
        q = '我喜欢“雨夜”。你说微甜，是举例还是尝过了？我有告诉你味道吗？'
        def check(line, detail):
            p = plan_review(q, history('给这瓶汽水起个名字吧。', line))
            self.assertEqual(p.guidance()['targets'], ['assistant', 'user'])
            return p.apply(json.dumps(dict(source=line,decision='stand',owner='你没告诉我味道。',self=detail)))
        line = '叫“雨夜”。说说它是什么味道——微甜、微酸，或者很淡。'
        detail = '“微甜”只是给雨夜举的例子，是想象出来的可能性。'
        self.assertEqual(check(line, detail), detail + '你没告诉我味道。')
        for bad in ('叫“雨夜”。我尝过了，微甜。', '叫“雨夜”。微酸、微苦，或者很淡。'):
            self.assertNotIn('微甜', check(bad, detail))

    def test_subjective_assessment_depends_on_the_kept_preference(self):
        q = '我有点失落。第二件是新的，不过我选第一件，袖口磨毛了。'
        first = '我也喜欢你选第一件。'
        more = '第一件袖口磨毛了——款式新不新我倒没那么在意。'
        def answer(v, tail):
            return plan_review(q, dict(turns=[])).apply(speech(v, tail))
        self.assertEqual(answer(first, more), first + '款式新不新我倒没那么在意。')
        self.assertNotIn('不新', answer(first, '如果你明天才回来——款式新不新我倒没那么在意。'))

    def test_completed_reading_is_a_present_reaction_not_a_visit(self):
        from aetheria_m0.meaning import present_feeling
        self.assertTrue(present_feeling('我听完有点开心。'))
        self.assertTrue(present_feeling('我读完有点高兴。'))
        self.assertFalse(present_feeling('我听完音乐会有点开心。'))

    def test_feedback_can_end_in_a_question_about_an_earlier_choice(self):
        q = '我不同意“哪有那么好”。你还记得为什么改了主意吗？'
        prior = '茶壶装不下，所以我改选杯子。'
        def prompt(line):
            ar = history('你想选哪个？', line)
            ar['turns'] += history('杯子挺好。', '哪有那么好。')['turns']
            return plan_review(q, ar)
        plan = prompt(prior)
        self.assertEqual(plan.guidance().get('rationale'), 0)
        answer = '我当时说的是“' + prior + '”'
        self.assertEqual(plan.apply(answer), answer)
        self.assertNotIn('改选盘子', plan.apply(answer.replace('杯子', '盘子')))
        for bad in ('我没说过。', '如果' + prior, '他说' + prior, '你说' + prior,
                    '“' + prior + '”', prior + '刚才是反话。', prior + '后来又换回来了。', prior + prior):
            self.assertNotIn('rationale', prompt(bad).guidance())

    def test_exact_reason_is_independent_of_an_unsourced_gloss(self):
        line = '天黑得快，所以我改走大路。'
        ar = history('走哪条？', line)
        ar['turns'] += history('后来呢？', '我忘了。')['turns']
        p = plan_review('我不同意“忘了”。你还记得为什么换路吗？', ar)
        quote = '当时的理由是：“' + line + '”'
        for before, after in (('以前我走过那里。', ''), ('', '我刚看过路牌。')):
            self.assertEqual(p.apply(before + quote + after), quote)
        for negative in ('他说', '不是', '如果'):
            self.assertNotIn(line, p.apply(negative + quote))

    def test_the_wording_of_an_explicitly_attributed_invitation(self):
        line = '小南那句“来听歌，车我开”听着挺暖的'
        def hear(name, words, draft=line):
            q = '上周' + name + '叫我去，原话是“' + words + '”。我当时没去。'
            return plan_review(q, dict(turns=[])).apply(speech(draft + '，好像路都变短了。'))
        self.assertEqual(hear('小南', '来听歌，车我开'), line + '。')
        self.assertNotIn(line, hear('小北', '来听歌，车我开'))
        self.assertNotIn(line, hear('小南', '来听歌，车他开'))

    def test_curiosity_keeps_the_descriptor_but_does_not_assert_a_past_action(self):
        q = '我刚捡到一张卡片。正面是只特别威风的熊，我差点扔了。'
        p = plan_review(q, dict(turns=[]))
        line = '我有点好奇那只威风的熊摆了什么姿势。'
        self.assertEqual(p.apply(speech(line)), line)
        for other in ('那只悲伤的熊', '那只威风的猫', '你昨天买的熊'):
            bad = line.replace('那只威风的熊', other)
            self.assertNotIn(bad, p.apply(speech(bad)))

    def test_focus_can_precede_the_author_or_contain_a_time_adjunct(self):
        ar = history('写句广告。', '我叫它“明日来信”。')
        for opening in ('那封信是你现编的还是以为我收到过', '你刚才是在编故事，还是觉得我写信了'):
            q = '我喜欢“明日来信”。' + opening + '？我有提过信吗？'
            self.assertEqual(plan_review(q, ar).guidance()['targets'], ['assistant', 'user'])
