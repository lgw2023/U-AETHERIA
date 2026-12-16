"""Harmless synthetic local plugin used only by process backend tests."""

from __future__ import annotations

import hashlib
import os
import signal
import time


def _write_all(fd: int, data: bytes) -> None:
    offset = 0
    while offset < len(data):
        written = os.write(fd, data[offset:])
        if written <= 0:
            return
        offset += written


def _trace(trace_path: object, mode: str) -> None:
    if not isinstance(trace_path, str) or not trace_path:
        return
    with open(trace_path, "a", encoding="utf-8") as handle:
        handle.write(f"{os.getpid()} {mode}\n")


def handler(arguments: dict, context: object) -> object:
    mode = arguments.get("mode", "normal")
    value = arguments.get("value", 0)
    payload = arguments.get("payload", "")
    trace_path = arguments.get("trace_path")
    startup_delay_s = arguments.get("startup_delay_s")
    if (
        isinstance(startup_delay_s, (int, float))
        and not isinstance(startup_delay_s, bool)
        and startup_delay_s > 0
    ):
        time.sleep(float(startup_delay_s))
    if mode == "sleep_ignore_term":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    _trace(trace_path, str(mode))

    if mode in ("normal", "echo"):
        return {
            "value": value,
            "mode": mode,
            "tool_id": getattr(context, "tool_id", None),
            "request_id": getattr(context, "request_id", None),
        }
    if mode == "echo_payload":
        text = payload if isinstance(payload, str) else ""
        return {
            "length": len(text),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }
    if mode == "clean":
        return {"value": value, "mode": "clean"}
    if mode == "raise":
        raise RuntimeError(
            "SYNTHETIC_CHILD_STACK_SECRET " + str(payload)
        )
    if mode == "crash":
        os._exit(9)
    if mode == "signal_crash":
        os.kill(os.getpid(), signal.SIGKILL)
    if mode == "no_response_exit_zero":
        os._exit(0)
    if mode == "sleep_ignore_term":
        while True:
            time.sleep(0.05)
    if mode == "sleep":
        time.sleep(max(0.0, float(value)))
        return {"value": value}
    if mode == "big_result":
        return {"blob": "R" * int(value)}
    if mode == "big_stdout":
        chunk = b"O" * 4096
        remaining = int(value)
        try:
            while remaining > 0:
                part = chunk[: min(len(chunk), remaining)]
                written = os.write(1, part)
                if written <= 0:
                    break
                remaining -= written
        except OSError:
            pass
        return {"value": value}
    if mode == "big_stderr":
        chunk = b"SECRET_STDERR_LOG " * 256
        remaining = int(value)
        try:
            while remaining > 0:
                part = chunk[: min(len(chunk), remaining)]
                written = os.write(2, part)
                if written <= 0:
                    break
                remaining -= written
        except OSError:
            pass
        return {"value": value}
    if mode == "protocol_garbage":
        _write_all(1, b"not-json SYNTHETIC_STDOUT_SECRET\n")
        return {"value": value}
    if mode == "invalid_result":
        return {"bad": {1, 2}}
    if mode == "close_stdout":
        os.close(1)
        return {"value": value}
    if mode == "raw_no_newline":
        _write_all(
            1,
            b'{"version":1,"status":"ok","result":{"value":1}}',
        )
        os._exit(0)
    if mode == "inspect":
        try:
            fds = sorted(int(name) for name in os.listdir("/dev/fd"))
        except OSError:
            fds = []
        return {
            "env_keys": sorted(os.environ),
            "fds": fds,
            "pid": os.getpid(),
        }
    return {"value": value}
