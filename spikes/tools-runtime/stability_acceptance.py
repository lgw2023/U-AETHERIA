#!/usr/bin/env python3
"""Repeatable local stability/fault acceptance CLI.

This tool is intentionally *not* part of the quick unittest suite.  It starts
real local synthetic Core IPC services, AsyncTaskManager instances, SQLite
stores and a ProcessExecutor using a private temporary directory, then keeps
real-time workloads running for the requested full duration (default 1800 s).
Evidence JSON is written to the external --output path.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import math
import os
import platform
import resource
import shutil
import sqlite3
import stat as _stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from collections.abc import Iterator
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools_runtime.local_ipc as local_ipc  # noqa: E402
from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    CoreHostBinding,
    LocalCoreService,
    ParamSpec,
    PluginSpec,
    ProcessExecutor,
    ProcessPluginSpec,
    SqliteHistoryStore,
    SqliteStore,
    SyntheticCore,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
    derive_core_request_id,
    pair_runtime_domains,
)

PERMISSION = "soak.run"
AUTH = Authorization.of(PERMISSION)
CYCLE_INTERVAL_S = 0.5
AUTH_INTERVAL_S = 1.0
QUEUE_INTERVAL_S = 3.0
SQLITE_INTERVAL_S = 1.0
PROCESS_INTERVAL_S = 3.0
SAMPLE_INTERVAL_S = 5.0
MAX_FRAME_BYTES = 65536
SERVICE_FRAME_TIMEOUT_S = 2.0
IDLE_TIMEOUT_IDLE_MARGIN_S = 0.05
TRACE_MODES = frozenset(
    {"normal", "hold_ignore_term", "crash", "fail"}
)

REQUIRED_WORKLOADS = (
    "contention",
    "lost_reply",
    "malformed_frame",
    "auth_revoke",
    "auth_expire",
    "queue_capacity",
    "sqlite_fault",
    "process_normal",
    "process_cancel",
    "process_crash",
    "process_fail",
)
RETENTION_PROFILES = (
    "governed",
    "legacy",
    "collector-only",
    "runtime-only",
)
COLD_HISTORY_PAGE_SIZE = 4096
COLD_HISTORY_MAX_BYTES = 32 * 1024 * 1024
COLD_HISTORY_MAX_PAGES = 8192
COLD_HISTORY_JOURNAL_RESERVE_PAGES = 8
COLD_HISTORY_INSERT_HEADROOM_PAGES = 2
SQLITE_STORE_PAGE_SIZE = 4096
SQLITE_STORE_MAX_BYTES = 8 * 1024 * 1024
SQLITE_STORE_MAX_PAGES = 2048
SQLITE_STORE_JOURNAL_RESERVE_PAGES = 8
SQLITE_STORE_INSERT_HEADROOM_PAGES = 2
GOVERNED_MAX_TRACKED_TASKS = {
    "main": 512,
    "auth": 128,
    "sqlite": 128,
}
GOVERNED_HISTORY_KEEP_TERMINAL = {
    "main": 64,
    "auth": 32,
    "sqlite": 32,
}


def _retention_profile_switches(
    profile: str,
) -> tuple[bool, bool]:
    if profile not in RETENTION_PROFILES:
        raise ValueError(f"unknown retention profile: {profile!r}")
    runtime_governance = profile in ("governed", "runtime-only")
    compact_collector = profile in ("governed", "collector-only")
    return runtime_governance, compact_collector


def _retention_limits(
    runtime_governance: bool, compact_collector: bool
) -> dict[str, Any]:
    return {
        "runtime_governance_enabled": runtime_governance,
        "collector_compact_enabled": compact_collector,
        "runtime_max_full_receipts": (
            64 if runtime_governance else None
        ),
        "runtime_seal_compacted_requests": runtime_governance,
        "runtime_evict_durable_requests": runtime_governance,
        "route_cache_limit": 128 if runtime_governance else None,
        "manager_seal_terminal_tasks": runtime_governance,
        "manager_compact_retired_grants": runtime_governance,
        "max_retired_grants": 2048 if runtime_governance else None,
        "max_tracked_tasks": {
            "main": (
                GOVERNED_MAX_TRACKED_TASKS["main"]
                if runtime_governance
                else None
            ),
            "auth": (
                GOVERNED_MAX_TRACKED_TASKS["auth"]
                if runtime_governance
                else None
            ),
            "sqlite": (
                GOVERNED_MAX_TRACKED_TASKS["sqlite"]
                if runtime_governance
                else None
            ),
        },
        "history_store_enabled": runtime_governance,
        "history_keep_terminal": {
            "main": (
                GOVERNED_HISTORY_KEEP_TERMINAL["main"]
                if runtime_governance
                else None
            ),
            "auth": (
                GOVERNED_HISTORY_KEEP_TERMINAL["auth"]
                if runtime_governance
                else None
            ),
            "sqlite": (
                GOVERNED_HISTORY_KEEP_TERMINAL["sqlite"]
                if runtime_governance
                else None
            ),
        },
        "history_store": (
            {
                "page_size": COLD_HISTORY_PAGE_SIZE,
                "max_bytes": COLD_HISTORY_MAX_BYTES,
                "max_pages": COLD_HISTORY_MAX_PAGES,
                "journal_reserve_pages": (
                    COLD_HISTORY_JOURNAL_RESERVE_PAGES
                ),
                "insert_headroom_pages": (
                    COLD_HISTORY_INSERT_HEADROOM_PAGES
                ),
                "journal_mode": "DELETE",
                "temp_store": "MEMORY",
                "auto_vacuum": "INCREMENTAL",
                "reliable_history": True,
            }
            if runtime_governance
            else None
        ),
        "sqlite_store_capacity": (
            {
                "page_size": SQLITE_STORE_PAGE_SIZE,
                "max_bytes": SQLITE_STORE_MAX_BYTES,
                "max_pages": SQLITE_STORE_MAX_PAGES,
                "journal_reserve_pages": (
                    SQLITE_STORE_JOURNAL_RESERVE_PAGES
                ),
                "insert_headroom_pages": (
                    SQLITE_STORE_INSERT_HEADROOM_PAGES
                ),
            }
            if runtime_governance
            else None
        ),
        "collector_profile": (
            "compact" if compact_collector else "legacy"
        ),
    }


class _AcceptanceFailure(Exception):
    pass


class _ManualClock:
    def __init__(self, start: float = 0.0) -> None:
        self._lock = threading.Lock()
        self._value = float(start)

    def __call__(self) -> float:
        with self._lock:
            return self._value

    def advance(self, seconds: float) -> None:
        with self._lock:
            self._value += float(seconds)


class _ProcTaskInfo(ctypes.Structure):
    _fields_ = [
        ("pti_virtual_size", ctypes.c_uint64),
        ("pti_resident_size", ctypes.c_uint64),
        ("pti_total_user", ctypes.c_uint64),
        ("pti_total_system", ctypes.c_uint64),
        ("pti_threads_user", ctypes.c_uint64),
        ("pti_threads_system", ctypes.c_uint64),
        ("pti_policy", ctypes.c_int32),
        ("pti_faults", ctypes.c_int32),
        ("pti_pageins", ctypes.c_int32),
        ("pti_cow_faults", ctypes.c_int32),
        ("pti_messages_sent", ctypes.c_int32),
        ("pti_messages_received", ctypes.c_int32),
        ("pti_syscalls_mach", ctypes.c_int32),
        ("pti_syscalls_unix", ctypes.c_int32),
        ("pti_csw", ctypes.c_int32),
        ("pti_threadnum", ctypes.c_int32),
        ("pti_numrunning", ctypes.c_int32),
        ("pti_priority", ctypes.c_int32),
    ]


class _SelfMetrics:
    """Read only our own process metrics; never scans other processes."""

    def __init__(self) -> None:
        self._pid = os.getpid()
        self._proc_pidinfo: Any = None
        self._proc_taskinfo: Any = None
        if sys.platform == "darwin":
            for library in ("/usr/lib/libproc.dylib", None):
                try:
                    lib = (
                        ctypes.CDLL(library)
                        if library is not None
                        else ctypes.CDLL(None)
                    )
                    proc_pidinfo = lib.proc_pidinfo
                    proc_pidinfo.restype = ctypes.c_int
                    proc_pidinfo.argtypes = [
                        ctypes.c_int,
                        ctypes.c_int,
                        ctypes.c_uint64,
                        ctypes.c_void_p,
                        ctypes.c_int,
                    ]
                    if (
                        ctypes.sizeof(_ProcTaskInfo) == 96
                    ):
                        self._proc_pidinfo = proc_pidinfo
                        self._proc_taskinfo = _ProcTaskInfo
                        break
                except Exception:
                    continue

    def source(self) -> dict[str, Any]:
        return {
            "platform": sys.platform,
            "macos_proc_pidinfo_available": self._proc_pidinfo is not None,
            "rss_source": (
                "libproc.proc_pidinfo(PROC_PIDTASKINFO=4).pti_resident_size"
                if self._proc_pidinfo is not None
                else "resource.ru_maxrss fallback (current RSS unavailable)"
            ),
            "peak_rss_source": (
                "resource.getrusage(RUSAGE_SELF).ru_maxrss (bytes on macOS)"
            ),
            "cpu_source": "resource.getrusage(RUSAGE_SELF) user/sys seconds",
            "threads_source": (
                "proc_pidinfo pti_threadnum + threading.active_count()"
            ),
            "fd_source": "len(os.listdir('/dev/fd')) minus the listing fd",
            "children_source": (
                "ProcessExecutorStats live_children + self-owned trace PIDs "
                "(os.kill(pid, 0)); no external process inspection"
            ),
        }

    def _darwin_task_metrics(self) -> tuple[int | None, int | None]:
        if self._proc_pidinfo is None or self._proc_taskinfo is None:
            return None, None
        info = self._proc_taskinfo()
        try:
            result = self._proc_pidinfo(
                self._pid,
                4,
                0,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
        except Exception:
            return None, None
        if result != ctypes.sizeof(info):
            return None, None
        return int(info.pti_resident_size), int(info.pti_threadnum)

    @staticmethod
    def _fd_count() -> int | None:
        try:
            entries = os.listdir("/dev/fd")
        except OSError:
            return None
        return max(0, len(entries) - 1)

    def sample(self) -> dict[str, Any]:
        usage = resource.getrusage(resource.RUSAGE_SELF)
        ru_maxrss = int(usage.ru_maxrss)
        peak_bytes = (
            ru_maxrss if sys.platform == "darwin" else ru_maxrss * 1024
        )
        rss_bytes, os_threads = self._darwin_task_metrics()
        if rss_bytes is None:
            rss_bytes = peak_bytes
        return {
            "rss_bytes": int(rss_bytes),
            "peak_rss_bytes": int(max(peak_bytes, rss_bytes)),
            "ru_maxrss_peak_bytes": peak_bytes,
            "cpu_user_s": round(float(usage.ru_utime), 6),
            "cpu_sys_s": round(float(usage.ru_stime), 6),
            "cpu_total_s": round(
                float(usage.ru_utime) + float(usage.ru_stime), 6
            ),
            "threads_os": os_threads,
            "threads_python": threading.active_count(),
            "fds": self._fd_count(),
        }


class _ProcessChild:
    """Compact slot record for one self-created direct child process."""

    __slots__ = (
        "trace_index",
        "pid",
        "mode",
        "reaped",
        "reaped_at_rel_s",
        "reaped_at_utc",
    )

    def __init__(self, trace_index: int, pid: int, mode: str) -> None:
        self.trace_index = trace_index
        self.pid = int(pid)
        self.mode = mode
        self.reaped = False
        self.reaped_at_rel_s: float | None = None
        self.reaped_at_utc: str | None = None

    def __getitem__(self, key: str) -> Any:
        if key in (
            "trace_index",
            "pid",
            "mode",
            "reaped",
            "reaped_at_rel_s",
            "reaped_at_utc",
        ):
            return getattr(self, key)
        raise KeyError(key)


class _ExecutionLedger:
    """Dense byte-array exact-once ledger (far smaller than dict/set tuples)."""

    __slots__ = (
        "_expected",
        "_actual",
        "expected_count",
        "actual_count",
    )

    def __init__(self) -> None:
        self._expected: dict[str, bytearray] = {}
        self._actual: dict[str, bytearray] = {}
        self.expected_count = 0
        self.actual_count = 0

    @staticmethod
    def _entity(
        table: dict[str, bytearray], key: str, value: int
    ) -> bytearray:
        array = table.get(key)
        if array is None:
            array = bytearray()
            table[key] = array
        if value >= len(array):
            array.extend(b"\x00" * (value + 1 - len(array)))
        return array

    def expect(self, key: str, value: int) -> None:
        array = self._entity(self._expected, key, value)
        if array[value] == 0:
            self.expected_count += 1
        array[value] = 1

    def record(self, key: str, value: int) -> None:
        array = self._entity(self._actual, key, value)
        if array[value] == 0:
            self.actual_count += 1
        if array[value] < 255:
            array[value] += 1

    def count(self, key: str, value: int) -> int:
        array = self._actual.get(key)
        if array is None or value < 0 or value >= len(array):
            return 0
        return array[value]

    def verify(self) -> dict[str, Any]:
        keys = sorted(
            set(self._expected) | set(self._actual)
        )
        duplicate_violations: dict[str, int] = {}
        unexpected = 0
        missing = 0
        unique_actual = 0
        max_executions = 0
        sample: list[str] = []
        for key in keys:
            expected = self._expected.get(key)
            actual = self._actual.get(key)
            length = max(
                len(expected) if expected is not None else 0,
                len(actual) if actual is not None else 0,
            )
            for index in range(length):
                exp = (
                    expected[index]
                    if expected is not None and index < len(expected)
                    else 0
                )
                act = (
                    actual[index]
                    if actual is not None and index < len(actual)
                    else 0
                )
                if act:
                    unique_actual += 1
                    if act > max_executions:
                        max_executions = act
                    if act != 1:
                        duplicate_violations[
                            f"{key}:{index}"
                        ] = act
                    if not exp:
                        unexpected += 1
                        if len(sample) < 20:
                            sample.append(f"unexpected:{key}:{index}")
                elif exp:
                    missing += 1
                    if len(sample) < 20:
                        sample.append(f"missing:{key}:{index}")
        actual_expected_match = unexpected == 0 and missing == 0
        ok = actual_expected_match and not duplicate_violations
        detail = ""
        if not ok:
            detail = (
                f"actual_matches_expected={actual_expected_match} "
                f"unique_actual={unique_actual} "
                f"unexpected={unexpected} missing={missing} "
                f"duplicates={duplicate_violations} "
                f"sample={sample}"
            )
        return {
            "ok": ok,
            "duplicate_violations": duplicate_violations,
            "unique_executed_values": unique_actual,
            "max_executions_per_value": max_executions,
            "actual_expected_match": actual_expected_match,
            "unexpected_actual_values": unexpected,
            "missing_expected_values": missing,
            "mismatches_sample": sample,
            "detail": detail,
        }

    def storage_stats(self) -> dict[str, Any]:
        expected_bytes = sum(
            len(array) for array in self._expected.values()
        )
        actual_bytes = sum(
            len(array) for array in self._actual.values()
        )
        return {
            "ledger_mode": "compact_bytearray",
            "ledger_keys": len(self._expected),
            "ledger_expected_bytes": expected_bytes,
            "ledger_actual_bytes": actual_bytes,
            "ledger_total_bytes": expected_bytes + actual_bytes,
            "expected_values": self.expected_count,
            "actual_values": self.actual_count,
        }


class _Recorder:
    def __init__(self, *, compact: bool = True) -> None:
        self.lock = threading.RLock()
        self.compact = bool(compact)
        self.executions: Counter[str] = Counter()
        self.expected_executions: Counter[str] = Counter()
        if self.compact:
            self.execution_values: Counter[tuple[str, int]] | None = None
            self.expected_values: set[tuple[str, int]] | None = None
            self._ledger: _ExecutionLedger | None = _ExecutionLedger()
        else:
            self.execution_values = Counter()
            self.expected_values = set()
            self._ledger = None
        self.expected_process_modes: Counter[str] = Counter()
        self.expected_faults: Counter[str] = Counter()
        self.workload_counts: Counter[str] = Counter()
        self.observed_peaks: Counter[str] = Counter()
        self.first_run: dict[str, float] = {}
        self.last_run: dict[str, float] = {}
        self.events: dict[tuple[str, int], threading.Event] = {}
        self.process_children: list[Any] = []
        self.reaped_process_count = 0

    def expect_execution(self, key: str, value: int) -> None:
        with self.lock:
            self.expected_executions[key] += 1
            value = int(value)
            if self.compact:
                assert self._ledger is not None
                self._ledger.expect(key, value)
            else:
                assert self.expected_values is not None
                self.expected_values.add((key, value))

    def record_execution(self, key: str, value: int) -> int:
        with self.lock:
            self.executions[key] += 1
            value = int(value)
            if self.compact:
                assert self._ledger is not None
                self._ledger.record(key, value)
            else:
                assert self.execution_values is not None
                self.execution_values[(key, value)] += 1
            return self.executions[key]

    def execution_count(self, key: str, value: int) -> int:
        with self.lock:
            value = int(value)
            if self.compact:
                assert self._ledger is not None
                return self._ledger.count(key, value)
            assert self.execution_values is not None
            return self.execution_values[(key, value)]

    def verify_execution_identities(self) -> dict[str, Any]:
        with self.lock:
            if self.compact:
                assert self._ledger is not None
                return self._ledger.verify()
            assert self.execution_values is not None
            assert self.expected_values is not None
            actual = dict(self.execution_values)
            expected = set(self.expected_values)
            duplicate_violations = {
                f"{key}:{value}": count
                for (key, value), count in actual.items()
                if count != 1
            }
            actual_expected_match = set(actual) == expected
            ok = actual_expected_match and not duplicate_violations
            detail = ""
            if not ok:
                detail = (
                    f"actual_values={actual} "
                    f"expected={sorted(expected)}"
                )
            return {
                "ok": ok,
                "duplicate_violations": duplicate_violations,
                "unique_executed_values": len(actual),
                "max_executions_per_value": (
                    max(actual.values()) if actual else 0
                ),
                "actual_expected_match": actual_expected_match,
                "unexpected_actual_values": len(
                    set(actual) - expected
                ),
                "missing_expected_values": len(
                    expected - set(actual)
                ),
                "mismatches_sample": [],
                "detail": detail,
            }

    def expect_process(self, mode: str) -> None:
        with self.lock:
            self.expected_process_modes[mode] += 1

    def expect_fault(self, name: str) -> None:
        with self.lock:
            self.expected_faults[name] += 1

    def mark_workload(
        self, name: str, *, rel_time: float, count: int = 1
    ) -> None:
        with self.lock:
            self.workload_counts[name] += count
            self.first_run.setdefault(name, rel_time)
            self.last_run[name] = rel_time

    def observe_peak(self, name: str, value: int) -> None:
        with self.lock:
            if value > self.observed_peaks[name]:
                self.observed_peaks[name] = int(value)

    def event(
        self, key: tuple[str, int], *, reset: bool = False
    ) -> threading.Event:
        with self.lock:
            existing = self.events.get(key)
            if existing is None or reset:
                existing = threading.Event()
                self.events[key] = existing
            if len(self.events) > self.observed_peaks["pending_events"]:
                self.observed_peaks["pending_events"] = len(
                    self.events
                )
            return existing

    def set_event(self, key: tuple[str, int]) -> None:
        with self.lock:
            existing = self.events.get(key)
        if existing is not None:
            existing.set()

    def wait_event(self, key: tuple[str, int], timeout: float) -> bool:
        with self.lock:
            existing = self.events.get(key)
        if existing is None:
            return False
        return existing.wait(timeout)

    def discard_events(self, keys: list[tuple[str, int]]) -> None:
        with self.lock:
            for key in keys:
                self.events.pop(key, None)

    def pending_event_count(self) -> int:
        with self.lock:
            return len(self.events)

    def register_process_child(
        self, pid: int, mode: str
    ) -> Any:
        with self.lock:
            index = len(self.process_children) + 1
            if self.compact:
                entry: Any = _ProcessChild(index, pid, mode)
            else:
                entry = {
                    "trace_index": index,
                    "pid": int(pid),
                    "mode": mode,
                    "reaped": False,
                    "reaped_at_rel_s": None,
                    "reaped_at_utc": None,
                }
            self.process_children.append(entry)
            return entry

    def mark_process_child_reaped(
        self, entry: Any, rel_time: float
    ) -> None:
        with self.lock:
            if entry["reaped"]:
                raise AssertionError("process child reaped twice")
            if self.compact:
                entry.reaped = True
                entry.reaped_at_rel_s = round(float(rel_time), 6)
                entry.reaped_at_utc = _utc_now_iso()
            else:
                entry["reaped"] = True
                entry["reaped_at_rel_s"] = round(
                    float(rel_time), 6
                )
                entry["reaped_at_utc"] = _utc_now_iso()
            self.reaped_process_count += 1

    def snapshot_process_children(self) -> list[Any]:
        with self.lock:
            if self.compact:
                return list(self.process_children)
            return [
                dict(entry) for entry in self.process_children
            ]

    def process_children_evidence(self) -> list[dict[str, Any]]:
        return list(self.iter_process_children_evidence())

    def iter_process_children_evidence(self):
        """Yield complete process-child evidence entries without a dict list."""
        with self.lock:
            if self.compact:
                for entry in self.process_children:
                    yield {
                        "trace_index": entry.trace_index,
                        "pid": entry.pid,
                        "mode": entry.mode,
                        "reaped": entry.reaped,
                        "reaped_at_rel_s": entry.reaped_at_rel_s,
                        "reaped_at_utc": entry.reaped_at_utc,
                    }
            else:
                for entry in self.process_children:
                    yield dict(entry)

    def collector_stats(self) -> dict[str, Any]:
        with self.lock:
            if self.compact:
                assert self._ledger is not None
                stats = self._ledger.storage_stats()
                stats.update(
                    {
                        "profile": "compact",
                        "process_children_storage": (
                            "slots_without_dict"
                        ),
                        "pending_events": len(self.events),
                        "process_children_count": len(
                            self.process_children
                        ),
                    }
                )
                return stats
            assert self.execution_values is not None
            assert self.expected_values is not None
            return {
                "profile": "legacy",
                "ledger_mode": "dict_and_set",
                "execution_values_entries": len(
                    self.execution_values
                ),
                "expected_values_entries": len(
                    self.expected_values
                ),
                "process_children_storage": "dict_per_child",
                "pending_events": len(self.events),
                "process_children_count": len(
                    self.process_children
                ),
            }


class _SampleSpoolIntegrityError(RuntimeError):
    """Raised when the private sample spool is missing/corrupt/incomplete."""


def _view_receipt_result(view: Any) -> Any:
    """Safely project receipt.result without hiding the actual view state."""
    if not isinstance(view, dict):
        return None
    receipt = view.get("receipt")
    if not isinstance(receipt, dict):
        return None
    return receipt.get("result")


def _project_query_view(view: Any) -> dict[str, Any]:
    """Return a sanitized query-view projection for failure evidence."""
    if not isinstance(view, dict):
        return {
            "is_dict": False,
            "value_type": type(view).__name__,
        }
    projection: dict[str, Any] = {}
    for key in (
        "state",
        "status",
        "code",
        "message",
        "accepted",
        "duplicate",
        "cancel_requested",
        "result_available",
        "reclaimed",
        "evidence",
    ):
        if key in view:
            projection[key] = view.get(key)
    receipt = view.get("receipt")
    if isinstance(receipt, dict):
        projection["receipt_present"] = True
        for key in ("status", "code", "message"):
            if key in receipt:
                projection[f"receipt_{key}"] = receipt.get(key)
        result = receipt.get("result")
        if result is None or isinstance(
            result, (dict, list, int, float, bool, str)
        ):
            projection["receipt_result"] = result
        else:
            projection["receipt_result_type"] = type(result).__name__
    else:
        projection["receipt_present"] = False
        projection["receipt_null"] = receipt is None
        if receipt is not None:
            projection["receipt_type"] = type(receipt).__name__
    return projection


def _sqlite_failure_probe(db_path: Path) -> dict[str, Any]:
    """Sanitized read-only failure diagnostics; never contains paths."""

    db_text = str(db_path)
    info: dict[str, Any] = {
        "db_exists": os.path.exists(db_text),
        "journal_present": os.path.exists(db_text + "-journal"),
        "wal_present": os.path.exists(db_text + "-wal"),
        "shm_present": os.path.exists(db_text + "-shm"),
        "probe_opened": False,
        "probe_read_ok": False,
    }
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(
            Path(db_text).as_uri() + "?mode=ro",
            uri=True,
            timeout=0.0,
            isolation_level=None,
        )
        info["probe_opened"] = True
        conn.execute("PRAGMA query_only = ON")
        conn.execute("BEGIN")
        conn.execute(
            "SELECT COUNT(*) FROM sqlite_master"
        ).fetchone()
        info["probe_read_ok"] = True
    except Exception as exc:
        info["probe_error_type"] = type(exc).__name__
        error_name = getattr(exc, "sqlite_errorname", None)
        error_code = getattr(exc, "sqlite_errorcode", None)
        if error_name is not None:
            info["probe_sqlite_errorname"] = str(error_name)
        if error_code is not None:
            info["probe_sqlite_errorcode"] = int(error_code)
        store_code = getattr(exc, "code", None)
        if isinstance(store_code, str):
            info["probe_store_code"] = store_code
    finally:
        if conn is not None:
            try:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
    return info


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _git_sha() -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=3.0,
            check=False,
        )
    except Exception:
        return None
    if result.returncode != 0:
        return None
    sha = result.stdout.strip()
    if len(sha) == 40 and all(ch in "0123456789abcdef" for ch in sha):
        return sha
    return None


def _raw_trace_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    return [
        raw.strip()
        for raw in text.splitlines()
        if raw.strip()
    ]


def _parse_trace_line(raw: str) -> tuple[int, str] | None:
    parts = raw.split()
    if (
        len(parts) == 2
        and parts[0].isdigit()
        and parts[1] in TRACE_MODES
    ):
        return int(parts[0]), parts[1]
    return None


def _parse_trace_lines(path: Path) -> list[tuple[int, str]]:
    lines: list[tuple[int, str]] = []
    for raw in _raw_trace_lines(path):
        parsed = _parse_trace_line(raw)
        if parsed is not None:
            lines.append(parsed)
    return lines


def _invalid_trace_lines(path: Path) -> list[str]:
    return [
        raw
        for raw in _raw_trace_lines(path)
        if _parse_trace_line(raw) is None
    ]


def _sqlite_lock_release_ok(lock_release: dict[str, Any]) -> bool:
    """A failed rollback/close of the exclusive lock is acceptance failure."""
    return (
        lock_release.get("rollback_ok") is True
        and lock_release.get("close_ok") is True
    )


def _trace_bundle(
    path: Path,
) -> tuple[list[str], list[tuple[int, str]], list[str]]:
    """Read/parse the complete trace file once for final checks/evidence."""
    raw_lines = _raw_trace_lines(path)
    parsed: list[tuple[int, str]] = []
    invalid: list[str] = []
    for raw in raw_lines:
        item = _parse_trace_line(raw)
        if item is None:
            invalid.append(raw)
        else:
            parsed.append(item)
    return raw_lines, parsed, invalid


_SAMPLE_PEAK_SPECS: tuple[tuple[str, str], ...] = (
    ("rss_bytes", "rss_bytes"),
    ("peak_rss_bytes", "peak_rss_bytes"),
    ("threads_os", "threads_os"),
    ("threads_python", "threads_python"),
    ("fds", "fds"),
    ("live_children", "live_children"),
    ("service_connections", "total_service_connections"),
    ("queued_tasks", "queued_tasks"),
    ("running_tasks", "running_tasks"),
    ("active_dispatches", "active_dispatches"),
    ("tracked_tasks", "tracked_tasks"),
    ("active_grants", "active_grants"),
    ("pending_events", "pending_events"),
    (
        "confirmed_reaped_children",
        "confirmed_reaped_children",
    ),
    ("sealed_tasks", "sealed_tasks"),
    ("sealed_tasks_total", "sealed_tasks_total"),
    ("retired_grants", "retired_grants"),
    ("runtime_full_receipts", "runtime_full_receipts"),
    ("runtime_sealed_requests", "runtime_sealed_requests"),
    (
        "runtime_evicted_requests_total",
        "runtime_evicted_requests_total",
    ),
    (
        "runtime_retention_candidates",
        "runtime_retention_candidates",
    ),
    (
        "runtime_retention_candidates_peak",
        "runtime_retention_candidates_peak",
    ),
    (
        "runtime_retention_candidates_pruned",
        "runtime_retention_candidates_pruned",
    ),
    ("route_cache_entries", "route_cache_entries"),
    ("route_cache_evictions", "route_cache_evictions"),
    ("cold_history_rows", "cold_history_rows"),
    ("cold_claim_rows", "cold_claim_rows"),
    ("cold_terminal_rows", "cold_terminal_rows"),
    ("cold_unknown_rows", "cold_unknown_rows"),
    ("reliable_claims_total", "reliable_claims_total"),
    ("reliable_finishes_total", "reliable_finishes_total"),
    ("cold_spilled_tasks_total", "cold_spilled_tasks_total"),
    (
        "cold_capacity_rejections_total",
        "cold_capacity_rejections_total",
    ),
    ("cold_queries_total", "cold_queries_total"),
    ("cold_duplicates_total", "cold_duplicates_total"),
    ("cold_conflicts_total", "cold_conflicts_total"),
    ("history_store_page_count", "history_store_page_count"),
    ("history_store_file_bytes", "history_store_file_bytes"),
    (
        "history_store_freelist_count",
        "history_store_freelist_count",
    ),
    ("sqlite_store_page_count", "sqlite_store_page_count"),
    ("sqlite_store_file_bytes", "sqlite_store_file_bytes"),
)


class _SampleSpool:
    """Streams complete stability samples to a private JSONL spool.

    Every sample dictionary and all its fields/timestamps are serialized at
    sampling time and later embedded verbatim into the final evidence JSON
    by ``_write_evidence``; only the first/last sample dictionaries (needed
    for the existing summary section) remain in Python memory.  No forced
    GC is used and no field/timepoint is omitted.  Reading back verifies the
    source exists, exact byte count, line count, newline termination, valid
    JSON objects, SHA-256 digest and retained first/last sample equality;
    any mismatch raises ``_SampleSpoolIntegrityError`` and aborts evidence
    publication instead of emitting silently incomplete passed evidence.
    """

    __slots__ = (
        "_path",
        "_handle",
        "_count",
        "_bytes",
        "_first",
        "_last",
        "_peaks",
        "_closed",
        "_digest",
    )

    def __init__(self, path: Path) -> None:
        self._path = path
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        descriptor = os.open(str(path), flags, 0o600)
        self._handle: Any = os.fdopen(
            descriptor, "w", encoding="utf-8", newline="\n"
        )
        self._count = 0
        self._bytes = 0
        self._first: dict[str, Any] | None = None
        self._last: dict[str, Any] | None = None
        self._peaks: dict[str, Any] = {
            output_key: None
            for output_key, _ in _SAMPLE_PEAK_SPECS
        }
        self._closed = False
        self._digest = hashlib.sha256()

    def __len__(self) -> int:
        return self._count

    @property
    def spool_bytes(self) -> int:
        return self._bytes

    @property
    def path(self) -> Path:
        return self._path

    @property
    def digest_hex(self) -> str:
        return self._digest.hexdigest()

    def append(self, sample: dict[str, Any]) -> None:
        if self._closed:
            raise ValueError("sample spool is closed")
        line = json.dumps(
            sample,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        encoded = line.encode("utf-8") + b"\n"
        self._handle.write(line)
        self._handle.write("\n")
        self._bytes += len(encoded)
        self._digest.update(encoded)
        if self._first is None:
            self._first = sample
        self._last = sample
        self._count += 1
        peaks = self._peaks
        for output_key, sample_key in _SAMPLE_PEAK_SPECS:
            value = sample.get(sample_key)
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
            ):
                current = peaks.get(output_key)
                if current is None or value > current:
                    peaks[output_key] = value

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self._handle.flush()
                os.fsync(self._handle.fileno())
            finally:
                self._handle.close()

    def _check_source(self) -> os.stat_result:
        if not self._closed:
            raise _SampleSpoolIntegrityError(
                "sample spool must be closed before reading evidence"
            )
        try:
            info = os.stat(self._path)
        except FileNotFoundError as exc:
            raise _SampleSpoolIntegrityError(
                "sample spool source missing"
            ) from exc
        except OSError as exc:
            raise _SampleSpoolIntegrityError(
                f"sample spool source stat error: {type(exc).__name__}"
            ) from exc
        if not _stat.S_ISREG(info.st_mode):
            raise _SampleSpoolIntegrityError(
                "sample spool source is not a regular file"
            )
        if int(info.st_size) != self._bytes:
            raise _SampleSpoolIntegrityError(
                "sample spool byte mismatch: "
                f"expected={self._bytes} actual={int(info.st_size)}"
            )
        return info

    def iter_lines(self):
        """Yield validated compact JSON sample lines in chronological order.

        Source presence/regular-file/exact-byte-size checks run eagerly when
        ``iter_lines()`` is called; line count/digest/first-last checks run
        before the generator completes and abort evidence publication on any
        mismatch.
        """
        self._check_source()
        return self._iter_lines_validated()

    def _iter_lines_validated(self):
        self._check_source()
        count = 0
        observed_bytes = 0
        digest = hashlib.sha256()
        first_sample: dict[str, Any] | None = None
        last_sample: dict[str, Any] | None = None
        with open(self._path, "rb") as handle:
            for raw in handle:
                observed_bytes += len(raw)
                if not raw.endswith(b"\n"):
                    raise _SampleSpoolIntegrityError(
                        "sample spool truncated line without newline at "
                        f"index={count}"
                    )
                line_bytes = raw[:-1]
                if not line_bytes:
                    raise _SampleSpoolIntegrityError(
                        f"sample spool empty line at index={count}"
                    )
                try:
                    text = line_bytes.decode("utf-8")
                    sample = json.loads(text)
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise _SampleSpoolIntegrityError(
                        f"sample spool corrupt/truncated JSON at "
                        f"index={count}: {type(exc).__name__}"
                    ) from exc
                if not isinstance(sample, dict):
                    raise _SampleSpoolIntegrityError(
                        f"sample spool non-object JSON at index={count}"
                    )
                if count == 0:
                    first_sample = sample
                last_sample = sample
                count += 1
                if count > self._count:
                    raise _SampleSpoolIntegrityError(
                        "sample spool line count exceeds written count: "
                        f"written={self._count} observed={count}"
                    )
                digest.update(raw)
                yield text
        if observed_bytes != self._bytes:
            raise _SampleSpoolIntegrityError(
                "sample spool read byte mismatch: "
                f"expected={self._bytes} actual={observed_bytes}"
            )
        if count != self._count:
            raise _SampleSpoolIntegrityError(
                "sample spool line count mismatch: "
                f"expected={self._count} actual={count}"
            )
        if digest.hexdigest() != self._digest.hexdigest():
            raise _SampleSpoolIntegrityError(
                "sample spool SHA-256 mismatch"
            )
        if self._count > 0 and (
            first_sample != self._first or last_sample != self._last
        ):
            raise _SampleSpoolIntegrityError(
                "sample spool first/last sample mismatch"
            )

    def verify_integrity(self) -> dict[str, Any]:
        """Validate the full spool without retaining sample dictionaries."""
        count = 0
        observed_bytes = 0
        for line in self.iter_lines():
            if line:
                count += 1
                observed_bytes += len(line.encode("utf-8")) + 1
        return {
            "ok": True,
            "sample_count": count,
            "spool_file_bytes": observed_bytes,
            "sha256": self.digest_hex,
        }

    def summary(self) -> dict[str, Any]:
        if self._count == 0 or self._first is None or self._last is None:
            return {"first": None, "last": None, "peaks": {}}
        return {
            "first": self._first,
            "last": self._last,
            "peaks": dict(self._peaks),
            "cpu_end_minus_first_s": round(
                float(self._last["cpu_total_s"])
                - float(self._first["cpu_total_s"]),
                6,
            ),
        }

    def storage_stats(self) -> dict[str, Any]:
        retained = 0
        if self._count == 1:
            retained = 1
        elif self._count >= 2:
            retained = 2
        return {
            "mode": "private_jsonl_spool",
            "sample_count": self._count,
            "spool_file_bytes": self._bytes,
            "in_memory_sample_list": False,
            "retained_sample_dicts": retained,
            "retained_first_last_only": True,
            "forced_gc_collect_used": False,
            "fields_preserved_per_sample": (
                len(self._first) if self._first is not None else 0
            ),
        }


def _summarize_samples(
    samples: list[dict[str, Any]]
) -> dict[str, Any]:
    if not samples:
        return {"first": None, "last": None, "peaks": {}}

    first = samples[0]
    last = samples[-1]
    peaks: dict[str, Any] = {}
    for output_key, sample_key in _SAMPLE_PEAK_SPECS:
        values = [
            sample[sample_key]
            for sample in samples
            if isinstance(sample.get(sample_key), (int, float))
            and not isinstance(sample.get(sample_key), bool)
        ]
        peaks[output_key] = max(values) if values else None
    return {
        "first": first,
        "last": last,
        "peaks": peaks,
        "cpu_end_minus_first_s": round(
            float(last["cpu_total_s"]) - float(first["cpu_total_s"]),
            6,
        ),
    }


def _stream_workloads_json(
    handle: Any,
    workloads: dict[str, Any],
    process_children_entries: Any,
) -> None:
    handle.write("{\n")
    keys = sorted(workloads)
    for index, key in enumerate(keys):
        handle.write("    ")
        handle.write(json.dumps(key, ensure_ascii=False))
        handle.write(": ")
        if key == "process_children" and process_children_entries is not None:
            handle.write("[")
            count = 0
            for entry in process_children_entries:
                if count:
                    handle.write(",")
                handle.write("\n      ")
                json.dump(
                    entry,
                    handle,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                count += 1
            if count:
                handle.write("\n    ]")
            else:
                handle.write("]")
        else:
            json.dump(
                workloads[key],
                handle,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
        if index < len(keys) - 1:
            handle.write(",")
        handle.write("\n")
    handle.write("  }")


def _stream_evidence_json(
    handle: Any,
    evidence: dict[str, Any],
    sample_spool: _SampleSpool,
    process_children_entries: Any = None,
) -> None:
    """Write complete evidence JSON while streaming samples/children."""
    handle.write("{\n")
    keys = sorted(evidence)
    for key_index, key in enumerate(keys):
        handle.write("  ")
        handle.write(json.dumps(key, ensure_ascii=False))
        handle.write(": ")
        value = evidence[key]
        if key == "metrics" and isinstance(value, dict):
            handle.write("{\n")
            metric_keys = sorted(value)
            for index, metric_key in enumerate(metric_keys):
                handle.write("    ")
                handle.write(json.dumps(metric_key, ensure_ascii=False))
                handle.write(": ")
                if metric_key == "samples":
                    handle.write("[")
                    count = 0
                    for line in sample_spool.iter_lines():
                        if count:
                            handle.write(",")
                        handle.write("\n      ")
                        handle.write(line)
                        count += 1
                    if count:
                        handle.write("\n    ]")
                    else:
                        handle.write("]")
                else:
                    json.dump(
                        value[metric_key],
                        handle,
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                if index < len(metric_keys) - 1:
                    handle.write(",")
                handle.write("\n")
            handle.write("  }")
        elif key == "workloads" and isinstance(value, dict):
            _stream_workloads_json(
                handle, value, process_children_entries
            )
        else:
            json.dump(
                value,
                handle,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            )
        if key_index < len(keys) - 1:
            handle.write(",")
        handle.write("\n")
    handle.write("}")


def _write_evidence(
    output_path: Path,
    evidence: dict[str, Any],
    *,
    sample_spool: _SampleSpool | None = None,
    process_children_entries: Any = None,
) -> None:
    if sample_spool is not None:
        sample_spool._check_source()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=".soak-evidence-",
        dir=str(output_path.parent),
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            if sample_spool is not None:
                _stream_evidence_json(
                    handle,
                    evidence,
                    sample_spool,
                    process_children_entries,
                )
            else:
                json.dump(
                    evidence,
                    handle,
                    ensure_ascii=False,
                    sort_keys=True,
                    indent=2,
                )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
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
            "Run real-time synthetic Core IPC/SQLite/ProcessExecutor "
            "stability and fault acceptance and write evidence JSON."
        )
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=1800.0,
        help="Real monotonic workload duration in seconds (default: 1800).",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="External evidence JSON path (must not be committed).",
    )
    parser.add_argument(
        "--sample-interval",
        type=float,
        default=SAMPLE_INTERVAL_S,
        help="Seconds between self-metric samples (default: 5).",
    )
    parser.add_argument(
        "--cycle-interval",
        type=float,
        default=CYCLE_INTERVAL_S,
        help="Seconds between contention/lost-reply cycles (default: 0.5).",
    )
    parser.add_argument(
        "--auth-interval",
        type=float,
        default=AUTH_INTERVAL_S,
        help="Seconds between authorization revoke/expire cycles (default: 1).",
    )
    parser.add_argument(
        "--queue-interval",
        type=float,
        default=QUEUE_INTERVAL_S,
        help="Seconds between queue capacity cycles (default: 3).",
    )
    parser.add_argument(
        "--sqlite-interval",
        type=float,
        default=SQLITE_INTERVAL_S,
        help="Seconds between SQLite fault/recovery cycles (default: 1).",
    )
    parser.add_argument(
        "--process-interval",
        type=float,
        default=PROCESS_INTERVAL_S,
        help="Seconds between process lifecycle cycles (default: 3).",
    )
    parser.add_argument(
        "--retention-profile",
        choices=RETENTION_PROFILES,
        default="governed",
        help=(
            "Retention/collector profile: governed (default) enables "
            "runtime governance plus compact collector; legacy disables "
            "both; collector-only enables only compact collector; "
            "runtime-only enables only runtime/manager retention "
            "governance (same workload/checks for all four)."
        ),
    )
    return parser


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = _build_parser()
    args = parser.parse_args(argv)
    positive = {
        "--duration": args.duration,
        "--cycle-interval": args.cycle_interval,
        "--auth-interval": args.auth_interval,
        "--queue-interval": args.queue_interval,
        "--sqlite-interval": args.sqlite_interval,
        "--process-interval": args.process_interval,
    }
    for flag, value in positive.items():
        if not math.isfinite(value) or value <= 0:
            parser.error(f"{flag} must be positive and finite")
    if (
        not math.isfinite(args.sample_interval)
        or args.sample_interval < 0.1
    ):
        parser.error("--sample-interval must be finite and at least 0.1")
    if not str(args.output).strip():
        parser.error("--output must be a non-empty path")
    if Path(args.output).expanduser().is_dir():
        parser.error("--output must not be an existing directory")
    return args


def run_acceptance(args: argparse.Namespace) -> int:
    requested_duration = float(args.duration)
    runtime_governance, compact_collector = (
        _retention_profile_switches(args.retention_profile)
    )
    output_path = Path(args.output).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve(strict=False)
    temp_root = Path(
        tempfile.mkdtemp(prefix=".sa-", dir=str(ROOT))
    )
    os.chmod(temp_root, 0o700)
    try:
        if (
            output_path == temp_root.resolve()
            or temp_root.resolve() in output_path.parents
        ):
            raise _AcceptanceFailure(
                "--output must not be inside the private temporary "
                "work directory"
            )
    except Exception as exc:
        shutil.rmtree(temp_root, ignore_errors=True)
        print(f"stability_acceptance: {exc}", file=sys.stderr)
        return 2

    process_log = temp_root / "process.log"
    sqlite_db = temp_root / "soak.sqlite3"
    cold_history_db = temp_root / "cold-history.sqlite3"
    main_socket = temp_root / "main.sock"
    auth_socket = temp_root / "auth.sock"
    sqlite_socket = temp_root / "sqlite.sock"

    recorder = _Recorder(compact=compact_collector)
    metrics = _SelfMetrics()
    failed_checks: list[dict[str, Any]] = []
    passed_check_counts: Counter[str] = Counter()
    anomalies: list[str] = []
    samples: Any = []
    sample_spool: _SampleSpool | None = None
    spool_dir: Path | None = None
    cleanup_info: dict[str, Any] = {}
    cold_history_store: SqliteHistoryStore | None = None
    sqlite_host_store: SqliteStore | None = None
    runtime_sql: ToolRuntime | None = None
    manager_sql: AsyncTaskManager | None = None
    cold_history_initial: dict[str, Any] | None = None
    cleanup_done = False
    setup_complete = False
    started_at_iso = _utc_now_iso()
    finished_at_iso: str | None = None
    start_mono: float | None = None
    end_mono: float | None = None
    start_wall: float | None = None
    end_wall: float | None = None
    actual_elapsed = 0.0
    loop_elapsed = 0.0
    wall_elapsed = 0.0
    failure: dict[str, Any] | None = None
    current_stage = "setup"
    cleanup_lock = threading.Lock()
    clients_lock = threading.Lock()
    clients: list[SyntheticCore] = []
    services: dict[str, LocalCoreService] = {}
    managers: dict[str, AsyncTaskManager] = {}
    executor: ProcessExecutor | None = None
    sql_lock_conn: sqlite3.Connection | None = None
    baseline_thread_ids = {
        thread.ident
        for thread in threading.enumerate()
        if thread.ident is not None
    }
    baseline_metrics = metrics.sample()
    baseline_fds = baseline_metrics.get("fds")

    def check(condition: bool, name: str, detail: str = "") -> None:
        if not condition:
            failed_checks.append(
                {
                    "check": name,
                    "ok": False,
                    **({"detail": detail} if detail else {}),
                }
            )
            raise _AcceptanceFailure(
                f"{name}: {detail}" if detail else name
            )
        passed_check_counts[name] += 1

    def close_core(core: SyntheticCore | None) -> None:
        if core is None:
            return
        try:
            core.close()
        finally:
            with clients_lock:
                try:
                    clients.remove(core)
                except ValueError:
                    pass

    def open_core(socket_path: str) -> SyntheticCore:
        core = SyntheticCore(
            socket_path,
            max_frame_bytes=MAX_FRAME_BYTES,
            request_timeout_s=4.0,
        )
        with clients_lock:
            clients.append(core)
        return core

    @contextmanager
    def batch_core(socket_path: str) -> Iterator[SyntheticCore]:
        core = open_core(socket_path)
        try:
            yield core
        finally:
            close_core(core)

    def wait_terminal(
        core: SyntheticCore,
        operation: str,
        tool_call_id: str,
        *,
        timeout: float = 5.0,
        accept_states: tuple[str, ...] = (
            "terminal",
            "unknown",
            "denied",
            "storage_error",
        ),
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            response = core.query_task(
                operation, tool_call_id, timeout_s=2.5
            )
            if response.get("ok") is not True:
                raise _AcceptanceFailure(
                    f"query_task envelope not ok: op={operation} "
                    f"call={tool_call_id} response={response!r}"
                )
            last = response
            view = response.get("result")
            if (
                isinstance(view, dict)
                and view.get("state") in accept_states
            ):
                return response
            time.sleep(0.01)
        raise _AcceptanceFailure(
            f"task did not settle: op={operation} call={tool_call_id} "
            f"last={last}"
        )

    def wait_manager_idle(
        manager: AsyncTaskManager,
        label: str,
        *,
        timeout: float = 4.0,
    ) -> None:
        deadline = time.monotonic() + timeout
        last: dict[str, Any] = {}
        while time.monotonic() < deadline:
            stats = manager.stats()
            last = {
                "queued_tasks": stats.queued_tasks,
                "running_tasks": stats.running_tasks,
                "active_dispatches": stats.active_dispatches,
                "cleaning_tasks": stats.cleaning_tasks,
            }
            if (
                stats.queued_tasks == 0
                and stats.running_tasks == 0
                and stats.active_dispatches == 0
                and stats.cleaning_tasks == 0
            ):
                return
            time.sleep(0.01)
        raise _AcceptanceFailure(
            f"manager {label} did not settle: {last}"
        )

    def wait_executor_idle(timeout: float = 4.0) -> None:
        assert executor is not None
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            stats = executor.stats()
            if stats.active == 0 and stats.live_children == 0:
                return
            time.sleep(0.01)
        raise _AcceptanceFailure(
            f"process executor did not settle: {executor.stats().to_dict()}"
        )

    def wait_pid_reaped(pid: int, timeout: float = 4.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            except PermissionError:
                # Cannot happen for our own child, but do not misreport.
                pass
            time.sleep(0.01)
        raise _AcceptanceFailure(
            f"self-owned child pid {pid} still present after exit"
        )

    def trace_lines() -> list[tuple[int, str]]:
        return _parse_trace_lines(process_log)

    def wait_trace_count(
        expected: int, *, timeout: float = 5.0
    ) -> list[tuple[int, str]]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            lines = trace_lines()
            if len(lines) > expected:
                raise _AcceptanceFailure(
                    f"process trace exceeded expected {expected} lines: "
                    f"{lines} invalid={_invalid_trace_lines(process_log)}"
                )
            if len(lines) == expected:
                return lines
            time.sleep(0.01)
        raise _AcceptanceFailure(
            f"process trace did not reach {expected} lines: "
            f"{trace_lines()} invalid={_invalid_trace_lines(process_log)}"
        )

    def next_value() -> int:
        state["next_value"] += 1
        return state["next_value"]

    def rel_now() -> float:
        if start_mono is None:
            return 0.0
        return time.monotonic() - start_mono

    state: dict[str, Any] = {
        "next_value": 0,
        "cycle_seq": 0,
        "auth_seq": 0,
        "queue_seq": 0,
        "sqlite_seq": 0,
        "process_seq": 0,
        "loop_iterations": 0,
    }

    def make_runtime(
        store: SqliteStore | None,
        tools: tuple[ToolSpec, ...],
        plugin_id: str,
        *,
        use_history_store: bool = True,
    ) -> ToolRuntime:
        runtime_options: dict[str, Any] = {}
        if runtime_governance:
            runtime_options = {
                "max_full_receipts": 64,
                "seal_compacted_requests": True,
            }
            if store is not None:
                runtime_options["evict_durable_requests"] = True
            if (
                use_history_store
                and cold_history_store is not None
            ):
                runtime_options["history_store"] = (
                    cold_history_store
                )
                runtime_options["history_keep_terminal"] = 0
        runtime = ToolRuntime(
            cleanup_grace_s=0.2,
            store=store,
            **runtime_options,
        )
        registration = runtime.register_plugin(
            PluginSpec(plugin_id, tools)
        )
        check(
            registration.code == "PLUGIN_REGISTERED",
            "setup.plugin_registered",
            f"plugin={plugin_id} code={registration.code}",
        )
        started = runtime.start_plugin(plugin_id)
        check(
            started.code == "STARTED",
            "setup.plugin_started",
            f"plugin={plugin_id} code={started.code}",
        )
        return runtime

    def sample_process_metrics() -> dict[str, Any]:
        assert executor is not None
        metrics_now = metrics.sample()
        executor_stats = executor.stats()
        service_connections: dict[str, int] = {}
        service_threads: dict[str, int] = {}
        for name, service in services.items():
            with service._cond:
                service_connections[name] = len(service._conns)
                service_threads[name] = len(service._threads)
        manager_stats = {
            name: manager.stats().to_dict()
            for name, manager in managers.items()
        }
        queued = sum(
            item["queued_tasks"] for item in manager_stats.values()
        )
        running = sum(
            item["running_tasks"] for item in manager_stats.values()
        )
        dispatches = sum(
            item["active_dispatches"] for item in manager_stats.values()
        )
        tracked = sum(
            item["tracked_tasks"] for item in manager_stats.values()
        )
        active_grants = sum(
            item["active_grants"] for item in manager_stats.values()
        )
        sealed_tasks = sum(
            item.get("sealed_tasks", 0)
            for item in manager_stats.values()
        )
        sealed_tasks_total = sum(
            item.get("sealed_tasks_total", 0)
            for item in manager_stats.values()
        )
        retired_grants = sum(
            item.get("retired_grants", 0)
            for item in manager_stats.values()
        )
        runtime_full_receipts = sum(
            item.get("runtime_full_receipts", 0)
            for item in manager_stats.values()
        )
        runtime_sealed_requests = sum(
            item.get("runtime_sealed_requests", 0)
            for item in manager_stats.values()
        )
        runtime_evicted_requests_total = sum(
            item.get("runtime_evicted_requests_total", 0)
            for item in manager_stats.values()
        )
        runtime_retention_candidates = sum(
            item.get("runtime_retention_candidates", 0)
            for item in manager_stats.values()
        )
        runtime_retention_candidates_peak = sum(
            item.get("runtime_retention_candidates_peak", 0)
            for item in manager_stats.values()
        )
        runtime_retention_candidates_pruned = sum(
            item.get("runtime_retention_candidates_pruned", 0)
            for item in manager_stats.values()
        )
        route_cache_entries = 0
        route_cache_evictions = 0
        for service in services.values():
            route_stats = service.route_cache_stats()
            route_cache_entries += int(
                route_stats.get("route_cache_entries", 0)
            )
            route_cache_evictions += int(
                route_stats.get("route_cache_evictions", 0)
            )
        cold_store_stats: dict[str, Any] = {}
        cold_store_error: str | None = None
        if cold_history_store is not None:
            try:
                cold_store_stats = cold_history_store.stats()
            except Exception as exc:
                cold_store_error = (
                    f"{type(exc).__name__}: {exc}"
                )
        sqlite_store_stats: dict[str, Any] = {}
        sqlite_store_error: str | None = None
        sqlite_manager = managers.get("sqlite")
        sqlite_store = (
            getattr(sqlite_manager._runtime, "_store", None)
            if sqlite_manager is not None
            else None
        )
        if sqlite_store is not None and getattr(
            sqlite_store, "capacity_configured", False
        ):
            try:
                sqlite_store_stats = (
                    sqlite_store.capacity_stats()
                )
            except Exception as exc:
                sqlite_store_error = (
                    f"{type(exc).__name__}: {exc}"
                )
        cold_history_rows = int(
            cold_store_stats.get("row_count", 0)
        )
        cold_spilled_tasks_total = sum(
            int(
                item.get(
                    "cold_spilled_tasks_total", 0
                )
            )
            for item in manager_stats.values()
        )
        cold_spill_failures_total = sum(
            int(
                item.get(
                    "cold_spill_failures_total", 0
                )
            )
            for item in manager_stats.values()
        )
        cold_capacity_rejections_total = sum(
            int(
                item.get(
                    "cold_capacity_rejections_total", 0
                )
            )
            for item in manager_stats.values()
        )
        cold_spill_blocked_capacity_total = sum(
            int(
                item.get(
                    "cold_spill_blocked_capacity_total", 0
                )
            )
            for item in manager_stats.values()
        )
        cold_queries_total = sum(
            int(item.get("cold_queries_total", 0))
            for item in manager_stats.values()
        )
        cold_duplicates_total = sum(
            int(item.get("cold_duplicates_total", 0))
            for item in manager_stats.values()
        )
        cold_conflicts_total = sum(
            int(item.get("cold_conflicts_total", 0))
            for item in manager_stats.values()
        )
        recorder.observe_peak("queued_tasks", queued)
        recorder.observe_peak("running_tasks", running)
        recorder.observe_peak("active_dispatches", dispatches)
        recorder.observe_peak(
            "service_connections",
            sum(service_connections.values()),
        )
        recorder.observe_peak("live_children", executor_stats.live_children)
        recorder.observe_peak("active_grants", active_grants)
        pending_events = recorder.pending_event_count()
        with recorder.lock:
            reaped_children = recorder.reaped_process_count
        recorder.observe_peak("pending_events", pending_events)
        recorder.observe_peak("sealed_tasks", sealed_tasks)
        recorder.observe_peak("retired_grants", retired_grants)
        recorder.observe_peak(
            "runtime_sealed_requests", runtime_sealed_requests
        )
        recorder.observe_peak(
            "route_cache_entries", route_cache_entries
        )
        recorder.observe_peak(
            "runtime_retention_candidates",
            runtime_retention_candidates,
        )
        recorder.observe_peak(
            "cold_history_rows", cold_history_rows
        )
        recorder.observe_peak(
            "cold_spilled_tasks_total",
            cold_spilled_tasks_total,
        )
        recorder.observe_peak(
            "history_store_page_count",
            int(cold_store_stats.get("page_count", 0)),
        )
        recorder.observe_peak(
            "sqlite_store_page_count",
            int(sqlite_store_stats.get("page_count", 0)),
        )
        return {
            "rss_bytes": metrics_now["rss_bytes"],
            "peak_rss_bytes": metrics_now["peak_rss_bytes"],
            "ru_maxrss_peak_bytes": metrics_now["ru_maxrss_peak_bytes"],
            "cpu_user_s": metrics_now["cpu_user_s"],
            "cpu_sys_s": metrics_now["cpu_sys_s"],
            "cpu_total_s": metrics_now["cpu_total_s"],
            "threads_os": metrics_now["threads_os"],
            "threads_python": metrics_now["threads_python"],
            "fds": metrics_now["fds"],
            "executor_active": executor_stats.active,
            "executor_started": executor_stats.started,
            "executor_exited": executor_stats.exited,
            "live_children": executor_stats.live_children,
            "force_kills": executor_stats.force_kills,
            "service_connections": service_connections,
            "total_service_connections": sum(
                service_connections.values()
            ),
            "service_threads": service_threads,
            "queued_tasks": queued,
            "running_tasks": running,
            "active_dispatches": dispatches,
            "tracked_tasks": tracked,
            "active_grants": active_grants,
            "pending_events": pending_events,
            "confirmed_reaped_children": reaped_children,
            "sealed_tasks": sealed_tasks,
            "sealed_tasks_total": sealed_tasks_total,
            "retired_grants": retired_grants,
            "runtime_full_receipts": runtime_full_receipts,
            "runtime_sealed_requests": runtime_sealed_requests,
            "runtime_evicted_requests_total": (
                runtime_evicted_requests_total
            ),
            "runtime_retention_candidates": (
                runtime_retention_candidates
            ),
            "runtime_retention_candidates_peak": (
                runtime_retention_candidates_peak
            ),
            "runtime_retention_candidates_pruned": (
                runtime_retention_candidates_pruned
            ),
            "route_cache_entries": route_cache_entries,
            "route_cache_evictions": route_cache_evictions,
            "cold_history_enabled": (
                cold_history_store is not None
            ),
            "cold_history_rows": cold_history_rows,
            "cold_store_error": cold_store_error,
            "cold_spilled_tasks_total": (
                cold_spilled_tasks_total
            ),
            "cold_claim_rows": int(
                cold_store_stats.get("claim_rows", 0)
            ),
            "cold_terminal_rows": int(
                cold_store_stats.get("terminal_rows", 0)
            ),
            "cold_unknown_rows": int(
                cold_store_stats.get("unknown_rows", 0)
            ),
            "reliable_history_enabled": bool(
                cold_store_stats.get("reliable_history", False)
            ),
            "reliable_claims_total": int(
                cold_store_stats.get(
                    "reliable_claims_total", 0
                )
            ),
            "reliable_claim_existing_total": int(
                cold_store_stats.get(
                    "reliable_claim_existing_total", 0
                )
            ),
            "reliable_claim_conflicts_total": int(
                cold_store_stats.get(
                    "reliable_claim_conflicts_total", 0
                )
            ),
            "reliable_finishes_total": int(
                cold_store_stats.get(
                    "reliable_finishes_total", 0
                )
            ),
            "reliable_finish_failures_total": int(
                cold_store_stats.get(
                    "reliable_finish_failures_total", 0
                )
            ),
            "reliable_unknowns_sealed_total": int(
                cold_store_stats.get(
                    "reliable_unknowns_sealed_total", 0
                )
            ),
            "cold_spill_failures_total": (
                cold_spill_failures_total
            ),
            "cold_spill_blocked_capacity_total": (
                cold_spill_blocked_capacity_total
            ),
            "cold_capacity_rejections_total": (
                cold_capacity_rejections_total
            ),
            "cold_queries_total": cold_queries_total,
            "cold_duplicates_total": cold_duplicates_total,
            "cold_conflicts_total": cold_conflicts_total,
            "history_store_page_count": cold_store_stats.get(
                "page_count"
            ),
            "history_store_freelist_count": (
                cold_store_stats.get("freelist_count")
            ),
            "history_store_db_bytes": cold_store_stats.get(
                "db_bytes"
            ),
            "history_store_file_bytes": cold_store_stats.get(
                "file_bytes"
            ),
            "history_store_journal_bytes": (
                cold_store_stats.get("journal_bytes")
            ),
            "history_store_wal_bytes": cold_store_stats.get(
                "wal_bytes"
            ),
            "history_store_shm_bytes": cold_store_stats.get(
                "shm_bytes"
            ),
            "history_store_max_bytes": cold_store_stats.get(
                "max_bytes"
            ),
            "history_store_max_pages": cold_store_stats.get(
                "max_pages"
            ),
            "history_store_effective_page_limit": (
                cold_store_stats.get("effective_page_limit")
            ),
            "history_store_can_accept_new": (
                cold_store_stats.get("can_accept_new")
            ),
            "sqlite_store_page_count": sqlite_store_stats.get(
                "page_count"
            ),
            "sqlite_store_freelist_count": (
                sqlite_store_stats.get("freelist_count")
            ),
            "sqlite_store_file_bytes": sqlite_store_stats.get(
                "file_bytes"
            ),
            "sqlite_store_row_count": sqlite_store_stats.get(
                "row_count"
            ),
            "sqlite_store_capacity_rejections": (
                sqlite_store_stats.get("capacity_rejections")
            ),
            "sqlite_store_can_accept_new": (
                sqlite_store_stats.get("can_accept_new")
            ),
            "sqlite_store_error": sqlite_store_error,
            "managers": manager_stats,
        }

    def take_sample(
        label: str,
        *,
        start: float | None = None,
        manager_snapshot: bool = True,
    ) -> dict[str, Any]:
        if manager_snapshot:
            sample = sample_process_metrics()
        else:
            sample = {
                **metrics.sample(),
                "executor_active": None,
                "live_children": None,
                "service_connections": {},
                "total_service_connections": None,
                "queued_tasks": None,
                "running_tasks": None,
                "tracked_tasks": None,
            }
        now = time.monotonic()
        sample.update(
            {
                "label": label,
                "wall_utc": _utc_now_iso(),
                "t_rel_s": (
                    round(now - start, 6) if start is not None else 0.0
                ),
                "loop_iterations": state["loop_iterations"],
                "cycles": recorder.workload_counts.get("cycles", 0),
                "workload_counts": dict(
                    recorder.workload_counts
                ),
                "actual_executions": dict(
                    recorder.executions
                ),
                "expected_faults_seen": dict(
                    recorder.expected_faults
                ),
            }
        )
        return sample

    # ------------------------------------------------------------------
    # Workloads

    def workload_malformed_frame(rel: float) -> None:
        nonlocal current_stage
        current_stage = "workload:malformed_frame"
        sock = None
        response = None
        valid_response = None
        try:
            sock = local_ipc.connect_unix_socket(
                main_socket, timeout_s=2.0
            )
            local_ipc.send_frame(sock, b"{", timeout_s=2.0)
            response = local_ipc.recv_json_frame(
                sock,
                max_frame_bytes=MAX_FRAME_BYTES,
                timeout_s=2.0,
                max_depth=32,
            )
            valid_message_id = (
                f"malformed-reuse-{state['loop_iterations']}"
            )
            valid_body = local_ipc.encode_json_payload(
                {
                    "version": 1,
                    "message_id": valid_message_id,
                    "method": "list_tools",
                },
                max_bytes=MAX_FRAME_BYTES,
            )
            local_ipc.send_frame(
                sock, valid_body, timeout_s=2.0
            )
            valid_response = local_ipc.recv_json_frame(
                sock,
                max_frame_bytes=MAX_FRAME_BYTES,
                timeout_s=2.0,
                max_depth=32,
            )
        finally:
            if sock is not None:
                sock.close()
        check(
            isinstance(response, dict)
            and response.get("ok") is False
            and isinstance(response.get("error"), dict)
            and response["error"].get("code") == "MALFORMED_JSON",
            "malformed_frame.expected_error",
            f"response={response!r}",
        )
        check(
            isinstance(valid_response, dict)
            and valid_response.get("ok") is True
            and valid_response.get("message_id") == valid_message_id
            and isinstance(valid_response.get("result"), list),
            "malformed_frame.same_connection_reuse",
            f"response={valid_response!r}",
        )
        recorder.expect_fault("ipc_malformed_json")
        recorder.mark_workload(
            "malformed_frame", rel_time=rel
        )

    def workload_contention(rel: float) -> None:
        nonlocal current_stage
        current_stage = "workload:contention"
        state["cycle_seq"] += 1
        seq = state["cycle_seq"]
        value = next_value()
        operation = "soak-contention-op"
        call = f"contention-{seq}"
        arguments = {"value": value}
        recorder.expect_execution("soak.echo", value)
        barrier = threading.Barrier(2)
        responses: list[Any] = [None, None]
        errors: list[str] = []

        def racer(index: int) -> None:
            core: SyntheticCore | None = None
            try:
                core = SyntheticCore(
                    str(main_socket),
                    max_frame_bytes=MAX_FRAME_BYTES,
                    request_timeout_s=4.0,
                )
                barrier.wait(timeout=3.0)
                responses[index] = core.submit_task(
                    operation,
                    call,
                    "soak.echo",
                    arguments,
                    timeout_s=3.0,
                )
            except BaseException as exc:  # pragma: no cover - surfaced below
                errors.append(f"{index}:{type(exc).__name__}:{exc}")
            finally:
                if core is not None:
                    core.close()

        threads = [
            threading.Thread(target=racer, args=(0,)),
            threading.Thread(target=racer, args=(1,)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5.0)
            check(
                not thread.is_alive(),
                "contention.racer_joined",
            )
        check(
            not errors,
            "contention.racer_no_errors",
            f"errors={errors}",
        )
        for index, response in enumerate(responses):
            check(
                isinstance(response, dict)
                and response.get("ok") is True
                and isinstance(response.get("result"), dict)
                and response["result"].get("accepted") is True,
                "contention.concurrent_submit_accepted",
                f"index={index} response={response!r}",
            )
        with batch_core(str(main_socket)) as reconcile_core:
            settled = wait_terminal(
                reconcile_core, operation, call, timeout=5.0
            )
            view = settled["result"]
            result = _view_receipt_result(view)
            check(
                (
                    view.get("state"),
                    view.get("status"),
                    view.get("code"),
                )
                == ("terminal", "ok", "OK")
                and isinstance(result, dict)
                and result.get("value") == value
                and isinstance(result.get("execution"), int)
                and result["execution"] >= 1,
                "contention.single_terminal_result",
                f"view={view!r}",
            )
            check(
                recorder.execution_count("soak.echo", value) == 1,
                "contention.executed_exactly_once",
                f"value={value} count="
                f"{recorder.execution_count('soak.echo', value)}",
            )
            conflict = reconcile_core.submit_task(
                operation,
                call,
                "soak.echo",
                {"value": value + 1_000_007},
            )
            check(
                conflict.get("ok") is True
                and conflict["result"].get("accepted") is False
                and conflict["result"].get("state") == "rejected"
                and conflict["result"].get("code") == "REQUEST_CONFLICT"
                and conflict["result"].get("evidence") == "none"
                and conflict["result"].get("receipt") is None,
                "contention.wrong_arguments_conflict",
                f"conflict={conflict!r}",
            )
            after_conflict = reconcile_core.query_task(
                operation, call
            )
            check(
                after_conflict.get("ok") is True
                and after_conflict["result"].get("state")
                == "terminal"
                and after_conflict["result"].get("receipt")
                == view.get("receipt"),
                "contention.same_connection_reuse_after_conflict",
                f"query={after_conflict!r}",
            )
        recorder.expect_fault("same_key_conflict")
        recorder.mark_workload("contention", rel_time=rel)

    def workload_lost_reply(rel: float) -> None:
        nonlocal current_stage
        current_stage = "workload:lost_reply"
        value = next_value()
        operation = "soak-lost-op"
        call = f"lost-{state['cycle_seq']}"
        arguments = {"value": value}
        recorder.expect_execution("soak.echo", value)
        sock = None
        try:
            sock = local_ipc.connect_unix_socket(
                main_socket, timeout_s=2.0
            )
            body = local_ipc.encode_json_payload(
                {
                    "version": 1,
                    "message_id": f"lost-msg-{state['cycle_seq']}",
                    "method": "submit_task",
                    "operation": operation,
                    "tool_call_id": call,
                    "tool_id": "soak.echo",
                    "arguments": arguments,
                },
                max_bytes=MAX_FRAME_BYTES,
            )
            local_ipc.send_frame(sock, body, timeout_s=2.0)
        finally:
            if sock is not None:
                sock.close()
        query_core = open_core(str(main_socket))
        try:
            settled = wait_terminal(
                query_core, operation, call, timeout=5.0
            )
            view = settled["result"]
            result = _view_receipt_result(view)
            check(
                (
                    view.get("state"),
                    view.get("status"),
                    view.get("code"),
                )
                == ("terminal", "ok", "OK")
                and isinstance(result, dict)
                and result.get("value") == value
                and isinstance(result.get("execution"), int)
                and result["execution"] >= 1,
                "lost_reply.read_only_requery_recovers",
                f"view={view!r}",
            )
            second = query_core.query_task(operation, call)
            check(
                second.get("ok") is True
                and second["result"].get("receipt")
                == view.get("receipt"),
                "lost_reply.repeated_query_same_summary",
            )
        finally:
            close_core(query_core)
        check(
            recorder.execution_count("soak.echo", value) == 1,
            "lost_reply.no_replay_on_requery",
            f"value={value}",
        )
        recorder.expect_fault("lost_reply_requeried")
        recorder.mark_workload("lost_reply", rel_time=rel)

    def workload_auth(rel: float) -> None:
        nonlocal current_stage
        current_stage = "workload:auth"
        seq = state["auth_seq"]
        state["auth_seq"] += 1
        modes = (
            ("revoke", "expire")
            if seq == 0
            else (("revoke" if seq % 2 == 0 else "expire"),)
        )
        operation = "soak-auth-op"
        for mode in modes:
            current_stage = f"workload:auth_{mode}"
            value = next_value()
            call = f"auth-{mode}-{seq}"
            recorder.expect_execution("soak.auth_hold", value)
            recorder.event(("auth-start", value), reset=True)
            recorder.event(("auth-finish", value), reset=True)
            grant = manager_auth.issue_task_authorization(
                AUTH,
                name=f"{mode}-{seq}",
                expires_in_s=5.0 if mode == "expire" else None,
            )
            recorder.observe_peak(
                "active_grants",
                manager_auth.stats().active_grants,
            )
            service_auth.set_host_binding(
                CoreHostBinding("soak-auth", grant)
            )
            auth_core = open_core(str(auth_socket))
            try:
                submitted = auth_core.submit_task(
                    operation,
                    call,
                    "soak.auth_hold",
                    {"value": value},
                )
                check(
                    submitted.get("ok") is True
                    and submitted["result"].get("accepted") is True,
                    "auth.submit_accepted",
                    f"mode={mode} response={submitted!r}",
                )
                auth_start_key = ("auth-start", value)
                start_deadline = time.monotonic() + 4.0
                while not recorder.event(auth_start_key).is_set():
                    if time.monotonic() >= start_deadline:
                        raise _AcceptanceFailure(
                            "auth handler did not start: "
                            f"mode={mode} value={value}"
                        )
                    progress = auth_core.query_task(
                        operation, call, timeout_s=2.5
                    )
                    progress_view = progress.get("result", {})
                    check(
                        progress.get("ok") is True
                        and progress_view.get("state")
                        in ("queued", "running"),
                        "auth.start_progress_query",
                        f"mode={mode} response={progress!r}",
                    )
                    time.sleep(0.01)
                check(
                    recorder.event(auth_start_key).is_set(),
                    "auth.handler_started",
                    f"mode={mode} value={value}",
                )
                if mode == "revoke":
                    receipt = manager_auth.revoke_task_authorization(
                        grant
                    )
                    check(
                        (
                            receipt.code,
                            receipt.canceled_running,
                        )
                        == ("REVOKED", 1),
                        "auth.revoke_cancels_running",
                        f"receipt={receipt.to_dict()}",
                    )
                else:
                    clock.advance(5.0)
                    maintained = manager_auth.maintain()
                    check(
                        maintained.expired_grants >= 1,
                        "auth.expiry_maintained",
                        f"stats={maintained.to_dict()}",
                    )
                query = auth_core.query_task(operation, call)
                query_view = query.get("result", {})
                check(
                    query.get("ok") is True
                    and (
                        query_view.get("state"),
                        query_view.get("code"),
                        query_view.get("evidence"),
                        query_view.get("receipt"),
                        query_view.get("tool_id"),
                        query_view.get("result_available"),
                    )
                    == (
                        "denied",
                        "PERMISSION_DENIED",
                        "none",
                        None,
                        None,
                        False,
                    ),
                    "auth.revoked_or_expired_query_denied",
                    f"mode={mode} query={query!r}",
                )
                cancelled = auth_core.cancel_task(operation, call)
                cancel_view = cancelled.get("result", {})
                check(
                    cancelled.get("ok") is True
                    and (
                        cancel_view.get("state"),
                        cancel_view.get("code"),
                        cancel_view.get("evidence"),
                        cancel_view.get("receipt"),
                    )
                    == (
                        "denied",
                        "PERMISSION_DENIED",
                        "none",
                        None,
                    ),
                    "auth.revoked_or_expired_cancel_denied",
                    f"mode={mode} cancel={cancelled!r}",
                )
            finally:
                close_core(auth_core)
            check(
                recorder.wait_event(
                    ("auth-finish", value), 4.0
                ),
                "auth.handler_cancelled",
                f"mode={mode} value={value}",
            )
            check(
                recorder.execution_count("soak.auth_hold", value)
                == 1,
                "auth.single_execution",
                f"mode={mode} value={value}",
            )
            service_auth.set_host_binding(
                CoreHostBinding("soak-auth", AUTH)
            )
            raw_core = open_core(str(auth_socket))
            try:
                raw_query = raw_core.query_task(operation, call)
                raw_view = raw_query.get("result", {})
                check(
                    raw_query.get("ok") is True
                    and (
                        raw_view.get("state"),
                        raw_view.get("code"),
                        raw_view.get("evidence"),
                        raw_view.get("receipt"),
                        raw_view.get("tool_id"),
                        raw_view.get("result_available"),
                    )
                    == (
                        "denied",
                        "PERMISSION_DENIED",
                        "none",
                        None,
                        None,
                        False,
                    ),
                    "auth.raw_switch_cannot_query_managed",
                    f"mode={mode} query={raw_query!r}",
                )
                raw_cancel = raw_core.cancel_task(operation, call)
                raw_cancel_view = raw_cancel.get("result", {})
                check(
                    raw_cancel.get("ok") is True
                    and (
                        raw_cancel_view.get("state"),
                        raw_cancel_view.get("code"),
                        raw_cancel_view.get("evidence"),
                        raw_cancel_view.get("receipt"),
                    )
                    == (
                        "denied",
                        "PERMISSION_DENIED",
                        "none",
                        None,
                    ),
                    "auth.raw_switch_cannot_cancel_managed",
                    f"mode={mode} cancel={raw_cancel!r}",
                )
            finally:
                close_core(raw_core)
            wait_manager_idle(manager_auth, f"auth:{mode}")
            recorder.discard_events(
                [
                    ("auth-start", value),
                    ("auth-finish", value),
                ]
            )
            recorder.expect_fault(
                f"auth_{'revoked' if mode == 'revoke' else 'expired'}_denied"
            )
            recorder.expect_fault("auth_switch_denied")
            recorder.mark_workload(
                f"auth_{mode}", rel_time=rel
            )

    def _workload_queue_round(
        queue_core: SyntheticCore, rel: float
    ) -> None:
        nonlocal current_stage
        current_stage = "workload:queue_capacity"
        state["queue_seq"] += 1
        seq = state["queue_seq"]
        operation = "soak-queue-op"
        values = [next_value() for _ in range(6)]
        overflow_value = next_value()
        for index in range(2):
            recorder.expect_execution("soak.hold", values[index])
        event_keys: list[tuple[str, int]] = []
        for value in values:
            for kind in ("hold-start", "hold-finish"):
                key = (kind, value)
                recorder.event(key, reset=True)
                event_keys.append(key)
        before_exec = recorder.executions["soak.hold"]
        for index, value in enumerate(values):
            call = f"queue-{seq}-{index}"
            response = queue_core.submit_task(
                operation,
                call,
                "soak.hold",
                {"value": value},
            )
            check(
                response.get("ok") is True
                and response["result"].get("accepted") is True,
                "queue.fill_accepted",
                f"index={index} response={response!r}",
            )
        start_deadline = time.monotonic() + 4.0
        while not all(
            recorder.event(("hold-start", value)).is_set()
            for value in values[:2]
        ):
            if time.monotonic() >= start_deadline:
                raise _AcceptanceFailure(
                    "queue handlers did not start for "
                    f"values={values[:2]}"
                )
            progress = queue_core.query_task(
                operation, f"queue-{seq}-0", timeout_s=2.5
            )
            progress_view = progress.get("result", {})
            check(
                progress.get("ok") is True
                and progress_view.get("state") in ("queued", "running"),
                "queue.start_progress_query",
                f"response={progress!r}",
            )
            time.sleep(0.01)
        for value in values[:2]:
            check(
                recorder.event(("hold-start", value)).is_set(),
                "queue.running_handlers_started",
                f"value={value}",
            )
        queue_stats = manager_main.stats()
        recorder.observe_peak(
            "queued_tasks", queue_stats.queued_tasks
        )
        recorder.observe_peak(
            "running_tasks", queue_stats.running_tasks
        )
        recorder.observe_peak(
            "active_dispatches", queue_stats.active_dispatches
        )
        check(
            recorder.executions["soak.hold"] - before_exec == 2,
            "queue.exactly_two_running",
            f"delta={recorder.executions['soak.hold'] - before_exec}",
        )
        overflow_call = f"queue-{seq}-overflow"
        overflow = queue_core.submit_task(
            operation,
            overflow_call,
            "soak.hold",
            {"value": overflow_value},
        )
        check(
            overflow.get("ok") is True
            and overflow["result"].get("accepted") is False
            and overflow["result"].get("state") == "rejected"
            and overflow["result"].get("code") == "QUEUE_FULL"
            and overflow["result"].get("evidence") == "none"
            and overflow["result"].get("receipt") is None,
            "queue.overflow_rejected",
            f"overflow={overflow!r}",
        )
        overflow_query = queue_core.query_task(
            operation, overflow_call
        )
        check(
            overflow_query.get("ok") is True
            and overflow_query["result"].get("state") == "not_found"
            and overflow_query["result"].get("evidence") == "none",
            "queue.overflow_not_executed",
            f"query={overflow_query!r}",
        )
        recorder.expect_fault("queue_full")
        # Cancel queued tasks first while the concurrency slots are still
        # occupied by the two blocked running handlers, then cancel running
        # tasks.  This deterministically verifies queued work never starts.
        for index in (2, 3, 4, 5, 0, 1):
            call = f"queue-{seq}-{index}"
            cancel_response = queue_core.cancel_task(
                operation, call
            )
            check(
                cancel_response.get("ok") is True,
                "queue.cancel_envelope_ok",
                f"call={call}",
            )
        for index in range(6):
            call = f"queue-{seq}-{index}"
            settled = wait_terminal(
                queue_core, operation, call, timeout=5.0
            )
            view = settled["result"]
            check(
                (
                    view.get("state"),
                    view.get("code"),
                    _view_receipt_result(view),
                )
                == ("terminal", "CANCELLED", None),
                "queue.cancel_terminal",
                f"call={call} view={view!r}",
            )
        for value in values[:2]:
            check(
                recorder.wait_event(("hold-finish", value), 4.0),
                "queue.running_handlers_finished",
                f"value={value}",
            )
        wait_manager_idle(manager_main, "main:after_queue")
        check(
            recorder.executions["soak.hold"] - before_exec == 2,
            "queue.no_queued_or_overflow_execution",
            f"delta={recorder.executions['soak.hold'] - before_exec}",
        )
        for index, value in enumerate(values):
            expected = 1 if index < 2 else 0
            check(
                recorder.execution_count("soak.hold", value)
                == expected,
                "queue.requested_execution_count",
                f"value={value} expected={expected}",
            )
        check(
            recorder.execution_count("soak.hold", overflow_value)
            == 0,
            "queue.overflow_zero_execution",
        )
        recorder.discard_events(event_keys)
        recorder.mark_workload(
            "queue_capacity", rel_time=rel
        )

    def workload_queue(rel: float) -> None:
        wait_manager_idle(manager_main, "main:before_queue")
        with batch_core(str(main_socket)) as queue_core:
            _workload_queue_round(queue_core, rel)

    def _sqlite_recovery_failure_diagnostic(
        *,
        seq: int,
        value: int,
        operation: str,
        call: str,
        sqlite_phase: str,
        settled: Any,
        recovered: Any,
        lock_release: dict[str, Any],
        recovery_elapsed: float,
        since_lock_close: float | None,
    ) -> dict[str, Any]:
        """Sanitized failure context without paths/IDs/credentials."""
        if isinstance(settled, dict):
            query_envelope: dict[str, Any] = {
                "ok": settled.get("ok"),
                "error_code": settled.get("error_code"),
                "error_message": settled.get("error_message"),
                "view": _project_query_view(settled.get("result")),
            }
        else:
            query_envelope = {
                "ok": None,
                "view": _project_query_view(None),
            }
        if isinstance(recovered, dict):
            recovered_projection: dict[str, Any] = {
                "ok": recovered.get("ok"),
            }
            recovered_view = recovered.get("result")
            if isinstance(recovered_view, dict):
                recovered_projection["result"] = {
                    key: recovered_view.get(key)
                    for key in (
                        "accepted",
                        "state",
                        "status",
                        "code",
                        "evidence",
                        "receipt",
                        "tool_id",
                    )
                    if key in recovered_view
                }
        else:
            recovered_projection = {"ok": None}
        execution: dict[str, Any] = {
            "expected_total": recorder.expected_executions.get(
                "soak.sqlite"
            ),
            "actual_total": recorder.executions.get("soak.sqlite"),
            "actual_this_value": recorder.execution_count(
                "soak.sqlite", value
            ),
            "faults": {
                key: recorder.expected_faults.get(key, 0)
                for key in (
                    "sqlite_unavailable_submit",
                    "sqlite_unavailable_query",
                )
            },
            "workload_sqlite_fault_count": recorder.workload_counts.get(
                "sqlite_fault", 0
            ),
        }
        runtime_diagnostic = (
            runtime_sql.domain_failure_diagnostic()
            if runtime_sql is not None
            else None
        )
        runtime_snapshot: dict[str, Any] = {
            "domain_failure": runtime_diagnostic,
        }
        if runtime_sql is not None:
            try:
                stats = runtime_sql.retention_stats()
            except Exception as exc:
                runtime_snapshot["stats_error_type"] = type(
                    exc
                ).__name__
            else:
                runtime_snapshot["reliable"] = {
                    key: stats.get(key)
                    for key in (
                        "reliable_history_enabled",
                        "reliable_claims_total",
                        "reliable_claim_existing_total",
                        "reliable_claim_conflicts_total",
                        "reliable_finishes_total",
                        "reliable_finish_failures_total",
                        "cold_spilled_requests_total",
                        "cold_spill_failures_total",
                    )
                    if key in stats
                }
                runtime_snapshot["cached_requests"] = stats.get(
                    "cached_requests"
                )
        manager_snapshot: dict[str, Any] = {
            "last_query_diagnostic": (
                manager_sql.last_query_diagnostic()
                if manager_sql is not None
                else None
            ),
            "task_record": None,
        }
        if manager_sql is not None:
            try:
                stats_obj = manager_sql.stats()
                stats_dict = stats_obj.to_dict()
            except Exception as exc:
                manager_snapshot["stats_error_type"] = type(
                    exc
                ).__name__
            else:
                manager_snapshot["stats"] = {
                    key: stats_dict.get(key)
                    for key in (
                        "queued_tasks",
                        "running_tasks",
                        "active_dispatches",
                        "cleaning_tasks",
                        "tracked_tasks",
                        "active_grants",
                        "sealed_tasks",
                        "sealed_tasks_total",
                        "reaped_terminal_tasks",
                        "reclaimed_terminal_tasks",
                        "cold_spilled_tasks_total",
                        "cold_spill_failures_total",
                    )
                    if key in stats_dict
                }
            request_id = derive_core_request_id(
                "soak-sql", operation, call
            )
            cond = getattr(manager_sql, "_cond", None)
            acquired = False
            if cond is not None:
                try:
                    acquired = bool(cond.acquire(blocking=False))
                except Exception:
                    acquired = False
            if acquired:
                try:
                    tasks = getattr(manager_sql, "_tasks", {})
                    record = tasks.get(request_id)
                    if record is None:
                        manager_snapshot["task_record"] = {
                            "present": False
                        }
                    else:
                        receipt = getattr(record, "receipt", None)
                        result = (
                            getattr(receipt, "result", None)
                            if receipt is not None
                            else None
                        )
                        if result is None or isinstance(
                            result,
                            (dict, list, int, float, bool, str),
                        ):
                            projected_result = result
                        else:
                            projected_result = (
                                f"<{type(result).__name__}>"
                            )
                        worker_exited = getattr(
                            record, "worker_exited", None
                        )
                        manager_snapshot["task_record"] = {
                            "present": True,
                            "state": getattr(record, "state", None),
                            "reclaimed": getattr(
                                record, "reclaimed", None
                            ),
                            "cleaned": getattr(
                                record, "cleaned", None
                            ),
                            "receipt_present": receipt is not None,
                            "receipt_status": (
                                getattr(receipt, "status", None)
                                if receipt is not None
                                else None
                            ),
                            "receipt_code": (
                                getattr(receipt, "code", None)
                                if receipt is not None
                                else None
                            ),
                            "receipt_result": projected_result,
                            "worker_started": getattr(
                                record, "worker_started", None
                            ),
                            "worker_done": getattr(
                                record, "worker_done", None
                            ),
                            "worker_exited_set": (
                                worker_exited.is_set()
                                if worker_exited is not None
                                else None
                            ),
                        }
                    manager_snapshot["tracked_task_count"] = len(tasks)
                finally:
                    cond.release()
            else:
                manager_snapshot["task_record"] = {
                    "present": None,
                    "lock_acquired": False,
                }
        return {
            "cycle_seq": seq,
            "stage": current_stage,
            "sqlite_phase": sqlite_phase,
            "retention_profile": args.retention_profile,
            "lock": {
                "release": dict(lock_release),
                "lock_closed_seen": since_lock_close is not None,
                "since_lock_close_s": (
                    round(since_lock_close, 6)
                    if since_lock_close is not None
                    else None
                ),
                "recovery_elapsed_s": round(
                    recovery_elapsed, 6
                ),
            },
            "query": query_envelope,
            "recovery_submit": recovered_projection,
            "execution": execution,
            "domain_check": {
                "runtime_failure": runtime_diagnostic,
                "manager_query": (
                    manager_sql.last_query_diagnostic()
                    if manager_sql is not None
                    else None
                ),
            },
            "runtime": runtime_snapshot,
            "manager_sql": manager_snapshot,
            "sqlite": {
                "host_probe": _sqlite_failure_probe(sqlite_db),
                "cold_probe": _sqlite_failure_probe(
                    cold_history_db
                ),
            },
        }

    def _workload_sqlite_round(
        sqlite_core: SyntheticCore, rel: float
    ) -> None:
        nonlocal current_stage, sql_lock_conn
        current_stage = "workload:sqlite_fault"
        state["sqlite_seq"] += 1
        seq = state["sqlite_seq"]
        value = next_value()
        call = f"sql-{seq}"
        operation = "soak-sql-op"
        recorder.expect_execution("soak.sqlite", value)
        before_exec = recorder.executions["soak.sqlite"]
        lock_closed_mono: float | None = None
        lock_release: dict[str, Any] = {
            "rollback_ok": None,
            "close_ok": None,
            "rollback_error_type": None,
            "close_error_type": None,
        }
        sqlite_phase = "fault_setup"
        sql_lock_conn = sqlite3.connect(
            str(sqlite_db), timeout=0.05
        )
        try:
            sql_lock_conn.execute("BEGIN EXCLUSIVE")
            failed_submit = sqlite_core.submit_task(
                operation,
                call,
                "soak.sqlite",
                {"value": value},
            )
            check(
                failed_submit.get("ok") is True
                and (
                    failed_submit["result"].get("accepted"),
                    failed_submit["result"].get("state"),
                    failed_submit["result"].get("code"),
                    failed_submit["result"].get("evidence"),
                    failed_submit["result"].get("receipt"),
                    failed_submit["result"].get("tool_id"),
                )
                == (
                    False,
                    "storage_error",
                    "STORAGE_UNAVAILABLE",
                    "none",
                    None,
                    None,
                ),
                "sqlite.fault_submit_storage_error",
                f"response={failed_submit!r}",
            )
            recorder.expect_fault("sqlite_unavailable_submit")
            failed_query = sqlite_core.query_task(
                operation, "setup"
            )
            check(
                failed_query.get("ok") is True
                and (
                    failed_query["result"].get("state"),
                    failed_query["result"].get("code"),
                    failed_query["result"].get("evidence"),
                    failed_query["result"].get("receipt"),
                    failed_query["result"].get("tool_id"),
                )
                == (
                    "storage_error",
                    "STORAGE_UNAVAILABLE",
                    "none",
                    None,
                    None,
                ),
                "sqlite.fault_query_storage_error",
                f"response={failed_query!r}",
            )
            recorder.expect_fault("sqlite_unavailable_query")
            check(
                recorder.executions["soak.sqlite"]
                == before_exec,
                "sqlite.fault_zero_execution",
                f"before={before_exec} "
                f"after={recorder.executions['soak.sqlite']}",
            )
        finally:
            conn = sql_lock_conn
            sql_lock_conn = None
            if conn is not None:
                try:
                    conn.rollback()
                    lock_release["rollback_ok"] = True
                except sqlite3.Error as exc:
                    lock_release["rollback_ok"] = False
                    lock_release["rollback_error_type"] = type(
                        exc
                    ).__name__
                try:
                    conn.close()
                    lock_release["close_ok"] = True
                except sqlite3.Error as exc:
                    lock_release["close_ok"] = False
                    lock_release["close_error_type"] = type(
                        exc
                    ).__name__
            lock_closed_mono = time.monotonic()
        release_ok = _sqlite_lock_release_ok(lock_release)
        check(
            release_ok,
            "sqlite.lock_release_ok",
            f"cycle_seq={seq} lock_release={lock_release!r}",
        )
        sqlite_phase = "recovery_submit"
        recovery_started = time.monotonic()
        recovered = sqlite_core.submit_task(
            operation,
            call,
            "soak.sqlite",
            {"value": value},
        )
        recovery_elapsed = time.monotonic() - recovery_started
        recovered_result = (
            recovered.get("result")
            if isinstance(recovered, dict)
            else None
        )
        recovery_ok = (
            isinstance(recovered, dict)
            and recovered.get("ok") is True
            and isinstance(recovered_result, dict)
            and recovered_result.get("accepted") is True
        )
        recovery_detail = (
            f"response={_project_query_view(recovered_result)!r}"
        )
        if not recovery_ok:
            context = _sqlite_recovery_failure_diagnostic(
                seq=seq,
                value=value,
                operation=operation,
                call=call,
                sqlite_phase=sqlite_phase,
                settled=None,
                recovered=recovered,
                lock_release=lock_release,
                recovery_elapsed=recovery_elapsed,
                since_lock_close=(
                    recovery_started - lock_closed_mono
                    if lock_closed_mono is not None
                    else None
                ),
            )
            diagnostic = {
                "cycle_seq": seq,
                "stage": context["stage"],
                "sqlite_phase": context["sqlite_phase"],
                "recovery_elapsed_s": round(
                    recovery_elapsed, 6
                ),
                "since_lock_close_s": (
                    round(
                        recovery_started - lock_closed_mono,
                        6,
                    )
                    if lock_closed_mono is not None
                    else None
                ),
                "lock_release": dict(lock_release),
                "recovery_submit": context["recovery_submit"],
                "execution": context["execution"],
                "domain_check": context["domain_check"],
                "runtime": context["runtime"],
                "manager_sql": context["manager_sql"],
                "probe": context["sqlite"]["host_probe"],
            }
            # Diagnostic-only second read-only probe after a short delay; no
            # submit retry and no change to submit timeout/behavior.
            time.sleep(0.05)
            diagnostic["probe_after_50ms"] = _sqlite_failure_probe(
                sqlite_db
            )
            recovery_detail = (
                f"{recovery_detail} "
                f"diagnostic={json.dumps(diagnostic, sort_keys=True, ensure_ascii=False)}"
            )
        check(
            recovery_ok,
            "sqlite.recovery_submit_accepted",
            recovery_detail,
        )
        sqlite_phase = "recovery_query_terminal"
        settled = wait_terminal(
            sqlite_core, operation, call, timeout=5.0
        )
        view = (
            settled.get("result")
            if isinstance(settled, dict)
            else None
        )
        terminal_result = _view_receipt_result(view)
        terminal_ok = bool(
            isinstance(view, dict)
            and (
                view.get("state"),
                view.get("status"),
                view.get("code"),
                terminal_result,
            )
            == ("terminal", "ok", "OK", {"value": value})
        )
        if terminal_ok:
            check(True, "sqlite.recovery_terminal_result")
        else:
            diagnostic = _sqlite_recovery_failure_diagnostic(
                seq=seq,
                value=value,
                operation=operation,
                call=call,
                sqlite_phase=sqlite_phase,
                settled=settled,
                recovered=recovered,
                lock_release=lock_release,
                recovery_elapsed=recovery_elapsed,
                since_lock_close=(
                    recovery_started - lock_closed_mono
                    if lock_closed_mono is not None
                    else None
                ),
            )
            check(
                False,
                "sqlite.recovery_terminal_result",
                f"view={_project_query_view(view)!r} "
                "diagnostic="
                f"{json.dumps(diagnostic, sort_keys=True, ensure_ascii=False)}",
            )
        sqlite_phase = "recovery_unmanaged_persistent_summary"
        baseline_query = sqlite_core.query_task(
            operation, "setup"
        )
        baseline_view = (
            baseline_query.get("result")
            if isinstance(baseline_query, dict)
            else None
        )
        if not isinstance(baseline_view, dict):
            baseline_view = {}
        baseline_ok = bool(
            isinstance(baseline_query, dict)
            and baseline_query.get("ok") is True
            and (
                baseline_view.get("state"),
                baseline_view.get("status"),
                baseline_view.get("code"),
                baseline_view.get("evidence"),
                baseline_view.get("receipt"),
                baseline_view.get("tool_id"),
                baseline_view.get("result_available"),
            )
            == (
                "terminal",
                "ok",
                "OK",
                "persistent",
                None,
                "soak.sqlite",
                False,
            )
        )
        if baseline_ok:
            check(
                True,
                "sqlite.recovery_unmanaged_persistent_summary",
            )
        else:
            diagnostic = _sqlite_recovery_failure_diagnostic(
                seq=seq,
                value=value,
                operation=operation,
                call=call,
                sqlite_phase=sqlite_phase,
                settled=baseline_query,
                recovered=recovered,
                lock_release=lock_release,
                recovery_elapsed=recovery_elapsed,
                since_lock_close=(
                    recovery_started - lock_closed_mono
                    if lock_closed_mono is not None
                    else None
                ),
            )
            check(
                False,
                "sqlite.recovery_unmanaged_persistent_summary",
                f"query={_project_query_view(baseline_view)!r} "
                "diagnostic="
                f"{json.dumps(diagnostic, sort_keys=True, ensure_ascii=False)}",
            )
        sqlite_phase = "recovery_executed_once"
        check(
            recorder.execution_count("soak.sqlite", value) == 1,
            "sqlite.recovery_executed_once",
            f"value={value} stage={current_stage} "
            f"phase={sqlite_phase} "
            f"expected={recorder.expected_executions.get('soak.sqlite')} "
            f"actual={recorder.executions.get('soak.sqlite')} "
            f"this_value={recorder.execution_count('soak.sqlite', value)} "
            "domain="
            f"{(runtime_sql.domain_failure_diagnostic() if runtime_sql is not None else None)!r} "
            "manager_query="
            f"{(manager_sql.last_query_diagnostic() if manager_sql is not None else None)!r}",
        )
        wait_manager_idle(manager_sql, "sqlite:after_cycle")
        recorder.mark_workload(
            "sqlite_fault", rel_time=rel
        )

    def workload_sqlite(rel: float) -> None:
        with batch_core(str(sqlite_socket)) as sqlite_core:
            _workload_sqlite_round(sqlite_core, rel)

    def _workload_process_round(
        process_core: SyntheticCore, rel: float
    ) -> None:
        nonlocal current_stage
        state["process_seq"] += 1
        seq = state["process_seq"]
        operation = "soak-proc-op"
        lines = trace_lines()

        # normal success
        current_stage = "workload:process_normal"
        value = next_value()
        call = f"proc-normal-{seq}"
        recorder.expect_process("normal")
        response = process_core.submit_task(
            operation,
            call,
            "soak.proc",
            {"mode": "normal", "value": value},
        )
        check(
            response.get("ok") is True
            and response["result"].get("accepted") is True,
            "process.normal_accepted",
            f"response={response!r}",
        )
        settled = wait_terminal(
            process_core, operation, call, timeout=6.0
        )
        view = settled["result"]
        check(
            (
                view.get("state"),
                view.get("status"),
                view.get("code"),
                _view_receipt_result(view),
            )
            == (
                "terminal",
                "ok",
                "OK",
                {"mode": "normal", "value": value},
            ),
            "process.normal_result",
            f"view={view!r}",
        )
        lines = wait_trace_count(len(lines) + 1)
        check(
            lines[-1][1] == "normal",
            "process.normal_trace",
            f"lines={lines}",
        )
        normal_child = recorder.register_process_child(
            lines[-1][0], lines[-1][1]
        )
        wait_pid_reaped(normal_child["pid"])
        wait_executor_idle()
        wait_manager_idle(manager_main, "main:process_normal")
        recorder.mark_process_child_reaped(
            normal_child, rel_now()
        )
        recorder.mark_workload("process_normal", rel_time=rel)

        # hold ignoring SIGTERM, then cancel/force-kill
        current_stage = "workload:process_cancel"
        value = next_value()
        call = f"proc-hold-{seq}"
        recorder.expect_process("hold_ignore_term")
        prev_count = len(lines)
        response = process_core.submit_task(
            operation,
            call,
            "soak.proc",
            {"mode": "hold_ignore_term", "value": value},
        )
        check(
            response.get("ok") is True
            and response["result"].get("accepted") is True,
            "process.hold_accepted",
            f"response={response!r}",
        )
        trace_deadline = time.monotonic() + 6.0
        while True:
            tracked_lines = trace_lines()
            if len(tracked_lines) > prev_count + 1:
                raise _AcceptanceFailure(
                    "process trace exceeded expected while waiting "
                    f"for hold child: {tracked_lines}"
                )
            if len(tracked_lines) == prev_count + 1:
                lines = tracked_lines
                break
            if time.monotonic() >= trace_deadline:
                raise _AcceptanceFailure(
                    "process trace did not reach hold readiness: "
                    f"{tracked_lines} "
                    f"invalid={_invalid_trace_lines(process_log)}"
                )
            # Keep the per-batch connection active while a slower child is
            # starting; this exercises in-batch reuse without idling past the
            # service's bounded frame timeout.
            progress = process_core.query_task(
                operation, call, timeout_s=2.5
            )
            progress_view = progress.get("result", {})
            check(
                progress.get("ok") is True
                and progress_view.get("state")
                in ("queued", "running"),
                "process.hold_progress_query",
                f"response={progress!r}",
            )
            time.sleep(0.01)
        check(
            lines[-1][1] == "hold_ignore_term",
            "process.hold_trace_ready",
            f"lines={lines}",
        )
        assert executor is not None
        live_stats = executor.stats()
        recorder.observe_peak("live_children", live_stats.live_children)
        recorder.observe_peak("active_dispatches", live_stats.active)
        hold_child = recorder.register_process_child(
            lines[-1][0], lines[-1][1]
        )
        hold_pid = hold_child["pid"]
        cancelled = process_core.cancel_task(operation, call)
        check(
            cancelled.get("ok") is True,
            "process.hold_cancel_envelope_ok",
        )
        settled = wait_terminal(
            process_core, operation, call, timeout=6.0
        )
        view = settled["result"]
        check(
            (
                view.get("state"),
                view.get("code"),
                _view_receipt_result(view),
            )
            == ("terminal", "CANCELLED", None),
            "process.hold_cancelled",
            f"view={view!r}",
        )
        check(
            len(trace_lines()) == prev_count + 1,
            "process.hold_no_reexecution",
        )
        wait_pid_reaped(hold_pid)
        wait_executor_idle()
        wait_manager_idle(manager_main, "main:process_cancel")
        recorder.mark_process_child_reaped(
            hold_child, rel_now()
        )
        recorder.expect_fault("process_cancel")
        recorder.mark_workload("process_cancel", rel_time=rel)

        # crash yields terminal unknown and no replay on duplicate submit
        current_stage = "workload:process_crash"
        value = next_value()
        call = f"proc-crash-{seq}"
        recorder.expect_process("crash")
        prev_count = len(trace_lines())
        arguments = {"mode": "crash", "value": value}
        response = process_core.submit_task(
            operation, call, "soak.proc", arguments
        )
        check(
            response.get("ok") is True
            and response["result"].get("accepted") is True,
            "process.crash_accepted",
            f"response={response!r}",
        )
        settled = wait_terminal(
            process_core, operation, call, timeout=6.0
        )
        view = settled["result"]
        check(
            (
                view.get("state"),
                view.get("status"),
                view.get("code"),
                _view_receipt_result(view),
            )
            == ("terminal", "unknown", "OUTCOME_UNKNOWN", None),
            "process.crash_unknown",
            f"view={view!r}",
        )
        lines = wait_trace_count(prev_count + 1, timeout=6.0)
        check(
            lines[-1][1] == "crash",
            "process.crash_trace",
            f"lines={lines}",
        )
        crash_child = recorder.register_process_child(
            lines[-1][0], lines[-1][1]
        )
        wait_pid_reaped(crash_child["pid"])
        wait_executor_idle()
        wait_manager_idle(manager_main, "main:process_crash")
        duplicate = process_core.submit_task(
            operation, call, "soak.proc", arguments
        )
        check(
            duplicate.get("ok") is True
            and duplicate["result"].get("accepted") is True
            and duplicate["result"].get("duplicate") is True
            and duplicate["result"].get("code") == "OUTCOME_UNKNOWN",
            "process.crash_duplicate_no_replay",
            f"duplicate={duplicate!r}",
        )
        check(
            len(trace_lines()) == prev_count + 1,
            "process.crash_trace_unchanged",
        )
        recorder.mark_process_child_reaped(
            crash_child, rel_now()
        )
        recorder.expect_fault("process_crash_unknown")
        recorder.mark_workload("process_crash", rel_time=rel)

        # handler failure returns sanitized TOOL_FAILED
        current_stage = "workload:process_fail"
        value = next_value()
        call = f"proc-fail-{seq}"
        recorder.expect_process("fail")
        prev_count = len(trace_lines())
        response = process_core.submit_task(
            operation,
            call,
            "soak.proc",
            {"mode": "fail", "value": value},
        )
        check(
            response.get("ok") is True
            and response["result"].get("accepted") is True,
            "process.fail_accepted",
            f"response={response!r}",
        )
        settled = wait_terminal(
            process_core, operation, call, timeout=6.0
        )
        view = settled["result"]
        check(
            (
                view.get("state"),
                view.get("code"),
                _view_receipt_result(view),
            )
            == ("terminal", "TOOL_FAILED", None)
            and "SYNTHETIC_STABILITY_SECRET_DETAIL"
            not in json.dumps(settled),
            "process.fail_sanitized",
            f"view={view!r}",
        )
        lines = wait_trace_count(prev_count + 1, timeout=6.0)
        check(
            lines[-1][1] == "fail",
            "process.fail_trace",
            f"lines={lines}",
        )
        fail_child = recorder.register_process_child(
            lines[-1][0], lines[-1][1]
        )
        wait_pid_reaped(fail_child["pid"])
        wait_executor_idle()
        wait_manager_idle(manager_main, "main:process_fail")
        recorder.mark_process_child_reaped(
            fail_child, rel_now()
        )
        recorder.expect_fault("process_fail_tool_failed")
        recorder.mark_workload("process_fail", rel_time=rel)

    def workload_process(rel: float) -> None:
        with batch_core(str(main_socket)) as process_core:
            _workload_process_round(process_core, rel)

    def workload_idle_timeout_requery(rel: float) -> None:
        nonlocal current_stage
        current_stage = "workload:idle_timeout_requery"
        state["idle_seq"] = int(state.get("idle_seq", 0)) + 1
        seq = state["idle_seq"]
        value = next_value()
        operation = "soak-idle-op"
        call = f"idle-{seq}"
        recorder.expect_execution("soak.echo", value)
        final_view: dict[str, Any] | None = None
        error_response: Any = None
        closed_error: str | None = None
        idle_elapsed = 0.0
        requery_message_ids: list[str] = []

        def raw_exchange(
            raw_sock: Any,
            message_id: str,
            method: str,
            fields: dict[str, Any] | None = None,
            *,
            timeout_s: float = 2.5,
        ) -> dict[str, Any]:
            payload: dict[str, Any] = {
                "version": 1,
                "message_id": message_id,
                "method": method,
            }
            if fields:
                payload.update(fields)
            body = local_ipc.encode_json_payload(
                payload, max_bytes=MAX_FRAME_BYTES
            )
            local_ipc.send_frame(
                raw_sock, body, timeout_s=timeout_s
            )
            response = local_ipc.recv_json_frame(
                raw_sock,
                max_frame_bytes=MAX_FRAME_BYTES,
                timeout_s=timeout_s,
                max_depth=32,
            )
            check(
                isinstance(response, dict)
                and response.get("message_id") == message_id,
                "idle_timeout.response_correlation",
                f"message_id={message_id} response={response!r}",
            )
            return response

        raw = local_ipc.connect_unix_socket(
            main_socket, timeout_s=2.0
        )
        try:
            submitted = raw_exchange(
                raw,
                f"idle-submit-{seq}",
                "submit_task",
                {
                    "operation": operation,
                    "tool_call_id": call,
                    "tool_id": "soak.echo",
                    "arguments": {"value": value},
                },
            )
            check(
                submitted.get("ok") is True
                and submitted.get("result", {}).get("accepted") is True,
                "idle_timeout.submit_accepted",
                f"response={submitted!r}",
            )
            query_deadline = time.monotonic() + 5.0
            query_index = 0
            while time.monotonic() < query_deadline:
                query_index += 1
                response = raw_exchange(
                    raw,
                    f"idle-query-{seq}-{query_index}",
                    "query_task",
                    {
                        "operation": operation,
                        "tool_call_id": call,
                    },
                )
                check(
                    response.get("ok") is True
                    and isinstance(response.get("result"), dict),
                    "idle_timeout.query_ok",
                    f"response={response!r}",
                )
                view = response["result"]
                check(
                    view.get("state")
                    in ("queued", "running", "terminal"),
                    "idle_timeout.query_state",
                    f"view={view!r}",
                )
                if view.get("state") == "terminal":
                    final_view = view
                    break
                time.sleep(0.01)
            check(
                final_view is not None,
                "idle_timeout.task_settled_before_idle",
            )
            assert final_view is not None
            result = _view_receipt_result(final_view)
            check(
                (
                    final_view.get("state"),
                    final_view.get("status"),
                    final_view.get("code"),
                )
                == ("terminal", "ok", "OK")
                and isinstance(result, dict)
                and result.get("value") == value,
                "idle_timeout.terminal_result_before_idle",
                f"view={final_view!r}",
            )
            check(
                recorder.execution_count("soak.echo", value)
                == 1,
                "idle_timeout.single_execution_before_idle",
                f"value={value}",
            )
            confirm = raw_exchange(
                raw,
                f"idle-confirm-{seq}",
                "query_task",
                {
                    "operation": operation,
                    "tool_call_id": call,
                },
            )
            check(
                confirm.get("ok") is True
                and confirm["result"].get("receipt")
                == final_view.get("receipt"),
                "idle_timeout.same_connection_reuse_before_idle",
                f"confirm={confirm!r}",
            )

            idle_started = time.monotonic()
            time.sleep(
                SERVICE_FRAME_TIMEOUT_S
                + IDLE_TIMEOUT_IDLE_MARGIN_S
            )
            error_response = local_ipc.recv_json_frame(
                raw,
                max_frame_bytes=MAX_FRAME_BYTES,
                timeout_s=0.5,
                max_depth=32,
            )
            idle_elapsed = time.monotonic() - idle_started
            check(
                isinstance(error_response, dict)
                and error_response.get("ok") is False
                and isinstance(error_response.get("error"), dict)
                and error_response["error"].get("code")
                == "FRAME_TIMEOUT",
                "idle_timeout.bounded_frame_timeout",
                f"response={error_response!r}",
            )
            check(
                SERVICE_FRAME_TIMEOUT_S
                <= idle_elapsed
                <= SERVICE_FRAME_TIMEOUT_S + 0.75,
                "idle_timeout.bounded_wait",
                f"idle_elapsed={idle_elapsed} "
                f"frame_timeout={SERVICE_FRAME_TIMEOUT_S}",
            )
            try:
                unexpected = local_ipc.recv_json_frame(
                    raw,
                    max_frame_bytes=MAX_FRAME_BYTES,
                    timeout_s=0.5,
                    max_depth=32,
                )
                closed_error = f"unexpected_response:{unexpected!r}"
            except local_ipc.IpcError as exc:
                closed_error = exc.code
            check(
                closed_error in ("CONNECTION_CLOSED", "FRAME_INVALID"),
                "idle_timeout.server_closed_after_timeout",
                f"closed_error={closed_error}",
            )
        finally:
            raw.close()

        with batch_core(str(main_socket)) as requery_core:
            requery = requery_core.query_task(
                operation, call
            )
            check(
                requery.get("ok") is True
                and requery["result"].get("state") == "terminal"
                and requery["result"].get("receipt")
                == final_view.get("receipt"),
                "idle_timeout.new_connection_readonly_requery",
                f"requery={requery!r}",
            )
            second = requery_core.query_task(
                operation, call
            )
            check(
                second.get("ok") is True
                and second["result"].get("receipt")
                == requery["result"].get("receipt"),
                "idle_timeout.new_connection_reuse",
                f"second={second!r}",
            )
            requery_message_ids = [
                str(requery.get("message_id")),
                str(second.get("message_id")),
            ]
            check(
                requery_message_ids[0] != requery_message_ids[1],
                "idle_timeout.new_message_ids",
                f"ids={requery_message_ids}",
            )
        check(
            recorder.execution_count("soak.echo", value) == 1,
            "idle_timeout.no_blind_replay",
            f"value={value}",
        )
        recorder.expect_fault("idle_connection_timeout")
        recorder.mark_workload("idle_timeout_requery", rel_time=rel)
        state["idle_timeout_evidence"] = {
            "service_frame_timeout_s": SERVICE_FRAME_TIMEOUT_S,
            "controlled_idle_s": round(
                SERVICE_FRAME_TIMEOUT_S
                + IDLE_TIMEOUT_IDLE_MARGIN_S,
                6,
            ),
            "observed_elapsed_s": round(idle_elapsed, 6),
            "old_connection_error_code": "FRAME_TIMEOUT",
            "old_connection_closed_error": closed_error,
            "requery_state": "terminal",
            "requery_receipt_matches": True,
            "requery_message_ids": requery_message_ids,
            "requery_execution_count": recorder.execution_count(
                "soak.echo", value
            ),
        }

    # ------------------------------------------------------------------
    # Cleanup

    def cleanup_all() -> dict[str, Any]:
        nonlocal cleanup_done, cleanup_info, sql_lock_conn
        with cleanup_lock:
            if cleanup_done:
                return cleanup_info
            cleanup_done = True
            errors: list[str] = []
            cleanup_info = {"errors": errors}
            with clients_lock:
                pending_clients = list(clients)
                clients.clear()
            for core in pending_clients:
                try:
                    core.close()
                except Exception as exc:
                    errors.append(
                        f"client close: {type(exc).__name__}: {exc}"
                    )
            if sql_lock_conn is not None:
                try:
                    sql_lock_conn.rollback()
                except sqlite3.Error:
                    pass
                try:
                    sql_lock_conn.close()
                except sqlite3.Error as exc:
                    errors.append(
                        f"sqlite lock close: {type(exc).__name__}: {exc}"
                    )
                sql_lock_conn = None
            if process_log.exists():
                _raw_lines, lines, invalid_lines = _trace_bundle(
                    process_log
                )
                children_at_cleanup = (
                    recorder.snapshot_process_children()
                )
                cleanup_info["process_trace"] = {
                    "line_count": len(lines),
                    "file_bytes": process_log.stat().st_size,
                    "invalid_line_count": len(invalid_lines),
                    "modes": dict(Counter(mode for _, mode in lines)),
                    "registered_children": len(
                        children_at_cleanup
                    ),
                    "confirmed_reaped_children": sum(
                        1
                        for entry in children_at_cleanup
                        if entry["reaped"]
                    ),
                    "unreaped_pids": [
                        entry["pid"]
                        for entry in children_at_cleanup
                        if not entry["reaped"]
                    ],
                }
            service_receipts: dict[str, Any] = {}
            socket_paths: list[str] = []
            for name in ("main", "auth", "sqlite"):
                service = services.get(name)
                if service is None:
                    continue
                socket_paths.append(service.socket_path)
                try:
                    receipt = service.stop(timeout_s=3.0)
                    service_receipts[name] = receipt.to_dict()
                except Exception as exc:
                    service_receipts[name] = {
                        "error": f"{type(exc).__name__}: {exc}"
                    }
                    errors.append(
                        f"service {name} stop: {type(exc).__name__}: {exc}"
                    )
            cleanup_info["services"] = service_receipts
            cleanup_info["socket_paths_after_stop"] = {
                path: os.path.exists(path) for path in socket_paths
            }
            manager_receipts: dict[str, Any] = {}
            for name in ("main", "auth", "sqlite"):
                manager = managers.get(name)
                if manager is None:
                    continue
                try:
                    receipt = manager.shutdown(timeout_s=3.0)
                    manager_receipts[name] = receipt.to_dict()
                except Exception as exc:
                    manager_receipts[name] = {
                        "error": f"{type(exc).__name__}: {exc}"
                    }
                    errors.append(
                        f"manager {name} shutdown: "
                        f"{type(exc).__name__}: {exc}"
                    )
            cleanup_info["managers"] = manager_receipts
            if executor is not None:
                try:
                    receipt = executor.close(timeout_s=2.0)
                    cleanup_info["executor"] = receipt.to_dict()
                except Exception as exc:
                    cleanup_info["executor"] = {
                        "error": f"{type(exc).__name__}: {exc}"
                    }
                    errors.append(
                        f"executor close: {type(exc).__name__}: {exc}"
                    )
            final_manager_stats: dict[str, Any] = {}
            for name, manager in managers.items():
                try:
                    final_manager_stats[name] = (
                        manager.stats().to_dict()
                    )
                except Exception as exc:
                    final_manager_stats[name] = {
                        "error": f"{type(exc).__name__}: {exc}"
                    }
            cleanup_info["manager_stats_final"] = (
                final_manager_stats
            )
            if cold_history_store is not None:
                cold_final: dict[str, Any] = {
                    "enabled": True,
                    "managers": {},
                }
                try:
                    cold_final["store"] = (
                        cold_history_store.stats()
                    )
                except Exception as exc:
                    cold_final["store"] = {
                        "error": f"{type(exc).__name__}: {exc}"
                    }
                for name, manager in managers.items():
                    try:
                        cold_final["managers"][name] = (
                            manager.cold_history_stats()
                        )
                    except Exception as exc:
                        cold_final["managers"][name] = {
                            "error": (
                                f"{type(exc).__name__}: {exc}"
                            )
                        }
                sqlite_manager = managers.get("sqlite")
                sqlite_store = (
                    getattr(
                        sqlite_manager._runtime,
                        "_store",
                        None,
                    )
                    if sqlite_manager is not None
                    else None
                )
                if sqlite_store is not None and getattr(
                    sqlite_store,
                    "capacity_configured",
                    False,
                ):
                    try:
                        cold_final["sqlite_store"] = (
                            sqlite_store.capacity_stats()
                        )
                    except Exception as exc:
                        cold_final["sqlite_store"] = {
                            "error": (
                                f"{type(exc).__name__}: {exc}"
                            )
                        }
                cleanup_info["cold_history"] = cold_final
                try:
                    # Deterministic close after final stats were captured and
                    # before the self-owned temp directory is removed; claim
                    # guards are not released here by design.
                    cold_history_store.close()
                    cleanup_info["cold_history_closed"] = True
                except Exception as exc:
                    cleanup_info["cold_history_closed"] = False
                    errors.append(
                        "cold history close: "
                        f"{type(exc).__name__}: {exc}"
                    )
            if sqlite_host_store is not None:
                try:
                    sqlite_host_store.close()
                    cleanup_info["sqlite_host_store_closed"] = True
                except Exception as exc:
                    cleanup_info["sqlite_host_store_closed"] = False
                    errors.append(
                        "sqlite host store close: "
                        f"{type(exc).__name__}: {exc}"
                    )
            try:
                shutil.rmtree(temp_root)
            except Exception as exc:
                if temp_root.exists():
                    errors.append(
                        f"temp cleanup: {type(exc).__name__}: {exc}"
                    )
            cleanup_info["temp_dir_removed"] = not temp_root.exists()
            return cleanup_info

    # ------------------------------------------------------------------

    execution_check: dict[str, Any] | None = None
    try:
        spool_dir = Path(
            tempfile.mkdtemp(prefix=".sas-", dir=str(ROOT))
        )
        os.chmod(spool_dir, 0o700)
        sample_spool = _SampleSpool(spool_dir / "samples.jsonl")
        samples = sample_spool
        clock = _ManualClock()
        if runtime_governance:
            cold_history_store = SqliteHistoryStore(
                str(cold_history_db),
                page_size=COLD_HISTORY_PAGE_SIZE,
                max_bytes=COLD_HISTORY_MAX_BYTES,
                max_pages=COLD_HISTORY_MAX_PAGES,
                journal_reserve_pages=(
                    COLD_HISTORY_JOURNAL_RESERVE_PAGES
                ),
                insert_headroom_pages=(
                    COLD_HISTORY_INSERT_HEADROOM_PAGES
                ),
                reliable_history=True,
            )
            cold_history_initial = (
                cold_history_store.stats()
            )

        def make_sqlite_store() -> SqliteStore:
            options: dict[str, Any] = {
                "busy_timeout_s": 0.05,
            }
            if runtime_governance:
                options.update(
                    page_size=SQLITE_STORE_PAGE_SIZE,
                    max_bytes=SQLITE_STORE_MAX_BYTES,
                    max_pages=SQLITE_STORE_MAX_PAGES,
                    journal_reserve_pages=(
                        SQLITE_STORE_JOURNAL_RESERVE_PAGES
                    ),
                    insert_headroom_pages=(
                        SQLITE_STORE_INSERT_HEADROOM_PAGES
                    ),
                )
            return SqliteStore(
                str(sqlite_db), **options
            )

        main_tools: list[ToolSpec] = []

        def echo_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            value = int(arguments["value"])
            seq = recorder.record_execution("soak.echo", value)
            return {"value": value, "execution": seq}

        def hold_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            value = int(arguments["value"])
            recorder.record_execution("soak.hold", value)
            recorder.set_event(("hold-start", value))
            cancelled = context.cancellation.wait(5.0)
            recorder.set_event(("hold-finish", value))
            return {"value": value, "cancelled": bool(cancelled)}

        def auth_hold_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            value = int(arguments["value"])
            recorder.record_execution("soak.auth_hold", value)
            recorder.set_event(("auth-start", value))
            cancelled = context.cancellation.wait(5.0)
            recorder.set_event(("auth-finish", value))
            return {"value": value, "cancelled": bool(cancelled)}

        def sql_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            value = int(arguments["value"])
            recorder.record_execution("soak.sqlite", value)
            return {"value": value}

        main_tools.append(
            ToolSpec(
                "soak.echo",
                "Echo",
                {"value": ParamSpec("integer")},
                frozenset({PERMISSION}),
                echo_handler,
            )
        )
        main_tools.append(
            ToolSpec(
                "soak.hold",
                "Hold",
                {"value": ParamSpec("integer")},
                frozenset({PERMISSION}),
                hold_handler,
            )
        )
        executor = ProcessExecutor(
            max_processes=2,
            max_input_bytes=4096,
            max_output_bytes=4096,
            max_stderr_bytes=512,
            terminate_grace_s=0.05,
            close_timeout_s=2.0,
        )
        process_handler = executor.bind_plugin(
            ProcessPluginSpec(
                "stability-fixture",
                "stability_fixture_plugin",
                "handler",
                (str(ROOT),),
            )
        )

        def process_tool_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            forwarded = dict(arguments)
            forwarded["_host_fixture_log"] = str(process_log)
            return process_handler(forwarded, context)

        main_tools.append(
            ToolSpec(
                "soak.proc",
                "Process fixture",
                {
                    "mode": ParamSpec("string"),
                    "value": ParamSpec("integer", required=False),
                },
                frozenset({PERMISSION}),
                process_tool_handler,
            )
        )
        runtime_main = make_runtime(
            None, tuple(main_tools), "soak-main"
        )
        manager_main = AsyncTaskManager(
            runtime_main,
            max_concurrency=2,
            max_queue_size=4,
            shutdown_timeout_s=2.0,
            max_terminal_history=64,
            **(
                {
                    "seal_terminal_tasks": True,
                    "compact_retired_grants": True,
                    "max_retired_grants": 2048,
                    "max_tracked_tasks": (
                        GOVERNED_MAX_TRACKED_TASKS["main"]
                    ),
                    "history_store": cold_history_store,
                    "history_keep_terminal": (
                        GOVERNED_HISTORY_KEEP_TERMINAL["main"]
                    ),
                }
                if runtime_governance
                else {}
            ),
        )
        managers["main"] = manager_main
        service_main = LocalCoreService(
            str(main_socket),
            runtime_main,
            manager_main,
            CoreHostBinding("soak-main", AUTH),
            max_frame_bytes=MAX_FRAME_BYTES,
            max_connections=16,
            frame_timeout_s=SERVICE_FRAME_TIMEOUT_S,
            io_timeout_s=1.0,
            route_cache_limit=128 if runtime_governance else None,
        )
        services["main"] = service_main
        service_main.start()

        runtime_auth = make_runtime(
            None,
            (
                ToolSpec(
                    "soak.auth_hold",
                    "Auth hold",
                    {"value": ParamSpec("integer")},
                    frozenset({PERMISSION}),
                    auth_hold_handler,
                ),
            ),
            "soak-auth",
        )
        manager_auth = AsyncTaskManager(
            runtime_auth,
            max_concurrency=2,
            max_queue_size=4,
            shutdown_timeout_s=2.0,
            max_terminal_history=32,
            **(
                {
                    "seal_terminal_tasks": True,
                    "compact_retired_grants": True,
                    "max_retired_grants": 2048,
                    "max_tracked_tasks": (
                        GOVERNED_MAX_TRACKED_TASKS["auth"]
                    ),
                    "history_store": cold_history_store,
                    "history_keep_terminal": (
                        GOVERNED_HISTORY_KEEP_TERMINAL["auth"]
                    ),
                }
                if runtime_governance
                else {}
            ),
            clock=clock,
        )
        managers["auth"] = manager_auth
        service_auth = LocalCoreService(
            str(auth_socket),
            runtime_auth,
            manager_auth,
            CoreHostBinding("soak-auth", AUTH),
            max_frame_bytes=MAX_FRAME_BYTES,
            max_connections=16,
            frame_timeout_s=SERVICE_FRAME_TIMEOUT_S,
            io_timeout_s=1.0,
            route_cache_limit=128 if runtime_governance else None,
        )
        services["auth"] = service_auth
        service_auth.start()

        baseline_request_id = derive_core_request_id(
            "soak-sql", "soak-sql-op", "setup"
        )
        recorder.expect_execution("soak.sqlite", 0)
        runtime_sql_baseline = make_runtime(
            make_sqlite_store(),
            (
                ToolSpec(
                    "soak.sqlite",
                    "SQLite fixture",
                    {"value": ParamSpec("integer")},
                    frozenset({PERMISSION}),
                    sql_handler,
                ),
            ),
            "soak-sql-baseline",
            use_history_store=False,
        )
        baseline_receipt = runtime_sql_baseline.invoke(
            ToolRequest(
                baseline_request_id,
                "soak.sqlite",
                {"value": 0},
            ),
            AUTH,
        )
        check(
            (
                baseline_receipt.status,
                baseline_receipt.code,
                baseline_receipt.result,
            )
            == ("ok", "OK", {"value": 0}),
            "setup.sqlite_baseline_ok",
            f"receipt={baseline_receipt.to_dict()}",
        )
        sqlite_host_store = make_sqlite_store()
        runtime_sql = make_runtime(
            sqlite_host_store,
            (
                ToolSpec(
                    "soak.sqlite",
                    "SQLite fixture",
                    {"value": ParamSpec("integer")},
                    frozenset({PERMISSION}),
                    sql_handler,
                ),
            ),
            "soak-sql",
        )
        if runtime_governance and cold_history_store is not None:
            db_bind = pair_runtime_domains(
                sqlite_host_store,
                cold_history_store,
                allow_legacy=True,
            )
            check(
                db_bind.get("status") == "ok",
                "setup.domain_binding_ok",
                {
                    "status": db_bind.get("status"),
                    "action": db_bind.get("action"),
                    "binding": (
                        db_bind.get("domain_binding") or {}
                    ).get("status"),
                },
            )
        manager_sql = AsyncTaskManager(
            runtime_sql,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=2.0,
            max_terminal_history=32,
            **(
                {
                    "seal_terminal_tasks": True,
                    "compact_retired_grants": True,
                    "max_retired_grants": 2048,
                    "max_tracked_tasks": (
                        GOVERNED_MAX_TRACKED_TASKS["sqlite"]
                    ),
                    "history_store": cold_history_store,
                    "history_keep_terminal": (
                        GOVERNED_HISTORY_KEEP_TERMINAL["sqlite"]
                    ),
                }
                if runtime_governance
                else {}
            ),
        )
        managers["sqlite"] = manager_sql
        service_sql = LocalCoreService(
            str(sqlite_socket),
            runtime_sql,
            manager_sql,
            CoreHostBinding("soak-sql", AUTH),
            max_frame_bytes=MAX_FRAME_BYTES,
            max_connections=8,
            frame_timeout_s=SERVICE_FRAME_TIMEOUT_S,
            io_timeout_s=1.0,
            route_cache_limit=128 if runtime_governance else None,
        )
        services["sqlite"] = service_sql
        service_sql.start()
        setup_complete = True

        start_mono = time.monotonic()
        start_wall = time.time()
        started_at_iso = _utc_now_iso()
        samples.append(
            take_sample("start", start=start_mono)
        )
        next_cycle = start_mono
        next_auth = start_mono
        next_queue = start_mono
        next_sqlite = start_mono
        next_process = start_mono
        next_sample = start_mono + float(args.sample_interval)
        current_stage = "workload_loop"

        def advance_due(
            due: float, interval: float, now: float
        ) -> float:
            due += interval
            if due <= now:
                due = now + interval
            return due

        while True:
            now = time.monotonic()
            if start_mono is None:
                raise AssertionError("start time missing")
            if now - start_mono >= requested_duration:
                break
            state["loop_iterations"] += 1
            if now >= next_cycle:
                rel = now - start_mono
                workload_malformed_frame(rel)
                workload_contention(rel)
                workload_lost_reply(rel)
                recorder.mark_workload(
                    "cycles", rel_time=rel
                )
                next_cycle = advance_due(
                    next_cycle,
                    float(args.cycle_interval),
                    time.monotonic(),
                )
            now = time.monotonic()
            if now >= next_auth:
                workload_auth(now - start_mono)
                next_auth = advance_due(
                    next_auth,
                    float(args.auth_interval),
                    time.monotonic(),
                )
            now = time.monotonic()
            if now >= next_queue:
                workload_queue(now - start_mono)
                next_queue = advance_due(
                    next_queue,
                    float(args.queue_interval),
                    time.monotonic(),
                )
            now = time.monotonic()
            if now >= next_sqlite:
                workload_sqlite(now - start_mono)
                next_sqlite = advance_due(
                    next_sqlite,
                    float(args.sqlite_interval),
                    time.monotonic(),
                )
            now = time.monotonic()
            if now >= next_process:
                workload_process(now - start_mono)
                next_process = advance_due(
                    next_process,
                    float(args.process_interval),
                    time.monotonic(),
                )
            now = time.monotonic()
            if now >= next_sample:
                samples.append(
                    take_sample(
                        "periodic", start=start_mono
                    )
                )
                next_sample = advance_due(
                    next_sample,
                    float(args.sample_interval),
                    now,
                )
            now = time.monotonic()
            remaining = (
                start_mono + requested_duration - now
            )
            if remaining <= 0:
                break
            wake = min(
                next_cycle,
                next_auth,
                next_queue,
                next_sqlite,
                next_process,
                next_sample,
            )
            sleep_for = min(
                remaining,
                max(0.0, wake - now),
                0.1,
            )
            if sleep_for > 0:
                time.sleep(sleep_for)

        loop_elapsed = time.monotonic() - start_mono
        current_stage = "workload:idle_timeout_requery"
        workload_idle_timeout_requery(rel_now())
        current_stage = "post_workload"
        end_mono = time.monotonic()
        end_wall = time.time()
        finished_at_iso = _utc_now_iso()
        assert start_mono is not None and start_wall is not None
        actual_elapsed = end_mono - start_mono
        wall_elapsed = end_wall - start_wall
        samples.append(
            take_sample("end", start=start_mono)
        )

        check(
            actual_elapsed >= requested_duration - 1e-6,
            "timing.real_elapsed_at_least_requested",
            f"actual={actual_elapsed} requested={requested_duration}",
        )
        check(
            loop_elapsed >= requested_duration - 1e-6,
            "timing.workload_loop_covered_requested",
            f"loop={loop_elapsed} requested={requested_duration}",
        )
        check(
            wall_elapsed >= requested_duration * 0.9,
            "timing.wall_elapsed_consistent",
            f"wall={wall_elapsed} requested={requested_duration}",
        )
        check(
            state["loop_iterations"] >= 1
            and recorder.workload_counts.get("cycles", 0) >= 1,
            "workload.non_empty_repeated_cycles",
            f"iterations={state['loop_iterations']} "
            f"cycles={recorder.workload_counts.get('cycles', 0)}",
        )
        check(
            len(samples) >= 2,
            "metrics.samples_present",
            f"samples={len(samples)}",
        )
        for name in REQUIRED_WORKLOADS:
            check(
                recorder.workload_counts.get(name, 0) > 0,
                "workload.required_present",
                f"name={name}",
            )
        check(
            recorder.workload_counts.get(
                "idle_timeout_requery", 0
            )
            == 1
            and isinstance(
                state.get("idle_timeout_evidence"), dict
            ),
            "idle_timeout.scenario_completed",
            f"count={recorder.workload_counts.get('idle_timeout_requery', 0)} "
            f"evidence={state.get('idle_timeout_evidence')}",
        )
        cycle_interval = float(args.cycle_interval)

        def freshness_window(interval: float) -> float:
            return max(
                3.0 * interval + 2.0 * cycle_interval + 1.0,
                2.0,
            )

        freshness_slack = {
            "contention": freshness_window(cycle_interval),
            "lost_reply": freshness_window(cycle_interval),
            "malformed_frame": freshness_window(cycle_interval),
            "auth_revoke": freshness_window(
                float(args.auth_interval) * 2.0
            ),
            "auth_expire": freshness_window(
                float(args.auth_interval) * 2.0
            ),
            "queue_capacity": freshness_window(
                float(args.queue_interval)
            ),
            "sqlite_fault": freshness_window(
                float(args.sqlite_interval)
            ),
            "process_normal": freshness_window(
                float(args.process_interval)
            ),
            "process_cancel": freshness_window(
                float(args.process_interval)
            ),
            "process_crash": freshness_window(
                float(args.process_interval)
            ),
            "process_fail": freshness_window(
                float(args.process_interval)
            ),
        }
        for name in REQUIRED_WORKLOADS:
            last_rel = recorder.last_run.get(name, -1.0)
            threshold = requested_duration - freshness_slack[name]
            check(
                last_rel >= threshold,
                "workload.active_through_end",
                f"name={name} last_rel={last_rel:.3f} "
                f"threshold={threshold:.3f}",
            )
        wait_manager_idle(manager_main, "main:final")
        wait_manager_idle(manager_auth, "auth:final")
        wait_manager_idle(manager_sql, "sqlite:final")
        wait_executor_idle()
        check(
            recorder.pending_event_count() == 0,
            "events.discarded_after_rounds",
            f"pending={recorder.pending_event_count()}",
        )

        actual_exec = dict(recorder.executions)
        expected_exec = dict(recorder.expected_executions)
        check(
            actual_exec == expected_exec,
            "side_effects.tool_execution_totals_match",
            f"actual={actual_exec} expected={expected_exec}",
        )
        execution_check = recorder.verify_execution_identities()
        check(
            bool(execution_check["ok"]),
            "side_effects.exact_once_per_identity",
            str(execution_check.get("detail", "")),
        )
        raw_trace, final_trace, invalid_trace = _trace_bundle(
            process_log
        )
        final_modes = Counter(mode for _, mode in final_trace)
        expected_modes = dict(
            recorder.expected_process_modes
        )
        expected_process_total = sum(expected_modes.values())
        check(
            not invalid_trace
            and len(final_trace) == len(raw_trace),
            "process.trace_strictly_parsed",
            f"invalid={invalid_trace} raw={len(raw_trace)} "
            f"parsed={len(final_trace)}",
        )
        check(
            dict(final_modes) == expected_modes,
            "process.trace_modes_match_expected",
            f"actual={dict(final_modes)} expected={expected_modes}",
        )
        check(
            len(final_trace) == expected_process_total,
            "process.trace_count_matches_expected",
            f"trace={len(final_trace)} "
            f"expected_total={expected_process_total}",
        )
        children_at_end = recorder.snapshot_process_children()
        children_trace = [
            (entry["pid"], entry["mode"])
            for entry in children_at_end
        ]
        unreaped_at_end = [
            entry
            for entry in children_at_end
            if not entry["reaped"]
            or entry["reaped_at_rel_s"] is None
        ]
        with recorder.lock:
            reaped_count_at_end = recorder.reaped_process_count
        check(
            len(children_at_end) == expected_process_total
            and children_trace == final_trace,
            "process.children_registered_one_to_one",
            f"children={children_at_end} trace={final_trace}",
        )
        check(
            not unreaped_at_end
            and reaped_count_at_end == len(children_at_end),
            "process.children_reaped_promptly",
            f"unreaped={unreaped_at_end} "
            f"reaped_count={reaped_count_at_end}",
        )
        assert executor is not None
        process_stats = executor.stats()
        check(
            process_stats.started == expected_process_total
            and process_stats.exited == expected_process_total
            and process_stats.active == 0
            and process_stats.live_children == 0,
            "process.executor_started_exited_clean",
            f"stats={process_stats.to_dict()} "
            f"expected_total={expected_process_total}",
        )
        check(
            process_stats.force_kills
            == recorder.expected_process_modes.get(
                "hold_ignore_term", 0
            ),
            "process.force_kill_count_matches_cancellations",
            f"stats={process_stats.to_dict()}",
        )
        reclamation: dict[str, Any] = {}
        for name, manager in managers.items():
            receipt = manager.reclaim(keep_terminal=0)
            entry = receipt.to_dict()
            if (
                runtime_governance
                and cold_history_store is not None
            ):
                spill_result = manager.spill_history(
                    keep_terminal=0
                )
                entry["cold_spill"] = spill_result
                check(
                    spill_result.get("enabled") is True
                    and int(spill_result.get("failed", 0)) == 0
                    and int(
                        spill_result.get("blocked_capacity", 0)
                    )
                    == 0
                    and int(spill_result.get("conflict", 0)) == 0,
                    "reclamation.cold_spill_ok",
                    f"name={name} spill={spill_result}",
                )
            reclamation[name] = entry
            check(
                receipt.status == "ok"
                and receipt.skipped_active_tasks == 0,
                "reclamation.manager_reclaim_ok",
                f"name={name} receipt={receipt.to_dict()}",
            )
        if (
            runtime_governance
            and cold_history_store is not None
        ):
            cold_final_snapshot = cold_history_store.stats()
            check(
                cold_final_snapshot.get("capacity_configured")
                is True
                and cold_final_snapshot.get("page_count", 0)
                <= cold_final_snapshot.get(
                    "effective_page_limit", 0
                )
                and cold_final_snapshot.get("file_bytes", 0)
                + cold_final_snapshot.get(
                    "journal_reserve_bytes", 0
                )
                <= cold_final_snapshot.get("max_bytes", 0),
                "cold_history.capacity_within_limit",
                f"store={cold_final_snapshot}",
            )
            final_governance_stats = {
                name: manager.stats()
                for name, manager in managers.items()
            }
            total_spilled = sum(
                int(stats.cold_spilled_tasks_total)
                for stats in final_governance_stats.values()
            )
            rejection_detail = {
                name: {
                    "capacity_rejections": (
                        stats.cold_capacity_rejections_total
                    ),
                    "spill_failures": (
                        stats.cold_spill_failures_total
                    ),
                }
                for name, stats in (
                    final_governance_stats.items()
                )
            }
            check(
                all(
                    stats.cold_capacity_rejections_total == 0
                    and stats.cold_spill_failures_total == 0
                    for stats in final_governance_stats.values()
                ),
                "cold_history.no_unexpected_rejections",
                f"managers={rejection_detail}",
            )
            reliable_detail = {
                "schema_version": cold_final_snapshot.get(
                    "schema_version"
                ),
                "reliable_history": (
                    cold_final_snapshot.get(
                        "reliable_history"
                    )
                ),
                "row_count": cold_final_snapshot.get(
                    "row_count"
                ),
                "claim_rows": cold_final_snapshot.get(
                    "claim_rows"
                ),
                "terminal_rows": cold_final_snapshot.get(
                    "terminal_rows"
                ),
                "unknown_rows": cold_final_snapshot.get(
                    "unknown_rows"
                ),
                "reliable_claims_total": (
                    cold_final_snapshot.get(
                        "reliable_claims_total"
                    )
                ),
                "reliable_finishes_total": (
                    cold_final_snapshot.get(
                        "reliable_finishes_total"
                    )
                ),
                "reliable_claim_existing_total": (
                    cold_final_snapshot.get(
                        "reliable_claim_existing_total"
                    )
                ),
                "reliable_claim_conflicts_total": (
                    cold_final_snapshot.get(
                        "reliable_claim_conflicts_total"
                    )
                ),
                "reliable_finish_failures_total": (
                    cold_final_snapshot.get(
                        "reliable_finish_failures_total"
                    )
                ),
                "reliable_unknowns_sealed_total": (
                    cold_final_snapshot.get(
                        "reliable_unknowns_sealed_total"
                    )
                ),
            }
            reliable_claims = int(
                cold_final_snapshot.get(
                    "reliable_claims_total", 0
                )
            )
            reliable_finishes = int(
                cold_final_snapshot.get(
                    "reliable_finishes_total", 0
                )
            )
            reliable_claims_open = int(
                cold_final_snapshot.get("claim_rows", 0)
            )
            check(
                cold_final_snapshot.get("reliable_history")
                is True
                and cold_final_snapshot.get("schema_version")
                == 2
                and reliable_claims > 0
                and reliable_claims
                == reliable_finishes
                + reliable_claims_open
                and cold_final_snapshot.get(
                    "reliable_finish_failures_total"
                )
                == 0,
                "cold_history.reliable_reservations_completed",
                f"reliable={reliable_detail}",
            )
            check(
                reliable_finishes > 0
                and reliable_claims >= reliable_finishes
                and cold_final_snapshot.get(
                    "row_count", 0
                )
                == int(
                    cold_final_snapshot.get(
                        "terminal_rows", 0
                    )
                )
                + reliable_claims_open,
                "cold_history.reliable_claim_finish_counts",
                f"reliable={reliable_detail}",
            )
            if requested_duration >= 60.0:
                check(
                    total_spilled > 0
                    and int(
                        cold_final_snapshot.get(
                            "row_count", 0
                        )
                    )
                    > 0,
                    "cold_history.tiering_exercised",
                    f"spilled={total_spilled} "
                    f"rows={cold_final_snapshot.get('row_count')}",
                )
        cleanup_info = cleanup_all()
        cleanup_info["reclamation"] = reclamation
    except _AcceptanceFailure as exc:
        failure = {
            "stage": current_stage,
            "type": "AcceptanceFailure",
            "message": str(exc),
        }
    except BaseException as exc:
        failure = {
            "stage": current_stage,
            "type": type(exc).__name__,
            "message": str(exc),
            "traceback_tail": traceback.format_exc()[-3000:],
        }
    finally:
        if not cleanup_done:
            try:
                cleanup_all()
            except BaseException as exc:
                anomalies.append(
                    f"cleanup_failure: {type(exc).__name__}: {exc}"
                )
        finished_at_iso = finished_at_iso or _utc_now_iso()
        if end_mono is None:
            end_mono = time.monotonic()
        if end_wall is None:
            end_wall = time.time()
        if start_mono is not None:
            actual_elapsed = end_mono - start_mono
            wall_elapsed = (
                end_wall - start_wall
                if start_wall is not None
                else 0.0
            )

    # Close the sample spool before self-metric FD checks/final evidence;
    # the complete spool file remains available to the streaming writer.
    if sample_spool is not None:
        try:
            sample_spool.close()
        except Exception as exc:
            anomalies.append(
                f"sample_spool_close: {type(exc).__name__}"
            )

    # Post-exit checks and final evidence (always run after cleanup).
    post_cleanup: dict[str, Any] = {}
    try:
        current_stage = "post_cleanup"
        final_metrics = metrics.sample()
        remaining_threads = sorted(
            thread.name
            for thread in threading.enumerate()
            if thread.is_alive()
            and thread.ident not in baseline_thread_ids
        )
        deadline = time.monotonic() + 1.0
        while remaining_threads and time.monotonic() < deadline:
            time.sleep(0.02)
            remaining_threads = sorted(
                thread.name
                for thread in threading.enumerate()
                if thread.is_alive()
                and thread.ident not in baseline_thread_ids
            )
        post_cleanup = {
            "metrics": final_metrics,
            "remaining_threads": remaining_threads,
            "baseline_fds": baseline_fds,
            "final_fds": final_metrics.get("fds"),
            "temp_dir_removed": not temp_root.exists(),
        }
        cleanup_info["post_exit"] = post_cleanup
        if setup_complete:
            service_receipts = cleanup_info.get("services", {})
            for name in ("main", "auth", "sqlite"):
                receipt = service_receipts.get(name)
                check(
                    isinstance(receipt, dict)
                    and receipt.get("status") == "ok"
                    and receipt.get("code") == "CLOSED"
                    and receipt.get("active_connections") == 0
                    and receipt.get("lingering_threads") == 0,
                    "cleanup.service_closed",
                    f"name={name} receipt={receipt}",
                )
            manager_receipts = cleanup_info.get("managers", {})
            for name in ("main", "auth", "sqlite"):
                receipt = manager_receipts.get(name)
                check(
                    isinstance(receipt, dict)
                    and receipt.get("status") == "ok"
                    and receipt.get("code") == "SHUTDOWN_COMPLETE"
                    and receipt.get("lingering_workers") == 0
                    and receipt.get("unfinished_tasks") == 0,
                    "cleanup.manager_shutdown_complete",
                    f"name={name} receipt={receipt}",
                )
            with recorder.lock:
                expected_process_total = sum(
                    recorder.expected_process_modes.values()
                )
            exec_receipt = cleanup_info.get("executor")
            check(
                isinstance(exec_receipt, dict)
                and exec_receipt.get("status") == "ok"
                and exec_receipt.get("code") == "CLOSED"
                and exec_receipt.get("active") == 0
                and exec_receipt.get("live_children") == 0
                and exec_receipt.get("started")
                == expected_process_total
                and exec_receipt.get("exited")
                == expected_process_total,
                "cleanup.executor_closed",
                f"receipt={exec_receipt} "
                f"expected_total={expected_process_total}",
            )
            check(
                not any(
                    value
                    for value in cleanup_info.get(
                        "socket_paths_after_stop", {}
                    ).values()
                ),
                "cleanup.sockets_removed",
                f"paths={cleanup_info.get('socket_paths_after_stop')}",
            )
            check(
                not cleanup_info.get("errors"),
                "cleanup.no_errors",
                f"errors={cleanup_info.get('errors')}",
            )
            trace_info = cleanup_info.get("process_trace", {})
            children_post = recorder.snapshot_process_children()
            unreaped_post = [
                entry
                for entry in children_post
                if not entry["reaped"]
                or entry["reaped_at_rel_s"] is None
            ]
            leftover_pids = []
            # Only probe recently-created children that were NOT already
            # confirmed reaped while the run was active.  Never probe
            # historical reaped PIDs, which may have been reused by the OS.
            for entry in unreaped_post:
                pid = int(entry["pid"])
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    continue
                except PermissionError:
                    leftover_pids.append(pid)
                    continue
                leftover_pids.append(pid)
            post_cleanup["confirmed_reaped_children"] = sum(
                1 for entry in children_post if entry["reaped"]
            )
            post_cleanup["unconfirmed_children_after_exit"] = len(
                unreaped_post
            )
            post_cleanup["leftover_trace_pids"] = leftover_pids
            check(
                not leftover_pids,
                "cleanup.no_self_owned_child_pids",
                f"leftover={leftover_pids}",
            )
            if failure is None:
                with recorder.lock:
                    reaped_post = recorder.reaped_process_count
                check(
                    not unreaped_post
                    and reaped_post == len(children_post)
                    and trace_info.get("invalid_line_count") == 0
                    and trace_info.get("line_count")
                    == expected_process_total
                    and trace_info.get("registered_children")
                    == expected_process_total
                    and trace_info.get(
                        "confirmed_reaped_children"
                    )
                    == expected_process_total
                    and trace_info.get("unreaped_pids") == [],
                    "cleanup.all_children_confirmed_reaped",
                    f"post={post_cleanup} trace={trace_info} "
                    f"reaped={reaped_post} "
                    f"expected_total={expected_process_total}",
                )
        check(
            cleanup_info.get("temp_dir_removed") is True,
            "cleanup.temp_dir_removed",
        )
        check(
            not remaining_threads,
            "cleanup.no_lingering_threads",
            f"threads={remaining_threads}",
        )
        final_fds = final_metrics.get("fds")
        check(
            baseline_fds is not None
            and final_fds is not None
            and final_fds == baseline_fds,
            "cleanup.fd_count_returns_to_baseline",
            f"baseline={baseline_fds} final={final_fds}",
        )
        if setup_complete and not failure:
            check(
                len(samples) >= 2
                and recorder.workload_counts.get("cycles", 0) >= 1,
                "completion.workload_completed",
            )
    except _AcceptanceFailure as exc:
        message = str(exc)
        if failure is None:
            failure = {
                "stage": "post_cleanup",
                "type": "AcceptanceFailure",
                "message": message,
            }
        else:
            anomalies.append(message)
    except BaseException as exc:
        anomalies.append(
            f"post_cleanup_exception: {type(exc).__name__}: {exc}"
        )
        if failure is None:
            failure = {
                "stage": "post_cleanup",
                "type": type(exc).__name__,
                "message": str(exc),
                "traceback_tail": traceback.format_exc()[-3000:],
            }
        finished_at_iso = _utc_now_iso()

    # Gather final summary data from recorder (thread-safe snapshot).
    if execution_check is None:
        execution_check = recorder.verify_execution_identities()
    with recorder.lock:
        workload_counts = dict(recorder.workload_counts)
        actual_executions = dict(recorder.executions)
        expected_executions = dict(
            recorder.expected_executions
        )
        expected_faults = dict(recorder.expected_faults)
        expected_modes = dict(recorder.expected_process_modes)
        first_run = dict(recorder.first_run)
        last_run = dict(recorder.last_run)
        observed_peaks = dict(recorder.observed_peaks)
        children_traced = len(recorder.process_children)
        children_unconfirmed = sum(
            1
            for entry in recorder.process_children
            if not entry["reaped"]
        )
        reaped_process_count = recorder.reaped_process_count
        pending_events_end = len(recorder.events)
    trace_info = cleanup_info.get("process_trace", {})
    actual_modes = trace_info.get(
        "modes", {}
    )
    duplicate_violations = dict(
        execution_check.get("duplicate_violations", {})
    )
    execution_verification = dict(execution_check)
    if sample_spool is not None:
        sample_summary = sample_spool.summary()
    else:
        sample_summary = _summarize_samples(samples)
    retention_evidence: dict[str, Any] = {
        "profile": args.retention_profile,
        "runtime_governance_enabled": runtime_governance,
        "collector_compact_enabled": compact_collector,
        "collector": recorder.collector_stats(),
        "manager_stats": {},
        "cold_history_initial": cold_history_initial,
        "cold_history_final": cleanup_info.get(
            "cold_history", {}
        ),
        "sqlite_store_final": cleanup_info.get(
            "cold_history", {}
        ).get("sqlite_store", {}),
        "route_cache": {},
    }
    final_cold_store = (
        cleanup_info.get("cold_history", {}).get("store", {})
        if isinstance(cleanup_info.get("cold_history"), dict)
        else {}
    )
    if isinstance(final_cold_store, dict) and final_cold_store:
        retention_evidence["reliable_history"] = {
            "enabled": bool(
                final_cold_store.get("reliable_history", False)
            ),
            "schema_version": final_cold_store.get(
                "schema_version"
            ),
            "row_count": final_cold_store.get("row_count"),
            "claim_rows": final_cold_store.get("claim_rows"),
            "terminal_rows": final_cold_store.get(
                "terminal_rows"
            ),
            "unknown_rows": final_cold_store.get(
                "unknown_rows"
            ),
            "reliable_claims_total": final_cold_store.get(
                "reliable_claims_total"
            ),
            "reliable_claim_existing_total": (
                final_cold_store.get(
                    "reliable_claim_existing_total"
                )
            ),
            "reliable_claim_conflicts_total": (
                final_cold_store.get(
                    "reliable_claim_conflicts_total"
                )
            ),
            "reliable_finishes_total": final_cold_store.get(
                "reliable_finishes_total"
            ),
            "reliable_finish_failures_total": (
                final_cold_store.get(
                    "reliable_finish_failures_total"
                )
            ),
            "reliable_unknowns_sealed_total": (
                final_cold_store.get(
                    "reliable_unknowns_sealed_total"
                )
            ),
        }
    final_manager_stats = cleanup_info.get(
        "manager_stats_final"
    )
    if isinstance(final_manager_stats, dict):
        retention_evidence["manager_stats"] = (
            final_manager_stats
        )
    else:
        for name, manager in managers.items():
            try:
                retention_evidence["manager_stats"][name] = (
                    manager.stats().to_dict()
                )
            except Exception as exc:
                retention_evidence["manager_stats"][name] = {
                    "error": f"{type(exc).__name__}: {exc}"
                }
    for name, service in services.items():
        try:
            retention_evidence["route_cache"][name] = (
                service.route_cache_stats()
            )
        except Exception as exc:
            retention_evidence["route_cache"][name] = {
                "error": f"{type(exc).__name__}: {exc}"
            }
    sampled_peaks = dict(sample_summary.get("peaks", {}))
    merged_peaks = dict(sampled_peaks)
    for key in (
        "queued_tasks",
        "running_tasks",
        "active_dispatches",
        "live_children",
        "service_connections",
        "active_grants",
        "pending_events",
    ):
        observed_value = observed_peaks.get(key)
        if observed_value is not None:
            merged_peaks[key] = max(
                merged_peaks.get(key) or 0,
                observed_value,
            )
    sample_summary["sampled_peaks"] = sampled_peaks
    sample_summary["peaks"] = merged_peaks
    sample_summary["observed_workload_peaks"] = observed_peaks
    if anomalies:
        failed_checks.append(
            {
                "check": "judgment.no_anomalies",
                "ok": False,
                "detail": f"{anomalies}",
            }
        )
    status = (
        "passed"
        if failure is None
        and not anomalies
        and not failed_checks
        else "failed"
    )
    evidence: dict[str, Any] = {
        "schema_version": 1,
        "tool": "tools-runtime-stability-fault-acceptance",
        "status": status,
        "started_at_utc": started_at_iso,
        "finished_at_utc": finished_at_iso or _utc_now_iso(),
        "environment": {
            "platform": platform.platform(),
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python_version": sys.version,
            "python_implementation": platform.python_implementation(),
            "python_executable": sys.executable,
            "pid": os.getpid(),
            "cpu_count": os.cpu_count(),
            "git_sha": _git_sha(),
            "metrics_source": metrics.source(),
            "isolation": (
                "Only self process metrics and self-created synthetic "
                "temp directory/child processes; no external process "
                "scanning or private data."
            ),
        },
        "parameters": {
            "requested_duration_s": requested_duration,
            "sample_interval_s": float(args.sample_interval),
            "cycle_interval_s": float(args.cycle_interval),
            "auth_interval_s": float(args.auth_interval),
            "queue_interval_s": float(args.queue_interval),
            "sqlite_interval_s": float(args.sqlite_interval),
            "process_interval_s": float(args.process_interval),
            "loop_iterations": state["loop_iterations"],
            "max_frame_bytes": MAX_FRAME_BYTES,
            "retention_profile": args.retention_profile,
            "retention_limits": _retention_limits(
                runtime_governance, compact_collector
            ),
            "manager_main": {
                "max_concurrency": 2,
                "max_queue_size": 4,
                "max_terminal_history": 64,
            },
            "manager_auth": {
                "max_concurrency": 2,
                "max_queue_size": 4,
                "max_terminal_history": 32,
            },
            "manager_sqlite": {
                "max_concurrency": 1,
                "max_queue_size": 2,
                "max_terminal_history": 32,
            },
            "process_executor": {
                "max_processes": 2,
                "terminate_grace_s": 0.05,
                "max_input_bytes": 4096,
                "max_output_bytes": 4096,
            },
        },
        "timing": {
            "monotonic_start": start_mono,
            "monotonic_end": end_mono,
            "monotonic_elapsed_s": round(actual_elapsed, 6),
            "workload_loop_elapsed_s": round(
                loop_elapsed, 6
            ),
            "idle_scenario_extra_s": round(
                max(0.0, actual_elapsed - loop_elapsed), 6
            ),
            "wall_start_epoch_s": start_wall,
            "wall_end_epoch_s": end_wall,
            "wall_elapsed_s": round(wall_elapsed, 6),
            "clock": (
                "time.monotonic for duration/sampling; "
                "time.time + UTC ISO for wall start/end"
            ),
            "covered_requested_duration": (
                actual_elapsed >= requested_duration - 1e-6
            ),
        },
        "workloads": {
            "workload_counts": workload_counts,
            "actual_executions": actual_executions,
            "expected_executions": expected_executions,
            "expected_faults": expected_faults,
            "process_modes_expected": expected_modes,
            "process_modes_actual": actual_modes,
            "process_trace_line_count": trace_info.get(
                "line_count", 0
            ),
            "process_children": (
                None
                if sample_spool is not None
                else recorder.process_children_evidence()
            ),
            "process_children_summary": {
                "traced": children_traced,
                "confirmed_reaped": reaped_process_count,
                "unconfirmed": children_unconfirmed,
            },
            "idle_timeout_requery": state.get(
                "idle_timeout_evidence"
            ),
            "pending_events_end": pending_events_end,
            "observed_peaks": observed_peaks,
            "first_run_rel_s": first_run,
            "last_run_rel_s": last_run,
            "repeat_checks": {
                "unique_executed_values": int(
                    execution_verification.get(
                        "unique_executed_values", 0
                    )
                ),
                "max_executions_per_value": int(
                    execution_verification.get(
                        "max_executions_per_value", 0
                    )
                ),
                "duplicate_execution_violations": duplicate_violations,
                "actual_expected_match": bool(
                    execution_verification.get(
                        "actual_expected_match", False
                    )
                ),
                "unexpected_actual_values": int(
                    execution_verification.get(
                        "unexpected_actual_values", 0
                    )
                ),
                "missing_expected_values": int(
                    execution_verification.get(
                        "missing_expected_values", 0
                    )
                ),
            },
            "anomalies": anomalies,
        },
        "metrics": {
            "sample_count": len(samples),
            "samples": (
                None
                if sample_spool is not None
                else samples
            ),
            "sampling_storage": (
                sample_spool.storage_stats()
                if sample_spool is not None
                else {
                    "mode": "in_memory_list",
                    "sample_count": len(samples),
                    "in_memory_sample_list": True,
                    "retained_sample_dicts": len(samples),
                    "forced_gc_collect_used": False,
                }
            ),
            "summary": sample_summary,
            "post_exit": post_cleanup,
        },
        "reclamation": cleanup_info.get("reclamation", {}),
        "retention": retention_evidence,
        "cold_history": {
            "initial": cold_history_initial,
            "final": cleanup_info.get("cold_history", {}),
        },
        "cleanup": cleanup_info,
        "judgment": {
            "status": status,
            "failure": failure,
            "anomalies": anomalies,
            "check_counts": dict(passed_check_counts),
            "failed_checks": failed_checks,
            "basis": [
                "Real time.monotonic elapsed duration meets requested "
                "duration and wall clock is consistent.",
                "Every required workload category ran repeatedly from "
                "start through near the end of the run.",
                "Side-effect handler counts and trace process mode counts "
                "match expected counts exactly once per identity.",
                "Expected faults were asserted and separated from "
                "unexpected anomalies.",
                "Cleanup receipts show services closed, managers shut "
                "down, executor closed, temp/socket removed, threads and "
                "self-owned child PIDs reaped, and FD count returned near "
                "baseline.",
                "Metrics include first/last/peaks of RSS, CPU, threads, "
                "FDs, children/connections, queues, calls and faults.",
            ],
        },
    }
    result_code = 0
    try:
        if sample_spool is not None:
            sample_spool.close()
        _write_evidence(
            output_path,
            evidence,
            sample_spool=sample_spool,
            process_children_entries=(
                recorder.iter_process_children_evidence()
                if sample_spool is not None
                else None
            ),
        )
    except BaseException as exc:
        print(
            f"stability_acceptance: failed to write evidence "
            f"{output_path}: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        result_code = 1
    else:
        summary = (
            f"status={status} duration={actual_elapsed:.3f}s/"
            f"{requested_duration:.3f}s cycles="
            f"{workload_counts.get('cycles', 0)} "
            f"samples={len(samples)} evidence={output_path}"
        )
        print(summary)
        if status != "passed":
            detail = failure or {"anomalies": anomalies}
            print(
                f"stability_acceptance: FAILED {detail}",
                file=sys.stderr,
            )
            result_code = 1
    finally:
        if sample_spool is not None:
            try:
                sample_spool.close()
            except Exception:
                pass
        if spool_dir is not None:
            try:
                shutil.rmtree(spool_dir)
            except OSError as exc:
                print(
                    "stability_acceptance: sample spool cleanup: "
                    f"{type(exc).__name__}",
                    file=sys.stderr,
                )
                result_code = 1
    return result_code


def main(argv: list[str] | None = None) -> int:

    import warnings as _warnings
    _warnings.filterwarnings("error", category=ResourceWarning)
    args = _parse_args(argv)
    return run_acceptance(args)


if __name__ == "__main__":
    raise SystemExit(main())
