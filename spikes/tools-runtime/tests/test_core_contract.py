from __future__ import annotations

import errno
import json
import os
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    CoreHostBinding,
    CoreToolContract,
    IpcError,
    LocalCoreService,
    ManifestLoader,
    ManifestPluginBinding,
    ManifestToolBinding,
    ParamSpec,
    PluginSpec,
    ProcessExecutor,
    ProcessPluginSpec,
    SqliteStore,
    SyntheticCore,
    ToolExecutionError,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
    derive_core_request_id,
)
import tools_runtime.local_ipc as local_ipc  # noqa: E402
from tools_runtime.models import valid_request_id  # noqa: E402

AUTH = Authorization.of("core.run")
TOOL_PARAMS = {
    "mode": ParamSpec("string", required=False),
    "value": ParamSpec("integer", required=False),
    "payload": ParamSpec("string", required=False),
    "trace_path": ParamSpec("string", required=False),
}


class _ManualClock:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = 0.0

    def __call__(self) -> float:
        with self._lock:
            return self._value

    def advance(self, delta: float) -> None:
        with self._lock:
            self._value += float(delta)


class CoreContractTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp_path = tempfile.mkdtemp(prefix=".ct-", dir=str(ROOT_DIR))
        os.chmod(tmp_path, 0o700)
        self.addCleanup(
            lambda: shutil.rmtree(tmp_path, ignore_errors=True)
        )
        self.tmp = Path(tmp_path)
        self._socket_counter = 0

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _socket_path(self) -> str:
        self._socket_counter += 1
        return str(self.tmp / f"s{self._socket_counter}")

    @staticmethod
    def _append_count(path: Path, text: str = "x\n") -> None:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text)

    @staticmethod
    def _count_lines(path: Path) -> int:
        try:
            return len(path.read_text(encoding="utf-8").splitlines())
        except FileNotFoundError:
            return 0

    def _make_runtime(
        self,
        tools: list[ToolSpec],
        *,
        store: Any = None,
        cleanup_grace_s: float = 0.5,
    ) -> ToolRuntime:
        runtime = ToolRuntime(
            cleanup_grace_s=cleanup_grace_s, store=store
        )
        registered = runtime.register_plugin(PluginSpec("core-plugin", tuple(tools)))
        self.assertEqual(registered.code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("core-plugin").code, "STARTED")
        return runtime

    def _make_manager(
        self,
        runtime: ToolRuntime,
        *,
        max_concurrency: int = 4,
        max_queue_size: int = 8,
        clock: Any = None,
    ) -> AsyncTaskManager:
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=max_concurrency,
            max_queue_size=max_queue_size,
            shutdown_timeout_s=1.0,
            clock=clock,
        )

        def cleanup() -> None:
            try:
                manager.shutdown(timeout_s=1.0)
            except Exception:
                pass

        self.addCleanup(cleanup)
        return manager

    def _new_service(
        self,
        runtime: ToolRuntime,
        manager: AsyncTaskManager,
        binding: CoreHostBinding,
        **options: Any,
    ) -> LocalCoreService:
        service = LocalCoreService(
            self._socket_path(),
            runtime,
            manager,
            binding,
            **options,
        )

        def cleanup() -> None:
            try:
                service.stop(timeout_s=1.0)
            except Exception:
                pass

        self.addCleanup(cleanup)
        service.start()
        return service

    def _core(
        self, service: LocalCoreService, **options: Any
    ) -> SyntheticCore:
        core = SyntheticCore(
            service.socket_path,
            max_frame_bytes=options.pop("max_frame_bytes", 65536),
            **options,
        )
        self.addCleanup(core.close)
        return core

    def _wait_task_view(
        self,
        core: SyntheticCore,
        operation: str,
        tool_call_id: str,
        *,
        timeout: float = 3.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last: dict[str, Any] = {}
        while time.monotonic() < deadline:
            last = core.query_task(operation, tool_call_id)
            result = last.get("result")
            if isinstance(result, dict) and result.get("state") in (
                "terminal",
                "unknown",
                "not_found",
                "denied",
                "storage_error",
            ):
                return last
            time.sleep(0.01)
        raise AssertionError(f"task did not settle: {last}")

    @staticmethod
    def _request(
        method: str,
        *,
        message_id: str = "msg-1",
        **fields: Any,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "version": 1,
            "message_id": message_id,
            "method": method,
        }
        payload.update(fields)
        return payload

    @staticmethod
    def _call(
        contract: CoreToolContract,
        binding: CoreHostBinding,
        method: str,
        *,
        message_id: str = "msg-1",
        **fields: Any,
    ) -> dict[str, Any]:
        return contract.handle(
            CoreContractTests._request(
                method, message_id=message_id, **fields
            ),
            binding,
        )

    def _wait_contract_view(
        self,
        manager: AsyncTaskManager,
        request_id: str,
        tool_id: str,
        auth: Authorization,
        *,
        timeout: float = 3.0,
    ) -> Any:
        return manager.wait_task(
            request_id, tool_id, auth, timeout_s=timeout
        )

    def _raw_connect(self, service: LocalCoreService) -> socket.socket:
        sock = local_ipc.connect_unix_socket(
            service.socket_path, timeout_s=1.0
        )
        self.addCleanup(self._close_socket, sock)
        return sock

    @staticmethod
    def _close_socket(sock: socket.socket) -> None:
        try:
            sock.close()
        except OSError:
            pass

    def _send_raw(
        self, sock: socket.socket, payload: bytes, *, timeout_s: float = 1.0
    ) -> None:
        frame = struct.pack("!I", len(payload)) + payload
        sock.settimeout(timeout_s)
        sock.sendall(frame)

    def _recv_raw(
        self,
        sock: socket.socket,
        *,
        max_frame_bytes: int = 65536,
        timeout_s: float = 1.0,
        max_depth: int = 32,
    ) -> Any:
        return local_ipc.recv_json_frame(
            sock,
            max_frame_bytes=max_frame_bytes,
            timeout_s=timeout_s,
            max_depth=max_depth,
        )

    def _assert_closed_no_leftovers(
        self, service: LocalCoreService
    ) -> None:
        receipt = service.stop(timeout_s=1.0)
        self.assertEqual(
            (receipt.status, receipt.code), ("ok", "CLOSED")
        )
        self.assertEqual(receipt.active_connections, 0)
        self.assertEqual(receipt.lingering_threads, 0)
        self.assertFalse(os.path.exists(service.socket_path))

    # ------------------------------------------------------------------
    # Tests
    # ------------------------------------------------------------------

    def test_identity_mapping_is_stable_and_scope_separated(self) -> None:
        first = derive_core_request_id("scope-a", "op-1", "call-1")
        second = derive_core_request_id("scope-a", "op-1", "call-1")
        self.assertEqual(first, second)
        self.assertTrue(valid_request_id(first))
        self.assertEqual(len(first), 68)
        variants = {
            derive_core_request_id("scope-a", "op-2", "call-1"),
            derive_core_request_id("scope-a", "op-1", "call-2"),
            derive_core_request_id("scope-b", "op-1", "call-1"),
            derive_core_request_id("scope-a", "op:1", "call-1"),
            derive_core_request_id("scope-a", "op-1", "call:1"),
        }
        self.assertEqual(len(variants), 5)
        self.assertNotIn(first, variants)
        for args in (
            ("bad scope", "op-1", "call-1"),
            ("scope-a", "", "call-1"),
            ("scope-a", "op-1", "bad/call"),
            ("scope-a", 1, "call-1"),
        ):
            with self.assertRaises(ValueError):
                derive_core_request_id(*args)  # type: ignore[arg-type]

        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments.get("value", 0)))
            return {"value": arguments.get("value", 0), "n": len(calls)}

        runtime = self._make_runtime(
            [
                ToolSpec(
                    "core.echo",
                    "Echo",
                    {"value": ParamSpec("integer", required=False)},
                    frozenset({"core.run"}),
                    handler,
                )
            ]
        )
        manager = self._make_manager(runtime)
        contract = CoreToolContract(runtime, manager)
        binding_a = CoreHostBinding("scope-a", AUTH)
        binding_b = CoreHostBinding("scope-b", AUTH)
        submitted_a = self._call(
            contract,
            binding_a,
            "submit_task",
            message_id="m-a",
            operation="op-1",
            tool_call_id="call-1",
            tool_id="core.echo",
            arguments={"value": 1},
        )
        submitted_b = self._call(
            contract,
            binding_b,
            "submit_task",
            message_id="m-b",
            operation="op-1",
            tool_call_id="call-1",
            tool_id="core.echo",
            arguments={"value": 2},
        )
        self.assertTrue(submitted_a["ok"])
        self.assertTrue(submitted_b["ok"])
        self.assertTrue(submitted_a["result"]["accepted"])
        self.assertTrue(submitted_b["result"]["accepted"])
        request_a = derive_core_request_id("scope-a", "op-1", "call-1")
        request_b = derive_core_request_id("scope-b", "op-1", "call-1")
        self.assertNotEqual(request_a, request_b)
        done_a = self._wait_contract_view(
            manager, request_a, "core.echo", AUTH
        )
        done_b = self._wait_contract_view(
            manager, request_b, "core.echo", AUTH
        )
        self.assertEqual((done_a.code, done_a.receipt.result["value"]), ("OK", 1))
        self.assertEqual((done_b.code, done_b.receipt.result["value"]), ("OK", 2))
        self.assertEqual(sorted(calls), [1, 2])

        for binding, message_id, value, request_id in (
            (binding_a, "m-q-a1", 1, request_a),
            (binding_a, "m-q-a2", 1, request_a),
            (binding_b, "m-q-b1", 2, request_b),
        ):
            queried = self._call(
                contract,
                binding,
                "query_task",
                message_id=message_id,
                operation="op-1",
                tool_call_id="call-1",
            )
            self.assertTrue(queried["ok"])
            self.assertEqual(queried["message_id"], message_id)
            self.assertEqual(queried["operation"], "op-1")
            self.assertEqual(queried["tool_call_id"], "call-1")
            self.assertEqual(queried["result"]["evidence"], "process")
            self.assertEqual(
                queried["result"]["receipt"]["result"]["value"], value
            )
            serialized = json.dumps(queried)
            self.assertNotIn("request_id", serialized)
            self.assertNotIn(request_id, serialized)
        self.assertEqual(sorted(calls), [1, 2])

    def test_protocol_validation_forged_fields_and_catalog_permissions(
        self,
    ) -> None:
        calls: list[str] = []

        def secret_handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append("secret")
            return {"ok": True}

        def public_handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append("public")
            return {"ok": True}

        runtime = self._make_runtime(
            [
                ToolSpec(
                    "core.secret",
                    "Secret",
                    {},
                    frozenset({"core.run"}),
                    secret_handler,
                ),
                ToolSpec(
                    "core.public",
                    "Public",
                    {},
                    frozenset(),
                    public_handler,
                ),
            ]
        )
        manager = self._make_manager(runtime)
        contract = CoreToolContract(
            runtime, manager, max_message_bytes=2048, max_depth=8
        )
        binding = CoreHostBinding("scope-val", AUTH)
        no_auth_binding = CoreHostBinding(
            "scope-val", Authorization(frozenset())
        )

        public_list = self._call(
            contract, no_auth_binding, "list_tools", message_id="m-list-pub"
        )
        self.assertTrue(public_list["ok"])
        self.assertEqual(
            [item["tool_id"] for item in public_list["result"]],
            ["core.public"],
        )
        full_list = self._call(
            contract, binding, "list_tools", message_id="m-list-all"
        )
        self.assertEqual(
            [item["tool_id"] for item in full_list["result"]],
            ["core.public", "core.secret"],
        )
        denied_submit = self._call(
            contract,
            no_auth_binding,
            "submit_task",
            message_id="m-deny-submit",
            operation="op-denied",
            tool_call_id="call-denied",
            tool_id="core.secret",
            arguments={},
        )
        self.assertTrue(denied_submit["ok"])
        self.assertFalse(denied_submit["result"]["accepted"])
        self.assertEqual(
            (
                denied_submit["result"]["state"],
                denied_submit["result"]["code"],
                denied_submit["result"]["evidence"],
            ),
            ("rejected", "PERMISSION_DENIED", "none"),
        )
        denied_query = self._call(
            contract,
            binding,
            "query_task",
            message_id="m-query-denied",
            operation="op-denied",
            tool_call_id="call-denied",
        )
        self.assertEqual(
            (denied_query["result"]["state"], denied_query["result"]["evidence"]),
            ("not_found", "none"),
        )
        self.assertEqual(calls, [])

        forged_fields = (
            "authorization",
            "permissions",
            "scope",
            "request_id",
            "plugin_id",
            "module",
            "path",
            "command",
            "grant_id",
            "timeout_s",
        )
        for index, forged in enumerate(forged_fields):
            payload = self._request(
                "submit_task",
                message_id=f"m-forge-{index}",
                operation="op-forge",
                tool_call_id="call-forge",
                tool_id="core.secret",
                arguments={},
            )
            payload[forged] = "SYNTHETIC_FORGED_SECRET_VALUE"
            response = contract.handle(payload, binding)
            self.assertFalse(response["ok"], msg=forged)
            self.assertEqual(
                response["error"]["code"], "UNKNOWN_FIELD", msg=forged
            )
            self.assertEqual(
                response["error"]["message"],
                "Message contains unsupported fields.",
            )
            self.assertEqual(
                response["message_id"], f"m-forge-{index}"
            )
            self.assertEqual(response["operation"], "op-forge")
            self.assertEqual(response["tool_call_id"], "call-forge")
            self.assertNotIn(
                "SYNTHETIC_FORGED_SECRET_VALUE", json.dumps(response)
            )
            self.assertIsNone(response["result"])

        invalid_cases: list[tuple[Any, str]] = [
            ([], "INVALID_MESSAGE"),
            ({"message_id": "m1", "method": "list_tools"}, "INVALID_MESSAGE"),
            ({"version": True, "message_id": "m1", "method": "list_tools"}, "INVALID_MESSAGE"),
            ({"version": "1", "message_id": "m1", "method": "list_tools"}, "INVALID_MESSAGE"),
            ({"version": 2, "message_id": "m1", "method": "list_tools"}, "UNSUPPORTED_VERSION"),
            ({"version": 1, "message_id": "m1"}, "INVALID_MESSAGE"),
            ({"version": 1, "message_id": "m1", "method": 1}, "INVALID_MESSAGE"),
            ({"version": 1, "message_id": "m1", "method": "admin"}, "UNSUPPORTED_METHOD"),
            ({"version": 1, "message_id": "bad id", "method": "list_tools"}, "INVALID_MESSAGE"),
            ({"version": 1, "message_id": "m1", "method": "list_tools", "operation": "op-1"}, "UNKNOWN_FIELD"),
            (self._request("query_task", operation="bad op", tool_call_id="call-1"), "INVALID_MESSAGE"),
            (self._request("query_task", operation="op-1", tool_call_id="bad/call"), "INVALID_MESSAGE"),
            (self._request("submit_task", operation="op-1", tool_call_id="call-1", tool_id="a/b", arguments={}), "INVALID_MESSAGE"),
            (self._request("submit_task", operation="op-1", tool_call_id="call-1", tool_id="core.secret", arguments=[]), "INVALID_MESSAGE"),
            (self._request("query_task", operation="op-1", tool_call_id="call-1", arguments={}), "UNKNOWN_FIELD"),
        ]
        for index, (payload, expected_code) in enumerate(invalid_cases):
            response = contract.handle(payload, binding)
            self.assertFalse(response["ok"], msg=(index, expected_code))
            self.assertEqual(
                response["error"]["code"], expected_code, msg=index
            )
            self.assertIsNone(response["result"])
            self.assertEqual(response["version"], 1)
            self.assertEqual(set(response), {
                "version",
                "ok",
                "message_id",
                "method",
                "operation",
                "tool_call_id",
                "result",
                "error",
            })

        strict_cases = [
            (b'{"version":1,"version":1,"message_id":"m1","method":"list_tools"}', "DUPLICATE_KEY"),
            (b"{", "MALFORMED_JSON"),
            (b'{"version":1,"message_id":"m1","method":"list_tools","x":NaN}', "NON_FINITE_NUMBER"),
            (b"\xff\xfe", "INVALID_ENCODING"),
            (json.dumps({"version": 1, "message_id": "m1", "method": "list_tools", "x": "X" * 3000}).encode(), "MESSAGE_TOO_LARGE"),
        ]
        depth: Any = "leaf"
        for _ in range(12):
            depth = {"x": depth}
        strict_cases.append(
            (
                json.dumps(
                    {
                        "version": 1,
                        "message_id": "m1",
                        "method": "list_tools",
                        "x": depth,
                    }
                ).encode(),
                "MESSAGE_TOO_DEEP",
            )
        )
        for raw, expected_code in strict_cases:
            response = contract.handle_json(raw, binding)
            self.assertFalse(response["ok"])
            self.assertEqual(response["error"]["code"], expected_code)
            self.assertIsNone(response["result"])

        self.assertEqual(calls, [])
        query = self._call(
            contract,
            binding,
            "query_task",
            message_id="m-after-invalid",
            operation="op-forge",
            tool_call_id="call-forge",
        )
        self.assertEqual(
            (query["result"]["state"], query["result"]["evidence"]),
            ("not_found", "none"),
        )

    def test_task_lifecycle_cancel_conflict_and_process_evidence(self) -> None:
        counts: dict[str, int] = {
            "echo": 0,
            "slow": 0,
            "fail": 0,
        }
        slow_started = threading.Event()
        slow_cancelled = threading.Event()

        def echo(arguments: dict[str, Any], context: Any) -> Any:
            counts["echo"] += 1
            return {"value": arguments.get("value", 0)}

        def slow(arguments: dict[str, Any], context: Any) -> Any:
            counts["slow"] += 1
            slow_started.set()
            if context.cancellation.wait(5.0):
                slow_cancelled.set()
                return {"cancelled": True}
            return {"finished": True}

        def fail(arguments: dict[str, Any], context: Any) -> Any:
            counts["fail"] += 1
            raise RuntimeError("SYNTHETIC_HANDLER_SECRET")

        runtime = self._make_runtime(
            [
                ToolSpec(
                    "core.echo",
                    "Echo",
                    {"value": ParamSpec("integer", required=False)},
                    frozenset({"core.run"}),
                    echo,
                ),
                ToolSpec(
                    "core.slow",
                    "Slow",
                    {"value": ParamSpec("integer", required=False)},
                    frozenset({"core.run"}),
                    slow,
                ),
                ToolSpec(
                    "core.fail",
                    "Fail",
                    {},
                    frozenset({"core.run"}),
                    fail,
                ),
            ]
        )
        manager = self._make_manager(runtime)
        contract = CoreToolContract(runtime, manager)
        binding = CoreHostBinding("scope-life", AUTH)

        def submit_and_wait(
            operation: str,
            tool_call_id: str,
            tool_id: str,
            arguments: dict[str, Any],
        ) -> dict[str, Any]:
            submitted = self._call(
                contract,
                binding,
                "submit_task",
                message_id=f"m-sub-{tool_call_id}",
                operation=operation,
                tool_call_id=tool_call_id,
                tool_id=tool_id,
                arguments=arguments,
            )
            self.assertTrue(submitted["ok"])
            self.assertTrue(submitted["result"]["accepted"])
            self.assertEqual(submitted["result"]["evidence"], "process")
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                queried = self._call(
                    contract,
                    binding,
                    "query_task",
                    message_id=f"m-q-{time.monotonic_ns()}",
                    operation=operation,
                    tool_call_id=tool_call_id,
                )
                if queried["result"]["state"] == "terminal":
                    return queried
                time.sleep(0.01)
            raise AssertionError("task did not become terminal")

        echoed = submit_and_wait(
            "op-echo", "call-echo", "core.echo", {"value": 5}
        )
        self.assertEqual(
            (
                echoed["result"]["status"],
                echoed["result"]["code"],
                echoed["result"]["evidence"],
                echoed["result"]["receipt"]["result"],
            ),
            ("ok", "OK", "process", {"value": 5}),
        )
        serialized = json.dumps(echoed)
        self.assertNotIn("request_id", serialized)
        self.assertEqual(
            self._call(
                contract,
                binding,
                "submit_task",
                message_id="m-dup",
                operation="op-echo",
                tool_call_id="call-echo",
                tool_id="core.echo",
                arguments={"value": 5},
            )["result"]["duplicate"],
            True,
        )
        self.assertEqual(counts["echo"], 1)
        for different_tool, different_arguments in (
            ("core.echo", {"value": 6}),
            ("core.slow", {"value": 5}),
        ):
            conflicted = self._call(
                contract,
                binding,
                "submit_task",
                message_id=f"m-conflict-{time.monotonic_ns()}",
                operation="op-echo",
                tool_call_id="call-echo",
                tool_id=different_tool,
                arguments=different_arguments,
            )
            self.assertTrue(conflicted["ok"])
            self.assertFalse(conflicted["result"]["accepted"])
            self.assertEqual(conflicted["result"]["state"], "rejected")
            self.assertEqual(conflicted["result"]["code"], "REQUEST_CONFLICT")
            self.assertEqual(conflicted["result"]["evidence"], "none")
        self.assertEqual(counts["echo"], 1)

        slow_submit = self._call(
            contract,
            binding,
            "submit_task",
            message_id="m-slow-sub",
            operation="op-slow",
            tool_call_id="call-slow",
            tool_id="core.slow",
            arguments={"value": 1},
        )
        self.assertTrue(slow_submit["result"]["accepted"])
        self.assertTrue(slow_started.wait(2.0))
        running = self._call(
            contract,
            binding,
            "query_task",
            message_id="m-slow-q",
            operation="op-slow",
            tool_call_id="call-slow",
        )
        self.assertIn(running["result"]["state"], ("running", "queued"))
        cancel = self._call(
            contract,
            binding,
            "cancel_task",
            message_id="m-slow-cancel",
            operation="op-slow",
            tool_call_id="call-slow",
        )
        self.assertTrue(cancel["ok"])
        self.assertTrue(
            cancel["result"]["cancel_requested"]
            or cancel["result"]["state"] == "terminal"
        )
        self.assertTrue(slow_cancelled.wait(2.0))
        deadline = time.monotonic() + 3.0
        cancelled: dict[str, Any] = {}
        while time.monotonic() < deadline:
            cancelled = self._call(
                contract,
                binding,
                "query_task",
                message_id=f"m-slow-q2-{time.monotonic_ns()}",
                operation="op-slow",
                tool_call_id="call-slow",
            )
            if cancelled["result"]["state"] == "terminal":
                break
            time.sleep(0.01)
        self.assertEqual(
            (
                cancelled["result"]["status"],
                cancelled["result"]["code"],
                cancelled["result"]["evidence"],
            ),
            ("cancelled", "CANCELLED", "process"),
        )
        self.assertIsNone(cancelled["result"]["receipt"]["result"])
        self.assertEqual(counts["slow"], 1)

        failed = submit_and_wait(
            "op-fail", "call-fail", "core.fail", {}
        )
        self.assertEqual(
            (failed["result"]["status"], failed["result"]["code"]),
            ("failed", "TOOL_FAILED"),
        )
        self.assertIsNone(failed["result"]["receipt"]["result"])
        self.assertNotIn("SYNTHETIC_HANDLER_SECRET", json.dumps(failed))
        self.assertEqual(counts["fail"], 1)

        unknown_cancel = self._call(
            contract,
            binding,
            "cancel_task",
            message_id="m-cancel-missing",
            operation="op-missing",
            tool_call_id="call-missing",
        )
        self.assertEqual(
            (
                unknown_cancel["result"]["state"],
                unknown_cancel["result"]["code"],
                unknown_cancel["result"]["evidence"],
            ),
            ("not_found", "REQUEST_NOT_FOUND", "none"),
        )
        terminal_cancel = self._call(
            contract,
            binding,
            "cancel_task",
            message_id="m-cancel-done",
            operation="op-echo",
            tool_call_id="call-echo",
        )
        self.assertEqual(
            (
                terminal_cancel["result"]["state"],
                terminal_cancel["result"]["code"],
                terminal_cancel["result"]["evidence"],
            ),
            ("terminal", "OK", "process"),
        )
        self.assertEqual(counts["echo"], 1)

    def test_cross_process_ipc_and_reconnect_with_process_backend(
        self,
    ) -> None:
        trace = self.tmp / "proc-trace.log"
        executor = ProcessExecutor(
            max_processes=1,
            max_input_bytes=4096,
            max_output_bytes=4096,
            max_stderr_bytes=512,
            terminate_grace_s=0.05,
            close_timeout_s=1.0,
        )
        self.addCleanup(lambda: executor.close(timeout_s=1.0))
        handler = executor.bind_plugin(
            ProcessPluginSpec(
                "core-process",
                "process_synthetic_plugin",
                "handler",
                (str(TESTS_DIR),),
            )
        )
        runtime = self._make_runtime(
            [
                ToolSpec(
                    "core.child.echo",
                    "Process echo",
                    TOOL_PARAMS,
                    frozenset({"core.run"}),
                    handler,
                )
            ]
        )
        manager = self._make_manager(runtime, max_concurrency=1)
        binding = CoreHostBinding("scope-child", AUTH)
        service = self._new_service(
            runtime, manager, binding, max_frame_bytes=65536
        )
        arguments = {
            "mode": "clean",
            "value": 13,
            "trace_path": str(trace),
        }
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error::ResourceWarning",
                str(TESTS_DIR / "core_ipc_worker.py"),
                "echo",
                service.socket_path,
                "core.child.echo",
                "op-child",
                "call-1",
                json.dumps(arguments),
                "65536",
            ],
            capture_output=True,
            text=True,
            timeout=10.0,
            env=env,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, msg=completed.stderr)
        payload = json.loads(completed.stdout)
        self.assertTrue(payload["listed"]["ok"])
        self.assertIn(
            "core.child.echo",
            [item["tool_id"] for item in payload["listed"]["result"]],
        )
        self.assertTrue(payload["submitted"]["ok"])
        self.assertTrue(payload["submitted"]["result"]["accepted"])
        last = payload["queries"][-1]
        self.assertEqual(
            (
                last["result"]["state"],
                last["result"]["status"],
                last["result"]["code"],
                last["result"]["evidence"],
            ),
            ("terminal", "ok", "OK", "process"),
        )
        self.assertEqual(
            last["result"]["receipt"]["result"],
            {"value": 13, "mode": "clean"},
        )
        after = payload["after"]
        self.assertTrue(after["ok"])
        self.assertNotEqual(after["message_id"], last["message_id"])
        self.assertEqual(
            after["result"]["receipt"], last["result"]["receipt"]
        )
        self.assertEqual(
            after["result"]["receipt"]["result"],
            {"value": 13, "mode": "clean"},
        )
        serialized = json.dumps(payload)
        self.assertNotIn("request_id", serialized)
        self.assertNotIn(
            derive_core_request_id("scope-child", "op-child", "call-1"),
            serialized,
        )
        lines = trace.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        pid = int(lines[0].split(" ", 1)[0])
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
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
        self._assert_closed_no_leftovers(service)
        self.assertEqual(
            manager.shutdown(timeout_s=1.0).code, "SHUTDOWN_COMPLETE"
        )

    def test_frame_faults_bounds_connection_limit_and_cleanup(self) -> None:
        runtime = self._make_runtime(
            [
                ToolSpec(
                    "core.echo",
                    "Echo",
                    {},
                    frozenset({"core.run"}),
                    lambda arguments, context: {"ok": True},
                ),
                ToolSpec(
                    "core.big",
                    "Big",
                    {},
                    frozenset({"core.run"}),
                    lambda arguments, context: {"blob": "B" * 3000},
                ),
            ]
        )
        manager = self._make_manager(runtime)
        binding = CoreHostBinding("scope-frame", AUTH)
        service = self._new_service(
            runtime,
            manager,
            binding,
            max_frame_bytes=1024,
            max_depth=6,
            frame_timeout_s=0.2,
            io_timeout_s=0.3,
        )

        sock = self._raw_connect(service)
        duplicate_body = (
            b'{"version":1,"message_id":"m-dup","method":"list_tools",'
            b'"method":"list_tools"}'
        )
        self._send_raw(sock, duplicate_body)
        duplicate = self._recv_raw(sock, max_frame_bytes=1024, max_depth=6)
        self.assertEqual(
            (duplicate["ok"], duplicate["error"]["code"]),
            (False, "DUPLICATE_KEY"),
        )
        self.assertIsNone(duplicate["message_id"])

        valid_body = local_ipc.encode_json_payload(
            self._request("list_tools", message_id="m-valid"),
            max_bytes=1024,
        )
        self._send_raw(sock, valid_body)
        valid = self._recv_raw(sock, max_frame_bytes=1024, max_depth=6)
        self.assertTrue(valid["ok"])
        self.assertEqual(valid["message_id"], "m-valid")

        for raw, expected in (
            (b"{", "MALFORMED_JSON"),
            (
                b'{"version":1,"message_id":"m1","method":"list_tools","x":NaN}',
                "NON_FINITE_NUMBER",
            ),
            (b"\xff\xfe", "INVALID_ENCODING"),
        ):
            self._send_raw(sock, raw)
            error = self._recv_raw(sock, max_frame_bytes=1024, max_depth=6)
            self.assertEqual(
                (error["ok"], error["error"]["code"]),
                (False, expected),
            )

        deep: Any = "leaf"
        for _ in range(8):
            deep = {"x": deep}
        self._send_raw(
            sock,
            json.dumps(
                self._request("list_tools", message_id="m-deep", x=deep)
            ).encode(),
        )
        deep_error = self._recv_raw(
            sock, max_frame_bytes=1024, max_depth=6
        )
        self.assertEqual(deep_error["error"]["code"], "MESSAGE_TOO_DEEP")
        self._send_raw(sock, valid_body)
        self.assertTrue(
            self._recv_raw(sock, max_frame_bytes=1024, max_depth=6)["ok"]
        )
        sock.close()

        oversized_sock = self._raw_connect(service)
        oversized_sock.settimeout(1.0)
        oversized_sock.sendall(struct.pack("!I", 1025))
        oversized = self._recv_raw(
            oversized_sock, max_frame_bytes=1024, max_depth=6
        )
        self.assertEqual(oversized["error"]["code"], "FRAME_TOO_LARGE")
        with self.assertRaises(IpcError):
            self._recv_raw(
                oversized_sock,
                max_frame_bytes=1024,
                max_depth=6,
                timeout_s=0.5,
            )
        oversized_sock.close()

        half_sock = self._raw_connect(service)
        half_sock.settimeout(1.0)
        started = time.monotonic()
        half_sock.sendall(struct.pack("!I", 100) + b"x")
        half = self._recv_raw(
            half_sock,
            max_frame_bytes=1024,
            max_depth=6,
            timeout_s=1.0,
        )
        elapsed = time.monotonic() - started
        self.assertEqual(half["error"]["code"], "FRAME_TIMEOUT")
        self.assertLess(elapsed, 1.0)
        with self.assertRaises(IpcError):
            self._recv_raw(
                half_sock,
                max_frame_bytes=1024,
                max_depth=6,
                timeout_s=0.5,
            )
        half_sock.close()

        zero_sock = self._raw_connect(service)
        zero_sock.settimeout(1.0)
        zero_sock.sendall(struct.pack("!I", 0))
        zero = self._recv_raw(
            zero_sock, max_frame_bytes=1024, max_depth=6
        )
        self.assertEqual(zero["error"]["code"], "FRAME_INVALID")
        zero_sock.close()

        abrupt = local_ipc.connect_unix_socket(
            service.socket_path, timeout_s=1.0
        )
        abrupt.sendall(struct.pack("!I", 100) + b"x")
        abrupt.close()
        time.sleep(0.05)

        core = self._core(service, max_frame_bytes=1024)
        submitted = core.submit_task("op-big", "call-big", "core.big", {})
        self.assertTrue(submitted["result"]["accepted"])
        wait_deadline = time.monotonic() + 3.0
        while time.monotonic() < wait_deadline:
            queried = core.query_task("op-big", "call-big")
            if not queried["ok"]:
                break
            if queried["result"]["state"] == "terminal":
                # The successful response for this task is too large; the
                # next query receives a bounded RESPONSE_TOO_LARGE envelope.
                queried = core.query_task("op-big", "call-big")
                break
            time.sleep(0.01)
        self.assertFalse(queried["ok"])
        self.assertEqual(
            queried["error"]["code"], "RESPONSE_TOO_LARGE"
        )
        self.assertTrue(valid_request_id(queried["message_id"]))
        self.assertEqual(
            core.list_tools()["result"][0]["tool_id"], "core.big"
        )
        core.close()

        idle = self._raw_connect(service)
        idle.sendall(b"")  # active connection still open at shutdown
        self._assert_closed_no_leftovers(service)
        idle.close()

        occupied = self.tmp / "occupied-path"
        occupied.write_text("keep", encoding="utf-8")
        protected = LocalCoreService(
            str(occupied), runtime, manager, binding
        )
        with self.assertRaises(FileExistsError):
            protected.start()
        protected_stop = protected.stop(timeout_s=0.5)
        self.assertEqual(protected_stop.code, "CLOSED")
        self.assertEqual(
            occupied.read_text(encoding="utf-8"), "keep"
        )

        limited = self._new_service(
            runtime,
            manager,
            binding,
            max_connections=1,
            frame_timeout_s=1.0,
            io_timeout_s=0.5,
        )
        first = self._raw_connect(limited)
        time.sleep(0.05)
        second = self._raw_connect(limited)
        busy = self._recv_raw(
            second, max_frame_bytes=65536, timeout_s=1.0
        )
        self.assertEqual(
            (busy["ok"], busy["error"]["code"]), (False, "SERVER_BUSY")
        )
        second.close()
        first.close()
        time.sleep(0.1)
        third = self._raw_connect(limited)
        self._send_raw(
            third,
            local_ipc.encode_json_payload(
                self._request("list_tools", message_id="m-after-busy"),
                max_bytes=65536,
            ),
        )
        after_busy = self._recv_raw(third, max_frame_bytes=65536)
        self.assertTrue(after_busy["ok"])
        third.close()
        self._assert_closed_no_leftovers(limited)
        repeated = limited.stop(timeout_s=0.5)
        self.assertEqual(
            (repeated.status, repeated.code), ("ok", "CLOSED")
        )
        with self.assertRaises(RuntimeError):
            limited.start()

    def test_multi_connection_contention_and_lost_reply_no_retry(
        self,
    ) -> None:
        count_file = self.tmp / "race-count.log"

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            self._append_count(count_file)
            time.sleep(0.05)
            return {"value": arguments.get("value", 0)}

        runtime = self._make_runtime(
            [
                ToolSpec(
                    "core.race",
                    "Race",
                    {"value": ParamSpec("integer", required=False)},
                    frozenset({"core.run"}),
                    handler,
                )
            ]
        )
        manager = self._make_manager(runtime, max_concurrency=4)
        binding = CoreHostBinding("scope-race", AUTH)
        service = self._new_service(runtime, manager, binding)

        barrier = threading.Barrier(2)
        responses: dict[str, dict[str, Any]] = {}
        errors: list[BaseException] = []

        def racer(label: str, value: int) -> None:
            client = local_ipc.JsonFrameClient(
                service.socket_path,
                max_frame_bytes=65536,
                request_timeout_s=2.0,
            )
            try:
                payload = self._request(
                    "submit_task",
                    message_id=f"m-race-{label}",
                    operation="op-race",
                    tool_call_id="call-race",
                    tool_id="core.race",
                    arguments={"value": value},
                )
                barrier.wait(timeout=2.0)
                responses[label] = client.request(payload)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)
            finally:
                client.close()

        threads = [
            threading.Thread(target=racer, args=("a", 1)),
            threading.Thread(target=racer, args=("b", 2)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(3.0)
            self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(set(responses), {"a", "b"})
        accepted = [
            label
            for label, response in responses.items()
            if response.get("ok")
            and response.get("result", {}).get("accepted") is True
        ]
        rejected = [
            label
            for label, response in responses.items()
            if response.get("ok")
            and response.get("result", {}).get("accepted") is False
        ]
        self.assertEqual(len(accepted), 1)
        self.assertEqual(len(rejected), 1)
        loser = responses[rejected[0]]
        self.assertEqual(loser["result"]["state"], "rejected")
        self.assertEqual(loser["result"]["code"], "REQUEST_CONFLICT")
        self.assertEqual(loser["result"]["evidence"], "none")
        self.assertIsNone(loser["result"]["receipt"])
        winner_value = 1 if accepted[0] == "a" else 2

        core = self._core(service)
        won = self._wait_task_view(core, "op-race", "call-race")
        self.assertEqual(
            (
                won["result"]["state"],
                won["result"]["code"],
                won["result"]["receipt"]["result"],
                won["result"]["evidence"],
            ),
            (
                "terminal",
                "OK",
                {"value": winner_value},
                "process",
            ),
        )
        self.assertEqual(self._count_lines(count_file), 1)
        duplicate = core.submit_task(
            "op-race", "call-race", "core.race", {"value": winner_value}
        )
        self.assertTrue(duplicate["result"]["duplicate"])
        time.sleep(0.05)
        self.assertEqual(self._count_lines(count_file), 1)

        lost_sock = local_ipc.connect_unix_socket(
            service.socket_path, timeout_s=1.0
        )
        lost_frame = local_ipc.encode_json_payload(
            self._request(
                "submit_task",
                message_id="m-lost",
                operation="op-lost",
                tool_call_id="call-lost",
                tool_id="core.race",
                arguments={"value": 7},
            ),
            max_bytes=65536,
        )
        local_ipc.send_frame(lost_sock, lost_frame, timeout_s=1.0)
        lost_sock.close()
        deadline = time.monotonic() + 3.0
        while (
            self._count_lines(count_file) < 2
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        self.assertEqual(self._count_lines(count_file), 2)
        lost = self._wait_task_view(core, "op-lost", "call-lost")
        self.assertEqual(
            (
                lost["result"]["state"],
                lost["result"]["code"],
                lost["result"]["receipt"]["result"],
                lost["result"]["evidence"],
            ),
            ("terminal", "OK", {"value": 7}, "process"),
        )
        core.close()
        core.reconnect()
        requery = core.query_task("op-lost", "call-lost")
        self.assertNotEqual(requery["message_id"], lost["message_id"])
        self.assertEqual(requery["result"]["receipt"], lost["result"]["receipt"])
        time.sleep(0.05)
        self.assertEqual(self._count_lines(count_file), 2)
        core.close()
        self._assert_closed_no_leftovers(service)

    def test_idle_connection_total_timeout_and_readonly_requery_no_replay(
        self,
    ) -> None:
        count_file = self.tmp / "idle-count.log"

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            self._append_count(count_file)
            return {"value": arguments.get("value", 0)}

        runtime = self._make_runtime(
            [
                ToolSpec(
                    "core.idle",
                    "Idle",
                    {"value": ParamSpec("integer", required=False)},
                    frozenset({"core.run"}),
                    handler,
                )
            ]
        )
        manager = self._make_manager(runtime, max_concurrency=1)
        binding = CoreHostBinding("scope-idle", AUTH)
        frame_timeout = 0.25
        service = self._new_service(
            runtime,
            manager,
            binding,
            frame_timeout_s=frame_timeout,
            io_timeout_s=0.5,
        )

        raw = self._raw_connect(service)

        def exchange(
            message_id: str, method: str, **fields: Any
        ) -> dict[str, Any]:
            payload = self._request(
                method, message_id=message_id, **fields
            )
            body = local_ipc.encode_json_payload(
                payload, max_bytes=65536
            )
            local_ipc.send_frame(raw, body, timeout_s=1.0)
            response = self._recv_raw(
                raw, timeout_s=1.0, max_depth=32
            )
            self.assertEqual(
                response.get("message_id"), message_id
            )
            return response

        submitted = exchange(
            "m-idle-submit",
            "submit_task",
            operation="op-idle",
            tool_call_id="call-idle",
            tool_id="core.idle",
            arguments={"value": 9},
        )
        self.assertTrue(submitted["ok"])
        self.assertTrue(submitted["result"]["accepted"])

        final_view: dict[str, Any] | None = None
        deadline = time.monotonic() + 3.0
        query_index = 0
        while time.monotonic() < deadline:
            query_index += 1
            queried = exchange(
                f"m-idle-query-{query_index}",
                "query_task",
                operation="op-idle",
                tool_call_id="call-idle",
            )
            self.assertTrue(queried["ok"])
            view = queried["result"]
            if view.get("state") == "terminal":
                final_view = view
                break
            time.sleep(0.01)
        self.assertIsNotNone(final_view)
        assert final_view is not None
        self.assertEqual(
            (
                final_view["state"],
                final_view["status"],
                final_view["code"],
                final_view["receipt"]["result"],
            ),
            ("terminal", "ok", "OK", {"value": 9}),
        )
        self.assertEqual(self._count_lines(count_file), 1)

        confirm = exchange(
            "m-idle-confirm",
            "query_task",
            operation="op-idle",
            tool_call_id="call-idle",
        )
        self.assertTrue(confirm["ok"])
        self.assertEqual(
            confirm["result"]["receipt"],
            final_view["receipt"],
        )

        # An idle connection's next-frame total deadline is bounded by
        # frame_timeout_s: the server sends FRAME_TIMEOUT and closes it.
        idle_started = time.monotonic()
        idle_error = self._recv_raw(
            raw,
            timeout_s=frame_timeout + 0.75,
            max_depth=32,
        )
        idle_elapsed = time.monotonic() - idle_started
        self.assertEqual(
            (idle_error.get("ok"), idle_error["error"]["code"]),
            (False, "FRAME_TIMEOUT"),
        )
        self.assertLess(idle_elapsed, frame_timeout + 0.6)
        with self.assertRaises(IpcError) as closed_ctx:
            self._recv_raw(
                raw, timeout_s=0.5, max_depth=32
            )
        self.assertIn(
            closed_ctx.exception.code,
            ("CONNECTION_CLOSED", "FRAME_INVALID"),
        )
        raw.close()

        # Explicit new connection + read-only query with the same identity.
        core = self._core(service)
        requery = core.query_task("op-idle", "call-idle")
        self.assertTrue(requery["ok"])
        self.assertEqual(
            (
                requery["result"]["state"],
                requery["result"]["receipt"],
            ),
            ("terminal", final_view["receipt"]),
        )
        second = core.query_task("op-idle", "call-idle")
        self.assertTrue(second["ok"])
        self.assertEqual(
            second["result"]["receipt"],
            requery["result"]["receipt"],
        )
        self.assertNotEqual(
            requery["message_id"], second["message_id"]
        )
        self.assertEqual(self._count_lines(count_file), 1)

        # A client request after an idle timeout fails without automatic
        # replay; explicit reconnect + read-only query recovers the same
        # receipt and the handler still ran exactly once.
        time.sleep(frame_timeout + 0.15)
        with self.assertRaises(IpcError) as idle_ctx:
            core.query_task("op-idle", "call-idle")
        self.assertIn(
            idle_ctx.exception.code,
            ("FRAME_TIMEOUT", "CONNECTION_CLOSED", "REQUEST_TIMEOUT"),
        )
        self.assertEqual(self._count_lines(count_file), 1)
        core.reconnect()
        recovered = core.query_task("op-idle", "call-idle")
        self.assertTrue(recovered["ok"])
        self.assertEqual(
            recovered["result"]["receipt"],
            final_view["receipt"],
        )
        time.sleep(0.05)
        self.assertEqual(self._count_lines(count_file), 1)
        core.close()
        self._assert_closed_no_leftovers(service)

    def test_sqlite_restart_summary_unknown_no_replay_and_scope_boundary(
        self,
    ) -> None:
        db = self.tmp / "core-persist.sqlite3"
        count1 = self.tmp / "phase1.log"
        count2 = self.tmp / "phase2.log"

        def make_handler(log: Path) -> Any:
            def handler(arguments: dict[str, Any], context: Any) -> Any:
                mode = arguments.get("mode", "normal")
                self._append_count(log, mode + "\n")
                if mode == "unknown":
                    raise ToolExecutionError("OUTCOME_UNKNOWN")
                return {"value": arguments.get("value", 0)}

            return handler

        tool_spec = lambda handler: ToolSpec(  # noqa: E731
            "core.count",
            "Count",
            {
                "mode": ParamSpec("string", required=False),
                "value": ParamSpec("integer", required=False),
            },
            frozenset({"core.run"}),
            handler,
        )
        runtime1 = self._make_runtime(
            [tool_spec(make_handler(count1))],
            store=SqliteStore(db),
        )
        manager1 = self._make_manager(runtime1)
        binding = CoreHostBinding("scope-persist", AUTH)
        service1 = self._new_service(runtime1, manager1, binding)
        core1 = self._core(service1)
        for operation, call, value in (
            ("op-p1", "call-1", 1),
            ("op-p1", "call-2", 2),
        ):
            submitted = core1.submit_task(
                operation,
                call,
                "core.count",
                {"mode": "normal", "value": value},
            )
            self.assertTrue(submitted["result"]["accepted"])
            done = self._wait_task_view(core1, operation, call)
            self.assertEqual(
                (
                    done["result"]["state"],
                    done["result"]["code"],
                    done["result"]["receipt"]["result"],
                ),
                ("terminal", "OK", {"value": value}),
            )
        unknown_submit = core1.submit_task(
            "op-p1",
            "call-unknown",
            "core.count",
            {"mode": "unknown", "value": 3},
        )
        self.assertTrue(unknown_submit["result"]["accepted"])
        unknown1 = self._wait_task_view(
            core1, "op-p1", "call-unknown"
        )
        self.assertEqual(
            (
                unknown1["result"]["code"],
                unknown1["result"]["evidence"],
            ),
            ("OUTCOME_UNKNOWN", "process"),
        )
        self.assertEqual(
            self._count_lines(count1), 3
        )
        self._assert_closed_no_leftovers(service1)
        self.assertEqual(
            manager1.shutdown(timeout_s=1.0).code, "SHUTDOWN_COMPLETE"
        )

        runtime2 = self._make_runtime(
            [
                tool_spec(make_handler(count2)),
                ToolSpec(
                    "core.other",
                    "Other",
                    {
                        "mode": ParamSpec("string", required=False),
                        "value": ParamSpec("integer", required=False),
                    },
                    frozenset({"core.run"}),
                    make_handler(count2),
                ),
            ],
            store=SqliteStore(db),
        )
        manager2 = self._make_manager(runtime2)
        service2 = self._new_service(runtime2, manager2, binding)
        core2 = self._core(service2)
        persistent = core2.query_task("op-p1", "call-1")
        self.assertTrue(persistent["ok"])
        self.assertEqual(
            (
                persistent["result"]["state"],
                persistent["result"]["status"],
                persistent["result"]["code"],
                persistent["result"]["result_available"],
                persistent["result"]["receipt"],
                persistent["result"]["evidence"],
                persistent["result"]["tool_id"],
            ),
            (
                "terminal",
                "ok",
                "OK",
                False,
                None,
                "persistent",
                "core.count",
            ),
        )
        serialized = json.dumps(persistent)
        self.assertNotIn("request_id", serialized)
        self.assertNotIn(
            derive_core_request_id("scope-persist", "op-p1", "call-1"),
            serialized,
        )
        persisted_unknown = core2.query_task(
            "op-p1", "call-unknown"
        )
        self.assertEqual(
            (
                persisted_unknown["result"]["state"],
                persisted_unknown["result"]["code"],
                persisted_unknown["result"]["receipt"],
                persisted_unknown["result"]["evidence"],
            ),
            ("unknown", "OUTCOME_UNKNOWN", None, "persistent_unknown"),
        )
        missing = core2.query_task("op-none", "call-none")
        self.assertEqual(
            (
                missing["result"]["state"],
                missing["result"]["code"],
                missing["result"]["evidence"],
            ),
            ("not_found", "REQUEST_NOT_FOUND", "none"),
        )
        cancel_persistent = core2.cancel_task("op-p1", "call-1")
        self.assertEqual(
            (
                cancel_persistent["result"]["state"],
                cancel_persistent["result"]["code"],
                cancel_persistent["result"]["evidence"],
            ),
            ("terminal", "OK", "persistent"),
        )
        self.assertEqual(self._count_lines(count2), 0)

        def assert_conflict_rejected(
            response: dict[str, Any]
        ) -> None:
            self.assertTrue(response["ok"])
            view = response["result"]
            self.assertFalse(view["accepted"])
            self.assertEqual(view["state"], "rejected")
            self.assertEqual(view["code"], "REQUEST_CONFLICT")
            self.assertEqual(view["evidence"], "none")
            self.assertIsNone(view["receipt"])
            self.assertFalse(view["duplicate"])
            self.assertFalse(view["result_available"])

        wrong_args = core2.submit_task(
            "op-p1",
            "call-1",
            "core.count",
            {"mode": "normal", "value": 9},
        )
        assert_conflict_rejected(wrong_args)
        after_wrong_args = core2.query_task("op-p1", "call-1")
        self.assertEqual(
            (
                after_wrong_args["result"]["state"],
                after_wrong_args["result"]["status"],
                after_wrong_args["result"]["code"],
                after_wrong_args["result"]["evidence"],
                after_wrong_args["result"]["tool_id"],
                after_wrong_args["result"]["receipt"],
            ),
            ("terminal", "ok", "OK", "persistent", "core.count", None),
        )
        self.assertEqual(self._count_lines(count2), 0)

        wrong_tool = core2.submit_task(
            "op-p1",
            "call-1",
            "core.other",
            {"mode": "normal", "value": 1},
        )
        assert_conflict_rejected(wrong_tool)
        after_wrong_tool = core2.query_task("op-p1", "call-1")
        self.assertEqual(
            (
                after_wrong_tool["result"]["state"],
                after_wrong_tool["result"]["code"],
                after_wrong_tool["result"]["evidence"],
                after_wrong_tool["result"]["tool_id"],
                after_wrong_tool["result"]["receipt"],
            ),
            ("terminal", "OK", "persistent", "core.count", None),
        )
        self.assertEqual(self._count_lines(count2), 0)

        wrong_unknown = core2.submit_task(
            "op-p1",
            "call-unknown",
            "core.count",
            {"mode": "normal", "value": 3},
        )
        assert_conflict_rejected(wrong_unknown)
        unknown_after_wrong = core2.query_task(
            "op-p1", "call-unknown"
        )
        self.assertEqual(
            (
                unknown_after_wrong["result"]["state"],
                unknown_after_wrong["result"]["code"],
                unknown_after_wrong["result"]["evidence"],
                unknown_after_wrong["result"]["receipt"],
            ),
            ("unknown", "OUTCOME_UNKNOWN", "persistent_unknown", None),
        )
        self.assertEqual(self._count_lines(count2), 0)

        correct_retry = core2.submit_task(
            "op-p1",
            "call-1",
            "core.count",
            {"mode": "normal", "value": 1},
        )
        self.assertTrue(correct_retry["result"]["accepted"])
        retried = self._wait_task_view(core2, "op-p1", "call-1")
        self.assertEqual(
            (
                retried["result"]["state"],
                retried["result"]["status"],
                retried["result"]["receipt"]["status"],
                retried["result"]["receipt"]["code"],
                retried["result"]["receipt"]["result"],
                retried["result"]["result_available"],
                retried["result"]["tool_id"],
                retried["result"]["evidence"],
            ),
            (
                "terminal",
                "terminal_summary",
                "terminal_summary",
                "OK",
                None,
                False,
                "core.count",
                "process",
            ),
        )
        self.assertEqual(self._count_lines(count2), 0)
        late_wrong = core2.submit_task(
            "op-p1",
            "call-1",
            "core.count",
            {"mode": "normal", "value": 10},
        )
        assert_conflict_rejected(late_wrong)
        after_late_wrong = core2.query_task("op-p1", "call-1")
        self.assertEqual(
            (
                after_late_wrong["result"]["state"],
                after_late_wrong["result"]["receipt"]["status"],
                after_late_wrong["result"]["receipt"]["code"],
                after_late_wrong["result"]["tool_id"],
                after_late_wrong["result"]["evidence"],
            ),
            (
                "terminal",
                "terminal_summary",
                "OK",
                "core.count",
                "process",
            ),
        )
        self.assertEqual(self._count_lines(count2), 0)

        duplicate_submit = core2.submit_task(
            "op-p1",
            "call-2",
            "core.count",
            {"mode": "normal", "value": 2},
        )
        self.assertTrue(duplicate_submit["result"]["accepted"])
        duplicate = self._wait_task_view(core2, "op-p1", "call-2")
        self.assertEqual(
            (
                duplicate["result"]["state"],
                duplicate["result"]["receipt"]["status"],
                duplicate["result"]["receipt"]["code"],
                duplicate["result"]["receipt"]["result"],
                duplicate["result"]["evidence"],
            ),
            ("terminal", "terminal_summary", "OK", None, "process"),
        )
        unknown_resubmit = core2.submit_task(
            "op-p1",
            "call-unknown",
            "core.count",
            {"mode": "unknown", "value": 3},
        )
        self.assertTrue(unknown_resubmit["result"]["accepted"])
        unknown2 = self._wait_task_view(
            core2, "op-p1", "call-unknown"
        )
        self.assertEqual(
            unknown2["result"]["code"], "OUTCOME_UNKNOWN"
        )
        self.assertIsNone(
            unknown2["result"]["receipt"]["result"]
            if unknown2["result"]["receipt"] is not None
            else None
        )
        self.assertEqual(self._count_lines(count2), 0)
        self.assertEqual(self._count_lines(count1), 3)
        self.assertEqual(
            sorted(count1.read_text(encoding="utf-8").splitlines()),
            ["normal", "normal", "unknown"],
        )

        contract2 = CoreToolContract(runtime2, manager2)
        other_scope = contract2.handle(
            self._request(
                "query_task",
                message_id="m-other-scope",
                operation="op-p1",
                tool_call_id="call-1",
            ),
            CoreHostBinding("scope-other", AUTH),
        )
        self.assertEqual(
            (
                other_scope["result"]["state"],
                other_scope["result"]["code"],
                other_scope["result"]["evidence"],
            ),
            ("not_found", "REQUEST_NOT_FOUND", "none"),
        )
        denied = contract2.handle(
            self._request(
                "query_task",
                message_id="m-denied",
                operation="op-p1",
                tool_call_id="call-1",
            ),
            CoreHostBinding(
                "scope-persist", Authorization(frozenset())
            ),
        )
        self.assertEqual(
            (
                denied["result"]["state"],
                denied["result"]["code"],
                denied["result"]["evidence"],
                denied["result"]["receipt"],
            ),
            ("denied", "PERMISSION_DENIED", "none", None),
        )
        self._assert_closed_no_leftovers(service2)

        missing_parent = self.tmp / "missing-parent" / "db.sqlite3"
        runtime3 = self._make_runtime(
            [tool_spec(make_handler(self.tmp / "phase3.log"))],
            store=SqliteStore(missing_parent),
        )
        manager3 = self._make_manager(runtime3)
        contract3 = CoreToolContract(runtime3, manager3)
        storage_unavailable = contract3.handle(
            self._request(
                "query_task",
                message_id="m-storage",
                operation="op-p1",
                tool_call_id="call-1",
            ),
            binding,
        )
        self.assertEqual(
            (
                storage_unavailable["result"]["state"],
                storage_unavailable["result"]["code"],
                storage_unavailable["result"]["evidence"],
                storage_unavailable["result"]["receipt"],
            ),
            (
                "storage_error",
                "STORAGE_UNAVAILABLE",
                "none",
                None,
            ),
        )
        self.assertEqual(
            self._count_lines(self.tmp / "phase3.log"), 0
        )
        storage_submit = contract3.handle(
            self._request(
                "submit_task",
                message_id="m-storage-submit",
                operation="op-p1",
                tool_call_id="call-1",
                tool_id="core.count",
                arguments={"mode": "normal", "value": 1},
            ),
            binding,
        )
        self.assertTrue(storage_submit["ok"])
        self.assertEqual(
            (
                storage_submit["result"]["state"],
                storage_submit["result"]["status"],
                storage_submit["result"]["code"],
                storage_submit["result"]["accepted"],
                storage_submit["result"]["evidence"],
                storage_submit["result"]["receipt"],
            ),
            (
                "storage_error",
                "storage_error",
                "STORAGE_UNAVAILABLE",
                False,
                "none",
                None,
            ),
        )
        self.assertEqual(
            self._count_lines(self.tmp / "phase3.log"), 0
        )

        bad_db = self.tmp / "bad.sqlite3"
        bad_db.write_bytes(b"SYNTHETIC_NOT_A_SQLITE_FILE")
        runtime4 = self._make_runtime(
            [tool_spec(make_handler(self.tmp / "phase4.log"))],
            store=SqliteStore(bad_db),
        )
        manager4 = self._make_manager(runtime4)
        contract4 = CoreToolContract(runtime4, manager4)
        untrusted = contract4.handle(
            self._request(
                "query_task",
                message_id="m-untrusted",
                operation="op-p1",
                tool_call_id="call-1",
            ),
            binding,
        )
        self.assertEqual(
            (
                untrusted["result"]["state"],
                untrusted["result"]["code"],
                untrusted["result"]["evidence"],
            ),
            ("storage_error", "STORE_UNTRUSTED", "none"),
        )
        self.assertEqual(
            self._count_lines(self.tmp / "phase4.log"), 0
        )
        untrusted_submit = contract4.handle(
            self._request(
                "submit_task",
                message_id="m-untrusted-submit",
                operation="op-p1",
                tool_call_id="call-1",
                tool_id="core.count",
                arguments={"mode": "normal", "value": 1},
            ),
            binding,
        )
        self.assertEqual(
            (
                untrusted_submit["result"]["state"],
                untrusted_submit["result"]["code"],
                untrusted_submit["result"]["accepted"],
                untrusted_submit["result"]["evidence"],
            ),
            ("storage_error", "STORE_UNTRUSTED", False, "none"),
        )
        self.assertEqual(
            self._count_lines(self.tmp / "phase4.log"), 0
        )

    def test_raw_authorization_cannot_probe_or_mask_owned_managed_task(
        self,
    ) -> None:
        db = self.tmp / "managed-owner.sqlite3"
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments.get("value", 0)))
            return {"value": arguments.get("value", 0)}

        runtime = self._make_runtime(
            [
                ToolSpec(
                    "core.echo",
                    "Echo",
                    {"value": ParamSpec("integer", required=False)},
                    frozenset({"core.run"}),
                    handler,
                ),
                ToolSpec(
                    "core.other",
                    "Other",
                    {"value": ParamSpec("integer", required=False)},
                    frozenset({"core.run"}),
                    handler,
                ),
            ],
            store=SqliteStore(db),
        )
        manager = self._make_manager(runtime)
        grant = manager.issue_task_authorization(AUTH)
        managed_binding = CoreHostBinding("scope-owned", grant)
        service = self._new_service(
            runtime, manager, managed_binding
        )
        core = self._core(service)
        self.assertTrue(
            core.submit_task(
                "op-owned", "call-1", "core.echo", {"value": 7}
            )["result"]["accepted"]
        )
        done = self._wait_task_view(core, "op-owned", "call-1")
        self.assertEqual(
            (
                done["result"]["state"],
                done["result"]["code"],
                done["result"]["receipt"]["result"],
                done["result"]["evidence"],
            ),
            ("terminal", "OK", {"value": 7}, "process"),
        )
        self.assertEqual(calls, [7])

        service.set_host_binding(
            CoreHostBinding("scope-owned", AUTH)
        )
        with self.assertRaises(IpcError) as stale:
            core.query_task("op-owned", "call-1")
        self.assertIn(
            stale.exception.code,
            ("STALE_CONNECTION", "CONNECTION_CLOSED"),
        )
        core.close()
        raw_core = self._core(service)
        for response in (
            raw_core.query_task("op-owned", "call-1"),
            raw_core.cancel_task("op-owned", "call-1"),
        ):
            view = response["result"]
            self.assertEqual(
                (
                    view["state"],
                    view["code"],
                    view["accepted"],
                    view["evidence"],
                    view["receipt"],
                    view["result_available"],
                    view["tool_id"],
                ),
                (
                    "denied",
                    "PERMISSION_DENIED",
                    False,
                    "none",
                    None,
                    False,
                    None,
                ),
            )

        submit_cases = (
            ("core.echo", {"value": 7}),
            ("core.echo", {"value": 8}),
            ("core.other", {"value": 7}),
            ("core.other", {"value": 8}),
            ("core.other", {}),
        )
        for tool_id, arguments in submit_cases:
            response = raw_core.submit_task(
                "op-owned", "call-1", tool_id, arguments
            )
            self.assertTrue(response["ok"])
            view = response["result"]
            self.assertFalse(view["accepted"])
            self.assertEqual(view["state"], "rejected")
            self.assertEqual(view["code"], "PERMISSION_DENIED")
            self.assertEqual(view["evidence"], "none")
            self.assertIsNone(view["receipt"])
            self.assertFalse(view["result_available"])
            self.assertFalse(view["duplicate"])
            self.assertIn(view["tool_id"], (None, tool_id))
            self.assertEqual(calls, [7])

        db.write_bytes(b"SYNTHETIC_CORRUPT_SQLITE_AFTER_OWNED")
        corrupt_submit = raw_core.submit_task(
            "op-owned", "call-1", "core.echo", {"value": 7}
        )
        self.assertEqual(
            (
                corrupt_submit["result"]["state"],
                corrupt_submit["result"]["code"],
                corrupt_submit["result"]["evidence"],
                corrupt_submit["result"]["receipt"],
            ),
            ("rejected", "PERMISSION_DENIED", "none", None),
        )
        corrupt_query = raw_core.query_task(
            "op-owned", "call-1"
        )
        self.assertEqual(
            (
                corrupt_query["result"]["state"],
                corrupt_query["result"]["code"],
                corrupt_query["result"]["evidence"],
                corrupt_query["result"]["receipt"],
            ),
            ("denied", "PERMISSION_DENIED", "none", None),
        )
        self.assertEqual(calls, [7])
        raw_core.close()

        service.set_host_binding(managed_binding)
        managed_core = self._core(service)
        managed_query = managed_core.query_task(
            "op-owned", "call-1"
        )
        self.assertEqual(
            (
                managed_query["result"]["state"],
                managed_query["result"]["code"],
                managed_query["result"]["receipt"]["result"],
                managed_query["result"]["evidence"],
                managed_query["result"]["tool_id"],
            ),
            (
                "terminal",
                "OK",
                {"value": 7},
                "process",
                "core.echo",
            ),
        )
        managed_retry = managed_core.submit_task(
            "op-owned", "call-1", "core.echo", {"value": 7}
        )
        self.assertTrue(managed_retry["result"]["accepted"])
        self.assertTrue(managed_retry["result"]["duplicate"])
        self.assertEqual(
            (
                managed_retry["result"]["state"],
                managed_retry["result"]["code"],
                managed_retry["result"]["receipt"]["result"],
            ),
            ("terminal", "OK", {"value": 7}),
        )
        managed_conflict = managed_core.submit_task(
            "op-owned", "call-1", "core.echo", {"value": 8}
        )
        self.assertFalse(managed_conflict["result"]["accepted"])
        self.assertEqual(
            (
                managed_conflict["result"]["state"],
                managed_conflict["result"]["code"],
                managed_conflict["result"]["evidence"],
                managed_conflict["result"]["receipt"],
            ),
            ("rejected", "REQUEST_CONFLICT", "none", None),
        )
        self.assertEqual(calls, [7])
        managed_core.close()
        self._assert_closed_no_leftovers(service)
        self.assertEqual(
            manager.shutdown(timeout_s=1.0).code, "SHUTDOWN_COMPLETE"
        )

    def test_managed_authorization_revoke_expire_and_restart_isolation(
        self,
    ) -> None:
        clock = _ManualClock()
        slow_started = threading.Event()
        slow_cancelled = threading.Event()
        counts = {"slow": 0, "echo": 0}

        def slow(arguments: dict[str, Any], context: Any) -> Any:
            counts["slow"] += 1
            slow_started.set()
            if context.cancellation.wait(5.0):
                slow_cancelled.set()
                return {"cancelled": True}
            return {"finished": True}

        def echo(arguments: dict[str, Any], context: Any) -> Any:
            counts["echo"] += 1
            return {"value": arguments.get("value", 0)}

        runtime = self._make_runtime(
            [
                ToolSpec(
                    "core.slow",
                    "Slow",
                    {"value": ParamSpec("integer", required=False)},
                    frozenset({"core.run"}),
                    slow,
                ),
                ToolSpec(
                    "core.echo",
                    "Echo",
                    {"value": ParamSpec("integer", required=False)},
                    frozenset({"core.run"}),
                    echo,
                ),
            ]
        )
        manager = self._make_manager(runtime, clock=clock)
        grant1 = manager.issue_task_authorization(AUTH, name="grant-1")
        binding = CoreHostBinding("scope-grant", grant1)
        service = self._new_service(runtime, manager, binding)
        core = self._core(service)
        submitted = core.submit_task(
            "op-grant", "call-slow", "core.slow", {"value": 1}
        )
        self.assertTrue(submitted["result"]["accepted"])
        self.assertTrue(slow_started.wait(2.0))
        revocation = manager.revoke_task_authorization(grant1)
        self.assertEqual(
            (revocation.code, revocation.canceled_running),
            ("REVOKED", 1),
        )
        self.assertTrue(slow_cancelled.wait(2.0))
        fresh_connection = self._core(service)
        self.assertEqual(
            fresh_connection.query_task("op-grant", "call-slow")["result"][
                "code"
            ],
            "PERMISSION_DENIED",
        )
        fresh_connection.close()
        denied = self._wait_task_view(
            core, "op-grant", "call-slow"
        )
        self.assertEqual(
            (
                denied["result"]["state"],
                denied["result"]["code"],
                denied["result"]["evidence"],
                denied["result"]["receipt"],
            ),
            ("denied", "PERMISSION_DENIED", "none", None),
        )
        cancel_denied = core.cancel_task("op-grant", "call-slow")
        self.assertEqual(
            (
                cancel_denied["result"]["state"],
                cancel_denied["result"]["code"],
            ),
            ("denied", "PERMISSION_DENIED"),
        )
        submit_denied = core.submit_task(
            "op-grant", "call-new", "core.echo", {"value": 2}
        )
        self.assertFalse(submit_denied["result"]["accepted"])
        self.assertEqual(
            (submit_denied["result"]["state"], submit_denied["result"]["code"]),
            ("rejected", "PERMISSION_DENIED"),
        )
        self.assertEqual(core.list_tools()["result"], [])
        self.assertEqual(counts["slow"], 1)
        self.assertEqual(counts["echo"], 0)

        grant2 = manager.issue_task_authorization(AUTH, name="grant-2")
        service.set_host_binding(CoreHostBinding("scope-grant", grant2))
        with self.assertRaises(IpcError) as stale_grant:
            core.query_task("op-grant", "call-slow")
        self.assertIn(
            stale_grant.exception.code,
            ("STALE_CONNECTION", "CONNECTION_CLOSED"),
        )
        core.close()
        core = self._core(service)
        cross_grant = core.query_task("op-grant", "call-slow")
        self.assertEqual(
            (
                cross_grant["result"]["state"],
                cross_grant["result"]["code"],
                cross_grant["result"]["receipt"],
            ),
            ("denied", "PERMISSION_DENIED", None),
        )
        self.assertEqual(
            core.cancel_task("op-grant", "call-slow")["result"]["state"],
            "denied",
        )
        ok_submit = core.submit_task(
            "op-grant", "call-echo", "core.echo", {"value": 5}
        )
        self.assertTrue(ok_submit["result"]["accepted"])
        ok_view = self._wait_task_view(core, "op-grant", "call-echo")
        self.assertEqual(
            (
                ok_view["result"]["code"],
                ok_view["result"]["receipt"]["result"],
                ok_view["result"]["evidence"],
            ),
            ("OK", {"value": 5}, "process"),
        )
        self.assertEqual(counts["echo"], 1)
        self.assertGreaterEqual(len(core.list_tools()["result"]), 2)

        service.set_host_binding(CoreHostBinding("scope-grant", AUTH))
        with self.assertRaises(IpcError) as stale_raw:
            core.query_task("op-grant", "call-echo")
        self.assertIn(
            stale_raw.exception.code,
            ("STALE_CONNECTION", "CONNECTION_CLOSED"),
        )
        core.close()
        core = self._core(service)
        raw_cross = core.query_task("op-grant", "call-echo")
        self.assertEqual(
            (
                raw_cross["result"]["state"],
                raw_cross["result"]["code"],
                raw_cross["result"]["receipt"],
            ),
            ("denied", "PERMISSION_DENIED", None),
        )
        self.assertEqual(
            core.cancel_task("op-grant", "call-echo")["result"]["state"],
            "denied",
        )
        self.assertEqual(counts["echo"], 1)

        grant3 = manager.issue_task_authorization(
            AUTH, name="grant-expiring", expires_in_s=5.0
        )
        service.set_host_binding(CoreHostBinding("scope-grant", grant3))
        with self.assertRaises(IpcError) as stale_expiring:
            core.query_task("op-grant", "call-echo")
        self.assertIn(
            stale_expiring.exception.code,
            ("STALE_CONNECTION", "CONNECTION_CLOSED"),
        )
        core.close()
        core = self._core(service)
        slow_started.clear()
        slow_cancelled.clear()
        expiring_submit = core.submit_task(
            "op-expire", "call-slow", "core.slow", {"value": 3}
        )
        self.assertTrue(expiring_submit["result"]["accepted"])
        self.assertTrue(slow_started.wait(2.0))
        clock.advance(5.0)
        expired = self._wait_task_view(
            core, "op-expire", "call-slow"
        )
        self.assertEqual(
            (
                expired["result"]["state"],
                expired["result"]["code"],
                expired["result"]["evidence"],
            ),
            ("denied", "PERMISSION_DENIED", "none"),
        )
        self.assertTrue(slow_cancelled.wait(2.0))
        self.assertEqual(core.list_tools()["result"], [])
        expired_submit = core.submit_task(
            "op-expire", "call-echo", "core.echo", {"value": 6}
        )
        self.assertFalse(expired_submit["result"]["accepted"])
        self.assertEqual(
            expired_submit["result"]["code"], "PERMISSION_DENIED"
        )
        self.assertEqual(counts["slow"], 2)
        self.assertEqual(counts["echo"], 1)
        core.close()
        self._assert_closed_no_leftovers(service)
        self.assertEqual(
            manager.shutdown(timeout_s=1.0).code, "SHUTDOWN_COMPLETE"
        )

        db = self.tmp / "managed-restart.sqlite3"
        restart_counts = {"phase1": 0, "phase2": 0}

        def make_echo(phase: str) -> Any:
            def handler(arguments: dict[str, Any], context: Any) -> Any:
                restart_counts[phase] += 1
                return {"value": arguments.get("value", 0)}

            return handler

        spec = lambda handler: ToolSpec(  # noqa: E731
            "core.echo",
            "Echo",
            {"value": ParamSpec("integer", required=False)},
            frozenset({"core.run"}),
            handler,
        )
        runtime_a = self._make_runtime(
            [spec(make_echo("phase1"))], store=SqliteStore(db)
        )
        manager_a = self._make_manager(runtime_a)
        grant_old = manager_a.issue_task_authorization(AUTH)
        service_a = self._new_service(
            runtime_a,
            manager_a,
            CoreHostBinding("scope-managed-restart", grant_old),
        )
        core_a = self._core(service_a)
        self.assertTrue(
            core_a.submit_task(
                "op-managed", "call-1", "core.echo", {"value": 7}
            )["result"]["accepted"]
        )
        done_a = self._wait_task_view(core_a, "op-managed", "call-1")
        self.assertEqual(done_a["result"]["code"], "OK")
        self.assertEqual(done_a["result"]["receipt"]["result"], {"value": 7})
        self.assertEqual(restart_counts["phase1"], 1)
        core_a.close()
        self._assert_closed_no_leftovers(service_a)
        manager_a.shutdown(timeout_s=1.0)

        runtime_b = self._make_runtime(
            [spec(make_echo("phase2"))], store=SqliteStore(db)
        )
        manager_b = self._make_manager(runtime_b)
        grant_new = manager_b.issue_task_authorization(AUTH)
        contract_b = CoreToolContract(runtime_b, manager_b)
        after_restart = contract_b.handle(
            self._request(
                "query_task",
                message_id="m-managed-restart",
                operation="op-managed",
                tool_call_id="call-1",
            ),
            CoreHostBinding("scope-managed-restart", grant_new),
        )
        self.assertEqual(
            (
                after_restart["result"]["state"],
                after_restart["result"]["code"],
                after_restart["result"]["receipt"],
                after_restart["result"]["evidence"],
            ),
            ("not_found", "REQUEST_NOT_FOUND", None, "none"),
        )
        # New v2 SQLite rows persist a minimal managed-ownership marker at
        # atomic claim time; a fresh manager's raw Authorization can no
        # longer observe the old managed summary/Unknown or tool id.
        raw_after_restart = contract_b.handle(
            self._request(
                "query_task",
                message_id="m-managed-restart-raw",
                operation="op-managed",
                tool_call_id="call-1",
            ),
            CoreHostBinding("scope-managed-restart", AUTH),
        )
        self.assertEqual(
            (
                raw_after_restart["result"]["state"],
                raw_after_restart["result"]["code"],
                raw_after_restart["result"]["receipt"],
                raw_after_restart["result"]["result_available"],
                raw_after_restart["result"]["evidence"],
                raw_after_restart["result"]["tool_id"],
            ),
            (
                "not_found",
                "REQUEST_NOT_FOUND",
                None,
                False,
                "none",
                None,
            ),
        )
        self.assertEqual(restart_counts["phase2"], 0)

    def test_binding_switch_invalidates_connections_and_half_frames(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments.get("value", 0)))
            return {"value": arguments.get("value", 0)}

        runtime = self._make_runtime(
            [
                ToolSpec(
                    "core.echo",
                    "Echo",
                    {"value": ParamSpec("integer", required=False)},
                    frozenset({"core.run"}),
                    handler,
                )
            ]
        )
        manager = self._make_manager(runtime)
        service = self._new_service(
            runtime,
            manager,
            CoreHostBinding("scope-old", AUTH),
        )
        old_core = self._core(service)
        self.assertTrue(
            old_core.submit_task(
                "op-old", "call-old", "core.echo", {"value": 1}
            )["result"]["accepted"]
        )
        old_done = self._wait_task_view(old_core, "op-old", "call-old")
        self.assertEqual(
            (old_done["result"]["code"], calls), ("OK", [1])
        )

        half_sock = self._raw_connect(service)
        half_sock.settimeout(1.0)
        full_body = local_ipc.encode_json_payload(
            self._request(
                "submit_task",
                message_id="m-old-half",
                operation="op-old-half",
                tool_call_id="call-old-half",
                tool_id="core.echo",
                arguments={"value": 2},
            ),
            max_bytes=65536,
        )
        half_sock.sendall(
            struct.pack("!I", len(full_body)) + full_body[:17]
        )
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            with service._cond:
                accepted_conns = len(service._conns)
            if accepted_conns >= 2:
                break
            time.sleep(0.005)
        self.assertGreaterEqual(accepted_conns, 2)

        service.set_host_binding(CoreHostBinding("scope-new", AUTH))
        stale = self._recv_raw(
            half_sock, max_frame_bytes=65536, timeout_s=1.0
        )
        self.assertFalse(stale["ok"])
        self.assertEqual(stale["error"]["code"], "STALE_CONNECTION")
        self.assertIsNone(stale["message_id"])
        with self.assertRaises(IpcError):
            self._recv_raw(
                half_sock,
                max_frame_bytes=65536,
                timeout_s=0.5,
            )
        half_sock.close()

        with self.assertRaises(IpcError) as caught:
            old_core.query_task("op-old", "call-old")
        self.assertIn(
            caught.exception.code,
            ("STALE_CONNECTION", "CONNECTION_CLOSED"),
        )
        old_core.close()
        self.assertEqual(calls, [1])

        new_core = self._core(service)
        self.assertTrue(new_core.list_tools()["ok"])
        self.assertEqual(
            new_core.query_task("op-old-half", "call-old-half")["result"][
                "state"
            ],
            "not_found",
        )
        self.assertEqual(
            new_core.query_task("op-old", "call-old")["result"]["state"],
            "not_found",
        )
        self.assertEqual(calls, [1])
        self.assertTrue(
            new_core.submit_task(
                "op-new", "call-new", "core.echo", {"value": 3}
            )["result"]["accepted"]
        )
        new_done = self._wait_task_view(new_core, "op-new", "call-new")
        self.assertEqual(
            (
                new_done["result"]["code"],
                new_done["result"]["receipt"]["result"],
                sorted(calls),
            ),
            ("OK", {"value": 3}, [1, 3]),
        )
        new_core.close()
        self._assert_closed_no_leftovers(service)

    def test_socket_path_safety_identity_rollback_and_start_failures(
        self,
    ) -> None:
        runtime = self._make_runtime(
            [
                ToolSpec(
                    "core.echo",
                    "Echo",
                    {},
                    frozenset({"core.run"}),
                    lambda arguments, context: {"ok": True},
                )
            ]
        )
        manager = self._make_manager(runtime)
        binding = CoreHostBinding("scope-safe", AUTH)
        cwd_before = os.getcwd()

        long_path = str(self.tmp / ("x" * 80))
        with self.assertRaises(ValueError):
            LocalCoreService(long_path, runtime, manager, binding)
        self.assertEqual(os.getcwd(), cwd_before)

        shared = self.tmp / "shared-parent"
        shared.mkdir()
        os.chmod(shared, 0o777)
        self.addCleanup(
            lambda: os.chmod(shared, 0o700) if shared.exists() else None
        )
        with self.assertRaises(ValueError):
            LocalCoreService(
                str(shared / "socket"), runtime, manager, binding
            )

        for kind in ("file", "symlink", "other_socket"):
            path = self._socket_path()
            service = LocalCoreService(path, runtime, manager, binding)
            self.addCleanup(
                lambda service=service: service.stop(timeout_s=0.5)
            )
            service.start()
            os.unlink(path)
            other_socket: socket.socket | None = None
            other_identity: tuple[int, int] | None = None
            target: Path | None = None
            if kind == "file":
                Path(path).write_text("keep", encoding="utf-8")
            elif kind == "symlink":
                target = self.tmp / f"target-{path[-2:]}"
                target.write_text("keep", encoding="utf-8")
                os.symlink(target, path)
            else:
                other_socket = local_ipc.bind_unix_socket(path)
                other_socket.listen(1)
                other_identity = local_ipc.socket_file_identity(path)
                self.assertIsNotNone(other_identity)
            stopped = service.stop(timeout_s=0.5)
            self.assertEqual(
                (stopped.status, stopped.code), ("ok", "CLOSED")
            )
            self.assertTrue(os.path.lexists(path))
            if kind == "file":
                self.assertEqual(
                    Path(path).read_text(encoding="utf-8"), "keep"
                )
            elif kind == "symlink":
                self.assertTrue(os.path.islink(path))
                assert target is not None
                self.assertEqual(
                    target.read_text(encoding="utf-8"), "keep"
                )
            else:
                assert other_socket is not None
                assert other_identity is not None
                self.assertEqual(
                    local_ipc.socket_file_identity(path),
                    other_identity,
                )
                other_socket.close()
                self.assertTrue(
                    local_ipc.unlink_socket(path, other_identity)
                )

        original_start = threading.Thread.start

        def fail_accept_start(thread_self: threading.Thread) -> None:
            if thread_self.name == "tools-runtime-core-ipc-accept":
                raise RuntimeError("injected accept start failure")
            original_start(thread_self)

        path = self._socket_path()
        retry_service = LocalCoreService(
            path, runtime, manager, binding
        )
        self.addCleanup(
            lambda: retry_service.stop(timeout_s=0.5)
        )
        with mock.patch.object(
            threading.Thread, "start", fail_accept_start
        ):
            with self.assertRaises(RuntimeError):
                retry_service.start()
        self.assertFalse(os.path.lexists(path))
        stopped = retry_service.stop(timeout_s=0.5)
        self.assertEqual(
            (stopped.status, stopped.code), ("ok", "CLOSED")
        )
        self.assertEqual(stopped.lingering_threads, 0)

        path = self._socket_path()
        retry_service2 = LocalCoreService(
            path, runtime, manager, binding
        )
        self.addCleanup(
            lambda: retry_service2.stop(timeout_s=0.5)
        )
        with mock.patch.object(
            threading.Thread, "start", fail_accept_start
        ):
            with self.assertRaises(RuntimeError):
                retry_service2.start()
        self.assertFalse(os.path.lexists(path))
        retry_service2.start()
        self._assert_closed_no_leftovers(retry_service2)

        service3 = self._new_service(runtime, manager, binding)
        failed_once = {"value": False}

        def fail_one_connection_start(
            thread_self: threading.Thread,
        ) -> None:
            name = thread_self.name
            if (
                name.startswith("tools-runtime-core-ipc-")
                and not name.endswith("accept")
                and not failed_once["value"]
            ):
                failed_once["value"] = True
                raise RuntimeError(
                    "injected connection start failure"
                )
            original_start(thread_self)

        with mock.patch.object(
            threading.Thread, "start", fail_one_connection_start
        ):
            raw = local_ipc.connect_unix_socket(
                service3.socket_path, timeout_s=1.0
            )
            raw.settimeout(1.0)
            with self.assertRaises((IpcError, OSError)):
                local_ipc.recv_json_frame(
                    raw,
                    max_frame_bytes=1024,
                    timeout_s=0.5,
                    max_depth=8,
                )
            raw.close()
            core = self._core(service3)
            self.assertTrue(core.list_tools()["ok"])
            core.close()
        self.assertTrue(failed_once["value"])
        self._assert_closed_no_leftovers(service3)
        self.assertEqual(os.getcwd(), cwd_before)

    def test_manifest_tool_uses_same_contract(self) -> None:
        calls: list[str] = []

        def echo_handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["text"])
            return {"text": arguments["text"], "count": len(calls)}

        manifest = {
            "manifest_version": 1,
            "plugin": {"id": "core.manifest", "version": "1.0.0"},
            "compatibility": {
                "runtime_api_min": 1,
                "runtime_api_max": 1,
            },
            "tools": [
                {
                    "id": "core.manifest.echo",
                    "description": "Manifest echo.",
                    "binding": "echo",
                    "permissions": ["core.manifest.run"],
                    "parameters": {
                        "type": "object",
                        "unknown_fields": "reject",
                        "fields": {
                            "text": {
                                "type": "string",
                                "required": True,
                                "min_length": 1,
                                "max_length": 32,
                            }
                        },
                    },
                    "default_timeout_s": 1.0,
                }
            ],
        }
        binding = ManifestPluginBinding(
            plugin_id="core.manifest",
            plugin_version="1.0.0",
            tools={
                "echo": ManifestToolBinding(
                    tool_id="core.manifest.echo",
                    permissions=frozenset({"core.manifest.run"}),
                    handler=echo_handler,
                )
            },
            hooks={},
        )
        runtime = ToolRuntime()
        loader = ManifestLoader(runtime)
        loaded = loader.load_manifest(json.dumps(manifest), binding)
        self.assertEqual(loaded.code, "MANIFEST_LOADED")
        self.assertEqual(
            runtime.start_plugin("core.manifest").code, "STARTED"
        )
        manager = self._make_manager(runtime)
        auth = Authorization.of("core.manifest.run")
        contract = CoreToolContract(runtime, manager)
        host_binding = CoreHostBinding("scope-manifest", auth)
        listed = self._call(
            contract,
            host_binding,
            "list_tools",
            message_id="m-manifest-list",
        )
        self.assertEqual(
            [item["tool_id"] for item in listed["result"]],
            ["core.manifest.echo"],
        )
        submitted = self._call(
            contract,
            host_binding,
            "submit_task",
            message_id="m-manifest-submit",
            operation="op-manifest",
            tool_call_id="call-manifest",
            tool_id="core.manifest.echo",
            arguments={"text": "manifest hello"},
        )
        self.assertTrue(submitted["result"]["accepted"])
        deadline = time.monotonic() + 3.0
        queried: dict[str, Any] = {}
        while time.monotonic() < deadline:
            queried = self._call(
                contract,
                host_binding,
                "query_task",
                message_id=f"m-manifest-q-{time.monotonic_ns()}",
                operation="op-manifest",
                tool_call_id="call-manifest",
            )
            if queried["result"]["state"] == "terminal":
                break
            time.sleep(0.01)
        self.assertEqual(
            (
                queried["result"]["code"],
                queried["result"]["receipt"]["result"],
                queried["result"]["evidence"],
            ),
            (
                "OK",
                {"text": "manifest hello", "count": 1},
                "process",
            ),
        )
        self.assertEqual(calls, ["manifest hello"])

    def test_ipc_client_does_not_retry_and_rejects_bad_server_frames(
        self,
    ) -> None:
        def run_fake(
            responder: Any,
            *,
            max_frame_bytes: int = 512,
        ) -> tuple[dict[str, int], Any]:
            path = self._socket_path()
            listener = local_ipc.bind_unix_socket(path)
            identity = local_ipc.socket_file_identity(path)
            self.assertIsNotNone(identity)
            listener.listen(1)
            listener.settimeout(1.0)
            seen = {"accepts": 0, "requests": 0}

            def serve() -> None:
                try:
                    try:
                        conn, _ = listener.accept()
                    except (socket.timeout, OSError):
                        return
                    seen["accepts"] += 1
                    try:
                        payload = local_ipc.recv_json_frame(
                            conn,
                            max_frame_bytes=max_frame_bytes,
                            timeout_s=1.0,
                            max_depth=32,
                        )
                        seen["requests"] += 1
                        responder(conn, payload, max_frame_bytes)
                    finally:
                        try:
                            conn.close()
                        except OSError:
                            pass
                    listener.settimeout(0.1)
                    try:
                        extra, _ = listener.accept()
                        seen["accepts"] += 1
                        extra.close()
                    except (socket.timeout, OSError):
                        pass
                finally:
                    try:
                        listener.close()
                    except OSError:
                        pass
                    local_ipc.unlink_socket(path, identity)

            thread = threading.Thread(target=serve, daemon=True)
            thread.start()
            return seen, (path, thread)

        def oversized_response(
            conn: socket.socket, payload: Any, max_frame_bytes: int
        ) -> None:
            conn.sendall(struct.pack("!I", max_frame_bytes + 1))

        seen, (path, thread) = run_fake(oversized_response)
        client = local_ipc.JsonFrameClient(
            path, max_frame_bytes=512, request_timeout_s=1.0
        )
        try:
            with self.assertRaises(IpcError) as caught:
                client.request(
                    self._request("list_tools", message_id="m-oversize")
                )
            self.assertEqual(caught.exception.code, "FRAME_TOO_LARGE")
        finally:
            client.close()
        thread.join(2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(seen, {"accepts": 1, "requests": 1})

        def duplicate_keys_response(
            conn: socket.socket, payload: Any, max_frame_bytes: int
        ) -> None:
            body = (
                b'{"version":1,"message_id":"m-dup","method":"list_tools",'
                b'"method":"list_tools"}'
            )
            conn.sendall(struct.pack("!I", len(body)) + body)

        seen, (path, thread) = run_fake(duplicate_keys_response)
        client = local_ipc.JsonFrameClient(
            path, max_frame_bytes=512, request_timeout_s=1.0
        )
        try:
            with self.assertRaises(IpcError) as caught:
                client.request(
                    self._request("list_tools", message_id="m-duplicate")
                )
            self.assertEqual(caught.exception.code, "DUPLICATE_KEY")
        finally:
            client.close()
        thread.join(2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(seen, {"accepts": 1, "requests": 1})

        def wrong_correlation_response(
            conn: socket.socket, payload: Any, max_frame_bytes: int
        ) -> None:
            body = local_ipc.encode_json_payload(
                {
                    "version": 1,
                    "ok": True,
                    "message_id": "m-unrelated",
                    "method": "list_tools",
                    "operation": None,
                    "tool_call_id": None,
                    "result": [],
                    "error": None,
                },
                max_bytes=max_frame_bytes,
            )
            conn.sendall(struct.pack("!I", len(body)) + body)

        seen, (path, thread) = run_fake(wrong_correlation_response)
        core = SyntheticCore(
            path, max_frame_bytes=512, request_timeout_s=1.0
        )
        try:
            with self.assertRaises(IpcError) as caught:
                core.list_tools()
            self.assertEqual(caught.exception.code, "INVALID_MESSAGE")
        finally:
            core.close()
        thread.join(2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(seen, {"accepts": 1, "requests": 1})

        def not_found_result(payload: dict[str, Any]) -> dict[str, Any]:
            return {
                "operation": payload["operation"],
                "tool_call_id": payload["tool_call_id"],
                "tool_id": None,
                "state": "not_found",
                "status": "not_found",
                "code": "REQUEST_NOT_FOUND",
                "message": (
                    "No task was found for this request and tool."
                ),
                "accepted": False,
                "duplicate": False,
                "cancel_requested": False,
                "result_available": False,
                "receipt": None,
                "reclaimed": False,
                "evidence": "none",
            }

        def valid_envelope(payload: dict[str, Any]) -> dict[str, Any]:
            if payload["method"] == "list_tools":
                operation = None
                tool_call_id = None
                result: Any = []
            else:
                operation = payload.get("operation")
                tool_call_id = payload.get("tool_call_id")
                result = not_found_result(payload)
            return {
                "version": 1,
                "ok": True,
                "message_id": payload["message_id"],
                "method": payload["method"],
                "operation": operation,
                "tool_call_id": tool_call_id,
                "result": result,
                "error": None,
            }

        def respond_with(mutator: Any) -> Any:
            def responder(
                conn: socket.socket, payload: Any, max_frame_bytes: int
            ) -> None:
                response = valid_envelope(payload)
                replaced = mutator(response, payload)
                if replaced is not None:
                    response = replaced
                body = local_ipc.encode_json_payload(
                    response, max_bytes=max_frame_bytes
                )
                conn.sendall(struct.pack("!I", len(body)) + body)

            return responder

        def bad_method_list(
            response: dict[str, Any], payload: dict[str, Any]
        ) -> None:
            response["method"] = [payload["method"]]

        def bad_method_object(
            response: dict[str, Any], payload: dict[str, Any]
        ) -> None:
            response["method"] = {"value": payload["method"]}

        def bad_error_message(
            response: dict[str, Any], payload: dict[str, Any]
        ) -> None:
            response.update(
                {
                    "ok": False,
                    "result": None,
                    "error": {
                        "code": "SERVER_BUSY",
                        "message": "not the fixed message",
                    },
                }
            )

        mutations = [
            ("method_list", bad_method_list),
            ("method_object", bad_method_object),
            (
                "method_mismatch",
                lambda r, p: r.__setitem__("method", "list_tools"),
            ),
            (
                "operation_mismatch",
                lambda r, p: r.__setitem__("operation", "op-other"),
            ),
            (
                "tool_call_id_mismatch",
                lambda r, p: r.__setitem__(
                    "tool_call_id", "call-other"
                ),
            ),
            (
                "result_operation_mismatch",
                lambda r, p: r["result"].__setitem__(
                    "operation", "op-other"
                ),
            ),
            (
                "result_tool_call_id_mismatch",
                lambda r, p: r["result"].__setitem__(
                    "tool_call_id", "call-other"
                ),
            ),
            (
                "result_not_object",
                lambda r, p: r.__setitem__("result", []),
            ),
            (
                "result_missing_field",
                lambda r, p: r["result"].pop("evidence"),
            ),
            (
                "result_bad_bool",
                lambda r, p: r["result"].__setitem__("accepted", 1),
            ),
            (
                "result_bad_evidence",
                lambda r, p: r["result"].__setitem__(
                    "evidence", "cache"
                ),
            ),
            (
                "result_bad_receipt",
                lambda r, p: r["result"].__setitem__(
                    "receipt", {"status": "ok"}
                ),
            ),
            (
                "result_state_list",
                lambda r, p: r["result"].__setitem__(
                    "state", ["not_found"]
                ),
            ),
            (
                "result_state_object",
                lambda r, p: r["result"].__setitem__(
                    "state", {"value": "not_found"}
                ),
            ),
            (
                "result_receipt_status_list",
                lambda r, p: r["result"].__setitem__(
                    "receipt",
                    {
                        "status": [],
                        "code": "OK",
                        "message": "ok",
                        "result": None,
                    },
                ),
            ),
            (
                "result_evidence_object",
                lambda r, p: r["result"].__setitem__(
                    "evidence", {"value": "none"}
                ),
            ),
            (
                "envelope_extra_field",
                lambda r, p: r.__setitem__("extra", True),
            ),
            (
                "envelope_missing_field",
                lambda r, p: r.pop("version"),
            ),
            ("error_message_mismatch", bad_error_message),
        ]
        for label, mutation in mutations:
            with self.subTest(validation_case=label):
                seen, (path, thread) = run_fake(
                    respond_with(mutation), max_frame_bytes=1024
                )
                core = SyntheticCore(
                    path,
                    max_frame_bytes=1024,
                    request_timeout_s=1.0,
                )
                try:
                    with self.assertRaises(IpcError) as caught:
                        core.query_task("op-1", "call-1")
                    self.assertEqual(
                        caught.exception.code, "INVALID_MESSAGE"
                    )
                finally:
                    core.close()
                thread.join(2.0)
                self.assertFalse(thread.is_alive())
                self.assertEqual(
                    seen, {"accepts": 1, "requests": 1}
                )

        def bad_list_result(
            response: dict[str, Any], payload: dict[str, Any]
        ) -> None:
            response["result"] = [{"tool_id": "core.echo"}]

        seen, (path, thread) = run_fake(respond_with(bad_list_result))
        core = SyntheticCore(
            path, max_frame_bytes=512, request_timeout_s=1.0
        )
        try:
            with self.assertRaises(IpcError) as caught:
                core.list_tools()
            self.assertEqual(caught.exception.code, "INVALID_MESSAGE")
        finally:
            core.close()
        thread.join(2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(seen, {"accepts": 1, "requests": 1})

        def unassociated_busy(
            conn: socket.socket, payload: Any, max_frame_bytes: int
        ) -> None:
            body = local_ipc.encode_json_payload(
                {
                    "version": 1,
                    "ok": False,
                    "message_id": None,
                    "method": None,
                    "operation": None,
                    "tool_call_id": None,
                    "result": None,
                    "error": {
                        "code": "SERVER_BUSY",
                        "message": "Server connection limit reached.",
                    },
                },
                max_bytes=max_frame_bytes,
            )
            conn.sendall(struct.pack("!I", len(body)) + body)

        seen, (path, thread) = run_fake(unassociated_busy)
        core = SyntheticCore(
            path, max_frame_bytes=512, request_timeout_s=1.0
        )
        try:
            with self.assertRaises(IpcError) as caught:
                core.list_tools()
            self.assertEqual(caught.exception.code, "SERVER_BUSY")
        finally:
            core.close()
        thread.join(2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(seen, {"accepts": 1, "requests": 1})

        def partial_unassociated_busy(
            conn: socket.socket, payload: Any, max_frame_bytes: int
        ) -> None:
            body = local_ipc.encode_json_payload(
                {
                    "version": 1,
                    "ok": False,
                    "message_id": None,
                    "method": "list_tools",
                    "operation": None,
                    "tool_call_id": None,
                    "result": None,
                    "error": {
                        "code": "SERVER_BUSY",
                        "message": "Server connection limit reached.",
                    },
                },
                max_bytes=max_frame_bytes,
            )
            conn.sendall(struct.pack("!I", len(body)) + body)

        seen, (path, thread) = run_fake(
            partial_unassociated_busy
        )
        core = SyntheticCore(
            path, max_frame_bytes=512, request_timeout_s=1.0
        )
        try:
            with self.assertRaises(IpcError) as caught:
                core.list_tools()
            self.assertEqual(caught.exception.code, "INVALID_MESSAGE")
        finally:
            core.close()
        thread.join(2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(seen, {"accepts": 1, "requests": 1})

        def correlated_error(
            conn: socket.socket, payload: Any, max_frame_bytes: int
        ) -> None:
            body = local_ipc.encode_json_payload(
                {
                    "version": 1,
                    "ok": False,
                    "message_id": payload["message_id"],
                    "method": payload["method"],
                    "operation": payload.get("operation"),
                    "tool_call_id": payload.get("tool_call_id"),
                    "result": None,
                    "error": {
                        "code": "SERVER_BUSY",
                        "message": "Server connection limit reached.",
                    },
                },
                max_bytes=max_frame_bytes,
            )
            conn.sendall(struct.pack("!I", len(body)) + body)

        seen, (path, thread) = run_fake(correlated_error)
        core = SyntheticCore(
            path, max_frame_bytes=512, request_timeout_s=1.0
        )
        try:
            response = core.query_task("op-1", "call-1")
            self.assertFalse(response["ok"])
            self.assertEqual(response["error"]["code"], "SERVER_BUSY")
        finally:
            core.close()
        thread.join(2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(seen, {"accepts": 1, "requests": 1})

        def silent_timeout_response(
            conn: socket.socket, payload: Any, max_frame_bytes: int
        ) -> None:
            time.sleep(0.3)

        seen, (path, thread) = run_fake(silent_timeout_response)
        client = local_ipc.JsonFrameClient(
            path, max_frame_bytes=512, request_timeout_s=0.1
        )
        try:
            with self.assertRaises(IpcError) as caught:
                client.request(
                    self._request("list_tools", message_id="m-timeout")
                )
            self.assertEqual(caught.exception.code, "REQUEST_TIMEOUT")
        finally:
            client.close()
        thread.join(2.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(seen, {"accepts": 1, "requests": 1})


if __name__ == "__main__":
    unittest.main()
