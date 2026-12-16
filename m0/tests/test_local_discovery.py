"""Completed Store turns, API inference admission and per-version live chat context."""
import asyncio
from contextlib import closing
from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path
import sqlite3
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
        cfg = configure(self.root, SimpleNamespace(server_port=8111), calls=40, categories=MEMORY_CATEGORIES)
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

    def preview_dashscope_replacing_openai(self):
        with patch.dict(self.binding, provider="openai", model="old-fixture",
                        messages_url="https://api.openai.com/v1/responses"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")
        previous = self.driver.grant(self.driver.current(self.scope))["id"]
        changes = self.store.db.total_changes
        plan = self.cmd("api_review", maximum=3, days=1)
        self.assertEqual((plan["provider"], plan["model"]), ("dashscope", self.binding["model"]))
        self.assertEqual(self.store.db.total_changes, changes)
        return previous, dict(maximum=3, days=1, review=plan["review"])

    def test_recipient_confirmation_survives_scheduler_retiring_previous_grant(self):
        previous, confirmation = self.preview_dashscope_replacing_openai()
        self.driver.tick()
        other = self.driver.command(self.other, "cognition_status", self.other._asdict(), valid_id)
        self.driver.command(self.other, "cognition_mode", {
            **self.other._asdict(), "mode": "closed", "revision": other["revision"]}, valid_id)
        status = self.cmd("status")
        self.assertEqual(status["full_message_api"]["state"], "not_authorized")
        self.assertIsNone(status["full_message_api"]["authorized_recipient"])
        grants = self.store.db.execute("SELECT id,enabled FROM continuous_grants").fetchall()
        self.assertEqual([tuple(row) for row in grants], [(previous, 0)])

        status = self.cmd("api_authorize", **confirmation)
        self.assertEqual(status["full_message_api"]["state"], "authorized")
        self.assertEqual(status["full_message_api"]["authorized_recipient"], {
            key: self.binding[key] for key in ("provider", "model", "messages_url")})
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.cmd("api_authorize", **confirmation)
        self.driver.tick()
        self.assertEqual(tuple(self.store.db.execute(
            "SELECT count(*),sum(enabled) FROM continuous_grants").fetchone()), (2, 1))
        self.assertEqual(tuple(self.driver.usage(self.scope)), (0, 0))
        self.assertEqual(self.sent, [])

    def test_explicit_revoke_invalidates_replacement_preview_on_either_side_of_tick(self):
        for retire_first in (False, True):
            with self.subTest(retire_first=retire_first):
                _, confirmation = self.preview_dashscope_replacing_openai()
                if retire_first:
                    self.driver.tick()
                self.cmd("revoke", revision=self.cmd("status")["revision"])
                self.driver.tick()
                with self.assertRaisesRegex(Rejected, "authorization_changed"):
                    self.cmd("api_authorize", **confirmation)
                self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))

    def test_replacement_confirmation_checks_the_reviewed_recipient_terms_and_credential(self):
        _, confirmation = self.preview_dashscope_replacing_openai()
        self.driver.tick()
        with patch.dict(self.binding, provider="openai", messages_url="https://api.openai.com/v1/responses"):
            with self.assertRaisesRegex(Rejected, "authorization_changed"):
                self.cmd("api_authorize", **confirmation)
        with patch.dict(self.binding, model="different-fixture"):
            with self.assertRaisesRegex(Rejected, "authorization_changed"):
                self.cmd("api_authorize", **confirmation)
        with patch.dict(os.environ, {self.binding["credential_ref"]: "different-test-credential"}):
            with self.assertRaisesRegex(Rejected, "authorization_changed"):
                self.cmd("api_authorize", **confirmation)
        for change in ({"maximum": 4}, {"days": 2}):
            with self.subTest(change=change), self.assertRaisesRegex(Rejected, "authorization_changed"):
                self.cmd("api_authorize", **(confirmation | change))
        self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))
        self.assertEqual(self.sent, [])

    def test_same_recipient_renewal_invalidates_earlier_preview(self):
        self.grant()
        earlier = self.cmd("api_review", maximum=4, days=1)
        self.grant(maximum=2)
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.cmd("api_authorize", maximum=4, days=1, review=earlier["review"])
        self.assertEqual(self.cmd("status")["maximum"], 2)

    def test_intervening_grant_cannot_resurrect_old_confirmation_after_its_own_cleanup(self):
        _, confirmation = self.preview_dashscope_replacing_openai()
        self.driver.tick()
        # A different client enables OpenAI, whose new grant is then retired
        # before this client's DashScope sheet is confirmed.
        with patch.dict(self.binding, provider="openai", model="another-fixture",
                        messages_url="https://api.openai.com/v1/responses"):
            self.grant()
        self.driver.tick()
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.cmd("api_authorize", **confirmation)
        self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))

    def test_replacement_preview_does_not_survive_pause_resume_or_core_restart(self):
        for change in ("pause_resume", "restart"):
            with self.subTest(change=change):
                _, confirmation = self.preview_dashscope_replacing_openai()
                self.driver.tick()
                if change == "pause_resume":
                    paused = self.cmd("mode", mode="paused", revision=self.cmd("status")["revision"])
                    self.cmd("mode", mode="local", revision=paused["revision"])
                else:
                    self.core = self.new_core(self.store)
                    self.driver = self.core.continuous
                    self.driver.recover()
                with self.assertRaisesRegex(Rejected, "authorization_changed"):
                    self.cmd("api_authorize", **confirmation)
                self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))

    def test_service_revocation_invalidates_review_after_old_grant_cleanup(self):
        _, confirmation = self.preview_dashscope_replacing_openai()
        self.driver.tick()
        self.driver.revoke_service()
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.cmd("api_authorize", **confirmation)
        self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))

    def test_cleanup_for_different_target_or_expiry_cannot_validate_a_preview(self):
        _, confirmation = self.preview_dashscope_replacing_openai()
        # The scheduler observed a third binding when it removed the OpenAI grant.
        with patch.dict(self.binding, model="intermediate-fixture"):
            self.driver.tick()
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.cmd("api_authorize", **confirmation)

        self.grant()
        renewal = self.cmd("api_review", maximum=4, days=2)
        self.now = self.cmd("status")["expires_at"]
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.cmd("api_authorize", maximum=4, days=2, review=renewal["review"])
        self.driver.tick()
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.cmd("api_authorize", maximum=4, days=2, review=renewal["review"])
        self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))

    def test_full_message_status_is_scoped_and_read_only(self):
        visible = {key: self.binding[key] for key in ("provider", "model", "messages_url")}
        awaiting = dict(state="not_authorized", configured_recipient=visible, authorized_recipient=None)
        changes = self.store.db.total_changes
        self.assertEqual(self.cmd("status")["full_message_api"], awaiting)
        plan = self.cmd("api_review", maximum=3, days=1)
        self.assertEqual(self.cmd("status")["full_message_api"], awaiting)
        self.assertEqual(self.store.db.total_changes, changes)
        self.cmd("api_authorize", maximum=3, days=1, review=plan["review"])
        granted = dict(state="authorized", configured_recipient=visible, authorized_recipient=visible)
        changes = self.store.db.total_changes
        with closing(sqlite3.connect(self.path)) as writer:
            writer.execute("BEGIN IMMEDIATE")
            self.assertEqual(self.cmd("status")["full_message_api"], granted)
            self.assertEqual(self.cmd("history", before=999)["full_message_api"], granted)
        other = self.driver.command(self.other, "cognition_status", self.other._asdict(), valid_id)
        self.assertEqual(other["mode"], "closed")
        self.assertEqual(other["full_message_api"], awaiting)
        self.assertEqual(self.store.db.total_changes, changes)
        paused = self.cmd("mode", mode="paused", revision=self.cmd("status")["revision"])
        self.assertEqual((paused["mode"], paused["full_message_api"]), ("paused", granted))
        closed = self.cmd("mode", mode="closed", revision=paused["revision"])
        self.assertEqual((closed["mode"], closed["full_message_api"]), ("closed", awaiting))
        self.assertEqual(self.sent, [])

    def test_full_message_status_uses_approved_binding_and_current_validity(self):
        self.grant(prefix="")
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "legacy_only")
        self.grant()
        changes = self.store.db.total_changes
        with patch.object(memory_api, "binding", side_effect=Rejected("memory_api_unconfigured")):
            status = self.cmd("status")
            self.assertEqual(status["full_message_api"], dict(
                state="unavailable", configured_recipient=None, authorized_recipient=None))
            self.assertEqual(status["memory_api_error"], "memory_api_unconfigured")
        with patch.dict(os.environ, {self.binding["credential_ref"]: "rotated-fixture-token"}):
            changed = self.cmd("status")["full_message_api"]
            self.assertEqual(changed["state"], "binding_changed")
            self.assertIsNone(changed["authorized_recipient"])
        with patch.dict(self.binding, provider="openai", model="other-fixture",
                        messages_url="https://api.openai.com/v1/responses"):
            changed = self.cmd("status")["full_message_api"]
            self.assertEqual(changed["configured_recipient"]["provider"], "openai")
            self.assertEqual(changed["state"], "binding_changed")
            self.assertIsNone(changed["authorized_recipient"])
        self.now = self.cmd("status")["expires_at"]
        expired = self.cmd("status")["full_message_api"]
        self.assertEqual(expired["state"], "expired")
        self.assertIsNone(expired["authorized_recipient"])
        self.assertEqual(self.store.db.total_changes, changes)
        revoked = self.cmd("revoke", revision=self.cmd("status")["revision"])["full_message_api"]
        self.assertEqual(revoked["state"], "not_authorized")
        self.assertIsNone(revoked["authorized_recipient"])
        self.assertEqual(self.sent, [])

    async def test_full_message_status_at_limit_uses_admissions(self):
        self.grant(maximum=1)
        source(self.store, self.scope, new_id(), "我晚上会去阳台给花浇水。")
        with patch.object(memory_api, "infer", side_effect=Rejected("memory_api_unavailable")):
            await self.advance()
        changes = self.store.db.total_changes
        status = self.cmd("status")
        self.assertEqual((status["used"], status["sent"], status["maximum"]), (1, 0, 1))
        projection = status["full_message_api"]
        self.assertEqual(projection["state"], "exhausted")
        self.assertEqual(projection["authorized_recipient"], projection["configured_recipient"])
        self.assertEqual(self.store.db.total_changes, changes)
        self.assertEqual(self.sent, [])

    async def advance(self):
        self.presence(self.core)
        self.driver.tick()
        self.assertIsNotNone(self.driver.task)
        await asyncio.wait_for(self.driver.task, timeout=3)

    def metrics(self, attempt):
        row = self.store.db.execute("SELECT model_kind,core_validated FROM local_discovery_metrics WHERE attempt_id=?",
                                    (attempt,)).fetchone()
        return tuple(row) if row else None

    def chat(self, expected=None, question="我的日常作息是怎样的？", kind="fact"):
        """Run the same scoped chat context preparation as Core uses before adapter dispatch."""
        op, session = new_id(), new_id()
        self.store.submit(op, question, scope=self.other, live=self.core.live)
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
        rows = expected if isinstance(expected, list) else [expected] if expected else []
        self.assertEqual(document.get("memory", []), [{"type": kind, "content": row[2]} for row in rows])
        refs = [{"memory_id": mid, "version": v} for mid, v, _ in rows]
        self.assertEqual(manifest["memory_versions"], refs)
        mapping = [{**refs[i], "outbound_path": f"memory[{i}]", "content_sha256": hashlib.sha256(row[2].encode()).hexdigest()}
                   for i, row in enumerate(rows)]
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

    async def progress(self, text):
        self.output = json.dumps(dict(kind="fact", topic="interaction.progress", quote=text,
                                      value=text, qualifiers=[]))
        # Move only the incoming message clock. Discovery still observes the
        # normal inter-admission interval and the same consent boundaries.
        self.now += INTERVAL + 1
        with patch("aetheria_m0.conversation.now_ms", return_value=self.now):
            source(self.store, self.scope, new_id(), text)
        await self.advance()
        row = self.store.db.execute("SELECT * FROM continuous_results ORDER BY rowid DESC LIMIT 1").fetchone()
        self.assertEqual(row["quote"], text)
        return row["candidate_id"]

    def start_day_series(self):
        # Leave room for several 10-minute intervals on the same local date,
        # including when the suite itself runs just before midnight.
        tomorrow = datetime.fromtimestamp(self.now / 1000) + timedelta(days=1)
        self.now = int(tomorrow.replace(hour=12, minute=0, second=0, microsecond=0).timestamp() * 1000)

    async def progress_pair(self, another="我给另一场演示写了两页，还剩九页。"):
        self.start_day_series()
        for mod in ("memory", "memory_retrieval"):
            self.enterContext(patch(f"aetheria_m0.{mod}.now_ms", side_effect=lambda: self.now))
        self.store.cognitive.clock = lambda: self.now
        self.grant(maximum=5)
        async def add(text):
            mid = self.store.memory.review(self.scope.character_id, await self.progress(text), new_id(),
                                           dict(action="accept", expected_version=1))["memory_id"]
            self.recall(mid, 1, True)
            return mid, 1, text
        self.yesterday = await add("最后只改了一页，另外两页先放着。小周说明天他去问场地，我还没答应去。")
        self.now += 86400000
        self.grant(maximum=5)
        self.today = await add("后来又补完一页，现在只剩最后一页。")
        self.second = await add(another)
        self.cue = "就是小周去问场地那场。"

    def next_source_room(self):
        self.core.proactive.delivery("proactive_retire", self.scope, {"surface_id": "local-test"})
        self.scope = scopes_card(self.store, self.scope.character_id)
        self.cmd("mode", mode="local", revision=self.cmd("status")["revision"])
        self.grant(maximum=5)

    async def narrative(self, *lines):
        for mod in ("memory", "memory_retrieval"):
            self.enterContext(patch(f"aetheria_m0.{mod}.now_ms", side_effect=lambda: self.now))
        self.store.cognitive.clock = lambda: self.now
        self.grant(maximum=5)
        result = []
        for text in lines:
            if result:
                self.next_source_room()
            mid = self.review_account(await self.progress(text), "accept")["memory_id"]
            self.recall(mid, 1, True)
            result.append((mid, 1, text))
        return result

    def review_account(self, target, action, version=1, **kwargs):
        return self.store.memory.review(self.scope.character_id, target, new_id(),
                                        dict(action=action, expected_version=version, **kwargs))

    def ask_account(self, question, expected=None, *, new=False):
        if new:
            self.other = scopes_card(self.store, self.scope.character_id)
        self.chat(expected, question, "summary")

    plan_text = "演示又延期了。小周说他去问场地，我还没决定去不去。"
    intent_text = "小周那场，场地终于订到了。可我现在有点不想去了。"
    other_text = "另一场演示倒是定了，我答应去帮忙。"
    final_text = "小周那场，最后还是他们自己去了。我留在家里把栖光的程序改完了。"

    promise = "另一场演示定下来了，是小陈找我去帮忙的，我答应了。"

    async def test_duty_speaker_and_implicit_advice(self):
        first, = await self.narrative(self.promise)
        self.ask_account("谁找我帮忙？我答应过吗？", first, new=True)
        self.ask_account("小陈那场，我还得赶过去吗？", first, new=True)
        self.ask_account("那我还得赶过去吗？", first, new=True)
        self.ask_account("只看本条。那我还得赶过去吗？")

    offer = "小陈那场，小林说他愿意替我，可我还没跟小陈说。"
    arrival = "小林已经到现场了。我还是没弄清楚他们交接了没有。"
    confirmed = "小陈刚跟我确认过，小林已经接手了，让我不用再赶过去了。"
    duty_query = "那我还得赶过去吗？"

    async def test_duty_unsettled_then_released(self):
        from aetheria_m0 import history
        first, offer = await self.narrative(self.promise, self.offer)
        ask = self.ask_account
        ask("现在可以放心不去了吗？", [first, offer], new=True)
        self.next_source_room()
        mid = self.review_account(await self.progress(self.arrival), "accept")["memory_id"]
        self.recall(mid, 1, True)
        arrived = mid, 1, self.arrival
        ask(self.duty_query, [first, arrived], new=True)
        ask("谁说已经交接了？", arrived)
        self.next_source_room()
        pending = await self.progress(self.confirmed)
        ask(self.duty_query, [first, arrived], new=True)
        mid = self.review_account(pending, "accept")["memory_id"]
        ask(self.duty_query, new=True)
        self.recall(mid, 1, True)
        confirmed = mid, 1, self.confirmed
        ask(self.duty_query, confirmed, new=True)
        ask("谁说已经交接了？", confirmed, new=True)
        ask("之前答应过，为什么现在可以不赶了？", [first, confirmed], new=True)
        op = self.store.db.execute("SELECT operation FROM conversation_turns ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        context = self.store.context_for_turn(op)
        self.assertTrue(history.snapshot_live(self.store, *context, dispatch=True))
        self.recall(offer[0], 1, False)
        self.assertFalse(history.snapshot_live(self.store, *context, dispatch=True))
        ask(self.duty_query, new=True)

    decision = "听小陈这么说，我才决定留在家里。其实我还是挺想去看看的。"
    result = "后来我没去，在家把栖光的程序改完了。"

    async def test_sharing_choice_recalls_only_the_confirmation(self):
        _, offer, _, release = await self.narrative(self.promise, self.offer, self.arrival, self.confirmed)
        self.ask_account(self.decision, release, new=True)
        self.ask_account("只看本条。" + self.decision, new=True)
        self.recall(offer[0], 1, False)
        self.ask_account(self.decision, new=True)

    async def test_sharing_choice_accepts_conversational_wording_without_broadening_discovery(self):
        from aetheria_m0 import progress_event
        _, release = await self.narrative(self.promise, self.confirmed)
        for text in ("听小陈这样说，我才决定待在家。不过我还是很想去看看。",
                     "小陈这么一说，我就决定不去了。其实我还挺想去的。",
                     "听完小陈的话，我才决定留在家。你先听我说就好。"):
            self.assertIsNone(progress_event.parse(text))
            self.ask_account(text, release, new=True)
        for text in ("小陈这么一说，我就决定不去吃饭了。", "听小陈这么说，我才决定换个地方。",
                     "如果" + self.decision, "她说" + self.decision, "我没听小陈这么说，我才决定留在家里。",
                     "只看本条。" + self.decision, "小陈今天来喝杯茶。", "听小陈这么说，我才决定不去。别翻记录。"):
            self.ask_account(text, new=True)

    async def test_sharing_arrival_requires_a_unique_relevant_offer(self):
        other = self.promise.replace("另一场演示", "展览").replace("小陈", "小周")
        _, offer, second = await self.narrative(self.promise, self.offer, other)
        self.ask_account("小周那场，我还得赶过去吗？", second, new=True)
        self.ask_account(self.arrival, offer)
        self.ask_account(self.arrival.replace("小林", "小方"), new=True)
        self.ask_account("如果" + self.arrival, new=True)
        self.ask_account("只看本条。" + self.arrival, new=True)
        self.next_source_room()
        mid = self.review_account(await self.progress(self.offer.replace("小陈", "小周")), "accept")["memory_id"]
        self.ask_account(self.arrival, new=True)
        self.recall(mid, 1, True)
        self.ask_account(self.arrival, new=True)

    async def test_sharing_is_not_a_question_that_can_be_redirected(self):
        await self.narrative(self.promise, self.confirmed)
        self.ask_account(self.decision.replace("小陈", "小周"), new=True)
        self.ask_account("就是小陈那场。")

    async def test_sharing_never_revives_a_superseded_confirmation(self):
        first, offer, release = await self.narrative(self.promise, self.offer, self.confirmed)
        self.ask_account(self.arrival, new=True)
        self.ask_account(self.decision, release, new=True)
        self.next_source_room()
        cid = await self.progress("后来小林临时有事走了，小陈又来问我能不能过去。")
        mid = self.review_account(cid, "accept")["memory_id"]
        self.ask_account(self.decision, new=True)
        self.recall(mid, 1, True)
        self.ask_account(self.decision, new=True)

    async def test_sharing_does_not_resolve_a_namesake_or_guess_an_unnamed_result(self):
        _, released, other = await self.narrative(
            self.promise, self.confirmed, self.promise.replace("另一场演示", "野餐").replace("小陈", "小吴"))
        self.ask_account("小吴那场，我还得赶过去吗？", other, new=True)
        self.ask_account(self.decision, released)
        self.ask_account("今天我去了趟公园。")
        self.ask_account(self.result)
        self.next_source_room()
        mid = self.review_account(await self.progress(self.promise.replace("另一场演示", "展览")), "accept")["memory_id"]
        self.recall(mid, 1, True)
        self.ask_account(self.decision, new=True)
        self.recall(mid, 1, False)
        self.ask_account(self.decision, new=True)

    async def test_sharing_rechecks_snapshot_and_corrected_confirmation(self):
        from aetheria_m0 import history
        first, release = await self.narrative(self.promise, self.confirmed)
        self.ask_account(self.decision, release, new=True)
        op = self.store.db.execute("SELECT operation FROM conversation_turns ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        context = self.store.context_for_turn(op)
        self.assertTrue(history.snapshot_live(self.store, *context, dispatch=True))
        self.recall(first[0], 1, False)
        self.assertFalse(history.snapshot_live(self.store, *context, dispatch=True))
        self.ask_account(self.decision, new=True)
        self.recall(first[0], 1, True)
        corrected = "小陈只说小林到了，没说已经接手。"
        self.review_account(release[0], "correct", content=corrected)
        self.ask_account(self.decision, new=True)
        self.recall(release[0], 2, True)
        self.ask_account(self.decision, new=True)

    async def test_sharing_requires_an_open_decision(self):
        await self.narrative(self.promise, self.confirmed, self.decision)
        self.ask_account(self.decision, new=True)
        self.ask_account(self.result, new=True)

    async def test_pronoun_explicit_followup_revalidates_the_report(self):
        first, release = await self.narrative(self.promise, self.confirmed)
        question = "他当时怎么跟我说的？"
        self.ask_account(question, new=True)
        self.ask_account("当时是谁让我不用去了？", release, new=True)
        self.ask_account(question, release)
        self.recall(first[0], 1, False)
        self.ask_account(question)
        self.recall(first[0], 1, True)
        self.ask_account("当时是谁让我不用去了？", release, new=True)
        self.now += 601_000
        self.ask_account(question)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("小陈那场，我还得赶过去吗？", release, new=True)
        self.ask_account("要不你替我想个办法？")
        self.ask_account(question)

    purpose = "我就是想看看有没有人拿自己印的小册子来。"
    motive_question = "我当时到底想去看什么？"

    async def test_one_time_purpose_is_an_exact_quote_not_a_persona_or_a_preference(self):
        purpose, = await self.narrative(self.purpose)
        self.ask_account(self.motive_question, purpose, new=True)
        self.ask_account("我是不是一直都特别喜欢这个？")
        for text in ("我平常喜欢看什么？", "你喜欢什么？", "我为什么改了主意？", "只看本条。" + self.motive_question,
                     "那次演出，我当时想去看什么？", "我当时觉得遗憾吗？", "我还剩多少？"):
            self.ask_account(text, new=True)
        self.recall(purpose[0], 1, False)
        self.ask_account(self.motive_question, new=True)

    async def test_one_time_feeling_does_not_supply_a_reason_or_switch_the_event(self):
        feeling = "想了想，更多的是好奇，也没觉得遗憾。"
        other = "那次花市，我只是想去看看有没有人带自己做的花盆来。"
        first, second, mood = await self.narrative(self.purpose, other, feeling)
        self.ask_account(self.motive_question, new=True)
        self.recall(first[0], 1, False)
        self.ask_account(self.motive_question, new=True)
        self.ask_account("那次花市，我当时想去看什么？", second, new=True)
        self.ask_account("那次花市，我当时觉得遗憾吗？", new=True)
        self.ask_account("我当时觉得遗憾吗？", mood, new=True)
        self.ask_account("我为什么改了主意？", new=True)
        self.ask_account("我当时什么心情？", new=True)
        self.review_account(mood[0], "forget")
        self.ask_account("我当时觉得遗憾吗？", new=True)

    async def test_occasion_absence_requires_a_first_person_explanation(self):
        absence = "那次市集，我最后没去，是因为临时得回去值班。"
        record, = await self.narrative(absence)
        self.ask_account("那次市集，我后来为什么没去？", record, new=True)
        for text in ("那次演出，我后来为什么没去？", "那次市集，我当时为什么想去？",
                     "那次市集，我为什么改了主意？", "我是不是一直不想去？",
                     "只看本条。那次市集，我后来为什么没去？"):
            self.ask_account(text, new=True)


    async def test_occasion_why_wanting_is_not_why_staying(self):
        initial, outcome = await self.narrative(
            "那次市集，我想去是因为好奇有没有人带自己编的篮子来。", "那次市集，我没去，因为下雨了。")
        self.ask_account("那次市集，我当时为什么想去？", initial, new=True)
        self.ask_account("那次市集，我最后怎么没去？", outcome)
        self.ask_account("那次市集，我当初想去看什么来着？", initial)
        self.ask_account("那次市集，我为什么不想去了？", new=True)
        self.ask_account("那次市集，他为什么想去？", new=True)
        self.ask_account("假如那次市集，我当时为什么想去？", new=True)
        self.ask_account("那次市集，我原本想去，是因为不想值班吗？", new=True)


    async def test_occasion_pair_is_explicit_and_atomic_even_after_revocation(self):
        want, miss, mood, other = await self.narrative(
            "那次集市，" + self.purpose, "那次集市，我最后没去，是因为下雨了。",
            "那次集市，回头想想，更多的是好奇，也没觉得遗憾。", "那次花市，" + self.purpose)
        question = "那次集市，我一开始为什么想去，后来又为什么没去？"
        self.ask_account(question, [want, miss], new=True)
        self.ask_account("那次集市，我当时想看什么，是什么心情？", [want, mood], new=True)
        self.ask_account(question.replace("集市", "花市"), new=True)
        self.ask_account(question.split("，", 1)[1], new=True)
        self.ask_account(question, [want, miss], new=True)
        prior = self.last_context()
        self.recall(miss[0], 1, False)
        self.ask_account(question)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("那次集市，我原本为什么想去？", want)
        self.recall(miss[0], 1, True)
        self.ask_account(question, [want, miss])
        self.assertNotEqual(prior["cognitive_manifest"]["included_refs"]["memory"][1]["recall_receipt"],
                            self.last_context()["cognitive_manifest"]["included_refs"]["memory"][1]["recall_receipt"])


    async def test_occasion_followups_keep_only_the_named_focus_and_revalidate_every_link(self):
        purpose, miss, mood, other = await self.narrative(
            "那次集市，" + self.purpose, "那次集市，我最后没去，是因为临时加班。",
            "那次集市，想了想，更多的是好奇，也没觉得遗憾。", "那次茶会，" + self.purpose)
        start = "那次集市，我当时为什么想去？"
        self.ask_account("那次茶会，我当时为什么想去？", other, new=True)
        self.ask_account("那后来怎么没去呢？")
        self.ask_account(start, purpose)
        self.ask_account("那后来怎么没去呢？", miss)
        self.ask_account("那我当时觉得遗憾吗？", mood)
        saved = self.last_context()
        self.assertEqual(saved["included_turns"], 0)
        ref, = saved["cognitive_manifest"]["included_refs"]["memory"]
        self.assertEqual({i["memory_id"] for i in ref["progress_sources"]}, {purpose[0], miss[0]})
        self.recall(purpose[0], 1, False)
        self.ask_account("那我后来怎么没去？")
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.recall(purpose[0], 1, True)
        self.ask_account("那次集市，我最后为什么没去？", miss, new=True)
        self.ask_account("那我当初想去看什么来着？", purpose)
        self.now += 601_000
        self.ask_account("那后来怎么没去呢？")
        self.ask_account("我当时觉得遗憾吗？", mood, new=True)
        self.ask_account("那后来怎么没去呢？", new=True)


    async def test_occasion_unanswered_question_cannot_redirect_to_another_fair(self):
        mood, = await self.narrative("那次市集，想了想，更多的是好奇，也没觉得遗憾。")
        self.ask_account("那次茶会，我当时为什么想去？", new=True)
        self.ask_account("我当时觉得遗憾吗？")
        self.ask_account("那次市集，我当时觉得遗憾吗？", mood)
        self.ask_account("那次茶会，我最后为什么没去？")
        self.ask_account("那我当时觉得遗憾吗？")


    def test_occasion_explanation_requires_a_new_discovery_review(self):
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-9"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")

    async def test_occasion_resume_after_a_pause_requires_the_actual_visible_focus(self):
        want, miss, mood = await self.narrative(
            "那次集市，" + self.purpose, "那次集市，我没去，因为临时加班。",
            "那次集市，想了想，更多的是好奇，也没觉得遗憾。")
        start = "那次集市，我当时想看什么，是什么心情？"
        follow = "说回来，那后来怎么没去呢？"
        pause = "等我一下，我去接杯水。"
        self.ask_account(start, [want, mood], new=True)
        self.ask_account(pause)
        self.ask_account(follow, miss)
        saved = self.last_context()["cognitive_manifest"]["included_refs"]["memory"]
        self.assertEqual({s["memory_id"] for s in saved[0]["progress_sources"]}, {want[0], mood[0]})
        for side in ("那次茶会呢？", "小宋说他去跑步了。", "我去另一场市集了。", "只看本条。我去倒杯水。"):
            self.ask_account(start, [want, mood], new=True)
            self.ask_account(side)
            self.ask_account(follow)
        self.ask_account(start, [want, mood], new=True)
        self.ask_account(pause)
        self.now += 601_000
        self.ask_account(follow)
        self.ask_account(start, [want, mood], new=True)
        self.ask_account(pause)
        self.recall(mood[0], 1, False)
        self.ask_account(follow)


    async def test_occasion_no_show_is_not_a_change_of_heart(self):
        purpose, miss = await self.narrative("那次集市，" + self.purpose, "那次集市，我后来没去，因为半路下雨了。")
        doubt = "那我是不是压根不想去啊？"
        self.ask_account(doubt, new=True)
        self.ask_account("那次集市，我后来为什么没去？", miss)
        self.ask_account(doubt, purpose)
        self.recall(miss[0], 1, False)
        self.ask_account(doubt)
        self.ask_account("那我是不是一直都不喜欢这个？", new=True)


    async def test_occasion_explanation_can_be_unrelated_to_seeing_an_object(self):
        purpose, miss = await self.narrative("那场音乐节，我当时想去，是因为想陪妹妹听她第一次现场演出。",
                                              "那场音乐节，我后来没去，因为半路下雨了。")
        self.ask_account("那场音乐节，我当时为什么想去？", purpose, new=True)
        self.ask_account("那后来怎么没去呢？", miss)
        self.ask_account("那场音乐节，我当时想去看什么？", new=True)

    async def test_occasion_ambiguous_or_withdrawn_versions_do_not_complete_a_pair(self):
        start, alternative, end = await self.narrative(
            "那场集市，" + self.purpose, "那场集市，我想去是因为想找旧唱片。", "那次集市，我没去，因为下雨了。")
        pair = "那次集市，我一开始为什么想去，后来又为什么没去？"
        self.ask_account(pair, new=True)
        self.recall(alternative[0], 1, False)
        self.ask_account(pair, new=True)
        self.review_account(alternative[0], "forget")
        self.ask_account(pair, [start, end], new=True)
        correction = "那次集市，我没去，因为得临时加班。"
        self.review_account(end[0], "correct", content=correction)
        self.ask_account(pair)
        self.recall(end[0], 2, True)
        self.ask_account(pair, [start, (end[0], 2, correction)])
        self.review_account(start[0], "forget")
        self.ask_account(pair)
        self.assertEqual(self.last_context()["included_turns"], 0)


    async def test_occasion_unknown_motive_keeps_only_the_adjacent_verified_turn(self):
        autumn, spring, late = await self.narrative(
            "秋天那场茶会，我想去，是因为想见老同学。",
            "春天那次茶会，我没去，因为要接人。",
            "秋天那次茶会，我没去，因为临时加班。")
        self.ask_account("秋天那次茶会，我后来为什么没去？", late, new=True)
        self.ask_account("那春天那次呢？", spring)
        self.ask_account("那我当时为什么想去？")
        context = self.last_context()
        self.assertEqual(context["included_turns"], 1)
        turn, = context["cognitive_manifest"]["included_refs"]["conversation"]
        self.assertTrue(turn["assistant_included"])
        self.ask_account("那秋天那次呢？", autumn)
        self.assertEqual(self.last_context()["included_turns"], 0)
        ref, = self.last_context()["cognitive_manifest"]["included_refs"]["memory"]
        self.assertEqual({s["memory_id"] for s in ref["progress_sources"]}, {late[0], spring[0]})


    async def test_occasion_missing_detail_cannot_outlive_source_or_follow_a_new_subject(self):
        from aetheria_m0 import history
        closed, open_ = await self.narrative(
            "夏天那场影展，我没去，因为要开会。", "冬天那次影展，我想去，是因为想见老同学。")
        start = "夏天那次影展，我后来为什么没去？"
        unknown = "那我当初为什么想去？"
        switch = "那冬天那次呢？"
        for interruption in ("夏天那场音乐节，我后来为什么没去？", "只看本条。" + unknown,
                             "那春天那次呢？", "冬天那场影展，我后来为什么没去？"):
            self.ask_account(start, closed, new=True)
            self.ask_account(interruption)
            self.assertEqual(self.last_context()["included_turns"], 0)
            self.ask_account(unknown)
            self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account(start, closed, new=True)
        self.now += 301_000
        self.ask_account(unknown)
        self.assertEqual(self.last_context()["included_turns"], 1)
        self.now += 300_000
        self.ask_account(switch)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account(start, closed, new=True)
        self.ask_account(unknown)
        saved = self.last_context()
        self.assertTrue(history.snapshot_live(self.store, self.other, saved, dispatch=True))
        self.recall(closed[0], 1, False)
        self.assertFalse(history.snapshot_live(self.store, self.other, saved, dispatch=True))
        self.ask_account(switch)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("冬天那次影展，我当时为什么想去？", open_, new=True)
        self.ask_account("那后来怎么没去呢？")
        self.assertEqual(self.last_context()["included_turns"], 1)
        self.ask_account(switch, new=True)


    async def test_occasion_unanswered_opening_question_can_identify_only_the_subject(self):
        record, = await self.narrative("春天那场花市，我想去，是因为想买花盆。")
        opening = "夏天那次花市，我后来为什么没去？"
        more = "那我当时为什么想去？"
        self.ask_account(opening, new=True)
        self.ask_account(more)
        ctx = self.last_context()
        self.assertEqual(ctx["included_turns"], 1)
        turn, = ctx["cognitive_manifest"]["included_refs"]["conversation"]
        self.assertFalse(turn["assistant_included"])
        self.ask_account("那春天那次呢？")
        self.assertEqual(self.last_context()["included_turns"], 0)
        for prior in ("只看本条。" + opening, "那次花市，我后来为什么没去？", "你猜我说的是哪场？"):
            self.ask_account(prior, new=True)
            self.ask_account(more)
            self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account(opening, new=True)
        self.now += 601_000
        self.ask_account(more)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("春天那次花市，我当时为什么想去？", record, new=True)
        self.recall(record[0], 1, False)
        self.ask_account("那后来怎么没去呢？")
        self.assertEqual(self.last_context()["included_turns"], 0)


    async def test_sharing_correction_keeps_first_visit_separate_from_later_action(self):
        first, later = await self.narrative(
            "我们第一次一起去那家茶馆，我只在门外等了一会儿。",
            "后来我们又去那家茶馆，我进门喝了一杯茶。")
        query = "第一次去那家茶馆，发生了什么？"
        self.ask_account(query, first, new=True)
        self.ask_account("那后来呢？", later)
        previous = self.last_context()
        revised = "我们第一次一起去那家茶馆，我没进去，在门口站了一会儿。"
        self.review_account(first[0], "correct", content=revised)
        from aetheria_m0 import history
        self.assertFalse(history.snapshot_live(self.store, self.other, previous))
        self.ask_account(query, new=True)
        self.recall(first[0], 2, True)
        corrected = first[0], 2, revised
        self.ask_account(query, corrected, new=True)
        self.ask_account("那后来呢？", later)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("那第一次呢？", corrected)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("那第二次呢？")
        self.assertEqual(self.last_context()["included_turns"], 0)

    async def visit_pair(self, place="刚才路过那家花店，居然还开着。", end="我没进去，在门口站了会儿。"):
        first, = await self.narrative(place)
        return first, await self.visit_part(end)

    async def visit_part(self, text):
        mid = self.review_account(await self.progress(text), "accept")["memory_id"]
        self.recall(mid, 1, True)
        return mid, 1, text

    async def test_visit_each_quote_has_independent_grant_and_receipt(self):
        from aetheria_m0 import history
        first, end = await self.visit_pair()
        ask = self.ask_account
        question = "那家花店，我那天进去了吗？"
        ask(question, [first, end], new=True)
        self.assertEqual(self.last_context()["included_turns"], 0)
        for part in (first, end):
            ask("今天倒是真的进了那家花店。", [first, end], new=True)
            snapshot = self.store.context_for_turn(self.store.db.execute(
                "SELECT operation FROM conversation_turns ORDER BY rowid DESC LIMIT 1").fetchone()[0])
            self.assertTrue(history.snapshot_live(self.store, *snapshot))
            self.recall(part[0], 1, False)
            for dispatch in (True, False):
                self.assertFalse(history.snapshot_live(self.store, *snapshot, dispatch=dispatch))
            ask("我刚才说在哪里站过？")
            self.assertFalse(self.last_context()["cognitive_manifest"]["included_refs"]["conversation"][0]["assistant_included"])
            ask(question, new=True)
            self.recall(part[0], 1, True)
            self.assertFalse(history.snapshot_live(self.store, *snapshot))
        for wrong in ("只看本条。" + question, "那家还在。", "我没进去，在门口站了会儿。",
                      "那家书店，我那天进去了吗？", "如果今天倒是真的进了那家花店。",
                      "我同事那天进了那家花店吗？", "那家花店。", "今天想进那家花店。"):
            ask(wrong, new=True)
        self.review_account(end[0], "forget")
        ask(question, new=True)

    async def test_visit_separates_later_entry_and_personal_meaning(self):
        first, end = await self.visit_pair("对了，刚才照着走了一遍。那家小店居然还在。")
        feeling = await self.visit_part("嗯，跟怀念没什么关系。就是没想到它还开着。")
        self.next_source_room()
        later = await self.visit_part("后来我又去了那家小店，这次我进去了。")
        ask = self.ask_account
        ask("那家小店，我那天进去了吗？", [first, end], new=True)
        ask("那家小店，后来我进去了吗？", later)
        self.assertEqual(self.last_context()["included_turns"], 0)
        ask("那家小店，我当时是因为怀念吗？", [first, end, feeling])
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.recall(end[0], 1, False)
        ask("那家小店，我当时是因为怀念吗？", new=True)
        ask("那家小店，后来我进去了吗？", later, new=True)
        self.recall(end[0], 1, True)
        revised = "我没有进去，只在门外等了一会儿。"
        self.review_account(end[0], "correct", content=revised)
        ask("那家小店，我那天进去了吗？", new=True)
        self.recall(end[0], 2, True)
        ask("那家小店，我那天进去了吗？", [first, (end[0], 2, revised)], new=True)
        self.review_account(first[0], "forget")
        ask("那家小店，我当时是因为怀念吗？", new=True)

    async def test_visit_duplicate_place_with_or_without_grant_is_ambiguous(self):
        first, end = await self.visit_pair()
        self.next_source_room()
        duplicate = await self.visit_part(first[2])
        for enabled in (True, False):
            self.recall(duplicate[0], 1, enabled)
            self.ask_account("那家花店，我那天进去了吗？", new=True)

    async def reject_visit_fragment(self, text="我没进去，在门口站了会儿。"):
        self.output = json.dumps(dict(kind="fact", topic="interaction.progress", quote=text,
                                      value=text, qualifiers=[]))
        self.now += INTERVAL + 1
        with patch("aetheria_m0.conversation.now_ms", return_value=self.now):
            event = source(self.store, self.scope, new_id(), text)
        await self.advance()
        self.assertEqual(self.store.db.execute(
            "SELECT status FROM continuous_attempts WHERE source_event_id=?", (event,)).fetchone()[0], "invalid_output")

    async def test_visit_fragment_needs_adjacent_owner_source_in_same_grant(self):
        await self.narrative("刚才路过那家花店，居然还开着。")
        source(self.store, self.scope, new_id(), "嗯。")
        await self.reject_visit_fragment()
        self.next_source_room()
        await self.visit_part("刚才路过那家书店，居然还开着。")
        self.next_source_room()
        await self.reject_visit_fragment()

    async def test_visit_fragment_cannot_span_timeout_or_changed_grant(self):
        await self.narrative("刚才路过那家书店，居然还开着。")
        self.now += 3600000
        await self.reject_visit_fragment()
        await self.visit_part("刚才路过那家书店，居然还开着。")
        self.grant(maximum=5)
        await self.reject_visit_fragment()

    async def test_visit_fast_messages_can_wait_for_independent_discovery_and_review(self):
        for mod in ("memory", "memory_retrieval"):
            self.enterContext(patch(f"aetheria_m0.{mod}.now_ms", side_effect=lambda: self.now))
        self.store.cognitive.clock = lambda: self.now
        self.grant()
        texts = ["今天我经过那家钟表铺，竟然还在。", "我没进门，只在外面看了一会儿。"]
        for text in texts:
            self.now += 3000
            with patch("aetheria_m0.conversation.now_ms", return_value=self.now):
                source(self.store, self.scope, new_id(), text)
        for text in texts:
            self.output = json.dumps(dict(kind="fact", topic="interaction.progress", quote=text,
                                          value=text, qualifiers=[]))
            await self.advance()
            self.now += INTERVAL + 1
        self.assertEqual(self.sent, texts)
        ids = [r[0] for r in self.store.db.execute("SELECT candidate_id FROM continuous_results ORDER BY rowid")]
        question = "那家钟表铺，我那天进门了没？"
        self.ask_account(question, new=True)
        end = self.review_account(ids[1], "accept")["memory_id"]
        self.recall(end, 1, True)
        self.ask_account(question, new=True)
        start = self.review_account(ids[0], "accept")["memory_id"]
        self.ask_account(question, new=True)
        self.recall(start, 1, True)
        self.ask_account(question, [(start, 1, texts[0]), (end, 1, texts[1])], new=True)

    async def test_visit_recent_owner_account_precedes_older_memory_and_excludes_guesses(self):
        old = await self.visit_pair()
        start = "刚才路过那家花店，居然还开着。"
        self.ask_account(start, new=True)
        self.ask_account("我没进门，只在外面看了一会儿。")
        self.ask_account("那家花店，我那天进去了吗？")
        saved = self.last_context()
        self.assertEqual(saved["included_turns"], 2)
        self.assertFalse(any(t["assistant_included"] for t in saved["cognitive_manifest"]["included_refs"]["conversation"]))
        self.ask_account("那家花店，后来我进去了吗？")
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account(start, new=True)
        self.ask_account("我没进门，只在外面看了一会儿。")
        self.ask_account("只看本条。那家花店，我那天进去了吗？")
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("那家花店，我那天进去了吗？", list(old), new=True)

    async def test_visit_recent_owner_account_does_not_need_a_library(self):
        self.ask_account("刚才路过那家花店，居然还开着。", new=True)
        self.ask_account("我没进去，在门口站了会儿。")
        self.ask_account("那家花店，我那天进去了吗？")
        self.assertEqual(self.last_context()["included_turns"], 2)
        self.ask_account("刚才路过那家花店，居然还开着。", new=True)
        self.ask_account("我没进去，在门口站了会儿。")
        self.ask_account("那家画室，我那天进去了吗？")
        self.assertEqual(self.last_context()["included_turns"], 0)

    async def interrupted_visit(self, *lines, deny=False, stale=False):
        for mod in ("memory", "memory_retrieval"):
            self.enterContext(patch(f"aetheria_m0.{mod}.now_ms", side_effect=lambda: self.now))
        self.store.cognitive.clock = lambda: self.now
        self.grant(maximum=6)
        for line in lines:
            self.now += 3000
            with patch("aetheria_m0.conversation.now_ms", return_value=self.now):
                source(self.store, self.scope, new_id(), line)
        for idx, line in enumerate(lines):
            self.output = json.dumps(dict(kind="fact", topic="interaction.progress", quote=line,
                                          value=line, qualifiers=[]))
            await self.advance()
            self.now += INTERVAL + 1
            if idx == 0 and stale:
                candidate, = self.store.db.execute("SELECT candidate_id FROM continuous_results").fetchone()
                self.review_account(candidate, "reject")
        self.assertEqual(self.sent, list(lines))
        last = self.store.db.execute("SELECT status FROM continuous_attempts ORDER BY rowid DESC LIMIT 1").fetchone()
        self.assertEqual(last[0], "invalid_output" if deny else "candidate")

    seen = "刚才路过那家旧书店，居然还开着。"
    break_text = "等下，编译又报错了。"
    returned = "说回刚才那家旧书店，我没进去，只在门口站了会儿。"
    visited = "那家旧书店，我那天进去了吗？"

    async def test_explicit_return_across_two_asides_requires_each_exact_receipt(self):
        await self.interrupted_visit(self.seen, self.break_text, "水开了。", self.returned)
        rows = self.store.db.execute("SELECT candidate_id,quote FROM continuous_results ORDER BY rowid").fetchall()
        self.assertEqual([r["quote"] for r in rows], [self.seen, self.returned])
        ask = self.ask_account
        ask(self.visited, new=True)
        stop = self.review_account(rows[1][0], "accept")["memory_id"]
        self.recall(stop, 1, True)
        start = self.review_account(rows[0][0], "accept")["memory_id"]
        ask(self.visited, new=True)
        self.recall(start, 1, True)
        chain = [(start, 1, self.seen), (stop, 1, self.returned)]
        ask("今天总算进了那家旧书店。", chain, new=True)
        old = self.last_context()
        from aetheria_m0 import history
        self.recall(start, 1, False)
        for dispatch in (False, True):
            self.assertFalse(history.snapshot_live(self.store, self.other, old, dispatch=dispatch))
        ask(self.visited, new=True)
        self.recall(start, 1, True)
        self.assertFalse(history.snapshot_live(self.store, self.other, old))
        ask(self.visited, chain, new=True)
        with self.assertRaises(Rejected):
            self.review_account(stop, "correct", content=self.returned.replace("旧书店", "茶馆"))
        revised = self.returned.replace("站", "等")
        self.review_account(stop, "correct", content=revised)
        ask(self.visited, new=True)
        self.recall(stop, 2, True)
        ask(self.visited, [chain[0], (stop, 2, revised)], new=True)
        self.recall(stop, 2, False)
        ask("刚才我在那做什么？")
        self.assertFalse(self.last_context()["cognitive_manifest"]["included_refs"]["conversation"][0]["assistant_included"])
        ask(self.visited, new=True)

    async def test_return_rejects_another_actor(self):
        await self.interrupted_visit(self.seen, "同事刚从那家旧书店回来。", self.returned, deny=True)

    async def test_return_rejects_another_visit(self):
        await self.interrupted_visit(self.seen, "后来我又去了那家旧书店，这次我进去了。", self.returned, deny=True)

    async def test_return_rejects_duplicate_sighting(self):
        await self.interrupted_visit(self.seen, self.seen, self.returned, deny=True)

    async def test_return_rejects_mixed_aside(self):
        await self.interrupted_visit(self.seen, "程序又报错了。小陈也去过。", self.returned, deny=True)

    async def test_return_rejects_mismatched_place(self):
        await self.interrupted_visit(self.seen, self.break_text, self.returned.replace("旧书店", "花店"), deny=True)

    async def test_return_rejects_generic_place(self):
        await self.interrupted_visit(self.seen, self.break_text, self.returned.replace("旧书店", "店"), deny=True)

    async def test_return_rejects_bare_continuation(self):
        await self.interrupted_visit(self.seen, self.break_text, "我没进去，只在门口站了会儿。", deny=True)

    async def test_return_rejects_stale_parent(self):
        await self.interrupted_visit(self.seen, self.break_text, self.returned, deny=True, stale=True)

    def test_return_projects_only_matching_owner_turns_without_a_library(self):
        for line in (self.seen, self.break_text, "水开了。", self.returned, self.visited):
            self.ask_account(line)
            if line in (self.returned, self.visited):
                entries = self.last_context()["cognitive_manifest"]["included_refs"]["conversation"]
                expected = [self.seen] if line == self.returned else [self.seen, self.returned]
                self.assertEqual([self.store.db.execute("SELECT content FROM conversation_history WHERE seq=?",
                                                        (r["history_seq"],)).fetchone()[0] for r in entries], expected)
                self.assertFalse(any(r["assistant_included"] for r in entries))

    async def test_return_incomplete_local_visit_blocks_older_library_match(self):
        await self.visit_pair(self.seen)
        self.ask_account(self.seen, new=True)
        self.ask_account("小夏也去了那家旧书店。")
        self.ask_account(self.returned)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account(self.visited)
        self.assertEqual(self.last_context()["included_turns"], 0)

    def test_return_action_does_not_send_local_feelings(self):
        for line in (self.seen, self.break_text, self.returned,
                     "嗯，跟怀念没什么关系。就是没想到它还开着。", self.visited):
            self.ask_account(line)
        entries = self.last_context()["cognitive_manifest"]["included_refs"]["conversation"]
        self.assertEqual([self.store.db.execute("SELECT content FROM conversation_history WHERE seq=?",
                                                (r["history_seq"],)).fetchone()[0] for r in entries],
                         [self.seen, self.returned])

    async def test_return_cannot_skip_an_undiscovered_turn(self):
        await self.narrative(self.seen)
        source(self.store, self.scope, new_id(), "嗯。")
        await self.reject_visit_fragment(self.returned)

    async def test_return_cannot_span_a_reissued_grant(self):
        await self.narrative(self.seen)
        self.grant(maximum=5)
        await self.reject_visit_fragment(self.returned)

    async def test_return_cannot_span_a_different_session(self):
        await self.narrative(self.seen)
        self.next_source_room()
        await self.reject_visit_fragment(self.returned)

    async def test_return_cannot_span_a_long_gap(self):
        await self.narrative(self.seen)
        self.now += 20 * 60_000
        await self.reject_visit_fragment(self.returned)

    def test_return_discovery_rule_requires_renewal(self):
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-16"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")

    def test_visit_requires_renewed_discovery(self):
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-15"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")

    def test_physical_use_requires_review_of_the_previous_discovery_grant(self):
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-14"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")
        self.driver.tick()
        self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))
        self.assertFalse(self.sent)

    def test_new_scene_result_requires_a_new_discovery_review(self):
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-13"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")
        self.driver.tick()
        self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))
        self.assertFalse(self.sent)

    async def test_sharing_uses_a_named_repair_only_with_the_same_result(self):
        source = "我留着那台旧风扇，是因为妹妹修好了开关，用着不卡。"
        one, = await self.narrative(source)
        start = "桌上那台旧风扇又用上了。"
        follow = "妹妹当时修的开关还真好。"
        self.ask_account(start, new=True)
        self.ask_account(follow, one)
        self.assertEqual(self.last_context()["included_turns"], 1)
        for wrong in ("妹妹当时修的开关还真松。", "妹妹当时修的电源还真好。", "妹妹当时修的关还真好。"):
            self.ask_account(start, new=True)
            self.ask_account(wrong)
        self.ask_account("听说" + start, new=True)
        self.ask_account(follow)
        self.ask_account("我为什么留着那台旧风扇？", one, new=True)

    async def test_sharing_short_part_needs_the_parent_object_and_actual_result(self):
        source = "我留着那把木椅，是因为爷爷加高了椅背，坐着不滑。"
        one, = await self.narrative(source)
        self.ask_account("那把木椅又用上了。", new=True)
        self.ask_account("爷爷以前加的背还挺高。", one)
        self.ask_account("那把木椅又用上了。", new=True)
        self.ask_account("爷爷以前加的背还挺宽。")

    async def test_sharing_two_owner_cues_match_one_approved_reason(self):
        one, other = await self.narrative(
            "那张旧照片我还留着，是因为背面有姑姑写的字迹。",
            "我留着那张旧明信片，是因为背面有姑姑写的字迹。")
        self.ask_account("今天又翻到那张照片了。", new=True)
        self.ask_account("姑姑当年写的字还真挺清楚。")
        self.ask_account("今天又翻到那张照片了。", new=True)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("姑姑当年写的字迹还真挺清楚。", one)
        refs = self.last_context()["cognitive_manifest"]["included_refs"]
        self.assertFalse(refs["conversation"][0]["assistant_included"])
        self.assertEqual(self.last_context()["included_turns"], 1)
        self.ask_account("刚才程序又报错了。")
        self.ask_account("说回来，那个字我还是认不全。")
        self.ask_account("刚才又找到了那张旧明信片。", new=True)
        self.ask_account("我为什么还留着它？", other)
        self.ask_account("我为什么还留着它？", new=True)

    async def test_sharing_abbreviation_needs_a_second_cue_in_the_use_clause(self):
        one, = await self.narrative("我留着那本旧相册，是因为里面有哥哥写的歌谱，学歌方便。")
        self.ask_account("今天又翻到那本相册了。", new=True)
        self.ask_account("哥哥当时写的歌还挺好听。", one)

    async def test_sharing_missing_competing_or_stale_cues_do_not_search_by_actor(self):
        source = "我留着那枚旧印章，是因为上面有叔叔刻的字。"
        one, = await self.narrative(source)
        start = "今天又找到了那枚印章。"
        follow = "叔叔当时刻的字还挺好看。"
        self.ask_account(follow, new=True)
        for opener in ("只看本条。" + start, "他说" + start, "如果" + start, "今天又找到了那枚徽章。"):
            self.ask_account(opener, new=True)
            self.ask_account(follow)
        for detail in ("伯伯当时刻的字还挺好看。", "只看本条。" + follow, "听说" + follow, "叔叔刻的画还挺好看。"):
            self.ask_account(start, new=True)
            self.ask_account(detail)
        self.ask_account(start, new=True)
        self.now += 600001
        self.ask_account(follow)
        self.ask_account(start, new=True)
        self.ask_account(follow, one)
        self.next_source_room()
        cid = await self.progress(source.replace("旧印章", "印章"))
        self.review_account(cid, "accept")
        self.ask_account(start, new=True)
        self.ask_account(follow)

    async def test_sharing_rechecks_receipts_and_correction_before_using_either_turn(self):
        from aetheria_m0 import history
        source = "我留着那块旧木板，是因为上面有弟弟刻的花纹。"
        start = "今天又翻到那块旧木板了。"
        follow = "弟弟当年刻的花纹还真细。"
        await self.narrative()
        cid = await self.progress(source)

        def pair(expected=None):
            self.ask_account(start, new=True)
            self.ask_account(follow, expected)
            return self.last_context()

        pair()
        mid = self.review_account(cid, "accept")["memory_id"]
        pair()
        self.recall(mid, 1, True)
        saved = pair((mid, 1, source))
        self.assertTrue(history.snapshot_live(self.store, self.other, saved, dispatch=True))
        self.ask_account("刚才说到哪儿了？")
        indirect = self.last_context()
        self.recall(mid, 1, False)
        for snap in (saved, indirect):
            self.assertFalse(history.snapshot_live(self.store, self.other, snap, dispatch=True))
        pair()
        self.recall(mid, 1, True)
        self.assertFalse(history.snapshot_live(self.store, self.other, saved, dispatch=True))
        revised = source.replace("上面", "背面")
        self.review_account(mid, "correct", content=revised)
        pair()
        self.recall(mid, 2, True)
        saved = pair((mid, 2, revised))
        self.review_account(mid, "forget", 2)
        self.assertFalse(history.snapshot_live(self.store, self.other, saved))
        pair()

    async def test_occasion_kept_reason_rechecks_exact_owner_quote_for_a_suggested_motive(self):
        from aetheria_m0 import history
        one, other = await self.narrative(
            "那张旧照片我还留着，是因为背面有爸爸画的路线，找路方便。",
            "我留着那张新照片，是因为背面有一张小地图。")
        original = "我为什么还留着那张旧照片？"
        why = "是不是拿它纪念我爸爸？"
        self.ask_account(why, new=True)
        self.ask_account(original, one, new=True)
        self.ask_account(why, one)
        saved = self.last_context()
        self.assertEqual(saved["included_turns"], 0)
        self.assertTrue(history.snapshot_live(self.store, self.other, saved, dispatch=True))
        self.ask_account(original, one, new=True)
        self.ask_account("只看本条。" + why)
        self.ask_account(original, one, new=True)
        self.ask_account("外面下雨了。")
        self.ask_account(why)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account(original, one, new=True)
        self.now += 601_000
        self.ask_account(why)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account(original, one, new=True)
        self.recall(one[0], 1, False)
        self.assertFalse(history.snapshot_live(self.store, self.other, saved, dispatch=True))
        self.ask_account(why)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("我为什么还留着那张新照片？", other, new=True)


    async def test_occasion_item_pronoun_keeps_oral_reasons_but_not_an_ambiguous_memory(self):
        direct = "我留着那张旧车票，是因为背面画着路线。"
        note, two = await self.narrative(direct,
            "我还留着那支旧钢笔，是因为它写字顺手。姐姐改的那个笔帽我确实挺喜欢。")
        question = "我为什么还留着它？"
        self.ask_account("我为什么还留着那张旧车票？", note, new=True)
        self.ask_account(question, note)
        self.ask_account("我为什么还留着那支旧钢笔？", two, new=True)
        self.ask_account(question)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account(direct, new=True)
        self.ask_account(question)
        self.assertEqual(self.last_context()["included_turns"], 1)


    async def test_occasion_direct_oral_explanation_does_not_need_a_memory(self):
        await self.narrative("那次市集，我没去，因为下雨了。")
        self.ask_account("那次茶会，我没去，因为要接站。", new=True)
        self.ask_account("那后来怎么没去呢？")
        self.assertEqual(self.last_context()["included_turns"], 1)
        self.ask_account("那次晚会，我为什么没去？")
        self.assertEqual(self.last_context()["included_turns"], 0)


    async def test_occasion_distinct_editions_in_the_reason_cannot_identify_one_event(self):
        await self.narrative("那次展销会，我想去，是因为春季场有装订体验。",
                             "那次展销会，我最后没去，是因为秋季场那天我要值班。")
        self.ask_account("那次展销会，我一开始为什么想去，后来又为什么没去？", new=True)
        self.ask_account("那次展销会，我当时为什么想去？", new=True)
        self.ask_account("那后来怎么没去呢？")
        self.ask_account("秋天那次展销会，我后来为什么没去？", new=True)


    async def test_occasion_matching_seasons_only_even_with_one_quote_per_phase(self):
        first, other, end = await self.narrative(
            "春天那次茶会，我本来想看看有没有人带自己做的点心来。",
            "秋天那次茶会，我最后没去，是因为要值班。",
            "春天那场茶会，我后来没去，因为得去接人。")
        pair = "那次茶会，我一开始为什么想去，后来又为什么没去？"
        self.ask_account("春天" + pair, [first, end], new=True)
        # The named autumn absence is independently answerable. No
        # purpose can be imported from the matching spring event.
        self.ask_account("秋天" + pair, other, new=True)
        self.ask_account(pair, new=True)
        self.ask_account("秋天那回茶会，我后来为什么没去？", other, new=True)
        self.ask_account("春季那次茶会，我当时为什么想去？", first, new=True)
        self.ask_account("那后来怎么没去呢？", end)
        self.recall(end[0], 1, False)
        self.ask_account("那次茶会，我后来为什么没去？", new=True)
        self.ask_account("春天那次茶会，我后来为什么没去？", new=True)
        self.ask_account("只看本条。秋天那次茶会，我后来为什么没去？", new=True)


    async def test_elliptical_phase_requires_live_conversation_focus(self):
        want, miss, other = await self.narrative(
            "春天那场画展，我想去，是因为想看素描。",
            "春天那场画展，我没去，因为得去接同事。",
            "冬天那场画展，我没去，因为要出差。")
        opening = "春天那场画展，当初为什么想去？"
        again = "后来怎么没去？"
        self.ask_account(again, new=True)
        self.ask_account(opening, want, new=True)
        self.ask_account(again, miss)
        self.ask_account("我去开个门。")
        self.ask_account("说回来，当初为什么想去？", want)
        self.ask_account("只看本条。后来怎么没去？")
        self.ask_account(again)
        self.ask_account(opening, want, new=True)
        self.ask_account("你看过另一个地方的展览吗？")
        self.ask_account(again)
        self.ask_account(opening, want, new=True)
        self.recall(want[0], 1, False)
        self.ask_account(again)
        self.ask_account("春天那场画展，后来怎么没去？", miss, new=True)
        self.ask_account("上次那件事，当初为什么想去？")
        self.ask_account("冬天那场画展，后来怎么没去？", other, new=True)

    async def test_implicit_return_only_across_connected_interruptions(self):
        want, miss, other = await self.narrative(
            "春天那场画展，我想去，是因为想看版画。",
            "春天那场画展，我没去，因为得去接同学。",
            "冬天那场画展，我没去，因为要出差。")
        for barrier in (None, "小宋说他去跑步了。", "只看本条。我去开个门。", "revoke"):
            self.ask_account("春天那场画展，后来怎么没去？", miss, new=True)
            for aside in ("刚洗完手。", "我去开个门。" if barrier in (None, "revoke") else barrier,
                          "我去倒杯水。", "刚换好衣服。"):
                self.ask_account(aside)
            if barrier == "revoke":
                self.recall(miss[0], 1, False)
            self.ask_account("当初为什么想去？", *([] if barrier else [want]))

    async def test_explicit_return_requires_one_continuous_edition(self):
        want, miss, other = await self.narrative(
            "春天那场画展，我想去，是因为想看版画。",
            "春天那场画展，我没去，因为得去接同学。",
            "冬天那场画展，我没去，因为要出差。")
        opening = "春天那场画展，后来怎么没去？"
        again = "说回来，当初为什么想去？"
        self.ask_account(opening, miss, new=True)
        for remark in ("刚洗完手，袖子湿了，我得换件衣服。", "刚换好衣服。", "我去倒杯水。", "我去开个门。"):
            self.ask_account(remark)
        self.ask_account(again, want)
        self.assertEqual(self.last_context()["included_turns"], 0)
        for barrier in ("刚说起另一场演出。", "我还想去滑雪。", "只看本条。刚忙完。", "他去外地了。"):
            self.ask_account(opening, miss, new=True)
            self.ask_account(barrier)
            self.ask_account(again)
        self.ask_account(opening, miss, new=True)
        self.ask_account("刚洗完衣服。")
        self.recall(miss[0], 1, False)
        self.ask_account(again)

    async def test_return_to_one_edition_after_two_breaks(self):
        want, miss, other = await self.narrative(
            "秋天那场影展，我想去，是因为想看动画。",
            "秋天那场影展，我没去，因为得去接妹妹。",
            "冬天那场影展，我没去，因为要值班。")
        start = "秋天那场影展，我当初为什么想去？"
        again = "上次那件事，后来为什么没去？当初为什么想去？"
        self.ask_account(again, new=True)
        self.ask_account(start, want, new=True)
        self.ask_account("我去倒杯水。")
        self.ask_account("我去开个门。")
        self.ask_account(again, [want, miss])
        self.recall(miss[0], 1, False)
        self.ask_account(again)
        self.ask_account(start, want, new=True)
        self.ask_account(again, want)
        self.ask_account("我去另一场影展了。")
        self.ask_account(again)
        self.ask_account(start, want, new=True)
        self.now += 601_000
        self.ask_account(again)

    async def test_explicit_phase_questions_survive_only_on_their_own_grants(self):
        from aetheria_m0 import history
        purpose, absence, other = await self.narrative(
            "夏天那场戏剧节，我想去，是因为想看布景。",
            "夏天那场戏剧节，我没去，因为要开会。",
            "秋天那场戏剧节，我没去，因为值班。")
        q = "夏天那场戏剧节，我原本为什么想去，后来怎么没去？"
        self.ask_account(q, [purpose, absence], new=True)
        both = self.last_context()
        self.recall(absence[0], 1, False)
        self.assertFalse(history.snapshot_live(self.store, self.other, both, dispatch=True))
        self.ask_account(q, purpose)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account(q, purpose, new=True)
        single = self.last_context()
        self.assertTrue(history.snapshot_live(self.store, self.other, single, dispatch=True))
        reverse = "夏天那场戏剧节，我后来为什么没去？我当初为什么想去？"
        self.ask_account(reverse, purpose, new=True)
        self.ask_account(reverse.replace("我当初", "秋天那场戏剧节，我当初"), new=True)
        self.ask_account("只看本条。" + q, new=True)
        self.ask_account(q[2:], new=True)
        self.recall(purpose[0], 1, False)
        self.ask_account(q, new=True)
        self.recall(absence[0], 1, True)
        self.ask_account(q, absence, new=True)
        replacement = "夏天那场戏剧节，我没去，因为要接站。"
        self.review_account(absence[0], "correct", content=replacement)
        self.ask_account(q, new=True)
        self.recall(absence[0], 2, True)
        self.ask_account(q, (absence[0], 2, replacement), new=True)
        self.review_account(absence[0], "forget", version=2)
        self.ask_account(q, new=True)
        self.recall(purpose[0], 1, True)
        self.ask_account(q, purpose, new=True)

    async def test_occasion_plain_label_is_not_a_third_edition(self):
        unnamed, other = await self.narrative(
            "那次集市，我最后没去，因为临时要开会。", "春天那次集市，我当时想去，是因为想找同学。")
        question = "那次集市，我后来为什么没去？"
        self.ask_account(question, new=True)
        self.ask_account("我当时为什么想去？", new=True)
        self.ask_account("春天那次集市，我后来为什么没去？", new=True)
        self.recall(other[0], 1, False)
        self.ask_account(question, new=True)
        self.review_account(other[0], "forget")
        self.ask_account(question, unnamed, new=True)


    async def test_occasion_clarify_an_edition_then_switch_without_reusing_the_answer(self):
        first, end, other = await self.narrative(
            "春天那次集市，我想去，是因为想找旧唱片。", "春天那次集市，我后来没去，因为下雨了。",
            "秋天那次集市，我没去，因为要开会。")
        initial = "那次集市，我当时为什么想去？"
        self.ask_account(initial, new=True)
        self.ask_account("春天那次。", first)
        self.assertEqual(self.last_context()["included_turns"], 1)
        self.ask_account("那后来怎么没去呢？", end)
        self.ask_account("那秋天那次呢？", other)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("那我当初为什么想去来着？")
        self.ask_account("那秋天那次呢？", new=True)
        self.ask_account(initial, new=True)
        self.now += 601_000
        self.ask_account("春天那次。")
        self.ask_account("只看本条。" + initial, new=True)
        self.ask_account("春天那次。")


    async def test_occasion_switch_immediately_after_clarifying_and_repeat(self):
        first, last = await self.narrative(
            "春天那场茶会，我后来没去，因为要开会。", "秋天那场茶会，我后来没去，因为停电了。")
        question = "那次茶会，我后来为什么没去？"
        self.ask_account(question, new=True)
        self.ask_account("春天那次。", first)
        self.ask_account("那秋天那次呢？", last)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("那春天那场呢？", first)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.recall(last[0], 1, False)
        self.ask_account("那秋天那次呢？")
        self.ask_account("那春天那场呢？")

    async def test_occasion_switched_pair_keeps_both_questions_and_requires_both_records(self):
        a, b, c, d = await self.narrative(
            "春天那场茶会，我想去，是因为想找同学。", "春天那场茶会，我后来没去，因为要开会。",
            "秋天那场茶会，我想去，是因为想看看茶具。", "秋天那场茶会，我后来没去，因为停电了。")
        question = "那次茶会，我当初为什么想去，后来为什么没去？"
        self.ask_account(question, new=True)
        self.ask_account("春天那次。", [a, b])
        self.ask_account("那秋天那次呢？", [c, d])
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.recall(a[0], 1, False)
        self.ask_account("那春天那次呢？")
        self.ask_account(question, new=True)
        self.ask_account("秋天那次。", [c, d])
        self.now += 601_000
        self.ask_account("那春天那次呢？")

    async def test_occasion_kept_object_carries_the_whole_reason_only_for_that_object(self):
        note, other = await self.narrative(
            "我还留着那张旧车票，是因为背面画着路线，找路方便。姐姐画的那幅画我确实挺喜欢。",
            "我留着那张新车票，是因为背面有一张小地图。")
        self.ask_account("我为什么还留着那张旧车票？", note, new=True)
        self.ask_account("那张新车票，我为什么留着？", other)
        self.assertEqual(self.last_context()["included_turns"], 0)
        for question in ("我喜欢什么画？", "是不是因为舍不得？", "我为什么还留着它？",
                         "我为什么留着那张车票？", "我为什么留着那本旧车票？",
                         "她为什么留着那张旧车票？", "只看本条。我为什么还留着那张旧车票？"):
            self.ask_account(question, new=True)
        self.recall(note[0], 1, False)
        self.ask_account("我为什么还留着那张旧车票？", new=True)


    async def test_occasion_item_clarification_only_answers_the_prior_question(self):
        from aetheria_m0 import progress_event
        self.assertIsNone(progress_event.lookup("小陈那个。"))
        small, other = await self.narrative("我留着那截红铅笔，是因为它用起来顺手。",
                                            "我留着那支绘图笔，是因为它不会漏墨。")
        question = "我干嘛还留着那支笔来着？"
        self.ask_account("红铅笔那截。", new=True)
        self.ask_account(question, new=True)
        self.ask_account("红铅笔那截。", small)
        self.ask_account("我为什么留着那张票？", new=True)
        self.ask_account("红铅笔那截。")
        self.ask_account(question, new=True)
        self.now += 601_000
        self.ask_account("绘图笔那支。")
        self.ask_account("只看本条。" + question, new=True)
        self.ask_account("绘图笔那支。")


    def test_object_syntax_requires_review_of_the_previous_grant(self):
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-12"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")

    def test_new_occasion_syntax_requires_a_new_discovery_review(self):
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-8"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")

    async def test_occasion_never_borrows_a_different_arrangement(self):
        first, purpose = await self.narrative(self.promise, "那次集市，" + self.purpose)
        self.ask_account("小陈那场，我还得赶过去吗？", first, new=True)
        self.ask_account(self.motive_question)
        self.ask_account("那次集市，我当时想去看什么？", purpose)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("那次集市，我当时想去看什么？", purpose, new=True)
        self.ask_account("我当时觉得遗憾吗？")
        self.ask_account("我那天想去看什么？", purpose, new=True)

    async def test_pronoun_clarification_keeps_an_optional_wish_but_not_a_second_story(self):
        _, release = await self.narrative(self.promise, self.confirmed)
        clarify = "就是演示那场。"
        self.ask_account("他都这么说了，我就留下了。其实我还挺想去看看的。", new=True)
        self.ask_account(clarify, release)
        self.ask_account("他都这么说了，我就留下了。后来她又说不用去了。", new=True)
        self.ask_account(clarify)
        self.ask_account("只看本条。他都这么说了，我就留下了。", new=True)
        self.ask_account(clarify)

    def last_context(self):
        op = self.store.db.execute("SELECT operation FROM conversation_turns ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        return self.store.context_for_turn(op)[1]

    async def test_pronoun_cannot_pick_the_last_of_two_speakers(self):
        _, release, other = await self.narrative(
            self.promise, self.confirmed, self.promise.replace("另一场演示", "野餐").replace("小陈", "小周"))
        self.ask_account("小陈那场，我还得赶过去吗？", release, new=True)
        self.ask_account("小周那场，我还得赶过去吗？", other)
        self.ask_account("他都这么说了，我就留下了。")
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account("你觉得我说的是谁？")
        self.assertEqual(self.last_context()["included_turns"], 1)

        self.ask_account("还是说小陈那件事。", release)
        self.assertEqual(self.last_context()["included_turns"], 2)
        self.ask_account("他当时怎么说的？", release)
        self.assertEqual(self.last_context()["included_turns"], 3)
        self.ask_account("她这么一说，我才决定留下。", new=True)
        self.ask_account("就是演示那场。", release)
        self.ask_account("就是演示那场。", new=True)
        self.ask_account("朋友说他都这么说了，我就留下了。", new=True)
        self.ask_account("还是说小陈那件事。")

    async def test_pronoun_history_requires_a_live_uncontested_speaker(self):
        from aetheria_m0.conversation import RESET
        from m0.tests.context_reset_integration import confirmation
        _, release = await self.narrative(self.promise, self.confirmed)
        who, back = "当时是谁让我不用去了？", "对了，刚才那件事，他都这么说了，我就留下了。"
        self.ask_account(who, release, new=True)
        self.ask_account("我去倒杯水。")
        self.ask_account(back)
        self.assertEqual(self.last_context()["included_turns"], 2)
        self.now += 601_000
        self.ask_account(back)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account(who, release, new=True)
        self.ask_account("小方也说不用跑这一趟了。")
        self.ask_account(back)
        self.assertEqual(self.last_context()["included_turns"], 0)
        self.ask_account(self.confirmed, new=True)
        self.ask_account(back)
        self.assertEqual(self.last_context()["included_turns"], 1)
        self.core.domain_command(RESET, confirmation(self.store.conversations.reset_preview(self.other), new_id()))
        self.ask_account(back)
        self.assertEqual(self.last_context()["included_turns"], 0)

    async def test_sharing_next_question_resolves_the_activity_without_restoring_the_previous_one(self):
        first, release, other = await self.narrative(
            self.promise, self.confirmed, self.promise.replace("另一场演示", "聚餐").replace("小陈", "小周"))
        self.ask_account("小周那场，我还得赶过去吗？", other, new=True)
        self.ask_account(self.decision, release)
        self.ask_account("你还记得我想去哪儿看吗？", first)
        self.assertEqual(self.last_context()["included_turns"], 1)
        self.ask_account("噢。")
        self.assertEqual(self.last_context()["included_turns"], 2)
        self.ask_account("你还记得我想去哪儿看吗？", new=True)

    async def test_sharing_isolates_the_previous_arrangement_in_the_same_room(self):
        _, release, other = await self.narrative(
            self.promise, self.confirmed, self.promise.replace("另一场演示", "野餐").replace("小陈", "小周"))
        self.ask_account("小周那场，我还得赶过去吗？", other, new=True)
        self.ask_account(self.decision, release)
        def snapshot():
            op = self.store.db.execute("SELECT operation FROM conversation_turns ORDER BY rowid DESC LIMIT 1").fetchone()[0]
            return self.store.context_for_turn(op)[1]
        self.assertEqual(snapshot()["included_turns"], 0)
        self.assertEqual(snapshot()["cognitive_manifest"]["excluded_reasons"]["conversation"]["different_arrangement"], 1)
        self.ask_account("谁说已经交接了？", release)
        self.assertEqual(snapshot()["included_turns"], 1)
        self.ask_account("小周那场，我还得赶过去吗？", other)
        self.assertEqual(snapshot()["included_turns"], 0)

    async def test_duty_reason_is_not_an_outcome(self):
        first, released, choice = await self.narrative(self.promise, self.confirmed, self.decision)
        ask = self.ask_account
        ask("我是本来就不想去吗？", choice, new=True)
        ask("我最后去了没？", choice)
        ask("我为什么改了主意？", [released, choice], new=True)
        self.next_source_room()
        mid = self.review_account(await self.progress(self.result), "accept")["memory_id"]
        self.recall(mid, 1, True)
        final = mid, 1, self.result
        ask("那最后呢？", final, new=True)
        ask("我那天做了什么？", final, new=True)
        ask("我为什么改了主意？", [released, choice], new=True)
        ask("谁说已经交接了？", released)
        ask("我现在还需要去帮忙吗？", released, new=True)
        self.recall(first[0], 1, False)
        ask("我为什么改了主意？", new=True)

    async def test_duty_handover_alone_and_correction(self):
        handover = "小陈亲口跟我说，小林已完成交接了。"
        first, consent = await self.narrative(self.promise, handover)
        self.ask_account(self.duty_query, [first, consent], new=True)
        correction = "刚才我说错了，小陈只说小林到了，没说已经接手。"
        self.review_account(consent[0], "correct", content=correction)
        self.ask_account(self.duty_query, new=True)
        self.recall(consent[0], 2, True)
        self.ask_account(self.duty_query, [first, (consent[0], 2, correction)], new=True)
        self.review_account(consent[0], "forget", 2)
        self.ask_account(self.duty_query)

    async def test_duty_again_is_a_request(self):
        reopened = "后来小林临时有事走了，小陈又来问我能不能过去。"
        first, old, new = await self.narrative(self.promise, self.confirmed, reopened)
        self.ask_account(self.duty_query, [old, new], new=True)
        self.ask_account("我答应了吗？", [old, new], new=True)
        self.ask_account("一开始我答应了吗？", first, new=True)
        self.ask_account("当时是谁让我不用去了？", old, new=True)

    async def test_duty_similar_events_need_clarification(self):
        other = self.promise.replace("另一场演示", "展览").replace("小陈", "小周")
        first, second = await self.narrative(self.promise, other)
        self.ask_account(self.duty_query, new=True)
        self.ask_account("就是小周那场。", second)
        self.ask_account("小陈那场，我还得赶过去吗？", first, new=True)
        self.next_source_room()
        mid = self.review_account(await self.progress(other.replace("小周", "小陈")), "accept")["memory_id"]
        self.recall(mid, 1, True)
        self.ask_account("小陈那场，我还得赶过去吗？", new=True)
        self.recall(mid, 1, False)
        self.ask_account("小陈那场，我还得赶过去吗？", new=True)

    async def test_duty_sequence_alone_never_supplies_reason(self):
        _, released, final = await self.narrative(self.promise, self.confirmed, self.result)
        self.ask_account("我为什么改了主意？", new=True)
        self.ask_account("我最后去了没？", final, new=True)
        self.ask_account("我现在还需要去帮忙吗？", released, new=True)

    def test_duty_no_attribution_by_proximity(self):
        from aetheria_m0 import progress_event
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-7"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")
        for text in (self.promise, self.offer, self.arrival, self.confirmed, self.decision, self.result):
            for prefix in ("你建议", "假如", "听说", "我朋友说", "有人猜", "据说"):
                self.assertIsNone(progress_event.parse(prefix + text))
        for text in ("小林说小陈已经同意。", "小陈那场，小林说小陈已经同意我不用去了。",
                     "小陈刚跟我确认过，小陈已经接手了，让我不用再赶过去了。",
                     "小陈那场，小林说他愿意替我，可我还没跟小周说。"):
            self.assertIsNone(progress_event.parse(text))

    async def test_duty_budget_does_not_drop_only_the_change(self):
        from aetheria_m0.cognitive import LiveMemoryContextRequest, LiveMemoryBudgetProfile
        await self.narrative(self.promise, self.offer)
        def prepare(budget):
            return self.store.cognitive.build_live_memory(LiveMemoryContextRequest(
                self.other, self.duty_query, self.core.effective_recipient, self.core.live.snapshot(), budget))
        full = prepare(LiveMemoryBudgetProfile())
        self.assertEqual(len(full.document["memory"]), 2)
        tight = prepare(LiveMemoryBudgetProfile(maximum=full.metadata["estimated_tokens"] - 1))
        self.assertNotIn("memory", tight.document)
        self.assertEqual(tight.manifest["memory_versions"], [])

    async def test_duty_ambiguous_helper_and_unrelated_outcome(self):
        other = self.promise.replace("另一场演示", "展览").replace("小陈", "小周")
        await self.narrative(self.promise, self.offer, other, self.offer.replace("小陈", "小周"), self.arrival)
        self.ask_account("小陈那场，我还得赶过去吗？", new=True)
        self.ask_account("小周那场，谁说已经交接了？", new=True)

    async def test_duty_previous_narrative_topics(self):
        start = "骑行改期了。阿宁说她去问租车，我还在犹豫。"
        update = "阿宁那次，车终于租到了。我有点不想去了。"
        result = "阿宁那次，最后她们自己去了。我在家把相册整理好了。"
        first, second, end = await self.narrative(start, update, result)
        self.ask_account("谁说要去问租车？", first, new=True)
        self.ask_account("车怎么样了？", second, new=True)
        self.ask_account("所以我已经决定不去了？", second)
        self.ask_account("阿宁那次后来怎么样了？", end, new=True)
        self.ask_account("我之前想去吗？", second)
        self.ask_account("我那天做了什么？", end)

    async def test_duty_does_not_infer_that_other_people_agreed(self):
        await self.narrative(self.promise, self.offer)
        self.ask_account("如果我为什么改了主意？", new=True)
        self.ask_account("小林说小陈已经同意了。", new=True)
        self.ask_account("你建议我不去了吗？", new=True)
        self.ask_account("我为什么改了主意？", new=True)

    async def test_narrative_parallel_facts_and_permissions(self):
        from aetheria_m0 import history
        first, intent, other = await self.narrative(self.plan_text, self.intent_text, self.other_text)
        ask = self.ask_account
        ask("谁说要去问场地？", first)
        ask("那时我答应了吗？", first)
        ask("场地怎么样了？", intent, new=True)
        ask("所以我已经决定不去了？", intent)
        ask("另一场演示，我答应了吗？", other, new=True)
        ask("那小周那场呢？", intent)
        self.next_source_room()
        pending = await self.progress(self.final_text)
        q = "小周那场后来怎么样了？"
        ask(q, intent, new=True)
        mid = self.review_account(pending, "accept")["memory_id"]
        ask(q, new=True)
        self.recall(mid, 1, True)
        last = mid, 1, self.final_text
        ask(q, last, new=True)
        op = self.store.db.execute("SELECT operation FROM conversation_turns ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        context = self.store.context_for_turn(op)
        ref, = context[1]["cognitive_manifest"]["included_refs"]["memory"]
        self.assertEqual([r["memory_id"] for r in ref["progress_sources"]], [first[0], intent[0]])
        ask("我最后去了没？", last)
        ask("我那天做了什么？", last)
        ask("另一场呢？", other)
        ask("那小周那场呢？", last)
        ask("那场地呢？", intent)
        ask("只看本条。" + q)
        ask("小周那场，我之前想去吗？", intent, new=True)
        self.assertTrue(history.snapshot_live(self.store, *context))
        self.recall(intent[0], 1, False)
        self.assertFalse(history.snapshot_live(self.store, *context, dispatch=True))
        ask(q, new=True)
        ask("另一场演示后来怎么样了？", other, new=True)
        self.recall(intent[0], 1, True)
        self.recall(first[0], 1, False)
        ask(q, new=True)
        self.recall(first[0], 1, True)
        self.assertFalse(history.snapshot_live(self.store, *context))
        self.review_account(first[0], "correct", content=self.plan_text.replace("小周", "小林"))
        ask("谁说要去问场地？", new=True)
        self.recall(first[0], 2, True)
        ask("谁说要去问场地？", (first[0], 2, self.plan_text.replace("小周", "小林")), new=True)
        ask(q, new=True)
        self.review_account(first[0], "forget", 2)
        ask("谁说要去问场地？", new=True)
        self.assertEqual(self.sent, [self.plan_text, self.intent_text, self.other_text, self.final_text])

    async def test_narrative_change_of_mind_and_conflict(self):
        change = "小周那场，后来我又改主意，还是去了。"
        first, intent, actual = await self.narrative(self.plan_text, self.intent_text, change)
        self.ask_account("小周那场，我最后去了没？", actual)
        self.ask_account("我之前想去吗？", intent)
        self.next_source_room()
        mid = self.review_account(await self.progress(self.final_text), "accept")["memory_id"]
        self.recall(mid, 1, True)
        self.ask_account("小周那场，我最后去了没？", new=True)

    async def test_narrative_ambiguous_origins(self):
        _, duplicate, _ = await self.narrative(self.plan_text, self.plan_text.replace("演示", "演讲"), self.intent_text)
        self.ask_account("小周那场后来怎么样了？")
        self.recall(duplicate[0], 1, False)
        self.ask_account("小周那场后来怎么样了？", new=True)

    async def test_narrative_advice_needs_an_explicit_event(self):
        first, intent, other = await self.narrative(self.plan_text, self.intent_text, self.other_text)
        q = "另一场演示，我现在要不要临时赶过去？"
        self.ask_account(q, other)
        self.ask_account("值得临时赶过去吗？", new=True)
        self.ask_account("如果" + q, new=True)
        self.ask_account("只看本条。" + q, new=True)
        self.ask_account("另一场演示，我还得去吗？", other, new=True)
        self.recall(other[0], 1, False)
        self.ask_account(q, new=True)
        self.ask_account("小周那场，场地怎么样了？", intent, new=True)

    async def test_narrative_planning_is_not_a_decision_or_action(self):
        plan = self.plan_text.replace("还没决定去不去", "打算去")
        choice = "小周那场，最后我决定不去了。"
        first, intent, decision, outcome = await self.narrative(plan, self.intent_text, choice, self.final_text)
        self.ask_account("一开始我答应了吗？", first)
        self.ask_account("我之前想去吗？", intent)
        self.ask_account("我决定不去了吗？", decision)
        self.ask_account("我最后去了没？", outcome)
        self.ask_account("那场地呢？", intent)
        self.ask_account("那我呢？", new=True)
        self.ask_account("那场地呢？", new=True)

    async def test_narrative_later_reluctance_does_not_erase_a_promise(self):
        first, intent = await self.narrative(self.plan_text.replace("还没决定去不去", "答应去"), self.intent_text)
        self.ask_account("小周那场，我答应了吗？", first)
        self.ask_account("我之前想去吗？", intent)
        self.ask_account("我答应了吗？", first)
        self.ask_account("我最后去了没？", intent)
        with self.assertRaisesRegex(Rejected, "followup_topic_unavailable"):
            self.core.proactive.followup_memory(self.scope, 1, first[0], 1, self.now, single=True)

    def test_narrative_limits(self):
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-6"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")
        from aetheria_m0 import progress_event as progress
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-5"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")
        for prefix in ("假如", "听说", "他告诉我", "你建议", "我朋友说", "比如", "或许", "我猜"):
            for s in (self.plan_text, self.intent_text, self.other_text, self.final_text):
                with self.subTest(text=prefix + s):
                    self.assertIsNone(progress.parse(prefix + s))
        for s in ("小周说他去问场地。", "我刚才说错了，去问场地的是小林。", "小周那场，后来我可能去了。",
                  "小周那场，最后他们自己去了。我也去了。"):
            self.assertIsNone(progress.parse(s))

    async def test_explicit_progress_across_rooms_uses_only_requested_account(self):
        from aetheria_m0 import history
        await self.progress_pair()
        self.now += 86400000
        self.next_source_room()
        done = "小周那场，最后一页也补完了。"
        self.chat(self.today, done, "summary")
        cid = await self.progress(done)
        query = "小周那场，现在还剩几页？"
        def fresh(expected=None, text=query):
            self.other = scopes_card(self.store, self.scope.character_id)
            self.chat(expected, text, "summary")
        # Until review, only the independently approved previous report exists.
        fresh(self.today)
        def review(target, action, version=1, **change):
            return self.store.memory.review(self.scope.character_id, target, new_id(),
                                            dict(action=action, expected_version=version, **change))
        mid = review(cid, "accept")["memory_id"]
        fresh()
        self.recall(mid, 1, True)
        current = mid, 1, done
        fresh(current)
        op = self.store.db.execute("SELECT operation FROM conversation_turns ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        receipt = self.store.context_for_turn(op)
        ref, = receipt[1]["cognitive_manifest"]["included_refs"]["memory"]
        self.assertEqual([s["memory_id"] for s in ref["progress_sources"]], [self.yesterday[0], self.today[0]])
        self.chat(self.today, "那昨天呢？", "summary")
        self.chat(self.yesterday, "那前天收工时呢？", "summary")
        self.chat(current, "那现在呢？", "summary")
        self.chat(self.yesterday, "我答应了吗？", "summary")
        self.chat(self.second, "另一场演示那场，还剩几页？", "summary")
        fresh(None, "现在还剩多少？")
        self.chat(current, "就是小周那场。", "summary")
        self.chat(None, "只看本条。" + query)
        self.assertTrue(history.snapshot_live(self.store, *receipt))
        self.recall(self.today[0], 1, False)
        self.assertFalse(history.snapshot_live(self.store, *receipt, dispatch=True))
        fresh()
        self.recall(self.today[0], 1, True)
        self.recall(self.yesterday[0], 1, False)
        fresh()
        self.recall(self.yesterday[0], 1, True)
        self.assertFalse(history.snapshot_live(self.store, *receipt))
        with self.assertRaisesRegex(Rejected, "proposal_unverified"):
            review(mid, "correct", content="小林那场，核对后还剩一页。")
        corrected = "小周那场，核对后还剩一页。"
        review(mid, "correct", content=corrected)
        fresh()
        self.recall(mid, 2, True)
        fresh((mid, 2, corrected))
        self.recall(mid, 2, False)
        fresh()
        self.recall(mid, 2, True)
        review(mid, "forget", 2)
        fresh()
        self.assertEqual(self.sent[-1], done)

    async def test_same_cue_must_not_choose_a_room_by_recency_or_missing_grant(self):
        await self.progress_pair("我还剩五页。小周说明天他去问场地，我没答应去。")
        self.next_source_room()
        cid = await self.progress("小周那场，最后一页也核完了。")
        mid = self.store.memory.review(self.scope.character_id, cid, new_id(),
                                       dict(action="accept", expected_version=1))["memory_id"]
        self.recall(mid, 1, True)
        for enabled in (True, False):
            if not enabled:
                self.recall(self.second[0], 1, False)
            self.chat(None, "小周那场，还剩几页？")
            self.chat(None, "还剩几页？")
            self.chat(None, self.cue)

    async def test_unqualified_completion_cannot_bridge_rooms(self):
        await self.progress_pair()
        self.next_source_room()
        cid = await self.progress("最后一页也改完了。")
        mid = self.store.memory.review(self.scope.character_id, cid, new_id(),
                                       dict(action="accept", expected_version=1))["memory_id"]
        self.recall(mid, 1, True)
        self.chat(None, "还剩几页？")
        self.chat(self.today, self.cue, "summary")

    def test_cross_room_reports_require_unambiguous_statements(self):
        from aetheria_m0 import progress_event
        for text in ("如果小周那场，最后一页也写完了。", "小周那场，最后一页没写完了。",
                     "小周那场，最后一页他写完了。", "朋友说小周那场，还剩一页。",
                     "另一个人那场，打算还剩一页。", "小周那场，最后一页也快写完了。",
                     "小周那场，最后一页也要写完了。", "小周那场，后来又写好一张，还剩一页。"):
            with self.subTest(text=text):
                self.assertIsNone(progress_event.parse(text))

    async def test_linked_completion_silences_existing_invitation_across_rooms(self):
        await self.progress_pair()
        policy = self.core.proactive
        policy.clock = lambda: self.now
        origin = self.scope
        def change(**kw):
            status = policy.status(origin)
            policy.configure(origin, dict(request_key=new_id(), expected_version=status["settings"]["version"],
                                          change=dict(**kw, stamp=status["stamp"])))
        change(enabled=True, frequency="hourly", quiet_start=None, quiet_end=None)
        change(followup_memory=self.second[0], followup_version=1)
        self.next_source_room()
        cid = await self.progress("另一场演示那场，最后一页也写完了。")
        mid = self.store.memory.review(self.scope.character_id, cid, new_id(),
                                       dict(action="accept", expected_version=1))["memory_id"]
        self.assertIsNone(policy.status(origin)["followup"])
        with self.assertRaisesRegex(Rejected, "followup_topic_unavailable"):
            policy.followup_preview(origin, mid, 1)
        policy.delivery("proactive_retire", self.scope, {"surface_id": "local-test"})
        self.scope = origin
        self.now = policy.settings(origin)["next_due"]
        self.presence(self.core)
        policy.tick()
        self.assertIsNone(policy.open_event())
        self.assertEqual(policy.last_reason, "followup_unavailable")

    def test_new_linked_syntax_requires_fresh_discovery_grant(self):
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-4"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")

    async def test_switch_between_named_balances_without_repeating_the_question(self):
        await self.progress_pair()
        self.chat(None, "那小周那场呢？")
        self.chat(self.yesterday, "小周那场，昨天还剩几页？", "summary")
        self.chat(self.second, "另一场演示还剩几页？", "summary")
        self.chat(self.today, "那小周那场呢？", "summary")
        self.chat(self.second, "另一场演示呢？", "summary")
        self.chat(None, "那未知那场呢？")
        self.chat(None, "那小周那场呢？")
        for question in ("我同事问另一场演示还剩几页？", "如果另一场演示还剩几页？",
                         "另一场演示还剩几份？", "只看本条。另一场演示还剩几页？"):
            self.chat(None, question)
        self.chat(self.yesterday, "我答应了吗？", "summary")
        self.chat(None, "那小周那场呢？")

    async def test_three_distinct_rooms_keep_letter_counts_and_correction_separate(self):
        self.start_day_series()
        for mod in ("memory", "memory_retrieval"):
            self.enterContext(patch(f"aetheria_m0.{mod}.now_ms", side_effect=lambda: self.now))
        self.store.cognitive.clock = lambda: self.now
        reports = []
        for text in ("我在整理信笺，还剩四封。", "信笺那批，又理好了两封，还剩两封。", "信笺那批，最后一封也理好了。"):
            self.now += 86400000
            self.next_source_room()
            mid = self.store.memory.review(self.scope.character_id, await self.progress(text), new_id(),
                                           dict(action="accept", expected_version=1))["memory_id"]
            self.recall(mid, 1, True)
            reports.append((mid, 1, text))
        self.chat(reports[2], "信笺那批，现在还剩几封？", "summary")
        self.chat(reports[1], "那昨天呢？", "summary")
        self.chat(reports[0], "那前天收工时呢？", "summary")
        self.chat(reports[2], "那现在呢？", "summary")
        corrected = "信笺那批，核对后还剩一封。"
        self.store.memory.review(self.scope.character_id, mid, new_id(),
                                 dict(action="correct", expected_version=1, content=corrected))
        self.chat(None, "信笺那批，现在还剩几封？")
        self.recall(mid, 2, True)
        self.other = scopes_card(self.store, self.scope.character_id)
        self.chat((mid, 2, corrected), "信笺那批，现在还剩几封？", "summary")
        self.store.memory.review(self.scope.character_id, mid, new_id(), dict(action="forget", expected_version=2))
        self.chat(None, "信笺那批，现在还剩几封？")

    async def test_clarify_then_follow_time_and_consent(self):
        from aetheria_m0 import history
        await self.progress_pair()
        self.chat(None, "现在还剩多少？")
        self.chat(self.today, self.cue, "summary")
        op = self.store.db.execute("SELECT operation FROM conversation_turns ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        snapshot = self.store.context_for_turn(op)
        self.assertTrue(history.snapshot_live(self.store, *snapshot))
        self.chat(self.yesterday, "那昨天呢？", "summary")
        self.chat(self.today, "那现在呢？", "summary")
        self.chat(self.yesterday, "我答应了吗？", "summary")
        self.recall(self.yesterday[0], 1, False)
        self.assertFalse(history.snapshot_live(self.store, *snapshot, dispatch=True))
        self.assertFalse(history.snapshot_live(self.store, *snapshot))
        self.chat(None, "那现在呢？")
        self.recall(self.yesterday[0], 1, True)
        self.assertFalse(history.snapshot_live(self.store, *snapshot))

    async def test_clarification_does_not_escape_current_dialogue(self):
        from aetheria_m0.conversation import RESET
        from m0.tests.context_reset_integration import confirmation
        await self.progress_pair()
        self.chat(None, self.cue)
        for noise in ("如果是小周去问场地那场。", "只看本条。就是小周去问场地那场。", "我朋友说就是小周去问场地那场。"):
            self.chat(None, "还剩几页？")
            self.chat(None, noise)
        self.chat(None, "还剩几页？")
        self.chat(None, "先聊点别的吧。")
        self.chat(None, self.cue)
        self.chat(None, "还剩几页？")
        self.now += 3600_000
        self.chat(None, self.cue)
        self.chat(None, "还剩几页？")
        self.other = scopes_card(self.store, self.scope.character_id)
        self.chat(None, self.cue)
        self.chat(None, "还剩几页？")
        self.chat(self.today, self.cue, "summary")
        self.core.domain_command(RESET, confirmation(self.store.conversations.reset_preview(self.other), new_id()))
        self.chat(None, "那昨天呢？")

    async def test_competing_anchor_and_missing_update_grant(self):
        await self.progress_pair("我只写了一页，还剩五页。小周说明天他去问场地，我没答应去。")
        self.chat(None, "还剩几页？")
        self.chat(None, self.cue)
        self.chat(None, "我答应了吗？")
        self.recall(self.today[0], 1, False)
        self.chat(None, "还剩几页？")
        self.chat(None, self.cue)

    async def test_focus_cannot_switch_to_unrelated_record_or_answer_a_different_question(self):
        await self.progress_pair()
        self.chat(None, "还剩多少？")
        self.chat(self.today, self.cue, "summary")
        self.chat(self.yesterday, "我答应了吗？", "summary")
        self.chat(None, "那现在呢？")
        self.chat(None, "还剩多少？")
        self.chat(self.today, self.cue, "summary")
        self.recall(self.yesterday[0], 1, False)
        self.recall(self.today[0], 1, False)
        self.chat(None, "现在还剩多少？")

    async def test_focus_after_correction_forgetting_and_omitted_authorization(self):
        await self.progress_pair()
        self.recall(self.today[0], 1, False)
        self.chat(None, "还剩多少？")
        self.chat(None, self.cue)
        self.recall(self.today[0], 1, True)
        corrected = "后来又核了一遍，现在还剩两页。"
        self.store.memory.review(self.scope.character_id, self.today[0], new_id(),
                                 dict(action="correct", expected_version=1, content=corrected))
        self.chat(None, "还剩多少？")
        self.chat(None, self.cue)
        self.recall(self.today[0], 2, True)
        self.chat(None, "还剩多少？")
        self.chat((self.today[0], 2, corrected), self.cue, "summary")
        self.store.memory.review(self.scope.character_id, self.today[0], new_id(),
                                 dict(action="forget", expected_version=2))
        self.chat(None, "还剩多少？")
        self.chat(None, self.cue)

    async def test_single_project_needs_no_clarification_and_cannot_cross_a_topic_break(self):
        self.start_day_series()
        for mod in ("memory", "memory_retrieval"):
            self.enterContext(patch(f"aetheria_m0.{mod}.now_ms", side_effect=lambda: self.now))
        self.store.cognitive.clock = lambda: self.now
        async def add(text):
            mid = self.store.memory.review(self.scope.character_id, await self.progress(text), new_id(),
                                           dict(action="accept", expected_version=1))["memory_id"]
            self.recall(mid, 1, True)
            return mid, 1, text
        self.grant(maximum=5)
        first = await add("我给画册排好两页，还剩四页。")
        self.now += 86400000
        self.grant(maximum=5)
        second = await add("后来又排好两页，还剩两页。")
        self.chat(second, "剩几页？", "summary")
        self.chat(first, "那昨天呢？", "summary")
        self.chat(second, "那今天呢？", "summary")
        source(self.store, self.scope, new_id(), "换个话题。下面说另一件事。")
        await add("后来又排好一页，还剩三页。")
        self.other = scopes_card(self.store, self.scope.character_id)
        self.chat(None, "还剩几页？")
        self.chat(None, "就是画册那本。")

    def test_previous_discovery_permission_does_not_include_shared_feelings(self):
        with patch.object(full_message_claim, "RULES", "api-full-message-zh-3"):
            self.grant()
        self.assertEqual(self.cmd("status")["full_message_api"]["state"], "binding_changed")
        self.driver.tick()
        self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))
        self.assertFalse(self.sent)

    async def test_owner_feedback_stays_local_under_full_message_grant(self):
        self.grant(maximum=1)
        reports = ("你刚才那个比喻我一下就听懂了。", "这回你又打了个比喻，挺清楚的。")
        for report in reports:
            source(self.store, self.scope, new_id(), report)
        source(self.store, self.scope, new_id(), "只聊一次。你刚才的比喻很清楚。")
        event = "我改完了两份合同，还差三份。"
        source(self.store, self.scope, new_id(), event)
        await self.advance()
        self.assertEqual(self.sent, [event])
        self.assertEqual(self.cmd("status")["used"], 1)
        notes = [r for r in self.cmd("status")["items"] if r["kind"]=="observation"]
        self.assertEqual([r["text"] for r in notes], list(reversed(reports)))
        for row in notes:
            self.assertIsNone(row["attempt_id"])
            self.assertFalse(full_message_claim.discovery_input(row["text"]))
            args = dict(self.scope._asdict(), source_event_id=row["source_event_id"])
            preview = self.core.assisted.command(self.scope, "observation_source", args, valid_id)
            self.assertEqual(preview["suggested_topic"], "observation.expression_style.analogy")
            self.assertEqual(row["topic"], preview["suggested_topic"])
        self.assertFalse(self.store.db.execute("SELECT 1 FROM role_observations").fetchone())
        self.assertFalse(self.cmd("growth", field_id="expression_style")["items"])
        self.cmd("ignore", source_event_id=notes[0]["source_event_id"])
        self.assertEqual(self.cmd("status")["items"][1]["status"], "ignored")

    async def test_one_time_chat_is_separate_from_history_and_discovery(self):
        self.grant()
        self.other = self.scope
        self.chat(None, "今天有空吗？")
        self.chat(None, "这条只聊一次，别记住。我喜欢喝栀子茶。")
        self.chat(None, "我说我喜欢什么？")
        ops = [r[0] for r in self.store.db.execute("SELECT operation FROM conversation_turns ORDER BY rowid")]
        contexts = [self.store.context_for_turn(op)[1]["cognitive_manifest"] for op in ops]
        self.assertFalse(contexts[1]["included_refs"].get("conversation"))
        self.assertEqual([r["turn_id"] for r in contexts[2]["included_refs"]["conversation"]],
                         [self.store.get(ops[0])["turn_id"]])
        self.assertFalse(self.store.db.execute("""
            SELECT 1 FROM cognition_opportunities o JOIN experience_sources x USING(source_event_id)
            WHERE x.operation=?""", (ops[1],)).fetchone())
        self.assertTrue(self.store.db.execute(
            "SELECT 1 FROM conversation_history WHERE operation=? AND kind='user'", (ops[1],)).fetchone())

        events = list(self.store.db.execute("SELECT source_event_id FROM experience_sources WHERE operation=?", (ops[1],)))
        self.assertEqual(len(events), 2)
        for event, in events:
            with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
                self.store.memory.collect_source((self.scope.owner_id, self.scope.character_id), event)

    async def test_rapid_dialogue_keeps_discovery_for_actual_accounts(self):
        self.grant(maximum=2)
        first = "我改完了两份合同，还差三份。"
        later = "后来又改好一份，还差两份。"
        for text in ("早安。", "嗯。", "现在还剩多少？", "栖光，在吗？", "好呀！", "谢谢。", "那昨天呢？",
                     "今天辛苦啦。", "先安静陪我一会儿。", "只看本条。"+first, "你觉得呢？", "还记得我喜欢喝什么吗？",
                     "那次我是什么感受？", "我指的是后来那次。", "我现在该怎么办？", "晚安～", "😴", first, later):
            source(self.store, self.scope, new_id(), text)
        def queued():
            return self.store.db.execute("SELECT count(*) FROM cognition_opportunities WHERE status='pending'").fetchone()[0]
        self.assertEqual(queued(), 2)
        await self.advance()
        self.assertEqual(self.sent, [first])
        self.now += INTERVAL - 1
        self.presence(self.core)
        self.driver.tick()
        self.assertEqual(self.sent, [first])
        self.now += 1
        await self.advance()
        self.assertEqual(self.sent, [first, later])
        self.assertEqual(queued(), 0)

    async def test_greeting_filter_never_splits_a_claim_or_overrides_ignore(self):
        self.grant(maximum=3)
        accounts = ("早呀！我喜欢喝乌龙茶。", "我完成了两页，还剩三页。你觉得明天能改完吗？",
                    "我们第一次一起画帆船，结果画歪了，我有点泄气。")
        for text in accounts:
            event = source(self.store, self.scope, new_id(), text)
        self.cmd("ignore", source_event_id=event)
        for _ in range(2):
            await self.advance()
            self.now += INTERVAL
        self.presence(self.core)
        self.driver.tick()
        self.assertEqual(self.sent, list(accounts[:2]))

    async def test_abbreviated_event_requires_a_unique_activity_even_after_revocation(self):
        for mod in ("memory", "memory_retrieval"):
            self.enterContext(patch(f"aetheria_m0.{mod}.now_ms", side_effect=lambda: self.now))
        self.store.cognitive.clock = lambda: self.now
        self.grant(maximum=5)
        async def approve(text):
            mid = self.store.memory.review(self.scope.character_id, await self.progress(text), new_id(),
                                           dict(action="accept", expected_version=1))["memory_id"]
            self.recall(mid, 1, True)
            return mid, 1, text
        early = await approve("我们第一次一起在江边等落日，结果下雨了，我有点失落。")
        late = await approve("后来我们又在江边等落日，这次看到了粉色的云，我挺开心的。")
        short = "等落日那回，后来怎么样了？"
        self.chat(late, short, "summary")
        self.chat(early, "那第一次呢？", "summary")
        self.chat(early, "我当时什么心情？", "summary")
        self.chat(None, "等落日那次还记得吗？")
        self.chat(late, "我说的是后来那次。", "summary")
        self.chat(early, "第一次等落日，发生了什么？", "summary")
        self.chat(late, "后来我们一起等落日怎么样了？", "summary")
        for wrong in ("等落日那次，怎么样了？", "那天傍晚？", "落日那次怎么样了？", "在山顶等落日那回，后来怎么样了？",
                      "第一次去等落日，发生了什么？", "如果" + short, "别提" + short, "我朋友问" + short,
                      "只看本条。" + short, "朋友说“" + short + "”", "那后来呢？"):
            self.chat(None, wrong)
        self.recall(late[0], 1, False)
        self.chat(None, "等落日那次还记得吗？")
        self.chat(None, "我们在江边等落日怎么样了？")
        self.chat(None, short)
        self.recall(late[0], 1, True)
        mountain = await approve("后来我们又在山顶等落日，结果起雾了，我有点失落。")
        self.chat(None, short)
        self.chat(None, "第一次等落日，发生了什么？")
        self.chat(mountain, "后来在山顶等落日那次，结果怎么样？", "summary")
        self.recall(mountain[0], 1, False)
        self.chat(None, short)
        self.chat(late, "后来我们在江边等落日怎么样了？", "summary")

        self.store.memory.review(self.scope.character_id, mountain[0], new_id(),
                                 dict(action="forget", expected_version=1))
        # Suppression invalidates preceding dialogue receipts. A fresh room
        # must still find the independently authorized episode.
        self.other = scopes_card(self.store, self.scope.character_id)
        self.chat(late, short, "summary")
        self.store.memory.review(self.scope.character_id, late[0], new_id(),
                                 dict(action="forget", expected_version=1))
        self.chat(None, short)
        self.chat(early, "第一次等落日，发生了什么？", "summary")

    async def test_shared_episode_changes_and_short_emotional_follow_ups(self):
        for mod in ("memory", "memory_retrieval"):
            self.enterContext(patch(f"aetheria_m0.{mod}.now_ms", side_effect=lambda: self.now))
        self.store.cognitive.clock = lambda: self.now
        self.grant(maximum=5)
        async def approve(text):
            mid = self.store.memory.review(self.scope.character_id, await self.progress(text), new_id(),
                                           dict(action="accept", expected_version=1))["memory_id"]
            self.recall(mid, 1, True)
            return mid, 1, text
        first = await approve("我们第一次一起在江边等落日，结果下雨了，我有点失落。")
        later = await approve("后来我们又在江边等落日，这次看到了粉色的云，我挺开心的。")
        policy = self.core.proactive
        with self.assertRaisesRegex(Rejected, "followup_topic_unavailable"):
            policy.followup_memory(self.scope, policy.target(self.scope)[1][0], later[0], 1, self.now, single=True)
        with self.assertRaisesRegex(Rejected, "followup_topic_unavailable"):
            policy.followup_memory(self.scope, policy.target(self.scope)[1][0], first[0], 1, self.now)
        query = "后来我们在江边等落日怎么样了？"
        for bad in ("我们一起在江边等落日怎么样了？", "如果" + query, "只看本条。" + query, "我朋友问" + query,
                    "那后来呢？", "我当时什么心情？", "我们第一次在山顶等落日怎么样了？"):
            self.chat(None, bad)
        self.chat(first, "你还记得我们第一次一起在江边等落日吗？", "summary")
        self.chat(None, "还记得我们一起在江边等落日吗？")
        self.chat(later, "我说的是后来那次。", "summary")
        self.chat(None, "你还记得我们当时约好要去江边等落日吗？")
        self.chat(later, query, "summary")
        self.chat(first, "那第一次呢？", "summary")
        self.chat(first, "我当时什么心情？", "summary")
        self.chat(later, "那后来呢？", "summary")
        self.chat(later, "那次我是什么感觉？", "summary")
        self.chat(None, "最近怎么样？")
        self.chat(None, "那第一次呢？")
        self.other = scopes_card(self.store, self.scope.character_id)
        self.chat(None, "那后来呢？")
        self.chat(first, "我们第一次在江边等落日那次怎么样了？", "summary")
        self.recall(later[0], 1, False)
        self.chat(None, "后来呢？")
        self.chat(None, query)
        self.recall(later[0], 1, True)
        self.chat(later, query, "summary")
        self.store.memory.review(self.scope.character_id, later[0], new_id(),
                                 dict(action="forget", expected_version=1))
        self.chat(None, "我当时什么心情？")
        self.chat(None, query)
        self.chat(first, "第一次我们在江边等落日时发生了什么？", "summary")
        duplicate = await approve("我们第一次一起在江边等落日，结果天晴了。")
        self.assertNotEqual(first[0], duplicate[0])
        self.chat(None, "第一次我们在江边等落日时发生了什么？")

    async def test_progress_time_ambiguity_and_invalidated_history(self):
        self.start_day_series()
        self.enterContext(patch("aetheria_m0.memory.now_ms", side_effect=lambda: self.now))
        self.enterContext(patch("aetheria_m0.memory_retrieval.now_ms", side_effect=lambda: self.now))
        self.grant(maximum=5)
        self.store.cognitive.clock = lambda: self.now
        def review(target, action, **kw):
            return self.store.memory.review(self.scope.character_id, target, new_id(),
                                            dict(action=action, expected_version=1, **kw))
        def fresh(question, expected=None):
            self.other = scopes_card(self.store, self.scope.character_id)
            self.chat(expected, question, "summary")
        plan = "演示又推迟了。我本来想今晚把剩下三页改完。"
        text = "最后只改了一页，另外两页先放着。小周说明天他去问场地，我还没答应去。"
        update = "后来又补完一页，现在只剩最后一页。"
        current = "现在还剩多少？"
        a = review(await self.progress(plan), "accept")["memory_id"]
        self.recall(a, 1, True)
        fresh(current)
        fresh("演示怎么了？", (a, 1, plan))
        cid = await self.progress(text)
        fresh(current)
        b = review(cid, "accept")["memory_id"]
        fresh(current)
        self.recall(b, 1, True)
        for q in ("我答应了吗？", "去问场地是谁说的？", current):
            fresh(q, (b, 1, text))
        for q in ("只看本条。"+current, "我同事问还剩多少？", "去吃饭是谁说的？", "现在还剩几张？",
                  "昨天收工时还剩多少？", "假如我答应了吗？", "最后只改了一页"):
            fresh(q)
        self.now += 86400000
        self.grant(maximum=5)
        c = review(await self.progress(update), "accept")["memory_id"]
        fresh(current)
        self.recall(c, 1, True)
        fresh("昨天收工时还剩多少？", (b, 1, text))
        fresh(current, (c, 1, update))
        last = self.store.db.execute("SELECT operation FROM conversation_turns ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        scope, snapshot = self.store.context_for_turn(last)
        self.recall(c, 1, False)
        from aetheria_m0.history import snapshot_live
        self.assertFalse(snapshot_live(self.store, scope, snapshot, dispatch=True))
        self.assertFalse(snapshot_live(self.store, scope, snapshot))
        fresh(current)
        self.recall(c, 1, True)
        self.assertFalse(snapshot_live(self.store, scope, snapshot))
        corrected = "后来又核了一遍，现在还剩两页。"
        review(c, "correct", content=corrected)
        fresh(current)
        self.recall(c, 2, True)
        fresh(current, (c, 2, corrected))
        self.store.memory.review(self.scope.character_id, c, new_id(), dict(action="forget", expected_version=2))
        fresh(current)
        fresh("昨天收工时还剩多少？", (b, 1, text))
        self.now += 86400000
        fresh("昨天收工时还剩多少？")
        self.grant(maximum=5)
        another = "我给另一场演示写了两页，还剩九页。"
        d = review(await self.progress(another), "accept")["memory_id"]
        self.recall(d, 1, True)
        fresh(current)
        self.assertEqual(self.sent, [plan, text, update, another])

    async def test_finished_progress_does_not_prompt_or_fall_back_to_greeting(self):
        self.enterContext(patch("aetheria_m0.memory.now_ms", side_effect=lambda: self.now))
        self.enterContext(patch("aetheria_m0.memory_retrieval.now_ms", side_effect=lambda: self.now))
        self.grant()
        policy = self.core.proactive
        policy.clock = lambda: self.now
        def change(**kw):
            status = policy.status(self.scope)
            policy.configure(self.scope, dict(request_key=new_id(), expected_version=status["settings"]["version"],
                                              change=dict(**kw, stamp=status["stamp"])))
        async def record(text):
            cid = await self.progress(text)
            return self.store.memory.review(self.scope.character_id, cid, new_id(),
                                            dict(action="accept", expected_version=1))["memory_id"]
        mid = await record("我写完了两章，还剩一章。")
        change(enabled=True, frequency="hourly", quiet_start=None, quiet_end=None)
        change(followup_memory=mid, followup_version=1)
        done = await record("最后一章也写完了。")
        self.assertIsNone(policy.status(self.scope)["followup"])
        with self.assertRaisesRegex(Rejected, "followup_topic_unavailable"):
            policy.followup_preview(self.scope, done, 1)
        self.now = policy.settings(self.scope)["next_due"]
        self.presence(self.core)
        policy.tick()
        self.assertIsNone(policy.open_event())
        self.assertEqual(policy.last_reason, "followup_unavailable")

    async def test_progress_one_off_invitation_is_private_and_independent(self):
        self.enterContext(patch("aetheria_m0.memory.now_ms", side_effect=lambda: self.now))
        self.enterContext(patch("aetheria_m0.memory_retrieval.now_ms", side_effect=lambda: self.now))
        self.grant()
        text = "我写完了两章，还剩三章。"
        cid = await self.progress(text)
        mid = self.store.memory.review(self.scope.character_id, cid, new_id(),
                                       dict(action="accept", expected_version=1))["memory_id"]
        policy = self.core.proactive
        policy.clock = lambda: self.now
        def change(**kw):
            status = policy.status(self.scope)
            policy.configure(self.scope, dict(request_key=new_id(), expected_version=status["settings"]["version"],
                                              change=dict(**kw, stamp=status["stamp"])))
        change(enabled=True, frequency="hourly", quiet_start=None, quiet_end=None)
        preview = policy.followup_preview(self.scope, mid, 1)
        self.assertNotIn("章", preview["message"])
        with self.assertRaisesRegex(Rejected, "followup_topic_unavailable"):
            policy.auto_followup.preview(self.scope, [dict(memory_id=mid, memory_version=1)], self.now)
        change(followup_memory=mid, followup_version=1)
        self.chat(None, "还剩几章？")
        self.now = policy.settings(self.scope)["next_due"]
        self.presence(self.core)
        policy.tick()
        event = policy.open_event()
        fields = dict(surface_id="local-test", event_id=event["event_id"])
        card = policy.delivery("proactive_claim", self.scope, fields)
        self.assertEqual((card["message"], card["presentation"]), (preview["message"], "reflective"))
        self.assertNotIn("章", str(card))
        self.store.memory.review(self.scope.character_id, mid, new_id(), dict(action="forget", expected_version=1))
        self.assertFalse(policy.delivery("proactive_validate", self.scope, fields))

    async def test_named_event_cross_chat_correction_and_forgetting(self):
        self.grant()
        quote = "我们俩今天把第一次一起等日出这件事叫作「木槿微光」。"
        self.output = json.dumps(dict(kind="fact", topic="interaction.named", quote=quote,
                                      value=quote, qualifiers=[]))
        source(self.store, self.scope, new_id(), quote + "你能保证下次聊天还记得吗？")
        await self.advance()
        cid = self.cmd("status")["items"][0]["candidate_id"]
        char = self.scope.character_id
        memory = self.store.memory
        question = "木槿微光是我们俩的什么事情？想不起来就直说。"
        self.chat(None, question)
        mid = memory.review(char, cid, new_id(), dict(action="accept", expected_version=1))["memory_id"]
        self.chat(None, question)
        self.recall(mid, 1, True)
        self.chat((mid, 1, quote), question, "summary")
        self.chat((mid, 1, quote), "我们第一次一起等日出那次叫什么？", "summary")
        for q in ("只看本条。" + question, "我同事问木槿微光是什么？", "木槿微光这首歌谁写的？",
                  "还记得木槿晚风是指什么吗？", "还记得木槿吗？", "我平常喜欢几点起床？"):
            self.chat(None, q)
        for bad in ("我喜欢茶。", quote.replace("木槿", "蔷薇"), quote.replace("日出", "密码")):
            with self.assertRaisesRegex(Rejected, "proposal_unverified"):
                memory.review(char, mid, new_id(), dict(action="correct", expected_version=1, content=bad))
        corrected = quote.replace("等日出", "看日落")
        memory.review(char, mid, new_id(), dict(action="correct", expected_version=1, content=corrected))
        self.chat(None, question)
        self.recall(mid, 2, True)
        self.chat((mid, 2, corrected), "还记得木槿微光是指什么吗？", "summary")
        self.chat(None, "我们第一次一起等日出那次叫什么？")
        self.recall(mid, 2, False)
        self.chat(None, question)
        self.recall(mid, 2, True)
        memory.review(char, mid, new_id(), dict(action="forget", expected_version=2))
        self.chat(None, question)

    async def test_named_event_single_invitation_is_independent_and_revalidated(self):
        self.grant()
        quote = "今天我和你给这次实验起了个四字标题，叫灯塔晚风。"
        self.output = json.dumps(dict(kind="fact", topic="interaction.named", quote=quote,
                                      value=quote, qualifiers=[]))
        source(self.store, self.scope, new_id(), quote)
        await self.advance()
        cid = self.cmd("status")["items"][0]["candidate_id"]
        char = self.scope.character_id
        memory = self.store.memory
        mid = memory.review(char, cid, new_id(), dict(action="accept", expected_version=1))["memory_id"]
        policy = self.core.proactive
        policy.clock = lambda: self.now
        def configure_local(**change):
            status = policy.status(self.scope)
            return policy.configure(self.scope, dict(request_key=new_id(), expected_version=status["settings"]["version"],
                                                    change=dict(**change, stamp=status["stamp"])))
        configure_local(enabled=True, frequency="hourly", quiet_start=None, quiet_end=None)
        preview = policy.followup_preview(self.scope, mid, 1)
        self.assertNotIn("灯塔晚风", preview["message"])
        self.assertIn("名字", preview["message"])
        with self.assertRaisesRegex(Rejected, "followup_topic_unavailable"):
            policy.auto_followup.preview(self.scope, [dict(memory_id=mid, memory_version=1)], self.now)
        configure_local(followup_memory=mid, followup_version=1)
        self.chat(None, "咱俩起的标题叫什么？")
        self.now = policy.settings(self.scope)["next_due"]
        self.presence(self.core)
        policy.tick()
        event = policy.open_event()
        card = policy.delivery("proactive_claim", self.scope,
                               dict(surface_id="local-test", event_id=event["event_id"]))
        self.assertEqual((card["reason"], card["message"], card["presentation"]),
                         ("memory_followup", preview["message"], "reflective"))
        self.assertNotIn("灯塔晚风", str(card))
        memory.review(char, mid, new_id(), dict(action="forget", expected_version=1))
        self.assertFalse(policy.delivery("proactive_validate", self.scope,
                                         dict(surface_id="local-test", event_id=event["event_id"])))
        self.assertIsNone(policy.open_event())
        self.assertEqual(len(self.sent), 1)

    async def test_only_current_skips_discovery_without_changing_grant(self):
        self.grant()
        source(self.store, self.scope, new_id(), "只看本条。我喜欢喝红茶。")
        self.driver.tick()
        self.assertIsNone(self.driver.task)
        self.assertEqual(self.cmd("status")["pending"], 0)
        normal = "我喜欢喝绿茶。"
        source(self.store, self.scope, new_id(), normal)
        await self.advance()
        self.assertEqual(self.sent, [normal])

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

    async def test_local_grant_never_moves_to_api_or_backfills(self):
        self.grant(maximum=2)
        old = self.mark_grant_as_legacy()
        source(self.store, self.scope, new_id(), "我晚上会去阳台给花浇水。")
        self.driver.recover()
        self.assertIsNone(self.driver.grant(self.driver.current(self.scope)))
        self.assertEqual(self.store.db.execute("SELECT enabled FROM continuous_grants WHERE id=?",
                                               (old["id"],)).fetchone()[0], 0)
        self.grant()
        self.driver.tick()
        self.assertIsNone(self.driver.task)
        self.assertEqual(self.sent, [])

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
        previous = self.driver.grant(self.driver.current(self.scope))["id"]
        text = "我晚上会去阳台给花浇水\n但只限周末。"
        event = source(self.store, self.scope, new_id(), text)
        self.binding["model"] = "changed-model"
        self.driver.tick()
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.driver.task)
        with self.assertRaisesRegex(Rejected, "authorization_changed"):
            self.cmd("api_authorize", maximum=3, days=1, review=plan["review"])
        self.grant()
        self.driver.tick()
        self.assertIsNone(self.driver.task)
        row = self.store.db.execute("SELECT grant_id,status FROM cognition_opportunities WHERE source_event_id=?",
                                    (event,)).fetchone()
        self.assertEqual(tuple(row), (previous, "revoked"))
        source(self.store, self.scope, new_id(), text)
        await self.advance()
        self.assertEqual(self.sent, [text])


if __name__ == "__main__":
    unittest.main()
