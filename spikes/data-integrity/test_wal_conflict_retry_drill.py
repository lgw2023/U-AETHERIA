#!/usr/bin/env python3
"""D21 WAL 多写者冲突与安全重试测试。"""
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
import wal_crash_drill as d19  # noqa: E402
import wal_conflict_retry_drill as d21  # noqa: E402


class WalConflictRetryDrillTests(unittest.TestCase):
    def make_ws(self) -> tuple[lc.Workspace, dict]:
        ws, contexts = d19.create_crash_workspace()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        return ws, contexts

    def assert_redacted(self, value: dict) -> None:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        for token in (
            "owner-alpha",
            "activeitem",
            "revisedtoken",
            "SELECT ",
            "sqlite",
            "/",
            "\\",
            "/no-such-d21-root",
        ):
            self.assertNotIn(token, text)

    def test_generation_state_bound_connection_and_extended_error_classifier(self) -> None:
        ws, contexts = self.make_ws()
        a17, a18 = d19._validate_snapshot(
            ws, ws.source_path, contexts, d19.GENERATION_A, "init-a"
        )
        b17, b18 = d19._validate_snapshot(
            ws, ws.source_path, contexts, d19.GENERATION_B, "init-b"
        )
        self.assertEqual((a17["health"], a18["health"]), ("healthy", "healthy"))
        self.assertEqual((b17["health"], b18["health"]), ("inconsistent", "inconsistent"))
        handle = d19._create_wal_case(ws, "bind21")
        self.addCleanup(lambda: d21._cleanup_handle(handle))
        writer = d21._open_bound_writer(handle)
        self.addCleanup(lambda: d21._close_quietly(writer))
        self.assertIs(d21._guard_connection(handle, writer)["case_path"], handle["case_path"])
        foreign = sqlite3.connect(str(ws.source_path), isolation_level=None)
        try:
            with self.assertRaises(d21.ConflictSafetyError):
                d21._guard_connection(handle, foreign)
            with self.assertRaises(d21.ConflictSafetyError):
                d21._guarded_apply_generation_b(handle, foreign, max_attempts=1)
        finally:
            foreign.close()
        for call in (
            lambda: d21._open_bound_writer(handle["case_path"]),
            lambda: d21._guarded_apply_generation_b(handle["case_path"], writer),
            lambda: d21._guarded_item_update(
                handle["case_path"], writer, 0, 1, expected_version=1, new_version=2
            ),
        ):
            with self.assertRaises(d21.WalConflictError):
                call()
        self.assertEqual(d21._sqlite_error_info(sqlite3.OperationalError("database is locked"))["kind"], "unknown")

        class FakeError(Exception):
            def __init__(self, code, name):
                self.sqlite_errorcode = code
                self.sqlite_errorname = name
                super().__init__("database is locked")

        self.assertEqual(d21._sqlite_error_info(FakeError(5, "SQLITE_BUSY"))["kind"], "busy")
        self.assertEqual(
            d21._sqlite_error_info(FakeError(517, "SQLITE_BUSY_SNAPSHOT"))["kind"],
            "snapshot",
        )
        self.assertEqual(d21._sqlite_error_info(FakeError(5, "SQLITE_BUSY_SNAPSHOT"))["kind"], "other")
        self.assertEqual(d21._sqlite_error_info(FakeError(517, "SQLITE_BUSY"))["kind"], "other")
        self.assertEqual(sqlite3.SQLITE_BUSY, 5)
        self.assertEqual(d21.SQLITE_BUSY_SNAPSHOT_CODE, 517)
        self.assertTrue(d21._cleanup_handle(handle))

    def test_busy_and_snapshot_codes_scenario(self) -> None:
        result = d21._scenario_codes()
        self.assertTrue(result["passed"], result["checks"])
        summary = result["summary"]
        self.assertEqual(summary["lock_busy_code"], 5)
        self.assertGreaterEqual(summary["lock_elapsed_ms"], 50)
        self.assertLessEqual(summary["lock_elapsed_ms"], 2000)
        self.assertEqual(summary["lock_busy_conflicts"], 1)
        self.assertEqual(summary["snapshot_code"], 517)
        self.assertEqual(summary["final_active_rows"], 66)
        self.assertEqual(summary["final_deleted_rows"], 6)
        self.assertEqual(summary["final_tombstones"], 6)
        self.assertEqual(summary["final_fts_rows"], 66)

    def test_guarded_retry_success_stale_duplicate_resurrection_scenario(self) -> None:
        result = d21._scenario_guarded_retry()
        self.assertTrue(result["passed"], result["checks"])
        summary = result["summary"]
        self.assertEqual(summary["lock_busy_code"], 5)
        self.assertEqual(summary["retry_attempts"], 2)
        self.assertEqual(summary["retry_busy_conflicts"], 1)
        self.assertEqual(summary["stale_rejections"], 1)
        self.assertEqual(summary["duplicate_rejections"], 2)
        self.assertEqual(summary["resurrection_rejections"], 1)
        self.assertEqual(summary["final_active_rows"], 66)
        self.assertEqual(summary["final_deleted_rows"], 6)
        self.assertEqual(summary["final_tombstones"], 6)
        self.assertEqual(summary["final_fts_rows"], 66)

    def test_budget_cancel_midfailure_scenario(self) -> None:
        result = d21._scenario_budget_cancel_midfailure()
        self.assertTrue(result["passed"], result["checks"])
        summary = result["summary"]
        self.assertEqual(summary["budget_exhausted_attempts"], 2)
        self.assertEqual(summary["cancel_attempts"], 1)
        self.assertEqual(summary["midfailure_rollback_ok"], 1)
        self.assertEqual(summary["final_active_rows"], 66)
        self.assertEqual(summary["final_deleted_rows"], 6)
        self.assertEqual(summary["final_tombstones"], 6)
        self.assertEqual(summary["final_fts_rows"], 66)

    def test_guarded_retry_helper_budget_cancel_validation_and_retry(self) -> None:
        ws, _contexts = self.make_ws()
        handle = d19._create_wal_case(ws, "helper21")
        self.addCleanup(lambda: d21._cleanup_handle(handle))
        writer = d21._open_bound_writer(handle)
        holder = d21._open_bound_writer(handle)
        try:
            for bad_budget, bad_timeout in (
                (0, 0.25),
                (6, 0.25),
                (True, 0.25),
                (2, 0),
                (2, True),
                (2, "0.25"),
                (2, 2.5),
            ):
                with self.assertRaises(d21.ConflictValidationError):
                    d21._guarded_apply_generation_b(
                        handle, writer, max_attempts=bad_budget, busy_timeout=bad_timeout
                    )
            with self.assertRaises(d21.ConflictValidationError):
                d21._guarded_apply_generation_b(
                    handle, writer, before_retry="bad"
                )
            with self.assertRaises(d21.ConflictValidationError):
                d21._guarded_apply_generation_b(
                    handle, writer, cancel_check="bad"
                )
            holder.execute("BEGIN IMMEDIATE")
            with self.assertRaises(d21.RetryBudgetExhaustedError) as ctx:
                d21._guarded_apply_generation_b(
                    handle, writer, max_attempts=2, busy_timeout=0.25
                )
            exc = ctx.exception
            self.assertEqual(exc.attempts, 2)
            self.assertEqual(exc.busy_conflicts, 2)
            self.assertEqual(exc.last_busy_code, 5)
            self.assertEqual(exc.last_busy_name, "SQLITE_BUSY")
            self.assertFalse(writer.in_transaction)
            self.assertEqual(d21._plan_state(writer), "a")
            with self.assertRaises(d21.RetryCancelledError) as ctx2:
                d21._guarded_apply_generation_b(
                    handle,
                    writer,
                    max_attempts=2,
                    cancel_check=lambda stage: True,
                )
            self.assertEqual(ctx2.exception.attempts, 0)
            self.assertEqual(ctx2.exception.busy_conflicts, 0)
            self.assertEqual(d21._plan_state(writer), "a")
            holder.execute("ROLLBACK")
            result = d21._guarded_apply_generation_b(
                handle, writer, max_attempts=1, busy_timeout=0.25
            )
            self.assertTrue(result["committed"])
            self.assertEqual(result["attempts"], 1)
            self.assertEqual(result["busy_conflicts"], 0)
            self.assertEqual(d21._plan_state(writer), "b")
        finally:
            d21._close_quietly(holder)
            d21._close_quietly(writer)
            d21._cleanup_handle(handle)

    def test_guarded_item_update_stale_duplicate_resurrection_and_midfailure(self) -> None:
        ws, _contexts = self.make_ws()
        handle = d19._create_wal_case(ws, "item21")
        self.addCleanup(lambda: d21._cleanup_handle(handle))
        writer = d21._open_bound_writer(handle)
        try:
            d21._guarded_apply_generation_b(handle, writer, max_attempts=1)
            self.assertEqual(d21._plan_state(writer), "b")
            with self.assertRaises(d21.StaleWriteConflictError):
                d21._guarded_item_update(
                    handle, writer, 0, 1, expected_version=1, new_version=2
                )
            with self.assertRaises(d21.DuplicateWriteError):
                d21._guarded_item_update(
                    handle, writer, 0, 1, expected_version=2, new_version=2
                )
            with self.assertRaises(d21.DeletedResurrectionError):
                d21._guarded_item_update(
                    handle, writer, 0, 7, expected_version=1, new_version=2
                )
            with self.assertRaises(d21.ConflictValidationError):
                d21._guarded_item_update(
                    handle,
                    writer,
                    0,
                    7,
                    expected_version=1,
                    expected_state="deleted",
                    new_version=2,
                )
            metrics = d21._guard_snapshot_metrics(writer)
            self.assertEqual(metrics["active"], 66)
            self.assertEqual(metrics["deleted"], 6)
            self.assertEqual(metrics["tombstones"], 6)
            self.assertEqual(metrics["fts_rows"], 66)
            self.assertTrue(metrics["item7_all_deleted_v2"])
            self.assertTrue(metrics["tombstone_exact_no_dup"])
        finally:
            d21._close_quietly(writer)
            d21._cleanup_handle(handle)
        # Mid-transaction item update failure rolls back without half write.
        handle2 = d19._create_wal_case(ws, "itemmid21")
        self.addCleanup(lambda: d21._cleanup_handle(handle2))
        writer2 = d21._open_bound_writer(handle2)
        try:
            scope0 = mt.SCOPES[0]
            key0 = (scope0[0], scope0[1], 1)

            def fail_mid(stage: str) -> None:
                if stage == "after_item_update":
                    raise d21.ConflictSafetyError("injected mid failure")

            with self.assertRaises(d21.ConflictSafetyError):
                d21._guarded_item_update(
                    handle2,
                    writer2,
                    0,
                    1,
                    expected_version=1,
                    new_version=2,
                    new_payload=mt._payload(scope0, 1, 2),
                    new_search_text=d21.d19.TRUSTED_SEARCH_TEXTS[key0],
                    fault_hook=fail_mid,
                )
            self.assertFalse(writer2.in_transaction)
            metrics_a = d21._guard_snapshot_metrics(writer2)
            self.assertEqual(metrics_a["active"], 72)
            self.assertEqual(metrics_a["deleted"], 0)
            self.assertEqual(metrics_a["tombstones"], 0)
            self.assertEqual(metrics_a["fts_rows"], 72)
            self.assertEqual(metrics_a["item1_s0_version"], 1)
            self.assertFalse(metrics_a["item1_s0_payload_ok"])
            self.assertFalse(metrics_a["item1_s0_search_ok"])
            self.assertEqual(metrics_a["match_item7_s0"], 1)
            self.assertEqual(metrics_a["match_revised_s0"], 0)
            result = d21._guarded_item_update(
                handle2,
                writer2,
                0,
                1,
                expected_version=1,
                new_version=2,
                new_payload=mt._payload(scope0, 1, 2),
                new_search_text=d21.d19.TRUSTED_SEARCH_TEXTS[key0],
            )
            self.assertTrue(result["updated"])
            self.assertEqual(result["version"], 2)
            row = writer2.execute(
                "SELECT version,payload,search_text,state FROM items "
                "WHERE owner_id=? AND character_id=? AND item_id=1",
                scope0,
            ).fetchone()
            self.assertEqual(row[0], 2)
            self.assertEqual(row[1], mt._payload(scope0, 1, 2))
            self.assertEqual(row[2], d21.d19.TRUSTED_SEARCH_TEXTS[key0])
            self.assertEqual(row[3], "active")
            fts_match = writer2.execute(
                "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
                "AND items_fts MATCH ?",
                (scope0[0], scope0[1], "revisedtoken"),
            ).fetchone()[0]
            self.assertEqual(fts_match, 1)
        finally:
            d21._close_quietly(writer2)
            d21._cleanup_handle(handle2)

    def test_final_expected_verification_versions_scopes_tombstones_fts_reopen(self) -> None:
        ws, contexts = self.make_ws()
        source_sha = d19._hash_regular(ws.source_path)
        baseline_hashes = d19._baseline_hashes(contexts)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        handle = d19._create_wal_case(ws, "final21")
        self.addCleanup(lambda: d21._cleanup_handle(handle))
        writer = d21._open_bound_writer(handle)
        try:
            d21._guarded_apply_generation_b(handle, writer, max_attempts=1)
        finally:
            d21._close_quietly(writer)
        ok, metrics = d21._final_verify_b(ws, contexts, handle, "d21-test-final")
        self.assertTrue(ok)
        self.assertEqual(metrics["snap"], metrics["reopened"])
        expected = {
            "active": 66,
            "deleted": 6,
            "tombstones": 6,
            "fts_rows": 66,
            "item1_s0_version": 2,
            "item1_s0_payload_ok": True,
            "item1_s0_search_ok": True,
            "item1_s0_state_ok": True,
            "item1_s1_version": 1,
            "item2_s0_version": 1,
            "item2_s1_version": 2,
            "item2_s1_payload_ok": True,
            "item7_all_deleted_v2": True,
            "tombstone_exact_no_dup": True,
            "match_revised_s0": 1,
            "match_item7_s0": 0,
            "match_item7_s1": 0,
            "match_active1_s0": 1,
            "match_active2_s1": 1,
        }
        self.assertEqual(metrics["snap"], expected)
        self.assertEqual(d19._hash_regular(ws.source_path), source_sha)
        self.assertEqual(d19._baseline_hashes(contexts), baseline_hashes)
        self.assertEqual(d19._hash_regular(sentinel), sentinel_sha)
        self.assertTrue(d21._cleanup_handle(handle))

    def test_post_busy_competitor_conflict_scenario(self) -> None:
        result = d21._scenario_competitor_conflict()
        self.assertTrue(result["passed"], result["checks"])
        self.assertTrue(all(result["checks"].values()))
        summary = result["summary"]
        self.assertEqual(summary["busy_callbacks"], 2)
        self.assertEqual(summary["competitor_update_rejections"], 1)
        self.assertEqual(summary["competitor_delete_rejections"], 1)
        self.assertEqual(summary["competitor_update_version"], 2)
        self.assertEqual(summary["competitor_delete_tombstones"], 6)
        self.assertEqual(summary["competitor_update_fts_rows"], 72)
        self.assertEqual(summary["competitor_delete_fts_rows"], 66)
        self.assert_redacted(result)

    def test_guarded_item_update_rejects_tombstone_fts_mismatch_bounds_and_no_echo(self) -> None:
        ws, _contexts = self.make_ws()
        scope0 = mt.SCOPES[0]
        # Active row with orphan deletion tombstone rejected under transaction.
        ledger_handle = d19._create_wal_case(ws, "badledger")
        ledger_writer = d21._open_bound_writer(ledger_handle)
        try:
            ledger_writer.execute("BEGIN IMMEDIATE")
            ledger_writer.execute(
                "INSERT INTO deletions(owner_id,character_id,item_id,deleted_at,operation_id) "
                "VALUES(?,?,?,?,?)",
                (scope0[0], scope0[1], 1, mt._updated_at(0, 1), "orphan-tombstone"),
            )
            ledger_writer.execute("COMMIT")
            with self.assertRaises(d21.DeletedResurrectionError):
                d21._guarded_item_update(
                    ledger_handle, ledger_writer, 0, 1, expected_version=1, new_version=2
                )
            self.assertFalse(ledger_writer.in_transaction)
            row = ledger_writer.execute(
                "SELECT version,payload,search_text,state FROM items WHERE owner_id=? AND character_id=? AND item_id=1",
                scope0,
            ).fetchone()
            self.assertEqual(row[0], 1)
            self.assertEqual(row[1], mt._payload(scope0, 1, 1))
            self.assertEqual(row[2], mt._search_text(0, 1, mt._kind(1)))
            self.assertEqual(row[3], "active")
            fts_row = ledger_writer.execute(
                "SELECT token_text FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=1",
                scope0,
            ).fetchone()
            self.assertEqual(fts_row[0], mt._search_text(0, 1, mt._kind(1)))
            tomb_count = ledger_writer.execute(
                "SELECT COUNT(*) FROM deletions WHERE owner_id=? AND character_id=? AND item_id=1",
                scope0,
            ).fetchone()[0]
            self.assertEqual(tomb_count, 1)
        finally:
            d21._close_quietly(ledger_writer)
            d21._cleanup_handle(ledger_handle)
        # Missing or mismatched FTS row with active item rejected, never silently repaired.
        for suffix, sql in (
            ("badftsmissing", "DELETE FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=1"),
            ("badftswrong", "UPDATE items_fts SET token_text='wrongtoken' WHERE owner_id=? AND character_id=? AND item_id=1"),
        ):
            fts_handle = d19._create_wal_case(ws, suffix)
            fts_writer = d21._open_bound_writer(fts_handle)
            try:
                fts_writer.execute("BEGIN IMMEDIATE")
                fts_writer.execute(sql, scope0)
                fts_writer.execute("COMMIT")
                with self.assertRaises(d21.ConflictSafetyError):
                    d21._guarded_item_update(
                        fts_handle, fts_writer, 0, 1, expected_version=1, new_version=2
                    )
                self.assertFalse(fts_writer.in_transaction)
                row = fts_writer.execute(
                    "SELECT version,search_text,state FROM items WHERE owner_id=? AND character_id=? AND item_id=1",
                    scope0,
                ).fetchone()
                self.assertEqual(row[0], 1)
                self.assertEqual(row[1], mt._search_text(0, 1, mt._kind(1)))
                self.assertEqual(row[2], "active")
                if suffix == "badftsmissing":
                    self.assertEqual(
                        fts_writer.execute(
                            "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=1",
                            scope0,
                        ).fetchone()[0],
                        0,
                    )
                else:
                    self.assertEqual(
                        fts_writer.execute(
                            "SELECT token_text FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=1",
                            scope0,
                        ).fetchone()[0],
                        "wrongtoken",
                    )
            finally:
                d21._close_quietly(fts_writer)
                d21._cleanup_handle(fts_handle)
        # Integer bounds validation no raw echo/no transaction, and mid-write
        # failure after FTS update rolls back both row and FTS without raw values.
        handle = d19._create_wal_case(ws, "bounds21")
        writer = d21._open_bound_writer(handle)
        try:
            for expected_v, new_v in (
                (1, 2**63),
                (2**63, 2),
                (1, 10**30),
            ):
                with self.assertRaises(d21.ConflictValidationError) as ctx:
                    d21._guarded_item_update(
                        handle, writer, 0, 1, expected_version=expected_v, new_version=new_v
                    )
                self.assertEqual(str(ctx.exception), "invalid version")
                self.assertFalse(writer.in_transaction)
            key0 = (scope0[0], scope0[1], 1)
            new_search = d21.d19.TRUSTED_SEARCH_TEXTS[key0]

            def fail_after_fts(stage: str) -> None:
                if stage == "after_fts_update":
                    raise RuntimeError("secret /private/path 987654321")

            with self.assertRaises(d21.ConflictSafetyError) as ctx:
                d21._guarded_item_update(
                    handle,
                    writer,
                    0,
                    1,
                    expected_version=1,
                    new_version=2,
                    new_payload=mt._payload(scope0, 1, 2),
                    new_search_text=new_search,
                    fault_hook=fail_after_fts,
                )
            err_text = str(ctx.exception)
            for token in ("secret", "/", "987654321", "private"):
                self.assertNotIn(token, err_text)
            self.assertFalse(writer.in_transaction)
            row = writer.execute(
                "SELECT version,payload,search_text,state FROM items WHERE owner_id=? AND character_id=? AND item_id=1",
                scope0,
            ).fetchone()
            self.assertEqual(row[0], 1)
            self.assertEqual(row[1], mt._payload(scope0, 1, 1))
            self.assertEqual(row[2], mt._search_text(0, 1, mt._kind(1)))
            self.assertEqual(row[3], "active")
            fts_token = writer.execute(
                "SELECT token_text FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=1",
                scope0,
            ).fetchone()[0]
            self.assertEqual(fts_token, mt._search_text(0, 1, mt._kind(1)))
            self.assertEqual(
                writer.execute(
                    "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? AND items_fts MATCH ?",
                    (scope0[0], scope0[1], "revisedtoken"),
                ).fetchone()[0],
                0,
            )
            writer.execute("BEGIN IMMEDIATE")
            writer.execute("ROLLBACK")
            updated = d21._guarded_item_update(
                handle,
                writer,
                0,
                1,
                expected_version=1,
                new_version=2,
                new_payload=mt._payload(scope0, 1, 2),
                new_search_text=new_search,
            )
            self.assertTrue(updated["updated"])
            self.assertEqual(
                writer.execute(
                    "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? AND items_fts MATCH ?",
                    (scope0[0], scope0[1], "revisedtoken"),
                ).fetchone()[0],
                1,
            )
        finally:
            d21._close_quietly(writer)
            d21._cleanup_handle(handle)

    def test_drill_tracks_only_owned_workspaces_with_unrelated_sentinel(self) -> None:
        sentinel_ws = lc.Workspace.create()
        self.addCleanup(lambda: sentinel_ws.cleanup() if os.path.lexists(sentinel_ws.root) else None)
        sentinel_file = sentinel_ws.work_root / "unrelated-sentinel.bin"
        sentinel_file.write_bytes(b"outside-d21-sentinel")
        sentinel_sha = cd.sha256_file(sentinel_file)
        report = d21.run_wal_conflict_retry_drill()
        d21.validate_wal_conflict_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["cleanup"]["workspace_removed"])
        self.assertTrue(sentinel_ws.root.is_dir())
        self.assertEqual(cd.sha256_file(sentinel_file), sentinel_sha)
        leaked: list[lc.Workspace] = []
        def leak_scenario(owned_workspaces=None):
            ws = lc.Workspace.create()
            if owned_workspaces is not None:
                owned_workspaces.append(ws.root)
            leaked.append(ws)
            raise RuntimeError("boom /private/path")
        def raise_scenario(owned_workspaces=None):
            raise RuntimeError("boom2")
        try:
            with mock.patch.object(d21, "_scenario_codes", leak_scenario), mock.patch.object(
                d21, "_scenario_guarded_retry", raise_scenario
            ), mock.patch.object(
                d21, "_scenario_budget_cancel_midfailure", raise_scenario
            ), mock.patch.object(
                d21, "_scenario_competitor_conflict", raise_scenario
            ):
                failed = d21.run_wal_conflict_retry_drill()
            self.assertEqual(failed["status"], "failed")
            self.assertFalse(failed["cleanup"]["workspace_removed"])
            self.assertEqual(len(leaked), 1)
            d21.validate_wal_conflict_report(failed)
            self.assertEqual(cd.sha256_file(sentinel_file), sentinel_sha)
            leaked[0].cleanup()
            leaked.clear()
            def cleaned_fail(owned_workspaces=None):
                ws = lc.Workspace.create()
                if owned_workspaces is not None:
                    owned_workspaces.append(ws.root)
                ws.cleanup()
                raise RuntimeError("boom3")
            with mock.patch.object(d21, "_scenario_codes", cleaned_fail), mock.patch.object(
                d21, "_scenario_guarded_retry", raise_scenario
            ), mock.patch.object(
                d21, "_scenario_budget_cancel_midfailure", raise_scenario
            ), mock.patch.object(
                d21, "_scenario_competitor_conflict", raise_scenario
            ):
                failed2 = d21.run_wal_conflict_retry_drill()
            self.assertEqual(failed2["status"], "failed")
            self.assertTrue(failed2["cleanup"]["workspace_removed"])
            d21.validate_wal_conflict_report(failed2)
            self.assertEqual(cd.sha256_file(sentinel_file), sentinel_sha)
            self.assertTrue(sentinel_ws.root.is_dir())
        finally:
            for ws in leaked:
                if os.path.lexists(ws.root):
                    ws.cleanup()

    def test_report_validator_and_redaction(self) -> None:
        report = d21.run_wal_conflict_retry_drill()
        d21.validate_wal_conflict_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["cleanup"]["workspace_removed"])
        self.assert_redacted(report)
        failure = d21._failure_report(RuntimeError("secret /path"))
        d21.validate_wal_conflict_report(failure)
        self.assert_redacted(failure)
        for mutation in (
            lambda r: r.update({"status": "failed"}),
            lambda r: r.update({"format": "bad/format"}),
            lambda r: r.update({"duration_ms": -1}),
            lambda r: r["scenarios"][d21.SCENARIO_NAMES[0]].update({"passed": False}),
            lambda r: r["scenarios"][d21.SCENARIO_NAMES[0]]["checks"].update(
                {d21.SCENARIO_CHECKS[d21.SCENARIO_NAMES[0]][0]: 1}
            ),
            lambda r: r["scenarios"][d21.SCENARIO_NAMES[0]]["summary"].update(
                {d21.SCENARIO_SUMMARY_KEYS[d21.SCENARIO_NAMES[0]][0]: -1}
            ),
            lambda r: r["scenarios"][d21.SCENARIO_NAMES[0]]["summary"].update(
                {d21.SCENARIO_SUMMARY_KEYS[d21.SCENARIO_NAMES[0]][0]: "raw/word"}
            ),
            lambda r: r["cleanup"].update({"workspace_removed": False}),
            lambda r: r["limits"].append("bad_limit"),
            lambda r: r["limits"].pop(),
            lambda r: r["scenarios"]["busy_writer_and_snapshot_upgrade_codes"]["summary"].update({"lock_busy_code": 0}),
            lambda r: r["scenarios"]["busy_writer_and_snapshot_upgrade_codes"]["summary"].update({"snapshot_code": 5}),
            lambda r: r["scenarios"]["busy_writer_and_snapshot_upgrade_codes"]["summary"].update({"lock_busy_code": True}),
            lambda r: r["scenarios"]["busy_writer_and_snapshot_upgrade_codes"]["summary"].update({"lock_elapsed_ms": 10}),
            lambda r: r["scenarios"]["guarded_retry_success_stale_duplicate_and_resurrection"]["summary"].update({"retry_attempts": 1}),
            lambda r: r["scenarios"]["guarded_retry_success_stale_duplicate_and_resurrection"]["summary"].update({"lock_busy_code": 517}),
            lambda r: r["scenarios"]["retry_budget_cancel_midfailure_and_final_integrity"]["summary"].update({"midfailure_rollback_ok": True}),
            lambda r: r["scenarios"]["retry_budget_cancel_midfailure_and_final_integrity"]["summary"].update({"budget_exhausted_attempts": 1}),
            lambda r: r["scenarios"]["post_busy_competitor_conflict_reread"]["summary"].update({"busy_callbacks": 1}),
            lambda r: r["scenarios"]["post_busy_competitor_conflict_reread"]["summary"].update({"competitor_delete_tombstones": 5}),
            lambda r: r["scenarios"]["post_busy_competitor_conflict_reread"]["summary"].update({"competitor_update_fts_rows": 66}),
        ):
            mutated = copy.deepcopy(report)
            mutation(mutated)
            with self.assertRaises(d21.ConflictValidationError):
                d21.validate_wal_conflict_report(mutated)

    def test_cli_drill_json_cleanup_redaction_and_invalid_args(self) -> None:
        script = HERE / "wal_conflict_retry_drill.py"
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
        d21.validate_wal_conflict_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["cleanup"]["workspace_removed"])
        for name in d21.SCENARIO_NAMES:
            self.assertTrue(report["scenarios"][name]["passed"], name)
        self.assert_redacted(report)
        for argv in (
            ["bogus"],
            ["drill", "extra"],
            ["test", "--bad"],
            ["test", "--jso"],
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
            failure = json.loads(bad.stdout.decode("utf-8"))
            self.assertEqual(failure["status"], "failed")
            self.assertNotIn("bogus", bad.stdout.decode("utf-8"))
            self.assertNotIn("extra", bad.stdout.decode("utf-8"))
            self.assertNotIn("--jso", bad.stdout.decode("utf-8"))
            self.assertNotIn("/", bad.stdout.decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
