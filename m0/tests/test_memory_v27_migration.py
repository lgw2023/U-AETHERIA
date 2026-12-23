"""Synthetic v26 backup, grant equivalence and transactional invalidation."""

from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0.hybrid_recall import PAGE_KEYS, epoch
from aetheria_m0.identity import Rejected, new_id
from aetheria_m0.store import Store
from m0.tests.hybrid_recall_benchmark import seed, setup
from m0.tests.test_memory import source
from m0.tests.test_memory_v26_migration import ledger, version


def views(db):
    return {
        name: sorted(tuple(row) for row in db.execute(f"SELECT * FROM {name}"))
        for name in ("eligible_assisted_recall", "memory_suppressed_turns")
    }


class Migration(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch("aetheria_m0.store.VERSION", 27))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fixture.sqlite"
        with patch("aetheria_m0.store.VERSION", 26), closing(Store(self.path)) as old:
            old.db.execute("PRAGMA journal_mode=WAL")
            self.scope = setup(old)
            peer = setup(old)
            with old.db:
                parent = seed(old, self.scope, 1, "parent")
                seed(old, self.scope, 2, "child", parents=[(parent, 1, "context")])
                gone = seed(old, self.scope, 3, "forgotten")
                seed(old, peer, 4, "different owner scope")
                revoked = seed(old, self.scope, 5, "withdrawn")
                old.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (revoked,))
            old.memory.review(self.scope.character_id, gone, new_id(), dict(action="forget", expected_version=1))
            self.before, self.grants = ledger(old.db), views(old.db)
            self.assertEqual(len(self.grants["eligible_assisted_recall"]), 3)
            self.assertEqual(len(self.grants["memory_suppressed_turns"]), 1)
            self.backup = self.path.with_suffix(".backup")
            with closing(sqlite3.connect(self.backup)) as backup:
                old.db.backup(backup)
        self.checksum = sha256(self.backup.read_bytes()).digest()

    def test_preserve_history_grants_and_backup(self):
        for _ in range(2):
            with closing(Store(self.path)) as current:
                db = current.db
                self.assertEqual(version(db), 27)
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                self.assertEqual(epoch(db), 0)
                snapshot = ledger(db)
                del snapshot["memory_recall_epoch"]
                self.assertEqual(snapshot, self.before)
                self.assertEqual(views(db), self.grants)
                queries = (
                    PAGE_KEYS,
                    "SELECT receipt FROM eligible_assisted_recall WHERE (memory_id,version)=(?,?)",
                    "SELECT 1 FROM memory_suppressed_turns WHERE (owner_id,character_id,operation)=(?,?,?)",
                )
                for query in queries:
                    plan = db.execute("EXPLAIN QUERY PLAN " + query, [None] * query.count("?"))
                    self.assertFalse([row[3] for row in plan if row[3].startswith("SCAN ")])
        with patch("aetheria_m0.store.VERSION", 26):
            with self.assertRaisesRegex(Rejected, "unsupported_version"):
                Store(self.path)
            self.assertEqual(self.checksum, sha256(self.backup.read_bytes()).digest())
            restored = self.path.with_suffix(".restore")
            with closing(sqlite3.connect(self.backup)) as src, closing(sqlite3.connect(restored)) as dst:
                src.backup(dst)
            with closing(Store(restored)) as old:
                self.assertEqual(version(old.db), 26)
                self.assertEqual(ledger(old.db), self.before)

    def test_interrupted_ddl_rolls_back_views_and_indexes(self):
        with patch("aetheria_m0.store.VERSION", 26), closing(Store(self.path)) as old:
            db = old.db

            def deny(action, *_):
                return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_CREATE_TRIGGER else sqlite3.SQLITE_OK

            db.set_authorizer(deny)
            with self.assertRaises(sqlite3.DatabaseError):
                old.migrate(27)
            db.set_authorizer(None)
            self.assertEqual(version(db), 26)
            self.assertEqual(ledger(db), self.before)
            self.assertEqual(views(db), self.grants)
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_schema WHERE name LIKE 'recall_%'").fetchone())
        with closing(Store(self.path)) as current:
            self.assertEqual(views(current.db), self.grants)

    def test_epoch_source_changes_and_rollback(self):
        with closing(Store(self.path)) as store:
            db = store.db
            first = epoch(db)
            source(store, self.scope, new_id(), "unrelated ordinary input")
            self.assertEqual(first, epoch(db))
            for sql in (
                "UPDATE assisted_recall SET enabled=0",
                "DELETE FROM assisted_recall",
                "UPDATE characters SET permission_version=permission_version+1",
                "UPDATE conversations SET context_generation=context_generation+1",
                "UPDATE conversation_turns SET withdrawn_at=1",
                "UPDATE turns SET state='failed'",
                "UPDATE operations SET input='private'",
                "UPDATE conversation_history SET content='replacement'",
                "UPDATE extraction_attempts SET status='cancelled'",
                "UPDATE memory_evidence SET permission_version=2",
                "UPDATE assisted_results SET rules_version='old'",
                "DELETE FROM memory_suppressed_sources",
                "DELETE FROM memory_invalidations",
            ):
                with self.subTest(sql=sql):
                    db.execute(sql)
                    self.assertGreater(epoch(db), first)
                    db.rollback()
                    self.assertEqual(epoch(db), first)
            with closing(sqlite3.connect(self.path)) as other, other:
                other.execute("UPDATE assisted_recall SET enabled=0")
            self.assertGreater(epoch(db), first)
            self.assertFalse(views(db)["eligible_assisted_recall"])
