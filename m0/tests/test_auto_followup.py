"""A38. Synthetic memory, clock, presence and storage failure fixtures."""

from contextlib import closing
import sqlite3
from unittest import TestCase
from unittest.mock import patch

from aetheria_m0.auto_followup import DAY, PLAN_TTL, REASON
from aetheria_m0.conversation import RESET
from aetheria_m0.identity import Rejected, new_id, now_ms
from aetheria_m0.memory import VISIBILITY
from aetheria_m0.memory_extractor import Claim
from aetheria_m0.proactive import FREQUENCIES, STAGES
from aetheria_m0.store import Store
from m0.tests.test_memory import source
from m0.tests.test_proactive import ProactiveFixture


FOOD = "我喜欢吃米饭"
BOOK = "我喜欢读科幻小说"
FIXTURE_TOPICS = {FOOD: "preference.food", BOOK: "interest.reading"}


def candidate_for(store, scope, event, text):
    # The deterministic legacy extractor recognizes drinks. For food and books,
    # fixture the candidate/evidence boundary of the later discovery pipeline.
    memory = store.memory
    char = scope.character_id
    if text not in FIXTURE_TOPICS:
        return memory.extract(char, event)["candidate_id"]
    role, permission = memory.access(char)
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        raw = memory.collect_source(role, event)
        assert raw["content"] == text and raw["actor_kind"] == "owner"
        candidate = memory.propose(role, permission, raw, Claim("fact", "owner", FIXTURE_TOPICS[text], text))
        evidence = new_id()
        store.db.execute("INSERT INTO memory_evidence VALUES(?,?,?,?,?,?,?,?)",
                         (evidence, *role, event, permission, VISIBILITY, memory.owner_actor(), now_ms()))
        store.db.execute("INSERT INTO memory_extractions VALUES(?,?,?,?,?,?,?,?,?)",
                         (*role, evidence, candidate, "synthetic", "synthetic", "a38-fixture", 0, now_ms()))
    return candidate


class AutoFollowupTests(ProactiveFixture, TestCase):
    def approved_for_followup(self, text="我喜欢咖啡", **fields):
        self.key += 1
        event = source(self.store, self.scope, f"source-{self.key}", text)
        candidate = candidate_for(self.store, self.scope, event, text)
        accepted = self.store.memory.review(self.scope.character_id, candidate, f"accept-{self.key}",
                                            {"action": "accept", "expected_version": 1, **fields})
        self.wall = now_ms()
        return accepted["memory_id"]

    def refs(self, *texts):
        return [dict(memory_id=self.approved_for_followup(text), memory_version=1) for text in texts]

    def preview(self, refs):
        return self.command("proactive_auto_followup_preview", items=refs)

    def confirmation(self, refs, preview=None):
        preview = preview or self.preview(refs)
        self.key += 1
        return dict(request_key=f"auto-{self.key}", expected_version=preview["settings_version"],
                    change=dict(stamp=preview["stamp"], auto_followup=refs, preview=preview["preview"]))

    def confirm(self, refs):
        return self.command("proactive_configure", **self.confirmation(refs))["auto_followup"]

    def plan(self):
        return self.status()["auto_followup"]

    def use_scope(self, scope):
        self.surface("retire")
        self.scope, self.fields = scope, scope._asdict()

    def peer(self, character=None):
        char = character or self.scope.character_id
        return self.store.conversations.scope(char, self.store.conversations.create(char)["conversation_id"])

    def surface(self, method="presence", surface="first", **fields):
        if method == "presence":
            fields.setdefault("auto_followup", True)
        return super().surface(method, surface, **fields)

    def offered(self):
        self.due()
        event = self.event()
        return event, self.surface("claim", event_id=event)

    def set_due(self, now):
        # Jump to an ordinary eligible schedule opportunity using both fixture clocks.
        self.age(now - self.wall - 4000)
        with self.store.db:
            self.store.db.execute("UPDATE proactive_settings SET next_due=? WHERE (owner_id,character_id)=(?,?)",
                                  (now - 1000, *self.scope[:2]))

    def rewind(self, now):
        self.wall = now
        self.open()

    def assert_no_model(self):
        for table in ("proactive_attempts", "proactive_grants", "assisted_recall", "live_admissions"):
            self.assertEqual(self.store.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0, table)

    def test_preview_is_scoped_explicit_and_replay_does_not_replace(self):
        refs = self.refs("我喜欢咖啡", FOOD, BOOK)
        self.assertIsNone(self.plan())
        with self.assertRaisesRegex(Rejected, "followup_requires_local"):
            self.preview(refs)
        self.change()
        original = self.status()["settings"]
        preview = self.preview(refs)
        self.assertEqual(preview["duration_ms"], PLAN_TTL)
        self.assertEqual([item["topic"] for item in preview["items"]],
                         ["preference.drink", "preference.food", "interest.reading"])
        self.assertIsNone(self.plan())
        self.assertEqual(self.status()["settings"], original)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM proactive_events").fetchone()[0], 0)

        request = self.confirmation(refs, preview)
        wrong = {**request, "change": {**request["change"], "auto_followup": list(reversed(refs))}}
        with self.assertRaisesRegex(Rejected, "stale_binding"):
            self.command("proactive_configure", **wrong)
        receipt = self.command("proactive_configure", **request)
        self.assertEqual(self.command("proactive_receipt", request_key=request["request_key"]), receipt)
        self.assertEqual(receipt["next_due"], original["next_due"])
        self.assertEqual(self.plan()["remaining"], 3)
        self.assertEqual(self.plan()["expires_at"], self.wall + PLAN_TTL)
        self.change(revoke_auto_followup={"key": self.plan()["key"]})
        self.assertEqual(self.command("proactive_configure", **request), receipt)
        self.assertEqual(self.plan()["state"], "revoked")
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.command("proactive_configure", **wrong)
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.command("proactive_configure", **{**request, "request_key": "stale-confirm"})
        self.assert_no_model()

    def test_rejects_unreviewed_unsupported_expired_foreign_and_repeated(self):
        good, wrong = self.refs("我喜欢咖啡", "我的工作日是周一")
        soon = dict(memory_id=self.approved_for_followup(FOOD, valid_until=now_ms() + DAY),
                    memory_version=1)
        owner, original = self.scope.owner_id, self.scope
        char = self.store.identity.create({"display_name": "另一个角色"})["character_id"]
        self.use_scope(self.peer(char))
        foreign, = self.refs("我喜欢茶")
        self.use_scope(original)
        pending = candidate_for(self.store, original, source(self.store, original, "pending-a38", BOOK), BOOK)
        self.change()
        for refs, error in [
            ([], "invalid_request"), ([good] * 4, "invalid_request"),
            ([good, good], "duplicate_followup_topic"), ([wrong], "followup_topic_unavailable"),
            ([foreign], "evidence_unavailable"),
            ([{**good, "memory_version": 2}], "evidence_unavailable"),
            ([{**good, "memory_id": pending}], "evidence_unavailable"),
            ([{**good, "memory_version": True}], "invalid_request"),
        ]:
            with self.subTest(refs=refs), self.assertRaisesRegex(Rejected, error):
                self.preview(refs)
        with self.assertRaisesRegex(Rejected, "stale_owner"):
            self.command("proactive_auto_followup_preview", items=[good], owner_id=owner + "-other")
        request = self.confirmation([good])
        self.use_scope(self.peer())
        with self.assertRaisesRegex(Rejected, "stale_binding"):
            self.command("proactive_configure", **request)
        self.assertIsNone(self.plan())
        self.use_scope(original)
        self.age(2 * DAY)
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.preview([soon])

    def test_admission_persists_across_pruning_replacement_rollback_and_restart(self):
        drink, food, book = self.refs("我喜欢咖啡", FOOD, BOOK)
        self.change()
        self.confirm([drink, book])
        first, card = self.offered()
        admitted = card["created_at"]
        self.assertEqual(card["reason"], REASON)
        self.assertEqual(self.plan()["remaining"], 1)
        self.assertEqual(self.stage(first, "failed"), {"status": "suppressed"})
        # Simulate the same trim used by schedule and then cold-start the Core.
        with self.store.db:
            self.store.db.execute("DELETE FROM proactive_events WHERE event_id=?", (first,))
        self.store.close()
        self.store = Store(self.path)
        self.open()
        self.assertEqual(self.plan()["items"][0]["delivery"], "suppressed")
        with self.assertRaisesRegex(Rejected, "auto_followup_used"):
            self.preview([drink])
        original = self.scope
        self.use_scope(self.peer())
        self.assertIsNone(self.plan())
        self.confirm([food])
        self.set_due(admitted + DAY - 1)
        fallback, card = self.offered()
        self.assertNotEqual(card["reason"], REASON)
        self.stage(fallback, "failed")
        self.assertEqual(self.plan()["remaining"], 1)
        self.use_scope(original)
        self.assertEqual(self.plan()["state"], "replaced")
        self.use_scope(self.peer())
        self.confirm([book])
        self.set_due(admitted + DAY)
        with self.store.db:
            self.store.db.execute("""CREATE TEMP TRIGGER fail_auto BEFORE INSERT ON proactive_events
                WHEN NEW.reason='memory_auto_followup' BEGIN SELECT raise(ABORT,'fixture'); END""")
        before = self.status()["settings"]["next_due"]
        with self.assertRaises(sqlite3.IntegrityError):
            self.due()
        self.assertEqual(self.status()["settings"]["next_due"], before)
        self.assertEqual(self.plan()["remaining"], 1)
        self.store.db.execute("DROP TRIGGER fail_auto")
        self.proactive.tick()
        second = self.event()
        self.assertEqual(self.surface("claim", event_id=second)["reason"], REASON)
        self.assertEqual(self.plan()["remaining"], 0)
        self.assert_no_model()

    def test_source_deadline_and_plan_expiry_latch_without_presence(self):
        drink = dict(memory_id=self.approved_for_followup(valid_until=now_ms() + DAY), memory_version=1)
        food, = self.refs(FOOD)
        self.change()
        plan = self.confirm([drink, food])
        before = self.wall
        self.age(DAY + 1000)
        self.proactive.tick()
        self.rewind(before + 1000)
        self.assertEqual([r["state"] for r in self.plan()["items"]], ["invalid", "waiting"])
        self.wall = plan["expires_at"]
        self.proactive.tick()
        self.rewind(before + 2000)
        self.assertEqual(self.plan()["state"], "expired")
        self.assertEqual(self.plan()["remaining"], 0)

    def test_gates_return_priority_and_old_client(self):
        drink, food, book = self.refs("我喜欢咖啡", FOOD, BOOK)
        self.change()
        self.confirm([drink, food])
        self.change(followup_memory=book["memory_id"], followup_version=1)
        self.busy = True
        self.due()
        self.assertEqual(self.status()["latest"]["outcome"], "busy")
        self.busy = False

        self.change(start=0, end=1439)
        self.due()
        self.assertEqual(self.status()["latest"]["outcome"], "quiet_hours")
        self.change()
        self.set_due(self.wall + 20_000)
        self.change(pause_minutes=60)
        self.due()
        self.assertEqual(self.status()["latest"]["outcome"], "paused")
        self.change(pause_minutes=0)
        with patch.object(self.proactive.context, "state", return_value=("resumed", None)):
            event, card = self.offered()
            self.assertEqual(card["reason"], "resumed_interaction")
            self.stage(event, "failed")

        event, card = self.offered()
        self.assertEqual(card["reason"], "memory_followup")
        self.stage(event, "failed")
        self.assertEqual(self.status()["followup"]["state"], "offered")
        # Missing capability (not just explicitly false) is the old client's wire shape.
        self.age(self.status()["settings"]["next_due"] - self.wall - 3000)
        super().surface()
        self.proactive.tick()
        self.age(4000)
        self.proactive.tick()
        self.assertEqual(self.status()["latest"]["status"], "pending")
        event = super().surface()["event_id"]
        self.assertEqual(self.surface("claim", event_id=event)["reason"], "scheduled_check_in")
        self.stage(event, "failed")
        self.assertEqual(self.plan()["remaining"], 2)
        self.assert_no_model()

    def test_revoke_and_correction_fence_delivery_and_redact_history(self):
        drink, food, book = self.refs("我喜欢咖啡", FOOD, BOOK)
        original = self.scope
        self.change()
        first_plan = self.confirm([food, drink])
        self.change(followup_memory=book["memory_id"], followup_version=1)
        self.change(cancel_followup=self.status()["followup"]["key"])
        self.assertEqual(self.plan()["key"], first_plan["key"])
        first, card = self.offered()
        self.assertEqual(card["reason"], REASON)
        before = card["created_at"]
        self.change(revoke_auto_followup={"key": self.plan()["key"], "position": 1})
        self.assertEqual(self.stage(first, "displayed", STAGES), {})
        self.assertIsNone(self.surface("event", event_id=first)["message"])
        self.assertEqual(self.plan()["items"][0]["delivery"], "suppressed")
        self.set_due(before + DAY + 1000)
        second, card = self.offered()
        self.assertEqual(card["auto_followup"]["topic"], "preference.drink")
        self.assertEqual(self.stage(second, "displayed", STAGES)["status"], "displayed")
        char = self.scope.character_id
        corrected = self.store.memory.review(char, drink["memory_id"], "a38-correct",
                   {"action": "correct", "expected_version": 1, "content": "喜欢：茶"})
        self.assertEqual(corrected["version"], 2)
        self.assertEqual(self.surface().get("event_id"), None)
        history = self.surface("event", event_id=second)
        self.assertIsNone(history["message"])
        self.assertNotIn("auto_followup", history)
        self.assertEqual(history["outcome"], "followup_unavailable")
        self.assertEqual(self.plan()["remaining"], 0)
        self.assertEqual(self.plan()["items"][1]["delivery"], "suppressed")
        self.use_scope(self.peer())
        self.assertIsNone(self.plan())
        self.assertIsNone(self.status()["latest"])
        self.assertIsNone(self.status()["last"])
        with self.assertRaisesRegex(Rejected, "not_found"):
            self.surface("event", event_id=second)
        with self.assertRaisesRegex(Rejected, "not_found"):
            self.command("proactive_receipt", request_key=first_plan["key"])
        self.use_scope(original)
        with self.assertRaisesRegex(Rejected, "evidence_unavailable"):
            self.preview([drink])
        self.assert_no_model()

    def test_explicit_source_forget_before_claim_and_clock_jump(self):
        drink, food = self.refs("我喜欢咖啡", FOOD)
        self.change()
        self.confirm([drink, food])
        self.due()
        event = self.event()
        self.store.memory.review(self.scope.character_id, drink["memory_id"], "a38-forget",
                                 {"action": "forget", "expected_version": 1})
        self.assertEqual(self.surface("claim", event_id=event), {})
        self.assertIsNone(self.surface("event", event_id=event)["message"])
        self.assertEqual(self.plan()["items"][0]["state"], "invalid")
        self.age(DAY)
        now = self.wall
        self.set_due(now + 10_000)
        self.surface()
        self.proactive.tick()
        self.wall += 30_000
        self.proactive.tick()
        self.assertEqual(self.status()["latest"]["outcome"], "missed")
        self.assertEqual(self.plan()["remaining"], 1)
        self.assert_no_model()

    def test_a36_feedback_uses_only_actual_display_and_keeps_original_due(self):
        drink, food = self.refs("我喜欢咖啡", FOOD)
        self.set_pacing()
        self.confirm([drink, food])
        first, card = self.offered()
        self.assertEqual(card["reason"], REASON)
        self.stage(first, "displayed", STAGES)
        self.stage(first, "closed")
        self.assertEqual(self.status()["settings"]["next_due"], card["created_at"] + FREQUENCIES["hourly"])
        second, normal = self.offered()
        self.assertNotEqual(normal["reason"], REASON)
        self.stage(second, "displayed", STAGES)
        self.stage(second, "closed")
        self.assertEqual(self.status()["settings"]["next_due"], self.wall + 2 * FREQUENCIES["hourly"])
        self.assertEqual(self.plan()["remaining"], 1)

    def test_disable_mode_archive_and_reset_invalidate(self):
        drink, = self.refs("我喜欢咖啡")
        self.change()
        self.confirm([drink])
        self.change(enabled=False)
        self.change()
        self.assertEqual(self.plan()["state"], "invalid")
        self.confirm([drink])
        with self.store.db:
            # Exercise the persistent setting fence used by model authorization.
            self.store.db.execute("UPDATE proactive_settings SET content_mode='model'")
            self.store.db.execute("UPDATE proactive_settings SET content_mode='local'")
        self.assertEqual(self.plan()["state"], "invalid")
        self.confirm([drink])
        current = self.store.conversations.reset_preview(self.scope)
        self.store.conversations.write(RESET, {**self.fields, **{k:v for k,v in current.items() if k.startswith("expected_")},
                                              "request_key":"a38-reset"}, self.store.withdraw_queued)
        self.assertEqual(self.plan()["state"], "invalid")
        self.confirm([drink])
        self.store.conversations.set_state(self.scope, "archived", self.store.withdraw_queued)
        self.store.conversations.set_state(self.scope, "active", self.store.withdraw_queued)
        self.assertEqual(self.plan()["state"], "invalid")
        self.confirm([drink])
        self.store.identity.set_state(self.scope.character_id, "archived", 1, self.store.withdraw_queued)
        self.store.identity.set_state(self.scope.character_id, "active", 2, self.store.withdraw_queued)
        self.assertEqual(self.plan()["state"], "invalid")
        self.assertFalse(self.status()["settings"]["enabled"])

    def test_v24_migration_retains_records_and_prior_db_is_recoverable(self):
        path = self.path.with_name("a37.sqlite")
        copy = self.path.with_name("a37-recovery.sqlite")
        with patch("aetheria_m0.store.VERSION", 24), closing(Store(path)) as old:
            char = old.identity.create({"display_name": "A37 合成角色"})["character_id"]
            scope = old.conversations.scope(char, old.conversations.create(char)["conversation_id"])
            with old.db:
                old.db.execute("INSERT INTO proactive_settings VALUES(?,?,4,1,'rare',60,120,NULL,12345,'local',NULL,1)",
                               scope[:2])
                old.db.execute("INSERT INTO proactive_receipts VALUES(?,?,?,'old-receipt','digest','{}')", scope)
            with closing(sqlite3.connect(copy)) as snapshot:
                old.db.backup(snapshot)
                tables = [name for name, in old.db.execute(
                    "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                before = {name: [tuple(r) for r in old.db.execute(f"SELECT * FROM {name}")] for name in tables}
        with patch("aetheria_m0.store.VERSION", 25), closing(Store(path)) as migrated:
            self.assertEqual(migrated.schema_version, 25)
            for name, rows in before.items():
                self.assertEqual([tuple(r) for r in migrated.db.execute(f"SELECT * FROM {name}")], rows)
            self.assertEqual(migrated.db.execute("SELECT count(*) FROM local_auto_followup_plans").fetchone()[0], 0)
            self.assertEqual(migrated.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        upgrade = self.path.with_name("a37-upgrade.sqlite")
        with closing(sqlite3.connect(copy)) as src, closing(sqlite3.connect(upgrade)) as dst:
            src.backup(dst)
        with closing(Store(upgrade)) as upgraded:
            self.assertEqual(upgraded.schema_version, 29)
            for name, rows in before.items():
                self.assertEqual([tuple(r) for r in upgraded.db.execute(f"SELECT * FROM {name}")], rows)
            self.assertEqual(upgraded.db.execute("SELECT count(*) FROM local_auto_followup_plans").fetchone()[0], 0)
            self.assertEqual(upgraded.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        with patch("aetheria_m0.store.VERSION", 24):
            with self.assertRaisesRegex(Rejected, "unsupported_version"):
                Store(path)
            with closing(Store(copy)) as restored:
                for name, rows in before.items():
                    self.assertEqual([tuple(r) for r in restored.db.execute(f"SELECT * FROM {name}")], rows)
