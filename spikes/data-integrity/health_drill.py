#!/usr/bin/env python3
"""D15 合成 SQLite 健康诊断、故障分类与脱敏诊断报告。

复用 D10 common_drill 的工作区/路径守卫与只读连接、D03 Workspace 与 D07 合成模型；
诊断只读取合成库元数据与 PRAGMA，不输出任何原始行内容、表/列名、异常文本或路径。
报告以无覆盖独占发布写入本次工作区 work/，失败只清理本次暂存/新目标，保护源库与
已有报告；仅操作工具自建 .runtime/life-* 工作区，不接入真实运行时。
"""
from __future__ import annotations

import argparse
import copy
import json
from datetime import datetime
import math
import os
import re
import shutil
import sqlite3
import stat
import sys
import time
import unittest
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import maintenance_drill as mt  # noqa: E402

REPORT_FORMAT = "u-aetheria.db-health-drill-report-v1"
REPORT_VERSION = 1
DIAGNOSTIC_FORMAT = "u-aetheria.db-health-report-v1"
DIAGNOSTIC_VERSION = 1
REPORT_KIND = "database_health_diagnostic"
EXPECTED_TABLES = ("maint_meta", "items", "deletions")
REPORT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
STAGING_PREFIX = ".staging-d15-"
SQLITE_TIMEOUT_SECONDS = 0.25
SQLITE_MAGIC = b"SQLite format 3\x00"
INVALID_HEADER_SIZE = 100
SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")
ALLOWED_JOURNAL_MODES = ("delete", "wal", "truncate", "persist", "memory", "off")
HEALTH_VALUES = ("healthy", "unhealthy", "rejected")
CHECK_STATUSES = ("pass", "fail", "skipped", "not_run")
CHECK_KEYS = (
    "workspace_path",
    "file_present",
    "file_header",
    "readonly_open",
    "schema_version",
    "schema_structure",
    "integrity_check",
    "foreign_key_check",
    "lock_probe",
    "source_unchanged",
)
DATABASE_KEYS = {
    "size_bytes",
    "page_count",
    "page_size",
    "schema_version",
    "expected_schema_version",
    "journal_mode",
    "table_count",
    "index_count",
    "expected_tables_missing",
    "integrity_check",
    "foreign_key_check",
    "foreign_key_violation_count",
    "wal_bytes",
    "shm_bytes",
    "source_sha256",
    "source_unchanged",
}
TOP_KEYS = {
    "format",
    "format_version",
    "synthetic_only",
    "test_only",
    "report_kind",
    "generated_at",
    "health",
    "healthy",
    "fault_count",
    "fault_categories",
    "faults",
    "checks",
    "database",
    "redaction",
}
FAULT_CATALOG: dict[str, dict[str, Any]] = {
    "unsafe_workspace_path": {
        "category": "boundary",
        "severity": "error",
        "retryable": False,
        "message_key": "health.unsafe_workspace_path",
    },
    "missing_database": {
        "category": "availability",
        "severity": "error",
        "retryable": False,
        "message_key": "health.missing_database",
    },
    "invalid_or_truncated_header": {
        "category": "corruption",
        "severity": "error",
        "retryable": False,
        "message_key": "health.invalid_or_truncated_header",
    },
    "database_corrupt": {
        "category": "corruption",
        "severity": "error",
        "retryable": False,
        "message_key": "health.database_corrupt",
    },
    "database_locked": {
        "category": "availability",
        "severity": "error",
        "retryable": True,
        "message_key": "health.database_locked",
    },
    "database_unreadable": {
        "category": "availability",
        "severity": "error",
        "retryable": False,
        "message_key": "health.database_unreadable",
    },
    "foreign_key_violation": {
        "category": "referential_integrity",
        "severity": "error",
        "retryable": False,
        "message_key": "health.foreign_key_violation",
    },
    "invalid_schema_version": {
        "category": "schema",
        "severity": "error",
        "retryable": False,
        "message_key": "health.invalid_schema_version",
    },
    "future_schema_version": {
        "category": "schema",
        "severity": "error",
        "retryable": False,
        "message_key": "health.future_schema_version",
    },
    "schema_version_mismatch": {
        "category": "schema",
        "severity": "error",
        "retryable": False,
        "message_key": "health.schema_version_mismatch",
    },
    "schema_structure_mismatch": {
        "category": "schema",
        "severity": "error",
        "retryable": False,
        "message_key": "health.schema_structure_mismatch",
    },
    "source_modified_during_diagnosis": {
        "category": "integrity",
        "severity": "error",
        "retryable": False,
        "message_key": "health.source_modified_during_diagnosis",
    },
    "unsupported_journal_mode": {
        "category": "unsupported",
        "severity": "error",
        "retryable": False,
        "message_key": "health.unsupported_journal_mode",
    },
}
SCENARIO_NAMES = (
    "healthy_diagnosis_report",
    "fault_classification",
    "unsafe_paths_and_failure_protection",
    "sensitive_content_redaction",
)


class HealthDrillError(Exception):
    """D15 诊断/演练失败（消息不进入输出报告）。"""


class HealthSafetyError(HealthDrillError):
    """路径/覆盖边界拒绝。"""


class HealthValidationError(HealthDrillError):
    """诊断请求/报告结构校验失败。"""


def _fault_obj(code: str) -> dict[str, Any]:
    spec = FAULT_CATALOG.get(code)
    if spec is None:
        raise HealthDrillError("unknown fault code")
    return {"code": code, **spec}


def _guard_database_path(
    ws: lc.Workspace, db_path: Path | str
) -> tuple[Path | None, str]:
    """逐层检查路径组件，先拒绝链接/越界，再 lstat 目标，避免穿越父级软链接。"""
    try:
        candidate = Path(db_path)
    except TypeError:
        return None, "unsafe"
    if not candidate.is_absolute():
        return None, "unsafe"
    root_abs = Path(os.path.abspath(ws.root))
    norm = Path(os.path.abspath(candidate))
    if not norm.is_relative_to(root_abs):
        return None, "unsafe"
    rel_parts = norm.relative_to(root_abs).parts
    if not rel_parts:
        return None, "unsafe"
    try:
        root_st = os.lstat(root_abs)
    except OSError:
        return None, "unsafe"
    if stat.S_ISLNK(root_st.st_mode) or not stat.S_ISDIR(root_st.st_mode):
        return None, "unsafe"
    try:
        root_real = Path(os.path.realpath(root_abs))
    except OSError:
        return None, "unsafe"
    current = root_abs
    for part in rel_parts[:-1]:
        if part in ("", ".", ".."):
            return None, "unsafe"
        current = current / part
        try:
            st = os.lstat(current)
        except FileNotFoundError:
            return None, "missing"
        except OSError:
            return None, "unsafe"
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return None, "unsafe"
        try:
            expected_real = root_real / current.relative_to(root_abs)
            if Path(os.path.realpath(current)) != expected_real:
                return None, "unsafe"
        except (OSError, ValueError):
            return None, "unsafe"
    final = root_abs.joinpath(*rel_parts)
    try:
        st = os.lstat(final)
    except FileNotFoundError:
        return None, "missing"
    except OSError:
        return None, "unsafe"
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
    ):
        return None, "unsafe"
    try:
        expected_real = root_real.joinpath(*rel_parts)
        if Path(os.path.realpath(final)) != expected_real:
            return None, "unsafe"
        guarded = cd.guard_workspace_file(
            root_abs, final, "diagnostic database", HealthSafetyError
        )
    except (OSError, ValueError, HealthSafetyError, cd.CommonDrillError):
        return None, "unsafe"
    return guarded, "ok"


def _guard_sidecars(guarded: Path) -> tuple[dict[str, int | None], str]:
    """在安全父目录内用 lstat 守卫 SQLite sidecar；符号链接/硬链接别名拒绝。"""
    sizes: dict[str, int | None] = {}
    for suffix in SIDECAR_SUFFIXES:
        sidecar = Path(str(guarded) + suffix)
        try:
            st = os.lstat(sidecar)
        except FileNotFoundError:
            sizes[suffix] = None
            continue
        except OSError:
            return sizes, "unsafe"
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
        ):
            return sizes, "unsafe"
        sizes[suffix] = int(st.st_size)
    return sizes, "ok"


def _empty_database(
    expected_schema_version: int | None,
) -> dict[str, Any]:
    return {
        "size_bytes": None,
        "page_count": None,
        "page_size": None,
        "schema_version": None,
        "expected_schema_version": expected_schema_version,
        "journal_mode": None,
        "table_count": None,
        "index_count": None,
        "expected_tables_missing": None,
        "integrity_check": "not_run",
        "foreign_key_check": "not_run",
        "foreign_key_violation_count": None,
        "wal_bytes": 0,
        "shm_bytes": 0,
        "source_sha256": None,
        "source_unchanged": None,
    }


def _build_report(
    *,
    faults: set[str],
    checks: dict[str, str],
    database: dict[str, Any],
) -> dict[str, Any]:
    fault_list = [_fault_obj(code) for code in sorted(faults)]
    if "unsafe_workspace_path" in faults:
        health = "rejected"
    elif fault_list:
        health = "unhealthy"
    else:
        health = "healthy"
    return {
        "format": DIAGNOSTIC_FORMAT,
        "format_version": DIAGNOSTIC_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "report_kind": REPORT_KIND,
        "generated_at": cd.utc_now(),
        "health": health,
        "healthy": health == "healthy",
        "fault_count": len(fault_list),
        "fault_categories": sorted({fault["category"] for fault in fault_list}),
        "faults": fault_list,
        "checks": checks,
        "database": database,
        "redaction": {
            "policy": "metadata_only_no_raw_content_no_paths",
            "raw_table_content_exported": False,
            "absolute_paths_exported": False,
            "sql_or_exception_text_exported": False,
        },
    }


def _classify_sqlite_error(exc: sqlite3.Error) -> str:
    text = str(exc).lower()
    if "locked" in text or "busy" in text:
        return "database_locked"
    if any(
        token in text
        for token in (
            "not a database",
            "malformed",
            "disk image",
            "corrupt",
            "encrypted",
        )
    ):
        return "database_corrupt"
    return "database_unreadable"


def diagnose_database(
    ws: lc.Workspace,
    db_path: Path | str,
    *,
    expected_schema_version: int | None = None,
    expected_tables: tuple[str, ...] | list[str] | None = None,
    sqlite_timeout: float = SQLITE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """只读诊断合成工作区内数据库，返回强制脱敏的分类报告。"""
    if expected_schema_version is not None and (
        not cd.is_int(expected_schema_version) or expected_schema_version < 0
    ):
        raise HealthValidationError("invalid expected schema version")
    expected_table_tuple: tuple[str, ...] | None = None
    if expected_tables is not None:
        if not isinstance(expected_tables, (tuple, list)) or len(expected_tables) > 32:
            raise HealthValidationError("invalid expected tables")
        names: list[str] = []
        for name in expected_tables:
            if (
                not isinstance(name, str)
                or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name)
                or name in names
            ):
                raise HealthValidationError("invalid expected table name")
            names.append(name)
        expected_table_tuple = tuple(names)
    if (
        not isinstance(sqlite_timeout, (int, float))
        or isinstance(sqlite_timeout, bool)
        or not math.isfinite(float(sqlite_timeout))
        or sqlite_timeout <= 0
        or sqlite_timeout > 5.0
    ):
        raise HealthValidationError("invalid diagnostic timeout")

    faults: set[str] = set()
    checks = {key: "not_run" for key in CHECK_KEYS}
    database = _empty_database(expected_schema_version)
    guarded, state = _guard_database_path(ws, db_path)
    if state == "unsafe":
        checks["workspace_path"] = "fail"
        faults.add("unsafe_workspace_path")
        return _build_report(faults=faults, checks=checks, database=database)
    if state == "missing" or guarded is None:
        checks["workspace_path"] = "pass"
        checks["file_present"] = "fail"
        faults.add("missing_database")
        return _build_report(faults=faults, checks=checks, database=database)
    checks["workspace_path"] = "pass"
    checks["file_present"] = "pass"
    sidecars, sidecar_state = _guard_sidecars(guarded)
    if sidecar_state == "unsafe":
        checks["workspace_path"] = "fail"
        faults.add("unsafe_workspace_path")
        return _build_report(faults=faults, checks=checks, database=database)
    try:
        st = os.lstat(guarded)
        database["size_bytes"] = int(st.st_size)
        database["wal_bytes"] = sidecars.get("-wal") or 0
        database["shm_bytes"] = sidecars.get("-shm") or 0
        source_sha_before = cd.sha256_file(guarded)
    except OSError:
        faults.add("database_unreadable")
        return _build_report(faults=faults, checks=checks, database=database)
    database["source_sha256"] = source_sha_before

    header = b""
    try:
        with open(guarded, "rb") as handle:
            header = handle.read(100)
    except OSError:
        header = b""
    header_ok = bool(
        database["size_bytes"] is not None
        and database["size_bytes"] >= INVALID_HEADER_SIZE
        and len(header) >= 20
        and header[: len(SQLITE_MAGIC)] == SQLITE_MAGIC
    )
    if not header_ok:
        checks["file_header"] = "fail"
        faults.add("invalid_or_truncated_header")
    else:
        checks["file_header"] = "pass"
        wal_header = header[18] == 2 or header[19] == 2
        sidecar_present = any(value is not None for value in sidecars.values())
        if wal_header or sidecar_present:
            # Synthetic scope supports only clean rollback-journal databases with
            # no sidecars. Refuse before SQLite can create/open -wal/-shm/-journal.
            checks["readonly_open"] = "skipped"
            faults.add("unsupported_journal_mode")
        else:
            conn: sqlite3.Connection | None = None
            phase = "open"
            try:
                conn = cd.connect_readonly(guarded, timeout=float(sqlite_timeout))
                checks["readonly_open"] = "pass"
                phase = "schema_version"
                version_row = conn.execute("PRAGMA user_version").fetchone()
                if version_row is None or not cd.is_int(int(version_row[0])):
                    raise sqlite3.DatabaseError("invalid schema version")
                actual_version = int(version_row[0])
                database["schema_version"] = actual_version
                if actual_version < 0:
                    checks["schema_version"] = "fail"
                    faults.add("invalid_schema_version")
                elif expected_schema_version is None:
                    checks["schema_version"] = "pass"
                elif actual_version == expected_schema_version:
                    checks["schema_version"] = "pass"
                else:
                    checks["schema_version"] = "fail"
                    faults.add(
                        "future_schema_version"
                        if actual_version > expected_schema_version
                        else "schema_version_mismatch"
                    )
                phase = "schema_inventory"
                mode_row = conn.execute("PRAGMA journal_mode").fetchone()
                journal_mode = str(mode_row[0]).lower() if mode_row else "unknown"
                database["journal_mode"] = (
                    journal_mode if journal_mode in ALLOWED_JOURNAL_MODES else "unknown"
                )
                page_count_row = conn.execute("PRAGMA page_count").fetchone()
                page_size_row = conn.execute("PRAGMA page_size").fetchone()
                page_count = int(page_count_row[0]) if page_count_row else 0
                page_size = int(page_size_row[0]) if page_size_row else 0
                database["page_count"] = page_count if page_count >= 0 else None
                database["page_size"] = page_size if page_size > 0 else None
                tables = [
                    str(row[0])
                    for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table' "
                        "AND name NOT LIKE 'sqlite_%'"
                    ).fetchall()
                ]
                index_count = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM sqlite_master WHERE type='index' "
                        "AND name NOT LIKE 'sqlite_%'"
                    ).fetchone()[0]
                )
                database["table_count"] = len(tables)
                database["index_count"] = index_count
                if expected_table_tuple is None:
                    checks["schema_structure"] = "not_run"
                else:
                    table_set = set(tables)
                    missing = [
                        name for name in expected_table_tuple if name not in table_set
                    ]
                    database["expected_tables_missing"] = len(missing)
                    if missing:
                        checks["schema_structure"] = "fail"
                        faults.add("schema_structure_mismatch")
                    else:
                        checks["schema_structure"] = "pass"
                phase = "integrity_check"
                integrity_rows = [
                    str(row[0])
                    for row in conn.execute("PRAGMA integrity_check").fetchall()
                ]
                if integrity_rows == ["ok"]:
                    checks["integrity_check"] = "pass"
                    database["integrity_check"] = "ok"
                else:
                    checks["integrity_check"] = "fail"
                    database["integrity_check"] = "failed"
                    faults.add("database_corrupt")
                phase = "foreign_key_check"
                fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
                if not fk_rows:
                    checks["foreign_key_check"] = "pass"
                    database["foreign_key_check"] = "ok"
                    database["foreign_key_violation_count"] = 0
                else:
                    checks["foreign_key_check"] = "fail"
                    database["foreign_key_check"] = "failed"
                    database["foreign_key_violation_count"] = len(fk_rows)
                    faults.add("foreign_key_violation")
                checks["lock_probe"] = "pass"
            except sqlite3.Error as exc:
                code = _classify_sqlite_error(exc)
                faults.add(code)
                if code == "database_locked":
                    checks["lock_probe"] = "fail"
                if phase == "open":
                    checks["readonly_open"] = "fail"
                elif phase == "schema_version":
                    checks["schema_version"] = "fail"
                elif phase == "schema_inventory":
                    if checks["schema_structure"] == "not_run":
                        checks["schema_structure"] = "fail"
                elif phase == "integrity_check":
                    checks["integrity_check"] = "fail"
                    database["integrity_check"] = "failed"
                elif phase == "foreign_key_check":
                    checks["foreign_key_check"] = "fail"
                    database["foreign_key_check"] = "failed"
            finally:
                if conn is not None:
                    conn.close()
    try:
        source_sha_after = cd.sha256_file(guarded)
        unchanged = source_sha_after == source_sha_before
    except OSError:
        unchanged = False
    database["source_unchanged"] = unchanged
    if unchanged:
        checks["source_unchanged"] = "pass"
    else:
        checks["source_unchanged"] = "fail"
        faults.add("source_modified_during_diagnosis")
    return _build_report(faults=faults, checks=checks, database=database)


def _validate_diagnostic_report_inner(report: Any) -> None:
    if type(report) is not dict or set(report) != TOP_KEYS:
        raise HealthValidationError("report fields invalid")
    if (
        type(report["format"]) is not str
        or report["format"] != DIAGNOSTIC_FORMAT
        or type(report["format_version"]) is not int
        or report["format_version"] != DIAGNOSTIC_VERSION
        or report["synthetic_only"] is not True
        or report["test_only"] is not True
        or type(report["report_kind"]) is not str
        or report["report_kind"] != REPORT_KIND
    ):
        raise HealthValidationError("report header invalid")
    created = report["generated_at"]
    if (
        type(created) is not str
        or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", created)
    ):
        raise HealthValidationError("report timestamp format invalid")
    try:
        datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise HealthValidationError("report timestamp calendar invalid") from exc
    health = report["health"]
    if type(health) is not str or health not in HEALTH_VALUES:
        raise HealthValidationError("report health invalid")
    healthy = report["healthy"]
    if type(healthy) is not bool or healthy is not (health == "healthy"):
        raise HealthValidationError("report health flag mismatch")
    faults = report["faults"]
    if type(faults) is not list:
        raise HealthValidationError("report faults invalid")
    codes: list[str] = []
    for fault in faults:
        if type(fault) is not dict or set(fault) != {
            "code",
            "category",
            "severity",
            "retryable",
            "message_key",
        }:
            raise HealthValidationError("report fault fields invalid")
        code = fault["code"]
        if type(code) is not str or code not in FAULT_CATALOG:
            raise HealthValidationError("report fault code invalid")
        spec = FAULT_CATALOG[code]
        if (
            type(fault["category"]) is not str
            or fault["category"] != spec["category"]
            or type(fault["severity"]) is not str
            or fault["severity"] != spec["severity"]
            or type(fault["retryable"]) is not bool
            or fault["retryable"] is not spec["retryable"]
            or type(fault["message_key"]) is not str
            or fault["message_key"] != spec["message_key"]
        ):
            raise HealthValidationError("report fault values invalid")
        codes.append(code)
    if codes != sorted(set(codes)):
        raise HealthValidationError("report faults ordering invalid")
    fault_count = report["fault_count"]
    if type(fault_count) is not int or fault_count != len(faults):
        raise HealthValidationError("report fault count invalid")
    categories = report["fault_categories"]
    if (
        type(categories) is not list
        or any(type(item) is not str for item in categories)
        or categories != sorted({FAULT_CATALOG[code]["category"] for code in codes})
    ):
        raise HealthValidationError("report fault categories invalid")
    checks = report["checks"]
    if type(checks) is not dict or set(checks) != set(CHECK_KEYS):
        raise HealthValidationError("report checks fields invalid")
    for value in checks.values():
        if type(value) is not str or value not in CHECK_STATUSES:
            raise HealthValidationError("report check status invalid")
    database = report["database"]
    if type(database) is not dict or set(database) != DATABASE_KEYS:
        raise HealthValidationError("report database fields invalid")
    for key in (
        "size_bytes",
        "page_count",
        "page_size",
        "expected_schema_version",
        "table_count",
        "index_count",
        "expected_tables_missing",
        "foreign_key_violation_count",
        "wal_bytes",
        "shm_bytes",
    ):
        value = database[key]
        if value is not None and (type(value) is not int or value < 0):
            raise HealthValidationError("report database count invalid")
    schema_version = database["schema_version"]
    if schema_version is not None and type(schema_version) is not int:
        raise HealthValidationError("report schema version type invalid")
    journal_mode = database["journal_mode"]
    if journal_mode is not None and (
        type(journal_mode) is not str
        or journal_mode not in (*ALLOWED_JOURNAL_MODES, "unknown")
    ):
        raise HealthValidationError("report journal mode invalid")
    for key in ("integrity_check", "foreign_key_check"):
        value = database[key]
        if type(value) is not str or value not in ("ok", "failed", "not_run"):
            raise HealthValidationError("report db check invalid")
    source_sha = database["source_sha256"]
    if source_sha is not None and (
        type(source_sha) is not str
        or not re.fullmatch(r"[0-9a-f]{64}", source_sha)
    ):
        raise HealthValidationError("report source digest invalid")
    source_unchanged = database["source_unchanged"]
    if source_unchanged is not None and type(source_unchanged) is not bool:
        raise HealthValidationError("report source flag invalid")
    redaction = report["redaction"]
    if type(redaction) is not dict or set(redaction) != {
        "policy",
        "raw_table_content_exported",
        "absolute_paths_exported",
        "sql_or_exception_text_exported",
    }:
        raise HealthValidationError("report redaction fields invalid")
    if (
        type(redaction["policy"]) is not str
        or redaction["policy"] != "metadata_only_no_raw_content_no_paths"
        or redaction["raw_table_content_exported"] is not False
        or redaction["absolute_paths_exported"] is not False
        or redaction["sql_or_exception_text_exported"] is not False
    ):
        raise HealthValidationError("report redaction values invalid")
    if database["page_size"] is not None and database["page_size"] <= 0:
        raise HealthValidationError("report page size invalid")
    if database["page_count"] is not None and database["page_count"] <= 0:
        raise HealthValidationError("report page count invalid")
    try:
        serialized = json.dumps(
            report, ensure_ascii=False, sort_keys=True, allow_nan=False
        )
    except (TypeError, ValueError, OverflowError) as exc:
        raise HealthValidationError("report not strictly serializable") from exc
    if any(token in serialized for token in ("/", "\\", "\x00")):
        raise HealthValidationError("report contains path/control characters")
    code_set = set(codes)
    # Health/faults/checks/database cross-consistency.
    if health == "healthy":
        if codes or fault_count != 0:
            raise HealthValidationError("healthy report has faults")
        if any(value == "fail" for value in checks.values()):
            raise HealthValidationError("healthy report has failed checks")
        for key in (
            "workspace_path",
            "file_present",
            "file_header",
            "readonly_open",
            "schema_version",
            "integrity_check",
            "foreign_key_check",
            "lock_probe",
            "source_unchanged",
        ):
            if checks[key] != "pass":
                raise HealthValidationError("healthy report missing passed check")
        if checks["schema_structure"] not in ("pass", "not_run"):
            raise HealthValidationError("healthy report schema structure check invalid")
        if (
            source_unchanged is not True
            or type(source_sha) is not str
            or database["integrity_check"] != "ok"
            or database["foreign_key_check"] != "ok"
            or database["foreign_key_violation_count"] != 0
            or type(schema_version) is not int
            or schema_version < 0
            or database["journal_mode"] not in ALLOWED_JOURNAL_MODES
            or database["size_bytes"] is None
            or database["page_count"] is None
            or database["page_size"] is None
            or database["table_count"] is None
            or database["index_count"] is None
        ):
            raise HealthValidationError("healthy report metadata inconsistent")
        if checks["schema_structure"] == "pass":
            if database["expected_tables_missing"] != 0:
                raise HealthValidationError("healthy schema table mismatch")
        elif database["expected_tables_missing"] is not None:
            raise HealthValidationError("healthy schema table count inconsistent")
    elif health == "rejected":
        if codes != ["unsafe_workspace_path"]:
            raise HealthValidationError("rejected report faults invalid")
        if (
            checks["workspace_path"] != "fail"
            or checks["file_present"] not in ("not_run", "pass")
            or checks["file_header"] != "not_run"
            or checks["readonly_open"] != "not_run"
            or checks["integrity_check"] != "not_run"
            or checks["foreign_key_check"] != "not_run"
            or checks["source_unchanged"] != "not_run"
            or database["size_bytes"] is not None
            or source_sha is not None
            or source_unchanged is not None
            or database["integrity_check"] != "not_run"
            or database["foreign_key_check"] != "not_run"
        ):
            raise HealthValidationError("rejected report state inconsistent")
    else:
        if not codes or "unsafe_workspace_path" in codes:
            raise HealthValidationError("unhealthy report faults invalid")
        if checks["workspace_path"] != "pass":
            raise HealthValidationError("unhealthy report workspace path check invalid")
    # Fault-specific consistency.
    if "missing_database" in code_set:
        if (
            checks["file_present"] != "fail"
            or database["size_bytes"] is not None
            or source_sha is not None
            or source_unchanged is not None
            or checks["file_header"] != "not_run"
            or checks["readonly_open"] != "not_run"
            or checks["source_unchanged"] != "not_run"
        ):
            raise HealthValidationError("missing database report inconsistent")
    elif checks["file_present"] == "fail":
        raise HealthValidationError("file_present fail without missing fault")
    if "invalid_or_truncated_header" in code_set:
        if (
            checks["file_header"] != "fail"
            or checks["readonly_open"] != "not_run"
            or checks["integrity_check"] != "not_run"
            or checks["foreign_key_check"] != "not_run"
        ):
            raise HealthValidationError("invalid header report inconsistent")
    elif checks["file_header"] == "fail":
        raise HealthValidationError("file_header fail without header fault")
    if "unsupported_journal_mode" in code_set:
        if (
            checks["file_header"] != "pass"
            or checks["readonly_open"] != "skipped"
            or checks["integrity_check"] != "not_run"
            or checks["foreign_key_check"] != "not_run"
            or database["integrity_check"] != "not_run"
            or database["foreign_key_check"] != "not_run"
        ):
            raise HealthValidationError("unsupported journal report inconsistent")
    elif checks["readonly_open"] == "skipped":
        raise HealthValidationError("readonly skipped without unsupported fault")
    if "database_locked" in code_set:
        if checks["lock_probe"] != "fail":
            raise HealthValidationError("locked report lock probe inconsistent")
    elif checks["lock_probe"] == "fail":
        raise HealthValidationError("lock probe fail without locked fault")
    if "database_unreadable" in code_set:
        if checks["file_present"] != "pass":
            raise HealthValidationError("unreadable database report inconsistent")
    # Schema version and expected table consistency.
    if type(schema_version) is int and schema_version < 0:
        if "invalid_schema_version" not in code_set or checks["schema_version"] != "fail":
            raise HealthValidationError("negative schema version inconsistency")
    elif "invalid_schema_version" in code_set:
        raise HealthValidationError("invalid schema fault without negative version")
    expected_version = database["expected_schema_version"]
    if type(schema_version) is int and schema_version >= 0:
        if expected_version is not None:
            if schema_version > expected_version:
                if (
                    "future_schema_version" not in code_set
                    or checks["schema_version"] != "fail"
                ):
                    raise HealthValidationError("future schema version inconsistency")
            elif schema_version < expected_version:
                if (
                    "schema_version_mismatch" not in code_set
                    or checks["schema_version"] != "fail"
                    or "future_schema_version" in code_set
                ):
                    raise HealthValidationError("schema version mismatch inconsistency")
            else:
                if (
                    any(
                        code in code_set
                        for code in (
                            "future_schema_version",
                            "schema_version_mismatch",
                            "invalid_schema_version",
                        )
                    )
                    or checks["schema_version"] != "pass"
                ):
                    raise HealthValidationError("matching schema version flagged")
        else:
            if (
                any(
                    code in code_set
                    for code in (
                        "future_schema_version",
                        "schema_version_mismatch",
                        "invalid_schema_version",
                    )
                )
                or checks["schema_version"] != "pass"
            ):
                raise HealthValidationError("valid schema version flagged")
    elif type(schema_version) is int:
        # Negative schema_version classification already checked above.
        pass
    else:
        if any(
            code in code_set
            for code in (
                "future_schema_version",
                "schema_version_mismatch",
                "invalid_schema_version",
            )
        ):
            raise HealthValidationError("schema fault without schema version")
        if checks["schema_version"] == "pass":
            raise HealthValidationError("schema version pass without value")
    table_missing = database["expected_tables_missing"]
    if "schema_structure_mismatch" in code_set:
        if (
            checks["schema_structure"] != "fail"
            or type(table_missing) is not int
            or table_missing < 1
        ):
            raise HealthValidationError("schema structure report inconsistent")
    elif type(table_missing) is int and table_missing > 0:
        raise HealthValidationError("missing tables without schema structure fault")
    if table_missing == 0 and checks["schema_structure"] != "pass":
        raise HealthValidationError("zero missing tables check mismatch")
    if checks["schema_structure"] == "pass" and table_missing != 0:
        raise HealthValidationError("schema structure pass count mismatch")
    if checks["schema_structure"] == "not_run" and table_missing is not None:
        raise HealthValidationError("schema structure not_run count mismatch")
    if checks["schema_structure"] == "fail":
        if "schema_structure_mismatch" not in code_set and not (
            code_set & {"database_corrupt", "database_locked", "database_unreadable"}
        ):
            raise HealthValidationError("schema structure fail without cause")
    # Integrity / foreign-key metadata consistency.
    if checks["integrity_check"] == "fail" or database["integrity_check"] == "failed":
        if (
            checks["integrity_check"] != "fail"
            or database["integrity_check"] != "failed"
            or not (
                code_set
                & {"database_corrupt", "database_locked", "database_unreadable"}
            )
        ):
            raise HealthValidationError("integrity failure report inconsistent")
    if checks["integrity_check"] == "pass" and database["integrity_check"] != "ok":
        raise HealthValidationError("integrity pass metadata mismatch")
    if database["integrity_check"] == "ok" and checks["integrity_check"] != "pass":
        raise HealthValidationError("integrity ok check mismatch")
    if "database_corrupt" in code_set:
        if not (
            checks["integrity_check"] == "fail"
            or checks["readonly_open"] == "fail"
            or checks["schema_version"] == "fail"
            or checks["schema_structure"] == "fail"
            or checks["foreign_key_check"] == "fail"
        ):
            raise HealthValidationError("corrupt report lacks failed check")
    fk_failed = (
        checks["foreign_key_check"] == "fail"
        or database["foreign_key_check"] == "failed"
        or (
            type(database["foreign_key_violation_count"]) is int
            and database["foreign_key_violation_count"] > 0
        )
    )
    if fk_failed:
        if "foreign_key_violation" in code_set:
            if (
                checks["foreign_key_check"] != "fail"
                or database["foreign_key_check"] != "failed"
                or type(database["foreign_key_violation_count"]) is not int
                or database["foreign_key_violation_count"] < 1
            ):
                raise HealthValidationError(
                    "foreign key failure report inconsistent"
                )
        elif code_set & {
            "database_corrupt",
            "database_locked",
            "database_unreadable",
        }:
            if (
                checks["foreign_key_check"] != "fail"
                or database["foreign_key_check"] not in ("failed", "not_run")
                or database["foreign_key_violation_count"] is not None
            ):
                raise HealthValidationError(
                    "corrupt/locked/unreadable foreign key probe inconsistent"
                )
        else:
            raise HealthValidationError(
                "foreign key failure without fault"
            )
    elif "foreign_key_violation" in code_set:
        raise HealthValidationError("foreign key fault without failure metadata")
    if database["foreign_key_check"] == "ok":
        if (
            checks["foreign_key_check"] != "pass"
            or database["foreign_key_violation_count"] != 0
        ):
            raise HealthValidationError("foreign key ok metadata mismatch")
    elif database["foreign_key_check"] == "not_run":
        if checks["foreign_key_check"] != "not_run":
            raise HealthValidationError("foreign key not_run check mismatch")
    if checks["foreign_key_check"] == "pass":
        if (
            database["foreign_key_check"] != "ok"
            or database["foreign_key_violation_count"] != 0
        ):
            raise HealthValidationError("foreign key pass metadata mismatch")
    # Source protection consistency.
    if source_unchanged is True:
        if checks["source_unchanged"] != "pass" or type(source_sha) is not str:
            raise HealthValidationError("source unchanged metadata inconsistent")
    elif source_unchanged is False:
        if (
            checks["source_unchanged"] != "fail"
            or "source_modified_during_diagnosis" not in code_set
        ):
            raise HealthValidationError("source modified report inconsistent")
    else:
        if checks["source_unchanged"] != "not_run" or source_sha is not None:
            raise HealthValidationError("source unverified metadata inconsistent")
        if "source_modified_during_diagnosis" in code_set:
            raise HealthValidationError("source modified fault without flag")
    if "source_modified_during_diagnosis" in code_set and source_unchanged is not False:
        raise HealthValidationError("source modified fault metadata mismatch")


def validate_diagnostic_report(report: Any) -> None:
    """严格校验报告类型、时间、枚举与健康/故障/检查/数据库一致性。"""
    try:
        _validate_diagnostic_report_inner(report)
    except HealthValidationError:
        raise
    except Exception as exc:
        raise HealthValidationError("invalid diagnostic report structure") from exc


def write_diagnostic_report(
    ws: lc.Workspace,
    name: str,
    report: dict[str, Any],
    *,
    fault_hook: Callable[[str], None] | None = None,
) -> Path:
    """独占无覆盖发布脱敏诊断报告；只回收本次实际创建且身份相同的普通暂存文件。"""
    if not isinstance(name, str) or not REPORT_NAME_RE.fullmatch(name):
        raise HealthValidationError("invalid report name")
    validate_diagnostic_report(report)
    target = ws.work_root / f"diagnostic-{name}.json"
    target = cd.guard_direct_child_target(
        ws.root,
        ws.work_root,
        target,
        HealthSafetyError,
        sidecar_suffixes=(),
    )
    data = cd.json_bytes(report)
    staging = ws.work_root / f"{STAGING_PREFIX}report-{name}.json"
    created_identity: tuple[int, int] | None = None
    published = False
    try:
        try:
            fd = os.open(
                staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
            )
        except FileExistsError as exc:
            raise HealthSafetyError("diagnostic report staging collision") from exc
        except OSError as exc:
            raise HealthSafetyError("diagnostic report staging unavailable") from exc
        try:
            created_stat = os.fstat(fd)
            if not stat.S_ISREG(created_stat.st_mode):
                raise HealthSafetyError("diagnostic report staging not regular")
            created_identity = (created_stat.st_dev, created_stat.st_ino)
            with os.fdopen(fd, "wb") as handle:
                fd = -1
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
            raise
        if fault_hook is not None:
            fault_hook("after_staging_write")
        # Verify our exclusive regular file still exists at staging with original
        # identity, no alias and unchanged content before linking it.
        try:
            staging_stat = os.lstat(staging)
            target = cd.guard_direct_child_target(
                ws.root,
                ws.work_root,
                target,
                HealthSafetyError,
                sidecar_suffixes=(),
            )
        except OSError as exc:
            raise HealthSafetyError("diagnostic report staging missing") from exc
        if (
            stat.S_ISLNK(staging_stat.st_mode)
            or not stat.S_ISREG(staging_stat.st_mode)
            or staging_stat.st_nlink != 1
            or (staging_stat.st_dev, staging_stat.st_ino) != created_identity
        ):
            raise HealthSafetyError("diagnostic report staging replaced or aliased")
        try:
            staged_bytes = staging.read_bytes()
        except OSError as exc:
            raise HealthSafetyError("diagnostic report staging unreadable") from exc
        if staged_bytes != data:
            raise HealthSafetyError("diagnostic report staging content changed")
        try:
            cd.publish_hardlink_no_overwrite(staging, target)
        except FileExistsError as exc:
            raise HealthSafetyError(
                "refusing to overwrite existing diagnostic report"
            ) from exc
        published = True
        try:
            target_stat = os.lstat(target)
            staging_link_stat = os.lstat(staging)
        except OSError as exc:
            raise HealthDrillError("published diagnostic link unavailable") from exc
        if (
            stat.S_ISLNK(target_stat.st_mode)
            or not stat.S_ISREG(target_stat.st_mode)
            or stat.S_ISLNK(staging_link_stat.st_mode)
            or not stat.S_ISREG(staging_link_stat.st_mode)
            or (target_stat.st_dev, target_stat.st_ino) != created_identity
            or (staging_link_stat.st_dev, staging_link_stat.st_ino)
            != created_identity
            or target_stat.st_nlink != 2
            or staging_link_stat.st_nlink != 2
        ):
            raise HealthSafetyError("published report link identity mismatch")
        os.unlink(staging)
        cd.fsync_dir(ws.work_root)
        try:
            final_stat = os.lstat(target)
        except OSError as exc:
            raise HealthDrillError("published diagnostic report missing") from exc
        if (
            stat.S_ISLNK(final_stat.st_mode)
            or not stat.S_ISREG(final_stat.st_mode)
            or final_stat.st_nlink != 1
            or (final_stat.st_dev, final_stat.st_ino) != created_identity
        ):
            raise HealthSafetyError("published diagnostic report changed")
        try:
            final_bytes = target.read_bytes()
        except OSError as exc:
            raise HealthDrillError("published diagnostic report unreadable") from exc
        if final_bytes != data:
            raise HealthDrillError("published diagnostic report content mismatch")
        parsed = cd.strict_json_loads(final_bytes.decode("utf-8"))
        validate_diagnostic_report(parsed)
        if parsed != report:
            raise HealthDrillError("published diagnostic report mismatch")
        if fault_hook is not None:
            fault_hook("after_publish")
        return target
    except BaseException:
        if published and created_identity is not None:
            try:
                target_stat = os.lstat(target)
                if (
                    stat.S_ISREG(target_stat.st_mode)
                    and not stat.S_ISLNK(target_stat.st_mode)
                    and (target_stat.st_dev, target_stat.st_ino)
                    == created_identity
                ):
                    os.unlink(target)
                    cd.fsync_dir(ws.work_root)
            except OSError:
                pass
        if created_identity is not None:
            # Only reclaim the regular staging inode we exclusively created and
            # that is still an unaliased ordinary file at the staging path.
            try:
                staging_stat = os.lstat(staging)
                if (
                    stat.S_ISREG(staging_stat.st_mode)
                    and not stat.S_ISLNK(staging_stat.st_mode)
                    and staging_stat.st_nlink == 1
                    and (staging_stat.st_dev, staging_stat.st_ino)
                    == created_identity
                ):
                    os.unlink(staging)
            except OSError:
                pass
        raise


def create_health_workspace(
    *, item_count_per_scope: int = 12, deleted_every: int = 7
) -> lc.Workspace:
    ws = lc.Workspace.create()
    try:
        mt.create_synthetic_source(
            ws,
            item_count_per_scope=item_count_per_scope,
            deleted_every=deleted_every,
            with_fts=False,
        )
        return ws
    except BaseException:
        ws.cleanup()
        raise


def copy_health_case(ws: lc.Workspace, name: str) -> Path:
    if not isinstance(name, str) or not REPORT_NAME_RE.fullmatch(name):
        raise HealthValidationError("invalid case name")
    target = ws.work_root / f"case-{name}.sqlite3"
    target = cd.guard_direct_child_target(
        ws.root, ws.work_root, target, HealthSafetyError, sidecar_suffixes=()
    )
    shutil.copyfile(ws.source_path, target)
    cd.fsync_file(target)
    return target


def _write_synthetic_case(
    ws: lc.Workspace, name: str, mutate: Callable[[sqlite3.Connection], None]
) -> Path:
    path = copy_health_case(ws, name)
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        mutate(conn)
    finally:
        conn.close()
    cd.fsync_file(path)
    return path


def _cleanup_info(ws: lc.Workspace) -> dict[str, Any]:
    return {
        "workspace_removed": not os.path.lexists(ws.root),
        "cleanup_scope": "current_workspace_only",
    }


def _fault_codes(report: dict[str, Any]) -> list[str]:
    return [fault["code"] for fault in report["faults"]]


def _scenario_healthy(ws: lc.Workspace) -> dict[str, Any]:
    source_sha = cd.sha256_file(ws.source_path)
    diag = diagnose_database(
        ws,
        ws.source_path,
        expected_schema_version=1,
        expected_tables=EXPECTED_TABLES,
    )
    validate_diagnostic_report(diag)
    checks = {
        "health_healthy": diag["health"] == "healthy" and diag["healthy"] is True,
        "no_faults": diag["faults"] == [] and diag["fault_count"] == 0,
        "checks_passed": all(
            diag["checks"][key] in ("pass", "not_run")
            for key in CHECK_KEYS
        )
        and diag["checks"]["integrity_check"] == "pass"
        and diag["checks"]["foreign_key_check"] == "pass"
        and diag["checks"]["schema_structure"] == "pass"
        and diag["checks"]["source_unchanged"] == "pass",
        "schema_version_ok": diag["database"]["schema_version"] == 1
        and diag["database"]["expected_schema_version"] == 1,
        "counts_ok": diag["database"]["table_count"] == 3
        and diag["database"]["index_count"] >= 2
        and diag["database"]["expected_tables_missing"] == 0,
        "integrity_fk_ok": diag["database"]["integrity_check"] == "ok"
        and diag["database"]["foreign_key_check"] == "ok",
        "redaction_flags_false": diag["redaction"]
        == {
            "policy": "metadata_only_no_raw_content_no_paths",
            "raw_table_content_exported": False,
            "absolute_paths_exported": False,
            "sql_or_exception_text_exported": False,
        },
        "source_unchanged": cd.sha256_file(ws.source_path) == source_sha
        and diag["database"]["source_unchanged"] is True,
    }
    report_path = write_diagnostic_report(ws, "healthy-report", diag)
    file_sha = cd.sha256_file(report_path)
    validate_diagnostic_report(
        cd.strict_json_loads(report_path.read_text(encoding="utf-8"))
    )
    overwritten = False
    try:
        write_diagnostic_report(ws, "healthy-report", diag)
    except HealthDrillError:
        overwritten = True
    checks["report_published_valid"] = report_path.is_file()
    checks["report_overwrite_refused"] = overwritten and cd.sha256_file(
        report_path
    ) == file_sha
    checks["source_still_unchanged"] = cd.sha256_file(ws.source_path) == source_sha
    return {"passed": all(checks.values()), "checks": checks}


def _scenario_fault_classification(ws: lc.Workspace) -> dict[str, Any]:
    checks: dict[str, bool] = {}
    seen_diags: list[dict[str, Any]] = []
    source_sha = cd.sha256_file(ws.source_path)

    def check_variant(
        label: str,
        path: Path,
        expected_code: str,
        expected_category: str,
        *,
        expected_retryable: bool = False,
        expected_tables: tuple[str, ...] | None = EXPECTED_TABLES,
    ) -> None:
        diag = diagnose_database(
            ws,
            path,
            expected_schema_version=1,
            expected_tables=expected_tables,
        )
        validate_diagnostic_report(diag)
        seen_diags.append(diag)
        codes = _fault_codes(diag)
        checks[label] = bool(
            expected_code in codes
            and diag["health"] == "unhealthy"
            and diag["healthy"] is False
            and diag["database"]["source_unchanged"] in (True, None)
            and any(
                fault["code"] == expected_code
                and fault["category"] == expected_category
                and fault["retryable"] is expected_retryable
                and fault["severity"] == "error"
                for fault in diag["faults"]
            )
        )

    check_variant(
        "missing_database",
        ws.work_root / "missing-case.sqlite3",
        "missing_database",
        "availability",
        expected_tables=None,
    )
    invalid_header = copy_health_case(ws, "invalid-header")
    with open(invalid_header, "wb") as handle:
        handle.write(b"SQLite format 3\x00" + b"\x00" * 24)
    check_variant(
        "invalid_or_truncated_header",
        invalid_header,
        "invalid_or_truncated_header",
        "corruption",
    )

    corrupt = copy_health_case(ws, "corrupt")
    raw = corrupt.read_bytes()
    # Keep a valid SQLite header/size >= 100 bytes, then remove most pages so
    # SQLite/PRAGMA reports malformed/truncated database deterministically.
    corrupt.write_bytes(raw[:5000])
    cd.fsync_file(corrupt)
    check_variant(
        "database_corrupt",
        corrupt,
        "database_corrupt",
        "corruption",
    )

    def orphan_fk(conn: sqlite3.Connection) -> None:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute(
            "INSERT INTO deletions(owner_id,character_id,item_id,deleted_at,operation_id) "
            "VALUES('owner-alpha','char-alpha',999999,1700000000000,'orphan-fk')"
        )

    fk_path = _write_synthetic_case(ws, "foreign-key", orphan_fk)
    check_variant(
        "foreign_key_violation",
        fk_path,
        "foreign_key_violation",
        "referential_integrity",
    )
    future = _write_synthetic_case(
        ws, "future-version", lambda conn: conn.execute("PRAGMA user_version=2")
    )
    check_variant(
        "future_schema_version",
        future,
        "future_schema_version",
        "schema",
    )
    older = _write_synthetic_case(
        ws, "older-version", lambda conn: conn.execute("PRAGMA user_version=0")
    )
    check_variant(
        "schema_version_mismatch",
        older,
        "schema_version_mismatch",
        "schema",
    )
    missing_table = _write_synthetic_case(
        ws, "missing-table", lambda conn: conn.execute("DROP TABLE deletions")
    )
    check_variant(
        "schema_structure_mismatch",
        missing_table,
        "schema_structure_mismatch",
        "schema",
    )
    locked_path = copy_health_case(ws, "locked")
    locker = sqlite3.connect(str(locked_path), isolation_level=None)
    try:
        locker.execute("PRAGMA journal_mode=DELETE")
        locker.execute("BEGIN EXCLUSIVE")
        started = time.monotonic()
        diag = diagnose_database(
            ws,
            locked_path,
            expected_schema_version=1,
            expected_tables=EXPECTED_TABLES,
            sqlite_timeout=0.15,
        )
        elapsed = time.monotonic() - started
    finally:
        try:
            if locker.in_transaction:
                locker.rollback()
        finally:
            locker.close()
    validate_diagnostic_report(diag)
    seen_diags.append(diag)
    checks["database_locked"] = bool(
        "database_locked" in _fault_codes(diag)
        and diag["health"] == "unhealthy"
        and diag["checks"]["lock_probe"] == "fail"
        and any(
            fault["code"] == "database_locked"
            and fault["category"] == "availability"
            and fault["retryable"] is True
            for fault in diag["faults"]
        )
        and elapsed < 2.0
        and diag["database"]["source_unchanged"] is True
    )
    checks["source_unchanged_across_variants"] = (
        cd.sha256_file(ws.source_path) == source_sha
    )
    checks["no_case_report_paths_or_raw_fields"] = all(
        str(ws.root) not in json.dumps(diag, ensure_ascii=False)
        and str(HERE) not in json.dumps(diag, ensure_ascii=False)
        and "/Volumes" not in json.dumps(diag, ensure_ascii=False)
        and "payload" not in json.dumps(diag, ensure_ascii=False)
        for diag in seen_diags
    )
    return {"passed": all(checks.values()), "checks": checks}


def _scenario_unsafe_and_failure(ws: lc.Workspace) -> dict[str, Any]:
    checks: dict[str, bool] = {}
    source_sha = cd.sha256_file(ws.source_path)
    # Symlink target inside work_root pointing at source.
    symlink_path = ws.work_root / "symlink-case.sqlite3"
    os.symlink(ws.source_path, symlink_path)
    sym_diag = diagnose_database(
        ws, symlink_path, expected_schema_version=1, expected_tables=EXPECTED_TABLES
    )
    validate_diagnostic_report(sym_diag)
    checks["symlink_rejected"] = bool(
        sym_diag["health"] == "rejected"
        and "unsafe_workspace_path" in _fault_codes(sym_diag)
        and sym_diag["checks"]["workspace_path"] == "fail"
        and sym_diag["database"]["size_bytes"] is None
    )
    os.unlink(symlink_path)

    hardlink_path = ws.work_root / "hardlink-case.sqlite3"
    os.link(ws.source_path, hardlink_path)
    try:
        hard_diag = diagnose_database(
            ws, hardlink_path, expected_schema_version=1, expected_tables=EXPECTED_TABLES
        )
        validate_diagnostic_report(hard_diag)
        checks["hardlink_rejected"] = bool(
            hard_diag["health"] == "rejected"
            and "unsafe_workspace_path" in _fault_codes(hard_diag)
            and hard_diag["checks"]["workspace_path"] == "fail"
        )
    finally:
        os.unlink(hardlink_path)
    checks["source_alias_removed"] = os.lstat(ws.source_path).st_nlink == 1

    outside_path = ws.root.parent / "outside-d15-case.sqlite3"
    outside_diag = diagnose_database(
        ws, outside_path, expected_schema_version=1, expected_tables=EXPECTED_TABLES
    )
    validate_diagnostic_report(outside_diag)
    checks["outside_path_rejected_not_created"] = bool(
        outside_diag["health"] == "rejected"
        and "unsafe_workspace_path" in _fault_codes(outside_diag)
        and not os.path.lexists(outside_path)
    )

    healthy_diag = diagnose_database(
        ws, ws.source_path, expected_schema_version=1, expected_tables=EXPECTED_TABLES
    )
    existing = write_diagnostic_report(ws, "existing-protection", healthy_diag)
    existing_sha = cd.sha256_file(existing)
    overwrite_refused = False
    try:
        write_diagnostic_report(ws, "existing-protection", healthy_diag)
    except HealthDrillError:
        overwrite_refused = True
    checks["existing_report_overwrite_refused"] = (
        overwrite_refused and cd.sha256_file(existing) == existing_sha
    )

    malicious = copy.deepcopy(healthy_diag)
    malicious["database"]["raw_path"] = "/Volumes/SSD1/private/secret.db"
    invalid_rejected = False
    try:
        write_diagnostic_report(ws, "malicious-report", malicious)
    except HealthValidationError:
        invalid_rejected = True
    checks["invalid_report_rejected_without_target"] = bool(
        invalid_rejected
        and not os.path.lexists(ws.work_root / "diagnostic-malicious-report.json")
        and cd.sha256_file(existing) == existing_sha
    )

    def fail_hook(stage: str) -> None:
        if stage in ("after_staging_write", "after_publish"):
            raise HealthDrillError("injected report failure")

    existing_stage_failed = False
    try:
        write_diagnostic_report(
            ws, "existing-protection", healthy_diag, fault_hook=fail_hook
        )
    except HealthDrillError:
        existing_stage_failed = True
    checks["overwrite_failure_preserves_existing"] = bool(
        existing_stage_failed and cd.sha256_file(existing) == existing_sha
    )
    publish_failed = False
    try:
        write_diagnostic_report(ws, "new-failure", healthy_diag, fault_hook=fail_hook)
    except HealthDrillError:
        publish_failed = True
    checks["publish_failure_cleans_new_partial"] = bool(
        publish_failed
        and not os.path.lexists(ws.work_root / "diagnostic-new-failure.json")
        and not any(
            entry.name.startswith(STAGING_PREFIX)
            for entry in ws.work_root.iterdir()
        )
    )
    checks["source_unchanged"] = cd.sha256_file(ws.source_path) == source_sha
    return {"passed": all(checks.values()), "checks": checks}


def _scenario_sensitive_redaction(ws: lc.Workspace) -> dict[str, Any]:
    secret = "SECRET-D15-PRIVATE-MEMORY-CONTENT"
    path_sentinel = "/Volumes/SSD1/private-memory/do-not-leak.sqlite3"
    source_sha = cd.sha256_file(ws.source_path)
    sensitive_path = copy_health_case(ws, "sensitive")
    conn = sqlite3.connect(str(sensitive_path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(
            "UPDATE items SET payload=? WHERE owner_id='owner-alpha' "
            "AND character_id='char-alpha' AND item_id=1",
            (secret,),
        )
        conn.execute(
            "INSERT INTO maint_meta(key,value) VALUES('private_path',?)",
            (path_sentinel,),
        )
    finally:
        conn.close()
    cd.fsync_file(sensitive_path)
    diag = diagnose_database(
        ws, sensitive_path, expected_schema_version=1, expected_tables=EXPECTED_TABLES
    )
    validate_diagnostic_report(diag)
    report_path = write_diagnostic_report(ws, "sanitized-report", diag)
    report_bytes = report_path.read_bytes()
    combined = report_bytes.decode("utf-8") + json.dumps(diag, ensure_ascii=False)
    checks = {
        "diagnosis_healthy_metadata_only": diag["health"] == "healthy"
        and diag["database"]["table_count"] == 3
        and diag["database"]["schema_version"] == 1,
        "raw_secret_not_in_report": secret not in combined,
        "absolute_path_not_in_report": path_sentinel not in combined
        and str(ws.root) not in combined
        and str(HERE) not in combined
        and "/Volumes" not in combined,
        "no_raw_row_fields": "payload" not in combined
        and "private_path" not in combined,
        "redaction_flags_false": diag["redaction"]["raw_table_content_exported"]
        is False
        and diag["redaction"]["absolute_paths_exported"] is False
        and diag["redaction"]["sql_or_exception_text_exported"] is False,
        "source_unchanged": cd.sha256_file(ws.source_path) == source_sha,
    }
    return {"passed": all(checks.values()), "checks": checks}


def _failure_report(exc: BaseException) -> dict[str, Any]:
    return {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "status": "failed",
        "scenarios": {
            name: {"passed": False, "error_type": type(exc).__name__}
            for name in SCENARIO_NAMES
        },
        "fault_catalog": copy.deepcopy(FAULT_CATALOG),
        "error_type": type(exc).__name__,
        "limits": ["failed_run_is_not_a_diagnostic_pass"],
    }


def run_health_drill() -> dict[str, Any]:
    started = time.perf_counter()
    ws = create_health_workspace()
    scenarios: dict[str, Any] = {}
    try:
        for name, func in (
            ("healthy_diagnosis_report", _scenario_healthy),
            ("fault_classification", _scenario_fault_classification),
            ("unsafe_paths_and_failure_protection", _scenario_unsafe_and_failure),
            ("sensitive_content_redaction", _scenario_sensitive_redaction),
        ):
            try:
                scenarios[name] = func(ws)
            except Exception as exc:  # noqa: BLE001 - sanitized scenario failure
                scenarios[name] = {
                    "passed": False,
                    "error_type": type(exc).__name__,
                }
    finally:
        ws.cleanup()
    cleanup = _cleanup_info(ws)
    status = (
        "ok"
        if all(scenarios.get(name, {}).get("passed") is True for name in SCENARIO_NAMES)
        and cleanup["workspace_removed"]
        else "failed"
    )
    return {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "status": status,
        "scenarios": scenarios,
        "fault_catalog": {
            code: spec
            for code, spec in sorted(FAULT_CATALOG.items())
        },
        "redaction_policy": "metadata_only_no_raw_content_no_paths",
        "cleanup": cleanup,
        "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "limits": [
            "synthetic_sqlite_small_dataset_only",
            "readonly_metadata_diagnosis_not_repair",
            "reports_never_include_raw_rows_or_paths",
        ],
    }


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_health_drill.py",
        prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
    )


class CliUsageError(Exception):
    """CLI 参数错误（不输出/不回显原始参数）。"""


class _SanitizedArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliUsageError("invalid arguments")


def build_parser() -> argparse.ArgumentParser:
    parser = _SanitizedArgumentParser(
        allow_abbrev=False,
        description=(
            "D15 合成 SQLite 健康诊断、故障分类与脱敏诊断报告；只读诊断工具自建"
            "工作区，无外部路径/命令参数，不修复/不修改源库。"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行数据库健康诊断 JSON 演练")
    test_parser = subparsers.add_parser("test", allow_abbrev=False, help="运行 D15 专项单元测试")
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON（默认输出不变）"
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
                "test_health_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_health_drill()
    except Exception as exc:  # noqa: BLE001 - sanitized failure JSON
        report = _failure_report(exc)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
