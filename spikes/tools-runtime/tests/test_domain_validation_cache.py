from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent
for _entry in (str(TESTS_DIR), str(ROOT_DIR)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    ParamSpec,
    PluginSpec,
    SqliteHistoryStore,
    SqliteStore,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
    pair_runtime_domains,
)
import tools_runtime.domain_binding as domain_binding  # noqa: E402
from tools_runtime.domain_binding import (  # noqa: E402
    _domain_exception_diagnostic,
    _raw_inspect_domain,
    validate_runtime_domain,
)
from durable_test_support import start_plugin  # noqa: E402

TOOL_ID = "cache.domain.tool"
PERMISSION = "cache.domain.run"
AUTH = Authorization.of(PERMISSION)
FP = hashlib.sha256(b'{"value":1}').hexdigest()


def _sha(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _domain_row(path: str | os.PathLike[str]) -> tuple[Any, ...]:
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            "SELECT singleton, role, domain_id, state, binding_version, "
            "instance_id, peer_instance_digest "
            "FROM runtime_domain_binding"
        ).fetchone()
        assert row is not None
        return tuple(row)
    finally:
        conn.close()


def _atomic_copy(source: Path, target: Path) -> None:
    staged = Path(str(target) + ".stage")
    shutil.copy2(source, staged)
    os.replace(staged, target)


def _count_rows(path: str | os.PathLike[str], table: str) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return int(
            conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        )
    finally:
        conn.close()


def _same_inode_same_size_swap(target: Path, source: Path) -> None:
    """Overwrite target in place with source DB bytes, same size/change counter.

    Restores atime/mtime to make the stat check harder while ctime/size
    remain changed on POSIX; SQLite file change counter and version-valid-for
    bytes are copied from the original so a stale SQLite page cache would
    otherwise accept its old snapshot.
    """
    original_stat = os.stat(target)
    original = target.read_bytes()
    foreign = source.read_bytes()
    if len(original) != len(foreign):
        raise AssertionError(
            f"same-size swap fixture mismatch {len(original)} != {len(foreign)}"
        )
    replaced = bytearray(foreign)
    replaced[24:28] = original[24:28]
    replaced[92:96] = original[92:96]
    with open(target, "r+b") as handle:
        handle.seek(0)
        handle.write(replaced)
        handle.flush()
        os.fsync(handle.fileno())
    os.utime(
        target,
        ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns),
    )
    current_stat = os.stat(target)
    if (
        current_stat.st_dev,
        current_stat.st_ino,
        current_stat.st_size,
    ) != (
        original_stat.st_dev,
        original_stat.st_ino,
        original_stat.st_size,
    ):
        raise AssertionError("swap fixture did not preserve inode/size")


class _FailOnceConnection:
    def __init__(
        self,
        inner: sqlite3.Connection,
        predicate: Any,
        exception: BaseException,
    ) -> None:
        self._inner = inner
        self._predicate = predicate
        self._exception = exception
        self._fired = False

    def execute(self, sql: Any, *args: Any, **kwargs: Any) -> Any:
        text = str(sql) if not isinstance(sql, bytes) else sql.decode()
        if not self._fired and self._predicate(text):
            self._fired = True
            raise self._exception
        return self._inner.execute(sql, *args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class DomainValidationCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.mkdtemp(prefix=".dvc", dir=str(ROOT_DIR))
        os.chmod(temp, 0o700)
        self.addCleanup(
            lambda: shutil.rmtree(temp, ignore_errors=True)
        )
        self.tmp = Path(temp)
        self.stores: list[Any] = []
        self.runtimes: list[ToolRuntime] = []

    def tearDown(self) -> None:
        for store in self.stores:
            close = getattr(store, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass
        super().tearDown()

    def _pair(
        self,
        name: str,
        *,
        bind: bool = True,
        busy_timeout_s: float = 0.05,
    ) -> tuple[SqliteStore, SqliteHistoryStore]:
        host = SqliteStore(
            str(self.tmp / f"{name}-host.sqlite3"),
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            busy_timeout_s=busy_timeout_s,
        )
        cold = SqliteHistoryStore(
            str(self.tmp / f"{name}-cold.sqlite3"),
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=busy_timeout_s,
        )
        self.stores.extend((host, cold))
        if bind:
            report = pair_runtime_domains(host, cold)
            self.assertEqual(report["status"], "ok", report)
        return host, cold

    def _runtime(
        self, host: SqliteStore, cold: SqliteHistoryStore, calls: list[int]
    ) -> ToolRuntime:
        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            calls.append(value)
            return {"value": value}

        runtime = ToolRuntime(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        self.runtimes.append(runtime)
        start_plugin(
            runtime,
            PluginSpec(
                f"cache-plugin-{len(self.runtimes)}",
                (
                    ToolSpec(
                        TOOL_ID,
                        "Synthetic cache validation tool.",
                        {"value": ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=3.0,
                    ),
                ),
            ),
        )
        return runtime

    def test_cached_fast_validation_rechecks_binding_and_schema_every_call(
        self,
    ) -> None:
        host, cold = self._pair("inplace")
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        first = runtime.invoke(
            ToolRequest("cache-1", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertEqual((first.status, first.code), ("ok", "OK"))
        cached = host._domain_read_conn
        self.assertIsNotNone(cached)
        second = runtime.invoke(
            ToolRequest("cache-2", TOOL_ID, {"value": 2}), AUTH
        )
        self.assertEqual((second.status, second.code), ("ok", "OK"))
        self.assertIs(host._domain_read_conn, cached)
        self.assertEqual(calls, [1, 2])
        # Repeated read-only validations without intervening writes reuse the
        # cached connection; each invoke's host writes invalidate/reopen it
        # through the file signature check above.
        validation_code, _ = validate_runtime_domain(host, cold)
        self.assertIsNone(validation_code)
        reused = host._domain_read_conn
        self.assertIsNotNone(reused)
        validation_code, _ = validate_runtime_domain(host, cold)
        self.assertIsNone(validation_code)
        self.assertIs(host._domain_read_conn, reused)
        original = _domain_row(host.path)
        original_cold = _domain_row(cold.path)

        # Same-inode external SQLite commit mutating the binding row must be
        # observed immediately despite the cached read-only connection.
        conn = sqlite3.connect(host.path)
        try:
            conn.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (b"Z" * 32,),
            )
            conn.commit()
        finally:
            conn.close()
        rejected = runtime.invoke(
            ToolRequest("cache-3", TOOL_ID, {"value": 3}), AUTH
        )
        self.assertEqual(rejected.code, "STORE_UNTRUSTED")
        self.assertEqual(calls, [1, 2])
        conn = sqlite3.connect(host.path)
        try:
            conn.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (original[2],),
            )
            conn.commit()
        finally:
            conn.close()
        restored = runtime.invoke(
            ToolRequest("cache-4", TOOL_ID, {"value": 4}), AUTH
        )
        self.assertEqual((restored.status, restored.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 2, 4])

        # State/role changes and zero/multi metadata rows are never treated
        # as a cache hit or unbound.
        conn = sqlite3.connect(host.path)
        try:
            conn.execute(
                "UPDATE runtime_domain_binding SET state = 'prepared' "
                "WHERE singleton = 1"
            )
            conn.commit()
        finally:
            conn.close()
        prepared = runtime.invoke(
            ToolRequest("cache-5", TOOL_ID, {"value": 5}), AUTH
        )
        self.assertEqual(prepared.code, "STORE_UNTRUSTED")
        conn = sqlite3.connect(host.path)
        try:
            conn.execute(
                "UPDATE runtime_domain_binding SET state = 'active' "
                "WHERE singleton = 1"
            )
            conn.commit()
        finally:
            conn.close()
        # Schema DDL / extra object / user_version tamper in the same inode.
        conn = sqlite3.connect(host.path)
        try:
            conn.execute(
                "CREATE TABLE unexpected_cache_probe (id INTEGER)"
            )
            conn.commit()
        finally:
            conn.close()
        extra = runtime.invoke(
            ToolRequest("cache-6", TOOL_ID, {"value": 6}), AUTH
        )
        self.assertEqual(extra.code, "STORE_UNTRUSTED")
        conn = sqlite3.connect(host.path)
        try:
            conn.execute("DROP TABLE unexpected_cache_probe")
            conn.execute("PRAGMA user_version = 99")
            conn.commit()
        finally:
            conn.close()
        version_reject = runtime.invoke(
            ToolRequest("cache-7", TOOL_ID, {"value": 7}), AUTH
        )
        self.assertEqual(version_reject.code, "STORE_UNTRUSTED")
        conn = sqlite3.connect(host.path)
        try:
            conn.execute("PRAGMA user_version = 2")
            conn.commit()
        finally:
            conn.close()
        recovered = runtime.invoke(
            ToolRequest("cache-8", TOOL_ID, {"value": 8}), AUTH
        )
        self.assertEqual((recovered.status, recovered.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 2, 4, 8])
        self.assertEqual(_domain_row(cold.path), original_cold)
        # Zero-row metadata table (same inode) rejects and is not unbound.
        conn = sqlite3.connect(host.path)
        try:
            conn.execute("DELETE FROM runtime_domain_binding")
            conn.commit()
        finally:
            conn.close()
        zero = runtime.invoke(
            ToolRequest("cache-9", TOOL_ID, {"value": 9}), AUTH
        )
        self.assertEqual(zero.code, "STORE_UNTRUSTED")
        self.assertEqual(calls, [1, 2, 4, 8])

    def test_cached_host_connection_invalidates_on_replace_delete_truncate_and_close(
        self,
    ) -> None:
        host, cold = self._pair("lifecycle")
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        self.assertEqual(
            runtime.invoke(
                ToolRequest("life-1", TOOL_ID, {"value": 1}), AUTH
            ).code,
            "OK",
        )
        cached = host._domain_read_conn
        self.assertIsNotNone(cached)
        original_host = self.tmp / "life-original-host"
        shutil.copy2(host.path, original_host)

        # Same-path replacement with a foreign active host (new inode):
        # cached connection must not be reused for the new file.
        foreign_host, _ = self._pair("lifecycle-foreign")
        _atomic_copy(Path(foreign_host.path), Path(host.path))
        replaced = runtime.invoke(
            ToolRequest("life-2", TOOL_ID, {"value": 3}), AUTH
        )
        self.assertEqual(replaced.code, "STORE_UNTRUSTED")
        self.assertIsNot(host._domain_read_conn, cached)
        with self.assertRaises(sqlite3.ProgrammingError):
            cached.execute("SELECT 1")
        _atomic_copy(original_host, Path(host.path))
        restored = runtime.invoke(
            ToolRequest("life-3", TOOL_ID, {"value": 4}), AUTH
        )
        self.assertEqual((restored.status, restored.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 4])
        current = host._domain_read_conn
        self.assertIsNotNone(current)

        # Deleting the previously cached file closes the cached connection
        # and never recreates the host file.
        os.replace(host.path, self.tmp / "life-host-moved")
        missing = runtime.invoke(
            ToolRequest("life-4", TOOL_ID, {"value": 5}), AUTH
        )
        self.assertIn(
            missing.code,
            ("STORAGE_UNAVAILABLE", "STORE_UNTRUSTED"),
        )
        self.assertIsNone(host._domain_read_conn)
        self.assertFalse(os.path.exists(host.path))
        self.assertEqual(calls, [1, 4])
        _atomic_copy(original_host, Path(host.path))
        after_missing = runtime.invoke(
            ToolRequest("life-5", TOOL_ID, {"value": 6}), AUTH
        )
        self.assertEqual((after_missing.status, after_missing.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 4, 6])

        # Same-inode truncation to zero bytes closes the cached connection
        # and fails closed.
        conn = sqlite3.connect(host.path)
        try:
            conn.execute("SELECT 1")
        finally:
            conn.close()
        with open(host.path, "wb"):
            pass
        truncated = runtime.invoke(
            ToolRequest("life-6", TOOL_ID, {"value": 7}), AUTH
        )
        self.assertEqual(truncated.code, "STORE_UNTRUSTED")
        self.assertIsNone(host._domain_read_conn)
        self.assertEqual(calls, [1, 4, 6])
        _atomic_copy(original_host, Path(host.path))
        after_truncate = runtime.invoke(
            ToolRequest("life-7", TOOL_ID, {"value": 8}), AUTH
        )
        self.assertEqual((after_truncate.status, after_truncate.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 4, 6, 8])
        # Deterministic close releases the cached connection; maintenance
        # also closes it before VACUUM and reopens on the next validation.
        active = host._domain_read_conn
        self.assertIsNotNone(active)
        host.close()
        self.assertIsNone(host._domain_read_conn)
        with self.assertRaises(sqlite3.ProgrammingError):
            active.execute("SELECT 1")
        after_close = runtime.invoke(
            ToolRequest("life-8", TOOL_ID, {"value": 9}), AUTH
        )
        self.assertEqual((after_close.status, after_close.code), ("ok", "OK"))
        maintenance = host.maintenance(vacuum=True)
        self.assertEqual(maintenance["status"], "ok")
        self.assertIsNone(host._domain_read_conn)
        after_vacuum = runtime.invoke(
            ToolRequest("life-9", TOOL_ID, {"value": 10}), AUTH
        )
        self.assertEqual((after_vacuum.status, after_vacuum.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 4, 6, 8, 9, 10])

    def test_cached_validation_thread_safety_external_lock_and_readonly(
        self,
    ) -> None:
        host, cold = self._pair("threads")
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)

        # Concurrent invocations on the same paired host/cold handles must
        # safely reuse/refresh the cached read-only connection.
        barrier = threading.Barrier(4)
        receipts: list[Any] = []
        errors: list[BaseException] = []
        lock = threading.Lock()

        def worker(worker_id: int) -> None:
            try:
                barrier.wait(timeout=3.0)
                local = []
                for index in range(5):
                    local.append(
                        runtime.invoke(
                            ToolRequest(
                                f"thread-{worker_id}-{index}",
                                TOOL_ID,
                                {"value": worker_id * 5 + index},
                            ),
                            AUTH,
                        )
                    )
                with lock:
                    receipts.extend(local)
            except BaseException as exc:
                with lock:
                    errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=(index,))
            for index in range(4)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10.0)
            self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(receipts), 20)
        self.assertEqual(
            {receipt.code for receipt in receipts}, {"OK"}
        )
        self.assertEqual(len(calls), 20)
        self.assertEqual(getattr(cold, "_claim_guards", {}), {})

        # External write lock exclusive blocks validation closed instead of
        # using stale cached data; release recovers cleanly.
        external = sqlite3.connect(host.path)
        try:
            external.execute("BEGIN EXCLUSIVE")
            blocked = runtime.invoke(
                ToolRequest("locked-1", TOOL_ID, {"value": 99}), AUTH
            )
            self.assertIn(
                blocked.code,
                (
                    "STORAGE_UNAVAILABLE",
                    "STORE_UNTRUSTED",
                    "OUTCOME_UNKNOWN",
                ),
            )
            self.assertEqual(len(calls), 20)
            external.execute("ROLLBACK")
        finally:
            external.close()
        recovered = runtime.invoke(
            ToolRequest("locked-2", TOOL_ID, {"value": 100}), AUTH
        )
        self.assertEqual((recovered.status, recovered.code), ("ok", "OK"))
        self.assertEqual(len(calls), 21)

        # Dedicated read-only handles take the non-caching immutable path,
        # do not create lock files and do not alter files.
        for lock_path in (
            Path(host.path + ".reliable.lock"),
            Path(cold.path + ".reliable.lock"),
        ):
            if lock_path.exists():
                lock_path.unlink()
        ro_host = SqliteStore.open_existing_readonly(host.path)
        ro_cold = SqliteHistoryStore.open_existing(
            cold.path, writable=False
        )
        self.stores.extend((ro_host, ro_cold))
        before = (_sha(host.path), _sha(cold.path))
        code, pair = validate_runtime_domain(
            ro_host, ro_cold, auto_new=False
        )
        self.assertIsNone(code)
        self.assertIsNotNone(pair)
        self.assertIsNone(ro_host._domain_read_conn)
        self.assertEqual((_sha(host.path), _sha(cold.path)), before)
        self.assertFalse(
            os.path.exists(host.path + ".reliable.lock")
        )
        self.assertFalse(
            os.path.exists(cold.path + ".reliable.lock")
        )

    def test_cached_history_validation_rechecks_binding_schema_and_file_changes(
        self,
    ) -> None:
        host, cold = self._pair("cold-cache")
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        self.assertEqual(
            runtime.invoke(
                ToolRequest("cold-1", TOOL_ID, {"value": 1}), AUTH
            ).code,
            "OK",
        )
        cached = cold._conn_cache[True]["conn"]
        self.assertIsNotNone(cached)
        self.assertEqual(
            runtime.invoke(
                ToolRequest("cold-2", TOOL_ID, {"value": 2}), AUTH
            ).code,
            "OK",
        )
        self.assertIs(cold._conn_cache[True]["conn"], cached)
        self.assertEqual(calls, [1, 2])
        validation_code, _ = validate_runtime_domain(host, cold)
        self.assertIsNone(validation_code)
        reused = cold._conn_cache[True]["conn"]
        self.assertIsNotNone(reused)
        validation_code, _ = validate_runtime_domain(host, cold)
        self.assertIsNone(validation_code)
        self.assertIs(cold._conn_cache[True]["conn"], reused)
        original = _domain_row(cold.path)

        # Same-inode external SQLite commit mutating the cold binding row is
        # observed immediately despite the cached read-only connection.
        conn = sqlite3.connect(cold.path)
        try:
            conn.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (b"Z" * 32,),
            )
            conn.commit()
        finally:
            conn.close()
        rejected = runtime.invoke(
            ToolRequest("cold-3", TOOL_ID, {"value": 3}), AUTH
        )
        self.assertEqual(rejected.code, "STORE_UNTRUSTED")
        self.assertEqual(calls, [1, 2])
        conn = sqlite3.connect(cold.path)
        try:
            conn.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (original[2],),
            )
            conn.commit()
        finally:
            conn.close()
        restored = runtime.invoke(
            ToolRequest("cold-4", TOOL_ID, {"value": 4}), AUTH
        )
        self.assertEqual((restored.status, restored.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 2, 4])

        # Cold schema/object/user_version tamper is re-read per validation.
        conn = sqlite3.connect(cold.path)
        try:
            conn.execute("CREATE TABLE cold_unexpected_probe (id INTEGER)")
            conn.commit()
        finally:
            conn.close()
        extra = runtime.invoke(
            ToolRequest("cold-5", TOOL_ID, {"value": 5}), AUTH
        )
        self.assertEqual(extra.code, "STORE_UNTRUSTED")
        conn = sqlite3.connect(cold.path)
        try:
            conn.execute("DROP TABLE cold_unexpected_probe")
            conn.execute("PRAGMA user_version = 99")
            conn.commit()
        finally:
            conn.close()
        bad_version = runtime.invoke(
            ToolRequest("cold-6", TOOL_ID, {"value": 6}), AUTH
        )
        self.assertEqual(bad_version.code, "STORE_UNTRUSTED")
        conn = sqlite3.connect(cold.path)
        try:
            conn.execute("PRAGMA user_version = 2")
            conn.commit()
        finally:
            conn.close()
        recovered = runtime.invoke(
            ToolRequest("cold-7", TOOL_ID, {"value": 7}), AUTH
        )
        self.assertEqual((recovered.status, recovered.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 2, 4, 7])

        # Selecting the cached read connection then locking cold exclusively
        # fails closed and recovers cleanly after release.
        external = sqlite3.connect(cold.path)
        try:
            external.execute("BEGIN EXCLUSIVE")
            blocked = runtime.invoke(
                ToolRequest("cold-8", TOOL_ID, {"value": 8}), AUTH
            )
            self.assertIn(
                blocked.code,
                (
                    "STORAGE_UNAVAILABLE",
                    "STORE_UNTRUSTED",
                    "OUTCOME_UNKNOWN",
                ),
            )
            self.assertEqual(calls, [1, 2, 4, 7])
            external.execute("ROLLBACK")
        finally:
            external.close()
        unlocked = runtime.invoke(
            ToolRequest("cold-9", TOOL_ID, {"value": 9}), AUTH
        )
        self.assertEqual((unlocked.status, unlocked.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 2, 4, 7, 9])

        # Moving/replacing/truncating the cold file drops the cached handle.
        original_cold = self.tmp / "cold-cache-original"
        shutil.copy2(cold.path, original_cold)
        active = cold._conn_cache[True]["conn"]
        self.assertIsNotNone(active)
        os.replace(cold.path, self.tmp / "cold-cache-moved")
        missing = runtime.invoke(
            ToolRequest("cold-10", TOOL_ID, {"value": 10}), AUTH
        )
        self.assertIn(
            missing.code,
            ("STORAGE_UNAVAILABLE", "STORE_UNTRUSTED"),
        )
        self.assertIsNone(cold._conn_cache[True]["conn"])
        with self.assertRaises(sqlite3.ProgrammingError):
            active.execute("SELECT 1")
        self.assertFalse(os.path.exists(cold.path))
        self.assertEqual(calls, [1, 2, 4, 7, 9])
        _atomic_copy(original_cold, Path(cold.path))
        after_missing = runtime.invoke(
            ToolRequest("cold-11", TOOL_ID, {"value": 11}), AUTH
        )
        self.assertEqual(
            (after_missing.status, after_missing.code), ("ok", "OK")
        )
        self.assertIsNotNone(cold._conn_cache[True]["conn"])
        with open(cold.path, "wb"):
            pass
        truncated = runtime.invoke(
            ToolRequest("cold-12", TOOL_ID, {"value": 12}), AUTH
        )
        self.assertIn(
            truncated.code,
            ("STORAGE_UNAVAILABLE", "STORE_UNTRUSTED"),
        )
        self.assertIsNone(cold._conn_cache[True]["conn"])
        self.assertEqual(calls, [1, 2, 4, 7, 9, 11])
        _atomic_copy(original_cold, Path(cold.path))
        after_truncate = runtime.invoke(
            ToolRequest("cold-13", TOOL_ID, {"value": 13}), AUTH
        )
        self.assertEqual(
            (after_truncate.status, after_truncate.code), ("ok", "OK")
        )
        self.assertEqual(calls, [1, 2, 4, 7, 9, 11, 13])
        warm_cache = cold._conn_cache[True]["conn"]
        self.assertIsNotNone(warm_cache)
        cold.close()
        self.assertIsNone(cold._conn_cache[True]["conn"])
        with self.assertRaises(sqlite3.ProgrammingError):
            warm_cache.execute("SELECT 1")
        reopened = runtime.invoke(
            ToolRequest("cold-14", TOOL_ID, {"value": 14}), AUTH
        )
        self.assertEqual((reopened.status, reopened.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 2, 4, 7, 9, 11, 13, 14])

    def test_same_inode_nonzero_truncate_and_same_size_swap_rejected(
        self,
    ) -> None:
        # Host shared cache: same-size same-inode foreign swap with identical
        # file change counter/mtime, then non-zero truncation.
        host, cold = self._pair("swap-host")
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        self.assertEqual(
            runtime.invoke(
                ToolRequest("swap-h-1", TOOL_ID, {"value": 1}), AUTH
            ).code,
            "OK",
        )
        old_host_conn = host._domain_read_conn
        self.assertIsNotNone(old_host_conn)
        foreign_host, _ = self._pair("swap-host-foreign")
        host_backup = self.tmp / "swap-host-backup"
        shutil.copy2(host.path, host_backup)
        _same_inode_same_size_swap(
            Path(host.path), Path(foreign_host.path)
        )
        swapped = runtime.invoke(
            ToolRequest("swap-h-2", TOOL_ID, {"value": 2}), AUTH
        )
        self.assertEqual(swapped.code, "STORE_UNTRUSTED")
        self.assertEqual(calls, [1])
        self.assertIsNone(host._domain_read_conn)
        with self.assertRaises(sqlite3.ProgrammingError):
            old_host_conn.execute("SELECT 1")
        _atomic_copy(host_backup, Path(host.path))
        recovered = runtime.invoke(
            ToolRequest("swap-h-3", TOOL_ID, {"value": 3}), AUTH
        )
        self.assertEqual((recovered.status, recovered.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 3])

        old_trunc_conn = host._domain_read_conn
        self.assertIsNotNone(old_trunc_conn)
        size = os.path.getsize(host.path)
        self.assertGreater(size, 2)
        os.truncate(host.path, max(1, size // 2))
        truncated = runtime.invoke(
            ToolRequest("swap-h-4", TOOL_ID, {"value": 4}), AUTH
        )
        self.assertIn(
            truncated.code,
            ("STORE_UNTRUSTED", "STORAGE_UNAVAILABLE"),
        )
        self.assertEqual(calls, [1, 3])
        self.assertIsNone(host._domain_read_conn)
        with self.assertRaises(sqlite3.ProgrammingError):
            old_trunc_conn.execute("SELECT 1")
        _atomic_copy(host_backup, Path(host.path))
        recovered_trunc = runtime.invoke(
            ToolRequest("swap-h-5", TOOL_ID, {"value": 5}), AUTH
        )
        self.assertEqual(
            (recovered_trunc.status, recovered_trunc.code), ("ok", "OK")
        )
        self.assertEqual(calls, [1, 3, 5])

        # Cold cached read-only connection: same-size in-place swap and
        # non-zero truncation must not reuse the old page cache snapshot.
        cold_host, cold_store = self._pair("swap-cold")
        cold_calls: list[int] = []
        cold_runtime = self._runtime(cold_host, cold_store, cold_calls)
        self.assertEqual(
            cold_runtime.invoke(
                ToolRequest("swap-c-1", TOOL_ID, {"value": 1}), AUTH
            ).code,
            "OK",
        )
        old_cold_conn = cold_store._conn_cache[True]["conn"]
        self.assertIsNotNone(old_cold_conn)
        _, foreign_cold = self._pair("swap-cold-foreign")
        cold_backup = self.tmp / "swap-cold-backup"
        shutil.copy2(cold_store.path, cold_backup)
        _same_inode_same_size_swap(
            Path(cold_store.path), Path(foreign_cold.path)
        )
        cold_swapped = cold_runtime.invoke(
            ToolRequest("swap-c-2", TOOL_ID, {"value": 2}), AUTH
        )
        self.assertEqual(cold_swapped.code, "STORE_UNTRUSTED")
        self.assertEqual(cold_calls, [1])
        self.assertIsNone(cold_store._conn_cache[True]["conn"])
        with self.assertRaises(sqlite3.ProgrammingError):
            old_cold_conn.execute("SELECT 1")
        _atomic_copy(cold_backup, Path(cold_store.path))
        cold_recovered = cold_runtime.invoke(
            ToolRequest("swap-c-3", TOOL_ID, {"value": 3}), AUTH
        )
        self.assertEqual(
            (cold_recovered.status, cold_recovered.code), ("ok", "OK")
        )
        self.assertEqual(cold_calls, [1, 3])

        old_cold_trunc_conn = cold_store._conn_cache[True]["conn"]
        self.assertIsNotNone(old_cold_trunc_conn)
        cold_size = os.path.getsize(cold_store.path)
        self.assertGreater(cold_size, 2)
        os.truncate(cold_store.path, max(1, cold_size // 2))
        cold_truncated = cold_runtime.invoke(
            ToolRequest("swap-c-4", TOOL_ID, {"value": 4}), AUTH
        )
        self.assertIn(
            cold_truncated.code,
            ("STORE_UNTRUSTED", "STORAGE_UNAVAILABLE"),
        )
        self.assertEqual(cold_calls, [1, 3])
        self.assertIsNone(cold_store._conn_cache[True]["conn"])
        with self.assertRaises(sqlite3.ProgrammingError):
            old_cold_trunc_conn.execute("SELECT 1")
        _atomic_copy(cold_backup, Path(cold_store.path))
        cold_recovered_trunc = cold_runtime.invoke(
            ToolRequest("swap-c-5", TOOL_ID, {"value": 5}), AUTH
        )
        self.assertEqual(
            (cold_recovered_trunc.status, cold_recovered_trunc.code),
            ("ok", "OK"),
        )
        self.assertEqual(cold_calls, [1, 3, 5])

    def test_fast_validation_single_busy_or_rollback_error_no_retry(
        self,
    ) -> None:
        host, cold = self._pair("single-fail", busy_timeout_s=0.2)
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        self.assertEqual(
            runtime.invoke(
                ToolRequest("single-1", TOOL_ID, {"value": 1}), AUTH
            ).code,
            "OK",
        )
        self.assertEqual(calls, [1])
        host_rows = _count_rows(host.path, "tool_requests")
        cold_rows = _count_rows(cold.path, "cold_history")
        old_host_cached = host._domain_read_conn
        self.assertIsNotNone(old_host_cached)
        self.assertIsNotNone(cold._conn_cache[True]["conn"])

        connect_calls = {"count": 0}
        original_connect = sqlite3.connect

        def counting_connect(*args: Any, **kwargs: Any) -> Any:
            connect_calls["count"] += 1
            return original_connect(*args, **kwargs)

        lock_conn = sqlite3.connect(host.path)
        try:
            lock_conn.execute("BEGIN EXCLUSIVE")
            sqlite3.connect = counting_connect  # type: ignore[assignment]
            started = time.monotonic()
            with (
                mock.patch.object(
                    domain_binding,
                    "_inspect_internal",
                    side_effect=AssertionError("fallback must not run"),
                ),
                mock.patch.object(
                    domain_binding,
                    "_read_host_snapshot",
                    side_effect=AssertionError("snapshot must not run"),
                ),
                mock.patch.object(
                    domain_binding,
                    "_read_history_snapshot",
                    side_effect=AssertionError("snapshot must not run"),
                ),
            ):
                blocked = runtime.invoke(
                    ToolRequest("single-2", TOOL_ID, {"value": 2}),
                    AUTH,
                )
            elapsed = time.monotonic() - started
            self.assertEqual(blocked.code, "STORAGE_UNAVAILABLE")
            self.assertEqual(calls, [1])
            # A single fast busy wait (~200ms) must not be doubled by a
            # fallback full inspection and must not open any fresh conn.
            # The upper bound keeps scheduling jitter tolerance while the
            # zero-connect + fallback-must-not-run assertions above prove a
            # single pass rather than stacked waits/retries.
            self.assertGreaterEqual(elapsed, 0.12)
            self.assertLess(elapsed, 0.60)
            self.assertEqual(connect_calls["count"], 0)
            self.assertIsNone(host._domain_read_conn)
            self.assertIsNone(cold._conn_cache[True]["conn"])
            lock_conn.execute("ROLLBACK")
        finally:
            sqlite3.connect = original_connect  # type: ignore[assignment]
            lock_conn.close()
        self.assertEqual(
            _count_rows(host.path, "tool_requests"), host_rows
        )
        self.assertEqual(
            _count_rows(cold.path, "cold_history"), cold_rows
        )
        with self.assertRaises(sqlite3.ProgrammingError):
            old_host_cached.execute("SELECT 1")
        recovered = runtime.invoke(
            ToolRequest("single-3", TOOL_ID, {"value": 3}), AUTH
        )
        self.assertEqual((recovered.status, recovered.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 3])
        self.assertEqual(getattr(cold, "_claim_guards", {}), {})

        # Injected ROLLBACK failure on host must fail closed once, discard
        # the cached handle, and not trigger full-inspection retry.
        failing_host_conn = host._domain_read_conn
        self.assertIsNotNone(failing_host_conn)
        original_host_locked = (
            host._domain_read_connection_locked
        )
        fired = {"value": False}

        def host_rollback_predicate(sql: str) -> bool:
            if (
                sql.strip().upper().startswith("ROLLBACK")
                and not fired["value"]
            ):
                fired["value"] = True
                return True
            return False

        def host_locked_with_rollback_error(info: os.stat_result) -> Any:
            real = original_host_locked(info)
            return _FailOnceConnection(
                real,
                host_rollback_predicate,
                sqlite3.OperationalError("injected host rollback failure"),
            )

        host._domain_read_connection_locked = (  # type: ignore[method-assign]
            host_locked_with_rollback_error
        )
        try:
            with (
                mock.patch.object(
                    domain_binding,
                    "_inspect_internal",
                    side_effect=AssertionError("fallback must not run"),
                ),
                mock.patch.object(
                    domain_binding,
                    "_read_host_snapshot",
                    side_effect=AssertionError("snapshot must not run"),
                ),
                mock.patch.object(
                    domain_binding,
                    "_read_history_snapshot",
                    side_effect=AssertionError("snapshot must not run"),
                ),
            ):
                rollback_failed = runtime.invoke(
                    ToolRequest("single-4", TOOL_ID, {"value": 4}),
                    AUTH,
                )
        finally:
            host.__dict__.pop(
                "_domain_read_connection_locked", None
            )
        self.assertEqual(rollback_failed.code, "STORAGE_UNAVAILABLE")
        self.assertEqual(calls, [1, 3])
        self.assertIsNone(host._domain_read_conn)
        self.assertTrue(fired["value"])
        with self.assertRaises(sqlite3.ProgrammingError):
            failing_host_conn.execute("SELECT 1")
        self.assertEqual(getattr(cold, "_claim_guards", {}), {})

        # Injected ROLLBACK failure on cold must discard its cached read
        # connection and likewise fail closed without retry.
        cold_rollback_ok = runtime.invoke(
            ToolRequest("single-5", TOOL_ID, {"value": 5}), AUTH
        )
        self.assertEqual(
            (cold_rollback_ok.status, cold_rollback_ok.code), ("ok", "OK")
        )
        self.assertEqual(calls, [1, 3, 5])
        failing_cold_conn = cold._conn_cache[True]["conn"]
        self.assertIsNotNone(failing_cold_conn)
        original_cold_connect = cold._connect
        cold_fired = {"value": False}

        def cold_rollback_predicate(sql: str) -> bool:
            if (
                sql.strip().upper().startswith("ROLLBACK")
                and not cold_fired["value"]
            ):
                cold_fired["value"] = True
                return True
            return False

        def cold_connect_with_rollback_error(
            *, read_only: bool = False, existing_only: bool = False
        ) -> Any:
            real = original_cold_connect(
                read_only=read_only, existing_only=existing_only
            )
            if not read_only:
                return real
            return _FailOnceConnection(
                real,
                cold_rollback_predicate,
                sqlite3.OperationalError("injected cold rollback failure"),
            )

        cold._connect = (  # type: ignore[method-assign]
            cold_connect_with_rollback_error
        )
        try:
            with (
                mock.patch.object(
                    domain_binding,
                    "_inspect_internal",
                    side_effect=AssertionError("fallback must not run"),
                ),
                mock.patch.object(
                    domain_binding,
                    "_read_host_snapshot",
                    side_effect=AssertionError("snapshot must not run"),
                ),
                mock.patch.object(
                    domain_binding,
                    "_read_history_snapshot",
                    side_effect=AssertionError("snapshot must not run"),
                ),
            ):
                cold_rollback_failed = runtime.invoke(
                    ToolRequest("single-6", TOOL_ID, {"value": 6}),
                    AUTH,
                )
        finally:
            cold.__dict__.pop("_connect", None)
        self.assertEqual(
            cold_rollback_failed.code, "STORAGE_UNAVAILABLE"
        )
        self.assertEqual(calls, [1, 3, 5])
        self.assertIsNone(cold._conn_cache[True]["conn"])
        self.assertTrue(cold_fired["value"])
        with self.assertRaises(sqlite3.ProgrammingError):
            failing_cold_conn.execute("SELECT 1")
        self.assertEqual(getattr(cold, "_claim_guards", {}), {})
        recovered_after_rollbacks = runtime.invoke(
            ToolRequest("single-7", TOOL_ID, {"value": 7}), AUTH
        )
        self.assertEqual(
            (recovered_after_rollbacks.status, recovered_after_rollbacks.code),
            ("ok", "OK"),
        )
        self.assertEqual(calls, [1, 3, 5, 7])
        self.assertEqual(getattr(cold, "_claim_guards", {}), {})

    def test_cold_busy_lock_single_wait_and_pinned_missing_no_fallback(
        self,
    ) -> None:
        host, cold = self._pair("cold-busy", busy_timeout_s=0.2)
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        self.assertEqual(
            runtime.invoke(
                ToolRequest("cbusy-1", TOOL_ID, {"value": 1}), AUTH
            ).code,
            "OK",
        )
        self.assertEqual(calls, [1])
        host_rows = _count_rows(host.path, "tool_requests")
        cold_rows = _count_rows(cold.path, "cold_history")
        self.assertIsNotNone(host._domain_read_conn)
        self.assertIsNotNone(cold._conn_cache[True]["conn"])

        lock_conn = sqlite3.connect(cold.path)
        connect_calls = {"count": 0}
        original_connect = sqlite3.connect

        def counting_connect(*args: Any, **kwargs: Any) -> Any:
            connect_calls["count"] += 1
            return original_connect(*args, **kwargs)

        try:
            lock_conn.execute("BEGIN EXCLUSIVE")
            sqlite3.connect = counting_connect  # type: ignore[assignment]
            started = time.monotonic()
            with (
                mock.patch.object(
                    domain_binding,
                    "_inspect_internal",
                    side_effect=AssertionError("fallback must not run"),
                ),
                mock.patch.object(
                    domain_binding,
                    "_read_host_snapshot",
                    side_effect=AssertionError("snapshot must not run"),
                ),
                mock.patch.object(
                    domain_binding,
                    "_read_history_snapshot",
                    side_effect=AssertionError("snapshot must not run"),
                ),
            ):
                blocked = runtime.invoke(
                    ToolRequest("cbusy-2", TOOL_ID, {"value": 2}),
                    AUTH,
                )
            elapsed = time.monotonic() - started
            self.assertEqual(blocked.code, "STORAGE_UNAVAILABLE")
            self.assertEqual(calls, [1])
            self.assertGreaterEqual(elapsed, 0.12)
            self.assertLess(elapsed, 0.36)
            self.assertEqual(connect_calls["count"], 0)
            self.assertIsNone(host._domain_read_conn)
            self.assertIsNone(cold._conn_cache[True]["conn"])
            lock_conn.execute("ROLLBACK")
        finally:
            sqlite3.connect = original_connect  # type: ignore[assignment]
            lock_conn.close()
        self.assertEqual(
            _count_rows(host.path, "tool_requests"), host_rows
        )
        self.assertEqual(
            _count_rows(cold.path, "cold_history"), cold_rows
        )
        self.assertEqual(getattr(cold, "_claim_guards", {}), {})
        recovered = runtime.invoke(
            ToolRequest("cbusy-3", TOOL_ID, {"value": 3}), AUTH
        )
        self.assertEqual((recovered.status, recovered.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 3])

        # Pinned missing-host must classify from one history read and fail
        # closed without invoking full inspection or recreating host file.
        backup = self.tmp / "cold-busy-host-backup"
        os.replace(host.path, backup)
        with (
            mock.patch.object(
                domain_binding,
                "_inspect_internal",
                side_effect=AssertionError("fallback must not run"),
            ),
            mock.patch.object(
                domain_binding,
                "_read_host_snapshot",
                side_effect=AssertionError("snapshot must not run"),
            ),
            mock.patch.object(
                domain_binding,
                "_read_history_snapshot",
                side_effect=AssertionError("snapshot must not run"),
            ),
        ):
            missing = runtime.invoke(
                ToolRequest("cbusy-4", TOOL_ID, {"value": 4}), AUTH
            )
        self.assertEqual(missing.code, "STORAGE_UNAVAILABLE")
        self.assertEqual(calls, [1, 3])
        self.assertFalse(os.path.exists(host.path))
        self.assertIsNone(host._domain_read_conn)
        self.assertEqual(getattr(cold, "_claim_guards", {}), {})
        _atomic_copy(backup, Path(host.path))
        restored = runtime.invoke(
            ToolRequest("cbusy-5", TOOL_ID, {"value": 5}), AUTH
        )
        self.assertEqual((restored.status, restored.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 3, 5])
        self.assertEqual(getattr(cold, "_claim_guards", {}), {})

    def test_inprocess_host_write_serializes_with_query_domain_check(
        self,
    ) -> None:
        host, cold = self._pair("io-race", busy_timeout_s=0.05)
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=2.0,
            max_terminal_history=8,
            max_tracked_tasks=16,
            seal_terminal_tasks=True,
            history_store=cold,
            history_keep_terminal=8,
        )
        self.addCleanup(
            lambda: manager.shutdown(timeout_s=2.0)
        )
        self.assertEqual(
            runtime.invoke(
                ToolRequest("io-warm-1", TOOL_ID, {"value": 0}), AUTH
            ).code,
            "OK",
        )
        entered = threading.Event()
        release = threading.Event()
        original_finish = host._finish_terminal_impl
        raw_connections: list[sqlite3.Connection] = []

        def slow_finish(*args: Any, **kwargs: Any) -> Any:
            # Called while public finish_terminal holds the host store's
            # in-process domain I/O lock. A separate SQLite EXCLUSIVE lock
            # held longer than host busy_timeout (0.05s) deterministically
            # reproduces a slow same-process host write commit; a query domain
            # check must wait on the in-process critical section, not return
            # SQLITE_BUSY/STORAGE_UNAVAILABLE.
            lock_conn = sqlite3.connect(host.path, timeout=5.0)
            raw_connections.append(lock_conn)
            try:
                lock_conn.execute("BEGIN EXCLUSIVE")
                entered.set()
                if not release.wait(2.0):
                    raise AssertionError("slow writer release timed out")
            finally:
                try:
                    lock_conn.rollback()
                except sqlite3.Error:
                    pass
                lock_conn.close()
            return original_finish(*args, **kwargs)

        timer: threading.Timer | None = None
        try:
            with mock.patch.object(
                host, "_finish_terminal_impl", side_effect=slow_finish
            ):
                submitted = manager.submit_task(
                    ToolRequest(
                        "io-query-race-1", TOOL_ID, {"value": 1}
                    ),
                    AUTH,
                )
                self.assertTrue(submitted.accepted)
                self.assertTrue(entered.wait(2.0))
                timer = threading.Timer(0.12, release.set)
                timer.daemon = True
                timer.start()
                started = time.monotonic()
                deadline = started + 2.5
                statuses: list[Any] = []
                terminal = None
                while time.monotonic() < deadline:
                    status = manager.query_task(
                        "io-query-race-1", TOOL_ID, AUTH
                    )
                    statuses.append(
                        (
                            status.state,
                            status.status,
                            status.code,
                            manager.last_query_diagnostic(),
                            runtime.domain_failure_diagnostic(),
                        )
                    )
                    if status.state == "storage_error":
                        break
                    if status.state == "terminal":
                        terminal = status
                        break
                    time.sleep(0.005)
                elapsed = time.monotonic() - started
                self.assertNotIn(
                    "storage_error",
                    [entry[0] for entry in statuses],
                    statuses,
                )
                self.assertIsNotNone(terminal, statuses)
                assert terminal is not None
                self.assertEqual(
                    (terminal.state, terminal.status, terminal.code),
                    ("terminal", "ok", "OK"),
                )
                self.assertEqual(
                    terminal.receipt.result, {"value": 1}
                )
                self.assertGreaterEqual(elapsed, 0.10)
                self.assertEqual(calls, [0, 1])
                diagnostic = runtime.domain_failure_diagnostic()
                # The only failure diagnostic if any must not be this query.
                if diagnostic is not None:
                    self.assertNotEqual(
                        diagnostic.get("sqlite_errorname"),
                        "SQLITE_BUSY",
                    )
        finally:
            release.set()
            if timer is not None:
                timer.cancel()
            for conn in raw_connections:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
        last_diag = manager.last_query_diagnostic()
        self.assertIsNotNone(last_diag)
        assert last_diag is not None
        self.assertEqual(
            last_diag["source"], "manager.query_task.in_memory_record"
        )
        self.assertEqual(last_diag["state"], "terminal")
        self.assertEqual(last_diag["code"], "OK")
        self.assertTrue(last_diag["receipt_present"])
        self.assertTrue(last_diag["result_available"])
        self.assertFalse(last_diag["storage_error"])

        # External-process exclusive lock is not serialized by the in-process
        # lock and must still fail closed after exactly one busy timeout.
        self.assertIsNone(
            validate_runtime_domain(host, cold)[0]
        )
        external = sqlite3.connect(host.path, timeout=0.05)
        try:
            external.execute("BEGIN EXCLUSIVE")
            started = time.monotonic()
            code, _ = validate_runtime_domain(host, cold)
            elapsed = time.monotonic() - started
            self.assertEqual(code, "STORAGE_UNAVAILABLE")
            self.assertGreaterEqual(elapsed, 0.03)
            self.assertLess(elapsed, 0.30)
        finally:
            external.rollback()
            external.close()
        self.assertIsNone(
            validate_runtime_domain(host, cold)[0]
        )

    def test_domain_failure_diagnostic_redacts_paths_and_classifies(self) -> None:
        details = _domain_exception_diagnostic(
            sqlite3.OperationalError(
                "unable to open /private/secret/host.sqlite3: database is locked"
            )
        )
        self.assertEqual(details["exception_type"], "OperationalError")
        self.assertNotIn("/private/secret", details["error_text"])
        self.assertIn("<path>", details["error_text"])
        self.assertLessEqual(len(details["error_text"]), 200)

        host, cold = self._pair("diag-busy", busy_timeout_s=0.05)
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        self.assertEqual(
            runtime.invoke(
                ToolRequest("diag-1", TOOL_ID, {"value": 0}), AUTH
            ).code,
            "OK",
        )
        lock_conn = sqlite3.connect(host.path, timeout=0.05)
        try:
            lock_conn.execute("BEGIN EXCLUSIVE")
            blocked = runtime.invoke(
                ToolRequest("diag-2", TOOL_ID, {"value": 2}), AUTH
            )
            self.assertEqual(blocked.code, "STORAGE_UNAVAILABLE")
            diagnostic = runtime.domain_failure_diagnostic()
            self.assertIsNotNone(diagnostic)
            assert diagnostic is not None
            self.assertEqual(diagnostic["code"], "STORAGE_UNAVAILABLE")
            self.assertEqual(
                diagnostic["validation_source"], "fast_host"
            )
            self.assertEqual(
                diagnostic["validation_role"], "host"
            )
            self.assertIn(diagnostic.get("stage"), ("begin", "user_version", "rollback"))
            self.assertIn(
                diagnostic.get("store_stage"),
                (
                    "signature_check",
                    "data_version_reuse",
                    "reuse_data_version",
                    "get_connection",
                ),
            )
            self.assertEqual(
                diagnostic.get("sqlite_errorname"), "SQLITE_BUSY"
            )
            self.assertEqual(
                diagnostic.get("sqlite_errorcode"), 5
            )
            self.assertIn("locked", diagnostic.get("error_text", ""))
            self.assertNotIn(str(self.tmp), repr(diagnostic))
            lock_conn.execute("ROLLBACK")
        finally:
            lock_conn.close()
        self.assertEqual(calls, [0])
        recovered = runtime.invoke(
            ToolRequest("diag-3", TOOL_ID, {"value": 3}), AUTH
        )
        self.assertEqual((recovered.status, recovered.code), ("ok", "OK"))
        self.assertEqual(calls, [0, 3])

    def test_manager_query_domain_precheck_failure_state_and_diagnostic(
        self,
    ) -> None:
        host, cold = self._pair("query-diag", busy_timeout_s=0.05)
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=2.0,
            max_terminal_history=4,
            max_tracked_tasks=8,
            history_store=cold,
            history_keep_terminal=4,
        )
        self.addCleanup(
            lambda: manager.shutdown(timeout_s=2.0)
        )
        self.assertEqual(
            runtime.invoke(
                ToolRequest("qdiag-warm", TOOL_ID, {"value": 0}), AUTH
            ).code,
            "OK",
        )
        lock_conn = sqlite3.connect(host.path, timeout=0.05)
        try:
            lock_conn.execute("BEGIN EXCLUSIVE")
            status = manager.query_task(
                "qdiag-missing", TOOL_ID, AUTH
            )
            self.assertEqual(status.state, "storage_error")
            self.assertEqual(status.status, "storage_error")
            self.assertEqual(status.code, "STORAGE_UNAVAILABLE")
            self.assertIsNone(status.receipt)
            self.assertFalse(status.accepted)
            diagnostic = manager.last_query_diagnostic()
            self.assertIsNotNone(diagnostic)
            assert diagnostic is not None
            self.assertEqual(
                diagnostic["source"],
                "manager.query_task.domain_precheck",
            )
            self.assertEqual(
                diagnostic["state"], "storage_error"
            )
            self.assertEqual(
                diagnostic["code"], "STORAGE_UNAVAILABLE"
            )
            self.assertFalse(diagnostic["receipt_present"])
            runtime_diag = diagnostic["runtime_domain"]
            self.assertEqual(
                runtime_diag["validation_source"], "fast_host"
            )
            self.assertEqual(
                runtime_diag["code"], "STORAGE_UNAVAILABLE"
            )
            self.assertEqual(
                runtime_diag.get("sqlite_errorname"), "SQLITE_BUSY"
            )
            self.assertEqual(
                runtime_diag.get("sqlite_errorcode"), 5
            )
            self.assertNotIn(str(self.tmp), repr(diagnostic))
            lock_conn.execute("ROLLBACK")
        finally:
            lock_conn.close()
        self.assertEqual(calls, [0])
        self.assertIsNone(validate_runtime_domain(host, cold)[0])
        recovered = runtime.invoke(
            ToolRequest("qdiag-recover", TOOL_ID, {"value": 2}), AUTH
        )
        self.assertEqual(
            (recovered.status, recovered.code), ("ok", "OK")
        )
        self.assertEqual(calls, [0, 2])


if __name__ == "__main__":
    unittest.main()
