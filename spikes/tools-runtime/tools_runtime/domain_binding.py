"""Trusted persistent domain binding for reliable dual SQLite stores.

Each store may contain one exact optional ``runtime_domain_binding`` table
with a single row.  A row is either an unbound store identity (role + random
32-byte instance id), a prepared binding (domain id, role/peer digest
commitment) or an active binding.  Pairing is explicit or initialize-only for
a genuinely empty new pair; populated legacy stores require
``allow_legacy=True``.  Existing bindings are never silently rebound.

Pairing uses a per-store two-phase commit sequence (prepare host with a
commitment to the target history instance, prepare history with a commitment
to the host instance, activate host, activate history) under both a host
pairing lock and the history exclusive claim guard.  Interrupted states are
recoverable only when the committed target identity matches exactly.  Reports
never include paths, domain/instance identifiers, peer digests, request ids,
tool ids, fingerprints, permissions, tokens or results.

Read-only inspection/validation opens existing files with SQLite read-only
connections and never writes or creates lock files.  Write paths revalidate
expected domain records inside their own write locks, but local checks assume
cooperating processes and trusted filesystem access; they cannot defend
against an adversarial process replacing files concurrently with unrestricted
filesystem permissions.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import stat as _stat
from dataclasses import dataclass
from typing import Any

DOMAIN_BINDING_TABLE = "runtime_domain_binding"
DOMAIN_BINDING_VERSION = 1
DOMAIN_ROLE_HOST = "host"
DOMAIN_ROLE_HISTORY = "history"
DOMAIN_STATE_UNBOUND = "unbound"
DOMAIN_STATE_PREPARED = "prepared"
DOMAIN_STATE_ACTIVE = "active"
DOMAIN_PEER_PREFIX = b"tools-runtime/domain-peer/v1\x00"

DOMAIN_BINDING_DDL = (
    "CREATE TABLE runtime_domain_binding ("
    "singleton INTEGER PRIMARY KEY CHECK (singleton = 1), "
    "role TEXT NOT NULL CHECK (role IN ('host','history')), "
    "domain_id BLOB CHECK (domain_id IS NULL OR length(domain_id) = 32), "
    "state TEXT NOT NULL CHECK ("
    "state IN ('unbound','prepared','active')), "
    "binding_version INTEGER NOT NULL CHECK (binding_version = 1), "
    "instance_id BLOB NOT NULL CHECK (length(instance_id) = 32), "
    "peer_instance_digest BLOB CHECK ("
    "peer_instance_digest IS NULL OR "
    "length(peer_instance_digest) = 32), "
    "CHECK ("
    "(state = 'unbound' AND domain_id IS NULL "
    "AND peer_instance_digest IS NULL) OR "
    "(state IN ('prepared','active') AND domain_id IS NOT NULL "
    "AND peer_instance_digest IS NOT NULL)"
    ")) WITHOUT ROWID"
)

_HOST_ROLE = DOMAIN_ROLE_HOST
_HISTORY_ROLE = DOMAIN_ROLE_HISTORY


def _normalize_sql(sql: str) -> str:
    return " ".join(sql.split())


def _untrusted():
    from .store import StoreUntrustedError

    return StoreUntrustedError()


def _unavailable():
    from .store import StoreUnavailableError

    return StoreUnavailableError()


def _capacity_error():
    from .store import StoreCapacityError

    return StoreCapacityError()


def _is_busy(exc: BaseException) -> bool:
    from .capacity import is_busy_error

    return is_busy_error(exc)


@dataclass(frozen=True)
class DomainBindingRecord:
    role: str
    state: str
    binding_version: int
    instance_id: bytes
    domain_id: bytes | None
    peer_instance_digest: bytes | None


def peer_instance_digest(role: str, instance_id: bytes) -> bytes:
    return hashlib.sha256(
        DOMAIN_PEER_PREFIX
        + role.encode("ascii")
        + b"\x00"
        + instance_id
    ).digest()


def _validate_record_row(
    row: tuple[Any, ...], expected_role: str | None
) -> DomainBindingRecord:
    if len(row) != 6:
        raise _untrusted()
    (
        role,
        domain_id,
        state,
        binding_version,
        instance_id,
        peer_digest,
    ) = row
    if role not in (_HOST_ROLE, _HISTORY_ROLE):
        raise _untrusted()
    if expected_role is not None and role != expected_role:
        raise _untrusted()
    if state not in (
        DOMAIN_STATE_UNBOUND,
        DOMAIN_STATE_PREPARED,
        DOMAIN_STATE_ACTIVE,
    ):
        raise _untrusted()
    if binding_version != DOMAIN_BINDING_VERSION:
        raise _untrusted()
    if not isinstance(instance_id, bytes) or len(instance_id) != 32:
        raise _untrusted()
    if state == DOMAIN_STATE_UNBOUND:
        if domain_id is not None or peer_digest is not None:
            raise _untrusted()
    else:
        if not isinstance(domain_id, bytes) or len(domain_id) != 32:
            raise _untrusted()
        if (
            not isinstance(peer_digest, bytes)
            or len(peer_digest) != 32
        ):
            raise _untrusted()
    return DomainBindingRecord(
        role=role,
        state=state,
        binding_version=binding_version,
        instance_id=instance_id,
        domain_id=domain_id,
        peer_instance_digest=peer_digest,
    )


def _table_sql(conn: sqlite3.Connection) -> str | None:
    row = conn.execute(
        "SELECT sql FROM sqlite_master "
        "WHERE type = 'table' AND name = ?",
        (DOMAIN_BINDING_TABLE,),
    ).fetchone()
    if row is None:
        return None
    if not isinstance(row[0], str):
        raise _untrusted()
    if _normalize_sql(row[0]) != _normalize_sql(
        DOMAIN_BINDING_DDL
    ):
        raise _untrusted()
    return row[0]


def validate_domain_metadata_table(
    conn: sqlite3.Connection, expected_role: str
) -> DomainBindingRecord | None:
    """Validate the optional metadata table; zero rows is malformed."""

    if _table_sql(conn) is None:
        return None
    rows = conn.execute(
        "SELECT role, domain_id, state, binding_version, instance_id, "
        "peer_instance_digest FROM runtime_domain_binding"
    ).fetchall()
    if len(rows) != 1:
        raise _untrusted()
    return _validate_record_row(tuple(rows[0]), expected_role)


def _read_metadata_row(
    conn: sqlite3.Connection, expected_role: str | None = None
) -> DomainBindingRecord | None:
    if _table_sql(conn) is None:
        return None
    rows = conn.execute(
        "SELECT role, domain_id, state, binding_version, instance_id, "
        "peer_instance_digest FROM runtime_domain_binding"
    ).fetchall()
    if len(rows) != 1:
        raise _untrusted()
    return _validate_record_row(tuple(rows[0]), expected_role)


def _ensure_metadata_table(conn: sqlite3.Connection) -> None:
    if _table_sql(conn) is None:
        conn.execute(DOMAIN_BINDING_DDL)


def _write_identity_conn(
    conn: sqlite3.Connection,
    role: str,
    expected: DomainBindingRecord | None,
) -> DomainBindingRecord:
    """Ensure/validate an unbound store identity inside a write txn."""

    current = _read_metadata_row(conn, role)
    if expected is not None:
        if (
            expected.role != role
            or expected.state != DOMAIN_STATE_UNBOUND
            or expected.domain_id is not None
            or expected.peer_instance_digest is not None
        ):
            raise _untrusted()
        if current is None or (
            current.state != DOMAIN_STATE_UNBOUND
            or not hmac.compare_digest(
                current.instance_id, expected.instance_id
            )
            or current.binding_version != expected.binding_version
        ):
            raise _untrusted()
        return current
    # expected is None means precheck observed no metadata table/row.
    if current is not None:
        raise _untrusted()
    _ensure_metadata_table(conn)
    instance = secrets.token_bytes(32)
    conn.execute(
        "INSERT INTO runtime_domain_binding "
        "(singleton, role, domain_id, state, binding_version, "
        "instance_id, peer_instance_digest) "
        "VALUES (1, ?, NULL, 'unbound', ?, ?, NULL)",
        (role, DOMAIN_BINDING_VERSION, instance),
    )
    check = _read_metadata_row(conn, role)
    if (
        check is None
        or check.state != DOMAIN_STATE_UNBOUND
        or not hmac.compare_digest(check.instance_id, instance)
    ):
        raise _untrusted()
    return check


def _write_prepare_conn(
    conn: sqlite3.Connection,
    role: str,
    expected: DomainBindingRecord,
    *,
    domain_id: bytes,
    peer_digest: bytes,
) -> DomainBindingRecord:
    current = _read_metadata_row(conn, role)
    if current is None or not _record_matches(current, expected):
        raise _untrusted()
    if (
        current.state != DOMAIN_STATE_UNBOUND
        or current.domain_id is not None
        or current.peer_instance_digest is not None
        or len(domain_id) != 32
        or len(peer_digest) != 32
    ):
        raise _untrusted()
    cursor = conn.execute(
        "UPDATE runtime_domain_binding "
        "SET state = 'prepared', domain_id = ?, "
        "peer_instance_digest = ? "
        "WHERE singleton = 1 AND role = ? AND state = 'unbound' "
        "AND binding_version = ? AND instance_id = ? "
        "AND domain_id IS NULL AND peer_instance_digest IS NULL",
        (
            domain_id,
            peer_digest,
            role,
            DOMAIN_BINDING_VERSION,
            current.instance_id,
        ),
    )
    if cursor.rowcount != 1:
        raise _untrusted()
    check = _read_metadata_row(conn, role)
    if (
        check is None
        or check.state != DOMAIN_STATE_PREPARED
        or check.domain_id != domain_id
        or check.peer_instance_digest != peer_digest
        or not hmac.compare_digest(
            check.instance_id, current.instance_id
        )
    ):
        raise _untrusted()
    return check


def _write_active_conn(
    conn: sqlite3.Connection,
    role: str,
    expected: DomainBindingRecord,
    *,
    peer_digest: bytes,
) -> DomainBindingRecord:
    current = _read_metadata_row(conn, role)
    if current is None or not _record_matches(current, expected):
        raise _untrusted()
    if (
        current.state not in (
            DOMAIN_STATE_PREPARED,
            DOMAIN_STATE_ACTIVE,
        )
        or current.domain_id is None
        or current.peer_instance_digest is None
        or not hmac.compare_digest(
            current.peer_instance_digest, peer_digest
        )
    ):
        raise _untrusted()
    if current.state == DOMAIN_STATE_ACTIVE:
        return current
    cursor = conn.execute(
        "UPDATE runtime_domain_binding SET state = 'active' "
        "WHERE singleton = 1 AND role = ? AND state = 'prepared' "
        "AND binding_version = ? AND instance_id = ? "
        "AND domain_id = ? AND peer_instance_digest = ?",
        (
            role,
            DOMAIN_BINDING_VERSION,
            current.instance_id,
            current.domain_id,
            peer_digest,
        ),
    )
    if cursor.rowcount != 1:
        raise _untrusted()
    check = _read_metadata_row(conn, role)
    if (
        check is None
        or check.state != DOMAIN_STATE_ACTIVE
        or check.role != current.role
        or check.binding_version != current.binding_version
        or not hmac.compare_digest(
            check.instance_id, current.instance_id
        )
        or check.domain_id is None
        or current.domain_id is None
        or not hmac.compare_digest(
            check.domain_id, current.domain_id
        )
        or check.peer_instance_digest is None
        or not hmac.compare_digest(
            check.peer_instance_digest, peer_digest
        )
    ):
        raise _untrusted()
    return check


def _record_matches(
    left: DomainBindingRecord | None,
    right: DomainBindingRecord | None,
) -> bool:
    if left is None or right is None:
        return False
    if (
        left.role != right.role
        or left.state != right.state
        or left.binding_version != right.binding_version
        or not hmac.compare_digest(
            left.instance_id, right.instance_id
        )
    ):
        return False
    if left.domain_id is None or right.domain_id is None:
        if left.domain_id is not None or right.domain_id is not None:
            return False
    elif not hmac.compare_digest(
        left.domain_id, right.domain_id
    ):
        return False
    if (
        left.peer_instance_digest is None
        or right.peer_instance_digest is None
    ):
        return (
            left.peer_instance_digest is None
            and right.peer_instance_digest is None
        )
    return hmac.compare_digest(
        left.peer_instance_digest, right.peer_instance_digest
    )


def _pair_has_persisted_metadata(sanitized: Any) -> bool:
    if not isinstance(sanitized, dict):
        return False
    if sanitized.get("host_binding_evidence") or sanitized.get(
        "history_binding_evidence"
    ):
        return True
    return bool(
        sanitized.get("host_state") in ("prepared", "active")
        or sanitized.get("history_state") in ("prepared", "active")
    )


def _path_identity(path: str) -> tuple[int, int] | None:
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (int(info.st_dev), int(info.st_ino))


def _host_lock_path(path: str) -> str:
    return path + ".reliable.lock"


def _acquire_lock_fd(
    path: str, *, create: bool = True
) -> int | None:
    from .history_store import _fcntl

    if _fcntl is None:
        return None
    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    if create:
        flags |= os.O_CREAT
    try:
        fd = os.open(path, flags, 0o600)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not _stat.S_ISREG(info.st_mode):
            os.close(fd)
            return None
        _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
        return fd
    except OSError:
        try:
            os.close(fd)
        except OSError:
            pass
        return None


def _release_lock_fd(fd: int | None) -> None:
    if fd is None:
        return
    from .history_store import _fcntl

    if _fcntl is not None:
        try:
            _fcntl.flock(fd, _fcntl.LOCK_UN)
        except OSError:
            pass
    try:
        os.close(fd)
    except OSError:
        pass


def _read_host_snapshot(host_store: Any) -> dict[str, Any]:
    from .store import (
        StoreError,
        StoreUnavailableError,
        StoreUntrustedError,
    )

    path = os.path.abspath(host_store.path)
    try:
        info = os.stat(path)
    except FileNotFoundError:
        return {
            "exists": False,
            "has_rows": False,
            "schema": "missing",
            "record": None,
            "has_metadata_table": False,
            "page_count": 0,
            "freelist_count": 0,
            "page_size": getattr(
                host_store, "_page_size_configured", None
            ),
            "file_identity": None,
        }
    except OSError:
        raise StoreUnavailableError() from None
    if not _stat.S_ISREG(info.st_mode):
        raise StoreUnavailableError()
    if info.st_size == 0:
        raise StoreUntrustedError()
    identity = (int(info.st_dev), int(info.st_ino))
    conn: sqlite3.Connection | None = None
    try:
        conn = host_store._connect(read_only=True)
        schema = host_store._ensure_schema(conn, create=False)
        page_size = int(
            conn.execute("PRAGMA page_size").fetchone()[0]
        )
        page_count = int(
            conn.execute("PRAGMA page_count").fetchone()[0]
        )
        freelist = int(
            conn.execute("PRAGMA freelist_count").fetchone()[0]
        )
        if schema == "empty":
            return {
                "exists": True,
                "has_rows": False,
                "schema": "empty",
                "record": None,
                "has_metadata_table": False,
                "page_count": page_count,
                "freelist_count": freelist,
                "page_size": page_size,
                "file_identity": identity,
            }
        if schema not in ("v1", "valid"):
            raise StoreUntrustedError()
        count_row = conn.execute(
            "SELECT 1 FROM tool_requests LIMIT 1"
        ).fetchone()
        has_table = (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name = ?",
                (DOMAIN_BINDING_TABLE,),
            ).fetchone()
            is not None
        )
        record = validate_domain_metadata_table(conn, _HOST_ROLE)
        return {
            "exists": True,
            "has_rows": count_row is not None,
            "schema": schema,
            "record": record,
            "has_metadata_table": has_table,
            "page_count": page_count,
            "freelist_count": freelist,
            "page_size": page_size,
            "file_identity": identity,
        }
    except StoreError:
        raise
    except (sqlite3.Error, OSError) as exc:
        from .store import _map_sqlite_error

        raise _map_sqlite_error(exc) from None
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass


def _read_history_snapshot(history_store: Any) -> dict[str, Any]:
    from .store import (
        StoreError,
        StoreUnavailableError,
        StoreUntrustedError,
    )

    path = os.path.abspath(history_store.path)
    with history_store._lock:
        try:
            info = os.stat(path)
        except OSError:
            raise StoreUnavailableError() from None
        if not _stat.S_ISREG(info.st_mode):
            raise StoreUnavailableError()
        if info.st_size == 0:
            raise StoreUntrustedError()
        identity = (int(info.st_dev), int(info.st_ino))
        conn: sqlite3.Connection | None = None
        try:
            conn = history_store._connect(read_only=True)
            schema = history_store._ensure_schema(
                conn, create=False, force=True
            )
            if schema not in ("v1", "v2"):
                raise StoreUntrustedError()
            count_row = conn.execute(
                "SELECT 1 FROM cold_history LIMIT 1"
            ).fetchone()
            has_table = (
                conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' "
                    "AND name = ?",
                    (DOMAIN_BINDING_TABLE,),
                ).fetchone()
                is not None
            )
            record = validate_domain_metadata_table(
                conn, _HISTORY_ROLE
            )
            return {
                "exists": True,
                "has_rows": count_row is not None,
                "schema": schema,
                "record": record,
                "has_metadata_table": has_table,
                "page_count": int(
                    conn.execute("PRAGMA page_count").fetchone()[0]
                ),
                "freelist_count": int(
                    conn.execute("PRAGMA freelist_count").fetchone()[0]
                ),
                "page_size": int(
                    conn.execute("PRAGMA page_size").fetchone()[0]
                ),
                "file_identity": identity,
            }
        except StoreError as exc:
            history_store._note_health_error(exc.code)
            raise
        except (sqlite3.Error, OSError) as exc:
            mapped = history_store._map_error(exc)
            history_store._note_health_error(mapped.code)
            raise mapped from None
        finally:
            if conn is not None:
                try:
                    history_store._release_connection(conn)
                except sqlite3.Error:
                    pass


_FAST_FALLBACK = object()
_FAST_SCHEMA_CONSTANTS: dict[str, Any] | None = None


class _FastValidationFailure(Exception):
    """A single fast-read validation failure with its final error code."""

    __slots__ = ("code",)

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class _FastWaitCancelled(_FastValidationFailure):
    """Gate wait was explicitly cancelled before touching SQLite/caches."""

    __slots__ = ()


def _fast_schema_constants() -> dict[str, Any]:
    global _FAST_SCHEMA_CONSTANTS
    if _FAST_SCHEMA_CONSTANTS is not None:
        return _FAST_SCHEMA_CONSTANTS
    from .history_store import (
        _HISTORY_SCHEMA_VERSION,
        _HISTORY_TABLE_DDL,
        _HISTORY_TABLE_DDL_V2,
        _HISTORY_TABLE_NAME,
        _RELIABLE_SCHEMA_VERSION,
    )
    from .store import (
        _AUTOINDEX_NAME,
        _LEGACY_SCHEMA_VERSION,
        _SCHEMA_VERSION,
        _TABLE_DDL_V1,
        _TABLE_DDL_V2,
        _normalize_sql,
    )

    _FAST_SCHEMA_CONSTANTS = {
        "normalize": _normalize_sql,
        "domain_ddl": _normalize_sql(DOMAIN_BINDING_DDL),
        "host_v1": _LEGACY_SCHEMA_VERSION,
        "host_v2": _SCHEMA_VERSION,
        "host_ddl_v1": _normalize_sql(_TABLE_DDL_V1),
        "host_ddl_v2": _normalize_sql(_TABLE_DDL_V2),
        "host_autoindex": _AUTOINDEX_NAME,
        "host_table": "tool_requests",
        "history_v1": _HISTORY_SCHEMA_VERSION,
        "history_v2": _RELIABLE_SCHEMA_VERSION,
        "history_ddl_v1": _normalize_sql(_HISTORY_TABLE_DDL),
        "history_ddl_v2": _normalize_sql(_HISTORY_TABLE_DDL_V2),
        "history_table": _HISTORY_TABLE_NAME,
    }
    return _FAST_SCHEMA_CONSTANTS


def _fast_classify_schema(
    version: Any, objects: list[tuple[Any, ...]], *, role: str
) -> tuple[str, str | None]:
    """Classify a single fast snapshot without re-reading the database.

    Returns one of:
      ("metadata", schema)      canonical tables plus exact metadata table
      ("no_metadata", schema)   canonical tables with no binding metadata
      ("empty", None)           host version-0 empty database only
      ("invalid", None)         any schema/object anomaly (fail closed)
    History empty/version-0 is invalid because full history inspection
    rejects it (``schema not in ('v1','v2')``).
    """
    c = _fast_schema_constants()
    normalize = c["normalize"]
    if role == _HOST_ROLE:
        table_name = c["host_table"]
        autoindex = c["host_autoindex"]
    else:
        table_name = c["history_table"]
        autoindex = None
    table_sql: str | None = None
    metadata_sql: str | None = None
    metadata_seen = False
    for row in objects:
        if not isinstance(row, (tuple, list)) or len(row) != 3:
            return "invalid", None
        object_type, name, sql = row
        if object_type == "table" and name == table_name:
            if table_sql is not None:
                return "invalid", None
            table_sql = sql
            continue
        if object_type == "table" and name == DOMAIN_BINDING_TABLE:
            if metadata_seen:
                return "invalid", None
            metadata_seen = True
            metadata_sql = sql
            continue
        if (
            autoindex is not None
            and object_type == "index"
            and name == autoindex
            and sql is None
        ):
            continue
        return "invalid", None
    if type(version) is not int:
        return "invalid", None
    if version == 0:
        if role == _HOST_ROLE and not objects:
            return "empty", None
        return "invalid", None
    if not isinstance(table_sql, str):
        return "invalid", None
    normalized_table = normalize(table_sql)
    if role == _HOST_ROLE:
        if version == c["host_v1"]:
            if normalized_table != c["host_ddl_v1"]:
                return "invalid", None
            schema = "v1"
        elif version == c["host_v2"]:
            if normalized_table != c["host_ddl_v2"]:
                return "invalid", None
            schema = "valid"
        else:
            return "invalid", None
    else:
        if version == c["history_v1"]:
            if normalized_table != c["history_ddl_v1"]:
                return "invalid", None
            schema = "v1"
        elif version == c["history_v2"]:
            if normalized_table != c["history_ddl_v2"]:
                return "invalid", None
            schema = "v2"
        else:
            return "invalid", None
    if metadata_seen:
        if not isinstance(metadata_sql, str):
            return "invalid", None
        if normalize(metadata_sql) != c["domain_ddl"]:
            return "invalid", None
        return "metadata", schema
    return "no_metadata", schema


def _fast_parse_metadata_row(
    row: tuple[Any, ...], role: str
) -> tuple[str, tuple[bytes, bytes, bytes] | None] | None:
    """Parse one metadata row with the same validations as full inspection."""
    if not isinstance(row, (tuple, list)) or len(row) != 6:
        return None
    (
        row_role,
        domain_id,
        state,
        binding_version,
        instance_id,
        peer_digest,
    ) = row
    if (
        row_role != role
        or state
        not in (
            DOMAIN_STATE_UNBOUND,
            DOMAIN_STATE_PREPARED,
            DOMAIN_STATE_ACTIVE,
        )
        or binding_version != DOMAIN_BINDING_VERSION
        or not isinstance(instance_id, bytes)
        or len(instance_id) != 32
    ):
        return None
    if state == DOMAIN_STATE_UNBOUND:
        if domain_id is not None or peer_digest is not None:
            return None
        return "unbound", None
    if not isinstance(domain_id, bytes) or len(domain_id) != 32:
        return None
    if not isinstance(peer_digest, bytes) or len(peer_digest) != 32:
        return None
    if state == DOMAIN_STATE_PREPARED:
        return "prepared", None
    return "active", (domain_id, instance_id, peer_digest)


_DIAG_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/]|/)[^\s'\"(),;:]+"
)
_SAFE_DOMAIN_CODES = frozenset(
    {"STORAGE_UNAVAILABLE", "STORE_UNTRUSTED", "STORAGE_CAPACITY"}
)


def _sanitize_domain_diagnostic_text(text: Any, limit: int = 200) -> str:
    normalized = " ".join(str(text).split())
    normalized = _DIAG_PATH_RE.sub("<path>", normalized)
    if len(normalized) > limit:
        normalized = normalized[: limit - 3] + "..."
    return normalized


def _domain_exception_diagnostic(
    exc: BaseException,
) -> dict[str, Any]:
    details: dict[str, Any] = {"exception_type": type(exc).__name__}
    error_name = getattr(exc, "sqlite_errorname", None)
    if error_name is not None:
        details["sqlite_errorname"] = str(error_name)
    error_code = getattr(exc, "sqlite_errorcode", None)
    if isinstance(error_code, int) and not isinstance(error_code, bool):
        details["sqlite_errorcode"] = int(error_code)
    store_code = getattr(exc, "code", None)
    if isinstance(store_code, str) and store_code in _SAFE_DOMAIN_CODES:
        details["store_code"] = store_code
    text = str(exc)
    if text:
        details["error_text"] = _sanitize_domain_diagnostic_text(text)
    return details


def _domain_diag_update(
    diagnostic: Any, **fields: Any
) -> None:
    if not isinstance(diagnostic, dict):
        return
    for key, value in fields.items():
        if value is not None:
            diagnostic[key] = value


def _domain_diag_error(
    diagnostic: Any,
    exc: BaseException,
    *,
    overwrite: bool = False,
) -> None:
    if not isinstance(diagnostic, dict):
        return
    for key, value in _domain_exception_diagnostic(exc).items():
        if overwrite or key not in diagnostic:
            diagnostic[key] = value


def _fast_error_code(exc: BaseException) -> str:
    from .store import (
        StoreError,
        StoreUntrustedError,
        _map_sqlite_error,
    )

    if isinstance(exc, _FastValidationFailure):
        return exc.code
    if isinstance(exc, StoreUntrustedError):
        return "STORE_UNTRUSTED"
    if isinstance(exc, StoreError):
        return "STORAGE_UNAVAILABLE"
    if isinstance(exc, sqlite3.DatabaseError):
        try:
            mapped = _map_sqlite_error(exc)
        except Exception:
            return "STORAGE_UNAVAILABLE"
        if isinstance(mapped, StoreUntrustedError):
            return "STORE_UNTRUSTED"
        return "STORAGE_UNAVAILABLE"
    return "STORAGE_UNAVAILABLE"


def _fast_note_history_error(history_store: Any, code: str) -> None:
    note = getattr(history_store, "_note_health_error", None)
    if callable(note):
        try:
            note(code)
        except Exception:
            pass


def _fast_close_history_read_cache_locked(history_store: Any) -> None:
    try:
        history_store._close_cached_connection_locked(True)
    except Exception:
        pass
    try:
        history_store._fast_domain_read_identity = None
        history_store._fast_domain_read_data_version = None
    except Exception:
        pass


def _fast_invalidate_pair_caches(
    host_store: Any, history_store: Any
) -> None:
    invalidate = getattr(
        host_store, "_invalidate_domain_read_connection", None
    )
    if callable(invalidate):
        try:
            invalidate()
        except Exception:
            pass
    lock = getattr(history_store, "_lock", None)
    if lock is not None:
        try:
            with lock:
                _fast_close_history_read_cache_locked(history_store)
        except Exception:
            pass


def _fast_file_signature(info: os.stat_result) -> tuple[int, ...]:
    return (
        int(info.st_dev),
        int(info.st_ino),
        int(info.st_size),
        int(info.st_mtime_ns),
        int(info.st_ctime_ns),
    )


def _fast_read_host_active(
    host_store: Any, diagnostic: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Single read-only host snapshot classification.

    Operational/malformed failures raise ``_FastValidationFailure`` after
    releasing any cached handle; no second inspection/probe occurs.  Returns
    structured ``missing``/``uninitialized``/``active`` states only.
    """
    _domain_diag_update(
        diagnostic,
        validation_source="fast_host",
        validation_role="host",
        validation_path="fast",
        stage="stat",
    )
    path = os.path.abspath(host_store.path)
    try:
        info = os.stat(path)
    except FileNotFoundError:
        invalidate = getattr(
            host_store, "_invalidate_domain_read_connection", None
        )
        if callable(invalidate):
            invalidate()
        _domain_diag_update(diagnostic, host_outcome="missing")
        return {"status": "missing"}
    except OSError as exc:
        _domain_diag_error(diagnostic, exc)
        _domain_diag_update(diagnostic, code="STORAGE_UNAVAILABLE")
        invalidate = getattr(
            host_store, "_invalidate_domain_read_connection", None
        )
        if callable(invalidate):
            invalidate()
        raise _FastValidationFailure("STORAGE_UNAVAILABLE") from exc
    if not _stat.S_ISREG(info.st_mode):
        invalidate = getattr(
            host_store, "_invalidate_domain_read_connection", None
        )
        if callable(invalidate):
            invalidate()
        _domain_diag_update(
            diagnostic,
            reason="non_regular_file",
            code="STORAGE_UNAVAILABLE",
        )
        raise _FastValidationFailure("STORAGE_UNAVAILABLE")
    if info.st_size == 0:
        invalidate = getattr(
            host_store, "_invalidate_domain_read_connection", None
        )
        if callable(invalidate):
            invalidate()
        _domain_diag_update(
            diagnostic,
            reason="zero_bytes",
            code="STORE_UNTRUSTED",
        )
        raise _FastValidationFailure("STORE_UNTRUSTED")
    try:
        with host_store._domain_readonly_connection(
            diagnostic=diagnostic
        ) as conn:
            _domain_diag_update(diagnostic, stage="begin")
            conn.execute("BEGIN")
            outcome: dict[str, Any] | None = None
            failure: str | None = None
            try:
                _domain_diag_update(diagnostic, stage="user_version")
                version = conn.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]
                _domain_diag_update(diagnostic, stage="sqlite_master")
                objects = conn.execute(
                    "SELECT type, name, sql FROM sqlite_master"
                ).fetchall()
                _domain_diag_update(diagnostic, stage="schema_classify")
                kind, schema = _fast_classify_schema(
                    version, objects, role=_HOST_ROLE
                )
                if kind == "invalid":
                    failure = "STORE_UNTRUSTED"
                    _domain_diag_update(
                        diagnostic, reason="schema_invalid"
                    )
                elif kind in ("empty", "no_metadata"):
                    outcome = {
                        "status": "uninitialized",
                        "metadata_state": None,
                        "schema": schema,
                    }
                    _domain_diag_update(
                        diagnostic,
                        host_outcome="uninitialized",
                        host_schema_kind=kind,
                    )
                else:
                    _domain_diag_update(diagnostic, stage="metadata")
                    rows = conn.execute(
                        "SELECT role, domain_id, state, binding_version, "
                        "instance_id, peer_instance_digest "
                        "FROM runtime_domain_binding"
                    ).fetchall()
                    _domain_diag_update(
                        diagnostic, stage="metadata_classify"
                    )
                    if len(rows) != 1:
                        failure = "STORE_UNTRUSTED"
                        _domain_diag_update(
                            diagnostic, reason="metadata_row_count"
                        )
                    else:
                        parsed = _fast_parse_metadata_row(
                            tuple(rows[0]), _HOST_ROLE
                        )
                        if parsed is None:
                            failure = "STORE_UNTRUSTED"
                            _domain_diag_update(
                                diagnostic, reason="metadata_invalid"
                            )
                        else:
                            row_state, raw = parsed
                            if row_state == "active" and raw is not None:
                                outcome = {
                                    "status": "active",
                                    "metadata_state": "active",
                                    "raw": raw,
                                    "schema": schema,
                                }
                                _domain_diag_update(
                                    diagnostic,
                                    host_outcome="active",
                                )
                            else:
                                outcome = {
                                    "status": "uninitialized",
                                    "metadata_state": row_state,
                                    "schema": schema,
                                }
                                _domain_diag_update(
                                    diagnostic,
                                    host_outcome="uninitialized",
                                    host_metadata_state=row_state,
                                )
            finally:
                if conn.in_transaction:
                    try:
                        conn.execute("ROLLBACK")
                    except BaseException as rollback_exc:
                        _domain_diag_update(
                            diagnostic,
                            stage="rollback",
                            rollback_error=True,
                        )
                        _domain_diag_error(
                            diagnostic, rollback_exc
                        )
                        raise
            if failure is not None:
                raise _FastValidationFailure(failure)
            if outcome is None:
                _domain_diag_update(
                    diagnostic, reason="outcome_missing"
                )
                raise _FastValidationFailure("STORE_UNTRUSTED")
            return outcome
    except _FastValidationFailure as exc:
        _domain_diag_update(diagnostic, code=exc.code)
        raise
    except Exception as exc:
        _domain_diag_error(diagnostic, exc)
        if getattr(exc, "wait_cancelled", False):
            _domain_diag_update(
                diagnostic,
                reason="wait_cancelled",
                code="STORAGE_UNAVAILABLE",
            )
            raise _FastWaitCancelled("STORAGE_UNAVAILABLE") from None
        invalidate = getattr(
            host_store, "_invalidate_domain_read_connection", None
        )
        if callable(invalidate):
            invalidate()
        code = _fast_error_code(exc)
        _domain_diag_update(diagnostic, code=code)
        raise _FastValidationFailure(code) from None


def _fast_read_history_active(
    history_store: Any, diagnostic: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Single read-only history snapshot classification, fail-closed.

    The cached read-only connection is invalidated on any file signature
    change (dev/ino/size/mtime/ctime), missing/truncated file, SQL error,
    ROLLBACK error or other anomaly.  No fallback re-read occurs here.
    """
    _domain_diag_update(
        diagnostic,
        validation_source="fast_history",
        validation_role="history",
        validation_path="fast",
        stage="stat",
    )
    path = os.path.abspath(history_store.path)
    with history_store._lock:
        def close_cache() -> None:
            _fast_close_history_read_cache_locked(history_store)

        try:
            info = os.stat(path)
        except FileNotFoundError as exc:
            close_cache()
            _fast_note_history_error(
                history_store, "STORAGE_UNAVAILABLE"
            )
            _domain_diag_update(
                diagnostic,
                reason="history_missing",
                code="STORAGE_UNAVAILABLE",
            )
            raise _FastValidationFailure(
                "STORAGE_UNAVAILABLE"
            ) from exc
        except OSError as exc:
            close_cache()
            _fast_note_history_error(
                history_store, "STORAGE_UNAVAILABLE"
            )
            _domain_diag_error(diagnostic, exc)
            _domain_diag_update(
                diagnostic,
                reason="history_stat_error",
                code="STORAGE_UNAVAILABLE",
            )
            raise _FastValidationFailure(
                "STORAGE_UNAVAILABLE"
            ) from exc
        if not _stat.S_ISREG(info.st_mode):
            close_cache()
            _fast_note_history_error(
                history_store, "STORAGE_UNAVAILABLE"
            )
            _domain_diag_update(
                diagnostic,
                reason="history_non_regular",
                code="STORAGE_UNAVAILABLE",
            )
            raise _FastValidationFailure("STORAGE_UNAVAILABLE")
        if info.st_size == 0:
            close_cache()
            _fast_note_history_error(
                history_store, "STORE_UNTRUSTED"
            )
            _domain_diag_update(
                diagnostic,
                reason="history_zero_bytes",
                code="STORE_UNTRUSTED",
            )
            raise _FastValidationFailure("STORE_UNTRUSTED")
        signature = _fast_file_signature(info)
        try:
            previous = getattr(
                history_store, "_fast_domain_read_identity", None
            )
            observed_data_version = getattr(
                history_store, "_fast_domain_read_data_version", None
            )
            reused_conn: Any = None
            if previous != signature:
                _domain_diag_update(
                    diagnostic, stage="signature_refresh"
                )
                slot = history_store._conn_cache.get(True) or {}
                cached_conn = slot.get("conn")
                reuse_normal_commit = False
                if (
                    cached_conn is not None
                    and previous is not None
                    and observed_data_version is not None
                    and slot.get("pid") == os.getpid()
                    and slot.get("identity")
                    == (
                        int(info.st_dev),
                        int(info.st_ino),
                    )
                ):
                    _domain_diag_update(
                        diagnostic, stage="data_version_reuse"
                    )
                    current_version = int(
                        cached_conn.execute(
                            "PRAGMA data_version"
                        ).fetchone()[0]
                    )
                    if current_version != observed_data_version:
                        # Normal SQLite commit on the same inode: SQLite
                        # refreshes its page cache on the next transaction;
                        # reuse connection.
                        reuse_normal_commit = True
                        reused_conn = cached_conn
                        observed_data_version = current_version
                        history_store._fast_domain_read_identity = (
                            signature
                        )
                        history_store._fast_domain_read_data_version = (
                            current_version
                        )
                if not reuse_normal_commit:
                    close_cache()
                    observed_data_version = None
            _domain_diag_update(diagnostic, stage="connect")
            conn = history_store._connect(read_only=True)
            if observed_data_version is None or conn is not reused_conn:
                _domain_diag_update(
                    diagnostic, stage="data_version_new"
                )
                observed_data_version = int(
                    conn.execute(
                        "PRAGMA data_version"
                    ).fetchone()[0]
                )
            _domain_diag_update(diagnostic, stage="begin")
            conn.execute("BEGIN")
            outcome: dict[str, Any] | None = None
            failure: str | None = None
            try:
                _domain_diag_update(
                    diagnostic, stage="user_version"
                )
                version = conn.execute(
                    "PRAGMA user_version"
                ).fetchone()[0]
                _domain_diag_update(
                    diagnostic, stage="sqlite_master"
                )
                objects = conn.execute(
                    "SELECT type, name, sql FROM sqlite_master"
                ).fetchall()
                _domain_diag_update(
                    diagnostic, stage="schema_classify"
                )
                kind, schema = _fast_classify_schema(
                    version, objects, role=_HISTORY_ROLE
                )
                if kind == "invalid":
                    failure = "STORE_UNTRUSTED"
                    _domain_diag_update(
                        diagnostic, reason="schema_invalid"
                    )
                elif kind in ("empty", "no_metadata"):
                    if kind == "empty":
                        failure = "STORE_UNTRUSTED"
                        _domain_diag_update(
                            diagnostic, reason="schema_empty"
                        )
                    else:
                        outcome = {
                            "status": "uninitialized",
                            "metadata_state": None,
                            "schema": schema,
                        }
                        _domain_diag_update(
                            diagnostic,
                            history_outcome="uninitialized",
                            history_schema_kind=kind,
                        )
                else:
                    _domain_diag_update(
                        diagnostic, stage="metadata"
                    )
                    rows = conn.execute(
                        "SELECT role, domain_id, state, binding_version, "
                        "instance_id, peer_instance_digest "
                        "FROM runtime_domain_binding"
                    ).fetchall()
                    _domain_diag_update(
                        diagnostic, stage="metadata_classify"
                    )
                    if len(rows) != 1:
                        failure = "STORE_UNTRUSTED"
                        _domain_diag_update(
                            diagnostic, reason="metadata_row_count"
                        )
                    else:
                        parsed = _fast_parse_metadata_row(
                            tuple(rows[0]), _HISTORY_ROLE
                        )
                        if parsed is None:
                            failure = "STORE_UNTRUSTED"
                            _domain_diag_update(
                                diagnostic, reason="metadata_invalid"
                            )
                        else:
                            row_state, raw = parsed
                            if row_state == "active" and raw is not None:
                                outcome = {
                                    "status": "active",
                                    "metadata_state": "active",
                                    "raw": raw,
                                    "schema": schema,
                                }
                                _domain_diag_update(
                                    diagnostic,
                                    history_outcome="active",
                                )
                            else:
                                outcome = {
                                    "status": "uninitialized",
                                    "metadata_state": row_state,
                                    "schema": schema,
                                }
                                _domain_diag_update(
                                    diagnostic,
                                    history_outcome="uninitialized",
                                    history_metadata_state=row_state,
                                )
            finally:
                if conn.in_transaction:
                    try:
                        conn.execute("ROLLBACK")
                    except BaseException as rollback_exc:
                        _domain_diag_update(
                            diagnostic,
                            stage="rollback",
                            rollback_error=True,
                        )
                        _domain_diag_error(
                            diagnostic, rollback_exc
                        )
                        raise
            if failure is not None:
                raise _FastValidationFailure(failure)
            if outcome is None:
                _domain_diag_update(
                    diagnostic, reason="outcome_missing"
                )
                raise _FastValidationFailure("STORE_UNTRUSTED")
            history_store._fast_domain_read_identity = signature
            history_store._fast_domain_read_data_version = (
                observed_data_version
            )
            return outcome
        except _FastValidationFailure as exc:
            close_cache()
            _fast_note_history_error(history_store, exc.code)
            _domain_diag_update(diagnostic, code=exc.code)
            raise
        except Exception as exc:
            _domain_diag_error(diagnostic, exc)
            close_cache()
            code = _fast_error_code(exc)
            _fast_note_history_error(history_store, code)
            _domain_diag_update(diagnostic, code=code)
            raise _FastValidationFailure(code) from None


def _fast_expected_matches(
    raw: tuple[bytes, bytes, bytes],
    expected: DomainBindingRecord | None,
    role: str,
) -> bool:
    if not isinstance(expected, DomainBindingRecord):
        return False
    if (
        expected.role != role
        or expected.state != DOMAIN_STATE_ACTIVE
        or expected.binding_version != DOMAIN_BINDING_VERSION
        or not isinstance(expected.domain_id, bytes)
        or len(expected.domain_id) != 32
        or not isinstance(expected.instance_id, bytes)
        or len(expected.instance_id) != 32
        or not isinstance(expected.peer_instance_digest, bytes)
        or len(expected.peer_instance_digest) != 32
    ):
        return False
    domain_id, instance_id, peer_digest = raw
    return bool(
        hmac.compare_digest(domain_id, expected.domain_id)
        and hmac.compare_digest(instance_id, expected.instance_id)
        and hmac.compare_digest(
            peer_digest, expected.peer_instance_digest
        )
    )


def _validate_active_pair_fast(
    host_store: Any,
    history_store: Any,
    expected_host: DomainBindingRecord | None,
    expected_history: DomainBindingRecord | None,
    diagnostic: dict[str, Any] | None = None,
) -> Any:
    """Per-operation active binding validation over cached read-only handles.

    Every call stats each file and reads each store at most once inside a
    fresh read transaction: ``PRAGMA user_version``, the complete
    ``sqlite_master`` object list, and the single metadata row.  Active
    roles/domain/mutual peer commitments and pinned expectations are checked
    every operation.  Operational failures (BUSY/LOCKED/IO/connect/ROLLBACK)
    and malformed/foreign/mismatched states fail immediately with their
    final code and release both cached handles; they never fall back to a
    second full inspection.  ``_FAST_FALLBACK`` is returned only for
    explicit unpinned compatibility/uninitialized states (missing host,
    canonical empty/unbound/legacy stores) that genuinely require the
    existing full inspect/auto-new/legacy path.
    """
    pinned = expected_host is not None or expected_history is not None
    _domain_diag_update(
        diagnostic,
        validation_pair_pinned=pinned,
        validation_source="fast_pair",
        validation_path="fast",
        pair_stage="host_read",
    )
    try:
        host_state = _fast_read_host_active(
            host_store, diagnostic=diagnostic
        )
        if host_state["status"] == "missing":
            if not pinned:
                _fast_invalidate_pair_caches(
                    host_store, history_store
                )
                _domain_diag_update(
                    diagnostic,
                    validation_source="fast_pair",
                    pair_stage="host_missing_unpinned",
                    reason="host_missing_unpinned",
                    validation_outcome="fallback",
                )
                return _FAST_FALLBACK
            # Preserve full-inspection missing-host classification without
            # running a second host read or full inspect.
            _domain_diag_update(
                diagnostic,
                validation_source="fast_pair",
                pair_stage="host_missing_history_read",
            )
            history_state = _fast_read_history_active(
                history_store, diagnostic=diagnostic
            )
            _domain_diag_update(
                diagnostic,
                validation_source="fast_pair",
                pair_stage="host_missing_classify",
                reason="pinned_host_missing",
            )
            if (
                history_state["status"] == "active"
                or history_state.get("metadata_state") == "prepared"
            ):
                raise _FastValidationFailure("STORAGE_UNAVAILABLE")
            raise _FastValidationFailure("STORE_UNTRUSTED")
        if host_state["status"] == "uninitialized":
            if not pinned:
                _fast_invalidate_pair_caches(
                    host_store, history_store
                )
                _domain_diag_update(
                    diagnostic,
                    validation_source="fast_pair",
                    pair_stage="host_uninitialized_unpinned",
                    reason="host_uninitialized_unpinned",
                    validation_outcome="fallback",
                )
                return _FAST_FALLBACK
            # Host exists with canonical schema but no active binding.  Full
            # inspection would still probe history once for availability;
            # preserve that classification without re-reading host.
            _domain_diag_update(
                diagnostic,
                validation_source="fast_pair",
                pair_stage="host_uninitialized_history_read",
            )
            _fast_read_history_active(
                history_store, diagnostic=diagnostic
            )
            _domain_diag_update(
                diagnostic,
                validation_source="fast_pair",
                pair_stage="host_uninitialized_classify",
                reason="pinned_host_uninitialized",
            )
            raise _FastValidationFailure("STORE_UNTRUSTED")
        # Host is active-bound; read history exactly once.
        _domain_diag_update(
            diagnostic,
            validation_source="fast_pair",
            pair_stage="history_read",
        )
        history_state = _fast_read_history_active(
            history_store, diagnostic=diagnostic
        )
        if history_state["status"] == "uninitialized":
            if not pinned:
                _fast_invalidate_pair_caches(
                    host_store, history_store
                )
                _domain_diag_update(
                    diagnostic,
                    validation_source="fast_pair",
                    pair_stage="history_uninitialized_unpinned",
                    reason="history_uninitialized_unpinned",
                    validation_outcome="fallback",
                )
                return _FAST_FALLBACK
            _domain_diag_update(
                diagnostic,
                validation_source="fast_pair",
                pair_stage="history_uninitialized_pinned",
                reason="pinned_history_uninitialized",
            )
            raise _FastValidationFailure("STORE_UNTRUSTED")
        _domain_diag_update(
            diagnostic,
            validation_source="fast_pair",
            pair_stage="pair_compare",
        )
        host_domain, host_instance, host_peer = host_state["raw"]
        cold_domain, cold_instance, cold_peer = history_state["raw"]
        if not hmac.compare_digest(host_domain, cold_domain):
            _domain_diag_update(
                diagnostic,
                validation_source="fast_pair",
                pair_stage="pair_domain_compare",
                reason="domain_mismatch",
            )
            raise _FastValidationFailure("STORE_UNTRUSTED")
        if not hmac.compare_digest(
            host_peer,
            peer_instance_digest(_HISTORY_ROLE, cold_instance),
        ):
            _domain_diag_update(
                diagnostic,
                validation_source="fast_pair",
                pair_stage="pair_host_peer_compare",
                reason="host_peer_mismatch",
            )
            raise _FastValidationFailure("STORE_UNTRUSTED")
        if not hmac.compare_digest(
            cold_peer,
            peer_instance_digest(_HOST_ROLE, host_instance),
        ):
            _domain_diag_update(
                diagnostic,
                validation_source="fast_pair",
                pair_stage="pair_history_peer_compare",
                reason="history_peer_mismatch",
            )
            raise _FastValidationFailure("STORE_UNTRUSTED")
        if pinned:
            _domain_diag_update(
                diagnostic,
                validation_source="fast_pair",
                pair_stage="pair_expected_compare",
            )
            if not (
                _fast_expected_matches(
                    host_state["raw"], expected_host, _HOST_ROLE
                )
                and _fast_expected_matches(
                    history_state["raw"],
                    expected_history,
                    _HISTORY_ROLE,
                )
            ):
                _domain_diag_update(
                    diagnostic,
                    validation_source="fast_pair",
                    pair_stage="pair_expected_compare",
                    reason="pinned_expected_mismatch",
                )
                raise _FastValidationFailure("STORE_UNTRUSTED")
            assert (
                expected_host is not None
                and expected_history is not None
            )
            return (expected_host, expected_history)
        host_record = DomainBindingRecord(
            role=_HOST_ROLE,
            state=DOMAIN_STATE_ACTIVE,
            binding_version=DOMAIN_BINDING_VERSION,
            instance_id=host_instance,
            domain_id=host_domain,
            peer_instance_digest=host_peer,
        )
        history_record = DomainBindingRecord(
            role=_HISTORY_ROLE,
            state=DOMAIN_STATE_ACTIVE,
            binding_version=DOMAIN_BINDING_VERSION,
            instance_id=cold_instance,
            domain_id=cold_domain,
            peer_instance_digest=cold_peer,
        )
        return (host_record, history_record)
    except _FastWaitCancelled as exc:
        _domain_diag_update(
            diagnostic,
            code=exc.code,
            reason="wait_cancelled",
        )
        raise
    except _FastValidationFailure as exc:
        _domain_diag_update(diagnostic, code=exc.code)
        _fast_invalidate_pair_caches(host_store, history_store)
        raise
    except Exception as exc:
        _domain_diag_error(diagnostic, exc)
        _fast_invalidate_pair_caches(host_store, history_store)
        code = _fast_error_code(exc)
        _domain_diag_update(diagnostic, code=code)
        raise _FastValidationFailure(code) from None


def _pair_state(
    host_record: DomainBindingRecord | None,
    history_record: DomainBindingRecord | None,
) -> dict[str, Any]:
    host_state = (
        host_record.state
        if host_record is not None
        else DOMAIN_STATE_UNBOUND
    )
    history_state = (
        history_record.state
        if history_record is not None
        else DOMAIN_STATE_UNBOUND
    )
    base: dict[str, Any] = {
        "binding_version": DOMAIN_BINDING_VERSION,
        "status": "unbound",
        "active": False,
        "can_resume": False,
        "roles_ok": True,
        "domain_match": None,
        "peer_match": None,
        "host_state": host_state,
        "history_state": history_state,
        "host_schema": None,
        "history_schema": None,
        "host_empty": None,
        "history_empty": None,
        "host_exists": None,
        "history_exists": None,
        "host_binding_evidence": False,
        "history_binding_evidence": False,
        "error_code": None,
    }
    if host_state == DOMAIN_STATE_UNBOUND and history_state == DOMAIN_STATE_UNBOUND:
        return base

    def _mismatch(domain_match: bool, peer_match: bool) -> dict[str, Any]:
        base.update(
            status="mismatch",
            domain_match=domain_match,
            peer_match=peer_match,
            error_code="STORE_UNTRUSTED",
        )
        return base

    def _partial() -> dict[str, Any]:
        base.update(
            status="partial",
            error_code="STORE_UNTRUSTED",
        )
        return base

    if host_state == DOMAIN_STATE_PREPARED:
        if history_record is None:
            return _partial()
        if history_state == DOMAIN_STATE_UNBOUND:
            expected = peer_instance_digest(
                _HISTORY_ROLE, history_record.instance_id
            )
            if (
                host_record is not None
                and host_record.peer_instance_digest is not None
                and host_record.domain_id is not None
                and hmac.compare_digest(
                    host_record.peer_instance_digest, expected
                )
            ):
                base.update(
                    status="prepared",
                    can_resume=True,
                    domain_match=None,
                    peer_match=True,
                    error_code="STORE_UNTRUSTED",
                )
            else:
                return _mismatch(False, False)
            return base
        if history_state == DOMAIN_STATE_ACTIVE:
            return _partial()
        # Both prepared: require mutual target commitments and domain.
        assert history_record is not None and host_record is not None
        domain_match = bool(
            host_record.domain_id is not None
            and history_record.domain_id is not None
            and hmac.compare_digest(
                host_record.domain_id, history_record.domain_id
            )
        )
        peer_match = bool(
            host_record.peer_instance_digest is not None
            and history_record.peer_instance_digest is not None
            and hmac.compare_digest(
                host_record.peer_instance_digest,
                peer_instance_digest(
                    _HISTORY_ROLE, history_record.instance_id
                ),
            )
            and hmac.compare_digest(
                history_record.peer_instance_digest,
                peer_instance_digest(
                    _HOST_ROLE, host_record.instance_id
                ),
            )
        )
        if domain_match and peer_match:
            base.update(
                status="prepared",
                can_resume=True,
                domain_match=True,
                peer_match=True,
                error_code="STORE_UNTRUSTED",
            )
        else:
            return _mismatch(domain_match, peer_match)
        return base
    if host_state == DOMAIN_STATE_ACTIVE:
        assert host_record is not None
        if (
            history_record is None
            or history_state == DOMAIN_STATE_UNBOUND
        ):
            return _partial()
        assert history_record is not None
        domain_match = bool(
            host_record.domain_id is not None
            and history_record.domain_id is not None
            and hmac.compare_digest(
                host_record.domain_id, history_record.domain_id
            )
        )
        peer_match = bool(
            host_record.peer_instance_digest is not None
            and history_record.peer_instance_digest is not None
            and hmac.compare_digest(
                host_record.peer_instance_digest,
                peer_instance_digest(
                    _HISTORY_ROLE, history_record.instance_id
                ),
            )
            and hmac.compare_digest(
                history_record.peer_instance_digest,
                peer_instance_digest(
                    _HOST_ROLE, host_record.instance_id
                ),
            )
        )
        if history_state == DOMAIN_STATE_PREPARED:
            if domain_match and peer_match:
                base.update(
                    status="prepared",
                    can_resume=True,
                    domain_match=True,
                    peer_match=True,
                    error_code="STORE_UNTRUSTED",
                )
            else:
                return _mismatch(domain_match, peer_match)
            return base
        if history_state == DOMAIN_STATE_ACTIVE:
            if domain_match and peer_match:
                base.update(
                    status="active",
                    active=True,
                    domain_match=True,
                    peer_match=True,
                )
            else:
                return _mismatch(domain_match, peer_match)
            return base
        return _partial()
    # host unbound, history prepared/active -> unrecoverable single-side.
    return _partial()


def _inspect_internal(
    host_store: Any, history_store: Any
) -> tuple[
    dict[str, Any],
    DomainBindingRecord | None,
    DomainBindingRecord | None,
    dict[str, Any],
    dict[str, Any],
]:
    from .store import (
        StoreError,
        StoreUnavailableError,
        StoreUntrustedError,
    )

    try:
        host_snapshot = _read_host_snapshot(host_store)
        history_snapshot = _read_history_snapshot(history_store)
    except StoreUntrustedError:
        sanitized = {
            "binding_version": DOMAIN_BINDING_VERSION,
            "status": "invalid",
            "active": False,
            "can_resume": False,
            "roles_ok": False,
            "domain_match": None,
            "peer_match": None,
            "host_state": "invalid",
            "history_state": "invalid",
            "host_schema": "invalid",
            "history_schema": "invalid",
            "host_empty": None,
            "history_empty": None,
            "host_exists": None,
            "history_exists": None,
            "host_binding_evidence": False,
            "history_binding_evidence": False,
            "error_code": "STORE_UNTRUSTED",
        }
        return sanitized, None, None, {}, {}
    except (StoreError, sqlite3.Error, OSError) as exc:
        code = (
            "STORE_UNTRUSTED"
            if isinstance(exc, StoreUntrustedError)
            else "STORAGE_UNAVAILABLE"
        )
        busy = isinstance(exc, sqlite3.Error) and _is_busy(exc)
        sanitized = {
            "binding_version": DOMAIN_BINDING_VERSION,
            "status": "busy" if busy else "unavailable",
            "active": False,
            "can_resume": False,
            "roles_ok": False,
            "domain_match": None,
            "peer_match": None,
            "host_state": "unavailable",
            "history_state": "unavailable",
            "host_schema": "unavailable",
            "history_schema": "unavailable",
            "host_empty": None,
            "history_empty": None,
            "host_exists": None,
            "history_exists": None,
            "host_binding_evidence": False,
            "history_binding_evidence": False,
            "error_code": code,
        }
        return sanitized, None, None, {}, {}
    host_record = host_snapshot["record"]
    history_record = history_snapshot["record"]
    sanitized = _pair_state(host_record, history_record)
    sanitized["host_empty"] = not host_snapshot["has_rows"]
    sanitized["history_empty"] = not history_snapshot["has_rows"]
    sanitized["host_exists"] = bool(host_snapshot["exists"])
    sanitized["history_exists"] = bool(history_snapshot["exists"])
    sanitized["host_schema"] = host_snapshot["schema"]
    sanitized["history_schema"] = history_snapshot["schema"]
    sanitized["host_binding_evidence"] = bool(
        host_snapshot["has_metadata_table"]
    )
    sanitized["history_binding_evidence"] = bool(
        history_snapshot["has_metadata_table"]
    )
    if (
        not host_snapshot["exists"]
        and sanitized["status"] != "unbound"
    ):
        sanitized["error_code"] = "STORAGE_UNAVAILABLE"
        sanitized["status"] = "unavailable"
    return (
        sanitized,
        host_record,
        history_record,
        host_snapshot,
        history_snapshot,
    )


def inspect_runtime_domain(
    host_store: Any, history_store: Any
) -> dict[str, Any]:
    """Read-only sanitized inspection (never writes or creates locks)."""

    from .history_store import SqliteHistoryStore
    from .store import SqliteStore

    if not isinstance(host_store, SqliteStore):
        raise TypeError("host_store must be a SqliteStore")
    if not isinstance(history_store, SqliteHistoryStore):
        raise TypeError("history_store must be a SqliteHistoryStore")
    host_path = os.path.abspath(host_store.path)
    history_path = os.path.abspath(history_store.path)
    if os.path.realpath(host_path) == os.path.realpath(history_path):
        raise ValueError("host and history stores must be distinct files")
    host_id = _path_identity(host_path)
    history_id = _path_identity(history_path)
    if host_id is not None and history_id is not None and host_id == history_id:
        raise ValueError("host and history stores must be distinct files")
    sanitized, _, _, _, _ = _inspect_internal(host_store, history_store)
    return sanitized


def _raw_inspect_domain(
    host_store: Any, history_store: Any
) -> tuple[
    dict[str, Any],
    DomainBindingRecord | None,
    DomainBindingRecord | None,
]:
    sanitized, host_record, history_record, _, _ = _inspect_internal(
        host_store, history_store
    )
    return sanitized, host_record, history_record


def _read_host_record_on_conn(
    conn: sqlite3.Connection,
) -> DomainBindingRecord:
    record = _read_metadata_row(conn, _HOST_ROLE)
    if record is None:
        raise _untrusted()
    return record


def _read_history_record_on_conn(
    conn: sqlite3.Connection,
) -> DomainBindingRecord:
    record = _read_metadata_row(conn, _HISTORY_ROLE)
    if record is None:
        raise _untrusted()
    return record


def _read_history_record_for_lock(
    history_store: Any,
) -> DomainBindingRecord:
    snapshot = _read_history_snapshot(history_store)
    record = snapshot["record"]
    if not isinstance(record, DomainBindingRecord):
        raise _untrusted()
    return record


def _pair_records_active(
    host_record: DomainBindingRecord | None,
    history_record: DomainBindingRecord | None,
) -> bool:
    return bool(_pair_state(host_record, history_record).get("active"))


def _metadata_table_fits_without_writes(
    store: Any, snapshot: dict[str, Any], role: str
) -> bool:
    if snapshot.get("has_metadata_table"):
        return True
    if not getattr(store, "_capacity_configured", False):
        return True
    from .capacity import DEFAULT_PAGE_SIZE

    page_size = snapshot.get("page_size") or getattr(
        store, "_page_size_configured", None
    )
    if not isinstance(page_size, int) or page_size <= 0:
        page_size = int(getattr(store, "_page_size", DEFAULT_PAGE_SIZE))
    schema = snapshot.get("schema")
    if role == _HISTORY_ROLE:
        capacity = getattr(store, "_capacity", None)
        if capacity is None:
            return False
    else:
        try:
            capacity = store._capacity_for_page_size(page_size)
        except Exception:
            return False
    effective = capacity.get("effective_page_limit")
    if effective is None:
        return True
    page_count = int(snapshot.get("page_count") or 0)
    freelist = int(snapshot.get("freelist_count") or 0)
    if schema in ("missing", "empty"):
        required_pages = 5
    else:
        required_pages = page_count + (0 if freelist > 0 else 1)
    return required_pages <= int(effective)


def _empty_pairing_report(*, allow_legacy: bool) -> dict[str, Any]:
    return {
        "tool": "runtime_domain_pairing",
        "schema_version": 1,
        "binding_version": DOMAIN_BINDING_VERSION,
        "status": "blocked",
        "action": "blocked",
        "applied": False,
        "allow_legacy": bool(allow_legacy),
        "legacy_rows_present": False,
        "error_code": None,
        "busy": False,
        "domain_binding": None,
        "errors": [],
    }


def _blocked_pairing(
    report: dict[str, Any],
    *,
    code: str,
    reason: str,
    busy: bool = False,
) -> dict[str, Any]:
    report["status"] = "busy" if busy else "blocked"
    report["action"] = "blocked"
    report["error_code"] = code
    report["busy"] = bool(busy)
    report["errors"].append(
        {
            "code": code,
            "reason": reason,
            **({"busy": True} if busy else {}),
        }
    )
    return report


def _refresh_applied(
    report: dict[str, Any],
    host_store: Any,
    history_store: Any,
    committed_phases: int,
) -> None:
    try:
        refreshed = inspect_runtime_domain(host_store, history_store)
        report["domain_binding"] = refreshed
    except Exception:
        refreshed = None
    report["applied"] = bool(
        committed_phases > 0
        or _pair_has_persisted_metadata(refreshed)
    )


def _host_snapshot_matches_expected(
    current: dict[str, Any], expected: dict[str, Any]
) -> bool:
    if bool(current.get("exists")) != bool(expected.get("exists")):
        return False
    if current.get("file_identity") != expected.get("file_identity"):
        return False
    if bool(current.get("has_metadata_table")) != bool(
        expected.get("has_metadata_table")
    ):
        return False
    current_record = current.get("record")
    expected_record = expected.get("record")
    if current_record is None and expected_record is None:
        return True
    return bool(
        _record_matches(current_record, expected_record)
    )


def _write_host_identity_tx(
    host_store: Any,
    expected_snapshot: dict[str, Any],
    *,
    create_schema_if_empty: bool,
    require_empty: bool,
) -> DomainBindingRecord:
    from .store import (
        StoreError,
        StoreUntrustedError,
        _TABLE_DDL_V2,
        _map_sqlite_error,
    )

    path = os.path.abspath(host_store.path)
    expected_exists = bool(expected_snapshot.get("exists"))
    expected_identity = expected_snapshot.get("file_identity")
    conn: sqlite3.Connection | None = None
    if expected_exists:
        try:
            info = os.stat(path)
        except OSError:
            raise _unavailable() from None
        if (
            not _stat.S_ISREG(info.st_mode)
            or (int(info.st_dev), int(info.st_ino))
            != expected_identity
        ):
            raise StoreUntrustedError()
        conn = host_store._connect(existing_only=True)
    else:
        if os.path.exists(path):
            raise StoreUntrustedError()
        conn = host_store._connect()
    try:
        # Determine schema before beginning the write transaction.
        pre_state = host_store._schema_snapshot(conn)
        if pre_state == "empty" and getattr(
            host_store, "_capacity_configured", False
        ):
            conn.execute("PRAGMA auto_vacuum = INCREMENTAL")
        conn.execute("BEGIN IMMEDIATE")
        try:
            state = host_store._schema_state(conn)
            if state == "empty":
                if not create_schema_if_empty:
                    raise StoreUntrustedError()
                conn.execute(_TABLE_DDL_V2)
                conn.execute("PRAGMA user_version = 2")
                state = "valid"
            if state not in ("v1", "valid"):
                raise StoreUntrustedError()
            if require_empty:
                row = conn.execute(
                    "SELECT 1 FROM tool_requests LIMIT 1"
                ).fetchone()
                if row is not None:
                    raise StoreUntrustedError()
            record = _write_identity_conn(
                conn,
                _HOST_ROLE,
                expected_snapshot.get("record"),
            )
            conn.execute("COMMIT")
            return record
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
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


def _write_history_identity_tx(
    history_store: Any,
    expected_snapshot: dict[str, Any],
    *,
    require_empty: bool,
) -> DomainBindingRecord:
    path = os.path.abspath(history_store.path)
    try:
        info = os.stat(path)
    except OSError:
        raise _unavailable() from None
    if (
        not _stat.S_ISREG(info.st_mode)
        or (int(info.st_dev), int(info.st_ino))
        != expected_snapshot.get("file_identity")
    ):
        raise _untrusted()
    with history_store._lock:
        conn: sqlite3.Connection | None = None
        try:
            conn = history_store._connect(existing_only=True)
            conn.execute("BEGIN IMMEDIATE")
            try:
                schema = history_store._ensure_schema(
                    conn, create=False, force=True
                )
                if schema not in ("v1", "v2"):
                    raise _untrusted()
                if require_empty:
                    row = conn.execute(
                        "SELECT 1 FROM cold_history LIMIT 1"
                    ).fetchone()
                    if row is not None:
                        raise _untrusted()
                record = _write_identity_conn(
                    conn,
                    _HISTORY_ROLE,
                    expected_snapshot.get("record"),
                )
                conn.execute("COMMIT")
                return record
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        except Exception as exc:
            raise history_store._map_error(exc) from None
        finally:
            if conn is not None:
                try:
                    history_store._release_connection(conn)
                except sqlite3.Error:
                    pass


def _write_host_prepared(
    host_store: Any,
    expected_record: DomainBindingRecord,
    *,
    expected_identity: tuple[int, int] | None,
    domain_id: bytes,
    peer_digest: bytes,
    require_empty: bool,
) -> DomainBindingRecord:
    from .store import StoreError, _map_sqlite_error

    path = os.path.abspath(host_store.path)
    try:
        info = os.stat(path)
    except OSError:
        raise _unavailable() from None
    if (
        not _stat.S_ISREG(info.st_mode)
        or expected_identity is None
        or (int(info.st_dev), int(info.st_ino)) != expected_identity
    ):
        raise _untrusted()
    conn: sqlite3.Connection | None = None
    try:
        conn = host_store._connect(existing_only=True)
        conn.execute("BEGIN IMMEDIATE")
        try:
            state = host_store._schema_state(conn)
            if state not in ("v1", "valid"):
                raise _untrusted()
            if require_empty:
                row = conn.execute(
                    "SELECT 1 FROM tool_requests LIMIT 1"
                ).fetchone()
                if row is not None:
                    raise _untrusted()
            record = _write_prepare_conn(
                conn,
                _HOST_ROLE,
                expected_record,
                domain_id=domain_id,
                peer_digest=peer_digest,
            )
            conn.execute("COMMIT")
            return record
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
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


def _write_history_prepared(
    history_store: Any,
    expected_record: DomainBindingRecord,
    *,
    expected_identity: tuple[int, int] | None,
    domain_id: bytes,
    peer_digest: bytes,
    require_empty: bool,
) -> DomainBindingRecord:
    path = os.path.abspath(history_store.path)
    try:
        info = os.stat(path)
    except OSError:
        raise _unavailable() from None
    if (
        not _stat.S_ISREG(info.st_mode)
        or expected_identity is None
        or (int(info.st_dev), int(info.st_ino)) != expected_identity
    ):
        raise _untrusted()
    with history_store._lock:
        conn: sqlite3.Connection | None = None
        try:
            conn = history_store._connect(existing_only=True)
            conn.execute("BEGIN IMMEDIATE")
            try:
                schema = history_store._ensure_schema(
                    conn, create=False, force=True
                )
                if schema not in ("v1", "v2"):
                    raise _untrusted()
                if require_empty:
                    row = conn.execute(
                        "SELECT 1 FROM cold_history LIMIT 1"
                    ).fetchone()
                    if row is not None:
                        raise _untrusted()
                record = _write_prepare_conn(
                    conn,
                    _HISTORY_ROLE,
                    expected_record,
                    domain_id=domain_id,
                    peer_digest=peer_digest,
                )
                conn.execute("COMMIT")
                return record
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        except Exception as exc:
            raise history_store._map_error(exc) from None
        finally:
            if conn is not None:
                try:
                    history_store._release_connection(conn)
                except sqlite3.Error:
                    pass


def _write_host_active(
    host_store: Any,
    expected_record: DomainBindingRecord,
    *,
    expected_identity: tuple[int, int] | None,
    peer_digest: bytes,
    require_empty: bool = False,
) -> DomainBindingRecord:
    from .store import StoreError, _map_sqlite_error

    path = os.path.abspath(host_store.path)
    try:
        info = os.stat(path)
    except OSError:
        raise _unavailable() from None
    if (
        not _stat.S_ISREG(info.st_mode)
        or expected_identity is None
        or (int(info.st_dev), int(info.st_ino)) != expected_identity
    ):
        raise _untrusted()
    conn: sqlite3.Connection | None = None
    try:
        conn = host_store._connect(existing_only=True)
        conn.execute("BEGIN IMMEDIATE")
        try:
            state = host_store._schema_state(conn)
            if state not in ("v1", "valid"):
                raise _untrusted()
            if require_empty:
                row = conn.execute(
                    "SELECT 1 FROM tool_requests LIMIT 1"
                ).fetchone()
                if row is not None:
                    raise _untrusted()
            record = _write_active_conn(
                conn,
                _HOST_ROLE,
                expected_record,
                peer_digest=peer_digest,
            )
            conn.execute("COMMIT")
            return record
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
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


def _write_history_active(
    history_store: Any,
    expected_record: DomainBindingRecord,
    *,
    expected_identity: tuple[int, int] | None,
    peer_digest: bytes,
    require_empty: bool = False,
) -> DomainBindingRecord:
    path = os.path.abspath(history_store.path)
    try:
        info = os.stat(path)
    except OSError:
        raise _unavailable() from None
    if (
        not _stat.S_ISREG(info.st_mode)
        or expected_identity is None
        or (int(info.st_dev), int(info.st_ino)) != expected_identity
    ):
        raise _untrusted()
    with history_store._lock:
        conn: sqlite3.Connection | None = None
        try:
            conn = history_store._connect(existing_only=True)
            conn.execute("BEGIN IMMEDIATE")
            try:
                schema = history_store._ensure_schema(
                    conn, create=False, force=True
                )
                if schema not in ("v1", "v2"):
                    raise _untrusted()
                if require_empty:
                    row = conn.execute(
                        "SELECT 1 FROM cold_history LIMIT 1"
                    ).fetchone()
                    if row is not None:
                        raise _untrusted()
                record = _write_active_conn(
                    conn,
                    _HISTORY_ROLE,
                    expected_record,
                    peer_digest=peer_digest,
                )
                conn.execute("COMMIT")
                return record
            except BaseException:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        except Exception as exc:
            raise history_store._map_error(exc) from None
        finally:
            if conn is not None:
                try:
                    history_store._release_connection(conn)
                except sqlite3.Error:
                    pass


def _plan_pairing(
    sanitized: dict[str, Any],
    host_record: DomainBindingRecord | None,
    history_record: DomainBindingRecord | None,
    host_snapshot: dict[str, Any],
    history_snapshot: dict[str, Any],
    *,
    allow_legacy: bool,
) -> tuple[str | None, str, str]:
    """Return (plan, error_code, reason)."""

    if sanitized.get("active"):
        return None, "", ""
    status = sanitized.get("status")
    if status == "invalid":
        return None, "STORE_UNTRUSTED", "malformed_binding"
    if sanitized.get("error_code") == "STORAGE_UNAVAILABLE" or status in (
        "unavailable",
        "busy",
    ):
        return None, "STORAGE_UNAVAILABLE", "store_unavailable"
    if status == "mismatch":
        return None, "STORE_UNTRUSTED", "target_commitment_mismatch"
    if status == "unbound":
        if (
            host_snapshot.get("has_rows")
            or history_snapshot.get("has_rows")
        ) and not allow_legacy:
            return None, "STORE_UNTRUSTED", "legacy_migration_required"
        return "create", "", ""
    if status == "prepared":
        if sanitized.get("host_state") == DOMAIN_STATE_PREPARED and sanitized.get("history_state") == DOMAIN_STATE_UNBOUND:
            if (
                history_snapshot.get("has_rows")
                and not allow_legacy
            ):
                return None, "STORE_UNTRUSTED", "legacy_migration_required"
            return "resume_prepare_history", "", ""
        if sanitized.get("host_state") == DOMAIN_STATE_PREPARED and sanitized.get("history_state") == DOMAIN_STATE_PREPARED:
            return "resume_activate_both", "", ""
        if sanitized.get("host_state") == DOMAIN_STATE_ACTIVE and sanitized.get("history_state") == DOMAIN_STATE_PREPARED:
            return "resume_activate_history", "", ""
        return None, "STORE_UNTRUSTED", "unexpected_prepared_state"
    if status == "partial":
        if (
            host_record is not None
            and history_record is None
            and host_record.state == DOMAIN_STATE_ACTIVE
        ):
            return None, "STORE_UNTRUSTED", "single_side_active"
        if (
            host_record is None
            and history_record is not None
            and history_record.state == DOMAIN_STATE_PREPARED
        ):
            return None, "STORE_UNTRUSTED", "single_side_history_prepared"
        return None, "STORE_UNTRUSTED", "single_side_residue"
    return None, "STORE_UNTRUSTED", "unexpected_binding_state"


def _pair_runtime_domains_impl(
    host_store: Any,
    history_store: Any,
    *,
    allow_legacy: bool,
    auto_only: bool,
) -> dict[str, Any]:
    from .history_store import SqliteHistoryStore, _has_local_guard
    from .store import (
        SqliteStore,
        StoreCapacityError,
        StoreError,
        StoreUnavailableError,
        StoreUntrustedError,
    )

    if not isinstance(host_store, SqliteStore):
        raise TypeError("host_store must be a SqliteStore")
    if not isinstance(history_store, SqliteHistoryStore):
        raise TypeError("history_store must be a SqliteHistoryStore")
    if not isinstance(allow_legacy, bool):
        raise TypeError("allow_legacy must be a bool")
    host_path = os.path.abspath(host_store.path)
    history_path = os.path.abspath(history_store.path)
    if os.path.realpath(host_path) == os.path.realpath(history_path):
        raise ValueError("host and history stores must be distinct files")
    host_id = _path_identity(host_path)
    history_id = _path_identity(history_path)
    if host_id is not None and history_id is not None and host_id == history_id:
        raise ValueError("host and history stores must be distinct files")
    report = _empty_pairing_report(allow_legacy=allow_legacy)
    try:
        (
            sanitized,
            host_record,
            history_record,
            host_snapshot,
            history_snapshot,
        ) = _inspect_internal(host_store, history_store)
    except Exception:
        return _blocked_pairing(
            report,
            code="STORAGE_UNAVAILABLE",
            reason="inspection_failed",
        )
    report["domain_binding"] = sanitized
    report["legacy_rows_present"] = bool(
        (host_snapshot.get("has_rows") if host_snapshot else False)
        or (
            history_snapshot.get("has_rows")
            if history_snapshot
            else False
        )
    )
    if sanitized["active"]:
        report.update(
            status="ok", action="already_bound", applied=False
        )
        return report
    plan, error_code, reason = _plan_pairing(
        sanitized,
        host_record,
        history_record,
        host_snapshot or {},
        history_snapshot or {},
        allow_legacy=allow_legacy,
    )
    if plan is None:
        return _blocked_pairing(
            report,
            code=error_code,
            reason=reason,
            busy=bool(sanitized.get("status") == "busy"),
        )
    if auto_only and plan != "create":
        return _blocked_pairing(
            report,
            code="STORE_UNTRUSTED",
            reason="auto_init_requires_new_unbound_pair",
        )
    if getattr(host_store, "_read_only_handle", False) or getattr(
        history_store, "_read_only_handle", False
    ):
        return _blocked_pairing(
            report,
            code="STORAGE_UNAVAILABLE",
            reason="read_only_store",
        )
    if plan in ("create", "resume_prepare_history") and not (
        _metadata_table_fits_without_writes(
            host_store, host_snapshot or {}, _HOST_ROLE
        )
        and _metadata_table_fits_without_writes(
            history_store, history_snapshot or {}, _HISTORY_ROLE
        )
    ):
        return _blocked_pairing(
            report,
            code="STORAGE_CAPACITY",
            reason="metadata_capacity_exceeded",
        )
    precheck_host = host_snapshot or {}
    precheck_history = history_snapshot or {}
    committed_phases = 0
    with history_store._lock:
        if (
            history_store._claim_guards
            or _has_local_guard(history_store._path)
        ):
            return _blocked_pairing(
                report,
                code="STORAGE_UNAVAILABLE",
                reason="active_claim_guard",
                busy=True,
            )
        host_lock_fd: int | None = None
        cold_guard_fd: int | None = None
        try:
            # If a history guard file already exists, probe it without
            # creating anything so an active in-flight claim rejects without
            # touching a missing host or host lock file.
            cold_lock_path = history_store._path + ".reliable.lock"
            if os.path.exists(cold_lock_path):
                cold_guard_fd = _acquire_lock_fd(
                    cold_lock_path, create=False
                )
                if cold_guard_fd is None:
                    return _blocked_pairing(
                        report,
                        code="STORAGE_UNAVAILABLE",
                        reason="active_claim_guard",
                        busy=True,
                    )
            host_lock_fd = _acquire_lock_fd(
                _host_lock_path(host_path)
            )
            if host_lock_fd is None:
                return _blocked_pairing(
                    report,
                    code="STORAGE_UNAVAILABLE",
                    reason="host_pairing_lock_busy",
                    busy=True,
                )
            if (
                history_store._claim_guards
                or _has_local_guard(history_store._path)
            ):
                return _blocked_pairing(
                    report,
                    code="STORAGE_UNAVAILABLE",
                    reason="active_claim_guard",
                    busy=True,
                )
            if cold_guard_fd is None:
                cold_guard_fd = history_store._acquire_guard_lock(
                    exclusive=True, blocking=False
                )
                if cold_guard_fd is None:
                    return _blocked_pairing(
                        report,
                        code="STORAGE_UNAVAILABLE",
                        reason="active_claim_guard",
                        busy=True,
                    )
            if (
                history_store._claim_guards
                or _has_local_guard(history_store._path)
            ):
                return _blocked_pairing(
                    report,
                    code="STORAGE_UNAVAILABLE",
                    reason="active_claim_guard",
                    busy=True,
                )
            (
                locked_sanitized,
                l_host,
                l_history,
                l_host_snap,
                l_history_snap,
            ) = _inspect_internal(host_store, history_store)
            report["domain_binding"] = locked_sanitized
            report["legacy_rows_present"] = bool(
                l_host_snap.get("has_rows")
                or l_history_snap.get("has_rows")
            )
            if locked_sanitized.get("active"):
                # Concurrent initializer already activated this exact pair.
                report.update(
                    status="ok",
                    action="already_bound",
                    applied=False,
                )
                return report
            locked_plan, locked_code, locked_reason = _plan_pairing(
                locked_sanitized,
                l_host,
                l_history,
                l_host_snap or {},
                l_history_snap or {},
                allow_legacy=allow_legacy,
            )
            if auto_only:
                if locked_plan != "create":
                    return _blocked_pairing(
                        report,
                        code="STORE_UNTRUSTED",
                        reason="auto_init_requires_new_unbound_pair",
                    )
                if not (
                    _host_snapshot_matches_expected(
                        l_host_snap, precheck_host
                    )
                    and _host_snapshot_matches_expected(
                        l_history_snap, precheck_history
                    )
                ):
                    return _blocked_pairing(
                        report,
                        code="STORE_UNTRUSTED",
                        reason="auto_init_identity_changed",
                    )
            if locked_plan is None:
                return _blocked_pairing(
                    report,
                    code=locked_code,
                    reason=locked_reason,
                    busy=bool(
                        locked_sanitized.get("status") == "busy"
                    ),
                )
            if locked_plan in ("create", "resume_prepare_history") and not (
                _metadata_table_fits_without_writes(
                    host_store, l_host_snap or {}, _HOST_ROLE
                )
                and _metadata_table_fits_without_writes(
                    history_store,
                    l_history_snap or {},
                    _HISTORY_ROLE,
                )
            ):
                return _blocked_pairing(
                    report,
                    code="STORAGE_CAPACITY",
                    reason="metadata_capacity_exceeded",
                )
            require_empty = bool(auto_only)
            action = "created" if locked_plan == "create" else "resumed"
            try:
                if locked_plan == "create":
                    host_identity = (
                        l_host_snap or {}
                    ).get("file_identity")
                    history_identity = (
                        l_history_snap or {}
                    ).get("file_identity")
                    # Phase 0: establish/verify unbound store identities.
                    host_unbound = _write_host_identity_tx(
                        host_store,
                        l_host_snap,
                        create_schema_if_empty=True,
                        require_empty=require_empty,
                    )
                    committed_phases += 1
                    history_unbound = _write_history_identity_tx(
                        history_store,
                        l_history_snap,
                        require_empty=require_empty,
                    )
                    committed_phases += 1
                    host_identity = _path_identity(host_path)
                    history_identity = _path_identity(history_path)
                    if (
                        host_identity is None
                        or history_identity is None
                    ):
                        raise StoreUnavailableError()
                    domain_id = secrets.token_bytes(32)
                    host_peer = peer_instance_digest(
                        _HISTORY_ROLE, history_unbound.instance_id
                    )
                    history_peer = peer_instance_digest(
                        _HOST_ROLE, host_unbound.instance_id
                    )
                    # Phase 1: host commits the target history identity.
                    host_prepared = _write_host_prepared(
                        host_store,
                        host_unbound,
                        expected_identity=host_identity,
                        domain_id=domain_id,
                        peer_digest=host_peer,
                        require_empty=require_empty,
                    )
                    committed_phases += 1
                    # Phase 2: history commits the target host identity.
                    history_prepared = (
                        _write_history_prepared(
                            history_store,
                            history_unbound,
                            expected_identity=history_identity,
                            domain_id=domain_id,
                            peer_digest=history_peer,
                            require_empty=require_empty,
                        )
                    )
                    committed_phases += 1
                    # Phase 3: activate host, then history.
                    _write_host_active(
                        host_store,
                        host_prepared,
                        expected_identity=host_identity,
                        peer_digest=host_peer,
                        require_empty=require_empty,
                    )
                    committed_phases += 1
                    _write_history_active(
                        history_store,
                        history_prepared,
                        expected_identity=history_identity,
                        peer_digest=history_peer,
                        require_empty=require_empty,
                    )
                    committed_phases += 1
                elif locked_plan == "resume_prepare_history":
                    assert l_host is not None and l_history is not None
                    if not l_host.domain_id or not l_host.peer_instance_digest:
                        raise StoreUntrustedError()
                    history_identity = (
                        l_history_snap or {}
                    ).get("file_identity")
                    host_identity = (
                        l_host_snap or {}
                    ).get("file_identity")
                    history_prepared = (
                        _write_history_prepared(
                            history_store,
                            l_history,
                            expected_identity=history_identity,
                            domain_id=l_host.domain_id,
                            peer_digest=peer_instance_digest(
                                _HOST_ROLE, l_host.instance_id
                            ),
                            require_empty=require_empty,
                        )
                    )
                    committed_phases += 1
                    _write_host_active(
                        host_store,
                        l_host,
                        expected_identity=host_identity,
                        peer_digest=l_host.peer_instance_digest,
                    )
                    committed_phases += 1
                    _write_history_active(
                        history_store,
                        history_prepared,
                        expected_identity=history_identity,
                        peer_digest=peer_instance_digest(
                            _HOST_ROLE, l_host.instance_id
                        ),
                    )
                    committed_phases += 1
                elif locked_plan == "resume_activate_both":
                    assert l_host is not None and l_history is not None
                    if (
                        l_host.peer_instance_digest is None
                        or l_history.peer_instance_digest is None
                    ):
                        raise StoreUntrustedError()
                    host_identity = (
                        l_host_snap or {}
                    ).get("file_identity")
                    history_identity = (
                        l_history_snap or {}
                    ).get("file_identity")
                    _write_host_active(
                        host_store,
                        l_host,
                        expected_identity=host_identity,
                        peer_digest=l_host.peer_instance_digest,
                    )
                    committed_phases += 1
                    _write_history_active(
                        history_store,
                        l_history,
                        expected_identity=history_identity,
                        peer_digest=l_history.peer_instance_digest,
                    )
                    committed_phases += 1
                elif locked_plan == "resume_activate_history":
                    assert l_host is not None and l_history is not None
                    if (
                        l_host.peer_instance_digest is None
                        or l_history.peer_instance_digest is None
                    ):
                        raise StoreUntrustedError()
                    history_identity = (
                        l_history_snap or {}
                    ).get("file_identity")
                    _write_history_active(
                        history_store,
                        l_history,
                        expected_identity=history_identity,
                        peer_digest=l_history.peer_instance_digest,
                    )
                    committed_phases += 1
                else:
                    return _blocked_pairing(
                        report,
                        code="STORE_UNTRUSTED",
                        reason="unexpected_binding_state",
                    )
                final = inspect_runtime_domain(
                    host_store, history_store
                )
                report["domain_binding"] = final
                if not final.get("active"):
                    report["applied"] = bool(committed_phases > 0)
                    return _blocked_pairing(
                        report,
                        code="STORE_UNTRUSTED",
                        reason="final_verification_failed",
                    )
                report.update(
                    status="ok",
                    action=action,
                    applied=bool(committed_phases > 0),
                )
                return report
            except StoreCapacityError:
                _refresh_applied(
                    report, host_store, history_store, committed_phases
                )
                return _blocked_pairing(
                    report,
                    code="STORAGE_CAPACITY",
                    reason="metadata_capacity_exceeded",
                )
            except StoreUntrustedError:
                _refresh_applied(
                    report, host_store, history_store, committed_phases
                )
                return _blocked_pairing(
                    report,
                    code="STORE_UNTRUSTED",
                    reason="binding_untrusted",
                )
            except StoreUnavailableError:
                _refresh_applied(
                    report, host_store, history_store, committed_phases
                )
                return _blocked_pairing(
                    report,
                    code="STORAGE_UNAVAILABLE",
                    reason="store_unavailable",
                )
            except (sqlite3.Error, OSError) as exc:
                _refresh_applied(
                    report, host_store, history_store, committed_phases
                )
                return _blocked_pairing(
                    report,
                    code="STORAGE_UNAVAILABLE",
                    reason="write_failed",
                    busy=_is_busy(exc),
                )
            except StoreError as exc:
                _refresh_applied(
                    report, host_store, history_store, committed_phases
                )
                return _blocked_pairing(
                    report,
                    code=exc.code
                    if exc.code
                    in (
                        "STORE_UNTRUSTED",
                        "STORAGE_UNAVAILABLE",
                        "STORAGE_CAPACITY",
                    )
                    else "STORAGE_UNAVAILABLE",
                    reason="store_error",
                    busy=bool(exc.code == "STORAGE_UNAVAILABLE"),
                )
        except Exception:
            _refresh_applied(
                report, host_store, history_store, committed_phases
            )
            return _blocked_pairing(
                report,
                code="STORAGE_UNAVAILABLE",
                reason="pairing_exception",
            )
        finally:
            if cold_guard_fd is not None:
                history_store._release_guard_fd(cold_guard_fd)
            _release_lock_fd(host_lock_fd)


def pair_runtime_domains(
    host_store: Any,
    history_store: Any,
    *,
    allow_legacy: bool = False,
) -> dict[str, Any]:
    """Explicitly create, resume or verify a trusted persistent domain pair."""

    return _pair_runtime_domains_impl(
        host_store,
        history_store,
        allow_legacy=allow_legacy,
        auto_only=False,
    )


def validate_runtime_domain(
    host_store: Any,
    history_store: Any,
    *,
    expected_host: DomainBindingRecord | None = None,
    expected_history: DomainBindingRecord | None = None,
    auto_new: bool = False,
    diagnostic: dict[str, Any] | None = None,
) -> tuple[
    str | None,
    tuple[DomainBindingRecord, DomainBindingRecord] | None,
]:
    """Validate a dual-store pair for runtime use.

    Pinned expectations never auto-initialize.  A metadata table containing
    zero rows is invalid; it is never treated as unbound.  Old v1 dual stores
    are accepted without binding only when both sides truly have no binding
    metadata at all.  If either side carries binding evidence, both sides are
    always validated even for a legacy v1 cold store.
    """

    pinned = expected_host is not None or expected_history is not None
    if isinstance(diagnostic, dict):
        diagnostic.clear()
        diagnostic.update(
            {
                "auto_new": bool(
                    auto_new and expected_host is None and expected_history is None
                ),
                "expected_pinned": pinned,
                "validation_path": "fast",
            }
        )
    try:
        fast_pair = _validate_active_pair_fast(
            host_store,
            history_store,
            expected_host,
            expected_history,
            diagnostic=diagnostic,
        )
    except _FastValidationFailure as exc:
        _domain_diag_update(
            diagnostic,
            validation_path="fast",
            validation_outcome="failed",
            code=exc.code,
        )
        return exc.code, None
    if fast_pair is not _FAST_FALLBACK:
        return None, fast_pair
    # Only explicit unpinned compatibility/uninitialized states may fall
    # back to the full inspection/auto-new/legacy path.
    if pinned:
        _domain_diag_update(
            diagnostic,
            validation_path="fast",
            validation_outcome="failed",
            reason="pinned_fallback",
            code="STORE_UNTRUSTED",
        )
        return "STORE_UNTRUSTED", None
    _domain_diag_update(
        diagnostic,
        validation_path="full_fallback",
        validation_source="full_fallback_inspect",
    )
    try:
        (
            sanitized,
            host_record,
            history_record,
            host_snapshot,
            history_snapshot,
        ) = _inspect_internal(host_store, history_store)
    except Exception as exc:
        _domain_diag_error(diagnostic, exc)
        _domain_diag_update(
            diagnostic,
            validation_source="full_fallback_inspect",
            validation_outcome="failed",
            code="STORAGE_UNAVAILABLE",
        )
        return "STORAGE_UNAVAILABLE", None
    pinned = expected_host is not None or expected_history is not None
    if sanitized.get("active"):
        if pinned:
            if not (
                _record_matches(host_record, expected_host)
                and _record_matches(
                    history_record, expected_history
                )
            ):
                return "STORE_UNTRUSTED", None
        assert host_record is not None and history_record is not None
        return None, (host_record, history_record)
    if pinned:
        if sanitized.get("error_code") == "STORAGE_UNAVAILABLE":
            _domain_diag_update(
                diagnostic,
                validation_outcome="failed",
                reason="pinned_full_inspect_unavailable",
                code="STORAGE_UNAVAILABLE",
            )
            return "STORAGE_UNAVAILABLE", None
        _domain_diag_update(
            diagnostic,
            validation_outcome="failed",
            reason="pinned_full_inspect_untrusted",
            code="STORE_UNTRUSTED",
        )
        return "STORE_UNTRUSTED", None
    status = sanitized.get("status")
    if status in ("unavailable", "busy"):
        _domain_diag_update(
            diagnostic,
            validation_outcome="failed",
            reason="full_inspect_busy",
            code="STORAGE_UNAVAILABLE",
        )
        return "STORAGE_UNAVAILABLE", None
    if status == "invalid":
        _domain_diag_update(
            diagnostic,
            validation_outcome="failed",
            reason="full_inspect_invalid",
            code="STORE_UNTRUSTED",
        )
        return "STORE_UNTRUSTED", None
    # Legacy v1 dual compatibility only when neither store has metadata.
    host_has_meta = bool(
        host_snapshot.get("has_metadata_table")
    ) or host_record is not None
    history_has_meta = bool(
        history_snapshot.get("has_metadata_table")
    ) or history_record is not None
    if (
        status == "unbound"
        and not host_has_meta
        and not history_has_meta
        and history_snapshot.get("schema") == "v1"
    ):
        return None, None
    if status == "unbound":
        if not auto_new:
            return "STORE_UNTRUSTED", None
        if (
            history_snapshot.get("schema") != "v2"
            or history_has_meta
            and not (
                history_record is not None
                and history_record.state == DOMAIN_STATE_UNBOUND
            )
        ):
            return "STORE_UNTRUSTED", None
        if (
            host_snapshot.get("schema")
            not in ("missing", "empty", "valid")
            or not host_snapshot.get("exists", False)
            and host_record is not None
        ):
            return "STORE_UNTRUSTED", None
        if (
            not sanitized.get("host_empty")
            or not sanitized.get("history_empty")
        ):
            return "STORE_UNTRUSTED", None
        if (
            host_has_meta
            and not (
                host_record is not None
                and host_record.state == DOMAIN_STATE_UNBOUND
            )
        ):
            return "STORE_UNTRUSTED", None
        report = _pair_runtime_domains_impl(
            host_store,
            history_store,
            allow_legacy=False,
            auto_only=True,
        )
        if report.get("status") == "ok":
            final, f_host, f_history, _, _ = _inspect_internal(
                host_store, history_store
            )
            if (
                final.get("active")
                and f_host is not None
                and f_history is not None
            ):
                return None, (f_host, f_history)
        if report.get("error_code") == "STORAGE_CAPACITY":
            return "STORAGE_CAPACITY", None
        if report.get("error_code") == "STORAGE_UNAVAILABLE":
            return "STORAGE_UNAVAILABLE", None
        return "STORE_UNTRUSTED", None
    if status in ("mismatch", "partial", "prepared"):
        return "STORE_UNTRUSTED", None
    if sanitized.get("error_code") == "STORAGE_UNAVAILABLE":
        return "STORAGE_UNAVAILABLE", None
    return "STORE_UNTRUSTED", None


def ensure_runtime_domain(
    host_store: Any,
    history_store: Any,
    *,
    auto_new: bool = True,
) -> str | None:
    code, _ = validate_runtime_domain(
        host_store, history_store, auto_new=auto_new
    )
    return code
