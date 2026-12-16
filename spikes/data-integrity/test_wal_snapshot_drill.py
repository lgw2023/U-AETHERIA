#!/usr/bin/env python3
"""D16 自建 WAL 隔离快照、源保护与诊断报告测试。"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import maintenance_drill as mt  # noqa: E402
import health_drill as h  # noqa: E402
import wal_snapshot_drill as d16  # noqa: E402


class WalSnapshotDrillTests(unittest.TestCase):
    def make_ws(self) -> lc.Workspace:
        ws = d16.create_wal_snapshot_workspace()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        return ws

    def make_source(self, ws: lc.Workspace) -> d16.WalSource:
        source = d16.create_wal_source(ws)
        self.addCleanup(source.close)
        return source

    def test_wal_source_uncheckpointed_commit_and_d15_direct_rejection(self) -> None:
        ws = self.make_ws()
        source = self.make_source(ws)
        self.assertEqual(source.main_sha_before_commit, source.main_sha_after_commit)
        self.assertGreater(source.wal_bytes_after_commit, 0)
        wal_path = Path(str(source.source_path) + "-wal")
        shm_path = Path(str(source.source_path) + "-shm")
        self.assertTrue(wal_path.is_file())
        self.assertTrue(shm_path.is_file())
        self.assertEqual(os.lstat(wal_path).st_nlink, 1)
        self.assertEqual(os.lstat(shm_path).st_nlink, 1)

        # Independent read-only source connection sees the WAL revision.
        ro = cd.connect_readonly(source.source_path, timeout=d16.SQLITE_TIMEOUT_SECONDS)
        try:
            row = ro.execute(
                "SELECT version, updated_at, payload FROM items "
                "WHERE owner_id=? AND character_id=? AND item_id=?",
                (
                    source.scope[0],
                    source.scope[1],
                    source.item_id,
                ),
            ).fetchone()
            self.assertEqual(int(row[0]), 2)
            self.assertEqual(row[2], mt._payload(source.scope, source.item_id, 2))
        finally:
            ro.close()

        # Raw main copy lacks the uncheckpointed WAL revision.
        raw = ws.work_root / "raw-main.sqlite3"
        with open(source.source_path, "rb") as sf, open(raw, "xb") as df:
            df.write(sf.read())
            df.flush()
            os.fsync(df.fileno())
        raw_conn = cd.connect_readonly(raw, timeout=d16.SQLITE_TIMEOUT_SECONDS)
        try:
            raw_stats = d16._read_view_stats(raw_conn)
            self.assertEqual(
                raw_stats["version_sum"], source.baseline_stats["version_sum"]
            )
            self.assertEqual(
                raw_stats["content_digest"], source.baseline_stats["content_digest"]
            )
        finally:
            raw_conn.close()

        # D15 still refuses direct WAL/sidecar without modifying source.
        main_sha = cd.sha256_file(source.source_path)
        wal_sha = cd.sha256_file(wal_path)
        direct = h.diagnose_database(
            ws,
            source.source_path,
            expected_schema_version=1,
            expected_tables=d16.EXPECTED_TABLES,
        )
        h.validate_diagnostic_report(direct)
        self.assertEqual(direct["health"], "unhealthy")
        self.assertIn(
            "unsupported_journal_mode",
            [fault["code"] for fault in direct["faults"]],
        )
        self.assertEqual(direct["checks"]["readonly_open"], "skipped")
        self.assertEqual(cd.sha256_file(source.source_path), main_sha)
        self.assertEqual(cd.sha256_file(wal_path), wal_sha)

        result = d16.capture_wal_snapshot(ws, source.source_path, "d15-snapshot")
        d16.validate_snapshot_report(result.report)
        self.assertEqual(
            result.report["snapshot"]["version_sum"],
            source.baseline_stats["version_sum"] + 1,
        )
        diag = d16.diagnose_wal_snapshot(ws, result.path)
        self.assertEqual(diag["health"], "healthy")
        self.assertEqual(diag["database"]["source_sha256"], cd.sha256_file(result.path))
        for suffix in cd.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(result.path) + suffix))
        self.assertEqual(cd.sha256_file(source.source_path), main_sha)
        self.assertEqual(cd.sha256_file(wal_path), wal_sha)

    def test_fixed_snapshot_isolation_uncommitted_and_concurrent_commit(self) -> None:
        ws = self.make_ws()
        source = self.make_source(ws)
        main_sha = cd.sha256_file(source.source_path)
        with d16.open_wal_snapshot(ws, source.source_path) as session:
            fixed_stats = session.snapshot_stats()
            self.assertEqual(
                fixed_stats["version_sum"],
                source.baseline_stats["version_sum"] + 1,
            )
            order: dict[str, Any] = {}
            commit_event = threading.Event()
            errors: list[BaseException] = []
            scope1 = mt.SCOPES[1]
            values = d16._trusted_revision_values(1, scope1, 2, 2)

            def concurrent_commit() -> None:
                conn: sqlite3.Connection | None = None
                try:
                    commit_event.wait(timeout=5.0)
                    order["snapshot_fixed"] = time.monotonic()
                    conn = d16._connect_rw(source.source_path)
                    conn.execute("PRAGMA wal_autocheckpoint=0")
                    conn.execute("BEGIN IMMEDIATE")
                    conn.execute(
                        "UPDATE items SET kind=?, payload=?, search_text=?, version=?, "
                        "updated_at=? WHERE owner_id=? AND character_id=? AND item_id=? "
                        "AND state='active'",
                        (
                            *values,
                            scope1[0],
                            scope1[1],
                            2,
                        ),
                    )
                    conn.execute("COMMIT")
                    order["commit_done"] = time.monotonic()
                except BaseException as exc:  # noqa: BLE001 - thread capture
                    errors.append(exc)
                finally:
                    if conn is not None:
                        try:
                            conn.close()
                        except sqlite3.Error:
                            pass

            thread = threading.Thread(target=concurrent_commit, daemon=True)
            order["snapshot_fixed"] = time.monotonic()
            thread.start()
            commit_event.set()
            thread.join(timeout=5.0)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            self.assertGreater(order["commit_done"], order["snapshot_fixed"])
            self.assertEqual(session.snapshot_stats(), fixed_stats)

            # Independent uncommitted write transaction remains invisible.
            uncommitted = d16._connect_rw(source.source_path)
            try:
                uncommitted.execute("PRAGMA wal_autocheckpoint=0")
                uncommitted.execute("BEGIN IMMEDIATE")
                uncommitted.execute(
                    "UPDATE items SET payload=? WHERE owner_id=? AND character_id=? "
                    "AND item_id=?",
                    (
                        "SENSITIVE_UNCOMMITTED",
                        mt.SCOPES[2][0],
                        mt.SCOPES[2][1],
                        3,
                    ),
                )
                self.assertEqual(session.snapshot_stats(), fixed_stats)
                snapshot_a = session.capture("snapshot-a")
                d16.validate_snapshot_report(snapshot_a.report)
                self.assertEqual(
                    snapshot_a.report["snapshot"]["version_sum"],
                    fixed_stats["version_sum"],
                )
                conn_a = cd.connect_readonly(
                    snapshot_a.path, timeout=d16.SQLITE_TIMEOUT_SECONDS
                )
                try:
                    snapshot_stats = d16._read_view_stats(conn_a)
                finally:
                    conn_a.close()
                self.assertEqual(snapshot_stats, fixed_stats)
            finally:
                uncommitted.execute("ROLLBACK")
                uncommitted.close()

        # Next independent snapshot round sees the concurrent commit only.
        with d16.open_wal_snapshot(ws, source.source_path) as next_session:
            next_stats = next_session.snapshot_stats()
            self.assertEqual(next_stats["version_sum"], fixed_stats["version_sum"] + 1)
            self.assertNotEqual(next_stats["content_digest"], fixed_stats["content_digest"])
            self.assertEqual(next_stats["items"], fixed_stats["items"])
            snapshot_b = next_session.capture("snapshot-b")
            d16.validate_snapshot_report(snapshot_b.report)
            self.assertEqual(
                snapshot_b.report["snapshot"]["content_digest"],
                next_stats["content_digest"],
            )
        self.assertEqual(cd.sha256_file(source.source_path), main_sha)
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-a.sqlite3-wal"))
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-b.sqlite3-shm"))

    def test_snapshot_single_file_diagnosis_redaction_and_report_publication(self) -> None:
        ws = self.make_ws()
        source = self.make_source(ws)
        sentinel = "SENSITIVE_D16_FAKE_CONTENT"
        source.conn.execute("BEGIN IMMEDIATE")
        source.conn.execute(
            "UPDATE items SET payload=?, search_text=? WHERE owner_id=? AND character_id=? AND item_id=2",
            (sentinel, sentinel, source.scope[0], source.scope[1]),
        )
        source.conn.execute("COMMIT")
        result = d16.capture_wal_snapshot(ws, source.source_path, "redacted")
        d16.validate_snapshot_report(result.report)
        report_path = d16.write_snapshot_report(ws, "redacted", result.report)
        parsed = cd.strict_json_loads(report_path.read_text(encoding="utf-8"))
        d16.validate_snapshot_report(parsed)
        self.assertEqual(parsed, result.report)
        diag = d16.diagnose_wal_snapshot(ws, result.path)
        h.validate_diagnostic_report(diag)
        self.assertEqual(diag["health"], "healthy")
        self.assertEqual(diag["database"]["journal_mode"], "delete")
        for suffix in cd.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(result.path) + suffix))
        serialized = json.dumps(result.report, ensure_ascii=False, sort_keys=True)
        for forbidden in (
            sentinel,
            "owner-alpha",
            "payload-owner",
            "activeitem",
            str(ws.root),
            "/",
            "\\",
            "SELECT ",
        ):
            self.assertNotIn(forbidden, serialized)
        self.assertEqual(result.report["source_protection"]["journal_mode"], "wal")
        self.assertIs(result.report["source_protection"]["checkpoint_performed"], False)
        self.assertIs(
            result.report["source_protection"]["source_sidecars_manually_edited"], False
        )
        self.assertEqual(
            result.report["source_protection"]["shm_policy"],
            "sqlite_shared_memory_locking_only",
        )
        self.assertEqual(
            result.report["source_protection"]["snapshot_mechanism"],
            "sqlite_backup_from_fixed_read_transaction",
        )

    def test_source_path_authority_and_parameter_rejections(self) -> None:
        ws = self.make_ws()
        source = self.make_source(ws)
        existing = d16.capture_wal_snapshot(ws, source.source_path, "existing")
        existing_sha = cd.sha256_file(existing.path)
        source_main_sha = cd.sha256_file(source.source_path)
        source_wal_sha = cd.sha256_file(
            Path(str(source.source_path) + "-wal")
        )

        link = ws.work_root / "source-link.sqlite3"
        os.symlink(source.source_path, link)
        try:
            with self.assertRaises(d16.WalSnapshotSafetyError):
                d16.capture_wal_snapshot(ws, link, "reject-link")
        finally:
            link.unlink()

        hard = ws.work_root / "source-hardlink.sqlite3"
        os.link(source.source_path, hard)
        try:
            with self.assertRaises(d16.WalSnapshotSafetyError):
                d16.capture_wal_snapshot(ws, hard, "reject-hard")
        finally:
            hard.unlink()

        parent_link = ws.work_root / "parent-link"
        os.symlink(ws.root.parent, parent_link)
        try:
            with self.assertRaises(d16.WalSnapshotSafetyError):
                d16.capture_wal_snapshot(
                    ws, parent_link / "outside-d16.sqlite3", "reject-parent"
                )
        finally:
            parent_link.unlink()
        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.capture_wal_snapshot(
                ws, ws.work_root / "missing-d16.sqlite3", "reject-missing"
            )
        # Separate workspace with tampered authority metadata proves source binding.
        other_ws = self.make_ws()
        other = self.make_source(other_ws)
        other.conn.execute("BEGIN IMMEDIATE")
        other.conn.execute(
            "UPDATE maint_meta SET value=? WHERE key='workspace_id'",
            ("0" * 32,),
        )
        other.conn.execute("COMMIT")
        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.open_wal_snapshot(other_ws, other.source_path)

        for bad_name in ("", "Upper", "with space", "a/b", "x" * 33):
            with self.assertRaises(d16.WalSnapshotValidationError):
                d16.capture_wal_snapshot(ws, source.source_path, bad_name)
        for bad_timeout in (0, -1, True, float("nan"), float("inf"), 99):
            with self.assertRaises(d16.WalSnapshotValidationError):
                d16.capture_wal_snapshot(
                    ws, source.source_path, "bad-timeout", backup_timeout_seconds=bad_timeout
                )
        self.assertEqual(cd.sha256_file(existing.path), existing_sha)
        self.assertEqual(cd.sha256_file(source.source_path), source_main_sha)
        self.assertEqual(
            cd.sha256_file(Path(str(source.source_path) + "-wal")), source_wal_sha
        )
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-reject-link.sqlite3"))
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-reject-hard.sqlite3"))

    def test_existing_staging_replacement_interrupt_and_report_protection(self) -> None:
        ws = self.make_ws()
        source = self.make_source(ws)
        existing = d16.capture_wal_snapshot(ws, source.source_path, "existing")
        existing_bytes = existing.path.read_bytes()
        existing_sha = cd.sha256_file(existing.path)
        source_main = cd.sha256_file(source.source_path)
        source_wal = cd.sha256_file(Path(str(source.source_path) + "-wal"))

        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.capture_wal_snapshot(ws, source.source_path, "existing")
        self.assertEqual(existing.path.read_bytes(), existing_bytes)

        staging = ws.work_root / f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-collision.sqlite3"
        staging.write_bytes(b"PREEXISTING")
        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.capture_wal_snapshot(ws, source.source_path, "collision")
        self.assertEqual(staging.read_bytes(), b"PREEXISTING")
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-collision.sqlite3"))
        staging.unlink()

        def fail_after_backup(stage: str) -> None:
            if stage == "after_backup":
                raise d16.WalSnapshotSafetyError("injected")

        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.capture_wal_snapshot(
                ws, source.source_path, "inject", fault_hook=fail_after_backup
            )
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-inject.sqlite3"))
        self.assertFalse(
            any(
                entry.name.startswith(f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-inject")
                for entry in ws.work_root.iterdir()
            )
        )

        def interrupt(stage: str) -> None:
            if stage == "after_backup":
                raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            d16.capture_wal_snapshot(
                ws, source.source_path, "interrupt", fault_hook=interrupt
            )
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-interrupt.sqlite3"))
        self.assertFalse(
            any(
                entry.name.startswith(f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-interrupt")
                for entry in ws.work_root.iterdir()
            )
        )

        def replace_symlink(stage: str) -> None:
            if stage == "before_publish":
                path = ws.work_root / f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-replace.sqlite3"
                path.unlink()
                os.symlink(existing.path, path)

        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.capture_wal_snapshot(
                ws, source.source_path, "replace", fault_hook=replace_symlink
            )
        replace_path = ws.work_root / f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-replace.sqlite3"
        self.assertTrue(replace_path.is_symlink())
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-replace.sqlite3"))
        replace_path.unlink()

        def tamper_same_inode(stage: str) -> None:
            if stage == "before_publish":
                path = ws.work_root / f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-tamper.sqlite3"
                with open(path, "r+b") as handle:
                    handle.seek(0)
                    handle.write(b"TAMPERED")

        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.capture_wal_snapshot(
                ws, source.source_path, "tamper", fault_hook=tamper_same_inode
            )
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-tamper.sqlite3"))
        self.assertFalse(
            os.path.lexists(
                ws.work_root / f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-tamper.sqlite3"
            )
        )

        def fail_post_publish(stage: str) -> None:
            if stage == "after_publish":
                raise d16.WalSnapshotSafetyError("injected post publish")

        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.capture_wal_snapshot(
                ws, source.source_path, "post-fail", fault_hook=fail_post_publish
            )
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-post-fail.sqlite3"))

        def swap_target(stage: str) -> None:
            if stage == "after_publish":
                target = ws.work_root / "snapshot-swap.sqlite3"
                os.unlink(target)
                os.link(existing.path, target)
                raise d16.WalSnapshotSafetyError("injected swap")

        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.capture_wal_snapshot(
                ws, source.source_path, "swap", fault_hook=swap_target
            )
        swapped = ws.work_root / "snapshot-swap.sqlite3"
        self.assertTrue(os.path.lexists(swapped))
        self.assertEqual(cd.sha256_file(swapped), existing_sha)
        swapped.unlink()
        self.assertEqual(existing.path.read_bytes(), existing_bytes)
        self.assertEqual(os.lstat(existing.path).st_nlink, 1)

        report_path = d16.write_snapshot_report(ws, "existing-report", existing.report)
        report_bytes = report_path.read_bytes()
        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.write_snapshot_report(ws, "existing-report", existing.report)
        self.assertEqual(report_path.read_bytes(), report_bytes)

        def fail_report_stage(stage: str) -> None:
            if stage == "after_staging_write":
                raise d16.WalSnapshotSafetyError("injected report failure")

        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.write_snapshot_report(
                ws, "new-report", existing.report, fault_hook=fail_report_stage
            )
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-report-new-report.json"))
        self.assertFalse(
            any(
                entry.name.startswith(d16.REPORT_STAGING_PREFIX)
                for entry in ws.work_root.iterdir()
            )
        )
        self.assertEqual(cd.sha256_file(existing.path), existing_sha)
        self.assertEqual(cd.sha256_file(source.source_path), source_main)
        self.assertEqual(cd.sha256_file(Path(str(source.source_path) + "-wal")), source_wal)

    def test_staging_sidecar_collisions_source_binding_and_hash_window(self) -> None:
        ws = self.make_ws()
        source = self.make_source(ws)
        existing = d16.capture_wal_snapshot(ws, source.source_path, "existing")
        existing_bytes = existing.path.read_bytes()
        existing_sha = cd.sha256_file(existing.path)
        source_main_sha = cd.sha256_file(source.source_path)
        source_wal_sha = cd.sha256_file(Path(str(source.source_path) + "-wal"))

        def assert_existing_and_source_intact() -> None:
            self.assertEqual(existing.path.read_bytes(), existing_bytes)
            self.assertEqual(cd.sha256_file(existing.path), existing_sha)
            self.assertEqual(os.lstat(existing.path).st_nlink, 1)
            self.assertEqual(cd.sha256_file(source.source_path), source_main_sha)
            self.assertEqual(
                cd.sha256_file(Path(str(source.source_path) + "-wal")),
                source_wal_sha,
            )

        # Pre-existing staging sidecars (regular and symlink) for all suffixes.
        for suffix in cd.SIDECAR_SUFFIXES:
            for kind in ("file", "symlink"):
                name = f"pre-{suffix[1:]}-{kind}"
                with self.subTest(stage="pre-existing", suffix=suffix, kind=kind):
                    staging = (
                        ws.work_root
                        / f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-{name}.sqlite3"
                    )
                    side = Path(str(staging) + suffix)
                    sentinel = ws.work_root / f"sentinel-{name}.bin"
                    trigger = ws.work_root / f"trigger-{name}.bin"
                    trigger.write_bytes(b"TRIGGER")
                    if kind == "file":
                        side.write_bytes(b"PRESENT-SIDECAR")
                    else:
                        os.symlink(trigger, side)
                    try:
                        with self.assertRaises(d16.WalSnapshotSafetyError):
                            d16.capture_wal_snapshot(ws, source.source_path, name)
                        self.assertTrue(os.path.lexists(side))
                        if kind == "file":
                            self.assertEqual(side.read_bytes(), b"PRESENT-SIDECAR")
                        else:
                            self.assertTrue(side.is_symlink())
                            self.assertEqual(os.readlink(side), str(trigger))
                        self.assertFalse(
                            os.path.lexists(ws.work_root / f"snapshot-{name}.sqlite3")
                        )
                        self.assertFalse(os.path.lexists(staging))
                        self.assertEqual(trigger.read_bytes(), b"TRIGGER")
                        assert_existing_and_source_intact()
                    finally:
                        if os.path.lexists(side):
                            os.unlink(side)
                        if sentinel.exists():
                            sentinel.unlink()
                        trigger.unlink()

        # Mid-injection sidecars created after staging_reserved before SQLite opens.
        for suffix in cd.SIDECAR_SUFFIXES:
            for kind in ("file", "symlink"):
                name = f"mid-{suffix[1:]}-{kind}"
                with self.subTest(stage="staging_reserved", suffix=suffix, kind=kind):
                    staging = (
                        ws.work_root
                        / f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-{name}.sqlite3"
                    )
                    side = Path(str(staging) + suffix)
                    trigger = ws.work_root / f"trigger-{name}.bin"
                    trigger.write_bytes(b"TRIGGER")

                    def inject(stage: str, _side=side, _kind=kind, _trigger=trigger) -> None:
                        if stage == "staging_reserved":
                            if _kind == "file":
                                _side.write_bytes(b"INJECTED-SIDECAR")
                            else:
                                os.symlink(_trigger, _side)

                    with self.assertRaises(d16.WalSnapshotSafetyError):
                        d16.capture_wal_snapshot(
                            ws, source.source_path, name, fault_hook=inject
                        )
                    self.assertTrue(os.path.lexists(side))
                    if kind == "file":
                        self.assertEqual(side.read_bytes(), b"INJECTED-SIDECAR")
                    else:
                        self.assertTrue(side.is_symlink())
                        self.assertEqual(os.readlink(side), str(trigger))
                    self.assertEqual(trigger.read_bytes(), b"TRIGGER")
                    self.assertFalse(
                        os.path.lexists(ws.work_root / f"snapshot-{name}.sqlite3")
                    )
                    self.assertFalse(os.path.lexists(staging))
                    assert_existing_and_source_intact()
                    if os.path.lexists(side):
                        os.unlink(side)
                    trigger.unlink()

        # Staging main replacement right after reservation (before SQLite opens).
        def replace_staging(stage: str) -> None:
            if stage == "staging_reserved":
                staging = (
                    ws.work_root
                    / f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-replace-mid.sqlite3"
                )
                backup = ws.work_root / "replaced-staging-original.bin"
                os.replace(staging, backup)
                os.symlink(existing.path, staging)

        with self.assertRaises(d16.WalSnapshotSafetyError):
            d16.capture_wal_snapshot(
                ws, source.source_path, "replace-mid", fault_hook=replace_staging
            )
        replace_mid_path = (
            ws.work_root / f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-replace-mid.sqlite3"
        )
        self.assertTrue(replace_mid_path.is_symlink())
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-replace-mid.sqlite3"))
        replace_mid_path.unlink()
        (ws.work_root / "replaced-staging-original.bin").unlink()
        assert_existing_and_source_intact()

        # Source rebinding after fixed view: main/WAL/SHM links, replaced identity,
        # missing SHM and unsuitable journal must all fail before hashing/backup.
        source_parent = source.source_path.parent
        bind_cases: list[tuple[str, str]] = []
        for label in ("main", "wal", "shm"):
            bind_cases.append((f"{label}-symlink", label))
        bind_cases.append(("shm-missing", "shm-missing"))
        bind_cases.append(("main-new-identity", "main-new-identity"))
        bind_cases.append(("journal-present", "journal-present"))

        for case_label, action in bind_cases:
            with self.subTest(source_binding=case_label):
                backup_path = source_parent / f"backup-{action}.orig"
                journal_path = Path(str(source.source_path) + "-journal")
                if action == "main":
                    target_path = source.source_path
                elif action == "wal":
                    target_path = Path(str(source.source_path) + "-wal")
                elif action == "shm":
                    target_path = Path(str(source.source_path) + "-shm")
                elif action == "shm-missing":
                    target_path = Path(str(source.source_path) + "-shm")
                elif action == "main-new-identity":
                    target_path = source.source_path
                else:
                    target_path = journal_path

                def mutate_source(stage: str) -> None:
                    if stage != "staging_reserved":
                        return
                    if action in ("main", "wal", "shm"):
                        os.replace(target_path, backup_path)
                        os.symlink(existing.path, target_path)
                    elif action == "shm-missing":
                        os.replace(target_path, backup_path)
                    elif action == "main-new-identity":
                        os.replace(target_path, backup_path)
                        with open(existing.path, "rb") as sf, open(target_path, "xb") as df:
                            df.write(sf.read())
                            df.flush()
                            os.fsync(df.fileno())
                    elif action == "journal-present":
                        journal_path.write_bytes(b"UNSUITABLE-JOURNAL")

                with d16.open_wal_snapshot(ws, source.source_path) as session:
                    try:
                        with self.assertRaises(d16.WalSnapshotSafetyError):
                            session.capture(
                                f"bind-{case_label}", fault_hook=mutate_source
                            )
                        self.assertFalse(
                            os.path.lexists(
                                ws.work_root / f"snapshot-bind-{case_label}.sqlite3"
                            )
                        )
                        self.assertFalse(
                            any(
                                entry.name.startswith(
                                    f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-bind-{case_label}"
                                )
                                for entry in ws.work_root.iterdir()
                            )
                        )
                        if action == "journal-present":
                            self.assertEqual(
                                journal_path.read_bytes(), b"UNSUITABLE-JOURNAL"
                            )
                    finally:
                        if action in ("main", "wal", "shm"):
                            if os.path.islink(target_path):
                                os.unlink(target_path)
                            os.replace(backup_path, target_path)
                        elif action == "shm-missing":
                            os.replace(backup_path, target_path)
                        elif action == "main-new-identity":
                            os.unlink(target_path)
                            os.replace(backup_path, target_path)
                        elif action == "journal-present":
                            journal_path.unlink()
                    assert_existing_and_source_intact()

        # Missing SHM at session init is rejected too.
        shm_path = Path(str(source.source_path) + "-shm")
        shm_backup = source_parent / "backup-init-shm.orig"
        os.replace(shm_path, shm_backup)
        try:
            with self.assertRaises(d16.WalSnapshotSafetyError):
                d16.open_wal_snapshot(ws, source.source_path)
        finally:
            os.replace(shm_backup, shm_path)
        assert_existing_and_source_intact()

        # A concurrent WAL commit during the capture hash window must fail safely.
        with d16.open_wal_snapshot(ws, source.source_path) as session:
            fixed_before = session.snapshot_stats()
            scope1 = mt.SCOPES[1]
            kind, payload, search_text, version, updated_at = (
                d16._trusted_revision_values(1, scope1, 2, 2)
            )

            def concurrent_capture_write(stage: str) -> None:
                if stage == "after_backup":
                    writer = d16._connect_rw(source.source_path)
                    try:
                        writer.execute("PRAGMA wal_autocheckpoint=0")
                        writer.execute("BEGIN IMMEDIATE")
                        writer.execute(
                            "UPDATE items SET kind=?, payload=?, search_text=?, version=?, "
                            "updated_at=? WHERE owner_id=? AND character_id=? AND item_id=? "
                            "AND state='active'",
                            (
                                kind,
                                payload,
                                search_text,
                                version,
                                updated_at,
                                scope1[0],
                                scope1[1],
                                2,
                            ),
                        )
                        writer.execute("COMMIT")
                    finally:
                        writer.close()

            with self.assertRaises(d16.WalSnapshotSafetyError):
                session.capture(
                    "hash-window", fault_hook=concurrent_capture_write
                )
            self.assertFalse(os.path.lexists(ws.work_root / "snapshot-hash-window.sqlite3"))
            self.assertFalse(
                any(
                    entry.name.startswith(
                        f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-hash-window"
                    )
                    for entry in ws.work_root.iterdir()
                )
            )
            self.assertEqual(session.snapshot_stats(), fixed_before)
        # The concurrent real writer committed to WAL (legitimately changing WAL
        # digest); captured/source main and existing snapshot remain protected.
        self.assertEqual(existing.path.read_bytes(), existing_bytes)
        self.assertEqual(cd.sha256_file(existing.path), existing_sha)
        self.assertEqual(os.lstat(existing.path).st_nlink, 1)
        self.assertEqual(cd.sha256_file(source.source_path), source_main_sha)
        self.assertNotEqual(
            cd.sha256_file(Path(str(source.source_path) + "-wal")),
            source_wal_sha,
        )

    def test_busy_destination_lock_bounded_and_cleanup(self) -> None:
        ws = self.make_ws()
        source = self.make_source(ws)
        existing = d16.capture_wal_snapshot(ws, source.source_path, "existing")
        existing_sha = cd.sha256_file(existing.path)
        source_main = cd.sha256_file(source.source_path)
        source_wal = cd.sha256_file(Path(str(source.source_path) + "-wal"))
        staging = ws.work_root / f"{d16.SNAPSHOT_STAGING_PREFIX}snapshot-busy.sqlite3"
        holder: dict[str, sqlite3.Connection | None] = {"conn": None}

        def lock_staging(stage: str) -> None:
            if stage == "staging_reserved":
                conn = sqlite3.connect(str(staging), isolation_level=None)
                holder["conn"] = conn
                conn.execute("PRAGMA journal_mode=DELETE")
                conn.execute("CREATE TABLE held(x INTEGER)")
                conn.execute("INSERT INTO held VALUES(1)")
                conn.execute("BEGIN EXCLUSIVE")

        started = time.monotonic()
        try:
            with self.assertRaises(d16.WalSnapshotBusyError):
                d16.capture_wal_snapshot(
                    ws,
                    source.source_path,
                    "busy",
                    backup_timeout_seconds=0.15,
                    fault_hook=lock_staging,
                )
            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 2.5)
            self.assertGreaterEqual(elapsed, 0.1)
        finally:
            conn = holder["conn"]
            if conn is not None:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                conn.close()
        self.assertFalse(os.path.lexists(ws.work_root / "snapshot-busy.sqlite3"))
        self.assertFalse(os.path.lexists(staging))
        for suffix in cd.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(staging) + suffix))
        self.assertEqual(cd.sha256_file(existing.path), existing_sha)
        self.assertEqual(cd.sha256_file(source.source_path), source_main)
        self.assertEqual(cd.sha256_file(Path(str(source.source_path) + "-wal")), source_wal)

    def test_snapshot_report_validator_strict_rejections(self) -> None:
        ws = self.make_ws()
        source = self.make_source(ws)
        result = d16.capture_wal_snapshot(ws, source.source_path, "valid")
        valid = result.report
        d16.validate_snapshot_report(valid)

        for bad in (None, [], "x", 1):
            with self.assertRaises(d16.WalSnapshotValidationError):
                d16.validate_snapshot_report(bad)

        def reject(mutator, label: str) -> None:
            candidate = copy.deepcopy(valid)
            mutator(candidate)
            with self.subTest(label=label):
                with self.assertRaises(d16.WalSnapshotValidationError):
                    d16.validate_snapshot_report(candidate)

        reject(lambda r: r.__setitem__("health", "unhealthy"), "health")
        reject(lambda r: r.__setitem__("healthy", 1), "healthy int")
        reject(lambda r: r.__setitem__("generated_at", "20261216"), "timestamp digits")
        reject(lambda r: r.__setitem__("generated_at", "2026-13-01T00:00:00Z"), "timestamp calendar")
        reject(lambda r: r["redaction"].__setitem__("raw_content_exported", 0), "redaction 0")
        reject(lambda r: r["redaction"].__setitem__("absolute_paths_exported", 1), "redaction 1")
        reject(lambda r: r["redaction"].__setitem__("sql_or_exception_text_exported", True), "redaction true")
        reject(lambda r: r["source_protection"].__setitem__("source_main_unchanged", 1), "source bool")
        reject(lambda r: r["source_protection"].__setitem__("checkpoint_performed", True), "checkpoint true")
        reject(lambda r: r["source_protection"].__setitem__("source_wal_sha256_after", "0" * 64), "wal digest mismatch")
        reject(lambda r: r["source_protection"].__setitem__("journal_mode", "delete"), "source mode")
        reject(lambda r: r["snapshot"].__setitem__("size_bytes", True), "size bool")
        reject(lambda r: r["snapshot"].__setitem__("size_bytes", 1.0), "size float")
        reject(lambda r: r["snapshot"].__setitem__("journal_mode", "wal"), "snapshot mode")
        reject(lambda r: r["snapshot"].__setitem__("sidecars_absent", 0), "sidecar flag")
        reject(lambda r: r["snapshot"]["rows"].__setitem__("items", 1), "row count mismatch")
        reject(lambda r: r["snapshot"]["rows"].__setitem__("active_items", True), "row bool")
        reject(lambda r: r["snapshot"].__setitem__("version_sum", -1), "version negative")
        reject(lambda r: r["diagnosis"]["redaction"].__setitem__("raw_table_content_exported", 0), "nested diagnosis")
        reject(lambda r: r.__setitem__("generated_at", "2026-12-16T00:00:00Z/private"), "path slash")
        reject(lambda r: r["snapshot"].__setitem__("rows", []), "unhashable rows")
        reject(lambda r: r.pop("diagnosis"), "missing field")
        reject(lambda r: r["source_protection"].__setitem__("shm_policy", "manual"), "shm policy")

    def test_cli_drill_json_cleanup_sanitized_errors_and_parser(self) -> None:
        parser = d16.build_parser()
        self.assertEqual(parser.parse_args(["drill"]).command, "drill")
        self.assertTrue(parser.parse_args(["test", "--json"]).json)
        for bad in (
            ["drill", "/tmp/external"],
            ["drill", "--workspace", "/tmp/x"],
            ["test", "--root", "/tmp/x"],
            ["test", "--j"],
            ["drill", "--json"],
            ["unknown-command"],
            [],
        ):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(d16.CliUsageError):
                    parser.parse_args(bad)

        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        before = (
            {
                entry.name
                for entry in lc.RUNTIME_DIR.iterdir()
                if entry.name.startswith(lc.WORKSPACE_PREFIX)
            }
            if lc.RUNTIME_DIR.is_dir()
            else set()
        )
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error",
                str(HERE / "wal_snapshot_drill.py"),
                "drill",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            cwd=str(HERE),
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        drill = json.loads(proc.stdout)
        self.assertEqual(drill["format"], d16.REPORT_FORMAT)
        self.assertEqual(drill["status"], "ok")
        self.assertEqual(set(drill["scenarios"]), set(d16.SCENARIO_NAMES))
        self.assertTrue(all(s["passed"] is True for s in drill["scenarios"].values()))
        self.assertTrue(drill["cleanup"]["workspace_removed"])
        after = (
            {
                entry.name
                for entry in lc.RUNTIME_DIR.iterdir()
                if entry.name.startswith(lc.WORKSPACE_PREFIX)
            }
            if lc.RUNTIME_DIR.is_dir()
            else set()
        )
        self.assertEqual(after, before)

        sentinel = "SENSITIVE_FAKE_ARG"
        for argv in (
            ["drill", sentinel],
            ["unknown-" + sentinel],
            ["--bad-" + sentinel],
            ["test", "--j"],
            ["test", "--json", sentinel],
            ["drill", "--json"],
        ):
            with self.subTest(argv=argv):
                err_proc = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-W",
                        "error",
                        str(HERE / "wal_snapshot_drill.py"),
                        *argv,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    cwd=str(HERE),
                    env=env,
                    check=False,
                )
                self.assertEqual(err_proc.returncode, 2, err_proc.stderr)
                self.assertEqual(err_proc.stderr, "")
                self.assertNotIn(sentinel, err_proc.stdout)
                self.assertNotIn(sentinel, err_proc.stderr)
                self.assertNotIn("usage:", err_proc.stdout)
                failure = json.loads(err_proc.stdout)
                self.assertEqual(failure["format"], d16.REPORT_FORMAT)
                self.assertEqual(failure["status"], "failed")
                self.assertEqual(failure["error_type"], "CliUsageError")
                self.assertEqual(set(failure["scenarios"]), set(d16.SCENARIO_NAMES))
                self.assertTrue(
                    all(s["passed"] is False for s in failure["scenarios"].values())
                )
        self.assertEqual(
            {
                entry.name
                for entry in lc.RUNTIME_DIR.iterdir()
                if entry.name.startswith(lc.WORKSPACE_PREFIX)
            }
            if lc.RUNTIME_DIR.is_dir()
            else set(),
            before,
        )


if __name__ == "__main__":
    unittest.main()
