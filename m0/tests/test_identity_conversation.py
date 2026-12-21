"""Tests for the scoped authority and migration from the actual M0.2 schema."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0.history import build
from aetheria_m0.identity import LEGACY
from aetheria_m0.store import Rejected, Store, VERSION

MIGRATIONS = Path(__file__).resolve().parents[2] / "aetheria_m0" / "migrations"
LEGACY_MARKER = "legacy-private-marker"
LEGACY_TABLES = ("operations", "queue", "turns", "messages", "tool_executions", "conversation_history",
                 "context_builds")


def create_v2(path):
    with sqlite3.connect(path) as db:
        db.execute("PRAGMA foreign_keys=ON")
        for version in (1, 2):
            db.executescript((MIGRATIONS / f"{version:03d}.sql").read_text())
        db.executescript(f"""
            PRAGMA user_version=2;
            INSERT INTO operations VALUES ('legacy-op','remember:{LEGACY_MARKER}',NULL,NULL);
            INSERT INTO turns VALUES ('legacy-op','m0-11111111111111111111111111111111',
                                      'legacy-user',1,'legacy-attempt','completed');
            INSERT INTO messages VALUES ('legacy-op','confirmed:{LEGACY_MARKER}');
            INSERT INTO tool_executions VALUES
              ('legacy-op','legacy-call','spike_effect','synthetic_local','succeeded','succeeded',11);
            INSERT INTO conversation_history VALUES
              (1,'legacy-op','user','user','core','m0-11111111111111111111111111111111',
               'legacy-user',2,'remember:{LEGACY_MARKER}',NULL),
              (2,'legacy-op','tool_call:legacy-call','tool_call','dsh',NULL,'legacy-call',9,NULL,NULL),
              (3,'legacy-op','tool_result:legacy-call','tool_result','dsh_session_log',NULL,'legacy-call',11,NULL,'succeeded'),
              (4,'legacy-op','assistant:legacy-assistant','assistant','dsh',NULL,'legacy-assistant',13,
               'confirmed:{LEGACY_MARKER}',NULL),
              (5,'legacy-op','terminal:completed','terminal','dsh',NULL,'legacy-user',14,NULL,'completed');
            INSERT INTO context_builds VALUES ('m0-11111111111111111111111111111111','{{"version":1}}');
        """)


def legacy_rows(db):
    return {table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid")]
            for table in LEGACY_TABLES}


def new_conversation(store, name="同名"):
    char = store.identity.create({"display_name": name})
    convo = store.conversations.create(char["character_id"])
    return char, store.conversations.scope(char["character_id"], convo["conversation_id"])


def complete(store, scope, op, text, assistant):
    store.submit(op, text, scope=scope)
    session = "session-" + op
    store.record_context(session, build(store, scope)[1], scope)
    store.claim(session)
    store.bound(op, "native-user")
    store.turn(op, 1)
    store.settle(op, "completed", [{"messageId": "native-assistant", "text": assistant, "occurredAt": 42}])


class IdentityConversationTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)

    def test_manual_retry_is_scoped_atomic_and_idempotent(self):
        from aetheria_m0.store import retry_key
        store = self.store
        _, scope = new_conversation(store)
        _, other = new_conversation(store)
        store.submit("lost", "原输入", scope=scope)
        store.record_context("session", build(store, scope)[1], scope)
        store.claim("session")
        with self.assertRaises(Rejected):
            store.retry_input(scope, "lost")
        store.interrupted()
        key = retry_key("lost")
        self.assertEqual(store.retry_input(scope, "lost"), "原输入")
        with self.assertRaises(Rejected):
            store.retry_input(other, "lost")
        def click(text="原输入", operation=key):
            return store.submit(operation, text, scope=scope, retry_of="lost")
        with self.assertRaises(Rejected):
            click("不同输入")
        with self.assertRaises(Rejected):
            click(operation="different")
        for sql in ("UPDATE conversations SET context_generation=2", "UPDATE turns SET state='completed'",
                    "INSERT INTO messages VALUES ('lost','迟到的回复')"):
            store.db.execute("SAVEPOINT changed")
            store.db.execute(sql)
            with self.assertRaises(Rejected):
                store.retry_input(scope, "lost")
            store.db.execute("ROLLBACK TO changed")
            store.db.execute("RELEASE changed")
        self.assertTrue(click())
        self.assertFalse(click())
        self.assertEqual(store.queued(), 1)

    def test_identity_copy_versions_and_archive_withdrawal(self):
        store = self.store
        a, scope = new_conversation(store)
        b, other = new_conversation(store)
        self.assertEqual(a["display_name"], b["display_name"])
        self.assertNotEqual(a["character_id"], b["character_id"])
        self.assertNotEqual(a["actor_id"], b["actor_id"])
        character = a["character_id"]
        edited = store.identity.edit(character, {"model_ref": "model-b", "outfit_ref": "outfit-b"}, 1)
        self.assertEqual(edited["character_id"], character)
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            store.identity.edit(character, {"display_name": "raced"}, 1)
        complete(store, scope, "old", "private", "personal")
        copied = store.identity.copy(character, None)
        self.assertNotEqual(copied["character_id"], character)
        self.assertIsNone(copied["model_ref"])
        self.assertIsNone(copied["outfit_ref"])
        empty = store.conversations.create(copied["character_id"])
        self.assertFalse(store.conversations.history(
            store.conversations.scope(copied["character_id"], empty["conversation_id"]), None, 20)["items"])
        store.submit("pending-a", "still kept", scope=scope)
        store.submit("pending-b", "other choice", scope=other)
        archived = store.identity.set_state(character, "archived", edited["version"], store.withdraw_queued)
        self.assertEqual(store.get("pending-a")["turn_state"], "cancelled")
        self.assertEqual(store.get("pending-b")["turn_state"], "queued")
        with self.assertRaisesRegex(Rejected, "archived"):
            store.submit("late", "new", scope=scope)
        with self.assertRaisesRegex(Rejected, "archived"):
            store.conversations.create(character)
        restored = store.identity.set_state(character, "active", archived["version"], store.withdraw_queued)
        self.assertEqual((restored["character_id"], restored["actor_id"]), (character, a["actor_id"]))
        self.assertGreater(restored["permission_version"], a["permission_version"])
        self.assertEqual(store.get("pending-a")["turn_state"], "cancelled")
        store.conversations.set_state(scope, "archived", store.withdraw_queued)
        self.assertFalse(store.conversations.active(scope))
        self.assertEqual(store.conversations.set_state(scope, "active", store.withdraw_queued)["conversation_id"],
                         scope.conversation_id)

    def test_conversation_picker_pages_within_character(self):
        a, scope = new_conversation(self.store)
        _, other = new_conversation(self.store)
        ids = {scope.conversation_id}
        for _ in range(16):
            ids.add(self.store.conversations.create(a["character_id"])["conversation_id"])
        page = self.store.conversations.list(a["character_id"], None)
        tail = self.store.conversations.list(a["character_id"], page["next_cursor"])
        self.assertEqual(len(page["items"]), 16)
        self.assertIsNone(tail["next_cursor"])
        self.assertEqual({row["conversation_id"] for row in page["items"] + tail["items"]}, ids)
        self.store.conversations.set_state(scope, "archived", self.store.withdraw_queued)
        self.assertEqual(self.store.conversations.status(scope)["state"], "archived")
        self.assertEqual(self.store.conversations.status(other)["current"], None)

    def test_source_actor_and_subject_are_scoped_and_hash_stable(self):
        store = self.store
        a, scope = new_conversation(store)
        b, other = new_conversation(store)
        complete(store, scope, "first", "private A", "I guess something about you")
        before = build(store, scope)
        complete(store, other, "second", "private B", "other response")
        self.assertEqual(before, build(store, scope))
        self.assertEqual(build(store, LEGACY)[0]["turns"], [])
        self.assertNotIn("private B", str(before[0]))
        self.assertIs(store.submit("first", "private A", scope=scope), False)
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            store.submit("first", "private A", scope=other)
        page = store.conversations.history(scope, None, 1)
        user = page["items"][0]
        self.assertEqual(user["actor_id"], store.identity.owner()["actor_id"])
        self.assertIsNone(user["subject_actor_id"])
        with self.assertRaisesRegex(Rejected, "invalid_cursor"):
            store.conversations.history(other, page["next_cursor"], 1)
        with self.assertRaisesRegex(Rejected, "not_found"):
            store.conversations.scope(b["character_id"], scope.conversation_id)
        following = store.conversations.history(scope, page["next_cursor"], 1)["items"][0]
        self.assertEqual(following["actor_id"], a["actor_id"])
        self.assertEqual(following["turn_id"], user["turn_id"])
        self.assertNotEqual(following["source_event_id"], user["source_event_id"])
        self.assertNotEqual(following["message_id"], user["message_id"])
        self.assertIsNone(following["subject_actor_id"])
        self.assertEqual(following["occurred_at"], 42)
        self.assertEqual(following["timestamp_source"], "dsh_event")
        self.assertEqual(before[1]["experience_refs"], [user["source_event_id"], following["source_event_id"]])
        # A fresh source row with a different role's actor must fail even under the same Owner.
        tool_op = "tool-first"
        store.submit(tool_op, "tool:known", scope=scope)
        store.record_context("tool-session", before[1], scope)
        store.claim("tool-session")
        store.bound(tool_op, "user-tool")
        store.turn(tool_op, 1)
        store.tool(tool_op, "known")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "experience actor out of scope"), store.db:
            store.db.execute("DELETE FROM experience_sources WHERE operation=?", (tool_op,))
            store.db.execute("""
                INSERT INTO experience_sources
                SELECT 'bad','bad-message',h.seq,q.operation,q.owner_id,q.character_id,?,NULL,q.conversation_id,q.id,1,1,'core_received'
                FROM conversation_turns q JOIN conversation_history h ON h.operation=q.operation
                WHERE q.operation=? AND h.kind='user'
            """, (b["actor_id"], tool_op))
        with self.assertRaises(sqlite3.IntegrityError), store.db:
            store.db.execute("INSERT INTO context_builds VALUES ('bad-scope','{}')")
            store.db.execute("INSERT INTO conversation_contexts VALUES ('bad-scope',?,?,?)",
                             (scope.owner_id, other.character_id, scope.conversation_id))
        store.receipt(tool_op, "known", {"state": "succeeded", "eventSeq": 6, "source": "dsh-session-log"})
        store.interrupted()
        last = build(store, scope)[0]["turns"][-1]
        self.assertEqual(last["entries"], [{"role": "tool", "name": "spike_effect", "status": "succeeded"}])
        self.assertEqual(len(last["experience_refs"]), 1)
        e = store.db.execute("SELECT actor_id,subject_actor_id FROM experience_sources WHERE source_event_id=?",
                             (last["experience_refs"][0],)).fetchone()
        self.assertNotEqual(e["actor_id"], a["actor_id"])
        self.assertEqual(e["subject_actor_id"], a["actor_id"])


class ScopedMigrationTests(unittest.TestCase):
    def test_v2_rows_remain_unassigned_and_identical_after_upgrade(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "core.sqlite"
            create_v2(path)
            with sqlite3.connect(path) as db:
                db.execute("INSERT INTO operations VALUES ('queued-legacy','pending v2',NULL,NULL)")
                db.execute("INSERT INTO queue(operation) VALUES ('queued-legacy')")
                db.execute("""
                    INSERT INTO conversation_history(operation,entry_key,kind,source,content)
                    VALUES ('queued-legacy','user','user','core','pending v2')
                """)
                before = legacy_rows(db)
            inode = path.stat().st_ino
            store = Store(path)
            _, scope = new_conversation(store)
            self.assertEqual(legacy_rows(store.db), before)
            self.assertEqual(inode, path.stat().st_ino)
            self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], VERSION)
            self.assertFalse(store.db.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(len(build(store, scope)[0]["turns"]), 0)
            self.assertEqual(len(build(store)[0]["turns"]), 1)
            self.assertEqual(store.get("legacy-op")["ownership"], "legacy/unassigned")
            self.assertEqual(store.get("queued-legacy")["turn_state"], "queued")
            self.assertEqual(store.db.execute("SELECT count(*) FROM experience_sources").fetchone()[0], 0)
            owner = store.identity.owner()
            store.close()
            reopened = Store(path)
            self.assertEqual(reopened.identity.owner(), owner)
            reopened.close()

    def test_v3_error_rolls_back_v2_without_partial_schema(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "core.sqlite"
            create_v2(path)
            with sqlite3.connect(path) as db:
                before = legacy_rows(db)
            sql = (MIGRATIONS / "003.sql").read_text()
            with patch.object(Path, "read_text", return_value=sql + "\nINSERT INTO absent VALUES (1);"):
                with self.assertRaises(sqlite3.OperationalError):
                    Store(path)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
                self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='characters'").fetchone())
                self.assertEqual(legacy_rows(db), before)


class RetryHostTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_submit_forwards_the_retry_reference(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, Mock
        from aetheria_m0.host import Host
        host = Host(SimpleNamespace(), [])
        host.core = AsyncMock()
        for method in ("submit", "get"):
            fields = dict(operation="new", retry_of="lost", character_id="a", conversation_id="b", owner_id="owner")
            with patch("aetheria_m0.host.receive", new=AsyncMock(return_value=dict(method=method, **fields))), \
                    patch("aetheria_m0.host.send", new=AsyncMock()):
                await host.connection(None, Mock())
            if method == "get":
                fields.pop("retry_of")
            host.core.call.assert_awaited_with(method, fields)
