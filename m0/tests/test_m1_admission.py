import asyncio
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.live import parse_route
from aetheria_m0.local_intent import Candidate, IntentTicket, object_query, rank_admitted
from aetheria_m0.model_gateway import ModelGateway
from aetheria_m0.schema_v2 import NAMED_REPLY, REPLY
from m0.tests.live_integration import configure


class Boundaries(unittest.TestCase):
    def test_grant_includes_protocol(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = configure(Path(tmp), SimpleNamespace(server_port=8123))
        def read(**fields):
            return parse_route(json.dumps({**cfg, **fields}).encode())
        self.assertEqual(read().grant, cfg["approved_scope"])
        self.assertFalse(read(reply_schema=NAMED_REPLY).grant)
        cfg.update(version=2, model="deepseek-flash", thinking_effort="low")
        cfg["approved_scope"] = read().grant
        old = read()
        for schema in (None, REPLY, "future", {}, 3):
            self.assertFalse(read(reply_schema=schema).grant)
        named = read(reply_schema=NAMED_REPLY)
        self.assertEqual(named.state, "approval_required")
        self.assertNotEqual(named.grant, old.grant)
        self.assertEqual(read().grant, old.grant)
        with patch.dict(os.environ, AETHERIA_TRIAL_KEY="fixture"):
            self.assertTrue(read(reply_schema=NAMED_REPLY, approved_scope=named.grant).enabled)

    def test_local_ranking_cannot_introduce_an_unseen_version(self):
        admitted = [Candidate("a", 3, "灯"), Candidate("b", 1, "漆")]
        def rank(query, candidates):
            self.assertEqual((query, candidates), ("原样问题", tuple(admitted)))
            return [("a", 3, 0.2), ("b", 1, 0.8)]
        self.assertEqual(rank_admitted("原样问题", admitted, rank)[0], ("b", 1, 0.8))
        self.assertFalse(rank_admitted("x", [], rank))
        for item in [("b", True, 0.8), ("b", 1, float("nan")), ("c", 1, 0.1), ("a", 2, 0.9),
                     ("a", 3, 0.2)]:
            with self.assertRaises(ValueError):
                rank_admitted("x", admitted, lambda *_: [("a", 3, 0.2), item])

    def test_explicit_objects_only(self):
        for selected in (None, (), ("白漆",), ("木",), ("榉木", "榉木")):
            self.assertEqual(object_query("榉木", selected).lookup, "none")
        query = object_query("那榉木呢？", ("榉木",))
        self.assertEqual((query.lookup, query.recall_topic, query.recall), ("object", None, ("榉木",)))


class AsyncIntent(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.gateway = ModelGateway()
        self.addAsyncCleanup(self.gateway.close)
        self.ticket = IntentTicket(("o", "c", "s"), "op", (1, 2, 3), 1, "route", "epoch")
        self.text = "想歇一会儿"
        self.allowed = True
        self.reached, self.release = asyncio.Event(), asyncio.Event()
        self.actions = []
        self.raw = json.dumps(dict(schema="intent_decision_v2", requester="owner", addressed_to_character=True,
                                  modality="effective", source_quote=self.text, confidence=.9,
                                  quiet_intent="pause_proactive", suggested_pause_minutes=90, lookup="none",
                                  topic=None, objects=[]))

    def authorized(self, ticket):
        return self.allowed and ticket == self.ticket

    async def infer(self, instruction, text, before_send):
        before_send()
        self.reached.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            pass  # hostile late result
        return self.raw

    def start(self):
        self.gateway.start_intent(self, self.ticket, self.text, lambda _: True,
                                  lambda _, d: self.actions.append(d))
        return self.gateway.intent_jobs[self.ticket.scope]

    async def test_revoked_in_flight(self):
        job = self.start()
        await asyncio.wait_for(self.reached.wait(), 1)
        self.allowed = False
        self.release.set()
        await job
        self.assertFalse(self.actions)

    async def test_cancelled_even_when_driver_returns(self):
        job = self.start()
        await asyncio.wait_for(self.reached.wait(), 1)
        self.gateway.supersede_intent(self.ticket.scope)
        await asyncio.gather(job, return_exceptions=True)
        self.assertFalse(self.actions)
        self.assertFalse(self.gateway.pending)

    async def test_denied_unspent_malformed_and_duplicate(self):
        good = self.raw
        self.allowed = False
        await self.start()
        self.assertFalse(self.reached.is_set())
        self.allowed = True
        self.raw = "{"
        self.release.set()
        await self.start()
        async def unspent(*_):
            return good
        self.infer = unspent
        await self.start()
        async def duplicate(_, text, guard):
            guard()
            guard()
            return good
        self.infer = duplicate
        await self.start()
        self.assertFalse(self.actions)
