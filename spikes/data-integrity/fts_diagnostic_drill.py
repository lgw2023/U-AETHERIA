#!/usr/bin/env python3
"""D18 FTS5 内部完整性与真实 MATCH 查询一致性诊断。

固定 D07/D09 unicode61 items_fts 合成模型：复用 D17 外部可信基线/摘要水位
校验业务逻辑，独立校验 FTS5 索引行、真实 MATCH 结果集合、删除零召回及
FTS5 integrity-check。所有可能写入的 FTS5 integrity-check 只在工作区内一次性
隔离副本运行，不改源、不自动修复；报告只输出聚合计数/摘要与固定分类。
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
import tempfile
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
import logical_consistency_drill as d17  # noqa: E402

REPORT_FORMAT = "u-aetheria.fts-diagnostic-drill-report-v1"
REPORT_VERSION = 1
DIAGNOSTIC_FORMAT = "u-aetheria.fts-consistency-report-v1"
DIAGNOSTIC_VERSION = 1
REPORT_KIND = "fts_consistency_diagnostic"
FTS_EXPECTATION_FORMAT = "u-aetheria.fts-expected-results-v1"
FTS_EXPECTATION_VERSION = 1
EXPECTED_SCHEMA_VERSION = 1
FTS_TABLE = "items_fts"
FIXED_FTS_COLUMNS = ("owner_id", "character_id", "item_id", "token_text")
FIXED_FTS_SHADOW_TABLES = {
    "items_fts_config",
    "items_fts_content",
    "items_fts_data",
    "items_fts_docsize",
    "items_fts_idx",
}
ISOLATED_COPY_NAME = "synthetic.sqlite3"
ISOLATED_SIDECAR_SUFFIXES = ("-journal", "-wal", "-shm")
ISOLATED_PREFIX = ".d18-isolated-"
REPORT_STAGING_PREFIX = ".d18-report-"
SQLITE_TIMEOUT_SECONDS = 0.25
REPORT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
QUERY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
MIXED_REPORT_FORMAT = "u-aetheria.mixed-unicode61-match-report-v1"
MIXED_REPORT_VERSION = 1
MIXED_REPORT_KIND = "mixed_unicode61_match_diagnostic"
MIXED_CHECK_KEYS = (
    "path_safety",
    "fts5_capability",
    "fixed_fts_schema",
    "all_queries_executed",
    "chinese_whole_and_substring",
    "punctuation_and_separators",
    "phrase_and_prefix",
    "case_and_diacritics",
    "scope_isolation",
    "zero_recall",
    "result_multiset_match",
    "source_unchanged",
)
MIXED_DATABASE_KEYS = {
    "fts5_available",
    "query_count",
    "observed_query_count",
    "query_error_count",
    "query_mismatch_count",
    "same_count_mismatch_count",
    "duplicate_result_count",
    "scope_filter_violation_count",
    "zero_query_count",
    "zero_observed_count",
    "zero_leak_count",
    "expected_rows_total",
    "observed_rows_total",
    "source_sha256",
    "source_unchanged",
}
MIXED_REPORT_KEYS = {
    "format",
    "format_version",
    "synthetic_only",
    "test_only",
    "report_kind",
    "generated_at",
    "health",
    "healthy",
    "checks",
    "database",
    "redaction",
}
# 固定混合语料（3 个作用域 × 5 项；S0 item 3 已删除）：
# 仅用于独立专项，不改变通用 ASCII 预期器/产品语义。
MIXED_CORPUS = {
    (0, 1): "记忆花园 hello Café naïve",
    (0, 2): "记忆，花园 hello-world help helicopter",
    (0, 3): None,
    (0, 4): "你好世界",
    (0, 5): "北京 上海 北京上海 记忆 中间 花园",
    (1, 1): "记忆花园 hello café naïve",
    (1, 2): "记忆花园 help",
    (1, 3): "孤岛词 记忆花园",
    (1, 4): "你好世界 hello 北京",
    (1, 5): "上海 北京上海",
    (2, 1): "记忆花园 hello Café naïve",
    (2, 2): "hello help 北京",
    (2, 3): "上海 北京",
    (2, 4): "你好世界",
    (2, 5): "记忆 花园 北京上海",
}
MIXED_SCOPE_INDICES = (0, 1, 2)
# 独立手写期望集合：不从待查库或同一分词查询反算。
MIXED_QUERY_SPECS: tuple[dict[str, Any], ...] = (
    {"query_id": "s0_cn_whole", "scope_index": 0, "query": "记忆花园", "expected_ids": (1,), "categories": ("chinese_whole_and_substring", "scope_isolation")},
    {"query_id": "s0_cn_substr_mem", "scope_index": 0, "query": "记忆", "expected_ids": (2, 5), "categories": ("chinese_whole_and_substring", "punctuation_and_separators")},
    {"query_id": "s0_cn_substr_garden", "scope_index": 0, "query": "花园", "expected_ids": (2, 5), "categories": ("chinese_whole_and_substring", "punctuation_and_separators")},
    {"query_id": "s0_cn_cont_substr", "scope_index": 0, "query": "你好", "expected_ids": (), "categories": ("chinese_whole_and_substring",)},
    {"query_id": "s0_cn_cont_whole", "scope_index": 0, "query": "你好世界", "expected_ids": (4,), "categories": ("chinese_whole_and_substring",)},
    {"query_id": "s0_phrase_adj", "scope_index": 0, "query": '"记忆 花园"', "expected_ids": (2,), "categories": ("phrase_and_prefix",)},
    {"query_id": "s0_phrase_nonadj", "scope_index": 0, "query": '"记忆 中间 花园"', "expected_ids": (5,), "categories": ("phrase_and_prefix",)},
    {"query_id": "s0_phrase_helio", "scope_index": 0, "query": '"hello world"', "expected_ids": (2,), "categories": ("phrase_and_prefix", "punctuation_and_separators")},
    {"query_id": "s0_prefix_hel", "scope_index": 0, "query": "hel*", "expected_ids": (1, 2), "categories": ("phrase_and_prefix",)},
    {"query_id": "s0_case_hello", "scope_index": 0, "query": "HELLO", "expected_ids": (1, 2), "categories": ("case_and_diacritics",)},
    {"query_id": "s0_dia_cafe", "scope_index": 0, "query": "cafe", "expected_ids": (1,), "categories": ("case_and_diacritics",)},
    {"query_id": "s0_dia_cafe_accent", "scope_index": 0, "query": "CAFÉ", "expected_ids": (1,), "categories": ("case_and_diacritics",)},
    {"query_id": "s0_dia_naive", "scope_index": 0, "query": "NAIVE", "expected_ids": (1,), "categories": ("case_and_diacritics",)},
    {"query_id": "s0_punct_world", "scope_index": 0, "query": "world", "expected_ids": (2,), "categories": ("punctuation_and_separators",)},
    {"query_id": "s0_cn_beijing", "scope_index": 0, "query": "北京", "expected_ids": (5,), "categories": ("chinese_whole_and_substring", "punctuation_and_separators")},
    {"query_id": "s0_cn_shanghai", "scope_index": 0, "query": "上海", "expected_ids": (5,), "categories": ("chinese_whole_and_substring", "punctuation_and_separators")},
    {"query_id": "s0_cn_bjsh_whole", "scope_index": 0, "query": "北京上海", "expected_ids": (5,), "categories": ("chinese_whole_and_substring",)},
    {"query_id": "s0_cn_bjsh_phrase", "scope_index": 0, "query": '"北京 上海"', "expected_ids": (5,), "categories": ("phrase_and_prefix",)},
    {"query_id": "s0_deleted_only", "scope_index": 0, "query": "孤岛词", "expected_ids": (), "categories": ("scope_isolation",)},
    {"query_id": "s0_absent", "scope_index": 0, "query": "不存在的词", "expected_ids": (), "categories": ("scope_isolation",)},
    {"query_id": "s1_same_token", "scope_index": 1, "query": "记忆花园", "expected_ids": (1, 2, 3), "categories": ("scope_isolation",)},
    {"query_id": "s1_deleted_other_visible", "scope_index": 1, "query": "孤岛词", "expected_ids": (3,), "categories": ("scope_isolation", "chinese_whole_and_substring")},
    {"query_id": "s1_hello", "scope_index": 1, "query": "hello", "expected_ids": (1, 4), "categories": ("case_and_diacritics",)},
    {"query_id": "s1_prefix_hel", "scope_index": 1, "query": "hel*", "expected_ids": (1, 2, 4), "categories": ("phrase_and_prefix",)},
    {"query_id": "s1_dia_cafe", "scope_index": 1, "query": "café", "expected_ids": (1,), "categories": ("case_and_diacritics",)},
    {"query_id": "s1_dia_cafe_plain", "scope_index": 1, "query": "CAFE", "expected_ids": (1,), "categories": ("case_and_diacritics",)},
    {"query_id": "s1_beijing", "scope_index": 1, "query": "北京", "expected_ids": (4,), "categories": ("chinese_whole_and_substring", "punctuation_and_separators")},
    {"query_id": "s1_phrase_hello_cafe", "scope_index": 1, "query": '"hello Café"', "expected_ids": (1,), "categories": ("phrase_and_prefix", "case_and_diacritics")},
    {"query_id": "s1_substr_mem_zero", "scope_index": 1, "query": "记忆", "expected_ids": (), "categories": ("chinese_whole_and_substring",)},
    {"query_id": "s2_same_token", "scope_index": 2, "query": "记忆花园", "expected_ids": (1,), "categories": ("scope_isolation",)},
    {"query_id": "s2_hello", "scope_index": 2, "query": "hello", "expected_ids": (1, 2), "categories": ("case_and_diacritics",)},
    {"query_id": "s2_prefix_hel", "scope_index": 2, "query": "hel*", "expected_ids": (1, 2), "categories": ("phrase_and_prefix",)},
    {"query_id": "s2_beijing", "scope_index": 2, "query": "北京", "expected_ids": (2, 3), "categories": ("chinese_whole_and_substring", "punctuation_and_separators")},
    {"query_id": "s2_shanghai", "scope_index": 2, "query": "上海", "expected_ids": (3,), "categories": ("punctuation_and_separators",)},
    {"query_id": "s2_zero", "scope_index": 2, "query": "孤岛词", "expected_ids": (), "categories": ("scope_isolation",)},
    {"query_id": "s2_cn_substr", "scope_index": 2, "query": "记忆", "expected_ids": (5,), "categories": ("chinese_whole_and_substring",)},
    {"query_id": "s2_cn_garden", "scope_index": 2, "query": "花园", "expected_ids": (5,), "categories": ("chinese_whole_and_substring",)},
    {"query_id": "s2_zero_hello_phrase", "scope_index": 2, "query": '"hello world"', "expected_ids": (), "categories": ("phrase_and_prefix",)},
    {"query_id": "s2_dia_cafe", "scope_index": 2, "query": "CAFE", "expected_ids": (1,), "categories": ("case_and_diacritics",)},
    {"query_id": "s2_dia_naive", "scope_index": 2, "query": "NAIVE", "expected_ids": (1,), "categories": ("case_and_diacritics",)},
)
# 固定手写规格总量（由 40 条手写期望直接锁定，禁止报告改小总数）。
MIXED_EXPECTED_QUERY_COUNT = 40
MIXED_EXPECTED_ZERO_QUERY_COUNT = 6
MIXED_EXPECTED_ROWS_TOTAL = 46

SCENARIO_NAMES = (
    "healthy_fts_consistency",
    "business_logic_and_index_drift",
    "inverted_corruption_with_select_ok",
    "trust_source_and_capability_safety",
    "mixed_unicode61_scope_isolation",
)

HEALTH_VALUES = ("healthy", "inconsistent", "rejected", "unsupported")
CHECK_STATUSES = ("pass", "fail", "skipped", "not_run")
CHECK_KEYS = (
    "path_safety",
    "logical_baseline",
    "logical_integrity",
    "fts5_capability",
    "fts_table",
    "index_rows",
    "match_queries",
    "deleted_zero_recall",
    "fts_internal_integrity",
    "source_unchanged",
)
DATABASE_KEYS = {
    "fts5_available",
    "logical_health",
    "expected_index_rows",
    "observed_index_rows",
    "missing_index_rows",
    "stale_index_rows",
    "extra_index_rows",
    "duplicate_index_rows",
    "expected_query_count",
    "observed_query_count",
    "query_mismatch_count",
    "query_unavailable_count",
    "deleted_query_count",
    "deleted_observed_count",
    "deleted_query_error_count",
    "deleted_query_mismatch_count",
    "deleted_recall_leak_count",
    "query_error_count",
    "fts_integrity_check",
    "expected_index_digest",
    "observed_index_digest",
    "expected_query_digest",
    "observed_query_digest",
    "source_sha256",
    "source_unchanged",
}
LOGICAL_KEYS = {"health", "baseline_digest", "fault_categories", "fault_count"}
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
    "logical",
    "redaction",
}
REDACTION_KEYS = {
    "policy",
    "raw_content_exported",
    "item_or_scope_ids_exported",
    "sql_or_exception_text_exported",
    "absolute_paths_exported",
}
FTS_TRUSTED_KEYS = {"baseline_digest", "baseline_watermark", "fts_expected"}
FTS_EXPECTATION_KEYS = {
    "format",
    "format_version",
    "synthetic_only",
    "model_format",
    "schema_version",
    "item_count_per_scope",
    "deleted_every",
    "expected_index_count",
    "expected_index_digest",
    "expected_rows",
    "queries",
    "query_count",
    "expected_query_digest",
    "expectation_digest",
}
FTS_QUERY_KEYS = {
    "query_id",
    "query",
    "expected_count",
    "expected_digest",
    "expect_zero",
}

FAULT_CATALOG: dict[str, dict[str, Any]] = {
    "unsafe_workspace_path": {
        "category": "boundary",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.unsafe_workspace_path",
    },
    "unsupported_sidecar": {
        "category": "boundary",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.unsupported_sidecar",
    },
    "database_unreadable": {
        "category": "availability",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.database_unreadable",
    },
    "logical_baseline_rejected": {
        "category": "baseline",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.logical_baseline_rejected",
    },
    "fts_expectation_invalid": {
        "category": "baseline",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.fts_expectation_invalid",
    },
    "malformed_observation": {
        "category": "observation",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.malformed_observation",
    },
    "fts5_unavailable": {
        "category": "capability",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.fts5_unavailable",
    },
    "fts_table_missing": {
        "category": "index",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.fts_table_missing",
    },
    "fts_schema_mismatch": {
        "category": "index",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.fts_schema_mismatch",
    },
    "business_logic_error": {
        "category": "logical",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.business_logic_error",
    },
    "index_row_drift": {
        "category": "index",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.index_row_drift",
    },
    "deleted_recall_leak": {
        "category": "index",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.deleted_recall_leak",
    },
    "inverted_index_mismatch": {
        "category": "index",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.inverted_index_mismatch",
    },
    "inverted_index_integrity_failed": {
        "category": "index",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.inverted_index_integrity_failed",
    },
    "fts_integrity_check_incomplete": {
        "category": "availability",
        "severity": "error",
        "retryable": True,
        "message_key": "fts.fts_integrity_check_incomplete",
    },
    "source_modified_during_diagnosis": {
        "category": "integrity",
        "severity": "error",
        "retryable": False,
        "message_key": "fts.source_modified_during_diagnosis",
    },
}
REJECTED_CODES = {
    "unsafe_workspace_path",
    "unsupported_sidecar",
    "database_unreadable",
    "logical_baseline_rejected",
    "fts_expectation_invalid",
    "malformed_observation",
}
UNSUPPORTED_CODES = {"fts5_unavailable"}


class FtsDiagnosticError(Exception):
    """D18 安全失败（消息不含原值、ID、路径、SQL 或异常文本）。"""


class FtsValidationError(FtsDiagnosticError):
    pass


class FtsSafetyError(FtsDiagnosticError):
    pass


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _is_hex64(value: Any) -> bool:
    return type(value) is str and bool(HEX64_RE.fullmatch(value))


def _is_utc_timestamp(value: Any) -> bool:
    if type(value) is not str or not UTC_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _result_digest(keys: list[tuple[str, str]]) -> str:
    canonical = sorted([[scope, item] for scope, item in keys])
    return d17._canonical_digest(canonical)


def _fts5_available() -> bool:
    return bool(mt._fts5_available())


def _sqlite_error_kind(exc: BaseException) -> str:
    """区分确证损坏与 busy/IO/其他无法完成检查；绝不输出原始消息。"""
    text = str(exc).lower()
    if any(
        token in text
        for token in (
            "malformed",
            "corrupt",
            "fts5: corruption",
            "database disk image",
        )
    ):
        return "corruption"
    if any(token in text for token in ("locked", "busy", "sqlite_busy", "sqlite_locked")):
        return "busy"
    if any(
        token in text
        for token in (
            "disk i/o",
            "i/o error",
            "unable to open",
            "readonly",
            "read-only",
            "out of memory",
            "disk full",
            "cannot ",
            "no such file",
        )
    ):
        return "io"
    return "other"


def fixed_fts_schema_matches(sql: Any) -> bool:
    if type(sql) is not str:
        return False
    normalized = " ".join(sql.strip().split())
    expected = " ".join(mt.FTS_DDL.strip().split())
    return normalized == expected


def validate_fixed_fts_schema(conn: sqlite3.Connection) -> None:
    """D18/D19 共用严格固定模型校验：列、UNINDEXED、tokenize 与 shadow 表。"""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
        (FTS_TABLE,),
    ).fetchone()
    if row is None:
        raise FtsValidationError("fixed FTS table missing")
    if not fixed_fts_schema_matches(row[0]):
        raise FtsValidationError("fixed FTS schema mismatch")
    info = conn.execute(f"PRAGMA table_info({FTS_TABLE})").fetchall()
    if [str(entry[1]) for entry in info] != list(FIXED_FTS_COLUMNS):
        raise FtsValidationError("fixed FTS columns mismatch")
    names = {
        str(entry[0])
        for entry in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    if not FIXED_FTS_SHADOW_TABLES.issubset(names):
        raise FtsValidationError("fixed FTS shadow tables missing")


def _validate_fts_expectation(expected: Any) -> None:
    if type(expected) is not dict or set(expected) != FTS_EXPECTATION_KEYS:
        raise FtsValidationError("fts expectation fields invalid")
    if (
        type(expected["format"]) is not str
        or expected["format"] != FTS_EXPECTATION_FORMAT
        or type(expected["format_version"]) is not int
        or expected["format_version"] != FTS_EXPECTATION_VERSION
        or expected["synthetic_only"] is not True
        or type(expected["model_format"]) is not str
        or expected["model_format"] != mt.MODEL_FORMAT
        or type(expected["schema_version"]) is not int
        or expected["schema_version"] != EXPECTED_SCHEMA_VERSION
        or type(expected["item_count_per_scope"]) is not int
        or expected["item_count_per_scope"] <= 0
        or type(expected["deleted_every"]) is not int
        or expected["deleted_every"] < 0
        or not _is_nonneg_int(expected["expected_index_count"])
        or not _is_hex64(expected["expected_index_digest"])
        or not _is_nonneg_int(expected["query_count"])
        or not _is_hex64(expected["expected_query_digest"])
        or not _is_hex64(expected["expectation_digest"])
    ):
        raise FtsValidationError("fts expectation header invalid")
    queries = expected["queries"]
    if type(queries) is not list or not queries or len(queries) > 512:
        raise FtsValidationError("fts expectation queries invalid")
    expected_rows = expected["expected_rows"]
    if (
        type(expected_rows) is not list
        or len(expected_rows) != expected["expected_index_count"]
        or len(expected_rows) > 100000
    ):
        raise FtsValidationError("fts expectation rows invalid")
    row_keys: list[tuple[str, str, str]] = []
    for entry in expected_rows:
        if (
            type(entry) is not list
            or len(entry) != 3
            or not all(_is_hex64(part) for part in entry)
        ):
            raise FtsValidationError("fts expectation row values invalid")
        row_keys.append((entry[0], entry[1], entry[2]))
    if (
        row_keys
        != sorted(row_keys)
        or len({(scope, item) for scope, item, _ in row_keys}) != len(row_keys)
        or expected["expected_index_digest"]
        != d17._canonical_digest(
            [[scope, item, token] for scope, item, token in row_keys]
        )
    ):
        raise FtsValidationError("fts expectation row digest invalid")
    query_ids: list[str] = []
    expected_digest_entries: list[list[Any]] = []
    for query in queries:
        if type(query) is not dict or set(query) != FTS_QUERY_KEYS:
            raise FtsValidationError("fts expectation query fields invalid")
        qid = query["query_id"]
        text = query["query"]
        count = query["expected_count"]
        digest = query["expected_digest"]
        zero = query["expect_zero"]
        if (
            type(qid) is not str
            or not QUERY_ID_RE.fullmatch(qid)
            or type(text) is not str
            or not text
            or len(text) > 128
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in text)
            or not _is_nonneg_int(count)
            or not _is_hex64(digest)
            or type(zero) is not bool
            or zero is not (count == 0)
        ):
            raise FtsValidationError("fts expectation query values invalid")
        query_ids.append(qid)
        expected_digest_entries.append([qid, count, digest])
    if (
        query_ids != sorted(set(query_ids))
        or expected["query_count"] != len(queries)
        or expected["expected_query_digest"]
        != d17._canonical_digest(expected_digest_entries)
    ):
        raise FtsValidationError("fts expectation query suite invalid")
    payload = {k: v for k, v in expected.items() if k != "expectation_digest"}
    if expected["expectation_digest"] != d17._canonical_digest(payload):
        raise FtsValidationError("fts expectation digest invalid")


def _fts_tokens(text: str) -> set[str]:
    # 固定合成模型使用 ASCII 词元；模拟 unicode61 默认大小写折叠后的词元集合。
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def build_expected_fts_model(
    *,
    item_count_per_scope: int = 12,
    deleted_every: int = 7,
    trusted_revisions: dict[tuple[str, str, int], int] | None = None,
    trusted_search_texts: dict[tuple[str, str, int], str] | None = None,
) -> dict[str, Any]:
    """从 D07 规范合成生成器独立构造 FTS 预期行集与真实 MATCH 结果集。"""
    if (
        not cd.is_int(item_count_per_scope)
        or item_count_per_scope <= 0
        or item_count_per_scope > 1000
        or not cd.is_int(deleted_every)
        or deleted_every < 0
    ):
        raise FtsValidationError("invalid synthetic FTS parameters")
    revisions: dict[tuple[str, str, int], int] = {}
    if trusted_revisions is not None:
        if not isinstance(trusted_revisions, dict) or len(trusted_revisions) > 128:
            raise FtsValidationError("invalid trusted revisions")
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
                raise FtsValidationError("invalid trusted revision")
            revisions[key] = value
    searches: dict[tuple[str, str, int], str] = {}
    if trusted_search_texts is not None:
        if not isinstance(trusted_search_texts, dict) or len(trusted_search_texts) > 128:
            raise FtsValidationError("invalid trusted search texts")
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
                raise FtsValidationError("invalid trusted search text")
            searches[key] = value
    used_revisions: set[tuple[str, str, int]] = set()
    used_searches: set[tuple[str, str, int]] = set()
    # scope_index -> item_id -> (scope_token, item_key, token_digest, kind, tokens)
    active: dict[int, dict[int, tuple[str, str, str, str, set[str]]]] = {}
    index_entries: list[tuple[str, str, str]] = []
    for scope_index, (owner, character) in enumerate(mt.SCOPES):
        scope_token = d17._scope_token(owner, character)
        active[scope_index] = {}
        for item_id in range(1, item_count_per_scope + 1):
            key = (owner, character, item_id)
            if deleted_every and item_id % deleted_every == 0:
                if key in revisions or key in searches:
                    raise FtsValidationError("trusted override targets deleted item")
                continue
            revision = revisions.get(key, 1)
            if key in revisions:
                used_revisions.add(key)
            kind = mt._kind(item_id)
            if key in searches:
                used_searches.add(key)
                search_text = searches[key]
            else:
                search_text = mt._search_text(scope_index, item_id, kind)
            token_digest = d17._value_digest(search_text)
            item_key = d17._item_key(item_id)
            active[scope_index][item_id] = (
                scope_token,
                item_key,
                token_digest,
                kind,
                _fts_tokens(search_text),
            )
            index_entries.append((scope_token, item_key, token_digest))
    if used_revisions != set(revisions) or used_searches != set(searches):
        raise FtsValidationError("trusted override target does not exist")
    query_rows: list[tuple[str, str, list[tuple[str, str]]]] = []
    for scope_index in range(len(mt.SCOPES)):
        scope_token_word = f"scope{scope_index}"
        rows = [
            (entry[0], entry[1])
            for entry in active[scope_index].values()
            if scope_token_word in entry[4]
        ]
        query_rows.append(
            (f"scope-{scope_index}", scope_token_word, rows)
        )
    for item_id in range(1, item_count_per_scope + 1):
        item_word = f"activeitem{item_id}"
        rows = [
            (entry[0], entry[1])
            for scope_index in range(len(mt.SCOPES))
            if item_id in active[scope_index]
            for entry in (active[scope_index][item_id],)
            if item_word in entry[4]
        ]
        query_rows.append((f"item-{item_id}", item_word, rows))
    for scope_index in range(len(mt.SCOPES)):
        scope_token_word = f"scope{scope_index}"
        for item_id in range(1, item_count_per_scope + 1):
            entry = active[scope_index].get(item_id)
            item_word = f"activeitem{item_id}"
            rows = (
                [(entry[0], entry[1])]
                if entry is not None
                and scope_token_word in entry[4]
                and item_word in entry[4]
                else []
            )
            query_rows.append(
                (
                    f"scope-{scope_index}-item-{item_id}",
                    f"{scope_token_word} AND {item_word}",
                    rows,
                )
            )
    for kind in ("note", "memory", "task"):
        kind_word = f"kind{kind}"
        for scope_index in range(len(mt.SCOPES)):
            scope_token_word = f"scope{scope_index}"
            rows = [
                (entry[0], entry[1])
                for entry in active[scope_index].values()
                if scope_token_word in entry[4] and kind_word in entry[4]
            ]
            query_rows.append(
                (
                    f"scope-{scope_index}-kind-{kind}",
                    f"{scope_token_word} AND {kind_word}",
                    rows,
                )
            )
    queries: list[dict[str, Any]] = []
    expected_query_digest_entries: list[list[Any]] = []
    for query_id, query_text, rows in sorted(query_rows, key=lambda entry: entry[0]):
        digest = _result_digest(rows)
        queries.append(
            {
                "query_id": query_id,
                "query": query_text,
                "expected_count": len(rows),
                "expected_digest": digest,
                "expect_zero": len(rows) == 0,
            }
        )
        expected_query_digest_entries.append([query_id, len(rows), digest])
    canonical_index = sorted(
        [[scope, item, token] for scope, item, token in index_entries]
    )
    expectation = {
        "format": FTS_EXPECTATION_FORMAT,
        "format_version": FTS_EXPECTATION_VERSION,
        "synthetic_only": True,
        "model_format": mt.MODEL_FORMAT,
        "schema_version": EXPECTED_SCHEMA_VERSION,
        "item_count_per_scope": item_count_per_scope,
        "deleted_every": deleted_every,
        "expected_index_count": len(index_entries),
        "expected_index_digest": d17._canonical_digest(canonical_index),
        "expected_rows": [[scope, item, token] for scope, item, token in canonical_index],
        "queries": queries,
        "query_count": len(queries),
        "expected_query_digest": d17._canonical_digest(
            expected_query_digest_entries
        ),
        "expectation_digest": "",
    }
    expectation["expectation_digest"] = d17._canonical_digest(
        {k: v for k, v in expectation.items() if k != "expectation_digest"}
    )
    _validate_fts_expectation(expectation)
    return expectation


def create_fts_diagnosis_workspace(
    *,
    item_count_per_scope: int = 12,
    deleted_every: int = 7,
    trusted_revisions: dict[tuple[str, str, int], int] | None = None,
    trusted_search_texts: dict[tuple[str, str, int], str] | None = None,
    name: str = "trusted",
) -> tuple[lc.Workspace, Path, dict[str, Any]]:
    """创建带 FTS5 的固定合成源、D17 外部信任基线与 D18 预期查询集。"""
    ws = lc.Workspace.create()
    try:
        mt.create_synthetic_source(
            ws,
            item_count_per_scope=item_count_per_scope,
            deleted_every=deleted_every,
            with_fts=True,
        )
        baseline_path, digest, watermark = d17.create_trusted_logical_baseline(
            ws,
            item_count_per_scope=item_count_per_scope,
            deleted_every=deleted_every,
            name=name,
            trusted_revisions=trusted_revisions,
            trusted_search_texts=trusted_search_texts,
        )
        expected = build_expected_fts_model(
            item_count_per_scope=item_count_per_scope,
            deleted_every=deleted_every,
            trusted_revisions=trusted_revisions,
            trusted_search_texts=trusted_search_texts,
        )
        trusted = {
            "baseline_digest": digest,
            "baseline_watermark": watermark,
            "fts_expected": expected,
        }
        return ws, baseline_path, trusted
    except BaseException:
        ws.cleanup()
        raise


def _hash_regular(path: Path) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise FtsSafetyError("source file unavailable") from exc
    try:
        st = os.fstat(fd)
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
        ):
            raise FtsSafetyError("source file alias or type unsafe")
        digest = hashlib.sha256()
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
        return digest.hexdigest()
    except OSError as exc:
        raise FtsSafetyError("source file read failed") from exc
    finally:
        os.close(fd)


def _empty_database() -> dict[str, Any]:
    return {
        "fts5_available": None,
        "logical_health": "not_run",
        "expected_index_rows": None,
        "observed_index_rows": None,
        "missing_index_rows": None,
        "stale_index_rows": None,
        "extra_index_rows": None,
        "duplicate_index_rows": None,
        "expected_query_count": None,
        "observed_query_count": None,
        "query_mismatch_count": None,
        "query_unavailable_count": None,
        "deleted_query_count": None,
        "deleted_observed_count": None,
        "deleted_query_error_count": None,
        "deleted_query_mismatch_count": None,
        "deleted_recall_leak_count": None,
        "query_error_count": None,
        "fts_integrity_check": "not_run",
        "expected_index_digest": None,
        "observed_index_digest": None,
        "expected_query_digest": None,
        "observed_query_digest": None,
        "source_sha256": None,
        "source_unchanged": None,
    }


def _empty_logical() -> dict[str, Any]:
    return {
        "health": "not_run",
        "baseline_digest": None,
        "fault_categories": [],
        "fault_count": 0,
    }


def _logical_summary(report: dict[str, Any]) -> dict[str, Any]:
    baseline = report.get("baseline")
    if report["health"] == "rejected":
        return {
            "health": "rejected",
            "baseline_digest": None,
            "fault_categories": list(report["fault_categories"]),
            "fault_count": report["fault_count"],
        }
    digest = baseline["digest"] if baseline is not None else None
    if report["health"] == "healthy":
        return {
            "health": "healthy",
            "baseline_digest": digest,
            "fault_categories": [],
            "fault_count": 0,
        }
    faults = report["faults"]
    business_faults = [
        fault
        for fault in faults
        if fault["code"]
        not in {"physical_check_failed", "source_modified_during_diagnosis"}
    ]
    if not business_faults:
        return {
            "health": "healthy",
            "baseline_digest": digest,
            "fault_categories": [],
            "fault_count": 0,
        }
    return {
        "health": "inconsistent",
        "baseline_digest": digest,
        "fault_categories": sorted(
            {fault["category"] for fault in business_faults}
        ),
        "fault_count": len(business_faults),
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
    logical: dict[str, Any],
) -> dict[str, Any]:
    ordered = sorted(faults)
    if faults & REJECTED_CODES:
        health = "rejected"
    elif faults & UNSUPPORTED_CODES:
        health = "unsupported"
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
        "logical": copy.deepcopy(logical),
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
    logical: dict[str, Any] | None = None,
) -> dict[str, Any]:
    checks = {key: "not_run" for key in CHECK_KEYS}
    if checks_overrides:
        checks.update(checks_overrides)
    report = _build_report(
        faults={fault},
        checks=checks,
        database=_empty_database(),
        logical=copy.deepcopy(logical) if logical is not None else _empty_logical(),
    )
    validate_fts_report(report)
    return report


def _guard_work_parent(ws: lc.Workspace) -> None:
    try:
        root_st = os.lstat(ws.root)
        work_st = os.lstat(ws.work_root)
    except OSError as exc:
        raise FtsSafetyError("workspace work directory unavailable") from exc
    if (
        stat.S_ISLNK(root_st.st_mode)
        or not stat.S_ISDIR(root_st.st_mode)
        or stat.S_ISLNK(work_st.st_mode)
        or not stat.S_ISDIR(work_st.st_mode)
        or ws.work_root.parent != ws.root
        or os.path.realpath(ws.root) != str(ws.root)
        or os.path.realpath(ws.work_root) != str(ws.work_root)
    ):
        raise FtsSafetyError("workspace work directory unsafe")


def _cleanup_isolated_dir(
    dir_path: Path,
    identity: tuple[int, int],
    *,
    copy_path: Path | None = None,
    copy_identity: tuple[int, int] | None = None,
    protected_names: set[str] | None = None,
) -> bool:
    """只回收身份匹配的本次副本与确认由本次连接产生的 sidecar；保护碰撞/未识别项。"""
    protected = set(protected_names or set())
    recognized_sidecars = {
        ISOLATED_COPY_NAME + suffix for suffix in ISOLATED_SIDECAR_SUFFIXES
    }
    try:
        st = os.lstat(dir_path)
    except OSError:
        return False
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISDIR(st.st_mode)
        or (st.st_dev, st.st_ino) != identity
    ):
        return False
    try:
        entries = list(dir_path.iterdir())
    except OSError:
        return False
    ok = True
    for entry in entries:
        try:
            if copy_path is not None and entry == copy_path:
                if copy_identity is None:
                    ok = False
                    continue
                est = os.lstat(entry)
                if (
                    stat.S_ISREG(est.st_mode)
                    and not stat.S_ISLNK(est.st_mode)
                    and est.st_nlink == 1
                    and (est.st_dev, est.st_ino) == copy_identity
                ):
                    os.unlink(entry)
                else:
                    ok = False
                continue
            if entry.name in recognized_sidecars and entry.name not in protected:
                est = os.lstat(entry)
                if (
                    stat.S_ISREG(est.st_mode)
                    and not stat.S_ISLNK(est.st_mode)
                    and est.st_nlink == 1
                ):
                    os.unlink(entry)
                else:
                    ok = False
                continue
            # 未识别项/碰撞项一律不自作主张删除。
            ok = False
        except OSError:
            ok = False
    try:
        os.rmdir(dir_path)
    except OSError:
        return False
    return ok


def _fts_integrity_check_on_isolated_copy(ws: lc.Workspace, source: Path) -> str:
    """只在工作区一次性隔离副本运行 FTS5 integrity-check。

    返回 passed / failed（仅确证损坏）/ incomplete（创建、打开、读写、busy、
    普通 I/O、清理碰撞或未识别项等无法完成检查）。不改源、不修复。
    """
    try:
        _guard_work_parent(ws)
        isolated = Path(
            tempfile.mkdtemp(prefix=ISOLATED_PREFIX, dir=str(ws.work_root))
        )
        st = os.lstat(isolated)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return "incomplete"
        identity = (st.st_dev, st.st_ino)
        # mkdtemp 若返回非空既有目录（碰撞/替换），不删除其中任何项。
        if any(isolated.iterdir()):
            return "incomplete"
    except (OSError, FtsSafetyError, ValueError, TypeError):
        return "incomplete"
    copy_path = isolated / ISOLATED_COPY_NAME
    copy_identity: tuple[int, int] | None = None
    protected_names: set[str] = set()
    conn: sqlite3.Connection | None = None
    status = "incomplete"
    try:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            src_fd = os.open(source, flags)
        except OSError:
            return "incomplete"
        try:
            src_st = os.fstat(src_fd)
            if (
                stat.S_ISLNK(src_st.st_mode)
                or not stat.S_ISREG(src_st.st_mode)
                or src_st.st_nlink != 1
            ):
                return "incomplete"
            try:
                dst_fd = os.open(
                    copy_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
                )
            except OSError:
                return "incomplete"
            try:
                with os.fdopen(dst_fd, "wb") as dst_f:
                    dst_fd = -1
                    while True:
                        try:
                            chunk = os.read(src_fd, 1024 * 1024)
                        except OSError:
                            return "incomplete"
                        if not chunk:
                            break
                        try:
                            dst_f.write(chunk)
                        except OSError:
                            return "incomplete"
                    dst_f.flush()
                    os.fsync(dst_f.fileno())
            except OSError:
                return "incomplete"
            finally:
                if dst_fd >= 0:
                    try:
                        os.close(dst_fd)
                    except OSError:
                        pass
        finally:
            os.close(src_fd)
        try:
            copy_st = os.lstat(copy_path)
        except OSError:
            return "incomplete"
        if (
            stat.S_ISLNK(copy_st.st_mode)
            or not stat.S_ISREG(copy_st.st_mode)
            or copy_st.st_nlink != 1
        ):
            return "incomplete"
        copy_identity = (copy_st.st_dev, copy_st.st_ino)
        # 记录打开副本前已存在的条目为受保护碰撞项。
        try:
            protected_names = {
                entry.name
                for entry in isolated.iterdir()
                if entry.name != ISOLATED_COPY_NAME
            }
        except OSError:
            return "incomplete"
        if any(entry.name != ISOLATED_COPY_NAME for entry in isolated.iterdir()):
            # 副本 sidecar 在打开前已存在：视为碰撞，绝不打开或清理它。
            return "incomplete"
        try:
            conn = sqlite3.connect(
                str(copy_path),
                isolation_level=None,
                timeout=SQLITE_TIMEOUT_SECONDS,
            )
        except (sqlite3.Error, OSError):
            return "incomplete"
        try:
            conn.execute(
                f"INSERT INTO {FTS_TABLE}({FTS_TABLE}) VALUES('integrity-check')"
            )
            status = "passed"
        except sqlite3.Error as exc:
            status = "failed" if _sqlite_error_kind(exc) == "corruption" else "incomplete"
        except (OSError, ValueError, TypeError, UnicodeError):
            status = "incomplete"
    except (OSError, sqlite3.Error, ValueError, TypeError, UnicodeError, FtsSafetyError):
        status = "incomplete"
    finally:
        if conn is not None:
            try:
                conn.close()
            except (sqlite3.Error, OSError):
                pass
        cleanup_ok = _cleanup_isolated_dir(
            isolated,
            identity,
            copy_path=copy_path,
            copy_identity=copy_identity,
            protected_names=protected_names,
        )
        if not cleanup_ok:
            status = "incomplete"
    return status


def _parse_fts_rows(rows: Any) -> list[tuple[str, str, str]]:
    if type(rows) is not list:
        raise d17._MalformedObservation()
    parsed: list[tuple[str, str, str]] = []
    for row in rows:
        if type(row) is not tuple or len(row) != 5:
            raise d17._MalformedObservation()
        rowid, owner, character, item_id, token_text = row
        if type(rowid) is not int:
            raise d17._MalformedObservation()
        owner = d17._obs_identifier(owner)
        character = d17._obs_identifier(character)
        item_id = d17._obs_int(item_id, minimum=1)
        token_text = d17._obs_text(token_text, allow_none=False)
        parsed.append(
            (
                d17._scope_token(owner, character),
                d17._item_key(item_id),
                d17._value_digest(token_text),
            )
        )
    return parsed


def _parse_match_rows(rows: Any) -> list[tuple[str, str]]:
    if type(rows) is not list:
        raise d17._MalformedObservation()
    parsed: list[tuple[str, str]] = []
    for row in rows:
        if type(row) is not tuple or len(row) != 3:
            raise d17._MalformedObservation()
        owner, character, item_id = row
        owner = d17._obs_identifier(owner)
        character = d17._obs_identifier(character)
        item_id = d17._obs_int(item_id, minimum=1)
        parsed.append(
            (d17._scope_token(owner, character), d17._item_key(item_id))
        )
    return parsed


def diagnose_fts_database(
    ws: lc.Workspace,
    db_path: Path | str,
    *,
    baseline_path: Path | str | None,
    trusted: dict[str, Any] | None,
    timeout: float = SQLITE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """只读诊断 FTS5 内部完整性/真实 MATCH；integrity-check 只跑隔离副本。"""
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(float(timeout))
        or timeout <= 0
        or timeout > 5.0
    ):
        raise FtsValidationError("invalid diagnostic timeout")
    guarded, state = h._guard_database_path(ws, db_path)
    if state == "unsafe":
        return _rejected_report(
            "unsafe_workspace_path", checks_overrides={"path_safety": "fail"}
        )
    if state == "missing" or guarded is None:
        return _rejected_report(
            "database_unreadable", checks_overrides={"path_safety": "pass"}
        )
    sidecars, side_state = h._guard_sidecars(guarded)
    if side_state == "unsafe":
        return _rejected_report(
            "unsafe_workspace_path", checks_overrides={"path_safety": "fail"}
        )
    try:
        with open(guarded, "rb") as handle:
            header = handle.read(100)
    except OSError:
        return _rejected_report(
            "database_unreadable", checks_overrides={"path_safety": "pass"}
        )
    if len(header) < 100 or header[: len(h.SQLITE_MAGIC)] != h.SQLITE_MAGIC:
        return _rejected_report(
            "database_unreadable", checks_overrides={"path_safety": "pass"}
        )
    if (
        any(value is not None for value in sidecars.values())
        or header[18] == 2
        or header[19] == 2
    ):
        return _rejected_report(
            "unsupported_sidecar", checks_overrides={"path_safety": "pass"}
        )
    if type(trusted) is not dict or set(trusted) != FTS_TRUSTED_KEYS:
        return _rejected_report(
            "logical_baseline_rejected",
            checks_overrides={"path_safety": "pass", "logical_baseline": "fail"},
        )
    baseline_digest = trusted["baseline_digest"]
    baseline_watermark = trusted["baseline_watermark"]
    expected = trusted["fts_expected"]
    try:
        _validate_fts_expectation(expected)
    except (FtsValidationError, TypeError, ValueError, RecursionError):
        return _rejected_report(
            "fts_expectation_invalid",
            checks_overrides={"path_safety": "pass"},
        )
    try:
        source_sha_initial = _hash_regular(guarded)
    except FtsSafetyError:
        return _rejected_report(
            "database_unreadable", checks_overrides={"path_safety": "pass"}
        )
    logical_report = d17.diagnose_logical_database(
        ws,
        guarded,
        baseline_path=baseline_path,
        trusted_digest=baseline_digest,
        trusted_watermark=baseline_watermark,
        timeout=float(timeout),
    )
    d17_codes = {fault["code"] for fault in logical_report["faults"]}
    d17_source_modified = "source_modified_during_diagnosis" in d17_codes
    logical = _logical_summary(logical_report)
    if logical_report["health"] == "rejected":
        return _rejected_report(
            "logical_baseline_rejected",
            checks_overrides={
                "path_safety": "pass",
                "logical_baseline": "fail",
                "logical_integrity": "not_run",
            },
            logical=logical,
        )
    checks = {key: "not_run" for key in CHECK_KEYS}
    checks["path_safety"] = "pass"
    checks["logical_baseline"] = "pass"
    checks["logical_integrity"] = (
        "pass" if logical["health"] == "healthy" else "fail"
    )
    database = _empty_database()
    faults: set[str] = set()
    if logical["health"] == "inconsistent":
        faults.add("business_logic_error")

    d17_db = logical_report.get("database")
    d17_reported_sha = (
        d17_db.get("source_sha256") if isinstance(d17_db, dict) else None
    )
    d17_reported_unchanged = (
        d17_db.get("source_unchanged") if isinstance(d17_db, dict) else None
    )
    source_changed = bool(
        d17_source_modified
        or d17_reported_unchanged is not True
        or d17_reported_sha != source_sha_initial
    )

    def verify_source_stage() -> None:
        nonlocal source_changed
        try:
            current_sha: str | None = _hash_regular(guarded)
        except FtsSafetyError:
            current_sha = None
        if current_sha != source_sha_initial:
            source_changed = True

    verify_source_stage()
    database["source_sha256"] = source_sha_initial
    source_unchanged = not source_changed
    database["source_unchanged"] = source_unchanged
    checks["source_unchanged"] = "pass" if source_unchanged else "fail"
    if not source_unchanged:
        faults.add("source_modified_during_diagnosis")

    if not _fts5_available():
        checks["fts5_capability"] = "fail"
        database.update(
            {
                "fts5_available": False,
                "logical_health": logical["health"],
                "expected_index_rows": expected["expected_index_count"],
                "expected_query_count": expected["query_count"],
                "expected_index_digest": expected["expected_index_digest"],
                "expected_query_digest": expected["expected_query_digest"],
                "fts_integrity_check": "not_run",
            }
        )
        faults.add("fts5_unavailable")
        report = _build_report(
            faults=faults, checks=checks, database=database, logical=logical
        )
        validate_fts_report(report)
        return report

    checks["fts5_capability"] = "pass"
    conn: sqlite3.Connection | None = None
    try:
        conn = cd.connect_readonly(guarded, timeout=float(timeout))
        schema_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
            (FTS_TABLE,),
        ).fetchone()
    except (sqlite3.Error, OSError, TypeError, ValueError, UnicodeError):
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        return _rejected_report(
            "database_unreadable",
            checks_overrides={
                "path_safety": "pass",
                "logical_baseline": "pass",
                "logical_integrity": checks["logical_integrity"],
                "fts5_capability": "pass",
            },
            logical=logical,
        )
    if schema_row is None:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        database.update(
            {
                "fts5_available": True,
                "logical_health": logical["health"],
                "expected_index_rows": expected["expected_index_count"],
                "expected_query_count": expected["query_count"],
                "deleted_query_count": sum(
                    1 for q in expected["queries"] if q["expect_zero"]
                ),
                "expected_index_digest": expected["expected_index_digest"],
                "expected_query_digest": expected["expected_query_digest"],
                "fts_integrity_check": "not_run",
            }
        )
        checks["fts_table"] = "fail"
        faults.add("fts_table_missing")
        report = _build_report(
            faults=faults, checks=checks, database=database, logical=logical
        )
        validate_fts_report(report)
        return report
    try:
        validate_fixed_fts_schema(conn)
    except (FtsValidationError, sqlite3.Error, TypeError, ValueError, UnicodeError):
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        database.update(
            {
                "fts5_available": True,
                "logical_health": logical["health"],
                "expected_index_rows": expected["expected_index_count"],
                "expected_query_count": expected["query_count"],
                "deleted_query_count": sum(
                    1 for q in expected["queries"] if q["expect_zero"]
                ),
                "expected_index_digest": expected["expected_index_digest"],
                "expected_query_digest": expected["expected_query_digest"],
                "fts_integrity_check": "not_run",
            }
        )
        checks["fts_table"] = "fail"
        faults.add("fts_schema_mismatch")
        report = _build_report(
            faults=faults, checks=checks, database=database, logical=logical
        )
        validate_fts_report(report)
        return report
    checks["fts_table"] = "pass"
    row_select_error_kind: str | None = None
    raw_rows: list[Any] = []
    try:
        raw_rows = conn.execute(
            "SELECT rowid, owner_id, character_id, item_id, token_text "
            "FROM items_fts"
        ).fetchall()
    except (d17._MalformedObservation, TypeError, ValueError, UnicodeError):
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        return _rejected_report(
            "malformed_observation",
            checks_overrides={
                "path_safety": "pass",
                "logical_baseline": "pass",
                "logical_integrity": checks["logical_integrity"],
                "fts5_capability": "pass",
                "fts_table": "pass",
            },
            logical=logical,
        )
    except sqlite3.Error as exc:
        row_select_error_kind = (
            "corruption" if _sqlite_error_kind(exc) == "corruption" else "incomplete"
        )
        raw_rows = []
        database["fts_integrity_check"] = "incomplete"
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
            conn = None

    try:
        observed_index_rows: list[tuple[str, str, str]] | None = (
            None if row_select_error_kind is not None else _parse_fts_rows(raw_rows)
        )
    except d17._MalformedObservation:
        return _rejected_report(
            "malformed_observation",
            checks_overrides={
                "path_safety": "pass",
                "logical_baseline": "pass",
                "logical_integrity": checks["logical_integrity"],
                "fts5_capability": "pass",
                "fts_table": "pass",
            },
            logical=logical,
        )

    expected_rows = expected["expected_rows"]
    expected_by_key = {
        (entry[0], entry[1]): entry[2] for entry in expected_rows
    }
    if row_select_error_kind is not None or observed_index_rows is None:
        observed_index_rows = None
        observed_index_digest: str | None = None
        missing_index_rows: int | None = None
        stale_index_rows: int | None = None
        extra_index_rows: int | None = None
        duplicate_index_rows: int | None = None
        row_drift = False
    else:
        observed_by_key: dict[tuple[str, str], list[str]] = {}
        for scope_token, item_key, token_digest in observed_index_rows:
            observed_by_key.setdefault((scope_token, item_key), []).append(
                token_digest
            )
        observed_index_rows_count = len(observed_index_rows)
        observed_index_digest = d17._canonical_digest(
            sorted(
                [[scope, item, token] for scope, item, token in observed_index_rows]
            )
        )
        missing_index_rows = sum(
            1
            for key, expected_token in expected_by_key.items()
            if key not in observed_by_key
        )
        stale_index_rows = sum(
            1
            for key, expected_token in expected_by_key.items()
            if key in observed_by_key
            and expected_token not in observed_by_key[key]
        )
        duplicate_index_rows = sum(
            max(0, len(tokens) - 1) for tokens in observed_by_key.values()
        )
        extra_index_rows = sum(
            len(tokens)
            for key, tokens in observed_by_key.items()
            if key not in expected_by_key
        )
        observed_index_rows = observed_index_rows_count
        row_drift = bool(
            missing_index_rows
            or stale_index_rows
            or extra_index_rows
            or duplicate_index_rows
            or observed_index_rows != expected["expected_index_count"]
            or observed_index_digest != expected["expected_index_digest"]
        )

    # Real MATCH query loop (never compare only counts or virtual table SELECT).
    observed_query_count = 0
    query_mismatch_count = 0
    query_unavailable_count = 0
    query_error_count = 0
    deleted_observed_count = 0
    deleted_query_error_count = 0
    deleted_query_mismatch_count = 0
    deleted_recall_leak_count = 0
    observed_query_entries: list[list[Any]] = []
    deleted_query_count = sum(
        1 for query in expected["queries"] if query["expect_zero"]
    )
    query_conn: sqlite3.Connection | None = None
    try:
        query_conn = cd.connect_readonly(guarded, timeout=float(timeout))
        for query in expected["queries"]:
            query_id = query["query_id"]
            expect_zero = query["expect_zero"]
            try:
                raw_match = query_conn.execute(
                    "SELECT owner_id, character_id, item_id FROM items_fts "
                    "WHERE items_fts MATCH ?",
                    (query["query"],),
                ).fetchall()
                match_keys = _parse_match_rows(raw_match)
            except d17._MalformedObservation:
                return _rejected_report(
                    "malformed_observation",
                    checks_overrides={
                        "path_safety": "pass",
                        "logical_baseline": "pass",
                        "logical_integrity": checks["logical_integrity"],
                        "fts5_capability": "pass",
                        "fts_table": "pass",
                    },
                    logical=logical,
                )
            except sqlite3.Error as exc:
                if _sqlite_error_kind(exc) == "corruption":
                    query_error_count += 1
                    observed_query_entries.append([query_id, "error"])
                else:
                    query_unavailable_count += 1
                    observed_query_entries.append([query_id, "unavailable"])
                if expect_zero:
                    deleted_query_error_count += 1
                continue
            except (TypeError, ValueError, UnicodeError):
                query_unavailable_count += 1
                observed_query_entries.append([query_id, "unavailable"])
                if expect_zero:
                    deleted_query_error_count += 1
                continue
            observed_query_count += 1
            if expect_zero:
                deleted_observed_count += 1
            actual_count = len(match_keys)
            actual_digest = _result_digest(match_keys)
            observed_query_entries.append([query_id, actual_count, actual_digest])
            mismatched = bool(
                actual_count != query["expected_count"]
                or actual_digest != query["expected_digest"]
            )
            if mismatched:
                query_mismatch_count += 1
                if expect_zero:
                    deleted_query_mismatch_count += 1
            if expect_zero and actual_count > 0:
                deleted_recall_leak_count += 1
    except (sqlite3.Error, OSError, TypeError, ValueError, UnicodeError):
        if query_conn is not None:
            try:
                query_conn.close()
            except sqlite3.Error:
                pass
            query_conn = None
        return _rejected_report(
            "database_unreadable",
            checks_overrides={
                "path_safety": "pass",
                "logical_baseline": "pass",
                "logical_integrity": checks["logical_integrity"],
                "fts5_capability": "pass",
                "fts_table": "pass",
            },
            logical=logical,
        )
    finally:
        if query_conn is not None:
            try:
                query_conn.close()
            except sqlite3.Error:
                pass
    observed_query_digest = d17._canonical_digest(
        sorted(observed_query_entries, key=lambda entry: str(entry[0]))
    )
    verify_source_stage()
    try:
        integrity_status = _fts_integrity_check_on_isolated_copy(ws, guarded)
    except Exception:  # noqa: BLE001 - 不误报损坏/健康，也不泄露异常文本
        integrity_status = "incomplete"
    if integrity_status not in ("passed", "failed", "incomplete"):
        integrity_status = "incomplete"
    verify_source_stage()
    source_unchanged = not source_changed
    database.update(
        {
            "fts5_available": True,
            "logical_health": logical["health"],
            "expected_index_rows": expected["expected_index_count"],
            "observed_index_rows": observed_index_rows,
            "missing_index_rows": missing_index_rows,
            "stale_index_rows": stale_index_rows,
            "extra_index_rows": extra_index_rows,
            "duplicate_index_rows": duplicate_index_rows,
            "expected_query_count": expected["query_count"],
            "observed_query_count": observed_query_count,
            "query_mismatch_count": query_mismatch_count,
            "query_unavailable_count": query_unavailable_count,
            "deleted_query_count": deleted_query_count,
            "deleted_observed_count": deleted_observed_count,
            "deleted_query_error_count": deleted_query_error_count,
            "deleted_query_mismatch_count": deleted_query_mismatch_count,
            "deleted_recall_leak_count": deleted_recall_leak_count,
            "query_error_count": query_error_count,
            "fts_integrity_check": integrity_status,
            "expected_index_digest": expected["expected_index_digest"],
            "observed_index_digest": observed_index_digest,
            "expected_query_digest": expected["expected_query_digest"],
            "observed_query_digest": observed_query_digest,
            "source_sha256": source_sha_initial,
            "source_unchanged": source_unchanged,
        }
    )
    checks["source_unchanged"] = "pass" if source_unchanged else "fail"
    if not source_unchanged:
        faults.add("source_modified_during_diagnosis")
    if row_select_error_kind == "corruption":
        faults.add("inverted_index_integrity_failed")
        checks["index_rows"] = "fail"
    elif row_select_error_kind == "incomplete":
        faults.add("fts_integrity_check_incomplete")
        checks["index_rows"] = "not_run"
    elif row_drift:
        faults.add("index_row_drift")
        checks["index_rows"] = "fail"
    else:
        checks["index_rows"] = "pass"
    if deleted_query_count == 0:
        checks["deleted_zero_recall"] = "skipped"
    elif deleted_observed_count == 0:
        checks["deleted_zero_recall"] = "not_run"
    elif (
        deleted_query_error_count > 0
        or deleted_query_mismatch_count > 0
        or deleted_recall_leak_count > 0
    ):
        checks["deleted_zero_recall"] = "fail"
        if deleted_recall_leak_count > 0:
            faults.add("deleted_recall_leak")
    else:
        checks["deleted_zero_recall"] = "pass"
    if integrity_status == "failed":
        faults.add("inverted_index_integrity_failed")
        checks["fts_internal_integrity"] = "fail"
    elif integrity_status == "incomplete":
        faults.add("fts_integrity_check_incomplete")
        checks["fts_internal_integrity"] = "not_run"
    else:
        checks["fts_internal_integrity"] = "pass"
    if query_error_count > 0:
        faults.add("inverted_index_integrity_failed")
    if query_unavailable_count > 0:
        faults.add("fts_integrity_check_incomplete")
    if (
        row_select_error_kind is None
        and not row_drift
        and (
            query_mismatch_count > 0
            or (
                query_error_count == 0
                and query_unavailable_count == 0
                and observed_query_digest != expected["expected_query_digest"]
            )
        )
    ):
        faults.add("inverted_index_mismatch")
    match_failed = bool(
        query_mismatch_count > 0
        or query_error_count > 0
        or query_unavailable_count > 0
        or observed_query_count != expected["query_count"]
        or observed_query_digest != expected["expected_query_digest"]
    )
    checks["match_queries"] = "fail" if match_failed else "pass"
    report = _build_report(
        faults=faults, checks=checks, database=database, logical=logical
    )
    validate_fts_report(report)
    return report


def _validate_fault_list(report: dict[str, Any]) -> set[str]:
    faults = report["faults"]
    if type(faults) is not list or len(faults) > len(FAULT_CATALOG):
        raise FtsValidationError("faults invalid")
    codes: list[str] = []
    for entry in faults:
        if type(entry) is not dict or set(entry) != {
            "code",
            "category",
            "severity",
            "retryable",
            "message_key",
        }:
            raise FtsValidationError("fault object fields invalid")
        code = entry["code"]
        if type(code) is not str or code not in FAULT_CATALOG:
            raise FtsValidationError("fault code invalid")
        spec = FAULT_CATALOG[code]
        if (
            type(entry["category"]) is not str
            or entry["category"] != spec["category"]
            or type(entry["severity"]) is not str
            or entry["severity"] != spec["severity"]
            or type(entry["retryable"]) is not bool
            or entry["retryable"] is not spec["retryable"]
            or type(entry["message_key"]) is not str
            or entry["message_key"] != spec["message_key"]
        ):
            raise FtsValidationError("fault metadata invalid")
        codes.append(code)
    if codes != sorted(set(codes)):
        raise FtsValidationError("fault ordering invalid")
    if (
        not _is_nonneg_int(report["fault_count"])
        or report["fault_count"] != len(codes)
    ):
        raise FtsValidationError("fault count invalid")
    expected_categories = sorted(
        {FAULT_CATALOG[code]["category"] for code in codes}
    )
    if (
        type(report["fault_categories"]) is not list
        or report["fault_categories"] != expected_categories
    ):
        raise FtsValidationError("fault categories invalid")
    return set(codes)


def _validate_logical_summary(logical: Any) -> None:
    if type(logical) is not dict or set(logical) != LOGICAL_KEYS:
        raise FtsValidationError("logical summary fields invalid")
    if type(logical["health"]) is not str or logical["health"] not in (
        "healthy",
        "inconsistent",
        "rejected",
        "not_run",
    ):
        raise FtsValidationError("logical health invalid")
    if (
        logical["baseline_digest"] is not None
        and not _is_hex64(logical["baseline_digest"])
    ):
        raise FtsValidationError("logical digest invalid")
    if (
        type(logical["fault_categories"]) is not list
        or not all(type(item) is str for item in logical["fault_categories"])
        or logical["fault_categories"] != sorted(set(logical["fault_categories"]))
    ):
        raise FtsValidationError("logical categories invalid")
    known_categories = {
        spec["category"] for spec in d17.FAULT_CATALOG.values()
    }
    if not set(logical["fault_categories"]).issubset(known_categories):
        raise FtsValidationError("logical category invalid")
    if not _is_nonneg_int(logical["fault_count"]):
        raise FtsValidationError("logical fault count invalid")
    if logical["health"] == "healthy" and (
        logical["fault_count"] != 0
        or logical["fault_categories"]
        or logical["baseline_digest"] is None
    ):
        raise FtsValidationError("healthy logical summary invalid")
    if logical["health"] == "inconsistent" and (
        logical["fault_count"] <= 0
        or not logical["fault_categories"]
        or logical["baseline_digest"] is None
    ):
        raise FtsValidationError("inconsistent logical summary invalid")
    if logical["health"] in ("rejected", "not_run") and logical["baseline_digest"] is not None:
        raise FtsValidationError("rejected logical digest invalid")


def _validate_database_types(database: Any) -> None:
    if type(database) is not dict or set(database) != DATABASE_KEYS:
        raise FtsValidationError("database fields invalid")
    if database["fts5_available"] is not None and type(database["fts5_available"]) is not bool:
        raise FtsValidationError("fts5 flag invalid")
    if (
        type(database["logical_health"]) is not str
        or database["logical_health"]
        not in ("healthy", "inconsistent", "rejected", "not_run")
    ):
        raise FtsValidationError("database logical health invalid")
    count_keys = (
        "expected_index_rows",
        "observed_index_rows",
        "missing_index_rows",
        "stale_index_rows",
        "extra_index_rows",
        "duplicate_index_rows",
        "expected_query_count",
        "observed_query_count",
        "query_mismatch_count",
        "query_unavailable_count",
        "deleted_query_count",
        "deleted_observed_count",
        "deleted_query_error_count",
        "deleted_query_mismatch_count",
        "deleted_recall_leak_count",
        "query_error_count",
    )
    for key in count_keys:
        if database[key] is not None and not _is_nonneg_int(database[key]):
            raise FtsValidationError("database count invalid")
    if (
        type(database["fts_integrity_check"]) is not str
        or database["fts_integrity_check"]
        not in ("passed", "failed", "incomplete", "not_run")
    ):
        raise FtsValidationError("fts integrity status invalid")
    digest_keys = (
        "expected_index_digest",
        "observed_index_digest",
        "expected_query_digest",
        "observed_query_digest",
    )
    for key in digest_keys:
        if database[key] is not None and not _is_hex64(database[key]):
            raise FtsValidationError("database digest invalid")
    if database["source_sha256"] is not None and not _is_hex64(
        database["source_sha256"]
    ):
        raise FtsValidationError("source digest invalid")
    if database["source_unchanged"] is not None and type(database["source_unchanged"]) is not bool:
        raise FtsValidationError("source unchanged flag invalid")


def validate_fts_report(report: Any) -> None:
    if type(report) is not dict or set(report) != TOP_KEYS:
        raise FtsValidationError("report fields invalid")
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
        or type(report["health"]) is not str
        or report["health"] not in HEALTH_VALUES
        or type(report["healthy"]) is not bool
        or report["healthy"] is not (report["health"] == "healthy")
    ):
        raise FtsValidationError("report header invalid")
    checks = report["checks"]
    if type(checks) is not dict or set(checks) != set(CHECK_KEYS):
        raise FtsValidationError("checks fields invalid")
    for value in checks.values():
        if type(value) is not str or value not in CHECK_STATUSES:
            raise FtsValidationError("check status invalid")
    _validate_database_types(report["database"])
    _validate_logical_summary(report["logical"])
    redaction = report["redaction"]
    if (
        type(redaction) is not dict
        or set(redaction) != REDACTION_KEYS
        or type(redaction["policy"]) is not str
        or redaction["policy"] != REDACTION_POLICY
        or any(
            type(redaction[key]) is not bool or redaction[key] is not False
            for key in REDACTION_KEYS
            if key != "policy"
        )
    ):
        raise FtsValidationError("redaction fields invalid")
    codes = _validate_fault_list(report)
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    if (
        "/" in serialized
        or "\\" in serialized
        or any(ord(ch) < 32 and ch not in "\n\r\t" for ch in serialized)
        or "\x00" in serialized
    ):
        raise FtsValidationError("report contains path or control text")
    db = report["database"]
    logical = report["logical"]
    health = report["health"]
    digest_keys = (
        "expected_index_digest",
        "observed_index_digest",
        "expected_query_digest",
        "observed_query_digest",
    )
    count_keys = (
        "expected_index_rows",
        "observed_index_rows",
        "missing_index_rows",
        "stale_index_rows",
        "extra_index_rows",
        "duplicate_index_rows",
        "expected_query_count",
        "observed_query_count",
        "query_mismatch_count",
        "query_unavailable_count",
        "deleted_query_count",
        "deleted_observed_count",
        "deleted_query_error_count",
        "deleted_query_mismatch_count",
        "deleted_recall_leak_count",
        "query_error_count",
    )

    def require_empty_database() -> None:
        if (
            db["fts5_available"] is not None
            or db["logical_health"] != "not_run"
            or db["fts_integrity_check"] != "not_run"
            or db["source_sha256"] is not None
            or db["source_unchanged"] is not None
            or any(db[key] is not None for key in count_keys + digest_keys)
        ):
            raise FtsValidationError("rejected/empty database invalid")

    if health == "rejected":
        if not codes or not codes.issubset(REJECTED_CODES):
            raise FtsValidationError("rejected codes invalid")
        require_empty_database()
        if checks["path_safety"] not in ("pass", "fail"):
            raise FtsValidationError("rejected path check invalid")
        for key in (
            "logical_baseline",
            "logical_integrity",
        ):
            if checks[key] not in ("pass", "fail", "not_run"):
                raise FtsValidationError("rejected check invalid")
        for key in ("fts5_capability", "fts_table"):
            if checks[key] not in ("pass", "not_run"):
                raise FtsValidationError("rejected fts check invalid")
        for key in (
            "index_rows",
            "match_queries",
            "deleted_zero_recall",
            "fts_internal_integrity",
            "source_unchanged",
        ):
            if checks[key] != "not_run":
                raise FtsValidationError("rejected check must be not_run")
        if "unsafe_workspace_path" in codes and checks["path_safety"] != "fail":
            raise FtsValidationError("unsafe path check invalid")
        if "malformed_observation" in codes and (
            checks["path_safety"] != "pass"
            or checks["logical_baseline"] != "pass"
            or checks["fts5_capability"] != "pass"
            or checks["fts_table"] != "pass"
        ):
            raise FtsValidationError("malformed checks invalid")
        if "logical_baseline_rejected" in codes and checks["logical_baseline"] != "fail":
            raise FtsValidationError("baseline reject check invalid")
        if "fts_expectation_invalid" in codes and checks["logical_baseline"] != "not_run":
            raise FtsValidationError("expectation reject check invalid")
        return

    if health == "unsupported":
        if (
            "fts5_unavailable" not in codes
            or codes & REJECTED_CODES
            or not codes.issubset(UNSUPPORTED_CODES | {"business_logic_error", "source_modified_during_diagnosis"})
        ):
            raise FtsValidationError("unsupported codes invalid")
        if (
            checks["path_safety"] != "pass"
            or checks["logical_baseline"] != "pass"
            or checks["fts5_capability"] != "fail"
        ):
            raise FtsValidationError("unsupported checks invalid")
        if checks["logical_integrity"] not in ("pass", "fail"):
            raise FtsValidationError("unsupported logical check invalid")
        if checks["logical_integrity"] != (
            "pass" if logical["health"] == "healthy" else "fail"
        ) or logical["health"] not in ("healthy", "inconsistent"):
            raise FtsValidationError("unsupported logical health invalid")
        for key in (
            "fts_table",
            "index_rows",
            "match_queries",
            "deleted_zero_recall",
            "fts_internal_integrity",
        ):
            if checks[key] != "not_run":
                raise FtsValidationError("unsupported fts check invalid")
        if (
            db["fts5_available"] is not False
            or db["logical_health"] not in ("healthy", "inconsistent")
            or db["logical_health"] != logical["health"]
            or db["fts_integrity_check"] != "not_run"
            or db["expected_index_rows"] is None
            or db["expected_query_count"] is None
            or db["expected_index_digest"] is None
            or db["expected_query_digest"] is None
            or any(
                db[key] is not None
                for key in (
                    "observed_index_rows",
                    "missing_index_rows",
                    "stale_index_rows",
                    "extra_index_rows",
                    "duplicate_index_rows",
                    "observed_query_count",
                    "query_mismatch_count",
                    "query_unavailable_count",
                    "deleted_query_count",
                    "deleted_observed_count",
                    "deleted_query_error_count",
                    "deleted_query_mismatch_count",
                    "deleted_recall_leak_count",
                    "query_error_count",
                    "observed_index_digest",
                    "observed_query_digest",
                )
            )
            or db["source_sha256"] is None
            or db["source_unchanged"] is None
            or checks["source_unchanged"]
            != ("pass" if db["source_unchanged"] else "fail")
        ):
            raise FtsValidationError("unsupported database invalid")
        if ("source_modified_during_diagnosis" in codes) is not (
            db["source_unchanged"] is False
        ):
            raise FtsValidationError("unsupported source fault invalid")
        if ("business_logic_error" in codes) is not (
            db["logical_health"] == "inconsistent"
        ):
            raise FtsValidationError("unsupported logical fault invalid")
        return

    # healthy / inconsistent database shape.
    if (
        db["fts5_available"] is not True
        or db["logical_health"] not in ("healthy", "inconsistent")
        or db["logical_health"] != logical["health"]
        or db["source_sha256"] is None
        or db["source_unchanged"] is None
        or checks["path_safety"] != "pass"
        or checks["logical_baseline"] != "pass"
        or checks["fts5_capability"] != "pass"
        or checks["source_unchanged"]
        != ("pass" if db["source_unchanged"] else "fail")
        or ("source_modified_during_diagnosis" in codes)
        is not (db["source_unchanged"] is False)
        or checks["logical_integrity"]
        != ("pass" if db["logical_health"] == "healthy" else "fail")
        or ("business_logic_error" in codes)
        is not (db["logical_health"] == "inconsistent")
        or db["expected_index_rows"] is None
        or db["expected_query_count"] is None
        or db["expected_index_digest"] is None
        or db["expected_query_digest"] is None
        or db["deleted_query_count"] is None
        or db["deleted_query_count"] > db["expected_query_count"]
    ):
        raise FtsValidationError("report logical/database consistency invalid")

    table_fault = bool(codes & {"fts_table_missing", "fts_schema_mismatch"})
    if table_fault:
        if (
            checks["fts_table"] != "fail"
            or any(
                checks[key] != "not_run"
                for key in (
                    "index_rows",
                    "match_queries",
                    "deleted_zero_recall",
                    "fts_internal_integrity",
                )
            )
            or db["fts_integrity_check"] != "not_run"
            or any(
                db[key] is not None
                for key in (
                    "observed_index_rows",
                    "missing_index_rows",
                    "stale_index_rows",
                    "extra_index_rows",
                    "duplicate_index_rows",
                    "observed_query_count",
                    "query_mismatch_count",
                    "query_unavailable_count",
                    "deleted_observed_count",
                    "deleted_query_error_count",
                    "deleted_query_mismatch_count",
                    "deleted_recall_leak_count",
                    "query_error_count",
                    "observed_index_digest",
                    "observed_query_digest",
                )
            )
        ):
            raise FtsValidationError("table fault database invalid")
        if health != "inconsistent":
            raise FtsValidationError("table fault health invalid")
        return

    if checks["fts_table"] != "pass":
        raise FtsValidationError("fts table check invalid")
    row_select_missing = db["observed_index_rows"] is None
    skip_counts = (
        {
            "observed_index_rows",
            "missing_index_rows",
            "stale_index_rows",
            "extra_index_rows",
            "duplicate_index_rows",
        }
        if row_select_missing
        else set()
    )
    for key in count_keys:
        if key in skip_counts:
            continue
        if db[key] is None:
            raise FtsValidationError("consistent database count missing")
    for key in digest_keys:
        if row_select_missing and key == "observed_index_digest":
            continue
        if db[key] is None:
            raise FtsValidationError("consistent database digest missing")
    if (
        db["fts_integrity_check"] not in ("passed", "failed", "incomplete")
        or db["observed_query_count"]
        + db["query_error_count"]
        + db["query_unavailable_count"]
        != db["expected_query_count"]
        or db["query_mismatch_count"] > db["observed_query_count"]
        or db["deleted_observed_count"] + db["deleted_query_error_count"]
        != db["deleted_query_count"]
        or db["deleted_query_mismatch_count"] > db["deleted_observed_count"]
        or db["deleted_query_mismatch_count"] > db["query_mismatch_count"]
        or db["deleted_recall_leak_count"] > db["deleted_query_mismatch_count"]
        or db["deleted_query_error_count"]
        > db["query_error_count"] + db["query_unavailable_count"]
    ):
        raise FtsValidationError("query accounting invalid")

    if row_select_missing:
        if checks["index_rows"] == "fail":
            if "inverted_index_integrity_failed" not in codes:
                raise FtsValidationError("row select corruption fault invalid")
        elif checks["index_rows"] == "not_run":
            if "fts_integrity_check_incomplete" not in codes:
                raise FtsValidationError("row select incomplete fault invalid")
        else:
            raise FtsValidationError("row select check invalid")
        if any(
            db[key] is not None
            for key in (
                "missing_index_rows",
                "stale_index_rows",
                "extra_index_rows",
                "duplicate_index_rows",
                "observed_index_digest",
            )
        ):
            raise FtsValidationError("row select failure invalid")
        row_drift = False
    else:
        row_drift = bool(
            db["missing_index_rows"]
            or db["stale_index_rows"]
            or db["extra_index_rows"]
            or db["duplicate_index_rows"]
            or db["observed_index_rows"] != db["expected_index_rows"]
            or db["observed_index_digest"] != db["expected_index_digest"]
        )
        if ("index_row_drift" in codes) is not row_drift:
            raise FtsValidationError("row drift fault consistency invalid")
        if checks["index_rows"] != ("fail" if row_drift else "pass"):
            raise FtsValidationError("row drift check invalid")
    if row_select_missing and "index_row_drift" in codes:
        raise FtsValidationError("row drift with select failure invalid")
    if db["deleted_query_count"] == 0:
        expected_deleted_status = "skipped"
    elif db["deleted_observed_count"] == 0:
        expected_deleted_status = "not_run"
    elif (
        db["deleted_query_error_count"] > 0
        or db["deleted_query_mismatch_count"] > 0
        or db["deleted_recall_leak_count"] > 0
    ):
        expected_deleted_status = "fail"
    else:
        expected_deleted_status = "pass"
    if checks["deleted_zero_recall"] != expected_deleted_status:
        raise FtsValidationError("deleted recall check invalid")
    if ("deleted_recall_leak" in codes) is not (
        db["deleted_recall_leak_count"] > 0
    ):
        raise FtsValidationError("deleted recall fault invalid")
    if db["fts_integrity_check"] == "failed":
        expected_internal_check = "fail"
    elif db["fts_integrity_check"] == "incomplete":
        expected_internal_check = "not_run"
    else:
        expected_internal_check = "pass"
    if checks["fts_internal_integrity"] != expected_internal_check:
        raise FtsValidationError("fts integrity check invalid")
    row_select_corruption = row_select_missing and checks["index_rows"] == "fail"
    row_select_incomplete = row_select_missing and checks["index_rows"] == "not_run"
    if ("inverted_index_integrity_failed" in codes) is not (
        db["fts_integrity_check"] == "failed"
        or db["query_error_count"] > 0
        or row_select_corruption
    ):
        raise FtsValidationError("inverted integrity fault invalid")
    if ("fts_integrity_check_incomplete" in codes) is not (
        db["fts_integrity_check"] == "incomplete"
        or db["query_unavailable_count"] > 0
        or row_select_incomplete
    ):
        raise FtsValidationError("incomplete check fault invalid")
    expected_match_fail = bool(
        db["query_mismatch_count"] > 0
        or db["query_error_count"] > 0
        or db["query_unavailable_count"] > 0
        or db["observed_query_count"] != db["expected_query_count"]
        or db["observed_query_digest"] != db["expected_query_digest"]
    )
    if checks["match_queries"] != ("fail" if expected_match_fail else "pass"):
        raise FtsValidationError("match query check invalid")
    if not row_select_missing and not row_drift:
        expected_mismatch = bool(
            db["query_mismatch_count"] > 0
            or (
                db["query_error_count"] == 0
                and db["query_unavailable_count"] == 0
                and db["observed_query_digest"] != db["expected_query_digest"]
            )
        )
        if ("inverted_index_mismatch" in codes) is not expected_mismatch:
            raise FtsValidationError("inverted mismatch fault invalid")
    elif "inverted_index_mismatch" in codes:
        raise FtsValidationError("inverted mismatch with row drift invalid")
    if health == "healthy":
        expected_deleted_healthy = (
            "pass" if db["deleted_query_count"] > 0 else "skipped"
        )
        if (
            codes
            or any(
                value != "pass"
                for key, value in checks.items()
                if key != "deleted_zero_recall"
            )
            or checks["deleted_zero_recall"] != expected_deleted_healthy
            or db["logical_health"] != "healthy"
            or db["missing_index_rows"]
            or db["stale_index_rows"]
            or db["extra_index_rows"]
            or db["duplicate_index_rows"]
            or db["query_mismatch_count"]
            or db["query_unavailable_count"]
            or db["deleted_recall_leak_count"]
            or db["deleted_query_error_count"]
            or db["deleted_query_mismatch_count"]
            or db["query_error_count"]
            or db["observed_query_count"] != db["expected_query_count"]
            or db["observed_index_rows"] != db["expected_index_rows"]
            or db["observed_index_digest"] != db["expected_index_digest"]
            or db["observed_query_digest"] != db["expected_query_digest"]
            or db["fts_integrity_check"] != "passed"
            or db["source_unchanged"] is not True
            or logical["fault_count"] != 0
        ):
            raise FtsValidationError("healthy report consistency invalid")
    else:
        if health != "inconsistent" or not codes:
            raise FtsValidationError("inconsistent report faults missing")


def write_fts_report(
    ws: lc.Workspace,
    name: str,
    report: dict[str, Any],
    *,
    fault_hook: Callable[[str], None] | None = None,
) -> Path:
    if type(name) is not str or not REPORT_NAME_RE.fullmatch(name):
        raise FtsValidationError("invalid report name")
    validate_fts_report(report)
    payload = (json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    target = ws.work_root / f"fts-report-{name}.json"
    staging = ws.work_root / f"{REPORT_STAGING_PREFIX}fts-report-{name}.json"
    guard = cd.guard_direct_child_target(
        ws.root, ws.work_root, target, FtsSafetyError, sidecar_suffixes=()
    )
    staging_guard = cd.guard_direct_child_target(
        ws.root, ws.work_root, staging, FtsSafetyError, sidecar_suffixes=()
    )
    staging_identity: tuple[int, int] | None = None
    published = False
    try:
        try:
            fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError as exc:
            raise FtsSafetyError("cannot create report staging") from exc
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            os.close(fd)
            raise FtsSafetyError("report staging unsafe")
        staging_identity = (st.st_dev, st.st_ino)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            cd.fsync_dir(staging.parent)
        except BaseException:
            raise
        if fault_hook is not None:
            fault_hook("after_staging")
        _verify_regular_identity(staging, staging_identity)
        try:
            os.link(staging, target)
        except FileExistsError as exc:
            raise FtsSafetyError("refusing to overwrite existing report") from exc
        published = True
        try:
            target_st = os.lstat(target)
            staging_st = os.lstat(staging)
        except OSError as exc:
            raise FtsSafetyError("published report link missing") from exc
        if (
            stat.S_ISLNK(target_st.st_mode)
            or not stat.S_ISREG(target_st.st_mode)
            or stat.S_ISLNK(staging_st.st_mode)
            or not stat.S_ISREG(staging_st.st_mode)
            or (target_st.st_dev, target_st.st_ino) != staging_identity
            or (staging_st.st_dev, staging_st.st_ino) != staging_identity
            or target_st.st_nlink != 2
            or staging_st.st_nlink != 2
        ):
            raise FtsSafetyError("published report link mismatch")
        os.unlink(staging)
        cd.fsync_dir(target.parent)
        _verify_regular_identity(target, staging_identity)
        if fault_hook is not None:
            fault_hook("after_publish")
        return target
    except BaseException:
        if published and staging_identity is not None:
            try:
                target_st = os.lstat(target)
                if (
                    stat.S_ISREG(target_st.st_mode)
                    and not stat.S_ISLNK(target_st.st_mode)
                    and (target_st.st_dev, target_st.st_ino) == staging_identity
                ):
                    os.unlink(target)
            except OSError:
                pass
        if staging_identity is not None:
            try:
                staging_st = os.lstat(staging)
                if (
                    stat.S_ISREG(staging_st.st_mode)
                    and not stat.S_ISLNK(staging_st.st_mode)
                    and (staging_st.st_dev, staging_st.st_ino)
                    == staging_identity
                ):
                    os.unlink(staging)
            except OSError:
                pass
        raise


def _verify_regular_identity(path: Path, identity: tuple[int, int]) -> None:
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise FtsSafetyError("owned file missing") from exc
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
        or (st.st_dev, st.st_ino) != identity
    ):
        raise FtsSafetyError("owned file identity unsafe")


# Drill and CLI are appended below.


# ---------------------------------------------------------------------------
# Drill scenarios and CLI
# ---------------------------------------------------------------------------


def _mixed_empty_database() -> dict[str, Any]:
    return {
        "fts5_available": None,
        "query_count": None,
        "observed_query_count": None,
        "query_error_count": None,
        "query_mismatch_count": None,
        "same_count_mismatch_count": None,
        "duplicate_result_count": None,
        "scope_filter_violation_count": None,
        "zero_query_count": None,
        "zero_observed_count": None,
        "zero_leak_count": None,
        "expected_rows_total": None,
        "observed_rows_total": None,
        "source_sha256": None,
        "source_unchanged": None,
    }


def _mixed_redaction() -> dict[str, Any]:
    return {
        "policy": REDACTION_POLICY,
        "raw_content_exported": False,
        "item_or_scope_ids_exported": False,
        "sql_or_exception_text_exported": False,
        "absolute_paths_exported": False,
    }


def _mixed_report(
    health: str,
    checks: dict[str, bool],
    database: dict[str, Any],
) -> dict[str, Any]:
    return {
        "format": MIXED_REPORT_FORMAT,
        "format_version": MIXED_REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "report_kind": MIXED_REPORT_KIND,
        "generated_at": cd.utc_now(),
        "health": health,
        "healthy": health == "healthy",
        "checks": {key: bool(checks[key]) for key in MIXED_CHECK_KEYS},
        "database": {key: database[key] for key in MIXED_DATABASE_KEYS},
        "redaction": _mixed_redaction(),
    }


def _mixed_false_checks() -> dict[str, bool]:
    return {key: False for key in MIXED_CHECK_KEYS}


def validate_mixed_match_report(report: Any) -> None:
    if type(report) is not dict or set(report) != MIXED_REPORT_KEYS:
        raise FtsValidationError("mixed report fields invalid")
    if (
        type(report["format"]) is not str
        or report["format"] != MIXED_REPORT_FORMAT
        or type(report["format_version"]) is not int
        or report["format_version"] != MIXED_REPORT_VERSION
        or report["synthetic_only"] is not True
        or report["test_only"] is not True
        or type(report["report_kind"]) is not str
        or report["report_kind"] != MIXED_REPORT_KIND
        or not _is_utc_timestamp(report["generated_at"])
        or type(report["health"]) is not str
        or report["health"] not in ("healthy", "inconsistent", "rejected", "unsupported")
        or type(report["healthy"]) is not bool
        or report["healthy"] is not (report["health"] == "healthy")
    ):
        raise FtsValidationError("mixed report header invalid")
    checks = report["checks"]
    if type(checks) is not dict or set(checks) != set(MIXED_CHECK_KEYS) or not all(
        type(checks[key]) is bool for key in MIXED_CHECK_KEYS
    ):
        raise FtsValidationError("mixed report checks invalid")
    db = report["database"]
    if type(db) is not dict or set(db) != MIXED_DATABASE_KEYS:
        raise FtsValidationError("mixed report database fields invalid")
    if db["fts5_available"] is not None and type(db["fts5_available"]) is not bool:
        raise FtsValidationError("mixed report fts5 flag invalid")
    count_keys = (
        "query_count",
        "observed_query_count",
        "query_error_count",
        "query_mismatch_count",
        "same_count_mismatch_count",
        "duplicate_result_count",
        "scope_filter_violation_count",
        "zero_query_count",
        "zero_observed_count",
        "zero_leak_count",
        "expected_rows_total",
        "observed_rows_total",
    )
    for key in count_keys:
        if db[key] is not None and not _is_nonneg_int(db[key]):
            raise FtsValidationError("mixed report count invalid")
    if db["source_sha256"] is not None and not _is_hex64(db["source_sha256"]):
        raise FtsValidationError("mixed report source digest invalid")
    if db["source_unchanged"] is not None and type(db["source_unchanged"]) is not bool:
        raise FtsValidationError("mixed report source flag invalid")
    redaction = report["redaction"]
    if (
        type(redaction) is not dict
        or set(redaction) != REDACTION_KEYS
        or type(redaction["policy"]) is not str
        or redaction["policy"] != REDACTION_POLICY
        or any(
            type(redaction[key]) is not bool or redaction[key] is not False
            for key in REDACTION_KEYS
            if key != "policy"
        )
    ):
        raise FtsValidationError("mixed report redaction invalid")
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    if (
        "/" in serialized
        or "\\" in serialized
        or "\x00" in serialized
        or any(ord(ch) < 32 and ch not in "\n\r\t" for ch in serialized)
        or any(
            token in serialized
            for token in (
                "记忆",
                "花园",
                "你好",
                "北京",
                "上海",
                "孤岛词",
                "hello",
                "café",
                "cafe",
                "naïve",
                "owner-alpha",
                "char-alpha",
                "SELECT ",
            )
        )
    ):
        raise FtsValidationError("mixed report contains raw text or path")
    health = report["health"]
    if health in ("healthy", "inconsistent"):
        if db["fts5_available"] is not True or any(
            db[key] is None for key in count_keys
        ):
            raise FtsValidationError("mixed report normal counts missing")
        if (
            db["query_count"] != MIXED_EXPECTED_QUERY_COUNT
            or db["zero_query_count"] != MIXED_EXPECTED_ZERO_QUERY_COUNT
            or db["expected_rows_total"] != MIXED_EXPECTED_ROWS_TOTAL
        ):
            raise FtsValidationError("mixed report fixed totals mismatch")
        if (
            db["observed_query_count"] + db["query_error_count"]
            != db["query_count"]
            or db["observed_query_count"] > db["query_count"]
            or db["query_error_count"] > db["query_count"]
            or db["query_mismatch_count"] > db["observed_query_count"]
            or db["same_count_mismatch_count"] > db["query_mismatch_count"]
            or db["duplicate_result_count"] > db["query_mismatch_count"]
            or db["duplicate_result_count"] > db["observed_query_count"]
            or db["scope_filter_violation_count"]
            > db["query_mismatch_count"]
            or db["scope_filter_violation_count"]
            > db["observed_query_count"]
            or db["zero_observed_count"] > db["zero_query_count"]
            or db["zero_leak_count"] > db["zero_observed_count"]
            or db["zero_observed_count"] + db["query_error_count"]
            < db["zero_query_count"]
            or db["zero_query_count"] > db["query_count"]
        ):
            raise FtsValidationError("mixed report count accounting invalid")
        if db["observed_query_count"] == 0 and db["observed_rows_total"] != 0:
            raise FtsValidationError("mixed report row total without observations")
        if (
            not checks["path_safety"]
            or not checks["fts5_capability"]
            or db["source_sha256"] is None
            or db["source_unchanged"] is None
            or checks["source_unchanged"] != bool(db["source_unchanged"])
        ):
            raise FtsValidationError("mixed report source or capability invalid")
        computed_all_queries = (
            db["observed_query_count"] == db["query_count"]
            and db["query_error_count"] == 0
        )
        computed_result_multiset = (
            computed_all_queries
            and db["query_mismatch_count"] == 0
            and db["duplicate_result_count"] == 0
            and db["scope_filter_violation_count"] == 0
        )
        computed_zero_recall = (
            db["zero_query_count"] > 0
            and db["zero_observed_count"] == db["zero_query_count"]
            and db["zero_leak_count"] == 0
        )
        if (
            checks["all_queries_executed"] != computed_all_queries
            or checks["result_multiset_match"] != computed_result_multiset
            or checks["zero_recall"] != computed_zero_recall
        ):
            raise FtsValidationError("mixed report check state mismatch")
        if (
            computed_result_multiset
            and db["observed_rows_total"] != db["expected_rows_total"]
        ):
            raise FtsValidationError("mixed report matched rows total mismatch")
        all_clean = bool(
            all(checks.values())
            and db["query_error_count"] == 0
            and db["query_mismatch_count"] == 0
            and db["same_count_mismatch_count"] == 0
            and db["duplicate_result_count"] == 0
            and db["scope_filter_violation_count"] == 0
            and db["zero_leak_count"] == 0
            and db["observed_query_count"] == db["query_count"]
            and db["zero_observed_count"] == db["zero_query_count"]
            and db["observed_rows_total"] == db["expected_rows_total"]
            and db["expected_rows_total"] == MIXED_EXPECTED_ROWS_TOTAL
            and db["source_unchanged"] is True
        )
        if health == "healthy":
            if not all_clean or db["source_unchanged"] is not True:
                raise FtsValidationError("mixed healthy report consistency invalid")
        elif all_clean:
            raise FtsValidationError("mixed report all-clean state must be healthy")
    elif health == "unsupported":
        if (
            db["fts5_available"] is not False
            or any(db[key] is not None for key in count_keys)
            or db["source_sha256"] is not None
            or db["source_unchanged"] is not None
            or checks["fts5_capability"]
            or checks["source_unchanged"]
            or not checks["path_safety"]
            or any(
                checks[key]
                for key in MIXED_CHECK_KEYS
                if key not in ("path_safety",)
            )
        ):
            raise FtsValidationError("mixed unsupported report invalid")
    elif health == "rejected":
        if (
            db["fts5_available"] is not None
            or any(db[key] is not None for key in count_keys)
            or db["source_sha256"] is not None
            or db["source_unchanged"] is not None
            or any(checks.values())
        ):
            raise FtsValidationError("mixed rejected report invalid")

def _create_mixed_case(ws: lc.Workspace, name: str) -> Path:
    target = _create_case_copy(ws, name)
    sidecars, state = h._guard_sidecars(target)
    if state != "ok" or any(v is not None for v in sidecars.values()):
        raise FtsSafetyError("mixed case sidecar before corpus write")
    conn = sqlite3.connect(str(target), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM items_fts")
        conn.execute("DELETE FROM deletions")
        conn.execute("DELETE FROM items")
        item_rows: list[tuple[Any, ...]] = []
        deletion_rows: list[tuple[Any, ...]] = []
        fts_rows: list[tuple[Any, ...]] = []
        for scope_index in MIXED_SCOPE_INDICES:
            owner, character = mt.SCOPES[scope_index]
            for item_id in range(1, 6):
                search_text = MIXED_CORPUS[(scope_index, item_id)]
                kind = mt._kind(item_id)
                updated_at = mt._updated_at(scope_index, item_id)
                if search_text is None:
                    item_rows.append(
                        (
                            owner,
                            character,
                            item_id,
                            kind,
                            None,
                            None,
                            "deleted",
                            2,
                            updated_at,
                        )
                    )
                    deletion_rows.append(
                        (
                            owner,
                            character,
                            item_id,
                            updated_at,
                            f"del-{scope_index}-{item_id}",
                        )
                    )
                else:
                    item_rows.append(
                        (
                            owner,
                            character,
                            item_id,
                            kind,
                            mt._payload((owner, character), item_id, 1),
                            search_text,
                            "active",
                            1,
                            updated_at,
                        )
                    )
                    fts_rows.append(
                        (owner, character, item_id, search_text)
                    )
        conn.executemany(
            "INSERT INTO items(owner_id,character_id,item_id,kind,payload,"
            "search_text,state,version,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            item_rows,
        )
        conn.executemany(
            "INSERT INTO deletions(owner_id,character_id,item_id,deleted_at,"
            "operation_id) VALUES(?,?,?,?,?)",
            deletion_rows,
        )
        conn.executemany(
            "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) "
            "VALUES(?,?,?,?)",
            fts_rows,
        )
        conn.execute("COMMIT")
    finally:
        conn.close()
    sidecars, state = h._guard_sidecars(target)
    if state != "ok" or any(v is not None for v in sidecars.values()):
        raise FtsSafetyError("mixed case sidecar after corpus write")
    return target


def diagnose_mixed_unicode_scope_matches(
    ws: lc.Workspace,
    db_path: Path | str,
    *,
    timeout: float = SQLITE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """独立专项：固定混合语料+手写期望+owner/character 真实绑定过滤。"""
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(float(timeout))
        or timeout <= 0
        or timeout > 5.0
    ):
        raise FtsValidationError("invalid mixed diagnostic timeout")
    guarded, state = h._guard_database_path(ws, db_path)
    if state != "ok" or guarded is None:
        return _mixed_report("rejected", _mixed_false_checks(), _mixed_empty_database())
    sidecars, side_state = h._guard_sidecars(guarded)
    if side_state != "ok":
        return _mixed_report("rejected", _mixed_false_checks(), _mixed_empty_database())
    try:
        with open(guarded, "rb") as handle:
            header = handle.read(100)
    except OSError:
        return _mixed_report("rejected", _mixed_false_checks(), _mixed_empty_database())
    if (
        len(header) < 100
        or header[: len(h.SQLITE_MAGIC)] != h.SQLITE_MAGIC
        or any(v is not None for v in sidecars.values())
        or header[18] == 2
        or header[19] == 2
    ):
        return _mixed_report("rejected", _mixed_false_checks(), _mixed_empty_database())
    if not _fts5_available():
        checks = _mixed_false_checks()
        checks["path_safety"] = True
        db = _mixed_empty_database()
        db["fts5_available"] = False
        report = _mixed_report("unsupported", checks, db)
        validate_mixed_match_report(report)
        return report
    try:
        source_sha = _hash_regular(guarded)
    except FtsSafetyError:
        return _mixed_report("rejected", _mixed_false_checks(), _mixed_empty_database())
    query_count = len(MIXED_QUERY_SPECS)
    zero_query_count = sum(
        1 for spec in MIXED_QUERY_SPECS if not spec["expected_ids"]
    )
    expected_rows_total = sum(
        len(spec["expected_ids"]) for spec in MIXED_QUERY_SPECS
    )
    checks = _mixed_false_checks()
    checks["path_safety"] = True
    checks["fts5_capability"] = True
    db = _mixed_empty_database()
    db.update(
        {
            "fts5_available": True,
            "query_count": query_count,
            "observed_query_count": 0,
            "query_error_count": 0,
            "query_mismatch_count": 0,
            "same_count_mismatch_count": 0,
            "duplicate_result_count": 0,
            "scope_filter_violation_count": 0,
            "zero_query_count": zero_query_count,
            "zero_observed_count": 0,
            "zero_leak_count": 0,
            "expected_rows_total": expected_rows_total,
            "observed_rows_total": 0,
            "source_sha256": source_sha,
            "source_unchanged": False,
        }
    )
    conn: sqlite3.Connection | None = None
    observed_query_count = 0
    query_error_count = 0
    query_mismatch_count = 0
    same_count_mismatch_count = 0
    duplicate_result_count = 0
    scope_filter_violation_count = 0
    zero_observed_count = 0
    zero_leak_count = 0
    observed_rows_total = 0
    category_ok = {
        key: True
        for key in (
            "chinese_whole_and_substring",
            "punctuation_and_separators",
            "phrase_and_prefix",
            "case_and_diacritics",
            "scope_isolation",
        )
    }
    try:
        conn = cd.connect_readonly(guarded, timeout=float(timeout))
        try:
            validate_fixed_fts_schema(conn)
        except (FtsValidationError, sqlite3.Error, TypeError, ValueError):
            db["query_error_count"] = query_count
            db["fts5_available"] = True
            db["source_unchanged"] = _safe_same_hash(guarded, source_sha)
            checks["source_unchanged"] = bool(db["source_unchanged"])
            db["source_unchanged"] = checks["source_unchanged"]
            report = _mixed_report("inconsistent", checks, db)
            validate_mixed_match_report(report)
            return report
        checks["fixed_fts_schema"] = True
        for spec in MIXED_QUERY_SPECS:
            scope_index = spec["scope_index"]
            owner, character = mt.SCOPES[scope_index]
            expected_rows = sorted(
                (owner, character, item_id)
                for item_id in spec["expected_ids"]
            )
            try:
                raw_rows = conn.execute(
                    "SELECT owner_id, character_id, item_id FROM items_fts "
                    "WHERE owner_id=? AND character_id=? AND items_fts MATCH ?",
                    (owner, character, spec["query"]),
                ).fetchall()
                parsed_rows: list[tuple[str, str, int]] = []
                for raw in raw_rows:
                    if type(raw) is not tuple or len(raw) != 3:
                        raise ValueError("malformed")
                    parsed_rows.append(
                        (
                            d17._obs_identifier(raw[0]),
                            d17._obs_identifier(raw[1]),
                            d17._obs_int(raw[2], minimum=1),
                        )
                    )
            except (sqlite3.Error, d17._MalformedObservation, TypeError, ValueError, UnicodeError):
                query_error_count += 1
                for category in spec["categories"]:
                    category_ok[category] = False
                continue
            observed_query_count += 1
            observed_rows_total += len(parsed_rows)
            if len(parsed_rows) != len(set(parsed_rows)):
                duplicate_result_count += 1
            scope_ok = all(
                row_owner == owner and row_char == character
                for row_owner, row_char, _ in parsed_rows
            )
            if not scope_ok:
                scope_filter_violation_count += 1
            actual_sorted = sorted(parsed_rows)
            mismatch = actual_sorted != expected_rows or not scope_ok
            if mismatch:
                query_mismatch_count += 1
                if len(parsed_rows) == len(expected_rows):
                    same_count_mismatch_count += 1
            if not spec["expected_ids"]:
                zero_observed_count += 1
                if parsed_rows:
                    zero_leak_count += 1
            passed_query = not mismatch
            if not passed_query:
                for category in spec["categories"]:
                    category_ok[category] = False
    except (sqlite3.Error, OSError, TypeError, ValueError, UnicodeError, d17._MalformedObservation):
        # 读取/查询层失败：无法完成检查，不得当作零命中或健康。
        query_error_count = max(1, query_count - observed_query_count)
        for key in category_ok:
            category_ok[key] = False
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
    source_unchanged = _safe_same_hash(guarded, source_sha)
    db.update(
        {
            "observed_query_count": observed_query_count,
            "query_error_count": query_error_count,
            "query_mismatch_count": query_mismatch_count,
            "same_count_mismatch_count": same_count_mismatch_count,
            "duplicate_result_count": duplicate_result_count,
            "scope_filter_violation_count": scope_filter_violation_count,
            "zero_observed_count": zero_observed_count,
            "zero_leak_count": zero_leak_count,
            "observed_rows_total": observed_rows_total,
            "source_unchanged": source_unchanged,
        }
    )
    checks["all_queries_executed"] = bool(
        observed_query_count == query_count and query_error_count == 0
    )
    for key in category_ok:
        checks[key] = bool(category_ok[key])
    checks["zero_recall"] = bool(
        zero_query_count > 0
        and zero_observed_count == zero_query_count
        and zero_leak_count == 0
    )
    checks["result_multiset_match"] = bool(
        checks["all_queries_executed"]
        and query_mismatch_count == 0
        and duplicate_result_count == 0
        and scope_filter_violation_count == 0
    )
    checks["source_unchanged"] = source_unchanged
    healthy = bool(
        all(checks.values())
        and query_error_count == 0
        and query_mismatch_count == 0
        and duplicate_result_count == 0
        and scope_filter_violation_count == 0
        and zero_leak_count == 0
        and observed_query_count == query_count
        and observed_rows_total == expected_rows_total
        and source_unchanged
    )
    report = _mixed_report("healthy" if healthy else "inconsistent", checks, db)
    validate_mixed_match_report(report)
    return report


def _safe_same_hash(path: Path, expected_sha: str) -> bool:
    try:
        return _hash_regular(path) == expected_sha
    except FtsSafetyError:
        return False


def _create_case_copy(ws: lc.Workspace, name: str) -> Path:
    if type(name) is not str or not QUERY_ID_RE.fullmatch(name):
        raise FtsValidationError("invalid case name")
    source = ws.source_path
    target = ws.work_root / f"case-{name}.sqlite3"
    cd.guard_direct_child_target(
        ws.root,
        ws.work_root,
        target,
        FtsSafetyError,
        sidecar_suffixes=cd.SIDECAR_SUFFIXES,
    )
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    src_fd = os.open(source, flags)
    try:
        st = os.fstat(src_fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or stat.S_ISLNK(st.st_mode):
            raise FtsSafetyError("source unsafe for case copy")
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as handle:
                while True:
                    chunk = os.read(src_fd, 1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
    finally:
        os.close(src_fd)
    return target


def _mutate_case(path: Path, sql: str, params: tuple[Any, ...] = ()) -> None:
    sidecars, state = h._guard_sidecars(path)
    if state != "ok" or any(value is not None for value in sidecars.values()):
        raise FtsSafetyError("case sidecar before mutation")
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute(sql, params)
    finally:
        conn.close()
    sidecars, state = h._guard_sidecars(path)
    if state != "ok" or any(value is not None for value in sidecars.values()):
        raise FtsSafetyError("case sidecar after mutation")


def _diag(
    ws: lc.Workspace,
    path: Path,
    baseline_path: Path,
    trusted: dict[str, Any],
) -> dict[str, Any]:
    report = diagnose_fts_database(
        ws, path, baseline_path=baseline_path, trusted=trusted
    )
    validate_fts_report(report)
    return report


def _fault_codes(report: dict[str, Any]) -> set[str]:
    return {fault["code"] for fault in report["faults"]}


def _scenario_healthy() -> dict[str, Any]:
    ws, baseline, trusted = create_fts_diagnosis_workspace()
    try:
        source_sha = _hash_regular(ws.source_path)
        report = _diag(ws, ws.source_path, baseline, trusted)
        target = write_fts_report(ws, "healthy", report)
        validate_fts_report(json.loads(target.read_text(encoding="utf-8")))
        serialized = json.dumps(report, sort_keys=True)
        checks: dict[str, bool] = {}
        checks["healthy"] = (
            report["health"] == "healthy"
            and report["healthy"] is True
            and report["fault_count"] == 0
            and all(value == "pass" for value in report["checks"].values())
        )
        db = report["database"]
        checks["rows_and_real_match_queries"] = (
            db["expected_index_rows"] == 66
            and db["observed_index_rows"] == 66
            and db["missing_index_rows"] == 0
            and db["stale_index_rows"] == 0
            and db["extra_index_rows"] == 0
            and db["duplicate_index_rows"] == 0
            and db["expected_query_count"] == 108
            and db["observed_query_count"] == 108
            and db["query_mismatch_count"] == 0
            and db["deleted_query_count"] == 7
            and db["deleted_recall_leak_count"] == 0
            and db["fts_integrity_check"] == "passed"
            and db["expected_index_digest"] == db["observed_index_digest"]
            and db["expected_query_digest"] == db["observed_query_digest"]
        )
        checks["logical_summary_healthy"] = (
            report["logical"]["health"] == "healthy"
            and report["logical"]["fault_count"] == 0
            and report["logical"]["baseline_digest"] is not None
        )
        checks["source_and_cleanup_protected"] = (
            _hash_regular(ws.source_path) == source_sha
            and db["source_sha256"] == source_sha
            and db["source_unchanged"] is True
            and not list(ws.work_root.glob(ISOLATED_PREFIX + "*"))
        )
        checks["report_redacted"] = (
            "owner-alpha" not in serialized
            and "activeitem" not in serialized
            and "scope0" not in serialized
            and "items_fts" not in serialized
            and "/" not in serialized
            and "SELECT" not in serialized
        )
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_business_and_drift() -> dict[str, Any]:
    ws, baseline, trusted = create_fts_diagnosis_workspace()
    checks: dict[str, bool] = {}
    try:
        source_sha = _hash_regular(ws.source_path)
        scope0 = mt.SCOPES[0]
        # Business logic error only: payload/version logic corrupted, FTS intact.
        logic_case = _create_case_copy(ws, "logic")
        _mutate_case(
            logic_case,
            "UPDATE items SET payload=? WHERE owner_id=? AND character_id=? AND item_id=1",
            ("tampered-payload", scope0[0], scope0[1]),
        )
        logic_report = _diag(ws, logic_case, baseline, trusted)
        checks["business_logic_isolated"] = (
            logic_report["health"] == "inconsistent"
            and _fault_codes(logic_report) == {"business_logic_error"}
            and logic_report["checks"]["logical_integrity"] == "fail"
            and logic_report["checks"]["index_rows"] == "pass"
            and logic_report["checks"]["match_queries"] == "pass"
            and logic_report["checks"]["fts_internal_integrity"] == "pass"
            and logic_report["logical"]["fault_count"] >= 1
        )

        # Missing row / deleted recall / stale / extra / duplicate / cross-scope.
        active = d17.build_logical_baseline(ws, deleted_every=7)
        scope0_token = d17._scope_token(scope0[0], scope0[1])
        # Missing row.
        missing_case = _create_case_copy(ws, "missing")
        _mutate_case(
            missing_case,
            "DELETE FROM items_fts WHERE rowid=(SELECT min(rowid) FROM items_fts)",
        )
        missing_report = _diag(ws, missing_case, baseline, trusted)
        checks["missing_row_drift"] = (
            _fault_codes(missing_report) == {"index_row_drift"}
            and missing_report["database"]["missing_index_rows"] == 1
            and missing_report["database"]["stale_index_rows"] == 0
            and missing_report["checks"]["index_rows"] == "fail"
            and missing_report["checks"]["fts_internal_integrity"] == "pass"
            and missing_report["logical"]["health"] == "healthy"
        )
        # Stale old word on an active item.
        stale_case = _create_case_copy(ws, "stale")
        conn = sqlite3.connect(str(stale_case), isolation_level=None)
        try:
            conn.execute(
                "DELETE FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            )
            conn.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) "
                "VALUES(?,?,?,?)",
                (scope0[0], scope0[1], 1, "staleoldword"),
            )
        finally:
            conn.close()
        stale_report = _diag(ws, stale_case, baseline, trusted)
        checks["stale_old_word"] = (
            _fault_codes(stale_report) == {"index_row_drift"}
            and stale_report["database"]["stale_index_rows"] == 1
            and stale_report["checks"]["match_queries"] == "fail"
            and stale_report["checks"]["fts_internal_integrity"] == "pass"
        )
        # Extra row outside model.
        extra_case = _create_case_copy(ws, "extra")
        conn = sqlite3.connect(str(extra_case), isolation_level=None)
        try:
            conn.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) "
                "VALUES(?,?,?,?)",
                (scope0[0], scope0[1], 999, "extratoken"),
            )
        finally:
            conn.close()
        extra_report = _diag(ws, extra_case, baseline, trusted)
        checks["extra_row"] = (
            _fault_codes(extra_report) == {"index_row_drift"}
            and extra_report["database"]["extra_index_rows"] == 1
        )
        # Duplicate row.
        duplicate_case = _create_case_copy(ws, "duplicate")
        conn = sqlite3.connect(str(duplicate_case), isolation_level=None)
        try:
            row = conn.execute(
                "SELECT owner_id,character_id,item_id,token_text FROM items_fts "
                "ORDER BY rowid LIMIT 1"
            ).fetchone()
            conn.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) "
                "VALUES(?,?,?,?)",
                row,
            )
        finally:
            conn.close()
        duplicate_report = _diag(ws, duplicate_case, baseline, trusted)
        checks["duplicate_row"] = (
            _fault_codes(duplicate_report) == {"index_row_drift"}
            and duplicate_report["database"]["duplicate_index_rows"] == 1
            and duplicate_report["checks"]["match_queries"] == "fail"
        )
        # Cross-scope row: correct scope fields/key but token from another scope.
        cross_case = _create_case_copy(ws, "cross-scope")
        conn = sqlite3.connect(str(cross_case), isolation_level=None)
        try:
            conn.execute(
                "DELETE FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            )
            wrong_token = mt._search_text(1, 1, mt._kind(1))
            conn.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) "
                "VALUES(?,?,?,?)",
                (scope0[0], scope0[1], 1, wrong_token),
            )
        finally:
            conn.close()
        cross_report = _diag(ws, cross_case, baseline, trusted)
        checks["cross_scope_token_drift"] = (
            _fault_codes(cross_report) == {"index_row_drift"}
            and cross_report["database"]["stale_index_rows"] == 1
            and cross_report["checks"]["match_queries"] == "fail"
            and cross_report["logical"]["health"] == "healthy"
        )
        # Deleted item still searchable (zero recall violation).
        deleted_case = _create_case_copy(ws, "deleted-recall")
        conn = sqlite3.connect(str(deleted_case), isolation_level=None)
        try:
            token = mt._search_text(0, 7, mt._kind(7))
            conn.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) "
                "VALUES(?,?,?,?)",
                (scope0[0], scope0[1], 7, token),
            )
        finally:
            conn.close()
        deleted_report = _diag(ws, deleted_case, baseline, trusted)
        checks["deleted_recall_zero_violation"] = (
            _fault_codes(deleted_report)
            == {"index_row_drift", "deleted_recall_leak"}
            and deleted_report["database"]["deleted_recall_leak_count"] == 2
            and deleted_report["checks"]["deleted_zero_recall"] == "fail"
            and deleted_report["checks"]["match_queries"] == "fail"
            and deleted_report["logical"]["health"] == "healthy"
        )
        checks["source_unchanged_after_drift_cases"] = (
            _hash_regular(ws.source_path) == source_sha
            and not list(ws.work_root.glob(ISOLATED_PREFIX + "*"))
        )
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_inverted_corruption() -> dict[str, Any]:
    ws, baseline, trusted = create_fts_diagnosis_workspace()
    checks: dict[str, bool] = {}
    try:
        source_sha = _hash_regular(ws.source_path)
        # Case 1: shadow segment blob corrupt; virtual table SELECT still returns
        # all 66 rows, while MATCH errors and integrity-check fails.
        corrupt_case = _create_case_copy(ws, "inverted-segment")
        conn = sqlite3.connect(str(corrupt_case), isolation_level=None)
        try:
            conn.execute(
                "UPDATE items_fts_data SET block=CAST(x'deadbeef' AS BLOB) "
                "WHERE id=(SELECT max(id) FROM items_fts_data)"
            )
        finally:
            conn.close()
        # Confirm ordinary SELECT virtual table still returns normal rows.
        select_conn = cd.connect_readonly(corrupt_case)
        try:
            select_count = select_conn.execute(
                "SELECT count(*) FROM items_fts"
            ).fetchone()[0]
        finally:
            select_conn.close()
        corrupt_report = _diag(ws, corrupt_case, baseline, trusted)
        db = corrupt_report["database"]
        checks["select_normal_match_and_integrity_fail"] = (
            select_count == 66
            and _fault_codes(corrupt_report) == {"inverted_index_integrity_failed"}
            and db["observed_index_rows"] == db["expected_index_rows"] == 66
            and db["observed_index_digest"] == db["expected_index_digest"]
            and db["observed_query_count"] == 0
            and db["query_error_count"] == db["expected_query_count"] == 108
            and db["fts_integrity_check"] == "failed"
            and corrupt_report["checks"]["index_rows"] == "pass"
            and corrupt_report["checks"]["match_queries"] == "fail"
            and corrupt_report["checks"]["fts_internal_integrity"] == "fail"
            and corrupt_report["logical"]["health"] == "healthy"
        )
        # Case 2: docsize shadow table damaged; SELECT and MATCH still look
        # normal, only internal integrity-check catches it (proves non-vacuous).
        docsize_case = _create_case_copy(ws, "inverted-docsize")
        _mutate_case(docsize_case, "DELETE FROM items_fts_docsize")
        docsize_report = _diag(ws, docsize_case, baseline, trusted)
        db2 = docsize_report["database"]
        checks["internal_check_catches_match_visible_corruption"] = (
            _fault_codes(docsize_report) == {"inverted_index_integrity_failed"}
            and db2["observed_index_rows"] == db2["expected_index_rows"] == 66
            and db2["observed_query_count"] == db2["expected_query_count"] == 108
            and db2["query_mismatch_count"] == 0
            and db2["query_error_count"] == 0
            and db2["fts_integrity_check"] == "failed"
            and docsize_report["checks"]["index_rows"] == "pass"
            and docsize_report["checks"]["match_queries"] == "pass"
            and docsize_report["checks"]["fts_internal_integrity"] == "fail"
        )
        checks["isolated_copy_cleanup_and_source_unchanged"] = (
            _hash_regular(ws.source_path) == source_sha
            and not list(ws.work_root.glob(ISOLATED_PREFIX + "*"))
        )
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_trust_source_safety() -> dict[str, Any]:
    ws, baseline, trusted = create_fts_diagnosis_workspace()
    other: lc.Workspace | None = None
    checks: dict[str, bool] = {}
    try:
        source_sha = _hash_regular(ws.source_path)
        # Outside workspace path rejected.
        other = lc.Workspace.create()
        mt.create_synthetic_source(other, item_count_per_scope=12, deleted_every=0, with_fts=False)
        outside = None
        try:
            outside = diagnose_fts_database(
                ws, other.source_path, baseline_path=baseline, trusted=trusted
            )
        except Exception:  # noqa: BLE001
            outside = None
        checks["outside_path_rejected"] = (
            outside is not None
            and validate_fts_report(outside) is None
            and outside["health"] == "rejected"
            and _fault_codes(outside) == {"unsafe_workspace_path"}
            and outside["checks"]["path_safety"] == "fail"
            and "outside" not in json.dumps(outside, sort_keys=True)
        )
        other_sha = _hash_regular(other.source_path)
        other.cleanup()
        other = None
        # Replace baseline with another valid recomputed baseline: external
        # trusted D17 digest/watermark must reject it.
        ws_alt, baseline_alt, trusted_alt = create_fts_diagnosis_workspace()
        try:
            alt_path, _, _ = d17.create_trusted_logical_baseline(
                ws_alt, name="alternative", trusted_revisions={(
                    mt.SCOPES[0][0], mt.SCOPES[0][1], 1
                ): 2}
            )
            alt_bytes = alt_path.read_bytes()
            baseline_alt.write_bytes(alt_bytes)
            replaced = _diag(ws_alt, ws_alt.source_path, baseline_alt, trusted_alt)
            checks["baseline_replacement_rejected"] = (
                replaced["health"] == "rejected"
                and _fault_codes(replaced) == {"logical_baseline_rejected"}
                and replaced["checks"]["logical_baseline"] == "fail"
                and replaced["checks"]["logical_integrity"] == "not_run"
                and replaced["logical"]["health"] == "rejected"
            )
        finally:
            ws_alt.cleanup()
        # Invalid FTS expectation rejected without running FTS checks.
        bad_trust = copy.deepcopy(trusted)
        bad_trust["fts_expected"]["expected_index_count"] = -1
        bad = _diag(ws, ws.source_path, baseline, bad_trust)
        checks["invalid_expectation_rejected"] = (
            bad["health"] == "rejected"
            and _fault_codes(bad) == {"fts_expectation_invalid"}
            and bad["checks"]["fts_table"] == "not_run"
            and bad["checks"]["fts5_capability"] == "not_run"
            and bad["healthy"] is False
        )
        # Malformed FTS row type (float item_id in shadow content) rejected.
        malformed_case = _create_case_copy(ws, "malformed")
        _mutate_case(
            malformed_case,
            "UPDATE items_fts_content SET c2=1.5 WHERE id=(SELECT min(id) FROM items_fts_content)",
        )
        malformed = _diag(ws, malformed_case, baseline, trusted)
        checks["malformed_observation_rejected"] = (
            malformed["health"] == "rejected"
            and _fault_codes(malformed) == {"malformed_observation"}
            and malformed["checks"]["fts_table"] == "pass"
            and malformed["healthy"] is False
            and malformed["database"]["observed_index_rows"] is None
        )
        # Direct WAL/sidecar source rejected by D18 (D15/D17 boundary preserved).
        wal_case = _create_case_copy(ws, "wal-source")
        wal_conn = sqlite3.connect(str(wal_case), isolation_level=None)
        try:
            wal_conn.execute("PRAGMA journal_mode=WAL")
            wal_conn.execute("PRAGMA wal_autocheckpoint=0")
            wal_conn.execute("CREATE TABLE _d18_wal_marker(x INTEGER)")
            wal_conn.execute("DROP TABLE _d18_wal_marker")
            wal_report = _diag(ws, wal_case, baseline, trusted)
        finally:
            wal_conn.close()
        checks["direct_wal_sidecar_rejected"] = (
            wal_report["health"] == "rejected"
            and _fault_codes(wal_report) == {"unsupported_sidecar"}
            and wal_report["checks"]["path_safety"] == "pass"
            and wal_report["checks"]["logical_baseline"] == "not_run"
        )
        # Simulated missing FTS5 capability must be explicit, never passed.
        original_capability = _fts5_available
        try:
            globals()["_fts5_available"] = lambda: False
            unsupported = _diag(ws, ws.source_path, baseline, trusted)
        finally:
            globals()["_fts5_available"] = original_capability
        checks["missing_fts5_not_passed"] = (
            unsupported["health"] == "unsupported"
            and unsupported["healthy"] is False
            and _fault_codes(unsupported) == {"fts5_unavailable"}
            and unsupported["database"]["fts5_available"] is False
            and unsupported["checks"]["fts5_capability"] == "fail"
            and unsupported["checks"]["index_rows"] == "not_run"
            and unsupported["checks"]["match_queries"] == "not_run"
            and unsupported["checks"]["deleted_zero_recall"] == "not_run"
            and unsupported["checks"]["fts_internal_integrity"] == "not_run"
            and unsupported["database"]["fts_integrity_check"] == "not_run"
        )
        # Report writer overwrite/failure protection.
        healthy = _diag(ws, ws.source_path, baseline, trusted)
        target = write_fts_report(ws, "existing-result", healthy)
        existing_bytes = target.read_bytes()
        overwrite_rejected = False
        try:
            write_fts_report(ws, "existing-result", healthy)
        except FtsSafetyError:
            overwrite_rejected = True
        checks["existing_report_protected"] = (
            overwrite_rejected and target.read_bytes() == existing_bytes
        )

        def fail_after_stage(stage: str) -> None:
            if stage == "after_staging":
                raise FtsSafetyError("injected staging failure")

        def fail_after_publish(stage: str) -> None:
            if stage == "after_publish":
                raise FtsSafetyError("injected publish failure")

        failed_stage = False
        try:
            write_fts_report(
                ws, "fail-stage", healthy, fault_hook=fail_after_stage
            )
        except FtsSafetyError:
            failed_stage = True
        failed_pub = False
        try:
            write_fts_report(
                ws, "fail-publish", healthy, fault_hook=fail_after_publish
            )
        except FtsSafetyError:
            failed_pub = True
        checks["failed_writes_cleaned"] = (
            failed_stage
            and failed_pub
            and not os.path.lexists(ws.work_root / "fts-report-fail-stage.json")
            and not os.path.lexists(ws.work_root / "fts-report-fail-publish.json")
            and not any(
                entry.name.startswith(REPORT_STAGING_PREFIX)
                for entry in ws.work_root.iterdir()
            )
            and target.read_bytes() == existing_bytes
        )
        checks["source_and_isolated_clean"] = (
            _hash_regular(ws.source_path) == source_sha
            and not list(ws.work_root.glob(ISOLATED_PREFIX + "*"))
        )
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        if other is not None:
            other.cleanup()
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_mixed_unicode_scope_isolation() -> dict[str, Any]:
    ws = lc.Workspace.create()
    try:
        if not _fts5_available():
            return {
                "passed": False,
                "checks": {"fts5_capability": False},
            }
        mt.create_synthetic_source(
            ws, item_count_per_scope=5, deleted_every=0, with_fts=True
        )
        canonical_sha = _hash_regular(ws.source_path)
        valid_case = _create_mixed_case(ws, "mixed-valid")
        valid_case_sha = _hash_regular(valid_case)
        valid = diagnose_mixed_unicode_scope_matches(ws, valid_case)
        validate_mixed_match_report(valid)
        serialized = json.dumps(valid, ensure_ascii=False, sort_keys=True)
        redacted = (
            "/" not in serialized
            and "\\" not in serialized
            and "SELECT" not in serialized
            and "owner-alpha" not in serialized
            and "char-alpha" not in serialized
            and "记忆" not in serialized
            and "花园" not in serialized
            and "你好" not in serialized
            and "孤岛词" not in serialized
            and "hello" not in serialized
            and "café" not in serialized
            and "cafe" not in serialized
            and "naïve" not in serialized
            and str(ws.root) not in serialized
        )
        checks: dict[str, bool] = {}
        checks["valid_fixed_corpus_expected_sets"] = bool(
            valid["health"] == "healthy"
            and valid["healthy"] is True
            and all(valid["checks"].values())
            and valid["database"]["query_count"] == len(MIXED_QUERY_SPECS)
            and valid["database"]["observed_query_count"] == len(MIXED_QUERY_SPECS)
            and valid["database"]["query_error_count"] == 0
            and valid["database"]["query_mismatch_count"] == 0
            and valid["database"]["duplicate_result_count"] == 0
            and valid["database"]["scope_filter_violation_count"] == 0
            and valid["database"]["zero_query_count"] == 6
            and valid["database"]["zero_observed_count"] == 6
            and valid["database"]["zero_leak_count"] == 0
            and valid["database"]["expected_rows_total"]
            == valid["database"]["observed_rows_total"]
        )
        checks["handwritten_feature_categories_covered"] = bool(
            len(MIXED_QUERY_SPECS) == 40
            and all(
                valid["checks"][key]
                for key in (
                    "chinese_whole_and_substring",
                    "punctuation_and_separators",
                    "phrase_and_prefix",
                    "case_and_diacritics",
                    "scope_isolation",
                    "zero_recall",
                    "result_multiset_match",
                )
            )
        )

        def mutated_case(name: str, sql: str, params: tuple[Any, ...] = ()) -> Path:
            path = _create_mixed_case(ws, name)
            conn = sqlite3.connect(str(path), isolation_level=None)
            try:
                conn.execute("PRAGMA foreign_keys=ON")
                conn.execute(sql, params)
            finally:
                conn.close()
            sidecars, state = h._guard_sidecars(path)
            if state != "ok" or any(v is not None for v in sidecars.values()):
                raise FtsSafetyError("mutated mixed case has sidecar")
            return path

        s0_owner, s0_char = mt.SCOPES[0]
        s1_owner, s1_char = mt.SCOPES[1]
        # Same-count wrong ID counterexample: 记忆花园 S0 returns id4 instead of id1.
        same_count_case = _create_mixed_case(ws, "mixed-samecount")
        conn = sqlite3.connect(str(same_count_case), isolation_level=None)
        try:
            conn.execute(
                "UPDATE items_fts SET token_text='其他' WHERE owner_id=? AND character_id=? AND item_id=1",
                (s0_owner, s0_char),
            )
            conn.execute(
                "UPDATE items_fts SET token_text='记忆花园' WHERE owner_id=? AND character_id=? AND item_id=4",
                (s0_owner, s0_char),
            )
        finally:
            conn.close()
        same_count_report = diagnose_mixed_unicode_scope_matches(
            ws, same_count_case
        )
        validate_mixed_match_report(same_count_report)
        checks["same_count_wrong_id_detected"] = bool(
            same_count_report["health"] == "inconsistent"
            and same_count_report["database"]["same_count_mismatch_count"] >= 1
            and same_count_report["database"]["query_mismatch_count"] >= 1
            and same_count_report["checks"]["result_multiset_match"] is False
        )
        # Wrong-scope token moved row (S1 id3 moved to S0 scope).
        wrong_scope_case = _create_mixed_case(ws, "mixed-wrongscope")
        conn = sqlite3.connect(str(wrong_scope_case), isolation_level=None)
        try:
            conn.execute(
                "UPDATE items_fts SET owner_id=?, character_id=? WHERE owner_id=? AND character_id=? AND item_id=3",
                (s0_owner, s0_char, s1_owner, s1_char),
            )
        finally:
            conn.close()
        wrong_scope_report = diagnose_mixed_unicode_scope_matches(
            ws, wrong_scope_case
        )
        validate_mixed_match_report(wrong_scope_report)
        checks["wrong_scope_row_detected"] = bool(
            wrong_scope_report["health"] == "inconsistent"
            and wrong_scope_report["database"]["query_mismatch_count"] >= 2
            and wrong_scope_report["database"]["zero_leak_count"] >= 1
            and wrong_scope_report["checks"]["scope_isolation"] is False
            and wrong_scope_report["checks"]["zero_recall"] is False
        )
        # Deleted residual counterexample: S0 deleted item 3 left in FTS.
        deleted_case = mutated_case(
            "mixed-deleted",
            "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) VALUES(?,?,?,?)",
            (s0_owner, s0_char, 3, "孤岛词"),
        )
        deleted_report = diagnose_mixed_unicode_scope_matches(
            ws, deleted_case
        )
        validate_mixed_match_report(deleted_report)
        checks["deleted_residual_detected"] = bool(
            deleted_report["health"] == "inconsistent"
            and deleted_report["database"]["zero_leak_count"] >= 1
            and deleted_report["checks"]["zero_recall"] is False
        )
        # Duplicate result counterexample.
        duplicate_case = mutated_case(
            "mixed-duplicate",
            "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) "
            "SELECT owner_id,character_id,item_id,token_text FROM items_fts "
            "WHERE owner_id=? AND character_id=? AND item_id=1",
            (s0_owner, s0_char),
        )
        duplicate_report = diagnose_mixed_unicode_scope_matches(
            ws, duplicate_case
        )
        validate_mixed_match_report(duplicate_report)
        checks["duplicate_result_detected"] = bool(
            duplicate_report["health"] == "inconsistent"
            and duplicate_report["database"]["duplicate_result_count"] >= 1
            and duplicate_report["checks"]["result_multiset_match"] is False
        )
        # Query failure counterexample: shadow corruption -> MATCH errors,
        # must not be counted as zero hits and must not pass.
        failed_case = mutated_case(
            "mixed-error",
            "UPDATE items_fts_data SET block=CAST(x'deadbeef' AS BLOB) "
            "WHERE id=(SELECT max(id) FROM items_fts_data)",
        )
        failed_report = diagnose_mixed_unicode_scope_matches(ws, failed_case)
        validate_mixed_match_report(failed_report)
        checks["query_failure_not_zero_hit"] = bool(
            failed_report["health"] == "inconsistent"
            and failed_report["healthy"] is False
            and failed_report["database"]["query_error_count"] > 0
            and failed_report["database"]["observed_query_count"]
            < failed_report["database"]["query_count"]
            and failed_report["database"]["zero_leak_count"] == 0
            and failed_report["checks"]["zero_recall"] is False
            and failed_report["checks"]["all_queries_executed"] is False
            and failed_report["checks"]["result_multiset_match"] is False
        )
        # Missing FTS5 capability is explicitly unsupported and never passed.
        original_capability = _fts5_available
        try:
            globals()["_fts5_available"] = lambda: False
            unsupported = diagnose_mixed_unicode_scope_matches(ws, valid_case)
        finally:
            globals()["_fts5_available"] = original_capability
        validate_mixed_match_report(unsupported)
        checks["missing_fts5_not_passed"] = bool(
            unsupported["health"] == "unsupported"
            and unsupported["healthy"] is False
            and unsupported["checks"]["fts5_capability"] is False
            and unsupported["checks"]["all_queries_executed"] is False
            and unsupported["database"]["fts5_available"] is False
            and unsupported["database"]["query_count"] is None
        )
        checks["source_and_readonly_protected"] = bool(
            _hash_regular(ws.source_path) == canonical_sha
            and _hash_regular(valid_case) == valid_case_sha
            and not list(ws.work_root.glob(ISOLATED_PREFIX + "*"))
        )
        checks["report_redacted_validated"] = bool(
            redacted and valid["redaction"]["raw_content_exported"] is False
        )
        return {
            "passed": all(checks.values()),
            "checks": checks,
            "diagnostic": valid,
        }
    finally:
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
        "limits": ["failed_run_is_not_an_fts_pass"],
    }


def run_fts_diagnostic_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    for name, func in (
        ("healthy_fts_consistency", _scenario_healthy),
        ("business_logic_and_index_drift", _scenario_business_and_drift),
        ("inverted_corruption_with_select_ok", _scenario_inverted_corruption),
        ("trust_source_and_capability_safety", _scenario_trust_source_safety),
        ("mixed_unicode61_scope_isolation", _scenario_mixed_unicode_scope_isolation),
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
        if all(
            scenarios.get(name, {}).get("passed") is True
            for name in SCENARIO_NAMES
        )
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
            code: copy.deepcopy(spec)
            for code, spec in sorted(FAULT_CATALOG.items())
        },
        "redaction_policy": REDACTION_POLICY,
        "cleanup": cleanup,
        "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "limits": [
            "synthetic_d07_d09_unicode61_model_only",
            "fts_integrity_check_only_on_isolated_copy_no_repair",
            "process_capability_absence_is_explicitly_unsupported",
            "reports_never_include_raw_rows_ids_paths_sql_or_errors",
        ],
    }


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_fts_diagnostic_drill.py",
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
            "D18 FTS5 内部完整性与真实 MATCH 查询一致性诊断：只读源库，"
            "integrity-check 仅运行于一次性隔离副本；无外部路径/命令参数，不修复。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D18 FTS5 一致性 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D18 专项单元测试"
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
                "test_fts_diagnostic_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_fts_diagnostic_drill()
    except Exception as exc:  # noqa: BLE001 - sanitized failure JSON
        report = _failure_report(exc)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
