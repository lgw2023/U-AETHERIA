"""Explicitly enabled SQLite store for durable request claims and summaries."""

from __future__ import annotations

import math
import os
import re
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import (
    TERMINAL_OUTCOME_CODES,
    TERMINAL_OUTCOME_STATUS,
    valid_identifier,
    valid_request_id,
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


class StoreError(Exception):
    """Base class for receipt storage failures safe to surface by code."""

    code = "STORAGE_UNAVAILABLE"

    def __init__(self, message: str = "receipt storage error") -> None:
        super().__init__(message)


class StoreUnavailableError(StoreError):
    code = "STORAGE_UNAVAILABLE"


class StoreUntrustedError(StoreError):
    code = "STORE_UNTRUSTED"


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


def _map_sqlite_error(exc: BaseException) -> StoreError:
    if isinstance(exc, sqlite3.OperationalError):
        return StoreUnavailableError()
    if isinstance(exc, sqlite3.DatabaseError):
        return StoreUntrustedError()
    return StoreUnavailableError()


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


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
        if isinstance(busy_timeout_s, float) and not math.isfinite(busy_timeout_s):
            raise ValueError("busy_timeout_s must be positive and finite")
        if not 0 < busy_timeout_s <= _MAX_BUSY_TIMEOUT_S:
            raise ValueError("busy_timeout_s must be positive and finite")
        self._path = os.path.abspath(raw_path)
        self._busy_timeout_s = float(busy_timeout_s)
        self._busy_timeout_ms = min(
            int(self._busy_timeout_s * 1000), 2_147_483_647
        )

    @property
    def path(self) -> str:
        return self._path

    def claim(
        self,
        request_id: str,
        tool_id: str,
        fingerprint: str,
        *,
        ownership: str = "unmanaged",
    ) -> ClaimResult:
        self._validate_key_inputs(request_id, tool_id, fingerprint)
        if ownership not in _OWNERSHIP_VALUES:
            raise ValueError("ownership must be 'unmanaged' or 'managed'")
        try:
            conn = self._connect()
            try:
                self._ensure_schema(conn, create=True)
                conn.execute("BEGIN IMMEDIATE")
                try:
                    row = conn.execute(
                        "SELECT tool_id, fingerprint, phase, outcome_code, "
                        "ownership "
                        "FROM tool_requests WHERE request_id = ?",
                        (request_id,),
                    ).fetchone()
                    if row is None:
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
                        return ClaimResult(
                            "claimed", ownership=ownership
                        )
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
    ) -> None:
        """Write a terminal outcome only for the matching owned claim.

        ``ownership=None`` is a legacy-call compatibility default that only
        matches ``unmanaged`` rows; it is never a wildcard.  Managed rows must
        be completed with an explicit ``ownership="managed"``.  This is a
        storage-consistency guard, not authentication against a caller with
        direct write access to the SQLite file.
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
        if not os.path.exists(self._path):
            raise StoreUnavailableError()
        try:
            conn = self._connect()
            try:
                schema = self._ensure_schema(conn, create=False)
                if schema != "valid":
                    raise StoreUntrustedError()
                conn.execute("BEGIN IMMEDIATE")
                try:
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

    def _connect(self, *, read_only: bool = False) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = None
        try:
            if read_only:
                uri = Path(os.path.abspath(self._path)).as_uri() + "?mode=ro"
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
            return conn
        except (sqlite3.Error, OSError):
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            raise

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
        for object_type, name, sql in objects:
            if object_type == "table" and name == "tool_requests":
                if table_sql is not None:
                    raise StoreUntrustedError()
                table_sql = sql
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
            return "v1"
        if version != _SCHEMA_VERSION:
            raise StoreUntrustedError()
        if normalized != _normalize_sql(_TABLE_DDL_V2):
            raise StoreUntrustedError()
        return "valid"

    @staticmethod
    def _rollback(conn: sqlite3.Connection) -> None:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass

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
