"""Host-only, conservative, auditable dual-store reconciliation.

The host SQLite request store is the authority for host-owned terminal
outcomes.  Cold history is a summary replica that may still contain a
``claimed`` row after a crash between the host terminal write and the cold
finish write.  This module repairs only that exact, fully-matching case and
only when explicitly requested with ``apply=True``.  Preview is the default
and performs read-only inspection.

Trust boundary
--------------
Both stores must carry an active, mutually committed persistent domain
binding; preview and apply revalidate that binding and the exact locked row
identity before and during repair.  Keep both files in one trusted host
domain, never expose this module through Core/IPC, and do not use it to
reconstruct deleted or externally supplied evidence.  Local checks do not
defend against an adversarial process modifying the files concurrently with
unrestricted filesystem access.
"""

from __future__ import annotations

import os
import sqlite3
from typing import Any, Iterable

from .capacity import is_busy_error
from .domain_binding import (
    DOMAIN_ROLE_HISTORY,
    DOMAIN_ROLE_HOST,
    DomainBindingRecord,
    _pair_records_active,
    _raw_inspect_domain,
    inspect_runtime_domain,
    _read_host_record_on_conn,
    _read_history_record_for_lock,
    _read_history_record_on_conn,
    _record_matches,
)
from .history_store import (
    SqliteHistoryStore,
    _HISTORY_COLUMNS_V2,
    _RECLAIMED_SUMMARY_MESSAGE,
    _has_local_guard,
)
from .models import (
    TERMINAL_OUTCOME_STATUS,
    valid_identifier,
    valid_request_id,
)
from .store import (
    SqliteStore,
    StoreError,
    StoreUntrustedError,
)

_DEFAULT_LIMIT = 256
_MAX_LIMIT = 1024
_MAX_INT64 = (1 << 63) - 1
_CURSOR_PREFIX = "rc1"
_HOST_LOCKED_AUTHORITY = object()


class _DomainChangedDuringRepair(Exception):
    pass


def _validate_offset(value: Any, name: str = "offset") -> int:
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or value < 0
        or value > _MAX_INT64
    ):
        raise ValueError(
            f"{name} must be a non-negative 64-bit integer"
        )
    return value


def _encode_cursor(
    host_consumed: int,
    history_consumed: int,
    merged_consumed: int,
) -> str:
    # Desensitized numeric cursor: no request ids, tools, fingerprints,
    # bindings, permissions or paths are included.
    return (
        f"{_CURSOR_PREFIX}:{host_consumed}:"
        f"{history_consumed}:{merged_consumed}"
    )


def _decode_cursor(token: str) -> tuple[int, int, int]:
    parts = token.split(":")
    if len(parts) != 4 or parts[0] != _CURSOR_PREFIX:
        raise ValueError("invalid after cursor")
    values: list[int] = []
    for part in parts[1:]:
        if not part or not part.isdigit() or len(part) > 19:
            raise ValueError("invalid after cursor")
        value = int(part)
        if value > _MAX_INT64:
            raise ValueError("invalid after cursor")
        values.append(value)
    return values[0], values[1], values[2]


def _raw_snapshot(raw: Any) -> tuple[Any, ...]:
    """Complete validated cold-row snapshot compare key."""
    return (
        raw.request_id,
        raw.tool_id,
        raw.fingerprint,
        raw.ownership,
        raw.manager_binding,
        raw.grant_binding,
        raw.required_permissions,
        raw.receipt_status,
        raw.receipt_code,
        raw.receipt_message,
        raw.reclaimed,
        raw.cancel_requested,
        raw.completed_seq,
        raw.source,
        raw.claim_token_hash,
        raw.terminal_padding,
        raw.claimed,
    )


class _MergedIdStream:
    """Bounded-memory sorted merge over two per-store LIMIT/OFFSET streams.

    Each side keeps only a bounded lookahead buffer and its consumed-row
    offset.  Offsets advance only when an id is actually consumed, so a
    cursor at a page boundary never loses or duplicates a pending lookahead
    id; the next page queries ``OFFSET consumed`` on each side directly.
    Duplicate ids present on both sides are consumed once from each side and
    emitted once.
    """

    def __init__(
        self,
        store: Any,
        *,
        offset: int,
        chunk: int,
    ) -> None:
        self._store = store
        self.offset = offset
        self._chunk = chunk
        self._buffer: list[str] = []
        self._index = 0

    def _peek(self) -> str | None:
        if self._index >= len(self._buffer):
            self._buffer = self._store._reconcile_list_ids_offset(
                self.offset, self._chunk
            )
            self._index = 0
            if not self._buffer:
                return None
        return self._buffer[self._index]

    def _consume(self) -> str | None:
        value = self._peek()
        if value is None:
            return None
        self._index += 1
        self.offset += 1
        return value


def _merge_consume_one(
    host_stream: _MergedIdStream,
    history_stream: _MergedIdStream,
) -> str | None:
    host_id = host_stream._peek()
    history_id = history_stream._peek()
    if host_id is None and history_id is None:
        return None
    if host_id is not None and (
        history_id is None or host_id < history_id
    ):
        host_stream._consume()
        return host_id
    if history_id is not None and (
        host_id is None or history_id < host_id
    ):
        history_stream._consume()
        return history_id
    # Same id on both sides: consume both raw streams, emit once.
    host_stream._consume()
    history_stream._consume()
    return host_id


def _empty_report(*, apply: bool, limit: int) -> dict[str, Any]:
    return {
        "tool": "dual_store_reconcile",
        "schema_version": 1,
        "status": "ok",
        "mode": "apply" if apply else "preview",
        "apply_requested": bool(apply),
        "read_only": not apply,
        "applied": False,
        "authority": "host_sqlite_terminal",
        "pairing": "persistent_domain_binding_v1",
        "domain_binding": None,
        "scan": {
            "limit": limit,
            "offset": None,
            "scanned": 0,
            "truncated": False,
            "next_offset": None,
            "next_cursor": None,
            "scope": "scan",
        },
        "counts": {
            "consistent": 0,
            "repairable": 0,
            "repaired": 0,
            "skipped_total": 0,
            "skipped": {},
        },
        "entries": [],
        "errors": [],
    }


def _validate_common(
    host_store: Any,
    history_store: Any,
    *,
    apply: Any,
    request_ids: Any,
    limit: Any,
    offset: Any,
    after: Any,
) -> list[str] | None:
    if not isinstance(host_store, SqliteStore):
        raise TypeError("host_store must be a SqliteStore")
    if not isinstance(history_store, SqliteHistoryStore):
        raise TypeError("history_store must be a SqliteHistoryStore")
    if not isinstance(apply, bool):
        raise TypeError("apply must be a bool")
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or limit < 1
        or limit > _MAX_LIMIT
    ):
        raise ValueError(
            f"limit must be between 1 and {_MAX_LIMIT}"
        )
    _validate_offset(offset)
    if after is not None:
        if request_ids is not None:
            raise ValueError(
                "after cursor cannot be combined with request_ids"
            )
        if offset:
            raise ValueError(
                "after cursor cannot be combined with offset"
            )
        if not isinstance(after, str):
            raise ValueError("invalid after cursor")
        if after.startswith(_CURSOR_PREFIX + ":"):
            _decode_cursor(after)
        elif after.startswith("offset:"):
            # Legacy unpublished single-offset token: interpreted as a
            # merged skip index over the same bounded-memory merge stream.
            suffix = after[7:]
            if (
                not suffix
                or not suffix.isdigit()
                or len(suffix) > 19
            ):
                raise ValueError("invalid after cursor")
            if int(suffix) > _MAX_INT64:
                raise ValueError("invalid after cursor")
        elif not valid_request_id(after):
            raise ValueError("invalid after cursor")
    if request_ids is not None and offset:
        raise ValueError(
            "offset pagination cannot be combined with request_ids"
        )
    host_path = os.path.abspath(host_store.path)
    history_path = os.path.abspath(history_store.path)
    if os.path.realpath(host_path) == os.path.realpath(history_path):
        raise ValueError(
            "host and history stores must be distinct files"
        )
    try:
        host_stat = os.stat(host_path)
        history_stat = os.stat(history_path)
    except OSError:
        host_stat = history_stat = None
    if host_stat is not None and history_stat is not None:
        if (
            host_stat.st_dev == history_stat.st_dev
            and host_stat.st_ino == history_stat.st_ino
        ):
            raise ValueError(
                "host and history stores must be distinct files"
            )
    if request_ids is None:
        return None
    if isinstance(request_ids, (str, bytes)) or not isinstance(
        request_ids, Iterable
    ):
        raise TypeError(
            "request_ids must be an iterable of request identifiers"
        )
    unique: list[str] = []
    seen: set[str] = set()
    iterator = iter(request_ids)
    consumed = 0
    while True:
        try:
            request_id = next(iterator)
        except StopIteration:
            break
        consumed += 1
        # Bound actual iterable consumption, not just unique output count.
        if consumed > limit:
            raise ValueError(
                "request_ids exceeds bounded scan limit"
            )
        if not isinstance(request_id, str) or not valid_request_id(
            request_id
        ):
            raise ValueError("invalid request identifier")
        if request_id not in seen:
            seen.add(request_id)
            unique.append(request_id)
    return sorted(unique)


def _entry(
    request_id: str,
    ownership: str,
    *,
    visible_id: bool,
    category: str,
    action: str,
) -> dict[str, Any]:
    # Request IDs are echoed only when both host and v2 cold history jointly
    # determine unmanaged ownership.  Managed, legacy, single-sided missing
    # and ambiguous entries are redacted.  Tool ids, fingerprints, permission
    # snapshots, bindings, grants, tokens and results are never included.
    return {
        "request_id": request_id if visible_id else None,
        "ownership": ownership,
        "category": category,
        "action": action,
    }


def _classify(
    host_row: Any,
    history_schema: str,
    raw: Any,
    *,
    guard_active: bool,
) -> tuple[str, str, str]:
    """Return (category, action, reason) for one preview/read check.

    ``action`` is ``none`` for consistent/skip entries and ``would_repair``
    for the single safe repair candidate.  Managed values are only compared
    in memory and never returned.
    """

    if host_row is None and raw is None:
        return ("missing_both", "skipped", "missing_both")
    if host_row is None:
        ownership = (
            raw.ownership
            if raw is not None
            and raw.ownership in ("unmanaged", "managed")
            else "unknown"
        )
        return ("host_missing", "skipped", f"host_missing:{ownership}")
    if host_row.ownership not in ("unmanaged", "managed"):
        return ("legacy_host_entry", "skipped", "legacy_host_entry")
    if raw is None:
        return (
            "history_missing",
            "skipped",
            f"history_missing:{host_row.ownership}",
        )
    if history_schema != "v2":
        return ("legacy_history_schema", "skipped", "legacy_history_schema")
    if raw.ownership != host_row.ownership:
        return ("ownership_mismatch", "skipped", "ownership_mismatch")
    if raw.tool_id != host_row.tool_id:
        return ("tool_mismatch", "skipped", "tool_mismatch")
    if raw.fingerprint != host_row.fingerprint:
        return (
            "fingerprint_mismatch",
            "skipped",
            "fingerprint_mismatch",
        )
    if host_row.phase == "claimed":
        if raw.claimed:
            return (
                "both_unresolved",
                "skipped",
                "both_unresolved",
            )
        if raw.receipt_status == "unknown":
            return (
                "explicit_unknown_preserved",
                "skipped",
                "explicit_unknown_preserved",
            )
        return (
            "host_claimed_history_determined",
            "skipped",
            "host_claimed_history_determined",
        )
    if host_row.phase != "terminal":
        return ("invalid_host_phase", "skipped", "invalid_host_phase")
    outcome = host_row.outcome_code
    if outcome not in TERMINAL_OUTCOME_STATUS:
        return (
            "invalid_host_outcome",
            "skipped",
            "invalid_host_outcome",
        )
    if raw.claimed:
        if guard_active:
            return (
                "active_execution",
                "skipped",
                "active_execution",
            )
        return ("repairable", "would_repair", "repairable")
    if raw.receipt_status == "unknown":
        return (
            "explicit_unknown_preserved",
            "skipped",
            "explicit_unknown_preserved",
        )
    if raw.receipt_status == "terminal_summary":
        if raw.receipt_code == outcome:
            return ("consistent", "none", "consistent")
        return (
            "terminal_outcome_conflict",
            "skipped",
            "terminal_outcome_conflict",
        )
    if raw.receipt_status == "conflict":
        return (
            "history_conflict_preserved",
            "skipped",
            "history_conflict_preserved",
        )
    if raw.receipt_status == "storage_error":
        return (
            "history_storage_error_preserved",
            "skipped",
            "history_storage_error_preserved",
        )
    return (
        "unexpected_history_status",
        "skipped",
        "unexpected_history_status",
    )


def _blocked(
    report: dict[str, Any],
    *,
    status: str,
    code: str,
    busy: bool = False,
) -> dict[str, Any]:
    report["status"] = status
    report["error_code"] = code
    report["busy"] = bool(busy)
    report["applied"] = bool(report["counts"]["repaired"] > 0)
    report["errors"].append(
        {"code": code, **({"busy": True} if busy else {})}
    )
    return report


def _apply_host_terminal_claim_locked(
    history_store: SqliteHistoryStore,
    *,
    authority: object,
    request_id: str,
    expected_tool_id: str,
    expected_fingerprint: str,
    expected_ownership: str,
    expected_outcome_code: str,
    expected_raw_snapshot: tuple[Any, ...],
    expected_domain_host: DomainBindingRecord,
    expected_domain_history: DomainBindingRecord,
) -> str:
    """Internal repair primitive; the only caller is
    ``reconcile_dual_stores`` while the authoritative host row is re-read
    and write-locked in ``BEGIN IMMEDIATE``.

    It revalidates the cold schema inside its own write transaction, proves
    no active claim guard exists with the exclusive guard lock, re-reads the
    claimed row, verifies tool/full-fingerprint/ownership against the locked
    host values, and performs only the exact same-payload-size terminal
    update.  It never executes handlers, deletes rows, creates identities,
    or overwrites non-claimed evidence.
    """
    if authority is not _HOST_LOCKED_AUTHORITY:
        raise StoreUntrustedError()
    if (
        not isinstance(expected_raw_snapshot, tuple)
        or len(expected_raw_snapshot) != 17
    ):
        raise StoreUntrustedError()
    if not valid_request_id(request_id):
        raise ValueError("invalid request identifier")
    if not valid_identifier(expected_tool_id):
        raise ValueError("invalid tool identifier")
    if not isinstance(expected_fingerprint, str) or not (
        len(expected_fingerprint) == 64
        and all(
            char in "0123456789abcdef"
            for char in expected_fingerprint
        )
    ):
        raise ValueError("invalid fingerprint")
    if expected_ownership not in ("unmanaged", "managed"):
        raise ValueError("invalid ownership")
    if expected_outcome_code not in TERMINAL_OUTCOME_STATUS:
        raise ValueError("unsupported terminal outcome code")
    if (
        not isinstance(expected_domain_host, DomainBindingRecord)
        or not isinstance(expected_domain_history, DomainBindingRecord)
        or expected_domain_host.role != DOMAIN_ROLE_HOST
        or expected_domain_history.role != DOMAIN_ROLE_HISTORY
        or expected_domain_host.state != "active"
        or expected_domain_history.state != "active"
        or not _pair_records_active(
            expected_domain_host, expected_domain_history
        )
    ):
        raise StoreUntrustedError()
    cancel_requested = expected_outcome_code in (
        "CANCELLED",
        "PLUGIN_STOPPED",
    )
    with history_store._lock:
        history_store._require_file()
        if history_store._claim_guards or _has_local_guard(
            history_store._path
        ):
            return "active"
        exclusive_fd: int | None = None
        conn: sqlite3.Connection | None = None
        try:
            exclusive_fd = history_store._acquire_guard_lock(
                exclusive=True, blocking=False
            )
            if exclusive_fd is None:
                return "active"
            if history_store._claim_guards or _has_local_guard(
                history_store._path
            ):
                return "active"
            conn = history_store._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                schema = history_store._ensure_schema(
                    conn, create=False, force=True
                )
                if schema == "v1":
                    conn.execute("ROLLBACK")
                    return "legacy_history_schema"
                if schema == "empty":
                    conn.execute("ROLLBACK")
                    return "missing"
                if schema != "v2":
                    conn.execute("ROLLBACK")
                    return "legacy_history_schema"
                locked_history_domain = (
                    _read_history_record_on_conn(conn)
                )
                if (
                    not _record_matches(
                        locked_history_domain,
                        expected_domain_history,
                    )
                    or not _pair_records_active(
                        expected_domain_host,
                        locked_history_domain,
                    )
                ):
                    conn.execute("ROLLBACK")
                    return "domain_changed"
                row = conn.execute(
                    "SELECT "
                    + ", ".join(_HISTORY_COLUMNS_V2)
                    + " FROM cold_history WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
                if row is None:
                    conn.execute("ROLLBACK")
                    return "missing"
                raw = history_store._decode_raw_row(
                    row, expect_v2=True
                )
                if not raw.claimed:
                    conn.execute("ROLLBACK")
                    return "not_claimed"
                # Full pre-transaction cold row snapshot must still match
                # inside the final locked transaction: a concurrent change
                # to token hash, manager/grant binding, source, permissions,
                # receipt metadata or padding identity is never overwritten
                # using stale pre-read values.
                if _raw_snapshot(raw) != expected_raw_snapshot:
                    conn.execute("ROLLBACK")
                    return "changed"
                if (
                    raw.tool_id != expected_tool_id
                    or raw.fingerprint != expected_fingerprint
                    or raw.ownership != expected_ownership
                ):
                    conn.execute("ROLLBACK")
                    return "mismatch"
                if not history_store._update_claimed_row_locked(
                    conn,
                    row,
                    raw,
                    receipt_status="terminal_summary",
                    receipt_code=expected_outcome_code,
                    receipt_message=_RECLAIMED_SUMMARY_MESSAGE,
                    cancel_requested=cancel_requested,
                    completed_seq=None,
                ):
                    conn.execute("ROLLBACK")
                    return "conflict"
                conn.execute("COMMIT")
                history_store._reliable_reconciled_total += 1
                history_store._adjust_stats_count_locked("claimed", -1)
                history_store._adjust_stats_count_locked(
                    "terminal_summary", 1
                )
                history_store._note_health_error(None)
                return "updated"
            except StoreError:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
            except (sqlite3.Error, OSError) as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                if is_busy_error(exc):
                    return "busy"
                raise history_store._map_error(exc) from None
        except StoreError as exc:
            history_store._note_health_error(exc.code)
            raise
        except (sqlite3.Error, OSError) as exc:
            if is_busy_error(exc):
                return "busy"
            mapped = history_store._map_error(exc)
            history_store._note_health_error(mapped.code)
            raise mapped from None
        finally:
            if exclusive_fd is not None:
                history_store._release_guard_fd(exclusive_fd)
            if conn is not None:
                try:
                    history_store._release_connection(conn)
                except sqlite3.Error:
                    pass


def _record_entry(
    report: dict[str, Any],
    request_id: str,
    ownership: str,
    visible_id: bool,
    *,
    category: str,
    action: str,
    reason: str,
) -> None:
    report["entries"].append(
        _entry(
            request_id,
            ownership,
            visible_id=visible_id,
            category=category,
            action=action,
        )
    )
    counts = report["counts"]
    if category == "consistent":
        counts["consistent"] += 1
    elif category == "repairable":
        counts["repairable"] += 1
        if action == "repaired":
            counts["repaired"] += 1
        elif action == "would_repair":
            pass
        else:
            counts["skipped_total"] += 1
            skipped = counts["skipped"]
            skipped[reason] = skipped.get(reason, 0) + 1
    else:
        counts["skipped_total"] += 1
        skipped = counts["skipped"]
        skipped[reason] = skipped.get(reason, 0) + 1


def _visible_ownership(
    host_row: Any, history_schema: str, raw: Any
) -> tuple[str, bool]:
    host_ownership = getattr(host_row, "ownership", None)
    raw_ownership = getattr(raw, "ownership", None)
    if (
        host_ownership == "managed"
        or raw_ownership == "managed"
    ):
        return ("managed", False)
    if (
        history_schema == "v2"
        and host_row is not None
        and raw is not None
        and host_ownership == "unmanaged"
        and raw_ownership == "unmanaged"
    ):
        return ("unmanaged", True)
    return ("unknown", False)


def reconcile_dual_stores(
    host_store: SqliteStore,
    history_store: SqliteHistoryStore,
    *,
    apply: bool = False,
    request_ids: Iterable[str] | None = None,
    limit: int = _DEFAULT_LIMIT,
    offset: int = 0,
    after: str | None = None,
) -> dict[str, Any]:
    """Preview or explicitly repair safe dual-store inconsistency.

    Default (``apply=False``) is a read-only preview: no rows are modified,
    no handler runs, and no lock file is created.  With ``apply=True`` the
    only permitted mutation is converting a fully-matching cold ``claimed``
    row to ``terminal_summary`` when the paired host SQLite row is already
    an authoritative terminal outcome and an exclusive guard proves no
    active claim execution.  Every other state is reported and preserved.
    ``apply_requested`` distinguishes a requested apply from ``applied``
    (actual mutation count > 0); repeated apply is idempotent.

    Scanning is bounded per page and can be continued without leaking
    managed identities via the desensitized ``rc1:<host>:<history>:<merged>``
    cursor in ``scan.next_cursor`` (also accepted through ``after``) within a
    stable maintenance window.  Each side is read with SQL ORDER BY
    LIMIT/OFFSET from its consumed-row offset, merged in bounded memory with
    cross-store de-duplication and single-sided records preserved.  A
    numeric starting ``offset`` is supported without a 4096 cap by streaming
    the same bounded merge from zero; ``offset`` remains a convenience/
    compatibility input and ``next_cursor`` is the persistent cursor.  A
    legacy non-token ``after`` request id remains supported for callers that
    already know an unmanaged id.  Request IDs are echoed only when both
    host and v2 cold history jointly determine unmanaged ownership.  Tool
    ids, fingerprints, bindings, permissions, tokens, arguments, results,
    managed ids and paths are never reported.
    """

    explicit_ids = _validate_common(
        host_store,
        history_store,
        apply=apply,
        request_ids=request_ids,
        limit=limit,
        offset=offset,
        after=after,
    )
    report = _empty_report(apply=apply, limit=limit)
    binding_snapshot, initial_host_domain, initial_history_domain = (
        _raw_inspect_domain(host_store, history_store)
    )
    report["domain_binding"] = binding_snapshot
    if not binding_snapshot.get("active"):
        code = binding_snapshot.get("error_code")
        if code not in ("STORE_UNTRUSTED", "STORAGE_UNAVAILABLE"):
            code = "STORE_UNTRUSTED"
        report["status"] = (
            "busy" if binding_snapshot.get("status") == "busy" else "blocked"
        )
        report["error_code"] = code
        report["busy"] = bool(binding_snapshot.get("status") == "busy")
        report["errors"].append(
            {
                "code": code,
                "reason": "domain_binding_required",
                **(
                    {"busy": True}
                    if binding_snapshot.get("status") == "busy"
                    else {}
                ),
            }
        )
        return report
    scan_mode: str
    cursor_host = 0
    cursor_history = 0
    cursor_merged = 0
    scan_offset = offset
    if explicit_ids is not None:
        scan_mode = "request_ids"
    elif after is None:
        scan_mode = "offset"
    elif after.startswith(_CURSOR_PREFIX + ":"):
        cursor_host, cursor_history, cursor_merged = (
            _decode_cursor(after)
        )
        scan_mode = "cursor"
    elif after.startswith("offset:"):
        scan_mode = "offset"
        scan_offset = int(after[7:])
    else:
        scan_mode = "raw_after"
    report["scan"]["offset"] = (
        scan_offset if scan_mode == "offset" else None
    )
    try:
        # Existing files must validate strictly read-only: zero-byte,
        # corrupt or unsupported formats are blocked before scan/apply.  A
        # missing host file is a legitimate cold-only scan state (reported as
        # host_missing and never created); the cold history file must exist.
        if os.path.exists(host_store.path):
            host_store._reconcile_validate_existing()
        history_store._reconcile_validate_existing()
        if scan_mode == "request_ids":
            candidate_ids = explicit_ids
            report["scan"]["scope"] = "request_ids"
            report["scan"]["truncated"] = False
            report["scan"]["next_offset"] = None
            report["scan"]["next_cursor"] = None
        elif scan_mode == "raw_after":
            assert isinstance(after, str)
            host_ids = host_store._reconcile_list_ids(
                after, limit + 1
            )
            history_ids = history_store._reconcile_list_ids(
                after, limit + 1
            )
            merged = sorted(set(host_ids) | set(history_ids))
            report["scan"]["truncated"] = len(merged) > limit
            candidate_ids = merged[:limit]
            report["scan"]["next_offset"] = None
            report["scan"]["next_cursor"] = None
        else:
            # Per-store consumed-row offsets with bounded lookahead merge.
            # A cursor records (host_consumed, history_consumed,
            # merged_consumed); SQL LIMIT/OFFSET starts each side directly
            # at its own offset, so memory is O(limit) for any page number.
            if scan_mode == "cursor":
                start_host = cursor_host
                start_history = cursor_history
                skip_count = 0
                merged_before = cursor_merged
            else:
                start_host = 0
                start_history = 0
                skip_count = scan_offset
                merged_before = scan_offset
            chunk_size = min(max(limit + 1, 256), 1025)
            host_stream = _MergedIdStream(
                host_store,
                offset=start_host,
                chunk=chunk_size,
            )
            history_stream = _MergedIdStream(
                history_store,
                offset=start_history,
                chunk=chunk_size,
            )
            skipped = 0
            while skipped < skip_count:
                if (
                    _merge_consume_one(
                        host_stream, history_stream
                    )
                    is None
                ):
                    break
                skipped += 1
            merged_page: list[str] = []
            while len(merged_page) < limit:
                next_id = _merge_consume_one(
                    host_stream, history_stream
                )
                if next_id is None:
                    break
                merged_page.append(next_id)
            truncated = (
                host_stream._peek() is not None
                or history_stream._peek() is not None
            )
            candidate_ids = merged_page
            next_merged = merged_before + len(merged_page)
            report["scan"]["truncated"] = truncated
            report["scan"]["next_offset"] = (
                next_merged if truncated else None
            )
            report["scan"]["next_cursor"] = (
                _encode_cursor(
                    host_stream.offset,
                    history_stream.offset,
                    next_merged,
                )
                if truncated
                else None
            )
        for request_id in candidate_ids:
            report["scan"]["scanned"] += 1
            host_row = host_store._lookup_consistency_for_host(
                request_id
            )
            history_schema, raw = (
                history_store._reconcile_inspect_row(request_id)
            )
            visible_ownership, visible_id = _visible_ownership(
                host_row, history_schema, raw
            )
            guard_needed = bool(
                host_row is not None
                and host_row.phase == "terminal"
                and raw is not None
                and raw.claimed
                and host_row.ownership in ("unmanaged", "managed")
                and raw.ownership == host_row.ownership
                and raw.tool_id == host_row.tool_id
                and raw.fingerprint == host_row.fingerprint
            )
            guard_active = (
                history_store._reconcile_guard_active_peek()
                if guard_needed
                else False
            )
            category, action, reason = _classify(
                host_row,
                history_schema,
                raw,
                guard_active=guard_active,
            )
            if not apply or category != "repairable":
                _record_entry(
                    report,
                    request_id,
                    visible_ownership,
                    visible_id,
                    category=category,
                    action=action,
                    reason=reason,
                )
                continue

            # Explicit apply path: acquire the host write lock first and
            # re-read/revalidate the authoritative host schema and row inside
            # that same transaction.  The cold repair receives only these
            # locked host values; concurrent host writers are blocked until
            # the cold transaction commits and the host transaction unwinds.
            host_conn: sqlite3.Connection | None = None
            repair_result: str | None = None
            revalidated_host: Any = None
            revalidated_schema: str | None = None
            revalidated_raw: Any = None
            revalidated_category = category
            revalidated_reason = reason
            try:
                if os.path.exists(host_store.path):
                    host_conn = host_store._connect()
                    host_conn.execute("BEGIN IMMEDIATE")
                    host_schema = host_store._ensure_schema(
                        host_conn, create=False
                    )
                    revalidated_host = (
                        host_store._reconcile_read_row_on_conn(
                            host_conn,
                            request_id,
                            schema=host_schema,
                        )
                    )
                    locked_host_domain = (
                        _read_host_record_on_conn(host_conn)
                    )
                    locked_history_domain = (
                        _read_history_record_for_lock(history_store)
                    )
                    if (
                        not _pair_records_active(
                            locked_host_domain,
                            locked_history_domain,
                        )
                        or not _record_matches(
                            locked_host_domain,
                            initial_host_domain,
                        )
                        or not _record_matches(
                            locked_history_domain,
                            initial_history_domain,
                        )
                    ):
                        revalidated_category = "domain_binding_mismatch"
                        revalidated_reason = (
                            "domain_binding_changed_during_repair"
                        )
                        revalidated_raw = None
                        revalidated_schema, _ = (
                            history_store._reconcile_inspect_row(
                                request_id
                            )
                        )
                        raise _DomainChangedDuringRepair()
                revalidated_schema, revalidated_raw = (
                    history_store._reconcile_inspect_row(request_id)
                )
                revalidated_visible, revalidated_id = (
                    _visible_ownership(
                        revalidated_host,
                        revalidated_schema,
                        revalidated_raw,
                    )
                )
                visible_ownership = revalidated_visible
                visible_id = revalidated_id
                revalidated_category, _, revalidated_reason = (
                    _classify(
                        revalidated_host,
                        revalidated_schema,
                        revalidated_raw,
                        guard_active=False,
                    )
                )
                if (
                    revalidated_category == "repairable"
                    and revalidated_host is not None
                    and revalidated_raw is not None
                    and revalidated_raw.claimed
                ):
                    if not host_conn.in_transaction:
                        raise StoreUntrustedError()
                    repair_result = (
                        _apply_host_terminal_claim_locked(
                            history_store,
                            authority=_HOST_LOCKED_AUTHORITY,
                            request_id=request_id,
                            expected_tool_id=str(
                                revalidated_host.tool_id
                            ),
                            expected_fingerprint=str(
                                revalidated_host.fingerprint
                            ),
                            expected_ownership=str(
                                revalidated_host.ownership
                            ),
                            expected_outcome_code=str(
                                revalidated_host.outcome_code
                            ),
                            expected_raw_snapshot=_raw_snapshot(
                                revalidated_raw
                            ),
                            expected_domain_host=initial_host_domain,
                            expected_domain_history=initial_history_domain,
                        )
                    )
                    if (
                        repair_result == "updated"
                        and host_conn is not None
                    ):
                        confirm = host_store._reconcile_read_row_on_conn(
                            host_conn,
                            request_id,
                            schema=host_schema,
                        )
                        if (
                            confirm is None
                            or confirm.tool_id
                            != revalidated_host.tool_id
                            or confirm.fingerprint
                            != revalidated_host.fingerprint
                            or confirm.ownership
                            != revalidated_host.ownership
                            or confirm.phase != "terminal"
                            or confirm.outcome_code
                            != revalidated_host.outcome_code
                        ):
                            raise StoreUntrustedError()
            except _DomainChangedDuringRepair:
                if host_conn is not None:
                    try:
                        host_conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                _record_entry(
                    report,
                    request_id,
                    visible_ownership,
                    visible_id,
                    category="domain_binding_mismatch",
                    action="skipped",
                    reason="domain_binding_changed_during_repair",
                )
                report["status"] = "blocked"
                report["error_code"] = "STORE_UNTRUSTED"
                report["errors"].append(
                    {
                        "code": "STORE_UNTRUSTED",
                        "reason": "domain_binding_changed_during_repair",
                    }
                )
                break
            except StoreError:
                if host_conn is not None:
                    try:
                        host_conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                raise
            except sqlite3.Error as exc:
                if host_conn is not None:
                    try:
                        host_conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                if is_busy_error(exc):
                    _record_entry(
                        report,
                        request_id,
                        visible_ownership,
                        visible_id,
                        category="busy",
                        action="skipped",
                        reason="busy",
                    )
                    report["status"] = "busy"
                    report["busy"] = True
                    report["errors"].append(
                        {
                            "code": "STORAGE_UNAVAILABLE",
                            "busy": True,
                        }
                    )
                    break
                raise
            finally:
                if host_conn is not None:
                    try:
                        if host_conn.in_transaction:
                            host_conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    try:
                        host_conn.close()
                    except sqlite3.Error:
                        pass

            if repair_result == "updated":
                _record_entry(
                    report,
                    request_id,
                    visible_ownership,
                    visible_id,
                    category="repairable",
                    action="repaired",
                    reason="repairable",
                )
            elif revalidated_category != "repairable":
                _record_entry(
                    report,
                    request_id,
                    visible_ownership,
                    visible_id,
                    category=revalidated_category,
                    action="skipped"
                    if revalidated_category != "consistent"
                    else "none",
                    reason=revalidated_reason,
                )
            else:
                if repair_result == "busy":
                    _record_entry(
                        report,
                        request_id,
                        visible_ownership,
                        visible_id,
                        category="busy",
                        action="skipped",
                        reason="busy",
                    )
                    report["status"] = "busy"
                    report["busy"] = True
                    report["errors"].append(
                        {
                            "code": "STORAGE_UNAVAILABLE",
                            "busy": True,
                        }
                    )
                    break
                if repair_result == "active":
                    final_category, reason = (
                        "active_execution",
                        "active_execution",
                    )
                elif repair_result in (
                    "not_claimed",
                    "changed",
                ):
                    final_category = "changed_during_repair"
                    reason = "changed_during_repair"
                elif repair_result == "mismatch":
                    final_category = "repair_identity_mismatch"
                    reason = "repair_identity_mismatch"
                elif repair_result == "missing":
                    final_category = "changed_during_repair"
                    reason = "changed_during_repair"
                elif repair_result == "domain_changed":
                    final_category = "domain_binding_mismatch"
                    reason = "domain_binding_changed_during_repair"
                    report["status"] = "blocked"
                    report["error_code"] = "STORE_UNTRUSTED"
                    report["errors"].append(
                        {
                            "code": "STORE_UNTRUSTED",
                            "reason": (
                                "domain_binding_changed_during_repair"
                            ),
                        }
                    )
                elif repair_result == "legacy_history_schema":
                    final_category = "legacy_history_schema"
                    reason = "legacy_history_schema"
                else:
                    final_category = "repair_conflict"
                    reason = "repair_conflict"
                _record_entry(
                    report,
                    request_id,
                    visible_ownership,
                    visible_id,
                    category=final_category,
                    action="skipped",
                    reason=reason,
                )
                if repair_result == "domain_changed":
                    break
        report["applied"] = bool(report["counts"]["repaired"] > 0)
        return report
    except StoreError as exc:
        return _blocked(
            report,
            status="blocked",
            code=exc.code,
            busy=False,
        )
    except (sqlite3.Error, OSError) as exc:
        if is_busy_error(exc):
            return _blocked(
                report,
                status="busy",
                code="STORAGE_UNAVAILABLE",
                busy=True,
            )
        return _blocked(
            report,
            status="blocked",
            code="STORAGE_UNAVAILABLE",
            busy=False,
        )
