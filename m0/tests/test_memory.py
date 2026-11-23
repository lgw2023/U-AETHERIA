"""Core memory lifecycle, provenance, scope gates and v3 migration tests."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0.history import build
from aetheria_m0.memory_extractor import Claim, RULES_VERSION
from aetheria_m0.store import Rejected, Store, VERSION
from m0.tests.test_identity_conversation import MIGRATIONS, complete, create_v2, new_conversation


def scopes_card(store, character):
    chat = store.conversations.create(character)
    return store.conversations.scope(character, chat["conversation_id"])


def source(store, scope, operation, text, *, reply="普通回复", kind="user"):
    complete(store, scope, operation, text, reply)
    return store.db.execute("""
        SELECT e.source_event_id FROM experience_sources e JOIN conversation_history h ON h.seq=e.history_seq
        WHERE e.operation=? AND h.kind=?
    """, (operation, kind)).fetchone()[0]


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.card, self.scope = new_conversation(self.store)
        self.owner = self.store.identity.owner()["actor_id"]
        self.character = self.scope.character_id
        self.memory = self.store.memory
        self.search = self.store.retrieval.search
        self.sequence = 0

    def candidate(self, text, *, kind="user", reply="普通回复", scope=None):
        self.sequence += 1
        scope = scope or self.scope
        event = source(self.store, scope, f"source-{self.sequence}", text, reply=reply, kind=kind)
        return event, self.memory.extract(scope.character_id, event)["candidate_id"]

    def review(self, target, action, version=1, op=None, **fields):
        self.sequence += 1
        return self.memory.review(self.character, target, op or f"review-{self.sequence}",
                                  {"action": action, "expected_version": version, **fields})

    def test_subjects_and_scope(self):
        _, candidate = self.candidate("我喜欢咖啡")
        owner = self.memory.inspect(self.character, candidate)
        self.assertEqual(owner["subject_actor_id"], self.owner)
        self.assertEqual(owner["evidence_refs"][0]["actor_id"], self.owner)
        event, third = self.candidate("我同事喜欢咖啡")
        external = self.memory.inspect(self.character, third)
        self.assertEqual(external["subject_kind"], "external")
        self.assertIsNone(external["subject_actor_id"])
        with self.assertRaisesRegex(Rejected, "subject_unresolved"):
            self.review(third, "accept")
        with self.assertRaisesRegex(Rejected, "subject_unresolved"):
            self.review(third, "edit", subject_actor_id=self.owner)
        colleague = self.store.identity.confirm_external(self.character, "同事甲")["subject_actor_id"]
        self.assertNotEqual(colleague, self.store.identity.confirm_external(
            self.character, "同事甲")["subject_actor_id"])
        self.review(third, "edit", subject_actor_id=colleague)
        self.review(third, "accept", 2)
        self.assertEqual(len(self.search(self.character, {"subject_actor_id": colleague}, None, 5)["items"]), 1)
        self.assertEqual(self.search(self.character, {"subject_actor_id": self.owner}, None, 5)["items"], [])
        peer, peer_scope = new_conversation(self.store)
        _, peer_candidate = self.candidate("我喜欢茶", scope=peer_scope)
        self.memory.review(peer["character_id"], peer_candidate, "peer-accept",
                           {"action": "accept", "expected_version": 1})
        with self.assertRaisesRegex(Rejected, "not_found"):
            self.memory.extract(peer["character_id"], event)
        self.assertEqual(self.search(peer["character_id"], {"keyword": "咖啡"}, None, 5)["items"], [])
        self.assertEqual(self.search(self.character, {"keyword": "茶"}, None, 5)["items"], [])
        with self.assertRaisesRegex(sqlite3.IntegrityError, "actor out of scope"), self.store.db:
            self.store.db.execute("""
                INSERT INTO memory_subjects VALUES (?,?,?,'character',?,NULL,0)
            """, (self.scope.owner_id, self.character, peer["actor_id"], peer["actor_id"]))
        with self.assertRaises(sqlite3.IntegrityError), self.store.db:
            self.store.db.execute("""
                INSERT INTO memory_evidence VALUES ('bad',?,?,?,?,?,?,0)
            """, (self.scope.owner_id, peer["character_id"], event, 1, "character_private", self.owner))
        with self.assertRaises(sqlite3.IntegrityError), self.store.db:
            self.store.db.execute("""
                INSERT INTO memory_evidence VALUES ('bad-owner',?,?,?,?,?,?,0)
            """, ("foreign-owner", self.character, event, 1, "character_private", self.owner))

    def test_source_gates_rejection_and_derived_types(self):
        _, reflection = self.candidate("你好", reply="我猜用户喜欢茶", kind="assistant")
        self.assertEqual(self.memory.inspect(self.character, reflection)["memory_type"], "reflection")
        candidate = self.review(reflection, "accept")
        self.assertEqual(self.store.memory_projection.build(self.scope, self.owner, 1)["items"][0]["memory_type"],
                         "reflection")
        self.assertEqual(self.search(self.character, {"memory_type":"fact"}, None, 5)["items"], [])
        _, role = self.candidate("你好", reply="我把自己看作学习伙伴", kind="assistant")
        self.assertEqual(self.memory.inspect(self.character, role)["subject_actor_id"], self.card["actor_id"])
        _, fabricated = self.candidate("你好", reply="我喜欢咖啡", kind="assistant")
        self.assertIsNone(fabricated)
        _, sensitive = self.candidate("请记住，我的密码是 SAMPLE-SECRET")
        restricted = self.memory.inspect(self.character, sensitive)
        self.assertIn("sensitive", restricted["blocks"])
        self.assertNotIn("SAMPLE-SECRET", str(restricted))
        with self.assertRaisesRegex(Rejected, "sensitive"):
            self.review(sensitive, "accept")
        with self.assertRaisesRegex(Rejected, "sensitive"):
            self.review(sensitive, "edit", content="喜欢：咖啡")
        with self.assertRaisesRegex(Rejected, "not_found"):
            self.memory.extract(self.character, "unauthorized-observation")
        event, rejected = self.candidate("我喜欢咖啡")
        result = self.review(rejected, "reject", op="rejection")
        self.assertEqual(self.review(rejected, "reject", op="rejection"), result)
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.review(rejected, "accept", op="rejection")
        self.assertEqual(self.memory.extract(self.character, event)["candidate_id"], rejected)
        self.assertEqual(self.candidate("我喜欢咖啡")[1], rejected)
        with self.assertRaisesRegex(Rejected, "review_closed"):
            self.review(rejected, "accept", 2)
        self.assertEqual(self.memory.audit(self.character, candidate["memory_id"], None, 20)["items"][0]["action"],
                         "accept")

    def test_dedup_temporal_update_correction_and_forget(self):
        event, candidate = self.candidate("我喜欢咖啡")
        other_conversation = scopes_card(self.store, self.character)
        _, duplicate = self.candidate("请记住，我喜欢咖啡", scope=other_conversation)
        self.assertEqual(self.memory.extract(self.character, event)["candidate_id"], candidate)
        self.assertEqual(duplicate, candidate)
        first = self.memory.inspect(self.character, candidate)
        self.assertEqual(len({row["conversation_id"] for row in first["evidence_refs"]}), 2)
        self.assertTrue(all(row["rules_version"] == RULES_VERSION for row in first["evidence_refs"]))
        accepted = self.review(candidate, "accept", valid_from=100)
        memory_id = accepted["memory_id"]
        _, conflicting = self.candidate("我现在喜欢绿茶")
        self.assertEqual(self.memory.inspect(self.character, conflicting)["conflicts"][0]["kind"], "different_value")
        with self.assertRaisesRegex(Rejected, "memory_conflict"):
            self.review(conflicting, "accept")
        changed = self.review(conflicting, "update", valid_from=200)
        self.assertEqual((changed["memory_id"], changed["memory_version"]), (memory_id, 2))
        past = self.search(self.character, {"status":"historical", "from":150, "until":190}, None, 5)["items"]
        self.assertEqual((past[0]["content"], past[0]["valid_from"], past[0]["valid_until"]), ("喜欢：咖啡", 100, 200))
        self.assertEqual(self.search(self.character, {"status":"historical", "from":200}, None, 5)["items"], [])
        _, stale = self.candidate("我喜欢牛奶")
        corrected = self.review(memory_id, "correct", 2, content="喜欢：茶")
        self.assertEqual(corrected["version"], 3)
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.review(stale, "update", valid_from=300)
        current = self.search(self.character, {"keyword":"茶"}, None, 5)["items"]
        self.assertEqual([(row["content"], row["change_reason"]) for row in current], [("喜欢：茶", "user_correction")])
        self.assertTrue(current[0]["evidence_refs"])
        self.assertEqual(self.candidate("我现在喜欢茶")[1] is None, False)
        # A direct, newly submitted repeat was admitted but is still pending until reviewed.
        self.assertEqual(len(self.search(self.character, {}, None, 5)["items"]), 1)
        result = self.review(memory_id, "forget", 3, op="forget")
        self.assertEqual(result, self.review(memory_id, "forget", 3, op="forget"))
        self.assertEqual(self.search(self.character, {}, None, 5)["items"], [])
        self.assertEqual(self.store.memory_projection.build(self.scope, self.owner, 1)["items"], [])
        self.assertNotIn("咖啡", str(build(self.store, self.scope)[0]))
        self.assertNotIn("咖啡", str(build(self.store, other_conversation)[0]))
        self.assertIn("咖啡", str(self.store.conversations.history(self.scope, None, 20)))
        self.assertIsNone(self.search(self.character, {"status":"forgotten"}, None, 5)["items"][0]["content"])
        self.assertEqual(self.candidate("我喜欢咖啡")[1], None)
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.memory.extract(self.character, event)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM memory_tombstones").fetchone()[0], 1)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM memory_invalidations WHERE reason='forgotten'").fetchone()[0], 3)

    def test_paging_permissions_and_extractor_validation(self):
        _, drink = self.candidate("我喜欢咖啡")
        _, work = self.candidate("我的工作日是周五")
        self.review(drink, "accept", valid_from=10)
        self.review(work, "accept", valid_from=20)
        a = self.search(self.character, {}, None, 1)
        b = self.search(self.character, {}, a["next_cursor"], 1)
        self.assertEqual([a["items"][0]["content"], b["items"][0]["content"]], ["工作日：周五", "喜欢：咖啡"])
        with self.assertRaisesRegex(Rejected, "invalid_cursor"):
            self.search(self.character, {"keyword":"咖啡"}, a["next_cursor"], 1)
        _, pending = self.candidate("我们完成了散步")
        archive = self.store.identity.set_state(self.character,"archived",1,self.store.withdraw_queued)
        self.store.identity.set_state(self.character,"active",archive["version"],self.store.withdraw_queued)
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.review(pending, "accept")
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.store.memory_projection.build(self.scope, self.owner, 1)
        self.assertEqual(self.search(self.character, {}, None, 5)["items"], [])

        class Fabricator:
            name, model = "fabricator", "fixture"
            def extract(self, _):
                return Claim("fact", "owner", "preference.drink", "喜欢：咖啡")

        self.memory.extractor = Fabricator()
        event = source(self.store, self.scope, "fabricated", "你好", reply="我猜用户喜欢茶", kind="assistant")
        with self.assertRaisesRegex(Rejected, "proposal_unverified"):
            self.memory.extract(self.character, event)
        self.assertIsNone(self.store.db.execute("SELECT 1 FROM memory_evidence WHERE source_event_id=?", (event,)).fetchone())

    def test_projection_prefers_explicit_facts_and_conflicting_candidates_need_review(self):
        _, assertion = self.candidate("我喜欢咖啡")
        _, alternative = self.candidate("我喜欢绿茶")
        _, reflection = self.candidate("普通消息", reply="我猜用户喜欢茶", kind="assistant")
        self.review(reflection, "accept")
        self.assertEqual(self.memory.inspect(self.character, alternative)["conflicts"], [
            {"candidate_id": assertion, "kind": "pending_disagreement"},
        ])
        self.review(assertion, "accept")
        self.assertEqual(len(self.search(self.character, {}, None, 5)["items"]), 2)
        projection = self.store.memory_projection.build(self.scope, self.owner, 1)["items"]
        self.assertEqual([item["memory_type"] for item in projection], ["fact"])
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.review(alternative, "accept")


class MemoryMigrationTests(unittest.TestCase):
    def test_v3_preservation_and_v4_rollback(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "core.sqlite"
            create_v2(path)
            with patch("aetheria_m0.store.VERSION", 3):
                with_v3 = Store(path)
                _, scope = new_conversation(with_v3)
                with_v3.submit("v3-op", "我喜欢咖啡", scope=scope)
                old_source = tuple(with_v3.db.execute("SELECT * FROM experience_sources").fetchone())
                with_v3.close()
            original = (MIGRATIONS / "004.sql").read_text()
            with patch.object(Path,"read_text",return_value=original + "\nINSERT INTO absent_table VALUES (1);"):
                with self.assertRaises(sqlite3.OperationalError):
                    Store(path)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
                self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='memory_items'").fetchone())
            inode = path.stat().st_ino
            store = Store(path)
            try:
                self.assertEqual(path.stat().st_ino, inode)
                self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], VERSION)
                self.assertFalse(store.db.execute("PRAGMA foreign_key_check").fetchall())
                self.assertEqual(tuple(store.db.execute("SELECT * FROM experience_sources").fetchone()), old_source)
                self.assertEqual(store.db.execute("SELECT count(*) FROM memory_candidates").fetchone()[0], 0)
                self.assertEqual(store.get("legacy-op")["ownership"], "legacy/unassigned")
                with self.assertRaisesRegex(Rejected, "not_found"):
                    store.memory.extract(scope.character_id, "legacy-assistant")
                self.assertTrue(store.memory.extract(scope.character_id, old_source[0])["candidate_id"])
            finally:
                store.close()
