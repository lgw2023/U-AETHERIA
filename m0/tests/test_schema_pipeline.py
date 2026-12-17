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
