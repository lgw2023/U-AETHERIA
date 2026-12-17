#!/usr/bin/env python3
"""D11 统一验收入口正负向测试：白名单、结构化校验、错误码、失败传播与隐私。"""
from __future__ import annotations

import copy
import json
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
import data_integrity as di  # noqa: E402

PRIVATE_MARKER = "SECRET-PRIVATE-DO-NOT-PRINT"


def make_test_report(spec: di.GroupSpec, **overrides):
    tests_run = overrides.pop("tests_run", spec.expected_tests)
    failures = overrides.pop("failures", 0)
    errors = overrides.pop("errors", 0)
    skipped = overrides.pop("skipped", 0)
    expected_failures = overrides.pop("expected_failures", 0)
    unexpected_successes = overrides.pop("unexpected_successes", 0)
    successful = overrides.pop(
        "successful",
        failures == 0
        and errors == 0
        and skipped == 0
        and expected_failures == 0
        and unexpected_successes == 0,
    )
    report = {
        "format": cd.UNITTEST_REPORT_FORMAT,
        "format_version": cd.UNITTEST_REPORT_VERSION,
        "suite": spec.test_pattern,
        "status": "ok" if successful else "failed",
        "ok": successful,
        "successful": successful,
        "exit_code": 0 if successful else 1,
        "tests_run": tests_run,
        "tests_passed": max(
            0,
            tests_run
            - failures
            - errors
            - skipped
            - expected_failures
            - unexpected_successes,
        ),
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
        "expected_failures": expected_failures,
        "unexpected_successes": unexpected_successes,
        "failed_tests": [],
        "error_tests": [],
        "skipped_tests": [],
        "duration_ms": 1.0,
        "private_detail": PRIVATE_MARKER,
    }
    report.update(overrides)
    return report


def make_drill_report(spec: di.GroupSpec, scenarios=None, **overrides):
    if scenarios is None:
        scenarios = {
            name: {"passed": True, "private_detail": PRIVATE_MARKER}
            for name in spec.expected_scenarios
        }
    status = overrides.pop(
        "status", "ok" if all(d.get("passed") is True for d in scenarios.values()) else "failed"
    )
    report = {
        "format": spec.drill_format,
        "format_version": 1,
        "synthetic_only": True,
        "status": status,
        "scenarios": scenarios,
        "private_detail": PRIVATE_MARKER,
        "duration_ms": 1.0,
    }
    report.update(overrides)
    return report


def make_benchmark_metrics(**overrides):
    reads = overrides.pop("reads", 1200)
    writes = overrides.pop("writes", 240)
    rows = overrides.pop("rows", 120000)
    metrics = {
        "scale": {
            "total_rows": rows,
            "active_rows": rows - 10908,
            "deleted_rows": 10908,
            "scope_count": 6,
            "private_detail": PRIVATE_MARKER,
        },
        "workload": {
            "read_queries": reads,
            "write_updates": writes,
            "write_transaction_samples": writes - 1,
            "no_artificial_sleep": True,
            "handshake_invariants": {
                "precommit_read_done_before_commit": True,
                "first_commit_inside_reader_window": True,
                "postcommit_read_done_after_commit": True,
                "precommit_old_value_verified": True,
                "postcommit_new_value_verified": True,
                "precommit_old_version": 1,
                "postcommit_new_version": 2,
            },
            "private_detail": PRIVATE_MARKER,
        },
        "query_latency": {
            "samples": reads,
            "p50_ms": 0.1,
            "p95_ms": 0.2,
            "p99_ms": 0.3,
        },
        "write_transaction_latency": {
            "samples": writes - 1,
            "p50_ms": 0.01,
            "p95_ms": 0.02,
            "p99_ms": 0.03,
        },
        "throughput": {
            "read_throughput_qps": 3000.0,
            "write_throughput_updates_per_sec": 1000.0,
        },
        "wal": {
            "bytes_before_workload": 0,
            "bytes_after_workload": 1000,
            "bytes_after_checkpoint": 0,
        },
        "backup_restore": {
            "backup_ms": 1.0,
            "restore_ms": 2.0,
            "content_digest_match": True,
        },
        "process_peak_rss": {"bytes": 123456, "raw_unit": "bytes"},
        "private_detail": PRIVATE_MARKER,
    }
    for key, value in overrides.items():
        metrics[key] = value
    return metrics


def make_benchmark_report(**overrides):
    metrics = overrides.pop("metrics", make_benchmark_metrics())
    status = overrides.pop("status", "ok")
    report = {
        "format": di.BENCHMARK_REPORT_FORMAT,
        "format_version": 1,
        "status": status,
        "synthetic_only": True,
        "test_only_model": True,
        "metrics": metrics,
        "private_detail": PRIVATE_MARKER,
    }
    report.update(overrides)
    return report


def default_executor(overrides=None):
    overrides = overrides or {}

    def execute(argv, timeout):
        entry = Path(argv[4]).name
        rest = tuple(argv[5:])
        if rest in (("test", "--json"), ("--json",)):
            spec = next(s for s in di.SPECS if s.test_entry == entry)
            key = ("test", spec.group)
            default = di.ExecResult(
                returncode=0,
                stdout=json.dumps(make_test_report(spec)),
                duration_ms=1.0,
            )
        elif rest == ("drill",):
            spec = next(
                s for s in di.SPECS if s.drill_entry == entry and s.drill_entry is not None
            )
            key = ("drill", spec.group)
            default = di.ExecResult(
                returncode=0,
                stdout=json.dumps(make_drill_report(spec)),
                duration_ms=1.0,
            )
        elif rest == ("benchmark",):
            key = ("benchmark",)
            default = di.ExecResult(
                returncode=0,
                stdout=json.dumps(make_benchmark_report()),
                duration_ms=1.0,
            )
        else:
            raise AssertionError(f"unexpected fixed command shape: {rest!r}")
        value = overrides.get(key, default)
        if callable(value):
            return value(argv, timeout)
        return value

    return execute


class DataIntegrityCliTests(unittest.TestCase):
    def test_list_tasks_contract_and_help_epilog(self) -> None:
        report = di.list_tasks_report()
        self.assertEqual(report["format"], di.REPORT_FORMAT)
        self.assertEqual(report["format_version"], 1)
        self.assertEqual(report["command"], "list")
        self.assertTrue(report["ok"])
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["error_code"], "ok")
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(
            [g["group"] for g in report["groups"]],
            [
                "d01",
                "d02",
                "d03-d04",
                "d05-d06",
                "d07-d09",
                "d10",
                "d11",
                "d12",
                "d13",
                "d14",
                "d15",
                "d16",
                "d17",
                "d18",
                "d19",
                "d20",
                "d21",
                "d22",
                "d23",
                "d24",
                "d25",
                "d26",
                "d27",
                "d28",
                "d29",
                "d30",
                "d31",
                "d32",
                "d33",
                "d34",
            ],
        )
        self.assertEqual(report["original_groups"], [
            "d01", "d02", "d03-d04", "d05-d06", "d07-d09"
        ])
        self.assertEqual(report["drill_groups"], [
            "d01", "d02", "d03-d04", "d05-d06", "d07-d09", "d12", "d13", "d14", "d15", "d16", "d17", "d18", "d19", "d20", "d21", "d22", "d23", "d24", "d25", "d26", "d27", "d28", "d29", "d30", "d31", "d32", "d33", "d34"
        ])
        self.assertEqual(report["required_original_tests"], 72)
        self.assertEqual(report["required_original_scenarios"], 28)
        self.assertEqual(len(report["groups"]), 30)
        by_group = {g["group"]: g for g in report["groups"]}
        self.assertEqual(by_group["d01"]["expected_tests"], 18)
        self.assertEqual(by_group["d01"]["expected_scenarios"], 11)
        self.assertEqual(by_group["d10"]["expected_tests"], 11)
        self.assertFalse(by_group["d10"]["drill_available"])
        self.assertEqual(by_group["d11"]["expected_tests"], 15)
        self.assertEqual(by_group["d12"]["expected_tests"], 9)
        self.assertEqual(by_group["d12"]["expected_scenarios"], 1)
        self.assertEqual(by_group["d12"]["scenario_names"], ["d12_quick_stress"])
        self.assertEqual(by_group["d13"]["expected_tests"], 8)
        self.assertEqual(by_group["d13"]["expected_scenarios"], 5)
        self.assertEqual(
            by_group["d13"]["scenario_names"],
            [
                "v23_roundtrip",
                "v24_roundtrip",
                "v25_roundtrip",
                "rejections",
                "interruption_retry",
            ],
        )
        self.assertEqual(by_group["d14"]["expected_tests"], 10)
        self.assertEqual(by_group["d14"]["expected_scenarios"], 4)
        self.assertEqual(
            by_group["d14"]["scenario_names"],
            [
                "contract_surface_and_versions",
                "scope_fields_permissions",
                "activation_and_error_mapping",
                "sanitization_and_source_protection",
            ],
        )
        self.assertEqual(by_group["d15"]["expected_tests"], 15)
        self.assertEqual(by_group["d15"]["expected_scenarios"], 4)
        self.assertEqual(
            by_group["d15"]["scenario_names"],
            [
                "healthy_diagnosis_report",
                "fault_classification",
                "unsafe_paths_and_failure_protection",
                "sensitive_content_redaction",
            ],
        )
        self.assertEqual(by_group["d16"]["expected_tests"], 9)
        self.assertEqual(by_group["d16"]["expected_scenarios"], 4)
        self.assertEqual(
            by_group["d16"]["scenario_names"],
            [
                "wal_snapshot_isolation",
                "d15_snapshot_diagnosis",
                "source_path_and_failure_protection",
                "busy_timeout_and_cleanup",
            ],
        )
        self.assertEqual(by_group["d17"]["expected_tests"], 10)
        self.assertEqual(by_group["d17"]["expected_scenarios"], 4)
        self.assertEqual(
            by_group["d17"]["scenario_names"],
            [
                "baseline_healthy_and_watermark",
                "logical_corruption_with_physical_ok",
                "baseline_rejections_and_version_scope",
                "d16_snapshot_logical_handoff",
            ],
        )
        self.assertEqual(by_group["d18"]["expected_tests"], 13)
        self.assertEqual(by_group["d18"]["expected_scenarios"], 5)
        self.assertEqual(
            by_group["d18"]["scenario_names"],
            [
                "healthy_fts_consistency",
                "business_logic_and_index_drift",
                "inverted_corruption_with_select_ok",
                "trust_source_and_capability_safety",
                "mixed_unicode61_scope_isolation",
            ],
        )
        self.assertEqual(by_group["d19"]["expected_tests"], 13)
        self.assertEqual(by_group["d19"]["expected_scenarios"], 6)
        self.assertEqual(
            by_group["d19"]["scenario_names"],
            [
                "crash_precommit_old_state",
                "crash_after_commit_new_state",
                "retry_reopen_idempotence",
                "non_atomic_split_and_safety",
                "cold_reopen_and_write_replay_boundary",
                "reader_blocks_checkpoint_recovery",
            ],
        )
        self.assertEqual(by_group["d20"]["expected_tests"], 12)
        self.assertEqual(by_group["d20"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d20"]["scenario_names"],
            [
                "generational_views_and_ordered_checkpoint",
                "out_of_order_reader_release_guard",
                "autocheckpoint_off_on_contrast",
            ],
        )
        self.assertEqual(by_group["d21"]["expected_tests"], 12)
        self.assertEqual(by_group["d21"]["expected_scenarios"], 4)
        self.assertEqual(
            by_group["d21"]["scenario_names"],
            [
                "busy_writer_and_snapshot_upgrade_codes",
                "guarded_retry_success_stale_duplicate_and_resurrection",
                "retry_budget_cancel_midfailure_and_final_integrity",
                "post_busy_competitor_conflict_reread",
            ],
        )
        self.assertEqual(by_group["d22"]["expected_tests"], 12)
        self.assertEqual(by_group["d22"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d22"]["scenario_names"],
            [
                "idempotency_replay_version_and_scope",
                "concurrent_same_key_single_effect",
                "fault_rollback_response_loss_and_reopen",
            ],
        )
        self.assertEqual(by_group["d23"]["expected_tests"], 14)
        self.assertEqual(by_group["d23"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d23"]["scenario_names"],
            [
                "receiver_dedup_conflict_and_concurrent_delivery",
                "delivery_receipt_loss_unknown_and_reconcile",
                "safe_retry_interrupt_and_unknown_no_replay",
            ],
        )
        self.assertEqual(by_group["d24"]["expected_tests"], 14)
        self.assertEqual(by_group["d24"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d24"]["scenario_names"],
            [
                "sender_crash_atomicity_and_response_recovery",
                "receiver_crash_receipt_loss_and_reconcile",
                "crash_boundary_safety_and_cleanup",
            ],
        )
        self.assertEqual(by_group["d25"]["expected_tests"], 16)
        self.assertEqual(by_group["d25"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d25"]["scenario_names"],
            [
                "paged_incremental_replay_and_reopen",
                "resync_required_and_snapshot_recovery",
                "scope_version_tombstone_and_atomic_boundaries",
            ],
        )
        self.assertEqual(by_group["d26"]["expected_tests"], 17)
        self.assertEqual(by_group["d26"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d26"]["scenario_names"],
            [
                "page_view_consistency_and_writer_handoff",
                "snapshot_watermark_rotation_view_consistency",
                "lock_timeout_error_interrupt_and_cleanup_boundaries",
            ],
        )
        self.assertEqual(by_group["d27"]["expected_tests"], 18)
        self.assertEqual(by_group["d27"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d27"]["scenario_names"],
            [
                "cleanup_checkpoint_and_corruption_detection",
                "bounded_evidence_scope_and_instance_isolation",
                "failure_rollback_recovery_and_cleanup_boundaries",
            ],
        )
        self.assertEqual(by_group["d28"]["expected_tests"], 15)
        self.assertEqual(by_group["d28"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d28"]["scenario_names"],
            [
                "page_flow_duplicates_cleanup_and_incremental",
                "expanded_page_audit_detects_local_bypass_corruptions",
                "page_isolation_concurrency_interrupt_and_cleanup_boundaries",
            ],
        )
        self.assertEqual(by_group["d29"]["expected_tests"], 15)
        self.assertEqual(by_group["d29"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d29"]["scenario_names"],
            [
                "receiver_apply_replay_cleanup_and_generation_switch",
                "receiver_corruption_rejected_without_refresh_and_external_restore",
                "receiver_scope_isolation_refresh_failure_interrupt_and_cleanup",
            ],
        )
        self.assertEqual(by_group["d30"]["expected_tests"], 15)
        self.assertEqual(by_group["d30"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d30"]["scenario_names"],
            [
                "batch_matches_sequential_baseline_and_audit_cost",
                "batch_boundaries_has_more_and_whole_batch_rejections",
                "batch_partial_apply_reopen_response_loss_and_cleanup",
            ],
        )
        self.assertEqual(by_group["d31"]["expected_tests"], 15)
        self.assertEqual(by_group["d31"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d31"]["scenario_names"],
            [
                "progress_advance_replay_snapshot_and_batch_partial",
                "progress_rollback_ack_corruption_and_safe_stop",
                "progress_scope_isolation_unknown_outcome_and_fault_boundaries",
            ],
        )
        self.assertEqual(by_group["d32"]["expected_tests"], 15)
        self.assertEqual(by_group["d32"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d32"]["scenario_names"],
            [
                "schema_reference_pure_baseline_and_a94_runtime",
                "schema_structural_tamper_forged_version_and_readonly_failures",
                "v25_legal_state_local_control_business_relations_and_corruption",
            ],
        )
        self.assertEqual(by_group["d33"]["expected_tests"], 18)
        self.assertEqual(by_group["d33"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d33"]["scenario_names"],
            [
                "historical_migration_matrix_backup_restore_and_equivalence",
                "historical_runtime_indexes_step_faults_and_interruptions",
                "historical_rejection_corruption_preflight_and_cleanup",
            ],
        )
        self.assertEqual(by_group["d34"]["expected_tests"], 15)
        self.assertEqual(by_group["d34"]["expected_scenarios"], 3)
        self.assertEqual(
            by_group["d34"]["scenario_names"],
            [
                "profile_full_backup_isolated_restore_pure_wal",
                "profile_runtime_index_backup_restore_preview_and_quarantine",
                "profile_backup_rejections_integrity_and_publish_competition",
            ],
        )
        self.assertEqual(
            [t["task"] for t in report["tasks"]],
            ["list", "test", "drill", "benchmark", "accept", "d12_soak"],
        )
        self.assertEqual(
            report["long_soak"],
            {
                "task": "d12_soak",
                "entry": "stress_drill.py",
                "subcommand": "soak",
                "fixed_duration_seconds": 1800,
                "included_in_accept": False,
                "requires_explicit_run": True,
                "report_format": "u-aetheria.stress-drill-report-v1",
            },
        )
        self.assertEqual(report["error_codes"]["timeout"], 7)
        self.assertEqual(report["error_codes"]["invalid_argument"], 2)
        dumped = json.dumps(report)
        self.assertNotIn(str(HERE), dumped)
        self.assertNotIn("/Volumes", dumped)
        self.assertNotIn(PRIVATE_MARKER, dumped)
        help_text = di.build_parser().format_help()
        self.assertIn("Available groups", help_text)
        self.assertIn("d07-d09", help_text)
        self.assertIn("Exit codes", help_text)
        self.assertIn("accept", help_text)

    def test_single_group_selection_aliases_and_invalid_names(self) -> None:
        calls: list[tuple[list[str], float]] = []

        def execute(argv, timeout):
            calls.append((argv, timeout))
            return default_executor()(argv, timeout)

        report = di.run_test_groups(["d03"], executor=execute)
        self.assertEqual(report["command"], "test")
        self.assertTrue(report["ok"])
        self.assertEqual(report["requested_groups"], ["d03-d04"])
        self.assertEqual(len(report["groups"]), 1)
        group = report["groups"][0]
        self.assertEqual(group["group"], "d03-d04")
        self.assertEqual(group["tests_run"], 16)
        self.assertEqual(group["tests_passed"], 16)
        self.assertEqual(report["summary"]["tests_run"], 16)
        self.assertEqual(len(calls), 1)
        self.assertEqual(Path(calls[0][0][4]).name, "lifecycle_drill.py")
        self.assertEqual(calls[0][0][5:], ["test", "--json"])
        self.assertNotIn(str(HERE), json.dumps(report))

        report2 = di.run_test_groups(
            ["d04", "d03", "d03-d04"], executor=default_executor()
        )
        self.assertEqual(report2["requested_groups"], ["d03-d04"])
        report3 = di.run_test_groups(
            ["d11", "d10"], executor=default_executor()
        )
        self.assertEqual(report3["requested_groups"], ["d11", "d10"])
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report3["groups"]],
            [("d11", 15), ("d10", 11)],
        )
        report4 = di.run_test_groups(["d12", "d13"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report4["groups"]],
            [("d12", 9), ("d13", 8)],
        )
        report5 = di.run_test_groups(["d14", "d15"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report5["groups"]],
            [("d14", 10), ("d15", 15)],
        )
        report6 = di.run_test_groups(["d16", "d17"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report6["groups"]],
            [("d16", 9), ("d17", 10)],
        )
        report7 = di.run_test_groups(["d18", "d19", "d20", "d21"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report7["groups"]],
            [("d18", 13), ("d19", 13), ("d20", 12), ("d21", 12)],
        )
        report8 = di.run_test_groups(["d22", "d23"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report8["groups"]],
            [("d22", 12), ("d23", 14)],
        )
        report9 = di.run_test_groups(["d24"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report9["groups"]],
            [("d24", 14)],
        )
        report10 = di.run_test_groups(["d25"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report10["groups"]],
            [("d25", 16)],
        )
        report11 = di.run_test_groups(["d26"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report11["groups"]],
            [("d26", 17)],
        )
        report12 = di.run_test_groups(["d27"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report12["groups"]],
            [("d27", 18)],
        )
        report13 = di.run_test_groups(["d28"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report13["groups"]],
            [("d28", 15)],
        )
        report14 = di.run_test_groups(["d29"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report14["groups"]],
            [("d29", 15)],
        )
        report15 = di.run_test_groups(["d30"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report15["groups"]],
            [("d30", 15)],
        )
        report16 = di.run_test_groups(["d31"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report16["groups"]],
            [("d31", 15)],
        )
        report17 = di.run_test_groups(["d32"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report17["groups"]],
            [("d32", 15)],
        )
        report18 = di.run_test_groups(["d33"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report18["groups"]],
            [("d33", 18)],
        )
        report19 = di.run_test_groups(["d34"], executor=default_executor())
        self.assertEqual(
            [(g["group"], g["tests_run"]) for g in report19["groups"]],
            [("d34", 15)],
        )
        with self.assertRaises(di.UsageError):
            di.run_test_groups(["d99"], executor=default_executor())

    def test_drill_selection_and_no_drill_groups_rejected(self) -> None:
        calls: list[list[str]] = []

        def execute(argv, timeout):
            calls.append(argv)
            return default_executor()(argv, timeout)

        report = di.run_drill_groups(["d05"], executor=execute)
        self.assertTrue(report["ok"])
        self.assertEqual(report["requested_groups"], ["d05-d06"])
        self.assertEqual(report["groups"][0]["scenarios_run"], 3)
        self.assertEqual(report["groups"][0]["scenarios_passed"], 3)
        self.assertEqual(report["summary"]["scenarios_run"], 3)
        self.assertEqual(Path(calls[0][4]).name, "recovery_drill.py")
        self.assertEqual(calls[0][5:], ["drill"])
        all_drills = di.run_drill_groups([], executor=default_executor())
        self.assertTrue(all_drills["ok"])
        self.assertEqual(all_drills["summary"]["scenarios_run"], 107)
        self.assertEqual(all_drills["summary"]["scenarios_passed"], 107)
        d12_drill = di.run_drill_groups(["d12"], executor=default_executor())
        self.assertEqual(d12_drill["requested_groups"], ["d12"])
        self.assertEqual(d12_drill["groups"][0]["scenarios_run"], 1)
        self.assertEqual(d12_drill["groups"][0]["scenario_names"], ["d12_quick_stress"])
        d13_drill = di.run_drill_groups(["d13"], executor=default_executor())
        self.assertEqual(d13_drill["requested_groups"], ["d13"])
        self.assertEqual(d13_drill["groups"][0]["scenarios_run"], 5)
        self.assertEqual(
            d13_drill["groups"][0]["scenario_names"],
            [
                "v23_roundtrip",
                "v24_roundtrip",
                "v25_roundtrip",
                "rejections",
                "interruption_retry",
            ],
        )
        d14_drill = di.run_drill_groups(["d14"], executor=default_executor())
        self.assertEqual(d14_drill["requested_groups"], ["d14"])
        self.assertEqual(d14_drill["groups"][0]["scenarios_run"], 4)
        self.assertEqual(
            d14_drill["groups"][0]["scenario_names"],
            [
                "contract_surface_and_versions",
                "scope_fields_permissions",
                "activation_and_error_mapping",
                "sanitization_and_source_protection",
            ],
        )
        d15_drill = di.run_drill_groups(["d15"], executor=default_executor())
        self.assertEqual(d15_drill["requested_groups"], ["d15"])
        self.assertEqual(d15_drill["groups"][0]["scenarios_run"], 4)
        self.assertEqual(
            d15_drill["groups"][0]["scenario_names"],
            [
                "healthy_diagnosis_report",
                "fault_classification",
                "unsafe_paths_and_failure_protection",
                "sensitive_content_redaction",
            ],
        )
        d16_drill = di.run_drill_groups(["d16"], executor=default_executor())
        self.assertEqual(d16_drill["requested_groups"], ["d16"])
        self.assertEqual(d16_drill["groups"][0]["scenarios_run"], 4)
        self.assertEqual(
            d16_drill["groups"][0]["scenario_names"],
            [
                "wal_snapshot_isolation",
                "d15_snapshot_diagnosis",
                "source_path_and_failure_protection",
                "busy_timeout_and_cleanup",
            ],
        )
        d17_drill = di.run_drill_groups(["d17"], executor=default_executor())
        self.assertEqual(d17_drill["requested_groups"], ["d17"])
        self.assertEqual(d17_drill["groups"][0]["scenarios_run"], 4)
        self.assertEqual(
            d17_drill["groups"][0]["scenario_names"],
            [
                "baseline_healthy_and_watermark",
                "logical_corruption_with_physical_ok",
                "baseline_rejections_and_version_scope",
                "d16_snapshot_logical_handoff",
            ],
        )
        d18_drill = di.run_drill_groups(["d18"], executor=default_executor())
        self.assertEqual(d18_drill["requested_groups"], ["d18"])
        self.assertEqual(d18_drill["groups"][0]["scenarios_run"], 5)
        self.assertEqual(
            d18_drill["groups"][0]["scenario_names"],
            [
                "healthy_fts_consistency",
                "business_logic_and_index_drift",
                "inverted_corruption_with_select_ok",
                "trust_source_and_capability_safety",
                "mixed_unicode61_scope_isolation",
            ],
        )
        d19_drill = di.run_drill_groups(["d19"], executor=default_executor())
        self.assertEqual(d19_drill["requested_groups"], ["d19"])
        self.assertEqual(d19_drill["groups"][0]["scenarios_run"], 6)
        self.assertEqual(
            d19_drill["groups"][0]["scenario_names"],
            [
                "crash_precommit_old_state",
                "crash_after_commit_new_state",
                "retry_reopen_idempotence",
                "non_atomic_split_and_safety",
                "cold_reopen_and_write_replay_boundary",
                "reader_blocks_checkpoint_recovery",
            ],
        )
        d20_drill = di.run_drill_groups(["d20"], executor=default_executor())
        self.assertEqual(d20_drill["requested_groups"], ["d20"])
        self.assertEqual(d20_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d20_drill["groups"][0]["scenario_names"],
            [
                "generational_views_and_ordered_checkpoint",
                "out_of_order_reader_release_guard",
                "autocheckpoint_off_on_contrast",
            ],
        )
        d21_drill = di.run_drill_groups(["d21"], executor=default_executor())
        self.assertEqual(d21_drill["requested_groups"], ["d21"])
        self.assertEqual(d21_drill["groups"][0]["scenarios_run"], 4)
        self.assertEqual(
            d21_drill["groups"][0]["scenario_names"],
            [
                "busy_writer_and_snapshot_upgrade_codes",
                "guarded_retry_success_stale_duplicate_and_resurrection",
                "retry_budget_cancel_midfailure_and_final_integrity",
                "post_busy_competitor_conflict_reread",
            ],
        )
        d22_drill = di.run_drill_groups(["d22"], executor=default_executor())
        self.assertEqual(d22_drill["requested_groups"], ["d22"])
        self.assertEqual(d22_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d22_drill["groups"][0]["scenario_names"],
            [
                "idempotency_replay_version_and_scope",
                "concurrent_same_key_single_effect",
                "fault_rollback_response_loss_and_reopen",
            ],
        )
        d23_drill = di.run_drill_groups(["d23"], executor=default_executor())
        self.assertEqual(d23_drill["requested_groups"], ["d23"])
        self.assertEqual(d23_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d23_drill["groups"][0]["scenario_names"],
            [
                "receiver_dedup_conflict_and_concurrent_delivery",
                "delivery_receipt_loss_unknown_and_reconcile",
                "safe_retry_interrupt_and_unknown_no_replay",
            ],
        )
        d24_drill = di.run_drill_groups(["d24"], executor=default_executor())
        self.assertEqual(d24_drill["requested_groups"], ["d24"])
        self.assertEqual(d24_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d24_drill["groups"][0]["scenario_names"],
            [
                "sender_crash_atomicity_and_response_recovery",
                "receiver_crash_receipt_loss_and_reconcile",
                "crash_boundary_safety_and_cleanup",
            ],
        )
        d25_drill = di.run_drill_groups(["d25"], executor=default_executor())
        self.assertEqual(d25_drill["requested_groups"], ["d25"])
        self.assertEqual(d25_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d25_drill["groups"][0]["scenario_names"],
            [
                "paged_incremental_replay_and_reopen",
                "resync_required_and_snapshot_recovery",
                "scope_version_tombstone_and_atomic_boundaries",
            ],
        )
        d26_drill = di.run_drill_groups(["d26"], executor=default_executor())
        self.assertEqual(d26_drill["requested_groups"], ["d26"])
        self.assertEqual(d26_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d26_drill["groups"][0]["scenario_names"],
            [
                "page_view_consistency_and_writer_handoff",
                "snapshot_watermark_rotation_view_consistency",
                "lock_timeout_error_interrupt_and_cleanup_boundaries",
            ],
        )
        d27_drill = di.run_drill_groups(["d27"], executor=default_executor())
        self.assertEqual(d27_drill["requested_groups"], ["d27"])
        self.assertEqual(d27_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d27_drill["groups"][0]["scenario_names"],
            [
                "cleanup_checkpoint_and_corruption_detection",
                "bounded_evidence_scope_and_instance_isolation",
                "failure_rollback_recovery_and_cleanup_boundaries",
            ],
        )
        d28_drill = di.run_drill_groups(["d28"], executor=default_executor())
        self.assertEqual(d28_drill["requested_groups"], ["d28"])
        self.assertEqual(d28_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d28_drill["groups"][0]["scenario_names"],
            [
                "page_flow_duplicates_cleanup_and_incremental",
                "expanded_page_audit_detects_local_bypass_corruptions",
                "page_isolation_concurrency_interrupt_and_cleanup_boundaries",
            ],
        )
        d29_drill = di.run_drill_groups(["d29"], executor=default_executor())
        self.assertEqual(d29_drill["requested_groups"], ["d29"])
        self.assertEqual(d29_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d29_drill["groups"][0]["scenario_names"],
            [
                "receiver_apply_replay_cleanup_and_generation_switch",
                "receiver_corruption_rejected_without_refresh_and_external_restore",
                "receiver_scope_isolation_refresh_failure_interrupt_and_cleanup",
            ],
        )
        d30_drill = di.run_drill_groups(["d30"], executor=default_executor())
        self.assertEqual(d30_drill["requested_groups"], ["d30"])
        self.assertEqual(d30_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d30_drill["groups"][0]["scenario_names"],
            [
                "batch_matches_sequential_baseline_and_audit_cost",
                "batch_boundaries_has_more_and_whole_batch_rejections",
                "batch_partial_apply_reopen_response_loss_and_cleanup",
            ],
        )
        d31_drill = di.run_drill_groups(["d31"], executor=default_executor())
        self.assertEqual(d31_drill["requested_groups"], ["d31"])
        self.assertEqual(d31_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d31_drill["groups"][0]["scenario_names"],
            [
                "progress_advance_replay_snapshot_and_batch_partial",
                "progress_rollback_ack_corruption_and_safe_stop",
                "progress_scope_isolation_unknown_outcome_and_fault_boundaries",
            ],
        )
        d32_drill = di.run_drill_groups(["d32"], executor=default_executor())
        self.assertEqual(d32_drill["requested_groups"], ["d32"])
        self.assertEqual(d32_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d32_drill["groups"][0]["scenario_names"],
            [
                "schema_reference_pure_baseline_and_a94_runtime",
                "schema_structural_tamper_forged_version_and_readonly_failures",
                "v25_legal_state_local_control_business_relations_and_corruption",
            ],
        )
        d33_drill = di.run_drill_groups(["d33"], executor=default_executor())
        self.assertEqual(d33_drill["requested_groups"], ["d33"])
        self.assertEqual(d33_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d33_drill["groups"][0]["scenario_names"],
            [
                "historical_migration_matrix_backup_restore_and_equivalence",
                "historical_runtime_indexes_step_faults_and_interruptions",
                "historical_rejection_corruption_preflight_and_cleanup",
            ],
        )
        d34_drill = di.run_drill_groups(["d34"], executor=default_executor())
        self.assertEqual(d34_drill["requested_groups"], ["d34"])
        self.assertEqual(d34_drill["groups"][0]["scenarios_run"], 3)
        self.assertEqual(
            d34_drill["groups"][0]["scenario_names"],
            [
                "profile_full_backup_isolated_restore_pure_wal",
                "profile_runtime_index_backup_restore_preview_and_quarantine",
                "profile_backup_rejections_integrity_and_publish_competition",
            ],
        )
        d01_drill = di.GROUP_MAP["d01"]
        d02_drill = di.GROUP_MAP["d02"]
        timed_drills = di.run_drill_groups(
            ["d01", "d02"],
            executor=default_executor(
                {
                    ("drill", "d01"): di.ExecResult(
                        0, json.dumps(make_drill_report(d01_drill)), 4.125
                    ),
                    ("drill", "d02"): di.ExecResult(
                        0, json.dumps(make_drill_report(d02_drill)), 6.875
                    ),
                }
            ),
        )
        self.assertEqual(
            [g["duration_ms"] for g in timed_drills["groups"]], [4.125, 6.875]
        )
        self.assertEqual(timed_drills["summary"]["duration_ms"], 11.0)
        self.assertEqual(
            [g["group"] for g in all_drills["groups"]],
            [
                "d01",
                "d02",
                "d03-d04",
                "d05-d06",
                "d07-d09",
                "d12",
                "d13",
                "d14",
                "d15",
                "d16",
                "d17",
                "d18",
                "d19",
                "d20",
                "d21",
                "d22",
                "d23",
                "d24",
                "d25",
                "d26",
                "d27",
                "d28",
                "d29",
                "d30",
                "d31",
                "d32",
                "d33",
                "d34",
            ],
        )
        for name in ("d10", "d11", "d99"):
            with self.assertRaises(di.UsageError):
                di.run_drill_groups([name], executor=default_executor())

    def test_test_failure_and_multi_group_failure_propagation(self) -> None:
        d01 = di.GROUP_MAP["d01"]
        d10 = di.GROUP_MAP["d10"]
        overrides = {
            ("test", "d01"): di.ExecResult(
                returncode=1,
                stdout=json.dumps(make_test_report(d01, failures=1)),
                duration_ms=2.0,
            ),
            ("test", "d10"): di.ExecResult(
                returncode=0,
                stdout=json.dumps(make_test_report(d10)),
                duration_ms=1.0,
            ),
        }
        report = di.run_test_groups(
            ["d01", "d10"], executor=default_executor(overrides)
        )
        self.assertFalse(report["ok"])
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["error_code"], "test_failure")
        self.assertEqual(report["exit_code"], 3)
        self.assertEqual(report["summary"]["groups_total"], 2)
        self.assertEqual(report["summary"]["groups_passed"], 1)
        self.assertEqual(report["summary"]["tests_run"], 29)
        self.assertEqual(report["summary"]["tests_passed"], 28)
        self.assertEqual(report["summary"]["failures"], 1)
        self.assertEqual(report["summary"]["duration_ms"], 3.0)
        first, second = report["groups"]
        self.assertEqual(
            [g["duration_ms"] for g in report["groups"]], [2.0, 1.0]
        )
        self.assertEqual(first["status"], "failed")
        self.assertEqual(first["error_code"], "test_failure")
        self.assertEqual(first["exit_code"], 1)
        self.assertEqual(first["tests_run"], 18)
        self.assertEqual(first["tests_passed"], 17)
        self.assertEqual(second["status"], "passed")
        self.assertEqual(second["error_code"], "ok")
        dumped = json.dumps(report)
        self.assertNotIn(PRIVATE_MARKER, dumped)
        self.assertNotIn(str(HERE), dumped)

    def test_invalid_and_incomplete_test_output_classification(self) -> None:
        spec = di.GROUP_MAP["d10"]

        def run_with(result):
            return di.run_test_groups(
                ["d10"], executor=lambda argv, timeout: result
            )

        base = make_test_report(spec)
        cases = [
            (
                di.ExecResult(0, json.dumps(base), duration_ms=1.0),
                "ok",
                0,
                True,
            ),
            (
                di.ExecResult(0, json.dumps(make_test_report(spec, tests_run=9)), 1.0),
                "incomplete_output",
                5,
                False,
            ),
            (
                di.ExecResult(
                    0, json.dumps(make_test_report(spec, tests_run=0, successful=True)), 1.0
                ),
                "incomplete_output",
                5,
                False,
            ),
            (
                di.ExecResult(
                    0,
                    json.dumps(make_test_report(spec, skipped=1, successful=True)),
                    1.0,
                ),
                "incomplete_output",
                5,
                False,
            ),
            (
                di.ExecResult(0, "not-json", 1.0),
                "invalid_output",
                5,
                False,
            ),
            (
                di.ExecResult(
                    0, json.dumps({k: v for k, v in base.items() if k != "tests_run"}), 1.0
                ),
                "invalid_output",
                5,
                False,
            ),
            (
                di.ExecResult(
                    0,
                    json.dumps(make_test_report(spec, format_version=True)),
                    1.0,
                ),
                "invalid_output",
                5,
                False,
            ),
            (
                di.ExecResult(
                    0,
                    json.dumps(make_test_report(spec, format_version=1.0)),
                    1.0,
                ),
                "invalid_output",
                5,
                False,
            ),
            (
                di.ExecResult(
                    0,
                    json.dumps(make_test_report(spec, suite="other.py")),
                    1.0,
                ),
                "invalid_output",
                5,
                False,
            ),
        ]
        for result, expected_code, expected_exit, expected_ok in cases:
            with self.subTest(code=expected_code, rc=result.returncode):
                report = run_with(result)
                self.assertEqual(report["ok"], expected_ok)
                self.assertEqual(report["error_code"], expected_code)
                self.assertEqual(report["exit_code"], expected_exit)
                self.assertEqual(report["groups"][0]["error_code"], expected_code)

    def test_execution_error_timeout_and_exit_mismatch(self) -> None:
        spec = di.GROUP_MAP["d10"]
        valid = json.dumps(make_test_report(spec))

        def run_with(result):
            return di.run_test_groups(
                ["d10"], executor=lambda argv, timeout: result
            )

        cases = [
            (di.ExecResult(None, "", 0.0, "execution_error"), "execution_error", 6),
            (di.ExecResult(-9, "", 0.0, "timeout"), "timeout", 7),
            (di.ExecResult(2, "", 0.0), "execution_error", 6),
            (di.ExecResult(0, "", 0.0), "invalid_output", 5),
            (di.ExecResult(1, valid, 0.0), "execution_error", 6),
        ]
        for result, expected_code, expected_exit in cases:
            with self.subTest(code=expected_code, rc=result.returncode):
                report = run_with(result)
                self.assertEqual(report["error_code"], expected_code)
                self.assertEqual(report["exit_code"], expected_exit)
                self.assertFalse(report["ok"])
                self.assertEqual(report["groups"][0]["status"], "failed")
        raised = di.run_test_groups(
            ["d10"],
            executor=lambda argv, timeout: (_ for _ in ()).throw(RuntimeError(PRIVATE_MARKER)),
        )
        self.assertEqual(raised["error_code"], "execution_error")
        self.assertNotIn(PRIVATE_MARKER, json.dumps(raised))

    def test_local_command_timeout_kills_process_group_and_bounds_wait(self) -> None:
        started = time.monotonic()
        result = di._run_local_command(
            [sys.executable, "-B", "-c", "import time; time.sleep(30)"], 0.25
        )
        elapsed = time.monotonic() - started
        self.assertEqual(result.error_code, "timeout")
        self.assertLess(elapsed, 2.5)
        self.assertEqual(result.stdout, "")
        self.assertIsNotNone(result.returncode)
        self.assertNotEqual(result.returncode, 0)
        plain = di._run_local_command(
            [sys.executable, "-B", "-c", "import sys; sys.exit(3)"], 5.0
        )
        self.assertIsNone(plain.error_code)
        self.assertEqual(plain.returncode, 3)
        self.assertEqual(plain.stdout, "")

    def test_drill_failure_modes_and_privacy(self) -> None:
        spec = di.GROUP_MAP["d01"]

        def run_with(result):
            return di.run_drill_groups(
                ["d01"], executor=lambda argv, timeout: result
            )

        scenarios = {
            name: {"passed": name != "wal", "private_detail": PRIVATE_MARKER}
            for name in spec.expected_scenarios
        }
        report = run_with(
            di.ExecResult(0, json.dumps(make_drill_report(spec, scenarios)), 4.25)
        )
        self.assertEqual(report["error_code"], "scenario_failure")
        self.assertEqual(report["exit_code"], 4)
        self.assertEqual(report["groups"][0]["scenarios_run"], 11)
        self.assertEqual(report["groups"][0]["scenarios_passed"], 10)
        self.assertEqual(report["groups"][0]["duration_ms"], 4.25)
        self.assertEqual(report["summary"]["duration_ms"], 4.25)
        self.assertEqual(report["groups"][0]["error_code"], "scenario_failure")
        self.assertNotIn(PRIVATE_MARKER, json.dumps(report))
        self.assertNotIn(str(HERE), json.dumps(report))

        missing = {
            name: {"passed": True}
            for name in spec.expected_scenarios[:-1]
        }
        incomplete = run_with(
            di.ExecResult(0, json.dumps(make_drill_report(spec, missing)), 1.0)
        )
        self.assertEqual(incomplete["error_code"], "incomplete_output")
        self.assertEqual(incomplete["exit_code"], 5)
        self.assertEqual(incomplete["groups"][0]["scenarios_run"], 10)

        invalid = run_with(
            di.ExecResult(
                0,
                json.dumps(make_drill_report(spec, scenarios, format="bad-format")),
                1.0,
            )
        )
        self.assertEqual(invalid["error_code"], "invalid_output")
        mismatch_exit = run_with(
            di.ExecResult(1, json.dumps(make_drill_report(spec)), 1.0)
        )
        self.assertEqual(mismatch_exit["error_code"], "execution_error")
        self.assertEqual(mismatch_exit["exit_code"], 6)

    def test_benchmark_positive_summary_and_failure_modes(self) -> None:
        valid = di.run_benchmark_report(executor=default_executor())
        self.assertTrue(valid["ok"])
        self.assertEqual(valid["command"], "benchmark")
        self.assertEqual(valid["groups"], [])
        bench = valid["benchmark"]
        self.assertEqual(bench["status"], "passed")
        self.assertEqual(bench["error_code"], "ok")
        self.assertEqual(bench["exit_code"], 0)
        self.assertEqual(bench["summary"]["rows"], 120000)
        self.assertEqual(bench["summary"]["read_queries"], 1200)
        self.assertEqual(bench["summary"]["write_updates"], 240)
        self.assertEqual(bench["summary"]["write_transaction_samples"], 239)
        self.assertEqual(bench["summary"]["read_latency_ms"]["samples"], 1200)
        self.assertEqual(bench["summary"]["write_transaction_latency_ms"]["samples"], 239)
        self.assertTrue(bench["summary"]["synchronization"]["no_artificial_sleep"])
        self.assertTrue(bench["summary"]["content_digest_match"])
        dumped = json.dumps(valid)
        self.assertNotIn(PRIVATE_MARKER, dumped)
        self.assertNotIn(str(HERE), dumped)
        self.assertNotIn("/Volumes", dumped)

        bad_cases = [
            (
                di.ExecResult(
                    0,
                    json.dumps(
                        make_benchmark_report(metrics=make_benchmark_metrics(rows=119999))
                    ),
                    1.0,
                ),
                "incomplete_output",
                5,
            ),
            (
                di.ExecResult(0, json.dumps(make_benchmark_report(status="failed")), 1.0),
                "benchmark_failure",
                4,
            ),
            (
                di.ExecResult(0, json.dumps({"format": "bad", "status": "ok"}), 1.0),
                "invalid_output",
                5,
            ),
            (
                di.ExecResult(0, json.dumps(make_benchmark_report()), 1.0),
                "ok",
                0,
            ),
            (
                di.ExecResult(1, json.dumps(make_benchmark_report()), 1.0),
                "execution_error",
                6,
            ),
            (
                di.ExecResult(-9, "", 0.0, "timeout"),
                "timeout",
                7,
            ),
        ]
        for result, expected_code, expected_exit in bad_cases:
            with self.subTest(code=expected_code, rc=result.returncode):
                report = di.run_benchmark_report(
                    executor=lambda argv, timeout, _r=result: _r
                )
                self.assertEqual(report["error_code"], expected_code)
                self.assertEqual(report["exit_code"], expected_exit)

        metrics = make_benchmark_metrics()
        metrics["workload"]["no_artificial_sleep"] = False
        no_sleep = di.run_benchmark_report(
            executor=lambda argv, timeout: di.ExecResult(
                0, json.dumps(make_benchmark_report(metrics=metrics)), 1.0
            )
        )
        self.assertEqual(no_sleep["error_code"], "incomplete_output")
        metrics2 = make_benchmark_metrics()
        metrics2["backup_restore"]["content_digest_match"] = False
        digest_bad = di.run_benchmark_report(
            executor=lambda argv, timeout: di.ExecResult(
                0, json.dumps(make_benchmark_report(metrics=metrics2)), 1.0
            )
        )
        self.assertEqual(digest_bad["error_code"], "incomplete_output")

    def test_acceptance_positive_runs_all_groups_and_benchmark(self) -> None:
        calls: list[tuple[list[str], float]] = []

        def execute(argv, timeout):
            calls.append((argv, timeout))
            return default_executor()(argv, timeout)

        report = di.run_acceptance(executor=execute)
        self.assertTrue(report["ok"])
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["error_code"], "ok")
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(len(calls), 30 + 28 + 1)
        self.assertEqual(
            len([g for g in report["groups"] if g["category"] == "test"]), 30
        )
        self.assertEqual(
            len([g for g in report["groups"] if g["category"] == "drill"]), 28
        )
        self.assertEqual(report["summary"]["original_tests_required"], 72)
        self.assertEqual(report["summary"]["original_tests_run"], 72)
        self.assertEqual(report["summary"]["original_tests_passed"], 72)
        self.assertEqual(report["summary"]["original_scenarios_required"], 28)
        self.assertEqual(report["summary"]["original_scenarios_run"], 28)
        self.assertEqual(report["summary"]["original_scenarios_passed"], 28)
        self.assertEqual(report["summary"]["new_tests_run"], 11 + 15 + 9 + 8 + 10 + 15 + 9 + 10 + 13 + 13 + 12 + 12 + 12 + 14 + 14 + 16 + 17 + 18 + 15 + 15 + 15 + 15 + 15 + 18 + 15)
        self.assertEqual(report["summary"]["new_tests_passed"], 11 + 15 + 9 + 8 + 10 + 15 + 9 + 10 + 13 + 13 + 12 + 12 + 12 + 14 + 14 + 16 + 17 + 18 + 15 + 15 + 15 + 15 + 15 + 18 + 15)
        self.assertEqual(report["summary"]["benchmark_status"], "passed")
        self.assertEqual(report["summary"]["benchmark_rows"], 120000)
        self.assertTrue(all(report["acceptance_checks"].values()))
        self.assertEqual(report["summary"]["tests"]["duration_ms"], 30.0)
        self.assertEqual(report["summary"]["drills"]["duration_ms"], 28.0)
        self.assertEqual(
            report["summary"]["tests"]["duration_ms"],
            round(
                sum(
                    g["duration_ms"]
                    for g in report["groups"]
                    if g["category"] == "test"
                ),
                3,
            ),
        )
        self.assertEqual(
            report["summary"]["drills"]["duration_ms"],
            round(
                sum(
                    g["duration_ms"]
                    for g in report["groups"]
                    if g["category"] == "drill"
                ),
                3,
            ),
        )
        self.assertEqual(report["benchmark"]["duration_ms"], 1.0)
        self.assertEqual(report["benchmark"]["summary"]["rows"], 120000)
        for group in report["groups"]:
            self.assertEqual(group["status"], "passed")
            self.assertEqual(group["error_code"], "ok")
            self.assertIsInstance(group["duration_ms"], (int, float))
            self.assertEqual(group["exit_code"], 0)
            if group["category"] == "test":
                self.assertGreater(group["tests_run"], 0)
            else:
                self.assertGreater(group["scenarios_run"], 0)
        verified_entries = {Path(argv[4]).name for argv, _ in calls}
        self.assertEqual(
            verified_entries,
            {
                "integrity_drill.py",
                "migration_drill.py",
                "lifecycle_drill.py",
                "recovery_drill.py",
                "maintenance_drill.py",
                "test_common_drill.py",
                "test_data_integrity.py",
                "stress_drill.py",
                "compat_drill.py",
                "contract_drill.py",
                "health_drill.py",
                "wal_snapshot_drill.py",
                "logical_consistency_drill.py",
                "fts_diagnostic_drill.py",
                "wal_crash_drill.py",
                "wal_generational_drill.py",
                "wal_conflict_retry_drill.py",
                "idempotent_write_drill.py",
                "outbox_inbox_drill.py",
                "crash_idempotency_drill.py",
                "pagination_recovery_drill.py",
                "sync_consistency_drill.py",
                "snapshot_audit_drill.py",
                "page_audit_drill.py",
                "receiver_audit_drill.py",
                "batch_page_drill.py",
                "progress_reconciliation_drill.py",
                "app_schema_audit_drill.py",
                "historical_migration_drill.py",
                "profile_backup_drill.py",
            },
        )
        benchmark_calls = [argv for argv, _ in calls if argv[5:] == ["benchmark"]]
        self.assertEqual(len(benchmark_calls), 1)
        self.assertEqual(Path(benchmark_calls[0][4]).name, "maintenance_drill.py")
        dumped = json.dumps(report)
        self.assertNotIn(PRIVATE_MARKER, dumped)
        self.assertNotIn(str(HERE), dumped)
        self.assertNotIn("/Volumes", dumped)

    def test_acceptance_propagates_failures_and_missing_results(self) -> None:
        d01 = di.GROUP_MAP["d01"]
        d05 = di.GROUP_MAP["d05-d06"]
        d10 = di.GROUP_MAP["d10"]
        bad_scenarios = {
            name: {"passed": name != "d06_fault_recovery"}
            for name in d05.expected_scenarios
        }
        cases = [
            (
                {("test", "d01"): di.ExecResult(
                    1, json.dumps(make_test_report(d01, failures=1)), 1.0
                )},
                "test_failure",
                3,
            ),
            (
                {("drill", "d05-d06"): di.ExecResult(
                    0, json.dumps(make_drill_report(d05, bad_scenarios)), 1.0
                )},
                "scenario_failure",
                4,
            ),
            (
                {("benchmark",): di.ExecResult(
                    0, json.dumps(make_benchmark_report(status="failed")), 1.0
                )},
                "benchmark_failure",
                4,
            ),
            (
                {("test", "d10"): di.ExecResult(
                    0, json.dumps(make_test_report(d10, tests_run=9)), 1.0
                )},
                "incomplete_output",
                5,
            ),
            (
                {("test", "d10"): di.ExecResult(
                    0, "malformed-json", 1.0
                )},
                "invalid_output",
                5,
            ),
            (
                {("benchmark",): di.ExecResult(
                    -9, "", 0.0, "timeout"
                )},
                "timeout",
                7,
            ),
        ]
        for overrides, expected_code, expected_exit in cases:
            with self.subTest(code=expected_code):
                report = di.run_acceptance(
                    executor=default_executor(overrides)
                )
                self.assertFalse(report["ok"])
                self.assertEqual(report["status"], "failed")
                self.assertEqual(report["error_code"], expected_code)
                self.assertEqual(report["exit_code"], expected_exit)
                self.assertFalse(all(report["acceptance_checks"].values()))
                self.assertNotIn(PRIVATE_MARKER, json.dumps(report))
        failure_durations = di.run_acceptance(
            executor=default_executor(
                {
                    ("test", "d01"): di.ExecResult(
                        1, json.dumps(make_test_report(d01, failures=1)), 2.5
                    ),
                    ("drill", "d05-d06"): di.ExecResult(
                        0, json.dumps(make_drill_report(d05, bad_scenarios)), 2.25
                    ),
                }
            )
        )
        self.assertFalse(failure_durations["ok"])
        self.assertEqual(
            failure_durations["summary"]["tests"]["duration_ms"], 31.5
        )
        self.assertEqual(
            failure_durations["summary"]["drills"]["duration_ms"], 29.25
        )
        raised = di.run_acceptance(
            executor=lambda argv, timeout: (_ for _ in ()).throw(RuntimeError("boom"))
        )
        self.assertEqual(raised["error_code"], "execution_error")
        self.assertEqual(raised["exit_code"], 6)
        self.assertNotIn("boom", json.dumps(raised))

    def test_test_group_preserves_real_exit_code_and_report_exit_code(self) -> None:
        spec = di.GROUP_MAP["d10"]

        def run_with(result):
            return di.run_test_groups(
                ["d10"], executor=lambda argv, timeout: result
            )

        # Report claims success/exit 0, but real process exit is 7: keep real value.
        mismatch = run_with(
            di.ExecResult(7, json.dumps(make_test_report(spec)), 1.0)
        )
        group = mismatch["groups"][0]
        self.assertEqual(group["exit_code"], 7)
        self.assertEqual(group["report_exit_code"], 0)
        self.assertEqual(group["error_code"], "execution_error")
        self.assertEqual(mismatch["exit_code"], 6)
        self.assertFalse(mismatch["ok"])

        # Report claims failure/exit 1, but real process exit is 0: preserve 0,
        # keep report_exit_code 1, and overall must remain failed/nonzero.
        contradiction = run_with(
            di.ExecResult(0, json.dumps(make_test_report(spec, failures=1)), 1.0)
        )
        group2 = contradiction["groups"][0]
        self.assertEqual(group2["exit_code"], 0)
        self.assertEqual(group2["report_exit_code"], 1)
        self.assertEqual(group2["error_code"], "test_failure")
        self.assertEqual(contradiction["exit_code"], 3)
        self.assertFalse(contradiction["ok"])

        # Both nonzero but different: preserve real exit 9 and report exit 1.
        both_nonzero = run_with(
            di.ExecResult(9, json.dumps(make_test_report(spec, failures=1)), 1.0)
        )
        group3 = both_nonzero["groups"][0]
        self.assertEqual(group3["exit_code"], 9)
        self.assertEqual(group3["report_exit_code"], 1)
        self.assertEqual(group3["error_code"], "test_failure")
        self.assertEqual(both_nonzero["exit_code"], 3)

        # Spawn-style None real exit is preserved and cannot pass.
        none_exit = run_with(
            di.ExecResult(
                returncode=None,
                stdout=json.dumps(make_test_report(spec)),
                duration_ms=1.0,
            )
        )
        group4 = none_exit["groups"][0]
        self.assertIsNone(group4["exit_code"])
        self.assertEqual(group4["report_exit_code"], 0)
        self.assertEqual(group4["error_code"], "execution_error")
        self.assertEqual(none_exit["exit_code"], 6)

        # Invalid output keeps the real exit code and no report value.
        invalid = run_with(di.ExecResult(4, "not-json", 1.0))
        self.assertEqual(invalid["groups"][0]["exit_code"], 4)
        self.assertIsNone(invalid["groups"][0]["report_exit_code"])
        self.assertEqual(invalid["error_code"], "invalid_output")

    def test_strict_child_json_decoding_and_nested_type_robustness(self) -> None:
        spec = di.GROUP_MAP["d10"]
        base_report = make_test_report(spec)
        base_json = json.dumps(base_report)

        def run_test(stdout: str):
            return di.run_test_groups(
                ["d10"],
                executor=lambda argv, timeout: di.ExecResult(0, stdout, 1.0),
            )

        duplicate = '{"format":"' + cd.UNITTEST_REPORT_FORMAT + '","format":"' + cd.UNITTEST_REPORT_FORMAT + '"}'
        nan_payload = base_json.replace('"duration_ms": 1.0', '"duration_ms": NaN')
        assert nan_payload != base_json
        inf_payload = base_json.replace('"duration_ms": 1.0', '"duration_ms": Infinity')
        assert inf_payload != base_json
        ninf_payload = base_json.replace('"duration_ms": 1.0', '"duration_ms": -Infinity')
        assert ninf_payload != base_json
        overflow_payload = base_json.replace('"duration_ms": 1.0', '"duration_ms": 1e999')
        assert overflow_payload != base_json
        huge_payload = base_json.replace(
            '"tests_run": 11',
            '"tests_run": 999999999999999999999999999999999999999',
        )
        assert huge_payload != base_json
        bad_payloads = [
            duplicate,
            nan_payload,
            inf_payload,
            ninf_payload,
            overflow_payload,
            huge_payload,
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload[:40]):
                report = run_test(payload)
                self.assertEqual(report["error_code"], "invalid_output")
                self.assertEqual(report["exit_code"], 5)
                self.assertFalse(report["ok"])
                self.assertIsNone(report["groups"][0]["report_exit_code"])
                self.assertIsNotNone(json.dumps(report))

        # Benchmark nested wrong types must never raise from _benchmark_summary.
        nested_variants = []
        for key in (
            "scale",
            "workload",
            "query_latency",
            "write_transaction_latency",
            "throughput",
            "wal",
            "backup_restore",
            "process_peak_rss",
        ):
            for bad in (None, [], "string"):
                metrics = make_benchmark_metrics()
                metrics[key] = bad
                nested_variants.append(metrics)
        for bad_handshake in (None, [], "x", 1):
            metrics = make_benchmark_metrics()
            metrics["workload"]["handshake_invariants"] = bad_handshake
            nested_variants.append(metrics)
        for metrics in nested_variants:
            report = di.run_benchmark_report(
                executor=lambda argv, timeout, _m=metrics: di.ExecResult(
                    0, json.dumps(make_benchmark_report(metrics=_m)), 1.0
                )
            )
            self.assertEqual(report["error_code"], "invalid_output")
            self.assertEqual(report["exit_code"], 5)
            self.assertEqual(report["benchmark"]["error_code"], "invalid_output")
            self.assertNotIn(PRIVATE_MARKER, json.dumps(report))
            self.assertIsNotNone(json.dumps(report))

        # Duplicate/NaN benchmark JSON is rejected by strict decoding.
        benchmark_json = json.dumps(make_benchmark_report())
        bench_nan = benchmark_json.replace('"p50_ms": 0.1', '"p50_ms": NaN')
        bench_overflow = benchmark_json.replace('"p50_ms": 0.1', '"p50_ms": 1e999')
        assert bench_nan != benchmark_json and bench_overflow != benchmark_json
        for payload in (
            '{"format":"' + di.BENCHMARK_REPORT_FORMAT + '","format":"' + di.BENCHMARK_REPORT_FORMAT + '"}',
            bench_nan,
            bench_overflow,
        ):
            report = di.run_benchmark_report(
                executor=lambda argv, timeout, _p=payload: di.ExecResult(0, _p, 1.0)
            )
            self.assertEqual(report["error_code"], "invalid_output")
            self.assertEqual(report["benchmark"]["error_code"], "invalid_output")

        # Drill unknown/arbitrary scenario keys must never be echoed.
        drill_spec = di.GROUP_MAP["d01"]
        expected = list(drill_spec.expected_scenarios)
        malicious_names = ["/abs/private-secret", PRIVATE_MARKER, "../escape"]
        scenarios = {name: {"passed": True} for name in expected[:-1]}
        scenarios[malicious_names[0]] = {"passed": True, "path": str(HERE)}
        scenarios[malicious_names[1]] = {"passed": True}
        report = di.run_drill_groups(
            ["d01"],
            executor=lambda argv, timeout: di.ExecResult(
                0, json.dumps(make_drill_report(drill_spec, scenarios)), 1.0
            ),
        )
        self.assertEqual(report["error_code"], "invalid_output")
        self.assertEqual(report["groups"][0]["scenario_names"], [])
        dumped = json.dumps(report)
        for forbidden in malicious_names + [str(HERE), "/Volumes"]:
            self.assertNotIn(forbidden, dumped)
        # Missing whitelist scenario only reports whitelist names.
        missing = {name: {"passed": True} for name in expected[:-1]}
        report2 = di.run_drill_groups(
            ["d01"],
            executor=lambda argv, timeout: di.ExecResult(
                0, json.dumps(make_drill_report(drill_spec, missing)), 1.0
            ),
        )
        self.assertEqual(report2["error_code"], "incomplete_output")
        self.assertEqual(report2["groups"][0]["scenario_names"], expected[:-1])
        # Malformed nested scenario values and duplicate drill JSON are invalid.
        malformed = {name: {"passed": "yes"} for name in expected}
        for payload in (
            json.dumps(make_drill_report(drill_spec, malformed)),
            '{"format":"x","format":"y","status":"ok","scenarios":{}}',
            '{"format":"' + str(drill_spec.drill_format) + '","status":"ok","scenarios":{"normal":{}}}',
        ):
            report3 = di.run_drill_groups(
                ["d01"],
                executor=lambda argv, timeout, _p=payload: di.ExecResult(0, _p, 1.0),
            )
            self.assertEqual(report3["error_code"], "invalid_output")
            self.assertIsNotNone(json.dumps(report3))

    def test_test_and_benchmark_count_invariants_negative(self) -> None:
        spec = di.GROUP_MAP["d10"]

        def run_test(report_obj):
            return di.run_test_groups(
                ["d10"],
                executor=lambda argv, timeout: di.ExecResult(
                    0, json.dumps(report_obj), 1.0
                ),
            )

        # Arithmetic self-consistency failures.
        bad = make_test_report(spec)
        bad["tests_passed"] = 8
        bad["skipped"] = 1
        self.assertEqual(run_test(bad)["error_code"], "invalid_output")
        missing_field = make_test_report(spec)
        del missing_field["expected_failures"]
        self.assertEqual(run_test(missing_field)["error_code"], "invalid_output")
        missing_extra = make_test_report(spec)
        del missing_extra["unexpected_successes"]
        self.assertEqual(run_test(missing_extra)["error_code"], "invalid_output")
        # Expected failures / skipped / unexpected successes cannot pass.
        expected_fail = make_test_report(
            spec, expected_failures=1, successful=True
        )
        report_ef = run_test(expected_fail)
        self.assertEqual(report_ef["error_code"], "incomplete_output")
        self.assertFalse(report_ef["ok"])
        skipped = make_test_report(spec, skipped=1, successful=True)
        report_sk = run_test(skipped)
        self.assertEqual(report_sk["error_code"], "incomplete_output")
        degenerate = make_test_report(
            spec, tests_run=1, skipped=1, successful=True
        )
        report_dg = run_test(degenerate)
        self.assertFalse(report_dg["ok"])
        self.assertEqual(report_dg["error_code"], "incomplete_output")
        unexpected = make_test_report(
            spec, unexpected_successes=1, successful=True
        )
        report_ue = run_test(unexpected)
        self.assertEqual(report_ue["error_code"], "test_failure")
        self.assertFalse(report_ue["ok"])

        def run_bench(metrics):
            return di.run_benchmark_report(
                executor=lambda argv, timeout, _m=metrics: di.ExecResult(
                    0, json.dumps(make_benchmark_report(metrics=_m)), 1.0
                )
            )

        # Exact fixed scale/counts instead of rough minimums.
        for metrics in (
            make_benchmark_metrics(rows=130000),
            make_benchmark_metrics(rows=119999),
            make_benchmark_metrics(reads=1100),
            make_benchmark_metrics(writes=200),
        ):
            report = run_bench(metrics)
            self.assertEqual(report["error_code"], "incomplete_output")
            self.assertEqual(report["exit_code"], 5)
        mismatched_active = make_benchmark_metrics()
        mismatched_active["scale"]["active_rows"] += 1
        self.assertEqual(run_bench(mismatched_active)["error_code"], "incomplete_output")
        mismatched_samples = make_benchmark_metrics()
        mismatched_samples["query_latency"]["samples"] = 1199
        self.assertEqual(run_bench(mismatched_samples)["error_code"], "incomplete_output")
        mismatched_wtx = make_benchmark_metrics()
        mismatched_wtx["workload"]["write_transaction_samples"] = 238
        self.assertEqual(run_bench(mismatched_wtx)["error_code"], "incomplete_output")
        bad_version = make_benchmark_metrics()
        bad_version["workload"]["handshake_invariants"]["postcommit_new_version"] = 1
        self.assertEqual(run_bench(bad_version)["error_code"], "incomplete_output")
        negative_version = make_benchmark_metrics()
        negative_version["workload"]["handshake_invariants"]["precommit_old_version"] = -1
        self.assertEqual(run_bench(negative_version)["error_code"], "invalid_output")
        zero_handshake = make_benchmark_metrics()
        zero_handshake["workload"]["handshake_invariants"][
            "first_commit_inside_reader_window"
        ] = False
        self.assertEqual(run_bench(zero_handshake)["error_code"], "incomplete_output")
        zero_digest = make_benchmark_metrics()
        zero_digest["backup_restore"]["content_digest_match"] = False
        self.assertEqual(run_bench(zero_digest)["error_code"], "incomplete_output")
        # Non-finite/negative numbers in summary validation.
        for mutate in (
            lambda m: m["query_latency"].__setitem__("p50_ms", float("nan")),
            lambda m: m["query_latency"].__setitem__("p95_ms", float("inf")),
            lambda m: m["write_transaction_latency"].__setitem__("p99_ms", -0.1),
            lambda m: m["throughput"].__setitem__("read_throughput_qps", float("nan")),
            lambda m: m["throughput"].__setitem__(
                "write_throughput_updates_per_sec", float("inf")
            ),
            lambda m: m["backup_restore"].__setitem__("backup_ms", -1.0),
            lambda m: m["process_peak_rss"].__setitem__("bytes", float("inf")),
        ):
            metrics = make_benchmark_metrics()
            mutate(metrics)
            summary, error = di._benchmark_summary(metrics)
            self.assertIsNone(summary)
            self.assertEqual(error, "invalid_output")
            report = run_bench(metrics)
            self.assertEqual(report["error_code"], "invalid_output")
            self.assertFalse(report["ok"])

    def test_cli_actual_positive_invalid_args_help_and_privacy(self) -> None:
        entry = str(HERE / "data_integrity.py")

        def call(*args: str):
            return subprocess.run(
                [sys.executable, "-B", "-W", "error", entry, *args],
                capture_output=True,
                text=True,
                timeout=60,
                cwd=str(HERE),
                env={**__import__("os").environ, "PYTHONDONTWRITEBYTECODE": "1"},
                check=False,
            )

        help_proc = call("--help")
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        self.assertIn("Available groups", help_proc.stdout)
        self.assertIn("d10", help_proc.stdout)
        self.assertIn("benchmark", help_proc.stdout)

        list_proc = call("list")
        self.assertEqual(list_proc.returncode, 0, list_proc.stderr)
        self.assertEqual(list_proc.stderr, "")
        listed = json.loads(list_proc.stdout)
        self.assertEqual(listed["format"], di.REPORT_FORMAT)
        self.assertEqual(listed["format_version"], 1)
        self.assertEqual(listed["command"], "list")
        self.assertTrue(listed["ok"])
        self.assertNotIn(str(HERE), list_proc.stdout)
        self.assertNotIn("/Volumes", list_proc.stdout)

        test_proc = call("test", "d10")
        self.assertEqual(test_proc.returncode, 0, test_proc.stderr)
        self.assertEqual(test_proc.stderr, "")
        tested = json.loads(test_proc.stdout)
        self.assertEqual(tested["command"], "test")
        self.assertTrue(tested["ok"])
        self.assertEqual(tested["requested_groups"], ["d10"])
        self.assertEqual(len(tested["groups"]), 1)
        self.assertEqual(tested["groups"][0]["group"], "d10")
        self.assertEqual(tested["groups"][0]["tests_run"], 11)
        self.assertEqual(tested["groups"][0]["tests_passed"], 11)
        self.assertNotIn(PRIVATE_MARKER, test_proc.stdout)
        self.assertNotIn(str(HERE), test_proc.stdout)
        self.assertNotIn("/Volumes", test_proc.stdout)

        invalid_proc = call("test", "d99")
        self.assertEqual(invalid_proc.returncode, 2)
        self.assertEqual(invalid_proc.stderr, "")
        invalid = json.loads(invalid_proc.stdout)
        self.assertEqual(invalid["error_code"], "invalid_argument")
        self.assertEqual(invalid["exit_code"], 2)
        self.assertFalse(invalid["ok"])
        self.assertNotIn("d99", invalid_proc.stdout)
        self.assertNotIn(str(HERE), invalid_proc.stdout)

        no_drill = call("drill", "d10")
        self.assertEqual(no_drill.returncode, 2)
        self.assertEqual(json.loads(no_drill.stdout)["error_code"], "invalid_argument")

        extra_arg = call("benchmark", "extra")
        self.assertEqual(extra_arg.returncode, 2)
        self.assertEqual(json.loads(extra_arg.stdout)["error_code"], "invalid_argument")


if __name__ == "__main__":
    if sys.argv[1:] == ["--json"]:
        raise SystemExit(cd.run_unittest_cli(HERE, Path(__file__).name, json_output=True))
    if sys.argv[1:]:
        raise SystemExit("usage: test_data_integrity.py [--json]")
    unittest.main(verbosity=2)
