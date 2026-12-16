#!/usr/bin/env python3
"""D10 共用基础层专项测试：摘要/持久化、守卫、SQLite、在线备份、发布、结构化结果。"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sqlite3
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import integrity_drill as idrill  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import migration_drill as md  # noqa: E402
import recovery_drill as rec  # noqa: E402
import maintenance_drill as mt  # noqa: E402

RUNTIME_DIR = HERE / ".runtime"


class CommonDrillTests(unittest.TestCase):
    def make_ws(self) -> lc.Workspace:
        ws = lc.Workspace.create()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        return ws

    def test_sha256_and_fsync_helpers(self) -> None:
        ws = self.make_ws()
        path = ws.work_root / "payload.bin"
        data = b"common-drill-sha256" * 1000
        path.write_bytes(data)
        self.assertEqual(cd.sha256_bytes(data), cd.sha256_file(path))
        self.assertEqual(
            cd.sha256_bytes(b""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )
        with self.assertRaises(FileNotFoundError):
            cd.sha256_file(ws.work_root / "missing.bin")
        with mock.patch.object(cd.os, "fsync", wraps=os.fsync) as fsync_mock:
            cd.fsync_file(path)
            cd.fsync_dir(ws.work_root)
            self.assertEqual(fsync_mock.call_count, 2)
        with self.assertRaises(FileNotFoundError):
            cd.fsync_file(ws.work_root / "missing.bin")

    def test_json_types_and_exclusive_io_conflict(self) -> None:
        ws = self.make_ws()
        obj = {"b": [1, 2], "a": "合成"}
        self.assertEqual(cd.json_bytes(obj), cd.json_bytes(obj))
        self.assertTrue(cd.json_bytes(obj).endswith(b"\n"))
        self.assertEqual(cd.strict_json_loads('{"a":1,"b":{"c":2}}'), {"a": 1, "b": {"c": 2}})
        for bad in (
            '{"a":1,"a":2}',
            '{"x":{"k":1,"k":2}}',
            '{"a":NaN}',
            '{"a":Infinity}',
            '{"a":-Infinity}',
            '{"a":1e999}',
            '{"a":999999999999999999999999999999999999999}',
        ):
            with self.assertRaises(ValueError):
                cd.strict_json_loads(bad)
        self.assertEqual(cd.strict_json_loads('{"a":1.5}'), {"a": 1.5})
        self.assertTrue(cd.is_int(0))
        self.assertTrue(cd.is_int(-3))
        for value in (True, False, 1.0, "1", None):
            self.assertFalse(cd.is_int(value))

        exclusive = ws.work_root / "one.json"
        cd.write_json_exclusive(exclusive, obj)
        self.assertEqual(cd.strict_json_loads(exclusive.read_text(encoding="utf-8")), obj)
        with self.assertRaises(FileExistsError):
            cd.write_json_exclusive(exclusive, {"other": True})
        self.assertEqual(cd.strict_json_loads(exclusive.read_text(encoding="utf-8")), obj)

        bpath = ws.work_root / "raw.bin"
        cd.write_bytes_exclusive(bpath, b"first")
        self.assertEqual(bpath.read_bytes(), b"first")
        with self.assertRaises(FileExistsError):
            cd.write_bytes_exclusive(bpath, b"second")
        self.assertEqual(bpath.read_bytes(), b"first")
        cd.write_bytes_replace(bpath, b"replaced")
        self.assertEqual(bpath.read_bytes(), b"replaced")
        new_path = ws.work_root / "new-replace.bin"
        cd.write_bytes_replace(new_path, b"created")
        self.assertEqual(new_path.read_bytes(), b"created")

    def test_lstat_guard_and_remove_path_boundaries(self) -> None:
        ws = self.make_ws()
        regular = ws.work_root / "regular.txt"
        regular.write_bytes(b"ok")
        class CustomError(Exception):
            pass

        st = cd.lstat_regular_no_alias(regular, "sample", CustomError)
        self.assertEqual(st.st_nlink, 1)
        with self.assertRaises(CustomError):
            cd.lstat_regular_no_alias(ws.work_root / "missing", "sample", CustomError)
        link = ws.work_root / "link.txt"
        os.symlink(regular, link)
        with self.assertRaises(CustomError):
            cd.lstat_regular_no_alias(link, "sample", CustomError)
        directory = ws.work_root / "dir"
        directory.mkdir()
        with self.assertRaises(CustomError):
            cd.lstat_regular_no_alias(directory, "sample", CustomError)
        hardlink = ws.work_root / "hard.txt"
        os.link(regular, hardlink)
        with self.assertRaises(CustomError):
            cd.lstat_regular_no_alias(regular, "sample", CustomError)
        hardlink.unlink()
        self.assertEqual(cd.lstat_regular_no_alias(regular, "sample", CustomError).st_nlink, 1)

        cd.remove_path(ws.work_root / "does-not-exist")
        regular.unlink()
        directory.mkdir(exist_ok=True)
        nested = directory / "nested"
        nested.mkdir()
        (nested / "file.txt").write_bytes(b"x")
        target_dir = ws.work_root / "keep-dir"
        target_dir.mkdir()
        (target_dir / "keep.txt").write_bytes(b"keep")
        dir_link = ws.work_root / "dir-link"
        os.symlink(target_dir, dir_link)
        cd.remove_path(dir_link)
        self.assertFalse(os.path.lexists(dir_link))
        self.assertTrue((target_dir / "keep.txt").is_file())
        cd.remove_path(directory)
        self.assertFalse(directory.exists())

    def test_runtime_workspace_create_open_and_manifest_rejection(self) -> None:
        root: Path | None = None
        try:
            root, manifest = cd.create_runtime_workspace(
                RUNTIME_DIR,
                prefix="d10-",
                subdirs=("a", "b"),
                manifest_name="d10-workspace.json",
                manifest_format="u-aetheria.d10-test-workspace-v1",
                manifest_version=1,
                error_cls=lc.SafetyBoundaryError,
            )
            self.assertTrue(root.name.startswith("d10-"))
            self.assertEqual(set(manifest), {
                "format", "format_version", "synthetic_only", "workspace_id", "nonce", "created_at"
            })
            self.assertEqual(manifest["format_version"], 1)
            self.assertTrue(manifest["synthetic_only"])
            self.assertEqual(stat.S_IMODE(os.lstat(root).st_mode), 0o700)
            opened_root, opened_manifest = cd.open_runtime_workspace(
                root,
                runtime_dir=RUNTIME_DIR,
                prefix="d10-",
                manifest_name="d10-workspace.json",
                manifest_format="u-aetheria.d10-test-workspace-v1",
                manifest_version=1,
                subdirs=("a", "b"),
                error_cls=lc.SafetyBoundaryError,
            )
            self.assertEqual(opened_root, root)
            self.assertEqual(opened_manifest, manifest)
            with self.assertRaises(lc.SafetyBoundaryError):
                cd.open_runtime_workspace(
                    "relative/root",
                    runtime_dir=RUNTIME_DIR,
                    prefix="d10-",
                    manifest_name="d10-workspace.json",
                    manifest_format="u-aetheria.d10-test-workspace-v1",
                    manifest_version=1,
                    subdirs=("a", "b"),
                    error_cls=lc.SafetyBoundaryError,
                )
            with self.assertRaises(lc.SafetyBoundaryError):
                cd.open_runtime_workspace(
                    HERE,
                    runtime_dir=RUNTIME_DIR,
                    prefix="d10-",
                    manifest_name="d10-workspace.json",
                    manifest_format="u-aetheria.d10-test-workspace-v1",
                    manifest_version=1,
                    subdirs=("a", "b"),
                    error_cls=lc.SafetyBoundaryError,
                )
            manifest_path = root / "d10-workspace.json"
            original = manifest_path.read_text(encoding="utf-8")
            for mutation in (
                lambda m: m.update(format_version=True),
                lambda m: m.update(format_version=1.0),
                lambda m: m.update(workspace_id="bad"),
                lambda m: m.update(synthetic_only=False),
                lambda m: m.update(extra="x"),
            ):
                tampered = json.loads(original)
                mutation(tampered)
                manifest_path.write_text(json.dumps(tampered), encoding="utf-8")
                with self.assertRaises(lc.SafetyBoundaryError):
                    cd.open_runtime_workspace(
                        root,
                        runtime_dir=RUNTIME_DIR,
                        prefix="d10-",
                        manifest_name="d10-workspace.json",
                        manifest_format="u-aetheria.d10-test-workspace-v1",
                        manifest_version=1,
                        subdirs=("a", "b"),
                        error_cls=lc.SafetyBoundaryError,
                    )
            manifest_path.write_text(original, encoding="utf-8")
            (root / "a").rmdir()
            os.symlink(root / "b", root / "a")
            with self.assertRaises(lc.SafetyBoundaryError):
                cd.open_runtime_workspace(
                    root,
                    runtime_dir=RUNTIME_DIR,
                    prefix="d10-",
                    manifest_name="d10-workspace.json",
                    manifest_format="u-aetheria.d10-test-workspace-v1",
                    manifest_version=1,
                    subdirs=("a", "b"),
                    error_cls=lc.SafetyBoundaryError,
                )
        finally:
            if root is not None and os.path.lexists(root):
                cd.remove_path(root)
            cd.prune_runtime_root(RUNTIME_DIR)

    def test_workspace_file_and_direct_child_guards(self) -> None:
        ws = self.make_ws()
        good = ws.work_root / "good.txt"
        good.write_bytes(b"ok")
        self.assertEqual(
            cd.guard_workspace_file(ws.root, good, "sample", lc.SafetyBoundaryError),
            good,
        )
        with self.assertRaises(lc.SafetyBoundaryError):
            cd.guard_workspace_file(ws.root, "relative.txt", "sample", lc.SafetyBoundaryError)
        with self.assertRaises(lc.SafetyBoundaryError):
            cd.guard_workspace_file(
                ws.root, ws.root / ".." / "outside.txt", "sample", lc.SafetyBoundaryError
            )
        with self.assertRaises(lc.SafetyBoundaryError):
            cd.guard_workspace_file(ws.root, Path(__file__), "sample", lc.SafetyBoundaryError)
        link = ws.work_root / "link.txt"
        os.symlink(good, link)
        with self.assertRaises(lc.SafetyBoundaryError):
            cd.guard_workspace_file(ws.root, link, "sample", lc.SafetyBoundaryError)
        hard = ws.work_root / "hard.txt"
        os.link(good, hard)
        with self.assertRaises(lc.SafetyBoundaryError):
            cd.guard_workspace_file(ws.root, good, "sample", lc.SafetyBoundaryError)
        hard.unlink()

        target = ws.import_root / "new.sqlite3"
        self.assertEqual(
            cd.guard_direct_child_target(
                ws.root, ws.import_root, target, lc.SafetyBoundaryError
            ),
            target,
        )
        target.write_bytes(b"EXISTING")
        with self.assertRaises(lc.SafetyBoundaryError):
            cd.guard_direct_child_target(
                ws.root, ws.import_root, target, lc.SafetyBoundaryError
            )
        self.assertEqual(target.read_bytes(), b"EXISTING")
        target.unlink()
        for suffix in cd.SIDECAR_SUFFIXES:
            sidecar = Path(str(target) + suffix)
            sidecar.write_bytes(b"STALE")
            with self.assertRaises(lc.SafetyBoundaryError):
                cd.guard_direct_child_target(
                    ws.root, ws.import_root, target, lc.SafetyBoundaryError
                )
            self.assertFalse(target.exists())
            sidecar.unlink()
        with self.assertRaises(lc.SafetyBoundaryError):
            cd.guard_direct_child_target(
                ws.root,
                ws.import_root,
                ws.work_root / "escape.sqlite3",
                lc.SafetyBoundaryError,
            )
        with self.assertRaises(lc.SafetyBoundaryError):
            cd.guard_direct_child_target(
                ws.root,
                ws.import_root,
                ws.import_root / "sub" / "nested.sqlite3",
                lc.SafetyBoundaryError,
            )
        symlink_parent = ws.root / "linked-imports"
        os.symlink(ws.import_root, symlink_parent)
        with self.assertRaises(lc.SafetyBoundaryError):
            cd.guard_direct_child_target(
                ws.root,
                symlink_parent,
                symlink_parent / "x.sqlite3",
                lc.SafetyBoundaryError,
            )

    def test_atomic_hardlink_publish_without_overwrite(self) -> None:
        ws = self.make_ws()
        staging = ws.work_root / "staging.bin"
        staging.write_bytes(b"published-bytes")
        target = ws.import_root / "published.bin"
        with mock.patch.object(cd, "fsync_dir", wraps=cd.fsync_dir) as fsync_mock:
            cd.publish_hardlink_no_overwrite(staging, target)
            self.assertEqual(fsync_mock.call_count, 1)
        self.assertEqual(target.read_bytes(), b"published-bytes")
        self.assertEqual(os.lstat(target).st_ino, os.lstat(staging).st_ino)
        os.unlink(staging)
        self.assertEqual(os.lstat(target).st_nlink, 1)
        self.assertEqual(target.read_bytes(), b"published-bytes")

        staging2 = ws.work_root / "staging2.bin"
        staging2.write_bytes(b"NEW")
        with self.assertRaises(FileExistsError):
            cd.publish_hardlink_no_overwrite(staging2, target)
        self.assertEqual(target.read_bytes(), b"published-bytes")
        self.assertEqual(staging2.read_bytes(), b"NEW")

        # fsync failure after link must rollback only our newly linked inode
        staging3 = ws.work_root / "staging3.bin"
        staging3.write_bytes(b"ROLLBACK-ME")
        target3 = ws.import_root / "rollback.bin"
        with mock.patch.object(
            cd, "fsync_dir", side_effect=OSError("injected dir fsync failure")
        ):
            with self.assertRaises(OSError):
                cd.publish_hardlink_no_overwrite(staging3, target3)
        self.assertFalse(os.path.lexists(target3))
        self.assertEqual(staging3.read_bytes(), b"ROLLBACK-ME")

        # fsync failure after a concurrent replacement must not delete replacement
        staging4 = ws.work_root / "staging4.bin"
        staging4.write_bytes(b"ORIGINAL-LINK")
        target4 = ws.import_root / "replaced.bin"

        def replace_then_fail(_parent: Path) -> None:
            os.unlink(target4)
            target4.write_bytes(b"CONCURRENT-REPLACEMENT")
            raise OSError("injected fsync failure after replacement")

        with mock.patch.object(cd, "fsync_dir", side_effect=replace_then_fail):
            with self.assertRaises(OSError):
                cd.publish_hardlink_no_overwrite(staging4, target4)
        self.assertEqual(target4.read_bytes(), b"CONCURRENT-REPLACEMENT")
        self.assertEqual(staging4.read_bytes(), b"ORIGINAL-LINK")

        # existing target is never overwritten even when fsync cannot run
        staging5 = ws.work_root / "staging5.bin"
        staging5.write_bytes(b"SHOULD-NOT-REPLACE")
        existing = ws.import_root / "existing.bin"
        existing.write_bytes(b"EXISTING")
        with mock.patch.object(
            cd, "fsync_dir", side_effect=OSError("should not be reached")
        ):
            with self.assertRaises(FileExistsError):
                cd.publish_hardlink_no_overwrite(staging5, existing)
        self.assertEqual(existing.read_bytes(), b"EXISTING")

    def test_connect_readonly_and_sqlite_health(self) -> None:
        ws = self.make_ws()
        db = ws.work_root / "health.sqlite3"
        writer = sqlite3.connect(str(db))
        try:
            writer.executescript(
                "CREATE TABLE parent(id INTEGER PRIMARY KEY);"
                "CREATE TABLE child(id INTEGER PRIMARY KEY, parent_id INTEGER REFERENCES parent(id));"
                "INSERT INTO parent(id) VALUES(1);"
                "INSERT INTO child(id,parent_id) VALUES(1,1);"
            )
            writer.commit()
        finally:
            writer.close()
        before = cd.sha256_file(db)
        conn = cd.connect_readonly(db, timeout=0.25)
        try:
            integrity, fk = cd.sqlite_health(conn)
            self.assertEqual(integrity, ["ok"])
            self.assertEqual(fk, [])
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("INSERT INTO parent(id) VALUES(2)")
        finally:
            conn.close()
        self.assertEqual(cd.sha256_file(db), before)
        with self.assertRaises(sqlite3.OperationalError):
            cd.connect_readonly(ws.work_root / "missing.sqlite3", timeout=0.25)

        writer = sqlite3.connect(str(db))
        try:
            writer.execute("PRAGMA foreign_keys=OFF")
            writer.execute("INSERT INTO child(id,parent_id) VALUES(2,999)")
            writer.commit()
        finally:
            writer.close()
        conn = cd.connect_readonly(db)
        try:
            integrity, fk = cd.sqlite_health(conn)
            self.assertEqual(integrity, ["ok"])
            self.assertEqual(len(fk), 1)
            self.assertEqual(fk[0][0], "child")
        finally:
            conn.close()

        bad_db = ws.work_root / "not-sqlite.bin"
        bad_db.write_bytes(b"not a sqlite database")
        conn = cd.connect_readonly(bad_db, timeout=0.25)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                cd.sqlite_health(conn)
        finally:
            conn.close()

    def test_online_backup_normalization_conflict_and_busy_timeout(self) -> None:
        ws = self.make_ws()
        source_db = ws.work_root / "source.sqlite3"
        writer = sqlite3.connect(str(source_db))
        try:
            writer.execute("PRAGMA journal_mode=WAL")
            writer.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, v TEXT)")
            writer.executemany("INSERT INTO t(id,v) VALUES(?,?)", [(1, "a"), (2, "b")])
            writer.commit()
        finally:
            writer.close()
        source_sha = cd.sha256_file(source_db)
        dest = ws.work_root / "copy.sqlite3"
        progress_events: list[tuple[int, int, int]] = []
        src = cd.connect_readonly(source_db)
        try:
            mode = cd.sqlite_online_backup(
                src,
                dest,
                pages=1,
                sleep_seconds=0.01,
                busy_timeout_seconds=1.0,
                progress_hook=lambda s, r, t: progress_events.append((s, r, t)),
                normalize_journal_mode=True,
                chmod_mode=0o600,
                fsync=True,
            )
        finally:
            src.close()
        self.assertEqual(mode, "delete")
        self.assertGreaterEqual(len(progress_events), 1)
        self.assertEqual(stat.S_IMODE(os.lstat(dest).st_mode), 0o600)
        self.assertEqual(cd.sha256_file(source_db), source_sha)
        check = sqlite3.connect(str(dest))
        try:
            self.assertEqual(check.execute("SELECT COUNT(*) FROM t").fetchone()[0], 2)
            self.assertEqual(str(check.execute("PRAGMA journal_mode").fetchone()[0]).lower(), "delete")
        finally:
            check.close()
        memory = sqlite3.connect(":memory:")
        try:
            with self.assertRaises(cd.CommonDrillError):
                cd.sqlite_online_backup(memory, dest)
        finally:
            memory.close()

        locked_db = ws.work_root / "locked.sqlite3"
        setup = sqlite3.connect(str(locked_db))
        try:
            setup.execute("CREATE TABLE t(id INTEGER PRIMARY KEY)")
            setup.execute("INSERT INTO t(id) VALUES(1)")
            setup.commit()
        finally:
            setup.close()
        locker = sqlite3.connect(str(locked_db), isolation_level=None)
        locker.execute("PRAGMA journal_mode=DELETE")
        locker.execute("BEGIN EXCLUSIVE")
        locker.execute("INSERT INTO t(id) VALUES(2)")
        locked_dest = ws.work_root / "locked-copy.sqlite3"
        src_ro = cd.connect_readonly(locked_db, timeout=0.25)
        started = time.monotonic()
        try:
            with self.assertRaises(cd.SqliteBackupBusyError) as ctx:
                cd.sqlite_online_backup(
                    src_ro,
                    locked_dest,
                    pages=1,
                    sleep_seconds=0.01,
                    busy_timeout_seconds=0.15,
                )
            self.assertLess(time.monotonic() - started, 2.0)
            self.assertIn(ctx.exception.status, (cd.SQLITE_BUSY, cd.SQLITE_LOCKED))
        finally:
            src_ro.close()
            locker.rollback()
            locker.close()
            if os.path.lexists(locked_dest):
                cd.remove_path(locked_dest)

    def test_publish_fsync_failure_rolls_back_single_file_and_d08_pairs(self) -> None:
        # Single-file restore chain: fsync failure after link leaves no target/staging.
        ws = self.make_ws()
        mt.initialize_d08_generations(ws)
        source_sha = cd.sha256_file(ws.source_path)
        backup4_sha = cd.sha256_file(mt.backup_db_path(ws, 4))
        with mock.patch.object(
            cd, "fsync_dir", side_effect=OSError("injected restore dir fsync failure")
        ):
            with self.assertRaises(OSError):
                mt.restore_backup(ws, "fsync-single")
        self.assertFalse(os.path.lexists(ws.import_root / "fsync-single.sqlite3"))
        self.assertEqual(
            [
                entry.name
                for entry in ws.import_root.iterdir()
                if entry.name.startswith(mt.STAGING_PREFIX)
            ],
            [],
        )
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        self.assertEqual(cd.sha256_file(mt.backup_db_path(ws, 4)), backup4_sha)
        retry = mt.restore_backup(ws, "fsync-single")
        self.assertEqual(retry["selected_generation"], 4)
        self.assertTrue((ws.import_root / "fsync-single.sqlite3").is_file())
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

        # D08 first link (db) fsync failure: no db/meta half pair, staging cleaned.
        ws_first = self.make_ws()
        mt.initialize_d08_generations(ws_first)
        mt.advance_d08_generation5(ws_first)
        source_first = cd.sha256_file(ws_first.source_path)
        exports_before = md._tree_snapshot(ws_first.export_root)
        first_calls: list[Path] = []

        def fail_first_fsync(parent: Path) -> None:
            first_calls.append(parent)
            raise OSError("injected first-link dir fsync failure")

        with mock.patch.object(cd, "fsync_dir", side_effect=fail_first_fsync):
            with self.assertRaises(mt.BackupError):
                mt.create_backup(ws_first, 5, probe_restore=True)
        self.assertEqual(len(first_calls), 1)
        self.assertFalse(os.path.lexists(mt.backup_db_path(ws_first, 5)))
        self.assertFalse(os.path.lexists(mt.backup_meta_path(ws_first, 5)))
        self.assertEqual(
            [
                entry.name
                for entry in ws_first.export_root.iterdir()
                if entry.name.startswith(mt.STAGING_PREFIX)
            ],
            [],
        )
        self.assertEqual(cd.sha256_file(ws_first.source_path), source_first)
        self.assertEqual(md._tree_snapshot(ws_first.export_root), exports_before)
        retry_first = mt.create_backup(ws_first, 5, probe_restore=True)
        self.assertTrue(retry_first["restore_probe_ok"])
        self.assertTrue(mt.verify_backup(ws_first, 5, probe_restore=True)["restore_probe_ok"])
        self.assertEqual(cd.sha256_file(ws_first.source_path), source_first)

        # D08 second link (meta) fsync failure: rollback both links, no half pair.
        ws_second = self.make_ws()
        mt.initialize_d08_generations(ws_second)
        mt.advance_d08_generation5(ws_second)
        source_second = cd.sha256_file(ws_second.source_path)
        exports_before_second = md._tree_snapshot(ws_second.export_root)
        original_fsync_dir = cd.fsync_dir
        second_calls: list[Path] = []

        def fail_second_fsync(parent: Path) -> None:
            second_calls.append(parent)
            if len(second_calls) == 2:
                raise OSError("injected second-link dir fsync failure")
            original_fsync_dir(parent)

        with mock.patch.object(cd, "fsync_dir", side_effect=fail_second_fsync):
            with self.assertRaises(mt.BackupError):
                mt.create_backup(ws_second, 5, probe_restore=True)
        self.assertEqual(len(second_calls), 2)
        self.assertFalse(os.path.lexists(mt.backup_db_path(ws_second, 5)))
        self.assertFalse(os.path.lexists(mt.backup_meta_path(ws_second, 5)))
        self.assertEqual(
            [
                entry.name
                for entry in ws_second.export_root.iterdir()
                if entry.name.startswith(mt.STAGING_PREFIX)
            ],
            [],
        )
        self.assertEqual(cd.sha256_file(ws_second.source_path), source_second)
        self.assertEqual(md._tree_snapshot(ws_second.export_root), exports_before_second)
        retry_second = mt.create_backup(ws_second, 5, probe_restore=True)
        self.assertTrue(retry_second["restore_probe_ok"])
        self.assertTrue(
            mt.verify_backup(ws_second, 5, probe_restore=True)["restore_probe_ok"]
        )
        self.assertEqual(cd.sha256_file(ws_second.source_path), source_second)

    def test_unittest_structured_result_and_privacy(self) -> None:
        secret = "SECRET-UNITTEST-EXCEPTION-DO-NOT-PRINT"

        class PassingCase(unittest.TestCase):
            def test_ok(self) -> None:
                self.assertTrue(True)

        class SkippedCase(unittest.TestCase):
            @unittest.skip("skip reason")
            def test_skip(self) -> None:
                self.fail("never")

        class BrokenCase(unittest.TestCase):
            def test_failure(self) -> None:
                self.fail(secret)

            def test_error(self) -> None:
                raise RuntimeError(secret)

        suite = unittest.TestSuite(
            [
                PassingCase("test_ok"),
                SkippedCase("test_skip"),
                BrokenCase("test_failure"),
                BrokenCase("test_error"),
            ]
        )
        report = cd.run_unittest_suite(suite, emit_text=False, suite_label="synthetic")
        self.assertEqual(report["format"], cd.UNITTEST_REPORT_FORMAT)
        self.assertEqual(report["format_version"], 1)
        self.assertEqual(report["suite"], "synthetic")
        self.assertEqual(report["tests_run"], 4)
        self.assertEqual(report["tests_passed"], 1)
        self.assertEqual(report["failures"], 1)
        self.assertEqual(report["errors"], 1)
        self.assertEqual(report["skipped"], 1)
        self.assertFalse(report["successful"])
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["exit_code"], 1)
        self.assertTrue(any("test_failure" in name for name in report["failed_tests"]))
        self.assertTrue(any("test_error" in name for name in report["error_tests"]))
        dumped = json.dumps(report)
        self.assertNotIn(secret, dumped)
        self.assertNotIn("Traceback", dumped)

        stream = io.StringIO()
        ok_report = cd.run_unittest_suite(
            unittest.TestSuite([PassingCase("test_ok")]),
            emit_text=True,
            stream=stream,
            suite_label="ok",
        )
        self.assertTrue(ok_report["successful"])
        self.assertEqual(ok_report["tests_run"], 1)
        self.assertEqual(ok_report["tests_passed"], 1)
        self.assertIn("OK", stream.getvalue())

        empty = cd.run_unittest_suite(unittest.TestSuite(), emit_text=False)
        self.assertEqual(empty["tests_run"], 0)
        self.assertEqual(empty["tests_passed"], 0)
        self.assertTrue(empty["successful"])

        output = io.StringIO()
        with mock.patch.object(cd, "run_unittest_discovery", return_value=report):
            with contextlib.redirect_stdout(output):
                rc = cd.run_unittest_cli(HERE, "unused-pattern.py", json_output=True)
        self.assertEqual(rc, 1)
        printed = json.loads(output.getvalue())
        self.assertEqual(printed["format"], cd.UNITTEST_REPORT_FORMAT)
        self.assertNotIn(secret, output.getvalue())

    def test_actual_chain_reuse_of_common_helpers(self) -> None:
        ws = self.make_ws()
        path = ws.work_root / "reuse.txt"
        path.write_bytes(b"reuse")
        sentinel = "f" * 64
        with mock.patch.object(cd, "sha256_file", return_value=sentinel) as digest_mock:
            self.assertEqual(idrill._sha256_file(path), sentinel)
            self.assertEqual(md._sha256_file(path), sentinel)
            self.assertGreaterEqual(digest_mock.call_count, 2)
        with mock.patch.object(cd, "guard_workspace_file", return_value=path) as guard_mock:
            self.assertEqual(md._guard_workspace_file(ws, path, "sample"), path)
            self.assertEqual(lc._guard_workspace_file(ws, path, "sample"), path)
            self.assertEqual(rec._guard_ws_file(ws, path, "sample"), path)
            self.assertEqual(mt._guard_ws_file(ws, path, "sample"), path)
            self.assertEqual(guard_mock.call_count, 4)
        source_db = ws.work_root / "reuse.sqlite3"
        conn = sqlite3.connect(str(source_db))
        try:
            conn.execute("CREATE TABLE t(x INTEGER)")
            conn.execute("INSERT INTO t(x) VALUES(42)")
            conn.commit()
        finally:
            conn.close()
        dest = ws.work_root / "reuse-copy.sqlite3"
        with mock.patch.object(cd, "sqlite_online_backup", wraps=cd.sqlite_online_backup) as backup_mock:
            src = cd.connect_readonly(source_db)
            try:
                mt._online_backup(src, dest)
            finally:
                src.close()
            self.assertEqual(backup_mock.call_count, 1)
        verify = sqlite3.connect(str(dest))
        try:
            self.assertEqual(verify.execute("SELECT x FROM t").fetchone()[0], 42)
        finally:
            verify.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--json"]:
        raise SystemExit(cd.run_unittest_cli(HERE, Path(__file__).name, json_output=True))
    if sys.argv[1:]:
        raise SystemExit("usage: test_common_drill.py [--json]")
    unittest.main(verbosity=2)
