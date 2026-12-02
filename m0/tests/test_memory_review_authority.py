"""Real Store regressions for the guarded memory-review private contract."""
from pathlib import Path
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0.memory_commands import command
from aetheria_m0.memory_review_authority import WRITE, OUTCOME, digest, fingerprint
from aetheria_m0.store import Store, Rejected, VERSION
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) is not None


class GuardedMemoryReviewTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="memory-guard-")
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "core.sqlite"
        self.store = Store(self.path)
        self.addCleanup(lambda: self.store.close())
        self.card, self.scope = new_conversation(self.store)
        event = source(self.store, self.scope, "guarded-source", "我喜欢咖啡")
        self.candidate = self.store.memory.extract(self.scope.character_id, event)["candidate_id"]
        self.original = {**self.scope._asdict(), "expected_permission_version": self.card["permission_version"],
                         "request_key": "guarded-original", "target_id": self.candidate,
                         "change": {"action": "accept", "expected_version": 1}}

    def call(self, method, fields):
        return command(self.store, method, fields, valid_id)

    def query(self, original=None, **changes):
        original = self.original if original is None else original
        fields = {k: v for k, v in original.items() if k not in ("target_id", "change")}
        fields["payload_sha256"] = digest([original["target_id"], original["change"]])
        return self.call(OUTCOME, {**fields, **changes})

    def lifecycle(self, state):
        current = self.store.identity.get(self.scope.character_id)
        return self.store.identity.set_state(self.scope.character_id, state, current["version"], self.store.withdraw_queued)

    def count(self):
        return self.store.db.execute("SELECT count(*) FROM memory_reviews").fetchone()[0]

    def test_committed_history_after_archive_restore_and_real_store_reopen(self):
        receipt = self.call(WRITE, self.original)
        self.assertEqual(self.call(WRITE, self.original), receipt)
        expected = {"outcome": "committed", "receipt": {"action": "accept", "status": "accepted",
                                                       "version": 2, "memory_version": 1}}
        self.assertEqual(self.query(), expected)
        self.lifecycle("archived")
        self.assertEqual(self.query(), expected)
        with self.assertRaisesRegex(Rejected, "archived"):
            self.call(WRITE, self.original)
        self.lifecycle("active")
        with self.assertRaisesRegex(Rejected, "memory_permission_changed"):
            self.call(WRITE, self.original)
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.query(), expected)
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.store.db.execute("PRAGMA user_version").fetchone()[0], VERSION)
        self.assertEqual(self.store.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_missing_at_live_epoch_unknown_and_retired_epoch_final(self):
        self.assertEqual(self.query(), {"outcome": "unknown"})
        self.lifecycle("archived")
        with self.assertRaisesRegex(Rejected, "archived"):
            self.call(WRITE, self.original)
        self.assertEqual(self.query(), {"outcome": "not_committed"})
        self.lifecycle("active")
        with self.assertRaisesRegex(Rejected, "memory_permission_changed"):
            self.call(WRITE, self.original)
        self.assertEqual(self.query(), {"outcome": "not_committed"})
        self.assertEqual(self.count(), 0)

    def test_old_reject_and_forget_cannot_mutate_after_permission_advance(self):
        legacy = self.store.memory.review(self.scope.character_id, self.candidate, "legacy-accept",
                                          self.original["change"])
        self.lifecycle("archived")
        self.lifecycle("active")
        snapshot = list(self.store.db.iterdump())
        for action in ("accept", "update", "edit", "reject", "correct", "forget"):
            target = legacy["memory_id"] if action in ("correct", "forget") else self.candidate
            change = {"action": action, "expected_version": 1}
            if action in ("edit", "correct"):
                change["content"] = "喜欢：茶"
            stale = {**self.original, "target_id": target, "change": change}
            with self.subTest(action=action), self.assertRaisesRegex(Rejected, "memory_permission_changed"):
                self.call(WRITE, stale)
            self.assertEqual(self.query(stale), {"outcome": "not_committed"})
        self.assertEqual(list(self.store.db.iterdump()), snapshot)

    def test_exact_anchor_epoch_payload_and_legacy_receipt_domain(self):
        result = self.call(WRITE, self.original)
        second = self.store.conversations.create(self.scope.character_id)["conversation_id"]
        for changes in ({"conversation_id": second}, {"expected_permission_version": 2}, {"payload_sha256": "f" * 64}):
            with self.subTest(changes=changes), self.assertRaisesRegex(Rejected, "id_conflict"):
                self.query(**changes)
        with self.assertRaisesRegex(Rejected, "stale_owner"):
            self.query(owner_id="other")
        other, other_scope = new_conversation(self.store)
        self.assertEqual(self.query(character_id=other_scope.character_id, conversation_id=other_scope.conversation_id),
                         {"outcome": "unknown"})
        stored = self.store.db.execute("SELECT request_hash FROM memory_reviews WHERE request_key='guarded-original'").fetchone()[0]
        self.assertEqual(stored, fingerprint(self.scope, "guarded-original", self.card["permission_version"],
                                             digest([self.candidate, self.original["change"]])))
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.store.memory.review(self.scope.character_id, self.candidate, "guarded-original", self.original["change"])
        legacy = self.store.memory.review(self.scope.character_id, result["memory_id"], "legacy-correct",
                                          {"action": "correct", "expected_version": 1, "content": "喜欢：茶"})
        legacy_command = {**self.original, "request_key": "legacy-correct", "target_id": result["memory_id"],
                          "change": {"action": "correct", "expected_version": 1, "content": "喜欢：茶"}}
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.query(legacy_command)
        self.assertEqual(self.store.memory.review(self.scope.character_id, result["memory_id"], "legacy-correct",
                                                  legacy_command["change"]), legacy)
        self.assertEqual(self.query()["receipt"]["memory_version"], 1)

    def test_guard_holds_real_write_lock_before_domain_mutation(self):
        other = sqlite3.connect(self.path, timeout=0)
        self.addCleanup(other.close)
        original = self.store.memory._review_locked

        def witness(*args):
            self.assertTrue(self.store.db.in_transaction)
            with self.assertRaises(sqlite3.OperationalError):
                other.execute("BEGIN IMMEDIATE")
            return original(*args)

        with patch.object(self.store.memory, "_review_locked", side_effect=witness):
            self.call(WRITE, self.original)
        self.assertEqual(self.query()["outcome"], "committed")
        # After the guarded transaction commits the independent writer can proceed.
        with other:
            other.execute("BEGIN IMMEDIATE")
        self.assertEqual(self.count(), 1)

    def test_invalid_fields_and_rollback_no_receipt(self):
        for fields in ({"expected_permission_version": True}, {"unexpected": 1},
                       {"change": {"action": "reject", "expected_version": True}}):
            with self.assertRaisesRegex(Rejected, "invalid_request"):
                self.call(WRITE, {**self.original, **fields})
        self.store.db.execute("CREATE TRIGGER fail_guarded_receipt BEFORE INSERT ON memory_reviews "
                              "BEGIN SELECT RAISE(ABORT,'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.call(WRITE, self.original)
        self.assertEqual(self.count(), 0)
        row = self.store.memory.inspect(self.scope.character_id, self.candidate)
        self.assertEqual((row["status"], row["version"]), ("pending", 1))
        self.assertEqual(self.query(), {"outcome": "unknown"})


if __name__ == "__main__":
    unittest.main()
