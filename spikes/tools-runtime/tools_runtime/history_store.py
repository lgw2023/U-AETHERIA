"""Explicit persistent cold-history tier with bounded SQLite growth."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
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
    TERMINAL_OUTCOME_STATUS,
    valid_identifier,
    valid_request_id,
)
from .store import (
    StoreCapacityError,
    StoreError,
    StoreUnavailableError,
    StoreUntrustedError,
)

_FINGERPRINT_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_BUSY_TIMEOUT_S = float(threading.TIMEOUT_MAX)
_HISTORY_SCHEMA_VERSION = 1
_HISTORY_TABLE_NAME = "cold_history"
_UNSET = object()
_DEFAULT_MAX_PAGE_COUNT = 1073741823

_HISTORY_COLUMNS = (
    "request_id",
    "tool_id",
    "fingerprint",
    "ownership",
    "manager_binding",
    "grant_binding",
    "required_permissions",
    "receipt_status",
    "receipt_code",
    "receipt_message",
    "reclaimed",
    "cancel_requested",
    "completed_seq",
    "source",
)
_SUMMARY_MESSAGE = (
    "Persisted terminal summary; result body is not stored."
)
_RECLAIMED_SUMMARY_MESSAGE = (
    "Terminal summary after result reclamation; result body is not stored."
)
_UNKNOWN_MESSAGE = (
    "Outcome is unknown; no trusted terminal receipt is available."
)
_TERMINAL_WRITE_FAILED_MESSAGE = (
    "Tool outcome is unknown; terminal receipt could not be persisted."
)
_CONFLICT_MESSAGE = (
    "Request ID is already bound to a different request."
)
_STORAGE_MESSAGES = {
    "STORAGE_UNAVAILABLE": (
        "Receipt storage is unavailable; tool was not executed."
    ),
    "STORE_UNTRUSTED": (
        "Receipt storage data is untrusted; tool was not executed."
    ),
    "STORAGE_CAPACITY": (
        "History storage capacity limit is exhausted; "
        "tool was not executed."
    ),
}
_TERMINAL_SUMMARY_MESSAGES = frozenset(
    {_SUMMARY_MESSAGE, _RECLAIMED_SUMMARY_MESSAGE}
)
_HISTORY_TABLE_DDL = (
    "CREATE TABLE cold_history ("
    "request_id TEXT PRIMARY KEY NOT NULL, "
    "tool_id TEXT NOT NULL, "
    "fingerprint BLOB NOT NULL CHECK (length(fingerprint) = 32), "
    "ownership TEXT NOT NULL CHECK (ownership IN ('unmanaged','managed')), "
    "manager_binding BLOB, "
    "grant_binding BLOB, "
    "required_permissions TEXT, "
    "receipt_status TEXT NOT NULL, "
    "receipt_code TEXT NOT NULL, "
    "receipt_message TEXT NOT NULL CHECK ("
    "length(receipt_message) BETWEEN 1 AND 256), "
    "reclaimed INTEGER NOT NULL CHECK (reclaimed IN (0,1)), "
    "cancel_requested INTEGER NOT NULL CHECK (cancel_requested IN (0,1)), "
    "completed_seq INTEGER CHECK ("
    "completed_seq IS NULL OR completed_seq >= 0), "
    "source TEXT NOT NULL CHECK (source IN ('manager','runtime')), "
    "CHECK (("
    "ownership = 'managed' AND manager_binding IS NOT NULL "
    "AND length(manager_binding) = 32 AND grant_binding IS NOT NULL "
    "AND length(grant_binding) = 32"
    ") OR ("
    "ownership = 'unmanaged' AND manager_binding IS NULL "
    "AND grant_binding IS NULL"
    ")), "
    "CHECK (("
    "source = 'manager' AND required_permissions IS NOT NULL"
    ") OR ("
    "source = 'runtime' AND required_permissions IS NULL"
    "))"
    ") WITHOUT ROWID"
)


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def _valid_receipt(
    status: Any, code: Any, message: Any
) -> bool:
    if not isinstance(status, str) or not isinstance(code, str):
        return False
    if (
        not isinstance(message, str)
        or not message
        or len(message) > 256
    ):
        return False
    if status == "terminal_summary":
        return (
            code in TERMINAL_OUTCOME_STATUS
            and message in _TERMINAL_SUMMARY_MESSAGES
        )
    if status == "unknown":
        if code == "OUTCOME_UNKNOWN":
            return message == _UNKNOWN_MESSAGE
        if code == "TERMINAL_WRITE_FAILED":
            return message == _TERMINAL_WRITE_FAILED_MESSAGE
        return False
    if status == "conflict":
        return code == "REQUEST_CONFLICT" and message == _CONFLICT_MESSAGE
    if status == "storage_error":
        return (
            code in _STORAGE_MESSAGES
            and message == _STORAGE_MESSAGES[code]
        )
    return False


def cold_record_matches_host_row(
    cold: ColdHistoryRecord, host: Any
) -> bool:
    """Strictly verify cold and SQLite host evidence describe one identity."""

    if host is None:
        return False
    if cold.ownership != getattr(host, "ownership", None):
        return False
    if cold.ownership not in ("unmanaged", "managed"):
        return False
    if getattr(host, "tool_id", None) != cold.tool_id:
        return False
    if getattr(host, "fingerprint", None) != cold.fingerprint:
        return False
    phase = getattr(host, "phase", None)
    outcome = getattr(host, "outcome_code", None)
    if phase == "terminal":
        return (
            cold.receipt_status == "terminal_summary"
            and outcome in TERMINAL_OUTCOME_STATUS
            and cold.receipt_code == outcome
        )
    if phase == "claimed":
        return (
            cold.receipt_status == "unknown"
            and cold.receipt_code
            in ("OUTCOME_UNKNOWN", "TERMINAL_WRITE_FAILED")
            and outcome is None
        )
    return False


@dataclass(frozen=True)
class ColdHistoryRecord:
    """One immutable terminal-history tombstone; never parameters/results."""

    request_id: str
    tool_id: str
    fingerprint: str
    ownership: str
    manager_binding: bytes | None
    grant_binding: bytes | None
    required_permissions: frozenset[str] | None
    receipt_status: str
    receipt_code: str
    receipt_message: str
    reclaimed: bool
    cancel_requested: bool
    completed_seq: int | None
    source: str


@dataclass(frozen=True)
class ColdInvocation:
    """Non-sensitive routing projection; managed identities stay hidden."""

    tool_id: str | None
    fingerprint: str | None
    ownership: str
    receipt_status: str | None
    receipt_code: str | None
    source: str | None


class SqliteHistoryStore:
    """Bounded SQLite cold tier for eligible cleaned terminal history.

    The database schema is a dedicated single-table format (version 1) that
    stores only minimal identity, ownership/protection bindings, permission
    snapshot, terminal receipt summary and tombstone metadata.  Parameter
    bodies, result bodies and authorization credentials are never stored.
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
    ) -> None:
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
        if isinstance(busy_timeout_s, float) and not busy_timeout_s > 0:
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
        self._capacity: dict[str, Any] | None = None
        self._page_size = int(page_size or DEFAULT_PAGE_SIZE)
        self._lock = threading.RLock()
        self._inserts = 0
        self._existing = 0
        self._conflicts = 0
        self._capacity_rejections = 0
        self._capacity_recoveries = 0
        self._maintenance_runs = 0
        self._cached_row_count = 0
        self._last_error_code: str | None = None
        self._initialized = False
        with self._lock:
            self._initialize_database()

    @property
    def path(self) -> str:
        return self._path

    @property
    def capacity_configured(self) -> bool:
        return self._capacity_configured

    def cached_row_count(self) -> int:
        with self._lock:
            self._require_file()
            return self._cached_row_count

    def cached_status(self) -> tuple[int, str | None]:
        with self._lock:
            self._require_file()
            return self._cached_row_count, self._last_error_code

    def record_capacity_rejection(self) -> None:
        with self._lock:
            self._capacity_rejections += 1

    def _note_health_error(self, code: str | None) -> None:
        if code in ("STORE_UNTRUSTED", "STORAGE_UNAVAILABLE"):
            self._last_error_code = code
        elif code is None:
            self._last_error_code = None

    def _initialize_database(self) -> None:
        parent = os.path.dirname(self._path) or "."
        if not os.path.isdir(parent):
            raise StoreUnavailableError()
        existed = os.path.exists(self._path)
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(
                self._path,
                timeout=self._busy_timeout_s,
                isolation_level=None,
            )
            conn.execute(
                f"PRAGMA busy_timeout = {self._busy_timeout_ms}"
            )
            state = self._schema_snapshot(conn)
            if state == "empty":
                if self._page_size_configured is not None:
                    conn.execute(
                        f"PRAGMA page_size = {self._page_size_configured}"
                    )
                conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
                conn.execute("PRAGMA journal_mode = DELETE")
                conn.execute("PRAGMA temp_store = MEMORY")
                conn.execute("PRAGMA synchronous = FULL")
                self._page_size = int(
                    conn.execute("PRAGMA page_size").fetchone()[0]
                )
                self._capacity = self._compute_capacity(
                    self._page_size
                )
                self._apply_hard_page_limit(conn)
                conn.execute("BEGIN IMMEDIATE")
                try:
                    conn.execute(_HISTORY_TABLE_DDL)
                    conn.execute(
                        f"PRAGMA user_version = {_HISTORY_SCHEMA_VERSION}"
                    )
                    conn.execute("COMMIT")
                except BaseException:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    raise
                if self._schema_snapshot(conn) != "valid":
                    raise StoreUntrustedError()
            elif state == "valid":
                actual_page_size = int(
                    conn.execute("PRAGMA page_size").fetchone()[0]
                )
                if (
                    self._page_size_configured is not None
                    and actual_page_size
                    != self._page_size_configured
                ):
                    raise ValueError(
                        "configured page_size does not match existing database"
                    )
                self._page_size = actual_page_size
                self._capacity = self._compute_capacity(
                    self._page_size
                )
                mode = str(
                    conn.execute(
                        "PRAGMA journal_mode"
                    ).fetchone()[0]
                ).lower()
                if mode != "delete":
                    conn.execute("PRAGMA journal_mode = DELETE")
                conn.execute("PRAGMA temp_store = MEMORY")
                conn.execute("PRAGMA synchronous = FULL")
                self._apply_hard_page_limit(conn)
                self._cached_row_count = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM cold_history"
                    ).fetchone()[0]
                )
            else:
                raise StoreUntrustedError()
            self._initialized = True
            self._safe_schema_snapshot(conn)
        except StoreError:
            raise
        except ValueError:
            raise
        except (sqlite3.Error, OSError) as exc:
            raise self._map_error(exc) from None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass

    def _compute_capacity(self, page_size: int) -> dict[str, Any]:
        return compute_capacity(
            page_size,
            max_bytes=self._max_bytes,
            max_pages=self._max_pages,
            journal_reserve_pages=self._journal_reserve_pages,
        )

    def _apply_hard_page_limit(
        self, conn: sqlite3.Connection
    ) -> None:
        capacity = self._capacity
        assert capacity is not None
        effective = capacity["effective_page_limit"]
        if effective is None:
            limit = _DEFAULT_MAX_PAGE_COUNT
        else:
            current = int(
                conn.execute("PRAGMA page_count").fetchone()[0]
            )
            limit = max(int(effective), current)
        conn.execute(f"PRAGMA max_page_count = {limit}")

    def _require_file(self) -> None:
        parent = os.path.dirname(self._path) or "."
        if not os.path.exists(self._path):
            if not os.path.isdir(parent):
                raise StoreUnavailableError()
            raise StoreUnavailableError()
        if not os.path.isdir(parent):
            raise StoreUnavailableError()

    def _connect(
        self, *, read_only: bool = False
    ) -> sqlite3.Connection:
        if self._initialized:
            self._require_file()
        conn: sqlite3.Connection | None = None
        try:
            if read_only:
                uri = (
                    Path(os.path.abspath(self._path)).as_uri()
                    + "?mode=ro"
                )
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
            conn.execute(
                f"PRAGMA busy_timeout = {self._busy_timeout_ms}"
            )
            if read_only:
                conn.execute("PRAGMA query_only = ON")
            else:
                conn.execute("PRAGMA temp_store = MEMORY")
                conn.execute("PRAGMA synchronous = FULL")
                self._apply_hard_page_limit(conn)
            return conn
        except (sqlite3.Error, OSError, ValueError):
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            raise

    @staticmethod
    def _map_error(exc: BaseException) -> StoreError:
        if isinstance(exc, StoreError):
            return exc
        if isinstance(exc, sqlite3.OperationalError):
            if "full" in str(exc).lower():
                return StoreCapacityError()
            return StoreUnavailableError()
        if isinstance(exc, sqlite3.DatabaseError):
            return StoreUntrustedError()
        return StoreUnavailableError()

    def _schema_snapshot(self, conn: sqlite3.Connection) -> str:
        started = not conn.in_transaction
        if started:
            conn.execute("BEGIN")
        try:
            return self._schema_state(conn)
        finally:
            if started and conn.in_transaction:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass

    def _safe_schema_snapshot(
        self, conn: sqlite3.Connection
    ) -> str:
        return self._schema_snapshot(conn)

    @staticmethod
    def _schema_state(conn: sqlite3.Connection) -> str:
        version = int(
            conn.execute("PRAGMA user_version").fetchone()[0]
        )
        objects = conn.execute(
            "SELECT type, name, sql FROM sqlite_master"
        ).fetchall()
        table_sql: str | None = None
        for object_type, name, sql in objects:
            if (
                object_type == "table"
                and name == _HISTORY_TABLE_NAME
            ):
                if table_sql is not None:
                    raise StoreUntrustedError()
                table_sql = sql
                continue
            raise StoreUntrustedError()
        if version == 0:
            if not objects:
                return "empty"
            raise StoreUntrustedError()
        if version != _HISTORY_SCHEMA_VERSION:
            raise StoreUntrustedError()
        if not isinstance(table_sql, str):
            raise StoreUntrustedError()
        if (
            _normalize_sql(table_sql)
            != _normalize_sql(_HISTORY_TABLE_DDL)
        ):
            raise StoreUntrustedError()
        return "valid"

    def _ensure_schema(
        self, conn: sqlite3.Connection, *, create: bool
    ) -> str:
        state = self._schema_snapshot(conn)
        if state == "valid":
            return "valid"
        if state == "empty" and create:
            if self._page_size_configured is not None:
                conn.execute(
                    f"PRAGMA page_size = {self._page_size_configured}"
                )
            conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(_HISTORY_TABLE_DDL)
                conn.execute(
                    f"PRAGMA user_version = {_HISTORY_SCHEMA_VERSION}"
                )
                conn.execute("COMMIT")
                return "valid"
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        if state == "empty":
            return "empty"
        raise StoreUntrustedError()

    @staticmethod
    def _normalize_record(record: ColdHistoryRecord) -> tuple[Any, ...]:
        if not isinstance(record, ColdHistoryRecord):
            raise TypeError("record must be a ColdHistoryRecord")
        if not valid_request_id(record.request_id):
            raise ValueError("invalid request identifier")
        if not valid_identifier(record.tool_id):
            raise ValueError("invalid tool identifier")
        if (
            not isinstance(record.fingerprint, str)
            or not _FINGERPRINT_RE.fullmatch(record.fingerprint)
        ):
            raise ValueError("fingerprint must be a full 64-hex SHA-256 digest")
        if record.ownership not in ("unmanaged", "managed"):
            raise ValueError("invalid ownership")
        if record.ownership == "managed":
            if (
                not isinstance(record.manager_binding, bytes)
                or len(record.manager_binding) != 32
                or not isinstance(record.grant_binding, bytes)
                or len(record.grant_binding) != 32
            ):
                raise ValueError(
                    "managed records require 32-byte protection bindings"
                )
        elif (
            record.manager_binding is not None
            or record.grant_binding is not None
        ):
            raise ValueError(
                "unmanaged records must not carry protection bindings"
            )
        if record.source not in ("manager", "runtime"):
            raise ValueError("invalid history source")
        permissions: str | None = None
        if record.source == "manager":
            if record.required_permissions is None:
                raise ValueError(
                    "manager records require permission snapshot"
                )
            normalized = sorted(record.required_permissions)
            if any(
                not isinstance(item, str)
                or not valid_identifier(item)
                for item in normalized
            ):
                raise ValueError("invalid permission snapshot")
            permissions = json.dumps(
                normalized, ensure_ascii=False, separators=(",", ":")
            )
        elif record.required_permissions is not None:
            raise ValueError(
                "runtime records must not carry permission snapshot"
            )
        if not _valid_receipt(
            record.receipt_status,
            record.receipt_code,
            record.receipt_message,
        ):
            raise ValueError("invalid compact receipt")
        if not isinstance(record.reclaimed, bool):
            raise ValueError("reclaimed must be bool")
        if not isinstance(record.cancel_requested, bool):
            raise ValueError("cancel_requested must be bool")
        if record.completed_seq is not None and (
            isinstance(record.completed_seq, bool)
            or not isinstance(record.completed_seq, int)
            or record.completed_seq < 0
        ):
            raise ValueError("completed_seq must be a non-negative int or None")
        fingerprint = bytes.fromhex(record.fingerprint)
        return (
            record.request_id,
            record.tool_id,
            fingerprint,
            record.ownership,
            record.manager_binding,
            record.grant_binding,
            permissions,
            record.receipt_status,
            record.receipt_code,
            record.receipt_message,
            1 if record.reclaimed else 0,
            1 if record.cancel_requested else 0,
            record.completed_seq,
            record.source,
        )

    @staticmethod
    def _decode_row(row: Any) -> ColdHistoryRecord:
        try:
            (
                request_id,
                tool_id,
                fingerprint,
                ownership,
                manager_binding,
                grant_binding,
                required_permissions,
                receipt_status,
                receipt_code,
                receipt_message,
                reclaimed,
                cancel_requested,
                completed_seq,
                source,
            ) = row
        except (TypeError, ValueError):
            raise StoreUntrustedError() from None
        if not valid_request_id(request_id):
            raise StoreUntrustedError()
        if not valid_identifier(tool_id):
            raise StoreUntrustedError()
        if not isinstance(fingerprint, bytes) or len(fingerprint) != 32:
            raise StoreUntrustedError()
        if ownership not in ("unmanaged", "managed"):
            raise StoreUntrustedError()
        if ownership == "managed":
            if (
                not isinstance(manager_binding, bytes)
                or len(manager_binding) != 32
                or not isinstance(grant_binding, bytes)
                or len(grant_binding) != 32
            ):
                raise StoreUntrustedError()
        elif manager_binding is not None or grant_binding is not None:
            raise StoreUntrustedError()
        if source not in ("manager", "runtime"):
            raise StoreUntrustedError()
        parsed_permissions: frozenset[str] | None
        if source == "manager":
            if not isinstance(required_permissions, str):
                raise StoreUntrustedError()
            try:
                raw_permissions = json.loads(required_permissions)
            except (TypeError, ValueError, json.JSONDecodeError):
                raise StoreUntrustedError() from None
            if (
                not isinstance(raw_permissions, list)
                or len(raw_permissions) != len(set(raw_permissions))
                or any(
                    not isinstance(item, str)
                    or not valid_identifier(item)
                    for item in raw_permissions
                )
            ):
                raise StoreUntrustedError()
            parsed_permissions = frozenset(raw_permissions)
        else:
            if required_permissions is not None:
                raise StoreUntrustedError()
            parsed_permissions = None
        if not isinstance(reclaimed, int) or isinstance(reclaimed, bool):
            raise StoreUntrustedError()
        if not isinstance(cancel_requested, int) or isinstance(
            cancel_requested, bool
        ):
            raise StoreUntrustedError()
        if reclaimed not in (0, 1) or cancel_requested not in (0, 1):
            raise StoreUntrustedError()
        if completed_seq is not None and (
            isinstance(completed_seq, bool)
            or not isinstance(completed_seq, int)
            or completed_seq < 0
        ):
            raise StoreUntrustedError()
        if not _valid_receipt(
            receipt_status, receipt_code, receipt_message
        ):
            raise StoreUntrustedError()
        return ColdHistoryRecord(
            request_id=request_id,
            tool_id=tool_id,
            fingerprint=fingerprint.hex(),
            ownership=ownership,
            manager_binding=manager_binding,
            grant_binding=grant_binding,
            required_permissions=parsed_permissions,
            receipt_status=receipt_status,
            receipt_code=receipt_code,
            receipt_message=receipt_message,
            reclaimed=bool(reclaimed),
            cancel_requested=bool(cancel_requested),
            completed_seq=completed_seq,
            source=source,
        )

    def _admission_available(
        self, conn: sqlite3.Connection
    ) -> bool:
        capacity = self._capacity
        assert capacity is not None
        if not self._capacity_configured:
            return True
        page_count = int(
            conn.execute("PRAGMA page_count").fetchone()[0]
        )
        freelist_count = int(
            conn.execute("PRAGMA freelist_count").fetchone()[0]
        )
        db_bytes = max(
            file_size(self._path),
            page_count * self._page_size,
        )
        return admission_available(
            page_count=page_count,
            freelist_count=freelist_count,
            db_file_bytes=db_bytes,
            capacity=capacity,
            headroom_pages=self._insert_headroom_pages,
        )

    def _probe_admission_locked(self) -> bool:
        """Preflight near the quota using a rollback-only representative row.

        ``admission_available`` is intentionally an arithmetic estimate;
        SQLite can require extra transient pages for a B-tree split.  Near
        the limit, verify one representative INSERT inside a transaction and
        roll it back so preflight never executes a handler optimistically.
        """

        if not self._capacity_configured:
            return True
        conn: sqlite3.Connection | None = None
        try:
            conn = self._connect(read_only=True)
            schema = self._ensure_schema(conn, create=False)
            if schema == "empty":
                return self._admission_for_empty()
            if not self._admission_available(conn):
                return False
            capacity = self._capacity
            assert capacity is not None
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
                probe = (
                    "\x01probe-capacity-request",
                    "probe.tool",
                    b"\x00" * 32,
                    "unmanaged",
                    None,
                    None,
                    json.dumps(
                        ["probe.run"],
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    "terminal_summary",
                    "OK",
                    _RECLAIMED_SUMMARY_MESSAGE,
                    1,
                    0,
                    0,
                    "manager",
                )
                try:
                    conn.execute(
                        "INSERT INTO cold_history ("
                        + ", ".join(_HISTORY_COLUMNS)
                        + ") VALUES ("
                        + ", ".join(
                            "?" for _ in _HISTORY_COLUMNS
                        )
                        + ")",
                        probe,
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
            raise self._map_error(exc) from None
        finally:
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass

    def insert(self, record: ColdHistoryRecord) -> str:
        values = self._normalize_record(record)
        with self._lock:
            self._require_file()
            conn: sqlite3.Connection | None = None
            try:
                conn = self._connect()
                self._ensure_schema(conn, create=False)
                conn.execute("BEGIN IMMEDIATE")
                try:
                    row = conn.execute(
                        "SELECT "
                        + ", ".join(_HISTORY_COLUMNS)
                        + " FROM cold_history WHERE request_id = ?",
                        (record.request_id,),
                    ).fetchone()
                    if row is not None:
                        existing = self._decode_row(row)
                        conn.execute("ROLLBACK")
                        if existing == record:
                            self._existing += 1
                            self._note_health_error(None)
                            return "existing"
                        self._conflicts += 1
                        self._note_health_error(None)
                        return "conflict"
                    if not self._admission_available(conn):
                        self._capacity_rejections += 1
                        raise StoreCapacityError()
                    conn.execute(
                        "INSERT INTO cold_history ("
                        + ", ".join(_HISTORY_COLUMNS)
                        + ") VALUES ("
                        + ", ".join("?" for _ in _HISTORY_COLUMNS)
                        + ")",
                        values,
                    )
                    conn.execute("COMMIT")
                    self._inserts += 1
                    self._cached_row_count += 1
                    self._note_health_error(None)
                    return "inserted"
                except StoreError as exc:
                    self._note_health_error(exc.code)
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
                    mapped = self._map_error(exc)
                    if isinstance(mapped, StoreCapacityError):
                        self._capacity_rejections += 1
                    raise mapped from None
            except StoreError as exc:
                self._note_health_error(exc.code)
                raise
            except (sqlite3.Error, OSError) as exc:
                mapped = self._map_error(exc)
                self._note_health_error(mapped.code)
                raise mapped from None
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass

    def lookup_record(
        self, request_id: str
    ) -> ColdHistoryRecord | None:
        if not valid_request_id(request_id):
            raise ValueError("invalid request identifier")
        with self._lock:
            self._require_file()
            conn: sqlite3.Connection | None = None
            try:
                conn = self._connect(read_only=True)
                schema = self._ensure_schema(conn, create=False)
                if schema == "empty":
                    self._note_health_error(None)
                    return None
                row = conn.execute(
                    "SELECT "
                    + ", ".join(_HISTORY_COLUMNS)
                    + " FROM cold_history WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
                if row is None:
                    self._note_health_error(None)
                    return None
                record = self._decode_row(row)
                self._note_health_error(None)
                return record
            except StoreError as exc:
                self._note_health_error(exc.code)
                raise
            except (sqlite3.Error, OSError) as exc:
                mapped = self._map_error(exc)
                self._note_health_error(mapped.code)
                raise mapped from None
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass

    def lookup_invocation(
        self, request_id: str
    ) -> ColdInvocation | None:
        record = self.lookup_record(request_id)
        if record is None:
            return None
        if record.ownership == "managed":
            return ColdInvocation(
                tool_id=None,
                fingerprint=None,
                ownership="managed",
                receipt_status=None,
                receipt_code=None,
                source=None,
            )
        return ColdInvocation(
            tool_id=record.tool_id,
            fingerprint=record.fingerprint,
            ownership="unmanaged",
            receipt_status=record.receipt_status,
            receipt_code=record.receipt_code,
            source=record.source,
        )

    def lookup_tool_id(self, request_id: str) -> str | None:
        stored = self.lookup_invocation(request_id)
        if stored is None or stored.ownership != "unmanaged":
            return None
        return stored.tool_id

    def count(self) -> int:
        with self._lock:
            self._require_file()
            conn: sqlite3.Connection | None = None
            try:
                conn = self._connect(read_only=True)
                schema = self._ensure_schema(conn, create=False)
                if schema == "empty":
                    return 0
                return int(
                    conn.execute(
                        "SELECT COUNT(*) FROM cold_history"
                    ).fetchone()[0]
                )
            except StoreError:
                raise
            except (sqlite3.Error, OSError) as exc:
                raise self._map_error(exc) from None
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass

    def _admission_for_empty(self) -> bool:
        capacity = self._capacity
        assert capacity is not None
        if not self._capacity_configured:
            return True
        return admission_available(
            page_count=3,
            freelist_count=0,
            db_file_bytes=3 * self._page_size,
            capacity=capacity,
            headroom_pages=self._insert_headroom_pages,
        )

    def can_accept_new(self) -> bool:
        with self._lock:
            self._require_file()
            if not self._capacity_configured:
                return True
            try:
                result = self._probe_admission_locked()
                self._note_health_error(None)
                return result
            except StoreError as exc:
                self._note_health_error(exc.code)
                raise
            except (sqlite3.Error, OSError) as exc:
                mapped = self._map_error(exc)
                self._note_health_error(mapped.code)
                raise mapped from None

    def stats(self) -> dict[str, Any]:
        with self._lock:
            self._require_file()
            capacity = self._capacity
            assert capacity is not None
            sidecars = sidecar_sizes(self._path)
            conn: sqlite3.Connection | None = None
            try:
                conn = self._connect(read_only=True)
                schema = self._ensure_schema(conn, create=False)
                page_count = int(
                    conn.execute("PRAGMA page_count").fetchone()[0]
                )
                freelist_count = int(
                    conn.execute(
                        "PRAGMA freelist_count"
                    ).fetchone()[0]
                )
                row_count = (
                    0
                    if schema == "empty"
                    else int(
                        conn.execute(
                            "SELECT COUNT(*) FROM cold_history"
                        ).fetchone()[0]
                    )
                )
                db_bytes = max(
                    file_size(self._path),
                    page_count * self._page_size,
                )
                can_accept = True
                if self._capacity_configured:
                    can_accept = (
                        self._admission_for_empty()
                        if schema == "empty"
                        else admission_available(
                            page_count=page_count,
                            freelist_count=freelist_count,
                            db_file_bytes=db_bytes,
                            capacity=capacity,
                            headroom_pages=self._insert_headroom_pages,
                        )
                    )
                max_page_count = capacity["effective_page_limit"]
                try:
                    auto_vacuum = int(
                        conn.execute(
                            "PRAGMA auto_vacuum"
                        ).fetchone()[0]
                    )
                except sqlite3.Error:
                    auto_vacuum = None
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
                    can_accept = self._probe_admission_locked()
                self._note_health_error(None)
                return {
                    "path": self._path,
                    "exists": True,
                    "schema": schema,
                    "schema_version": _HISTORY_SCHEMA_VERSION,
                    "page_size": self._page_size,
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
                    "max_page_count_pragma": max_page_count,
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
                    "temp_store_boundary": "MEMORY",
                    "can_accept_new": bool(can_accept),
                    "inserts": self._inserts,
                    "existing": self._existing,
                    "conflicts": self._conflicts,
                    "maintenance_runs": self._maintenance_runs,
                }
            except StoreError as exc:
                self._note_health_error(exc.code)
                raise
            except (sqlite3.Error, OSError) as exc:
                mapped = self._map_error(exc)
                self._note_health_error(mapped.code)
                raise mapped from None
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass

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
            raise ValueError(
                "at least one capacity limit must be provided"
            )
        with self._lock:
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
            capacity = compute_capacity(
                self._page_size,
                max_bytes=new_max_bytes,
                max_pages=new_max_pages,
                journal_reserve_pages=self._journal_reserve_pages,
            )
            effective = capacity["effective_page_limit"]
            if effective is not None:
                current_pages = self.stats()["page_count"]
                if int(current_pages) > int(effective):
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
            self._capacity = capacity
            conn = self._connect()
            try:
                self._apply_hard_page_limit(conn)
            finally:
                conn.close()
            self._capacity_recoveries += 1
        return self.stats()

    @staticmethod
    def _row_summary(
        conn: sqlite3.Connection,
    ) -> tuple[int, str]:
        rows = conn.execute(
            "SELECT "
            + ", ".join(_HISTORY_COLUMNS)
            + " FROM cold_history ORDER BY request_id"
        ).fetchall()
        digest = hashlib.sha256()
        normalized_rows: list[list[Any]] = []
        for row in rows:
            record = SqliteHistoryStore._decode_row(row)
            normalized_rows.append(
                [
                    record.request_id,
                    record.tool_id,
                    record.fingerprint,
                    record.ownership,
                    (
                        record.manager_binding.hex()
                        if record.manager_binding is not None
                        else None
                    ),
                    (
                        record.grant_binding.hex()
                        if record.grant_binding is not None
                        else None
                    ),
                    (
                        sorted(record.required_permissions)
                        if record.required_permissions is not None
                        else None
                    ),
                    record.receipt_status,
                    record.receipt_code,
                    record.receipt_message,
                    record.reclaimed,
                    record.cancel_requested,
                    record.completed_seq,
                    record.source,
                ]
            )
        encoded = json.dumps(
            normalized_rows,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        digest.update(encoded)
        return len(rows), digest.hexdigest()

    def _maintenance_stats_safe(self) -> dict[str, Any]:
        try:
            return self.stats()
        except (StoreError, sqlite3.Error, OSError) as exc:
            code = (
                exc.code
                if isinstance(exc, StoreError)
                else self._map_error(exc).code
            )
            sidecars = sidecar_sizes(self._path)
            capacity = self._capacity or {
                "journal_reserve_bytes": 0,
                "effective_page_limit": None,
            }
            return {
                "path": self._path,
                "exists": os.path.exists(self._path),
                "schema": None,
                "error": code,
                "page_size": self._page_size,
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
                "journal_reserve_pages": self._journal_reserve_pages,
                "journal_reserve_bytes": capacity.get(
                    "journal_reserve_bytes"
                ),
                "effective_page_limit": capacity.get(
                    "effective_page_limit"
                ),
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
        """Verify/compact the cold tier without ever deleting sidecar files.

        SQLite owns rollback journal/WAL/SHM lifecycle and hot-journal
        recovery.  Maintenance never unlinks these paths; concurrent writers
        are detected via SQLite locks and reported as a safe busy result
        instead of mutating or racing their files.
        """
        if not isinstance(vacuum, bool) or not isinstance(
            clean_sidecars, bool
        ):
            raise TypeError("maintenance flags must be bool")
        with self._lock:
            self._require_file()
            before = self._maintenance_stats_safe()
            vacuum_temp_required = 0
            if vacuum:
                estimated_db_bytes = max(
                    file_size(self._path), self._page_size
                )
                reserve_bytes = (
                    int(self._capacity["journal_reserve_bytes"])
                    if self._capacity is not None
                    else 0
                )
                vacuum_temp_required = (
                    estimated_db_bytes * 2 + reserve_bytes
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
                    self._ensure_schema(conn, create=False)
                    conn.execute("BEGIN IMMEDIATE")
                    integrity = conn.execute(
                        "PRAGMA integrity_check"
                    ).fetchone()
                    if integrity is None or integrity[0] != "ok":
                        raise StoreUntrustedError()
                    rows_before, digest_before = (
                        self._row_summary(conn)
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
                        self._row_summary(conn)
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
                    self._note_health_error(exc.code)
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
                    mapped = self._map_error(exc)
                    self._note_health_error(mapped.code)
                    raise mapped from None
                after = self._maintenance_stats_safe()
                self._note_health_error(None)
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

            # VACUUM cannot run inside a transaction. Take a locked stable
            # before-snapshot, run VACUUM, then take a locked after-snapshot.
            rows_before: int | None = None
            digest_before: str | None = None
            try:
                conn = self._connect()
                self._ensure_schema(conn, create=False)
                conn.execute("BEGIN IMMEDIATE")
                integrity = conn.execute(
                    "PRAGMA integrity_check"
                ).fetchone()
                if integrity is None or integrity[0] != "ok":
                    raise StoreUntrustedError()
                rows_before, digest_before = self._row_summary(conn)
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
                self._note_health_error(exc.code)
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
                mapped = self._map_error(exc)
                self._note_health_error(mapped.code)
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
                self._note_health_error(exc.code)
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
                mapped = self._map_error(exc)
                self._note_health_error(mapped.code)
                raise mapped from None

            rows_after: int | None = None
            digest_after: str | None = None
            try:
                conn = self._connect()
                self._ensure_schema(conn, create=False)
                conn.execute("BEGIN IMMEDIATE")
                integrity = conn.execute(
                    "PRAGMA integrity_check"
                ).fetchone()
                if integrity is None or integrity[0] != "ok":
                    raise StoreUntrustedError()
                rows_after, digest_after = self._row_summary(conn)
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
                self._note_health_error(exc.code)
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
                mapped = self._map_error(exc)
                self._note_health_error(mapped.code)
                raise mapped from None

            concurrent_change = (
                rows_after != rows_before
                or digest_after != digest_before
            )
            after = self._maintenance_stats_safe()
            self._note_health_error(None)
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
