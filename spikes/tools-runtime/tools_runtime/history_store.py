"""Explicit persistent cold-history tier with bounded SQLite growth."""

from __future__ import annotations

try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - exercised via synthetic regression
    _fcntl = None

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import stat as _stat
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_GUARD_REGISTRY_LOCK = threading.Lock()
_GUARD_REGISTRY: dict[str, int] = {}


def _register_local_guard(path: str) -> None:
    with _GUARD_REGISTRY_LOCK:
        _GUARD_REGISTRY[path] = _GUARD_REGISTRY.get(path, 0) + 1


def _unregister_local_guard(path: str) -> None:
    with _GUARD_REGISTRY_LOCK:
        current = _GUARD_REGISTRY.get(path, 0) - 1
        if current <= 0:
            _GUARD_REGISTRY.pop(path, None)
        else:
            _GUARD_REGISTRY[path] = current


def _has_local_guard(path: str) -> bool:
    with _GUARD_REGISTRY_LOCK:
        return _GUARD_REGISTRY.get(path, 0) > 0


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
_RELIABLE_SCHEMA_VERSION = 2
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
_HISTORY_COLUMNS_V2 = _HISTORY_COLUMNS + ("claim_token_hash", "terminal_padding")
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
_CLAIM_CODE = "TERMINAL_WRITE_FAILED"
_CLAIM_MESSAGE = (
    "Claim reservation held; terminal outcome is not yet persisted. "
).ljust(256, "R")
_CLAIM_TOKEN_HASH_PREFIX = b"tools-runtime/claim-token/v1\x00"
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
_HISTORY_TABLE_DDL_V2 = (
    "CREATE TABLE cold_history ("
    "request_id TEXT PRIMARY KEY NOT NULL, "
    "tool_id TEXT NOT NULL, "
    "fingerprint BLOB NOT NULL CHECK (length(fingerprint) = 32), "
    "ownership TEXT NOT NULL CHECK (ownership IN ('unmanaged','managed')), "
    "manager_binding BLOB, "
    "grant_binding BLOB, "
    "required_permissions TEXT, "
    "receipt_status TEXT NOT NULL CHECK (receipt_status IN "
    "('claimed','terminal_summary','unknown','conflict','storage_error')), "
    "receipt_code TEXT NOT NULL, "
    "receipt_message TEXT NOT NULL CHECK ("
    "length(receipt_message) BETWEEN 1 AND 256), "
    "reclaimed INTEGER NOT NULL CHECK (reclaimed IN (0,1)), "
    "cancel_requested INTEGER NOT NULL CHECK (cancel_requested IN (0,1)), "
    "completed_seq INTEGER CHECK ("
    "completed_seq IS NULL OR completed_seq >= 0), "
    "source TEXT NOT NULL CHECK (source IN ('manager','runtime')), "
    "claim_token_hash BLOB, "
    "terminal_padding BLOB, "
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
    ")), "
    "CHECK (("
    "receipt_status = 'claimed' AND claim_token_hash IS NOT NULL "
    "AND length(claim_token_hash) = 32 AND terminal_padding IS NULL"
    ") OR ("
    "receipt_status != 'claimed' AND claim_token_hash IS NULL"
    "))"
    ") WITHOUT ROWID"
)


def _sqlite_varint_len(value: int) -> int:
    for index in range(1, 10):
        if value < (1 << (7 * index)):
            return index
    return 9


def _sqlite_serial_and_len(value: Any) -> tuple[int, int]:
    if value is None:
        return (0, 0)
    if isinstance(value, bool):
        raise TypeError("bool is not a serialized SQLite value")
    if isinstance(value, int):
        if value == 0:
            return (8, 0)
        if value == 1:
            return (9, 0)
        if value < 0:
            # Not used by reliable schema values; keep a bounded fallback.
            if value >= -(1 << 7):
                return (1, 1)
            if value >= -(1 << 15):
                return (2, 2)
            if value >= -(1 << 23):
                return (3, 3)
            if value >= -(1 << 31):
                return (4, 4)
            if value >= -(1 << 47):
                return (5, 6)
            return (6, 8)
        if value <= (1 << 7) - 1:
            return (1, 1)
        if value <= (1 << 15) - 1:
            return (2, 2)
        if value <= (1 << 23) - 1:
            return (3, 3)
        if value <= (1 << 31) - 1:
            return (4, 4)
        if value <= (1 << 47) - 1:
            return (5, 6)
        if value <= (1 << 63) - 1:
            return (6, 8)
        raise ValueError("integer too large for SQLite record")
    if isinstance(value, str):
        encoded = value.encode("utf-8")
        length = len(encoded)
        return (13 + 2 * length, length)
    if isinstance(value, (bytes, bytearray, memoryview)):
        length = len(bytes(value))
        return (12 + 2 * length, length)
    raise TypeError("unsupported SQLite record value")


def _sqlite_record_payload_size(values: tuple[Any, ...]) -> int:
    """Exact SQLite record payload length (header + serialized values)."""

    serials: list[int] = []
    value_bytes = 0
    for value in values:
        serial, length = _sqlite_serial_and_len(value)
        serials.append(serial)
        value_bytes += length
    header_without_size = sum(
        _sqlite_varint_len(serial) for serial in serials
    )
    header_size = header_without_size
    for _ in range(4):
        candidate = header_without_size + _sqlite_varint_len(
            header_size
        )
        if candidate == header_size:
            break
        header_size = candidate
    return header_size + value_bytes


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


@dataclass(frozen=True)
class ReliableClaimResult:
    """Result of an atomic durable claim attempt.

    ``claim_token`` is returned only for a newly committed reservation and
    is never persisted (only its SHA-256 digest is stored).
    """

    kind: str
    receipt_code: str | None = None
    receipt_message: str | None = None
    cancel_requested: bool = False
    claim_token: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True)
class _RawHistoryRow:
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
    claim_token_hash: bytes | None
    terminal_padding: bytes | None
    claimed: bool

    def project(self) -> ColdHistoryRecord:
        if self.claimed:
            return ColdHistoryRecord(
                request_id=self.request_id,
                tool_id=self.tool_id,
                fingerprint=self.fingerprint,
                ownership=self.ownership,
                manager_binding=self.manager_binding,
                grant_binding=self.grant_binding,
                required_permissions=self.required_permissions,
                receipt_status="unknown",
                receipt_code="OUTCOME_UNKNOWN",
                receipt_message=_UNKNOWN_MESSAGE,
                reclaimed=True,
                cancel_requested=self.cancel_requested,
                completed_seq=None,
                source=self.source,
            )
        return ColdHistoryRecord(
            request_id=self.request_id,
            tool_id=self.tool_id,
            fingerprint=self.fingerprint,
            ownership=self.ownership,
            manager_binding=self.manager_binding,
            grant_binding=self.grant_binding,
            required_permissions=self.required_permissions,
            receipt_status=self.receipt_status,
            receipt_code=self.receipt_code,
            receipt_message=self.receipt_message,
            reclaimed=self.reclaimed,
            cancel_requested=self.cancel_requested,
            completed_seq=self.completed_seq,
            source=self.source,
        )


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
        reliable_history: bool = False,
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
        if not isinstance(reliable_history, bool):
            raise TypeError("reliable_history must be a bool")
        if reliable_history and _fcntl is None:
            raise StoreUnavailableError()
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
        self._reliable_requested = reliable_history
        self._schema_version = _HISTORY_SCHEMA_VERSION
        self._claim_guards: dict[str, tuple[int, bytes]] = {}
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
        self._reliable_claims_total = 0
        self._reliable_claim_existing_total = 0
        self._reliable_claim_conflicts_total = 0
        self._reliable_finishes_total = 0
        self._reliable_finish_failures_total = 0
        self._reliable_unknowns_sealed_total = 0
        self._initialized = False
        with self._lock:
            self._initialize_database()

    @property
    def path(self) -> str:
        return self._path

    @property
    def capacity_configured(self) -> bool:
        return self._capacity_configured

    def __del__(self) -> None:
        try:
            guards = getattr(self, "_claim_guards", None)
            lock = getattr(self, "_lock", None)
            if not guards or lock is None:
                return
            with lock:
                for request_id in list(guards):
                    self._release_claim_guard_locked(request_id)
        except Exception:
            pass

    @property
    def reliable_history(self) -> bool:
        with self._lock:
            if (
                self._schema_version < _RELIABLE_SCHEMA_VERSION
                and self._initialized
            ):
                self._refresh_schema_version_locked()
            return self._schema_version >= _RELIABLE_SCHEMA_VERSION

    @property
    def reliable_history_requested(self) -> bool:
        return self._reliable_requested

    @property
    def schema_version(self) -> int:
        with self._lock:
            if (
                self._schema_version < _RELIABLE_SCHEMA_VERSION
                and self._initialized
            ):
                self._refresh_schema_version_locked()
            return self._schema_version

    def _refresh_schema_version_locked(self) -> None:
        if not self._initialized:
            return
        conn: sqlite3.Connection | None = None
        try:
            self._require_file()
            conn = self._connect(read_only=True)
            state = self._schema_state(conn)
            if state == "v2":
                self._schema_version = _RELIABLE_SCHEMA_VERSION
            elif state == "v1":
                self._schema_version = _HISTORY_SCHEMA_VERSION
        except (StoreError, sqlite3.Error, OSError):
            # Leave the cached version for subsequent operations to report
            # their precise storage error; the upgrade only moves 1 -> 2.
            return
        finally:
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass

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
        last_error: Exception | None = None
        for attempt in range(5):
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
                if state == "v2" and _fcntl is None:
                    raise StoreUnavailableError()
                if (
                    state == "v1"
                    and self._reliable_requested
                    and _fcntl is None
                ):
                    raise StoreUnavailableError()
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
                        conn.execute(
                            "PRAGMA page_size"
                        ).fetchone()[0]
                    )
                    self._capacity = self._compute_capacity(
                        self._page_size
                    )
                    self._apply_hard_page_limit(conn)
                    if self._reliable_requested and _fcntl is None:
                        raise StoreUnavailableError()
                    target_schema = (
                        "v2" if self._reliable_requested else "v1"
                    )
                    target_version = (
                        _RELIABLE_SCHEMA_VERSION
                        if self._reliable_requested
                        else _HISTORY_SCHEMA_VERSION
                    )
                    target_ddl = (
                        _HISTORY_TABLE_DDL_V2
                        if self._reliable_requested
                        else _HISTORY_TABLE_DDL
                    )
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        if self._schema_state(conn) != "empty":
                            conn.execute("ROLLBACK")
                            last_error = StoreUnavailableError()
                            continue
                        conn.execute(target_ddl)
                        conn.execute(
                            f"PRAGMA user_version = {target_version}"
                        )
                        conn.execute("COMMIT")
                    except BaseException:
                        try:
                            conn.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                        raise
                    if self._schema_snapshot(conn) != target_schema:
                        raise StoreUntrustedError()
                    self._schema_version = target_version
                    self._initialized = True
                    self._safe_schema_snapshot(conn)
                    return
                if state in ("v1", "v2"):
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
                            "configured page_size does not match "
                            "existing database"
                        )
                    self._page_size = actual_page_size
                    self._schema_version = (
                        _RELIABLE_SCHEMA_VERSION
                        if state == "v2"
                        else _HISTORY_SCHEMA_VERSION
                    )
                    self._capacity = self._compute_capacity(
                        self._page_size
                    )
                    mode = str(
                        conn.execute(
                            "PRAGMA journal_mode"
                        ).fetchone()[0]
                    ).lower()
                    if mode != "delete":
                        conn.execute(
                            "PRAGMA journal_mode = DELETE"
                        )
                    conn.execute("PRAGMA temp_store = MEMORY")
                    conn.execute("PRAGMA synchronous = FULL")
                    self._apply_hard_page_limit(conn)
                    if state == "v1" and self._reliable_requested:
                        self._migrate_v1_to_v2(conn)
                        self._schema_version = (
                            _RELIABLE_SCHEMA_VERSION
                        )
                        self._apply_hard_page_limit(conn)
                    self._cached_row_count = int(
                        conn.execute(
                            "SELECT COUNT(*) FROM cold_history"
                        ).fetchone()[0]
                    )
                    self._initialized = True
                    self._safe_schema_snapshot(conn)
                    return
                raise StoreUntrustedError()
            except StoreError:
                raise
            except ValueError:
                raise
            except (sqlite3.Error, OSError) as exc:
                mapped = self._map_error(exc)
                last_error = mapped
                if (
                    attempt < 4
                    and is_busy_error(exc)
                ):
                    time.sleep(0.02 * (attempt + 1))
                    continue
                raise mapped from None
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass
        if isinstance(last_error, StoreError):
            raise last_error
        raise StoreUnavailableError()

    def _migrate_v1_to_v2(self, conn: sqlite3.Connection) -> None:
        if _fcntl is None:
            raise StoreUnavailableError()
        if self._schema_state(conn) != "v1":
            raise StoreUntrustedError()
        conn.execute("BEGIN IMMEDIATE")
        try:
            current_state = self._schema_state(conn)
            if current_state == "v2":
                conn.execute("ROLLBACK")
                return
            if current_state != "v1":
                raise StoreUntrustedError()
            conn.execute(
                "ALTER TABLE cold_history RENAME TO "
                "cold_history_v1_backup"
            )
            conn.execute(_HISTORY_TABLE_DDL_V2)
            columns = ", ".join(_HISTORY_COLUMNS)
            conn.execute(
                f"INSERT INTO cold_history ({columns}) "
                f"SELECT {columns} FROM cold_history_v1_backup"
            )
            conn.execute("DROP TABLE cold_history_v1_backup")
            conn.execute(
                f"PRAGMA user_version = {_RELIABLE_SCHEMA_VERSION}"
            )
            if self._schema_state(conn) != "v2":
                raise StoreUntrustedError()
            conn.execute("COMMIT")
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise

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
        if not isinstance(table_sql, str):
            raise StoreUntrustedError()
        normalized = _normalize_sql(table_sql)
        if version == _HISTORY_SCHEMA_VERSION:
            if normalized != _normalize_sql(_HISTORY_TABLE_DDL):
                raise StoreUntrustedError()
            return "v1"
        if version == _RELIABLE_SCHEMA_VERSION:
            if normalized != _normalize_sql(_HISTORY_TABLE_DDL_V2):
                raise StoreUntrustedError()
            return "v2"
        raise StoreUntrustedError()

    def _ensure_schema(
        self, conn: sqlite3.Connection, *, create: bool
    ) -> str:
        state = self._schema_snapshot(conn)
        if state == "v2" and _fcntl is None:
            raise StoreUnavailableError()
        if (
            state == "empty"
            and create
            and self._reliable_requested
            and _fcntl is None
        ):
            raise StoreUnavailableError()
        if state in ("v1", "v2"):
            if state == "v2":
                self._schema_version = _RELIABLE_SCHEMA_VERSION
            return state
        if state == "empty" and create:
            if self._page_size_configured is not None:
                conn.execute(
                    f"PRAGMA page_size = {self._page_size_configured}"
                )
            conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
            conn.execute("BEGIN IMMEDIATE")
            try:
                if self._reliable_requested:
                    conn.execute(_HISTORY_TABLE_DDL_V2)
                    conn.execute(
                        f"PRAGMA user_version = {_RELIABLE_SCHEMA_VERSION}"
                    )
                    created = "v2"
                    self._schema_version = _RELIABLE_SCHEMA_VERSION
                else:
                    conn.execute(_HISTORY_TABLE_DDL)
                    conn.execute(
                        f"PRAGMA user_version = {_HISTORY_SCHEMA_VERSION}"
                    )
                    created = "v1"
                    self._schema_version = _HISTORY_SCHEMA_VERSION
                conn.execute("COMMIT")
                return created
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
    def _decode_raw_row(row: Any, *, expect_v2: bool) -> _RawHistoryRow:
        try:
            if expect_v2:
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
                    claim_token_hash,
                    terminal_padding,
                ) = row
            else:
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
                claim_token_hash = None
                terminal_padding = None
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
        if not expect_v2 and terminal_padding is not None:
            raise StoreUntrustedError()
        if terminal_padding is not None:
            if (
                not isinstance(terminal_padding, bytes)
                or any(terminal_padding)
            ):
                raise StoreUntrustedError()
        if receipt_status == "claimed":
            if not expect_v2:
                raise StoreUntrustedError()
            if (
                not isinstance(claim_token_hash, bytes)
                or len(claim_token_hash) != 32
                or receipt_code != _CLAIM_CODE
                or receipt_message != _CLAIM_MESSAGE
                or reclaimed != 1
                or cancel_requested != 0
                or completed_seq != 0
                or terminal_padding is not None
            ):
                raise StoreUntrustedError()
            claimed = True
        else:
            if not expect_v2 and claim_token_hash is not None:
                raise StoreUntrustedError()
            if expect_v2 and claim_token_hash is not None:
                raise StoreUntrustedError()
            if not _valid_receipt(
                receipt_status, receipt_code, receipt_message
            ):
                raise StoreUntrustedError()
            claimed = False
        return _RawHistoryRow(
            request_id=str(request_id),
            tool_id=str(tool_id),
            fingerprint=fingerprint.hex(),
            ownership=str(ownership),
            manager_binding=manager_binding,
            grant_binding=grant_binding,
            required_permissions=parsed_permissions,
            receipt_status=str(receipt_status),
            receipt_code=str(receipt_code),
            receipt_message=str(receipt_message),
            reclaimed=bool(reclaimed),
            cancel_requested=bool(cancel_requested),
            completed_seq=completed_seq,
            source=str(source),
            claim_token_hash=claim_token_hash,
            terminal_padding=terminal_padding,
            claimed=claimed,
        )

    @staticmethod
    def _decode_row(row: Any) -> ColdHistoryRecord:
        try:
            length = len(row)
        except TypeError:
            raise StoreUntrustedError() from None
        if length not in (
            len(_HISTORY_COLUMNS),
            len(_HISTORY_COLUMNS_V2),
        ):
            raise StoreUntrustedError()
        return SqliteHistoryStore._decode_raw_row(
            row, expect_v2=(length == len(_HISTORY_COLUMNS_V2))
        ).project()

    def _admission_headroom_pages(self) -> int:
        # Reliable terminalization replaces a claimed row with a strictly
        # smaller row, but SQLite WITHOUT ROWID local/overflow layout can
        # transiently need one extra page during the in-transaction
        # delete/reinsert.  Keep at least two slots of admission headroom in
        # v2 so one free page remains for that transition at a full quota.
        if self._schema_version >= _RELIABLE_SCHEMA_VERSION:
            return max(2, self._insert_headroom_pages)
        return self._insert_headroom_pages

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
            headroom_pages=self._admission_headroom_pages(),
        )

    def _probe_admission_locked(self) -> bool:
        """Preflight near the quota using a rollback-only representative row.

        ``admission_available`` is intentionally an arithmetic estimate;
        SQLite can require extra transient pages for a B-tree split.  Near
        the limit, verify one representative INSERT inside a transaction and
        roll it back so preflight never executes a handler optimistically.
        In reliable mode the probe uses a full-size padded claim row so the
        terminal reservation is tested, not just a short terminal row.
        """

        if not self._capacity_configured:
            return True
        conn: sqlite3.Connection | None = None
        try:
            conn = self._connect(read_only=True)
            schema = self._ensure_schema(conn, create=False)
            if schema == "empty":
                return self._admission_for_empty()
            if schema not in ("v1", "v2"):
                raise StoreUntrustedError()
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
                self._admission_headroom_pages()
                + SQLITE_PREFLIGHT_PROBE_SLACK_PAGES
            ):
                return True
            conn.close()
            conn = self._connect()
            schema = self._ensure_schema(conn, create=False)
            if schema not in ("v1", "v2"):
                raise StoreUntrustedError()
            expect_v2 = schema == "v2"
            reliable_probe = expect_v2
            if reliable_probe:
                columns = _HISTORY_COLUMNS_V2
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
                    "claimed",
                    _CLAIM_CODE,
                    _CLAIM_MESSAGE,
                    1,
                    0,
                    0,
                    "manager",
                    b"\x00" * 32,
                    None,
                )
            else:
                columns = (
                    _HISTORY_COLUMNS_V2
                    if expect_v2
                    else _HISTORY_COLUMNS
                )
                probe14 = (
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
                probe = (
                    probe14 + (None, None)
                    if expect_v2
                    else probe14
                )
            conn.execute("BEGIN IMMEDIATE")
            try:
                if not self._admission_available(conn):
                    return False
                try:
                    conn.execute(
                        "INSERT INTO cold_history ("
                        + ", ".join(columns)
                        + ") VALUES ("
                        + ", ".join(
                            "?" for _ in columns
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
                schema = self._ensure_schema(conn, create=False)
                if schema not in ("v1", "v2"):
                    raise StoreUntrustedError()
                expect_v2 = schema == "v2"
                columns = (
                    _HISTORY_COLUMNS_V2
                    if expect_v2
                    else _HISTORY_COLUMNS
                )
                insert_values = (
                    values + (None, None)
                    if expect_v2
                    else values
                )
                conn.execute("BEGIN IMMEDIATE")
                try:
                    row = conn.execute(
                        "SELECT "
                        + ", ".join(columns)
                        + " FROM cold_history WHERE request_id = ?",
                        (record.request_id,),
                    ).fetchone()
                    if row is not None:
                        raw = self._decode_raw_row(
                            row, expect_v2=expect_v2
                        )
                        conn.execute("ROLLBACK")
                        if (
                            not raw.claimed
                            and raw.project() == record
                        ):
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
                        + ", ".join(columns)
                        + ") VALUES ("
                        + ", ".join("?" for _ in columns)
                        + ")",
                        insert_values,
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

    @staticmethod
    def _claim_identity(
        tool_id: str,
        fingerprint: str,
        ownership: str,
        manager_binding: bytes | None,
        grant_binding: bytes | None,
        required_permissions: frozenset[str] | None,
        source: str,
    ) -> tuple[Any, ...]:
        return (
            tool_id,
            fingerprint,
            ownership,
            manager_binding,
            grant_binding,
            (
                frozenset(required_permissions)
                if required_permissions is not None
                else None
            ),
            source,
        )

    @staticmethod
    def _raw_identity(raw: _RawHistoryRow) -> tuple[Any, ...]:
        return (
            raw.tool_id,
            raw.fingerprint,
            raw.ownership,
            raw.manager_binding,
            raw.grant_binding,
            raw.required_permissions,
            raw.source,
        )

    @staticmethod
    def _token_hash(token: bytes) -> bytes:
        return hashlib.sha256(
            _CLAIM_TOKEN_HASH_PREFIX + token
        ).digest()

    def _guard_lock_path(self) -> str:
        return self._path + ".reliable.lock"

    def _acquire_guard_lock(
        self,
        *,
        exclusive: bool,
        blocking: bool,
    ) -> int | None:
        if _fcntl is None:
            raise StoreUnavailableError()
        flags = _fcntl.LOCK_EX if exclusive else _fcntl.LOCK_SH
        if not blocking:
            flags |= _fcntl.LOCK_NB
        try:
            fd = os.open(
                self._guard_lock_path(),
                os.O_RDWR
                | os.O_CREAT
                | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
        except OSError as exc:
            if not blocking:
                return None
            raise self._map_error(exc) from None
        try:
            info = os.fstat(fd)
            if not _stat.S_ISREG(info.st_mode):
                raise StoreUnavailableError()
            _fcntl.flock(fd, flags)
            return fd
        except (BlockingIOError, OSError) as exc:
            try:
                os.close(fd)
            except OSError:
                pass
            if not blocking:
                return None
            raise self._map_error(exc) from None
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise

    @staticmethod
    def _release_guard_fd(fd: int) -> None:
        if _fcntl is not None:
            try:
                _fcntl.flock(fd, _fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            os.close(fd)
        except OSError:
            pass

    def _release_claim_guard_locked(
        self,
        request_id: str,
        expected_hash: bytes | None = None,
    ) -> bool:
        entry = self._claim_guards.get(request_id)
        if entry is None:
            return False
        fd, guard_hash = entry
        if expected_hash is not None and not hmac.compare_digest(
            guard_hash, expected_hash
        ):
            return False
        del self._claim_guards[request_id]
        _unregister_local_guard(self._path)
        self._release_guard_fd(fd)
        return True

    def release_claim_guard(
        self, request_id: str, claim_token: bytes
    ) -> bool:
        """Release the local execution guard for a claim this handle made.

        This does not alter the persistent row: a claim that is released
        without ``finish_claim`` remains a durable Unknown (projected
        ``OUTCOME_UNKNOWN``).  It only proves no handler in this process is
        still executing, allowing a later explicit safe maintenance recovery
        (``seal_unknown_claims(request_ids=[...])``) to convert it once all
        cooperating processes have also stopped/released their guards.
        """
        if not valid_request_id(request_id):
            raise ValueError("invalid request identifier")
        if not isinstance(claim_token, bytes) or len(claim_token) != 32:
            raise ValueError("claim_token must be 32 bytes")
        expected_hash = self._token_hash(claim_token)
        with self._lock:
            return self._release_claim_guard_locked(
                request_id, expected_hash
            )

    def _update_claimed_row_locked(
        self,
        conn: sqlite3.Connection,
        original_values: tuple[Any, ...],
        raw: _RawHistoryRow,
        *,
        receipt_status: str,
        receipt_code: str,
        receipt_message: str,
        cancel_requested: bool,
        completed_seq: int | None,
    ) -> bool:
        """Replace a claimed row with a same-payload-size terminal row.

        SQLite WITHOUT ROWID UPDATEs that shrink a variable-length record can
        rebalance/split pages and transiently require extra pages even though
        the row is smaller.  Keeping the exact SQLite record payload length
        constant (by filling the terminal padding column) lets SQLite replace
        the cell in place at a hard page quota without any new page, tested
        across page sizes, long identities/permission snapshots and arbitrary
        completion orders.  The surrounding transaction rolls back to the
        original claimed row on any failure.
        """
        if len(original_values) != len(_HISTORY_COLUMNS_V2):
            raise StoreUntrustedError()
        old_payload_size = _sqlite_record_payload_size(
            tuple(original_values)
        )
        base_values: tuple[Any, ...] = tuple(
            original_values[:7]
        ) + (
            receipt_status,
            receipt_code,
            receipt_message,
            1,
            1 if cancel_requested else 0,
            completed_seq,
            original_values[13],
            None,
            None,
        )
        base_payload_size = _sqlite_record_payload_size(base_values)
        if base_payload_size > old_payload_size:
            raise StoreCapacityError()
        guess = old_payload_size - base_payload_size
        padding: bytes | None = None
        for delta in range(-8, 24):
            candidate_len = guess + delta
            if candidate_len < 0:
                continue
            candidate_padding = b"\x00" * candidate_len
            candidate_values = (
                base_values[:-1] + (candidate_padding,)
            )
            if (
                _sqlite_record_payload_size(candidate_values)
                == old_payload_size
            ):
                padding = candidate_padding
                break
        if padding is None:
            # Monotonic fallback for unusual threshold cases: pick the
            # largest padding whose payload fits inside the old payload.
            low, high = 0, max(guess * 2, old_payload_size + 64)
            best: bytes | None = None
            while low <= high:
                middle = (low + high) // 2
                candidate_padding = b"\x00" * middle
                size = _sqlite_record_payload_size(
                    base_values[:-1] + (candidate_padding,)
                )
                if size == old_payload_size:
                    best = candidate_padding
                    break
                if size < old_payload_size:
                    best = candidate_padding
                    low = middle + 1
                else:
                    high = middle - 1
            if best is None:
                raise StoreCapacityError()
            padding = best
        cursor = conn.execute(
            "UPDATE cold_history SET "
            "receipt_status = ?, receipt_code = ?, "
            "receipt_message = ?, reclaimed = 1, "
            "cancel_requested = ?, completed_seq = ?, "
            "claim_token_hash = NULL, terminal_padding = ? "
            "WHERE request_id = ? "
            "AND receipt_status = 'claimed' "
            "AND claim_token_hash = ?",
            (
                receipt_status,
                receipt_code,
                receipt_message,
                1 if cancel_requested else 0,
                completed_seq,
                padding,
                raw.request_id,
                raw.claim_token_hash,
            ),
        )
        return cursor.rowcount == 1

    def claim_reliable(
        self,
        *,
        request_id: str,
        tool_id: str,
        fingerprint: str,
        ownership: str,
        manager_binding: bytes | None,
        grant_binding: bytes | None,
        required_permissions: frozenset[str] | None,
        source: str,
    ) -> ReliableClaimResult:
        """Atomically claim an identity and reserve a full-size terminal slot.

        The transaction is serialized by ``BEGIN IMMEDIATE`` across all
        processes sharing this SQLite file.  A newly committed row is padded
        with a fixed 256-byte claim message and a max-length placeholder code;
        terminalization replaces it with a strictly smaller row.  Existing
        terminal/claimed rows are returned without touching the handler or
        rewriting evidence.  A shared process guard file is held from before
        commit until finish/release/exit; safe explicit sealing proves no
        active execution by acquiring its exclusive lock.
        """
        try:
            identity = self._claim_identity(
                tool_id,
                fingerprint,
                ownership,
                manager_binding,
                grant_binding,
                required_permissions,
                source,
            )
            probe_record = ColdHistoryRecord(
                request_id=request_id,
                tool_id=tool_id,
                fingerprint=fingerprint,
                ownership=ownership,
                manager_binding=manager_binding,
                grant_binding=grant_binding,
                required_permissions=required_permissions,
                receipt_status="terminal_summary",
                receipt_code="OK",
                receipt_message=_RECLAIMED_SUMMARY_MESSAGE,
                reclaimed=True,
                cancel_requested=False,
                completed_seq=None,
                source=source,
            )
            normalized = self._normalize_record(probe_record)
        except (TypeError, ValueError):
            raise
        with self._lock:
            self._require_file()
            conn: sqlite3.Connection | None = None
            guard_fd: int | None = None
            guard_registered = False
            try:
                guard_fd = self._acquire_guard_lock(
                    exclusive=False, blocking=True
                )
                assert guard_fd is not None
                _register_local_guard(self._path)
                guard_registered = True
                conn = self._connect()
                schema = self._ensure_schema(conn, create=False)
                if schema != "v2":
                    raise StoreUntrustedError()
                conn.execute("BEGIN IMMEDIATE")
                try:
                    row = conn.execute(
                        "SELECT "
                        + ", ".join(_HISTORY_COLUMNS_V2)
                        + " FROM cold_history WHERE request_id = ?",
                        (request_id,),
                    ).fetchone()
                    if row is not None:
                        raw = self._decode_raw_row(
                            row, expect_v2=True
                        )
                        conn.execute("ROLLBACK")
                        if self._raw_identity(raw) != identity:
                            self._reliable_claim_conflicts_total += 1
                            self._note_health_error(None)
                            return ReliableClaimResult(
                                kind="conflict"
                            )
                        self._reliable_claim_existing_total += 1
                        self._note_health_error(None)
                        if raw.claimed:
                            return ReliableClaimResult(
                                kind="unknown",
                                receipt_code="OUTCOME_UNKNOWN",
                                receipt_message=_UNKNOWN_MESSAGE,
                                cancel_requested=(
                                    raw.cancel_requested
                                ),
                            )
                        if raw.receipt_status == "terminal_summary":
                            return ReliableClaimResult(
                                kind="terminal",
                                receipt_code=raw.receipt_code,
                                receipt_message=raw.receipt_message,
                                cancel_requested=(
                                    raw.cancel_requested
                                ),
                            )
                        if raw.receipt_status == "unknown":
                            return ReliableClaimResult(
                                kind="unknown",
                                receipt_code=raw.receipt_code,
                                receipt_message=raw.receipt_message,
                                cancel_requested=(
                                    raw.cancel_requested
                                ),
                            )
                        if raw.receipt_status == "conflict":
                            return ReliableClaimResult(
                                kind="conflict",
                                receipt_code=raw.receipt_code,
                                receipt_message=raw.receipt_message,
                                cancel_requested=(
                                    raw.cancel_requested
                                ),
                            )
                        if raw.receipt_status == "storage_error":
                            return ReliableClaimResult(
                                kind="storage_error",
                                receipt_code=raw.receipt_code,
                                receipt_message=raw.receipt_message,
                                cancel_requested=(
                                    raw.cancel_requested
                                ),
                            )
                        raise StoreUntrustedError()
                    if not self._admission_available(conn):
                        self._capacity_rejections += 1
                        raise StoreCapacityError()
                    token = secrets.token_bytes(32)
                    token_hash = self._token_hash(token)
                    values = (
                        normalized[:7]
                        + (
                            "claimed",
                            _CLAIM_CODE,
                            _CLAIM_MESSAGE,
                            1,
                            0,
                            0,
                            source,
                            token_hash,
                            None,
                        )
                    )
                    try:
                        conn.execute(
                            "INSERT INTO cold_history ("
                            + ", ".join(_HISTORY_COLUMNS_V2)
                            + ") VALUES ("
                            + ", ".join(
                                "?" for _ in _HISTORY_COLUMNS_V2
                            )
                            + ")",
                            values,
                        )
                    except sqlite3.OperationalError as exc:
                        if "full" in str(exc).lower():
                            raise StoreCapacityError() from None
                        raise
                    conn.execute("COMMIT")
                    self._reliable_claims_total += 1
                    self._cached_row_count += 1
                    self._note_health_error(None)
                    self._claim_guards[request_id] = (
                        guard_fd,
                        token_hash,
                    )
                    guard_fd = None
                    guard_registered = False
                    return ReliableClaimResult(
                        kind="claimed", claim_token=token
                    )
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
                if guard_fd is not None:
                    if guard_registered:
                        _unregister_local_guard(self._path)
                    self._release_guard_fd(guard_fd)
                if conn is not None:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass

    def finish_claim(
        self,
        request_id: str,
        claim_token: bytes,
        *,
        outcome_code: str,
        cancel_requested: bool = False,
        completed_seq: int | None = None,
        receipt_message: str = _RECLAIMED_SUMMARY_MESSAGE,
    ) -> str:
        """Atomically convert a matching claimed row to terminal summary.

        Returns ``"updated"`` on success, ``"conflict"`` for a missing token
        match/non-claimed row, or ``"missing"`` when no row exists.  Any
        SQLite/storage failure rolls back and leaves the claim row claimed so
        it remains a durable Unknown; callers must not re-execute.
        """
        if not valid_request_id(request_id):
            raise ValueError("invalid request identifier")
        if not isinstance(claim_token, bytes) or len(claim_token) != 32:
            raise ValueError("claim_token must be 32 bytes")
        if outcome_code not in TERMINAL_OUTCOME_STATUS:
            raise ValueError("unsupported terminal outcome code")
        if not isinstance(cancel_requested, bool):
            raise ValueError("cancel_requested must be bool")
        if completed_seq is not None and (
            isinstance(completed_seq, bool)
            or not isinstance(completed_seq, int)
            or completed_seq < 0
        ):
            raise ValueError(
                "completed_seq must be a non-negative integer or None"
            )
        if receipt_message not in _TERMINAL_SUMMARY_MESSAGES:
            raise ValueError("invalid terminal summary message")
        expected_hash = self._token_hash(claim_token)
        with self._lock:
            self._require_file()
            conn: sqlite3.Connection | None = None
            try:
                conn = self._connect()
                schema = self._ensure_schema(conn, create=False)
                if schema != "v2":
                    raise StoreUntrustedError()
                conn.execute("BEGIN IMMEDIATE")
                try:
                    row = conn.execute(
                        "SELECT "
                        + ", ".join(_HISTORY_COLUMNS_V2)
                        + " FROM cold_history WHERE request_id = ?",
                        (request_id,),
                    ).fetchone()
                    if row is None:
                        conn.execute("ROLLBACK")
                        self._reliable_finish_failures_total += 1
                        return "missing"
                    raw = self._decode_raw_row(
                        row, expect_v2=True
                    )
                    if (
                        not raw.claimed
                        or raw.claim_token_hash is None
                        or not hmac.compare_digest(
                            raw.claim_token_hash, expected_hash
                        )
                    ):
                        conn.execute("ROLLBACK")
                        self._reliable_finish_failures_total += 1
                        self._note_health_error(None)
                        return "conflict"
                    if not self._update_claimed_row_locked(
                        conn,
                        row,
                        raw,
                        receipt_status="terminal_summary",
                        receipt_code=outcome_code,
                        receipt_message=receipt_message,
                        cancel_requested=cancel_requested,
                        completed_seq=completed_seq,
                    ):
                        raise StoreUntrustedError()
                    conn.execute("COMMIT")
                    self._reliable_finishes_total += 1
                    self._note_health_error(None)
                    return "updated"
                except StoreError as exc:
                    self._reliable_finish_failures_total += 1
                    self._note_health_error(exc.code)
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    raise
                except (sqlite3.Error, OSError) as exc:
                    self._reliable_finish_failures_total += 1
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    mapped = self._map_error(exc)
                    self._note_health_error(mapped.code)
                    raise mapped from None
            except StoreError:
                raise
            except (sqlite3.Error, OSError) as exc:
                mapped = self._map_error(exc)
                self._note_health_error(mapped.code)
                raise mapped from None
            finally:
                self._release_claim_guard_locked(
                    request_id, expected_hash
                )
                if conn is not None:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass

    def seal_unknown_claims(
        self, request_ids: list[str] | None = None
    ) -> int:
        """Explicit, guarded conversion of inactive claimed rows to Unknown.

        The old bulk no-argument behavior is disabled (returns 0 without
        touching rows) because claimed rows already project as durable
        Unknown.  Callers must name explicit request IDs, and the operation
        only runs after acquiring the exclusive guard lock proving no
        cooperating process/thread still holds an active claim execution
        guard.  If any active guard exists it changes nothing and returns 0.
        Identity, ownership, bindings, permissions and source are preserved;
        no handler runs and no row is deleted or re-claimed.
        """
        if request_ids is None:
            return 0
        if not isinstance(request_ids, list):
            raise TypeError("request_ids must be a list or None")
        if not request_ids:
            return 0
        for request_id in request_ids:
            if not valid_request_id(request_id):
                raise ValueError("invalid request identifier")
        with self._lock:
            self._require_file()
            if self._claim_guards or _has_local_guard(self._path):
                return 0
            exclusive_fd: int | None = None
            conn: sqlite3.Connection | None = None
            try:
                exclusive_fd = self._acquire_guard_lock(
                    exclusive=True, blocking=False
                )
                if exclusive_fd is None:
                    return 0
                if self._claim_guards or _has_local_guard(
                    self._path
                ):
                    return 0
                conn = self._connect()
                schema = self._ensure_schema(conn, create=False)
                if schema != "v2":
                    return 0
                conn.execute("BEGIN IMMEDIATE")
                try:
                    rows = []
                    for request_id in dict.fromkeys(request_ids):
                        row = conn.execute(
                            "SELECT "
                            + ", ".join(_HISTORY_COLUMNS_V2)
                            + " FROM cold_history "
                            "WHERE request_id = ?",
                            (request_id,),
                        ).fetchone()
                        if row is not None:
                            rows.append(row)
                    sealed = 0
                    for row in rows:
                        raw = self._decode_raw_row(
                            row, expect_v2=True
                        )
                        if not raw.claimed:
                            continue
                        if not self._update_claimed_row_locked(
                            conn,
                            row,
                            raw,
                            receipt_status="unknown",
                            receipt_code="OUTCOME_UNKNOWN",
                            receipt_message=_UNKNOWN_MESSAGE,
                            cancel_requested=raw.cancel_requested,
                            completed_seq=0,
                        ):
                            raise StoreUntrustedError()
                        sealed += 1
                    if sealed == 0:
                        conn.execute("ROLLBACK")
                    else:
                        conn.execute("COMMIT")
                    self._reliable_unknowns_sealed_total += sealed
                    self._note_health_error(None)
                    return sealed
                except StoreError as exc:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    self._note_health_error(exc.code)
                    raise
                except (sqlite3.Error, OSError) as exc:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    mapped = self._map_error(exc)
                    self._note_health_error(mapped.code)
                    raise mapped from None
            except StoreError as exc:
                self._note_health_error(exc.code)
                raise
            except (sqlite3.Error, OSError) as exc:
                mapped = self._map_error(exc)
                self._note_health_error(mapped.code)
                raise mapped from None
            finally:
                if exclusive_fd is not None:
                    self._release_guard_fd(exclusive_fd)
                if conn is not None:
                    try:
                        conn.close()
                    except sqlite3.Error:
                        pass

    def lookup_reliable_status(
        self, request_id: str
    ) -> str | None:
        """Return the raw reliable schema status without projection."""
        if not valid_request_id(request_id):
            raise ValueError("invalid request identifier")
        with self._lock:
            self._require_file()
            conn: sqlite3.Connection | None = None
            try:
                conn = self._connect(read_only=True)
                schema = self._ensure_schema(conn, create=False)
                if schema == "empty":
                    return None
                if schema != "v2":
                    return None
                row = conn.execute(
                    "SELECT receipt_status FROM cold_history "
                    "WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
                if row is None:
                    return None
                raw = self._decode_raw_row(
                    conn.execute(
                        "SELECT "
                        + ", ".join(_HISTORY_COLUMNS_V2)
                        + " FROM cold_history WHERE request_id = ?",
                        (request_id,),
                    ).fetchone(),
                    expect_v2=True,
                )
                return raw.receipt_status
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
                if schema not in ("v1", "v2"):
                    raise StoreUntrustedError()
                expect_v2 = schema == "v2"
                columns = (
                    _HISTORY_COLUMNS_V2
                    if expect_v2
                    else _HISTORY_COLUMNS
                )
                row = conn.execute(
                    "SELECT "
                    + ", ".join(columns)
                    + " FROM cold_history WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
                if row is None:
                    self._note_health_error(None)
                    return None
                raw = self._decode_raw_row(
                    row, expect_v2=expect_v2
                )
                self._note_health_error(None)
                return raw.project()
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
            headroom_pages=self._admission_headroom_pages(),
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
                if schema not in ("empty", "v1", "v2"):
                    raise StoreUntrustedError()
                page_count = int(
                    conn.execute("PRAGMA page_count").fetchone()[0]
                )
                freelist_count = int(
                    conn.execute(
                        "PRAGMA freelist_count"
                    ).fetchone()[0]
                )
                row_count = 0
                claimed_rows = 0
                terminal_rows = 0
                unknown_rows = 0
                conflict_rows = 0
                storage_error_rows = 0
                if schema != "empty":
                    expect_v2 = schema == "v2"
                    columns = (
                        _HISTORY_COLUMNS_V2
                        if expect_v2
                        else _HISTORY_COLUMNS
                    )
                    rows = conn.execute(
                        "SELECT "
                        + ", ".join(columns)
                        + " FROM cold_history"
                    ).fetchall()
                    row_count = len(rows)
                    for row in rows:
                        raw = self._decode_raw_row(
                            row, expect_v2=expect_v2
                        )
                        if raw.claimed:
                            claimed_rows += 1
                        elif raw.receipt_status == "unknown":
                            unknown_rows += 1
                        elif raw.receipt_status == "conflict":
                            conflict_rows += 1
                        elif raw.receipt_status == "storage_error":
                            storage_error_rows += 1
                    terminal_rows = row_count - claimed_rows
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
                            headroom_pages=(
                                self._admission_headroom_pages()
                            ),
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
                    and schema in ("v1", "v2")
                ):
                    if conn is not None:
                        conn.close()
                        conn = None
                    can_accept = self._probe_admission_locked()
                self._note_health_error(None)
                return {
                    "path": self._path,
                    "exists": True,
                    "schema": "valid",
                    "schema_state": schema,
                    "schema_version": self._schema_version,
                    "reliable_history": self.reliable_history,
                    "reliable_history_requested": (
                        self._reliable_requested
                    ),
                    "claim_rows": claimed_rows,
                    "terminal_rows": row_count - claimed_rows,
                    "unknown_rows": unknown_rows,
                    "conflict_rows": conflict_rows,
                    "storage_error_rows": storage_error_rows,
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
                    "reliable_unknowns_sealed_total": (
                        self._reliable_unknowns_sealed_total
                    ),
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
        schema = SqliteHistoryStore._schema_state(conn)
        expect_v2 = schema == "v2"
        columns = (
            _HISTORY_COLUMNS_V2
            if expect_v2
            else _HISTORY_COLUMNS
        )
        rows = conn.execute(
            "SELECT "
            + ", ".join(columns)
            + " FROM cold_history ORDER BY request_id"
        ).fetchall()
        digest = hashlib.sha256()
        normalized_rows: list[list[Any]] = []
        for row in rows:
            raw = SqliteHistoryStore._decode_raw_row(
                row, expect_v2=expect_v2
            )
            normalized = [
                raw.request_id,
                raw.tool_id,
                raw.fingerprint,
                raw.ownership,
                (
                    raw.manager_binding.hex()
                    if raw.manager_binding is not None
                    else None
                ),
                (
                    raw.grant_binding.hex()
                    if raw.grant_binding is not None
                    else None
                ),
                (
                    sorted(raw.required_permissions)
                    if raw.required_permissions is not None
                    else None
                ),
                raw.receipt_status,
                raw.receipt_code,
                raw.receipt_message,
                raw.reclaimed,
                raw.cancel_requested,
                raw.completed_seq,
                raw.source,
            ]
            if expect_v2:
                normalized.append(
                    (
                        raw.claim_token_hash.hex()
                        if raw.claim_token_hash is not None
                        else None
                    )
                )
                normalized.append(
                    (
                        raw.terminal_padding.hex()
                        if raw.terminal_padding is not None
                        else None
                    )
                )
            normalized_rows.append(normalized)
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
