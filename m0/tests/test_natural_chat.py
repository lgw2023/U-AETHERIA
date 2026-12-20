import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from aetheria_m0.assisted_memory import AssistedMemory
from aetheria_m0.hybrid_recall import chat_memory
from aetheria_m0.identity import Rejected
from aetheria_m0.live import parse_route
from aetheria_m0.memory_commands import memory_control, memory_receipts, remember_request
from aetheria_m0.memory_extraction_v3 import MEMORY_SCHEMA, SCHEMA, parse
from aetheria_m0.natural_context import save_mode
from aetheria_m0.schema_v2 import NATURAL_CHAT
from aetheria_m0.service_settings import document
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.test_schema_pipeline import proposal
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


class NaturalChat(unittest.TestCase):
    def test_new_grant_no_inherited_public_cutoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = configure(Path(tmp), SimpleNamespace(server_port=8123))
        for version in (1, 2, 3):
            cfg.update(reply_schema=f"grounded_reply_v{version}")
            retired = parse_route(json.dumps(cfg).encode())
            self.assertEqual(retired.state, "natural_chat_required")
            self.assertFalse(retired.enabled or retired.grant)
        cfg["approved_scope"] = "previous"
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

    def test_scoped_save_setting_never_implies_an_actual_write(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        _, scope = new_conversation(store)
        _, other = new_conversation(store)
        self.assertIsNone(save_mode(store, scope, 10))
        with store.db:
            store.db.execute("INSERT INTO cognition_scopes VALUES ('s',?,?,?,1,1,1,'local',0,1,?)",
                             (*scope, store.identity.owner()["actor_id"]))
            store.db.execute("INSERT INTO continuous_grants VALUES ('g','s','hash','{}',3,1,20,0,1)")
            self.assertEqual(save_mode(store, scope, 10), "review")
            store.db.execute("UPDATE continuous_grants SET binding=?",
                             (json.dumps({"policy": {"plan": {"auto": True}}}),))
            self.assertEqual(save_mode(store, scope, 10), "conditional")
            self.assertIsNone(save_mode(store, other, 10))
            self.assertIsNone(save_mode(store, scope, 20))
            store.db.execute("UPDATE continuous_grants SET enabled=0")
            self.assertIsNone(save_mode(store, scope, 10))

    def test_turn_state_comes_from_the_ledger_even_without_a_request(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        _, scope = new_conversation(store)
        event = source(store, scope, "turn", "我喜欢茶", reply="Already saved forever")
        with store.db:
            store.db.execute("INSERT INTO live_admissions VALUES ('turn','grant','{}')")

        def read(grant="grant", generation=1):
            display = {}
            actions = memory_receipts(store, scope, grant, generation, display=display)
            return {**display["memory_states"], **actions}

        self.assertEqual(read(), {"turn": "not_saved"})
        cid = store.memory.extract(scope.character_id, event)["candidate_id"]
        self.assertEqual(read(), {"turn": "review"})
        mid = store.memory.review(scope.character_id, cid, "accept",
                                  dict(action="accept", expected_version=1))["memory_id"]
        self.assertEqual(read(), {"turn": "saved"})
        self.assertFalse(read("another"))
        self.assertFalse(read(generation=2))
        store.memory.review(scope.character_id, mid, "forget", dict(action="forget", expected_version=1))
        self.assertFalse(read())  # Suppressed turns expose neither a receipt nor an action.

    def test_questions_and_reported_requests_are_not_controls(self):
        for text in ("你记住了吗？", "记住了什么", "别记住这件事", "她说请记住我", "想记住今天的感觉"):
            self.assertIsNone(memory_control(text))
            self.assertFalse(remember_request(text))
        self.assertFalse(remember_request("记住这次教训！"))
        self.assertTrue(remember_request("帮我记住下周汇报我好紧张"))
        self.assertIsNone(memory_control("帮我记住下周汇报我好紧张"))
        self.assertTrue(memory_control("请修改记忆"))


class LocalClockTests(unittest.TestCase):
    def test_local_period_and_midnight(self):
        from datetime import datetime
        from aetheria_m0.plan_calendar import local_clock

        for hour, period in [(0, "凌晨"), (6, "上午"), (8, "上午"), (12, "中午"),
                             (14, "下午"), (18, "晚上"), (23, "晚上")]:
            moment = datetime(2026, 12, 27, hour, 30, 59)
            self.assertEqual(local_clock(moment.timestamp() * 1000), f"2026-12-27 周日 {period} {hour:02}:30")
