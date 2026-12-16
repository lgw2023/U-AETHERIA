"""Pure in-memory demonstration of the tools runtime lifecycle and calls."""

from __future__ import annotations

import json
import threading
from typing import Any, Callable

from tools_runtime import (
    Authorization,
    CancellationToken,
    LifecycleReceipt,
    ParamSpec,
    PluginSpec,
    ToolContext,
    ToolReceipt,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
)


class DemoPlugin:
    """In-memory-only plugin; no files, network, clock, or OS side effects."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.remember_calls = 0
        self.remembered: list[tuple[str, int]] = []
        self.fail_calls = 0
        self.slow_calls = 0
        self.slow_cleaned = 0
        self.slow_committed = 0
        self.slow_started = threading.Event()
        self.lifecycle_log: list[str] = []

    def on_start(self) -> None:
        self.lifecycle_log.append("started")

    def on_disable(self) -> None:
        self.lifecycle_log.append("disabled")

    def on_uninstall(self) -> None:
        self.lifecycle_log.append("uninstalled")

    def remember(self, arguments: dict[str, Any], context: ToolContext) -> dict[str, Any]:
        with self.lock:
            self.remember_calls += 1
            self.remembered.append((arguments["value"], arguments.get("priority", 1)))
            total = len(self.remembered)
        return {"stored": arguments["value"], "total": total}

    def fail(self, arguments: dict[str, Any], context: ToolContext) -> Any:
        with self.lock:
            self.fail_calls += 1
        raise RuntimeError("internal detail must not reach callers")

    def slow(self, arguments: dict[str, Any], context: ToolContext) -> Any:
        with self.lock:
            self.slow_calls += 1
        self.slow_started.set()
        try:
            if context.cancellation.wait(float(arguments["delay"])):
                return None
            with self.lock:
                self.slow_committed += 1
            return {"committed": True}
        finally:
            with self.lock:
                self.slow_cleaned += 1

    def spec(self) -> PluginSpec:
        return PluginSpec(
            plugin_id="demo",
            tools=(
                ToolSpec(
                    tool_id="demo.remember",
                    description="Store a value in memory.",
                    parameters={
                        "value": ParamSpec("string", min_length=1, max_length=32),
                        "priority": ParamSpec(
                            "integer", required=False, min_value=1, max_value=5
                        ),
                    },
                    permissions=frozenset({"demo.write"}),
                    handler=self.remember,
                    default_timeout_s=1.0,
                ),
                ToolSpec(
                    tool_id="demo.fail",
                    description="Raise a sanitized example error.",
                    parameters={},
                    permissions=frozenset({"demo.write"}),
                    handler=self.fail,
                    default_timeout_s=1.0,
                ),
                ToolSpec(
                    tool_id="demo.slow",
                    description="Wait cooperatively until done or cancelled.",
                    parameters={"delay": ParamSpec("number", min_value=0, max_value=5)},
                    permissions=frozenset({"demo.read"}),
                    handler=self.slow,
                    default_timeout_s=2.0,
                ),
            ),
            on_start=self.on_start,
            on_disable=self.on_disable,
            on_uninstall=self.on_uninstall,
        )


def _emit(label: str, receipt: ToolReceipt | LifecycleReceipt) -> None:
    data = json.dumps(receipt.to_dict(), ensure_ascii=False, sort_keys=True)
    print(f"{label}: {data}")


def _call_in_thread(
    runtime: ToolRuntime,
    request: ToolRequest,
    authorization: Authorization,
    *,
    timeout_s: float | None = None,
    cancel_token: CancellationToken | None = None,
) -> tuple[threading.Thread, dict[str, Any]]:
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["receipt"] = runtime.invoke(
                request,
                authorization,
                timeout_s=timeout_s,
                cancel_token=cancel_token,
            )
        except BaseException as exc:
            box["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread, box


def _await(thread: threading.Thread, box: dict[str, Any]) -> ToolReceipt:
    thread.join(3.0)
    if thread.is_alive():
        raise RuntimeError("example call did not finish in time")
    if "error" in box:
        raise box["error"]
    return box["receipt"]


def main() -> None:
    runtime = ToolRuntime(cleanup_grace_s=0.1)
    plugin = DemoPlugin()
    auth = Authorization.of("demo.write", "demo.read")

    _emit("register", runtime.register_plugin(plugin.spec()))
    _emit(
        "call before start",
        runtime.invoke(
            ToolRequest("req-before-start", "demo.remember", {"value": "nope"}), auth
        ),
    )
    _emit("start", runtime.start_plugin("demo"))

    remember_request = ToolRequest(
        "req-remember-1", "demo.remember", {"value": "alpha", "priority": 2}
    )
    _emit("remember", runtime.invoke(remember_request, auth))
    _emit("remember retry (cached)", runtime.invoke(remember_request, auth))
    _emit(
        "permission denied",
        runtime.invoke(
            ToolRequest("req-denied", "demo.remember", {"value": "beta"}),
            Authorization(),
        ),
    )
    _emit(
        "invalid arguments",
        runtime.invoke(
            ToolRequest("req-invalid", "demo.remember", {"value": ""}), auth
        ),
    )
    _emit(
        "same request id, different arguments",
        runtime.invoke(
            ToolRequest("req-remember-1", "demo.remember", {"value": "other"}), auth
        ),
    )
    _emit(
        "handler failure",
        runtime.invoke(ToolRequest("req-fail", "demo.fail", {}), auth),
    )

    timeout_request = ToolRequest("req-timeout", "demo.slow", {"delay": 2.0})
    _emit("timeout", runtime.invoke(timeout_request, auth, timeout_s=0.03))
    _emit(
        "timeout retry (cached)",
        runtime.invoke(timeout_request, auth, timeout_s=1.0),
    )

    plugin.slow_started.clear()
    token = CancellationToken()
    cancel_thread, cancel_box = _call_in_thread(
        runtime,
        ToolRequest("req-cancel", "demo.slow", {"delay": 2.0}),
        auth,
        timeout_s=3.0,
        cancel_token=token,
    )
    if not plugin.slow_started.wait(2.0):
        raise RuntimeError("slow handler did not start")
    token.cancel("user")
    _emit("active cancel", _await(cancel_thread, cancel_box))

    plugin.slow_started.clear()
    inflight_thread, inflight_box = _call_in_thread(
        runtime,
        ToolRequest("req-disable-inflight", "demo.slow", {"delay": 2.0}),
        auth,
        timeout_s=3.0,
    )
    if not plugin.slow_started.wait(2.0):
        raise RuntimeError("slow handler did not start")
    _emit("disable with in-flight call", runtime.disable_plugin("demo"))
    _emit("in-flight call outcome", _await(inflight_thread, inflight_box))
    _emit(
        "call while disabled",
        runtime.invoke(
            ToolRequest("req-disabled", "demo.remember", {"value": "blocked"}), auth
        ),
    )

    _emit("restart", runtime.start_plugin("demo"))
    _emit(
        "remember after restart",
        runtime.invoke(
            ToolRequest("req-remember-2", "demo.remember", {"value": "gamma"}),
            auth,
        ),
    )
    _emit("uninstall", runtime.uninstall_plugin("demo"))
    _emit("repeat uninstall", runtime.uninstall_plugin("demo"))
    _emit(
        "call after uninstall",
        runtime.invoke(
            ToolRequest("req-gone", "demo.remember", {"value": "gone"}), auth
        ),
    )

    summary = {
        "remember_calls": plugin.remember_calls,
        "remembered": plugin.remembered,
        "fail_calls": plugin.fail_calls,
        "slow_calls": plugin.slow_calls,
        "slow_cleaned": plugin.slow_cleaned,
        "slow_committed": plugin.slow_committed,
        "lifecycle_log": plugin.lifecycle_log,
    }
    print("in-memory state:", json.dumps(summary, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
