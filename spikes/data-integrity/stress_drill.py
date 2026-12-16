#!/usr/bin/env python3
"""D12 持续并发压力与资源观测（短时快速演练 + 独立固定 1800 秒长测命令）。

只操作本目录 .runtime/life-* 内工具自建的合成 SQLite 工作区；标准库实现。
快速 drill/test 不代表正式 1800 秒长测；长测只能通过固定 `soak` 子命令运行。
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import json
import math
import os
import platform
import resource
import sqlite3
import stat
import sys
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import maintenance_drill as mt  # noqa: E402

REPORT_FORMAT = "u-aetheria.stress-drill-report-v1"
REPORT_VERSION = 1
LONG_SOAK_SECONDS = 1800.0
QUICK_STRESS_DURATION_SECONDS = 0.8
QUICK_STRESS_WINDOW_SECONDS = 0.2
QUICK_WRITE_INTERVAL_SECONDS = 0.02
QUICK_READ_INTERVAL_SECONDS = 0.005
LONG_STRESS_WINDOW_SECONDS = 30.0
LONG_WRITE_INTERVAL_SECONDS = 0.25
LONG_READ_INTERVAL_SECONDS = 0.05
QUICK_SCENARIO = "d12_quick_stress"
LONG_SCENARIO = "d12_long_soak_1800s"
SYNC_TIMEOUT_SECONDS = 5.0
JOIN_TIMEOUT_SECONDS = 10.0
READ_QUERIES_PER_CYCLE = 3
DELETE_FILTER_EVERY_N_CYCLES = 4

QUICK_CONFIG: dict[str, Any] = {
    "duration_seconds": QUICK_STRESS_DURATION_SECONDS,
    "window_seconds": QUICK_STRESS_WINDOW_SECONDS,
    "write_interval_seconds": QUICK_WRITE_INTERVAL_SECONDS,
    "read_interval_seconds": QUICK_READ_INTERVAL_SECONDS,
    "checkpoint_interval_seconds": QUICK_STRESS_WINDOW_SECONDS,
    "batch_size": 2,
    "rows_per_scope": 80,
    "deleted_every": 7,
}
LONG_CONFIG: dict[str, Any] = {
    "duration_seconds": LONG_SOAK_SECONDS,
    "window_seconds": LONG_STRESS_WINDOW_SECONDS,
    "write_interval_seconds": LONG_WRITE_INTERVAL_SECONDS,
    "read_interval_seconds": LONG_READ_INTERVAL_SECONDS,
    "checkpoint_interval_seconds": LONG_STRESS_WINDOW_SECONDS,
    "batch_size": 2,
    "rows_per_scope": 80,
    "deleted_every": 7,
}


class StressError(Exception):
    """D12 合成并发压力/资源观测失败。"""


class StressCancelled(StressError):
    """D12 负载被主动取消。"""


class StressWorkerShutdownError(StressError):
    """工作线程未能在限定时间内停止；拒绝跨线程关闭连接或清理工作区。"""


def _stress_payload(version: int) -> str:
    return f"d12-stress-v{version}"


def _now_utc() -> str:
    return cd.utc_now()


class _ProcTaskInfo(ctypes.Structure):
    _fields_ = [
        ("virtual_size", ctypes.c_uint64),
        ("resident_size", ctypes.c_uint64),
        ("total_user", ctypes.c_uint64),
        ("total_system", ctypes.c_uint64),
        ("threads_user", ctypes.c_uint64),
        ("threads_system", ctypes.c_uint64),
        ("policy", ctypes.c_int32),
        ("faults", ctypes.c_int32),
        ("pageins", ctypes.c_int32),
        ("cow_faults", ctypes.c_int32),
        ("messages_sent", ctypes.c_int32),
        ("messages_received", ctypes.c_int32),
        ("syscalls_mach", ctypes.c_int32),
        ("syscalls_unix", ctypes.c_int32),
        ("csw", ctypes.c_int32),
        ("threadnum", ctypes.c_int32),
        ("numrunning", ctypes.c_int32),
        ("priority", ctypes.c_int32),
    ]


_LIBPROC: Any | None = None
_LIBPROC_TRIED = False


def _current_rss_bytes() -> tuple[int | None, str]:
    system = platform.system()
    if system == "Darwin":
        global _LIBPROC, _LIBPROC_TRIED
        if not _LIBPROC_TRIED:
            _LIBPROC_TRIED = True
            try:
                _LIBPROC = ctypes.CDLL(
                    ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib",
                    use_errno=True,
                )
                _LIBPROC.proc_pidinfo.argtypes = [
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_uint64,
                    ctypes.c_void_p,
                    ctypes.c_int,
                ]
                _LIBPROC.proc_pidinfo.restype = ctypes.c_int
            except (OSError, AttributeError):
                _LIBPROC = None
        if _LIBPROC is not None:
            try:
                info = _ProcTaskInfo()
                size = ctypes.sizeof(info)
                got = _LIBPROC.proc_pidinfo(
                    os.getpid(), 4, 0, ctypes.byref(info), size
                )
                if got == size and info.resident_size > 0:
                    return int(info.resident_size), "macos_libproc_proc_pidinfo_bytes"
            except Exception:  # noqa: BLE001 - observation fallback
                pass
        return None, "unavailable"
    if system == "Linux":
        try:
            fields = Path("/proc/self/statm").read_text(encoding="utf-8").split()
            pages = int(fields[1])
            page_size = int(os.sysconf("SC_PAGE_SIZE"))
            if pages > 0 and page_size > 0:
                return pages * page_size, "linux_proc_statm_bytes"
        except (OSError, ValueError, IndexError):
            pass
    return None, "unavailable"


def _peak_rss() -> dict[str, Any]:
    raw = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    system = platform.system()
    if system == "Darwin":
        unit, scale = "bytes", 1
    elif system == "Linux":
        unit, scale = "kib", 1024
    else:
        unit, scale = "platform_units", 1
    return {
        "raw_value": raw,
        "raw_unit": unit,
        "bytes": raw * scale,
        "source": "resource.getrusage(RUSAGE_SELF).ru_maxrss",
    }


def _cpu_now() -> tuple[float, float]:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return float(usage.ru_utime), float(usage.ru_stime)


def _file_size(path: Path) -> int:
    try:
        st = os.lstat(path)
        if stat.S_ISREG(st.st_mode):
            return int(st.st_size)
        return 0
    except OSError:
        return 0


def _workspace_total_bytes(root: Path) -> int:
    total = 0
    for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        for name in filenames:
            try:
                st = os.lstat(base / name)
                if stat.S_ISREG(st.st_mode):
                    total += int(st.st_size)
            except OSError:
                pass
    return total


def _resource_snapshot(
    ws: lc.Workspace,
    *,
    wal_path: Path,
    cpu_prev: tuple[float, float],
    checkpoint_count: int,
    wal_peak_bytes: int,
) -> tuple[dict[str, Any], tuple[float, float]]:
    current_rss, rss_source = _current_rss_bytes()
    peak = _peak_rss()
    user, system = _cpu_now()
    delta_user = max(0.0, user - cpu_prev[0])
    delta_system = max(0.0, system - cpu_prev[1])
    delta_total = delta_user + delta_system
    db_bytes = _file_size(ws.source_path)
    wal_bytes = _file_size(wal_path)
    shm_bytes = _file_size(Path(str(ws.source_path) + "-shm"))
    workspace_bytes = _workspace_total_bytes(ws.root)
    sample = {
        "current_rss_bytes": current_rss,
        "current_rss_source": rss_source,
        "peak_rss_bytes": peak["bytes"],
        "peak_rss_raw_value": peak["raw_value"],
        "peak_rss_raw_unit": peak["raw_unit"],
        "cpu_user_seconds_delta": round(delta_user, 9),
        "cpu_system_seconds_delta": round(delta_system, 9),
        "cpu_total_seconds_delta": round(delta_total, 9),
        "cpu_sampling_scope": "getrusage(RUSAGE_SELF) delta between workload window boundaries",
        "database_bytes": db_bytes,
        "wal_bytes": wal_bytes,
        "wal_peak_bytes": max(wal_peak_bytes, wal_bytes),
        "shm_bytes": shm_bytes,
        "workspace_total_bytes": workspace_bytes,
        "passive_checkpoint_count": checkpoint_count,
    }
    return sample, (user, system)


def _new_window_stats() -> dict[str, Any]:
    return {
        "read_cycles": 0,
        "queries": 0,
        "handshake_queries": 0,
        "base_cycle_queries": 0,
        "delete_filter_queries": 0,
        "first_cycle": None,
        "last_cycle": None,
        "write_batches": 0,
        "write_updates": 0,
        "errors": 0,
        "read_ns_sum": 0,
        "read_ns_min": None,
        "read_ns_max": 0,
        "write_ns_sum": 0,
        "write_ns_min": None,
        "write_ns_max": 0,
    }


def _latency_summary(
    count: int, total_ns: int, min_ns: int | None, max_ns: int
) -> dict[str, Any]:
    if count <= 0 or min_ns is None:
        return {"samples": count, "mean_ms": 0.0, "min_ms": 0.0, "max_ms": 0.0}
    return {
        "samples": count,
        "mean_ms": round(total_ns / count / 1_000_000.0, 6),
        "min_ms": round(min_ns / 1_000_000.0, 6),
        "max_ms": round(max_ns / 1_000_000.0, 6),
    }


def _finalize_window_stats(stats: dict[str, Any]) -> dict[str, Any]:
    return {
        "read_cycles": int(stats["read_cycles"]),
        "queries": int(stats["queries"]),
        "handshake_queries": int(stats["handshake_queries"]),
        "base_cycle_queries": int(stats["base_cycle_queries"]),
        "delete_filter_queries": int(stats["delete_filter_queries"]),
        "first_cycle": stats["first_cycle"],
        "last_cycle": stats["last_cycle"],
        "write_batches": int(stats["write_batches"]),
        "write_updates": int(stats["write_updates"]),
        "errors": int(stats["errors"]),
        "read_latency_ms": _latency_summary(
            stats["queries"],
            stats["read_ns_sum"],
            stats["read_ns_min"],
            stats["read_ns_max"],
        ),
        "write_latency_ms": _latency_summary(
            stats["write_batches"],
            stats["write_ns_sum"],
            stats["write_ns_min"],
            stats["write_ns_max"],
        ),
    }


def _validate_window_accounting(stats: dict[str, Any]) -> None:
    cycles = stats["read_cycles"]
    base = stats["base_cycle_queries"]
    handshake = stats["handshake_queries"]
    deleted = stats["delete_filter_queries"]
    queries = stats["queries"]
    if base != READ_QUERIES_PER_CYCLE * cycles:
        raise StressError("window base cycle query accounting mismatch")
    if queries != handshake + base + deleted:
        raise StressError("window read query accounting mismatch")
    first = stats["first_cycle"]
    last = stats["last_cycle"]
    if cycles > 0:
        if (
            not cd.is_int(first)
            or not cd.is_int(last)
            or first < 1
            or last < first
            or last - first + 1 != cycles
        ):
            raise StressError("window read cycle range accounting mismatch")
        expected_deleted = (
            last // DELETE_FILTER_EVERY_N_CYCLES
            - (first - 1) // DELETE_FILTER_EVERY_N_CYCLES
        )
        if deleted != expected_deleted:
            raise StressError("window deleted filter query accounting mismatch")
    elif first is not None or last is not None or base != 0 or deleted != 0:
        raise StressError("empty window read accounting mismatch")


def _set_min_max(stats: dict[str, Any], prefix: str, value_ns: int) -> None:
    if stats[f"{prefix}_min"] is None or value_ns < stats[f"{prefix}_min"]:
        stats[f"{prefix}_min"] = value_ns
    if value_ns > stats[f"{prefix}_max"]:
        stats[f"{prefix}_max"] = value_ns


def _snapshot_initial_database(ws: lc.Workspace) -> dict[str, Any]:
    conn = cd.connect_readonly(ws.source_path, timeout=5.0)
    try:
        rows: dict[tuple[str, str, int], dict[str, Any]] = {}
        active_by_scope: dict[tuple[str, str], list[int]] = {s: [] for s in mt.SCOPES}
        deleted_by_scope: dict[tuple[str, str], set[int]] = {s: set() for s in mt.SCOPES}
        for row in conn.execute(
            "SELECT owner_id,character_id,item_id,kind,payload,search_text,state,version,updated_at "
            "FROM items ORDER BY owner_id,character_id,item_id"
        ):
            owner, character, item_id, kind, payload, search_text, state, version, updated_at = row
            key = (str(owner), str(character), int(item_id))
            scope = (str(owner), str(character))
            rows[key] = {
                "kind": str(kind),
                "payload": payload,
                "search_text": search_text,
                "state": str(state),
                "version": int(version),
                "updated_at": int(updated_at),
            }
            if scope not in active_by_scope:
                raise StressError("unexpected scope in synthetic database")
            if state == "active":
                active_by_scope[scope].append(int(item_id))
            elif state == "deleted":
                deleted_by_scope[scope].add(int(item_id))
            else:
                raise StressError("unknown synthetic item state")
        filtered_expected: dict[tuple[str, str], tuple[int, ...]] = {}
        for scope_index, scope in enumerate(mt.SCOPES):
            pattern = f"%scope{scope_index}%"
            filtered_expected[scope] = tuple(
                int(row[0])
                for row in conn.execute(
                    "SELECT item_id FROM items WHERE owner_id=? AND character_id=? "
                    "AND state='active' AND search_text LIKE ? ORDER BY item_id LIMIT 20",
                    (*scope, pattern),
                ).fetchall()
            )
            if not filtered_expected[scope] or not active_by_scope[scope]:
                raise StressError("synthetic source has empty active scope")
            if not deleted_by_scope[scope]:
                raise StressError("synthetic source scope has no deleted rows")
        deletion_ledger = [
            tuple(row)
            for row in conn.execute(
                "SELECT owner_id,character_id,item_id,deleted_at,operation_id "
                "FROM deletions ORDER BY owner_id,character_id,item_id"
            ).fetchall()
        ]
        return {
            "rows": rows,
            "active_by_scope": active_by_scope,
            "deleted_by_scope": deleted_by_scope,
            "filtered_expected": filtered_expected,
            "deletion_ledger": deletion_ledger,
            "active_keys": [
                key for key in sorted(rows) if rows[key]["state"] == "active"
            ],
            "deleted_keys": [
                key for key in sorted(rows) if rows[key]["state"] == "deleted"
            ],
            "scope_count": len(mt.SCOPES),
        }
    finally:
        conn.close()


def _wait_event(
    event: threading.Event,
    abort_event: threading.Event,
    timeout: float,
    name: str,
) -> None:
    if abort_event.is_set():
        raise StressError(f"aborted before {name}")
    if not event.wait(timeout=timeout):
        raise StressError(f"synchronization timeout waiting for {name}")
    if abort_event.is_set():
        raise StressError(f"aborted after {name}")


def _validate_config(config: dict[str, Any], mode: str) -> None:
    duration = config.get("duration_seconds")
    window = config.get("window_seconds")
    if not isinstance(duration, (int, float)) or isinstance(duration, bool) or duration <= 0:
        raise StressError("invalid stress duration")
    if not isinstance(window, (int, float)) or isinstance(window, bool) or window <= 0:
        raise StressError("invalid stress window")
    if duration < window:
        raise StressError("stress duration must cover at least one window")
    ratio = duration / window
    if abs(ratio - round(ratio)) > 1e-6:
        raise StressError("stress duration must be an exact multiple of window")
    if mode == "long_1800s":
        if duration < LONG_SOAK_SECONDS:
            raise StressError("formal long soak cannot be shortened below 1800 seconds")
    for key in ("write_interval_seconds", "read_interval_seconds", "checkpoint_interval_seconds"):
        value = config.get(key)
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            raise StressError(f"invalid stress pacing: {key}")
    for key in ("batch_size", "rows_per_scope", "deleted_every"):
        value = config.get(key)
        if not cd.is_int(value) or value < 1:
            raise StressError(f"invalid stress parameter: {key}")


def _run_stress_session(
    ws: lc.Workspace,
    config: dict[str, Any],
    *,
    mode: str = "quick",
    test_fault: str | None = None,
    cancel_after_seconds: float | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    if mode not in ("quick", "long_1800s"):
        raise StressError("unsupported stress mode")
    _validate_config(config, mode)
    duration_seconds = float(config["duration_seconds"])
    window_seconds = float(config["window_seconds"])
    window_count = int(round(duration_seconds / window_seconds))
    if mode == "long_1800s" and duration_seconds != LONG_SOAK_SECONDS:
        raise StressError("formal long soak requires fixed 1800 seconds")
    if test_fault not in (
        None,
        "writer_error",
        "reader_error",
        "empty_window",
        "lost_write",
    ):
        raise StressError("unknown stress fault injection")
    prep_started = time.perf_counter()
    mt.create_synthetic_source(
        ws,
        item_count_per_scope=int(config["rows_per_scope"]),
        deleted_every=int(config["deleted_every"]),
        with_fts=False,
    )
    writer_conn = sqlite3.connect(
        str(ws.source_path), isolation_level=None, check_same_thread=False, timeout=10
    )
    reader_conn = sqlite3.connect(
        str(ws.source_path), isolation_level=None, check_same_thread=False, timeout=10
    )
    workers_stopped = True
    try:
        for conn in (writer_conn, reader_conn):
            if str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() != "wal":
                conn.execute("PRAGMA journal_mode=WAL")
            if str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() != "wal":
                raise StressError("WAL journal mode not enabled")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA synchronous=NORMAL")
        writer_conn.execute("PRAGMA wal_autocheckpoint=0")
        reader_conn.execute("PRAGMA wal_autocheckpoint=0")
        reader_conn.execute("PRAGMA query_only=ON")
        wal_path = Path(str(ws.source_path) + "-wal")
        initial = _snapshot_initial_database(ws)
        preparation_seconds = time.perf_counter() - prep_started

        stop_event = threading.Event()
        abort_event = threading.Event()
        wake_event = threading.Event()
        tx_open_event = threading.Event()
        precommit_done_event = threading.Event()
        commit_done_event = threading.Event()
        barrier = threading.Barrier(2)
        state_lock = threading.Lock()
        window_stats = [_new_window_stats() for _ in range(window_count)]
        window_resources: list[dict[str, Any]] = []
        errors: list[str] = []
        expected_versions: dict[tuple[str, str, int], int] = {}
        probe_key = initial["active_keys"][0]
        probe_initial = initial["rows"][probe_key]
        handshake: dict[str, Any] = {
            "probe_scope": [probe_key[0], probe_key[1]],
            "probe_item_id": probe_key[2],
            "precommit_old_version": probe_initial["version"],
            "postcommit_new_version": probe_initial["version"] + 1,
            "precommit_old_value_verified": False,
            "postcommit_new_value_verified": False,
            "precommit_read_done_before_commit": False,
            "postcommit_read_done_after_commit": False,
        }
        checkpoint_shared = {"count": 0, "last_result": None, "wal_peak_bytes": 0}

        def window_index(now: float, origin: float) -> int:
            idx = int((now - origin) / window_seconds)
            return max(0, min(window_count - 1, idx))

        def record_stats(
            idx: int,
            *,
            read_kind: str | None = None,
            latency_ns: int = 0,
            batch_updates: int = 0,
            error: bool = False,
        ) -> None:
            with state_lock:
                stats = window_stats[idx]
                if error:
                    stats["errors"] += 1
                if read_kind is not None:
                    stats["queries"] += 1
                    if read_kind == "handshake":
                        stats["handshake_queries"] += 1
                    elif read_kind == "base":
                        stats["base_cycle_queries"] += 1
                    elif read_kind == "delete_filter":
                        stats["delete_filter_queries"] += 1
                    else:
                        raise StressError("unknown read accounting kind")
                    stats["read_ns_sum"] += int(latency_ns)
                    _set_min_max(stats, "read_ns", int(latency_ns))
                if batch_updates > 0:
                    stats["write_batches"] += 1
                    stats["write_updates"] += int(batch_updates)
                    stats["write_ns_sum"] += int(latency_ns)
                    _set_min_max(stats, "write_ns", int(latency_ns))

        def wake_all() -> None:
            abort_event.set()
            stop_event.set()
            wake_event.set()
            tx_open_event.set()
            precommit_done_event.set()
            commit_done_event.set()

        writer_started = [False]
        reader_started = [False]

        def writer_worker() -> None:
            try:
                barrier.wait(timeout=SYNC_TIMEOUT_SECONDS)
                writer_started[0] = True
                active_keys = initial["active_keys"]
                local_versions = {key: initial["rows"][key]["version"] for key in active_keys}
                # Synchronized cross-commit probe update (counted in window 0).
                new_version = local_versions[probe_key] + 1
                payload = _stress_payload(new_version)
                t0 = time.perf_counter_ns()
                writer_conn.execute("BEGIN IMMEDIATE")
                rowcount = writer_conn.execute(
                    "UPDATE items SET payload=?, version=? WHERE owner_id=? "
                    "AND character_id=? AND item_id=? AND state='active'",
                    (payload, new_version, *probe_key),
                ).rowcount
                if rowcount != 1:
                    raise StressError("handshake update did not affect exactly one row")
                tx_open_event.set()
                wait_start = time.perf_counter_ns()
                _wait_event(
                    precommit_done_event,
                    abort_event,
                    SYNC_TIMEOUT_SECONDS,
                    "reader precommit read",
                )
                handshake["writer_precommit_wait_ms"] = round(
                    (time.perf_counter_ns() - wait_start) / 1_000_000.0, 6
                )
                handshake["precommit_read_done_before_commit"] = True
                handshake["writer_commit_started_monotonic"] = time.monotonic()
                writer_conn.execute("COMMIT")
                t1 = time.perf_counter_ns()
                local_versions[probe_key] = new_version
                with state_lock:
                    expected_versions[probe_key] = new_version
                record_stats(
                    0, latency_ns=t1 - t0, batch_updates=1
                )
                commit_done_event.set()
                batch_no = 0
                cursor = 0
                next_write = time.monotonic() + float(config["write_interval_seconds"])
                next_checkpoint = time.monotonic() + float(
                    config["checkpoint_interval_seconds"]
                )
                while not stop_event.is_set():
                    if abort_event.is_set():
                        raise StressError("writer aborted")
                    now = time.monotonic()
                    if now >= next_write:
                        batch_no += 1
                        if test_fault == "writer_error" and batch_no == 1:
                            raise StressError("injected writer failure during workload")
                        batch_size = int(config["batch_size"])
                        plan: list[tuple[tuple[str, str, int], int, str]] = []
                        for _ in range(batch_size):
                            key = active_keys[cursor % len(active_keys)]
                            cursor += 1
                            new_v = local_versions[key] + 1
                            plan.append((key, new_v, _stress_payload(new_v)))
                        w0 = time.perf_counter_ns()
                        writer_conn.execute("BEGIN IMMEDIATE")
                        for position, (key, new_v, payload) in enumerate(plan):
                            if test_fault == "lost_write" and batch_no == 1 and position == 0:
                                rowcount = writer_conn.execute(
                                    "UPDATE items SET version=version WHERE owner_id=? "
                                    "AND character_id=? AND item_id=? AND state='active'",
                                    key,
                                ).rowcount
                            else:
                                rowcount = writer_conn.execute(
                                    "UPDATE items SET payload=?, version=? WHERE owner_id=? "
                                    "AND character_id=? AND item_id=? AND state='active'",
                                    (payload, new_v, *key),
                                ).rowcount
                            if rowcount != 1:
                                raise StressError("writer update did not affect exactly one active row")
                        writer_conn.execute("COMMIT")
                        w1 = time.perf_counter_ns()
                        for key, new_v, _payload in plan:
                            local_versions[key] = new_v
                            with state_lock:
                                expected_versions[key] = new_v
                        idx = window_index(time.monotonic(), origin)
                        record_stats(
                            idx, latency_ns=w1 - w0, batch_updates=batch_size
                        )
                        wal_bytes = _file_size(wal_path)
                        with state_lock:
                            if wal_bytes > checkpoint_shared["wal_peak_bytes"]:
                                checkpoint_shared["wal_peak_bytes"] = wal_bytes
                        if time.monotonic() >= next_checkpoint:
                            try:
                                checkpoint_row = writer_conn.execute(
                                    "PRAGMA wal_checkpoint(PASSIVE)"
                                ).fetchone()
                            except sqlite3.Error as exc:
                                raise StressError(
                                    f"passive checkpoint failed: {type(exc).__name__}"
                                ) from exc
                            with state_lock:
                                checkpoint_shared["count"] += 1
                                checkpoint_shared["last_result"] = {
                                    "busy": int(checkpoint_row[0]),
                                    "log": int(checkpoint_row[1]),
                                    "checkpointed": int(checkpoint_row[2]),
                                }
                            while next_checkpoint <= time.monotonic():
                                next_checkpoint += float(
                                    config["checkpoint_interval_seconds"]
                                )
                        next_write += float(config["write_interval_seconds"])
                        if next_write <= time.monotonic():
                            next_write = time.monotonic() + float(
                                config["write_interval_seconds"]
                            )
                    wait = max(0.0, next_write - time.monotonic())
                    if wait > 0:
                        stop_event.wait(timeout=min(wait, 0.25))
                with state_lock:
                    writer_final_expected = dict(expected_versions)
                handshake["expected_versions_count"] = len(writer_final_expected)
            except BaseException as exc:  # noqa: BLE001
                errors.append(f"writer:{type(exc).__name__}:{exc}")
                wake_all()
            finally:
                try:
                    if writer_conn.in_transaction:
                        writer_conn.rollback()
                except sqlite3.Error:
                    pass

        def reader_worker() -> None:
            try:
                barrier.wait(timeout=SYNC_TIMEOUT_SECONDS)
                reader_started[0] = True
                # Synchronized precommit/postcommit probe visibility check.
                _wait_event(
                    tx_open_event,
                    abort_event,
                    SYNC_TIMEOUT_SECONDS,
                    "writer transaction open",
                )
                r0 = time.perf_counter_ns()
                old_row = reader_conn.execute(
                    "SELECT version,payload,state FROM items WHERE owner_id=? "
                    "AND character_id=? AND item_id=?",
                    probe_key,
                ).fetchone()
                r1 = time.perf_counter_ns()
                record_stats(0, read_kind="handshake", latency_ns=r1 - r0)
                if old_row != (
                    probe_initial["version"],
                    probe_initial["payload"],
                    "active",
                ):
                    raise StressError("precommit read did not observe old committed value")
                handshake["precommit_old_value_verified"] = True
                handshake["reader_precommit_read_end_monotonic"] = time.monotonic()
                precommit_done_event.set()
                _wait_event(
                    commit_done_event,
                    abort_event,
                    SYNC_TIMEOUT_SECONDS,
                    "writer first commit",
                )
                handshake["reader_postcommit_read_start_monotonic"] = time.monotonic()
                r0 = time.perf_counter_ns()
                new_row = reader_conn.execute(
                    "SELECT version,payload,state FROM items WHERE owner_id=? "
                    "AND character_id=? AND item_id=?",
                    probe_key,
                ).fetchone()
                r1 = time.perf_counter_ns()
                record_stats(0, read_kind="handshake", latency_ns=r1 - r0)
                if new_row != (
                    probe_initial["version"] + 1,
                    _stress_payload(probe_initial["version"] + 1),
                    "active",
                ):
                    raise StressError("postcommit read did not observe new committed value")
                handshake["postcommit_new_value_verified"] = True
                handshake["postcommit_read_done_after_commit"] = True
                cycle = 0
                next_read = time.monotonic()
                while not stop_event.is_set():
                    if abort_event.is_set():
                        raise StressError("reader aborted")
                    now = time.monotonic()
                    if now >= next_read:
                        current_window = window_index(now, origin)
                        if test_fault == "empty_window" and current_window == 1:
                            stop_event.wait(
                                timeout=max(
                                    0.0,
                                    origin + window_seconds - time.monotonic(),
                                )
                            )
                            continue
                        cycle += 1
                        if test_fault == "reader_error" and cycle == 2:
                            raise StressError("injected reader failure during workload")
                        scope = mt.SCOPES[cycle % len(mt.SCOPES)]
                        scope_idx = mt.SCOPES.index(scope)
                        active_ids = initial["active_by_scope"][scope]
                        item_id = active_ids[cycle % len(active_ids)]
                        key = (scope[0], scope[1], item_id)
                        initial_row = initial["rows"][key]
                        t0 = time.perf_counter_ns()
                        row = reader_conn.execute(
                            "SELECT owner_id,character_id,item_id,kind,state,payload,version "
                            "FROM items WHERE owner_id=? AND character_id=? "
                            "AND item_id=? AND state='active'",
                            key,
                        ).fetchone()
                        t1 = time.perf_counter_ns()
                        record_stats(
                            current_window,
                            read_kind="base",
                            latency_ns=t1 - t0,
                        )
                        if row is None:
                            raise StressError("active point read returned no result")
                        owner, character, rid, kind, state, payload, version = row
                        if (
                            str(owner) != key[0]
                            or str(character) != key[1]
                            or int(rid) != key[2]
                            or str(kind) != initial_row["kind"]
                            or str(state) != "active"
                            or not cd.is_int(int(version))
                            or int(version) < initial_row["version"]
                        ):
                            raise StressError("point read scope/state/version invariant failed")
                        version_int = int(version)
                        expected_payload = (
                            initial_row["payload"]
                            if version_int == initial_row["version"]
                            else _stress_payload(version_int)
                        )
                        if payload != expected_payload:
                            raise StressError("point read payload/version consistency failed")
                        # Active count must remain stable; writer never adds/removes rows.
                        t0 = time.perf_counter_ns()
                        count_row = reader_conn.execute(
                            "SELECT COUNT(*) FROM items WHERE owner_id=? AND "
                            "character_id=? AND state='active'",
                            scope,
                        ).fetchone()
                        t1 = time.perf_counter_ns()
                        record_stats(
                            current_window,
                            read_kind="base",
                            latency_ns=t1 - t0,
                        )
                        if int(count_row[0]) != len(active_ids):
                            raise StressError("active count changed during payload-only writes")
                        # Real filtered search result must match initial active-only set.
                        pattern = f"%scope{scope_idx}%"
                        t0 = time.perf_counter_ns()
                        filtered = tuple(
                            int(r[0])
                            for r in reader_conn.execute(
                                "SELECT item_id FROM items WHERE owner_id=? AND "
                                "character_id=? AND state='active' AND search_text LIKE ? "
                                "ORDER BY item_id LIMIT 20",
                                (*scope, pattern),
                            ).fetchall()
                        )
                        t1 = time.perf_counter_ns()
                        record_stats(
                            current_window,
                            read_kind="base",
                            latency_ns=t1 - t0,
                        )
                        if filtered != initial["filtered_expected"][scope]:
                            raise StressError("filtered active search result changed or recalled deleted rows")
                        if any(
                            item in initial["deleted_by_scope"][scope]
                            for item in filtered
                        ):
                            raise StressError("filtered search recalled a deleted item")
                        if cycle % DELETE_FILTER_EVERY_N_CYCLES == 0:
                            deleted_scope = mt.SCOPES[
                                (cycle // DELETE_FILTER_EVERY_N_CYCLES)
                                % len(mt.SCOPES)
                            ]
                            deleted_items = sorted(
                                initial["deleted_by_scope"][deleted_scope]
                            )
                            if not deleted_items:
                                raise StressError(
                                    "no deleted rows available for deletion filter check"
                                )
                            deleted_id = deleted_items[
                                (cycle // DELETE_FILTER_EVERY_N_CYCLES)
                                % len(deleted_items)
                            ]
                            t0 = time.perf_counter_ns()
                            deleted_row = reader_conn.execute(
                                "SELECT item_id FROM items WHERE owner_id=? AND "
                                "character_id=? AND item_id=? AND state='active'",
                                (*deleted_scope, deleted_id),
                            ).fetchone()
                            t1 = time.perf_counter_ns()
                            record_stats(
                                current_window,
                                read_kind="delete_filter",
                                latency_ns=t1 - t0,
                            )
                            if deleted_row is not None:
                                raise StressError("deleted item recalled by active query")
                        with state_lock:
                            cycle_stats = window_stats[current_window]
                            cycle_stats["read_cycles"] += 1
                            if cycle_stats["first_cycle"] is None:
                                cycle_stats["first_cycle"] = cycle
                            cycle_stats["last_cycle"] = cycle
                        next_read += float(config["read_interval_seconds"])
                        if next_read <= time.monotonic():
                            next_read = time.monotonic() + float(
                                config["read_interval_seconds"]
                            )
                    wait = max(0.0, next_read - time.monotonic())
                    if wait > 0:
                        stop_event.wait(timeout=min(wait, 0.05))
            except BaseException as exc:  # noqa: BLE001
                errors.append(f"reader:{type(exc).__name__}:{exc}")
                wake_all()

        origin = time.monotonic()
        utc_started = _now_utc()
        workload_cpu_start = _cpu_now()
        cpu_prev = workload_cpu_start
        if mode == "long_1800s" and duration_seconds < LONG_SOAK_SECONDS:
            raise StressError("formal long soak duration below 1800 seconds")
        writer_thread = threading.Thread(
            target=writer_worker, daemon=True, name="d12-writer"
        )
        reader_thread = threading.Thread(
            target=reader_worker, daemon=True, name="d12-reader"
        )
        cancelled = False
        abort_message: str | None = None
        workload_end_mono: float | None = None
        utc_ended: str | None = None
        workers_stopped = False
        try:
            writer_thread.start()
            reader_thread.start()
            for idx in range(window_count):
                boundary = origin + (idx + 1) * window_seconds
                while True:
                    if abort_event.is_set():
                        abort_message = "worker failure"
                        break
                    if cancel_after_seconds is not None and (
                        time.monotonic() - origin >= cancel_after_seconds
                    ):
                        cancelled = True
                        break
                    if cancel_event is not None and cancel_event.is_set():
                        cancelled = True
                        break
                    remaining = boundary - time.monotonic()
                    if remaining <= 0:
                        break
                    wake_event.wait(timeout=min(remaining, 0.2))
                    wake_event.clear()
                if abort_message is not None or cancelled:
                    break
                res_sample, cpu_prev = _resource_snapshot(
                    ws,
                    wal_path=wal_path,
                    cpu_prev=cpu_prev,
                    checkpoint_count=checkpoint_shared["count"],
                    wal_peak_bytes=checkpoint_shared["wal_peak_bytes"],
                )
                window_resources.append(res_sample)
                stats_snapshot = _finalize_window_stats(window_stats[idx])
                if (
                    stats_snapshot["read_cycles"] <= 0
                    or stats_snapshot["queries"] <= 0
                    or stats_snapshot["write_batches"] <= 0
                    or stats_snapshot["write_updates"] <= 0
                ):
                    abort_message = f"window {idx} had no read/write progress"
                    break
                if stats_snapshot["errors"] > 0:
                    abort_message = f"window {idx} recorded errors"
                    break
                if idx == window_count - 1:
                    workload_end_mono = time.monotonic()
                    utc_ended = _now_utc()
                    stop_event.set()
                    wake_event.set()
                    break
            if abort_message is not None or cancelled:
                stop_event.set()
                wake_event.set()
            writer_thread.join(timeout=JOIN_TIMEOUT_SECONDS)
            reader_thread.join(timeout=JOIN_TIMEOUT_SECONDS)
            if writer_thread.is_alive() or reader_thread.is_alive():
                raise StressError("stress worker thread join timeout")
            workers_stopped = True
            if cancelled:
                raise StressCancelled("stress workload cancelled")
            if errors:
                raise StressError("; ".join(errors[:3]))
            if abort_message is not None:
                raise StressError(abort_message)
            if workload_end_mono is None or utc_ended is None:
                raise StressError("workload did not complete all windows")
            measured_seconds = workload_end_mono - origin
            if measured_seconds < duration_seconds - 1e-6:
                raise StressError("measured workload duration below required duration")
            if mode == "long_1800s" and measured_seconds < LONG_SOAK_SECONDS:
                raise StressError("measured long soak duration below 1800 seconds")
            # All windows must have been sampled in order.
            if len(window_resources) != window_count:
                raise StressError("incomplete resource window samples")
            workload_cpu_end = cpu_prev
            teardown_started = time.perf_counter()
            reader_conn.close()
            truncate_row = writer_conn.execute(
                "PRAGMA wal_checkpoint(TRUNCATE)"
            ).fetchone()
            writer_conn.close()
            wal_after_truncate = _file_size(wal_path)
            if int(truncate_row[0]) != 0 or wal_after_truncate != 0:
                raise StressError("final WAL checkpoint TRUNCATE did not reach zero WAL")
            final_verify_conn = cd.connect_readonly(ws.source_path, timeout=5.0)
            try:
                integrity, fk = cd.sqlite_health(final_verify_conn)
                if integrity != ["ok"] or fk:
                    raise StressError("final integrity/foreign_key verification failed")
                actual_rows: dict[tuple[str, str, int], tuple[Any, ...]] = {}
                for row in final_verify_conn.execute(
                    "SELECT owner_id,character_id,item_id,kind,payload,search_text,"
                    "state,version,updated_at FROM items"
                ):
                    key = (str(row[0]), str(row[1]), int(row[2]))
                    actual_rows[key] = row
                if set(actual_rows) != set(initial["rows"]):
                    raise StressError("final item key set changed")
                if len(actual_rows) != len(initial["rows"]):
                    raise StressError("final item row count changed")
                for key, initial_row in initial["rows"].items():
                    actual = actual_rows[key]
                    if str(actual[3]) != initial_row["kind"]:
                        raise StressError("final row kind changed")
                    if str(actual[6]) != initial_row["state"]:
                        raise StressError("final row state changed")
                    if str(actual[6]) == "deleted":
                        if actual[4] is not None or actual[5] is not None:
                            raise StressError("final deleted row still has content")
                        if int(actual[7]) != initial_row["version"]:
                            raise StressError("final deleted row version changed")
                        if initial_row["search_text"] != actual[5]:
                            raise StressError("final deleted row search text changed")
                    else:
                        expected_version = expected_versions.get(
                            key, initial_row["version"]
                        )
                        if int(actual[7]) != expected_version:
                            raise StressError("final update/version mismatch (lost or extra write)")
                        expected_payload = (
                            initial_row["payload"]
                            if expected_version == initial_row["version"]
                            else _stress_payload(expected_version)
                        )
                        if actual[4] != expected_payload:
                            raise StressError("final payload mismatch")
                        if actual[5] != initial_row["search_text"]:
                            raise StressError("final search_text changed")
                    if int(actual[8]) != initial_row["updated_at"]:
                        raise StressError("final updated_at changed")
                final_ledger = [
                    tuple(row)
                    for row in final_verify_conn.execute(
                        "SELECT owner_id,character_id,item_id,deleted_at,operation_id "
                        "FROM deletions ORDER BY owner_id,character_id,item_id"
                    ).fetchall()
                ]
                if final_ledger != initial["deletion_ledger"]:
                    raise StressError("final deletion ledger changed")
            finally:
                final_verify_conn.close()
            wal_final = _file_size(wal_path)
            if wal_final != 0:
                raise StressError("WAL regrew after final truncate")
            total_read_cycles = sum(s["read_cycles"] for s in window_stats)
            total_queries = sum(s["queries"] for s in window_stats)
            total_handshake_queries = sum(
                s["handshake_queries"] for s in window_stats
            )
            total_base_cycle_queries = sum(
                s["base_cycle_queries"] for s in window_stats
            )
            total_delete_filter_queries = sum(
                s["delete_filter_queries"] for s in window_stats
            )
            total_batches = sum(s["write_batches"] for s in window_stats)
            total_updates = sum(s["write_updates"] for s in window_stats)
            total_errors = sum(s["errors"] for s in window_stats)
            if (
                total_read_cycles <= 0
                or total_queries <= 0
                or total_batches <= 0
                or total_updates <= 0
            ):
                raise StressError("no workload progress recorded")
            if total_errors != 0:
                raise StressError("workload recorded errors")
            if total_handshake_queries != 2:
                raise StressError("handshake read query accounting mismatch")
            if total_base_cycle_queries != READ_QUERIES_PER_CYCLE * total_read_cycles:
                raise StressError("steady read cycle query accounting mismatch")
            if total_delete_filter_queries != (
                total_read_cycles // DELETE_FILTER_EVERY_N_CYCLES
            ):
                raise StressError("deleted filter query accounting mismatch")
            if total_queries != (
                total_handshake_queries
                + total_base_cycle_queries
                + total_delete_filter_queries
            ):
                raise StressError("total read query accounting mismatch")
            windows: list[dict[str, Any]] = []
            for idx in range(window_count):
                stats = _finalize_window_stats(window_stats[idx])
                _validate_window_accounting(stats)
                if (
                    stats["read_cycles"] <= 0
                    or stats["write_batches"] <= 0
                    or stats["write_updates"] <= 0
                    or stats["errors"] != 0
                ):
                    raise StressError(f"window {idx} incomplete or empty")
                sample = window_resources[idx]
                windows.append(
                    {
                        "window_index": idx,
                        "start_offset_seconds": round(idx * window_seconds, 3),
                        "duration_seconds": round(window_seconds, 3),
                        **stats,
                        **sample,
                    }
                )
            total_read_ns = sum(s["read_ns_sum"] for s in window_stats)
            total_read_count = sum(s["queries"] for s in window_stats)
            read_min = min(
                (s["read_ns_min"] for s in window_stats if s["read_ns_min"] is not None),
                default=None,
            )
            read_max = max((s["read_ns_max"] for s in window_stats), default=0)
            total_write_ns = sum(s["write_ns_sum"] for s in window_stats)
            total_write_count = sum(s["write_batches"] for s in window_stats)
            write_min = min(
                (s["write_ns_min"] for s in window_stats if s["write_ns_min"] is not None),
                default=None,
            )
            write_max = max((s["write_ns_max"] for s in window_stats), default=0)
            peak_now = _peak_rss()
            window_peak_samples = [
                (s["peak_rss_bytes"], s["peak_rss_raw_value"], s["peak_rss_raw_unit"])
                for s in window_resources
            ]
            peak_rss_bytes = max(
                [peak_now["bytes"]]
                + [sample[0] for sample in window_peak_samples]
                + [s["current_rss_bytes"] or 0 for s in window_resources]
            )
            if peak_now["bytes"] >= peak_rss_bytes:
                peak_rss_raw_value = peak_now["raw_value"]
                peak_rss_raw_unit = peak_now["raw_unit"]
            else:
                best_window_peak = max(window_peak_samples, key=lambda item: item[0])
                peak_rss_raw_value = best_window_peak[1]
                peak_rss_raw_unit = best_window_peak[2]
            current_rss_values = [
                s["current_rss_bytes"]
                for s in window_resources
                if s["current_rss_bytes"] is not None
            ]
            peak_wal_bytes = max(
                [s["wal_peak_bytes"] for s in window_resources]
                + [checkpoint_shared["wal_peak_bytes"]]
            )
            cpu_user_workload = max(0.0, workload_cpu_end[0] - workload_cpu_start[0])
            cpu_system_workload = max(0.0, workload_cpu_end[1] - workload_cpu_start[1])
            cpu_total = cpu_user_workload + cpu_system_workload
            cpu_window_user = round(
                sum(w["cpu_user_seconds_delta"] for w in windows), 9
            )
            cpu_window_system = round(
                sum(w["cpu_system_seconds_delta"] for w in windows), 9
            )
            cpu_window_total = round(cpu_window_user + cpu_window_system, 9)
            cpu_reconciles = bool(
                math.isclose(cpu_window_total, cpu_total, rel_tol=0.0, abs_tol=1e-6)
                and math.isclose(cpu_window_user, cpu_user_workload, rel_tol=0.0, abs_tol=1e-6)
                and math.isclose(cpu_window_system, cpu_system_workload, rel_tol=0.0, abs_tol=1e-6)
            )
            if not cpu_reconciles:
                raise StressError("CPU window sums do not reconcile with workload delta")
            teardown_seconds = time.perf_counter() - teardown_started
            invariants = {
                "all_windows_have_reads_and_writes": True,
                "read_cycle_accounting_verified": True,
                "no_errors": True,
                "cross_scope_isolation_verified": True,
                "deleted_items_not_recalled": True,
                "precommit_old_value_verified": bool(
                    handshake["precommit_old_value_verified"]
                ),
                "postcommit_new_value_verified": bool(
                    handshake["postcommit_new_value_verified"]
                ),
                "precommit_read_done_before_commit": bool(
                    handshake["precommit_read_done_before_commit"]
                ),
                "postcommit_read_done_after_commit": bool(
                    handshake["postcommit_read_done_after_commit"]
                ),
                "final_row_versions_and_payloads_exact": True,
                "final_deleted_content_absent": True,
                "final_deletion_ledger_unchanged": True,
                "final_integrity_and_foreign_keys_ok": True,
                "final_wal_truncated_to_zero": True,
                "threads_joined_and_connections_closed": True,
                "cpu_window_sum_matches_workload_delta": True,
            }
            handshake["postcommit_read_started_after_commit"] = bool(
                handshake.get("reader_postcommit_read_start_monotonic", 0)
                >= handshake.get("writer_commit_started_monotonic", 0)
            )
            is_formal = bool(mode == "long_1800s" and measured_seconds >= LONG_SOAK_SECONDS)
            report: dict[str, Any] = {
                "format": REPORT_FORMAT,
                "format_version": REPORT_VERSION,
                "synthetic_only": True,
                "test_only": True,
                "scenario": LONG_SCENARIO if mode == "long_1800s" else QUICK_SCENARIO,
                "mode": mode,
                "status": "ok",
                "passed": True,
                "scenarios": {
                    (LONG_SCENARIO if mode == "long_1800s" else QUICK_SCENARIO): {
                        "passed": True,
                        "mode": mode,
                        "duration_seconds": round(measured_seconds, 3),
                        "formal_1800s_soak_completed": is_formal,
                    }
                },
                "is_formal_1800s_long_soak": is_formal,
                "formal_1800s_soak_completed": is_formal,
                "interrupted": False,
                "required_duration_seconds": (
                    LONG_SOAK_SECONDS if mode == "long_1800s" else duration_seconds
                ),
                "duration_seconds": round(measured_seconds, 3),
                "window_seconds": window_seconds,
                "window_count": window_count,
                "utc_started_at": utc_started,
                "utc_ended_at": utc_ended,
                "preparation_seconds": round(preparation_seconds, 3),
                "teardown_seconds": round(teardown_seconds, 3),
                "windows": windows,
                "totals": {
                    "read_cycles": total_read_cycles,
                    "queries": total_queries,
                    "handshake_queries": total_handshake_queries,
                    "base_cycle_queries": total_base_cycle_queries,
                    "delete_filter_queries": total_delete_filter_queries,
                    "write_batches": total_batches,
                    "write_updates": total_updates,
                    "errors": total_errors,
                    "read_latency_ms": _latency_summary(
                        total_read_count, total_read_ns, read_min, read_max
                    ),
                    "write_latency_ms": _latency_summary(
                        total_write_count, total_write_ns, write_min, write_max
                    ),
                    "passive_checkpoint_count": checkpoint_shared["count"],
                },
                "read_cycle_contract": {
                    "read_cycle_definition": (
                        "one completed steady read cycle: active point query + active count "
                        "+ filtered active search (3 queries), plus deleted-filter query on "
                        "every 4th global cycle"
                    ),
                    "queries_per_cycle": READ_QUERIES_PER_CYCLE,
                    "deleted_filter_every_n_cycles": DELETE_FILTER_EVERY_N_CYCLES,
                    "handshake_read_queries": total_handshake_queries,
                    "handshake_queries_counted_in_queries_not_read_cycles": True,
                    "queries_equation": (
                        "queries = handshake_queries + base_cycle_queries + "
                        "delete_filter_queries"
                    ),
                    "base_cycle_queries_equation": (
                        "base_cycle_queries = queries_per_cycle * read_cycles"
                    ),
                },
                "handshake": handshake,
                "invariants": invariants,
                "resources": {
                    "platform": {
                        "os": platform.system(),
                        "machine": platform.machine(),
                        "python_version": platform.python_version(),
                        "sqlite_version": sqlite3.sqlite_version,
                    },
                    "rss": {
                        "unit": "bytes",
                        "peak_bytes": peak_rss_bytes,
                        "peak_raw_value": peak_rss_raw_value,
                        "peak_raw_unit": peak_rss_raw_unit,
                        "current_bytes_first": current_rss_values[0]
                        if current_rss_values
                        else None,
                        "current_bytes_last": current_rss_values[-1]
                        if current_rss_values
                        else None,
                        "current_bytes_max": max(current_rss_values)
                        if current_rss_values
                        else None,
                        "current_source": window_resources[0]["current_rss_source"],
                        "note": "macOS libproc resident_size bytes and getrusage ru_maxrss bytes; per-window trend included",
                    },
                    "cpu": {
                        "unit": "seconds",
                        "sampling_scope": "workload_start_to_workload_end_window_boundary_deltas",
                        "sampling_method": (
                            "getrusage(RUSAGE_SELF) user/system deltas at workload start "
                            "and each workload window boundary; preparation and "
                            "post-workload teardown CPU excluded"
                        ),
                        "excludes_preparation_and_teardown": True,
                        "sample_count": window_count,
                        "workload_start_total_seconds": round(
                            workload_cpu_start[0] + workload_cpu_start[1], 9
                        ),
                        "workload_end_total_seconds": round(
                            workload_cpu_end[0] + workload_cpu_end[1], 9
                        ),
                        "user_seconds": round(cpu_user_workload, 9),
                        "system_seconds": round(cpu_system_workload, 9),
                        "total_seconds": round(cpu_total, 9),
                        "window_sum_user_seconds": cpu_window_user,
                        "window_sum_system_seconds": cpu_window_system,
                        "window_sum_seconds": cpu_window_total,
                        "reconciles_with_window_sum": cpu_reconciles,
                        "percent_of_elapsed_one_core": round(
                            (cpu_total / measured_seconds * 100.0)
                            if measured_seconds > 0
                            else 0.0,
                            3,
                        ),
                    },
                    "wal": {
                        "unit": "bytes",
                        "peak_bytes": peak_wal_bytes,
                        "final_bytes_after_truncate": wal_after_truncate,
                        "final_bytes_at_close": wal_final,
                        "passive_checkpoint_count": checkpoint_shared["count"],
                        "last_passive_checkpoint": checkpoint_shared["last_result"],
                        "final_truncate": {
                            "busy": int(truncate_row[0]),
                            "log": int(truncate_row[1]),
                            "checkpointed": int(truncate_row[2]),
                            "mode": "TRUNCATE",
                            "wal_bytes_after": wal_after_truncate,
                        },
                    },
                    "storage": {
                        "database_bytes": _file_size(ws.source_path),
                        "workspace_total_bytes_last": window_resources[-1][
                            "workspace_total_bytes"
                        ],
                        "window_sample_bound": window_count,
                    },
                },
                "limits": [
                    "synthetic_sqlite_wal_small_dataset_only",
                    "paced_reader_writer_not_max_throughput_benchmark",
                    "quick_drill_is_short_not_formal_1800s_long_soak",
                ],
            }
            if mode == "long_1800s":
                report["limits"] = [
                    "synthetic_sqlite_wal_small_dataset_only",
                    "paced_reader_writer_not_max_throughput_benchmark",
                    "formal_long_soak_required_1800_seconds_measured_by_monotonic",
                ]
            return report
        except BaseException:
            # Signal/interrupt/error path: always stop + wake + join workers
            # before any connection is closed or workspace cleanup is allowed.
            try:
                wake_all()
            except Exception:
                pass
            for thread in (writer_thread, reader_thread):
                if thread.ident is not None:
                    thread.join(timeout=JOIN_TIMEOUT_SECONDS)
            if any(
                thread.ident is not None and thread.is_alive()
                for thread in (writer_thread, reader_thread)
            ):
                raise StressWorkerShutdownError(
                    "stress worker shutdown timed out; refusing cross-thread close"
                ) from None
            workers_stopped = True
            raise
        finally:
            stop_event.set()
            wake_event.set()
            if workers_stopped:
                try:
                    if writer_conn.in_transaction:
                        writer_conn.rollback()
                except sqlite3.Error:
                    pass
                for conn in (reader_conn, writer_conn):
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass
    finally:
        if workers_stopped:
            try:
                if writer_conn.in_transaction:
                    writer_conn.rollback()
            except sqlite3.Error:
                pass
            for conn in (reader_conn, writer_conn):
                try:
                    conn.close()
                except sqlite3.Error:
                    pass


def _cleanup_info(ws: lc.Workspace) -> dict[str, Any]:
    return {
        "workspace_removed": not os.path.lexists(ws.root),
        "cleanup_scope": "current_workspace_only",
    }


def _failure_report(mode: str, exc: BaseException) -> dict[str, Any]:
    scenario = LONG_SCENARIO if mode == "long_1800s" else QUICK_SCENARIO
    interrupted = isinstance(exc, KeyboardInterrupt)
    error_type = "KeyboardInterrupt" if interrupted else type(exc).__name__
    return {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "scenario": scenario,
        "mode": mode,
        "status": "failed",
        "passed": False,
        "scenarios": {
            scenario: {
                "passed": False,
                "mode": mode,
                "error_type": error_type,
                "interrupted": interrupted,
                "formal_1800s_soak_completed": False,
            }
        },
        "is_formal_1800s_long_soak": False,
        "formal_1800s_soak_completed": False,
        "interrupted": interrupted,
        "error_type": error_type,
        "limits": [
            "failed_or_interrupted_run_is_not_completed",
            "quick_drill_is_short_not_formal_1800s_long_soak",
        ]
        if mode == "quick"
        else ["failed_or_interrupted_run_is_not_completed"],
    }


def run_quick_drill() -> dict[str, Any]:
    ws = lc.Workspace.create()
    try:
        report = _run_stress_session(ws, QUICK_CONFIG, mode="quick")
    except StressWorkerShutdownError:
        raise
    except BaseException:
        ws.cleanup()
        raise
    ws.cleanup()
    cleanup = _cleanup_info(ws)
    report["cleanup"] = cleanup
    if not cleanup["workspace_removed"]:
        raise StressError("stress workspace was not cleaned")
    return report


def run_long_soak() -> dict[str, Any]:
    ws = lc.Workspace.create()
    try:
        report = _run_stress_session(ws, LONG_CONFIG, mode="long_1800s")
    except StressWorkerShutdownError:
        raise
    except BaseException:
        ws.cleanup()
        raise
    ws.cleanup()
    cleanup = _cleanup_info(ws)
    report["cleanup"] = cleanup
    if not cleanup["workspace_removed"]:
        raise StressError("long soak workspace was not cleaned")
    if not report.get("is_formal_1800s_long_soak"):
        raise StressError("long soak did not meet formal 1800-second measured duration")
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_stress_drill.py",
        prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "D12 持续并发压力/资源观测：drill 为秒级快速演练；soak 为固定 1800 秒"
            "正式长测（不接受时长/外部路径参数）；只使用工具自建合成工作区。"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行秒级快速并发压力 JSON 演练")
    subparsers.add_parser(
        "soak", help="运行固定 1800 秒实际持续压力长测（不接受缩短参数）"
    )
    test_parser = subparsers.add_parser("test", help="运行 D12 专项单元测试")
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON（默认输出不变）"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "test":
        if getattr(args, "json", False):
            return cd.run_unittest_cli(
                HERE,
                "test_stress_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    mode = "long_1800s" if args.command == "soak" else "quick"
    try:
        report = run_long_soak() if args.command == "soak" else run_quick_drill()
    except KeyboardInterrupt:
        report = _failure_report(mode, KeyboardInterrupt())
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 130
    except Exception as exc:  # noqa: BLE001 - structured safe failure
        report = _failure_report(mode, exc)
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
