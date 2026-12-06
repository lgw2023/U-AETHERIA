"""Completed Store turns, API inference admission and per-version live chat context."""
import asyncio
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0 import full_message_claim, memory_api
from aetheria_m0.cognition import classify
from aetheria_m0.continuous_memory import INTERVAL
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import Rejected, new_id, now_ms
from aetheria_m0.live import MEMORY_CATEGORIES
from aetheria_m0.store import Store
from aetheria_m0.wire import FRAME
from m0.tests.live_integration import configure
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import scopes_card, source


class LocalDiscoveryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        cfg = configure(self.root, SimpleNamespace(server_port=8111), categories=MEMORY_CATEGORIES)
        self.enterContext(patch.dict(os.environ, {cfg["credential_ref"]: "local-test-only"}))
        self.path = self.root / "core.sqlite"
        self.store = self.enterContext(closing(Store(self.path)))
        self.now = now_ms() + 10_000
        self.core = self.new_core(self.store)
        self.driver = self.core.continuous
        _, self.scope = new_conversation(self.store)
        self.other = scopes_card(self.store, self.scope.character_id)
        self.binding = dict(purpose=full_message_claim.PURPOSE, provider="dashscope", model="fixture",
                            messages_url="https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
                            credential_ref=cfg["credential_ref"], max_tokens=512)
        self.enterContext(patch.object(memory_api, "binding", side_effect=lambda state: self.binding.copy()))
        self.sent = []
        self.output = '{"kind":"no_candidate"}'
        self.after_send = None
        self.enterContext(patch.object(memory_api, "infer", side_effect=self.infer))
        self.presence(self.core)
        self.cmd("mode", mode="local", revision=self.cmd("status")["revision"])

    def new_core(self, store):
        core = Core(SimpleNamespace(adapter="live", state=self.root, persona_context=False, social_context=False), store)
        core.runtime_state = "ready"
        core.continuous.clock = store.cognition_clock = lambda: self.now
        return core

    async def infer(self, binding, instruction, text, before_send):
        self.assertEqual(binding["purpose"], full_message_claim.PURPOSE)
        self.assertEqual(binding["model"], self.binding["model"])
        self.assertEqual(instruction, full_message_claim.INSTRUCTION)
        before_send()
        self.sent.append(text)
        if self.after_send:
            await self.after_send()
        return self.output

    def presence(self, core):
        core.proactive.delivery("proactive_presence", self.scope,
                                {"surface_id": "local-test", "available": True, "cognition_idle": True})

    def cmd(self, name, **fields):
        return self.driver.command(self.scope, "cognition_" + name,
                                   {**self.scope._asdict(), **fields}, valid_id)

    def grant(self, prefix="api_", maximum=3):
        plan = self.cmd(prefix + "review", maximum=maximum, days=1)
        self.cmd(prefix + "authorize", maximum=maximum, days=1, review=plan["review"])
        return plan

    async def advance(self):
        self.presence(self.core)
        self.driver.tick()
        self.assertIsNotNone(self.driver.task)
        await asyncio.wait_for(self.driver.task, timeout=3)

    def metrics(self, attempt):
        row = self.store.db.execute("SELECT model_kind,core_validated FROM local_discovery_metrics WHERE attempt_id=?",
                                    (attempt,)).fetchone()
        return tuple(row) if row else None

    def chat(self, expected=None):
        """Run the same scoped chat context preparation as Core uses before adapter dispatch."""
        op, session = new_id(), new_id()
        self.store.submit(op, "我的日常作息是怎样的？", scope=self.other, live=self.core.live)
        scope, document, metadata = self.core.prepare_context()
        self.assertEqual(scope, self.other)
        self.store.record_context(session, metadata, scope)
        self.store.claim(session)
        self.store.bound(op, new_id())
        self.store.turn(op, 1)
        self.store.settle(op, "completed", [{"messageId": new_id(), "text": "收到", "occurredAt": 42}])
        saved_scope, saved = self.store.context_for_turn(op)
        self.assertEqual(saved_scope, self.other)
        manifest = saved["cognitive_manifest"]
        self.assertEqual(document.get("memory", []), [{"type": "fact", "content": expected[2]}] if expected else [])
        refs = [{"memory_id": expected[0], "version": expected[1]}] if expected else []
        self.assertEqual(manifest["memory_versions"], refs)
        mapping = [] if not expected else [
            {**refs[0], "outbound_path": "memory[0]", "content_sha256": hashlib.sha256(expected[2].encode()).hexdigest()}
        ]
        self.assertEqual(manifest["outbound_mapping"]["memory"], mapping)

    def recall(self, mid, version, allow):
        service = self.core.assisted
        fields = dict(self.other._asdict(), memory_id=mid, memory_version=version)
        plan = service.command(self.other, "assisted_recall_review", fields, valid_id)
        receipt = service.command(self.other, "assisted_recall_set", {**fields, "review": plan["review"],
                                                                      "allow": allow}, valid_id)
        self.assertEqual(receipt["enabled"], allow)

    async def test_attributed_candidate_and_exact_version_chat(self):
        quote = "我晚上会去阳台给花浇水。"
        source_text = "小周说：“" + quote + "”\n" + quote
        self.assertIsNone(classify(source_text))
        self.grant()
        start = source_text.rindex(quote)
        self.output = json.dumps(dict(kind="fact", topic="schedule.routine", quote=quote, value=quote,
                                      qualifiers=["晚上"], start=start, end=len(source_text)), ensure_ascii=False)
        event = source(self.store, self.scope, new_id(), source_text)
        await self.advance()
        self.assertEqual(self.sent, [source_text])
        status = self.cmd("status")
        self.assertEqual((status["used"], status["sent"], status["pending"]), (1, 1, 1))
        item = status["items"][0]
        self.assertEqual(self.metrics(item["attempt_id"]), ("fact", 1))
        self.assertEqual((item["kind"], item["source_event_id"]), ("full_message", event))
        memory = self.store.memory
        char = self.scope.character_id
        candidate = memory.inspect(char, item["candidate_id"])
        evidence = memory.evidence_page(char, candidate["id"], None, None, 0, 20)["items"][0]
        for record in (candidate["proposal"], evidence):
            self.assertEqual((record["start"], record["end"]), (start, len(source_text)))
        self.assertEqual(candidate["proposal"]["quote"], quote)
        self.assertEqual(candidate["evidence_refs"][0]["source_event_id"], event)
        self.chat()
        accepted = memory.review(char, candidate["id"], new_id(), dict(action="accept", expected_version=1))
        mid = accepted["memory_id"]
        self.chat()
        self.recall(mid, 1, True)
        self.chat((mid, 1, quote))
        corrected = "我打算黄昏以后去一趟阳台，但只限周六。"
        memory.review(char, mid, new_id(), dict(action="correct", expected_version=1, content=corrected))
        self.chat()
        self.recall(mid, 2, True)
        self.chat((mid, 2, corrected))
        self.recall(mid, 2, False)
        self.chat()
        self.recall(mid, 2, True)
        memory.review(char, mid, new_id(), dict(action="forget", expected_version=2))
        self.chat()
        self.assertEqual(len(self.sent), 1)

    async def test_selection_and_older_grants_do_not_authorize_full_text_or_backfill(self):
        old = "我现在喜欢冰拿铁。"
        event = source(self.store, self.scope, new_id(), old)
        service = self.core.assisted
        fields = dict(self.scope._asdict(), source_event_id=event, start=0, end=len(old),
                      renderer_pid=os.getpid(), request_key=new_id())
        selected = service.command(self.scope, "assisted_preview", fields, valid_id)
        service.command(self.scope, "assisted_authorize",
                        dict(self.scope._asdict(), review=selected["review"], max_calls=2), valid_id)
        self.assertTrue(service.command(self.scope, "assisted_preview", fields, valid_id)["authorized"])
        legacy = self.grant(prefix="")
        self.assertNotEqual(legacy["purpose"], full_message_claim.PURPOSE)
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.cmd("api_authorize", maximum=3, days=1, review=legacy["review"])
        novel = "换季时我总在回家路上多走一站。"
        self.assertIsNone(classify(novel))
        old_event = source(self.store, self.scope, new_id(), novel)
        self.driver.tick()
        self.assertIsNone(self.driver.task)
        self.assertEqual(self.sent, [])
        self.grant()
        self.driver.tick()
        self.assertIsNone(self.driver.task)
        source(self.store, self.other, new_id(), novel)
        source(self.store, self.scope, new_id(), "我的密码是abc。")
        new_event = source(self.store, self.scope, new_id(), novel)
        await self.advance()
        self.assertEqual(self.sent, [novel])
        status = self.cmd("status")
        self.assertEqual((status["used"], status["sent"], status["pending"]), (1, 1, 0))
        local_items = [item for item in status["items"] if item["kind"] == "full_message"]
        self.assertEqual([item["source_event_id"] for item in local_items], [new_event])
        self.assertNotEqual(old_event, new_event)
        receipt = self.cmd("receipt", request_key=local_items[0]["request_key"])
        self.assertEqual(receipt["status"], "no_candidate")
        self.assertEqual(self.metrics(receipt["attempt_id"]), ("no_candidate", 0))

    async def test_crash_after_send_is_unknown_and_never_retried(self):
        self.grant()
        source(self.store, self.scope, new_id(), "我晚上会去阳台给花浇水\n但只限周末。")
        started, release = asyncio.Event(), asyncio.Event()

        async def block_after_send():
            started.set()
            await release.wait()

        self.after_send = block_after_send
        self.driver.tick()
        await asyncio.wait_for(started.wait(), timeout=3)
        self.assertEqual(len(self.sent), 1)
        item = self.cmd("status")["items"][0]
        try:
            with closing(Store(self.path)) as reopened:
                successor = self.new_core(reopened)
                driver = successor.continuous
                driver.recover()
                self.presence(successor)
                self.now += INTERVAL * 2
                driver.tick()
                self.assertIsNone(driver.task)
                receipt = driver.command(self.scope, "cognition_receipt",
                                         dict(self.scope._asdict(), request_key=item["request_key"]), valid_id)
                self.assertEqual((receipt["status"], receipt["attempt_id"], receipt["sent_at"]),
                                 ("unknown", item["attempt_id"], item["sent_at"]))
        finally:
            release.set()
            await self.driver.task
        self.assertEqual(self.cmd("receipt", request_key=item["request_key"])["status"], "unknown")
        status = self.cmd("status")
        self.assertEqual((status["used"], status["sent"], status["pending"]), (1, 1, 0))
        self.assertEqual(len(self.sent), 1)

    async def test_model_can_propose_without_core_accepting(self):
        self.grant()
        message = "我晚上会去阳台给花浇水\n但只限周末。"
        self.output = json.dumps({"kind":"fact", "topic":"schedule.routine", "quote":message, "qualifiers":[],
                                  "value":message.splitlines()[0]}, ensure_ascii=False)
        source(self.store, self.scope, new_id(), message)
        await self.advance()
        status = self.cmd("status")
        self.assertEqual((status["used"], status["sent"], status["pending"]), (1, 1, 0))
        receipt = self.cmd("receipt", request_key=status["items"][0]["request_key"])
        self.assertEqual(receipt["status"], "invalid_output")
        self.assertEqual(self.metrics(receipt["attempt_id"]), ("fact", 0))

    async def test_revocation_after_send_discards_in_flight_output(self):
        self.grant()
        text = "我爱拍照，我晚上会去阳台给花浇水。"
        quote = text.split("，")[1]
        self.output = json.dumps(dict(kind="fact", topic="schedule.routine", quote=quote, value=quote, qualifiers=[]))
        source(self.store, self.scope, new_id(), text)
        started = asyncio.Event()
        release = asyncio.Event()

        async def hold():
            started.set()
            await release.wait()

        self.after_send = hold
        self.driver.tick()
        await asyncio.wait_for(started.wait(), timeout=3)
        try:
            self.cmd("revoke", revision=self.cmd("status")["revision"])
        finally:
            release.set()
            await self.driver.task
        status = self.cmd("status")
        self.assertEqual((status["sent"], status["pending"], status["items"][0]["status"]), (1, 0, "revoked"))
        self.assertEqual(self.sent, [text])

    def test_long_messages_fit_history_frames_without_truncating_sources(self):
        self.grant()
        text = "🌱" * 990
        for _ in range(20):
            source(self.store, self.scope, new_id(), text)
        page = self.cmd("status")
        events = []
        while True:
            self.assertLess(len(json.dumps(page).encode()), FRAME)
            self.assertTrue(all(item["text"] == text for item in page["items"]))
            events.extend(item["source_event_id"] for item in page["items"])
            if not page["next_cursor"]:
                break
            page = self.cmd("history", before=page["next_cursor"])
        self.assertEqual(len(events), 20)
        self.assertEqual(len(set(events)), 20)

    def mark_grant_as_legacy(self):
        grant = self.driver.grant(self.driver.current(self.scope))
        legacy = dict(purpose="local_full_message", provider="llama.cpp", model="old-weights")
        with self.store.db:
            self.store.db.execute("UPDATE continuous_grants SET binding=?,binding_hash=? WHERE id=?",
                                  (json.dumps(legacy), "old-local-hash", grant["id"]))
        return grant

    async def test_valid_local_grant_carries_scope_limits_pending_and_history_into_api(self):
        self.grant(maximum=2)
        text = "我晚上会去阳台给花浇水。"
        source(self.store, self.scope, new_id(), text)
        await self.advance()
        old = self.mark_grant_as_legacy()
        self.now += INTERVAL + 1
        with patch.object(memory_api, "binding", side_effect=Rejected("memory_api_unconfigured")):
            self.driver.recover()
            event = source(self.store, self.scope, new_id(), text)
            self.driver.tick()
            self.assertEqual(self.sent, [text])
        self.driver.recover()
        self.driver.recover()
        current = self.driver.grant(self.driver.current(self.scope))
        self.assertNotEqual(current["id"], old["id"])
        for field in ("scope_id", "after_seq", "starts_at", "expires_at", "max_calls"):
            self.assertEqual(current[field], old[field])
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM continuous_grants").fetchone()[0], 2)
        self.assertEqual(self.store.db.execute("SELECT grant_id FROM continuous_attempts").fetchone()[0], old["id"])
        pending = self.store.db.execute("SELECT grant_id,rules,status FROM cognition_opportunities WHERE source_event_id=?",
                                        (event,)).fetchone()
        self.assertEqual(tuple(pending), (current["id"], full_message_claim.RULES, "pending"))
        await self.advance()
        self.assertEqual(self.sent, [text, text])
        self.assertEqual(tuple(self.driver.usage(self.scope)), (2, 2))
        self.now += INTERVAL + 1
        source(self.store, self.scope, new_id(), text)
        self.driver.tick()
        self.assertEqual(tuple(self.driver.usage(self.scope)), (2, 2))

    def test_revoked_local_grant_stays_revoked(self):
        self.grant()
        self.mark_grant_as_legacy()
        self.cmd("revoke", revision=self.cmd("status")["revision"])
        self.driver.recover()
        self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))
        self.assertEqual(self.cmd("status")["sent"], 0)

    def test_expired_local_grant_stays_expired(self):
        self.grant()
        self.now = self.mark_grant_as_legacy()["expires_at"]
        self.driver.recover()
        self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))
        self.assertEqual(self.cmd("status")["sent"], 0)

    async def test_model_change_before_send_requires_new_review_and_new_source(self):
        plan = self.grant()
        text = "我晚上会去阳台给花浇水\n但只限周末。"
        source(self.store, self.scope, new_id(), text)
        self.binding["model"] = "changed-model"
        self.driver.tick()
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.driver.task)
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.cmd("api_authorize", maximum=3, days=1, review=plan["review"])
        self.grant()
        self.driver.tick()
        self.assertIsNone(self.driver.task)
        source(self.store, self.scope, new_id(), text)
        await self.advance()
        self.assertEqual(self.sent, [text])


if __name__ == "__main__":
    unittest.main()
