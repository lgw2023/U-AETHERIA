"""Real Store checks for the scoped Persona authority; Mac gate runs these."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0.core import valid_id
from aetheria_m0.persona_commands import command
from aetheria_m0.persona_control_authority import STAMP, WRITE, OUTCOME, digest
from aetheria_m0.store import Store, Rejected, VERSION
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source, scopes_card


class PersonaControlAuthorityTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="persona-control-")
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "core.sqlite"
        self.store = Store(self.path)
        self.addCleanup(lambda: self.store.close())
        self.card, self.scope = new_conversation(self.store)
        self.sequence = 0

    def call(self, method, **fields):
        return command(self.store, method, fields, valid_id)

    def stamp(self, scope=None):
        return self.call(STAMP, **(scope or self.scope)._asdict())

    def prepare(self, action, *, scope=None, **fields):
        scope = scope or self.scope
        stamp = self.stamp(scope)
        self.sequence += 1
        return {**scope._asdict(), "request_key": f"guarded-{self.sequence}",
                **{"expected_" + k: v for k, v in stamp.items() if k != "persona_version"},
                "change": {"action": action, "expected_persona_version": stamp["persona_version"], **fields}}

    def outcome(self, cmd, **changes):
        fields = {k: v for k, v in cmd.items() if k != "change"}
        return self.call(OUTCOME, **{**fields, "payload_sha256": digest(cmd["change"]), **changes})

    def count(self):
        return self.store.db.execute("SELECT count(*) FROM persona_reviews").fetchone()[0]

    def lifecycle(self, state):
        profile = self.store.identity.get(self.scope.character_id)
        return self.store.identity.set_state(self.scope.character_id, state, profile["version"], self.store.withdraw_queued)

    def test_legacy_lock_pause_aba_and_strict_guarded_confirmation(self):
        p = self.store.persona
        c = self.scope.character_id
        stale = self.prepare("edit", field_id="interest", value={"value": "散步", "scene": "户外"})
        for n, state in enumerate((True, False)):
            p.control(c, f"legacy-lock-{n}", {"action": "lock", "expected_persona_version": 1,
                      "field_id": "interest", "locked": state})
        for n, state in enumerate((True, False)):
            p.control(c, f"legacy-pause-{n}", {"action": "pause", "expected_persona_version": 1, "paused": state})
        self.assertEqual(self.stamp()["persona_version"], 1)
        self.assertEqual(self.stamp()["control_revision"], 4)
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.call(WRITE, **stale)
        self.assertEqual(self.outcome(stale), {"outcome": "unknown"})
        self.assertEqual(p.get(c)["fields"], {})
        fresh = self.prepare("edit", field_id="interest", value=stale["change"]["value"])
        receipt = self.call(WRITE, **fresh)["receipt"]
        self.assertEqual(receipt, {"action": "edit", "version": 2, "control_revision": 5})
        self.assertEqual(self.call(WRITE, **fresh)["receipt"], receipt)
        self.assertEqual(self.count(), 5)
        self.assertIn("interest", p.get(c)["fields"])

    def test_commit_and_no_commit_after_role_and_anchor_retirement(self):
        committed = self.prepare("pause", paused=True)
        receipt = self.call(WRITE, **committed)["receipt"]
        missing = self.prepare("pause", paused=False)
        self.assertEqual(self.outcome(missing), {"outcome": "unknown"})
        self.lifecycle("archived")
        self.assertEqual(self.outcome(committed), {"outcome": "committed", "receipt": receipt})
        self.assertEqual(self.outcome(missing), {"outcome": "not_committed"})
        self.lifecycle("active")
        with self.assertRaisesRegex(Rejected, "persona_permission_changed"):
            self.call(WRITE, **missing)
        self.assertEqual(self.outcome(committed)["receipt"], receipt)
        anchor = self.prepare("pause", paused=False)
        self.store.conversations.set_state(self.scope, "archived", self.store.withdraw_queued)
        self.store.conversations.set_state(self.scope, "active", self.store.withdraw_queued)
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.call(WRITE, **anchor)
        self.assertEqual(self.outcome(anchor), {"outcome": "not_committed"})
        self.store.close()
        self.store = Store(self.path)
        self.assertEqual(self.outcome(committed)["receipt"], receipt)
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.store.db.execute("PRAGMA user_version").fetchone()[0], VERSION)
        self.assertEqual(self.store.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_candidate_review_dependency_and_rollback_after_forget(self):
        c = self.scope.character_id
        a = source(self.store, self.scope, "persona-source-a", "我们完成了散步")
        b = source(self.store, scopes_card(self.store, c), "persona-source-b", "我们完成了散步")
        item = self.store.memory.extract(c, a)["candidate_id"]
        self.assertEqual(self.store.memory.extract(c, b)["candidate_id"], item)
        memory = self.store.memory.review(c, item, "memory-accept", {"action": "accept", "expected_version": 1})["memory_id"]
        candidate = self.store.persona.evaluate(c, memory, 1, 1, 1)["candidate_id"]
        edit = self.prepare("edit_candidate", candidate_id=candidate, expected_candidate_version=1,
                            value={"value": "散步", "scene": "户外"})
        edited = self.call(WRITE, **edit)["receipt"]
        self.assertEqual((edited["status"], edited["candidate_version"]), ("pending", 2))
        accept = self.prepare("accept", candidate_id=candidate, expected_candidate_version=2)
        receipt = self.call(WRITE, **accept)["receipt"]
        self.assertEqual((receipt["status"], receipt["version"]), ("accepted", 2))
        self.assertIn("habit", self.store.persona.get(c)["fields"])
        old_rollback = self.prepare("rollback", target_version=2)
        self.store.memory.review(c, memory, "memory-forget", {"action": "forget", "expected_version": 1})
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.call(WRITE, **old_rollback)
        self.assertEqual(self.store.persona.get(c)["fields"], {})
        self.call(WRITE, **self.prepare("rollback", target_version=2))
        self.assertEqual(self.store.persona.get(c)["fields"], {})
        self.assertEqual(self.outcome(accept)["receipt"], receipt)

    def test_exact_identity_and_legacy_digest_separation(self):
        c = self.scope.character_id
        cmd = self.prepare("pause", paused=True)
        self.call(WRITE, **cmd)
        other_anchor = scopes_card(self.store, c)
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.outcome(cmd, conversation_id=other_anchor.conversation_id)
        for change in ({"payload_sha256": "f"*64}, {"expected_control_revision": 1}, {"expected_anchor_version": 2}):
            with self.assertRaisesRegex(Rejected, "id_conflict"):
                self.outcome(cmd, **change)
        with self.assertRaisesRegex(Rejected, "stale_owner"):
            self.outcome(cmd, owner_id="other")
        legacy = self.prepare("pause", paused=False)
        original = self.store.persona.control(c, legacy["request_key"], legacy["change"])
        self.assertEqual(self.store.persona.control(c, legacy["request_key"], legacy["change"]), original)
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.outcome(legacy)

    def test_two_database_clients_cannot_both_commit_the_same_revision(self):
        commands = [self.prepare("pause", paused=True),
                    self.prepare("lock", field_id="interest", locked=True)]
        barrier = Barrier(2)

        def submit(cmd):
            with closing(Store(self.path)) as store:
                barrier.wait(timeout=5)
                try:
                    return command(store, WRITE, cmd, valid_id)["receipt"]["action"]
                except Rejected as exc:
                    return str(exc)

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(submit, commands))
        self.assertEqual(results.count("version_conflict"), 1)
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.stamp()["control_revision"], 1)
        for cmd, result in zip(commands, results):
            expected = "unknown" if result == "version_conflict" else "committed"
            self.assertEqual(self.outcome(cmd)["outcome"], expected)

    def test_transaction_lock_and_atomic_rollback(self):
        other = sqlite3.connect(self.path, timeout=0)
        self.addCleanup(other.close)
        cmd = self.prepare("pause", paused=True)
        get = self.store.identity.get
        def witness(*args):
            self.assertTrue(self.store.db.in_transaction)
            with self.assertRaises(sqlite3.OperationalError):
                other.execute("BEGIN IMMEDIATE")
            return get(*args)
        with patch.object(self.store.identity, "get", side_effect=witness):
            self.call(WRITE, **cmd)
        with other:
            other.execute("BEGIN IMMEDIATE")
        fail = self.prepare("pause", paused=False)
        self.store.db.execute("CREATE TRIGGER fail_persona_review BEFORE INSERT ON persona_reviews BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.call(WRITE, **fail)
        self.assertTrue(self.store.persona.get(self.scope.character_id)["paused"])
        self.assertEqual(self.outcome(fail), {"outcome": "unknown"})
        self.assertEqual(self.count(), 1)


if __name__ == "__main__":
    unittest.main()
