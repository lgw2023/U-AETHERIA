"""Shared strict JSON decode limits for untrusted in-process text messages."""

from __future__ import annotations

import json
import math
from typing import Any


class StrictJSONError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _exceeds_depth(text: str, max_depth: int) -> bool:
    depth = 0
    in_string = False
    escaped = False
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > max_depth:
                return True
        elif character in "]}":
            depth -= 1
    return False


def decode_strict_json(
    message: Any, *, max_bytes: int, max_depth: int
) -> Any:
    """Decode UTF-8 JSON with size, depth, duplicate-key and finite limits."""

    if isinstance(message, bytes):
        if len(message) > max_bytes:
            raise StrictJSONError("MESSAGE_TOO_LARGE")
        try:
            text = message.decode("utf-8", errors="strict")
        except UnicodeDecodeError:
            raise StrictJSONError("INVALID_ENCODING") from None
    elif isinstance(message, str):
        if len(message) > max_bytes:
            raise StrictJSONError("MESSAGE_TOO_LARGE")
        try:
            encoded = message.encode("utf-8", errors="strict")
        except UnicodeEncodeError:
            raise StrictJSONError("INVALID_ENCODING") from None
        if len(encoded) > max_bytes:
            raise StrictJSONError("MESSAGE_TOO_LARGE")
        text = message
    else:
        raise StrictJSONError("INVALID_MESSAGE_TYPE")

    if _exceeds_depth(text, max_depth):
        raise StrictJSONError("MESSAGE_TOO_DEEP")

    def pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise StrictJSONError("DUPLICATE_KEY")
            result[key] = value
        return result

    def parse_float(token: str) -> float:
        value = float(token)
        if not math.isfinite(value):
            raise StrictJSONError("NON_FINITE_NUMBER")
        return value

    def reject_constant(token: str) -> Any:
        raise StrictJSONError("NON_FINITE_NUMBER")

    try:
        return json.loads(
            text,
            object_pairs_hook=pairs_hook,
            parse_constant=reject_constant,
            parse_float=parse_float,
        )
    except StrictJSONError:
        raise
    except json.JSONDecodeError:
        raise StrictJSONError("MALFORMED_JSON") from None
    except RecursionError:
        raise StrictJSONError("MESSAGE_TOO_DEEP") from None
    except (ValueError, OverflowError):
        raise StrictJSONError("MALFORMED_JSON") from None
