#!/usr/bin/env python3
"""D11 数据可靠性演练统一入口与一键验收。

固定白名单仅允许运行本目录已绑定的本地任务组（D01–D34）和固定 120000 行基准；
CLI 不接受外部路径、脚本、任意命令或 shell 参数。所有子进程均为固定本地入口，
带超时、进程组清理与字节码禁用；输出仅为机读、版本化 JSON，不回显原始日志。
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import math
import os
import platform
import signal
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402

REPORT_FORMAT = "u-aetheria.data-integrity-report-v1"
REPORT_VERSION = 1
BENCHMARK_REPORT_FORMAT = "u-aetheria.maintenance-benchmark-report-v1"
EXPECTED_BENCHMARK_ROWS = 120000
EXPECTED_BENCHMARK_READS = 1200
EXPECTED_BENCHMARK_WRITES = 240
MIN_BENCHMARK_ROWS = EXPECTED_BENCHMARK_ROWS
MIN_BENCHMARK_READS = EXPECTED_BENCHMARK_READS
MIN_BENCHMARK_WRITES = EXPECTED_BENCHMARK_WRITES
TEST_TIMEOUT_SECONDS = 120.0
DRILL_TIMEOUT_SECONDS = 180.0
BENCHMARK_TIMEOUT_SECONDS = 180.0

ERROR_EXIT_CODES = {
    "ok": 0,
    "invalid_argument": 2,
    "test_failure": 3,
    "scenario_failure": 4,
    "benchmark_failure": 4,
    "invalid_output": 5,
    "incomplete_output": 5,
    "execution_error": 6,
    "timeout": 7,
}
ERROR_PRIORITY = (
    "invalid_argument",
    "timeout",
    "execution_error",
    "invalid_output",
    "incomplete_output",
    "benchmark_failure",
    "scenario_failure",
    "test_failure",
)
ERROR_MESSAGES = {
    "ok": "success",
    "invalid_argument": "invalid command or argument",
    "test_failure": "one or more test groups reported test failures",
    "scenario_failure": "one or more drill scenarios failed",
    "benchmark_failure": "full benchmark failed",
    "invalid_output": "task output was invalid or malformed",
    "incomplete_output": "task output was incomplete or missed required results",
    "execution_error": "task process failed to execute correctly",
    "timeout": "task exceeded its execution timeout",
}


@dataclasses.dataclass(frozen=True)
class GroupSpec:
    group: str
    title: str
    test_entry: str
    test_entry_kind: str  # "module_cli" or "test_file"
    test_pattern: str
    expected_tests: int
    drill_entry: str | None = None
    drill_format: str | None = None
    expected_scenarios: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()


SPECS: tuple[GroupSpec, ...] = (
    GroupSpec(
        group="d01",
        title="D01 backup/restore",
        test_entry="integrity_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_integrity_drill.py",
        expected_tests=18,
        drill_entry="integrity_drill.py",
        drill_format="u-aetheria-sqlite-drill-report-v1",
        expected_scenarios=(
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
        ),
        aliases=("d01",),
    ),
    GroupSpec(
        group="d02",
        title="D02 isolated migration",
        test_entry="migration_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_migration_drill.py",
        expected_tests=14,
        drill_entry="migration_drill.py",
        drill_format="u-aetheria-isolated-migration-drill-report-v1",
        expected_scenarios=(
            "v23_to_25",
            "v24_to_25",
            "v25_idempotent",
            "sql_failure_rollback_recover",
            "deterministic_interruption_recover",
            "rejections",
        ),
        aliases=("d02",),
    ),
    GroupSpec(
        group="d03-d04",
        title="D03/D04 export-import + storage reclaim",
        test_entry="lifecycle_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_lifecycle_drill.py",
        expected_tests=16,
        drill_entry="lifecycle_drill.py",
        drill_format="u-aetheria-lifecycle-dry-run-report-v1",
        expected_scenarios=(
            "d03_export_import",
            "d03_rejections",
            "d03_interruption",
            "d04_space_reclaim",
            "d04_rejections_interruption",
        ),
        aliases=("d03", "d04"),
    ),
    GroupSpec(
        group="d05-d06",
        title="D05/D06 deletion/revocation + fault recovery",
        test_entry="recovery_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_recovery_drill.py",
        expected_tests=13,
        drill_entry="recovery_drill.py",
        drill_format="u-aetheria.recovery-drill-report-v1",
        expected_scenarios=(
            "d05_propagation_recovery",
            "d05_authority_rejections",
            "d06_fault_recovery",
        ),
        aliases=("d05", "d06"),
    ),
    GroupSpec(
        group="d07-d09",
        title="D07-D09 benchmark + rotation + index maintenance",
        test_entry="maintenance_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_maintenance_drill.py",
        expected_tests=11,
        drill_entry="maintenance_drill.py",
        drill_format="u-aetheria.maintenance-drill-report-v1",
        expected_scenarios=(
            "d07_benchmark",
            "d08_backup_rotation",
            "d09_index_maintenance",
        ),
        aliases=("d07", "d08", "d09"),
    ),
    GroupSpec(
        group="d10",
        title="D10 shared foundation",
        test_entry="test_common_drill.py",
        test_entry_kind="test_file",
        test_pattern="test_common_drill.py",
        expected_tests=11,
        aliases=("d10",),
    ),
    GroupSpec(
        group="d11",
        title="D11 unified CLI",
        test_entry="test_data_integrity.py",
        test_entry_kind="test_file",
        test_pattern="test_data_integrity.py",
        expected_tests=15,
        aliases=("d11",),
    ),
    GroupSpec(
        group="d12",
        title="D12 continuous stress + resource observation (quick drill; fixed 1800s soak separate)",
        test_entry="stress_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_stress_drill.py",
        expected_tests=9,
        drill_entry="stress_drill.py",
        drill_format="u-aetheria.stress-drill-report-v1",
        expected_scenarios=("d12_quick_stress",),
        aliases=("d12",),
    ),
    GroupSpec(
        group="d13",
        title="D13 cross-version backup compatibility + migration recovery",
        test_entry="compat_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_compat_drill.py",
        expected_tests=8,
        drill_entry="compat_drill.py",
        drill_format="u-aetheria.compat-drill-report-v1",
        expected_scenarios=(
            "v23_roundtrip",
            "v24_roundtrip",
            "v25_roundtrip",
            "rejections",
            "interruption_retry",
        ),
        aliases=("d13",),
    ),
    GroupSpec(
        group="d14",
        title="D14 Core data engineering contract + synthetic adapter",
        test_entry="contract_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_contract_drill.py",
        expected_tests=10,
        drill_entry="contract_drill.py",
        drill_format="u-aetheria.core-contract-drill-report-v1",
        expected_scenarios=(
            "contract_surface_and_versions",
            "scope_fields_permissions",
            "activation_and_error_mapping",
            "sanitization_and_source_protection",
        ),
        aliases=("d14",),
    ),
    GroupSpec(
        group="d15",
        title="D15 database health diagnostics + sanitized report",
        test_entry="health_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_health_drill.py",
        expected_tests=15,
        drill_entry="health_drill.py",
        drill_format="u-aetheria.db-health-drill-report-v1",
        expected_scenarios=(
            "healthy_diagnosis_report",
            "fault_classification",
            "unsafe_paths_and_failure_protection",
            "sensitive_content_redaction",
        ),
        aliases=("d15",),
    ),
    GroupSpec(
        group="d16",
        title="D16 managed WAL isolated snapshot diagnosis",
        test_entry="wal_snapshot_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_wal_snapshot_drill.py",
        expected_tests=9,
        drill_entry="wal_snapshot_drill.py",
        drill_format="u-aetheria.wal-snapshot-drill-report-v1",
        expected_scenarios=(
            "wal_snapshot_isolation",
            "d15_snapshot_diagnosis",
            "source_path_and_failure_protection",
            "busy_timeout_and_cleanup",
        ),
        aliases=("d16",),
    ),
    GroupSpec(
        group="d17",
        title="D17 independent logical consistency diagnosis",
        test_entry="logical_consistency_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_logical_consistency_drill.py",
        expected_tests=10,
        drill_entry="logical_consistency_drill.py",
        drill_format="u-aetheria.logical-consistency-drill-report-v1",
        expected_scenarios=(
            "baseline_healthy_and_watermark",
            "logical_corruption_with_physical_ok",
            "baseline_rejections_and_version_scope",
            "d16_snapshot_logical_handoff",
        ),
        aliases=("d17",),
    ),
    GroupSpec(
        group="d18",
        title="D18 FTS5 integrity and real MATCH consistency",
        test_entry="fts_diagnostic_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_fts_diagnostic_drill.py",
        expected_tests=13,
        drill_entry="fts_diagnostic_drill.py",
        drill_format="u-aetheria.fts-diagnostic-drill-report-v1",
        expected_scenarios=(
            "healthy_fts_consistency",
            "business_logic_and_index_drift",
            "inverted_corruption_with_select_ok",
            "trust_source_and_capability_safety",
            "mixed_unicode61_scope_isolation",
        ),
        aliases=("d18",),
    ),
    GroupSpec(
        group="d19",
        title="D19 WAL transaction crash atomicity",
        test_entry="wal_crash_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_wal_crash_drill.py",
        expected_tests=13,
        drill_entry="wal_crash_drill.py",
        drill_format="u-aetheria.wal-crash-drill-report-v1",
        expected_scenarios=(
            "crash_precommit_old_state",
            "crash_after_commit_new_state",
            "retry_reopen_idempotence",
            "non_atomic_split_and_safety",
            "cold_reopen_and_write_replay_boundary",
            "reader_blocks_checkpoint_recovery",
        ),
        aliases=("d19",),
    ),
    GroupSpec(
        group="d20",
        title="D20 WAL generational readers and checkpoint progression",
        test_entry="wal_generational_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_wal_generational_drill.py",
        expected_tests=12,
        drill_entry="wal_generational_drill.py",
        drill_format="u-aetheria.wal-generational-checkpoint-report-v1",
        expected_scenarios=(
            "generational_views_and_ordered_checkpoint",
            "out_of_order_reader_release_guard",
            "autocheckpoint_off_on_contrast",
        ),
        aliases=("d20",),
    ),
    GroupSpec(
        group="d21",
        title="D21 WAL multi-writer conflict and guarded retry",
        test_entry="wal_conflict_retry_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_wal_conflict_retry_drill.py",
        expected_tests=12,
        drill_entry="wal_conflict_retry_drill.py",
        drill_format="u-aetheria.wal-conflict-retry-report-v1",
        expected_scenarios=(
            "busy_writer_and_snapshot_upgrade_codes",
            "guarded_retry_success_stale_duplicate_and_resurrection",
            "retry_budget_cancel_midfailure_and_final_integrity",
            "post_busy_competitor_conflict_reread",
        ),
        aliases=("d21",),
    ),
    GroupSpec(
        group="d22",
        title="D22 SQLite idempotent write acceptance",
        test_entry="idempotent_write_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_idempotent_write_drill.py",
        expected_tests=12,
        drill_entry="idempotent_write_drill.py",
        drill_format="u-aetheria.idempotent-write-report-v1",
        expected_scenarios=(
            "idempotency_replay_version_and_scope",
            "concurrent_same_key_single_effect",
            "fault_rollback_response_loss_and_reopen",
        ),
        aliases=("d22",),
    ),
    GroupSpec(
        group="d23",
        title="D23 synthetic Outbox/Inbox delivery and unknown reconciliation",
        test_entry="outbox_inbox_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_outbox_inbox_drill.py",
        expected_tests=14,
        drill_entry="outbox_inbox_drill.py",
        drill_format="u-aetheria.outbox-inbox-report-v1",
        expected_scenarios=(
            "receiver_dedup_conflict_and_concurrent_delivery",
            "delivery_receipt_loss_unknown_and_reconcile",
            "safe_retry_interrupt_and_unknown_no_replay",
        ),
        aliases=("d23",),
    ),
    GroupSpec(
        group="d24",
        title="D24 idempotency/outbox process crash recovery",
        test_entry="crash_idempotency_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_crash_idempotency_drill.py",
        expected_tests=14,
        drill_entry="crash_idempotency_drill.py",
        drill_format="u-aetheria.crash-idempotency-report-v1",
        expected_scenarios=(
            "sender_crash_atomicity_and_response_recovery",
            "receiver_crash_receipt_loss_and_reconcile",
            "crash_boundary_safety_and_cleanup",
        ),
        aliases=("d24",),
    ),
    GroupSpec(
        group="d25",
        title="D25 paged incremental event receive and snapshot recovery",
        test_entry="pagination_recovery_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_pagination_recovery_drill.py",
        expected_tests=16,
        drill_entry="pagination_recovery_drill.py",
        drill_format="u-aetheria.pagination-recovery-report-v1",
        expected_scenarios=(
            "paged_incremental_replay_and_reopen",
            "resync_required_and_snapshot_recovery",
            "scope_version_tombstone_and_atomic_boundaries",
        ),
        aliases=("d25",),
    ),
    GroupSpec(
        group="d26",
        title="D26 sync read consistency and concurrent handoff",
        test_entry="sync_consistency_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_sync_consistency_drill.py",
        expected_tests=17,
        drill_entry="sync_consistency_drill.py",
        drill_format="u-aetheria.sync-consistency-report-v1",
        expected_scenarios=(
            "page_view_consistency_and_writer_handoff",
            "snapshot_watermark_rotation_view_consistency",
            "lock_timeout_error_interrupt_and_cleanup_boundaries",
        ),
        aliases=("d26",),
    ),
    GroupSpec(
        group="d27",
        title="D27 authoritative event and snapshot consistency audit",
        test_entry="snapshot_audit_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_snapshot_audit_drill.py",
        expected_tests=18,
        drill_entry="snapshot_audit_drill.py",
        drill_format="u-aetheria.snapshot-audit-report-v1",
        expected_scenarios=(
            "cleanup_checkpoint_and_corruption_detection",
            "bounded_evidence_scope_and_instance_isolation",
            "failure_rollback_recovery_and_cleanup_boundaries",
        ),
        aliases=("d27",),
    ),
    GroupSpec(
        group="d28",
        title="D28 incremental page source consistency audit",
        test_entry="page_audit_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_page_audit_drill.py",
        expected_tests=15,
        drill_entry="page_audit_drill.py",
        drill_format="u-aetheria.page-audit-report-v1",
        expected_scenarios=(
            "page_flow_duplicates_cleanup_and_incremental",
            "expanded_page_audit_detects_local_bypass_corruptions",
            "page_isolation_concurrency_interrupt_and_cleanup_boundaries",
        ),
        aliases=("d28",),
    ),
    GroupSpec(
        group="d29",
        title="D29 receiver local consistency audit",
        test_entry="receiver_audit_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_receiver_audit_drill.py",
        expected_tests=15,
        drill_entry="receiver_audit_drill.py",
        drill_format="u-aetheria.receiver-audit-report-v1",
        expected_scenarios=(
            "receiver_apply_replay_cleanup_and_generation_switch",
            "receiver_corruption_rejected_without_refresh_and_external_restore",
            "receiver_scope_isolation_refresh_failure_interrupt_and_cleanup",
        ),
        aliases=("d29",),
    ),
    GroupSpec(
        group="d30",
        title="D30 bounded batch page audit reuse",
        test_entry="batch_page_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_batch_page_drill.py",
        expected_tests=15,
        drill_entry="batch_page_drill.py",
        drill_format="u-aetheria.batch-page-report-v1",
        expected_scenarios=(
            "batch_matches_sequential_baseline_and_audit_cost",
            "batch_boundaries_has_more_and_whole_batch_rejections",
            "batch_partial_apply_reopen_response_loss_and_cleanup",
        ),
        aliases=("d30",),
    ),
    GroupSpec(
        group="d31",
        title="D31 receiver rollback detection and progress reconciliation",
        test_entry="progress_reconciliation_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_progress_reconciliation_drill.py",
        expected_tests=15,
        drill_entry="progress_reconciliation_drill.py",
        drill_format="u-aetheria.progress-reconciliation-report-v1",
        expected_scenarios=(
            "progress_advance_replay_snapshot_and_batch_partial",
            "progress_rollback_ack_corruption_and_safe_stop",
            "progress_scope_isolation_unknown_outcome_and_fault_boundaries",
        ),
        aliases=("d31",),
    ),
    GroupSpec(
        group="d32",
        title="D32 app schema compatibility read-only audit",
        test_entry="app_schema_audit_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_app_schema_audit_drill.py",
        expected_tests=15,
        drill_entry="app_schema_audit_drill.py",
        drill_format="u-aetheria.app-schema-audit-report-v1",
        expected_scenarios=(
            "schema_reference_pure_baseline_and_a94_runtime",
            "schema_structural_tamper_forged_version_and_readonly_failures",
            "v25_legal_state_local_control_business_relations_and_corruption",
        ),
        aliases=("d32",),
    ),
    GroupSpec(
        group="d33",
        title="D33 historical nonempty v20-v25 migration drill",
        test_entry="historical_migration_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_historical_migration_drill.py",
        expected_tests=18,
        drill_entry="historical_migration_drill.py",
        drill_format="u-aetheria.historical-migration-report-v1",
        expected_scenarios=(
            "historical_migration_matrix_backup_restore_and_equivalence",
            "historical_runtime_indexes_step_faults_and_interruptions",
            "historical_rejection_corruption_preflight_and_cleanup",
        ),
        aliases=("d33",),
    ),
    GroupSpec(
        group="d34",
        title="D34 full personal profile backup and isolated restore drill",
        test_entry="profile_backup_drill.py",
        test_entry_kind="module_cli",
        test_pattern="test_profile_backup_drill.py",
        expected_tests=15,
        drill_entry="profile_backup_drill.py",
        drill_format="u-aetheria.profile-backup-report-v1",
        expected_scenarios=(
            "profile_full_backup_isolated_restore_pure_wal",
            "profile_runtime_index_backup_restore_preview_and_quarantine",
            "profile_backup_rejections_integrity_and_publish_competition",
        ),
        aliases=("d34",),
    ),
)
GROUP_MAP = {spec.group: spec for spec in SPECS}
ALL_GROUPS = tuple(spec.group for spec in SPECS)
ORIGINAL_GROUPS = ("d01", "d02", "d03-d04", "d05-d06", "d07-d09")
NEW_TEST_GROUPS = ("d10", "d11", "d12", "d13", "d14", "d15", "d16", "d17", "d18", "d19", "d20", "d21", "d22", "d23", "d24", "d25", "d26", "d27", "d28", "d29", "d30", "d31", "d32", "d33", "d34")
REQUIRED_TEST_GROUPS = ORIGINAL_GROUPS + NEW_TEST_GROUPS
REQUIRED_DRILL_GROUPS = ORIGINAL_GROUPS + ("d12", "d13", "d14", "d15", "d16", "d17", "d18", "d19", "d20", "d21", "d22", "d23", "d24", "d25", "d26", "d27", "d28", "d29", "d30", "d31", "d32", "d33", "d34")
DRILL_GROUPS = tuple(spec.group for spec in SPECS if spec.drill_entry is not None)
GROUP_ALIASES: dict[str, str] = {}
for _spec in SPECS:
    GROUP_ALIASES[_spec.group] = _spec.group
    for _alias in _spec.aliases:
        GROUP_ALIASES[_alias] = _spec.group
REQUIRED_ORIGINAL_TESTS = sum(GROUP_MAP[g].expected_tests for g in ORIGINAL_GROUPS)
REQUIRED_ORIGINAL_SCENARIOS = sum(
    len(GROUP_MAP[g].expected_scenarios) for g in ORIGINAL_GROUPS
)


class UsageError(Exception):
    """无效命令行参数（不打印原始参数内容）。"""


@dataclasses.dataclass
class ExecResult:
    returncode: int | None = None
    stdout: str = ""
    duration_ms: float = 0.0
    error_code: str | None = None
    stderr_bytes: int = 0


def _platform_info() -> dict[str, str]:
    return {
        "os": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "sqlite_version": sqlite3.sqlite_version,
    }


def _base_report(command: str | None, *, started: float) -> dict[str, Any]:
    return {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "command": command,
        "synthetic_only": True,
        "status": "ok",
        "ok": True,
        "error_code": "ok",
        "exit_code": 0,
        "platform": _platform_info(),
        "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
    }


def _pick_error_code(failures: list[str]) -> str:
    if not failures:
        return "ok"
    for code in ERROR_PRIORITY:
        if code in failures:
            return code
    return "execution_error"


def _finalize(report: dict[str, Any], failures: list[str], started: float) -> dict[str, Any]:
    code = _pick_error_code(failures)
    report["status"] = "ok" if code == "ok" else "failed"
    report["ok"] = code == "ok"
    report["error_code"] = code
    report["exit_code"] = ERROR_EXIT_CODES[code]
    report["error_message"] = ERROR_MESSAGES[code]
    report["duration_ms"] = round((time.perf_counter() - started) * 1000.0, 3)
    return report


def _run_local_command(argv: list[str], timeout: float) -> ExecResult:
    started = time.perf_counter()
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(HERE),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            start_new_session=True,
        )
    except (OSError, ValueError):
        return ExecResult(
            returncode=None,
            stdout="",
            stderr_bytes=0,
            duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
            error_code="execution_error",
        )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (OSError, ProcessLookupError):
            try:
                proc.kill()
            except OSError:
                pass
        try:
            stdout, stderr = proc.communicate(timeout=5.0)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                stdout, stderr = proc.communicate(timeout=5.0)
            except subprocess.TimeoutExpired:
                stdout, stderr = "", ""
        return ExecResult(
            returncode=proc.returncode,
            stdout="",
            stderr_bytes=len(stderr.encode("utf-8", errors="replace")),
            duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
            error_code="timeout",
        )
    return ExecResult(
        returncode=proc.returncode,
        stdout=stdout,
        stderr_bytes=len(stderr.encode("utf-8", errors="replace")),
        duration_ms=round((time.perf_counter() - started) * 1000.0, 3),
        error_code=None,
    )


def _execute(
    argv: list[str],
    timeout: float,
    executor: Callable[[list[str], float], ExecResult] | None,
) -> ExecResult:
    if executor is not None:
        try:
            return executor(argv, timeout)
        except Exception:  # noqa: BLE001 - keep errors structured and private
            return ExecResult(error_code="execution_error")
    return _run_local_command(argv, timeout)


def _python_command(entry: str, *args: str) -> list[str]:
    return [sys.executable, "-B", "-W", "error", str(HERE / entry), *args]


def _test_command(spec: GroupSpec) -> list[str]:
    if spec.test_entry_kind == "module_cli":
        return _python_command(spec.test_entry, "test", "--json")
    return _python_command(spec.test_entry, "--json")


def _drill_command(spec: GroupSpec) -> list[str]:
    if spec.drill_entry is None:
        raise UsageError("group has no drill")
    return _python_command(spec.drill_entry, "drill")


def _benchmark_command() -> list[str]:
    return _python_command("maintenance_drill.py", "benchmark")


def _decode_child_json(stdout: str) -> tuple[Any, str | None]:
    if not isinstance(stdout, str):
        return None, "invalid_output"
    try:
        return cd.strict_json_loads(stdout), None
    except (ValueError, TypeError, RecursionError):
        return None, "invalid_output"


def _is_nonneg_int(value: Any) -> bool:
    return cd.is_int(value) and value >= 0


def _is_nonneg_finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    return value >= 0


def _validate_unittest_report(
    report: Any, spec: GroupSpec
) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(report, dict):
        return None, "invalid_output"
    if (
        report.get("format") != cd.UNITTEST_REPORT_FORMAT
        or not cd.is_int(report.get("format_version"))
        or report.get("format_version") != cd.UNITTEST_REPORT_VERSION
        or report.get("suite") != spec.test_pattern
        or report.get("status") not in ("ok", "failed")
        or not isinstance(report.get("successful"), bool)
    ):
        return None, "invalid_output"
    if report["status"] != ("ok" if report["successful"] else "failed"):
        return None, "invalid_output"
    for key in (
        "tests_run",
        "tests_passed",
        "failures",
        "errors",
        "skipped",
        "expected_failures",
        "unexpected_successes",
        "exit_code",
    ):
        value = report.get(key)
        if not _is_nonneg_int(value):
            return None, "invalid_output"
    if report["exit_code"] != (0 if report["successful"] else 1):
        return None, "invalid_output"
    if report["tests_run"] != (
        report["tests_passed"]
        + report["failures"]
        + report["errors"]
        + report["skipped"]
        + report["expected_failures"]
        + report["unexpected_successes"]
    ):
        return None, "invalid_output"
    return report, None


def _run_test_group(
    spec: GroupSpec,
    *,
    executor: Callable[[list[str], float], ExecResult] | None = None,
    timeout: float = TEST_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    result = _execute(_test_command(spec), timeout, executor)
    group: dict[str, Any] = {
        "group": spec.group,
        "title": spec.title,
        "category": "test",
        "status": "failed",
        "error_code": "invalid_output",
        "exit_code": result.returncode,
        "report_exit_code": None,
        "duration_ms": round(result.duration_ms, 3),
        "tests_run": 0,
        "tests_passed": 0,
        "failures": 0,
        "errors": 0,
        "skipped": 0,
        "expected_failures": 0,
        "unexpected_successes": 0,
        "expected_tests": spec.expected_tests,
    }
    if result.error_code in ("timeout", "execution_error"):
        group["error_code"] = result.error_code
        return group
    if not result.stdout.strip():
        group["error_code"] = (
            "execution_error" if result.returncode not in (0, None) else "invalid_output"
        )
        return group
    parsed, decode_error = _decode_child_json(result.stdout)
    if parsed is None:
        group["error_code"] = decode_error or "invalid_output"
        return group
    report, validation_error = _validate_unittest_report(parsed, spec)
    if report is None:
        group["error_code"] = validation_error or "invalid_output"
        return group
    group["report_exit_code"] = report["exit_code"]
    group.update(
        tests_run=report["tests_run"],
        tests_passed=report["tests_passed"],
        failures=report["failures"],
        errors=report["errors"],
        skipped=report["skipped"],
        expected_failures=report["expected_failures"],
        unexpected_successes=report["unexpected_successes"],
    )
    if (
        not report["successful"]
        or report["status"] != "ok"
        or report["failures"] > 0
        or report["errors"] > 0
        or report["unexpected_successes"] > 0
    ):
        group["error_code"] = "test_failure"
        return group
    if report["tests_run"] == 0:
        group["error_code"] = "incomplete_output"
        return group
    if (
        report["skipped"] > 0
        or report["expected_failures"] > 0
        or report["tests_passed"] != report["tests_run"]
    ):
        group["error_code"] = "incomplete_output"
        return group
    if report["tests_run"] != spec.expected_tests:
        group["error_code"] = "incomplete_output"
        return group
    if result.returncode is None or result.returncode != report["exit_code"]:
        group["error_code"] = "execution_error"
        return group
    group["status"] = "passed"
    group["error_code"] = "ok"
    return group


def _run_drill_group(
    spec: GroupSpec,
    *,
    executor: Callable[[list[str], float], ExecResult] | None = None,
    timeout: float = DRILL_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    result = _execute(_drill_command(spec), timeout, executor)
    group: dict[str, Any] = {
        "group": spec.group,
        "title": spec.title,
        "category": "drill",
        "status": "failed",
        "error_code": "invalid_output",
        "exit_code": result.returncode,
        "duration_ms": round(result.duration_ms, 3),
        "scenarios_run": 0,
        "scenarios_passed": 0,
        "expected_scenarios": len(spec.expected_scenarios),
        "scenario_names": [],
    }
    if result.error_code in ("timeout", "execution_error"):
        group["error_code"] = result.error_code
        return group
    if not result.stdout.strip():
        group["error_code"] = (
            "execution_error" if result.returncode not in (0, None) else "invalid_output"
        )
        return group
    parsed, decode_error = _decode_child_json(result.stdout)
    if parsed is None:
        group["error_code"] = decode_error or "invalid_output"
        return group
    if not isinstance(parsed, dict):
        group["error_code"] = "invalid_output"
        return group
    if (
        parsed.get("format") != spec.drill_format
        or parsed.get("synthetic_only") is not True
        or parsed.get("status") not in ("ok", "failed")
        or not isinstance(parsed.get("scenarios"), dict)
    ):
        group["error_code"] = "invalid_output"
        return group
    scenarios = parsed["scenarios"]
    if any(
        not isinstance(detail, dict) or not isinstance(detail.get("passed"), bool)
        for detail in scenarios.values()
    ):
        group["error_code"] = "invalid_output"
        return group
    if any(name not in spec.expected_scenarios for name in scenarios):
        group["error_code"] = "invalid_output"
        return group
    names = [name for name in spec.expected_scenarios if name in scenarios]
    passed = sum(1 for name in names if scenarios[name]["passed"] is True)
    group.update(
        scenarios_run=len(names),
        scenarios_passed=passed,
        scenario_names=names,
    )
    if parsed["status"] != "ok" or passed != len(names):
        group["error_code"] = "scenario_failure"
        return group
    if len(names) != len(spec.expected_scenarios):
        group["error_code"] = "incomplete_output"
        return group
    if result.returncode != 0:
        group["error_code"] = "execution_error"
        return group
    group["status"] = "passed"
    group["error_code"] = "ok"
    return group


def _benchmark_summary(metrics: Any) -> tuple[dict[str, Any] | None, str | None]:
    try:
        if not isinstance(metrics, dict):
            return None, "invalid_output"
        scale = metrics.get("scale")
        workload = metrics.get("workload")
        read_lat = metrics.get("query_latency")
        write_lat = metrics.get("write_transaction_latency")
        throughput = metrics.get("throughput")
        wal = metrics.get("wal")
        backup = metrics.get("backup_restore")
        rss = metrics.get("process_peak_rss")
        for nested in (scale, workload, read_lat, write_lat, throughput, wal, backup, rss):
            if not isinstance(nested, dict):
                return None, "invalid_output"
        handshake = workload.get("handshake_invariants")
        if not isinstance(handshake, dict):
            return None, "invalid_output"
        required_ints = {
            "rows": scale.get("total_rows"),
            "active_rows": scale.get("active_rows"),
            "deleted_rows": scale.get("deleted_rows"),
            "read_queries": workload.get("read_queries"),
            "write_updates": workload.get("write_updates"),
            "write_transaction_samples": workload.get("write_transaction_samples"),
            "read_samples": read_lat.get("samples"),
            "write_samples": write_lat.get("samples"),
            "wal_before": wal.get("bytes_before_workload"),
            "wal_after": wal.get("bytes_after_workload"),
            "wal_checkpoint": wal.get("bytes_after_checkpoint"),
            "rss_bytes": rss.get("bytes"),
        }
        if any(not _is_nonneg_int(v) for v in required_ints.values()):
            return None, "invalid_output"
        read_p50, read_p95, read_p99 = (
            read_lat.get("p50_ms"),
            read_lat.get("p95_ms"),
            read_lat.get("p99_ms"),
        )
        write_p50, write_p95, write_p99 = (
            write_lat.get("p50_ms"),
            write_lat.get("p95_ms"),
            write_lat.get("p99_ms"),
        )
        numeric_values = [
            read_p50,
            read_p95,
            read_p99,
            write_p50,
            write_p95,
            write_p99,
            throughput.get("read_throughput_qps"),
            throughput.get("write_throughput_updates_per_sec"),
            backup.get("backup_ms"),
            backup.get("restore_ms"),
        ]
        if any(not _is_nonneg_finite(value) for value in numeric_values):
            return None, "invalid_output"
        bool_fields = {
            "no_artificial_sleep": workload.get("no_artificial_sleep"),
            "precommit_read_done_before_commit": handshake.get(
                "precommit_read_done_before_commit"
            ),
            "first_commit_inside_reader_window": handshake.get(
                "first_commit_inside_reader_window"
            ),
            "postcommit_read_done_after_commit": handshake.get(
                "postcommit_read_done_after_commit"
            ),
            "precommit_old_value_verified": handshake.get(
                "precommit_old_value_verified"
            ),
            "postcommit_new_value_verified": handshake.get(
                "postcommit_new_value_verified"
            ),
            "content_digest_match": backup.get("content_digest_match"),
        }
        if any(not isinstance(value, bool) for value in bool_fields.values()):
            return None, "invalid_output"
        old_version = handshake.get("precommit_old_version")
        new_version = handshake.get("postcommit_new_version")
        if not _is_nonneg_int(old_version) or not _is_nonneg_int(new_version):
            return None, "invalid_output"
        if (
            read_p50 > read_p95
            or read_p95 > read_p99
            or write_p50 > write_p95
            or write_p95 > write_p99
        ):
            return None, "invalid_output"
        summary = {
            "rows": required_ints["rows"],
            "active_rows": required_ints["active_rows"],
            "deleted_rows": required_ints["deleted_rows"],
            "total_rows_minimum": EXPECTED_BENCHMARK_ROWS,
            "read_queries": required_ints["read_queries"],
            "write_updates": required_ints["write_updates"],
            "write_transaction_samples": required_ints["write_transaction_samples"],
            "read_latency_ms": {
                "samples": required_ints["read_samples"],
                "p50": read_p50,
                "p95": read_p95,
                "p99": read_p99,
            },
            "write_transaction_latency_ms": {
                "samples": required_ints["write_samples"],
                "p50": write_p50,
                "p95": write_p95,
                "p99": write_p99,
            },
            "throughput": {
                "read_qps": throughput.get("read_throughput_qps"),
                "write_updates_per_sec": throughput.get(
                    "write_throughput_updates_per_sec"
                ),
            },
            "wal_bytes_before": required_ints["wal_before"],
            "wal_bytes_after": required_ints["wal_after"],
            "wal_bytes_after_checkpoint": required_ints["wal_checkpoint"],
            "synchronization": {
                "no_artificial_sleep": bool_fields["no_artificial_sleep"],
                "precommit_read_done_before_commit": bool_fields[
                    "precommit_read_done_before_commit"
                ],
                "first_commit_inside_reader_window": bool_fields[
                    "first_commit_inside_reader_window"
                ],
                "postcommit_read_done_after_commit": bool_fields[
                    "postcommit_read_done_after_commit"
                ],
                "precommit_old_value_verified": bool_fields[
                    "precommit_old_value_verified"
                ],
                "postcommit_new_value_verified": bool_fields[
                    "postcommit_new_value_verified"
                ],
                "precommit_old_version": old_version,
                "postcommit_new_version": new_version,
            },
            "backup_ms": backup.get("backup_ms"),
            "restore_ms": backup.get("restore_ms"),
            "content_digest_match": bool_fields["content_digest_match"],
            "process_peak_rss_bytes": required_ints["rss_bytes"],
        }
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        return None, "invalid_output"
    if (
        summary["rows"] != EXPECTED_BENCHMARK_ROWS
        or summary["read_queries"] != EXPECTED_BENCHMARK_READS
        or summary["write_updates"] != EXPECTED_BENCHMARK_WRITES
        or summary["active_rows"] + summary["deleted_rows"] != summary["rows"]
        or summary["read_latency_ms"]["samples"] != summary["read_queries"]
        or summary["write_transaction_samples"] != summary["write_updates"] - 1
        or summary["write_transaction_latency_ms"]["samples"]
        != summary["write_transaction_samples"]
        or summary["synchronization"]["postcommit_new_version"]
        <= summary["synchronization"]["precommit_old_version"]
        or summary["wal_bytes_after"] <= 0
        or summary["wal_bytes_after_checkpoint"] >= summary["wal_bytes_after"]
        or summary["process_peak_rss_bytes"] <= 0
        or not all(
            summary["synchronization"][key]
            for key in (
                "no_artificial_sleep",
                "precommit_read_done_before_commit",
                "first_commit_inside_reader_window",
                "postcommit_read_done_after_commit",
                "precommit_old_value_verified",
                "postcommit_new_value_verified",
            )
        )
        or not summary["content_digest_match"]
    ):
        return None, "incomplete_output"
    return summary, None


def _run_benchmark(
    *,
    executor: Callable[[list[str], float], ExecResult] | None = None,
    timeout: float = BENCHMARK_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    result = _execute(_benchmark_command(), timeout, executor)
    task: dict[str, Any] = {
        "task": "benchmark",
        "name": "d07_full_benchmark_120000_rows",
        "category": "benchmark",
        "status": "failed",
        "error_code": "invalid_output",
        "exit_code": result.returncode,
        "duration_ms": round(result.duration_ms, 3),
        "summary": None,
    }
    if result.error_code in ("timeout", "execution_error"):
        task["error_code"] = result.error_code
        return task
    if not result.stdout.strip():
        task["error_code"] = (
            "execution_error" if result.returncode not in (0, None) else "invalid_output"
        )
        return task
    parsed, decode_error = _decode_child_json(result.stdout)
    if parsed is None:
        task["error_code"] = decode_error or "invalid_output"
        return task
    if (
        not isinstance(parsed, dict)
        or parsed.get("format") != BENCHMARK_REPORT_FORMAT
        or parsed.get("synthetic_only") is not True
        or parsed.get("status") not in ("ok", "failed")
        or not isinstance(parsed.get("metrics"), dict)
    ):
        task["error_code"] = "invalid_output"
        return task
    if parsed["status"] != "ok":
        task["error_code"] = "benchmark_failure"
        return task
    summary, validation_error = _benchmark_summary(parsed["metrics"])
    if summary is None:
        task["error_code"] = validation_error or "invalid_output"
        return task
    if result.returncode != 0:
        task["error_code"] = "execution_error"
        return task
    task["status"] = "passed"
    task["error_code"] = "ok"
    task["summary"] = summary
    return task


def _canonical_groups(
    requested: list[str], *, default: tuple[str, ...], drill_only: bool
) -> list[str]:
    if not requested:
        return list(default)
    canonical: list[str] = []
    for name in requested:
        resolved = GROUP_ALIASES.get(name)
        if resolved is None:
            raise UsageError("unknown group")
        if drill_only and GROUP_MAP[resolved].drill_entry is None:
            raise UsageError("group has no drill")
        if resolved not in canonical:
            canonical.append(resolved)
    return canonical


def _summarize_tests(groups: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "groups_total": len(groups),
        "groups_passed": sum(1 for g in groups if g["status"] == "passed"),
        "tests_run": sum(g["tests_run"] for g in groups),
        "tests_passed": sum(g["tests_passed"] for g in groups),
        "failures": sum(g["failures"] for g in groups),
        "errors": sum(g["errors"] for g in groups),
        "skipped": sum(g["skipped"] for g in groups),
        "duration_ms": round(sum(g["duration_ms"] for g in groups), 3),
    }


def _summarize_drills(groups: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "groups_total": len(groups),
        "groups_passed": sum(1 for g in groups if g["status"] == "passed"),
        "scenarios_run": sum(g["scenarios_run"] for g in groups),
        "scenarios_passed": sum(g["scenarios_passed"] for g in groups),
        "duration_ms": round(sum(g["duration_ms"] for g in groups), 3),
    }


def list_tasks_report(*, started: float | None = None) -> dict[str, Any]:
    started = time.perf_counter() if started is None else started
    report = _base_report("list", started=started)
    report["tasks"] = [
        {"task": "list", "description": "list available fixed groups and tasks"},
        {"task": "test", "description": "run selected or all test groups (JSON)"},
        {
            "task": "drill",
            "description": "run selected or all D01-D09 and D12-D17 drill groups (JSON)",
        },
        {"task": "benchmark", "description": "run fixed 120000-row benchmark (JSON)"},
        {"task": "accept", "description": "run all tests, drills and benchmark acceptance"},
        {
            "task": "d12_soak",
            "description": (
                "run fixed 1800-second D12 long soak separately, outside accept "
                "(stress_drill.py soak; not shortened, not part of accept)"
            ),
        },
    ]
    report["groups"] = [
        {
            "group": spec.group,
            "title": spec.title,
            "aliases": list(spec.aliases),
            "expected_tests": spec.expected_tests,
            "drill_available": spec.drill_entry is not None,
            "expected_scenarios": len(spec.expected_scenarios),
            "scenario_names": list(spec.expected_scenarios),
        }
        for spec in SPECS
    ]
    report["original_groups"] = list(ORIGINAL_GROUPS)
    report["drill_groups"] = list(DRILL_GROUPS)
    report["required_original_tests"] = REQUIRED_ORIGINAL_TESTS
    report["required_original_scenarios"] = REQUIRED_ORIGINAL_SCENARIOS
    report["long_soak"] = {
        "task": "d12_soak",
        "entry": "stress_drill.py",
        "subcommand": "soak",
        "fixed_duration_seconds": 1800,
        "included_in_accept": False,
        "requires_explicit_run": True,
        "report_format": "u-aetheria.stress-drill-report-v1",
    }
    report["error_codes"] = dict(ERROR_EXIT_CODES)
    return _finalize(report, [], started)


def run_test_groups(
    group_ids: list[str] | None = None,
    *,
    executor: Callable[[list[str], float], ExecResult] | None = None,
    timeout: float = TEST_TIMEOUT_SECONDS,
    started: float | None = None,
) -> dict[str, Any]:
    started = time.perf_counter() if started is None else started
    requested = list(group_ids) if group_ids is not None else []
    canonical = _canonical_groups(requested, default=ALL_GROUPS, drill_only=False)
    groups: list[dict[str, Any]] = []
    failures: list[str] = []
    for name in canonical:
        group = _run_test_group(GROUP_MAP[name], executor=executor, timeout=timeout)
        groups.append(group)
        if group["error_code"] != "ok":
            failures.append(group["error_code"])
    report = _base_report("test", started=started)
    report["requested_groups"] = canonical
    report["groups"] = groups
    report["summary"] = _summarize_tests(groups)
    report["error_codes"] = dict(ERROR_EXIT_CODES)
    return _finalize(report, failures, started)


def run_drill_groups(
    group_ids: list[str] | None = None,
    *,
    executor: Callable[[list[str], float], ExecResult] | None = None,
    timeout: float = DRILL_TIMEOUT_SECONDS,
    started: float | None = None,
) -> dict[str, Any]:
    started = time.perf_counter() if started is None else started
    requested = list(group_ids) if group_ids is not None else []
    canonical = _canonical_groups(requested, default=DRILL_GROUPS, drill_only=True)
    groups: list[dict[str, Any]] = []
    failures: list[str] = []
    for name in canonical:
        group = _run_drill_group(GROUP_MAP[name], executor=executor, timeout=timeout)
        groups.append(group)
        if group["error_code"] != "ok":
            failures.append(group["error_code"])
    report = _base_report("drill", started=started)
    report["requested_groups"] = canonical
    report["groups"] = groups
    report["summary"] = _summarize_drills(groups)
    report["error_codes"] = dict(ERROR_EXIT_CODES)
    return _finalize(report, failures, started)


def run_benchmark_report(
    *,
    executor: Callable[[list[str], float], ExecResult] | None = None,
    timeout: float = BENCHMARK_TIMEOUT_SECONDS,
    started: float | None = None,
) -> dict[str, Any]:
    started = time.perf_counter() if started is None else started
    benchmark = _run_benchmark(executor=executor, timeout=timeout)
    report = _base_report("benchmark", started=started)
    report["benchmark"] = benchmark
    report["groups"] = []
    failures = [] if benchmark["error_code"] == "ok" else [benchmark["error_code"]]
    report["error_codes"] = dict(ERROR_EXIT_CODES)
    return _finalize(report, failures, started)


def run_acceptance(
    *,
    executor: Callable[[list[str], float], ExecResult] | None = None,
    test_timeout: float = TEST_TIMEOUT_SECONDS,
    drill_timeout: float = DRILL_TIMEOUT_SECONDS,
    benchmark_timeout: float = BENCHMARK_TIMEOUT_SECONDS,
    started: float | None = None,
) -> dict[str, Any]:
    started = time.perf_counter() if started is None else started
    groups: list[dict[str, Any]] = []
    failures: list[str] = []
    for name in ALL_GROUPS:
        group = _run_test_group(
            GROUP_MAP[name], executor=executor, timeout=test_timeout
        )
        groups.append(group)
        if group["error_code"] != "ok":
            failures.append(group["error_code"])
    for name in DRILL_GROUPS:
        group = _run_drill_group(
            GROUP_MAP[name], executor=executor, timeout=drill_timeout
        )
        groups.append(group)
        if group["error_code"] != "ok":
            failures.append(group["error_code"])
    benchmark = _run_benchmark(executor=executor, timeout=benchmark_timeout)
    if benchmark["error_code"] != "ok":
        failures.append(benchmark["error_code"])
    test_groups = [g for g in groups if g["category"] == "test"]
    drill_groups = [g for g in groups if g["category"] == "drill"]
    observed_test_ids = {g["group"] for g in test_groups}
    observed_drill_ids = {g["group"] for g in drill_groups}
    original_tests_actual = sum(
        g["tests_run"] for g in test_groups if g["group"] in ORIGINAL_GROUPS
    )
    original_tests_passed = sum(
        g["tests_passed"] for g in test_groups if g["group"] in ORIGINAL_GROUPS
    )
    original_scenarios_actual = sum(
        g["scenarios_run"] for g in drill_groups if g["group"] in ORIGINAL_GROUPS
    )
    original_scenarios_passed = sum(
        g["scenarios_passed"] for g in drill_groups if g["group"] in ORIGINAL_GROUPS
    )
    acceptance_checks = {
        "all_test_groups_present": observed_test_ids == set(REQUIRED_TEST_GROUPS),
        "all_original_test_groups_ok": all(
            g["status"] == "passed"
            for g in test_groups
            if g["group"] in ORIGINAL_GROUPS
        ),
        "all_new_test_groups_ok": all(
            g["status"] == "passed" for g in test_groups
        ),
        "all_drill_groups_present": observed_drill_ids == set(REQUIRED_DRILL_GROUPS),
        "all_drill_groups_ok": all(g["status"] == "passed" for g in drill_groups),
        "original_tests_complete": original_tests_actual == REQUIRED_ORIGINAL_TESTS
        and original_tests_passed == REQUIRED_ORIGINAL_TESTS,
        "original_scenarios_complete": original_scenarios_actual
        == REQUIRED_ORIGINAL_SCENARIOS
        and original_scenarios_passed == REQUIRED_ORIGINAL_SCENARIOS,
        "benchmark_ok": benchmark["status"] == "passed",
        "benchmark_rows_complete": bool(
            isinstance(benchmark.get("summary"), dict)
            and benchmark["summary"].get("rows", 0) >= MIN_BENCHMARK_ROWS
        ),
    }
    if not all(acceptance_checks.values()):
        if not all(
            acceptance_checks[key]
            for key in (
                "all_test_groups_present",
                "all_original_test_groups_ok",
                "all_new_test_groups_ok",
                "all_drill_groups_present",
                "all_drill_groups_ok",
                "benchmark_ok",
            )
        ):
            if not failures:
                failures.append("incomplete_output")
        else:
            failures.append("incomplete_output")
    report = _base_report("accept", started=started)
    report["groups"] = groups
    report["benchmark"] = benchmark
    report["acceptance_checks"] = acceptance_checks
    report["summary"] = {
        "tests": _summarize_tests(test_groups),
        "drills": _summarize_drills(drill_groups),
        "original_tests_required": REQUIRED_ORIGINAL_TESTS,
        "original_tests_run": original_tests_actual,
        "original_tests_passed": original_tests_passed,
        "original_scenarios_required": REQUIRED_ORIGINAL_SCENARIOS,
        "original_scenarios_run": original_scenarios_actual,
        "original_scenarios_passed": original_scenarios_passed,
        "new_tests_run": sum(
            g["tests_run"] for g in test_groups if g["group"] in NEW_TEST_GROUPS
        ),
        "new_tests_passed": sum(
            g["tests_passed"] for g in test_groups if g["group"] in NEW_TEST_GROUPS
        ),
        "benchmark_status": benchmark["status"],
        "benchmark_rows": (
            benchmark["summary"]["rows"]
            if isinstance(benchmark.get("summary"), dict)
            else 0
        ),
    }
    report["error_codes"] = dict(ERROR_EXIT_CODES)
    return _finalize(report, failures, started)


class _JsonArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise UsageError("invalid arguments")


def build_parser() -> argparse.ArgumentParser:
    group_lines = [
        f"{spec.group}" + (f" (aliases: {', '.join(spec.aliases)})" if len(spec.aliases) > 1 else "")
        + f": {spec.title}; tests={spec.expected_tests}"
        + (f", scenarios={len(spec.expected_scenarios)}" if spec.drill_entry else "")
        for spec in SPECS
    ]
    epilog = (
        "Available groups:\n  "
        + "\n  ".join(group_lines)
        + "\nExit codes: 0=ok, 2=invalid_argument, 3=test_failure, "
        "4=scenario/benchmark_failure, 5=invalid/incomplete_output, "
        "6=execution_error, 7=timeout.\nAll commands emit versioned JSON; "
        "no external paths or arbitrary commands are accepted."
    )
    parser = _JsonArgumentParser(
        prog="data_integrity.py",
        description=(
            "U-AETHERIA synthetic data-integrity drills unified entry: "
            "list tasks, run fixed test/drill groups, the 120000-row benchmark, "
            "or complete acceptance; D12 fixed 1800s long soak is a separate "
            "explicit command and never runs inside accept. Restricted to "
            "tool-created synthetic workspaces."
        ),
        epilog=epilog,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("list", help="list available fixed groups and tasks as JSON")
    test_parser = subparsers.add_parser("test", help="run one or more test groups, or all")
    test_parser.add_argument("groups", nargs="*", metavar="GROUP")
    drill_parser = subparsers.add_parser("drill", help="run one or more drill groups, or all")
    drill_parser.add_argument("groups", nargs="*", metavar="GROUP")
    subparsers.add_parser("benchmark", help="run the fixed 120000-row full benchmark")
    subparsers.add_parser("accept", help="run all tests, drills and benchmark acceptance")
    return parser


def _dispatch(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    command = args.command
    if command == "list":
        report = list_tasks_report(started=started)
    elif command == "test":
        report = run_test_groups(
            list(getattr(args, "groups", [])), started=started
        )
    elif command == "drill":
        report = run_drill_groups(
            list(getattr(args, "groups", [])), started=started
        )
    elif command == "benchmark":
        report = run_benchmark_report(started=started)
    elif command == "accept":
        report = run_acceptance(started=started)
    else:
        raise UsageError("invalid command")
    _emit(report)
    return int(report["exit_code"])


def _emit(report: dict[str, Any]) -> None:
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


def main(argv: list[str] | None = None) -> int:
    started = time.perf_counter()
    args: argparse.Namespace | None = None
    try:
        args = build_parser().parse_args(argv)
        return _dispatch(args)
    except UsageError:
        command = getattr(args, "command", None) if args is not None else None
        report = _base_report(command, started=started)
        report["groups"] = []
        report["error_codes"] = dict(ERROR_EXIT_CODES)
        report = _finalize(report, ["invalid_argument"], started)
        _emit(report)
        return int(report["exit_code"])
    except Exception:  # noqa: BLE001 - never leak raw exceptions or paths
        command = getattr(args, "command", None) if args is not None else None
        report = _base_report(command, started=started)
        report["groups"] = []
        report["error_codes"] = dict(ERROR_EXIT_CODES)
        report = _finalize(report, ["execution_error"], started)
        _emit(report)
        return int(report["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
