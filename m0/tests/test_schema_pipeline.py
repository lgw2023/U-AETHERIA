import asyncio
import unittest

from aetheria_m0.model_gateway import ModelGateway
from aetheria_m0.schema_pipeline import Intent
from m0.tests.test_evidence_verifier import intent


class LocalDecision(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.gateway = ModelGateway()
        self.addAsyncCleanup(self.gateway.close)

    async def test_missing_broken_and_malformed(self):
        async def broken(*_):
            raise RuntimeError()

        async def malformed(*_):
            return "[]"

        for capability in (None, broken, malformed):
            self.assertEqual(await self.gateway.intent(capability, "继续聊"), Intent())
        self.assertFalse(self.gateway.pending)

    async def test_deadline_discards_late_pause(self):
        release = asyncio.Event()

        async def slow(_, text):
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                await release.wait()
                return intent(text)

        try:
            result = await asyncio.wait_for(self.gateway.intent(slow, "稍晚再来"), 1)
            self.assertEqual(result, Intent())
        finally:
            release.set()
        await asyncio.sleep(.01)
        self.assertFalse(self.gateway.pending or self.gateway.cancellations)

    async def test_cancellation_propagates(self):
        entered = asyncio.Event()

        async def slow(*_):
            entered.set()
            await asyncio.Future()

        task = asyncio.create_task(self.gateway.intent(slow, "稍晚再来"))
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await asyncio.sleep(.01)
        self.assertFalse(self.gateway.pending or self.gateway.cancellations)


def proposal(text, **fields):
    import json
    return json.dumps({**dict(schema="memory_extraction_v1", kind="fact", source_quote=text, topic="preference.other",
                       speaker="owner", subject="owner", action=None, object=text, condition=None,
                       beneficiary=None, time_scope=None, reported=False, negated=False, phase="standing",
                       target_id=None, target_version=None), **fields}, ensure_ascii=False)


class MemoryContract(unittest.TestCase):
    def test_extract(self):
        from aetheria_m0.schema_pipeline import memory_extraction
        text = "比起红漆，我更爱没上漆的榉木。"

        def result(**kw):
            return memory_extraction(proposal(text, **kw), text).disposition

        self.assertEqual(result(), "candidate")
        for fields in [dict(reported=True), dict(subject="external"), dict(speaker="character"),
                       dict(phase="planned"), dict(phase="completed"), dict(phase="uncertain"),
                       dict(phase="correction"), dict(beneficiary="我")]:
            self.assertEqual(result(**fields), "unrepresented")
        for fields in [dict(source_quote="榉木"), dict(topic="injected"), dict(negated=1), dict(time_scope="昨天"),
                       dict(target_id="unknown", target_version=1), dict(object="榉木板")]:
            self.assertEqual(result(**fields), "invalid")

    def test_query_binds_only_literal_spans(self):
        from aetheria_m0.schema_pipeline import intent_decision
        text = "以前说过榉木吗？"

        def terms(value):
            return intent_decision(intent(text, "none", recall=value), text).recall

        self.assertEqual(terms(["榉木"]), ("榉木",))
        for bad in (["陶瓷"], ["榉木", "榉木"], "榉木", [None], [False], [{}]):
            self.assertFalse(terms(bad))


class Rollout(unittest.TestCase):
    def test_both_switches_required(self):
        import os
        from contextlib import closing
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch

        from aetheria_m0.core import Core
        from aetheria_m0.store import Store
        from m0.tests.live_integration import configure

        for gateway, schema in [(False, False), (False, True), (True, False), (True, True)]:
            with TemporaryDirectory() as directory, patch.dict(os.environ, {}, clear=True):
                root = Path(directory)
                cfg = configure(root, SimpleNamespace(server_port=8111))
                os.environ[cfg["credential_ref"]] = "synthetic-only"
                if gateway:
                    os.environ["AETHERIA_UNIFIED_GATEWAY"] = "1"
                if schema:
                    os.environ["AETHERIA_SCHEMA_PIPELINE"] = "1"
                with closing(Store(root / "core.sqlite")) as store:
                    core = Core(SimpleNamespace(adapter="live", state=root), store)
                    self.assertEqual(core.schema, gateway and schema)
                    self.assertEqual(store.memory.schema_pipeline, core.schema)
