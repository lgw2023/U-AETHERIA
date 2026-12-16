from __future__ import annotations

import hashlib
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from durable_test_support import (  # noqa: E402
    AUTH,
    ControlledRuntimeClock,
    async_call,
    join_call,
    make_spec,
    start_plugin,
)
from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    ParamSpec,
    SqliteStore,
    TaskStatus,
    ToolRequest,
    ToolRuntime,
)


class AsyncTaskTests(unittest.TestCase):
    def _quick_runtime(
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
        shutdown_timeout_s: float = 1.0,
    ) -> AsyncTaskManager:
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=max_concurrency,
            max_queue_size=max_queue_size,
            shutdown_timeout_s=shutdown_timeout_s,
        )
        self.addCleanup(lambda: manager.shutdown(timeout_s=0.2))
        return manager

    def test_fifo_queue_full_duplicate_conflict_and_terminal_queries(self) -> None:
        values = (1, 2, 3, 4, 5)
        started = {value: threading.Event() for value in values}
        releases = {value: threading.Event() for value in values}
        for event in releases.values():
            self.addCleanup(event.set)
        calls: list[int] = []
        active = 0
        max_active = 0
        lock = threading.Lock()

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, int]:
            nonlocal active, max_active
            value = arguments["value"]
            with lock:
                calls.append(value)
                active += 1
                max_active = max(max_active, active)
            started[value].set()
            try:
                self.assertTrue(releases[value].wait(3.0))
                return {"value": value}
            finally:
                with lock:
                    active -= 1

        runtime = self._quick_runtime(handler)
        manager = self._manager(runtime, max_concurrency=1, max_queue_size=2)

        first = manager.submit_task(
            ToolRequest("req-1", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(first.accepted)
        self.assertFalse(first.duplicate)
        self.assertTrue(started[1].wait(2.0))
        running = manager.query_task("req-1", "demo.count", AUTH)
        self.assertEqual((running.state, running.code), ("running", "RUNNING"))

        second = manager.submit_task(
            ToolRequest("req-2", "demo.count", {"value": 2}), AUTH
        )
        third = manager.submit_task(
            ToolRequest("req-3", "demo.count", {"value": 3}), AUTH
        )
        self.assertEqual((second.state, second.code), ("queued", "QUEUED"))
        self.assertEqual((third.state, third.code), ("queued", "QUEUED"))
        rejected = manager.submit_task(
            ToolRequest("req-4", "demo.count", {"value": 4}), AUTH
        )
        self.assertFalse(rejected.accepted)
        self.assertEqual(
            (rejected.state, rejected.code), ("rejected", "QUEUE_FULL")
        )
        absent = manager.query_task("req-4", "demo.count", AUTH)
        self.assertEqual(absent.state, "not_found")

        duplicate_queued = manager.submit_task(
            ToolRequest("req-2", "demo.count", {"value": 2}), AUTH
        )
        self.assertTrue(duplicate_queued.accepted)
        self.assertTrue(duplicate_queued.duplicate)
        self.assertEqual(duplicate_queued.state, "queued")
        conflict = manager.submit_task(
            ToolRequest("req-2", "demo.count", {"value": 99}), AUTH
        )
        self.assertFalse(conflict.accepted)
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        duplicate_running = manager.submit_task(
            ToolRequest("req-1", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(duplicate_running.duplicate)
        self.assertEqual(duplicate_running.state, "running")

        releases[1].set()
        self.assertTrue(started[2].wait(2.0))
        self.assertEqual(
            manager.query_task("req-2", "demo.count", AUTH).state, "running"
        )
        releases[2].set()
        self.assertTrue(started[3].wait(2.0))
        releases[3].set()

        for request_id, value in (("req-1", 1), ("req-2", 2), ("req-3", 3)):
            done = manager.wait_task(
                request_id, "demo.count", AUTH, timeout_s=3.0
            )
            self.assertEqual((done.state, done.code), ("terminal", "OK"))
            self.assertTrue(done.result_available)
            self.assertIsNotNone(done.receipt)
            assert done.receipt is not None
            self.assertEqual(done.receipt.result, {"value": value})
        self.assertEqual(calls, [1, 2, 3])
        self.assertEqual(max_active, 1)

        fourth = manager.submit_task(
            ToolRequest("req-5", "demo.count", {"value": 5}), AUTH
        )
        self.assertTrue(fourth.accepted)
        self.assertTrue(started[5].wait(2.0))
        releases[5].set()
        fifth = manager.wait_task(
            "req-5", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(fifth.code, "OK")
        self.assertEqual(calls, [1, 2, 3, 5])
        self.assertEqual(max_active, 1)
        self.assertEqual(manager.max_concurrency, 1)
        self.assertEqual(manager.max_queue_size, 2)

        duplicate_terminal = manager.submit_task(
            ToolRequest("req-1", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(duplicate_terminal.duplicate)
        self.assertEqual(duplicate_terminal.state, "terminal")
        self.assertEqual(duplicate_terminal.code, "OK")
        self.assertEqual(calls, [1, 2, 3, 5])

    def test_submission_snapshot_validation_auth_and_receipt_isolation(self) -> None:
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        received: list[list[int]] = []

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
            received.append(list(arguments["payload"]["items"]))
            started.set()
            self.assertTrue(release.wait(3.0))
            return {"items": list(arguments["payload"]["items"])}

        runtime = ToolRuntime()
        start_plugin(
            runtime,
            make_spec(
                handler=handler,
                parameters={
                    "payload": ParamSpec(
                        "object",
                        fields={
                            "items": ParamSpec(
                                "array", items=ParamSpec("integer")
                            )
                        },
                    )
                },
            ),
        )
        manager = self._manager(runtime, max_concurrency=1, max_queue_size=2)

        original = {"payload": {"items": [1, 2]}}
        first = manager.submit_task(
            ToolRequest("req-snapshot", "demo.count", original), AUTH
        )
        self.assertTrue(first.accepted)
        original["payload"]["items"].append(9)
        self.assertTrue(started.wait(2.0))
        release.set()
        done = manager.wait_task(
            "req-snapshot", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        assert done.receipt is not None
        self.assertEqual(done.receipt.result, {"items": [1, 2]})
        self.assertEqual(received, [[1, 2]])

        assert done.receipt.result is not None
        done.receipt.result["items"].append(777)
        fresh = manager.query_task("req-snapshot", "demo.count", AUTH)
        assert fresh.receipt is not None
        self.assertEqual(fresh.receipt.result, {"items": [1, 2]})

        rejected_cases = [
            ("req-bad-args", ToolRequest("req-bad-args", "demo.count", {}), AUTH, "INVALID_ARGUMENTS"),
            ("req-denied", ToolRequest("req-denied", "demo.count", {"payload": {"items": [1]}}), Authorization(), "PERMISSION_DENIED"),
            ("req-none-auth", ToolRequest("req-none-auth", "demo.count", {"payload": {"items": [1]}}), None, "PERMISSION_DENIED"),
            ("req-missing", ToolRequest("req-missing", "missing.tool", {}), AUTH, "TOOL_NOT_FOUND"),
            ("req-bad-timeout", ToolRequest("req-bad-timeout", "demo.count", {"payload": {"items": [1]}}), AUTH, "INVALID_REQUEST"),
        ]
        for request_id, request, auth, code in rejected_cases:
            result = manager.submit_task(
                request,
                auth,
                timeout_s=0 if request_id == "req-bad-timeout" else None,
            )
            self.assertFalse(result.accepted)
            self.assertEqual(result.state, "rejected")
            self.assertEqual(result.code, code)
            self.assertEqual(
                manager.query_task(request_id, "demo.count", AUTH).state,
                "not_found",
            )
        self.assertEqual(received, [[1, 2]])

        self.assertEqual(runtime.disable_plugin("demo").code, "DISABLED")
        disabled = manager.submit_task(
            ToolRequest("req-disabled", "demo.count", {"payload": {"items": [1]}}),
            AUTH,
        )
        self.assertFalse(disabled.accepted)
        self.assertEqual(disabled.code, "TOOL_UNAVAILABLE")
        self.assertEqual(runtime.start_plugin("demo").code, "STARTED")

        hold_started = threading.Event()
        hold_release = threading.Event()
        self.addCleanup(hold_release.set)
        hold_calls: list[str] = []

        def hold_handler(arguments: dict[str, Any], context: Any) -> Any:
            hold_calls.append("called")
            hold_started.set()
            try:
                if context.cancellation.wait(3.0):
                    return None
                return {"unexpected": True}
            finally:
                assert hold_release  # deterministic cleanup event exists

        runtime2 = ToolRuntime()
        start_plugin(
            runtime2,
            make_spec(
                tool_id="demo.hold",
                handler=hold_handler,
                parameters={},
            ),
        )
        manager2 = self._manager(runtime2, max_concurrency=1, max_queue_size=1)
        submitted = manager2.submit_task(
            ToolRequest("req-hold", "demo.hold", {}), AUTH
        )
        self.assertTrue(submitted.accepted)
        self.assertTrue(hold_started.wait(2.0))
        denied_query = manager2.query_task(
            "req-hold", "demo.hold", Authorization()
        )
        self.assertEqual(
            (denied_query.state, denied_query.code),
            ("denied", "PERMISSION_DENIED"),
        )
        self.assertIsNone(denied_query.receipt)
        wrong_tool = manager2.query_task(
            "req-hold", "demo.other", AUTH
        )
        self.assertEqual(
            (wrong_tool.state, wrong_tool.code),
            ("tool_not_found", "TOOL_NOT_FOUND"),
        )
        denied_cancel = manager2.cancel_task(
            "req-hold", "demo.hold", Authorization()
        )
        self.assertEqual(denied_cancel.code, "PERMISSION_DENIED")
        wrong_cancel = manager2.cancel_task(
            "req-hold", "demo.other", AUTH
        )
        self.assertEqual(
            (wrong_cancel.state, wrong_cancel.code),
            ("tool_not_found", "TOOL_NOT_FOUND"),
        )
        self.assertEqual(
            manager2.query_task("req-hold", "demo.hold", AUTH).state,
            "running",
        )
        cancelled = manager2.cancel_task("req-hold", "demo.hold", AUTH)
        self.assertTrue(cancelled.cancel_requested)
        terminal = manager2.wait_task(
            "req-hold", "demo.hold", AUTH, timeout_s=3.0
        )
        self.assertEqual(
            (terminal.state, terminal.status, terminal.code),
            ("terminal", "cancelled", "CANCELLED"),
        )
        self.assertEqual(hold_calls, ["called"])
        again = manager2.cancel_task("req-hold", "demo.hold", AUTH)
        self.assertEqual(again.code, "CANCELLED")
        self.assertEqual(hold_calls, ["called"])

    def test_real_concurrency_limit_and_uncooperative_quarantine(self) -> None:
        release_all = threading.Event()
        self.addCleanup(release_all.set)
        active = 0
        max_active = 0
        calls: list[int] = []
        lock = threading.Lock()
        started = {value: threading.Event() for value in (1, 2, 3, 4)}

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, int]:
            nonlocal active, max_active
            value = arguments["value"]
            with lock:
                calls.append(value)
                active += 1
                max_active = max(max_active, active)
            started[value].set()
            try:
                release_all.wait(3.0)
                return {"value": value}
            finally:
                with lock:
                    active -= 1

        runtime = self._quick_runtime(handler)
        manager = self._manager(runtime, max_concurrency=2, max_queue_size=2)
        for value in (1, 2, 3, 4):
            result = manager.submit_task(
                ToolRequest(
                    f"req-conc-{value}",
                    "demo.count",
                    {"value": value},
                ),
                AUTH,
            )
            self.assertTrue(result.accepted)
        self.assertTrue(started[1].wait(2.0))
        self.assertTrue(started[2].wait(2.0))
        self.assertEqual(active, 2)
        self.assertEqual(max_active, 2)
        self.assertEqual(
            manager.query_task("req-conc-3", "demo.count", AUTH).state,
            "queued",
        )
        self.assertEqual(
            manager.query_task("req-conc-4", "demo.count", AUTH).state,
            "queued",
        )
        release_all.set()
        self.assertTrue(started[3].wait(2.0))
        self.assertTrue(started[4].wait(2.0))
        for value in (1, 2, 3, 4):
            terminal = manager.wait_task(
                f"req-conc-{value}", "demo.count", AUTH, timeout_s=3.0
            )
            self.assertEqual(terminal.code, "OK")
        self.assertEqual(sorted(calls), [1, 2, 3, 4])
        self.assertEqual(max_active, 2)

        # Cancellation of an uncooperative handler must keep its concurrency
        # slot quarantined until the handler thread actually exits.
        for mode in ("cancel", "timeout"):
            with self.subTest(mode=mode):
                uncoop_started = threading.Event()
                uncoop_release = threading.Event()
                self.addCleanup(uncoop_release.set)
                uncoop_calls: list[int] = []
                uncoop_active = 0
                uncoop_max = 0
                uncoop_lock = threading.Lock()

                def uncoop_handler(
                    arguments: dict[str, Any], context: Any
                ) -> dict[str, int]:
                    nonlocal uncoop_active, uncoop_max
                    value = arguments["value"]
                    with uncoop_lock:
                        uncoop_calls.append(value)
                        uncoop_active += 1
                        uncoop_max = max(uncoop_max, uncoop_active)
                    if value == 1:
                        uncoop_started.set()
                        try:
                            uncoop_release.wait(3.0)
                            return {"value": 1}
                        finally:
                            with uncoop_lock:
                                uncoop_active -= 1
                    with uncoop_lock:
                        uncoop_active -= 1
                    return {"value": value}

                uncoop_runtime = ToolRuntime(cleanup_grace_s=0.05)
                start_plugin(
                    uncoop_runtime,
                    make_spec(
                        handler=uncoop_handler,
                        parameters={"value": ParamSpec("integer")},
                    ),
                )
                uncoop_manager = self._manager(
                    uncoop_runtime, max_concurrency=1, max_queue_size=2
                )
                if mode == "cancel":
                    first = uncoop_manager.submit_task(
                        ToolRequest(
                            "req-uncoop-1", "demo.count", {"value": 1}
                        ),
                        AUTH,
                    )
                    self.assertTrue(first.accepted)
                    self.assertTrue(uncoop_started.wait(2.0))
                    uncoop_manager.cancel_task(
                        "req-uncoop-1", "demo.count", AUTH
                    )
                    terminal = uncoop_manager.wait_task(
                        "req-uncoop-1",
                        "demo.count",
                        AUTH,
                        timeout_s=3.0,
                    )
                    self.assertEqual(terminal.code, "CANCELLED")
                else:
                    with ControlledRuntimeClock() as clock:
                        first = uncoop_manager.submit_task(
                            ToolRequest(
                                "req-uncoop-1",
                                "demo.count",
                                {"value": 1},
                            ),
                            AUTH,
                            timeout_s=0.03,
                        )
                        self.assertTrue(first.accepted)
                        self.assertTrue(uncoop_started.wait(2.0))
                        clock.release()
                        terminal = uncoop_manager.wait_task(
                            "req-uncoop-1",
                            "demo.count",
                            AUTH,
                            timeout_s=3.0,
                        )
                    self.assertEqual(terminal.code, "TIMEOUT")
                self.assertEqual(
                    (terminal.state, terminal.status),
                    ("terminal", "timeout" if mode == "timeout" else "cancelled"),
                )
                second = uncoop_manager.submit_task(
                    ToolRequest(
                        "req-uncoop-2", "demo.count", {"value": 2}
                    ),
                    AUTH,
                )
                self.assertTrue(second.accepted)
                self.assertEqual(
                    uncoop_manager.query_task(
                        "req-uncoop-2", "demo.count", AUTH
                    ).state,
                    "queued",
                )
                self.assertEqual(uncoop_calls, [1])
                self.assertEqual(uncoop_max, 1)
                uncoop_release.set()
                done = uncoop_manager.wait_task(
                    "req-uncoop-2", "demo.count", AUTH, timeout_s=3.0
                )
                self.assertEqual(done.code, "OK")
                self.assertEqual(uncoop_calls, [1, 2])
                self.assertEqual(uncoop_max, 1)

    def test_lifecycle_cancel_disable_restart_generation_and_uninstall(self) -> None:
        started = threading.Event()
        calls: list[int] = []
        cleaned: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = arguments["value"]
            calls.append(value)
            if value == 1:
                started.set()
                try:
                    if context.cancellation.wait(3.0):
                        return None
                    return {"committed": True}
                finally:
                    cleaned.append(value)
            return {"value": value}

        runtime = self._quick_runtime(handler)
        manager = self._manager(runtime, max_concurrency=1, max_queue_size=2)
        first = manager.submit_task(
            ToolRequest("req-run", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(first.accepted)
        self.assertTrue(started.wait(2.0))
        queued = manager.submit_task(
            ToolRequest("req-queued", "demo.count", {"value": 2}), AUTH
        )
        self.assertEqual(queued.state, "queued")
        manual = manager.submit_task(
            ToolRequest("req-manual", "demo.count", {"value": 3}), AUTH
        )
        self.assertEqual(manual.state, "queued")
        cancelled = manager.cancel_task("req-manual", "demo.count", AUTH)
        self.assertEqual(
            (cancelled.state, cancelled.code), ("terminal", "CANCELLED")
        )
        queued_again = manager.submit_task(
            ToolRequest("req-queued-2", "demo.count", {"value": 4}), AUTH
        )
        self.assertEqual(queued_again.state, "queued")
        self.assertFalse(
            manager.submit_task(
                ToolRequest("req-full", "demo.count", {"value": 5}), AUTH
            ).accepted
        )
        stopped = runtime.disable_plugin("demo")
        self.assertEqual(stopped.code, "DISABLED")
        queued_status = manager.query_task("req-queued", "demo.count", AUTH)
        self.assertEqual(
            (queued_status.state, queued_status.code),
            ("terminal", "PLUGIN_STOPPED"),
        )
        self.assertEqual(
            manager.query_task(
                "req-queued-2", "demo.count", AUTH
            ).code,
            "PLUGIN_STOPPED",
        )
        running_status = manager.wait_task(
            "req-run", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(
            (running_status.state, running_status.code),
            ("terminal", "PLUGIN_STOPPED"),
        )
        self.assertEqual(calls, [1])
        self.assertEqual(cleaned, [1])

        self.assertEqual(runtime.start_plugin("demo").code, "STARTED")
        restarted = manager.submit_task(
            ToolRequest("req-restart", "demo.count", {"value": 2}), AUTH
        )
        self.assertTrue(restarted.accepted)
        restarted_done = manager.wait_task(
            "req-restart", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(restarted_done.code, "OK")
        self.assertEqual(calls, [1, 2])
        self.assertEqual(
            manager.query_task("req-queued", "demo.count", AUTH).code,
            "PLUGIN_STOPPED",
        )
        self.assertEqual(
            manager.query_task("req-manual", "demo.count", AUTH).code,
            "CANCELLED",
        )

        # Stale dispatch race: the dispatcher has marked the task running but
        # has not entered ToolRuntime yet. Disable + restart must invalidate it.
        race_runtime = ToolRuntime()
        race_calls: list[str] = []
        start_plugin(
            race_runtime,
            make_spec(
                handler=lambda args, ctx: race_calls.append("called")
                or {"ok": True},
                parameters={},
            ),
        )
        race_manager = self._manager(
            race_runtime, max_concurrency=1, max_queue_size=1
        )
        entered = threading.Event()
        gate = threading.Event()
        self.addCleanup(gate.set)
        original = race_runtime._invoke_impl

        def delayed_invoke(
            request: ToolRequest, authorization: Authorization, **kwargs: Any
        ) -> Any:
            entered.set()
            self.assertTrue(gate.wait(3.0))
            return original(request, authorization, **kwargs)

        race_runtime._invoke_impl = delayed_invoke  # type: ignore[method-assign]
        try:
            task = race_manager.submit_task(
                ToolRequest("req-race", "demo.count", {}), AUTH
            )
            self.assertTrue(task.accepted)
            self.assertTrue(entered.wait(2.0))
            self.assertEqual(
                race_manager.query_task(
                    "req-race", "demo.count", AUTH
                ).state,
                "running",
            )
            self.assertEqual(race_runtime.disable_plugin("demo").code, "DISABLED")
            self.assertEqual(race_runtime.start_plugin("demo").code, "STARTED")
            gate.set()
            race_done = race_manager.wait_task(
                "req-race", "demo.count", AUTH, timeout_s=3.0
            )
            self.assertEqual(
                (race_done.state, race_done.code),
                ("terminal", "PLUGIN_STOPPED"),
            )
            self.assertEqual(race_calls, [])
        finally:
            del race_runtime._invoke_impl

        # Uninstall cancels both queued and running tasks and prevents restart.
        uninstall_started = threading.Event()

        def uninstall_handler(arguments: dict[str, Any], context: Any) -> Any:
            if arguments["value"] == 1:
                uninstall_started.set()
                context.cancellation.wait(3.0)
            return {"value": arguments["value"]}

        uninstall_runtime = self._quick_runtime(uninstall_handler)
        uninstall_manager = self._manager(
            uninstall_runtime, max_concurrency=1, max_queue_size=1
        )
        uninstall_manager.submit_task(
            ToolRequest("req-uninst-1", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(uninstall_started.wait(2.0))
        uninstall_manager.submit_task(
            ToolRequest("req-uninst-2", "demo.count", {"value": 2}), AUTH
        )
        self.assertEqual(
            uninstall_runtime.uninstall_plugin("demo").code, "UNINSTALLED"
        )
        self.assertEqual(
            uninstall_manager.query_task(
                "req-uninst-2", "demo.count", AUTH
            ).code,
            "PLUGIN_STOPPED",
        )
        self.assertEqual(
            uninstall_manager.wait_task(
                "req-uninst-1", "demo.count", AUTH, timeout_s=3.0
            ).code,
            "PLUGIN_STOPPED",
        )
        self.assertEqual(
            uninstall_manager.submit_task(
                ToolRequest("req-uninst-3", "demo.count", {"value": 2}), AUTH
            ).code,
            "TOOL_NOT_FOUND",
        )

    def test_shutdown_bounded_cooperative_and_uncooperative(self) -> None:
        started = threading.Event()
        calls: list[int] = []

        def cooperative(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            value = arguments["value"]
            calls.append(value)
            if value == 1:
                started.set()
                if context.cancellation.wait(3.0):
                    return None
            return {"value": value}

        runtime = self._quick_runtime(cooperative)
        manager = AsyncTaskManager(
            runtime, max_concurrency=1, max_queue_size=1
        )
        manager.submit_task(
            ToolRequest("req-shut-1", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(started.wait(2.0))
        manager.submit_task(
            ToolRequest("req-shut-2", "demo.count", {"value": 2}), AUTH
        )
        receipt = manager.shutdown(timeout_s=1.0)
        self.assertEqual(
            (receipt.status, receipt.code),
            ("ok", "SHUTDOWN_COMPLETE"),
        )
        self.assertEqual(receipt.canceled_queued, 1)
        self.assertEqual(receipt.canceled_running, 1)
        self.assertEqual(receipt.unfinished_tasks, 0)
        self.assertEqual(receipt.lingering_workers, 0)
        self.assertEqual(
            manager.wait_task(
                "req-shut-1", "demo.count", AUTH, timeout_s=3.0
            ).code,
            "CANCELLED",
        )
        self.assertEqual(
            manager.wait_task(
                "req-shut-2", "demo.count", AUTH, timeout_s=3.0
            ).code,
            "CANCELLED",
        )
        closed = manager.submit_task(
            ToolRequest("req-shut-3", "demo.count", {"value": 2}), AUTH
        )
        self.assertFalse(closed.accepted)
        self.assertEqual(closed.code, "SHUTTING_DOWN")
        self.assertEqual(calls, [1])

        uncoop_started = threading.Event()
        uncoop_release = threading.Event()
        self.addCleanup(uncoop_release.set)
        uncoop_calls: list[int] = []

        def uncooperative(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            uncoop_calls.append(arguments["value"])
            if arguments["value"] == 1:
                uncoop_started.set()
                uncoop_release.wait(3.0)
            return {"value": arguments["value"]}

        uncoop_runtime = self._quick_runtime(
            uncooperative, cleanup_grace_s=0.05
        )
        uncoop_manager = AsyncTaskManager(
            uncoop_runtime, max_concurrency=1, max_queue_size=1
        )
        uncoop_manager.submit_task(
            ToolRequest("req-uncoop-shut", "demo.count", {"value": 1}),
            AUTH,
        )
        self.assertTrue(uncoop_started.wait(2.0))
        partial = uncoop_manager.shutdown(timeout_s=0.05)
        self.assertEqual(
            (partial.status, partial.code),
            ("timeout", "SHUTDOWN_TIMEOUT"),
        )
        self.assertEqual(partial.canceled_queued, 0)
        self.assertEqual(partial.canceled_running, 1)
        self.assertGreaterEqual(partial.unfinished_tasks, 1)
        self.assertGreaterEqual(partial.lingering_workers, 1)
        self.assertEqual(
            uncoop_manager.submit_task(
                ToolRequest(
                    "req-late", "demo.count", {"value": 2}
                ),
                AUTH,
            ).code,
            "SHUTTING_DOWN",
        )
        uncoop_release.set()
        complete = uncoop_manager.shutdown(timeout_s=1.5)
        self.assertEqual(
            (complete.status, complete.code),
            ("ok", "SHUTDOWN_COMPLETE"),
        )
        self.assertEqual(complete.unfinished_tasks, 0)
        self.assertEqual(complete.lingering_workers, 0)
        self.assertEqual(
            uncoop_manager.wait_task(
                "req-uncoop-shut", "demo.count", AUTH, timeout_s=3.0
            ).code,
            "CANCELLED",
        )
        self.assertEqual(uncoop_calls, [1])

    def test_sqlite_restart_query_unknown_and_no_replay(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db = Path(temp_dir) / "async.sqlite3"
            calls1: list[int] = []

            def handler1(arguments: dict[str, Any], context: Any) -> Any:
                calls1.append(arguments["value"])
                return {"value": arguments["value"]}

            runtime1 = ToolRuntime(store=SqliteStore(db))
            start_plugin(
                runtime1,
                make_spec(
                    handler=handler1,
                    parameters={"value": ParamSpec("integer")},
                ),
            )
            manager1 = self._manager(
                runtime1, max_concurrency=1, max_queue_size=1
            )
            manager1.submit_task(
                ToolRequest("req-persist", "demo.count", {"value": 1}),
                AUTH,
            )
            done1 = manager1.wait_task(
                "req-persist", "demo.count", AUTH, timeout_s=3.0
            )
            self.assertEqual(done1.code, "OK")
            self.assertTrue(done1.result_available)
            assert done1.receipt is not None
            self.assertEqual(done1.receipt.result, {"value": 1})
            self.assertEqual(manager1.shutdown().code, "SHUTDOWN_COMPLETE")

            calls2: list[int] = []

            def handler2(arguments: dict[str, Any], context: Any) -> Any:
                calls2.append(arguments["value"])
                return {"value": arguments["value"]}

            runtime2 = ToolRuntime(store=SqliteStore(db))
            start_plugin(
                runtime2,
                make_spec(
                    handler=handler2,
                    parameters={"value": ParamSpec("integer")},
                ),
            )
            manager2 = self._manager(
                runtime2, max_concurrency=1, max_queue_size=1
            )
            queried = manager2.query_task(
                "req-persist", "demo.count", AUTH
            )
            self.assertEqual(
                (
                    queried.state,
                    queried.status,
                    queried.code,
                    queried.result_available,
                ),
                ("terminal", "ok", "OK", False),
            )
            self.assertIsNone(queried.receipt)

            dup = manager2.submit_task(
                ToolRequest("req-persist", "demo.count", {"value": 1}),
                AUTH,
            )
            self.assertTrue(dup.accepted)
            dup_done = manager2.wait_task(
                "req-persist", "demo.count", AUTH, timeout_s=3.0
            )
            self.assertEqual(dup_done.code, "OK")
            assert dup_done.receipt is not None
            self.assertEqual(dup_done.receipt.status, "terminal_summary")
            self.assertIsNone(dup_done.receipt.result)
            self.assertEqual(calls2, [])

            immediate_conflict = manager2.submit_task(
                ToolRequest("req-persist", "demo.count", {"value": 2}),
                AUTH,
            )
            self.assertFalse(immediate_conflict.accepted)
            self.assertEqual(
                immediate_conflict.code, "REQUEST_CONFLICT"
            )
            self.assertEqual(calls2, [])
            manager2.shutdown()

            calls3: list[int] = []
            runtime3 = ToolRuntime(store=SqliteStore(db))
            start_plugin(
                runtime3,
                make_spec(
                    handler=lambda args, ctx: calls3.append(args["value"])
                    or {"value": args["value"]},
                    parameters={"value": ParamSpec("integer")},
                ),
            )
            manager3 = self._manager(
                runtime3, max_concurrency=1, max_queue_size=1
            )
            conflict = manager3.submit_task(
                ToolRequest("req-persist", "demo.count", {"value": 2}),
                AUTH,
            )
            self.assertTrue(conflict.accepted)
            conflict_done = manager3.wait_task(
                "req-persist", "demo.count", AUTH, timeout_s=3.0
            )
            self.assertEqual(
                (conflict_done.status, conflict_done.code),
                ("conflict", "REQUEST_CONFLICT"),
            )
            self.assertEqual(calls3, [])

            digest = hashlib.sha256(b'{"value":3}').hexdigest()
            claim = SqliteStore(db).claim(
                "req-unknown", "demo.count", digest
            )
            self.assertEqual(claim.kind, "claimed")
            unknown = manager3.submit_task(
                ToolRequest("req-unknown", "demo.count", {"value": 3}),
                AUTH,
            )
            self.assertTrue(unknown.accepted)
            unknown_done = manager3.wait_task(
                "req-unknown", "demo.count", AUTH, timeout_s=3.0
            )
            self.assertEqual(
                (unknown_done.status, unknown_done.code),
                ("unknown", "OUTCOME_UNKNOWN"),
            )
            self.assertEqual(
                manager3.query_task(
                    "req-unknown", "demo.count", AUTH
                ).code,
                "OUTCOME_UNKNOWN",
            )
            self.assertEqual(calls1, [1])
            self.assertEqual(calls2, [])
            self.assertEqual(calls3, [])
            manager3.shutdown()

    def test_handler_failure_constructor_validation_and_shutdown_idempotence(self) -> None:
        calls: list[int] = []

        def failing(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            raise RuntimeError("synthetic private detail")

        runtime = self._quick_runtime(failing)
        for kwargs in (
            {"max_concurrency": 0},
            {"max_concurrency": True},
            {"max_concurrency": 257},
            {"max_queue_size": 0},
            {"max_queue_size": False},
            {"shutdown_timeout_s": 0},
            {"shutdown_timeout_s": True},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    AsyncTaskManager(runtime, **kwargs)
        with self.assertRaises(TypeError):
            AsyncTaskManager(None)  # type: ignore[arg-type]

        manager = self._manager(runtime, max_concurrency=1, max_queue_size=1)
        submitted = manager.submit_task(
            ToolRequest("req-fail", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(submitted.accepted)
        done = manager.wait_task(
            "req-fail", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(
            (done.state, done.status, done.code),
            ("terminal", "failed", "TOOL_FAILED"),
        )
        self.assertEqual(done.message, "Tool execution failed.")
        self.assertNotIn("synthetic private detail", str(done.to_dict()))
        self.assertIsNotNone(done.receipt)
        assert done.receipt is not None
        self.assertIsNone(done.receipt.result)
        self.assertFalse(done.result_available)
        self.assertEqual(calls, [1])

        duplicate = manager.submit_task(
            ToolRequest("req-fail", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(duplicate.accepted)
        self.assertTrue(duplicate.duplicate)
        self.assertEqual(duplicate.code, "TOOL_FAILED")
        conflict = manager.submit_task(
            ToolRequest("req-fail", "demo.count", {"value": 2}), AUTH
        )
        self.assertFalse(conflict.accepted)
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, [1])
        first_shutdown = manager.shutdown(timeout_s=1.0)
        second_shutdown = manager.shutdown(timeout_s=1.0)
        self.assertEqual(first_shutdown.code, "SHUTDOWN_COMPLETE")
        self.assertEqual(second_shutdown.code, "SHUTDOWN_COMPLETE")

    def test_missing_and_mismatched_tool_query_wait_cancel_are_safe(self) -> None:
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        calls: list[str] = []
        lock = threading.Lock()

        def handler_a(arguments: dict[str, Any], context: Any) -> Any:
            with lock:
                calls.append("a")
            started.set()
            release.wait(3.0)
            return {"a": True}

        def handler_b(arguments: dict[str, Any], context: Any) -> Any:
            with lock:
                calls.append("b")
            return {"b": True}

        runtime = ToolRuntime()
        start_plugin(
            runtime,
            make_spec(
                "plug-a",
                "tool.a",
                permission="tool.a",
                parameters={},
                handler=handler_a,
            ),
        )
        start_plugin(
            runtime,
            make_spec(
                "plug-b",
                "tool.b",
                permission="tool.b",
                parameters={},
                handler=handler_b,
            ),
        )
        manager = self._manager(runtime, max_concurrency=1, max_queue_size=1)
        auth_a = Authorization.of("tool.a")
        auth_b = Authorization.of("tool.b")

        missing = manager.query_task("req-missing", "tool.a", auth_a)
        self.assertEqual(
            (missing.state, missing.code, missing.accepted),
            ("not_found", "REQUEST_NOT_FOUND", False),
        )
        missing_cancel = manager.cancel_task(
            "req-missing", "tool.a", auth_a
        )
        self.assertEqual(
            (missing_cancel.state, missing_cancel.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        denied_missing = manager.cancel_task(
            "req-missing", "tool.a", Authorization()
        )
        self.assertEqual(
            (denied_missing.state, denied_missing.code),
            ("denied", "PERMISSION_DENIED"),
        )
        missing_wait = manager.wait_task(
            "req-missing", "tool.a", auth_a, timeout_s=1.0
        )
        self.assertEqual(missing_wait.state, "not_found")
        self.assertEqual(calls, [])

        reused = manager.submit_task(
            ToolRequest("req-missing", "tool.b", {}), auth_b
        )
        self.assertTrue(reused.accepted)
        self.assertEqual(
            manager.wait_task(
                "req-missing", "tool.b", auth_b, timeout_s=2.0
            ).code,
            "OK",
        )
        self.assertEqual(calls, ["b"])

        first = manager.submit_task(
            ToolRequest("req-run", "tool.a", {}), auth_a
        )
        self.assertTrue(first.accepted)
        self.assertTrue(started.wait(2.0))
        queued = manager.submit_task(
            ToolRequest("req-queued", "tool.a", {}), auth_a
        )
        self.assertEqual(queued.state, "queued")
        full = manager.submit_task(
            ToolRequest("req-full", "tool.a", {}), auth_a
        )
        self.assertFalse(full.accepted)
        self.assertEqual(full.code, "QUEUE_FULL")
        self.assertEqual(
            manager.query_task("req-full", "tool.a", auth_a).state,
            "not_found",
        )
        self.assertEqual(
            manager.cancel_task("req-full", "tool.a", auth_a).state,
            "not_found",
        )
        self.assertEqual(
            manager.query_task("req-run", "tool.a", auth_a).cancel_requested,
            False,
        )

        # Requesting tool.b must be authorized against tool.b, not against the
        # actual task's tool.a permissions.
        wrong_auth = manager.query_task("req-run", "tool.b", auth_a)
        self.assertEqual(
            (wrong_auth.state, wrong_auth.code),
            ("denied", "PERMISSION_DENIED"),
        )
        correct_request_tool = manager.query_task(
            "req-run", "tool.b", auth_b
        )
        self.assertEqual(
            (correct_request_tool.state, correct_request_tool.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        self.assertEqual(
            manager.wait_task("req-run", "tool.b", auth_a, timeout_s=1.0).state,
            "denied",
        )
        self.assertEqual(
            manager.wait_task("req-run", "tool.b", auth_b, timeout_s=1.0).state,
            "not_found",
        )
        self.assertEqual(
            manager.cancel_task("req-run", "tool.b", auth_a).state,
            "denied",
        )
        self.assertEqual(
            manager.cancel_task("req-run", "tool.b", auth_b).state,
            "not_found",
        )
        still_running = manager.query_task("req-run", "tool.a", auth_a)
        self.assertEqual(still_running.state, "running")
        self.assertFalse(still_running.cancel_requested)

        release.set()
        self.assertEqual(
            manager.wait_task("req-run", "tool.a", auth_a, timeout_s=2.0).code,
            "OK",
        )
        self.assertEqual(
            manager.wait_task(
                "req-queued", "tool.a", auth_a, timeout_s=2.0
            ).code,
            "OK",
        )
        self.assertEqual(calls, ["b", "a", "a"])

        with tempfile.TemporaryDirectory() as temp_dir:
            db = Path(temp_dir) / "persisted-cancel.sqlite3"
            calls1: list[int] = []
            runtime1 = ToolRuntime(store=SqliteStore(db))
            start_plugin(
                runtime1,
                make_spec(
                    handler=lambda args, ctx: calls1.append(args["value"])
                    or {"value": args["value"]},
                    parameters={"value": ParamSpec("integer")},
                ),
            )
            manager1 = self._manager(
                runtime1, max_concurrency=1, max_queue_size=1
            )
            manager1.submit_task(
                ToolRequest("req-persisted", "demo.count", {"value": 1}),
                AUTH,
            )
            self.assertEqual(
                manager1.wait_task(
                    "req-persisted", "demo.count", AUTH, timeout_s=2.0
                ).code,
                "OK",
            )
            manager1.shutdown()

            calls2: list[int] = []
            runtime2 = ToolRuntime(store=SqliteStore(db))
            start_plugin(
                runtime2,
                make_spec(
                    handler=lambda args, ctx: calls2.append(args["value"])
                    or {"value": args["value"]},
                    parameters={"value": ParamSpec("integer")},
                ),
            )
            manager2 = self._manager(
                runtime2, max_concurrency=1, max_queue_size=1
            )
            persisted_cancel = manager2.cancel_task(
                "req-persisted", "demo.count", AUTH
            )
            self.assertEqual(
                (
                    persisted_cancel.state,
                    persisted_cancel.status,
                    persisted_cancel.code,
                ),
                ("terminal", "ok", "OK"),
            )
            self.assertIsNone(persisted_cancel.receipt)
            self.assertEqual(
                manager2.wait_task(
                    "req-persisted", "demo.count", AUTH, timeout_s=1.0
                ).code,
                "OK",
            )
            self.assertEqual(
                manager2.cancel_task(
                    "req-persisted", "demo.count", Authorization()
                ).state,
                "denied",
            )

            digest = hashlib.sha256(b'{"value":2}').hexdigest()
            claim = SqliteStore(db).claim(
                "req-claimed", "demo.count", digest
            )
            self.assertEqual(claim.kind, "claimed")
            claimed_cancel = manager2.cancel_task(
                "req-claimed", "demo.count", AUTH
            )
            self.assertEqual(
                (claimed_cancel.state, claimed_cancel.code),
                ("unknown", "OUTCOME_UNKNOWN"),
            )
            self.assertEqual(calls1, [1])
            self.assertEqual(calls2, [])
            self.assertEqual(
                manager2.query_task(
                    "req-persisted", "demo.count", AUTH
                ).code,
                "OK",
            )
            manager2.shutdown()

    def test_blocking_cancellation_callback_holds_slot_and_cancel_is_bounded(self) -> None:
        started = threading.Event()
        callback_entered = threading.Event()
        callback_release = threading.Event()
        callback_finished = threading.Event()
        handler_cleaned = threading.Event()
        calls: list[int] = []

        def blocking_callback() -> None:
            callback_entered.set()
            callback_release.wait(3.0)
            callback_finished.set()

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = arguments["value"]
            calls.append(value)
            if value == 1:
                context.cancellation.add_callback(blocking_callback)
                started.set()
                context.cancellation.wait(5.0)
                handler_cleaned.set()
                return None
            return {"value": value}

        runtime = self._quick_runtime(handler)
        manager = self._manager(runtime, max_concurrency=1, max_queue_size=1)
        self.addCleanup(callback_release.set)

        first = manager.submit_task(
            ToolRequest("req-block", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(first.accepted)
        self.assertTrue(started.wait(2.0))
        cancel_thread, cancel_box = async_call(
            lambda: manager.cancel_task("req-block", "demo.count", AUTH)
        )
        cancel_status = join_call(self, cancel_thread, cancel_box)
        self.assertEqual(cancel_status.state, "running")
        self.assertTrue(cancel_status.cancel_requested)
        self.assertTrue(callback_entered.wait(2.0))

        terminal = manager.wait_task(
            "req-block", "demo.count", AUTH, timeout_s=2.0
        )
        self.assertEqual(
            (terminal.state, terminal.status, terminal.code),
            ("terminal", "cancelled", "CANCELLED"),
        )
        self.assertTrue(terminal.cancel_requested)
        self.assertTrue(handler_cleaned.is_set())
        self.assertFalse(callback_finished.is_set())

        # The handler thread exited, but the blocking cancellation callback
        # still owns the concurrency slot; the next task must stay queued.
        next_task = manager.submit_task(
            ToolRequest("req-next", "demo.count", {"value": 2}), AUTH
        )
        self.assertTrue(next_task.accepted)
        self.assertEqual(
            manager.query_task("req-next", "demo.count", AUTH).state,
            "queued",
        )
        self.assertEqual(calls, [1])

        callback_release.set()
        self.assertTrue(callback_finished.wait(2.0))
        done = manager.wait_task(
            "req-next", "demo.count", AUTH, timeout_s=2.0
        )
        self.assertEqual(done.code, "OK")
        self.assertEqual(calls, [1, 2])
        self.assertEqual(len(manager._workers), 1)
        self.assertEqual(len(manager._cancel_workers), 1)

    def test_shutdown_bounded_when_cancellation_callback_blocks_then_recovers(self) -> None:
        started = threading.Event()
        callback_entered = threading.Event()
        callback_release = threading.Event()
        callback_finished = threading.Event()

        def blocking_callback() -> None:
            callback_entered.set()
            callback_release.wait(3.0)
            callback_finished.set()

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            context.cancellation.add_callback(blocking_callback)
            started.set()
            context.cancellation.wait(5.0)
            return None

        runtime = self._quick_runtime(handler)
        manager = AsyncTaskManager(
            runtime, max_concurrency=1, max_queue_size=1
        )
        self.addCleanup(callback_release.set)
        submitted = manager.submit_task(
            ToolRequest("req-shut-block", "demo.count", {"value": 1}),
            AUTH,
        )
        self.assertTrue(submitted.accepted)
        self.assertTrue(started.wait(2.0))

        first_thread, first_box = async_call(
            lambda: manager.shutdown(timeout_s=0.05)
        )
        first = join_call(self, first_thread, first_box)
        self.assertEqual(
            (first.status, first.code),
            ("timeout", "SHUTDOWN_TIMEOUT"),
        )
        self.assertEqual(first.canceled_queued, 0)
        self.assertEqual(first.canceled_running, 1)
        self.assertGreaterEqual(first.unfinished_tasks, 1)
        self.assertGreaterEqual(first.lingering_workers, 1)
        self.assertTrue(callback_entered.wait(2.0))
        self.assertFalse(callback_finished.is_set())

        cancelled = manager.wait_task(
            "req-shut-block", "demo.count", AUTH, timeout_s=2.0
        )
        self.assertEqual(
            (cancelled.state, cancelled.status, cancelled.code),
            ("terminal", "cancelled", "CANCELLED"),
        )
        self.assertTrue(cancelled.cancel_requested)

        second_thread, second_box = async_call(
            lambda: manager.shutdown(timeout_s=0.05)
        )
        second = join_call(self, second_thread, second_box)
        self.assertEqual(
            (second.status, second.code),
            ("timeout", "SHUTDOWN_TIMEOUT"),
        )
        self.assertEqual(second.canceled_running, 0)
        self.assertGreaterEqual(second.unfinished_tasks, 1)
        self.assertGreaterEqual(second.lingering_workers, 1)
        self.assertEqual(
            manager.submit_task(
                ToolRequest("req-after", "demo.count", {"value": 2}),
                AUTH,
            ).code,
            "SHUTTING_DOWN",
        )
        self.assertEqual(len(manager._workers), 1)
        self.assertEqual(len(manager._cancel_workers), 1)

        callback_release.set()
        self.assertTrue(callback_finished.wait(2.0))
        complete_thread, complete_box = async_call(
            lambda: manager.shutdown(timeout_s=1.5)
        )
        complete = join_call(self, complete_thread, complete_box)
        self.assertEqual(
            (complete.status, complete.code),
            ("ok", "SHUTDOWN_COMPLETE"),
        )
        self.assertEqual(complete.unfinished_tasks, 0)
        self.assertEqual(complete.lingering_workers, 0)
        final = manager.wait_task(
            "req-shut-block", "demo.count", AUTH, timeout_s=2.0
        )
        self.assertEqual(final.code, "CANCELLED")
        self.assertTrue(final.cancel_requested)


if __name__ == "__main__":
    unittest.main()
