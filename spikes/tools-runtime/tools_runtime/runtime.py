"""In-memory tool registry, plugin lifecycle and invocation runtime."""

from __future__ import annotations

import hashlib
import json
import math
import threading
from collections import OrderedDict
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
    ReceiptQuery,
    TERMINAL_OUTCOME_STATUS,
    ToolContext,
    ToolExecutionError,
    ToolHandler,
    ToolReceipt,
    ToolRequest,
    ToolSpec,
    normalize_permissions,
    valid_identifier,
    valid_request_id,
)
from .schema import (
    ParamSpec,
    canonical_arguments,
    clone_json_result,
    compile_parameter_schema,
    snapshot_json_result,
    validate_arguments,
)
from .domain_binding import (
    inspect_runtime_domain,
    validate_runtime_domain,
)
from .history_store import (
    ColdHistoryRecord,
    ReliableClaimResult,
    SqliteHistoryStore,
    cold_record_matches_host_row,
)
from .store import SqliteStore, StoreError

_MAX_TIMEOUT_S = float(threading.TIMEOUT_MAX)
_HANDLER_FAILURE_CODES = frozenset({"TOOL_FAILED", "OUTCOME_UNKNOWN"})
_SUMMARY_MESSAGE = "Persisted terminal summary; result body is not stored."
_RECLAIMED_SUMMARY_MESSAGE = (
    "Terminal summary after result reclamation; result body is not stored."
)
_UNKNOWN_QUERY_MESSAGE = (
    "No trusted terminal receipt is available; outcome is unknown."
)
_NOT_FOUND_QUERY_MESSAGE = "No receipt was found for this tool and request."
_STORAGE_UNAVAILABLE_QUERY_MESSAGE = (
    "Receipt storage is unavailable; no receipt can be read."
)
_STORE_UNTRUSTED_QUERY_MESSAGE = (
    "Receipt storage data is untrusted; no receipt can be read."
)
_STORAGE_CAPACITY_QUERY_MESSAGE = (
    "History storage capacity is exhausted; no new receipt can be written."
)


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
    "OUTCOME_UNKNOWN": (
        "unknown",
        "Outcome is unknown; no trusted terminal receipt is available.",
    ),
    "TERMINAL_WRITE_FAILED": (
        "unknown",
        "Tool outcome is unknown; terminal receipt could not be persisted.",
    ),
    "STORAGE_UNAVAILABLE": (
        "storage_error",
        "Receipt storage is unavailable; tool was not executed.",
    ),
    "STORE_UNTRUSTED": (
        "storage_error",
        "Receipt storage data is untrusted; tool was not executed.",
    ),
    "STORAGE_CAPACITY": (
        "storage_error",
        "History storage capacity limit is exhausted; tool was not executed.",
    ),
}


def _safe_handler_failure_code(exc: BaseException) -> str:
    """Never trust mutable/subclass-overridable error attributes at runtime."""

    try:
        candidate = exc.code
    except BaseException:
        return "TOOL_FAILED"
    if type(candidate) is str and candidate in _HANDLER_FAILURE_CODES:
        return candidate
    return "TOOL_FAILED"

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
    return valid_request_id(value)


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


def _summary_receipt(
    request_id: str | None, tool_id: str | None, outcome_code: str
) -> ToolReceipt:
    return ToolReceipt(
        request_id=request_id,
        tool_id=tool_id,
        status="terminal_summary",
        code=outcome_code,
        message=_SUMMARY_MESSAGE,
        result=None,
    )


def _fingerprint_digest(canonical: str) -> str:
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _compact_fingerprint(fingerprint: str) -> bytes:
    compact = bytes.fromhex(fingerprint)
    if len(compact) != 32:
        raise ValueError("fingerprint must be a full 64-hex SHA-256 digest")
    return compact


def _guard_allows(guard: object | None) -> bool:
    if guard is None:
        return True
    try:
        return bool(guard())  # type: ignore[operator]
    except Exception:
        return False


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
    description: str
    parameters: dict[str, ParamSpec]
    permissions: frozenset[str]
    handler: ToolHandler
    default_timeout_s: float


def _parameter_descriptor(spec: ParamSpec) -> dict[str, Any]:
    return {
        "type": spec.kind,
        "required": spec.required,
        "choices": list(spec.choices) if spec.choices is not None else None,
        "min_value": spec.min_value,
        "max_value": spec.max_value,
        "min_length": spec.min_length,
        "max_length": spec.max_length,
        "items": (
            _parameter_descriptor(spec.items)
            if spec.items is not None
            else None
        ),
        "fields": (
            {
                name: _parameter_descriptor(child)
                for name, child in sorted(spec.fields.items())
            }
            if spec.fields is not None
            else None
        ),
        "unknown_fields": "reject" if spec.kind == "object" else None,
    }


def _catalog_entry(tool: _Tool) -> dict[str, Any]:
    return {
        "tool_id": tool.tool_id,
        "description": tool.description,
        "plugin_id": tool.plugin_id,
        "permissions": sorted(tool.permissions),
        "default_timeout_s": tool.default_timeout_s,
        "parameters": {
            "type": "object",
            "unknown_fields": "reject",
            "fields": {
                name: _parameter_descriptor(spec)
                for name, spec in sorted(tool.parameters.items())
            },
        },
    }


def _strict_json_encodable(value: Any) -> bool:
    try:
        text = json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        text.encode("utf-8", errors="strict")
        return True
    except (
        TypeError,
        ValueError,
        OverflowError,
        UnicodeEncodeError,
        RecursionError,
    ):
        return False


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
    tool = _Tool(
        plugin_id=plugin_id,
        tool_id=raw.tool_id,
        description=str(raw.description),
        parameters=schema,
        permissions=permissions,
        handler=raw.handler,
        default_timeout_s=float(raw.default_timeout_s),
    )
    if not _strict_json_encodable(_catalog_entry(tool)):
        return None
    return tool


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
    generation: int = 0
    active: set["_RequestRecord"] = field(default_factory=set)


@dataclass(eq=False)
class _RequestRecord:
    request_id: str
    tool_id: str
    plugin_id: str
    fingerprint: str  # fixed-length canonical-arguments SHA-256 digest
    token: CancellationToken
    deadline: float
    store_fingerprint: str | None = None
    abort_reason: str | None = None
    worker_done: bool = False
    handler_failed: bool = False
    handler_failure_code: str | None = None
    handler_result: Any = None
    receipt: ToolReceipt | None = None
    finalized: bool = False
    worker_started: bool = False
    worker_exited: threading.Event | None = None
    execution_guard: object | None = None
    compacted: bool = False
    task_owner: object | None = None
    task_owner_protected: bool = False
    waiters: int = 0
    compaction_pending: bool = False
    completion_seq: int = 0
    reliable_claim_token: bytes | None = None
    reliable_claim_source: str | None = None
    reliable_terminal_written: bool = False
    expected_host_domain: Any = None
    expected_history_domain: Any = None


class _SealedRequest:
    """Slot-based terminal tombstone retaining replay and query evidence."""

    __slots__ = (
        "request_id",
        "tool_id",
        "plugin_id",
        "_fingerprint",
        "token",
        "deadline",
        "store_fingerprint",
        "abort_reason",
        "worker_done",
        "handler_failed",
        "handler_failure_code",
        "handler_result",
        "receipt",
        "finalized",
        "worker_started",
        "worker_exited",
        "execution_guard",
        "compacted",
        "task_owner",
        "task_owner_protected",
        "waiters",
        "compaction_pending",
        "completion_seq",
    )

    def __init__(self, record: _RequestRecord) -> None:
        self.request_id = record.request_id
        self.tool_id = record.tool_id
        self.plugin_id = record.plugin_id
        self._fingerprint = _compact_fingerprint(record.fingerprint)
        self.token = None
        self.deadline = 0.0
        self.store_fingerprint = None
        self.abort_reason = None
        self.worker_done = True
        self.handler_failed = record.handler_failed
        self.handler_failure_code = record.handler_failure_code
        self.handler_result = None
        self.receipt = record.receipt
        self.finalized = True
        self.worker_started = False
        self.worker_exited = None
        self.execution_guard = None
        self.compacted = True
        self.task_owner = record.task_owner
        self.task_owner_protected = record.task_owner_protected
        self.waiters = 0
        self.compaction_pending = False
        self.completion_seq = record.completion_seq

    @property
    def fingerprint(self) -> str:
        return self._fingerprint.hex()


@dataclass(frozen=True)
class _PreparedTask:
    request_id: str
    tool_id: str
    plugin_id: str
    plugin_generation: int
    required_permissions: frozenset[str]
    fingerprint: str  # fixed-length canonical-arguments SHA-256 digest
    normalized_arguments: dict[str, Any]
    timeout_s: float
    authorization: Authorization


class ToolRuntime:
    """Owns plugins, tool declarations, lifecycle and idempotent calls.

    By default all state is in-memory and scoped to one runtime instance.
    Passing ``store=SqliteStore(path)`` explicitly enables local durable
    request claims and read-only receipt summaries across instances/restarts.
    Handlers are trusted plugin code and must cooperate with cancellation
    tokens.
    """

    def __init__(
        self,
        *,
        cleanup_grace_s: float = 0.5,
        store: SqliteStore | None = None,
        max_full_receipts: int | None = None,
        seal_compacted_requests: bool = False,
        evict_durable_requests: bool = False,
        history_store: SqliteHistoryStore | None = None,
        history_keep_terminal: int | None = 0,
        reliable_step_hook: Callable[[str, str], None] | None = None,
    ) -> None:
        if not _valid_timeout(cleanup_grace_s):
            raise ValueError(
                "cleanup_grace_s must be positive and within threading.TIMEOUT_MAX"
            )
        if store is not None and not isinstance(store, SqliteStore):
            raise TypeError("store must be a SqliteStore or None")
        if max_full_receipts is not None and (
            isinstance(max_full_receipts, bool)
            or not isinstance(max_full_receipts, int)
            or max_full_receipts < 0
        ):
            raise ValueError(
                "max_full_receipts must be a non-negative integer or None"
            )
        if not isinstance(seal_compacted_requests, bool):
            raise TypeError("seal_compacted_requests must be a bool")
        if not isinstance(evict_durable_requests, bool):
            raise TypeError("evict_durable_requests must be a bool")
        if evict_durable_requests and store is None:
            raise ValueError(
                "evict_durable_requests requires a SqliteStore"
            )
        if history_store is not None and not isinstance(
            history_store, SqliteHistoryStore
        ):
            raise TypeError(
                "history_store must be a SqliteHistoryStore or None"
            )
        if history_keep_terminal is not None and (
            isinstance(history_keep_terminal, bool)
            or not isinstance(history_keep_terminal, int)
            or history_keep_terminal < 0
        ):
            raise ValueError(
                "history_keep_terminal must be a non-negative integer or None"
            )
        if reliable_step_hook is not None and not callable(
            reliable_step_hook
        ):
            raise TypeError(
                "reliable_step_hook must be callable or None"
            )
        self._cleanup_grace_s = float(cleanup_grace_s)
        self._store = store
        self._max_full_receipts = max_full_receipts
        self._seal_compacted_requests = seal_compacted_requests
        self._evict_durable_requests = evict_durable_requests
        self._history_store = history_store
        self._domain_expected_pair: tuple[Any, Any] | None = None
        self._last_domain_failure_diagnostic: dict[str, Any] | None = None
        self._history_keep_terminal = history_keep_terminal
        self._reliable_step_hook = reliable_step_hook
        self._cond = threading.Condition(threading.RLock())
        self._plugins: dict[str, _PluginRecord] = {}
        self._tools: dict[str, _Tool] = {}
        self._reserved_tool_ids: set[str] = set()
        self._requests: dict[str, _RequestRecord | _SealedRequest] = {}
        self._full_receipt_requests = 0
        self._sealed_requests_total = 0
        self._evicted_requests_total = 0
        self._compacted_requests_total = 0
        self._retention_candidates: OrderedDict[
            str, _RequestRecord
        ] = OrderedDict()
        self._retention_candidates_peak = 0
        self._retention_candidates_pruned = 0
        self._cold_spilled_requests_total = 0
        self._cold_spill_failures_total = 0
        self._cold_spill_skipped_total = 0
        self._reliable_claims_total = 0
        self._reliable_claim_existing_total = 0
        self._reliable_claim_conflicts_total = 0
        self._reliable_finishes_total = 0
        self._reliable_finish_failures_total = 0
        self._reliable_archived_requests_total = 0
        self._reliable_hook_errors_total = 0
        self._completion_seq = 0
        self._lifecycle_listeners: list[
            Callable[[str, str, tuple[str, ...]], None]
        ] = []

    def _add_lifecycle_listener(
        self, listener: Callable[[str, str, tuple[str, ...]], None]
    ) -> None:
        with self._cond:
            if listener not in self._lifecycle_listeners:
                self._lifecycle_listeners.append(listener)

    def _remove_lifecycle_listener(
        self, listener: Callable[[str, str, tuple[str, ...]], None]
    ) -> None:
        with self._cond:
            try:
                self._lifecycle_listeners.remove(listener)
            except ValueError:
                pass

    def _notify_lifecycle_listeners(
        self, event: str, plugin_id: str, tool_ids: tuple[str, ...]
    ) -> None:
        with self._cond:
            listeners = tuple(self._lifecycle_listeners)
        for listener in listeners:
            try:
                listener(event, plugin_id, tool_ids)
            except Exception:
                pass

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
            record.generation += 1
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
            record.generation += 1
            hook = record.definition.on_disable

        self._notify_lifecycle_listeners("plugin_stopping", pid, tools)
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
            record.generation += 1
            disable_hook = record.definition.on_disable if was_running else None
            uninstall_hook = record.definition.on_uninstall

        self._notify_lifecycle_listeners("plugin_stopping", pid, tools)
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
    # Read-only catalog
    # ------------------------------------------------------------------

    def list_tools(self, authorization: Authorization) -> list[dict[str, Any]]:
        """Return a fresh, sorted catalog snapshot allowed by current state."""

        if not isinstance(authorization, Authorization):
            return []
        with self._cond:
            entries = []
            for tool in self._tools.values():
                plugin = self._plugins[tool.plugin_id]
                if plugin.state != PluginState.RUNNING:
                    continue
                if not authorization.allows(tool.permissions):
                    continue
                entries.append(_catalog_entry(tool))
        entries.sort(key=lambda item: item["tool_id"])
        return entries

    # ------------------------------------------------------------------
    # Invocation
    # ------------------------------------------------------------------

    def _validate_call_envelope(
        self,
        request: Any,
        authorization: Any,
        timeout_s: Any,
        cancel_token: Any,
    ) -> tuple[str | None, str | None, ToolReceipt | None]:
        if not isinstance(request, ToolRequest):
            return None, None, _tool_receipt(None, None, "INVALID_REQUEST")

        safe_request_id = (
            request.request_id if _valid_request_id(request.request_id) else None
        )
        safe_tool_id = request.tool_id if _valid_id(request.tool_id) else None
        if safe_request_id is None or safe_tool_id is None:
            return (
                safe_request_id,
                safe_tool_id,
                _tool_receipt(safe_request_id, safe_tool_id, "INVALID_REQUEST"),
            )
        if timeout_s is not None and not _valid_timeout(timeout_s):
            return (
                safe_request_id,
                safe_tool_id,
                _tool_receipt(safe_request_id, safe_tool_id, "INVALID_REQUEST"),
            )
        if cancel_token is not None and not isinstance(cancel_token, CancellationToken):
            return (
                safe_request_id,
                safe_tool_id,
                _tool_receipt(safe_request_id, safe_tool_id, "INVALID_REQUEST"),
            )
        if not isinstance(authorization, Authorization):
            return (
                safe_request_id,
                safe_tool_id,
                _tool_receipt(safe_request_id, safe_tool_id, "PERMISSION_DENIED"),
            )
        return safe_request_id, safe_tool_id, None

    def _validate_call_locked(
        self,
        safe_request_id: str,
        safe_tool_id: str,
        authorization: Authorization,
        arguments: Any,
        *,
        expected_generation: int | None = None,
    ) -> tuple[
        ToolReceipt | None,
        _Tool | None,
        _PluginRecord | None,
        dict[str, Any] | None,
        str | None,
    ]:
        tool = self._tools.get(safe_tool_id)
        if tool is None:
            return (
                _tool_receipt(safe_request_id, safe_tool_id, "TOOL_NOT_FOUND"),
                None,
                None,
                None,
                None,
            )
        plugin = self._plugins[tool.plugin_id]
        if plugin.state != PluginState.RUNNING:
            return (
                _tool_receipt(safe_request_id, safe_tool_id, "TOOL_UNAVAILABLE"),
                None,
                None,
                None,
                None,
            )
        if expected_generation is not None and plugin.generation != expected_generation:
            return (
                _tool_receipt(safe_request_id, safe_tool_id, "PLUGIN_STOPPED"),
                None,
                None,
                None,
                None,
            )
        if not authorization.allows(tool.permissions):
            return (
                _tool_receipt(safe_request_id, safe_tool_id, "PERMISSION_DENIED"),
                None,
                None,
                None,
                None,
            )
        try:
            normalized = validate_arguments(tool.parameters, arguments)
        except Exception:
            normalized = None
        if normalized is None:
            return (
                _tool_receipt(safe_request_id, safe_tool_id, "INVALID_ARGUMENTS"),
                None,
                None,
                None,
                None,
            )
        try:
            fingerprint = canonical_arguments(normalized)
        except (TypeError, ValueError, UnicodeEncodeError):
            return (
                _tool_receipt(safe_request_id, safe_tool_id, "INVALID_ARGUMENTS"),
                None,
                None,
                None,
                None,
            )
        return None, tool, plugin, normalized, fingerprint

    def _prepare_task_submission(
        self,
        request: Any,
        authorization: Any,
        timeout_s: Any,
    ) -> tuple[ToolReceipt | None, _PreparedTask | None]:
        safe_request_id, safe_tool_id, failure = self._validate_call_envelope(
            request, authorization, timeout_s, None
        )
        if failure is not None:
            return failure, None
        assert safe_request_id is not None and safe_tool_id is not None
        domain_code = self._dual_domain_failure(auto_new=True)
        if domain_code is not None:
            return (
                _tool_receipt(
                    safe_request_id, safe_tool_id, domain_code
                ),
                None,
            )
        with self._cond:
            (
                failure,
                tool,
                plugin,
                normalized,
                fingerprint,
            ) = self._validate_call_locked(
                safe_request_id,
                safe_tool_id,
                authorization,
                request.arguments,
            )
            if failure is not None:
                return failure, None
            assert (
                tool is not None
                and plugin is not None
                and normalized is not None
                and fingerprint is not None
            )
            selected_timeout = float(
                timeout_s
                if timeout_s is not None
                else tool.default_timeout_s
            )
            try:
                fingerprint_digest = _fingerprint_digest(fingerprint)
            except (TypeError, ValueError, UnicodeEncodeError):
                return (
                    _tool_receipt(
                        safe_request_id,
                        safe_tool_id,
                        "INVALID_ARGUMENTS",
                    ),
                    None,
                )
            prepared = _PreparedTask(
                request_id=safe_request_id,
                tool_id=safe_tool_id,
                plugin_id=tool.plugin_id,
                plugin_generation=plugin.generation,
                required_permissions=tool.permissions,
                fingerprint=fingerprint_digest,
                normalized_arguments=clone_json_result(normalized),
                timeout_s=selected_timeout,
                authorization=authorization,
            )
            return None, prepared

    def invoke(
        self,
        request: ToolRequest,
        authorization: Authorization,
        *,
        timeout_s: float | None = None,
        cancel_token: CancellationToken | None = None,
    ) -> ToolReceipt:
        return self._invoke_impl(
            request,
            authorization,
            timeout_s=timeout_s,
            cancel_token=cancel_token,
        )

    def _invoke_impl(
        self,
        request: Any,
        authorization: Any,
        *,
        timeout_s: Any = None,
        cancel_token: Any = None,
        worker_exited: threading.Event | None = None,
        expected_generation: int | None = None,
        authorization_guard: object | None = None,
        task_owner: object | None = None,
        task_owner_protected: bool = False,
        reliable_context: dict[str, Any] | None = None,
    ) -> ToolReceipt:
        delegated = False
        duplicate_record: _RequestRecord | _SealedRequest | None = None
        cached_duplicate: ToolReceipt | None = None
        try:
            safe_request_id, safe_tool_id, failure = self._validate_call_envelope(
                request, authorization, timeout_s, cancel_token
            )
            if failure is not None:
                return failure
            assert safe_request_id is not None and safe_tool_id is not None
            if not _guard_allows(authorization_guard):
                return _tool_receipt(
                    safe_request_id, safe_tool_id, "CANCELLED"
                )

            record: _RequestRecord | None = None
            handler: ToolHandler | None = None
            normalized: dict[str, Any] | None = None

            with self._cond:
                (
                    failure,
                    tool,
                    plugin,
                    normalized,
                    fingerprint,
                ) = self._validate_call_locked(
                    safe_request_id,
                    safe_tool_id,
                    authorization,
                    request.arguments,
                    expected_generation=expected_generation,
                )
                if failure is not None:
                    return failure
                assert (
                    tool is not None
                    and plugin is not None
                    and normalized is not None
                    and fingerprint is not None
                )
                domain_code = self._dual_domain_failure(auto_new=True)
                if domain_code is not None:
                    return _tool_receipt(
                        safe_request_id, safe_tool_id, domain_code
                    )
                domain_expected_pair = self._domain_expected_pair
                store = self._store
                try:
                    fingerprint_digest = _fingerprint_digest(fingerprint)
                    store_fingerprint = (
                        fingerprint_digest if store is not None else None
                    )
                except (TypeError, ValueError, UnicodeEncodeError):
                    return _tool_receipt(
                        safe_request_id, safe_tool_id, "INVALID_ARGUMENTS"
                    )

                existing = self._requests.get(safe_request_id)
                if existing is not None:
                    if task_owner_protected or existing.task_owner_protected:
                        same_protected_owner = (
                            task_owner_protected
                            and existing.task_owner_protected
                            and task_owner is not None
                            and existing.task_owner is task_owner
                        )
                        if not same_protected_owner:
                            return _tool_receipt(
                                safe_request_id,
                                safe_tool_id,
                                "REQUEST_CONFLICT",
                            )
                    if (
                        existing.tool_id != safe_tool_id
                        or existing.fingerprint != fingerprint_digest
                    ):
                        return _tool_receipt(
                            safe_request_id, safe_tool_id, "REQUEST_CONFLICT"
                        )
                    existing.waiters += 1
                    self._cond.notify_all()
                    try:
                        while not existing.finalized:
                            self._cond.wait()
                        cached = existing.receipt
                    except BaseException:
                        self._release_waiter_locked(existing)
                        raise
                    if cached is None:
                        self._release_waiter_locked(existing)
                        return _tool_receipt(
                            safe_request_id, safe_tool_id, "TOOL_FAILED"
                        )
                    duplicate_record = existing
                    cached_duplicate = cached
                else:
                    cold_value: ColdHistoryRecord | None = None
                    if self._history_store is not None:
                        cold_state, cold_value = (
                            self._cold_lookup_locked(safe_request_id)
                        )
                        if cold_state == "error":
                            return _tool_receipt(
                                safe_request_id,
                                safe_tool_id,
                                self._storage_error_code_from_string(
                                    cold_value
                                ),
                            )
                        if (
                            cold_state == "ok"
                            and not isinstance(
                                cold_value, ColdHistoryRecord
                            )
                        ):
                            cold_value = None
                    host_row = None
                    if (
                        store is not None
                        and self._history_store is not None
                    ):
                        try:
                            host_row = (
                                store._lookup_consistency_for_host(
                                    safe_request_id
                                )
                            )
                        except StoreError as exc:
                            return _tool_receipt(
                                safe_request_id,
                                safe_tool_id,
                                self._storage_error_code(exc),
                            )
                        except Exception:
                            return _tool_receipt(
                                safe_request_id,
                                safe_tool_id,
                                "STORAGE_UNAVAILABLE",
                            )
                    if (
                        host_row is not None
                        and host_row.ownership == "managed"
                    ):
                        return _tool_receipt(
                            safe_request_id,
                            safe_tool_id,
                            "REQUEST_CONFLICT",
                        )
                    if (
                        host_row is not None
                        and host_row.ownership == "legacy"
                    ):
                        return _tool_receipt(
                            safe_request_id,
                            safe_tool_id,
                            "STORE_UNTRUSTED",
                        )
                    if host_row is not None:
                        if host_row.ownership not in (
                            "unmanaged",
                            "managed",
                        ):
                            return _tool_receipt(
                                safe_request_id,
                                safe_tool_id,
                                "STORE_UNTRUSTED",
                            )
                        if (
                            host_row.ownership == "unmanaged"
                            and cold_value is not None
                            and not cold_record_matches_host_row(
                                cold_value, host_row
                            )
                        ):
                            return _tool_receipt(
                                safe_request_id,
                                safe_tool_id,
                                "STORE_UNTRUSTED",
                            )
                    if cold_value is not None:
                        if (
                            host_row is not None
                            and host_row.ownership == "unmanaged"
                            and not cold_record_matches_host_row(
                                cold_value, host_row
                            )
                        ):
                            return _tool_receipt(
                                safe_request_id,
                                safe_tool_id,
                                "STORE_UNTRUSTED",
                            )
                        if (
                            task_owner_protected
                            or cold_value.ownership == "managed"
                        ):
                            return _tool_receipt(
                                safe_request_id,
                                safe_tool_id,
                                "REQUEST_CONFLICT",
                            )
                        if cold_value.required_permissions is not None:
                            if (
                                not isinstance(
                                    authorization, Authorization
                                )
                                or not authorization.allows(
                                    cold_value.required_permissions
                                )
                            ):
                                return _tool_receipt(
                                    safe_request_id,
                                    safe_tool_id,
                                    "PERMISSION_DENIED",
                                )
                        if (
                            cold_value.tool_id != safe_tool_id
                            or cold_value.fingerprint
                            != fingerprint_digest
                        ):
                            return _tool_receipt(
                                safe_request_id,
                                safe_tool_id,
                                "REQUEST_CONFLICT",
                            )
                        return self._cold_receipt_for_invoke(
                            cold_value,
                            safe_request_id,
                            safe_tool_id,
                        )
                    reliable_claim_token: bytes | None = None
                    reliable_claim_source: str | None = None
                    if host_row is None:
                        if self._reliable_history_enabled():
                            if (
                                cancel_token is not None
                                and getattr(
                                    cancel_token,
                                    "is_cancelled",
                                    False,
                                )
                            ):
                                return _tool_receipt(
                                    safe_request_id,
                                    safe_tool_id,
                                    "CANCELLED",
                                )
                            if (
                                (
                                    task_owner_protected
                                    or task_owner is not None
                                )
                                and reliable_context is None
                            ):
                                # A manager task must supply its manager
                                # binding/permission snapshot; never fall back
                                # to a runtime-source claim that would lose
                                # the historical permission snapshot.
                                return _tool_receipt(
                                    safe_request_id,
                                    safe_tool_id,
                                    "STORE_UNTRUSTED",
                                )
                            if reliable_context is not None:
                                ownership = reliable_context.get(
                                    "ownership"
                                )
                                manager_binding = reliable_context.get(
                                    "manager_binding"
                                )
                                grant_binding = reliable_context.get(
                                    "grant_binding"
                                )
                                required_permissions = (
                                    reliable_context.get(
                                        "required_permissions"
                                    )
                                )
                                source = reliable_context.get(
                                    "source", "manager"
                                )
                                if (
                                    ownership
                                    not in (
                                        "unmanaged",
                                        "managed",
                                    )
                                    or source
                                    not in ("manager", "runtime")
                                ):
                                    return _tool_receipt(
                                        safe_request_id,
                                        safe_tool_id,
                                        "STORE_UNTRUSTED",
                                    )
                            else:
                                ownership = "unmanaged"
                                manager_binding = None
                                grant_binding = None
                                required_permissions = None
                                source = "runtime"
                            if (
                                store is not None
                                and getattr(
                                    store,
                                    "capacity_configured",
                                    False,
                                )
                            ):
                                try:
                                    if not store.can_accept_new():
                                        return _tool_receipt(
                                            safe_request_id,
                                            safe_tool_id,
                                            "STORAGE_CAPACITY",
                                        )
                                except StoreError as exc:
                                    return _tool_receipt(
                                        safe_request_id,
                                        safe_tool_id,
                                        self._storage_error_code(
                                            exc
                                        ),
                                    )
                                except Exception:
                                    return _tool_receipt(
                                        safe_request_id,
                                        safe_tool_id,
                                        "STORAGE_UNAVAILABLE",
                                    )
                            try:
                                claim_result = (
                                    self._history_store.claim_reliable(
                                        request_id=safe_request_id,
                                        tool_id=safe_tool_id,
                                        fingerprint=fingerprint_digest,
                                        ownership=ownership,
                                        manager_binding=(
                                            manager_binding
                                        ),
                                        grant_binding=(
                                            grant_binding
                                        ),
                                        required_permissions=(
                                            required_permissions
                                        ),
                                        source=source,
                                        expected_domain=(
                                            domain_expected_pair[1]
                                            if domain_expected_pair
                                            is not None
                                            else None
                                        ),
                                    )
                                )
                            except StoreError as exc:
                                return _tool_receipt(
                                    safe_request_id,
                                    safe_tool_id,
                                    self._storage_error_code(exc),
                                )
                            except (TypeError, ValueError):
                                return _tool_receipt(
                                    safe_request_id,
                                    safe_tool_id,
                                    "STORE_UNTRUSTED",
                                )
                            except Exception:
                                return _tool_receipt(
                                    safe_request_id,
                                    safe_tool_id,
                                    "STORAGE_UNAVAILABLE",
                                )
                            if claim_result.kind != "claimed":
                                if claim_result.kind == "conflict":
                                    self._reliable_claim_conflicts_total += 1
                                else:
                                    self._reliable_claim_existing_total += 1
                                return self._reliable_receipt_from_claim(
                                    safe_request_id,
                                    safe_tool_id,
                                    claim_result,
                                )
                            reliable_claim_token = (
                                claim_result.claim_token
                            )
                            reliable_claim_source = source
                            self._reliable_claims_total += 1
                            self._emit_reliable_step(
                                "claim_committed",
                                safe_request_id,
                            )
                        elif self._history_store is not None:
                            if (
                                cancel_token is not None
                                and getattr(
                                    cancel_token,
                                    "is_cancelled",
                                    False,
                                )
                            ):
                                return _tool_receipt(
                                    safe_request_id,
                                    safe_tool_id,
                                    "CANCELLED",
                                )
                            try:
                                if (
                                    not self._history_store.can_accept_new()
                                ):
                                    if (
                                        cancel_token is not None
                                        and getattr(
                                            cancel_token,
                                            "is_cancelled",
                                            False,
                                        )
                                    ):
                                        return _tool_receipt(
                                            safe_request_id,
                                            safe_tool_id,
                                            "CANCELLED",
                                        )
                                    return _tool_receipt(
                                        safe_request_id,
                                        safe_tool_id,
                                        "STORAGE_CAPACITY",
                                    )
                            except StoreError as exc:
                                return _tool_receipt(
                                    safe_request_id,
                                    safe_tool_id,
                                    self._storage_error_code(exc),
                                )
                            except Exception:
                                return _tool_receipt(
                                    safe_request_id,
                                    safe_tool_id,
                                    "STORAGE_UNAVAILABLE",
                                )
                    selected_timeout = float(
                        timeout_s if timeout_s is not None else tool.default_timeout_s
                    )
                    record = _RequestRecord(
                        request_id=safe_request_id,
                        tool_id=safe_tool_id,
                        plugin_id=tool.plugin_id,
                        fingerprint=fingerprint_digest,
                        token=CancellationToken(),
                        deadline=_monotonic() + selected_timeout,
                        store_fingerprint=store_fingerprint,
                        worker_exited=worker_exited,
                        execution_guard=authorization_guard,
                        task_owner=task_owner,
                        task_owner_protected=task_owner_protected,
                        reliable_claim_token=reliable_claim_token,
                        reliable_claim_source=reliable_claim_source,
                        expected_host_domain=(
                            domain_expected_pair[0]
                            if domain_expected_pair is not None
                            else None
                        ),
                        expected_history_domain=(
                            domain_expected_pair[1]
                            if domain_expected_pair is not None
                            else None
                        ),
                    )
                    self._requests[safe_request_id] = record
                    if task_owner is not None:
                        try:
                            setattr(
                                task_owner,
                                "runtime_record_created",
                                True,
                            )
                        except Exception:
                            pass
                    plugin.active.add(record)
                    handler = tool.handler
                    delegated = True

            if duplicate_record is not None:
                try:
                    assert cached_duplicate is not None
                    # Clone outside the runtime lock so an owner compaction
                    # request can record deferred-compaction state while this
                    # waiter is still cloning; the last waiter then compacts
                    # under the runtime lock after obtaining its deep copy.
                    return self._clone_receipt(cached_duplicate)
                finally:
                    with self._cond:
                        self._release_waiter_locked(duplicate_record)

        finally:
            if not delegated and worker_exited is not None:
                worker_exited.set()

        # The try/finally above only covers pre-delegation returns; the normal
        # path below is reached only after `delegated = True`, so this block is
        # split out to keep the worker-exit signal ownership clear.
        callback = None
        if cancel_token is not None:
            callback = lambda: self._request_abort(record, "cancelled")
            cancel_token.add_callback(callback)
        if (
            store is None
            and record is not None
            and getattr(record, "reliable_claim_token", None)
            is not None
        ):
            self._emit_reliable_step(
                "before_handler", record.request_id
            )
        try:
            assert handler is not None and normalized is not None
            if store is not None:
                return self._run_persistent_invocation(
                    record, handler, normalized, store
                )
            return self._run_owned(record, handler, normalized, None)
        except BaseException:
            if (
                record is not None
                and not record.worker_started
                and record.worker_exited is not None
            ):
                record.worker_exited.set()
            raise
        finally:
            if cancel_token is not None and callback is not None:
                cancel_token.remove_callback(callback)

    def query_receipt(
        self,
        request_id: str,
        tool_id: str,
        authorization: Authorization,
    ) -> ReceiptQuery:
        safe_request_id = request_id if _valid_request_id(request_id) else None
        safe_tool_id = tool_id if _valid_id(tool_id) else None
        if safe_request_id is None or safe_tool_id is None:
            return ReceiptQuery(
                safe_request_id,
                safe_tool_id,
                "invalid_request",
                "invalid",
                "INVALID_REQUEST",
                _TOOL_CODES["INVALID_REQUEST"][1],
                False,
            )
        if not isinstance(authorization, Authorization):
            return self._query_denied(safe_request_id, safe_tool_id)

        with self._cond:
            tool = self._tools.get(safe_tool_id)
            if tool is None:
                return ReceiptQuery(
                    safe_request_id,
                    safe_tool_id,
                    "tool_not_found",
                    "not_found",
                    "TOOL_NOT_FOUND",
                    _TOOL_CODES["TOOL_NOT_FOUND"][1],
                    False,
                )
            plugin = self._plugins[tool.plugin_id]
            if plugin.state != PluginState.RUNNING:
                return ReceiptQuery(
                    safe_request_id,
                    safe_tool_id,
                    "tool_unavailable",
                    "unavailable",
                    "TOOL_UNAVAILABLE",
                    _TOOL_CODES["TOOL_UNAVAILABLE"][1],
                    False,
                )
            if not authorization.allows(tool.permissions):
                return self._query_denied(safe_request_id, safe_tool_id)
            domain_code = self._dual_domain_failure(auto_new=False)
            if domain_code is not None:
                return self._query_storage_error(
                    safe_request_id, safe_tool_id, domain_code
                )
            existing_memory = self._requests.get(safe_request_id)
            if (
                existing_memory is not None
                and existing_memory.tool_id == safe_tool_id
                and existing_memory.task_owner_protected
            ):
                return self._query_not_found(
                    safe_request_id, safe_tool_id
                )
            store = self._store
            if store is None:
                existing = existing_memory
                if existing is None:
                    if self._history_store is not None:
                        return self._cold_query_receipt(
                            safe_request_id,
                            safe_tool_id,
                            authorization,
                        )
                    return self._query_not_found(
                        safe_request_id, safe_tool_id
                    )
                if existing.tool_id != safe_tool_id:
                    return self._query_not_found(safe_request_id, safe_tool_id)
                if not existing.finalized or existing.receipt is None:
                    return self._query_unknown(safe_request_id, safe_tool_id)
                receipt = existing.receipt
                if receipt.status == "terminal_summary":
                    outcome_status = TERMINAL_OUTCOME_STATUS.get(receipt.code)
                    if outcome_status is None:
                        return self._query_unknown(
                            safe_request_id, safe_tool_id
                        )
                    return ReceiptQuery(
                        safe_request_id,
                        safe_tool_id,
                        "terminal",
                        outcome_status,
                        receipt.code,
                        receipt.message,
                        False,
                    )
                if receipt.status in ("ok", "failed", "timeout", "cancelled"):
                    return ReceiptQuery(
                        safe_request_id,
                        safe_tool_id,
                        "terminal",
                        receipt.status,
                        receipt.code,
                        _SUMMARY_MESSAGE,
                        False,
                    )
                if receipt.status == "unknown":
                    return ReceiptQuery(
                        safe_request_id,
                        safe_tool_id,
                        "unknown",
                        "unknown",
                        receipt.code,
                        _UNKNOWN_QUERY_MESSAGE,
                        False,
                    )
                if receipt.status == "storage_error":
                    return self._query_storage_error(
                        safe_request_id,
                        safe_tool_id,
                        receipt.code,
                    )
                return self._query_unknown(safe_request_id, safe_tool_id)

        try:
            lookup = store.lookup(safe_request_id, safe_tool_id)
        except StoreError as exc:
            return self._query_storage_error(
                safe_request_id, safe_tool_id, exc.code
            )
        except Exception:
            return self._query_storage_error(safe_request_id, safe_tool_id)

        if lookup.kind == "protected":
            return self._query_not_found(safe_request_id, safe_tool_id)
        if lookup.kind == "legacy":
            return self._query_storage_error(
                safe_request_id, safe_tool_id, "STORE_UNTRUSTED"
            )
        cold_record: ColdHistoryRecord | None = None
        if self._history_store is not None:
            cold_state, cold_value = self._cold_lookup_locked(
                safe_request_id
            )
            if cold_state == "error":
                return self._query_storage_error(
                    safe_request_id,
                    safe_tool_id,
                    self._storage_error_code_from_string(
                        cold_value
                        if isinstance(cold_value, str)
                        else None
                    ),
                )
            if cold_state == "ok" and isinstance(
                cold_value, ColdHistoryRecord
            ):
                cold_record = cold_value
            if cold_record is not None:
                try:
                    host_row = (
                        store._lookup_consistency_for_host(
                            safe_request_id
                        )
                    )
                except StoreError as exc:
                    return self._query_storage_error(
                        safe_request_id,
                        safe_tool_id,
                        exc.code,
                    )
                except Exception:
                    return self._query_storage_error(
                        safe_request_id, safe_tool_id
                    )
                if host_row is not None:
                    if host_row.ownership == "managed":
                        return self._query_not_found(
                            safe_request_id, safe_tool_id
                        )
                    if (
                        host_row.ownership == "legacy"
                        or not cold_record_matches_host_row(
                            cold_record, host_row
                        )
                    ):
                        return self._query_storage_error(
                            safe_request_id,
                            safe_tool_id,
                            "STORE_UNTRUSTED",
                        )
                return self._cold_query_receipt(
                    safe_request_id,
                    safe_tool_id,
                    authorization,
                )
        if lookup.kind == "terminal":
            code = lookup.outcome_code
            status = TERMINAL_OUTCOME_STATUS.get(code) if code else None
            if status is None:
                return self._query_storage_error(
                    safe_request_id, safe_tool_id, "STORE_UNTRUSTED"
                )
            return ReceiptQuery(
                safe_request_id,
                safe_tool_id,
                "terminal",
                status,
                code,
                _SUMMARY_MESSAGE,
                False,
            )
        if lookup.kind == "unknown":
            return self._query_unknown(safe_request_id, safe_tool_id)
        if (
            lookup.kind == "not_found"
            and self._history_store is not None
        ):
            return self._cold_query_receipt(
                safe_request_id,
                safe_tool_id,
                authorization,
            )
        return self._query_not_found(safe_request_id, safe_tool_id)

    def _cold_lookup_locked(
        self, request_id: str
    ) -> tuple[str, ColdHistoryRecord | str | None]:
        store = self._history_store
        if store is None:
            return ("not_found", None)
        domain_code = self._dual_domain_failure(auto_new=False)
        if domain_code is not None:
            return ("error", domain_code)
        try:
            record = store.lookup_record(request_id)
        except StoreError as exc:
            return ("error", exc.code)
        except Exception:
            return ("error", "STORAGE_UNAVAILABLE")
        if record is None:
            return ("not_found", None)
        return ("ok", record)

    @staticmethod
    def _storage_error_code_from_string(code: str | None) -> str:
        if code in (
            "STORAGE_UNAVAILABLE",
            "STORE_UNTRUSTED",
            "STORAGE_CAPACITY",
        ):
            return code
        return "STORAGE_UNAVAILABLE"

    @staticmethod
    def _cold_receipt_for_invoke(
        record: ColdHistoryRecord,
        request_id: str,
        tool_id: str,
    ) -> ToolReceipt:
        return ToolReceipt(
            request_id=request_id,
            tool_id=tool_id,
            status=record.receipt_status,
            code=record.receipt_code,
            message=record.receipt_message,
            result=None,
        )

    def _cold_query_receipt(
        self,
        request_id: str,
        tool_id: str,
        authorization: Authorization,
    ) -> ReceiptQuery:
        state, value = self._cold_lookup_locked(request_id)
        if state == "error":
            return self._query_storage_error(
                request_id,
                tool_id,
                self._storage_error_code_from_string(
                    value if isinstance(value, str) else None
                ),
            )
        if state != "ok" or not isinstance(value, ColdHistoryRecord):
            return self._query_not_found(request_id, tool_id)
        if value.ownership == "managed":
            return self._query_not_found(request_id, tool_id)
        if (
            not isinstance(authorization, Authorization)
            or (
                value.required_permissions is not None
                and not authorization.allows(
                    value.required_permissions
                )
            )
        ):
            return self._query_denied(request_id, tool_id)
        if value.tool_id != tool_id:
            return self._query_not_found(request_id, tool_id)
        if value.receipt_status == "terminal_summary":
            outcome_status = TERMINAL_OUTCOME_STATUS.get(
                value.receipt_code
            )
            if outcome_status is None:
                return self._query_unknown(request_id, tool_id)
            return ReceiptQuery(
                request_id,
                tool_id,
                "terminal",
                outcome_status,
                value.receipt_code,
                value.receipt_message,
                False,
            )
        if value.receipt_status in (
            "ok",
            "failed",
            "timeout",
            "cancelled",
        ):
            return ReceiptQuery(
                request_id,
                tool_id,
                "terminal",
                value.receipt_status,
                value.receipt_code,
                _SUMMARY_MESSAGE,
                False,
            )
        if value.receipt_status == "unknown":
            return ReceiptQuery(
                request_id,
                tool_id,
                "unknown",
                "unknown",
                value.receipt_code,
                _UNKNOWN_QUERY_MESSAGE,
                False,
            )
        if value.receipt_status == "storage_error":
            return self._query_storage_error(
                request_id, tool_id, value.receipt_code
            )
        return self._query_unknown(request_id, tool_id)

    def _run_persistent_invocation(
        self,
        record: _RequestRecord,
        handler: ToolHandler,
        arguments: dict[str, Any],
        store: SqliteStore,
    ) -> ToolReceipt:
        assert record.store_fingerprint is not None
        if getattr(record, "reliable_claim_token", None) is not None:
            self._emit_reliable_step(
                "after_cold_claim_before_sqlite_claim",
                record.request_id,
            )

        def _domain_claimed() -> bool:
            return bool(
                record.reliable_claim_token is not None
                or record.expected_host_domain is not None
                or record.expected_history_domain is not None
            )

        domain_code = self._dual_domain_failure(auto_new=False)
        if domain_code is not None:
            receipt = _tool_receipt(
                record.request_id,
                record.tool_id,
                "OUTCOME_UNKNOWN"
                if _domain_claimed()
                else domain_code,
            )
            with self._cond:
                self._finish_placeholder_locked(record, receipt)
            return receipt
        try:
            claim_kwargs: dict[str, Any] = {
                "ownership": (
                    "managed"
                    if record.task_owner_protected
                    else "unmanaged"
                )
            }
            if record.expected_host_domain is not None:
                claim_kwargs["expected_domain"] = (
                    record.expected_host_domain
                )
            claim = store.claim(
                record.request_id,
                record.tool_id,
                record.store_fingerprint,
                **claim_kwargs,
            )
        except StoreError as exc:
            post_code = self._dual_domain_failure(auto_new=False)
            receipt = _tool_receipt(
                record.request_id,
                record.tool_id,
                "OUTCOME_UNKNOWN"
                if post_code is not None and _domain_claimed()
                else self._storage_error_code(exc),
            )
            with self._cond:
                self._finish_placeholder_locked(record, receipt)
            return receipt
        except Exception:
            post_code = self._dual_domain_failure(auto_new=False)
            receipt = _tool_receipt(
                record.request_id,
                record.tool_id,
                "OUTCOME_UNKNOWN"
                if post_code is not None and _domain_claimed()
                else "STORAGE_UNAVAILABLE",
            )
            with self._cond:
                self._finish_placeholder_locked(record, receipt)
            return receipt

        if claim.kind == "claimed":
            if getattr(record, "reliable_claim_token", None) is not None:
                self._emit_reliable_step(
                    "before_handler", record.request_id
                )
            # Revalidate after the before_handler observation hook and before
            # any handler side effect can run.
            domain_code = self._dual_domain_failure(auto_new=False)
            if domain_code is not None:
                receipt = _tool_receipt(
                    record.request_id,
                    record.tool_id,
                    "OUTCOME_UNKNOWN"
                    if _domain_claimed()
                    else domain_code,
                )
                with self._cond:
                    if not record.finalized:
                        self._finish_locked(record, receipt)
                    if (
                        not record.worker_started
                        and record.worker_exited is not None
                    ):
                        record.worker_exited.set()
                return receipt
            try:
                if (
                    record.execution_guard is not None
                    and not _guard_allows(record.execution_guard)
                ):
                    if record.worker_exited is not None:
                        record.worker_exited.set()
                    return self._complete_owned(
                        record,
                        _tool_receipt(
                            record.request_id,
                            record.tool_id,
                            "CANCELLED",
                        ),
                        store,
                    )
                return self._run_owned(record, handler, arguments, store)
            except Exception:
                receipt = _tool_receipt(
                    record.request_id, record.tool_id, "OUTCOME_UNKNOWN"
                )
                with self._cond:
                    if not record.finalized:
                        self._finish_locked(record, receipt)
                    if (
                        not record.worker_started
                        and record.worker_exited is not None
                    ):
                        record.worker_exited.set()
                return receipt

        if claim.kind == "protected":
            receipt = _tool_receipt(
                record.request_id, record.tool_id, "REQUEST_CONFLICT"
            )
        elif claim.kind == "legacy":
            receipt = _tool_receipt(
                record.request_id, record.tool_id, "STORE_UNTRUSTED"
            )
        elif record.task_owner_protected:
            receipt = _tool_receipt(
                record.request_id, record.tool_id, "REQUEST_CONFLICT"
            )
        elif (
            claim.kind == "terminal"
            and claim.outcome_code in TERMINAL_OUTCOME_STATUS
        ):
            receipt = _summary_receipt(
                record.request_id, record.tool_id, claim.outcome_code
            )
            if getattr(
                record, "reliable_claim_token", None
            ) is not None:
                if self._finish_reliable_claim(
                    record,
                    str(claim.outcome_code),
                    False,
                ):
                    record.reliable_claim_token = None
                else:
                    receipt = _tool_receipt(
                        record.request_id,
                        record.tool_id,
                        "TERMINAL_WRITE_FAILED",
                    )
        elif claim.kind == "conflict":
            receipt = _tool_receipt(
                record.request_id, record.tool_id, "REQUEST_CONFLICT"
            )
        elif claim.kind == "unknown":
            receipt = _tool_receipt(
                record.request_id, record.tool_id, "OUTCOME_UNKNOWN"
            )
        elif claim.kind == "terminal":
            receipt = _tool_receipt(
                record.request_id, record.tool_id, "STORE_UNTRUSTED"
            )
        else:
            receipt = _tool_receipt(
                record.request_id, record.tool_id, "STORAGE_UNAVAILABLE"
            )
        with self._cond:
            self._finish_placeholder_locked(record, receipt)
        return self._clone_receipt(receipt)

    def _run_owned(
        self,
        record: _RequestRecord,
        handler: ToolHandler,
        arguments: dict[str, Any],
        persist_store: SqliteStore | None,
    ) -> ToolReceipt:
        pre_abort_reason: str | None = None
        with self._cond:
            if record.abort_reason is not None:
                pre_abort_reason = record.abort_reason
                if record.worker_exited is not None:
                    record.worker_exited.set()
            else:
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
                record.worker_started = True
                try:
                    worker.start()
                except BaseException:
                    record.worker_done = True
                    record.handler_failed = True
                    if record.worker_exited is not None:
                        record.worker_exited.set()
                    self._cond.notify_all()
        if pre_abort_reason is not None:
            return self._complete_owned(
                record,
                self._abort_receipt(record, pre_abort_reason),
                persist_store,
            )

        outcome_receipt: ToolReceipt | None = None
        abort_reason: str | None = None
        with self._cond:
            while True:
                if record.worker_done:
                    if record.abort_reason is None:
                        outcome_receipt = self._result_receipt_locked(record)
                        break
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

        if outcome_receipt is not None:
            return self._complete_owned(record, outcome_receipt, persist_store)
        assert abort_reason is not None
        record.token.cancel(abort_reason)
        with self._cond:
            if not record.worker_done:
                self._wait_for_locked(
                    lambda: record.worker_done, self._cleanup_grace_s
                )
        return self._complete_owned(
            record,
            self._abort_receipt(record, abort_reason),
            persist_store,
        )

    def _complete_owned(
        self,
        record: _RequestRecord,
        receipt: ToolReceipt,
        persist_store: SqliteStore | None,
    ) -> ToolReceipt:
        final_receipt = receipt
        reliable_token = getattr(
            record, "reliable_claim_token", None
        )
        if reliable_token is not None and not self._reliable_history_enabled():
            reliable_token = None
        if reliable_token is not None:
            if receipt.code == "OUTCOME_UNKNOWN":
                final_receipt = receipt
                self._emit_reliable_step(
                    "left_unknown", record.request_id
                )
            elif receipt.code in TERMINAL_OUTCOME_STATUS:
                cancel_flag = self._reliable_cancel_requested(
                    record, receipt
                )
                self._emit_reliable_step(
                    "before_terminal_write", record.request_id
                )
                sqlite_ok = (
                    self._dual_domain_failure(auto_new=False) is None
                )
                if sqlite_ok and persist_store is not None:
                    assert record.store_fingerprint is not None
                    try:
                        finish_kwargs: dict[str, Any] = {
                            "ownership": (
                                "managed"
                                if record.task_owner_protected
                                else "unmanaged"
                            )
                        }
                        if record.expected_host_domain is not None:
                            finish_kwargs["expected_domain"] = (
                                record.expected_host_domain
                            )
                        persist_store.finish_terminal(
                            record.request_id,
                            record.tool_id,
                            record.store_fingerprint,
                            receipt.code,
                            **finish_kwargs,
                        )
                    except StoreError:
                        sqlite_ok = False
                    except Exception:
                        sqlite_ok = False
                if not sqlite_ok:
                    final_receipt = _tool_receipt(
                        record.request_id,
                        record.tool_id,
                        "TERMINAL_WRITE_FAILED",
                    )
                    self._emit_reliable_step(
                        "terminal_write_failed",
                        record.request_id,
                    )
                else:
                    if persist_store is not None:
                        self._emit_reliable_step(
                            "after_sqlite_terminal_before_cold_finish",
                            record.request_id,
                        )
                    cold_ok = (
                        self._dual_domain_failure(auto_new=False)
                        is None
                    )
                    if cold_ok and self._finish_reliable_claim(
                        record, receipt.code, cancel_flag
                    ):
                        final_receipt = receipt
                        self._emit_reliable_step(
                            "after_terminal_write",
                            record.request_id,
                        )
                    else:
                        final_receipt = _tool_receipt(
                            record.request_id,
                            record.tool_id,
                            "TERMINAL_WRITE_FAILED",
                        )
                        self._emit_reliable_step(
                            "terminal_write_failed",
                            record.request_id,
                        )
            else:
                final_receipt = _tool_receipt(
                    record.request_id,
                    record.tool_id,
                    "TERMINAL_WRITE_FAILED",
                )
                self._emit_reliable_step(
                    "left_unknown", record.request_id
                )
        elif persist_store is not None:
            if receipt.code == "OUTCOME_UNKNOWN":
                # Preserve uncertainty: leave the claimed row unknown rather
                # than persisting a terminal outcome or replaying the handler.
                final_receipt = receipt
            else:
                assert record.store_fingerprint is not None
                try:
                    finish_kwargs = {
                        "ownership": (
                            "managed"
                            if record.task_owner_protected
                            else "unmanaged"
                        )
                    }
                    if record.expected_host_domain is not None:
                        finish_kwargs["expected_domain"] = (
                            record.expected_host_domain
                        )
                    persist_store.finish_terminal(
                        record.request_id,
                        record.tool_id,
                        record.store_fingerprint,
                        receipt.code,
                        **finish_kwargs,
                    )
                except StoreError:
                    final_receipt = _tool_receipt(
                        record.request_id, record.tool_id, "TERMINAL_WRITE_FAILED"
                    )
                except Exception:
                    final_receipt = _tool_receipt(
                        record.request_id, record.tool_id, "TERMINAL_WRITE_FAILED"
                    )
        with self._cond:
            self._finish_locked(record, final_receipt)
        return self._clone_receipt(final_receipt)

    @staticmethod
    def _storage_error_code(error: StoreError) -> str:
        return (
            error.code
            if error.code
            in (
                "STORAGE_UNAVAILABLE",
                "STORE_UNTRUSTED",
                "STORAGE_CAPACITY",
            )
            else "STORAGE_UNAVAILABLE"
        )

    def _worker_main(
        self,
        record: _RequestRecord,
        handler: ToolHandler,
        arguments: dict[str, Any],
        context: ToolContext,
    ) -> None:
        failed = False
        failure_code: str | None = None
        result: Any = None
        skip = False
        try:
            guard_blocked = (
                record.execution_guard is not None
                and not _guard_allows(record.execution_guard)
            )
            with self._cond:
                if guard_blocked:
                    if record.abort_reason is None:
                        record.abort_reason = "cancelled"
                    self._cond.notify_all()
                    skip = True
                elif record.abort_reason is not None or record.finalized:
                    skip = True
                elif _monotonic() >= record.deadline:
                    record.abort_reason = "timeout"
                    self._cond.notify_all()
                    skip = True
            if not skip:
                try:
                    raw_result = handler(arguments, context)
                    result = snapshot_json_result(raw_result)
                except ToolExecutionError as exc:
                    failed = True
                    failure_code = _safe_handler_failure_code(exc)
                    result = None
                except BaseException:
                    failed = True
                    result = None
        finally:
            with self._cond:
                if record.abort_reason is None and _monotonic() >= record.deadline:
                    record.abort_reason = "timeout"
                record.worker_done = True
                record.handler_failed = failed
                record.handler_failure_code = failure_code
                record.handler_result = (
                    None if record.finalized else result
                )
                record.execution_guard = None
                if record.worker_exited is not None:
                    record.worker_exited.set()
                self._cond.notify_all()
                if (
                    record.finalized
                    and self._max_full_receipts is not None
                ):
                    self._enforce_full_receipt_limit_locked()
                if (
                    record.finalized
                    and self._history_store is not None
                    and self._history_keep_terminal is not None
                ):
                    self._spill_direct_locked(
                        self._history_keep_terminal
                    )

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
            code = record.handler_failure_code
            if type(code) is not str or code not in _HANDLER_FAILURE_CODES:
                code = "TOOL_FAILED"
            return _tool_receipt(record.request_id, record.tool_id, code)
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

    @staticmethod
    def _query_denied(request_id: str, tool_id: str) -> ReceiptQuery:
        return ReceiptQuery(
            request_id,
            tool_id,
            "denied",
            "denied",
            "PERMISSION_DENIED",
            _TOOL_CODES["PERMISSION_DENIED"][1],
            False,
        )

    @staticmethod
    def _query_not_found(request_id: str, tool_id: str) -> ReceiptQuery:
        return ReceiptQuery(
            request_id,
            tool_id,
            "not_found",
            "not_found",
            "REQUEST_NOT_FOUND",
            _NOT_FOUND_QUERY_MESSAGE,
            False,
        )

    @staticmethod
    def _query_unknown(request_id: str, tool_id: str) -> ReceiptQuery:
        return ReceiptQuery(
            request_id,
            tool_id,
            "unknown",
            "unknown",
            "OUTCOME_UNKNOWN",
            _UNKNOWN_QUERY_MESSAGE,
            False,
        )

    @staticmethod
    def _query_storage_error(
        request_id: str, tool_id: str, code: str | None = None
    ) -> ReceiptQuery:
        if code == "STORE_UNTRUSTED":
            return ReceiptQuery(
                request_id,
                tool_id,
                "storage_error",
                "storage_error",
                "STORE_UNTRUSTED",
                _STORE_UNTRUSTED_QUERY_MESSAGE,
                False,
            )
        if code == "STORAGE_CAPACITY":
            return ReceiptQuery(
                request_id,
                tool_id,
                "storage_error",
                "storage_error",
                "STORAGE_CAPACITY",
                _STORAGE_CAPACITY_QUERY_MESSAGE,
                False,
            )
        return ReceiptQuery(
            request_id,
            tool_id,
            "storage_error",
            "storage_error",
            "STORAGE_UNAVAILABLE",
            _STORAGE_UNAVAILABLE_QUERY_MESSAGE,
            False,
        )

    def _finish_locked(self, record: _RequestRecord, receipt: ToolReceipt) -> None:
        record.receipt = receipt
        record.finalized = True
        self._completion_seq += 1
        record.completion_seq = self._completion_seq
        record.handler_result = None
        record.handler_failure_code = None
        record.execution_guard = None
        self._release_record_claim_guard_locked(record)
        record.token._clear_callbacks()
        plugin = self._plugins.get(record.plugin_id)
        if plugin is not None:
            plugin.active.discard(record)
        self._cond.notify_all()
        if (
            receipt.status
            in ("ok", "failed", "timeout", "cancelled")
            and not record.compacted
        ):
            self._full_receipt_requests += 1
            if self._max_full_receipts is not None:
                self._remember_retention_candidate_locked(record)
        if self._max_full_receipts is not None:
            self._enforce_full_receipt_limit_locked()
        if (
            self._history_store is not None
            and self._history_keep_terminal is not None
        ):
            self._spill_direct_locked(self._history_keep_terminal)

    def _finish_placeholder_locked(
        self, record: _RequestRecord, receipt: ToolReceipt
    ) -> None:
        record.receipt = receipt
        record.finalized = True
        record.handler_result = None
        record.handler_failure_code = None
        record.execution_guard = None
        self._release_record_claim_guard_locked(record)
        record.token._clear_callbacks()
        if record.worker_exited is not None:
            record.worker_exited.set()
        self._forget_retention_candidate_locked(record)
        if self._requests.get(record.request_id) is record:
            del self._requests[record.request_id]
        plugin = self._plugins.get(record.plugin_id)
        if plugin is not None:
            plugin.active.discard(record)
        self._cond.notify_all()

    def _cached_request_count(self) -> int:
        with self._cond:
            return len(self._requests)

    def _pending_compaction_count(self) -> int:
        with self._cond:
            return sum(
                1
                for record in self._requests.values()
                if record.compaction_pending
            )

    def _retained_fingerprint_bytes(
        self, request_id: str, tool_id: str
    ) -> bytes | None:
        with self._cond:
            record = self._requests.get(request_id)
            if (
                isinstance(record, _SealedRequest)
                and record.tool_id == tool_id
            ):
                return record._fingerprint
        return None

    def _remember_retention_candidate_locked(
        self, record: _RequestRecord
    ) -> None:
        request_id = record.request_id
        existing = self._retention_candidates.get(request_id)
        if existing is not None and existing is not record:
            self._retention_candidates_pruned += 1
        self._retention_candidates[request_id] = record
        if (
            len(self._retention_candidates)
            > self._retention_candidates_peak
        ):
            self._retention_candidates_peak = len(
                self._retention_candidates
            )

    def _forget_retention_candidate_locked(
        self, record: _RequestRecord | _SealedRequest
    ) -> None:
        request_id = record.request_id
        existing = self._retention_candidates.get(request_id)
        if existing is record:
            del self._retention_candidates[request_id]
        elif existing is not None:
            self._retention_candidates_pruned += 1

    def _release_waiter_locked(
        self, record: _RequestRecord | _SealedRequest
    ) -> None:
        record.waiters -= 1
        if (
            record.waiters == 0
            and record.compaction_pending
            and not record.compacted
        ):
            self._compact_record_locked(record)
        self._cond.notify_all()
        if (
            record.waiters == 0
            and not record.compacted
            and self._max_full_receipts is not None
        ):
            self._enforce_full_receipt_limit_locked()
        if (
            record.waiters == 0
            and self._history_store is not None
            and self._history_keep_terminal is not None
        ):
            self._spill_direct_locked(self._history_keep_terminal)

    def _compact_record_locked(
        self, record: _RequestRecord | _SealedRequest
    ) -> bool:
        if (
            record.compacted
            or not record.finalized
            or record.receipt is None
            or record.waiters > 0
            or (record.worker_started and not record.worker_done)
            or (
                record.worker_exited is not None
                and not record.worker_exited.is_set()
            )
        ):
            return False
        record.compacted = True
        record.compaction_pending = False
        record.handler_result = None
        record.handler_failure_code = None
        receipt = record.receipt
        was_full = receipt.status in (
            "ok",
            "failed",
            "timeout",
            "cancelled",
        )
        if receipt.status in ("ok", "failed", "timeout", "cancelled"):
            record.receipt = ToolReceipt(
                request_id=receipt.request_id,
                tool_id=receipt.tool_id,
                status="terminal_summary",
                code=receipt.code,
                message=_RECLAIMED_SUMMARY_MESSAGE,
                result=None,
            )
        elif receipt.result is not None:
            record.receipt = ToolReceipt(
                request_id=receipt.request_id,
                tool_id=receipt.tool_id,
                status=receipt.status,
                code=receipt.code,
                message=receipt.message,
                result=None,
            )
        if was_full and self._full_receipt_requests > 0:
            self._full_receipt_requests -= 1
        self._forget_retention_candidate_locked(record)
        self._compacted_requests_total += 1
        self._seal_or_evict_locked(record)
        return True

    @staticmethod
    def _durable_terminal_projection(
        record: _RequestRecord,
    ) -> tuple[str, str, str, str] | None:
        if (
            record.task_owner_protected
            or record.store_fingerprint is None
            or record.receipt is None
        ):
            return None
        receipt = record.receipt
        outcome_status = TERMINAL_OUTCOME_STATUS.get(receipt.code)
        if outcome_status is None:
            return None
        if receipt.status == "terminal_summary":
            pass
        elif receipt.status != outcome_status:
            return None
        return (
            record.tool_id,
            record.store_fingerprint,
            "terminal",
            receipt.code,
        )

    def _seal_or_evict_locked(self, record: _RequestRecord) -> None:
        request_id = record.request_id
        if self._requests.get(request_id) is not record:
            return
        if self._evict_durable_requests and self._store is not None:
            projection = self._durable_terminal_projection(record)
            durable_ok = False
            if projection is not None:
                (
                    expected_tool_id,
                    expected_fingerprint,
                    expected_phase,
                    expected_outcome,
                ) = projection
                try:
                    stored = self._store.lookup_invocation(
                        request_id
                    )
                except Exception:
                    stored = None
                if stored is not None:
                    durable_ok = (
                        stored.ownership == "unmanaged"
                        and stored.tool_id == expected_tool_id
                        and stored.fingerprint
                        == expected_fingerprint
                        and stored.phase == expected_phase
                        and stored.outcome_code == expected_outcome
                    )
            if durable_ok:
                del self._requests[request_id]
                self._evicted_requests_total += 1
                self._cond.notify_all()
                return
        if (
            self._seal_compacted_requests
            or self._evict_durable_requests
        ):
            self._requests[request_id] = _SealedRequest(record)
            self._sealed_requests_total += 1
            self._cond.notify_all()

    def _enforce_full_receipt_limit_locked(self) -> None:
        limit = self._max_full_receipts
        if limit is None:
            return
        full_statuses = ("ok", "failed", "timeout", "cancelled")

        def is_stale(record: _RequestRecord) -> bool:
            current = self._requests.get(record.request_id)
            return (
                current is not record
                or record.compacted
                or not record.finalized
                or record.receipt is None
                or record.receipt.status not in full_statuses
            )

        attempts = 0
        max_attempts = len(self._retention_candidates)
        while (
            self._full_receipt_requests > limit
            and self._retention_candidates
            and attempts < max_attempts
        ):
            request_id, record = (
                self._retention_candidates.popitem(last=False)
            )
            attempts += 1
            if is_stale(record):
                self._retention_candidates_pruned += 1
                continue
            if (
                record.waiters > 0
                or record.compaction_pending
                or (record.worker_started and not record.worker_done)
                or (
                    record.worker_exited is not None
                    and not record.worker_exited.is_set()
                )
            ):
                self._retention_candidates[request_id] = record
                continue
            if not self._compact_record_locked(record):
                self._retention_candidates[request_id] = record
        while (
            self._full_receipt_requests <= limit
            and self._retention_candidates
        ):
            request_id, record = next(
                iter(self._retention_candidates.items())
            )
            if is_stale(record):
                del self._retention_candidates[request_id]
                self._retention_candidates_pruned += 1
                continue
            break

    @property
    def history_store(self) -> SqliteHistoryStore | None:
        return self._history_store

    def _bind_history_store(
        self, store: SqliteHistoryStore
    ) -> SqliteHistoryStore:
        if not isinstance(store, SqliteHistoryStore):
            raise TypeError(
                "history_store must be a SqliteHistoryStore"
            )
        with self._cond:
            if self._history_store is None:
                self._history_store = store
                self._domain_expected_pair = None
            elif self._history_store is not store:
                raise ValueError(
                    "runtime is already bound to a different history store"
                )
            return self._history_store

    def _reliable_history_enabled(self) -> bool:
        store = self._history_store
        if store is None:
            return False
        try:
            return bool(store.reliable_history)
        except Exception:
            try:
                return int(store.schema_version) >= 2
            except Exception:
                return False

    def _dual_domain_failure(self, *, auto_new: bool) -> str | None:
        """Return a storage error code when the dual-store domain is invalid."""

        store = self._store
        history = self._history_store
        if store is None or history is None:
            return None
        expected = self._domain_expected_pair
        diagnostic: dict[str, Any] = {}
        try:
            code, pair = validate_runtime_domain(
                store,
                history,
                expected_host=(
                    expected[0] if expected is not None else None
                ),
                expected_history=(
                    expected[1] if expected is not None else None
                ),
                auto_new=(
                    auto_new and expected is None
                ),
                diagnostic=diagnostic,
            )
        except Exception as exc:
            from .domain_binding import _domain_exception_diagnostic

            diagnostic = {
                "auto_new": bool(auto_new and expected is None),
                "expected_pinned": expected is not None,
                "validation_source": "runtime_dual_domain_exception",
                "validation_outcome": "failed",
                "code": "STORAGE_UNAVAILABLE",
                **_domain_exception_diagnostic(exc),
            }
            code = "STORAGE_UNAVAILABLE"
        if code is None:
            if pair is not None:
                self._domain_expected_pair = pair
        else:
            diagnostic["code"] = code
            self._last_domain_failure_diagnostic = dict(diagnostic)
        return code

    def domain_failure_diagnostic(self) -> dict[str, Any] | None:
        """Return the latest sanitized domain validation failure diagnostic."""
        diagnostic = self._last_domain_failure_diagnostic
        if not isinstance(diagnostic, dict):
            return None
        snapshot: dict[str, Any] = {}
        for key, value in diagnostic.items():
            if isinstance(value, (int, bool, str)) or value is None:
                snapshot[key] = value
        return snapshot

    def domain_binding_status(self) -> dict[str, Any] | None:
        """Read-only sanitized dual-domain binding status for observers."""

        store = self._store
        history = self._history_store
        if store is None or history is None:
            return None
        try:
            return inspect_runtime_domain(store, history)
        except Exception:
            return None

    def _emit_reliable_step(
        self, step: str, request_id: str
    ) -> None:
        hook = self._reliable_step_hook
        if hook is not None:
            try:
                hook(step, request_id)
            except Exception:
                # Observability must never corrupt request cleanup, waiters,
                # claim guards or durable state.  Hard process exit in a hook
                # (os._exit/SIGKILL) is intentionally different and still
                # simulates a real crash.
                self._reliable_hook_errors_total += 1

    def _reliable_receipt_from_claim(
        self,
        request_id: str,
        tool_id: str | None,
        result: ReliableClaimResult,
    ) -> ToolReceipt:
        if result.kind == "terminal":
            code = result.receipt_code or ""
            if code in TERMINAL_OUTCOME_STATUS:
                return _summary_receipt(
                    request_id, tool_id, code
                )
            return _tool_receipt(
                request_id, tool_id, "STORE_UNTRUSTED"
            )
        if result.kind == "unknown":
            code = result.receipt_code
            if code not in (
                "OUTCOME_UNKNOWN",
                "TERMINAL_WRITE_FAILED",
            ):
                code = "OUTCOME_UNKNOWN"
            return _tool_receipt(
                request_id, tool_id, code
            )
        if result.kind == "conflict":
            return _tool_receipt(
                request_id, tool_id, "REQUEST_CONFLICT"
            )
        if result.kind == "storage_error":
            code = result.receipt_code
            if code not in (
                "STORAGE_UNAVAILABLE",
                "STORE_UNTRUSTED",
                "STORAGE_CAPACITY",
            ):
                code = "STORAGE_UNAVAILABLE"
            return _tool_receipt(
                request_id, tool_id, code
            )
        return _tool_receipt(
            request_id, tool_id, "STORAGE_UNAVAILABLE"
        )

    @staticmethod
    def _reliable_cancel_requested(
        record: _RequestRecord, receipt: ToolReceipt
    ) -> bool:
        return bool(
            receipt.code in ("CANCELLED", "PLUGIN_STOPPED")
            or getattr(record, "abort_reason", None)
            in ("cancelled", "plugin_stopped")
        )

    def _finish_reliable_claim(
        self,
        record: _RequestRecord,
        outcome_code: str,
        cancel_requested: bool,
    ) -> bool:
        store = self._history_store
        token = getattr(record, "reliable_claim_token", None)
        if store is None or token is None:
            return False
        try:
            finish_claim_kwargs: dict[str, Any] = {
                "outcome_code": outcome_code,
                "cancel_requested": cancel_requested,
                "completed_seq": None,
                "receipt_message": _RECLAIMED_SUMMARY_MESSAGE,
            }
            if record.expected_history_domain is not None:
                finish_claim_kwargs["expected_domain"] = (
                    record.expected_history_domain
                )
            result = store.finish_claim(
                record.request_id,
                token,
                **finish_claim_kwargs,
            )
        except StoreError:
            self._reliable_finish_failures_total += 1
            return False
        except Exception:
            self._reliable_finish_failures_total += 1
            return False
        if result != "updated":
            self._reliable_finish_failures_total += 1
            return False
        self._reliable_finishes_total += 1
        record.reliable_terminal_written = True
        return True

    def _release_record_claim_guard_locked(
        self, record: _RequestRecord | _SealedRequest
    ) -> None:
        token = getattr(record, "reliable_claim_token", None)
        if token is not None:
            store = self._history_store
            if store is not None:
                try:
                    store.release_claim_guard(
                        record.request_id, token
                    )
                except Exception:
                    pass
        if hasattr(record, "reliable_claim_token"):
            record.reliable_claim_token = None

    @staticmethod
    def _request_cold_safe(record: Any) -> bool:
        return bool(
            record.finalized
            and record.receipt is not None
            and record.waiters == 0
            and (not record.worker_started or record.worker_done)
            and (
                record.worker_exited is None
                or record.worker_exited.is_set()
            )
            and not record.compaction_pending
        )

    @staticmethod
    def _runtime_record_matches_host_row(
        record: Any, host: Any
    ) -> bool:
        expected_ownership = (
            "managed"
            if getattr(record, "task_owner_protected", False)
            else "unmanaged"
        )
        if (
            host is None
            or getattr(host, "ownership", None)
            != expected_ownership
        ):
            return False
        if getattr(host, "tool_id", None) != record.tool_id:
            return False
        if getattr(host, "fingerprint", None) != record.fingerprint:
            return False
        receipt = record.receipt
        if receipt is None:
            return False
        phase = getattr(host, "phase", None)
        outcome = getattr(host, "outcome_code", None)
        if phase == "terminal":
            if outcome not in TERMINAL_OUTCOME_STATUS:
                return False
            if receipt.code != outcome:
                return False
            return receipt.status in (
                TERMINAL_OUTCOME_STATUS[outcome],
                "terminal_summary",
            )
        if phase == "claimed":
            return (
                outcome is None
                and receipt.status == "unknown"
                and receipt.code
                in ("OUTCOME_UNKNOWN", "TERMINAL_WRITE_FAILED")
            )
        return False

    def _cold_direct_record_locked(
        self, record: _RequestRecord | _SealedRequest
    ) -> ColdHistoryRecord | None:
        receipt = record.receipt
        if receipt is None or receipt.result is not None:
            return None
        if receipt.status in (
            "ok",
            "failed",
            "timeout",
            "cancelled",
        ):
            status = "terminal_summary"
            message = _RECLAIMED_SUMMARY_MESSAGE
        elif receipt.status in (
            "terminal_summary",
            "unknown",
            "conflict",
            "storage_error",
        ):
            status = receipt.status
            message = receipt.message
        else:
            return None
        cancel_requested = (
            receipt.code in ("CANCELLED", "PLUGIN_STOPPED")
            or getattr(record, "abort_reason", None)
            in ("cancelled", "plugin_stopped")
        )
        try:
            return ColdHistoryRecord(
                request_id=record.request_id,
                tool_id=record.tool_id,
                fingerprint=record.fingerprint,
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                receipt_status=status,
                receipt_code=receipt.code,
                receipt_message=message,
                reclaimed=True,
                cancel_requested=bool(cancel_requested),
                completed_seq=record.completion_seq or None,
                source="runtime",
            )
        except (TypeError, ValueError):
            return None

    def _archive_reliable_direct_locked(
        self, keep_terminal: int
    ) -> dict[str, int]:
        store = self._history_store
        assert store is not None
        result = {
            "spilled": 0,
            "failed": 0,
            "skipped": 0,
            "kept": 0,
        }
        direct = [
            record
            for record in self._requests.values()
            if record.task_owner is None
            and not record.task_owner_protected
            and record.finalized
            and record.receipt is not None
        ]
        direct.sort(
            key=lambda record: (
                int(getattr(record, "completion_seq", 0)),
                record.request_id,
            ),
            reverse=True,
        )
        keep_count = min(max(0, int(keep_terminal)), len(direct))
        result["kept"] = keep_count
        for record in direct[keep_count:]:
            if not self._request_cold_safe(record):
                self._cold_spill_skipped_total += 1
                result["skipped"] += 1
                continue
            request_id = record.request_id
            tool_id = record.tool_id
            receipt = record.receipt
            if receipt is None:
                self._cold_spill_skipped_total += 1
                result["skipped"] += 1
                continue
            try:
                durable = store.lookup_record(request_id)
            except StoreError:
                self._cold_spill_failures_total += 1
                result["failed"] += 1
                continue
            except Exception:
                self._cold_spill_failures_total += 1
                result["failed"] += 1
                continue
            if (
                durable is None
                or durable.ownership != "unmanaged"
                or durable.source != "runtime"
                or durable.required_permissions is not None
                or durable.tool_id != tool_id
                or durable.fingerprint != record.fingerprint
            ):
                self._cold_spill_failures_total += 1
                result["failed"] += 1
                continue
            if (
                receipt.code in TERMINAL_OUTCOME_STATUS
                and receipt.status
                in (
                    TERMINAL_OUTCOME_STATUS[receipt.code],
                    "terminal_summary",
                )
            ):
                if not (
                    durable.receipt_status == "terminal_summary"
                    and durable.receipt_code == receipt.code
                ):
                    self._cold_spill_failures_total += 1
                    result["failed"] += 1
                    continue
            elif (
                receipt.status == "unknown"
                and receipt.code
                in ("OUTCOME_UNKNOWN", "TERMINAL_WRITE_FAILED")
            ):
                if not (
                    durable.receipt_status == "unknown"
                    and durable.receipt_code == receipt.code
                ):
                    self._cold_spill_failures_total += 1
                    result["failed"] += 1
                    continue
            else:
                self._cold_spill_skipped_total += 1
                result["skipped"] += 1
                continue
            if self._store is not None:
                try:
                    host_row = (
                        self._store._lookup_consistency_for_host(
                            request_id
                        )
                    )
                except StoreError:
                    self._cold_spill_failures_total += 1
                    result["failed"] += 1
                    continue
                except Exception:
                    self._cold_spill_failures_total += 1
                    result["failed"] += 1
                    continue
                if not self._runtime_record_matches_host_row(
                    record, host_row
                ):
                    self._cold_spill_failures_total += 1
                    result["failed"] += 1
                    continue
            if not record.compacted:
                if not self._compact_record_locked(record):
                    self._cold_spill_skipped_total += 1
                    result["skipped"] += 1
                    continue
            current = self._requests.get(request_id)
            if current is not None:
                if (
                    getattr(current, "task_owner", None) is not None
                    or current.tool_id != tool_id
                ):
                    self._cold_spill_skipped_total += 1
                    result["skipped"] += 1
                    continue
                del self._requests[request_id]
                self._forget_retention_candidate_locked(current)
            self._cold_spilled_requests_total += 1
            self._reliable_archived_requests_total += 1
            result["spilled"] += 1
            self._cond.notify_all()
        return result

    def _spill_direct_locked(
        self, keep_terminal: int
    ) -> dict[str, Any]:
        store = self._history_store
        result = {
            "spilled": 0,
            "failed": 0,
            "skipped": 0,
            "kept": 0,
        }
        if store is None:
            return result
        domain_code = self._dual_domain_failure(auto_new=False)
        if domain_code is not None:
            result["skipped"] = 1
            result["domain_error"] = domain_code
            return result
        if self._reliable_history_enabled():
            return self._archive_reliable_direct_locked(
                keep_terminal
            )
        direct = [
            record
            for record in self._requests.values()
            if record.task_owner is None
            and not record.task_owner_protected
            and record.finalized
            and record.receipt is not None
        ]
        direct.sort(
            key=lambda record: (
                int(getattr(record, "completion_seq", 0)),
                record.request_id,
            ),
            reverse=True,
        )
        keep_count = min(max(0, int(keep_terminal)), len(direct))
        result["kept"] = keep_count
        for record in direct[keep_count:]:
            if not self._request_cold_safe(record):
                result["skipped"] += 1
                continue
            request_id = record.request_id
            tool_id = record.tool_id
            if self._store is not None:
                try:
                    host_row = (
                        self._store._lookup_consistency_for_host(
                            request_id
                        )
                    )
                except StoreError:
                    self._cold_spill_failures_total += 1
                    result["failed"] += 1
                    continue
                except Exception:
                    self._cold_spill_failures_total += 1
                    result["failed"] += 1
                    continue
                if not self._runtime_record_matches_host_row(
                    record, host_row
                ):
                    self._cold_spill_failures_total += 1
                    result["failed"] += 1
                    continue
            try:
                if not store.can_accept_new():
                    self._cold_spill_failures_total += 1
                    result["failed"] += 1
                    continue
            except StoreError:
                self._cold_spill_failures_total += 1
                result["failed"] += 1
                continue
            except Exception:
                self._cold_spill_failures_total += 1
                result["failed"] += 1
                continue
            if not record.compacted:
                if not self._compact_record_locked(record):
                    self._cold_spill_skipped_total += 1
                    result["skipped"] += 1
                    continue
            cold_record = self._cold_direct_record_locked(record)
            if cold_record is None:
                self._cold_spill_skipped_total += 1
                result["skipped"] += 1
                continue
            try:
                outcome = store.insert(cold_record)
            except StoreError:
                self._cold_spill_failures_total += 1
                result["failed"] += 1
                continue
            except Exception:
                self._cold_spill_failures_total += 1
                result["failed"] += 1
                continue
            if outcome not in ("inserted", "existing"):
                self._cold_spill_failures_total += 1
                result["failed"] += 1
                continue
            current = self._requests.get(request_id)
            if current is not None:
                if (
                    current.task_owner is not None
                    or current.tool_id != tool_id
                ):
                    self._cold_spill_skipped_total += 1
                    result["skipped"] += 1
                    continue
                del self._requests[request_id]
                self._forget_retention_candidate_locked(current)
            self._cold_spilled_requests_total += 1
            result["spilled"] += 1
            self._cond.notify_all()
        return result

    def spill_terminal_history(
        self, keep_terminal: int = 0
    ) -> dict[str, Any]:
        if isinstance(keep_terminal, bool) or not isinstance(
            keep_terminal, int
        ) or keep_terminal < 0:
            raise ValueError(
                "keep_terminal must be a non-negative integer"
            )
        with self._cond:
            if self._history_store is None:
                stats = self._retention_stats_locked()
                stats.update(
                    {
                        "enabled": False,
                        "spilled": 0,
                        "failed": 0,
                        "skipped": 0,
                        "kept": 0,
                    }
                )
                return stats
            domain_code = self._dual_domain_failure(auto_new=False)
            if domain_code is not None:
                stats = self._retention_stats_locked()
                stats.update(
                    {
                        "enabled": True,
                        "spilled": 0,
                        "failed": 0,
                        "skipped": 1,
                        "kept": 0,
                        "domain_error": domain_code,
                    }
                )
                return stats
            outcome = self._spill_direct_locked(keep_terminal)
            stats = self._retention_stats_locked()
            stats.update({"enabled": True, **outcome})
            return stats

    def _archive_task_request_to_cold(
        self,
        request_id: str,
        tool_id: str,
        owner_token: object | None,
        expected_fingerprint: str,
        writer: Callable[[], str],
        *,
        managed: bool = False,
        expected_outcome_code: str | None = None,
    ) -> str:
        if (
            owner_token is None
            or not callable(writer)
            or not _valid_request_id(request_id)
            or not _valid_id(tool_id)
        ):
            return "invalid"
        with self._cond:
            domain_code = self._dual_domain_failure(auto_new=False)
            if domain_code is not None:
                return f"error:{domain_code}"
            record = self._requests.get(request_id)
            if record is not None:
                if (
                    record.tool_id != tool_id
                    or record.task_owner is not owner_token
                ):
                    return "not_owned"
                if record.fingerprint != expected_fingerprint:
                    return "fingerprint_mismatch"
                if not self._request_cold_safe(record):
                    return "not_safe"
                if not record.compacted:
                    if not self._compact_record_locked(record):
                        return "not_safe"
                current = self._requests.get(request_id)
                if current is not None:
                    if (
                        current.tool_id != tool_id
                        or current.task_owner is not owner_token
                        or current.fingerprint
                        != expected_fingerprint
                        or not current.compacted
                        or not self._request_cold_safe(current)
                    ):
                        return "not_safe"
                host_check_record = (
                    current if current is not None else record
                )
                if self._store is not None:
                    try:
                        host_row = (
                            self._store._lookup_consistency_for_host(
                                request_id
                            )
                        )
                    except StoreError as exc:
                        return f"error:{exc.code}"
                    except Exception:
                        return "error:STORAGE_UNAVAILABLE"
                    if not self._runtime_record_matches_host_row(
                        host_check_record, host_row
                    ):
                        return "host_mismatch"
                try:
                    outcome = writer()
                except StoreError as exc:
                    return f"error:{exc.code}"
                except Exception:
                    return "error:STORAGE_UNAVAILABLE"
                if outcome not in ("inserted", "existing"):
                    return str(outcome)
                current = self._requests.get(request_id)
                if current is not None:
                    if (
                        current.tool_id != tool_id
                        or current.task_owner is not owner_token
                    ):
                        return "not_owned"
                    del self._requests[request_id]
                    self._forget_retention_candidate_locked(current)
                    self._cold_spilled_requests_total += 1
                    self._cond.notify_all()
                    return "archived"
                self._cold_spilled_requests_total += 1
                self._cond.notify_all()
                return "archived_evicted"
            created = bool(
                getattr(owner_token, "runtime_record_created", False)
            )
            if created:
                if self._store is None:
                    return "absent_unsafe"
                try:
                    stored = (
                        self._store._lookup_consistency_for_host(
                            request_id
                        )
                    )
                except StoreError as exc:
                    return f"error:{exc.code}"
                except Exception:
                    return "error:STORAGE_UNAVAILABLE"
                if (
                    stored is None
                    or stored.ownership
                    != ("managed" if managed else "unmanaged")
                    or stored.tool_id != tool_id
                    or stored.fingerprint != expected_fingerprint
                ):
                    return "absent_unsafe"
                if expected_outcome_code is not None:
                    if (
                        stored.phase != "terminal"
                        or stored.outcome_code
                        != expected_outcome_code
                    ):
                        return "absent_unsafe"
                elif (
                    stored.phase != "claimed"
                    or stored.outcome_code is not None
                ):
                    return "absent_unsafe"
            try:
                outcome = writer()
            except StoreError as exc:
                return f"error:{exc.code}"
            except Exception:
                return "error:STORAGE_UNAVAILABLE"
            if outcome not in ("inserted", "existing"):
                return str(outcome)
            self._cold_spilled_requests_total += 1
            self._cond.notify_all()
            return "archived_absent"

    def retention_stats(self) -> dict[str, Any]:
        with self._cond:
            return self._retention_stats_locked()

    def _retention_stats_locked(self) -> dict[str, Any]:
        return {
            "cached_requests": len(self._requests),
            "full_receipt_requests": self._full_receipt_requests,
            "sealed_requests": sum(
                1
                for record in self._requests.values()
                if isinstance(record, _SealedRequest)
            ),
            "compacted_requests_total": self._compacted_requests_total,
            "sealed_requests_total": self._sealed_requests_total,
            "evicted_requests_total": self._evicted_requests_total,
            "retention_candidates": len(
                self._retention_candidates
            ),
            "retention_candidates_peak": (
                self._retention_candidates_peak
            ),
            "retention_candidates_pruned": (
                self._retention_candidates_pruned
            ),
            "max_full_receipts": self._max_full_receipts,
            "seal_compacted_requests": self._seal_compacted_requests,
            "evict_durable_requests": self._evict_durable_requests,
            "history_store_enabled": self._history_store is not None,
            "history_keep_terminal": self._history_keep_terminal,
            "cold_spilled_requests_total": (
                self._cold_spilled_requests_total
            ),
            "cold_spill_failures_total": (
                self._cold_spill_failures_total
            ),
            "cold_spill_skipped_total": (
                self._cold_spill_skipped_total
            ),
            "reliable_history_enabled": (
                self._reliable_history_enabled()
            ),
            "reliable_claims_total": (
                self._reliable_claims_total
            ),
            "reliable_claim_existing_total": (
                self._reliable_claim_existing_total
            ),
            "reliable_claim_conflicts_total": (
                self._reliable_claim_conflicts_total
            ),
            "reliable_finishes_total": (
                self._reliable_finishes_total
            ),
            "reliable_finish_failures_total": (
                self._reliable_finish_failures_total
            ),
            "reliable_archived_requests_total": (
                self._reliable_archived_requests_total
            ),
            "reliable_hook_errors_total": (
                self._reliable_hook_errors_total
            ),
        }

    def maintain_retention(self) -> dict[str, Any]:
        with self._cond:
            self._enforce_full_receipt_limit_locked()
            if (
                self._history_store is not None
                and self._history_keep_terminal is not None
            ):
                self._spill_direct_locked(
                    self._history_keep_terminal
                )
            return self._retention_stats_locked()

    def _compact_request(
        self,
        request_id: str,
        tool_id: str,
        *,
        owner_token: object | None,
    ) -> str:
        with self._cond:
            record = self._requests.get(request_id)
            if (
                owner_token is None
                or record is None
                or record.task_owner is not owner_token
                or record.tool_id != tool_id
                or not record.finalized
                or record.receipt is None
                or record.compacted
                or (record.worker_started and not record.worker_done)
                or (
                    record.worker_exited is not None
                    and not record.worker_exited.is_set()
                )
            ):
                return "skipped"
            if record.waiters > 0:
                record.compaction_pending = True
                self._cond.notify_all()
                return "deferred"
            if self._compact_record_locked(record):
                self._cond.notify_all()
                return "compacted"
            return "skipped"
