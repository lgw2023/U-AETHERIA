"""The cheap transport ACK must never stand in for a fresh presentation lease."""
import asyncio
import socket
import unittest

from aetheria_m0.desktop import cadence, project
from aetheria_m0.identity import now_ms
from aetheria_m0.wire import receive, send
from m0.tests.test_avatar_signal import SignalFixture


class DesktopHeartbeat(SignalFixture, unittest.IsolatedAsyncioTestCase):
    async def test_quiet_wake_preflight_and_expiry(self):
        self.change()
        self.surface(surface="metal-" + "a"*32)
        app, child = socket.socketpair()
        reader, writer = await asyncio.open_unix_connection(sock=app)
        task = asyncio.create_task(project(self.core, child.detach(), 42))
        try:
            async with asyncio.timeout(4):
                frame = await receive(reader)
                receipt = self.proactive.desktop
                self.assertEqual(cadence(self.core, receipt, None), 1)
                state = dict(pid=42, frames=7, visible=True, desktop=True, poolPeak=0)
                await send(writer, dict(state, nonce=frame["nonce"], acceptedSequence=0,
                    binding=frame["binding"], wall=now_ms(), gesture="idle", phase="idle",
                    window=1, anchor=[10, 20, 30, 40, 1]))
                ping = await receive(reader)
                self.assertEqual(set(ping), {"nonce", "epoch", "heartbeat"})
                self.assertNotEqual(ping["nonce"], frame["nonce"])
                self.age(700)
                self.assertFalse(receipt.available(self.proactive.presence))
                self.core.active = "turn"
                self.core.desktop_changed.set()
                await send(writer, dict(state, nonce=ping["nonce"]))
                fresh = await asyncio.wait_for(receive(reader), .5)
                self.assertNotIn("heartbeat", fresh)
                self.assertFalse(receipt.available(self.proactive.presence))
                self.core.active = None
                self.age(self.status()["settings"]["next_due"] - self.wall - 1200)
                self.assertLess(cadence(self.core, receipt, None), .65)
        finally:
            writer.close()
            await writer.wait_closed()
            await task
