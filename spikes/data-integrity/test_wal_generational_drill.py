#!/usr/bin/env python3
"""D20 WAL 多读者分代快照与检查点推进测试。"""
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
import wal_generational_drill as d20  # noqa: E402


class WalGenerationalDrillTests(unittest.TestCase):
    def make_ws(self) -> tuple[lc.Workspace, dict]:
        ws, contexts = d20.create_generational_workspace()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        return ws, contexts

    def assert_redacted(self, value: dict, ws: lc.Workspace) -> None:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        for token in (
            "owner-alpha",
            "activeitem",
            "revisedtoken",
            "genctoken",
            "SELECT ",
            "sqlite",
            "/",
            "\\",
            str(ws.root),
        ):
            self.assertNotIn(token, text)

    def test_generation_contexts_and_wal_frame_binding(self) -> None:
        ws, contexts = self.make_ws()
        self.assertEqual(set(contexts), {"A", "B", "C"})
        self.assertEqual(
            contexts["C"]["fts_trusted"]["fts_expected"]["expected_index_count"], 66
        )
        self.assertEqual(
            contexts["C"]["fts_trusted"]["fts_expected"]["query_count"], 108
        )
        a17, a18 = d20._validate_generation(ws, ws.source_path, contexts, "A")
        b17, b18 = d20._validate_generation(ws, ws.source_path, contexts, "B")
        c17, c18 = d20._validate_generation(ws, ws.source_path, contexts, "C")
        self.assertEqual((a17["health"], a18["health"]), ("healthy", "healthy"))
        self.assertEqual((b17["health"], b18["health"]), ("inconsistent", "inconsistent"))
        self.assertEqual((c17["health"], c18["health"]), ("inconsistent", "inconsistent"))
        handle = d19._create_wal_case(ws, "frameparse")
        self.addCleanup(lambda: d20._cleanup_handle(handle))
        self.assertEqual(d20._read_wal_frames(handle)["frames"], 0)
        d20._apply_generation_b(handle)
        frames_b = d20._read_wal_frames(handle)["frames"]
        self.assertGreater(frames_b, 0)
        d20._apply_generation_c(handle)
        frames_c = d20._read_wal_frames(handle)["frames"]
        self.assertGreater(frames_c, frames_b)
        info = d20._read_wal_frames(handle)
        self.assertGreater(info["bytes"], 0)
        self.assertIn(info["page_size"], (4096, 8192, 16384, 65536))
        with self.assertRaises(d20.GenValidationError):
            d20._read_wal_frames(handle["case_path"])
        with self.assertRaises(d20.GenValidationError):
            d20._apply_generation_b(ws.source_path)
        with self.assertRaises(d20.GenValidationError):
            d20._passive_checkpoint(ws.source_path)
        with self.assertRaises(d20.GenValidationError):
            d20._truncate_checkpoint(ws.source_path)
        with self.assertRaises(d20.GenValidationError):
            d20._set_autocheckpoint(ws.source_path, 1)
        self.assertTrue(d20._cleanup_handle(handle))

    def test_generational_views_and_ordered_checkpoint_progression(self) -> None:
        result = d20._scenario_ordered()
        self.assertTrue(result["passed"], result["checks"])
        self.assertTrue(all(result["checks"].values()))
        summary = result["summary"]
        self.assertGreater(summary["total_wal_frames"], 0)
        self.assertGreater(summary["reader_b_boundary_frames"], 0)
        self.assertLess(
            summary["reader_b_boundary_frames"], summary["total_wal_frames"]
        )
        self.assertEqual(summary["passive_checkpointed_initial"], 0)
        self.assertEqual(
            summary["passive_checkpointed_after_a"],
            summary["reader_b_boundary_frames"],
        )
        self.assertEqual(
            summary["passive_checkpointed_after_b"], summary["total_wal_frames"]
        )
        self.assertEqual(summary["truncate_blocked_busy_count"], 3)
        self.assertEqual(summary["final_truncate_busy"], 0)
        self.assertEqual(summary["final_truncate_log"], 0)
        self.assertEqual(summary["final_truncate_checkpointed"], 0)
        self.assertEqual(summary["final_wal_frames"], 0)
        self.assertEqual(summary["c_active_rows"], 66)
        self.assertEqual(summary["c_deleted_rows"], 6)
        self.assertEqual(summary["c_tombstones"], 6)
        self.assertEqual(summary["c_fts_rows"], 66)
        self.assertEqual(summary["duplicate_tombstones"], 0)

    def test_out_of_order_release_cannot_cross_older_reader(self) -> None:
        result = d20._scenario_out_of_order()
        self.assertTrue(result["passed"], result["checks"])
        summary = result["summary"]
        self.assertGreater(summary["total_wal_frames"], 0)
        self.assertEqual(summary["passive_initial"], 0)
        self.assertEqual(summary["passive_after_release_newer"], 0)
        self.assertEqual(
            summary["passive_after_release_older"], summary["total_wal_frames"]
        )
        self.assertEqual(summary["truncate_blocked_busy_count"], 3)
        self.assertEqual(summary["final_truncate_busy"], 0)
        self.assertEqual(summary["final_wal_frames"], 0)
        self.assertEqual(summary["c_active_rows"], 66)
        self.assertEqual(summary["c_deleted_rows"], 6)
        self.assertEqual(summary["c_tombstones"], 6)
        self.assertEqual(summary["c_fts_rows"], 66)
        self.assertEqual(summary["duplicate_tombstones"], 0)

    def test_autocheckpoint_off_on_real_effects_and_readonly_evidence(self) -> None:
        # Auto-checkpoint scenario must not call manual checkpoint helpers.
        with mock.patch.object(
            d20, "_passive_checkpoint", side_effect=AssertionError("manual")
        ), mock.patch.object(
            d20, "_truncate_checkpoint", side_effect=AssertionError("manual")
        ):
            result = d20._scenario_autocheckpoint()
        self.assertTrue(result["passed"], result["checks"])
        summary = result["summary"]
        self.assertIs(summary["auto_off_main_changed"], False)
        self.assertIs(summary["auto_on_main_changed"], True)
        self.assertGreater(summary["auto_off_wal_frames"], 0)
        self.assertGreaterEqual(
            summary["auto_on_wal_frames"], 0
        )
        self.assertLessEqual(
            summary["auto_on_wal_frames"], summary["auto_off_wal_frames"]
        )
        self.assertEqual(summary["auto_off_immutable_active"], 72)
        self.assertEqual(summary["auto_on_immutable_active"], 66)
        self.assertEqual(summary["auto_off_immutable_deleted"], 0)
        self.assertEqual(summary["auto_on_immutable_deleted"], 6)
        self.assertEqual(summary["auto_off_normal_active"], 66)
        self.assertEqual(summary["auto_on_normal_active"], 66)

    def test_bound_write_checkpoint_handle_rejects_bare_path_and_alias(self) -> None:
        ws, contexts = self.make_ws()
        handle = d19._create_wal_case(ws, "bind20")
        self.addCleanup(lambda: d20._cleanup_handle(handle))
        source_sha = d19._hash_regular(ws.source_path)
        main_sha = d19._hash_regular(handle["case_path"])
        wal = Path(str(handle["case_path"]) + "-wal")
        wal_sha = d19._hash_regular(wal)
        for call in (
            lambda: d20._apply_generation_b(handle["case_path"]),
            lambda: d20._apply_generation_c(handle["case_path"]),
            lambda: d20._passive_checkpoint(handle["case_path"]),
            lambda: d20._truncate_checkpoint(handle["case_path"]),
            lambda: d20._read_wal_frames(handle["case_path"]),
            lambda: d20._set_autocheckpoint(handle["case_path"], 1),
            lambda: d20._open_readonly(handle["case_path"]),
        ):
            with self.assertRaises(d20.GenCheckpointError):
                call()
        bad = dict(handle)
        bad["case_path"] = ws.source_path
        with self.assertRaises(d20.GenCheckpointError):
            d20._apply_generation_b(bad)
        with self.assertRaises(d20.GenCheckpointError):
            d20._passive_checkpoint(bad)
        for threshold in (-1, True, 1001, "1"):
            with self.assertRaises(d20.GenCheckpointError):
                d20._set_autocheckpoint(handle, threshold)
        self.assertEqual(d20._set_autocheckpoint(handle, 0), 0)
        # WAL symlink alias replacement rejected without data change.
        wal_backup = ws.work_root / "wal-backup"
        os.rename(wal, wal_backup)
        try:
            os.symlink(str(wal_backup), wal)
            with self.assertRaises(d20.GenCheckpointError):
                d20._passive_checkpoint(handle)
            self.assertEqual(d19._hash_regular(wal_backup), wal_sha)
            self.assertEqual(d19._hash_regular(handle["case_path"]), main_sha)
        finally:
            if os.path.lexists(wal):
                os.unlink(wal)
            os.rename(wal_backup, wal)
        self.assertEqual(d19._hash_regular(handle["case_path"]), main_sha)
        self.assertEqual(d19._hash_regular(wal), wal_sha)
        self.assertEqual(d19._hash_regular(ws.source_path), source_sha)
        self.assertTrue(d20._cleanup_handle(handle))

    def test_interruption_retry_and_collision_safe_cleanup(self) -> None:
        ws, _contexts = self.make_ws()
        handle = d19._create_wal_case(ws, "interrupt20")
        self.addCleanup(lambda: d20._cleanup_handle(handle))
        d20._apply_generation_b(handle)
        reader = d20._open_readonly(handle)
        try:
            reader.execute("BEGIN")
            self.assertEqual(
                reader.execute(
                    "SELECT COUNT(*) FROM items WHERE state='active'"
                ).fetchone()[0],
                66,
            )
            before = d19._hash_regular(handle["case_path"])
            frames = d20._read_wal_frames(handle)["frames"]

            def interrupt_hook(stage: str) -> None:
                if stage == "before_checkpoint":
                    raise KeyboardInterrupt()

            with self.assertRaises(KeyboardInterrupt):
                d20._passive_checkpoint(handle, fault_hook=interrupt_hook)
            self.assertEqual(d19._hash_regular(handle["case_path"]), before)
            self.assertEqual(d20._read_wal_frames(handle)["frames"], frames)
            result = d20._passive_checkpoint(handle)
            self.assertEqual(result["busy"], 0)
            self.assertEqual(result["log"], frames)
            self.assertEqual(result["checkpointed"], frames)
            self.assertEqual(result["wal_frames"], frames)
            reader.close()
            reader = None
        finally:
            if reader is not None:
                d20._close_quietly(reader)
        # Collision sentinel protects cleanup; retry after removing it succeeds.
        sentinel = handle["case_dir"] / "unrecognized-sentinel"
        sentinel.write_bytes(b"keep")
        self.assertFalse(d20._cleanup_handle(handle))
        self.assertTrue(sentinel.exists())
        self.assertTrue(handle["case_dir"].exists())
        sentinel.unlink()
        self.assertTrue(d20._cleanup_handle(handle))
        self.assertFalse(os.path.lexists(handle["case_dir"]))

    def test_bound_writes_leave_source_baselines_and_sentinel_untouched(self) -> None:
        ws, contexts = self.make_ws()
        source_sha = d19._hash_regular(ws.source_path)
        baseline_hashes = d19._baseline_hashes(contexts)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        handle = d19._create_wal_case(ws, "protect20")
        self.addCleanup(lambda: d20._cleanup_handle(handle))
        d20._apply_generation_b(handle)
        d20._apply_generation_c(handle)
        self.assertEqual(d19._hash_regular(ws.source_path), source_sha)
        self.assertEqual(d19._baseline_hashes(contexts), baseline_hashes)
        self.assertEqual(d19._hash_regular(sentinel), sentinel_sha)
        cold = d19._create_cold_wal_copy(ws, "cold20")
        self.addCleanup(lambda: d20._cleanup_handle(cold))
        cold_sha = d19._hash_regular(cold["case_path"])
        for call in (
            lambda: d20._apply_generation_b(cold),
            lambda: d20._passive_checkpoint(cold),
            lambda: d20._read_wal_frames(cold),
        ):
            with self.assertRaises(d20.GenCheckpointError):
                call()
        self.assertEqual(d19._hash_regular(cold["case_path"]), cold_sha)
        self.assertTrue(d20._cleanup_handle(handle))
        self.assertTrue(d20._cleanup_handle(cold))
        self.assertEqual(d19._hash_regular(ws.source_path), source_sha)
        self.assertEqual(d19._baseline_hashes(contexts), baseline_hashes)
        self.assertEqual(d19._hash_regular(sentinel), sentinel_sha)

    def test_generation_order_rollback_midfailure_interrupt_and_retry(self) -> None:
        ws, _contexts = self.make_ws()
        handle = d19._create_wal_case(ws, "order20")
        self.addCleanup(lambda: d20._cleanup_handle(handle))
        case_path = handle["case_path"]

        def probe_lock() -> None:
            uri = case_path.as_uri() + "?mode=rw"
            conn = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=0.25)
            try:
                conn.execute("PRAGMA busy_timeout=250")
                conn.execute("BEGIN IMMEDIATE")
                conn.execute("ROLLBACK")
            finally:
                conn.close()

        def metrics() -> dict:
            conn = d20._open_readonly(handle)
            try:
                row = conn.execute(
                    "SELECT "
                    "(SELECT COUNT(*) FROM items WHERE state='active'),"
                    "(SELECT COUNT(*) FROM items WHERE state='deleted'),"
                    "(SELECT COUNT(*) FROM deletions),"
                    "(SELECT COUNT(*) FROM items_fts),"
                    "(SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=1),"
                    "(SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=2),"
                    "(SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=3),"
                    "(SELECT COUNT(*) FROM items WHERE item_id=7 AND state='deleted'),"
                    "(SELECT COUNT(*) FROM items_fts WHERE items_fts MATCH 'revisedtoken'),"
                    "(SELECT COUNT(*) FROM items_fts WHERE items_fts MATCH 'genctoken')",
                    mt.SCOPES[0] + mt.SCOPES[1] + mt.SCOPES[2],
                ).fetchone()
                return dict(zip(
                    ("active","deleted","tombstones","fts_rows","v1","v2","v3","item7_deleted","revised","genc"),
                    row,
                ))
            finally:
                conn.close()

        state_a = metrics()
        self.assertEqual(state_a, {"active":72,"deleted":0,"tombstones":0,"fts_rows":72,"v1":1,"v2":1,"v3":1,"item7_deleted":0,"revised":0,"genc":0})
        # C cannot jump directly from A; no write/lock remains.
        with self.assertRaises(d20.GenSafetyError):
            d20._apply_generation_c(handle)
        self.assertEqual(metrics(), state_a)
        self.assertFalse(handle["keeper"].in_transaction)
        probe_lock()
        # Mid-transaction B failure rolls back with no half write/no lock.
        def fail_b(stage: str) -> None:
            if stage == "after_item_update":
                raise d20.GenSafetyError("injected b failure")

        with self.assertRaises(d20.GenSafetyError):
            d20._apply_generation_b(handle, fault_hook=fail_b)
        self.assertEqual(metrics(), state_a)
        self.assertFalse(handle["keeper"].in_transaction)
        probe_lock()
        d20._apply_generation_b(handle)
        state_b = metrics()
        self.assertEqual(state_b, {"active":66,"deleted":6,"tombstones":6,"fts_rows":66,"v1":2,"v2":2,"v3":1,"item7_deleted":6,"revised":1,"genc":0})
        # Duplicate B rejected without changing committed B.
        with self.assertRaises(d20.GenSafetyError):
            d20._apply_generation_b(handle)
        self.assertEqual(metrics(), state_b)
        # Mid-transaction C exception sanitized/rolled back; no raw values.
        def fail_c(stage: str) -> None:
            if stage == "after_item_update":
                raise RuntimeError("secret /private/path 987654321")

        with self.assertRaises(d20.GenSafetyError) as ctx:
            d20._apply_generation_c(handle, fault_hook=fail_c)
        self.assertNotIn("secret", str(ctx.exception))
        self.assertNotIn("987654321", str(ctx.exception))
        self.assertNotIn("/", str(ctx.exception))
        self.assertEqual(metrics(), state_b)
        self.assertFalse(handle["keeper"].in_transaction)
        probe_lock()
        # KeyboardInterrupt mid-C rolls back and remains retryable.
        def interrupt_c(stage: str) -> None:
            if stage == "after_fts_update":
                raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            d20._apply_generation_c(handle, fault_hook=interrupt_c)
        self.assertEqual(metrics(), state_b)
        self.assertFalse(handle["keeper"].in_transaction)
        probe_lock()
        d20._apply_generation_c(handle)
        state_c = metrics()
        self.assertEqual(state_c, {"active":66,"deleted":6,"tombstones":6,"fts_rows":66,"v1":3,"v2":3,"v3":2,"item7_deleted":6,"revised":1,"genc":3})
        with self.assertRaises(d20.GenSafetyError):
            d20._apply_generation_c(handle)
        self.assertEqual(metrics(), state_c)
        self.assertTrue(d20._cleanup_handle(handle))

    def test_report_validator_strict_summary_types_values_and_fixed_limits(self) -> None:
        report = d20.run_wal_generational_drill()
        d20.validate_generational_report(report)
        ordered_name = "generational_views_and_ordered_checkpoint"
        out_name = "out_of_order_reader_release_guard"
        auto_name = "autocheckpoint_off_on_contrast"
        mutations = [
            lambda r: r["scenarios"][ordered_name]["summary"].update({"total_wal_frames": 0}),
            lambda r: r["scenarios"][ordered_name]["summary"].update({"reader_b_boundary_frames": r["scenarios"][ordered_name]["summary"]["total_wal_frames"]}),
            lambda r: r["scenarios"][ordered_name]["summary"].update({"passive_checkpointed_after_a": 0}),
            lambda r: r["scenarios"][ordered_name]["summary"].update({"truncate_blocked_busy_count": 2}),
            lambda r: r["scenarios"][ordered_name]["summary"].update({"final_truncate_busy": 1}),
            lambda r: r["scenarios"][ordered_name]["summary"].update({"c_active_rows": 65}),
            lambda r: r["scenarios"][ordered_name]["summary"].update({"duplicate_tombstones": 1}),
            lambda r: r["scenarios"][out_name]["summary"].update({"passive_after_release_newer": 1}),
            lambda r: r["scenarios"][out_name]["summary"].update({"passive_after_release_older": 0}),
            lambda r: r["scenarios"][auto_name]["summary"].update({"auto_off_main_changed": True, "auto_on_main_changed": False}),
            lambda r: r["scenarios"][auto_name]["summary"].update({"auto_off_main_changed": 0}),
            lambda r: r["scenarios"][auto_name]["summary"].update({"auto_on_main_changed": 1}),
            lambda r: r["scenarios"][auto_name]["summary"].update({"auto_off_immutable_active": 66, "auto_on_immutable_active": 72}),
            lambda r: r["scenarios"][auto_name]["summary"].update({"auto_off_wal_frames": 0}),
            lambda r: r["scenarios"][auto_name]["summary"].update({"auto_on_wal_frames": 999}),
            lambda r: r["limits"].pop(),
            lambda r: r["limits"].append("extra_limit"),
        ]
        for mutation in mutations:
            mutated = copy.deepcopy(report)
            mutation(mutated)
            with self.assertRaises(d20.GenValidationError):
                d20.validate_generational_report(mutated)
        failure = d20._failure_report(RuntimeError("secret /path"))
        d20.validate_generational_report(failure)
        self.assert_redacted(failure, type("W", (), {"root": Path("/no-such-d20-root")})())

    def test_drill_tracks_only_owned_workspaces_with_unrelated_sentinel(self) -> None:
        sentinel_ws = lc.Workspace.create()
        self.addCleanup(lambda: sentinel_ws.cleanup() if os.path.lexists(sentinel_ws.root) else None)
        sentinel_file = sentinel_ws.work_root / "unrelated-sentinel.bin"
        sentinel_file.write_bytes(b"outside-sentinel")
        sentinel_sha = cd.sha256_file(sentinel_file)
        report = d20.run_wal_generational_drill()
        d20.validate_generational_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["cleanup"]["workspace_removed"])
        self.assertTrue(sentinel_ws.root.is_dir())
        self.assertEqual(cd.sha256_file(sentinel_file), sentinel_sha)
        # Exception path: a leaked owned workspace makes cleanup false, while
        # the unrelated sentinel remains untouched and failure report validates.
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
            with mock.patch.object(d20, "_scenario_ordered", leak_scenario), mock.patch.object(
                d20, "_scenario_out_of_order", raise_scenario
            ), mock.patch.object(d20, "_scenario_autocheckpoint", raise_scenario):
                failed = d20.run_wal_generational_drill()
            self.assertEqual(failed["status"], "failed")
            self.assertFalse(failed["cleanup"]["workspace_removed"])
            self.assertEqual(len(leaked), 1)
            d20.validate_generational_report(failed)
            self.assertEqual(cd.sha256_file(sentinel_file), sentinel_sha)
            leaked[0].cleanup()
            leaked.clear()
            # Cleaned failure path tracks own workspace removal only, sentinel untouched.
            def cleaned_fail(owned_workspaces=None):
                ws = lc.Workspace.create()
                if owned_workspaces is not None:
                    owned_workspaces.append(ws.root)
                ws.cleanup()
                raise RuntimeError("boom3")
            with mock.patch.object(d20, "_scenario_ordered", cleaned_fail), mock.patch.object(
                d20, "_scenario_out_of_order", raise_scenario
            ), mock.patch.object(d20, "_scenario_autocheckpoint", raise_scenario):
                failed2 = d20.run_wal_generational_drill()
            self.assertEqual(failed2["status"], "failed")
            self.assertTrue(failed2["cleanup"]["workspace_removed"])
            d20.validate_generational_report(failed2)
            self.assertEqual(cd.sha256_file(sentinel_file), sentinel_sha)
            self.assertTrue(sentinel_ws.root.is_dir())
        finally:
            for ws in leaked:
                if os.path.lexists(ws.root):
                    ws.cleanup()

    def test_report_validator_and_redaction(self) -> None:
        report = d20.run_wal_generational_drill()
        d20.validate_generational_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["cleanup"]["workspace_removed"])
        ws = type("W", (), {"root": Path("/no-such-d20-root")})()
        self.assert_redacted(report, ws)
        failure = d20._failure_report(RuntimeError("secret /path"))
        d20.validate_generational_report(failure)
        for mutation in (
            lambda r: r.update({"status": "failed"}),
            lambda r: r.update({"format": "bad/format"}),
            lambda r: r.update({"duration_ms": -1}),
            lambda r: r["scenarios"][d20.SCENARIO_NAMES[0]].update({"passed": False}),
            lambda r: r["scenarios"][d20.SCENARIO_NAMES[0]]["checks"].update(
                {d20.SCENARIO_CHECKS[d20.SCENARIO_NAMES[0]][0]: 1}
            ),
            lambda r: r["scenarios"][d20.SCENARIO_NAMES[0]]["summary"].update(
                {d20.SCENARIO_SUMMARY_KEYS[d20.SCENARIO_NAMES[0]][0]: -1}
            ),
            lambda r: r["scenarios"][d20.SCENARIO_NAMES[0]]["summary"].update(
                {d20.SCENARIO_SUMMARY_KEYS[d20.SCENARIO_NAMES[0]][0]: "raw/word"}
            ),
            lambda r: r["cleanup"].update({"workspace_removed": False}),
            lambda r: r["limits"].append("bad_limit"),
        ):
            mutated = copy.deepcopy(report)
            mutation(mutated)
            with self.assertRaises(d20.GenValidationError):
                d20.validate_generational_report(mutated)

    def test_cli_drill_json_cleanup_redaction_and_invalid_args(self) -> None:
        script = HERE / "wal_generational_drill.py"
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
        d20.validate_generational_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["cleanup"]["workspace_removed"])
        for name in d20.SCENARIO_NAMES:
            self.assertTrue(report["scenarios"][name]["passed"], name)
        text = json.dumps(report, sort_keys=True)
        for token in (
            "owner-alpha",
            "activeitem",
            "revisedtoken",
            "genctoken",
            "SELECT ",
            "sqlite",
            "/",
            "\\",
        ):
            self.assertNotIn(token, text)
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
