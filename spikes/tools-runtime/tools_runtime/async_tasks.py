"""Bounded FIFO asynchronous task management layered on ToolRuntime."""

from __future__ import annotations

import hashlib
import secrets
import threading
import time
import weakref
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from .models import (
    Authorization,
    CancellationToken,
    ToolReceipt,
    ToolRequest,
    valid_identifier,
    valid_request_id,
)
from .history_store import (
    ColdHistoryRecord,
    SqliteHistoryStore,
    cold_record_matches_host_row,
)
from .runtime import (
    ToolRuntime,
    _RECLAIMED_SUMMARY_MESSAGE,
    _compact_fingerprint,
    _tool_receipt,
    _valid_timeout,
)
from .store import (
    StoreError,
    StoreUnavailableError,
    StoreUntrustedError,
    _wait_cancellation_scope,
)

_TASK_MESSAGES: dict[str, str] = {
    "QUEUED": "Task is queued.",
    "RUNNING": "Task is running.",
    "QUEUE_FULL": "Task queue is full.",
    "SHUTTING_DOWN": "Task manager is shutting down.",
    "REQUEST_NOT_FOUND": "No task was found for this request and tool.",
    "SHUTDOWN_COMPLETE": "Task manager shut down cleanly.",
    "SHUTDOWN_TIMEOUT": (
        "Task manager shutdown timed out with unfinished work."
    ),
    "CAPACITY_EXCEEDED": "Task capacity limit reached.",
    "RECLAIMED": "Terminal task resources evaluated.",
    "REVOKED": "Task authorization revoked.",
    "ALREADY_REVOKED": "Task authorization was already revoked.",
    "GRANT_NOT_FOUND": "Task authorization was not found.",
    "HISTORY_CAPACITY": "Cold history capacity limit reached.",
    "STORE_CAPACITY": "Receipt storage capacity limit reached.",
}


@dataclass(frozen=True)
class TaskStatus:
    request_id: str | None
    tool_id: str | None
    state: str
    status: str | None
    code: str
    message: str
    accepted: bool = False
    duplicate: bool = False
    cancel_requested: bool = False
    result_available: bool = False
    receipt: ToolReceipt | None = None
    reclaimed: bool = False
    cold_history: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "tool_id": self.tool_id,
            "state": self.state,
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "accepted": self.accepted,
            "duplicate": self.duplicate,
            "cancel_requested": self.cancel_requested,
            "result_available": self.result_available,
            "receipt": (
                self.receipt.to_dict() if self.receipt is not None else None
            ),
            "reclaimed": self.reclaimed,
            "cold_history": self.cold_history,
        }


@dataclass(frozen=True)
class ShutdownReceipt:
    status: str
    code: str
    message: str
    canceled_queued: int
    canceled_running: int
    unfinished_tasks: int
    lingering_workers: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "canceled_queued": self.canceled_queued,
            "canceled_running": self.canceled_running,
            "unfinished_tasks": self.unfinished_tasks,
            "lingering_workers": self.lingering_workers,
        }


@dataclass(frozen=True)
class TaskAuthorization:
    """Host-issued revocable/expiring task authorization capability."""

    grant_id: str
    name: str | None
    authorization: Authorization
    expires_at: float | None
    _manager_token: object = field(repr=False, compare=False)

    @property
    def permissions(self) -> frozenset[str]:
        return self.authorization.permissions


@dataclass(frozen=True)
class GrantRevocationReceipt:
    grant_id: str | None
    status: str
    code: str
    message: str
    revoked: bool = False
    canceled_queued: int = 0
    canceled_running: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "grant_id": self.grant_id,
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "revoked": self.revoked,
            "canceled_queued": self.canceled_queued,
            "canceled_running": self.canceled_running,
        }


@dataclass(frozen=True)
class GovernanceStats:
    tracked_tasks: int
    queued_tasks: int
    running_tasks: int
    cleaning_tasks: int
    terminal_tasks: int
    waiting_tasks: int
    reclaimed_tasks: int
    full_terminal_tasks: int
    active_dispatches: int
    max_concurrency: int
    max_queue_size: int
    max_terminal_history: int | None
    max_tracked_tasks: int | None
    runtime_cached_requests: int
    runtime_pending_compactions: int
    active_grants: int
    revoked_grants: int
    expired_grants: int
    sealed_tasks: int = 0
    sealed_tasks_total: int = 0
    retired_grants: int = 0
    purged_grants: int = 0
    runtime_full_receipts: int = 0
    runtime_sealed_requests: int = 0
    runtime_compacted_requests_total: int = 0
    runtime_sealed_requests_total: int = 0
    runtime_evicted_requests_total: int = 0
    runtime_retention_candidates: int = 0
    runtime_retention_candidates_peak: int = 0
    runtime_retention_candidates_pruned: int = 0
    cold_history_enabled: bool = False
    cold_history_keep_terminal: int = 0
    cold_history_rows: int = 0
    cold_history_error: str | None = None
    cold_spilled_tasks_total: int = 0
    cold_spill_failures_total: int = 0
    cold_spill_skipped_total: int = 0
    cold_spill_blocked_capacity_total: int = 0
    cold_capacity_rejections_total: int = 0
    cold_mismatch_rejections_total: int = 0
    cold_queries_total: int = 0
    cold_denied_total: int = 0
    cold_duplicates_total: int = 0
    cold_conflicts_total: int = 0
    store_capacity_rejections_total: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "tracked_tasks": self.tracked_tasks,
            "queued_tasks": self.queued_tasks,
            "running_tasks": self.running_tasks,
            "cleaning_tasks": self.cleaning_tasks,
            "terminal_tasks": self.terminal_tasks,
            "waiting_tasks": self.waiting_tasks,
            "reclaimed_tasks": self.reclaimed_tasks,
            "full_terminal_tasks": self.full_terminal_tasks,
            "active_dispatches": self.active_dispatches,
            "max_concurrency": self.max_concurrency,
            "max_queue_size": self.max_queue_size,
            "max_terminal_history": self.max_terminal_history,
            "max_tracked_tasks": self.max_tracked_tasks,
            "runtime_cached_requests": self.runtime_cached_requests,
            "runtime_pending_compactions": self.runtime_pending_compactions,
            "active_grants": self.active_grants,
            "revoked_grants": self.revoked_grants,
            "expired_grants": self.expired_grants,
            "sealed_tasks": self.sealed_tasks,
            "sealed_tasks_total": self.sealed_tasks_total,
            "retired_grants": self.retired_grants,
            "purged_grants": self.purged_grants,
            "runtime_full_receipts": self.runtime_full_receipts,
            "runtime_sealed_requests": self.runtime_sealed_requests,
            "runtime_compacted_requests_total": (
                self.runtime_compacted_requests_total
            ),
            "runtime_sealed_requests_total": (
                self.runtime_sealed_requests_total
            ),
            "runtime_evicted_requests_total": (
                self.runtime_evicted_requests_total
            ),
            "runtime_retention_candidates": (
                self.runtime_retention_candidates
            ),
            "runtime_retention_candidates_peak": (
                self.runtime_retention_candidates_peak
            ),
            "runtime_retention_candidates_pruned": (
                self.runtime_retention_candidates_pruned
            ),
            "cold_history_enabled": self.cold_history_enabled,
            "cold_history_keep_terminal": (
                self.cold_history_keep_terminal
            ),
            "cold_history_rows": self.cold_history_rows,
            "cold_history_error": self.cold_history_error,
            "cold_spilled_tasks_total": (
                self.cold_spilled_tasks_total
            ),
            "cold_spill_failures_total": (
                self.cold_spill_failures_total
            ),
            "cold_spill_skipped_total": (
                self.cold_spill_skipped_total
            ),
            "cold_spill_blocked_capacity_total": (
                self.cold_spill_blocked_capacity_total
            ),
            "cold_capacity_rejections_total": (
                self.cold_capacity_rejections_total
            ),
            "cold_mismatch_rejections_total": (
                self.cold_mismatch_rejections_total
            ),
            "cold_queries_total": self.cold_queries_total,
            "cold_denied_total": self.cold_denied_total,
            "cold_duplicates_total": self.cold_duplicates_total,
            "cold_conflicts_total": self.cold_conflicts_total,
            "store_capacity_rejections_total": (
                self.store_capacity_rejections_total
            ),
        }


@dataclass(frozen=True)
class ReclaimReceipt:
    status: str
    code: str
    message: str
    compacted_tasks: int
    compacted_runtime_requests: int
    skipped_active_tasks: int
    skipped_cleaning_tasks: int
    skipped_waiter_tasks: int
    deferred_runtime_requests: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "code": self.code,
            "message": self.message,
            "compacted_tasks": self.compacted_tasks,
            "compacted_runtime_requests": self.compacted_runtime_requests,
            "deferred_runtime_requests": self.deferred_runtime_requests,
            "skipped_active_tasks": self.skipped_active_tasks,
            "skipped_cleaning_tasks": self.skipped_cleaning_tasks,
            "skipped_waiter_tasks": self.skipped_waiter_tasks,
        }


@dataclass(eq=False)
class _GrantState:
    grant: TaskAuthorization
    revoked: bool = False
    expired: bool = False
    active_tasks: set["_TaskRecord"] = field(default_factory=set)


class _TaskOwnerToken:
    """Independent opaque token identifying the creator of a runtime record."""

    __slots__ = ("runtime_record_created",)

    def __init__(self) -> None:
        self.runtime_record_created = False


class _ExecutionGuardToken:
    """Weak, record-free token used by the runtime before handler start."""

    __slots__ = (
        "__weakref__",
        "_manager_ref",
        "_grant_id",
        "_required_permissions",
    )

    def __init__(
        self,
        manager: "AsyncTaskManager",
        grant_id: str,
        required_permissions: frozenset[str],
    ) -> None:
        self._manager_ref = weakref.ref(manager)
        self._grant_id = grant_id
        self._required_permissions = required_permissions

    def __call__(self) -> bool:
        manager = self._manager_ref()
        if manager is None:
            return False
        return manager._execution_guard_token_allows(
            self._grant_id, self._required_permissions
        )


@dataclass(eq=False)
class _TaskRecord:
    request_id: str
    tool_id: str
    plugin_id: str
    fingerprint: str
    normalized_arguments: dict[str, Any]
    timeout_s: float
    authorization: Authorization
    required_permissions: frozenset[str]
    expected_generation: int
    cancel_token: CancellationToken = field(default_factory=CancellationToken)
    state: str = "queued"
    receipt: ToolReceipt | None = None
    cancel_requested: bool = False
    shutdown_canceled: bool = False
    worker_exited: threading.Event | None = None
    cancel_done: threading.Event | None = None
    grant_id: str | None = None
    cleaned: bool = False
    waiters: int = 0
    reclaimed: bool = False
    completed_seq: int | None = None
    owner_token: _TaskOwnerToken = field(default_factory=_TaskOwnerToken)


def _denied_status(request_id: str | None, tool_id: str | None) -> TaskStatus:
    receipt = _tool_receipt(request_id, tool_id, "PERMISSION_DENIED")
    return TaskStatus(
        request_id=request_id,
        tool_id=tool_id,
        state="denied",
        status=receipt.status,
        code=receipt.code,
        message=receipt.message,
    )


def _not_found_status(
    request_id: str | None, tool_id: str | None
) -> TaskStatus:
    return TaskStatus(
        request_id=request_id,
        tool_id=tool_id,
        state="not_found",
        status="not_found",
        code="REQUEST_NOT_FOUND",
        message=_TASK_MESSAGES["REQUEST_NOT_FOUND"],
    )


class _RetiredGrant:
    """Compact invalidated grant tombstone; never holds tasks or auth data."""

    __slots__ = ("revoked", "expired")

    def __init__(self, *, revoked: bool, expired: bool) -> None:
        self.revoked = revoked
        self.expired = expired


class _SealedTask:
    """Slot-based terminal task tombstone preserving history/access fields."""

    __slots__ = (
        "request_id",
        "tool_id",
        "plugin_id",
        "_fingerprint",
        "grant_id",
        "required_permissions",
        "state",
        "receipt",
        "cleaned",
        "reclaimed",
        "waiters",
        "completed_seq",
        "cancel_requested",
        "shutdown_canceled",
        "worker_exited",
        "cancel_done",
        "owner_token",
    )

    def __init__(
        self,
        record: _TaskRecord,
        *,
        fingerprint_compact: bytes | None = None,
    ) -> None:
        self.request_id = record.request_id
        self.tool_id = record.tool_id
        self.plugin_id = record.plugin_id
        if (
            isinstance(fingerprint_compact, bytes)
            and len(fingerprint_compact) == 32
            and fingerprint_compact.hex() == record.fingerprint
        ):
            self._fingerprint = fingerprint_compact
        else:
            self._fingerprint = _compact_fingerprint(
                record.fingerprint
            )
        self.grant_id = record.grant_id
        self.required_permissions = record.required_permissions
        self.state = "terminal"
        self.receipt = record.receipt
        self.cleaned = True
        self.reclaimed = True
        self.waiters = 0
        self.completed_seq = record.completed_seq
        self.cancel_requested = record.cancel_requested
        self.shutdown_canceled = record.shutdown_canceled
        self.worker_exited = None
        self.cancel_done = None
        self.owner_token = record.owner_token

    @property
    def normalized_arguments(self) -> dict[str, Any]:
        return {}

    @property
    def fingerprint(self) -> str:
        return self._fingerprint.hex()


class AsyncTaskManager:
    """Host-only bounded asynchronous execution facade over ToolRuntime.

    Submission is non-blocking. A fixed pool of ``max_concurrency`` dispatcher
    threads drains a bounded FIFO queue; queued tasks are cancelled explicitly
    or when their plugin stops. The manager never holds its lock while a
    handler runs. A dispatcher keeps its concurrency slot occupied until the
    runtime handler thread has actually exited, even if a timeout or cancel
    receipt was already returned.
    """

    def __init__(
        self,
        runtime: ToolRuntime,
        *,
        max_concurrency: int = 2,
        max_queue_size: int = 16,
        shutdown_timeout_s: float = 1.0,
        max_terminal_history: int | None = None,
        max_tracked_tasks: int | None = None,
        seal_terminal_tasks: bool = False,
        compact_retired_grants: bool = False,
        max_retired_grants: int | None = None,
        clock: Callable[[], float] | None = None,
        history_store: SqliteHistoryStore | None = None,
        history_keep_terminal: int | None = None,
    ) -> None:
        if not isinstance(runtime, ToolRuntime):
            raise TypeError("runtime must be a ToolRuntime")
        if (
            isinstance(max_concurrency, bool)
            or not isinstance(max_concurrency, int)
            or not 1 <= max_concurrency <= 256
        ):
            raise ValueError(
                "max_concurrency must be an integer between 1 and 256"
            )
        if (
            isinstance(max_queue_size, bool)
            or not isinstance(max_queue_size, int)
            or max_queue_size < 1
        ):
            raise ValueError("max_queue_size must be a positive integer")
        if not _valid_timeout(shutdown_timeout_s):
            raise ValueError(
                "shutdown_timeout_s must be positive and finite within threading.TIMEOUT_MAX"
            )
        if max_terminal_history is not None and (
            isinstance(max_terminal_history, bool)
            or not isinstance(max_terminal_history, int)
            or max_terminal_history < 0
        ):
            raise ValueError(
                "max_terminal_history must be a non-negative integer or None"
            )
        if max_tracked_tasks is not None and (
            isinstance(max_tracked_tasks, bool)
            or not isinstance(max_tracked_tasks, int)
            or max_tracked_tasks < 1
        ):
            raise ValueError(
                "max_tracked_tasks must be a positive integer or None"
            )
        if not isinstance(seal_terminal_tasks, bool):
            raise TypeError("seal_terminal_tasks must be a bool")
        if not isinstance(compact_retired_grants, bool):
            raise TypeError("compact_retired_grants must be a bool")
        if max_retired_grants is not None and (
            isinstance(max_retired_grants, bool)
            or not isinstance(max_retired_grants, int)
            or max_retired_grants < 0
        ):
            raise ValueError(
                "max_retired_grants must be a non-negative integer or None"
            )
        if max_retired_grants is not None and not compact_retired_grants:
            raise ValueError(
                "max_retired_grants requires compact_retired_grants=True"
            )
        if clock is not None and not callable(clock):
            raise TypeError("clock must be callable or None")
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
        if history_store is None:
            resolved_history_store = runtime._history_store
        else:
            if runtime._history_store is None:
                runtime._bind_history_store(history_store)
            elif runtime._history_store is not history_store:
                raise ValueError(
                    "runtime is already bound to a different history store"
                )
            resolved_history_store = history_store
        if history_keep_terminal is None:
            effective_history_keep = (
                max_terminal_history
                if max_terminal_history is not None
                else 0
            )
        else:
            effective_history_keep = history_keep_terminal
        self._runtime = runtime
        self._max_concurrency = max_concurrency
        self._max_queue_size = max_queue_size
        self._shutdown_timeout_s = float(shutdown_timeout_s)
        self._max_terminal_history = max_terminal_history
        self._max_tracked_tasks = max_tracked_tasks
        self._seal_terminal_tasks = seal_terminal_tasks
        self._compact_retired_grants = compact_retired_grants
        self._max_retired_grants = max_retired_grants
        self._clock = time.monotonic if clock is None else clock
        self._history_store = resolved_history_store
        self._history_keep_terminal = effective_history_keep
        self._manager_token = object()
        self._manager_nonce = secrets.token_hex(8)
        self._manager_binding = hashlib.sha256(
            b"tools-runtime/manager-binding/v1\x00"
            + self._manager_nonce.encode("utf-8")
        ).digest()
        self._grants: dict[str, _GrantState | _RetiredGrant] = {}
        self._retired_grant_order: deque[str] = deque()
        self._next_grant_seq = 0
        self._next_completion_seq = 0
        self._sealed_tasks_total = 0
        self._purged_grants = 0
        self._cold_spilled_tasks_total = 0
        self._cold_spill_failures_total = 0
        self._cold_spill_skipped_total = 0
        self._cold_spill_blocked_capacity_total = 0
        self._cold_capacity_rejections_total = 0
        self._cold_mismatch_rejections_total = 0
        self._cold_queries_total = 0
        self._cold_denied_total = 0
        self._cold_duplicates_total = 0
        self._cold_conflicts_total = 0
        self._store_capacity_rejections_total = 0
        self._cond = threading.Condition(threading.RLock())
        self._query_diag_lock = threading.Lock()
        self._last_query_diagnostic: dict[str, Any] | None = None
        self._shutdown_cancel = CancellationToken()
        # Scope retirement is set when a shutdown() call returns (whether
        # SHUTDOWN_COMPLETE or SHUTDOWN_TIMEOUT), so calls started after the
        # return are not immediately aborted by the already-canceled token.
        # It is deliberately not a claim that workers/cleanup are complete.
        self._shutdown_scope_retired = False
        self._pending: deque[_TaskRecord] = deque()
        self._tasks: dict[str, _TaskRecord | _SealedTask] = {}
        self._closing = False
        self._active_dispatches = 0
        self._workers: list[threading.Thread] = []
        self._cancel_jobs: deque[tuple[_TaskRecord, str]] = deque()
        self._cancel_workers: list[threading.Thread] = []
        self._listener = self._on_runtime_lifecycle
        self._runtime._add_lifecycle_listener(self._listener)
        for index in range(max_concurrency):
            worker = threading.Thread(
                target=self._worker_loop,
                name=f"tools-async-worker-{index}",
                daemon=True,
            )
            worker.start()
            self._workers.append(worker)
        for index in range(max_concurrency):
            worker = threading.Thread(
                target=self._cancel_worker_loop,
                name=f"tools-async-cancel-{index}",
                daemon=True,
            )
            worker.start()
            self._cancel_workers.append(worker)
        self._monitor_worker = threading.Thread(
            target=self._monitor_loop,
            name="tools-async-monitor",
            daemon=True,
        )
        self._monitor_worker.start()

    @property
    def max_concurrency(self) -> int:
        return self._max_concurrency

    @property
    def max_queue_size(self) -> int:
        return self._max_queue_size

    @property
    def closed(self) -> bool:
        with self._cond:
            return self._closing

    def _operation_wait_scope(self) -> Any:
        """Cancellation scope for a manager operation's store waits.

        Operations that enter a wait scope before the first shutdown() call
        returns wake when ``_shutdown_cancel`` fires (canceled during that
        shutdown call).  Once any shutdown() call returns -- SHUTDOWN_COMPLETE
        or SHUTDOWN_TIMEOUT -- the scope is permanently retired for this
        manager so later calls are normal reads/rejections and are not
        poisoned by the already-canceled token.  A timeout's unfinished work
        and lingering workers remain reported by its receipt and are not
        cleared by scope retirement; no in-flight task is canceled by retiring
        the scope.  This is a one-way manager-lifetime state, not a second
        shutdown wake scope.
        """
        with self._cond:
            retired = self._shutdown_scope_retired
        return _wait_cancellation_scope(
            None if retired else self._shutdown_cancel
        )

    def _rejected_from_receipt(self, receipt: ToolReceipt) -> TaskStatus:
        return TaskStatus(
            request_id=receipt.request_id,
            tool_id=receipt.tool_id,
            state="rejected",
            status=receipt.status,
            code=receipt.code,
            message=receipt.message,
            accepted=False,
        )

    def _closing_rejection(self, request: Any) -> TaskStatus:
        safe_request_id = None
        safe_tool_id = None
        if isinstance(request, ToolRequest):
            if valid_request_id(request.request_id):
                safe_request_id = request.request_id
            if valid_identifier(request.tool_id):
                safe_tool_id = request.tool_id
        return TaskStatus(
            request_id=safe_request_id,
            tool_id=safe_tool_id,
            state="rejected",
            status="rejected",
            code="SHUTTING_DOWN",
            message=_TASK_MESSAGES["SHUTTING_DOWN"],
            accepted=False,
        )

    def _domain_storage_status(
        self,
        request_id: Any,
        tool_id: Any,
        code: str,
    ) -> TaskStatus:
        safe_request_id = (
            request_id if valid_request_id(request_id) else None
        )
        safe_tool_id = (
            tool_id if valid_identifier(tool_id) else None
        )
        receipt = _tool_receipt(
            safe_request_id, safe_tool_id, code
        )
        return TaskStatus(
            request_id=safe_request_id,
            tool_id=safe_tool_id,
            state="storage_error",
            status="storage_error",
            code=code,
            message=receipt.message,
            accepted=False,
            cold_history=True,
        )

    def domain_binding_status(self) -> dict[str, Any] | None:
        return self._runtime.domain_binding_status()

    def issue_task_authorization(
        self,
        authorization: Authorization,
        *,
        name: str | None = None,
        expires_in_s: float | None = None,
    ) -> TaskAuthorization:
        if (
            not isinstance(authorization, Authorization)
            or not authorization.allows(frozenset())
        ):
            raise ValueError(
                "authorization must be a valid Authorization instance"
            )
        if name is not None and (
            not isinstance(name, str) or not name
        ):
            raise ValueError("name must be a non-empty string or None")
        if expires_in_s is not None and not _valid_timeout(expires_in_s):
            raise ValueError(
                "expires_in_s must be positive and finite within threading.TIMEOUT_MAX"
            )
        with self._cond:
            if self._closing:
                raise ValueError("task manager is closed")
            self._next_grant_seq += 1
            grant_id = (
                f"grant-{self._manager_nonce}-{self._next_grant_seq}"
            )
            now = float(self._clock())
            expires_at = (
                None
                if expires_in_s is None
                else now + float(expires_in_s)
            )
            grant = TaskAuthorization(
                grant_id=grant_id,
                name=name,
                authorization=authorization,
                expires_at=expires_at,
                _manager_token=self._manager_token,
            )
            self._grants[grant_id] = _GrantState(grant=grant)
            self._cond.notify_all()
            return grant

    def revoke_task_authorization(
        self, grant_or_id: TaskAuthorization | str
    ) -> GrantRevocationReceipt:
        with self._cond:
            self._expire_due_grants_locked()
            state: _GrantState | _RetiredGrant | None = None
            display_id: str | None = None
            if isinstance(grant_or_id, TaskAuthorization):
                display_id = grant_or_id.grant_id
                candidate = self._grants.get(grant_or_id.grant_id)
                if grant_or_id._manager_token is self._manager_token:
                    if isinstance(candidate, _GrantState) and (
                        candidate.grant is grant_or_id
                    ):
                        state = candidate
                    elif isinstance(candidate, _RetiredGrant):
                        state = candidate
            elif isinstance(grant_or_id, str):
                display_id = grant_or_id
                state = self._grants.get(grant_or_id)
            if state is None:
                return GrantRevocationReceipt(
                    grant_id=display_id,
                    status="error",
                    code="GRANT_NOT_FOUND",
                    message=_TASK_MESSAGES["GRANT_NOT_FOUND"],
                )
            if state.revoked:
                return GrantRevocationReceipt(
                    grant_id=display_id,
                    status="ok",
                    code="ALREADY_REVOKED",
                    message=_TASK_MESSAGES["ALREADY_REVOKED"],
                    revoked=True,
                )
            state.revoked = True
            if isinstance(state, _RetiredGrant):
                self._cond.notify_all()
                return GrantRevocationReceipt(
                    grant_id=display_id,
                    status="ok",
                    code="REVOKED",
                    message=_TASK_MESSAGES["REVOKED"],
                    revoked=True,
                )
            grant_id = state.grant.grant_id
            canceled_queued, canceled_running = (
                self._deactivate_grant_locked(state)
            )
            self._maybe_retire_grant_locked(grant_id, state)
            self._cond.notify_all()
            return GrantRevocationReceipt(
                grant_id=grant_id,
                status="ok",
                code="REVOKED",
                message=_TASK_MESSAGES["REVOKED"],
                revoked=True,
                canceled_queued=canceled_queued,
                canceled_running=canceled_running,
            )

    def task_authorization_valid(self, grant: Any) -> bool:
        """Host-side validity check for a manager-issued task authorization."""

        if not isinstance(grant, TaskAuthorization):
            return False
        with self._cond:
            if self._closing:
                return False
            self._expire_due_grants_locked()
            return self._task_grant_valid_locked(grant)

    @staticmethod
    def _manager_grant_binding(grant_id: str) -> bytes:
        return hashlib.sha256(
            b"tools-runtime/grant-binding/v1\x00"
            + grant_id.encode("utf-8")
        ).digest()

    def _cold_lookup_locked(
        self, request_id: str
    ) -> tuple[str, ColdHistoryRecord | str | None]:
        store = self._history_store
        if store is None:
            return ("not_found", None)
        domain_code = self._runtime._dual_domain_failure(
            auto_new=False
        )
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
    def _cold_storage_error_code(code: str | None) -> str:
        if code in (
            "STORAGE_UNAVAILABLE",
            "STORE_UNTRUSTED",
            "STORAGE_CAPACITY",
        ):
            return code
        return "STORAGE_UNAVAILABLE"

    def _cold_storage_status_locked(
        self,
        request_id: str | None,
        tool_id: str | None,
        code: str | None,
        *,
        cold_history: bool = True,
    ) -> TaskStatus:
        normalized = self._cold_storage_error_code(code)
        receipt = _tool_receipt(request_id, tool_id, normalized)
        return TaskStatus(
            request_id=request_id,
            tool_id=tool_id,
            state="storage_error",
            status=receipt.status,
            code=receipt.code,
            message=receipt.message,
            accepted=False,
            cold_history=cold_history,
        )

    def _runtime_store_row_locked(
        self, request_id: str
    ) -> tuple[str, Any]:
        store = self._runtime._store
        if store is None:
            return ("absent", None)
        if self._history_store is not None:
            domain_code = self._runtime._dual_domain_failure(
                auto_new=False
            )
            if domain_code is not None:
                return ("error", domain_code)
        try:
            row = store._lookup_consistency_for_host(request_id)
        except StoreError as exc:
            return ("error", exc.code)
        except Exception:
            return ("error", "STORAGE_UNAVAILABLE")
        if row is None:
            return ("absent", None)
        return ("ok", row)

    def _durable_identity_exists_locked(
        self, runtime_store: Any, request_id: str
    ) -> tuple[bool, str | None]:
        if self._history_store is not None:
            domain_code = self._runtime._dual_domain_failure(
                auto_new=False
            )
            if domain_code is not None:
                return (False, domain_code)
        if runtime_store is not None:
            try:
                row = (
                    runtime_store._lookup_consistency_for_host(
                        request_id
                    )
                )
            except StoreError as exc:
                return (False, exc.code)
            except Exception:
                return (False, "STORAGE_UNAVAILABLE")
            if row is not None:
                return (True, None)
        if self._history_store is not None:
            try:
                record = self._history_store.lookup_record(
                    request_id
                )
            except StoreError as exc:
                return (False, exc.code)
            except Exception:
                return (False, "STORAGE_UNAVAILABLE")
            if record is not None:
                return (True, None)
        return (False, None)

    def _cold_submit_precheck_locked(
        self,
        record: ColdHistoryRecord,
        request_id: str,
        tool_id: str | None,
        authorization: Any,
        managed: bool,
    ) -> TaskStatus | None:
        if not isinstance(
            authorization, (Authorization, TaskAuthorization)
        ):
            return self._rejected_from_receipt(
                _tool_receipt(
                    request_id, tool_id, "PERMISSION_DENIED"
                )
            )
        host_state, host_row = self._runtime_store_row_locked(
            request_id
        )
        if host_state == "error":
            return self._cold_storage_status_locked(
                request_id,
                tool_id,
                host_row if isinstance(host_row, str) else None,
            )
        if (
            host_row is not None
            and host_row.ownership == "managed"
            and record.ownership != "managed"
        ):
            return self._cold_storage_status_locked(
                request_id, tool_id, "STORE_UNTRUSTED"
            )
        if record.ownership == "managed":
            if not managed:
                return self._rejected_from_receipt(
                    _tool_receipt(
                        request_id,
                        tool_id,
                        "PERMISSION_DENIED",
                    )
                )
            if record.manager_binding != self._manager_binding:
                return self._rejected_from_receipt(
                    _tool_receipt(
                        request_id,
                        tool_id,
                        "REQUEST_CONFLICT",
                    )
                )
            if (
                not self._task_grant_valid_locked(authorization)
                or record.grant_binding
                != self._manager_grant_binding(
                    authorization.grant_id
                )
                or record.required_permissions is None
                or not authorization.authorization.allows(
                    record.required_permissions
                )
            ):
                return self._rejected_from_receipt(
                    _tool_receipt(
                        request_id,
                        tool_id,
                        "PERMISSION_DENIED",
                    )
                )
            if host_row is not None and (
                host_row.ownership != "managed"
                or not cold_record_matches_host_row(
                    record, host_row
                )
            ):
                return self._cold_storage_status_locked(
                    request_id, tool_id, "STORE_UNTRUSTED"
                )
            return None
        if managed:
            return self._rejected_from_receipt(
                _tool_receipt(
                    request_id, tool_id, "PERMISSION_DENIED"
                )
            )
        if not isinstance(authorization, Authorization):
            return self._rejected_from_receipt(
                _tool_receipt(
                    request_id, tool_id, "PERMISSION_DENIED"
                )
            )
        if (
            record.required_permissions is not None
            and not authorization.allows(
                record.required_permissions
            )
        ):
            return self._rejected_from_receipt(
                _tool_receipt(
                    request_id, tool_id, "PERMISSION_DENIED"
                )
            )
        if host_row is not None and (
            host_row.ownership != "unmanaged"
            or not cold_record_matches_host_row(record, host_row)
        ):
            return self._cold_storage_status_locked(
                request_id, tool_id, "STORE_UNTRUSTED"
            )
        return None

    def _cold_terminal_status_locked(
        self,
        record: ColdHistoryRecord,
        *,
        request_id: str | None = None,
        tool_id: str | None = None,
        duplicate: bool = False,
        accepted: bool = True,
    ) -> TaskStatus:
        rid = request_id or record.request_id
        tid = tool_id or record.tool_id
        receipt = ToolReceipt(
            request_id=rid,
            tool_id=tid,
            status=record.receipt_status,
            code=record.receipt_code,
            message=record.receipt_message,
            result=None,
        )
        return TaskStatus(
            request_id=rid,
            tool_id=tid,
            state="terminal",
            status=record.receipt_status,
            code=record.receipt_code,
            message=record.receipt_message,
            accepted=accepted,
            duplicate=duplicate,
            cancel_requested=record.cancel_requested,
            result_available=False,
            receipt=receipt,
            reclaimed=True,
            cold_history=True,
        )

    def _cold_manager_access_status_locked(
        self,
        record: ColdHistoryRecord,
        request_id: str,
        tool_id: str,
        authorization: Any,
    ) -> TaskStatus:
        self._cold_queries_total += 1
        if not isinstance(
            authorization, (Authorization, TaskAuthorization)
        ):
            self._cold_denied_total += 1
            return _denied_status(request_id, tool_id)
        host_state, host_row = self._runtime_store_row_locked(
            request_id
        )
        if host_state == "error":
            return self._cold_storage_status_locked(
                request_id,
                tool_id,
                host_row if isinstance(host_row, str) else None,
            )
        if (
            host_row is not None
            and host_row.ownership == "managed"
            and record.ownership != "managed"
        ):
            # A managed SQLite identity cannot be read through a
            # mismatched cold row.
            return _not_found_status(request_id, tool_id)
        if record.ownership == "managed":
            if record.manager_binding != self._manager_binding:
                return _not_found_status(request_id, tool_id)
            if not isinstance(authorization, TaskAuthorization):
                self._cold_denied_total += 1
                return _denied_status(request_id, tool_id)
            if not self._task_grant_valid_locked(authorization):
                self._cold_denied_total += 1
                return _denied_status(request_id, tool_id)
            if (
                record.grant_binding
                != self._manager_grant_binding(
                    authorization.grant_id
                )
                or record.required_permissions is None
                or not authorization.authorization.allows(
                    record.required_permissions
                )
            ):
                self._cold_denied_total += 1
                return _denied_status(request_id, tool_id)
            if host_row is not None and (
                host_row.ownership != "managed"
                or not cold_record_matches_host_row(
                    record, host_row
                )
            ):
                return self._cold_storage_status_locked(
                    request_id, tool_id, "STORE_UNTRUSTED"
                )
            if record.tool_id != tool_id:
                return _not_found_status(request_id, tool_id)
            return self._cold_terminal_status_locked(
                record,
                request_id=request_id,
                tool_id=tool_id,
            )
        if isinstance(authorization, TaskAuthorization):
            self._cold_denied_total += 1
            return _denied_status(request_id, tool_id)
        if not isinstance(authorization, Authorization):
            self._cold_denied_total += 1
            return _denied_status(request_id, tool_id)
        if (
            record.required_permissions is None
            or not authorization.allows(
                record.required_permissions
            )
        ):
            self._cold_denied_total += 1
            return _denied_status(request_id, tool_id)
        if host_row is not None and (
            host_row.ownership != "unmanaged"
            or not cold_record_matches_host_row(record, host_row)
        ):
            return self._cold_storage_status_locked(
                request_id, tool_id, "STORE_UNTRUSTED"
            )
        if record.tool_id != tool_id:
            return _not_found_status(request_id, tool_id)
        return self._cold_terminal_status_locked(
            record,
            request_id=request_id,
            tool_id=tool_id,
        )

    def _cold_store_summary_locked(
        self, *, detailed: bool = False
    ) -> tuple[int, str | None, dict[str, Any] | None]:
        store = self._history_store
        if store is None:
            return 0, None, None
        if not detailed:
            try:
                rows, last_error = store.cached_status()
                return (
                    int(rows),
                    last_error,
                    (
                        {"error": last_error}
                        if last_error is not None
                        else None
                    ),
                )
            except StoreError as exc:
                return 0, exc.code, {"error": exc.code}
            except Exception:
                return (
                    0,
                    "STORAGE_UNAVAILABLE",
                    {"error": "STORAGE_UNAVAILABLE"},
                )
        try:
            stats = store.stats()
        except StoreError as exc:
            return 0, exc.code, {"error": exc.code}
        except Exception:
            return (
                0,
                "STORAGE_UNAVAILABLE",
                {"error": "STORAGE_UNAVAILABLE"},
            )
        return int(stats.get("row_count", 0)), None, stats

    def cold_history_stats(self) -> dict[str, Any]:
        with self._cond:
            rows, error, store_stats = (
                self._cold_store_summary_locked(
                    detailed=True
                )
            )
            return {
                "enabled": self._history_store is not None,
                "keep_terminal": self._history_keep_terminal,
                "rows": rows,
                "error": error,
                "store": store_stats,
                "spilled_tasks_total": (
                    self._cold_spilled_tasks_total
                ),
                "spill_failures_total": (
                    self._cold_spill_failures_total
                ),
                "spill_skipped_total": (
                    self._cold_spill_skipped_total
                ),
                "spill_blocked_capacity_total": (
                    self._cold_spill_blocked_capacity_total
                ),
                "capacity_rejections_total": (
                    self._cold_capacity_rejections_total
                ),
                "mismatch_rejections_total": (
                    self._cold_mismatch_rejections_total
                ),
                "queries_total": self._cold_queries_total,
                "denied_total": self._cold_denied_total,
                "duplicates_total": self._cold_duplicates_total,
                "conflicts_total": self._cold_conflicts_total,
                "store_capacity_rejections_total": (
                    self._store_capacity_rejections_total
                ),
                "domain_binding": self.domain_binding_status(),
            }

    def spill_history(
        self, keep_terminal: int | None = None
    ) -> dict[str, Any]:
        if keep_terminal is None:
            effective_keep = self._history_keep_terminal
        else:
            if (
                isinstance(keep_terminal, bool)
                or not isinstance(keep_terminal, int)
                or keep_terminal < 0
            ):
                raise ValueError(
                    "keep_terminal must be a non-negative integer or None"
                )
            effective_keep = keep_terminal
        with self._cond:
            self._expire_due_grants_locked()
            if self._history_store is None:
                return {
                    "enabled": False,
                    "spilled": 0,
                    "conflict": 0,
                    "failed": 0,
                    "skipped": 0,
                    "kept": 0,
                }
            domain_code = self._runtime._dual_domain_failure(
                auto_new=False
            )
            if domain_code is not None:
                return {
                    "enabled": True,
                    "spilled": 0,
                    "conflict": 0,
                    "failed": 0,
                    "skipped": 0,
                    "kept": 0,
                    "domain_error": domain_code,
                }
            outcome = self._spill_terminal_history_locked(
                effective_keep
            )
            return {"enabled": True, **outcome}

    def _reliable_cold_matches_task_record(
        self,
        cold: ColdHistoryRecord | None,
        record: _TaskRecord | _SealedTask,
        cold_status: str,
        owned: bool,
    ) -> bool:
        receipt = record.receipt
        if cold is None or receipt is None:
            return False
        if cold.tool_id != record.tool_id:
            return False
        if cold.fingerprint != record.fingerprint:
            return False
        if cold.ownership != (
            "managed" if owned else "unmanaged"
        ):
            return False
        if owned:
            if (
                cold.manager_binding != self._manager_binding
                or cold.grant_binding
                != self._manager_grant_binding(record.grant_id)
            ):
                return False
        elif (
            cold.manager_binding is not None
            or cold.grant_binding is not None
        ):
            return False
        if (
            cold.required_permissions
            != frozenset(record.required_permissions)
            or cold.source != "manager"
        ):
            return False
        return (
            cold.receipt_status == cold_status
            and cold.receipt_code == receipt.code
        )

    def _spill_one_task_locked(
        self, record: _TaskRecord | _SealedTask
    ) -> str:
        store = self._history_store
        if store is None:
            return "skipped"
        domain_code = self._runtime._dual_domain_failure(auto_new=False)
        if domain_code is not None:
            self._cold_spill_failures_total += 1
            return "failed"
        receipt = record.receipt
        if receipt is None:
            self._cold_spill_skipped_total += 1
            return "skipped"
        if receipt.status in (
            "ok",
            "failed",
            "timeout",
            "cancelled",
        ):
            cold_status = "terminal_summary"
            cold_message = _RECLAIMED_SUMMARY_MESSAGE
        elif receipt.status in ("terminal_summary", "unknown"):
            cold_status = receipt.status
            cold_message = receipt.message
        else:
            self._cold_spill_skipped_total += 1
            return "skipped"
        owned = record.grant_id is not None
        try:
            cold_record = ColdHistoryRecord(
                request_id=record.request_id,
                tool_id=record.tool_id,
                fingerprint=record.fingerprint,
                ownership="managed" if owned else "unmanaged",
                manager_binding=(
                    self._manager_binding if owned else None
                ),
                grant_binding=(
                    self._manager_grant_binding(record.grant_id)
                    if owned and record.grant_id is not None
                    else None
                ),
                required_permissions=frozenset(
                    record.required_permissions
                ),
                receipt_status=cold_status,
                receipt_code=receipt.code,
                receipt_message=cold_message,
                reclaimed=True,
                cancel_requested=bool(record.cancel_requested),
                completed_seq=record.completed_seq,
                source="manager",
            )
        except (TypeError, ValueError):
            self._cold_spill_skipped_total += 1
            return "skipped"
        expected_outcome_code = (
            cold_record.receipt_code
            if cold_status == "terminal_summary"
            else None
        )
        reliable = bool(
            self._runtime._reliable_history_enabled()
        )
        owner_created = bool(
            getattr(
                record.owner_token,
                "runtime_record_created",
                False,
            )
        )
        if reliable and owner_created:
            def writer() -> str:
                try:
                    current = store.lookup_record(
                        record.request_id
                    )
                except StoreError as exc:
                    return f"error:{exc.code}"
                except Exception:
                    return "error:STORAGE_UNAVAILABLE"
                if not self._reliable_cold_matches_task_record(
                    current, record, cold_status, owned
                ):
                    return "conflict"
                return "existing"
        else:
            try:
                if not store.can_accept_new():
                    self._cold_spill_blocked_capacity_total += 1
                    return "blocked_capacity"
            except StoreError:
                self._cold_spill_failures_total += 1
                return "failed"
            except Exception:
                self._cold_spill_failures_total += 1
                return "failed"

            def writer() -> str:
                return store.insert(cold_record)

        result = self._runtime._archive_task_request_to_cold(
            record.request_id,
            record.tool_id,
            record.owner_token,
            record.fingerprint,
            writer,
            managed=owned,
            expected_outcome_code=expected_outcome_code,
        )
        if result in (
            "archived",
            "archived_evicted",
            "archived_absent",
        ):
            if self._tasks.get(record.request_id) is record:
                del self._tasks[record.request_id]
            self._cold_spilled_tasks_total += 1
            self._cond.notify_all()
            return "spilled"
        if result == "conflict":
            self._cold_mismatch_rejections_total += 1
            return "conflict"
        if isinstance(result, str) and result.startswith("error:"):
            code = result.split(":", 1)[1]
            self._cold_spill_failures_total += 1
            if code == "STORAGE_CAPACITY":
                self._cold_spill_blocked_capacity_total += 1
            return "failed"
        self._cold_spill_skipped_total += 1
        return "skipped"

    def _spill_terminal_history_locked(
        self, keep_terminal: int
    ) -> dict[str, int]:
        counts = {
            "spilled": 0,
            "conflict": 0,
            "failed": 0,
            "skipped": 0,
            "kept": 0,
            "skipped_active": 0,
            "skipped_cleaning": 0,
            "skipped_waiter": 0,
            "blocked_capacity": 0,
        }
        if self._history_store is None:
            return counts
        terminal = [
            record
            for record in self._tasks.values()
            if record.state == "terminal"
        ]
        terminal.sort(
            key=lambda record: (
                record.completed_seq
                if record.completed_seq is not None
                else -1,
                record.request_id,
            ),
            reverse=True,
        )
        keep_count = min(
            max(0, int(keep_terminal)), len(terminal)
        )
        keep_ids = {id(record) for record in terminal[:keep_count]}
        counts["kept"] = keep_count
        counts["skipped_active"] = sum(
            1
            for record in self._tasks.values()
            if record.state in ("queued", "running")
        )
        for record in terminal:
            if id(record) in keep_ids:
                continue
            if record.waiters > 0:
                counts["skipped_waiter"] += 1
                continue
            if not record.cleaned:
                counts["skipped_cleaning"] += 1
                continue
            outcome = self._spill_one_task_locked(record)
            if outcome in counts:
                counts[outcome] += 1
            else:
                counts["skipped"] += 1
            if outcome == "blocked_capacity":
                break
        return counts

    def task_tool_id(self, request_id: Any) -> str | None:
        """Host-side routing hint for a hot or cold task record."""

        if not valid_request_id(request_id):
            return None
        domain_code = self._runtime._dual_domain_failure(
            auto_new=False
        )
        if domain_code is not None:
            if domain_code == "STORE_UNTRUSTED":
                raise StoreUntrustedError()
            raise StoreUnavailableError()
        with self._cond:
            record = self._tasks.get(request_id)
            if record is not None:
                if not valid_identifier(record.tool_id):
                    return None
                return record.tool_id
            if self._history_store is None:
                return None
            state, value = self._cold_lookup_locked(request_id)
            if state == "error":
                if value == "STORE_UNTRUSTED":
                    raise StoreUntrustedError()
                raise StoreUnavailableError()
            if state == "ok" and isinstance(
                value, ColdHistoryRecord
            ):
                if (
                    value.ownership == "managed"
                    and value.manager_binding != self._manager_binding
                ):
                    return None
                host_state, host_row = (
                    self._runtime_store_row_locked(request_id)
                )
                if host_state == "error":
                    if host_row == "STORE_UNTRUSTED":
                        raise StoreUntrustedError()
                    raise StoreUnavailableError()
                if host_row is not None and host_row.ownership == "managed":
                    if (
                        value.ownership != "managed"
                        or value.manager_binding
                        != self._manager_binding
                    ):
                        return None
                if valid_identifier(value.tool_id):
                    return value.tool_id
                return None
            return None

    def maintain(self) -> GovernanceStats:
        with self._cond:
            self._expire_due_grants_locked()
            self._enforce_terminal_history_locked()
            self._cond.notify_all()
        return self.stats()

    def reclaim(self, keep_terminal: int = 0) -> ReclaimReceipt:
        if (
            isinstance(keep_terminal, bool)
            or not isinstance(keep_terminal, int)
            or keep_terminal < 0
        ):
            raise ValueError(
                "keep_terminal must be a non-negative integer"
            )
        with self._cond:
            self._expire_due_grants_locked()
            effective_keep = keep_terminal
            if self._max_terminal_history is not None:
                effective_keep = min(
                    effective_keep, self._max_terminal_history
                )
            (
                compacted,
                runtime_compacted,
                runtime_deferred,
                skipped_active,
                skipped_cleaning,
                skipped_waiter,
            ) = self._reclaim_terminal_locked(effective_keep)
            self._cond.notify_all()
        return ReclaimReceipt(
            status="ok",
            code="RECLAIMED",
            message=_TASK_MESSAGES["RECLAIMED"],
            compacted_tasks=compacted,
            compacted_runtime_requests=runtime_compacted,
            deferred_runtime_requests=runtime_deferred,
            skipped_active_tasks=skipped_active,
            skipped_cleaning_tasks=skipped_cleaning,
            skipped_waiter_tasks=skipped_waiter,
        )

    def stats(self) -> GovernanceStats:
        with self._cond:
            self._expire_due_grants_locked()
            tasks = list(self._tasks.values())
            queued = sum(1 for r in tasks if r.state == "queued")
            running = sum(1 for r in tasks if r.state == "running")
            terminal = sum(1 for r in tasks if r.state == "terminal")
            waiting = sum(1 for r in tasks if r.waiters > 0)
            cleaning = sum(
                1
                for r in tasks
                if r.state == "terminal" and not r.cleaned
            )
            reclaimed = sum(1 for r in tasks if r.reclaimed)
            full_terminal = sum(
                1
                for r in tasks
                if r.state == "terminal" and not r.reclaimed
            )
            active_grants = sum(
                1
                for state in self._grants.values()
                if not state.revoked and not state.expired
            )
            revoked_grants = sum(
                1
                for state in self._grants.values()
                if state.revoked
            )
            expired_grants = sum(
                1
                for state in self._grants.values()
                if state.expired and not state.revoked
            )
            retired_grants = sum(
                1
                for state in self._grants.values()
                if isinstance(state, _RetiredGrant)
            )
            sealed_tasks = sum(
                1
                for record in tasks
                if isinstance(record, _SealedTask)
            )
            active_dispatches = self._active_dispatches
            runtime_cached = self._runtime._cached_request_count()
            runtime_pending = (
                self._runtime._pending_compaction_count()
            )
            runtime_retention = self._runtime.retention_stats()
            (
                cold_rows,
                cold_error,
                _cold_store_stats,
            ) = self._cold_store_summary_locked()
        return GovernanceStats(
            tracked_tasks=len(tasks),
            queued_tasks=queued,
            running_tasks=running,
            cleaning_tasks=cleaning,
            terminal_tasks=terminal,
            waiting_tasks=waiting,
            reclaimed_tasks=reclaimed,
            full_terminal_tasks=full_terminal,
            active_dispatches=active_dispatches,
            max_concurrency=self._max_concurrency,
            max_queue_size=self._max_queue_size,
            max_terminal_history=self._max_terminal_history,
            max_tracked_tasks=self._max_tracked_tasks,
            runtime_cached_requests=runtime_cached,
            runtime_pending_compactions=runtime_pending,
            active_grants=active_grants,
            revoked_grants=revoked_grants,
            expired_grants=expired_grants,
            sealed_tasks=sealed_tasks,
            sealed_tasks_total=self._sealed_tasks_total,
            retired_grants=retired_grants,
            purged_grants=self._purged_grants,
            runtime_full_receipts=int(
                runtime_retention.get("full_receipt_requests", 0)
            ),
            runtime_sealed_requests=int(
                runtime_retention.get("sealed_requests", 0)
            ),
            runtime_compacted_requests_total=int(
                runtime_retention.get(
                    "compacted_requests_total", 0
                )
            ),
            runtime_sealed_requests_total=int(
                runtime_retention.get(
                    "sealed_requests_total", 0
                )
            ),
            runtime_evicted_requests_total=int(
                runtime_retention.get(
                    "evicted_requests_total", 0
                )
            ),
            runtime_retention_candidates=int(
                runtime_retention.get("retention_candidates", 0)
            ),
            runtime_retention_candidates_peak=int(
                runtime_retention.get(
                    "retention_candidates_peak", 0
                )
            ),
            runtime_retention_candidates_pruned=int(
                runtime_retention.get(
                    "retention_candidates_pruned", 0
                )
            ),
            cold_history_enabled=self._history_store is not None,
            cold_history_keep_terminal=(
                self._history_keep_terminal
            ),
            cold_history_rows=cold_rows,
            cold_history_error=cold_error,
            cold_spilled_tasks_total=(
                self._cold_spilled_tasks_total
            ),
            cold_spill_failures_total=(
                self._cold_spill_failures_total
            ),
            cold_spill_skipped_total=(
                self._cold_spill_skipped_total
            ),
            cold_spill_blocked_capacity_total=(
                self._cold_spill_blocked_capacity_total
            ),
            cold_capacity_rejections_total=(
                self._cold_capacity_rejections_total
            ),
            cold_mismatch_rejections_total=(
                self._cold_mismatch_rejections_total
            ),
            cold_queries_total=self._cold_queries_total,
            cold_denied_total=self._cold_denied_total,
            cold_duplicates_total=self._cold_duplicates_total,
            cold_conflicts_total=self._cold_conflicts_total,
            store_capacity_rejections_total=(
                self._store_capacity_rejections_total
            ),
        )

    def _expire_due_grants_locked(self) -> None:
        now = float(self._clock())
        changed = False
        for grant_id, state in list(self._grants.items()):
            if isinstance(state, _RetiredGrant):
                continue
            if (
                state.revoked
                or state.expired
                or state.grant.expires_at is None
            ):
                continue
            if now >= state.grant.expires_at:
                state.expired = True
                self._deactivate_grant_locked(state)
                self._maybe_retire_grant_locked(
                    grant_id, state
                )
                changed = True
        if changed:
            self._cond.notify_all()

    def _maybe_retire_grant_locked(
        self, grant_id: str, state: _GrantState
    ) -> None:
        if (
            not self._compact_retired_grants
            or (not state.revoked and not state.expired)
            or state.active_tasks
        ):
            return
        if self._grants.get(grant_id) is not state:
            return
        retired = _RetiredGrant(
            revoked=state.revoked,
            expired=state.expired,
        )
        self._grants[grant_id] = retired
        limit = self._max_retired_grants
        if limit is not None:
            self._retired_grant_order.append(grant_id)
            while len(self._retired_grant_order) > limit:
                old_id = self._retired_grant_order.popleft()
                current = self._grants.get(old_id)
                if isinstance(current, _RetiredGrant):
                    del self._grants[old_id]
                    self._purged_grants += 1

    def _deactivate_grant_locked(
        self, state: _GrantState
    ) -> tuple[int, int]:
        canceled_queued = 0
        canceled_running = 0
        for record in list(state.active_tasks):
            if record.state == "queued":
                try:
                    self._pending.remove(record)
                except ValueError:
                    pass
                if record.state != "queued":
                    continue
                record.cancel_requested = True
                self._mark_terminal_locked(
                    record,
                    _tool_receipt(
                        record.request_id, record.tool_id, "CANCELLED"
                    ),
                    cleaned=True,
                )
                canceled_queued += 1
            elif record.state == "running":
                record.cancel_requested = True
                self._schedule_cancel_locked(record, "cancelled")
                canceled_running += 1
        self._cond.notify_all()
        return canceled_queued, canceled_running

    def _task_grant_state_locked(
        self, grant: Any
    ) -> _GrantState | None:
        if not isinstance(grant, TaskAuthorization):
            return None
        if grant._manager_token is not self._manager_token:
            return None
        state = self._grants.get(grant.grant_id)
        if (
            not isinstance(state, _GrantState)
            or state.grant is not grant
        ):
            return None
        return state

    def _task_grant_valid_locked(self, grant: Any) -> bool:
        state = self._task_grant_state_locked(grant)
        if state is None or state.revoked or state.expired:
            return False
        if not grant.authorization.allows(frozenset()):
            return False
        if (
            grant.expires_at is not None
            and float(self._clock()) >= grant.expires_at
        ):
            self._expire_due_grants_locked()
            return False
        return True

    def _record_accessible_locked(
        self, record: _TaskRecord | _SealedTask, authorization: Any
    ) -> bool:
        if record.grant_id is None:
            return isinstance(
                authorization, Authorization
            ) and authorization.allows(record.required_permissions)
        if not isinstance(authorization, TaskAuthorization):
            return False
        if not self._task_grant_valid_locked(authorization):
            return False
        return (
            authorization.grant_id == record.grant_id
            and authorization.authorization.allows(
                record.required_permissions
            )
        )

    def _denied_from_request(self, request: Any) -> TaskStatus:
        safe_request_id = None
        safe_tool_id = None
        if isinstance(request, ToolRequest):
            if valid_request_id(request.request_id):
                safe_request_id = request.request_id
            if valid_identifier(request.tool_id):
                safe_tool_id = request.tool_id
        return self._rejected_from_receipt(
            _tool_receipt(safe_request_id, safe_tool_id, "PERMISSION_DENIED")
        )

    def submit_task(
        self,
        request: ToolRequest,
        authorization: Authorization | TaskAuthorization,
        *,
        timeout_s: float | None = None,
    ) -> TaskStatus:
        with self._operation_wait_scope():
            return self._submit_task_impl(
                request,
                authorization,
                timeout_s=timeout_s,
            )

    def _submit_task_impl(
        self,
        request: ToolRequest,
        authorization: Authorization | TaskAuthorization,
        *,
        timeout_s: float | None = None,
    ) -> TaskStatus:
        with self._cond:
            if self._closing:
                return self._closing_rejection(request)
            self._expire_due_grants_locked()
            managed = isinstance(authorization, TaskAuthorization)
            if managed and not self._task_grant_valid_locked(authorization):
                return self._denied_from_request(request)
            domain_code = self._runtime._dual_domain_failure(
                auto_new=True
            )
            if domain_code is not None:
                safe_rid = (
                    request.request_id
                    if isinstance(request, ToolRequest)
                    and valid_request_id(request.request_id)
                    else None
                )
                safe_tid = (
                    request.tool_id
                    if isinstance(request, ToolRequest)
                    and valid_identifier(request.tool_id)
                    else None
                )
                return self._domain_storage_status(
                    safe_rid, safe_tid, domain_code
                )
            cold_early: ColdHistoryRecord | None = None
            if (
                isinstance(request, ToolRequest)
                and valid_request_id(request.request_id)
            ):
                early = self._tasks.get(request.request_id)
                safe_rid = request.request_id
                safe_tid = (
                    request.tool_id
                    if valid_identifier(request.tool_id)
                    else None
                )
                if early is not None:
                    if early.grant_id is not None:
                        if not self._record_accessible_locked(
                            early, authorization
                        ):
                            return self._rejected_from_receipt(
                                _tool_receipt(
                                    safe_rid,
                                    safe_tid,
                                    "PERMISSION_DENIED",
                                )
                            )
                    elif managed:
                        return self._rejected_from_receipt(
                            _tool_receipt(
                                safe_rid, safe_tid, "PERMISSION_DENIED"
                            )
                        )
                elif self._history_store is not None:
                    cold_state, cold_value = (
                        self._cold_lookup_locked(safe_rid)
                    )
                    if cold_state == "error":
                        return self._cold_storage_status_locked(
                            safe_rid,
                            safe_tid,
                            cold_value
                            if isinstance(cold_value, str)
                            else None,
                        )
                    if cold_state == "ok" and isinstance(
                        cold_value, ColdHistoryRecord
                    ):
                        cold_early = cold_value
                        rejection = self._cold_submit_precheck_locked(
                            cold_value,
                            safe_rid,
                            safe_tid,
                            authorization,
                            managed,
                        )
                        if rejection is not None:
                            return rejection
            runtime_auth = (
                authorization.authorization
                if managed
                else authorization
            )
            failure, prepared = self._runtime._prepare_task_submission(
                request, runtime_auth, timeout_s
            )
            if failure is not None or prepared is None:
                assert failure is not None
                return self._rejected_from_receipt(failure)
            existing = self._tasks.get(prepared.request_id)
            if existing is not None:
                if existing.grant_id is not None:
                    if not self._record_accessible_locked(
                        existing, authorization
                    ):
                        return self._rejected_from_receipt(
                            _tool_receipt(
                                prepared.request_id,
                                prepared.tool_id,
                                "PERMISSION_DENIED",
                            )
                        )
                elif managed:
                    return self._rejected_from_receipt(
                        _tool_receipt(
                            prepared.request_id,
                            prepared.tool_id,
                            "PERMISSION_DENIED",
                        )
                    )
                if (
                    existing.tool_id != prepared.tool_id
                    or existing.fingerprint != prepared.fingerprint
                ):
                    receipt = _tool_receipt(
                        prepared.request_id,
                        prepared.tool_id,
                        "REQUEST_CONFLICT",
                    )
                    return self._rejected_from_receipt(receipt)
                current = self._status_for_record_locked(existing)
                return replace(current, duplicate=True, accepted=True)
            if cold_early is None and self._history_store is not None:
                cold_state, cold_value = self._cold_lookup_locked(
                    prepared.request_id
                )
                if cold_state == "error":
                    return self._cold_storage_status_locked(
                        prepared.request_id,
                        prepared.tool_id,
                        cold_value
                        if isinstance(cold_value, str)
                        else None,
                    )
                if cold_state == "ok" and isinstance(
                    cold_value, ColdHistoryRecord
                ):
                    cold_early = cold_value
                    rejection = self._cold_submit_precheck_locked(
                        cold_value,
                        prepared.request_id,
                        prepared.tool_id,
                        authorization,
                        managed,
                    )
                    if rejection is not None:
                        return rejection
            if cold_early is not None:
                if (
                    cold_early.tool_id != prepared.tool_id
                    or cold_early.fingerprint
                    != prepared.fingerprint
                ):
                    self._cold_conflicts_total += 1
                    return self._rejected_from_receipt(
                        _tool_receipt(
                            prepared.request_id,
                            prepared.tool_id,
                            "REQUEST_CONFLICT",
                        )
                    )
                self._cold_duplicates_total += 1
                return self._cold_terminal_status_locked(
                    cold_early,
                    request_id=prepared.request_id,
                    tool_id=prepared.tool_id,
                    duplicate=True,
                    accepted=True,
                )
            if managed and not self._task_grant_valid_locked(authorization):
                return self._rejected_from_receipt(
                    _tool_receipt(
                        prepared.request_id,
                        prepared.tool_id,
                        "PERMISSION_DENIED",
                    )
                )
            if (
                self._max_tracked_tasks is not None
                and len(self._tasks) >= self._max_tracked_tasks
            ):
                if self._history_store is not None:
                    self._spill_terminal_history_locked(
                        self._history_keep_terminal
                    )
                    if (
                        len(self._tasks)
                        >= self._max_tracked_tasks
                    ):
                        self._spill_terminal_history_locked(0)
                if (
                    len(self._tasks) >= self._max_tracked_tasks
                ):
                    return TaskStatus(
                        request_id=prepared.request_id,
                        tool_id=prepared.tool_id,
                        state="rejected",
                        status="rejected",
                        code="CAPACITY_EXCEEDED",
                        message=_TASK_MESSAGES[
                            "CAPACITY_EXCEEDED"
                        ],
                        accepted=False,
                    )
            runtime_store = self._runtime._store
            if (
                runtime_store is not None
                and getattr(
                    runtime_store,
                    "capacity_configured",
                    False,
                )
            ):
                try:
                    store_can_accept = (
                        runtime_store.can_accept_new()
                    )
                except StoreError as exc:
                    return self._cold_storage_status_locked(
                        prepared.request_id,
                        prepared.tool_id,
                        exc.code,
                        cold_history=False,
                    )
                except Exception:
                    return self._cold_storage_status_locked(
                        prepared.request_id,
                        prepared.tool_id,
                        "STORAGE_UNAVAILABLE",
                        cold_history=False,
                    )
                if not store_can_accept:
                    existing_identity, lookup_error = (
                        self._durable_identity_exists_locked(
                            runtime_store, prepared.request_id
                        )
                    )
                    if lookup_error is not None:
                        return self._cold_storage_status_locked(
                            prepared.request_id,
                            prepared.tool_id,
                            lookup_error,
                            cold_history=self._history_store
                            is not None,
                        )
                    if existing_identity:
                        store_can_accept = True
                if not store_can_accept:
                    self._store_capacity_rejections_total += 1
                    record_rejection = getattr(
                        runtime_store,
                        "record_capacity_rejection",
                        None,
                    )
                    if callable(record_rejection):
                        record_rejection()
                    return TaskStatus(
                        request_id=prepared.request_id,
                        tool_id=prepared.tool_id,
                        state="rejected",
                        status="rejected",
                        code="CAPACITY_EXCEEDED",
                        message=_TASK_MESSAGES[
                            "STORE_CAPACITY"
                        ],
                        accepted=False,
                    )
            if self._history_store is not None:
                try:
                    history_can_accept = (
                        self._history_store.can_accept_new()
                    )
                except StoreError as exc:
                    return self._cold_storage_status_locked(
                        prepared.request_id,
                        prepared.tool_id,
                        exc.code,
                    )
                except Exception:
                    return self._cold_storage_status_locked(
                        prepared.request_id,
                        prepared.tool_id,
                        "STORAGE_UNAVAILABLE",
                    )
                if not history_can_accept:
                    existing_identity, lookup_error = (
                        self._durable_identity_exists_locked(
                            runtime_store, prepared.request_id
                        )
                    )
                    if lookup_error is not None:
                        return self._cold_storage_status_locked(
                            prepared.request_id,
                            prepared.tool_id,
                            lookup_error,
                        )
                    if existing_identity:
                        history_can_accept = True
                if not history_can_accept:
                    self._cold_capacity_rejections_total += 1
                    record_rejection = getattr(
                        self._history_store,
                        "record_capacity_rejection",
                        None,
                    )
                    if callable(record_rejection):
                        record_rejection()
                    return TaskStatus(
                        request_id=prepared.request_id,
                        tool_id=prepared.tool_id,
                        state="rejected",
                        status="rejected",
                        code="CAPACITY_EXCEEDED",
                        message=_TASK_MESSAGES[
                            "HISTORY_CAPACITY"
                        ],
                        accepted=False,
                    )
            outstanding = len(self._pending) + self._active_dispatches
            if outstanding >= self._max_concurrency + self._max_queue_size:
                return TaskStatus(
                    request_id=prepared.request_id,
                    tool_id=prepared.tool_id,
                    state="rejected",
                    status="rejected",
                    code="QUEUE_FULL",
                    message=_TASK_MESSAGES["QUEUE_FULL"],
                    accepted=False,
                )
            record = _TaskRecord(
                request_id=prepared.request_id,
                tool_id=prepared.tool_id,
                plugin_id=prepared.plugin_id,
                fingerprint=prepared.fingerprint,
                normalized_arguments=prepared.normalized_arguments,
                timeout_s=prepared.timeout_s,
                authorization=prepared.authorization,
                required_permissions=prepared.required_permissions,
                expected_generation=prepared.plugin_generation,
                grant_id=(
                    authorization.grant_id if managed else None
                ),
            )
            self._tasks[record.request_id] = record
            self._pending.append(record)
            if managed:
                grant_state = self._grants.get(authorization.grant_id)
                if grant_state is not None:
                    grant_state.active_tasks.add(record)
            self._cond.notify_all()
            return self._status_for_record_locked(record)

    def _record_query_diagnostic(self, payload: dict[str, Any]) -> None:
        with self._query_diag_lock:
            self._last_query_diagnostic = dict(payload)

    def last_query_diagnostic(self) -> dict[str, Any] | None:
        with self._query_diag_lock:
            diagnostic = self._last_query_diagnostic
            if not isinstance(diagnostic, dict):
                return None
            snapshot = dict(diagnostic)
            runtime_diag = snapshot.get("runtime_domain")
            if isinstance(runtime_diag, dict):
                snapshot["runtime_domain"] = dict(runtime_diag)
            return snapshot

    def _finish_query_status(
        self,
        status: TaskStatus,
        *,
        source: str,
        include_runtime_domain: bool = False,
        extra: dict[str, Any] | None = None,
    ) -> TaskStatus:
        payload: dict[str, Any] = {
            "source": source,
            "state": status.state,
            "status": status.status,
            "code": status.code,
            "storage_error": status.state == "storage_error",
            "receipt_present": status.receipt is not None,
            "result_available": status.result_available,
            "reclaimed": status.reclaimed,
        }
        if include_runtime_domain:
            payload["runtime_domain"] = (
                self._runtime.domain_failure_diagnostic()
            )
        if extra:
            payload.update(extra)
        self._record_query_diagnostic(payload)
        return status

    def query_task(
        self,
        request_id: Any,
        tool_id: Any,
        authorization: Any,
    ) -> TaskStatus:
        with self._operation_wait_scope():
            return self._query_task_impl(
                request_id,
                tool_id,
                authorization,
            )

    def _query_task_impl(
        self,
        request_id: Any,
        tool_id: Any,
        authorization: Any,
    ) -> TaskStatus:
        safe_request_id = (
            request_id if valid_request_id(request_id) else None
        )
        safe_tool_id = tool_id if valid_identifier(tool_id) else None
        if safe_request_id is None or safe_tool_id is None:
            status = self._fallback_status(
                request_id, tool_id, authorization
            )
            return self._finish_query_status(
                status,
                source=(
                    "manager.query_task.invalid_identifier_fallback"
                ),
                include_runtime_domain=(
                    status.state == "storage_error"
                ),
            )
        domain_code = self._runtime._dual_domain_failure(
            auto_new=False
        )
        if domain_code is not None:
            status = self._domain_storage_status(
                safe_request_id, safe_tool_id, domain_code
            )
            return self._finish_query_status(
                status,
                source="manager.query_task.domain_precheck",
                include_runtime_domain=True,
            )
        with self._cond:
            self._expire_due_grants_locked()
            if isinstance(
                authorization, TaskAuthorization
            ) and not self._task_grant_valid_locked(authorization):
                status = _denied_status(
                    safe_request_id, safe_tool_id
                )
                return self._finish_query_status(
                    status,
                    source="manager.query_task.authorization_denied",
                )
            record = self._tasks.get(safe_request_id)
            if record is not None and record.tool_id == safe_tool_id:
                if not self._record_accessible_locked(
                    record, authorization
                ):
                    status = _denied_status(
                        safe_request_id, safe_tool_id
                    )
                    return self._finish_query_status(
                        status,
                        source=(
                            "manager.query_task.in_memory_record_denied"
                        ),
                    )
                status = self._status_for_record_locked(record)
                return self._finish_query_status(
                    status,
                    source="manager.query_task.in_memory_record",
                )
            if self._history_store is not None:
                cold_state, cold_value = self._cold_lookup_locked(
                    safe_request_id
                )
                if cold_state == "error":
                    cold_code = (
                        cold_value
                        if isinstance(cold_value, str)
                        else None
                    )
                    cold_status = self._cold_storage_status_locked(
                        safe_request_id,
                        safe_tool_id,
                        cold_code,
                    )
                    return self._finish_query_status(
                        cold_status,
                        source="manager.query_task.cold_lookup",
                        include_runtime_domain=True,
                    )
                if (
                    cold_state == "ok"
                    and isinstance(
                        cold_value, ColdHistoryRecord
                    )
                    and cold_value.source == "manager"
                ):
                    cold_status = self._cold_manager_access_status_locked(
                        cold_value,
                        safe_request_id,
                        safe_tool_id,
                        authorization,
                    )
                    return self._finish_query_status(
                        cold_status,
                        source="manager.query_task.cold_manager_access",
                        include_runtime_domain=(
                            cold_status.state == "storage_error"
                        ),
                        extra={"cold_history": True},
                    )
            if isinstance(authorization, TaskAuthorization):
                if self._task_grant_valid_locked(authorization):
                    status = _not_found_status(
                        safe_request_id, safe_tool_id
                    )
                    return self._finish_query_status(
                        status,
                        source="manager.query_task.managed_not_found",
                    )
                status = _denied_status(
                    safe_request_id, safe_tool_id
                )
                return self._finish_query_status(
                    status,
                    source="manager.query_task.managed_denied",
                )
        fallback_status = self._fallback_status(
            safe_request_id, safe_tool_id, authorization
        )
        return self._finish_query_status(
            fallback_status,
            source="manager.query_task.fallback",
            include_runtime_domain=(
                fallback_status.state == "storage_error"
            ),
        )

    def wait_task(
        self,
        request_id: Any,
        tool_id: Any,
        authorization: Any,
        *,
        timeout_s: float | None = None,
    ) -> TaskStatus:
        with self._operation_wait_scope():
            return self._wait_task_impl(
                request_id,
                tool_id,
                authorization,
                timeout_s=timeout_s,
            )

    def _wait_task_impl(
        self,
        request_id: Any,
        tool_id: Any,
        authorization: Any,
        *,
        timeout_s: float | None = None,
    ) -> TaskStatus:
        safe_request_id = (
            request_id if valid_request_id(request_id) else None
        )
        safe_tool_id = tool_id if valid_identifier(tool_id) else None
        if timeout_s is not None and not _valid_timeout(timeout_s):
            return TaskStatus(
                request_id=safe_request_id,
                tool_id=safe_tool_id,
                state="invalid_request",
                status="invalid",
                code="INVALID_REQUEST",
                message=_tool_receipt(
                    safe_request_id, safe_tool_id, "INVALID_REQUEST"
                ).message,
            )
        if safe_request_id is None or safe_tool_id is None:
            return self.query_task(request_id, tool_id, authorization)
        domain_code = self._runtime._dual_domain_failure(
            auto_new=False
        )
        if domain_code is not None:
            return self._domain_storage_status(
                safe_request_id, safe_tool_id, domain_code
            )
        with self._cond:
            self._expire_due_grants_locked()
            if isinstance(
                authorization, TaskAuthorization
            ) and not self._task_grant_valid_locked(authorization):
                return _denied_status(
                    safe_request_id, safe_tool_id
                )
            record = self._tasks.get(safe_request_id)
            if record is not None and record.tool_id == safe_tool_id:
                if not self._record_accessible_locked(
                    record, authorization
                ):
                    return _denied_status(safe_request_id, safe_tool_id)
                if record.state != "terminal":
                    record.waiters += 1
                    self._cond.notify_all()
                    status: TaskStatus | None = None
                    try:
                        if timeout_s is None:
                            while record.state != "terminal":
                                self._cond.wait()
                                self._expire_due_grants_locked()
                                if not self._record_accessible_locked(
                                    record, authorization
                                ):
                                    return _denied_status(
                                        safe_request_id, safe_tool_id
                                    )
                        else:
                            deadline = (
                                time.monotonic() + float(timeout_s)
                            )
                            while record.state != "terminal":
                                remaining = deadline - time.monotonic()
                                if remaining <= 0:
                                    break
                                self._cond.wait(remaining)
                                self._expire_due_grants_locked()
                                if not self._record_accessible_locked(
                                    record, authorization
                                ):
                                    return _denied_status(
                                        safe_request_id, safe_tool_id
                                    )
                        if not self._record_accessible_locked(
                            record, authorization
                        ):
                            return _denied_status(
                                safe_request_id, safe_tool_id
                            )
                        # Snapshot (and deep-clone the receipt) while this
                        # waiter still holds its reservation, before the
                        # finally block releases it and may auto-compact.
                        status = self._status_for_record_locked(record)
                    finally:
                        record.waiters -= 1
                        if (
                            record.waiters == 0
                            and record.state == "terminal"
                            and record.cleaned
                        ):
                            self._enforce_terminal_history_locked()
                        self._cond.notify_all()
                    assert status is not None
                    return status
                if not self._record_accessible_locked(
                    record, authorization
                ):
                    return _denied_status(safe_request_id, safe_tool_id)
                return self._status_for_record_locked(record)
            if self._history_store is not None:
                cold_state, cold_value = self._cold_lookup_locked(
                    safe_request_id
                )
                if cold_state == "error":
                    return self._cold_storage_status_locked(
                        safe_request_id,
                        safe_tool_id,
                        cold_value
                        if isinstance(cold_value, str)
                        else None,
                    )
                if (
                    cold_state == "ok"
                    and isinstance(
                        cold_value, ColdHistoryRecord
                    )
                    and cold_value.source == "manager"
                ):
                    return self._cold_manager_access_status_locked(
                        cold_value,
                        safe_request_id,
                        safe_tool_id,
                        authorization,
                    )
            if isinstance(authorization, TaskAuthorization):
                if self._task_grant_valid_locked(authorization):
                    return _not_found_status(
                        safe_request_id, safe_tool_id
                    )
                return _denied_status(safe_request_id, safe_tool_id)
        return self._fallback_status(
            safe_request_id, safe_tool_id, authorization
        )

    def cancel_task(
        self,
        request_id: Any,
        tool_id: Any,
        authorization: Any,
    ) -> TaskStatus:
        with self._operation_wait_scope():
            return self._cancel_task_impl(
                request_id,
                tool_id,
                authorization,
            )

    def _cancel_task_impl(
        self,
        request_id: Any,
        tool_id: Any,
        authorization: Any,
    ) -> TaskStatus:
        safe_request_id = (
            request_id if valid_request_id(request_id) else None
        )
        safe_tool_id = tool_id if valid_identifier(tool_id) else None
        if safe_request_id is None or safe_tool_id is None:
            return self._fallback_status(request_id, tool_id, authorization)
        with self._cond:
            self._expire_due_grants_locked()
            if isinstance(
                authorization, TaskAuthorization
            ) and not self._task_grant_valid_locked(authorization):
                return _denied_status(
                    safe_request_id, safe_tool_id
                )
            record = self._tasks.get(safe_request_id)
            if record is not None and record.tool_id == safe_tool_id:
                if not self._record_accessible_locked(
                    record, authorization
                ):
                    return _denied_status(safe_request_id, safe_tool_id)
                if record.state == "queued":
                    try:
                        self._pending.remove(record)
                    except ValueError:
                        pass
                    record.cancel_requested = True
                    self._mark_terminal_locked(
                        record,
                        _tool_receipt(
                            record.request_id,
                            record.tool_id,
                            "CANCELLED",
                        ),
                        cleaned=True,
                    )
                    if (
                        self._tasks.get(record.request_id)
                        is not record
                        and self._history_store is not None
                    ):
                        state, value = self._cold_lookup_locked(
                            record.request_id
                        )
                        if (
                            state == "ok"
                            and isinstance(
                                value, ColdHistoryRecord
                            )
                            and value.source == "manager"
                        ):
                            return self._cold_manager_access_status_locked(
                                value,
                                record.request_id,
                                record.tool_id,
                                authorization,
                            )
                    return self._status_for_record_locked(record)
                if record.state == "terminal":
                    return self._status_for_record_locked(record)
                record.cancel_requested = True
                self._schedule_cancel_locked(record, "cancelled")
                self._cond.notify_all()
                return self._status_for_record_locked(record)
            if self._history_store is not None:
                cold_state, cold_value = self._cold_lookup_locked(
                    safe_request_id
                )
                if cold_state == "error":
                    return self._cold_storage_status_locked(
                        safe_request_id,
                        safe_tool_id,
                        cold_value
                        if isinstance(cold_value, str)
                        else None,
                    )
                if (
                    cold_state == "ok"
                    and isinstance(
                        cold_value, ColdHistoryRecord
                    )
                    and cold_value.source == "manager"
                ):
                    return self._cold_manager_access_status_locked(
                        cold_value,
                        safe_request_id,
                        safe_tool_id,
                        authorization,
                    )
            if isinstance(authorization, TaskAuthorization):
                if self._task_grant_valid_locked(authorization):
                    return _not_found_status(
                        safe_request_id, safe_tool_id
                    )
                return _denied_status(safe_request_id, safe_tool_id)
        return self._fallback_status(
            safe_request_id, safe_tool_id, authorization
        )

    def shutdown(
        self, *, timeout_s: float | None = None
    ) -> ShutdownReceipt:
        effective_timeout = (
            self._shutdown_timeout_s if timeout_s is None else timeout_s
        )
        if not _valid_timeout(effective_timeout):
            raise ValueError(
                "timeout_s must be positive and finite within threading.TIMEOUT_MAX"
            )
        deadline = time.monotonic() + float(effective_timeout)
        canceled_queued = 0
        canceled_running = 0
        with self._cond:
            self._closing = True
            while self._pending:
                record = self._pending.popleft()
                if record.state == "queued":
                    record.cancel_requested = True
                    self._mark_terminal_locked(
                        record,
                        _tool_receipt(
                            record.request_id,
                            record.tool_id,
                            "CANCELLED",
                        ),
                        cleaned=True,
                    )
                    canceled_queued += 1
            for record in self._tasks.values():
                if record.state == "running":
                    record.cancel_requested = True
                    if not record.shutdown_canceled:
                        record.shutdown_canceled = True
                        canceled_running += 1
                    self._schedule_cancel_locked(record, "shutdown")
            self._cond.notify_all()
        self._shutdown_cancel.cancel("manager_shutdown")
        with self._cond:
            while self._active_dispatches > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(remaining)
            unfinished = self._active_dispatches
            lingering = sum(
                1
                for record in self._tasks.values()
                if (
                    (
                        record.worker_exited is not None
                        and not record.worker_exited.is_set()
                    )
                    or (
                        record.cancel_done is not None
                        and not record.cancel_done.is_set()
                    )
                    or record.state == "running"
                )
            )
        self._runtime._remove_lifecycle_listener(self._listener)
        remaining = max(0.0, deadline - time.monotonic())
        for worker in (
            list(self._workers)
            + list(self._cancel_workers)
            + [self._monitor_worker]
        ):
            if (
                worker is not threading.current_thread()
                and worker.is_alive()
                and remaining > 0
            ):
                worker.join(remaining)
                remaining = max(0.0, deadline - time.monotonic())
        complete = unfinished == 0 and lingering == 0
        code = "SHUTDOWN_COMPLETE" if complete else "SHUTDOWN_TIMEOUT"
        with self._cond:
            # Retire the scope on every return (complete or timeout): the
            # canceled token is only for waking waits during shutdown, not
            # poisoning later calls.  Timeout completeness is reported by
            # receipt status/code and unfinished/lingering counts.
            self._shutdown_scope_retired = True
        return ShutdownReceipt(
            status="ok" if complete else "timeout",
            code=code,
            message=_TASK_MESSAGES[code],
            canceled_queued=canceled_queued,
            canceled_running=canceled_running,
            unfinished_tasks=unfinished,
            lingering_workers=lingering,
        )

    def _schedule_cancel_locked(
        self, record: _TaskRecord, reason: str
    ) -> None:
        if record.cancel_done is not None:
            return
        record.cancel_done = threading.Event()
        self._cancel_jobs.append((record, reason))
        self._cond.notify_all()

    def _mark_terminal_locked(
        self,
        record: _TaskRecord,
        receipt: ToolReceipt,
        *,
        cleaned: bool,
    ) -> None:
        record.receipt = receipt
        record.state = "terminal"
        if cleaned:
            record.cleaned = True
        self._next_completion_seq += 1
        record.completed_seq = self._next_completion_seq
        if record.grant_id is not None:
            grant_state = self._grants.get(record.grant_id)
            if isinstance(grant_state, _GrantState):
                grant_state.active_tasks.discard(record)
                self._maybe_retire_grant_locked(
                    record.grant_id, grant_state
                )
        self._cond.notify_all()
        if record.cleaned:
            self._enforce_terminal_history_locked()

    def _seal_terminal_locked(self, record: _TaskRecord) -> _SealedTask:
        compact = self._runtime._retained_fingerprint_bytes(
            record.request_id, record.tool_id
        )
        sealed = _SealedTask(record, fingerprint_compact=compact)
        self._tasks[record.request_id] = sealed
        self._sealed_tasks_total += 1
        return sealed

    def _reclaim_terminal_locked(
        self, keep_terminal: int
    ) -> tuple[int, int, int, int, int, int]:
        skipped_active = sum(
            1
            for record in self._tasks.values()
            if record.state in ("queued", "running")
        )
        terminal = [
            record
            for record in self._tasks.values()
            if record.state == "terminal" and not record.reclaimed
        ]
        terminal.sort(
            key=lambda record: (
                record.completed_seq
                if record.completed_seq is not None
                else -1
            ),
            reverse=True,
        )
        keep_ids = {id(record) for record in terminal[:keep_terminal]}
        compacted = 0
        runtime_compacted = 0
        runtime_deferred = 0
        skipped_cleaning = 0
        skipped_waiter = 0
        for record in terminal:
            if id(record) in keep_ids:
                continue
            if record.waiters > 0:
                skipped_waiter += 1
                continue
            if not record.cleaned:
                skipped_cleaning += 1
                continue
            receipt = record.receipt
            if receipt is not None:
                if receipt.status in (
                    "ok",
                    "failed",
                    "timeout",
                    "cancelled",
                ):
                    summary_status = "terminal_summary"
                    summary_message = _RECLAIMED_SUMMARY_MESSAGE
                else:
                    summary_status = receipt.status
                    summary_message = receipt.message
                record.receipt = ToolReceipt(
                    request_id=receipt.request_id,
                    tool_id=receipt.tool_id,
                    status=summary_status,
                    code=receipt.code,
                    message=summary_message,
                    result=None,
                )
            receipt = None
            record.normalized_arguments = {}
            record.reclaimed = True
            compacted += 1
            outcome = self._runtime._compact_request(
                record.request_id,
                record.tool_id,
                owner_token=record.owner_token,
            )
            if outcome == "compacted":
                runtime_compacted += 1
            elif outcome == "deferred":
                runtime_deferred += 1
            if self._seal_terminal_tasks:
                self._seal_terminal_locked(record)
        return (
            compacted,
            runtime_compacted,
            runtime_deferred,
            skipped_active,
            skipped_cleaning,
            skipped_waiter,
        )

    def _enforce_terminal_history_locked(self) -> None:
        if self._max_terminal_history is not None:
            self._reclaim_terminal_locked(
                self._max_terminal_history
            )
        if self._history_store is not None:
            if (
                self._runtime._dual_domain_failure(auto_new=False)
                is None
            ):
                self._spill_terminal_history_locked(
                    self._history_keep_terminal
                )

    def _status_for_record_locked(
        self,
        record: _TaskRecord | _SealedTask,
        *,
        duplicate: bool = False,
    ) -> TaskStatus:
        if record.state == "queued":
            return TaskStatus(
                request_id=record.request_id,
                tool_id=record.tool_id,
                state="queued",
                status="queued",
                code="QUEUED",
                message=_TASK_MESSAGES["QUEUED"],
                accepted=True,
                duplicate=duplicate,
                cancel_requested=record.cancel_requested,
            )
        if record.state == "running":
            return TaskStatus(
                request_id=record.request_id,
                tool_id=record.tool_id,
                state="running",
                status="running",
                code="RUNNING",
                message=_TASK_MESSAGES["RUNNING"],
                accepted=True,
                duplicate=duplicate,
                cancel_requested=record.cancel_requested,
            )
        receipt = record.receipt
        if receipt is None:
            return TaskStatus(
                request_id=record.request_id,
                tool_id=record.tool_id,
                state="unknown",
                status="unknown",
                code="OUTCOME_UNKNOWN",
                message=_tool_receipt(
                    record.request_id, record.tool_id, "OUTCOME_UNKNOWN"
                ).message,
                accepted=True,
                duplicate=duplicate,
                cancel_requested=record.cancel_requested,
            )
        return TaskStatus(
            request_id=record.request_id,
            tool_id=record.tool_id,
            state="terminal",
            status=receipt.status,
            code=receipt.code,
            message=receipt.message,
            accepted=True,
            duplicate=duplicate,
            cancel_requested=record.cancel_requested,
            result_available=(
                receipt.status == "ok" and not record.reclaimed
            ),
            receipt=self._runtime._clone_receipt(receipt),
            reclaimed=record.reclaimed,
        )

    def _fallback_status(
        self, request_id: Any, tool_id: Any, authorization: Any
    ) -> TaskStatus:
        query = self._runtime.query_receipt(
            request_id, tool_id, authorization
        )
        cold_history = False
        if (
            self._history_store is not None
            and query.state in ("terminal", "unknown")
            and isinstance(query.request_id, str)
            and valid_request_id(query.request_id)
        ):
            with self._cond:
                state, value = self._cold_lookup_locked(
                    query.request_id
                )
            if state == "ok" and isinstance(
                value, ColdHistoryRecord
            ):
                cold_history = True
        return TaskStatus(
            request_id=query.request_id,
            tool_id=query.tool_id,
            state=query.state,
            status=query.status,
            code=query.code or "OUTCOME_UNKNOWN",
            message=query.message,
            accepted=False,
            duplicate=False,
            cancel_requested=False,
            result_available=query.result_available,
            receipt=None,
            cold_history=cold_history,
        )

    def _on_runtime_lifecycle(
        self, event: str, plugin_id: str, tool_ids: tuple[str, ...]
    ) -> None:
        if event != "plugin_stopping":
            return
        with self._cond:
            changed = False
            for record in list(self._pending):
                if record.plugin_id != plugin_id and record.tool_id not in tool_ids:
                    continue
                try:
                    self._pending.remove(record)
                except ValueError:
                    continue
                if record.state != "queued":
                    continue
                record.cancel_requested = True
                self._mark_terminal_locked(
                    record,
                    _tool_receipt(
                        record.request_id,
                        record.tool_id,
                        "PLUGIN_STOPPED",
                    ),
                    cleaned=True,
                )
                changed = True
            if changed:
                self._cond.notify_all()

    def _worker_loop(self) -> None:
        while True:
            record: _TaskRecord | None = None
            receipt: ToolReceipt | None = None
            authorization_guard: object | None = None
            task_owner: object | None = None
            reliable_context: dict[str, Any] | None = None
            with self._cond:
                self._expire_due_grants_locked()
                while not self._pending and not self._closing:
                    self._cond.wait()
                    self._expire_due_grants_locked()
                if self._closing and not self._pending:
                    return
                record = self._pending.popleft()
                if record.state != "queued":
                    continue
                self._expire_due_grants_locked()
                if record.state != "queued":
                    continue
                record.state = "running"
                worker_exited = threading.Event()
                record.worker_exited = worker_exited
                self._active_dispatches += 1
                self._cond.notify_all()
            try:
                try:
                    if record.grant_id is not None:
                        authorization_guard = _ExecutionGuardToken(
                            self,
                            record.grant_id,
                            record.required_permissions,
                        )
                    task_owner = record.owner_token
                    if (
                        self._history_store is not None
                        and self._runtime._reliable_history_enabled()
                    ):
                        managed_task = record.grant_id is not None
                        reliable_context = {
                            "ownership": (
                                "managed"
                                if managed_task
                                else "unmanaged"
                            ),
                            "manager_binding": (
                                self._manager_binding
                                if managed_task
                                else None
                            ),
                            "grant_binding": (
                                self._manager_grant_binding(
                                    record.grant_id
                                )
                                if managed_task
                                and record.grant_id is not None
                                else None
                            ),
                            "required_permissions": frozenset(
                                record.required_permissions
                            ),
                            "source": "manager",
                        }
                    receipt = self._runtime._invoke_impl(
                        ToolRequest(
                            record.request_id,
                            record.tool_id,
                            record.normalized_arguments,
                        ),
                        record.authorization,
                        timeout_s=record.timeout_s,
                        cancel_token=record.cancel_token,
                        worker_exited=worker_exited,
                        expected_generation=record.expected_generation,
                        authorization_guard=authorization_guard,
                        task_owner=task_owner,
                        task_owner_protected=record.grant_id is not None,
                        reliable_context=reliable_context,
                    )
                except Exception:
                    receipt = _tool_receipt(
                        record.request_id, record.tool_id, "TOOL_FAILED"
                    )
                with self._cond:
                    cancel_done = record.cancel_done
                    self._mark_terminal_locked(
                        record, receipt, cleaned=False
                    )
                # Drop heavy receipt references before waiting for cleanup;
                # the terminal task record is the manager-side owner.
                receipt = None
                # Keep this concurrency slot occupied until the real runtime
                # handler thread exits and any scheduled cancellation dispatch
                # has returned, even if a timeout/cancel receipt was returned.
                worker_exited.wait()
                if cancel_done is not None:
                    cancel_done.wait()
            finally:
                with self._cond:
                    record.cleaned = True
                    if record.state == "terminal":
                        self._enforce_terminal_history_locked()
                    self._active_dispatches -= 1
                    self._cond.notify_all()
                # Do not retain the last task/tokens on an idle worker.
                record = None
                receipt = None
                authorization_guard = None
                task_owner = None

    def _execution_guard_token_allows(
        self,
        grant_id: str,
        required_permissions: frozenset[str],
    ) -> bool:
        with self._cond:
            self._expire_due_grants_locked()
            if self._closing:
                return False
            state = self._grants.get(grant_id)
            if state is None or state.revoked or state.expired:
                return False
            expires_at = state.grant.expires_at
            if (
                expires_at is not None
                and float(self._clock()) >= expires_at
            ):
                self._expire_due_grants_locked()
                return False
            return state.grant.authorization.allows(
                required_permissions
            )

    def _monitor_loop(self) -> None:
        while True:
            with self._cond:
                if self._closing:
                    return
                self._expire_due_grants_locked()
                next_expiry: float | None = None
                for state in self._grants.values():
                    if state.revoked or state.expired:
                        continue
                    expires_at = state.grant.expires_at
                    if expires_at is not None and (
                        next_expiry is None
                        or expires_at < next_expiry
                    ):
                        next_expiry = expires_at
                if next_expiry is None:
                    self._cond.wait()
                    continue
                remaining = next_expiry - float(self._clock())
                if remaining <= 0:
                    self._cond.wait(0.01)
                    continue
                self._cond.wait(remaining)

    def _cancel_worker_loop(self) -> None:
        while True:
            record: _TaskRecord | None = None
            reason: str | None = None
            with self._cond:
                while not self._cancel_jobs and not self._closing:
                    self._cond.wait()
                if self._closing and not self._cancel_jobs:
                    return
                record, reason = self._cancel_jobs.popleft()
            try:
                assert record is not None and reason is not None
                record.cancel_token.cancel(reason)
            except BaseException:
                pass
            finally:
                with self._cond:
                    if (
                        record is not None
                        and record.cancel_done is not None
                    ):
                        record.cancel_done.set()
                    self._cond.notify_all()
                record = None
                reason = None
