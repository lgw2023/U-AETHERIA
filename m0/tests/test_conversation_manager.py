"""Durable private conversation operations and in-flight lifecycle fencing."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from aetheria_m0.cognitive import LiveMemoryContextRequest, ProviderRecipient
from aetheria_m0.core import Core, valid_id
from aetheria_m0.history import build
from aetheria_m0.live import COMBINED_CATEGORIES, MEMORY_CATEGORIES, read_route
from aetheria_m0.store import Rejected, Store
from m0.tests.live_integration import configure
from m0.tests.test_identity_conversation import complete, new_conversation


class InFlightTests(unittest.TestCase):
    def test_ordinary_late_terminal_after_archive_or_quick_restore(self):
        for restore in (False, True):
            with self.subTest(restore=restore):
                store = Store(":memory:")
                self.addCleanup(store.close)
                _, scope = new_conversation(store)
                core = Core(SimpleNamespace(adapter="mock"), store)
                store.submit("old", "prompt", scope=scope)
                store.record_context("session", build(store, scope)[1], scope)
                store.claim("session")
                store.bound("old", "native-user")
                store.turn("old", 1)
                store.attempt("old", "attempt")
                core.deltas.append({"id": "old", "offset": 1, "text": "partial"})
                store.conversations.set_state(scope, "archived", store.withdraw_queued)
                if restore:
                    store.conversations.set_state(scope, "active", store.withdraw_queued)
                core.settle("old", {"kind": "completed", "messages": [{"messageId": "late", "text": "late"}]})
                self.assertEqual(store.get("old")["turn_state"], "failed")
                self.assertFalse(core.deltas)
                self.assertFalse(any(row["kind"] == "assistant"
                                     for row in store.conversations.history(scope, None, 20)["items"]))


def write(core, scope, action, key, parent=1, **fields):
    method = "conversation_" + action + "_receipted"
    target = dict(scope._asdict())
    if action == "create":
        del target["conversation_id"]
    return core.domain_command(method, dict(**target, request_key=key, expected_permission_version=parent, **fields))


class ConversationManagerTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.card, self.scope = new_conversation(self.store)
        self.core = Core(SimpleNamespace(adapter="mock"), self.store)

    def write(self, action, key, **fields):
        return write(self.core, self.scope, action, key, **fields)

    def test_replay_returns_original_receipt_and_current_scoped_row(self):
        created = self.write("create", "new")
        scope = self.scope._replace(conversation_id=created["receipt"]["conversation_id"])
        write(self.core, scope, "rename", "rename", expected_metadata_revision=1, title="　另一个客户端  ")
        archived = write(self.core, scope, "archive", "archive", expected_version=1)
        replay = self.write("create", "new")
        self.assertEqual(created["receipt"], replay["receipt"])
        self.assertEqual((replay["current"]["state"], replay["current"]["title"]), ("archived", "另一个客户端"))
        write(self.core, scope, "restore", "restore", expected_version=2)
        write(self.core, scope, "rename", "rename2", expected_metadata_revision=2, title="恢复后")
        replay = write(self.core, scope, "archive", "archive", expected_version=1)
        self.assertEqual(archived["receipt"], replay["receipt"])
        self.assertEqual((replay["current"]["state"], replay["current"]["version"]), ("active", 3))
        self.assertEqual((replay["current"]["title"], replay["current"]["metadata_revision"]), ("恢复后", 3))
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            write(self.core, scope, "restore", "archive", expected_version=3)
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            write(self.core, scope, "archive", "archive", expected_version=3)

    def test_write_fault_rolls_back_mutation_queue_history_and_receipt(self):
        store, scope = self.store, self.scope
        store.submit("queued", "withdraw only on commit", scope=scope)
        before = store.conversations.history(scope, None, 20)
        store.db.executescript("""
            CREATE TRIGGER fail_receipt BEFORE INSERT ON conversation_receipts
            BEGIN SELECT RAISE(ABORT,'fixture'); END;
        """)
        for action, fields in (
            ("create", {}), ("rename", dict(title="不会保存", expected_metadata_revision=1)),
            ("archive", dict(expected_version=1)),
        ):
            with self.subTest(action=action), self.assertRaisesRegex(Rejected, "persistence_failed"):
                self.write(action, action, **fields)
        self.assertEqual(store.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 1)
        self.assertEqual(store.db.execute("SELECT count(*) FROM conversation_receipts").fetchone()[0], 0)
        self.assertEqual(store.conversations.history(scope, None, 20), before)
        self.assertEqual(store.get("queued")["turn_state"], "queued")
        self.assertEqual(store.conversations.get(scope)["metadata_revision"], 1)
        store.db.execute("DROP TRIGGER fail_receipt")
        self.write("archive", "archive", expected_version=1)
        self.assertEqual(store.get("queued")["turn_state"], "cancelled")
        self.assertFalse(self.write("archive", "noop", expected_version=2)["receipt"]["changed"])
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.write("archive", "stale", expected_version=1)
        store.db.executescript("""
            CREATE TRIGGER fail_receipt BEFORE INSERT ON conversation_receipts
            BEGIN SELECT RAISE(ABORT,'fixture'); END;
        """)
        with self.assertRaisesRegex(Rejected, "persistence_failed"):
            self.write("restore", "restore", expected_version=2)
        self.assertEqual(store.conversations.get(scope)["state"], "archived")

    def test_parent_generation_and_title_policy(self):
        store, scope = self.store, self.scope
        complete(store, scope, "record", "原历史", "既有回复")
        before = build(store, scope)
        first = self.write("rename", "rename", expected_metadata_revision=1, title="　同名 🫧 ")
        self.assertEqual(first["current"]["title"], "同名 🫧")
        self.assertEqual(build(store, scope), before)
        for i, title in enumerate(("中" * 81, "分\n行", "隐藏\x7f", "\ud800")):
            with self.subTest(title=title), self.assertRaisesRegex(Rejected, "invalid_request"):
                self.write("rename", f"bad-{i}", expected_metadata_revision=2, title=title)
        self.write("archive", "archive", expected_version=1)
        cleared = self.write("rename", "clear", expected_metadata_revision=2, title=" \t\u3000")
        self.assertIsNone(cleared["current"]["title"])
        self.assertEqual(cleared["current"]["version"], 2)
        archived = store.identity.set_state(scope.character_id, "archived", 1, store.withdraw_queued)
        self.assertEqual(self.write("rename", "rename", expected_metadata_revision=1, title="　同名 🫧 ")["receipt"],
                         first["receipt"])
        for action, fields in (("create", {}), ("restore", dict(expected_version=2)),
                               ("rename", dict(expected_metadata_revision=3, title="改名"))):
            with self.subTest(action=action), self.assertRaisesRegex(Rejected, "archived"):
                self.write(action, "blocked-" + action, **fields)
        restored = store.identity.set_state(scope.character_id, "active", archived["version"], store.withdraw_queued)
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.write("restore", "delayed", expected_version=2)
        self.write("restore", "fresh", parent=restored["permission_version"], expected_version=2)
        self.assertEqual(build(store, scope)[0]["turns"], before[0]["turns"])

    def test_filtered_pages_and_history_high_water(self):
        store, scope = self.store, self.scope
        for i in range(37):
            row = store.conversations.create(scope.character_id)
            other = scope._replace(conversation_id=row["conversation_id"])
            if i % 2 == 0:
                store.conversations.set_state(other, "archived", store.withdraw_queued)
        first = store.conversations.manage_list(scope.character_id, "archived", None, None, valid_id)
        cursor = first["next_cursor"]
        self.assertEqual(len(first["items"]), 16)
        second = store.conversations.manage_list(scope.character_id, "archived", cursor, None, valid_id)
        self.assertEqual(len(second["items"]), 3)
        self.assertIsNone(second["next_cursor"])
        self.assertEqual(len({item["conversation_id"] for item in first["items"]+second["items"]}), 19)
        for target, state in ((scope.character_id, "active"), (new_conversation(store)[1].character_id, "archived")):
            with self.assertRaisesRegex(Rejected, "invalid_cursor"):
                store.conversations.manage_list(target, state, cursor, None, valid_id)
        for i in range(9):
            complete(store, scope, f"turn{i}", str(i), str(i))
        first = store.conversations.history(scope, None, 20)
        complete(store, scope, "other-client", "新提交", "新回复")
        second = store.conversations.history(scope, first["next_cursor"], 20)
        old_seqs = [row["seq"] for row in first["items"]+second["items"]]
        self.assertEqual(old_seqs, sorted(set(old_seqs)))
        self.assertEqual(len(old_seqs), 27)
        self.assertEqual(second["as_of"], first["as_of"])
        self.assertIsNone(second["next_cursor"])
        self.assertGreater(store.conversations.history(scope, None, 20)["as_of"], first["as_of"])


class ConversationMigrationAndContentionTests(unittest.TestCase):
    def test_upgrade_retains_rows_and_rollback_removes_partial_schema(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "store.sqlite"
            with patch("aetheria_m0.store.VERSION", 11), closing(Store(path)) as old:
                _, scope = new_conversation(old)
                card = old.identity.write_profile("character_create", {
                    "owner_id": scope.owner_id, "request_key": "identity-v11", "profile": {"display_name": "已有角色"},
                })
                complete(old, scope, "old-operation", "原历史", "原回复")
                with old.db:
                    old.db.execute("UPDATE conversations SET rowid=417 WHERE id=?", (scope.conversation_id,))
                    old.db.execute("INSERT INTO service_operations VALUES (1,?,'host','service-v11','service_apply','d','{}')",
                                   (scope.owner_id,))
                    old.db.execute("INSERT INTO live_admissions VALUES ('old-operation','grant','{}')")
                tables = ("context_builds", "conversation_contexts", "conversation_history", "experience_sources",
                          "identity_receipts", "service_operations", "live_admissions")
                rows = {table: [tuple(row) for row in old.db.execute(f"SELECT * FROM {table} ORDER BY rowid")] for table in tables}
                self.assertTrue(card["character_id"])
            migration = Path("aetheria_m0/migrations/012.sql").read_text()
            with patch.object(Path, "read_text", return_value=migration + "\nINSERT INTO nonexistent VALUES (1);"):
                with self.assertRaises(sqlite3.OperationalError):
                    Store(path)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 11)
                self.assertFalse(any(row[1] == "title" for row in db.execute("PRAGMA table_info(conversations)")))
            with closing(Store(path)) as store:
                self.assertEqual(store.conversations.get(scope)["number"], 417)
                self.assertEqual(store.conversations.get(scope)["metadata_revision"], 1)
                self.assertEqual(store.db.execute("PRAGMA foreign_key_check").fetchall(), [])
                for table, expected in rows.items():
                    self.assertEqual([tuple(row) for row in store.db.execute(f"SELECT * FROM {table} ORDER BY rowid")], expected)

    def test_two_connections_serialize_independent_writes_and_same_key(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "store.sqlite"
            with closing(Store(path)) as store:
                _, scope = new_conversation(store)

            def pair(jobs):
                barrier = Barrier(2)

                def execute(job):
                    action, key, fields = job
                    with closing(Store(path)) as client:
                        core = Core(SimpleNamespace(adapter="mock"), client)
                        barrier.wait(timeout=5)
                        try:
                            return write(core, scope, action, key, **fields)["receipt"]
                        except Rejected as exc:
                            return str(exc)

                with ThreadPoolExecutor(max_workers=2) as executor:
                    return list(executor.map(execute, jobs))

            created = pair([("create", "same", {})] * 2)
            self.assertEqual(created[0], created[1])
            changed = pair([("rename", "naming", dict(title="并发", expected_metadata_revision=1)),
                            ("archive", "archiving", dict(expected_version=1))])
            self.assertTrue(all(row["changed"] for row in changed))
            conflict = pair([("rename", title, dict(title=title, expected_metadata_revision=2))
                             for title in ("wins-a", "wins-b")])
            self.assertEqual(conflict.count("version_conflict"), 1)
            with closing(Store(path)) as final:
                row = final.conversations.get(scope)
                self.assertEqual((row["state"], row["version"], row["metadata_revision"]), ("archived", 2, 3))
                self.assertEqual(final.db.execute("SELECT count(*) FROM conversations").fetchone()[0], 2)


class InFlightMatrix(unittest.IsolatedAsyncioTestCase):
    async def test_in_flight_prefix_events_unknown_and_history_across_routes(self):
        for categories in (None, MEMORY_CATEGORIES, COMBINED_CATEGORIES):
            for restore in (False, True):
                with self.subTest(categories=categories, restore=restore), closing(Store(":memory:")) as store:
                    card, scope = new_conversation(store)
                    core = Core(SimpleNamespace(adapter="mock"), store)
                    _, peer = new_conversation(store)
                    same_character = scope._replace(conversation_id=store.conversations.create(card["character_id"])["conversation_id"])
                    complete(store, scope, "old-history", "prior prompt", "prior reply")
                    _, metadata = build(store, scope)
                    if categories:
                        with TemporaryDirectory() as directory:
                            options = SimpleNamespace(server_port=46211)
                            config = configure(Path(directory), options, categories=categories)
                            with patch.dict("os.environ", {config["credential_ref"]: "synthetic"}):
                                route = read_route(Path(directory))
                        core.recipient = ProviderRecipient.from_live(route)
                        req = LiveMemoryContextRequest(scope, "prompt", core.recipient, route.snapshot())
                        snap = store.cognitive.build_live_memory(req)
                        write(core, scope, "rename", "title-only", title="整理标题", expected_metadata_revision=1)
                        self.assertEqual(store.cognitive.build_live_memory(req).document, snap.document)
                        self.assertEqual(store.cognitive.build_live_memory(req).metadata["hash"], snap.metadata["hash"])
                        metadata = snap.metadata
                    store.submit("running", "prompt", scope=scope)
                    store.record_context("test-session", metadata, scope)
                    store.claim("test-session")
                    store.bound("running", "message")
                    store.turn("running", 7)
                    store.attempt("running", "original-attempt")
                    store.submit("withdraw", "prompt", scope=scope)
                    store.submit("peer-role", "prompt", scope=peer)
                    store.submit("peer-conversation", "prompt", scope=same_character)
                    core.scope = scope
                    core.context = metadata
                    core.active = "running"
                    core.offset = 1
                    core.deltas.append(dict(id="running", offset=1, text="shown"))
                    started, release = asyncio.Event(), asyncio.Event()

                    async def read_prefix(target):
                        self.assertEqual(target["attemptId"], "original-attempt")
                        started.set()
                        await release.wait()
                        return dict(text="shown", cursor=5)

                    core.backend = SimpleNamespace(read_prefix=read_prefix)
                    target = dict(**scope._asdict(), operation="running", turn_id=store.get("running")["turn_id"])
                    pending = asyncio.create_task(core.command(dict(method="stream_prefix", **target)))
                    await asyncio.wait_for(started.wait(), timeout=2)
                    workshop = {**scope._asdict(), "surface_id": "z" * 64, "generation": 1}
                    visual = await core.command(dict(method="workshop_state", **workshop))
                    receipt = {k: visual[k] for k in ("command_id", "turn_id", "core_epoch", "operation")}
                    stages = ["accepted", "started", "visual_committed"]
                    await core.command(dict(method="workshop_receipt", **workshop, **receipt, stages=stages))
                    write(core, scope, "archive", "archive", expected_version=1)
                    if restore:
                        write(core, scope, "restore", "restore", expected_version=2)
                    with self.assertRaisesRegex(Rejected, "scope_inactive|stale_presentation"):
                        await core.command(dict(method="workshop_receipt", **workshop, **receipt,
                                                stages=stages + ["completed"]))
                    release.set()
                    self.assertIsNone((await pending)["prefix"])
                    events = await core.command(dict(method="events", generation=core.generation, after=0, **target))
                    self.assertEqual(events["deltas"], [])
                    self.assertEqual(store.get("withdraw")["turn_state"], "cancelled")
                    self.assertEqual(store.get("peer-role")["turn_state"], "queued")
                    self.assertEqual(store.get("peer-conversation")["turn_state"], "queued")
                    self.assertEqual(store.identity.get(card["character_id"])["permission_version"], 1)

                    # Reconciliation receives the original identity and can only read cold evidence.
                    store.interrupted()
                    self.assertEqual(store.get("running")["turn_state"], "unknown")
                    observed = []

                    async def read_cold(session, targets):
                        observed.append((session, targets))
                        yield dict(messageId="message", turn=7, state="known", kind="completed",
                                   messages=[dict(messageId="late", text="must not commit")])

                    await core.reconcile(SimpleNamespace(reconcile_session=read_cold))
                    self.assertEqual(observed, [("test-session", [dict(messageId="message", turn=7, attemptId="original-attempt", terminal=True)])])
                    current = store.get("running")
                    self.assertEqual((current["turn_state"], current["attempt"], current["response"]),
                                     ("failed", "original-attempt", None))
                    history = store.conversations.history(scope, None, 20)["items"]
                    self.assertEqual([row["content"] for row in history if row["kind"] == "assistant"], ["prior reply"])


    async def test_driver_observes_generation_before_ready_delta_or_terminal(self):
        for kind in ("delta", "terminal"):
            with self.subTest(kind=kind), closing(Store(":memory:")) as store:
                _, scope = new_conversation(store)
                core = Core(SimpleNamespace(adapter="mock"), store)
                _, metadata = build(store, scope)
                store.submit("running", "prompts are separate from lifecycle writes", scope=scope)
                store.record_context("session", metadata, scope)
                store.claim("session")
                store.bound("running", "native-message")
                store.turn("running", 4)
                store.attempt("running", "first-attempt")
                core.active, core.context, core.scope = "running", metadata, scope
                core.deadline = asyncio.get_running_loop().time() + 4
                entered, release = asyncio.Event(), asyncio.Event()

                async def next_event():
                    entered.set()
                    await release.wait()
                    return {"event": kind, "sessionId": "session", "messageId": "native-message", "turn": 4,
                            "attemptId": "first-attempt", "text": "obsolete delta", "kind": "completed",
                            "messages": [{"messageId": "late", "text": "obsolete terminal"}]}

                driver = asyncio.create_task(core.drive(SimpleNamespace(next_event=next_event), "session", scope))
                await asyncio.wait_for(entered.wait(), timeout=1)
                # Both writes happen in one event-loop turn before drive observes the wake.
                write(core, scope, "archive", "archive", expected_version=1)
                write(core, scope, "restore", "restore", expected_version=2)
                release.set()
                self.assertTrue(await asyncio.wait_for(driver, timeout=1))
                self.assertEqual(store.get("running")["turn_state"], "failed")
                self.assertIsNone(store.get("running")["response"])
                self.assertFalse(core.deltas)
