import unittest

from aetheria_m0.fact_review import plan_review


def check(text, draft, *history, memory=()):
    archive = {'turns': [{'entries': [{'role': role, 'text': line}]} for role, line in history],
               'memory': [{'type': 'summary', 'content': s} for s in memory]}
    plan = plan_review(text, archive)
    return plan.apply(draft) if plan else draft


class SharingTests(unittest.TestCase):
    def test_no_implicit_earlier_event_or_unreported_action(self):
        q = '后来我又去了那个展馆，这次我进去了。'
        for extra in ('上回没进，这回推门了。', '上一次你只在外面。', '终于鼓起勇气进去了。',
                      '你上回没进去，这回是什么让你改主意的？', '推开门的时候闻到了什么？'):
            with self.subTest(extra=extra):
                self.assertNotEqual(check(q, extra), extra)
        self.assertEqual(check(q, '上次没去。里面怎么样？'), '里面怎么样？')

    def test_direction_and_evidence(self):
        q = '这次我又去了那个展馆。'
        reply = '上次你没进去。'
        source = '上次我没进去。'
        self.assertEqual(check(q, reply, ('user', source)), reply)
        self.assertEqual(check(q, reply, memory=[source]), reply)
        for role, previous in [('assistant', reply), ('user', '上次我进去了。'),
                               ('user', '上次我没进去吗？'), ('user', '上次他没进去。')]:
            with self.subTest(previous=previous):
                self.assertNotEqual(check(q, reply, (role, previous)), reply)
        self.assertNotEqual(check(q, reply, ('user', source), ('user', '说错了，上次我进去了。')), reply)

    def test_mixed_feelings_and_explicit_reason(self):
        q = '今天我把柜子里的旧东西整理完了。'
        for extra in ('你终于松了口气。', '舍不得吧。', '你是不是特别怀念那段日子？',
                      '是因为舍不得才留下的吧？', '看来你还是很在意。', '东西都归了位，肯定挺累的。'):
            self.assertNotEqual(check(q, extra), extra, extra)
        q = '今天整理完了，我挺开心，也有点难过。'
        self.assertEqual(check(q, '开心和难过可以同时在。'), '开心和难过可以同时在。')
        self.assertEqual(check('我因为舍不得才留着的。', '因为舍不得才留着。'), '因为舍不得才留着。')
        self.assertNotEqual(check('我留下了那张纸。', '难怪你舍不得。',
                                  ('user','我没有舍不得。')), '难怪你舍不得。')

    def test_keep_real_curiosity_and_separate_own_reaction(self):
        q = '刚才经过那个院子，我只在外面停了一会儿。'
        for safe in ('后来呢？', '我有点好奇，是什么让你停下来的？', '我喜欢你说的那个名字。',
                     '嗯。', '你看见什么了吗？', '那会儿感觉怎么样？', '我听着也有点开心。'):
            self.assertEqual(check(q, safe), safe)
        for bad in ('你看了看里面。', '里面还是老样子吗？', '你是为了看一眼才停下来的。'):
            self.assertNotEqual(check(q, bad), bad)
        self.assertEqual(check(q, '你一定很失落。后来呢？'), '后来呢？')
        self.assertEqual(check(q, '嗯。你肯定很开心。'), '嗯。')

    def test_stream_budget(self):
        for s in ('程序跑通了。','晚安。','分析一下我刚才的改动。','帮我写一段故事，我今天又去了那个院子。',
                  '如果我又去了那里。', '我还没决定。你觉得呢？','我去倒杯水。'):
            self.assertIsNone(plan_review(s, {}), s)

    def test_reported_progress_does_not_fill_surroundings(self):
        q = '挺开心的，也有点失落。'
        safe = '开心和失落可以同时在。'
        for invented in ('共事了那么久，最后一个同事也走了。', '一定是想起了许多往事吧。',
                         '这以后没人能陪你了。', '那一刻你心里自然就空了。'):
            self.assertEqual(check(q, safe + invented), safe)
        self.assertEqual(check(q, safe + '共事了那么久。这种默契靠时间才有。'), safe)
        self.assertEqual(check(q, safe + '我也喜欢这种坦率。'), safe + '我也喜欢这种坦率。')

    def test_prior_feeling_is_not_evidence_about_a_new_occasion(self):
        q = '这次我去了一趟。'
        for draft in ('你挺开心的。', '我觉得你舍不得。', '你其实不开心。'):
            self.assertNotEqual(check(q, draft, ('user', '上次我很开心也舍不得。')), draft)
        self.assertEqual(check('我今天不开心。', '你不开心。'), '你不开心。')
        self.assertNotEqual(check('我今天不开心。', '你很开心。'), '你很开心。')
        self.assertEqual(check('这回我进去了。', '嗯，这回走进去了。'), '嗯，这回走进去了。')

    def test_observation_and_motive(self):
        user = ('user', '其实我就看了一眼。')
        self.assertNotEqual(check('其实就看了眼门牌。', '想起不少事吧。'), '想起不少事吧。')
        q = '我停下来，是为了看门牌吗？'
        for bad in ('多半是另有原因。', '没错。', '那只是个由头。', '是想看看。'):
            self.assertNotEqual(check(q, bad, user), bad)
        safe = '看了不代表就是为了看它，原因我不知道。'
        self.assertEqual(check(q, safe, user), safe)
        answer = '是的，你说过。'
        self.assertEqual(check(q, answer, ('user', '我停下来是为了看门牌。')), answer)
        self.assertEqual(check('我停下来，是为了看门牌吗？你写个故事。', answer), answer)

    def test_partial_replacement_cannot_return_original_even_at_equal_length(self):
        q = '整整一周，今天总算修完了。'
        self.assertEqual(check(q, '我也替你高兴，你一定累坏了。'), '我也替你高兴。')
        self.assertEqual(check(q, '总算修完了，肯定松了口气。'), '总算修完了。')
        self.assertEqual(check(q, '总算修完了，肯定松了口气。后来呢？'), '总算修完了。后来呢？')
        self.assertNotIn('总算买好了', check(q, '总算买好了，肯定松了口气。'))

    def test_no_unreported_total_or_third_party(self):
        q = '今天我把设备带回来了。'
        for extra in ('所有东西都安顿好了。', '大家全知道了。', '材料都到位了。'):
            self.assertEqual(check(q, '嗯。' + extra), '嗯。')
        self.assertEqual(check('东西我都收好了。', '东西都收好了。'), '东西都收好了。')
        self.assertEqual(check('其实就看了眼牌子。', '看一眼也行。'), '看一眼也行。')
        self.assertNotEqual(check('我没看一眼。', '看一眼也行。'), '看一眼也行。')

    def test_recover_an_independent_open_question_after_a_bad_clause(self):
        q = '这回我又去了展馆，这次我进去了。'
        draft = '上回没去，推开门了。里面是什么样子，最先看到了什么？'
        self.assertEqual(check(q, draft), '里面是什么样子？')
        self.assertEqual(check('刚才我站在院子外面。', draft), '嗯。')
        self.assertEqual(check('这回我没有进去。', draft), '嗯。')
        self.assertEqual(check(q, '新展品怎么样，你摸了哪个？'), '嗯。')
        self.assertEqual(check(q, '你为什么终于鼓起勇气，先看了什么？'), '嗯。')
        self.assertEqual(check(q, '感觉怎么样，你是不是很开心？'), '感觉怎么样？')

    def test_do_not_conflate_a_response_to_language_with_witnessing_the_scene(self):
        q = '今天总算把手续办完了。'
        opening = '“总算”这两个字，听着就沉。'
        self.assertEqual(check(q, opening + '桌面还乱着吗？'), opening)
        self.assertEqual(check(q, opening), opening)
        self.assertNotEqual(check(q, '我听着你关上门。'), '我听着你关上门。')
        self.assertNotEqual(check(q, '家里还挤着吗？'), '家里还挤着吗？')
        self.assertEqual(check('今天我又看了一眼，灯还亮着。', '灯还亮着吗？'), '灯还亮着吗？')
        self.assertEqual(check(q, '你还有什么想说的吗？'), '你还有什么想说的吗？')

    def test_question_focus_does_not_license_a_premise(self):
        q = '刚才我路过那座体育馆。'
        for safe in ('以前去过吗？', '你以前来过这里吗？', '你累不累？', '你有没有去过？',
                     '我有点担心你太累。', '你开心吗？', '你是不是去过？', '我很好奇，你以前去过吗？'):
            self.assertEqual(check(q, safe), safe, safe)
        for bad in ('你以前来过这里。', '你上次来时也这么开心吗？', '你肯定累坏了。',
                    '以前来过对吧？', '你看完比赛后累不累？', '你每次都会提前到吧。',
                    '你把外套挂在了更衣室里。', '你上次也累吗？', '我担心你又累坏了。'):
            self.assertEqual(check(q, bad), '嗯。', bad)

    def test_change_of_state_and_independent_tail(self):
        q = '这次总算提交了。'
        self.assertEqual(check(q, '一块石头可算落地了。'), '嗯。')
        self.assertEqual(check(q, '你肯定累坏了。你累不累？'), '你累不累？')
        self.assertEqual(check(q, '你以前来过，你累不累？'), '你累不累？')
        self.assertEqual(check(q, '你一定很累。还这么累吗？'), '嗯。')
        self.assertEqual(check(q, '你以前来时，累不累？'), '嗯。')
        self.assertEqual(check(q, '你很累。我也替你高兴。'), '我也替你高兴。')
        self.assertEqual(check(q, '你很累。我觉得你做得对。'), '嗯。')
        self.assertEqual(check('今天我把手套放在了桌上。', '你把手套放在了桌上。'), '你把手套放在了桌上。')
        self.assertEqual(check('我以前每次都会早点去。', '你以前每次都会早点去。'), '你以前每次都会早点去。')

    def test_an_invitation_allows_curiosity_not_extra_facts(self):
        q = '我这次只翻到第三页。你有什么想问我的？'
        self.assertEqual(check(q, '第三页上是什么，让你看了多久？'), '第三页上是什么？')
        self.assertEqual(check(q, '你以前看过吗？'), '你以前看过吗？')
        self.assertEqual(check(q, '接下来是什么，让你看了多久？'), '嗯。')
        self.assertIsNone(plan_review('你有什么想问我的？', {}))
        self.assertIsNone(plan_review('我刚才去过吗？你有什么想问我的？', {}))

    def test_scope_of_temporal_question_and_following_assertion(self):
        q = '我刚才路过一片花田。'
        safe = '路过那儿的时候有人吗？'
        self.assertEqual(check(q, safe), safe)
        for other in ('我刚才没路过那片花田。', '这次我打算路过那片花田。', '我刚才在家。'):
            self.assertEqual(check(other, safe), '嗯。')
        self.assertEqual(check(q, '你以前来过，你很累，你累不累？'), '嗯。')
        self.assertEqual(check(q, '那里有什么？让你一直不走。'), '那里有什么？')
        self.assertEqual(check(q, '那里有什么？让你停下来了。'), '那里有什么？')
        self.assertEqual(check('没注意有没有下雨。其实我只抬头看了一眼。', '你看见了雨。'), '嗯。')
        self.assertEqual(check('我这次总算修好了。', '怕是没少耗时间。我也替你松了口气。'), '我也替你松了口气。')

    def test_observed_object_does_not_establish_its_state(self):
        q = '没留意有没有人。其实我只看了眼窗户。'
        for bad in ('窗户开着，外面很亮吧。', '窗户还关着呢。', '这个点应该有人在那儿吧。'):
            self.assertEqual(check(q, bad), '嗯。', bad)
        for safe in ('窗户开着吗？', '窗户是什么样子的？', '我有点好奇，那边有人吗？'):
            self.assertEqual(check(q, safe), safe)
        self.assertEqual(check(q, '窗户开着。你以前来过吗？'), '你以前来过吗？')
        self.assertEqual(check('我刚才看了一眼窗户，窗户开着。', '窗户开着。'), '窗户开着。')
        self.assertEqual(check('我刚才看了一眼窗户，窗户没开着。', '窗户开着。'), '嗯。')
        self.assertEqual(check('刚才我经过一条小路。', '那儿大概没人。有人吗？'), '有人吗？')
        self.assertEqual(check('我看了一眼灯。', '灯亮着。'), '嗯。')
        self.assertEqual(check('我只看了一眼门。', '我听着呢。'), '我听着呢。')

    def test_a_relative_clause_is_not_the_question_focus(self):
        q = '今天我又去了一次，这次进去了。'
        safe = '进去了感觉怎么样？'
        for tail in ('里面跟你原来在外面看到的样子像吗？', '跟你之前听到的一样吗？',
                     '你以前拍的那张照片还在吗？', '和你上次看到的一样吗？'):
            self.assertEqual(check(q, safe + tail), safe, tail)
        for genuine in ('你以前看到过吗？', '你之前有没有听到什么？', '跟你想的一样吗？'):
            self.assertEqual(check(q, genuine), genuine)
        relative = '和你上次看到的一样吗？'
        self.assertEqual(check(q, relative, ('user', '上次我看到了展板。')), relative)
        for role, prior in [('assistant', '上次看到了。'), ('user', '上次我没看到。'),
                            ('user', '上次我想看到。'), ('user', '上次他看到了。')]:
            self.assertEqual(check(q, relative, (role, prior)), '嗯。')
