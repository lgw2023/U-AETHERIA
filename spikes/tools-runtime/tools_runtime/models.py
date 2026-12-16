"""Public data models and cancellation primitives."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .schema import ParamSpec

_IDENTIFIER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.:-]{0,127}$")
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")

TERMINAL_OUTCOME_STATUS: dict[str, str] = {
    "OK": "ok",
    "TOOL_FAILED": "failed",
    "TIMEOUT": "timeout",
    "CANCELLED": "cancelled",
    "PLUGIN_STOPPED": "cancelled",
}
TERMINAL_OUTCOME_CODES = frozenset(TERMINAL_OUTCOME_STATUS)
_TOOL_EXECUTION_FAILURE_CODES = frozenset({"TOOL_FAILED", "OUTCOME_UNKNOWN"})


def valid_identifier(value: Any) -> bool:
    return isinstance(value, str) and bool(_IDENTIFIER_RE.fullmatch(value))


def valid_request_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_REQUEST_ID_RE.fullmatch(value))


def normalize_permissions(raw: Any) -> frozenset[str] | None:
    """Accept only explicit finite collections of valid permission identifiers."""

    if isinstance(raw, Mapping) or not isinstance(raw, (set, frozenset, tuple, list)):
        return None
    normalized: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not valid_identifier(item):
            return None
        normalized.append(item)
    return frozenset(normalized)


@dataclass(frozen=True)
class ToolRequest:
    request_id: str
    tool_id: str
    arguments: Mapping[str, Any]


class ToolCancelled(Exception):
    """Raised by ``CancellationToken.raise_if_cancelled`` inside a handler."""

    def __init__(self, reason: str = "cancelled") -> None:
        super().__init__("tool execution cancelled")
        self.reason = reason


class ToolExecutionError(Exception):
    """Fixed handler failure signal without raw logs, details or arguments."""

    allowed_codes = _TOOL_EXECUTION_FAILURE_CODES

    def __init__(self, code: str = "TOOL_FAILED") -> None:
        if type(code) is not str or code not in _TOOL_EXECUTION_FAILURE_CODES:
            raise ValueError("unsupported tool execution error code")
        super().__init__(code)
        self._code = code

    @property
    def code(self) -> str:
        return self._code


class CancellationToken:
    """A small thread-safe, one-way cooperative cancellation signal."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._event = threading.Event()
        self._reason = ""
        self._callbacks: list[Callable[[], None]] = []

    @property
    def is_cancelled(self) -> bool:
        return self._event.is_set()

    @property
    def reason(self) -> str:
        with self._lock:
            return self._reason

    def cancel(self, reason: str = "cancelled") -> bool:
        safe_reason = reason if isinstance(reason, str) and reason else "cancelled"
        with self._lock:
            if self._event.is_set():
                return False
            self._reason = safe_reason
            self._event.set()
            callbacks = tuple(self._callbacks)
            self._callbacks.clear()
        for callback in callbacks:
            try:
                callback()
            except Exception:
                pass
        return True

    def add_callback(self, callback: Callable[[], None]) -> None:
        if not callable(callback):
            raise TypeError("callback must be callable")
        already_cancelled = False
        with self._lock:
            if self._event.is_set():
                already_cancelled = True
            else:
                self._callbacks.append(callback)
        if already_cancelled:
            callback()

    def remove_callback(self, callback: Callable[[], None]) -> None:
        with self._lock:
            try:
                self._callbacks.remove(callback)
            except ValueError:
                pass

    def _clear_callbacks(self) -> None:
        with self._lock:
            self._callbacks.clear()

    def wait(self, timeout: float | None = None) -> bool:
        """Block until cancelled or timeout; return True when cancelled."""

        return self._event.wait(timeout)

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise ToolCancelled(self.reason or "cancelled")


@dataclass(frozen=True)
class Authorization:
    """Explicit upstream grants. Empty authorization denies privileged tools."""

    permissions: frozenset[str] = field(default_factory=frozenset)
    _valid: bool = field(default=False, init=False, repr=False)

    def __post_init__(self) -> None:
        normalized = normalize_permissions(self.permissions)
        object.__setattr__(
            self, "permissions", normalized if normalized is not None else frozenset()
        )
        object.__setattr__(self, "_valid", normalized is not None)

    @classmethod
    def of(cls, *permissions: str) -> "Authorization":
        return cls(tuple(permissions))

    def allows(self, required_permissions: frozenset[str]) -> bool:
        return self._valid and required_permissions.issubset(self.permissions)


@dataclass(frozen=True)
class ToolContext:
    tool_id: str
    request_id: str
    cancellation: CancellationToken


ToolHandler = Callable[[Mapping[str, Any], ToolContext], Any]
LifecycleHook = Callable[[], None]


@dataclass(frozen=True)
class ToolSpec:
    tool_id: str
    description: str
    parameters: Mapping[str, ParamSpec]
    permissions: frozenset[str]
    handler: ToolHandler
    default_timeout_s: float = 5.0


@dataclass(frozen=True)
class PluginSpec:
    plugin_id: str
    tools: tuple[ToolSpec, ...]
    on_start: LifecycleHook | None = None
    on_disable: LifecycleHook | None = None
    on_uninstall: LifecycleHook | None = None


@dataclass(frozen=True)
class ToolReceipt:
    request_id: str | None
    tool_id: str | None
    status: str
    code: str
    message: str
    result: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "tool_id": self.tool_id,
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "result": self.result,
        }


@dataclass(frozen=True)
class LifecycleReceipt:
    plugin_id: str | None
    status: str
    code: str
    message: str
    state: str | None = None
    tools: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "plugin_id": self.plugin_id,
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "state": self.state,
            "tools": list(self.tools),
        }


@dataclass(frozen=True)
class ReceiptQuery:
    """Read-only receipt status summary; never carries a result body."""

    request_id: str | None
    tool_id: str | None
    state: str
    status: str | None
    code: str | None
    message: str
    result_available: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "tool_id": self.tool_id,
            "state": self.state,
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "result_available": self.result_available,
        }
