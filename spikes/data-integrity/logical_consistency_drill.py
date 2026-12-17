#!/usr/bin/env python3
"""D17 独立于 SQLite 物理完整性的逻辑一致性诊断。

在同一 D07 合成模型上使用外部可信基线/水位对照，检查版本与作用域、同 ID 跨作用域
隔离、墓碑/删除关联、删除残留或复活、版本回退、数据/检索文本错配等不变量。
诊断只读、不修复、不制定业务策略；基线文件与输出仅保存聚合计数、哈希和固定分类，
不回显原文内容、ID、SQL、路径、密钥或异常文本。CLI 仅接受固定白名单命令。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import maintenance_drill as mt  # noqa: E402
import health_drill as h  # noqa: E402
import wal_snapshot_drill as d16  # noqa: E402

REPORT_FORMAT = "u-aetheria.logical-consistency-drill-report-v1"
REPORT_VERSION = 1
DIAGNOSTIC_FORMAT = "u-aetheria.logical-consistency-report-v1"
DIAGNOSTIC_VERSION = 1
REPORT_KIND = "logical_consistency_diagnostic"
BASELINE_FORMAT = "u-aetheria.logical-baseline-v1"
BASELINE_VERSION = 1
EXPECTED_SCHEMA_VERSION = 1
EXPECTED_TABLES = h.EXPECTED_TABLES
WAL_SOURCE_FORMAT = mt.MODEL_FORMAT
BASELINE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
REPORT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
REPORT_STAGING_PREFIX = ".staging-d17-report-"
BASELINE_STAGING_PREFIX = ".staging-d17-baseline-"
SQLITE_TIMEOUT_SECONDS = 0.25
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"

SCENARIO_NAMES = (
    "baseline_healthy_and_watermark",
    "logical_corruption_with_physical_ok",
    "baseline_rejections_and_version_scope",
    "d16_snapshot_logical_handoff",
)

HEALTH_VALUES = ("healthy", "inconsistent", "rejected")
CHECK_STATUSES = ("pass", "fail", "skipped", "not_run")
CHECK_KEYS = (
    "path_safety",
    "baseline",
    "source_readonly",
    "authority",
    "model_version",
    "scope_set",
    "watermark",
    "tombstones",
    "items",
    "data_content",
    "search_text",
    "integrity_check",
    "foreign_key_check",
    "source_unchanged",
)
DATABASE_KEYS = {
    "schema_version",
    "expected_schema_version",
    "model_format_matches",
    "authority_matches",
    "scope_count",
    "expected_scope_count",
    "observed_item_count",
    "expected_item_count",
    "observed_deletion_count",
    "expected_deletion_count",
    "missing_row_count",
    "unexpected_row_count",
    "watermark_mismatch_count",
    "version_regression_count",
    "version_divergence_count",
    "tombstone_fault_count",
    "tombstone_orphan_count",
    "resurrection_count",
    "deletion_residue_count",
    "scope_isolation_count",
    "data_mismatch_count",
    "search_text_mismatch_count",
    "baseline_watermark_max_version",
    "observed_watermark_max_version",
    "baseline_watermark_max_updated_at",
    "observed_watermark_max_updated_at",
    "integrity_check",
    "foreign_key_check",
    "source_sha256",
    "source_unchanged",
}
BASELINE_META_KEYS = {
    "format",
    "format_version",
    "model_format",
    "schema_version",
    "scope_count",
    "item_count",
    "deletion_count",
    "max_version",
    "max_updated_at",
    "digest",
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
    "faults",
    "fault_count",
    "fault_categories",
    "checks",
    "database",
    "baseline",
    "redaction",
}
REDACTION_KEYS = {
    "policy",
    "raw_content_exported",
    "item_or_scope_ids_exported",
    "sql_or_exception_text_exported",
    "absolute_paths_exported",
}
FAULT_CATALOG: dict[str, dict[str, Any]] = {
    "unsafe_workspace_path": {
        "category": "boundary",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.unsafe_workspace_path",
    },
    "unsupported_sidecar": {
        "category": "boundary",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.unsupported_sidecar",
    },
    "baseline_missing": {
        "category": "baseline",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.baseline_missing",
    },
    "baseline_invalid": {
        "category": "baseline",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.baseline_invalid",
    },
    "baseline_mismatch": {
        "category": "baseline",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.baseline_mismatch",
    },
    "baseline_trust_mismatch": {
        "category": "baseline",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.baseline_trust_mismatch",
    },
    "malformed_observation": {
        "category": "observation",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.malformed_observation",
    },
    "database_unreadable": {
        "category": "availability",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.database_unreadable",
    },
    "authority_mismatch": {
        "category": "authority",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.authority_mismatch",
    },
    "model_version_mismatch": {
        "category": "version",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.model_version_mismatch",
    },
    "scope_mismatch": {
        "category": "scope",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.scope_mismatch",
    },
    "scope_isolation_violation": {
        "category": "scope",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.scope_isolation_violation",
    },
    "row_missing": {
        "category": "row",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.row_missing",
    },
    "row_unexpected": {
        "category": "row",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.row_unexpected",
    },
    "watermark_mismatch": {
        "category": "watermark",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.watermark_mismatch",
    },
    "version_regression": {
        "category": "version",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.version_regression",
    },
    "version_divergence": {
        "category": "version",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.version_divergence",
    },
    "tombstone_mismatch": {
        "category": "tombstone",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.tombstone_mismatch",
    },
    "tombstone_orphan": {
        "category": "tombstone",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.tombstone_orphan",
    },
    "resurrection": {
        "category": "tombstone",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.resurrection",
    },
    "deletion_residue": {
        "category": "tombstone",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.deletion_residue",
    },
    "data_mismatch": {
        "category": "content",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.data_mismatch",
    },
    "search_text_mismatch": {
        "category": "content",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.search_text_mismatch",
    },
    "source_modified_during_diagnosis": {
        "category": "integrity",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.source_modified_during_diagnosis",
    },
    "physical_check_failed": {
        "category": "physical",
        "severity": "error",
        "retryable": False,
        "message_key": "logical.physical_check_failed",
    },
}
REJECTED_CODES = {
    "unsafe_workspace_path",
    "unsupported_sidecar",
    "baseline_missing",
    "baseline_invalid",
    "baseline_mismatch",
    "baseline_trust_mismatch",
    "malformed_observation",
    "database_unreadable",
}

BASELINE_TOP_KEYS = {
    "format",
    "format_version",
    "synthetic_only",
    "model_format",
    "schema_version",
    "created_at",
    "workspace_authority_sha256",
    "scopes",
    "watermark",
    "baseline_digest",
}
BASELINE_SCOPE_KEYS = {"scope_token", "watermark", "items"}
BASELINE_SCOPE_WATERMARK_KEYS = {
    "item_count",
    "active_count",
    "deleted_count",
    "deletion_count",
    "max_version",
    "max_updated_at",
}
BASELINE_ITEM_KEYS = {
    "item_key",
    "state",
    "version",
    "updated_at",
    "kind_digest",
    "payload_digest",
    "search_digest",
    "deletion",
}
BASELINE_DELETION_KEYS = {"deleted_at", "operation_digest"}
BASELINE_TOP_WATERMARK_KEYS = {
    "scope_count",
    "item_count",
    "active_count",
    "deleted_count",
    "deletion_count",
    "max_version",
    "max_updated_at",
}


class LogicalError(Exception):
    """D17 安全失败（消息不含原始数据、ID、路径、SQL 或异常文本）。"""


class LogicalSafetyError(LogicalError):
    pass


class LogicalValidationError(LogicalError):
    pass


class LogicalBaselineError(LogicalError):
    def __init__(self, code: str):
        self.code = code
        super().__init__("invalid logical baseline")


def _canonical_bytes(obj: Any) -> bytes:
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _canonical_digest(obj: Any) -> str:
    return hashlib.sha256(_canonical_bytes(obj)).hexdigest()


def _value_digest(value: Any) -> str:
    return hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _scope_token(owner: str, character: str) -> str:
    return _canonical_digest([owner, character])


def _item_key(item_id: int) -> str:
    if type(item_id) is not int:
        raise LogicalValidationError("invalid item key type")
    return hashlib.sha256(f"item:{item_id}".encode("utf-8")).hexdigest()


def _authority_digest(model_format: str, workspace_id: str, nonce: str) -> str:
    return _canonical_digest(
        {
            "format": model_format,
            "workspace_id": workspace_id,
            "nonce": nonce,
        }
    )


def _is_utc_timestamp(value: Any) -> bool:
    if type(value) is not str or not UTC_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _is_hex64(value: Any) -> bool:
    return type(value) is str and bool(HEX64_RE.fullmatch(value))


def _compute_watermark(
    states: list[str],
    versions: list[int],
    updated_values: list[int],
    deletion_count: int,
) -> dict[str, int]:
    active = sum(1 for state in states if state == "active")
    deleted = sum(1 for state in states if state == "deleted")
    return {
        "item_count": len(states),
        "active_count": active,
        "deleted_count": deleted,
        "deletion_count": deletion_count,
        "max_version": max(versions) if versions else 0,
        "max_updated_at": max(updated_values) if updated_values else 0,
    }


def _compute_top_watermark(scopes: list[dict[str, Any]]) -> dict[str, int]:
    item_count = sum(s["watermark"]["item_count"] for s in scopes)
    active_count = sum(s["watermark"]["active_count"] for s in scopes)
    deleted_count = sum(s["watermark"]["deleted_count"] for s in scopes)
    deletion_count = sum(s["watermark"]["deletion_count"] for s in scopes)
    max_version = max(
        (s["watermark"]["max_version"] for s in scopes), default=0
    )
    max_updated_at = max(
        (s["watermark"]["max_updated_at"] for s in scopes), default=0
    )
    return {
        "scope_count": len(scopes),
        "item_count": item_count,
        "active_count": active_count,
        "deleted_count": deleted_count,
        "deletion_count": deletion_count,
        "max_version": max_version,
        "max_updated_at": max_updated_at,
    }


def _validate_logical_baseline(baseline: Any) -> None:
    if type(baseline) is not dict or set(baseline) != BASELINE_TOP_KEYS:
        raise LogicalBaselineError("baseline_invalid")
    if (
        type(baseline["format"]) is not str
        or baseline["format"] != BASELINE_FORMAT
        or type(baseline["format_version"]) is not int
        or baseline["format_version"] != BASELINE_VERSION
        or baseline["synthetic_only"] is not True
        or type(baseline["model_format"]) is not str
        or baseline["model_format"] != WAL_SOURCE_FORMAT
        or type(baseline["schema_version"]) is not int
        or baseline["schema_version"] != EXPECTED_SCHEMA_VERSION
        or not _is_utc_timestamp(baseline["created_at"])
        or not _is_hex64(baseline["workspace_authority_sha256"])
    ):
        raise LogicalBaselineError("baseline_invalid")
    scopes = baseline["scopes"]
    if type(scopes) is not list or not scopes or len(scopes) > 32:
        raise LogicalBaselineError("baseline_invalid")
    scope_tokens: list[str] = []
    for scope in scopes:
        if type(scope) is not dict or set(scope) != BASELINE_SCOPE_KEYS:
            raise LogicalBaselineError("baseline_invalid")
        token = scope["scope_token"]
        if not _is_hex64(token) or token in scope_tokens:
            raise LogicalBaselineError("baseline_invalid")
        scope_tokens.append(token)
        watermark = scope["watermark"]
        if (
            type(watermark) is not dict
            or set(watermark) != BASELINE_SCOPE_WATERMARK_KEYS
            or any(not _is_nonneg_int(watermark[k]) for k in BASELINE_SCOPE_WATERMARK_KEYS)
        ):
            raise LogicalBaselineError("baseline_invalid")
        items = scope["items"]
        if type(items) is not list or not items or len(items) > 2048:
            raise LogicalBaselineError("baseline_invalid")
        item_keys: list[str] = []
        states: list[str] = []
        versions: list[int] = []
        updated_values: list[int] = []
        deletion_count = 0
        for item in items:
            if type(item) is not dict or set(item) != BASELINE_ITEM_KEYS:
                raise LogicalBaselineError("baseline_invalid")
            item_key = item["item_key"]
            if not _is_hex64(item_key) or item_key in item_keys:
                raise LogicalBaselineError("baseline_invalid")
            item_keys.append(item_key)
            state = item["state"]
            version = item["version"]
            updated_at = item["updated_at"]
            if (
                type(state) is not str
                or state not in ("active", "deleted")
                or type(version) is not int
                or version < 1
                or type(updated_at) is not int
                or updated_at < 0
                or not _is_hex64(item["kind_digest"])
            ):
                raise LogicalBaselineError("baseline_invalid")
            if state == "active":
                if (
                    not _is_hex64(item["payload_digest"])
                    or not _is_hex64(item["search_digest"])
                    or item["deletion"] is not None
                ):
                    raise LogicalBaselineError("baseline_invalid")
            else:
                if (
                    item["payload_digest"] is not None
                    or item["search_digest"] is not None
                    or type(item["deletion"]) is not dict
                    or set(item["deletion"]) != BASELINE_DELETION_KEYS
                    or type(item["deletion"]["deleted_at"]) is not int
                    or item["deletion"]["deleted_at"] < 0
                    or not _is_hex64(item["deletion"]["operation_digest"])
                ):
                    raise LogicalBaselineError("baseline_invalid")
                deletion_count += 1
            states.append(state)
            versions.append(version)
            updated_values.append(updated_at)
        if item_keys != sorted(item_keys):
            raise LogicalBaselineError("baseline_invalid")
        if watermark != _compute_watermark(
            states, versions, updated_values, deletion_count
        ):
            raise LogicalBaselineError("baseline_invalid")
    if scope_tokens != sorted(scope_tokens):
        raise LogicalBaselineError("baseline_invalid")
    top_watermark = baseline["watermark"]
    if (
        type(top_watermark) is not dict
        or set(top_watermark) != BASELINE_TOP_WATERMARK_KEYS
        or any(not _is_nonneg_int(top_watermark[k]) for k in BASELINE_TOP_WATERMARK_KEYS)
        or top_watermark != _compute_top_watermark(scopes)
    ):
        raise LogicalBaselineError("baseline_invalid")
    payload = {k: v for k, v in baseline.items() if k != "baseline_digest"}
    if (
        not _is_hex64(baseline["baseline_digest"])
        or baseline["baseline_digest"] != _canonical_digest(payload)
    ):
        raise LogicalBaselineError("baseline_invalid")


def build_logical_baseline(
    ws: lc.Workspace,
    *,
    item_count_per_scope: int = 12,
    deleted_every: int = 7,
    trusted_revisions: dict[tuple[str, str, int], int] | None = None,
    trusted_search_texts: dict[tuple[str, str, int], str] | None = None,
) -> dict[str, Any]:
    """从 D07 规范合成模型独立生成基线与水位（不读取数据库内容）。"""
    if (
        not cd.is_int(item_count_per_scope)
        or item_count_per_scope <= 0
        or item_count_per_scope > 1000
        or not cd.is_int(deleted_every)
        or deleted_every < 0
    ):
        raise LogicalValidationError("invalid baseline synthetic parameters")
    revisions: dict[tuple[str, str, int], int] = {}
    if trusted_revisions is not None:
        if not isinstance(trusted_revisions, dict) or len(trusted_revisions) > 128:
            raise LogicalValidationError("invalid trusted revisions")
        for key, value in trusted_revisions.items():
            if (
                not isinstance(key, tuple)
                or len(key) != 3
                or not isinstance(key[0], str)
                or not isinstance(key[1], str)
                or not cd.is_int(key[2])
                or not cd.is_int(value)
                or value < 1
                or value > 1_000_000
            ):
                raise LogicalValidationError("invalid trusted revision entry")
            revisions[key] = value
    searches: dict[tuple[str, str, int], str] = {}
    if trusted_search_texts is not None:
        if not isinstance(trusted_search_texts, dict) or len(trusted_search_texts) > 128:
            raise LogicalValidationError("invalid trusted search texts")
        for key, value in trusted_search_texts.items():
            if (
                not isinstance(key, tuple)
                or len(key) != 3
                or not isinstance(key[0], str)
                or not isinstance(key[1], str)
                or not cd.is_int(key[2])
                or type(value) is not str
                or not value
                or len(value) > 1_000_000
                or "\x00" in value
            ):
                raise LogicalValidationError("invalid trusted search text entry")
            searches[key] = value
    used_revisions: set[tuple[str, str, int]] = set()
    used_searches: set[tuple[str, str, int]] = set()
    scopes: list[dict[str, Any]] = []
    for scope_index, (owner, character) in enumerate(mt.SCOPES):
        scope = (owner, character)
        token = _scope_token(owner, character)
        items: list[dict[str, Any]] = []
        states: list[str] = []
        versions: list[int] = []
        updated_values: list[int] = []
        deletion_count = 0
        for item_id in range(1, item_count_per_scope + 1):
            key = _item_key(item_id)
            kind = mt._kind(item_id)
            if deleted_every and item_id % deleted_every == 0:
                if (owner, character, item_id) in revisions:
                    raise LogicalValidationError(
                        "trusted revision targets a deleted item"
                    )
                if (owner, character, item_id) in searches:
                    raise LogicalValidationError(
                        "trusted search text targets a deleted item"
                    )
                state = "deleted"
                version = 2
                updated_at = mt._updated_at(scope_index, item_id)
                deletion = {
                    "deleted_at": updated_at,
                    "operation_digest": _value_digest(f"del-{scope_index}-{item_id}"),
                }
                item = {
                    "item_key": key,
                    "state": state,
                    "version": version,
                    "updated_at": updated_at,
                    "kind_digest": _value_digest(kind),
                    "payload_digest": None,
                    "search_digest": None,
                    "deletion": deletion,
                }
                deletion_count += 1
            else:
                revision = revisions.get((owner, character, item_id), 1)
                if (owner, character, item_id) in revisions:
                    used_revisions.add((owner, character, item_id))
                state = "active"
                version = revision
                updated_at = mt._updated_at(
                    scope_index, item_id, max(0, revision - 1)
                )
                payload = mt._payload(scope, item_id, revision)
                search_key = (owner, character, item_id)
                if search_key in searches:
                    used_searches.add(search_key)
                    search_text = searches[search_key]
                else:
                    search_text = mt._search_text(scope_index, item_id, kind)
                item = {
                    "item_key": key,
                    "state": state,
                    "version": version,
                    "updated_at": updated_at,
                    "kind_digest": _value_digest(kind),
                    "payload_digest": _value_digest(payload),
                    "search_digest": _value_digest(search_text),
                    "deletion": None,
                }
            states.append(item["state"])
            versions.append(item["version"])
            updated_values.append(item["updated_at"])
            items.append(item)
        items.sort(key=lambda row: row["item_key"])
        scopes.append(
            {
                "scope_token": token,
                "watermark": _compute_watermark(
                    states, versions, updated_values, deletion_count
                ),
                "items": items,
            }
        )
    if used_revisions != set(revisions):
        raise LogicalValidationError("trusted revision target does not exist")
    if used_searches != set(searches):
        raise LogicalValidationError("trusted search text target does not exist")
    scopes.sort(key=lambda scope: scope["scope_token"])
    baseline = {
        "format": BASELINE_FORMAT,
        "format_version": BASELINE_VERSION,
        "synthetic_only": True,
        "model_format": WAL_SOURCE_FORMAT,
        "schema_version": EXPECTED_SCHEMA_VERSION,
        "created_at": cd.utc_now(),
        "workspace_authority_sha256": _authority_digest(
            WAL_SOURCE_FORMAT, ws.workspace_id, ws.nonce
        ),
        "scopes": scopes,
        "watermark": _compute_top_watermark(scopes),
        "baseline_digest": "",
    }
    baseline["baseline_digest"] = _canonical_digest(
        {k: v for k, v in baseline.items() if k != "baseline_digest"}
    )
    _validate_logical_baseline(baseline)
    return baseline


def baseline_trust_values(baseline: dict[str, Any]) -> tuple[str, dict[str, int]]:
    """从可信生成调用方持有的基线对象导出外部信任锚（摘要 + 顶层水位）。

    该函数只应在可信生成/签收流程中对内存基线对象调用；诊断过程绝不从待查
    基线文件或待查数据库反推信任值。
    """
    _validate_logical_baseline(baseline)
    return baseline["baseline_digest"], copy.deepcopy(baseline["watermark"])


def _validate_trust_values(
    trusted_digest: Any, trusted_watermark: Any
) -> tuple[str, dict[str, int]] | None:
    if not _is_hex64(trusted_digest):
        return None
    if (
        type(trusted_watermark) is not dict
        or set(trusted_watermark) != BASELINE_TOP_WATERMARK_KEYS
        or any(
            not _is_nonneg_int(trusted_watermark[k])
            for k in BASELINE_TOP_WATERMARK_KEYS
        )
    ):
        return None
    return trusted_digest, copy.deepcopy(trusted_watermark)


def write_logical_baseline(
    ws: lc.Workspace, name: str, baseline: dict[str, Any]
) -> Path:
    if not isinstance(name, str) or not BASELINE_NAME_RE.fullmatch(name):
        raise LogicalValidationError("invalid baseline name")
    _validate_logical_baseline(baseline)
    target = ws.work_root / f"baseline-{name}.json"
    target = cd.guard_direct_child_target(
        ws.root, ws.work_root, target, LogicalSafetyError, sidecar_suffixes=()
    )
    data = cd.json_bytes(baseline)
    created_identity: tuple[int, int] | None = None
    try:
        try:
            fd = os.open(
                target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
            )
        except FileExistsError as exc:
            raise LogicalSafetyError("baseline already exists") from exc
        except OSError as exc:
            raise LogicalSafetyError("baseline unavailable") from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise LogicalSafetyError("baseline target not regular")
            created_identity = (st.st_dev, st.st_ino)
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
        cd.fsync_dir(ws.work_root)
        return target
    except BaseException:
        if created_identity is not None:
            try:
                st = os.lstat(target)
                if (
                    stat.S_ISREG(st.st_mode)
                    and not stat.S_ISLNK(st.st_mode)
                    and st.st_nlink == 1
                    and (st.st_dev, st.st_ino) == created_identity
                ):
                    os.unlink(target)
            except OSError:
                pass
        raise


def create_logical_baseline(
    ws: lc.Workspace,
    *,
    item_count_per_scope: int = 12,
    deleted_every: int = 7,
    name: str = "trusted",
    trusted_revisions: dict[tuple[str, str, int], int] | None = None,
    trusted_search_texts: dict[tuple[str, str, int], str] | None = None,
) -> Path:
    baseline = build_logical_baseline(
        ws,
        item_count_per_scope=item_count_per_scope,
        deleted_every=deleted_every,
        trusted_revisions=trusted_revisions,
        trusted_search_texts=trusted_search_texts,
    )
    return write_logical_baseline(ws, name, baseline)


def create_trusted_logical_baseline(
    ws: lc.Workspace,
    *,
    item_count_per_scope: int = 12,
    deleted_every: int = 7,
    name: str = "trusted",
    trusted_revisions: dict[tuple[str, str, int], int] | None = None,
    trusted_search_texts: dict[tuple[str, str, int], str] | None = None,
) -> tuple[Path, str, dict[str, int]]:
    """可信生成阶段写入基线文件，同时在文件之外返回预期摘要与水位。"""
    baseline = build_logical_baseline(
        ws,
        item_count_per_scope=item_count_per_scope,
        deleted_every=deleted_every,
        trusted_revisions=trusted_revisions,
        trusted_search_texts=trusted_search_texts,
    )
    digest, watermark = baseline_trust_values(baseline)
    path = write_logical_baseline(ws, name, baseline)
    return path, digest, watermark


def load_logical_baseline(
    ws: lc.Workspace, baseline_path: Path | str | None
) -> dict[str, Any]:
    if baseline_path is None:
        raise LogicalBaselineError("baseline_missing")
    guarded, state = h._guard_database_path(ws, baseline_path)
    if state == "missing":
        raise LogicalBaselineError("baseline_missing")
    if state != "ok" or guarded is None:
        raise LogicalBaselineError("unsafe_workspace_path")
    try:
        st = os.lstat(guarded)
        if st.st_size <= 0 or st.st_size > 4 * 1024 * 1024:
            raise LogicalBaselineError("baseline_invalid")
        raw = guarded.read_text(encoding="utf-8")
        baseline = cd.strict_json_loads(raw)
    except LogicalBaselineError:
        raise
    except (
        OSError,
        UnicodeDecodeError,
        ValueError,
        json.JSONDecodeError,
        RecursionError,
    ) as exc:
        raise LogicalBaselineError("baseline_invalid") from exc
    _validate_logical_baseline(baseline)
    expected_authority = _authority_digest(
        WAL_SOURCE_FORMAT, ws.workspace_id, ws.nonce
    )
    if baseline["workspace_authority_sha256"] != expected_authority:
        raise LogicalBaselineError("baseline_mismatch")
    return baseline


def _baseline_meta(baseline: dict[str, Any]) -> dict[str, Any]:
    return {
        "format": baseline["format"],
        "format_version": baseline["format_version"],
        "model_format": baseline["model_format"],
        "schema_version": baseline["schema_version"],
        "scope_count": baseline["watermark"]["scope_count"],
        "item_count": baseline["watermark"]["item_count"],
        "deletion_count": baseline["watermark"]["deletion_count"],
        "max_version": baseline["watermark"]["max_version"],
        "max_updated_at": baseline["watermark"]["max_updated_at"],
        "digest": baseline["baseline_digest"],
    }


class _MalformedObservation(Exception):
    """观测行类型/范围/键唯一性不合法（固定消息，不含原值）。"""


_MAX_SQLITE_INT = 2**63 - 1


def _obs_int(value: Any, *, minimum: int, maximum: int = _MAX_SQLITE_INT) -> int:
    if type(value) is not int or value < minimum or value > maximum:
        raise _MalformedObservation("invalid integer observation")
    return value


def _obs_identifier(value: Any, *, max_length: int = 128) -> str:
    if (
        type(value) is not str
        or not (1 <= len(value) <= max_length)
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in value)
    ):
        raise _MalformedObservation("invalid identifier observation")
    return value


def _obs_text(
    value: Any, *, allow_none: bool, max_length: int = 1_000_000
) -> str | None:
    if value is None:
        if allow_none:
            return None
        raise _MalformedObservation("required text observation missing")
    if type(value) is not str or len(value) > max_length or "\x00" in value:
        raise _MalformedObservation("invalid text observation")
    return value


def _obs_state(value: Any) -> str:
    if type(value) is not str or value not in ("active", "deleted"):
        raise _MalformedObservation("invalid state observation")
    return value


def _parse_observed_schema_version(row: Any) -> int:
    if type(row) is not tuple or len(row) != 1:
        raise _MalformedObservation("invalid schema version row")
    value = row[0]
    if type(value) is not int:
        raise _MalformedObservation("invalid schema version observation")
    return value


def _parse_observed_meta(rows: Any) -> dict[str, str]:
    if type(rows) is not list:
        raise _MalformedObservation("invalid metadata rows")
    meta: dict[str, str] = {}
    for row in rows:
        if type(row) is not tuple or len(row) != 2:
            raise _MalformedObservation("invalid metadata row")
        key, value = row
        if type(key) is not str or type(value) is not str:
            raise _MalformedObservation("invalid metadata value type")
        if key in meta:
            raise _MalformedObservation("duplicate metadata key")
        meta[key] = value
    return meta


def _parse_observed_items(rows: Any) -> dict[tuple[str, str], dict[str, Any]]:
    if type(rows) is not list:
        raise _MalformedObservation("invalid item rows")
    observed: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        if type(row) is not tuple or len(row) != 9:
            raise _MalformedObservation("invalid item row shape")
        (
            owner,
            character,
            raw_item_id,
            raw_kind,
            raw_payload,
            raw_search,
            raw_state,
            raw_version,
            raw_updated,
        ) = row
        owner = _obs_identifier(owner)
        character = _obs_identifier(character)
        item_id = _obs_int(raw_item_id, minimum=1)
        kind = _obs_text(raw_kind, allow_none=False)
        payload = _obs_text(raw_payload, allow_none=True)
        search_text = _obs_text(raw_search, allow_none=True)
        state = _obs_state(raw_state)
        version = _obs_int(raw_version, minimum=1)
        updated_at = _obs_int(raw_updated, minimum=0)
        scope_token = _scope_token(owner, character)
        item_key = _item_key(item_id)
        key = (scope_token, item_key)
        if key in observed:
            raise _MalformedObservation("duplicate item key")
        observed[key] = {
            "state": state,
            "version": version,
            "updated_at": updated_at,
            "kind_digest": _value_digest(kind),
            "payload_digest": _value_digest(payload) if payload is not None else None,
            "search_digest": _value_digest(search_text) if search_text is not None else None,
        }
    return observed


def _parse_observed_deletions(rows: Any) -> dict[tuple[str, str], dict[str, Any]]:
    if type(rows) is not list:
        raise _MalformedObservation("invalid deletion rows")
    observed: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        if type(row) is not tuple or len(row) != 5:
            raise _MalformedObservation("invalid deletion row shape")
        owner, character, raw_item_id, raw_deleted_at, raw_operation = row
        owner = _obs_identifier(owner)
        character = _obs_identifier(character)
        item_id = _obs_int(raw_item_id, minimum=1)
        deleted_at = _obs_int(raw_deleted_at, minimum=0)
        operation_id = _obs_text(raw_operation, allow_none=False)
        scope_token = _scope_token(owner, character)
        item_key = _item_key(item_id)
        key = (scope_token, item_key)
        if key in observed:
            raise _MalformedObservation("duplicate deletion key")
        observed[key] = {
            "deleted_at": deleted_at,
            "operation_digest": _value_digest(operation_id),
        }
    return observed


def _empty_database() -> dict[str, Any]:
    return {
        "schema_version": None,
        "expected_schema_version": None,
        "model_format_matches": None,
        "authority_matches": None,
        "scope_count": None,
        "expected_scope_count": None,
        "observed_item_count": None,
        "expected_item_count": None,
        "observed_deletion_count": None,
        "expected_deletion_count": None,
        "missing_row_count": None,
        "unexpected_row_count": None,
        "watermark_mismatch_count": None,
        "version_regression_count": None,
        "version_divergence_count": None,
        "tombstone_fault_count": None,
        "tombstone_orphan_count": None,
        "resurrection_count": None,
        "deletion_residue_count": None,
        "scope_isolation_count": None,
        "data_mismatch_count": None,
        "search_text_mismatch_count": None,
        "baseline_watermark_max_version": None,
        "observed_watermark_max_version": None,
        "baseline_watermark_max_updated_at": None,
        "observed_watermark_max_updated_at": None,
        "integrity_check": "not_run",
        "foreign_key_check": "not_run",
        "source_sha256": None,
        "source_unchanged": None,
    }


def _fault_obj(code: str) -> dict[str, Any]:
    spec = FAULT_CATALOG[code]
    return {
        "code": code,
        "category": spec["category"],
        "severity": spec["severity"],
        "retryable": spec["retryable"],
        "message_key": spec["message_key"],
    }


def _build_report(
    *,
    faults: set[str],
    checks: dict[str, str],
    database: dict[str, Any],
    baseline_meta: dict[str, Any] | None,
) -> dict[str, Any]:
    ordered = sorted(faults)
    if faults & REJECTED_CODES:
        health = "rejected"
    elif ordered:
        health = "inconsistent"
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
        "faults": [_fault_obj(code) for code in ordered],
        "fault_count": len(ordered),
        "fault_categories": sorted(
            {FAULT_CATALOG[code]["category"] for code in ordered}
        ),
        "checks": {key: checks[key] for key in CHECK_KEYS},
        "database": {key: database[key] for key in DATABASE_KEYS},
        "baseline": copy.deepcopy(baseline_meta) if baseline_meta is not None else None,
        "redaction": {
            "policy": REDACTION_POLICY,
            "raw_content_exported": False,
            "item_or_scope_ids_exported": False,
            "sql_or_exception_text_exported": False,
            "absolute_paths_exported": False,
        },
    }


def _rejected_report(
    fault: str,
    *,
    checks_overrides: dict[str, str] | None = None,
    baseline_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    checks = {key: "not_run" for key in CHECK_KEYS}
    if checks_overrides:
        checks.update(checks_overrides)
    report = _build_report(
        faults={fault},
        checks=checks,
        database=_empty_database(),
        baseline_meta=baseline_meta,
    )
    validate_logical_report(report)
    return report


def _reject_baseline(code: str) -> dict[str, Any]:
    if code == "unsafe_workspace_path":
        return _rejected_report(
            "unsafe_workspace_path",
            checks_overrides={"path_safety": "fail", "baseline": "fail"},
        )
    if code == "baseline_missing":
        return _rejected_report(
            "baseline_missing",
            checks_overrides={"path_safety": "pass", "baseline": "fail"},
        )
    if code == "baseline_mismatch":
        return _rejected_report(
            "baseline_mismatch",
            checks_overrides={"path_safety": "pass", "baseline": "fail"},
        )
    if code == "baseline_trust_mismatch":
        return _rejected_report(
            "baseline_trust_mismatch",
            checks_overrides={"path_safety": "pass", "baseline": "fail"},
        )
    return _rejected_report(
        "baseline_invalid",
        checks_overrides={"path_safety": "pass", "baseline": "fail"},
    )


def diagnose_logical_database(
    ws: lc.Workspace,
    db_path: Path | str,
    *,
    baseline_path: Path | str | None,
    trusted_digest: str | None = None,
    trusted_watermark: dict[str, int] | None = None,
    timeout: float = SQLITE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """只读对照可信基线诊断逻辑一致性；不修复、不写源库。"""
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(float(timeout))
        or timeout <= 0
        or timeout > 5.0
    ):
        raise LogicalValidationError("invalid diagnostic timeout")
    guarded, state = h._guard_database_path(ws, db_path)
    if state == "unsafe":
        return _rejected_report(
            "unsafe_workspace_path", checks_overrides={"path_safety": "fail"}
        )
    if state == "missing" or guarded is None:
        return _rejected_report(
            "database_unreadable",
            checks_overrides={"path_safety": "pass", "source_readonly": "fail"},
        )
    sidecars, sidecar_state = h._guard_sidecars(guarded)
    if sidecar_state == "unsafe":
        return _rejected_report(
            "unsafe_workspace_path",
            checks_overrides={"path_safety": "fail", "source_readonly": "fail"},
        )
    header = b""
    try:
        with open(guarded, "rb") as handle:
            header = handle.read(100)
    except OSError:
        return _rejected_report(
            "database_unreadable",
            checks_overrides={"path_safety": "pass", "source_readonly": "fail"},
        )
    if (
        len(header) < 100
        or header[: len(h.SQLITE_MAGIC)] != h.SQLITE_MAGIC
    ):
        return _rejected_report(
            "database_unreadable",
            checks_overrides={"path_safety": "pass", "source_readonly": "fail"},
        )
    if any(value is not None for value in sidecars.values()) or header[18] == 2 or header[19] == 2:
        return _rejected_report(
            "unsupported_sidecar",
            checks_overrides={"path_safety": "pass", "source_readonly": "fail"},
        )

    baseline: dict[str, Any]
    try:
        baseline = load_logical_baseline(ws, baseline_path)
    except LogicalBaselineError as exc:
        return _reject_baseline(exc.code)
    trust_values = _validate_trust_values(trusted_digest, trusted_watermark)
    if (
        trust_values is None
        or baseline["baseline_digest"] != trust_values[0]
        or baseline["watermark"] != trust_values[1]
    ):
        return _reject_baseline("baseline_trust_mismatch")
    baseline_meta = _baseline_meta(baseline)
    checks = {key: "not_run" for key in CHECK_KEYS}
    checks["path_safety"] = "pass"
    checks["baseline"] = "pass"
    database = _empty_database()
    try:
        source_sha_before = cd.sha256_file(guarded)
    except OSError:
        return _rejected_report(
            "database_unreadable",
            checks_overrides={
                "path_safety": "pass",
                "baseline": "pass",
                "source_readonly": "fail",
            },
            baseline_meta=baseline_meta,
        )
    conn: sqlite3.Connection | None = None
    try:
        conn = cd.connect_readonly(guarded, timeout=float(timeout))
        schema_row = conn.execute("PRAGMA user_version").fetchone()
        meta_rows = conn.execute(
            "SELECT key,value FROM maint_meta WHERE key IN ('format','workspace_id','nonce')"
        ).fetchall()
        item_rows = conn.execute(
            "SELECT owner_id,character_id,item_id,kind,payload,search_text,state,"
            "version,updated_at FROM items"
        ).fetchall()
        deletion_rows = conn.execute(
            "SELECT owner_id,character_id,item_id,deleted_at,operation_id FROM deletions"
        ).fetchall()
        integrity_rows = [
            str(row[0]) for row in conn.execute("PRAGMA integrity_check").fetchall()
        ]
        fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
    except sqlite3.Error as exc:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        text = str(exc).lower()
        if any(token in text for token in ("decode", "utf-8", "text")):
            return _rejected_report(
                "malformed_observation",
                checks_overrides={
                    "path_safety": "pass",
                    "baseline": "pass",
                    "source_readonly": "pass",
                },
                baseline_meta=baseline_meta,
            )
        return _rejected_report(
            "database_unreadable",
            checks_overrides={
                "path_safety": "pass",
                "baseline": "pass",
                "source_readonly": "fail",
            },
            baseline_meta=baseline_meta,
        )
    except (UnicodeError, TypeError, ValueError, OverflowError):
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        return _rejected_report(
            "malformed_observation",
            checks_overrides={
                "path_safety": "pass",
                "baseline": "pass",
                "source_readonly": "pass",
            },
            baseline_meta=baseline_meta,
        )
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    try:
        schema_version = _parse_observed_schema_version(schema_row)
        meta = _parse_observed_meta(meta_rows)
        observed_items = _parse_observed_items(item_rows)
        observed_deletions = _parse_observed_deletions(deletion_rows)
    except (_MalformedObservation, TypeError, ValueError, OverflowError, UnicodeError):
        return _rejected_report(
            "malformed_observation",
            checks_overrides={
                "path_safety": "pass",
                "baseline": "pass",
                "source_readonly": "pass",
            },
            baseline_meta=baseline_meta,
        )
    try:
        source_sha_after = cd.sha256_file(guarded)
        source_unchanged = source_sha_after == source_sha_before
    except OSError:
        source_unchanged = False
    checks["source_readonly"] = "pass"
    checks["source_unchanged"] = "pass" if source_unchanged else "fail"
    checks["integrity_check"] = "pass" if integrity_rows == ["ok"] else "fail"
    checks["foreign_key_check"] = "pass" if not fk_rows else "fail"
    faults: set[str] = set()
    if not source_unchanged:
        faults.add("source_modified_during_diagnosis")
    if integrity_rows != ["ok"] or fk_rows:
        faults.add("physical_check_failed")

    baseline_format = baseline["model_format"]
    expected_schema_version = baseline["schema_version"]
    expected_authority = baseline["workspace_authority_sha256"]
    model_format_matches = meta.get("format") == baseline_format
    schema_version_matches = schema_version == expected_schema_version
    if not (model_format_matches and schema_version_matches):
        faults.add("model_version_mismatch")
        checks["model_version"] = "fail"
    else:
        checks["model_version"] = "pass"
    observed_authority = None
    if (
        isinstance(meta.get("format"), str)
        and isinstance(meta.get("workspace_id"), str)
        and isinstance(meta.get("nonce"), str)
    ):
        observed_authority = _authority_digest(
            meta["format"], meta["workspace_id"], meta["nonce"]
        )
    authority_matches = observed_authority == expected_authority
    if not authority_matches:
        faults.add("authority_mismatch")
        checks["authority"] = "fail"
    else:
        checks["authority"] = "pass"

    expected_items: dict[tuple[str, str], dict[str, Any]] = {}
    expected_by_item_key: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    expected_scopes: dict[str, dict[str, Any]] = {}
    for scope in baseline["scopes"]:
        token = scope["scope_token"]
        expected_scopes[token] = scope
        for item in scope["items"]:
            key = (token, item["item_key"])
            expected_items[key] = item
            expected_by_item_key.setdefault(item["item_key"], []).append((token, item))
    observed_scopes: set[str] = set()
    for scope_token, _item_key_value in observed_items:
        observed_scopes.add(scope_token)
    for scope_token, _item_key_value in observed_deletions:
        observed_scopes.add(scope_token)
    expected_scope_tokens = set(expected_scopes)
    if observed_scopes != expected_scope_tokens:
        faults.add("scope_mismatch")
        checks["scope_set"] = "fail"
    else:
        checks["scope_set"] = "pass"
    checks["tombstones"] = "pass"
    checks["items"] = "pass"
    checks["data_content"] = "pass"
    checks["search_text"] = "pass"
    checks["watermark"] = "pass"

    # Observed watermarks per scope and top-level.
    scope_item_rows: dict[str, list[dict[str, Any]]] = {}
    scope_del_counts: dict[str, int] = {}
    for (scope_token, _item_key_value), item in observed_items.items():
        scope_item_rows.setdefault(scope_token, []).append(item)
    for (scope_token, _item_key_value) in observed_deletions:
        scope_del_counts[scope_token] = scope_del_counts.get(scope_token, 0) + 1
    watermark_mismatch_count = 0
    for scope_token in expected_scope_tokens | observed_scopes:
        rows = scope_item_rows.get(scope_token, [])
        observed_wm = _compute_watermark(
            [row["state"] for row in rows],
            [row["version"] for row in rows],
            [row["updated_at"] for row in rows],
            scope_del_counts.get(scope_token, 0),
        )
        if scope_token in expected_scopes:
            if observed_wm != expected_scopes[scope_token]["watermark"]:
                watermark_mismatch_count += 1
    observed_top_wm = _compute_watermark(
        [row["state"] for row in observed_items.values()],
        [row["version"] for row in observed_items.values()],
        [row["updated_at"] for row in observed_items.values()],
        len(observed_deletions),
    )
    observed_top_wm["scope_count"] = len(observed_scopes)
    if observed_top_wm != baseline["watermark"]:
        watermark_mismatch_count += 1
    if watermark_mismatch_count:
        faults.add("watermark_mismatch")
        checks["watermark"] = "fail"

    missing_row_count = 0
    unexpected_row_count = 0
    version_regression_count = 0
    version_divergence_count = 0
    tombstone_fault_count = 0
    tombstone_orphan_count = 0
    resurrection_count = 0
    deletion_residue_count = 0
    scope_isolation_count = 0
    data_mismatch_count = 0
    search_text_mismatch_count = 0

    for key, expected in expected_items.items():
        scope_token, item_key = key
        observed = observed_items.get(key)
        expected_del = expected["deletion"]
        observed_del = observed_deletions.get(key)
        if observed is None:
            missing_row_count += 1
            faults.add("row_missing")
            checks["items"] = "fail"
            continue
        obs_state = observed["state"]
        exp_state = expected["state"]
        # Cross-scope same-ID content mixing.
        if (
            observed["payload_digest"] != expected["payload_digest"]
            and observed["payload_digest"] is not None
        ):
            for other_scope, other_expected in expected_by_item_key.get(item_key, []):
                if (
                    other_scope != scope_token
                    and other_expected["payload_digest"] == observed["payload_digest"]
                ):
                    scope_isolation_count += 1
                    faults.add("scope_isolation_violation")
                    checks["scope_set"] = "fail"
                    break
        if (
            observed["search_digest"] != expected["search_digest"]
            and observed["search_digest"] is not None
        ):
            for other_scope, other_expected in expected_by_item_key.get(item_key, []):
                if (
                    other_scope != scope_token
                    and other_expected["search_digest"] == observed["search_digest"]
                ):
                    scope_isolation_count += 1
                    faults.add("scope_isolation_violation")
                    checks["scope_set"] = "fail"
                    break
        # Tombstone association and state transitions.
        if obs_state == "active" and observed_del is not None:
            tombstone_fault_count += 1
            faults.add("tombstone_mismatch")
            checks["tombstones"] = "fail"
        if obs_state == "deleted" and observed_del is None:
            tombstone_fault_count += 1
            faults.add("tombstone_mismatch")
            checks["tombstones"] = "fail"
        if (
            exp_state == "deleted"
            and obs_state == "deleted"
            and observed_del is not None
            and expected_del is not None
            and observed_del != expected_del
        ):
            tombstone_fault_count += 1
            faults.add("tombstone_mismatch")
            checks["tombstones"] = "fail"
        if exp_state == "deleted" and obs_state == "active":
            resurrection_count += 1
            faults.add("resurrection")
            checks["tombstones"] = "fail"
        if exp_state == "active" and obs_state == "deleted":
            tombstone_fault_count += 1
            faults.add("tombstone_mismatch")
            checks["tombstones"] = "fail"
        if obs_state == "deleted" and (
            observed["payload_digest"] is not None
            or observed["search_digest"] is not None
        ):
            deletion_residue_count += 1
            faults.add("deletion_residue")
            checks["tombstones"] = "fail"
        # Version comparison.
        if observed["version"] < expected["version"]:
            version_regression_count += 1
            faults.add("version_regression")
            checks["watermark"] = "fail"
        elif observed["version"] > expected["version"]:
            version_divergence_count += 1
            faults.add("version_divergence")
            checks["watermark"] = "fail"
        # Content/search checks.
        if exp_state == obs_state:
            if obs_state == "active":
                if (
                    observed["payload_digest"] is None
                    or observed["payload_digest"] != expected["payload_digest"]
                    or observed["kind_digest"] != expected["kind_digest"]
                    or observed["updated_at"] != expected["updated_at"]
                ):
                    data_mismatch_count += 1
                    faults.add("data_mismatch")
                    checks["data_content"] = "fail"
                if (
                    observed["search_digest"] is None
                    or observed["search_digest"] != expected["search_digest"]
                ):
                    search_text_mismatch_count += 1
                    faults.add("search_text_mismatch")
                    checks["search_text"] = "fail"
            else:
                if (
                    observed["kind_digest"] != expected["kind_digest"]
                    or observed["updated_at"] != expected["updated_at"]
                ):
                    data_mismatch_count += 1
                    faults.add("data_mismatch")
                    checks["data_content"] = "fail"
                if observed["payload_digest"] is not None or observed["search_digest"] is not None:
                    # Already classified as deletion_residue above.
                    pass
        elif exp_state == "deleted" and obs_state == "active":
            if observed["payload_digest"] is None:
                data_mismatch_count += 1
                faults.add("data_mismatch")
                checks["data_content"] = "fail"
            if observed["search_digest"] is None:
                search_text_mismatch_count += 1
                faults.add("search_text_mismatch")
                checks["search_text"] = "fail"

    for key, observed in observed_items.items():
        if key in expected_items:
            continue
        unexpected_row_count += 1
        faults.add("row_unexpected")
        checks["items"] = "fail"
        observed_del = observed_deletions.get(key)
        if observed["state"] == "active" and observed_del is not None:
            tombstone_fault_count += 1
            faults.add("tombstone_mismatch")
            checks["tombstones"] = "fail"
        if observed["state"] == "deleted" and observed_del is None:
            tombstone_fault_count += 1
            faults.add("tombstone_mismatch")
            checks["tombstones"] = "fail"
        if observed["state"] == "deleted" and (
            observed["payload_digest"] is not None
            or observed["search_digest"] is not None
        ):
            deletion_residue_count += 1
            faults.add("deletion_residue")
            checks["tombstones"] = "fail"

    for key in observed_deletions:
        if key not in observed_items:
            tombstone_orphan_count += 1
            faults.add("tombstone_orphan")
            checks["tombstones"] = "fail"

    database.update(
        {
            "schema_version": schema_version,
            "expected_schema_version": expected_schema_version,
            "model_format_matches": model_format_matches,
            "authority_matches": authority_matches,
            "scope_count": len(observed_scopes),
            "expected_scope_count": len(expected_scopes),
            "observed_item_count": len(observed_items),
            "expected_item_count": baseline["watermark"]["item_count"],
            "observed_deletion_count": len(observed_deletions),
            "expected_deletion_count": baseline["watermark"]["deletion_count"],
            "missing_row_count": missing_row_count,
            "unexpected_row_count": unexpected_row_count,
            "watermark_mismatch_count": watermark_mismatch_count,
            "version_regression_count": version_regression_count,
            "version_divergence_count": version_divergence_count,
            "tombstone_fault_count": tombstone_fault_count,
            "tombstone_orphan_count": tombstone_orphan_count,
            "resurrection_count": resurrection_count,
            "deletion_residue_count": deletion_residue_count,
            "scope_isolation_count": scope_isolation_count,
            "data_mismatch_count": data_mismatch_count,
            "search_text_mismatch_count": search_text_mismatch_count,
            "baseline_watermark_max_version": baseline["watermark"]["max_version"],
            "observed_watermark_max_version": observed_top_wm["max_version"],
            "baseline_watermark_max_updated_at": baseline["watermark"]["max_updated_at"],
            "observed_watermark_max_updated_at": observed_top_wm["max_updated_at"],
            "integrity_check": "ok" if integrity_rows == ["ok"] else "failed",
            "foreign_key_check": "ok" if not fk_rows else "failed",
            "source_sha256": source_sha_before,
            "source_unchanged": source_unchanged,
        }
    )
    report = _build_report(
        faults=faults,
        checks=checks,
        database=database,
        baseline_meta=baseline_meta,
    )
    validate_logical_report(report)
    return report


def _validate_baseline_meta(meta: Any) -> None:
    if meta is None:
        return
    if type(meta) is not dict or set(meta) != BASELINE_META_KEYS:
        raise LogicalValidationError("baseline metadata fields invalid")
    if (
        type(meta["format"]) is not str
        or meta["format"] != BASELINE_FORMAT
        or type(meta["format_version"]) is not int
        or meta["format_version"] != BASELINE_VERSION
        or type(meta["model_format"]) is not str
        or meta["model_format"] != WAL_SOURCE_FORMAT
        or type(meta["schema_version"]) is not int
        or meta["schema_version"] != EXPECTED_SCHEMA_VERSION
    ):
        raise LogicalValidationError("baseline metadata values invalid")
    for key in (
        "scope_count",
        "item_count",
        "deletion_count",
        "max_version",
        "max_updated_at",
    ):
        if not _is_nonneg_int(meta[key]):
            raise LogicalValidationError("baseline metadata counts invalid")
    if not _is_hex64(meta["digest"]):
        raise LogicalValidationError("baseline metadata digest invalid")


def _validate_logical_report_inner(report: Any) -> None:
    if type(report) is not dict or set(report) != TOP_KEYS:
        raise LogicalValidationError("logical report fields invalid")
    if (
        type(report["format"]) is not str
        or report["format"] != DIAGNOSTIC_FORMAT
        or type(report["format_version"]) is not int
        or report["format_version"] != DIAGNOSTIC_VERSION
        or report["synthetic_only"] is not True
        or report["test_only"] is not True
        or type(report["report_kind"]) is not str
        or report["report_kind"] != REPORT_KIND
        or not _is_utc_timestamp(report["generated_at"])
    ):
        raise LogicalValidationError("logical report header invalid")
    health = report["health"]
    if type(health) is not str or health not in HEALTH_VALUES:
        raise LogicalValidationError("logical report health invalid")
    healthy = report["healthy"]
    if type(healthy) is not bool or healthy is not (health == "healthy"):
        raise LogicalValidationError("logical report health flag mismatch")
    faults = report["faults"]
    if type(faults) is not list:
        raise LogicalValidationError("logical report faults invalid")
    codes: list[str] = []
    for fault in faults:
        if type(fault) is not dict or set(fault) != {
            "code",
            "category",
            "severity",
            "retryable",
            "message_key",
        }:
            raise LogicalValidationError("logical fault fields invalid")
        code = fault["code"]
        if type(code) is not str or code not in FAULT_CATALOG:
            raise LogicalValidationError("logical fault code invalid")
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
            raise LogicalValidationError("logical fault values invalid")
        codes.append(code)
    if codes != sorted(set(codes)):
        raise LogicalValidationError("logical faults ordering invalid")
    fault_count = report["fault_count"]
    if type(fault_count) is not int or fault_count != len(faults):
        raise LogicalValidationError("logical fault count invalid")
    categories = report["fault_categories"]
    if (
        type(categories) is not list
        or any(type(item) is not str for item in categories)
        or categories != sorted({FAULT_CATALOG[code]["category"] for code in codes})
    ):
        raise LogicalValidationError("logical fault categories invalid")
    checks = report["checks"]
    if type(checks) is not dict or set(checks) != set(CHECK_KEYS):
        raise LogicalValidationError("logical checks fields invalid")
    for value in checks.values():
        if type(value) is not str or value not in CHECK_STATUSES:
            raise LogicalValidationError("logical check status invalid")
    database = report["database"]
    if type(database) is not dict or set(database) != DATABASE_KEYS:
        raise LogicalValidationError("logical database fields invalid")
    count_keys = (
        "scope_count",
        "expected_scope_count",
        "observed_item_count",
        "expected_item_count",
        "observed_deletion_count",
        "expected_deletion_count",
        "missing_row_count",
        "unexpected_row_count",
        "watermark_mismatch_count",
        "version_regression_count",
        "version_divergence_count",
        "tombstone_fault_count",
        "tombstone_orphan_count",
        "resurrection_count",
        "deletion_residue_count",
        "scope_isolation_count",
        "data_mismatch_count",
        "search_text_mismatch_count",
        "baseline_watermark_max_version",
        "observed_watermark_max_version",
        "baseline_watermark_max_updated_at",
        "observed_watermark_max_updated_at",
    )
    for key in count_keys:
        value = database[key]
        if value is not None and not _is_nonneg_int(value):
            raise LogicalValidationError("logical database count invalid")
    schema_version = database["schema_version"]
    if schema_version is not None and type(schema_version) is not int:
        raise LogicalValidationError("logical schema version type invalid")
    expected_version = database["expected_schema_version"]
    if expected_version is not None and not _is_nonneg_int(expected_version):
        raise LogicalValidationError("logical expected version invalid")
    for key in ("model_format_matches", "authority_matches", "source_unchanged"):
        value = database[key]
        if value is not None and type(value) is not bool:
            raise LogicalValidationError("logical database bool invalid")
    for key in ("integrity_check", "foreign_key_check"):
        value = database[key]
        if type(value) is not str or value not in ("ok", "failed", "not_run"):
            raise LogicalValidationError("logical database physical status invalid")
    source_sha = database["source_sha256"]
    if source_sha is not None and not _is_hex64(source_sha):
        raise LogicalValidationError("logical source digest invalid")
    meta = report["baseline"]
    _validate_baseline_meta(meta)
    redaction = report["redaction"]
    if type(redaction) is not dict or set(redaction) != REDACTION_KEYS:
        raise LogicalValidationError("logical redaction fields invalid")
    if (
        type(redaction["policy"]) is not str
        or redaction["policy"] != REDACTION_POLICY
        or redaction["raw_content_exported"] is not False
        or redaction["item_or_scope_ids_exported"] is not False
        or redaction["sql_or_exception_text_exported"] is not False
        or redaction["absolute_paths_exported"] is not False
    ):
        raise LogicalValidationError("logical redaction values invalid")
    try:
        serialized = json.dumps(
            report, ensure_ascii=False, sort_keys=True, allow_nan=False
        )
    except (TypeError, ValueError, OverflowError) as exc:
        raise LogicalValidationError("logical report serialization invalid") from exc
    if any(token in serialized for token in ("/", "\\", "\x00")):
        raise LogicalValidationError("logical report contains path/control chars")
    code_set = set(codes)

    if health == "rejected":
        if not codes or not code_set <= REJECTED_CODES:
            raise LogicalValidationError("rejected logical report faults invalid")
        if meta is not None:
            _validate_baseline_meta(meta)
        if (
            database["integrity_check"] != "not_run"
            or database["foreign_key_check"] != "not_run"
            or database["source_sha256"] is not None
            or database["source_unchanged"] is not None
            or database["schema_version"] is not None
            or database["expected_schema_version"] is not None
        ):
            raise LogicalValidationError("rejected logical database metadata invalid")
        for key in count_keys:
            if database[key] is not None:
                raise LogicalValidationError("rejected logical count should be null")
        for key in ("authority", "model_version", "scope_set", "watermark", "tombstones", "items", "data_content", "search_text"):
            if checks[key] != "not_run":
                raise LogicalValidationError("rejected logical check invalid")
        if checks["source_unchanged"] != "not_run":
            raise LogicalValidationError("rejected source change check invalid")
        if checks["path_safety"] not in ("pass", "fail") or checks["baseline"] not in (
            "pass",
            "fail",
            "not_run",
        ) or checks["source_readonly"] not in ("pass", "fail", "not_run"):
            raise LogicalValidationError("rejected logical check status invalid")
        if "unsafe_workspace_path" in code_set and checks["path_safety"] != "fail":
            raise LogicalValidationError("unsafe path report inconsistency")
        if "malformed_observation" in code_set:
            if (
                code_set != {"malformed_observation"}
                or checks["path_safety"] != "pass"
                or checks["baseline"] != "pass"
                or checks["source_readonly"] != "pass"
                or meta is None
            ):
                raise LogicalValidationError("malformed observation report inconsistent")
        elif checks["source_readonly"] == "pass":
            raise LogicalValidationError("rejected source_readonly invalid")
        return

    if meta is None:
        raise LogicalValidationError("non-rejected report lacks baseline")
    if health == "healthy":
        if codes or fault_count != 0:
            raise LogicalValidationError("healthy logical report has faults")
        if any(value == "fail" for value in checks.values()):
            raise LogicalValidationError("healthy logical report has failed checks")
        for key in (
            "path_safety",
            "baseline",
            "source_readonly",
            "authority",
            "model_version",
            "scope_set",
            "watermark",
            "tombstones",
            "items",
            "data_content",
            "search_text",
            "integrity_check",
            "foreign_key_check",
            "source_unchanged",
        ):
            if checks[key] != "pass":
                raise LogicalValidationError("healthy logical check missing")
        if (
            source_sha is None
            or database["source_unchanged"] is not True
            or database["model_format_matches"] is not True
            or database["authority_matches"] is not True
            or schema_version != expected_version
            or expected_version is None
            or expected_version < 0
            or database["scope_count"] != database["expected_scope_count"]
            or database["observed_item_count"] != database["expected_item_count"]
            or database["observed_deletion_count"]
            != database["expected_deletion_count"]
            or database["baseline_watermark_max_version"]
            != database["observed_watermark_max_version"]
            or database["baseline_watermark_max_updated_at"]
            != database["observed_watermark_max_updated_at"]
        ):
            raise LogicalValidationError("healthy logical metadata mismatch")
        for key in (
            "missing_row_count",
            "unexpected_row_count",
            "watermark_mismatch_count",
            "version_regression_count",
            "version_divergence_count",
            "tombstone_fault_count",
            "tombstone_orphan_count",
            "resurrection_count",
            "deletion_residue_count",
            "scope_isolation_count",
            "data_mismatch_count",
            "search_text_mismatch_count",
        ):
            if database[key] != 0:
                raise LogicalValidationError("healthy logical count non-zero")
        if (
            meta["schema_version"] != expected_version
            or meta["item_count"] != database["expected_item_count"]
            or meta["deletion_count"] != database["expected_deletion_count"]
            or meta["scope_count"] != database["expected_scope_count"]
            or meta["max_version"] != database["baseline_watermark_max_version"]
            or meta["max_updated_at"]
            != database["baseline_watermark_max_updated_at"]
        ):
            raise LogicalValidationError("healthy baseline metadata mismatch")
    else:
        if not codes or code_set & REJECTED_CODES:
            raise LogicalValidationError("inconsistent logical report faults invalid")
        if (
            checks["path_safety"] != "pass"
            or checks["baseline"] != "pass"
            or checks["source_readonly"] != "pass"
        ):
            raise LogicalValidationError("inconsistent logical base checks invalid")
        if meta["schema_version"] != database["expected_schema_version"]:
            raise LogicalValidationError("inconsistent baseline schema mismatch")
        if source_sha is None or database["source_unchanged"] is None:
            raise LogicalValidationError("inconsistent source metadata missing")
        if database["source_unchanged"] is True:
            if checks["source_unchanged"] != "pass":
                raise LogicalValidationError("inconsistent source pass missing")
        elif database["source_unchanged"] is False:
            if (
                checks["source_unchanged"] != "fail"
                or "source_modified_during_diagnosis" not in code_set
            ):
                raise LogicalValidationError("inconsistent source modified metadata")
        else:
            raise LogicalValidationError("inconsistent source flag invalid")
        # Counts/faults/check status tight coupling.
        coupling = (
            ("row_missing", "missing_row_count"),
            ("row_unexpected", "unexpected_row_count"),
            ("watermark_mismatch", "watermark_mismatch_count"),
            ("version_regression", "version_regression_count"),
            ("version_divergence", "version_divergence_count"),
            ("tombstone_mismatch", "tombstone_fault_count"),
            ("tombstone_orphan", "tombstone_orphan_count"),
            ("resurrection", "resurrection_count"),
            ("deletion_residue", "deletion_residue_count"),
            ("scope_isolation_violation", "scope_isolation_count"),
            ("data_mismatch", "data_mismatch_count"),
            ("search_text_mismatch", "search_text_mismatch_count"),
        )
        for code, count_key in coupling:
            count_value = database[count_key]
            if type(count_value) is not int:
                raise LogicalValidationError("logical coupling count missing")
            if (code in code_set) != (count_value > 0):
                raise LogicalValidationError("logical fault/count mismatch")
        if (
            checks["items"] == "fail"
        ) != (database["missing_row_count"] > 0 or database["unexpected_row_count"] > 0):
            raise LogicalValidationError("logical items check mismatch")
        if (
            checks["watermark"] == "fail"
        ) != (
            database["watermark_mismatch_count"] > 0
            or database["version_regression_count"] > 0
            or database["version_divergence_count"] > 0
        ):
            raise LogicalValidationError("logical watermark check mismatch")
        if (
            checks["tombstones"] == "fail"
        ) != (
            database["tombstone_fault_count"] > 0
            or database["tombstone_orphan_count"] > 0
            or database["resurrection_count"] > 0
            or database["deletion_residue_count"] > 0
        ):
            raise LogicalValidationError("logical tombstone check mismatch")
        if (
            checks["scope_set"] == "fail"
        ) != (
            "scope_mismatch" in code_set
            or database["scope_isolation_count"] > 0
        ):
            raise LogicalValidationError("scope set check mismatch")
        if (checks["data_content"] == "fail") != (database["data_mismatch_count"] > 0):
            raise LogicalValidationError("data content check mismatch")
        if (checks["search_text"] == "fail") != (
            database["search_text_mismatch_count"] > 0
        ):
            raise LogicalValidationError("search text check mismatch")
        if (
            "scope_mismatch" in code_set
            and checks["scope_set"] != "fail"
        ):
            raise LogicalValidationError("scope mismatch check invalid")
        if (
            "model_version_mismatch" in code_set
            and checks["model_version"] != "fail"
        ):
            raise LogicalValidationError("model version check invalid")
        if checks["model_version"] == "fail" and "model_version_mismatch" not in code_set:
            raise LogicalValidationError("model version fault missing")
        if "authority_mismatch" in code_set and checks["authority"] != "fail":
            raise LogicalValidationError("authority check invalid")
        if checks["authority"] == "fail" and "authority_mismatch" not in code_set:
            raise LogicalValidationError("authority fault missing")
        if checks["source_unchanged"] == "pass" and "source_modified_during_diagnosis" in code_set:
            raise LogicalValidationError("source fault with pass check")
        physical_pairs = {"pass": "ok", "fail": "failed", "not_run": "not_run"}
        for check_key, db_key in (
            ("integrity_check", "integrity_check"),
            ("foreign_key_check", "foreign_key_check"),
        ):
            if physical_pairs[checks[check_key]] != database[db_key]:
                raise LogicalValidationError("physical check metadata mismatch")
        physical_failed = (
            checks["integrity_check"] == "fail"
            or checks["foreign_key_check"] == "fail"
            or database["integrity_check"] == "failed"
            or database["foreign_key_check"] == "failed"
        )
        if ("physical_check_failed" in code_set) != physical_failed:
            raise LogicalValidationError("physical fault/check mismatch")


def validate_logical_report(report: Any) -> None:
    try:
        _validate_logical_report_inner(report)
    except LogicalValidationError:
        raise
    except Exception as exc:
        raise LogicalValidationError("invalid logical report structure") from exc


def write_logical_report(
    ws: lc.Workspace,
    name: str,
    report: dict[str, Any],
    *,
    fault_hook: Callable[[str], None] | None = None,
) -> Path:
    if not isinstance(name, str) or not REPORT_NAME_RE.fullmatch(name):
        raise LogicalValidationError("invalid logical report name")
    validate_logical_report(report)
    target = ws.work_root / f"logical-report-{name}.json"
    target = cd.guard_direct_child_target(
        ws.root, ws.work_root, target, LogicalSafetyError, sidecar_suffixes=()
    )
    staging = ws.work_root / f"{REPORT_STAGING_PREFIX}report-{name}.json"
    staging = cd.guard_direct_child_target(
        ws.root, ws.work_root, staging, LogicalSafetyError, sidecar_suffixes=()
    )
    data = cd.json_bytes(report)
    created_identity: tuple[int, int] | None = None
    published = False
    try:
        try:
            fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise LogicalSafetyError("report staging collision") from exc
        except OSError as exc:
            raise LogicalSafetyError("report staging unavailable") from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise LogicalSafetyError("report staging not regular")
            created_identity = (st.st_dev, st.st_ino)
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
        try:
            st = os.lstat(staging)
            target = cd.guard_direct_child_target(
                ws.root, ws.work_root, target, LogicalSafetyError, sidecar_suffixes=()
            )
        except OSError as exc:
            raise LogicalSafetyError("report staging missing") from exc
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or (st.st_dev, st.st_ino) != created_identity
        ):
            raise LogicalSafetyError("report staging replaced or aliased")
        if staging.read_bytes() != data:
            raise LogicalSafetyError("report staging content changed")
        try:
            cd.publish_hardlink_no_overwrite(staging, target)
        except FileExistsError as exc:
            raise LogicalSafetyError("refusing to overwrite existing report") from exc
        published = True
        try:
            tst = os.lstat(target)
            sst = os.lstat(staging)
        except OSError as exc:
            raise LogicalSafetyError("published report link missing") from exc
        if (
            stat.S_ISLNK(tst.st_mode)
            or not stat.S_ISREG(tst.st_mode)
            or (tst.st_dev, tst.st_ino) != created_identity
            or (sst.st_dev, sst.st_ino) != created_identity
            or tst.st_nlink != 2
            or sst.st_nlink != 2
        ):
            raise LogicalSafetyError("published report link mismatch")
        os.unlink(staging)
        cd.fsync_dir(ws.work_root)
        final_st = os.lstat(target)
        if (
            stat.S_ISLNK(final_st.st_mode)
            or not stat.S_ISREG(final_st.st_mode)
            or final_st.st_nlink != 1
            or (final_st.st_dev, final_st.st_ino) != created_identity
            or target.read_bytes() != data
        ):
            raise LogicalSafetyError("published report changed")
        parsed = cd.strict_json_loads(target.read_text(encoding="utf-8"))
        validate_logical_report(parsed)
        if fault_hook is not None:
            fault_hook("after_publish")
        return target
    except BaseException:
        if published and created_identity is not None:
            try:
                st = os.lstat(target)
                if (
                    stat.S_ISREG(st.st_mode)
                    and not stat.S_ISLNK(st.st_mode)
                    and (st.st_dev, st.st_ino) == created_identity
                ):
                    os.unlink(target)
                    cd.fsync_dir(ws.work_root)
            except OSError:
                pass
        if created_identity is not None:
            try:
                st = os.lstat(staging)
                if (
                    stat.S_ISREG(st.st_mode)
                    and not stat.S_ISLNK(st.st_mode)
                    and st.st_nlink == 1
                    and (st.st_dev, st.st_ino) == created_identity
                ):
                    os.unlink(staging)
            except OSError:
                pass
        raise


def _guard_case_target(ws: lc.Workspace, name: str) -> Path:
    if not isinstance(name, str) or not REPORT_NAME_RE.fullmatch(name):
        raise LogicalValidationError("invalid case name")
    target = ws.work_root / f"case-{name}.sqlite3"
    return cd.guard_direct_child_target(
        ws.root, ws.work_root, target, LogicalSafetyError, sidecar_suffixes=()
    )


def _copy_source_case(ws: lc.Workspace, name: str) -> Path:
    target = _guard_case_target(ws, name)
    with open(ws.source_path, "rb") as src_f, open(target, "xb") as dst_f:
        while True:
            chunk = src_f.read(1024 * 1024)
            if not chunk:
                break
            dst_f.write(chunk)
        dst_f.flush()
        os.fsync(dst_f.fileno())
    cd.fsync_dir(ws.work_root)
    return target


def _mutate_case(path: Path, mutate: Callable[[sqlite3.Connection], None]) -> None:
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        mutate(conn)
    finally:
        conn.close()
    cd.fsync_file(path)


def _create_logical_workspace() -> lc.Workspace:
    return lc.Workspace.create()


def _setup_logical_source(
    ws: lc.Workspace,
) -> tuple[Path, str, dict[str, int]]:
    mt.create_synthetic_source(
        ws,
        item_count_per_scope=12,
        deleted_every=7,
        with_fts=False,
    )
    return create_trusted_logical_baseline(ws, name="trusted")


def _scenario_healthy() -> dict[str, Any]:
    ws = _create_logical_workspace()
    checks: dict[str, bool] = {}
    try:
        baseline_path, trust_digest, trust_watermark = _setup_logical_source(ws)
        source_sha = cd.sha256_file(ws.source_path)
        baseline_sha = cd.sha256_file(baseline_path)
        report = diagnose_logical_database(
            ws,
            ws.source_path,
            baseline_path=baseline_path,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report)
        checks["healthy_report"] = (
            report["health"] == "healthy"
            and report["healthy"] is True
            and report["faults"] == []
            and report["fault_count"] == 0
        )
        checks["all_checks_pass"] = all(
            report["checks"][key] == "pass" for key in CHECK_KEYS
        )
        checks["physical_checks_normal"] = (
            report["database"]["integrity_check"] == "ok"
            and report["database"]["foreign_key_check"] == "ok"
            and report["checks"]["integrity_check"] == "pass"
            and report["checks"]["foreign_key_check"] == "pass"
        )
        checks["baseline_and_counts"] = (
            report["baseline"]["scope_count"] == 6
            and report["database"]["observed_item_count"]
            == report["database"]["expected_item_count"]
            == 72
            and report["database"]["observed_deletion_count"]
            == report["database"]["expected_deletion_count"]
            == 6
            and report["database"]["baseline_watermark_max_version"]
            == report["database"]["observed_watermark_max_version"]
            == 2
        )
        checks["source_unchanged"] = (
            cd.sha256_file(ws.source_path) == source_sha
            and report["database"]["source_unchanged"] is True
            and report["database"]["source_sha256"] == source_sha
        )
        baseline_text = baseline_path.read_text(encoding="utf-8")
        report_text = json.dumps(report, ensure_ascii=False, sort_keys=True)
        checks["baseline_redacted"] = (
            "owner-alpha" not in baseline_text
            and "payload-owner" not in baseline_text
            and "activeitem" not in baseline_text
            and "item_id" not in baseline_text
            and "workspace_id" not in baseline_text
        )
        checks["report_redacted"] = (
            "owner-alpha" not in report_text
            and "payload-owner" not in report_text
            and "activeitem" not in report_text
            and "item_id" not in report_text
            and "workspace_id" not in report_text
            and "/" not in report_text
            and "\\" not in report_text
        )
        published = write_logical_report(ws, "healthy-report", report)
        parsed = cd.strict_json_loads(published.read_text(encoding="utf-8"))
        validate_logical_report(parsed)
        checks["report_publish_validates"] = parsed == report
        checks["baseline_unchanged"] = cd.sha256_file(baseline_path) == baseline_sha
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _check_logical_case(
    ws: lc.Workspace,
    baseline_path: Path,
    trusted_digest: str,
    trusted_watermark: dict[str, int],
    name: str,
    mutate: Callable[[sqlite3.Connection], None],
    *,
    expected_codes: set[str],
    forbidden_text: str,
    source_sha: str,
) -> tuple[bool, dict[str, Any]]:
    case = _copy_source_case(ws, name)
    _mutate_case(case, mutate)
    case_sha = cd.sha256_file(case)
    baseline_sha = cd.sha256_file(baseline_path)
    report = diagnose_logical_database(
        ws,
        case,
        baseline_path=baseline_path,
        trusted_digest=trusted_digest,
        trusted_watermark=trusted_watermark,
    )
    validate_logical_report(report)
    codes = {fault["code"] for fault in report["faults"]}
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    published = write_logical_report(ws, f"case-{name}", report)
    parsed = cd.strict_json_loads(published.read_text(encoding="utf-8"))
    validate_logical_report(parsed)
    return (
        report["health"] == "inconsistent"
        and expected_codes <= codes
        and report["database"]["integrity_check"] == "ok"
        and report["database"]["foreign_key_check"] == "ok"
        and report["checks"]["integrity_check"] == "pass"
        and report["checks"]["foreign_key_check"] == "pass"
        and forbidden_text not in serialized
        and "owner-alpha" not in serialized
        and "payload-owner" not in serialized
        and "activeitem" not in serialized
        and "/" not in serialized
        and "\\" not in serialized
        and cd.sha256_file(case) == case_sha
        and cd.sha256_file(baseline_path) == baseline_sha
        and cd.sha256_file(ws.source_path) == source_sha,
        {
            "codes": sorted(codes),
            "health": report["health"],
            "physical": [
                report["database"]["integrity_check"],
                report["database"]["foreign_key_check"],
            ],
        },
    )


def _scenario_invariants() -> dict[str, Any]:
    ws = _create_logical_workspace()
    checks: dict[str, bool] = {}
    counts: dict[str, int] = {}
    try:
        baseline_path, trust_digest, trust_watermark = _setup_logical_source(ws)
        source_sha = cd.sha256_file(ws.source_path)
        scope0 = mt.SCOPES[0]
        scope1 = mt.SCOPES[1]

        def data_mismatch(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE items SET payload=? WHERE owner_id=? AND character_id=? AND item_id=1",
                ("SECRET_D17_PAYLOAD", scope0[0], scope0[1]),
            )

        def search_mismatch(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE items SET search_text=? WHERE owner_id=? AND character_id=? AND item_id=2",
                ("SECRET_D17_SEARCH", scope0[0], scope0[1]),
            )

        def deletion_residue(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE items SET payload=? WHERE owner_id=? AND character_id=? AND item_id=7",
                ("SECRET_D17_RESIDUE", scope0[0], scope0[1]),
            )

        def resurrection(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE items SET state='active', payload=?, search_text=? "
                "WHERE owner_id=? AND character_id=? AND item_id=7",
                (
                    "SECRET_D17_REVIVED",
                    mt._search_text(0, 7, mt._kind(7)),
                    scope0[0],
                    scope0[1],
                ),
            )

        def tombstone_missing(conn: sqlite3.Connection) -> None:
            conn.execute(
                "DELETE FROM deletions WHERE owner_id=? AND character_id=? AND item_id=7",
                (scope0[0], scope0[1]),
            )

        def tombstone_metadata(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE deletions SET deleted_at=deleted_at+1 "
                "WHERE owner_id=? AND character_id=? AND item_id=7",
                (scope0[0], scope0[1]),
            )

        def version_regression(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE items SET version=1 WHERE owner_id=? AND character_id=? AND item_id=7",
                (scope0[0], scope0[1]),
            )

        def version_divergence(conn: sqlite3.Connection) -> None:
            conn.execute(
                "UPDATE items SET version=version+1 WHERE owner_id=? AND character_id=? AND item_id=2",
                (scope0[0], scope0[1]),
            )

        def scope_isolation(conn: sqlite3.Connection) -> None:
            other = conn.execute(
                "SELECT kind,payload,search_text,version,updated_at FROM items "
                "WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope1[0], scope1[1]),
            ).fetchone()
            conn.execute(
                "UPDATE items SET kind=?,payload=?,search_text=?,version=?,updated_at=? "
                "WHERE owner_id=? AND character_id=? AND item_id=1",
                (
                    other[0],
                    other[1],
                    other[2],
                    other[3],
                    other[4],
                    scope0[0],
                    scope0[1],
                ),
            )

        def row_missing(conn: sqlite3.Connection) -> None:
            conn.execute(
                "DELETE FROM items WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            )

        def row_unexpected(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO items(owner_id,character_id,item_id,kind,payload,"
                "search_text,state,version,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    scope0[0],
                    scope0[1],
                    9999,
                    "note",
                    "SECRET_D17_EXTRA",
                    "SECRET_D17_EXTRA_SEARCH",
                    "active",
                    1,
                    mt._updated_at(0, 9999),
                ),
            )

        cases = (
            (
                "data-mismatch",
                data_mismatch,
                {"data_mismatch"},
                "SECRET_D17_PAYLOAD",
            ),
            (
                "search-mismatch",
                search_mismatch,
                {"search_text_mismatch"},
                "SECRET_D17_SEARCH",
            ),
            (
                "deletion-residue",
                deletion_residue,
                {"deletion_residue"},
                "SECRET_D17_RESIDUE",
            ),
            (
                "resurrection",
                resurrection,
                {"resurrection", "tombstone_mismatch"},
                "SECRET_D17_REVIVED",
            ),
            (
                "tombstone-missing",
                tombstone_missing,
                {"tombstone_mismatch"},
                "SECRET_D17_NEVER",
            ),
            (
                "tombstone-metadata",
                tombstone_metadata,
                {"tombstone_mismatch"},
                "SECRET_D17_NEVER",
            ),
            (
                "version-regression",
                version_regression,
                {"version_regression"},
                "SECRET_D17_NEVER",
            ),
            (
                "version-divergence",
                version_divergence,
                {"version_divergence"},
                "SECRET_D17_NEVER",
            ),
            (
                "scope-isolation",
                scope_isolation,
                {"scope_isolation_violation", "data_mismatch"},
                "SECRET_D17_NEVER",
            ),
            (
                "row-missing",
                row_missing,
                {"row_missing"},
                "SECRET_D17_NEVER",
            ),
            (
                "row-unexpected",
                row_unexpected,
                {"row_unexpected"},
                "SECRET_D17_EXTRA",
            ),
        )
        for name, mutate, expected, forbidden in cases:
            passed, detail = _check_logical_case(
                ws,
                baseline_path,
                trust_digest,
                trust_watermark,
                name,
                mutate,
                expected_codes=expected,
                forbidden_text=forbidden,
                source_sha=source_sha,
            )
            checks[name.replace("-", "_")] = passed
            counts[name] = len(detail["codes"])
        # exp active -> deleted with residue must count deletion residue once.
        residue_case = _copy_source_case(ws, "active-to-deleted-residue")
        _mutate_case(
            residue_case,
            lambda c: c.execute(
                "UPDATE items SET state='deleted' WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            ),
        )
        residue_report = diagnose_logical_database(
            ws,
            residue_case,
            baseline_path=baseline_path,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(residue_report)
        checks["active_to_deleted_residue_counted_once"] = (
            residue_report["health"] == "inconsistent"
            and residue_report["database"]["deletion_residue_count"] == 1
            and "deletion_residue" in [f["code"] for f in residue_report["faults"]]
            and residue_report["database"]["integrity_check"] == "ok"
            and residue_report["database"]["foreign_key_check"] == "ok"
        )

        # Fractional version is rejected as malformed observation, not coerced.
        frac_case = _copy_source_case(ws, "fractional-version")
        _mutate_case(
            frac_case,
            lambda c: c.execute(
                "UPDATE items SET version=1.5 WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            ),
        )
        frac_report = diagnose_logical_database(
            ws,
            frac_case,
            baseline_path=baseline_path,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(frac_report)
        checks["fractional_version_rejected"] = (
            frac_report["health"] == "rejected"
            and [f["code"] for f in frac_report["faults"]]
            == ["malformed_observation"]
        )
        checks["baseline_and_source_unchanged"] = (
            cd.sha256_file(ws.source_path) == source_sha
        )
        return {
            "passed": all(checks.values()),
            "checks": checks,
            "fault_code_counts": counts,
            "baseline_sha256": cd.sha256_file(baseline_path),
        }
    finally:
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_rejections() -> dict[str, Any]:
    ws = _create_logical_workspace()
    other_ws = _create_logical_workspace()
    checks: dict[str, bool] = {}
    try:
        baseline_path, trust_digest, trust_watermark = _setup_logical_source(ws)
        source_sha = cd.sha256_file(ws.source_path)
        baseline_sha = cd.sha256_file(baseline_path)
        baseline_bytes = baseline_path.read_bytes()
        baseline = cd.strict_json_loads(baseline_bytes.decode("utf-8"))

        # Missing baseline.
        missing_path = ws.work_root / "missing-baseline.json"
        report_missing = diagnose_logical_database(
            ws,
            ws.source_path,
            baseline_path=missing_path,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_missing)
        checks["missing_baseline_rejected"] = (
            report_missing["health"] == "rejected"
            and report_missing["healthy"] is False
            and [f["code"] for f in report_missing["faults"]]
            == ["baseline_missing"]
            and str(missing_path) not in json.dumps(report_missing)
        )

        # Malformed baseline.
        malformed = ws.work_root / "malformed-baseline.json"
        malformed.write_text('{"format": "bad",', encoding="utf-8")
        report_malformed = diagnose_logical_database(
            ws,
            ws.source_path,
            baseline_path=malformed,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_malformed)
        checks["malformed_baseline_rejected"] = (
            report_malformed["health"] == "rejected"
            and [f["code"] for f in report_malformed["faults"]]
            == ["baseline_invalid"]
        )

        # Tampered baseline digest/watermark.
        tampered_payload = copy.deepcopy(baseline)
        tampered_payload["watermark"]["item_count"] += 1
        tampered = ws.work_root / "tampered-baseline.json"
        tampered.write_bytes(cd.json_bytes(tampered_payload))
        report_tampered = diagnose_logical_database(
            ws,
            ws.source_path,
            baseline_path=tampered,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_tampered)
        checks["tampered_baseline_rejected"] = (
            report_tampered["health"] == "rejected"
            and [f["code"] for f in report_tampered["faults"]]
            == ["baseline_invalid"]
        )

        # Baseline from another workspace.
        mt.create_synthetic_source(
            other_ws, item_count_per_scope=4, deleted_every=2, with_fts=False
        )
        other_baseline, _other_digest, _other_watermark = (
            create_trusted_logical_baseline(
                other_ws,
                item_count_per_scope=4,
                deleted_every=2,
                name="other",
            )
        )
        foreign_baseline = ws.work_root / "foreign-baseline.json"
        foreign_baseline.write_bytes(other_baseline.read_bytes())
        # Re-author digest? Keep unmodified copy: structure valid but authority mismatch,
        # and digest itself is valid for its content -> baseline_mismatch.
        report_foreign = diagnose_logical_database(
            ws,
            ws.source_path,
            baseline_path=foreign_baseline,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_foreign)
        checks["foreign_workspace_baseline_rejected"] = (
            report_foreign["health"] == "rejected"
            and [f["code"] for f in report_foreign["faults"]]
            == ["baseline_mismatch"]
        )

        # Baseline path alias.
        baseline_link = ws.work_root / "baseline-link.json"
        os.symlink(baseline_path, baseline_link)
        report_link = diagnose_logical_database(
            ws,
            ws.source_path,
            baseline_path=baseline_link,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_link)
        checks["baseline_alias_rejected"] = (
            report_link["health"] == "rejected"
            and [f["code"] for f in report_link["faults"]]
            == ["unsafe_workspace_path"]
        )
        baseline_link.unlink()

        # Schema version mismatch.
        version_case = _copy_source_case(ws, "version-mismatch")
        _mutate_case(
            version_case,
            lambda conn: conn.execute("PRAGMA user_version=2"),
        )
        report_version = diagnose_logical_database(
            ws,
            version_case,
            baseline_path=baseline_path,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_version)
        checks["schema_version_mismatch_detected"] = (
            report_version["health"] == "inconsistent"
            and "model_version_mismatch"
            in [f["code"] for f in report_version["faults"]]
            and report_version["database"]["integrity_check"] == "ok"
            and report_version["database"]["foreign_key_check"] == "ok"
        )

        # Authority mismatch (maint_meta workspace_id changed).
        authority_case = _copy_source_case(ws, "authority-mismatch")
        _mutate_case(
            authority_case,
            lambda conn: conn.execute(
                "UPDATE maint_meta SET value=? WHERE key='workspace_id'",
                ("0" * 32,),
            ),
        )
        report_authority = diagnose_logical_database(
            ws,
            authority_case,
            baseline_path=baseline_path,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_authority)
        checks["authority_mismatch_detected"] = (
            report_authority["health"] == "inconsistent"
            and "authority_mismatch"
            in [f["code"] for f in report_authority["faults"]]
            and report_authority["database"]["integrity_check"] == "ok"
            and report_authority["database"]["foreign_key_check"] == "ok"
        )

        # Scope mismatch (extra scope row, physical checks still ok).
        scope_case = _copy_source_case(ws, "scope-mismatch")
        _mutate_case(
            scope_case,
            lambda conn: conn.execute(
                "INSERT INTO items(owner_id,character_id,item_id,kind,payload,"
                "search_text,state,version,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    "extra-owner",
                    "extra-char",
                    1,
                    "note",
                    "extra-content",
                    "extra-search",
                    "active",
                    1,
                    mt._updated_at(0, 1),
                ),
            ),
        )
        report_scope = diagnose_logical_database(
            ws,
            scope_case,
            baseline_path=baseline_path,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_scope)
        checks["scope_mismatch_detected"] = (
            report_scope["health"] == "inconsistent"
            and "scope_mismatch" in [f["code"] for f in report_scope["faults"]]
            and report_scope["checks"]["scope_set"] == "fail"
            and report_scope["database"]["integrity_check"] == "ok"
            and report_scope["database"]["foreign_key_check"] == "ok"
        )

        # Sidecar/WAL rejection and unsafe DB path.
        wal_header_case = _copy_source_case(ws, "wal-header")
        raw = bytearray(wal_header_case.read_bytes())
        raw[18] = 2
        raw[19] = 2
        wal_header_case.write_bytes(raw)
        report_wal_header = diagnose_logical_database(
            ws,
            wal_header_case,
            baseline_path=baseline_path,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_wal_header)
        checks["wal_header_rejected"] = (
            report_wal_header["health"] == "rejected"
            and [f["code"] for f in report_wal_header["faults"]]
            == ["unsupported_sidecar"]
        )
        missing_db = ws.work_root / "missing.sqlite3"
        report_missing_db = diagnose_logical_database(
            ws,
            missing_db,
            baseline_path=baseline_path,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_missing_db)
        checks["missing_db_rejected"] = (
            report_missing_db["health"] == "rejected"
            and [f["code"] for f in report_missing_db["faults"]]
            == ["database_unreadable"]
        )
        link_db = ws.work_root / "db-link.sqlite3"
        os.symlink(ws.source_path, link_db)
        report_link_db = diagnose_logical_database(
            ws,
            link_db,
            baseline_path=baseline_path,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_link_db)
        checks["db_alias_rejected"] = (
            report_link_db["health"] == "rejected"
            and [f["code"] for f in report_link_db["faults"]]
            == ["unsafe_workspace_path"]
        )
        link_db.unlink()
        # Same-workspace replacement by another valid recomputed baseline is
        # rejected by the caller-held trust anchor.
        alt_baseline, _alt_digest, _alt_watermark = create_trusted_logical_baseline(
            ws,
            name="alternate",
            trusted_revisions={(mt.SCOPES[0][0], mt.SCOPES[0][1], 1): 2},
        )
        baseline_path.write_bytes(alt_baseline.read_bytes())
        report_replaced = diagnose_logical_database(
            ws,
            ws.source_path,
            baseline_path=baseline_path,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_replaced)
        checks["replaced_valid_baseline_trust_rejected"] = (
            report_replaced["health"] == "rejected"
            and [f["code"] for f in report_replaced["faults"]]
            == ["baseline_trust_mismatch"]
        )
        baseline_path.write_bytes(baseline_bytes)

        deep_baseline = ws.work_root / "baseline-deep.json"
        deep_baseline.write_bytes(b"[" * 2500 + b"]" * 2500)
        report_deep = diagnose_logical_database(
            ws,
            ws.source_path,
            baseline_path=deep_baseline,
            trusted_digest=trust_digest,
            trusted_watermark=trust_watermark,
        )
        validate_logical_report(report_deep)
        checks["deep_nested_baseline_rejected"] = (
            report_deep["health"] == "rejected"
            and [f["code"] for f in report_deep["faults"]]
            == ["baseline_invalid"]
        )
        checks["source_and_baseline_unchanged"] = (
            cd.sha256_file(ws.source_path) == source_sha
            and cd.sha256_file(baseline_path) == baseline_sha
        )
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        ws.cleanup()
        other_ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_d16_handoff() -> dict[str, Any]:
    ws = d16.create_wal_snapshot_workspace()
    source: d16.WalSource | None = None
    checks: dict[str, bool] = {}
    try:
        source = d16.create_wal_source(ws)
        scope0 = mt.SCOPES[0]
        scope1 = mt.SCOPES[1]
        baseline_a, digest_a, watermark_a = create_trusted_logical_baseline(
            ws,
            name="baseline-a",
            trusted_revisions={(scope0[0], scope0[1], 1): 2},
        )
        baseline_b, digest_b, watermark_b = create_trusted_logical_baseline(
            ws,
            name="baseline-b",
            trusted_revisions={
                (scope0[0], scope0[1], 1): 2,
                (scope1[0], scope1[1], 2): 2,
            },
        )
        baseline_default, digest_default, watermark_default = (
            create_trusted_logical_baseline(ws, name="baseline-default")
        )
        source_main_sha = cd.sha256_file(source.source_path)
        # D17 rejects direct WAL source.
        direct_wal = diagnose_logical_database(
            ws,
            source.source_path,
            baseline_path=baseline_a,
            trusted_digest=digest_a,
            trusted_watermark=watermark_a,
        )
        validate_logical_report(direct_wal)
        checks["d17_rejects_direct_wal"] = (
            direct_wal["health"] == "rejected"
            and [f["code"] for f in direct_wal["faults"]]
            == ["unsupported_sidecar"]
        )
        with d16.open_wal_snapshot(ws, source.source_path) as session:
            fixed = session.capture("logical-a")
            d16.validate_snapshot_report(fixed.report)
            report_a = diagnose_logical_database(
                ws,
                fixed.path,
                baseline_path=baseline_a,
                trusted_digest=digest_a,
                trusted_watermark=watermark_a,
            )
            validate_logical_report(report_a)
            checks["snapshot_a_matches_revision_baseline"] = (
                report_a["health"] == "healthy"
                and report_a["healthy"] is True
                and report_a["database"]["source_sha256"]
                == cd.sha256_file(fixed.path)
            )
            report_default = diagnose_logical_database(
                ws,
                fixed.path,
                baseline_path=baseline_default,
                trusted_digest=digest_default,
                trusted_watermark=watermark_default,
            )
            validate_logical_report(report_default)
            checks["default_baseline_detects_revision"] = (
                report_default["health"] == "inconsistent"
                and "version_divergence"
                in [f["code"] for f in report_default["faults"]]
                and "data_mismatch"
                in [f["code"] for f in report_default["faults"]]
            )
            # Independent writer commits second revision after snapshot fixed.
            writer = d16._connect_rw(source.source_path)
            writer.execute("PRAGMA wal_autocheckpoint=0")
            try:
                kind, payload, search_text, version, updated_at = (
                    d16._trusted_revision_values(1, scope1, 2, 2)
                )
                writer.execute("BEGIN IMMEDIATE")
                writer.execute(
                    "UPDATE items SET kind=?, payload=?, search_text=?, version=?, "
                    "updated_at=? WHERE owner_id=? AND character_id=? AND item_id=? "
                    "AND state='active'",
                    (
                        kind,
                        payload,
                        search_text,
                        version,
                        updated_at,
                        scope1[0],
                        scope1[1],
                        2,
                    ),
                )
                writer.execute("COMMIT")
            finally:
                writer.close()
            still_fixed = session.capture("logical-b-fixed")
            d16.validate_snapshot_report(still_fixed.report)
            report_b_old = diagnose_logical_database(
                ws,
                still_fixed.path,
                baseline_path=baseline_b,
                trusted_digest=digest_b,
                trusted_watermark=watermark_b,
            )
            validate_logical_report(report_b_old)
            checks["fixed_snapshot_hides_post_snapshot_commit_logically"] = (
                report_b_old["health"] == "inconsistent"
                and "version_regression"
                in [f["code"] for f in report_b_old["faults"]]
            )
        with d16.open_wal_snapshot(ws, source.source_path) as session_next:
            next_snapshot = session_next.capture("logical-c")
            d16.validate_snapshot_report(next_snapshot.report)
            report_b_next = diagnose_logical_database(
                ws,
                next_snapshot.path,
                baseline_path=baseline_b,
                trusted_digest=digest_b,
                trusted_watermark=watermark_b,
            )
            validate_logical_report(report_b_next)
            checks["next_snapshot_matches_next_baseline"] = (
                report_b_next["health"] == "healthy"
                and report_b_next["healthy"] is True
            )
            report_a_next = diagnose_logical_database(
                ws,
                next_snapshot.path,
                baseline_path=baseline_a,
                trusted_digest=digest_a,
                trusted_watermark=watermark_a,
            )
            validate_logical_report(report_a_next)
            checks["old_baseline_detects_new_commit"] = (
                report_a_next["health"] == "inconsistent"
                and "version_divergence"
                in [f["code"] for f in report_a_next["faults"]]
            )
        checks["source_main_unchanged"] = (
            cd.sha256_file(source.source_path) == source_main_sha
        )
        checks["handoff_reports_redacted"] = (
            "owner-alpha" not in json.dumps(report_a, sort_keys=True)
            and "payload-owner" not in json.dumps(report_a, sort_keys=True)
            and "/" not in json.dumps(report_a, sort_keys=True)
        )
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        if source is not None:
            source.close()
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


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
        "error_type": type(exc).__name__,
        "fault_catalog": copy.deepcopy(FAULT_CATALOG),
        "limits": ["failed_run_is_not_a_logical_pass"],
    }


def run_logical_consistency_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    for name, func in (
        ("baseline_healthy_and_watermark", _scenario_healthy),
        ("logical_corruption_with_physical_ok", _scenario_invariants),
        ("baseline_rejections_and_version_scope", _scenario_rejections),
        ("d16_snapshot_logical_handoff", _scenario_d16_handoff),
    ):
        try:
            scenarios[name] = func()
        except Exception as exc:  # noqa: BLE001 - sanitized scenario failure
            scenarios[name] = {"passed": False, "error_type": type(exc).__name__}
    cleanup = {
        "workspace_removed": not os.path.lexists(lc.RUNTIME_DIR)
        or all(
            not entry.name.startswith(lc.WORKSPACE_PREFIX)
            for entry in lc.RUNTIME_DIR.iterdir()
        ),
        "cleanup_scope": "current_drill_workspaces_only",
    }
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
        "fault_catalog": {code: copy.deepcopy(spec) for code, spec in sorted(FAULT_CATALOG.items())},
        "redaction_policy": REDACTION_POLICY,
        "cleanup": cleanup,
        "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "limits": [
            "synthetic_sqlite_small_dataset_only",
            "logical_baseline_comparison_not_repair_or_policy",
            "reports_never_include_raw_rows_ids_paths_sql_or_errors",
        ],
    }


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_logical_consistency_drill.py",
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
            "D17 逻辑一致性诊断：对照工具工作区内可信基线与水位，只读检查 D07 合成模型"
            "逻辑不变量；无外部路径/命令参数，不修复、不制定业务策略。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D17 逻辑一致性 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D17 专项单元测试"
    )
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
                "test_logical_consistency_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_logical_consistency_drill()
    except Exception as exc:  # noqa: BLE001 - sanitized failure JSON
        report = _failure_report(exc)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
