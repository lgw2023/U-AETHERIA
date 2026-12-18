#!/usr/bin/env python3
"""Independent synthetic stage-15 domain-I/O concurrency diagnostics.

Covers the stage-14 ``_domain_io_lock`` follow-up with real synthetic local
SQLite stores and services:

- multi-reader/writer latency, throughput, queueing/progress and starvation
  observations under a controlled slow host commit on the real paired store;
- same-database second SQLite instance and a real external process lock
  (single-busy-timeout fail-closed, then recovery);
- Manager/Core IPC close, blocked-query cancellation, in-flight grant
  revocation/cancel, and fresh-service recovery;
- exact operation-domain validation and write-lock expected-domain check
  counts (7/op invoke, 3/op query, 2 host + 2 cold write-lock checks/op);
- independent collector-only (no cold history/domain validation) external
  lock release -> first recovery submit pressure/diagnostics, kept separate
  from the governed query path;
- separately spawned RSS attribution probes (runtime-only, SQLite workload,
  SQLite page-cache raw probe, combined governed) with Python tracemalloc
  and allocator-block evidence.

``--code-root`` loads the same interface from another exported runtime path
(for example c1350d5d or an older head) for fair comparison.  JSON evidence
contains only counts, timings, status/type names and scalar diagnostics, never
local paths, request/tool IDs, fingerprints, credentials, domain/instance IDs
or peer digests.  Synthetic temporary directories are private 0700 under this
script directory and are removed on exit.  No network or real data is used.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import math
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from dual_store_perf_diagnostics import (  # noqa: E402
    _Instrumentation,
    _ProcessMetrics,
    _load_runtime,
    _round,
    _source_identity,
    _wait_worker_threads,
    _write_json_atomic,
)

TOOL_ID = "diag.echo"
PERMISSION = "diag.run"
HOST_PAGE_SIZE = 4096
HOST_MAX_BYTES = 8 * 1024 * 1024
HOST_MAX_PAGES = 2048
COLD_PAGE_SIZE = 4096
COLD_MAX_BYTES = 32 * 1024 * 1024
COLD_MAX_PAGES = 8192
RSS_CHILD_MODES = (
    "baseline",
    "runtime_memory",
    "sqlite_workload",
    "sqlite_pagecache",
    "combined_governed",
)
_PHASE_TIMEOUT_S = 20.0


class _DiagnosticsFailure(Exception):
    pass


class _Checks:
    """Collects named boolean checks with sanitized details."""

    def __init__(self) -> None:
        self.passed = 0
        self.failed: list[dict[str, Any]] = []
        self.records: list[dict[str, Any]] = []

    def add(self, condition: Any, name: str, detail: Any = "") -> bool:
        ok = bool(condition)
        if ok:
            self.passed += 1
        else:
            safe_detail = (
                detail
                if isinstance(detail, (str, int, float, bool, type(None)))
                else repr(detail)
            )
            if not isinstance(safe_detail, str):
                safe_detail = str(safe_detail)
            self.failed.append(
                {"name": name, "detail": _sanitize_text(safe_detail)[:500]}
            )
            self.records.append(
                {"name": name, "ok": False, "detail": _sanitize_text(safe_detail)[:500]}
            )
        return ok

    def merge(self, name: str, phase_failed: list[dict[str, Any]]) -> None:
        for item in phase_failed:
            self.failed.append(
                {
                    "name": f"{name}.{item.get('name', 'check')}",
                    "detail": _sanitize_text(str(item.get("detail", "")))[:500],
                }
            )

    def summary(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "failed_count": len(self.failed),
            "failed_checks": list(self.failed),
        }


class _PhaseChecks:
    def __init__(self) -> None:
        self.passed = 0
        self.failed: list[dict[str, Any]] = []

    def add(self, condition: Any, name: str, detail: Any = "") -> bool:
        ok = bool(condition)
        if ok:
            self.passed += 1
        else:
            self.failed.append(
                {
                    "name": name,
                    "detail": _sanitize_text(str(detail))[:400],
                }
            )
        return ok

    def summary(self, status: str | None = None) -> dict[str, Any]:
        return {
            "status": (
                status
                if status is not None
                else ("passed" if not self.failed else "failed")
            ),
            "passed_checks": self.passed,
            "failed_checks": list(self.failed),
        }


def _sanitize_text(text: str) -> str:
    if not isinstance(text, str):
        text = str(text)
    # Replace path-like absolute strings and control characters.
    words = []
    for token in text.split():
        if token.startswith("/") or token.startswith("file:") or "\\" in token:
            words.append("<path>")
        else:
            words.append("".join(ch if ch.isprintable() else "?" for ch in token))
    return " ".join(words)[:600]


def _sqlite_error_info(exc: BaseException) -> dict[str, Any]:
    info: dict[str, Any] = {"type": type(exc).__name__}
    for attr in ("sqlite_errorname", "sqlite_errorcode"):
        value = getattr(exc, attr, None)
        if value is not None and isinstance(value, (str, int)):
            info[attr] = value
    if isinstance(exc, sqlite3.Error):
        text = _sanitize_text(str(exc))[:160]
        info["message"] = text
    return info


def _percentiles(values_ms: list[float]) -> dict[str, Any]:
    if not values_ms:
        return {
            "count": 0,
            "min": None,
            "p50": None,
            "p95": None,
            "p99": None,
            "max": None,
            "mean": None,
        }
    ordered = sorted(values_ms)
    count = len(ordered)

    def rank(p: float) -> float:
        index = max(0, min(count - 1, int(math.ceil(p / 100.0 * count)) - 1))
        return float(ordered[index])

    return {
        "count": count,
        "min": _round(ordered[0], 4),
        "p50": _round(rank(50), 4),
        "p95": _round(rank(95), 4),
        "p99": _round(rank(99), 4),
        "max": _round(ordered[-1], 4),
        "mean": _round(sum(ordered) / count, 4),
        "percentile_method": "nearest_rank_ceil",
    }


def _max_gap_ms(timestamps: list[float]) -> float:
    if len(timestamps) < 2:
        return 0.0
    ordered = sorted(timestamps)
    return max((b - a) * 1000.0 for a, b in zip(ordered, ordered[1:]))


def _fairness_evidence_ok(fairness: Any) -> bool:
    """Independently validate gate fairness evidence for the slow phase.

    Requires real queued-grant ticket verification: every queued grant was
    checked against the minimum non-canceled pending ticket, zero violations,
    bounded strictly increasing ticket samples with order_ok=true, and no
    violation samples.  Missing runtime gate stats are not accepted here.
    """
    if not isinstance(fairness, dict) or fairness.get("available") is not True:
        return False
    if fairness.get("mode") != "fifo_min_ticket_checked":
        return False
    if not isinstance(fairness.get("scope"), str) or not fairness["scope"]:
        return False
    queued = fairness.get("queued_grants")
    checked = fairness.get("checked_grants")
    violations = fairness.get("violations")
    limit = fairness.get("sample_limit")
    samples = fairness.get("samples")
    violation_samples = fairness.get("violation_samples")
    if not (
        isinstance(queued, int)
        and queued > 0
        and checked == queued
        and violations == 0
        and isinstance(limit, int)
        and 0 < limit <= 64
        and isinstance(samples, list)
        and 0 < len(samples) <= limit
        and isinstance(violation_samples, list)
        and len(violation_samples) == 0
    ):
        return False
    tickets: list[int] = []
    for sample in samples:
        if not isinstance(sample, dict):
            return False
        ticket = sample.get("ticket")
        if not isinstance(ticket, int) or isinstance(ticket, bool):
            return False
        if sample.get("order_ok") is not True:
            return False
        if not isinstance(sample.get("kind"), str):
            return False
        tickets.append(ticket)
    return all(
        later > earlier for earlier, later in zip(tickets, tickets[1:])
    )


def _sample_integrity_ok(integrity: Any) -> bool:
    """Independently validate per-worker progress and sample accounting.

    A single aggregated total is insufficient: every reader must have
    attempted/completed at least one operation and every writer must have
    attempted/completed the expected count, with exact latency/time sample
    counts, hard-exception accounting and zero recorded errors.
    """
    if not isinstance(integrity, dict):
        return False
    readers = integrity.get("readers")
    writers = integrity.get("writers")
    totals = integrity.get("totals")
    errors = integrity.get("errors")
    rows_expected = integrity.get("expected_rows")
    if not (
        isinstance(readers, list)
        and isinstance(writers, list)
        and readers
        and writers
        and isinstance(rows_expected, dict)
        and len(readers) == rows_expected.get("readers")
        and len(writers) == rows_expected.get("writers")
        and isinstance(totals, dict)
        and isinstance(errors, dict)
        and integrity.get("workers_accounted") is True
        and integrity.get("sample_counts_exact") is True
        and integrity.get("each_worker_progressed") is True
        and isinstance(integrity.get("sample_digest_sha256"), str)
        and len(integrity["sample_digest_sha256"]) == 64
    ):
        return False
    writes_each = rows_expected.get("writes_per_writer")
    if not isinstance(writes_each, int) or writes_each <= 0:
        return False
    digest_chars = integrity["sample_digest_sha256"]
    if any(ch not in "0123456789abcdef" for ch in digest_chars):
        return False
    error_total = errors.get("total")
    by_kind = errors.get("by_kind")
    details = errors.get("details")
    limit = errors.get("details_limit")
    if not (
        error_total == 0
        and isinstance(by_kind, dict)
        and sum(
            value for value in by_kind.values() if isinstance(value, int)
        )
        == 0
        and isinstance(details, list)
        and details == []
        and isinstance(limit, int)
        and limit > 0
        and errors.get("details_truncated") is False
    ):
        return False
    seen_tickets: set[int] = set()
    for kind, rows, expected_each in (
        ("read", readers, None),
        ("write", writers, writes_each),
    ):
        for row in rows:
            if not isinstance(row, dict):
                return False
            worker = row.get("worker")
            if not isinstance(worker, int) or isinstance(worker, bool):
                return False
            key = (kind, worker)
            if key in seen_tickets:
                return False
            seen_tickets.add(key)
            attempted = row.get("attempted")
            completed = row.get("completed")
            exceptions = row.get("exceptions")
            outcome_errors = row.get("outcome_errors")
            latency_samples = row.get("latency_samples")
            done_time_samples = row.get("done_time_samples")
            if not all(
                isinstance(val, int) and not isinstance(val, bool) and val >= 0
                for val in (
                    attempted,
                    completed,
                    exceptions,
                    outcome_errors,
                    latency_samples,
                    done_time_samples,
                )
            ):
                return False
            if row.get("started") is not True or row.get("progressed") is not True:
                return False
            if attempted != completed + exceptions:
                return False
            if latency_samples != completed or done_time_samples != completed:
                return False
            if outcome_errors != 0:
                return False
            if completed < 1:
                return False
            if expected_each is not None:
                if not (
                    attempted == expected_each
                    and completed == expected_each
                    and exceptions == 0
                    and outcome_errors == 0
                ):
                    return False
            if row.get("first_completion_s") is None or row.get("last_completion_s") is None:
                return False
            if not isinstance(row.get("max_gap_ms"), (int, float)):
                return False
    totals_expected = {
        "read_attempted": sum(row["attempted"] for row in readers),
        "read_completed": sum(row["completed"] for row in readers),
        "read_exceptions": sum(row["exceptions"] for row in readers),
        "write_attempted": sum(row["attempted"] for row in writers),
        "write_completed": sum(row["completed"] for row in writers),
        "write_exceptions": sum(row["exceptions"] for row in writers),
        "latency_samples": sum(
            row["latency_samples"] for row in readers + writers
        ),
        "done_time_samples": sum(
            row["done_time_samples"] for row in readers + writers
        ),
    }
    for key, value in totals_expected.items():
        if totals.get(key) != value:
            return False
    return True


def _sqlite_probe(path: str) -> dict[str, Any]:
    """Short read-only diagnostic probe; never creates or mutates files."""
    result: dict[str, Any] = {}
    try:
        st = os.stat(path)
        result["exists"] = True
        result["db_bytes"] = int(st.st_size)
    except OSError as exc:
        result["exists"] = False
        result["stat_error"] = type(exc).__name__
        return result
    for label, suffix in (
        ("journal_bytes", "-journal"),
        ("wal_bytes", "-wal"),
        ("shm_bytes", "-shm"),
    ):
        try:
            result[label] = int(os.stat(path + suffix).st_size)
        except OSError:
            result[label] = None
    conn: sqlite3.Connection | None = None
    started = time.perf_counter()
    try:
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=0.2, isolation_level=None)
        result["open_ms"] = _round((time.perf_counter() - started) * 1000.0, 4)
        result["user_version"] = int(
            conn.execute("PRAGMA user_version").fetchone()[0]
        )
        result["page_size"] = int(conn.execute("PRAGMA page_size").fetchone()[0])
        result["page_count"] = int(conn.execute("PRAGMA page_count").fetchone()[0])
        result["journal_mode"] = str(
            conn.execute("PRAGMA journal_mode").fetchone()[0]
        )
        result["quick_check"] = str(
            conn.execute("PRAGMA quick_check(1)").fetchone()[0]
        )
        objects = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='tool_requests'"
        ).fetchone()[0]
        result["has_tool_requests_table"] = int(objects) == 1
        if result["has_tool_requests_table"]:
            result["tool_requests_rows"] = int(
                conn.execute("SELECT COUNT(*) FROM tool_requests").fetchone()[0]
            )
    except BaseException as exc:
        result["probe_error"] = _sqlite_error_info(exc)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        result["probe_elapsed_ms"] = _round(
            (time.perf_counter() - started) * 1000.0, 4
        )
    return result


def _safe_receipt_projection(receipt: Any) -> dict[str, Any]:
    if receipt is None:
        return {"present": False}
    if hasattr(receipt, "to_dict"):
        data = receipt.to_dict()
    elif isinstance(receipt, dict):
        data = receipt
    else:
        return {"present": True, "type": type(receipt).__name__}
    return {
        "present": True,
        "status": data.get("status"),
        "code": data.get("code"),
        "result": data.get("result")
        if isinstance(data.get("result"), (dict, int, float, bool, str, type(None)))
        else f"<{type(data.get('result')).__name__}>",
    }


def _safe_query_projection(query: Any) -> dict[str, Any]:
    if query is None:
        return {"present": False}
    if isinstance(query, dict):
        return {
            "present": True,
            "ok": query.get("ok"),
            "error_code": query.get("error_code"),
            "view": _safe_core_view(query.get("result")),
        }
    return {
        "present": True,
        "state": getattr(query, "state", None),
        "status": getattr(query, "status", None),
        "code": getattr(query, "code", None),
        "result_available": getattr(query, "result_available", None),
        "accepted": getattr(query, "accepted", None),
    }


def _safe_core_view(view: Any) -> dict[str, Any]:
    if not isinstance(view, dict):
        return {"present": False}
    receipt = view.get("receipt")
    result = (
        receipt.get("result")
        if isinstance(receipt, dict)
        else None
    )
    return {
        "present": True,
        "accepted": view.get("accepted"),
        "state": view.get("state"),
        "status": view.get("status"),
        "code": view.get("code"),
        "evidence": view.get("evidence"),
        "receipt_present": receipt is not None,
        "receipt_result": result,
        "result_available": view.get("result_available"),
        "reclaimed": view.get("reclaimed"),
        "cancel_requested": view.get("cancel_requested"),
    }


def _make_governed(
    tr: Any,
    directory: Path,
    label: str,
    *,
    handler: Any | None = None,
    manager: dict[str, Any] | None = None,
) -> dict[str, Any]:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    host = tr.SqliteStore(
        str(directory / "host.sqlite3"),
        page_size=HOST_PAGE_SIZE,
        max_bytes=HOST_MAX_BYTES,
        max_pages=HOST_MAX_PAGES,
        journal_reserve_pages=8,
        insert_headroom_pages=2,
        busy_timeout_s=0.05,
    )
    cold = tr.SqliteHistoryStore(
        str(directory / "cold.sqlite3"),
        page_size=COLD_PAGE_SIZE,
        max_bytes=COLD_MAX_BYTES,
        max_pages=COLD_MAX_PAGES,
        journal_reserve_pages=8,
        insert_headroom_pages=2,
        reliable_history=True,
        busy_timeout_s=0.05,
    )
    bind = tr.pair_runtime_domains(host, cold)
    if bind.get("status") != "ok" or not (
        bind.get("domain_binding") or {}
    ).get("active"):
        host.close()
        cold.close()
        raise _DiagnosticsFailure("domain pairing failed")
    counter = {"count": 0, "values": {}}
    lock = threading.Lock()

    def default_handler(arguments: dict[str, Any], context: Any) -> Any:
        value = int(arguments["value"])
        with lock:
            counter["count"] += 1
            counter["values"][value] = counter["values"].get(value, 0) + 1
        return {"value": value}

    chosen_handler = handler if handler is not None else default_handler
    runtime = tr.ToolRuntime(
        store=host,
        history_store=cold,
        history_keep_terminal=0,
        cleanup_grace_s=0.2,
        max_full_receipts=64,
        seal_compacted_requests=True,
        evict_durable_requests=True,
    )
    plugin_id = f"{label}-plugin"
    registration = runtime.register_plugin(
        tr.PluginSpec(
            plugin_id,
            (
                tr.ToolSpec(
                    TOOL_ID,
                    "Synthetic diagnostic tool.",
                    {"value": tr.ParamSpec("integer")},
                    frozenset({PERMISSION}),
                    chosen_handler,
                ),
            ),
        )
    )
    if registration.code != "PLUGIN_REGISTERED":
        raise _DiagnosticsFailure("plugin registration failed")
    started = runtime.start_plugin(plugin_id)
    if started.code != "STARTED":
        raise _DiagnosticsFailure("plugin start failed")
    auth = tr.Authorization.of(PERMISSION)
    mgr = None
    if manager is not None:
        options = dict(manager)
        mgr = tr.AsyncTaskManager(runtime, **options)
    return {
        "host": host,
        "cold": cold,
        "runtime": runtime,
        "manager": mgr,
        "auth": auth,
        "counter": counter,
        "counter_lock": lock,
        "bind": bind,
    }


def _close_governed(ctx: dict[str, Any] | None, errors: list[str]) -> None:
    if not ctx:
        return
    mgr = ctx.get("manager")
    if mgr is not None:
        try:
            receipt = mgr.shutdown(timeout_s=2.0)
            if getattr(receipt, "status", None) != "ok":
                errors.append("manager shutdown timeout")
        except Exception as exc:
            errors.append(f"manager shutdown {type(exc).__name__}")
    for key in ("host", "cold"):
        store = ctx.get(key)
        if store is not None:
            try:
                store.close()
            except Exception as exc:
                errors.append(f"{key} close {type(exc).__name__}")


def _phase_invariants(
    tr: Any, root: Path, args: argparse.Namespace
) -> dict[str, Any]:
    checks = _PhaseChecks()
    errors: list[str] = []
    directory = root / "invariants"
    ctx = None
    inst = None
    result: dict[str, Any] = {}
    try:
        ctx = _make_governed(tr, directory, "inv")
        host = ctx["host"]
        cold = ctx["cold"]
        runtime = ctx["runtime"]
        auth = ctx["auth"]
        for index in range(2):
            receipt = runtime.invoke(
                tr.ToolRequest(f"inv-w-{index}", TOOL_ID, {"value": index}),
                auth,
            )
            checks.add(
                (receipt.status, receipt.code) == ("ok", "OK"),
                "invariants.warmup_ok",
                f"status={receipt.status} code={receipt.code}",
            )
        inst = _Instrumentation(tr)
        n_inv = max(1, int(args.invariants_invokes))
        inst.reset()
        for index in range(n_inv):
            receipt = runtime.invoke(
                tr.ToolRequest(
                    f"inv-{index}", TOOL_ID, {"value": 100 + index}
                ),
                auth,
            )
            checks.add(
                (receipt.status, receipt.code) == ("ok", "OK"),
                "invariants.invoke_ok",
                f"status={receipt.status} code={receipt.code}",
            )
        inv_counts = inst.snapshot()
        n_q = max(1, int(args.invariants_queries))
        inst.reset()
        for _ in range(n_q):
            query = runtime.query_receipt("inv-0", TOOL_ID, auth)
            checks.add(
                (query.state, query.code) == ("terminal", "OK"),
                "invariants.query_ok",
                f"state={query.state} code={query.code}",
            )
        query_counts = inst.snapshot()
        checks.add(
            inv_counts.get("validate_runtime_domain_calls") == 7 * n_inv,
            "invariants.invoke_seven_domain_validations",
            f"expected={7 * n_inv} actual={inv_counts.get('validate_runtime_domain_calls')}",
        )
        checks.add(
            inv_counts.get("_validate_active_pair_fast_calls") == 7 * n_inv,
            "invariants.invoke_seven_fast_pair_checks",
            f"expected={7 * n_inv} actual={inv_counts.get('_validate_active_pair_fast_calls')}",
        )
        checks.add(
            inv_counts.get("expected_host_lock_checks") == 2 * n_inv,
            "invariants.invoke_two_host_write_lock_checks",
            f"expected={2 * n_inv} actual={inv_counts.get('expected_host_lock_checks')}",
        )
        checks.add(
            inv_counts.get("expected_history_lock_checks") == 2 * n_inv,
            "invariants.invoke_two_cold_write_lock_checks",
            f"expected={2 * n_inv} actual={inv_counts.get('expected_history_lock_checks')}",
        )
        checks.add(
            query_counts.get("validate_runtime_domain_calls") == 3 * n_q,
            "invariants.query_three_domain_validations",
            f"expected={3 * n_q} actual={query_counts.get('validate_runtime_domain_calls')}",
        )
        checks.add(
            query_counts.get("_validate_active_pair_fast_calls") == 3 * n_q,
            "invariants.query_three_fast_pair_checks",
            f"expected={3 * n_q} actual={query_counts.get('_validate_active_pair_fast_calls')}",
        )
        checks.add(
            query_counts.get("expected_host_lock_checks", 0) == 0
            and query_counts.get("expected_history_lock_checks", 0) == 0,
            "invariants.query_no_write_lock_checks",
            f"counts={query_counts!r}",
        )
        if hasattr(host, "domain_io_gate_stats"):
            inv_gate = host.domain_io_gate_stats()
            inv_gate_ok = (
                inv_gate.get("fairness_mode")
                == "fifo_min_ticket_checked"
                and inv_gate.get("fairness_violations") == 0
                and not inv_gate.get("fairness_violation_samples")
                and inv_gate.get("fairness_checked_grants")
                == inv_gate.get("queued_grants")
            )
        else:
            inv_gate_ok = True
        checks.add(
            inv_gate_ok,
            "invariants.gate_fairness_verified",
            f"gate={inv_gate!r}" if hasattr(host, "domain_io_gate_stats") else "gate_stats_unavailable",
        )
        result = {
            "invocations": n_inv,
            "queries": n_q,
            "invoke_counts": inv_counts,
            "query_counts": query_counts,
            "gate_stats_available": hasattr(host, "domain_io_gate_stats"),
        }
    except BaseException as exc:
        errors.append(f"invariants {type(exc).__name__}")
        checks.add(False, "invariants.exception", type(exc).__name__)
    finally:
        if inst is not None:
            try:
                inst.close()
            except Exception as exc:
                errors.append(f"instrument close {type(exc).__name__}")
        _close_governed(ctx, errors)
        _wait_worker_threads()
        try:
            shutil.rmtree(directory)
        except Exception as exc:
            if directory.exists():
                errors.append(f"invariants cleanup {type(exc).__name__}")
    summary = checks.summary()
    summary.update(result)
    summary["errors"] = errors
    summary["temp_dir_removed"] = not directory.exists()
    return summary


def _install_slow_commit(
    host: Any,
    delay_s: float,
    every: int,
    state: dict[str, Any],
    errors: list[str],
) -> Any:
    """Wrap host finish to hold a real SQLite EXCLUSIVE lock for delay_s.

    The wrapper runs inside the host finish call while the store's write
    gate/RLock is held, matching a slow synchronous=FULL commit window.
    """
    original = getattr(host, "_finish_terminal_impl", None)
    if not callable(original):
        raise _DiagnosticsFailure("slow commit hook unavailable")
    state.update(
        {
            "calls": 0,
            "slow_events": 0,
            "slow_hold_ms_max": 0.0,
            "lock_errors": 0,
        }
    )
    lock = threading.Lock()

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        with lock:
            state["calls"] += 1
            call_index = state["calls"]
        if delay_s > 0 and every > 0 and call_index % every == 0:
            conn = None
            started = time.perf_counter()
            try:
                conn = sqlite3.connect(host.path, timeout=5.0)
                conn.execute("BEGIN EXCLUSIVE")
                with lock:
                    state["slow_events"] += 1
                time.sleep(delay_s)
            except Exception as exc:
                with lock:
                    state["lock_errors"] += 1
                errors.append(f"slow commit lock {type(exc).__name__}")
            finally:
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                with lock:
                    if elapsed_ms > state["slow_hold_ms_max"]:
                        state["slow_hold_ms_max"] = elapsed_ms
                if conn is not None:
                    try:
                        conn.rollback()
                    except Exception as exc:
                        with lock:
                            state["lock_errors"] += 1
                        errors.append(f"slow commit rollback {type(exc).__name__}")
                    try:
                        conn.close()
                    except Exception as exc:
                        with lock:
                            state["lock_errors"] += 1
                        errors.append(f"slow commit close {type(exc).__name__}")
        return original(*args, **kwargs)

    host._finish_terminal_impl = wrapper  # type: ignore[method-assign]
    return original


def _phase_slow_commit(
    tr: Any, root: Path, args: argparse.Namespace
) -> dict[str, Any]:
    checks = _PhaseChecks()
    errors: list[str] = []
    directory = root / "slow"
    ctx = None
    slow_state: dict[str, Any] = {}
    gate_before: Any = None
    gate_after: Any = None
    result: dict[str, Any] = {}
    try:
        # Build explicitly so cold history handle can be passed to manager.
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        host = tr.SqliteStore(
            str(directory / "host.sqlite3"),
            page_size=HOST_PAGE_SIZE,
            max_bytes=HOST_MAX_BYTES,
            max_pages=HOST_MAX_PAGES,
            journal_reserve_pages=8,
            insert_headroom_pages=2,
            busy_timeout_s=0.05,
        )
        cold = tr.SqliteHistoryStore(
            str(directory / "cold.sqlite3"),
            page_size=COLD_PAGE_SIZE,
            max_bytes=COLD_MAX_BYTES,
            max_pages=COLD_MAX_PAGES,
            journal_reserve_pages=8,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=0.05,
        )
        ctx = {
            "host": host,
            "cold": cold,
            "runtime": None,
            "manager": None,
            "auth": None,
        }
        gate_stats_available = hasattr(host, "domain_io_gate_stats")

        def current_gate_stats() -> dict[str, Any]:
            if not gate_stats_available:
                return {
                    "available": False,
                    "source": "runtime_without_gate_stats",
                }
            try:
                stats = host.domain_io_gate_stats()
            except BaseException as exc:
                return {
                    "available": False,
                    "source": "gate_stats_error",
                    "error_type": type(exc).__name__,
                }
            stats = dict(stats)
            stats["available"] = True
            return stats

        bind = tr.pair_runtime_domains(host, cold)
        checks.add(
            bind.get("status") == "ok"
            and bool((bind.get("domain_binding") or {}).get("active")),
            "slow.pair_active",
            f"status={bind.get('status')}",
        )
        counter_lock = threading.Lock()
        exec_counts: dict[int, int] = {}

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            with counter_lock:
                exec_counts[value] = exec_counts.get(value, 0) + 1
            return {"value": value}

        runtime = tr.ToolRuntime(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            cleanup_grace_s=0.2,
            max_full_receipts=64,
            seal_compacted_requests=True,
            evict_durable_requests=True,
        )
        reg = runtime.register_plugin(
            tr.PluginSpec(
                "slow-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Synthetic diagnostic tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                    ),
                ),
            )
        )
        checks.add(reg.code == "PLUGIN_REGISTERED", "slow.plugin_registered", reg.code)
        checks.add(
            runtime.start_plugin("slow-plugin").code == "STARTED",
            "slow.plugin_started",
        )
        auth = tr.Authorization.of(PERMISSION)
        mgr = tr.AsyncTaskManager(
            runtime,
            max_concurrency=2,
            max_queue_size=64,
            shutdown_timeout_s=2.0,
            max_terminal_history=64,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
            max_retired_grants=2048,
            max_tracked_tasks=512,
            history_store=cold,
            history_keep_terminal=0,
        )
        ctx.update({"runtime": runtime, "manager": mgr, "auth": auth})
        warm_request = tr.ToolRequest("slow-warm-target", TOOL_ID, {"value": 0})
        warm_status = mgr.submit_task(warm_request, auth)
        checks.add(warm_status.accepted, "slow.warm_submit", warm_status.code)
        warm_view = mgr.wait_task("slow-warm-target", TOOL_ID, auth, timeout_s=3.0)
        checks.add(
            (warm_view.state, warm_view.status, warm_view.code)
            == ("terminal", "ok", "OK"),
            "slow.warm_terminal",
            f"state={warm_view.state} status={warm_view.status} code={warm_view.code}",
        )
        with counter_lock:
            exec_counts.clear()
        gate_before = current_gate_stats()
        delay = max(0.0, float(args.slow_commit_ms) / 1000.0)
        every = max(1, int(args.slow_commit_every))
        _install_slow_commit(host, delay, every, slow_state, errors)
        readers = max(1, int(args.readers))
        writers = max(1, int(args.writers))
        writes_each = max(1, int(args.writes_per_writer))
        total_writes = writers * writes_each
        read_latencies: list[float] = []
        write_latencies: list[float] = []
        read_done_times: list[float] = []
        write_done_times: list[float] = []
        metrics_lock = threading.Lock()
        start_readers = threading.Event()
        stop_readers = threading.Event()
        reader_started_events = [
            threading.Event() for _ in range(readers)
        ]
        active_readers = [0]
        active_writers = [0]
        errors_total = 0
        errors_by_kind: dict[str, int] = {}
        errors_details: list[str] = []
        sample_digest = hashlib.sha256()
        progress = {
            "last_completed": 0,
            "last_time": time.perf_counter(),
            "max_gap_s": 0.0,
            "samples": 0,
            "polls": 0,
            "active_readers_max": 0,
            "active_writers_max": 0,
            "no_progress_samples": 0,
        }

        def new_worker_stats(index: int) -> dict[str, Any]:
            return {
                "worker": index,
                "started": False,
                "attempted": 0,
                "completed": 0,
                "exceptions": 0,
                "outcome_errors": 0,
                "latency_samples": 0,
                "done_time_samples": 0,
                "first_completion_s": None,
                "last_completion_s": None,
                "max_gap_ms": 0.0,
                "min_ms": None,
                "max_ms": None,
                "progressed": False,
            }

        reader_stats = [
            new_worker_stats(index) for index in range(readers)
        ]
        writer_stats = [
            new_worker_stats(index) for index in range(writers)
        ]

        def note_error_locked(kind: str, detail: str) -> None:
            nonlocal errors_total
            errors_total += 1
            errors_by_kind[kind] = errors_by_kind.get(kind, 0) + 1
            if len(errors_details) < 32:
                errors_details.append(
                    f"{kind}:{_sanitize_text(detail)[:160]}"
                )

        def record_worker_sample_locked(
            row: dict[str, Any],
            elapsed_ms: float,
            done_at: float,
            kind: str,
            worker_index: int,
            outcome_label: str,
        ) -> None:
            row["completed"] += 1
            row["latency_samples"] += 1
            row["done_time_samples"] += 1
            row["progressed"] = True
            elapsed_s = done_at - phase_start
            if row["first_completion_s"] is None:
                row["first_completion_s"] = _round(elapsed_s, 6)
            if row["last_completion_s"] is not None:
                gap_ms = max(
                    0.0,
                    (done_at - (phase_start + row["last_completion_s"]))
                    * 1000.0,
                )
                if gap_ms > row["max_gap_ms"]:
                    row["max_gap_ms"] = _round(gap_ms, 4)
            row["last_completion_s"] = _round(elapsed_s, 6)
            if row["min_ms"] is None or elapsed_ms < row["min_ms"]:
                row["min_ms"] = _round(elapsed_ms, 4)
            if row["max_ms"] is None or elapsed_ms > row["max_ms"]:
                row["max_ms"] = _round(elapsed_ms, 4)
            if kind == "read":
                read_latencies.append(elapsed_ms)
                read_done_times.append(done_at)
            else:
                write_latencies.append(elapsed_ms)
                write_done_times.append(done_at)
            sample_digest.update(
                f"{kind}:{worker_index}:{elapsed_ms:.6f}:{outcome_label}\n".encode(
                    "utf-8"
                )
            )

        def writer_worker(worker_index: int) -> None:
            row = writer_stats[worker_index]
            with metrics_lock:
                row["started"] = True
                active_writers[0] += 1
                if active_writers[0] > progress["active_writers_max"]:
                    progress["active_writers_max"] = active_writers[0]
            try:
                for index in range(writes_each):
                    value = 1000 + worker_index * 1000 + index
                    request = tr.ToolRequest(
                        f"slow-w-{worker_index}-{index}",
                        TOOL_ID,
                        {"value": value},
                    )
                    with metrics_lock:
                        row["attempted"] += 1
                    started = time.perf_counter()
                    try:
                        receipt = runtime.invoke(request, auth)
                    except BaseException as exc:
                        with metrics_lock:
                            row["exceptions"] += 1
                            note_error_locked(
                                "write_exception", type(exc).__name__
                            )
                        continue
                    elapsed_ms = (time.perf_counter() - started) * 1000.0
                    done_at = time.perf_counter()
                    outcome_ok = (receipt.status, receipt.code) == (
                        "ok",
                        "OK",
                    )
                    result_ok = bool(
                        isinstance(receipt.result, dict)
                        and receipt.result.get("value") == value
                    )
                    with metrics_lock:
                        record_worker_sample_locked(
                            row,
                            elapsed_ms,
                            done_at,
                            "write",
                            worker_index,
                            f"{receipt.status}/{receipt.code}",
                        )
                        if not outcome_ok:
                            row["outcome_errors"] += 1
                            note_error_locked(
                                "write_status",
                                f"{receipt.status}/{receipt.code}",
                            )
                        if not result_ok:
                            row["outcome_errors"] += 1
                            note_error_locked(
                                "write_result_mismatch",
                                "value_mismatch",
                            )
            finally:
                with metrics_lock:
                    active_writers[0] -= 1

        def reader_worker(worker_index: int) -> None:
            row = reader_stats[worker_index]
            with metrics_lock:
                row["started"] = True
                active_readers[0] += 1
                if active_readers[0] > progress["active_readers_max"]:
                    progress["active_readers_max"] = active_readers[0]
                reader_started_events[worker_index].set()
            try:
                start_readers.wait(3.0)
                while not stop_readers.is_set():
                    with metrics_lock:
                        row["attempted"] += 1
                    started = time.perf_counter()
                    try:
                        status = mgr.query_task(
                            "slow-warm-target", TOOL_ID, auth
                        )
                    except BaseException as exc:
                        with metrics_lock:
                            row["exceptions"] += 1
                            note_error_locked(
                                "read_exception", type(exc).__name__
                            )
                        continue
                    elapsed_ms = (time.perf_counter() - started) * 1000.0
                    done_at = time.perf_counter()
                    outcome_ok = (
                        status.state == "terminal"
                        and status.status in ("ok", "terminal_summary")
                        and status.code == "OK"
                    )
                    with metrics_lock:
                        record_worker_sample_locked(
                            row,
                            elapsed_ms,
                            done_at,
                            "read",
                            worker_index,
                            f"{status.state}/{status.status}/{status.code}",
                        )
                        if not outcome_ok:
                            row["outcome_errors"] += 1
                            note_error_locked(
                                "read_status",
                                f"{status.state}/{status.status}/{status.code}",
                            )
            finally:
                with metrics_lock:
                    active_readers[0] -= 1

        reader_threads = [
            threading.Thread(
                target=reader_worker,
                args=(i,),
                name=f"diag-reader-{i}",
                daemon=True,
            )
            for i in range(readers)
        ]
        writer_threads = [
            threading.Thread(
                target=writer_worker,
                args=(i,),
                name=f"diag-writer-{i}",
                daemon=True,
            )
            for i in range(writers)
        ]
        phase_start = time.perf_counter()
        for thread in reader_threads:
            thread.start()
        readers_started_ok = all(
            event.wait(timeout=2.0) for event in reader_started_events
        )
        checks.add(
            readers_started_ok,
            "slow.all_reader_threads_started",
            f"started={sum(1 for e in reader_started_events if e.is_set())} readers={readers}",
        )
        start_readers.set()
        for thread in writer_threads:
            thread.start()
        deadline = phase_start + _PHASE_TIMEOUT_S
        while any(thread.is_alive() for thread in writer_threads):
            if time.monotonic() >= deadline:
                with metrics_lock:
                    note_error_locked(
                        "writer_phase_timeout", "phase_deadline"
                    )
                break
            now = time.perf_counter()
            with metrics_lock:
                progress["polls"] += 1
                completed = len(read_latencies) + len(write_latencies)
                if completed != progress["last_completed"]:
                    progress["last_completed"] = completed
                    progress["last_time"] = now
                else:
                    gap = now - progress["last_time"]
                    if gap > progress["max_gap_s"]:
                        progress["max_gap_s"] = gap
                    progress["samples"] += 1
                    if gap >= 0.1:
                        progress["no_progress_samples"] += 1
            time.sleep(0.02)
        for index, thread in enumerate(writer_threads):
            thread.join(timeout=2.0)
            if thread.is_alive():
                with metrics_lock:
                    note_error_locked(
                        "writer_thread_lingering", f"worker={index}"
                    )
        writer_elapsed = time.perf_counter() - phase_start
        # Diagnostic observer synchronization: let every already-started
        # reader attempt at least one completion after writers finish so
        # per-worker starvation cannot be hidden by aggregate totals.  This
        # is bounded CLI observation pacing, not a storage timeout/retry;
        # missing progress is reported as a failed per-worker check.
        progress_deadline = time.monotonic() + 0.5
        while time.monotonic() < progress_deadline:
            with metrics_lock:
                all_progressed = all(
                    row["completed"] > 0 for row in reader_stats
                )
            if all_progressed:
                break
            time.sleep(0.002)
        stop_readers.set()
        for index, thread in enumerate(reader_threads):
            thread.join(timeout=2.0)
            if thread.is_alive():
                with metrics_lock:
                    note_error_locked(
                        "reader_thread_lingering", f"worker={index}"
                    )
        total_elapsed = time.perf_counter() - phase_start
        gate_after = current_gate_stats()
        with metrics_lock:
            read_ms = list(read_latencies)
            write_ms = list(write_latencies)
            read_done = list(read_done_times)
            write_done = list(write_done_times)
            read_rows = [dict(row) for row in reader_stats]
            write_rows = [dict(row) for row in writer_stats]
            error_snapshot = {
                "total": errors_total,
                "by_kind": dict(errors_by_kind),
                "details": list(errors_details),
                "details_limit": 32,
                "details_truncated": errors_total > len(errors_details),
            }
            digest_hex = sample_digest.hexdigest()
            progress_snapshot = dict(progress)
            progress_snapshot["active_readers_max"] = progress[
                "active_readers_max"
            ]
            progress_snapshot["active_writers_max"] = progress[
                "active_writers_max"
            ]
        checks.add(
            error_snapshot["total"] == 0,
            "slow.operations_all_ok",
            f"errors={error_snapshot!r}",
        )
        errors_accounted = (
            error_snapshot["total"]
            == sum(error_snapshot["by_kind"].values())
            and len(error_snapshot["details"])
            == min(
                error_snapshot["total"],
                error_snapshot["details_limit"],
            )
        )
        checks.add(
            errors_accounted,
            "slow.errors_accounted_no_omission",
            f"errors={error_snapshot!r}",
        )
        read_completed = sum(row["completed"] for row in read_rows)
        write_completed = sum(row["completed"] for row in write_rows)
        read_exceptions = sum(row["exceptions"] for row in read_rows)
        write_exceptions = sum(row["exceptions"] for row in write_rows)
        read_attempted = sum(row["attempted"] for row in read_rows)
        write_attempted = sum(row["attempted"] for row in write_rows)
        workers_accounted = (
            all(
                row["attempted"]
                == row["completed"] + row["exceptions"]
                for row in read_rows + write_rows
            )
            and read_attempted
            == read_completed + read_exceptions
            and write_attempted
            == write_completed + write_exceptions
            and all(
                row["attempted"] == writes_each
                and row["completed"] == writes_each
                and row["exceptions"] == 0
                for row in write_rows
            )
        )
        sample_counts_exact = (
            len(read_ms) == read_completed
            and len(read_done) == read_completed
            and len(write_ms) == write_completed
            and len(write_done) == write_completed
            and all(
                row["latency_samples"] == row["completed"]
                and row["done_time_samples"] == row["completed"]
                for row in read_rows + write_rows
            )
            and sum(
                row["latency_samples"] for row in read_rows + write_rows
            )
            == len(read_ms) + len(write_ms)
        )
        each_worker_progressed = (
            all(
                row["started"]
                and row["attempted"] >= 1
                and row["completed"] >= 1
                for row in read_rows
            )
            and all(
                row["started"]
                and row["attempted"] == writes_each
                and row["completed"] == writes_each
                for row in write_rows
            )
        )
        checks.add(
            workers_accounted,
            "slow.worker_operation_accounting",
            f"readers={read_rows!r} writers={write_rows!r}",
        )
        checks.add(
            sample_counts_exact,
            "slow.operation_sample_integrity",
            f"read={len(read_ms)}/{len(read_done)}/{read_completed} write={len(write_ms)}/{len(write_done)}/{write_completed}",
        )
        checks.add(
            each_worker_progressed,
            "slow.every_reader_writer_progressed",
            f"readers={[(r['worker'],r['attempted'],r['completed']) for r in read_rows]!r} writers={[(w['worker'],w['attempted'],w['completed']) for w in write_rows]!r}",
        )
        checks.add(
            write_completed == total_writes and write_exceptions == 0,
            "slow.all_writes_completed",
            f"expected={total_writes} completed={write_completed} exceptions={write_exceptions}",
        )
        with counter_lock:
            executed_values = dict(exec_counts)
        execution_ok = (
            len(executed_values) == total_writes
            and all(count == 1 for count in executed_values.values())
            and 0 not in executed_values
        )
        checks.add(
            execution_ok,
            "slow.each_write_executed_once",
            f"values={len(executed_values)} total={sum(executed_values.values())}",
        )
        checks.add(
            slow_state.get("calls") == total_writes,
            "slow.finish_calls_match_writes",
            f"calls={slow_state.get('calls')} writes={total_writes}",
        )
        expected_slow = total_writes // every if delay > 0 else 0
        checks.add(
            slow_state.get("slow_events") == expected_slow,
            "slow.injected_slow_commits_match",
            f"expected={expected_slow} actual={slow_state.get('slow_events')}",
        )
        checks.add(
            slow_state.get("lock_errors", 0) == 0 and not errors,
            "slow.slow_commit_lock_clean",
            f"state={slow_state!r} errors={errors[:4]!r}",
        )
        read_stats = _percentiles(read_ms)
        write_stats = _percentiles(write_ms)
        completion_times = sorted(read_done + write_done)
        max_gap = _max_gap_ms(completion_times)
        progress_gap_ms = _round(progress_snapshot["max_gap_s"] * 1000.0, 4)
        max_gap = max(max_gap, progress_gap_ms)
        slow_ms = float(args.slow_commit_ms)
        fairness_evidence: dict[str, Any] = {
            "available": bool(
                isinstance(gate_after, dict)
                and gate_after.get("available") is True
                and gate_after.get("fairness_mode") is not None
            ),
            "mode": (
                gate_after.get("fairness_mode")
                if isinstance(gate_after, dict)
                else None
            ),
            "scope": (
                gate_after.get("fairness_scope")
                if isinstance(gate_after, dict)
                else None
            ),
            "queued_grants": (
                gate_after.get("queued_grants")
                if isinstance(gate_after, dict)
                else None
            ),
            "checked_grants": (
                gate_after.get("fairness_checked_grants")
                if isinstance(gate_after, dict)
                else None
            ),
            "violations": (
                gate_after.get("fairness_violations")
                if isinstance(gate_after, dict)
                else None
            ),
            "samples": (
                list(gate_after.get("grant_order_samples") or [])
                if isinstance(gate_after, dict)
                else []
            ),
            "sample_limit": (
                gate_after.get("fairness_sample_limit")
                if isinstance(gate_after, dict)
                else None
            ),
            "violation_samples": (
                list(
                    gate_after.get("fairness_violation_samples")
                    or []
                )
                if isinstance(gate_after, dict)
                else []
            ),
        }
        fairness_ok = (
            _fairness_evidence_ok(fairness_evidence)
            if fairness_evidence["available"]
            else True
        )
        checks.add(
            fairness_ok,
            "slow.gate_fairness_order_evidence",
            f"fairness={fairness_evidence!r}",
        )
        gate_state_available = fairness_evidence["available"]
        if gate_state_available:
            gate_state_ok = bool(
                gate_after.get("active_readers") == 0
                and gate_after.get("queued") == 0
                and gate_after.get("queued_readers") == 0
                and gate_after.get("queued_writers") == 0
                and gate_after.get("writer_active") is False
                and gate_after.get("read_slots_in_use") == 0
                and isinstance(gate_after.get("read_pool_size"), int)
                and 1 <= gate_after.get("read_pool_size") <= 16
                and gate_after.get("read_connections_cached", 0)
                <= gate_after.get("read_pool_size")
                and gate_after.get("read_connections_created", 0)
                >= gate_after.get("read_connections_cached", 0)
            )
        else:
            gate_state_ok = True
        checks.add(
            gate_state_ok,
            "slow.gate_state_clean",
            f"gate_after={gate_after!r}",
        )
        starvation: dict[str, Any] = {
            "starvation_definition": (
                "per-reader/per-writer progress rows and max gaps prevent "
                "aggregate masking; latency tail ratio is reported against "
                "the injected slow commit; gate fairness evidence is real "
                "min-ticket queue dispatch verification with bounded samples"
            ),
            "slow_commit_ms": _round(slow_ms, 4),
            "max_read_latency_ms": read_stats["max"],
            "max_write_latency_ms": write_stats["max"],
            "tail_excess_read_over_slow_commit_ms": (
                _round(float(read_stats["max"]) - slow_ms, 4)
                if read_stats["max"] is not None
                else None
            ),
            "tail_ratio_read_over_slow_commit": (
                _round(float(read_stats["max"]) / slow_ms, 4)
                if read_stats["max"] is not None and slow_ms > 0
                else None
            ),
            "reads_over_1p75_slow_commit": (
                sum(1 for value in read_ms if value > slow_ms * 1.75)
                if slow_ms > 0
                else 0
            ),
            "observed_double_commit_starvation": (
                bool(read_stats["max"] is not None and slow_ms > 0 and float(read_stats["max"]) > slow_ms * 1.75)
            ),
            "max_completion_gap_ms": _round(max_gap, 4),
            "max_read_completion_gap_ms": _round(_max_gap_ms(read_done), 4),
            "max_write_completion_gap_ms": _round(_max_gap_ms(write_done), 4),
            "gate_before": gate_before,
            "gate_after": gate_after,
            "gate_fairness": fairness_evidence,
        }
        result = {
            "throughput": {
                "reads_per_s": _round(len(read_ms) / total_elapsed, 2) if total_elapsed > 0 else None,
                "writes_per_s": _round(len(write_ms) / total_elapsed, 2) if total_elapsed > 0 else None,
                "writer_elapsed_s": _round(writer_elapsed, 4),
                "total_elapsed_s": _round(total_elapsed, 4),
                "reads_total": len(read_ms),
                "writes_total": len(write_ms),
            },
            "read_latency_ms": read_stats,
            "write_latency_ms": write_stats,
            "queueing_progress": {
                "sampler_polls": progress_snapshot["polls"],
                "samples": progress_snapshot["samples"],
                "no_progress_samples_ge_100ms": progress_snapshot["no_progress_samples"],
                "max_no_progress_gap_ms": progress_gap_ms,
                "max_active_readers_sampled": progress_snapshot["active_readers_max"],
                "max_active_writers_sampled": progress_snapshot["active_writers_max"],
                "max_completion_gap_ms": _round(_max_gap_ms(completion_times), 4),
            },
            "starvation": starvation,
            "sample_integrity": {
                "scope": (
                    "one latency and one completion-time sample per returned "
                    "operation appended under one metrics lock; hard exceptions "
                    "accounted separately; per-worker rows prevent aggregate "
                    "masking; streaming sha256 covers completion order and outcome"
                ),
                "expected_rows": {
                    "readers": readers,
                    "writers": writers,
                    "writes_per_writer": writes_each,
                },
                "readers": read_rows,
                "writers": write_rows,
                "totals": {
                    "read_attempted": read_attempted,
                    "read_completed": read_completed,
                    "read_exceptions": read_exceptions,
                    "write_attempted": write_attempted,
                    "write_completed": write_completed,
                    "write_exceptions": write_exceptions,
                    "latency_samples": len(read_ms) + len(write_ms),
                    "done_time_samples": len(read_done) + len(write_done),
                },
                "workers_accounted": workers_accounted,
                "sample_counts_exact": sample_counts_exact,
                "each_worker_progressed": each_worker_progressed,
                "sample_digest_sha256": digest_hex,
                "errors": error_snapshot,
            },
            "slow_commit": dict(slow_state),
        }
        checks.add(
            _sample_integrity_ok(result["sample_integrity"]),
            "slow.sample_integrity_verified",
            f"sample_integrity={result['sample_integrity']!r}",
        )
    except BaseException as exc:
        errors.append(f"slow phase {type(exc).__name__}")
        checks.add(False, "slow.exception", type(exc).__name__)
    finally:
        host_obj = ctx.get("host") if isinstance(ctx, dict) else None
        if ctx is not None:
            try:
                host_obj.__dict__.pop("_finish_terminal_impl", None)
            except Exception:
                pass
        _close_governed(ctx, errors)
        if host_obj is not None and hasattr(host_obj, "domain_io_gate_stats"):
            try:
                cleanup_stats = host_obj.domain_io_gate_stats()
                cleanup_stats = dict(cleanup_stats)
                cleanup_stats["available"] = True
            except BaseException as exc:
                cleanup_stats = {
                    "available": False,
                    "source": "gate_cleanup_stats_error",
                    "error_type": type(exc).__name__,
                }
            result["gate_cleanup"] = cleanup_stats
            if cleanup_stats.get("available") is True:
                cleanup_ok = bool(
                    cleanup_stats.get("active_readers") == 0
                    and cleanup_stats.get("queued") == 0
                    and cleanup_stats.get("queued_readers") == 0
                    and cleanup_stats.get("queued_writers") == 0
                    and cleanup_stats.get("writer_active") is False
                    and cleanup_stats.get("read_slots_in_use") == 0
                    and cleanup_stats.get("read_connections_cached") == 0
                    and isinstance(
                        cleanup_stats.get("read_pool_size"), int
                    )
                    and 1 <= cleanup_stats.get("read_pool_size") <= 16
                )
            else:
                cleanup_ok = True
            checks.add(
                cleanup_ok,
                "slow.gate_cleanup_state",
                f"gate_cleanup={cleanup_stats!r}",
            )
        else:
            result["gate_cleanup"] = {
                "available": False,
                "source": "runtime_without_gate_stats",
            }
        _wait_worker_threads()
        try:
            shutil.rmtree(directory)
        except Exception as exc:
            if directory.exists():
                errors.append(f"slow cleanup {type(exc).__name__}")
    summary = checks.summary()
    summary.update(result)
    summary["errors"] = errors
    summary["temp_dir_removed"] = not directory.exists()
    return summary


def _phase_cross_locks(
    tr: Any, root: Path, args: argparse.Namespace
) -> dict[str, Any]:
    checks = _PhaseChecks()
    errors: list[str] = []
    directory = root / "locks"
    ctx = None
    proc: subprocess.Popen[str] | None = None
    second = None
    result: dict[str, Any] = {}
    try:
        ctx = _make_governed(tr, directory, "locks")
        host = ctx["host"]
        cold = ctx["cold"]
        runtime = ctx["runtime"]
        auth = ctx["auth"]
        warm = runtime.invoke(
            tr.ToolRequest("locks-warm", TOOL_ID, {"value": 0}), auth
        )
        checks.add(
            (warm.status, warm.code) == ("ok", "OK"),
            "locks.warm_ok",
            f"status={warm.status} code={warm.code}",
        )
        with ctx["counter_lock"]:
            ctx["counter"]["count"] = 0
            ctx["counter"]["values"].clear()

        # Same database, a second SqliteStore instance holds BEGIN EXCLUSIVE.
        second = tr.SqliteStore(
            host.path,
            page_size=HOST_PAGE_SIZE,
            max_bytes=HOST_MAX_BYTES,
            max_pages=HOST_MAX_PAGES,
            journal_reserve_pages=8,
            insert_headroom_pages=2,
            busy_timeout_s=0.05,
        )
        lock_conn: sqlite3.Connection | None = None
        second_lock_release: dict[str, Any] = {
            "rollback_ok": None,
            "close_ok": None,
        }
        second_failure: dict[str, Any] = {}
        try:
            connect = getattr(second, "_connect", None)
            if callable(connect):
                lock_conn = connect(existing_only=True)
            else:
                lock_conn = sqlite3.connect(second.path, timeout=5.0)
            lock_conn.execute("BEGIN EXCLUSIVE")
            started = time.perf_counter()
            failed = runtime.query_receipt("locks-warm", TOOL_ID, auth)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            second_failure = {
                "state": failed.state,
                "status": failed.status,
                "code": failed.code,
                "result_available": failed.result_available,
                "elapsed_ms": _round(elapsed_ms, 4),
                "busy_timeout_s": 0.05,
                "single_busy_wait_bounds_ms": [30.0, 600.0],
                "cache_conn_closed_after_failure": (
                    getattr(host, "_domain_read_conn", None) is None
                ),
                "retries": 0,
            }
            checks.add(
                (failed.state, failed.code)
                == ("storage_error", "STORAGE_UNAVAILABLE"),
                "locks.same_db_second_instance_fail_closed",
                f"state={failed.state} code={failed.code}",
            )
            checks.add(
                30.0 <= elapsed_ms < 600.0,
                "locks.same_db_second_instance_single_busy_wait",
                f"elapsed_ms={elapsed_ms:.3f}",
            )
            checks.add(
                getattr(host, "_domain_read_conn", None) is None,
                "locks.same_db_second_instance_cache_closed",
            )
        except BaseException as exc:
            checks.add(False, "locks.same_db_second_instance_exception", type(exc).__name__)
        finally:
            if lock_conn is not None:
                try:
                    lock_conn.rollback()
                    second_lock_release["rollback_ok"] = True
                except Exception as exc:
                    second_lock_release["rollback_ok"] = False
                    second_lock_release["rollback_error_type"] = type(exc).__name__
                try:
                    lock_conn.close()
                    second_lock_release["close_ok"] = True
                except Exception as exc:
                    second_lock_release["close_ok"] = False
                    second_lock_release["close_error_type"] = type(exc).__name__
            if second is not None:
                try:
                    second.close()
                except Exception as exc:
                    errors.append(f"second close {type(exc).__name__}")
        recovered = runtime.query_receipt("locks-warm", TOOL_ID, auth)
        checks.add(
            (recovered.state, recovered.status, recovered.code)
            == ("terminal", "ok", "OK"),
            "locks.same_db_second_instance_recovered",
            f"state={recovered.state} code={recovered.code}",
        )
        with ctx["counter_lock"]:
            handler_count_after_second = int(ctx["counter"]["count"])
        checks.add(
            handler_count_after_second == 0,
            "locks.same_db_second_instance_zero_execution",
            f"count={handler_count_after_second}",
        )

        # Real external process lock: child holds BEGIN EXCLUSIVE until told.
        child_code = (
            "import sqlite3,sys\n"
            "path=sys.stdin.readline().strip()\n"
            "conn=sqlite3.connect(path, timeout=5.0)\n"
            "conn.execute('BEGIN EXCLUSIVE')\n"
            "sys.stdout.write('LOCKED\\n'); sys.stdout.flush()\n"
            "sys.stdin.readline()\n"
            "conn.rollback(); conn.close()\n"
            "sys.stdout.write('RELEASED\\n'); sys.stdout.flush()\n"
        )
        external_failure: dict[str, Any] = {}
        child_exit: dict[str, Any] = {}
        try:
            proc = subprocess.Popen(
                [sys.executable, "-B", "-c", child_code],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                bufsize=1,
            )
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(host.path + "\n")
            proc.stdin.flush()
            ready = False
            read_started = time.monotonic()
            while time.monotonic() - read_started < 3.0:
                line = proc.stdout.readline()
                if line.strip() == "LOCKED":
                    ready = True
                    break
                if proc.poll() is not None:
                    break
            checks.add(ready, "locks.external_process_locked")
            if ready:
                started = time.perf_counter()
                failed = runtime.query_receipt("locks-warm", TOOL_ID, auth)
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                external_failure = {
                    "state": failed.state,
                    "status": failed.status,
                    "code": failed.code,
                    "elapsed_ms": _round(elapsed_ms, 4),
                    "busy_timeout_s": 0.05,
                    "single_busy_wait_bounds_ms": [30.0, 600.0],
                    "cache_conn_closed_after_failure": (
                        getattr(host, "_domain_read_conn", None) is None
                    ),
                    "retries": 0,
                }
                checks.add(
                    (failed.state, failed.code)
                    == ("storage_error", "STORAGE_UNAVAILABLE"),
                    "locks.external_process_fail_closed",
                    f"state={failed.state} code={failed.code}",
                )
                checks.add(
                    30.0 <= elapsed_ms < 600.0,
                    "locks.external_process_single_busy_wait",
                    f"elapsed_ms={elapsed_ms:.3f}",
                )
                checks.add(
                    getattr(host, "_domain_read_conn", None) is None,
                    "locks.external_process_cache_closed",
                )
            try:
                proc.stdin.write("release\n")
                proc.stdin.flush()
                proc.stdin.close()
            except Exception as exc:
                errors.append(f"external stdin {type(exc).__name__}")
            try:
                returncode = proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                returncode = proc.wait(timeout=2.0)
                errors.append("external child killed after timeout")
            try:
                if proc.stdout is not None:
                    released_line = proc.stdout.readline().strip()
                else:
                    released_line = ""
            except Exception:
                released_line = ""
            child_exit = {
                "returncode": returncode,
                "released_line_seen": released_line == "RELEASED",
                "reaped": proc.poll() is not None,
            }
            checks.add(
                returncode == 0 and released_line == "RELEASED",
                "locks.external_process_exited_cleanly",
                f"returncode={returncode} released={released_line!r}",
            )
            checks.add(
                proc.poll() is not None,
                "locks.external_process_reaped",
            )
        except BaseException as exc:
            checks.add(False, "locks.external_process_exception", type(exc).__name__)
        finally:
            if proc is not None:
                if proc.poll() is None:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
                for pipe in (proc.stdin, proc.stdout):
                    if pipe is not None:
                        try:
                            pipe.close()
                        except Exception:
                            pass
                result["external_process_cleanup_reaped"] = proc.poll() is not None
        recovered_external = runtime.query_receipt("locks-warm", TOOL_ID, auth)
        checks.add(
            (recovered_external.state, recovered_external.status, recovered_external.code)
            == ("terminal", "ok", "OK"),
            "locks.external_process_recovered_query",
            f"state={recovered_external.state} code={recovered_external.code}",
        )
        with ctx["counter_lock"]:
            count_after_external = int(ctx["counter"]["count"])
        checks.add(
            count_after_external == 0,
            "locks.external_process_zero_query_execution",
            f"count={count_after_external}",
        )
        recovered_write = runtime.invoke(
            tr.ToolRequest("locks-after-external", TOOL_ID, {"value": 7}),
            auth,
        )
        checks.add(
            (recovered_write.status, recovered_write.code) == ("ok", "OK"),
            "locks.external_process_recovered_write",
            f"status={recovered_write.status} code={recovered_write.code}",
        )
        result.update(
            {
                "same_database_second_instance": {
                    "failed_query": second_failure,
                    "lock_release": second_lock_release,
                    "recovered": {
                        "state": recovered.state,
                        "status": recovered.status,
                        "code": recovered.code,
                    },
                    "handler_executions": handler_count_after_second,
                },
                "external_process_lock": {
                    "failed_query": external_failure,
                    "child": child_exit,
                    "recovered": {
                        "state": recovered_external.state,
                        "status": recovered_external.status,
                        "code": recovered_external.code,
                    },
                    "handler_executions_after_query": count_after_external,
                    "recovered_write_status": recovered_write.status,
                    "recovered_write_code": recovered_write.code,
                },
            }
        )
    except BaseException as exc:
        errors.append(f"locks phase {type(exc).__name__}")
        checks.add(False, "locks.exception", type(exc).__name__)
    finally:
        _close_governed(ctx, errors)
        _wait_worker_threads()
        try:
            shutil.rmtree(directory)
        except Exception as exc:
            if directory.exists():
                errors.append(f"locks cleanup {type(exc).__name__}")
    summary = checks.summary()
    summary.update(result)
    summary["errors"] = errors
    summary["temp_dir_removed"] = not directory.exists()
    return summary


def _wait_manager_idle(mgr: Any, timeout_s: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            stats = mgr.stats().to_dict()
            if (
                stats.get("queued_tasks", 0) == 0
                and stats.get("running_tasks", 0) == 0
                and stats.get("active_dispatches", 0) == 0
                and stats.get("cleaning_tasks", 0) == 0
            ):
                return True
        except Exception:
            return False
        time.sleep(0.005)
    return False


def _wait_core_terminal(
    client: Any, operation: str, call: str, timeout_s: float = 3.0
) -> dict[str, Any] | None:
    deadline = time.monotonic() + timeout_s
    last: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        try:
            last = client.query_task(operation, call)
        except Exception as exc:
            return {"client_error_type": type(exc).__name__}
        view = (
            last.get("result") if isinstance(last, dict) else None
        )
        if isinstance(view, dict) and view.get("state") in (
            "terminal",
            "unknown",
            "storage_error",
            "denied",
            "not_found",
        ):
            return last
        time.sleep(0.005)
    return last


def _phase_ipc(
    tr: Any, root: Path, args: argparse.Namespace
) -> dict[str, Any]:
    checks = _PhaseChecks()
    errors: list[str] = []
    result: dict[str, Any] = {}

    # ---- Substep 1: Core service stop while query waits on slow commit ----
    dir_core = root / "ipc_core"
    ctx_core = None
    svc_core = None
    client_core = None
    slow_entered = threading.Event()
    slow_release = threading.Event()
    slow_thread: threading.Thread | None = None
    query_thread: threading.Thread | None = None
    core_result: dict[str, Any] = {}
    try:
        ctx_core = _make_governed(tr, dir_core, "core")
        host = ctx_core["host"]
        cold = ctx_core["cold"]
        runtime = ctx_core["runtime"]
        auth = ctx_core["auth"]
        mgr = tr.AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=4,
            shutdown_timeout_s=2.0,
            max_terminal_history=32,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
            max_retired_grants=2048,
            max_tracked_tasks=128,
            history_store=cold,
            history_keep_terminal=32,
        )
        ctx_core["manager"] = mgr
        sock = str(root / "core-c.sock")
        svc_core = tr.LocalCoreService(
            sock,
            runtime,
            mgr,
            tr.CoreHostBinding("diag-core", auth),
            max_frame_bytes=65536,
            max_connections=8,
            frame_timeout_s=2.0,
            io_timeout_s=1.0,
        )
        svc_core.start()
        client_core = tr.SyntheticCore(sock, request_timeout_s=1.5)
        operation = "diag-core-op"
        warm = client_core.submit_task(operation, "warm", TOOL_ID, {"value": 0})
        checks.add(
            isinstance(warm, dict)
            and warm.get("ok") is True
            and (warm.get("result") or {}).get("accepted") is True,
            "ipc.core_warm_submit",
            f"ok={warm.get('ok') if isinstance(warm, dict) else None}",
        )
        warm_terminal = _wait_core_terminal(client_core, operation, "warm")
        warm_view = (
            (warm_terminal or {}).get("result")
            if isinstance(warm_terminal, dict)
            else None
        )
        checks.add(
            isinstance(warm_view, dict)
            and (warm_view.get("state"), warm_view.get("status"), warm_view.get("code"))
            == ("terminal", "ok", "OK"),
            "ipc.core_warm_terminal",
            f"view={_safe_core_view(warm_view)!r}",
        )
        original_finish = getattr(host, "_finish_terminal_impl", None)
        if callable(original_finish):
            fired = {"done": False}

            def slow_finish(*a: Any, **kw: Any) -> Any:
                if not fired["done"]:
                    fired["done"] = True
                    conn = None
                    try:
                        conn = sqlite3.connect(host.path, timeout=5.0)
                        conn.execute("BEGIN EXCLUSIVE")
                        slow_entered.set()
                        slow_release.wait(3.0)
                    finally:
                        if conn is not None:
                            try:
                                conn.rollback()
                            except Exception:
                                pass
                            try:
                                conn.close()
                            except Exception:
                                pass
                return original_finish(*a, **kw)

            host._finish_terminal_impl = slow_finish  # type: ignore[method-assign]
        checks.add(
            callable(original_finish), "ipc.slow_commit_hook_available"
        )
        slow_response_box: dict[str, Any] = {}

        def submit_slow() -> None:
            try:
                slow_response_box["response"] = client_core.submit_task(
                    operation, "slow", TOOL_ID, {"value": 1}
                )
            except BaseException as exc:
                slow_response_box["error"] = type(exc).__name__

        slow_thread = threading.Thread(target=submit_slow, daemon=True)
        slow_thread.start()
        entered = slow_entered.wait(2.0)
        checks.add(entered, "ipc.slow_commit_entered")
        query_box: dict[str, Any] = {}

        def blocked_query() -> None:
            started = time.perf_counter()
            try:
                query_box["response"] = client_core.query_task(
                    operation, "warm"
                )
            except BaseException as exc:
                query_box["error_type"] = type(exc).__name__
            query_box["elapsed_s"] = time.perf_counter() - started

        query_thread = threading.Thread(target=blocked_query, daemon=True)
        if entered:
            query_thread.start()
            time.sleep(0.05)
        alive_before_stop = query_thread.is_alive()
        stop_receipt = None
        stop_elapsed = 0.0
        if svc_core is not None:
            started = time.perf_counter()
            stop_receipt = svc_core.stop(timeout_s=0.25)
            stop_elapsed = time.perf_counter() - started
        stop_status = getattr(stop_receipt, "status", None)
        stop_code = getattr(stop_receipt, "code", None)
        stop_active = getattr(stop_receipt, "active_connections", None)
        stop_lingering = getattr(stop_receipt, "lingering_threads", None)
        checks.add(
            stop_status == "ok"
            and stop_code == "CLOSED"
            and stop_active == 0
            and stop_lingering == 0
            and stop_elapsed <= 0.45,
            "ipc.core_stop_clean_under_blocked_query",
            f"status={stop_status} code={stop_code} active={stop_active} lingering={stop_lingering} elapsed_ms={stop_elapsed*1000:.2f}",
        )
        slow_release.set()
        if slow_thread is not None:
            slow_thread.join(timeout=2.0)
            checks.add(
                not slow_thread.is_alive(),
                "ipc.slow_submit_thread_exited",
            )
        if query_thread is not None:
            query_thread.join(timeout=1.0)
            if query_thread.is_alive():
                # Old/blocking runtime without cancellation keeps the
                # server thread alive until release settles; service stop
                # already returned its receipt above.
                checks.add(False, "ipc.blocked_query_thread_exited", "thread still alive")
            else:
                checks.add(True, "ipc.blocked_query_thread_exited")
        if client_core is not None:
            try:
                client_core.close()
            except Exception:
                pass
            client_core = None
        if svc_core is not None:
            try:
                svc_core.stop(timeout_s=1.0)
            except Exception:
                pass
            svc_core = None
        cleanup_ok = _wait_manager_idle(mgr, 2.0)
        checks.add(cleanup_ok, "ipc.core_manager_idle_after_release")
        core_result = {
            "blocked_query_alive_before_stop": alive_before_stop,
            "stop": {
                "status": stop_status,
                "code": stop_code,
                "active_connections": stop_active,
                "lingering_threads": stop_lingering,
                "elapsed_ms": _round(stop_elapsed * 1000.0, 4),
            },
            "blocked_query_client_error_type": query_box.get("error_type"),
            "blocked_query_elapsed_ms": _round(
                float(query_box.get("elapsed_s", 0.0)) * 1000.0, 4
            ),
            "slow_commit_entered": entered,
            "slow_submit_error_type": slow_response_box.get("error"),
        }
    except BaseException as exc:
        errors.append(f"ipc core {type(exc).__name__}")
        checks.add(False, "ipc.core_exception", type(exc).__name__)
    finally:
        slow_release.set()
        if slow_thread is not None:
            slow_thread.join(timeout=2.0)
        if query_thread is not None:
            query_thread.join(timeout=1.0)
        if client_core is not None:
            try:
                client_core.close()
            except Exception:
                pass
        if svc_core is not None:
            try:
                svc_core.stop(timeout_s=1.0)
            except Exception:
                pass
        _close_governed(ctx_core, errors)
        _wait_worker_threads()
        try:
            shutil.rmtree(dir_core)
        except Exception as exc:
            if dir_core.exists():
                errors.append(f"ipc core cleanup {type(exc).__name__}")

    # ---- Substep 2: SqliteStore.close wakes blocked reader ----
    dir_store = root / "ipc_store"
    ctx_store = None
    store_result: dict[str, Any] = {}
    try:
        ctx_store = _make_governed(tr, dir_store, "storeclose")
        host2 = ctx_store["host"]
        runtime2 = ctx_store["runtime"]
        auth2 = ctx_store["auth"]
        warm2 = runtime2.invoke(
            tr.ToolRequest("store-warm", TOOL_ID, {"value": 0}), auth2
        )
        checks.add(
            (warm2.status, warm2.code) == ("ok", "OK"),
            "ipc.store_warm_ok",
        )
        original_finish2 = getattr(host2, "_finish_terminal_impl", None)
        entered2 = threading.Event()
        release2 = threading.Event()
        if callable(original_finish2):
            fired2 = {"done": False}

            def slow_finish2(*a: Any, **kw: Any) -> Any:
                if not fired2["done"]:
                    fired2["done"] = True
                    conn = None
                    try:
                        conn = sqlite3.connect(host2.path, timeout=5.0)
                        conn.execute("BEGIN EXCLUSIVE")
                        entered2.set()
                        release2.wait(3.0)
                    finally:
                        if conn is not None:
                            try:
                                conn.rollback()
                            except Exception:
                                pass
                            try:
                                conn.close()
                            except Exception:
                                pass
                return original_finish2(*a, **kw)

            host2._finish_terminal_impl = slow_finish2  # type: ignore[method-assign]
        checks.add(callable(original_finish2), "ipc.store_slow_commit_hook_available")
        writer_box: dict[str, Any] = {}

        def writer2() -> None:
            try:
                receipt = runtime2.invoke(
                    tr.ToolRequest("store-slow", TOOL_ID, {"value": 1}), auth2
                )
                writer_box["status"] = receipt.status
                writer_box["code"] = receipt.code
            except BaseException as exc:
                writer_box["error_type"] = type(exc).__name__

        writer_thread2 = threading.Thread(target=writer2, daemon=True)
        writer_thread2.start()
        entered_ok = entered2.wait(2.0)
        checks.add(entered_ok, "ipc.store_slow_commit_entered")
        reader_box: dict[str, Any] = {}

        def reader2() -> None:
            started = time.perf_counter()
            try:
                query = runtime2.query_receipt("store-warm", TOOL_ID, auth2)
                reader_box["state"] = query.state
                reader_box["code"] = query.code
            except BaseException as exc:
                reader_box["error_type"] = type(exc).__name__
            reader_box["elapsed_s"] = time.perf_counter() - started

        reader_thread2 = threading.Thread(target=reader2, daemon=True)
        if entered_ok:
            reader_thread2.start()
            time.sleep(0.04)
        close_started = time.perf_counter()
        host2.close()
        close_elapsed = time.perf_counter() - close_started
        reader_thread2.join(timeout=0.25)
        stopped_before_release = not reader_thread2.is_alive()
        release2.set()
        writer_thread2.join(timeout=2.0)
        reader_thread2.join(timeout=2.0)
        checks.add(
            close_elapsed < 0.1,
            "ipc.store_close_prompt_without_metadata_lock_contention",
            f"elapsed_ms={close_elapsed*1000:.2f}",
        )
        checks.add(
            stopped_before_release
            and reader_box.get("state") == "storage_error"
            and reader_box.get("code") == "STORAGE_UNAVAILABLE",
            "ipc.store_close_wakes_queued_reader",
            f"finished_before_release={stopped_before_release} box={reader_box!r}",
        )
        checks.add(
            not writer_thread2.is_alive(),
            "ipc.store_writer_thread_exited",
        )
        with ctx_store["counter_lock"]:
            warm_exec_count = int(ctx_store["counter"]["values"].get(0, 0))
        checks.add(
            warm_exec_count == 1,
            "ipc.store_failed_reader_did_not_execute",
            f"warm_exec={warm_exec_count}",
        )
        recovered2 = runtime2.query_receipt("store-warm", TOOL_ID, auth2)
        checks.add(
            (recovered2.state, recovered2.code) == ("terminal", "OK"),
            "ipc.store_recovered_after_close",
            f"state={recovered2.state} code={recovered2.code}",
        )
        gate2 = (
            host2.domain_io_gate_stats()
            if hasattr(host2, "domain_io_gate_stats")
            else {"available": False}
        )
        store_result = {
            "close_elapsed_ms": _round(close_elapsed * 1000.0, 4),
            "close_probe_scope": (
                "waits for no gate holder/active SQLite read/writer; does "
                "not hold _domain_read_lock in this probe, so close() may "
                "still wait for a concurrent slot build/probe holding that "
                "lock (see store.close docstring)"
            ),
            "reader_finished_before_writer_release": stopped_before_release,
            "reader_result": reader_box,
            "writer_result": writer_box,
            "recovered_after_close": {
                "state": recovered2.state,
                "code": recovered2.code,
            },
            "gate_after": gate2,
        }
    except BaseException as exc:
        errors.append(f"ipc store {type(exc).__name__}")
        checks.add(False, "ipc.store_exception", type(exc).__name__)
    finally:
        if ctx_store is not None:
            try:
                release2.set()
            except Exception:
                pass
            try:
                ctx_store["host"].__dict__.pop("_finish_terminal_impl", None)
            except Exception:
                pass
        _close_governed(ctx_store, errors)
        _wait_worker_threads()
        try:
            shutil.rmtree(dir_store)
        except Exception as exc:
            if dir_store.exists():
                errors.append(f"ipc store cleanup {type(exc).__name__}")

    # ---- Substep 3: Manager shutdown cancels blocked query wait ----
    dir_mgr = root / "ipc_manager"
    ctx_mgr = None
    mgr_result: dict[str, Any] = {}
    try:
        ctx_mgr = _make_governed(tr, dir_mgr, "mgclose")
        host3 = ctx_mgr["host"]
        cold3 = ctx_mgr["cold"]
        runtime3 = ctx_mgr["runtime"]
        auth3 = ctx_mgr["auth"]
        mgr3 = tr.AsyncTaskManager(
            runtime3,
            max_concurrency=1,
            max_queue_size=4,
            shutdown_timeout_s=2.0,
            max_terminal_history=32,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
            max_retired_grants=2048,
            max_tracked_tasks=128,
            history_store=cold3,
            history_keep_terminal=32,
        )
        ctx_mgr["manager"] = mgr3
        submitted = mgr3.submit_task(
            tr.ToolRequest("mgr-warm", TOOL_ID, {"value": 0}), auth3
        )
        checks.add(submitted.accepted, "ipc.manager_warm_submit", submitted.code)
        warm_status3 = mgr3.wait_task("mgr-warm", TOOL_ID, auth3, timeout_s=3.0)
        checks.add(
            (warm_status3.state, warm_status3.code) == ("terminal", "OK"),
            "ipc.manager_warm_terminal",
            f"state={warm_status3.state} code={warm_status3.code}",
        )
        original_finish3 = getattr(host3, "_finish_terminal_impl", None)
        entered3 = threading.Event()
        release3 = threading.Event()
        if callable(original_finish3):
            fired3 = {"done": False}

            def slow_finish3(*a: Any, **kw: Any) -> Any:
                if not fired3["done"]:
                    fired3["done"] = True
                    conn = None
                    try:
                        conn = sqlite3.connect(host3.path, timeout=5.0)
                        conn.execute("BEGIN EXCLUSIVE")
                        entered3.set()
                        release3.wait(3.0)
                    finally:
                        if conn is not None:
                            try:
                                conn.rollback()
                            except Exception:
                                pass
                            try:
                                conn.close()
                            except Exception:
                                pass
                return original_finish3(*a, **kw)

            host3._finish_terminal_impl = slow_finish3  # type: ignore[method-assign]
        checks.add(callable(original_finish3), "ipc.manager_slow_commit_hook_available")
        writer_box3: dict[str, Any] = {}

        def writer3() -> None:
            try:
                receipt = runtime3.invoke(
                    tr.ToolRequest("mgr-slow-writer", TOOL_ID, {"value": 1}),
                    auth3,
                )
                writer_box3["status"] = receipt.status
                writer_box3["code"] = receipt.code
            except BaseException as exc:
                writer_box3["error_type"] = type(exc).__name__

        writer_thread3 = threading.Thread(target=writer3, daemon=True)
        writer_thread3.start()
        entered3_ok = entered3.wait(2.0)
        checks.add(entered3_ok, "ipc.manager_slow_commit_entered")
        reader_box3: dict[str, Any] = {}

        def reader3() -> None:
            started = time.perf_counter()
            try:
                status = mgr3.query_task("mgr-warm", TOOL_ID, auth3)
                reader_box3["state"] = status.state
                reader_box3["code"] = status.code
            except BaseException as exc:
                reader_box3["error_type"] = type(exc).__name__
            reader_box3["elapsed_s"] = time.perf_counter() - started

        reader_thread3 = threading.Thread(target=reader3, daemon=True)
        if entered3_ok:
            reader_thread3.start()
            time.sleep(0.04)
        shutdown_started = time.perf_counter()
        shutdown_receipt = mgr3.shutdown(timeout_s=0.35)
        shutdown_elapsed = time.perf_counter() - shutdown_started
        reader_thread3.join(timeout=0.25)
        woke_during_shutdown = not reader_thread3.is_alive()
        if not woke_during_shutdown:
            release3.set()
            reader_thread3.join(timeout=2.0)
        else:
            release3.set()
            reader_thread3.join(timeout=2.0)
        writer_thread3.join(timeout=2.0)
        shutdown_status = getattr(shutdown_receipt, "status", None)
        shutdown_code = getattr(shutdown_receipt, "code", None)
        checks.add(
            shutdown_status == "ok"
            and shutdown_code == "SHUTDOWN_COMPLETE"
            and shutdown_elapsed <= 0.6,
            "ipc.manager_shutdown_clean",
            f"status={shutdown_status} code={shutdown_code} elapsed_ms={shutdown_elapsed*1000:.2f}",
        )
        checks.add(
            woke_during_shutdown
            and reader_box3.get("state") == "storage_error"
            and reader_box3.get("code") == "STORAGE_UNAVAILABLE",
            "ipc.manager_shutdown_wakes_blocked_query",
            f"woke={woke_during_shutdown} box={reader_box3!r}",
        )
        checks.add(
            not writer_thread3.is_alive(),
            "ipc.manager_writer_thread_exited",
        )
        with ctx_mgr["counter_lock"]:
            mgr_exec = dict(ctx_mgr["counter"]["values"])
        checks.add(
            mgr_exec.get(0) == 1 and mgr_exec.get(1) == 1,
            "ipc.manager_handlers_once",
            f"values={mgr_exec!r}",
        )
        mgr_result = {
            "shutdown": {
                "status": shutdown_status,
                "code": shutdown_code,
                "elapsed_ms": _round(shutdown_elapsed * 1000.0, 4),
            },
            "blocked_query_woke_during_shutdown": woke_during_shutdown,
            "reader_result": reader_box3,
            "writer_result": writer_box3,
            "handler_values": mgr_exec,
        }
    except BaseException as exc:
        errors.append(f"ipc manager {type(exc).__name__}")
        checks.add(False, "ipc.manager_exception", type(exc).__name__)
    finally:
        if ctx_mgr is not None:
            try:
                release3.set()
            except Exception:
                pass
            try:
                ctx_mgr["host"].__dict__.pop("_finish_terminal_impl", None)
            except Exception:
                pass
        _close_governed(ctx_mgr, errors)
        _wait_worker_threads()
        try:
            shutil.rmtree(dir_mgr)
        except Exception as exc:
            if dir_mgr.exists():
                errors.append(f"ipc manager cleanup {type(exc).__name__}")

    # ---- Substep 4: in-flight revoke/cancel and fresh-service recovery ----
    dir_rec = root / "ipc_recovery"
    ctx_rec = None
    ctx_new = None
    svc_rec = None
    client_rec = None
    svc_new = None
    client_new = None
    rec_result: dict[str, Any] = {}
    try:
        entered_hold = threading.Event()
        rec_lock = threading.Lock()
        rec_counts: dict[int, int] = {}

        def rec_handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            with rec_lock:
                rec_counts[value] = rec_counts.get(value, 0) + 1
            if value in (-1, -2):
                entered_hold.set()
                context.cancellation.wait(2.0)
            return {"value": value}

        ctx_rec = _make_governed(
            tr, dir_rec, "ipcrec", handler=rec_handler
        )
        host_rec = ctx_rec["host"]
        cold_rec = ctx_rec["cold"]
        runtime_rec = ctx_rec["runtime"]
        auth_rec = ctx_rec["auth"]
        mgr_rec = tr.AsyncTaskManager(
            runtime_rec,
            max_concurrency=1,
            max_queue_size=4,
            shutdown_timeout_s=2.0,
            max_terminal_history=64,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
            max_retired_grants=2048,
            max_tracked_tasks=256,
            history_store=cold_rec,
            history_keep_terminal=32,
        )
        ctx_rec["manager"] = mgr_rec
        # Managed grant revocation while a handler is running.
        grant = mgr_rec.issue_task_authorization(
            auth_rec, name="diag-managed-grant"
        )
        managed_request_id = "diag-managed-revoke-1"
        managed_submit = mgr_rec.submit_task(
            tr.ToolRequest(managed_request_id, TOOL_ID, {"value": -1}),
            grant,
        )
        checks.add(
            managed_submit.accepted,
            "ipc.revoke_submit_accepted",
            managed_submit.code,
        )
        entered_hold.wait(2.0)
        revoked = mgr_rec.revoke_task_authorization(grant)
        checks.add(
            (revoked.code, revoked.canceled_running) == ("REVOKED", 1),
            "ipc.revoke_inflight_revoked",
            f"code={revoked.code} canceled_running={revoked.canceled_running}",
        )
        idle_rec = _wait_manager_idle(mgr_rec, 2.0)
        checks.add(idle_rec, "ipc.revoke_manager_idle")
        denied = mgr_rec.query_task(managed_request_id, TOOL_ID, grant)
        checks.add(
            (denied.state, denied.code) == ("denied", "PERMISSION_DENIED"),
            "ipc.revoke_old_grant_denied",
            f"state={denied.state} code={denied.code}",
        )
        raw_query = mgr_rec.query_task(managed_request_id, TOOL_ID, auth_rec)
        checks.add(
            raw_query.state in ("not_found", "denied"),
            "ipc.revoke_managed_hidden_from_raw",
            f"state={raw_query.state} code={raw_query.code}",
        )
        conn = sqlite3.connect(host_rec.path)
        try:
            row = conn.execute(
                "SELECT phase, outcome_code, ownership FROM tool_requests "
                "WHERE request_id = ?",
                (managed_request_id,),
            ).fetchone()
        finally:
            conn.close()
        checks.add(
            row == ("terminal", "CANCELLED", "managed"),
            "ipc.revoke_persisted_cancelled_once",
            f"row={row!r}",
        )
        with rec_lock:
            exec_after_revoke = dict(rec_counts)
        checks.add(
            exec_after_revoke.get(-1) == 1,
            "ipc.revoke_handler_executed_once",
            f"counts={exec_after_revoke!r}",
        )
        replacement = mgr_rec.issue_task_authorization(
            auth_rec, name="diag-managed-grant-2"
        )
        replay = mgr_rec.submit_task(
            tr.ToolRequest(managed_request_id, TOOL_ID, {"value": -1}),
            replacement,
        )
        checks.add(
            replay.accepted is False,
            "ipc.revoke_replay_not_accepted",
            f"state={replay.state} code={replay.code}",
        )
        with rec_lock:
            exec_after_replay = dict(rec_counts)
        checks.add(
            exec_after_replay.get(-1) == 1,
            "ipc.revoke_no_replay_execution",
            f"counts={exec_after_replay!r}",
        )

        # Core IPC queued cancel + running cooperative cancel.
        sock_rec = str(root / "rec-r.sock")
        svc_rec = tr.LocalCoreService(
            sock_rec,
            runtime_rec,
            mgr_rec,
            tr.CoreHostBinding("diag-rec", auth_rec),
            max_frame_bytes=65536,
            max_connections=8,
            frame_timeout_s=2.0,
            io_timeout_s=1.0,
        )
        svc_rec.start()
        client_rec = tr.SyntheticCore(sock_rec, request_timeout_s=1.5)
        op = "diag-cancel-op"
        entered_hold.clear()
        hold_submit = client_rec.submit_task(op, "hold", TOOL_ID, {"value": -2})
        checks.add(
            isinstance(hold_submit, dict)
            and hold_submit.get("ok") is True
            and (hold_submit.get("result") or {}).get("accepted") is True,
            "ipc.cancel_hold_submitted",
        )
        entered_hold.wait(2.0)
        queued_submit = client_rec.submit_task(op, "queued", TOOL_ID, {"value": 99})
        queued_view = (
            (queued_submit or {}).get("result")
            if isinstance(queued_submit, dict)
            else None
        )
        checks.add(
            isinstance(queued_view, dict)
            and queued_view.get("accepted") is True
            and queued_view.get("state") == "queued",
            "ipc.cancel_queued_task_accepted",
            f"view={_safe_core_view(queued_view)!r}",
        )
        queued_cancel = client_rec.cancel_task(op, "queued")
        queued_cancel_view = (
            (queued_cancel or {}).get("result")
            if isinstance(queued_cancel, dict)
            else None
        )
        checks.add(
            isinstance(queued_cancel_view, dict)
            and queued_cancel_view.get("state") == "terminal"
            and queued_cancel_view.get("code") == "CANCELLED",
            "ipc.cancel_queued_cancelled",
            f"view={_safe_core_view(queued_cancel_view)!r}",
        )
        hold_cancel = client_rec.cancel_task(op, "hold")
        hold_cancel_view = (
            (hold_cancel or {}).get("result")
            if isinstance(hold_cancel, dict)
            else None
        )
        checks.add(
            isinstance(hold_cancel_view, dict)
            and hold_cancel_view.get("state") in ("running", "terminal"),
            "ipc.cancel_running_cancel_requested",
            f"view={_safe_core_view(hold_cancel_view)!r}",
        )
        hold_terminal = _wait_core_terminal(client_rec, op, "hold")
        hold_view = (
            (hold_terminal or {}).get("result")
            if isinstance(hold_terminal, dict)
            else None
        )
        checks.add(
            isinstance(hold_view, dict)
            and (hold_view.get("state"), hold_view.get("code"))
            == ("terminal", "CANCELLED"),
            "ipc.cancel_running_terminal_cancelled",
            f"view={_safe_core_view(hold_view)!r}",
        )
        queued_terminal = client_rec.query_task(op, "queued")
        queued_final = (
            (queued_terminal or {}).get("result")
            if isinstance(queued_terminal, dict)
            else None
        )
        checks.add(
            isinstance(queued_final, dict)
            and (queued_final.get("state"), queued_final.get("code"))
            == ("terminal", "CANCELLED"),
            "ipc.cancel_queued_terminal_cancelled",
            f"view={_safe_core_view(queued_final)!r}",
        )
        _wait_manager_idle(mgr_rec, 2.0)
        with rec_lock:
            counts_after_cancel = dict(rec_counts)
        checks.add(
            counts_after_cancel.get(-2) == 1
            and counts_after_cancel.get(99, 0) == 0,
            "ipc.cancel_queued_zero_execution",
            f"counts={counts_after_cancel!r}",
        )
        # Stop old service/manager, then restart against the same files.
        old_stop = svc_rec.stop(timeout_s=0.8)
        checks.add(
            getattr(old_stop, "status", None) == "ok",
            "ipc.recovery_old_service_closed",
            f"code={getattr(old_stop, 'code', None)}",
        )
        svc_rec = None
        try:
            client_rec.close()
        except Exception:
            pass
        client_rec = None
        old_shutdown = mgr_rec.shutdown(timeout_s=1.0)
        checks.add(
            getattr(old_shutdown, "status", None) == "ok",
            "ipc.recovery_old_manager_shutdown",
            f"code={getattr(old_shutdown, 'code', None)}",
        )
        ctx_rec["manager"] = None
        host_rec.close()
        cold_rec.close()
        ctx_rec = None

        # New runtime/manager/Core on the same host/cold database files.
        new_counts: dict[int, int] = {}

        def new_handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            new_counts[value] = new_counts.get(value, 0) + 1
            return {"value": value}

        ctx_new = _make_governed(
            tr, dir_rec, "ipcnew", handler=new_handler
        )
        host_new = ctx_new["host"]
        cold_new = ctx_new["cold"]
        runtime_new = ctx_new["runtime"]
        auth_new = ctx_new["auth"]
        mgr_new = tr.AsyncTaskManager(
            runtime_new,
            max_concurrency=1,
            max_queue_size=4,
            shutdown_timeout_s=2.0,
            max_terminal_history=64,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
            max_retired_grants=2048,
            max_tracked_tasks=256,
            history_store=cold_new,
            history_keep_terminal=32,
        )
        ctx_new["manager"] = mgr_new
        sock_new = str(root / "rec-n.sock")
        svc_new = tr.LocalCoreService(
            sock_new,
            runtime_new,
            mgr_new,
            tr.CoreHostBinding("diag-rec", auth_new),
            max_frame_bytes=65536,
            max_connections=8,
            frame_timeout_s=2.0,
            io_timeout_s=1.0,
        )
        svc_new.start()
        client_new = tr.SyntheticCore(sock_new, request_timeout_s=1.5)
        old_hold_query = client_new.query_task(op, "hold")
        old_hold_view = (
            (old_hold_query or {}).get("result")
            if isinstance(old_hold_query, dict)
            else None
        )
        checks.add(
            isinstance(old_hold_view, dict)
            and old_hold_view.get("state") == "terminal"
            and old_hold_view.get("code") == "CANCELLED"
            and old_hold_view.get("evidence") == "persistent"
            and old_hold_view.get("receipt") is None,
            "ipc.recovery_persisted_cancel_query",
            f"view={_safe_core_view(old_hold_view)!r}",
        )
        managed_query_new = runtime_new.query_receipt(
            managed_request_id, TOOL_ID, auth_new
        )
        checks.add(
            managed_query_new.state in ("not_found", "denied"),
            "ipc.recovery_managed_stays_hidden",
            f"state={managed_query_new.state} code={managed_query_new.code}",
        )
        new_submit = client_new.submit_task(
            op, "fresh", TOOL_ID, {"value": 5}
        )
        checks.add(
            isinstance(new_submit, dict)
            and new_submit.get("ok") is True
            and (new_submit.get("result") or {}).get("accepted") is True,
            "ipc.recovery_new_task_accepted",
        )
        fresh_terminal = _wait_core_terminal(client_new, op, "fresh", 3.0)
        fresh_view = (
            (fresh_terminal or {}).get("result")
            if isinstance(fresh_terminal, dict)
            else None
        )
        checks.add(
            isinstance(fresh_view, dict)
            and (fresh_view.get("state"), fresh_view.get("status"), fresh_view.get("code"))
            == ("terminal", "ok", "OK"),
            "ipc.recovery_new_task_ok",
            f"view={_safe_core_view(fresh_view)!r}",
        )
        checks.add(
            new_counts == {5: 1},
            "ipc.recovery_no_old_replay_execution",
            f"counts={new_counts!r}",
        )
        # Permission check remains enforced on the recovered runtime.
        denied_receipt = runtime_new.invoke(
            tr.ToolRequest("diag-denied-1", TOOL_ID, {"value": 6}),
            tr.Authorization.of("not.allowed"),
        )
        checks.add(
            (denied_receipt.status, denied_receipt.code)
            == ("denied", "PERMISSION_DENIED"),
            "ipc.recovery_permission_denied",
            f"status={denied_receipt.status} code={denied_receipt.code}",
        )
        rec_result = {
            "managed_revoke": {
                "revoke_code": revoked.code,
                "canceled_running": revoked.canceled_running,
                "persisted_row": list(row) if row is not None else None,
                "old_grant_query": [denied.state, denied.code],
                "raw_query_state": raw_query.state,
                "replay_accepted": replay.accepted,
                "replay_state": replay.state,
                "replay_code": replay.code,
                "handler_counts_after_revoke": exec_after_revoke,
            },
            "core_cancel": {
                "queued_cancel": _safe_core_view(queued_cancel_view),
                "running_cancel": _safe_core_view(hold_cancel_view),
                "running_terminal": _safe_core_view(hold_view),
                "queued_terminal": _safe_core_view(queued_final),
                "handler_counts": counts_after_cancel,
            },
            "recovery": {
                "old_stop_status": getattr(old_stop, "status", None),
                "old_shutdown_status": getattr(old_shutdown, "status", None),
                "persisted_cancel_view": _safe_core_view(old_hold_view),
                "managed_new_query_state": managed_query_new.state,
                "fresh_view": _safe_core_view(fresh_view),
                "new_handler_counts": new_counts,
                "permission_denied": [denied_receipt.status, denied_receipt.code],
            },
        }
    except BaseException as exc:
        errors.append(f"ipc recovery {type(exc).__name__}")
        checks.add(False, "ipc.recovery_exception", type(exc).__name__)
    finally:
        for obj, attr in ((client_rec, "close"), (client_new, "close")):
            if obj is not None:
                try:
                    getattr(obj, attr)()
                except Exception:
                    pass
        for svc_obj in (svc_rec, svc_new):
            if svc_obj is not None:
                try:
                    svc_obj.stop(timeout_s=1.0)
                except Exception:
                    pass
        _close_governed(ctx_rec, errors)
        _close_governed(ctx_new, errors)
        _wait_worker_threads()
        try:
            shutil.rmtree(dir_rec)
        except Exception as exc:
            if dir_rec.exists():
                errors.append(f"ipc recovery cleanup {type(exc).__name__}")

    result = {
        "core_stop_under_blocked_query": {
            "status": "passed" if not any(
                f["name"].startswith("ipc.core_") for f in checks.failed
            ) else "failed",
            "data": core_result,
        },
        "store_close_wakes_waiters": {
            "status": "passed" if not any(
                f["name"].startswith("ipc.store_") for f in checks.failed
            ) else "failed",
            "data": store_result,
        },
        "manager_shutdown_cancels_blocked_query": {
            "status": "passed" if not any(
                f["name"].startswith("ipc.manager_") for f in checks.failed
            ) else "failed",
            "data": mgr_result,
        },
        "revoke_cancel_recovery": {
            "status": "passed" if not any(
                f["name"].startswith("ipc.recovery_") or f["name"].startswith("ipc.revoke_") or f["name"].startswith("ipc.cancel_")
                for f in checks.failed
            ) else "failed",
            "data": rec_result,
        },
    }
    summary = checks.summary()
    summary.update(result)
    summary["errors"] = errors
    summary["temp_dir_removed"] = not any(
        p.exists() for p in (dir_core, dir_store, dir_mgr, dir_rec)
    )
    return summary


def _collector_diagnostic(
    tr: Any,
    sqlite_db: str,
    seq: int,
    lock_release: dict[str, Any],
    recovery_result: Any,
    recovery_elapsed_s: float,
    since_lock_close_s: float | None,
    mgr: Any,
    runtime: Any,
) -> dict[str, Any]:
    safe_recovery: dict[str, Any]
    if isinstance(recovery_result, dict):
        safe_recovery = {
            "ok": recovery_result.get("ok"),
            "error_code": recovery_result.get("error_code"),
            "error_message": _sanitize_text(str(recovery_result.get("error_message") or ""))[:160] or None,
            "result": _safe_core_view(recovery_result.get("result")),
        }
    else:
        safe_recovery = {"present": False}
    diag: dict[str, Any] = {
        "cycle_seq": seq,
        "profile": "collector-only",
        "domain_validation_enabled": False,
        "cold_history_enabled": False,
        "lock_release": dict(lock_release),
        "since_lock_close_s": _round(since_lock_close_s, 6) if since_lock_close_s is not None else None,
        "recovery_elapsed_s": _round(recovery_elapsed_s, 6),
        "recovery_submit": safe_recovery,
        "host_probe": _sqlite_probe(sqlite_db),
    }
    if hasattr(runtime, "domain_failure_diagnostic"):
        try:
            diag["runtime_domain_failure"] = runtime.domain_failure_diagnostic()
        except Exception as exc:
            diag["runtime_domain_failure_error_type"] = type(exc).__name__
    else:
        diag["runtime_domain_failure"] = None
    if hasattr(mgr, "last_query_diagnostic"):
        try:
            diag["manager_last_query_diagnostic"] = mgr.last_query_diagnostic()
        except Exception as exc:
            diag["manager_last_query_diagnostic_error_type"] = type(exc).__name__
    else:
        diag["manager_last_query_diagnostic"] = None
    try:
        stats = mgr.stats().to_dict()
        diag["manager_stats"] = {
            key: stats.get(key)
            for key in (
                "queued_tasks",
                "running_tasks",
                "active_dispatches",
                "cleaning_tasks",
                "tracked_tasks",
            )
            if key in stats
        }
    except Exception as exc:
        diag["manager_stats_error_type"] = type(exc).__name__
    if hasattr(runtime, "retention_stats"):
        try:
            rs = runtime.retention_stats()
            diag["runtime_stats"] = {
                key: rs.get(key)
                for key in (
                    "cached_requests",
                    "reliable_history_enabled",
                    "reliable_claims_total",
                    "reliable_finish_failures_total",
                )
                if key in rs
            }
        except Exception as exc:
            diag["runtime_stats_error_type"] = type(exc).__name__
    return diag


def _phase_collector_stress(
    tr: Any, root: Path, args: argparse.Namespace
) -> dict[str, Any]:
    checks = _PhaseChecks()
    errors: list[str] = []
    rounds = max(0, int(args.collector_rounds))
    workers = max(1, min(4, int(args.collector_workers)))
    directory = root / "collector"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    result: dict[str, Any] = {}
    failures: list[dict[str, Any]] = []
    lat_failed_submit: list[float] = []
    lat_recovery_submit: list[float] = []
    lat_terminal: list[float] = []
    rounds_completed = 0
    expected_faults = 0
    unexpected_submit_ok = 0
    execution_counts: dict[int, int] = {}
    count_lock = threading.Lock()
    diagnostics_lock = threading.Lock()
    failures_total = 0
    lock_release_samples: list[dict[str, Any]] = []
    temp_errors: list[str] = []
    if rounds <= 0:
        summary = checks.summary()
        summary.update(
            {
                "rounds_requested": 0,
                "rounds_completed": 0,
                "recovery_submit_failures": 0,
                "reproduced": False,
                "note": "collector stress skipped (--collector-rounds 0)",
            }
        )
        summary["errors"] = errors
        summary["temp_dir_removed"] = not directory.exists() and not temp_errors
        try:
            shutil.rmtree(directory)
        except Exception:
            pass
        return summary

    def worker(worker_index: int) -> None:
        nonlocal rounds_completed, expected_faults, unexpected_submit_ok, failures_total
        wdir = directory / f"w{worker_index}"
        wdir.mkdir(mode=0o700, parents=True, exist_ok=True)
        sqlite_db = str(wdir / "host.sqlite3")
        sock = str(root / f"col-{worker_index}.sock")
        host1 = None
        runtime_baseline = None
        host2 = None
        runtime = None
        mgr = None
        svc = None
        client = None
        local_exec: dict[int, int] = {}
        try:
            host1 = tr.SqliteStore(sqlite_db, busy_timeout_s=0.05)
            runtime_baseline = tr.ToolRuntime(
                cleanup_grace_s=0.2, store=host1
            )
            reg1 = runtime_baseline.register_plugin(
                tr.PluginSpec(
                    f"collector-base-{worker_index}",
                    (
                        tr.ToolSpec(
                            TOOL_ID,
                            "Synthetic collector diagnostic tool.",
                            {"value": tr.ParamSpec("integer")},
                            frozenset({PERMISSION}),
                            lambda arguments, context: {
                                "value": int(arguments["value"])
                            },
                        ),
                    ),
                )
            )
            if reg1.code != "PLUGIN_REGISTERED":
                raise _DiagnosticsFailure("collector baseline plugin failed")
            runtime_baseline.start_plugin(f"collector-base-{worker_index}")
            auth = tr.Authorization.of(PERMISSION)
            scope = "diag-collector"
            operation = "diag-collector-op"
            baseline_rid = tr.derive_core_request_id(
                scope, operation, "setup"
            )
            baseline = runtime_baseline.invoke(
                tr.ToolRequest(
                    baseline_rid, TOOL_ID, {"value": 0}
                ),
                auth,
            )
            if (baseline.status, baseline.code) != ("ok", "OK"):
                raise _DiagnosticsFailure("collector baseline invoke failed")
            runtime_baseline.close() if hasattr(runtime_baseline, "close") else None
            host1.close()
            host1 = None
            runtime_baseline = None
            runtime_baseline = None

            host2 = tr.SqliteStore(sqlite_db, busy_timeout_s=0.05)
            runtime = tr.ToolRuntime(
                cleanup_grace_s=0.2, store=host2
            )
            reg2 = runtime.register_plugin(
                tr.PluginSpec(
                    f"collector-{worker_index}",
                    (
                        tr.ToolSpec(
                            TOOL_ID,
                            "Synthetic collector diagnostic tool.",
                            {"value": tr.ParamSpec("integer")},
                            frozenset({PERMISSION}),
                            lambda arguments, context: {
                                "value": int(arguments["value"])
                            },
                        ),
                    ),
                )
            )
            if reg2.code != "PLUGIN_REGISTERED":
                raise _DiagnosticsFailure("collector plugin failed")
            runtime.start_plugin(f"collector-{worker_index}")
            mgr = tr.AsyncTaskManager(
                runtime,
                max_concurrency=1,
                max_queue_size=2,
                shutdown_timeout_s=2.0,
                max_terminal_history=32,
            )
            svc = tr.LocalCoreService(
                sock,
                runtime,
                mgr,
                tr.CoreHostBinding(scope, auth),
                max_frame_bytes=65536,
                max_connections=8,
                frame_timeout_s=2.0,
                io_timeout_s=1.0,
            )
            svc.start()
            client = tr.SyntheticCore(sock, request_timeout_s=1.5)

            for seq in range(rounds):
                call = f"rd-{seq}"
                value = 10000 + worker_index * 100000 + seq
                lock_release = {
                    "rollback_ok": None,
                    "close_ok": None,
                    "rollback_ms": None,
                    "close_ms": None,
                    "rollback_error_type": None,
                    "close_error_type": None,
                }
                lock_closed_mono: float | None = None
                conn = sqlite3.connect(sqlite_db, timeout=0.05)
                try:
                    conn.execute("BEGIN EXCLUSIVE")
                    started_fail = time.perf_counter()
                    failed_submit = client.submit_task(
                        operation, call, TOOL_ID, {"value": value}
                    )
                    elapsed_fail = (time.perf_counter() - started_fail) * 1000.0
                    with diagnostics_lock:
                        lat_failed_submit.append(elapsed_fail)
                    fs_view = (
                        (failed_submit or {}).get("result")
                        if isinstance(failed_submit, dict)
                        else None
                    )
                    fail_ok = (
                        isinstance(failed_submit, dict)
                        and failed_submit.get("ok") is True
                        and isinstance(fs_view, dict)
                        and (
                            fs_view.get("accepted"),
                            fs_view.get("state"),
                            fs_view.get("code"),
                            fs_view.get("evidence"),
                            fs_view.get("receipt"),
                            fs_view.get("tool_id"),
                        )
                        == (
                            False,
                            "storage_error",
                            "STORAGE_UNAVAILABLE",
                            "none",
                            None,
                            None,
                        )
                    )
                    if not fail_ok:
                        with diagnostics_lock:
                            errors.append("collector_fault_submit_unexpected")
                            if len(failures) < 8:
                                failures.append(
                                    {
                                        "cycle_seq": seq,
                                        "stage": "fault_submit",
                                        "response": _safe_core_view(fs_view),
                                    }
                                )
                    failed_query = client.query_task(operation, "setup")
                    fq_view = (
                        (failed_query or {}).get("result")
                        if isinstance(failed_query, dict)
                        else None
                    )
                    fq_ok = (
                        isinstance(failed_query, dict)
                        and failed_query.get("ok") is True
                        and isinstance(fq_view, dict)
                        and (
                            fq_view.get("state"),
                            fq_view.get("code"),
                            fq_view.get("evidence"),
                            fq_view.get("receipt"),
                            fq_view.get("tool_id"),
                        )
                        == (
                            "storage_error",
                            "STORAGE_UNAVAILABLE",
                            "none",
                            None,
                            None,
                        )
                    )
                    if not fq_ok:
                        with diagnostics_lock:
                            errors.append("collector_fault_query_unexpected")
                            if len(failures) < 8:
                                failures.append(
                                    {
                                        "cycle_seq": seq,
                                        "stage": "fault_query",
                                        "response": _safe_core_view(fq_view),
                                    }
                                )
                    expected_faults += 2
                finally:
                    try:
                        rb_start = time.perf_counter()
                        conn.rollback()
                        lock_release["rollback_ok"] = True
                        lock_release["rollback_ms"] = _round(
                            (time.perf_counter() - rb_start) * 1000.0, 4
                        )
                    except Exception as exc:
                        lock_release["rollback_ok"] = False
                        lock_release["rollback_error_type"] = type(exc).__name__
                    try:
                        cl_start = time.perf_counter()
                        conn.close()
                        lock_release["close_ok"] = True
                        lock_release["close_ms"] = _round(
                            (time.perf_counter() - cl_start) * 1000.0, 4
                        )
                    except Exception as exc:
                        lock_release["close_ok"] = False
                        lock_release["close_error_type"] = type(exc).__name__
                    lock_closed_mono = time.perf_counter()
                if not (lock_release["rollback_ok"] and lock_release["close_ok"]):
                    with diagnostics_lock:
                        errors.append("collector_lock_release_failed")
                        failures.append(
                            {
                                "cycle_seq": seq,
                                "stage": "lock_release",
                                "lock_release": dict(lock_release),
                            }
                        )
                recovery_started = time.perf_counter()
                recovered = client.submit_task(
                    operation, call, TOOL_ID, {"value": value}
                )
                recovery_elapsed = time.perf_counter() - recovery_started
                rec_view = (
                    (recovered or {}).get("result")
                    if isinstance(recovered, dict)
                    else None
                )
                recovery_ok = (
                    isinstance(recovered, dict)
                    and recovered.get("ok") is True
                    and isinstance(rec_view, dict)
                    and rec_view.get("accepted") is True
                )
                since_lock_close = (
                    recovery_started - lock_closed_mono
                    if lock_closed_mono is not None
                    else None
                )
                with diagnostics_lock:
                    lat_recovery_submit.append(recovery_elapsed * 1000.0)
                    if len(lock_release_samples) < 32:
                        lock_release_samples.append(dict(lock_release))
                if not recovery_ok:
                    failures_total += 1
                    diag = _collector_diagnostic(
                        tr,
                        sqlite_db,
                        seq,
                        lock_release,
                        recovered,
                        recovery_elapsed,
                        since_lock_close,
                        mgr,
                        runtime,
                    )
                    with diagnostics_lock:
                        if len(failures) < 8:
                            failures.append(diag)
                    # Continue cleanup of this round, but never retry submit.
                    # Wait for any accepted worker? not accepted.
                    continue
                terminal_started = time.perf_counter()
                settled = _wait_core_terminal(
                    client, operation, call, timeout_s=5.0
                )
                terminal_elapsed = time.perf_counter() - terminal_started
                view = (
                    (settled or {}).get("result")
                    if isinstance(settled, dict)
                    else None
                )
                receipt = (
                    view.get("receipt") if isinstance(view, dict) else None
                )
                result_value = (
                    receipt.get("result")
                    if isinstance(receipt, dict)
                    else None
                )
                terminal_ok = (
                    isinstance(view, dict)
                    and (
                        view.get("state"),
                        view.get("status"),
                        view.get("code"),
                        result_value,
                    )
                    == ("terminal", "ok", "OK", {"value": value})
                )
                with diagnostics_lock:
                    lat_terminal.append(terminal_elapsed * 1000.0)
                if terminal_ok:
                    local_exec[value] = local_exec.get(value, 1)
                    rounds_completed += 1
                else:
                    failures_total += 1
                    diag = _collector_diagnostic(
                        tr,
                        sqlite_db,
                        seq,
                        lock_release,
                        settled if isinstance(settled, dict) else recovered,
                        recovery_elapsed,
                        since_lock_close,
                        mgr,
                        runtime,
                    )
                    with diagnostics_lock:
                        if len(failures) < 8:
                            failures.append(diag)
                # Persistent unmanaged baseline summary after recovery.
                baseline_check = client.query_task(operation, "setup")
                baseline_view = (
                    (baseline_check or {}).get("result")
                    if isinstance(baseline_check, dict)
                    else None
                )
                if not (
                    isinstance(baseline_check, dict)
                    and baseline_check.get("ok") is True
                    and isinstance(baseline_view, dict)
                    and (
                        baseline_view.get("state"),
                        baseline_view.get("status"),
                        baseline_view.get("code"),
                        baseline_view.get("evidence"),
                        baseline_view.get("receipt"),
                        baseline_view.get("result_available"),
                    )
                    == (
                        "terminal",
                        "ok",
                        "OK",
                        "persistent",
                        None,
                        False,
                    )
                ):
                    with diagnostics_lock:
                        errors.append("collector_baseline_summary_unexpected")
                if not _wait_manager_idle(mgr, 2.0):
                    with diagnostics_lock:
                        errors.append("collector_manager_idle_timeout")
                interval_s = max(0.0, float(args.collector_interval_ms) / 1000.0)
                if interval_s > 0:
                    time.sleep(interval_s)
        except BaseException as exc:
            with diagnostics_lock:
                errors.append(f"collector worker {type(exc).__name__}")
        finally:
            for obj, method in (
                (client, "close"),
                (svc, "stop"),
            ):
                if obj is not None:
                    try:
                        if method == "stop":
                            obj.stop(timeout_s=1.0)
                        else:
                            obj.close()
                    except Exception:
                        pass
            if mgr is not None:
                try:
                    mgr.shutdown(timeout_s=1.5)
                except Exception:
                    pass
            for store in (host1, host2):
                if store is not None:
                    try:
                        store.close()
                    except Exception:
                        pass

    threads = [
        threading.Thread(
            target=worker, args=(i,), name=f"diag-collector-{i}", daemon=True
        )
        for i in range(workers)
    ]
    started = time.perf_counter()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120.0)
        if thread.is_alive():
            errors.append("collector_worker_lingering")
    elapsed = time.perf_counter() - started
    _wait_worker_threads()
    try:
        shutil.rmtree(directory)
    except Exception as exc:
        if directory.exists():
            temp_errors.append(f"collector cleanup {type(exc).__name__}")
    checks.add(not errors, "collector.expected_paths", f"errors={errors[:6]!r}")
    checks.add(failures_total == 0, "collector.recovery_submit_no_failures", f"failures={failures_total}")
    checks.add(not failures, "collector.no_failure_diagnostics", f"failures_recorded={len(failures)}")
    checks.add(
        rounds_completed == workers * rounds,
        "collector.rounds_completed",
        f"expected={workers * rounds} actual={rounds_completed}",
    )
    summary = checks.summary()
    summary.update(
        {
            "profile": "collector-only (no cold history, no domain validation)",
            "rounds_requested": workers * rounds,
            "rounds_completed": rounds_completed,
            "workers": workers,
            "elapsed_s": _round(elapsed, 4),
            "expected_read_faults": expected_faults,
            "recovery_submit_failures_total": failures_total,
            "failure_diagnostics": failures[:8],
            "reproduced": failures_total > 0,
            "latency_ms": {
                "faulty_submit": _percentiles(lat_failed_submit),
                "recovery_submit": _percentiles(lat_recovery_submit),
                "terminal_query": _percentiles(lat_terminal),
            },
            "lock_release_samples": lock_release_samples[:8],
            "note": (
                "Stage-12 collector-only historical recovery-submit "
                "STORAGE_UNAVAILABLE is tracked independently with detailed "
                "sanitized diagnostics; no retry/timeout/load reduction or "
                "guessed fix is applied."
            ),
        }
    )
    summary["errors"] = errors + temp_errors
    summary["temp_dir_removed"] = not directory.exists()
    return summary


def _rss_snapshot(
    metrics: _ProcessMetrics, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    snap = metrics.snapshot()
    current, peak = tracemalloc.get_traced_memory()
    snap.update(
        {
            "tracemalloc_current_bytes": int(current),
            "tracemalloc_peak_bytes": int(peak),
            "python_allocated_blocks": int(sys.getallocatedblocks()),
            "python_gc_objects": int(len(gc.get_objects())),
        }
    )
    if extra:
        snap.update(extra)
    return snap


def _run_rss_child(args: argparse.Namespace) -> int:
    mode = str(args.rss_child)
    directory = Path(args.rss_dir).resolve()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    metrics = _ProcessMetrics()
    tracemalloc.start()
    result: dict[str, Any] = {
        "mode": mode,
        "status": "passed",
        "checks": [],
        "errors": [],
    }
    try:
        tr, _ = _load_runtime(args.code_root)
        baseline = _rss_snapshot(metrics)
        result["baseline_snapshot"] = baseline
        result["live_snapshot"] = baseline
        if mode == "baseline":
            result["note"] = "idle interpreter after runtime import and tracemalloc start"
        elif mode == "runtime_memory":
            runtime = tr.ToolRuntime(cleanup_grace_s=0.1)
            reg = runtime.register_plugin(
                tr.PluginSpec(
                    "rss-mem",
                    (
                        tr.ToolSpec(
                            TOOL_ID,
                            "Synthetic RSS diagnostic tool.",
                            {"value": tr.ParamSpec("integer")},
                            frozenset({PERMISSION}),
                            lambda a, c: {"value": int(a["value"])},
                        ),
                    ),
                )
            )
            if reg.code != "PLUGIN_REGISTERED":
                raise _DiagnosticsFailure("rss plugin register failed")
            runtime.start_plugin("rss-mem")
            auth = tr.Authorization.of(PERMISSION)
            for i in range(200):
                receipt = runtime.invoke(
                    tr.ToolRequest(f"rss-m-{i}", TOOL_ID, {"value": i}), auth
                )
                if receipt.code != "OK":
                    raise _DiagnosticsFailure("rss runtime invoke failed")
            result["live_snapshot"] = _rss_snapshot(
                metrics,
                {
                    "runtime_retention": runtime.retention_stats()
                    if hasattr(runtime, "retention_stats")
                    else None,
                    "workload": {"invokes": 200, "store": None},
                },
            )
            del runtime
            _wait_worker_threads(1.0)
            result["after_release_snapshot"] = _rss_snapshot(metrics)
            result["note"] = "memory-only runtime, no SQLite; after_release without forced gc"
        elif mode == "sqlite_workload":
            db = str(directory / "host.sqlite3")
            host = tr.SqliteStore(
                db,
                page_size=HOST_PAGE_SIZE,
                max_bytes=HOST_MAX_BYTES,
                max_pages=HOST_MAX_PAGES,
                journal_reserve_pages=8,
                insert_headroom_pages=2,
                busy_timeout_s=0.05,
            )
            runtime = tr.ToolRuntime(
                store=host,
                cleanup_grace_s=0.1,
                evict_durable_requests=True,
            )
            reg = runtime.register_plugin(
                tr.PluginSpec(
                    "rss-sql",
                    (
                        tr.ToolSpec(
                            TOOL_ID,
                            "Synthetic RSS diagnostic tool.",
                            {"value": tr.ParamSpec("integer")},
                            frozenset({PERMISSION}),
                            lambda a, c: {"value": int(a["value"])},
                        ),
                    ),
                )
            )
            if reg.code != "PLUGIN_REGISTERED":
                raise _DiagnosticsFailure("rss plugin register failed")
            runtime.start_plugin("rss-sql")
            auth = tr.Authorization.of(PERMISSION)
            for i in range(200):
                receipt = runtime.invoke(
                    tr.ToolRequest(f"rss-s-{i}", TOOL_ID, {"value": i}), auth
                )
                if receipt.code != "OK":
                    raise _DiagnosticsFailure("rss sqlite invoke failed")
            stats = host.capacity_stats()
            result["live_snapshot"] = _rss_snapshot(
                metrics,
                {
                    "sqlite_stats": {
                        key: stats.get(key)
                        for key in (
                            "page_size",
                            "page_count",
                            "freelist_count",
                            "db_bytes",
                            "file_bytes",
                            "row_count",
                            "journal_mode",
                        )
                        if key in stats
                    },
                    "workload": {"invokes": 200, "store": "host_only"},
                },
            )
            host.close()
            del runtime
            del host
            _wait_worker_threads(1.0)
            result["after_release_snapshot"] = _rss_snapshot(metrics)
            result["note"] = "host-only runtime+SQLite 200 invokes; snapshot before close; after_release without forced gc"
        elif mode == "sqlite_pagecache":
            db = str(directory / "pagecache.sqlite3")
            prep = sqlite3.connect(db)
            try:
                prep.execute("PRAGMA page_size = 4096")
                prep.execute(
                    "CREATE TABLE probe (id INTEGER PRIMARY KEY, payload BLOB NOT NULL)"
                )
                payload = b"x" * 16384
                prep.executemany(
                    "INSERT INTO probe (payload) VALUES (?)",
                    [(payload,) for _ in range(512)],
                )
                prep.commit()
            finally:
                prep.close()
            file_bytes = os.stat(db).st_size
            conn = sqlite3.connect(
                Path(db).resolve().as_uri() + "?mode=ro",
                uri=True,
                timeout=0.5,
                isolation_level=None,
            )
            try:
                conn.execute("PRAGMA cache_size = -8000")
                cache_size = int(conn.execute("PRAGMA cache_size").fetchone()[0])
                page_count = int(conn.execute("PRAGMA page_size").fetchone()[0])
                pages = int(conn.execute("PRAGMA page_count").fetchone()[0])
                for _ in range(4):
                    cursor = conn.execute("SELECT payload FROM probe ORDER BY id")
                    total = 0
                    while True:
                        row = cursor.fetchone()
                        if row is None:
                            break
                        total += len(row[0])
                result["live_snapshot"] = _rss_snapshot(
                    metrics,
                    {
                        "sqlite_pagecache": {
                            "cache_size_pragma": cache_size,
                            "page_size": page_count,
                            "page_count": pages,
                            "db_bytes": int(file_bytes),
                            "rows_scanned": 512 * 4,
                            "scanned_bytes": int(total),
                        },
                        "workload": {"mode": "read_only_page_scan", "connects": 1},
                    },
                )
            finally:
                conn.close()
            result["after_release_snapshot"] = _rss_snapshot(metrics)
            result["note"] = (
                "raw SQLite read-only page scan with cache_size=-8000; "
                "C/SQLite page-cache allocations are visible in RSS but not "
                "in Python tracemalloc"
            )
        elif mode == "combined_governed":
            host = tr.SqliteStore(
                str(directory / "host.sqlite3"),
                page_size=HOST_PAGE_SIZE,
                max_bytes=HOST_MAX_BYTES,
                max_pages=HOST_MAX_PAGES,
                journal_reserve_pages=8,
                insert_headroom_pages=2,
                busy_timeout_s=0.05,
            )
            cold = tr.SqliteHistoryStore(
                str(directory / "cold.sqlite3"),
                page_size=COLD_PAGE_SIZE,
                max_bytes=COLD_MAX_BYTES,
                max_pages=COLD_MAX_PAGES,
                journal_reserve_pages=8,
                insert_headroom_pages=2,
                reliable_history=True,
                busy_timeout_s=0.05,
            )
            bind = tr.pair_runtime_domains(host, cold)
            if bind.get("status") != "ok":
                raise _DiagnosticsFailure("rss pair failed")
            runtime = tr.ToolRuntime(
                store=host,
                history_store=cold,
                history_keep_terminal=0,
                cleanup_grace_s=0.1,
                max_full_receipts=64,
                seal_compacted_requests=True,
                evict_durable_requests=True,
            )
            reg = runtime.register_plugin(
                tr.PluginSpec(
                    "rss-pair",
                    (
                        tr.ToolSpec(
                            TOOL_ID,
                            "Synthetic RSS diagnostic tool.",
                            {"value": tr.ParamSpec("integer")},
                            frozenset({PERMISSION}),
                            lambda a, c: {"value": int(a["value"])},
                        ),
                    ),
                )
            )
            if reg.code != "PLUGIN_REGISTERED":
                raise _DiagnosticsFailure("rss plugin register failed")
            runtime.start_plugin("rss-pair")
            auth = tr.Authorization.of(PERMISSION)
            for i in range(100):
                receipt = runtime.invoke(
                    tr.ToolRequest(f"rss-p-{i}", TOOL_ID, {"value": i}), auth
                )
                if receipt.code != "OK":
                    raise _DiagnosticsFailure("rss paired invoke failed")
            hstats = host.capacity_stats()
            cstats = cold.stats()
            result["live_snapshot"] = _rss_snapshot(
                metrics,
                {
                    "host_stats": {
                        key: hstats.get(key)
                        for key in ("page_size", "page_count", "db_bytes", "row_count")
                        if key in hstats
                    },
                    "cold_stats": {
                        key: cstats.get(key)
                        for key in ("page_size", "page_count", "db_bytes", "row_count")
                        if key in cstats
                    },
                    "workload": {"invokes": 100, "store": "paired_governed"},
                },
            )
            host.close()
            cold.close()
            del runtime
            _wait_worker_threads(1.0)
            result["after_release_snapshot"] = _rss_snapshot(metrics)
            result["note"] = "paired governed runtime 100 invokes; pending runtime worker threads drained before snapshot"
        else:
            raise _DiagnosticsFailure("unknown rss child mode")
    except BaseException as exc:
        result["status"] = "failed"
        result["errors"].append(type(exc).__name__)
    finally:
        try:
            tracemalloc.stop()
        except Exception:
            pass
        _wait_worker_threads(1.0)
        try:
            shutil.rmtree(directory)
        except Exception:
            pass
    try:
        _write_json_atomic(Path(args.output), result)
    except Exception as exc:
        print(f"rss child output error type={type(exc).__name__}", file=sys.stderr)
        return 2
    return 0 if result.get("status") == "passed" else 1


def _phase_rss(
    tr: Any, root: Path, args: argparse.Namespace, runtime_root: Path
) -> dict[str, Any]:
    checks = _PhaseChecks()
    errors: list[str] = []
    directory = root / "rss"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    results: dict[str, Any] = {}
    try:
        for mode in RSS_CHILD_MODES:
            child_dir = directory / mode
            child_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            out_path = directory / f"{mode}.json"
            command = [
                sys.executable,
                "-B",
                "-W",
                "error::ResourceWarning",
                str(Path(__file__).resolve()),
                "--rss-child",
                mode,
                "--rss-dir",
                str(child_dir),
                "--code-root",
                str(runtime_root),
                "--output",
                str(out_path),
            ]
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            try:
                proc = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=30.0,
                    env=env,
                )
            except BaseException as exc:
                errors.append(f"rss {mode} spawn {type(exc).__name__}")
                checks.add(False, f"rss.child_{mode}", type(exc).__name__)
                continue
            if proc.returncode != 0 or not out_path.is_file():
                errors.append(
                    f"rss {mode} rc={proc.returncode} stderr_type_hint={'ResourceWarning' if 'ResourceWarning' in proc.stderr else 'error'}"
                )
                checks.add(
                    False,
                    f"rss.child_{mode}",
                    f"returncode={proc.returncode}",
                )
                continue
            try:
                payload = json.loads(out_path.read_text())
            except Exception as exc:
                errors.append(f"rss {mode} parse {type(exc).__name__}")
                checks.add(False, f"rss.child_{mode}", "parse error")
                continue
            checks.add(
                payload.get("status") == "passed" and not payload.get("errors"),
                f"rss.child_{mode}",
                f"status={payload.get('status')} errors={payload.get('errors')}",
            )
            results[mode] = payload
        baseline_live = None
        if "baseline" in results:
            baseline_live = results["baseline"].get("live_snapshot")
        interpretation: dict[str, Any] = {}
        boundaries = [
            "Each component runs in a fresh child process to reduce allocator carryover; baseline includes interpreter, imported runtime modules, and tracemalloc overhead.",
            "tracemalloc reports Python allocated bytes only; SQLite C page cache, sqlite3 allocator arenas, and OS file page cache appear in RSS but are not traced by tracemalloc.",
            "No gc.collect(), malloc_trim(), or forced allocator return is performed; after_release deltas include allocator high-water retention.",
            "RSS is a point-in-time resident snapshot affected by ASLR, OS scheduling, previous child caches, and page reclaim; these probes are diagnostic attribution evidence, not an 1800-second leak proof.",
        ]
        for mode in RSS_CHILD_MODES:
            payload = results.get(mode)
            if not isinstance(payload, dict):
                continue
            live = payload.get("live_snapshot")
            if not isinstance(live, dict):
                continue
            after = payload.get("after_release_snapshot")
            entry: dict[str, Any] = {
                "mode": mode,
                "live_snapshot": live,
                "after_release_snapshot": after,
                "note": payload.get("note"),
            }
            if isinstance(baseline_live, dict) and mode != "baseline":
                entry["delta_vs_baseline_child"] = {
                    key: (
                        int(live.get(key, 0)) - int(baseline_live.get(key, 0))
                        if isinstance(live.get(key), (int, float))
                        and isinstance(baseline_live.get(key), (int, float))
                        else None
                    )
                    for key in (
                        "rss_bytes",
                        "tracemalloc_current_bytes",
                        "python_allocated_blocks",
                        "python_gc_objects",
                    )
                }
                if isinstance(after, dict):
                    entry["release_delta_within_child"] = {
                        key: (
                            int(after.get(key, 0)) - int(live.get(key, 0))
                            if isinstance(after.get(key), (int, float))
                            and isinstance(live.get(key), (int, float))
                            else None
                        )
                        for key in (
                            "rss_bytes",
                            "tracemalloc_current_bytes",
                            "python_allocated_blocks",
                            "python_gc_objects",
                        )
                    }
            interpretation[mode] = entry
        checks.add(
            len(results) == len(RSS_CHILD_MODES),
            "rss.all_child_modes_completed",
            f"completed={len(results)} expected={len(RSS_CHILD_MODES)}",
        )
        result = {
            "method": {
                "process_isolation": "one fresh Python child per mode",
                "rss_source": "same _ProcessMetrics as dual_store_perf_diagnostics",
                "python_tracer": "tracemalloc started before workload in each child",
                "allocator_blocks": "sys.getallocatedblocks()",
                "gc_objects": "len(gc.get_objects()) without forced collection",
                "sqlite_footprint": "SQLite PRAGMA page_count/page_size/db_bytes and raw page-scan probe",
                "raw_pagecache_probe": {"cache_size_pragma": -8000, "rows": 512, "payload_bytes": 16384, "passes": 4},
            },
            "modes": interpretation,
            "boundaries": boundaries,
        }
    except BaseException as exc:
        errors.append(f"rss phase {type(exc).__name__}")
        checks.add(False, "rss.exception", type(exc).__name__)
        result = {}
    finally:
        try:
            shutil.rmtree(directory)
        except Exception as exc:
            if directory.exists():
                errors.append(f"rss cleanup {type(exc).__name__}")
    summary = checks.summary()
    summary.update(result)
    summary["errors"] = errors
    summary["temp_dir_removed"] = not directory.exists()
    return summary


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Synthetic domain-I/O concurrency, slow-commit tail, fairness, "
            "cancellation/close, collector-only recovery-submit pressure, and "
            "RSS attribution diagnostics."
        )
    )
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--code-root",
        default=None,
        help="Optional path containing an exported tools_runtime package for fair baseline.",
    )
    parser.add_argument("--readers", type=int, default=4)
    parser.add_argument("--writers", type=int, default=1)
    parser.add_argument("--writes-per-writer", type=int, default=12)
    parser.add_argument("--slow-commit-ms", type=float, default=60.0)
    parser.add_argument("--slow-commit-every", type=int, default=4)
    parser.add_argument("--invariants-invokes", type=int, default=3)
    parser.add_argument("--invariants-queries", type=int, default=3)
    parser.add_argument("--collector-rounds", type=int, default=12)
    parser.add_argument("--collector-workers", type=int, default=1)
    parser.add_argument("--collector-interval-ms", type=float, default=0.0)
    parser.add_argument("--rss-child", default=None, choices=RSS_CHILD_MODES)
    parser.add_argument("--rss-dir", default=None)
    return parser.parse_args(argv)


def run_diagnostics(args: argparse.Namespace) -> dict[str, Any]:
    metrics = _ProcessMetrics()
    checks = _Checks()
    errors: list[str] = []
    cleanup: dict[str, Any] = {
        "errors": [],
        "temp_dir_removed": False,
    }
    temp_root: Path | None = None
    runtime_root: Path | None = None
    before_fds = int(metrics.snapshot().get("fds") or 0)
    started = time.perf_counter()
    phases: dict[str, Any] = {}
    source_identity: dict[str, Any] | None = None
    try:
        tr, runtime_root = _load_runtime(args.code_root)
        source_identity = _source_identity(runtime_root)
        source_identity["origin"] = (
            "external_code_root" if runtime_root != SCRIPT_DIR else "script_directory"
        )
        temp_root = Path(tempfile.mkdtemp(prefix=".dc-", dir=str(SCRIPT_DIR)))
        os.chmod(temp_root, 0o700)

        def run_phase(name: str, fn: Any) -> dict[str, Any]:
            try:
                phase = fn()
            except BaseException as exc:
                errors.append(f"{name} {type(exc).__name__}")
                checks.add(False, f"{name}.exception", type(exc).__name__)
                phase = {
                    "status": "failed",
                    "failed_checks": [
                        {"name": "exception", "detail": type(exc).__name__}
                    ],
                    "errors": [type(exc).__name__],
                }
            checks.merge(name, phase.get("failed_checks", []))
            checks.passed += int(phase.get("passed_checks", 0))
            if phase.get("errors"):
                for item in phase.get("errors", []):
                    errors.append(f"{name}: {item}")
            return phase

        phases["invariants"] = run_phase(
            "invariants", lambda: _phase_invariants(tr, temp_root, args)
        )
        phases["slow_commit_manager"] = run_phase(
            "slow_commit_manager", lambda: _phase_slow_commit(tr, temp_root, args)
        )
        phases["cross_instance_external_lock"] = run_phase(
            "cross_instance_external_lock",
            lambda: _phase_cross_locks(tr, temp_root, args),
        )
        phases["manager_core_ipc"] = run_phase(
            "manager_core_ipc", lambda: _phase_ipc(tr, temp_root, args)
        )
        phases["collector_only_recovery_submit"] = run_phase(
            "collector_only_recovery_submit",
            lambda: _phase_collector_stress(tr, temp_root, args),
        )
        phases["rss_attribution"] = run_phase(
            "rss_attribution",
            lambda: _phase_rss(tr, temp_root, args, runtime_root),
        )
    except BaseException as exc:
        errors.append(f"fatal {type(exc).__name__}")
        checks.add(False, "fatal.exception", type(exc).__name__)
    finally:
        if temp_root is not None:
            try:
                shutil.rmtree(temp_root)
            except Exception as exc:
                if temp_root.exists():
                    cleanup["errors"].append(f"temp cleanup {type(exc).__name__}")
            cleanup["temp_dir_removed"] = not temp_root.exists()
        _wait_worker_threads(1.0)
        after_fds = int(metrics.snapshot().get("fds") or 0)
    elapsed = time.perf_counter() - started
    summary = checks.summary()
    if errors:
        for item in errors:
            summary["failed_checks"].append(
                {"name": "runtime.error", "detail": _sanitize_text(item)[:300]}
            )
        summary["failed_count"] = len(summary["failed_checks"])
    cleanup.update(
        {
            "baseline_fds": before_fds,
            "final_fds": after_fds,
            "fd_returns_to_baseline": after_fds == before_fds,
            "lingering_threads": [
                thread.name
                for thread in threading.enumerate()
                if thread is not threading.main_thread() and thread.is_alive()
            ],
        }
    )
    cleanup_ok = (
        cleanup.get("temp_dir_removed") is True
        and not cleanup.get("errors")
        and cleanup.get("fd_returns_to_baseline") is True
        and not cleanup.get("lingering_threads")
    )
    failed_checks = list(summary["failed_checks"])
    if not cleanup_ok:
        failed_checks.append(
            {
                "name": "cleanup.resources_clean",
                "detail": (
                    f"removed={cleanup.get('temp_dir_removed')} "
                    f"errors={cleanup.get('errors')!r} "
                    f"fds={after_fds}/{before_fds} "
                    f"threads={cleanup.get('lingering_threads')!r}"
                ),
            }
        )
    status = "passed" if not failed_checks else "failed"
    evidence = {
        "tool": "domain_io_concurrency_diagnostics",
        "status": status,
        "elapsed_s": _round(elapsed, 4),
        "runtime_source": source_identity,
        "parameters": {
            "readers": int(args.readers),
            "writers": int(args.writers),
            "writes_per_writer": int(args.writes_per_writer),
            "slow_commit_ms": float(args.slow_commit_ms),
            "slow_commit_every": int(args.slow_commit_every),
            "invariants_invokes": int(args.invariants_invokes),
            "invariants_queries": int(args.invariants_queries),
            "collector_rounds": int(args.collector_rounds),
            "collector_workers": int(args.collector_workers),
            "collector_interval_ms": float(args.collector_interval_ms),
            "percentile_method": "nearest_rank_ceil",
            "phase_timeout_s": _PHASE_TIMEOUT_S,
        },
        "phases": phases,
        "checks": summary,
        "failed_checks": failed_checks,
        "cleanup": cleanup,
        "notes": [
            "Synthetic local 0700 temporary directories only; removed before output write.",
            "Same CLI and checks run against --code-root old runtime; older runtimes without fair/cancellable gate/close are expected to report the corresponding failed checks while latency/correctness data remain available.",
            "Collector-only stress never retries a failed recovery submit; failures preserve sanitized probe/diagnostic context and fail the CLI.",
            "Controlled slow commits hold a real SQLite EXCLUSIVE lock inside the host finish critical section; external-process/second-instance locks are single-busy-timeout fail-closed checks.",
        ],
    }
    _write_json_atomic(Path(args.output), evidence)
    return evidence


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.rss_child is not None:
        if not args.rss_dir:
            print("domain_io_concurrency_diagnostics: rss-dir required", file=sys.stderr)
            return 2
        return _run_rss_child(args)
    try:
        evidence = run_diagnostics(args)
    except _DiagnosticsFailure as exc:
        print(f"domain_io_concurrency_diagnostics: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(
            "domain_io_concurrency_diagnostics: unexpected failure "
            f"type={type(exc).__name__}",
            file=sys.stderr,
        )
        return 2
    print(
        f"domain_io_concurrency_diagnostics: {evidence['status']} "
        f"elapsed={evidence['elapsed_s']:.3f}s "
        f"failed={len(evidence['failed_checks'])} output={args.output}"
    )
    return 0 if evidence["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
