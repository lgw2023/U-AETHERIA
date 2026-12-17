from __future__ import annotations

import gc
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
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from durable_test_support import (  # noqa: E402
    AUTH,
    join_call,
    make_spec,
    start_plugin,
)
from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    CoreHostBinding,
    CoreToolContract,
    ParamSpec,
    PluginSpec,
    SqliteStore,
    StoreError,
    TaskAuthorization,
    ToolExecutionError,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
    derive_core_request_id,
)
from tools_runtime.async_tasks import (  # noqa: E402
    _GrantState,
    _RetiredGrant,
    _SealedTask,
    _TaskRecord,
)
from tools_runtime.runtime import (  # noqa: E402
    _RequestRecord,
    _SealedRequest,
)
import stability_acceptance  # noqa: E402


class _ManualClock:
    def __init__(self, start: float = 0.0) -> None:
        self._lock = threading.Lock()
        self._value = float(start)

    def __call__(self) -> float:
        with self._lock:
            return self._value

    def advance(self, delta: float) -> None:
        with self._lock:
            self._value += float(delta)


class _FailFinishStore(SqliteStore):
    def finish_terminal(
        self,
        request_id: str,
        tool_id: str,
        fingerprint: str,
        outcome_code: str,
        *,
        ownership: str = "unmanaged",
    ) -> None:
        raise StoreError("synthetic terminal write failure")


class RetentionGovernanceTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp_path = tempfile.mkdtemp(prefix=".rg-", dir=str(ROOT_DIR))
        os.chmod(tmp_path, 0o700)
        self.addCleanup(
            lambda: shutil.rmtree(tmp_path, ignore_errors=True)
        )
        self.tmp = Path(tmp_path)

    def _runtime(
        self,
        handler: Any,
        *,
        cleanup_grace_s: float = 0.2,
        store: SqliteStore | None = None,
        **options: Any,
    ) -> ToolRuntime:
        runtime = ToolRuntime(
            cleanup_grace_s=cleanup_grace_s,
            store=store,
            **options,
        )
        start_plugin(
            runtime,
            make_spec(
                handler=handler,
                parameters={"value": ParamSpec("integer")},
            ),
        )
        return runtime

    def _manager(
        self,
        runtime: ToolRuntime,
        **options: Any,
    ) -> AsyncTaskManager:
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=options.pop("max_concurrency", 1),
            max_queue_size=options.pop("max_queue_size", 2),
            shutdown_timeout_s=0.2,
            **options,
        )
        self.addCleanup(lambda: manager.shutdown(timeout_s=0.2))
        return manager

    def _wait_until(self, predicate: Any, timeout: float = 3.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        self.assertTrue(predicate(), "condition was not reached in time")

    def _wait_cleaned(
        self, manager: AsyncTaskManager, request_id: str
    ) -> None:
        with manager._cond:
            settled = manager._cond.wait_for(
                lambda: (
                    request_id in manager._tasks
                    and manager._tasks[request_id].state
                    == "terminal"
                    and manager._tasks[request_id].cleaned
                ),
                timeout=3.0,
            )
        if not settled:
            raise AssertionError(
                f"task {request_id} was not cleaned"
            )

    def test_constructor_validation_and_default_stats(self) -> None:
        runtime = self._runtime(
            lambda arguments, context: {"value": arguments["value"]}
        )
        for kwargs in (
            {"max_full_receipts": -1},
            {"max_full_receipts": True},
            {"max_full_receipts": "1"},
            {"max_full_receipts": 1, "seal_compacted_requests": 1},
            {"max_full_receipts": 1, "evict_durable_requests": True},
        ):
            with self.assertRaises((TypeError, ValueError)):
                ToolRuntime(**kwargs)  # type: ignore[arg-type]
        stats = runtime.retention_stats()
        self.assertEqual(
            (
                stats["sealed_requests"],
                stats["evicted_requests_total"],
                stats["max_full_receipts"],
                stats["seal_compacted_requests"],
                stats["evict_durable_requests"],
            ),
            (0, 0, None, False, False),
        )
        manager = self._manager(runtime)
        for kwargs in (
            {"seal_terminal_tasks": 1},
            {"compact_retired_grants": 1},
            {"compact_retired_grants": True, "max_retired_grants": -1},
            {"compact_retired_grants": False, "max_retired_grants": 1},
        ):
            with self.assertRaises((TypeError, ValueError)):
                AsyncTaskManager(runtime, **kwargs)  # type: ignore[arg-type]
        governance = manager.stats()
        self.assertEqual(
            (
                governance.sealed_tasks,
                governance.sealed_tasks_total,
                governance.retired_grants,
                governance.purged_grants,
                governance.runtime_full_receipts,
                governance.runtime_sealed_requests,
                governance.runtime_evicted_requests_total,
                governance.runtime_retention_candidates,
                governance.runtime_retention_candidates_peak,
                governance.runtime_retention_candidates_pruned,
            ),
            (0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
        )
        contract = CoreToolContract(runtime, manager)
        for limit in (-1, True, "1"):
            with self.assertRaises((TypeError, ValueError)):
                CoreToolContract(
                    runtime, manager, route_cache_limit=limit
                )  # type: ignore[arg-type]
        self.assertEqual(
            contract.route_cache_stats()["route_cache_entries"], 0
        )
        manager.shutdown(timeout_s=0.2)

    def test_runtime_full_receipt_limit_seals_old_and_preserves_replay(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        runtime = self._runtime(
            handler,
            max_full_receipts=2,
            seal_compacted_requests=True,
        )
        for index in range(1, 5):
            receipt = runtime.invoke(
                ToolRequest(
                    f"req-seal-{index}",
                    "demo.count",
                    {"value": index},
                ),
                AUTH,
            )
            self.assertEqual(
                (receipt.status, receipt.code), ("ok", "OK")
            )
        stats = runtime.retention_stats()
        self.assertEqual(stats["full_receipt_requests"], 2)
        self.assertGreaterEqual(stats["sealed_requests"], 2)
        self.assertIsInstance(
            runtime._requests["req-seal-1"], _SealedRequest
        )
        sealed_record = runtime._requests["req-seal-1"]
        assert isinstance(sealed_record, _SealedRequest)
        self.assertIsNone(sealed_record.token)
        self.assertEqual(
            sealed_record.fingerprint,
            hashlib.sha256(b'{"value":1}').hexdigest(),
        )
        self.assertEqual(len(sealed_record._fingerprint), 32)
        self.assertIsInstance(
            runtime._requests["req-seal-4"], _RequestRecord
        )
        duplicate = runtime.invoke(
            ToolRequest(
                "req-seal-1", "demo.count", {"value": 1}
            ),
            AUTH,
        )
        self.assertEqual(
            (
                duplicate.status,
                duplicate.code,
                duplicate.result,
            ),
            ("terminal_summary", "OK", None),
        )
        conflict = runtime.invoke(
            ToolRequest(
                "req-seal-1", "demo.count", {"value": 2}
            ),
            AUTH,
        )
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        recent = runtime.invoke(
            ToolRequest(
                "req-seal-4", "demo.count", {"value": 4}
            ),
            AUTH,
        )
        self.assertEqual(
            (recent.status, recent.result),
            ("ok", {"value": 4}),
        )
        query = runtime.query_receipt(
            "req-seal-1", "demo.count", AUTH
        )
        self.assertEqual(
            (
                query.state,
                query.status,
                query.code,
                query.result_available,
            ),
            ("terminal", "ok", "OK", False),
        )
        self.assertEqual(calls, [1, 2, 3, 4])

    def test_runtime_waiter_and_running_worker_are_not_sealed_early(
        self,
    ) -> None:
        release = threading.Event()
        started = threading.Event()
        calls: list[int] = []

        def blocking(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            calls.append(arguments["value"])
            started.set()
            release.wait(3.0)
            return {"value": arguments["value"]}

        runtime = self._runtime(
            blocking,
            max_full_receipts=0,
            seal_compacted_requests=True,
        )
        try:
            def invoke_first() -> Any:
                return runtime.invoke(
                    ToolRequest(
                        "req-waiter",
                        "demo.count",
                        {"value": 7},
                    ),
                    AUTH,
                )

            from durable_test_support import async_call

            thread, box = async_call(invoke_first)
            self.assertTrue(started.wait(2.0))
            duplicate_thread, duplicate_box = async_call(
                lambda: runtime.invoke(
                    ToolRequest(
                        "req-waiter",
                        "demo.count",
                        {"value": 7},
                    ),
                    AUTH,
                )
            )
            self._wait_until(
                lambda: (
                    isinstance(
                        runtime._requests["req-waiter"],
                        _RequestRecord,
                    )
                    and runtime._requests["req-waiter"].waiters > 0
                )
            )
            self.assertIsInstance(
                runtime._requests["req-waiter"], _RequestRecord
            )
            waiting_stats = runtime.retention_stats()
            self.assertEqual(
                (
                    waiting_stats["full_receipt_requests"],
                    waiting_stats["retention_candidates"],
                ),
                (0, 0),
            )
            release.set()
            first = join_call(self, thread, box)
            duplicate = join_call(
                self, duplicate_thread, duplicate_box
            )
            self.assertEqual(
                (first.status, first.code, first.result),
                ("ok", "OK", {"value": 7}),
            )
            self.assertEqual(
                (duplicate.status, duplicate.code, duplicate.result),
                ("ok", "OK", {"value": 7}),
            )
            self._wait_until(
                lambda: isinstance(
                    runtime._requests["req-waiter"],
                    _SealedRequest,
                )
            )
            sealed_stats = runtime.retention_stats()
            self.assertEqual(
                (
                    sealed_stats["full_receipt_requests"],
                    sealed_stats["retention_candidates"],
                ),
                (0, 0),
            )
            self.assertGreaterEqual(
                sealed_stats["retention_candidates_peak"], 1
            )
            summary = runtime.invoke(
                ToolRequest(
                    "req-waiter",
                    "demo.count",
                    {"value": 7},
                ),
                AUTH,
            )
            self.assertEqual(
                (summary.status, summary.code, summary.result),
                ("terminal_summary", "OK", None),
            )
            self.assertEqual(calls, [7])
        finally:
            release.set()
            if "thread" in locals():
                thread.join(3.0)
            if "duplicate_thread" in locals():
                duplicate_thread.join(3.0)

    def test_runtime_timeout_worker_not_compacted_until_exit(self) -> None:
        release = threading.Event()
        calls: list[int] = []

        def stubborn(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            calls.append(arguments["value"])
            release.wait(3.0)
            return {"value": arguments["value"]}

        runtime = ToolRuntime(
            cleanup_grace_s=0.01,
            max_full_receipts=0,
            seal_compacted_requests=True,
        )
        start_plugin(
            runtime,
            make_spec(
                handler=stubborn,
                parameters={"value": ParamSpec("integer")},
                timeout_s=0.05,
            ),
        )
        try:
            timed_out = runtime.invoke(
                ToolRequest(
                    "req-timeout-seal",
                    "demo.count",
                    {"value": 9},
                ),
                AUTH,
            )
            self.assertEqual(
                (timed_out.status, timed_out.code),
                ("timeout", "TIMEOUT"),
            )
            record = runtime._requests["req-timeout-seal"]
            self.assertIsInstance(record, _RequestRecord)
            self.assertFalse(record.worker_done)
            self.assertIsNotNone(record.token)
            duplicate = runtime.invoke(
                ToolRequest(
                    "req-timeout-seal",
                    "demo.count",
                    {"value": 9},
                ),
                AUTH,
            )
            self.assertEqual(
                (duplicate.status, duplicate.code),
                ("timeout", "TIMEOUT"),
            )
            release.set()
            self._wait_until(
                lambda: isinstance(
                    runtime._requests["req-timeout-seal"],
                    _SealedRequest,
                )
            )
            summary = runtime.invoke(
                ToolRequest(
                    "req-timeout-seal",
                    "demo.count",
                    {"value": 9},
                ),
                AUTH,
            )
            self.assertEqual(
                (summary.status, summary.code, summary.result),
                ("terminal_summary", "TIMEOUT", None),
            )
            self.assertEqual(calls, [9])
        finally:
            release.set()

    def test_runtime_durable_eviction_keeps_store_replay_and_history(
        self,
    ) -> None:
        db = self.tmp / "retention.sqlite3"
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        store = SqliteStore(db)
        runtime = self._runtime(
            handler,
            store=store,
            max_full_receipts=0,
            seal_compacted_requests=True,
            evict_durable_requests=True,
        )
        receipt = runtime.invoke(
            ToolRequest(
                "req-durable-evict",
                "demo.count",
                {"value": 3},
            ),
            AUTH,
        )
        self.assertEqual(
            (receipt.status, receipt.code, receipt.result),
            ("ok", "OK", {"value": 3}),
        )
        self.assertNotIn("req-durable-evict", runtime._requests)
        stats = runtime.retention_stats()
        self.assertEqual(
            (
                stats["cached_requests"],
                stats["evicted_requests_total"],
                stats["sealed_requests"],
            ),
            (0, 1, 0),
        )
        stored = store.lookup_invocation("req-durable-evict")
        self.assertIsNotNone(stored)
        assert stored is not None
        self.assertEqual(
            (stored.phase, stored.outcome_code, stored.ownership),
            ("terminal", "OK", "unmanaged"),
        )
        self.assertEqual(
            stored.fingerprint,
            hashlib.sha256(b'{"value":3}').hexdigest(),
        )
        self.assertEqual(len(stored.fingerprint), 64)
        duplicate = runtime.invoke(
            ToolRequest(
                "req-durable-evict",
                "demo.count",
                {"value": 3},
            ),
            AUTH,
        )
        self.assertEqual(
            (duplicate.status, duplicate.code, duplicate.result),
            ("terminal_summary", "OK", None),
        )
        conflict = runtime.invoke(
            ToolRequest(
                "req-durable-evict",
                "demo.count",
                {"value": 4},
            ),
            AUTH,
        )
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        query = runtime.query_receipt(
            "req-durable-evict", "demo.count", AUTH
        )
        self.assertEqual(
            (
                query.state,
                query.status,
                query.code,
                query.result_available,
            ),
            ("terminal", "ok", "OK", False),
        )
        fresh_calls: list[int] = []
        fresh_runtime = self._runtime(
            lambda arguments, context: fresh_calls.append(
                arguments["value"]
            )
            or {"value": arguments["value"]},
            store=SqliteStore(db),
            max_full_receipts=0,
            evict_durable_requests=True,
        )
        fresh = fresh_runtime.invoke(
            ToolRequest(
                "req-durable-evict",
                "demo.count",
                {"value": 3},
            ),
            AUTH,
        )
        self.assertEqual(
            (fresh.status, fresh.code, fresh.result),
            ("terminal_summary", "OK", None),
        )
        self.assertEqual(calls, [3])
        self.assertEqual(fresh_calls, [])

    def test_manager_seal_preserves_history_duplicate_conflict_capacity(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        runtime = self._runtime(handler)
        manager = self._manager(
            runtime,
            max_terminal_history=0,
            max_tracked_tasks=2,
            seal_terminal_tasks=True,
        )
        for index in (1, 2):
            submitted = manager.submit_task(
                ToolRequest(
                    f"req-cap-{index}",
                    "demo.count",
                    {"value": index},
                ),
                AUTH,
            )
            self.assertTrue(submitted.accepted)
            done = manager.wait_task(
                f"req-cap-{index}",
                "demo.count",
                AUTH,
                timeout_s=3.0,
            )
            self.assertEqual((done.code, done.state), ("OK", "terminal"))
        self._wait_cleaned(manager, "req-cap-1")
        self._wait_cleaned(manager, "req-cap-2")
        self._wait_until(
            lambda: isinstance(
                manager._tasks["req-cap-1"], _SealedTask
            )
            and isinstance(manager._tasks["req-cap-2"], _SealedTask)
        )
        sealed_cap = manager._tasks["req-cap-1"]
        assert isinstance(sealed_cap, _SealedTask)
        self.assertEqual(
            sealed_cap.fingerprint,
            hashlib.sha256(b'{"value":1}').hexdigest(),
        )
        self.assertEqual(len(sealed_cap._fingerprint), 32)
        stats = manager.stats()
        self.assertEqual(
            (
                stats.tracked_tasks,
                stats.sealed_tasks,
                stats.sealed_tasks_total,
                stats.full_terminal_tasks,
            ),
            (2, 2, 2, 0),
        )
        query = manager.query_task(
            "req-cap-1", "demo.count", AUTH
        )
        self.assertEqual(
            (
                query.state,
                query.status,
                query.code,
                query.accepted,
                query.result_available,
                query.receipt.status,
            ),
            (
                "terminal",
                "terminal_summary",
                "OK",
                True,
                False,
                "terminal_summary",
            ),
        )
        duplicate = manager.submit_task(
            ToolRequest(
                "req-cap-1", "demo.count", {"value": 1}
            ),
            AUTH,
        )
        self.assertTrue(duplicate.accepted)
        self.assertTrue(duplicate.duplicate)
        self.assertEqual(
            (
                duplicate.status,
                duplicate.code,
                duplicate.receipt.status,
            ),
            ("terminal_summary", "OK", "terminal_summary"),
        )
        conflict = manager.submit_task(
            ToolRequest(
                "req-cap-1", "demo.count", {"value": 9}
            ),
            AUTH,
        )
        self.assertFalse(conflict.accepted)
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        rejected = manager.submit_task(
            ToolRequest(
                "req-cap-3", "demo.count", {"value": 3}
            ),
            AUTH,
        )
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.code, "CAPACITY_EXCEEDED")
        self.assertEqual(calls, [1, 2])
        self.assertEqual(
            manager._tasks["req-cap-1"].normalized_arguments, {}
        )

    def test_manager_waiter_defers_seal_until_release(self) -> None:
        release = threading.Event()
        started = threading.Event()
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            started.set()
            release.wait(3.0)
            return {"value": arguments["value"]}

        runtime = self._runtime(handler)
        manager = self._manager(
            runtime,
            max_terminal_history=0,
            seal_terminal_tasks=True,
        )
        try:
            submitted = manager.submit_task(
                ToolRequest(
                    "req-wait-seal",
                    "demo.count",
                    {"value": 5},
                ),
                AUTH,
            )
            self.assertTrue(submitted.accepted)
            self.assertTrue(started.wait(2.0))
            from durable_test_support import async_call

            waiter, box = async_call(
                lambda: manager.wait_task(
                    "req-wait-seal",
                    "demo.count",
                    AUTH,
                    timeout_s=3.0,
                )
            )
            self._wait_until(
                lambda: manager._tasks["req-wait-seal"].waiters > 0
            )
            self.assertIsInstance(
                manager._tasks["req-wait-seal"], _TaskRecord
            )
            release.set()
            waited = join_call(self, waiter, box)
            self.assertEqual(
                (waited.code, waited.receipt.result),
                ("OK", {"value": 5}),
            )
            self._wait_until(
                lambda: isinstance(
                    manager._tasks["req-wait-seal"], _SealedTask
                )
            )
            summary = manager.query_task(
                "req-wait-seal", "demo.count", AUTH
            )
            self.assertEqual(
                (
                    summary.status,
                    summary.code,
                    summary.result_available,
                ),
                ("terminal_summary", "OK", False),
            )
            duplicate = manager.submit_task(
                ToolRequest(
                    "req-wait-seal",
                    "demo.count",
                    {"value": 5},
                ),
                AUTH,
            )
            self.assertTrue(duplicate.duplicate)
            self.assertEqual(duplicate.code, "OK")
            self.assertEqual(calls, [5])
        finally:
            release.set()

    def test_manager_unknown_sealed_not_replayed(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            raise ToolExecutionError("OUTCOME_UNKNOWN")

        runtime = self._runtime(handler)
        manager = self._manager(
            runtime,
            max_terminal_history=0,
            seal_terminal_tasks=True,
        )
        submitted = manager.submit_task(
            ToolRequest(
                "req-unknown-seal",
                "demo.count",
                {"value": 11},
            ),
            AUTH,
        )
        self.assertTrue(submitted.accepted)
        done = manager.wait_task(
            "req-unknown-seal",
            "demo.count",
            AUTH,
            timeout_s=3.0,
        )
        self.assertEqual(
            (done.state, done.status, done.code),
            ("terminal", "unknown", "OUTCOME_UNKNOWN"),
        )
        self._wait_cleaned(manager, "req-unknown-seal")
        self._wait_until(
            lambda: isinstance(
                manager._tasks["req-unknown-seal"], _SealedTask
            )
        )
        query = manager.query_task(
            "req-unknown-seal", "demo.count", AUTH
        )
        self.assertEqual(
            (query.status, query.code, query.result_available),
            ("unknown", "OUTCOME_UNKNOWN", False),
        )
        duplicate = manager.submit_task(
            ToolRequest(
                "req-unknown-seal",
                "demo.count",
                {"value": 11},
            ),
            AUTH,
        )
        self.assertTrue(duplicate.duplicate)
        self.assertEqual(
            (duplicate.status, duplicate.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        conflict = manager.submit_task(
            ToolRequest(
                "req-unknown-seal",
                "demo.count",
                {"value": 12},
            ),
            AUTH,
        )
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, [11])

    def test_manager_queued_cancel_sealed_and_shutdown_clean(
        self,
    ) -> None:
        release = threading.Event()
        started = threading.Event()
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            started.set()
            release.wait(3.0)
            return {"value": arguments["value"]}

        runtime = self._runtime(handler)
        manager = self._manager(
            runtime,
            max_concurrency=1,
            max_queue_size=1,
            max_terminal_history=0,
            seal_terminal_tasks=True,
        )
        try:
            running = manager.submit_task(
                ToolRequest(
                    "req-seal-run",
                    "demo.count",
                    {"value": 1},
                ),
                AUTH,
            )
            self.assertTrue(running.accepted)
            self.assertTrue(started.wait(2.0))
            queued = manager.submit_task(
                ToolRequest(
                    "req-seal-queue",
                    "demo.count",
                    {"value": 2},
                ),
                AUTH,
            )
            self.assertTrue(queued.accepted)
            canceled = manager.cancel_task(
                "req-seal-queue", "demo.count", AUTH
            )
            self.assertEqual(
                (canceled.state, canceled.status, canceled.code),
                (
                    "terminal",
                    "terminal_summary",
                    "CANCELLED",
                ),
            )
            self._wait_until(
                lambda: isinstance(
                    manager._tasks["req-seal-queue"],
                    _SealedTask,
                )
            )
            self.assertIsInstance(
                manager._tasks["req-seal-run"], _TaskRecord
            )
            history = manager.query_task(
                "req-seal-queue", "demo.count", AUTH
            )
            self.assertEqual(
                (
                    history.state,
                    history.status,
                    history.code,
                    history.result_available,
                ),
                (
                    "terminal",
                    "terminal_summary",
                    "CANCELLED",
                    False,
                ),
            )
            duplicate = manager.submit_task(
                ToolRequest(
                    "req-seal-queue",
                    "demo.count",
                    {"value": 2},
                ),
                AUTH,
            )
            self.assertTrue(duplicate.duplicate)
            self.assertEqual(duplicate.code, "CANCELLED")
            release.set()
            done = manager.wait_task(
                "req-seal-run",
                "demo.count",
                AUTH,
                timeout_s=3.0,
            )
            self.assertEqual(done.code, "OK")
            self._wait_cleaned(manager, "req-seal-run")
            self._wait_until(
                lambda: isinstance(
                    manager._tasks["req-seal-run"], _SealedTask
                )
            )
            receipt = manager.shutdown(timeout_s=1.0)
            self.assertEqual(receipt.code, "SHUTDOWN_COMPLETE")
            self.assertEqual(calls, [1])
        finally:
            release.set()

    def test_persistent_unknown_row_under_governance_not_replayed(
        self,
    ) -> None:
        db = self.tmp / "unknown.sqlite3"
        digest = hashlib.sha256(b'{"value":5}').hexdigest()
        store = SqliteStore(db)
        claim = store.claim("req-unknown-store", "demo.count", digest)
        self.assertEqual(claim.kind, "claimed")
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        runtime = self._runtime(
            handler,
            store=SqliteStore(db),
            max_full_receipts=0,
            seal_compacted_requests=True,
            evict_durable_requests=True,
        )
        manager = self._manager(
            runtime,
            max_terminal_history=0,
            seal_terminal_tasks=True,
        )
        submitted = manager.submit_task(
            ToolRequest(
                "req-unknown-store",
                "demo.count",
                {"value": 5},
            ),
            AUTH,
        )
        self.assertTrue(submitted.accepted)
        done = manager.wait_task(
            "req-unknown-store",
            "demo.count",
            AUTH,
            timeout_s=3.0,
        )
        self.assertEqual(
            (done.state, done.status, done.code),
            ("terminal", "unknown", "OUTCOME_UNKNOWN"),
        )
        self._wait_cleaned(manager, "req-unknown-store")
        self._wait_until(
            lambda: isinstance(
                manager._tasks["req-unknown-store"], _SealedTask
            )
        )
        self.assertEqual(
            (
                store.lookup(
                    "req-unknown-store", "demo.count"
                ).kind,
                store.lookup(
                    "req-unknown-store", "demo.count"
                ).outcome_code,
            ),
            ("unknown", None),
        )
        duplicate = manager.submit_task(
            ToolRequest(
                "req-unknown-store",
                "demo.count",
                {"value": 5},
            ),
            AUTH,
        )
        self.assertTrue(duplicate.duplicate)
        self.assertEqual(duplicate.code, "OUTCOME_UNKNOWN")
        fresh_calls: list[int] = []
        fresh_runtime = self._runtime(
            lambda arguments, context: fresh_calls.append(
                arguments["value"]
            )
            or {"value": arguments["value"]},
            store=SqliteStore(db),
        )
        fresh = fresh_runtime.invoke(
            ToolRequest(
                "req-unknown-store",
                "demo.count",
                {"value": 5},
            ),
            AUTH,
        )
        self.assertEqual(
            (fresh.status, fresh.code), ("unknown", "OUTCOME_UNKNOWN")
        )
        self.assertEqual(calls, [])
        self.assertEqual(fresh_calls, [])

    def test_retired_grant_compaction_isolation_and_capacity(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        clock = _ManualClock(0.0)
        runtime = self._runtime(
            handler,
            max_full_receipts=0,
            seal_compacted_requests=True,
        )
        manager = self._manager(
            runtime,
            max_terminal_history=0,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
            max_retired_grants=2,
            clock=clock,
        )
        grant1 = manager.issue_task_authorization(
            AUTH, name="grant-one"
        )
        manager.submit_task(
            ToolRequest(
                "req-grant-1", "demo.count", {"value": 1}
            ),
            grant1,
        )
        done1 = manager.wait_task(
            "req-grant-1", "demo.count", grant1, timeout_s=3.0
        )
        self.assertEqual(done1.code, "OK")
        self._wait_cleaned(manager, "req-grant-1")
        self._wait_until(
            lambda: isinstance(
                manager._tasks["req-grant-1"], _SealedTask
            )
        )
        self.assertIsInstance(
            manager._grants[grant1.grant_id], _GrantState
        )
        self.assertTrue(manager.task_authorization_valid(grant1))
        self.assertIsInstance(
            runtime._requests["req-grant-1"], _SealedRequest
        )
        sealed_grant = runtime._requests["req-grant-1"]
        sealed_manager_grant = manager._tasks["req-grant-1"]
        assert isinstance(sealed_grant, _SealedRequest)
        assert isinstance(sealed_manager_grant, _SealedTask)
        self.assertIs(
            sealed_manager_grant._fingerprint,
            sealed_grant._fingerprint,
        )
        self.assertEqual(
            sealed_grant.fingerprint,
            hashlib.sha256(b'{"value":1}').hexdigest(),
        )
        self.assertEqual(
            sealed_manager_grant.fingerprint,
            sealed_grant.fingerprint,
        )
        direct_raw_query = runtime.query_receipt(
            "req-grant-1", "demo.count", AUTH
        )
        self.assertEqual(
            (direct_raw_query.state, direct_raw_query.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        direct_raw_invoke = runtime.invoke(
            ToolRequest(
                "req-grant-1", "demo.count", {"value": 1}
            ),
            AUTH,
        )
        self.assertEqual(
            direct_raw_invoke.code, "REQUEST_CONFLICT"
        )
        self.assertEqual(
            manager.query_task(
                "req-grant-1", "demo.count", grant1
            ).code,
            "OK",
        )
        raw_denied = manager.query_task(
            "req-grant-1", "demo.count", AUTH
        )
        self.assertEqual(
            (raw_denied.state, raw_denied.code),
            ("denied", "PERMISSION_DENIED"),
        )
        raw_submit = manager.submit_task(
            ToolRequest(
                "req-grant-1", "demo.count", {"value": 1}
            ),
            AUTH,
        )
        self.assertFalse(raw_submit.accepted)
        self.assertEqual(raw_submit.code, "PERMISSION_DENIED")
        duplicate = manager.submit_task(
            ToolRequest(
                "req-grant-1", "demo.count", {"value": 1}
            ),
            grant1,
        )
        self.assertTrue(duplicate.accepted)
        self.assertTrue(duplicate.duplicate)
        self.assertEqual(duplicate.code, "OK")
        conflict = manager.submit_task(
            ToolRequest(
                "req-grant-1", "demo.count", {"value": 2}
            ),
            grant1,
        )
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        revoked = manager.revoke_task_authorization(grant1)
        self.assertEqual(
            (revoked.code, revoked.revoked), ("REVOKED", True)
        )
        retired1 = manager._grants[grant1.grant_id]
        self.assertIsInstance(retired1, _RetiredGrant)
        assert isinstance(retired1, _RetiredGrant)
        self.assertEqual(
            (retired1.revoked, retired1.expired), (True, False)
        )
        self.assertFalse(manager.task_authorization_valid(grant1))
        self.assertEqual(
            manager.query_task(
                "req-grant-1", "demo.count", grant1
            ).code,
            "PERMISSION_DENIED",
        )
        self.assertEqual(
            manager.revoke_task_authorization(grant1).code,
            "ALREADY_REVOKED",
        )
        self.assertEqual(
            manager.revoke_task_authorization(
                grant1.grant_id
            ).code,
            "ALREADY_REVOKED",
        )

        grant2 = manager.issue_task_authorization(
            AUTH, name="grant-two", expires_in_s=5.0
        )
        manager.submit_task(
            ToolRequest(
                "req-grant-2", "demo.count", {"value": 2}
            ),
            grant2,
        )
        done2 = manager.wait_task(
            "req-grant-2", "demo.count", grant2, timeout_s=3.0
        )
        self.assertEqual(done2.code, "OK")
        self._wait_cleaned(manager, "req-grant-2")
        self._wait_until(
            lambda: isinstance(
                manager._tasks["req-grant-2"], _SealedTask
            )
        )
        self.assertEqual(
            manager.query_task(
                "req-grant-2", "demo.count", grant2
            ).code,
            "OK",
        )
        clock.advance(6.0)
        manager.maintain()
        retired2 = manager._grants[grant2.grant_id]
        self.assertIsInstance(retired2, _RetiredGrant)
        assert isinstance(retired2, _RetiredGrant)
        self.assertEqual(
            (retired2.revoked, retired2.expired), (False, True)
        )
        self.assertFalse(manager.task_authorization_valid(grant2))
        expired_query = manager.query_task(
            "req-grant-2", "demo.count", grant2
        )
        self.assertEqual(
            (expired_query.state, expired_query.code),
            ("denied", "PERMISSION_DENIED"),
        )
        expired_revoke = manager.revoke_task_authorization(grant2)
        self.assertEqual(
            (expired_revoke.code, expired_revoke.revoked),
            ("REVOKED", True),
        )
        self.assertEqual(
            manager.revoke_task_authorization(grant2).code,
            "ALREADY_REVOKED",
        )

        grant3 = manager.issue_task_authorization(
            AUTH, name="grant-three"
        )
        manager.submit_task(
            ToolRequest(
                "req-grant-3", "demo.count", {"value": 3}
            ),
            grant3,
        )
        manager.wait_task(
            "req-grant-3", "demo.count", grant3, timeout_s=3.0
        )
        self._wait_cleaned(manager, "req-grant-3")
        self._wait_until(
            lambda: isinstance(
                manager._tasks["req-grant-3"], _SealedTask
            )
        )
        self.assertEqual(
            manager.revoke_task_authorization(grant3).code,
            "REVOKED",
        )
        self.assertNotIn(grant1.grant_id, manager._grants)
        self.assertIn(grant2.grant_id, manager._grants)
        self.assertIn(grant3.grant_id, manager._grants)
        stats = manager.stats()
        self.assertEqual(
            (
                stats.retired_grants,
                stats.purged_grants,
                stats.sealed_tasks,
            ),
            (2, 1, 3),
        )
        self.assertFalse(manager.task_authorization_valid(grant1))
        self.assertEqual(
            manager.revoke_task_authorization(grant1).code,
            "GRANT_NOT_FOUND",
        )
        for auth in (grant1, grant2, grant3, AUTH):
            denied = manager.query_task(
                "req-grant-1", "demo.count", auth
            )
            if auth is AUTH:
                self.assertEqual(
                    (denied.state, denied.code),
                    ("denied", "PERMISSION_DENIED"),
                )
            else:
                self.assertEqual(
                    (denied.state, denied.code),
                    ("denied", "PERMISSION_DENIED"),
                )
        grant4 = manager.issue_task_authorization(
            AUTH, name="grant-four"
        )
        self.assertEqual(
            manager.query_task(
                "req-grant-1", "demo.count", grant4
            ).code,
            "PERMISSION_DENIED",
        )
        manager.submit_task(
            ToolRequest(
                "req-grant-4", "demo.count", {"value": 4}
            ),
            grant4,
        )
        done4 = manager.wait_task(
            "req-grant-4", "demo.count", grant4, timeout_s=3.0
        )
        self.assertEqual(done4.code, "OK")
        self.assertEqual(calls, [1, 2, 3, 4])

    def test_retired_grant_capacity_zero_and_active_grant_retained(
        self,
    ) -> None:
        runtime = self._runtime(
            lambda arguments, context: {"value": arguments["value"]}
        )
        manager = self._manager(
            runtime,
            max_terminal_history=0,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
            max_retired_grants=0,
        )
        grant = manager.issue_task_authorization(AUTH, name="zero")
        manager.submit_task(
            ToolRequest(
                "req-grant-zero", "demo.count", {"value": 1}
            ),
            grant,
        )
        done = manager.wait_task(
            "req-grant-zero", "demo.count", grant, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        self._wait_cleaned(manager, "req-grant-zero")
        self._wait_until(
            lambda: isinstance(
                manager._tasks["req-grant-zero"], _SealedTask
            )
        )
        self.assertIsInstance(
            manager._grants[grant.grant_id], _GrantState
        )
        self.assertTrue(manager.task_authorization_valid(grant))
        self.assertEqual(
            manager.revoke_task_authorization(grant).code,
            "REVOKED",
        )
        self.assertNotIn(grant.grant_id, manager._grants)
        stats = manager.stats()
        self.assertEqual(
            (stats.retired_grants, stats.purged_grants),
            (0, 1),
        )
        self.assertFalse(manager.task_authorization_valid(grant))
        denied = manager.query_task(
            "req-grant-zero", "demo.count", grant
        )
        self.assertEqual(
            (denied.state, denied.code),
            ("denied", "PERMISSION_DENIED"),
        )
        self.assertEqual(
            manager.revoke_task_authorization(grant).code,
            "GRANT_NOT_FOUND",
        )

    def test_route_cache_bound_eviction_and_manager_fallback(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        runtime = self._runtime(handler)
        manager = self._manager(
            runtime, max_concurrency=2, max_queue_size=4
        )
        contract = CoreToolContract(
            runtime, manager, route_cache_limit=2
        )
        binding = CoreHostBinding("scope-retention", AUTH)
        request_ids: list[str] = []
        for index in range(1, 4):
            response = contract.handle(
                {
                    "version": 1,
                    "message_id": f"m-submit-{index}",
                    "method": "submit_task",
                    "operation": "op-route",
                    "tool_call_id": f"call-{index}",
                    "tool_id": "demo.count",
                    "arguments": {"value": index},
                },
                binding,
            )
            self.assertTrue(response["ok"])
            request_id = derive_core_request_id(
                "scope-retention", "op-route", f"call-{index}"
            )
            request_ids.append(request_id)
            done = manager.wait_task(
                request_id,
                "demo.count",
                AUTH,
                timeout_s=3.0,
            )
            self.assertEqual(done.code, "OK")
        stats = contract.route_cache_stats()
        self.assertEqual(
            (stats["route_cache_entries"], stats["route_cache_limit"]),
            (2, 2),
        )
        self.assertGreaterEqual(stats["route_cache_evictions"], 1)
        self.assertNotIn(request_ids[0], contract._tool_ids)
        queried = contract.handle(
            {
                "version": 1,
                "message_id": "m-query-old",
                "method": "query_task",
                "operation": "op-route",
                "tool_call_id": "call-1",
            },
            binding,
        )
        self.assertTrue(queried["ok"])
        self.assertEqual(queried["result"]["state"], "terminal")
        self.assertEqual(queried["result"]["code"], "OK")
        self.assertEqual(
            queried["result"]["receipt"]["result"]["value"], 1
        )
        self.assertEqual(
            contract.route_cache_stats()["route_cache_entries"], 2
        )
        conflict = contract.handle(
            {
                "version": 1,
                "message_id": "m-conflict",
                "method": "submit_task",
                "operation": "op-route",
                "tool_call_id": "call-1",
                "tool_id": "demo.count",
                "arguments": {"value": 99},
            },
            binding,
        )
        self.assertTrue(conflict["ok"])
        self.assertFalse(conflict["result"]["accepted"])
        self.assertEqual(conflict["result"]["state"], "rejected")
        self.assertEqual(
            conflict["result"]["code"], "REQUEST_CONFLICT"
        )
        self.assertEqual(calls, [1, 2, 3])
        zero_cache = CoreToolContract(
            runtime, manager, route_cache_limit=0
        )
        response = zero_cache.handle(
            {
                "version": 1,
                "message_id": "m-zero-submit",
                "method": "submit_task",
                "operation": "op-route-zero",
                "tool_call_id": "call-zero",
                "tool_id": "demo.count",
                "arguments": {"value": 4},
            },
            binding,
        )
        self.assertTrue(response["ok"])
        zero_id = derive_core_request_id(
            "scope-retention", "op-route-zero", "call-zero"
        )
        self.assertEqual(
            manager.wait_task(
                zero_id, "demo.count", AUTH, timeout_s=3.0
            ).code,
            "OK",
        )
        self.assertEqual(
            zero_cache.route_cache_stats()["route_cache_entries"], 0
        )
        self.assertEqual(
            zero_cache.route_cache_stats()["route_cache_evictions"], 0
        )
        zero_query = zero_cache.handle(
            {
                "version": 1,
                "message_id": "m-zero-query",
                "method": "query_task",
                "operation": "op-route-zero",
                "tool_call_id": "call-zero",
            },
            binding,
        )
        self.assertTrue(zero_query["ok"])
        self.assertEqual(zero_query["result"]["state"], "terminal")
        self.assertEqual(calls, [1, 2, 3, 4])

    def test_collector_compact_and_legacy_profiles_agree(self) -> None:
        for compact in (True, False):
            recorder = stability_acceptance._Recorder(compact=compact)
            recorder.expect_execution("soak.sqlite", 0)
            recorder.record_execution("soak.sqlite", 0)
            for value in (1, 2, 3):
                recorder.expect_execution("soak.echo", value)
                recorder.record_execution("soak.echo", value)
            recorder.record_execution("soak.echo", 2)
            recorder.record_execution("soak.echo", 4)
            result = recorder.verify_execution_identities()
            self.assertFalse(result["ok"])
            self.assertEqual(result["unique_executed_values"], 5)
            self.assertEqual(result["max_executions_per_value"], 2)
            self.assertEqual(
                result["duplicate_violations"],
                {"soak.echo:2": 2},
            )
            self.assertEqual(result["unexpected_actual_values"], 1)
            self.assertEqual(result["missing_expected_values"], 0)
            self.assertEqual(recorder.execution_count("soak.echo", 2), 2)
            self.assertEqual(recorder.execution_count("soak.echo", 9), 0)
            child = recorder.register_process_child(1234, "normal")
            self.assertFalse(child["reaped"])
            self.assertEqual(child["pid"], 1234)
            recorder.mark_process_child_reaped(child, 1.5)
            self.assertTrue(child["reaped"])
            self.assertEqual(recorder.reaped_process_count, 1)
            evidence = recorder.process_children_evidence()
            self.assertEqual(len(evidence), 1)
            self.assertEqual(evidence[0]["pid"], 1234)
            self.assertTrue(evidence[0]["reaped"])
            stats = recorder.collector_stats()
            if compact:
                self.assertEqual(
                    stats["ledger_mode"], "compact_bytearray"
                )
                self.assertLess(stats["ledger_total_bytes"], 128)
                self.assertEqual(
                    stats["process_children_storage"],
                    "slots_without_dict",
                )
            else:
                self.assertEqual(stats["ledger_mode"], "dict_and_set")
                self.assertEqual(
                    stats["process_children_storage"],
                    "dict_per_child",
                )
            with self.assertRaises(AssertionError):
                recorder.mark_process_child_reaped(child, 2.0)
            matched = stability_acceptance._Recorder(
                compact=compact
            )
            matched.expect_execution("soak.sqlite", 0)
            matched.record_execution("soak.sqlite", 0)
            for value in (1, 2):
                matched.expect_execution("soak.echo", value)
                matched.record_execution("soak.echo", value)
            matched_result = (
                matched.verify_execution_identities()
            )
            self.assertTrue(matched_result["ok"])
            self.assertEqual(
                matched_result["duplicate_violations"], {}
            )
            self.assertEqual(
                matched_result["max_executions_per_value"], 1
            )
        parser = stability_acceptance._build_parser()
        default_args = parser.parse_args(["--output", "x.json"])
        self.assertEqual(
            default_args.retention_profile, "governed"
        )
        legacy_args = parser.parse_args(
            [
                "--output",
                "x.json",
                "--retention-profile",
                "legacy",
            ]
        )
        self.assertEqual(legacy_args.retention_profile, "legacy")

    def test_retention_stress_many_records_stay_bounded(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        runtime = self._runtime(
            handler,
            max_full_receipts=8,
            seal_compacted_requests=True,
        )
        total = 120
        for index in range(1, total + 1):
            receipt = runtime.invoke(
                ToolRequest(
                    f"req-stress-{index}",
                    "demo.count",
                    {"value": index},
                ),
                AUTH,
            )
            self.assertEqual(
                (receipt.status, receipt.code), ("ok", "OK")
            )
        stats = runtime.retention_stats()
        self.assertEqual(stats["cached_requests"], total)
        self.assertLessEqual(stats["full_receipt_requests"], 8)
        self.assertEqual(
            stats["sealed_requests"],
            total - stats["full_receipt_requests"],
        )
        self.assertGreaterEqual(
            stats["compacted_requests_total"], total - 8
        )
        self.assertIsInstance(
            runtime._requests["req-stress-1"], _SealedRequest
        )
        oldest = runtime.invoke(
            ToolRequest(
                "req-stress-1", "demo.count", {"value": 1}
            ),
            AUTH,
        )
        self.assertEqual(
            (oldest.status, oldest.code, oldest.result),
            ("terminal_summary", "OK", None),
        )
        conflict = runtime.invoke(
            ToolRequest(
                "req-stress-1", "demo.count", {"value": 2}
            ),
            AUTH,
        )
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(runtime.maintain_retention(), stats)
        self.assertEqual(calls, list(range(1, total + 1)))

        manager_runtime = self._runtime(handler)
        manager = self._manager(
            manager_runtime,
            max_concurrency=2,
            max_queue_size=4,
            max_terminal_history=4,
            max_tracked_tasks=256,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
            max_retired_grants=16,
        )
        manager_total = 60
        for index in range(1, manager_total + 1):
            submitted = manager.submit_task(
                ToolRequest(
                    f"req-mstress-{index}",
                    "demo.count",
                    {"value": 1000 + index},
                ),
                AUTH,
            )
            self.assertTrue(submitted.accepted)
            done = manager.wait_task(
                f"req-mstress-{index}",
                "demo.count",
                AUTH,
                timeout_s=3.0,
            )
            self.assertEqual(done.code, "OK")
        for index in range(1, manager_total + 1):
            self._wait_cleaned(manager, f"req-mstress-{index}")
        self._wait_until(
            lambda: manager.stats().sealed_tasks >= manager_total - 4
        )
        governance = manager.stats()
        self.assertEqual(governance.tracked_tasks, manager_total)
        self.assertGreaterEqual(
            governance.sealed_tasks, manager_total - 4
        )
        self.assertLessEqual(governance.full_terminal_tasks, 4)
        duplicate = manager.submit_task(
            ToolRequest(
                "req-mstress-1",
                "demo.count",
                {"value": 1001},
            ),
            AUTH,
        )
        self.assertTrue(duplicate.duplicate)
        self.assertTrue(duplicate.accepted)
        self.assertEqual(duplicate.code, "OK")
        query = manager.query_task(
            "req-mstress-1", "demo.count", AUTH
        )
        self.assertEqual(
            (
                query.state,
                query.code,
                query.result_available,
            ),
            ("terminal", "OK", False),
        )
        self.assertEqual(
            calls,
            list(range(1, total + 1))
            + list(range(1001, 1001 + manager_total)),
        )

    def test_runtime_candidates_stay_synced_with_manager_compaction(
        self,
    ) -> None:
        for durable in (False, True):
            with self.subTest(durable=durable):
                calls: list[int] = []

                def handler(
                    arguments: dict[str, Any], context: Any
                ) -> Any:
                    calls.append(arguments["value"])
                    return {"value": arguments["value"]}

                db = self.tmp / f"candidates-{durable}.sqlite3"
                store = SqliteStore(db) if durable else None
                runtime = self._runtime(
                    handler,
                    store=store,
                    max_full_receipts=8,
                    seal_compacted_requests=True,
                    evict_durable_requests=durable,
                )
                manager = self._manager(
                    runtime,
                    max_concurrency=2,
                    max_queue_size=4,
                    max_terminal_history=0,
                    seal_terminal_tasks=True,
                )
                direct = runtime.invoke(
                    ToolRequest(
                        "req-direct-candidate",
                        "demo.count",
                        {"value": 9000},
                    ),
                    AUTH,
                )
                self.assertEqual(
                    (direct.status, direct.result),
                    ("ok", {"value": 9000}),
                )
                task_total = 30
                for index in range(1, task_total + 1):
                    request_id = f"req-cand-{durable}-{index}"
                    submitted = manager.submit_task(
                        ToolRequest(
                            request_id,
                            "demo.count",
                            {"value": index},
                        ),
                        AUTH,
                    )
                    self.assertTrue(submitted.accepted)
                    done = manager.wait_task(
                        request_id,
                        "demo.count",
                        AUTH,
                        timeout_s=3.0,
                    )
                    self.assertEqual(done.code, "OK")
                    self._wait_cleaned(manager, request_id)
                    self._wait_until(
                        lambda rid=request_id: isinstance(
                            manager._tasks[rid], _SealedTask
                        )
                    )
                stats = runtime.retention_stats()
                self.assertEqual(
                    (
                        stats["full_receipt_requests"],
                        stats["retention_candidates"],
                    ),
                    (1, 1),
                )
                self.assertLessEqual(
                    stats["retention_candidates_peak"], 8
                )
                self.assertGreaterEqual(
                    stats["retention_candidates_peak"], 1
                )
                self.assertEqual(
                    manager.stats().runtime_retention_candidates, 1
                )
                if durable:
                    self.assertEqual(
                        (
                            stats["cached_requests"],
                            stats["sealed_requests"],
                            stats["evicted_requests_total"],
                        ),
                        (1, 0, task_total),
                    )
                else:
                    self.assertEqual(
                        (
                            stats["cached_requests"],
                            stats["sealed_requests"],
                            stats["evicted_requests_total"],
                        ),
                        (task_total + 1, task_total, 0),
                    )
                direct_duplicate = runtime.invoke(
                    ToolRequest(
                        "req-direct-candidate",
                        "demo.count",
                        {"value": 9000},
                    ),
                    AUTH,
                )
                self.assertEqual(
                    (
                        direct_duplicate.status,
                        direct_duplicate.result,
                    ),
                    ("ok", {"value": 9000}),
                )
                task_id = f"req-cand-{durable}-1"
                task_duplicate = runtime.invoke(
                    ToolRequest(
                        task_id, "demo.count", {"value": 1}
                    ),
                    AUTH,
                )
                self.assertEqual(
                    (
                        task_duplicate.status,
                        task_duplicate.code,
                        task_duplicate.result,
                    ),
                    ("terminal_summary", "OK", None),
                )
                task_conflict = runtime.invoke(
                    ToolRequest(
                        task_id, "demo.count", {"value": 2}
                    ),
                    AUTH,
                )
                self.assertEqual(
                    task_conflict.code, "REQUEST_CONFLICT"
                )
                self.assertEqual(
                    calls, [9000] + list(range(1, task_total + 1))
                )

    def test_durable_eviction_requires_exact_projection_and_is_conservative(
        self,
    ) -> None:
        cases = (
            "tool",
            "fingerprint",
            "phase",
            "outcome",
            "ownership-managed",
            "ownership-null",
            "missing",
            "lookup-error",
        )

        def tamper(db: Path, case: str) -> None:
            conn = sqlite3.connect(str(db))
            try:
                request_id = f"req-proof-{case}"
                if case == "tool":
                    conn.execute(
                        "UPDATE tool_requests SET tool_id = ? "
                        "WHERE request_id = ?",
                        ("demo.other", request_id),
                    )
                elif case == "fingerprint":
                    conn.execute(
                        "UPDATE tool_requests SET fingerprint = ? "
                        "WHERE request_id = ?",
                        ("f" * 64, request_id),
                    )
                elif case == "phase":
                    conn.execute(
                        "UPDATE tool_requests SET phase = 'claimed', "
                        "outcome_code = NULL WHERE request_id = ?",
                        (request_id,),
                    )
                elif case == "outcome":
                    conn.execute(
                        "UPDATE tool_requests SET outcome_code = ? "
                        "WHERE request_id = ?",
                        ("TOOL_FAILED", request_id),
                    )
                elif case == "ownership-managed":
                    conn.execute(
                        "UPDATE tool_requests SET ownership = 'managed' "
                        "WHERE request_id = ?",
                        (request_id,),
                    )
                elif case == "ownership-null":
                    conn.execute(
                        "UPDATE tool_requests SET ownership = NULL "
                        "WHERE request_id = ?",
                        (request_id,),
                    )
                elif case == "missing":
                    conn.execute(
                        "DELETE FROM tool_requests "
                        "WHERE request_id = ?",
                        (request_id,),
                    )
                else:
                    raise AssertionError(f"unknown case {case}")
                conn.commit()
            finally:
                conn.close()

        for case in cases:
            with self.subTest(case=case):
                calls: list[int] = []

                def handler(
                    arguments: dict[str, Any], context: Any
                ) -> Any:
                    calls.append(arguments["value"])
                    return {"value": arguments["value"]}

                db = self.tmp / f"proof-{case}.sqlite3"
                store = SqliteStore(db)
                runtime = self._runtime(
                    handler,
                    store=store,
                    max_full_receipts=1,
                    seal_compacted_requests=True,
                    evict_durable_requests=True,
                )
                request_id = f"req-proof-{case}"
                first = runtime.invoke(
                    ToolRequest(
                        request_id,
                        "demo.count",
                        {"value": 1},
                    ),
                    AUTH,
                )
                self.assertEqual(first.code, "OK")
                if case == "lookup-error":
                    with mock.patch.object(
                        store,
                        "lookup_invocation",
                        side_effect=StoreError("synthetic lookup error"),
                    ):
                        second = runtime.invoke(
                            ToolRequest(
                                f"req-proof-trigger-{case}",
                                "demo.count",
                                {"value": 2},
                            ),
                            AUTH,
                        )
                else:
                    tamper(db, case)
                    second = runtime.invoke(
                        ToolRequest(
                            f"req-proof-trigger-{case}",
                            "demo.count",
                            {"value": 2},
                        ),
                        AUTH,
                    )
                self.assertEqual(second.code, "OK")
                retained = runtime._requests.get(request_id)
                self.assertIsInstance(retained, _SealedRequest)
                assert isinstance(retained, _SealedRequest)
                self.assertEqual(
                    retained.fingerprint,
                    hashlib.sha256(b'{"value":1}').hexdigest(),
                )
                stats = runtime.retention_stats()
                self.assertEqual(
                    (
                        stats["evicted_requests_total"],
                        stats["sealed_requests"],
                        stats["full_receipt_requests"],
                        stats["retention_candidates"],
                    ),
                    (0, 1, 1, 1),
                )
                duplicate = runtime.invoke(
                    ToolRequest(
                        request_id,
                        "demo.count",
                        {"value": 1},
                    ),
                    AUTH,
                )
                self.assertEqual(
                    (
                        duplicate.status,
                        duplicate.code,
                        duplicate.result,
                    ),
                    ("terminal_summary", "OK", None),
                )
                conflict = runtime.invoke(
                    ToolRequest(
                        request_id,
                        "demo.count",
                        {"value": 9},
                    ),
                    AUTH,
                )
                self.assertEqual(conflict.code, "REQUEST_CONFLICT")
                self.assertEqual(calls, [1, 2])

    def test_durable_eviction_never_removes_managed_protected_records(
        self,
    ) -> None:
        db = self.tmp / "managed-proof.sqlite3"
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        store = SqliteStore(db)
        runtime = self._runtime(
            handler,
            store=store,
            max_full_receipts=0,
            seal_compacted_requests=True,
            evict_durable_requests=True,
        )
        manager = self._manager(
            runtime,
            max_terminal_history=0,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
        )
        grant = manager.issue_task_authorization(
            AUTH, name="managed-eviction"
        )
        request_id = "req-managed-no-evict"
        manager.submit_task(
            ToolRequest(
                request_id, "demo.count", {"value": 5}
            ),
            grant,
        )
        done = manager.wait_task(
            request_id, "demo.count", grant, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        self._wait_cleaned(manager, request_id)
        self._wait_until(
            lambda: isinstance(
                manager._tasks[request_id], _SealedTask
            )
            and isinstance(
                runtime._requests.get(request_id), _SealedRequest
            )
        )
        stats = runtime.retention_stats()
        self.assertEqual(
            (
                stats["cached_requests"],
                stats["sealed_requests"],
                stats["evicted_requests_total"],
            ),
            (1, 1, 0),
        )
        stored = store.lookup_invocation(request_id)
        self.assertIsNotNone(stored)
        assert stored is not None
        self.assertEqual(stored.ownership, "managed")
        self.assertIsNone(stored.tool_id)
        self.assertIsNone(stored.fingerprint)
        self.assertIsNone(stored.phase)
        raw_query = runtime.query_receipt(
            request_id, "demo.count", AUTH
        )
        self.assertEqual(
            (raw_query.state, raw_query.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        raw_invoke = runtime.invoke(
            ToolRequest(
                request_id, "demo.count", {"value": 5}
            ),
            AUTH,
        )
        self.assertEqual(raw_invoke.code, "REQUEST_CONFLICT")
        self.assertEqual(
            manager.query_task(
                request_id, "demo.count", grant
            ).code,
            "OK",
        )
        duplicate = manager.submit_task(
            ToolRequest(
                request_id, "demo.count", {"value": 5}
            ),
            grant,
        )
        self.assertTrue(duplicate.accepted)
        self.assertTrue(duplicate.duplicate)
        self.assertEqual(duplicate.code, "OK")
        fresh_calls: list[int] = []
        fresh_runtime = self._runtime(
            lambda arguments, context: fresh_calls.append(
                arguments["value"]
            )
            or {"value": arguments["value"]},
            store=SqliteStore(db),
        )
        fresh_query = fresh_runtime.query_receipt(
            request_id, "demo.count", AUTH
        )
        self.assertEqual(
            (fresh_query.state, fresh_query.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        fresh_invoke = fresh_runtime.invoke(
            ToolRequest(
                request_id, "demo.count", {"value": 5}
            ),
            AUTH,
        )
        self.assertEqual(
            fresh_invoke.code, "REQUEST_CONFLICT"
        )
        fresh_manager = self._manager(
            fresh_runtime,
            max_concurrency=1,
            max_queue_size=1,
        )
        fresh_grant = fresh_manager.issue_task_authorization(
            AUTH, name="managed-eviction-new"
        )
        fresh_manager.submit_task(
            ToolRequest(
                request_id, "demo.count", {"value": 5}
            ),
            fresh_grant,
        )
        fresh_done = fresh_manager.wait_task(
            request_id,
            "demo.count",
            fresh_grant,
            timeout_s=3.0,
        )
        self.assertEqual(
            (fresh_done.status, fresh_done.code),
            ("conflict", "REQUEST_CONFLICT"),
        )
        self.assertEqual(calls, [5])
        self.assertEqual(fresh_calls, [])
        self.assertEqual(
            store.lookup_invocation(request_id).ownership,
            "managed",
        )

    def test_durable_eviction_fallback_is_compact_even_without_seal_flag(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        db_mismatch = self.tmp / "fallback-mismatch.sqlite3"
        store_mismatch = SqliteStore(db_mismatch)
        runtime = self._runtime(
            handler,
            store=store_mismatch,
            max_full_receipts=1,
            seal_compacted_requests=False,
            evict_durable_requests=True,
        )
        first = runtime.invoke(
            ToolRequest(
                "req-fallback-1",
                "demo.count",
                {"value": 1},
            ),
            AUTH,
        )
        self.assertEqual(first.code, "OK")
        conn = sqlite3.connect(str(db_mismatch))
        try:
            conn.execute(
                "UPDATE tool_requests SET fingerprint = ? "
                "WHERE request_id = ?",
                ("a" * 64, "req-fallback-1"),
            )
            conn.commit()
        finally:
            conn.close()
        second = runtime.invoke(
            ToolRequest(
                "req-fallback-2",
                "demo.count",
                {"value": 2},
            ),
            AUTH,
        )
        self.assertEqual(second.code, "OK")
        fallback = runtime._requests.get("req-fallback-1")
        self.assertIsInstance(fallback, _SealedRequest)
        self.assertEqual(
            runtime.retention_stats()["evicted_requests_total"], 0
        )
        duplicate = runtime.invoke(
            ToolRequest(
                "req-fallback-1",
                "demo.count",
                {"value": 1},
            ),
            AUTH,
        )
        self.assertEqual(
            (duplicate.status, duplicate.code, duplicate.result),
            ("terminal_summary", "OK", None),
        )

        db_exact = self.tmp / "fallback-exact.sqlite3"
        store_exact = SqliteStore(db_exact)
        runtime_exact = self._runtime(
            handler,
            store=store_exact,
            max_full_receipts=0,
            seal_compacted_requests=False,
            evict_durable_requests=True,
        )
        exact = runtime_exact.invoke(
            ToolRequest(
                "req-fallback-exact",
                "demo.count",
                {"value": 3},
            ),
            AUTH,
        )
        self.assertEqual(exact.code, "OK")
        self.assertNotIn(
            "req-fallback-exact", runtime_exact._requests
        )
        self.assertEqual(
            (
                runtime_exact.retention_stats()["evicted_requests_total"],
                runtime_exact.retention_stats()["sealed_requests"],
            ),
            (1, 0),
        )
        self.assertEqual(calls, [1, 2, 3])

    def test_durable_unknown_and_write_failure_keep_compact_evidence(
        self,
    ) -> None:
        db = self.tmp / "unknown-proof.sqlite3"
        calls: list[int] = []

        def unknown_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            calls.append(arguments["value"])
            raise ToolExecutionError("OUTCOME_UNKNOWN")

        store = SqliteStore(db)
        runtime = self._runtime(
            unknown_handler,
            store=store,
            max_full_receipts=0,
            seal_compacted_requests=True,
            evict_durable_requests=True,
        )
        manager = self._manager(
            runtime,
            max_terminal_history=0,
            seal_terminal_tasks=True,
        )
        request_id = "req-unknown-compact"
        manager.submit_task(
            ToolRequest(
                request_id, "demo.count", {"value": 5}
            ),
            AUTH,
        )
        done = manager.wait_task(
            request_id, "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(
            (done.status, done.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self._wait_cleaned(manager, request_id)
        self._wait_until(
            lambda: isinstance(
                runtime._requests.get(request_id), _SealedRequest
            )
            and isinstance(
                manager._tasks[request_id], _SealedTask
            )
        )
        stats = runtime.retention_stats()
        self.assertEqual(
            (
                stats["cached_requests"],
                stats["sealed_requests"],
                stats["evicted_requests_total"],
            ),
            (1, 1, 0),
        )
        sealed = runtime._requests[request_id]
        assert isinstance(sealed, _SealedRequest)
        assert sealed.receipt is not None
        self.assertEqual(
            (sealed.receipt.status, sealed.receipt.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self.assertEqual(
            store.lookup(
                request_id, "demo.count"
            ).kind,
            "unknown",
        )
        duplicate = runtime.invoke(
            ToolRequest(
                request_id, "demo.count", {"value": 5}
            ),
            AUTH,
        )
        self.assertEqual(
            (duplicate.status, duplicate.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        query = runtime.query_receipt(
            request_id, "demo.count", AUTH
        )
        self.assertEqual(
            (query.state, query.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        fresh_calls: list[int] = []
        fresh_runtime = self._runtime(
            lambda arguments, context: fresh_calls.append(
                arguments["value"]
            )
            or {"value": arguments["value"]},
            store=SqliteStore(db),
        )
        fresh = fresh_runtime.invoke(
            ToolRequest(
                request_id, "demo.count", {"value": 5}
            ),
            AUTH,
        )
        self.assertEqual(
            (fresh.status, fresh.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self.assertEqual(calls, [5])
        self.assertEqual(fresh_calls, [])

        db2 = self.tmp / "write-failure-proof.sqlite3"
        calls2: list[int] = []

        def ok_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            calls2.append(arguments["value"])
            return {"value": arguments["value"]}

        failing_store = _FailFinishStore(db2)
        runtime2 = self._runtime(
            ok_handler,
            store=failing_store,
            max_full_receipts=0,
            seal_compacted_requests=True,
            evict_durable_requests=True,
        )
        manager2 = self._manager(
            runtime2,
            max_terminal_history=0,
            seal_terminal_tasks=True,
        )
        request2 = "req-write-failure-compact"
        manager2.submit_task(
            ToolRequest(
                request2, "demo.count", {"value": 6}
            ),
            AUTH,
        )
        done2 = manager2.wait_task(
            request2, "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(
            (done2.status, done2.code),
            ("unknown", "TERMINAL_WRITE_FAILED"),
        )
        self._wait_cleaned(manager2, request2)
        self._wait_until(
            lambda: isinstance(
                runtime2._requests.get(request2), _SealedRequest
            )
            and isinstance(
                manager2._tasks[request2], _SealedTask
            )
        )
        stats2 = runtime2.retention_stats()
        self.assertEqual(
            (
                stats2["cached_requests"],
                stats2["sealed_requests"],
                stats2["evicted_requests_total"],
            ),
            (1, 1, 0),
        )
        sealed2 = runtime2._requests[request2]
        assert isinstance(sealed2, _SealedRequest)
        assert sealed2.receipt is not None
        self.assertEqual(
            (sealed2.receipt.status, sealed2.receipt.code),
            ("unknown", "TERMINAL_WRITE_FAILED"),
        )
        self.assertEqual(
            SqliteStore(db2).lookup(
                request2, "demo.count"
            ).kind,
            "unknown",
        )
        duplicate2 = runtime2.invoke(
            ToolRequest(
                request2, "demo.count", {"value": 6}
            ),
            AUTH,
        )
        self.assertEqual(
            (duplicate2.status, duplicate2.code),
            ("unknown", "TERMINAL_WRITE_FAILED"),
        )
        fresh2_calls: list[int] = []
        fresh2 = self._runtime(
            lambda arguments, context: fresh2_calls.append(
                arguments["value"]
            )
            or {"value": arguments["value"]},
            store=SqliteStore(db2),
        )
        fresh2_receipt = fresh2.invoke(
            ToolRequest(
                request2, "demo.count", {"value": 6}
            ),
            AUTH,
        )
        self.assertEqual(
            (fresh2_receipt.status, fresh2_receipt.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self.assertEqual(calls2, [6])
        self.assertEqual(fresh2_calls, [])

    def test_retention_profile_switches_four_groups_and_capacity(
        self,
    ) -> None:
        parser = stability_acceptance._build_parser()
        expected = {
            "governed": (True, True),
            "legacy": (False, False),
            "collector-only": (False, True),
            "runtime-only": (True, False),
        }
        for profile, switches in expected.items():
            self.assertEqual(
                stability_acceptance._retention_profile_switches(
                    profile
                ),
                switches,
            )
            args = parser.parse_args(
                [
                    "--output",
                    "x.json",
                    "--retention-profile",
                    profile,
                ]
            )
            self.assertEqual(args.retention_profile, profile)
            runtime_governance, compact_collector = switches
            limits = stability_acceptance._retention_limits(
                runtime_governance, compact_collector
            )
            self.assertEqual(
                limits["runtime_governance_enabled"],
                runtime_governance,
            )
            self.assertEqual(
                limits["collector_compact_enabled"],
                compact_collector,
            )
            self.assertEqual(
                limits["collector_profile"],
                "compact" if compact_collector else "legacy",
            )
            self.assertEqual(
                limits["runtime_max_full_receipts"],
                64 if runtime_governance else None,
            )
            self.assertEqual(
                limits["max_retired_grants"],
                2048 if runtime_governance else None,
            )
            self.assertEqual(
                limits["max_tracked_tasks"]["main"],
                (
                    stability_acceptance.GOVERNED_MAX_TRACKED_TASKS[
                        "main"
                    ]
                    if runtime_governance
                    else None
                ),
            )
            self.assertEqual(
                limits["max_tracked_tasks"]["auth"],
                (
                    stability_acceptance.GOVERNED_MAX_TRACKED_TASKS[
                        "auth"
                    ]
                    if runtime_governance
                    else None
                ),
            )
            self.assertEqual(
                limits["max_tracked_tasks"]["sqlite"],
                (
                    stability_acceptance.GOVERNED_MAX_TRACKED_TASKS[
                        "sqlite"
                    ]
                    if runtime_governance
                    else None
                ),
            )
            self.assertEqual(
                limits["history_store_enabled"],
                runtime_governance,
            )
            if runtime_governance:
                self.assertIsNotNone(limits["history_store"])
                self.assertEqual(
                    limits["history_store"]["page_size"],
                    stability_acceptance.COLD_HISTORY_PAGE_SIZE,
                )
                self.assertEqual(
                    limits["history_store"]["max_pages"],
                    stability_acceptance.COLD_HISTORY_MAX_PAGES,
                )
                self.assertEqual(
                    limits["history_store"]["max_bytes"],
                    stability_acceptance.COLD_HISTORY_MAX_BYTES,
                )
                self.assertEqual(
                    limits["history_keep_terminal"],
                    {
                        "main": 64,
                        "auth": 32,
                        "sqlite": 32,
                    },
                )
                self.assertIsNotNone(
                    limits["sqlite_store_capacity"]
                )
                self.assertEqual(
                    limits["sqlite_store_capacity"][
                        "max_pages"
                    ],
                    stability_acceptance.SQLITE_STORE_MAX_PAGES,
                )
                self.assertEqual(
                    limits["sqlite_store_capacity"][
                        "max_bytes"
                    ],
                    stability_acceptance.SQLITE_STORE_MAX_BYTES,
                )
            else:
                self.assertIsNone(limits["history_store"])
                self.assertIsNone(
                    limits["sqlite_store_capacity"]
                )
                self.assertEqual(
                    limits["history_keep_terminal"],
                    {
                        "main": None,
                        "auth": None,
                        "sqlite": None,
                    },
                )
        default_args = parser.parse_args(["--output", "x.json"])
        self.assertEqual(
            default_args.retention_profile, "governed"
        )
        with self.assertRaises(ValueError):
            stability_acceptance._retention_profile_switches(
                "unknown"
            )
        governed_limits = stability_acceptance._retention_limits(
            True, True
        )
        # Stage 10 keeps the hot layer bounded well below the 1800 s
        # cumulative design workload and relies on explicit cold-tier
        # offload instead of raising the hot threshold.
        self.assertEqual(
            governed_limits["max_tracked_tasks"],
            {
                "main": stability_acceptance.GOVERNED_MAX_TRACKED_TASKS[
                    "main"
                ],
                "auth": stability_acceptance.GOVERNED_MAX_TRACKED_TASKS[
                    "auth"
                ],
                "sqlite": stability_acceptance.GOVERNED_MAX_TRACKED_TASKS[
                    "sqlite"
                ],
            },
        )
        self.assertLess(
            governed_limits["max_tracked_tasks"]["main"],
            13143,
        )
        self.assertLess(
            governed_limits["max_tracked_tasks"]["auth"],
            1795,
        )
        self.assertLess(
            governed_limits["max_tracked_tasks"]["sqlite"],
            1795,
        )
        cold_budget_bytes = (
            governed_limits["history_store"]["max_pages"]
            * governed_limits["history_store"]["page_size"]
        )
        self.assertGreater(cold_budget_bytes, 16 * 1024 * 1024)
        self.assertGreater(
            governed_limits["history_store"]["max_bytes"],
            16 * 1024 * 1024,
        )
        sqlite_budget_bytes = (
            governed_limits["sqlite_store_capacity"]["max_pages"]
            * governed_limits["sqlite_store_capacity"]["page_size"]
        )
        self.assertGreater(sqlite_budget_bytes, 4 * 1024 * 1024)
        self.assertGreater(
            governed_limits["max_retired_grants"], 1795
        )
        self.assertGreaterEqual(
            governed_limits["runtime_max_full_receipts"], 3
        )
        self.assertGreaterEqual(
            governed_limits["route_cache_limit"], 1
        )


if __name__ == "__main__":
    unittest.main()
