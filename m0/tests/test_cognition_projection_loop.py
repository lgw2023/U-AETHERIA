"""Local projection and simulated boundaries. No transport or real observations."""
import asyncio
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.cognitive import LiveMemoryContextRequest
from aetheria_m0.identity import Rejected, new_id
from aetheria_m0.live import MEMORY_CATEGORIES
from aetheria_m0.schema_v2 import Decision
from aetheria_m0.social_signals import TEST_WINDOWS
from m0.tests import test_proactive_generation as generation
from m0.tests import test_social_companion as social
from m0.tests import test_local_discovery as discovery
from m0.tests.live_integration import configure
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import scopes_card


FLAGS = dict(AETHERIA_EMOTION_PROJECTION="1", AETHERIA_PROACTIVE_HINTS="1")


class ProjectionTests(unittest.TestCase):
    boot = generation.GenerationTests.boot
    configure = generation.GenerationTests.configure
    authorize = generation.GenerationTests.authorize
    apply = social.DailyTests.apply
    evaluate = social.DailyTests.evaluate

    def setUp(self):
        generation.GenerationTests.setUp(self)
        self.enterContext(patch.dict(os.environ, FLAGS))
        configure(self.root, SimpleNamespace(server_port=8111), categories=MEMORY_CATEGORIES)
        self.boot()
        self.db = self.store.db
        self.binding = dict(owner_id=self.scope.owner_id, character_id=self.scope.character_id)
        self.source = scopes_card(self.store, self.scope.character_id)

    def context(self, text="接着说吧", decision=None):
        req = LiveMemoryContextRequest(self.scope, text, self.core.effective_recipient, self.core.live.snapshot())
        return self.store.cognitive.build_live_memory(req, schema_query=decision or Decision())

    def emotion(self, enable=True):
        mid = social.approved(self.store, self.source, ["我们一起完成了阅读计划"])
        candidate = self.evaluate("emotion", mid)["candidate_id"]
        self.apply("emotion", "accept", 0, candidate_id=candidate)
        if enable:
            self.apply("emotion", "use", 0, enabled=True)
        return mid

    def test_local_only_and_independent_expression_permission(self):
        self.emotion(enable=False)
        self.assertIsNone(self.context().local_style)
        self.apply("relationship", "use", 0, enabled=True)
        self.assertIsNone(self.context().local_style)
        self.apply("emotion", "use", 0, enabled=True)
        with patch.dict(os.environ, AETHERIA_EMOTION_PROJECTION="0"):
            off = self.context()
            self.assertIsNone(off.local_style)
        with patch.object(self.store.cognitive, "clock", return_value=off.manifest["generated_at"]):
            on = self.context()
        self.assertEqual(on.document, off.document)
        self.assertEqual(on.metadata, off.metadata)
        self.assertEqual(on.local_style.value, {"CURRENT_EMOTION_STYLE": dict(
            state="engaged", intensity="moderate", reason_tag="reviewed_shared_activity")})
        self.assertIsNone(self.context("这次别用记忆。").local_style)
        _, other = new_conversation(self.store)
        self.assertIsNone(self.store.cognitive.local_emotion_style(other))
        self.apply("emotion", "use", 1, enabled=False)
        self.assertIsNone(self.context().local_style)

    def test_authorized_style_is_a_whole_budgeted_non_evidence_block(self):
        from aetheria_m0.cognitive import LiveMemoryBudgetProfile, ProviderRecipient
        from aetheria_m0.evidence_verifier import evidence
        from aetheria_m0.live import read_route
        from aetheria_m0.schema_pipeline import freeze
        from m0.tests.style_integration import style_route
        self.emotion()
        style_route(self.root, SimpleNamespace(server_port=8111))
        route = read_route(self.root)
        recipient = ProviderRecipient.from_live(route)

        def build(maximum=8192, text="hello"):
            req = LiveMemoryContextRequest(self.scope, text, recipient, route.snapshot(),
                                           LiveMemoryBudgetProfile(maximum=maximum))
            return self.store.cognitive.build_live_memory(req, schema_query=Decision())

        with patch.dict(os.environ, AETHERIA_EMOTION_PROJECTION="0"):
            off = build()
        on = build()
        self.assertEqual(on.document["CURRENT_EMOTION_STYLE"], dict(state="engaged", intensity="moderate"))
        self.assertGreater(on.manifest["estimated_size"], off.manifest["estimated_size"])
        self.assertNotEqual(on.metadata["hash"], off.metadata["hash"])
        trimmed = build(off.manifest["estimated_size"])
        with patch.dict(os.environ, AETHERIA_EMOTION_PROJECTION="0"):
            self.assertEqual(trimmed.metadata["hash"], build(off.manifest["estimated_size"]).metadata["hash"])
        self.assertEqual(trimmed.document, off.document)
        self.assertNotIn("emotion", trimmed.manifest["included_refs"])
        self.assertNotIn("CURRENT_EMOTION_STYLE", build(text="这次别用记忆。").document)
        archive = freeze(on.document, None, v2=True, reply_schema="grounded_reply_v3")
        sources = evidence("hello", archive)
        archive.pop("CURRENT_EMOTION_STYLE")
        self.assertEqual(evidence("hello", archive), sources)
        check = lambda: self.store.cognitive.check(self.scope, on.manifest, recipient)
        self.assertTrue(check().allows())
        self.apply("emotion", "use", 1, enabled=False)
        self.apply("emotion", "use", 2, enabled=True)
        self.assertFalse(check().allows())

    def test_archiving_source_retires_both_projections(self):
        self.emotion()
        self.seed()
        token = self.preview()
        self.assertIsNotNone(token)
        self.store.conversations.set_state(self.source, "archived", self.store.withdraw_queued)
        self.assertIsNone(self.context().local_style)
        self.assertIsNone(self.preview(token))
        self.assertIsNone(self.preview())

    def test_source_lifetime_and_read_only_expiry(self):
        mid = self.emotion()
        now = self.policy.clock()
        with self.db:
            self.db.execute("UPDATE memory_versions SET valid_until=? WHERE memory_id=?", (now+500, mid))
        self.store.emotion.clock = lambda: now
        self.db.execute("PRAGMA query_only=ON")
        self.addCleanup(self.db.execute, "PRAGMA query_only=OFF")
        self.assertEqual(self.context().local_style.reference["valid_until"], now+500)
        now += 500
        self.assertIsNone(self.context().local_style)

    def test_fade_policy_and_stop(self):
        mid = social.approved(self.store, self.source, ["我们完成了散步"])
        service = self.store.emotion
        service.policies.update(TEST_WINDOWS)
        key, permission = service.access(self.scope.character_id)
        cid = service.evaluate(key[1], key[2], mid, 1, permission, 0, "window_fade", 60000)["candidate_id"]
        service.review(key[1], new_id(), dict(action="accept", expected_version=0, candidate_id=cid))
        self.apply("emotion", "use", 0, enabled=True)
        first = self.context().local_style
        self.assertEqual(first.value["CURRENT_EMOTION_STYLE"]["state"], "settled")
        service.clock = lambda: first.reference["valid_until"]-100
        self.assertEqual(self.context().local_style.value["CURRENT_EMOTION_STYLE"]["intensity"], "low")
        self.apply("emotion", "stop", 1)
        self.assertIsNone(self.context().local_style)

    def recall(self, mid, allow=True, version=1):
        service = self.core.assisted
        args = dict(memory_id=mid, memory_version=version)
        review = service.recall(self.scope, "assisted_recall_review", args)
        service.recall(self.scope, "assisted_recall_set", dict(args, review=review["review"], allow=allow))

    def seed(self, *, recall=True, follow=True):
        mid = social.approved(self.store, self.source, ["我喜欢红茶。"])
        # Synthetic provenance only. Both permissions below use the real review ledgers.
        with self.db:
            self.db.execute("INSERT INTO assisted_versions VALUES (?,?,?,1)", (*self.scope[:2], mid))
        self.configure(self.base)
        if recall:
            self.recall(mid)
        if follow:
            self.configure(dict(followup_memory=mid, followup_version=1))
        self.present()
        return mid

    def present(self):
        self.policy.delivery("proactive_presence", self.scope, dict(surface_id="surface", available=True))

    def preview(self, expected=None):
        return self.driver.fixture_payload(self.scope, expected=expected)

    def test_independent_flags_and_deadlines(self):
        self.emotion()
        mid = self.seed()
        hint = self.driver.fixture_followup(self.scope)
        combined = self.preview()
        self.assertEqual(hint.hint_binding, combined.hint_binding)
        self.assertLess(combined.style_until, combined.hint_until)
        for hints in (None, "0", "1"):
            for style in (None, "0", "1"):
                with patch.dict(os.environ):
                    for key, value in zip(FLAGS, (style, hints)):
                        if value is None:
                            os.environ.pop(key, None)
                        else:
                            os.environ[key] = value
                    self.assertEqual(self.preview(), None if hints != "1" else combined if style == "1" else hint)
                    self.assertEqual(self.driver.fixture_followup(self.scope), hint if hints == "1" else None)
        until = self.policy.clock() + 500
        with self.db:
            self.db.execute("UPDATE memory_versions SET valid_until=? WHERE memory_id=?", (until, mid))
        self.assertIsNone(self.preview(combined))
        token = self.preview()
        self.assertEqual(token.hint_until, until)
        self.assertLess(token.hint_until, token.style_until)
        self.policy.clock = lambda: until
        self.assertIsNone(self.preview())
        self.assertIsNotNone(self.context().local_style)

    def test_recall_with_no_slot_and_no_followup(self):
        mid = self.seed(follow=False)
        decision = Decision(lookup="object", recall=("红茶",))
        hit = self.context("红茶", decision)
        self.assertEqual(hit.manifest["memory_versions"], [dict(memory_id=mid, version=1)])
        self.assertIsNone(self.preview())
        self.recall(mid, False)
        self.assertFalse(self.context("红茶", decision).manifest["memory_versions"])
        self.assertFalse(self.store.cognitive.check(self.scope, hit.manifest, self.core.effective_recipient).allows())

    def test_read_only_and_no_persona_or_candidate_writes(self):
        self.emotion()
        mid = self.seed(recall=False)
        self.assertIsNone(self.preview())
        self.recall(mid)
        before = self.db.total_changes
        self.db.execute("PRAGMA query_only=ON")
        self.addCleanup(self.db.execute, "PRAGMA query_only=OFF")
        token = self.preview()
        self.assertIsNotNone(token)
        self.assertEqual(self.preview(token), token)
        payload = json.loads(token.payload)
        self.assertEqual(set(payload), {"recent_topic_hints", "current_emotion_tone"})
        self.assertEqual(payload["current_emotion_tone"], self.context().local_style.value["CURRENT_EMOTION_STYLE"])
        self.assertEqual(len(payload["recent_topic_hints"]), 1)
        for marker in ("红茶", "阅读计划", mid, self.scope.owner_id):
            self.assertNotIn(marker, json.dumps(payload, ensure_ascii=False))
        with patch.dict(os.environ, AETHERIA_PROACTIVE_HINTS="0"):
            self.assertIsNone(self.preview())
        self.assertEqual(before, self.db.total_changes)

    def test_recipient_revocation_regrant_and_reboot(self):
        mid = self.seed()
        token = self.preview()
        self.assertIsNotNone(token)
        with patch.dict(os.environ, AETHERIA_TRIAL_KEY="another-synthetic-selection"):
            self.assertIsNone(self.preview(token))
        self.recall(mid, False)
        self.assertIsNone(self.preview())
        self.recall(mid)
        self.assertIsNone(self.preview(token))
        current = self.preview()
        self.assertIsNotNone(current)
        self.boot()
        self.present()
        self.assertIsNone(self.preview(current))
        self.assertIsNotNone(self.preview())

    def test_correction_and_forget(self):
        mid = self.seed()
        token = self.preview()
        self.assertIsNotNone(token)
        mem = self.store.memory
        mem.review(self.scope.character_id, mid, new_id(), dict(action="correct", expected_version=1,
                                                               content="喜欢：绿茶"))
        self.assertIsNone(self.preview(token))
        self.recall(mid, version=2)
        self.assertIsNone(self.preview())
        self.configure(dict(followup_memory=mid, followup_version=2))
        self.assertIsNotNone(self.preview())
        self.assertIsNone(self.preview(token))
        mem.review(self.scope.character_id, mid, new_id(), dict(action="forget", expected_version=2))
        self.assertIsNone(self.preview())

    def test_non_fixture_route_and_consumed_invitation_are_excluded(self):
        self.seed()
        token = self.preview()
        self.assertIsNotNone(token)
        with patch.dict(self.core.live.public, mode="live"), patch.object(
                self.core.assisted, "binding", side_effect=AssertionError("real route")):
            self.assertIsNone(self.preview())
        with self.db:
            now = self.policy.clock()
            self.policy.schedule(self.policy.presence, self.policy.settings(self.scope), now, now, None)
        self.assertEqual(self.policy.open_event()["reason"], "memory_followup")
        self.assertIsNone(self.preview(token))
        self.assertIsNone(self.preview())

    def test_switching_to_model_never_transfers_local_fields(self):
        self.emotion()
        self.seed()
        self.assertIsNotNone(self.preview())
        self.configure(self.authorize())
        self.assertIsNone(self.preview())
        settings = self.policy.settings(self.scope)
        text, fingerprint, refs, _ = self.driver.snapshot(self.scope, settings)
        self.assertEqual(set(json.loads(text)), {"display_name", "language", "trigger"})
        with patch.dict(os.environ, {k:"0" for k in FLAGS}):
            self.assertEqual(self.driver.snapshot(self.scope, settings)[:3], (text, fingerprint, refs))
        self.configure(self.base)
        self.present()
        self.assertIsNone(self.preview())

    def test_quiet_gate_and_presence_before_send(self):
        self.seed()
        token = self.preview()
        self.assertIsNotNone(token)
        self.assertIsNone(self.driver.fixture_followup(self.source))
        with patch.object(self.policy, "busy", return_value=True):
            self.assertIsNone(self.preview(token))
        with patch.object(self.policy, "monotonic", return_value=self.policy.presence.lease_until):
            self.assertIsNone(self.preview(token))
        self.configure(dict(pause_minutes=60))
        self.assertIsNone(self.preview())
        self.configure(dict(pause_minutes=0))
        self.present()
        self.assertIsNone(self.preview(token))
        self.assertIsNotNone(self.preview())
        self.configure(dict(self.base, quiet_start=60, quiet_end=120))
        self.present()
        with patch.object(self.policy, "calendar", return_value=SimpleNamespace(hour=1, minute=10)):
            self.assertIsNone(self.preview())

    def test_expired_followup_never_consumed(self):
        self.seed()
        token = self.preview()
        self.assertIsNotNone(token)
        self.policy.clock = lambda: token.valid_until
        before = self.db.total_changes
        self.assertIsNone(self.preview())
        self.assertEqual(before, self.db.total_changes)
        self.assertIsNone(self.db.execute("SELECT offered_event_id FROM proactive_followups").fetchone()[0])

    def test_daily_ttl_and_use_revision_before_display(self):
        self.emotion()
        self.seed()
        token = self.preview()
        self.assertEqual(token.valid_until, self.context().local_style.reference["valid_until"])
        self.apply("emotion", "use", 1, enabled=False)
        self.apply("emotion", "use", 2, enabled=True)
        self.assertIsNone(self.preview(token))
        current = self.preview()
        self.assertEqual(current.payload, token.payload)
        self.store.emotion.clock = lambda: token.valid_until
        self.db.execute("PRAGMA query_only=ON")
        self.addCleanup(self.db.execute, "PRAGMA query_only=OFF")
        self.assertIsNone(self.context().local_style)
        self.assertIsNone(self.preview(current))
        self.assertIsNotNone(self.preview())

    def test_held_result_is_discarded_after_forget(self):
        mid = self.emotion()
        self.seed()
        token = self.preview()
        self.assertIsNotNone(token)
        self.store.memory.review(self.scope.character_id, mid, new_id(), dict(action="forget", expected_version=1))
        self.assertIsNone(self.context().local_style)
        self.assertIsNone(self.preview(token))
        self.assertNotIn("current_emotion_tone", json.loads(self.preview().payload))

    def test_simulated_inflight_revocation(self):
        mid = self.seed()
        token = self.preview()
        self.assertIsNotNone(token)
        sent, displayed = [], []

        async def simulate():
            started = asyncio.Event()
            cancelled = asyncio.Event()

            async def produce(_):
                if self.preview(token):
                    sent.append(token.payload)
                    started.set()
                    try:
                        await asyncio.Event().wait()
                    except asyncio.CancelledError:
                        cancelled.set()
                        raise
                    displayed.append("unexpected")

            def check(_):
                if not self.preview(token):
                    raise Rejected("invalidated")

            # Exercise the existing 0.4 s supervisor with synthetic I/O.
            with patch.object(self.driver, "run", produce), patch.object(self.driver, "validate", check):
                supervisor = asyncio.create_task(self.driver.supervise("fixture"))
                await asyncio.wait_for(started.wait(), 1)
                self.recall(mid, False)
                await asyncio.wait_for(supervisor, 2)
                self.assertTrue(cancelled.is_set())

        asyncio.run(simulate())
        self.assertEqual((len(sent), displayed), (1, []))
        self.assertFalse(self.db.execute("SELECT * FROM proactive_attempts").fetchall())


class EventTests(unittest.IsolatedAsyncioTestCase):
    # Existing discovery fixture mocks the inference transport and records
    # owner review, provenance and per-version assisted recall in SQLite.
    setUp = discovery.LocalDiscoveryTests.setUp
    new_core = discovery.LocalDiscoveryTests.new_core
    cmd = discovery.LocalDiscoveryTests.cmd
    grant = discovery.LocalDiscoveryTests.grant
    advance = discovery.LocalDiscoveryTests.advance
    progress = discovery.LocalDiscoveryTests.progress
    infer = discovery.LocalDiscoveryTests.infer
    recall = discovery.LocalDiscoveryTests.recall
    presence = discovery.LocalDiscoveryTests.presence

    async def test_new_event_closes_the_previously_selected_hint(self):
        self.enterContext(patch.dict(os.environ, FLAGS))
        for module in ("memory", "memory_retrieval"):
            self.enterContext(patch("aetheria_m0." + module + ".now_ms", side_effect=lambda: self.now))
        self.grant()
        policy = self.core.proactive
        policy.clock = lambda: self.now

        async def review(text):
            cid = await self.progress(text)
            return self.store.memory.review(self.scope.character_id, cid, new_id(),
                                            dict(action="accept", expected_version=1))["memory_id"]

        def change(**kw):
            status = policy.status(self.scope)
            policy.configure(self.scope, dict(request_key=new_id(), expected_version=status["settings"]["version"],
                                              change=dict(**kw, stamp=status["stamp"])))

        mid = await review("我写完了两章，还剩一章。")
        self.recall(mid, 1, True)
        change(enabled=True, frequency="hourly", quiet_start=None, quiet_end=None)
        change(followup_memory=mid, followup_version=1)
        self.presence(self.core)
        preview = self.core.generation_driver.fixture_followup
        first = preview(self.scope)
        self.assertIsNotNone(first)
        self.assertNotIn("章", first.payload.decode())
        await review("最后一章也写完了。")
        self.presence(self.core)
        self.assertIsNone(preview(self.scope, expected=first))
        self.assertIsNone(preview(self.scope))
