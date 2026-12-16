"""Versioned JSON in-process interface adapter for the T experiment."""

from __future__ import annotations

import json
import math
import threading
from typing import Any

from .models import (
    Authorization,
    CancellationToken,
    ToolRequest,
    valid_request_id,
)
from .runtime import ToolRuntime

PROTOCOL_VERSION = 1
SUPPORTED_OPERATIONS = frozenset({"list_tools", "invoke", "query_receipt"})
_MAX_HOST_TIMEOUT_S = float(threading.TIMEOUT_MAX)

_ERROR_MESSAGES: dict[str, str] = {
    "INVALID_MESSAGE_TYPE": "Message must be a UTF-8 JSON string or bytes.",
    "INVALID_ENCODING": "Message is not valid UTF-8 text.",
    "MESSAGE_TOO_LARGE": "Message exceeds the configured byte limit.",
    "MESSAGE_TOO_DEEP": "Message exceeds the configured nesting limit.",
    "MALFORMED_JSON": "Message is not valid JSON.",
    "DUPLICATE_KEY": "JSON objects must not contain duplicate keys.",
    "NON_FINITE_NUMBER": "JSON numbers must be finite.",
    "INVALID_MESSAGE": "Message shape or field types are invalid.",
    "UNSUPPORTED_VERSION": "Unsupported protocol version.",
    "UNSUPPORTED_OPERATION": "Unsupported operation.",
    "UNKNOWN_FIELD": "Message contains unsupported fields.",
    "INVALID_HOST_AUTHORIZATION": "Host authorization is missing or invalid.",
    "INVALID_HOST_CONTROL": "Host control options are invalid.",
    "RESPONSE_SERIALIZATION_FAILED": (
        "Response could not be serialized; no automatic replay was attempted."
    ),
    "INTERNAL_ERROR": "Internal adapter error.",
}

_FALLBACK_ERROR = (
    '{"error":{"code":"INTERNAL_ERROR","message":"Internal adapter error."},'
    '"message_id":null,"ok":false,"operation":null,"request_id":null,'
    '"result":null,"version":1}'
)


class _InterfaceError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _valid_timeout(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float):
        return math.isfinite(value) and 0 < value <= _MAX_HOST_TIMEOUT_S
    return 0 < value <= _MAX_HOST_TIMEOUT_S


class ToolInterfaceAdapter:
    """In-process JSON message adapter; no sockets, dispatch or policy.

    This is a T-series experimental interface, not a formal Core/DSH protocol.
    Host callers supply authorization, cancellation and timeout controls
    outside the JSON message. Execution and receipt semantics are delegated to
    the wrapped ToolRuntime unchanged.
    """

    def __init__(
        self,
        runtime: ToolRuntime,
        *,
        max_message_bytes: int = 65536,
        max_depth: int = 32,
    ) -> None:
        if not isinstance(runtime, ToolRuntime):
            raise TypeError("runtime must be a ToolRuntime")
        if (
            isinstance(max_message_bytes, bool)
            or not isinstance(max_message_bytes, int)
            or max_message_bytes < 1
        ):
            raise ValueError("max_message_bytes must be a positive integer")
        if (
            isinstance(max_depth, bool)
            or not isinstance(max_depth, int)
            or max_depth < 1
        ):
            raise ValueError("max_depth must be a positive integer")
        self._runtime = runtime
        self._max_message_bytes = max_message_bytes
        self._max_depth = max_depth

    def handle(
        self,
        message: str | bytes,
        authorization: Authorization,
        *,
        cancel_token: CancellationToken | None = None,
        timeout_s: float | None = None,
    ) -> str:
        try:
            parsed = self._parse_message(message)
        except _InterfaceError as exc:
            return self._encode_error(None, None, exc.code)

        operation, message_id, request_id = self._safe_response_ids(parsed)
        try:
            self._validate_envelope(parsed)
            operation = parsed["operation"]
            request_values: dict[str, Any] = {}
            if operation == "list_tools":
                self._require_fields(
                    parsed, {"version", "operation", "message_id"}
                )
            elif operation == "invoke":
                self._require_fields(
                    parsed,
                    {
                        "version",
                        "operation",
                        "message_id",
                        "request_id",
                        "tool_id",
                        "arguments",
                    },
                )
                request_values["request_id"] = self._require_string(
                    parsed, "request_id"
                )
                request_values["tool_id"] = self._require_string(
                    parsed, "tool_id"
                )
                request_values["arguments"] = self._require_object(
                    parsed, "arguments"
                )
                candidate = request_values["request_id"]
                request_id = (
                    candidate if valid_request_id(candidate) else None
                )
            else:
                self._require_fields(
                    parsed,
                    {
                        "version",
                        "operation",
                        "message_id",
                        "request_id",
                        "tool_id",
                    },
                )
                request_values["request_id"] = self._require_string(
                    parsed, "request_id"
                )
                request_values["tool_id"] = self._require_string(
                    parsed, "tool_id"
                )
                candidate = request_values["request_id"]
                request_id = (
                    candidate if valid_request_id(candidate) else None
                )

            if not isinstance(authorization, Authorization):
                raise _InterfaceError("INVALID_HOST_AUTHORIZATION")
            if cancel_token is not None and not isinstance(
                cancel_token, CancellationToken
            ):
                raise _InterfaceError("INVALID_HOST_CONTROL")
            if timeout_s is not None and not _valid_timeout(timeout_s):
                raise _InterfaceError("INVALID_HOST_CONTROL")

            if operation == "list_tools":
                result = self._runtime.list_tools(authorization)
                return self._encode_success(
                    operation, message_id, None, result
                )
            if operation == "invoke":
                receipt = self._runtime.invoke(
                    ToolRequest(
                        request_values["request_id"],
                        request_values["tool_id"],
                        request_values["arguments"],
                    ),
                    authorization,
                    timeout_s=timeout_s,
                    cancel_token=cancel_token,
                )
                safe_request_id = (
                    receipt.request_id
                    if valid_request_id(receipt.request_id)
                    else None
                )
                return self._encode_success(
                    operation,
                    message_id,
                    safe_request_id,
                    receipt.to_dict(),
                )
            query = self._runtime.query_receipt(
                request_values["request_id"],
                request_values["tool_id"],
                authorization,
            )
            safe_request_id = (
                query.request_id if valid_request_id(query.request_id) else None
            )
            return self._encode_success(
                operation, message_id, safe_request_id, query.to_dict()
            )
        except _InterfaceError as exc:
            return self._encode_error(
                operation, message_id, exc.code, request_id
            )
        except Exception:
            return self._encode_error(
                operation, message_id, "INTERNAL_ERROR", request_id
            )

    def _parse_message(self, message: Any) -> dict[str, Any]:
        if isinstance(message, bytes):
            if len(message) > self._max_message_bytes:
                raise _InterfaceError("MESSAGE_TOO_LARGE")
            try:
                text = message.decode("utf-8", errors="strict")
            except UnicodeDecodeError:
                raise _InterfaceError("INVALID_ENCODING") from None
        elif isinstance(message, str):
            if len(message) > self._max_message_bytes:
                raise _InterfaceError("MESSAGE_TOO_LARGE")
            try:
                encoded = message.encode("utf-8", errors="strict")
            except UnicodeEncodeError:
                raise _InterfaceError("INVALID_ENCODING") from None
            if len(encoded) > self._max_message_bytes:
                raise _InterfaceError("MESSAGE_TOO_LARGE")
            text = message
        else:
            raise _InterfaceError("INVALID_MESSAGE_TYPE")
        if self._exceeds_depth(text):
            raise _InterfaceError("MESSAGE_TOO_DEEP")
        try:
            parsed = json.loads(
                text,
                object_pairs_hook=self._pairs_hook,
                parse_constant=self._reject_constant,
                parse_float=self._parse_float,
            )
        except _InterfaceError:
            raise
        except json.JSONDecodeError:
            raise _InterfaceError("MALFORMED_JSON") from None
        except RecursionError:
            raise _InterfaceError("MESSAGE_TOO_DEEP") from None
        except (ValueError, OverflowError):
            raise _InterfaceError("MALFORMED_JSON") from None
        if not isinstance(parsed, dict):
            raise _InterfaceError("INVALID_MESSAGE")
        return parsed

    def _exceeds_depth(self, text: str) -> bool:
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
                if depth > self._max_depth:
                    return True
            elif character in "]}":
                depth -= 1
        return False

    @staticmethod
    def _pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise _InterfaceError("DUPLICATE_KEY")
            result[key] = value
        return result

    @staticmethod
    def _parse_float(token: str) -> float:
        value = float(token)
        if not math.isfinite(value):
            raise _InterfaceError("NON_FINITE_NUMBER")
        return value

    @staticmethod
    def _reject_constant(token: str) -> Any:
        raise _InterfaceError("NON_FINITE_NUMBER")

    @staticmethod
    def _safe_response_ids(
        parsed: dict[str, Any]
    ) -> tuple[str | None, str | None, str | None]:
        operation = parsed.get("operation")
        safe_operation = (
            operation
            if isinstance(operation, str) and operation in SUPPORTED_OPERATIONS
            else None
        )
        message_id = parsed.get("message_id")
        safe_message_id = (
            message_id if valid_request_id(message_id) else None
        )
        request_id = parsed.get("request_id")
        safe_request_id = (
            request_id if valid_request_id(request_id) else None
        )
        return safe_operation, safe_message_id, safe_request_id

    @staticmethod
    def _validate_envelope(parsed: dict[str, Any]) -> None:
        if "version" not in parsed:
            raise _InterfaceError("INVALID_MESSAGE")
        version = parsed["version"]
        if isinstance(version, bool) or not isinstance(version, int):
            raise _InterfaceError("INVALID_MESSAGE")
        if version != PROTOCOL_VERSION:
            raise _InterfaceError("UNSUPPORTED_VERSION")
        if "operation" not in parsed or not isinstance(
            parsed["operation"], str
        ):
            raise _InterfaceError("INVALID_MESSAGE")
        if parsed["operation"] not in SUPPORTED_OPERATIONS:
            raise _InterfaceError("UNSUPPORTED_OPERATION")
        if not valid_request_id(parsed.get("message_id")):
            raise _InterfaceError("INVALID_MESSAGE")

    @staticmethod
    def _require_fields(parsed: dict[str, Any], allowed: set[str]) -> None:
        if any(key not in allowed for key in parsed):
            raise _InterfaceError("UNKNOWN_FIELD")

    @staticmethod
    def _require_string(parsed: dict[str, Any], field: str) -> str:
        value = parsed.get(field)
        if not isinstance(value, str):
            raise _InterfaceError("INVALID_MESSAGE")
        return value

    @staticmethod
    def _require_object(parsed: dict[str, Any], field: str) -> dict[str, Any]:
        value = parsed.get(field)
        if not isinstance(value, dict):
            raise _InterfaceError("INVALID_MESSAGE")
        return value

    def _encode_payload(self, payload: dict[str, Any]) -> str:
        text = json.dumps(
            payload,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        text.encode("utf-8", errors="strict")
        return text

    def _encode_success(
        self,
        operation: str,
        message_id: str | None,
        request_id: str | None,
        result: Any,
    ) -> str:
        payload = {
            "version": PROTOCOL_VERSION,
            "operation": operation,
            "message_id": message_id,
            "ok": True,
            "request_id": request_id,
            "result": result,
            "error": None,
        }
        try:
            return self._encode_payload(payload)
        except (TypeError, ValueError, OverflowError, UnicodeEncodeError, RecursionError):
            return self._encode_error(
                operation,
                message_id,
                "RESPONSE_SERIALIZATION_FAILED",
                request_id,
            )

    def _encode_error(
        self,
        operation: str | None,
        message_id: str | None,
        code: str,
        request_id: str | None = None,
    ) -> str:
        payload = {
            "version": PROTOCOL_VERSION,
            "operation": operation,
            "message_id": message_id,
            "ok": False,
            "request_id": request_id,
            "result": None,
            "error": {
                "code": code,
                "message": _ERROR_MESSAGES.get(
                    code, _ERROR_MESSAGES["INTERNAL_ERROR"]
                ),
            },
        }
        try:
            return self._encode_payload(payload)
        except Exception:
            return _FALLBACK_ERROR
