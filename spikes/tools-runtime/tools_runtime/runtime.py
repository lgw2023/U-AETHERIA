"""In-memory tool registry, plugin lifecycle and invocation runtime."""

from __future__ import annotations

import math
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from time import monotonic as _monotonic
from typing import Any

from .models import (
    Authorization,
    CancellationToken,
    LifecycleHook,
    LifecycleReceipt,
    PluginSpec,
    ToolContext,
    ToolHandler,
    ToolReceipt,
    ToolRequest,
    ToolSpec,
    normalize_permissions,
    valid_identifier,
)
from .schema import (
    ParamSpec,
    canonical_arguments,
    clone_json_result,
    compile_parameter_schema,
    snapshot_json_result,
    validate_arguments,
)

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_MAX_TIMEOUT_S = float(threading.TIMEOUT_MAX)


class PluginState:
    REGISTERED = "registered"
    STARTING = "starting"
    RUNNING = "running"
    DISABLING = "disabling"
    DISABLED = "disabled"
    UNINSTALLING = "uninstalling"
    UNINSTALLED = "uninstalled"


_TRANSITIONAL_STATES = frozenset(
    {
        PluginState.STARTING,
        PluginState.DISABLING,
        PluginState.UNINSTALLING,
    }
)

_TOOL_CODES: dict[str, tuple[str, str]] = {
    "OK": ("ok", "ok"),
    "INVALID_REQUEST": ("invalid", "Request is malformed."),
    "INVALID_ARGUMENTS": ("invalid", "Arguments failed validation."),
    "PERMISSION_DENIED": ("denied", "Required permission was not granted."),
    "TOOL_NOT_FOUND": ("not_found", "Tool was not found."),
    "TOOL_UNAVAILABLE": ("unavailable", "Tool is not available."),
    "REQUEST_CONFLICT": (
        "conflict",
        "Request ID is already bound to a different request.",
    ),
    "TOOL_FAILED": ("failed", "Tool execution failed."),
    "TIMEOUT": ("timeout", "Tool execution timed out."),
    "CANCELLED": ("cancelled", "Tool call was cancelled."),
    "PLUGIN_STOPPED": (
        "cancelled",
        "Tool call was cancelled because its plugin stopped.",
    ),
}

_LIFECYCLE_CODES: dict[str, tuple[str, str]] = {
    "PLUGIN_REGISTERED": ("ok", "Plugin registered."),
    "PLUGIN_ALREADY_REGISTERED": ("error", "Plugin ID is already registered."),
    "TOOL_ALREADY_REGISTERED": ("error", "A tool ID is already registered."),
    "INVALID_DECLARATION": ("error", "Plugin declaration is invalid."),
    "PLUGIN_NOT_FOUND": ("error", "Plugin was not found."),
    "PLUGIN_UNINSTALLED": ("error", "Plugin has been uninstalled."),
    "PLUGIN_BUSY": ("error", "Plugin lifecycle operation is already in progress."),
    "STARTED": ("ok", "Plugin started."),
    "ALREADY_RUNNING": ("ok", "Plugin is already running."),
    "PLUGIN_START_FAILED": ("error", "Plugin start hook failed."),
    "DISABLED": ("ok", "Plugin disabled."),
    "ALREADY_DISABLED": ("ok", "Plugin is already disabled."),
    "PLUGIN_DISABLE_FAILED": ("error", "Plugin disable hook failed."),
    "UNINSTALLED": ("ok", "Plugin uninstalled."),
    "ALREADY_UNINSTALLED": ("ok", "Plugin is already uninstalled."),
    "PLUGIN_UNINSTALL_FAILED": ("error", "Plugin uninstall hook failed."),
}


def _valid_id(value: Any) -> bool:
    return valid_identifier(value)


def _valid_request_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_REQUEST_ID_RE.fullmatch(value))


def _valid_timeout(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float):
        return math.isfinite(value) and 0 < value <= _MAX_TIMEOUT_S
    return 0 < value <= _MAX_TIMEOUT_S


def _tool_receipt(
    request_id: str | None,
    tool_id: str | None,
    code: str,
    result: Any = None,
) -> ToolReceipt:
    status, message = _TOOL_CODES[code]
    return ToolReceipt(
        request_id=request_id,
        tool_id=tool_id,
        status=status,
        code=code,
        message=message,
        result=result,
    )


def _lifecycle_receipt(
    plugin_id: str | None,
    code: str,
    state: str | None = None,
    tools: tuple[str, ...] = (),
) -> LifecycleReceipt:
    status, message = _LIFECYCLE_CODES[code]
    return LifecycleReceipt(
        plugin_id=plugin_id,
        status=status,
        code=code,
        message=message,
        state=state,
        tools=tools,
    )


@dataclass(frozen=True)
class _Tool:
    plugin_id: str
    tool_id: str
    parameters: dict[str, ParamSpec]
    permissions: frozenset[str]
    handler: ToolHandler
    default_timeout_s: float


@dataclass(frozen=True)
class _PluginDefinition:
    plugin_id: str
    tools: tuple[_Tool, ...]
    on_start: LifecycleHook | None
    on_disable: LifecycleHook | None
    on_uninstall: LifecycleHook | None


def _compile_tool(plugin_id: str, raw: Any) -> _Tool | None:
    if not isinstance(raw, ToolSpec):
        return None
    if not _valid_id(raw.tool_id):
        return None
    if not isinstance(raw.description, str) or not raw.description.strip():
        return None
    if not callable(raw.handler):
        return None
    if not _valid_timeout(raw.default_timeout_s):
        return None
    permissions = normalize_permissions(raw.permissions)
    if permissions is None:
        return None
    schema = compile_parameter_schema(raw.parameters)
    if schema is None:
        return None
    return _Tool(
        plugin_id=plugin_id,
        tool_id=raw.tool_id,
        parameters=schema,
        permissions=permissions,
        handler=raw.handler,
        default_timeout_s=float(raw.default_timeout_s),
    )


def _compile_plugin(raw: Any) -> _PluginDefinition | None:
    if not isinstance(raw, PluginSpec):
        return None
    if not _valid_id(raw.plugin_id):
        return None
    if not isinstance(raw.tools, (tuple, list)) or not raw.tools:
        return None
    hooks = (raw.on_start, raw.on_disable, raw.on_uninstall)
    if any(hook is not None and not callable(hook) for hook in hooks):
        return None
    compiled_tools: list[_Tool] = []
    seen_ids: set[str] = set()
    for raw_tool in raw.tools:
        tool = _compile_tool(raw.plugin_id, raw_tool)
        if tool is None or tool.tool_id in seen_ids:
            return None
        seen_ids.add(tool.tool_id)
        compiled_tools.append(tool)
    return _PluginDefinition(
        plugin_id=raw.plugin_id,
        tools=tuple(compiled_tools),
        on_start=raw.on_start,
        on_disable=raw.on_disable,
        on_uninstall=raw.on_uninstall,
    )


@dataclass
class _PluginRecord:
    definition: _PluginDefinition
    state: str
    tool_ids: tuple[str, ...]
    active: set["_RequestRecord"] = field(default_factory=set)


@dataclass(eq=False)
class _RequestRecord:
    request_id: str
    tool_id: str
    plugin_id: str
    fingerprint: str
    token: CancellationToken
    deadline: float
    abort_reason: str | None = None
    worker_done: bool = False
    handler_failed: bool = False
    handler_result: Any = None
    receipt: ToolReceipt | None = None
    finalized: bool = False


class ToolRuntime:
    """Owns plugins, tool declarations, lifecycle and idempotent calls.

    All state is in-memory and scoped to one runtime instance. Handlers are
    trusted plugin code and must cooperate with cancellation tokens.
    """

    def __init__(self, *, cleanup_grace_s: float = 0.5) -> None:
        if not _valid_timeout(cleanup_grace_s):
            raise ValueError(
                "cleanup_grace_s must be positive and within threading.TIMEOUT_MAX"
            )
        self._cleanup_grace_s = float(cleanup_grace_s)
        self._cond = threading.Condition(threading.RLock())
        self._plugins: dict[str, _PluginRecord] = {}
        self._tools: dict[str, _Tool] = {}
        self._reserved_tool_ids: set[str] = set()
        self._requests: dict[str, _RequestRecord] = {}

    # ------------------------------------------------------------------
    # Plugin lifecycle
    # ------------------------------------------------------------------

    def register_plugin(self, plugin: PluginSpec) -> LifecycleReceipt:
        raw_id = plugin.plugin_id if isinstance(plugin, PluginSpec) else None
        safe_id = raw_id if _valid_id(raw_id) else None
        try:
            definition = _compile_plugin(plugin)
        except Exception:
            definition = None
        if definition is None:
            return _lifecycle_receipt(safe_id, "INVALID_DECLARATION")

        plugin_id = definition.plugin_id
        tool_ids = tuple(tool.tool_id for tool in definition.tools)
        with self._cond:
            existing = self._plugins.get(plugin_id)
            if existing is not None:
                return _lifecycle_receipt(
                    plugin_id,
                    "PLUGIN_ALREADY_REGISTERED",
                    existing.state,
                    existing.tool_ids,
                )
            if any(tool_id in self._reserved_tool_ids for tool_id in tool_ids):
                return _lifecycle_receipt(plugin_id, "TOOL_ALREADY_REGISTERED")
            record = _PluginRecord(
                definition=definition,
                state=PluginState.REGISTERED,
                tool_ids=tool_ids,
            )
            self._plugins[plugin_id] = record
            for tool in definition.tools:
                self._tools[tool.tool_id] = tool
                self._reserved_tool_ids.add(tool.tool_id)
            return _lifecycle_receipt(
                plugin_id,
                "PLUGIN_REGISTERED",
                record.state,
                record.tool_ids,
            )

    def start_plugin(self, plugin_id: str) -> LifecycleReceipt:
        safe_id = plugin_id if _valid_id(plugin_id) else None
        with self._cond:
            record = self._plugins.get(plugin_id) if isinstance(plugin_id, str) else None
            if record is None:
                return _lifecycle_receipt(safe_id, "PLUGIN_NOT_FOUND")
            pid = record.definition.plugin_id
            tools = record.tool_ids
            if record.state == PluginState.RUNNING:
                return _lifecycle_receipt(pid, "ALREADY_RUNNING", record.state, tools)
            if record.state == PluginState.UNINSTALLED:
                return _lifecycle_receipt(pid, "PLUGIN_UNINSTALLED", record.state, tools)
            if record.state not in (PluginState.REGISTERED, PluginState.DISABLED):
                return _lifecycle_receipt(pid, "PLUGIN_BUSY", record.state, tools)
            previous_state = record.state
            record.state = PluginState.STARTING
            hook = record.definition.on_start

        failed = False
        if hook is not None:
            try:
                hook()
            except BaseException:
                failed = True

        with self._cond:
            if failed:
                record.state = previous_state
                return _lifecycle_receipt(
                    pid, "PLUGIN_START_FAILED", record.state, tools
                )
            record.state = PluginState.RUNNING
            return _lifecycle_receipt(pid, "STARTED", record.state, tools)

    def disable_plugin(self, plugin_id: str) -> LifecycleReceipt:
        safe_id = plugin_id if _valid_id(plugin_id) else None
        with self._cond:
            record = self._plugins.get(plugin_id) if isinstance(plugin_id, str) else None
            if record is None:
                return _lifecycle_receipt(safe_id, "PLUGIN_NOT_FOUND")
            pid = record.definition.plugin_id
            tools = record.tool_ids
            if record.state == PluginState.DISABLED:
                return _lifecycle_receipt(pid, "ALREADY_DISABLED", record.state, tools)
            if record.state == PluginState.UNINSTALLED:
                return _lifecycle_receipt(pid, "PLUGIN_UNINSTALLED", record.state, tools)
            if record.state == PluginState.REGISTERED:
                record.state = PluginState.DISABLED
                return _lifecycle_receipt(pid, "DISABLED", record.state, tools)
            if record.state != PluginState.RUNNING:
                return _lifecycle_receipt(pid, "PLUGIN_BUSY", record.state, tools)
            record.state = PluginState.DISABLING
            hook = record.definition.on_disable

        self._stop_in_flight(record)
        failed = False
        if hook is not None:
            try:
                hook()
            except BaseException:
                failed = True

        with self._cond:
            record.state = PluginState.DISABLED
            code = "PLUGIN_DISABLE_FAILED" if failed else "DISABLED"
            return _lifecycle_receipt(pid, code, record.state, tools)

    def uninstall_plugin(self, plugin_id: str) -> LifecycleReceipt:
        safe_id = plugin_id if _valid_id(plugin_id) else None
        with self._cond:
            record = self._plugins.get(plugin_id) if isinstance(plugin_id, str) else None
            if record is None:
                return _lifecycle_receipt(safe_id, "PLUGIN_NOT_FOUND")
            pid = record.definition.plugin_id
            tools = record.tool_ids
            if record.state == PluginState.UNINSTALLED:
                return _lifecycle_receipt(pid, "ALREADY_UNINSTALLED", record.state, tools)
            if record.state in _TRANSITIONAL_STATES:
                return _lifecycle_receipt(pid, "PLUGIN_BUSY", record.state, tools)
            was_running = record.state == PluginState.RUNNING
            record.state = PluginState.UNINSTALLING
            disable_hook = record.definition.on_disable if was_running else None
            uninstall_hook = record.definition.on_uninstall

        self._stop_in_flight(record)
        failed = False
        for hook in (disable_hook, uninstall_hook):
            if hook is not None:
                try:
                    hook()
                except BaseException:
                    failed = True

        with self._cond:
            for tool_id in tools:
                self._tools.pop(tool_id, None)
            record.state = PluginState.UNINSTALLED
            self._cond.notify_all()
            code = "PLUGIN_UNINSTALL_FAILED" if failed else "UNINSTALLED"
            return _lifecycle_receipt(pid, code, record.state, tools)

    def _stop_in_flight(self, plugin: _PluginRecord) -> None:
        with self._cond:
            tokens: list[CancellationToken] = []
            for record in list(plugin.active):
                if self._mark_abort_locked(record, "plugin_stopped"):
                    tokens.append(record.token)
        for token in tokens:
            token.cancel("plugin_stopped")
        with self._cond:
            self._cond.wait_for(lambda: not plugin.active)

    # ------------------------------------------------------------------
    # Invocation
    # ------------------------------------------------------------------

    def invoke(
        self,
        request: ToolRequest,
        authorization: Authorization,
        *,
        timeout_s: float | None = None,
        cancel_token: CancellationToken | None = None,
    ) -> ToolReceipt:
        if not isinstance(request, ToolRequest):
            return _tool_receipt(None, None, "INVALID_REQUEST")

        safe_request_id = (
            request.request_id if _valid_request_id(request.request_id) else None
        )
        safe_tool_id = request.tool_id if _valid_id(request.tool_id) else None
        if safe_request_id is None or safe_tool_id is None:
            return _tool_receipt(safe_request_id, safe_tool_id, "INVALID_REQUEST")
        if timeout_s is not None and not _valid_timeout(timeout_s):
            return _tool_receipt(safe_request_id, safe_tool_id, "INVALID_REQUEST")
        if cancel_token is not None and not isinstance(cancel_token, CancellationToken):
            return _tool_receipt(safe_request_id, safe_tool_id, "INVALID_REQUEST")
        if not isinstance(authorization, Authorization):
            return _tool_receipt(safe_request_id, safe_tool_id, "PERMISSION_DENIED")

        record: _RequestRecord | None = None
        handler: ToolHandler | None = None
        normalized: dict[str, Any] | None = None

        with self._cond:
            tool = self._tools.get(safe_tool_id)
            if tool is None:
                return _tool_receipt(safe_request_id, safe_tool_id, "TOOL_NOT_FOUND")
            plugin = self._plugins[tool.plugin_id]
            if plugin.state != PluginState.RUNNING:
                return _tool_receipt(safe_request_id, safe_tool_id, "TOOL_UNAVAILABLE")
            if not authorization.allows(tool.permissions):
                return _tool_receipt(safe_request_id, safe_tool_id, "PERMISSION_DENIED")

            try:
                normalized = validate_arguments(tool.parameters, request.arguments)
            except Exception:
                normalized = None
            if normalized is None:
                return _tool_receipt(
                    safe_request_id, safe_tool_id, "INVALID_ARGUMENTS"
                )
            try:
                fingerprint = canonical_arguments(normalized)
            except (TypeError, ValueError):
                return _tool_receipt(
                    safe_request_id, safe_tool_id, "INVALID_ARGUMENTS"
                )

            existing = self._requests.get(safe_request_id)
            if existing is not None:
                if existing.tool_id != safe_tool_id or existing.fingerprint != fingerprint:
                    return _tool_receipt(
                        safe_request_id, safe_tool_id, "REQUEST_CONFLICT"
                    )
                while not existing.finalized:
                    self._cond.wait()
                cached = existing.receipt
                if cached is None:  # defensive; finalized records always have one
                    return _tool_receipt(safe_request_id, safe_tool_id, "TOOL_FAILED")
                return self._clone_receipt(cached)

            selected_timeout = float(
                timeout_s if timeout_s is not None else tool.default_timeout_s
            )
            record = _RequestRecord(
                request_id=safe_request_id,
                tool_id=safe_tool_id,
                plugin_id=tool.plugin_id,
                fingerprint=fingerprint,
                token=CancellationToken(),
                deadline=_monotonic() + selected_timeout,
            )
            self._requests[safe_request_id] = record
            plugin.active.add(record)
            handler = tool.handler

        callback = None
        if cancel_token is not None:
            callback = lambda: self._request_abort(record, "cancelled")
            cancel_token.add_callback(callback)
        try:
            assert handler is not None and normalized is not None
            return self._run_owned(record, handler, normalized)
        finally:
            if cancel_token is not None and callback is not None:
                cancel_token.remove_callback(callback)

    def _run_owned(
        self,
        record: _RequestRecord,
        handler: ToolHandler,
        arguments: dict[str, Any],
    ) -> ToolReceipt:
        with self._cond:
            if record.abort_reason is not None:
                receipt = self._abort_receipt(record, record.abort_reason)
                self._finish_locked(record, receipt)
                return receipt
            context = ToolContext(
                tool_id=record.tool_id,
                request_id=record.request_id,
                cancellation=record.token,
            )
            worker = threading.Thread(
                target=self._worker_main,
                args=(record, handler, arguments, context),
                name="tools-runtime-call",
                daemon=True,
            )
            try:
                worker.start()
            except BaseException:
                record.worker_done = True
                record.handler_failed = True
                self._cond.notify_all()

        abort_reason: str | None = None
        with self._cond:
            while True:
                if record.worker_done:
                    if record.abort_reason is None:
                        receipt = self._result_receipt_locked(record)
                        self._finish_locked(record, receipt)
                        return self._clone_receipt(receipt)
                    abort_reason = record.abort_reason
                    break
                if record.abort_reason is not None:
                    abort_reason = record.abort_reason
                    break
                remaining = record.deadline - _monotonic()
                if remaining <= 0:
                    if self._mark_abort_locked(record, "timeout"):
                        abort_reason = "timeout"
                        break
                    continue
                self._cond.wait(min(remaining, _MAX_TIMEOUT_S))

        assert abort_reason is not None
        record.token.cancel(abort_reason)
        with self._cond:
            if not record.worker_done:
                self._wait_for_locked(
                    lambda: record.worker_done, self._cleanup_grace_s
                )
            receipt = self._abort_receipt(record, abort_reason)
            self._finish_locked(record, receipt)
            return receipt

    def _worker_main(
        self,
        record: _RequestRecord,
        handler: ToolHandler,
        arguments: dict[str, Any],
        context: ToolContext,
    ) -> None:
        failed = False
        result: Any = None
        skip = False
        try:
            with self._cond:
                if record.abort_reason is not None or record.finalized:
                    skip = True
                elif _monotonic() >= record.deadline:
                    record.abort_reason = "timeout"
                    self._cond.notify_all()
                    skip = True
            if not skip:
                try:
                    raw_result = handler(arguments, context)
                    result = snapshot_json_result(raw_result)
                except BaseException:
                    failed = True
                    result = None
        finally:
            with self._cond:
                if record.abort_reason is None and _monotonic() >= record.deadline:
                    record.abort_reason = "timeout"
                record.worker_done = True
                record.handler_failed = failed
                record.handler_result = result
                self._cond.notify_all()

    def _request_abort(self, record: _RequestRecord, reason: str) -> None:
        with self._cond:
            if not self._mark_abort_locked(record, reason):
                return
        record.token.cancel(reason)

    def _mark_abort_locked(self, record: _RequestRecord, reason: str) -> bool:
        if record.finalized or record.worker_done or record.abort_reason is not None:
            return False
        record.abort_reason = reason
        self._cond.notify_all()
        return True

    @staticmethod
    def _result_receipt_locked(record: _RequestRecord) -> ToolReceipt:
        if record.handler_failed:
            return _tool_receipt(record.request_id, record.tool_id, "TOOL_FAILED")
        return _tool_receipt(
            record.request_id,
            record.tool_id,
            "OK",
            result=record.handler_result,
        )

    @staticmethod
    def _abort_receipt(record: _RequestRecord, reason: str) -> ToolReceipt:
        if reason == "timeout":
            code = "TIMEOUT"
        elif reason == "plugin_stopped":
            code = "PLUGIN_STOPPED"
        else:
            code = "CANCELLED"
        return _tool_receipt(record.request_id, record.tool_id, code)

    def _wait_for_locked(
        self, predicate: Callable[[], bool], timeout_s: float
    ) -> bool:
        end = _monotonic() + timeout_s
        while not predicate():
            remaining = end - _monotonic()
            if remaining <= 0:
                return predicate()
            self._cond.wait(min(remaining, _MAX_TIMEOUT_S))
        return True

    @staticmethod
    def _clone_receipt(receipt: ToolReceipt) -> ToolReceipt:
        result = (
            clone_json_result(receipt.result) if receipt.status == "ok" else None
        )
        return ToolReceipt(
            request_id=receipt.request_id,
            tool_id=receipt.tool_id,
            status=receipt.status,
            code=receipt.code,
            message=receipt.message,
            result=result,
        )

    def _finish_locked(self, record: _RequestRecord, receipt: ToolReceipt) -> None:
        record.receipt = receipt
        record.finalized = True
        plugin = self._plugins.get(record.plugin_id)
        if plugin is not None:
            plugin.active.discard(record)
        self._cond.notify_all()
