"""Strict bounded JSON codec for tool-sandbox wire and manifest payloads."""

from __future__ import annotations

import json
import math
from typing import Any

DEFAULT_MAX_BYTES = 65_536
DEFAULT_MAX_DEPTH = 16


class StrictJSONError(ValueError):
    """Raised when a JSON payload violates size, depth, or type constraints."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def _check_nesting_depth_utf8(text: str, max_depth: int) -> None:
    depth = 0
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            if depth > max_depth:
                raise StrictJSONError("MESSAGE_TOO_DEEP", "JSON exceeds maximum nesting depth.")
        elif ch in "]}":
            depth -= 1
            if depth < 0:
                raise StrictJSONError("MALFORMED_JSON", "Unbalanced JSON closing delimiter.")


def _check_value_strict(value: Any, max_depth: int) -> None:
    stack: list[tuple[Any, int]] = [(value, 0)]
    while stack:
        current, depth = stack.pop()
        if isinstance(current, dict):
            next_depth = depth + 1
            if next_depth > max_depth:
                raise StrictJSONError("MESSAGE_TOO_DEEP", "JSON exceeds maximum nesting depth.")
            for key, item in current.items():
                if not isinstance(key, str):
                    raise StrictJSONError("INVALID_MESSAGE", "JSON object keys must be strings.")
                stack.append((item, next_depth))
        elif isinstance(current, list):
            next_depth = depth + 1
            if next_depth > max_depth:
                raise StrictJSONError("MESSAGE_TOO_DEEP", "JSON exceeds maximum nesting depth.")
            for item in current:
                stack.append((item, next_depth))
        elif isinstance(current, float):
            if not math.isfinite(current):
                raise StrictJSONError("NON_FINITE_NUMBER", "JSON numbers must be finite.")
        elif current is None or isinstance(current, (str, int, bool)):
            continue
        else:
            raise StrictJSONError("INVALID_MESSAGE", "Unsupported value in strict JSON.")


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StrictJSONError("DUPLICATE_KEY", f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(token: str) -> Any:
    raise StrictJSONError("NON_FINITE_NUMBER", f"Unsupported JSON constant: {token}")


def decode_strict_json(
    raw: bytes | str,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> Any:
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    if isinstance(max_depth, bool) or not isinstance(max_depth, int) or max_depth <= 0:
        raise ValueError("max_depth must be a positive integer")

    if isinstance(raw, bytes):
        if len(raw) > max_bytes:
            raise StrictJSONError("MESSAGE_TOO_LARGE", "Payload exceeds byte limit.")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise StrictJSONError("MALFORMED_JSON", "Payload is not valid UTF-8.") from exc
    elif isinstance(raw, str):
        try:
            encoded = raw.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise StrictJSONError("MALFORMED_JSON", "Payload contains invalid Unicode surrogates.") from exc
        if len(encoded) > max_bytes:
            raise StrictJSONError("MESSAGE_TOO_LARGE", "Payload exceeds byte limit.")
        text = raw
    else:
        raise StrictJSONError("INVALID_MESSAGE", "JSON input must be bytes or str.")

    _check_nesting_depth_utf8(text, max_depth)
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except StrictJSONError:
        raise
    except (ValueError, RecursionError) as exc:
        raise StrictJSONError("MALFORMED_JSON", "Malformed JSON payload.") from exc

    _check_value_strict(parsed, max_depth)
    return parsed


def encode_strict_json(
    value: Any,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> bytes:
    _check_value_strict(value, max_depth)
    try:
        raw = json.dumps(
            value,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("ascii")
    except (TypeError, ValueError, RecursionError) as exc:
        raise StrictJSONError("INVALID_MESSAGE", "Value cannot be encoded as strict JSON.") from exc
    if len(raw) > max_bytes:
        raise StrictJSONError("RESPONSE_TOO_LARGE", "Encoded JSON exceeds byte limit.")
    return raw
