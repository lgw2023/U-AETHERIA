from __future__ import annotations

import json
import math
import sys
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Callable
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from tools_runtime import (  # noqa: E402
    Authorization,
    CancellationToken,
    ParamSpec,
    PluginSpec,
    ToolReceipt,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
)
import tools_runtime.runtime as runtime_module  # noqa: E402
from durable_test_support import ControlledRuntimeClock  # noqa: E402


def _async_call(fn: Callable[[], Any]) -> tuple[threading.Thread, dict[str, Any]]:
    box: dict[str, Any] = {"done": threading.Event()}

    def target() -> None:
        try:
            box["receipt"] = fn()
        except BaseException as exc:  # surfaced by _join_call
            box["error"] = exc
        finally:
            box["done"].set()

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread, box


def _join_call(
    test: unittest.TestCase, thread: threading.Thread, box: dict[str, Any]
) -> Any:
    thread.join(3.0)
    test.assertFalse(thread.is_alive(), "worker caller thread did not finish")
    if "error" in box:
        raise box["error"]
    test.assertTrue(box["done"].is_set())
    return box["receipt"]


def _echo_spec(
    plugin_id: str = "demo",
    tool_id: str = "demo.echo",
    *,
    permissions: frozenset[str] = frozenset({"demo.write"}),
    handler: Callable[..., Any] | None = None,
    parameters: dict[str, ParamSpec] | None = None,
    default_timeout_s: float = 2.0,
) -> PluginSpec:
    if parameters is None:
        parameters = {"text": ParamSpec("string", min_length=1, max_length=40)}
    if handler is None:
        handler = lambda args, context: dict(args)
    return PluginSpec(
        plugin_id=plugin_id,
        tools=(
            ToolSpec(
                tool_id=tool_id,
                description="Echo a value from memory.",
                parameters=parameters,
                permissions=permissions,
                handler=handler,
                default_timeout_s=default_timeout_s,
            ),
        ),
    )


class SlowPlugin:
    """Cooperative in-memory plugin whose slow tool can be timed out/cancelled."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.calls = 0
        self.cleaned = 0
        self.committed = 0
        self.started = threading.Event()
        self.hook_log: list[str] = []

    def _handler(self, arguments: dict[str, Any], context: Any) -> Any:
        with self.lock:
            self.calls += 1
        self.started.set()
        try:
            cancelled = context.cancellation.wait(float(arguments["delay"]))
            if cancelled:
                return None
            with self.lock:
                self.committed += 1
            return {"committed": True}
        finally:
            with self.lock:
                self.cleaned += 1

    def on_start(self) -> None:
        self.hook_log.append("start")

    def on_disable(self) -> None:
        self.hook_log.append("disable")

    def on_uninstall(self) -> None:
        self.hook_log.append("uninstall")

    def spec(self, plugin_id: str = "slow") -> PluginSpec:
        return PluginSpec(
            plugin_id=plugin_id,
            tools=(
                ToolSpec(
                    tool_id=f"{plugin_id}.wait",
                    description="Wait cooperatively in memory.",
                    parameters={
                        "delay": ParamSpec("number", min_value=0, max_value=5)
                    },
                    permissions=frozenset({"slow.run"}),
                    handler=self._handler,
                    default_timeout_s=2.0,
                ),
            ),
            on_start=self.on_start,
            on_disable=self.on_disable,
            on_uninstall=self.on_uninstall,
        )


class LifecycleTests(unittest.TestCase):
    def test_full_lifecycle_duplicate_ops_and_tool_lookup(self) -> None:
        runtime = ToolRuntime()
        calls: list[str] = []
        hooks: list[str] = []

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, str]:
            calls.append(arguments["text"])
            return {"text": arguments["text"]}

        spec = PluginSpec(
            plugin_id="demo",
            tools=(
                ToolSpec(
                    tool_id="demo.echo",
                    description="Echo.",
                    parameters={"text": ParamSpec("string", min_length=1)},
                    permissions=frozenset({"demo.write"}),
                    handler=handler,
                ),
            ),
            on_start=lambda: hooks.append("start"),
            on_disable=lambda: hooks.append("disable"),
            on_uninstall=lambda: hooks.append("uninstall"),
        )
        auth = Authorization.of("demo.write")
        request = ToolRequest("req-1", "demo.echo", {"text": "hello"})

        missing = runtime.invoke(request, auth)
        self.assertEqual((missing.status, missing.code), ("not_found", "TOOL_NOT_FOUND"))
        self.assertEqual(runtime.start_plugin("missing").code, "PLUGIN_NOT_FOUND")
        self.assertEqual(runtime.disable_plugin("missing").code, "PLUGIN_NOT_FOUND")
        self.assertEqual(runtime.uninstall_plugin("missing").code, "PLUGIN_NOT_FOUND")

        registered = runtime.register_plugin(spec)
        self.assertEqual(registered.status, "ok")
        self.assertEqual(registered.code, "PLUGIN_REGISTERED")
        self.assertEqual(registered.state, "registered")
        self.assertEqual(registered.tools, ("demo.echo",))

        before_start = runtime.invoke(request, auth)
        self.assertEqual(
            (before_start.status, before_start.code),
            ("unavailable", "TOOL_UNAVAILABLE"),
        )
        self.assertEqual(calls, [])

        duplicate_register = runtime.register_plugin(spec)
        self.assertEqual(duplicate_register.status, "error")
        self.assertEqual(duplicate_register.code, "PLUGIN_ALREADY_REGISTERED")
        self.assertEqual(duplicate_register.state, "registered")

        started = runtime.start_plugin("demo")
        self.assertEqual((started.status, started.code, started.state), ("ok", "STARTED", "running"))
        repeated_start = runtime.start_plugin("demo")
        self.assertEqual(
            (repeated_start.status, repeated_start.code),
            ("ok", "ALREADY_RUNNING"),
        )
        self.assertEqual(hooks, ["start"])

        ok = runtime.invoke(request, auth)
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        self.assertEqual(ok.result, {"text": "hello"})
        self.assertEqual(calls, ["hello"])

        disabled = runtime.disable_plugin("demo")
        self.assertEqual(
            (disabled.status, disabled.code, disabled.state),
            ("ok", "DISABLED", "disabled"),
        )
        self.assertEqual(hooks, ["start", "disable"])
        repeated_disable = runtime.disable_plugin("demo")
        self.assertEqual(
            (repeated_disable.status, repeated_disable.code),
            ("ok", "ALREADY_DISABLED"),
        )
        self.assertEqual(hooks, ["start", "disable"])

        while_disabled = runtime.invoke(ToolRequest("req-2", "demo.echo", {"text": "x"}), auth)
        self.assertEqual(
            (while_disabled.status, while_disabled.code),
            ("unavailable", "TOOL_UNAVAILABLE"),
        )
        self.assertEqual(calls, ["hello"])

        restarted = runtime.start_plugin("demo")
        self.assertEqual((restarted.status, restarted.code, restarted.state), ("ok", "STARTED", "running"))
        self.assertEqual(hooks, ["start", "disable", "start"])
        again = runtime.invoke(ToolRequest("req-3", "demo.echo", {"text": "again"}), auth)
        self.assertEqual((again.status, again.code), ("ok", "OK"))
        self.assertEqual(calls, ["hello", "again"])

        uninstalled = runtime.uninstall_plugin("demo")
        self.assertEqual(
            (uninstalled.status, uninstalled.code, uninstalled.state),
            ("ok", "UNINSTALLED", "uninstalled"),
        )
        self.assertEqual(hooks, ["start", "disable", "start", "disable", "uninstall"])
        repeated_uninstall = runtime.uninstall_plugin("demo")
        self.assertEqual(
            (repeated_uninstall.status, repeated_uninstall.code),
            ("ok", "ALREADY_UNINSTALLED"),
        )
        self.assertEqual(hooks, ["start", "disable", "start", "disable", "uninstall"])

        gone = runtime.invoke(ToolRequest("req-4", "demo.echo", {"text": "gone"}), auth)
        self.assertEqual((gone.status, gone.code), ("not_found", "TOOL_NOT_FOUND"))
        self.assertEqual(runtime.start_plugin("demo").code, "PLUGIN_UNINSTALLED")
        self.assertEqual(runtime.disable_plugin("demo").code, "PLUGIN_UNINSTALLED")
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_ALREADY_REGISTERED")

        reuse_tool = _echo_spec("other", "demo.echo")
        conflict = runtime.register_plugin(reuse_tool)
        self.assertEqual((conflict.status, conflict.code), ("error", "TOOL_ALREADY_REGISTERED"))
        self.assertEqual(runtime.start_plugin("other").code, "PLUGIN_NOT_FOUND")

        fresh = runtime.register_plugin(_echo_spec("fresh", "fresh.echo"))
        self.assertEqual(fresh.status, "ok")

    def test_disable_from_registered_does_not_call_disable_hook(self) -> None:
        runtime = ToolRuntime()
        hooks: list[str] = []
        spec = PluginSpec(
            plugin_id="idle",
            tools=(
                ToolSpec(
                    tool_id="idle.noop",
                    description="No-op.",
                    parameters={},
                    permissions=frozenset(),
                    handler=lambda args, context: "ok",
                ),
            ),
            on_disable=lambda: hooks.append("disable"),
            on_uninstall=lambda: hooks.append("uninstall"),
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        disabled = runtime.disable_plugin("idle")
        self.assertEqual((disabled.status, disabled.code, disabled.state), ("ok", "DISABLED", "disabled"))
        self.assertEqual(hooks, [])
        removed = runtime.uninstall_plugin("idle")
        self.assertEqual((removed.status, removed.code, removed.state), ("ok", "UNINSTALLED", "uninstalled"))
        self.assertEqual(hooks, ["uninstall"])

    def test_invalid_declarations_are_rejected_without_partial_registration(self) -> None:
        runtime = ToolRuntime()
        good_tool = ToolSpec(
            tool_id="probe.tool",
            description="Probe.",
            parameters={"text": ParamSpec("string")},
            permissions=frozenset({"probe.run"}),
            handler=lambda args, context: "ok",
        )
        bad_tool_specs: list[tuple[str, ToolSpec]] = [
            ("bad_tool_id", ToolSpec("1bad", "d", {}, frozenset(), lambda a, c: None)),
            ("empty_description", ToolSpec("probe.t", "  ", {}, frozenset(), lambda a, c: None)),
            ("non_callable_handler", ToolSpec("probe.t", "d", {}, frozenset(), None)),  # type: ignore[arg-type]
            ("permission_string", ToolSpec("probe.t", "d", {}, "probe.run", lambda a, c: None)),  # type: ignore[arg-type]
            ("empty_permission", ToolSpec("probe.t", "d", {}, frozenset({""}), lambda a, c: None)),
            ("bad_permission", ToolSpec("probe.t", "d", {}, frozenset({"bad perm"}), lambda a, c: None)),
            ("permission_mapping", ToolSpec("probe.t", "d", {}, {"probe.run": False}, lambda a, c: None)),  # type: ignore[arg-type]
            ("permission_mixed", ToolSpec("probe.t", "d", {}, ["probe.run", 123], lambda a, c: None)),  # type: ignore[arg-type]
            ("permission_generator", ToolSpec("probe.t", "d", {}, (p for p in ("probe.run",)), lambda a, c: None)),  # type: ignore[arg-type]
            ("zero_timeout", ToolSpec("probe.t", "d", {}, frozenset(), lambda a, c: None, 0)),
            ("negative_timeout", ToolSpec("probe.t", "d", {}, frozenset(), lambda a, c: None, -1)),
            ("nan_timeout", ToolSpec("probe.t", "d", {}, frozenset(), lambda a, c: None, float("nan"))),
            ("bool_timeout", ToolSpec("probe.t", "d", {}, frozenset(), lambda a, c: None, True)),  # type: ignore[arg-type]
            ("parameters_not_mapping", ToolSpec("probe.t", "d", [], frozenset(), lambda a, c: None)),  # type: ignore[arg-type]
            ("bad_kind", ToolSpec("probe.t", "d", {"x": ParamSpec("float")}, frozenset(), lambda a, c: None)),
            ("bad_required", ToolSpec("probe.t", "d", {"x": ParamSpec("string", required=1)}, frozenset(), lambda a, c: None)),  # type: ignore[arg-type]
            ("min_gt_max", ToolSpec("probe.t", "d", {"x": ParamSpec("integer", min_value=3, max_value=2)}, frozenset(), lambda a, c: None)),
            ("length_negative", ToolSpec("probe.t", "d", {"x": ParamSpec("string", min_length=-1)}, frozenset(), lambda a, c: None)),
            ("min_length_on_integer", ToolSpec("probe.t", "d", {"x": ParamSpec("integer", min_length=1)}, frozenset(), lambda a, c: None)),
            ("empty_choices", ToolSpec("probe.t", "d", {"x": ParamSpec("string", choices=())}, frozenset(), lambda a, c: None)),
            ("bad_choice_type", ToolSpec("probe.t", "d", {"x": ParamSpec("integer", choices=("a",))}, frozenset(), lambda a, c: None)),
            ("choices_on_array", ToolSpec("probe.t", "d", {"x": ParamSpec("array", choices=(["a"],), items=ParamSpec("string"))}, frozenset(), lambda a, c: None)),
            ("array_without_items", ToolSpec("probe.t", "d", {"x": ParamSpec("array")}, frozenset(), lambda a, c: None)),
            ("object_without_fields", ToolSpec("probe.t", "d", {"x": ParamSpec("object")}, frozenset(), lambda a, c: None)),
            ("nested_bad_kind", ToolSpec("probe.t", "d", {"x": ParamSpec("object", fields={"y": ParamSpec("bogus")})}, frozenset(), lambda a, c: None)),
            ("bad_field_name", ToolSpec("probe.t", "d", {"bad name": ParamSpec("string")}, frozenset(), lambda a, c: None)),
        ]
        for name, tool in bad_tool_specs:
            with self.subTest(tool_case=name):
                receipt = runtime.register_plugin(
                    PluginSpec(plugin_id="atomic", tools=(tool,))
                )
                self.assertEqual(receipt.status, "error")
                self.assertEqual(receipt.code, "INVALID_DECLARATION")
                self.assertEqual(runtime.start_plugin("atomic").code, "PLUGIN_NOT_FOUND")

        bad_plugins = [
            ("bad_plugin_id", PluginSpec("bad id", tools=(good_tool,))),
            ("empty_tools", PluginSpec("atomic", tools=())),
            ("tools_not_sequence", PluginSpec("atomic", tools=good_tool)),  # type: ignore[arg-type]
            ("bad_on_start", PluginSpec("atomic", tools=(good_tool,), on_start="no")),  # type: ignore[arg-type]
            ("bad_on_disable", PluginSpec("atomic", tools=(good_tool,), on_disable=1)),  # type: ignore[arg-type]
            ("bad_on_uninstall", PluginSpec("atomic", tools=(good_tool,), on_uninstall=False)),  # type: ignore[arg-type]
        ]
        for name, plugin in bad_plugins:
            with self.subTest(plugin_case=name):
                receipt = runtime.register_plugin(plugin)
                self.assertEqual(receipt.status, "error")
                self.assertEqual(receipt.code, "INVALID_DECLARATION")
                self.assertEqual(runtime.start_plugin("atomic").code, "PLUGIN_NOT_FOUND")

        duplicate_tool = PluginSpec(
            plugin_id="atomic",
            tools=(
                ToolSpec("atomic.same", "one", {}, frozenset(), lambda a, c: 1),
                ToolSpec("atomic.same", "two", {}, frozenset(), lambda a, c: 2),
            ),
        )
        duplicate = runtime.register_plugin(duplicate_tool)
        self.assertEqual((duplicate.status, duplicate.code), ("error", "INVALID_DECLARATION"))
        self.assertEqual(runtime.start_plugin("atomic").code, "PLUGIN_NOT_FOUND")

        valid = runtime.register_plugin(
            PluginSpec(
                plugin_id="atomic",
                tools=(
                    ToolSpec(
                        tool_id="probe.tool",
                        description="Probe.",
                        parameters={"text": ParamSpec("string")},
                        permissions=frozenset({"probe.run"}),
                        handler=lambda a, c: "ok",
                    ),
                ),
            )
        )
        self.assertEqual((valid.status, valid.code), ("ok", "PLUGIN_REGISTERED"))

        conflict_tool = runtime.register_plugin(
            PluginSpec(
                plugin_id="different",
                tools=(
                    ToolSpec("probe.tool", "duplicate id", {}, frozenset(), lambda a, c: 1),
                ),
            )
        )
        self.assertEqual(
            (conflict_tool.status, conflict_tool.code),
            ("error", "TOOL_ALREADY_REGISTERED"),
        )
        self.assertEqual(runtime.start_plugin("different").code, "PLUGIN_NOT_FOUND")

    def test_tool_permission_declaration_is_snapshotted_from_valid_collection(self) -> None:
        runtime = ToolRuntime()
        declared = ["snap.run"]
        spec = _echo_spec(
            plugin_id="snap",
            tool_id="snap.echo",
            permissions=declared,  # type: ignore[arg-type]
            parameters={},
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("snap").code, "STARTED")
        declared.clear()
        receipt = runtime.invoke(
            ToolRequest("req-snap", "snap.echo", {}),
            Authorization.of("snap.run"),
        )
        self.assertEqual((receipt.status, receipt.code), ("ok", "OK"))

    def test_start_and_disable_hook_failures_roll_back_and_are_sanitized(self) -> None:
        runtime = ToolRuntime()
        flags = {"start_fail": True, "disable_fail": False, "uninstall_fail": False}
        hook_log: list[str] = []

        def on_start() -> None:
            hook_log.append("start")
            if flags["start_fail"]:
                raise RuntimeError("SECRET_START_DETAIL")

        def on_disable() -> None:
            hook_log.append("disable")
            if flags["disable_fail"]:
                raise RuntimeError("SECRET_DISABLE_DETAIL")

        def on_uninstall() -> None:
            hook_log.append("uninstall")
            if flags["uninstall_fail"]:
                raise RuntimeError("SECRET_UNINSTALL_DETAIL")

        calls: list[str] = []
        spec = PluginSpec(
            plugin_id="flaky",
            tools=(
                ToolSpec(
                    tool_id="flaky.tool",
                    description="Flaky hooks.",
                    parameters={},
                    permissions=frozenset({"flaky.run"}),
                    handler=lambda args, context: calls.append("call") or "ok",
                ),
            ),
            on_start=on_start,
            on_disable=on_disable,
            on_uninstall=on_uninstall,
        )
        auth = Authorization.of("flaky.run")
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")

        failed_start = runtime.start_plugin("flaky")
        self.assertEqual(
            (failed_start.status, failed_start.code, failed_start.state),
            ("error", "PLUGIN_START_FAILED", "registered"),
        )
        self.assertNotIn("SECRET_START_DETAIL", json.dumps(failed_start.to_dict()))
        unavailable = runtime.invoke(ToolRequest("req-1", "flaky.tool", {}), auth)
        self.assertEqual(unavailable.code, "TOOL_UNAVAILABLE")
        self.assertEqual(calls, [])

        flags["start_fail"] = False
        started = runtime.start_plugin("flaky")
        self.assertEqual((started.status, started.code, started.state), ("ok", "STARTED", "running"))
        self.assertEqual(runtime.invoke(ToolRequest("req-2", "flaky.tool", {}), auth).code, "OK")
        self.assertEqual(calls, ["call"])

        flags["disable_fail"] = True
        failed_disable = runtime.disable_plugin("flaky")
        self.assertEqual(
            (failed_disable.status, failed_disable.code, failed_disable.state),
            ("error", "PLUGIN_DISABLE_FAILED", "disabled"),
        )
        self.assertNotIn("SECRET_DISABLE_DETAIL", json.dumps(failed_disable.to_dict()))
        self.assertEqual(
            runtime.invoke(ToolRequest("req-3", "flaky.tool", {}), auth).code,
            "TOOL_UNAVAILABLE",
        )
        repeated_disable = runtime.disable_plugin("flaky")
        self.assertEqual(
            (repeated_disable.status, repeated_disable.code),
            ("ok", "ALREADY_DISABLED"),
        )

        flags["start_fail"] = True
        failed_restart = runtime.start_plugin("flaky")
        self.assertEqual(
            (failed_restart.code, failed_restart.state),
            ("PLUGIN_START_FAILED", "disabled"),
        )
        flags["start_fail"] = False
        self.assertEqual(runtime.start_plugin("flaky").code, "STARTED")

        flags["disable_fail"] = False
        flags["uninstall_fail"] = True
        failed_uninstall = runtime.uninstall_plugin("flaky")
        self.assertEqual(
            (failed_uninstall.status, failed_uninstall.code, failed_uninstall.state),
            ("error", "PLUGIN_UNINSTALL_FAILED", "uninstalled"),
        )
        self.assertNotIn("SECRET_UNINSTALL_DETAIL", json.dumps(failed_uninstall.to_dict()))
        self.assertEqual(
            runtime.invoke(ToolRequest("req-4", "flaky.tool", {}), auth).code,
            "TOOL_NOT_FOUND",
        )
        hook_count = len(hook_log)
        repeated_uninstall = runtime.uninstall_plugin("flaky")
        self.assertEqual(
            (repeated_uninstall.status, repeated_uninstall.code),
            ("ok", "ALREADY_UNINSTALLED"),
        )
        self.assertEqual(len(hook_log), hook_count)

    def test_uninstall_runs_both_hooks_even_when_disable_hook_fails(self) -> None:
        runtime = ToolRuntime()
        hook_log: list[str] = []

        def on_disable() -> None:
            hook_log.append("disable")
            raise RuntimeError("SECRET_DISABLE")

        def on_uninstall() -> None:
            hook_log.append("uninstall")
            raise RuntimeError("SECRET_UNINSTALL")

        spec = PluginSpec(
            plugin_id="both-fail",
            tools=(
                ToolSpec(
                    "both.tool",
                    "Hook failures.",
                    {},
                    frozenset(),
                    lambda args, context: "ok",
                ),
            ),
            on_disable=on_disable,
            on_uninstall=on_uninstall,
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("both-fail").code, "STARTED")
        receipt = runtime.uninstall_plugin("both-fail")
        self.assertEqual(
            (receipt.status, receipt.code, receipt.state),
            ("error", "PLUGIN_UNINSTALL_FAILED", "uninstalled"),
        )
        self.assertEqual(hook_log, ["disable", "uninstall"])
        serialized = json.dumps(receipt.to_dict())
        self.assertNotIn("SECRET_DISABLE", serialized)
        self.assertNotIn("SECRET_UNINSTALL", serialized)


class InvocationTests(unittest.TestCase):
    def test_default_deny_and_cache_does_not_bypass_permissions(self) -> None:
        runtime = ToolRuntime()
        calls: list[str] = []

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
            calls.append("call")
            return {"ok": True}

        spec = _echo_spec(
            handler=handler,
            parameters={"text": ParamSpec("string")},
            permissions=frozenset({"demo.write"}),
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("demo").code, "STARTED")
        request = ToolRequest("req-auth", "demo.echo", {"text": "SECRET_ARG_VALUE"})

        denied = runtime.invoke(request, Authorization())
        self.assertEqual((denied.status, denied.code), ("denied", "PERMISSION_DENIED"))
        self.assertIsNone(denied.result)
        self.assertEqual(calls, [])
        serialized = json.dumps(denied.to_dict())
        self.assertNotIn("SECRET_ARG_VALUE", serialized)
        self.assertEqual(
            set(denied.to_dict()),
            {"request_id", "tool_id", "status", "code", "message", "result"},
        )

        self.assertEqual(
            runtime.invoke(request, Authorization.of("other.perm")).code,
            "PERMISSION_DENIED",
        )
        self.assertEqual(runtime.invoke(request, None).code, "PERMISSION_DENIED")  # type: ignore[arg-type]
        self.assertEqual(runtime.invoke(request, "demo.write").code, "PERMISSION_DENIED")  # type: ignore[arg-type]
        denied_invalid = runtime.invoke(
            ToolRequest("req-auth-invalid", "demo.echo", {"unexpected": "x"}),
            Authorization(),
        )
        self.assertEqual(denied_invalid.code, "PERMISSION_DENIED")
        self.assertEqual(calls, [])

        authorized = Authorization.of("demo.write")
        ok = runtime.invoke(request, authorized)
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        self.assertEqual(ok.result, {"ok": True})
        self.assertEqual(calls, ["call"])

        cached_then_denied = runtime.invoke(request, Authorization())
        self.assertEqual(
            (cached_then_denied.status, cached_then_denied.code),
            ("denied", "PERMISSION_DENIED"),
        )
        self.assertIsNone(cached_then_denied.result)
        self.assertEqual(calls, ["call"])

        cached = runtime.invoke(request, authorized)
        self.assertEqual((cached.status, cached.code), ("ok", "OK"))
        self.assertEqual(cached.result, {"ok": True})
        self.assertEqual(calls, ["call"])

        malformed_authorizations = [
            ("mapping_false", Authorization({"demo.write": False})),  # type: ignore[arg-type]
            ("mapping_true", Authorization({"demo.write": True})),  # type: ignore[arg-type]
            ("mixed_list", Authorization(["demo.write", 123])),  # type: ignore[arg-type]
            ("mixed_tuple", Authorization(("demo.write", ""))),  # type: ignore[arg-type]
            ("bare_string", Authorization("demo.write")),  # type: ignore[arg-type]
            ("factory_mixed", Authorization.of("demo.write", None)),  # type: ignore[arg-type]
        ]
        for name, malformed in malformed_authorizations:
            with self.subTest(malformed_auth=name):
                denied_cached = runtime.invoke(request, malformed)
                self.assertEqual(
                    (denied_cached.status, denied_cached.code),
                    ("denied", "PERMISSION_DENIED"),
                )
                self.assertIsNone(denied_cached.result)
                self.assertEqual(calls, ["call"])

        new_ok = runtime.invoke(
            ToolRequest("req-auth-2", "demo.echo", {"text": "next"}), authorized
        )
        self.assertEqual(new_ok.code, "OK")
        self.assertEqual(calls, ["call", "call"])

        no_permission_spec = _echo_spec(
            plugin_id="open",
            tool_id="open.echo",
            permissions=frozenset(),
            parameters={},
        )
        self.assertEqual(runtime.register_plugin(no_permission_spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("open").code, "STARTED")
        self.assertEqual(
            runtime.invoke(ToolRequest("req-open", "open.echo", {}), Authorization()).code,
            "OK",
        )
        self.assertEqual(
            runtime.invoke(ToolRequest("req-open-2", "open.echo", {}), None).code,  # type: ignore[arg-type]
            "PERMISSION_DENIED",
        )
        self.assertEqual(
            runtime.invoke(
                ToolRequest("req-open-3", "open.echo", {}),
                Authorization({"demo.write": False}),  # type: ignore[arg-type]
            ).code,
            "PERMISSION_DENIED",
        )

    def test_strict_parameter_validation_never_executes_handler(self) -> None:
        runtime = ToolRuntime()
        calls: list[dict[str, Any]] = []
        schema = {
            "name": ParamSpec("string", min_length=2, max_length=5),
            "count": ParamSpec("integer", required=False, min_value=1, max_value=3),
            "mode": ParamSpec("string", choices=("a", "b")),
            "flag": ParamSpec("boolean", required=False),
            "score": ParamSpec("number", required=False, min_value=0, max_value=10),
            "tags": ParamSpec(
                "array",
                required=False,
                max_length=2,
                items=ParamSpec("string", min_length=1),
            ),
            "meta": ParamSpec(
                "object",
                required=False,
                fields={"note": ParamSpec("string", max_length=4)},
            ),
        }

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
            calls.append(arguments)
            return {"accepted": True}

        spec = _echo_spec(
            handler=handler,
            parameters=schema,
            permissions=frozenset({"demo.write"}),
        )
        auth = Authorization.of("demo.write")
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("demo").code, "STARTED")

        invalid_args: list[tuple[str, Any]] = [
            ("not_mapping_list", []),
            ("not_mapping_none", None),
            ("not_mapping_string", "x"),
            ("missing_required", {"mode": "a"}),
            ("extra_field", {"name": "ab", "mode": "a", "extra": 1}),
            ("name_type", {"name": 123, "mode": "a"}),
            ("name_too_short", {"name": "a", "mode": "a"}),
            ("name_too_long", {"name": "abcdef", "mode": "a"}),
            ("count_low", {"name": "ab", "mode": "a", "count": 0}),
            ("count_high", {"name": "ab", "mode": "a", "count": 4}),
            ("count_bool", {"name": "ab", "mode": "a", "count": True}),
            ("count_float", {"name": "ab", "mode": "a", "count": 1.5}),
            ("count_string", {"name": "ab", "mode": "a", "count": "2"}),
            ("mode_not_choice", {"name": "ab", "mode": "c"}),
            ("flag_int", {"name": "ab", "mode": "a", "flag": 1}),
            ("score_low", {"name": "ab", "mode": "a", "score": -0.1}),
            ("score_high", {"name": "ab", "mode": "a", "score": 10.1}),
            ("score_nan", {"name": "ab", "mode": "a", "score": float("nan")}),
            ("score_inf", {"name": "ab", "mode": "a", "score": float("inf")}),
            ("score_bool", {"name": "ab", "mode": "a", "score": True}),
            ("tags_not_list", {"name": "ab", "mode": "a", "tags": "x"}),
            ("tags_bad_item", {"name": "ab", "mode": "a", "tags": ["ok", ""]}),
            ("tags_too_many", {"name": "ab", "mode": "a", "tags": ["a", "b", "c"]}),
            ("meta_not_mapping", {"name": "ab", "mode": "a", "meta": []}),
            ("meta_too_long", {"name": "ab", "mode": "a", "meta": {"note": "12345"}}),
            ("meta_unknown", {"name": "ab", "mode": "a", "meta": {"note": "ok", "x": 1}}),
            ("meta_wrong_type", {"name": "ab", "mode": "a", "meta": {"note": 1}}),
            ("non_string_key", {1: "x", "name": "ab", "mode": "a"}),
        ]
        for name, arguments in invalid_args:
            with self.subTest(case=name):
                receipt = runtime.invoke(
                    ToolRequest(f"req-{name}", "demo.echo", arguments), auth
                )
                self.assertEqual(
                    (receipt.status, receipt.code),
                    ("invalid", "INVALID_ARGUMENTS"),
                )
                self.assertIsNone(receipt.result)
                self.assertEqual(calls, [])
                self.assertNotIn("SECRET", json.dumps(receipt.to_dict()))

        reuse_invalid_id = runtime.invoke(
            ToolRequest("req-reused", "demo.echo", {"name": "a", "mode": "a"}),
            auth,
        )
        self.assertEqual(reuse_invalid_id.code, "INVALID_ARGUMENTS")
        valid = runtime.invoke(
            ToolRequest(
                "req-reused",
                "demo.echo",
                {
                    "name": "ab",
                    "mode": "b",
                    "count": 2,
                    "flag": False,
                    "score": 4.5,
                    "tags": ["x", "y"],
                    "meta": {"note": "ok"},
                },
            ),
            auth,
        )
        self.assertEqual((valid.status, valid.code), ("ok", "OK"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["count"], 2)
        self.assertEqual(calls[0]["meta"], {"note": "ok"})
        minimal = runtime.invoke(
            ToolRequest("req-minimal", "demo.echo", {"name": "ab", "mode": "a"}),
            auth,
        )
        self.assertEqual(minimal.code, "OK")
        self.assertEqual(calls[1], {"name": "ab", "mode": "a"})

    def test_handler_exception_is_generic_and_failure_retry_is_cached(self) -> None:
        runtime = ToolRuntime()
        calls = 0

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            nonlocal calls
            calls += 1
            raise ValueError("SECRET_HANDLER_DETAIL")

        spec = _echo_spec(
            handler=handler,
            parameters={"secret": ParamSpec("string")},
            permissions=frozenset({"demo.write"}),
        )
        auth = Authorization.of("demo.write")
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("demo").code, "STARTED")
        request = ToolRequest("req-fail", "demo.echo", {"secret": "SECRET_ARG_VALUE"})

        failed = runtime.invoke(request, auth)
        self.assertEqual((failed.status, failed.code), ("failed", "TOOL_FAILED"))
        self.assertEqual(failed.message, "Tool execution failed.")
        self.assertIsNone(failed.result)
        self.assertEqual(calls, 1)
        serialized = json.dumps(failed.to_dict())
        self.assertNotIn("SECRET_HANDLER_DETAIL", serialized)
        self.assertNotIn("SECRET_ARG_VALUE", serialized)

        retry = runtime.invoke(request, auth)
        self.assertEqual(retry, failed)
        self.assertEqual(calls, 1)

        denied = runtime.invoke(request, Authorization())
        self.assertEqual(denied.code, "PERMISSION_DENIED")
        self.assertEqual(calls, 1)

        new_request = runtime.invoke(
            ToolRequest("req-fail-2", "demo.echo", {"secret": "SECRET_ARG_VALUE"}),
            auth,
        )
        self.assertEqual(new_request.code, "TOOL_FAILED")
        self.assertEqual(calls, 2)

    def test_invalid_request_envelope_and_timeout_do_not_poison_request_id(self) -> None:
        runtime = ToolRuntime()
        calls: list[int] = []
        spec = _echo_spec(
            handler=lambda args, context: calls.append(args["value"]) or args["value"],
            parameters={"value": ParamSpec("integer", min_value=1, max_value=5)},
            permissions=frozenset(),
            default_timeout_s=2.0,
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("demo").code, "STARTED")
        auth = Authorization()

        cases = [
            ("not_request", "bad", None),
            ("bad_request_id", ToolRequest("bad id", "demo.echo", {"value": 1}), None),
            ("empty_request_id", ToolRequest("", "demo.echo", {"value": 1}), None),
            ("bad_tool_id", ToolRequest("req-1", "bad id", {"value": 1}), None),
            ("missing_tool", ToolRequest("req-1", "missing.tool", {"value": 1}), None),
            ("timeout_zero", ToolRequest("req-1", "demo.echo", {"value": 1}), 0),
            ("timeout_negative", ToolRequest("req-1", "demo.echo", {"value": 1}), -1),
            ("timeout_nan", ToolRequest("req-1", "demo.echo", {"value": 1}), float("nan")),
            ("timeout_inf", ToolRequest("req-1", "demo.echo", {"value": 1}), float("inf")),
            ("timeout_bool", ToolRequest("req-1", "demo.echo", {"value": 1}), True),
            ("timeout_string", ToolRequest("req-1", "demo.echo", {"value": 1}), "1"),
        ]
        for name, request, timeout_s in cases:
            with self.subTest(case=name):
                receipt = runtime.invoke(
                    request,  # type: ignore[arg-type]
                    auth,
                    timeout_s=timeout_s,  # type: ignore[arg-type]
                )
                expected = "TOOL_NOT_FOUND" if name == "missing_tool" else "INVALID_REQUEST"
                self.assertEqual(receipt.code, expected)
                self.assertEqual(calls, [])

        wrong_token = runtime.invoke(
            ToolRequest("req-1", "demo.echo", {"value": 1}),
            auth,
            cancel_token="token",  # type: ignore[arg-type]
        )
        self.assertEqual(wrong_token.code, "INVALID_REQUEST")
        self.assertEqual(calls, [])
        bad_args = runtime.invoke(ToolRequest("req-1", "demo.echo", []), auth)  # type: ignore[arg-type]
        self.assertEqual(bad_args.code, "INVALID_ARGUMENTS")
        self.assertEqual(calls, [])

        ok = runtime.invoke(ToolRequest("req-1", "demo.echo", {"value": 2}), auth)
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        self.assertEqual(ok.result, 2)
        self.assertEqual(calls, [2])

        not_found_request = runtime.invoke(
            ToolRequest("req-2", "demo.unknown", {"value": 1}), auth
        )
        self.assertEqual(
            (not_found_request.status, not_found_request.code),
            ("not_found", "TOOL_NOT_FOUND"),
        )
        self.assertEqual(
            set(not_found_request.to_dict()),
            {"request_id", "tool_id", "status", "code", "message", "result"},
        )

    def test_completed_retry_and_conflict_without_repeat_execution(self) -> None:
        runtime = ToolRuntime()
        calls: list[tuple[str, int]] = []
        other_calls: list[int] = []

        def first_handler(arguments: dict[str, Any], context: Any) -> dict[str, int]:
            calls.append(("first", arguments["value"]))
            return {"value": arguments["value"], "calls": len(calls)}

        spec = PluginSpec(
            plugin_id="idem",
            tools=(
                ToolSpec(
                    "idem.first",
                    "First tool.",
                    {"value": ParamSpec("integer")},
                    frozenset({"idem.run"}),
                    first_handler,
                ),
                ToolSpec(
                    "idem.other",
                    "Other tool.",
                    {"value": ParamSpec("integer")},
                    frozenset({"idem.run"}),
                    lambda args, context: other_calls.append(args["value"]) or "other",
                ),
            ),
        )
        auth = Authorization.of("idem.run")
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("idem").code, "STARTED")
        request = ToolRequest("req-idem", "idem.first", {"value": 1})

        first = runtime.invoke(request, auth)
        self.assertEqual((first.status, first.code, first.result), ("ok", "OK", {"value": 1, "calls": 1}))
        again = runtime.invoke(ToolRequest("req-idem", "idem.first", {"value": 1}), auth)
        self.assertEqual(again, first)
        self.assertEqual(len(calls), 1)

        different_args = runtime.invoke(
            ToolRequest("req-idem", "idem.first", {"value": 2}), auth
        )
        self.assertEqual(
            (different_args.status, different_args.code),
            ("conflict", "REQUEST_CONFLICT"),
        )
        self.assertIsNone(different_args.result)
        self.assertEqual(len(calls), 1)

        different_tool = runtime.invoke(
            ToolRequest("req-idem", "idem.other", {"value": 1}), auth
        )
        self.assertEqual(different_tool.code, "REQUEST_CONFLICT")
        self.assertEqual(other_calls, [])
        self.assertEqual(len(calls), 1)

        fresh_id = runtime.invoke(
            ToolRequest("req-idem-2", "idem.first", {"value": 1}), auth
        )
        self.assertEqual(fresh_id.result, {"value": 1, "calls": 2})
        self.assertEqual(len(calls), 2)

    def test_concurrent_duplicate_executes_once_and_conflict_is_immediate(self) -> None:
        runtime = ToolRuntime()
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
            return {"calls": current}

        spec = _echo_spec(
            handler=handler,
            parameters={"value": ParamSpec("integer")},
            permissions=frozenset({"demo.write"}),
            default_timeout_s=5.0,
        )
        auth = Authorization.of("demo.write")
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("demo").code, "STARTED")

        first_thread, first_box = _async_call(
            lambda: runtime.invoke(
                ToolRequest("req-concurrent", "demo.echo", {"value": 1}), auth
            )
        )
        self.assertTrue(started.wait(2.0))
        self.assertEqual(calls, 1)

        conflict = runtime.invoke(
            ToolRequest("req-concurrent", "demo.echo", {"value": 2}), auth
        )
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, 1)
        self.assertTrue(first_thread.is_alive())

        second_thread, second_box = _async_call(
            lambda: runtime.invoke(
                ToolRequest("req-concurrent", "demo.echo", {"value": 1}), auth
            )
        )
        second_thread.join(0.05)
        self.assertTrue(second_thread.is_alive())
        self.assertFalse(second_box["done"].is_set())
        self.assertEqual(calls, 1)

        release.set()
        first_receipt = _join_call(self, first_thread, first_box)
        second_receipt = _join_call(self, second_thread, second_box)
        self.assertEqual(first_receipt.status, "ok")
        self.assertEqual(second_receipt, first_receipt)
        self.assertEqual(first_receipt.result, {"calls": 1})
        self.assertIsNot(first_receipt.result, second_receipt.result)
        first_receipt.result["calls"] = 999
        self.assertEqual(second_receipt.result, {"calls": 1})
        self.assertEqual(calls, 1)

        after = runtime.invoke(
            ToolRequest("req-concurrent", "demo.echo", {"value": 1}), auth
        )
        self.assertEqual((after.status, after.code), ("ok", "OK"))
        self.assertEqual(after.result, {"calls": 1})
        self.assertEqual(calls, 1)

        other = runtime.invoke(
            ToolRequest("req-concurrent-2", "demo.echo", {"value": 1}), auth
        )
        self.assertEqual(other.result, {"calls": 2})
        self.assertEqual(calls, 2)


class ResultIsolationTests(unittest.TestCase):
    def test_success_result_is_snapshotted_and_isolated_for_each_receipt(self) -> None:
        runtime = ToolRuntime()
        payload: dict[str, Any] = {"nested": {"count": 1}, "items": ["a"]}
        calls = 0

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
            nonlocal calls
            calls += 1
            return payload

        spec = _echo_spec(
            plugin_id="snap",
            tool_id="snap.echo",
            permissions=frozenset(),
            parameters={},
            handler=handler,
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("snap").code, "STARTED")
        auth = Authorization()
        request = ToolRequest("req-snap-1", "snap.echo", {})
        expected = {"nested": {"count": 1}, "items": ["a"]}

        first = runtime.invoke(request, auth)
        self.assertEqual((first.status, first.code), ("ok", "OK"))
        self.assertEqual(first.result, expected)
        self.assertIsNot(first.result, payload)
        self.assertIsNot(first.result["nested"], payload["nested"])
        self.assertIsNot(first.result["items"], payload["items"])

        payload["nested"]["count"] = 99
        payload["items"].append("handler")
        cached_after_handler_mutation = runtime.invoke(request, auth)
        self.assertEqual(cached_after_handler_mutation.result, expected)
        self.assertEqual(calls, 1)

        first.result["nested"]["count"] = 777
        first.result["items"].append("caller")
        cached_after_caller_mutation = runtime.invoke(request, auth)
        self.assertEqual(cached_after_caller_mutation.result, expected)
        self.assertIsNot(cached_after_caller_mutation.result, first.result)
        self.assertEqual(calls, 1)

        second = runtime.invoke(ToolRequest("req-snap-2", "snap.echo", {}), auth)
        self.assertEqual(
            second.result, {"nested": {"count": 99}, "items": ["a", "handler"]}
        )
        self.assertEqual(calls, 2)
        payload["nested"]["count"] = 123
        second.result["nested"]["count"] = 456
        replay_second = runtime.invoke(
            ToolRequest("req-snap-2", "snap.echo", {}), auth
        )
        self.assertEqual(
            replay_second.result, {"nested": {"count": 99}, "items": ["a", "handler"]}
        )
        self.assertEqual(calls, 2)

    def test_unsupported_results_fail_once_and_supported_none_is_ok(self) -> None:
        runtime = ToolRuntime()
        none_calls = 0

        def none_handler(arguments: dict[str, Any], context: Any) -> None:
            nonlocal none_calls
            none_calls += 1
            return None

        none_spec = PluginSpec(
            plugin_id="res-none",
            tools=(
                ToolSpec(
                    "res-none.echo",
                    "Return None.",
                    {},
                    frozenset(),
                    none_handler,
                ),
            ),
        )
        self.assertEqual(runtime.register_plugin(none_spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("res-none").code, "STARTED")
        none_request = ToolRequest("req-none", "res-none.echo", {})
        none_receipt = runtime.invoke(none_request, Authorization())
        self.assertEqual(
            (none_receipt.status, none_receipt.code, none_receipt.result),
            ("ok", "OK", None),
        )
        self.assertEqual(
            runtime.invoke(none_request, Authorization()), none_receipt
        )
        self.assertEqual(none_calls, 1)

        class SecretResult:
            def __repr__(self) -> str:
                return "SECRET_RESULT_REPR"

        def cyclic_list() -> list[Any]:
            value: list[Any] = []
            value.append(value)
            return value

        unsupported = [
            ("tuple", lambda: (1, 2)),
            ("set", lambda: {1, 2}),
            ("dict_int_key", lambda: {1: "x"}),
            ("nan", lambda: float("nan")),
            ("infinity", lambda: float("inf")),
            ("custom_object", lambda: SecretResult()),
            ("cyclic_list", cyclic_list),
            ("nested_set", lambda: {"ok": [1, {2}]}),
        ]
        for name, factory in unsupported:
            with self.subTest(result_case=name):
                local_runtime = ToolRuntime()
                calls = 0

                def handler(
                    arguments: dict[str, Any],
                    context: Any,
                    result_factory: Callable[[], Any] = factory,
                ) -> Any:
                    nonlocal calls
                    calls += 1
                    return result_factory()

                spec = _echo_spec(
                    plugin_id="badres",
                    tool_id="badres.echo",
                    permissions=frozenset(),
                    parameters={},
                    handler=handler,
                )
                self.assertEqual(
                    local_runtime.register_plugin(spec).code, "PLUGIN_REGISTERED"
                )
                self.assertEqual(local_runtime.start_plugin("badres").code, "STARTED")
                request = ToolRequest("req-bad-result", "badres.echo", {})
                failed = local_runtime.invoke(request, Authorization())
                self.assertEqual(
                    (failed.status, failed.code, failed.message, failed.result),
                    ("failed", "TOOL_FAILED", "Tool execution failed.", None),
                )
                self.assertEqual(calls, 1)
                self.assertNotIn(
                    "SECRET_RESULT_REPR", json.dumps(failed.to_dict())
                )
                retry = local_runtime.invoke(request, Authorization())
                self.assertEqual(retry, failed)
                self.assertEqual(calls, 1)
                second = local_runtime.invoke(
                    ToolRequest("req-bad-result-2", "badres.echo", {}),
                    Authorization(),
                )
                self.assertEqual((second.status, second.code), ("failed", "TOOL_FAILED"))
                self.assertEqual(calls, 2)


class TimeoutSafetyTests(unittest.TestCase):
    def test_timeout_bounds_reject_unsafe_values_without_poisoning_state(self) -> None:
        huge_int = 10**1000
        huge_float = 1e308
        over_limit = math.nextafter(threading.TIMEOUT_MAX, math.inf)
        invalid_values = [
            ("huge_int", huge_int),
            ("huge_float", huge_float),
            ("over_limit", over_limit),
            ("infinity", math.inf),
            ("nan", math.nan),
            ("zero", 0),
            ("negative", -1),
            ("bool", True),
            ("string", "1"),
        ]
        for name, value in invalid_values:
            with self.subTest(cleanup_grace=name):
                with self.assertRaises(ValueError):
                    ToolRuntime(cleanup_grace_s=value)  # type: ignore[arg-type]

        boundary_runtime = ToolRuntime(cleanup_grace_s=threading.TIMEOUT_MAX)
        boundary_spec = _echo_spec(
            plugin_id="bounds",
            tool_id="bounds.echo",
            permissions=frozenset(),
            parameters={},
        )
        self.assertEqual(
            boundary_runtime.register_plugin(boundary_spec).code, "PLUGIN_REGISTERED"
        )
        self.assertEqual(boundary_runtime.start_plugin("bounds").code, "STARTED")
        at_limit = boundary_runtime.invoke(
            ToolRequest("req-max-timeout", "bounds.echo", {}),
            Authorization(),
            timeout_s=threading.TIMEOUT_MAX,
        )
        self.assertEqual((at_limit.status, at_limit.code), ("ok", "OK"))
        self.assertEqual(boundary_runtime.disable_plugin("bounds").code, "DISABLED")

        declaration_runtime = ToolRuntime()
        for name, value in invalid_values:
            with self.subTest(default_timeout=name):
                spec = PluginSpec(
                    plugin_id="bad-timeout",
                    tools=(
                        ToolSpec(
                            "bad-timeout.echo",
                            "Invalid default timeout.",
                            {},
                            frozenset(),
                            lambda args, context: "ok",
                            value,  # type: ignore[arg-type]
                        ),
                    ),
                )
                receipt = declaration_runtime.register_plugin(spec)
                self.assertEqual(
                    (receipt.status, receipt.code),
                    ("error", "INVALID_DECLARATION"),
                )
                self.assertEqual(
                    declaration_runtime.start_plugin("bad-timeout").code,
                    "PLUGIN_NOT_FOUND",
                )

        runtime = ToolRuntime()
        calls: list[int] = []
        spec = _echo_spec(
            plugin_id="call-bounds",
            tool_id="call-bounds.echo",
            permissions=frozenset(),
            parameters={},
            handler=lambda args, context: calls.append(1) or "ok",
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("call-bounds").code, "STARTED")
        for name, value in invalid_values:
            with self.subTest(call_timeout=name):
                receipt = runtime.invoke(
                    ToolRequest("req-bad-timeout", "call-bounds.echo", {}),
                    Authorization(),
                    timeout_s=value,  # type: ignore[arg-type]
                )
                self.assertEqual(
                    (receipt.status, receipt.code),
                    ("invalid", "INVALID_REQUEST"),
                )
                self.assertIsNone(receipt.result)
                self.assertEqual(calls, [])

        valid = runtime.invoke(
            ToolRequest("req-bad-timeout", "call-bounds.echo", {}),
            Authorization(),
            timeout_s=1.0,
        )
        self.assertEqual((valid.status, valid.code), ("ok", "OK"))
        self.assertEqual(calls, [1])
        disable_thread, disable_box = _async_call(
            lambda: runtime.disable_plugin("call-bounds")
        )
        disabled = _join_call(self, disable_thread, disable_box)
        self.assertEqual((disabled.status, disabled.code), ("ok", "DISABLED"))

    def test_worker_starting_after_deadline_times_out_without_handler(self) -> None:
        runtime = ToolRuntime()
        calls: list[str] = []

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, bool]:
            calls.append("called")
            return {"ok": True}

        spec = _echo_spec(
            plugin_id="late-start",
            tool_id="late-start.echo",
            permissions=frozenset(),
            parameters={},
            handler=handler,
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("late-start").code, "STARTED")
        main_thread = threading.current_thread()

        def fake_monotonic() -> float:
            return 0.0 if threading.current_thread() is main_thread else 1000.0

        with mock.patch.object(runtime_module, "_monotonic", fake_monotonic):
            receipt = runtime.invoke(
                ToolRequest("req-late-start", "late-start.echo", {}),
                Authorization(),
                timeout_s=5.0,
            )
            retry = runtime.invoke(
                ToolRequest("req-late-start", "late-start.echo", {}),
                Authorization(),
                timeout_s=5.0,
            )
        self.assertEqual((receipt.status, receipt.code), ("timeout", "TIMEOUT"))
        self.assertIsNone(receipt.result)
        self.assertEqual(retry, receipt)
        self.assertEqual(calls, [])

    def test_worker_completing_after_deadline_times_out_before_caller_lock(self) -> None:
        runtime = ToolRuntime()
        calls: list[str] = []
        handler_started = threading.Event()
        release = threading.Event()
        owner_in_wait = threading.Event()
        self.addCleanup(release.set)
        clock = [0.0]
        owner = {"tid": None}
        counts: dict[int, int] = {}
        counts_lock = threading.Lock()

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, bool]:
            calls.append("called")
            handler_started.set()
            release.wait(3.0)
            return {"ok": True}

        spec = _echo_spec(
            plugin_id="late-finish",
            tool_id="late-finish.echo",
            permissions=frozenset(),
            parameters={},
            handler=handler,
            default_timeout_s=5.0,
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("late-finish").code, "STARTED")

        def fake_monotonic() -> float:
            tid = threading.get_ident()
            with counts_lock:
                counts[tid] = counts.get(tid, 0) + 1
                count = counts[tid]
            value = clock[0]
            if owner["tid"] == tid and count >= 2:
                owner_in_wait.set()
            return value

        def call() -> Any:
            owner["tid"] = threading.get_ident()
            return runtime.invoke(
                ToolRequest("req-late-finish", "late-finish.echo", {}),
                Authorization(),
                timeout_s=5.0,
            )

        with mock.patch.object(runtime_module, "_monotonic", fake_monotonic):
            thread, box = _async_call(call)
            self.assertTrue(handler_started.wait(2.0))
            self.assertTrue(owner_in_wait.wait(2.0))
            clock[0] = 10.0
            release.set()
            receipt = _join_call(self, thread, box)
            retry = runtime.invoke(
                ToolRequest("req-late-finish", "late-finish.echo", {}),
                Authorization(),
                timeout_s=5.0,
            )
        self.assertEqual((receipt.status, receipt.code), ("timeout", "TIMEOUT"))
        self.assertIsNone(receipt.result)
        self.assertEqual(retry, receipt)
        self.assertEqual(calls, ["called"])


class TimeoutCancellationTests(unittest.TestCase):
    def test_timeout_cleans_up_and_timeout_retry_is_cached(self) -> None:
        runtime = ToolRuntime()
        plugin = SlowPlugin()
        auth = Authorization.of("slow.run")
        self.assertEqual(runtime.register_plugin(plugin.spec()).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("slow").code, "STARTED")

        request = ToolRequest("req-timeout", "slow.wait", {"delay": 5.0})
        started_at = time.monotonic()
        with ControlledRuntimeClock() as clock:
            thread, box = _async_call(
                lambda: runtime.invoke(request, auth, timeout_s=0.05)
            )
            self.assertTrue(plugin.started.wait(2.0))
            self.assertEqual(plugin.calls, 1)
            clock.release()
            timed_out = _join_call(self, thread, box)
        elapsed = time.monotonic() - started_at
        self.assertEqual((timed_out.status, timed_out.code), ("timeout", "TIMEOUT"))
        self.assertIsNone(timed_out.result)
        self.assertLess(elapsed, 1.0)
        self.assertEqual(plugin.calls, 1)
        self.assertEqual(plugin.cleaned, 1)
        self.assertEqual(plugin.committed, 0)

        retried = runtime.invoke(request, auth, timeout_s=2.0)
        self.assertEqual(retried, timed_out)
        self.assertEqual(plugin.calls, 1)
        self.assertEqual(plugin.cleaned, 1)
        self.assertEqual(plugin.committed, 0)

        denied_retry = runtime.invoke(request, Authorization())
        self.assertEqual(denied_retry.code, "PERMISSION_DENIED")
        self.assertEqual(plugin.calls, 1)

        plugin.started.clear()
        short = runtime.invoke(
            ToolRequest("req-timeout-2", "slow.wait", {"delay": 0.01}),
            auth,
            timeout_s=1.0,
        )
        self.assertEqual((short.status, short.code), ("ok", "OK"))
        self.assertEqual(short.result, {"committed": True})
        self.assertEqual(plugin.calls, 2)
        self.assertEqual(plugin.cleaned, 2)
        self.assertEqual(plugin.committed, 1)

    def test_concurrent_duplicates_share_timeout_outcome_once(self) -> None:
        runtime = ToolRuntime()
        plugin = SlowPlugin()
        auth = Authorization.of("slow.run")
        self.assertEqual(runtime.register_plugin(plugin.spec()).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("slow").code, "STARTED")
        request = ToolRequest("req-dup-timeout", "slow.wait", {"delay": 5.0})

        with ControlledRuntimeClock() as clock:
            first_thread, first_box = _async_call(
                lambda: runtime.invoke(request, auth, timeout_s=0.05)
            )
            self.assertTrue(plugin.started.wait(2.0))
            self.assertEqual(plugin.calls, 1)
            second_thread, second_box = _async_call(
                lambda: runtime.invoke(request, auth, timeout_s=2.0)
            )
            second_thread.join(0.02)
            self.assertTrue(second_thread.is_alive())
            clock.release()
            first_receipt = _join_call(self, first_thread, first_box)
            second_receipt = _join_call(self, second_thread, second_box)
        self.assertEqual((first_receipt.status, first_receipt.code), ("timeout", "TIMEOUT"))
        self.assertEqual(second_receipt, first_receipt)
        self.assertEqual(plugin.calls, 1)
        self.assertEqual(plugin.cleaned, 1)
        self.assertEqual(plugin.committed, 0)

    def test_active_cancellation_before_and_during_call(self) -> None:
        runtime = ToolRuntime()
        plugin = SlowPlugin()
        auth = Authorization.of("slow.run")
        self.assertEqual(runtime.register_plugin(plugin.spec()).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("slow").code, "STARTED")

        token = CancellationToken()
        in_flight = ToolRequest("req-cancel", "slow.wait", {"delay": 5.0})
        thread, box = _async_call(
            lambda: runtime.invoke(in_flight, auth, timeout_s=5.0, cancel_token=token)
        )
        self.assertTrue(plugin.started.wait(2.0))
        token.cancel("user")
        cancelled = _join_call(self, thread, box)
        self.assertEqual((cancelled.status, cancelled.code), ("cancelled", "CANCELLED"))
        self.assertIsNone(cancelled.result)
        self.assertEqual(plugin.calls, 1)
        self.assertEqual(plugin.cleaned, 1)
        self.assertEqual(plugin.committed, 0)

        cached_retry = runtime.invoke(in_flight, auth, timeout_s=5.0)
        self.assertEqual(cached_retry, cancelled)
        self.assertEqual(plugin.calls, 1)
        self.assertEqual(plugin.cleaned, 1)

        pre_cancelled = CancellationToken()
        pre_cancelled.cancel("before")
        pre_request = ToolRequest("req-pre-cancel", "slow.wait", {"delay": 5.0})
        before = runtime.invoke(
            pre_request, auth, timeout_s=5.0, cancel_token=pre_cancelled
        )
        self.assertEqual((before.status, before.code), ("cancelled", "CANCELLED"))
        self.assertEqual(plugin.calls, 1)
        self.assertEqual(plugin.cleaned, 1)
        retry_pre = runtime.invoke(pre_request, auth, timeout_s=5.0)
        self.assertEqual(retry_pre, before)
        self.assertEqual(plugin.calls, 1)

        fresh = runtime.invoke(
            ToolRequest("req-after-cancel", "slow.wait", {"delay": 0.01}),
            auth,
            timeout_s=1.0,
        )
        self.assertEqual(fresh.code, "OK")
        self.assertEqual(plugin.calls, 2)
        self.assertEqual(plugin.cleaned, 2)
        self.assertEqual(plugin.committed, 1)

    def test_raise_if_cancelled_maps_to_cancelled_with_cleanup(self) -> None:
        runtime = ToolRuntime()
        started = threading.Event()
        cleaned = threading.Event()

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            started.set()
            try:
                context.cancellation.wait(2.0)
                context.cancellation.raise_if_cancelled()
                return {"unexpected": True}
            finally:
                cleaned.set()

        spec = _echo_spec(
            handler=handler,
            parameters={},
            permissions=frozenset(),
            default_timeout_s=3.0,
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("demo").code, "STARTED")
        token = CancellationToken()
        thread, box = _async_call(
            lambda: runtime.invoke(
                ToolRequest("req-raise-cancel", "demo.echo", {}),
                Authorization(),
                timeout_s=3.0,
                cancel_token=token,
            )
        )
        self.assertTrue(started.wait(2.0))
        token.cancel("user")
        receipt = _join_call(self, thread, box)
        self.assertEqual((receipt.status, receipt.code), ("cancelled", "CANCELLED"))
        self.assertTrue(cleaned.is_set())

    def test_uncooperative_handler_returns_after_grace_and_retry_is_cached(self) -> None:
        runtime = ToolRuntime(cleanup_grace_s=0.05)
        calls = 0
        effects = 0
        lock = threading.Lock()
        started = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        self.addCleanup(release.set)

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            nonlocal calls, effects
            with lock:
                calls += 1
            started.set()
            release.wait(2.0)
            with lock:
                effects += 1
            finished.set()
            return {"late": True}

        spec = _echo_spec(
            handler=handler,
            parameters={},
            permissions=frozenset(),
            default_timeout_s=5.0,
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("demo").code, "STARTED")
        request = ToolRequest("req-uncooperative", "demo.echo", {})
        started_at = time.monotonic()
        with ControlledRuntimeClock() as clock:
            thread, box = _async_call(
                lambda: runtime.invoke(
                    request, Authorization(), timeout_s=0.02
                )
            )
            self.assertTrue(started.wait(2.0))
            self.assertEqual(calls, 1)
            clock.release()
            timed_out = _join_call(self, thread, box)
        elapsed = time.monotonic() - started_at
        self.assertEqual((timed_out.status, timed_out.code), ("timeout", "TIMEOUT"))
        self.assertGreaterEqual(elapsed, 0.04)
        self.assertLess(elapsed, 1.0)
        self.assertEqual(calls, 1)
        self.assertFalse(finished.is_set())

        retry = runtime.invoke(request, Authorization(), timeout_s=2.0)
        self.assertEqual(retry, timed_out)
        self.assertEqual(calls, 1)

        release.set()
        self.assertTrue(finished.wait(2.0))
        self.assertEqual(effects, 1)


class LifecycleConcurrencyTests(unittest.TestCase):
    def test_disable_cancels_inflight_and_rejects_new_and_cached_calls(self) -> None:
        runtime = ToolRuntime()
        plugin = SlowPlugin()
        auth = Authorization.of("slow.run")
        self.assertEqual(runtime.register_plugin(plugin.spec()).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("slow").code, "STARTED")
        request = ToolRequest("req-inflight", "slow.wait", {"delay": 5.0})
        thread, box = _async_call(
            lambda: runtime.invoke(request, auth, timeout_s=5.0)
        )
        self.assertTrue(plugin.started.wait(2.0))

        disabled = runtime.disable_plugin("slow")
        self.assertEqual(
            (disabled.status, disabled.code, disabled.state),
            ("ok", "DISABLED", "disabled"),
        )
        self.assertEqual(plugin.hook_log, ["start", "disable"])
        receipt = _join_call(self, thread, box)
        self.assertEqual((receipt.status, receipt.code), ("cancelled", "PLUGIN_STOPPED"))
        self.assertEqual(plugin.calls, 1)
        self.assertEqual(plugin.cleaned, 1)
        self.assertEqual(plugin.committed, 0)

        new_call = runtime.invoke(
            ToolRequest("req-new", "slow.wait", {"delay": 0.01}), auth
        )
        self.assertEqual(new_call.code, "TOOL_UNAVAILABLE")
        cached_call = runtime.invoke(request, auth)
        self.assertEqual(cached_call.code, "TOOL_UNAVAILABLE")
        self.assertEqual(plugin.calls, 1)

        self.assertEqual(runtime.start_plugin("slow").code, "STARTED")
        restarted = runtime.invoke(
            ToolRequest("req-restart", "slow.wait", {"delay": 0.01}),
            auth,
            timeout_s=1.0,
        )
        self.assertEqual((restarted.status, restarted.code), ("ok", "OK"))
        self.assertEqual(plugin.calls, 2)
        self.assertEqual(plugin.committed, 1)

    def test_uninstall_cancels_inflight_runs_hooks_and_removes_tools(self) -> None:
        runtime = ToolRuntime()
        plugin = SlowPlugin()
        auth = Authorization.of("slow.run")
        self.assertEqual(runtime.register_plugin(plugin.spec()).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("slow").code, "STARTED")
        request = ToolRequest("req-uninstall", "slow.wait", {"delay": 5.0})
        thread, box = _async_call(
            lambda: runtime.invoke(request, auth, timeout_s=5.0)
        )
        self.assertTrue(plugin.started.wait(2.0))

        removed = runtime.uninstall_plugin("slow")
        self.assertEqual(
            (removed.status, removed.code, removed.state),
            ("ok", "UNINSTALLED", "uninstalled"),
        )
        self.assertEqual(plugin.hook_log, ["start", "disable", "uninstall"])
        receipt = _join_call(self, thread, box)
        self.assertEqual(receipt.code, "PLUGIN_STOPPED")
        self.assertEqual(plugin.calls, 1)
        self.assertEqual(plugin.cleaned, 1)
        self.assertEqual(plugin.committed, 0)

        self.assertEqual(
            runtime.invoke(ToolRequest("req-gone", "slow.wait", {"delay": 0.01}), auth).code,
            "TOOL_NOT_FOUND",
        )
        self.assertEqual(runtime.invoke(request, auth).code, "TOOL_NOT_FOUND")
        repeated = runtime.uninstall_plugin("slow")
        self.assertEqual(repeated.code, "ALREADY_UNINSTALLED")
        self.assertEqual(plugin.hook_log, ["start", "disable", "uninstall"])

    def test_transitional_lifecycle_is_busy_and_rejects_calls(self) -> None:
        runtime = ToolRuntime()
        hook_started = threading.Event()
        release_hook = threading.Event()
        self.addCleanup(release_hook.set)

        def on_disable() -> None:
            hook_started.set()
            release_hook.wait(3.0)

        spec = PluginSpec(
            plugin_id="busy",
            tools=(
                ToolSpec(
                    "busy.tool",
                    "Busy lifecycle.",
                    {},
                    frozenset(),
                    lambda args, context: "ok",
                ),
            ),
            on_disable=on_disable,
        )
        self.assertEqual(runtime.register_plugin(spec).code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("busy").code, "STARTED")
        disable_thread, disable_box = _async_call(lambda: runtime.disable_plugin("busy"))
        self.assertTrue(hook_started.wait(2.0))

        for operation in (
            lambda: runtime.start_plugin("busy"),
            lambda: runtime.disable_plugin("busy"),
            lambda: runtime.uninstall_plugin("busy"),
        ):
            receipt = operation()
            self.assertEqual(
                (receipt.status, receipt.code, receipt.state),
                ("error", "PLUGIN_BUSY", "disabling"),
            )
        during = runtime.invoke(ToolRequest("req-busy", "busy.tool", {}), Authorization())
        self.assertEqual(during.code, "TOOL_UNAVAILABLE")

        release_hook.set()
        disabled = _join_call(self, disable_thread, disable_box)
        self.assertEqual((disabled.status, disabled.code, disabled.state), ("ok", "DISABLED", "disabled"))


if __name__ == "__main__":
    unittest.main()
