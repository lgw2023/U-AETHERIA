#!/usr/bin/env python3
"""D07 大规模合成基准、D08 多代备份轮转、D09 隔离索引维护测试。"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import migration_drill as md  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import maintenance_drill as rec  # noqa: E402


class MaintenanceDrillTests(unittest.TestCase):
    def make_ws(self) -> lc.Workspace:
        ws = lc.Workspace.create()
        self.addCleanup(self._cleanup_ws, ws)
        return ws

    @staticmethod
    def _cleanup_ws(ws: lc.Workspace) -> None:
        if os.path.lexists(ws.root):
            ws.cleanup()

    def test_d07_small_benchmark_metrics_and_fixed_workload(self) -> None:
        report = rec.run_benchmark(full_scale=False)
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["synthetic_only"])
        self.assertEqual(report["scale"]["total_rows"], 1800)
        self.assertEqual(report["scale"]["scope_count"], rec.SCOPE_COUNT)
        self.assertEqual(report["scale"]["owners"], 3)
        self.assertEqual(report["scale"]["characters"], 2)
        self.assertTrue(report["scale"]["same_ids_across_scopes"])
        self.assertFalse(report["scale"]["full_scale_min_100000_rows"])
        self.assertEqual(
            report["scale"]["active_rows"] + report["scale"]["deleted_rows"],
            report["scale"]["total_rows"],
        )
        self.assertEqual(
            report["scale"]["deletion_ledger_rows"], report["scale"]["deleted_rows"]
        )
        self.assertGreater(len(report["platform"]["python_version"]), 0)
        self.assertGreater(len(report["platform"]["sqlite_version"]), 0)
        latency = report["query_latency"]
        self.assertEqual(latency["unit"], "ms")
        self.assertEqual(latency["samples"], rec.SMALL_BENCHMARK_READS)
        self.assertEqual(latency["percentile_method"], "nearest_rank")
        self.assertIn("measurement_scope", latency)
        self.assertGreaterEqual(latency["p50_ms"], 0.0)
        self.assertLessEqual(latency["p50_ms"], latency["p95_ms"])
        self.assertLessEqual(latency["p95_ms"], latency["p99_ms"])
        write_latency = report["write_transaction_latency"]
        self.assertEqual(write_latency["unit"], "ms")
        self.assertEqual(
            write_latency["samples"], rec.SMALL_BENCHMARK_WRITES - 1
        )
        self.assertIn("measurement_scope", write_latency)
        self.assertLessEqual(write_latency["p50_ms"], write_latency["p95_ms"])
        self.assertLessEqual(write_latency["p95_ms"], write_latency["p99_ms"])
        workload = report["workload"]
        self.assertTrue(workload["fixed"])
        self.assertTrue(workload["no_artificial_sleep"])
        self.assertTrue(workload["query_results_verified_against_baseline"])
        self.assertEqual(workload["read_queries"], rec.SMALL_BENCHMARK_READS)
        self.assertEqual(
            workload["fixed_read_queries"], rec.SMALL_BENCHMARK_READS - 2
        )
        self.assertEqual(sum(workload["query_types"].values()), rec.SMALL_BENCHMARK_READS)
        self.assertEqual(workload["final_written_rows_verified"], rec.SMALL_BENCHMARK_WRITES)
        handshake = workload["handshake_invariants"]
        self.assertTrue(handshake["precommit_old_value_verified"])
        self.assertTrue(handshake["postcommit_new_value_verified"])
        self.assertTrue(handshake["precommit_read_done_before_commit"])
        self.assertTrue(handshake["first_commit_inside_reader_window"])
        self.assertTrue(handshake["postcommit_read_done_after_commit"])
        self.assertEqual(handshake["precommit_old_version"], 1)
        self.assertEqual(handshake["postcommit_new_version"], 2)
        timeline = workload["handshake_timeline_ns_relative_to_origin"]
        self.assertLessEqual(
            timeline["writer_first_update_end"],
            timeline["reader_precommit_read_start"],
        )
        self.assertLessEqual(
            timeline["reader_precommit_read_end"],
            timeline["writer_commit_start"],
        )
        self.assertLessEqual(
            timeline["writer_commit_start"],
            timeline["writer_first_commit_end"],
        )
        self.assertLessEqual(
            timeline["reader_start"], timeline["writer_commit_start"]
        )
        self.assertLessEqual(
            timeline["writer_first_commit_end"],
            timeline["reader_postcommit_read_start"],
        )
        self.assertLessEqual(
            timeline["reader_postcommit_read_end"],
            timeline["reader_last_read_end"],
        )
        self.assertLessEqual(
            timeline["writer_first_commit_end"], timeline["reader_last_read_end"]
        )
        self.assertLessEqual(
            timeline["reader_postcommit_read_end"], timeline["reader_last_read_end"]
        )
        sync = report["synchronization"]
        self.assertEqual(
            sync["method"], "barrier_and_event_handshake_with_timeouts_no_sleep"
        )
        self.assertIn("coordination_wait_definition", sync)
        self.assertGreaterEqual(sync["reader_sync_wait_ms"], 0.0)
        self.assertGreaterEqual(sync["writer_sync_wait_ms"], 0.0)
        self.assertGreater(sync["reader_active_window_ms"], 0.0)
        self.assertGreater(sync["writer_active_window_ms"], 0.0)
        self.assertIn("open_to_commit_ms_includes_coordination", sync["handshake_writer_transaction"])
        self.assertTrue(
            sync["handshake_writer_transaction"][
                "excluded_from_write_transaction_latency"
            ]
        )
        throughput = report["throughput"]
        self.assertEqual(throughput["read_samples"], rec.SMALL_BENCHMARK_READS)
        self.assertEqual(throughput["write_updates"], rec.SMALL_BENCHMARK_WRITES)
        self.assertGreater(throughput["read_throughput_qps"], 0.0)
        self.assertGreater(throughput["write_throughput_updates_per_sec"], 0.0)
        self.assertAlmostEqual(
            throughput["read_throughput_qps"],
            rec.SMALL_BENCHMARK_READS / (throughput["reader_active_ms"] / 1000.0),
            delta=1.0,
        )
        self.assertAlmostEqual(
            throughput["write_throughput_updates_per_sec"],
            rec.SMALL_BENCHMARK_WRITES / (throughput["writer_active_ms"] / 1000.0),
            delta=1.0,
        )
        wal = report["wal"]
        self.assertEqual(wal["journal_mode"], "WAL")
        self.assertEqual(wal["unit"], "bytes")
        self.assertLessEqual(wal["bytes_before_workload"], wal["bytes_after_workload"])
        self.assertGreater(wal["bytes_after_workload"], 0)
        self.assertEqual(wal["bytes_after_checkpoint"], 0)
        self.assertEqual(wal["checkpoint_mode"], "TRUNCATE")
        backup = report["backup_restore"]
        self.assertGreater(backup["backup_size_bytes"], 0)
        self.assertEqual(backup["restore_size_bytes"], backup["backup_size_bytes"])
        self.assertTrue(backup["content_digest_match"])
        self.assertEqual(backup["source_content_digest"], backup["backup_content_digest"])
        self.assertEqual(backup["source_content_digest"], backup["restored_content_digest"])
        self.assertTrue(backup["source_unchanged_content_digest"])
        self.assertEqual(backup["backup_integrity_check"], "ok")
        self.assertGreaterEqual(backup["backup_ms"], 0.0)
        self.assertGreaterEqual(backup["restore_ms"], 0.0)
        rss = report["process_peak_rss"]
        self.assertIn(rss["raw_unit"], ("bytes", "kib", "platform_units"))
        if rss["platform"] == "Darwin":
            self.assertEqual(rss["bytes"], rss["raw_value"])
        elif rss["platform"] == "Linux":
            self.assertEqual(rss["bytes"], rss["raw_value"] * 1024)
        self.assertGreaterEqual(rec.FULL_BENCHMARK_ROW_COUNT, 100000)
        self.assertGreaterEqual(rec.FULL_BENCHMARK_READS, 1000)
        self.assertGreaterEqual(rec.FULL_BENCHMARK_WRITES, 200)
        self.assertEqual(
            rec.FULL_BENCHMARK_ROW_COUNT,
            rec.FULL_BENCHMARK_ROWS_PER_SCOPE * rec.SCOPE_COUNT,
        )
        import inspect
        self.assertNotIn("time.sleep", inspect.getsource(rec._run_benchmark_workspace))
        self.assertGreaterEqual(report["preflight_space"]["available_bytes"], report["preflight_space"]["required_bytes"])
        dumped = json.dumps(report, ensure_ascii=False)
        self.assertNotIn(rec._payload(rec.SCOPES[0], 1), dumped)
        self.assertNotIn("activeitem", dumped)

    def test_d07_space_preflight_rejects_insufficient(self) -> None:
        with self.assertRaises(rec.StorageSpaceError):
            rec.run_benchmark(full_scale=False, free_bytes_hook=lambda: 0)
        ws = self.make_ws()
        with self.assertRaises(rec.StorageSpaceError):
            rec._check_space(ws, 1024, free_bytes_hook=lambda: 1023)
        self.assertEqual(rec._check_space(ws, 1024, free_bytes_hook=lambda: 1024)["required_bytes"], 1024)

    def test_d07_thread_error_wakes_counterpart_quickly_and_cleans(self) -> None:
        for mode, marker in (
            ("writer_fail_after_barrier", "simulated_writer_failure"),
            ("reader_fail_after_barrier", "simulated_reader_failure"),
        ):
            started = time.monotonic()
            with self.subTest(mode=mode):
                with self.assertRaises(rec.BenchmarkError) as ctx:
                    rec.run_benchmark(full_scale=False, _fault_mode=mode)
                elapsed = time.monotonic() - started
                self.assertLess(elapsed, 2.5)
                self.assertIn(marker, str(ctx.exception))
                self.assertIn("aborted", str(ctx.exception))
            runtime = lc.RUNTIME_DIR
            if runtime.exists():
                self.assertEqual(
                    [p.name for p in runtime.iterdir() if p.name.startswith("life-")],
                    [],
                )

    def test_d08_generations_preview_budget_and_rotation_interruption(self) -> None:
        ws = self.make_ws()
        generations = rec.initialize_d08_generations(ws)
        self.assertEqual([row["seq"] for row in generations["backups"]], [1, 2, 3, 4])
        self.assertEqual(
            generations["backups"][0]["active_rows"], 72
        )
        self.assertEqual(generations["backups"][2]["deleted_rows"], 2)
        self.assertEqual(generations["backups"][3]["active_rows"], 124)
        digests = {row["content_digest"] for row in generations["backups"]}
        self.assertEqual(len(digests), 4)
        rec.advance_d08_generation5(ws)
        b5 = rec.create_backup(ws, 5, probe_restore=True)
        self.assertTrue(b5["restore_probe_ok"])
        self.assertEqual(b5["active_rows"], 140)
        self.assertEqual(b5["deleted_rows"], 4)
        self.assertEqual(b5["deletion_rows"], 4)
        self.assertEqual(len({row["content_digest"] for row in rec._evaluate_backups(ws)[1]}), 5)
        source_sha = md._sha256_file(ws.source_path)
        other_ws = self.make_ws()
        rec.initialize_d08_generations(other_ws)
        other_tree = md._tree_snapshot(other_ws.export_root)
        unknown = ws.export_root / "unknown.dat"
        unknown.write_bytes(b"unknown")
        marker = ws.export_root / (rec.STAGING_PREFIX + "active-marker.partial")
        marker.write_bytes(b"staging")
        preview = rec.preview_rotation(ws, max_keep=2, max_bytes=10**9)
        low_preview = rec.preview_rotation(
            ws, max_keep=2, max_bytes=preview["required_bytes"] - 1
        )
        self.assertTrue(low_preview["safety_ok"])
        self.assertFalse(low_preview["within_budget"])
        self.assertFalse(low_preview["safe_to_rotate"])
        self.assertEqual(low_preview["blocking_reasons"], ["budget_insufficient"])
        self.assertEqual(preview["kept_generations"], [5, 4])
        self.assertEqual(preview["delete_generations"], [1, 2, 3])
        self.assertEqual(preview["newest_usable_seq"], 5)
        self.assertEqual(preview["fallback_usable_seq"], 4)
        self.assertTrue(preview["kept_includes_newest_and_fallback"])
        self.assertEqual(preview["unknown_entry_count"], 1)
        self.assertEqual(preview["staging_entry_count"], 1)
        self.assertEqual(preview["unsafe_entry_count"], 0)
        self.assertTrue(preview["within_budget"])
        self.assertEqual(
            preview["required_bytes"],
            sum(
                rec._pair_bytes(ws, seq)
                for seq in (4, 5)
            ),
        )
        with self.assertRaises(rec.RetentionBudgetError):
            rec.rotate_backups(
                ws, max_keep=2, max_bytes=preview["required_bytes"] - 1
            )
        for seq in (1, 2, 3, 4, 5):
            self.assertTrue(rec.backup_db_path(ws, seq).is_file())
        self.assertTrue(unknown.is_file() and marker.is_file())
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)

        interruptions = {"count": 0}
        def interrupt(seq: int, deleted_count: int) -> None:
            interruptions["count"] += 1
            raise rec.RetentionInterrupted("simulated rotation interruption")

        with self.assertRaises(rec.RetentionInterrupted):
            rec.rotate_backups(
                ws,
                max_keep=2,
                max_bytes=preview["required_bytes"],
                delete_hook=interrupt,
            )
        self.assertEqual(interruptions["count"], 1)
        self.assertFalse(rec.backup_db_path(ws, 1).exists())
        self.assertFalse(rec.backup_meta_path(ws, 1).exists())
        for seq in (2, 3, 4, 5):
            self.assertTrue(rec.backup_db_path(ws, seq).is_file())
        self.assertTrue(rec.verify_backup(ws, 4, probe_restore=True)["restore_probe_ok"])
        self.assertTrue(rec.verify_backup(ws, 5, probe_restore=True)["restore_probe_ok"])
        self.assertTrue(unknown.is_file() and marker.is_file())
        rotated = rec.rotate_backups(
            ws, max_keep=2, max_bytes=preview["required_bytes"]
        )
        self.assertEqual(rotated["deleted_generations"], [2, 3])
        self.assertEqual(rotated["kept_generations"], [5, 4])
        self.assertEqual(rotated["kept_generations"], [5, 4])
        self.assertFalse(rotated["idempotent_no_deletion"])
        self.assertTrue(unknown.is_file() and marker.is_file())
        again = rec.rotate_backups(
            ws, max_keep=2, max_bytes=preview["required_bytes"]
        )
        self.assertEqual(again["deleted_generations"], [])
        self.assertTrue(again["idempotent_no_deletion"])
        self.assertEqual(md._tree_snapshot(other_ws.export_root), other_tree)
        self.assertTrue(rec.verify_backup(ws, 5, probe_restore=True)["restore_probe_ok"])
        self.assertTrue(rec.verify_backup(ws, 4, probe_restore=True)["restore_probe_ok"])
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)

    def test_d08_alias_tamper_space_and_backup_failure_safety(self) -> None:
        ws = self.make_ws()
        rec.initialize_d08_generations(ws)
        alias = ws.export_root / "alias-gen1.sqlite3"
        os.link(rec.backup_db_path(ws, 1), alias)
        unknown = ws.export_root / "unknown.dat"
        unknown.write_bytes(b"keep")
        marker = ws.export_root / (rec.STAGING_PREFIX + "active.partial")
        marker.write_bytes(b"keep-staging")
        preview = rec.preview_rotation(ws, max_keep=2, max_bytes=10**9)
        self.assertFalse(preview["safe_to_rotate"])
        self.assertGreaterEqual(preview["unsafe_entry_count"], 1)
        with self.assertRaises(rec.RetentionError):
            rec.rotate_backups(ws, max_keep=2, max_bytes=preview["required_bytes"])
        for seq in (1, 2, 3, 4):
            self.assertTrue(rec.backup_db_path(ws, seq).is_file())
        self.assertTrue(alias.is_file() and unknown.is_file() and marker.is_file())
        self.assertEqual(os.lstat(rec.backup_db_path(ws, 1)).st_nlink, 2)

        # tamper backup metadata/file -> verification rejects; generation-specific restore refuses
        meta_path = rec.backup_meta_path(ws, 2)
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["sha256"] = "0" * 64
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        with self.assertRaises(rec.BackupVerificationError):
            rec.verify_backup(ws, 2, probe_restore=True)
        with self.assertRaises(rec.BackupVerificationError):
            rec.restore_backup(ws, "bad-gen", generation=2)
        self.assertFalse(os.path.lexists(ws.import_root / "bad-gen.sqlite3"))

        # space insufficient and backup failure never publish or rotate
        source_sha = md._sha256_file(ws.source_path)
        with self.assertRaises(rec.StorageSpaceError):
            rec.create_backup(ws, 5, free_bytes_hook=lambda: 0)
        self.assertFalse(rec.backup_db_path(ws, 5).exists())
        with self.assertRaises(rec.StorageSpaceError):
            rec.rotate_backups(ws, max_keep=2, max_bytes=10**9, free_bytes_hook=lambda: 0)
        for bad_stage in ("after_copy", "after_verify"):
            def fail_hook(stage: str, path: Path, _target: str = bad_stage) -> None:
                if stage == _target:
                    raise rec.BackupError("simulated backup failure")
            with self.assertRaises(rec.BackupError):
                rec.create_backup(ws, 5, fault_hook=fail_hook)
            self.assertFalse(rec.backup_db_path(ws, 5).exists())
            self.assertFalse(rec.backup_meta_path(ws, 5).exists())
            self.assertEqual(
                [
                    entry.name
                    for entry in ws.export_root.iterdir()
                    if entry.name.startswith(rec.STAGING_PREFIX)
                ],
                [marker.name],
            )
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)
        rec.advance_d08_generation5(ws)
        retry = rec.create_backup(ws, 5, probe_restore=True)
        self.assertTrue(retry["restore_probe_ok"])

        # tamper newest usable -> rotation refuses before deleting
        alias.unlink()
        tampered = rec.backup_db_path(ws, 5)
        raw = bytearray(tampered.read_bytes())
        raw[len(raw) // 2] ^= 0xFF
        tampered.write_bytes(bytes(raw))
        for seq in (1, 2, 3, 4):
            self.assertTrue(rec.backup_db_path(ws, seq).is_file())
        with self.assertRaises(rec.BackupVerificationError):
            rec.rotate_backups(ws, max_keep=2, max_bytes=10**9)
        for seq in (1, 2, 3, 4):
            self.assertTrue(rec.backup_db_path(ws, seq).is_file())

    def test_d08_corrupt_latest_fallback_restore_blocks_resurrection_and_overwrite(self) -> None:
        ws = self.make_ws()
        rec.initialize_d08_generations(ws)
        rec.advance_d08_generation5(ws)
        rec.create_backup(ws, 5, probe_restore=True)
        preview = rec.preview_rotation(ws, max_keep=2, max_bytes=10**9)
        rec.rotate_backups(ws, max_keep=2, max_bytes=preview["required_bytes"])
        source_sha = md._sha256_file(ws.source_path)
        gen4_sha = md._sha256_file(rec.backup_db_path(ws, 4))
        gen5_path = rec.backup_db_path(ws, 5)
        raw = bytearray(gen5_path.read_bytes())
        raw[len(raw) // 2] ^= 0xFF
        gen5_path.write_bytes(bytes(raw))
        corrupt_sha = md._sha256_file(gen5_path)
        with self.assertRaises(rec.BackupVerificationError):
            rec.verify_backup(ws, 5, probe_restore=True)

        restore = rec.restore_backup(ws, "fallback")
        self.assertEqual(restore["selected_generation"], 4)
        self.assertTrue(restore["selected_fallback"])
        self.assertEqual(restore["skipped_corrupt_generations"], [5])
        self.assertEqual(restore["restored_counts"]["active_rows"], 122)
        self.assertEqual(restore["restored_counts"]["deleted_rows"], 4)
        self.assertEqual(restore["restored_counts"]["deletion_rows"], 4)
        self.assertEqual(restore["applied_current_deletions"], 2)
        self.assertEqual(restore["already_present_deletions"], 2)
        self.assertTrue(restore["deleted_content_absent"])
        self.assertTrue(restore["current_deletion_ledger_applied"])
        self.assertTrue(restore["source_unchanged"])
        self.assertTrue(restore["selected_backup_unchanged"])
        self.assertEqual(restore["restored_content_digest"], restore["expected_content_digest"])
        self.assertEqual(restore["integrity_check"], "ok")
        self.assertEqual(restore["foreign_key_check"], "ok")
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(md._sha256_file(rec.backup_db_path(ws, 4)), gen4_sha)
        self.assertEqual(md._sha256_file(gen5_path), corrupt_sha)
        target = ws.import_root / "fallback.sqlite3"
        self.assertTrue(target.is_file())
        rec._validate_restored_db(ws, target, 4, rec._read_current_deletions(ws))
        conn = md._connect_ro(target)
        try:
            self.assertEqual(
                conn.execute(
                    "SELECT value FROM maint_meta WHERE key='backup_seq'"
                ).fetchone()[0],
                "4",
            )
            current = rec._read_current_deletions(ws)
            for key in current:
                row = conn.execute(
                    "SELECT state,payload,search_text FROM items WHERE owner_id=? "
                    "AND character_id=? AND item_id=?",
                    key,
                ).fetchone()
                self.assertEqual(row, ("deleted", None, None))
            # gen5 appends are absent in the selected gen4 snapshot
            self.assertIsNone(
                conn.execute(
                    "SELECT 1 FROM items WHERE owner_id=? AND character_id=? AND item_id=24",
                    rec.SCOPES[0],
                ).fetchone()
            )
            self.assertIsNotNone(
                conn.execute(
                    "SELECT 1 FROM items WHERE owner_id=? AND character_id=? AND item_id=21",
                    rec.SCOPES[0],
                ).fetchone()
            )
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            conn.close()
        dumped = json.dumps(restore, ensure_ascii=False)
        self.assertNotIn(rec._payload(rec.SCOPES[0], 5), dumped)
        self.assertNotIn("activeitem", dumped)

        occupied = ws.import_root / "occupied.sqlite3"
        occupied.write_bytes(b"KEEP")
        with self.assertRaises(rec.SafetyBoundaryError):
            rec.restore_backup(ws, "occupied")
        self.assertEqual(occupied.read_bytes(), b"KEEP")
        sidecar = ws.import_root / "sidecar.sqlite3-wal"
        sidecar.write_bytes(b"STALE")
        with self.assertRaises(rec.SafetyBoundaryError):
            rec.restore_backup(ws, "sidecar")
        self.assertFalse(os.path.lexists(ws.import_root / "sidecar.sqlite3"))
        self.assertEqual(sidecar.read_bytes(), b"STALE")
        with self.assertRaises(rec.BackupError):
            rec.restore_backup(ws, "bad-seq", generation=99)
        second = rec.restore_backup(ws, "fallback-second")
        self.assertEqual(second["selected_generation"], 4)
        self.assertEqual(second["restored_content_digest"], restore["restored_content_digest"])
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)

    def test_d08_interrupted_unlink_residue_intent_cleanup_and_budget(self) -> None:
        ws = self.make_ws()
        rec.initialize_d08_generations(ws)
        source_sha = md._sha256_file(ws.source_path)
        initial = rec.preview_rotation(ws, max_keep=2, max_bytes=10**9)
        self.assertTrue(initial["safe_to_rotate"])
        self.assertEqual(initial["kept_generations"], [4, 3])
        self.assertEqual(initial["delete_generations"], [1, 2])
        intent_path = rec._rotation_intent_path(ws)
        self.assertFalse(intent_path.exists())
        observed: list[tuple[int, str]] = []

        def interrupt_between_unlinks(seq: int, filename: str) -> None:
            observed.append((seq, filename))
            if seq == 1 and filename.endswith(".sqlite3"):
                raise rec.RetentionInterrupted("simulated exit between pair unlinks")

        with self.assertRaises(rec.RetentionInterrupted):
            rec.rotate_backups(
                ws,
                max_keep=2,
                max_bytes=initial["required_bytes"],
                unlink_hook=interrupt_between_unlinks,
            )
        self.assertEqual(observed, [(1, "backup-g001.sqlite3")])
        self.assertFalse(rec.backup_db_path(ws, 1).exists())
        self.assertTrue(rec.backup_meta_path(ws, 1).exists())
        self.assertTrue(intent_path.is_file())
        for seq in (2, 3, 4):
            self.assertTrue(rec.verify_backup(ws, seq, probe_restore=True)["restore_probe_ok"])
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)

        scan = rec._scan_exports(ws)
        self.assertNotIn(1, scan["recognized"])
        self.assertEqual(
            [(item["seq"], item["files"]) for item in scan["incomplete"]],
            [(1, ["backup-g001.json"])],
        )
        meta_bytes = rec.backup_meta_path(ws, 1).stat().st_size
        kept_bytes = rec._pair_bytes(ws, 3) + rec._pair_bytes(ws, 4)
        pair2_bytes = rec._pair_bytes(ws, 2)
        preview = rec.preview_rotation(ws, max_keep=2, max_bytes=10**9)
        self.assertEqual(preview["kept_generations"], [4, 3])
        self.assertEqual(preview["delete_generations"], [2])
        self.assertEqual(len(preview["incomplete_generations"]), 1)
        incomplete = preview["incomplete_generations"][0]
        self.assertEqual(incomplete["seq"], 1)
        self.assertEqual(incomplete["files"], ["backup-g001.json"])
        self.assertEqual(incomplete["bytes"], meta_bytes)
        self.assertTrue(incomplete["approved_for_cleanup"])
        self.assertEqual(preview["incomplete_bytes"], meta_bytes)
        self.assertEqual(preview["approved_cleanup_residue_bytes"], meta_bytes)
        self.assertEqual(preview["preserved_incomplete_bytes"], 0)
        self.assertEqual(preview["required_bytes"], kept_bytes)
        self.assertEqual(preview["delete_bytes"], pair2_bytes + meta_bytes)
        self.assertEqual(
            preview["current_recognized_bytes"],
            pair2_bytes + meta_bytes + kept_bytes,
        )
        self.assertEqual(
            preview["budget_range_bytes"],
            {
                "required_retained": kept_bytes,
                "current_canonical": pair2_bytes + meta_bytes + kept_bytes,
                "planned_delete": pair2_bytes + meta_bytes,
                "approved_cleanup_residue": meta_bytes,
            },
        )
        self.assertTrue(preview["safety_ok"])
        self.assertTrue(preview["within_budget"])
        self.assertTrue(preview["safe_to_rotate"])
        self.assertEqual(preview["blocking_reasons"], [])
        self.assertEqual(preview["rotation_intent"]["approved_cleanup_seqs"], [1])

        low = rec.preview_rotation(
            ws, max_keep=2, max_bytes=preview["required_bytes"] - 1
        )
        self.assertTrue(low["safety_ok"])
        self.assertFalse(low["within_budget"])
        self.assertFalse(low["safe_to_rotate"])
        self.assertEqual(low["blocking_reasons"], ["budget_insufficient"])

        retry = rec.rotate_backups(
            ws, max_keep=2, max_bytes=preview["required_bytes"]
        )
        self.assertEqual(retry["cleaned_incomplete_generations"], [1])
        self.assertEqual(retry["cleaned_incomplete_bytes"], meta_bytes)
        self.assertEqual(retry["deleted_generations"], [2])
        self.assertEqual(retry["kept_generations"], [4, 3])
        self.assertFalse(retry["idempotent_no_deletion"])
        self.assertFalse(intent_path.exists())
        for seq in (1, 2):
            self.assertFalse(rec.backup_db_path(ws, seq).exists())
            self.assertFalse(rec.backup_meta_path(ws, seq).exists())
        self.assertTrue(rec.verify_backup(ws, 3, probe_restore=True)["restore_probe_ok"])
        self.assertTrue(rec.verify_backup(ws, 4, probe_restore=True)["restore_probe_ok"])
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)
        again = rec.rotate_backups(
            ws, max_keep=2, max_bytes=preview["required_bytes"]
        )
        self.assertEqual(again["deleted_generations"], [])
        self.assertEqual(again["cleaned_incomplete_generations"], [])
        self.assertTrue(again["idempotent_no_deletion"])

    def test_d08_unapproved_incomplete_highest_budget_names_and_strict_metadata(self) -> None:
        ws = self.make_ws()
        rec.initialize_d08_generations(ws)
        source_sha = md._sha256_file(ws.source_path)
        rec.backup_meta_path(ws, 2).unlink()
        noncanonical = {
            "backup-g000.sqlite3": b"invalid-seq-zero",
            "backup-g2.sqlite3": b"non-three-digit",
            "backup-g002.sqlite3.bak": b"backup-suffix",
            "backup-g001.json.tmp": b"temp-alias",
        }
        for name, content in noncanonical.items():
            (ws.export_root / name).write_bytes(content)
        scan = rec._scan_exports(ws)
        self.assertEqual(sorted(scan["recognized"]), [1, 3, 4])
        self.assertEqual(
            [(item["seq"], item["files"]) for item in scan["incomplete"]],
            [(2, ["backup-g002.sqlite3"])],
        )
        for name in noncanonical:
            self.assertIn(name, scan["unknown"])
        orphan_bytes = rec.backup_db_path(ws, 2).stat().st_size
        kept_bytes = rec._pair_bytes(ws, 3) + rec._pair_bytes(ws, 4)
        preview = rec.preview_rotation(ws, max_keep=2, max_bytes=10**9)
        self.assertEqual(preview["kept_generations"], [4, 3])
        self.assertEqual(preview["preserved_incomplete_bytes"], orphan_bytes)
        self.assertTrue(preview["incomplete_generations"][0]["approved_for_cleanup"] is False)
        self.assertEqual(preview["required_bytes"], kept_bytes + orphan_bytes)
        self.assertEqual(preview["unknown_entry_count"], len(noncanonical))
        self.assertFalse(preview["safety_ok"])
        self.assertFalse(preview["safe_to_rotate"])
        self.assertIn("unapproved_incomplete_generation", preview["blocking_reasons"])
        with self.assertRaises(rec.RetentionError):
            rec.rotate_backups(ws, max_keep=2, max_bytes=10**9)
        self.assertTrue(rec.backup_db_path(ws, 2).is_file())
        for name, content in noncanonical.items():
            self.assertEqual((ws.export_root / name).read_bytes(), content)
        for seq in (1, 3, 4):
            self.assertTrue(rec.backup_db_path(ws, seq).is_file())
            self.assertTrue(rec.backup_meta_path(ws, seq).is_file())
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)

        # Highest generation incomplete -> never report safe_to_rotate=true.
        ws2 = self.make_ws()
        rec.initialize_d08_generations(ws2)
        rec.backup_meta_path(ws2, 4).unlink()
        preview2 = rec.preview_rotation(ws2, max_keep=2, max_bytes=10**9)
        self.assertFalse(preview2["safety_ok"])
        self.assertFalse(preview2["safe_to_rotate"])
        self.assertIn(
            "latest_generation_incomplete_or_corrupt", preview2["blocking_reasons"]
        )
        self.assertEqual(preview2["preserved_incomplete_bytes"], rec.backup_db_path(ws2, 4).stat().st_size)
        with self.assertRaises(rec.BackupError):
            rec.rotate_backups(ws2, max_keep=2, max_bytes=10**9)
        self.assertTrue(rec.backup_db_path(ws2, 4).is_file())
        for seq in (1, 2, 3):
            self.assertTrue(rec.backup_db_path(ws2, seq).is_file())
            self.assertTrue(rec.backup_meta_path(ws2, seq).is_file())

        # Unprovable intent residue (hash mismatch) refuses cleanup/rotation.
        ws3 = self.make_ws()
        rec.initialize_d08_generations(ws3)
        rec._write_rotation_intent(ws3, 2)
        rec.backup_meta_path(ws3, 2).unlink()
        raw = bytearray(rec.backup_db_path(ws3, 2).read_bytes())
        raw[len(raw) // 2] ^= 0xFF
        rec.backup_db_path(ws3, 2).write_bytes(bytes(raw))
        preview3 = rec.preview_rotation(ws3, max_keep=2, max_bytes=10**9)
        self.assertFalse(preview3["rotation_intent"]["valid"])
        self.assertFalse(preview3["safety_ok"])
        self.assertFalse(preview3["safe_to_rotate"])
        self.assertIn("invalid_rotation_intent", preview3["blocking_reasons"])
        with self.assertRaises(rec.RetentionError):
            rec.rotate_backups(ws3, max_keep=2, max_bytes=10**9)
        self.assertTrue(rec.backup_db_path(ws3, 2).is_file())
        self.assertTrue(rec._rotation_intent_path(ws3).is_file())
        for seq in (1, 3, 4):
            self.assertTrue(rec.backup_db_path(ws3, seq).is_file())

        # Strict integer type validation for metadata fields.
        ws4 = self.make_ws()
        rec.initialize_d08_generations(ws4)
        meta_path = rec.backup_meta_path(ws4, 4)
        original = meta_path.read_text(encoding="utf-8")
        for field, value in (
            ("format_version", True),
            ("format_version", 1.0),
            ("sqlite_user_version", True),
            ("sqlite_user_version", 1.0),
        ):
            with self.subTest(field=field, value=value):
                meta = json.loads(original)
                meta[field] = value
                meta_path.write_text(json.dumps(meta), encoding="utf-8")
                with self.assertRaises(rec.BackupVerificationError):
                    rec.verify_backup(ws4, 4, probe_restore=True)
                with self.assertRaises(rec.BackupVerificationError):
                    rec.restore_backup(ws4, "strict-bad", generation=4)
                self.assertFalse(os.path.lexists(ws4.import_root / "strict-bad.sqlite3"))
                corrupt_preview = rec.preview_rotation(
                    ws4, max_keep=2, max_bytes=10**9
                )
                self.assertEqual(corrupt_preview["preserved_corrupt_generations"], [4])
                self.assertFalse(corrupt_preview["safe_to_rotate"])
                self.assertIn(
                    "latest_generation_incomplete_or_corrupt",
                    corrupt_preview["blocking_reasons"],
                )
                with self.assertRaises(rec.BackupVerificationError):
                    rec.rotate_backups(ws4, max_keep=2, max_bytes=10**9)
                self.assertTrue(rec.backup_db_path(ws4, 1).is_file())
                self.assertTrue(rec.backup_db_path(ws4, 4).is_file())
        meta_path.write_text(original, encoding="utf-8")
        self.assertTrue(rec.verify_backup(ws4, 4, probe_restore=True)["restore_probe_ok"])

    def test_d09_index_maintenance_plans_latency_fts_and_verification(self) -> None:
        ws = self.make_ws()
        setup = rec.setup_d09_workspace(ws)
        source_sha = md._sha256_file(ws.source_path)
        source_conn = md._connect_ro(ws.source_path)
        try:
            source_unrelated_sql = rec._index_sql(source_conn, rec.D09_UNRELATED_INDEX)
            source_required_status = rec._index_status(
                source_conn, rec.D09_REQUIRED_INDEX, rec.REQUIRED_INDEX_COLUMNS
            )
            source_fts_status = rec._fts_health(source_conn)["status"]
        finally:
            source_conn.close()
        self.assertEqual(source_required_status["status"], "present")
        if setup["fts5_available"]:
            self.assertEqual(source_fts_status, "healthy")
        result = rec.maintain_indices(
            ws,
            "maintained",
            simulate_missing_composite=True,
            simulate_fts="stale",
            query_samples=10,
        )
        self.assertTrue(result["source_unchanged"])
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(result["scale"]["total_rows"], 1680)
        self.assertEqual(result["scale"]["rows_per_scope"], 280)
        self.assertIn("120000", result["scale"]["scale_note"])
        self.assertNotEqual(result["scale"]["total_rows"], rec.FULL_BENCHMARK_ROW_COUNT)
        self.assertEqual(result["detection_before"]["required_btree"]["status"], "missing")
        self.assertEqual(result["detection_before"]["unrelated_btree"]["status"], "present")
        self.assertEqual(result["detection_after"]["required_btree"]["status"], "present")
        self.assertEqual(result["detection_after"]["unrelated_btree"]["status"], "present")
        self.assertTrue(result["required_btree_rebuilt"])
        self.assertTrue(result["unrelated_index_preserved"])
        self.assertEqual(result["unrelated_index"]["name"], rec.D09_UNRELATED_INDEX)
        self.assertEqual(result["unrelated_index"]["actual_columns"], list(rec.UNRELATED_INDEX_COLUMNS))
        self.assertFalse(result["query_plan_used_required_index_before"])
        self.assertTrue(result["query_plan_uses_required_index_after"])
        self.assertTrue(
            any(
                rec.D09_REQUIRED_INDEX in line
                for line in result["explain_query_plan_after"]
            )
        )
        self.assertFalse(
            any(
                rec.D09_REQUIRED_INDEX in line
                for line in result["explain_query_plan_before"]
            )
        )
        self.assertTrue(result["query_results_identical"])
        self.assertTrue(result["deleted_filter_verified"])
        self.assertEqual(result["query_deleted_rows_returned"], 0)
        self.assertEqual(len(result["query_result_digest"]), 64)
        self.assertTrue(result["analyze_executed"])
        self.assertGreater(result["analyze_stat_rows"], 0)
        self.assertTrue(result["logical_data_unchanged"])
        self.assertEqual(
            result["logical_data_digest_before"], result["logical_data_digest_after"]
        )
        self.assertEqual(result["counts"]["total_rows"], 1680)
        for phase in ("query_latency_before", "query_latency_after"):
            latency = result[phase]
            self.assertEqual(latency["unit"], "ms")
            self.assertEqual(latency["samples"], 10)
            self.assertEqual(latency["percentile_method"], "nearest_rank")
            self.assertGreaterEqual(latency["p50_ms"], 0.0)
            self.assertLessEqual(latency["p50_ms"], latency["p95_ms"])
        target = ws.import_root / "maintained.sqlite3"
        self.assertTrue(target.is_file())
        post = rec._validate_maintained_database(
            ws,
            target,
            expected_content_digest=result["source_content_digest"],
            expected_counts=result["counts"],
            query_params=(
                rec.D09_QUERY_SCOPE[0],
                rec.D09_QUERY_SCOPE[1],
                rec.D09_QUERY_START,
                rec.D09_QUERY_END,
                rec.INDEX_QUERY_LIMIT,
            ),
            expected_query_digest=result["query_result_digest"],
        )
        target_conn = md._connect_ro(target)
        try:
            self.assertEqual(
                rec._index_sql(target_conn, rec.D09_UNRELATED_INDEX),
                source_unrelated_sql,
            )
            self.assertEqual(
                rec._index_columns(target_conn, rec.D09_REQUIRED_INDEX),
                rec.REQUIRED_INDEX_COLUMNS,
            )
            self.assertGreater(
                target_conn.execute("SELECT COUNT(*) FROM sqlite_stat1").fetchone()[0],
                0,
            )
        finally:
            target_conn.close()
        if setup["fts5_available"]:
            self.assertEqual(result["fts_status_before"], "stale")
            self.assertEqual(result["detection_after"]["fts5"]["status"], "healthy")
            self.assertTrue(result["fts_rebuilt"])
            self.assertEqual(result["fts_deleted_token_recall_before"], 1)
            self.assertEqual(result["fts_deleted_token_recall_after"], 0)
            self.assertTrue(result["fts_deleted_recall_verified"])
            self.assertTrue(result["fts_active_scope_token_counts_verified"])
            conn = md._connect_ro(target)
            try:
                self.assertEqual(
                    conn.execute(
                        f"SELECT COUNT(*) FROM {rec.D09_FTS_TABLE} "
                        f"WHERE {rec.D09_FTS_TABLE} MATCH ?",
                        (rec.D09_DELETED_TOKEN,),
                    ).fetchone()[0],
                    0,
                )
            finally:
                conn.close()
            missing = rec.maintain_indices(
                ws,
                "fts-missing",
                simulate_missing_composite=False,
                simulate_fts="missing",
                query_samples=3,
            )
            self.assertEqual(missing["detection_before"]["required_btree"]["status"], "present")
            self.assertFalse(missing["required_btree_rebuilt"])
            self.assertEqual(missing["fts_status_before"], "missing")
            self.assertTrue(missing["fts_rebuilt"])
            self.assertEqual(missing["fts_status_after"], "healthy")
            self.assertEqual(missing["fts_deleted_token_recall_after"], 0)
        else:
            self.assertFalse(result["fts5_available"])
            self.assertFalse(result["fts5_tested"])
            self.assertIsNone(result["fts_deleted_token_recall_after"])
            self.assertIn("fts5", result["fts5_skipped_reason"])
        dumped = json.dumps(result, ensure_ascii=False)
        self.assertNotIn(rec._payload(rec.SCOPES[0], 1), dumped)
        self.assertNotIn("activeitem", dumped)

    def test_d09_failure_interruption_cleanup_space_and_guards(self) -> None:
        ws = self.make_ws()
        rec.setup_d09_workspace(ws)
        source_sha = md._sha256_file(ws.source_path)
        existing = rec.maintain_indices(
            ws, "existing", simulate_missing_composite=True, simulate_fts="stale", query_samples=3
        )
        existing_path = ws.import_root / "existing.sqlite3"
        existing_sha = md._sha256_file(existing_path)
        self.assertTrue(existing["source_unchanged"])
        with self.assertRaises(rec.StorageSpaceError):
            rec.maintain_indices(
                ws,
                "no-space",
                simulate_missing_composite=True,
                simulate_fts="stale",
                query_samples=2,
                free_bytes_hook=lambda: 0,
            )
        self.assertFalse(os.path.lexists(ws.import_root / "no-space.sqlite3"))
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)

        def fail_hook(stage: str, path: Path) -> None:
            if stage == "after_rebuild_before_analyze":
                raise rec.IndexMaintenanceError("simulated failure before ANALYZE")

        with self.assertRaises(rec.IndexMaintenanceError):
            rec.maintain_indices(
                ws,
                "failed",
                simulate_missing_composite=True,
                simulate_fts="stale",
                query_samples=3,
                fault_hook=fail_hook,
            )
        self.assertFalse(os.path.lexists(ws.import_root / "failed.sqlite3"))
        self.assertFalse(
            any(
                entry.name.startswith(rec.STAGING_PREFIX)
                for entry in ws.work_root.iterdir()
            )
        )
        self.assertFalse(
            any(
                entry.name.startswith(rec.STAGING_PREFIX)
                for entry in ws.import_root.iterdir()
            )
        )
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(md._sha256_file(existing_path), existing_sha)
        retry = rec.maintain_indices(
            ws, "retried", simulate_missing_composite=True, simulate_fts="stale", query_samples=3
        )
        self.assertTrue(retry["query_plan_uses_required_index_after"])

        # deterministic child interruption before publish leaves only workspace staging
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        script = (
            "import os, sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import maintenance_drill as m\n"
            "ws = m.lc.Workspace.open(sys.argv[2])\n"
            "def hook(path):\n"
            "    os._exit(int(sys.argv[4]))\n"
            "m.maintain_indices(ws, sys.argv[3], query_samples=2, before_publish_hook=hook)\n"
            "os._exit(0)\n"
        )
        proc = subprocess.run(
            [sys.executable, "-B", "-W", "error", "-c", script, str(HERE), str(ws.root), "interrupted", str(rec.INDEX_CHILD_EXIT)],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, rec.INDEX_CHILD_EXIT, proc.stderr)
        self.assertFalse(os.path.lexists(ws.import_root / "interrupted.sqlite3"))
        residue = [
            entry for entry in ws.work_root.iterdir()
            if entry.name.startswith(rec.STAGING_PREFIX)
        ]
        self.assertEqual(len(residue), 1)
        reopened = lc.Workspace.open(ws.root)
        self.assertEqual(len(reopened.cleanup_staging()), 1)
        self.assertEqual(reopened.cleanup_staging(), [])
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)
        after_interrupt = rec.maintain_indices(
            ws, "after-interrupt", simulate_missing_composite=True, simulate_fts="stale", query_samples=3
        )
        self.assertTrue(after_interrupt["source_unchanged"])

        # overwrite/sidecar/path guards
        with self.assertRaises(rec.SafetyBoundaryError):
            rec.maintain_indices(ws, "existing", query_samples=2)
        self.assertEqual(md._sha256_file(existing_path), existing_sha)
        sidecar = ws.import_root / "sidecar.sqlite3-wal"
        sidecar.write_bytes(b"STALE")
        with self.assertRaises(rec.SafetyBoundaryError):
            rec.maintain_indices(ws, "sidecar", query_samples=2)
        self.assertFalse(os.path.lexists(ws.import_root / "sidecar.sqlite3"))
        self.assertEqual(sidecar.read_bytes(), b"STALE")
        for bad in ("", "UPPER", "has space", "../escape", "a/b", "-lead"):
            with self.assertRaises(rec.SafetyBoundaryError):
                rec.maintain_indices(ws, bad, query_samples=2)
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)
        self.assertFalse(
            any(
                entry.name.startswith(rec.STAGING_PREFIX)
                for entry in ws.work_root.iterdir()
            )
        )

    def test_maintenance_cli_drill_json_contract_and_no_raw_records(self) -> None:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error",
                str(HERE / "maintenance_drill.py"),
                "drill",
            ],
            capture_output=True,
            text=True,
            timeout=90,
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["format"], rec.REPORT_FORMAT)
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["synthetic_only"])
        self.assertEqual(
            set(report["scenarios"]),
            {"d07_benchmark", "d08_backup_rotation", "d09_index_maintenance"},
        )
        for name, scenario in report["scenarios"].items():
            self.assertTrue(scenario["passed"], name)
        d07 = report["scenarios"]["d07_benchmark"]
        self.assertTrue(d07["scenario_checks"]["fixed_workload"])
        self.assertTrue(d07["scenario_checks"]["concurrent_read_write_overlap"])
        self.assertTrue(d07["scenario_checks"]["backup_restore_digest_match"])
        self.assertTrue(d07["scenario_checks"]["full_command_min_100000"])
        d08 = report["scenarios"]["d08_backup_rotation"]
        self.assertTrue(d08["budget_insufficient_refused"])
        self.assertTrue(d08["latest_tamper_detected"])
        self.assertTrue(d08["rotation_idempotent"])
        self.assertTrue(d08["unknown_and_staging_preserved"])
        self.assertEqual(d08["restore"]["selected_generation"], 4)
        self.assertTrue(d08["restore"]["deleted_content_absent"])
        d09 = report["scenarios"]["d09_index_maintenance"]
        self.assertEqual(d09["scale"]["total_rows"], 1680)
        self.assertIn("120000", d09["scale"]["scale_note"])
        self.assertEqual(d09["setup"]["scale"]["total_rows"], 1680)
        self.assertTrue(d09["failure_rejected"])
        self.assertTrue(d09["retry_succeeded"])
        self.assertTrue(d09["maintenance"]["query_plan_uses_required_index_after"])
        self.assertFalse(d09["maintenance"]["query_plan_used_required_index_before"])
        self.assertTrue(d09["maintenance"]["query_results_identical"])
        self.assertGreater(d09["maintenance"]["analyze_stat_rows"], 0)
        self.assertEqual(d09["maintenance"]["query_deleted_rows_returned"], 0)
        if d09["setup"]["fts5_available"]:
            self.assertEqual(d09["maintenance"]["fts_status_after"], "healthy")
            self.assertEqual(
                d09["maintenance"]["fts_deleted_token_recall_after"], 0
            )
        for raw_marker in (
            rec._payload(rec.SCOPES[0], 1),
            "activeitem",
            rec.D09_DELETED_TOKEN,
            "payload-owner-",
        ):
            self.assertNotIn(raw_marker, proc.stdout)
        runtime = lc.RUNTIME_DIR
        if runtime.exists():
            self.assertEqual(
                [p.name for p in runtime.iterdir() if p.name.startswith("life-")], []
            )
        self.assertFalse((HERE / "__pycache__").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
