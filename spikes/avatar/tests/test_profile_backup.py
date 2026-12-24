import fcntl
import json
import os
from pathlib import Path
import plistlib
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest

from aetheria_m0.memory_restore import protect
from aetheria_m0.store import Store, VERSION
from spikes.avatar import profile_backup as profile


class ProfileBackup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.state = self.root / "state"
        self.state.mkdir(mode=0o700)
        self.path = self.state / "core.sqlite"
        store = Store(self.path)
        self.addCleanup(store.close)
        self.path.chmod(0o600)
        self.db = store.db
        self.db.execute("CREATE TABLE sample(value TEXT)")
        self.db.execute("INSERT INTO sample VALUES('private-text-canary')")
        self.db.commit()
        self.out = self.root / "out"
        self.dest = self.root / "restored"

    def invoke(self, command="health", *args, error=None):
        source = ["--state", self.state] if command in ("health", "backup") else ["--archive", self.out]
        p = subprocess.run([sys.executable, "-B", "-S", "-E", "-m", "spikes.avatar.profile_backup",
                            command, *source, *args], capture_output=True, text=True, timeout=15,
                           cwd=Path(__file__).resolve().parents[3])
        self.assertEqual(p.stderr, "")
        self.assertNotIn("canary", p.stdout)
        self.assertNotIn(str(self.root), p.stdout)
        report = json.loads(p.stdout)
        self.assertEqual(report["format"], "u-aetheria.db-health-report-v1")
        self.assertEqual(report["error"], error, report)
        self.assertEqual(report["healthy"], error is None)
        self.assertEqual(p.returncode, int(error is not None))
        return report

    def backup(self, error=None):
        return self.invoke("backup", "--output", self.out, error=error)

    def test_wal(self):
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA wal_autocheckpoint=0")
        self.db.execute("PRAGMA cache_size=4")
        self.db.execute("INSERT INTO sample VALUES('committed')")
        self.db.commit()
        self.db.execute("INSERT INTO sample VALUES(zeroblob(100000))")
        def snapshot():
            return {p.name: p.read_bytes() for p in self.state.iterdir()}
        with (self.state/"core.lock").open("xb") as lock, (self.state/"host.lock").open("xb") as host:
            for f in (lock, host):
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            before = snapshot()
            self.assertGreater(len(before["core.sqlite-wal"]), 0)
            self.assertIn("core.sqlite-shm", before)
            self.backup()
            self.assertEqual(before, snapshot())
            self.assertTrue(self.db.in_transaction)
            self.db.rollback()
        db = sqlite3.connect(self.out/"core.sqlite")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "delete")
        self.assertEqual(db.execute("SELECT * FROM sample").fetchall(), [("private-text-canary",), ("committed",)])
        self.db.execute("INSERT INTO sample VALUES('still writable')")
        self.db.commit()

    def test_rollback_journal(self):
        self.db.execute("INSERT INTO sample VALUES('not committed')")
        self.backup()
        self.assertTrue(self.db.in_transaction)
        self.db.rollback()
        db = sqlite3.connect(self.out/"core.sqlite")
        self.addCleanup(db.close)
        self.assertEqual(db.execute("SELECT count(*) FROM sample").fetchone()[0], 1)

    def test_credential_refusal(self):
        self.db.execute("INSERT INTO sample VALUES(?)", ("sk-" + "x"*32,))
        self.db.commit()
        self.backup("credential_detected")
        self.assertFalse(self.out.exists())

    def test_concurrent_writer(self):
        self.db.execute("PRAGMA journal_mode=WAL")
        stop = threading.Event()
        commits = []
        def write():
            db = sqlite3.connect(self.path)
            try:
                while not stop.is_set():
                    with db:
                        db.executemany("INSERT INTO sample VALUES(?)", [("a",), ("b",)])
                    commits.append(1)
                    stop.wait(.005)
            finally:
                db.close()
        thread = threading.Thread(target=write)
        thread.start()
        try:
            self.backup()
        finally:
            stop.set()
            thread.join()
        self.assertGreater(len(commits), 1)
        db = sqlite3.connect(self.out/"core.sqlite")
        self.addCleanup(db.close)
        count = db.execute("SELECT count(*) FROM sample").fetchone()[0]
        self.assertGreater(count, 1)
        self.assertEqual(count % 2, 1)

    def test_health(self):
        report = self.invoke()
        self.assertEqual(report["schema_version"], VERSION)
        self.assertEqual(set(report["checks"].values()), {"ok"})
        self.assertGreater(report["bytes"], report["pages"])
        self.db.execute("PRAGMA user_version=30")
        self.invoke(error="unsupported_schema_version")

    def test_foreign_key(self):
        self.db.executescript("""PRAGMA foreign_keys=OFF;
            CREATE TABLE orphan(id REFERENCES characters(id));
            INSERT INTO orphan VALUES('private-text-canary');""")
        self.invoke(error="foreign_keys_failed")

    def test_fts(self):
        self.db.executescript("""CREATE VIRTUAL TABLE "canary""index" USING fts5(body);
            INSERT INTO "canary""index" VALUES('private-text-canary');""")
        self.invoke()
        self.db.execute('DELETE FROM "canary""index_data" WHERE id>10')
        self.db.commit()
        self.invoke(error="fts5_failed")

    def test_bad_page(self):
        page = self.db.execute("SELECT rootpage FROM sqlite_master WHERE name='sample'").fetchone()[0]
        size = self.db.execute("PRAGMA page_size").fetchone()[0]
        with self.path.open("r+b") as f:
            f.seek((page-1)*size)
            f.write(b"\xff")
        self.invoke(error="integrity_failed")

    def test_memory(self):
        protect(self.db)
        self.backup()
        self.assertTrue((self.out/profile.MARKER).is_file())
        (self.state/profile.MARKER).write_bytes(b"stale-canary")
        self.invoke(error="memory_restore_failed")

    def test_archive(self):
        ui = self.state / "Desktop"
        ui.mkdir()
        for name in ("live-route.json", "host.sock", "pairing", "token", "credential.key", "core.lock"):
            (self.state/name).write_text("sk-private-text-canary")
        (ui/"sound.plist").symlink_to(self.state/"token")
        (ui/"appearance.plist").write_bytes(plistlib.dumps({"zoomStep": 2, "secret": "canary"}))
        self.backup()
        self.assertEqual({p.name for p in self.out.rglob("*")},
                         {"Desktop", "manifest.json", "core.sqlite", "appearance.plist"})
        manifest = (self.out/"manifest.json").read_text()
        self.assertNotIn("canary", manifest)
        self.assertEqual(json.loads(manifest)["tables"]["sample"]["rows"], 1)
        self.invoke("verify")
        self.invoke("restore", "--target", self.dest)
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o700)
        self.assertEqual(plistlib.loads((self.dest/"Desktop/appearance.plist").read_bytes()), {"zoomStep": 2})
        self.invoke("restore", "--target", self.dest, error="target_exists")
        self.backup("target_exists")
        self.invoke("backup", "--output", ui/"new", error="nested_target")
        path = self.out/"manifest.json"
        modified = json.loads(manifest)
        modified["tables"]["sample"]["rows"] += 1
        path.write_text(json.dumps(modified))
        self.invoke("verify", error="table_mismatch")
        path.write_text(manifest)
        (self.out/"core.sqlite").write_bytes(b"bad")
        self.invoke("restore", "--target", self.root/"failed", error="checksum_mismatch")
        self.assertFalse((self.root/"failed").exists())

    def test_inventory(self):
        self.backup()
        path = self.out/"manifest.json"
        original = path.read_bytes()
        modified = json.loads(original)
        modified["files"]["../escape"] = "0"*64
        path.write_text(json.dumps(modified))
        self.invoke("verify", error="invalid_inventory")
        path.write_bytes(original)
        (self.out/"secret").touch()
        self.invoke("verify", error="invalid_inventory")
        (self.out/"secret").unlink()
        (self.out/"core.sqlite").unlink()
        (self.out/"core.sqlite").symlink_to(self.path)
        self.invoke("verify", error="file_access_failed")

    def test_boundaries(self):
        self.state.chmod(0o755)
        self.backup("unsafe_permissions")
        self.state.chmod(0o700)
        self.path.chmod(0o644)
        self.backup("unsafe_permissions")
        self.path.rename(self.root/"outside")
        self.path.symlink_to(self.root/"outside")
        self.backup("unsafe_file")
        self.assertFalse(self.out.exists())
        self.state.rename(self.root/"original")
        self.state.symlink_to(self.root/"original")
        self.backup("unsafe_directory")

    def test_racing_directory(self):
        with self.assertRaises(profile.Failure):
            with profile.workspace(self.state, self.out) as stage:
                (stage/"payload").touch()
                self.out.mkdir()
        self.assertEqual(list(self.out.iterdir()), [])
