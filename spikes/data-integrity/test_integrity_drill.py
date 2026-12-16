#!/usr/bin/env python3
"""integrity_drill.py 的合成库专项测试（不访问任何真实数据库）。"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import integrity_drill as drill  # noqa: E402

SCRIPT = HERE / "integrity_drill.py"


def open_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def restored_facts(path: Path) -> dict[str, object]:
    conn = open_ro(path)
    try:
        counts = {
            table: int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
            for table in ("drill_meta", "parents", "children")
        }
        nonce = conn.execute(
            "SELECT value FROM drill_meta WHERE key='nonce'"
        ).fetchone()[0]
        ids = [
            int(row[0])
            for row in conn.execute(
                "SELECT id FROM children WHERE id IN (1001, 1002, 9999) ORDER BY id"
            ).fetchall()
        ]
        return {"counts": counts, "nonce": nonce, "ids": ids}
    finally:
        conn.close()


class IntegrityDrillTests(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(drill.prune_runtime_root)

    def new_ws(self) -> drill.Workspace:
        ws = drill.Workspace.create()
        self.addCleanup(ws.cleanup)
        return ws

    def start_child(
        self, script: str, args: list[str]
    ) -> subprocess.Popen[str]:
        proc = drill._start_child_script(script, args)
        self.addCleanup(drill._terminate_child, proc)
        return proc

    def run_child_json(self, script: str, args: list[str]) -> dict[str, object]:
        proc = drill._run_child_script(script, args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        self.assertTrue(lines, proc.stdout + proc.stderr)
        return json.loads(lines[-1])

    def test_normal_check_backup_restore_source_unchanged(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        source_before = drill._source_file_hashes(ws)

        check = drill.check_database(ws)
        self.assertTrue(check.ok, check.error)
        self.assertEqual(check.integrity, ["ok"])
        self.assertEqual(check.foreign_keys, [])
        self.assertTrue(check.synthetic_ok)

        backup_result = drill.backup_database(ws, "normal")
        self.assertEqual(backup_result.path, ws.backup_root / "normal")
        self.assertEqual(
            sorted(p.name for p in backup_result.path.iterdir()),
            ["backup.json", "backup.sqlite3"],
        )
        self.assertEqual(list(ws.backup_root.glob(f"{drill.STAGING_BACKUP_PREFIX}*")), [])
        self.assertEqual(list(ws.backup_root.glob(".*")), [])

        verification = drill.verify_backup(ws, "normal")
        self.assertTrue(verification.ok, verification.errors)
        self.assertTrue(drill.verify_backup(ws, "normal").ok)
        meta = verification.metadata
        self.assertIsNotNone(meta)
        assert meta is not None
        backup_db = backup_result.path / "backup.sqlite3"
        self.assertEqual(
            meta["sha256"], hashlib.sha256(backup_db.read_bytes()).hexdigest()
        )
        self.assertEqual(meta["database_size_bytes"], backup_db.stat().st_size)
        self.assertEqual(meta["format"], drill.BACKUP_FORMAT)
        self.assertEqual(meta["format_version"], drill.FORMAT_VERSION)
        self.assertIs(meta["synthetic_only"], True)
        self.assertEqual(meta["workspace_id"], ws.workspace_id)
        self.assertEqual(meta["nonce"], ws.nonce)
        self.assertEqual(meta["digest_algorithm"], "sha256")
        self.assertEqual(meta["integrity_check"], "ok")
        self.assertEqual(meta["foreign_key_check"], "ok")
        self.assertEqual(meta["source"]["journal_mode"], "delete")
        self.assertEqual(
            meta["synthetic_summary"]["row_counts"],
            {"drill_meta": 3, "parents": 3, "children": drill.BASE_CHILD_COUNT},
        )

        backup_before_restore = drill._tree_snapshot(backup_result.path)
        restored = drill.restore_backup(ws, "normal")
        self.assertTrue(restored.check.ok, restored.check.error)
        self.assertEqual(restored.target.parent, ws.restore_root)
        self.assertEqual(restored.sha256, meta["sha256"])
        self.assertEqual(
            hashlib.sha256(restored.target.read_bytes()).hexdigest(), meta["sha256"]
        )
        facts = restored_facts(restored.target)
        self.assertEqual(
            facts["counts"],
            {"drill_meta": 3, "parents": 3, "children": drill.BASE_CHILD_COUNT},
        )
        self.assertEqual(facts["nonce"], ws.nonce)
        self.assertEqual(facts["ids"], [])
        for suffix in drill.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(restored.target) + suffix))
        self.assertEqual(list(ws.restore_root.glob(f"{drill.STAGING_RESTORE_PREFIX}*")), [])
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(backup_result.path), backup_before_restore)
        self.assertTrue(drill.check_database(ws).ok)

    def test_wal_committed_included_uncommitted_excluded(self) -> None:
        ws = self.new_ws()
        with drill.WalWriteSession(ws) as session:
            self.assertTrue(session.wal_path.exists())
            wal_size = session.wal_path.stat().st_size
            self.assertGreater(wal_size, 0)
            before = drill._source_file_hashes(ws)

            check = drill.check_database(ws)
            self.assertTrue(check.ok, check.error)
            self.assertEqual(check.foreign_keys, [])
            source_reader = open_ro(ws.source_path)
            try:
                self.assertEqual(
                    source_reader.execute("SELECT COUNT(*) FROM children").fetchone()[0],
                    drill.WAL_CHILD_COUNT,
                )
                self.assertEqual(
                    [
                        row[0]
                        for row in source_reader.execute(
                            "SELECT id FROM children WHERE id IN (1001,1002,9999) ORDER BY id"
                        )
                    ],
                    [1001, 1002],
                )
            finally:
                source_reader.close()

            backup = drill.backup_database(ws, "wal")
            verification = drill.verify_backup(ws, "wal")
            self.assertTrue(verification.ok, verification.errors)
            assert verification.metadata is not None
            self.assertEqual(verification.metadata["source"]["journal_mode"], "wal")
            self.assertEqual(
                verification.metadata["synthetic_summary"]["row_counts"]["children"],
                drill.WAL_CHILD_COUNT,
            )

            restored = drill.restore_backup(ws, "wal")
            self.assertTrue(restored.check.ok, restored.check.error)
            facts = restored_facts(restored.target)
            self.assertEqual(facts["counts"]["children"], drill.WAL_CHILD_COUNT)
            self.assertEqual(facts["ids"], [1001, 1002])
            self.assertEqual(restored.sha256, backup.metadata["sha256"])
            restored_conn = open_ro(restored.target)
            try:
                self.assertEqual(
                    restored_conn.execute("PRAGMA journal_mode").fetchone()[0],
                    "delete",
                )
            finally:
                restored_conn.close()
            for suffix in drill.SIDECAR_SUFFIXES:
                self.assertFalse(os.path.lexists(str(restored.target) + suffix))

            assert session.uncommitted is not None
            self.assertEqual(
                session.uncommitted.execute(
                    "SELECT COUNT(*) FROM children WHERE id=?", (drill.WAL_UNCOMMITTED_ID,)
                ).fetchone()[0],
                1,
            )
            self.assertEqual(drill._source_file_hashes(ws), before)
        post = drill.check_database(ws)
        self.assertTrue(post.ok, post.error)
        facts_after = restored_facts(ws.source_path)
        self.assertEqual(facts_after["counts"]["children"], drill.WAL_CHILD_COUNT)
        self.assertEqual(facts_after["ids"], [1001, 1002])
        self.assertTrue(drill.verify_backup(ws, "wal").ok)
        self.assertTrue(drill.check_database(ws, restored.target).ok)

    def test_corrupted_database_rejected_without_publish(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.inject_corruption(ws)
        before = drill._source_file_hashes(ws)
        result = drill.check_database(ws)
        self.assertFalse(result.ok)
        self.assertTrue(result.error)
        with self.assertRaises(drill.DrillError):
            drill.backup_database(ws, "corrupt")
        self.assertFalse(os.path.lexists(ws.backup_root / "corrupt"))
        self.assertEqual(list(ws.backup_root.iterdir()), [])
        self.assertEqual(drill._source_file_hashes(ws), before)

    def test_truncated_database_rejected_without_publish(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.inject_truncation(ws)
        before = drill._source_file_hashes(ws)
        result = drill.check_database(ws)
        self.assertFalse(result.ok)
        self.assertTrue(result.error)
        with self.assertRaises(drill.DrillError):
            drill.backup_database(ws, "truncated")
        self.assertFalse(os.path.lexists(ws.backup_root / "truncated"))
        self.assertEqual(list(ws.backup_root.iterdir()), [])
        self.assertEqual(drill._source_file_hashes(ws), before)

    def test_foreign_key_anomaly_detected_and_backup_rejected(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.inject_foreign_key_orphan(ws)
        before = drill._source_file_hashes(ws)
        result = drill.check_database(ws)
        self.assertFalse(result.ok)
        self.assertEqual(result.integrity, ["ok"])
        self.assertEqual(len(result.foreign_keys), 1)
        self.assertEqual(result.foreign_keys[0][0], "children")
        self.assertEqual(result.foreign_keys[0][2], "parents")
        with self.assertRaises(drill.VerificationError):
            drill.backup_database(ws, "fk")
        self.assertFalse(os.path.lexists(ws.backup_root / "fk"))
        self.assertEqual(list(ws.backup_root.iterdir()), [])
        self.assertEqual(drill._source_file_hashes(ws), before)

    def test_tampered_and_corrupted_backups_rejected(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.backup_database(ws, "clean")
        clean_before = drill._tree_snapshot(ws.backup_root / "clean")
        self.assertTrue(drill.verify_backup(ws, "clean").ok)

        drill.backup_database(ws, "bad-db")
        bad_db = ws.backup_root / "bad-db" / "backup.sqlite3"
        data = bytearray(bad_db.read_bytes())
        data[len(data) // 2] ^= 0x01
        bad_db.write_bytes(bytes(data))
        rejected = drill.verify_backup(ws, "bad-db")
        self.assertFalse(rejected.ok)
        self.assertTrue(
            any("sha256" in item or "size" in item for item in rejected.errors),
            rejected.errors,
        )
        with self.assertRaises(drill.VerificationError):
            drill.restore_backup(ws, "bad-db")

        drill.backup_database(ws, "bad-hash")
        meta_path = ws.backup_root / "bad-hash" / "backup.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["sha256"] = "0" * 64
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        self.assertFalse(drill.verify_backup(ws, "bad-hash").ok)
        with self.assertRaises(drill.VerificationError):
            drill.restore_backup(ws, "bad-hash")

        drill.backup_database(ws, "bad-summary")
        meta_path = ws.backup_root / "bad-summary" / "backup.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["synthetic_summary"]["row_counts"]["children"] += 1
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        summary_verification = drill.verify_backup(ws, "bad-summary")
        self.assertFalse(summary_verification.ok)
        self.assertTrue(
            any("synthetic_summary" in item for item in summary_verification.errors),
            summary_verification.errors,
        )
        with self.assertRaises(drill.VerificationError):
            drill.restore_backup(ws, "bad-summary")

        drill.backup_database(ws, "extra-wal")
        (ws.backup_root / "extra-wal" / "backup.sqlite3-wal").write_bytes(b"STALE")
        extra_verification = drill.verify_backup(ws, "extra-wal")
        self.assertFalse(extra_verification.ok)
        self.assertTrue(
            any("unexpected file" in item for item in extra_verification.errors),
            extra_verification.errors,
        )
        with self.assertRaises(drill.VerificationError):
            drill.restore_backup(ws, "extra-wal")

        self.assertEqual(list(ws.restore_root.iterdir()), [])
        self.assertTrue(drill.verify_backup(ws, "clean").ok)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "clean"), clean_before)
        restored = drill.restore_backup(ws, "clean")
        self.assertTrue(restored.check.ok)

    def test_backup_refuses_existing_target(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.backup_database(ws, "keep")
        keep_before = drill._tree_snapshot(ws.backup_root / "keep")
        source_before = drill._source_file_hashes(ws)
        with self.assertRaises(drill.SafetyError):
            drill.backup_database(ws, "keep")
        occupied = ws.backup_root / "occupied"
        occupied.mkdir()
        (occupied / "sentinel.txt").write_bytes(b"KEEP")
        with self.assertRaises(drill.SafetyError):
            drill.backup_database(ws, "occupied")
        self.assertEqual((occupied / "sentinel.txt").read_bytes(), b"KEEP")
        self.assertEqual(list(ws.backup_root.glob(f"{drill.STAGING_BACKUP_PREFIX}*")), [])
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertTrue(drill.verify_backup(ws, "keep").ok)

    def test_interrupted_backup_and_restore_no_publish_no_damage(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.backup_database(ws, "keep")
        keep_before = drill._tree_snapshot(ws.backup_root / "keep")
        source_before = drill._source_file_hashes(ws)

        def backup_hook(status: int, remaining: int, total: int) -> None:
            if remaining < total:
                raise drill.DrillInterrupted("injected backup interruption")

        with self.assertRaises(drill.DrillInterrupted):
            drill.backup_database(ws, "interrupted", _progress_hook=backup_hook)
        self.assertFalse(os.path.lexists(ws.backup_root / "interrupted"))
        self.assertEqual(list(ws.backup_root.glob(f"{drill.STAGING_BACKUP_PREFIX}*")), [])

        target = ws.restore_root / "interrupted.sqlite3"

        def restore_hook() -> None:
            raise drill.DrillInterrupted("injected restore interruption")

        with self.assertRaises(drill.DrillInterrupted):
            drill.restore_backup(
                ws, "keep", target, _before_publish_hook=restore_hook
            )
        self.assertFalse(os.path.lexists(target))
        for suffix in drill.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(target) + suffix))
        self.assertEqual(list(ws.restore_root.glob(f"{drill.STAGING_RESTORE_PREFIX}*")), [])
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertTrue(drill.verify_backup(ws, "keep").ok)
        recovered = drill.restore_backup(ws, "keep", target)
        self.assertTrue(recovered.check.ok, recovered.check.error)
        self.assertEqual(recovered.sha256, keep_before["backup.sqlite3"])

    def test_hard_kill_backup_leaves_no_published_result_and_recovers(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.backup_database(ws, "keep")
        keep_before = drill._tree_snapshot(ws.backup_root / "keep")
        source_before = drill._source_file_hashes(ws)
        child_code = (
            "import os, sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import integrity_drill as d\n"
            "ws = d.Workspace.open(sys.argv[2])\n"
            "def hook(status, remaining, total):\n"
            "    if remaining < total:\n"
            "        os._exit(77)\n"
            "d.backup_database(ws, 'crash', _progress_hook=hook)\n"
            "os._exit(0)\n"
        )
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, "-B", "-c", child_code, str(HERE), str(ws.root)],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )
        self.assertEqual(proc.returncode, 77, proc.stderr)
        self.assertFalse(os.path.lexists(ws.backup_root / "crash"))
        staging = list(ws.backup_root.glob(f"{drill.STAGING_BACKUP_PREFIX}*"))
        self.assertTrue(staging)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertTrue(drill.verify_backup(ws, "keep").ok)
        removed = ws.cleanup_staging()
        self.assertTrue(removed)
        self.assertEqual(list(ws.backup_root.glob(f"{drill.STAGING_BACKUP_PREFIX}*")), [])
        restore_target = ws.restore_root / "crash-restore.sqlite3"
        restore_code = (
            "import os, sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import integrity_drill as d\n"
            "ws = d.Workspace.open(sys.argv[2])\n"
            "d.restore_backup(ws, 'keep', sys.argv[3], "
            "_before_publish_hook=lambda: os._exit(78))\n"
            "os._exit(0)\n"
        )
        proc_restore = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                restore_code,
                str(HERE),
                str(ws.root),
                str(restore_target),
            ],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )
        self.assertEqual(proc_restore.returncode, 78, proc_restore.stderr)
        self.assertFalse(os.path.lexists(restore_target))
        self.assertTrue(list(ws.restore_root.glob(f"{drill.STAGING_RESTORE_PREFIX}*")))
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        removed_restore = ws.cleanup_staging()
        self.assertTrue(removed_restore)
        self.assertEqual(list(ws.restore_root.glob(f"{drill.STAGING_RESTORE_PREFIX}*")), [])
        restored = drill.restore_backup(ws, "keep", restore_target)
        self.assertTrue(restored.check.ok, restored.check.error)
        recovered = drill.backup_database(ws, "recovered")
        self.assertTrue(drill.verify_backup(ws, "recovered").ok)
        restored = drill.restore_backup(ws, "recovered")
        self.assertTrue(restored.check.ok)
        self.assertEqual(restored.sha256, recovered.metadata["sha256"])
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)
        self.assertEqual(drill._source_file_hashes(ws), source_before)

    def test_restore_refuses_original_existing_aliases_and_sidecars(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.backup_database(ws, "keep")
        source_before = drill._source_file_hashes(ws)
        keep_before = drill._tree_snapshot(ws.backup_root / "keep")

        existing = ws.restore_root / "occupied.sqlite3"
        existing.write_bytes(b"DO-NOT-TOUCH")
        symlink_target = ws.restore_root / "symlink.sqlite3"
        os.symlink(ws.source_path, symlink_target)
        broken_target = ws.restore_root / "broken.sqlite3"
        os.symlink(ws.restore_root / "missing.sqlite3", broken_target)
        hardlink_target = ws.restore_root / "hardlink.sqlite3"
        os.link(ws.source_path, hardlink_target)
        alias_dir = ws.restore_root / "aliasdir"
        os.symlink(ws.restore_root, alias_dir)

        cases = [
            ws.source_path,
            ws.restore_root / ".." / "source" / "source.sqlite3",
            existing,
            symlink_target,
            broken_target,
            hardlink_target,
            ws.root / "outside.sqlite3",
            alias_dir / "nested.sqlite3",
        ]
        for target in cases:
            with self.subTest(target=target.name):
                with self.assertRaises(drill.SafetyError):
                    drill.restore_backup(ws, "keep", target)

        for suffix in drill.SIDECAR_SUFFIXES:
            target = ws.restore_root / f"sidecar{suffix[1:]}.sqlite3"
            sidecar = Path(str(target) + suffix)
            sidecar.write_bytes(b"STALE")
            with self.assertRaises(drill.SafetyError):
                drill.restore_backup(ws, "keep", target)
            self.assertFalse(os.path.lexists(target))
            self.assertEqual(sidecar.read_bytes(), b"STALE")

        self.assertEqual(existing.read_bytes(), b"DO-NOT-TOUCH")
        self.assertTrue(os.path.islink(symlink_target))
        self.assertTrue(os.path.islink(broken_target))
        self.assertTrue(os.path.samefile(hardlink_target, ws.source_path))
        with self.assertRaises(drill.SafetyError):
            drill.backup_database(ws, "keep")
        os.unlink(hardlink_target)
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)

        restored = drill.restore_backup(ws, "keep")
        self.assertTrue(restored.check.ok, restored.check.error)
        self.assertEqual(restored.sha256, keep_before["backup.sqlite3"])
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)

    def test_restore_isolation_repeat_and_data_recheck(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.backup_database(ws, "keep")
        source_before = drill._source_file_hashes(ws)
        backup_before = drill._tree_snapshot(ws.backup_root / "keep")
        meta = drill.verify_backup(ws, "keep").metadata
        assert meta is not None

        first = drill.restore_backup(ws, "keep")
        second = drill.restore_backup(ws, "keep")
        self.assertNotEqual(first.target, second.target)
        self.assertNotEqual(first.target.stat().st_ino, second.target.stat().st_ino)
        self.assertFalse(os.path.samefile(first.target, ws.source_path))
        self.assertFalse(
            os.path.samefile(first.target, ws.backup_root / "keep" / "backup.sqlite3")
        )
        self.assertFalse(os.path.samefile(first.target, second.target))
        for restored in (first, second):
            self.assertEqual(restored.target.stat().st_nlink, 1)
            self.assertEqual(restored.sha256, meta["sha256"])
            self.assertTrue(restored.check.ok, restored.check.error)
            facts = restored_facts(restored.target)
            self.assertEqual(facts["nonce"], ws.nonce)
            self.assertEqual(facts["counts"]["children"], drill.BASE_CHILD_COUNT)
            for suffix in drill.SIDECAR_SUFFIXES:
                self.assertFalse(os.path.lexists(str(restored.target) + suffix))
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), backup_before)

    def test_workspace_and_synthetic_provenance_guards(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        external = ws.root / "external.sqlite3"
        with self.assertRaises(drill.SafetyError):
            drill.check_database(ws, external)
        outside = drill.RUNTIME_DIR / "not-a-workspace.sqlite3"
        with self.assertRaises(drill.SafetyError):
            drill.check_database(ws, outside)

        plain_dir = Path(tempfile.mkdtemp(prefix="plain-", dir=str(drill.RUNTIME_DIR)))

        def cleanup_plain() -> None:
            shutil.rmtree(plain_dir, ignore_errors=True)
            drill.prune_runtime_root()

        self.addCleanup(cleanup_plain)
        with self.assertRaises(drill.SafetyError):
            drill.Workspace.open(plain_dir)

        os.unlink(ws.source_path)
        conn = sqlite3.connect(ws.source_path)
        try:
            conn.execute("CREATE TABLE arbitrary(id INTEGER PRIMARY KEY)")
            conn.execute("INSERT INTO arbitrary VALUES(1)")
            conn.commit()
        finally:
            conn.close()
        with self.assertRaises(drill.SafetyError):
            drill.check_database(ws)
        with self.assertRaises(drill.SafetyError):
            drill.backup_database(ws, "non-synthetic")
        self.assertEqual(list(ws.backup_root.iterdir()), [])

    def test_concurrent_same_backup_only_one_wins_and_busy_refused(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.backup_database(ws, "keep")
        source_before = drill._source_file_hashes(ws)
        keep_before = drill._tree_snapshot(ws.backup_root / "keep")
        proc = self.start_child(
            drill._gated_backup_child_script(),
            [str(HERE), str(ws.root), "race"],
        )
        self.assertEqual(drill._read_child_line(proc), "READY")
        active = list(ws.backup_root.glob(f"{drill.STAGING_BACKUP_PREFIX}*"))
        self.assertEqual(len(active), 1)
        self.assertFalse(os.path.lexists(ws.backup_root / "race"))

        contender = self.run_child_json(
            drill._contend_backup_child_script(),
            [str(HERE), str(ws.root), "race"],
        )
        self.assertEqual(
            contender,
            {
                "backup": "busy",
                "cleanup_staging": "busy",
                "active_backup_staging": 1,
                "published": False,
            },
        )
        self.assertEqual(
            len(list(ws.backup_root.glob(f"{drill.STAGING_BACKUP_PREFIX}*"))), 1
        )
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)

        drill._send_child_line(proc, "GO")
        line = drill._read_child_line(proc)
        self.assertTrue(line.startswith("OK "), line)
        winner_sha = line[3:]
        self.assertEqual(proc.wait(timeout=drill.CHILD_TIMEOUT_SECONDS), 0)

        verification = drill.verify_backup(ws, "race")
        self.assertTrue(verification.ok, verification.errors)
        assert verification.metadata is not None
        self.assertEqual(verification.metadata["sha256"], winner_sha)
        published = ws.backup_root / "race"
        self.assertEqual(
            sorted(p.name for p in published.iterdir()),
            ["backup.json", "backup.sqlite3"],
        )
        self.assertEqual((published / "backup.sqlite3").stat().st_nlink, 1)
        self.assertEqual(list(ws.backup_root.glob(f"{drill.STAGING_BACKUP_PREFIX}*")), [])
        race_before = drill._tree_snapshot(published)
        with self.assertRaises(drill.SafetyError):
            drill.backup_database(ws, "race")
        self.assertEqual(drill._tree_snapshot(published), race_before)
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)
        self.assertEqual(ws.cleanup_staging(), [])

    def test_concurrent_same_restore_only_one_wins_and_busy_refused(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.backup_database(ws, "keep")
        source_before = drill._source_file_hashes(ws)
        backup_before = drill._tree_snapshot(ws.backup_root / "keep")
        meta = drill.verify_backup(ws, "keep").metadata
        assert meta is not None
        expected_sha = meta["sha256"]
        target = ws.restore_root / "race.sqlite3"
        proc = self.start_child(
            drill._gated_restore_child_script(),
            [str(HERE), str(ws.root), "keep", str(target)],
        )
        self.assertEqual(drill._read_child_line(proc), "READY")
        self.assertFalse(os.path.lexists(target))
        self.assertEqual(
            len(list(ws.restore_root.glob(f"{drill.STAGING_RESTORE_PREFIX}*"))), 1
        )

        contender = self.run_child_json(
            drill._contend_restore_child_script(),
            [str(HERE), str(ws.root), "keep", str(target)],
        )
        self.assertEqual(
            contender,
            {
                "restore": "busy",
                "cleanup_staging": "busy",
                "active_restore_staging": 1,
                "target_exists": False,
            },
        )
        self.assertEqual(
            len(list(ws.restore_root.glob(f"{drill.STAGING_RESTORE_PREFIX}*"))), 1
        )
        self.assertFalse(os.path.lexists(target))
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), backup_before)

        drill._send_child_line(proc, "GO")
        line = drill._read_child_line(proc)
        self.assertTrue(line.startswith("OK "), line)
        self.assertEqual(line[3:], expected_sha)
        self.assertEqual(proc.wait(timeout=drill.CHILD_TIMEOUT_SECONDS), 0)

        self.assertTrue(target.is_file())
        self.assertEqual(target.stat().st_nlink, 1)
        self.assertEqual(drill._sha256_file(target), expected_sha)
        check = drill.check_database(ws, target)
        self.assertTrue(check.ok, check.error)
        for suffix in drill.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(target) + suffix))
        self.assertEqual(
            list(ws.restore_root.glob(f"{drill.STAGING_RESTORE_PREFIX}*")), []
        )
        target_before = drill._sha256_file(target)
        with self.assertRaises(drill.SafetyError):
            drill.restore_backup(ws, "keep", target)
        self.assertEqual(drill._sha256_file(target), target_before)
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), backup_before)

    def test_sqlite_busy_backup_bounded_and_preserves_state(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.backup_database(ws, "keep")
        source_before = drill._source_file_hashes(ws)
        keep_before = drill._tree_snapshot(ws.backup_root / "keep")
        holder: dict[str, sqlite3.Connection] = {}

        def lock_source() -> None:
            conn = sqlite3.connect(ws.source_path, isolation_level=None)
            try:
                conn.execute("BEGIN EXCLUSIVE")
            except BaseException:
                conn.close()
                raise
            holder["conn"] = conn

        started = time.monotonic()
        try:
            with self.assertRaises(drill.SqliteBusyError):
                drill.backup_database(ws, "busy", _before_copy_hook=lock_source)
            elapsed = time.monotonic() - started
        finally:
            locker = holder.pop("conn", None)
            if locker is not None:
                try:
                    locker.rollback()
                finally:
                    locker.close()
        self.assertLess(elapsed, 5.0)
        self.assertFalse(os.path.lexists(ws.backup_root / "busy"))
        self.assertEqual(list(ws.backup_root.glob(f"{drill.STAGING_BACKUP_PREFIX}*")), [])
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)

        locker = sqlite3.connect(ws.source_path, isolation_level=None)
        try:
            locker.execute("BEGIN EXCLUSIVE")
            started_check = time.monotonic()
            check = drill.check_database(ws)
            elapsed_check = time.monotonic() - started_check
        finally:
            locker.rollback()
            locker.close()
        self.assertFalse(check.ok)
        self.assertIn("locked", check.error or "")
        self.assertLess(elapsed_check, 5.0)

        retry = drill.backup_database(ws, "busy")
        retry_verification = drill.verify_backup(ws, "busy")
        self.assertTrue(retry_verification.ok, retry_verification.errors)
        assert retry_verification.metadata is not None
        self.assertEqual(retry.metadata["sha256"], retry_verification.metadata["sha256"])
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)

    def test_post_publish_interrupt_backup_reopen_and_cleanup(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.backup_database(ws, "keep")
        source_before = drill._source_file_hashes(ws)
        keep_before = drill._tree_snapshot(ws.backup_root / "keep")
        crashed = drill._run_child_script(
            drill._post_publish_backup_child_script(),
            [str(HERE), str(ws.root), "published"],
        )
        self.assertEqual(
            crashed.returncode, drill.PUBLISH_CRASH_BACKUP_CODE, crashed.stderr
        )
        reopened = drill.Workspace.open(ws.root)
        published = reopened.backup_root / "published"
        self.assertTrue(published.is_dir())
        verification = drill.verify_backup(reopened, "published")
        self.assertTrue(verification.ok, verification.errors)
        assert verification.metadata is not None
        self.assertEqual(
            verification.metadata["sha256"],
            drill._sha256_file(published / "backup.sqlite3"),
        )
        self.assertEqual((published / "backup.sqlite3").stat().st_nlink, 1)
        self.assertEqual((published / "backup.json").stat().st_nlink, 1)
        published_before = drill._tree_snapshot(published)
        self.assertEqual(reopened.cleanup_staging(), [])
        self.assertEqual(reopened.cleanup_staging(), [])
        self.assertEqual(drill._tree_snapshot(published), published_before)
        self.assertTrue(drill.verify_backup(reopened, "published").ok)
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)
        with self.assertRaises(drill.SafetyError):
            drill.backup_database(reopened, "published")
        self.assertEqual(drill._tree_snapshot(published), published_before)
        drill.backup_database(reopened, "after-crash")
        self.assertTrue(drill.verify_backup(reopened, "after-crash").ok)
        self.assertEqual(drill._tree_snapshot(published), published_before)
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)

    def test_post_publish_interrupt_restore_between_link_and_unlink(self) -> None:
        ws = self.new_ws()
        drill.seed_source(ws)
        drill.backup_database(ws, "keep")
        source_before = drill._source_file_hashes(ws)
        keep_before = drill._tree_snapshot(ws.backup_root / "keep")
        meta = drill.verify_backup(ws, "keep").metadata
        assert meta is not None
        expected_sha = meta["sha256"]
        target = ws.restore_root / "published.sqlite3"
        crashed = drill._run_child_script(
            drill._post_publish_restore_child_script(),
            [str(HERE), str(ws.root), "keep", str(target)],
        )
        self.assertEqual(
            crashed.returncode, drill.PUBLISH_CRASH_RESTORE_CODE, crashed.stderr
        )
        self.assertTrue(target.is_file())
        stagings = sorted(ws.restore_root.glob(f"{drill.STAGING_RESTORE_PREFIX}*"))
        self.assertEqual(len(stagings), 1)
        staging = stagings[0]
        self.assertTrue(os.path.samefile(target, staging))
        self.assertEqual(target.stat().st_nlink, 2)
        self.assertEqual(staging.stat().st_nlink, 2)
        self.assertEqual(drill._sha256_file(target), expected_sha)
        self.assertEqual(drill._sha256_file(staging), expected_sha)
        self.assertEqual(restored_facts(target)["counts"]["children"], drill.BASE_CHILD_COUNT)

        reopened = drill.Workspace.open(ws.root)
        removed_1 = reopened.cleanup_staging()
        self.assertEqual(removed_1, [str(staging.relative_to(reopened.root))])
        self.assertFalse(os.path.lexists(staging))
        self.assertTrue(target.is_file())
        self.assertEqual(target.stat().st_nlink, 1)
        self.assertEqual(drill._sha256_file(target), expected_sha)
        check = drill.check_database(reopened, target)
        self.assertTrue(check.ok, check.error)
        for suffix in drill.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(target) + suffix))
        removed_2 = reopened.cleanup_staging()
        self.assertEqual(removed_2, [])
        self.assertEqual(target.stat().st_nlink, 1)
        self.assertEqual(drill._sha256_file(target), expected_sha)
        self.assertTrue(drill.verify_backup(reopened, "keep").ok)
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)
        with self.assertRaises(drill.SafetyError):
            drill.restore_backup(reopened, "keep", target)
        self.assertEqual(drill._sha256_file(target), expected_sha)
        fresh = drill.restore_backup(reopened, "keep")
        self.assertTrue(fresh.check.ok, fresh.check.error)
        self.assertNotEqual(fresh.target, target)
        self.assertEqual(fresh.sha256, expected_sha)
        self.assertEqual(target.stat().st_nlink, 1)
        self.assertEqual(drill._sha256_file(target), expected_sha)
        self.assertEqual(drill._source_file_hashes(ws), source_before)
        self.assertEqual(drill._tree_snapshot(ws.backup_root / "keep"), keep_before)

    def test_cli_drill_one_command(self) -> None:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "drill"],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
            cwd=str(HERE.parent.parent),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        report = json.loads(proc.stdout)
        self.assertEqual(report["status"], "ok")
        self.assertIs(report["synthetic_only"], True)
        expected = {
            "normal",
            "wal",
            "corrupt",
            "truncated",
            "foreign_key",
            "interrupted",
            "overwrite_refusal",
            "concurrent_backup",
            "concurrent_restore",
            "sqlite_busy",
            "post_publish_interrupt",
        }
        self.assertEqual(set(report["scenarios"]), expected)
        for name, detail in report["scenarios"].items():
            self.assertTrue(detail["passed"], f"{name}: {detail}")
        if drill.RUNTIME_DIR.exists():
            self.assertEqual(list(drill.RUNTIME_DIR.glob("ws-*")), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
