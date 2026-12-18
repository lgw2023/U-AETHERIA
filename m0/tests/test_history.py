import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from aetheria_m0.history import FRAME_OVERHEAD, MAX_TURNS, TOKEN_BUDGET, build, encode
from aetheria_m0.store import Store, VERSION


def create_v1(path):
    with sqlite3.connect(path) as db:
        db.executescript(Path("aetheria_m0/migrations/001.sql").read_text())
        db.executescript("""
            PRAGMA user_version=1;
            INSERT INTO operations VALUES ('previous','full user text',NULL,NULL),
                ('later','saved queue prompt',NULL,NULL), ('uncertain','unresolved',NULL,NULL);
            INSERT INTO queue VALUES (4,'later');
            INSERT INTO turns VALUES ('previous','m0-11111111111111111111111111111111','user-1',1,'attempt-1','completed'),
                ('uncertain','m0-11111111111111111111111111111111','user-2',2,'attempt-2','running');
            INSERT INTO messages VALUES ('previous','full assistant text');
            INSERT INTO tool_executions VALUES ('previous','call-old','succeeded',29),
                ('uncertain','call-uncertain','unknown',NULL);
        """)


class MigrationTests(unittest.TestCase):
    def test_migrate_v1_and_reopen_preserves_identity_and_queue(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "core.sqlite"
            create_v1(path)
            inode = path.stat().st_ino
            store = Store(path)
            try:
                self.assertEqual(path.stat().st_ino, inode)
                self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], VERSION)
                self.assertFalse(store.db.execute("PRAGMA foreign_key_check").fetchall())
                prior = store.get("previous")
                self.assertEqual((prior["session"], prior["message"], prior["turn"], prior["attempt"]),
                                 ("m0-11111111111111111111111111111111", "user-1", 1, "attempt-1"))
                self.assertEqual(prior["response"], "full assistant text")
                self.assertEqual(prior["tools"][0]["evidence_seq"], 29)
                self.assertEqual(prior["tools"][0]["effect_class"], "legacy_unclassified")
                self.assertEqual(store.get("later")["turn_state"], "queued")
                store.interrupted()
                self.assertEqual(store.get("uncertain")["turn_state"], "unknown")
                self.assertEqual(store.get("uncertain")["effect_state"], "unknown")
                self.assertEqual(store.claim("m0-current"), ("later", "saved queue prompt", None))
                saved = [tuple(row) for row in store.db.execute("SELECT * FROM conversation_history ORDER BY seq")]
            finally:
                store.close()
            reopened = Store(path)
            try:
                self.assertEqual([tuple(row) for row in reopened.db.execute(
                    "SELECT * FROM conversation_history ORDER BY seq"
                )], saved)
            finally:
                reopened.close()

    def test_migration_failure_rolls_back_table_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "core.sqlite"
            create_v1(path)
            with sqlite3.connect(path) as db:
                db.execute("CREATE TABLE conversation_history(reserved TEXT)")
            with self.assertRaises(sqlite3.OperationalError):
                Store(path)
            with sqlite3.connect(path) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT * FROM tool_executions WHERE operation='previous'").fetchone(),
                                 ("previous", "call-old", "succeeded", 29))
                self.assertEqual(db.execute("SELECT operation FROM queue").fetchone(), ("later",))
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.ordinal = 0

    def turn(self, operation, content, terminal="completed", reply="full reply"):
        store = self.store
        self.ordinal += 1
        store.submit(operation, content)
        store.claim("m0-session")
        store.bound(operation, "user-" + operation)
        store.turn(operation, self.ordinal)
        if terminal != "running":
            messages = [{"messageId": "reply-" + operation, "text": reply}] if terminal == "completed" else []
            store.settle(operation, terminal, messages)

    def test_projection_does_not_turn_tool_success_into_a_completed_reply(self):
        self.turn("ok", "original marker <&>", reply="reply {{literal}}")
        self.turn("cancel", "cancelled input", "cancelled")
        self.turn("bad", "failed input", "failed")
        self.turn("old", "unresolved request", "running")
        with self.store.db:
            self.store.tool("old", "readable-call", arguments="unavailable-private-args", native_seq=3)
            self.store.tool("old", "uncertain-call", native_seq=4)
            self.assertFalse(self.store.tool("old", "readable-call"))
            self.store.receipt("old", "readable-call", {"state": "succeeded", "source": "dsh-session-log",
                                                       "eventSeq": 7, "result": "internal result"})
            self.store.receipt("old", "uncertain-call", {"state": "unknown", "outcome": "failed",
                                                        "source": "dsh-session-log", "eventSeq": 8})
        self.store.interrupted()
        result, metadata = build(self.store)
        self.assertEqual([turn["state"] for turn in result["turns"]], ["completed", "cancelled", "failed", "unknown"])
        self.assertEqual(result["turns"][0]["entries"], [
            {"role": "user", "text": "original marker <&>"}, {"role": "assistant", "text": "reply {{literal}}"},
        ])
        self.assertEqual(result["turns"][1]["entries"], [{"role": "user", "text": "cancelled input"}])
        self.assertEqual([entry["status"] for entry in result["turns"][-1]["entries"]], ["succeeded", "unknown"])
        serialized = encode(result).decode("ascii")
        for hidden in ("unresolved request", "readable-call", "unavailable-private-args", "internal result", "<&>"):
            self.assertNotIn(hidden, serialized)
        self.assertEqual(json.loads(serialized), result)
        actual = self.store.get("old")
        self.assertEqual(actual["turn_state"], "unknown")
        self.assertEqual(actual["tools"][1]["result_state"], "failed")
        self.assertEqual(actual["tools"][0]["evidence_seq"], 7)
        self.assertEqual([build(self.store)[1]["hash"] for _ in range(3)], [metadata["hash"]] * 3)
        self.assertEqual(sum(row[0] for row in self.store.db.execute(
            "SELECT count(*) FROM conversation_history WHERE operation='old' AND kind='tool_result'"
        )), 2)

    def test_independent_count_and_token_caps_never_delete_entries(self):
        for i in range(MAX_TURNS + 7):
            self.turn(str(i), f"turn {i}")
        initial, metadata = build(self.store)
        self.assertEqual((metadata["included_turns"], metadata["omitted_turns"]), (MAX_TURNS, 7))
        self.assertEqual(initial["turns"][0]["entries"][0]["text"], "turn 7")
        for i in range(3):
            self.turn(f"large-{i}", "漢" * 650, reply="x" * 800)
        limited, metadata = build(self.store)
        self.assertEqual(metadata["included_turns"], 1)
        self.assertGreater(metadata["omitted_turns"], 7)
        self.assertLessEqual(metadata["estimated_tokens"], TOKEN_BUDGET)
        self.assertLessEqual(len(encode(limited["turns"])) + FRAME_OVERHEAD, TOKEN_BUDGET)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM conversation_history").fetchone()[0],
                         3 * (MAX_TURNS + 10))
        self.assertEqual(metadata["last_seq"], limited["turns"][-1]["seq"])


class ScopedCounts(unittest.TestCase):
    def test_withdrawn_failures_do_not_advance_cutoff_or_create_omissions(self):
        from aetheria_m0.history import scoped_history, last_user_seq
        from m0.tests.test_identity_conversation import new_conversation
        store = Store(":memory:")
        self.addCleanup(store.close)
        _, scope = new_conversation(store)
        empty = build(store, scope)
        for op in ("one", "middle", "last"):
            store.submit(op, op, scope=scope)
            store.record_context(op, build(store, scope)[1], scope)
            store.claim(op)
            store.bound(op, "user")
            store.turn(op, 1)
            store.settle(op, "failed", [])
            if op == "one":
                first = build(store, scope)
        seq = last_user_seq(store, scope)
        for operation, total in (("middle", 2), ("last", 1), ("one", 0)):
            with store.db:
                store.db.execute("UPDATE conversation_turns SET withdrawn_at=1 WHERE operation=?", (operation,))
            count, high, rows = scoped_history(store, scope)
            self.assertEqual((count, len(rows)), (total, total))
            self.assertEqual(last_user_seq(store, scope), seq)
            doc, meta = build(store, scope)
            self.assertEqual(doc["as_of_seq"], high)
            if total != 2:
                prior, old = first if total else empty
                self.assertEqual(doc, prior)
                self.assertEqual(meta["hash"], old["hash"])
                self.assertEqual(meta["omitted_turns"], old["omitted_turns"])
