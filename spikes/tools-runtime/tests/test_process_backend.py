from __future__ import annotations

import copy
import errno
import hashlib
import json
import os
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
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    CancellationToken,
    ManifestHookBinding,
    ManifestLoader,
    ManifestPluginBinding,
    ManifestToolBinding,
    ParamSpec,
    PluginSpec,
    ProcessExecutor,
    ProcessPluginSpec,
    SqliteStore,
    ToolInterfaceAdapter,
    ToolExecutionError,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
)
import tools_runtime.process_backend as process_backend  # noqa: E402
from durable_test_support import ControlledRuntimeClock  # noqa: E402

AUTH = Authorization(frozenset())
PROC_PERMISSION = "proc.run"
PROC_AUTH = Authorization(frozenset({PROC_PERMISSION}))
TOOL_ID = "proc.run"
PLUGIN_ID = "proc-plugin"

PARAMS = {
    "mode": ParamSpec("string", required=False),
    "value": ParamSpec("integer", required=False),
    "payload": ParamSpec("string", required=False),
    "trace_path": ParamSpec("string", required=False),
    "startup_delay_s": ParamSpec("number", required=False),
}


class ProcessBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(
            prefix="dsh-process-test-"
        )
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.trace = self.tmp / "trace.txt"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _close_executor(self, executor: ProcessExecutor) -> None:
        try:
            executor.close(timeout_s=1.0)
        except Exception:
            pass

    def _new_executor(self, **overrides: Any) -> ProcessExecutor:
        options: dict[str, Any] = {
            "max_processes": 2,
            "max_input_bytes": 8192,
            "max_output_bytes": 4096,
            "max_stderr_bytes": 1024,
            "max_json_depth": 16,
            "terminate_grace_s": 0.05,
            "close_timeout_s": 2.0,
        }
        options.update(overrides)
        executor = ProcessExecutor(**options)
        self.addCleanup(self._close_executor, executor)
        return executor

    def _bind(
        self,
        executor: ProcessExecutor,
        name: str = "synthetic",
        *,
        module: str = "process_synthetic_plugin",
        handler: str = "handler",
        search_paths: Any = None,
    ) -> Any:
        if search_paths is None:
            search_paths = (str(TESTS_DIR),)
        return executor.bind_plugin(
            ProcessPluginSpec(
                name=name,
                module=module,
                handler=handler,
                search_paths=search_paths,
            )
        )

    def _make_runtime(
        self,
        handler: Any,
        *,
        tool_id: str = TOOL_ID,
        plugin_id: str = PLUGIN_ID,
        permissions: frozenset[str] = frozenset(),
        cleanup_grace_s: float = 0.5,
        store: Any = None,
        include_permission: bool = False,
    ) -> ToolRuntime:
        effective_permissions = (
            frozenset({PROC_PERMISSION}) if include_permission else permissions
        )
        runtime = ToolRuntime(
            cleanup_grace_s=cleanup_grace_s, store=store
        )
        tool = ToolSpec(
            tool_id,
            "Synthetic process test tool.",
            PARAMS,
            effective_permissions,
            handler,
        )
        registered = runtime.register_plugin(
            PluginSpec(plugin_id, (tool,))
        )
        self.assertEqual(registered.code, "PLUGIN_REGISTERED")
        started = runtime.start_plugin(plugin_id)
        self.assertEqual(started.code, "STARTED")
        return runtime

    def _new_manager(
        self,
        runtime: ToolRuntime,
        *,
        max_concurrency: int = 2,
        max_queue_size: int = 4,
        shutdown_timeout_s: float = 1.0,
    ) -> AsyncTaskManager:
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=max_concurrency,
            max_queue_size=max_queue_size,
            shutdown_timeout_s=shutdown_timeout_s,
        )

        def cleanup() -> None:
            try:
                manager.shutdown(timeout_s=1.0)
            except Exception:
                pass

        self.addCleanup(cleanup)
        return manager

    def _request(
        self,
        request_id: str,
        *,
        mode: str = "normal",
        value: int | None = None,
        payload: str | None = None,
        trace_path: str | None = None,
        startup_delay_s: float | None = None,
    ) -> ToolRequest:
        arguments: dict[str, Any] = {
            "mode": mode,
            "trace_path": str(self.trace)
            if trace_path is None
            else trace_path,
        }
        if value is not None:
            arguments["value"] = value
        if payload is not None:
            arguments["payload"] = payload
        if startup_delay_s is not None:
            arguments["startup_delay_s"] = startup_delay_s
        return ToolRequest(request_id, TOOL_ID, arguments)

    def _trace_lines(self) -> list[tuple[int, str]]:
        try:
            text = self.trace.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        result: list[tuple[int, str]] = []
        for line in text.splitlines():
            if not line:
                continue
            pid_text, mode = line.split(" ", 1)
            result.append((int(pid_text), mode))
        return result

    def _wait_trace_count(
        self, count: int, *, timeout: float = 3.0
    ) -> list[tuple[int, str]]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            lines = self._trace_lines()
            if len(lines) >= count:
                return lines
            time.sleep(0.01)
        self.fail(
            f"expected {count} trace lines, got {self._trace_lines()}"
        )

    def _wait_until(
        self,
        predicate: Any,
        *,
        timeout: float = 3.0,
        message: str = "condition",
    ) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        self.fail(f"timed out waiting for {message}")

    def _assert_pid_reaped(self, pid: int) -> None:
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)

    def _assert_all_trace_pids_reaped(self) -> None:
        for pid, _ in self._trace_lines():
            self._assert_pid_reaped(pid)

    def _start_thread(self, target: Any) -> tuple[threading.Thread, dict[str, Any]]:
        holder: dict[str, Any] = {}

        def run() -> None:
            try:
                holder["result"] = target()
            except BaseException as exc:  # pragma: no cover - test failure path
                holder["error"] = exc

        thread = threading.Thread(target=run)
        thread.start()
        return thread, holder

    def _invoke_capturing_pids(
        self,
        runtime: ToolRuntime,
        request: ToolRequest,
        *,
        authorization: Authorization = AUTH,
        timeout_s: float | None = None,
    ) -> tuple[Any, list[int]]:
        real_popen = process_backend.subprocess.Popen
        pids: list[int] = []

        def recording_popen(*args: Any, **kwargs: Any) -> Any:
            process = real_popen(*args, **kwargs)
            pids.append(process.pid)
            return process

        with mock.patch.object(
            process_backend.subprocess,
            "Popen",
            side_effect=recording_popen,
        ):
            receipt = runtime.invoke(
                request, authorization, timeout_s=timeout_s
            )
        return receipt, pids

    @staticmethod
    def _join_thread(
        thread: threading.Thread,
        holder: dict[str, Any],
        *,
        timeout: float = 3.0,
    ) -> Any:
        thread.join(timeout)
        if thread.is_alive():
            raise AssertionError("worker thread did not finish")
        if "error" in holder:
            raise holder["error"]
        return holder["result"]

    @staticmethod
    def _wait_task_settled(
        manager: AsyncTaskManager, request_id: str, *, timeout: float = 3.0
    ) -> None:
        with manager._cond:
            settled = manager._cond.wait_for(
                lambda: (
                    request_id in manager._tasks
                    and (
                        manager._tasks[request_id].state == "terminal"
                        and manager._tasks[request_id].cleaned
                        or manager._tasks[request_id].reclaimed
                    )
                ),
                timeout=timeout,
            )
        if not settled:
            raise AssertionError(f"task {request_id} did not settle")

    # ------------------------------------------------------------------
    # Tests
    # ------------------------------------------------------------------

    def test_normal_sync_json_duplicate_and_child_isolation(self) -> None:
        executor = self._new_executor(max_processes=2)
        handler = self._bind(executor)
        runtime = self._make_runtime(handler)

        receipt = runtime.invoke(self._request("req-normal", value=7), AUTH)
        self.assertEqual((receipt.status, receipt.code), ("ok", "OK"))
        self.assertEqual(
            receipt.result,
            {
                "value": 7,
                "mode": "normal",
                "tool_id": TOOL_ID,
                "request_id": "req-normal",
            },
        )
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        pid, mode = lines[0]
        self.assertEqual(mode, "normal")
        self._assert_pid_reaped(pid)
        stats = executor.stats()
        self.assertEqual(
            (stats.started, stats.exited, stats.active, stats.live_children),
            (1, 1, 0, 0),
        )
        self.assertNotIn(str(self.trace), json.dumps(receipt.to_dict()))

        duplicate = runtime.invoke(
            self._request("req-normal", value=7), AUTH
        )
        self.assertEqual(duplicate.to_dict(), receipt.to_dict())
        self.assertEqual(executor.stats().started, 1)
        self.assertEqual(len(self._trace_lines()), 1)

        query = runtime.query_receipt("req-normal", TOOL_ID, AUTH)
        self.assertEqual((query.state, query.status, query.code), (
            "terminal", "ok", "OK"
        ))
        self.assertFalse(query.result_available)

        adapter = ToolInterfaceAdapter(runtime)
        message = {
            "version": 1,
            "message_id": "msg-json",
            "operation": "invoke",
            "request_id": "req-json",
            "tool_id": TOOL_ID,
            "arguments": {
                "mode": "normal",
                "value": 9,
                "trace_path": str(self.trace),
            },
        }
        decoded = json.loads(adapter.handle(json.dumps(message), AUTH))
        self.assertTrue(decoded["ok"])
        self.assertEqual(decoded["result"]["code"], "OK")
        self.assertEqual(decoded["result"]["result"]["value"], 9)
        lines = self._trace_lines()
        self.assertEqual(len(lines), 2)
        for pid, _ in lines:
            self._assert_pid_reaped(pid)
        stats = executor.stats()
        self.assertEqual(
            (stats.started, stats.exited, stats.active, stats.live_children),
            (2, 2, 0, 0),
        )

        read_fd, write_fd = os.pipe()
        inherited_read = 50
        inherited_write = 51
        os.dup2(read_fd, inherited_read)
        os.dup2(write_fd, inherited_write)
        os.close(read_fd)
        os.close(write_fd)
        os.set_inheritable(inherited_read, True)
        os.set_inheritable(inherited_write, True)
        try:
            with mock.patch.dict(
                os.environ,
                {
                    "DSH_PROCESS_SECRET_ENV": "SYNTHETIC_ENV_SECRET",
                    "DSH_PROCESS_AUTH_TOKEN": "SYNTHETIC_AUTH_SECRET",
                },
            ):
                inspected = runtime.invoke(
                    self._request("req-inspect", mode="inspect"), AUTH
                )
            self.assertEqual(inspected.code, "OK")
            env_keys = inspected.result["env_keys"]
            child_fds = inspected.result["fds"]
            self.assertNotIn("DSH_PROCESS_SECRET_ENV", env_keys)
            self.assertNotIn("DSH_PROCESS_AUTH_TOKEN", env_keys)
            self.assertNotIn("PATH", env_keys)
            if child_fds:
                self.assertNotIn(inherited_read, child_fds)
                self.assertNotIn(inherited_write, child_fds)
            self.assertNotIn(
                "SYNTHETIC_ENV_SECRET",
                json.dumps(inspected.to_dict()),
            )
            self.assertNotIn(
                "SYNTHETIC_AUTH_SECRET",
                json.dumps(inspected.to_dict()),
            )
        finally:
            os.close(inherited_read)
            os.close(inherited_write)
        lines = self._trace_lines()
        self.assertEqual(len(lines), 3)
        for pid, _ in lines:
            self._assert_pid_reaped(pid)
        self._assert_all_trace_pids_reaped()

    def test_concurrency_limit_rejects_zero_execution_and_recovers(self) -> None:
        executor = self._new_executor(
            max_processes=2,
            terminate_grace_s=0.05,
        )
        handler = self._bind(executor)
        runtime = self._make_runtime(handler)

        first_thread, first_holder = self._start_thread(
            lambda: runtime.invoke(
                self._request("req-cap-1", mode="sleep", value=1),
                AUTH,
                timeout_s=3.0,
            )
        )
        second_thread, second_holder = self._start_thread(
            lambda: runtime.invoke(
                self._request("req-cap-2", mode="sleep", value=1),
                AUTH,
                timeout_s=3.0,
            )
        )
        lines = self._wait_trace_count(2)
        self.assertEqual(len(lines), 2)
        self.assertEqual(executor.stats().active, 2)
        self.assertEqual(executor.stats().live_children, 2)

        rejected = runtime.invoke(
            self._request("req-cap-3", mode="normal", value=5), AUTH
        )
        self.assertEqual(
            (rejected.status, rejected.code, rejected.message),
            ("failed", "TOOL_FAILED", "Tool execution failed."),
        )
        self.assertIsNone(rejected.result)
        stats = executor.stats()
        self.assertEqual(
            (
                stats.rejected_total,
                stats.rejected_capacity,
                stats.started,
                stats.active,
                stats.live_children,
            ),
            (1, 1, 2, 2, 2),
        )
        self.assertEqual(len(self._trace_lines()), 2)

        first = self._join_thread(first_thread, first_holder, timeout=5.0)
        second = self._join_thread(
            second_thread, second_holder, timeout=5.0
        )
        self.assertEqual((first.code, second.code), ("OK", "OK"))
        self.assertEqual(first.result["value"], 1)
        self.assertEqual(second.result["value"], 1)
        self._assert_all_trace_pids_reaped()
        stats = executor.stats()
        self.assertEqual(
            (stats.started, stats.exited, stats.active, stats.live_children),
            (2, 2, 0, 0),
        )

        recovered = runtime.invoke(
            self._request("req-cap-4", mode="normal", value=6), AUTH
        )
        self.assertEqual(recovered.code, "OK")
        self.assertEqual(recovered.result["value"], 6)
        self._assert_all_trace_pids_reaped()
        self.assertEqual(executor.stats().started, 3)

    def test_input_limit_rejects_before_spawn_without_leaking_arguments(
        self,
    ) -> None:
        executor = self._new_executor(max_input_bytes=600)
        handler = self._bind(executor)
        runtime = self._make_runtime(handler)
        secret = "SYNTHETIC_INPUT_SECRET_" + ("X" * 1024)

        receipt = runtime.invoke(
            self._request("req-input", payload=secret), AUTH
        )
        self.assertEqual(
            (receipt.status, receipt.code, receipt.message),
            ("failed", "TOOL_FAILED", "Tool execution failed."),
        )
        self.assertIsNone(receipt.result)
        stats = executor.stats()
        self.assertEqual(
            (
                stats.rejected_total,
                stats.rejected_input_limit,
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
            ),
            (1, 1, 0, 0, 0, 0),
        )
        self.assertEqual(self._trace_lines(), [])
        self.assertNotIn(
            "SYNTHETIC_INPUT_SECRET", json.dumps(receipt.to_dict())
        )
        self.assertNotIn(
            "SYNTHETIC_INPUT_SECRET", json.dumps(stats.to_dict())
        )
        self.assertNotIn(
            "SYNTHETIC_INPUT_SECRET",
            json.dumps(runtime.query_receipt(
                "req-input", TOOL_ID, AUTH
            ).to_dict()),
        )

        normal = runtime.invoke(
            self._request("req-input-ok", value=1), AUTH
        )
        self.assertEqual(normal.code, "OK")
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])

    def test_output_and_stderr_limits_kill_reap_and_hide_logs(self) -> None:
        executor = self._new_executor(
            max_processes=1,
            max_output_bytes=512,
            max_stderr_bytes=128,
            terminate_grace_s=0.05,
        )
        handler = self._bind(executor)
        runtime = self._make_runtime(handler)

        big_result = runtime.invoke(
            self._request("req-big-result", mode="big_result", value=4096),
            AUTH,
        )
        self.assertEqual(
            (big_result.status, big_result.code, big_result.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        stats = executor.stats()
        self.assertEqual(
            (
                stats.output_limit_errors,
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
            ),
            (1, 1, 1, 0, 0),
        )
        self.assertNotIn("RRRRRRRRRR", json.dumps(big_result.to_dict()))
        self.assertEqual(
            runtime.query_receipt("req-big-result", TOOL_ID, AUTH).code,
            "OUTCOME_UNKNOWN",
        )
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])

        big_stdout = runtime.invoke(
            self._request("req-big-stdout", mode="big_stdout", value=16384),
            AUTH,
        )
        self.assertEqual(
            (big_stdout.status, big_stdout.code, big_stdout.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        stats = executor.stats()
        self.assertEqual(stats.output_limit_errors, 2)
        self.assertEqual(stats.active, 0)
        self.assertEqual(stats.live_children, 0)
        self.assertNotIn("OOOOOOOOOOOO", json.dumps(stats.to_dict()))
        lines = self._trace_lines()
        self.assertEqual(len(lines), 2)
        self._assert_pid_reaped(lines[1][0])

        big_stderr = runtime.invoke(
            self._request("req-big-stderr", mode="big_stderr", value=16384),
            AUTH,
        )
        self.assertEqual(
            (big_stderr.status, big_stderr.code, big_stderr.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        stats = executor.stats()
        self.assertEqual(stats.stderr_limit_errors, 1)
        self.assertEqual(stats.active, 0)
        self.assertEqual(stats.live_children, 0)
        combined = json.dumps(big_stderr.to_dict()) + json.dumps(
            stats.to_dict()
        )
        self.assertNotIn("SECRET_STDERR_LOG", combined)
        lines = self._trace_lines()
        self.assertEqual(len(lines), 3)
        self._assert_pid_reaped(lines[2][0])

        recovered = runtime.invoke(
            self._request("req-after-limits", value=2), AUTH
        )
        self.assertEqual(recovered.code, "OK")
        self._assert_all_trace_pids_reaped()
        self.assertEqual(executor.stats().active, 0)
        self.assertEqual(executor.stats().live_children, 0)

    def test_protocol_faults_abnormal_exits_unknown_and_no_replay(self) -> None:
        executor = self._new_executor(max_processes=2)
        handler = self._bind(executor)
        runtime = self._make_runtime(handler)
        secret = "SYNTHETIC_CHILD_STACK_SECRET"

        raised = runtime.invoke(
            self._request("req-raise", mode="raise", payload=secret), AUTH
        )
        self.assertEqual(
            (raised.status, raised.code, raised.message, raised.result),
            ("failed", "TOOL_FAILED", "Tool execution failed.", None),
        )
        self.assertEqual(executor.stats().handler_failures, 1)
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])
        for payload in (
            raised.to_dict(),
            runtime.query_receipt("req-raise", TOOL_ID, AUTH).to_dict(),
            executor.stats().to_dict(),
        ):
            self.assertNotIn(secret, json.dumps(payload))

        duplicate = runtime.invoke(
            self._request("req-raise", mode="raise", payload=secret), AUTH
        )
        self.assertEqual(duplicate.to_dict(), raised.to_dict())
        self.assertEqual(executor.stats().started, 1)
        self.assertEqual(len(self._trace_lines()), 1)

        invalid = runtime.invoke(
            self._request("req-invalid-result", mode="invalid_result"),
            AUTH,
        )
        self.assertEqual(
            (invalid.status, invalid.code), ("failed", "TOOL_FAILED")
        )
        self.assertEqual(executor.stats().handler_failures, 2)

        garbage = runtime.invoke(
            self._request("req-garbage", mode="protocol_garbage"), AUTH
        )
        self.assertEqual(
            (garbage.status, garbage.code, garbage.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        self.assertEqual(executor.stats().protocol_errors, 1)
        self.assertNotIn(
            "SYNTHETIC_STDOUT_SECRET", json.dumps(garbage.to_dict())
        )
        garbage_duplicate = runtime.invoke(
            self._request("req-garbage", mode="protocol_garbage"), AUTH
        )
        self.assertEqual(garbage_duplicate.to_dict(), garbage.to_dict())
        self.assertEqual(
            runtime.query_receipt("req-garbage", TOOL_ID, AUTH).code,
            "OUTCOME_UNKNOWN",
        )

        zero_exit = runtime.invoke(
            self._request(
                "req-zero", mode="no_response_exit_zero"
            ),
            AUTH,
        )
        self.assertEqual(
            (zero_exit.status, zero_exit.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self.assertEqual(executor.stats().protocol_errors, 2)

        no_newline = runtime.invoke(
            self._request("req-no-newline", mode="raw_no_newline"), AUTH
        )
        self.assertEqual(
            (no_newline.status, no_newline.code, no_newline.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        self.assertEqual(executor.stats().protocol_errors, 3)

        crash = runtime.invoke(
            self._request("req-crash", mode="crash"), AUTH
        )
        self.assertEqual(
            (crash.status, crash.code, crash.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        self.assertEqual(executor.stats().abnormal_exits, 1)

        signal_crash = runtime.invoke(
            self._request("req-signal", mode="signal_crash"), AUTH
        )
        self.assertEqual(
            (signal_crash.status, signal_crash.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self.assertEqual(executor.stats().abnormal_exits, 2)

        closed_stdout = runtime.invoke(
            self._request("req-closed-fd", mode="close_stdout"), AUTH
        )
        self.assertEqual(
            (closed_stdout.status, closed_stdout.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self.assertGreaterEqual(executor.stats().abnormal_exits, 3)

        stats = executor.stats()
        self.assertEqual(stats.active, 0)
        self.assertEqual(stats.live_children, 0)
        self.assertEqual(stats.started, stats.exited)
        self.assertEqual(len(self._trace_lines()), 8)
        self._assert_all_trace_pids_reaped()

    def test_sqlite_crash_retry_executes_count_once_and_stays_unknown(
        self,
    ) -> None:
        db = self.tmp / "process.sqlite3"
        executor1 = self._new_executor(max_processes=1)
        handler1 = self._bind(executor1)
        runtime1 = self._make_runtime(
            handler1, store=SqliteStore(db)
        )
        request = self._request("req-sqlite-crash", mode="crash")

        first = runtime1.invoke(request, AUTH)
        self.assertEqual(
            (first.status, first.code, first.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])
        self.assertEqual(executor1.stats().started, 1)
        query = runtime1.query_receipt(
            "req-sqlite-crash", TOOL_ID, AUTH
        )
        self.assertEqual(
            (query.state, query.code, query.result_available),
            ("unknown", "OUTCOME_UNKNOWN", False),
        )
        connection = sqlite3.connect(db)
        try:
            row = connection.execute(
                "SELECT phase, outcome_code FROM tool_requests "
                "WHERE request_id = ?",
                ("req-sqlite-crash",),
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(row, ("claimed", None))

        duplicate = runtime1.invoke(request, AUTH)
        self.assertEqual(duplicate.to_dict(), first.to_dict())
        self.assertEqual(executor1.stats().started, 1)
        self.assertEqual(len(self._trace_lines()), 1)

        executor2 = self._new_executor(max_processes=1)
        handler2 = self._bind(executor2)
        runtime2 = self._make_runtime(
            handler2, store=SqliteStore(db)
        )
        replay = runtime2.invoke(request, AUTH)
        self.assertEqual(
            (replay.status, replay.code, replay.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        self.assertEqual(executor2.stats().started, 0)
        self.assertEqual(executor2.stats().active, 0)
        self.assertEqual(len(self._trace_lines()), 1)
        self.assertEqual(
            runtime2.query_receipt(
                "req-sqlite-crash", TOOL_ID, AUTH
            ).code,
            "OUTCOME_UNKNOWN",
        )
        self._assert_all_trace_pids_reaped()

    def test_timeout_and_explicit_cancel_force_kill_ignore_term_and_reap(
        self,
    ) -> None:
        executor = self._new_executor(
            max_processes=1, terminate_grace_s=0.05
        )
        handler = self._bind(executor)
        runtime = self._make_runtime(handler, cleanup_grace_s=0.5)

        with ControlledRuntimeClock() as clock:
            thread, holder = self._start_thread(
                lambda: runtime.invoke(
                    self._request(
                        "req-timeout",
                        mode="sleep_ignore_term",
                        startup_delay_s=0.2,
                    ),
                    AUTH,
                    timeout_s=0.12,
                )
            )
            lines = self._wait_trace_count(1)
            self.assertEqual(lines[0][1], "sleep_ignore_term")
            clock.release(advance_s=1.0)
            timed_out = self._join_thread(thread, holder)
        self.assertEqual(
            (timed_out.status, timed_out.code, timed_out.result),
            ("timeout", "TIMEOUT", None),
        )
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])
        stats = executor.stats()
        self.assertEqual(
            (
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
            ),
            (1, 1, 0, 0),
        )
        self.assertGreaterEqual(stats.force_kills, 1)
        self.assertGreaterEqual(stats.terminate_requests, 1)
        self.assertNotIn(str(self.trace), json.dumps(timed_out.to_dict()))

        normal = runtime.invoke(
            self._request("req-after-timeout", value=3), AUTH
        )
        self.assertEqual(normal.code, "OK")
        lines = self._trace_lines()
        self.assertEqual(len(lines), 2)
        self._assert_pid_reaped(lines[1][0])

        token = CancellationToken()
        thread, holder = self._start_thread(
            lambda: runtime.invoke(
                self._request("req-cancel-token", mode="sleep_ignore_term"),
                AUTH,
                cancel_token=token,
            )
        )
        lines = self._wait_trace_count(3)
        self.assertEqual(lines[-1][1], "sleep_ignore_term")
        token.cancel("cancelled")
        cancelled = self._join_thread(thread, holder)
        self.assertEqual(
            (cancelled.status, cancelled.code, cancelled.result),
            ("cancelled", "CANCELLED", None),
        )
        self._assert_pid_reaped(lines[-1][0])
        stats = executor.stats()
        self.assertEqual((stats.active, stats.live_children), (0, 0))
        self.assertEqual(stats.started, stats.exited)
        self.assertGreaterEqual(stats.force_kills, 2)
        self._assert_all_trace_pids_reaped()

    def test_async_success_cancel_timeout_and_shutdown_kill_processes(
        self,
    ) -> None:
        executor = self._new_executor(
            max_processes=2, terminate_grace_s=0.05
        )
        handler = self._bind(executor)
        runtime = self._make_runtime(handler, cleanup_grace_s=0.5)
        manager = self._new_manager(runtime, max_concurrency=2)

        submitted = manager.submit_task(
            self._request("req-async-ok", value=11), AUTH
        )
        self.assertTrue(submitted.accepted)
        done = manager.wait_task(
            "req-async-ok", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual((done.status, done.code), ("ok", "OK"))
        self.assertEqual(done.receipt.result["value"], 11)
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])

        submitted = manager.submit_task(
            self._request("req-async-cancel", mode="sleep_ignore_term"),
            AUTH,
        )
        self.assertTrue(submitted.accepted)
        lines = self._wait_trace_count(2)
        cancelled = manager.cancel_task("req-async-cancel", TOOL_ID, AUTH)
        self.assertIn(cancelled.state, ("running", "terminal"))
        result = manager.wait_task(
            "req-async-cancel", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual(
            (result.status, result.code, result.receipt.result),
            ("cancelled", "CANCELLED", None),
        )
        self._assert_pid_reaped(lines[1][0])
        self._wait_until(
            lambda: executor.stats().active == 0,
            message="executor slot recovery after async cancel",
        )

        with ControlledRuntimeClock() as clock:
            submitted = manager.submit_task(
                self._request(
                    "req-async-timeout",
                    mode="sleep_ignore_term",
                    startup_delay_s=0.2,
                ),
                AUTH,
                timeout_s=0.12,
            )
            self.assertTrue(submitted.accepted)
            lines = self._wait_trace_count(3)
            self.assertEqual(lines[2][1], "sleep_ignore_term")
            clock.release(advance_s=1.0)
            timed_out = manager.wait_task(
                "req-async-timeout", TOOL_ID, AUTH, timeout_s=3.0
            )
        self.assertEqual(
            (timed_out.status, timed_out.code, timed_out.receipt.result),
            ("timeout", "TIMEOUT", None),
        )
        lines = self._trace_lines()
        self.assertEqual(len(lines), 3)
        self._assert_pid_reaped(lines[2][0])
        self._wait_until(
            lambda: executor.stats().active == 0,
            message="executor slot recovery after async timeout",
        )
        self.assertGreaterEqual(executor.stats().force_kills, 2)

        submitted = manager.submit_task(
            self._request("req-async-shutdown", mode="sleep_ignore_term"),
            AUTH,
        )
        self.assertTrue(submitted.accepted)
        lines = self._wait_trace_count(4)
        shutdown = manager.shutdown(timeout_s=1.0)
        self.assertEqual(
            (shutdown.status, shutdown.code), ("ok", "SHUTDOWN_COMPLETE")
        )
        self.assertGreaterEqual(shutdown.canceled_running, 1)
        self._assert_pid_reaped(lines[3][0])
        self._wait_until(
            lambda: executor.stats().active == 0,
            message="executor slot recovery after manager shutdown",
        )
        stats = executor.stats()
        self.assertEqual((stats.active, stats.live_children), (0, 0))
        self.assertEqual(stats.started, stats.exited)
        self.assertGreaterEqual(stats.force_kills, 3)
        self._assert_all_trace_pids_reaped()

    def test_async_grant_revoke_and_expiry_kill_running_child(self) -> None:
        executor = self._new_executor(
            max_processes=2, terminate_grace_s=0.05
        )
        handler = self._bind(executor)
        runtime = self._make_runtime(
            handler,
            cleanup_grace_s=0.5,
            include_permission=True,
        )
        manager = self._new_manager(
            runtime, max_concurrency=2, max_queue_size=4
        )

        grant = manager.issue_task_authorization(
            PROC_AUTH, name="revoke"
        )
        self.assertTrue(
            manager.submit_task(
                self._request("req-grant-revoke", mode="sleep_ignore_term"),
                grant,
            ).accepted
        )
        lines = self._wait_trace_count(1)
        receipt = manager.revoke_task_authorization(grant)
        self.assertEqual(
            (receipt.code, receipt.canceled_running), ("REVOKED", 1)
        )
        self._wait_task_settled(manager, "req-grant-revoke")
        self.assertEqual(
            manager.query_task(
                "req-grant-revoke", TOOL_ID, grant
            ).code,
            "PERMISSION_DENIED",
        )
        self._assert_pid_reaped(lines[0][0])
        self._wait_until(
            lambda: executor.stats().active == 0,
            message="executor slot recovery after grant revoke",
        )
        self.assertGreaterEqual(executor.stats().force_kills, 1)

        next_grant = manager.issue_task_authorization(PROC_AUTH)
        self.assertTrue(
            manager.submit_task(
                self._request("req-grant-next", value=4), next_grant
            ).accepted
        )
        done = manager.wait_task(
            "req-grant-next", TOOL_ID, next_grant, timeout_s=3.0
        )
        self.assertEqual((done.status, done.code), ("ok", "OK"))
        lines = self._trace_lines()
        self.assertEqual(len(lines), 2)
        self._assert_pid_reaped(lines[1][0])

        expiring = manager.issue_task_authorization(
            PROC_AUTH, name="expiring", expires_in_s=0.3
        )
        self.assertTrue(
            manager.submit_task(
                self._request(
                    "req-grant-expire", mode="sleep_ignore_term"
                ),
                expiring,
            ).accepted
        )
        lines = self._wait_trace_count(3)
        self._wait_until(
            lambda: manager.stats().expired_grants == 1,
            message="grant expiry",
            timeout=3.0,
        )
        self._wait_task_settled(manager, "req-grant-expire")
        self.assertEqual(
            manager.query_task(
                "req-grant-expire", TOOL_ID, expiring
            ).code,
            "PERMISSION_DENIED",
        )
        self._assert_pid_reaped(lines[2][0])
        self._wait_until(
            lambda: executor.stats().active == 0,
            message="executor slot recovery after grant expiry",
        )
        stats = executor.stats()
        self.assertEqual((stats.active, stats.live_children), (0, 0))
        self.assertGreaterEqual(stats.force_kills, 2)
        self._assert_all_trace_pids_reaped()

    def test_plugin_disable_and_uninstall_kill_running_and_queued_work(
        self,
    ) -> None:
        executor = self._new_executor(
            max_processes=1, terminate_grace_s=0.05
        )
        handler = self._bind(executor)
        runtime = self._make_runtime(handler, cleanup_grace_s=0.5)
        manager = self._new_manager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=1.0,
        )
        self.assertTrue(
            manager.submit_task(
                self._request("req-disable-run", mode="sleep_ignore_term"),
                AUTH,
            ).accepted
        )
        lines = self._wait_trace_count(1)
        self.assertTrue(
            manager.submit_task(
                self._request("req-disable-queued", value=8), AUTH
            ).accepted
        )
        disabled = runtime.disable_plugin(PLUGIN_ID)
        self.assertEqual(
            (disabled.status, disabled.code), ("ok", "DISABLED")
        )
        self._wait_task_settled(manager, "req-disable-run")
        self._wait_task_settled(manager, "req-disable-queued")
        with manager._cond:
            running_receipt = manager._tasks["req-disable-run"].receipt
            queued_receipt = manager._tasks["req-disable-queued"].receipt
        self.assertEqual(running_receipt.code, "PLUGIN_STOPPED")
        self.assertEqual(queued_receipt.code, "PLUGIN_STOPPED")
        self.assertEqual(len(self._trace_lines()), 1)
        self._assert_pid_reaped(lines[0][0])
        self._wait_until(
            lambda: executor.stats().active == 0,
            message="executor slot recovery after plugin disable",
        )
        self.assertEqual(executor.stats().started, 1)
        self.assertEqual(executor.stats().exited, 1)

        restarted = runtime.start_plugin(PLUGIN_ID)
        self.assertEqual(restarted.code, "STARTED")
        ok = runtime.invoke(
            self._request("req-after-restart", value=12), AUTH
        )
        self.assertEqual(ok.code, "OK")
        lines = self._trace_lines()
        self.assertEqual(len(lines), 2)
        self._assert_pid_reaped(lines[1][0])

        thread, holder = self._start_thread(
            lambda: runtime.invoke(
                self._request(
                    "req-uninstall-run", mode="sleep_ignore_term"
                ),
                AUTH,
            )
        )
        lines = self._wait_trace_count(3)
        uninstalled = runtime.uninstall_plugin(PLUGIN_ID)
        self.assertEqual(
            (uninstalled.status, uninstalled.code),
            ("ok", "UNINSTALLED"),
        )
        stopped = self._join_thread(thread, holder)
        self.assertEqual(
            (stopped.status, stopped.code, stopped.result),
            ("cancelled", "PLUGIN_STOPPED", None),
        )
        self._assert_pid_reaped(lines[2][0])
        stats = executor.stats()
        self.assertEqual(
            (stats.active, stats.live_children),
            (0, 0),
        )
        self.assertEqual(stats.started, stats.exited)
        missing = runtime.invoke(
            self._request("req-after-uninstall", value=1), AUTH
        )
        self.assertEqual(missing.code, "TOOL_NOT_FOUND")
        self.assertEqual(executor.stats().started, 3)
        self.assertEqual(len(self._trace_lines()), 3)
        self._assert_all_trace_pids_reaped()

    def test_executor_close_timeout_repeatable_and_slot_held_until_reap(
        self,
    ) -> None:
        executor = self._new_executor(
            max_processes=2,
            terminate_grace_s=0.5,
            close_timeout_s=2.0,
        )
        handler = self._bind(executor)
        runtime = self._make_runtime(handler, cleanup_grace_s=0.5)

        threads = []
        for index in (1, 2):
            thread, holder = self._start_thread(
                lambda i=index: runtime.invoke(
                    self._request(
                        f"req-close-{i}", mode="sleep_ignore_term"
                    ),
                    AUTH,
                )
            )
            threads.append((thread, holder))
        lines = self._wait_trace_count(2)
        first_close = executor.close(timeout_s=0.05)
        self.assertEqual(
            (first_close.status, first_close.code),
            ("timeout", "CLOSE_TIMEOUT"),
        )
        self.assertEqual(first_close.active, 2)
        self.assertEqual(first_close.live_children, 2)
        stats = executor.stats()
        self.assertEqual((stats.active, stats.live_children), (2, 2))
        self.assertEqual(stats.exited, 0)

        second_close = executor.close(timeout_s=2.0)
        self.assertEqual(
            (second_close.status, second_close.code),
            ("ok", "CLOSED"),
        )
        self.assertEqual(second_close.active, 0)
        self.assertEqual(second_close.live_children, 0)
        self.assertEqual(second_close.started, 2)
        self.assertEqual(second_close.exited, 2)
        self.assertGreaterEqual(second_close.force_kills, 2)
        for thread, holder in threads:
            result = self._join_thread(thread, holder, timeout=3.0)
            self.assertEqual(
                (result.status, result.code, result.result),
                ("unknown", "OUTCOME_UNKNOWN", None),
            )
        self._assert_all_trace_pids_reaped()
        stats = executor.stats()
        self.assertEqual(
            (stats.started, stats.exited, stats.active, stats.live_children),
            (2, 2, 0, 0),
        )

        repeated = executor.close(timeout_s=1.0)
        self.assertEqual(
            (repeated.status, repeated.code), ("ok", "CLOSED")
        )
        self.assertEqual(repeated.exited, 2)
        rejected = runtime.invoke(
            self._request("req-after-close", value=1), AUTH
        )
        self.assertEqual(
            (rejected.status, rejected.code), ("failed", "TOOL_FAILED")
        )
        stats = executor.stats()
        self.assertEqual(stats.rejected_closed, 1)
        self.assertEqual(stats.started, 2)
        self.assertEqual(len(self._trace_lines()), 2)
        self.assertNotIn(
            str(self.trace), json.dumps(executor.stats().to_dict())
        )

    def test_manifest_binding_whitelist_validation_and_startup_failures(
        self,
    ) -> None:
        with self.assertRaises(ValueError):
            ProcessPluginSpec("bad name", "mod", "handler")
        with self.assertRaises(ValueError):
            ProcessPluginSpec("bad", "../escape", "handler")
        with self.assertRaises(ValueError):
            ProcessPluginSpec("bad", "pkg/mod.py", "handler")
        with self.assertRaises(ValueError):
            ProcessPluginSpec("bad", "/bin/sh", "handler")
        with self.assertRaises(ValueError):
            ProcessPluginSpec("bad", "mod", "bad-handler")
        with self.assertRaises(ValueError):
            ProcessPluginSpec(
                "bad", "mod", "handler", (str(self.tmp / "missing"),)
            )
        with self.assertRaises(ValueError):
            ProcessPluginSpec("bad", "mod", "handler", str(TESTS_DIR))  # type: ignore[arg-type]
        for invalid in (
            {"max_processes": 0},
            {"max_processes": True},
            {"max_input_bytes": 0},
            {"max_output_bytes": -1},
            {"max_stderr_bytes": False},
            {"max_json_depth": 0},
            {"terminate_grace_s": 0},
            {"terminate_grace_s": float("inf")},
            {"close_timeout_s": float("nan")},
        ):
            with self.assertRaises(ValueError):
                self._new_executor(**invalid)

        executor = self._new_executor(max_processes=2)
        handler = self._bind(executor)
        with self.assertRaises(ValueError):
            self._bind(executor)
        self.assertEqual(handler.binding_name, "synthetic")

        manifest = {
            "manifest_version": 1,
            "plugin": {"id": "proc.manifest", "version": "1.0.0"},
            "compatibility": {
                "runtime_api_min": 1,
                "runtime_api_max": 1,
            },
            "tools": [
                {
                    "id": "proc.manifest",
                    "description": "Process-backed manifest tool.",
                    "binding": "proc",
                    "permissions": [PROC_PERMISSION],
                    "parameters": {
                        "type": "object",
                        "unknown_fields": "reject",
                        "fields": {
                            "mode": {
                                "type": "string",
                                "required": False,
                            },
                            "value": {
                                "type": "integer",
                                "required": False,
                            },
                            "payload": {
                                "type": "string",
                                "required": False,
                            },
                            "trace_path": {
                                "type": "string",
                                "required": False,
                            },
                        },
                    },
                    "default_timeout_s": 2.0,
                }
            ],
            "hooks": {
                "on_start": "start-hook",
                "on_disable": "disable-hook",
                "on_uninstall": "uninstall-hook",
            },
        }
        hooks = {
            "start-hook": ManifestHookBinding(
                "on_start", lambda: None
            ),
            "disable-hook": ManifestHookBinding(
                "on_disable", lambda: None
            ),
            "uninstall-hook": ManifestHookBinding(
                "on_uninstall", lambda: None
            ),
        }
        binding = ManifestPluginBinding(
            plugin_id="proc.manifest",
            plugin_version="1.0.0",
            tools={
                "proc": ManifestToolBinding(
                    tool_id="proc.manifest",
                    permissions=frozenset({PROC_PERMISSION}),
                    handler=handler,
                )
            },
            hooks=hooks,
        )
        runtime = ToolRuntime(cleanup_grace_s=0.5)
        loader = ManifestLoader(runtime)
        loaded = loader.load_manifest(
            json.dumps(manifest).encode("utf-8"), binding
        )
        self.assertEqual(
            (loaded.status, loaded.code), ("ok", "MANIFEST_LOADED")
        )
        self.assertEqual(runtime.start_plugin("proc.manifest").code, "STARTED")

        denied = runtime.invoke(
            ToolRequest(
                "req-manifest-denied",
                "proc.manifest",
                {"mode": "normal", "trace_path": str(self.trace)},
            ),
            AUTH,
        )
        self.assertEqual(denied.code, "PERMISSION_DENIED")
        self.assertEqual(executor.stats().started, 0)
        self.assertEqual(self._trace_lines(), [])

        invoked = runtime.invoke(
            ToolRequest(
                "req-manifest",
                "proc.manifest",
                {
                    "mode": "normal",
                    "value": 21,
                    "trace_path": str(self.trace),
                },
            ),
            PROC_AUTH,
        )
        self.assertEqual(invoked.code, "OK")
        self.assertEqual(invoked.result["value"], 21)
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])

        bad_manifest = copy.deepcopy(manifest)
        bad_manifest["tools"][0]["module"] = "os"
        rejected = loader.load_manifest(
            json.dumps(bad_manifest).encode("utf-8"), binding
        )
        self.assertEqual(rejected.code, "INVALID_MANIFEST")

        startup_executor = self._new_executor(max_processes=1)
        startup_handler = self._bind(
            startup_executor,
            name="startup-missing",
            handler="definitely_missing_handler",
        )
        startup_runtime = self._make_runtime(
            startup_handler,
            plugin_id="startup-plugin",
            tool_id="startup.tool",
        )
        startup = startup_runtime.invoke(
            ToolRequest(
                "req-startup",
                "startup.tool",
                {"mode": "normal", "trace_path": str(self.trace)},
            ),
            AUTH,
        )
        self.assertEqual(
            (startup.status, startup.code, startup.message),
            ("failed", "TOOL_FAILED", "Tool execution failed."),
        )
        self.assertEqual(startup_executor.stats().startup_failures, 1)
        self.assertEqual(startup_executor.stats().started, 1)
        self.assertEqual(startup_executor.stats().exited, 1)
        self.assertEqual(startup_executor.stats().active, 0)
        self.assertEqual(startup_executor.stats().live_children, 0)

        spawn_executor = self._new_executor(max_processes=1)
        spawn_handler = self._bind(spawn_executor)
        spawn_runtime = self._make_runtime(
            spawn_handler,
            plugin_id="spawn-plugin",
            tool_id="spawn.tool",
        )
        spawn_request = ToolRequest(
            "req-spawn-fail",
            "spawn.tool",
            {"mode": "normal", "trace_path": str(self.trace)},
        )
        with mock.patch(
            "tools_runtime.process_backend.subprocess.Popen",
            side_effect=OSError("SYNTHETIC_SPAWN_DETAIL"),
        ):
            failed_spawn = spawn_runtime.invoke(spawn_request, AUTH)
        self.assertEqual(
            (failed_spawn.status, failed_spawn.code),
            ("failed", "TOOL_FAILED"),
        )
        self.assertEqual(spawn_executor.stats().spawn_failures, 1)
        self.assertEqual(spawn_executor.stats().started, 0)
        self.assertEqual(spawn_executor.stats().active, 0)
        self.assertEqual(spawn_executor.stats().live_children, 0)
        self.assertNotIn(
            "SYNTHETIC_SPAWN_DETAIL",
            json.dumps(failed_spawn.to_dict()),
        )
        recovered = spawn_runtime.invoke(
            ToolRequest(
                "req-spawn-recover",
                "spawn.tool",
                {"mode": "normal", "value": 3, "trace_path": str(self.trace)},
            ),
            AUTH,
        )
        self.assertEqual(recovered.code, "OK")
        lines = self._trace_lines()
        self.assertEqual(len(lines), 2)
        self._assert_pid_reaped(lines[1][0])
        self.assertEqual(spawn_executor.stats().started, 1)
        self.assertEqual(spawn_executor.stats().exited, 1)

        executor.close()
        with self.assertRaises(ValueError):
            self._bind(executor)

    def test_active_run_partial_init_and_executor_wake_failure_no_leak(
        self,
    ) -> None:
        real_pipe = process_backend.os.pipe
        real_set_blocking = process_backend.os.set_blocking
        captured: dict[str, Any] = {}

        def fake_pipe() -> tuple[int, int]:
            read_fd, write_fd = real_pipe()
            captured["fds"] = (read_fd, write_fd)
            return read_fd, write_fd

        def failing_set_blocking(fd: int, flag: bool) -> None:
            if "fds" in captured and fd == captured["fds"][1]:
                raise OSError("synthetic wake pipe init failure")
            real_set_blocking(fd, flag)

        with mock.patch.object(
            process_backend.os, "pipe", side_effect=fake_pipe
        ), mock.patch.object(
            process_backend.os,
            "set_blocking",
            side_effect=failing_set_blocking,
        ):
            with self.assertRaises(OSError):
                process_backend._ActiveRun()
        read_fd, write_fd = captured["fds"]
        for fd in (read_fd, write_fd):
            with self.assertRaises(OSError):
                os.fstat(fd)

        executor = self._new_executor(max_processes=1)
        handler = self._bind(executor)
        runtime = self._make_runtime(handler)
        with mock.patch.object(
            process_backend,
            "_ActiveRun",
            side_effect=OSError("synthetic wake pipe failure"),
        ):
            failed = runtime.invoke(
                self._request("req-wake-fail", value=1), AUTH
            )
        self.assertEqual(
            (failed.status, failed.code, failed.message, failed.result),
            ("failed", "TOOL_FAILED", "Tool execution failed.", None),
        )
        self.assertNotIn(
            "synthetic wake pipe failure", json.dumps(failed.to_dict())
        )
        stats = executor.stats()
        self.assertEqual(
            (
                stats.spawn_failures,
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
            ),
            (1, 0, 0, 0, 0),
        )
        self.assertEqual(self._trace_lines(), [])
        recovered = runtime.invoke(
            self._request("req-wake-recover", value=2), AUTH
        )
        self.assertEqual(recovered.code, "OK")
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])
        self.assertEqual(executor.stats().active, 0)
        self.assertEqual(executor.stats().live_children, 0)

    def test_selector_failures_reap_child_and_preserve_slot(self) -> None:
        executor = self._new_executor(max_processes=1)
        handler = self._bind(executor)
        runtime = self._make_runtime(handler)
        unknown_message = (
            "Outcome is unknown; no trusted terminal receipt is available."
        )
        real_default = process_backend.selectors.DefaultSelector

        before = executor.stats()
        with mock.patch.object(
            process_backend.selectors,
            "DefaultSelector",
            side_effect=OSError("synthetic selector creation failure"),
        ):
            failed, pids = self._invoke_capturing_pids(
                runtime, self._request("req-sel-create", value=1)
            )
        self.assertEqual(
            (
                failed.status,
                failed.code,
                failed.message,
                failed.result,
            ),
            ("unknown", "OUTCOME_UNKNOWN", unknown_message, None),
        )
        self.assertEqual(len(pids), 1)
        self._assert_pid_reaped(pids[0])
        after = executor.stats()
        self.assertEqual(
            (
                after.started,
                after.exited,
                after.active,
                after.live_children,
            ),
            (before.started + 1, before.exited + 1, 0, 0),
        )
        self.assertGreater(after.protocol_errors, before.protocol_errors)
        recovered = runtime.invoke(
            self._request("req-sel-recover-1", value=2), AUTH
        )
        self.assertEqual(recovered.code, "OK")
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])

        class RegisterFailSelector:
            def __init__(self, inner: Any) -> None:
                self._inner = inner
                self._registers = 0

            def register(self, *args: Any, **kwargs: Any) -> Any:
                self._registers += 1
                if self._registers == 2:
                    raise OSError("synthetic register failure")
                return self._inner.register(*args, **kwargs)

            def unregister(self, *args: Any, **kwargs: Any) -> Any:
                return self._inner.unregister(*args, **kwargs)

            def select(self, *args: Any, **kwargs: Any) -> Any:
                return self._inner.select(*args, **kwargs)

            def close(self) -> None:
                self._inner.close()

        before = executor.stats()
        with mock.patch.object(
            process_backend.selectors,
            "DefaultSelector",
            side_effect=lambda: RegisterFailSelector(real_default()),
        ):
            failed, pids = self._invoke_capturing_pids(
                runtime, self._request("req-sel-register", value=1)
            )
        self.assertEqual(
            (failed.status, failed.code, failed.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        self.assertEqual(len(pids), 1)
        self._assert_pid_reaped(pids[0])
        after = executor.stats()
        self.assertEqual(
            (
                after.started,
                after.exited,
                after.active,
                after.live_children,
            ),
            (before.started + 1, before.exited + 1, 0, 0),
        )
        self.assertGreater(after.protocol_errors, before.protocol_errors)
        recovered = runtime.invoke(
            self._request("req-sel-recover-2", value=3), AUTH
        )
        self.assertEqual(recovered.code, "OK")
        lines = self._trace_lines()
        self.assertEqual(len(lines), 2)
        self._assert_pid_reaped(lines[1][0])

        class SelectFailSelector:
            def __init__(self, inner: Any) -> None:
                self._inner = inner

            def register(self, *args: Any, **kwargs: Any) -> Any:
                return self._inner.register(*args, **kwargs)

            def unregister(self, *args: Any, **kwargs: Any) -> Any:
                return self._inner.unregister(*args, **kwargs)

            def select(self, *args: Any, **kwargs: Any) -> Any:
                raise OSError("synthetic select failure")

            def close(self) -> None:
                self._inner.close()

        before = executor.stats()
        with mock.patch.object(
            process_backend.selectors,
            "DefaultSelector",
            side_effect=lambda: SelectFailSelector(real_default()),
        ):
            failed, pids = self._invoke_capturing_pids(
                runtime, self._request("req-sel-select", value=1)
            )
        self.assertEqual(
            (failed.status, failed.code, failed.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        self.assertEqual(len(pids), 1)
        self._assert_pid_reaped(pids[0])
        after = executor.stats()
        self.assertEqual(
            (
                after.started,
                after.exited,
                after.active,
                after.live_children,
            ),
            (before.started + 1, before.exited + 1, 0, 0),
        )
        self.assertGreater(after.protocol_errors, before.protocol_errors)
        duplicate = runtime.invoke(
            self._request("req-sel-select", value=1), AUTH
        )
        self.assertEqual(duplicate.to_dict(), failed.to_dict())
        self.assertEqual(executor.stats().started, after.started)
        recovered = runtime.invoke(
            self._request("req-sel-recover-3", value=4), AUTH
        )
        self.assertEqual(recovered.code, "OK")
        lines = self._trace_lines()
        self.assertEqual(len(lines), 3)
        self._assert_pid_reaped(lines[2][0])
        stats = executor.stats()
        self.assertEqual(
            (stats.active, stats.live_children, stats.started, stats.exited),
            (0, 0, 6, 6),
        )

    def test_large_input_and_temporary_io_faults_succeed(self) -> None:
        executor = self._new_executor(
            max_processes=1,
            max_input_bytes=400_000,
            max_output_bytes=4096,
        )
        handler = self._bind(executor)
        runtime = self._make_runtime(handler)
        payload = "L" * 200_000
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        large = runtime.invoke(
            self._request(
                "req-large-input", mode="echo_payload", payload=payload
            ),
            AUTH,
            timeout_s=5.0,
        )
        self.assertEqual(large.status, "ok")
        self.assertEqual(large.code, "OK")
        self.assertEqual(
            large.result,
            {"length": len(payload), "sha256": digest},
        )
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])
        stats = executor.stats()
        self.assertEqual(
            (
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
                stats.protocol_errors,
            ),
            (1, 1, 0, 0, 0),
        )

        real_write = executor._write_child_stdin
        write_state = {"raised": False}

        def temporary_write(fd: int, data: bytes) -> int:
            if not write_state["raised"]:
                write_state["raised"] = True
                raise BlockingIOError(
                    errno.EAGAIN, "synthetic temporary stdin EAGAIN"
                )
            return real_write(fd, data)

        real_read = executor._read_child_fd
        read_state = {"raised": False}

        def temporary_read(name: str, fd: int, size: int) -> bytes:
            if name == "stdout" and not read_state["raised"]:
                read_state["raised"] = True
                raise OSError(
                    errno.EAGAIN, "synthetic temporary stdout EAGAIN"
                )
            return real_read(name, fd, size)

        with mock.patch.object(
            executor, "_write_child_stdin", new=temporary_write
        ), mock.patch.object(
            executor, "_read_child_fd", new=temporary_read
        ):
            temporary = runtime.invoke(
                self._request("req-temp-io", value=17), AUTH
            )
        self.assertTrue(write_state["raised"])
        self.assertTrue(read_state["raised"])
        self.assertEqual(
            (temporary.status, temporary.code, temporary.result["value"]),
            ("ok", "OK", 17),
        )
        lines = self._trace_lines()
        self.assertEqual(len(lines), 2)
        self._assert_all_trace_pids_reaped()
        stats = executor.stats()
        self.assertEqual(
            (
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
                stats.protocol_errors,
            ),
            (2, 2, 0, 0, 0),
        )

    def test_permanent_io_faults_unknown_sqlite_claimed_no_replay(
        self,
    ) -> None:
        db = self.tmp / "io-faults.sqlite3"
        executor = self._new_executor(
            max_processes=1,
            max_input_bytes=8192,
            max_output_bytes=4096,
        )
        handler = self._bind(executor)
        runtime = self._make_runtime(
            handler, store=SqliteStore(db)
        )
        unknown_message = (
            "Outcome is unknown; no trusted terminal receipt is available."
        )
        real_read = executor._read_child_fd
        read_state = {"raised": False}

        def failing_stderr(name: str, fd: int, size: int) -> bytes:
            if name == "stderr" and not read_state["raised"]:
                read_state["raised"] = True
                raise OSError(
                    errno.EIO, "synthetic permanent stderr read failure"
                )
            return real_read(name, fd, size)

        with mock.patch.object(
            executor, "_read_child_fd", new=failing_stderr
        ):
            failed = runtime.invoke(
                self._request("req-stderr-io", value=1), AUTH
            )
        self.assertTrue(read_state["raised"])
        self.assertEqual(
            (failed.status, failed.code, failed.message, failed.result),
            ("unknown", "OUTCOME_UNKNOWN", unknown_message, None),
        )
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])
        stats = executor.stats()
        self.assertEqual(
            (
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
            ),
            (1, 1, 0, 0),
        )
        self.assertGreaterEqual(stats.protocol_errors, 1)
        connection = sqlite3.connect(db)
        try:
            row = connection.execute(
                "SELECT phase, outcome_code FROM tool_requests "
                "WHERE request_id = ?",
                ("req-stderr-io",),
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(row, ("claimed", None))
        query = runtime.query_receipt(
            "req-stderr-io", TOOL_ID, AUTH
        )
        self.assertEqual(
            (query.state, query.code, query.result_available),
            ("unknown", "OUTCOME_UNKNOWN", False),
        )
        duplicate = runtime.invoke(
            self._request("req-stderr-io", value=1), AUTH
        )
        self.assertEqual(duplicate.to_dict(), failed.to_dict())
        self.assertEqual(executor.stats().started, 1)
        self.assertEqual(len(self._trace_lines()), 1)

        executor2 = self._new_executor(max_processes=1)
        handler2 = self._bind(executor2)
        runtime2 = self._make_runtime(
            handler2, store=SqliteStore(db)
        )
        replay = runtime2.invoke(
            self._request("req-stderr-io", value=1), AUTH
        )
        self.assertEqual(
            (replay.status, replay.code, replay.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        self.assertEqual(executor2.stats().started, 0)
        self.assertEqual(executor2.stats().active, 0)
        self.assertEqual(len(self._trace_lines()), 1)

        real_read = executor._read_child_fd
        stdout_state = {"reads": 0}

        def failing_stdout_after_first_read(
            name: str, fd: int, size: int
        ) -> bytes:
            if name == "stdout":
                stdout_state["reads"] += 1
                if stdout_state["reads"] == 2:
                    raise OSError(
                        errno.EIO,
                        "synthetic permanent stdout read failure",
                    )
            return real_read(name, fd, size)

        with mock.patch.object(
            executor,
            "_read_child_fd",
            new=failing_stdout_after_first_read,
        ):
            stdout_failed = runtime.invoke(
                self._request("req-stdout-io", value=4), AUTH
            )
        self.assertGreaterEqual(stdout_state["reads"], 2)
        self.assertEqual(
            (
                stdout_failed.status,
                stdout_failed.code,
                stdout_failed.result,
            ),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        lines = self._trace_lines()
        self.assertEqual(len(lines), 2)
        self._assert_pid_reaped(lines[1][0])
        stats = executor.stats()
        self.assertEqual(
            (
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
            ),
            (2, 2, 0, 0),
        )
        self.assertGreaterEqual(stats.protocol_errors, 2)
        connection = sqlite3.connect(db)
        try:
            row = connection.execute(
                "SELECT phase, outcome_code FROM tool_requests "
                "WHERE request_id = ?",
                ("req-stdout-io",),
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(row, ("claimed", None))
        self.assertEqual(
            runtime.query_receipt(
                "req-stdout-io", TOOL_ID, AUTH
            ).code,
            "OUTCOME_UNKNOWN",
        )

        def failing_stdin(fd: int, data: bytes) -> int:
            raise OSError(
                errno.EIO, "synthetic permanent stdin write failure"
            )

        with mock.patch.object(
            executor, "_write_child_stdin", new=failing_stdin
        ):
            stdin_failed, pids = self._invoke_capturing_pids(
                runtime, self._request("req-stdin-io", value=2)
            )
        self.assertEqual(len(pids), 1)
        self._assert_pid_reaped(pids[0])
        self.assertEqual(
            (stdin_failed.status, stdin_failed.code, stdin_failed.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        self.assertEqual(len(self._trace_lines()), 2)
        stats = executor.stats()
        self.assertEqual(
            (
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
            ),
            (3, 3, 0, 0),
        )
        self.assertGreaterEqual(stats.protocol_errors, 3)
        connection = sqlite3.connect(db)
        try:
            row = connection.execute(
                "SELECT phase, outcome_code FROM tool_requests "
                "WHERE request_id = ?",
                ("req-stdin-io",),
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(row, ("claimed", None))
        self.assertEqual(
            runtime.query_receipt(
                "req-stdin-io", TOOL_ID, AUTH
            ).code,
            "OUTCOME_UNKNOWN",
        )
        stdin_duplicate = runtime.invoke(
            self._request("req-stdin-io", value=2), AUTH
        )
        self.assertEqual(
            stdin_duplicate.to_dict(), stdin_failed.to_dict()
        )
        self.assertEqual(executor.stats().started, 3)

        recovered = runtime.invoke(
            self._request("req-after-io", value=3), AUTH
        )
        self.assertEqual((recovered.status, recovered.code), ("ok", "OK"))
        self.assertEqual(recovered.result["value"], 3)
        lines = self._trace_lines()
        self.assertEqual(len(lines), 3)
        self._assert_all_trace_pids_reaped()
        stats = executor.stats()
        self.assertEqual(
            (
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
            ),
            (4, 4, 0, 0),
        )
        self.assertEqual(
            runtime.query_receipt(
                "req-after-io", TOOL_ID, AUTH
            ).code,
            "OK",
        )

    def test_startup_error_early_exit_with_large_request_stays_failed(
        self,
    ) -> None:
        executor = self._new_executor(
            max_processes=1,
            max_input_bytes=400_000,
            max_output_bytes=1024,
        )
        bad_handler = self._bind(
            executor,
            name="startup-early",
            handler="missing_handler_early",
        )
        runtime = self._make_runtime(
            bad_handler,
            plugin_id="startup-early-plugin",
            tool_id="startup.early",
        )
        payload = "P" * 200_000
        failed, pids = self._invoke_capturing_pids(
            runtime,
            ToolRequest(
                "req-startup-large",
                "startup.early",
                {
                    "mode": "normal",
                    "payload": payload,
                    "trace_path": str(self.trace),
                },
            ),
            timeout_s=5.0,
        )
        self.assertEqual(
            (failed.status, failed.code, failed.message, failed.result),
            ("failed", "TOOL_FAILED", "Tool execution failed.", None),
        )
        self.assertEqual(len(pids), 1)
        self._assert_pid_reaped(pids[0])
        stats = executor.stats()
        self.assertEqual(
            (
                stats.startup_failures,
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
                stats.protocol_errors,
            ),
            (1, 1, 1, 0, 0, 0),
        )
        self.assertEqual(self._trace_lines(), [])

        normal_handler = self._bind(
            executor, name="startup-recover"
        )
        registered = runtime.register_plugin(
            PluginSpec(
                "startup-recover-plugin",
                (
                    ToolSpec(
                        "startup.recover",
                        "Recovered process tool.",
                        PARAMS,
                        frozenset(),
                        normal_handler,
                    ),
                ),
            )
        )
        self.assertEqual(registered.code, "PLUGIN_REGISTERED")
        self.assertEqual(
            runtime.start_plugin("startup-recover-plugin").code,
            "STARTED",
        )
        recovered = runtime.invoke(
            ToolRequest(
                "req-startup-recover",
                "startup.recover",
                {
                    "mode": "normal",
                    "value": 5,
                    "trace_path": str(self.trace),
                },
            ),
            AUTH,
        )
        self.assertEqual(recovered.code, "OK")
        self.assertEqual(recovered.result["value"], 5)
        lines = self._trace_lines()
        self.assertEqual(len(lines), 1)
        self._assert_pid_reaped(lines[0][0])
        stats = executor.stats()
        self.assertEqual(
            (
                stats.started,
                stats.exited,
                stats.active,
                stats.live_children,
            ),
            (2, 2, 0, 0),
        )

    def test_tool_execution_error_immutability_and_runtime_boundary(
        self,
    ) -> None:
        error = ToolExecutionError("TOOL_FAILED")
        self.assertEqual(error.code, "TOOL_FAILED")
        with self.assertRaises(AttributeError):
            error.code = "OK"  # type: ignore[misc]
        with self.assertRaises(ValueError):
            ToolExecutionError("OK")
        with self.assertRaises(ValueError):
            ToolExecutionError(123)  # type: ignore[arg-type]

        db = self.tmp / "execution-error.sqlite3"
        calls: list[str] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            mode = arguments["mode"]
            calls.append(mode)
            if mode == "mutate":
                item = ToolExecutionError("OUTCOME_UNKNOWN")
                item._code = "OK"
                raise item
            if mode == "forge_ok":
                class ForgeOk(ToolExecutionError):
                    @property
                    def code(self) -> str:
                        return "OK"

                raise ForgeOk("TOOL_FAILED")
            if mode == "explode":
                class Explode(ToolExecutionError):
                    @property
                    def code(self) -> str:
                        raise RuntimeError(
                            "SYNTHETIC_ERROR_PROPERTY_SECRET"
                        )

                raise Explode("OUTCOME_UNKNOWN")
            if mode == "bare":
                class Bare(ToolExecutionError):
                    def __init__(self) -> None:
                        Exception.__init__(self, "bare")

                    @property
                    def code(self) -> str:
                        return super().code

                raise Bare()
            if mode == "unknown":
                class Unknown(ToolExecutionError):
                    @property
                    def code(self) -> str:
                        return "OUTCOME_UNKNOWN"

                raise Unknown("TOOL_FAILED")
            return {"mode": mode}

        runtime = ToolRuntime(
            cleanup_grace_s=0.5, store=SqliteStore(db)
        )
        registered = runtime.register_plugin(
            PluginSpec(
                "err-plugin",
                (
                    ToolSpec(
                        "err.run",
                        "Error boundary tool.",
                        {"mode": ParamSpec("string")},
                        frozenset(),
                        handler,
                    ),
                ),
            )
        )
        self.assertEqual(registered.code, "PLUGIN_REGISTERED")
        self.assertEqual(
            runtime.start_plugin("err-plugin").code, "STARTED"
        )
        expected = {
            "mutate": ("failed", "TOOL_FAILED"),
            "forge_ok": ("failed", "TOOL_FAILED"),
            "explode": ("failed", "TOOL_FAILED"),
            "bare": ("failed", "TOOL_FAILED"),
            "unknown": ("unknown", "OUTCOME_UNKNOWN"),
        }
        receipts: dict[str, Any] = {}
        for index, (mode, pair) in enumerate(expected.items()):
            request_id = f"req-err-{index}"
            request = ToolRequest(
                request_id, "err.run", {"mode": mode}
            )
            receipt = runtime.invoke(request, AUTH)
            receipts[mode] = receipt
            self.assertEqual(
                (receipt.status, receipt.code, receipt.result),
                (pair[0], pair[1], None),
                msg=mode,
            )
            self.assertNotIn(
                "SYNTHETIC_ERROR_PROPERTY_SECRET",
                json.dumps(receipt.to_dict()),
            )
            query = runtime.query_receipt(
                request_id, "err.run", AUTH
            )
            if pair[1] == "OUTCOME_UNKNOWN":
                self.assertEqual(
                    (query.state, query.code), ("unknown", "OUTCOME_UNKNOWN")
                )
            else:
                self.assertEqual(
                    (query.state, query.status, query.code),
                    ("terminal", "failed", "TOOL_FAILED"),
                )
            duplicate = runtime.invoke(request, AUTH)
            self.assertEqual(duplicate.to_dict(), receipt.to_dict())
        self.assertEqual(calls, list(expected))

        connection = sqlite3.connect(db)
        try:
            rows = {
                row[0]: (row[1], row[2])
                for row in connection.execute(
                    "SELECT request_id, phase, outcome_code "
                    "FROM tool_requests"
                )
            }
        finally:
            connection.close()
        for index, (mode, pair) in enumerate(expected.items()):
            request_id = f"req-err-{index}"
            if pair[1] == "OUTCOME_UNKNOWN":
                self.assertEqual(rows[request_id], ("claimed", None))
            else:
                self.assertEqual(
                    rows[request_id], ("terminal", "TOOL_FAILED")
                )

        holder: dict[str, Any] = {}

        def disable() -> None:
            try:
                holder["receipt"] = runtime.disable_plugin("err-plugin")
            except BaseException as exc:  # pragma: no cover
                holder["error"] = exc

        thread = threading.Thread(target=disable, daemon=True)
        thread.start()
        thread.join(2.0)
        self.assertFalse(
            thread.is_alive(),
            "disable_plugin did not exit after malformed errors",
        )
        self.assertNotIn("error", holder)
        self.assertEqual(holder["receipt"].code, "DISABLED")


if __name__ == "__main__":
    unittest.main()
