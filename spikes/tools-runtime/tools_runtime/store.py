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
_SCHEMA_VERSION = 1
_AUTOINDEX_NAME = "sqlite_autoindex_tool_requests_1"
_OUTCOME_CODES_SQL = ", ".join(
    f"'{code}'" for code in sorted(TERMINAL_OUTCOME_STATUS)
)
_TABLE_DDL = (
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


@dataclass(frozen=True)
class LookupResult:
    kind: str
    outcome_code: str | None = None


@dataclass(frozen=True)
class StoredInvocation:
    """Read-only identity/fingerprint/phase projection for one request id."""

    tool_id: str
    fingerprint: str
    phase: str
    outcome_code: str | None = None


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
        self, request_id: str, tool_id: str, fingerprint: str
    ) -> ClaimResult:
        self._validate_key_inputs(request_id, tool_id, fingerprint)
        try:
            conn = self._connect()
            try:
                self._ensure_schema(conn, create=True)
                conn.execute("BEGIN IMMEDIATE")
                try:
                    row = conn.execute(
                        "SELECT tool_id, fingerprint, phase, outcome_code "
                        "FROM tool_requests WHERE request_id = ?",
                        (request_id,),
                    ).fetchone()
                    if row is None:
                        conn.execute(
                            "INSERT INTO tool_requests "
                            "(request_id, tool_id, fingerprint, phase, outcome_code) "
                            "VALUES (?, ?, ?, 'claimed', NULL)",
                            (request_id, tool_id, fingerprint),
                        )
                        conn.execute("COMMIT")
                        return ClaimResult("claimed")
                    self._validate_row(*row)
                    row_tool_id, row_fingerprint, phase, outcome_code = row
                    conn.execute("ROLLBACK")
                    if row_tool_id != tool_id or row_fingerprint != fingerprint:
                        return ClaimResult("conflict")
                    if phase == "terminal":
                        return ClaimResult("terminal", str(outcome_code))
                    return ClaimResult("unknown")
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
    ) -> None:
        self._validate_key_inputs(request_id, tool_id, fingerprint)
        if outcome_code not in TERMINAL_OUTCOME_CODES:
            raise ValueError("unsupported terminal outcome code")
        if not os.path.exists(self._path):
            raise StoreUnavailableError()
        try:
            conn = self._connect()
            try:
                if not self._ensure_schema(conn, create=False):
                    raise StoreUntrustedError()
                conn.execute("BEGIN IMMEDIATE")
                try:
                    row = conn.execute(
                        "SELECT tool_id, fingerprint, phase, outcome_code "
                        "FROM tool_requests WHERE request_id = ?",
                        (request_id,),
                    ).fetchone()
                    if row is None:
                        raise StoreUntrustedError()
                    self._validate_row(*row)
                    row_tool_id, row_fingerprint, phase, _ = row
                    if (
                        row_tool_id != tool_id
                        or row_fingerprint != fingerprint
                        or phase != "claimed"
                    ):
                        raise StoreUntrustedError()
                    cursor = conn.execute(
                        "UPDATE tool_requests "
                        "SET phase = 'terminal', outcome_code = ? "
                        "WHERE request_id = ? AND tool_id = ? "
                        "AND fingerprint = ? AND phase = 'claimed'",
                        (outcome_code, request_id, tool_id, fingerprint),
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
                if not self._ensure_schema(conn, create=False):
                    return LookupResult("not_found")
                row = conn.execute(
                    "SELECT tool_id, fingerprint, phase, outcome_code "
                    "FROM tool_requests WHERE request_id = ? AND tool_id = ?",
                    (request_id, tool_id),
                ).fetchone()
                if row is None:
                    return LookupResult("not_found")
                self._validate_row(*row)
                _, _, phase, outcome_code = row
                if phase == "terminal":
                    return LookupResult("terminal", str(outcome_code))
                return LookupResult("unknown")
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
                if not self._ensure_schema(conn, create=False):
                    return None
                row = conn.execute(
                    "SELECT tool_id, fingerprint, phase, outcome_code "
                    "FROM tool_requests WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
                if row is None:
                    return None
                self._validate_row(*row)
                return StoredInvocation(
                    tool_id=str(row[0]),
                    fingerprint=str(row[1]),
                    phase=str(row[2]),
                    outcome_code=(
                        str(row[3]) if row[3] is not None else None
                    ),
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
        return stored.tool_id if stored is not None else None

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

    def _ensure_schema(self, conn: sqlite3.Connection, *, create: bool) -> bool:
        state = self._schema_snapshot(conn)
        if state == "valid":
            return True
        if not create:
            return False
        conn.execute("BEGIN IMMEDIATE")
        try:
            state = self._schema_state(conn)
            if state == "valid":
                conn.execute("ROLLBACK")
                return True
            conn.execute(_TABLE_DDL)
            conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
            conn.execute("COMMIT")
            return True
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
        if version != _SCHEMA_VERSION:
            raise StoreUntrustedError()
        if (
            not isinstance(table_sql, str)
            or _normalize_sql(table_sql) != _normalize_sql(_TABLE_DDL)
        ):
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
        tool_id: Any, fingerprint: Any, phase: Any, outcome_code: Any
    ) -> None:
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
