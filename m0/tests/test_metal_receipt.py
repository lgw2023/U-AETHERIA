"""Controlled clock and child replies. No window or provider is implied here."""
import asyncio
import unittest
from unittest.mock import patch

from aetheria_m0 import dev_metal
from aetheria_m0.identity import now_ms, Rejected
from aetheria_m0.proactive import STAGES
from m0.tests.test_avatar_signal import SignalFixture
from m0.tests import test_proactive_generation as generation


class ReceiptTests(SignalFixture, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        super().setUp()
        self.wall = now_ms()
        self.change()
        self.age(3599000)
        self.pet = "b" * 32
        self.metal = "metal-" + self.pet
        self.surface(surface=self.metal)
        self.preview = dev_metal.BoundProjection(self.core, dev_metal.binding(self.core), 7, "a"*64)
        self.preview.companion_surface = None
        self.proactive.desktop = self.preview.receipt = self.receipt = dev_metal.DesktopReceipt(self.preview)
        self.age(1000)
        self.state = dict(binding=self.preview.binding, accepted=True, desktop=True, visible=True,
                          gesture="idle", phase="idle", window=13, pid=41, anchor=[-450,70,210,280,2],
                          frames=14, displayed=1, acceptedSequence=0, wall=now_ms())
        self.receipt.observe(None, self.state)

    async def claim(self):
        self.proactive.tick()
        self.event_id = self.surface(surface=self.metal)["event_id"]
        self.key = dict(surface=self.metal, event_id=self.event_id)
        self.assertEqual(self.surface("claim", **self.key)["status"], "claimed")
        self.assertEqual(self.surface("claim", **self.key), {})
        self.assertTrue(self.surface("validate", **self.key)["valid"])
        self.frame = dict(generation=7, event=self.event_id, sequence=1, window=13, frame=12,
                          drawable=5, pulse=.31, pixels="f"*64, wall=now_ms(), source="redraw",
                          drawn=True, presentedTime=0)
        await self.reply(None)

    async def reply(self, proof, **changes):
        packet = await self.preview.snapshot()
        self.receipt.sending(packet)
        self.receipt.observe(packet, {**self.state, "acceptedSequence":packet["sequence"],
                                      "wall":now_ms(), "proof":proof, **changes})

    def display(self):
        return self.surface("settle", **self.key, action="displayed", stages=STAGES,
                            visual=self.visual)

    async def confirm(self, live, **changes):
        self.visual = self.receipt.visual
        request = dict(event_id=self.event_id, visual=self.visual)
        task = asyncio.create_task(self.receipt.fence(request))
        await asyncio.sleep(0)
        await self.reply(self.frame, **changes)
        await task
        with patch.object(dev_metal, "panels_live", return_value=live):
            return self.display()

    async def test_redraw_once_duplicate_frame_and_retire(self):
        await self.claim()
        await self.reply(self.frame)
        await self.reply(self.frame)
        self.assertEqual(self.receipt.visual["resource"], "metal/invite-redraw")
        receipt = await self.confirm(True)
        self.assertEqual(receipt["status"], "displayed")
        self.assertEqual(self.display(), receipt)
        self.assertEqual(self.surface("event", **self.key)["stages"], STAGES)
        self.surface("retire", surface=self.metal)
        self.assertNotIn("event_id", self.surface(surface=self.pet))
        self.assertIsNone(self.proactive.open_event())

    async def test_timestamp_source_and_bubble_failure(self):
        await self.claim()
        self.frame.update(source="presented", presentedTime=3.5, drawn=False)
        await self.reply(self.frame)
        self.assertEqual(self.receipt.visual["resource"], "metal/invite-presented")
        with self.assertRaises(Rejected):
            await self.confirm(False)
        self.assertIsNone(self.surface("event", **self.key)["displayed_at"])
        failed = self.surface("settle", **self.key, action="failed", stages=[])
        self.assertEqual(failed["status"], "suppressed")

    async def test_zero_timestamp_requires_real_draw(self):
        await self.claim()
        await self.reply(dict(self.frame, drawn=False))
        self.assertIsNone(self.receipt.visual)
        self.assertEqual(self.surface("event", **self.key)["outcome"], "surface_unavailable")

    async def test_old_generation(self):
        await self.claim()
        await self.reply(dict(self.frame, generation=6))
        self.assertIsNone(self.proactive.open_event())

    async def test_other_event(self):
        await self.claim()
        await self.reply(dict(self.frame, event="e"*32))
        self.assertIsNone(self.proactive.open_event())

    async def test_out_of_order(self):
        await self.claim()
        await self.reply(self.frame, acceptedSequence=1)
        self.assertIsNone(self.proactive.open_event())

    async def test_zero_amplitude(self):
        await self.claim()
        await self.reply(dict(self.frame, pulse=0))
        self.assertIsNone(self.proactive.open_event())

    async def test_callback_alone_then_timeout(self):
        await self.claim()
        await self.reply(None, callbacks=17, completed=17, displayed=2)
        self.assertIsNone(self.receipt.visual)
        self.age(2300)
        self.assertIsNone(await self.preview.snapshot())
        self.proactive.tick()
        self.assertIsNone(self.proactive.open_event())

    async def test_hidden_during_settlement(self):
        await self.claim()
        await self.reply(self.frame)
        with self.assertRaises(Rejected):
            await self.confirm(True, visible=False)
        self.assertIsNone(self.surface("event", **self.key)["displayed_at"])

    async def test_gesture_prevents_admission(self):
        self.receipt.observe(None, dict(self.state, gesture="drag"))
        self.proactive.tick()
        self.assertEqual(self.status()["latest"]["outcome"], "surface_unavailable")

    async def test_switch_revokes_old_attempt(self):
        from m0.tests.test_identity_conversation import new_conversation
        await self.claim()
        await self.reply(self.frame)
        self.surface("retire", surface=self.metal)
        _, self.scope = new_conversation(self.store)
        self.fields = self.scope._asdict()
        self.surface(surface=self.metal)
        with self.assertRaises(dev_metal.BindingChanged):
            await self.preview.snapshot()
        self.assertFalse(self.receipt.available(self.proactive.presence))
        self.assertIsNone(self.proactive.open_event())

    async def test_movement_during_fence(self):
        await self.claim()
        await self.reply(self.frame)
        with self.assertRaises(Rejected):
            await self.confirm(True, anchor=[6,70,210,280,1])
        self.assertIsNone(self.proactive.open_event())

    async def test_stalled_pipe(self):
        await self.claim()
        await self.reply(self.frame)
        with self.assertRaises(Rejected):
            await self.receipt.fence(dict(event_id=self.event_id, visual=self.receipt.visual))
        self.assertIsNone(self.surface("event", **self.key)["displayed_at"])


class BudgetTests(unittest.TestCase):
    setUp = generation.GenerationTests.setUp
    boot = generation.GenerationTests.boot
    configure = generation.GenerationTests.configure
    authorize = generation.GenerationTests.authorize

    def test_model_admission_cannot_be_recharged_by_callbacks_or_repair(self):
        self.configure(self.authorize(total=1))
        surface = "metal-" + "c"*32
        presence = dict(surface_id=surface, available=True)
        self.policy.delivery("proactive_presence", self.scope, presence)
        projection = dev_metal.BoundProjection(self.core, dev_metal.binding(self.core), 1, "d"*64)
        desk = self.policy.desktop = dev_metal.DesktopReceipt(projection)
        desk.idle = True
        desk.until = self.policy.monotonic()+1
        now = self.policy.clock()
        with self.store.db:
            self.policy.schedule(self.policy.presence, self.policy.settings(self.scope), now, now, None)
            event = self.policy.open_event()["event_id"]
            self.store.db.execute("UPDATE proactive_events SET message='hello' WHERE event_id=?", (event,))
            self.driver.finish(event, "speak")
        key = dict(surface_id=surface, event_id=event)
        for _ in range(3):
            self.policy.delivery("proactive_claim", self.scope, key)
            self.policy.delivery("proactive_validate", self.scope, key)
        desk.invalidate()
        self.policy.delivery("proactive_retire", self.scope, dict(surface_id=surface))
        self.policy.delivery("proactive_presence", self.scope, presence)
        self.assertEqual(self.driver.review(self.scope)["used"], 1)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM proactive_attempts").fetchone()[0], 1)
        self.assertIsNone(self.policy.open_event())
