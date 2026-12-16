"""Local synthetic example combining Manifest loading and async tasks."""

from __future__ import annotations

import json
import threading
from typing import Any

from tools_runtime import (
    AsyncTaskManager,
    Authorization,
    ManifestHookBinding,
    ManifestLoader,
    ManifestPluginBinding,
    ManifestToolBinding,
    ToolRequest,
    ToolRuntime,
)


def _show(label: str, value: Any) -> None:
    if hasattr(value, "to_dict"):
        value = value.to_dict()
    print(f"{label}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}")


def main() -> int:
    lifecycle: list[str] = []
    echo_calls: list[str] = []
    wait_calls: list[int] = []
    wait_started = threading.Event()

    def echo_handler(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
        echo_calls.append(arguments["text"])
        return {"text": arguments["text"], "count": len(echo_calls)}

    def wait_handler(arguments: dict[str, Any], context: Any) -> Any:
        wait_calls.append(1)
        wait_started.set()
        if context.cancellation.wait(5.0):
            return None
        return {"committed": True}

    manifest = {
        "manifest_version": 1,
        "plugin": {"id": "p0.demo", "version": "1.0.0"},
        "compatibility": {
            "runtime_api_min": 1,
            "runtime_api_max": 1,
        },
        "tools": [
            {
                "id": "p0.echo",
                "description": "Echo synthetic text in memory.",
                "binding": "echo",
                "permissions": ["p0.run"],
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
            },
            {
                "id": "p0.wait",
                "description": "Wait cooperatively until cancelled.",
                "binding": "wait",
                "permissions": ["p0.run"],
                "parameters": {
                    "type": "object",
                    "unknown_fields": "reject",
                    "fields": {},
                },
                "default_timeout_s": 2.0,
            },
        ],
        "hooks": {
            "on_start": "start",
            "on_disable": "disable",
            "on_uninstall": "uninstall",
        },
    }
    binding = ManifestPluginBinding(
        plugin_id="p0.demo",
        plugin_version="1.0.0",
        tools={
            "echo": ManifestToolBinding(
                tool_id="p0.echo",
                permissions=frozenset({"p0.run"}),
                handler=echo_handler,
            ),
            "wait": ManifestToolBinding(
                tool_id="p0.wait",
                permissions=frozenset({"p0.run"}),
                handler=wait_handler,
            ),
        },
        hooks={
            "start": ManifestHookBinding(
                "on_start",
                lambda: lifecycle.append("start")
            ),
            "disable": ManifestHookBinding(
                "on_disable",
                lambda: lifecycle.append("disable")
            ),
            "uninstall": ManifestHookBinding(
                "on_uninstall",
                lambda: lifecycle.append("uninstall")
            ),
        },
    )

    runtime = ToolRuntime()
    loader = ManifestLoader(runtime)
    tampered = json.loads(json.dumps(manifest))
    tampered["tools"][0]["permissions"] = ["p0.admin"]
    rejected = loader.load_manifest(json.dumps(tampered), binding)
    _show("manifest permission mismatch", rejected)
    loaded = loader.load_manifest(json.dumps(manifest), binding)
    _show("manifest load", loaded)
    _show("start", runtime.start_plugin("p0.demo"))
    auth = Authorization.of("p0.run")
    _show(
        "catalog tool ids",
        [entry["tool_id"] for entry in runtime.list_tools(auth)],
    )

    manager = AsyncTaskManager(
        runtime,
        max_concurrency=1,
        max_queue_size=1,
        shutdown_timeout_s=1.0,
    )
    try:
        _show(
            "submit wait",
            manager.submit_task(
                ToolRequest("req-wait", "p0.wait", {}), auth
            ),
        )
        if not wait_started.wait(2.0):
            raise RuntimeError("wait handler did not start")
        queued = manager.submit_task(
            ToolRequest("req-queued", "p0.echo", {"text": "queued"}), auth
        )
        _show("queued task", queued)
        _show(
            "queue full",
            manager.submit_task(
                ToolRequest("req-full", "p0.echo", {"text": "full"}), auth
            ),
        )
        _show(
            "cancel queued",
            manager.cancel_task("req-queued", "p0.echo", auth),
        )
        _show(
            "cancel running",
            manager.cancel_task("req-wait", "p0.wait", auth),
        )
        _show(
            "wait terminal",
            manager.wait_task(
                "req-wait", "p0.wait", auth, timeout_s=3.0
            ),
        )
        _show(
            "submit echo",
            manager.submit_task(
                ToolRequest("req-echo", "p0.echo", {"text": "hello"}),
                auth,
            ),
        )
        echo_done = manager.wait_task(
            "req-echo", "p0.echo", auth, timeout_s=3.0
        )
        _show("echo terminal", echo_done)
        _show(
            "duplicate echo",
            manager.submit_task(
                ToolRequest("req-echo", "p0.echo", {"text": "hello"}),
                auth,
            ),
        )
        _show(
            "unauthorized query",
            manager.query_task(
                "req-echo", "p0.echo", Authorization()
            ),
        )
        _show("shutdown", manager.shutdown(timeout_s=1.0))
    finally:
        manager.shutdown(timeout_s=0.2)
    _show("disable", runtime.disable_plugin("p0.demo"))
    _show("uninstall", runtime.uninstall_plugin("p0.demo"))
    _show(
        "summary",
        {
            "echo_calls": echo_calls,
            "wait_calls": wait_calls,
            "lifecycle": lifecycle,
        },
    )
    checks = [
        rejected.code == "BINDING_MISMATCH",
        loaded.code == "MANIFEST_LOADED",
        queued.state == "queued",
        echo_done.code == "OK",
        echo_done.receipt is not None
        and echo_done.receipt.result == {"text": "hello", "count": 1},
        echo_calls == ["hello"],
        len(wait_calls) == 1,
        lifecycle == ["start", "disable", "uninstall"],
    ]
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
