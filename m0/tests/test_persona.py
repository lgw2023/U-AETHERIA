"""Persona behavior through Core's local domain authority."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import sqlite3
import tempfile
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.core import Core
from aetheria_m0.evolution import LocalChineseReflection
from aetheria_m0.history import build
from aetheria_m0.store import Rejected, Store, VERSION
from m0.tests.test_identity_conversation import MIGRATIONS, create_v2, new_conversation
from m0.tests.test_memory import scopes_card, source


class PersonaTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.card, self.scope = new_conversation(self.store)
        self.character = self.card["character_id"]
        self.persona = self.store.persona
        self.seq = 0

    def review(self, action, version, **fields):
        self.seq += 1
        return self.persona.control(self.character, f"review-{self.seq}",
                                    {"action": action, "expected_persona_version": version, **fields})

    def approve(self, text, count, *, kind="user", reply="普通回复"):
        refs = []
        for i in range(count):
            self.seq += 1
            scope = self.scope if i % 2 == 0 else scopes_card(self.store, self.character)
            event = source(self.store, scope, f"e-{self.seq}", text, kind=kind, reply=reply)
            refs.append(self.store.memory.extract(self.character, event)["candidate_id"])
        self.assertEqual(len(set(refs)), 1)
        result = self.store.memory.review(self.character, refs[0], f"memory-{self.seq}",
                                          {"action": "accept", "expected_version": 1})
        return result["memory_id"]

    def propose(self, text, count=2, *, version=1):
        memory_id = self.approve(text, count)
        return memory_id, self.persona.evaluate(self.character, memory_id, 1, version, 1)["candidate_id"]

    def test_rollback_creates_a_child_without_overwriting_history(self):
        initial = self.persona.get(self.character)
        self.assertEqual(initial["version"], 1)
        edit = self.persona.control(self.character, "edit-1", {
            "action": "edit", "expected_persona_version": 1, "field_id": "interest",
            "value": {"value": "散步", "scene": "户外"},
        })
        self.assertEqual(edit["version"], 2)
        rollback = self.persona.control(self.character, "rollback-1", {
            "action": "rollback", "expected_persona_version": 2, "target_version": 1,
        })
        self.assertEqual(rollback["version"], 3)
        self.assertEqual(self.persona.get(self.character)["fields"], initial["fields"])
        restored = self.persona.get(self.character, 3)
        self.assertEqual((restored["parent_version"], restored["restored_from"]), (2, 1))
        self.assertIn("interest", self.persona.get(self.character, 2)["fields"])

    def test_candidate_consumes_independent_sources_and_forget_revokes_rollback(self):
        memory = self.store.memory
        event1 = source(self.store, self.scope, "walk-1", "我们完成了散步")
        event2 = source(self.store, scopes_card(self.store, self.character), "walk-2", "我们完成了散步")
        candidate = memory.extract(self.character, event1)["candidate_id"]
        self.assertEqual(memory.extract(self.character, event2)["candidate_id"], candidate)
        memory_id = memory.review(self.character, candidate, "approve-memory",
                                  {"action": "accept", "expected_version": 1})["memory_id"]
        proposed = self.persona.evaluate(self.character, memory_id, 1, 1, 1)["candidate_id"]
        self.assertEqual(self.persona.evaluate(self.character, memory_id, 1, 1, 1)["candidate_id"], proposed)
        self.assertEqual(self.persona.get(self.character)["fields"], {})
        inspection = self.persona.inspect(self.character, proposed)
        self.assertEqual({r["source_event_id"] for r in inspection["evidence_refs"]}, {event1, event2})
        self.persona.control(self.character, "accept-habit", {
            "action": "accept", "expected_persona_version": 1, "candidate_id": proposed,
            "expected_candidate_version": 1,
        })
        self.assertIn("habit", self.persona.get(self.character)["fields"])
        memory.review(self.character, memory_id, "forget-memory", {"action": "forget", "expected_version": 1})
        self.assertEqual(self.persona.get(self.character)["fields"], {})
        self.persona.control(self.character, "rollback-forgotten", {
            "action": "rollback", "expected_persona_version": 2, "target_version": 2,
        })
        self.assertEqual(self.persona.get(self.character)["fields"], {})
        self.assertEqual(self.persona.get(self.character, 3)["evidence_refs"], [])

    def test_insufficient_and_wrong_subject_cannot_be_combined_with_own_inferences(self):
        memory, candidate = self.propose("我观察到你核对后承认错误")
        self.assertIsNone(candidate)
        self.assertEqual(self.persona.evaluate(self.character, memory, 1, 1, 1)["status"], "insufficient_evidence")
        owner_fact = self.approve("我喜欢咖啡", 3)
        inferred = self.approve("你好", 3, kind="assistant", reply="我把自己看作学习伙伴")
        for memory in (owner_fact, inferred):
            with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
                self.persona.evaluate(self.character, memory, 1, 1, 1)

    def test_owner_review_controls_and_stale_candidate(self):
        memory, candidate = self.propose("我观察到你主动了解园艺")
        self.assertEqual(self.persona.candidates_page(self.character, None, 1)["items"][0]["id"], candidate)
        args = {"candidate_id": candidate, "expected_candidate_version": 1}
        with self.assertRaisesRegex(Rejected, "automatic_unavailable"):
            self.review("auto", 1, **args)
        self.persona.test_policies = {"interest": "immutable"}
        with self.assertRaisesRegex(Rejected, "field_read_only"):
            self.review("accept", 1, **args)
        self.persona.test_policies = {"interest": "user_only"}
        with self.assertRaisesRegex(Rejected, "automatic_unavailable"):
            self.review("auto", 1, **args)
        for field in ("character_id", "energy", "relationship"):
            with self.assertRaisesRegex(Rejected, "field_read_only"):
                self.review("edit", 1, field_id=field, value=None)
        self.review("lock", 1, field_id="interest", locked=True)
        with self.assertRaisesRegex(Rejected, "field_locked"):
            self.review("accept", 1, **args)
        self.review("lock", 1, field_id="interest", locked=False)
        edited = self.review("edit_candidate", 1, value={"value":"园艺", "scene":"阳台"}, **args)
        inspection = self.persona.inspect(self.character, candidate)
        self.assertEqual(inspection["after"]["scene"], "阳台")
        self.assertTrue(inspection["edited"])
        _, stale = self.propose("我观察到你先确认重点再回答")
        accepted = self.review("accept", 1, candidate_id=candidate, expected_candidate_version=edited["candidate_version"])
        self.assertEqual(accepted["version"], 2)
        self.assertEqual(self.persona.get(self.character)["fields"]["interest"]["value"], "园艺")
        self.assertEqual(self.persona.inspect(self.character, stale)["status"], "stale")
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.review("accept", 2, candidate_id=stale, expected_candidate_version=2)
        self.assertEqual(self.persona.evaluate(self.character, memory, 1, 2, 1)["candidate_id"], candidate)
        first = self.persona.versions_page(self.character, 0, 1)
        self.assertEqual(self.persona.versions_page(self.character, first["next_cursor"], 1)["items"][0]["version"], 2)
        actions = [row["action"] for row in self.persona.audit(self.character, 0, 12)["items"]]
        self.assertEqual(actions, ["lock", "lock", "edit_candidate", "accept"])

    def test_pause_and_explicit_auto_policy(self):
        self.persona.test_policies = {"expression_style": "auto_with_evidence"}
        _, candidate = self.propose("我观察到你先给短结论再解释")
        self.review("pause", 1, paused=True)
        with self.assertRaisesRegex(Rejected, "automatic_unavailable"):
            self.review("auto", 1, candidate_id=candidate, expected_candidate_version=1)
        self.review("edit", 1, field_id="boundaries", value={"value":"谨慎", "scene":"私下"})
        self.assertTrue(self.persona.get(self.character)["paused"])
        _, next_candidate = self.propose("我观察到你先询问再给建议", version=2)
        self.persona.test_policies["interaction_preference"] = "auto_with_evidence"
        self.review("pause", 2, paused=False)
        self.review("auto", 2, candidate_id=next_candidate, expected_candidate_version=1)
        self.assertEqual(self.persona.get(self.character)["action"], "auto")
        self.assertEqual(set(self.persona.live_fields(self.scope, 1, 3)), {"boundaries"})
        self.assertNotEqual(self.persona.get(self.character)["created_by"], self.store.identity.owner()["actor_id"])

    def test_correction_and_revoked_permission_redact_old_derived_persona(self):
        memory, proposed = self.propose("我们完成了散步")
        self.review("accept", 1, candidate_id=proposed, expected_candidate_version=1)
        original, meta = build(self.store, self.scope, include_persona=True)
        self.assertEqual(original["persona"]["version"], 2)
        self.assertTrue(self.persona.matches_snapshot(self.scope, meta))
        self.store.memory.review(self.character, memory, "correct", {
            "action": "correct", "expected_version": 1, "content": "共同完成：读书计划",
        })
        self.assertFalse(self.persona.matches_snapshot(self.scope, meta))
        self.assertIsNone(self.persona.inspect(self.character, proposed)["after"])
        self.assertEqual(self.persona.evaluate(self.character, memory, 2, 2, 1)["status"], "insufficient_evidence")
        _, pending = self.propose("我观察到你先确认重点再回答", version=2)
        archived = self.store.identity.set_state(self.character, "archived", 1, self.store.withdraw_queued)
        restored = self.store.identity.set_state(self.character, "active", archived["version"], self.store.withdraw_queued)
        self.assertEqual(restored["permission_version"], 3)
        self.assertEqual(self.persona.inspect(self.character, pending)["status"], "invalid")
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.review("accept", 2, candidate_id=pending, expected_candidate_version=1)
        self.review("rollback", 2, target_version=2)
        self.assertEqual(self.persona.get(self.character)["fields"], {})

    def test_same_name_projects_by_character_and_sqlite_rejects_cross_scope(self):
        memory, proposed = self.propose("我们完成了散步")
        self.review("accept", 1, candidate_id=proposed, expected_candidate_version=1)
        peer = self.store.identity.copy(self.character, self.card["display_name"])
        peer_scope = scopes_card(self.store, peer["character_id"])
        own_scope = scopes_card(self.store, self.character)
        first, meta = build(self.store, self.scope, include_persona=True)
        second, _ = build(self.store, own_scope, include_persona=True)
        peer_context, _ = build(self.store, peer_scope, include_persona=True)
        self.assertEqual(first["persona"], second["persona"])
        self.assertNotEqual(first["persona"], peer_context["persona"])
        self.assertEqual(meta, build(self.store, self.scope, include_persona=True)[1])
        self.assertNotIn("persona", build(self.store, self.scope)[0])
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.persona.evaluate(peer["character_id"], memory, 1, 1, 1)
        with self.assertRaises(sqlite3.IntegrityError), self.store.db:
            self.store.db.execute("""
                INSERT INTO persona_versions VALUES (?,?,2,1,NULL,?,'accept',?,0)
            """, (*peer_scope[:2], proposed, self.store.identity.owner()["actor_id"]))
        refs = self.persona.inspect(self.character, proposed)["evidence_refs"]
        with self.assertRaises(sqlite3.IntegrityError), self.store.db:
            self.store.db.execute("""
                INSERT INTO persona_versions VALUES (?,?,3,2,NULL,NULL,'edit',?,0)
            """, (*self.scope[:2], peer["actor_id"]))
        with self.assertRaises(sqlite3.IntegrityError), self.store.db:
            self.store.db.execute("""
                INSERT INTO evolution_evidence VALUES (?,?,?,?,?,?,?,?,?)
            """, (*peer_scope[:2], proposed, "habit", memory, 1, refs[0]["evidence_id"],
                  refs[0]["source_event_id"], self.store.identity.owner()["actor_id"]))
        with self.assertRaises(sqlite3.IntegrityError), self.store.db:
            self.store.db.execute("""
                INSERT INTO evolution_evidence VALUES (?,?,?,?,?,?,?,?,?)
            """, ("other-owner", self.scope.character_id, proposed, "habit", memory, 1, refs[0]["evidence_id"],
                  refs[0]["source_event_id"], self.store.identity.owner()["actor_id"]))

    def test_rejected_candidate_and_rollback_leave_consumption_intact(self):
        memory, proposed = self.propose("我观察到你主动了解园艺")
        self.review("reject", 1, candidate_id=proposed, expected_candidate_version=1)
        self.review("rollback", 1, target_version=1)
        replay = self.persona.evaluate(self.character, memory, 1, 2, 1)
        self.assertEqual(replay, {"candidate_id": proposed, "status": "rejected"})
        self.assertEqual(self.persona.get(self.character)["fields"], {})
        self.assertFalse(self.persona.candidates_page(self.character, None, 12)["items"])

    def test_rollback_allows_new_independent_growth(self):
        memory, original = self.propose("我们完成了散步")
        self.review("accept", 1, candidate_id=original, expected_candidate_version=1)
        self.review("rollback", 2, target_version=1)
        self.assertEqual(self.persona.evaluate(self.character, memory, 1, 3, 1)["candidate_id"], original)
        _, fresh = self.propose("我观察到你先确认重点再回答", version=3)
        self.assertNotEqual(fresh, original)
        self.review("accept", 3, candidate_id=fresh, expected_candidate_version=1)
        self.assertEqual(self.persona.get(self.character)["fields"]["habit"]["value"], "先确认重点")

    def test_cold_reconciliation_rejects_reply_under_forgotten_persona(self):
        memory, candidate = self.propose("我们完成了散步")
        self.review("accept", 1, candidate_id=candidate, expected_candidate_version=1)
        self.store.submit("native-pending", "你好", scope=self.scope)
        self.store.record_context("old-session", build(self.store, self.scope, include_persona=True)[1], self.scope)
        self.store.claim("old-session")
        self.store.bound("native-pending", "native-id")
        self.store.turn("native-pending", 1)
        self.store.interrupted()
        self.store.memory.review(self.character, memory, "forget", {"action":"forget", "expected_version":1})
        row = self.store.reconciliation_targets()[0]
        core = Core(SimpleNamespace(), self.store)
        core.apply_evidence(row, 1, {"state":"known", "kind":"completed",
                                    "messages":[{"messageId":"late", "text":"愿意陪伴散步"}]})
        reconciled = self.store.get("native-pending")
        self.assertEqual(reconciled["turn_state"], "failed")
        self.assertIsNone(reconciled["response"])

    def test_late_and_forged_reflections_cannot_commit(self):
        memory = self.approve("我观察到你主动了解园艺", 2)
        owner = self.store.identity.owner()["actor_id"]

        class Forged(LocalChineseReflection):
            def reflect(self, request):
                return replace(super().reflect(request), subject_actor_id=owner)

        self.persona.adapter = Forged()
        with self.assertRaisesRegex(Rejected, "proposal_unverified"):
            self.persona.evaluate(self.character, memory, 1, 1, 1)

        edit = self.review

        class Late(LocalChineseReflection):
            def reflect(self, request):
                edit("edit", 1, field_id="interest", value={"value":"拼图", "scene":"休息"})
                return super().reflect(request)

        self.persona.adapter = Late()
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.persona.evaluate(self.character, memory, 1, 1, 1)
        self.assertFalse(self.persona.candidates_page(self.character, None, 10, pending_only=False)["items"])
        self.assertEqual(self.persona.get(self.character)["fields"]["interest"]["value"], "拼图")

    def test_concurrent_automatic_commit_and_user_edit_preserve_user_choice(self):
        _, proposed = self.propose("我观察到你主动了解园艺")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "core.sqlite"
            with sqlite3.connect(path) as connection:
                self.store.db.backup(connection)
            for automatic_first in (False, True, None):
                trial = path.with_suffix(f".{automatic_first}")
                trial.write_bytes(path.read_bytes())
                start = Barrier(2)

                def compete(action):
                    store = Store(trial)
                    try:
                        store.persona.test_policies = {"interest": "auto_with_evidence"}
                        start.wait(timeout=5)
                        # Reproduce both acquisition orders against independent SQLite writers.
                        waits = (action == "auto" and automatic_first is False
                                 or action == "edit" and automatic_first is True)
                        if waits:
                            after.wait(timeout=5)
                        change = {"action": action, "expected_persona_version": 1}
                        if action == "auto":
                            change.update(candidate_id=proposed, expected_candidate_version=1)
                        else:
                            change.update(field_id="interest", value={"value":"拼图", "scene":"闲暇"})
                        try:
                            return store.persona.control(self.character, action, change)
                        except Rejected as exc:
                            return str(exc)
                        finally:
                            if not waits and automatic_first is not None:
                                after.wait(timeout=5)
                    finally:
                        store.close()

                after = Barrier(2)
                with ThreadPoolExecutor(max_workers=2) as executor:
                    automatic = executor.submit(compete, "auto")
                    user = executor.submit(compete, "edit")
                    automatic_result = automatic.result()
                    committed = isinstance(automatic_result, dict)
                    self.assertEqual(user.result()["version"], 3 if committed else 2)
                    self.assertEqual(automatic_result["version"] if committed else automatic_result,
                                     2 if committed else "version_conflict")
                    if automatic_first is not None:
                        self.assertEqual(committed, automatic_first)
                reopened = Store(trial)
                try:
                    self.assertEqual(reopened.persona.get(self.character)["fields"]["interest"]["value"], "拼图")
                finally:
                    reopened.close()


class PersonaMigrationTests(unittest.TestCase):
    def test_numbered_upgrade_preserves_v4_memory_and_v2_rows_and_rolls_back_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "core.sqlite"
            create_v2(path)
            with patch("aetheria_m0.store.VERSION", 4):
                store = Store(path)
                card, scope = new_conversation(store)
                store.submit("before-v5", "我们完成了散步", scope=scope)
                event = store.db.execute("""
                    SELECT source_event_id FROM experience_sources WHERE operation='before-v5'
                """).fetchone()[0]
                candidate = store.memory.extract(scope.character_id, event)["candidate_id"]
                memory = store.memory.review(scope.character_id, candidate, "before-v5",
                                             {"action": "accept", "expected_version": 1})["memory_id"]
                def rows(db):
                    return [db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in (
                        "operations", "conversation_history", "experience_sources", "memory_items",
                        "memory_evidence", "memory_versions", "memory_reviews", "memory_source_links",
                    )]
                original = rows(store.db)
                store.close()
            inode = path.stat().st_ino
            migration = (MIGRATIONS / "005.sql").read_text()
            with patch.object(Path, "read_text", return_value=migration + "\nSELECT * FROM invalid_persona_migration;"):
                with self.assertRaises(sqlite3.OperationalError):
                    Store(path)
            with sqlite3.connect(path) as db:
                db.row_factory = sqlite3.Row
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 4)
                self.assertFalse(db.execute("SELECT name FROM sqlite_master WHERE name='personas'").fetchone())
                self.assertEqual(rows(db), original)
            updated = Store(path)
            try:
                self.assertEqual(path.stat().st_ino, inode)
                self.assertEqual(updated.db.execute("PRAGMA user_version").fetchone()[0], VERSION)
                self.assertEqual(rows(updated.db), original)
                self.assertEqual(updated.persona.get(card["character_id"])["fields"], {})
                self.assertEqual(updated.retrieval.search(scope.character_id, {}, None, 2)["items"][0]["id"], memory)
                self.assertFalse(updated.db.execute("PRAGMA foreign_key_check").fetchall())
            finally:
                updated.close()
