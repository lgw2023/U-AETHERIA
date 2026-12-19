"""Cognitive preview composition, provenance, admission and budget contracts."""
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.cognitive import (
    CognitiveContextRequest,
    ContextBudgetProfile,
    LIVE_MEMORY_STRATEGY,
    LiveMemoryBudgetProfile,
    LiveMemoryContextRequest,
    ProviderRecipient,
)
from aetheria_m0.core import Core
from aetheria_m0.history import encode, snapshot_live
from aetheria_m0.live import BASE_CATEGORIES, MEMORY_CATEGORIES, PERSONA_CATEGORIES, COMBINED_CATEGORIES, read_route
from aetheria_m0.persona import LIVE_FIELDS
from aetheria_m0.memory import VISIBILITY
from aetheria_m0.social_signals import TEST_WINDOWS
from aetheria_m0.store import Rejected, Store
from m0.tests.test_identity_conversation import complete, new_conversation
from m0.tests.test_memory import scopes_card, source
from m0.tests.test_social import JOINT, SHARING


class CognitiveTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:", emotion_policies=TEST_WINDOWS)
        self.addCleanup(self.store.close)
        self.card, self.scope = new_conversation(self.store)
        self.peer, self.peer_scope = new_conversation(self.store)
        self.other = scopes_card(self.store, self.scope.character_id)
        self.owner = self.store.identity.owner()["actor_id"]
        self.cognitive = self.store.cognitive
        self.cognitive.assisted_binding = lambda *args, **kw: ("binding",)
        self.recipient = ProviderRecipient.loopback(12345)
        self.seq = 0

    def key(self):
        self.seq += 1
        return f"record-{self.seq}"

    def snapshot(self, text="请说说咖啡", *, scope=None, profile=ContextBudgetProfile()):
        return self.cognitive.build(CognitiveContextRequest(scope or self.scope, text, self.recipient, profile))

    def stage(self, text, count=1, *, scope=None, reply=None):
        scope = scope or self.scope
        for _ in range(count):
            event = source(self.store, scope, self.key(), text, reply=reply or "普通回复",
                           kind="assistant" if reply else "user")
            candidate = self.store.memory.extract(scope.character_id, event)["candidate_id"]
        return candidate, event

    def approve(self, text, count=1, *, scope=None, reply=None, external=None):
        scope = scope or self.scope
        cid, _ = self.stage(text, count, scope=scope, reply=reply)
        version = 1
        if external:
            version = self.store.memory.review(scope.character_id, cid, self.key(), {
                "action": "edit", "expected_version": 1, "subject_actor_id": external,
            })["version"]
        return self.store.memory.review(scope.character_id, cid, self.key(), {
            "action": "accept", "expected_version": version,
        })["memory_id"]

    def relationship(self, memory, dimension, version, *, subject=None, scope_id=VISIBILITY):
        character = self.scope.character_id
        candidate = self.store.relationship.evaluate(character, subject or self.owner, scope_id,
                                                     dimension, memory, 1, 1, version)["candidate_id"]
        self.store.relationship.review(character, self.key(), {
            "action":"accept", "expected_version":version, "candidate_id":candidate,
        })
        return candidate

    def edit_persona(self, version):
        return self.store.persona.control(self.scope.character_id, self.key(), {
            "action":"edit", "expected_persona_version":version, "field_id":"interest",
            "value":{"value":"园艺", "scene":"户外"},
        })

    def emotion(self, memory):
        cid = self.store.emotion.evaluate(self.scope.character_id, self.card["actor_id"], memory, 1, 1, 0,
                                         "window_hold", 3_600_000)["candidate_id"]
        self.store.emotion.review(self.scope.character_id, self.key(), {
            "action":"accept", "expected_version":0, "candidate_id":cid,
        })

    def test_combination_is_scoped_and_manifest_identifies_only_used_sources(self):
        memory = self.approve("我喜欢咖啡")
        joint = self.approve(JOINT, 2)
        self.relationship(joint, "trust", 0)
        self.relationship(joint, "familiarity", 0, scope_id=self.scope.conversation_id)
        external = self.store.identity.confirm_external(self.scope.character_id, "同事")["subject_actor_id"]
        external_item = self.approve(f"我记录对象[{external}]和你一起核对了拼图步骤", 2, external=external)
        self.relationship(external_item, "familiarity", 0, subject=external)
        self.edit_persona(1)
        self.emotion(self.approve("我们完成了散步"))
        complete(self.store, self.scope, self.key(), "SYNTHETIC-PRIVATE-ONLY", "本对话标记")
        first, second = self.snapshot(), self.snapshot(scope=self.other)
        for snapshot in (first, second):
            doc, manifest = snapshot.document, snapshot.manifest
            self.assertEqual(doc["identity"]["character_id"], self.scope.character_id)
            self.assertEqual(doc["policy"]["consent"], "no_additional_grant")
            self.assertEqual(doc["memory"][0]["memory_id"], memory)
            self.assertEqual(set(doc["social"]["relationship"]["state"]), {"trust"})
            self.assertEqual(doc["social"]["emotion"]["state"], "settled")
            self.assertIn("interest", doc["persona"]["fields"])
            self.assertEqual(set(manifest["included_blocks"]), set(manifest["included_refs"]))
            self.assertNotIn("喜欢：咖啡", str(manifest))
            self.assertNotIn("SYNTHETIC-PRIVATE-ONLY", str(manifest))
            self.assertNotIn(external, str(manifest))
            self.assertTrue(manifest["included_refs"]["memory"][0]["evidence"])
        self.assertIn("SYNTHETIC-PRIVATE-ONLY", str(first.document["turns"]))
        self.assertEqual(second.document["turns"], [])
        peer = self.snapshot(scope=self.peer_scope)
        self.assertEqual(peer.document["identity"]["display_name"], self.card["display_name"])
        self.assertFalse({"persona", "memory", "social"} & peer.document.keys())
        self.assertEqual(peer.document["turns"], [])
        self.assertEqual(self.store.db.execute("PRAGMA query_only").fetchone()[0], 0)
        self.store.db.execute("PRAGMA query_only=ON")
        self.assertEqual(first.manifest["context_hash"], self.snapshot().manifest["context_hash"])

    def test_chinese_query_cases(self):
        self.approve("我喜欢咖啡")
        self.stage("我喜欢牛奶")
        self.approve("普通对话", reply="我猜用户喜欢绿茶")
        self.approve("我们完成了散步")
        external = self.store.identity.confirm_external(self.scope.character_id, "同事")["subject_actor_id"]
        self.approve("我同事喜欢红茶", external=external)
        cases = json.loads(Path(__file__).with_name("cognitive_zh_cases.json").read_text())
        for case in cases:
            with self.subTest(case=case["id"]):
                result = self.snapshot(case["input"], scope=self.other)
                self.assertEqual([row["content"] for row in result.document.get("memory", ())], case["memory"])

    def test_turn_memory_reads_only_the_bound_session_and_rechecks_disclosure(self):
        memory = self.approve("我的工作日是周一")
        snap = self.snapshot("我的工作日是哪天？", scope=self.other)
        scope = self.other
        self.store.submit("question", "我的工作日是哪天？", scope=scope)
        def read():
            return self.cognitive.turn_memory(scope, "question", self.recipient)

        self.assertEqual(read(), {"bound": False, "turn_mode": None, "items": []})
        self.store.record_context("accepted", snap.metadata, scope)
        self.store.claim("accepted")
        self.store.db.execute("PRAGMA query_only=ON")
        try:
            item, = read()["items"]
            self.assertEqual((item["memory_id"], item["version"], item["content"]), (memory, 1, "工作日：周一"))
            self.assertEqual(item["sources"][0]["conversation"], self.store.conversations.get(self.scope)["number"])
            with self.assertRaisesRegex(Rejected, "not_found"):
                self.cognitive.turn_memory(self.peer_scope, "question", self.recipient)
            changed = self.cognitive.turn_memory(scope, "question", replace(self.recipient, port=23456))
            self.assertEqual(changed["items"], [{"memory_id": memory, "version": 1, "status": "unavailable"}])
        finally:
            self.store.db.execute("PRAGMA query_only=OFF")
        restricted = dict(snap.manifest, authorized_purposes=["conversation"])
        self.store.record_context("restricted-purpose", dict(snap.metadata, cognitive_manifest=restricted), scope)
        self.store.submit("another-question", "工作日？", scope=scope)
        self.store.claim("restricted-purpose")
        denied = self.cognitive.turn_memory(scope, "another-question", self.recipient)
        self.assertEqual(denied["items"], [{"memory_id": memory, "version": 1, "status": "unavailable"}])
        self.store.memory.review(scope.character_id, memory, self.key(), {
            "action": "correct", "expected_version": 1, "content": "工作日：周二",
        })
        self.assertEqual(read()["items"], [{"memory_id": memory, "version": 1, "status": "updated"}])
        self.store.memory.review(scope.character_id, memory, self.key(), {"action": "forget", "expected_version": 2})
        self.assertEqual(read()["items"], [{"memory_id": memory, "version": 1, "status": "forgotten"}])

    def test_budget_profiles_cut_whole_units_and_hash_ignores_time(self):
        count, base, limited, small = self.budget_fixture()
        self.assertIn("policy", limited.document)
        self.assertIn("memory", limited.document)
        self.assertGreater(len(base.document["turns"]), len(limited.document["turns"]))
        self.assertEqual((base.manifest["budget_profile"]["maximum"], base.manifest["budget_profile"]["max_turns"]), (8192, 16))
        for snap in (base, limited):
            self.assertLessEqual(snap.manifest["estimated_size"], snap.manifest["budget_profile"]["maximum"])
            self.assertEqual(snap.manifest["estimated_size"], len(encode(snap.document))+512)
            self.assertGreater(snap.manifest["blocks"]["conversation"]["trimmed"], 0)
            self.assertTrue(all(turn["entries"][0]["text"].endswith("历史"*120) and
                                turn["entries"][1]["text"]=="回复"*120 for turn in snap.document["turns"]))
        self.cognitive.clock = lambda: base.manifest["generated_at"] + 1_000
        self.assertEqual(self.snapshot().manifest["context_hash"], base.manifest["context_hash"])
        self.assertEqual(self.snapshot(profile=small).manifest["context_hash"], limited.manifest["context_hash"])
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM conversation_history").fetchone()[0], count)
        with self.assertRaisesRegex(Rejected, "context_budget_exceeded"):
            self.snapshot(profile=replace(small, maximum=10))

    def budget_fixture(self):
        self.approve("我喜欢咖啡")
        self.edit_persona(1)
        for index in range(18):
            complete(self.store, self.scope, self.key(), f"{index} " + "历史"*120, "回复"*120)
        count = self.store.db.execute("SELECT count(*) FROM conversation_history").fetchone()[0]
        base = self.snapshot()
        small = ContextBudgetProfile("m14-preview-tight", maximum=2200, max_turns=4,
                                     order=("memory", "persona", "relationship", "emotion", "conversation", "identity_profile"))
        limited = self.snapshot(profile=small)
        return count, base, limited, small

    def test_conversation_states_and_subject_admission(self):
        for terminal in ("cancelled", "failed", "unknown"):
            self.store.submit(terminal, "消息", scope=self.scope)
            session = "session-" + terminal
            self.store.record_context(session, self.snapshot().metadata, self.scope)
            self.store.claim(session)
            if terminal == "unknown":
                self.store.interrupted()
            else:
                self.store.settle(terminal, terminal, [])
        projected = self.snapshot().document["turns"]
        self.assertEqual([turn["state"] for turn in projected], ["cancelled","failed","unknown"])
        self.assertEqual(projected[-1]["entries"], [])
        self.assertFalse(any(entry["role"]=="assistant" for turn in projected for entry in turn["entries"]))
        bad_route = replace(self.recipient, provider="unapproved")
        with self.assertRaisesRegex(Rejected, "provider_recipient_unapproved"):
            self.cognitive.build(CognitiveContextRequest(self.scope, "咖啡", bad_route))

    def test_invalidation_preserves_scope_and_ordinary_versions(self):
        mem = self.approve("我喜欢咖啡")
        trust_mem = self.approve(JOINT, 2)
        trust = self.relationship(trust_mem, "trust", 0)
        share = self.approve(SHARING, 2)
        self.edit_persona(1)
        snap = self.snapshot()
        peer = self.snapshot(scope=self.peer_scope)
        self.relationship(share, "intimacy", 1)
        self.edit_persona(2)
        dispatch = self.cognitive.check(self.scope, snap.manifest, self.recipient, dispatch=True)
        self.assertEqual({i.reason for i in dispatch.issues}, {"persona_version_changed","relationship_version_changed"})
        self.assertTrue(dispatch.allows())
        self.assertFalse(dispatch.allows(dispatch=True))
        self.store.relationship.review(self.scope.character_id, self.key(), {
            "action":"correct", "expected_version":2, "subject_actor_id":self.owner, "scope_id":VISIBILITY,
            "dimension":"trust",
        })
        self.store.memory.review(self.scope.character_id, mem, self.key(), {
            "action":"correct", "expected_version":1, "content":"喜欢：红茶",
        })
        invalidation = self.cognitive.check(self.scope, snap.manifest, self.recipient)
        self.assertFalse(invalidation.allows())
        self.assertIn(("relationship_corrected", trust),
                      [(issue.reason, issue.source.get("candidate_id")) for issue in invalidation.issues])
        self.assertIn("memory_corrected", {issue.reason for issue in invalidation.issues})
        updated = self.snapshot("想喝红茶，别喝咖啡")
        self.assertEqual(updated.document["memory"][0]["content"], "喜欢：红茶")
        self.assertNotIn("我喜欢咖啡", str(updated.document))
        self.assertEqual(set(updated.document["social"]["relationship"]["state"]), {"intimacy"})
        self.assertTrue(self.cognitive.check(self.peer_scope, peer.manifest, self.recipient).allows())
        changed = self.cognitive.check(self.scope, updated.manifest, replace(self.recipient, port=12346))
        self.assertEqual(changed.issues[0].reason, "provider_recipient_changed")
        self.assertFalse(self.cognitive.check(self.other, updated.manifest, self.recipient).allows())
        self.store.conversations.set_state(self.scope, "archived", self.store.withdraw_queued)
        self.assertIn("conversation_lifecycle_changed",
                      {issue.reason for issue in self.cognitive.check(self.scope, updated.manifest).issues})
        archived = self.store.identity.set_state(self.scope.character_id, "archived", self.card["version"],
                                                 self.store.withdraw_queued)
        reasons = {issue.reason for issue in self.cognitive.check(self.scope, updated.manifest).issues}
        self.assertTrue({"character_archived", "permission_version_changed"} <= reasons)
        self.assertEqual(archived["state"], "archived")

    def test_stopping_character_emotion_withdraws_local_preview(self):
        memory = self.approve("我们一起完成了阅读计划")
        self.emotion(memory)
        former = self.snapshot()
        self.assertEqual(former.document["social"]["emotion"]["state"], "engaged")
        self.store.emotion.review(self.scope.character_id, self.key(), {"action":"stop","expected_version":1})
        checked = self.cognitive.check(self.scope, former.manifest)
        self.assertFalse(checked.allows())
        self.assertIn("emotion_stopped", {issue.reason for issue in checked.issues})
        self.assertNotIn("emotion", self.snapshot().document.get("social", {}))

    def test_expiration_refreshes_future_context_and_forget_blocks_cold_output(self):
        walk = self.approve("我们完成了散步", 2)
        self.emotion(walk)
        proposed = self.store.persona.evaluate(self.scope.character_id, walk, 1, 1, 1)["candidate_id"]
        self.store.persona.control(self.scope.character_id, self.key(), {
            "action":"accept", "expected_persona_version":1, "candidate_id":proposed, "expected_candidate_version":1,
        })
        snap = self.snapshot()
        deadline = snap.manifest["expires_at"]
        self.cognitive.clock = self.store.emotion.clock = lambda: deadline
        self.assertTrue(self.cognitive.check(self.scope, snap.manifest).allows())
        self.assertFalse(self.cognitive.check(self.scope, snap.manifest).allows(dispatch=True))
        self.assertNotIn("emotion", self.snapshot().document.get("social", {}))
        self.store.record_context("native-session", snap.metadata, self.scope)
        self.store.submit("late", "稍后回复", scope=self.scope)
        self.store.claim("native-session")
        self.store.bound("late", "native-input")
        self.store.turn("late", 1)
        self.store.interrupted()
        self.store.memory.review(self.scope.character_id, walk, self.key(), {"action":"forget", "expected_version":1})
        self.assertFalse(snapshot_live(self.store, self.scope, snap.metadata))
        self.assertIn("persona_evidence_invalidated",
                      {issue.reason for issue in self.cognitive.check(self.scope, snap.manifest).issues})
        core = Core(SimpleNamespace(adapter="dsh", provider_port=self.recipient.port), self.store)
        core.apply_evidence(self.store.reconciliation_targets()[0], 1, {
            "state":"known", "kind":"completed", "messages":[{"messageId":"native-answer","text":"过期资料"}],
        })
        self.assertEqual(self.store.get("late")["turn_state"], "failed")
        self.assertIsNone(self.store.get("late")["response"])

    def compose_live(self, request):
        from m0.tests.test_natural_recall import compose
        return compose(self.store, request)

    def live_route(self, directory, *, endpoint="https://api.deepseek.com/anthropic", model="deepseek-flash",
                   categories=MEMORY_CATEGORIES, calls=3):
        path = directory / "live-route.json"
        data = {
            "version": 2, "reply_schema": "natural_chat_v1", "role_schema": "semantic_roles_v1", "service": "DeepSeek 官方", "endpoint": endpoint,
            "provider": "deepseek-official", "model": model, "credential_ref": "AETHERIA_DIALOGUE_KEY",
            "data_categories": categories, "max_calls": calls, "max_output_tokens": 256,
            "enabled": False, "approved_scope": "",
        }
        path.write_text(json.dumps(data))
        data.update(enabled=True, approved_scope=read_route(directory).grant)
        path.write_text(json.dumps(data))
        with patch.dict("os.environ", {"AETHERIA_DIALOGUE_KEY": "synthetic-key"}):
            return read_route(directory)

    def test_live_social_references_require_a_separate_grant(self):
        memory = self.approve(JOINT, 2)
        self.relationship(memory, "trust", 0)
        self.emotion(self.approve("我们完成了散步"))
        preview = self.snapshot().manifest
        with TemporaryDirectory() as root:
            for categories in (MEMORY_CATEGORIES, COMBINED_CATEGORIES):
                route = self.live_route(Path(root), categories=categories)
                dst = ProviderRecipient.from_live(route)
                request = LiveMemoryContextRequest(self.other, "hello", dst, route.snapshot())
                live = self.compose_live(request).manifest
                self.assertTrue(self.cognitive.check(self.other, live, dst, dispatch=True).allows(dispatch=True))
                for name in ("relationship", "emotion"):
                    for refs in (preview["included_refs"][name], [{}], [{"candidate_id": "missing"}]):
                        self.assertTrue(refs)
                        altered = dict(live, included_refs={**live["included_refs"], name: refs})
                        self.assertFalse(self.cognitive.check(self.other, altered, dst).allows())
                    stale = dict(live, **{name + "_version": -1})
                    check = self.cognitive.check(self.other, stale, dst, dispatch=True)
                    self.assertTrue(check.allows())
                    self.assertFalse(check.allows(dispatch=True))

    def test_live_receipts_cover_all_typed_ancestors(self):
        from m0.tests.hybrid_recall_benchmark import RECIPIENT, ROUTE, seed, setup
        scope = setup(self.store)
        with self.store.db:
            parent = seed(self.store, scope, 250, "First")
            child = seed(self.store, scope, 251, "Second", parents=[(parent, 1, "context")])
        self.cognitive.assisted_binding = lambda *a, **kw: ("binding",)
        request = LiveMemoryContextRequest(scope, "hello", RECIPIENT, ROUTE)
        live = self.compose_live(request).manifest
        sources = [dict(memory_id=parent, version=1, recall_receipt=parent)]
        ref = dict(memory_id=child, version=1, recall_receipt=child, subject_actor_id=self.owner,
                   progress_sources=sources, type="summary", valid_until=None,
                   content_sha256=sha256(b"Second").hexdigest())
        live["included_refs"]["memory"] = [ref]
        check = lambda: self.cognitive.check(scope, live, RECIPIENT)
        self.assertTrue(check().allows(), check())
        with patch("aetheria_m0.typed_memory.detail", side_effect=AssertionError("body read before consent")):
            ref["progress_sources"] = []
            self.assertFalse(check().allows())
            ref["progress_sources"] = sources
            self.store.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (parent,))
            self.assertFalse(check().allows())
            self.store.db.execute("UPDATE assisted_recall SET enabled=1 WHERE memory_id=?", (parent,))
        self.assertTrue(check().allows())
        with patch.dict(ref, content_sha256="0" * 64):
            self.assertFalse(check().allows())
        self.store.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (child,))
        self.assertIn("memory_use_revoked", [i.reason for i in check().issues])

    def test_current_input_only_filters_sources_before_projection(self):
        self.approve("我喜欢咖啡")
        self.edit_persona(1)
        question = "只看本条，不要带上之前的内容。我喜欢喝什么？"
        with TemporaryDirectory() as temp:
            live = self.live_route(Path(temp), categories=COMBINED_CATEGORIES)
            self.store.submit("last", "旧消息", scope=self.scope, live=live)
            self.store.record_context("last-session", {"hash":"last"}, self.scope)
            self.store.claim("last-session")
            self.store.settle("last", "completed", [{"messageId":"old", "text":"旧回复"}])
            def build(text):
                return self.compose_live(LiveMemoryContextRequest(
                    self.scope, text, ProviderRecipient.from_live(live), live.snapshot()))
            normal = build("我喜欢喝什么？")
            self.assertTrue(normal.document["turns"])
            for snapshot in (build(question), self.snapshot(question), build("别调我的长期记忆。我喜欢喝什么？")):
                self.assertEqual(snapshot.document["turns"], [])
                self.assertFalse({"memory", "persona", "social"} & snapshot.document.keys())
                self.assertFalse(snapshot.document["identity"].get("description"))
                self.assertFalse({"memory", "persona", "conversation"} & snapshot.manifest["included_refs"].keys())
            self.assertEqual(normal.document, build("我喜欢喝什么？").document)

    def test_live_memory_composition_is_memory_only_minimal_and_recipient_bound(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            live = self.live_route(root)
            recipient = ProviderRecipient.from_live(live)
            # Loopback preview and live memory strictly reject each other's recipients.
            with self.assertRaisesRegex(Rejected, "provider_recipient_unapproved"):
                self.cognitive.build(CognitiveContextRequest(self.scope, "咖啡", recipient))
            with self.assertRaisesRegex(Rejected, "provider_recipient_unapproved"):
                self.compose_live(
                    LiveMemoryContextRequest(self.scope, "咖啡", self.recipient, live.snapshot()),
                )

            base_only = self.live_route(root, categories=BASE_CATEGORIES)
            with self.assertRaisesRegex(Rejected, "provider_recipient_unapproved"):
                self.compose_live(
                    LiveMemoryContextRequest(self.scope, "咖啡", ProviderRecipient.from_live(base_only), base_only.snapshot()),
                )
            live = self.live_route(root)
            recipient = ProviderRecipient.from_live(live)

            mem = self.approve("我的工作日是周一")
            self.stage("我喜欢牛奶")
            cand_rej, _ = self.stage("我喜欢豆浆")
            self.store.memory.review(self.scope.character_id, cand_rej, self.key(),
                                     {"action": "reject", "expected_version": 1})
            external = self.store.identity.confirm_external(self.scope.character_id, "同事")["subject_actor_id"]
            self.approve("我同事喜欢红茶", external=external)
            self.approve("我的工作日是周五", scope=self.peer_scope)
            joint = self.approve(JOINT, 2)
            self.relationship(joint, "trust", 0)
            self.edit_persona(1)
            self.emotion(self.approve("我们完成了散步"))

            # Assert Persona, Relationship, and Emotion stores are never touched during build or check.
            with (
                patch.object(self.store.persona, "projection", side_effect=AssertionError("persona touched")),
                patch.object(self.store.persona, "current", side_effect=AssertionError("persona touched")),
                patch.object(self.store.relationship, "project", side_effect=AssertionError("relationship touched")),
                patch.object(self.store.emotion, "project", side_effect=AssertionError("emotion touched")),
            ):
                snap = self.compose_live(
                    LiveMemoryContextRequest(self.other, "请问我的工作日是星期几？", recipient, live.snapshot()),
                )
                self.assertTrue(self.cognitive.check(self.other, snap.manifest, recipient, dispatch=True).allows(dispatch=True))

            doc, manifest = snap.document, snap.manifest
            self.assertEqual(set(doc), {"version", "identity", "memory", "turns", "local_date"})
            self.assertEqual(set(doc["identity"]), {"display_name", "description", "language"})
            self.assertEqual(doc["memory"], [{"type": "fact", "content": "工作日：周一"}])
            self.assertEqual(doc["turns"], [])
            self.assertNotIn(mem, json.dumps(doc))
            self.assertNotIn(self.owner, json.dumps(doc))
            self.assertEqual(manifest["composition_strategy"], LIVE_MEMORY_STRATEGY)
            self.assertEqual(manifest["route_grant"], live.grant)
            self.assertEqual(manifest["memory_versions"], [{"memory_id": mem, "version": 1}])
            self.assertEqual(manifest["outbound_mapping"]["memory"], [{
                "outbound_path": "memory[0]", "memory_id": mem, "version": 1,
                "content_sha256": sha256("工作日：周一".encode("utf-8")).hexdigest(),
            }])
            self.assertNotIn("工作日：周一", json.dumps(manifest, ensure_ascii=False))
            self.assertFalse({"persona_version", "relationship_version", "emotion_version"} & manifest.keys())

            # Correcting Relationship or editing Persona never invalidates live_memory!
            self.edit_persona(2)
            self.store.relationship.review(self.scope.character_id, self.key(), {
                "action": "correct", "expected_version": 1, "subject_actor_id": self.owner,
                "scope_id": VISIBILITY, "dimension": "trust",
            })
            self.assertTrue(self.cognitive.check(self.other, manifest, recipient, dispatch=True).allows(dispatch=True))

            # Same provider/model with a different endpoint or grant must be rejected as recipient changed.
            other_ep = self.live_route(root, endpoint="https://gateway.example.org/anthropic")
            other_recipient = ProviderRecipient.from_live(other_ep)
            self.assertEqual((other_recipient.provider, other_recipient.model), (recipient.provider, recipient.model))
            changed = self.cognitive.check(self.other, manifest, other_recipient)
            self.assertFalse(changed.allows())
            self.assertEqual(changed.issues[0].reason, "provider_recipient_changed")

            # No reliable query and no matching approved item omit the memory key cleanly.
            no_query = self.compose_live(
                LiveMemoryContextRequest(self.other, "今天，什么？", recipient, live.snapshot()),
            )
            self.assertNotIn("memory", no_query.document)
            self.assertEqual(no_query.manifest["excluded_reasons"]["memory"], {"no_relevant_approved_item": 1})
            no_hit = self.compose_live(
                LiveMemoryContextRequest(self.other, "牛奶 豆浆 矿物", recipient, live.snapshot()),
            )
            self.assertNotIn("memory", no_hit.document)
            self.assertEqual(no_hit.manifest["excluded_reasons"]["memory"], {"no_relevant_approved_item": 1})

    def test_eight_persona_fields_whole_unit_trimming_and_independent_categories(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            route = self.live_route(root, categories=PERSONA_CATEGORIES)
            recipient = ProviderRecipient.from_live(route)
            request = LiveMemoryContextRequest(self.other, "我的工作日", recipient, route.snapshot())
            with patch.object(self.store.memory_projection, "relevant", side_effect=AssertionError("memory queried")):
                empty = self.compose_live(request)
                self.assertNotIn("persona", empty.document)
                self.assertEqual(empty.manifest["excluded_reasons"]["persona"], {"no_eligible_field": 1})
                for version, field in enumerate(LIVE_FIELDS, 1):
                    self.store.persona.control(self.scope.character_id, self.key(), dict(action="edit",
                        expected_persona_version=version, field_id=field, value=dict(value="甲" * 8, scene="讨论时")))
                for action, controls in (("lock", dict(field_id="values", locked=True)), ("pause", dict(paused=True))):
                    self.store.persona.control(self.scope.character_id, self.key(), dict(action=action,
                        expected_persona_version=9, **controls))
                full = self.compose_live(request)
                self.assertEqual([p["field"] for p in full.document["persona"]], list(LIVE_FIELDS))
                self.assertEqual(full.manifest["persona_version"], 9)
                self.assertTrue(self.cognitive.check(self.other, full.manifest, recipient, dispatch=True).allows(dispatch=True))
                self.assertNotIn("persona", self.compose_live(replace(request, scope=self.peer_scope)).document)
                tight = self.compose_live(replace(request, budget=LiveMemoryBudgetProfile(maximum=900)))
                kept = tight.document["persona"]
                self.assertTrue(0 < len(kept) < 8)
                self.assertTrue(all(p in full.document["persona"] for p in kept))
                self.assertEqual(set(tight.manifest["trimmed_persona_fields"]), set(LIVE_FIELDS) - {p["field"] for p in kept})
                self.assertLessEqual(tight.manifest["estimated_size"], 900)
            both = self.live_route(root, categories=COMBINED_CATEGORIES)
            combined = replace(request, route=both.snapshot(), recipient=ProviderRecipient.from_live(both))
            self.approve("我的工作日是周一")
            doc = self.compose_live(combined)
            self.assertEqual(doc.document["memory"], [dict(type="fact", content="工作日：周一")])
            self.assertEqual(doc.document["persona"], full.document["persona"])
            self.assertEqual(tuple(doc.manifest["budget_profile"]["order"]),
                             ("identity_profile", "persona", "memory", "conversation"))
            ref, = doc.manifest["included_refs"]["memory"]
            ref["subject_actor_id"] = self.card["actor_id"]
            self.assertFalse(self.cognitive.check(self.other, doc.manifest, combined.recipient).allows())

    def test_private_exchange_never_supplies_reply_text(self):
        with TemporaryDirectory() as temp:
            live = self.live_route(Path(temp))
            request = LiveMemoryContextRequest(self.other, "你上一句说什么？",
                                               ProviderRecipient.from_live(live), live.snapshot())
            for op, q in (("visible", "一般交流"), ("private", "只聊一次。不要带出去。")):
                self.store.record_context(op, {"hash": op}, self.other)
                self.store.submit(op, q, scope=self.other, live=live)
                self.store.claim(op)
                self.store.bound(op, "m-" + op)
                self.store.turn(op, 1)
                self.store.settle(op, "completed", [{"messageId": "a-" + op, "text": op}])
                turns = self.compose_live(request).document["turns"]
                self.assertEqual(len(turns), 1)
                self.assertNotIn("private", str(turns))

    def test_live_memory_history_scoping_reply_invalidation_and_whole_unit_budget(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            old_live = self.live_route(root, calls=2)
            live = self.live_route(root, calls=16)
            recipient = ProviderRecipient.from_live(live)

            mem = self.approve("我的工作日是周一")
            self.approve("我喜欢咖啡")

            # 1) Turn under an older grant must not enter new grant history.
            self.store.record_context("s-old", {"hash": "old"}, self.other)
            self.store.submit("old-grant-turn", "旧授权提问", scope=self.other, live=old_live)
            self.store.claim("s-old")
            self.store.bound("old-grant-turn", "m-old")
            self.store.turn("old-grant-turn", 1)
            self.store.settle("old-grant-turn", "completed", [{"messageId": "a-old", "text": "旧授权回答"}])

            # 2) Non-completed turn under same grant must not enter history.
            self.store.record_context("s-cancel", {"hash": "cancel"}, self.other)
            self.store.submit("cancelled-turn", "取消提问", scope=self.other, live=live)
            self.store.claim("s-cancel")
            self.store.bound("cancelled-turn", "m-cancel")
            self.store.turn("cancelled-turn", 1)
            self.store.settle("cancelled-turn", "cancelled", [])

            # 3) Completed turn under same grant that depended on Memory v1.
            s1 = self.compose_live(
                LiveMemoryContextRequest(self.other, "请问我的工作日是星期几？", recipient, live.snapshot()),
            )
            self.store.record_context("s-v1", s1.metadata, self.other)
            self.store.submit("v1-turn", "请问我的工作日是星期几？", scope=self.other, live=live)
            self.store.claim("s-v1")
            self.store.bound("v1-turn", "m-v1")
            self.store.turn("v1-turn", 1)
            self.store.settle("v1-turn", "completed", [{"messageId": "a-v1", "text": "你的工作日是周一。"}])

            # Before correction, v1-turn's assistant reply is included; turn_memory reports current v1.
            before = self.compose_live(
                LiveMemoryContextRequest(self.other, "继续聊聊咖啡", recipient, live.snapshot()),
            )
            self.assertEqual(before.document["turns"], [{"entries": [
                {"role": "user", "text": "请问我的工作日是星期几？"},
                {"role": "assistant", "text": "你的工作日是周一。"},
            ]}])
            self.assertEqual(self.cognitive.turn_memory(self.other, "v1-turn", recipient)["turn_mode"], "live_memory")
            self.assertEqual(self.cognitive.turn_memory(self.other, "v1-turn", recipient)["items"][0]["status"], "current")

            # Correct v1 -> v2: in-flight snapshot `before` (which included v1-turn's assistant reply!) is invalidated,
            # old v1-turn basis reports "updated", and new builds strip v1-turn's stale assistant reply from turns!
            self.store.memory.review(self.other.character_id, mem, self.key(), {
                "action": "correct", "expected_version": 1, "content": "工作日：周二",
            })
            self.assertIn("conversation_reply_invalidated",
                          {i.reason for i in self.cognitive.check(self.other, before.manifest, recipient).issues})
            self.assertEqual(self.cognitive.turn_memory(self.other, "v1-turn", recipient)["items"],
                             [{"memory_id": mem, "version": 1, "status": "updated"}])

            # Also check corrected source turn in self.scope is excluded from conversation history.
            self.store.record_context("s-ok", {"hash": "ok"}, self.scope)
            self.store.submit("same-conv-ok", "普通问候", scope=self.scope, live=live)
            self.store.claim("s-ok")
            self.store.bound("same-conv-ok", "m-ok")
            self.store.turn("same-conv-ok", 1)
            self.store.settle("same-conv-ok", "completed", [{"messageId": "a-ok", "text": "你好"}])
            in_source_conv = self.compose_live(
                LiveMemoryContextRequest(self.scope, "我的工作日是星期几？", recipient, live.snapshot()),
            )
            self.assertNotIn("我的工作日是周一", json.dumps(in_source_conv.document, ensure_ascii=False))
            self.assertEqual(in_source_conv.document["memory"], [{"type": "fact", "content": "工作日：周二"}])

            after = self.compose_live(
                LiveMemoryContextRequest(self.other, "现在我的工作日是星期几？还有咖啡呢？", recipient, live.snapshot()),
            )
            self.assertNotIn("你的工作日是周一", json.dumps(after.document, ensure_ascii=False))
            self.assertEqual(after.document["turns"], [{"entries": [{"role": "user", "text": "请问我的工作日是星期几？"}]}])
            self.assertEqual(after.manifest["excluded_reasons"]["conversation"]["assistant_reply_invalidated"], 1)
            self.assertEqual(after.manifest["excluded_reasons"]["conversation"]["grant_mismatch"], 1)
            self.assertEqual(after.manifest["excluded_reasons"]["conversation"]["non_completed"], 1)

            # Tight budget trims conversation first, then whole memory items without slicing content.
            for idx in range(4):
                self.store.record_context(f"s-long-{idx}", {"hash": f"long-{idx}"}, self.other)
                self.store.submit(f"long-{idx}", f"问题{idx} " + "甲" * 90, scope=self.other, live=live)
                self.store.claim(f"s-long-{idx}")
                self.store.bound(f"long-{idx}", f"m-long-{idx}")
                self.store.turn(f"long-{idx}", 1)
                self.store.settle(f"long-{idx}", "completed", [{"messageId": f"a-long-{idx}", "text": "答" * 90}])
            tight = LiveMemoryBudgetProfile("a9-live-memory-tight", maximum=880, max_turns=4)
            trimmed = self.compose_live(
                LiveMemoryContextRequest(self.other, "我的工作日，喜欢喝什么？", recipient, live.snapshot(), tight),
            )
            self.assertLessEqual(trimmed.manifest["estimated_size"], 880)
            self.assertEqual(len(trimmed.document["memory"]), 2)
            self.assertEqual(trimmed.document["turns"], [])
            self.assertGreater(trimmed.manifest["blocks"]["conversation"]["excluded_reasons"]["byte_budget"], 0)

            ultra_tight = LiveMemoryBudgetProfile("a9-live-memory-one-item", maximum=767, max_turns=2)
            one_mem = self.compose_live(
                LiveMemoryContextRequest(self.other, "我的工作日，喜欢喝什么？", recipient, live.snapshot(), ultra_tight),
            )
            self.assertEqual(len(one_mem.document["memory"]), 1)
            self.assertIn(one_mem.document["memory"][0]["content"], ("工作日：周二", "喜欢：咖啡"))
            self.assertEqual(one_mem.manifest["excluded_reasons"]["memory"], {"byte_budget": 1})
            with self.assertRaisesRegex(Rejected, "context_budget_exceeded"):
                self.compose_live(
                    LiveMemoryContextRequest(self.other, "工作日", recipient, live.snapshot(),
                                             replace(ultra_tight, maximum=64)),
                )

            # Recipient change preserves turn_mode="live_memory" while withdrawing content/sources.
            other_recipient = ProviderRecipient.from_live(self.live_route(root, model="other-model"))
            revoked_view = self.cognitive.turn_memory(self.other, "v1-turn", other_recipient)
            self.assertEqual(revoked_view["turn_mode"], "live_memory")
            self.assertEqual(revoked_view["items"], [{"memory_id": mem, "version": 1, "status": "unavailable"}])


if __name__ == "__main__":
    unittest.main()
