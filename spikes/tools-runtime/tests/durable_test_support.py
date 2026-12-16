"""Shared helpers for durable runtime tests and demos."""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools_runtime import (  # noqa: E402
    Authorization,
    ParamSpec,
    PluginSpec,
    ToolRuntime,
    ToolSpec,
)

AUTH = Authorization.of("demo.run")


def make_spec(
    plugin_id: str = "demo",
    tool_id: str = "demo.count",
    *,
    permission: str | None = "demo.run",
    handler: Callable[[dict[str, Any], Any], Any] | None = None,
    parameters: dict[str, ParamSpec] | None = None,
    description: str = "Synthetic test tool.",
    timeout_s: float = 5.0,
) -> PluginSpec:
    if parameters is None:
        parameters = {"value": ParamSpec("integer")}
    if handler is None:
        handler = lambda arguments, context: {"value": arguments["value"]}
    permissions = frozenset({permission}) if permission else frozenset()
    return PluginSpec(
        plugin_id=plugin_id,
        tools=(
            ToolSpec(
                tool_id=tool_id,
                description=description,
                parameters=parameters,
                permissions=permissions,
                handler=handler,
                default_timeout_s=timeout_s,
            ),
        ),
    )


def start_plugin(runtime: ToolRuntime, spec: PluginSpec) -> None:
    registered = runtime.register_plugin(spec)
    if registered.code != "PLUGIN_REGISTERED":
        raise AssertionError(f"plugin registration failed: {registered}")
    started = runtime.start_plugin(spec.plugin_id)
    if started.code != "STARTED":
        raise AssertionError(f"plugin start failed: {started}")


def append_count(path: Path) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, b"x\n")
    finally:
        os.close(fd)


def count_lines(path: Path) -> int:
    if not path.exists():
        return 0
    return len(path.read_text(encoding="utf-8").splitlines())


def async_call(
    fn: Callable[[], Any],
) -> tuple[threading.Thread, dict[str, Any]]:
    box: dict[str, Any] = {"done": threading.Event()}

    def target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:
            box["error"] = exc
        finally:
            box["done"].set()

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    return thread, box


def join_call(
    test: Any, thread: threading.Thread, box: dict[str, Any]
) -> Any:
    thread.join(3.0)
    test.assertFalse(thread.is_alive(), "caller thread did not finish")
    if "error" in box:
        raise box["error"]
    test.assertTrue(box["done"].is_set())
    return box["value"]
