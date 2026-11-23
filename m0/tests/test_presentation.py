"""Read-only Spike B projection through the normal scoped Core command."""

from types import SimpleNamespace
import unittest

from aetheria_m0.core import Core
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
