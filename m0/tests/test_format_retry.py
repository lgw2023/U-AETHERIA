import json
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0 import format_retry as retry, growth_metrics
from aetheria_m0.identity import Rejected


class FormatRetry(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE memory_batches(attempt_id TEXT PRIMARY KEY,sent_at INTEGER)")
        self.calls, self.metrics = [], []
        self.valid = True
        self.limit = 3
        self.driver = SimpleNamespace(db=self.db, clock=lambda: 10, current=lambda: 1, grant=lambda _: 1,
                                      core=SimpleNamespace(background_send=self.guard, gateway=self),
                                      batches=SimpleNamespace(summary=lambda _: {"used": len(self.calls)}))

    def guard(self, table, key, deadline, check, clock):
        self.assertEqual(deadline, 2010)
        def admit():
            check()
            self.db.execute("INSERT INTO memory_batches VALUES (?,?)", (key, clock()))
        return admit

    async def messages(self, key, binding, instruction, body, guard):
        guard()
        self.calls.append((key, body))
        value = next(self.responses)
        if isinstance(value, Exception):
            raise value
        return value

    async def run_case(self, kind, *outputs):
        self.responses = iter(outputs)
        def check():
            if not self.valid:
                raise Rejected("authorization_changed")
        with patch.object(growth_metrics, "emit", lambda **row: self.metrics.append(row)):
            return await retry.messages(self.driver, "job", {"batch_limit": self.limit}, "prompt", "{}", check, kind)

    async def test_recover_once_per_wire_attempt(self):
        good = '{"schema":"memory_fidelity_v2","reviews":[]}'
        self.assertEqual(await self.run_case("batch_fidelity", "private-marker{", "[]", good), good)
        self.assertEqual(len(set(key for key, _ in self.calls)), 3)
        self.assertIn("JSON", self.calls[1][1])
        self.assertIn("顶层结构", self.calls[2][1])
        self.assertNotIn("private-marker", str((self.metrics, self.calls)))
        self.assertEqual([r["retry_recovered"] for r in self.metrics], [0, 0, 1])
        self.assertEqual(sum(r["first_parsed"] for r in self.metrics), 0)
        self.assertEqual(sum(r["format_failed"] for r in self.metrics), 2)

    def test_partial_fidelity_verdict_is_never_rerolled(self):
        raw = '{"schema":"memory_fidelity_v2","reviews":[{"id":1,"id":2,"verdict":"pass"}]}'
        self.assertIsNone(retry.failure("batch_fidelity", raw))

    async def test_reflection_mood_enum_is_schema_not_evidence(self):
        data = dict(schema="companionship_v1", mood="warm", positive=False, summary="有点紧张",
                    corrections=dict(interaction_preference=False, expression_style=False), proposal=None)
        raw = json.dumps(data)
        bad = json.dumps(dict(data, mood="gentle"))
        self.assertEqual(await self.run_case("reflection", bad, raw), raw)
        self.assertIn("mood", self.calls[1][1])
        self.assertEqual(self.metrics[-1]["retry_recovered"], 1)
        with self.assertRaises(Rejected):
            retry.failure("reflection", json.dumps(dict(data, mood="gentle", stops=[{"slot": 1}])))

    def test_organic_veto_survives_shape_errors(self):
        for verdict in ("refute", "unrelated"):
            raw = json.dumps(dict(schema="organic_v1", verdict=verdict, scene="", direction=""))
            self.assertIsNone(retry.failure("organic", raw))
        for verdict in ("refute", "unrelated", "counter", "privacy", "boundary"):
            with self.assertRaises(Rejected):
                retry.failure("organic", '{"verdict":"' + verdict + '","verdict":"related"}')
        for fields in (dict(id=99), dict(id=True), dict(id=None), dict(id=1, boundary=True),
                       dict(id=1, reason="privacy"),
                       dict(id=1, direction="我的银行卡密码是123456")):
            with self.assertRaises(Rejected):
                retry.failure("organic", json.dumps(dict(verdict="related", **fields), ensure_ascii=False),
                              candidates={1: {}})
        self.assertEqual(retry.failure("organic", '{"verdict":"related"}'), "schema")

    async def test_organic_enum_cap(self):
        bad = '{"schema":"organic_v1","verdict":"related","scene":"","direction":""}'
        with self.assertRaises(Rejected):
            await self.run_case("organic", bad, bad, bad)
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(sum(r["retry_recovered"] for r in self.metrics), 0)

    async def test_cap(self):
        with self.assertRaises(Rejected):
            await self.run_case("chapters", "{", "{}", "{")
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(sum(r["retry_recovered"] for r in self.metrics), 0)

    async def test_budget(self):
        self.limit = 1
        with self.assertRaisesRegex(Rejected, "budget"):
            await self.run_case("reflection", "{")
        self.assertEqual(len(self.calls), 1)

    async def test_revoke(self):
        send = self.messages
        async def revoke(*args):
            raw = await send(*args)
            self.valid = False
            return raw
        self.messages = revoke
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            await self.run_case("opening_mention", "{")
        self.assertEqual(len(self.calls), 1)

    async def test_no_retry_on_transport_error(self):
        with self.assertRaises(TimeoutError):
            await self.run_case("reflection", TimeoutError())
        self.assertEqual(len(self.calls), 1)

    async def test_evidence_and_rejection_stay_outside_loop(self):
        invalid = dict(schema="chapters_v2", groups=[{"points": [{"id": 999}]}],
                       evidence=[999], proposals=None, signals=[])
        raw = json.dumps(invalid)
        self.assertEqual(await self.run_case("chapters", raw), raw)
        self.assertEqual(self.metrics[0]["first_parsed"], 1)
        for kind, obj in (
            ("batch_fidelity", dict(schema="memory_fidelity_v2", reviews=[dict(verdict="sensitive")])),
            ("reflection", dict(schema="companionship_v1", mood="neutral", positive=False, summary="原文",
                                corrections=dict(interaction_preference=False, expression_style=False),
                                stops=[{"slot": 99}], proposal=None)),
            ("response_status", dict(schema="reply_status_v1", topic="无依据", addressed=False)),
            ("owner_schedule", dict(schema="care_calendar_v1", state="declined")),
            ("invitation_review", {"schema": "care_audit_v1", "pass": False, "reason": "privacy"}),
            ("schedule_invitation", dict(kind="silent")),
        ):
            self.assertIsNone(retry.failure(kind, json.dumps(obj)))

    def test_malformed_negative_output_is_terminal(self):
        for raw in ('{"verdict":"sensitive"}', '{"stops":[{"slot":1}]}', '{"kind":"boundary"}',
                    '{"reason":"privacy"}', '{"summary":"我的银行卡密码是123456。"}'):
            with self.assertRaises(Rejected):
                retry.failure("chapters", raw)

    async def test_extraction_overflow_retries_before_source_validation_only(self):
        overflow = [{"source": i % 3 + 1, "state": "confirmed"} for i in range(13)]
        def batch(items):
            return json.dumps(dict(schema="memory_batch_v1", items=items))
        raw = batch(overflow[:12])
        self.assertEqual(await self.run_case("extraction", batch(overflow), raw), raw)
        self.assertIn("12", self.calls[1][1])
        self.assertEqual([r["lane"] for r in self.metrics], ["extraction"] * 2)
        self.assertEqual(self.metrics[-1]["retry_recovered"], 1)
        for veto in (dict(basis="sensitive"), dict(state="ended"), dict(kind="boundary")):
            with self.assertRaisesRegex(Rejected, "invalid_output"):
                retry.failure("extraction", batch([veto, *overflow]))
        self.assertIsNone(retry.failure("extraction", batch([dict(source=999)])))

    async def test_chapter_dangling_evidence_without_boundary(self):
        empty = dict(schema="chapters_v2", evidence=[], groups=[], proposals=None, signals=[])
        bad = dict(empty, evidence=[1])
        self.assertEqual(await self.run_case("chapters", json.dumps(bad), json.dumps(empty)), json.dumps(empty))
        self.assertIn("groups", self.calls[1][1])
        self.assertIsNone(retry.failure("chapters", json.dumps(dict(bad, signals=[dict(kind="boundary")]))))
