"""Standalone signal projection fixture. Use MetalPreview and a trusted avatar."""
import asyncio
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import unittest

from aetheria_m0.history import build
from aetheria_m0.identity import now_ms
from aetheria_m0.proactive import STAGES
from m0.tests import test_avatar_signal as signals
from m0.tests import test_social_companion as social


class PreviewWindow(signals.SignalFixture, unittest.IsolatedAsyncioTestCase):
    async def receive(self):
        result = await asyncio.to_thread(select.select, [self.child.stdout], [], [], 35)
        self.assertTrue(result[0], "window timeout")
        line = self.child.stdout.readline()
        self.assertTrue(line, "window fell back to the original surface")
        result = json.loads(line)
        self.assertTrue(result["visible"])
        return result

    async def send(self, packet):
        print(json.dumps(packet), file=self.child.stdin, flush=True)
        return await self.receive()

    async def show(self, phase, style=None):
        packet = await self.preview.snapshot()
        self.assertEqual(packet["phase"], phase)
        before = await self.send(packet)
        self.assertTrue(before["accepted"])
        for _ in range(30):
            await asyncio.sleep(.04)
            state = await self.send(None)
            visible_change = phase != "idle" or style or state["pulsing"]
            if (state["displayed"] == packet["sequence"] and
                    (not visible_change or state["modulated"] > before["modulated"])):
                break
        self.assertEqual(state["displayed"], packet["sequence"])
        if visible_change:
            self.assertGreater(state["modulated"], before["modulated"])
        self.assertEqual((state["phase"], state["style"]), (phase, style))
        print(json.dumps(state), flush=True)
        return packet, state

    async def test_live_projection(self):
        env = {k:os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "USER") if k in os.environ}
        # Real hover can occupy the whole modulation window. Pointer tests run separately.
        env["AVATAR_PROJECTION_ONLY"] = "1"
        with subprocess.Popen([window, page, json.dumps(self.preview.binding)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True, env=env) as child:
            self.child = child
            try:
                ready = await self.receive()
                self.assertTrue(ready["ready"])
                print(json.dumps(dict(ready, app=child.pid)), flush=True)
                mid = social.approved(self.store, self.scope, ["我们一起完成了阅读计划"])
                cid = self.evaluate("emotion", mid)["candidate_id"]
                self.apply("emotion", "accept", 0, candidate_id=cid)
                self.apply("emotion", "use", 0, enabled=True)
                first, _ = await self.show("idle", "engaged")
                self.apply("emotion", "stop", 1)
                await self.show("idle")
                self.store.submit("op", "synthetic input", scope=self.scope)
                await self.show("listening")
                self.store.record_context("session", build(self.store, self.scope)[1], self.scope)
                self.store.claim("session")
                self.store.bound("op", "test-message")
                await self.show("thinking")
                self.core.deltas.append({"id": "op", "text": "synthetic reply"})
                speaking, _ = await self.show("speaking")
                for patch in [dict(core_epoch="0"*32),dict(presentation_generation=2),
                              dict(command_id=first["command_id"]), dict(expires_at=now_ms()-1)]:
                    self.assertFalse((await self.send({**speaking, "sequence": 100, **patch}))["accepted"])
                self.store.settle("op", "completed", [])
                self.wall = now_ms() - 3600000
                self.change()
                self.due()
                event = self.event()
                self.surface("claim", event_id=event)
                _, state = await self.show("idle")
                self.assertEqual(state["pulses"], 0)
                self.stage(event, "displayed", STAGES)
                packet, state = await self.show("idle")
                self.assertTrue(state["pulsing"])
                self.assertFalse((await self.send(packet))["accepted"])
                await asyncio.sleep(.75)
                _, state = await self.show("idle")
                self.assertEqual(state["pulses"], 1)
                self.assertFalse(state["pulsing"])
                self.stage(event, "closed")
                await self.show("idle")
                await asyncio.sleep(2.15)
                expired = await self.send(None)
                self.assertEqual(expired["displayed"], 0)
                self.assertEqual(expired["pulses"], 1)
                print(json.dumps(expired), flush=True)
            finally:
                child.stdin.close()
                try:
                    await asyncio.to_thread(child.wait, 5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    raise
                await self.preview.retire()
            self.assertEqual(child.returncode, 0)


if __name__ == "__main__":
    window, page = [Path(name).resolve(strict=True) for name in sys.argv[1:]]
    unittest.main(argv=[sys.argv[0]])
