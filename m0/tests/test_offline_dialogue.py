import asyncio
import unittest

from aetheria_m0.__main__ import main, parser
from aetheria_m0.offline_dialogue import OfflineDialogue
from aetheria_m0.wire import ProtocolError


class OfflineTest(unittest.IsolatedAsyncioTestCase):
    async def test_only_mock(self):
        args = ["--state", ".", "start", "--offline-dialogue", "--adapter"]
        for adapter in ("dsh", "live"):
            with self.assertRaisesRegex(ProtocolError, "requires_mock"):
                await main(parser().parse_args(args + [adapter]))

    async def test_cancel_in_flight(self):
        async with OfflineDialogue.open(None, "local") as adapter:
            await adapter.submit("你好，栖光。")
            self.assertEqual((await adapter.next_event())["event"], "turn")
            self.assertEqual((await adapter.next_event())["event"], "attempt")
            self.assertTrue(await adapter.cancel(adapter.target))
            result = await asyncio.wait_for(adapter.next_event(), 1)
            self.assertEqual(result["kind"], "aborted")
            self.assertFalse(result["messages"])
