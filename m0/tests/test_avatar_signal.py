import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.avatar_signal import AvatarProjection
from aetheria_m0.core import Core
from aetheria_m0.history import build
from aetheria_m0.identity import Rejected, now_ms
from aetheria_m0.proactive import STAGES
from m0.tests import test_social_companion as social
from m0.tests.test_identity_conversation import complete
from m0.tests.test_proactive import ProactiveFixture


class SignalFixture(ProactiveFixture):
    apply = social.DailyTests.apply
    evaluate = social.DailyTests.evaluate

    def setUp(self):
        super().setUp()
        self.enterContext(patch.dict(os.environ, AETHERIA_EMOTION_PROJECTION="1"))
        self.binding = dict(owner_id=self.scope.owner_id, character_id=self.scope.character_id)
        self.core = Core(SimpleNamespace(adapter="mock"), self.store)
        self.core.proactive = self.proactive
        self.preview = AvatarProjection(self.core, self.scope, 3, companion_surface="first")


class SignalTests(SignalFixture, unittest.IsolatedAsyncioTestCase):
    async def test_stream_scope_retirement_and_validation(self):
        self.assertIsNone(await self.preview.snapshot())
        self.store.submit("op", "private text", scope=self.scope)
        first = await self.preview.snapshot()
        self.assertEqual(first["phase"], "listening")
        self.store.record_context("session", build(self.store, self.scope)[1], self.scope)
        self.store.claim("session")
        self.store.bound("op", "private-id")
        thinking = await self.preview.snapshot()
        self.assertEqual(thinking["phase"], "thinking")
        self.assertNotEqual(first["command_id"], thinking["command_id"])
        self.core.deltas.append({"id": "op", "text": "private reply"})
        active = await self.preview.snapshot()
        self.assertEqual(active["phase"], "speaking")
        self.assertNotEqual(active["command_id"], first["command_id"])
        self.assertNotIn("private", json.dumps(active))
        self.assertEqual(active["presentation_generation"], 3)
        self.assertEqual(active["core_epoch"], self.core.generation)
        with patch("aetheria_m0.presentation.now_ms", return_value=now_ms()+3000):
            with self.assertRaises(Rejected):
                await self.preview.snapshot()
        await self.preview.retire()
        with self.assertRaises(Rejected):
            await self.preview.snapshot()

    async def test_reply_is_local_optional_and_reversible(self):
        complete(self.store, self.scope, "first", "private", "reply")
        before = self.store.db.total_changes
        for invalid in [None, {}, [], "SAD", "sad ", "invalid"]:
            self.preview.show_reply("first", invalid)
            self.assertNotIn("turnExpression", await self.preview.snapshot())
        self.preview.show_reply("first", "comfort")
        packet = await self.preview.snapshot()
        self.assertIsNone(packet["style"])
        self.assertEqual(packet["turnExpression"], "comfort")
        self.assertNotIn("turnExpression", await AvatarProjection(self.core, self.scope, 4).snapshot())
        self.preview.playback(True)
        with patch("aetheria_m0.avatar_signal.monotonic", return_value=float("inf")):
            self.assertEqual((await self.preview.snapshot())["turnExpression"], "comfort")
            self.preview.playback(False)
            self.assertNotIn("turnExpression", await self.preview.snapshot())
        self.preview.show_reply("first", "happy")
        with patch("aetheria_m0.avatar_signal.monotonic", return_value=float("inf")):
            self.assertNotIn("turnExpression", await self.preview.snapshot())
        self.assertEqual(before, self.store.db.total_changes)
        self.preview.show_reply("first", "sad")
        self.store.submit("second", "next", scope=self.scope)
        self.assertNotIn("turnExpression", await self.preview.snapshot())

    async def test_projection_requires_permission_and_strips_reasons(self):
        item = social.approved(self.store, self.scope, ["我们一起完成了阅读计划"])
        cid = self.evaluate("emotion", item)["candidate_id"]
        self.apply("emotion", "accept", 0, candidate_id=cid)
        complete(self.store, self.scope, "prior", "private", "private")
        self.assertIsNone((await self.preview.snapshot())["style"])
        self.apply("emotion", "use", 0, enabled=True)
        row = await self.preview.snapshot()
        self.assertEqual(row["style"], dict(state="engaged", intensity="moderate"))
        self.assertEqual(set(row), {"style", "invite", "phase", "core_epoch", "presentation_generation",
                                    "sequence", "command_id", "expires_at"})
        self.apply("emotion", "stop", 1)
        self.assertIsNone((await self.preview.snapshot())["style"])

    async def test_feedback_is_scoped_minimal_and_not_replayed(self):
        from m0.tests.test_memory import scopes_card
        complete(self.store, self.scope, "prior", "private", "private")
        other = scopes_card(self.store, self.scope.character_id)
        social.approved(self.store, other, ["我喜欢咖啡"])
        self.assertNotIn("memoryCommittedPulse", await self.preview.snapshot())
        memory = social.approved(self.store, self.scope, ["我们一起完成了阅读计划"])
        row = await self.preview.snapshot()
        self.assertIs(row["memoryCommittedPulse"], True)
        self.assertNotIn(memory, json.dumps(row))
        self.assertNotIn("阅读", json.dumps(row, ensure_ascii=False))
        self.assertNotIn("memoryCommittedPulse", await self.preview.snapshot())
        rebound = AvatarProjection(self.core, self.scope, 5)
        self.assertNotIn("memoryCommittedPulse", await rebound.snapshot())
        self.store.memory.review(self.scope.character_id, memory, "forget",
                                 dict(action="forget", expected_version=1))
        self.assertNotIn("memoryCommittedPulse", await self.preview.snapshot())

    async def test_review_presence_only_after_validation(self):
        complete(self.store, self.scope, "prior", "private", "private")
        with patch.object(self.core.reflection, "inbox", return_value={
                "items": [{"id":"private", "reason":"private"}]}) as inbox:
            row = await self.preview.snapshot()
            inbox.assert_called_once_with(self.scope, 2**63-1)
            self.assertIs(row["hasPendingReflection"], True)
            self.assertNotIn("private", json.dumps(row))
        self.assertNotIn("hasPendingReflection", await self.preview.snapshot())

    async def test_only_displayed_current_invitation(self):
        complete(self.store, self.scope, "prior", "private", "private")
        self.wall = now_ms() - 3600000
        self.change()
        self.due()
        event = self.event()
        self.surface("claim", event_id=event)
        self.assertIsNone((await self.preview.snapshot())["invite"])
        self.stage(event, "displayed", STAGES)
        self.assertEqual((await self.preview.snapshot())["invite"], {"event_id": event})
        other = AvatarProjection(self.core, self.scope, 4, companion_surface="other")
        self.assertIsNone((await other.snapshot())["invite"])
        self.stage(event, "closed")
        self.assertIsNone((await self.preview.snapshot())["invite"])
