from __future__ import annotations

import hashlib
import json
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
    ControlledRuntimeClock,
    async_call,
    join_call,
    make_spec,
    start_plugin,
)
from tools_runtime import (  # noqa: E402
    Authorization,
    CancellationToken,
    ParamSpec,
    PluginSpec,
    SqliteStore,
    ToolInterfaceAdapter,
    ToolRuntime,
    ToolSpec,
)

ENVELOPE_KEYS = {
    "version",
    "operation",
    "message_id",
    "ok",
    "request_id",
    "result",
    "error",
}


def _request(
    operation: str, message_id: str, **fields: Any
) -> dict[str, Any]:
    return {
        "version": 1,
        "operation": operation,
        "message_id": message_id,
        **fields,
    }


class InterfaceAdapterTests(unittest.TestCase):
    def _decode(self, raw: str) -> dict[str, Any]:
        self.assertIsInstance(raw, str)
        raw.encode("utf-8")
        parsed = json.loads(raw)
        self.assertEqual(set(parsed), ENVELOPE_KEYS)
        self.assertEqual(parsed["version"], 1)
        if parsed["error"] is not None:
            self.assertFalse(parsed["ok"])
            self.assertEqual(set(parsed["error"]), {"code", "message"})
        return parsed

    def test_catalog_invoke_duplicate_query_permissions_and_lifecycle(self) -> None:
        calls: list[dict[str, Any]] = []

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
            calls.append(arguments)
            return {"text": arguments["text"], "call": len(calls)}

        runtime = ToolRuntime()
        start_plugin(
            runtime,
            make_spec(
                tool_id="demo.echo",
                handler=handler,
                parameters={"text": ParamSpec("string", min_length=1)},
            ),
        )
        adapter = ToolInterfaceAdapter(runtime)
        auth = Authorization.of("demo.run")

        listed = self._decode(
            adapter.handle(
                json.dumps(_request("list_tools", "m-list")), auth
            )
        )
        self.assertTrue(listed["ok"])
        self.assertEqual(listed["operation"], "list_tools")
        self.assertEqual(listed["message_id"], "m-list")
        self.assertIsNone(listed["request_id"])
        self.assertIsNone(listed["error"])
        self.assertEqual(listed["result"], runtime.list_tools(auth))
        self.assertEqual(listed["result"][0]["tool_id"], "demo.echo")

        invoke = _request(
            "invoke",
            "m-invoke-1",
            request_id="req-1",
            tool_id="demo.echo",
            arguments={"text": "hello"},
        )
        first = self._decode(adapter.handle(json.dumps(invoke), auth))
        self.assertTrue(first["ok"])
        self.assertEqual(first["operation"], "invoke")
        self.assertEqual(first["message_id"], "m-invoke-1")
        self.assertEqual(first["request_id"], "req-1")
        self.assertEqual(first["result"]["status"], "ok")
        self.assertEqual(first["result"]["code"], "OK")
        self.assertEqual(
            first["result"]["result"], {"text": "hello", "call": 1}
        )
        self.assertEqual(len(calls), 1)

        duplicate = self._decode(
            adapter.handle(
                json.dumps({**invoke, "message_id": "m-invoke-2"}), auth
            )
        )
        self.assertEqual(duplicate["message_id"], "m-invoke-2")
        self.assertEqual(duplicate["result"], first["result"])
        self.assertEqual(len(calls), 1)

        query = self._decode(
            adapter.handle(
                json.dumps(
                    _request(
                        "query_receipt",
                        "m-query",
                        request_id="req-1",
                        tool_id="demo.echo",
                    )
                ),
                auth,
            )
        )
        self.assertTrue(query["ok"])
        self.assertEqual(query["operation"], "query_receipt")
        self.assertEqual(query["message_id"], "m-query")
        self.assertEqual(query["request_id"], "req-1")
        self.assertEqual(
            (
                query["result"]["state"],
                query["result"]["status"],
                query["result"]["code"],
                query["result"]["result_available"],
            ),
            ("terminal", "ok", "OK", False),
        )

        conflict = self._decode(
            adapter.handle(
                json.dumps(
                    {
                        **invoke,
                        "message_id": "m-conflict",
                        "arguments": {"text": "other"},
                    }
                ),
                auth,
            )
        )
        self.assertEqual(
            (conflict["result"]["status"], conflict["result"]["code"]),
            ("conflict", "REQUEST_CONFLICT"),
        )
        self.assertEqual(len(calls), 1)

        invalid = self._decode(
            adapter.handle(
                json.dumps(
                    {
                        **invoke,
                        "message_id": "m-invalid",
                        "request_id": "req-invalid",
                        "arguments": {"text": ""},
                    }
                ),
                auth,
            )
        )
        self.assertEqual(
            (invalid["result"]["status"], invalid["result"]["code"]),
            ("invalid", "INVALID_ARGUMENTS"),
        )
        self.assertEqual(len(calls), 1)

        missing = self._decode(
            adapter.handle(
                json.dumps(
                    {
                        **invoke,
                        "message_id": "m-missing",
                        "request_id": "req-missing",
                        "tool_id": "missing.tool",
                    }
                ),
                auth,
            )
        )
        self.assertEqual(
            (missing["result"]["status"], missing["result"]["code"]),
            ("not_found", "TOOL_NOT_FOUND"),
        )
        self.assertEqual(len(calls), 1)

        denied = self._decode(
            adapter.handle(
                json.dumps({**invoke, "message_id": "m-denied"}),
                Authorization(),
            )
        )
        self.assertTrue(denied["ok"])
        self.assertEqual(
            (denied["result"]["status"], denied["result"]["code"]),
            ("denied", "PERMISSION_DENIED"),
        )
        denied_query = self._decode(
            adapter.handle(
                json.dumps(
                    _request(
                        "query_receipt",
                        "m-query-denied",
                        request_id="req-1",
                        tool_id="demo.echo",
                    )
                ),
                Authorization(),
            )
        )
        self.assertEqual(
            (denied_query["result"]["state"], denied_query["result"]["code"]),
            ("denied", "PERMISSION_DENIED"),
        )
        self.assertEqual(len(calls), 1)

        forged = {
            **invoke,
            "message_id": "m-forged",
            "request_id": "req-forged",
            "authorization": {"permissions": ["demo.run"]},
        }
        forged_response = self._decode(
            adapter.handle(json.dumps(forged), Authorization())
        )
        self.assertFalse(forged_response["ok"])
        self.assertEqual(
            forged_response["error"]["code"], "UNKNOWN_FIELD"
        )
        self.assertEqual(len(calls), 1)

        self.assertEqual(runtime.disable_plugin("demo").code, "DISABLED")
        disabled_list = self._decode(
            adapter.handle(
                json.dumps(_request("list_tools", "m-list-disabled")), auth
            )
        )
        self.assertEqual(disabled_list["result"], [])
        disabled_invoke = self._decode(
            adapter.handle(
                json.dumps(
                    {
                        **invoke,
                        "message_id": "m-disabled",
                        "request_id": "req-disabled",
                    }
                ),
                auth,
            )
        )
        self.assertEqual(
            (
                disabled_invoke["result"]["status"],
                disabled_invoke["result"]["code"],
            ),
            ("unavailable", "TOOL_UNAVAILABLE"),
        )
        disabled_query = self._decode(
            adapter.handle(
                json.dumps(
                    _request(
                        "query_receipt",
                        "m-query-disabled",
                        request_id="req-1",
                        tool_id="demo.echo",
                    )
                ),
                auth,
            )
        )
        self.assertEqual(disabled_query["result"]["state"], "tool_unavailable")

        self.assertEqual(runtime.start_plugin("demo").code, "STARTED")
        self.assertEqual(
            len(
                self._decode(
                    adapter.handle(
                        json.dumps(_request("list_tools", "m-list-back")), auth
                    )
                )["result"]
            ),
            1,
        )
        self.assertEqual(runtime.uninstall_plugin("demo").code, "UNINSTALLED")
        self.assertEqual(
            self._decode(
                adapter.handle(
                    json.dumps(_request("list_tools", "m-list-gone")), auth
                )
            )["result"],
            [],
        )
        gone_invoke = self._decode(
            adapter.handle(
                json.dumps(
                    {
                        **invoke,
                        "message_id": "m-gone",
                        "request_id": "req-gone",
                    }
                ),
                auth,
            )
        )
        self.assertEqual(gone_invoke["result"]["code"], "TOOL_NOT_FOUND")
        gone_query = self._decode(
            adapter.handle(
                json.dumps(
                    _request(
                        "query_receipt",
                        "m-query-gone",
                        request_id="req-1",
                        tool_id="demo.echo",
                    )
                ),
                auth,
            )
        )
        self.assertEqual(gone_query["result"]["state"], "tool_not_found")
        self.assertEqual(len(calls), 1)

    def test_cancel_and_timeout_semantics_through_adapter(self) -> None:
        calls: list[int] = []
        cleaned: list[int] = []
        started = threading.Event()

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            started.set()
            try:
                if context.cancellation.wait(2.0):
                    return None
                return {"committed": True}
            finally:
                cleaned.append(arguments["value"])

        runtime = ToolRuntime()
        start_plugin(
            runtime,
            make_spec(
                tool_id="demo.echo",
                handler=handler,
                parameters={"value": ParamSpec("integer")},
            ),
        )
        adapter = ToolInterfaceAdapter(runtime)
        auth = Authorization.of("demo.run")

        token = CancellationToken()
        cancel_request = _request(
            "invoke",
            "m-cancel",
            request_id="req-cancel",
            tool_id="demo.echo",
            arguments={"value": 1},
        )
        thread, box = async_call(
            lambda: adapter.handle(
                json.dumps(cancel_request), auth, cancel_token=token
            )
        )
        self.assertTrue(started.wait(2.0))
        token.cancel("user")
        cancelled = self._decode(join_call(self, thread, box))
        self.assertTrue(cancelled["ok"])
        self.assertEqual(
            (
                cancelled["result"]["status"],
                cancelled["result"]["code"],
            ),
            ("cancelled", "CANCELLED"),
        )
        self.assertEqual(calls, [1])
        self.assertEqual(cleaned, [1])

        retry_cancel = self._decode(
            adapter.handle(
                json.dumps({**cancel_request, "message_id": "m-cancel-retry"}),
                auth,
            )
        )
        self.assertEqual(
            (
                retry_cancel["result"]["status"],
                retry_cancel["result"]["code"],
            ),
            ("cancelled", "CANCELLED"),
        )
        self.assertEqual(calls, [1])
        self.assertEqual(cleaned, [1])

        timeout_request = _request(
            "invoke",
            "m-timeout",
            request_id="req-timeout",
            tool_id="demo.echo",
            arguments={"value": 2},
        )
        started.clear()
        with ControlledRuntimeClock() as clock:
            timeout_thread, timeout_box = async_call(
                lambda: adapter.handle(
                    json.dumps(timeout_request), auth, timeout_s=0.03
                )
            )
            self.assertTrue(started.wait(2.0))
            self.assertEqual(calls, [1, 2])
            self.assertEqual(cleaned, [1])
            clock.release()
            timeout_raw = join_call(self, timeout_thread, timeout_box)
        timed_out = self._decode(timeout_raw)
        self.assertTrue(timed_out["ok"])
        self.assertEqual(
            (
                timed_out["result"]["status"],
                timed_out["result"]["code"],
            ),
            ("timeout", "TIMEOUT"),
        )
        self.assertEqual(calls, [1, 2])
        self.assertEqual(cleaned, [1, 2])
        retry_timeout = self._decode(
            adapter.handle(
                json.dumps({**timeout_request, "message_id": "m-timeout-retry"}),
                auth,
                timeout_s=1.0,
            )
        )
        self.assertEqual(retry_timeout["result"]["code"], "TIMEOUT")
        self.assertEqual(calls, [1, 2])

    def test_concurrent_duplicates_via_adapter_execute_once(self) -> None:
        calls = 0
        lock = threading.Lock()
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, int]:
            nonlocal calls
            with lock:
                calls += 1
                current = calls
            started.set()
            release.wait(3.0)
            return {"call": current}

        runtime = ToolRuntime()
        start_plugin(
            runtime,
            make_spec(
                tool_id="demo.echo",
                handler=handler,
                parameters={"value": ParamSpec("integer")},
            ),
        )
        adapter = ToolInterfaceAdapter(runtime)
        auth = Authorization.of("demo.run")
        payload = {
            "version": 1,
            "operation": "invoke",
            "request_id": "req-dup",
            "tool_id": "demo.echo",
            "arguments": {"value": 1},
        }
        thread1, box1 = async_call(
            lambda: adapter.handle(
                json.dumps({**payload, "message_id": "m-dup-1"}), auth
            )
        )
        self.assertTrue(started.wait(2.0))
        thread2, box2 = async_call(
            lambda: adapter.handle(
                json.dumps({**payload, "message_id": "m-dup-2"}), auth
            )
        )
        thread2.join(0.05)
        self.assertTrue(thread2.is_alive())
        release.set()
        first = self._decode(join_call(self, thread1, box1))
        second = self._decode(join_call(self, thread2, box2))
        self.assertEqual(first["message_id"], "m-dup-1")
        self.assertEqual(second["message_id"], "m-dup-2")
        self.assertEqual(first["result"]["status"], "ok")
        self.assertEqual(second["result"], first["result"])
        self.assertEqual(first["result"]["result"], {"call": 1})
        self.assertEqual(calls, 1)
        after = self._decode(
            adapter.handle(
                json.dumps({**payload, "message_id": "m-dup-3"}), auth
            )
        )
        self.assertEqual(after["result"]["result"], {"call": 1})
        self.assertEqual(calls, 1)

    def test_response_serialization_failure_is_distinct_and_never_replays(self) -> None:
        calls = {"huge": 0, "surrogate": 0, "fail": 0}

        def huge_handler(arguments: dict[str, Any], context: Any) -> Any:
            calls["huge"] += 1
            return 10**5000

        def surrogate_handler(arguments: dict[str, Any], context: Any) -> Any:
            calls["surrogate"] += 1
            return chr(0xD800)

        def fail_handler(arguments: dict[str, Any], context: Any) -> Any:
            calls["fail"] += 1
            raise RuntimeError("synthetic failure")

        spec = PluginSpec(
            "demo",
            (
                ToolSpec(
                    "demo.huge",
                    "Huge result.",
                    {},
                    frozenset({"demo.run"}),
                    huge_handler,
                ),
                ToolSpec(
                    "demo.surrogate",
                    "Surrogate result.",
                    {},
                    frozenset({"demo.run"}),
                    surrogate_handler,
                ),
                ToolSpec(
                    "demo.fail",
                    "Failing tool.",
                    {},
                    frozenset({"demo.run"}),
                    fail_handler,
                ),
            ),
        )
        runtime = ToolRuntime()
        start_plugin(runtime, spec)
        adapter = ToolInterfaceAdapter(runtime)
        auth = Authorization.of("demo.run")

        huge = _request(
            "invoke",
            "m-huge",
            request_id="req-huge",
            tool_id="demo.huge",
            arguments={},
        )
        raw_huge = adapter.handle(json.dumps(huge), auth)
        self.assertLess(len(raw_huge), 1000)
        response_huge = self._decode(raw_huge)
        self.assertFalse(response_huge["ok"])
        self.assertEqual(
            response_huge["error"]["code"], "RESPONSE_SERIALIZATION_FAILED"
        )
        self.assertNotEqual(
            response_huge["error"]["code"], "TOOL_FAILED"
        )
        self.assertEqual(response_huge["request_id"], "req-huge")
        self.assertEqual(calls["huge"], 1)
        retry_huge = self._decode(
            adapter.handle(
                json.dumps({**huge, "message_id": "m-huge-retry"}), auth
            )
        )
        self.assertEqual(
            retry_huge["error"]["code"], "RESPONSE_SERIALIZATION_FAILED"
        )
        self.assertEqual(calls["huge"], 1)
        huge_query = self._decode(
            adapter.handle(
                json.dumps(
                    _request(
                        "query_receipt",
                        "m-huge-query",
                        request_id="req-huge",
                        tool_id="demo.huge",
                    )
                ),
                auth,
            )
        )
        self.assertTrue(huge_query["ok"])
        self.assertEqual(
            (huge_query["result"]["state"], huge_query["result"]["code"]),
            ("terminal", "OK"),
        )
        self.assertFalse(huge_query["result"]["result_available"])

        surrogate = _request(
            "invoke",
            "m-surrogate",
            request_id="req-surrogate",
            tool_id="demo.surrogate",
            arguments={},
        )
        surrogate_response = self._decode(
            adapter.handle(json.dumps(surrogate), auth)
        )
        self.assertEqual(
            surrogate_response["error"]["code"],
            "RESPONSE_SERIALIZATION_FAILED",
        )
        self.assertEqual(calls["surrogate"], 1)
        surrogate_retry = self._decode(
            adapter.handle(
                json.dumps({**surrogate, "message_id": "m-surrogate-retry"}),
                auth,
            )
        )
        self.assertEqual(
            surrogate_retry["error"]["code"],
            "RESPONSE_SERIALIZATION_FAILED",
        )
        self.assertEqual(calls["surrogate"], 1)

        failing = self._decode(
            adapter.handle(
                json.dumps(
                    _request(
                        "invoke",
                        "m-fail",
                        request_id="req-fail",
                        tool_id="demo.fail",
                        arguments={},
                    )
                ),
                auth,
            )
        )
        self.assertTrue(failing["ok"])
        self.assertIsNone(failing["error"])
        self.assertEqual(
            (failing["result"]["status"], failing["result"]["code"]),
            ("failed", "TOOL_FAILED"),
        )
        self.assertEqual(calls["fail"], 1)

    def test_sqlite_restart_query_terminal_and_unknown_via_adapter(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            db = Path(temp_dir) / "adapter.sqlite3"
            calls1: list[int] = []
            calls2: list[int] = []

            def handler1(arguments: dict[str, Any], context: Any) -> Any:
                calls1.append(arguments["value"])
                if arguments["value"] == 9:
                    raise RuntimeError("synthetic failure")
                return {"value": arguments["value"]}

            runtime1 = ToolRuntime(store=SqliteStore(db))
            start_plugin(
                runtime1,
                make_spec(
                    handler=handler1,
                    parameters={"value": ParamSpec("integer")},
                ),
            )
            adapter1 = ToolInterfaceAdapter(runtime1)
            auth = Authorization.of("demo.run")
            success_request = _request(
                "invoke",
                "m-persist",
                request_id="req-persist",
                tool_id="demo.count",
                arguments={"value": 1},
            )
            first = self._decode(
                adapter1.handle(json.dumps(success_request), auth)
            )
            self.assertEqual(
                (first["result"]["status"], first["result"]["code"]),
                ("ok", "OK"),
            )
            failed_call = self._decode(
                adapter1.handle(
                    json.dumps(
                        _request(
                            "invoke",
                            "m-persist-fail",
                            request_id="req-persist-fail",
                            tool_id="demo.count",
                            arguments={"value": 9},
                        )
                    ),
                    auth,
                )
            )
            self.assertEqual(
                (failed_call["result"]["status"], failed_call["result"]["code"]),
                ("failed", "TOOL_FAILED"),
            )
            self.assertEqual(calls1, [1, 9])

            runtime2 = ToolRuntime(store=SqliteStore(db))
            start_plugin(
                runtime2,
                make_spec(
                    handler=lambda args, ctx: calls2.append(args["value"])
                    or {"value": args["value"]},
                    parameters={"value": ParamSpec("integer")},
                ),
            )
            adapter2 = ToolInterfaceAdapter(runtime2)
            query = self._decode(
                adapter2.handle(
                    json.dumps(
                        _request(
                            "query_receipt",
                            "m-query-persist",
                            request_id="req-persist",
                            tool_id="demo.count",
                        )
                    ),
                    auth,
                )
            )
            self.assertEqual(
                (
                    query["result"]["state"],
                    query["result"]["status"],
                    query["result"]["code"],
                    query["result"]["result_available"],
                ),
                ("terminal", "ok", "OK", False),
            )
            replayed = self._decode(
                adapter2.handle(
                    json.dumps({**success_request, "message_id": "m-replay"}),
                    auth,
                )
            )
            self.assertEqual(
                (
                    replayed["result"]["status"],
                    replayed["result"]["code"],
                    replayed["result"]["result"],
                ),
                ("terminal_summary", "OK", None),
            )
            failed_query = self._decode(
                adapter2.handle(
                    json.dumps(
                        _request(
                            "query_receipt",
                            "m-query-fail",
                            request_id="req-persist-fail",
                            tool_id="demo.count",
                        )
                    ),
                    auth,
                )
            )
            self.assertEqual(
                (failed_query["result"]["status"], failed_query["result"]["code"]),
                ("failed", "TOOL_FAILED"),
            )
            failed_replay = self._decode(
                adapter2.handle(
                    json.dumps(
                        _request(
                            "invoke",
                            "m-replay-fail",
                            request_id="req-persist-fail",
                            tool_id="demo.count",
                            arguments={"value": 9},
                        )
                    ),
                    auth,
                )
            )
            self.assertEqual(
                (failed_replay["result"]["status"], failed_replay["result"]["code"]),
                ("terminal_summary", "TOOL_FAILED"),
            )
            self.assertEqual(calls2, [])

            digest = hashlib.sha256(b'{"value":2}').hexdigest()
            claim = SqliteStore(db).claim("req-unknown", "demo.count", digest)
            self.assertEqual(claim.kind, "claimed")
            unknown = _request(
                "invoke",
                "m-unknown",
                request_id="req-unknown",
                tool_id="demo.count",
                arguments={"value": 2},
            )
            unknown_response = self._decode(
                adapter2.handle(json.dumps(unknown), auth)
            )
            self.assertEqual(
                (
                    unknown_response["result"]["status"],
                    unknown_response["result"]["code"],
                ),
                ("unknown", "OUTCOME_UNKNOWN"),
            )
            unknown_query = self._decode(
                adapter2.handle(
                    json.dumps(
                        _request(
                            "query_receipt",
                            "m-query-unknown",
                            request_id="req-unknown",
                            tool_id="demo.count",
                        )
                    ),
                    auth,
                )
            )
            self.assertEqual(
                (
                    unknown_query["result"]["state"],
                    unknown_query["result"]["code"],
                ),
                ("unknown", "OUTCOME_UNKNOWN"),
            )
            unknown_retry = self._decode(
                adapter2.handle(
                    json.dumps({**unknown, "message_id": "m-unknown-retry"}),
                    auth,
                )
            )
            self.assertEqual(unknown_retry["result"]["code"], "OUTCOME_UNKNOWN")
            self.assertEqual(calls1, [1, 9])
            self.assertEqual(calls2, [])


if __name__ == "__main__":
    unittest.main()
