"""Harmless trusted local plugin for the P2 process backend example."""

from __future__ import annotations

import os
import signal
import time
from typing import Any


def handler(arguments: dict[str, Any], context: Any) -> Any:
    mode = arguments.get("mode", "echo")
    if mode == "echo":
        return {
            "echo": arguments.get("text", ""),
            "tool_id": context.tool_id,
            "request_id": context.request_id,
            "pid": os.getpid(),
        }
    if mode == "hold":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        while True:
            time.sleep(0.05)
    if mode == "crash":
        os._exit(9)
    if mode == "fail":
        raise RuntimeError(
            "EXAMPLE_RAW_STACK_DETAIL must never reach a receipt or stats"
        )
    return {"mode": mode}
