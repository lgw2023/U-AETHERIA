#!/usr/bin/env python3
"""D21 WAL 多写者冲突与安全重试演练。

仅在工具自建牺牲 WAL 副本上使用真实独立 SQLite 写连接：确定性复现
BEGIN IMMEDIATE 的 SQLITE_BUSY 有界等待与旧读视图升级的 SQLITE_BUSY_SNAPSHOT
扩展码；仅在释放锁、回滚旧事务并重新读取且期望版本/状态匹配时做有限重试；
拒绝陈旧覆盖、重复写与删除复活，覆盖成功/冲突/预算耗尽/取消与中途失败无半写，
最终独立核验版本、跨作用域同 ID、墓碑与 FTS5 真实检索。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import maintenance_drill as mt  # noqa: E402
import wal_crash_drill as d19  # noqa: E402

REPORT_FORMAT = "u-aetheria.wal-conflict-retry-report-v1"
REPORT_VERSION = 1
SCENARIO_NAMES = (
    "busy_writer_and_snapshot_upgrade_codes",
    "guarded_retry_success_stale_duplicate_and_resurrection",
    "retry_budget_cancel_midfailure_and_final_integrity",
    "post_busy_competitor_conflict_reread",
)
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
WRITER_BUSY_TIMEOUT_SECONDS = 0.25
BUSY_WAIT_ACCEPTANCE_MAX_SECONDS = 2.0
MAX_RETRY_BUDGET = 5
PLAN_UPDATES = ((0, 1, 2), (1, 2, 2))
DELETED_ITEM_ID = d19.DELETED_ITEM_ID
SQLITE_BUSY_SNAPSHOT_CODE = getattr(sqlite3, "SQLITE_BUSY_SNAPSHOT", 517)
SCENARIO_CHECKS = {
    "busy_writer_and_snapshot_upgrade_codes": (
        "busy_extended_code_and_bounded_wait",
        "busy_writer_no_transaction_or_write",
        "lock_release_allows_retry_and_no_residual_lock",
        "old_view_reads_a_after_b_commit",
        "snapshot_upgrade_extended_code_517",
        "snapshot_failed_write_rolls_back_and_rereads_b",
        "snapshot_upgrade_no_half_write",
        "final_b_verified_versions_scopes_tombstones_fts",
        "source_baselines_sentinel_protected",
        "cleanup_ok",
    ),
    "guarded_retry_success_stale_duplicate_and_resurrection": (
        "busy_conflict_then_guarded_retry_success",
        "reread_expected_state_before_retry",
        "stale_overwrite_rejected",
        "duplicate_write_rejected",
        "deleted_resurrection_rejected",
        "rejected_writes_leave_b_unchanged",
        "no_residual_lock",
        "final_b_verified_versions_scopes_tombstones_fts",
        "source_baselines_sentinel_protected",
        "cleanup_ok",
    ),
    "retry_budget_cancel_midfailure_and_final_integrity": (
        "budget_exhausted_without_partial_write",
        "cancelled_retry_without_partial_write",
        "mid_transaction_failure_rolls_back_no_half_write",
        "retry_after_cleanup_succeeds",
        "final_b_verified_versions_scopes_tombstones_fts",
        "no_residual_lock",
        "source_baselines_sentinel_protected",
        "cleanup_ok",
    ),
    "post_busy_competitor_conflict_reread": (
        "busy_then_competitor_update_reread_rejected",
        "competitor_update_preserved",
        "busy_then_competitor_deletion_reread_rejected",
        "competitor_deletion_preserved",
        "no_half_write_or_residual_lock",
        "cross_scope_and_match_correct",
        "source_baselines_sentinel_protected",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "busy_writer_and_snapshot_upgrade_codes": (
        "lock_busy_code",
        "lock_elapsed_ms",
        "lock_busy_conflicts",
        "snapshot_code",
        "snapshot_attempts",
        "final_active_rows",
        "final_deleted_rows",
        "final_tombstones",
        "final_fts_rows",
    ),
    "guarded_retry_success_stale_duplicate_and_resurrection": (
        "lock_busy_code",
        "retry_attempts",
        "retry_busy_conflicts",
        "stale_rejections",
        "duplicate_rejections",
        "resurrection_rejections",
        "final_active_rows",
        "final_deleted_rows",
        "final_tombstones",
        "final_fts_rows",
    ),
    "retry_budget_cancel_midfailure_and_final_integrity": (
        "budget_exhausted_attempts",
        "cancel_attempts",
        "midfailure_rollback_ok",
        "final_active_rows",
        "final_deleted_rows",
        "final_tombstones",
        "final_fts_rows",
    ),
    "post_busy_competitor_conflict_reread": (
        "busy_callbacks",
        "competitor_update_rejections",
        "competitor_delete_rejections",
        "competitor_update_version",
        "competitor_delete_tombstones",
        "competitor_update_fts_rows",
        "competitor_delete_fts_rows",
    ),
}


FIXED_LIMITS = [
    "synthetic_d07_wal_model_only",
    "fixed_transaction_conflict_retry_validation_only",
    "not_an_application_policy_or_production_retry_scheme",
    "reports_never_include_raw_rows_ids_paths_sql_or_errors",
]
SQLITE_INT_MAX = 2**63 - 1
SCENARIO_SUMMARY_TYPES: dict[str, dict[str, type]] = {
    name: {key: int for key in keys}
    for name, keys in SCENARIO_SUMMARY_KEYS.items()
}


class WalConflictError(Exception):
    """D21 公共脱敏错误基类。"""


class ConflictValidationError(WalConflictError):
    pass


class ConflictSafetyError(WalConflictError):
    pass


class StaleWriteConflictError(WalConflictError):
    pass


class DuplicateWriteError(WalConflictError):
    pass


class DeletedResurrectionError(WalConflictError):
    pass


class RetryBudgetExhaustedError(WalConflictError):
    def __init__(self, message: str, *, attempts: int, busy_conflicts: int, last_busy_code: int, last_busy_name: str):
        super().__init__(message)
        self.attempts = attempts
        self.busy_conflicts = busy_conflicts
        self.last_busy_code = last_busy_code
        self.last_busy_name = last_busy_name


class RetryCancelledError(WalConflictError):
    def __init__(self, message: str, *, attempts: int, busy_conflicts: int):
        super().__init__(message)
        self.attempts = attempts
        self.busy_conflicts = busy_conflicts


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _is_numeric_value(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and value >= 0
    )


def _guard_handle(handle: Any) -> tuple[dict[str, Any], Path, Path, sqlite3.Connection]:
    if type(handle) is not dict:
        raise ConflictValidationError("bound case handle required")
    try:
        return d19._guard_checkpoint_handle(handle)
    except d19.CrashValidationError:
        raise ConflictValidationError("bound case handle invalid") from None
    except d19.CrashSafetyError:
        raise ConflictSafetyError("bound case handle unsafe") from None


def create_conflict_workspace(
    owned_workspaces: list[Path] | None = None,
) -> tuple[lc.Workspace, dict[str, dict[str, Any]]]:
    ws, contexts = d19.create_crash_workspace()
    if owned_workspaces is not None:
        owned_workspaces.append(ws.root)
    return ws, contexts


def _guard_connection(handle: Any, conn: Any, *, allow_transaction: bool = True) -> dict[str, Any]:
    checked, _wal, _shm, _keeper = _guard_handle(handle)
    if not isinstance(conn, sqlite3.Connection):
        raise ConflictValidationError("bound connection required")
    try:
        if not allow_transaction and conn.in_transaction:
            raise ConflictSafetyError("connection has open transaction")
        rows = conn.execute("PRAGMA database_list").fetchall()
        main_files = [
            row[2]
            for row in rows
            if type(row) is tuple and len(row) == 3 and row[1] == "main"
        ]
        if (
            len(main_files) != 1
            or type(main_files[0]) is not str
            or not main_files[0]
            or Path(os.path.abspath(main_files[0])) != checked["case_path"]
        ):
            raise ConflictSafetyError("connection not bound to case")
        mode = conn.execute("PRAGMA journal_mode").fetchone()
        if (
            type(mode) is not tuple
            or len(mode) != 1
            or str(mode[0]).lower() != "wal"
        ):
            raise ConflictSafetyError("connection not WAL mode")
        conn.execute("SELECT 1").fetchone()
    except WalConflictError:
        raise
    except sqlite3.Error:
        raise ConflictSafetyError("bound connection invalid") from None
    return checked


def _open_bound_writer(handle: Any, *, timeout: float = WRITER_BUSY_TIMEOUT_SECONDS) -> sqlite3.Connection:
    checked, _wal, _shm, _keeper = _guard_handle(handle)
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(float(timeout))
        or timeout <= 0
        or timeout > 2.0
    ):
        raise ConflictValidationError("invalid writer timeout")
    if checked["case_path"] == checked["ws"].source_path:
        raise ConflictSafetyError("refusing baseline source")
    uri = checked["case_path"].as_uri() + "?mode=rw"
    try:
        conn = sqlite3.connect(
            uri, uri=True, isolation_level=None, timeout=float(timeout)
        )
    except sqlite3.Error:
        raise ConflictSafetyError("bound write connection failed") from None
    try:
        conn.execute(
            f"PRAGMA busy_timeout={max(1, int(round(float(timeout) * 1000)))}"
        )
        conn.execute("PRAGMA foreign_keys=ON")
        _guard_connection(checked, conn)
    except BaseException:
        try:
            conn.close()
        except sqlite3.Error:
            pass
        raise
    return conn


def _sqlite_error_info(exc: BaseException) -> dict[str, Any]:
    """只依据真实 sqlite_errorcode/sqlite_errorname，不猜测错误文本。"""
    code = getattr(exc, "sqlite_errorcode", None)
    name = getattr(exc, "sqlite_errorname", None)
    if type(code) is not int or type(name) is not str:
        return {"code": None, "name": None, "kind": "unknown"}
    if code == sqlite3.SQLITE_BUSY and name == "SQLITE_BUSY":
        return {"code": code, "name": name, "kind": "busy"}
    if code == SQLITE_BUSY_SNAPSHOT_CODE and name == "SQLITE_BUSY_SNAPSHOT":
        return {"code": code, "name": name, "kind": "snapshot"}
    return {"code": code, "name": name, "kind": "other"}


def _canonical_fields(scope_index: int, item_id: int, revision: int = 1) -> tuple[str, str, int, str, str, str, int]:
    owner, character = mt.SCOPES[scope_index]
    kind = mt._kind(item_id)
    payload = mt._payload((owner, character), item_id, revision)
    search_text = mt._search_text(scope_index, item_id, kind)
    updated_at = mt._updated_at(scope_index, item_id, max(0, revision - 1))
    return owner, character, item_id, kind, payload, search_text, updated_at


def _target_update_fields(scope_index: int, item_id: int) -> tuple[str, str, int, str, str, str, int]:
    owner, character = mt.SCOPES[scope_index]
    kind = mt._kind(item_id)
    key = (owner, character, item_id)
    revision = d19.TRUSTED_REVISIONS[key]
    payload = mt._payload((owner, character), item_id, revision)
    search_text = d19.TRUSTED_SEARCH_TEXTS.get(
        key, mt._search_text(scope_index, item_id, kind)
    )
    updated_at = mt._updated_at(scope_index, item_id, revision - 1)
    return owner, character, item_id, kind, payload, search_text, updated_at


def _fetch_item_state(conn: sqlite3.Connection, owner: str, character: str, item_id: int) -> tuple[Any, ...] | None:
    row = conn.execute(
        "SELECT kind,payload,search_text,state,version,updated_at FROM items "
        "WHERE owner_id=? AND character_id=? AND item_id=?",
        (owner, character, item_id),
    ).fetchone()
    if row is None:
        return None
    if type(row) is not tuple or len(row) != 6:
        raise ConflictSafetyError("malformed item row")
    return row


def _fetch_fts_rows(conn: sqlite3.Connection, owner: str, character: str, item_id: int) -> list[str]:
    rows = conn.execute(
        "SELECT token_text FROM items_fts WHERE owner_id=? AND "
        "character_id=? AND item_id=? ORDER BY token_text",
        (owner, character, item_id),
    ).fetchall()
    result: list[str] = []
    for row in rows:
        if type(row) is not tuple or len(row) != 1 or type(row[0]) is not str:
            raise ConflictSafetyError("malformed FTS row")
        result.append(row[0])
    return result


def _fetch_deletions(conn: sqlite3.Connection, owner: str, character: str, item_id: int) -> list[tuple[Any, ...]]:
    rows = conn.execute(
        "SELECT deleted_at,operation_id FROM deletions WHERE owner_id=? AND "
        "character_id=? AND item_id=? ORDER BY deleted_at,operation_id",
        (owner, character, item_id),
    ).fetchall()
    result: list[tuple[Any, ...]] = []
    for row in rows:
        if type(row) is not tuple or len(row) != 2:
            raise ConflictSafetyError("malformed deletion row")
        result.append(row)
    return result


def _matches_plan_a(conn: sqlite3.Connection) -> bool:
    for scope_index, item_id, _revision in PLAN_UPDATES:
        owner, character, _, kind, payload, search_text, updated_at = _canonical_fields(
            scope_index, item_id, 1
        )
        if _fetch_item_state(conn, owner, character, item_id) != (
            kind,
            payload,
            search_text,
            "active",
            1,
            updated_at,
        ):
            return False
        if _fetch_fts_rows(conn, owner, character, item_id) != [search_text]:
            return False
        if _fetch_deletions(conn, owner, character, item_id):
            return False
    for scope_index in range(len(mt.SCOPES)):
        owner, character, _, kind, payload, search_text, updated_at = _canonical_fields(
            scope_index, DELETED_ITEM_ID, 1
        )
        if _fetch_item_state(conn, owner, character, DELETED_ITEM_ID) != (
            kind,
            payload,
            search_text,
            "active",
            1,
            updated_at,
        ):
            return False
        if _fetch_fts_rows(conn, owner, character, DELETED_ITEM_ID) != [search_text]:
            return False
        if _fetch_deletions(conn, owner, character, DELETED_ITEM_ID):
            return False
    return True


def _matches_plan_b(conn: sqlite3.Connection) -> bool:
    for scope_index, item_id, _revision in PLAN_UPDATES:
        owner, character, _, kind, payload, search_text, updated_at = _target_update_fields(
            scope_index, item_id
        )
        if _fetch_item_state(conn, owner, character, item_id) != (
            kind,
            payload,
            search_text,
            "active",
            2,
            updated_at,
        ):
            return False
        if _fetch_fts_rows(conn, owner, character, item_id) != [search_text]:
            return False
        if _fetch_deletions(conn, owner, character, item_id):
            return False
    for scope_index in range(len(mt.SCOPES)):
        owner, character, _, kind, _p, _s, updated_at = _canonical_fields(
            scope_index, DELETED_ITEM_ID, 1
        )
        deleted_updated = mt._updated_at(scope_index, DELETED_ITEM_ID)
        if _fetch_item_state(conn, owner, character, DELETED_ITEM_ID) != (
            kind,
            None,
            None,
            "deleted",
            2,
            deleted_updated,
        ):
            return False
        if _fetch_fts_rows(conn, owner, character, DELETED_ITEM_ID):
            return False
        if _fetch_deletions(conn, owner, character, DELETED_ITEM_ID) != [
            (deleted_updated, f"del-{scope_index}-{DELETED_ITEM_ID}")
        ]:
            return False
    return True


def _plan_state(conn: sqlite3.Connection) -> str:
    try:
        if _matches_plan_a(conn):
            return "a"
        if _matches_plan_b(conn):
            return "b"
        return "conflict"
    except ConflictSafetyError:
        raise
    except sqlite3.Error:
        raise ConflictSafetyError("state inspection failed") from None


def _invoke_conflict_hook(fault_hook: Any | None, stage: str) -> None:
    if fault_hook is None:
        return
    try:
        fault_hook(stage)
    except KeyboardInterrupt:
        raise
    except BaseException:
        raise ConflictSafetyError("guarded transaction aborted") from None


def _apply_plan_b_steps(conn: sqlite3.Connection, fault_hook: Any | None = None) -> None:
    _invoke_conflict_hook(fault_hook, "after_begin")
    d19._apply_item_updates(conn)
    _invoke_conflict_hook(fault_hook, "after_item_update")
    d19._apply_fts_updates(conn)
    _invoke_conflict_hook(fault_hook, "after_fts_update")
    d19._apply_deletions(conn)
    _invoke_conflict_hook(fault_hook, "after_tombstone_insert")
    d19._apply_fts_deletes(conn)
    _invoke_conflict_hook(fault_hook, "after_fts_delete")
    _invoke_conflict_hook(fault_hook, "before_commit")


def _rollback_quietly(conn: sqlite3.Connection) -> None:
    try:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass


def _guarded_apply_generation_b(
    handle: Any,
    conn: Any,
    *,
    max_attempts: int = 3,
    busy_timeout: float = WRITER_BUSY_TIMEOUT_SECONDS,
    before_retry: Callable[[int], None] | None = None,
    cancel_check: Callable[[int], bool] | None = None,
    fault_hook: Any | None = None,
) -> dict[str, Any]:
    """有限重试 A->B 固定计划；仅在锁释放/重读且期望 A 状态匹配时提交。"""
    if type(max_attempts) is not int or max_attempts < 1 or max_attempts > MAX_RETRY_BUDGET:
        raise ConflictValidationError("invalid retry budget")
    if (
        not isinstance(busy_timeout, (int, float))
        or isinstance(busy_timeout, bool)
        or not math.isfinite(float(busy_timeout))
        or busy_timeout <= 0
        or busy_timeout > 2.0
    ):
        raise ConflictValidationError("invalid busy timeout")
    if before_retry is not None and not callable(before_retry):
        raise ConflictValidationError("invalid retry callback")
    if cancel_check is not None and not callable(cancel_check):
        raise ConflictValidationError("invalid cancel callback")
    _guard_connection(handle, conn, allow_transaction=False)
    attempts = 0
    busy_conflicts = 0
    last_busy_code = 0
    last_busy_name = ""
    last_busy_elapsed_ms = 0.0
    for attempt in range(1, max_attempts + 1):
        if cancel_check is not None and cancel_check(attempt - 1):
            raise RetryCancelledError(
                "retry cancelled",
                attempts=attempts,
                busy_conflicts=busy_conflicts,
            )
        _guard_connection(handle, conn, allow_transaction=False)
        try:
            conn.execute(
                f"PRAGMA busy_timeout={max(1, int(round(float(busy_timeout) * 1000)))}"
            )
        except sqlite3.Error:
            raise ConflictSafetyError("busy timeout setting failed") from None
        attempts = attempt
        started = time.monotonic()
        try:
            conn.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            info = _sqlite_error_info(exc)
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
            if info["kind"] == "busy":
                _rollback_quietly(conn)
                if elapsed_ms > BUSY_WAIT_ACCEPTANCE_MAX_SECONDS * 1000.0:
                    raise ConflictSafetyError("busy wait acceptance exceeded") from None
                busy_conflicts += 1
                last_busy_code = int(info["code"])
                last_busy_name = str(info["name"])
                last_busy_elapsed_ms = elapsed_ms
                if attempt < max_attempts:
                    if cancel_check is not None and cancel_check(attempt):
                        raise RetryCancelledError(
                            "retry cancelled",
                            attempts=attempts,
                            busy_conflicts=busy_conflicts,
                        )
                    if before_retry is not None:
                        before_retry(attempt)
                    continue
                raise RetryBudgetExhaustedError(
                    "retry budget exhausted",
                    attempts=attempts,
                    busy_conflicts=busy_conflicts,
                    last_busy_code=last_busy_code,
                    last_busy_name=last_busy_name,
                ) from None
            _rollback_quietly(conn)
            raise ConflictSafetyError("guarded begin failed") from None
        try:
            state = _plan_state(conn)
            if state == "b":
                _rollback_quietly(conn)
                raise DuplicateWriteError("duplicate target write")
            if state != "a":
                _rollback_quietly(conn)
                raise StaleWriteConflictError("stale or conflicting state")
            _apply_plan_b_steps(conn, fault_hook=fault_hook)
            conn.execute("COMMIT")
        except WalConflictError:
            _rollback_quietly(conn)
            raise
        except KeyboardInterrupt:
            _rollback_quietly(conn)
            raise
        except sqlite3.Error:
            _rollback_quietly(conn)
            raise ConflictSafetyError("guarded transaction failed") from None
        except BaseException:
            _rollback_quietly(conn)
            raise ConflictSafetyError("guarded transaction aborted") from None
        if conn.in_transaction:
            _rollback_quietly(conn)
            raise ConflictSafetyError("transaction state invalid")
        if _plan_state(conn) != "b":
            raise ConflictSafetyError("post-commit state mismatch")
        return {
            "committed": True,
            "attempts": attempts,
            "busy_conflicts": busy_conflicts,
            "last_busy_code": last_busy_code,
            "last_busy_name": last_busy_name,
            "last_busy_elapsed_ms": last_busy_elapsed_ms,
        }
    raise RetryBudgetExhaustedError(
        "retry budget exhausted",
        attempts=attempts,
        busy_conflicts=busy_conflicts,
        last_busy_code=last_busy_code,
        last_busy_name=last_busy_name,
    )


def _guarded_item_update(
    handle: Any,
    conn: Any,
    scope_index: int,
    item_id: int,
    *,
    expected_version: int,
    expected_state: str = "active",
    new_version: int,
    new_payload: str | None = None,
    new_search_text: str | None = None,
    fault_hook: Any | None = None,
) -> dict[str, Any]:
    """期望版本/状态匹配的单行受保护更新；拒绝陈旧、重复与删除复活。"""
    if type(scope_index) is not int or scope_index < 0 or scope_index >= len(mt.SCOPES):
        raise ConflictValidationError("invalid scope index")
    if type(item_id) is not int or item_id < 1 or item_id > d19.SCRATCH_ITEMS:
        raise ConflictValidationError("invalid item id")
    if (
        type(expected_version) is not int
        or type(new_version) is not int
        or expected_version < 1
        or new_version < 1
        or expected_version > SQLITE_INT_MAX
        or new_version > SQLITE_INT_MAX
    ):
        raise ConflictValidationError("invalid version")
    if expected_state != "active":
        raise ConflictValidationError("unsupported expected state")
    if new_payload is not None and type(new_payload) is not str:
        raise ConflictValidationError("invalid payload type")
    if new_search_text is not None and type(new_search_text) is not str:
        raise ConflictValidationError("invalid search text type")
    _guard_connection(handle, conn, allow_transaction=False)
    owner, character = mt.SCOPES[scope_index]
    started = time.monotonic()
    try:
        conn.execute(
            f"PRAGMA busy_timeout={max(1, int(round(float(WRITER_BUSY_TIMEOUT_SECONDS) * 1000)))}"
        )
        conn.execute("BEGIN IMMEDIATE")
    except sqlite3.Error as exc:
        info = _sqlite_error_info(exc)
        _rollback_quietly(conn)
        if info["kind"] == "busy" and (time.monotonic() - started) <= BUSY_WAIT_ACCEPTANCE_MAX_SECONDS:
            raise ConflictSafetyError("guarded item update busy") from None
        raise ConflictSafetyError("guarded item update begin failed") from None
    try:
        current = _fetch_item_state(conn, owner, character, item_id)
        if current is None:
            raise StaleWriteConflictError("missing target")
        _kind, _payload, current_search, current_state, current_version, _updated = current
        if current_state == "deleted":
            raise DeletedResurrectionError("deleted resurrection rejected")
        if _fetch_deletions(conn, owner, character, item_id):
            raise DeletedResurrectionError("deletion tombstone conflict")
        if type(current_search) is not str:
            raise ConflictSafetyError("active search state invalid")
        if _fetch_fts_rows(conn, owner, character, item_id) != [current_search]:
            raise ConflictSafetyError("FTS inconsistent with active row")
        if current_state != expected_state or current_version != expected_version:
            raise StaleWriteConflictError("stale write rejected")
        if new_version < current_version:
            raise StaleWriteConflictError("stale version rejected")
        if new_version == current_version:
            raise DuplicateWriteError("duplicate write rejected")
        target_payload = (
            new_payload
            if new_payload is not None
            else mt._payload((owner, character), item_id, new_version)
        )
        target_search = (
            new_search_text if new_search_text is not None else current_search
        )
        target_updated = mt._updated_at(scope_index, item_id, new_version - 1)
        cursor = conn.execute(
            "UPDATE items SET payload=?,search_text=?,version=?,updated_at=? "
            "WHERE owner_id=? AND character_id=? AND item_id=? AND state='active' "
            "AND version=?",
            (
                target_payload,
                target_search,
                new_version,
                target_updated,
                owner,
                character,
                item_id,
                expected_version,
            ),
        )
        if cursor.rowcount != 1:
            raise StaleWriteConflictError("conditional update lost race")
        _invoke_conflict_hook(fault_hook, "after_item_update")
        if target_search != current_search:
            deleted = conn.execute(
                "DELETE FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=?",
                (owner, character, item_id),
            )
            if deleted.rowcount != 1:
                raise ConflictSafetyError("FTS row missing for update")
            conn.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) "
                "VALUES(?,?,?,?)",
                (owner, character, item_id, target_search),
            )
        _invoke_conflict_hook(fault_hook, "after_fts_update")
        _invoke_conflict_hook(fault_hook, "before_commit")
        conn.execute("COMMIT")
    except WalConflictError:
        _rollback_quietly(conn)
        raise
    except KeyboardInterrupt:
        _rollback_quietly(conn)
        raise
    except sqlite3.Error:
        _rollback_quietly(conn)
        raise ConflictSafetyError("guarded item update failed") from None
    except BaseException:
        _rollback_quietly(conn)
        raise ConflictSafetyError("guarded item update aborted") from None
    if conn.in_transaction:
        _rollback_quietly(conn)
        raise ConflictSafetyError("guarded item update transaction invalid")
    verified = _fetch_item_state(conn, owner, character, item_id)
    if verified is None or verified[4] != new_version or verified[2] != target_search:
        raise ConflictSafetyError("guarded item update post state mismatch")
    return {"updated": True, "version": new_version}


def _competitor_update_version(handle: Any, conn: Any) -> None:
    """真实竞争写连接：提交作用域0 item1 v2 + 不同可检索 token。"""
    _guard_connection(handle, conn, allow_transaction=False)
    owner, character = mt.SCOPES[0]
    search_text = "activeitem1 scope0 competitortoken"
    try:
        conn.execute(
            f"PRAGMA busy_timeout={max(1, int(round(WRITER_BUSY_TIMEOUT_SECONDS * 1000)))}"
        )
        conn.execute("BEGIN IMMEDIATE")
        cursor = conn.execute(
            "UPDATE items SET payload=?,search_text=?,version=2,updated_at=? "
            "WHERE owner_id=? AND character_id=? AND item_id=1 AND state='active' AND version=1",
            (
                mt._payload(mt.SCOPES[0], 1, 2),
                search_text,
                mt._updated_at(0, 1, 1),
                owner,
                character,
            ),
        )
        if cursor.rowcount != 1:
            raise ConflictSafetyError("competitor update precondition mismatch")
        deleted = conn.execute(
            "DELETE FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=1",
            (owner, character),
        )
        if deleted.rowcount != 1:
            raise ConflictSafetyError("competitor FTS missing")
        conn.execute(
            "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) "
            "VALUES(?,?,?,?)",
            (owner, character, 1, search_text),
        )
        conn.execute("COMMIT")
    except WalConflictError:
        _rollback_quietly(conn)
        raise
    except sqlite3.Error:
        _rollback_quietly(conn)
        raise ConflictSafetyError("competitor update failed") from None
    if conn.in_transaction:
        _rollback_quietly(conn)
        raise ConflictSafetyError("competitor transaction invalid")


def _competitor_delete_item7(handle: Any, conn: Any) -> None:
    """真实竞争写连接：提交 item7 删除与墓碑/FTS 删除，不更新 item1/2。"""
    _guard_connection(handle, conn, allow_transaction=False)
    try:
        conn.execute(
            f"PRAGMA busy_timeout={max(1, int(round(WRITER_BUSY_TIMEOUT_SECONDS * 1000)))}"
        )
        conn.execute("BEGIN IMMEDIATE")
        d19._apply_deletions(conn)
        d19._apply_fts_deletes(conn)
        conn.execute("COMMIT")
    except WalConflictError:
        _rollback_quietly(conn)
        raise
    except sqlite3.Error:
        _rollback_quietly(conn)
        raise ConflictSafetyError("competitor delete failed") from None
    except BaseException:
        _rollback_quietly(conn)
        raise ConflictSafetyError("competitor delete aborted") from None
    if conn.in_transaction:
        _rollback_quietly(conn)
        raise ConflictSafetyError("competitor transaction invalid")


def _guard_snapshot_metrics(conn: sqlite3.Connection) -> dict[str, Any]:
    try:
        active = int(conn.execute("SELECT COUNT(*) FROM items WHERE state='active'").fetchone()[0])
        deleted = int(conn.execute("SELECT COUNT(*) FROM items WHERE state='deleted'").fetchone()[0])
        tombstones = int(conn.execute("SELECT COUNT(*) FROM deletions").fetchone()[0])
        fts_rows = int(conn.execute("SELECT COUNT(*) FROM items_fts").fetchone()[0])
        scope0 = mt.SCOPES[0]
        scope1 = mt.SCOPES[1]
        item1_s0 = conn.execute(
            "SELECT version,payload,search_text,state FROM items WHERE owner_id=? AND character_id=? AND item_id=1",
            scope0,
        ).fetchone()
        item1_s1 = conn.execute(
            "SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=1",
            scope1,
        ).fetchone()
        item2_s0 = conn.execute(
            "SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=2",
            scope0,
        ).fetchone()
        item2_s1 = conn.execute(
            "SELECT version,payload,state FROM items WHERE owner_id=? AND character_id=? AND item_id=2",
            scope1,
        ).fetchone()
        item7_rows = []
        for owner, character in mt.SCOPES:
            row = conn.execute(
                "SELECT state,version,payload,search_text FROM items WHERE owner_id=? AND character_id=? AND item_id=7",
                (owner, character),
            ).fetchone()
            item7_rows.append(row)
        deletions7 = conn.execute(
            "SELECT owner_id,character_id,item_id,COUNT(*) FROM deletions GROUP BY owner_id,character_id,item_id"
        ).fetchall()
        match_revised = int(
            conn.execute(
                "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? AND items_fts MATCH ?",
                (scope0[0], scope0[1], "revisedtoken"),
            ).fetchone()[0]
        )
        match_item7_s0 = int(
            conn.execute(
                "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? AND items_fts MATCH ?",
                (scope0[0], scope0[1], "scope0 AND activeitem7"),
            ).fetchone()[0]
        )
        match_item7_s1 = int(
            conn.execute(
                "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? AND items_fts MATCH ?",
                (scope1[0], scope1[1], "scope1 AND activeitem7"),
            ).fetchone()[0]
        )
        match_active1 = int(
            conn.execute(
                "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? AND items_fts MATCH ?",
                (scope0[0], scope0[1], "scope0 AND activeitem1"),
            ).fetchone()[0]
        )
        match_active2_s1 = int(
            conn.execute(
                "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? AND items_fts MATCH ?",
                (scope1[0], scope1[1], "scope1 AND activeitem2"),
            ).fetchone()[0]
        )
        expected_key = (scope0[0], scope0[1], 1)
        expected_payload = mt._payload(scope0, 1, 2)
        expected_search = d19.TRUSTED_SEARCH_TEXTS[expected_key]
        item7_all_deleted = bool(
            len(item7_rows) == len(mt.SCOPES)
            and all(
                type(row) is tuple
                and len(row) == 4
                and row[0] == "deleted"
                and row[1] == 2
                and row[2] is None
                and row[3] is None
                for row in item7_rows
            )
        )
        tombstone_exact = bool(
            len(deletions7) == len(mt.SCOPES)
            and all(
                type(row) is tuple
                and len(row) == 4
                and row[2] == 7
                and row[3] == 1
                for row in deletions7
            )
        )
        return {
            "active": active,
            "deleted": deleted,
            "tombstones": tombstones,
            "fts_rows": fts_rows,
            "item1_s0_version": int(item1_s0[0]) if item1_s0 is not None else 0,
            "item1_s0_payload_ok": bool(item1_s0 is not None and item1_s0[1] == expected_payload),
            "item1_s0_search_ok": bool(item1_s0 is not None and item1_s0[2] == expected_search),
            "item1_s0_state_ok": bool(item1_s0 is not None and item1_s0[3] == "active"),
            "item1_s1_version": int(item1_s1[0]) if item1_s1 is not None else 0,
            "item2_s0_version": int(item2_s0[0]) if item2_s0 is not None else 0,
            "item2_s1_version": int(item2_s1[0]) if item2_s1 is not None else 0,
            "item2_s1_payload_ok": bool(
                item2_s1 is not None
                and item2_s1[1] == mt._payload(scope1, 2, 2)
                and item2_s1[2] == "active"
            ),
            "item7_all_deleted_v2": item7_all_deleted,
            "tombstone_exact_no_dup": tombstone_exact,
            "match_revised_s0": match_revised,
            "match_item7_s0": match_item7_s0,
            "match_item7_s1": match_item7_s1,
            "match_active1_s0": match_active1,
            "match_active2_s1": match_active2_s1,
        }
    except (sqlite3.Error, TypeError, ValueError, IndexError):
        raise ConflictSafetyError("snapshot metrics failed") from None


def _final_verify_b(
    ws: lc.Workspace,
    contexts: dict[str, dict[str, Any]],
    handle: dict[str, Any],
    snapshot_name: str,
) -> tuple[bool, dict[str, Any]]:
    probe = _open_bound_writer(handle)
    try:
        probe.execute("BEGIN IMMEDIATE")
        probe.execute("ROLLBACK")
    except sqlite3.Error:
        raise ConflictSafetyError("residual write lock detected") from None
    finally:
        try:
            probe.close()
        except sqlite3.Error:
            pass
    case_path: Path = handle["case_path"]
    snapshot, b17, b18, a17, a18 = d19._capture_and_validate(
        ws, case_path, contexts, d19.GENERATION_B, snapshot_name
    )
    duplicate_tombstones = d19._count_duplicate_tombstones(snapshot.path)
    snap_conn = cd.connect_readonly(snapshot.path)
    try:
        snap_metrics = _guard_snapshot_metrics(snap_conn)
    finally:
        snap_conn.close()
    try:
        keeper = handle.get("keeper")
        if keeper is not None:
            keeper.close()
            handle["keeper"] = None
    except sqlite3.Error:
        raise ConflictSafetyError("keeper close failed") from None
    reopened = cd.connect_readonly(case_path, timeout=0.25)
    try:
        reopened.execute("PRAGMA busy_timeout=250")
        reopened_metrics = _guard_snapshot_metrics(reopened)
    finally:
        reopened.close()
    expected_metrics = {
        "active": 66,
        "deleted": 6,
        "tombstones": 6,
        "fts_rows": 66,
        "item1_s0_version": 2,
        "item1_s0_payload_ok": True,
        "item1_s0_search_ok": True,
        "item1_s0_state_ok": True,
        "item1_s1_version": 1,
        "item2_s0_version": 1,
        "item2_s1_version": 2,
        "item2_s1_payload_ok": True,
        "item7_all_deleted_v2": True,
        "tombstone_exact_no_dup": True,
        "match_revised_s0": 1,
        "match_item7_s0": 0,
        "match_item7_s1": 0,
        "match_active1_s0": 1,
        "match_active2_s1": 1,
    }
    ok = bool(
        snap_metrics == expected_metrics
        and reopened_metrics == expected_metrics
        and snapshot.report["health"] == "healthy"
        and b17["health"] == "healthy"
        and b18["health"] == "healthy"
        and a17["health"] == "inconsistent"
        and a18["health"] == "inconsistent"
        and duplicate_tombstones == 0
        and b18["database"]["observed_index_rows"] == 66
        and b18["database"]["query_error_count"] == 0
        and b18["database"]["query_mismatch_count"] == 0
        and b18["database"]["deleted_recall_leak_count"] == 0
        and b18["database"]["observed_query_count"]
        == b18["database"]["expected_query_count"]
    )
    return ok, {"snap": snap_metrics, "reopened": reopened_metrics}


def _cleanup_handle(handle: dict[str, Any] | None) -> bool:
    if handle is None:
        return True
    try:
        d19._refresh_case_sidecar_identities(handle)
    except Exception:
        pass
    try:
        return bool(d19._cleanup_case(handle))
    except Exception:
        return False


def _cases_recycled(ws: lc.Workspace) -> bool:
    cases = ws.work_root / d19.CASES_DIR_NAME
    if not os.path.lexists(cases):
        return True
    try:
        return not any(cases.iterdir())
    except OSError:
        return False


def _close_quietly(conn: sqlite3.Connection | None) -> None:
    if conn is None:
        return
    try:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass
    try:
        conn.close()
    except sqlite3.Error:
        pass


def _scenario_codes(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    ws, contexts = create_conflict_workspace(owned_workspaces)
    handle: dict[str, Any] | None = None
    w1 = w2 = old_writer = new_writer = None
    try:
        source_sha = d19._hash_regular(ws.source_path)
        baseline_hashes = d19._baseline_hashes(contexts)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        handle = d19._create_wal_case(ws, "conflictcodes")
        case_path: Path = handle["case_path"]
        checks = {key: False for key in SCENARIO_CHECKS["busy_writer_and_snapshot_upgrade_codes"]}
        # Real two independent writable connections: BEGIN IMMEDIATE contention.
        w1 = _open_bound_writer(handle)
        w2 = _open_bound_writer(handle)
        w1.execute("BEGIN IMMEDIATE")
        started = time.monotonic()
        busy_info: dict[str, Any] = {"code": None, "name": None, "kind": "none"}
        try:
            w2.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            busy_info = _sqlite_error_info(exc)
        lock_elapsed_ms = round((time.monotonic() - started) * 1000.0, 3)
        w2_clean = not w2.in_transaction
        w1_metrics_a = _guard_snapshot_metrics(w1)
        # W1 is inside its write transaction; its view still sees A.
        w1.execute("ROLLBACK")
        w2_retry_ok = False
        try:
            w2.execute("BEGIN IMMEDIATE")
            w2.execute("ROLLBACK")
            w2_retry_ok = True
        except sqlite3.Error:
            _rollback_quietly(w2)
        checks["busy_extended_code_and_bounded_wait"] = bool(
            busy_info["kind"] == "busy"
            and busy_info["code"] == sqlite3.SQLITE_BUSY
            and busy_info["name"] == "SQLITE_BUSY"
            and 50.0 <= lock_elapsed_ms <= BUSY_WAIT_ACCEPTANCE_MAX_SECONDS * 1000.0
        )
        checks["busy_writer_no_transaction_or_write"] = bool(
            w2_clean
            and w1_metrics_a["active"] == 72
            and w1_metrics_a["deleted"] == 0
            and w1_metrics_a["tombstones"] == 0
            and w1_metrics_a["fts_rows"] == 72
            and w1_metrics_a["item1_s0_version"] == 1
        )
        checks["lock_release_allows_retry_and_no_residual_lock"] = bool(w2_retry_ok)
        _close_quietly(w1)
        w1 = None
        _close_quietly(w2)
        w2 = None
        # Old read view upgrade fails with real SQLITE_BUSY_SNAPSHOT (517).
        old_writer = _open_bound_writer(handle)
        old_writer.execute("BEGIN")
        old_pre = _guard_snapshot_metrics(old_writer)
        new_writer = _open_bound_writer(handle)
        apply_info = _guarded_apply_generation_b(
            handle, new_writer, max_attempts=1, busy_timeout=WRITER_BUSY_TIMEOUT_SECONDS
        )
        old_post_commit = _guard_snapshot_metrics(old_writer)
        snapshot_info: dict[str, Any] = {"code": None, "name": None, "kind": "none"}
        try:
            old_writer.execute(
                "UPDATE items SET version=version WHERE owner_id=? AND "
                "character_id=? AND item_id=1",
                mt.SCOPES[0],
            )
        except sqlite3.Error as exc:
            snapshot_info = _sqlite_error_info(exc)
        snapshot_tx_open = old_writer.in_transaction
        _rollback_quietly(old_writer)
        reread = _guard_snapshot_metrics(old_writer)
        checks["old_view_reads_a_after_b_commit"] = bool(
            apply_info["committed"] is True
            and old_pre["active"] == 72
            and old_pre["item1_s0_version"] == 1
            and old_post_commit["active"] == 72
            and old_post_commit["item1_s0_version"] == 1
            and old_post_commit["match_item7_s0"] == 1
            and old_post_commit["tombstones"] == 0
        )
        checks["snapshot_upgrade_extended_code_517"] = bool(
            snapshot_info["kind"] == "snapshot"
            and snapshot_info["code"] == SQLITE_BUSY_SNAPSHOT_CODE
            and snapshot_info["name"] == "SQLITE_BUSY_SNAPSHOT"
            and snapshot_tx_open
        )
        checks["snapshot_failed_write_rolls_back_and_rereads_b"] = bool(
            reread["active"] == 66
            and reread["deleted"] == 6
            and reread["tombstones"] == 6
            and reread["item1_s0_version"] == 2
            and reread["item7_all_deleted_v2"] is True
            and reread["match_revised_s0"] == 1
            and reread["match_item7_s0"] == 0
        )
        checks["snapshot_upgrade_no_half_write"] = bool(
            reread["active"] == 66
            and reread["tombstones"] == 6
            and reread["fts_rows"] == 66
            and reread["item1_s0_payload_ok"] is True
            and reread["item1_s0_search_ok"] is True
            and reread["item1_s0_version"] == 2
            and reread["item7_all_deleted_v2"] is True
            and reread["tombstone_exact_no_dup"] is True
        )
        _close_quietly(old_writer)
        old_writer = None
        _close_quietly(new_writer)
        new_writer = None
        final_ok, final_metrics = _final_verify_b(
            ws, contexts, handle, "d21-codes-final"
        )
        snap_metrics = final_metrics["snap"]
        checks["final_b_verified_versions_scopes_tombstones_fts"] = final_ok
        cleanup_ok = _cleanup_handle(handle)
        if cleanup_ok:
            handle = None
        checks["cleanup_ok"] = bool(cleanup_ok and _cases_recycled(ws))
        checks["source_baselines_sentinel_protected"] = bool(
            d19._hash_regular(ws.source_path) == source_sha
            and d19._hash_regular(sentinel) == sentinel_sha
            and d19._baseline_hashes(contexts) == baseline_hashes
        )
        summary = {
            "lock_busy_code": int(busy_info["code"]) if type(busy_info["code"]) is int else 0,
            "lock_elapsed_ms": int(round(lock_elapsed_ms)),
            "lock_busy_conflicts": 1 if busy_info["kind"] == "busy" else 0,
            "snapshot_code": int(snapshot_info["code"]) if type(snapshot_info["code"]) is int else 0,
            "snapshot_attempts": 1,
            "final_active_rows": int(snap_metrics["active"]),
            "final_deleted_rows": int(snap_metrics["deleted"]),
            "final_tombstones": int(snap_metrics["tombstones"]),
            "final_fts_rows": int(snap_metrics["fts_rows"]),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        for conn in (w1, w2, old_writer, new_writer):
            _close_quietly(conn)
        if handle is not None:
            _cleanup_handle(handle)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_guarded_retry(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    ws, contexts = create_conflict_workspace(owned_workspaces)
    handle: dict[str, Any] | None = None
    lock_holder = retry_writer = None
    try:
        source_sha = d19._hash_regular(ws.source_path)
        baseline_hashes = d19._baseline_hashes(contexts)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        handle = d19._create_wal_case(ws, "conflictrust")
        checks = {key: False for key in SCENARIO_CHECKS["guarded_retry_success_stale_duplicate_and_resurrection"]}
        lock_holder = _open_bound_writer(handle)
        retry_writer = _open_bound_writer(handle)
        lock_holder.execute("BEGIN IMMEDIATE")
        holder_state = {"released": False}

        def release_lock(attempt_index: int) -> None:
            if attempt_index == 1 and not holder_state["released"]:
                lock_holder.execute("ROLLBACK")
                holder_state["released"] = True

        result = _guarded_apply_generation_b(
            handle,
            retry_writer,
            max_attempts=3,
            busy_timeout=WRITER_BUSY_TIMEOUT_SECONDS,
            before_retry=release_lock,
        )
        checks["busy_conflict_then_guarded_retry_success"] = bool(
            result["committed"] is True
            and result["attempts"] == 2
            and result["busy_conflicts"] == 1
            and result["last_busy_code"] == sqlite3.SQLITE_BUSY
            and result["last_busy_name"] == "SQLITE_BUSY"
            and holder_state["released"] is True
            and not retry_writer.in_transaction
        )
        checks["reread_expected_state_before_retry"] = bool(
            _plan_state(retry_writer) == "b"
        )
        stale_count = 0
        try:
            _guarded_item_update(
                handle,
                retry_writer,
                0,
                1,
                expected_version=1,
                new_version=2,
            )
        except StaleWriteConflictError:
            stale_count += 1
        duplicate_count = 0
        try:
            _guarded_item_update(
                handle,
                retry_writer,
                0,
                1,
                expected_version=2,
                new_version=2,
            )
        except DuplicateWriteError:
            duplicate_count += 1
        try:
            _guarded_apply_generation_b(handle, retry_writer, max_attempts=1)
        except DuplicateWriteError:
            duplicate_count += 1
        resurrection_count = 0
        try:
            _guarded_item_update(
                handle,
                retry_writer,
                0,
                DELETED_ITEM_ID,
                expected_version=1,
                new_version=2,
            )
        except DeletedResurrectionError:
            resurrection_count += 1
        checks["stale_overwrite_rejected"] = bool(stale_count == 1)
        checks["duplicate_write_rejected"] = bool(duplicate_count == 2)
        checks["deleted_resurrection_rejected"] = bool(resurrection_count == 1)
        post_metrics = _guard_snapshot_metrics(retry_writer)
        checks["rejected_writes_leave_b_unchanged"] = bool(
            post_metrics["active"] == 66
            and post_metrics["deleted"] == 6
            and post_metrics["tombstones"] == 6
            and post_metrics["fts_rows"] == 66
            and post_metrics["item1_s0_version"] == 2
            and post_metrics["item1_s0_payload_ok"] is True
            and post_metrics["item1_s0_search_ok"] is True
            and post_metrics["item7_all_deleted_v2"] is True
            and post_metrics["tombstone_exact_no_dup"] is True
            and post_metrics["match_revised_s0"] == 1
            and post_metrics["match_item7_s0"] == 0
        )
        _close_quietly(lock_holder)
        lock_holder = None
        _close_quietly(retry_writer)
        retry_writer = None
        final_ok, final_metrics = _final_verify_b(
            ws, contexts, handle, "d21-retry-final"
        )
        snap_metrics = final_metrics["snap"]
        checks["no_residual_lock"] = bool(final_ok)
        checks["final_b_verified_versions_scopes_tombstones_fts"] = bool(final_ok)
        cleanup_ok = _cleanup_handle(handle)
        if cleanup_ok:
            handle = None
        checks["cleanup_ok"] = bool(cleanup_ok and _cases_recycled(ws))
        checks["source_baselines_sentinel_protected"] = bool(
            d19._hash_regular(ws.source_path) == source_sha
            and d19._hash_regular(sentinel) == sentinel_sha
            and d19._baseline_hashes(contexts) == baseline_hashes
        )
        summary = {
            "lock_busy_code": int(result["last_busy_code"]),
            "retry_attempts": int(result["attempts"]),
            "retry_busy_conflicts": int(result["busy_conflicts"]),
            "stale_rejections": int(stale_count),
            "duplicate_rejections": int(duplicate_count),
            "resurrection_rejections": int(resurrection_count),
            "final_active_rows": int(snap_metrics["active"]),
            "final_deleted_rows": int(snap_metrics["deleted"]),
            "final_tombstones": int(snap_metrics["tombstones"]),
            "final_fts_rows": int(snap_metrics["fts_rows"]),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        _close_quietly(lock_holder)
        _close_quietly(retry_writer)
        if handle is not None:
            _cleanup_handle(handle)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_budget_cancel_midfailure(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    ws, contexts = create_conflict_workspace(owned_workspaces)
    handle: dict[str, Any] | None = None
    lock_holder = retry_writer = None
    try:
        source_sha = d19._hash_regular(ws.source_path)
        baseline_hashes = d19._baseline_hashes(contexts)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        handle = d19._create_wal_case(ws, "conflictbudget")
        checks = {key: False for key in SCENARIO_CHECKS["retry_budget_cancel_midfailure_and_final_integrity"]}
        retry_writer = _open_bound_writer(handle)
        # Budget exhaustion while a real write lock remains held.
        lock_holder = _open_bound_writer(handle)
        lock_holder.execute("BEGIN IMMEDIATE")
        budget_error: RetryBudgetExhaustedError | None = None
        try:
            _guarded_apply_generation_b(
                handle,
                retry_writer,
                max_attempts=2,
                busy_timeout=WRITER_BUSY_TIMEOUT_SECONDS,
            )
        except RetryBudgetExhaustedError as exc:
            budget_error = exc
        budget_clean = not retry_writer.in_transaction
        budget_state = _guard_snapshot_metrics(retry_writer)
        lock_holder.execute("ROLLBACK")
        # Cancellation after the first real busy attempt, still lock-held.
        cancel_state = {"count": 0}

        def cancel_after_busy(stage: int) -> bool:
            cancel_state["count"] += 1
            return stage >= 1

        lock_holder.execute("BEGIN IMMEDIATE")
        cancel_error: RetryCancelledError | None = None
        try:
            _guarded_apply_generation_b(
                handle,
                retry_writer,
                max_attempts=3,
                busy_timeout=WRITER_BUSY_TIMEOUT_SECONDS,
                cancel_check=cancel_after_busy,
            )
        except RetryCancelledError as exc:
            cancel_error = exc
        cancel_clean = not retry_writer.in_transaction
        cancel_metrics = _guard_snapshot_metrics(retry_writer)
        lock_holder.execute("ROLLBACK")
        _close_quietly(lock_holder)
        lock_holder = None
        checks["budget_exhausted_without_partial_write"] = bool(
            budget_error is not None
            and budget_error.attempts == 2
            and budget_error.busy_conflicts == 2
            and budget_error.last_busy_code == sqlite3.SQLITE_BUSY
            and budget_error.last_busy_name == "SQLITE_BUSY"
            and budget_clean
            and budget_state["active"] == 72
            and budget_state["deleted"] == 0
            and budget_state["tombstones"] == 0
            and budget_state["fts_rows"] == 72
            and budget_state["item1_s0_version"] == 1
        )
        checks["cancelled_retry_without_partial_write"] = bool(
            cancel_error is not None
            and cancel_error.attempts == 1
            and cancel_error.busy_conflicts == 1
            and cancel_clean
            and cancel_state["count"] == 2
            and cancel_metrics["active"] == 72
            and cancel_metrics["deleted"] == 0
            and cancel_metrics["tombstones"] == 0
            and cancel_metrics["fts_rows"] == 72
            and cancel_metrics["item1_s0_version"] == 1
        )

        def mid_failure(stage: str) -> None:
            if stage == "after_item_update":
                raise ConflictSafetyError("injected mid-transaction failure")

        mid_raised = False
        try:
            _guarded_apply_generation_b(
                handle,
                retry_writer,
                max_attempts=1,
                busy_timeout=WRITER_BUSY_TIMEOUT_SECONDS,
                fault_hook=mid_failure,
            )
        except ConflictSafetyError:
            mid_raised = True
        mid_clean = not retry_writer.in_transaction
        mid_metrics = _guard_snapshot_metrics(retry_writer)
        checks["mid_transaction_failure_rolls_back_no_half_write"] = bool(
            mid_raised
            and mid_clean
            and mid_metrics["active"] == 72
            and mid_metrics["deleted"] == 0
            and mid_metrics["tombstones"] == 0
            and mid_metrics["fts_rows"] == 72
            and mid_metrics["item1_s0_version"] == 1
            and mid_metrics["item1_s0_payload_ok"] is False
            and mid_metrics["match_item7_s0"] == 1
            and mid_metrics["match_revised_s0"] == 0
        )
        # Retry after clean rollback/release succeeds and is independently verified.
        retry_result = _guarded_apply_generation_b(
            handle,
            retry_writer,
            max_attempts=1,
            busy_timeout=WRITER_BUSY_TIMEOUT_SECONDS,
        )
        checks["retry_after_cleanup_succeeds"] = bool(
            retry_result["committed"] is True
            and retry_result["attempts"] == 1
            and not retry_writer.in_transaction
        )
        _close_quietly(retry_writer)
        retry_writer = None
        final_ok, final_metrics = _final_verify_b(
            ws, contexts, handle, "d21-budget-final"
        )
        snap_metrics = final_metrics["snap"]
        checks["no_residual_lock"] = bool(final_ok)
        checks["final_b_verified_versions_scopes_tombstones_fts"] = bool(final_ok)
        cleanup_ok = _cleanup_handle(handle)
        if cleanup_ok:
            handle = None
        checks["cleanup_ok"] = bool(cleanup_ok and _cases_recycled(ws))
        checks["source_baselines_sentinel_protected"] = bool(
            d19._hash_regular(ws.source_path) == source_sha
            and d19._hash_regular(sentinel) == sentinel_sha
            and d19._baseline_hashes(contexts) == baseline_hashes
        )
        summary = {
            "budget_exhausted_attempts": int(budget_error.attempts if budget_error is not None else 0),
            "cancel_attempts": int(cancel_error.attempts if cancel_error is not None else 0),
            "midfailure_rollback_ok": 1 if mid_raised and mid_clean else 0,
            "final_active_rows": int(snap_metrics["active"]),
            "final_deleted_rows": int(snap_metrics["deleted"]),
            "final_tombstones": int(snap_metrics["tombstones"]),
            "final_fts_rows": int(snap_metrics["fts_rows"]),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        _close_quietly(lock_holder)
        _close_quietly(retry_writer)
        if handle is not None:
            _cleanup_handle(handle)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_competitor_conflict(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    ws, contexts = create_conflict_workspace(owned_workspaces)
    handle_update: dict[str, Any] | None = None
    handle_delete: dict[str, Any] | None = None
    lock1 = retry1 = lock2 = retry2 = probe = None
    try:
        source_sha = d19._hash_regular(ws.source_path)
        baseline_hashes = d19._baseline_hashes(contexts)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        checks = {key: False for key in SCENARIO_CHECKS["post_busy_competitor_conflict_reread"]}
        # ---- Competitor commits conflicting new version after first busy ----
        handle_update = d19._create_wal_case(ws, "compupdate")
        lock1 = _open_bound_writer(handle_update)
        retry1 = _open_bound_writer(handle_update)
        lock1.execute("BEGIN IMMEDIATE")
        update_state = {"callbacks": 0, "ran": False}
        update_error: BaseException | None = None

        def update_callback(attempt: int) -> None:
            update_state["callbacks"] += 1
            if attempt == 1 and not update_state["ran"]:
                update_state["ran"] = True
                lock1.execute("ROLLBACK")
                _competitor_update_version(handle_update, lock1)

        try:
            _guarded_apply_generation_b(
                handle_update,
                retry1,
                max_attempts=3,
                busy_timeout=WRITER_BUSY_TIMEOUT_SECONDS,
                before_retry=update_callback,
            )
        except StaleWriteConflictError as exc:
            update_error = exc
        checks["busy_then_competitor_update_reread_rejected"] = bool(
            update_state["ran"] is True
            and isinstance(update_error, StaleWriteConflictError)
            and update_state["callbacks"] == 1
            and not retry1.in_transaction
        )
        update_metrics = _guard_snapshot_metrics(lock1)
        try:
            comp_token_count = int(
                lock1.execute(
                    "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
                    "AND items_fts MATCH ?",
                    (mt.SCOPES[0][0], mt.SCOPES[0][1], "competitortoken"),
                ).fetchone()[0]
            )
            comp_row = lock1.execute(
                "SELECT version,search_text FROM items WHERE owner_id=? AND character_id=? AND item_id=1",
                mt.SCOPES[0],
            ).fetchone()
        except sqlite3.Error:
            raise ConflictSafetyError("competitor update inspection failed") from None
        checks["competitor_update_preserved"] = bool(
            update_metrics["active"] == 72
            and update_metrics["deleted"] == 0
            and update_metrics["tombstones"] == 0
            and update_metrics["fts_rows"] == 72
            and update_metrics["item1_s0_version"] == 2
            and update_metrics["item1_s0_payload_ok"] is True
            and update_metrics["item1_s0_search_ok"] is False
            and update_metrics["item1_s1_version"] == 1
            and update_metrics["item2_s0_version"] == 1
            and update_metrics["item2_s1_version"] == 1
            and update_metrics["item7_all_deleted_v2"] is False
            and update_metrics["tombstone_exact_no_dup"] is False
            and update_metrics["match_revised_s0"] == 0
            and update_metrics["match_item7_s0"] == 1
            and update_metrics["match_item7_s1"] == 1
            and comp_token_count == 1
            and comp_row == (2, "activeitem1 scope0 competitortoken")
        )
        _close_quietly(lock1)
        lock1 = None
        _close_quietly(retry1)
        retry1 = None
        # ---- Competitor commits conflicting deletion after first busy ----
        handle_delete = d19._create_wal_case(ws, "compdelete")
        lock2 = _open_bound_writer(handle_delete)
        retry2 = _open_bound_writer(handle_delete)
        lock2.execute("BEGIN IMMEDIATE")
        delete_state = {"callbacks": 0, "ran": False}
        delete_error: BaseException | None = None

        def delete_callback(attempt: int) -> None:
            delete_state["callbacks"] += 1
            if attempt == 1 and not delete_state["ran"]:
                delete_state["ran"] = True
                lock2.execute("ROLLBACK")
                _competitor_delete_item7(handle_delete, lock2)

        try:
            _guarded_apply_generation_b(
                handle_delete,
                retry2,
                max_attempts=3,
                busy_timeout=WRITER_BUSY_TIMEOUT_SECONDS,
                before_retry=delete_callback,
            )
        except StaleWriteConflictError as exc:
            delete_error = exc
        checks["busy_then_competitor_deletion_reread_rejected"] = bool(
            delete_state["ran"] is True
            and isinstance(delete_error, StaleWriteConflictError)
            and delete_state["callbacks"] == 1
            and not retry2.in_transaction
        )
        delete_metrics = _guard_snapshot_metrics(lock2)
        try:
            delete_fts = int(
                lock2.execute(
                    "SELECT COUNT(*) FROM items_fts WHERE item_id=7"
                ).fetchone()[0]
            )
            delete_tomb_rows = lock2.execute(
                "SELECT COUNT(*), COUNT(DISTINCT owner_id||'|'||character_id||'|'||item_id) "
                "FROM deletions WHERE item_id=7"
            ).fetchone()
        except sqlite3.Error:
            raise ConflictSafetyError("competitor deletion inspection failed") from None
        checks["competitor_deletion_preserved"] = bool(
            delete_metrics["active"] == 66
            and delete_metrics["deleted"] == 6
            and delete_metrics["tombstones"] == 6
            and delete_metrics["fts_rows"] == 66
            and delete_metrics["item1_s0_version"] == 1
            and delete_metrics["item1_s1_version"] == 1
            and delete_metrics["item2_s0_version"] == 1
            and delete_metrics["item2_s1_version"] == 1
            and delete_metrics["item7_all_deleted_v2"] is True
            and delete_metrics["tombstone_exact_no_dup"] is True
            and delete_metrics["match_revised_s0"] == 0
            and delete_metrics["match_item7_s0"] == 0
            and delete_metrics["match_item7_s1"] == 0
            and delete_fts == 0
            and delete_tomb_rows == (6, 6)
        )
        _close_quietly(lock2)
        lock2 = None
        _close_quietly(retry2)
        retry2 = None
        # No residual lock after rejected retry on both competitor states.
        probe = _open_bound_writer(handle_update)
        probe.execute("BEGIN IMMEDIATE")
        probe.execute("ROLLBACK")
        probe.close()
        probe = _open_bound_writer(handle_delete)
        probe.execute("BEGIN IMMEDIATE")
        probe.execute("ROLLBACK")
        probe.close()
        probe = None
        checks["no_half_write_or_residual_lock"] = bool(
            not retry1.in_transaction if retry1 is not None else True
        )
        checks["cross_scope_and_match_correct"] = bool(
            update_metrics["item1_s1_version"] == 1
            and update_metrics["item2_s0_version"] == 1
            and update_metrics["item2_s1_version"] == 1
            and update_metrics["match_active1_s0"] == 1
            and update_metrics["match_active2_s1"] == 1
            and delete_metrics["item1_s0_version"] == 1
            and delete_metrics["item2_s1_version"] == 1
            and delete_metrics["match_active1_s0"] == 1
            and delete_metrics["match_active2_s1"] == 1
        )
        # Both cases committed competitor state and retry rejection left no
        # half-written plan steps; probe lock checks were performed above.
        checks["no_half_write_or_residual_lock"] = bool(
            checks["no_half_write_or_residual_lock"]
            and update_metrics["deleted"] == 0
            and update_metrics["tombstones"] == 0
            and update_metrics["fts_rows"] == 72
            and delete_metrics["item1_s0_version"] == 1
            and delete_metrics["item2_s1_version"] == 1
            and delete_metrics["fts_rows"] == 66
        )
        cleanup_update = _cleanup_handle(handle_update)
        if cleanup_update:
            handle_update = None
        cleanup_delete = _cleanup_handle(handle_delete)
        if cleanup_delete:
            handle_delete = None
        checks["cleanup_ok"] = bool(
            cleanup_update
            and cleanup_delete
            and _cases_recycled(ws)
        )
        checks["source_baselines_sentinel_protected"] = bool(
            d19._hash_regular(ws.source_path) == source_sha
            and d19._hash_regular(sentinel) == sentinel_sha
            and d19._baseline_hashes(contexts) == baseline_hashes
        )
        summary = {
            "busy_callbacks": int(
                update_state["callbacks"] + delete_state["callbacks"]
            ),
            "competitor_update_rejections": 1 if isinstance(update_error, StaleWriteConflictError) else 0,
            "competitor_delete_rejections": 1 if isinstance(delete_error, StaleWriteConflictError) else 0,
            "competitor_update_version": int(update_metrics["item1_s0_version"]),
            "competitor_delete_tombstones": int(delete_metrics["tombstones"]),
            "competitor_update_fts_rows": int(update_metrics["fts_rows"]),
            "competitor_delete_fts_rows": int(delete_metrics["fts_rows"]),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        _close_quietly(lock1)
        _close_quietly(retry1)
        _close_quietly(lock2)
        _close_quietly(retry2)
        _close_quietly(probe)
        if handle_update is not None:
            _cleanup_handle(handle_update)
        if handle_delete is not None:
            _cleanup_handle(handle_delete)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {
            key: (False if SCENARIO_SUMMARY_TYPES[name][key] is bool else 0)
            for key in SCENARIO_SUMMARY_KEYS[name]
        },
    }


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "busy_writer_and_snapshot_upgrade_codes":
        return bool(
            summary["lock_busy_code"] == 5
            and 50 <= summary["lock_elapsed_ms"] <= 2000
            and summary["lock_busy_conflicts"] == 1
            and summary["snapshot_code"] == 517
            and summary["snapshot_attempts"] == 1
            and summary["final_active_rows"] == 66
            and summary["final_deleted_rows"] == 6
            and summary["final_tombstones"] == 6
            and summary["final_fts_rows"] == 66
        )
    if name == "guarded_retry_success_stale_duplicate_and_resurrection":
        return bool(
            summary["lock_busy_code"] == 5
            and summary["retry_attempts"] == 2
            and summary["retry_busy_conflicts"] == 1
            and summary["stale_rejections"] == 1
            and summary["duplicate_rejections"] == 2
            and summary["resurrection_rejections"] == 1
            and summary["final_active_rows"] == 66
            and summary["final_deleted_rows"] == 6
            and summary["final_tombstones"] == 6
            and summary["final_fts_rows"] == 66
        )
    if name == "retry_budget_cancel_midfailure_and_final_integrity":
        return bool(
            summary["budget_exhausted_attempts"] == 2
            and summary["cancel_attempts"] == 1
            and summary["midfailure_rollback_ok"] == 1
            and summary["final_active_rows"] == 66
            and summary["final_deleted_rows"] == 6
            and summary["final_tombstones"] == 6
            and summary["final_fts_rows"] == 66
        )
    if name == "post_busy_competitor_conflict_reread":
        return bool(
            summary["busy_callbacks"] == 2
            and summary["competitor_update_rejections"] == 1
            and summary["competitor_delete_rejections"] == 1
            and summary["competitor_update_version"] == 2
            and summary["competitor_delete_tombstones"] == 6
            and summary["competitor_update_fts_rows"] == 72
            and summary["competitor_delete_fts_rows"] == 66
        )
    return False


def validate_wal_conflict_report(report: Any) -> None:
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
        raise ConflictValidationError("report fields invalid")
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
        or not _is_numeric_value(report["duration_ms"])
        or type(report["limits"]) is not list
        or report["limits"] != list(FIXED_LIMITS)
    ):
        raise ConflictValidationError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise ConflictValidationError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise ConflictValidationError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise ConflictValidationError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise ConflictValidationError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise ConflictValidationError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            expected_type = SCENARIO_SUMMARY_TYPES[name][key]
            value = summary[key]
            if expected_type is bool:
                if type(value) is not bool:
                    raise ConflictValidationError("scenario summary bool type invalid")
            else:
                if not _is_nonneg_int(value):
                    raise ConflictValidationError("scenario summary int type invalid")
        if item["passed"] is not all(checks.values()):
            raise ConflictValidationError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise ConflictValidationError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise ConflictValidationError("report cleanup invalid")
    if report["status"] != ("ok" if all_passed and cleanup["workspace_removed"] else "failed"):
        raise ConflictValidationError("report status mismatch")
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
                "activeitem",
                "revisedtoken",
                "SELECT ",
                "sqlite",
            )
        )
    ):
        raise ConflictValidationError("report contains raw text or path")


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


def run_wal_conflict_retry_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        ("busy_writer_and_snapshot_upgrade_codes", _scenario_codes),
        ("guarded_retry_success_stale_duplicate_and_resurrection", _scenario_guarded_retry),
        ("retry_budget_cancel_midfailure_and_final_integrity", _scenario_budget_cancel_midfailure),
        ("post_busy_competitor_conflict_reread", _scenario_competitor_conflict),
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
    validate_wal_conflict_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_wal_conflict_retry_drill.py",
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
            "D21 WAL 多写者冲突与安全重试演练；仅自建合成副本，"
            "无外部路径/命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D21 冲突/重试 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D21 专项单元测试"
    )
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except CliUsageError as exc:
        report = _failure_report(exc)
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 2
    if args.command == "test":
        if getattr(args, "json", False):
            return cd.run_unittest_cli(
                HERE,
                "test_wal_conflict_retry_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_wal_conflict_retry_drill()
    except Exception as exc:  # noqa: BLE001 - sanitized failure JSON
        report = _failure_report(exc)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
