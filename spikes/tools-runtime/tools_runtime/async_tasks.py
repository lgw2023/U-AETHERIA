"""Bounded FIFO asynchronous task management layered on ToolRuntime."""

from __future__ import annotations

import threading
import time
from collections import deque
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
from .runtime import ToolRuntime, _tool_receipt, _valid_timeout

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
        self._runtime = runtime
        self._max_concurrency = max_concurrency
        self._max_queue_size = max_queue_size
        self._shutdown_timeout_s = float(shutdown_timeout_s)
        self._cond = threading.Condition(threading.RLock())
        self._pending: deque[_TaskRecord] = deque()
        self._tasks: dict[str, _TaskRecord] = {}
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

    def submit_task(
        self,
        request: ToolRequest,
        authorization: Authorization,
        *,
        timeout_s: float | None = None,
    ) -> TaskStatus:
        with self._cond:
            if self._closing:
                return self._closing_rejection(request)
            failure, prepared = self._runtime._prepare_task_submission(
                request, authorization, timeout_s
            )
            if failure is not None or prepared is None:
                assert failure is not None
                return self._rejected_from_receipt(failure)
            existing = self._tasks.get(prepared.request_id)
            if existing is not None:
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
            )
            self._tasks[record.request_id] = record
            self._pending.append(record)
            self._cond.notify_all()
            return self._status_for_record_locked(record)

    def query_task(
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
            record = self._tasks.get(safe_request_id)
            if record is not None and record.tool_id == safe_tool_id:
                if not isinstance(
                    authorization, Authorization
                ) or not authorization.allows(record.required_permissions):
                    return _denied_status(safe_request_id, safe_tool_id)
                return self._status_for_record_locked(record)
        return self._fallback_status(
            safe_request_id, safe_tool_id, authorization
        )

    def wait_task(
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
        with self._cond:
            record = self._tasks.get(safe_request_id)
            if record is not None and record.tool_id == safe_tool_id:
                if not isinstance(
                    authorization, Authorization
                ) or not authorization.allows(record.required_permissions):
                    return _denied_status(safe_request_id, safe_tool_id)
                if record.state != "terminal":
                    if timeout_s is None:
                        while record.state != "terminal":
                            self._cond.wait()
                    else:
                        deadline = time.monotonic() + float(timeout_s)
                        while record.state != "terminal":
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                break
                            self._cond.wait(remaining)
                return self._status_for_record_locked(record)
        return self._fallback_status(
            safe_request_id, safe_tool_id, authorization
        )

    def cancel_task(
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
            record = self._tasks.get(safe_request_id)
            if record is not None and record.tool_id == safe_tool_id:
                if not isinstance(
                    authorization, Authorization
                ) or not authorization.allows(record.required_permissions):
                    return _denied_status(safe_request_id, safe_tool_id)
                if record.state == "queued":
                    try:
                        self._pending.remove(record)
                    except ValueError:
                        pass
                    record.state = "terminal"
                    record.cancel_requested = True
                    record.receipt = _tool_receipt(
                        record.request_id, record.tool_id, "CANCELLED"
                    )
                    self._cond.notify_all()
                    return self._status_for_record_locked(record)
                if record.state == "terminal":
                    return self._status_for_record_locked(record)
                record.cancel_requested = True
                self._schedule_cancel_locked(record, "cancelled")
                self._cond.notify_all()
                return self._status_for_record_locked(record)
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
                    record.state = "terminal"
                    record.cancel_requested = True
                    record.receipt = _tool_receipt(
                        record.request_id, record.tool_id, "CANCELLED"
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
        for worker in list(self._workers) + list(self._cancel_workers):
            if (
                worker is not threading.current_thread()
                and worker.is_alive()
                and remaining > 0
            ):
                worker.join(remaining)
                remaining = max(0.0, deadline - time.monotonic())
        complete = unfinished == 0 and lingering == 0
        code = "SHUTDOWN_COMPLETE" if complete else "SHUTDOWN_TIMEOUT"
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

    def _status_for_record_locked(
        self, record: _TaskRecord, *, duplicate: bool = False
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
            result_available=(receipt.status == "ok"),
            receipt=self._runtime._clone_receipt(receipt),
        )

    def _fallback_status(
        self, request_id: Any, tool_id: Any, authorization: Any
    ) -> TaskStatus:
        query = self._runtime.query_receipt(
            request_id, tool_id, authorization
        )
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
                record.state = "terminal"
                record.receipt = _tool_receipt(
                    record.request_id, record.tool_id, "PLUGIN_STOPPED"
                )
                changed = True
            if changed:
                self._cond.notify_all()

    def _worker_loop(self) -> None:
        while True:
            with self._cond:
                while not self._pending and not self._closing:
                    self._cond.wait()
                if self._closing and not self._pending:
                    return
                record = self._pending.popleft()
                if record.state != "queued":
                    continue
                record.state = "running"
                worker_exited = threading.Event()
                record.worker_exited = worker_exited
                self._active_dispatches += 1
                self._cond.notify_all()
            receipt: ToolReceipt
            try:
                try:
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
                    )
                except Exception:
                    receipt = _tool_receipt(
                        record.request_id, record.tool_id, "TOOL_FAILED"
                    )
                with self._cond:
                    record.receipt = receipt
                    record.state = "terminal"
                    cancel_done = record.cancel_done
                    self._cond.notify_all()
                # Keep this concurrency slot occupied until the real runtime
                # handler thread exits and any scheduled cancellation dispatch
                # has returned, even if a timeout/cancel receipt was returned.
                worker_exited.wait()
                if cancel_done is not None:
                    cancel_done.wait()
            finally:
                with self._cond:
                    self._active_dispatches -= 1
                    self._cond.notify_all()

    def _cancel_worker_loop(self) -> None:
        while True:
            with self._cond:
                while not self._cancel_jobs and not self._closing:
                    self._cond.wait()
                if self._closing and not self._cancel_jobs:
                    return
                record, reason = self._cancel_jobs.popleft()
            try:
                record.cancel_token.cancel(reason)
            except BaseException:
                pass
            finally:
                with self._cond:
                    if record.cancel_done is not None:
                        record.cancel_done.set()
                    self._cond.notify_all()
