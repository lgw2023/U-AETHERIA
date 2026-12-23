"""Offline review, migration and durable accounting at the scheduled-generation boundary."""
import asyncio
from contextlib import closing, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from aetheria_m0.core import Core
from aetheria_m0.identity import Rejected
from aetheria_m0.live import PERSONA_CATEGORIES, read_route
from aetheria_m0.proactive import EVENT_LIMIT, STAGES
from aetheria_m0.proactive_generation import result_text
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


class GenerationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = self.enterContext(closing(Store(self.root/"core.sqlite")))
        _, self.scope = new_conversation(self.store)
        self.enterContext(patch.dict(os.environ, AETHERIA_TRIAL_KEY="synthetic-environment"))
        configure(self.root, SimpleNamespace(server_port=8111), calls=1, categories=PERSONA_CATEGORIES)
        self.config = SimpleNamespace(adapter="live", state=self.root)
        self.boot()
        self.base = dict(enabled=True, frequency="hourly", quiet_start=None, quiet_end=None)
        self.counter = 0

    def boot(self):
        self.core = Core(self.config, self.store)
        self.core.runtime_state = "ready"
        self.driver = self.core.generation_driver
        self.policy = self.core.proactive
        self.policy.boot()

    def authorize(self, total=2, fields=()):
        review = self.driver.review(self.scope)
        return {**self.base, "content_mode":"model", "authorization":{
            "review":review["review"], "fields":list(fields), "max_calls":total}}

    def configure(self, change):
        status = self.policy.status(self.scope)
        self.counter += 1
        request = dict(request_key=f"request-{self.counter}", expected_version=status["settings"]["version"],
                       change={**change, "stamp":status["stamp"]})
        self.request = request
        return self.policy.configure(self.scope, request)

    def opportunity(self):
        self.policy.delivery("proactive_presence", self.scope, {"surface_id":"surface","available":True})
        p = self.policy.presence
        now = self.policy.clock()
        with self.store.db:
            self.policy.schedule(p, self.policy.settings(self.scope), now, now, None)
        return self.store.db.execute("SELECT * FROM proactive_events ORDER BY rowid DESC LIMIT 1").fetchone()

    def authorize_hint(self):
        from aetheria_m0 import schema_v2
        from m0.tests.test_proactive import ProactiveTests
        from m0.tests.typed_memory_integration import route
        self.enterContext(patch.dict(os.environ, AETHERIA_UNIFIED_GATEWAY="1", AETHERIA_SCHEMA_PIPELINE="1",
                                     AETHERIA_PROACTIVE_HINTS="1"))
        self.enterContext(patch.object(schema_v2, "ENABLED", True))
        cfg = route(self.root, SimpleNamespace(server_port=8111))
        cfg.update(endpoint="https://api.deepseek.com/anthropic", approved_scope="")
        path = self.root / "live-route.json"
        path.write_text(json.dumps(cfg))
        cfg["approved_scope"] = read_route(self.root).grant
        path.write_text(json.dumps(cfg))
        self.boot()
        mid = ProactiveTests.typed_seed(self, 972)
        plan = self.driver.hint_preview(self.scope, mid, 1)
        self.assertFalse(self.policy.settings(self.scope)["enabled"])
        change = self.authorize(1)
        change["authorization"]["hint"] = dict(memory_id=mid, memory_version=1, review=plan["review"])
        self.configure(change)
        return mid, plan

    def test_one_reviewed_hint_is_a_separate_versioned_grant(self):
        mid, plan = self.authorize_hint()
        event = self.opportunity()
        self.assertEqual(event["status"], "pending")
        text, _, refs = self.driver.current(event)
        payload = json.loads(text)
        self.assertEqual(set(payload), {"trigger", "language", "display_name", "recent_topic_hints"})
        self.assertEqual(payload["recent_topic_hints"], plan["recent_topic_hints"])
        self.assertNotIn(mid, text)
        self.assertNotIn("Reviewed", text)
        self.assertEqual(refs[0]["field_id"], "recent_topic_hints")
        self.assertEqual(self.opportunity()["outcome"], "budget_exhausted")
        with patch.dict(os.environ, AETHERIA_PROACTIVE_HINTS="0"), self.assertRaises(Rejected):
            self.driver.current(event)
        self.store.memory.review(self.scope.character_id, mid, "gone", dict(action="forget", expected_version=1))
        with self.assertRaises(Rejected):
            self.driver.current(event)
        self.assertFalse(self.policy.status(self.scope)["model"]["authorized"])

    def test_unsent_invalidation_releases_only_the_reservation(self):
        from aetheria_m0 import gateway_transport
        self.authorize_hint()
        writer = Mock()
        clock = Mock(wraps=gateway_transport.time)
        clock.monotonic_ns.side_effect = [0, 2_000_000_000]
        timing = StringIO()
        event = self.opportunity()
        self.assertEqual(self.driver.review(self.scope)["used"], 1)

        async def connect(*args, **kwargs):
            self.assertIs(kwargs["ssl"], self.core.gateway.transport.tls_context)
            self.assertEqual(self.driver.review(self.scope)["used"], 1)
            return None, writer

        async def launch():
            self.driver.launch()
            await self.driver.task

        with patch("asyncio.open_connection", connect), patch("aetheria_m0.core.time", clock), \
                patch.object(gateway_transport.ssl, "create_default_context", side_effect=AssertionError), \
                redirect_stderr(timing):
            asyncio.run(launch())
        writer.write.assert_not_called()
        writer.close.assert_called_once()
        for field in ("validate_ms=", "connect_ms=", "db_recheck_ms=", "passed=0"):
            self.assertIn(field, timing.getvalue())
        db = self.store.db
        row = db.execute("SELECT generation,sent_at,displayed_at FROM proactive_attempts").fetchone()
        self.assertEqual(tuple(row), ("invalidated", None, None))
        self.assertEqual(self.driver.review(self.scope)["used"], 0)
        self.assertGreater(self.policy.settings(self.scope)["next_due"], event["due_at"])
        self.assertIsNone(self.policy.open_event())

        # A subsequent opportunity can reserve again. A committed send stays
        # spent even if the event is invalidated before a response arrives.
        second = self.opportunity()
        self.assertEqual(second["status"], "pending")
        with db:
            db.execute("UPDATE proactive_attempts SET sent_at=? WHERE event_id=?",
                       (self.policy.clock(), second["event_id"]))
            self.driver.finish(second["event_id"], "invalidated")
        self.assertEqual(self.driver.review(self.scope)["used"], 1)
        self.assertEqual(self.opportunity()["outcome"], "budget_exhausted")

    def test_released_prior_reservation_does_not_expand_a_new_hint(self):
        mid, _ = self.authorize_hint()
        first = self.opportunity()
        plan = self.driver.hint_preview(self.scope, mid, 1)
        self.assertEqual(plan["max_calls"], 2)
        change = self.authorize(plan["max_calls"])
        change["authorization"]["hint"] = dict(memory_id=mid, memory_version=1, review=plan["review"])
        self.configure(change)
        with self.store.db:
            self.driver.finish(first["event_id"], "invalidated")
        self.assertEqual(self.driver.review(self.scope)["used"], 0)
        self.assertEqual(self.opportunity()["status"], "pending")
        self.assertEqual(self.opportunity()["outcome"], "budget_exhausted")

    def test_grant_replay_reboot_eviction_and_allowance_increase(self):
        self.assertEqual(self.policy.settings(self.scope)["content_mode"], "local")
        with self.assertRaises(Rejected):
            self.configure({**self.base, "content_mode":"model"})
        change = self.authorize(1)
        saved = self.configure(change)
        original = self.request
        self.assertEqual(self.policy.configure(self.scope,original), saved)
        self.assertEqual(self.driver.review(self.scope)["used"], 0)
        event = self.opportunity()
        self.assertIsNone(event["message"])
        self.assertEqual(self.policy.delivery("proactive_claim", self.scope,
                         {"event_id":event["event_id"],"surface_id":"surface"}), {})
        self.boot()
        self.assertEqual(self.driver.review(self.scope)["used"], 1)
        attempt = self.store.db.execute("SELECT * FROM proactive_attempts").fetchone()
        self.assertEqual((attempt["event_id"],attempt["generation"]), (event["event_id"],"unknown"))
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.policy.configure(self.scope,{**original, "change":{**original["change"],"enabled":False}})
        self.configure({**self.base,"enabled":False})
        self.assertEqual(self.policy.configure(self.scope,original), saved)
        self.assertFalse(self.policy.settings(self.scope)["enabled"])
        self.configure(change)
        for _ in range(EVENT_LIMIT + 1):
            self.assertEqual(self.opportunity()["outcome"], "budget_exhausted")
        self.assertIsNone(self.store.db.execute("SELECT event_id FROM proactive_events WHERE event_id=?",
                                              (event["event_id"],)).fetchone())
        self.configure(self.base)
        self.configure(self.authorize(2))
        self.assertEqual(self.driver.review(self.scope)["used"], 1)
        self.assertEqual(self.opportunity()["status"], "pending")
        self.assertEqual(self.driver.review(self.scope)["used"], 2)
        for table in ("operations","conversation_turns","live_admissions","conversation_history"):
            self.assertEqual(self.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_route_credential_and_fields_are_fenced_and_quota_follows_recipient(self):
        change = self.authorize(fields=["expression_style"])
        saved = self.configure(change)
        self.opportunity()
        self.boot()
        os.environ["AETHERIA_TRIAL_KEY"] += "-replaced"
        with self.assertRaisesRegex(Rejected,"version_conflict"):
            self.configure(change)
        self.assertEqual(self.opportunity()["outcome"],"authorization_changed")
        self.assertEqual(self.driver.review(self.scope)["used"],1)
        self.assertNotEqual(self.configure(self.authorize())["grant_id"], saved["grant_id"])
        path = self.root/"live-route.json"
        path.write_bytes(path.read_bytes()+b" ")
        self.assertFalse(self.driver.review(self.scope)["available"])
        self.assertEqual(self.opportunity()["outcome"],"live_unavailable")
        self.core.live = read_route(self.root)
        self.assertEqual(self.opportunity()["outcome"],"authorization_changed")
        for invalid in (["habit"],["expression_style","expression_style"],"persona",["interaction_preference",{}]):
            with self.subTest(invalid=invalid), self.assertRaises(Rejected):
                self.configure({**change,"authorization":{**self.authorize()["authorization"],"fields":invalid}})
        for total in (0,9,True,1.5):
            with self.subTest(total=total), self.assertRaises(Rejected):
                self.configure(self.authorize(total))
        del os.environ["AETHERIA_TRIAL_KEY"]
        self.assertFalse(self.driver.review(self.scope)["credential_available"])

    def test_observed_rotation_requires_review_after_restoring_the_same_key(self):
        change = self.authorize()
        old = self.configure(change)
        self.opportunity()
        with patch.dict(os.environ, AETHERIA_TRIAL_KEY="replacement"):
            self.boot()
            self.driver.recover()
        self.boot()
        self.driver.recover()
        self.assertIsNone(self.policy.settings(self.scope)["grant_id"])
        self.assertEqual(self.opportunity()["outcome"], "authorization_changed")
        self.assertEqual(self.driver.review(self.scope)["used"], 1)
        self.assertEqual(self.configure(self.authorize())["grant_id"], old["grant_id"])

    def test_service_stop_fences_open_event_before_the_scheduler_ticks(self):
        self.configure(self.authorize())
        event = self.opportunity()
        self.core.stop_live("route_disabled_or_changed", revoked=True)
        self.assertIsNone(self.policy.settings(self.scope)["grant_id"])
        self.assertIsNone(self.policy.open_event())
        self.assertEqual(self.driver.review(self.scope)["used"], 1)
        attempt = self.store.db.execute("SELECT * FROM proactive_attempts WHERE event_id=?", (event["event_id"],)).fetchone()
        self.assertIsNone(attempt["sent_at"])
        self.assertEqual(attempt["outcome"], "live_unavailable")
        self.boot()
        self.assertEqual(self.opportunity()["outcome"], "authorization_changed")

    def test_displayed_model_bubble_pause_preserves_grant_and_spent_budget(self):
        saved = self.configure(self.authorize(total=2))
        event_id = self.opportunity()["event_id"]
        db = self.store.db
        # Supply the completed model output. Admission, delivery, and all
        # subsequent scheduling run against the real Core and grant ledger.
        with db:
            db.execute("UPDATE proactive_events SET message=? WHERE event_id=?", ("有空聊聊吗？", event_id))
            self.driver.finish(event_id, "speak")
        delivery = {"surface_id": "surface", "event_id": event_id}
        claim = self.policy.delivery("proactive_claim", self.scope, delivery)
        self.assertTrue(claim["pause_hour_supported"])
        self.assertEqual(claim["content_mode"], "model")
        self.policy.delivery("proactive_settle", self.scope, {**delivery, "action": "displayed", "stages": STAGES})
        review = self.driver.review(self.scope)
        self.assertEqual((review["authorized"], review["max_calls"], review["used"]), (True, 2, 1))
        pause = {**delivery, "action": "pause_hour", "stages": []}
        receipt = self.policy.delivery("proactive_settle", self.scope, pause)
        self.assertEqual(receipt["outcome"], "paused_hour")
        with db:
            db.execute("UPDATE proactive_settings SET next_due=? WHERE grant_id=?", (self.policy.clock(), saved["grant_id"]))
        self.policy.tick()
        self.assertEqual(self.policy.status(self.scope)["latest"]["outcome"], "paused")
        self.assertEqual(self.policy.delivery("proactive_settle", self.scope, pause), receipt)
        self.assertEqual(self.policy.settings(self.scope)["grant_id"], saved["grant_id"])
        self.assertEqual(self.driver.review(self.scope), review)
        attempts = db.execute("SELECT event_id,grant_id,generation FROM proactive_attempts").fetchall()
        self.assertEqual([tuple(row) for row in attempts], [(event_id, saved["grant_id"], "speak")])

    def test_model_close_feedback_delays_without_changing_grant(self):
        saved = self.configure({**self.authorize(total=2), "adaptive_pacing": True})
        db = self.store.db
        for index in range(2):
            event_id = self.opportunity()["event_id"]
            # Simulate completed generation; use real admission and settlement.
            with db:
                db.execute("UPDATE proactive_events SET message=? WHERE event_id=?", ("有空聊聊吗？", event_id))
                self.driver.finish(event_id, "speak")
            delivery = {"surface_id": "surface", "event_id": event_id}
            self.assertEqual(self.policy.delivery("proactive_claim", self.scope, delivery)["status"], "claimed")
            self.assertEqual(self.policy.delivery("proactive_settle", self.scope,
                {**delivery, "action": "displayed", "stages": STAGES})["status"], "displayed")
            before = self.policy.settings(self.scope)["next_due"]
            self.assertEqual(self.policy.delivery("proactive_settle", self.scope,
                {**delivery, "action": "closed", "stages": []}), {"status": "closed"})
            after = self.policy.settings(self.scope)
            settled = db.execute("SELECT settled_at FROM proactive_events WHERE event_id=?", (event_id,)).fetchone()[0]
            expected = max(before, settled + 2 * self.policy.frequencies["hourly"]) if index else before
            self.assertEqual(after["next_due"], expected)
            self.assertEqual(after["grant_id"], saved["grant_id"])
            self.assertEqual(after["version"], saved["version"])
        review = self.driver.review(self.scope)
        self.assertEqual((review["authorized"], review["max_calls"], review["used"]), (True, 2, 2))
        self.assertEqual(tuple(db.execute("SELECT count(*),count(sent_at) FROM proactive_attempts").fetchone()), (2, 0))

    def test_transaction_rolls_back_grant_and_cooldown(self):
        db = self.store.db
        db.execute("""CREATE TEMP TRIGGER break_receipt BEFORE INSERT ON proactive_receipts
                      BEGIN SELECT RAISE(ABORT,'fixture'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.configure(self.authorize())
        self.assertFalse(self.policy.settings(self.scope)["enabled"])
        self.assertFalse(db.execute("SELECT * FROM proactive_grants").fetchone())
        db.execute("DROP TRIGGER break_receipt")
        saved = self.configure(self.authorize())
        db.execute("""CREATE TEMP TRIGGER break_event BEFORE INSERT ON proactive_events
                      BEGIN SELECT RAISE(ABORT,'fixture'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.opportunity()
        self.assertEqual(self.policy.settings(self.scope), saved)
        self.assertFalse(db.execute("SELECT * FROM proactive_attempts").fetchone())

    def test_strict_completed_structure(self):
        for value in ("", "a"*121, "a\nb", "a\u2028b", "https://example.com", "www.example.org",
                      "tel:+123", "javascript:action", "例子.中国", "a\u202eb", "[工具]", "<tag>", " 你好", "\ud800"):
            with self.subTest(value=value), self.assertRaises(Rejected):
                result_text(json.dumps({"kind":"speak","text":value}))
        for raw in ('{"kind":"silent","text":""}', '{"kind":"silent","kind":"speak","text":"x"}',
                    '[]','{"action":"run"}','{"kind":"speak","text":"x","url":"a"}', "结果是 {}"):
            with self.subTest(raw=raw), self.assertRaises(Rejected):
                result_text(raw)
        self.assertIsNone(result_text('{"kind":"silent"}'))
        self.assertEqual(result_text(json.dumps({"kind":"speak","text":"🌞"*120})), "🌞"*120)


class UpgradeTests(unittest.TestCase):
    def test_v15_rows_and_failure_rollback(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"db"
            with patch("aetheria_m0.store.VERSION",15), closing(Store(path)) as old:
                _, scope = new_conversation(old)
                evidence = source(old, scope, "previous-chat", "我喜欢咖啡", reply="旧会话回复")
                candidate = old.memory.extract(scope.character_id,evidence)["candidate_id"]
                old.memory.review(scope.character_id,candidate,"approve",dict(action="accept",expected_version=1))
                old.persona.control(scope.character_id,"previous-style",dict(action="edit",field_id="expression_style",
                                   expected_persona_version=1,value={"value":"既有风格","scene":"合成场景"}))
                with old.db:
                    old.db.execute("INSERT INTO live_admissions VALUES('previous-chat','previous-grant','{}')")
                    old.db.execute("INSERT INTO proactive_settings VALUES(?,?,4,1,'rare',60,120,NULL,12345)",scope[:2])
                    old.db.execute("INSERT INTO proactive_receipts VALUES (?,?,?,'key','sha','{}')",scope)
                    old.db.execute("""INSERT INTO proactive_events(event_id,owner_id,character_id,conversation_id,
                        permission_version,conversation_version,context_generation,settings_version,surface_id,
                        policy_version,reason,message,due_at,created_at,expires_at,status)
                        VALUES('e',?,?,?,1,1,1,4,'p',1,'scheduled_check_in','hello',1,2,3,'closed')""",scope)
                tables = [name for name, in old.db.execute(
                    "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                before = {t: list(map(tuple,old.db.execute(f"SELECT * FROM {t}"))) for t in tables}
            sql = Path("aetheria_m0/migrations/016.sql").read_text()
            with patch.object(Path,"read_text",return_value=sql+"\nSELECT * FROM missing_fixture;"):
                with self.assertRaises(sqlite3.OperationalError):
                    Store(path)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],15)
                self.assertEqual(db.execute("SELECT * FROM proactive_events").fetchall(),before["proactive_events"])
            with closing(Store(path)) as store:
                for t, rows in before.items():
                    self.assertEqual([tuple(r)[:len(a)] for r,a in zip(store.db.execute(f"SELECT * FROM {t}"),
                                                                       rows,strict=True)],rows)
                self.assertEqual(store.db.execute("SELECT content_mode FROM proactive_settings").fetchone()[0],"local")
