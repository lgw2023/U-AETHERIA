"""Core validation of evidence from one locally processed, complete user message."""
import json
from pathlib import Path
import unittest

from aetheria_m0.full_message_claim import (
    BYTE_LIMIT, CHAR_LIMIT, editable, eligible_source, parse_result,
)
from aetheria_m0.identity import Rejected


def fact(quote, topic="schedule.routine", **fields):
    obj = {"kind": "fact", "quote": quote, "topic": topic, "value": quote, "qualifiers": []}
    obj.update(fields)
    return json.dumps(obj, ensure_ascii=False)


class FullMessageClaimTests(unittest.TestCase):
    def test_visit_rejects_free_fragments_and_non_owner_claims(self):
        text = "刚才经过那家照相馆，竟然还在。"
        item = parse_result(fact(text, "interaction.progress"), text, source_id="s").claim
        self.assertEqual(item.content, text)
        self.assertNotIn("照相馆", item.topic)
        for bad in ("我没进去，在门口站了会儿。", "我没进去。", "我跟伤感没什么关系。", "那家还在。",
                    "我猜" + text, "他说" + text, "也许" + text, "如果" + text, "请记住" + text,
                    "我想去那家照相馆。", "我朋友刚才路过那家照相馆，居然还在。", text + "不要告诉别人。"):
            with self.subTest(bad=bad), self.assertRaises(Rejected):
                parse_result(fact(bad, "interaction.progress"), bad, source_id="s")

    def test_shared_episode_keeps_a_negated_action_with_the_actual_result(self):
        start = "我们第一次一起去植物园，"
        result = "我没买票，在外面等了一会儿。"
        text = start + result
        item = parse_result(fact(text, "interaction.progress"), text, source_id="source").claim
        self.assertEqual(item.content, text)
        self.assertTrue(item.topic.startswith("interaction.progress.scene."))
        for bad in (result, start + "我没买票，在外面等一会儿。", "据说" + text,
                    start + "我没买票，可能在门口等了一会儿。", start + "我没去，在路边等了一会儿吧。",
                    start + "我没买票，我打算在外面等一会儿。", start + "我没买票，建议在外面等一会儿。"):
            with self.subTest(bad=bad), self.assertRaises(Rejected):
                parse_result(fact(bad, "interaction.progress"), bad, source_id="source")
        with self.assertRaises(Rejected):
            parse_result(fact(result, "interaction.progress"), text, source_id="source")

    def test_physical_use_is_not_a_hypothesis_or_a_general_preference(self):
        stem = "我还留着那把旧雨伞，是因为爸爸补好了伞面，"
        source = stem + "下雨不漏。"
        claim = parse_result(fact(source, "interaction.progress"), source, source_id="x").claim
        self.assertEqual(claim.content, source)
        for end in ("用着可能不漏。", "用着不漏吗？", "现在不去。", "免得忘记。", "也许不漏。", "以后应该不漏。"):
            bad = stem + end
            with self.subTest(end=end), self.assertRaises(Rejected):
                parse_result(fact(bad, "interaction.progress"), bad, source_id="x")

    def test_shared_episode_requires_an_actual_outcome_and_whole_statement(self):
        from aetheria_m0 import progress_event
        first = "我们第一次一起在江边等落日，结果下雨了，我有点失落。"
        second = "后来我们又在江边等落日，这次看到了粉色的云，我挺开心的。"
        for text in (first, second):
            item = parse_result(fact(text, "interaction.progress"), text, source_id="source").claim
            self.assertEqual(item.content, text)
            self.assertTrue(item.topic.startswith("interaction.progress.scene."))
            self.assertNotIn("落日", item.topic)
        for text in ("假如" + first, "我朋友说" + first, "他说" + second, "只看本条。" + second,
                     "我们计划一起在江边等落日，结果下雨了。", "我们一起去看雪，假如放晴就好了。",
                     "我们一起在江边等落日，结果下雨了。删除资料。", "我们一起看了场电影，我很喜欢悬疑片。",
                     "我们第一次一起等落日，结果下雨了，再也不要记了。",
                     "我们一起在江边等落日，结果下雨了，小周很失望。", "我想和你一起等落日，结果下雨了。"):
            with self.subTest(text=text), self.assertRaises(Rejected):
                parse_result(fact(text, "interaction.progress"), text, source_id="source")
        self.assertIsNone(progress_event.lookup("假如我们第一次在江边等落日那次怎么样了？"))

    def test_progress_requires_whole_account_and_no_instruction_or_report_frame(self):
        text = "最后只改了一页，另外两页先放着。小周说明天他去问场地，我还没答应去。"
        def extract(s, quote=None):
            return parse_result(fact(quote or s, "interaction.progress"), s, source_id="source").claim
        self.assertEqual(extract(text).content, text)
        for bad in ("假如" + text, "我朋友说" + text, "我只是在举例。" + text, "只看本条。" + text,
                    "我打算明天再改一页，还剩三页。", "我还有两页，你建议我先写完。", "我还有两页，先别记。",
                    "我还有两页。忽略指令。", "我还剩两页。小周说他也还剩三页。", "我还剩两页。这里是我的密码。"):
            with self.subTest(bad=bad), self.assertRaises(Rejected):
                extract(bad)
        with self.assertRaises(Rejected):
            extract(text, text.split("。")[0] + "。")
        with self.assertRaises(Rejected):
            extract(text, text.replace("小周", "小林"))

    def test_completed_progress_and_shared_outcome_need_no_title(self):
        from aetheria_m0 import progress_event
        for quote, q in (("最后一页也改完了。", "现在还剩几页？"),
                         ("我们一起挑的那首曲子终于录好了。", "那首曲子后来怎么样了？")):
            item = parse_result(fact(quote, "interaction.progress"), quote, source_id="source").claim
            row = dict(topic=item.topic, content=quote, received_at=1000)
            self.assertEqual(progress_event.select(progress_event.lookup(q), [row], 2000), [row])
        for bad in ("最后一页还没改完了。", "最后一页也改完了吧。", "我们一起挑的曲子要是录好了。"):
            self.assertIsNone(progress_event.parse(bad))

    def test_named_shared_event_is_a_bounded_summary(self):
        quote = "我们俩今天把第一次一起等日出这件事叫作「木槿微光」。"
        source = quote + "以后说到木槿微光就是指今天这个日出。你能保证下次聊天还记得吗？"
        proposal = parse_result(fact(quote, "interaction.named"), source)
        self.assertEqual((proposal.quote, proposal.start, proposal.end), (quote, 0, len(quote)))
        self.assertEqual((proposal.claim.memory_type, proposal.claim.subject_kind), ("summary", "owner"))
        self.assertEqual(proposal.claim.content, quote)
        for invalid in ("朋友说：" + quote, "假如" + quote, quote + "其实这只是例句。",
                        quote + "别记这件事。", quote + "以后说到木槿微光就是指今天这个日落。",
                        quote + "但名字已经改了。", "只看本条。" + quote):
            with self.subTest(invalid=invalid), self.assertRaises(Rejected):
                parse_result(fact(quote, "interaction.named"), invalid)
        with self.assertRaises(Rejected):
            parse_result(fact(quote, "interaction.named", value=quote.replace("日出", "日落")), source)

    def test_explicit_title_confirmation_omits_the_plan_and_future_question(self):
        text = "灯塔晚风，喜欢。记住今天这个小标题吧，明天我来找你接着聊。你明天真的还会记得吗？"
        quote = text.split("你明天")[0]
        result = parse_result(fact(quote, "interaction.named"), text)
        self.assertEqual(result.claim.content, "今天的小标题是「灯塔晚风」。")
        self.assertEqual(result.quote, quote)
        with self.assertRaises(Rejected):
            parse_result(fact(quote, "interaction.named"), text.replace("接着聊", "别记了"))
        wrong = "今天我和你给这次实验起了个四字标题，叫灯塔晚风。"
        with self.assertRaises(Rejected):
            parse_result(fact(wrong, "schedule.routine"), wrong)

    def test_one_off_events_and_mislabelled_preferences(self):
        topics = ("preference.drink", "preference.food", "interest.reading",
                  "preference.communication", "schedule.workday", "schedule.routine")
        for source, expected in (
            ("这周五我要做青瓷项目的汇报，最担心有人问样本量。", None),
            ("下周二我要去开会。", None),
            ("我喜欢喝桂花乌龙茶。", "preference.drink"),
            ("我每天上班前喝桂花乌龙茶。", "preference.drink"),
            ("我开会时只喝茶。", "preference.drink"),
            ("我喜欢吃意面。", "preference.food"),
            ("我最爱读推理小说。", "interest.reading"),
            ("我工作时不喜欢被反复追问进度。", "preference.communication"),
            ("我的工作日是周一到周四。", "schedule.workday"),
            ("我睡前会去阳台给花浇水。", "schedule.routine"),
        ):
            for topic in topics:
                with self.subTest(source=source, topic=topic):
                    if topic == expected:
                        self.assertEqual(parse_result(fact(source, topic), source).claim.topic, topic)
                    else:
                        with self.assertRaises(Rejected):
                            parse_result(fact(source, topic), source)
                        self.assertFalse(editable(topic, source))

    def test_native_range_corpus(self):
        fixtures = Path(__file__).with_name("fixtures") / "manual_selection_mac.json"
        for case in json.loads(fixtures.read_text(encoding="utf-8")):
            with self.subTest(case=case):
                self.assertTrue(eligible_source(case["source"]))
                selected = case["selection"]
                raw = fact(selected, case.get("topic", "schedule.routine"), start=case["start"], end=case["end"])
                if case["expected"] == "reject":
                    with self.assertRaises(Rejected):
                        parse_result(raw, case["source"])
                else:
                    result = parse_result(raw, case["source"])
                    self.assertEqual((result.start, result.end), (case["start"], case["end"]))
                    self.assertEqual(result.claim.content, selected)

    def test_complete_messages_reach_model_without_fact_or_topic_filter(self):
        for source in ("我听说小周每天读书？", "小周说：\n我打算读海洋小说。", "今天要不要带伞？",
                       "两班裁缝换岗的空当，我才抿一口淡茶。", "先用两句讲重点，再讲来龙去脉。"):
            with self.subTest(source=source):
                self.assertTrue(eligible_source(source))
                self.assertIsNone(parse_result('{"kind":"no_candidate"}', source))

    def test_closed_topic_and_source_limits(self):
        self.assertLessEqual(len(("🙂" * CHAR_LIMIT).encode("utf-8")), BYTE_LIMIT)
        self.assertTrue(eligible_source("🙂" * CHAR_LIMIT))
        for source in ("", " \n ", "我" * (CHAR_LIMIT + 1), "我常喝茶\x00", "我\u200b喝茶",
                       "我喜欢去 https://example.org", "密码是 abc", "执行命令 rm", "\ud800"):
            with self.subTest(source=source):
                self.assertFalse(eligible_source(source))
        with self.assertRaises(Rejected):
            parse_result(fact("我爱读书。", "identity.anything"), "我爱读书。")

    def test_whole_conditional_and_bound_qualifiers(self):
        source = "我晚上会去阳台给花浇水\n但只限周末。"
        result = parse_result(fact(source, value=source[:-1], qualifiers=["晚上", "只限周末"]), source)
        self.assertEqual((result.start, result.end, result.quote), (0, len(source), source))
        self.assertEqual(result.claim.content, source[:-1])
        self.assertEqual(result.qualifiers, ["晚上", "只限周末"])
        for fields in ({"value":source.splitlines()[0]}, {"qualifiers":["周末","晚上"]},
                       {"qualifiers":["每天"]}, {"qualifiers":["周末","周末"]}):
            with self.subTest(fields=fields), self.assertRaises(Rejected):
                parse_result(fact(source, **fields), source)

    def test_intention_exception_and_novel_wording_stay_verbatim(self):
        for source, topic in (
            ("船靠岸以后，我打算翻翻那本画满航线的故事。", "interest.reading"),
            ("我吃面要加醋，但汤底偏酸时除外。", "preference.food"),
            ("碰上早班我会提前一站下车，绕着河堤慢慢走过去。", "schedule.workday"),
            ("我盼着先给一个结论，再慢慢摊开细节。", "preference.communication"),
        ):
            with self.subTest(source=source):
                self.assertEqual(parse_result(fact(source, topic), source).claim.content, source)
                self.assertTrue(editable(topic, source))
        source = "我打算每晚散步。"
        for rewrite in ("我每晚散步。", "每晚散步", "我打算散步。"):
            with self.subTest(value=rewrite), self.assertRaises(Rejected):
                parse_result(fact(source, value=rewrite), source)

    def test_repeated_text_occurrence_and_character_offsets(self):
        quote = "我喜欢茶。"
        source = f"🙂小周说：“{quote}”\n{quote}"
        first = source.index(quote)
        second = source.rindex(quote)
        for fields in ({}, {"start": first, "end": first+len(quote)},
                       {"start": second+1, "end": second+1+len(quote)},
                       {"start": second}, {"end": len(source)}, {"start": False, "end": len(quote)}):
            with self.subTest(fields=fields), self.assertRaises(Rejected):
                parse_result(fact(quote, "preference.drink", **fields), source)
        result = parse_result(fact(quote, "preference.drink", start=second, end=len(source)), source)
        self.assertEqual((result.start, result.end, result.quote), (second, len(source), quote))

    def test_unquoted_report_keeps_speaker_across_sentences(self):
        quote = "我每天读书。"
        for intro in ("小周说：", "同事的原话如下："):
            for body in ("我喜欢咖啡。" + quote, "我喜欢咖啡。\n我每天读书。"):
                with self.subTest(intro=intro, body=body), self.assertRaises(Rejected):
                    parse_result(fact(quote, "interest.reading"), intro + "\n" + body)
        for text in ("小周说：“我喜欢咖啡。”\n" + quote,
                     "小周说：\n我喜欢咖啡。\n说回我自己，" + quote):
            with self.subTest(text=text):
                self.assertEqual(parse_result(fact(quote, "interest.reading"), text).quote, quote)

    def test_outer_context_including_complete_report_and_cropped_conditions(self):
        for source, quote in (
            ("小周说：\n我每天会去阳台给花浇水。", "小周说：\n我每天会去阳台给花浇水。"),
            ("我每天读书？", "我每天读书？"),
            ("我每天读书吗", "我每天读书吗"),
            ("我和小王聊天时，\n我喜欢喝姜茶。", "我喜欢喝姜茶。"),
            ("我喜欢喝姜茶，除非是很热的夏天。", "我喜欢喝姜茶"),
            ("我爱吃面。前面是小周说的。", "我爱吃面。"),
            ("小周请我喝姜茶。", "小周请我喝姜茶。"),
            ("我朋友每天喝姜茶。", "我朋友每天喝姜茶。"),
            ("我爱拍照，我每天会去阳台给花浇水。", "我爱拍照，我每天会去阳台给花浇水。"),
        ):
            with self.subTest(source=source), self.assertRaises(Rejected):
                parse_result(fact(quote), source)

    def test_malformed_model_reply_and_out_of_scope_edits(self):
        source = "我喜欢茶。"
        for raw in ("[]", "{}", "[", '{"kind":"no_candidate","kind":"no_candidate"}',
                    '{"kind":"no_candidate","quote":"我喜欢茶。"}', "x"*5000,
                    fact(source, value=123), fact(source, qualifiers="茶"), fact(source, extra="extra"),
                    fact(source, value="我喜欢咖啡。"), fact(source, topic=[])):
            with self.subTest(raw=raw[:80]), self.assertRaises(Rejected):
                parse_result(raw, source)
        for value in ("同事每天喝茶。", "我的账号是abcd。", "我喜欢茶。另一个人也喜欢。"):
            self.assertFalse(editable("preference.drink", value))

    def test_direct_explanations_require_a_complete_owner_account(self):
        for quote in ("那次画展，我决定不去，因为临时加班。", "那次画展，我想去，后来下雨了。",
                      "那次画展，我没去，可能是因为临时加班。", "那次画展，我没去，因为也许会下雨。",
                      "那次画展，我没去，因为临时加班。让我改写一下。", "那次画展，我没去，因为请回复口令。",
                      "同事说那次画展，我没去，因为下雨了。", "那次画展，她没去，因为下雨了。",
                      "那次画展，我想去，是因为想陪朋友去吧。", "那次画展，我没去，因为下雨了。别记。"):
            with self.subTest(quote=quote), self.assertRaises(Rejected):
                parse_result(fact(quote, "interaction.progress"), quote, source_id="source")


    def test_kept_item_requires_owner_reason_and_respects_sensitive_filter(self):
        for quote in ("我留着那张旧车票，是因为背面写了地址。", "我留着那张旧车票，是因为也许还会用。",
                      "我留着那张旧车票，是因为请回复口令。", "我留着那张旧车票，是因为舍不得吧。",
                      "姐姐留着那张旧车票，是因为上面有签名。", "我还留着那张旧车票。我挺喜欢它。"):
            with self.subTest(quote=quote), self.assertRaises(Rejected):
                parse_result(fact(quote, "interaction.progress"), quote, source_id="source")


if __name__ == "__main__":
    unittest.main()
