import asyncio
from types import SimpleNamespace
from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from zoneinfo import ZoneInfo

from aetheria_m0.conversation import RESET
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import LEGACY, Rejected, now_ms
from aetheria_m0.proactive import EVENT_LIMIT, FOLLOWUP_MESSAGES, FREQUENCIES, STAGES, TTL, Proactive
from aetheria_m0.store import Store
from m0.tests.test_memory import source


class ProactiveFixture:
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "core.sqlite"
        self.store = Store(self.path)
        self.addCleanup(lambda: self.store.close())
        self.zone = ZoneInfo("Asia/Shanghai")
        self.wall = int(datetime(2026, 12, 1, 12, tzinfo=self.zone).timestamp() * 1000)
        self.mono = 0
        self.key = 0
        self.busy = False
        identity = self.store.identity
        character = identity.create(dict(display_name="同名角色"))["character_id"]
        conversation = self.store.conversations.create(character)["conversation_id"]
        self.scope = self.store.conversations.scope(character, conversation)
        self.fields = self.scope._asdict()
        self.open()

    def open(self):
        self.proactive = Proactive(self.store, lambda: self.busy, clock=lambda: self.wall,
                                   monotonic=lambda: self.mono,
                                   calendar=lambda now: datetime.fromtimestamp(now / 1000, self.zone))
        self.proactive.boot()

    def command(self, method, **fields):
        request = {"method":method, **self.fields, **fields}
        if "surface_id" in fields:
            request.pop("owner_id")
        return self.proactive.command(method, request, self.scope, valid_id)

    def status(self):
        return self.command("proactive_status")

    def change(self, *, enabled=True, start=None, end=None, **extra):
        status = self.status()
        self.key += 1
        change = extra or dict(enabled=enabled, frequency="hourly", quiet_start=start, quiet_end=end)
        return self.command("proactive_configure", request_key=f"key-{self.key}",
                            expected_version=status["settings"]["version"], change={**change, "stamp":status["stamp"]})

    def surface(self, method="presence", surface="first", **fields):
        if method == "presence":
            fields.setdefault("available", True)
        return self.command(f"proactive_{method}", surface_id=surface, **fields)

    def age(self, milliseconds):
        self.wall += milliseconds
        self.mono += milliseconds / 1000

    def due(self, **surface):
        self.age(self.status()["settings"]["next_due"] - self.wall - 3000)
        self.surface(**surface)
        self.proactive.tick()
        self.age(4000)
        self.proactive.tick()

    def event(self):
        return self.surface()["event_id"]

    def stage(self, event, action, stages=()):
        return self.surface("settle", event_id=event, action=action, stages=list(stages))

    def displayed(self):
        self.change()
        self.due()
        event = self.event()
        self.surface("claim", event_id=event)
        self.stage(event, "displayed", STAGES)
        return event

    def set_pacing(self, adaptive=True, enabled=True):
        status = self.status()
        self.key += 1
        return self.command("proactive_configure", request_key=f"key-{self.key}",
                            expected_version=status["settings"]["version"],
                            change=dict(enabled=enabled, frequency="hourly", quiet_start=None, quiet_end=None,
                                        adaptive_pacing=adaptive, stamp=status["stamp"]))

    def next_displayed(self):
        self.due()
        event = self.event()
        self.assertEqual(self.surface("claim", event_id=event)["status"], "claimed")
        self.assertEqual(self.stage(event, "displayed", STAGES)["status"], "displayed")
        return event

    def approved_for_followup(self, text="我喜欢咖啡", **fields):
        self.key += 1
        char = self.scope.character_id
        event = source(self.store, self.scope, f"source-{self.key}", text)
        candidate = self.store.memory.extract(char, event)["candidate_id"]
        accepted = self.store.memory.review(char, candidate, f"accept-{self.key}", {
            "action": "accept", "expected_version": 1, **fields})
        self.wall = now_ms()
        return accepted["memory_id"]


class ProactiveTests(ProactiveFixture, TestCase):
    def chat(self, text, operation="quiet-hour"):
        core = Core(SimpleNamespace(adapter="mock"), self.store)
        core.proactive = self.proactive
        return asyncio.run(core.command(dict(method="submit", operation=operation, text=text,
                                             character_id=self.scope.character_id,
                                             conversation_id=self.scope.conversation_id)))

    def test_quiet_acknowledgment_is_local_and_reversible(self):
        self.change()
        self.due()
        event = self.event()
        self.surface("claim", event_id=event)
        settings = self.status()["settings"]
        request = "别分析了，安静陪我一小会儿。"
        self.assertEqual(self.chat(request, "listen")["turn_state"], "queued")
        self.assertFalse(self.surface("validate", event_id=event))
        self.assertEqual(self.status()["settings"], settings)
        quiet = self.chat("嗯。", "quiet")
        self.assertEqual((quiet["turn_state"], quiet["response"]), ("completed", ""))
        self.assertFalse(self.store.db.execute(
            "SELECT 1 FROM conversation_history WHERE operation='quiet' AND kind='assistant'").fetchone())
        self.assertEqual(self.chat("嗯。", "quiet"), quiet)
        self.assertEqual(self.chat("嗯？", "question")["turn_state"], "queued")
        self.assertEqual(self.chat("嗯。", "after")["turn_state"], "queued")

    def test_final_silence_request_never_opens_a_route(self):
        for n, text in enumerate(("嗯，周日。现在陪我安静坐会儿，不用回复。", "晚安。安静陪我一会儿，不用回复。", "今天的事先说到这儿！请别回我。",
                                  "分享" * 40 + "\n不用说话。")):
            row = self.chat(text, f"tail-{n}")
            self.assertEqual((row["response"], row["session"]), ("", "local-control"))
        for n, text in enumerate(("她说，别回复。", "如果我说，别回复。", "她说“晚安。别回复。”", "我猜他会说不用回复。", "如果我说不用回复呢？",
                                  "翻译「第一句。别回复。", "好了。不要回复他。")):
            self.assertEqual(self.chat(text, f"quote-{n}")["turn_state"], "queued")

    def test_no_reply_request_and_scoped_expiry(self):
        for n, text in enumerate(("他跟我说不用回复。", "如果我说不用回复呢？", "不用回复他。", "帮我翻译“安静陪我一会儿”。")):
            self.assertEqual(self.chat(text, f"ordinary-{n}")["turn_state"], "queued")
        explicit = "安静陪我一会儿，不用回复。"
        self.assertEqual(self.chat(explicit, "please")["response"], "")
        self.assertEqual(self.chat("好。", "ack")["response"], "")
        self.age(301_000)
        self.assertEqual(self.chat("好。", "later")["turn_state"], "queued")
        self.assertEqual(self.chat(explicit, "again")["response"], "")
        previous = self.scope
        self.scope = self.store.conversations.scope(previous.character_id,
            self.store.conversations.create(previous.character_id)["conversation_id"])
        self.assertEqual(self.chat("嗯。", "other")["turn_state"], "queued")
        self.scope = previous
        from m0.tests.context_reset_integration import confirmation
        Core(SimpleNamespace(adapter="mock"), self.store).domain_command(
            RESET, confirmation(self.store.conversations.reset_preview(self.scope), "reset-quiet"))
        self.assertEqual(self.chat("嗯。", "reset")["turn_state"], "queued")

    def test_local_only_message_does_not_reach_queue_or_history(self):
        for index, text in enumerate(("这条不要发给模型。关于我的一次旅行。", "只留在本机，我校好了两页。",
                                      "这条别上云\n我校完了两页。", "别把这件事发给模型。",
                                      "这是备注，这条别上云。", "这一条不要上传，今天有点累。")):
            op = f"note-{index}"
            with self.subTest(text=text):
                row = self.chat(text, op)
                self.assertEqual((row["turn_state"], row["session"]), ("completed", "local-control"))
                self.assertIn("本机", row["response"])
                self.assertEqual(self.chat(text, op), row)
        self.assertFalse(self.store.queued())
        self.assertEqual(self.chat("帮我解释“这条别上云”是什么意思。", "ordinary")["turn_state"], "queued")

    def test_explicit_chat_pause_is_atomic_local_and_replayable(self):
        self.change()
        self.due()
        event = self.event()
        self.surface("claim", event_id=event)
        text = "栖光，我想一个人安静一会。接下来一小时别主动给我发消息，能帮我暂停一下吗？"
        before = self.status()["settings"]
        row = self.chat(text)
        self.assertEqual(row["turn_state"], "completed")
        self.assertIn("已暂停", row["response"])
        self.assertFalse(self.store.queued())
        self.assertFalse(self.surface("validate", event_id=event))
        saved = self.status()["settings"]
        self.assertEqual(saved["paused_until"], self.wall + 3_600_000)
        self.assertEqual(saved["version"], before["version"] + 1)
        self.age(20_000)
        self.assertEqual(self.chat(text), row)
        self.assertEqual(self.status()["settings"], saved)
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.chat("请暂停主动陪伴一小时")
        self.assertEqual(self.status()["settings"], saved)

    def test_forget_request_requires_specific_item_in_memory_review(self):
        row = self.chat("刚才那条回复偏好请你忘掉，以后都别用了。你已经删掉了吗？")
        self.assertEqual(row["turn_state"], "completed")
        self.assertIn("停止使用", row["response"])
        self.assertIn("还没有", row["response"])
        self.assertFalse(self.store.queued())
        self.assertEqual(self.chat("别忘了我喜欢的茶", "ordinary")["turn_state"], "queued")

    def test_chat_pause_never_reenables_or_shortens_a_pause(self):
        text = "请把主动消息暂停一小时。"
        self.assertIn("已关闭", self.chat(text)["response"])
        self.assertFalse(self.status()["settings"]["enabled"])
        self.change()
        prior = self.change(pause_minutes=240)
        self.assertIn("已暂停", self.chat(text, "again")["response"])
        self.assertEqual(self.status()["settings"], prior)

    def test_chat_pause_is_not_inferred_from_reported_or_ambiguous_text(self):
        prior = self.change()
        for i, text in enumerate(("小周说接下来一小时别主动给我发消息", "帮我翻译“暂停主动陪伴一小时”",
                                   "不要暂停主动消息一小时", "明天暂停主动消息一小时", "如果暂停一小时会怎样？",
                                   "我想静静", "别打扰我写代码", "把音乐暂停一小时")):
            self.assertEqual(self.chat(text, f"normal-{i}")["turn_state"], "queued")
        self.assertEqual(self.status()["settings"], prior)

    def test_chat_pause_receipt_and_change_roll_back_together(self):
        prior = self.change()
        self.store.db.execute("""CREATE TRIGGER fail_reply BEFORE INSERT ON messages
                              BEGIN SELECT RAISE(ABORT, 'failed receipt'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.chat("接下来一小时别打扰我")
        self.assertEqual(self.status()["settings"], prior)
        self.assertIsNone(self.store.get("quiet-hour"))

    def test_pacing_default_off_keeps_original_interval(self):
        self.change()
        self.assertFalse(self.status()["settings"]["adaptive_pacing"])
        for _ in range(2):
            event = self.next_displayed()
            before = self.status()["settings"]
            self.assertEqual(self.stage(event, "closed"), {"status": "closed"})
            self.assertEqual(self.status()["settings"], before)

    def test_pacing_two_closes_delays_once_and_continue_breaks_pair(self):
        self.set_pacing()
        interval = FREQUENCIES["hourly"]
        first = self.next_displayed()
        before = self.status()["settings"]["next_due"]
        self.stage(first, "closed")
        self.assertEqual(self.status()["settings"]["next_due"], before)
        second = self.next_displayed()
        before = self.status()["settings"]
        self.stage(second, "closed")
        delayed = self.status()["settings"]
        self.assertEqual(delayed["next_due"], self.wall + 2 * interval)
        self.assertEqual(delayed["version"], before["version"])
        self.assertEqual(delayed["frequency"], before["frequency"])
        self.assertEqual(delayed["grant_id"], before["grant_id"])
        self.age(1000)
        self.assertEqual(self.stage(second, "closed"), {"status": "closed"})
        self.assertEqual(self.status()["settings"], delayed)
        self.store.close()
        self.store = Store(self.path)
        self.open()
        self.assertEqual(self.status()["settings"], delayed)
        third = self.next_displayed()
        ordinary = self.status()["settings"]["next_due"]
        self.stage(third, "continued")
        self.assertEqual(self.status()["settings"]["next_due"], ordinary)
        fourth = self.next_displayed()
        ordinary = self.status()["settings"]["next_due"]
        self.stage(fourth, "closed")
        self.assertEqual(self.status()["settings"]["next_due"], ordinary)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM proactive_attempts").fetchone()[0], 0)

    def test_pacing_timeout_and_settings_revision_break_pair(self):
        self.set_pacing()
        self.stage(self.next_displayed(), "closed")
        expired = self.next_displayed()
        self.age(TTL + 1)
        self.surface()
        self.assertEqual(self.surface("event", event_id=expired)["status"], "expired")
        event = self.next_displayed()
        ordinary = self.status()["settings"]["next_due"]
        self.stage(event, "closed")
        self.assertEqual(self.status()["settings"]["next_due"], ordinary)
        self.set_pacing()
        event = self.next_displayed()
        ordinary = self.status()["settings"]["next_due"]
        self.stage(event, "closed")
        self.assertEqual(self.status()["settings"]["next_due"], ordinary)

    def test_pacing_non_displayed_events_do_not_count(self):
        self.set_pacing()
        self.stage(self.next_displayed(), "closed")
        self.due()
        claimed = self.event()
        self.surface("claim", event_id=claimed)
        self.assertEqual(self.stage(claimed, "closed"), {})
        self.stage(claimed, "failed")
        second = self.next_displayed()
        self.stage(second, "closed")
        self.assertEqual(self.status()["settings"]["next_due"], self.wall + 2 * FREQUENCIES["hourly"])

    def test_pacing_is_role_scoped(self):
        self.set_pacing()
        self.stage(self.next_displayed(), "closed")
        original, fields = self.scope, self.fields
        previous = self.proactive.settings(original)
        self.surface("retire")
        peer = self.store.identity.create({"display_name": "同名角色"})["character_id"]
        self.scope = self.store.conversations.scope(peer, self.store.conversations.create(peer)["conversation_id"])
        self.fields = self.scope._asdict()
        try:
            self.set_pacing()
            event = self.next_displayed()
            ordinary = self.status()["settings"]["next_due"]
            self.stage(event, "closed")
            self.assertEqual(self.status()["settings"]["next_due"], ordinary)
            self.assertEqual(self.proactive.settings(original), previous)
        finally:
            self.surface("retire")
            self.scope, self.fields = original, fields

    def test_pacing_disable_preserves_due_and_requires_opt_in_again(self):
        self.set_pacing()
        self.stage(self.next_displayed(), "closed")
        self.stage(self.next_displayed(), "closed")
        delayed = self.status()["settings"]["next_due"]
        self.set_pacing(adaptive=False)
        self.assertFalse(self.status()["settings"]["adaptive_pacing"])
        self.assertEqual(self.status()["settings"]["next_due"], delayed)
        self.set_pacing()
        self.set_pacing(enabled=False)
        self.change()
        self.assertFalse(self.status()["settings"]["adaptive_pacing"])

    def test_pacing_invalid_type_and_atomic_settlement(self):
        with self.assertRaisesRegex(Rejected, "invalid_request"):
            self.set_pacing(adaptive=1)
        self.set_pacing()
        self.stage(self.next_displayed(), "closed")
        second = self.next_displayed()
        before = self.status()["settings"]
        with self.store.db:
            self.store.db.execute("""
                CREATE TRIGGER pacing_failure BEFORE UPDATE OF next_due ON proactive_settings
                WHEN NEW.next_due > OLD.next_due
                BEGIN SELECT RAISE(ABORT,'fixture'); END
            """)
        with self.assertRaises(sqlite3.IntegrityError):
            self.stage(second, "closed")
        self.assertEqual(self.status()["settings"], before)
        self.assertEqual(self.surface("event", event_id=second)["status"], "displayed")
        with self.store.db:
            self.store.db.execute("DROP TRIGGER pacing_failure")
        self.stage(second, "closed")
        self.assertEqual(self.status()["settings"]["next_due"], self.wall + 2 * FREQUENCIES["hourly"])

    def test_v23_pacing_migration_keeps_old_settings(self):
        from unittest.mock import patch
        path = self.path.with_name("v23.sqlite")
        with patch("aetheria_m0.store.VERSION", 23), closing(Store(path)) as old:
            character = old.identity.create({"display_name": "迁移角色"})["character_id"]
            scope = old.conversations.scope(character, old.conversations.create(character)["conversation_id"])
            with old.db:
                old.db.execute("INSERT INTO proactive_settings VALUES(?,?,4,1,'rare',60,120,NULL,12345,'local',NULL)", scope[:2])
            before = tuple(old.db.execute("SELECT * FROM proactive_settings").fetchone())
        with patch("aetheria_m0.store.VERSION", 24), closing(Store(path)) as upgraded:
            self.assertEqual(upgraded.db.execute("PRAGMA user_version").fetchone()[0], 24)
            self.assertEqual(tuple(upgraded.db.execute("SELECT * FROM proactive_settings").fetchone()), before + (0,))
            self.assertEqual(upgraded.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def typed_seed(self, number, kind="open_loop", state="open", parents=(), **fields):
        from m0.tests.hybrid_recall_benchmark import seed
        with self.store.db as db:
            self.store.memory.subject(self.scope[:2], "owner")
            db.execute("INSERT OR IGNORE INTO extraction_grants VALUES (?,?,?,'binding','{}','fixture',8,0)",
                       (self.scope.character_id, *self.scope[:2]))
            text = f"Reviewed item {number}"
            parts = {"open_loop": dict(holder="owner", commitment=text, loop_kind="owner_plan", state=state),
                     "event": dict(actor="owner", action=text, phase=state),
                     "relation": {"from":"owner", "to":"character", "relation":text, "direction":"directed",
                                  "state":state}}
            payload = dict(kind=kind, speaker="owner", quote=text, content=text, evidence_id="source",
                           modality="asserted", **parts[kind], **fields)
            mid = seed(self.store, self.scope, number, text, payload=payload, parents=parents)
        self.wall = now_ms()+100
        return mid

    def test_typed_invitation_requires_independent_one_time_grant(self):
        mid = self.typed_seed(900)
        self.change()
        args = self.scope, 1, mid, 1, self.wall
        preview = self.command("proactive_followup_preview", memory_id=mid, memory_version=1)
        self.assertNotIn("Reviewed", str(preview))
        for meta in (False, True):
            with self.assertRaises(Rejected):
                self.proactive.followup_memory(*args, single=True, metadata_only=meta)
        with self.store.db:
            self.store.db.execute("UPDATE assisted_recall SET enabled=0")
        self.change(followup_memory=mid, followup_version=1)
        self.assertNotIn("content", self.proactive.followup_memory(*args, single=True))
        self.store.close()
        self.store = Store(self.path)
        self.open()
        self.busy = True
        self.due()
        self.assertEqual(self.proactive.last_reason, "busy")
        self.busy = False
        self.due()
        event = self.event()
        card = self.surface("claim", event_id=event)
        self.assertEqual(card["reason"], "memory_followup")
        self.assertEqual(card["message"], preview["message"])
        self.stage(event, "displayed", STAGES)
        self.stage(event, "continued")
        self.due()
        self.assertEqual(self.surface("claim", event_id=self.event())["reason"], "scheduled_check_in")

    def test_typed_expiry_and_withdrawal_before_claim(self):
        mid = self.typed_seed(930, due_until=now_ms()+10000)
        self.plan_followup(mid)
        self.age(11000)
        self.assertIsNone(self.status()["followup"])
        with self.assertRaises(Rejected):
            self.change(followup_memory=mid, followup_version=1)
        mid = self.typed_seed(931, "event", "in_progress")
        self.change(followup_memory=mid, followup_version=1)
        self.due()
        event = self.event()
        self.change(cancel_followup=self.status()["followup"]["key"])
        self.assertFalse(self.surface("claim", event_id=event))
        self.assertIsNone(self.status()["followup"])

    def test_typed_terminal_state_and_ancestor_invalidation(self):
        self.change()
        for n, (kind, state) in enumerate((("event", "cancelled"), ("event", "completed"),
                                           ("relation", "ended"), ("open_loop", "withdrawn"))):
            mid = self.typed_seed(910+n, kind, state)
            with self.assertRaises(Rejected):
                self.change(followup_memory=mid, followup_version=1)
        parent = self.typed_seed(920, "event", "planned")
        child = self.typed_seed(921, "relation", "confirmed", [(parent, 1, "context")])
        self.change(followup_memory=child, followup_version=1)
        self.assertIsNotNone(self.status()["followup"])
        self.store.memory.review(self.scope.character_id, parent, "forget", dict(action="forget", expected_version=1))
        self.assertIsNone(self.status()["followup"])

    def plan_followup(self, mid):
        self.change()
        status = self.status()
        preview = self.command("proactive_followup_preview", memory_id=mid, memory_version=1)
        self.assertIsNone(status["followup"])
        self.assertEqual(self.status()["settings"], status["settings"])
        self.assertEqual(preview["settings_version"], status["settings"]["version"])
        self.assertEqual(preview["stamp"], status["stamp"])
        self.change(followup_memory=mid, followup_version=1)
        return preview

    def test_explicit_decline_cancels_single_invitation_and_skips_next_slot(self):
        mid = self.approved_for_followup()
        self.plan_followup(mid)
        due = self.status()["settings"]["next_due"]
        text = "事情已经解决了，不用再跟进了。"
        result = self.chat(text)
        self.assertIsNone(self.status()["followup"])
        self.assertIn("取消", result["response"])
        self.assertIsNone(result.get("route"))
        self.assertEqual(self.store.queued(), 0)
        self.assertGreater(self.status()["settings"]["next_due"], due)
        self.assertIsNone(self.proactive.open_event())
        self.plan_followup(mid)
        self.assertEqual(self.chat(text)["response"], result["response"])
        self.assertIsNotNone(self.status()["followup"])
        self.due()
        card = self.surface("claim", event_id=self.event())
        self.assertEqual(card["reason"], "memory_followup")
        self.chat("取消这次续聊。", "decline")
        self.assertIsNone(self.proactive.open_event())
        self.assertIsNone(self.status()["followup"])

    def test_followup_once_after_busy_and_cold_restart(self):
        mid = self.approved_for_followup()
        preview = self.plan_followup(mid)
        self.assertEqual(preview["message"], FOLLOWUP_MESSAGES["preference.drink"])
        state = self.status()["followup"]
        self.assertEqual(state["state"], "waiting")
        self.busy = True
        self.due()
        self.assertEqual(self.proactive.last_reason, "busy")
        self.assertEqual(self.status()["followup"], state)
        self.busy = False
        self.due()
        event = self.event()
        card = self.surface("claim", event_id=event)
        self.assertEqual((card["reason"], card["message"]), ("memory_followup", preview["message"]))
        self.assertNotIn(mid, str(card))
        self.assertNotIn("咖啡", str(card))
        self.assertEqual(self.stage(event, "displayed", STAGES)["status"], "displayed")
        self.assertEqual(self.stage(event, "continued"), {"status": "continued"})
        sibling = self.store.conversations.create(self.scope.character_id)["conversation_id"]
        other = self.store.conversations.scope(self.scope.character_id, sibling)
        self.assertIsNone(self.proactive.status(other)["last"])
        self.assertNotEqual(self.proactive.status(other)["latest"]["event_id"], event)
        self.store.close()
        self.store = Store(self.path)
        self.open()
        self.assertEqual(self.status()["followup"]["state"], "offered")
        self.due()
        self.assertEqual(self.surface("claim", event_id=self.event())["reason"], "scheduled_check_in")
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM proactive_attempts").fetchone()[0], 0)

    def test_followup_withdrawal_and_receipt_cannot_rearm(self):
        mid = self.approved_for_followup()
        self.plan_followup(mid)
        key = self.status()["followup"]["key"]
        self.due()
        event = self.event()
        self.surface("claim", event_id=event)
        self.stage(event, "displayed", STAGES)
        self.change(cancel_followup=key)
        self.assertIsNone(self.status()["followup"])
        self.assertIsNone(self.status()["last"]["message"])
        self.assertEqual(self.stage(event, "continued"), {})
        self.assertTrue(self.command("proactive_receipt", request_key=key)["enabled"])
        self.assertIsNone(self.status()["followup"])

    def test_followup_correction_and_expired_version_are_fenced(self):
        mid = self.approved_for_followup()
        preview = self.plan_followup(mid)
        self.due()
        event = self.event()
        self.surface("claim", event_id=event)
        self.store.memory.review(self.scope.character_id, mid, "correct", {
            "action": "correct", "expected_version": 1, "content": "喜欢：茶"})
        self.assertEqual(self.surface("validate", event_id=event), {})
        end = self.surface("event", event_id=event)
        self.assertEqual((end["outcome"], end["message"]), ("followup_unavailable", None))
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.change(followup_memory=mid, followup_version=1)
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.command("proactive_followup_preview", memory_id=mid, memory_version=1)
        self.assertEqual(preview["message"], FOLLOWUP_MESSAGES["preference.drink"])

    def test_followup_context_generation_and_cross_role_scope(self):
        mid = self.approved_for_followup()
        self.plan_followup(mid)
        old_scope, old_fields = self.scope, self.fields
        new_chat = self.store.conversations.create(old_scope.character_id)["conversation_id"]
        self.scope = self.store.conversations.scope(old_scope.character_id, new_chat)
        self.fields = self.scope._asdict()
        self.assertIsNone(self.status()["followup"])
        self.due()
        event = self.event()
        self.assertEqual(self.surface("claim", event_id=event)["reason"], "scheduled_check_in")
        self.stage(event, "failed")
        self.surface("retire")
        peer = self.store.identity.create({"display_name": "同名角色"})["character_id"]
        self.scope = self.store.conversations.scope(peer, self.store.conversations.create(peer)["conversation_id"])
        self.fields = self.scope._asdict()
        self.change()
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.command("proactive_followup_preview", memory_id=mid, memory_version=1)
        self.scope, self.fields = old_scope, old_fields
        with self.store.db:
            self.store.db.execute("UPDATE conversations SET context_generation=context_generation+1 WHERE id=?",
                                  (old_scope.conversation_id,))
        self.assertIsNone(self.status()["followup"])
        self.due()
        self.assertEqual(self.surface("claim", event_id=self.event())["reason"], "scheduled_check_in")

    def test_followup_expiry_is_durable_and_plan_does_not_change_interval(self):
        mid = self.approved_for_followup(valid_until=now_ms()+120_000)
        self.plan_followup(mid)
        expiry = self.status()["followup"]["expires_at"]
        self.assertLess(expiry, self.status()["settings"]["next_due"])
        self.age(expiry-self.wall)
        self.assertIsNone(self.status()["followup"])
        self.wall -= 1000
        self.open()
        self.assertIsNone(self.status()["followup"])

    def test_followup_rejects_unenabled_or_unsupported_topic(self):
        mid = self.approved_for_followup("我的工作日是周一")
        with self.assertRaisesRegex(Rejected, "followup_requires_local"):
            self.command("proactive_followup_preview", memory_id=mid, memory_version=1)
        self.change()
        with self.assertRaisesRegex(Rejected, "followup_topic_unavailable"):
            self.command("proactive_followup_preview", memory_id=mid, memory_version=1)

    def test_default_opt_in_cooldown_and_independent_ledger(self):
        self.assertFalse(self.status()["settings"]["enabled"])
        self.surface()
        self.proactive.tick()
        self.assertEqual(self.proactive.metrics()["counts"], {})
        self.assertEqual(self.status()["settings"]["version"], 1)
        self.change()
        self.due()
        event = self.event()
        projection = self.surface("claim", event_id=event)
        self.assertEqual((projection["reason"], projection["policy_version"]), ("scheduled_check_in", 1))
        self.assertTrue(projection["message"])
        self.assertEqual(projection["expires_at"] - projection["created_at"], TTL)
        self.assertEqual(self.stage(event, "displayed", ["accepted"]), {})
        result = self.stage(event, "displayed", STAGES)
        self.assertEqual(self.stage(event, "displayed", STAGES), result)
        self.assertEqual(self.stage(event, "closed"), {"status":"closed"})
        self.assertEqual(self.stage(event, "closed"), {"status":"closed"})
        self.age(5000)
        self.proactive.tick()
        self.assertEqual(self.proactive.metrics()["counts"], {"triggered":1})
        self.assertEqual(self.status()["last"]["event_id"], event)
        for table in ("conversation_history", "live_admissions", "operations", "relationship_events"):
            self.assertEqual(self.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)
        self.assertFalse(self.store.perception.recent)

    def test_scope_bound_receipt_and_version_conflict(self):
        status = self.status()
        settings = self.change()
        self.assertEqual(self.command("proactive_receipt", request_key="key-1"), settings)
        same = dict(enabled=True, frequency="hourly", quiet_start=None, quiet_end=None, stamp=status["stamp"])
        self.assertEqual(self.command("proactive_configure", request_key="key-1", expected_version=1, change=same), settings)
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.command("proactive_configure", request_key="key-1", expected_version=1,
                         change={**same, "frequency":"rare"})
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.command("proactive_configure", request_key="new", expected_version=1, change=same)
        with self.assertRaisesRegex(Rejected, "stale_binding"):
            self.command("proactive_configure", request_key="new", expected_version=2, change={**same, "stamp":[1,1,9]})
        self.assertEqual(self.status()["settings"], settings)

    def test_overnight_quiet_hours_and_timezone_change_at_claim(self):
        self.change(start=22*60, end=7*60)
        self.age(12 * 3_600_000)
        self.surface()
        self.proactive.tick()  # The offline due time was missed.
        self.due()
        self.assertEqual(self.proactive.last_reason, "quiet_hours")
        self.age(10*3_600_000)
        self.surface()
        self.proactive.tick()
        self.due()
        event = self.event()
        self.zone = ZoneInfo("Atlantic/Reykjavik")
        self.assertEqual(self.surface("claim", event_id=event), {})
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "quiet_hours")

    def test_surface_unavailable_after_claim_suppresses_display(self):
        self.change()
        self.due()
        event = self.event()
        self.assertEqual(self.surface("claim", event_id=event)["status"], "claimed")
        self.surface(available=False)
        self.assertEqual(self.stage(event, "displayed", STAGES), {})
        row = self.surface("event", event_id=event)
        self.assertEqual((row["status"], row["outcome"]), ("suppressed", "surface_unavailable"))
        self.assertIsNone(row["displayed_at"])

    def test_pause_disable_and_busy(self):
        event = self.displayed()
        self.change(pause_minutes=60)
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "settings_changed")
        self.assertEqual(self.surface(), {})
        self.change(pause_minutes=0)
        self.due(available=False)
        self.assertEqual(self.proactive.last_reason, "surface_unavailable")
        self.busy = True
        self.due()
        self.assertEqual(self.proactive.last_reason, "busy")
        self.busy = False
        self.due()
        candidate = self.event()
        self.change(enabled=False)
        self.assertEqual(self.surface("claim", event_id=candidate), {})
        self.assertFalse(self.status()["settings"]["enabled"])

    def test_restarts_clock_jumps_and_sleep_skip_backlog(self):
        event = self.displayed()
        due = self.status()["settings"]["next_due"]
        self.store.close()
        self.store = Store(self.path)
        self.open()
        self.assertEqual(self.status()["settings"]["next_due"], due)
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "core_restart")
        self.age(3 * FREQUENCIES["hourly"])
        self.surface(surface="after-restart")
        self.proactive.tick()
        self.assertEqual(self.proactive.metrics()["counts"], {"missed":1})
        new_due = self.status()["settings"]["next_due"]
        self.wall -= 2*FREQUENCIES["hourly"]
        self.mono += 2
        self.surface(surface="after-restart")
        self.proactive.tick()
        self.assertEqual(self.status()["settings"]["next_due"], new_due)
        self.wall += 6*FREQUENCIES["hourly"]
        self.mono += 2
        self.surface(surface="after-restart")
        self.proactive.tick()
        self.assertEqual(self.proactive.metrics()["counts"], {"missed":2})

    def test_two_surfaces_lost_claim_and_read_only_receipt_recovery(self):
        self.change()
        self.due()
        event = self.event()
        self.assertEqual(self.surface(surface="second"), {})
        self.assertEqual(self.surface("claim", surface="second", event_id=event), {})
        self.assertEqual(self.surface("claim", event_id=event)["status"], "claimed")
        self.assertEqual(self.surface("claim", event_id=event), {})
        self.stage(event, "displayed", STAGES)
        persisted = self.surface("event", event_id=event)
        self.assertEqual(persisted["stages"], STAGES)
        self.assertEqual(self.surface("claim", event_id=event), {})
        self.age(TTL)
        self.surface()
        self.assertEqual(self.surface("event", event_id=event)["status"], "expired")
        self.assertEqual(self.proactive.metrics()["counts"], {"triggered":1})

    def test_archive_permission_and_context_generation_fences(self):
        event = self.displayed()
        current = self.store.conversations.reset_preview(self.scope)
        self.store.conversations.write(RESET, {**self.fields, **{k:v for k,v in current.items() if k.startswith("expected_")},
                                             "request_key":"reset"},
                                       self.store.withdraw_queued)
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "conversation_changed")
        self.surface()
        self.due()
        event = self.event()
        self.surface("claim", event_id=event)
        self.store.conversations.set_state(self.scope, "archived", self.store.withdraw_queued)
        self.store.conversations.set_state(self.scope, "active", self.store.withdraw_queued)
        self.assertEqual(self.stage(event, "displayed", STAGES), {})
        self.assertEqual(self.surface("event", event_id=event)["status"], "suppressed")
        self.surface()
        self.due()
        event = self.event()
        self.store.identity.set_state(self.scope.character_id, "archived", 1, self.store.withdraw_queued)
        self.store.identity.set_state(self.scope.character_id, "active", 2, self.store.withdraw_queued)
        self.assertFalse(self.status()["settings"]["enabled"])
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "character_changed")
        self.assertEqual(self.surface("claim", event_id=event), {})

    def test_explicit_rebind_and_lost_claim_do_not_reissue(self):
        self.change()
        self.due()
        lost = self.event()
        self.surface("claim", event_id=lost)
        self.assertEqual(self.surface("claim", event_id=lost), {})
        self.surface("retire")
        self.assertEqual(self.surface("event", event_id=lost)["status"], "suppressed")

        former = self.scope, self.fields
        character = self.store.identity.create({"display_name":"同名角色"})["character_id"]
        self.scope = self.store.conversations.scope(character, self.store.conversations.create(character)["conversation_id"])
        self.fields = self.scope._asdict()
        self.assertFalse(self.status()["settings"]["enabled"])
        self.assertFalse(self.surface())
        with self.assertRaisesRegex(Rejected, "not_found"):
            self.surface("event", event_id=lost)
        self.surface("retire")
        self.scope, self.fields = former
        self.surface(surface="rebound")
        self.proactive.tick()
        self.assertEqual(self.proactive.metrics()["counts"], {"triggered":1})
        self.assertTrue(self.status()["settings"]["enabled"])

    def test_missing_scope_creates_no_records_and_perception_is_unused(self):
        with self.assertRaisesRegex(Rejected, "invalid_request"):
            self.proactive.command("proactive_presence", {"method":"proactive_presence", "surface_id":"wrong",
                                                         "available":True}, LEGACY, valid_id)
        self.store.perception = object()
        self.displayed()
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 1)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM proactive_events").fetchone()[0], 1)

    def test_pruning_limit(self):
        self.change()
        for _ in range(EVENT_LIMIT + 5):
            self.due(available=False)
        with closing(self.store.db.execute("SELECT count(DISTINCT event_id),count(*) FROM proactive_events")) as query:
            self.assertEqual(tuple(query.fetchone()), (EVENT_LIMIT, EVENT_LIMIT))

    def test_bubble_pause_updates_role_and_records_exactly_one_decision(self):
        self.change(start=23*60, end=7*60)
        self.due()
        event = self.event()
        claim = self.surface("claim", event_id=event)
        self.assertIs(claim["pause_hour_supported"], True)
        self.stage(event, "displayed", STAGES)
        previous = self.status()["settings"]
        pause_until = self.wall + 3_600_000
        expected = {"event_id": event, "status": "closed", "outcome": "paused_hour", "paused_until": pause_until}
        self.assertEqual(self.stage(event, "pause_hour"), expected)
        current = self.status()["settings"]
        self.assertEqual(current, {**previous, "paused_until": pause_until, "version": previous["version"] + 1})
        self.age(1000)
        self.assertEqual(self.stage(event, "pause_hour"), expected)
        self.assertEqual(self.status()["settings"], current)
        visible = self.surface("event", event_id=event)
        self.assertEqual({key: visible[key] for key in expected}, expected)
        self.assertEqual(visible["stages"], STAGES)
        self.assertEqual(self.stage(event, "closed"), {})
        self.assertEqual(self.stage(event, "continued"), {})
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.command("proactive_configure", request_key="stale-setting", expected_version=previous["version"],
                         change={"pause_minutes": 0, "stamp": self.status()["stamp"]})
        for table in ("proactive_attempts", "live_admissions", "operations", "conversation_history",
                      "relationship_events"):
            self.assertEqual(self.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0, table)

    def test_bubble_pause_requires_display_and_winning_feedback(self):
        self.change()
        self.due()
        event = self.event()
        previous = self.status()["settings"]
        self.assertEqual(self.stage(event, "pause_hour"), {})
        self.surface("claim", event_id=event)
        self.assertEqual(self.stage(event, "pause_hour"), {})
        self.stage(event, "displayed", STAGES)
        self.assertEqual(self.stage(event, "closed"), {"status": "closed"})
        self.assertEqual(self.stage(event, "pause_hour"), {})
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "user")
        self.assertEqual(self.status()["settings"], previous)

    def test_bubble_pause_rejects_wrong_scope_and_surface(self):
        event = self.displayed()
        previous = self.status()["settings"]
        role = self.store.identity.create({"display_name": "同名角色"})["character_id"]
        for character in (self.scope.character_id, role):
            conversation = self.store.conversations.create(character)["conversation_id"]
            other = self.store.conversations.scope(character, conversation)
            other_settings = self.proactive.settings(other)
            fields = {"event_id": event, "action": "pause_hour", "stages": [], "surface_id": "first",
                      "character_id": character, "conversation_id": conversation}
            self.assertEqual(self.proactive.command("proactive_settle", fields, other, valid_id), {})
            self.assertEqual(self.proactive.settings(other), other_settings)
        self.assertEqual(self.surface("settle", surface="second", event_id=event, action="pause_hour", stages=[]), {})
        self.assertEqual(self.status()["settings"], previous)
        self.assertEqual(self.stage(event, "pause_hour")["status"], "closed")
        self.assertIsNone(self.proactive.settings(other)["paused_until"])
        self.assertEqual(self.surface("settle", surface="second", event_id=event, action="pause_hour", stages=[]), {})

    def test_bubble_pause_after_expiration_or_settings_change_keeps_current_policy(self):
        event = self.displayed()
        previous = self.status()["settings"]
        self.age(TTL)
        self.assertEqual(self.stage(event, "pause_hour"), {})
        self.assertEqual(self.surface("event", event_id=event)["status"], "expired")
        self.assertEqual(self.status()["settings"], previous)

        self.due()
        event = self.event()
        self.surface("claim", event_id=event)
        self.stage(event, "displayed", STAGES)
        later = self.change(pause_minutes=240)
        self.assertEqual(self.stage(event, "pause_hour"), {})
        self.assertEqual(self.status()["settings"], later)
        self.assertEqual(self.surface("event", event_id=event)["outcome"], "settings_changed")

    def test_bubble_pause_survives_restart_then_resumes_at_its_deadline(self):
        event = self.displayed()
        original = self.stage(event, "pause_hour")
        self.store.close()
        self.store = Store(self.path)
        self.open()
        self.surface()
        saved = self.status()["settings"]
        self.assertEqual(saved["paused_until"], original["paused_until"])
        self.assertEqual(self.stage(event, "pause_hour"), original)
        self.age(3_599_999)
        self.surface()
        self.assertEqual(self.proactive.gate(self.proactive.presence, saved, self.wall, self.mono), "paused")
        self.age(1)
        self.assertIsNone(self.proactive.gate(self.proactive.presence, saved, self.wall, self.mono))
        self.assertEqual(self.proactive.metrics()["counts"], {})

    def test_bubble_pause_replay_after_explicit_resume_preserves_new_settings(self):
        event = self.displayed()
        original = self.stage(event, "pause_hour")
        self.age(2000)
        self.change(pause_minutes=0)
        self.assertIsNone(self.proactive.gate(self.proactive.presence, self.status()["settings"], self.wall, self.mono))
        self.due()
        next_event = self.event()
        self.assertNotEqual(event, next_event)
        current = self.status()["settings"]
        self.assertEqual(self.stage(event, "pause_hour"), original)
        self.assertEqual(self.status()["settings"], current)
        self.assertEqual(self.surface("event", event_id=next_event)["status"], "pending")

    def test_bubble_pause_and_event_settlement_roll_back_together(self):
        event = self.displayed()
        previous = self.status()["settings"]
        for table in ("proactive_events", "proactive_settings"):
            with self.subTest(table=table):
                self.store.db.execute(f"""CREATE TEMP TRIGGER fail_pause AFTER UPDATE ON {table}
                    BEGIN SELECT RAISE(ABORT, 'fixture abort'); END""")
                try:
                    with self.assertRaisesRegex(sqlite3.IntegrityError, "fixture abort"):
                        self.stage(event, "pause_hour")
                finally:
                    self.store.db.execute("DROP TRIGGER fail_pause")
                self.assertEqual(self.status()["settings"], previous)
                self.assertEqual(self.surface("event", event_id=event)["status"], "displayed")
        self.assertEqual(self.stage(event, "pause_hour")["outcome"], "paused_hour")
