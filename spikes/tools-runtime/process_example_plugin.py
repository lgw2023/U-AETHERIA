"""Harmless trusted local plugin for the P2 process backend example."""

from __future__ import annotations

import os
import signal
import time
from typing import Any


def handler(arguments: dict[str, Any], context: Any) -> Any:
    mode = arguments.get("mode", "echo")
    if mode == "hold":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    # Host-bound example wrapper injects these fixed paths after schema
    # validation; callers cannot select or override them through tool args.
    for key in ("_host_trace_path", "_host_ready_path"):
        marker_path = arguments.get(key)
        if isinstance(marker_path, str) and marker_path:
            with open(marker_path, "a", encoding="utf-8") as handle:
                handle.write(f"{os.getpid()} {mode}\n")
    if mode == "echo":
        return {
            "echo": arguments.get("text", ""),
            "tool_id": context.tool_id,
            "pid": os.getpid(),
        }
    if mode == "hold":
        while True:
            time.sleep(0.05)
    if mode == "crash":
        os._exit(9)
    if mode == "fail":
        raise RuntimeError(
            "EXAMPLE_RAW_STACK_DETAIL must never reach a receipt or stats"
        )
    return {"mode": mode}
