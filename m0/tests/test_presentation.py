"""Read-only Spike B projection through the normal scoped Core command."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.core import Core
from aetheria_m0.history import build
from aetheria_m0.outfits import LEASE, PROFILE, package
from aetheria_m0.store import Rejected, Store
from m0.tests.test_identity_conversation import complete, new_conversation


class PresentationTests(unittest.IsolatedAsyncioTestCase):
    async def test_source_scope_archive_and_authority_are_enforced(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        first, scope = new_conversation(store)
        _, other = new_conversation(store)
        complete(store, scope, "op", "private input", "private reply")
        core = Core(SimpleNamespace(adapter="mock"), store)
        fields = {
            "method": "presentation_intent",
            "operation": "op",
            "generation": 4,
            "outfit_id": "sample",
            "character_id": first["character_id"],
            "conversation_id": scope.conversation_id,
        }
        store.db.execute("PRAGMA query_only=ON")
        item = await core.command(fields)
        self.assertEqual(item["turn_id"], store.get("op")["turn_id"])
        self.assertEqual(item["channel"], "portrait")
        self.assertEqual(item["semantic_state"], "idle")
        self.assertIsNone(item["playback_id"])
        self.assertNotIn("private", str(item))
        self.assertEqual((await core.command(fields))["command_id"], item["command_id"])
        self.assertTrue(
            store.db.execute(
                "SELECT 1 FROM experience_sources WHERE source_event_id=? AND character_id=?",
                (item["source_event_id"], scope.character_id),
            ).fetchone()
        )
        with self.assertRaises(Rejected):
            await core.command(
                fields | {"character_id": other.character_id, "conversation_id": other.conversation_id}
            )
        with self.assertRaises(Rejected):
            await core.command(fields | {"generation": False})
        receipt = fields | {"method": "presentation_receipt", "command_id": item["command_id"],
                            "core_epoch": item["core_epoch"]}
        ack = await core.command(receipt)
        self.assertTrue(ack["acknowledged"])
        self.assertEqual(await core.command(receipt), ack)
        for stale in ({"generation": 3}, {"core_epoch": "retired"}, {"command_id": "unknown"}):
            with self.assertRaises(Rejected):
                await core.command(receipt | stale)
        restarted = Core(SimpleNamespace(adapter="mock"), store)
        with self.assertRaises(Rejected):
            await restarted.command(receipt)
        self.assertNotEqual((await restarted.command(fields))["command_id"], item["command_id"])
        store.db.execute("PRAGMA query_only=OFF")
        store.conversations.set_state(scope, "archived", store.withdraw_queued)
        with self.assertRaises(Rejected):
            await core.command(fields)


class WorkshopTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        _, self.scope = new_conversation(self.store)
        self.core = Core(SimpleNamespace(adapter="mock"), self.store)
        self.binding = dict(character_id=self.scope.character_id, conversation_id=self.scope.conversation_id,
                            generation=3, surface_id="a" * 64, method="workshop_state")
        self.done = ["accepted", "started", "visual_committed", "completed"]

    def receipt(self, item, stages):
        keys = ("command_id", "core_epoch", "turn_id", "operation")
        return self.binding | {k: item[k] for k in keys} | dict(method="workshop_receipt", stages=stages)

    async def test_quiet_company_has_a_temporary_calm_pose_without_text(self):
        command = self.core.command
        who = dict(character_id=self.scope.character_id, conversation_id=self.scope.conversation_id)
        self.core.proactive.monotonic = lambda: 17
        complete(self.store, self.scope, "prior", "上个话题", "先前的回复")
        request = dict(method="presentation_intent", generation=2, outfit_id="sample", **who)
        await command(dict(method="submit", operation="quiet", text="安静陪我一会儿，不用回复。", **who))
        item = await command(self.binding)
        self.assertEqual(item["semantic_state"], "attentive")
        self.assertNotIn("安静", str(item))
        self.assertEqual((await command(dict(request, operation="prior")))["semantic_state"], "idle")
        self.assertEqual((await command(dict(request, operation="quiet")))["semantic_state"], "attentive")
        await command(dict(method="submit", operation="ack", text="嗯。", **who))
        new_item = await command(self.binding)
        self.assertEqual((new_item["operation"], new_item["semantic_state"]), ("ack", "attentive"))
        self.assertNotEqual(item["command_id"], new_item["command_id"])
        self.core.proactive.monotonic = lambda: 318
        with self.assertRaisesRegex(Rejected, "stale_presentation"):
            await command(self.receipt(new_item, self.done) | {"method": "workshop_validate"})
        self.assertEqual((await command(self.binding))["semantic_state"], "idle")

    async def test_static_draw_checks_current_operation_pose_and_outfit_lease(self):
        command = self.core.command
        profile = dict(character_id=self.scope.character_id, profile_id=PROFILE)
        opened = await command(dict(method="outfit_open", **profile))
        lease = {k: opened[k] for k in LEASE}
        result = await command(dict(method="outfit_begin", **lease, **package("base")))
        active = await command(dict(method="outfit_frame", **result["ticket"]))
        self.binding["outfit_scope"] = dict(character_id=self.scope.character_id,
                                             renderer_lease=lease["lease"], **active)
        self.store.submit("op", "synthetic", scope=self.scope)
        item = await command(self.binding)
        receipt = self.receipt(item, self.done)
        validate = receipt | {"method": "workshop_validate"}
        self.assertEqual(await command(validate), {"valid": True})
        self.store.record_context("session", build(self.store, self.scope)[1], self.scope)
        self.store.claim("session")
        with self.assertRaisesRegex(Rejected, "stale_presentation"):
            await command(validate)
        thinking = await command(self.binding)
        self.store.submit("newer", "synthetic", scope=self.scope)
        with self.assertRaisesRegex(Rejected, "stale_presentation"):
            await command(self.receipt(thinking, self.done) | {"method": "workshop_validate"})
        await command(dict(method="outfit_open", **profile))
        for stale in (validate, receipt, self.binding):
            with self.assertRaisesRegex(Rejected, "stale_binding"):
                await command(stale)

    async def test_bound_submission_order_and_scope_isolation(self):
        self.assertEqual(await self.core.command(self.binding), {"semantic_state": "idle"})
        _, other_character = new_conversation(self.store)
        other_conversation = self.scope._replace(conversation_id=self.store.conversations.create(
            self.scope.character_id)["conversation_id"])
        for idx, scope in enumerate((self.scope, other_character, other_conversation)):
            self.store.submit("op" + str(idx), "private", scope=scope)
        first = await self.core.command(self.binding)
        self.assertEqual((first["operation"], first["semantic_state"]), ("op0", "attentive"))
        self.store.record_context("session", build(self.store, self.scope)[1], self.scope)
        self.store.claim("session")
        self.store.submit("later", "private", scope=self.scope)
        self.store.settle("op0", "completed", [])
        newer = await self.core.command(self.binding)
        self.assertEqual(newer["operation"], "later")
        with self.assertRaisesRegex(Rejected, "stale_presentation"):
            await self.core.command(self.receipt(first, self.done))
        self.store.conversations.set_state(self.scope, "archived", self.store.withdraw_queued)
        with self.assertRaisesRegex(Rejected, "scope_inactive"):
            await self.core.command(self.receipt(newer, self.done))
        self.store.conversations.set_state(self.scope, "active", self.store.withdraw_queued)
        with self.assertRaisesRegex(Rejected, "stale_presentation"):
            await self.core.command(self.receipt(newer, self.done))

    async def test_receipt_phase_scope_expiry_and_generation(self):
        self.store.submit("op", "private", scope=self.scope)
        self.store.db.execute("PRAGMA query_only=ON")
        item = await self.core.command(self.binding)
        r = self.receipt(item, self.done[:-1])
        for invalid in ({"command_id": "wrong"}, {"core_epoch": "old"}, {"operation": "other"},
                        {"turn_id": "other"}, {"generation": 2}, {"generation": 4},
                        {"stages": ["accepted", "completed"]}, {"surface_id": "b" * 64}):
            with self.subTest(invalid=invalid), self.assertRaises(Rejected):
                await self.core.command(r | invalid)
        ack = await self.core.command(r)
        self.assertEqual(ack["stages"][-1], "visual_committed")
        self.assertEqual(ack, await self.core.command(r))
        done = await self.core.command(r | {"stages": self.done})
        self.assertEqual(done["stages"][-1], "completed")
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            await self.core.command(r | {"stages": ["accepted", "started", "failed"]})
        with patch("aetheria_m0.presentation.now_ms", return_value=item["expires_at"] + 1):
            with self.assertRaisesRegex(Rejected, "stale_presentation"):
                await self.core.command(r)
        await self.core.command(self.binding | {"method": "workshop_retire"})
        with self.assertRaisesRegex(Rejected, "stale_presentation"):
            await self.core.command(r)
        newer = await self.core.command(self.binding | {"generation": 4})
        self.assertNotEqual(newer["command_id"], item["command_id"])
        with self.assertRaisesRegex(Rejected, "stale_presentation"):
            await self.core.command(r)
        restarted = Core(SimpleNamespace(adapter="mock"), self.store)
        rebuilt = await restarted.command(self.binding)
        self.assertEqual(rebuilt["turn_id"], item["turn_id"])
        with self.assertRaisesRegex(Rejected, "stale_presentation"):
            await restarted.command(r)

    async def test_thinking_receipts_after_first_delta(self):
        self.store.submit("op", "synthetic", scope=self.scope)
        self.store.record_context("session", build(self.store, self.scope)[1], self.scope)
        self.store.claim("session")
        for generation, issue_speaking in enumerate((False, True), 4):
            with self.subTest(issue_speaking=issue_speaking):
                self.binding["generation"] = generation
                self.core.deltas.clear()
                thinking = await self.core.command(self.binding)
                self.assertEqual(thinking["semantic_state"], "thinking")
                for n in (1, 2):
                    await self.core.command(self.receipt(thinking, self.done[:n]))
                self.store.bound("op", "synthetic-message")
                self.core.deltas.append({"id": "op"})
                if issue_speaking:
                    speaking = await self.core.command(self.binding)
                    self.assertEqual(speaking["semantic_state"], "speaking")
                # Exercise both calls even on the baseline, to preserve both rejection codes.
                results = []
                for stages in (self.done[:3], self.done[:3] + ["interrupted"]):
                    try:
                        ack = await self.core.command(self.receipt(thinking, stages))
                    except Rejected as exc:
                        results.append(str(exc))
                    else:
                        results.append(ack["stages"][-1])
                        self.assertEqual(ack, await self.core.command(self.receipt(thinking, stages)))
                self.assertEqual(results, ["visual_committed", "interrupted"])
                current = await self.core.command(self.binding)
                self.assertEqual(current["semantic_state"], "speaking")
                if issue_speaking:
                    self.assertEqual(current["command_id"], speaking["command_id"])

    async def test_previous_delivery_validates_its_own_context_lease_and_versions(self):
        store, core = self.store, self.core
        store.submit("old", "synthetic", scope=self.scope)
        store.record_context("old-session", build(store, self.scope)[1], self.scope)
        store.claim("old-session")
        old = await core.command(self.binding)
        visual = self.receipt(old, self.done[:3])
        interrupted = visual | {"stages": self.done[:3] + ["interrupted"]}
        with self.assertRaisesRegex(Rejected, "stale_presentation"):
            await core.command(interrupted)
        await core.command(visual)
        store.submit("latest", "synthetic", scope=self.scope)
        current = await core.command(self.binding)
        with patch("aetheria_m0.presentation.turn_snapshot_live", return_value=False) as live:
            with self.assertRaisesRegex(Rejected, "context_invalidated"):
                await core.command(interrupted)
            live.assert_called_once_with(store, *store.context_for_turn("old"), recipient=core.recipient, in_flight=True)
        with patch("aetheria_m0.presentation.now_ms", return_value=old["expires_at"]):
            with self.assertRaisesRegex(Rejected, "stale_presentation"):
                await core.command(interrupted)
        _, other = new_conversation(store)
        for wrong in (dict(character_id=other.character_id, conversation_id=other.conversation_id),
                      dict(core_epoch="retired"), dict(surface_id="c" * 64), dict(generation=2)):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(Rejected, "stale_presentation"):
                await core.command(interrupted | wrong)
        ack = await core.command(interrupted)
        self.assertEqual(ack, await core.command(interrupted))
        self.assertEqual((await core.command(self.binding))["command_id"], current["command_id"])
        character = self.scope.character_id
        archived = store.identity.set_state(character, "archived", 1, store.withdraw_queued)
        with self.assertRaisesRegex(Rejected, "scope_inactive"):
            await core.command(interrupted)
        store.identity.set_state(character, "active", archived["version"], store.withdraw_queued)
        with self.assertRaisesRegex(Rejected, "stale_presentation"):
            await core.command(interrupted)

    async def test_retry_of_confirmed_prefix_returns_original_ack_without_rewinding(self):
        self.store.submit("op", "synthetic", scope=self.scope)
        item = await self.core.command(self.binding)
        started = self.receipt(item, self.done[:2])
        first_ack = await self.core.command(started)
        terminal = self.receipt(item, self.done)
        final_ack = await self.core.command(terminal)
        self.store.submit("next", "synthetic", scope=self.scope)
        await self.core.command(self.binding)
        self.assertEqual(await self.core.command(started), first_ack)
        self.assertEqual(await self.core.command(terminal), final_ack)
        # No standalone visual response was ever sent for the cumulative completion.
        with self.assertRaises(Rejected):
            await self.core.command(self.receipt(item, self.done[:3]))
        with self.assertRaises(Rejected):
            await self.core.command(self.receipt(item, self.done[:3] + ["interrupted"]))

    async def test_return_to_attentive_issues_a_distinct_delivery(self):
        self.store.submit("op", "synthetic", scope=self.scope)
        queued = await self.core.command(self.binding)
        await self.core.command(self.receipt(queued, self.done))
        self.store.record_context("session", build(self.store, self.scope)[1], self.scope)
        self.store.claim("session")
        self.store.bound("op", "message")
        thinking = await self.core.command(self.binding)
        self.assertEqual(thinking["semantic_state"], "thinking")
        self.store.cancellation_requested("op")
        cancelling = await self.core.command(self.binding)
        self.assertEqual(cancelling["semantic_state"], queued["semantic_state"])
        self.assertNotEqual(cancelling["command_id"], queued["command_id"])
        self.assertEqual((await self.core.command(self.binding))["command_id"], cancelling["command_id"])
        with self.assertRaisesRegex(Rejected, "stale_presentation"):
            await self.core.command(self.receipt(queued, self.done))
        await self.core.command(self.receipt(cancelling, self.done[:1]))

    async def test_unissued_and_evicted_deliveries_cannot_settle(self):
        self.store.submit("op", "synthetic", scope=self.scope)
        first = await self.core.command(self.binding)
        self.store.record_context("session", build(self.store, self.scope)[1], self.scope)
        self.store.claim("session")
        thinking = await self.core.command(self.binding)
        self.store.bound("op", "message")
        self.core.deltas.append({"id": "op"})
        speaking = await self.core.command(self.binding)
        self.assertEqual(len({x["command_id"] for x in (first, thinking, speaking)}), 3)
        for r in (self.receipt(first, self.done), self.receipt(speaking, self.done) | {"command_id": "unissued"}):
            with self.assertRaisesRegex(Rejected, "stale_presentation"):
                await self.core.command(r)
        await self.core.command(self.receipt(thinking, self.done))
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            await self.core.command(self.receipt(thinking, ["accepted", "failed"]))

    async def test_failed_and_cancelled_project_static_fallback(self):
        for state, expected in (("failed", "unavailable"), ("cancelled", "idle")):
            self.store.submit(state, "private", scope=self.scope)
            self.store.record_context("session-" + state, build(self.store, self.scope)[1], self.scope)
            self.store.claim("session-" + state)
            self.store.settle(state, state, [])
            item = await self.core.command(self.binding)
            self.assertEqual(item["semantic_state"], expected)
            self.assertEqual((await self.core.command(self.receipt(item, self.done)))["operation"], state)
