#!/usr/bin/env python3
"""D19 WAL 事务崩溃原子性、重试幂等与非原子拆分检测测试。"""
from __future__ import annotations

import copy
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import maintenance_drill as mt  # noqa: E402
import health_drill as h  # noqa: E402
import logical_consistency_drill as d17  # noqa: E402
import fts_diagnostic_drill as d18  # noqa: E402
import wal_crash_drill as d19  # noqa: E402


class WalCrashDrillTests(unittest.TestCase):
    def make_ws(self) -> tuple[lc.Workspace, dict]:
        ws, contexts = d19.create_crash_workspace()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        return ws, contexts

    def assert_redacted(self, value, ws: lc.Workspace) -> None:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        for token in (
            "owner-alpha",
            "activeitem",
            "scope0",
            "items_fts",
            "SELECT",
            "sqlite",
            "/",
            "\\",
            str(ws.root),
            "revisedtoken",
        ):
            self.assertNotIn(token, text)

    def test_generation_a_b_baselines_and_initial_state_healthy(self) -> None:
        ws, contexts = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        baseline_hashes = {
            key: cd.sha256_file(ctx["baseline_path"])
            for key, ctx in contexts.items()
        }
        self.assertTrue(d18._fts5_available())
        self.assertGreater(d18.SQLITE_TIMEOUT_SECONDS, 0)
        self.assertLessEqual(d19.CHILD_TIMEOUT_SECONDS, 5.0)
        r17a, r18a = d19._validate_snapshot(
            ws, ws.source_path, contexts, d19.GENERATION_A, "initial-a"
        )
        self.assertEqual(r17a["health"], "healthy")
        self.assertEqual(r18a["health"], "healthy")
        self.assertEqual(r18a["database"]["expected_index_rows"], 72)
        self.assertEqual(r18a["database"]["observed_query_count"], 108)
        self.assertEqual(r18a["database"]["deleted_query_count"], 0)
        self.assertEqual(r18a["database"]["deleted_recall_leak_count"], 0)
        r17b, r18b = d19._validate_snapshot(
            ws, ws.source_path, contexts, d19.GENERATION_B, "initial-b"
        )
        self.assertEqual(r17b["health"], "inconsistent")
        self.assertEqual(r18b["health"], "inconsistent")
        self.assertEqual(contexts[d19.GENERATION_B]["fts_trusted"]["fts_expected"]["expected_index_count"], 66)
        self.assertEqual(contexts[d19.GENERATION_B]["fts_trusted"]["fts_expected"]["query_count"], 108)
        self.assertEqual(
            sum(
                1
                for q in contexts[d19.GENERATION_B]["fts_trusted"]["fts_expected"]["queries"]
                if q["expect_zero"]
            ),
            7,
        )
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        for key, ctx in contexts.items():
            self.assertEqual(cd.sha256_file(ctx["baseline_path"]), baseline_hashes[key])
        self.assert_redacted(r18a, ws)

    def test_all_precommit_crash_points_old_state_and_markers(self) -> None:
        ws, contexts = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        for index, point in enumerate(
            (
                "after_begin",
                "after_item_update",
                "after_fts_update",
                "after_tombstone_insert",
                "after_fts_delete",
                "before_commit",
            )
        ):
            report, _ = d19._run_crash_case(
                ws,
                contexts,
                f"pc{index}",
                point,
                existing_result_path=sentinel,
                existing_result_sha=sentinel_sha,
                source_sha=source_sha,
                cleanup=True,
            )
            d19.validate_crash_case_report(report)
            self.assertTrue(report["passed"], (point, report))
            self.assertEqual(report["crash_point"], point)
            self.assertEqual(report["expected_generation"], d19.GENERATION_A)
            self.assertTrue(report["marker_ok"])
            self.assertEqual(report["marker_stage"], point)
            self.assertIs(report["commit_returned"], False)
            self.assertTrue(report["wal_present"])
            self.assertIs(report["wal_uncheckpointed_commit"], False)
            self.assertTrue(report["main_file_unchanged"])
            self.assertTrue(report["source_unchanged"])
            self.assertTrue(report["existing_result_unchanged"])
            self.assertEqual(report["expected_d17_health"], "healthy")
            self.assertEqual(report["expected_d18_health"], "healthy")
            self.assertEqual(report["opposite_d17_health"], "inconsistent")
            self.assertEqual(report["opposite_d18_health"], "inconsistent")
            self.assertEqual(report["duplicate_tombstones"], 0)
            self.assertEqual(report["deleted_recall_leaks"], 0)
            self.assertEqual(report["index_row_drift_rows"], 0)
            self.assertTrue(report["cleanup_ok"])
            self.assert_redacted(report, ws)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        self.assertEqual(cd.sha256_file(sentinel), sentinel_sha)
        self.assertFalse(os.path.lexists(ws.work_root / d19.CASES_DIR_NAME))

    def test_after_commit_wal_uncheckpointed_new_state(self) -> None:
        ws, contexts = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        report, _ = d19._run_crash_case(
            ws,
            contexts,
            "ac",
            "after_commit",
            existing_result_path=sentinel,
            existing_result_sha=sentinel_sha,
            source_sha=source_sha,
            cleanup=True,
        )
        d19.validate_crash_case_report(report)
        self.assertTrue(report["passed"], report)
        self.assertEqual(report["expected_generation"], d19.GENERATION_B)
        self.assertTrue(report["marker_ok"])
        self.assertEqual(report["marker_stage"], "after_commit")
        self.assertIs(report["commit_returned"], True)
        self.assertTrue(report["wal_present"])
        self.assertIs(report["wal_uncheckpointed_commit"], True)
        self.assertTrue(report["main_file_unchanged"])
        self.assertEqual(report["expected_d17_health"], "healthy")
        self.assertEqual(report["expected_d18_health"], "healthy")
        self.assertEqual(report["opposite_d17_health"], "inconsistent")
        self.assertEqual(report["opposite_d18_health"], "inconsistent")
        self.assertEqual(report["duplicate_tombstones"], 0)
        self.assertEqual(report["deleted_recall_leaks"], 0)
        self.assertEqual(report["index_row_drift_rows"], 0)
        self.assertTrue(report["cleanup_ok"])
        self.assert_redacted(report, ws)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        self.assertEqual(cd.sha256_file(sentinel), sentinel_sha)
        self.assertFalse(os.path.lexists(ws.work_root / d19.CASES_DIR_NAME))

    def test_retry_and_reopen_idempotence(self) -> None:
        result = d19._scenario_retry_idempotence()
        self.assertTrue(result["passed"], result["checks"])
        for key in (
            "precommit_old_state_verified",
            "retry_commits_new_state",
            "reopen_idempotent",
            "old_snapshot_repeatable",
            "cleanup_ok",
            "source_and_existing_preserved",
            "cases_recycled",
        ):
            self.assertTrue(result["checks"][key], key)

    def test_non_atomic_split_counterexample_and_direct_wal_boundary(self) -> None:
        result = d19._scenario_split_and_safety()
        self.assertTrue(result["passed"], result["checks"])
        for key in (
            "non_atomic_split_detected",
            "direct_wal_rejected_by_d17_d18",
            "child_fixed_entry_rejections",
            "source_and_existing_preserved",
            "cases_recycled",
        ):
            self.assertTrue(result["checks"][key], key)

    def test_case_report_strict_validation_and_redaction(self) -> None:
        ws, contexts = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        report, _ = d19._run_crash_case(
            ws,
            contexts,
            "val",
            "after_commit",
            source_sha=source_sha,
            cleanup=True,
        )
        d19.validate_crash_case_report(report)
        self.assert_redacted(report, ws)
        mutations = [
            lambda r: r.pop("checks"),
            lambda r: r.update({"passed": not r["passed"]}),
            lambda r: r.update({"expected_generation": d19.GENERATION_A}),
            lambda r: r.update({"marker_stage": "before_commit"}),
            lambda r: r.update({"commit_returned": False}),
            lambda r: r.update({"wal_uncheckpointed_commit": False}),
            lambda r: r.update({"duplicate_tombstones": -1}),
            lambda r: r.update({"expected_d17_health": "bogus"}),
            lambda r: r["checks"].update({"marker_reached": False}),
            lambda r: r["checks"].update({"extra": True}),
            lambda r: r.update({"case_id": "Owner/../bad"}),
            lambda r: r.update({"generated_at": "../bad"}),
        ]
        for mutation in mutations:
            mutated = copy.deepcopy(report)
            mutation(mutated)
            with self.assertRaises(d19.CrashValidationError):
                d19.validate_crash_case_report(mutated)
        # Path/raw text cannot be injected into valid string fields.
        injected = copy.deepcopy(report)
        injected["case_id"] = "owner-alpha"
        with self.assertRaises(d19.CrashValidationError):
            d19.validate_crash_case_report(injected)

    def test_child_safety_state_validation_and_timeout_sanitized(self) -> None:
        ws, contexts = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        for bad_id, bad_point, bad_timeout in (
            ("bad/id", "before_commit", 1.0),
            ("okid", "not-a-point", 1.0),
            ("okid", "before_commit", -1.0),
            ("okid", "before_commit", True),
            ("okid", "before_commit", 100.0),
        ):
            with self.assertRaises(d19.CrashValidationError):
                d19._spawn_crash_child(
                    ws, bad_id, bad_point, timeout=bad_timeout
                )
        # Child rejects invalid root/crash point without marker or output.
        bad_root = os.environ.copy()
        bad_root[d19.CHILD_ENV_FLAG] = "1"
        bad_root[d19.CHILD_ENV_ROOT] = str(ws.work_root)
        bad_root[d19.CHILD_ENV_CASE] = "x"
        bad_root[d19.CHILD_ENV_POINT] = "before_commit"
        proc = subprocess.run(
            [sys.executable, "-B", "-W", "error", str(HERE / "wal_crash_drill.py")],
            env=bad_root,
            cwd=str(ws.root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
            check=False,
        )
        self.assertEqual(proc.returncode, d19.CHILD_ERROR_EXIT_CODE)
        self.assertEqual(proc.stdout, b"")
        self.assertEqual(proc.stderr, b"")
        # Child rejects a case already advanced to generation B (must be A).
        handle = d19._create_wal_case(ws, "nota")
        self.addCleanup(lambda: d19._cleanup_case(handle))
        writer = sqlite3.connect(str(handle["case_path"]), isolation_level=None)
        try:
            writer.execute("PRAGMA foreign_keys=ON")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            d19._apply_generation_b_steps(writer)
        finally:
            writer.close()
        main_before = d19._hash_regular(handle["case_path"])
        with self.assertRaises(d19.CrashSafetyError):
            d19._spawn_crash_child(ws, "nota", "before_commit")
        self.assertFalse(os.path.lexists(handle["case_dir"] / d19.MARKER_NAME))
        self.assertEqual(d19._hash_regular(handle["case_path"]), main_before)
        # Timeout and OS error are sanitized and never expose paths/values.
        with mock.patch.object(
            d19.subprocess,
            "run",
            side_effect=subprocess.TimeoutExpired(cmd="fixed", timeout=5),
        ):
            with self.assertRaises(d19.CrashSafetyError) as ctx:
                d19._spawn_crash_child(ws, "nota", "before_commit")
        self.assertNotIn("/", str(ctx.exception))
        self.assertNotIn(str(ws.root), str(ctx.exception))
        with mock.patch.object(
            d19.subprocess, "run", side_effect=OSError("secret /path")
        ):
            with self.assertRaises(d19.CrashSafetyError) as ctx2:
                d19._spawn_crash_child(ws, "nota", "before_commit")
        self.assertNotIn("secret", str(ctx2.exception))
        self.assertNotIn("/", str(ctx2.exception))
        self.assertEqual(d19._hash_regular(ws.source_path), source_sha)
        self.assertEqual(cd.sha256_file(sentinel), sentinel_sha)
        self.assertNotEqual(main_before, "")

    def test_cold_reopen_no_keeper_read_vs_write_boundaries(self) -> None:
        result = d19._scenario_cold_reopen()
        self.assertTrue(result["passed"], result["checks"])
        for key in (
            "cold_precommit_marker_main_wal_pre_reopen",
            "cold_precommit_read_idempotent_and_old_a",
            "cold_precommit_retry_after_rollback_commits_b",
            "cold_precommit_case_cleanup",
            "cold_after_commit_marker_main_wal_pre_reopen",
            "cold_after_commit_read_idempotent_and_new_b",
            "cold_after_commit_repeat_write_rejected_not_read_replay",
            "cold_after_commit_case_cleanup",
            "source_baseline_existing_preserved",
            "cases_recycled",
        ):
            self.assertTrue(result["checks"][key], key)
        self.assertEqual(len(result["cases"]), 2)
        by_id = {case["case_id"]: case for case in result["cases"]}
        for case in result["cases"]:
            d19.validate_crash_case_report(case)
            self.assertTrue(case["passed"], case)
            self.assertTrue(case["cleanup_ok"])
        self.assertEqual(by_id["coldpre"]["crash_point"], "before_commit")
        self.assertEqual(by_id["coldpre"]["expected_generation"], "A")
        self.assertIs(by_id["coldpre"]["wal_uncheckpointed_commit"], False)
        self.assertEqual(by_id["coldpost"]["crash_point"], "after_commit")
        self.assertEqual(by_id["coldpost"]["expected_generation"], "B")
        self.assertIs(by_id["coldpost"]["wal_uncheckpointed_commit"], True)
        for value in (result["checks"], result["cases"]):
            text = json.dumps(value, sort_keys=True)
            for token in ("owner-alpha", "activeitem", "revisedtoken", "SELECT "):
                self.assertNotIn(token, text)

    def test_full_generation_a_schema_env_and_cleanup_protection(self) -> None:
        ws, contexts = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        other_scope = mt.SCOPES[5]

        def assert_child_rejects_without_write(handle, point="before_commit"):
            main_before = d19._hash_regular(handle["case_path"])
            wal_before = d19._hash_regular(
                Path(str(handle["case_path"]) + "-wal")
            )
            with self.assertRaises(d19.CrashSafetyError):
                d19._spawn_crash_child(ws, handle["case_id"], point)
            self.assertFalse(
                os.path.lexists(handle["case_dir"] / d19.MARKER_NAME)
            )
            self.assertEqual(
                d19._hash_regular(handle["case_path"]), main_before
            )
            self.assertEqual(
                d19._hash_regular(Path(str(handle["case_path"]) + "-wal")),
                wal_before,
            )
            self.assertTrue(d19._cleanup_case(handle))

        # Other-scope item corruption is rejected before any write (full A).
        h = d19._create_wal_case(ws, "baditem")
        c = sqlite3.connect(str(h["case_path"]), isolation_level=None)
        try:
            c.execute("PRAGMA wal_autocheckpoint=0")
            c.execute(
                "UPDATE items SET payload=? WHERE owner_id=? AND "
                "character_id=? AND item_id=12",
                ("tampered-other-scope", other_scope[0], other_scope[1]),
            )
        finally:
            c.close()
        assert_child_rejects_without_write(h)

        # Other-scope FTS index row corruption is rejected before any write.
        h = d19._create_wal_case(ws, "badfts")
        c = sqlite3.connect(str(h["case_path"]), isolation_level=None)
        try:
            c.execute("PRAGMA wal_autocheckpoint=0")
            c.execute(
                "DELETE FROM items_fts WHERE owner_id=? AND character_id=? "
                "AND item_id=12",
                (other_scope[0], other_scope[1]),
            )
            c.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) "
                "VALUES(?,?,?,?)",
                (other_scope[0], other_scope[1], 12, "tampered-index-token"),
            )
        finally:
            c.close()
        assert_child_rejects_without_write(h)

        # Extra deletion tombstone is rejected before any write.
        h = d19._create_wal_case(ws, "baddel")
        c = sqlite3.connect(str(h["case_path"]), isolation_level=None)
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA wal_autocheckpoint=0")
            c.execute(
                "INSERT INTO deletions(owner_id,character_id,item_id,deleted_at,"
                "operation_id) VALUES(?,?,?,?,?)",
                (
                    other_scope[0],
                    other_scope[1],
                    12,
                    mt._updated_at(5, 12),
                    "fake-deletion",
                ),
            )
        finally:
            c.close()
        assert_child_rejects_without_write(h)

        # Strict shared fixed schema: removing UNINDEXED rejected by child.
        h = d19._create_wal_case(ws, "badschema")
        c = sqlite3.connect(str(h["case_path"]), isolation_level=None)
        try:
            c.execute("PRAGMA writable_schema=ON")
            c.execute(
                "UPDATE sqlite_master SET sql=? WHERE type='table' AND name='items_fts'",
                (mt.FTS_DDL.replace("owner_id UNINDEXED", "owner_id"),),
            )
            c.execute("PRAGMA writable_schema=OFF")
        finally:
            c.close()
        assert_child_rejects_without_write(h)

        # Cold case full-A rejection also leaves no marker/sidecars/writes.
        h_cold = d19._create_cold_wal_copy(ws, "badcold")
        c = sqlite3.connect(str(h_cold["case_path"]), isolation_level=None)
        try:
            c.execute("PRAGMA foreign_keys=ON")
            c.execute(
                "UPDATE items SET payload=? WHERE owner_id=? AND "
                "character_id=? AND item_id=12",
                ("cold-tampered-other-scope", other_scope[0], other_scope[1]),
            )
        finally:
            c.close()
        self.assertFalse(
            os.path.lexists(str(h_cold["case_path"]) + "-wal")
        )
        cold_main_before = d19._hash_regular(h_cold["case_path"])
        with self.assertRaises(d19.CrashSafetyError):
            d19._spawn_crash_child(
                ws, "badcold", "before_commit", cold=True
            )
        self.assertFalse(
            os.path.lexists(h_cold["case_dir"] / d19.MARKER_NAME)
        )
        self.assertEqual(
            d19._hash_regular(h_cold["case_path"]), cold_main_before
        )
        self.assertFalse(
            os.path.lexists(str(h_cold["case_path"]) + "-wal")
        )
        self.assertFalse(
            os.path.lexists(str(h_cold["case_path"]) + "-shm")
        )
        self.assertTrue(d19._cleanup_case(h_cold))
        d19._prune_cases_root(ws)

        # Minimal fixed child env does not inherit arbitrary parent variables.
        secret_env = "D19_SECRET_ENV_DO_NOT_INHERIT"
        os.environ[secret_env] = "SECRET-VALUE"
        self.addCleanup(lambda: os.environ.pop(secret_env, None))
        env = d19._child_environment(ws, "envok", "before_commit", cold=True)
        self.assertNotIn(secret_env, env)
        self.assertEqual(
            set(env),
            {
                "PYTHONDONTWRITEBYTECODE",
                "PYTHONNOUSERSITE",
                d19.CHILD_ENV_FLAG,
                d19.CHILD_ENV_ROOT,
                d19.CHILD_ENV_CASE,
                d19.CHILD_ENV_POINT,
                d19.CHILD_ENV_COLD,
            },
        )
        report, _ = d19._run_crash_case(
            ws,
            contexts,
            "envok",
            "before_commit",
            existing_result_path=sentinel,
            existing_result_sha=sentinel_sha,
            source_sha=source_sha,
            cleanup=True,
        )
        d19.validate_crash_case_report(report)
        self.assertTrue(report["passed"], report)
        self.assert_redacted(report, ws)

        # Cleanup protects unrecognized collision file and external hardlink.
        h = d19._create_wal_case(ws, "collide")
        foreign = h["case_dir"] / "foreign-sentinel.txt"
        foreign.write_bytes(b"KEEP-FOREIGN")
        self.assertFalse(d19._cleanup_case(h))
        self.assertEqual(foreign.read_bytes(), b"KEEP-FOREIGN")
        os.unlink(foreign)
        os.rmdir(h["case_dir"])
        d19._prune_cases_root(ws)

        h = d19._create_wal_case(ws, "hardlink")
        external = ws.work_root / "existing-main-hardlink.bin"
        os.link(h["case_path"], external)
        external_ino = os.lstat(external).st_ino
        self.assertFalse(d19._cleanup_case(h))
        self.assertTrue(os.path.lexists(h["case_path"]))
        self.assertEqual(os.lstat(external).st_ino, external_ino)
        self.assertEqual(external_ino, os.lstat(h["case_path"]).st_ino)
        os.unlink(external)
        self.assertTrue(d19._cleanup_case(h))
        d19._prune_cases_root(ws)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        self.assertEqual(cd.sha256_file(sentinel), sentinel_sha)
        self.assertFalse(os.path.lexists(ws.work_root / d19.CASES_DIR_NAME))

    def test_reader_blocks_checkpoint_and_truncate_recovery_scenario(self) -> None:
        result = d19._scenario_reader_blocks_checkpoint_recovery()
        self.assertTrue(result["passed"], result["checks"])
        for key in (
            "old_reader_fixed_a_new_reader_b",
            "interrupted_checkpoint_cleanup_and_retryable",
            "checkpoint_truncate_blocked_busy_with_wal_intact",
            "checkpoint_truncate_succeeds_after_release",
            "d16_d17_d18_validate_b_without_loss_or_deleted_recall",
            "closed_reopen_confirms_b_match_and_deletion",
            "no_residual_lock",
            "cleanup_ok",
            "source_baseline_existing_preserved",
            "cases_recycled",
        ):
            self.assertTrue(result["checks"][key], key)
        summary = result["checkpoint"]
        self.assertEqual(summary["blocked_busy"], 1)
        self.assertGreater(summary["blocked_log_frames"], 0)
        self.assertLess(
            summary["blocked_checkpointed_frames"],
            summary["blocked_log_frames"],
        )
        self.assertGreater(summary["blocked_wal_bytes"], 0)
        self.assertIs(summary["blocked_elapsed_acceptance_ok"], True)
        self.assertEqual(summary["retry_busy"], 0)
        self.assertEqual(summary["retry_log_frames"], 0)
        self.assertEqual(summary["retry_checkpointed_frames"], 0)
        self.assertEqual(summary["retry_wal_bytes"], 0)
        self.assertIs(summary["retry_elapsed_acceptance_ok"], True)
        self.assertEqual(summary["duplicate_tombstones"], 0)
        self.assertEqual(summary["observed_index_rows"], 66)
        self.assertEqual(summary["deleted_recall_leaks"], 0)
        text = json.dumps(result, ensure_ascii=False, sort_keys=True)
        for token in (
            "owner-alpha",
            "activeitem",
            "revisedtoken",
            "SELECT ",
            "wal_checkpoint",
            "/",
            "\\",
        ):
            self.assertNotIn(token, text)

    def test_checkpoint_helper_timeout_interruption_and_error_sanitized(self) -> None:
        ws, _contexts = self.make_ws()
        handle = d19._create_wal_case(ws, "chkhelper")
        self.addCleanup(lambda: d19._cleanup_case(handle))
        case_path = handle["case_path"]
        for bad_timeout, bad_max in (
            (0, 2.0),
            (-1.0, 2.0),
            (True, 2.0),
            ("0.1", 2.0),
            (2.5, 2.5),
            (0.25, 0),
            (0.25, True),
            (0.25, 100.0),
            (0.5, 0.25),
        ):
            with self.assertRaises(d19.CrashValidationError):
                d19._checkpoint_truncate_attempt(
                    handle, timeout=bad_timeout, max_seconds=bad_max
                )
        old_reader = cd.connect_readonly(case_path, timeout=0.25)
        try:
            old_reader.execute("BEGIN")
            self.assertEqual(
                old_reader.execute(
                    "SELECT COUNT(*) FROM items WHERE state='active'"
                ).fetchone()[0],
                72,
            )
            d19._spawn_crash_child(ws, "chkhelper", "after_commit")
            main_hash = d19._hash_regular(case_path)
            wal = Path(str(case_path) + "-wal")
            wal_hash = d19._hash_regular(wal)
            # Hook mutates bound path after initial validation: pre-execute
            # revalidation must reject and leave data untouched.
            def mutate_path(stage: str) -> None:
                if stage == "before_checkpoint":
                    handle["case_path"] = ws.source_path

            with self.assertRaises(d19.CrashSafetyError) as ctx:
                d19._checkpoint_truncate_attempt(handle, fault_hook=mutate_path)
            handle["case_path"] = case_path
            self.assertNotIn("/", str(ctx.exception))
            self.assertNotIn(str(ws.root), str(ctx.exception))
            self.assertEqual(d19._hash_regular(case_path), main_hash)
            self.assertEqual(d19._hash_regular(wal), wal_hash)
            # Controlled failures/interruption leave keeper/readers intact.
            def fail_hook(stage: str) -> None:
                if stage == "before_checkpoint":
                    raise d19.CrashSafetyError("injected checkpoint failure")

            with self.assertRaises(d19.CrashSafetyError):
                d19._checkpoint_truncate_attempt(handle, fault_hook=fail_hook)

            def interrupt_hook(stage: str) -> None:
                if stage == "before_checkpoint":
                    raise KeyboardInterrupt()

            with self.assertRaises(KeyboardInterrupt):
                d19._checkpoint_truncate_attempt(
                    handle, fault_hook=interrupt_hook
                )
            self.assertEqual(d19._hash_regular(case_path), main_hash)
            self.assertEqual(d19._hash_regular(wal), wal_hash)
            # Closed/replaced keeper failure is sanitized on a synthetic case.
            closed_handle = d19._create_wal_case(ws, "chkclosed")
            closed_handle["keeper"].close()
            with self.assertRaises(d19.CrashSafetyError) as ctx:
                d19._checkpoint_truncate_attempt(closed_handle)
            self.assertNotIn("secret", str(ctx.exception))
            self.assertNotIn("/", str(ctx.exception))
            self.assertNotIn(str(ws.root), str(ctx.exception))
            self.assertTrue(d19._cleanup_case(closed_handle))
            # Old reader still A, real blocked attempt still works.
            self.assertEqual(
                old_reader.execute(
                    "SELECT COUNT(*) FROM items WHERE state='active'"
                ).fetchone()[0],
                72,
            )
            blocked = d19._checkpoint_truncate_attempt(
                handle,
                timeout=d19.CHECKPOINT_BUSY_TIMEOUT_SECONDS,
                max_seconds=d19.CHECKPOINT_MAX_SECONDS,
            )
            self.assertEqual(blocked["busy"], 1)
            self.assertGreater(blocked["log"], 0)
            self.assertGreaterEqual(blocked["checkpointed"], 0)
            self.assertLess(blocked["checkpointed"], blocked["log"])
            self.assertGreater(blocked["wal_size"], 0)
            self.assertLessEqual(
                blocked["elapsed_ms"], d19.CHECKPOINT_MAX_SECONDS * 1000.0
            )
            old_reader.execute("ROLLBACK")
            old_reader.close()
            old_reader = None
            retried = d19._checkpoint_truncate_attempt(handle)
            self.assertEqual(retried["busy"], 0)
            self.assertEqual(retried["log"], 0)
            self.assertEqual(retried["checkpointed"], 0)
            self.assertEqual(retried["wal_size"], 0)
            # No residual lock: fresh write transaction succeeds promptly.
            probe = sqlite3.connect(
                str(case_path), isolation_level=None, timeout=0.25
            )
            try:
                probe.execute("PRAGMA busy_timeout=250")
                probe.execute("BEGIN IMMEDIATE")
                probe.execute("ROLLBACK")
            finally:
                probe.close()
        finally:
            if old_reader is not None:
                try:
                    if old_reader.in_transaction:
                        old_reader.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                old_reader.close()
            d19._cleanup_case(handle)

    def test_checkpoint_handle_binding_alias_and_frame_guards(self) -> None:
        ws, _contexts = self.make_ws()
        handle = d19._create_wal_case(ws, "chkbind")
        self.addCleanup(lambda: d19._cleanup_case(handle))
        case_path = handle["case_path"]
        wal = Path(str(case_path) + "-wal")
        old_reader = cd.connect_readonly(case_path, timeout=0.25)
        try:
            old_reader.execute("BEGIN")
            self.assertEqual(
                old_reader.execute(
                    "SELECT COUNT(*) FROM items WHERE state='active'"
                ).fetchone()[0],
                72,
            )
            d19._spawn_crash_child(ws, "chkbind", "after_commit")
            source_sha = d19._hash_regular(ws.source_path)
            main_sha = d19._hash_regular(case_path)
            main_bytes = case_path.read_bytes()
            wal_sha = d19._hash_regular(wal)

            def assert_data_unchanged() -> None:
                self.assertEqual(d19._hash_regular(ws.source_path), source_sha)
                self.assertEqual(d19._hash_regular(case_path), main_sha)
                self.assertEqual(d19._hash_regular(wal), wal_sha)
                self.assertEqual(
                    old_reader.execute(
                        "SELECT COUNT(*) FROM items WHERE state='active'"
                    ).fetchone()[0],
                    72,
                )

            # Bare path is no longer accepted; shallow copy is not the issued handle.
            with self.assertRaises(d19.CrashDiagnosticError):
                d19._checkpoint_truncate_attempt(case_path)
            shallow = dict(handle)
            with self.assertRaises(d19.CrashDiagnosticError):
                d19._checkpoint_truncate_attempt(shallow)
            assert_data_unchanged()
            # Each bound field/path/identity/keeper/workspace mismatch rejected
            # on the real issued handle, then restored for next check.
            other_ws = lc.Workspace.create()
            self.addCleanup(lambda: other_ws.cleanup() if os.path.lexists(other_ws.root) else None)
            other_keeper = sqlite3.connect(str(case_path), isolation_level=None)
            try:
                mutations = [
                    ("case_path", ws.source_path),
                    ("case_dir", ws.work_root),
                    ("case_id", "othercase"),
                    ("dir_identity", (0, 0)),
                    ("main_identity", (0, 0)),
                    ("cold", True),
                    ("keeper", None),
                    ("keeper", other_keeper),
                    ("ws", other_ws),
                    (
                        "sidecar_identities",
                        {
                            "synthetic.sqlite3-wal": (0, 0),
                            "synthetic.sqlite3-shm": handle["sidecar_identities"][
                                "synthetic.sqlite3-shm"
                            ],
                        },
                    ),
                    (
                        "checkpoint_binding",
                        {
                            **handle["checkpoint_binding"],
                            "main_identity": (0, 0),
                        },
                    ),
                    (
                        "checkpoint_binding",
                        {
                            **handle["checkpoint_binding"],
                            "token": object(),
                        },
                    ),
                ]
                for key, value in mutations:
                    original = handle[key]
                    handle[key] = value
                    try:
                        with self.assertRaises(d19.CrashDiagnosticError):
                            d19._checkpoint_truncate_attempt(handle)
                        assert_data_unchanged()
                    finally:
                        handle[key] = original
                    assert_data_unchanged()
            finally:
                other_keeper.close()
            # Symlink alias replacement on WAL is rejected without data changes.
            wal_backup = ws.work_root / "wal-backup"
            os.rename(wal, wal_backup)
            try:
                os.symlink(str(wal_backup), wal)
                with self.assertRaises(d19.CrashDiagnosticError):
                    d19._checkpoint_truncate_attempt(handle)
                self.assertEqual(d19._hash_regular(wal_backup), wal_sha)
                self.assertEqual(d19._hash_regular(case_path), main_sha)
            finally:
                if os.path.lexists(wal):
                    os.unlink(wal)
                os.rename(wal_backup, wal)
            assert_data_unchanged()
            # Hardlink alias on main (nlink > 1) rejected.
            main_link = ws.work_root / "main-hardlink"
            os.link(case_path, main_link)
            try:
                with self.assertRaises(d19.CrashDiagnosticError):
                    d19._checkpoint_truncate_attempt(handle)
                self.assertEqual(case_path.read_bytes(), main_bytes)
                self.assertEqual(d19._hash_regular(wal), wal_sha)
            finally:
                os.unlink(main_link)
            assert_data_unchanged()
            # Different-inode replacement of main path rejected.
            main_backup = ws.work_root / "main-backup"
            os.rename(case_path, main_backup)
            try:
                data = main_backup.read_bytes()
                with open(case_path, "xb") as replacement:
                    replacement.write(data)
                    replacement.flush()
                    os.fsync(replacement.fileno())
                with self.assertRaises(d19.CrashDiagnosticError):
                    d19._checkpoint_truncate_attempt(handle)
                self.assertEqual(d19._hash_regular(main_backup), main_sha)
                self.assertEqual(d19._hash_regular(wal), wal_sha)
            finally:
                if os.path.lexists(case_path):
                    os.unlink(case_path)
                os.rename(main_backup, case_path)
            assert_data_unchanged()
            # Frame validation: reject invalid frames; success strictly 0/0/0.
            self.assertEqual(d19._validate_checkpoint_row((0, 0, 0)), (0, 0, 0))
            self.assertEqual(d19._validate_checkpoint_row((1, 11, 0)), (1, 11, 0))
            for invalid_row in (
                (1, 11, -1),
                (1, 0, 0),
                (1, -1, 0),
                (1, 11, 12),
                (0, 1, 0),
                (0, 0, 1),
                (0, -1, 0),
                (2, 0, 0),
                (True, 0, 0),
                (0, 0),
                (0, 0, 0, 0),
                ("0", "0", "0"),
            ):
                with self.assertRaises(d19.CrashSafetyError):
                    d19._validate_checkpoint_row(invalid_row)
            # Handle remains valid after rejections (real blocked attempt works).
            blocked = d19._checkpoint_truncate_attempt(handle)
            self.assertEqual(blocked["busy"], 1)
            self.assertGreaterEqual(blocked["checkpointed"], 0)
            self.assertLess(blocked["checkpointed"], blocked["log"])
            old_reader.execute("ROLLBACK")
            old_reader.close()
            old_reader = None
            self.assertTrue(d19._cleanup_case(handle))
        finally:
            if old_reader is not None:
                try:
                    if old_reader.in_transaction:
                        old_reader.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                old_reader.close()
            if os.path.lexists(handle["case_dir"]):
                d19._cleanup_case(handle)

    def test_cli_drill_json_sanitized_and_invalid_args(self) -> None:
        script = HERE / "wal_crash_drill.py"
        result = subprocess.run(
            [sys.executable, "-B", "-W", "error", str(script), "drill"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=90,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        report = json.loads(result.stdout.decode("utf-8"))
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["cleanup"]["workspace_removed"])
        for name in d19.SCENARIO_NAMES:
            self.assertTrue(report["scenarios"][name]["passed"], name)
        self.assertIn("os_exit_process_crash_not_power_loss_or_kernel_crash", report["limits"])
        text = json.dumps(report, sort_keys=True)
        for token in (
            "owner-alpha",
            "activeitem",
            "revisedtoken",
            "SELECT ",
            "/",
            "\\",
        ):
            self.assertNotIn(token, text)
        for argv in (
            ["bogus"],
            ["wal"],
            ["drill", "extra"],
            ["test", "--bad"],
        ):
            bad = subprocess.run(
                [sys.executable, "-B", "-W", "error", str(script), *argv],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
                check=False,
            )
            self.assertEqual(bad.returncode, 2)
            self.assertEqual(bad.stderr, b"")
            out = bad.stdout.decode("utf-8")
            for arg in argv[1:]:
                self.assertNotIn(arg, out)
            parsed = json.loads(out)
            self.assertEqual(parsed["status"], "failed")


if __name__ == "__main__":
    unittest.main()
