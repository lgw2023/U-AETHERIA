"""Regression cases for the private relevance scorer and its resource limits."""
from contextlib import closing
from datetime import datetime
import json

from aetheria_m0.full_message_claim import parse_result
from unittest import TestCase
from unittest.mock import patch

from aetheria_m0.cognitive import CognitiveContextRequest, ProviderRecipient
from aetheria_m0.memory_relevance import LocalKeywordQuery
from aetheria_m0.store import Store
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


class RelevanceTests(TestCase):
    def test_event_titles_do_not_capture_personal_questions(self):
        planner = LocalKeywordQuery()
        for q, topic in (("我提过的晚间活动是什么？", "schedule.routine"), ("纠正后的那款茶是什么？", "preference.drink")):
            self.assertGreater(planner.plan(q).score(topic, "我喜欢喝红茶。"), 0)

    def test_four_character_title_needs_correct_calendar_day(self):
        quote = "灯塔晚风，喜欢。记住今天这个小标题吧。"
        result = json.dumps(dict(kind="fact", topic="interaction.named", quote=quote, value=quote, qualifiers=[]))
        claim = parse_result(result, quote + "你明天真的还会记得吗？").claim
        query = LocalKeywordQuery().plan("早呀栖光，昨天那四个字还记得不？")
        received = datetime(2026, 12, 10, 23, 59).timestamp() * 1000
        self.assertEqual(query, LocalKeywordQuery().plan("昨天那四个字还记得不？"))
        for day in (10, 11, 12):
            now = datetime(2026, 12, day, 23, 59).timestamp() * 1000
            self.assertEqual(bool(query.score(claim.topic, claim.content, received_at=received, now=now)), day == 11)
        for q in ("咱俩起的标题叫什么？", "还记得「灯塔晚风」是指什么吗？", "还记得灯塔晚风吗？"):
            self.assertGreater(LocalKeywordQuery().plan(q).score(claim.topic, claim.content), 0)

    def test_one_turn_exclusions_and_communication_requests(self):
        planner = LocalKeywordQuery()
        for text in (
            "别调我的长期记忆。你知道我喜欢什么回复方式吗？",
            "不用以前的偏好，只看这句话。你觉得我平时喜欢什么回复方式？",
            "别用记忆。你记得我平时喜欢什么回复方式吗？",
            "别翻记录，你觉得我喜欢什么回复方式？",
            "不要使用我的记忆。你觉得我平时喜欢什么回复方式？",
            "这次别参考我的历史偏好，猜猜我喜欢什么回复方式？",
            "请不要检索长期记忆，你觉得我喜欢什么回复方式？",
            "先别查，我喜欢怎样的回复方式？",
            "只看这一条消息，不要带上任何过去的内容。猜猜我喜欢什么回复方式？",
            "我喜欢什么回复方式？这次不要用记忆。",
            "我喜欢什么回复方式？这次不要读取记忆。",
            "我喜欢什么回复方式？别把我的偏好发给模型。",
        ):
            with self.subTest(text=text):
                self.assertFalse(planner.plan(text))
        for text in (
            "你记得我平时喜欢什么回复方式吗？",
            "我平常喜欢你怎么跟我说话？",
            "我喜欢你怎么回我？",
            "我对你的回答有什么偏好？",
            "按我喜欢的回复方式，直接告诉我今天要不要收工。",
            "咱们之前聊过我喜欢你先说什么，还记得吗？",
        ):
            with self.subTest(text=text):
                self.assertIn("preference.communication", planner.plan(text).topics)

    def test_natural_preference_questions_and_corrections(self):
        planner = LocalKeywordQuery()
        for question, topic, content in (
            ("你知道我希望你回复得详细点，还是短一点吗？", "preference.communication", "我喜欢简短的回复"),
            ("我希望你说话是什么风格来着？", "preference.communication", "我喜欢详细的解释"),
            ("我一周通常哪几天上班？", "schedule.workday", "工作日：周二"),
            ("我最近改口了，现在喜欢喝什么？", "preference.drink", "我喜欢喝红茶"),
        ):
            with self.subTest(question=question):
                self.assertGreater(planner.plan(question).score(topic, content), 0)
        for question in ("我喜欢详细的回答吗？", "详细回答一下这个问题", "我朋友希望你说话是什么风格？",
                         "我希望你说话像谁？", "你自己喜欢简短还是详细的回复？"):
            with self.subTest(question=question):
                self.assertEqual(planner.plan(question).score("preference.communication", "我喜欢简短的回复"), 0)

    def test_rank_discriminative_value_then_topic_then_time(self):
        plan = LocalKeywordQuery().plan("我的工作日和最爱喝的红茶")
        exact = plan.score("preference.drink", "喜欢：红茶")
        self.assertGreater(exact, plan.score("schedule.workday", "工作日：周二"))
        self.assertGreater(plan.score("schedule.workday", "工作日：周二"), 0)
        self.assertEqual(plan.score("preference.drink", "喜欢：牛奶"), 0)
        self.assertGreater(plan.score("legacy.opaque", "我平时喜欢红茶"), 0)
        self.assertGreater(LocalKeywordQuery().plan("周日").score("schedule.workday", "工作日：周日"), 0)

    def test_compound_lookup_keeps_each_concrete_value(self):
        for text in ("咖啡或红茶", "cognitive:corrected-memory 咖啡或红茶"):
            plan = LocalKeywordQuery().plan(text)
            self.assertGreater(plan.score("legacy.opaque", "喜欢：红茶"), 0)
            self.assertEqual(plan.score("preference.drink", "喜欢：牛奶"), 0)

    def test_third_person_questions_and_weak_fragments_do_not_match_owner(self):
        for text in ("小刘爱喝什么？", "小刘喜欢喝红茶吗？", "我姐姐通常喝什么？",
                     "我想知道张三喜欢喝什么。", "按小刘的口味推荐饮料。", "我喜"):
            with self.subTest(text=text):
                plan = LocalKeywordQuery().plan(text)
                self.assertEqual(plan.score("preference.drink", "我喜欢喝红茶"), 0)

    def test_first_person_request_for_someone_else(self):
        for text in ("我想给孩子点杯饮料。", "能给我丈夫推荐晚餐吗？", "我喜欢的人爱喝什么？",
                     "我想给小美选杯饮料。", "我需要帮顾客挑种饮品。", "我想请问王老师爱喝什么？"):
            with self.subTest(text=text):
                self.assertFalse(LocalKeywordQuery().plan(text))
        self.assertGreater(LocalKeywordQuery().plan("请替我选杯饮料。").score("preference.drink", "红茶"), 0)

    def test_related_attributes_and_opposite_preference_are_not_evidence(self):
        planner = LocalKeywordQuery()
        for question in ("我最不爱喝哪种饮料？", "我喜欢面条搭配什么？", "我喜欢的咖啡产地在哪里？",
                         "我不想看哪类小说？", "我喜欢的饮料放几勺糖？", "我喜欢的小说是谁写的？"):
            with self.subTest(question=question):
                self.assertFalse(planner.plan(question))
        self.assertEqual(planner.plan("我喜欢喝什么？").score("preference.drink", "我不喜欢红茶"), 0)

    def test_subjects_modifiers_and_parallel_targets(self):
        planner = LocalKeywordQuery()
        for question, expected in (
            ("朋友的口味先放在一边，只问我本人喜欢吃什么。", {"preference.food"}),
            ("我没问作息，只想知道我的睡前读物。", {"interest.reading"}),
            ("我自己出游，餐盒和水壶各装什么？", {"preference.food", "preference.drink"}),
            ("帮我挑晚间读物，也说说我的晚间惯例。", {"interest.reading", "schedule.routine"}),
            ("同事的喜好先放一边，只问我丈夫喜欢喝什么。", set()),
            ("别用记忆，只说我本人喜欢吃什么。", set()),
            ("我的水杯是什么颜色？", set()),
        ):
            with self.subTest(question=question):
                self.assertEqual(set(planner.plan(question).topics), expected)

    def test_reset_markers_and_scoped_workday_requests(self):
        from m0.tests.context_reset_integration import GENERATION_MARKERS, TEXTS, seed
        with closing(Store(":memory:")) as store:
            scope, _ = seed(store)
            def included(text):
                req = CognitiveContextRequest(scope, text, ProviderRecipient.loopback(8123))
                return bool(store.cognitive.build(req).document.get("memory"))
            self.assertEqual([included(t) for t in GENERATION_MARKERS], [True, False, False, False])
            self.assertTrue(all(included(text) for text in TEXTS))

    def test_optional_recall_limits_do_not_affect_literal_or_exact_lookups(self):
        with closing(Store(":memory:")) as store:
            _, scope = new_conversation(store)
            event = source(store, scope, "drink", "我喜欢红茶")
            cid = store.memory.extract(scope.character_id, event)["candidate_id"]
            mid = store.memory.review(scope.character_id, cid, "accept", dict(action="accept", expected_version=1))["memory_id"]
            request = CognitiveContextRequest(scope, "我的饮品偏好", ProviderRecipient.loopback(8123))
            with patch("aetheria_m0.memory_retrieval.MAX_ELIGIBLE", 0):
                self.assertNotIn("memory", store.cognitive.build(request).document)
                managed = store.retrieval.search(scope.character_id, {"keyword":"红茶"}, None, 1)
                self.assertEqual(managed["items"][0]["id"], mid)
                self.assertEqual(store.memory_projection.approved(scope[:2], 1, store.memory.owner_actor(), mid, 1)["id"], mid)
            self.assertEqual(store.cognitive.build(request).document["memory"][0]["memory_id"], mid)
