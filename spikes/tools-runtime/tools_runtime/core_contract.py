"""Versioned synthetic Core -> T tool-call contract and local IPC service.

This is a T-series experimental contract, not a formal Core/DSH integration.
Message correlation IDs are separated from invocation identity, which is
derived from host-trusted scope + (operation, tool_call_id). Authorization is
always bound by the host outside the wire message.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import socket
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from .async_tasks import AsyncTaskManager, TaskAuthorization, TaskStatus
from .json_strict import StrictJSONError, decode_strict_json
from .local_ipc import (
    IPC_ERROR_MESSAGES,
    IpcError,
    JsonFrameClient,
    bind_unix_socket_with_identity,
    encode_json_payload,
    recv_json_frame,
    send_frame,
    socket_file_identity,
    unlink_socket,
    validate_socket_path,
)
from .models import (
    Authorization,
    CancellationToken,
    ToolRequest,
    valid_identifier,
    valid_request_id,
)
from .runtime import ToolRuntime, _tool_receipt
from .store import StoreError, _wait_cancellation_scope

CORE_PROTOCOL_VERSION = 1
_CORE_METHODS = frozenset(
    {"list_tools", "submit_task", "query_task", "cancel_task"}
)
_IDENTITY_DOMAIN = b"tools-runtime/core-contract/v1\x00"
_MAX_TIMEOUT_S = float(threading.TIMEOUT_MAX)

CORE_ERROR_MESSAGES: dict[str, str] = {
    **IPC_ERROR_MESSAGES,
    "DUPLICATE_KEY": "JSON objects must not contain duplicate keys.",
    "INTERNAL_ERROR": "Internal service error.",
    "INVALID_MESSAGE": "Message shape or field types are invalid.",
    "MALFORMED_JSON": "Message is not valid JSON.",
    "MESSAGE_TOO_DEEP": "Message exceeds the configured nesting limit.",
    "MESSAGE_TOO_LARGE": "Message exceeds the configured byte limit.",
    "NON_FINITE_NUMBER": "JSON numbers must be finite.",
    "OUTCOME_UNKNOWN": (
        "Outcome is unknown; no trusted terminal receipt is available."
    ),
    "PERMISSION_DENIED": "Required permission was not granted.",
    "REQUEST_NOT_FOUND": "No task was found for this request and tool.",
    "RESPONSE_TOO_LARGE": "Response exceeds the configured frame limit.",
    "SERVER_BUSY": "Server connection limit reached.",
    "STORAGE_UNAVAILABLE": (
        "Receipt storage is unavailable; tool was not executed."
    ),
    "STORAGE_CAPACITY": (
        "History storage capacity limit is exhausted; tool was not executed."
    ),
    "STORE_UNTRUSTED": (
        "Receipt storage data is untrusted; tool was not executed."
    ),
    "UNKNOWN_FIELD": "Message contains unsupported fields.",
    "UNSUPPORTED_METHOD": "Unsupported method.",
    "UNSUPPORTED_VERSION": "Unsupported protocol version.",
}

_RESPONSE_FIELDS = frozenset(
    {
        "version",
        "ok",
        "message_id",
        "method",
        "operation",
        "tool_call_id",
        "result",
        "error",
    }
)
_TASK_VIEW_FIELDS = frozenset(
    {
        "operation",
        "tool_call_id",
        "tool_id",
        "state",
        "status",
        "code",
        "message",
        "accepted",
        "duplicate",
        "cancel_requested",
        "result_available",
        "receipt",
        "reclaimed",
        "evidence",
    }
)
_TASK_STATES = frozenset(
    {
        "queued",
        "running",
        "terminal",
        "rejected",
        "denied",
        "not_found",
        "tool_not_found",
        "tool_unavailable",
        "unknown",
        "storage_error",
    }
)
_EVIDENCE_VALUES = frozenset(
    {"process", "persistent", "persistent_unknown", "none"}
)
_HIDDEN_TOOL_STATES = frozenset(
    {
        "denied",
        "not_found",
        "tool_not_found",
        "tool_unavailable",
        "storage_error",
    }
)
_CATALOG_FIELDS = frozenset(
    {
        "tool_id",
        "description",
        "plugin_id",
        "permissions",
        "default_timeout_s",
        "parameters",
    }
)


@dataclass(frozen=True)
class CoreHostBinding:
    """Host-side trusted scope and authorization for one local endpoint."""

    scope_id: str
    authorization: Authorization | TaskAuthorization

    def __post_init__(self) -> None:
        if not valid_request_id(self.scope_id):
            raise ValueError("scope_id must be a valid trusted scope id")
        if not isinstance(
            self.authorization, (Authorization, TaskAuthorization)
        ):
            raise ValueError(
                "authorization must be Authorization or TaskAuthorization"
            )


def derive_core_request_id(
    scope_id: str, operation: str, tool_call_id: str
) -> str:
    """Stable, scope-separated mapping of M01 call identity to request_id."""

    if (
        not valid_request_id(scope_id)
        or not valid_request_id(operation)
        or not valid_request_id(tool_call_id)
    ):
        raise ValueError("scope, operation and tool_call_id must be valid ids")
    encoded = json.dumps(
        [scope_id, operation, tool_call_id],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    digest = hashlib.sha256(_IDENTITY_DOMAIN + encoded).hexdigest()
    return "tc1." + digest


class _ContractError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _StorageFailure(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = (
            code
            if code
            in (
                "STORAGE_UNAVAILABLE",
                "STORE_UNTRUSTED",
                "STORAGE_CAPACITY",
            )
            else "STORAGE_UNAVAILABLE"
        )


def _safe_message_id(value: Any) -> str | None:
    return value if valid_request_id(value) else None


def _safe_method(value: Any) -> str | None:
    return (
        value
        if isinstance(value, str) and value in _CORE_METHODS
        else None
    )


def _safe_identity(value: Any) -> str | None:
    return value if valid_request_id(value) else None


def _error_message(code: str) -> str:
    return CORE_ERROR_MESSAGES.get(code, CORE_ERROR_MESSAGES["INTERNAL_ERROR"])


def build_core_error(
    code: str,
    *,
    message_id: Any = None,
    method: Any = None,
    operation: Any = None,
    tool_call_id: Any = None,
) -> dict[str, Any]:
    safe_code = (
        code if code in CORE_ERROR_MESSAGES else "INTERNAL_ERROR"
    )
    return {
        "version": CORE_PROTOCOL_VERSION,
        "ok": False,
        "message_id": _safe_message_id(message_id),
        "method": _safe_method(method),
        "operation": _safe_identity(operation),
        "tool_call_id": _safe_identity(tool_call_id),
        "result": None,
        "error": {
            "code": safe_code,
            "message": _error_message(safe_code),
        },
    }


def _build_success(
    *,
    message_id: str,
    method: str,
    operation: str | None,
    tool_call_id: str | None,
    result: Any,
) -> dict[str, Any]:
    return {
        "version": CORE_PROTOCOL_VERSION,
        "ok": True,
        "message_id": message_id,
        "method": method,
        "operation": operation,
        "tool_call_id": tool_call_id,
        "result": result,
        "error": None,
    }


def _validate_response_envelope(response: Any) -> bool:
    if not isinstance(response, dict):
        return False
    if set(response) != _RESPONSE_FIELDS:
        return False
    version = response.get("version")
    if type(version) is not int or version != CORE_PROTOCOL_VERSION:
        return False
    ok = response.get("ok")
    if type(ok) is not bool:
        return False
    message_id = response.get("message_id")
    if message_id is not None and not valid_request_id(message_id):
        return False
    method = response.get("method")
    if method is not None:
        if not isinstance(method, str) or method not in _CORE_METHODS:
            return False
    operation = response.get("operation")
    tool_call_id = response.get("tool_call_id")
    if operation is not None and not valid_request_id(operation):
        return False
    if tool_call_id is not None and not valid_request_id(tool_call_id):
        return False
    if ok:
        if response.get("error") is not None:
            return False
        if message_id is None or method is None:
            return False
        if method == "list_tools":
            if operation is not None or tool_call_id is not None:
                return False
            if response.get("result") is None:
                return False
        else:
            if not valid_request_id(operation) or not valid_request_id(
                tool_call_id
            ):
                return False
            if not isinstance(response.get("result"), dict):
                return False
        return True
    if response.get("result") is not None:
        return False
    error = response.get("error")
    if not isinstance(error, dict) or set(error) != {"code", "message"}:
        return False
    code = error.get("code")
    message = error.get("message")
    if not isinstance(code, str) or not isinstance(message, str):
        return False
    if code not in CORE_ERROR_MESSAGES:
        return False
    return message == _error_message(code)


def _validate_list_tools_result(result: Any) -> bool:
    if not isinstance(result, list):
        return False
    for item in result:
        if not isinstance(item, dict) or set(item) != _CATALOG_FIELDS:
            return False
        if not valid_identifier(item["tool_id"]):
            return False
        if not isinstance(item["description"], str):
            return False
        if not valid_identifier(item["plugin_id"]):
            return False
        permissions = item["permissions"]
        if not isinstance(permissions, list) or not all(
            isinstance(permission, str)
            and valid_identifier(permission)
            for permission in permissions
        ):
            return False
        timeout = item["default_timeout_s"]
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            return False
        parameters = item["parameters"]
        if (
            not isinstance(parameters, dict)
            or set(parameters) != {"type", "unknown_fields", "fields"}
            or parameters.get("type") != "object"
            or not isinstance(parameters.get("unknown_fields"), str)
            or not isinstance(parameters.get("fields"), dict)
        ):
            return False
    return True


def _validate_task_result(
    method: str, payload: dict[str, Any], result: Any
) -> bool:
    if method not in ("submit_task", "query_task", "cancel_task"):
        return False
    if not isinstance(result, dict) or set(result) != _TASK_VIEW_FIELDS:
        return False
    operation = result.get("operation")
    tool_call_id = result.get("tool_call_id")
    if not valid_request_id(operation) or not valid_request_id(
        tool_call_id
    ):
        return False
    if (
        operation != payload.get("operation")
        or tool_call_id != payload.get("tool_call_id")
    ):
        return False
    state = result.get("state")
    if not isinstance(state, str) or state not in _TASK_STATES:
        return False
    for field in ("status", "code", "message"):
        if not isinstance(result.get(field), str):
            return False
    if not result["status"] or not result["code"]:
        return False
    tool_id = result.get("tool_id")
    if tool_id is not None and not valid_identifier(tool_id):
        return False
    if state in _HIDDEN_TOOL_STATES and tool_id is not None:
        return False
    for field in (
        "accepted",
        "duplicate",
        "cancel_requested",
        "result_available",
        "reclaimed",
    ):
        if type(result.get(field)) is not bool:
            return False
    evidence = result.get("evidence")
    if not isinstance(evidence, str) or evidence not in _EVIDENCE_VALUES:
        return False
    receipt = result.get("receipt")
    if receipt is not None:
        if not isinstance(receipt, dict) or set(receipt) != {
            "status",
            "code",
            "message",
            "result",
        }:
            return False
        for field in ("status", "code", "message"):
            if not isinstance(receipt.get(field), str):
                return False
        if not receipt["status"] or not receipt["code"]:
            return False
    if evidence != "process":
        if result["accepted"] is not False:
            return False
        if receipt is not None or result["result_available"] is not False:
            return False
        if evidence == "persistent" and state != "terminal":
            return False
        if evidence == "persistent_unknown" and (
            state != "unknown" or result["code"] != "OUTCOME_UNKNOWN"
        ):
            return False
    else:
        if result["accepted"] is not True:
            return False
        if state in (
            "rejected",
            "denied",
            "not_found",
            "tool_not_found",
            "tool_unavailable",
            "storage_error",
        ):
            return False
    return True


class CoreToolContract:
    """Host-side dispatcher for the versioned synthetic Core contract."""

    def __init__(
        self,
        runtime: ToolRuntime,
        manager: AsyncTaskManager,
        *,
        max_message_bytes: int = 65536,
        max_depth: int = 32,
        route_cache_limit: int | None = None,
    ) -> None:
        if not isinstance(runtime, ToolRuntime):
            raise TypeError("runtime must be a ToolRuntime")
        if not isinstance(manager, AsyncTaskManager):
            raise TypeError("manager must be an AsyncTaskManager")
        if getattr(manager, "_runtime", None) is not runtime:
            raise ValueError("manager must be bound to runtime")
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
        if route_cache_limit is not None and (
            isinstance(route_cache_limit, bool)
            or not isinstance(route_cache_limit, int)
            or route_cache_limit < 0
        ):
            raise ValueError(
                "route_cache_limit must be a non-negative integer or None"
            )
        self._runtime = runtime
        self._manager = manager
        self._max_message_bytes = max_message_bytes
        self._max_depth = max_depth
        self._route_cache_limit = route_cache_limit
        self._lock = threading.RLock()
        self._tool_ids: OrderedDict[str, str] = OrderedDict()
        self._route_cache_evictions = 0

    def _remember_tool_id(self, request_id: str, tool_id: str) -> None:
        limit = self._route_cache_limit
        if limit == 0:
            return
        if request_id in self._tool_ids:
            del self._tool_ids[request_id]
        self._tool_ids[request_id] = tool_id
        if limit is not None:
            while len(self._tool_ids) > limit:
                self._tool_ids.popitem(last=False)
                self._route_cache_evictions += 1

    def route_cache_stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "route_cache_entries": len(self._tool_ids),
                "route_cache_limit": self._route_cache_limit,
                "route_cache_evictions": self._route_cache_evictions,
            }

    def handle_json(
        self, message: bytes | str, binding: CoreHostBinding
    ) -> dict[str, Any]:
        if not isinstance(binding, CoreHostBinding):
            raise TypeError("binding must be a CoreHostBinding")
        try:
            parsed = decode_strict_json(
                message,
                max_bytes=self._max_message_bytes,
                max_depth=self._max_depth,
            )
        except StrictJSONError as exc:
            return build_core_error(exc.code)
        return self.handle(parsed, binding)

    def handle(
        self, parsed: Any, binding: CoreHostBinding
    ) -> dict[str, Any]:
        if not isinstance(binding, CoreHostBinding):
            raise TypeError("binding must be a CoreHostBinding")
        if not isinstance(parsed, dict):
            return build_core_error("INVALID_MESSAGE")
        message_id = _safe_message_id(parsed.get("message_id"))
        method = _safe_method(parsed.get("method"))
        operation = _safe_identity(parsed.get("operation"))
        tool_call_id = _safe_identity(parsed.get("tool_call_id"))
        try:
            validated = self._validate_request(parsed)
            message_id = validated["message_id"]
            method = validated["method"]
            operation = validated.get("operation")
            tool_call_id = validated.get("tool_call_id")
            if method == "list_tools":
                result: Any = self._handle_list_tools(binding)
            elif method == "submit_task":
                result = self._handle_submit_task(
                    binding,
                    operation=operation,
                    tool_call_id=tool_call_id,
                    tool_id=validated["tool_id"],
                    arguments=validated["arguments"],
                )
            elif method == "query_task":
                result = self._handle_query_task(
                    binding,
                    operation=operation,
                    tool_call_id=tool_call_id,
                )
            else:
                result = self._handle_cancel_task(
                    binding,
                    operation=operation,
                    tool_call_id=tool_call_id,
                )
        except _ContractError as exc:
            return build_core_error(
                exc.code,
                message_id=message_id,
                method=method,
                operation=operation,
                tool_call_id=tool_call_id,
            )
        except Exception:
            return build_core_error(
                "INTERNAL_ERROR",
                message_id=message_id,
                method=method,
                operation=operation,
                tool_call_id=tool_call_id,
            )
        return _build_success(
            message_id=message_id,
            method=method,
            operation=operation,
            tool_call_id=tool_call_id,
            result=result,
        )

    @staticmethod
    def _validate_request(parsed: dict[str, Any]) -> dict[str, Any]:
        if "version" not in parsed:
            raise _ContractError("INVALID_MESSAGE")
        version = parsed["version"]
        if type(version) is not int:
            raise _ContractError("INVALID_MESSAGE")
        if version != CORE_PROTOCOL_VERSION:
            raise _ContractError("UNSUPPORTED_VERSION")
        method = parsed.get("method")
        if not isinstance(method, str):
            raise _ContractError("INVALID_MESSAGE")
        if method not in _CORE_METHODS:
            raise _ContractError("UNSUPPORTED_METHOD")
        message_id = parsed.get("message_id")
        if not valid_request_id(message_id):
            raise _ContractError("INVALID_MESSAGE")
        allowed = {"version", "method", "message_id"}
        if method == "submit_task":
            allowed.update(
                {"operation", "tool_call_id", "tool_id", "arguments"}
            )
        elif method in ("query_task", "cancel_task"):
            allowed.update({"operation", "tool_call_id"})
        if any(key not in allowed for key in parsed):
            raise _ContractError("UNKNOWN_FIELD")
        if method == "list_tools":
            return {"method": method, "message_id": message_id}
        operation = parsed.get("operation")
        tool_call_id = parsed.get("tool_call_id")
        if not valid_request_id(operation) or not valid_request_id(
            tool_call_id
        ):
            raise _ContractError("INVALID_MESSAGE")
        if method == "submit_task":
            tool_id = parsed.get("tool_id")
            arguments = parsed.get("arguments")
            if not valid_identifier(tool_id) or not isinstance(
                arguments, dict
            ):
                raise _ContractError("INVALID_MESSAGE")
            return {
                "method": method,
                "message_id": message_id,
                "operation": operation,
                "tool_call_id": tool_call_id,
                "tool_id": tool_id,
                "arguments": arguments,
            }
        return {
            "method": method,
            "message_id": message_id,
            "operation": operation,
            "tool_call_id": tool_call_id,
        }

    def _handle_list_tools(self, binding: CoreHostBinding) -> list[dict[str, Any]]:
        auth = binding.authorization
        if isinstance(auth, TaskAuthorization):
            if not self._manager.task_authorization_valid(auth):
                return []
            return self._runtime.list_tools(auth.authorization)
        return self._runtime.list_tools(auth)

    def _handle_submit_task(
        self,
        binding: CoreHostBinding,
        *,
        operation: str,
        tool_call_id: str,
        tool_id: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        request_id = derive_core_request_id(
            binding.scope_id, operation, tool_call_id
        )
        request = ToolRequest(request_id, tool_id, arguments)
        with self._lock:
            try:
                status = self._submit_with_raw_precheck(
                    request,
                    binding.authorization,
                    request_id=request_id,
                )
            except _StorageFailure as exc:
                status = self._storage_status(request_id, exc.code)
                evidence = "none"
            else:
                if status.accepted:
                    self._remember_tool_id(request_id, tool_id)
                normalized = self._core_history_status(status)
                if normalized.accepted:
                    evidence = self._evidence_for_status(normalized)
                elif normalized.cold_history:
                    evidence = self._evidence_for_status(normalized)
                else:
                    evidence = "none"
                status = normalized
            view = self._task_view(
                status,
                operation=operation,
                tool_call_id=tool_call_id,
                evidence=evidence,
            )
        return view

    def _submit_with_raw_precheck(
        self,
        request: ToolRequest,
        authorization: Authorization | TaskAuthorization,
        *,
        request_id: str,
    ) -> TaskStatus:
        """Prevent wrong raw submissions from shadowing existing SQLite rows.

        Only non-managed raw Authorization submissions run this read-only
        precheck. TaskAuthorization never consults SQLite evidence here; it
        keeps the existing managed isolation path and atomic claim remains the
        final guard against races.
        """

        if (
            isinstance(authorization, TaskAuthorization)
            or self._manager_task_tool_id(request_id) is not None
            or getattr(self._runtime, "_store", None) is None
            or self._manager.closed
        ):
            return self._manager.submit_task(request, authorization)
        existing = self._lookup_persistent_invocation(request_id)
        if existing is not None:
            if existing.ownership == "managed":
                return self._rejected_from_receipt(
                    _tool_receipt(
                        request_id,
                        request.tool_id,
                        "PERMISSION_DENIED",
                    )
                )
            if existing.ownership == "legacy":
                return self._storage_status(
                    request_id, "STORE_UNTRUSTED"
                )
        failure, prepared = self._runtime._prepare_task_submission(
            request, authorization, None
        )
        if failure is not None or prepared is None:
            assert failure is not None
            return self._rejected_from_receipt(failure)
        if existing is not None and (
            existing.tool_id != prepared.tool_id
            or existing.fingerprint != prepared.fingerprint
        ):
            return self._rejected_from_receipt(
                _tool_receipt(
                    request_id, prepared.tool_id, "REQUEST_CONFLICT"
                )
            )
        return self._manager.submit_task(request, authorization)

    @staticmethod
    def _rejected_from_receipt(receipt: Any) -> TaskStatus:
        return TaskStatus(
            request_id=receipt.request_id,
            tool_id=receipt.tool_id,
            state="rejected",
            status=receipt.status,
            code=receipt.code,
            message=receipt.message,
            accepted=False,
        )

    def _handle_query_task(
        self,
        binding: CoreHostBinding,
        *,
        operation: str,
        tool_call_id: str,
    ) -> dict[str, Any]:
        request_id = derive_core_request_id(
            binding.scope_id, operation, tool_call_id
        )
        auth = binding.authorization
        self._manager._record_query_diagnostic(
            {
                "source": "core.query_task.started",
                "state": None,
                "status": None,
                "code": None,
                "storage_error": False,
                "receipt_present": False,
            }
        )
        with self._lock:
            try:
                tool_id = self._in_process_tool_id(request_id)
                if tool_id is not None:
                    status = self._manager.query_task(
                        request_id, tool_id, auth
                    )
                    status = self._core_history_status(status)
                    evidence = self._evidence_for_status(status)
                elif isinstance(auth, TaskAuthorization):
                    status = self._managed_missing_status(request_id, auth)
                    evidence = "none"
                else:
                    resolved = self._lookup_persistent_invocation(
                        request_id
                    )
                    if resolved is None:
                        status = self._not_found_status(request_id)
                        evidence = "none"
                    else:
                        if resolved.ownership == "managed":
                            status = self._not_found_status(request_id)
                            evidence = "none"
                        elif resolved.ownership == "legacy":
                            status = self._storage_status(
                                request_id, "STORE_UNTRUSTED"
                            )
                            evidence = "none"
                        elif resolved.tool_id is None:
                            status = self._not_found_status(request_id)
                            evidence = "none"
                        else:
                            status = self._manager.query_task(
                                request_id, resolved.tool_id, auth
                            )
                            status = self._core_history_status(status)
                            evidence = self._evidence_for_status(status)
            except _StorageFailure as exc:
                status = self._storage_status(request_id, exc.code)
                evidence = "none"
            view = self._task_view(
                status,
                operation=operation,
                tool_call_id=tool_call_id,
                evidence=evidence,
            )
        return view

    def _handle_cancel_task(
        self,
        binding: CoreHostBinding,
        *,
        operation: str,
        tool_call_id: str,
    ) -> dict[str, Any]:
        request_id = derive_core_request_id(
            binding.scope_id, operation, tool_call_id
        )
        auth = binding.authorization
        with self._lock:
            try:
                tool_id = self._in_process_tool_id(request_id)
                if tool_id is not None:
                    status = self._manager.cancel_task(
                        request_id, tool_id, auth
                    )
                    status = self._core_history_status(status)
                    evidence = self._evidence_for_status(status)
                elif isinstance(auth, TaskAuthorization):
                    status = self._managed_missing_status(request_id, auth)
                    evidence = "none"
                else:
                    resolved = self._lookup_persistent_invocation(
                        request_id
                    )
                    if resolved is None:
                        status = self._not_found_status(request_id)
                        evidence = "none"
                    else:
                        if resolved.ownership == "managed":
                            status = self._not_found_status(request_id)
                            evidence = "none"
                        elif resolved.ownership == "legacy":
                            status = self._storage_status(
                                request_id, "STORE_UNTRUSTED"
                            )
                            evidence = "none"
                        elif resolved.tool_id is None:
                            status = self._not_found_status(request_id)
                            evidence = "none"
                        else:
                            status = self._manager.cancel_task(
                                request_id, resolved.tool_id, auth
                            )
                            status = self._core_history_status(status)
                            evidence = self._evidence_for_status(status)
            except _StorageFailure as exc:
                status = self._storage_status(request_id, exc.code)
                evidence = "none"
            view = self._task_view(
                status,
                operation=operation,
                tool_call_id=tool_call_id,
                evidence=evidence,
            )
        return view

    def _resolve_persistent_tool_id(self, request_id: str) -> str | None:
        store = getattr(self._runtime, "_store", None)
        if store is None:
            return None
        try:
            return store.lookup_tool_id(request_id)
        except StoreError as exc:
            raise _StorageFailure(
                self._normalize_store_code(exc.code)
            ) from None
        except Exception:
            raise _StorageFailure("STORAGE_UNAVAILABLE") from None

    def _lookup_persistent_invocation(
        self, request_id: str
    ) -> Any:
        store = getattr(self._runtime, "_store", None)
        if store is None:
            return None
        try:
            return store.lookup_invocation(request_id)
        except StoreError as exc:
            raise _StorageFailure(
                self._normalize_store_code(exc.code)
            ) from None
        except Exception:
            raise _StorageFailure("STORAGE_UNAVAILABLE") from None

    @staticmethod
    def _normalize_store_code(code: str | None) -> str:
        if code in (
            "STORAGE_UNAVAILABLE",
            "STORE_UNTRUSTED",
            "STORAGE_CAPACITY",
        ):
            return code
        return "STORAGE_UNAVAILABLE"

    def _manager_task_tool_id(
        self, request_id: str
    ) -> str | None:
        try:
            return self._manager.task_tool_id(request_id)
        except StoreError as exc:
            raise _StorageFailure(
                self._normalize_store_code(exc.code)
            ) from None
        except Exception:
            raise _StorageFailure("STORAGE_UNAVAILABLE") from None

    def _in_process_tool_id(self, request_id: str) -> str | None:
        if self._route_cache_limit != 0:
            tool_id = self._tool_ids.get(request_id)
            if tool_id is not None:
                self._tool_ids.move_to_end(request_id)
                return tool_id
        hinted = self._manager_task_tool_id(request_id)
        if hinted is not None:
            self._remember_tool_id(request_id, hinted)
            return hinted
        return None

    def _managed_missing_status(
        self, request_id: str, auth: TaskAuthorization
    ) -> TaskStatus:
        if self._manager.task_authorization_valid(auth):
            return self._not_found_status(request_id)
        return TaskStatus(
            request_id=request_id,
            tool_id=None,
            state="denied",
            status="denied",
            code="PERMISSION_DENIED",
            message=_error_message("PERMISSION_DENIED"),
            accepted=False,
        )

    @staticmethod
    def _not_found_status(request_id: str) -> TaskStatus:
        return TaskStatus(
            request_id=request_id,
            tool_id=None,
            state="not_found",
            status="not_found",
            code="REQUEST_NOT_FOUND",
            message=_error_message("REQUEST_NOT_FOUND"),
            accepted=False,
        )

    @staticmethod
    def _storage_status(request_id: str, code: str) -> TaskStatus:
        return TaskStatus(
            request_id=request_id,
            tool_id=None,
            state="storage_error",
            status="storage_error",
            code=code,
            message=_error_message(code),
            accepted=False,
        )

    @staticmethod
    def _evidence_for_status(status: TaskStatus) -> str:
        if getattr(status, "cold_history", False):
            if (
                status.state == "unknown"
                or status.status == "unknown"
                or status.code
                in ("OUTCOME_UNKNOWN", "TERMINAL_WRITE_FAILED")
            ):
                return "persistent_unknown"
            if status.state in ("terminal", "unknown"):
                return "persistent"
            return "none"
        if status.accepted:
            return "process"
        if status.state == "terminal":
            return "persistent"
        if (
            status.state == "unknown"
            and status.code == "OUTCOME_UNKNOWN"
        ):
            return "persistent_unknown"
        return "none"

    @staticmethod
    def _core_history_status(status: TaskStatus) -> TaskStatus:
        if not getattr(status, "cold_history", False):
            return status
        if status.state == "terminal" and (
            status.status == "unknown"
            or status.code
            in ("OUTCOME_UNKNOWN", "TERMINAL_WRITE_FAILED")
        ):
            return TaskStatus(
                request_id=status.request_id,
                tool_id=status.tool_id,
                state="unknown",
                status="unknown",
                code="OUTCOME_UNKNOWN",
                message=status.message,
                accepted=False,
                duplicate=status.duplicate,
                cancel_requested=status.cancel_requested,
                result_available=False,
                receipt=None,
                reclaimed=True,
                cold_history=True,
            )
        if status.state == "terminal":
            return TaskStatus(
                request_id=status.request_id,
                tool_id=status.tool_id,
                state="terminal",
                status=status.status or "terminal",
                code=status.code,
                message=status.message,
                accepted=False,
                duplicate=status.duplicate,
                cancel_requested=status.cancel_requested,
                result_available=False,
                receipt=None,
                reclaimed=True,
                cold_history=True,
            )
        if status.accepted or status.receipt is not None:
            return TaskStatus(
                request_id=status.request_id,
                tool_id=status.tool_id,
                state=status.state,
                status=status.status,
                code=status.code,
                message=status.message,
                accepted=False,
                duplicate=status.duplicate,
                cancel_requested=status.cancel_requested,
                result_available=False,
                receipt=None,
                reclaimed=status.reclaimed,
                cold_history=True,
            )
        return status

    @staticmethod
    def _task_view(
        status: TaskStatus,
        *,
        operation: str,
        tool_call_id: str,
        evidence: str,
    ) -> dict[str, Any]:
        receipt = status.receipt
        sanitized_receipt: dict[str, Any] | None = None
        if receipt is not None:
            sanitized_receipt = {
                "status": receipt.status,
                "code": receipt.code,
                "message": receipt.message,
                "result": receipt.result,
            }
        if status.state in (
            "denied",
            "not_found",
            "tool_not_found",
            "tool_unavailable",
            "storage_error",
        ):
            tool_id_out = None
        else:
            tool_id_out = (
                status.tool_id
                if valid_identifier(status.tool_id)
                else None
            )
        return {
            "operation": operation,
            "tool_call_id": tool_call_id,
            "tool_id": tool_id_out,
            "state": status.state,
            "status": status.status,
            "code": status.code,
            "message": status.message,
            "accepted": status.accepted,
            "duplicate": status.duplicate,
            "cancel_requested": status.cancel_requested,
            "result_available": status.result_available,
            "receipt": sanitized_receipt,
            "reclaimed": status.reclaimed,
            "evidence": evidence,
        }


@dataclass(frozen=True)
class LocalServiceShutdownReceipt:
    status: str
    code: str
    message: str
    active_connections: int
    lingering_threads: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "active_connections": self.active_connections,
            "lingering_threads": self.lingering_threads,
        }


def _valid_timeout(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float):
        return (
            value == value
            and abs(value) != float("inf")
            and 0 < value <= _MAX_TIMEOUT_S
        )
    return 0 < value <= _MAX_TIMEOUT_S


class LocalCoreService:
    """Private local AF_UNIX JSON service bound to one trusted host scope."""

    def __init__(
        self,
        socket_path: Any,
        runtime: ToolRuntime,
        manager: AsyncTaskManager,
        host_binding: CoreHostBinding,
        *,
        max_frame_bytes: int = 65536,
        max_depth: int = 32,
        max_connections: int = 8,
        frame_timeout_s: float = 2.0,
        io_timeout_s: float = 2.0,
        route_cache_limit: int | None = None,
    ) -> None:
        self._path = validate_socket_path(socket_path)
        if not isinstance(runtime, ToolRuntime):
            raise TypeError("runtime must be a ToolRuntime")
        if not isinstance(manager, AsyncTaskManager):
            raise TypeError("manager must be an AsyncTaskManager")
        if getattr(manager, "_runtime", None) is not runtime:
            raise ValueError("manager must be bound to runtime")
        if not isinstance(host_binding, CoreHostBinding):
            raise TypeError("host_binding must be a CoreHostBinding")
        if (
            isinstance(max_frame_bytes, bool)
            or not isinstance(max_frame_bytes, int)
            or max_frame_bytes < 256
        ):
            raise ValueError(
                "max_frame_bytes must be an integer of at least 256"
            )
        if (
            isinstance(max_depth, bool)
            or not isinstance(max_depth, int)
            or max_depth < 1
        ):
            raise ValueError("max_depth must be a positive integer")
        if (
            isinstance(max_connections, bool)
            or not isinstance(max_connections, int)
            or not 1 <= max_connections <= 256
        ):
            raise ValueError(
                "max_connections must be an integer between 1 and 256"
            )
        if not _valid_timeout(frame_timeout_s):
            raise ValueError("frame_timeout_s must be positive and finite")
        if not _valid_timeout(io_timeout_s):
            raise ValueError("io_timeout_s must be positive and finite")
        self._runtime = runtime
        self._manager = manager
        self._contract = CoreToolContract(
            runtime,
            manager,
            max_message_bytes=max_frame_bytes,
            max_depth=max_depth,
            route_cache_limit=route_cache_limit,
        )
        self._max_frame_bytes = max_frame_bytes
        self._max_depth = max_depth
        self._max_connections = max_connections
        self._frame_timeout_s = float(frame_timeout_s)
        self._io_timeout_s = float(io_timeout_s)
        self._cond = threading.Condition(threading.RLock())
        self._binding = host_binding
        self._binding_generation = 0
        self._listener: socket.socket | None = None
        self._accept_thread: threading.Thread | None = None
        self._conns: set[socket.socket] = set()
        self._conn_events: dict[socket.socket, threading.Event] = {}
        self._threads: set[threading.Thread] = set()
        self._started = False
        self._closing = False
        self._closed = False
        self._socket_created = False
        self._socket_identity: tuple[int, int] | None = None
        self._stop_event = threading.Event()
        self._wait_cancel = CancellationToken()
        self._next_conn_id = 0

    @property
    def socket_path(self) -> str:
        return self._path

    @property
    def host_binding(self) -> CoreHostBinding:
        with self._cond:
            return self._binding

    def route_cache_stats(self) -> dict[str, Any]:
        return self._contract.route_cache_stats()

    def set_host_binding(self, binding: CoreHostBinding) -> None:
        if not isinstance(binding, CoreHostBinding):
            raise TypeError("binding must be a CoreHostBinding")
        with self._cond:
            if self._closed:
                raise ValueError("service is closed")
            self._binding_generation += 1
            self._binding = binding
            for event in self._conn_events.values():
                event.set()
            self._cond.notify_all()

    def start(self) -> None:
        with self._cond:
            if self._closing or self._closed:
                raise RuntimeError("service is closed")
            if self._started:
                return
            listener, identity = bind_unix_socket_with_identity(
                self._path
            )
            self._listener = listener
            self._socket_identity = identity
            self._socket_created = True
            try:
                listener.listen(max(1, self._max_connections))
                listener.settimeout(0.05)
                thread = threading.Thread(
                    target=self._accept_loop,
                    name="tools-runtime-core-ipc-accept",
                    daemon=True,
                )
                self._accept_thread = thread
                thread.start()
            except BaseException:
                try:
                    listener.close()
                except OSError:
                    pass
                self._listener = None
                self._accept_thread = None
                self._started = False
                if self._socket_created:
                    unlink_socket(self._path, identity)
                    self._socket_created = False
                    self._socket_identity = None
                raise
            self._started = True

    def _accept_loop(self) -> None:
        while True:
            with self._cond:
                if self._closing or self._listener is None:
                    return
                listener = self._listener
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            reject = False
            failed_start = False
            thread: threading.Thread | None = None
            with self._cond:
                if self._closing:
                    conn.close()
                    return
                if len(self._conns) >= self._max_connections:
                    reject = True
                else:
                    self._next_conn_id += 1
                    conn_event = threading.Event()
                    generation = self._binding_generation
                    try:
                        thread = threading.Thread(
                            target=self._connection_main,
                            args=(conn, generation, conn_event),
                            name=(
                                "tools-runtime-core-ipc-"
                                f"{self._next_conn_id}"
                            ),
                            daemon=True,
                        )
                        self._conns.add(conn)
                        self._conn_events[conn] = conn_event
                        self._threads.add(thread)
                        thread.start()
                    except BaseException:
                        if thread is not None:
                            self._threads.discard(thread)
                        self._conns.discard(conn)
                        self._conn_events.pop(conn, None)
                        self._cond.notify_all()
                        failed_start = True
            if failed_start:
                try:
                    conn.close()
                except OSError:
                    pass
                continue
            if reject:
                try:
                    body = encode_json_payload(
                        build_core_error("SERVER_BUSY"),
                        max_bytes=self._max_frame_bytes,
                        too_large_code="RESPONSE_TOO_LARGE",
                    )
                    send_frame(
                        conn,
                        body,
                        timeout_s=min(0.1, self._io_timeout_s),
                        stop_event=self._stop_event,
                    )
                except Exception:
                    pass
                finally:
                    try:
                        conn.close()
                    except OSError:
                        pass

    def _try_send_error(
        self,
        conn: socket.socket,
        code: str,
        *,
        payload: Any = None,
    ) -> bool:
        try:
            if code == "STALE_CONNECTION" and isinstance(payload, dict):
                error_response = build_core_error(
                    "STALE_CONNECTION",
                    message_id=payload.get("message_id"),
                    method=payload.get("method"),
                    operation=payload.get("operation"),
                    tool_call_id=payload.get("tool_call_id"),
                )
            else:
                error_response = build_core_error(code)
            body = encode_json_payload(
                error_response,
                max_bytes=self._max_frame_bytes,
                too_large_code="RESPONSE_TOO_LARGE",
            )
            send_frame(
                conn,
                body,
                timeout_s=min(0.5, self._io_timeout_s),
                stop_event=self._stop_event,
            )
            return True
        except Exception:
            return False

    def _send_response(
        self, conn: socket.socket, response: dict[str, Any]
    ) -> bool:
        try:
            body = encode_json_payload(
                response,
                max_bytes=self._max_frame_bytes,
                too_large_code="RESPONSE_TOO_LARGE",
            )
        except IpcError:
            candidates = [
                build_core_error(
                    "RESPONSE_TOO_LARGE",
                    message_id=response.get("message_id")
                    if isinstance(response, dict)
                    else None,
                    method=response.get("method")
                    if isinstance(response, dict)
                    else None,
                    operation=response.get("operation")
                    if isinstance(response, dict)
                    else None,
                    tool_call_id=response.get("tool_call_id")
                    if isinstance(response, dict)
                    else None,
                ),
                build_core_error("RESPONSE_TOO_LARGE"),
            ]
            for fallback in candidates:
                try:
                    body = encode_json_payload(
                        fallback,
                        max_bytes=self._max_frame_bytes,
                        too_large_code="RESPONSE_TOO_LARGE",
                    )
                except IpcError:
                    continue
                try:
                    send_frame(
                        conn,
                        body,
                        timeout_s=self._io_timeout_s,
                        stop_event=self._stop_event,
                    )
                    return True
                except IpcError:
                    return False
            return False
        try:
            send_frame(
                conn,
                body,
                timeout_s=self._io_timeout_s,
                stop_event=self._stop_event,
            )
            return True
        except IpcError:
            return False

    def _connection_main(
        self,
        conn: socket.socket,
        generation: int,
        conn_event: threading.Event,
    ) -> None:
        current = threading.current_thread()
        try:
            try:
                conn.settimeout(None)
            except OSError:
                return
            while True:
                with self._cond:
                    if self._closing:
                        break
                    stale = (
                        conn_event.is_set()
                        or generation != self._binding_generation
                    )
                    binding = self._binding if not stale else None
                if stale:
                    self._try_send_error(conn, "STALE_CONNECTION")
                    break
                assert binding is not None
                try:
                    payload = recv_json_frame(
                        conn,
                        max_frame_bytes=self._max_frame_bytes,
                        timeout_s=self._frame_timeout_s,
                        max_depth=self._max_depth,
                        stop_event=conn_event,
                    )
                except IpcError as exc:
                    if self._stop_event.is_set():
                        break
                    if conn_event.is_set():
                        self._try_send_error(
                            conn, "STALE_CONNECTION"
                        )
                        break
                    code = exc.code
                    if code == "CONNECTION_CLOSED":
                        break
                    if code in (
                        "FRAME_TIMEOUT",
                        "FRAME_TOO_LARGE",
                        "FRAME_INVALID",
                    ):
                        self._try_send_error(conn, code)
                        break
                    if code in (
                        "MALFORMED_JSON",
                        "DUPLICATE_KEY",
                        "NON_FINITE_NUMBER",
                        "MESSAGE_TOO_DEEP",
                        "MESSAGE_TOO_LARGE",
                        "INVALID_ENCODING",
                    ):
                        if not self._try_send_error(conn, code):
                            break
                        continue
                    break
                except Exception:
                    break
                with self._cond:
                    if self._closing:
                        break
                    if (
                        conn_event.is_set()
                        or generation != self._binding_generation
                    ):
                        stale = True
                        binding = None
                    else:
                        stale = False
                        binding = self._binding
                if stale:
                    self._try_send_error(
                        conn, "STALE_CONNECTION", payload=payload
                    )
                    break
                assert binding is not None
                try:
                    with _wait_cancellation_scope(self._wait_cancel):
                        response = self._contract.handle(payload, binding)
                except Exception:
                    response = build_core_error("INTERNAL_ERROR")
                try:
                    if not _validate_response_envelope(response):
                        response = build_core_error("INTERNAL_ERROR")
                except Exception:
                    response = build_core_error("INTERNAL_ERROR")
                if not self._send_response(conn, response):
                    break
        finally:
            try:
                conn.close()
            except OSError:
                pass
            with self._cond:
                self._conns.discard(conn)
                self._conn_events.pop(conn, None)
                self._threads.discard(current)
                self._cond.notify_all()

    def stop(
        self, *, timeout_s: float | None = None
    ) -> LocalServiceShutdownReceipt:
        effective = (
            self._io_timeout_s if timeout_s is None else timeout_s
        )
        if not _valid_timeout(effective):
            raise ValueError("timeout_s must be positive and finite")
        deadline = time.monotonic() + float(effective)
        with self._cond:
            self._closing = True
            self._closed = True
            self._stop_event.set()
            self._wait_cancel.cancel("service_closed")
            for event in self._conn_events.values():
                event.set()
            listener = self._listener
            self._listener = None
            conns = list(self._conns)
            accept_thread = self._accept_thread
            threads = list(self._threads)
        if listener is not None:
            try:
                listener.close()
            except OSError:
                pass
        for conn in conns:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass
        candidates = []
        if accept_thread is not None and accept_thread is not threading.current_thread():
            candidates.append(accept_thread)
        for thread in threads:
            if thread is not threading.current_thread():
                candidates.append(thread)
        for thread in candidates:
            remaining = deadline - time.monotonic()
            if remaining > 0:
                thread.join(remaining)
        if self._socket_created:
            identity = self._socket_identity
            if identity is not None:
                unlink_socket(self._path, identity)
            self._socket_created = False
            self._socket_identity = None
        with self._cond:
            active = len(self._conns)
            lingering = 0
            if (
                accept_thread is not None
                and accept_thread is not threading.current_thread()
                and accept_thread.is_alive()
            ):
                lingering += 1
            lingering += sum(
                1
                for thread in self._threads
                if thread is not threading.current_thread()
                and thread.is_alive()
            )
            self._threads = {
                thread
                for thread in self._threads
                if thread.is_alive()
            }
        complete = active == 0 and lingering == 0
        code = "CLOSED" if complete else "CLOSE_TIMEOUT"
        return LocalServiceShutdownReceipt(
            status="ok" if complete else "timeout",
            code=code,
            message=(
                "Local core service closed cleanly."
                if complete
                else "Local core service close timed out with unfinished connections."
            ),
            active_connections=active,
            lingering_threads=lingering,
        )

    def close(
        self, *, timeout_s: float | None = None
    ) -> LocalServiceShutdownReceipt:
        return self.stop(timeout_s=timeout_s)

    def __enter__(self) -> "LocalCoreService":
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


class SyntheticCore:
    """Lightweight synthetic Core client for the versioned local contract."""

    def __init__(
        self,
        socket_path: Any,
        *,
        max_frame_bytes: int = 65536,
        max_depth: int = 32,
        connect_timeout_s: float = 2.0,
        request_timeout_s: float = 2.0,
    ) -> None:
        self._client = JsonFrameClient(
            socket_path,
            max_frame_bytes=max_frame_bytes,
            max_depth=max_depth,
            connect_timeout_s=connect_timeout_s,
            request_timeout_s=request_timeout_s,
        )
        self._message_lock = threading.Lock()
        self._message_counter = 0
        self._message_domain = (
            f"core-{os.getpid()}-{os.urandom(4).hex()}"
        )

    @property
    def connected(self) -> bool:
        return self._client.connected

    def connect(self) -> None:
        self._client.connect()

    def reconnect(self) -> None:
        self._client.reconnect()

    def close(self) -> None:
        self._client.close()

    def _next_message_id(self) -> str:
        with self._message_lock:
            self._message_counter += 1
            return (
                f"{self._message_domain}-{self._message_counter}-"
                f"{time.monotonic_ns() % 1000000007}"
            )

    def _request(
        self,
        method: str,
        fields: dict[str, Any] | None = None,
        *,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "version": CORE_PROTOCOL_VERSION,
            "message_id": self._next_message_id(),
            "method": method,
        }
        if fields:
            payload.update(fields)
        response = self._client.request(payload, timeout_s=timeout_s)
        try:
            envelope_valid = _validate_response_envelope(response)
        except Exception:
            envelope_valid = False
        if not envelope_valid:
            self._client.close()
            raise IpcError("INVALID_MESSAGE")
        if response.get("message_id") is None:
            self._client.close()
            if (
                response.get("ok") is False
                and response.get("method") is None
                and response.get("operation") is None
                and response.get("tool_call_id") is None
            ):
                error = response["error"]
                raise IpcError(error["code"])
            raise IpcError("INVALID_MESSAGE")
        expected_operation = (
            fields.get("operation")
            if fields and method != "list_tools"
            else None
        )
        expected_tool_call_id = (
            fields.get("tool_call_id")
            if fields and method != "list_tools"
            else None
        )
        if (
            response.get("message_id") != payload["message_id"]
            or response.get("method") != method
            or response.get("operation") != expected_operation
            or response.get("tool_call_id") != expected_tool_call_id
        ):
            self._client.close()
            raise IpcError("INVALID_MESSAGE")
        if response.get("ok"):
            try:
                if method == "list_tools":
                    result_valid = _validate_list_tools_result(
                        response.get("result")
                    )
                else:
                    result_valid = _validate_task_result(
                        method, payload, response.get("result")
                    )
            except Exception:
                result_valid = False
            if not result_valid:
                self._client.close()
                raise IpcError("INVALID_MESSAGE")
        return response

    def list_tools(
        self, *, timeout_s: float | None = None
    ) -> dict[str, Any]:
        return self._request("list_tools", timeout_s=timeout_s)

    def submit_task(
        self,
        operation: str,
        tool_call_id: str,
        tool_id: str,
        arguments: dict[str, Any],
        *,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "submit_task",
            {
                "operation": operation,
                "tool_call_id": tool_call_id,
                "tool_id": tool_id,
                "arguments": arguments,
            },
            timeout_s=timeout_s,
        )

    def query_task(
        self,
        operation: str,
        tool_call_id: str,
        *,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "query_task",
            {
                "operation": operation,
                "tool_call_id": tool_call_id,
            },
            timeout_s=timeout_s,
        )

    def cancel_task(
        self,
        operation: str,
        tool_call_id: str,
        *,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "cancel_task",
            {
                "operation": operation,
                "tool_call_id": tool_call_id,
            },
            timeout_s=timeout_s,
        )

    def __enter__(self) -> "SyntheticCore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


SyntheticCoreClient = SyntheticCore
