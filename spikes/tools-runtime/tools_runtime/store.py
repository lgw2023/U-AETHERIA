"""Explicitly enabled SQLite store for durable request claims and summaries."""

from __future__ import annotations

import math
import os
import re
import hashlib
import stat
import json
import sqlite3
import threading
import time
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .capacity import (
    DEFAULT_PAGE_SIZE,
    MAX_BYTES_SCOPE,
    SIDECAR_BYTES_SCOPE,
    SQLITE_PREFLIGHT_PROBE_SLACK_PAGES,
    SQLITE_INSERT_SPLIT_RESERVE_PAGES,
    admission_available,
    compute_capacity,
    file_size,
    free_disk_bytes,
    is_busy_error,
    sidecar_paths,
    sidecar_sizes,
    validate_page_size,
    validate_reserve_pages,
    validate_resource_limit,
)
from .models import (
    TERMINAL_OUTCOME_CODES,
    TERMINAL_OUTCOME_STATUS,
    valid_identifier,
    valid_request_id,
)
from .domain_binding import (
    DOMAIN_BINDING_TABLE,
    DOMAIN_ROLE_HOST,
    DomainBindingRecord,
    _domain_exception_diagnostic,
    _read_metadata_row,
    _record_matches,
    validate_domain_metadata_table,
)

_FINGERPRINT_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_BUSY_TIMEOUT_S = float(threading.TIMEOUT_MAX)
_SCHEMA_VERSION = 2
_LEGACY_SCHEMA_VERSION = 1
_AUTOINDEX_NAME = "sqlite_autoindex_tool_requests_1"
_OUTCOME_CODES_SQL = ", ".join(
    f"'{code}'" for code in sorted(TERMINAL_OUTCOME_STATUS)
)
_TABLE_DDL_V1 = (
    "CREATE TABLE tool_requests ("
    "request_id TEXT PRIMARY KEY NOT NULL, "
    "tool_id TEXT NOT NULL, "
    "fingerprint TEXT NOT NULL CHECK (length(fingerprint) = 64), "
    "phase TEXT NOT NULL CHECK (phase IN ('claimed', 'terminal')), "
    "outcome_code TEXT, "
    "CHECK ((phase = 'claimed' AND outcome_code IS NULL) OR "
    f"(phase = 'terminal' AND outcome_code IN ({_OUTCOME_CODES_SQL})))"
    ")"
)
_TABLE_DDL_V2 = (
    "CREATE TABLE tool_requests ("
    "request_id TEXT PRIMARY KEY NOT NULL, "
    "tool_id TEXT NOT NULL, "
    "fingerprint TEXT NOT NULL CHECK (length(fingerprint) = 64), "
    "phase TEXT NOT NULL CHECK (phase IN ('claimed', 'terminal')), "
    "outcome_code TEXT, "
    "ownership TEXT CHECK (ownership IS NULL OR "
    "ownership IN ('unmanaged','managed')), "
    "CHECK ((phase = 'claimed' AND outcome_code IS NULL) OR "
    f"(phase = 'terminal' AND outcome_code IN ({_OUTCOME_CODES_SQL})))"
    ")"
)
_TABLE_DDL = _TABLE_DDL_V2
_OWNERSHIP_VALUES = frozenset({"unmanaged", "managed"})
_UNSET = object()
_DOMAIN_READ_DIAGNOSTIC: ContextVar[dict[str, Any] | None] = ContextVar(
    "tools_runtime_domain_read_diagnostic", default=None
)
_STORE_WAIT_CANCELLATION: ContextVar[tuple[Any, ...]] = ContextVar(
    "tools_runtime_store_wait_cancellation", default=()
)


def _wait_cancellation_scope(token: Any):
    """Context manager adding a CancellationToken-like scope to store waits.

    Store gate waiters register token callbacks so cancellation wakes them
    immediately (no polling, retry or storage timeout).  Tokens are
    expected to expose ``is_cancelled`` and optionally
    ``add_callback``/``remove_callback`` like ``CancellationToken``.
    """
    if token is None:
        return _NullWaitCancellationScope()
    tokens = tuple(token) if isinstance(token, (tuple, list)) else (token,)
    return _WaitCancellationScope(tokens)


class _NullWaitCancellationScope:
    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None


class _WaitCancellationScope:
    __slots__ = ("_tokens", "_reset")

    def __init__(self, tokens: tuple[Any, ...]) -> None:
        self._tokens = tokens
        self._reset: Any = None

    def __enter__(self) -> None:
        previous = _STORE_WAIT_CANCELLATION.get()
        self._reset = _STORE_WAIT_CANCELLATION.set(
            previous + self._tokens
        )
        return None

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._reset is not None:
            _STORE_WAIT_CANCELLATION.reset(self._reset)
            self._reset = None
        return None


def _wait_token_cancelled(token: Any) -> bool:
    if token is None:
        return False
    value = getattr(token, "is_cancelled", None)
    if callable(value):
        value = value()
    if bool(value):
        return True
    is_set = getattr(token, "is_set", None)
    if callable(is_set):
        try:
            return bool(is_set())
        except Exception:
            return False
    return False


def _wait_token_reason(token: Any) -> str:
    reason = getattr(token, "reason", None)
    if isinstance(reason, str) and reason:
        return reason[:80]
    return "cancelled"


def _domain_read_diag_note(
    stage: str | None = None,
    *,
    exc: BaseException | None = None,
    reason: str | None = None,
    **extra: Any,
) -> None:
    diagnostic = _DOMAIN_READ_DIAGNOSTIC.get()
    if not isinstance(diagnostic, dict):
        return
    if stage is not None:
        diagnostic["store_stage"] = stage
    if reason is not None:
        diagnostic["store_reason"] = reason
    if exc is not None:
        for key, value in _domain_exception_diagnostic(exc).items():
            diagnostic.setdefault(key, value)
    for key, value in extra.items():
        if isinstance(value, (int, bool, str)) or value is None:
            diagnostic.setdefault(key, value)


class StoreError(Exception):
    """Base class for receipt storage failures safe to surface by code."""

    code = "STORAGE_UNAVAILABLE"

    def __init__(self, message: str = "receipt storage error") -> None:
        super().__init__(message)


class StoreUnavailableError(StoreError):
    code = "STORAGE_UNAVAILABLE"


class StoreUntrustedError(StoreError):
    code = "STORE_UNTRUSTED"


class StoreCapacityError(StoreError):
    code = "STORAGE_CAPACITY"


class StoreWaitCancelled(StoreUnavailableError):
    """A store gate wait was woken by an explicit cancellation/close scope.

    Nothing was read or written by this operation; callers fail closed with
    STORAGE_UNAVAILABLE and never retry automatically.
    """

    wait_cancelled = True

    def __init__(self, reason: str = "cancelled") -> None:
        safe_reason = (
            reason[:80] if isinstance(reason, str) and reason else "cancelled"
        )
        super().__init__("store wait cancelled")
        self.reason = safe_reason


_FAIRNESS_SAMPLE_LIMIT = 16
_FAIRNESS_VIOLATION_SAMPLE_LIMIT = 8


class _GateWaiter:
    __slots__ = (
        "kind",
        "thread_id",
        "enqueued_at",
        "enqueue_seq",
        "granted",
        "granted_wait_ms",
        "cancelled",
        "cancel_reason",
        "acquired",
        "counted_cancel",
        "event",
    )

    def __init__(
        self, kind: str, thread_id: int, event: threading.Event
    ) -> None:
        self.kind = kind
        self.thread_id = thread_id
        self.enqueued_at = 0.0
        self.enqueue_seq = 0
        self.granted = False
        self.granted_wait_ms = 0.0
        self.cancelled = False
        self.cancel_reason = ""
        self.acquired = False
        self.counted_cancel = False
        self.event = event


class _FairGateLease:
    __slots__ = ("_gate", "_kind", "_released")

    def __init__(self, gate: "_FairRWGate", kind: str) -> None:
        self._gate = gate
        self._kind = kind
        self._released = False

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        self._gate._release(self._kind)


class _FairRWGate:
    """Bounded-reader, writer-exclusive FIFO fair gate with cancellation.

    Waiters are granted strictly in FIFO batches: consecutive readers at the
    queue head share up to ``max_readers`` slots; a writer is exclusive and
    never overtakes a queued reader, while new readers never barge ahead of
    a queued writer.  Every wait can be woken by cancellation tokens bound
    through ``_wait_cancellation_scope`` or by ``abort_waiters`` (store
    close).  No storage wait timeout or retry is introduced.
    """

    def __init__(self, max_readers: int = 4) -> None:
        if isinstance(max_readers, bool) or not isinstance(max_readers, int):
            raise ValueError("max_readers must be a positive integer")
        if not 1 <= max_readers <= 64:
            raise ValueError("max_readers must be between 1 and 64")
        self._max_readers = max_readers
        self._cond = threading.Condition(threading.RLock())
        self._queue: deque[_GateWaiter] = deque()
        self._active_readers = 0
        self._writer_active = False
        self._writer_thread: int | None = None
        self._writer_depth = 0
        self._queued_readers = 0
        self._queued_writers = 0
        self._stats_readers_acquired = 0
        self._stats_writers_acquired = 0
        self._stats_reentrant_reads = 0
        self._stats_reentrant_writes = 0
        self._stats_canceled_waiters = 0
        self._stats_aborted_waiters = 0
        self._stats_max_queued = 0
        self._stats_max_concurrent_readers = 0
        self._stats_max_read_wait_s = 0.0
        self._stats_max_write_wait_s = 0.0
        self._stats_total_read_wait_s = 0.0
        self._stats_total_write_wait_s = 0.0
        self._stats_max_writer_depth = 0
        self._stats_read_batches = 0
        self._stats_write_batches = 0
        self._stats_queued_grants = 0
        self._stats_fairness_checked_grants = 0
        self._stats_fairness_violations = 0
        self._next_enqueue_seq = 0
        self._grant_order_samples: deque[dict[str, Any]] = deque(
            maxlen=_FAIRNESS_SAMPLE_LIMIT
        )
        self._fairness_violation_samples: deque[dict[str, Any]] = deque(
            maxlen=_FAIRNESS_VIOLATION_SAMPLE_LIMIT
        )

    def _new_waiter_event(self) -> threading.Event:
        """Create the per-waiter wake event (overridable in tests)."""
        return threading.Event()

    def _queue_size_locked(self) -> int:
        return self._queued_readers + self._queued_writers

    def _enqueue_locked(self, waiter: _GateWaiter) -> None:
        self._next_enqueue_seq += 1
        waiter.enqueue_seq = self._next_enqueue_seq
        waiter.enqueued_at = time.monotonic()
        self._queue.append(waiter)
        if waiter.kind == "read":
            self._queued_readers += 1
        else:
            self._queued_writers += 1
        size = self._queue_size_locked()
        if size > self._stats_max_queued:
            self._stats_max_queued = size

    def _pop_front_locked(self) -> _GateWaiter:
        waiter = self._queue.popleft()
        if waiter.kind == "read":
            self._queued_readers -= 1
        else:
            self._queued_writers -= 1
        return waiter

    def _remove_waiter_locked(self, waiter: _GateWaiter) -> bool:
        try:
            self._queue.remove(waiter)
        except ValueError:
            return False
        if waiter.kind == "read":
            self._queued_readers -= 1
        else:
            self._queued_writers -= 1
        return True

    def _grant_locked(self, waiter: _GateWaiter) -> float:
        waiter.granted = True
        waiter.event.set()
        now = time.monotonic()
        waited = max(0.0, now - waiter.enqueued_at)
        waiter.granted_wait_ms = round(waited * 1000.0, 4)
        if waiter.kind == "read":
            self._active_readers += 1
            self._stats_readers_acquired += 1
            self._stats_total_read_wait_s += waited
            if waited > self._stats_max_read_wait_s:
                self._stats_max_read_wait_s = waited
            if self._active_readers > self._stats_max_concurrent_readers:
                self._stats_max_concurrent_readers = (
                    self._active_readers
                )
        else:
            self._writer_active = True
            self._writer_thread = waiter.thread_id
            self._writer_depth = 1
            self._stats_writers_acquired += 1
            self._stats_total_write_wait_s += waited
            if waited > self._stats_max_write_wait_s:
                self._stats_max_write_wait_s = waited
        return waited

    def _grant_queued_locked(
        self,
        waiter: _GateWaiter,
        pending_before: list[_GateWaiter],
    ) -> None:
        """Grant one queued waiter after real ticket-order verification.

        The pending snapshot is taken before popping the queue.  Every
        non-canceled waiter in that snapshot has an enqueue ticket; strict
        FIFO requires the granted waiter's ticket to equal the minimum
        pending ticket.  A mismatch increments a real violation counter and
        records a bounded diagnostic sample (tests can corrupt the pop order
        to verify detection).
        """
        valid = [w for w in pending_before if not w.cancelled]
        expected = min((w.enqueue_seq for w in valid), default=waiter.enqueue_seq)
        self._stats_fairness_checked_grants += 1
        if waiter.enqueue_seq != expected:
            self._stats_fairness_violations += 1
            self._fairness_violation_samples.append(
                {
                    "kind": waiter.kind,
                    "granted_ticket": waiter.enqueue_seq,
                    "expected_min_ticket": expected,
                    "pending_non_canceled": len(valid),
                    "queue_tickets": [
                        w.enqueue_seq
                        for w in list(self._queue)[:8]
                    ],
                }
            )
        self._grant_locked(waiter)
        self._stats_queued_grants += 1
        self._grant_order_samples.append(
            {
                "ticket": waiter.enqueue_seq,
                "kind": waiter.kind,
                "wait_ms": waiter.granted_wait_ms,
                "pending_non_canceled_before": len(valid),
                "order_ok": waiter.enqueue_seq == expected,
            }
        )

    def _dispatch_locked(self) -> None:
        if self._writer_active:
            return
        while self._queue and self._queue[0].cancelled:
            self._pop_front_locked()
        if self._active_readers > 0:
            granted = False
            while (
                self._queue
                and self._queue[0].kind == "read"
                and self._active_readers < self._max_readers
            ):
                pending_before = list(self._queue)
                waiter = self._pop_front_locked()
                if waiter.cancelled:
                    continue
                self._grant_queued_locked(waiter, pending_before)
                granted = True
            if granted:
                self._stats_read_batches += 1
            return
        while self._queue:
            while self._queue and self._queue[0].cancelled:
                self._pop_front_locked()
            if not self._queue:
                break
            if self._queue[0].kind == "write":
                pending_before = list(self._queue)
                waiter = self._pop_front_locked()
                if waiter.cancelled:
                    continue
                self._grant_queued_locked(waiter, pending_before)
                self._stats_write_batches += 1
                break
            granted = False
            while (
                self._queue
                and self._queue[0].kind == "read"
                and self._active_readers < self._max_readers
            ):
                pending_before = list(self._queue)
                waiter = self._pop_front_locked()
                if waiter.cancelled:
                    continue
                self._grant_queued_locked(waiter, pending_before)
                granted = True
            if granted:
                self._stats_read_batches += 1
            break

    def _cancel_waiter(
        self, waiter: _GateWaiter, reason: str
    ) -> None:
        with self._cond:
            if waiter.acquired:
                return
            if not waiter.cancelled:
                waiter.cancelled = True
                waiter.cancel_reason = reason
            removed = self._remove_waiter_locked(waiter)
            waiter.event.set()
            if removed:
                # Removing a queued head (especially a writer ahead of
                # readers with spare reader capacity) can make another
                # waiter immediately eligible; dispatch without waiting for
                # the current holder to release.
                self._dispatch_locked()

    def _undo_grant_counts_locked(self, kind: str, thread_id: int) -> None:
        if kind == "read":
            if self._active_readers > 0:
                self._active_readers -= 1
        else:
            if (
                self._writer_active
                and self._writer_thread == thread_id
            ):
                self._writer_active = False
                self._writer_thread = None
                self._writer_depth = 0
        self._dispatch_locked()

    def _abandon_waiter(self, waiter: _GateWaiter) -> None:
        """Remove/release an un-delivered waiter on unexpected BaseException.

        Covers interrupted Event.wait(), cancellation racing grant, and
        exceptions after acquisition counts were updated but before a lease
        reached the caller.  Queued entries are removed, granted counts are
        rolled back, cancellation diagnostics are counted once, and dispatch
        continues for other waiters so a thread-local interrupt cannot leak
        the queue or leave the gate stuck.
        """
        with self._cond:
            was_granted = waiter.granted
            was_acquired = waiter.acquired
            removed = self._remove_waiter_locked(waiter)
            if not was_granted and not was_acquired and not removed:
                return
            waiter.granted = False
            waiter.acquired = False
            if not waiter.cancelled:
                waiter.cancelled = True
                waiter.cancel_reason = "wait_interrupted"
            if not waiter.counted_cancel:
                waiter.counted_cancel = True
                self._stats_canceled_waiters += 1
            if was_granted or was_acquired:
                self._undo_grant_counts_locked(
                    waiter.kind, waiter.thread_id
                )
            elif removed:
                self._dispatch_locked()

    def _check_initial_cancel(
        self, tokens: tuple[Any, ...]
    ) -> None:
        for token in tokens:
            if _wait_token_cancelled(token):
                raise StoreWaitCancelled(_wait_token_reason(token))

    def _acquire(self, kind: str) -> _FairGateLease:
        tokens = _STORE_WAIT_CANCELLATION.get()
        self._check_initial_cancel(tokens)
        thread_id = threading.get_ident()
        waiter = _GateWaiter(
            kind, thread_id, self._new_waiter_event()
        )
        registered: list[tuple[Any, Any]] = []
        lease: _FairGateLease | None = None
        delivered = False
        try:
            with self._cond:
                if kind == "write":
                    if (
                        self._writer_active
                        and self._writer_thread == thread_id
                    ):
                        try:
                            self._writer_depth += 1
                            self._stats_reentrant_writes += 1
                            if (
                                self._writer_depth
                                > self._stats_max_writer_depth
                            ):
                                self._stats_max_writer_depth = (
                                    self._writer_depth
                                )
                            lease = _FairGateLease(
                                self, "write_reentrant"
                            )
                            delivered = True
                            return lease
                        except BaseException:
                            if not delivered:
                                if self._writer_depth > 1:
                                    self._writer_depth -= 1
                                lease = None
                            raise
                else:
                    if (
                        self._writer_active
                        and self._writer_thread == thread_id
                    ):
                        self._stats_reentrant_reads += 1
                        lease = _FairGateLease(self, "read_reentrant")
                        delivered = True
                        return lease
                # Fast path only when queue empty and capacity free.
                if (
                    not self._writer_active
                    and not self._queue
                    and (
                        (kind == "read" and self._active_readers < self._max_readers)
                        or (kind == "write" and self._active_readers == 0)
                    )
                ):
                    try:
                        if kind == "read":
                            self._active_readers += 1
                            self._stats_readers_acquired += 1
                            self._stats_read_batches += 1
                            if (
                                self._active_readers
                                > self._stats_max_concurrent_readers
                            ):
                                self._stats_max_concurrent_readers = (
                                    self._active_readers
                                )
                        else:
                            self._writer_active = True
                            self._writer_thread = thread_id
                            self._writer_depth = 1
                            self._stats_writers_acquired += 1
                            self._stats_write_batches += 1
                        lease = _FairGateLease(self, kind)
                        delivered = True
                        return lease
                    except BaseException:
                        if not delivered:
                            self._undo_grant_counts_locked(
                                kind, thread_id
                            )
                            lease = None
                        raise
                for token in tokens:
                    add_callback = getattr(token, "add_callback", None)
                    if callable(add_callback):
                        callback = (
                            lambda token=token: self._cancel_waiter(
                                waiter, _wait_token_reason(token)
                            )
                        )
                        try:
                            add_callback(callback)
                            registered.append((token, callback))
                        except Exception:
                            pass
                    if _wait_token_cancelled(token):
                        waiter.cancelled = True
                        waiter.cancel_reason = _wait_token_reason(token)
                if waiter.cancelled:
                    reason = waiter.cancel_reason or "cancelled"
                    waiter.counted_cancel = True
                    self._stats_canceled_waiters += 1
                    if reason == "store_close":
                        self._stats_aborted_waiters += 1
                    raise StoreWaitCancelled(reason)
                self._enqueue_locked(waiter)
                self._dispatch_locked()
            while True:
                if not waiter.granted and not waiter.cancelled:
                    waiter.event.wait()
                with self._cond:
                    cancelled = waiter.cancelled
                    reason = waiter.cancel_reason or "cancelled"
                    if not cancelled:
                        for token in tokens:
                            if _wait_token_cancelled(token):
                                cancelled = True
                                reason = _wait_token_reason(token)
                                break
                    if cancelled:
                        waiter.cancelled = True
                        waiter.cancel_reason = reason
                        was_granted = waiter.granted
                        waiter.granted = False
                        removed = self._remove_waiter_locked(waiter)
                        if was_granted:
                            self._undo_grant_counts_locked(
                                kind, thread_id
                            )
                        elif removed:
                            self._dispatch_locked()
                        if not waiter.counted_cancel:
                            waiter.counted_cancel = True
                            self._stats_canceled_waiters += 1
                            if reason == "store_close":
                                self._stats_aborted_waiters += 1
                        raise StoreWaitCancelled(reason)
                    if waiter.granted:
                        waiter.acquired = True
                        lease = _FairGateLease(self, kind)
                        delivered = True
                        return lease
        except BaseException:
            if not delivered:
                if lease is not None:
                    lease.release()
                else:
                    self._abandon_waiter(waiter)
            raise
        finally:
            for token, callback in registered:
                remove_callback = getattr(
                    token, "remove_callback", None
                )
                if callable(remove_callback):
                    try:
                        remove_callback(callback)
                    except Exception:
                        pass

    @contextmanager
    def read(self):
        lease = self._acquire("read")
        try:
            yield lease
        finally:
            lease.release()

    @contextmanager
    def write(self):
        lease = self._acquire("write")
        try:
            yield lease
        finally:
            lease.release()

    def _release(self, kind: str) -> None:
        with self._cond:
            if kind == "read_reentrant":
                return
            if kind == "write_reentrant":
                if self._writer_depth > 0:
                    self._writer_depth -= 1
                if self._writer_depth > 0:
                    return
                self._writer_active = False
                self._writer_thread = None
                self._dispatch_locked()
                return
            if kind == "read":
                if self._active_readers > 0:
                    self._active_readers -= 1
                self._dispatch_locked()
                return
            if self._writer_active:
                self._writer_active = False
                self._writer_thread = None
                self._writer_depth = 0
            self._dispatch_locked()

    def abort_waiters(self, reason: str = "store_close") -> int:
        safe_reason = (
            reason[:80] if isinstance(reason, str) and reason else "store_close"
        )
        aborted = 0
        with self._cond:
            for waiter in list(self._queue):
                if waiter.cancelled:
                    continue
                waiter.cancelled = True
                waiter.cancel_reason = safe_reason
                if not waiter.counted_cancel:
                    waiter.counted_cancel = True
                    self._stats_canceled_waiters += 1
                    self._stats_aborted_waiters += 1
                waiter.event.set()
                aborted += 1
            self._queue.clear()
            self._queued_readers = 0
            self._queued_writers = 0
        return aborted

    def stats(self) -> dict[str, Any]:
        with self._cond:
            return {
                "max_readers": self._max_readers,
                "active_readers": self._active_readers,
                "writer_active": self._writer_active,
                "queued": self._queue_size_locked(),
                "queued_readers": self._queued_readers,
                "queued_writers": self._queued_writers,
                "max_queued": self._stats_max_queued,
                "readers_acquired": self._stats_readers_acquired,
                "writers_acquired": self._stats_writers_acquired,
                "reentrant_reads": self._stats_reentrant_reads,
                "reentrant_writes": self._stats_reentrant_writes,
                "max_writer_depth": self._stats_max_writer_depth,
                "max_concurrent_readers": self._stats_max_concurrent_readers,
                "read_batches": self._stats_read_batches,
                "write_batches": self._stats_write_batches,
                "max_read_wait_ms": round(
                    self._stats_max_read_wait_s * 1000.0, 4
                ),
                "max_write_wait_ms": round(
                    self._stats_max_write_wait_s * 1000.0, 4
                ),
                "mean_read_wait_ms": round(
                    (
                        self._stats_total_read_wait_s
                        / self._stats_readers_acquired
                        * 1000.0
                    )
                    if self._stats_readers_acquired
                    else 0.0,
                    4,
                ),
                "mean_write_wait_ms": round(
                    (
                        self._stats_total_write_wait_s
                        / self._stats_writers_acquired
                        * 1000.0
                    )
                    if self._stats_writers_acquired
                    else 0.0,
                    4,
                ),
                "canceled_waiters": self._stats_canceled_waiters,
                "aborted_waiters": self._stats_aborted_waiters,
                "queued_grants": self._stats_queued_grants,
                "fairness_checked_grants": (
                    self._stats_fairness_checked_grants
                ),
                "fairness_violations": self._stats_fairness_violations,
                "fairness_mode": "fifo_min_ticket_checked",
                "fairness_scope": (
                    "queued grants verify granted enqueue ticket equals the "
                    "minimum non-canceled pending ticket in the pre-pop "
                    "snapshot; fast path only when queue empty; samples are "
                    "bounded last-16 verified queued grants; no wait timeout"
                ),
                "fairness_sample_limit": _FAIRNESS_SAMPLE_LIMIT,
                "fairness_violation_sample_limit": (
                    _FAIRNESS_VIOLATION_SAMPLE_LIMIT
                ),
                "grant_order_samples": [
                    dict(item) for item in self._grant_order_samples
                ],
                "fairness_violation_samples": [
                    dict(item)
                    for item in self._fairness_violation_samples
                ],
                "next_enqueue_seq": self._next_enqueue_seq,
                "wait_timeout_s": None,
            }


@dataclass(frozen=True)
class ClaimResult:
    kind: str
    outcome_code: str | None = None
    ownership: str | None = None


@dataclass(frozen=True)
class LookupResult:
    kind: str
    outcome_code: str | None = None
    ownership: str | None = None


@dataclass(frozen=True)
class StoredInvocation:
    """Read-only identity/fingerprint/phase projection for one request id."""

    tool_id: str | None
    fingerprint: str | None
    phase: str | None
    outcome_code: str | None = None
    ownership: str = "unmanaged"


@dataclass(frozen=True)
class _HostConsistencyRow:
    tool_id: str | None
    fingerprint: str | None
    phase: str | None
    outcome_code: str | None
    ownership: str


def _map_sqlite_error(exc: BaseException) -> StoreError:
    if isinstance(exc, sqlite3.OperationalError):
        if "full" in str(exc).lower():
            return StoreCapacityError()
        return StoreUnavailableError()
    if isinstance(exc, sqlite3.DatabaseError):
        return StoreUntrustedError()
    return StoreUnavailableError()


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def _readonly_sqlite_uri(
    path: str, *, immutable_wal: bool = False
) -> str:
    """Build a strict read-only SQLite URI.

    Ordinary rollback-journal databases use ``mode=ro``.  For live writable
    store handles that also open read-only connections, WAL reads must see
    committed WAL changes, so plain ``mode=ro`` is used.  Only a dedicated
    one-shot read-only preview handle (``immutable_wal=True``) uses
    ``mode=ro&immutable=1`` for a clean WAL database (no pending non-empty
    ``-wal`` file), avoiding creation/touching of ``-wal``/``-shm`` sidecars
    during maintenance-window preview.  If a non-empty WAL exists in that
    mode, read-only preview without side effects cannot prove a consistent
    view, so it fails closed until the writer checkpoints/quiesces.
    """
    abs_path = os.path.abspath(path)
    try:
        with open(abs_path, "rb") as handle:
            header = handle.read(20)
    except OSError:
        raise StoreUnavailableError() from None
    uri = Path(abs_path).as_uri() + "?mode=ro"
    is_wal = len(header) >= 20 and (
        header[18] == 2 or header[19] == 2
    )
    if is_wal and immutable_wal:
        wal_path = abs_path + "-wal"
        try:
            wal_info = os.stat(wal_path)
        except OSError:
            wal_info = None
        if wal_info is not None and wal_info.st_size > 0:
            raise StoreUnavailableError()
        uri += "&immutable=1"
    return uri


class SqliteStore:
    """Dedicated local SQLite database for durable request idempotency rows.

    The store executes short transactions only; it never holds a database
    connection or lock while a tool handler runs. It stores no arguments,
    result bodies, authorization grants, exceptions, or keys.
    """

    def __init__(
        self,
        path: str | os.PathLike[str],
        *,
        busy_timeout_s: float = 5.0,
        page_size: int | None = None,
        max_bytes: int | None = None,
        max_pages: int | None = None,
        journal_reserve_pages: int = 8,
        insert_headroom_pages: int = 2,
        max_domain_read_connections: int = 4,
    ) -> None:
        if isinstance(max_domain_read_connections, bool) or not isinstance(
            max_domain_read_connections, int
        ):
            raise ValueError(
                "max_domain_read_connections must be a positive integer"
            )
        if not 1 <= max_domain_read_connections <= 16:
            raise ValueError(
                "max_domain_read_connections must be between 1 and 16"
            )
        try:
            raw_path = os.fspath(path)
        except TypeError:
            raise ValueError("path must be a filesystem path") from None
        if (
            not isinstance(raw_path, str)
            or not raw_path.strip()
            or "\x00" in raw_path
            or raw_path.strip().lower() == ":memory:"
            or raw_path.strip().lower().startswith("file:")
        ):
            raise ValueError("path must be a dedicated SQLite filesystem path")
        if isinstance(busy_timeout_s, bool) or not isinstance(
            busy_timeout_s, (int, float)
        ):
            raise ValueError("busy_timeout_s must be positive and finite")
        if isinstance(busy_timeout_s, float) and not math.isfinite(busy_timeout_s):
            raise ValueError("busy_timeout_s must be positive and finite")
        if not 0 < busy_timeout_s <= _MAX_BUSY_TIMEOUT_S:
            raise ValueError("busy_timeout_s must be positive and finite")
        page_size = validate_page_size(page_size)
        max_bytes = validate_resource_limit(max_bytes, "max_bytes")
        max_pages = validate_resource_limit(max_pages, "max_pages")
        journal_reserve_pages = validate_reserve_pages(
            journal_reserve_pages
        )
        insert_headroom_pages = validate_reserve_pages(
            insert_headroom_pages, "insert_headroom_pages"
        )
        self._path = os.path.abspath(raw_path)
        self._read_only_handle = False
        self._busy_timeout_s = float(busy_timeout_s)
        self._busy_timeout_ms = min(
            int(self._busy_timeout_s * 1000), 2_147_483_647
        )
        self._page_size_configured = page_size
        self._max_bytes = max_bytes
        self._max_pages = max_pages
        self._journal_reserve_pages = journal_reserve_pages
        self._insert_headroom_pages = insert_headroom_pages
        self._capacity_configured = (
            max_bytes is not None or max_pages is not None
        )
        self._capacity_cache: dict[str, Any] | None = None
        self._capacity_lock = threading.RLock()
        self._domain_read_lock = threading.RLock()
        self._domain_read_pool_size = max_domain_read_connections
        self._domain_gate = _FairRWGate(
            max_readers=max_domain_read_connections
        )
        self._domain_read_slots: list[dict[str, Any]] = [
            {
                "conn": None,
                "pid": None,
                "identity": None,
                "data_version": None,
                "in_use": False,
                "generation": 0,
                "close_on_release": False,
            }
            for _ in range(max_domain_read_connections)
        ]
        self._domain_read_generation = 0
        self._domain_read_invalidations = 0
        self._domain_read_connections_created = 0
        self._domain_read_connections_closed = 0
        self._capacity_rejections = 0
        self._capacity_recoveries = 0
        self._last_error_code: str | None = None

    @classmethod
    def open_existing_readonly(
        cls,
        path: str | os.PathLike[str],
        *,
        busy_timeout_s: float = 5.0,
    ) -> "SqliteStore":
        """Open a strictly read-only handle for an existing host store.

        The constructor itself never touches SQLite.  This method validates
        that the target is an existing non-empty regular file and marks the
        handle read-only so it can serve maintenance previews (mode=ro, with
        immutable WAL reads for a clean WAL database) without creating
        sidecars or migrating schema; write methods fail closed.
        """
        obj = cls(path, busy_timeout_s=busy_timeout_s)
        try:
            info = os.stat(obj._path)
        except OSError:
            raise StoreUnavailableError() from None
        if not stat.S_ISREG(info.st_mode):
            raise StoreUnavailableError()
        if info.st_size == 0:
            raise StoreUntrustedError()
        obj._read_only_handle = True
        return obj

    @property
    def path(self) -> str:
        return self._path

    @property
    def capacity_configured(self) -> bool:
        return self._capacity_configured

    def record_capacity_rejection(self) -> None:
        with self._capacity_lock:
            self._capacity_rejections += 1

    def _note_capacity_health(self, code: str | None) -> None:
        if code in ("STORE_UNTRUSTED", "STORAGE_UNAVAILABLE"):
            self._last_error_code = code
        elif code is None:
            self._last_error_code = None

    @staticmethod
    def _validate_expected_host_domain_locked(
        conn: sqlite3.Connection,
        expected_domain: DomainBindingRecord,
    ) -> None:
        if not isinstance(expected_domain, DomainBindingRecord):
            raise StoreUntrustedError()
        if (
            expected_domain.role != DOMAIN_ROLE_HOST
            or expected_domain.state != "active"
        ):
            raise StoreUntrustedError()
        current = _read_metadata_row(conn, DOMAIN_ROLE_HOST)
        if (
            current is None
            or current.state != "active"
            or not _record_matches(current, expected_domain)
        ):
            raise StoreUntrustedError()

    def _claim_rows_in_transaction(
        self,
        conn: sqlite3.Connection,
        request_id: str,
        tool_id: str,
        fingerprint: str,
        ownership: str,
    ) -> ClaimResult:
        row = conn.execute(
            "SELECT tool_id, fingerprint, phase, outcome_code, "
            "ownership "
            "FROM tool_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if row is None:
            if self._capacity_configured and not (
                self._admission_available(conn)
            ):
                with self._capacity_lock:
                    self._capacity_rejections += 1
                raise StoreCapacityError()
            conn.execute(
                "INSERT INTO tool_requests "
                "(request_id, tool_id, fingerprint, phase, "
                "outcome_code, ownership) "
                "VALUES (?, ?, ?, 'claimed', NULL, ?)",
                (
                    request_id,
                    tool_id,
                    fingerprint,
                    ownership,
                ),
            )
            conn.execute("COMMIT")
            return ClaimResult("claimed", ownership=ownership)
        self._validate_row(*row)
        (
            row_tool_id,
            row_fingerprint,
            phase,
            outcome_code,
            row_ownership,
        ) = row
        existing = (
            row_ownership
            if row_ownership in _OWNERSHIP_VALUES
            else "legacy"
        )
        conn.execute("ROLLBACK")
        if existing == "managed":
            return ClaimResult(
                "protected", ownership="managed"
            )
        if existing == "legacy":
            return ClaimResult(
                "legacy", ownership="legacy"
            )
        if ownership == "managed":
            return ClaimResult(
                "conflict", ownership="unmanaged"
            )
        if row_tool_id != tool_id or row_fingerprint != fingerprint:
            return ClaimResult(
                "conflict", ownership="unmanaged"
            )
        if phase == "terminal":
            return ClaimResult(
                "terminal",
                str(outcome_code),
                ownership="unmanaged",
            )
        return ClaimResult(
            "unknown", ownership="unmanaged"
        )

    def _finish_terminal_rows_in_transaction(
        self,
        conn: sqlite3.Connection,
        request_id: str,
        tool_id: str,
        fingerprint: str,
        outcome_code: str,
        expected_ownership: str,
        expected_domain: DomainBindingRecord | None,
    ) -> None:
        if self._schema_state(conn) != "valid":
            raise StoreUntrustedError()
        if expected_domain is not None:
            self._validate_expected_host_domain_locked(
                conn, expected_domain
            )
        row = conn.execute(
            "SELECT tool_id, fingerprint, phase, outcome_code, "
            "ownership "
            "FROM tool_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if row is None:
            raise StoreUntrustedError()
        self._validate_row(*row)
        (
            row_tool_id,
            row_fingerprint,
            phase,
            _,
            row_ownership,
        ) = row
        if (
            row_tool_id != tool_id
            or row_fingerprint != fingerprint
            or phase != "claimed"
            or row_ownership != expected_ownership
        ):
            raise StoreUntrustedError()
        cursor = conn.execute(
            "UPDATE tool_requests "
            "SET phase = 'terminal', outcome_code = ? "
            "WHERE request_id = ? AND tool_id = ? "
            "AND fingerprint = ? AND phase = 'claimed' "
            "AND ownership = ?",
            (
                outcome_code,
                request_id,
                tool_id,
                fingerprint,
                expected_ownership,
            ),
        )
        if cursor.rowcount != 1:
            raise StoreUntrustedError()
        conn.execute("COMMIT")

    def claim(
        self,
        request_id: str,
        tool_id: str,
        fingerprint: str,
        *,
        ownership: str = "unmanaged",
        expected_domain: DomainBindingRecord | None = None,
    ) -> ClaimResult:
        # Same-process host write transactions and cached domain-validation
        # reads are serialized in-process by the fair domain I/O gate: the
        # read connections and writer connections use independent SQLite
        # handles/busy timeouts, and a slow synchronous=FULL commit can
        # exceed the reader's busy timeout.  External-process contention
        # still uses SQLite busy_timeout and fail-closed behavior unchanged.
        with self._domain_gate.write():
            return self._claim_impl(
                request_id,
                tool_id,
                fingerprint,
                ownership=ownership,
                expected_domain=expected_domain,
            )

    def _claim_impl(
        self,
        request_id: str,
        tool_id: str,
        fingerprint: str,
        *,
        ownership: str = "unmanaged",
        expected_domain: DomainBindingRecord | None = None,
    ) -> ClaimResult:
        self._validate_key_inputs(request_id, tool_id, fingerprint)
        if ownership not in _OWNERSHIP_VALUES:
            raise ValueError("ownership must be 'unmanaged' or 'managed'")
        try:
            if expected_domain is not None:
                conn = self._connect(existing_only=True)
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        state = self._schema_state(conn)
                        if state not in ("v1", "valid"):
                            raise StoreUntrustedError()
                        self._validate_expected_host_domain_locked(
                            conn, expected_domain
                        )
                        if state == "v1":
                            conn.execute(
                                "ALTER TABLE tool_requests ADD COLUMN "
                                "ownership TEXT CHECK (ownership IS NULL "
                                "OR ownership IN "
                                "('unmanaged','managed'))"
                            )
                            conn.execute(
                                f"PRAGMA user_version = {_SCHEMA_VERSION}"
                            )
                            if self._schema_state(conn) != "valid":
                                raise StoreUntrustedError()
                        return self._claim_rows_in_transaction(
                            conn,
                            request_id,
                            tool_id,
                            fingerprint,
                            ownership,
                        )
                    except StoreError:
                        self._rollback(conn)
                        raise
                    except (sqlite3.Error, OSError) as exc:
                        self._rollback(conn)
                        raise _map_sqlite_error(exc) from None
                finally:
                    conn.close()
            conn = self._connect()
            try:
                schema = self._ensure_schema(conn, create=True)
                conn.execute("BEGIN IMMEDIATE")
                try:
                    if self._schema_state(conn) != schema:
                        raise StoreUntrustedError()
                    return self._claim_rows_in_transaction(
                        conn,
                        request_id,
                        tool_id,
                        fingerprint,
                        ownership,
                    )
                except StoreError:
                    self._rollback(conn)
                    raise
                except (sqlite3.Error, OSError) as exc:
                    self._rollback(conn)
                    raise _map_sqlite_error(exc) from None
            finally:
                conn.close()
        except StoreError:
            raise
        except (sqlite3.Error, OSError) as exc:
            raise _map_sqlite_error(exc) from None

    def finish_terminal(
        self,
        request_id: str,
        tool_id: str,
        fingerprint: str,
        outcome_code: str,
        *,
        ownership: str | None = None,
        expected_domain: DomainBindingRecord | None = None,
    ) -> None:
        """Write a terminal outcome only for the matching owned claim.

        Serialized with same-process cached domain-validation reads through
        the fair domain I/O gate; SQLite busy_timeout/exception semantics for
        external contention are unchanged.
        """
        with self._domain_gate.write():
            return self._finish_terminal_impl(
                request_id,
                tool_id,
                fingerprint,
                outcome_code,
                ownership=ownership,
                expected_domain=expected_domain,
            )

    def _finish_terminal_impl(
        self,
        request_id: str,
        tool_id: str,
        fingerprint: str,
        outcome_code: str,
        *,
        ownership: str | None = None,
        expected_domain: DomainBindingRecord | None = None,
    ) -> None:
        """Write a terminal outcome only for the matching owned claim.

        ``expected_domain`` validates the active host binding inside the
        BEGIN IMMEDIATE transaction (and never creates or migrates a missing
        or replaced store).
        """
        self._validate_key_inputs(request_id, tool_id, fingerprint)
        if outcome_code not in TERMINAL_OUTCOME_CODES:
            raise ValueError("unsupported terminal outcome code")
        if ownership is None:
            expected_ownership = "unmanaged"
        elif ownership in _OWNERSHIP_VALUES:
            expected_ownership = ownership
        else:
            raise ValueError("ownership must be 'unmanaged' or 'managed'")
        try:
            if expected_domain is not None:
                conn = self._connect(existing_only=True)
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        self._finish_terminal_rows_in_transaction(
                            conn,
                            request_id,
                            tool_id,
                            fingerprint,
                            outcome_code,
                            expected_ownership,
                            expected_domain,
                        )
                        return
                    except StoreError:
                        self._rollback(conn)
                        raise
                    except (sqlite3.Error, OSError) as exc:
                        self._rollback(conn)
                        raise _map_sqlite_error(exc) from None
                finally:
                    conn.close()
            if not os.path.exists(self._path):
                raise StoreUnavailableError()
            conn = self._connect()
            try:
                schema = self._ensure_schema(conn, create=False)
                if schema != "valid":
                    raise StoreUntrustedError()
                conn.execute("BEGIN IMMEDIATE")
                try:
                    self._finish_terminal_rows_in_transaction(
                        conn,
                        request_id,
                        tool_id,
                        fingerprint,
                        outcome_code,
                        expected_ownership,
                        None,
                    )
                    return
                except StoreError:
                    self._rollback(conn)
                    raise
                except (sqlite3.Error, OSError) as exc:
                    self._rollback(conn)
                    raise _map_sqlite_error(exc) from None
            finally:
                conn.close()
        except StoreError:
            raise
        except (sqlite3.Error, OSError) as exc:
            raise _map_sqlite_error(exc) from None

    def lookup(self, request_id: str, tool_id: str) -> LookupResult:
        with self._domain_gate.read():
            return self._lookup_impl(request_id, tool_id)

    def _lookup_impl(self, request_id: str, tool_id: str) -> LookupResult:
        self._validate_lookup_inputs(request_id, tool_id)
        if not os.path.exists(self._path):
            parent = os.path.dirname(os.path.abspath(self._path)) or "."
            if not os.path.isdir(parent):
                raise StoreUnavailableError()
            return LookupResult("not_found")
        try:
            conn = self._connect(read_only=True)
            try:
                schema = self._ensure_schema(conn, create=False)
                if schema == "empty":
                    return LookupResult("not_found")
                if schema == "v1":
                    row = conn.execute(
                        "SELECT tool_id, fingerprint, phase, outcome_code "
                        "FROM tool_requests WHERE request_id = ?",
                        (request_id,),
                    ).fetchone()
                    if row is None:
                        return LookupResult("not_found")
                    self._validate_row(*row, None)
                    return LookupResult(
                        "legacy", None, ownership="legacy"
                    )
                row = conn.execute(
                    "SELECT tool_id, fingerprint, phase, outcome_code, "
                    "ownership "
                    "FROM tool_requests WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
                if row is None:
                    return LookupResult("not_found")
                self._validate_row(*row)
                (
                    row_tool_id,
                    _,
                    phase,
                    outcome_code,
                    row_ownership,
                ) = row
                if row_ownership == "managed":
                    return LookupResult(
                        "protected", None, ownership="managed"
                    )
                if row_ownership not in _OWNERSHIP_VALUES:
                    return LookupResult(
                        "legacy", None, ownership="legacy"
                    )
                if row_tool_id != tool_id:
                    return LookupResult("not_found")
                if phase == "terminal":
                    return LookupResult(
                        "terminal",
                        str(outcome_code),
                        ownership="unmanaged",
                    )
                return LookupResult(
                    "unknown", ownership="unmanaged"
                )
            finally:
                conn.close()
        except StoreError:
            raise
        except (sqlite3.Error, OSError) as exc:
            raise _map_sqlite_error(exc) from None

    def lookup_invocation(
        self, request_id: str
    ) -> StoredInvocation | None:
        with self._domain_gate.read():
            return self._lookup_invocation_impl(request_id)

    def _lookup_invocation_impl(
        self, request_id: str
    ) -> StoredInvocation | None:
        """Read tool id, fingerprint, phase and outcome for routing/precheck.

        This helper is strictly read-only and never creates the database or
        schema. It returns no result body.
        """
        if not valid_request_id(request_id):
            raise ValueError("invalid request identifier")
        if not os.path.exists(self._path):
            parent = os.path.dirname(os.path.abspath(self._path)) or "."
            if not os.path.isdir(parent):
                raise StoreUnavailableError()
            return None
        try:
            conn = self._connect(read_only=True)
            try:
                schema = self._ensure_schema(conn, create=False)
                if schema == "empty":
                    return None
                if schema == "v1":
                    row = conn.execute(
                        "SELECT tool_id, fingerprint, phase, outcome_code "
                        "FROM tool_requests WHERE request_id = ?",
                        (request_id,),
                    ).fetchone()
                    if row is None:
                        return None
                    self._validate_row(*row, None)
                    return StoredInvocation(
                        None, None, None, None, ownership="legacy"
                    )
                row = conn.execute(
                    "SELECT tool_id, fingerprint, phase, outcome_code, "
                    "ownership "
                    "FROM tool_requests WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
                if row is None:
                    return None
                self._validate_row(*row)
                (
                    row_tool_id,
                    row_fingerprint,
                    row_phase,
                    row_outcome,
                    row_ownership,
                ) = row
                if row_ownership == "managed":
                    return StoredInvocation(
                        None, None, None, None, ownership="managed"
                    )
                if row_ownership not in _OWNERSHIP_VALUES:
                    return StoredInvocation(
                        None, None, None, None, ownership="legacy"
                    )
                return StoredInvocation(
                    tool_id=str(row_tool_id),
                    fingerprint=str(row_fingerprint),
                    phase=str(row_phase),
                    outcome_code=(
                        str(row_outcome)
                        if row_outcome is not None
                        else None
                    ),
                    ownership="unmanaged",
                )
            finally:
                conn.close()
        except StoreError:
            raise
        except (sqlite3.Error, OSError) as exc:
            raise _map_sqlite_error(exc) from None

    def lookup_tool_id(self, request_id: str) -> str | None:
        """Resolve only the tool id for a trusted request identity mapping.

        Read-only routing helper; it returns no outcome or result body and
        does not create or modify the database.
        """

        stored = self.lookup_invocation(request_id)
        if stored is None or stored.ownership != "unmanaged":
            return None
        return stored.tool_id

    def _lookup_consistency_for_host(
        self, request_id: str
    ) -> _HostConsistencyRow | None:
        with self._domain_gate.read():
            return self._lookup_consistency_for_host_impl(request_id)

    def _lookup_consistency_for_host_impl(
        self, request_id: str
    ) -> _HostConsistencyRow | None:
        """Host-only full row read used to reconcile cold/SQLite evidence.

        This deliberately remains private: the public lookup_invocation
        projection above still hides managed identity fields.
        """

        if not valid_request_id(request_id):
            raise ValueError("invalid request identifier")
        if not os.path.exists(self._path):
            parent = (
                os.path.dirname(os.path.abspath(self._path))
                or "."
            )
            if not os.path.isdir(parent):
                raise StoreUnavailableError()
            return None
        try:
            conn = self._connect(read_only=True)
            try:
                schema = self._ensure_schema(conn, create=False)
                if schema == "empty":
                    return None
                if schema == "v1":
                    row = conn.execute(
                        "SELECT tool_id, fingerprint, phase, outcome_code "
                        "FROM tool_requests WHERE request_id = ?",
                        (request_id,),
                    ).fetchone()
                    if row is None:
                        return None
                    self._validate_row(*row, None)
                    return _HostConsistencyRow(
                        None, None, None, None, "legacy"
                    )
                row = conn.execute(
                    "SELECT tool_id, fingerprint, phase, outcome_code, "
                    "ownership FROM tool_requests WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
                if row is None:
                    return None
                self._validate_row(*row)
                (
                    row_tool_id,
                    row_fingerprint,
                    row_phase,
                    row_outcome,
                    row_ownership,
                ) = row
                if row_ownership not in _OWNERSHIP_VALUES:
                    return _HostConsistencyRow(
                        None, None, None, None, "legacy"
                    )
                return _HostConsistencyRow(
                    str(row_tool_id),
                    str(row_fingerprint),
                    str(row_phase),
                    (
                        str(row_outcome)
                        if row_outcome is not None
                        else None
                    ),
                    str(row_ownership),
                )
            finally:
                conn.close()
        except StoreError:
            raise
        except (sqlite3.Error, OSError) as exc:
            raise _map_sqlite_error(exc) from None

    def _connect(
        self,
        *,
        read_only: bool = False,
        existing_only: bool = False,
    ) -> sqlite3.Connection:
        if not read_only and self._read_only_handle:
            raise StoreUnavailableError()
        conn: sqlite3.Connection | None = None
        try:
            if read_only:
                uri = _readonly_sqlite_uri(
                    self._path,
                    immutable_wal=self._read_only_handle,
                )
                conn = sqlite3.connect(
                    uri,
                    uri=True,
                    timeout=self._busy_timeout_s,
                    isolation_level=None,
                )
            elif existing_only:
                try:
                    info = os.stat(self._path)
                except OSError:
                    raise StoreUnavailableError() from None
                if not stat.S_ISREG(info.st_mode):
                    raise StoreUnavailableError()
                if info.st_size == 0:
                    raise StoreUntrustedError()
                uri = Path(self._path).as_uri() + "?mode=rw"
                conn = sqlite3.connect(
                    uri,
                    uri=True,
                    timeout=self._busy_timeout_s,
                    isolation_level=None,
                )
            else:
                conn = sqlite3.connect(
                    self._path,
                    timeout=self._busy_timeout_s,
                    isolation_level=None,
                )
            conn.execute(f"PRAGMA busy_timeout = {self._busy_timeout_ms}")
            if read_only:
                conn.execute("PRAGMA query_only = ON")
            elif (
                not os.path.exists(self._path)
                or file_size(self._path) == 0
            ):
                if self._page_size_configured is not None:
                    conn.execute(
                        f"PRAGMA page_size = {self._page_size_configured}"
                    )
            if not read_only and self._capacity_configured:
                conn.execute("PRAGMA temp_store = MEMORY")
                if not existing_only:
                    conn.execute("PRAGMA journal_mode = DELETE")
            actual_page_size = int(
                conn.execute("PRAGMA page_size").fetchone()[0]
            )
            if (
                self._page_size_configured is not None
                and actual_page_size != self._page_size_configured
            ):
                raise ValueError(
                    "configured page_size does not match existing database"
                )
            if not read_only and self._capacity_configured:
                capacity = self._capacity_for_page_size(
                    actual_page_size
                )
                effective = capacity["effective_page_limit"]
                if effective is not None:
                    current_pages = int(
                        conn.execute("PRAGMA page_count").fetchone()[0]
                    )
                    hard_limit = max(int(effective), current_pages)
                    conn.execute(
                        f"PRAGMA max_page_count = {hard_limit}"
                    )
            return conn
        except (sqlite3.Error, OSError, ValueError):
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            raise

    @property
    def _domain_read_conn(self) -> sqlite3.Connection | None:
        return self._domain_read_slots[0]["conn"]

    @_domain_read_conn.setter
    def _domain_read_conn(self, value: sqlite3.Connection | None) -> None:
        self._domain_read_slots[0]["conn"] = value

    @property
    def _domain_read_pid(self) -> int | None:
        return self._domain_read_slots[0]["pid"]

    @_domain_read_pid.setter
    def _domain_read_pid(self, value: int | None) -> None:
        self._domain_read_slots[0]["pid"] = value

    @property
    def _domain_read_identity(self) -> tuple[int, ...] | None:
        return self._domain_read_slots[0]["identity"]

    @_domain_read_identity.setter
    def _domain_read_identity(
        self, value: tuple[int, ...] | None
    ) -> None:
        self._domain_read_slots[0]["identity"] = value

    @property
    def _domain_read_data_version(self) -> int | None:
        return self._domain_read_slots[0]["data_version"]

    @_domain_read_data_version.setter
    def _domain_read_data_version(self, value: int | None) -> None:
        self._domain_read_slots[0]["data_version"] = value

    def _close_domain_read_slot_locked(
        self, slot: dict[str, Any], *, count_closed: bool = True
    ) -> None:
        conn = slot.get("conn")
        slot["conn"] = None
        slot["pid"] = None
        slot["identity"] = None
        slot["data_version"] = None
        slot["generation"] = self._domain_read_generation
        slot["close_on_release"] = False
        if conn is not None:
            if count_closed:
                self._domain_read_connections_closed += 1
            try:
                conn.close()
            except sqlite3.Error:
                pass

    def _close_domain_read_connection_locked(self) -> None:
        """Invalidate all cached domain reads without waiting on active ones.

        Idle pool slots close immediately; slots in use by another reader are
        marked close-on-release so close()/invalidation never blocks and a
        concurrent reader's connection is never closed underneath it.
        """
        self._domain_read_generation += 1
        self._domain_read_invalidations += 1
        for slot in self._domain_read_slots:
            if slot.get("in_use"):
                slot["close_on_release"] = True
            else:
                self._close_domain_read_slot_locked(slot)

    def _invalidate_domain_read_slot_locked(self, slot_id: int) -> None:
        """Close the current slot and invalidate every other cached slot."""
        self._domain_read_generation += 1
        self._domain_read_invalidations += 1
        for index, slot in enumerate(self._domain_read_slots):
            if index == slot_id:
                self._close_domain_read_slot_locked(slot)
            elif slot.get("in_use"):
                slot["close_on_release"] = True
            else:
                self._close_domain_read_slot_locked(slot)

    def _reserve_domain_read_slot_locked(self) -> int:
        for index, slot in enumerate(self._domain_read_slots):
            if not slot.get("in_use"):
                slot["in_use"] = True
                slot["close_on_release"] = False
                return index
        raise StoreUnavailableError()

    def _release_domain_read_slot_locked(self, slot_id: int) -> None:
        slot = self._domain_read_slots[slot_id]
        slot["in_use"] = False
        if (
            slot.get("close_on_release")
            or slot.get("generation") != self._domain_read_generation
        ):
            self._close_domain_read_slot_locked(slot)

    def _invalidate_domain_read_connection(self) -> None:
        """Invalidate all cached domain-validation read pool slots."""
        with self._domain_read_lock:
            self._close_domain_read_connection_locked()

    def close(self) -> None:
        """Wake gate waiters, then invalidate cached domain reads.

        The gate queue is aborted first, so waiters queued behind an in-flight
        write/read wake immediately with explicit STORAGE_UNAVAILABLE
        cancellation without waiting for the holder.  ``close()`` then
        acquires ``_domain_read_lock`` to invalidate all pool slots.  That
        lock is not held across active SQLite read transactions (the lock is
        released before yielding a connection), and close never waits for an
        active writer or gate holder; however it *can* wait for another thread
        that is currently inside the short read-lock critical section
        performing slot metadata/stat or building/probing a slot connection
        (sqlite3.connect/PRAGMA page_size/data_version).  It is therefore not
        a bounded-time or lock-free operation under a stalled filesystem or
        slow slot build; no business timeout or retry is added here.  Idle
        slots close immediately, slots in use are marked close-on-release, and
        the store remains reopenable for a subsequent sequential operation.
        """
        self._domain_gate.abort_waiters("store_close")
        with self._domain_read_lock:
            self._close_domain_read_connection_locked()

    def __del__(self) -> None:
        try:
            lock = getattr(self, "_domain_read_lock", None)
            if lock is not None:
                with lock:
                    self._close_domain_read_connection_locked()
        except Exception:
            pass

    def domain_io_gate_stats(self) -> dict[str, Any]:
        """Return scalar gate/read-pool diagnostics for synthetic tests/CLI."""
        stats = self._domain_gate.stats()
        with self._domain_read_lock:
            slots = self._domain_read_slots
            stats.update(
                {
                    "read_pool_size": self._domain_read_pool_size,
                    "read_slots_in_use": sum(
                        1 for slot in slots if slot.get("in_use")
                    ),
                    "read_connections_cached": sum(
                        1 for slot in slots if slot.get("conn") is not None
                    ),
                    "read_connections_created": (
                        self._domain_read_connections_created
                    ),
                    "read_connections_closed": (
                        self._domain_read_connections_closed
                    ),
                    "read_cache_generation": self._domain_read_generation,
                    "read_invalidations": self._domain_read_invalidations,
                }
            )
        return stats

    def _domain_read_stat_locked(self) -> os.stat_result:
        _domain_read_diag_note("stat")
        try:
            info = os.stat(self._path)
        except OSError as exc:
            _domain_read_diag_note(
                "stat", exc=exc, reason="stat_error"
            )
            self._close_domain_read_connection_locked()
            raise StoreUnavailableError() from None
        if not stat.S_ISREG(info.st_mode):
            _domain_read_diag_note(
                "stat", reason="not_regular_file"
            )
            self._close_domain_read_connection_locked()
            raise StoreUnavailableError()
        if info.st_size == 0:
            _domain_read_diag_note("stat", reason="zero_bytes")
            self._close_domain_read_connection_locked()
            raise StoreUntrustedError()
        return info

    @staticmethod
    def _domain_read_signature(
        info: os.stat_result,
    ) -> tuple[int, ...]:
        return (
            int(info.st_dev),
            int(info.st_ino),
            int(info.st_size),
            int(info.st_mtime_ns),
            int(info.st_ctime_ns),
        )

    def _domain_read_connection_locked(
        self, info: os.stat_result
    ) -> sqlite3.Connection:
        # Slot 0 compatibility wrapper: existing callers/tests monkeypatch
        # this method to wrap the primary cached connection.
        return self._domain_read_connection_for_slot_locked(0, info)

    def _domain_read_connection_for_slot_locked(
        self, slot_id: int, info: os.stat_result
    ) -> sqlite3.Connection:
        identity = self._domain_read_signature(info)
        pid = os.getpid()
        slot = self._domain_read_slots[slot_id]
        conn = slot.get("conn")
        _domain_read_diag_note("signature_check")
        if (
            conn is not None
            and slot.get("pid") == pid
            and slot.get("identity") == identity
        ):
            return conn
        if (
            conn is not None
            and slot.get("pid") == pid
            and slot.get("identity") is not None
            and slot["identity"][:2] == identity[:2]
        ):
            # The file signature changed.  A normal SQLite commit (including
            # this store's own writes) advances PRAGMA data_version and
            # SQLite refreshes cached pages safely; an in-place raw overwrite
            # that preserves the change counter leaves data_version unchanged
            # and must discard/reopen the connection.  Any error while
            # probing data_version fails closed immediately (no retry).
            _domain_read_diag_note("data_version_reuse")
            try:
                current_version = int(
                    conn.execute("PRAGMA data_version").fetchone()[0]
                )
            except sqlite3.Error as exc:
                _domain_read_diag_note(exc=exc)
                self._invalidate_domain_read_slot_locked(slot_id)
                raise
            if (
                slot.get("data_version") is not None
                and current_version != slot["data_version"]
            ):
                _domain_read_diag_note(
                    "reuse_data_version",
                    store_previous_data_version=slot["data_version"],
                    store_current_data_version=current_version,
                )
                slot["identity"] = identity
                slot["data_version"] = current_version
                return conn
            _domain_read_diag_note(
                "data_version_unchanged_reopen",
                store_previous_data_version=slot["data_version"],
                store_current_data_version=current_version,
            )
        # Reopen this slot.  Only an existing connection whose signature or
        # data_version changed invalidates other cached slots; initializing a
        # fresh pool slot must not evict other healthy concurrent readers.
        if conn is not None:
            self._invalidate_domain_read_slot_locked(slot_id)
        conn = None
        try:
            _domain_read_diag_note("connect_open")
            uri = _readonly_sqlite_uri(
                self._path, immutable_wal=self._read_only_handle
            )
            conn = sqlite3.connect(
                uri,
                uri=True,
                timeout=self._busy_timeout_s,
                isolation_level=None,
                check_same_thread=False,
            )
            _domain_read_diag_note("connect_busy_timeout")
            conn.execute(f"PRAGMA busy_timeout = {self._busy_timeout_ms}")
            _domain_read_diag_note("connect_query_only")
            conn.execute("PRAGMA query_only = ON")
            _domain_read_diag_note("connect_page_size")
            actual_page_size = int(
                conn.execute("PRAGMA page_size").fetchone()[0]
            )
            if (
                self._page_size_configured is not None
                and actual_page_size != self._page_size_configured
            ):
                raise ValueError(
                    "configured page_size does not match existing database"
                )
            _domain_read_diag_note("connect_data_version")
            data_version = int(
                conn.execute("PRAGMA data_version").fetchone()[0]
            )
            slot["conn"] = conn
            slot["pid"] = pid
            slot["identity"] = identity
            slot["data_version"] = data_version
            slot["generation"] = self._domain_read_generation
            slot["close_on_release"] = False
            self._domain_read_connections_created += 1
            return conn
        except (sqlite3.Error, OSError, ValueError) as exc:
            _domain_read_diag_note(exc=exc)
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            raise

    @contextmanager
    def _domain_readonly_connection(
        self, diagnostic: dict[str, Any] | None = None
    ):
        """Yield a reusable read-only connection for active domain checks.

        Writable handles keep a bounded pool (default 4) of cached mode=ro
        slots.  Each active reader reserves one slot and re-stats/verifies
        that slot's full file signature (dev/ino/size/mtime/ctime) on every
        yield; normal SQLite commits are accepted only when PRAGMA
        data_version also advanced (SQLite refreshes cached pages), while raw
        in-place/same-counter changes discard/reopen the slot and invalidate
        other slots.  Slot metadata/stat and connection build/probe happen
        under the short ``_domain_read_lock`` critical section; that lock is
        released before yielding so SQLite read transactions in different
        slots run concurrently.  Callers still run their own read transaction
        and validate schema and binding rows per operation.  Any exception
        raised through the yield invalidates the slot/pool so a failed or
        partial handle is never reused.  Dedicated one-shot read-only preview
        handles never cache.
        """
        token = _DOMAIN_READ_DIAGNOSTIC.set(diagnostic)
        try:
            if self._read_only_handle:
                with self._domain_read_lock:
                    conn: sqlite3.Connection | None = None
                    try:
                        _domain_read_diag_note("readonly_stat")
                        info = self._domain_read_stat_locked()
                        _domain_read_diag_note("readonly_connect")
                        uri = _readonly_sqlite_uri(
                            self._path, immutable_wal=True
                        )
                        conn = sqlite3.connect(
                            uri,
                            uri=True,
                            timeout=self._busy_timeout_s,
                            isolation_level=None,
                            check_same_thread=False,
                        )
                        _domain_read_diag_note(
                            "readonly_busy_timeout"
                        )
                        conn.execute(
                            f"PRAGMA busy_timeout = {self._busy_timeout_ms}"
                        )
                        _domain_read_diag_note("readonly_query_only")
                        conn.execute("PRAGMA query_only = ON")
                        _domain_read_diag_note("readonly_page_size")
                        actual_page_size = int(
                            conn.execute(
                                "PRAGMA page_size"
                            ).fetchone()[0]
                        )
                        if (
                            self._page_size_configured is not None
                            and actual_page_size
                            != self._page_size_configured
                        ):
                            raise ValueError(
                                "configured page_size does not match existing database"
                            )
                        yield conn
                    except BaseException as exc:
                        _domain_read_diag_note(exc=exc)
                        raise
                    finally:
                        if conn is not None:
                            try:
                                conn.close()
                            except sqlite3.Error:
                                pass
                return
            # Lock order: fair domain I/O gate (write transactions exclusive,
            # independent readers share bounded slots) then the short
            # domain read-cache metadata lock.  Maintenance holds
            # capacity_lock then domain_read_lock, while claim holds the gate
            # then capacity_lock, so taking the gate before domain_read_lock
            # avoids a capacity/read/gate cycle.  The slot metadata lock is
            # never held across the SQLite read transaction, so one slow
            # writer or active reader does not block close/invalidation or
            # unrelated readers' slot bookkeeping.
            try:
                with self._domain_gate.read():
                    slot_id: int | None = None
                    try:
                        with self._domain_read_lock:
                            try:
                                _domain_read_diag_note("gate_acquired")
                                info = self._domain_read_stat_locked()
                                _domain_read_diag_note("get_connection")
                                slot_id = (
                                    self._reserve_domain_read_slot_locked()
                                )
                                if slot_id == 0:
                                    conn = (
                                        self._domain_read_connection_locked(
                                            info
                                        )
                                    )
                                else:
                                    conn = (
                                        self._domain_read_connection_for_slot_locked(
                                            slot_id, info
                                        )
                                    )
                            except BaseException as exc:
                                _domain_read_diag_note(exc=exc)
                                if slot_id is not None:
                                    self._invalidate_domain_read_slot_locked(
                                        slot_id
                                    )
                                else:
                                    self._close_domain_read_connection_locked()
                                raise
                        try:
                            yield conn
                        except BaseException as exc:
                            _domain_read_diag_note(exc=exc)
                            with self._domain_read_lock:
                                if slot_id is not None:
                                    self._invalidate_domain_read_slot_locked(
                                        slot_id
                                    )
                                else:
                                    self._close_domain_read_connection_locked()
                            raise
                    finally:
                        if slot_id is not None:
                            with self._domain_read_lock:
                                self._release_domain_read_slot_locked(
                                    slot_id
                                )
            except StoreWaitCancelled as exc:
                _domain_read_diag_note(
                    "gate_wait_cancelled",
                    exc=exc,
                    reason="wait_cancelled",
                    store_wait_cancelled_reason=exc.reason,
                )
                raise
        finally:
            _DOMAIN_READ_DIAGNOSTIC.reset(token)

    def _capacity_for_page_size(
        self, page_size: int
    ) -> dict[str, Any]:
        with self._capacity_lock:
            if (
                self._capacity_cache is not None
                and self._capacity_cache["page_size"] == page_size
                and self._capacity_cache["max_bytes"]
                == self._max_bytes
                and self._capacity_cache["max_pages"]
                == self._max_pages
                and self._capacity_cache["journal_reserve_pages"]
                == self._journal_reserve_pages
            ):
                return self._capacity_cache
            capacity = compute_capacity(
                page_size,
                max_bytes=self._max_bytes,
                max_pages=self._max_pages,
                journal_reserve_pages=self._journal_reserve_pages,
            )
            self._capacity_cache = capacity
            return capacity

    def _ensure_schema(self, conn: sqlite3.Connection, *, create: bool) -> str:
        state = self._schema_snapshot(conn)
        if state == "valid":
            return "valid"
        if not create and state == "v1":
            return "v1"
        if not create and state == "empty":
            return "empty"
        if not create:
            raise StoreUntrustedError()
        if state == "empty":
            if self._page_size_configured is not None:
                conn.execute(
                    f"PRAGMA page_size = {self._page_size_configured}"
                )
            if self._capacity_configured:
                conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
        conn.execute("BEGIN IMMEDIATE")
        try:
            state = self._schema_state(conn)
            if state == "valid":
                conn.execute("ROLLBACK")
                return "valid"
            if state == "v1":
                conn.execute(
                    "ALTER TABLE tool_requests ADD COLUMN ownership TEXT "
                    "CHECK (ownership IS NULL OR ownership IN "
                    "('unmanaged','managed'))"
                )
                conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
                if self._schema_state(conn) != "valid":
                    raise StoreUntrustedError()
                conn.execute("COMMIT")
                return "valid"
            if state != "empty":
                raise StoreUntrustedError()
            conn.execute(_TABLE_DDL_V2)
            conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            conn.execute("COMMIT")
            return "valid"
        except StoreError:
            self._rollback(conn)
            raise
        except (sqlite3.Error, OSError):
            self._rollback(conn)
            raise

    @staticmethod
    def _schema_snapshot(conn: sqlite3.Connection) -> str:
        started = not conn.in_transaction
        if started:
            conn.execute("BEGIN")
        try:
            return SqliteStore._schema_state(conn)
        finally:
            if started and conn.in_transaction:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass

    @staticmethod
    def _schema_state(conn: sqlite3.Connection) -> str:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        objects = conn.execute(
            "SELECT type, name, sql FROM sqlite_master"
        ).fetchall()
        table_sql: str | None = None
        metadata_seen = False
        for object_type, name, sql in objects:
            if object_type == "table" and name == "tool_requests":
                if table_sql is not None:
                    raise StoreUntrustedError()
                table_sql = sql
                continue
            if (
                object_type == "table"
                and name == DOMAIN_BINDING_TABLE
            ):
                if metadata_seen:
                    raise StoreUntrustedError()
                metadata_seen = True
                continue
            if (
                object_type == "index"
                and name == _AUTOINDEX_NAME
                and sql is None
            ):
                continue
            raise StoreUntrustedError()
        if version == 0:
            if not objects:
                return "empty"
            raise StoreUntrustedError()
        if not isinstance(table_sql, str):
            raise StoreUntrustedError()
        normalized = _normalize_sql(table_sql)
        if version == _LEGACY_SCHEMA_VERSION:
            if normalized != _normalize_sql(_TABLE_DDL_V1):
                raise StoreUntrustedError()
            if metadata_seen:
                validate_domain_metadata_table(
                    conn, DOMAIN_ROLE_HOST
                )
            return "v1"
        if version != _SCHEMA_VERSION:
            raise StoreUntrustedError()
        if normalized != _normalize_sql(_TABLE_DDL_V2):
            raise StoreUntrustedError()
        if metadata_seen:
            validate_domain_metadata_table(conn, DOMAIN_ROLE_HOST)
        return "valid"

    @staticmethod
    def _rollback(conn: sqlite3.Connection) -> None:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass

    def _admission_available(self, conn: sqlite3.Connection) -> bool:
        page_size = int(
            conn.execute("PRAGMA page_size").fetchone()[0]
        )
        capacity = self._capacity_for_page_size(page_size)
        page_count = int(
            conn.execute("PRAGMA page_count").fetchone()[0]
        )
        freelist_count = int(
            conn.execute("PRAGMA freelist_count").fetchone()[0]
        )
        db_bytes = max(
            file_size(self._path), page_count * page_size
        )
        return admission_available(
            page_count=page_count,
            freelist_count=freelist_count,
            db_file_bytes=db_bytes,
            capacity=capacity,
            headroom_pages=self._insert_headroom_pages,
        )

    def _empty_capacity_state(self) -> dict[str, Any]:
        page_size = (
            self._page_size_configured
            if self._page_size_configured is not None
            else DEFAULT_PAGE_SIZE
        )
        capacity = self._capacity_for_page_size(page_size)
        effective = capacity["effective_page_limit"]
        estimated_schema_pages = 3 if self._capacity_configured else 2
        can_accept = True
        if effective is not None:
            can_accept = admission_available(
                page_count=estimated_schema_pages,
                freelist_count=0,
                db_file_bytes=estimated_schema_pages * page_size,
                capacity=capacity,
                headroom_pages=self._insert_headroom_pages,
            )
        return {
            "path": self._path,
            "exists": False,
            "schema": "missing",
            "page_size": page_size,
            "page_count": 0,
            "freelist_count": 0,
            "db_bytes": 0,
            "file_bytes": 0,
            "journal_bytes": 0,
            "wal_bytes": 0,
            "shm_bytes": 0,
            "row_count": 0,
            "max_bytes": self._max_bytes,
            "max_pages": self._max_pages,
            "journal_reserve_pages": self._journal_reserve_pages,
            "journal_reserve_bytes": capacity[
                "journal_reserve_bytes"
            ],
            "effective_page_limit": effective,
            "insert_headroom_pages": self._insert_headroom_pages,
            "admission_headroom_pages": (
                self._insert_headroom_pages
                + SQLITE_INSERT_SPLIT_RESERVE_PAGES
            ),
            "capacity_configured": self._capacity_configured,
            "capacity_rejections": self._capacity_rejections,
            "capacity_recoveries": self._capacity_recoveries,
            "journal_mode": None,
            "auto_vacuum": None,
            "max_bytes_scope": MAX_BYTES_SCOPE,
            "sidecar_bytes_scope": SIDECAR_BYTES_SCOPE,
            "sidecar_bytes_hard_limited": False,
            "vacuum_temp_hard_limited": False,
            "can_accept_new": bool(can_accept),
        }

    def can_accept_new(self) -> bool:
        if not self._capacity_configured:
            return True
        with self._capacity_lock:
            if not os.path.exists(self._path):
                parent = (
                    os.path.dirname(os.path.abspath(self._path))
                    or "."
                )
                if not os.path.isdir(parent):
                    raise StoreUnavailableError()
                return bool(
                    self._empty_capacity_state()["can_accept_new"]
                )
            try:
                return self._probe_capacity_admission_locked()
            except StoreError as exc:
                self._note_capacity_health(exc.code)
                raise
            except (sqlite3.Error, OSError) as exc:
                mapped = _map_sqlite_error(exc)
                self._note_capacity_health(mapped.code)
                raise mapped from None

    def _reconcile_validate_existing(self) -> str:
        """Read-only validation of an existing host SQLite file.

        Never creates a missing file or schema; missing/non-regular files are
        unavailable, zero-byte/empty/corrupt/unsupported schemas are
        untrusted.  Valid legacy v1 schemas are returned as ``v1`` (preserved
        for legacy classification, never migrated by reconciliation).
        """
        try:
            info = os.stat(self._path)
        except OSError:
            raise StoreUnavailableError() from None
        if not stat.S_ISREG(info.st_mode):
            raise StoreUnavailableError()
        if info.st_size == 0:
            raise StoreUntrustedError()
        try:
            conn = self._connect(read_only=True)
            try:
                schema = self._ensure_schema(conn, create=False)
                if schema not in ("valid", "v1"):
                    raise StoreUntrustedError()
                return schema
            finally:
                conn.close()
        except StoreError:
            raise
        except (sqlite3.Error, OSError) as exc:
            raise _map_sqlite_error(exc) from None

    def _reconcile_list_ids(
        self, after_id: str | None, limit: int
    ) -> list[str]:
        """Host-only bounded identity scan for dual-store reconciliation."""

        if after_id is not None and not valid_request_id(after_id):
            raise ValueError("invalid cursor request identifier")
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or limit < 1
            or limit > 8192
        ):
            raise ValueError("limit must be between 1 and 2048")
        if not os.path.exists(self._path):
            parent = (
                os.path.dirname(os.path.abspath(self._path))
                or "."
            )
            if not os.path.isdir(parent):
                raise StoreUnavailableError()
            return []
        try:
            conn = self._connect(read_only=True)
            try:
                schema = self._ensure_schema(conn, create=False)
                if schema == "empty":
                    return []
                if schema not in ("valid", "v1"):
                    raise StoreUntrustedError()
                if after_id is None:
                    rows = conn.execute(
                        "SELECT request_id FROM tool_requests "
                        "ORDER BY request_id LIMIT ?",
                        (limit,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT request_id FROM tool_requests "
                        "WHERE request_id > ? "
                        "ORDER BY request_id LIMIT ?",
                        (after_id, limit),
                    ).fetchall()
                result: list[str] = []
                for (request_id,) in rows:
                    if not isinstance(request_id, str) or not valid_request_id(
                        request_id
                    ):
                        raise StoreUntrustedError()
                    result.append(request_id)
                return result
            finally:
                conn.close()
        except StoreError:
            raise
        except (sqlite3.Error, OSError) as exc:
            raise _map_sqlite_error(exc) from None

    def _reconcile_list_ids_offset(
        self, offset: int, limit: int
    ) -> list[str]:
        """Read a bounded sorted identity window using SQL LIMIT/OFFSET.

        Returns at most ``limit`` request ids starting after ``offset``
        consumed rows; memory is bounded by ``limit`` regardless of how
        large ``offset`` is.  Used by the dual-store offset merge cursor.
        """
        if (
            isinstance(offset, bool)
            or not isinstance(offset, int)
            or offset < 0
            or offset > (1 << 63) - 1
        ):
            raise ValueError("offset out of range")
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or limit < 1
            or limit > 8192
        ):
            raise ValueError("limit must be between 1 and 8192")
        if not os.path.exists(self._path):
            parent = (
                os.path.dirname(os.path.abspath(self._path))
                or "."
            )
            if not os.path.isdir(parent):
                raise StoreUnavailableError()
            return []
        try:
            conn = self._connect(read_only=True)
            try:
                schema = self._ensure_schema(conn, create=False)
                if schema == "empty":
                    return []
                if schema not in ("valid", "v1"):
                    raise StoreUntrustedError()
                rows = conn.execute(
                    "SELECT request_id FROM tool_requests "
                    "ORDER BY request_id LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
                result: list[str] = []
                for (request_id,) in rows:
                    if not isinstance(
                        request_id, str
                    ) or not valid_request_id(request_id):
                        raise StoreUntrustedError()
                    result.append(request_id)
                return result
            finally:
                conn.close()
        except StoreError:
            raise
        except (sqlite3.Error, OSError) as exc:
            raise _map_sqlite_error(exc) from None

    def _reconcile_read_row_on_conn(
        self,
        conn: sqlite3.Connection,
        request_id: str,
        *,
        schema: str | None = None,
    ) -> _HostConsistencyRow | None:
        """Host-only full row read inside an existing validated connection."""

        if not valid_request_id(request_id):
            raise ValueError("invalid request identifier")
        if schema is None:
            schema = self._ensure_schema(conn, create=False)
        if schema == "empty":
            return None
        if schema == "v1":
            row = conn.execute(
                "SELECT tool_id, fingerprint, phase, outcome_code "
                "FROM tool_requests WHERE request_id = ?",
                (request_id,),
            ).fetchone()
            if row is None:
                return None
            self._validate_row(*row, None)
            return _HostConsistencyRow(
                None, None, None, None, "legacy"
            )
        if schema != "valid":
            raise StoreUntrustedError()
        row = conn.execute(
            "SELECT tool_id, fingerprint, phase, outcome_code, "
            "ownership FROM tool_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if row is None:
            return None
        self._validate_row(*row)
        (
            row_tool_id,
            row_fingerprint,
            row_phase,
            row_outcome,
            row_ownership,
        ) = row
        if row_ownership not in _OWNERSHIP_VALUES:
            return _HostConsistencyRow(
                None, None, None, None, "legacy"
            )
        return _HostConsistencyRow(
            str(row_tool_id),
            str(row_fingerprint),
            str(row_phase),
            str(row_outcome) if row_outcome is not None else None,
            str(row_ownership),
        )

    def _probe_capacity_admission_locked(self) -> bool:
        conn: sqlite3.Connection | None = None
        try:
            conn = self._connect(read_only=True)
            schema = self._ensure_schema(conn, create=False)
            if schema == "empty":
                return bool(
                    self._empty_capacity_state()["can_accept_new"]
                )
            if schema != "valid":
                return self._admission_available(conn)
            if not self._admission_available(conn):
                return False
            page_size = int(
                conn.execute("PRAGMA page_size").fetchone()[0]
            )
            capacity = self._capacity_for_page_size(page_size)
            effective = capacity["effective_page_limit"]
            if effective is None:
                return True
            page_count = int(
                conn.execute("PRAGMA page_count").fetchone()[0]
            )
            freelist_count = int(
                conn.execute(
                    "PRAGMA freelist_count"
                ).fetchone()[0]
            )
            remaining = (
                int(effective)
                - page_count
                + max(0, freelist_count)
            )
            if remaining > (
                self._insert_headroom_pages
                + SQLITE_PREFLIGHT_PROBE_SLACK_PAGES
            ):
                return True
            conn.close()
            conn = self._connect()
            self._ensure_schema(conn, create=False)
            conn.execute("BEGIN IMMEDIATE")
            try:
                if not self._admission_available(conn):
                    return False
                try:
                    conn.execute(
                        "INSERT INTO tool_requests "
                        "(request_id, tool_id, fingerprint, phase, "
                        "outcome_code, ownership) "
                        "VALUES (?, ?, ?, 'terminal', 'OK', "
                        "'unmanaged')",
                        (
                            "\x01probe-capacity-request",
                            "probe.tool",
                            "0" * 64,
                        ),
                    )
                except sqlite3.OperationalError as exc:
                    if "full" in str(exc).lower():
                        return False
                    raise
                return True
            finally:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
        except StoreError:
            raise
        except (sqlite3.Error, OSError) as exc:
            raise _map_sqlite_error(exc) from None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass

    def capacity_stats(self) -> dict[str, Any]:
        with self._capacity_lock:
            sidecars = sidecar_sizes(self._path)
            if not os.path.exists(self._path):
                state = self._empty_capacity_state()
                state["journal_bytes"] = sidecars["journal"]
                state["wal_bytes"] = sidecars["wal"]
                state["shm_bytes"] = sidecars["shm"]
                return state
            conn = self._connect(read_only=True)
            try:
                schema = self._ensure_schema(conn, create=False)
                if schema == "empty":
                    state = self._empty_capacity_state()
                    state["exists"] = True
                    state["schema"] = "empty"
                    state["page_count"] = int(
                        conn.execute(
                            "PRAGMA page_count"
                        ).fetchone()[0]
                    )
                    return state
                page_size = int(
                    conn.execute("PRAGMA page_size").fetchone()[0]
                )
                capacity = self._capacity_for_page_size(page_size)
                page_count = int(
                    conn.execute("PRAGMA page_count").fetchone()[0]
                )
                freelist_count = int(
                    conn.execute(
                        "PRAGMA freelist_count"
                    ).fetchone()[0]
                )
                row_count = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM tool_requests"
                    ).fetchone()[0]
                )
                db_bytes = max(
                    file_size(self._path), page_count * page_size
                )
                can_accept = True
                if self._capacity_configured:
                    can_accept = admission_available(
                        page_count=page_count,
                        freelist_count=freelist_count,
                        db_file_bytes=db_bytes,
                        capacity=capacity,
                        headroom_pages=self._insert_headroom_pages,
                    )
                auto_vacuum = int(
                    conn.execute(
                        "PRAGMA auto_vacuum"
                    ).fetchone()[0]
                )
                try:
                    journal_mode = str(
                        conn.execute(
                            "PRAGMA journal_mode"
                        ).fetchone()[0]
                    ).lower()
                except sqlite3.Error:
                    journal_mode = None
                if (
                    can_accept
                    and self._capacity_configured
                    and schema == "valid"
                ):
                    if conn is not None:
                        conn.close()
                        conn = None
                    can_accept = (
                        self._probe_capacity_admission_locked()
                    )
                return {
                    "path": self._path,
                    "exists": True,
                    "schema": schema,
                    "page_size": page_size,
                    "page_count": page_count,
                    "freelist_count": freelist_count,
                    "db_bytes": db_bytes,
                    "file_bytes": file_size(self._path),
                    "journal_bytes": sidecars["journal"],
                    "wal_bytes": sidecars["wal"],
                    "shm_bytes": sidecars["shm"],
                    "row_count": row_count,
                    "max_bytes": self._max_bytes,
                    "max_pages": self._max_pages,
                    "journal_reserve_pages": (
                        self._journal_reserve_pages
                    ),
                    "journal_reserve_bytes": capacity[
                        "journal_reserve_bytes"
                    ],
                    "effective_page_limit": capacity[
                        "effective_page_limit"
                    ],
                    "insert_headroom_pages": (
                        self._insert_headroom_pages
                    ),
                    "admission_headroom_pages": (
                        self._insert_headroom_pages
                        + SQLITE_INSERT_SPLIT_RESERVE_PAGES
                    ),
                    "capacity_configured": (
                        self._capacity_configured
                    ),
                    "capacity_rejections": (
                        self._capacity_rejections
                    ),
                    "capacity_recoveries": (
                        self._capacity_recoveries
                    ),
                    "journal_mode": journal_mode,
                    "auto_vacuum": auto_vacuum,
                    "max_bytes_scope": MAX_BYTES_SCOPE,
                    "sidecar_bytes_scope": SIDECAR_BYTES_SCOPE,
                    "sidecar_bytes_hard_limited": False,
                    "vacuum_temp_hard_limited": False,
                    "can_accept_new": bool(can_accept),
                }
            finally:
                if conn is not None:
                    conn.close()

    def set_limits(
        self,
        *,
        max_bytes: Any = _UNSET,
        max_pages: Any = _UNSET,
        insert_headroom_pages: Any = _UNSET,
    ) -> dict[str, Any]:
        if (
            max_bytes is _UNSET
            and max_pages is _UNSET
            and insert_headroom_pages is _UNSET
        ):
            raise ValueError("at least one capacity limit must be provided")
        with self._capacity_lock:
            new_max_bytes = (
                self._max_bytes
                if max_bytes is _UNSET
                else validate_resource_limit(max_bytes, "max_bytes")
            )
            new_max_pages = (
                self._max_pages
                if max_pages is _UNSET
                else validate_resource_limit(max_pages, "max_pages")
            )
            new_headroom = (
                self._insert_headroom_pages
                if insert_headroom_pages is _UNSET
                else validate_reserve_pages(
                    insert_headroom_pages,
                    "insert_headroom_pages",
                )
            )
            if os.path.exists(self._path):
                conn = self._connect(read_only=True)
                try:
                    page_size = int(
                        conn.execute(
                            "PRAGMA page_size"
                        ).fetchone()[0]
                    )
                    page_count = int(
                        conn.execute(
                            "PRAGMA page_count"
                        ).fetchone()[0]
                    )
                finally:
                    conn.close()
            else:
                page_size = (
                    self._page_size_configured
                    if self._page_size_configured is not None
                    else DEFAULT_PAGE_SIZE
                )
                page_count = 0
            capacity = compute_capacity(
                page_size,
                max_bytes=new_max_bytes,
                max_pages=new_max_pages,
                journal_reserve_pages=self._journal_reserve_pages,
            )
            effective = capacity["effective_page_limit"]
            if effective is not None and page_count > effective:
                raise ValueError(
                    "new limit is below current SQLite page count"
                )
            self._max_bytes = new_max_bytes
            self._max_pages = new_max_pages
            self._insert_headroom_pages = new_headroom
            self._capacity_configured = (
                new_max_bytes is not None
                or new_max_pages is not None
            )
            self._capacity_cache = None
            self._capacity_recoveries += 1
        return self.capacity_stats()

    @staticmethod
    def _row_summary(
        conn: sqlite3.Connection, schema: str
    ) -> tuple[int, str]:
        if schema == "v1":
            rows = conn.execute(
                "SELECT request_id, tool_id, fingerprint, phase, "
                "outcome_code FROM tool_requests ORDER BY request_id"
            ).fetchall()
            ownership_index = None
        else:
            rows = conn.execute(
                "SELECT request_id, tool_id, fingerprint, phase, "
                "outcome_code, ownership FROM tool_requests "
                "ORDER BY request_id"
            ).fetchall()
            ownership_index = 5
        digest = hashlib.sha256()
        for row in rows:
            if ownership_index is None:
                request_id, tool_id, fingerprint, phase, outcome_code = row
                ownership = None
            else:
                (
                    request_id,
                    tool_id,
                    fingerprint,
                    phase,
                    outcome_code,
                    ownership,
                ) = row
            if not valid_request_id(request_id):
                raise StoreUntrustedError()
            SqliteStore._validate_row(
                tool_id,
                fingerprint,
                phase,
                outcome_code,
                ownership,
            )
            encoded = json.dumps(
                [
                    request_id,
                    tool_id,
                    fingerprint,
                    phase,
                    outcome_code,
                    ownership,
                ],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            digest.update(len(encoded).to_bytes(4, "big"))
            digest.update(encoded)
        return len(rows), digest.hexdigest()

    def _maintenance_stats_safe(self) -> dict[str, Any]:
        try:
            return self.capacity_stats()
        except (StoreError, sqlite3.Error, OSError) as exc:
            code = (
                exc.code
                if isinstance(exc, StoreError)
                else _map_sqlite_error(exc).code
            )
            sidecars = sidecar_sizes(self._path)
            page_size = (
                self._page_size_configured
                if self._page_size_configured is not None
                else DEFAULT_PAGE_SIZE
            )
            return {
                "path": self._path,
                "exists": os.path.exists(self._path),
                "schema": None,
                "error": code,
                "page_size": page_size,
                "page_count": None,
                "freelist_count": None,
                "db_bytes": file_size(self._path),
                "file_bytes": file_size(self._path),
                "journal_bytes": sidecars["journal"],
                "wal_bytes": sidecars["wal"],
                "shm_bytes": sidecars["shm"],
                "row_count": None,
                "max_bytes": self._max_bytes,
                "max_pages": self._max_pages,
                "journal_reserve_pages": (
                    self._journal_reserve_pages
                ),
                "journal_reserve_bytes": (
                    self._journal_reserve_pages + 1
                )
                * page_size,
                "effective_page_limit": None,
                "can_accept_new": None,
            }

    @staticmethod
    def _sidecar_snapshot(
        stats: dict[str, Any]
    ) -> dict[str, Any]:
        return {
            "journal_bytes": stats.get("journal_bytes"),
            "wal_bytes": stats.get("wal_bytes"),
            "shm_bytes": stats.get("shm_bytes"),
        }

    def maintenance(
        self,
        *,
        vacuum: bool = False,
        clean_sidecars: bool = True,
    ) -> dict[str, Any]:
        """Verify/compact the store without ever deleting sidecar files.

        SQLite owns rollback journal/WAL/SHM lifecycle and hot-journal
        recovery.  Maintenance never unlinks those paths; concurrent writers
        are detected via SQLite locks and reported as a safe busy result
        instead of mutating or racing their files.
        """
        if not isinstance(vacuum, bool) or not isinstance(
            clean_sidecars, bool
        ):
            raise TypeError("maintenance flags must be bool")
        with self._capacity_lock:
            with self._domain_read_lock:
                self._close_domain_read_connection_locked()
            if not os.path.exists(self._path):
                before = self._maintenance_stats_safe()
                return {
                    "schema": before.get("schema"),
                    "status": "ok",
                    "busy": False,
                    "busy_reason": None,
                    "concurrent_change": False,
                    "maintenance_performed": False,
                    "integrity_ok": True,
                    "vacuumed": False,
                    "incremental_vacuum_pages": 0,
                    "rows_before": 0,
                    "rows_after": 0,
                    "row_digest_before": None,
                    "row_digest_after": None,
                    "rows_preserved": True,
                    "before": before,
                    "after": before,
                    "reclaimed_pages": 0,
                    "reclaimed_bytes": 0,
                    "vacuum_temp_space_required_bytes": 0,
                    "sidecars_removed": {},
                    "sidecar_cleanup_skipped": (
                        "delegated_to_sqlite"
                        if clean_sidecars
                        else "disabled"
                    ),
                    "sidecar_handling": "sqlite",
                    "sidecars_before": self._sidecar_snapshot(
                        before
                    ),
                    "sidecars_after": self._sidecar_snapshot(
                        before
                    ),
                }
            before = self._maintenance_stats_safe()
            vacuum_temp_required = 0
            if vacuum:
                page_size_guess = int(
                    self._page_size_configured
                    if self._page_size_configured is not None
                    else DEFAULT_PAGE_SIZE
                )
                reserve_bytes = (
                    self._journal_reserve_pages + 1
                ) * page_size_guess
                vacuum_temp_required = (
                    max(
                        file_size(self._path),
                        page_size_guess,
                    )
                    * 2
                    + reserve_bytes
                )
                if free_disk_bytes(self._path) < vacuum_temp_required:
                    raise StoreUnavailableError(
                        "insufficient temporary disk space for VACUUM"
                    )
            sidecar_cleanup_skipped = (
                "delegated_to_sqlite"
                if clean_sidecars
                else "disabled"
            )

            def build_result(
                *,
                status: str,
                busy: bool,
                busy_reason: str | None,
                concurrent_change: bool,
                maintenance_performed: bool,
                integrity_ok: bool | None,
                vacuumed: bool,
                incremental_pages: int,
                rows_before: int | None,
                rows_after: int | None,
                digest_before: str | None,
                digest_after: str | None,
                rows_preserved: bool | None,
                after_stats: dict[str, Any],
            ) -> dict[str, Any]:
                before_pages = before.get("page_count")
                after_pages = after_stats.get("page_count")
                before_bytes = before.get("file_bytes")
                after_bytes = after_stats.get("file_bytes")
                reclaimed_pages = (
                    max(0, int(before_pages) - int(after_pages))
                    if isinstance(before_pages, int)
                    and isinstance(after_pages, int)
                    else 0
                )
                reclaimed_bytes = (
                    max(0, int(before_bytes) - int(after_bytes))
                    if isinstance(before_bytes, int)
                    and isinstance(after_bytes, int)
                    else 0
                )
                return {
                    "schema": after_stats.get(
                        "schema", before.get("schema")
                    ),
                    "status": status,
                    "busy": busy,
                    "busy_reason": busy_reason,
                    "concurrent_change": concurrent_change,
                    "maintenance_performed": maintenance_performed,
                    "integrity_ok": integrity_ok,
                    "vacuumed": vacuumed,
                    "incremental_vacuum_pages": incremental_pages,
                    "rows_before": rows_before,
                    "rows_after": rows_after,
                    "row_digest_before": digest_before,
                    "row_digest_after": digest_after,
                    "rows_preserved": rows_preserved,
                    "before": before,
                    "after": after_stats,
                    "reclaimed_pages": reclaimed_pages,
                    "reclaimed_bytes": reclaimed_bytes,
                    "vacuum_temp_space_required_bytes": (
                        vacuum_temp_required
                    ),
                    "sidecars_removed": {},
                    "sidecar_cleanup_skipped": (
                        sidecar_cleanup_skipped
                    ),
                    "sidecar_handling": "sqlite",
                    "sidecars_before": self._sidecar_snapshot(
                        before
                    ),
                    "sidecars_after": self._sidecar_snapshot(
                        after_stats
                    ),
                }

            def busy_result(
                *,
                vacuumed: bool,
                maintenance_performed: bool,
                rows_before: int | None = None,
                digest_before: str | None = None,
                rows_after: int | None = None,
                digest_after: str | None = None,
            ) -> dict[str, Any]:
                after = self._maintenance_stats_safe()
                return build_result(
                    status="busy",
                    busy=True,
                    busy_reason="database is busy or locked",
                    concurrent_change=False,
                    maintenance_performed=maintenance_performed,
                    integrity_ok=None,
                    vacuumed=vacuumed,
                    incremental_pages=0,
                    rows_before=rows_before,
                    rows_after=rows_after,
                    digest_before=digest_before,
                    digest_after=digest_after,
                    rows_preserved=None,
                    after_stats=after,
                )

            conn: sqlite3.Connection | None = None
            if not vacuum:
                try:
                    conn = self._connect()
                    schema = self._ensure_schema(
                        conn, create=False
                    )
                    conn.execute("BEGIN IMMEDIATE")
                    integrity = conn.execute(
                        "PRAGMA integrity_check"
                    ).fetchone()
                    if integrity is None or integrity[0] != "ok":
                        raise StoreUntrustedError()
                    if schema == "empty":
                        conn.execute("ROLLBACK")
                        conn.close()
                        conn = None
                        after = self._maintenance_stats_safe()
                        self._note_capacity_health(None)
                        return build_result(
                            status="ok",
                            busy=False,
                            busy_reason=None,
                            concurrent_change=False,
                            maintenance_performed=True,
                            integrity_ok=True,
                            vacuumed=False,
                            incremental_pages=0,
                            rows_before=0,
                            rows_after=0,
                            digest_before=None,
                            digest_after=None,
                            rows_preserved=True,
                            after_stats=after,
                        )
                    rows_before, digest_before = (
                        self._row_summary(conn, schema)
                    )
                    incremental_pages = 0
                    freelist_before = int(
                        conn.execute(
                            "PRAGMA freelist_count"
                        ).fetchone()[0]
                    )
                    auto_vacuum = int(
                        conn.execute(
                            "PRAGMA auto_vacuum"
                        ).fetchone()[0]
                    )
                    if freelist_before > 0 and auto_vacuum == 2:
                        conn.execute("PRAGMA incremental_vacuum")
                        freelist_after = int(
                            conn.execute(
                                "PRAGMA freelist_count"
                            ).fetchone()[0]
                        )
                        incremental_pages = max(
                            0, freelist_before - freelist_after
                        )
                    rows_after, digest_after = (
                        self._row_summary(conn, schema)
                    )
                    if (
                        rows_after != rows_before
                        or digest_after != digest_before
                    ):
                        raise StoreUntrustedError()
                    conn.execute(
                        "COMMIT"
                        if incremental_pages > 0
                        else "ROLLBACK"
                    )
                    conn.close()
                    conn = None
                except StoreError as exc:
                    if conn is not None:
                        try:
                            conn.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                        try:
                            conn.close()
                        except sqlite3.Error:
                            pass
                    self._note_capacity_health(exc.code)
                    raise
                except (sqlite3.Error, OSError) as exc:
                    if conn is not None:
                        try:
                            conn.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                        try:
                            conn.close()
                        except sqlite3.Error:
                            pass
                    if is_busy_error(exc):
                        return busy_result(
                            vacuumed=False,
                            maintenance_performed=False,
                        )
                    mapped = _map_sqlite_error(exc)
                    self._note_capacity_health(mapped.code)
                    raise mapped from None
                after = self._maintenance_stats_safe()
                self._note_capacity_health(None)
                return build_result(
                    status="ok",
                    busy=False,
                    busy_reason=None,
                    concurrent_change=False,
                    maintenance_performed=True,
                    integrity_ok=True,
                    vacuumed=False,
                    incremental_pages=incremental_pages,
                    rows_before=rows_before,
                    rows_after=rows_after,
                    digest_before=digest_before,
                    digest_after=digest_after,
                    rows_preserved=True,
                    after_stats=after,
                )

            # VACUUM cannot run inside a transaction. Take locked stable
            # before/after snapshots and report concurrent changes truthfully.
            rows_before: int | None = None
            digest_before: str | None = None
            try:
                conn = self._connect()
                schema = self._ensure_schema(
                    conn, create=False
                )
                conn.execute("BEGIN IMMEDIATE")
                integrity = conn.execute(
                    "PRAGMA integrity_check"
                ).fetchone()
                if integrity is None or integrity[0] != "ok":
                    raise StoreUntrustedError()
                if schema == "empty":
                    rows_before, digest_before = 0, None
                else:
                    rows_before, digest_before = (
                        self._row_summary(conn, schema)
                    )
                conn.execute("ROLLBACK")
                conn.close()
                conn = None
            except StoreError as exc:
                if conn is not None:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass
                self._note_capacity_health(exc.code)
                raise
            except (sqlite3.Error, OSError) as exc:
                if conn is not None:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass
                if is_busy_error(exc):
                    return busy_result(
                        vacuumed=False,
                        maintenance_performed=False,
                    )
                mapped = _map_sqlite_error(exc)
                self._note_capacity_health(mapped.code)
                raise mapped from None

            conn = None
            try:
                conn = self._connect()
                conn.execute("VACUUM")
                conn.close()
                conn = None
            except StoreError as exc:
                if conn is not None:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass
                self._note_capacity_health(exc.code)
                raise
            except (sqlite3.Error, OSError) as exc:
                if conn is not None:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass
                if is_busy_error(exc):
                    return busy_result(
                        vacuumed=False,
                        maintenance_performed=False,
                        rows_before=rows_before,
                        digest_before=digest_before,
                    )
                mapped = _map_sqlite_error(exc)
                self._note_capacity_health(mapped.code)
                raise mapped from None

            rows_after: int | None = None
            digest_after: str | None = None
            try:
                conn = self._connect()
                schema = self._ensure_schema(
                    conn, create=False
                )
                conn.execute("BEGIN IMMEDIATE")
                integrity = conn.execute(
                    "PRAGMA integrity_check"
                ).fetchone()
                if integrity is None or integrity[0] != "ok":
                    raise StoreUntrustedError()
                if schema == "empty":
                    rows_after, digest_after = 0, None
                else:
                    rows_after, digest_after = (
                        self._row_summary(conn, schema)
                    )
                conn.execute("ROLLBACK")
                conn.close()
                conn = None
            except StoreError as exc:
                if conn is not None:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass
                self._note_capacity_health(exc.code)
                raise
            except (sqlite3.Error, OSError) as exc:
                if conn is not None:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass
                if is_busy_error(exc):
                    return busy_result(
                        vacuumed=True,
                        maintenance_performed=True,
                        rows_before=rows_before,
                        digest_before=digest_before,
                    )
                mapped = _map_sqlite_error(exc)
                self._note_capacity_health(mapped.code)
                raise mapped from None

            concurrent_change = (
                rows_after != rows_before
                or digest_after != digest_before
            )
            after = self._maintenance_stats_safe()
            self._note_capacity_health(None)
            if concurrent_change:
                return build_result(
                    status="concurrent_change",
                    busy=False,
                    busy_reason=None,
                    concurrent_change=True,
                    maintenance_performed=True,
                    integrity_ok=True,
                    vacuumed=True,
                    incremental_pages=0,
                    rows_before=rows_before,
                    rows_after=rows_after,
                    digest_before=digest_before,
                    digest_after=digest_after,
                    rows_preserved=False,
                    after_stats=after,
                )
            return build_result(
                status="ok",
                busy=False,
                busy_reason=None,
                concurrent_change=False,
                maintenance_performed=True,
                integrity_ok=True,
                vacuumed=True,
                incremental_pages=0,
                rows_before=rows_before,
                rows_after=rows_after,
                digest_before=digest_before,
                digest_after=digest_after,
                rows_preserved=True,
                after_stats=after,
            )

    @staticmethod
    def _validate_key_inputs(
        request_id: str, tool_id: str, fingerprint: str
    ) -> None:
        if not valid_request_id(request_id) or not valid_identifier(tool_id):
            raise ValueError("invalid request or tool identifier")
        if not isinstance(fingerprint, str) or not _FINGERPRINT_RE.fullmatch(
            fingerprint
        ):
            raise ValueError("invalid fingerprint digest")

    @staticmethod
    def _validate_lookup_inputs(request_id: str, tool_id: str) -> None:
        if not valid_request_id(request_id) or not valid_identifier(tool_id):
            raise ValueError("invalid request or tool identifier")

    @staticmethod
    def _validate_row(
        tool_id: Any,
        fingerprint: Any,
        phase: Any,
        outcome_code: Any,
        ownership: Any = None,
    ) -> None:
        if ownership not in (None, "unmanaged", "managed"):
            raise StoreUntrustedError()
        if not valid_identifier(tool_id):
            raise StoreUntrustedError()
        if not isinstance(fingerprint, str) or not _FINGERPRINT_RE.fullmatch(
            fingerprint
        ):
            raise StoreUntrustedError()
        if phase == "claimed":
            if outcome_code is not None:
                raise StoreUntrustedError()
            return
        if phase != "terminal":
            raise StoreUntrustedError()
        if not isinstance(outcome_code, str) or outcome_code not in TERMINAL_OUTCOME_CODES:
            raise StoreUntrustedError()
