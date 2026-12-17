#!/usr/bin/env python3
"""Repeatable local acceptance for cold-history tiering and disk capacity.

Runs synthetic Core/IPC, manager/runtime, SqliteHistoryStore and SqliteStore
scenarios inside a private temporary directory and writes JSON evidence to an
external --output path.  It is intentionally independent of the long-running
stability_acceptance.py soak CLI and uses small deterministic quotas.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import random
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    CoreHostBinding,
    LocalCoreService,
    ParamSpec,
    PluginSpec,
    SqliteHistoryStore,
    SqliteStore,
    SyntheticCore,
    ToolExecutionError,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
    derive_core_request_id,
)

PERMISSION = "tier.run"
AUTH = Authorization.of(PERMISSION)
OTHER_AUTH = Authorization.of("other.run")
TOOL_COUNT = "tier.count"
TOOL_OTHER = "tier.other"
TOOL_HOLD = "tier.hold"
ARG_SECRET = "ARG_SECRET_BODY_SHOULD_NOT_PERSIST"
RESULT_SECRET = "RESULT_SECRET_BODY_SHOULD_NOT_PERSIST"


class _Failure(Exception):
    pass


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_evidence(output_path: Path, evidence: dict[str, Any]) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=".retention-tier-evidence-",
        dir=str(output_path.parent),
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(
                evidence,
                handle,
                ensure_ascii=False,
                sort_keys=True,
                indent=2,
            )
            handle.write("\n")
        os.replace(temp_name, output_path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Run synthetic cold-history tiering, restart isolation, capacity "
            "exhaustion/recovery and SQLite maintenance acceptance; write "
            "JSON evidence to --output."
        )
    )
    parser.add_argument(
        "--output",
        required=True,
        help="External evidence JSON path (not inside the temporary run dir).",
    )
    parser.add_argument(
        "--rounds", type=int, default=8,
        help="Hot-to-cold swap rounds (default: 8).",
    )
    parser.add_argument(
        "--tasks-per-round", type=int, default=4,
        help="Tasks submitted per swap round (default: 4).",
    )
    parser.add_argument(
        "--hot-limit", type=int, default=8,
        help="Manager hot tracked-task limit (default: 8).",
    )
    parser.add_argument(
        "--hot-keep", type=int, default=2,
        help="Terminal tasks retained hot per manager (default: 2).",
    )
    parser.add_argument(
        "--cold-page-size", type=int, default=1024,
        help="Cold history SQLite page size (default: 1024).",
    )
    parser.add_argument(
        "--cold-max-pages", type=int, default=512,
        help="Cold tiering store page quota (default: 512).",
    )
    parser.add_argument(
        "--capacity-cold-pages", type=int, default=30,
        help="Small cold capacity store page quota (default: 30).",
    )
    parser.add_argument(
        "--capacity-store-pages", type=int, default=16,
        help="Small durable SqliteStore page quota (default: 16).",
    )
    return parser


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = _build_parser()
    args = parser.parse_args(argv)
    for name in (
        "rounds",
        "tasks_per_round",
        "hot_limit",
        "hot_keep",
        "cold_max_pages",
        "capacity_cold_pages",
        "capacity_store_pages",
    ):
        if getattr(args, name) < 1:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    if args.hot_keep > args.hot_limit:
        parser.error("--hot-keep must not exceed --hot-limit")
    if args.rounds * args.tasks_per_round <= args.hot_limit:
        parser.error(
            "--rounds * --tasks-per-round must exceed --hot-limit"
        )
    if not str(args.output).strip():
        parser.error("--output must be a non-empty path")
    if Path(args.output).expanduser().is_dir():
        parser.error("--output must not be an existing directory")
    if args.cold_page_size not in (512, 1024, 2048, 4096, 8192, 16384, 32768, 65536):
        parser.error("--cold-page-size must be a supported SQLite page size")
    return args


def run_acceptance(args: argparse.Namespace) -> int:
    output_path = Path(args.output).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve(strict=False)
    temp_root = Path(tempfile.mkdtemp(prefix=".r", dir=str(ROOT)))
    os.chmod(temp_root, 0o700)
    try:
        if (
            output_path == temp_root.resolve()
            or temp_root.resolve() in output_path.parents
        ):
            raise _Failure("--output must not be inside the temporary run dir")
    except Exception as exc:
        shutil.rmtree(temp_root, ignore_errors=True)
        print(f"retention_tier_acceptance: {exc}", file=sys.stderr)
        return 2

    started_iso = _utc_now_iso()
    start_mono = time.monotonic()
    checks: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    cores: list[SyntheticCore] = []
    services: list[LocalCoreService] = []
    managers: list[AsyncTaskManager] = []
    cleanup_info: dict[str, Any] = {}
    cleanup_done = False
    baseline_threads = {
        thread.ident
        for thread in threading.enumerate()
        if thread.ident is not None
    }

    def check(condition: bool, name: str, detail: Any = "") -> None:
        if not condition:
            raise _Failure(f"{name}: {detail}")
        checks.append({"check": name, "ok": True})

    def add_cleanup_manager(manager: AsyncTaskManager) -> None:
        managers.append(manager)

    def add_cleanup_core(core: SyntheticCore) -> None:
        cores.append(core)

    def start_service(
        name: str,
        runtime: ToolRuntime,
        manager: AsyncTaskManager,
        binding: CoreHostBinding,
    ) -> SyntheticCore:
        socket_name = f"s{len(services) + 1}"
        service = LocalCoreService(
            str(temp_root / socket_name),
            runtime,
            manager,
            binding,
            route_cache_limit=128,
        )
        services.append(service)
        service.start()
        core = SyntheticCore(str(temp_root / socket_name))
        add_cleanup_core(core)
        return core

    def cleanup_all() -> dict[str, Any]:
        nonlocal cleanup_done, cleanup_info
        if cleanup_done:
            return cleanup_info
        cleanup_done = True
        errors: list[str] = []
        for core in list(cores):
            try:
                core.close()
            except Exception as exc:
                errors.append(f"core close: {type(exc).__name__}: {exc}")
        cores.clear()
        service_receipts: dict[str, Any] = {}
        for index, service in enumerate(list(services)):
            try:
                receipt = service.stop(timeout_s=2.0)
                service_receipts[str(index)] = receipt.to_dict()
            except Exception as exc:
                errors.append(
                    f"service stop: {type(exc).__name__}: {exc}"
                )
        services.clear()
        manager_receipts: dict[str, Any] = {}
        for index, manager in enumerate(list(managers)):
            try:
                receipt = manager.shutdown(timeout_s=2.0)
                manager_receipts[str(index)] = receipt.to_dict()
            except Exception as exc:
                errors.append(
                    f"manager shutdown: {type(exc).__name__}: {exc}"
                )
        managers.clear()
        try:
            shutil.rmtree(temp_root)
        except Exception as exc:
            if temp_root.exists():
                errors.append(f"temp cleanup: {type(exc).__name__}: {exc}")
        lingering = sorted(
            thread.name
            for thread in threading.enumerate()
            if thread.ident not in baseline_threads
            and thread is not threading.main_thread()
        )
        cleanup_info = {
            "errors": errors,
            "services": service_receipts,
            "managers": manager_receipts,
            "temp_dir_removed": not temp_root.exists(),
            "lingering_threads": lingering,
        }
        return cleanup_info

    def store_metrics(stats: dict[str, Any]) -> dict[str, Any]:
        keys = (
            "schema_version",
            "page_size",
            "page_count",
            "freelist_count",
            "db_bytes",
            "file_bytes",
            "journal_bytes",
            "wal_bytes",
            "shm_bytes",
            "row_count",
            "max_bytes",
            "max_pages",
            "journal_reserve_pages",
            "journal_reserve_bytes",
            "effective_page_limit",
            "insert_headroom_pages",
            "capacity_configured",
            "capacity_rejections",
            "capacity_recoveries",
            "journal_mode",
            "auto_vacuum",
            "temp_store_boundary",
            "can_accept_new",
            "inserts",
            "existing",
            "conflicts",
            "maintenance_runs",
        )
        return {key: stats.get(key) for key in keys if key in stats}

    def wait_manager_idle(manager: AsyncTaskManager, timeout: float = 4.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            stats = manager.stats()
            if (
                stats.queued_tasks == 0
                and stats.running_tasks == 0
                and stats.active_dispatches == 0
                and stats.cleaning_tasks == 0
            ):
                return
            time.sleep(0.01)
        raise _Failure(f"manager did not become idle: {manager.stats().to_dict()}")

    def wait_core_terminal(
        core: SyntheticCore,
        operation: str,
        call_id: str,
        *,
        timeout: float = 5.0,
        states: tuple[str, ...] = ("terminal", "unknown"),
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last: dict[str, Any] = {}
        while time.monotonic() < deadline:
            response = core.query_task(operation, call_id)
            if isinstance(response, dict) and response.get("ok") is True:
                result = response.get("result")
                if isinstance(result, dict):
                    last = result
                    if result.get("state") in states:
                        return result
            time.sleep(0.01)
        raise _Failure(
            f"task {operation}/{call_id} did not settle: {last!r}"
        )

    phases: dict[str, Any] = {}
    current_stage = "setup"
    run_error: dict[str, Any] | None = None
    try:
        # --------------------------------------------------------------
        # Phase A: multi-round hot -> cold swap, Core/IPC semantics,
        # managed isolation, cold query/duplicate/conflict/cancel, restart.
        # --------------------------------------------------------------
        current_stage = "tiering_setup"
        cold_path = temp_root / "tier-history.sqlite3"
        cold_store = SqliteHistoryStore(
            str(cold_path),
            page_size=args.cold_page_size,
            max_pages=args.cold_max_pages,
            max_bytes=4 * 1024 * 1024,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        cold_initial = cold_store.stats()
        execution_lock = threading.Lock()
        executions: list[int] = []
        other_calls: list[int] = []
        hold_started = threading.Event()
        hold_started_count = 0
        hold_release = threading.Event()
        hold_calls: list[int] = []

        def count_handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            with execution_lock:
                executions.append(value)
            if arguments.get("note") == "unknown":
                raise ToolExecutionError("OUTCOME_UNKNOWN")
            return {"value": value, "secret": f"{RESULT_SECRET}_{value}"}

        def other_handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            with execution_lock:
                other_calls.append(value)
            return {"value": value}

        def hold_handler(arguments: dict[str, Any], context: Any) -> Any:
            nonlocal hold_started_count
            value = int(arguments["value"])
            with execution_lock:
                hold_calls.append(value)
                hold_started_count += 1
                if hold_started_count >= 2:
                    hold_started.set()
            hold_release.wait(8.0)
            return {"value": value}

        runtime_tier = ToolRuntime(
            cleanup_grace_s=0.2,
            history_store=cold_store,
            history_keep_terminal=0,
            max_full_receipts=8,
            seal_compacted_requests=True,
        )
        plugin = PluginSpec(
            "tier-plugin",
            (
                ToolSpec(
                    TOOL_COUNT,
                    "Tier count.",
                    {
                        "value": ParamSpec("integer"),
                        "note": ParamSpec("string", required=False),
                    },
                    frozenset({PERMISSION}),
                    count_handler,
                    default_timeout_s=3.0,
                ),
                ToolSpec(
                    TOOL_OTHER,
                    "Tier other.",
                    {"value": ParamSpec("integer")},
                    frozenset({PERMISSION}),
                    other_handler,
                    default_timeout_s=3.0,
                ),
                ToolSpec(
                    TOOL_HOLD,
                    "Tier hold.",
                    {"value": ParamSpec("integer")},
                    frozenset({PERMISSION}),
                    hold_handler,
                    default_timeout_s=5.0,
                ),
            ),
        )
        started = runtime_tier.register_plugin(plugin)
        check(started.code == "PLUGIN_REGISTERED", "tier.plugin_registered")
        check(runtime_tier.start_plugin("tier-plugin").code == "STARTED", "tier.plugin_started")
        manager_tier = AsyncTaskManager(
            runtime_tier,
            max_concurrency=2,
            max_queue_size=4,
            shutdown_timeout_s=2.0,
            max_terminal_history=args.hot_keep,
            max_tracked_tasks=args.hot_limit,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
            max_retired_grants=32,
            history_store=cold_store,
            history_keep_terminal=args.hot_keep,
        )
        add_cleanup_manager(manager_tier)
        raw_core = start_service(
            "tier-raw.sock",
            runtime_tier,
            manager_tier,
            CoreHostBinding("tier-scope", AUTH),
        )
        other_core = start_service(
            "tier-other.sock",
            runtime_tier,
            manager_tier,
            CoreHostBinding("tier-scope", OTHER_AUTH),
        )
        grant_tier = manager_tier.issue_task_authorization(
            AUTH, name="tier-managed"
        )
        managed_core = start_service(
            "tier-managed.sock",
            runtime_tier,
            manager_tier,
            CoreHostBinding("tier-managed", grant_tier),
        )
        managed_raw_core = start_service(
            "tier-managed-raw.sock",
            runtime_tier,
            manager_tier,
            CoreHostBinding("tier-managed", AUTH),
        )
        rounds_evidence: list[dict[str, Any]] = []
        hot_peak_tracked = 0
        total_round_tasks = args.rounds * args.tasks_per_round
        current_stage = "tiering_rounds"
        for round_index in range(args.rounds):
            for offset in range(args.tasks_per_round):
                value = round_index * args.tasks_per_round + offset + 1
                call_id = f"call-{value:04d}"
                submit = raw_core.submit_task(
                    "tier-op",
                    call_id,
                    TOOL_COUNT,
                    {"value": value, "note": f"{ARG_SECRET}_{value}"},
                )
                check(
                    submit.get("ok") is True
                    and submit["result"].get("accepted") is True
                    and submit["result"].get("duplicate") is False,
                    "tier.submit_accepted",
                    submit,
                )
                settled = wait_core_terminal(
                    raw_core, "tier-op", call_id
                )
                check(
                    settled.get("state") == "terminal"
                    and settled.get("code") == "OK",
                    "tier.terminal_ok",
                    settled,
                )
            wait_manager_idle(manager_tier)
            manager_tier.maintain()
            stats = manager_tier.stats()
            cold_stats = cold_store.stats()
            hot_peak_tracked = max(
                hot_peak_tracked, stats.tracked_tasks
            )
            round_record = {
                "round": round_index + 1,
                "tasks_completed": (round_index + 1)
                * args.tasks_per_round,
                "tracked_tasks": stats.tracked_tasks,
                "terminal_tasks": stats.terminal_tasks,
                "full_terminal_tasks": stats.full_terminal_tasks,
                "sealed_tasks": stats.sealed_tasks,
                "cold_history_rows": stats.cold_history_rows,
                "cold_spilled_tasks_total": stats.cold_spilled_tasks_total,
                "cold_history_page_count": cold_stats["page_count"],
                "cold_history_file_bytes": cold_stats["file_bytes"],
                "cold_history_freelist_count": cold_stats["freelist_count"],
            }
            rounds_evidence.append(round_record)
            check(
                stats.tracked_tasks <= args.hot_limit,
                "tier.hot_limit_respected",
                round_record,
            )
        check(
            hot_peak_tracked <= args.hot_limit,
            "tier.hot_peak_respects_limit",
            hot_peak_tracked,
        )
        check(
            cold_store.count() > 0,
            "tier.cold_rows_after_rounds",
            cold_store.count(),
        )
        check(
            total_round_tasks > args.hot_limit,
            "tier.cumulative_exceeds_hot_limit",
            total_round_tasks,
        )
        # Unknown outcome and queued cancellation.
        unknown_submit = raw_core.submit_task(
            "tier-op",
            "call-unknown",
            TOOL_COUNT,
            {"value": 9001, "note": "unknown"},
        )
        check(unknown_submit["result"].get("accepted") is True, "tier.unknown_submit")
        unknown_hot = wait_core_terminal(
            raw_core, "tier-op", "call-unknown"
        )
        check(
            unknown_hot.get("state") in ("terminal", "unknown")
            and unknown_hot.get("code") == "OUTCOME_UNKNOWN",
            "tier.unknown_hot",
            unknown_hot,
        )
        for index, value in enumerate((9101, 9102), start=1):
            hold_submit = raw_core.submit_task(
                "tier-op",
                f"call-hold-{index}",
                TOOL_HOLD,
                {"value": value},
            )
            check(hold_submit["result"].get("accepted") is True, "tier.hold_submit")
        check(hold_started.wait(3.0), "tier.hold_started")
        queued_cancel_submit = raw_core.submit_task(
            "tier-op",
            "call-cancel-queued",
            TOOL_COUNT,
            {"value": 9201},
        )
        check(
            queued_cancel_submit["result"].get("state") == "queued",
            "tier.queued_submit_state",
            queued_cancel_submit,
        )
        queued_cancel = raw_core.cancel_task(
            "tier-op", "call-cancel-queued"
        )
        check(
            queued_cancel.get("ok") is True
            and queued_cancel["result"].get("code") == "CANCELLED"
            and queued_cancel["result"].get("cancel_requested") is True,
            "tier.queued_cancel",
            queued_cancel,
        )
        hold_release.set()
        wait_core_terminal(raw_core, "tier-op", "call-hold-1")
        wait_core_terminal(raw_core, "tier-op", "call-hold-2")
        # Managed task via TaskAuthorization binding.
        managed_submit = managed_core.submit_task(
            "managed-op",
            "managed-1",
            TOOL_COUNT,
            {"value": 9301, "note": f"{ARG_SECRET}_managed"},
        )
        check(managed_submit["result"].get("accepted") is True, "tier.managed_submit")
        managed_hot = wait_core_terminal(
            managed_core, "managed-op", "managed-1"
        )
        check(
            managed_hot.get("state") == "terminal"
            and managed_hot.get("code") == "OK",
            "tier.managed_hot",
            managed_hot,
        )
        wait_manager_idle(manager_tier)
        manager_tier.maintain()
        current_stage = "tiering_spill_and_queries"
        spill_result = manager_tier.spill_history(keep_terminal=0)
        check(
            spill_result.get("enabled") is True
            and spill_result.get("failed") == 0
            and spill_result.get("conflict") == 0
            and spill_result.get("blocked_capacity") == 0,
            "tier.spill_ok",
            spill_result,
        )
        final_tier_stats = manager_tier.stats()
        expected_tasks = (
            total_round_tasks
            + 1  # unknown
            + 2  # holds
            + 1  # queued canceled
            + 1  # managed
        )
        check(
            final_tier_stats.tracked_tasks == 0
            and final_tier_stats.cold_spilled_tasks_total
            == expected_tasks
            and final_tier_stats.cold_history_rows == expected_tasks,
            "tier.all_expected_tasks_spilled",
            {
                "stats": final_tier_stats.to_dict(),
                "expected_tasks": expected_tasks,
                "spill": spill_result,
            },
        )
        # The queued-cancel task never ran; holds record in hold_calls while
        # count/unknown handlers record in executions.
        expected_executions = expected_tasks - 1
        executed_values = executions + hold_calls
        check(
            len(executed_values) == expected_executions
            and len(set(executed_values)) == expected_executions
            and 9201 not in executed_values
            and len(other_calls) == 0
            and len(hold_calls) == 2,
            "tier.execution_counts",
            {
                "executions": len(executed_values),
                "expected": expected_executions,
                "cancelled_executed": 9201 in executed_values,
                "other_calls": other_calls,
                "hold_calls": hold_calls,
            },
        )

        old_q = raw_core.query_task("tier-op", "call-0001")
        check(
            old_q.get("ok") is True
            and (
                old_q["result"].get("state"),
                old_q["result"].get("code"),
                old_q["result"].get("evidence"),
                old_q["result"].get("accepted"),
                old_q["result"].get("receipt"),
                old_q["result"].get("result_available"),
                old_q["result"].get("reclaimed"),
            )
            == (
                "terminal",
                "OK",
                "persistent",
                False,
                None,
                False,
                True,
            ),
            "tier.cold_query",
            old_q,
        )
        before_replay_calls = len(executions)
        duplicate = raw_core.submit_task(
            "tier-op",
            "call-0001",
            TOOL_COUNT,
            {"value": 1, "note": f"{ARG_SECRET}_1"},
        )
        check(
            duplicate.get("ok") is True
            and (
                duplicate["result"].get("state"),
                duplicate["result"].get("code"),
                duplicate["result"].get("duplicate"),
                duplicate["result"].get("accepted"),
                duplicate["result"].get("evidence"),
            )
            == ("terminal", "OK", True, False, "persistent")
            and len(executions) == before_replay_calls,
            "tier.cold_duplicate",
            duplicate,
        )
        conflict = raw_core.submit_task(
            "tier-op", "call-0001", TOOL_COUNT, {"value": 99999}
        )
        check(
            conflict.get("ok") is True
            and conflict["result"].get("state") == "rejected"
            and conflict["result"].get("code") == "REQUEST_CONFLICT"
            and conflict["result"].get("evidence") == "none"
            and len(executions) == before_replay_calls,
            "tier.cold_conflict",
            conflict,
        )
        wrong_tool = raw_core.submit_task(
            "tier-op", "call-0001", TOOL_OTHER, {"value": 1}
        )
        check(
            wrong_tool.get("ok") is True
            and wrong_tool["result"].get("code") == "REQUEST_CONFLICT"
            and len(other_calls) == 0,
            "tier.cold_wrong_tool_conflict",
            wrong_tool,
        )
        cancelled_cold = raw_core.query_task(
            "tier-op", "call-cancel-queued"
        )
        check(
            cancelled_cold.get("ok") is True
            and cancelled_cold["result"].get("state") == "terminal"
            and cancelled_cold["result"].get("code") == "CANCELLED"
            and cancelled_cold["result"].get("cancel_requested") is True
            and cancelled_cold["result"].get("evidence") == "persistent",
            "tier.cold_cancelled_history",
            cancelled_cold,
        )
        cancelled_again = raw_core.cancel_task(
            "tier-op", "call-cancel-queued"
        )
        check(
            cancelled_again.get("ok") is True
            and cancelled_again["result"].get("evidence") == "persistent"
            and len(executions) == before_replay_calls,
            "tier.cold_cancel_replay",
            cancelled_again,
        )
        unknown_cold = raw_core.query_task(
            "tier-op", "call-unknown"
        )
        check(
            unknown_cold.get("ok") is True
            and (
                unknown_cold["result"].get("state"),
                unknown_cold["result"].get("code"),
                unknown_cold["result"].get("evidence"),
                unknown_cold["result"].get("accepted"),
                unknown_cold["result"].get("receipt"),
            )
            == ("unknown", "OUTCOME_UNKNOWN", "persistent_unknown", False, None),
            "tier.cold_unknown",
            unknown_cold,
        )
        unknown_dup = raw_core.submit_task(
            "tier-op",
            "call-unknown",
            TOOL_COUNT,
            {"value": 9001, "note": "unknown"},
        )
        check(
            unknown_dup.get("ok") is True
            and unknown_dup["result"].get("duplicate") is True
            and unknown_dup["result"].get("state") == "unknown"
            and unknown_dup["result"].get("code") == "OUTCOME_UNKNOWN"
            and unknown_dup["result"].get("evidence") == "persistent_unknown"
            and len(executions) == before_replay_calls,
            "tier.cold_unknown_duplicate",
            unknown_dup,
        )
        denied = other_core.query_task("tier-op", "call-0001")
        denied_submit = other_core.submit_task(
            "tier-op",
            "call-0001",
            TOOL_COUNT,
            {"value": 1, "note": f"{ARG_SECRET}_1"},
        )
        check(
            denied.get("ok") is True
            and denied["result"].get("state") == "denied"
            and denied["result"].get("code") == "PERMISSION_DENIED"
            and denied_submit.get("ok") is True
            and denied_submit["result"].get("code") == "PERMISSION_DENIED"
            and len(executions) == before_replay_calls,
            "tier.cold_permission_isolation",
            {"query": denied, "submit": denied_submit},
        )

        managed_q = managed_core.query_task("managed-op", "managed-1")
        managed_raw_q = managed_raw_core.query_task(
            "managed-op", "managed-1"
        )
        managed_raw_submit = managed_raw_core.submit_task(
            "managed-op",
            "managed-1",
            TOOL_COUNT,
            {"value": 9301, "note": f"{ARG_SECRET}_managed"},
        )
        managed_dup = managed_core.submit_task(
            "managed-op",
            "managed-1",
            TOOL_COUNT,
            {"value": 9301, "note": f"{ARG_SECRET}_managed"},
        )
        managed_conflict = managed_core.submit_task(
            "managed-op", "managed-1", TOOL_COUNT, {"value": 999}
        )
        check(
            managed_q.get("ok") is True
            and managed_q["result"].get("state") == "terminal"
            and managed_q["result"].get("status") == "terminal_summary"
            and managed_q["result"].get("evidence") == "persistent"
            and managed_q["result"].get("accepted") is False
            and managed_q["result"].get("receipt") is None
            and managed_raw_q.get("ok") is True
            and managed_raw_q["result"].get("state") == "denied"
            and managed_raw_submit["result"].get("code") == "PERMISSION_DENIED"
            and managed_dup["result"].get("duplicate") is True
            and managed_dup["result"].get("evidence") == "persistent"
            and managed_conflict["result"].get("code") == "REQUEST_CONFLICT"
            and len(executions) == before_replay_calls,
            "tier.managed_isolation_same_manager",
            {
                "managed_query": managed_q,
                "raw_query": managed_raw_q,
                "raw_submit": managed_raw_submit,
                "duplicate": managed_dup,
                "conflict": managed_conflict,
            },
        )
        revoke_tier = manager_tier.revoke_task_authorization(grant_tier)
        check(revoke_tier.code == "REVOKED", "tier.managed_revoked", revoke_tier.to_dict())
        revoked_q = managed_core.query_task("managed-op", "managed-1")
        check(
            revoked_q["result"].get("state") == "denied",
            "tier.managed_revoked_query_denied",
            revoked_q,
        )

        cold_raw_bytes = cold_path.read_bytes()
        check(
            ARG_SECRET.encode() not in cold_raw_bytes
            and RESULT_SECRET.encode() not in cold_raw_bytes
            and grant_tier.grant_id.encode() not in cold_raw_bytes
            and manager_tier._manager_nonce.encode() not in cold_raw_bytes,
            "tier.no_bodies_or_credentials_in_cold_db",
        )
        cold_final_tier = cold_store.stats()
        check(
            cold_final_tier["row_count"] == expected_tasks
            and cold_final_tier["page_count"]
            <= cold_final_tier["effective_page_limit"]
            and cold_final_tier["can_accept_new"] is True,
            "tier.cold_store_usage",
            store_metrics(cold_final_tier),
        )
        record_old = cold_store.lookup_record(
            derive_core_request_id("tier-scope", "tier-op", "call-0001")
        )
        check(
            record_old is not None
            and len(record_old.fingerprint) == 64
            and record_old.required_permissions == frozenset({PERMISSION})
            and record_old.receipt_status == "terminal_summary",
            "tier.cold_record_shape",
        )
        phases["tiering"] = {
            "rounds": rounds_evidence,
            "hot_limit": args.hot_limit,
            "hot_keep": args.hot_keep,
            "hot_peak_tracked": hot_peak_tracked,
            "expected_tasks": expected_tasks,
            "handler_executions": len(executed_values),
            "count_handler_executions": len(executions),
            "hold_handler_executions": len(hold_calls),
            "expected_handler_executions": expected_executions,
            "cold_spilled_tasks_total": final_tier_stats.cold_spilled_tasks_total,
            "cold_history_rows": final_tier_stats.cold_history_rows,
            "cold_spill_result": spill_result,
            "cold_store_initial": store_metrics(cold_initial),
            "cold_store_final": store_metrics(cold_final_tier),
            "query_duplicate_conflict_cancel": {
                "query": old_q["result"],
                "duplicate": duplicate["result"],
                "conflict": conflict["result"],
                "wrong_tool": wrong_tool["result"],
                "cancel_replay": cancelled_again["result"],
                "unknown_query": unknown_cold["result"],
                "unknown_duplicate": unknown_dup["result"],
                "permission_denied_query": denied["result"],
                "permission_denied_submit": denied_submit["result"],
            },
            "managed_isolation": {
                "managed_query": managed_q["result"],
                "raw_query": managed_raw_q["result"],
                "raw_submit": managed_raw_submit["result"],
                "duplicate": managed_dup["result"],
                "conflict": managed_conflict["result"],
                "revoked_query": revoked_q["result"],
            },
            "no_bodies_or_credentials_in_cold_db": True,
        }

        # Independent restart on the same cold store.
        current_stage = "tiering_restart"
        restart_executions: list[int] = []

        def restart_handler(arguments: dict[str, Any], context: Any) -> Any:
            restart_executions.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        runtime_restart = ToolRuntime(
            cleanup_grace_s=0.2,
            history_store=cold_store,
            history_keep_terminal=0,
        )
        restart_plugin = PluginSpec(
            "tier-restart-plugin",
            (
                ToolSpec(
                    TOOL_COUNT,
                    "Restart tier count.",
                    {
                        "value": ParamSpec("integer"),
                        "note": ParamSpec("string", required=False),
                    },
                    frozenset({PERMISSION}),
                    restart_handler,
                    default_timeout_s=3.0,
                ),
            ),
        )
        check(
            runtime_restart.register_plugin(restart_plugin).code
            == "PLUGIN_REGISTERED"
            and runtime_restart.start_plugin("tier-restart-plugin").code
            == "STARTED",
            "tier.restart_plugin_started",
        )
        manager_restart = AsyncTaskManager(
            runtime_restart,
            max_concurrency=2,
            max_queue_size=4,
            shutdown_timeout_s=2.0,
            max_terminal_history=args.hot_keep,
            max_tracked_tasks=args.hot_limit,
            history_store=cold_store,
            history_keep_terminal=args.hot_keep,
        )
        add_cleanup_manager(manager_restart)
        restart_core = start_service(
            "tier-restart-raw.sock",
            runtime_restart,
            manager_restart,
            CoreHostBinding("tier-scope", AUTH),
        )
        fresh_grant = manager_restart.issue_task_authorization(
            AUTH, name="fresh-managed"
        )
        restart_managed_core = start_service(
            "tier-restart-managed.sock",
            runtime_restart,
            manager_restart,
            CoreHostBinding("tier-managed", fresh_grant),
        )
        restart_raw_managed_core = start_service(
            "tier-restart-managed-raw.sock",
            runtime_restart,
            manager_restart,
            CoreHostBinding("tier-managed", AUTH),
        )
        restart_q = restart_core.query_task("tier-op", "call-0001")
        restart_dup = restart_core.submit_task(
            "tier-op",
            "call-0001",
            TOOL_COUNT,
            {"value": 1, "note": f"{ARG_SECRET}_1"},
        )
        restart_conflict = restart_core.submit_task(
            "tier-op", "call-0001", TOOL_COUNT, {"value": 9999}
        )
        restart_cancel = restart_core.cancel_task(
            "tier-op", "call-0001"
        )
        restart_unknown = restart_core.query_task(
            "tier-op", "call-unknown"
        )
        restart_managed_fresh = restart_managed_core.query_task(
            "managed-op", "managed-1"
        )
        restart_managed_raw = restart_raw_managed_core.query_task(
            "managed-op", "managed-1"
        )
        restart_managed_submit = restart_managed_core.submit_task(
            "managed-op",
            "managed-1",
            TOOL_COUNT,
            {"value": 9301, "note": f"{ARG_SECRET}_managed"},
        )
        restart_managed_raw_submit = restart_raw_managed_core.submit_task(
            "managed-op",
            "managed-1",
            TOOL_COUNT,
            {"value": 9301, "note": f"{ARG_SECRET}_managed"},
        )
        runtime_restart_q = runtime_restart.query_receipt(
            derive_core_request_id(
                "tier-scope", "tier-op", "call-0001"
            ),
            TOOL_COUNT,
            AUTH,
        )
        managed_request_id = derive_core_request_id(
            "tier-managed", "managed-op", "managed-1"
        )
        runtime_restart_managed_q = runtime_restart.query_receipt(
            managed_request_id, TOOL_COUNT, AUTH
        )
        runtime_restart_invoke = runtime_restart.invoke(
            ToolRequest(
                derive_core_request_id(
                    "tier-scope", "tier-op", "call-0001"
                ),
                TOOL_COUNT,
                {"value": 1, "note": f"{ARG_SECRET}_1"},
            ),
            AUTH,
        )
        runtime_restart_managed_invoke = runtime_restart.invoke(
            ToolRequest(
                managed_request_id, TOOL_COUNT, {"value": 9301}
            ),
            AUTH,
        )
        check(
            restart_q.get("ok") is True
            and restart_q["result"].get("state") == "terminal"
            and restart_q["result"].get("code") == "OK"
            and restart_q["result"].get("evidence") == "persistent"
            and restart_dup.get("ok") is True
            and restart_dup["result"].get("duplicate") is True
            and restart_dup["result"].get("state") == "terminal"
            and restart_dup["result"].get("evidence") == "persistent"
            and restart_conflict["result"].get("code") == "REQUEST_CONFLICT"
            and restart_cancel["result"].get("state") == "terminal"
            and restart_cancel["result"].get("evidence") == "persistent"
            and restart_unknown["result"].get("state") == "unknown"
            and restart_unknown["result"].get("code") == "OUTCOME_UNKNOWN"
            and restart_unknown["result"].get("evidence") == "persistent_unknown",
            "tier.restart_unmanaged_query_replay",
            {
                "query": restart_q,
                "duplicate": restart_dup,
                "conflict": restart_conflict,
                "cancel": restart_cancel,
                "unknown": restart_unknown,
            },
        )
        check(
            restart_managed_fresh.get("ok") is True
            and restart_managed_fresh["result"].get("state") == "not_found"
            and restart_managed_raw["result"].get("state") == "not_found"
            and restart_managed_submit["result"].get("code")
            == "REQUEST_CONFLICT"
            and restart_managed_raw_submit["result"].get("code")
            == "PERMISSION_DENIED"
            and runtime_restart_q.state == "terminal"
            and runtime_restart_q.code == "OK"
            and runtime_restart_managed_q.state == "not_found"
            and runtime_restart_invoke.status == "terminal_summary"
            and runtime_restart_invoke.code == "OK"
            and runtime_restart_managed_invoke.code == "REQUEST_CONFLICT"
            and restart_executions == [],
            "tier.restart_managed_isolation_and_runtime_fallback",
            {
                "managed_fresh": restart_managed_fresh,
                "managed_raw": restart_managed_raw,
                "managed_submit": restart_managed_submit,
                "managed_raw_submit": restart_managed_raw_submit,
                "runtime_query": runtime_restart_q.to_dict(),
                "runtime_managed_query": runtime_restart_managed_q.to_dict(),
                "runtime_invoke": runtime_restart_invoke.to_dict(),
                "runtime_managed_invoke": runtime_restart_managed_invoke.to_dict(),
            },
        )
        phases["tiering"]["restart"] = {
            "query": restart_q["result"],
            "duplicate": restart_dup["result"],
            "conflict": restart_conflict["result"],
            "cancel": restart_cancel["result"],
            "unknown": restart_unknown["result"],
            "managed_fresh_grant_query": restart_managed_fresh["result"],
            "managed_raw_query": restart_managed_raw["result"],
            "managed_cross_submit": restart_managed_submit["result"],
            "managed_raw_submit": restart_managed_raw_submit["result"],
            "runtime_query": runtime_restart_q.to_dict(),
            "runtime_managed_query": runtime_restart_managed_q.to_dict(),
            "runtime_invoke": runtime_restart_invoke.to_dict(),
            "runtime_managed_invoke": runtime_restart_managed_invoke.to_dict(),
            "restart_handler_executions": len(restart_executions),
        }

        # --------------------------------------------------------------
        # Phase B: cold history capacity exhaustion/recovery + maintenance.
        # --------------------------------------------------------------
        current_stage = "cold_capacity"
        cap_cold_path = temp_root / "cap-history.sqlite3"
        cap_cold = SqliteHistoryStore(
            str(cap_cold_path),
            page_size=1024,
            max_pages=args.capacity_cold_pages,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        cap_cold_initial = cap_cold.stats()
        cap_calls: list[int] = []

        def cap_handler(arguments: dict[str, Any], context: Any) -> Any:
            cap_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        cap_runtime = ToolRuntime(
            cleanup_grace_s=0.2,
            history_store=cap_cold,
            history_keep_terminal=0,
        )
        cap_plugin = PluginSpec(
            "cap-plugin",
            (
                ToolSpec(
                    TOOL_COUNT,
                    "Cap count.",
                    {
                        "value": ParamSpec("integer"),
                        "note": ParamSpec("string", required=False),
                    },
                    frozenset({PERMISSION}),
                    cap_handler,
                    default_timeout_s=3.0,
                ),
            ),
        )
        check(
            cap_runtime.register_plugin(cap_plugin).code
            == "PLUGIN_REGISTERED"
            and cap_runtime.start_plugin("cap-plugin").code == "STARTED",
            "capacity_cold.plugin_started",
        )
        cap_manager = AsyncTaskManager(
            cap_runtime,
            max_concurrency=2,
            max_queue_size=8,
            shutdown_timeout_s=2.0,
            max_terminal_history=0,
            max_tracked_tasks=8,
            history_store=cap_cold,
            history_keep_terminal=0,
        )
        add_cleanup_manager(cap_manager)
        cap_ids = [
            "req-" + hashlib.sha256(str(i).encode()).hexdigest()[:16]
            for i in range(160)
        ]
        random.Random(7).shuffle(cap_ids)
        accepted_cap: list[tuple[str, int]] = []
        cap_rejection: Any = None
        for index, rid in enumerate(cap_ids):
            submitted = cap_manager.submit_task(
                ToolRequest(rid, TOOL_COUNT, {"value": index}), AUTH
            )
            if not submitted.accepted:
                cap_rejection = submitted
                break
            accepted_cap.append((rid, index))
            done = cap_manager.wait_task(
                rid, TOOL_COUNT, AUTH, timeout_s=3.0
            )
            check(done.code == "OK", "capacity_cold.task_ok", done.to_dict())
            cap_manager.maintain()
        check(
            cap_rejection is not None
            and cap_rejection.code == "CAPACITY_EXCEEDED"
            and cap_rejection.state == "rejected",
            "capacity_cold.new_identity_rejected",
            cap_rejection.to_dict() if cap_rejection is not None else None,
        )
        expected_cap_calls = len(accepted_cap)
        check(
            len(cap_calls) == expected_cap_calls,
            "capacity_cold.no_side_effect_before_rejection",
            {"executions": len(cap_calls), "accepted": expected_cap_calls},
        )
        cap_stats = cap_manager.stats()
        cap_store_stats = cap_cold.stats()
        check(
            cap_stats.cold_capacity_rejections_total >= 1
            and cap_store_stats["capacity_rejections"] >= 1
            and cap_stats.cold_history_rows == expected_cap_calls
            and cap_store_stats["row_count"] == expected_cap_calls
            and cap_store_stats["can_accept_new"] is False,
            "capacity_cold.rejection_and_usage_stats",
            {
                "manager": cap_stats.to_dict(),
                "store": store_metrics(cap_store_stats),
            },
        )
        old_rid, old_value = accepted_cap[0]
        cap_old_q = cap_manager.query_task(old_rid, TOOL_COUNT, AUTH)
        cap_old_dup = cap_manager.submit_task(
            ToolRequest(old_rid, TOOL_COUNT, {"value": old_value}), AUTH
        )
        cap_old_conflict = cap_manager.submit_task(
            ToolRequest(
                old_rid, TOOL_COUNT, {"value": old_value + 10000}
            ),
            AUTH,
        )
        check(
            cap_old_q.cold_history is True
            and cap_old_q.code == "OK"
            and cap_old_dup.accepted is True
            and cap_old_dup.duplicate is True
            and cap_old_conflict.code == "REQUEST_CONFLICT"
            and len(cap_calls) == expected_cap_calls,
            "capacity_cold.old_query_and_replay_work_while_full",
        )
        cap_before_maint = cap_cold.stats()
        with open(str(cap_cold_path) + "-wal", "wb") as handle:
            handle.write(b"w" * 128)
        with open(str(cap_cold_path) + "-shm", "wb") as handle:
            handle.write(b"s" * 64)
        cap_unknown_file = str(cap_cold_path) + ".unknown-note"
        with open(cap_unknown_file, "wb") as handle:
            handle.write(b"unknown-file-must-not-be-touched")
        cap_maint = cap_cold.maintenance(
            vacuum=True, clean_sidecars=True
        )
        check(
            cap_maint["rows_preserved"] is True
            and cap_maint["rows_after"] == expected_cap_calls
            and cap_maint["row_digest_before"]
            == cap_maint["row_digest_after"]
            and cap_maint["reclaimed_pages"] > 0
            and cap_maint["after"]["can_accept_new"] is True
            and cap_maint["status"] == "ok"
            and cap_maint["busy"] is False
            and cap_maint["concurrent_change"] is False
            and cap_maint["sidecars_removed"] == {}
            and cap_maint["sidecar_handling"] == "sqlite"
            and cap_maint["after"]["sidecar_bytes_hard_limited"] is False
            and cap_maint["after"]["max_bytes_scope"]
            == "primary_db_pages_plus_journal_reserve_estimate"
            and os.path.exists(cap_unknown_file)
            and Path(cap_unknown_file).read_bytes()
            == b"unknown-file-must-not-be-touched",
            "capacity_cold.maintenance_reclaims_and_preserves",
            {k: cap_maint[k] for k in (
                "rows_before", "rows_after", "rows_preserved",
                "reclaimed_pages", "reclaimed_bytes",
                "status", "busy", "concurrent_change",
                "sidecars_removed", "sidecar_handling",
                "sidecars_before", "sidecars_after",
                "before", "after",
            )},
        )
        after_maint_rid = "req-after-cold-maintenance"
        after_maint = cap_manager.submit_task(
            ToolRequest(after_maint_rid, TOOL_COUNT, {"value": 8001}),
            AUTH,
        )
        check(after_maint.accepted is True, "capacity_cold.submit_after_maintenance")
        check(
            cap_manager.wait_task(
                after_maint_rid, TOOL_COUNT, AUTH, timeout_s=3.0
            ).code == "OK",
            "capacity_cold.after_maintenance_ok",
        )
        check(
            len(cap_calls) == expected_cap_calls + 1,
            "capacity_cold.after_maintenance_executed_once",
        )
        old_limit_pages = cap_cold.stats()["max_pages"]
        cap_cold.set_limits(max_pages=48)
        after_limit_rid = "req-after-cold-limit"
        after_limit = cap_manager.submit_task(
            ToolRequest(after_limit_rid, TOOL_COUNT, {"value": 8002}),
            AUTH,
        )
        check(after_limit.accepted is True, "capacity_cold.submit_after_limit")
        check(
            cap_manager.wait_task(
                after_limit_rid, TOOL_COUNT, AUTH, timeout_s=3.0
            ).code == "OK",
            "capacity_cold.after_limit_ok",
        )
        check(
            len(cap_calls) == expected_cap_calls + 2
            and cap_cold.count() == expected_cap_calls + 2
            and cap_cold.stats()["max_pages"] > old_limit_pages,
            "capacity_cold.final_counts",
        )
        phases["cold_capacity_recovery"] = {
            "accepted_before_rejection": expected_cap_calls,
            "rejected_new_identities": 1,
            "rejection_code": cap_rejection.code,
            "handler_executions_before_recovery": expected_cap_calls,
            "handler_executions_after_recovery": len(cap_calls),
            "manager_stats": cap_stats.to_dict(),
            "store_initial": store_metrics(cap_cold_initial),
            "store_before_maintenance": store_metrics(cap_before_maint),
            "maintenance": {
                "rows_before": cap_maint["rows_before"],
                "rows_after": cap_maint["rows_after"],
                "rows_preserved": cap_maint["rows_preserved"],
                "row_digest_before": cap_maint["row_digest_before"],
                "row_digest_after": cap_maint["row_digest_after"],
                "reclaimed_pages": cap_maint["reclaimed_pages"],
                "reclaimed_bytes": cap_maint["reclaimed_bytes"],
                "vacuum_temp_space_required_bytes": cap_maint[
                    "vacuum_temp_space_required_bytes"
                ],
                "sidecars_removed": cap_maint["sidecars_removed"],
                "status": cap_maint["status"],
                "busy": cap_maint["busy"],
                "concurrent_change": cap_maint["concurrent_change"],
                "sidecar_handling": cap_maint["sidecar_handling"],
                "limits_scope": cap_maint["after"].get(
                    "max_bytes_scope"
                ),
                "before": store_metrics(cap_maint["before"]),
                "after": store_metrics(cap_maint["after"]),
            },
            "after_maintenance_submit": {
                "request_id": after_maint_rid,
                "accepted": after_maint.accepted,
                "code": after_maint.code,
            },
            "after_limit_increase": {
                "old_max_pages": old_limit_pages,
                "new_max_pages": cap_cold.stats()["max_pages"],
                "request_id": after_limit_rid,
                "accepted": after_limit.accepted,
            },
            "old_query_still_cold_ok": cap_old_q.cold_history,
            "old_duplicate_still_works": cap_old_dup.duplicate,
            "old_conflict_rejected": cap_old_conflict.code,
            "store_final": store_metrics(cap_cold.stats()),
        }

        # --------------------------------------------------------------
        # Phase C: durable SqliteStore capacity admission and maintenance.
        # --------------------------------------------------------------
        current_stage = "store_capacity"
        cap_sql_path = temp_root / "cap-store.sqlite3"
        cap_sql = SqliteStore(
            str(cap_sql_path),
            busy_timeout_s=0.1,
            page_size=1024,
            max_pages=args.capacity_store_pages,
            journal_reserve_pages=2,
            insert_headroom_pages=1,
        )
        sql_calls: list[int] = []

        def sql_handler(arguments: dict[str, Any], context: Any) -> Any:
            sql_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        sql_runtime = ToolRuntime(
            cleanup_grace_s=0.2,
            store=cap_sql,
        )
        sql_plugin = PluginSpec(
            "sql-cap-plugin",
            (
                ToolSpec(
                    TOOL_COUNT,
                    "SQL cap count.",
                    {
                        "value": ParamSpec("integer"),
                        "note": ParamSpec("string", required=False),
                    },
                    frozenset({PERMISSION}),
                    sql_handler,
                    default_timeout_s=3.0,
                ),
            ),
        )
        check(
            sql_runtime.register_plugin(sql_plugin).code
            == "PLUGIN_REGISTERED"
            and sql_runtime.start_plugin("sql-cap-plugin").code == "STARTED",
            "store_capacity.plugin_started",
        )
        sql_manager = AsyncTaskManager(
            sql_runtime,
            max_concurrency=1,
            max_queue_size=8,
            shutdown_timeout_s=2.0,
            max_terminal_history=64,
            max_tracked_tasks=256,
        )
        add_cleanup_manager(sql_manager)
        sql_ids = [
            "req-" + hashlib.sha256(str(i).encode()).hexdigest()[:16]
            for i in range(160)
        ]
        random.Random(4).shuffle(sql_ids)
        accepted_sql: list[tuple[str, int]] = []
        sql_rejection: Any = None
        for index, rid in enumerate(sql_ids):
            submitted = sql_manager.submit_task(
                ToolRequest(rid, TOOL_COUNT, {"value": index}), AUTH
            )
            if not submitted.accepted:
                sql_rejection = submitted
                break
            accepted_sql.append((rid, index))
            done = sql_manager.wait_task(
                rid, TOOL_COUNT, AUTH, timeout_s=3.0
            )
            check(done.code == "OK", "store_capacity.task_ok", done.to_dict())
        check(
            sql_rejection is not None
            and sql_rejection.code == "CAPACITY_EXCEEDED",
            "store_capacity.new_identity_rejected",
            sql_rejection.to_dict() if sql_rejection is not None else None,
        )
        check(
            len(sql_calls) == len(accepted_sql),
            "store_capacity.no_side_effect_before_rejection",
        )
        sql_store_stats = cap_sql.capacity_stats()
        sql_mgr_stats = sql_manager.stats()
        check(
            sql_mgr_stats.store_capacity_rejections_total >= 1
            and sql_store_stats["capacity_rejections"] >= 1
            and sql_store_stats["can_accept_new"] is False
            and sql_store_stats["row_count"] == len(accepted_sql),
            "store_capacity.rejection_and_usage_stats",
            {
                "manager": sql_mgr_stats.to_dict(),
                "store": sql_store_stats,
            },
        )
        old_sql_rid, old_sql_value = accepted_sql[0]
        old_sql_q = sql_manager.query_task(old_sql_rid, TOOL_COUNT, AUTH)
        old_sql_dup = sql_manager.submit_task(
            ToolRequest(
                old_sql_rid, TOOL_COUNT, {"value": old_sql_value}
            ),
            AUTH,
        )
        old_sql_conflict = sql_manager.submit_task(
            ToolRequest(
                old_sql_rid,
                TOOL_COUNT,
                {"value": old_sql_value + 10000},
            ),
            AUTH,
        )
        sql_unknown_file = str(cap_sql.path) + ".unknown-note"
        with open(sql_unknown_file, "wb") as handle:
            handle.write(b"unknown-file-must-not-be-touched")
        check(
            old_sql_q.code == "OK"
            and old_sql_dup.accepted is True
            and old_sql_dup.duplicate is True
            and old_sql_conflict.code == "REQUEST_CONFLICT"
            and len(sql_calls) == len(accepted_sql),
            "store_capacity.old_query_and_replay_work_while_full",
        )
        sql_maintenance = cap_sql.maintenance(
            vacuum=True, clean_sidecars=True
        )
        check(
            sql_maintenance["rows_preserved"] is True
            and sql_maintenance["rows_after"] == len(accepted_sql)
            and sql_maintenance["row_digest_before"]
            == sql_maintenance["row_digest_after"]
            and sql_maintenance["status"] == "ok"
            and sql_maintenance["busy"] is False
            and sql_maintenance["concurrent_change"] is False
            and sql_maintenance["sidecars_removed"] == {}
            and sql_maintenance["sidecar_handling"] == "sqlite"
            and os.path.exists(sql_unknown_file)
            and Path(sql_unknown_file).read_bytes()
            == b"unknown-file-must-not-be-touched",
            "store_capacity.maintenance_preserves_rows",
            {
                k: sql_maintenance[k]
                for k in (
                    "rows_before",
                    "rows_after",
                    "rows_preserved",
                    "reclaimed_pages",
                    "reclaimed_bytes",
                    "integrity_ok",
                    "status",
                    "busy",
                    "concurrent_change",
                    "sidecars_removed",
                    "sidecar_handling",
                )
            },
        )
        cap_sql.set_limits(max_pages=48)
        check(
            cap_sql.capacity_stats()["can_accept_new"] is True,
            "store_capacity.limit_increase_recovers",
        )
        after_sql_rid = "req-after-store-limit"
        after_sql = sql_manager.submit_task(
            ToolRequest(after_sql_rid, TOOL_COUNT, {"value": 8500}),
            AUTH,
        )
        check(
            after_sql.accepted is True,
            "store_capacity.submit_after_limit",
        )
        check(
            sql_manager.wait_task(
                after_sql_rid, TOOL_COUNT, AUTH, timeout_s=3.0
            ).code == "OK",
            "store_capacity.after_limit_ok",
        )
        check(
            len(sql_calls) == len(accepted_sql) + 1
            and cap_sql.capacity_stats()["row_count"]
            == len(accepted_sql) + 1,
            "store_capacity.final_counts",
        )
        phases["sqlite_store_capacity_recovery"] = {
            "accepted_before_rejection": len(accepted_sql),
            "rejected_new_identities": 1,
            "rejection_code": sql_rejection.code,
            "handler_executions_before_recovery": len(accepted_sql),
            "handler_executions_after_recovery": len(sql_calls),
            "manager_stats": sql_mgr_stats.to_dict(),
            "store_before_maintenance": sql_store_stats,
            "maintenance": {
                "rows_before": sql_maintenance["rows_before"],
                "rows_after": sql_maintenance["rows_after"],
                "rows_preserved": sql_maintenance["rows_preserved"],
                "row_digest_before": sql_maintenance["row_digest_before"],
                "row_digest_after": sql_maintenance["row_digest_after"],
                "reclaimed_pages": sql_maintenance["reclaimed_pages"],
                "reclaimed_bytes": sql_maintenance["reclaimed_bytes"],
                "integrity_ok": sql_maintenance["integrity_ok"],
                "vacuum_temp_space_required_bytes": sql_maintenance[
                    "vacuum_temp_space_required_bytes"
                ],
                "sidecars_removed": sql_maintenance["sidecars_removed"],
                "status": sql_maintenance["status"],
                "busy": sql_maintenance["busy"],
                "concurrent_change": sql_maintenance[
                    "concurrent_change"
                ],
                "sidecar_handling": sql_maintenance[
                    "sidecar_handling"
                ],
                "limits_scope": sql_maintenance["after"].get(
                    "max_bytes_scope"
                ),
                "before": sql_maintenance["before"],
                "after": sql_maintenance["after"],
            },
            "after_limit_increase": {
                "max_pages": cap_sql.capacity_stats()["max_pages"],
                "request_id": after_sql_rid,
                "accepted": after_sql.accepted,
            },
            "old_query_ok": old_sql_q.code,
            "old_duplicate": old_sql_dup.duplicate,
            "old_conflict_rejected": old_sql_conflict.code,
            "store_final": cap_sql.capacity_stats(),
        }
    except _Failure as exc:
        run_error = {
            "stage": current_stage,
            "type": "Failure",
            "message": str(exc),
        }
    except BaseException as exc:
        run_error = {
            "stage": current_stage,
            "type": type(exc).__name__,
            "message": str(exc),
            "traceback_tail": traceback.format_exc()[-3000:],
        }
    finally:
        try:
            cleanup_info = cleanup_all()
        except BaseException as exc:
            cleanup_info = {
                "errors": [f"cleanup: {type(exc).__name__}: {exc}"],
                "temp_dir_removed": not temp_root.exists(),
            }
        current_stage = "post_cleanup"
        try:
            check(
                cleanup_info.get("temp_dir_removed") is True,
                "cleanup.temp_dir_removed",
                cleanup_info,
            )
            check(
                not cleanup_info.get("errors"),
                "cleanup.no_errors",
                cleanup_info.get("errors"),
            )
            check(
                not cleanup_info.get("lingering_threads"),
                "cleanup.no_lingering_threads",
                cleanup_info.get("lingering_threads"),
            )
        except _Failure as exc:
            if run_error is None:
                run_error = {
                    "stage": current_stage,
                    "type": "Failure",
                    "message": str(exc),
                }

    finished_iso = _utc_now_iso()
    elapsed = time.monotonic() - start_mono
    status = "passed" if run_error is None and cleanup_info.get("errors") == [] else "failed"
    evidence = {
        "schema_version": 1,
        "tool": "tools-runtime-retention-tier-acceptance",
        "status": status,
        "started_at_utc": started_iso,
        "finished_at_utc": finished_iso,
        "elapsed_s": round(elapsed, 6),
        "environment": {
            "platform": platform.platform(),
            "system": platform.system(),
            "machine": platform.machine(),
            "python_version": sys.version,
            "python_executable": sys.executable,
            "pid": os.getpid(),
        },
        "parameters": {
            "rounds": args.rounds,
            "tasks_per_round": args.tasks_per_round,
            "hot_limit": args.hot_limit,
            "hot_keep": args.hot_keep,
            "cold_page_size": args.cold_page_size,
            "cold_max_pages": args.cold_max_pages,
            "capacity_cold_pages": args.capacity_cold_pages,
            "capacity_store_pages": args.capacity_store_pages,
        },
        "phases": phases,
        "checks_passed": len(checks),
        "judgment": {
            "status": status,
            "failure": run_error,
            "failed_checks": [
                {"check": "failure", "detail": run_error}
            ] if run_error is not None else [],
        },
        "cleanup": cleanup_info,
    }
    try:
        _write_evidence(output_path, evidence)
    except Exception as exc:
        print(
            f"retention_tier_acceptance: failed to write evidence: "
            f"{type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2
    if run_error is not None:
        print(
            f"retention_tier_acceptance: FAILED at {run_error.get('stage')}: "
            f"{run_error.get('message')}",
            file=sys.stderr,
        )
        return 1
    print(
        f"retention_tier_acceptance: passed checks={len(checks)} "
        f"elapsed={elapsed:.3f}s evidence={output_path}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    return run_acceptance(args)


if __name__ == "__main__":
    raise SystemExit(main())
