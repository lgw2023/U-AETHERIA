import json
import unittest

from aetheria_m0.fact_review import plan_review


def deliver(question, draft, *pairs):
    context = dict(turns=[dict(entries=[dict(role='user', text=q), dict(role='assistant', text=a)])
                          for q, a in pairs])
    review = plan_review(question, context)
    return review.apply(draft) if review else draft


def packet(first, rest=''):
    return json.dumps(dict(voice=first, continuation=rest), ensure_ascii=False)


class RelationReviewTests(unittest.TestCase):
    def test_listener_cannot_supply_the_assistants_missing_words(self):
        q = '我今天把两张底片送人了。我还以为你说的归宿，是放在一起。'
        line = '我说的归宿确实是放在一起。'
        for earlier in ('嗯。', '你说的“归宿”是什么意思？', '你觉得有归宿吗？'):
            self.assertNotIn('我说的归宿', deliver(q, packet(line), ('归宿', earlier)))
        self.assertEqual(line, deliver(q, packet(line), ('你选什么？', '放在一起才是它的归宿。')))

    def test_unrelated_use_or_later_echo_does_not_create_a_prior_position(self):
        past = [('开店吗？', '太完整的东西不好。'), ('号和布呢？', '我不确定。'),
                ('你说完整那一下我挺喜欢。', '要是同一把，难怪我想到“完整”。')]
        q = '我还以为你说的完整，是号和布一起走。'
        self.assertNotIn('我说的完整', deliver(q, '我说的完整确实是号和布一起走。', *past))
        self.assertNotIn('先前说', deliver('你要吗？', '先前说“号和布一起走才算完整”，那是我的想法。',
                                        *past, (q, '我不确定。')))

    def test_attention_to_one_complete_utterance_with_its_own_speaker(self):
        line = '我更在意你妹妹那句“我想自己来”。'
        for source in ('我妹妹说', '表演的是我妹妹，她跟我说过，'):
            q = '我今天回来了。'+source+'“先别动手，我想自己来。”'
            self.assertEqual(deliver(q, packet(line, '你从小就盼着这一天了。')), line)
            self.assertNotIn(line, deliver(q, packet(line, '我收回。')))
        for source in ('我哥哥说', '我妹妹没说', '我妹妹想让我说', '假如我妹妹说', '我妹妹以为我说'):
            self.assertNotIn(line, deliver('我今天回来了。'+source+'“我想自己来”。', line))
        self.assertNotIn(line, deliver('我今天回来了。我妹妹说“别以为我想自己来”。', packet(line)))

    def test_open_evaluation_requires_both_its_premise_and_topic(self):
        pair = ('我总爱等最后一个音。', '是什么音？')
        question = '你头一次知道这件事，会不会觉得那个音忽然重了一点？'
        for intro in ('我今天回来了。朋友说有人一直等我，', '我今天回来了。'):
            q = intro+'我头一次知道。'
            self.assertEqual(deliver(q, packet('原来朋友早就答应你了。', question), pair), question)
            for bad in (question.replace('音', '约定'), question.replace('你头', '她头'),
                        question.replace('音', '音让哥哥哭了'), question.replace('会不会', '一定')):
                self.assertNotIn(bad, deliver(q, packet('原来朋友早就答应你了。', bad), pair))
            self.assertNotIn(question, deliver(q.replace('我头','我不是头'), packet('我说反话。',question), pair))

    def test_an_ordering_question_cannot_establish_an_actor_or_sequence(self):
        work = ('今天我焊了个铁架。', '焊完了？')
        visual = '上面是小周装的轮子。'
        draft = '这下它就能动了。小周是在我焊完之后才装上去的吗？'
        self.assertEqual(deliver(visual, draft, work), '这下它就能动了。')
        correction = '架子明明是我焊的。'
        answer = '对，是你焊的。小周装轮子也是在你焊完之后。'
        self.assertEqual(deliver(correction, answer, work, (visual, draft)), '对，是你焊的。')
        confirmed = '小周就是在我焊完之后装的。'
        self.assertEqual(deliver(confirmed, answer, work, (visual, draft)), answer)

    def test_omission_preserves_the_interval_and_its_governor(self):
        q = '你怎么看？'
        event = ('我拉了三年小提琴。', '我在听。')
        self.assertEqual(deliver(q, '拉了三年小提琴。', event), '拉了三年小提琴。')
        for bad in ('拉了五年小提琴。','拉了三年大提琴。','你师兄拉了三年小提琴。'):
            self.assertNotEqual(deliver(q, bad, event), bad)

    def test_entrusted_transfer_does_not_imply_possession_or_sale(self):
        handed = '哥哥托我把两张邮票给表妹，我还没出门。'
        good = '哥哥托你把两张邮票给表妹。'
        for line in ('邮票在你手里。', '你手里有两张邮票。', good.replace('给', '卖给')):
            self.assertNotEqual(deliver('怎么回事？', line, (handed,'嗯。')), line)
        self.assertEqual(deliver('怎么回事？', good, (handed,'嗯。')), good)

    def test_quoted_material_is_an_object_of_choice_not_a_fact(self):
        q = '我今天回来了。姐姐说“海浪睡着了”。我想把这段剪短。'
        for first in ('我想保留“海浪睡着了”。','我觉得，剪不剪都该留着“海浪睡着了”这一句。'):
            self.assertEqual(deliver(q, packet(first, '你从小就盼着这一天了。')), first)
            for bad in (first.replace('睡着了','醒了'), first.replace('“','弟弟说过的“')):
                self.assertNotIn(bad, deliver(q, packet(bad)))
            self.assertNotIn(first, deliver(q, packet(first, '我说的是反话。')))

    def test_elided_agent_does_not_become_the_assistant(self):
        source = '我拿了个凳子，搭了个架子。'
        answer = '扶手是在我搭完之后才安上去的吗？'
        self.assertNotEqual(deliver('是小李安的扶手。', answer, (source,'稳吗？')), answer)

    def test_open_alternatives_bind_classified_object_its_use_and_recipient(self):
        first = ('今天我送出去了一把刷子。', '你送给谁了？')
        q = '买家是我哥。我从前拿旧刷子给他刷鞋。我今天带了一把给他。'
        question = '那把刷子后来是拿去刷鞋了，还是你哥就那么收下了？'
        raw = packet('你们家肯定一直这样。', question)
        self.assertEqual(deliver(q, raw, first), question)
        for changed in ('我姐','邻居','我朋友'):
            self.assertNotIn(question, deliver(q.replace('我哥', changed), raw, first))
        for changed in (question.replace('刷鞋','洗衣'),question.replace('刷子','扇子'),
                        question.replace('收下','又收下'),question.replace('？','。')):
            self.assertNotIn(changed, deliver(q, packet('你们家肯定一直这样。', changed), first))
        for changed in (q.replace('一把','一双'),q.replace('带了','没带'), q.replace('带了','想带')):
            self.assertNotIn(question, deliver(changed, question, first))

    def test_identity_stays_on_the_compared_dimension(self):
        q = '我和姐姐各订了一辆车，刚核对完日期，一天都没差。'
        same = '你们订到了同一辆车。'
        self.assertNotEqual(deliver(q, same), same)
        explicit = '我和姐姐各订了一辆车，刚发现订到了同一辆车。'
        self.assertEqual(deliver(explicit, same), same)

    def test_prohibition_cannot_lose_its_restriction_in_a_question(self):
        context = ('我哥哥说“别提前开门”。', '好。')
        q = '我还是有点担心，你觉得呢？'
        wrong = '他不是让你别开门吗？'
        self.assertNotEqual(deliver(q, wrong, context), wrong)
        right = wrong.replace('别开门','别提前开门')
        self.assertEqual(deliver(q, right, context), right)

    def test_recipient_and_count_follow_the_object_across_word_order(self):
        q = '我今天把三盒彩笔寄给了舅舅。'
        line = '你今天给舅舅寄了三盒彩笔，我挺高兴。'
        self.assertEqual(deliver(q, packet(line)), line)
        for other in (q.replace('三', '四'), q.replace('舅舅', '阿姨'), q.replace('寄', '卖'),
                      q.replace('我今天','他今天'),q.replace('把','想把'),q.replace('把','没把')):
            self.assertNotIn('寄了三盒彩笔', deliver(other, line))

    def test_an_unprompted_retrospective_claim_still_needs_the_delivered_text(self):
        reply = '我说的归宿是回到故乡。'
        for prior in ('嗯。','我不确定。','我不知道。'):
            self.assertNotEqual(deliver('你刚才指的是什么？', reply, ('问路。',prior)),reply)

    def test_unrelated_follow_up_is_not_evidence_of_an_attitude(self):
        line = '我想留着“水下的星星”。'
        q = '今天我回来了。她给书起名叫“水下的星星”。'
        for tail in ('才怪。','这是反话。','我收回。'):
            self.assertNotIn(line, deliver(q,packet(line,tail)))


class RelativeTests(unittest.TestCase):
    def test_known_actor_and_classified_object_in_an_emotional_response(self):
        q='我今天在店里。那位客人等他的朋友。他又跟我要了张地图。'
        first='那位客人多要的那张地图，我听着心里发紧。'
        self.assertEqual(deliver(q, packet(first)), '我听着心里发紧。')
        for replacement in ('她又跟我要了张地图', '他跟我要了张地图', '他没跟我要地图',
                            '他又跟我要了两张地图','他又跟我借了张地图','他又跟我要了张邮票',
                            '他又跟她要了张地图','他又跟我要了一百张地图'):
            self.assertNotIn('我听着心里发紧', deliver(q.replace('他又跟我要了张地图',replacement), packet(first)))
        self.assertNotIn('发紧', deliver(q, packet(first, '我收回。')))
        from dataclasses import replace
        from aetheria_m0.relation_review import Relative
        *lead, act = plan_review(q, {}).sources.sources
        query = replace(act, limits=act.limits + ('疑问',))
        self.assertFalse(list(Relative.derive([*lead, query])))

    def test_prospective_or_queried_request_cannot_become_past_even_in_plain_speech(self):
        line = '那位客人多要的那张地图，我听着心里发紧。'
        for closing in ('他想跟我要张地图。', '他又跟我要了张地图吗？', '他明天向我要张地图。'):
            q = '我今天在店里。那位客人等他的朋友。' + closing
            self.assertNotIn('多要的那张地图', deliver(q, line))

    def test_source_argument_must_still_match_when_the_subject_is_dropped(self):
        q='今天我到了车站。我又买了一本杂志。'
        first='你又买的那本杂志，我听着有点舍不得。'
        self.assertEqual(deliver(q, packet(first, '你从小就盼着这一天了。')),first)
        for other in ('我又卖了一本杂志','哥哥又买了一本杂志','我又买了一本画册','我买了一本杂志'):
            self.assertNotIn(first,deliver(q.replace('我又买了一本杂志',other),packet(first)))

    def test_only_combine_a_complete_reaction_with_an_independently_supported_tail(self):
        q='我今天去了山上。那姑娘等她朋友。她又跟我要了双手套。'
        v='那姑娘多要的那双手套，我听着心里发紧。'
        for w in ('我有点难过。', '我也很高兴。'):
            self.assertEqual(deliver(q, packet(v,w)), '我听着心里发紧。'+w)
        for w in ('我这是反话。', '我收回。','才怪。'):
            self.assertNotIn('发紧', deliver(q, packet(v,w)))

    def test_unique_argument_required(self):
        a='那姑娘多要的那双手套，我听着心里发紧。'
        for prior in ('那姑娘等她朋友。另一位姑娘在门口。','那姑娘等她朋友。她妹妹进门了。',
                      '那姑娘在等车。','那姑娘等她朋友。小张说'):
            q='我今天到了。'+prior+'她又跟我要了双手套。'
            self.assertNotIn('发紧', deliver(q, packet(a)))


class ContinuityTests(unittest.TestCase):
    def test_reports_on_either_side_of_a_quote_require_an_assistant_witness(self):
        q = '这明明是我刻的，你也刻了？'
        for past, gloss in [('我刻完了。', '我刻完'), ('我选了左边。', '左边')]:
            for response in (f'我给说成了“{gloss}”。', f'那句“{gloss}”是我自己添的。'):
                for prior in ('嗯。', '我不确定。', '我还在听。'):
                    self.assertNotIn(gloss, deliver(q, response, ('印章', prior)))
                self.assertEqual(deliver(q, response, ('印章', past)), response)

    def test_alleged_gloss_does_not_attest_itself_one_turn_later(self):
        turns = [('俩人各买了一本。', '我不确定。'), ('你说同一本？', '我不确定当时的原话。')]
        reply = '“同一本”是我自己添的，你们一人一本。'
        self.assertNotIn('同一本', deliver('一本大，一本小。你猜猜谁买的？', reply, *turns))
        self.assertEqual(deliver('怎么讲？', '“同一本”是你说的。', *turns), '“同一本”是你说的。')

    def test_perspective_must_keep_subject_scope_and_explicitly_shared_predicate(self):
        first = '我要是你，这会儿也得窝火。'
        rest = '你从小就没等到过他。'
        q = '我今天白等了半天。他刚说已经走了。我有点窝火。'
        self.assertEqual(deliver(q, packet(first, rest)), first)
        for tail in ('才怪。', '我收回。', '如果你还没出发。', '这句是反话。'):
            self.assertNotIn(first, deliver(q, packet(first, tail)))
        for state in ('他有点窝火。', '我不窝火。', '我有点窝火吗？', '他说“我有点窝火”。'):
            altered = q.replace('我有点窝火。', state)
            self.assertNotIn(first, deliver(altered, first + rest))
