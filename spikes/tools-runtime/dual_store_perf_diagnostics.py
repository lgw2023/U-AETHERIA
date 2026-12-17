#!/usr/bin/env python3
"""Independent synthetic dual-store performance and memory diagnostics.

Runs the same bounded paired host/cold runtime workload against the current
implementation or an external ``--code-root`` containing another
``tools_runtime`` package (for fair before/after comparison).  It reports:

- per-operation wall/CPU cost and chunk variance for paired runtime invoke,
  query, and bounded manager submit/wait paths;
- actual domain-validation passes and SQLite connection/statement counters
  measured in a separate instrumented phase (never used for timed results);
- bounded resource summaries (SQLite pages/bytes/rows, runtime/manager
  retention counters, file descriptors, threads) and cleanup;
- attribution phases comparing host-only, cold-only, paired domain-checked,
  and diagnostic-only paired domain-check-disabled paths;
- optional real-time long-run RSS/CPU/retained-object sampling with
  top live-object deltas and bounded SQLite/runtime counters.

The workload is synthetic and local under a private 0700 temporary directory
inside this worktree directory and is removed on exit.  JSON evidence contains
only counts/timings/status/type names, never local paths, request/tool IDs,
fingerprints, credentials, domain/instance IDs or peer digests.  This tool is
diagnostic only; the ``paired_no_domain_checks`` attribution phase is marked
``diagnostic_only`` and is never a production mode.
"""

from __future__ import annotations

import argparse
import ctypes
import gc
import hashlib
import importlib.util
import json
import math
import os
import platform
import resource
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
TOOL_ID = "diag.echo"
PERMISSION = "diag.run"
HOST_PAGE_SIZE = 4096
HOST_MAX_BYTES = 8 * 1024 * 1024
HOST_MAX_PAGES = 2048
COLD_PAGE_SIZE = 4096
COLD_MAX_BYTES = 32 * 1024 * 1024
COLD_MAX_PAGES = 8192
WARMUP_OPS = 10
SQLITE_CONNECT_KEYS = (
    "sqlite_connect",
    "sql_execute_total",
    "sql_pragma",
    "sql_pragma_user_version",
    "sqlite_master_queries",
    "domain_binding_queries",
    "host_table_queries",
    "cold_table_queries",
    "sql_begin",
    "sql_commit",
    "sql_rollback",
)


class _DiagnosticsFailure(Exception):
    pass


class _CallCounter:
    """Counts synthetic handler executions without retaining request values."""

    __slots__ = ("count",)

    def __init__(self) -> None:
        self.count = 0

    def record(self) -> None:
        self.count += 1

    def __len__(self) -> int:
        return self.count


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


class _ProcessMetrics:
    """Read only this process's own RSS/CPU/FD/thread metrics."""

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
                    fn = lib.proc_pidinfo
                    fn.restype = ctypes.c_int
                    fn.argtypes = [
                        ctypes.c_int,
                        ctypes.c_int,
                        ctypes.c_uint64,
                        ctypes.c_void_p,
                        ctypes.c_int,
                    ]
                    if ctypes.sizeof(_ProcTaskInfo) == 96:
                        self._proc_pidinfo = fn
                        self._proc_taskinfo = _ProcTaskInfo
                        break
                except Exception:
                    continue

    def source(self) -> dict[str, Any]:
        return {
            "platform": sys.platform,
            "rss_source": (
                "libproc.proc_pidinfo(PROC_PIDTASKINFO=4).pti_resident_size"
                if self._proc_pidinfo is not None
                else (
                    "/proc/self/statm fallback"
                    if Path("/proc/self/statm").is_file()
                    else "resource.ru_maxrss peak fallback (no current RSS)"
                )
            ),
            "peak_rss_source": (
                "resource.getrusage(RUSAGE_SELF).ru_maxrss (bytes on macOS)"
            ),
            "cpu_source": "resource.getrusage(RUSAGE_SELF) user/sys seconds",
            "fd_source": (
                "len(os.listdir('/dev/fd')) minus the listing fd"
                if Path("/dev/fd").is_dir()
                else (
                    "len(os.listdir('/proc/self/fd')) minus the listing fd"
                    if Path("/proc/self/fd").is_dir()
                    else "unavailable"
                )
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
        for directory in ("/dev/fd", "/proc/self/fd"):
            try:
                entries = os.listdir(directory)
            except OSError:
                continue
            return max(0, len(entries) - 1)
        return None

    def snapshot(self) -> dict[str, Any]:
        usage = resource.getrusage(resource.RUSAGE_SELF)
        ru_maxrss = int(usage.ru_maxrss)
        peak_bytes = (
            ru_maxrss if sys.platform == "darwin" else ru_maxrss * 1024
        )
        rss_bytes, os_threads = self._darwin_task_metrics()
        if rss_bytes is None:
            try:
                pages = int(
                    Path("/proc/self/statm").read_text().split()[1]
                )
                rss_bytes = pages * os.sysconf("SC_PAGE_SIZE")
            except Exception:
                rss_bytes = None
        if rss_bytes is None:
            rss_bytes = peak_bytes
        return {
            "rss_bytes": int(rss_bytes),
            "peak_rss_bytes": int(max(peak_bytes, int(rss_bytes))),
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


def _cpu_total() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return float(usage.ru_utime) + float(usage.ru_stime)


def _round(value: float, digits: int = 4) -> float:
    return round(float(value), digits)


def _write_json_atomic(path: Path, data: Any) -> None:
    abs_path = os.path.abspath(str(path))
    parent = os.path.dirname(abs_path) or "."
    os.makedirs(parent, exist_ok=True)
    payload = json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    fd, tmp_path = tempfile.mkstemp(
        prefix="." + os.path.basename(abs_path) + ".",
        suffix=".tmp",
        dir=parent,
    )
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, abs_path)
        tmp_path = ""
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _source_identity(root: Path) -> dict[str, Any]:
    package = root / "tools_runtime"
    names = sorted(path.name for path in package.glob("*.py"))
    digest = hashlib.sha256()
    for name in names:
        digest.update(name.encode("utf-8"))
        digest.update(b"\x00")
        digest.update((package / name).read_bytes())
        digest.update(b"\x00")
    return {
        "module_count": len(names),
        "module_names": names,
        "source_digest": digest.hexdigest(),
    }


def _load_runtime(code_root_arg: str | None) -> tuple[Any, Path]:
    root = (
        SCRIPT_DIR
        if code_root_arg is None
        else Path(code_root_arg).expanduser().resolve()
    )
    if not (root / "tools_runtime" / "__init__.py").is_file():
        raise _DiagnosticsFailure(
            "code root does not contain a tools_runtime package"
        )
    if root != SCRIPT_DIR:
        sys.path[:] = [
            str(root),
            *[
                entry
                for entry in sys.path
                if entry
                and Path(entry).resolve() not in (root, SCRIPT_DIR)
            ],
        ]
    import tools_runtime as tr

    return tr, root


def _file_sizes(path: str | Path) -> dict[str, int | None]:
    abs_path = str(path)
    result: dict[str, int | None] = {}
    for label, suffix in (
        ("db_bytes", ""),
        ("journal_bytes", "-journal"),
        ("wal_bytes", "-wal"),
        ("shm_bytes", "-shm"),
    ):
        try:
            result[label] = int(os.stat(abs_path + suffix).st_size)
        except OSError:
            result[label] = None
    return result


def _db_stats(path: str | Path, table: str) -> dict[str, Any]:
    sizes = _file_sizes(path)
    result: dict[str, Any] = {"exists": os.path.exists(path), **sizes}
    if not os.path.exists(path):
        return result
    conn: sqlite3.Connection | None = None
    try:
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        conn = sqlite3.connect(
            uri, uri=True, timeout=0.5, isolation_level=None
        )
        for name, pragma in (
            ("page_size", "page_size"),
            ("page_count", "page_count"),
            ("freelist_count", "freelist_count"),
        ):
            result[name] = int(
                conn.execute(f"PRAGMA {pragma}").fetchone()[0]
            )
        result["row_count"] = int(
            conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        )
    except Exception as exc:
        result["read_error"] = type(exc).__name__
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    return result


def _close_store(store: Any) -> None:
    if store is None:
        return
    close = getattr(store, "close", None)
    if callable(close):
        close()


def _select_runtime_retention(stats: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "cached_requests",
        "full_receipt_requests",
        "sealed_requests",
        "compacted_requests_total",
        "sealed_requests_total",
        "evicted_requests_total",
        "retention_candidates",
        "retention_candidates_peak",
        "retention_candidates_pruned",
        "max_full_receipts",
        "seal_compacted_requests",
        "evict_durable_requests",
        "history_store_enabled",
        "history_keep_terminal",
        "cold_spilled_requests_total",
        "cold_spill_failures_total",
        "cold_spill_skipped_total",
        "reliable_claims_total",
        "reliable_claim_existing_total",
        "reliable_claim_conflicts_total",
        "reliable_finishes_total",
        "reliable_finish_failures_total",
        "reliable_archived_requests_total",
    )
    return {
        key: stats.get(key)
        for key in keys
        if key in stats and isinstance(stats.get(key), (int, float, bool, str, type(None)))
    }


def _select_manager_stats(stats: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "max_concurrency",
        "max_queue_size",
        "max_terminal_history",
        "max_tracked_tasks",
        "tracked_tasks",
        "sealed_tasks",
        "sealed_tasks_total",
        "terminal_tasks",
        "queued_tasks",
        "running_tasks",
        "active_dispatches",
        "cleaning_tasks",
        "waiting_tasks",
        "active_grants",
        "retired_grants",
        "expired_grants",
        "revoked_grants",
        "full_terminal_tasks",
        "reclaimed_tasks",
        "cold_history_rows",
        "cold_spilled_tasks_total",
        "cold_spill_failures_total",
        "cold_spill_skipped_total",
    )
    return {
        key: stats.get(key)
        for key in keys
        if key in stats and isinstance(stats.get(key), (int, float, bool, str, type(None)))
    }


def _object_snapshot() -> dict[str, Any]:
    counts: dict[str, int] = {}
    sizes: dict[str, int] = {}
    for obj in gc.get_objects():
        try:
            cls = type(obj)
            key = f"{cls.__module__.split('.')[-1]}.{cls.__qualname__}"
            counts[key] = counts.get(key, 0) + 1
            sizes[key] = sizes.get(key, 0) + int(sys.getsizeof(obj))
        except Exception:
            continue
    return {"counts": counts, "shallow_bytes": sizes}


def _object_delta(
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    *,
    limit: int = 15,
) -> list[dict[str, Any]]:
    if before is None or after is None:
        return []
    before_counts = before["counts"]
    after_counts = after["counts"]
    before_sizes = before["shallow_bytes"]
    after_sizes = after["shallow_bytes"]
    rows: list[dict[str, Any]] = []
    for key in set(before_counts) | set(after_counts):
        count_delta = after_counts.get(key, 0) - before_counts.get(key, 0)
        size_delta = after_sizes.get(key, 0) - before_sizes.get(key, 0)
        if count_delta == 0 and size_delta == 0:
            continue
        rows.append(
            {
                "type": key,
                "count_before": before_counts.get(key, 0),
                "count_after": after_counts.get(key, 0),
                "count_delta": count_delta,
                "shallow_bytes_before": before_sizes.get(key, 0),
                "shallow_bytes_after": after_sizes.get(key, 0),
                "shallow_bytes_delta": size_delta,
            }
        )
    rows.sort(
        key=lambda row: (
            abs(row["shallow_bytes_delta"]),
            abs(row["count_delta"]),
        ),
        reverse=True,
    )
    return rows[:limit]


def _make_stores(tr: Any, directory: Path, kind: str) -> tuple[Any, Any]:
    host = None
    cold = None
    if kind in ("paired", "paired_no_checks", "host_only"):
        host = tr.SqliteStore(
            str(directory / "host.sqlite3"),
            page_size=HOST_PAGE_SIZE,
            max_bytes=HOST_MAX_BYTES,
            max_pages=HOST_MAX_PAGES,
            journal_reserve_pages=8,
            insert_headroom_pages=2,
            busy_timeout_s=0.05,
        )
    if kind in ("paired", "paired_no_checks", "cold_only"):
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
    if kind in ("paired", "paired_no_checks"):
        bind = tr.pair_runtime_domains(host, cold)
        if bind.get("status") != "ok" or not (
            bind.get("domain_binding") or {}
        ).get("active"):
            raise _DiagnosticsFailure("domain pairing failed")
    return host, cold


def _make_runtime(
    tr: Any, host: Any, cold: Any, kind: str, label: str
) -> tuple[Any, Any, str]:
    calls = _CallCounter()

    def handler(arguments: dict[str, Any], context: Any) -> Any:
        value = int(arguments["value"])
        calls.record()
        return {"value": value}

    options: dict[str, Any] = {
        "cleanup_grace_s": 0.2,
        "max_full_receipts": 64,
        "seal_compacted_requests": True,
    }
    if kind == "host_only":
        options.update(
            store=host,
            evict_durable_requests=True,
        )
    elif kind in ("paired", "paired_no_checks"):
        options.update(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            evict_durable_requests=True,
        )
    elif kind == "cold_only":
        options.update(
            history_store=cold,
            history_keep_terminal=0,
        )
    else:
        raise _DiagnosticsFailure("unknown runtime kind")
    runtime = tr.ToolRuntime(**options)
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
                    handler,
                ),
            ),
        )
    )
    if registration.code != "PLUGIN_REGISTERED":
        raise _DiagnosticsFailure("plugin registration failed")
    started = runtime.start_plugin(plugin_id)
    if started.code != "STARTED":
        raise _DiagnosticsFailure("plugin start failed")
    return runtime, calls, plugin_id


def _invoke_ok(
    tr: Any, runtime: Any, auth: Any, request_id: str, value: int
) -> None:
    receipt = runtime.invoke(
        tr.ToolRequest(request_id, TOOL_ID, {"value": value}), auth
    )
    if (receipt.status, receipt.code) != ("ok", "OK"):
        raise _DiagnosticsFailure(
            f"invoke failed status={receipt.status} code={receipt.code}"
        )


def _query_ok(tr: Any, runtime: Any, auth: Any, request_id: str) -> None:
    status = runtime.query_receipt(request_id, TOOL_ID, auth)
    if status.state != "terminal" or status.code != "OK":
        raise _DiagnosticsFailure(
            f"query failed state={status.state} code={status.code}"
        )


class _CountingConnection:
    __slots__ = ("_conn", "_counts")

    def __init__(self, conn: sqlite3.Connection, counts: dict[str, int]) -> None:
        object.__setattr__(self, "_conn", conn)
        object.__setattr__(self, "_counts", counts)

    def _record(self, sql: Any) -> None:
        counts = object.__getattribute__(self, "_counts")
        if isinstance(sql, bytes):
            try:
                text = sql.decode("utf-8", "replace")
            except Exception:
                text = ""
        else:
            text = str(sql)
        lower = text.lower()
        stripped = lower.lstrip()
        counts["sql_execute_total"] = counts.get("sql_execute_total", 0) + 1
        if stripped.startswith("pragma"):
            counts["sql_pragma"] = counts.get("sql_pragma", 0) + 1
            if "user_version" in lower:
                counts["sql_pragma_user_version"] = (
                    counts.get("sql_pragma_user_version", 0) + 1
                )
        if "sqlite_master" in lower:
            counts["sqlite_master_queries"] = (
                counts.get("sqlite_master_queries", 0) + 1
            )
        if "runtime_domain_binding" in lower:
            counts["domain_binding_queries"] = (
                counts.get("domain_binding_queries", 0) + 1
            )
        if "tool_requests" in lower:
            counts["host_table_queries"] = (
                counts.get("host_table_queries", 0) + 1
            )
        if "cold_history" in lower:
            counts["cold_table_queries"] = (
                counts.get("cold_table_queries", 0) + 1
            )
        if stripped.startswith("begin"):
            counts["sql_begin"] = counts.get("sql_begin", 0) + 1
        elif stripped.startswith("commit") or stripped.startswith("end"):
            counts["sql_commit"] = counts.get("sql_commit", 0) + 1
        elif stripped.startswith("rollback"):
            counts["sql_rollback"] = counts.get("sql_rollback", 0) + 1

    def execute(self, *args: Any, **kwargs: Any) -> Any:
        self._record(args[0] if args else kwargs.get("sql", ""))
        return object.__getattribute__(self, "_conn").execute(
            *args, **kwargs
        )

    def executemany(self, *args: Any, **kwargs: Any) -> Any:
        self._record(args[0] if args else kwargs.get("sql", ""))
        return object.__getattribute__(self, "_conn").executemany(
            *args, **kwargs
        )

    def executescript(self, *args: Any, **kwargs: Any) -> Any:
        self._record(args[0] if args else kwargs.get("sql", ""))
        return object.__getattribute__(self, "_conn").executescript(
            *args, **kwargs
        )

    def __getattr__(self, name: str) -> Any:
        return getattr(object.__getattribute__(self, "_conn"), name)

    def __setattr__(self, name: str, value: Any) -> None:
        setattr(object.__getattribute__(self, "_conn"), name, value)

    def __enter__(self) -> "_CountingConnection":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> Any:
        return object.__getattribute__(self, "_conn").__exit__(
            exc_type, exc, tb
        )


class _Instrumentation:
    """Counts validation calls and sqlite connection/SQL usage; diagnostic only."""

    def __init__(self, tr: Any) -> None:
        import tools_runtime.domain_binding as db
        import tools_runtime.history_store as hs
        import tools_runtime.runtime as rtmod
        import tools_runtime.store as st

        self.counts: dict[str, int] = {}
        self._restore: list[Any] = []
        self._tr = tr

        def wrap(obj: Any, name: str, key: str) -> None:
            original = getattr(obj, name, None)
            if not callable(original):
                return
            counts = self.counts
            key_name = key

            def wrapper(*args: Any, **kwargs: Any) -> Any:
                counts[key_name] = counts.get(key_name, 0) + 1
                return original(*args, **kwargs)

            self._restore.append((obj, name, original, getattr(obj, "__dict__", None)))
            setattr(obj, name, wrapper)

        # Runtime resolves validate_runtime_domain as a module global.
        wrap(rtmod, "validate_runtime_domain", "validate_runtime_domain_calls")
        wrap(db, "validate_runtime_domain", "domain_binding_validate_calls")
        for name in (
            "_inspect_internal",
            "_read_host_snapshot",
            "_read_history_snapshot",
            "_validate_active_pair_fast",
        ):
            wrap(db, name, name + "_calls")
        for cls, name, key in (
            (
                st.SqliteStore,
                "_validate_expected_host_domain_locked",
                "expected_host_lock_checks",
            ),
            (
                hs.SqliteHistoryStore,
                "_validate_expected_history_domain_locked",
                "expected_history_lock_checks",
            ),
        ):
            original = getattr(cls, name, None)
            if callable(original):
                counts = self.counts
                key_name = key

                def make(cls_wrapper: Any, wrapped_key: str) -> Any:
                    def wrapper(*args: Any, **kwargs: Any) -> Any:
                        counts[wrapped_key] = (
                            counts.get(wrapped_key, 0) + 1
                        )
                        return cls_wrapper(*args, **kwargs)

                    return staticmethod(wrapper)

                self._restore.append(
                    (cls, name, cls.__dict__.get(name), None)
                )
                setattr(cls, name, make(original, key_name))
        self._orig_connect = sqlite3.connect
        counts = self.counts

        def counting_connect(*args: Any, **kwargs: Any) -> Any:
            counts["sqlite_connect"] = counts.get("sqlite_connect", 0) + 1
            return _CountingConnection(
                self._orig_connect(*args, **kwargs), counts
            )

        sqlite3.connect = counting_connect  # type: ignore[assignment]

    def reset(self) -> None:
        self.counts.clear()

    def snapshot(self) -> dict[str, int]:
        return {
            key: int(self.counts.get(key, 0))
            for key in (
                *SQLITE_CONNECT_KEYS,
                "validate_runtime_domain_calls",
                "domain_binding_validate_calls",
                "expected_host_lock_checks",
                "expected_history_lock_checks",
                "_inspect_internal_calls",
                "_read_host_snapshot_calls",
                "_read_history_snapshot_calls",
                "_validate_active_pair_fast_calls",
            )
            if self.counts.get(key, 0)
        }

    def close(self) -> None:
        try:
            sqlite3.connect = self._orig_connect  # type: ignore[assignment]
        finally:
            for target, name, original_descriptor, _ in reversed(
                self._restore
            ):
                if isinstance(target, type) and isinstance(
                    original_descriptor, staticmethod
                ):
                    setattr(target, name, original_descriptor)
                else:
                    setattr(target, name, original_descriptor)
            self._restore.clear()


def _per_op(snapshot: dict[str, Any], ops: int) -> dict[str, Any]:
    result: dict[str, Any] = {"ops": ops}
    for key, value in snapshot.items():
        result[key] = value
        result[key + "_per_op"] = _round(
            value / ops, 4
        ) if ops > 0 else None
    return result


def _wait_worker_threads(timeout_s: float = 1.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        leftovers = [
            thread
            for thread in threading.enumerate()
            if thread is not threading.main_thread() and thread.is_alive()
        ]
        if not leftovers:
            return
        time.sleep(0.01)


def _phase_cleanup(
    host: Any,
    cold: Any,
    directory: Path,
    errors: list[str],
) -> dict[str, Any]:
    try:
        _close_store(host)
    except Exception as exc:
        errors.append(f"host close: {type(exc).__name__}")
    try:
        _close_store(cold)
    except Exception as exc:
        errors.append(f"cold close: {type(exc).__name__}")
    _wait_worker_threads()
    try:
        shutil.rmtree(directory)
    except Exception as exc:
        if directory.exists():
            errors.append(f"phase cleanup: {type(exc).__name__}")
    return {"dir_removed": not directory.exists()}


def _run_workload(
    tr: Any,
    temp_root: Path,
    args: argparse.Namespace,
    metrics: _ProcessMetrics,
    errors: list[str],
) -> dict[str, Any]:
    directory = temp_root / "workload"
    directory.mkdir(mode=0o700)
    host, cold = _make_stores(tr, directory, "paired")
    runtime, calls, _ = _make_runtime(
        tr, host, cold, "paired", "workload"
    )
    auth = tr.Authorization.of(PERMISSION)
    try:
        for index in range(min(WARMUP_OPS, max(1, args.invokes))):
            _invoke_ok(tr, runtime, auth, f"diag-w-warm-{index:04d}", index)
        if args.object_audit:
            object_before = _object_snapshot()
        else:
            object_before = None
        invoke_chunks: list[dict[str, Any]] = []
        total_wall = 0.0
        total_cpu = 0.0
        base = args.invokes // max(1, args.repeat)
        remainder = args.invokes % max(1, args.repeat)
        offset = 0
        for chunk_index in range(max(1, args.repeat)):
            count = base + (1 if chunk_index < remainder else 0)
            if count <= 0:
                continue
            before = metrics.snapshot()
            wall_start = time.perf_counter()
            cpu_start = _cpu_total()
            for index in range(offset, offset + count):
                _invoke_ok(
                    tr,
                    runtime,
                    auth,
                    f"diag-w-inv-{index:07d}",
                    index,
                )
            wall = time.perf_counter() - wall_start
            cpu = _cpu_total() - cpu_start
            after = metrics.snapshot()
            total_wall += wall
            total_cpu += cpu
            invoke_chunks.append(
                {
                    "chunk": chunk_index,
                    "ops": count,
                    "wall_s": _round(wall, 6),
                    "cpu_s": _round(cpu, 6),
                    "wall_ms_per_op": _round(wall / count * 1000.0, 4),
                    "cpu_ms_per_op": _round(cpu / count * 1000.0, 4),
                    "rss_before_bytes": before["rss_bytes"],
                    "rss_after_bytes": after["rss_bytes"],
                    "peak_rss_after_bytes": after["peak_rss_bytes"],
                    "fds_before": before["fds"],
                    "fds_after": after["fds"],
                    "threads_python_after": after["threads_python"],
                }
            )
            offset += count
        query_chunks: list[dict[str, Any]] = []
        q_base = args.queries // max(1, args.repeat)
        q_remainder = args.queries % max(1, args.repeat)
        q_offset = 0
        for chunk_index in range(max(1, args.repeat)):
            count = q_base + (1 if chunk_index < q_remainder else 0)
            if count <= 0:
                continue
            before = metrics.snapshot()
            wall_start = time.perf_counter()
            cpu_start = _cpu_total()
            for index in range(q_offset, q_offset + count):
                request_index = index % max(1, args.invokes)
                _query_ok(
                    tr,
                    runtime,
                    auth,
                    f"diag-w-inv-{request_index:07d}",
                )
            wall = time.perf_counter() - wall_start
            cpu = _cpu_total() - cpu_start
            after = metrics.snapshot()
            query_chunks.append(
                {
                    "chunk": chunk_index,
                    "ops": count,
                    "wall_s": _round(wall, 6),
                    "cpu_s": _round(cpu, 6),
                    "wall_ms_per_op": _round(wall / count * 1000.0, 4),
                    "cpu_ms_per_op": _round(cpu / count * 1000.0, 4),
                    "rss_before_bytes": before["rss_bytes"],
                    "rss_after_bytes": after["rss_bytes"],
                    "fds_before": before["fds"],
                    "fds_after": after["fds"],
                }
            )
            q_offset += count
        if args.object_audit:
            object_after = _object_snapshot()
        else:
            object_after = None
        retention = _select_runtime_retention(runtime.retention_stats())
        # The handler records every warmup + timed invoke; verify timed count.
        if len(calls) != min(WARMUP_OPS, max(1, args.invokes)) + args.invokes:
            raise _DiagnosticsFailure("handler execution count mismatch")
        host_stats = _db_stats(host.path, "tool_requests")
        cold_stats = _db_stats(cold.path, "cold_history")
        cold_full = cold.stats()
        bounded = {
            "host": host_stats,
            "cold": cold_stats,
            "cold_pool": {
                key: cold_full.get(key)
                for key in (
                    "reliable_history",
                    "schema_version",
                    "row_count",
                    "page_count",
                    "file_bytes",
                    "freelist_count",
                    "can_accept_new",
                    "domain_binding",
                )
                if key in cold_full
            },
            "runtime_retention": retention,
            "limits": {
                "host_max_bytes": HOST_MAX_BYTES,
                "host_max_pages": HOST_MAX_PAGES,
                "cold_max_bytes": COLD_MAX_BYTES,
                "cold_max_pages": COLD_MAX_PAGES,
                "history_keep_terminal": 0,
                "max_full_receipts": 64,
                "seal_compacted_requests": True,
                "evict_durable_requests": True,
            },
        }
    finally:
        cleanup = _phase_cleanup(host, cold, directory, errors)
    invoke_chunk_cpu = [c["cpu_ms_per_op"] for c in invoke_chunks]
    invoke_chunk_wall = [c["wall_ms_per_op"] for c in invoke_chunks]
    query_chunk_wall = [c["wall_ms_per_op"] for c in query_chunks]
    def _spread(values: list[float]) -> dict[str, Any]:
        if not values:
            return {"samples": 0}
        mean = sum(values) / len(values)
        var = sum((v - mean) ** 2 for v in values) / len(values)
        return {
            "samples": len(values),
            "min": _round(min(values), 4),
            "max": _round(max(values), 4),
            "mean": _round(mean, 4),
            "stddev": _round(math.sqrt(var), 4),
        }
    return {
        "invokes": args.invokes,
        "queries": args.queries,
        "warmup_invokes": min(WARMUP_OPS, max(1, args.invokes)),
        "invoke_wall_ms_per_op": _round(
            total_wall / max(1, args.invokes) * 1000.0, 4
        ),
        "invoke_cpu_ms_per_op": _round(
            total_cpu / max(1, args.invokes) * 1000.0, 4
        ),
        "invoke_chunks": invoke_chunks,
        "query_chunks": query_chunks,
        "invoke_chunk_variance": {
            "wall_ms_per_op": _spread(invoke_chunk_wall),
            "cpu_ms_per_op": _spread(invoke_chunk_cpu),
        },
        "query_chunk_variance": {
            "wall_ms_per_op": _spread(query_chunk_wall),
        },
        "handler_executions": len(calls),
        "bounded_resources": bounded,
        "object_audit": {
            "enabled": bool(args.object_audit),
            "forced_gc_collect": False,
            "top_deltas": _object_delta(
                object_before, object_after
            ),
        },
        "cleanup": cleanup,
    }


def _run_manager_workload(
    tr: Any,
    temp_root: Path,
    args: argparse.Namespace,
    metrics: _ProcessMetrics,
    errors: list[str],
) -> dict[str, Any]:
    if args.manager_tasks <= 0:
        return {"enabled": False, "tasks": 0}
    directory = temp_root / "manager"
    directory.mkdir(mode=0o700)
    host, cold = _make_stores(tr, directory, "paired")
    runtime, calls, _ = _make_runtime(
        tr, host, cold, "paired", "manager"
    )
    auth = tr.Authorization.of(PERMISSION)
    manager = tr.AsyncTaskManager(
        runtime,
        max_concurrency=2,
        max_queue_size=4,
        shutdown_timeout_s=2.0,
        max_terminal_history=64,
        seal_terminal_tasks=True,
        compact_retired_grants=True,
        max_retired_grants=2048,
        max_tracked_tasks=512,
        history_store=cold,
        history_keep_terminal=0,
    )
    try:
        for index in range(2):
            req = tr.ToolRequest(
                f"diag-m-warm-{index:04d}", TOOL_ID, {"value": index}
            )
            submitted = manager.submit_task(req, auth)
            if not submitted.accepted:
                raise _DiagnosticsFailure("manager warmup submit failed")
            waited = manager.wait_task(
                req.request_id, TOOL_ID, auth, timeout_s=3.0
            )
            if (waited.state, waited.code) != ("terminal", "OK"):
                raise _DiagnosticsFailure("manager warmup wait failed")
        before = metrics.snapshot()
        wall_start = time.perf_counter()
        cpu_start = _cpu_total()
        for index in range(args.manager_tasks):
            req = tr.ToolRequest(
                f"diag-m-task-{index:06d}", TOOL_ID, {"value": index}
            )
            submitted = manager.submit_task(req, auth)
            if not submitted.accepted:
                raise _DiagnosticsFailure(
                    f"manager submit failed state={submitted.state}"
                )
            waited = manager.wait_task(
                req.request_id, TOOL_ID, auth, timeout_s=3.0
            )
            if (waited.state, waited.code) != ("terminal", "OK"):
                raise _DiagnosticsFailure(
                    f"manager wait failed state={waited.state} code={waited.code}"
                )
        wall = time.perf_counter() - wall_start
        cpu = _cpu_total() - cpu_start
        after = metrics.snapshot()
        manager_stats = _select_manager_stats(
            manager.stats().to_dict()
        )
        retention = _select_runtime_retention(runtime.retention_stats())
        host_stats = _db_stats(host.path, "tool_requests")
        cold_stats = _db_stats(cold.path, "cold_history")
        result = {
            "enabled": True,
            "tasks": args.manager_tasks,
            "warmup_tasks": 2,
            "wall_s": _round(wall, 6),
            "cpu_s": _round(cpu, 6),
            "wall_ms_per_task": _round(
                wall / args.manager_tasks * 1000.0, 4
            ),
            "cpu_ms_per_task": _round(
                cpu / args.manager_tasks * 1000.0, 4
            ),
            "rss_before_bytes": before["rss_bytes"],
            "rss_after_bytes": after["rss_bytes"],
            "fds_before": before["fds"],
            "fds_after": after["fds"],
            "manager_stats": manager_stats,
            "runtime_retention": retention,
            "handler_executions": len(calls),
            "bounded_resources": {
                "host": host_stats,
                "cold": cold_stats,
            },
        }
    finally:
        shutdown = manager.shutdown(timeout_s=2.0)
        cleanup = _phase_cleanup(host, cold, directory, errors)
    result["shutdown"] = {
        "status": getattr(shutdown, "status", None),
        "code": getattr(shutdown, "code", None),
        "unfinished_tasks": getattr(shutdown, "unfinished_tasks", None),
        "lingering_workers": getattr(shutdown, "lingering_workers", None),
    }
    result["cleanup"] = cleanup
    return result


def _run_counters(
    tr: Any,
    temp_root: Path,
    args: argparse.Namespace,
    errors: list[str],
) -> dict[str, Any]:
    directory = temp_root / "counters"
    directory.mkdir(mode=0o700)
    result: dict[str, Any] = {}
    host = None
    cold = None
    manager = None
    manager_host = None
    manager_cold = None
    manager_dir = None
    inst: Any = None
    try:
        # Install sqlite3/validation instrumentation BEFORE creating stores
        # so cached read-only connections opened by an optimized runtime are
        # counted consistently with baseline fresh connections.
        inst = _Instrumentation(tr)
        host, cold = _make_stores(tr, directory, "paired")
        runtime, calls, _ = _make_runtime(
            tr, host, cold, "paired", "counters"
        )
        auth = tr.Authorization.of(PERMISSION)
        for index in range(WARMUP_OPS):
            _invoke_ok(
                tr, runtime, auth, f"diag-c-warm-{index:04d}", index
            )
        inst.reset()

        def run_invokes(count: int) -> None:
            for index in range(count):
                _invoke_ok(
                    tr,
                    runtime,
                    auth,
                    f"diag-c-inv-{index:07d}",
                    index,
                )

        run_invokes(args.counter_ops)
        result["invoke"] = _per_op(
            inst.snapshot(), args.counter_ops
        )
        result["invoke"]["warmup_invokes"] = WARMUP_OPS
        result["invoke"]["handler_executions"] = len(calls)

        def run_queries(count: int) -> None:
            for index in range(count):
                _query_ok(
                    tr,
                    runtime,
                    auth,
                    f"diag-c-inv-{index % max(1, args.counter_ops):07d}",
                )

        inst.reset()
        run_queries(args.counter_ops)
        result["query"] = _per_op(
            inst.snapshot(), args.counter_ops
        )

        manager_dir = temp_root / "counters-manager"
        manager_dir.mkdir(mode=0o700)
        manager_host, manager_cold = _make_stores(
            tr, manager_dir, "paired"
        )
        manager_runtime, manager_calls, _ = _make_runtime(
            tr,
            manager_host,
            manager_cold,
            "paired",
            "counters-manager",
        )
        manager = tr.AsyncTaskManager(
            manager_runtime,
            max_concurrency=2,
            max_queue_size=4,
            shutdown_timeout_s=2.0,
            max_terminal_history=64,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
            max_retired_grants=2048,
            max_tracked_tasks=512,
            history_store=manager_cold,
            history_keep_terminal=0,
        )
        for index in range(2):
            req = tr.ToolRequest(
                f"diag-cm-warm-{index:04d}",
                TOOL_ID,
                {"value": index},
            )
            manager_rt = manager.submit_task(req, auth)
            if not manager_rt.accepted:
                raise _DiagnosticsFailure(
                    "counter manager warmup submit"
                )
            waited = manager.wait_task(
                req.request_id, TOOL_ID, auth, timeout_s=3.0
            )
            if (waited.state, waited.code) != ("terminal", "OK"):
                raise _DiagnosticsFailure(
                    "counter manager warmup wait"
                )
        counter_manager_ops = max(1, min(5, args.counter_ops))
        inst.reset()
        for index in range(counter_manager_ops):
            req = tr.ToolRequest(
                f"diag-cm-task-{index:06d}",
                TOOL_ID,
                {"value": index},
            )
            submitted = manager.submit_task(req, auth)
            if not submitted.accepted:
                raise _DiagnosticsFailure("counter manager submit")
            waited = manager.wait_task(
                req.request_id, TOOL_ID, auth, timeout_s=3.0
            )
            if (waited.state, waited.code) != ("terminal", "OK"):
                raise _DiagnosticsFailure("counter manager wait")
        result["manager_task"] = _per_op(
            inst.snapshot(), counter_manager_ops
        )
        result["manager_task"]["tasks"] = counter_manager_ops
        result["manager_task"]["warmup_tasks"] = 2
        result["manager_task"]["handler_executions"] = len(
            manager_calls
        )
        result["counter_definition"] = {
            "instrumented_separately_from_timing": True,
            "sql_counters": (
                "Python sqlite3.connect proxy counts SQL calls per "
                "operation including cached connections created under "
                "instrumentation; not kernel syscalls"
            ),
            "expected_lock_checks": (
                "host/cold write-lock expected-domain validation "
                "method calls"
            ),
            "validate_calls": (
                "runtime/domain validate_runtime_domain invocations"
            ),
            "diagnostic_only": True,
        }
    finally:
        if inst is not None:
            try:
                inst.close()
            except Exception:
                pass
        if manager is not None:
            try:
                manager.shutdown(timeout_s=2.0)
            except Exception:
                pass
        if host is not None or cold is not None:
            _phase_cleanup(host, cold, directory, errors)
        if manager_dir is not None:
            _phase_cleanup(
                manager_host, manager_cold, manager_dir, errors
            )
    return result


def _run_attribution_phase(
    tr: Any,
    temp_root: Path,
    name: str,
    ops: int,
    metrics: _ProcessMetrics,
    errors: list[str],
) -> dict[str, Any]:
    directory = temp_root / f"attr-{name}"
    directory.mkdir(mode=0o700)
    store_kind = (
        "host_only"
        if name == "host_only"
        else "cold_only"
        if name == "cold_only"
        else "paired"
    )
    host, cold = _make_stores(tr, directory, store_kind)
    runtime_kind = (
        "paired_no_checks"
        if name == "paired_no_domain_checks"
        else "paired"
        if name == "paired_domain"
        else name
    )
    runtime, calls, _ = _make_runtime(
        tr, host, cold, runtime_kind, f"attr-{name}"
    )
    auth = tr.Authorization.of(PERMISSION)
    validate_calls = {"count": 0}
    if name == "paired_no_domain_checks":
        runtime._dual_domain_failure = (  # type: ignore[attr-defined]
            lambda **kwargs: None
        )
    else:
        import tools_runtime.runtime as rtmod
        import tools_runtime.domain_binding as db

        original_runtime = getattr(rtmod, "validate_runtime_domain", None)
        original_db = getattr(db, "validate_runtime_domain", None)
        if callable(original_runtime) and callable(original_db):
            def wrap_runtime(*args: Any, **kwargs: Any) -> Any:
                validate_calls["count"] += 1
                return original_runtime(*args, **kwargs)

            def wrap_db(*args: Any, **kwargs: Any) -> Any:
                validate_calls["count"] += 1
                return original_db(*args, **kwargs)

            rtmod.validate_runtime_domain = wrap_runtime  # type: ignore[attr-defined]
            db.validate_runtime_domain = wrap_db  # type: ignore[attr-defined]
        else:
            original_runtime = None
            original_db = None
    warmup_invokes = min(WARMUP_OPS, max(1, ops))
    try:
        for index in range(warmup_invokes):
            _invoke_ok(
                tr, runtime, auth, f"diag-a-{name}-warm-{index:04d}", index
            )
        if name != "paired_no_domain_checks":
            validate_calls["count"] = 0
        before = metrics.snapshot()
        wall_start = time.perf_counter()
        cpu_start = _cpu_total()
        for index in range(ops):
            _invoke_ok(
                tr,
                runtime,
                auth,
                f"diag-a-{name}-{index:07d}",
                index,
            )
        wall = time.perf_counter() - wall_start
        cpu = _cpu_total() - cpu_start
        after = metrics.snapshot()
        retention = _select_runtime_retention(runtime.retention_stats())
        host_stats = (
            _db_stats(host.path, "tool_requests")
            if host is not None
            else None
        )
        cold_stats = (
            _db_stats(cold.path, "cold_history")
            if cold is not None
            else None
        )
        result = {
            "name": name,
            "diagnostic_only": name == "paired_no_domain_checks",
            "runtime_kind": runtime_kind,
            "store_kind": store_kind,
            "ops": ops,
            "wall_s": _round(wall, 6),
            "cpu_s": _round(cpu, 6),
            "wall_ms_per_op": _round(wall / ops * 1000.0, 4),
            "cpu_ms_per_op": _round(cpu / ops * 1000.0, 4),
            "rss_before_bytes": before["rss_bytes"],
            "rss_after_bytes": after["rss_bytes"],
            "rss_delta_bytes": after["rss_bytes"] - before["rss_bytes"],
            "peak_rss_after_bytes": after["peak_rss_bytes"],
            "fds_before": before["fds"],
            "fds_after": after["fds"],
            "validate_calls_per_op": _round(
                validate_calls["count"] / max(1, ops), 4
            )
            if name != "paired_no_domain_checks"
            else 0.0,
            "handler_executions": len(calls),
            "warmup_invokes": warmup_invokes,
            "runtime_retention": retention,
            "host_db": host_stats,
            "cold_db": cold_stats,
        }
    finally:
        if name != "paired_no_domain_checks" and (
            "original_runtime" in locals()
        ):
            try:
                import tools_runtime.runtime as rtmod
                import tools_runtime.domain_binding as db

                rtmod.validate_runtime_domain = original_runtime  # type: ignore[attr-defined]
                db.validate_runtime_domain = original_db  # type: ignore[attr-defined]
            except Exception:
                pass
        cleanup = _phase_cleanup(host, cold, directory, errors)
    result["cleanup"] = cleanup
    return result


def _run_attribution(
    tr: Any,
    temp_root: Path,
    args: argparse.Namespace,
    metrics: _ProcessMetrics,
    errors: list[str],
) -> dict[str, Any]:
    if args.attribution_ops <= 0:
        return {"enabled": False, "ops_per_phase": 0, "phases": []}
    phases: list[dict[str, Any]] = []
    for name in (
        "host_only",
        "cold_only",
        "paired_domain",
        "paired_no_domain_checks",
    ):
        phases.append(
            _run_attribution_phase(
                tr,
                temp_root,
                name,
                args.attribution_ops,
                metrics,
                errors,
            )
        )
    by_name = {phase["name"]: phase for phase in phases}
    paired = by_name["paired_domain"]
    no_checks = by_name["paired_no_domain_checks"]
    host_only = by_name["host_only"]
    cold_only = by_name["cold_only"]
    return {
        "enabled": True,
        "ops_per_phase": args.attribution_ops,
        "phases": phases,
        "comparisons": {
            "paired_minus_host_only_cpu_ms_per_op": _round(
                paired["cpu_ms_per_op"] - host_only["cpu_ms_per_op"],
                4,
            ),
            "paired_minus_cold_only_cpu_ms_per_op": _round(
                paired["cpu_ms_per_op"] - cold_only["cpu_ms_per_op"],
                4,
            ),
            "paired_minus_no_domain_checks_cpu_ms_per_op": _round(
                paired["cpu_ms_per_op"] - no_checks["cpu_ms_per_op"],
                4,
            ),
            "paired_minus_no_domain_checks_wall_ms_per_op": _round(
                paired["wall_ms_per_op"] - no_checks["wall_ms_per_op"],
                4,
            ),
            "paired_validate_calls_per_op": paired[
                "validate_calls_per_op"
            ],
            "no_domain_checks_validate_calls_per_op": 0.0,
            "note": (
                "paired_no_domain_checks is diagnostic-only: it disables "
                "runtime domain-check calls to isolate their cost and is "
                "never a production mode."
            ),
        },
    }


def _run_long(
    tr: Any,
    temp_root: Path,
    args: argparse.Namespace,
    metrics: _ProcessMetrics,
    errors: list[str],
) -> dict[str, Any]:
    if args.duration <= 0:
        return {"enabled": False}
    scenario = args.long_scenario
    directory = temp_root / "long"
    directory.mkdir(mode=0o700)
    store_kind = (
        "host_only"
        if scenario == "host_only"
        else "cold_only"
        if scenario == "cold_only"
        else "paired"
    )
    host, cold = _make_stores(tr, directory, store_kind)
    runtime_kind = (
        "paired_no_checks"
        if scenario == "paired_no_domain_checks"
        else scenario
    )
    runtime, calls, _ = _make_runtime(
        tr, host, cold, runtime_kind, "long"
    )
    auth = tr.Authorization.of(PERMISSION)
    if scenario == "paired_no_domain_checks":
        runtime._dual_domain_failure = (  # type: ignore[attr-defined]
            lambda **kwargs: None
        )
    samples: list[dict[str, Any]] = []
    try:
        for index in range(min(5, max(1, args.counter_ops))):
            _invoke_ok(
                tr, runtime, auth, f"diag-long-warm-{index:04d}", index
            )
        if args.object_audit:
            object_before = _object_snapshot()
        else:
            object_before = None
        start_metrics = metrics.snapshot()
        start_wall = time.perf_counter()
        start_cpu = _cpu_total()
        start_mono = time.monotonic()
        next_sample = start_mono + args.sample_interval
        invokes = 0
        queries = 0
        last_request_id = "diag-long-warm-0000"

        def take_sample(label: str) -> dict[str, Any]:
            snap = metrics.snapshot()
            retention = _select_runtime_retention(
                runtime.retention_stats()
            )
            return {
                "label": label,
                "t_rel_s": _round(time.monotonic() - start_mono, 4),
                "rss_bytes": snap["rss_bytes"],
                "peak_rss_bytes": snap["peak_rss_bytes"],
                "cpu_total_s": snap["cpu_total_s"],
                "fds": snap["fds"],
                "threads_os": snap["threads_os"],
                "threads_python": snap["threads_python"],
                "invokes": invokes,
                "queries": queries,
                "host_file": _file_sizes(host.path)
                if host is not None
                else None,
                "cold_file": _file_sizes(cold.path)
                if cold is not None
                else None,
                "runtime_retention": retention,
            }

        samples.append(take_sample("start"))
        while True:
            now = time.monotonic()
            if now - start_mono >= args.duration:
                break
            request_id = f"diag-long-inv-{invokes:08d}"
            _invoke_ok(tr, runtime, auth, request_id, invokes)
            invokes += 1
            last_request_id = request_id
            if args.long_query_every > 0 and (
                invokes % args.long_query_every == 0
            ):
                _query_ok(tr, runtime, auth, last_request_id)
                queries += 1
            now = time.monotonic()
            if now >= next_sample:
                samples.append(take_sample("periodic"))
                next_sample = max(
                    next_sample + args.sample_interval,
                    now + args.sample_interval,
                )
        end_metrics = metrics.snapshot()
        end_cpu = _cpu_total()
        end_wall = time.perf_counter()
        samples.append(take_sample("end"))
        if args.object_audit:
            object_after = _object_snapshot()
        else:
            object_after = None
        host_stats = (
            _db_stats(host.path, "tool_requests")
            if host is not None
            else None
        )
        cold_stats = (
            _db_stats(cold.path, "cold_history")
            if cold is not None
            else None
        )
        cold_full = cold.stats() if cold is not None else None
        rss_values = [item["rss_bytes"] for item in samples]
        rss_start = samples[0]["rss_bytes"]
        rss_end = samples[-1]["rss_bytes"]
        elapsed = max(0.0, end_wall - start_wall)
        # Simple least-squares slope over periodic/end samples.
        points = [
            (
                float(item["t_rel_s"]),
                float(item["rss_bytes"]),
            )
            for item in samples
        ]
        if len(points) >= 2:
            mean_x = sum(x for x, _ in points) / len(points)
            mean_y = sum(y for _, y in points) / len(points)
            denom = sum((x - mean_x) ** 2 for x, _ in points)
            slope = (
                sum(
                    (x - mean_x) * (y - mean_y)
                    for x, y in points
                )
                / denom
                if denom > 0
                else 0.0
            )
        else:
            slope = 0.0
        result = {
            "enabled": True,
            "scenario": scenario,
            "diagnostic_only": scenario == "paired_no_domain_checks",
            "duration_requested_s": args.duration,
            "duration_elapsed_s": _round(elapsed, 6),
            "sample_interval_s": args.sample_interval,
            "long_query_every": args.long_query_every,
            "invokes": invokes,
            "queries": queries,
            "operations": invokes + queries,
            "handler_executions": len(calls),
            "wall_ms_per_invoke": _round(
                elapsed / max(1, invokes) * 1000.0, 4
            ),
            "cpu_ms_per_invoke": _round(
                (end_cpu - start_cpu) / max(1, invokes) * 1000.0, 4
            ),
            "rss_start_bytes": rss_start,
            "rss_end_bytes": rss_end,
            "rss_delta_bytes": rss_end - rss_start,
            "rss_min_bytes": min(rss_values),
            "rss_max_bytes": max(rss_values),
            "rss_slope_bytes_per_s": _round(slope, 3),
            "fds_start": start_metrics["fds"],
            "fds_end": end_metrics["fds"],
            "threads_start": start_metrics["threads_python"],
            "threads_end": end_metrics["threads_python"],
            "samples": samples,
            "runtime_retention": _select_runtime_retention(
                runtime.retention_stats()
            ),
            "host_db": host_stats,
            "cold_db": cold_stats,
            "cold_pool": {
                key: cold_full.get(key)
                for key in (
                    "reliable_history",
                    "schema_version",
                    "row_count",
                    "page_count",
                    "file_bytes",
                    "freelist_count",
                    "can_accept_new",
                    "domain_binding",
                )
                if isinstance(cold_full, dict) and key in cold_full
            }
            if cold_full is not None
            else None,
            "object_audit": {
                "enabled": bool(args.object_audit),
                "forced_gc_collect": False,
                "top_deltas": _object_delta(
                    object_before, object_after
                ),
            },
        }
    finally:
        cleanup = _phase_cleanup(host, cold, directory, errors)
    result["cleanup"] = cleanup
    return result


def _load_stability_module() -> Any:
    name = "_dsdiag_stability_acceptance"
    existing = sys.modules.get(name)
    if existing is not None:
        return existing
    path = SCRIPT_DIR / "stability_acceptance.py"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise _DiagnosticsFailure("stability collector module unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        raise _DiagnosticsFailure(
            "stability collector module failed to load"
        ) from None
    return module


def _deep_size_bytes(
    value: Any, *, seen: set[int] | None = None
) -> int:
    if seen is None:
        seen = set()
    obj_id = id(value)
    if obj_id in seen:
        return 0
    seen.add(obj_id)
    size = int(sys.getsizeof(value))
    if isinstance(value, dict):
        for key, item in value.items():
            size += _deep_size_bytes(key, seen=seen)
            size += _deep_size_bytes(item, seen=seen)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            size += _deep_size_bytes(item, seen=seen)
    elif hasattr(value, "__slots__"):
        for slot in value.__slots__:
            try:
                size += _deep_size_bytes(
                    getattr(value, slot), seen=seen
                )
            except AttributeError:
                continue
    return size


def _collector_sample_payload(
    sa: Any,
    metrics: Any,
    index: int,
    manager_stats: dict[str, Any],
) -> dict[str, Any]:
    """Build a stability-shaped full sample payload for collector attribution.

    Uses actual stability ``_SelfMetrics.sample()`` fields and actual
    ``AsyncTaskManager.stats().to_dict()`` nested manager snapshots with the
    same scalar/collection categories as stability take_sample.
    """
    sample_metrics = metrics.sample()
    value = index + 1
    payload: dict[str, Any] = dict(sample_metrics)
    payload.update(
        {
            "label": "periodic" if index else "start",
            "wall_utc": "2000-01-01T00:00:00.000000Z",
            "t_rel_s": round(index * 5.0, 6),
            "loop_iterations": index * 4,
            "cycles": index * 2,
            "workload_counts": {
                "cycles": index * 2,
                "lost_reply": index,
                "malformed_frame": index,
                "contention": index,
                "auth_revoke": index,
                "auth_expire": index,
                "queue_capacity": index,
                "process_cancel": index,
                "process_normal": index,
            },
            "actual_executions": {
                "soak.echo": value * 2,
                "soak.hold": value,
                "soak.auth_hold": value,
                "soak.sqlite": value,
            },
            "expected_faults_seen": {
                "auth_expired_denied": value,
                "auth_revoked_denied": value,
                "auth_switch_denied": value,
                "idle_connection_timeout": value,
                "ipc_malformed_json": value,
                "lost_reply_requeried": value,
                "process_cancel": value,
                "process_crash_unknown": value,
                "process_failure_sanitized": value,
                "process_hold_cancel": value,
                "queue_full": value,
                "sqlite_unavailable_query": value,
                "sqlite_unavailable_submit": value,
            },
            "executor_active": 0,
            "executor_started": index * 4,
            "executor_exited": index * 4,
            "live_children": 0,
            "force_kills": 0,
            "service_connections": {"auth": 1, "main": 2, "sqlite": 1},
            "total_service_connections": 4,
            "service_threads": {"auth": 1, "main": 2, "sqlite": 1},
            "queued_tasks": 0,
            "running_tasks": 0,
            "active_dispatches": 0,
            "tracked_tasks": 0,
            "active_grants": 0,
            "pending_events": 0,
            "confirmed_reaped_children": index * 4,
            "sealed_tasks": 0,
            "sealed_tasks_total": index * 2,
            "retired_grants": 0,
            "runtime_full_receipts": 0,
            "runtime_sealed_requests": 0,
            "runtime_evicted_requests_total": index * 2,
            "runtime_retention_candidates": 0,
            "runtime_retention_candidates_peak": 1,
            "runtime_retention_candidates_pruned": 0,
            "route_cache_entries": 16,
            "route_cache_evictions": 0,
            "cold_history_enabled": True,
            "cold_history_rows": index * 2,
            "cold_store_error": None,
            "cold_spilled_tasks_total": index * 2,
            "cold_claim_rows": 1,
            "cold_terminal_rows": max(0, index * 2 - 1),
            "cold_unknown_rows": 1,
            "reliable_history_enabled": True,
            "reliable_claims_total": index * 2,
            "reliable_claim_existing_total": 0,
            "reliable_claim_conflicts_total": 0,
            "reliable_finishes_total": max(0, index * 2 - 1),
            "reliable_finish_failures_total": 0,
            "reliable_unknowns_sealed_total": 0,
            "cold_spill_failures_total": 0,
            "cold_spill_blocked_capacity_total": 0,
            "cold_capacity_rejections_total": 0,
            "cold_queries_total": index * 3,
            "cold_duplicates_total": index,
            "cold_conflicts_total": 0,
            "history_store_page_count": 16 + index // 8,
            "history_store_freelist_count": 0,
            "history_store_db_bytes": (16 + index // 8) * 4096,
            "history_store_file_bytes": (16 + index // 8) * 4096,
            "history_store_journal_bytes": None,
            "history_store_wal_bytes": None,
            "history_store_shm_bytes": None,
            "history_store_max_bytes": 32 * 1024 * 1024,
            "history_store_max_pages": 8192,
            "history_store_effective_page_limit": 8192,
            "history_store_can_accept_new": True,
            "sqlite_store_page_count": 8 + index // 16,
            "sqlite_store_freelist_count": 0,
            "sqlite_store_file_bytes": (8 + index // 16) * 4096,
            "sqlite_store_row_count": index * 2,
            "sqlite_store_capacity_rejections": 0,
            "sqlite_store_can_accept_new": True,
            "sqlite_store_error": None,
            "managers": {
                "main": dict(manager_stats),
                "auth": dict(manager_stats),
                "sqlite": dict(manager_stats),
            },
        }
    )
    return payload


def _run_collector_attribution(
    tr: Any,
    temp_root: Path,
    args: argparse.Namespace,
    metrics: _ProcessMetrics,
    errors: list[str],
    workload: dict[str, Any],
    manager_result: dict[str, Any],
    attribution: dict[str, Any],
) -> dict[str, Any]:
    sa = _load_stability_module()
    directory = temp_root / "collector-attribution"
    directory.mkdir(mode=0o700)
    host = None
    cold = None
    manager = None
    try:
        # Obtain one actual AsyncTaskManager.stats().to_dict() shape.
        host, cold = _make_stores(tr, directory, "paired")
        runtime, _, _ = _make_runtime(
            tr, host, cold, "paired", "collector-probe"
        )
        manager = tr.AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=1,
            shutdown_timeout_s=2.0,
            max_terminal_history=4,
            history_store=cold,
            history_keep_terminal=0,
        )
        manager_stats = manager.stats().to_dict()
        manager.shutdown(timeout_s=2.0)
        manager = None
        _phase_cleanup(host, cold, directory, errors)
        host = None
        cold = None

        sample_count = max(0, int(args.collector_samples))
        process_records = max(0, int(args.collector_process_records))
        sample_metrics = sa._SelfMetrics()

        # Legacy in-memory sample retention probe (same full-shaped payload).
        before_legacy = metrics.snapshot()
        cpu_before = _cpu_total()
        wall_before = time.perf_counter()
        legacy_samples = [
            _collector_sample_payload(
                sa, sample_metrics, index, manager_stats
            )
            for index in range(sample_count)
        ]
        legacy_wall = time.perf_counter() - wall_before
        legacy_cpu = _cpu_total() - cpu_before
        after_legacy = metrics.snapshot()
        legacy_deep = _deep_size_bytes(legacy_samples)
        legacy_serialized = sum(
            len(
                json.dumps(
                    sample,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            for sample in legacy_samples
        )
        sample_fields = (
            len(legacy_samples[0]) if legacy_samples else 0
        )
        del legacy_samples

        # Actual stability sample spool: append the same full-shaped payloads,
        # verify complete round-trip count/keys/first/last, measure bytes/CPU.
        spool_path = temp_root / "collector-samples.jsonl"
        cpu_before = _cpu_total()
        wall_before = time.perf_counter()
        spool = sa._SampleSpool(spool_path)
        for index in range(sample_count):
            spool.append(
                _collector_sample_payload(
                    sa, sample_metrics, index, manager_stats
                )
            )
        spool.close()
        spool_wall = time.perf_counter() - wall_before
        spool_cpu = _cpu_total() - cpu_before
        spool_roundtrip_ok = False
        if sample_count == 0:
            spool_roundtrip_ok = len(spool) == 0
        else:
            lines = list(spool.iter_lines())
            first_line = json.loads(lines[0]) if lines else None
            last_line = json.loads(lines[-1]) if lines else None
            summary = spool.summary()
            spool_roundtrip_ok = bool(
                len(lines) == sample_count
                and first_line == summary.get("first")
                and last_line == summary.get("last")
                and all(
                    set(json.loads(line)) == set(first_line or {})
                    for line in lines
                )
            )
        spool_stats = spool.storage_stats()
        summary = spool.summary()
        spool_retained_deep = _deep_size_bytes([spool, summary])
        spool_file_bytes = spool.spool_bytes
        try:
            spool_path.unlink()
        except OSError:
            errors.append("collector sample spool unlink")

        # Actual stability compact/legacy collector ledger + process records.
        compact_recorder = sa._Recorder(compact=True)
        legacy_recorder = sa._Recorder(compact=False)
        for index in range(sample_count):
            for recorder in (compact_recorder, legacy_recorder):
                recorder.expect_execution("collector.probe", index)
                recorder.record_execution("collector.probe", index)
        compact_ledger = compact_recorder.collector_stats()
        legacy_ledger = legacy_recorder.collector_stats()

        compact_proc = sa._Recorder(compact=True)
        legacy_proc = sa._Recorder(compact=False)
        trace_parts: list[str] = []
        for index in range(process_records):
            pid = 200000 + index
            mode = "normal"
            compact_entry = compact_proc.register_process_child(
                pid, mode
            )
            compact_proc.mark_process_child_reaped(
                compact_entry, round(index * 0.1, 6)
            )
            legacy_entry = legacy_proc.register_process_child(
                pid, mode
            )
            legacy_proc.mark_process_child_reaped(
                legacy_entry, round(index * 0.1, 6)
            )
            trace_parts.append(f"{pid} {mode}\n")
        compact_proc_deep = _deep_size_bytes(
            compact_proc.process_children
        )
        legacy_proc_deep = _deep_size_bytes(
            legacy_proc.process_children
        )
        compact_evidence_json = sum(
            len(
                json.dumps(
                    entry,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            for entry in compact_proc.iter_process_children_evidence()
        )
        trace_text = "".join(trace_parts)
        trace_file_bytes = len(trace_text.encode("utf-8"))
        trace_raw_lines = trace_text.splitlines()
        trace_list_deep = _deep_size_bytes(trace_raw_lines)
        trace_line_count = len(trace_raw_lines)

        runtime_summary = {
            "paired_invoke_cpu_ms_per_op": workload.get(
                "invoke_cpu_ms_per_op"
            ),
            "paired_invoke_wall_ms_per_op": workload.get(
                "invoke_wall_ms_per_op"
            ),
            "manager_task_cpu_ms": manager_result.get(
                "cpu_ms_per_task"
            ),
            "paired_minus_no_domain_checks_cpu_ms_per_op": (
                (attribution.get("comparisons") or {}).get(
                    "paired_minus_no_domain_checks_cpu_ms_per_op"
                )
            ),
        }
        result = {
            "enabled": True,
            "mode": "in_process_stability_collector_probe",
            "forced_gc_collect_used": False,
            "collector_scope": (
                "actual stability_acceptance._SampleSpool, _Recorder "
                "(_ProcessChild slots/legacy dict), _SelfMetrics.sample(), "
                "and actual AsyncTaskManager.stats snapshot; synthetic "
                "stability-shaped full sample payloads for retention "
                "attribution; no forced gc.collect and no hidden metrics"
            ),
            "runtime": runtime_summary,
            "samples": {
                "count": sample_count,
                "sample_fields": sample_fields,
                "legacy_in_memory": {
                    "retained_deep_bytes": legacy_deep,
                    "serialized_compact_bytes": legacy_serialized,
                    "build_wall_s": _round(legacy_wall, 6),
                    "build_cpu_s": _round(legacy_cpu, 6),
                    "rss_before_bytes": before_legacy["rss_bytes"],
                    "rss_after_bytes": after_legacy["rss_bytes"],
                    "rss_delta_bytes": (
                        after_legacy["rss_bytes"]
                        - before_legacy["rss_bytes"]
                    ),
                },
                "spooled": {
                    "retained_deep_bytes": spool_retained_deep,
                    "storage": spool_stats,
                    "build_wall_s": _round(spool_wall, 6),
                    "build_cpu_s": _round(spool_cpu, 6),
                    "roundtrip_all_samples_verified": spool_roundtrip_ok,
                    "spool_file_bytes": spool_file_bytes,
                },
                "retained_bytes_reduction": (
                    legacy_deep - spool_retained_deep
                ),
                "retained_ratio_legacy_over_spool": (
                    _round(
                        legacy_deep / spool_retained_deep, 4
                    )
                    if spool_retained_deep > 0
                    else None
                ),
            },
            "collector_ledger": {
                "count": sample_count,
                "compact": compact_ledger,
                "legacy_entries": {
                    "execution_values_entries": legacy_ledger.get(
                        "execution_values_entries"
                    ),
                    "expected_values_entries": legacy_ledger.get(
                        "expected_values_entries"
                    ),
                },
            },
            "process_children": {
                "count": process_records,
                "compact_slots_retained_deep_bytes": compact_proc_deep,
                "legacy_dict_retained_deep_bytes": legacy_proc_deep,
                "compact_evidence_json_bytes": compact_evidence_json,
                "compact_profile_storage": "slots_without_dict",
                "legacy_profile_storage": "dict_per_child",
            },
            "trace": {
                "line_count": trace_line_count,
                "file_bytes": trace_file_bytes,
                "raw_list_transient_deep_bytes": trace_list_deep,
                "retained_in_evidence": False,
                "evidence_retains": (
                    "line_count, invalid_line_count, modes and "
                    "confirmed/reaped child checks; full trace file stays "
                    "in private temp dir until cleanup"
                ),
            },
            "comparison": {
                "runtime_measured_separately_in": (
                    "workload/manager/attribution phases and long_run"
                ),
                "collector_sample_retained_deep_bytes": (
                    spool_retained_deep
                ),
                "legacy_sample_retained_deep_bytes": legacy_deep,
                "collector_process_retained_deep_bytes": (
                    compact_proc_deep
                ),
                "collector_trace_retained_bytes": 0,
                "note": (
                    "stability evidence additionally reports "
                    "metrics.sampling_storage and cleanup.process_trace; "
                    "long stability runs can be re-run externally without "
                    "any forced gc.collect."
                ),
            },
        }
        if not spool_roundtrip_ok:
            raise _DiagnosticsFailure(
                "collector spool round-trip verification failed"
            )
        return result
    finally:
        if manager is not None:
            try:
                manager.shutdown(timeout_s=2.0)
            except Exception:
                pass
        if host is not None or cold is not None:
            _phase_cleanup(host, cold, directory, errors)
        elif directory.exists():
            try:
                shutil.rmtree(directory)
            except Exception:
                errors.append("collector attribution cleanup")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Synthetic dual-store performance/memory diagnostics; writes "
            "sanitized JSON to --output and cleans its own temp directory."
        )
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Path for sanitized JSON evidence (not inside the temp dir).",
    )
    parser.add_argument(
        "--code-root",
        default=None,
        help=(
            "Optional directory containing tools_runtime to measure "
            "(e.g. a baseline copy); defaults to this script's directory."
        ),
    )
    parser.add_argument("--invokes", type=int, default=300)
    parser.add_argument("--queries", type=int, default=300)
    parser.add_argument("--manager-tasks", type=int, default=20)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--counter-ops", type=int, default=50)
    parser.add_argument("--attribution-ops", type=int, default=100)
    parser.add_argument(
        "--duration",
        type=float,
        default=0.0,
        help="Real monotonic long-run seconds (0 disables).",
    )
    parser.add_argument("--sample-interval", type=float, default=10.0)
    parser.add_argument(
        "--long-scenario",
        choices=(
            "paired",
            "paired_no_domain_checks",
            "host_only",
            "cold_only",
        ),
        default="paired",
    )
    parser.add_argument(
        "--long-query-every",
        type=int,
        default=4,
        help="Query one completed request every N invokes (0 disables).",
    )
    parser.add_argument(
        "--object-audit",
        action="store_true",
        help=(
            "Capture live-object type deltas at phase boundaries without "
            "forcing gc.collect (slightly perturbs memory sampling)."
        ),
    )
    parser.add_argument(
        "--collector-samples",
        type=int,
        default=360,
        help=(
            "Full stability-shaped samples for legacy-vs-spool collector "
            "retention attribution (default 360 ~= 1800s at 5s)."
        ),
    )
    parser.add_argument(
        "--collector-process-records",
        type=int,
        default=2400,
        help=(
            "Process-child records for collector retention attribution "
            "(default 2400 ~= 1800s default process cadence)."
        ),
    )
    return parser


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = _build_parser()
    args = parser.parse_args(argv)
    for name in (
        "invokes",
        "queries",
        "manager_tasks",
        "repeat",
        "counter_ops",
        "attribution_ops",
        "long_query_every",
        "collector_samples",
        "collector_process_records",
    ):
        value = getattr(args, name)
        if value < 0:
            parser.error(f"--{name.replace('_', '-')} must be >= 0")
    if args.invokes < 1:
        parser.error("--invokes must be >= 1")
    if args.repeat < 1:
        parser.error("--repeat must be >= 1")
    if args.counter_ops < 1:
        parser.error("--counter-ops must be >= 1")
    if not math.isfinite(args.duration) or args.duration < 0:
        parser.error("--duration must be finite and >= 0")
    if not math.isfinite(args.sample_interval) or args.sample_interval < 0.2:
        parser.error("--sample-interval must be finite and >= 0.2")
    if not str(args.output).strip():
        parser.error("--output must be non-empty")
    if Path(args.output).expanduser().is_dir():
        parser.error("--output must not be an existing directory")
    return args


def run_diagnostics(args: argparse.Namespace) -> dict[str, Any]:
    output_path = Path(args.output).expanduser()
    if not output_path.is_absolute():
        output_path = Path.cwd() / output_path
    output_path = output_path.resolve(strict=False)
    temp_root = Path(
        tempfile.mkdtemp(prefix=".dsdiag-", dir=str(SCRIPT_DIR))
    )
    os.chmod(temp_root, 0o700)
    if output_path == temp_root.resolve() or temp_root.resolve() in output_path.parents:
        shutil.rmtree(temp_root, ignore_errors=True)
        raise _DiagnosticsFailure("--output must not be inside the temp directory")
    errors: list[str] = []
    failed_checks: list[str] = []
    metrics = _ProcessMetrics()
    cleanup: dict[str, Any] = {}
    baseline_fds = metrics.snapshot()["fds"]
    baseline_threads = {
        thread.ident
        for thread in threading.enumerate()
        if thread.ident is not None
    }
    tr: Any = None
    collector_attribution: dict[str, Any] | None = None
    started = time.monotonic()
    try:
        tr, code_root = _load_runtime(args.code_root)
        identity = _source_identity(code_root)
        workload = _run_workload(
            tr, temp_root, args, metrics, errors
        )
        manager = _run_manager_workload(
            tr, temp_root, args, metrics, errors
        )
        counters = _run_counters(
            tr, temp_root, args, errors
        )
        attribution = _run_attribution(
            tr, temp_root, args, metrics, errors
        )
        long_run = _run_long(
            tr, temp_root, args, metrics, errors
        )
        collector_attribution = _run_collector_attribution(
            tr,
            temp_root,
            args,
            metrics,
            errors,
            workload,
            manager,
            attribution,
        )
    finally:
        _wait_worker_threads(1.0)
        try:
            shutil.rmtree(temp_root)
        except Exception as exc:
            if temp_root.exists():
                errors.append(f"temp cleanup: {type(exc).__name__}")
        final_metrics = metrics.snapshot()
        lingering_threads = sorted(
            thread.name
            for thread in threading.enumerate()
            if thread.ident is not None
            and thread.ident not in baseline_threads
            and thread is not threading.current_thread()
        )
        cleanup = {
            "temp_dir_removed": not temp_root.exists(),
            "baseline_fds": baseline_fds,
            "final_fds": final_metrics["fds"],
            "fd_count_returns_to_baseline": (
                baseline_fds is not None
                and final_metrics["fds"] == baseline_fds
            ),
            "lingering_thread_names": lingering_threads,
            "errors": list(errors),
        }
    if not cleanup["temp_dir_removed"]:
        failed_checks.append("cleanup.temp_dir_removed")
    if cleanup["errors"]:
        failed_checks.append("cleanup.errors_empty")
    if not cleanup["fd_count_returns_to_baseline"]:
        failed_checks.append("cleanup.fd_count_returns_to_baseline")
    if lingering_threads:
        failed_checks.append("cleanup.no_lingering_threads")
    if tr is not None:
        if workload["invoke_wall_ms_per_op"] <= 0:
            failed_checks.append("workload.invoke_cost_positive")
        if workload["handler_executions"] != (
            workload["warmup_invokes"] + args.invokes
        ):
            failed_checks.append("workload.handler_executions")
        if manager.get("enabled"):
            expected_manager_handlers = (
                manager.get("tasks", 0)
                + manager.get("warmup_tasks", 0)
            )
            if manager.get("handler_executions", -1) != (
                expected_manager_handlers
            ):
                failed_checks.append("manager.handler_executions")
            shutdown = manager.get("shutdown") or {}
            if (
                shutdown.get("status") != "ok"
                or shutdown.get("code") != "SHUTDOWN_COMPLETE"
                or shutdown.get("unfinished_tasks") != 0
                or shutdown.get("lingering_workers") != 0
            ):
                failed_checks.append("manager.shutdown_clean")
        counters = counters or {}
        invoke_counters = counters.get("invoke") or {}
        if invoke_counters:
            if invoke_counters.get("handler_executions", -1) != (
                invoke_counters.get("warmup_invokes", WARMUP_OPS)
                + args.counter_ops
            ):
                failed_checks.append(
                    "counters.invoke_handler_executions"
                )
        manager_counters = counters.get("manager_task") or {}
        if manager_counters:
            if manager_counters.get("handler_executions", -1) != (
                manager_counters.get("tasks", 0)
                + manager_counters.get("warmup_tasks", 0)
            ):
                failed_checks.append(
                    "counters.manager_task_handler_executions"
                )
        if attribution.get("enabled"):
            phases = attribution.get("phases") or []
            if not phases:
                failed_checks.append("attribution.phases_present")
            for phase in phases:
                if phase.get("handler_executions", -1) != (
                    phase.get("warmup_invokes", WARMUP_OPS)
                    + phase.get("ops", 0)
                ):
                    failed_checks.append(
                        f"attribution.{phase.get('name')}.handler_executions"
                    )
        if long_run.get("enabled"):
            if long_run["duration_elapsed_s"] < args.duration - 0.25:
                failed_checks.append("long_run.duration_elapsed")
            long_warmup = min(5, max(1, args.counter_ops))
            if long_run["handler_executions"] != (
                long_run["invokes"] + long_warmup
            ):
                failed_checks.append("long_run.handler_executions")
    else:
        failed_checks.append("runtime.loaded")
    elapsed = time.monotonic() - started
    status = "passed" if not failed_checks else "failed"
    evidence: dict[str, Any] = {
        "schema_version": 1,
        "tool": "tools-runtime-dual-store-perf-diagnostics",
        "status": status,
        "elapsed_s": _round(elapsed, 4),
        "failed_checks": failed_checks,
        "parameters": {
            "invokes": args.invokes,
            "queries": args.queries,
            "manager_tasks": args.manager_tasks,
            "repeat": args.repeat,
            "counter_ops": args.counter_ops,
            "attribution_ops": args.attribution_ops,
            "duration_s": args.duration,
            "sample_interval_s": args.sample_interval,
            "long_scenario": args.long_scenario,
            "long_query_every": args.long_query_every,
            "object_audit": bool(args.object_audit),
            "collector_samples": args.collector_samples,
            "collector_process_records": args.collector_process_records,
            "warmup_ops": WARMUP_OPS,
            "capacity": {
                "host_page_size": HOST_PAGE_SIZE,
                "host_max_bytes": HOST_MAX_BYTES,
                "host_max_pages": HOST_MAX_PAGES,
                "cold_page_size": COLD_PAGE_SIZE,
                "cold_max_bytes": COLD_MAX_BYTES,
                "cold_max_pages": COLD_MAX_PAGES,
            },
            "retention": {
                "max_full_receipts": 64,
                "seal_compacted_requests": True,
                "evict_durable_requests": True,
                "history_keep_terminal": 0,
            },
        },
        "environment": {
            "platform": platform.platform(),
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python_version": sys.version,
            "python_implementation": platform.python_implementation(),
            "pid": os.getpid(),
            "cpu_count": os.cpu_count(),
            "metrics_source": metrics.source(),
            "code_identity": identity if tr is not None else None,
            "isolation": (
                "Synthetic local data under a private 0700 directory "
                "inside the worktree; self-only process metrics; no "
                "network, private data or external process inspection."
            ),
        },
        "workload": workload if tr is not None else None,
        "manager": manager if tr is not None else None,
        "validation_io_counters": counters if tr is not None else None,
        "attribution": attribution if tr is not None else None,
        "long_run": long_run if tr is not None else None,
        "collector_attribution": collector_attribution,
        "cleanup": cleanup,
    }
    _write_json_atomic(output_path, evidence)
    return evidence


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        evidence = run_diagnostics(args)
    except _DiagnosticsFailure as exc:
        print(f"dual_store_perf_diagnostics: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        # Sanitized failure text: no local paths.
        print(
            "dual_store_perf_diagnostics: unexpected failure "
            f"type={type(exc).__name__}",
            file=sys.stderr,
        )
        return 2
    print(
        f"dual_store_perf_diagnostics: {evidence['status']} "
        f"elapsed={evidence['elapsed_s']:.3f}s "
        f"failed={evidence['failed_checks']} output={args.output}"
    )
    return 0 if evidence["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
