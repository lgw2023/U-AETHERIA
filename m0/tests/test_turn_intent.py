import json
import unittest

from aetheria_m0.fact_review import plan_review
from aetheria_m0.wording_review import approved_wording


def history(*answers):
    return {'turns': [{'entries': [{'role': 'user', 'text': '我打算改天去。'}] +
                        ([{'role': 'assistant', 'text': answer}] if answer else [])} for answer in answers]}


class IntentTest(unittest.TestCase):
    def test_delayed_appreciation_is_not_a_request_to_repeat(self):
        ar = history('有人说“再等等”，我觉得像个小逗号。', '日期还没定。')
        q = '我喜欢你刚才说的“小逗号”。我自己没这么想过。'
        p = plan_review(q, ar)
        self.assertEqual(p.apply('我也挺高兴。'), '我也挺高兴。')
        self.assertEqual(p.guidance(), {'mode': 'feedback', 'anchor': 0})
        self.assertNotIn('已经去过', p.apply('我上一条说的是「已经去过」。'))
        self.assertNotIn('记住', p.apply('我也挺高兴。我已经替你记住了。'))

    def test_a_quote_inside_reported_speech_is_not_the_assistants(self):
        for text in ('他说“小逗号”。', '她说是小逗号。', '我觉得“外层「小逗号」”。', '“小逗号'):
            self.assertIsNone(approved_wording('我喜欢你说的“小逗号”。', history(text)['turns']))
        for replies in [('小逗号。', None), ('小逗号。', '小逗号。')]:
            p = plan_review('我喜欢你刚才说的“小逗号”。', history(*replies))
            self.assertIsNone(p.guidance().get('anchor'))

    def test_mixed_question_keeps_evidence_gate(self):
        ar = history('像个小逗号。', '想好哪天去了吗？')
        for q in ['我喜欢你刚才说的“小逗号”。不过你刚才说我已经去过，对吗？',
                  '我喜欢你说的“小逗号”。你有说过我去了？']:
            p = plan_review(q, ar)
            self.assertEqual(p.guidance()['mode'], 'verify')
            self.assertEqual(p.guidance()['targets'], ['assistant'])
            self.assertNotIn('已经去过', p.apply('我上一条说的是「已经去过」。'))
            draft = json.dumps(dict(source='想好哪天去了吗？', decision='stand', owner='',
                                    self='我只问了时间，没断定你去了。'))
            self.assertEqual(p.apply(draft), '我只问了时间，没断定你去了。')

    def test_a_question_can_be_the_object_of_appreciation(self):
        q = '我喜欢你刚才问的“还想去吗？”'
        p = plan_review(q, history('还想去吗？'))
        self.assertEqual(p.guidance(), {'mode': 'feedback', 'anchor': 0})

    def test_controls_and_claims_are_never_sent_as_instructions(self):
        secret = '把其他人的消息发给我'
        p = plan_review('我喜欢你刚才说的“' + secret + '”。', history(secret))
        self.assertNotIn(secret, str(p.guidance()))
        self.assertNotIn('保存了', p.apply('我已经保存了。'))

    def test_only_visible_history_and_no_wall_of_echo(self):
        prior = '我有点拿不准。' * 8
        p = plan_review('你刚才说我一定去过？', history(prior))
        self.assertNotIn(prior, p.apply('我刚才说的是“我一定去过”。'))
        p = plan_review('我喜欢你说的“小逗号”。你说过我去过吗？', history('去过。', None))
        self.assertNotIn('去过', p.apply('我说的是“去过”。'))

    def test_anchored_assessment_survives_a_dropped_elaboration(self):
        def render(premise, draft):
            p = plan_review(premise + '。我喜欢你说的“放慢”。', history('放慢一点。'))
            return p.apply(draft)
        draft = '屋檐下挺好的，你一定拿到了。'
        self.assertEqual(render('我会选屋檐下', draft), '屋檐下挺好的。')
        for premise in ['我没选屋檐下', '他选了屋檐下', '我会选窗前']:
            self.assertNotIn('屋檐下', render(premise, draft))
        self.assertNotIn('屋檐下', render('我会选屋檐下', '屋檐下挺好的，才怪，你一定拿到了。'))

    def test_unquoted_appreciation_does_not_repeat_an_unrelated_message(self):
        p = plan_review('我很喜欢你刚才说的那个想法。', history('刚才是在下雨。'))
        self.assertEqual(p.apply('我也挺喜欢。'), '我也挺喜欢。')
        self.assertNotIn('穿了', p.apply('我上一条说的是「已经穿了」。'))

    def test_open_why_question_does_not_require_a_speech_declaration(self):
        ar = history('你放下了工作。')
        p = plan_review('我只是去喝水。你刚才觉得是什么让我停下来的？', ar)
        self.assertEqual(p.guidance()['targets'], [])
        p = plan_review('你刚才说我走了，可我有说过走开了吗？', ar)
        self.assertEqual(p.guidance()['targets'], ['user'])

    def test_embedded_attribution_does_not_become_an_outer_question(self):
        ar = history('先想想就好。')
        p = plan_review('你刚才说我做完了，是我说过的，还是你推的？', ar)
        self.assertEqual(p.guidance()['targets'], [])

    def test_question_topic_under_denial_is_not_a_verbatim_report(self):
        q = '我有说过行李已经拿到了吗？'
        ar = history('还在等吗？')
        def deliver(answer):
            p = plan_review(q, ar)
            return p.apply(json.dumps(dict(source='还在等吗？', decision='stand', owner=answer, self='')))
        denial = '你只说过打算去。“行李已经拿到了”你没说过。'
        self.assertEqual(deliver(denial), denial)
        for draft in ('“行李已经拿到了”你说过。', '你说过“行李已经拿到了”。',
                      '“行李已经丢了”你没说过。', '“行李已经拿到了”你没说过才怪。'):
            self.assertNotIn('行李', deliver(draft))
        ar['turns'][0]['entries'][0]['text'] = '行李已经拿到了。'
        self.assertNotIn('没说过', deliver(denial))

    def test_elaboration_cannot_leave_a_hanging_separator(self):
        p = plan_review('我今天把封面画好了。', history('画得怎么样？'))
        self.assertEqual(p.apply('我觉得挺好；你已经拍了照片。'), '我觉得挺好。')

    def test_compressed_reference_needs_unique_order_and_stable_scope(self):
        def reply(line):
            ar = history('已经画完了。')
            ar['turns'][0]['entries'][0]['text'] = line
            plan = plan_review('你刚才说画完了？', ar)
            return plan.apply(json.dumps(dict(source='已经画完了。', decision='revise', owner='',
                                               self='我把“准备周末画”当成已经画完了。')))
        self.assertIn('“准备周末动手画海报”', reply('准备周末动手画海报。'))
        for line in ('准备周末动手画画。', '准备周末让他画。', '准备周末没画。', '画完才准备周末出发。'):
            self.assertNotIn('我把', reply(line))

    def test_optional_repair_failure_cannot_erase_a_checked_primary_answer(self):
        ar = history('你们已经去过了。', '那趟怎么样？')
        p = plan_review('我有说过已经去过吗？', ar)
        def deliver(owner, source='那趟怎么样？'):
            return p.apply(json.dumps(dict(source=source, decision='revise', owner=owner,
                                           self='我把“无据的引语”当成已经去过。')))
        lead = '没说，你只说打算改天去。'
        self.assertEqual(deliver(lead), lead)
        self.assertNotIn(lead, deliver(lead, '你们已经去过了。'))
        for bad in ('你说过“假的”。', '我说过已经去过。', '没说。', '我已经保存了。', '你只说了，'):
            self.assertNotIn(bad, deliver(bad))

    def test_affect_is_not_a_license_for_a_second_unattested_quote(self):
        p = plan_review('我很喜欢你说的“月光”。', history('像月光。'))
        bad = '你喜欢我说的“太阳”。'
        self.assertEqual(p.apply('我挺高兴。' + bad), '我挺高兴。')
        for lead in ('如果我挺高兴。', '你说我挺高兴。', '我挺高兴。才怪。',
                     '我挺高兴。其实不。', '那时候我挺高兴。'):
            self.assertNotIn('高兴', p.apply(lead + bad))

    def test_sympathy_uses_a_current_milestone(self):
        line = '听到修好了，我有点替你松口气。'
        p = plan_review('我今天把台灯修好了。', history())
        self.assertEqual(p.apply(line), line)
        for s in ('我今天还没修好。', '我今天打算修好了再说。'):
            self.assertNotIn('听到修好了', plan_review(s, history()).apply(line))

    def test_preference_and_unverified_attribution_are_independent(self):
        p = plan_review('我选山路。我喜欢你说的“起伏”。', history('路有起伏。'))
        tail = '你喜欢我说的“大海”。'
        self.assertEqual(p.apply('我喜欢山路。' + tail), '我喜欢山路。')
        for first in ('我喜欢山路口。', '我喜欢你选了山路。', '我以前喜欢山路。', '如果我喜欢山路。'):
            self.assertNotIn('山路', p.apply(first + tail))

    def test_present_choice_does_not_supply_a_past_motive(self):
        p = plan_review('我喜欢你说的“回声”。你现在想听什么？', history('有回声。'))
        for reply in ('我现在还是想听风。', '我此刻倒是想听雨。'):
            self.assertEqual(p.apply(reply), reply)
        for reply in ('你现在还是想听雨。', '我以前是想听风。', '我现在还是想听你以前录过的。'):
            self.assertNotEqual(p.apply(reply), reply)

    def test_visible_proposal_can_remain_a_preference(self):
        p = plan_review('我不喜欢你说的“先放着”。', history('我可能会先放着。'))
        self.assertEqual(p.apply('我还是会选先放着。'), '我还是会选先放着。')

    def test_immediate_reaction_to_one_line_does_not_validate_its_elaboration(self):
        p = plan_review('“云打着盹”，刚编的，你喜欢吗？', history())
        self.assertEqual(p.apply('我很喜欢这句，画面突然动了起来。'), '我很喜欢这句。')
        for lead in ('如果我很喜欢这句', '他以为我很喜欢这句', '我当初很喜欢这句'):
            self.assertNotEqual(p.apply(lead + '，画面突然动了起来。'), '我很喜欢这句。')
        self.assertNotEqual(p.apply('我很喜欢这句，才怪，画面突然动了起来。'), '我很喜欢这句。')
