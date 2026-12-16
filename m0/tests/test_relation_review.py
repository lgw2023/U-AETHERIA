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
