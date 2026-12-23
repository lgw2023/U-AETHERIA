"""v28 backups, old consent and atomic migration failure."""
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0.identity import Rejected
from aetheria_m0.store import Store
from m0.tests.hybrid_recall_benchmark import seed, setup
from m0.tests.test_memory_v26_migration import ledger, version


class Migration(unittest.TestCase):
    def test_restore_and_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "core.sqlite"
            backup = path.with_suffix(".backup")
            with patch("aetheria_m0.store.VERSION", 28), closing(Store(path)) as old:
                scope = setup(old)
                with old.db:
                    mid = seed(old, scope, 1, "模拟旧记录")
                    old.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (mid,))
                before = ledger(old.db)
                with closing(sqlite3.connect(backup)) as dst:
                    old.db.backup(dst)
            read = Path.read_text
            with patch.object(Path, "read_text", lambda p: read(p) + "\nINSERT INTO missing VALUES(1);"):
                with self.assertRaises(sqlite3.OperationalError):
                    Store(path)
            for file in (path, backup):
                with closing(sqlite3.connect(file)) as db:
                    self.assertEqual(version(db), 28)
                    self.assertEqual(ledger(db), before)
            for _ in range(2):
                with closing(Store(path)) as store:
                    db = store.db
                    self.assertEqual(version(db), 31)
                    self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                    after = ledger(db)
                    for name, rows in before.items():
                        self.assertEqual(after[name], rows)
                    meta = db.execute("SELECT * FROM memory_version_policy WHERE memory_id=?", (mid,)).fetchone()
                    self.assertTrue(meta["denied"])
                    self.assertIsNone(meta["policy_id"])
                    self.assertFalse(db.execute("SELECT 1 FROM eligible_assisted_recall").fetchone())
            with patch("aetheria_m0.store.VERSION", 28), self.assertRaisesRegex(Rejected, "unsupported_version"):
                Store(path)
