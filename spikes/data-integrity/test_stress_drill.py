#!/usr/bin/env python3
"""D12 短时并发压力/资源观测测试：窗口进展、资源、失败/取消、空窗口与丢写拒绝。"""
from __future__ import annotations

import contextlib
import copy
import inspect
import io
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import stress_drill as d12  # noqa: E402


def short_config(**overrides):
    cfg = copy.deepcopy(d12.QUICK_CONFIG)
    cfg.update(
        {
            "duration_seconds": 0.3,
            "window_seconds": 0.1,
            "write_interval_seconds": 0.02,
            "read_interval_seconds": 0.005,
            "checkpoint_interval_seconds": 0.1,
            "batch_size": 2,
            "rows_per_scope": 40,
            "deleted_every": 7,
        }
    )
    cfg.update(overrides)
    return cfg


class StressDrillTests(unittest.TestCase):
    def make_ws(self) -> lc.Workspace:
        ws = lc.Workspace.create()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        return ws

    def assert_window_accounting(self, window: dict) -> None:
        cycles = window["read_cycles"]
        self.assertGreater(cycles, 0)
        self.assertEqual(
            window["base_cycle_queries"], 3 * cycles
        )
        self.assertEqual(
            window["queries"],
            window["handshake_queries"]
            + window["base_cycle_queries"]
            + window["delete_filter_queries"],
        )
        first = window["first_cycle"]
        last = window["last_cycle"]
        self.assertIsInstance(first, int)
        self.assertIsInstance(last, int)
        self.assertGreaterEqual(first, 1)
        self.assertEqual(last - first + 1, cycles)
        self.assertEqual(
            window["delete_filter_queries"],
            last // d12.DELETE_FILTER_EVERY_N_CYCLES
            - (first - 1) // d12.DELETE_FILTER_EVERY_N_CYCLES,
        )
        self.assertEqual(window["read_latency_ms"]["samples"], window["queries"])
        self.assertEqual(
            window["write_latency_ms"]["samples"], window["write_batches"]
        )

    def assert_total_accounting(self, report: dict) -> None:
        windows = report["windows"]
        totals = report["totals"]
        for key in (
            "read_cycles",
            "queries",
            "handshake_queries",
            "base_cycle_queries",
            "delete_filter_queries",
            "write_batches",
            "write_updates",
        ):
            self.assertEqual(
                totals[key], sum(window[key] for window in windows)
            )
        self.assertEqual(totals["handshake_queries"], 2)
        self.assertEqual(
            totals["base_cycle_queries"],
            d12.READ_QUERIES_PER_CYCLE * totals["read_cycles"],
        )
        self.assertEqual(
            totals["delete_filter_queries"],
            totals["read_cycles"] // d12.DELETE_FILTER_EVERY_N_CYCLES,
        )
        self.assertEqual(
            totals["queries"],
            totals["handshake_queries"]
            + totals["base_cycle_queries"]
            + totals["delete_filter_queries"],
        )
        self.assertEqual(
            totals["read_latency_ms"]["samples"], totals["queries"]
        )
        self.assertEqual(
            totals["write_latency_ms"]["samples"], totals["write_batches"]
        )

    def test_quick_drill_report_structure_invariants_and_cleanup(self) -> None:
        sentinel = lc.Workspace.create()
        self.addCleanup(
            lambda: sentinel.cleanup() if os.path.lexists(sentinel.root) else None
        )
        sentinel_manifest = cd.sha256_file(sentinel.root / lc.WORKSPACE_MANIFEST_NAME)
        report = d12.run_quick_drill()
        self.assertTrue(os.path.lexists(sentinel.root))
        self.assertEqual(
            cd.sha256_file(sentinel.root / lc.WORKSPACE_MANIFEST_NAME), sentinel_manifest
        )
        self.assertEqual(report["format"], d12.REPORT_FORMAT)
        self.assertEqual(report["format_version"], 1)
        self.assertEqual(report["scenario"], d12.QUICK_SCENARIO)
        self.assertEqual(report["mode"], "quick")
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["passed"])
        self.assertFalse(report["is_formal_1800s_long_soak"])
        self.assertFalse(report["formal_1800s_soak_completed"])
        self.assertFalse(report["interrupted"])
        self.assertTrue(report["synthetic_only"])
        quick_scenario = report["scenarios"][d12.QUICK_SCENARIO]
        self.assertTrue(quick_scenario["passed"])
        self.assertEqual(quick_scenario["mode"], "quick")
        self.assertFalse(quick_scenario["formal_1800s_soak_completed"])
        self.assertGreaterEqual(
            report["duration_seconds"], d12.QUICK_STRESS_DURATION_SECONDS
        )
        self.assertEqual(report["window_count"], 4)
        self.assertEqual(len(report["windows"]), 4)
        self.assertEqual(report["window_seconds"], d12.QUICK_STRESS_WINDOW_SECONDS)
        self.assertEqual(len(report["utc_started_at"]), 20)
        self.assertEqual(len(report["utc_ended_at"]), 20)
        self.assertIn("not_formal_1800s", " ".join(report["limits"]))
        handshake = report["handshake"]
        self.assertTrue(handshake["precommit_old_value_verified"])
        self.assertTrue(handshake["postcommit_new_value_verified"])
        self.assertTrue(handshake["precommit_read_done_before_commit"])
        self.assertTrue(handshake["postcommit_read_done_after_commit"])
        self.assertTrue(handshake["postcommit_read_started_after_commit"])
        self.assertEqual(handshake["precommit_old_version"], 1)
        self.assertEqual(handshake["postcommit_new_version"], 2)
        self.assertTrue(all(report["invariants"].values()))
        for window in report["windows"]:
            self.assertGreater(window["read_cycles"], 0)
            self.assertGreater(window["write_batches"], 0)
            self.assertGreater(window["write_updates"], 0)
            self.assertEqual(window["errors"], 0)
            self.assert_window_accounting(window)
        self.assert_total_accounting(report)
        self.assertGreater(report["totals"]["read_cycles"], 0)
        self.assertGreater(
            report["totals"]["read_cycles"],
            report["totals"]["queries"] / 4,
        )
        self.assertEqual(
            report["cleanup"],
            {
                "workspace_removed": True,
                "cleanup_scope": "current_workspace_only",
            },
        )
        dumped = json.dumps(report)
        self.assertNotIn(str(HERE), dumped)
        self.assertNotIn("/Volumes", dumped)
        self.assertNotIn("payload-owner-", dumped)
        self.assertNotIn("合成", dumped)
        self.assertNotIn(sentinel.root.name, dumped)

    def test_handshake_window_progress_and_exact_update_versions(self) -> None:
        ws = self.make_ws()
        cfg = short_config()
        report = d12._run_stress_session(ws, cfg, mode="quick")
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["window_count"], 3)
        self.assertEqual(len(report["windows"]), 3)
        for idx, window in enumerate(report["windows"]):
            self.assertEqual(window["window_index"], idx)
            self.assertGreater(window["read_cycles"], 0)
            self.assertGreater(window["write_batches"], 0)
            self.assertGreater(window["write_updates"], 0)
            self.assertGreater(window["read_latency_ms"]["samples"], 0)
            self.assertGreater(window["write_latency_ms"]["samples"], 0)
            self.assert_window_accounting(window)
        self.assert_total_accounting(report)
        self.assertGreater(report["totals"]["write_updates"], 0)
        self.assertTrue(report["invariants"]["final_row_versions_and_payloads_exact"])
        self.assertTrue(report["invariants"]["cross_scope_isolation_verified"])
        self.assertTrue(report["invariants"]["deleted_items_not_recalled"])
        self.assertTrue(report["invariants"]["final_deleted_content_absent"])
        self.assertTrue(report["invariants"]["final_deletion_ledger_unchanged"])
        self.assertTrue(report["invariants"]["final_integrity_and_foreign_keys_ok"])
        self.assertTrue(report["handshake"]["precommit_old_value_verified"])
        self.assertTrue(report["handshake"]["postcommit_new_value_verified"])
        ws.cleanup()
        self.assertFalse(os.path.lexists(ws.root))

    def test_resources_units_bounded_samples_and_checkpoints(self) -> None:
        ws = self.make_ws()
        report = d12._run_stress_session(ws, short_config(), mode="quick")
        resources = report["resources"]
        self.assertEqual(resources["rss"]["unit"], "bytes")
        self.assertGreater(resources["rss"]["peak_bytes"], 0)
        self.assertGreater(resources["rss"]["current_bytes_first"], 0)
        self.assertGreater(resources["rss"]["current_bytes_last"], 0)
        if resources["rss"]["peak_raw_unit"] == "bytes":
            self.assertGreaterEqual(
                resources["rss"]["peak_bytes"],
                resources["rss"]["peak_raw_value"],
            )
        self.assertGreaterEqual(
            resources["rss"]["peak_bytes"], resources["rss"]["current_bytes_first"]
        )
        self.assertGreaterEqual(
            resources["rss"]["peak_bytes"], resources["rss"]["current_bytes_last"]
        )
        self.assertEqual(
            resources["rss"]["current_source"], "macos_libproc_proc_pidinfo_bytes"
        )
        cpu = resources["cpu"]
        self.assertEqual(cpu["unit"], "seconds")
        self.assertTrue(cpu["excludes_preparation_and_teardown"])
        self.assertEqual(
            cpu["sampling_scope"],
            "workload_start_to_workload_end_window_boundary_deltas",
        )
        self.assertEqual(cpu["sample_count"], report["window_count"])
        self.assertGreaterEqual(cpu["total_seconds"], 0.0)
        self.assertAlmostEqual(
            cpu["total_seconds"],
            cpu["workload_end_total_seconds"]
            - cpu["workload_start_total_seconds"],
            places=7,
        )
        self.assertAlmostEqual(
            cpu["user_seconds"] + cpu["system_seconds"],
            cpu["total_seconds"],
            places=8,
        )
        self.assertTrue(cpu["reconciles_with_window_sum"])
        self.assertAlmostEqual(
            cpu["window_sum_seconds"], cpu["total_seconds"], places=6
        )
        self.assertGreaterEqual(
            cpu["percent_of_elapsed_one_core"], 0.0
        )
        self.assertEqual(resources["wal"]["unit"], "bytes")
        self.assertEqual(resources["wal"]["final_bytes_after_truncate"], 0)
        self.assertEqual(resources["wal"]["final_bytes_at_close"], 0)
        self.assertEqual(resources["wal"]["final_truncate"]["busy"], 0)
        self.assertGreaterEqual(resources["wal"]["passive_checkpoint_count"], 1)
        self.assertGreater(resources["wal"]["peak_bytes"], 0)
        self.assertGreater(resources["storage"]["database_bytes"], 0)
        self.assertEqual(
            resources["storage"]["window_sample_bound"], report["window_count"]
        )
        self.assertEqual(len(report["windows"]), report["window_count"])
        window_cpu_user = 0.0
        window_cpu_system = 0.0
        window_cpu_total = 0.0
        for window in report["windows"]:
            self.assertGreater(window["current_rss_bytes"], 0)
            self.assertGreater(window["peak_rss_bytes"], 0)
            self.assertIn("wal_bytes", window)
            self.assertIn("workspace_total_bytes", window)
            self.assertGreaterEqual(window["cpu_user_seconds_delta"], 0.0)
            self.assertGreaterEqual(window["cpu_system_seconds_delta"], 0.0)
            self.assertAlmostEqual(
                window["cpu_total_seconds_delta"],
                window["cpu_user_seconds_delta"]
                + window["cpu_system_seconds_delta"],
                places=8,
            )
            self.assertIn("cpu_sampling_scope", window)
            window_cpu_user += window["cpu_user_seconds_delta"]
            window_cpu_system += window["cpu_system_seconds_delta"]
            window_cpu_total += window["cpu_total_seconds_delta"]
        self.assertAlmostEqual(
            round(window_cpu_user, 9), cpu["window_sum_user_seconds"], places=7
        )
        self.assertAlmostEqual(
            round(window_cpu_system, 9), cpu["window_sum_system_seconds"], places=7
        )
        self.assertAlmostEqual(
            round(window_cpu_total, 6), cpu["window_sum_seconds"], places=6
        )
        dumped = json.dumps(report)
        self.assertLess(len(dumped), 100_000)
        self.assertNotIn("latency_samples", dumped)
        self.assertNotIn("per_operation", dumped)
        ws.cleanup()
        self.assertFalse(os.path.lexists(ws.root))

    def test_writer_and_reader_failures_abort_bounded_and_clean(self) -> None:
        for fault in ("writer_error", "reader_error"):
            with self.subTest(fault=fault):
                ws = self.make_ws()
                started = time.monotonic()
                with self.assertRaises(d12.StressError) as ctx:
                    d12._run_stress_session(
                        ws, short_config(duration_seconds=0.8, window_seconds=0.1),
                        mode="quick", test_fault=fault,
                    )
                elapsed = time.monotonic() - started
                self.assertLess(elapsed, 2.5)
                self.assertIn("injected", str(ctx.exception))
                ws.cleanup()
                self.assertFalse(os.path.lexists(ws.root))

    def test_cancel_stops_early_and_cleans(self) -> None:
        ws = self.make_ws()
        started = time.monotonic()
        with self.assertRaises(d12.StressCancelled):
            d12._run_stress_session(
                ws,
                short_config(duration_seconds=0.8, window_seconds=0.1),
                mode="quick",
                cancel_after_seconds=0.12,
            )
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.6)
        ws.cleanup()
        self.assertFalse(os.path.lexists(ws.root))

    def test_empty_window_rejected_not_false_success(self) -> None:
        ws = self.make_ws()
        started = time.monotonic()
        with self.assertRaises(d12.StressError) as ctx:
            d12._run_stress_session(
                ws,
                short_config(duration_seconds=0.4, window_seconds=0.1),
                mode="quick",
                test_fault="empty_window",
            )
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.2)
        self.assertIn("window", str(ctx.exception))
        ws.cleanup()
        self.assertFalse(os.path.lexists(ws.root))

    def test_lost_write_detected_by_final_exact_verification(self) -> None:
        ws = self.make_ws()
        with self.assertRaises(d12.StressError) as ctx:
            d12._run_stress_session(
                ws,
                short_config(duration_seconds=0.4, window_seconds=0.1),
                mode="quick",
                test_fault="lost_write",
            )
        self.assertIn("version", str(ctx.exception))
        self.assertIn("mismatch", str(ctx.exception))
        ws.cleanup()
        self.assertFalse(os.path.lexists(ws.root))

    def test_long_soak_fixed_1800_seconds_and_cli_rejects_shortcuts(self) -> None:
        self.assertEqual(d12.LONG_SOAK_SECONDS, 1800.0)
        self.assertEqual(d12.LONG_CONFIG["duration_seconds"], 1800.0)
        self.assertEqual(d12.LONG_CONFIG["window_seconds"], 30.0)
        self.assertEqual(
            int(d12.LONG_CONFIG["duration_seconds"] / d12.LONG_CONFIG["window_seconds"]),
            60,
        )
        self.assertLess(d12.QUICK_CONFIG["duration_seconds"], 10.0)
        self.assertEqual(len(inspect.signature(d12.run_long_soak).parameters), 0)
        parser = d12.build_parser()
        parsed = parser.parse_args(["soak"])
        self.assertEqual(parsed.command, "soak")
        for bad in (["soak", "--duration", "1"], ["soak", "60"], ["soak", "--seconds=1"]):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    parser.parse_args(bad)
        with self.assertRaises(d12.StressError):
            d12._validate_config(
                {**copy.deepcopy(d12.LONG_CONFIG), "duration_seconds": 60.0, "window_seconds": 30.0},
                "long_1800s",
            )
        ws = self.make_ws()
        with self.assertRaises(d12.StressError):
            d12._run_stress_session(
                ws,
                {**copy.deepcopy(d12.LONG_CONFIG), "duration_seconds": 60.0, "window_seconds": 30.0},
                mode="long_1800s",
            )
        ws.cleanup()
        self.assertFalse(os.path.lexists(ws.root))

    def test_cli_quick_drill_json_and_no_leaks(self) -> None:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        sentinel = lc.Workspace.create()
        self.addCleanup(
            lambda: sentinel.cleanup() if os.path.lexists(sentinel.root) else None
        )
        sentinel_manifest = cd.sha256_file(sentinel.root / lc.WORKSPACE_MANIFEST_NAME)
        before_names = (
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
                str(HERE / "stress_drill.py"),
                "drill",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(HERE),
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        report = json.loads(proc.stdout)
        self.assertEqual(report["format"], d12.REPORT_FORMAT)
        self.assertEqual(report["mode"], "quick")
        self.assertEqual(report["status"], "ok")
        self.assertFalse(report["is_formal_1800s_long_soak"])
        self.assertFalse(report["formal_1800s_soak_completed"])
        self.assertEqual(report["scenarios"][d12.QUICK_SCENARIO]["passed"], True)
        self.assertEqual(
            report["cleanup"],
            {
                "workspace_removed": True,
                "cleanup_scope": "current_workspace_only",
            },
        )
        self.assert_total_accounting(report)
        self.assertNotIn("/Volumes", proc.stdout)
        self.assertNotIn(str(HERE), proc.stdout)
        self.assertNotIn("payload-owner-", proc.stdout)
        self.assertTrue(os.path.lexists(sentinel.root))
        self.assertEqual(
            cd.sha256_file(sentinel.root / lc.WORKSPACE_MANIFEST_NAME), sentinel_manifest
        )
        after_quick_names = {
            entry.name
            for entry in lc.RUNTIME_DIR.iterdir()
            if entry.name.startswith(lc.WORKSPACE_PREFIX)
        }
        self.assertEqual(after_quick_names, before_names)

        # Controlled short subprocess (only our own confirmed child) receives SIGINT
        # while the workload is running. It must join workers, clean its own
        # workspace, print sanitized failure JSON and exit nonzero without traceback.
        child_code = (
            "import copy, sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import stress_drill as d12\n"
            "cfg = copy.deepcopy(d12.QUICK_CONFIG)\n"
            "cfg.update({'duration_seconds': 4.0, 'window_seconds': 0.5, "
            "'checkpoint_interval_seconds': 0.5})\n"
            "d12.QUICK_CONFIG = cfg\n"
            "raise SystemExit(d12.main(['drill']))\n"
        )
        child = subprocess.Popen(
            [
                sys.executable,
                "-B",
                "-W",
                "error",
                "-c",
                child_code,
                str(HERE),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=str(HERE),
            env=env,
        )
        child_ws_root = None
        try:
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                if child.poll() is not None:
                    out, err = child.communicate(timeout=5)
                    self.fail(
                        "controlled SIGINT child exited before interrupt "
                        f"rc={child.returncode} out={out[:300]} err={err[:300]}"
                    )
                current_names = {
                    entry.name
                    for entry in lc.RUNTIME_DIR.iterdir()
                    if entry.name.startswith(lc.WORKSPACE_PREFIX)
                }
                for name in sorted(current_names - before_names):
                    candidate = lc.RUNTIME_DIR / name
                    if (candidate / "source" / "synthetic.sqlite3-wal").exists():
                        child_ws_root = candidate
                        break
                if child_ws_root is not None:
                    break
                time.sleep(0.02)
            self.assertIsNotNone(child_ws_root)
            time.sleep(0.15)
            self.assertIsNone(child.poll())
            child.send_signal(signal.SIGINT)
            out, err = child.communicate(timeout=20)
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate(timeout=5)
        self.assertEqual(child.returncode, 130)
        self.assertEqual(err, "")
        self.assertNotIn("Traceback", out)
        interrupted = json.loads(out)
        self.assertEqual(interrupted["format"], d12.REPORT_FORMAT)
        self.assertEqual(interrupted["mode"], "quick")
        self.assertEqual(interrupted["status"], "failed")
        self.assertFalse(interrupted["passed"])
        self.assertTrue(interrupted["interrupted"])
        self.assertEqual(interrupted["error_type"], "KeyboardInterrupt")
        self.assertFalse(interrupted["is_formal_1800s_long_soak"])
        self.assertFalse(interrupted["formal_1800s_soak_completed"])
        self.assertEqual(
            interrupted["scenarios"][d12.QUICK_SCENARIO]["passed"], False
        )
        self.assertTrue(
            interrupted["scenarios"][d12.QUICK_SCENARIO]["interrupted"]
        )
        self.assertFalse(
            interrupted["scenarios"][d12.QUICK_SCENARIO][
                "formal_1800s_soak_completed"
            ]
        )
        self.assertNotIn("/Volumes", out)
        self.assertNotIn(str(HERE), out)
        self.assertFalse(os.path.lexists(child_ws_root))
        self.assertTrue(os.path.lexists(sentinel.root))
        self.assertEqual(
            cd.sha256_file(sentinel.root / lc.WORKSPACE_MANIFEST_NAME), sentinel_manifest
        )
        self.assertFalse((HERE / "__pycache__").exists())


if __name__ == "__main__":
    if sys.argv[1:] == ["--json"]:
        raise SystemExit(cd.run_unittest_cli(HERE, Path(__file__).name, json_output=True))
    if sys.argv[1:]:
        raise SystemExit("usage: test_stress_drill.py [--json]")
    unittest.main(verbosity=2)
