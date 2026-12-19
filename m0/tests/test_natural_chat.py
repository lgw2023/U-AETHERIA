import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from aetheria_m0.assisted_memory import AssistedMemory
from aetheria_m0.hybrid_recall import chat_memory
from aetheria_m0.identity import Rejected
from aetheria_m0.live import parse_route
from aetheria_m0.memory_commands import memory_control, remember_request
from aetheria_m0.memory_relevance import natural_lookup, StructuredQuery
from aetheria_m0.memory_extraction_v3 import MEMORY_SCHEMA, SCHEMA, parse
from aetheria_m0.schema_v2 import NATURAL_CHAT, NAMED_REPLY
from aetheria_m0.service_settings import document
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.test_schema_pipeline import proposal


class NaturalChat(unittest.TestCase):
    def test_new_grant_no_inherited_public_cutoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = configure(Path(tmp), SimpleNamespace(server_port=8123))
        cfg.update(version=2, model="deepseek-flash", role_schema="semantic_roles_v1", reply_schema=NAMED_REPLY)
        cfg["approved_scope"] = parse_route(json.dumps(cfg).encode()).grant
        cfg.update(reply_schema=NATURAL_CHAT)
        route = parse_route(json.dumps(cfg).encode())
        self.assertEqual(route.state, "approval_required")
        draft = {k: v for k, v in cfg.items() if k not in ("enabled", "approved_scope")}
        self.assertEqual(document(draft)[1].grant, route.grant)
        for change in (dict(public_chars=40), dict(role_schema=None), dict(version=1)):
            with self.assertRaises(Rejected):
                document({**draft, **change})

    def test_elapsed_time_changes_question_not_event(self):
        plan = dict(kind="event", content="小林计划旅行", actor=dict(mention="小林", external_id="p1"),
                    valid_at=200, phase="planned", precision="day")
        for now in (100, 200, 999):
            self.assertEqual(chat_memory(plan, now), dict(type="summary", content=plan["content"],
                event=dict(actor="external", phase="planned", follow_up=now >= 200)))
        for phase in ("cancelled", "completed"):
            self.assertFalse(chat_memory(dict(plan, phase=phase), 999)["event"]["follow_up"])
        del plan["valid_at"]
        self.assertFalse(chat_memory(dict(plan, precision="relative"), 999)["event"]["follow_up"])

    def test_evidence_checks_belong_to_ingestion(self):
        for text, wrong in [("我喜欢豆浆油条。", dict(object="包子")),
                            ("我朋友喜欢喝咖啡。", dict(subject="external"))]:
            extra = dict(scope="durable") if MEMORY_SCHEMA == "memory_extraction_v2" else {}
            fact = json.loads(proposal(text, schema=MEMORY_SCHEMA, **extra, **wrong))
            with self.assertRaises(Rejected):
                parse(json.dumps(dict(schema=SCHEMA, kind="fact", fact=fact)), text)
        source = "我打算明天去旅游。"
        event = dict(schema=SCHEMA, kind="event", quote=source, content="我计划去旅游。", object="旅游",
                     evidence_id="source", speaker="owner", actor="owner", action="去",
                     modality="planned", phase="planned")
        plan = dict(text=source, discovery_rules=SCHEMA)
        store = Store(":memory:")
        self.addCleanup(store.close)
        driver = AssistedMemory(SimpleNamespace(store=store, schema=True))
        self.assertEqual(driver.parse_result(json.dumps(event), plan)["phase"], "planned")
        for wrong in (dict(content="我计划去游泳。"), dict(object="滑雪"), dict(quote="旅游")):
            with self.assertRaises(Rejected):
                driver.parse_result(json.dumps({**event, **wrong}), plan)

    def test_explicit_cold_questions_keep_roles_separate(self):
        owner = StructuredQuery(natural_lookup("我一直喜欢吃什么？"))
        self.assertEqual(owner.score("preference.food", "我喜欢面条"), 1)
        self.assertFalse(owner.score("preference.drink", "我喜欢茶"))
        friend = natural_lookup("我的朋友小林喜欢喝什么？")
        self.assertEqual(friend.recall, ("小林", "喝"))
        self.assertFalse(StructuredQuery(friend).score("preference.drink", "我和小林喝茶"))
        self.assertEqual(natural_lookup("我明天有什么计划？").recall, ("明天",))
        for text in ("我喜欢喝咖啡吗？", "我朋友喜欢喝什么？", "别用记忆，我喜欢吃什么？", "如果我明天有什么计划"):
            self.assertFalse(StructuredQuery(natural_lookup(text)))

    def test_questions_and_reported_requests_are_not_controls(self):
        for text in ("你记住了吗？", "记住了什么", "别记住这件事", "她说请记住我", "想记住今天的感觉"):
            self.assertIsNone(memory_control(text))
            self.assertFalse(remember_request(text))
        self.assertFalse(remember_request("记住这次教训！"))
        self.assertTrue(remember_request("帮我记住下周汇报我好紧张"))
        self.assertIsNone(memory_control("帮我记住下周汇报我好紧张"))
        self.assertTrue(memory_control("请修改记忆"))
