"""Isolated subprocess entrypoint for a single host-pinned tool invocation."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
import sys
from typing import Any

MAX_WIRE_BYTES = 65_536


def _emit(payload: dict[str, Any]) -> None:
    line = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("ascii")
    if len(line) > MAX_WIRE_BYTES:
        line = json.dumps(
            {"ok": False, "error_code": "RESPONSE_TOO_LARGE"},
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("ascii")
    sys.stdout.buffer.write(line + b"\n")
    sys.stdout.buffer.flush()


def main() -> int:
    raw = sys.stdin.buffer.read(MAX_WIRE_BYTES + 1)
    if not raw or len(raw) > MAX_WIRE_BYTES:
        _emit({"ok": False, "error_code": "MESSAGE_TOO_LARGE"})
        return 0
    try:
        request = json.loads(raw.decode("utf-8"))
        module_name = request["module"]
        handler_name = request["handler"]
        roots = request["allowed_roots"]
        arguments = request["arguments"]
        max_bytes = int(request.get("max_response_bytes", MAX_WIRE_BYTES))
    except Exception:
        _emit({"ok": False, "error_code": "INVALID_WORKER_REQUEST"})
        return 0

    clean_paths: list[str] = []
    for item in roots:
        p = Path(item)
        if p.is_dir() and not p.is_symlink():
            clean_paths.append(str(p.resolve()))
    sys.path = clean_paths + [p for p in sys.path if p and "site-packages" not in p]

    try:
        module = importlib.import_module(module_name)
        handler = getattr(module, handler_name)
        result = handler(arguments)
    except Exception:
        _emit({"ok": False, "error_code": "HANDLER_ERROR"})
        return 0

    try:
        encoded = json.dumps(
            {"ok": True, "result": result},
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("ascii")
    except (TypeError, ValueError, RecursionError):
        _emit({"ok": False, "error_code": "INVALID_HANDLER_RESULT"})
        return 0

    if len(encoded) > min(max_bytes, MAX_WIRE_BYTES):
        _emit({"ok": False, "error_code": "RESPONSE_TOO_LARGE"})
        return 0

    sys.stdout.buffer.write(encoded + b"\n")
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
