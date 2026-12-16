"""Synthetic process-plugin fixture for the stability acceptance CLI.

All modes are deterministic and local.  The host injects the private trace
path into the handler arguments after schema validation; the plugin schema
never exposes that path to callers.
"""

from __future__ import annotations

import os
import signal
import time
from typing import Any


def _append_trace(path: Any, mode: str) -> None:
    if not isinstance(path, str) or not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"{os.getpid()} {mode}\n")


def handler(arguments: dict[str, Any], context: Any) -> Any:
    mode = arguments.get("mode", "normal")
    value = arguments.get("value", 0)
    if mode == "hold_ignore_term":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    _append_trace(arguments.get("_host_fixture_log"), str(mode))
    if mode == "normal":
        return {"mode": "normal", "value": value}
    if mode == "hold_ignore_term":
        while True:
            time.sleep(0.05)
    if mode == "crash":
        os._exit(9)
    if mode == "fail":
        raise RuntimeError("SYNTHETIC_STABILITY_SECRET_DETAIL")
    raise ValueError("unsupported synthetic mode")
