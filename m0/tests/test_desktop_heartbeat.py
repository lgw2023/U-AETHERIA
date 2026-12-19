"""The cheap transport ACK must never stand in for a fresh presentation lease."""
import asyncio
import socket
import unittest

from aetheria_m0.desktop import cadence, project
from aetheria_m0.identity import now_ms
from aetheria_m0.wire import receive, send
from m0.tests.test_avatar_signal import SignalFixture


class DesktopHeartbeat(SignalFixture, unittest.IsolatedAsyncioTestCase):
    async def test_idle_feedback_edges_are_not_heartbeats(self):
        from unittest.mock import patch
        from m0.tests.test_identity_conversation import complete
        from m0.tests.test_memory import source
        event = source(self.store, self.scope, "origin", "我喜欢咖啡")
        char = self.scope.character_id
        candidate = self.store.memory.extract(char, event)["candidate_id"]
        complete(self.store, self.scope, "prior", "private", "private")
        self.surface(surface="metal-" + "a"*32)
        app, child = socket.socketpair()
        reader, writer = await asyncio.open_unix_connection(sock=app)
        task = asyncio.create_task(project(self.core, child.detach(), 42))
        async def advance(frame):
            self.core.desktop_changed.set()
            await send(writer, dict(pid=42, frames=7, visible=False, desktop=True, poolPeak=0,
                                    nonce=frame["nonce"]))
            return await asyncio.wait_for(receive(reader), 1)
        try:
            first = await receive(reader)
            ping = await advance(first)
            self.assertTrue(ping["heartbeat"])
            self.store.memory.review(char, candidate, "save", dict(action="accept", expected_version=1))
            pulse = await advance(ping)
            self.assertEqual(first["packet"]["command_id"], pulse["packet"]["command_id"])
            self.assertTrue(pulse["packet"]["memoryCommittedPulse"])
            cleared = await advance(pulse)
            self.assertNotIn("memoryCommittedPulse", cleared["packet"])
            with patch.object(self.core.reflection, "inbox", return_value={"items":[{}]}):
                review = await advance(cleared)
                self.assertTrue(review["packet"]["hasPendingReflection"])
                ping = await advance(review)
                self.assertTrue(ping["heartbeat"])
            self.assertNotIn("hasPendingReflection", (await advance(ping))["packet"])
        finally:
            writer.close()
            await writer.wait_closed()
            await task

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
