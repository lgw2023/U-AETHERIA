"""Synthetic subprocess helper for durable runtime race/crash tests."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools_runtime import (  # noqa: E402
    Authorization,
    ParamSpec,
    PluginSpec,
    SqliteStore,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
)


def append_count(path: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, b"x\n")
    finally:
        os.close(fd)


def build_plugin(count_path: str, *, crash: bool, hold_s: float) -> PluginSpec:
    def handler(arguments: dict[str, object], context: object) -> dict[str, object]:
        append_count(count_path)
        if crash:
            os._exit(23)
        if hold_s:
            time.sleep(hold_s)
        return {"counted": True, "value": arguments["value"]}

    return PluginSpec(
        plugin_id="demo",
        tools=(
            ToolSpec(
                tool_id="demo.count",
                description="Synthetic in-memory/file counter.",
                parameters={"value": ParamSpec("integer")},
                permissions=frozenset({"demo.run"}),
                handler=handler,
                default_timeout_s=5.0,
            ),
        ),
    )


def run_race(args: list[str]) -> int:
    db_path, count_path, gate_path, request_id = args
    deadline = time.monotonic() + 10.0
    while not os.path.exists(gate_path):
        if time.monotonic() > deadline:
            return 9
        time.sleep(0.005)
    runtime = ToolRuntime(store=SqliteStore(db_path))
    runtime.register_plugin(build_plugin(count_path, crash=False, hold_s=0.15))
    runtime.start_plugin("demo")
    receipt = runtime.invoke(
        ToolRequest(request_id, "demo.count", {"value": 1}),
        Authorization.of("demo.run"),
        timeout_s=5.0,
    )
    print(
        json.dumps(
            {
                "status": receipt.status,
                "code": receipt.code,
                "result": receipt.result,
            },
            sort_keys=True,
        )
    )
    return 0


def run_crash(args: list[str]) -> int:
    db_path, count_path, request_id = args
    runtime = ToolRuntime(store=SqliteStore(db_path))
    runtime.register_plugin(build_plugin(count_path, crash=True, hold_s=0.0))
    runtime.start_plugin("demo")
    runtime.invoke(
        ToolRequest(request_id, "demo.count", {"value": 1}),
        Authorization.of("demo.run"),
        timeout_s=5.0,
    )
    return 24


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        return 2
    mode = argv[1]
    if mode == "race" and len(argv) == 6:
        return run_race(argv[2:])
    if mode == "crash" and len(argv) == 5:
        return run_crash(argv[2:])
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
