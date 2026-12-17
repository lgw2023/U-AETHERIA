"""Local contract tests. These inputs stipulate model classifications, never score prose."""
import asyncio
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from aetheria_m0 import schema_v2
from aetheria_m0.fact_review import plan_review
from aetheria_m0.identity import Rejected
from aetheria_m0.live import BASE_CATEGORIES, FLASH_MAX_OUTPUT, parse_route
from aetheria_m0.memory_relevance import StructuredQuery
from aetheria_m0.model_gateway import ModelGateway
from aetheria_m0.schema_pipeline import SLOTS, freeze, memory_extraction
from aetheria_m0.service_settings import document
from m0.tests import test_service_settings
from m0.tests.test_schema_pipeline import proposal


def classify(text, **overrides):
    row = dict(schema="intent_decision_v2", requester="owner", addressed_to_character=True,
               modality="effective", confidence=.91, quiet_intent="none", source_quote=text,
               suggested_pause_minutes=30, lookup="none", topic=None, objects=[])
    return schema_v2.classify(json.dumps({**row, **overrides}), text, SLOTS)


class V2Tests(unittest.TestCase):
    def test_topic_or_exact_object(self):
        for line in Path(__file__).with_name("schema_v2_cases.jsonl").read_text().splitlines():
            case = json.loads(line)
            with self.subTest(case=case["id"]):
                topic = "preference.drink"
                query = StructuredQuery(classify(case["text"], topic=topic, lookup=case["lookup"],
                                                 objects=case["objects"]))
                self.assertEqual(bool(query.score(topic, case["content"])), case["match"])
                self.assertFalse(query.score("preference.other", case["content"]))

    def test_object_without_topic_still_requires_every_literal(self):
        text = "红茶和桂花的记录"
        query = StructuredQuery(classify(text, lookup="object", objects=["红茶", "桂花"]))
        for slot in (SLOTS[0], SLOTS[-1]):
            self.assertTrue(query.score(slot, "桂花红茶"))
            self.assertFalse(query.score(slot, "红茶"))
        self.assertFalse(query.score("interaction.progress.scene.test", "桂花红茶"))
        for lookup, topic, objects in (("object", None, []), ("topic", None, []),
                                       ("object", "unknown", ["红茶"]), ("object", None, ["白茶"])):
            self.assertFalse(StructuredQuery(classify(text, lookup=lookup, topic=topic, objects=objects)))

    def test_failed_history_is_user_only_and_grant_scoped(self):
        from aetheria_m0 import history
        from aetheria_m0.live import LiveRoute
        from aetheria_m0.store import Store
        from m0.tests.test_identity_conversation import new_conversation

        store = Store(":memory:")
        self.addCleanup(store.close)
        _, scope = new_conversation(store)
        route = LiveRoute(dict(max_calls=10), "same", "1", "enabled")
        other = LiveRoute(dict(max_calls=10), "other", "2", "enabled")
        for index, (text, state, grant) in enumerate([
                ("旧授权", "failed", other), ("取消", "cancelled", route), ("未知", "unknown", route),
                ("这条只留在本机。", "failed", route), ("我把树砍了。", "failed", route)]):
            op = str(index)
            store.submit(op, text, scope=scope, live=grant)
            session = "session-" + op
            store.record_context(session, history.build(store, scope)[1], scope)
            store.claim(session)
            store.settle(op, state, [{"messageId": op, "text": "未交付"}])
        expected = [{"entries": [{"role": "user", "text": "我把树砍了。"}]}]
        self.assertEqual(history.build(store, scope, live=route)[0]["turns"], expected)
        self.assertFalse(history.build(store, scope, live=route, restricted=True)[0]["turns"])
        block = store.cognitive.live_conversation_block(scope, None, route.snapshot(), 16)[0]
        self.assertEqual([unit.value for unit in block.units], expected)
        self.assertFalse(block.units[0].reference["assistant_included"])

    def test_restricted_lookup_keeps_protocol_only(self):
        decision = classify("请回忆一下", lookup="topic", topic=SLOTS[0])
        query = StructuredQuery(decision, restricted=True)
        self.assertEqual(query.version, "intent_decision_v2")
        self.assertFalse(query)
        self.assertEqual(query.score(SLOTS[0], "喜欢：红茶"), 0)

    def test_modality(self):
        text = "先别来打扰我。"
        action = dict(quiet_intent="pause_proactive")
        self.assertEqual(classify(text, **action).minutes, 60)
        self.assertEqual(classify(text, **action, suggested_pause_minutes=800).minutes, 240)
        for fields in (dict(modality="withdrawn"), dict(modality="reported"), dict(modality="uncertain"),
                       dict(modality="hypothetical"), dict(requester="external"), dict(confidence=True),
                       dict(source_quote="缺失"), dict(lookup="topic", topic=SLOTS[0]), dict(negated=False)):
            self.assertEqual(classify(text, **action, **fields), schema_v2.Decision())
        self.assertEqual(classify("我没有要你暂停主动陪伴。", **action, modality="withdrawn").action, "none")

    def test_no_event_promotion(self):
        text = "量完才发现不够，我不做窗帘了。"
        with patch("aetheria_m0.schema_pipeline.MEMORY_SCHEMA", schema_v2.MEMORY):
            for scope in ("choice", "event", "cancellation", "correction", "uncertain"):
                raw = proposal(text, schema=schema_v2.MEMORY, scope=scope)
                self.assertEqual(memory_extraction(raw, text).disposition, "unrepresented")
            self.assertEqual(memory_extraction(proposal(text), text).disposition, "invalid")
            raw = proposal(text, schema=schema_v2.MEMORY, scope="cancellation", phase="cancelled")
            self.assertEqual(memory_extraction(raw, text).disposition, "unrepresented")

    def test_source_binding_and_delivery(self):
        current = "我把糖给了阿绫。"
        old = "我会留着。"
        doc = {"turns": [{"entries": [dict(role="user", text="送谁？"), dict(role="assistant", text=old)]}]}
        for status in ("original", "shortened", None):
            archive = freeze(doc, status, v2=True)
            review = plan_review(current, archive)
            key, user, previous = review.sources
            def render(*parts):
                return review.project(json.dumps(dict(schema=schema_v2.REPLY, parts=parts))).text

            for kind, expected in (("complete_previous", "original"), ("shortened_previous", "shortened")):
                self.assertEqual(bool(render([kind, old, previous, old])), status == expected)
            self.assertFalse(render(["said", old, user, old]))
            self.assertFalse(render(["said", old, previous, "没说过"]))
            self.assertFalse(render(["complete_previous", old, previous, "留着"]))
            self.assertFalse(render(["feeling", "我有点遗憾。"], ["fact", old, previous, old,
                                                        [None, "留", None, None, None, "asserted"]]))
            fact = ["fact", "你把糖给了阿绫。", key, current, ["我", "给", "糖", "阿绫", None, "asserted"]]
            self.assertEqual(render(fact, ["wish", "我也想尝尝。"]), "你把糖给了阿绫。我也想尝尝。")
            self.assertFalse(render([*fact[:2], "foreign.0", *fact[3:]]))
            self.assertFalse(render([*fact[:4], ["他", "给", "糖", "阿绫", None, "asserted"]]))
            self.assertFalse(render(["wish", key]))
            self.assertFalse(render(["question", '{"x":1}']))
            self.assertFalse(render(["fact", "不完整。"]))
            self.assertFalse(render(["opinion", "喜欢。"], ["wish", "多余。", None, ""]))
            self.assertFalse(review.project('{"schema":"grounded_reply_v2","parts":[],"parts":[["wish","好"]]}').text)

    def test_overflow_rejects_whole_message(self):
        review = plan_review("你呢？", freeze({"turns": []}, None, v2=True, public_chars=3))
        for phrase, expected in (("想去。", "想去。"), ("想去看看。", "")):
            raw = json.dumps(dict(schema=schema_v2.REPLY, parts=[["wish", phrase]]))
            self.assertEqual(review.project(raw).text, expected)

    def test_generation_controls_require_new_review(self):
        draft = dict(service="local", endpoint="http://127.0.0.1:5588", provider="deepseek-official",
                     model="deepseek-flash", credential_ref="AETHERIA_TRIAL_KEY", data_categories=BASE_CATEGORIES,
                     max_calls=2)
        _, old = document(dict(draft, max_output_tokens=2048))
        with self.assertRaises(Rejected):
            document(dict(draft, max_output_tokens=2049))
        draft["version"] = 2
        raw, route = document(draft, True, old.grant)
        self.assertEqual(route.state, "approval_required")
        self.assertEqual(route.public["max_output_tokens"], FLASH_MAX_OUTPUT)
        self.assertEqual(route.public["public_chars"], 0)
        self.assertEqual(route.public["thinking_effort"], "max")
        for fields in (dict(thinking="disabled"), dict(thinking_effort="low"),
                       dict(max_output_tokens=16384), dict(public_chars=42)):
            self.assertEqual(document({**draft, **fields}, True, route.grant)[1].state, "approval_required")
        for fields in (dict(max_output_tokens=True), dict(max_output_tokens=FLASH_MAX_OUTPUT+1),
                       dict(public_chars=-1), dict(thinking_effort="none"), dict(thinking=None),
                       dict(model="other"), dict(budget_tokens=2), dict(version=True)):
            self.assertFalse(parse_route(json.dumps({**json.loads(raw), **fields}).encode()).grant)

    def test_failure_diagnostics(self):
        def frame(kind, **fields):
            return ("data: " + json.dumps(dict(type=kind, **fields)) + "\n\n").encode()
        for stop, label in (("max_tokens", "output_exhausted"), ("end_turn", "empty_reply"),
                            ("refusal", "unknown_service_error")):
            data = frame("message_delta", delta={"stop_reason": stop})
            self.assertEqual(schema_v2.stream_failure(data), "disconnected")
            self.assertEqual(schema_v2.stream_failure(data + frame("message_stop")), label)


class Scheduling(unittest.IsolatedAsyncioTestCase):
    async def test_no_remote_wait_or_late_action(self):
        gateway = ModelGateway()
        self.addAsyncCleanup(gateway.close)
        gate = asyncio.Event()
        entered = asyncio.Event()

        async def slow(prompt, text):
            entered.set()
            try:
                await gate.wait()
            except asyncio.CancelledError:
                await gate.wait()
            return "invalid"

        try:
            result = await asyncio.wait_for(gateway.intent(slow, "稍后来", v2=True), .3)
            self.assertTrue(entered.is_set())
            self.assertEqual(result.action, "none")
        finally:
            gate.set()
        await asyncio.sleep(.02)
        self.assertFalse(gateway.pending or gateway.cancellations)


class GrantLifecycle(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = test_service_settings.SettingsTests.asyncSetUp
    asyncTearDown = test_service_settings.SettingsTests.asyncTearDown
    boot = test_service_settings.SettingsTests.boot
    stop = test_service_settings.SettingsTests.stop
    service_call = test_service_settings.SettingsTests.service_call
    review = test_service_settings.SettingsTests.review
    change = test_service_settings.SettingsTests.change

    async def test_disable_after_rollback(self):
        self.core.schema_v2 = True
        draft = await self.review(version=2, model="deepseek-flash", max_output_tokens=8192)
        result = await self.change("service_apply", draft)
        self.assertEqual(result["state"], "applied")
        self.core.schema_v2 = False
        self.assertFalse(self.service.status()["can_send"])
        await self.change("service_disable", dict(expected_revision=self.service.status()["revision"], request_key="off"))
        self.assertEqual(self.service.status()["state"], "disabled")
        self.assertEqual(self.service.status()["disk"]["max_output_tokens"], 8192)
