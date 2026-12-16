"""Transactional reset, edition compatibility and receipt recovery."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier, Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.conversation import RESET
from aetheria_m0.core import Core
from aetheria_m0.history import build, turn_snapshot_live
from aetheria_m0.identity import Rejected
from aetheria_m0.store import Store
from m0.tests.context_reset_integration import confirmation
from m0.tests.test_identity_conversation import complete, new_conversation


class ContextResetTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "core.sqlite"
        self.store = self.enterContext(closing(Store(self.path)))
        _, self.scope = new_conversation(self.store)
        self.core = Core(SimpleNamespace(adapter="mock"), self.store)

    def test_plain_warm_session_rotates_for_current_only_turn(self):
        complete(self.store, self.scope, "past", "旧输入", "旧回答")
        core = self.core
        core.config.persona_context = core.config.social_context = False
        core.scope = self.scope
        scope, doc, core.context = core.prepare_context()
        self.assertTrue(doc["turns"])
        self.store.submit("private", "只看这条消息，给我出一道题", scope=scope)
        self.assertFalse(core.can_dispatch(scope, scope, False, "private", "只看这条消息，给我出一道题"))
        scope, doc, core.context = core.prepare_context()
        self.assertFalse(doc["turns"])
        self.assertTrue(core.can_dispatch(scope, scope, False, "private", "只看这条消息，给我出一道题"))
        self.assertFalse(core.can_dispatch(scope, scope, False, "other", "普通问题"))

    def preview(self, key="reset"):
        return confirmation(self.store.conversations.reset_preview(self.scope), key)

    def commit(self, request):
        return self.core.domain_command(RESET, request)

    def test_empty_same_key_concurrency_lost_ack_and_current_state(self):
        request = self.preview()
        barrier = Barrier(2)

        def submit(_):
            with closing(Store(self.path)) as store:
                barrier.wait(5)
                return Core(SimpleNamespace(adapter="mock"), store).domain_command(RESET, request)

        with ThreadPoolExecutor(2) as threads:
            first, second = threads.map(submit, range(2))
        self.assertEqual(first, second)
        self.assertEqual(first["receipt"]["context_generation"], 2)
        self.assertEqual(first["receipt"]["context_boundary"], 0)
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            self.commit(dict(request, expected_user_seq=1))
        self.commit(self.preview("next"))
        recovered = self.commit(request)
        self.assertEqual(recovered["receipt"], first["receipt"])
        self.assertEqual(recovered["current"]["context_generation"], 3)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM operations").fetchone()[0], 0)

    def test_unmapped_unknown_retires_on_either_side_of_restart(self):
        for index, restart_first in enumerate((True, False)):
            op = f"unmapped-{index}"
            self.store.submit(op, "同一文本", scope=self.scope)
            self.store.record_context(f"session-{index}", build(self.store, self.scope)[1], self.scope)
            self.store.claim(f"session-{index}")
            if restart_first:
                self.store.interrupted()
                self.assertEqual(self.store.get(op)["turn_state"], "unknown")
            self.commit(self.preview(f"reset-{index}"))
            self.store.interrupted()
            result = self.store.get(op)
            self.assertEqual(result["turn_state"], "cancelled")
            self.assertIsNone(result["message"])
            self.assertFalse(self.store.submit(op, "同一文本", scope=self.scope))
            self.assertFalse(self.store.reconciliation_targets())
            self.assertEqual(self.store.db.execute("""
                SELECT content FROM conversation_history WHERE operation=? AND entry_key='terminal:cancelled'
            """, (op,)).fetchone()[0], "context_reset")

    def test_input_invalidates_preview_terminal_does_not(self):
        store, scope = self.store, self.scope
        empty = self.preview()
        store.submit("old", "旧文本", scope=scope)
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.commit(empty)
        preview = self.preview()
        store.record_context("s", build(store, scope)[1], scope)
        store.claim("s")
        store.settle("old", "completed", [{"messageId": "a", "text": "旧回答"}])
        history = store.conversations.history_window(scope, None)
        result = self.commit(preview)
        self.assertLess(result["receipt"]["context_boundary"], history["as_of"])
        self.assertEqual(store.conversations.history_window(scope, None), history)
        self.assertEqual(store.conversations.history_window(scope, None, current_only=True)["items"], [])
        self.assertFalse(store.submit("old", "旧文本", scope=scope))
        self.assertIsNone(store.next_input())
        self.assertEqual(store.db.execute("SELECT context_generation FROM conversation_turns").fetchone()[0], 1)

    def test_submit_waiting_on_reset_admits_in_new_generation(self):
        started = Event()
        with closing(Store(self.path)) as client, ThreadPoolExecutor(1) as worker:
            def submit():
                with closing(Store(self.path)) as peer:
                    peer.db.set_trace_callback(lambda sql: started.set() if sql == "BEGIN IMMEDIATE" else None)
                    peer.submit("after", "并发发送", scope=self.scope)

            request = self.preview()
            def pause(*args, **kwargs):
                # The reset writer owns the lock before the competing submit starts.
                worker.submit(submit)
                self.assertTrue(started.wait(3))
                client.withdraw_queued(*args, **kwargs)
            client.conversations.write(RESET, request, pause)
        self.assertEqual(self.store.next_input()[1], "after")
        self.assertEqual(self.store.db.execute("SELECT context_generation FROM conversation_turns").fetchone()[0], 2)

    def test_lifecycle_permission_and_receipt_failure_roll_back(self):
        store, scope = self.store, self.scope
        store.submit("queue", "草稿", scope=scope)
        preview = self.preview()
        for key in ("expected_permission_version", "expected_version"):
            with self.assertRaisesRegex(Rejected, "version_conflict"):
                self.commit(dict(preview, **{key: 3}))
        with self.assertRaisesRegex(Rejected, "stale_owner"):
            self.commit(dict(preview, owner_id="wrong"))
        store.db.execute("CREATE TRIGGER receipt_fault BEFORE INSERT ON conversation_receipts BEGIN SELECT raise(ABORT,'fixture'); END")
        with self.assertRaisesRegex(Rejected, "persistence_failed"):
            self.commit(preview)
        self.assertEqual(store.conversations.get(scope)["context_generation"], 1)
        self.assertEqual(store.next_input()[1], "queue")
        self.assertEqual(store.db.execute("SELECT count(*) FROM conversation_history").fetchone()[0], 1)
        store.conversations.set_state(scope, "archived", store.withdraw_queued)
        with self.assertRaisesRegex(Rejected, "archived"):
            self.commit(preview)

    def test_seeded_session_and_legacy_metadata_after_first_reset(self):
        store, scope = self.store, self.scope
        self.core.context = build(store, scope)[1]
        del self.core.context["context_generation"]  # An installed pre-A20 seed.
        self.assertTrue(self.core.can_dispatch(scope, scope, False))
        store.submit("unknown", "旧回合", scope=scope)
        store.record_context("retired", self.core.context, scope)
        store.claim("retired")
        store.bound("unknown", "user")
        store.turn("unknown", 1)
        store.attempt("unknown", "original")
        store.interrupted()
        self.commit(self.preview())
        self.assertFalse(self.core.can_dispatch(scope, scope, False))
        self.assertFalse(turn_snapshot_live(store, scope, self.core.context))
        target, = store.reconciliation_targets()
        self.core.apply_evidence(target, 1, {"state": "known", "kind": "completed",
            "messages": [{"messageId": "late", "text": "迟到"}]})
        self.assertIsNone(store.get("unknown")["response"])
        self.assertEqual(store.get("unknown")["attempt"], "original")
        self.assertEqual(store.get("unknown")["turn_state"], "cancelled")
        self.assertEqual(store.db.execute("SELECT content FROM conversation_history WHERE entry_key='terminal:cancelled'").fetchone()[0], "context_reset")

    def test_suspended_prefix_read_rechecks_generation(self):
        store, scope = self.store, self.scope
        store.submit("held", "前缀", scope=scope)
        self.core.context = build(store, scope)[1]
        store.record_context("s", self.core.context, scope)
        store.claim("s")
        store.bound("held", "u")
        store.turn("held", 1)
        store.attempt("held", "a")
        self.core.active, self.core.scope = "held", scope
        async def read(_target):
            self.commit(self.preview())
            return {"text": "迟到", "cursor": 2}
        self.core.backend = SimpleNamespace(read_prefix=read)
        self.assertIsNone(asyncio.run(self.core.stream_prefix(scope, store.get("held")))["prefix"])


class ResetMigrationTests(unittest.TestCase):
    def test_v13_rollback_then_upgrade_preserves_rows_and_metadata(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"db"
            with patch("aetheria_m0.store.VERSION", 13), closing(Store(path)) as old:
                _, scope = new_conversation(old)
                complete(old, scope, "before", "旧输入", "旧回答")
                core = Core(SimpleNamespace(adapter="mock"), old)
                core.domain_command("conversation_rename_receipted", dict(scope._asdict(), title="标题",
                    expected_metadata_revision=1, expected_permission_version=1, request_key="a15"))
                tables = ("operations", "conversation_history", "experience_sources", "context_builds",
                          "conversation_receipts")
                rows = {t: list(map(tuple, old.db.execute(f"SELECT rowid,* FROM {t}"))) for t in tables}
                number = old.conversations.get(scope)["number"]
            migration = Path("aetheria_m0/migrations/014.sql").read_text()
            with patch.object(Path, "read_text", return_value=migration+"\nSELECT * FROM inject_failure;"):
                with self.assertRaises(sqlite3.OperationalError):
                    Store(path)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 13)
                self.assertNotIn("context_generation", [r[1] for r in db.execute("PRAGMA table_info(conversations)")])
                self.assertEqual(db.execute("SELECT rowid,* FROM conversation_receipts").fetchall(), rows["conversation_receipts"])
            with closing(Store(path)) as migrated:
                for table in tables:
                    self.assertEqual(list(map(tuple, migrated.db.execute(f"SELECT rowid,* FROM {table}"))), rows[table])
                self.assertEqual(migrated.conversations.get(scope)["number"], number)
                self.assertEqual(migrated.db.execute("PRAGMA foreign_key_check").fetchall(), [])
                self.assertTrue(turn_snapshot_live(migrated, *migrated.context_for_turn("before")))
