from __future__ import annotations

import hashlib
import gc
import json
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import weakref
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from durable_test_support import (  # noqa: E402
    AUTH,
    async_call,
    join_call,
    make_spec,
    start_plugin,
)
from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    ParamSpec,
    SqliteStore,
    ToolInterfaceAdapter,
    ToolRequest,
    ToolRuntime,
)
from tools_runtime.schema import canonical_arguments  # noqa: E402


class AsyncResourceTests(unittest.TestCase):
    def _runtime(
        self, handler: Any, *, cleanup_grace_s: float = 0.5
    ) -> ToolRuntime:
        runtime = ToolRuntime(cleanup_grace_s=cleanup_grace_s)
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
        *,
        max_concurrency: int = 1,
        max_queue_size: int = 2,
        max_terminal_history: int | None = None,
        max_tracked_tasks: int | None = None,
    ) -> AsyncTaskManager:
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=max_concurrency,
            max_queue_size=max_queue_size,
            shutdown_timeout_s=0.2,
            max_terminal_history=max_terminal_history,
            max_tracked_tasks=max_tracked_tasks,
        )
        self.addCleanup(lambda: manager.shutdown(timeout_s=0.2))
        return manager

    @staticmethod
    def _wait_cleaned(manager: AsyncTaskManager, request_id: str) -> None:
        with manager._cond:
            settled = manager._cond.wait_for(
                lambda: (
                    request_id in manager._tasks
                    and manager._tasks[request_id].state == "terminal"
                    and manager._tasks[request_id].cleaned
                ),
                timeout=3.0,
            )
        if not settled:
            raise AssertionError(f"task {request_id} was not cleaned")

    def test_constructor_validation_and_default_stats(self) -> None:
        runtime = self._runtime(
            lambda arguments, context: {"value": arguments["value"]}
        )
        for kwargs in (
            {"max_terminal_history": -1},
            {"max_terminal_history": True},
            {"max_terminal_history": "1"},
            {"max_tracked_tasks": 0},
            {"max_tracked_tasks": True},
            {"max_tracked_tasks": -1},
        ):
            with self.assertRaises(ValueError):
                AsyncTaskManager(runtime, **kwargs)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            AsyncTaskManager(runtime, clock=42)  # type: ignore[arg-type]
        manager = self._manager(runtime)
        stats = manager.stats()
        self.assertEqual(
            (
                stats.tracked_tasks,
                stats.queued_tasks,
                stats.running_tasks,
                stats.cleaning_tasks,
                stats.terminal_tasks,
                stats.reclaimed_tasks,
                stats.full_terminal_tasks,
                stats.max_terminal_history,
                stats.max_tracked_tasks,
            ),
            (0, 0, 0, 0, 0, 0, 0, None, None),
        )
        self.assertEqual(
            (stats.max_concurrency, stats.max_queue_size), (1, 2)
        )
        self.assertEqual(stats.waiting_tasks, 0)
        self.assertEqual(stats.to_dict()["waiting_tasks"], 0)

    def test_auto_terminal_history_compaction_no_replay_and_runtime_cache(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"], "payload": "x" * 32}

        runtime = self._runtime(handler)
        manager = self._manager(runtime, max_terminal_history=1)
        for value in (1, 2, 3):
            request_id = f"req-{value}"
            self.assertTrue(
                manager.submit_task(
                    ToolRequest(
                        request_id, "demo.count", {"value": value}
                    ),
                    AUTH,
                ).accepted
            )
            done = manager.wait_task(
                request_id, "demo.count", AUTH, timeout_s=3.0
            )
            self.assertEqual(done.code, "OK")
            self._wait_cleaned(manager, request_id)
        stats = manager.stats()
        self.assertEqual(
            (
                stats.tracked_tasks,
                stats.terminal_tasks,
                stats.reclaimed_tasks,
                stats.full_terminal_tasks,
                stats.cleaning_tasks,
                stats.runtime_cached_requests,
            ),
            (3, 3, 2, 1, 0, 3),
        )
        self.assertEqual(calls, [1, 2, 3])

        old = manager.query_task("req-1", "demo.count", AUTH)
        self.assertEqual(
            (
                old.state,
                old.status,
                old.code,
                old.result_available,
                old.reclaimed,
            ),
            ("terminal", "terminal_summary", "OK", False, True),
        )
        assert old.receipt is not None
        self.assertIsNone(old.receipt.result)
        self.assertEqual(old.receipt.status, "terminal_summary")
        self.assertEqual(old.receipt.code, "OK")
        newest = manager.query_task("req-3", "demo.count", AUTH)
        self.assertFalse(newest.reclaimed)
        self.assertTrue(newest.result_available)
        assert newest.receipt is not None
        self.assertEqual(newest.receipt.result["value"], 3)

        duplicate = manager.submit_task(
            ToolRequest("req-1", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(duplicate.accepted)
        self.assertTrue(duplicate.duplicate)
        self.assertEqual(duplicate.code, "OK")
        self.assertEqual(duplicate.status, "terminal_summary")
        self.assertFalse(duplicate.result_available)
        self.assertTrue(duplicate.reclaimed)
        assert duplicate.receipt is not None
        self.assertEqual(duplicate.receipt.status, "terminal_summary")
        self.assertIsNone(duplicate.receipt.result)
        conflict = manager.submit_task(
            ToolRequest("req-1", "demo.count", {"value": 9}), AUTH
        )
        self.assertFalse(conflict.accepted)
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, [1, 2, 3])

        # The runtime memory cache retains fingerprint + summary, and direct
        # duplicate invocation returns a compact receipt without replaying.
        runtime_dup = runtime.invoke(
            ToolRequest("req-1", "demo.count", {"value": 1}), AUTH
        )
        self.assertEqual(
            (runtime_dup.status, runtime_dup.code),
            ("terminal_summary", "OK"),
        )
        self.assertIsNone(runtime_dup.result)
        self.assertIn("reclamation", runtime_dup.message)
        adapter = ToolInterfaceAdapter(runtime)
        json_response = json.loads(
            adapter.handle(
                json.dumps(
                    {
                        "version": 1,
                        "operation": "invoke",
                        "message_id": "msg-compact",
                        "request_id": "req-1",
                        "tool_id": "demo.count",
                        "arguments": {"value": 1},
                    }
                ),
                AUTH,
            )
        )
        self.assertTrue(json_response["ok"])
        self.assertEqual(
            (
                json_response["result"]["status"],
                json_response["result"]["code"],
                json_response["result"]["result"],
            ),
            ("terminal_summary", "OK", None),
        )
        self.assertEqual(calls, [1, 2, 3])
        queried = runtime.query_receipt("req-1", "demo.count", AUTH)
        self.assertEqual(
            (
                queried.state,
                queried.status,
                queried.code,
                queried.result_available,
            ),
            ("terminal", "ok", "OK", False),
        )

    def test_zero_history_waiter_gets_full_receipt_before_compaction(
        self,
    ) -> None:
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            started.set()
            release.wait(3.0)
            return {"value": arguments["value"], "payload": "w" * 32}

        runtime = self._runtime(handler)
        manager = self._manager(runtime, max_terminal_history=0)
        self.assertTrue(
            manager.submit_task(
                ToolRequest("req-waiter-auto", "demo.count", {"value": 1}),
                AUTH,
            ).accepted
        )
        self.assertTrue(started.wait(2.0))
        waiter_thread, waiter_box = async_call(
            lambda: manager.wait_task(
                "req-waiter-auto",
                "demo.count",
                AUTH,
                timeout_s=3.0,
            )
        )
        with manager._cond:
            self.assertTrue(
                manager._cond.wait_for(
                    lambda: manager._tasks["req-waiter-auto"].waiters > 0,
                    timeout=2.0,
                )
            )
        waiting_stats = manager.stats()
        self.assertEqual(
            (
                waiting_stats.tracked_tasks,
                waiting_stats.running_tasks,
                waiting_stats.waiting_tasks,
                waiting_stats.terminal_tasks,
            ),
            (1, 1, 1, 0),
        )
        release.set()
        waited = join_call(self, waiter_thread, waiter_box)
        self.assertEqual(waited.code, "OK")
        assert waited.receipt is not None
        self.assertEqual(waited.receipt.result["value"], 1)
        self._wait_cleaned(manager, "req-waiter-auto")
        after = manager.query_task(
            "req-waiter-auto", "demo.count", AUTH
        )
        self.assertTrue(after.reclaimed)
        self.assertFalse(after.result_available)
        assert after.receipt is not None
        self.assertIsNone(after.receipt.result)
        duplicate = manager.submit_task(
            ToolRequest("req-waiter-auto", "demo.count", {"value": 1}),
            AUTH,
        )
        self.assertTrue(duplicate.duplicate)
        self.assertEqual(duplicate.code, "OK")
        self.assertIsNone(duplicate.receipt.result)  # type: ignore[union-attr]
        final_stats = manager.stats()
        self.assertEqual(
            (
                final_stats.terminal_tasks,
                final_stats.cleaning_tasks,
                final_stats.waiting_tasks,
                final_stats.reclaimed_tasks,
                final_stats.full_terminal_tasks,
                final_stats.runtime_cached_requests,
            ),
            (1, 0, 0, 1, 0, 1),
        )
        self.assertEqual(calls, [1])

    def test_active_reclaim_keeps_newest_and_skips_active_cleaning_waiters(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        runtime = self._runtime(handler)
        manager = self._manager(runtime)
        for value in (1, 2, 3):
            request_id = f"req-{value}"
            manager.submit_task(
                ToolRequest(request_id, "demo.count", {"value": value}),
                AUTH,
            )
            self.assertEqual(
                manager.wait_task(
                    request_id, "demo.count", AUTH, timeout_s=3.0
                ).code,
                "OK",
            )
            self._wait_cleaned(manager, request_id)
        receipt = manager.reclaim(keep_terminal=2)
        self.assertEqual(
            (
                receipt.status,
                receipt.code,
                receipt.compacted_tasks,
                receipt.compacted_runtime_requests,
                receipt.skipped_active_tasks,
                receipt.skipped_cleaning_tasks,
                receipt.skipped_waiter_tasks,
            ),
            ("ok", "RECLAIMED", 1, 1, 0, 0, 0),
        )
        self.assertTrue(
            manager.query_task("req-1", "demo.count", AUTH).reclaimed
        )
        self.assertFalse(
            manager.query_task("req-2", "demo.count", AUTH).reclaimed
        )
        self.assertFalse(
            manager.query_task("req-3", "demo.count", AUTH).reclaimed
        )
        receipt = manager.reclaim(keep_terminal=0)
        self.assertEqual(
            (receipt.compacted_tasks, receipt.compacted_runtime_requests),
            (2, 2),
        )
        for bad_keep in (-1, True, "0"):
            with self.assertRaises(ValueError):
                manager.reclaim(keep_terminal=bad_keep)  # type: ignore[arg-type]

        # Active and actively awaited tasks are never reclaimed.
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def blocking(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            if arguments["value"] == 10:
                started.set()
                release.wait(3.0)
            return {"value": arguments["value"], "payload": "y" * 32}

        blocking_runtime = self._runtime(blocking)
        active_manager = self._manager(blocking_runtime)
        self.assertTrue(
            active_manager.submit_task(
                ToolRequest("req-active", "demo.count", {"value": 10}),
                AUTH,
            ).accepted
        )
        self.assertTrue(started.wait(2.0))
        waiter_thread, waiter_box = async_call(
            lambda: active_manager.wait_task(
                "req-active", "demo.count", AUTH, timeout_s=3.0
            )
        )
        with active_manager._cond:
            self.assertTrue(
                active_manager._cond.wait_for(
                    lambda: active_manager._tasks["req-active"].waiters
                    > 0,
                    timeout=2.0,
                )
            )
        skipped = active_manager.reclaim(keep_terminal=0)
        self.assertEqual(skipped.compacted_tasks, 0)
        self.assertGreaterEqual(skipped.skipped_active_tasks, 1)
        release.set()
        waited = join_call(self, waiter_thread, waiter_box)
        self.assertEqual(waited.code, "OK")
        assert waited.receipt is not None
        self.assertEqual(waited.receipt.result["value"], 10)
        self._wait_cleaned(active_manager, "req-active")
        self.assertEqual(
            active_manager.reclaim(keep_terminal=0).compacted_tasks, 1
        )

        # A terminal task with a waiter still registered is skipped.
        active_manager.submit_task(
            ToolRequest("req-waiter", "demo.count", {"value": 11}), AUTH
        )
        active_manager.wait_task(
            "req-waiter", "demo.count", AUTH, timeout_s=3.0
        )
        self._wait_cleaned(active_manager, "req-waiter")
        with active_manager._cond:
            active_manager._tasks["req-waiter"].waiters = 1
        guarded = active_manager.reclaim(keep_terminal=0)
        self.assertEqual(
            (guarded.compacted_tasks, guarded.skipped_waiter_tasks),
            (0, 1),
        )
        self.assertFalse(
            active_manager.query_task(
                "req-waiter", "demo.count", AUTH
            ).reclaimed
        )
        with active_manager._cond:
            active_manager._tasks["req-waiter"].waiters = 0
        self.assertEqual(
            active_manager.reclaim(keep_terminal=0).compacted_tasks, 1
        )

        # A terminal task whose handler still runs / whose cleanup callback is
        # blocked remains untouched until cleaning completes.
        cleanup_started = threading.Event()
        cleanup_release = threading.Event()
        self.addCleanup(cleanup_release.set)

        def uncooperative(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            cleanup_started.set()
            cleanup_release.wait(3.0)
            return {"value": arguments["value"]}

        cleaning_runtime = self._runtime(
            uncooperative, cleanup_grace_s=0.05
        )
        cleaning_manager = self._manager(
            cleaning_runtime, max_concurrency=1, max_queue_size=1
        )
        cleaning_manager.submit_task(
            ToolRequest("req-clean", "demo.count", {"value": 20}), AUTH
        )
        self.assertTrue(cleanup_started.wait(2.0))
        cancelled = cleaning_manager.cancel_task(
            "req-clean", "demo.count", AUTH
        )
        self.assertEqual(cancelled.state, "running")
        terminal = cleaning_manager.wait_task(
            "req-clean", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(terminal.code, "CANCELLED")
        cleaning_stats = cleaning_manager.stats()
        self.assertGreaterEqual(cleaning_stats.cleaning_tasks, 1)
        skipped_clean = cleaning_manager.reclaim(keep_terminal=0)
        self.assertEqual(skipped_clean.compacted_tasks, 0)
        self.assertGreaterEqual(skipped_clean.skipped_cleaning_tasks, 1)
        self.assertFalse(
            cleaning_manager.query_task(
                "req-clean", "demo.count", AUTH
            ).reclaimed
        )
        cleanup_release.set()
        self._wait_cleaned(cleaning_manager, "req-clean")
        after = cleaning_manager.reclaim(keep_terminal=0)
        self.assertEqual(
            (after.compacted_tasks, after.skipped_cleaning_tasks), (1, 0)
        )
        cancelled_dup = cleaning_manager.submit_task(
            ToolRequest("req-clean", "demo.count", {"value": 20}),
            AUTH,
        )
        self.assertTrue(cancelled_dup.duplicate)
        self.assertEqual(cancelled_dup.code, "CANCELLED")
        self.assertEqual(cancelled_dup.status, "terminal_summary")
        self.assertTrue(cancelled_dup.reclaimed)
        self.assertFalse(cancelled_dup.result_available)
        self.assertEqual(calls, [1, 2, 3, 10, 11, 20])

    def test_capacity_rejects_new_ids_without_evicting_idempotency_tombstones(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        runtime = self._runtime(handler)
        manager = self._manager(runtime, max_tracked_tasks=2)
        for value in (1, 2):
            request_id = f"req-{value}"
            self.assertTrue(
                manager.submit_task(
                    ToolRequest(
                        request_id, "demo.count", {"value": value}
                    ),
                    AUTH,
                ).accepted
            )
            self.assertEqual(
                manager.wait_task(
                    request_id, "demo.count", AUTH, timeout_s=3.0
                ).code,
                "OK",
            )
            self._wait_cleaned(manager, request_id)
        rejected = manager.submit_task(
            ToolRequest("req-3", "demo.count", {"value": 3}), AUTH
        )
        self.assertEqual(
            (rejected.state, rejected.status, rejected.code, rejected.accepted),
            ("rejected", "rejected", "CAPACITY_EXCEEDED", False),
        )
        self.assertEqual(calls, [1, 2])
        duplicate = manager.submit_task(
            ToolRequest("req-1", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(duplicate.accepted)
        self.assertTrue(duplicate.duplicate)
        self.assertEqual(duplicate.code, "OK")
        conflict = manager.submit_task(
            ToolRequest("req-1", "demo.count", {"value": 99}), AUTH
        )
        self.assertFalse(conflict.accepted)
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")

        reclaimed = manager.reclaim(keep_terminal=0)
        self.assertEqual(reclaimed.compacted_tasks, 2)
        self.assertEqual(manager.stats().tracked_tasks, 2)
        self.assertEqual(manager.stats().reclaimed_tasks, 2)
        still_rejected = manager.submit_task(
            ToolRequest("req-3", "demo.count", {"value": 3}), AUTH
        )
        self.assertEqual(still_rejected.code, "CAPACITY_EXCEEDED")
        duplicate_after = manager.submit_task(
            ToolRequest("req-1", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(duplicate_after.duplicate)
        self.assertTrue(duplicate_after.reclaimed)
        self.assertFalse(duplicate_after.result_available)
        self.assertEqual(calls, [1, 2])

    def test_sqlite_reclaim_preserves_store_history_and_unknown_no_replay(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db = Path(temp_dir) / "resources.sqlite3"
            calls: list[int] = []

            def handler(arguments: dict[str, Any], context: Any) -> Any:
                calls.append(arguments["value"])
                return {"value": arguments["value"], "payload": "z" * 32}

            store = SqliteStore(db)
            runtime = ToolRuntime(store=store)
            start_plugin(
                runtime,
                make_spec(
                    handler=handler,
                    parameters={"value": ParamSpec("integer")},
                ),
            )
            manager = self._manager(runtime)
            grant = manager.issue_task_authorization(AUTH, name="sql-grant")
            self.assertTrue(
                manager.submit_task(
                    ToolRequest("req-sql", "demo.count", {"value": 1}),
                    grant,
                ).accepted
            )
            done = manager.wait_task(
                "req-sql", "demo.count", grant, timeout_s=3.0
            )
            self.assertEqual(done.code, "OK")
            self._wait_cleaned(manager, "req-sql")
            reclaimed = manager.reclaim(keep_terminal=0)
            self.assertEqual(reclaimed.compacted_tasks, 1)
            self.assertEqual(reclaimed.compacted_runtime_requests, 1)
            self.assertEqual(
                (
                    store.lookup("req-sql", "demo.count").kind,
                    store.lookup("req-sql", "demo.count").outcome_code,
                    store.lookup("req-sql", "demo.count").ownership,
                ),
                ("protected", None, "managed"),
            )
            conn = sqlite3.connect(db)
            try:
                self.assertEqual(
                    conn.execute(
                        "SELECT phase, outcome_code, ownership "
                        "FROM tool_requests WHERE request_id = ?",
                        ("req-sql",),
                    ).fetchone(),
                    ("terminal", "OK", "managed"),
                )
            finally:
                conn.close()
            summary = manager.query_task("req-sql", "demo.count", grant)
            self.assertTrue(summary.reclaimed)
            self.assertEqual(summary.status, "terminal_summary")
            assert summary.receipt is not None
            self.assertEqual(summary.receipt.status, "terminal_summary")
            self.assertFalse(summary.result_available)
            assert summary.receipt is not None
            self.assertIsNone(summary.receipt.result)
            duplicate = manager.submit_task(
                ToolRequest("req-sql", "demo.count", {"value": 1}), grant
            )
            self.assertTrue(duplicate.duplicate)
            self.assertEqual(duplicate.code, "OK")
            self.assertEqual(calls, [1])
            manager.revoke_task_authorization(grant)
            self.assertEqual(
                manager.query_task("req-sql", "demo.count", grant).code,
                "PERMISSION_DENIED",
            )
            protected_after_revoke = store.lookup(
                "req-sql", "demo.count"
            )
            self.assertEqual(
                (
                    protected_after_revoke.kind,
                    protected_after_revoke.outcome_code,
                    protected_after_revoke.ownership,
                ),
                ("protected", None, "managed"),
            )
            manager.shutdown()

            # A governed task never adopts an existing runtime/SQLite row:
            # a new manager/grant receives conflict without old summary or
            # result body, while the SQLite history stays terminal OK.
            governed_again_calls: list[int] = []
            governed_again_runtime = ToolRuntime(store=SqliteStore(db))
            start_plugin(
                governed_again_runtime,
                make_spec(
                    handler=lambda args, ctx: governed_again_calls.append(
                        args["value"]
                    )
                    or {"value": args["value"]},
                    parameters={"value": ParamSpec("integer")},
                ),
            )
            governed_again_manager = self._manager(
                governed_again_runtime,
                max_concurrency=1,
                max_queue_size=1,
            )
            governed_again_grant = (
                governed_again_manager.issue_task_authorization(
                    AUTH, name="sql-grant"
                )
            )
            governed_again_manager.submit_task(
                ToolRequest("req-sql", "demo.count", {"value": 1}),
                governed_again_grant,
            )
            governed_conflict = governed_again_manager.wait_task(
                "req-sql",
                "demo.count",
                governed_again_grant,
                timeout_s=3.0,
            )
            self.assertEqual(
                (governed_conflict.status, governed_conflict.code),
                ("conflict", "REQUEST_CONFLICT"),
            )
            assert governed_conflict.receipt is not None
            self.assertIsNone(governed_conflict.receipt.result)
            self.assertEqual(governed_again_calls, [])
            governed_lookup = SqliteStore(db).lookup(
                "req-sql", "demo.count"
            )
            self.assertEqual(
                (
                    governed_lookup.kind,
                    governed_lookup.outcome_code,
                    governed_lookup.ownership,
                ),
                ("protected", None, "managed"),
            )
            governed_again_manager.shutdown()

            # Pre-existing claimed/unknown SQLite row: no replay, no fabricated
            # terminal evidence, and reclaim never removes the row.
            digest = hashlib.sha256(b'{"value":5}').hexdigest()
            unknown_store = SqliteStore(db)
            claim = unknown_store.claim(
                "req-unknown", "demo.count", digest
            )
            self.assertEqual(claim.kind, "claimed")
            unknown_calls: list[int] = []
            unknown_runtime = ToolRuntime(store=SqliteStore(db))
            start_plugin(
                unknown_runtime,
                make_spec(
                    handler=lambda args, ctx: unknown_calls.append(
                        args["value"]
                    )
                    or {"value": args["value"]},
                    parameters={"value": ParamSpec("integer")},
                ),
            )
            unknown_manager = self._manager(
                unknown_runtime, max_concurrency=1, max_queue_size=1
            )
            unknown_grant = unknown_manager.issue_task_authorization(AUTH)
            unknown_manager.submit_task(
                ToolRequest("req-unknown", "demo.count", {"value": 5}),
                unknown_grant,
            )
            unknown_done = unknown_manager.wait_task(
                "req-unknown", "demo.count", unknown_grant, timeout_s=3.0
            )
            self.assertEqual(
                (unknown_done.status, unknown_done.code),
                ("conflict", "REQUEST_CONFLICT"),
            )
            self._wait_cleaned(unknown_manager, "req-unknown")
            reclaimed_unknown = unknown_manager.reclaim(keep_terminal=0)
            self.assertEqual(reclaimed_unknown.compacted_tasks, 1)
            self.assertEqual(
                (
                    unknown_store.lookup(
                        "req-unknown", "demo.count"
                    ).kind,
                    unknown_store.lookup(
                        "req-unknown", "demo.count"
                    ).outcome_code,
                ),
                ("unknown", None),
            )
            duplicate_unknown = unknown_manager.submit_task(
                ToolRequest("req-unknown", "demo.count", {"value": 5}),
                unknown_grant,
            )
            self.assertTrue(duplicate_unknown.duplicate)
            self.assertEqual(duplicate_unknown.code, "REQUEST_CONFLICT")
            self.assertEqual(unknown_calls, [])
            unknown_manager.shutdown()

            # Legacy raw-Authorization calls retain the old runtime/SQLite
            # Unknown semantics and still never replay the handler.
            fresh_calls: list[int] = []
            fresh_runtime = ToolRuntime(store=SqliteStore(db))
            start_plugin(
                fresh_runtime,
                make_spec(
                    handler=lambda args, ctx: fresh_calls.append(
                        args["value"]
                    )
                    or {"value": args["value"]},
                    parameters={"value": ParamSpec("integer")},
                ),
            )
            fresh_manager = self._manager(
                fresh_runtime, max_concurrency=1, max_queue_size=1
            )
            fresh_manager.submit_task(
                ToolRequest("req-unknown", "demo.count", {"value": 5}),
                AUTH,
            )
            fresh_done = fresh_manager.wait_task(
                "req-unknown", "demo.count", AUTH, timeout_s=3.0
            )
            self.assertEqual(fresh_done.code, "OUTCOME_UNKNOWN")
            self.assertEqual(fresh_calls, [])
            self.assertEqual(
                SqliteStore(db).lookup(
                    "req-unknown", "demo.count"
                ).kind,
                "unknown",
            )

    def test_failed_and_timeout_reclaim_no_replay(self) -> None:
        calls: list[int] = []
        release = threading.Event()
        started = threading.Event()
        self.addCleanup(release.set)

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = arguments["value"]
            calls.append(value)
            if value == 1:
                raise RuntimeError("synthetic failure")
            started.set()
            release.wait(3.0)
            return {"value": value}

        runtime = self._runtime(handler, cleanup_grace_s=0.05)
        manager = self._manager(runtime)
        manager.submit_task(
            ToolRequest("req-fail", "demo.count", {"value": 1}), AUTH
        )
        failed = manager.wait_task(
            "req-fail", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(failed.code, "TOOL_FAILED")
        self._wait_cleaned(manager, "req-fail")
        manager.submit_task(
            ToolRequest("req-timeout", "demo.count", {"value": 2}),
            AUTH,
            timeout_s=0.05,
        )
        self.assertTrue(started.wait(2.0))
        timed_out = manager.wait_task(
            "req-timeout", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(timed_out.code, "TIMEOUT")
        skipped = manager.reclaim(keep_terminal=0)
        self.assertEqual(skipped.compacted_tasks, 1)
        self.assertGreaterEqual(skipped.skipped_cleaning_tasks, 1)
        release.set()
        self._wait_cleaned(manager, "req-timeout")
        after = manager.reclaim(keep_terminal=0)
        self.assertEqual(
            (after.compacted_tasks, after.skipped_cleaning_tasks), (1, 0)
        )
        for request_id, value, code in (
            ("req-fail", 1, "TOOL_FAILED"),
            ("req-timeout", 2, "TIMEOUT"),
        ):
            duplicate = manager.submit_task(
                ToolRequest(
                    request_id, "demo.count", {"value": value}
                ),
                AUTH,
            )
            self.assertTrue(duplicate.accepted)
            self.assertTrue(duplicate.duplicate)
            self.assertEqual(duplicate.code, code)
            self.assertEqual(duplicate.status, "terminal_summary")
            self.assertTrue(duplicate.reclaimed)
            self.assertFalse(duplicate.result_available)
            assert duplicate.receipt is not None
            self.assertIsNone(duplicate.receipt.result)
        conflict = manager.submit_task(
            ToolRequest("req-fail", "demo.count", {"value": 99}), AUTH
        )
        self.assertFalse(conflict.accepted)
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, [1, 2])

    def test_fingerprints_and_reclaimed_records_drop_sensitive_arguments(
        self,
    ) -> None:
        marker = "SENSITIVE-" + str(id(self)) + "-" + "Z" * 8
        payload = marker + "q" * 4096
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])

            def capture_payload() -> None:
                _ = arguments.get("payload")

            context.cancellation.add_callback(capture_payload)
            return {
                "value": arguments["value"],
                "echo": arguments.get("payload"),
            }

        runtime = ToolRuntime()
        start_plugin(
            runtime,
            make_spec(
                handler=handler,
                parameters={
                    "value": ParamSpec("integer"),
                    "payload": ParamSpec("string", required=False),
                },
            ),
        )
        manager = self._manager(runtime)
        self.assertTrue(
            manager.submit_task(
                ToolRequest(
                    "req-sensitive",
                    "demo.count",
                    {"value": 1, "payload": payload},
                ),
                AUTH,
            ).accepted
        )
        done = manager.wait_task(
            "req-sensitive", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        assert done.receipt is not None
        self.assertEqual(done.receipt.result["echo"], payload)
        self._wait_cleaned(manager, "req-sensitive")

        expected_digest = hashlib.sha256(
            canonical_arguments(
                {"value": 1, "payload": payload}
            ).encode("utf-8")
        ).hexdigest()
        manager_record = manager._tasks["req-sensitive"]
        runtime_record = runtime._requests["req-sensitive"]
        self.assertEqual(
            manager_record.fingerprint, expected_digest
        )
        self.assertEqual(
            runtime_record.fingerprint, expected_digest
        )
        self.assertEqual(len(manager_record.fingerprint), 64)
        self.assertIn(marker, repr(manager_record.normalized_arguments))

        before_dup = manager.submit_task(
            ToolRequest(
                "req-sensitive",
                "demo.count",
                {"value": 1, "payload": payload},
            ),
            AUTH,
        )
        self.assertTrue(before_dup.duplicate)
        self.assertEqual(before_dup.code, "OK")
        assert before_dup.receipt is not None
        self.assertEqual(before_dup.receipt.result["echo"], payload)
        conflict = manager.submit_task(
            ToolRequest(
                "req-sensitive",
                "demo.count",
                {"value": 1, "payload": "different-" + marker},
            ),
            AUTH,
        )
        self.assertFalse(conflict.accepted)
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, [1])

        reclaimed = manager.reclaim(keep_terminal=0)
        self.assertEqual(
            (reclaimed.compacted_tasks, reclaimed.compacted_runtime_requests),
            (1, 1),
        )
        self.assertEqual(manager_record.normalized_arguments, {})
        self.assertIsNone(runtime_record.handler_result)
        assert manager_record.receipt is not None
        assert runtime_record.receipt is not None
        self.assertEqual(
            (
                manager_record.receipt.status,
                manager_record.receipt.code,
                manager_record.receipt.result,
            ),
            ("terminal_summary", "OK", None),
        )
        self.assertEqual(
            (
                runtime_record.receipt.status,
                runtime_record.receipt.code,
                runtime_record.receipt.result,
            ),
            ("terminal_summary", "OK", None),
        )
        self.assertIsNone(runtime_record.execution_guard)
        self.assertEqual(runtime_record.token._callbacks, [])
        self.assertEqual(
            type(runtime_record.task_owner).__name__, "_TaskOwnerToken"
        )
        self.assertIsNot(runtime_record.task_owner, manager)
        self.assertIsNot(runtime_record.task_owner, manager_record)
        self.assertNotIn(marker, repr(manager_record))
        self.assertNotIn(marker, repr(runtime_record))
        self.assertNotIn(marker, manager_record.fingerprint)
        self.assertNotIn(marker, runtime_record.fingerprint)

        compact_dup = runtime.invoke(
            ToolRequest(
                "req-sensitive",
                "demo.count",
                {"value": 1, "payload": payload},
            ),
            AUTH,
        )
        self.assertEqual(
            (compact_dup.status, compact_dup.code, compact_dup.result),
            ("terminal_summary", "OK", None),
        )
        duplicate = manager.submit_task(
            ToolRequest(
                "req-sensitive",
                "demo.count",
                {"value": 1, "payload": payload},
            ),
            AUTH,
        )
        self.assertTrue(duplicate.duplicate)
        self.assertEqual(
            (duplicate.status, duplicate.code, duplicate.reclaimed),
            ("terminal_summary", "OK", True),
        )
        assert duplicate.receipt is not None
        self.assertIsNone(duplicate.receipt.result)
        conflict_after = manager.submit_task(
            ToolRequest(
                "req-sensitive",
                "demo.count",
                {"value": 2, "payload": payload},
            ),
            AUTH,
        )
        self.assertEqual(conflict_after.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, [1])

        # The idle worker must not keep the previous receipt/record locals.
        deadline = time.monotonic() + 2.0
        worker_frame = None
        while time.monotonic() < deadline:
            frames = sys._current_frames()
            for worker in manager._workers:
                frame = frames.get(worker.ident)
                while frame is not None:
                    if frame.f_code.co_name == "_worker_loop":
                        if (
                            frame.f_locals.get("record") is None
                            and frame.f_locals.get("receipt") is None
                            and frame.f_locals.get("authorization_guard")
                            is None
                            and frame.f_locals.get("task_owner") is None
                        ):
                            worker_frame = frame
                        break
                    frame = frame.f_back
                if worker_frame is not None:
                    break
            if worker_frame is not None:
                break
            time.sleep(0.001)
        self.assertIsNotNone(worker_frame)
        self.assertNotIn(marker, repr(worker_frame.f_locals))

        # Memory fingerprints use the same non-double-hashed SHA-256 digest
        # as the existing SQLite store semantics.
        manager.submit_task(
            ToolRequest("req-simple", "demo.count", {"value": 2}), AUTH
        )
        manager.wait_task(
            "req-simple", "demo.count", AUTH, timeout_s=3.0
        )
        self._wait_cleaned(manager, "req-simple")
        simple_digest = hashlib.sha256(
            b'{"value":2}'
        ).hexdigest()
        self.assertEqual(
            manager._tasks["req-simple"].fingerprint, simple_digest
        )
        self.assertEqual(
            runtime._requests["req-simple"].fingerprint, simple_digest
        )
        self.assertEqual(calls, [1, 2])

    def test_runtime_compact_is_owner_bound_across_managers_and_direct(
        self,
    ) -> None:
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = arguments["value"]
            calls.append(value)
            if value == 10:
                started.set()
                release.wait(3.0)
            return {"value": value, "payload": "P" * 16}

        runtime = self._runtime(handler)
        direct = runtime.invoke(
            ToolRequest("req-direct", "demo.count", {"value": 1}), AUTH
        )
        self.assertEqual(direct.status, "ok")
        self.assertEqual(direct.result["value"], 1)
        other_direct = runtime.invoke(
            ToolRequest("req-other", "demo.count", {"value": 7}), AUTH
        )
        self.assertEqual(other_direct.result["value"], 7)
        manager_b = self._manager(runtime)

        # Pure cache hit from a direct invocation: B gets a receipt copy, but
        # does not own the runtime record and cannot compact it.
        self.assertTrue(
            manager_b.submit_task(
                ToolRequest("req-direct", "demo.count", {"value": 1}), AUTH
            ).accepted
        )
        hit = manager_b.wait_task(
            "req-direct", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(hit.code, "OK")
        assert hit.receipt is not None
        self.assertEqual(hit.receipt.result["value"], 1)
        self._wait_cleaned(manager_b, "req-direct")
        reclaimed_b = manager_b.reclaim(keep_terminal=0)
        self.assertEqual(reclaimed_b.compacted_tasks, 1)
        self.assertEqual(reclaimed_b.compacted_runtime_requests, 0)
        self.assertTrue(
            manager_b.query_task(
                "req-direct", "demo.count", AUTH
            ).reclaimed
        )
        direct_again = runtime.invoke(
            ToolRequest("req-direct", "demo.count", {"value": 1}), AUTH
        )
        self.assertEqual(direct_again.status, "ok")
        self.assertEqual(direct_again.result["value"], 1)
        other_again = runtime.invoke(
            ToolRequest("req-other", "demo.count", {"value": 7}), AUTH
        )
        self.assertEqual(other_again.result["value"], 7)
        self.assertEqual(calls, [1, 7])
        self.assertFalse(runtime._requests["req-direct"].compacted)
        self.assertFalse(
            runtime._requests["req-direct"].compaction_pending
        )

        # B conflict against an existing direct record must not touch it.
        self.assertTrue(
            manager_b.submit_task(
                ToolRequest("req-other", "demo.count", {"value": 8}), AUTH
            ).accepted
        )
        conflict = manager_b.wait_task(
            "req-other", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(
            (conflict.status, conflict.code), ("conflict", "REQUEST_CONFLICT")
        )
        self._wait_cleaned(manager_b, "req-other")
        reclaimed_conflict = manager_b.reclaim(keep_terminal=0)
        self.assertEqual(reclaimed_conflict.compacted_runtime_requests, 0)
        other_still = runtime.invoke(
            ToolRequest("req-other", "demo.count", {"value": 7}), AUTH
        )
        self.assertEqual(other_still.result["value"], 7)
        self.assertFalse(
            runtime._requests["req-other"].compaction_pending
        )
        self.assertEqual(calls, [1, 7])

        # A ordinary async task owns the runtime record; B cache-hit cannot
        # compact it, while A reclaim can.
        manager_a = self._manager(runtime)
        self.assertTrue(
            manager_a.submit_task(
                ToolRequest("req-async", "demo.count", {"value": 2}), AUTH
            ).accepted
        )
        self.assertEqual(
            manager_a.wait_task(
                "req-async", "demo.count", AUTH, timeout_s=3.0
            ).code,
            "OK",
        )
        self._wait_cleaned(manager_a, "req-async")
        self.assertTrue(
            manager_b.submit_task(
                ToolRequest("req-async", "demo.count", {"value": 2}), AUTH
            ).accepted
        )
        hit_b = manager_b.wait_task(
            "req-async", "demo.count", AUTH, timeout_s=3.0
        )
        assert hit_b.receipt is not None
        self.assertEqual(hit_b.receipt.result["value"], 2)
        self._wait_cleaned(manager_b, "req-async")
        reclaimed_b = manager_b.reclaim(keep_terminal=0)
        self.assertEqual(reclaimed_b.compacted_tasks, 1)
        self.assertEqual(reclaimed_b.compacted_runtime_requests, 0)
        a_query = manager_a.query_task("req-async", "demo.count", AUTH)
        self.assertFalse(runtime._requests["req-async"].compacted)
        self.assertFalse(
            runtime._requests["req-async"].compaction_pending
        )
        self.assertTrue(a_query.result_available)
        assert a_query.receipt is not None
        self.assertEqual(a_query.receipt.result["value"], 2)
        direct_again = runtime.invoke(
            ToolRequest("req-async", "demo.count", {"value": 2}), AUTH
        )
        self.assertEqual(direct_again.status, "ok")
        self.assertEqual(direct_again.result["value"], 2)
        reclaimed_a = manager_a.reclaim(keep_terminal=0)
        self.assertEqual(reclaimed_a.compacted_tasks, 1)
        self.assertEqual(reclaimed_a.compacted_runtime_requests, 1)
        self.assertEqual(
            manager_a.query_task(
                "req-async", "demo.count", AUTH
            ).status,
            "terminal_summary",
        )
        self.assertTrue(
            manager_b.query_task(
                "req-async", "demo.count", AUTH
            ).reclaimed
        )
        direct_after = runtime.invoke(
            ToolRequest("req-async", "demo.count", {"value": 2}), AUTH
        )
        self.assertEqual(
            (direct_after.status, direct_after.code, direct_after.result),
            ("terminal_summary", "OK", None),
        )
        self.assertEqual(calls, [1, 7, 2])

        # Queued cancellation before runtime must not compact a direct record
        # with the same request_id/tool_id.
        direct_q = runtime.invoke(
            ToolRequest("req-q", "demo.count", {"value": 5}), AUTH
        )
        self.assertEqual(direct_q.result["value"], 5)
        manager_c = self._manager(
            runtime, max_concurrency=1, max_queue_size=2
        )
        self.assertTrue(
            manager_c.submit_task(
                ToolRequest("req-block", "demo.count", {"value": 10}), AUTH
            ).accepted
        )
        self.assertTrue(started.wait(2.0))
        self.assertTrue(
            manager_c.submit_task(
                ToolRequest("req-q", "demo.count", {"value": 5}), AUTH
            ).accepted
        )
        cancelled = manager_c.cancel_task(
            "req-q", "demo.count", AUTH
        )
        self.assertEqual(cancelled.code, "CANCELLED")
        self._wait_cleaned(manager_c, "req-q")
        reclaimed_c = manager_c.reclaim(keep_terminal=0)
        self.assertEqual(reclaimed_c.compacted_tasks, 1)
        self.assertEqual(reclaimed_c.compacted_runtime_requests, 0)
        self.assertGreaterEqual(reclaimed_c.skipped_active_tasks, 1)
        direct_q_again = runtime.invoke(
            ToolRequest("req-q", "demo.count", {"value": 5}), AUTH
        )
        self.assertEqual(direct_q_again.status, "ok")
        self.assertEqual(direct_q_again.result["value"], 5)
        self.assertFalse(
            runtime._requests["req-q"].compacted
        )
        self.assertFalse(
            runtime._requests["req-q"].compaction_pending
        )
        self.assertEqual(calls.count(5), 1)
        self.assertEqual(calls.count(2), 1)
        release.set()
        self.assertEqual(
            manager_c.wait_task(
                "req-block", "demo.count", AUTH, timeout_s=3.0
            ).code,
            "OK",
        )

    def test_closed_manager_is_collectable_with_live_runtime(self) -> None:
        for reclaim in (False, True):
            with self.subTest(reclaim=reclaim):
                runtime = self._runtime(
                    lambda arguments, context: {
                        "value": arguments["value"],
                        "payload": "G" * 64,
                    }
                )
                manager = AsyncTaskManager(
                    runtime,
                    max_concurrency=1,
                    max_queue_size=1,
                    shutdown_timeout_s=0.2,
                )
                try:
                    grant = manager.issue_task_authorization(AUTH)
                    manager.submit_task(
                        ToolRequest(
                            "req-gc", "demo.count", {"value": 1}
                        ),
                        grant,
                    )
                    done = manager.wait_task(
                        "req-gc", "demo.count", grant, timeout_s=3.0
                    )
                    self.assertEqual(done.code, "OK")
                    with manager._cond:
                        self.assertTrue(
                            manager._cond.wait_for(
                                lambda: manager._tasks["req-gc"].cleaned,
                                timeout=2.0,
                            )
                        )
                    runtime_record = runtime._requests["req-gc"]
                    manager_record = manager._tasks["req-gc"]
                    self.assertIsNone(runtime_record.execution_guard)
                    self.assertEqual(
                        type(runtime_record.task_owner).__name__,
                        "_TaskOwnerToken",
                    )
                    self.assertIsNot(
                        runtime_record.task_owner, manager_record
                    )
                    self.assertIsNot(runtime_record.task_owner, manager)
                    if reclaim:
                        manager.reclaim(keep_terminal=0)
                        assert runtime_record.receipt is not None
                        self.assertIsNone(runtime_record.receipt.result)
                    shutdown = manager.shutdown(timeout_s=0.2)
                    self.assertEqual(shutdown.code, "SHUTDOWN_COMPLETE")
                    workers = (
                        list(manager._workers)
                        + list(manager._cancel_workers)
                        + [manager._monitor_worker]
                    )
                    for worker in workers:
                        worker.join(1.0)
                        self.assertFalse(worker.is_alive())
                finally:
                    manager.shutdown(timeout_s=0.2)
                manager_ref = weakref.ref(manager)
                del (
                    manager,
                    manager_record,
                    runtime_record,
                    grant,
                    done,
                    shutdown,
                    workers,
                )
                gc.collect()
                for _ in range(5):
                    if manager_ref() is None:
                        break
                    gc.collect()
                self.assertIsNone(manager_ref())
                self.assertIn("req-gc", runtime._requests)

    def test_governance_concurrency_stats_and_shutdown_settle(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"]}

        runtime = self._runtime(handler)
        manager = self._manager(
            runtime,
            max_concurrency=2,
            max_queue_size=16,
            max_terminal_history=1,
        )
        grant = manager.issue_task_authorization(AUTH)
        for value in range(1, 13):
            self.assertTrue(
                manager.submit_task(
                    ToolRequest(
                        f"req-{value}", "demo.count", {"value": value}
                    ),
                    grant,
                ).accepted
            )
        reclaim_thread, reclaim_box = async_call(
            lambda: [manager.reclaim(0) for _ in range(30)]
        )
        maintain_thread, maintain_box = async_call(
            lambda: [manager.maintain() for _ in range(30)]
        )
        for value in range(1, 13):
            result = manager.wait_task(
                f"req-{value}",
                "demo.count",
                grant,
                timeout_s=3.0,
            )
            self.assertEqual(result.code, "OK")
        join_call(self, reclaim_thread, reclaim_box)
        join_call(self, maintain_thread, maintain_box)
        for value in range(1, 13):
            self._wait_cleaned(manager, f"req-{value}")
        stats = manager.stats()
        self.assertEqual(
            (
                stats.tracked_tasks,
                stats.queued_tasks,
                stats.running_tasks,
                stats.cleaning_tasks,
                stats.terminal_tasks,
                stats.waiting_tasks,
            ),
            (12, 0, 0, 0, 12, 0),
        )
        self.assertGreaterEqual(stats.reclaimed_tasks, 11)
        self.assertLessEqual(stats.full_terminal_tasks, 1)
        self.assertEqual(stats.runtime_cached_requests, 12)
        self.assertEqual(sorted(calls), list(range(1, 13)))
        self.assertEqual(manager.shutdown(timeout_s=1.0).code, "SHUTDOWN_COMPLETE")

    def test_reclaim_preserves_runtime_body_for_active_direct_waiter(
        self,
    ) -> None:
        for mode in ("manual_reclaim", "auto_zero_history"):
            with self.subTest(mode=mode):
                calls: list[int] = []
                started = threading.Event()
                handler_release = threading.Event()
                clone_entered = threading.Event()
                clone_release = threading.Event()
                self.addCleanup(handler_release.set)
                self.addCleanup(clone_release.set)

                def handler(arguments: dict[str, Any], context: Any) -> Any:
                    calls.append(arguments["value"])
                    started.set()
                    if not handler_release.wait(3.0):
                        raise RuntimeError("handler release timed out")
                    return {
                        "value": arguments["value"],
                        "payload": "W" * 64,
                    }

                runtime = self._runtime(handler)
                manager = self._manager(
                    runtime,
                    max_terminal_history=(
                        0 if mode == "auto_zero_history" else None
                    ),
                )
                original_clone = runtime._clone_receipt

                def controlled_clone(receipt: Any) -> Any:
                    if threading.current_thread().name == "direct-waiter":
                        clone_entered.set()
                        if not clone_release.wait(3.0):
                            raise AssertionError("clone release timed out")
                    return original_clone(receipt)

                runtime._clone_receipt = controlled_clone  # type: ignore[method-assign]
                waiter_thread: threading.Thread | None = None
                try:
                    self.assertTrue(
                        manager.submit_task(
                            ToolRequest(
                                "req-rt-wait",
                                "demo.count",
                                {"value": 1},
                            ),
                            AUTH,
                        ).accepted
                    )
                    self.assertTrue(started.wait(2.0))
                    waiter_result: dict[str, Any] = {}
                    waiter_done = threading.Event()

                    def direct_waiter() -> None:
                        try:
                            waiter_result["receipt"] = runtime.invoke(
                                ToolRequest(
                                    "req-rt-wait",
                                    "demo.count",
                                    {"value": 1},
                                ),
                                AUTH,
                            )
                        except BaseException as exc:
                            waiter_result["error"] = exc
                        finally:
                            waiter_done.set()

                    waiter_thread = threading.Thread(
                        target=direct_waiter,
                        name="direct-waiter",
                        daemon=True,
                    )
                    waiter_thread.start()
                    runtime_record = runtime._requests["req-rt-wait"]
                    with runtime._cond:
                        self.assertTrue(
                            runtime._cond.wait_for(
                                lambda: runtime_record.waiters == 1,
                                timeout=2.0,
                            )
                        )
                    handler_release.set()
                    # The real concurrent duplicate call is now cloning its
                    # full result outside the runtime lock while still counted
                    # as an active runtime waiter.
                    self.assertTrue(clone_entered.wait(2.0))
                    self._wait_cleaned(manager, "req-rt-wait")
                    if mode == "manual_reclaim":
                        reclaimed = manager.reclaim(keep_terminal=0)
                        self.assertEqual(
                            (
                                reclaimed.compacted_tasks,
                                reclaimed.compacted_runtime_requests,
                                reclaimed.deferred_runtime_requests,
                            ),
                            (1, 0, 1),
                        )
                        self.assertEqual(
                            reclaimed.to_dict()[
                                "deferred_runtime_requests"
                            ],
                            1,
                        )
                    else:
                        stats_auto = manager.stats()
                        self.assertEqual(
                            (
                                stats_auto.reclaimed_tasks,
                                stats_auto.runtime_pending_compactions,
                            ),
                            (1, 1),
                        )
                    stats_pending = manager.stats()
                    self.assertEqual(
                        stats_pending.runtime_pending_compactions, 1
                    )
                    self.assertEqual(
                        stats_pending.to_dict()[
                            "runtime_pending_compactions"
                        ],
                        1,
                    )
                    with runtime._cond:
                        self.assertEqual(runtime_record.waiters, 1)
                        self.assertTrue(runtime_record.compaction_pending)
                        self.assertFalse(runtime_record.compacted)
                    assert runtime_record.receipt is not None
                    self.assertEqual(runtime_record.receipt.status, "ok")
                    self.assertEqual(
                        runtime_record.receipt.result["value"], 1
                    )
                    self.assertFalse(waiter_done.is_set())

                    # Release the last real waiter: it obtains the full deep
                    # clone, then deferred compaction happens under the
                    # runtime lock before the waiter returns.
                    clone_release.set()
                    self.assertTrue(waiter_done.wait(2.0))
                    waiter_thread.join(2.0)
                    self.assertFalse(waiter_thread.is_alive())
                    self.assertNotIn("error", waiter_result)
                    direct = waiter_result["receipt"]
                    self.assertEqual(
                        (
                            direct.status,
                            direct.code,
                            direct.result["value"],
                        ),
                        ("ok", "OK", 1),
                    )
                    with runtime._cond:
                        self.assertEqual(runtime_record.waiters, 0)
                        self.assertTrue(runtime_record.compacted)
                        self.assertFalse(
                            runtime_record.compaction_pending
                        )
                    assert runtime_record.receipt is not None
                    self.assertEqual(
                        (
                            runtime_record.receipt.status,
                            runtime_record.receipt.code,
                            runtime_record.receipt.result,
                        ),
                        ("terminal_summary", "OK", None),
                    )
                    self.assertIsNone(runtime_record.handler_result)
                    stats_after = manager.stats()
                    self.assertEqual(
                        stats_after.runtime_pending_compactions, 0
                    )
                    query = manager.query_task(
                        "req-rt-wait", "demo.count", AUTH
                    )
                    self.assertEqual(
                        (
                            query.status,
                            query.code,
                            query.reclaimed,
                            query.result_available,
                        ),
                        ("terminal_summary", "OK", True, False),
                    )
                    after = runtime.invoke(
                        ToolRequest(
                            "req-rt-wait",
                            "demo.count",
                            {"value": 1},
                        ),
                        AUTH,
                    )
                    self.assertEqual(
                        (
                            after.status,
                            after.code,
                            after.result,
                        ),
                        ("terminal_summary", "OK", None),
                    )
                    adapter = ToolInterfaceAdapter(runtime)
                    response = json.loads(
                        adapter.handle(
                            json.dumps(
                                {
                                    "version": 1,
                                    "operation": "invoke",
                                    "message_id": "msg-deferred",
                                    "request_id": "req-rt-wait",
                                    "tool_id": "demo.count",
                                    "arguments": {"value": 1},
                                }
                            ),
                            AUTH,
                        )
                    )
                    self.assertEqual(
                        (
                            response["result"]["status"],
                            response["result"]["code"],
                            response["result"]["result"],
                        ),
                        ("terminal_summary", "OK", None),
                    )
                    self.assertEqual(calls, [1])
                finally:
                    handler_release.set()
                    clone_release.set()
                    if waiter_thread is not None:
                        waiter_thread.join(2.0)
                    try:
                        del runtime._clone_receipt
                    except AttributeError:
                        pass


if __name__ == "__main__":
    unittest.main()
