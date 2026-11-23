"""Core relationship, elapsed-time affect and scoped evidence invariants."""
from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.core import Core
from aetheria_m0.history import TOKEN_BUDGET, build, snapshot_live
from aetheria_m0.identity import now_ms
from aetheria_m0.memory import VISIBILITY
from aetheria_m0.social_signals import LocalSocialAdapter, TEST_WINDOWS
from aetheria_m0.store import Rejected, Store, VERSION
from m0.tests.test_identity_conversation import MIGRATIONS, new_conversation
from m0.tests.test_memory import scopes_card, source

JOINT = "我们共同核对了分工并各自兑现约定"
SHARING = "我们自愿分享了旅行回忆"


class SocialTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:", emotion_policies=TEST_WINDOWS)
        self.addCleanup(self.store.close)
        self.card, self.scope = new_conversation(self.store)
        self.character = self.card["character_id"]
        self.owner = self.store.identity.owner()["actor_id"]
        self.rel, self.affect = self.store.relationship, self.store.emotion
        self.seq = 0

    def approved(self, text, count=1, *, subject=None, scope=None, reply=None):
        scope = scope or self.scope
        refs = []
        candidate = None
        for _ in range(count):
            self.seq += 1
            event = source(self.store, scope, f"source-{self.seq}", text,
                           kind="assistant" if reply else "user", reply=reply or "普通回复")
            refs.append(event)
            candidate = self.store.memory.extract(scope.character_id, event)["candidate_id"]
        if candidate is None:
            return None, refs
        version = 1
        if subject is not None:
            result = self.store.memory.review(scope.character_id, candidate, f"edit-{self.seq}", {
                "action":"edit", "expected_version":1, "subject_actor_id":subject,
            })
            version = result["version"]
        result = self.store.memory.review(scope.character_id, candidate, f"approve-{self.seq}", {
            "action":"accept", "expected_version":version,
        })
        return result["memory_id"], refs

    def evaluate(self, memory, dimension, *, subject=None, scope=VISIBILITY, expected=0):
        return self.rel.evaluate(self.character, subject or self.owner, scope, dimension, memory, 1, 1, expected)

    def review(self, domain, action, version, candidate=None, **data):
        self.seq += 1
        change = {"action":action, "expected_version":version, **data}
        if candidate is not None:
            change["candidate_id"] = candidate
        return domain.review(self.character, f"review-{self.seq}", change)

    def test_unknown_states_for_a_new_character(self):
        relation = self.rel.project(self.character, self.owner)
        affect = self.affect.project(self.character)
        self.assertEqual((relation["version"], relation["state"]), (0, {}))
        self.assertEqual((affect["version"], affect["state"]), (0, "unknown"))
        self.assertEqual(affect["subject_actor_id"], self.card["actor_id"])

    def test_owner_and_external_have_distinct_scopes_and_evidence(self):
        external = self.store.identity.confirm_external(self.character, "同事")["subject_actor_id"]
        second = self.store.identity.confirm_external(self.character, "同事")["subject_actor_id"]
        other = scopes_card(self.store, self.character)
        item, sources = self.approved(JOINT, 2)
        external_item, external_sources = self.approved(
            f"我记录对象[{external}]和你一起核对了拼图步骤", 2, subject=external, scope=other)
        owner_candidate = self.evaluate(item, "familiarity")["candidate_id"]
        external_candidate = self.evaluate(external_item, "familiarity", subject=external)["candidate_id"]
        for candidate in (owner_candidate, external_candidate):
            self.review(self.rel, "accept", 0, candidate)
        self.assertEqual({r["source_event_id"] for r in self.rel.project(self.character, self.owner)["evidence_refs"]},
                         set(sources))
        self.assertEqual({r["source_event_id"] for r in self.rel.project(self.character, external)["evidence_refs"]},
                         set(external_sources))
        self.assertFalse(self.rel.project(self.character, second)["state"])
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.evaluate(external_item, "familiarity", subject=second)
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.evaluate(external_item, "familiarity", expected=1)
        self.assertEqual(self.evaluate(item, "familiarity", scope=other.conversation_id)["status"],
                         "insufficient_evidence")
        scoped = self.evaluate(item, "familiarity", scope=self.scope.conversation_id)["candidate_id"]
        self.review(self.rel, "accept", 0, scoped)
        self.assertFalse(self.rel.project(self.character, self.owner, other.conversation_id)["state"])
        peer = self.store.identity.copy(self.character, self.card["display_name"])
        self.assertFalse(self.rel.project(peer["character_id"], self.owner)["state"])
        cue, _ = build(self.store, self.scope, include_social=True)
        self.assertEqual(cue["social"]["relationship"]["subject_actor_id"], self.owner)
        self.assertNotIn(external, str(cue["social"]))
        self.review(self.rel, "correct", 1, dimension="familiarity", subject_actor_id=self.owner, scope_id=VISIBILITY)
        self.assertEqual(self.rel.inspect(self.character, owner_candidate)["invalidations"], ["corrected"])
        for candidate in (external_candidate, scoped):
            self.assertEqual(self.rel.inspect(self.character, candidate)["invalidations"], [])

    def test_dimension_replay_correction_review_and_explicit_denials(self):
        item, refs = self.approved(JOINT, 2)
        first = self.evaluate(item, "familiarity")["candidate_id"]
        stale = self.evaluate(item, "trust")["candidate_id"]
        self.assertEqual(self.evaluate(item, "familiarity")["candidate_id"], first)
        trust = {"action":"accept", "expected_version":0, "candidate_id":first}
        result = self.rel.review(self.character, "same-review", trust)
        self.assertEqual(self.rel.review(self.character, "same-review", trust), result)
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.rel.review(self.character, "same-review", {**trust, "action":"reject"})
        self.assertEqual(self.rel.inspect(self.character, stale)["status"], "stale")
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.review(self.rel, "accept", 1, stale)
        fresh = self.evaluate(item, "trust", expected=1)["candidate_id"]
        self.review(self.rel, "accept", 1, fresh)
        first_detail = self.rel.inspect(self.character, first)
        second_detail = self.rel.inspect(self.character, fresh)
        self.assertNotEqual(first_detail["reason"], second_detail["reason"])
        for detail in (first_detail, second_detail):
            self.assertEqual({row["source_event_id"] for row in detail["evidence_refs"]}, set(refs))
        share_item, _ = self.approved(SHARING, 2)
        refused = self.evaluate(share_item, "intimacy", expected=2)["candidate_id"]
        self.review(self.rel, "reject", 2, refused)
        self.assertEqual(self.evaluate(share_item, "intimacy", expected=2)["status"], "rejected")
        self.assertEqual(set(self.rel.project(self.character, self.owner)["state"]), {"familiarity","trust"})
        self.assertEqual(self.store.identity.get(self.character)["permission_version"], 1)
        self.review(self.rel, "correct", 2, dimension="trust", subject_actor_id=self.owner, scope_id=VISIBILITY)
        self.assertEqual(self.rel.project(self.character, self.owner)["version"], 3)
        self.assertNotIn("trust", self.rel.project(self.character, self.owner)["state"])
        self.assertIn("trust", self.rel.project(self.character, self.owner, version=2)["state"])
        self.assertEqual(self.evaluate(item, "trust", expected=3)["candidate_id"], fresh)
        page = self.rel.events(self.character, self.owner, VISIBILITY, 1, 12)
        self.assertIsNotNone(page["items"][1]["before"])
        self.assertIsNone(page["items"][1]["after"])
        self.assertEqual([r["action"] for r in self.rel.audit(self.character, 0, 12)["items"]],
                         ["accept", "accept", "reject", "correct"])

    def test_forget_and_permission_change_invalidate_all_relevant_projections(self):
        item, _ = self.approved(JOINT, 2)
        first = self.evaluate(item, "familiarity")["candidate_id"]
        self.review(self.rel, "accept", 0, first)
        pending = self.evaluate(item, "trust", expected=1)["candidate_id"]
        affect_item, _ = self.approved("我们完成了散步")
        effect = self.affect.evaluate(self.character, self.card["actor_id"], affect_item, 1, 1, 0,
                                      "window_hold", 30_000)["candidate_id"]
        self.review(self.affect, "accept", 0, effect)
        doc, snap = build(self.store, self.scope, include_social=True)
        self.assertTrue(snapshot_live(self.store, self.scope, snap))
        self.assertEqual(doc["token_budget"], TOKEN_BUDGET)
        self.assertNotIn("social", build(self.store, self.scope)[0])
        self.store.memory.review(self.character, item, "forget", {"action":"forget", "expected_version":1})
        self.assertEqual(self.rel.inspect(self.character, pending)["status"], "invalid")
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.review(self.rel, "accept", 1, pending)
        self.assertFalse(self.rel.project(self.character, self.owner)["state"])
        old = self.rel.events(self.character, self.owner, VISIBILITY, 0, 12)["items"][0]
        self.assertIsNone(old["after"])
        self.assertFalse(snapshot_live(self.store, self.scope, snap))
        self.assertIn("forgotten", self.rel.inspect(self.character, first)["invalidations"])
        archived = self.store.identity.set_state(self.character, "archived", self.card["version"], self.store.withdraw_queued)
        self.store.identity.set_state(self.character, "active", archived["version"], self.store.withdraw_queued)
        self.assertEqual(self.affect.project(self.character)["validity"], "invalid")
        self.assertIn("permission_changed", self.affect.inspect(self.character, effect)["invalidations"])

    def test_relationship_correction_is_atomic_idempotent_and_dimension_scoped(self):
        item, _ = self.approved(JOINT, 2)
        trust = self.evaluate(item, "trust")["candidate_id"]
        self.review(self.rel, "accept", 0, trust)
        _, old = build(self.store, self.scope, include_social=True)

        familiarity = self.evaluate(item, "familiarity", expected=1)["candidate_id"]
        self.review(self.rel, "accept", 1, familiarity)
        self.assertTrue(snapshot_live(self.store, self.scope, old))
        self.assertFalse(snapshot_live(self.store, self.scope, old, dispatch=True))
        change = {"action":"correct", "expected_version":2, "dimension":"trust",
                  "subject_actor_id":self.owner, "scope_id":VISIBILITY}
        with patch.object(self.rel.evidence, "review", side_effect=sqlite3.IntegrityError):
            with self.assertRaises(sqlite3.IntegrityError):
                self.rel.review(self.character, "correct-trust", change)
        self.assertTrue(snapshot_live(self.store, self.scope, old))
        self.assertEqual(self.rel.project(self.character, self.owner)["version"], 2)

        fixed = self.rel.review(self.character, "correct-trust", change)
        self.assertEqual(self.rel.review(self.character, "correct-trust", change), fixed)
        self.assertFalse(snapshot_live(self.store, self.scope, old))
        self.assertEqual(self.rel.inspect(self.character, trust)["invalidations"], ["corrected"])
        self.assertEqual(self.rel.inspect(self.character, familiarity)["invalidations"], [])
        projected = self.rel.project(self.character, self.owner)
        self.assertEqual((projected["version"], set(projected["state"])), (3, {"familiarity"}))
        self.assertEqual([row["action"] for row in self.rel.audit(self.character, 0, 12)["items"]],
                         ["accept", "accept", "correct"])

    def test_emotion_policies_clock_and_no_state_writes_on_expiry(self):
        for policy, halfway in (("window_hold", "settled"), ("window_fade", "fading")):
            with self.subTest(policy=policy), closing(Store(":memory:", emotion_policies=TEST_WINDOWS)) as store:
                card, scope = new_conversation(store)
                char, actor = card["character_id"], card["actor_id"]
                event = source(store, scope, "walk", "我们完成了散步")
                original = store.memory.extract(char, event)["candidate_id"]
                memory = store.memory.review(char, original, "accept-memory", {
                    "action":"accept","expected_version":1,
                })["memory_id"]
                when = store.memory.evidence(scope[:2], memory=memory, version=1)[0]["occurred_at"]
                now = [max(now_ms(), when+100)]
                store.emotion.clock = lambda: now[0]
                edit = {"action":"accept", "expected_version":0}
                with self.assertRaisesRegex(Rejected, "subject_unresolved"):
                    store.emotion.evaluate(char, store.identity.owner()["actor_id"], memory, 1, 1, 0, policy, 60_000)
                with self.assertRaisesRegex(Rejected, "subject_unresolved"):
                    store.emotion.project(char, store.identity.owner()["actor_id"])
                with self.assertRaisesRegex(Rejected, "invalid_request"):
                    store.emotion.evaluate(char, actor, memory, 1, 1, 0, None, 60_000)
                args = (char, actor, memory, 1, 1, 0, policy, 60_000)
                candidate = store.emotion.evaluate(*args)["candidate_id"]
                self.assertEqual(store.emotion.evaluate(*args)["candidate_id"], candidate)
                with self.assertRaisesRegex(Rejected, "id_conflict"):
                    store.emotion.evaluate(*args[:-1], 90_000)
                store.emotion.review(char, "commit", {**edit, "candidate_id":candidate})
                projected = store.emotion.project(char)
                self.assertEqual((projected["state"], projected["precision"]), ("settled", "coarse"))
                self.assertGreaterEqual(projected["updated_at"], projected["observed_at"])
                now[0] = when + 30_000
                projected = store.emotion.project(char)
                self.assertEqual(projected["state"], halfway)
                self.assertEqual(projected["precision"], "low" if policy=="window_fade" else "coarse")
                now[0] = when + 60_000
                expired = store.emotion.project(char)
                self.assertEqual((expired["version"], expired["state"], expired["validity"]), (1,"unknown","expired"))
                self.assertEqual(expired["evidence_refs"], [])
                self.assertNotIn("social", build(store, scope, include_social=True)[0])
                self.assertEqual(store.persona.get(char)["version"], 1)
                self.assertEqual([r["id"] for r in store.retrieval.search(char, {}, None, 12)["items"]], [memory])
                self.assertEqual(store.queued(), 0)
                self.assertEqual(len(store.emotion.audit(char, 0, 12)["items"]), 1)

    def test_emotion_test_windows_need_explicit_configuration(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "emotion.sqlite"
            with closing(Store(path, emotion_policies=TEST_WINDOWS)) as store:
                card, scope = new_conversation(store)
                char, actor = card["character_id"], card["actor_id"]
                event = source(store, scope, "walk", "我们完成了散步")
                memory = store.memory.extract(char, event)["candidate_id"]
                memory = store.memory.review(char, memory, "memory", {"action":"accept", "expected_version":1})
                args = (char, actor, memory["memory_id"], 1, 1, 0, "window_hold", 3_600_000)
                candidate = store.emotion.evaluate(*args)["candidate_id"]
            change = {"action":"accept", "expected_version":0, "candidate_id":candidate}
            with closing(Store(path)) as store:
                with self.assertRaisesRegex(Rejected, "invalid_request"):
                    store.emotion.evaluate(*args)
                with self.assertRaisesRegex(Rejected, "invalid_request"):
                    store.emotion.review(char, "emotion", change)
            with closing(Store(path, emotion_policies=TEST_WINDOWS)) as store:
                store.emotion.review(char, "emotion", change)
                self.assertEqual(store.emotion.project(char)["state"], "settled")
            with closing(Store(path)) as store:
                affect = store.emotion.project(char)
                self.assertEqual((affect["state"], affect["version"]), ("unknown", 1))
                self.assertEqual(store.emotion.audit(char, 0, 12)["items"][0]["action"], "accept")

    def test_unverified_adapter_and_database_reject_wrong_actor_relationship_evidence(self):
        memory, _ = self.approved(JOINT, 2)
        subject = self.store.identity.confirm_external(self.character, "测试同事")["subject_actor_id"]

        class Forged(LocalSocialAdapter):
            def relationship(self, memory, dimension):
                return replace(super().relationship(memory, dimension), subject=subject)

        self.rel.adapter = Forged()
        with self.assertRaisesRegex(Rejected, "proposal_unverified"):
            self.evaluate(memory, "trust")
        self.rel.adapter = LocalSocialAdapter()
        accepted = self.evaluate(memory, "trust")["candidate_id"]
        peer, peer_scope = new_conversation(self.store)
        with self.assertRaisesRegex(Rejected, "not_found"):
            self.rel.inspect(peer["character_id"], accepted)
        card, scope = self.card, self.scope
        mid, _ = self.approved("我们完成了散步")
        root = self.affect.evaluate(self.character, card["actor_id"], mid, 1, 1, 0, "window_fade", 60_000)["candidate_id"]
        refs = self.affect.inspect(self.character, root)["evidence_refs"][0]
        with self.assertRaises(sqlite3.IntegrityError), self.store.db:
            self.store.db.execute("INSERT INTO emotion_states VALUES (?,?,?)", (*scope[:2], self.owner))
        with self.assertRaises(sqlite3.IntegrityError), self.store.db:
            self.store.db.execute("""
                INSERT INTO social_evidence_sets VALUES (?,?,?,?,'emotion',?,1,1,?,0)
            """, ("wrong", *peer_scope[:2], card["actor_id"], mid, self.owner))
        with self.assertRaises(sqlite3.IntegrityError), self.store.db:
            self.store.db.execute("""
                INSERT INTO social_evidence_sets VALUES (?,?,?,?,'emotion',?,1,1,?,0)
            """, ("wrong", "another-owner", self.character, card["actor_id"], mid, self.owner))
        candidate = self.affect.candidate(scope[:2], root)
        with self.assertRaises(sqlite3.IntegrityError), self.store.db:
            self.store.db.execute("INSERT INTO social_evidence_links VALUES (?,?,?,?,?,?,?)", (
                candidate["evidence_set_id"], *peer_scope[:2], mid, 1, refs["evidence_id"], refs["source_event_id"]))

    def test_context_expiry_while_idle_rebuilds_and_correction_disables_old_snapshot(self):
        item, _ = self.approved("我们完成了散步")
        before = self.store.memory.evidence(self.scope[:2], memory=item, version=1)[0]["occurred_at"]
        now = [max(before+1, now_ms())]
        self.affect.clock = lambda: now[0]
        cid = self.affect.evaluate(self.character, self.card["actor_id"], item, 1, 1, 0,
                                   "window_hold", 30_000)["candidate_id"]
        self.review(self.affect, "accept", 0, cid)
        self.store.record_context("sent", build(self.store, self.scope, include_social=True)[1], self.scope)
        self.store.submit("target", "延迟回答", scope=self.scope)
        self.store.claim("sent")
        self.store.bound("target", "native-user")
        self.store.turn("target", 1)
        snapshot = self.store.context_for_turn("target")
        self.assertTrue(snapshot_live(self.store, *snapshot, dispatch=True))
        now[0] = before+30_000
        self.assertFalse(snapshot_live(self.store, *snapshot, dispatch=True))
        self.assertTrue(snapshot_live(self.store, *snapshot))
        self.store.interrupted()
        self.store.memory.review(self.character, item, "correct", {
            "action":"correct", "expected_version":1, "content":"共同完成：拼图",
        })
        self.assertFalse(snapshot_live(self.store, *snapshot))
        self.assertIn("superseded", self.affect.inspect(self.character, cid)["invalidations"])
        core = Core(SimpleNamespace(), self.store)
        core.apply_evidence(self.store.reconciliation_targets()[0], 1, {
            "state":"known","kind":"completed","messages":[{"messageId":"late","text":"旧依赖"}],
        })
        self.assertEqual(self.store.get("target")["turn_state"], "failed")
        self.assertIsNone(self.store.get("target")["response"])

    def test_late_adapter_result_revalidates_revoked_evidence_before_staging(self):
        rel_memory, _ = self.approved(JOINT, 2)
        emotion_memory, _ = self.approved("我们完成了散步")
        store, character = self.store, self.character

        class Late(LocalSocialAdapter):
            def relationship(self, memory, dimension):
                store.memory.review(character, rel_memory, "late-rel", {"action":"forget","expected_version":1})
                return super().relationship(memory, dimension)

            def emotion(self, memory):
                store.memory.review(character, emotion_memory, "late-emotion", {"action":"forget","expected_version":1})
                return super().emotion(memory)

        self.rel.adapter = self.affect.adapter = Late()
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.evaluate(rel_memory, "trust")
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.affect.evaluate(character, self.card["actor_id"], emotion_memory, 1, 1, 0, "window_hold", 30_000)
        for table, inspect in (("relationship_candidates", self.rel.inspect), ("emotion_candidates", self.affect.inspect)):
            self.assertFalse(self.rel.evidence.candidates(table, self.scope[:2], "", 12, inspect)["items"])

    def test_labeled_chinese_emotion_fixture(self):
        cases = json.loads(Path(__file__).with_name("emotion_zh_cases.json").read_text())
        for case in cases:
            with self.subTest(case=case["id"]):
                scope = self.scope
                card, self.scope = new_conversation(self.store)
                try:
                    memory, _ = self.approved(case["text"], reply=case.get("reply"))
                    actual = "no_memory"
                    if memory:
                        try:
                            result = self.affect.evaluate(card["character_id"], card["actor_id"], memory, 1, 1, 0,
                                                          "window_hold", 300_000)
                            actual = result["status"]
                            if result["candidate_id"]:
                                actual = self.affect.inspect(card["character_id"], result["candidate_id"])["signal"]
                        except Rejected as exc:
                            actual = str(exc)
                    self.assertEqual(actual, case["expect"])
                finally:
                    self.scope = scope

    def test_labeled_chinese_fixture(self):
        cases = json.loads(Path(__file__).with_name("social_zh_cases.json").read_text())
        for case in cases:
            with self.subTest(case=case["id"]):
                subject = None
                text = case["text"]
                # Each case has its own role to avoid prior evidence or review affecting the label.
                with closing(Store(":memory:")) as store:
                    old = self.store, self.scope
                    self.store = store
                    card, self.scope = new_conversation(store)
                    try:
                        if case.get("external"):
                            subject = store.identity.confirm_external(card["character_id"], case["id"])["subject_actor_id"]
                            text = case["text"].format(actor=subject)
                        memory, _ = self.approved(text, case["sources"], subject=subject, reply=case.get("reply"))
                        actual = "no_memory"
                        if memory:
                            owner = store.identity.owner()["actor_id"]
                            try:
                                actual = store.relationship.evaluate(card["character_id"], subject or owner, VISIBILITY,
                                                                     case["dimension"], memory, 1, 1, 0)["status"]
                            except Rejected as exc:
                                actual = str(exc)
                        self.assertEqual(actual, case["expected"])
                    finally:
                        self.store, self.scope = old


class SocialMigrationTests(unittest.TestCase):
    def test_v5_rows_are_unchanged_and_failed_migration_is_atomic(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "db.sqlite"
            with patch("aetheria_m0.store.VERSION", 5), closing(Store(path)) as store:
                card, scope = new_conversation(store)
                cid = card["character_id"]
                store.persona.control(cid, "existing-persona", {
                    "action":"edit", "expected_persona_version":1, "field_id":"interest",
                    "value":{"value":"散步", "scene":"室外"},
                })
                event = source(store, scope, "existing-conversation", "我喜欢咖啡")
                candidate = store.memory.extract(cid, event)["candidate_id"]
                store.memory.review(cid, candidate, "existing-memory", {"action":"accept","expected_version":1})
            tables = ("conversation_history","experience_sources","persona_versions","persona_field_values",
                      "memory_versions","memory_reviews","memory_source_links")
            def rows(db):
                return [db.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in tables]
            with closing(sqlite3.connect(path)) as db:
                baseline = rows(db)
            inode = path.stat().st_ino
            sql = (MIGRATIONS/"006.sql").read_text()
            with patch.object(Path,"read_text",return_value=sql+"\nSELECT * FROM injected_migration_failure;"):
                with self.assertRaises(sqlite3.OperationalError):
                    Store(path)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 5)
                self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='relationships'").fetchall())
                self.assertEqual(rows(db), baseline)
            with closing(Store(path)) as upgraded:
                self.assertEqual(upgraded.db.execute("PRAGMA user_version").fetchone()[0], VERSION)
                current = [[tuple(row) for row in table] for table in rows(upgraded.db)]
                self.assertEqual(current, baseline)
                self.assertFalse(upgraded.db.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(path.stat().st_ino, inode)
