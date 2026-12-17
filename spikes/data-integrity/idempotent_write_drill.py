#!/usr/bin/env python3
"""D22 合成 SQLite 幂等写入受理契约演练（D22/D23 共用合成小表与边界）。

仅在本工具自建的临时合成工作区/小型专用表上验证：可信上下文/权限分离、
canonical payload、owner+principal+operation_scope(含 character)+key_digest
幂等账本、expected_version、稳定 operation 与 Outbox 同事务全或无、并发与
故障回滚/回包丢失/关闭重开重试。不是生产 API、schema 或保留期策略。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402

REPORT_FORMAT = "u-aetheria.idempotent-write-report-v1"
REPORT_VERSION = 1
SCENARIO_NAMES = (
    "idempotency_replay_version_and_scope",
    "concurrent_same_key_single_effect",
    "fault_rollback_response_loss_and_reopen",
)
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
STORE_FORMAT = "u-aetheria.synthetic-contract-store-v1"
STORE_FORMAT_VERSION = "1"
STORE_SCHEMA_VERSION = "1"
ROLES = ("sender", "receiver")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
RESOURCE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
OPERATION_ID_RE = re.compile(r"^op-[0-9a-f]{32}$")
EVENT_ID_RE = re.compile(r"^evt-[0-9a-f]{32}$")
EFFECT_ID_RE = re.compile(r"^eff-[0-9a-f]{32}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
VALID_OPERATIONS = ("create_resource", "update_resource")
CREATE_FIELDS = {"resource_id", "expected_version", "kind", "title", "tags"}
UPDATE_FIELDS = {"resource_id", "expected_version", "title", "tags"}
CONTEXT_KEYS = {
    "owner_id",
    "principal_id",
    "character_id",
    "permission_version",
    "permission_active",
    "allowed_operation_scopes",
}
OWNER_CHARACTERS = {
    "owner-alpha": ("character-alpha", "character-alpha-2"),
    "owner-beta": ("character-beta",),
}
OWNER_PRINCIPALS = {
    "owner-alpha": ("principal-alpha", "principal-alpha-2"),
    "owner-beta": ("principal-beta",),
}
ALL_CHARACTERS = tuple(c for chars in OWNER_CHARACTERS.values() for c in chars)
ALL_SCOPES = tuple(f"character:{c}:resource_write" for c in ALL_CHARACTERS)
SQLITE_INT_MAX = 2**63 - 1
BUSY_TIMEOUT_SECONDS = 0.5
MAX_BUSY_WAIT_SECONDS = 2.0
TIMEOUT_LIMIT = 2.0
HANDLE_KEYS = {
    "ws",
    "name",
    "role",
    "path",
    "dir_identity",
    "main_identity",
    "token",
}
SCENARIO_CHECKS = {
    "idempotency_replay_version_and_scope": (
        "replay_same_key_and_canonical_payload",
        "replay_after_version_advanced_returns_current_state",
        "idempotency_conflict_distinct_from_version_conflict",
        "permission_rechecked_on_replay",
        "cross_scope_same_key_isolated",
        "key_digest_only_and_request_id_not_key",
        "source_anchors_and_existing_result_protected",
        "cleanup_ok",
    ),
    "concurrent_same_key_single_effect": (
        "concurrent_same_payload_one_create_same_operation",
        "concurrent_different_payload_one_conflict_single_effect",
        "counts_single_resource_operation_ledger_outbox",
        "no_infinite_wait_or_residual_lock",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "fault_rollback_response_loss_and_reopen": (
        "mid_transaction_failure_rolls_back_all_tables",
        "failure_sanitized_and_retry_succeeds_once",
        "response_lost_after_commit_reopen_retry_replays",
        "no_duplicate_effect_after_reopen",
        "no_residual_lock",
        "source_anchors_and_existing_result_protected",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "idempotency_replay_version_and_scope": (
        "create_operations",
        "replayed_operations",
        "idempotency_conflicts",
        "version_conflicts",
        "permission_denied",
        "cross_scope_operations",
        "outbox_events",
    ),
    "concurrent_same_key_single_effect": (
        "same_payload_successes",
        "same_payload_created",
        "same_payload_replayed",
        "diff_payload_successes",
        "diff_payload_conflicts",
        "resources",
        "operations",
        "ledger_rows",
        "outbox_events",
    ),
    "fault_rollback_response_loss_and_reopen": (
        "rollback_resources_after_failure",
        "rollback_operations_after_failure",
        "rollback_ledger_after_failure",
        "rollback_outbox_after_failure",
        "reopen_resources",
        "reopen_operations",
        "reopen_outbox_events",
        "reopen_replayed",
    ),
}
SCENARIO_SUMMARY_TYPES: dict[str, dict[str, type]] = {
    name: {key: int for key in keys} for name, keys in SCENARIO_SUMMARY_KEYS.items()
}
FIXED_LIMITS = [
    "synthetic_dedicated_small_tables_only",
    "not_production_api_schema_or_retention_policy",
    "single_process_synthetic_workspace_controlled_connections_only",
    "reports_never_include_raw_content_keys_ids_paths_sql_or_errors",
]

SENDER_SCHEMA = (
    """
    CREATE TABLE contract_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    CREATE TABLE synthetic_resources (
        owner_id TEXT NOT NULL,
        character_id TEXT NOT NULL,
        resource_id TEXT NOT NULL,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        tags_json TEXT NOT NULL,
        version INTEGER NOT NULL,
        state TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (owner_id, character_id, resource_id)
    );
    CREATE TABLE operations (
        operation_id TEXT PRIMARY KEY,
        owner_id TEXT NOT NULL,
        principal_id TEXT NOT NULL,
        character_id TEXT NOT NULL,
        operation_scope TEXT NOT NULL,
        operation_type TEXT NOT NULL,
        payload_hash TEXT NOT NULL,
        resource_id TEXT NOT NULL,
        status TEXT NOT NULL,
        permission_version INTEGER NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE idempotency_ledger (
        owner_id TEXT NOT NULL,
        principal_id TEXT NOT NULL,
        operation_scope TEXT NOT NULL,
        key_digest TEXT NOT NULL,
        payload_hash TEXT NOT NULL,
        operation_id TEXT NOT NULL,
        resource_id TEXT NOT NULL,
        created_at TEXT NOT NULL,
        PRIMARY KEY (owner_id, principal_id, operation_scope, key_digest),
        FOREIGN KEY (operation_id) REFERENCES operations(operation_id)
    );
    CREATE TABLE outbox_events (
        event_id TEXT PRIMARY KEY,
        operation_id TEXT NOT NULL UNIQUE,
        owner_id TEXT NOT NULL,
        principal_id TEXT NOT NULL,
        character_id TEXT NOT NULL,
        operation_scope TEXT NOT NULL,
        resource_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        payload_hash TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        status TEXT NOT NULL,
        receipt_json TEXT,
        receipt_digest TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        FOREIGN KEY (operation_id) REFERENCES operations(operation_id)
    );
    """
)
RECEIVER_SCHEMA = (
    """
    CREATE TABLE contract_meta (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    CREATE TABLE inbox_events (
        event_id TEXT PRIMARY KEY,
        operation_id TEXT NOT NULL UNIQUE,
        owner_id TEXT NOT NULL,
        character_id TEXT NOT NULL,
        operation_scope TEXT NOT NULL,
        resource_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        payload_hash TEXT NOT NULL,
        payload_json TEXT NOT NULL,
        effect_id TEXT NOT NULL UNIQUE,
        status TEXT NOT NULL,
        received_at TEXT NOT NULL
    );
    CREATE TABLE receiver_effects (
        effect_id TEXT PRIMARY KEY,
        event_id TEXT NOT NULL UNIQUE,
        operation_id TEXT NOT NULL UNIQUE,
        owner_id TEXT NOT NULL,
        character_id TEXT NOT NULL,
        operation_scope TEXT NOT NULL,
        resource_id TEXT NOT NULL,
        payload_hash TEXT NOT NULL,
        effect_value_json TEXT NOT NULL,
        applied_at TEXT NOT NULL
    );
    """
)

_STORE_REGISTRY: dict[object, dict[str, Any]] = {}
_CONNECTION_REGISTRY: dict[int, tuple[object, Path, sqlite3.Connection]] = {}


class ContractError(Exception):
    """D22 公共脱敏错误基类。"""


class ContractValidationError(ContractError):
    pass


class ContractSafetyError(ContractError):
    pass


class _RequestError(Exception):
    def __init__(self, code: str, http_status: int, retryable: bool = False):
        super().__init__(code)
        self.code = code
        self.http_status = http_status
        self.retryable = retryable


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _is_hex64(value: Any) -> bool:
    return type(value) is str and HEX64_RE.fullmatch(value) is not None


def _is_utc_timestamp(value: Any) -> bool:
    return (
        type(value) is str
        and len(value) == 20
        and value[4] == "-"
        and value[7] == "-"
        and value[10] == "T"
        and value[13] == ":"
        and value[16] == ":"
        and value[19] == "Z"
        and value[:4].isdigit()
        and value[5:7].isdigit()
        and value[8:10].isdigit()
        and value[11:13].isdigit()
        and value[14:16].isdigit()
        and value[17:19].isdigit()
    )


def operation_scope_for(character_id: str) -> str:
    return f"character:{character_id}:resource_write"


def make_context(
    owner_id: str,
    principal_id: str,
    character_id: str,
    *,
    permission_version: int = 1,
    permission_active: bool = True,
    allowed_operation_scopes: tuple[str, ...] | list[str] | None = None,
) -> dict[str, Any]:
    scopes = (
        tuple(allowed_operation_scopes)
        if allowed_operation_scopes is not None
        else (operation_scope_for(character_id),)
    )
    return {
        "owner_id": owner_id,
        "principal_id": principal_id,
        "character_id": character_id,
        "permission_version": permission_version,
        "permission_active": permission_active,
        "allowed_operation_scopes": scopes,
    }


def _guard_no_symlink_chain(path: Path) -> None:
    current = Path(os.path.abspath(path))
    while True:
        try:
            st = os.lstat(current)
        except OSError:
            raise ContractSafetyError("workspace directory unavailable") from None
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise ContractSafetyError("workspace directory unsafe")
        if Path(os.path.realpath(current)) != current:
            raise ContractSafetyError("workspace parent symlink unsafe")
        if current.parent == current:
            break
        current = current.parent


def workspace_ok(ws: Any) -> lc.Workspace:
    if not isinstance(ws, lc.Workspace):
        raise ContractValidationError("workspace required")
    root = ws.root
    if not isinstance(root, Path) or not root.is_absolute():
        raise ContractSafetyError("workspace path invalid")
    _guard_no_symlink_chain(root)
    try:
        opened = lc.Workspace.open(root)
    except Exception:
        raise ContractSafetyError("workspace invalid") from None
    if (
        opened.root != root
        or opened.workspace_id != ws.workspace_id
        or opened.nonce != ws.nonce
        or not root.name.startswith(lc.WORKSPACE_PREFIX)
    ):
        raise ContractSafetyError("workspace identity mismatch")
    return opened


def create_contract_workspace(
    owned_workspaces: list[Path] | None = None,
) -> lc.Workspace:
    ws = lc.Workspace.create()
    if owned_workspaces is not None:
        owned_workspaces.append(ws.root)
    return ws


def create_workspace_anchors(ws: lc.Workspace) -> dict[str, tuple[Path, str]]:
    workspace_ok(ws)
    anchors: dict[str, tuple[Path, str]] = {}
    for key, name, data in (
        ("existing_result", "existing-result.json", b'{"synthetic_sentinel":true}\n'),
        ("source_anchor", "source-anchor.json", b'{"synthetic_source_anchor":true}\n'),
    ):
        target = cd.guard_direct_child_target(
            ws.root,
            ws.work_root,
            ws.work_root / name,
            ContractSafetyError,
            sidecar_suffixes=(),
        )
        try:
            cd.write_bytes_exclusive(target, data, 0o600)
            cd.fsync_dir(ws.work_root)
        except OSError:
            raise ContractSafetyError("cannot create workspace anchor") from None
        anchors[key] = (target, hashlib.sha256(data).hexdigest())
    return anchors


def verify_workspace_anchors(
    anchors: dict[str, tuple[Path, str]],
) -> bool:
    try:
        return all(
            path.is_file() and cd.sha256_file(path) == digest
            for path, digest in anchors.values()
        )
    except OSError:
        return False


def _guard_sidecars_none(path: Path) -> bool:
    for suffix in cd.SIDECAR_SUFFIXES:
        if os.path.lexists(str(path) + suffix):
            return False
    return True


def _guard_sidecars_guard(handle: dict[str, Any], path: Path) -> bool:
    # WAL/SHM must never appear in rollback-journal synthetic stores.
    for suffix in ("-wal", "-shm"):
        if os.path.lexists(str(path) + suffix):
            return False
    journal = Path(str(path) + "-journal")
    if not os.path.lexists(journal):
        return True
    token = handle["token"]
    for _attempt in range(2):
        active = any(
            isinstance(entry, tuple)
            and len(entry) == 3
            and entry[0] is token
            and entry[1] == path
            and bool(entry[2].in_transaction)
            for entry in _CONNECTION_REGISTRY.values()
        )
        if not active:
            # Another controlled connection may be finishing commit/cleanup.
            time.sleep(0.002)
            active = any(
                isinstance(entry, tuple)
                and len(entry) == 3
                and entry[0] is token
                and entry[1] == path
                and bool(entry[2].in_transaction)
                for entry in _CONNECTION_REGISTRY.values()
            )
        try:
            st = os.lstat(journal)
        except FileNotFoundError:
            return True
        except OSError:
            return False
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or Path(os.path.realpath(journal.parent)) != path.parent
            or journal.parent != path.parent
        ):
            return False
        if active:
            return True
    return False


def _verify_store_meta(conn: sqlite3.Connection, handle: dict[str, Any]) -> None:
    try:
        rows = conn.execute("SELECT key,value FROM contract_meta ORDER BY key").fetchall()
    except sqlite3.Error:
        raise ContractSafetyError("store metadata unreadable") from None
    meta = {str(row[0]): row[1] for row in rows if type(row) is tuple and len(row) == 2}
    ws = handle["ws"]
    if (
        len(rows) != 7
        or set(meta) != {
            "format",
            "format_version",
            "schema_version",
            "workspace_id",
            "nonce",
            "role",
            "owner_scope",
        }
        or meta.get("format") != STORE_FORMAT
        or meta.get("format_version") != STORE_FORMAT_VERSION
        or meta.get("schema_version") != STORE_SCHEMA_VERSION
        or meta.get("workspace_id") != ws.workspace_id
        or meta.get("nonce") != ws.nonce
        or meta.get("role") != handle["role"]
        or meta.get("owner_scope")
        != (
            "synthetic_sender_fixed_scopes_v1"
            if handle["role"] == "sender"
            else "synthetic_receiver_owner_alpha_v1"
        )
    ):
        raise ContractSafetyError("store authority metadata mismatch")


def create_store(ws: lc.Workspace, name: str, *, role: str) -> dict[str, Any]:
    workspace_ok(ws)
    if role not in ROLES:
        raise ContractValidationError("store role invalid")
    if type(name) is not str or not NAME_RE.fullmatch(name):
        raise ContractValidationError("store name invalid")
    path = ws.work_root / f"{role}-{name}.sqlite3"
    target = cd.guard_direct_child_target(
        ws.root,
        ws.work_root,
        path,
        ContractSafetyError,
        sidecar_suffixes=cd.SIDECAR_SUFFIXES,
    )
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        raise ContractSafetyError("cannot create synthetic store") from None
    os.close(fd)
    main_identity: tuple[int, int] | None = None
    try:
        st = os.lstat(target)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ContractSafetyError("synthetic store alias unsafe")
        main_identity = (st.st_dev, st.st_ino)
        conn = sqlite3.connect(str(target), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(SENDER_SCHEMA if role == "sender" else RECEIVER_SCHEMA)
            conn.execute("BEGIN IMMEDIATE")
            meta = {
                "format": STORE_FORMAT,
                "format_version": STORE_FORMAT_VERSION,
                "schema_version": STORE_SCHEMA_VERSION,
                "workspace_id": ws.workspace_id,
                "nonce": ws.nonce,
                "role": role,
                "owner_scope": (
                    "synthetic_sender_fixed_scopes_v1"
                    if role == "sender"
                    else "synthetic_receiver_owner_alpha_v1"
                ),
            }
            conn.executemany(
                "INSERT INTO contract_meta(key,value) VALUES(?,?)",
                sorted(meta.items()),
            )
            conn.execute("COMMIT")
        finally:
            conn.close()
        side_st = os.lstat(ws.work_root)
        if stat.S_ISLNK(side_st.st_mode) or not stat.S_ISDIR(side_st.st_mode):
            raise ContractSafetyError("workspace work directory unsafe")
        if not _guard_sidecars_none(target):
            raise ContractSafetyError("synthetic store sidecar collision")
        handle = {
            "ws": ws,
            "name": name,
            "role": role,
            "path": target,
            "dir_identity": (side_st.st_dev, side_st.st_ino),
            "main_identity": main_identity,
            "token": object(),
        }
        _STORE_REGISTRY[handle["token"]] = handle
        return handle
    except BaseException:
        if main_identity is not None:
            try:
                st = os.lstat(target)
                if (
                    stat.S_ISREG(st.st_mode)
                    and not stat.S_ISLNK(st.st_mode)
                    and (st.st_dev, st.st_ino) == main_identity
                ):
                    os.unlink(target)
            except OSError:
                pass
        raise


def guard_store(handle: Any) -> dict[str, Any]:
    if type(handle) is not dict:
        raise ContractValidationError("bound store handle required")
    if set(handle) != HANDLE_KEYS:
        raise ContractSafetyError("store handle fields invalid")
    ws = handle["ws"]
    opened = workspace_ok(ws)
    role = handle["role"]
    name = handle["name"]
    if role not in ROLES or type(name) is not str or not NAME_RE.fullmatch(name):
        raise ContractSafetyError("store handle identity invalid")
    if (
        handle["path"] != ws.work_root / f"{role}-{name}.sqlite3"
        or not isinstance(handle["path"], Path)
    ):
        raise ContractSafetyError("store path mismatch")
    try:
        work_st = os.lstat(ws.work_root)
    except OSError:
        raise ContractSafetyError("workspace work unavailable") from None
    if (
        stat.S_ISLNK(work_st.st_mode)
        or not stat.S_ISDIR(work_st.st_mode)
        or Path(os.path.realpath(ws.work_root)) != ws.work_root
        or (work_st.st_dev, work_st.st_ino) != handle["dir_identity"]
    ):
        raise ContractSafetyError("workspace work identity unsafe")
    path = handle["path"]
    try:
        st = os.lstat(path)
    except OSError:
        raise ContractSafetyError("synthetic store unavailable") from None
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
        or (st.st_dev, st.st_ino) != handle["main_identity"]
        or Path(os.path.realpath(path)) != path
        or not _guard_sidecars_guard(handle, path)
    ):
        raise ContractSafetyError("synthetic store identity or alias unsafe")
    token = handle["token"]
    if type(token) is not object or _STORE_REGISTRY.get(token) is not handle:
        raise ContractSafetyError("store handle not issued by this run")
    if opened.nonce != ws.nonce:
        raise ContractSafetyError("workspace identity mismatch")
    return handle


def open_connection(
    handle: Any, *, timeout: float = BUSY_TIMEOUT_SECONDS
) -> sqlite3.Connection:
    checked = guard_store(handle)
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(float(timeout))
        or timeout <= 0
        or timeout > TIMEOUT_LIMIT
    ):
        raise ContractValidationError("invalid connection timeout")
    uri = checked["path"].as_uri() + "?mode=rw"
    try:
        conn = sqlite3.connect(
            uri, uri=True, isolation_level=None, timeout=float(timeout)
        )
    except sqlite3.Error:
        raise ContractSafetyError("synthetic connection failed") from None
    try:
        conn.execute(
            f"PRAGMA busy_timeout={max(1, int(round(float(timeout) * 1000)))}"
        )
        conn.execute("PRAGMA foreign_keys=ON")
        rows = conn.execute("PRAGMA database_list").fetchall()
        files = [
            row[2]
            for row in rows
            if type(row) is tuple and len(row) == 3 and row[1] == "main"
        ]
        if (
            len(files) != 1
            or type(files[0]) is not str
            or Path(os.path.abspath(files[0])) != checked["path"]
        ):
            raise ContractSafetyError("connection not bound to synthetic store")
        mode = conn.execute("PRAGMA journal_mode").fetchone()
        if type(mode) is not tuple or len(mode) != 1 or str(mode[0]).lower() != "delete":
            raise ContractSafetyError("synthetic store journal mode mismatch")
        _verify_store_meta(conn, checked)
        _CONNECTION_REGISTRY[id(conn)] = (checked["token"], checked["path"], conn)
    except ContractError:
        try:
            conn.close()
        except sqlite3.Error:
            pass
        raise
    except (sqlite3.Error, TypeError, ValueError, OSError):
        try:
            conn.close()
        except sqlite3.Error:
            pass
        raise ContractSafetyError("synthetic connection invalid") from None
    return conn


def guard_connection(handle: Any, conn: Any) -> dict[str, Any]:
    checked = guard_store(handle)
    if not isinstance(conn, sqlite3.Connection):
        raise ContractValidationError("controlled connection required")
    entry = _CONNECTION_REGISTRY.get(id(conn))
    if (
        not isinstance(entry, tuple)
        or len(entry) != 3
        or entry[0] is not checked["token"]
        or entry[1] != checked["path"]
        or entry[2] is not conn
    ):
        raise ContractSafetyError("connection not issued for this store")
    try:
        rows = conn.execute("PRAGMA database_list").fetchall()
        files = [
            row[2]
            for row in rows
            if type(row) is tuple and len(row) == 3 and row[1] == "main"
        ]
        if (
            len(files) != 1
            or type(files[0]) is not str
            or Path(os.path.abspath(files[0])) != checked["path"]
        ):
            raise ContractSafetyError("connection bound store mismatch")
        conn.execute("SELECT 1").fetchone()
        _verify_store_meta(conn, checked)
    except ContractError:
        raise
    except sqlite3.Error:
        raise ContractSafetyError("controlled connection invalid") from None
    return checked


def close_connection(conn: sqlite3.Connection | None) -> None:
    if conn is None:
        return
    _CONNECTION_REGISTRY.pop(id(conn), None)
    try:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass
    try:
        conn.close()
    except sqlite3.Error:
        pass


def cleanup_store(handle: dict[str, Any] | None) -> bool:
    if handle is None:
        return True
    if type(handle) is not dict:
        return False
    token = handle.get("token")
    if any(entry[0] is token for entry in _CONNECTION_REGISTRY.values()):
        return False
    try:
        checked = guard_store(handle)
    except ContractError:
        return False
    path = checked["path"]
    try:
        st = os.lstat(path)
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or (st.st_dev, st.st_ino) != checked["main_identity"]
            or not _guard_sidecars_none(path)
        ):
            return False
        os.unlink(path)
        cd.fsync_dir(path.parent)
    except OSError:
        return False
    _STORE_REGISTRY.pop(token, None)
    return True


def _error_result(exc: _RequestError) -> dict[str, Any]:
    return {
        "ok": False,
        "code": exc.code,
        "http_status": exc.http_status,
        "retryable": exc.retryable,
    }


def _validate_context_shape(context: Any) -> dict[str, Any]:
    if type(context) is not dict or set(context) != CONTEXT_KEYS:
        raise _RequestError("unauthenticated", 401, False)
    owner = context["owner_id"]
    principal = context["principal_id"]
    character = context["character_id"]
    if (
        type(owner) is not str
        or type(principal) is not str
        or type(character) is not str
        or owner not in OWNER_CHARACTERS
        or principal not in OWNER_PRINCIPALS[owner]
    ):
        raise _RequestError("unauthenticated", 401, False)
    if character not in OWNER_CHARACTERS[owner]:
        raise _RequestError("permission_denied", 403, False)
    pv = context["permission_version"]
    if type(pv) is not int or isinstance(pv, bool) or pv < 1 or pv > 1_000_000:
        raise _RequestError("unauthenticated", 401, False)
    active = context["permission_active"]
    if type(active) is not bool:
        raise _RequestError("unauthenticated", 401, False)
    scopes = context["allowed_operation_scopes"]
    if (
        type(scopes) not in (tuple, list)
        or not scopes
        or len(scopes) > len(ALL_SCOPES)
        or not all(type(s) is str and s in ALL_SCOPES for s in scopes)
        or len(set(scopes)) != len(scopes)
    ):
        raise _RequestError("unauthenticated", 401, False)
    return {
        "owner_id": owner,
        "principal_id": principal,
        "character_id": character,
        "permission_version": pv,
        "permission_active": active,
        "allowed_operation_scopes": tuple(scopes),
        "operation_scope": operation_scope_for(character),
    }


def _authorize(context: Any, *, require_scope: bool = True) -> dict[str, Any]:
    auth = _validate_context_shape(context)
    if auth["permission_active"] is not True:
        raise _RequestError("permission_denied", 403, False)
    if require_scope and auth["operation_scope"] not in auth["allowed_operation_scopes"]:
        raise _RequestError("permission_denied", 403, False)
    return auth


def _validate_key(key: Any) -> str:
    if type(key) is not str or not KEY_RE.fullmatch(key):
        raise _RequestError("invalid_request", 400, False)
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _validate_request_id(request_id: Any) -> None:
    if type(request_id) is not str or not REQUEST_ID_RE.fullmatch(request_id):
        raise _RequestError("invalid_request", 400, False)


def _normalize_text(value: Any, *, max_length: int) -> str:
    if (
        type(value) is not str
        or not value
        or len(value) > max_length
        or any(
            ord(ch) < 32
            or ord(ch) == 127
            or 0xD800 <= ord(ch) <= 0xDFFF
            for ch in value
        )
    ):
        raise _RequestError("schema_validation_failed", 400, False)
    try:
        normalized = unicodedata.normalize("NFC", value)
        normalized.encode("utf-8")
    except (UnicodeError, RecursionError, ValueError):
        raise _RequestError("schema_validation_failed", 400, False) from None
    if len(normalized) > max_length:
        raise _RequestError("schema_validation_failed", 400, False)
    return normalized


def _normalize_tags(value: Any) -> list[str]:
    if type(value) is not list or len(value) > 8:
        raise _RequestError("schema_validation_failed", 400, False)
    tags = [_normalize_text(tag, max_length=32) for tag in value]
    return sorted(set(tags))


def _normalize_payload(
    operation: str, payload: Any
) -> tuple[dict[str, Any], bytes, str, str]:
    if type(operation) is not str or operation not in VALID_OPERATIONS:
        raise _RequestError("invalid_request", 400, False)
    if isinstance(payload, (bytes, bytearray)):
        try:
            payload = bytes(payload).decode("utf-8")
        except (UnicodeError, RecursionError, ValueError):
            raise _RequestError("schema_validation_failed", 400, False) from None
    if type(payload) is str:
        try:
            payload = cd.strict_json_loads(payload)
        except (ValueError, TypeError, RecursionError, UnicodeError):
            raise _RequestError("schema_validation_failed", 400, False) from None
    if type(payload) is not dict or not all(type(k) is str for k in payload):
        raise _RequestError("schema_validation_failed", 400, False)
    allowed = CREATE_FIELDS if operation == "create_resource" else UPDATE_FIELDS
    if any(key not in allowed for key in payload):
        raise _RequestError("schema_validation_failed", 400, False)
    if any(value is None for value in payload.values()):
        raise _RequestError("schema_validation_failed", 400, False)
    required = (
        CREATE_FIELDS
        if operation == "create_resource"
        else {"resource_id", "expected_version"}
    )
    if not required.issubset(payload):
        raise _RequestError("schema_validation_failed", 400, False)
    if operation == "update_resource" and not (
        "title" in payload or "tags" in payload
    ):
        raise _RequestError("schema_validation_failed", 400, False)
    resource_id = payload["resource_id"]
    if type(resource_id) is not str or not RESOURCE_ID_RE.fullmatch(resource_id):
        raise _RequestError("schema_validation_failed", 400, False)
    expected_version = payload["expected_version"]
    if type(expected_version) is not int or isinstance(expected_version, bool):
        raise _RequestError("schema_validation_failed", 400, False)
    if operation == "create_resource":
        if expected_version != 0:
            raise _RequestError("schema_validation_failed", 400, False)
        kind = payload["kind"]
        if type(kind) is not str or kind not in ("note", "task"):
            raise _RequestError("schema_validation_failed", 400, False)
        normalized = {
            "resource_id": resource_id,
            "expected_version": 0,
            "kind": kind,
            "title": _normalize_text(payload["title"], max_length=200),
            "tags": _normalize_tags(payload["tags"]),
        }
    else:
        if expected_version < 1 or expected_version > SQLITE_INT_MAX:
            raise _RequestError("schema_validation_failed", 400, False)
        normalized = {
            "resource_id": resource_id,
            "expected_version": expected_version,
        }
        if "title" in payload:
            normalized["title"] = _normalize_text(payload["title"], max_length=200)
        if "tags" in payload:
            normalized["tags"] = _normalize_tags(payload["tags"])
    try:
        canonical_bytes = json.dumps(
            {"operation": operation, "payload": normalized},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        payload_hash = hashlib.sha256(canonical_bytes).hexdigest()
        payload_json = canonical_bytes.decode("utf-8")
    except (UnicodeError, RecursionError, ValueError, TypeError):
        raise _RequestError("schema_validation_failed", 400, False) from None
    return normalized, canonical_bytes, payload_hash, payload_json


def _invoke_hook(fault_hook: Any | None, stage: str) -> None:
    if fault_hook is None:
        return
    try:
        fault_hook(stage)
    except KeyboardInterrupt:
        raise
    except BaseException:
        raise ContractSafetyError("synthetic transaction aborted") from None


def _rollback_quietly(conn: sqlite3.Connection) -> None:
    try:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass


def _begin_immediate_bounded(conn: sqlite3.Connection) -> None:
    if not isinstance(conn, sqlite3.Connection):
        raise ContractSafetyError("controlled connection required")
    if conn.in_transaction:
        # Never rollback a caller-owned transaction.
        raise ContractSafetyError("connection must be idle")
    started = time.monotonic()
    while True:
        try:
            conn.execute("BEGIN IMMEDIATE")
            return
        except sqlite3.Error as exc:
            code = getattr(exc, "sqlite_errorcode", None)
            name = getattr(exc, "sqlite_errorname", None)
            if code == sqlite3.SQLITE_BUSY and name == "SQLITE_BUSY":
                if time.monotonic() - started >= MAX_BUSY_WAIT_SECONDS:
                    raise _RequestError("dependency_unavailable", 503, True) from None
                time.sleep(0.01)
                continue
            raise ContractSafetyError("cannot begin synthetic transaction") from None


def _current_resource(
    conn: sqlite3.Connection, owner: str, character: str, resource_id: str
) -> tuple[int, str, str]:
    row = conn.execute(
        "SELECT version,state,updated_at FROM synthetic_resources "
        "WHERE owner_id=? AND character_id=? AND resource_id=?",
        (owner, character, resource_id),
    ).fetchone()
    if row is None or type(row) is not tuple or len(row) != 3:
        raise ContractSafetyError("resource state missing")
    version, state, _updated = row
    if type(version) is not int or version < 1 or state != "active":
        raise ContractSafetyError("resource state invalid")
    return version, state, ""


def _operation_response(
    conn: sqlite3.Connection,
    *,
    owner: str,
    principal: str,
    character: str,
    scope: str,
    operation_id: str,
    payload_hash: str,
    resource_id: str,
    operation: str,
    replayed: bool,
    created: bool,
) -> dict[str, Any]:
    op_row = conn.execute(
        "SELECT owner_id,principal_id,character_id,operation_scope,operation_type,"
        "payload_hash,resource_id,status FROM operations WHERE operation_id=?",
        (operation_id,),
    ).fetchone()
    if (
        op_row is None
        or type(op_row) is not tuple
        or len(op_row) != 8
        or op_row[0] != owner
        or op_row[1] != principal
        or op_row[2] != character
        or op_row[3] != scope
        or op_row[4] != operation
        or op_row[5] != payload_hash
        or op_row[6] != resource_id
        or type(op_row[7]) is not str
        or op_row[7] not in ("accepted", "completed", "unknown")
    ):
        raise ContractSafetyError("operation record invalid")
    version, state, _ = _current_resource(conn, owner, character, resource_id)
    return {
        "ok": True,
        "code": "ok",
        "http_status": 201 if created and not replayed else 200,
        "retryable": False,
        "created": created,
        "replayed": replayed,
        "operation_id": operation_id,
        "operation_status": op_row[7],
        "resource_id": resource_id,
        "resource_version": version,
        "resource_state": state,
    }


def accept_write(
    handle: Any,
    conn: Any,
    context: Any,
    *,
    idempotency_key: Any,
    request_id: Any,
    operation: Any,
    payload: Any,
    fault_hook: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    checked = guard_connection(handle, conn)
    if checked["role"] != "sender":
        raise ContractValidationError("sender store required")
    if conn.in_transaction:
        raise ContractSafetyError("connection must be idle")
    try:
        auth = _authorize(context, require_scope=True)
        key_digest = _validate_key(idempotency_key)
        _validate_request_id(request_id)
        normalized, canonical_bytes, payload_hash, payload_json = _normalize_payload(
            operation, payload
        )
        if type(operation) is not str or operation not in VALID_OPERATIONS:
            raise _RequestError("invalid_request", 400, False)
        scope = auth["operation_scope"]
        owner = auth["owner_id"]
        principal = auth["principal_id"]
        character = auth["character_id"]
    except _RequestError as exc:
        return _error_result(exc)
    except (UnicodeError, RecursionError, ValueError, TypeError):
        return _error_result(_RequestError("schema_validation_failed", 400, False))
    try:
        _begin_immediate_bounded(conn)
    except _RequestError as exc:
        return _error_result(exc)
    try:
        _invoke_hook(fault_hook, "after_begin")
        ledger = conn.execute(
            "SELECT owner_id,principal_id,operation_scope,key_digest,payload_hash,"
            "operation_id,resource_id FROM idempotency_ledger "
            "WHERE owner_id=? AND principal_id=? AND operation_scope=? AND key_digest=?",
            (owner, principal, scope, key_digest),
        ).fetchone()
        if ledger is not None:
            if (
                type(ledger) is not tuple
                or len(ledger) != 7
                or ledger[0] != owner
                or ledger[1] != principal
                or ledger[2] != scope
                or not _is_hex64(ledger[3])
                or ledger[3] != key_digest
                or not _is_hex64(ledger[4])
                or type(ledger[5]) is not str
                or type(ledger[6]) is not str
            ):
                raise ContractSafetyError("idempotency ledger invalid")
            if ledger[4] != payload_hash:
                _rollback_quietly(conn)
                return _error_result(_RequestError("idempotency_conflict", 409, False))
            op_id = ledger[5]
            if (
                type(operation) is not str
                or operation not in VALID_OPERATIONS
                or ledger[6] != normalized["resource_id"]
                or op_id
                != "op-"
                + hashlib.sha256(
                    f"{owner}|{principal}|{scope}|{key_digest}".encode("utf-8")
                ).hexdigest()[:32]
            ):
                raise ContractSafetyError("ledger resource mismatch")
            result = _operation_response(
                conn,
                owner=owner,
                principal=principal,
                character=character,
                scope=scope,
                operation_id=op_id,
                payload_hash=payload_hash,
                resource_id=normalized["resource_id"],
                operation=operation,
                replayed=True,
                created=False,
            )
            _rollback_quietly(conn)
            return result
        unknown = conn.execute(
            "SELECT 1 FROM outbox_events WHERE owner_id=? AND character_id=? "
            "AND resource_id=? AND status='unknown' LIMIT 1",
            (owner, character, normalized["resource_id"]),
        ).fetchone()
        if unknown is not None:
            _rollback_quietly(conn)
            return _error_result(_RequestError("state_conflict", 409, False))
        now = cd.utc_now()
        resource_id = normalized["resource_id"]
        if operation == "create_resource":
            existing = conn.execute(
                "SELECT 1 FROM synthetic_resources WHERE owner_id=? AND "
                "character_id=? AND resource_id=?",
                (owner, character, resource_id),
            ).fetchone()
            if existing is not None:
                _rollback_quietly(conn)
                return _error_result(_RequestError("version_conflict", 409, False))
            new_version = 1
            kind = normalized["kind"]
            title = normalized["title"]
            tags = normalized["tags"]
            conn.execute(
                "INSERT INTO synthetic_resources(owner_id,character_id,resource_id,"
                "kind,title,tags_json,version,state,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    owner,
                    character,
                    resource_id,
                    kind,
                    title,
                    json.dumps(tags, ensure_ascii=False, separators=(",", ":")),
                    new_version,
                    "active",
                    now,
                ),
            )
            event_type = "resource.created"
        else:
            current = conn.execute(
                "SELECT kind,title,tags_json,version,state FROM synthetic_resources "
                "WHERE owner_id=? AND character_id=? AND resource_id=?",
                (owner, character, resource_id),
            ).fetchone()
            if (
                current is None
                or type(current) is not tuple
                or len(current) != 5
                or type(current[1]) is not str
                or type(current[2]) is not str
                or type(current[3]) is not int
                or current[3] < 1
                or current[4] != "active"
                or current[3] != normalized["expected_version"]
            ):
                _rollback_quietly(conn)
                return _error_result(_RequestError("version_conflict", 409, False))
            kind, current_title, current_tags_json, current_version, _state = current
            try:
                current_tags = cd.strict_json_loads(current_tags_json)
            except (ValueError, TypeError):
                raise ContractSafetyError("resource tags invalid") from None
            if type(current_tags) is not list or not all(type(t) is str for t in current_tags):
                raise ContractSafetyError("resource tags invalid")
            title = normalized.get("title", current_title)
            tags = normalized.get("tags", current_tags)
            new_version = current_version + 1
            cursor = conn.execute(
                "UPDATE synthetic_resources SET title=?,tags_json=?,version=?,updated_at=? "
                "WHERE owner_id=? AND character_id=? AND resource_id=? AND version=? AND state='active'",
                (
                    title,
                    json.dumps(tags, ensure_ascii=False, separators=(",", ":")),
                    new_version,
                    now,
                    owner,
                    character,
                    resource_id,
                    current_version,
                ),
            )
            if cursor.rowcount != 1:
                _rollback_quietly(conn)
                return _error_result(_RequestError("version_conflict", 409, False))
            event_type = "resource.updated"
        _invoke_hook(fault_hook, "after_resource_write")
        op_id = "op-" + hashlib.sha256(
            f"{owner}|{principal}|{scope}|{key_digest}".encode("utf-8")
        ).hexdigest()[:32]
        event_id = "evt-" + hashlib.sha256(
            f"event|{op_id}|{payload_hash}".encode("utf-8")
        ).hexdigest()[:32]
        conn.execute(
            "INSERT INTO operations(operation_id,owner_id,principal_id,character_id,"
            "operation_scope,operation_type,payload_hash,resource_id,status,"
            "permission_version,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                op_id,
                owner,
                principal,
                character,
                scope,
                operation,
                payload_hash,
                resource_id,
                "accepted",
                auth["permission_version"],
                now,
                now,
            ),
        )
        _invoke_hook(fault_hook, "after_operation_write")
        conn.execute(
            "INSERT INTO idempotency_ledger(owner_id,principal_id,operation_scope,"
            "key_digest,payload_hash,operation_id,resource_id,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (
                owner,
                principal,
                scope,
                key_digest,
                payload_hash,
                op_id,
                resource_id,
                now,
            ),
        )
        _invoke_hook(fault_hook, "after_ledger_write")
        conn.execute(
            "INSERT INTO outbox_events(event_id,operation_id,owner_id,principal_id,"
            "character_id,operation_scope,resource_id,event_type,payload_hash,"
            "payload_json,status,receipt_json,receipt_digest,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                event_id,
                op_id,
                owner,
                principal,
                character,
                scope,
                resource_id,
                event_type,
                payload_hash,
                payload_json,
                "pending",
                None,
                None,
                now,
                now,
            ),
        )
        _invoke_hook(fault_hook, "after_outbox_write")
        _invoke_hook(fault_hook, "before_commit")
        try:
            conn.execute("COMMIT")
        except sqlite3.Error:
            _rollback_quietly(conn)
            raise ContractSafetyError("synthetic commit failed") from None
    except KeyboardInterrupt:
        _rollback_quietly(conn)
        raise
    except ContractError:
        _rollback_quietly(conn)
        raise
    except sqlite3.Error:
        _rollback_quietly(conn)
        raise ContractSafetyError("synthetic transaction failed") from None
    except BaseException:
        _rollback_quietly(conn)
        raise ContractSafetyError("synthetic transaction aborted") from None
    _invoke_hook(fault_hook, "after_commit")
    return {
        "ok": True,
        "code": "ok",
        "http_status": 201,
        "retryable": False,
        "created": True,
        "replayed": False,
        "operation_id": op_id,
        "operation_status": "accepted",
        "resource_id": resource_id,
        "resource_version": new_version,
        "resource_state": "active",
    }


def get_operation(
    handle: Any,
    conn: Any,
    context: Any,
    operation_id: Any,
) -> dict[str, Any]:
    checked = guard_connection(handle, conn)
    if checked["role"] != "sender":
        raise ContractValidationError("sender store required")
    if conn.in_transaction:
        raise ContractSafetyError("connection must be idle")
    try:
        auth = _authorize(context, require_scope=True)
        if type(operation_id) is not str or not OPERATION_ID_RE.fullmatch(operation_id):
            raise _RequestError("invalid_request", 400, False)
    except _RequestError as exc:
        return _error_result(exc)
    try:
        row = conn.execute(
            "SELECT owner_id,principal_id,character_id,operation_scope,"
            "operation_type,payload_hash,resource_id,status "
            "FROM operations WHERE operation_id=?",
            (operation_id,),
        ).fetchone()
    except sqlite3.Error:
        raise ContractSafetyError("operation query failed") from None
    if row is None:
        return _error_result(_RequestError("not_found", 404, False))
    if (
        type(row) is not tuple
        or len(row) != 8
        or row[0] != auth["owner_id"]
        or row[1] != auth["principal_id"]
        or row[2] != auth["character_id"]
        or row[3] != auth["operation_scope"]
    ):
        return _error_result(_RequestError("not_found", 404, False))
    try:
        ledger_rows = conn.execute(
            "SELECT owner_id,principal_id,operation_scope,key_digest,payload_hash,"
            "resource_id FROM idempotency_ledger WHERE operation_id=?",
            (operation_id,),
        ).fetchall()
    except sqlite3.Error:
        raise ContractSafetyError("operation ledger query failed") from None
    if (
        type(ledger_rows) is not list
        or len(ledger_rows) != 1
        or type(ledger_rows[0]) is not tuple
        or len(ledger_rows[0]) != 6
    ):
        raise ContractSafetyError("operation ledger mismatch")
    ledger = ledger_rows[0]
    if (
        ledger[0] != row[0]
        or ledger[1] != row[1]
        or ledger[2] != row[3]
        or not _is_hex64(ledger[3])
        or ledger[4] != row[5]
        or ledger[5] != row[6]
        or "op-" + hashlib.sha256(
            f"{ledger[0]}|{ledger[1]}|{ledger[2]}|{ledger[3]}".encode("utf-8")
        ).hexdigest()[:32]
        != operation_id
    ):
        raise ContractSafetyError("operation ledger mismatch")
    return _operation_response(
        conn,
        owner=auth["owner_id"],
        principal=auth["principal_id"],
        character=auth["character_id"],
        scope=auth["operation_scope"],
        operation_id=operation_id,
        payload_hash=row[5],
        resource_id=row[6],
        operation=row[4],
        replayed=False,
        created=False,
    )


def _text_table_names(conn: sqlite3.Connection, role: str) -> list[str]:
    if role == "sender":
        return [
            "synthetic_resources",
            "operations",
            "idempotency_ledger",
            "outbox_events",
        ]
    return ["inbox_events", "receiver_effects"]


def table_counts(
    handle: dict[str, Any], conn: sqlite3.Connection
) -> dict[str, int]:
    checked = guard_connection(handle, conn)
    counts: dict[str, int] = {}
    try:
        for table in _text_table_names(conn, checked["role"]):
            row = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
            counts[table] = int(row[0])
    except (sqlite3.Error, TypeError, ValueError):
        raise ContractSafetyError("synthetic table count failed") from None
    return counts


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    }


def _scenario_replay_version_scope(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    ws = create_contract_workspace(owned_workspaces)
    handle = None
    conn = None
    try:
        anchors = create_workspace_anchors(ws)
        checks = {key: False for key in SCENARIO_CHECKS["idempotency_replay_version_and_scope"]}
        handle = create_store(ws, "replay", role="sender")
        conn = open_connection(handle)
        context = make_context("owner-alpha", "principal-alpha", "character-alpha")
        payload_create = {
            "resource_id": "note-1",
            "expected_version": 0,
            "kind": "note",
            "title": "Synthetic Note",
            "tags": ["b", "a"],
        }
        r1 = accept_write(
            handle, conn, context,
            idempotency_key="key-replay-0001",
            request_id="req-0001",
            operation="create_resource",
            payload=payload_create,
        )
        create_ops = 1 if r1.get("ok") and r1.get("created") else 0
        if not r1.get("ok"):
            raise ContractSafetyError("scenario create failed")
        # Same key + canonical equivalent payload (key order/tags order) replays.
        canonical_equiv = json.dumps(
            {
                "tags": ["a", "b"],
                "title": "Synthetic Note",
                "kind": "note",
                "expected_version": 0,
                "resource_id": "note-1",
            }
        )
        r2 = accept_write(
            handle, conn, context,
            idempotency_key="key-replay-0001",
            request_id="req-0002",
            operation="create_resource",
            payload=canonical_equiv,
        )
        replayed = 1 if r2.get("ok") and r2.get("replayed") and r2.get("operation_id") == r1.get("operation_id") else 0
        # Update with another key advances resource version.
        r3 = accept_write(
            handle, conn, context,
            idempotency_key="key-update-0001",
            request_id="req-0003",
            operation="update_resource",
            payload={
                "resource_id": "note-1",
                "expected_version": 1,
                "title": "Synthetic Note v2",
            },
        )
        if not (r3.get("ok") and r3.get("resource_version") == 2):
            raise ContractSafetyError("scenario update failed")
        # Replay original create key after version advanced returns original op/current state.
        r4 = accept_write(
            handle, conn, context,
            idempotency_key="key-replay-0001",
            request_id="req-0004",
            operation="create_resource",
            payload=payload_create,
        )
        replay_after_advance = bool(
            r4.get("ok")
            and r4.get("replayed")
            and r4.get("operation_id") == r1.get("operation_id")
            and r4.get("resource_version") == 2
            and r4.get("resource_state") == "active"
        )
        # Same key different canonical payload -> idempotency_conflict.
        r5 = accept_write(
            handle, conn, context,
            idempotency_key="key-replay-0001",
            request_id="req-0005",
            operation="create_resource",
            payload={**payload_create, "title": "Different Title"},
        )
        idem_conflict = 1 if r5.get("code") == "idempotency_conflict" and r5.get("http_status") == 409 else 0
        # New key with stale expected_version -> version_conflict, no ledger/op/outbox.
        r6 = accept_write(
            handle, conn, context,
            idempotency_key="key-stale-00001",
            request_id="req-0006",
            operation="update_resource",
            payload={
                "resource_id": "note-1",
                "expected_version": 1,
                "title": "Stale Overwrite",
            },
        )
        version_conflict = 1 if r6.get("code") == "version_conflict" and r6.get("http_status") == 409 else 0
        counts_after_conflicts = table_counts(handle, conn)
        conflict_no_side_effect = bool(
            counts_after_conflicts["synthetic_resources"] == 1
            and counts_after_conflicts["operations"] == 2
            and counts_after_conflicts["idempotency_ledger"] == 2
            and counts_after_conflicts["outbox_events"] == 2
        )
        # Permission is rechecked on replay; revoked context must not replay or reveal.
        revoked = dict(context)
        revoked["permission_active"] = False
        r7 = accept_write(
            handle, conn, revoked,
            idempotency_key="key-replay-0001",
            request_id="req-0007",
            operation="create_resource",
            payload=payload_create,
        )
        permission_denied = 1 if r7.get("code") == "permission_denied" and not r7.get("ok") else 0
        # Cross-scope same key literal is isolated per owner/principal/character scope.
        other_specs = [
            make_context("owner-alpha", "principal-alpha-2", "character-alpha"),
            make_context("owner-alpha", "principal-alpha", "character-alpha-2"),
            make_context("owner-beta", "principal-beta", "character-beta"),
        ]
        cross_ops = 0
        for idx, ctx in enumerate(other_specs):
            res = accept_write(
                handle, conn, ctx,
                idempotency_key="key-replay-0001",
                request_id=f"req-x{idx}",
                operation="create_resource",
                payload={**payload_create, "resource_id": f"scope-{idx}"},
            )
            if res.get("ok") and res.get("created"):
                cross_ops += 1
        counts_cross = table_counts(handle, conn)
        # Raw key must never be stored; ledger only stores key_digest.
        raw_db = handle["path"].read_bytes()
        raw_key_absent = b"key-replay-0001" not in raw_db
        ledger_cols = [
            row[1] for row in conn.execute("PRAGMA table_info(idempotency_ledger)").fetchall()
        ]
        key_digest_only = bool(
            "key_digest" in ledger_cols
            and "idempotency_key" not in ledger_cols
            and "key" not in ledger_cols
            and raw_key_absent
        )
        # request_id is not the idempotency key: same request_id diff key new op;
        # same key diff request_id replays original.
        r8 = accept_write(
            handle, conn, context,
            idempotency_key="key-requestid-1",
            request_id="req-0001",
            operation="create_resource",
            payload={**payload_create, "resource_id": "note-2"},
        )
        counts = table_counts(handle, conn)
        request_not_key = bool(
            r8.get("ok")
            and r8.get("created")
            and r8.get("operation_id") != r1.get("operation_id")
            and counts["operations"] == 6
            and counts["synthetic_resources"] == 5
            and counts["outbox_events"] == 6
        )
        checks["replay_same_key_and_canonical_payload"] = bool(replayed == 1)
        checks["replay_after_version_advanced_returns_current_state"] = replay_after_advance
        checks["idempotency_conflict_distinct_from_version_conflict"] = bool(
            idem_conflict == 1 and version_conflict == 1 and conflict_no_side_effect
        )
        checks["permission_rechecked_on_replay"] = bool(permission_denied == 1)
        checks["cross_scope_same_key_isolated"] = bool(
            cross_ops == 3
            and counts_cross["operations"] == 5
            and counts_cross["outbox_events"] == 5
            and counts_cross["synthetic_resources"] == 4
        )
        checks["key_digest_only_and_request_id_not_key"] = bool(
            key_digest_only and request_not_key
        )
        checks["source_anchors_and_existing_result_protected"] = verify_workspace_anchors(anchors)
        close_connection(conn)
        conn = None
        cleanup_ok = cleanup_store(handle)
        if cleanup_ok:
            handle = None
        checks["cleanup_ok"] = bool(cleanup_ok)
        summary = {
            "create_operations": int(create_ops),
            "replayed_operations": int(replayed + (1 if replay_after_advance else 0)),
            "idempotency_conflicts": int(idem_conflict),
            "version_conflicts": int(version_conflict),
            "permission_denied": int(permission_denied),
            "cross_scope_operations": int(cross_ops),
            "outbox_events": int(counts["outbox_events"]),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        close_connection(conn)
        if handle is not None:
            cleanup_store(handle)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_concurrent(owned_workspaces: list[Path] | None = None) -> dict[str, Any]:
    import threading

    ws = create_contract_workspace(owned_workspaces)
    handle = None
    try:
        anchors = create_workspace_anchors(ws)
        checks = {key: False for key in SCENARIO_CHECKS["concurrent_same_key_single_effect"]}
        handle = create_store(ws, "concurrent", role="sender")
        context = make_context("owner-alpha", "principal-alpha", "character-alpha")
        base_payload = {
            "resource_id": "note-c1",
            "expected_version": 0,
            "kind": "note",
            "title": "Concurrent Note",
            "tags": ["a"],
        }

        def run_pair(operation: str, key: str, p1: Any, p2: Any):
            barrier = threading.Barrier(2)
            results: list[dict[str, Any] | None] = [None, None]
            errors: list[BaseException | None] = [None, None]

            def worker(idx: int, payload: Any) -> None:
                conn = None
                try:
                    conn = open_connection(handle)
                    barrier.wait(timeout=5.0)
                    results[idx] = accept_write(
                        handle,
                        conn,
                        context,
                        idempotency_key=key,
                        request_id=f"req-thread-{idx}",
                        operation=operation,
                        payload=payload,
                    )
                except BaseException as exc:  # noqa: BLE001
                    errors[idx] = exc
                finally:
                    close_connection(conn)

            threads = [
                threading.Thread(target=worker, args=(0, p1)),
                threading.Thread(target=worker, args=(1, p2)),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=8.0)
            if any(thread.is_alive() for thread in threads):
                raise ContractSafetyError("concurrent worker timeout")
            if any(err is not None for err in errors):
                raise ContractSafetyError("concurrent worker failed")
            return results[0], results[1]

        same_a, same_b = run_pair(
            "create_resource", "key-conc-same-1", base_payload, base_payload
        )
        if same_a is None or same_b is None or not same_a.get("ok") or not same_b.get("ok"):
            raise ContractSafetyError("same payload concurrent failure")
        same_success = 2
        same_created = int(same_a.get("created") is True) + int(same_b.get("created") is True)
        same_replayed = int(same_a.get("replayed") is True) + int(same_b.get("replayed") is True)
        same_ops_match = same_a["operation_id"] == same_b["operation_id"]
        diff_p1 = {**base_payload, "resource_id": "note-c2", "title": "Race A"}
        diff_p2 = {**base_payload, "resource_id": "note-c2", "title": "Race B"}
        diff_a, diff_b = run_pair("create_resource", "key-conc-diff-1", diff_p1, diff_p2)
        if diff_a is None or diff_b is None:
            raise ContractSafetyError("diff payload concurrent failure")
        diff_ok = int(diff_a.get("ok") is True) + int(diff_b.get("ok") is True)
        diff_conflict = int(diff_a.get("code") == "idempotency_conflict") + int(
            diff_b.get("code") == "idempotency_conflict"
        )
        conn = open_connection(handle)
        try:
            counts = table_counts(handle, conn)
            # No residual write lock: bounded immediate begin/rollback succeeds.
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("ROLLBACK")
        finally:
            close_connection(conn)
        checks["concurrent_same_payload_one_create_same_operation"] = bool(
            same_success == 2
            and same_created == 1
            and same_replayed == 1
            and same_ops_match
        )
        checks["concurrent_different_payload_one_conflict_single_effect"] = bool(
            diff_ok == 1 and diff_conflict == 1
        )
        checks["counts_single_resource_operation_ledger_outbox"] = bool(
            counts["synthetic_resources"] == 2
            and counts["operations"] == 2
            and counts["idempotency_ledger"] == 2
            and counts["outbox_events"] == 2
        )
        checks["no_infinite_wait_or_residual_lock"] = True
        checks["source_anchors_protected"] = verify_workspace_anchors(anchors)
        cleanup_ok = cleanup_store(handle)
        if cleanup_ok:
            handle = None
        checks["cleanup_ok"] = bool(cleanup_ok)
        summary = {
            "same_payload_successes": int(same_success),
            "same_payload_created": int(same_created),
            "same_payload_replayed": int(same_replayed),
            "diff_payload_successes": int(diff_ok),
            "diff_payload_conflicts": int(diff_conflict),
            "resources": int(counts["synthetic_resources"]),
            "operations": int(counts["operations"]),
            "ledger_rows": int(counts["idempotency_ledger"]),
            "outbox_events": int(counts["outbox_events"]),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        if handle is not None:
            cleanup_store(handle)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_fault_reopen(owned_workspaces: list[Path] | None = None) -> dict[str, Any]:
    ws = create_contract_workspace(owned_workspaces)
    handle = None
    conn = None
    try:
        anchors = create_workspace_anchors(ws)
        checks = {key: False for key in SCENARIO_CHECKS["fault_rollback_response_loss_and_reopen"]}
        handle = create_store(ws, "fault", role="sender")
        conn = open_connection(handle)
        context = make_context("owner-alpha", "principal-alpha", "character-alpha")
        payload = {
            "resource_id": "note-f1",
            "expected_version": 0,
            "kind": "note",
            "title": "Fault Note",
            "tags": ["a"],
        }

        def inject(stage: str) -> None:
            if stage == "after_outbox_write":
                raise RuntimeError("secret /private/path 123456789")

        failed = False
        try:
            accept_write(
                handle, conn, context,
                idempotency_key="key-fault-0001",
                request_id="req-f1",
                operation="create_resource",
                payload=payload,
                fault_hook=inject,
            )
        except ContractSafetyError as exc:
            failed = True
            self_text = str(exc)
            sanitized = not any(token in self_text for token in ("secret", "/", "123456789"))
        counts_rollback = table_counts(handle, conn)
        no_tx = not conn.in_transaction
        clean = bool(
            failed
            and sanitized
            and no_tx
            and counts_rollback["synthetic_resources"] == 0
            and counts_rollback["operations"] == 0
            and counts_rollback["idempotency_ledger"] == 0
            and counts_rollback["outbox_events"] == 0
        )
        retry = accept_write(
            handle, conn, context,
            idempotency_key="key-fault-0001",
            request_id="req-f2",
            operation="create_resource",
            payload=payload,
        )
        retry_once = bool(
            retry.get("ok")
            and retry.get("created")
            and table_counts(handle, conn)
            == {
                "synthetic_resources": 1,
                "operations": 1,
                "idempotency_ledger": 1,
                "outbox_events": 1,
            }
        )
        # Response lost after commit (injected after_commit failure): committed data
        # stays, then close/reopen and retry same key replays without duplication.
        payload_lost = {**payload, "resource_id": "note-f2", "title": "Lost Response"}
        lost_raised = False
        try:
            accept_write(
                handle, conn, context,
                idempotency_key="key-lost-00001",
                request_id="req-lost-1",
                operation="create_resource",
                payload=payload_lost,
                fault_hook=lambda stage: (_ for _ in ()).throw(RuntimeError("lost"))
                if stage == "after_commit"
                else None,
            )
        except ContractSafetyError:
            lost_raised = True
        close_connection(conn)
        conn = open_connection(handle)
        replay = accept_write(
            handle, conn, context,
            idempotency_key="key-lost-00001",
            request_id="req-lost-2",
            operation="create_resource",
            payload=payload_lost,
        )
        counts_reopen = table_counts(handle, conn)
        checks["mid_transaction_failure_rolls_back_all_tables"] = bool(
            counts_rollback
            == {
                "synthetic_resources": 0,
                "operations": 0,
                "idempotency_ledger": 0,
                "outbox_events": 0,
            }
        )
        checks["failure_sanitized_and_retry_succeeds_once"] = bool(clean and retry_once)
        checks["response_lost_after_commit_reopen_retry_replays"] = bool(
            lost_raised
            and replay.get("ok")
            and replay.get("replayed")
            and replay.get("created") is False
        )
        checks["no_duplicate_effect_after_reopen"] = bool(
            counts_reopen
            == {
                "synthetic_resources": 2,
                "operations": 2,
                "idempotency_ledger": 2,
                "outbox_events": 2,
            }
            and replay.get("resource_id") == "note-f2"
        )
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("ROLLBACK")
            lock_ok = True
        except sqlite3.Error:
            lock_ok = False
        checks["no_residual_lock"] = lock_ok
        checks["source_anchors_and_existing_result_protected"] = verify_workspace_anchors(anchors)
        close_connection(conn)
        conn = None
        cleanup_ok = cleanup_store(handle)
        if cleanup_ok:
            handle = None
        checks["cleanup_ok"] = bool(cleanup_ok)
        summary = {
            "rollback_resources_after_failure": int(counts_rollback["synthetic_resources"]),
            "rollback_operations_after_failure": int(counts_rollback["operations"]),
            "rollback_ledger_after_failure": int(counts_rollback["idempotency_ledger"]),
            "rollback_outbox_after_failure": int(counts_rollback["outbox_events"]),
            "reopen_resources": int(counts_reopen["synthetic_resources"]),
            "reopen_operations": int(counts_reopen["operations"]),
            "reopen_outbox_events": int(counts_reopen["outbox_events"]),
            "reopen_replayed": 1 if replay.get("replayed") else 0,
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        close_connection(conn)
        if handle is not None:
            cleanup_store(handle)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "idempotency_replay_version_and_scope":
        return bool(
            summary["create_operations"] == 1
            and summary["replayed_operations"] == 2
            and summary["idempotency_conflicts"] == 1
            and summary["version_conflicts"] == 1
            and summary["permission_denied"] == 1
            and summary["cross_scope_operations"] == 3
            and summary["outbox_events"] == 6
        )
    if name == "concurrent_same_key_single_effect":
        return bool(
            summary["same_payload_successes"] == 2
            and summary["same_payload_created"] == 1
            and summary["same_payload_replayed"] == 1
            and summary["diff_payload_successes"] == 1
            and summary["diff_payload_conflicts"] == 1
            and summary["resources"] == 2
            and summary["operations"] == 2
            and summary["ledger_rows"] == 2
            and summary["outbox_events"] == 2
        )
    if name == "fault_rollback_response_loss_and_reopen":
        return bool(
            summary["rollback_resources_after_failure"] == 0
            and summary["rollback_operations_after_failure"] == 0
            and summary["rollback_ledger_after_failure"] == 0
            and summary["rollback_outbox_after_failure"] == 0
            and summary["reopen_resources"] == 2
            and summary["reopen_operations"] == 2
            and summary["reopen_outbox_events"] == 2
            and summary["reopen_replayed"] == 1
        )
    return False


def validate_idempotent_write_report(report: Any) -> None:
    keys = {
        "format",
        "format_version",
        "synthetic_only",
        "test_only",
        "status",
        "scenarios",
        "redaction_policy",
        "cleanup",
        "duration_ms",
        "limits",
    }
    if type(report) is not dict or set(report) != keys:
        raise ContractValidationError("report fields invalid")
    if (
        type(report["format"]) is not str
        or report["format"] != REPORT_FORMAT
        or type(report["format_version"]) is not int
        or report["format_version"] != REPORT_VERSION
        or report["synthetic_only"] is not True
        or report["test_only"] is not True
        or type(report["status"]) is not str
        or report["status"] not in ("ok", "failed")
        or type(report["redaction_policy"]) is not str
        or report["redaction_policy"] != REDACTION_POLICY
        or not isinstance(report["duration_ms"], (int, float))
        or isinstance(report["duration_ms"], bool)
        or not math.isfinite(float(report["duration_ms"]))
        or report["duration_ms"] < 0
        or type(report["limits"]) is not list
        or report["limits"] != list(FIXED_LIMITS)
    ):
        raise ContractValidationError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise ContractValidationError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise ContractValidationError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise ContractValidationError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise ContractValidationError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise ContractValidationError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if not _is_nonneg_int(summary[key]):
                raise ContractValidationError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise ContractValidationError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise ContractValidationError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise ContractValidationError("report cleanup invalid")
    if report["status"] != ("ok" if all_passed and cleanup["workspace_removed"] else "failed"):
        raise ContractValidationError("report status mismatch")
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    if (
        "/" in serialized
        or "\\" in serialized
        or "\x00" in serialized
        or any(ord(ch) < 32 for ch in serialized)
        or any(
            token in serialized
            for token in (
                "owner-alpha",
                "principal-alpha",
                "character-alpha",
                "note-1",
                "key-replay",
                "Synthetic Note",
                "SELECT ",
                "sqlite",
            )
        )
    ):
        raise ContractValidationError("report contains raw content or path")


def _failure_report(exc: BaseException) -> dict[str, Any]:
    return {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "status": "failed",
        "scenarios": {name: _scenario_failure(name) for name in SCENARIO_NAMES},
        "redaction_policy": REDACTION_POLICY,
        "cleanup": {
            "workspace_removed": False,
            "cleanup_scope": "current_drill_workspaces_only",
        },
        "duration_ms": 0.0,
        "limits": list(FIXED_LIMITS),
    }


def run_idempotent_write_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        ("idempotency_replay_version_and_scope", _scenario_replay_version_scope),
        ("concurrent_same_key_single_effect", _scenario_concurrent),
        ("fault_rollback_response_loss_and_reopen", _scenario_fault_reopen),
    ):
        try:
            scenarios[name] = func(owned_workspaces=owned_workspaces)
        except Exception:
            scenarios[name] = _scenario_failure(name)
    workspace_removed = bool(owned_workspaces) and all(
        not os.path.lexists(path) for path in owned_workspaces
    )
    cleanup = {
        "workspace_removed": workspace_removed,
        "cleanup_scope": "current_drill_workspaces_only",
    }
    status = (
        "ok"
        if all(scenarios[name]["passed"] is True for name in SCENARIO_NAMES)
        and workspace_removed
        else "failed"
    )
    report = {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "status": status,
        "scenarios": scenarios,
        "redaction_policy": REDACTION_POLICY,
        "cleanup": cleanup,
        "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "limits": list(FIXED_LIMITS),
    }
    validate_idempotent_write_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_idempotent_write_drill.py",
        prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
    )


class CliUsageError(Exception):
    """CLI 参数错误（不回显原始参数）。"""


class _SanitizedArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliUsageError("invalid arguments")


def build_parser() -> argparse.ArgumentParser:
    parser = _SanitizedArgumentParser(
        allow_abbrev=False,
        description=(
            "D22 SQLite 幂等写入受理合成契约演练；仅自建工作区/受控连接，"
            "无外部路径/命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D22 幂等写入 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D22 专项单元测试"
    )
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except CliUsageError:
        report = _failure_report(CliUsageError("invalid arguments"))
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 2
    if args.command == "test":
        if getattr(args, "json", False):
            return cd.run_unittest_cli(
                HERE,
                "test_idempotent_write_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_idempotent_write_drill()
    except Exception:
        report = _failure_report(RuntimeError("drill"))
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
