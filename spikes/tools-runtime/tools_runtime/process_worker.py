"""Fixed child entrypoint for the optional local process execution backend.

The parent launches this file with the current Python interpreter in isolated
mode (``-I -B``), passes only a host-whitelisted plugin module/handler and
bounded protocol limits on the command line, and exchanges one strict JSON
line over stdin/stdout. This is fault isolation for trusted local plugins, not
a security sandbox.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any

_PACKAGE_ROOT = Path(__file__).resolve().parent.parent
if str(_PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(_PACKAGE_ROOT))

from tools_runtime.json_strict import StrictJSONError, decode_strict_json  # noqa: E402
from tools_runtime.models import (  # noqa: E402
    CancellationToken,
    ToolContext,
    valid_identifier,
    valid_request_id,
)
from tools_runtime.schema import snapshot_json_result  # noqa: E402


def _encode(value: Any) -> bytes:
    text = json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )
    return text.encode("utf-8", errors="strict") + b"\n"


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    offset = 0
    while offset < len(view):
        written = os.write(fd, view[offset:])
        if written <= 0:
            raise OSError("short write")
        offset += written


def _send_status(status: str) -> None:
    _write_all(1, _encode({"version": 1, "status": status}))


def _write_response(data: bytes) -> None:
    try:
        sys.stdout.flush()
    except BaseException:
        pass
    try:
        sys.stderr.flush()
    except BaseException:
        pass
    _write_all(1, data)


def _parse_positive_int(raw: str, maximum: int | None = None) -> int:
    if not raw or not raw.isascii() or not raw.isdigit():
        raise ValueError("invalid integer")
    value = int(raw)
    if value < 1 or (maximum is not None and value > maximum):
        raise ValueError("integer out of range")
    return value


def _parse_args(argv: list[str]) -> tuple[str, str, int, int, int, list[str]]:
    module = None
    handler = None
    max_input = None
    max_output = None
    max_depth = None
    search_paths: list[str] = []
    index = 0
    while index < len(argv):
        flag = argv[index]
        if flag in (
            "--module",
            "--handler",
            "--max-input-bytes",
            "--max-output-bytes",
            "--max-json-depth",
            "--search-path",
        ):
            if index + 1 >= len(argv):
                raise ValueError("missing flag value")
            value = argv[index + 1]
            index += 2
            if flag == "--module":
                product = module is None
                module = value
            elif flag == "--handler":
                product = handler is None
                handler = value
            elif flag == "--max-input-bytes":
                product = max_input is None
                max_input = _parse_positive_int(value)
            elif flag == "--max-output-bytes":
                product = max_output is None
                max_output = _parse_positive_int(value)
            elif flag == "--max-json-depth":
                product = max_depth is None
                max_depth = _parse_positive_int(value, 128)
            else:
                product = True
                if (
                    not value
                    or "\x00" in value
                    or not os.path.isabs(value)
                    or not os.path.isdir(value)
                ):
                    raise ValueError("invalid search path")
                search_paths.append(value)
            if not product:
                raise ValueError("duplicate flag")
        else:
            raise ValueError("unknown argument")
    if (
        module is None
        or handler is None
        or max_input is None
        or max_output is None
        or max_depth is None
    ):
        raise ValueError("missing argument")
    if not _valid_dotted_identifier(module) or not _valid_handler_name(handler):
        raise ValueError("invalid plugin reference")
    return module, handler, max_input, max_output, max_depth, search_paths


def _valid_dotted_identifier(value: str) -> bool:
    if not isinstance(value, str) or not value or len(value) > 256:
        return False
    parts = value.split(".")
    return all(
        part.isascii() and part.isidentifier() and part not in {"__main__"}
        for part in parts
    ) and not any(part.startswith("__") for part in parts)


def _valid_handler_name(value: Any) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and len(value) <= 128
        and value.isascii()
        and value.isidentifier()
        and not value.startswith("__")
    )


def _valid_request(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    if set(value) != {"version", "request_id", "tool_id", "arguments"}:
        return None
    version = value.get("version")
    if type(version) is not int or version != 1:
        return None
    request_id = value.get("request_id")
    tool_id = value.get("tool_id")
    arguments = value.get("arguments")
    if not valid_request_id(request_id) or not valid_identifier(tool_id):
        return None
    if not isinstance(arguments, dict):
        return None
    return value


def _load_handler(module_name: str, handler_name: str) -> Any:
    module = importlib.import_module(module_name)
    handler = getattr(module, handler_name)
    if not callable(handler):
        raise TypeError("handler is not callable")
    return handler


def _main(argv: list[str]) -> int:
    try:
        (
            module_name,
            handler_name,
            max_input_bytes,
            max_output_bytes,
            max_json_depth,
            search_paths,
        ) = _parse_args(argv)
    except Exception:
        try:
            _send_status("startup_error")
        except BaseException:
            return 1
        return 0

    for path in reversed(search_paths):
        sys.path.insert(1, path)

    try:
        handler = _load_handler(module_name, handler_name)
    except BaseException:
        try:
            _send_status("startup_error")
        except BaseException:
            return 1
        return 0

    try:
        line = sys.stdin.buffer.readline(max_input_bytes + 2)
    except BaseException:
        try:
            _send_status("protocol_error")
        except BaseException:
            return 1
        return 0
    if (
        not line
        or len(line) > max_input_bytes
        or not line.endswith(b"\n")
    ):
        try:
            _send_status("protocol_error")
        except BaseException:
            return 1
        return 0

    try:
        decoded = decode_strict_json(
            line, max_bytes=max_input_bytes, max_depth=max_json_depth
        )
    except StrictJSONError:
        try:
            _send_status("protocol_error")
        except BaseException:
            return 1
        return 0
    request = _valid_request(decoded)
    if request is None:
        try:
            _send_status("protocol_error")
        except BaseException:
            return 1
        return 0

    context = ToolContext(
        tool_id=request["tool_id"],
        request_id=request["request_id"],
        cancellation=CancellationToken(),
    )
    try:
        raw_result = handler(request["arguments"], context)
    except BaseException:
        try:
            _write_response(_encode({"version": 1, "status": "error"}))
        except BaseException:
            return 1
        return 0

    try:
        result = snapshot_json_result(raw_result)
        response = _encode(
            {"version": 1, "status": "ok", "result": result}
        )
    except BaseException:
        try:
            _write_response(_encode({"version": 1, "status": "error"}))
        except BaseException:
            return 1
        return 0

    try:
        if len(response) > max_output_bytes:
            _write_response(_encode({"version": 1, "status": "output_limit"}))
        else:
            _write_response(response)
    except BaseException:
        return 1
    return 0


if __name__ == "__main__":
    try:
        code = _main(sys.argv[1:])
    except BaseException:
        try:
            _send_status("error")
        except BaseException:
            code = 1
        else:
            code = 0
    os._exit(code)
