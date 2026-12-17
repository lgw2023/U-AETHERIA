#!/usr/bin/env python3
"""D32 A 系列应用数据结构兼容性只读审计演练（仅合成库）。

仅用项目固定迁移 SQL 001..025 在工具自建临时合成 SQLite 库复现 v20..v25
纯 SQL 结构参考，并按 A94 固定提交的静态定义安全建模两个运行时部分索引
history_search_role/chat；不导入、不执行任何应用模块、不初始化业务服务、
不触碰真实数据。结构审计只读，严格不全局忽略索引；区分完整纯 SQL 基线、
匹配 A 运行时结构、部分/异常/缺失/额外/版本不符/未知结构，并校验真实
integrity_check/foreign_key_check 与保守的跨表业务关系。兼容性审计结果
不冒充产品激活；权威删除/撤权不可核实时永不激活、不原地升级。
"""
from __future__ import annotations

import argparse
import collections
import copy
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent

if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import migration_drill as md  # noqa: E402

RUNTIME_DIR = HERE / ".runtime"
MANIFEST_PATH = HERE / "app_schema_reference_manifest.json"
REFERENCE_MANIFEST_SHA256 = "457f9946a83cb31627b483030ddb20a255d02dcd4b7e44ac9eabee40b1479b35"
D02_MANIFEST_PATH = HERE / "migration_manifest.json"
MIGRATIONS_DIR = REPO_ROOT / "aetheria_m0" / "migrations"
A94_COMMIT = "ba770e6bdaa7450894c1a955e8fd58af5f41fa7e"
A94_STORE_VERSION = 25
REFERENCE_VERSIONS = (20, 21, 22, 23, 24, 25)
RUNTIME_VERSION = 25
REPORT_FORMAT = "u-aetheria.app-schema-audit-report-v1"
REPORT_VERSION = 1
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
WORKSPACE_PREFIX = "sch-"
WORKSPACE_MANIFEST_NAME = "schema-audit-workspace.json"
WORKSPACE_FORMAT = "u-aetheria.app-schema-audit-workspace-v1"
SQLITE_TIMEOUT_SECONDS = 0.5
SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")
_CONTROLLED_TOKEN = object()
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
REFERENCE_INDEX_NAMES = ("history_search_role", "history_search_chat")
SCENARIO_NAMES = (
    "schema_reference_pure_baseline_and_a94_runtime",
    "schema_structural_tamper_forged_version_and_readonly_failures",
    "v25_legal_state_local_control_business_relations_and_corruption",
)
SCENARIO_CHECKS = {
    "schema_reference_pure_baseline_and_a94_runtime": (
        "reference_manifest_and_a94_sources_verified",
        "v20_to_v25_pure_sql_references_match_fingerprints",
        "v25_pure_sql_baseline_not_runtime_initialized",
        "runtime_partial_indexes_exact_structure_and_fingerprint",
        "runtime_index_descriptor_fields_verified",
        "reuse_reference_is_deterministic_and_readonly",
        "cleanup_ok",
    ),
    "schema_structural_tamper_forged_version_and_readonly_failures": (
        "runtime_partial_missing_and_abnormal_indexes_classified",
        "extra_and_missing_objects_and_columns_classified",
        "column_order_definition_and_trigger_changes_classified",
        "forged_and_unknown_user_version_classified",
        "real_integrity_and_foreign_key_checks_fail_closed",
        "failed_audits_preserve_source_and_existing_results",
        "legacy_entrypoints_and_manifest_unchanged",
        "cleanup_ok",
    ),
    "v25_legal_state_local_control_business_relations_and_corruption": (
        "v25_nonempty_legal_state_passes_all_checks",
        "local_control_completed_silent_shape_not_rejected",
        "memory_tombstone_revocation_and_proactive_relations_pass",
        "relational_audit_generalizes_beyond_fixed_rows",
        "proactive_receipt_pruning_and_event_consistency",
        "cross_scope_memory_and_source_corruptions_detected",
        "terminal_queue_and_local_control_dependency_corruptions_detected",
        "audit_failures_do_not_change_source_or_existing_results",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "schema_reference_pure_baseline_and_a94_runtime": (
        "reference_versions_verified",
        "manifest_hash_checks",
        "a94_source_hashes_verified",
        "pure_sql_fingerprints_verified",
        "runtime_indexes_expected",
        "runtime_indexes_exact",
        "runtime_descriptor_fields_verified",
        "pure_baseline_not_runtime_initialized",
        "runtime_reports_complete",
        "deterministic_reuse_checks",
    ),
    "schema_structural_tamper_forged_version_and_readonly_failures": (
        "structural_variants_audited",
        "runtime_partial_detected",
        "runtime_abnormal_detected",
        "schema_missing_detected",
        "schema_extra_detected",
        "schema_mismatch_detected",
        "version_mismatch_detected",
        "unknown_version_detected",
        "unknown_schema_detected",
        "foreign_key_violation_detected",
        "integrity_failure_detected",
        "protected_sources_unchanged",
        "legacy_checks_passed",
    ),
    "v25_legal_state_local_control_business_relations_and_corruption": (
        "legal_state_reports_ok",
        "local_control_silent_accepted",
        "tombstone_revocation_proactive_checks",
        "business_relation_checks_passed",
        "generalized_extra_rows_checks",
        "pruned_followup_receipts_accepted",
        "pruned_followup_receipt_details_preserved",
        "mismatched_followup_event_variants_detected",
        "cross_scope_corruption_variants_detected",
        "termination_corruption_variants_detected",
        "corruption_variants_detected",
        "source_preservation_checks",
    ),
}
FIXED_LIMITS = [
    "synthetic_local_fixed_migration_sql_only_no_app_import_or_runtime_execution",
    "schema_compatibility_evidence_is_not_product_activation_or_in_place_upgrade",
    "business_rules_are_conservative_relational_invariants_not_a_line_policy_engine",
    "no_external_authority_no_real_data_no_attachment_to_runtime_or_production_sla",
]


class AppSchemaAuditError(Exception):
    """D32 错误基类；对外只暴露固定脱敏消息，不携带原始内容或路径。"""


class ManifestError(AppSchemaAuditError):
    pass


class SafetyBoundaryError(AppSchemaAuditError):
    pass


class CliUsageError(AppSchemaAuditError):
    pass


def _expect(condition: Any, message: str) -> None:
    if condition is not True:
        raise AppSchemaAuditError(message)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _new_scenario(name: str) -> tuple[dict[str, bool], dict[str, int]]:
    return (
        {key: False for key in SCENARIO_CHECKS[name]},
        {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    )


class Workspace:
    """D32 隔离合成工作区，只清理本轮自建目录。"""

    def __init__(self, root: Path, manifest: dict[str, Any]):
        self.root = root
        self.manifest = manifest
        self.workspace_id = manifest["workspace_id"]
        self.nonce = manifest["nonce"]

    @property
    def manifest_path(self) -> Path:
        return self.root / WORKSPACE_MANIFEST_NAME

    @property
    def db_root(self) -> Path:
        return self.root / "dbs"

    @property
    def work_root(self) -> Path:
        return self.root / "work"

    @classmethod
    def create(cls) -> "Workspace":
        root, manifest = _create_workspace()
        return cls(root, manifest)

    @classmethod
    def open(cls, root: Path | str) -> "Workspace":
        real, manifest = _open_workspace(root)
        return cls(real, manifest)

    def cleanup(self) -> None:
        if not os.path.lexists(self.root):
            _prune_runtime_root()
            return
        opened = Workspace.open(self.root)
        if opened.workspace_id != self.workspace_id or opened.nonce != self.nonce:
            raise SafetyBoundaryError("workspace identity changed")
        for sub in (opened.work_root, opened.db_root):
            st = os.lstat(sub)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                raise SafetyBoundaryError("workspace subdirectory unsafe")
        # 只清理本轮自建且身份未变的工作区；不触碰其他工作区/外部条目。
        shutil.rmtree(opened.root)
        _prune_runtime_root()


def _prune_runtime_root() -> None:
    try:
        RUNTIME_DIR.rmdir()
    except OSError:
        pass


def _create_workspace() -> tuple[Path, dict[str, Any]]:
    if RUNTIME_DIR.is_symlink():
        raise SafetyBoundaryError("runtime directory unsafe")
    RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
    if not RUNTIME_DIR.is_dir():
        raise SafetyBoundaryError("runtime directory unsafe")
    import tempfile
    import uuid
    import secrets
    import datetime as _dt
    root = Path(tempfile.mkdtemp(prefix=WORKSPACE_PREFIX, dir=str(RUNTIME_DIR)))
    try:
        os.chmod(root, 0o700)
        for sub in ("dbs", "work"):
            (root / sub).mkdir(mode=0o700)
        manifest = {
            "format": WORKSPACE_FORMAT,
            "format_version": 1,
            "synthetic_only": True,
            "workspace_id": uuid.uuid4().hex,
            "nonce": secrets.token_hex(16),
            "created_at": _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        target = root / WORKSPACE_MANIFEST_NAME
        data = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        return root, manifest
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise


def _open_workspace(root: Path | str) -> tuple[Path, dict[str, Any]]:
    try:
        runtime = Path(os.path.abspath(str(RUNTIME_DIR)))
        candidate = Path(os.path.abspath(str(root)))
        if os.path.islink(runtime) or not stat.S_ISDIR(os.lstat(runtime).st_mode):
            raise SafetyBoundaryError("runtime directory unsafe")
        if candidate.parent != runtime:
            raise SafetyBoundaryError("workspace outside managed runtime")
        if not candidate.name.startswith(WORKSPACE_PREFIX):
            raise SafetyBoundaryError("workspace prefix mismatch")
        st = os.lstat(candidate)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise SafetyBoundaryError("workspace unsafe")
        real = candidate
        manifest_path = real / WORKSPACE_MANIFEST_NAME
        mst = os.lstat(manifest_path)
        if stat.S_ISLNK(mst.st_mode) or not stat.S_ISREG(mst.st_mode) or mst.st_nlink != 1:
            raise SafetyBoundaryError("workspace manifest unsafe")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except SafetyBoundaryError:
        raise
    except Exception as exc:
        raise SafetyBoundaryError("workspace manifest invalid") from exc
    if not isinstance(manifest, dict) or set(manifest) != {
        "format", "format_version", "synthetic_only", "workspace_id", "nonce", "created_at"
    }:
        raise SafetyBoundaryError("workspace manifest fields invalid")
    if (
        manifest.get("format") != WORKSPACE_FORMAT
        or manifest.get("format_version") != 1
        or manifest.get("synthetic_only") is not True
        or not isinstance(manifest.get("workspace_id"), str)
        or not isinstance(manifest.get("nonce"), str)
    ):
        raise SafetyBoundaryError("workspace manifest values invalid")
    for sub in ("dbs", "work"):
        p = real / sub
        pst = os.lstat(p)
        if stat.S_ISLNK(pst.st_mode) or not stat.S_ISDIR(pst.st_mode):
            raise SafetyBoundaryError("workspace subdirectory unsafe")
    return real, manifest


def _reopen_owned_workspace(ws: Workspace) -> Workspace:
    if not isinstance(ws, Workspace):
        raise SafetyBoundaryError("controlled workspace required")
    opened = Workspace.open(ws.root)
    if opened.workspace_id != ws.workspace_id or opened.nonce != ws.nonce:
        raise SafetyBoundaryError("workspace identity changed")
    return opened


def _guard_workspace_file(
    ws: Workspace,
    path: Path | str,
    what: str,
    *,
    require_exists: bool = False,
) -> Path:
    opened = _reopen_owned_workspace(ws)
    try:
        raw = Path(path)
        candidate = Path(os.path.abspath(str(raw)))
        if raw.name != candidate.name or candidate.name in ("", ".", ".."):
            raise SafetyBoundaryError(f"{what} path unsafe")
        parent = candidate.parent
        if parent not in (opened.db_root, opened.work_root):
            raise SafetyBoundaryError(f"{what} outside workspace directory")
        pst = os.lstat(parent)
        if stat.S_ISLNK(pst.st_mode) or not stat.S_ISDIR(pst.st_mode):
            raise SafetyBoundaryError(f"{what} parent unsafe")
        for base in (Path(os.path.abspath(str(RUNTIME_DIR))), opened.root, opened.db_root, opened.work_root):
            bst = os.lstat(base)
            if stat.S_ISLNK(bst.st_mode) or not stat.S_ISDIR(bst.st_mode):
                raise SafetyBoundaryError(f"{what} parent path unsafe")
        if os.path.lexists(candidate):
            st = os.lstat(candidate)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise SafetyBoundaryError(f"{what} not regular file")
            if st.st_nlink != 1:
                raise SafetyBoundaryError(f"{what} must be single-link regular file")
        elif require_exists:
            raise SafetyBoundaryError(f"{what} missing")
        return candidate
    except SafetyBoundaryError:
        raise
    except Exception as exc:
        raise SafetyBoundaryError(f"{what} unsafe") from exc

def _normalize_predicate(text: str) -> str:
    value = text.strip().rstrip(";").strip()
    while value.startswith("(") and value.endswith(")"):
        depth = 0
        balanced = True
        for idx, ch in enumerate(value):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and idx != len(value) - 1:
                    balanced = False
                    break
        if not balanced or depth != 0:
            break
        value = value[1:-1].strip()
    value = re.sub(r"\s+", " ", value).lower()
    for ch in ('"', "`", "[", "]"):
        value = value.replace(ch, "")
    return value.strip()


_IDENT = r'(?:[A-Za-z_][A-Za-z0-9_]*|"[^"]+"|`[^`]+`|\[[^\]]+\])'


def _unquote_ident(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and (
        (value[0] == '"' and value[-1] == '"')
        or (value[0] == "`" and value[-1] == "`")
        or (value[0] == "[" and value[-1] == "]")
    ):
        return value[1:-1]
    return value


def _parse_index_sql(sql: str) -> dict[str, Any] | None:
    if type(sql) is not str:
        return None
    match = re.match(
        r"^\s*CREATE\s+(?P<unique>UNIQUE\s+)?INDEX\s+"
        r"(?:IF\s+NOT\s+EXISTS\s+)?"
        rf"(?P<name>{_IDENT})\s+ON\s+"
        rf"(?P<table>{_IDENT})\s*"
        r"\((?P<cols>[^)]*)\)"
        r"(?P<tail>.*)$",
        sql,
        re.IGNORECASE | re.DOTALL,
    )
    if match is None:
        return None
    cols: list[str] = []
    for part in match.group("cols").split(","):
        ident = re.match(
            rf"^\s*({_IDENT})\s*(?:(?:COLLATE\s+{_IDENT})?\s*(?:ASC|DESC)?)?\s*$",
            part,
            re.I,
        )
        if ident is None:
            return None
        cols.append(_unquote_ident(ident.group(1)))
    tail = match.group("tail").strip()
    where = None
    if tail:
        wm = re.match(r"^WHERE\s+(.+)$", tail, re.IGNORECASE | re.DOTALL)
        if wm is None:
            return None
        where = _normalize_predicate(wm.group(1))
    return {
        "name": _unquote_ident(match.group("name")),
        "table": _unquote_ident(match.group("table")),
        "columns": cols,
        "unique": match.group("unique") is not None,
        "partial": where is not None,
        "where": where,
    }


def _validate_manifest_object(obj: Any) -> dict[str, Any]:
    if type(obj) is not dict or set(obj) != {
        "format", "format_version", "synthetic_only", "a94_commit",
        "a94_store_version", "migration_manifest", "source_files", "runtime_indexes",
    }:
        raise ManifestError("reference manifest fields invalid")
    if (
        obj["format"] != "u-aetheria.app-schema-reference-manifest-v1"
        or obj["format_version"] != 1
        or obj["synthetic_only"] is not True
        or type(obj["a94_commit"]) is not str
        or COMMIT_RE.fullmatch(obj["a94_commit"]) is None
        or obj["a94_commit"] != A94_COMMIT
        or type(obj["a94_store_version"]) is not int
        or obj["a94_store_version"] != A94_STORE_VERSION
    ):
        raise ManifestError("reference manifest header invalid")
    mm = obj["migration_manifest"]
    if (
        type(mm) is not dict
        or set(mm) != {"sha256", "target_version"}
        or type(mm["sha256"]) is not str
        or SHA256_RE.fullmatch(mm["sha256"]) is None
        or type(mm["target_version"]) is not int
        or mm["target_version"] != 25
    ):
        raise ManifestError("reference migration manifest pin invalid")
    files = obj["source_files"]
    expected_files = {
        "aetheria_m0/store.py",
        "aetheria_m0/history_search.py",
    } | {f"aetheria_m0/migrations/{n:03d}.sql" for n in range(1, 26)}
    if type(files) is not dict or set(files) != expected_files:
        raise ManifestError("reference source file list invalid")
    for rel, sha in files.items():
        if type(rel) is not str or type(sha) is not str or SHA256_RE.fullmatch(sha) is None:
            raise ManifestError("reference source file hash invalid")
    defs = obj["runtime_indexes"]
    if type(defs) is not list or len(defs) != len(REFERENCE_INDEX_NAMES):
        raise ManifestError("runtime index definitions invalid")
    names = []
    for item in defs:
        if type(item) is not dict or set(item) != {
            "name", "table", "columns", "unique", "partial", "where", "create_sql"
        }:
            raise ManifestError("runtime index definition fields invalid")
        if (
            type(item["name"]) is not str
            or item["name"] not in REFERENCE_INDEX_NAMES
            or type(item["table"]) is not str
            or item["table"] != "experience_sources"
            or type(item["columns"]) is not list
            or not item["columns"]
            or not all(type(c) is str and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", c) for c in item["columns"])
            or item["unique"] is not False
            or item["partial"] is not True
            or type(item["where"]) is not str
            or type(item["create_sql"]) is not str
        ):
            raise ManifestError("runtime index definition values invalid")
        parsed = _parse_index_sql(item["create_sql"])
        if (
            parsed is None
            or parsed["name"] != item["name"]
            or parsed["table"] != item["table"]
            or parsed["columns"] != item["columns"]
            or parsed["unique"] is not False
            or parsed["partial"] is not True
            or parsed["where"] != _normalize_predicate(item["where"])
        ):
            raise ManifestError("runtime index static sql mismatch")
        names.append(item["name"])
    if tuple(names) != REFERENCE_INDEX_NAMES:
        raise ManifestError("runtime index order or names invalid")
    return obj


def _parse_manifest_bytes(data: bytes, expected_sha256: str) -> dict[str, Any]:
    if type(data) is not bytes or type(expected_sha256) is not str or SHA256_RE.fullmatch(expected_sha256) is None:
        raise ManifestError("reference manifest digest invalid")
    if _sha256_bytes(data) != expected_sha256:
        raise ManifestError("reference manifest digest mismatch")
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManifestError("reference manifest unreadable") from exc
    return _validate_manifest_object(obj)


def load_reference_manifest(
    manifest_path: Path | str = MANIFEST_PATH,
    *,
    expected_sha256: str = REFERENCE_MANIFEST_SHA256,
) -> dict[str, Any]:
    try:
        data = Path(manifest_path).read_bytes()
    except OSError as exc:
        raise ManifestError("reference manifest missing") from exc
    return _parse_manifest_bytes(data, expected_sha256)


_MANIFEST_CACHE: dict[str, Any] | None = None


def _manifest() -> dict[str, Any]:
    global _MANIFEST_CACHE
    if _MANIFEST_CACHE is None:
        _MANIFEST_CACHE = load_reference_manifest()
    return _MANIFEST_CACHE


_A94_GIT_PATHS = (
    "aetheria_m0/store.py",
    "aetheria_m0/history_search.py",
    "aetheria_m0/migrations/025.sql",
)


def _git_show_bytes(rel_path: str) -> bytes | None:
    """仅静态读取仓库本地固定 A94 提交对象；禁止任意提交与网络惰性获取。"""
    if rel_path not in _A94_GIT_PATHS:
        return None
    env = dict(os.environ)
    env.update(
        {
            "GIT_NO_LAZY_FETCH": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_OPTIONAL_LOCKS": "0",
        }
    )
    try:
        proc = subprocess.run(
            [
                "git", "-C", str(REPO_ROOT),
                "-c", "protocol.allow=never",
                "-c", "protocol.file.allow=never",
                "-c", "protocol.http.allow=never",
                "-c", "protocol.https.allow=never",
                "-c", "protocol.ssh.allow=never",
                "-c", "protocol.git.allow=never",
                "show", f"{A94_COMMIT}:{rel_path}",
            ],
            capture_output=True,
            timeout=5.0,
            check=False,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def verify_reference(
    *,
    manifest_path: Path | str = MANIFEST_PATH,
    repo_root: Path | str = REPO_ROOT,
    check_git: bool = True,
) -> dict[str, Any]:
    """验证静态参考清单、迁移清单哈希与 A94 源码/当前工作树结构相关源无漂移。"""
    manifest = load_reference_manifest(manifest_path)
    root = Path(repo_root)
    issues: list[str] = []
    manifest_bytes = Path(manifest_path).read_bytes()
    if _sha256_bytes(manifest_bytes) != REFERENCE_MANIFEST_SHA256:
        issues.append("manifest_hash_drift")
    d02_manifest = root / "spikes" / "data-integrity" / "migration_manifest.json"
    try:
        d02_bytes = d02_manifest.read_bytes()
    except OSError:
        d02_bytes = b""
    if _sha256_bytes(d02_bytes) != manifest["migration_manifest"]["sha256"]:
        issues.append("migration_manifest_drift")
    migration_files = [f"aetheria_m0/migrations/{n:03d}.sql" for n in range(1, 26)]
    tree_drift = 0
    for rel in ["aetheria_m0/history_search.py", *migration_files]:
        expected = manifest["source_files"][rel]
        try:
            actual = cd.sha256_file(root / rel)
        except OSError:
            actual = ""
        if actual != expected:
            tree_drift += 1
    if tree_drift:
        issues.append("working_tree_schema_source_drift")
    store_path = root / "aetheria_m0" / "store.py"
    store_version = 0
    store_static_ok = False
    try:
        store_bytes = store_path.read_bytes()
        store_text = store_bytes.decode("utf-8")
        store_hash_differs = _sha256_bytes(store_bytes) != manifest["source_files"]["aetheria_m0/store.py"]
        m = re.search(r"^VERSION\s*=\s*(\d+)\s*$", store_text, re.MULTILINE)
        store_version = int(m.group(1)) if m else 0
        store_static_ok = (
            store_version == A94_STORE_VERSION
            and "from .history_search import prepare_indexes" in store_text
            and "prepare_indexes(self.db)" in store_text
            and 'with_name("migrations")' in store_text
        )
    except (OSError, UnicodeDecodeError):
        store_hash_differs = True
        store_static_ok = False
    if not store_static_ok:
        issues.append("working_tree_store_static_drift")
    git_checked = 0
    git_mismatch = 0
    if check_git:
        for rel in _A94_GIT_PATHS:
            data = _git_show_bytes(rel)
            git_checked += 1
            if data is None or _sha256_bytes(data) != manifest["source_files"][rel]:
                git_mismatch += 1
        if git_mismatch:
            issues.append("a94_git_source_drift")
    else:
        issues.append("a94_git_source_unverified")
    catalog_ok = False
    try:
        catalog = md.load_migration_catalog(
            root / "aetheria_m0" / "migrations",
            root / "spikes" / "data-integrity" / "migration_manifest.json",
        )
        catalog_ok = (
            catalog.target_version == 25
            and len(catalog.steps) == 25
            and all(
                step.sha256 == manifest["source_files"][f"aetheria_m0/migrations/{step.number:03d}.sql"]
                for step in catalog.steps
            )
        )
    except (OSError, ValueError, md.MigrationDrillError):
        catalog_ok = False
    if not catalog_ok:
        issues.append("migration_catalog_drift")
    return {
        "ok": not issues,
        "manifest_verified": True,
        "manifest_sha256_verified": True,
        "migration_manifest_hash_verified": "migration_manifest_drift" not in issues,
        "a94_store_version": store_version,
        "store_static_verified": store_static_ok,
        "store_working_tree_hash_differs_from_a94": store_hash_differs,
        "git_checked": git_checked,
        "git_verified": bool(check_git and git_mismatch == 0),
        "working_tree_schema_sources_verified": tree_drift == 0,
        "migration_catalog_verified": catalog_ok,
        "source_drift_detected": bool(issues),
        "issues": sorted(issues),
    }


def _describe_index(conn: sqlite3.Connection, name: str, table: str) -> dict[str, Any]:
    try:
        index_rows = conn.execute(f'PRAGMA index_list("{table}")').fetchall()
        row = next((r for r in index_rows if r[1] == name), None)
        if row is None:
            return {"name": name, "table": table, "error": True}
        info = conn.execute(f'PRAGMA index_xinfo("{name}")').fetchall()
        columns = []
        for r in info:
            if r[5] != 1:
                continue
            if r[2] is None:
                return {"name": name, "table": table, "error": True}
            columns.append({"name": r[2], "desc": int(r[3]), "coll": r[4]})
        sql_row = conn.execute(
            "SELECT tbl_name, coalesce(sql,'') FROM sqlite_schema "
            "WHERE type='index' AND name=?",
            (name,),
        ).fetchone()
        if sql_row is None:
            return {"name": name, "table": table, "error": True}
        raw_sql = sql_row[1]
        where = None
        wm = re.search(r"\bWHERE\b(.*)$", raw_sql, re.IGNORECASE | re.DOTALL)
        if wm is not None:
            where = _normalize_predicate(wm.group(1))
        parsed = _parse_index_sql(raw_sql)
        return {
            "name": name,
            "table": sql_row[0],
            "unique": bool(row[2]),
            "partial": bool(row[4]),
            "columns": columns,
            "where": where,
            "parsed_ok": parsed is not None,
            "stmt_where": _normalize_predicate(parsed["where"]) if parsed and parsed["where"] else None,
        }
    except sqlite3.Error:
        return {"name": name, "table": table, "error": True}


def _snapshot_schema(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT type, name, tbl_name, coalesce(sql, '') FROM sqlite_schema "
        "ORDER BY type, name, tbl_name"
    ).fetchall()
    objects: dict[tuple[str, str], dict[str, str]] = {}
    table_names: list[str] = []
    explicit_indexes: list[tuple[str, str]] = []
    for typ, name, tbl, sql in rows:
        objects[(typ, name)] = {"type": typ, "name": name, "table": tbl, "sql": sql}
        if typ == "table" and not name.startswith("sqlite_"):
            table_names.append(name)
        elif typ == "index" and sql:
            explicit_indexes.append((name, tbl))
    tables: dict[str, dict[str, Any]] = {}
    for table in sorted(table_names):
        quoted = table.replace('"', '""')
        col_rows = conn.execute(f'PRAGMA table_xinfo("{quoted}")').fetchall()
        cols = [
            [int(r[0]), str(r[1]), str(r[2]), int(r[3]), r[4], int(r[5]), int(r[6])]
            for r in col_rows
        ]
        tables[table] = {
            "sql": objects[("table", table)]["sql"],
            "columns": cols,
        }
    indexes: dict[str, dict[str, Any]] = {}
    for name, table in sorted(explicit_indexes):
        desc = _describe_index(conn, name, table)
        desc["sql"] = objects[("index", name)]["sql"] if ("index", name) in objects else ""
        indexes[name] = desc
    counts = collections.Counter(k[0] for k in objects)
    return {
        "fingerprint": md._schema_fingerprint(conn),
        "objects": objects,
        "tables": tables,
        "indexes": indexes,
        "counts": {
            "tables": counts["table"],
            "indexes": counts["index"],
            "triggers": counts["trigger"],
            "views": counts["view"],
            "user_tables": len(table_names),
            "explicit_indexes": len(explicit_indexes),
        },
    }


_REFERENCE_CACHE: dict[tuple[int, bool], dict[str, Any]] = {}
_CATALOG_CACHE: Any = None


def _catalog() -> Any:
    global _CATALOG_CACHE
    if _CATALOG_CACHE is None:
        _CATALOG_CACHE = md.load_migration_catalog()
    return _CATALOG_CACHE


def _build_reference_pair(version: int) -> dict[str, Any]:
    key = (version, False)
    if key in _REFERENCE_CACHE:
        return _REFERENCE_CACHE[key]
    if version not in REFERENCE_VERSIONS:
        raise AppSchemaAuditError("unsupported reference version")
    manifest = _manifest()
    conn = sqlite3.connect(":memory:", isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        for step in _catalog().steps[:version]:
            md._apply_single_step(conn, step)
        pure = _snapshot_schema(conn)
        runtime = None
        runtime_expected: dict[str, dict[str, Any]] = {}
        if version == RUNTIME_VERSION:
            for item in manifest["runtime_indexes"]:
                conn.execute(item["create_sql"])
            runtime = _snapshot_schema(conn)
            for item in manifest["runtime_indexes"]:
                desc = runtime["indexes"].get(item["name"])
                if desc is None or desc.get("error"):
                    raise AppSchemaAuditError("runtime index static modeling failed")
                if (
                    desc["table"] != item["table"]
                    or desc["unique"] is not item["unique"]
                    or desc["partial"] is not item["partial"]
                    or desc["where"] != _normalize_predicate(item["where"])
                    or [c["name"] for c in desc["columns"]] != item["columns"]
                ):
                    raise AppSchemaAuditError("runtime index descriptor mismatch")
                runtime_expected[item["name"]] = copy.deepcopy(desc)
        pair = {
            "version": version,
            "pure": pure,
            "runtime": runtime,
            "runtime_expected": runtime_expected,
            "runtime_definitions": copy.deepcopy(manifest["runtime_indexes"]) if version == RUNTIME_VERSION else [],
        }
    finally:
        conn.close()
    _REFERENCE_CACHE[key] = pair
    return pair


def build_schema_reference(version: int, *, runtime: bool = False) -> dict[str, Any]:
    """供 D32/D33 复用的只读结构参考（v20..v25 纯 SQL；v25 A 运行时）。"""
    if type(version) is not int or version not in REFERENCE_VERSIONS:
        raise AppSchemaAuditError("reference version invalid")
    if runtime and version != RUNTIME_VERSION:
        raise AppSchemaAuditError("runtime reference only for v25")
    pair = _build_reference_pair(version)
    if runtime:
        assert pair["runtime"] is not None
        snapshot = copy.deepcopy(pair["runtime"])
        snapshot["version"] = version
        snapshot["runtime"] = True
        snapshot["pure_fingerprint"] = pair["pure"]["fingerprint"]
        snapshot["runtime_expected"] = copy.deepcopy(pair["runtime_expected"])
        snapshot["runtime_definitions"] = copy.deepcopy(pair["runtime_definitions"])
        return snapshot
    snapshot = copy.deepcopy(pair["pure"])
    snapshot["version"] = version
    snapshot["runtime"] = False
    snapshot["runtime_definitions"] = copy.deepcopy(pair["runtime_definitions"]) if version == RUNTIME_VERSION else []
    return snapshot


BUSINESS_CHECKS: tuple[tuple[str, str], ...] = (
    (
        "owner_character_scope",
        """
        SELECT
          (SELECT count(*) FROM conversations c
             LEFT JOIN characters ch ON ch.id=c.character_id AND ch.owner_id=c.owner_id
             WHERE ch.id IS NULL)
        + (SELECT count(*) FROM actors a
             LEFT JOIN characters ch ON ch.id=a.character_id AND ch.owner_id=a.owner_id
             WHERE a.kind='character' AND ch.id IS NULL)
        """,
    ),
    (
        "experience_history_relation",
        """
        SELECT count(*) FROM experience_sources e
        LEFT JOIN conversation_history h
          ON h.seq=e.history_seq AND h.operation=e.operation
        WHERE h.seq IS NULL
           OR h.kind NOT IN ('user','assistant','tool_result')
           OR (h.kind IN ('user','assistant') AND e.message_id IS NULL)
           OR (h.kind='tool_result' AND e.message_id IS NOT NULL)
        """,
    ),
    (
        "experience_actor_scope",
        """
        SELECT count(*) FROM experience_sources e
        LEFT JOIN actors a ON a.id=e.actor_id AND a.owner_id=e.owner_id
        LEFT JOIN actors s ON s.id=e.subject_actor_id AND s.owner_id=e.owner_id
        WHERE a.id IS NULL
           OR (a.character_id IS NOT NULL AND a.character_id<>e.character_id)
           OR (e.subject_actor_id IS NOT NULL AND s.id IS NULL)
           OR (s.character_id IS NOT NULL AND s.character_id<>e.character_id)
        """,
    ),
    (
        "terminal_receipt_relation",
        """
        SELECT count(*) FROM conversation_history h
        WHERE h.kind='terminal' AND (
          h.state IS NULL
          OR h.state NOT IN ('completed','cancelled','failed','unknown')
          OR h.entry_key <> 'terminal:' || h.state
        )
        """,
    ),
    (
        "queue_terminal_local_control_relation",
        """
        SELECT
          (SELECT count(*) FROM queue q
             JOIN conversation_history h
               ON h.operation=q.operation AND h.kind='terminal')
        + (SELECT count(*) FROM queue q
             JOIN turns t ON t.operation=q.operation
             WHERE t.session='local-control'
                OR t.state IN ('completed','cancelled','failed','unknown'))
        """,
    ),
    (
        "turn_terminal_relation",
        """
        SELECT count(*) FROM turns t
        WHERE t.state IN ('completed','cancelled','failed','unknown')
          AND NOT EXISTS (
            SELECT 1 FROM conversation_history h
            WHERE h.operation=t.operation AND h.kind='terminal' AND h.state=t.state
          )
        """,
    ),
    (
        "memory_active_version",
        """
        SELECT count(*) FROM (
          SELECT m.owner_id,m.character_id,m.id
          FROM memory_items m
          LEFT JOIN memory_versions v
            ON v.memory_id=m.id AND v.owner_id=m.owner_id AND v.character_id=m.character_id
           AND v.status='active'
          GROUP BY m.owner_id,m.character_id,m.id
          HAVING count(v.memory_id) <> 1
        )
        """,
    ),
    (
        "memory_version_sequence",
        """
        SELECT count(*) FROM (
          SELECT m.owner_id,m.character_id,m.id
          FROM memory_items m
          LEFT JOIN memory_versions v
            ON v.memory_id=m.id AND v.owner_id=m.owner_id AND v.character_id=m.character_id
          GROUP BY m.owner_id,m.character_id,m.id
          HAVING count(v.memory_id)=0 OR min(v.version)<>1 OR max(v.version)<>count(v.memory_id)
        )
        """,
    ),
    (
        "memory_superseded_invalidation_relation",
        """
        SELECT
          (SELECT count(*) FROM memory_versions v
             WHERE v.status='historical' AND NOT EXISTS (
               SELECT 1 FROM memory_invalidations i
               WHERE i.owner_id=v.owner_id AND i.character_id=v.character_id
                 AND i.memory_id=v.memory_id AND i.version=v.version
                 AND i.reason='superseded'))
        + (SELECT count(*) FROM memory_versions v
             WHERE v.status='active' AND EXISTS (
               SELECT 1 FROM memory_invalidations i
               WHERE i.owner_id=v.owner_id AND i.character_id=v.character_id
                 AND i.memory_id=v.memory_id AND i.version=v.version
                 AND i.reason='superseded'))
        """,
    ),
    (
        "tombstone_review_relation",
        """
        SELECT count(*) FROM memory_tombstones t
        LEFT JOIN memory_reviews r
          ON r.id=t.review_id AND r.owner_id=t.owner_id AND r.character_id=t.character_id
        WHERE r.id IS NULL OR r.action<>'forget'
           OR r.memory_id IS NULL OR r.memory_id<>t.memory_id
        """,
    ),
    (
        "tombstone_invalidation_relation",
        """
        SELECT
          (SELECT count(*) FROM memory_tombstones t
             JOIN memory_versions v
               ON v.owner_id=t.owner_id AND v.character_id=t.character_id
              AND v.memory_id=t.memory_id
             WHERE NOT EXISTS (
               SELECT 1 FROM memory_invalidations i
               WHERE i.owner_id=t.owner_id AND i.character_id=t.character_id
                 AND i.memory_id=t.memory_id AND i.version=v.version
                 AND i.reason='forgotten'))
        + (SELECT count(*) FROM memory_invalidations i
             WHERE i.reason='forgotten' AND NOT EXISTS (
               SELECT 1 FROM memory_tombstones t
               WHERE t.owner_id=i.owner_id AND t.character_id=i.character_id
                 AND t.memory_id=i.memory_id))
        """,
    ),
    (
        "memory_evidence_source_relation",
        """
        SELECT count(*) FROM memory_evidence e
        LEFT JOIN experience_sources x
          ON x.source_event_id=e.source_event_id
         AND x.owner_id=e.owner_id AND x.character_id=e.character_id
        WHERE x.source_event_id IS NULL
        """,
    ),
    (
        "memory_source_link_relation",
        """
        SELECT count(*) FROM memory_source_links l
        LEFT JOIN memory_evidence e
          ON e.id=l.evidence_id AND e.owner_id=l.owner_id AND e.character_id=l.character_id
        LEFT JOIN memory_versions v
          ON v.memory_id=l.memory_id AND v.version=l.version
         AND v.owner_id=l.owner_id AND v.character_id=l.character_id
        WHERE e.id IS NULL OR v.memory_id IS NULL
        """,
    ),
    (
        "memory_suppressed_source_relation",
        """
        SELECT count(*) FROM memory_suppressed_sources s
        LEFT JOIN memory_tombstones t
          ON t.seq=s.tombstone_seq AND t.owner_id=s.owner_id AND t.character_id=s.character_id
        LEFT JOIN memory_evidence e
          ON e.id=s.evidence_id AND e.owner_id=s.owner_id AND e.character_id=s.character_id
        WHERE t.seq IS NULL OR e.id IS NULL
        """,
    ),
    (
        "memory_actor_scope",
        """
        SELECT
          (SELECT count(*) FROM memory_reviews r
             LEFT JOIN actors a ON a.id=r.created_by AND a.owner_id=r.owner_id
             WHERE a.id IS NULL
                OR (a.character_id IS NOT NULL AND a.character_id<>r.character_id))
        + (SELECT count(*) FROM memory_versions v
             LEFT JOIN actors a ON a.id=v.created_by AND a.owner_id=v.owner_id
             WHERE a.id IS NULL
                OR (a.character_id IS NOT NULL AND a.character_id<>v.character_id))
        """,
    ),
    (
        "proactive_settings_followup_relation",
        """
        SELECT
          (SELECT count(*) FROM proactive_settings s
             LEFT JOIN characters c ON c.id=s.character_id AND c.owner_id=s.owner_id
             WHERE c.id IS NULL OR (s.grant_id IS NOT NULL AND NOT EXISTS (
               SELECT 1 FROM perception_grants g
               WHERE g.permission_id=s.grant_id AND g.owner_id=s.owner_id)))
        + (SELECT count(*) FROM proactive_followups f
             LEFT JOIN conversations c
               ON c.id=f.conversation_id AND c.owner_id=f.owner_id AND c.character_id=f.character_id
             LEFT JOIN memory_versions v
               ON v.memory_id=f.memory_id AND v.version=f.memory_version
              AND v.owner_id=f.owner_id AND v.character_id=f.character_id
             WHERE c.id IS NULL OR v.memory_id IS NULL)
        """,
    ),
    (
        "local_auto_followup_relation",
        """
        SELECT
          (SELECT count(*) FROM local_auto_followup_plans p
             LEFT JOIN conversations c
               ON c.id=p.conversation_id AND c.owner_id=p.owner_id AND c.character_id=p.character_id
             WHERE c.id IS NULL)
        + (SELECT count(*) FROM local_auto_followup_items i
             LEFT JOIN local_auto_followup_plans p
               ON p.owner_id=i.owner_id AND p.character_id=i.character_id AND p.plan_key=i.plan_key
             LEFT JOIN memory_versions v
               ON v.memory_id=i.memory_id AND v.version=i.memory_version
              AND v.owner_id=i.owner_id AND v.character_id=i.character_id
             LEFT JOIN proactive_events e
               ON e.event_id=i.event_id
             WHERE p.plan_key IS NULL OR v.memory_id IS NULL
                OR i.expires_at > p.expires_at
                OR (i.event_id IS NOT NULL AND e.event_id IS NOT NULL AND (
                     e.owner_id<>i.owner_id OR e.character_id<>i.character_id
                     OR e.conversation_id<>p.conversation_id
                     OR e.reason<>'memory_auto_followup'
                     OR i.delivery IS NOT e.status
                     OR i.outcome IS NOT e.outcome
                     OR i.displayed_at IS NOT e.displayed_at
                     OR i.settled_at IS NOT e.settled_at)))
        """,
    ),
    (
        "perception_grant_owner_relation",
        """
        SELECT count(*) FROM perception_grants g
        LEFT JOIN owners o ON o.id=g.owner_id
        WHERE o.id IS NULL
        """,
    ),
)


def _audit_business(conn: sqlite3.Connection) -> dict[str, Any]:
    violations: dict[str, int] = {}
    passed = 0
    try:
        for code, sql in BUSINESS_CHECKS:
            row = conn.execute(sql).fetchone()
            count = int(row[0] or 0) if row else 0
            if count:
                violations[code] = count
            else:
                passed += 1
    except sqlite3.Error:
        return {
            "checked": True,
            "ok": False,
            "total": len(BUSINESS_CHECKS),
            "passed": passed,
            "violations": {"business_check_error": 1},
        }
    return {
        "checked": True,
        "ok": not violations,
        "total": len(BUSINESS_CHECKS),
        "passed": passed,
        "violations": dict(sorted(violations.items())),
    }


def _base_audit_report() -> dict[str, Any]:
    return {
        "ok": False,
        "classification": "unknown_schema",
        "structure_valid": False,
        "pure_sql_baseline": False,
        "runtime_initialized": False,
        "a94_runtime_matched": False,
        "compatible": False,
        "compatible_pure_sql": False,
        "compatible_a94_runtime": False,
        "reported_version": 0,
        "expected_version": 0,
        "schema_fingerprint_matches_pure": False,
        "schema_fingerprint_matches_runtime": False,
        "structure_counts": {
            "tables": 0,
            "indexes": 0,
            "triggers": 0,
            "views": 0,
            "user_tables": 0,
            "explicit_indexes": 0,
        },
        "structure_issues": {},
        "runtime_indexes": {
            "expected": 0,
            "present": 0,
            "exact": 0,
            "missing": 0,
            "mismatch": 0,
            "extra": 0,
        },
        "integrity_check_ok": False,
        "foreign_key_check_ok": False,
        "foreign_key_violation_count": 0,
        "business_checked": False,
        "business_ok": None,
        "business_checks_total": 0,
        "business_checks_passed": 0,
        "business_violations": {},
        "read_only_audit": True,
        "compatibility_evidence_only": True,
        "product_activation": False,
        "in_place_upgrade": False,
        "authority_verified": False,
    }


def _descriptor_matches(actual: dict[str, Any], expected: dict[str, Any]) -> bool:
    return (
        actual.get("error") is not True
        and actual.get("parsed_ok") is True
        and actual.get("table") == expected.get("table")
        and actual.get("unique") == expected.get("unique")
        and actual.get("partial") == expected.get("partial")
        and actual.get("columns") == expected.get("columns")
        and actual.get("where") == expected.get("where")
        and actual.get("stmt_where") == expected.get("stmt_where")
    )


def _compare_base_structure(
    target: dict[str, Any],
    pure: dict[str, Any],
    runtime_names: set[str],
) -> tuple[collections.Counter, dict[str, int]]:
    issues: collections.Counter = collections.Counter()
    target_base = {
        k: v for k, v in target["objects"].items()
        if not (k[0] == "index" and k[1] in runtime_names)
    }
    pure_objects = pure["objects"]
    for k in pure_objects.keys() - target_base.keys():
        issues[f"missing_{k[0]}"] += 1
    for k in target_base.keys() - pure_objects.keys():
        issues[f"extra_{k[0]}"] += 1
    for k in pure_objects.keys() & target_base.keys():
        if k[0] == "table":
            continue
        if pure_objects[k]["table"] != target_base[k]["table"] or pure_objects[k]["sql"] != target_base[k]["sql"]:
            issues[f"{k[0]}_definition_mismatch"] += 1
    missing_columns = extra_columns = 0
    for table in sorted(pure["tables"]):
        if table not in target["tables"]:
            continue
        exp_cols = pure["tables"][table]["columns"]
        act_cols = target["tables"][table]["columns"]
        exp_names = [str(c[1]) for c in exp_cols]
        act_names = [str(c[1]) for c in act_cols]
        exp_set, act_set = set(exp_names), set(act_names)
        missing = [n for n in exp_names if n not in act_set]
        extra = [n for n in act_names if n not in exp_set]
        missing_columns += len(missing)
        extra_columns += len(extra)
        common_exp = [n for n in exp_names if n in act_set]
        common_act = [n for n in act_names if n in exp_set]
        if common_exp != common_act:
            issues["column_order_mismatch"] += 1
        exp_map = {str(c[1]): [c[2], c[3], c[4], c[5], c[6]] for c in exp_cols}
        act_map = {str(c[1]): [c[2], c[3], c[4], c[5], c[6]] for c in act_cols}
        if any(exp_map[n] != act_map[n] for n in common_exp):
            issues["column_definition_mismatch"] += 1
        sql_diff = pure["tables"][table]["sql"] != target["tables"][table]["sql"]
        only_extra = bool(extra) and not missing and common_exp == common_act and not any(
            exp_map[n] != act_map[n] for n in common_exp
        )
        if sql_diff and not only_extra:
            issues["table_definition_mismatch"] += 1
    if missing_columns:
        issues["missing_column"] = missing_columns
    if extra_columns:
        issues["extra_column"] = extra_columns
    base_counts = {
        "missing": sum(v for k, v in issues.items() if k.startswith("missing_")),
        "extra": sum(v for k, v in issues.items() if k.startswith("extra_")),
        "mismatch": sum(
            v for k, v in issues.items()
            if k.endswith("_mismatch") and not k.startswith("runtime_")
        ),
    }
    return issues, base_counts


def _schema_matches_other_version(target_objects: dict[Any, Any], version: int) -> bool:
    pair = _build_reference_pair(version)
    if target_objects == pair["pure"]["objects"]:
        return True
    if version == RUNTIME_VERSION and pair["runtime"] is not None:
        return target_objects == pair["runtime"]["objects"]
    return False


def _audit_connection_core(
    conn: Any,
    *,
    expected_version: int | None = None,
    check_business: bool = True,
) -> dict[str, Any]:
    _validate_expected_version(expected_version)
    report = _base_audit_report()
    issues: collections.Counter = collections.Counter()
    try:
        reported_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    except (sqlite3.Error, TypeError, ValueError):
        issues["schema_unreadable"] += 1
        report["structure_issues"] = dict(issues)
        return report
    report["reported_version"] = reported_version
    expected = reported_version if expected_version is None else expected_version
    report["expected_version"] = expected
    try:
        integrity_rows = conn.execute("PRAGMA integrity_check").fetchall()
        integrity_ok = [tuple(r) for r in integrity_rows] == [("ok",)]
    except sqlite3.Error:
        integrity_ok = False
        issues["integrity_check_unavailable"] += 1
    if not integrity_ok:
        issues["integrity_check_failed"] += 1
    try:
        fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
        fk_ok = not fk_rows
        fk_count = len(fk_rows)
    except sqlite3.Error:
        fk_ok = False
        fk_count = 0
        issues["foreign_key_check_unavailable"] += 1
    if not fk_ok and fk_count:
        issues["foreign_key_violation"] += fk_count
    elif not fk_ok:
        issues["foreign_key_check_failed"] += 1
    report["integrity_check_ok"] = integrity_ok
    report["foreign_key_check_ok"] = fk_ok
    report["foreign_key_violation_count"] = fk_count
    try:
        target = _snapshot_schema(conn)
    except sqlite3.Error:
        issues["schema_unreadable"] += 1
        report["structure_issues"] = dict(issues)
        report["classification"] = "unknown_schema"
        return report
    report["structure_counts"] = dict(target["counts"])
    try:
        pure = _build_reference_pair(expected if expected in REFERENCE_VERSIONS else RUNTIME_VERSION)["pure"]
    except AppSchemaAuditError:
        issues["reference_unknown"] += 1
        report["structure_issues"] = dict(issues)
        return report
    report["schema_fingerprint_matches_pure"] = target["fingerprint"] == pure["fingerprint"]
    runtime_pair = _build_reference_pair(RUNTIME_VERSION)
    if expected == RUNTIME_VERSION and runtime_pair["runtime"] is not None:
        report["schema_fingerprint_matches_runtime"] = (
            target["fingerprint"] == runtime_pair["runtime"]["fingerprint"]
        )
    runtime_names = set(runtime_pair["runtime_expected"].keys()) if expected == RUNTIME_VERSION else set()
    runtime_defs = runtime_pair["runtime_definitions"] if expected == RUNTIME_VERSION else []
    report["runtime_indexes"]["expected"] = len(runtime_defs)
    base_issues, base_counts = _compare_base_structure(target, pure, runtime_names)
    issues.update(base_issues)
    # runtime index descriptor validation
    runtime_present = runtime_exact = runtime_missing = runtime_mismatch = 0
    target_objects = target["objects"]
    if expected == RUNTIME_VERSION:
        for item in runtime_defs:
            name = item["name"]
            key = ("index", name)
            if key not in target_objects:
                runtime_missing += 1
                issues["runtime_index_missing"] += 1
                continue
            runtime_present += 1
            expected_desc = runtime_pair["runtime_expected"][name]
            actual_desc = target["indexes"].get(name, {"error": True})
            if _descriptor_matches(actual_desc, expected_desc):
                runtime_exact += 1
            else:
                runtime_mismatch += 1
                if actual_desc.get("error"):
                    issues["runtime_index_unknown_definition"] += 1
                else:
                    if actual_desc.get("table") != expected_desc.get("table"):
                        issues["runtime_index_table_mismatch"] += 1
                    if [c.get("name") for c in actual_desc.get("columns", [])] != [
                        c.get("name") for c in expected_desc.get("columns", [])
                    ] or actual_desc.get("columns") != expected_desc.get("columns"):
                        issues["runtime_index_columns_mismatch"] += 1
                    if actual_desc.get("unique") != expected_desc.get("unique"):
                        issues["runtime_index_unique_mismatch"] += 1
                    if actual_desc.get("partial") != expected_desc.get("partial"):
                        issues["runtime_index_partial_mismatch"] += 1
                    if actual_desc.get("where") != expected_desc.get("where") or actual_desc.get("stmt_where") != expected_desc.get("stmt_where"):
                        issues["runtime_index_predicate_mismatch"] += 1
                    if actual_desc.get("parsed_ok") is not True:
                        issues["runtime_index_unknown_definition"] += 1
                    if not any(k.startswith("runtime_index_") for k in issues):
                        issues["runtime_index_definition_mismatch"] += 1
    pure_index_names = {
        k[1] for k in pure["objects"] if k[0] == "index"
    }
    runtime_index_names = set(runtime_pair["runtime_expected"].keys()) if expected == RUNTIME_VERSION else set()
    extra_index_count = sum(
        1 for k, obj in target_objects.items()
        if k[0] == "index" and obj["sql"] and k[1] not in pure_index_names and k[1] not in runtime_index_names
    )
    report["runtime_indexes"] = {
        "expected": len(runtime_defs),
        "present": runtime_present,
        "exact": runtime_exact,
        "missing": runtime_missing,
        "mismatch": runtime_mismatch,
        "extra": extra_index_count,
    }
    # version mismatch / unknown version / forged user_version
    classification: str | None = None
    if reported_version not in REFERENCE_VERSIONS or expected not in REFERENCE_VERSIONS:
        classification = "unknown_version"
        issues["user_version_out_of_reference"] += 1
    elif reported_version != expected:
        classification = "version_mismatch"
        issues["user_version_expected_mismatch"] += 1
    base_exact = pure["objects"] == {
        k: v for k, v in target_objects.items()
        if not (k[0] == "index" and k[1] in runtime_names)
    }
    if classification is None and not base_exact:
        for other in REFERENCE_VERSIONS:
            if other == expected:
                continue
            if _schema_matches_other_version(target_objects, other):
                classification = "version_mismatch"
                issues["forged_user_version"] += 1
                break
    if classification is None and reported_version != expected:
        classification = "version_mismatch"
        issues["user_version_expected_mismatch"] += 1
    if classification is None:
        if base_counts["mismatch"]:
            classification = "schema_mismatch"
        elif base_counts["missing"]:
            classification = "schema_missing"
        elif base_counts["extra"]:
            classification = "schema_extra"
        elif runtime_mismatch:
            classification = "runtime_abnormal"
        elif extra_index_count:
            classification = "schema_extra"
        elif expected == RUNTIME_VERSION:
            if runtime_exact == len(runtime_defs) and runtime_missing == 0:
                classification = "runtime_a94_complete"
            elif runtime_exact == 0 and runtime_missing == len(runtime_defs):
                classification = "pure_sql_baseline"
            elif runtime_exact > 0 and runtime_missing > 0:
                classification = "runtime_partial"
            elif runtime_exact == 0 and runtime_missing == 0 and len(runtime_defs) > 0:
                classification = "runtime_abnormal"
            else:
                classification = "runtime_abnormal"
        else:
            classification = "pure_sql_baseline"
    report["classification"] = classification or "unknown_schema"
    report["structure_issues"] = dict(sorted(issues.items()))
    report["structure_valid"] = report["classification"] in ("pure_sql_baseline", "runtime_a94_complete")
    report["pure_sql_baseline"] = report["classification"] == "pure_sql_baseline"
    report["runtime_initialized"] = report["classification"] == "runtime_a94_complete"
    report["a94_runtime_matched"] = report["classification"] == "runtime_a94_complete"
    business_checked = False
    business_ok: bool | None = None
    business: dict[str, Any] = {
        "checked": False, "ok": None, "total": 0, "passed": 0, "violations": {},
    }
    if check_business and expected == RUNTIME_VERSION and base_exact:
        business = _audit_business(conn)
        business_checked = True
        business_ok = bool(business["ok"])
        report["business_checked"] = True
        report["business_ok"] = business_ok
        report["business_checks_total"] = int(business["total"])
        report["business_checks_passed"] = int(business["passed"])
        report["business_violations"] = dict(business["violations"])
    structural_ok = report["structure_valid"]
    compatible = bool(
        structural_ok and integrity_ok and fk_ok and (business_ok is not False or not business_checked)
    )
    report["compatible"] = compatible
    report["compatible_pure_sql"] = bool(compatible and report["pure_sql_baseline"])
    report["compatible_a94_runtime"] = bool(compatible and report["runtime_initialized"])
    report["ok"] = compatible
    return report


class ControlledReadOnlyConnection:
    """由 D32 受控工厂打开的只读连接；D33 仅可经此接口取得连接。"""

    __slots__ = (
        "_token", "_conn", "_workspace_root", "_workspace_id", "_nonce",
        "_path", "_dev", "_ino", "_source_sha256", "_closed",
    )

    def __init__(
        self,
        *,
        token: object,
        conn: sqlite3.Connection,
        workspace: Workspace,
        path: Path,
        dev: int,
        ino: int,
        source_sha256: str,
    ):
        self._token = token
        self._conn = conn
        self._workspace_root = workspace.root
        self._workspace_id = workspace.workspace_id
        self._nonce = workspace.nonce
        self._path = path
        self._dev = dev
        self._ino = ino
        self._source_sha256 = source_sha256
        self._closed = False

    def _require_open(self) -> None:
        if self._closed:
            raise sqlite3.ProgrammingError("controlled connection is closed")

    def execute(self, sql: str, parameters: Any = ()):
        self._require_open()
        return self._conn.execute(sql, parameters)

    def executemany(self, sql: str, seq_of_parameters: Any):
        self._require_open()
        return self._conn.executemany(sql, seq_of_parameters)

    def cursor(self, *args: Any, **kwargs: Any):
        self._require_open()
        return self._conn.cursor(*args, **kwargs)

    @property
    def in_transaction(self) -> bool:
        return False if self._closed else bool(self._conn.in_transaction)

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def row_factory(self) -> Any:
        self._require_open()
        return self._conn.row_factory

    @row_factory.setter
    def row_factory(self, value: Any) -> None:
        self._require_open()
        self._conn.row_factory = value

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._conn.close()

    def __enter__(self) -> "ControlledReadOnlyConnection":
        self._require_open()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        self.close()
        return False


def _validate_expected_version(expected_version: int | None) -> None:
    if expected_version is not None and type(expected_version) is not int:
        raise AppSchemaAuditError("expected_version must be int or None")


def _present_sidecars(path: Path) -> list[str]:
    return [
        suffix
        for suffix in SIDECAR_SUFFIXES
        if os.path.lexists(str(path) + suffix)
    ]


def _sidecars_absent(path: Path) -> bool:
    return not _present_sidecars(path)


def _refusal_report(
    code: str,
    *,
    source_unchanged: bool,
    sidecars_absent: bool,
) -> dict[str, Any]:
    report = _base_audit_report()
    report["classification"] = "unknown_schema"
    report["structure_issues"] = {code: 1}
    report["business_ok"] = False
    report["source_unchanged"] = bool(source_unchanged)
    report["sidecars_absent"] = bool(sidecars_absent)
    report["ok"] = False
    report["structure_valid"] = False
    report["pure_sql_baseline"] = False
    report["runtime_initialized"] = False
    report["a94_runtime_matched"] = False
    report["compatible"] = False
    report["compatible_pure_sql"] = False
    report["compatible_a94_runtime"] = False
    return report


def _validate_audit_target(ws: Workspace, path: Path | str) -> tuple[Workspace, Path]:
    if not isinstance(ws, Workspace):
        raise SafetyBoundaryError("controlled workspace required")
    opened = _reopen_owned_workspace(ws)
    target = _guard_workspace_file(opened, path, "audit target", require_exists=True)
    if target.parent != opened.db_root:
        raise SafetyBoundaryError("audit target must be direct database workspace child")
    for base in (Path(os.path.abspath(str(RUNTIME_DIR))), opened.root, opened.db_root):
        bst = os.lstat(base)
        if stat.S_ISLNK(bst.st_mode) or not stat.S_ISDIR(bst.st_mode):
            raise SafetyBoundaryError("audit target parent path unsafe")
    tst = os.lstat(target)
    if stat.S_ISLNK(tst.st_mode) or not stat.S_ISREG(tst.st_mode) or tst.st_nlink != 1:
        raise SafetyBoundaryError("audit target must be regular single-link file")
    return opened, target


def _open_controlled_connection(
    opened: Workspace,
    target: Path,
    *,
    initial_sha256: str | None = None,
) -> ControlledReadOnlyConnection:
    if _present_sidecars(target):
        raise SafetyBoundaryError("audit target has sidecar residue")
    tst = os.lstat(target)
    if stat.S_ISLNK(tst.st_mode) or not stat.S_ISREG(tst.st_mode) or tst.st_nlink != 1:
        raise SafetyBoundaryError("audit target must be regular single-link file")
    before = initial_sha256 if initial_sha256 is not None else cd.sha256_file(target)
    if _present_sidecars(target):
        raise SafetyBoundaryError("audit target has sidecar residue")
    raw = cd.connect_readonly(target, timeout=SQLITE_TIMEOUT_SECONDS)
    return ControlledReadOnlyConnection(
        token=_CONTROLLED_TOKEN,
        conn=raw,
        workspace=opened,
        path=target,
        dev=int(tst.st_dev),
        ino=int(tst.st_ino),
        source_sha256=before,
    )


def open_controlled_connection(workspace: Workspace, path: Path | str) -> ControlledReadOnlyConnection:
    """仅供 D33 复用：验证工作区/直接归属/单链接/sidecar 后打开只读受控连接。"""
    opened, target = _validate_audit_target(workspace, path)
    if _present_sidecars(target):
        raise SafetyBoundaryError("audit target has sidecar residue")
    return _open_controlled_connection(opened, target)


def _validate_controlled_connection_file(
    connection: ControlledReadOnlyConnection,
) -> tuple[Workspace, Path, list[str]]:
    opened = Workspace.open(Path(connection._workspace_root))
    if opened.workspace_id != connection._workspace_id or opened.nonce != connection._nonce:
        raise SafetyBoundaryError("connection workspace identity changed")
    target = _guard_workspace_file(opened, connection._path, "audit target", require_exists=True)
    if target.parent != opened.db_root:
        raise SafetyBoundaryError("audit target must be direct database workspace child")
    st = os.lstat(target)
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
        or int(st.st_dev) != connection._dev
        or int(st.st_ino) != connection._ino
    ):
        raise SafetyBoundaryError("audit target identity changed")
    sidecars = _present_sidecars(target)
    return opened, target, sidecars


def audit_connection(
    conn: ControlledReadOnlyConnection,
    *,
    workspace: Workspace | None = None,
    expected_version: int | None = None,
    check_business: bool = True,
) -> dict[str, Any]:
    """只读审计受控自建连接；拒绝任意 sqlite3 连接/路径导入/活动事务/残余 sidecar。"""
    _validate_expected_version(expected_version)
    if (
        type(conn) is not ControlledReadOnlyConnection
        or getattr(conn, "_token", None) is not _CONTROLLED_TOKEN
    ):
        raise SafetyBoundaryError("controlled connection required")
    if conn.closed:
        raise SafetyBoundaryError("controlled connection closed")
    if conn.in_transaction:
        raise SafetyBoundaryError("controlled connection has active transaction")
    if workspace is not None:
        if not isinstance(workspace, Workspace):
            raise SafetyBoundaryError("controlled workspace required")
        opened = _reopen_owned_workspace(workspace)
        if opened.workspace_id != conn._workspace_id or opened.nonce != conn._nonce:
            raise SafetyBoundaryError("connection workspace mismatch")
    else:
        opened = Workspace.open(Path(conn._workspace_root))
        if opened.workspace_id != conn._workspace_id or opened.nonce != conn._nonce:
            raise SafetyBoundaryError("connection workspace identity changed")
    try:
        owned, target, sidecars = _validate_controlled_connection_file(conn)
    except SafetyBoundaryError:
        raise
    if sidecars:
        source_unchanged = cd.sha256_file(target) == conn._source_sha256
        return _refusal_report(
            "sidecar_residue", source_unchanged=source_unchanged, sidecars_absent=False
        )
    before_sha = cd.sha256_file(target)
    if before_sha != conn._source_sha256:
        return _refusal_report(
            "source_modified", source_unchanged=False, sidecars_absent=not _present_sidecars(target)
        )
    # 直接使用底层受控连接执行只读查询，不暴露任意路径入口。
    report = _audit_connection_core(
        conn, expected_version=expected_version, check_business=check_business
    )
    after_sha = cd.sha256_file(target)
    sidecars_after = _present_sidecars(target)
    if conn.in_transaction:
        return _refusal_report(
            "transaction_residue",
            source_unchanged=after_sha == conn._source_sha256,
            sidecars_absent=not sidecars_after,
        )
    if after_sha != conn._source_sha256:
        return _refusal_report(
            "source_modified", source_unchanged=False, sidecars_absent=not sidecars_after
        )
    if sidecars_after:
        return _refusal_report(
            "sidecar_residue", source_unchanged=True, sidecars_absent=False
        )
    report["source_unchanged"] = True
    report["sidecars_absent"] = True
    report["read_only_audit"] = True
    return report


def audit_database_file(
    workspace: Workspace,
    path: Path | str,
    *,
    expected_version: int | None = None,
    check_business: bool = True,
) -> dict[str, Any]:
    """只读审计本轮自建 workspace 直接子库；先校验工作区/链接/sidecar 再哈希/打开。"""
    _validate_expected_version(expected_version)
    opened, target = _validate_audit_target(workspace, path)
    sidecars = _present_sidecars(target)
    if sidecars:
        return _refusal_report(
            "sidecar_residue", source_unchanged=True, sidecars_absent=False
        )
    before = cd.sha256_file(target)
    if _present_sidecars(target):
        return _refusal_report(
            "sidecar_residue", source_unchanged=True, sidecars_absent=False
        )
    try:
        conn = _open_controlled_connection(opened, target, initial_sha256=before)
    except SafetyBoundaryError:
        raise
    except sqlite3.Error:
        return _refusal_report(
            "schema_unreadable",
            source_unchanged=cd.sha256_file(target) == before,
            sidecars_absent=not _present_sidecars(target),
        )
    try:
        return audit_connection(
            conn, workspace=opened, expected_version=expected_version, check_business=check_business
        )
    finally:
        conn.close()

def _create_pure_database(path: Path, version: int) -> None:
    if os.path.lexists(path):
        raise SafetyBoundaryError("synthetic database already exists")
    if type(version) is not int or version not in REFERENCE_VERSIONS:
        raise AppSchemaAuditError("reference version invalid")
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=DELETE")
        for step in _catalog().steps[:version]:
            md._apply_single_step(conn, step)
        if int(conn.execute("PRAGMA user_version").fetchone()[0]) != version:
            raise AppSchemaAuditError("synthetic reference version mismatch")
    finally:
        conn.close()
    os.chmod(path, 0o600)


def _augment_v25_a94_legal_state(conn: sqlite3.Connection, owner_id: str, owner_actor_id: str) -> None:
    char_id = md.CHAR_ID
    conv_id = md.CONV_ID
    local_conv_id = "conv-local-silent"
    seq = int(conn.execute("SELECT coalesce(max(seq),0) FROM conversation_history").fetchone()[0])
    # A94 Store.submit(local_reply) 仅在活动范围生成；新对话代次为 1，settle 不会触发
    # context_reset；user history entry_key 为 "user" 且 experience 时间戳回退为收到的本地时间。
    conn.execute(
        "INSERT INTO conversations(id,owner_id,character_id,state,version,created_at,"
        "title,metadata_revision,context_generation,context_boundary) "
        "VALUES(?,?,?,'active',1,1730000000950,'合成静默对话',1,1,0)",
        (local_conv_id, owner_id, char_id),
    )
    conn.execute(
        "INSERT INTO operations(id,input,fixture_point,fixture_call) VALUES(?,?,NULL,NULL)",
        ("op-local-silent", "合成静默请求"),
    )
    conn.execute(
        "INSERT INTO conversation_turns(id,operation,owner_id,character_id,"
        "conversation_id,interrupt,context_session,withdrawn_at,context_generation) "
        "VALUES(?,?,?,?,?,0,NULL,NULL,1)",
        ("turn-local-silent", "op-local-silent", owner_id, char_id, local_conv_id),
    )
    conn.execute(
        "INSERT INTO conversation_history(seq,operation,entry_key,kind,source,"
        "native_session,native_id,native_seq,content,state) "
        "VALUES(?,?,?,?,?,NULL,NULL,NULL,?,NULL)",
        (seq + 1, "op-local-silent", "user", "user", "core", "合成静默请求"),
    )
    conn.execute(
        "INSERT INTO experience_sources(source_event_id,message_id,history_seq,"
        "operation,owner_id,character_id,actor_id,subject_actor_id,conversation_id,"
        "turn_id,occurred_at,received_at,timestamp_source) "
        "VALUES('evt-local-1','local-msg-1',?,'op-local-silent',?,?,?,NULL,?,?,?,?,?)",
        (
            seq + 1,
            owner_id,
            char_id,
            owner_actor_id,
            local_conv_id,
            "turn-local-silent",
            1730000001001,
            1730000001001,
            "core_received",
        ),
    )
    conn.execute(
        "INSERT INTO turns(operation,session,state) VALUES('op-local-silent','local-control','completed')"
    )
    conn.execute(
        "INSERT INTO messages(operation,text) VALUES('op-local-silent','')"
    )
    conn.execute(
        "INSERT INTO conversation_history(seq,operation,entry_key,kind,source,"
        "native_session,native_id,native_seq,content,state) "
        "VALUES(?,'op-local-silent','terminal:completed','terminal','core',"
        "'local-control',NULL,NULL,NULL,'completed')",
        (seq + 2,),
    )
    # v25 新主动行为计划/条目（无发送事件，保持合法空投递状态）
    authorized_at = 1730000001300
    expires_at = authorized_at + 604800000
    conn.execute(
        "INSERT INTO local_auto_followup_plans(owner_id,character_id,conversation_id,"
        "plan_key,permission_version,conversation_version,context_generation,"
        "authorized_at,expires_at,state) VALUES(?,?,?,'plan-local',2,3,2,?,?, 'active')",
        (owner_id, char_id, conv_id, authorized_at, expires_at),
    )
    conn.execute(
        "INSERT INTO local_auto_followup_items(owner_id,character_id,plan_key,"
        "position,memory_id,memory_version,topic,expires_at,retired,event_id,"
        "admitted_at,delivery,outcome,displayed_at,settled_at) "
        "VALUES(?,?,'plan-local',1,'mem-active',2,'preference.drink',?,NULL,NULL,"
        "NULL,NULL,NULL,NULL,NULL)",
        (owner_id, char_id, expires_at),
    )


def _create_v25_fixture_database(ws: Workspace, name: str, *, runtime: bool = True) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name):
        raise AppSchemaAuditError("synthetic db name invalid")
    path = _guard_workspace_file(ws, ws.db_root / f"{name}.sqlite3", "synthetic db")
    if os.path.lexists(path):
        raise SafetyBoundaryError("synthetic database already exists")
    conn = sqlite3.connect(str(path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=DELETE")
        for step in _catalog().steps[:RUNTIME_VERSION]:
            md._apply_single_step(conn, step)
        md._insert_fixture_rows(conn, None, RUNTIME_VERSION)
        owner_id, owner_actor_id = conn.execute(
            "SELECT o.id,a.id FROM owners o JOIN actors a ON a.owner_id=o.id AND a.kind='owner'"
        ).fetchone()
        conn.execute("BEGIN IMMEDIATE")
        _augment_v25_a94_legal_state(conn, owner_id, owner_actor_id)
        conn.commit()
        if runtime:
            for item in _manifest()["runtime_indexes"]:
                conn.execute(item["create_sql"])
        rows = conn.execute("PRAGMA integrity_check").fetchall()
        fk = conn.execute("PRAGMA foreign_key_check").fetchall()
        if [tuple(r) for r in rows] != [("ok",)] or fk:
            raise AppSchemaAuditError("synthetic fixture health check failed")
    finally:
        conn.close()
    os.chmod(path, 0o600)
    return path


def _copy_database(ws: Workspace, source: Path, name: str) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,39}", name):
        raise AppSchemaAuditError("synthetic db name invalid")
    src = _guard_workspace_file(ws, source, "source synthetic db")
    dst = _guard_workspace_file(ws, ws.db_root / f"{name}.sqlite3", "target synthetic db")
    if os.path.lexists(dst):
        raise SafetyBoundaryError("target synthetic database already exists")
    shutil.copyfile(src, dst)
    os.chmod(dst, 0o600)
    return dst


def _mutate_database(
    ws: Workspace,
    source: Path,
    name: str,
    statements: list[tuple[str, tuple[Any, ...]]],
    *,
    foreign_keys: bool = True,
    user_version: int | None = None,
) -> Path:
    target = _copy_database(ws, source, name)
    conn = sqlite3.connect(str(target), isolation_level=None)
    try:
        conn.execute(f"PRAGMA foreign_keys={'ON' if foreign_keys else 'OFF'}")
        conn.execute("PRAGMA journal_mode=DELETE")
        for sql, params in statements:
            conn.execute(sql, params)
        if user_version is not None:
            conn.execute(f"PRAGMA user_version={int(user_version)}")
    finally:
        conn.close()
    return target


def _setup_linked_followup_event(
    ws: Workspace,
    source: Path,
    name: str,
    *,
    event_id: str = "evt-auto-follow",
) -> Path:
    """按 025.sql/原触发器建立非空关联行并更新至终态 suppressed。"""
    statements = [
        (
            "UPDATE local_auto_followup_items SET event_id=?,admitted_at=?,delivery='pending' "
            "WHERE plan_key='plan-local' AND position=1 AND event_id IS NULL",
            (event_id, 1730000001400),
        ),
        (
            "INSERT INTO proactive_events(event_id,owner_id,character_id,conversation_id,"
            "permission_version,conversation_version,context_generation,settings_version,"
            "surface_id,policy_version,reason,message,due_at,created_at,expires_at,status,"
            "outcome,displayed_at,settled_at,content_mode) "
            "SELECT ?,owner_id,character_id,conversation_id,permission_version,"
            "conversation_version,context_generation,5,'surface-synthetic',1,"
            "'memory_auto_followup','合成主动跟进',?,?,?, 'pending',NULL,NULL,NULL,'local' "
            "FROM local_auto_followup_plans WHERE plan_key='plan-local' AND state='active'",
            (event_id, 1730000001400, 1730000001400, 1730000001600),
        ),
        (
            "UPDATE proactive_events SET status='suppressed',outcome='user_interaction',"
            "displayed_at=?,settled_at=? WHERE event_id=?",
            (1730000001450, 1730000001460, event_id),
        ),
    ]
    return _mutate_database(ws, source, name, statements)


def _followup_item_snapshot(path: Path) -> tuple[tuple[Any, ...], tuple[Any, ...], int, int]:
    conn = cd.connect_readonly(path, timeout=SQLITE_TIMEOUT_SECONDS)
    try:
        item = conn.execute(
            "SELECT event_id,admitted_at,delivery,outcome,displayed_at,settled_at,expires_at "
            "FROM local_auto_followup_items WHERE plan_key='plan-local' AND position=1"
        ).fetchone()
        plan = conn.execute(
            "SELECT expires_at,state FROM local_auto_followup_plans WHERE plan_key='plan-local'"
        ).fetchone()
        events = conn.execute(
            "SELECT count(*) FROM proactive_events WHERE event_id='evt-auto-follow'"
        ).fetchone()[0]
        items = conn.execute("SELECT count(*) FROM local_auto_followup_items").fetchone()[0]
        return tuple(item), tuple(plan), int(events), int(items)
    finally:
        conn.close()


def _inject_schema_sql(
    ws: Workspace,
    source: Path,
    name: str,
    object_type: str,
    object_name: str,
    transform: Any,
) -> Path:
    target = _copy_database(ws, source, name)
    conn = sqlite3.connect(str(target), isolation_level=None)
    try:
        conn.execute("PRAGMA writable_schema=ON")
        row = conn.execute(
            "SELECT sql FROM sqlite_schema WHERE type=? AND name=?",
            (object_type, object_name),
        ).fetchone()
        if row is None or type(row[0]) is not str:
            raise AppSchemaAuditError("schema object missing for injection")
        new_sql = transform(row[0])
        if type(new_sql) is not str or new_sql == row[0]:
            raise AppSchemaAuditError("schema injection did not change sql")
        conn.execute(
            "UPDATE sqlite_schema SET sql=? WHERE type=? AND name=?",
            (new_sql, object_type, object_name),
        )
        conn.execute("PRAGMA writable_schema=OFF")
    finally:
        conn.close()
    return target


def _write_synthetic_bytes(ws: Workspace, name: str, data: bytes) -> Path:
    path = _guard_workspace_file(ws, ws.db_root / name, "synthetic file")
    if os.path.lexists(path):
        raise SafetyBoundaryError("synthetic file already exists")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    return path


def _create_json_sentinel(ws: Workspace, name: str, payload: dict[str, Any]) -> Path:
    path = _guard_workspace_file(ws, ws.work_root / name, "sentinel")
    if os.path.lexists(path):
        raise SafetyBoundaryError("sentinel already exists")
    data = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    return path


def _auth_owner_ids(conn: sqlite3.Connection) -> tuple[str, str]:
    row = conn.execute(
        "SELECT o.id,a.id FROM owners o JOIN actors a ON a.owner_id=o.id AND a.kind='owner'"
    ).fetchone()
    if row is None:
        raise AppSchemaAuditError("synthetic owner missing")
    return str(row[0]), str(row[1])


def _scenario_reference(owned_workspaces: list[Path]) -> dict[str, Any]:
    name = "schema_reference_pure_baseline_and_a94_runtime"
    checks, summary = _new_scenario(name)
    ws = Workspace.create()
    owned_workspaces.append(ws.root)
    try:
        ref_report = verify_reference()
        _expect(ref_report["ok"] is True and ref_report["source_drift_detected"] is False, "reference")
        _expect(ref_report["manifest_sha256_verified"] is True, "reference manifest")
        _expect(ref_report["migration_manifest_hash_verified"] is True, "migration manifest")
        _expect(ref_report["git_verified"] is True and ref_report["store_static_verified"] is True, "a94 source")
        summary["manifest_hash_checks"] = 2
        summary["a94_source_hashes_verified"] = 1
        checks["reference_manifest_and_a94_sources_verified"] = True
        for version in REFERENCE_VERSIONS:
            ref = build_schema_reference(version)
            db = _create_pure_database_ws(ws, f"pure-v{version}", version)
            report = audit_database_file(ws, db, expected_version=version)
            _expect(
                report["ok"] is True
                and report["classification"] == "pure_sql_baseline"
                and report["pure_sql_baseline"] is True
                and report["runtime_initialized"] is False
                and report["schema_fingerprint_matches_pure"] is True
                and report["business_checked"] is (version == RUNTIME_VERSION)
                and report["source_unchanged"] is True
                and report["sidecars_absent"] is True,
                "pure sql reference audit mismatch",
            )
            _expect(report["schema_fingerprint_matches_pure"] is True, "pure fingerprint")
            summary["reference_versions_verified"] += 1
            summary["pure_sql_fingerprints_verified"] += 1
        checks["v20_to_v25_pure_sql_references_match_fingerprints"] = True
        pure_fixture = _create_v25_fixture_database(ws, "fixture-pure", runtime=False)
        pure_report = audit_database_file(ws, pure_fixture)
        _expect(
            pure_report["ok"] is True
            and pure_report["classification"] == "pure_sql_baseline"
            and pure_report["pure_sql_baseline"] is True
            and pure_report["runtime_initialized"] is False
            and pure_report["a94_runtime_matched"] is False
            and pure_report["runtime_indexes"]["expected"] == 2
            and pure_report["runtime_indexes"]["exact"] == 0
            and pure_report["runtime_indexes"]["missing"] == 2
            and pure_report["runtime_indexes"]["mismatch"] == 0
            and pure_report["runtime_indexes"]["extra"] == 0
            and pure_report["structure_valid"] is True
            and pure_report["schema_fingerprint_matches_pure"] is True
            and pure_report["schema_fingerprint_matches_runtime"] is False
            and pure_report["compatibility_evidence_only"] is True
            and pure_report["product_activation"] is False
            and pure_report["in_place_upgrade"] is False
            and pure_report["authority_verified"] is False,
            "pure baseline runtime state mismatch",
        )
        summary["pure_baseline_not_runtime_initialized"] = 1
        checks["v25_pure_sql_baseline_not_runtime_initialized"] = True
        runtime_fixture = _create_v25_fixture_database(ws, "fixture-runtime", runtime=True)
        runtime_report = audit_database_file(ws, runtime_fixture)
        _expect(
            runtime_report["ok"] is True
            and runtime_report["classification"] == "runtime_a94_complete"
            and runtime_report["runtime_initialized"] is True
            and runtime_report["a94_runtime_matched"] is True
            and runtime_report["compatible_a94_runtime"] is True
            and runtime_report["compatible_pure_sql"] is False
            and runtime_report["runtime_indexes"]["expected"] == 2
            and runtime_report["runtime_indexes"]["exact"] == 2
            and runtime_report["runtime_indexes"]["missing"] == 0
            and runtime_report["runtime_indexes"]["mismatch"] == 0
            and runtime_report["runtime_indexes"]["extra"] == 0
            and runtime_report["structure_issues"] == {}
            and runtime_report["schema_fingerprint_matches_pure"] is False
            and runtime_report["schema_fingerprint_matches_runtime"] is True
            and runtime_report["business_checked"] is True
            and runtime_report["business_ok"] is True,
            "runtime fixture audit mismatch",
        )
        pure_ref = build_schema_reference(25)
        runtime_ref = build_schema_reference(25, runtime=True)
        expected_defs = _manifest()["runtime_indexes"]
        field_count = 0
        for item in expected_defs:
            desc = runtime_ref["runtime_expected"][item["name"]]
            _expect(
                desc["table"] == item["table"]
                and desc["unique"] is False
                and desc["partial"] is True
                and [c["name"] for c in desc["columns"]] == item["columns"]
                and desc["where"] == _normalize_predicate(item["where"])
                and desc["stmt_where"] == _normalize_predicate(item["where"])
                and desc["parsed_ok"] is True,
                "runtime descriptor mismatch",
            )
            field_count += 4 + len(item["columns"])
            _expect(
                desc["table"] not in desc["name"]
                or desc["name"] in REFERENCE_INDEX_NAMES,
                "runtime index identity",
            )
        _expect(field_count == 15, "runtime field count")
        _expect(
            pure_ref["fingerprint"] != runtime_ref["fingerprint"]
            and pure_report["runtime_indexes"]["exact"] == 0
            and runtime_report["runtime_indexes"]["exact"] == 2,
            "runtime index fingerprint difference",
        )
        summary["runtime_indexes_expected"] = 2
        summary["runtime_indexes_exact"] = 2
        summary["runtime_descriptor_fields_verified"] = field_count
        summary["runtime_reports_complete"] = 1
        checks["runtime_partial_indexes_exact_structure_and_fingerprint"] = True
        checks["runtime_index_descriptor_fields_verified"] = True
        pure_again = build_schema_reference(25)
        rt_again = build_schema_reference(25, runtime=True)
        _expect(
            pure_again == pure_ref
            and rt_again["fingerprint"] == runtime_ref["fingerprint"]
            and rt_again["runtime_expected"] == runtime_ref["runtime_expected"],
            "reference reuse deterministic mismatch",
        )
        pure_again["objects"].clear()
        _expect(build_schema_reference(25)["fingerprint"] == pure_ref["fingerprint"], "reference copy protection")
        summary["deterministic_reuse_checks"] = 2
        checks["reuse_reference_is_deterministic_and_readonly"] = True
    finally:
        checks["cleanup_ok"] = _cleanup_workspace(ws)
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _create_pure_database_ws(ws: Workspace, name: str, version: int) -> Path:
    path = _guard_workspace_file(ws, ws.db_root / f"{name}.sqlite3", "pure db")
    _create_pure_database(path, version)
    return path


def _audit_expect(
    ws: Workspace,
    path: Path,
    *,
    classification: str,
    ok: bool = False,
    expected_version: int | None = None,
    **fields: Any,
) -> dict[str, Any]:
    report = audit_database_file(ws, path, expected_version=expected_version)
    _expect(
        report["classification"] == classification and report["ok"] is ok,
        "structured audit classification mismatch",
    )
    for key, expected in fields.items():
        _expect(report[key] == expected, "structured audit field mismatch")
    _expect(report["source_unchanged"] is True and report["sidecars_absent"] is True, "audit source protected")
    return report


def _scenario_structural(owned_workspaces: list[Path]) -> dict[str, Any]:
    name = "schema_structural_tamper_forged_version_and_readonly_failures"
    checks, summary = _new_scenario(name)
    ws = Workspace.create()
    owned_workspaces.append(ws.root)
    protected: list[tuple[Path, str]] = []
    try:
        pure_base = _create_v25_fixture_database(ws, "base-pure", runtime=False)
        runtime_base = _create_v25_fixture_database(ws, "base-runtime", runtime=True)
        sentinel = _create_json_sentinel(ws, "existing-result.json", {"preserve": "synthetic-sentinel"})
        protected.extend([(pure_base, cd.sha256_file(pure_base)), (runtime_base, cd.sha256_file(runtime_base)), (sentinel, cd.sha256_file(sentinel))])
        variants = 0
        # 1 partial runtime index
        partial = _mutate_database(
            ws, runtime_base, "partial-index",
            [("DROP INDEX history_search_chat", ())],
        )
        _audit_expect(
            ws, partial, classification="runtime_partial",
            runtime_initialized=False, structure_valid=False,
        )
        variants += 1
        summary["runtime_partial_detected"] += 1
        # 5 abnormal runtime index definitions
        runtime_sqls = {
            "wrong-predicate": (
                "CREATE INDEX history_search_role ON experience_sources(owner_id,character_id,history_seq) "
                "WHERE message_id IS NULL",
                "CREATE INDEX history_search_chat ON experience_sources(owner_id,character_id,conversation_id,history_seq) "
                "WHERE message_id IS NOT NULL",
            ),
            "wrong-columns": (
                "CREATE INDEX history_search_role ON experience_sources(character_id,owner_id,history_seq) "
                "WHERE message_id IS NOT NULL",
                "CREATE INDEX history_search_chat ON experience_sources(owner_id,character_id,conversation_id,history_seq) "
                "WHERE message_id IS NOT NULL",
            ),
            "wrong-unique": (
                "CREATE UNIQUE INDEX history_search_role ON experience_sources(owner_id,character_id,history_seq) "
                "WHERE message_id IS NOT NULL",
                "CREATE INDEX history_search_chat ON experience_sources(owner_id,character_id,conversation_id,history_seq) "
                "WHERE message_id IS NOT NULL",
            ),
            "wrong-table": (
                "CREATE INDEX history_search_role ON conversations(owner_id,character_id,id) WHERE id IS NOT NULL",
                "CREATE INDEX history_search_chat ON experience_sources(owner_id,character_id,conversation_id,history_seq) "
                "WHERE message_id IS NOT NULL",
            ),
            "wrong-nonpartial": (
                "CREATE INDEX history_search_role ON experience_sources(owner_id,character_id,history_seq)",
                "CREATE INDEX history_search_chat ON experience_sources(owner_id,character_id,conversation_id,history_seq) "
                "WHERE message_id IS NOT NULL",
            ),
        }
        for idx, (label, sqls) in enumerate(sorted(runtime_sqls.items())):
            variant = _mutate_database(
                ws, pure_base, f"abnormal-{idx}",
                [(sqls[0], ()), (sqls[1], ())],
            )
            report = _audit_expect(
                ws, variant, classification="runtime_abnormal",
                runtime_initialized=False, structure_valid=False,
            )
            _expect(report["runtime_indexes"]["mismatch"] >= 1, "runtime mismatch count")
            if label == "wrong-predicate":
                _expect(report["structure_issues"].get("runtime_index_predicate_mismatch", 0) >= 1, "predicate issue")
            elif label == "wrong-columns":
                _expect(report["structure_issues"].get("runtime_index_columns_mismatch", 0) >= 1, "columns issue")
            elif label == "wrong-unique":
                _expect(report["structure_issues"].get("runtime_index_unique_mismatch", 0) >= 1, "unique issue")
            elif label == "wrong-table":
                _expect(report["structure_issues"].get("runtime_index_table_mismatch", 0) >= 1, "table issue")
            else:
                _expect(
                    report["structure_issues"].get("runtime_index_partial_mismatch", 0) >= 1
                    and report["structure_issues"].get("runtime_index_predicate_mismatch", 0) >= 1,
                    "predicate partial issue",
                )
            variants += 1
            summary["runtime_abnormal_detected"] += 1
        checks["runtime_partial_missing_and_abnormal_indexes_classified"] = True
        # 2 missing base objects
        missing_trigger = _mutate_database(
            ws, runtime_base, "missing-trigger",
            [("DROP TRIGGER local_auto_followup_delivery", ())],
        )
        report_missing_trigger = _audit_expect(
            ws, missing_trigger, classification="schema_missing",
            structure_valid=False, runtime_initialized=False,
        )
        _expect(
            report_missing_trigger["structure_issues"].get("missing_trigger") == 1,
            "missing trigger issue",
        )
        variants += 1
        summary["schema_missing_detected"] += 1
        missing_index = _mutate_database(
            ws, runtime_base, "missing-index",
            [("DROP INDEX memory_experience_scope", ())],
        )
        report_missing_index = _audit_expect(
            ws, missing_index, classification="schema_missing",
            structure_valid=False, runtime_initialized=False,
        )
        _expect(report_missing_index["structure_issues"].get("missing_index") == 1, "missing index issue")
        variants += 1
        summary["schema_missing_detected"] += 1
        # 4 extra objects/columns
        extra_index = _mutate_database(
            ws, runtime_base, "extra-index",
            [("CREATE INDEX extraneous_extra_idx ON operations(input)", ())],
        )
        report_extra_index = _audit_expect(ws, extra_index, classification="schema_extra", structure_valid=False)
        _expect(report_extra_index["structure_issues"].get("extra_index") == 1, "extra index issue")
        variants += 1
        summary["schema_extra_detected"] += 1
        extra_trigger = _mutate_database(
            ws, runtime_base, "extra-trigger",
            [("CREATE TRIGGER extraneous_extra_trigger AFTER INSERT ON operations BEGIN SELECT 1; END", ())],
        )
        report_extra_trigger = _audit_expect(ws, extra_trigger, classification="schema_extra", structure_valid=False)
        _expect(report_extra_trigger["structure_issues"].get("extra_trigger") == 1, "extra trigger issue")
        variants += 1
        summary["schema_extra_detected"] += 1
        extra_table = _mutate_database(
            ws, runtime_base, "extra-table",
            [("CREATE TABLE extraneous_extra_table(id TEXT PRIMARY KEY)", ())],
        )
        report_extra_table = _audit_expect(ws, extra_table, classification="schema_extra", structure_valid=False)
        _expect(report_extra_table["structure_issues"].get("extra_table") == 1, "extra table issue")
        variants += 1
        summary["schema_extra_detected"] += 1
        extra_column = _mutate_database(
            ws, runtime_base, "extra-column",
            [("ALTER TABLE operations ADD COLUMN extraneous_extra_col TEXT", ())],
        )
        report_extra_column = _audit_expect(ws, extra_column, classification="schema_extra", structure_valid=False)
        _expect(report_extra_column["structure_issues"].get("extra_column") == 1, "extra column issue")
        variants += 1
        summary["schema_extra_detected"] += 1
        checks["extra_and_missing_objects_and_columns_classified"] = True
        # 4 schema mismatches: column order/definition, trigger SQL, pure index uniqueness
        col_order = _inject_schema_sql(
            ws, runtime_base, "column-order", "table", "perception_grants",
            lambda sql: sql.replace(
                "permission_id TEXT PRIMARY KEY,\n    owner_id TEXT NOT NULL REFERENCES perception_installations(owner_id),",
                "owner_id TEXT NOT NULL REFERENCES perception_installations(owner_id),\n    permission_id TEXT PRIMARY KEY,",
                1,
            ),
        )
        report_order = _audit_expect(ws, col_order, classification="schema_mismatch", structure_valid=False)
        _expect(report_order["structure_issues"].get("column_order_mismatch") == 1, "column order issue")
        variants += 1
        summary["schema_mismatch_detected"] += 1
        col_def = _inject_schema_sql(
            ws, runtime_base, "column-definition", "table", "operations",
            lambda sql: sql.replace("fixture_point TEXT", "fixture_point INTEGER", 1),
        )
        report_def = _audit_expect(ws, col_def, classification="schema_mismatch", structure_valid=False)
        _expect(report_def["structure_issues"].get("column_definition_mismatch") == 1, "column definition issue")
        variants += 1
        summary["schema_mismatch_detected"] += 1
        trigger_sql = _inject_schema_sql(
            ws, runtime_base, "trigger-definition", "trigger", "local_auto_followup_delivery",
            lambda sql: (
                "CREATE TRIGGER local_auto_followup_delivery AFTER UPDATE OF status ON proactive_events "
                "WHEN NEW.reason='memory_auto_followup' BEGIN SELECT 1; END"
            ),
        )
        report_trigger = _audit_expect(ws, trigger_sql, classification="schema_mismatch", structure_valid=False)
        _expect(report_trigger["structure_issues"].get("trigger_definition_mismatch") == 1, "trigger mismatch issue")
        variants += 1
        summary["schema_mismatch_detected"] += 1
        pure_index = _mutate_database(
            ws, runtime_base, "pure-index-definition",
            [
                ("DROP INDEX memory_experience_scope", ()),
                ("CREATE INDEX memory_experience_scope ON experience_sources(owner_id,character_id,source_event_id)", ()),
            ],
        )
        report_pure_index = _audit_expect(ws, pure_index, classification="schema_mismatch", structure_valid=False)
        _expect(report_pure_index["structure_issues"].get("index_definition_mismatch") == 1, "pure index mismatch issue")
        variants += 1
        summary["schema_mismatch_detected"] += 1
        checks["column_order_definition_and_trigger_changes_classified"] = True
        # forged and unknown versions
        v24 = _create_pure_database_ws(ws, "pure-v24-forge", 24)
        forged_up = _mutate_database(ws, v24, "forged-up", [], user_version=25)
        report_forged_up = _audit_expect(
            ws, forged_up, classification="version_mismatch",
            structure_valid=False, runtime_initialized=False,
        )
        _expect(report_forged_up["structure_issues"].get("forged_user_version") == 1, "forged up issue")
        variants += 1
        summary["version_mismatch_detected"] += 1
        forged_down = _mutate_database(ws, runtime_base, "forged-down", [], user_version=24)
        report_forged_down = _audit_expect(
            ws, forged_down, classification="version_mismatch",
            structure_valid=False, runtime_initialized=False,
        )
        _expect(report_forged_down["structure_issues"].get("forged_user_version") == 1, "forged down issue")
        variants += 1
        summary["version_mismatch_detected"] += 1
        unknown_version = _mutate_database(ws, runtime_base, "unknown-version", [], user_version=26)
        report_unknown_version = _audit_expect(
            ws, unknown_version, classification="unknown_version",
            structure_valid=False, runtime_initialized=False,
        )
        _expect(
            report_unknown_version["structure_issues"].get("user_version_out_of_reference") == 1,
            "unknown version issue",
        )
        variants += 1
        summary["unknown_version_detected"] += 1
        malformed = _write_synthetic_bytes(
            ws, "malformed.sqlite3", b"synthetic-not-a-sqlite-database" * 8
        )
        report_malformed = _audit_expect(
            ws, malformed, classification="unknown_schema",
            structure_valid=False, runtime_initialized=False,
        )
        _expect(
            report_malformed["integrity_check_ok"] is False
            and report_malformed["structure_issues"].get("schema_unreadable", 0) >= 1,
            "malformed schema report",
        )
        variants += 1
        summary["unknown_schema_detected"] += 1
        checks["forged_and_unknown_user_version_classified"] = True
        # real foreign_key_check failure
        fk_bad = _mutate_database(
            ws, runtime_base, "fk-violation",
            [(
                "INSERT INTO conversation_history(seq,operation,entry_key,kind,source) "
                "VALUES(999,'missing-op-synthetic','user:x','user','core')",
                (),
            )],
            foreign_keys=False,
        )
        report_fk = _audit_expect(
            ws, fk_bad, classification="runtime_a94_complete",
            structure_valid=True, runtime_initialized=True,
            integrity_check_ok=True, foreign_key_check_ok=False,
            compatible=False, compatible_a94_runtime=False,
        )
        _expect(report_fk["foreign_key_violation_count"] >= 1, "fk violation count")
        variants += 1
        summary["foreign_key_violation_detected"] += 1
        # real integrity_check failure (corrupt a non-schema b-tree page)
        integrity_bad = _copy_database(ws, runtime_base, "integrity-violation")
        raw = bytearray(integrity_bad.read_bytes())
        page_size = int.from_bytes(raw[16:18], "big") or 4096
        if page_size < 512:
            page_size = 4096
        offset = page_size
        if offset + 80 >= len(raw):
            offset = max(100, len(raw) // 2)
        for i in range(offset, min(offset + 80, len(raw))):
            raw[i] ^= 0xFF
        integrity_bad.write_bytes(bytes(raw))
        report_integrity = audit_database_file(ws, integrity_bad)
        _expect(
            report_integrity["ok"] is False
            and report_integrity["integrity_check_ok"] is False
            and report_integrity["compatible"] is False
            and report_integrity["source_unchanged"] is True,
            "integrity failure not fail-closed",
        )
        variants += 1
        summary["integrity_failure_detected"] += 1
        checks["real_integrity_and_foreign_key_checks_fail_closed"] = True
        protected_ok = all(cd.sha256_file(path) == sha for path, sha in protected)
        _expect(protected_ok and _sidecars_absent(pure_base) and _sidecars_absent(runtime_base), "source changed")
        summary["protected_sources_unchanged"] = 3
        checks["failed_audits_preserve_source_and_existing_results"] = True
        d02_catalog = md.load_migration_catalog()
        d02_fp, _ = md._reference_info(d02_catalog, 25)
        _expect(d02_fp == build_schema_reference(25)["fingerprint"], "d02 schema fingerprint drift")
        _expect(verify_reference()["migration_catalog_verified"] is True, "legacy manifest drift")
        summary["legacy_checks_passed"] = 2
        checks["legacy_entrypoints_and_manifest_unchanged"] = True
        summary["structural_variants_audited"] = variants
        _expect(variants == 22, "structural variant count")
    finally:
        checks["cleanup_ok"] = _cleanup_workspace(ws)
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _cleanup_workspace(ws: Workspace) -> bool:
    try:
        if os.path.lexists(ws.root):
            ws.cleanup()
        return not os.path.lexists(ws.root)
    except Exception:
        return False


def _augment_second_scope_valid(conn: sqlite3.Connection, owner_id: str, owner_actor_id: str) -> None:
    conn.execute(
        "INSERT INTO characters(id,owner_id,state,permission_version,created_at) "
        "VALUES('char-beta-synthetic',?,'active',1,1730000002000)",
        (owner_id,),
    )
    conn.execute(
        "INSERT INTO actors(id,owner_id,character_id,kind) "
        "VALUES('actor-beta-character',?,'char-beta-synthetic','character')",
        (owner_id,),
    )
    conn.execute(
        "INSERT INTO conversations(id,owner_id,character_id,state,version,created_at,title,"
        "metadata_revision,context_generation,context_boundary) "
        "VALUES('conv-beta-synthetic',?,'char-beta-synthetic','active',1,1730000002001,"
        "'合成第二对话',1,1,0)",
        (owner_id,),
    )
    seq = int(conn.execute("SELECT coalesce(max(seq),0) FROM conversation_history").fetchone()[0])
    conn.execute(
        "INSERT INTO operations(id,input,fixture_point,fixture_call) "
        "VALUES('op-beta-synthetic','合成第二请求',NULL,NULL)"
    )
    conn.execute(
        "INSERT INTO conversation_turns(id,operation,owner_id,character_id,conversation_id,"
        "interrupt,context_session,withdrawn_at,context_generation) "
        "VALUES('turn-beta-synthetic','op-beta-synthetic',?,'char-beta-synthetic',"
        "'conv-beta-synthetic',0,NULL,NULL,1)",
        (owner_id,),
    )
    conn.execute(
        "INSERT INTO conversation_history(seq,operation,entry_key,kind,source,native_session,"
        "native_id,native_seq,content,state) VALUES(?, 'op-beta-synthetic','user:beta','user',"
        "'core',NULL,NULL,NULL,'合成第二请求',NULL)",
        (seq + 1,),
    )
    conn.execute(
        "INSERT INTO experience_sources(source_event_id,message_id,history_seq,operation,"
        "owner_id,character_id,actor_id,subject_actor_id,conversation_id,turn_id,occurred_at,"
        "received_at,timestamp_source) VALUES('evt-beta-synthetic','msg-beta-synthetic',?,"
        "'op-beta-synthetic',?,'char-beta-synthetic',?,NULL,'conv-beta-synthetic',"
        "'turn-beta-synthetic',1730000002002,1730000002003,'core_received')",
        (seq + 1, owner_id, owner_actor_id),
    )
    conn.execute(
        "INSERT INTO turns(operation,session,state) "
        "VALUES('op-beta-synthetic','local-control','completed')"
    )
    conn.execute("INSERT INTO messages(operation,text) VALUES('op-beta-synthetic','')")
    conn.execute(
        "INSERT INTO conversation_history(seq,operation,entry_key,kind,source,native_session,"
        "native_id,native_seq,content,state) VALUES(?, 'op-beta-synthetic',"
        "'terminal:completed','terminal','core','local-control',NULL,NULL,NULL,'completed')",
        (seq + 2,),
    )
    conn.execute(
        "INSERT INTO memory_subjects(owner_id,character_id,id,kind,actor_id,label,created_at) "
        "VALUES(?, 'char-beta-synthetic','actor-beta-character','character',"
        "'actor-beta-character',NULL,1730000002004)",
        (owner_id,),
    )
    conn.execute(
        "INSERT INTO memory_evidence(id,owner_id,character_id,source_event_id,"
        "permission_version,visibility_scope,granted_by,granted_at) "
        "VALUES('ev-beta-synthetic',?,'char-beta-synthetic','evt-beta-synthetic',1,"
        "'character_private',?,1730000002005)",
        (owner_id, owner_actor_id),
    )
    conn.execute(
        "INSERT INTO memory_items(id,owner_id,character_id,subject_actor_id,memory_type,"
        "topic,visibility_scope) VALUES('mem-beta-synthetic',?,'char-beta-synthetic',"
        "'actor-beta-character','fact','preference.drink','character_private')",
        (owner_id,),
    )
    conn.execute(
        "INSERT INTO memory_reviews(id,owner_id,character_id,request_key,request_hash,"
        "candidate_id,memory_id,action,result,created_by,created_at) "
        "VALUES('review-beta-synthetic',?,'char-beta-synthetic','req-beta','hash-beta',NULL,"
        "'mem-beta-synthetic','accept','{\"ok\":true}',?,1730000002006)",
        (owner_id, owner_actor_id),
    )
    conn.execute(
        "INSERT INTO memory_versions(owner_id,character_id,memory_id,version,content,"
        "sensitivity,permission_version,occurred_at,received_at,valid_from,valid_until,"
        "confidence,importance,status,change_reason,review_id,created_by,created_at) "
        "VALUES(?,'char-beta-synthetic','mem-beta-synthetic',1,'合成第二有效记忆','ordinary',1,"
        "1730000002005,1730000002006,1730000002005,NULL,0.8,0.7,'active','accepted',"
        "'review-beta-synthetic',?,1730000002006)",
        (owner_id, owner_actor_id),
    )
    conn.execute(
        "INSERT INTO memory_source_links(owner_id,character_id,memory_id,version,evidence_id) "
        "VALUES(?,'char-beta-synthetic','mem-beta-synthetic',1,'ev-beta-synthetic')",
        (owner_id,),
    )


def _scenario_business(owned_workspaces: list[Path]) -> dict[str, Any]:
    name = "v25_legal_state_local_control_business_relations_and_corruption"
    checks, summary = _new_scenario(name)
    ws = Workspace.create()
    owned_workspaces.append(ws.root)
    protected: list[tuple[Path, str]] = []
    try:
        base = _create_v25_fixture_database(ws, "legal-runtime", runtime=True)
        sentinel = _create_json_sentinel(ws, "existing-business-result.json", {"preserve": "synthetic"})
        protected.extend([(base, cd.sha256_file(base)), (sentinel, cd.sha256_file(sentinel))])
        report = _audit_expect(
            ws, base, classification="runtime_a94_complete", ok=True,
            structure_valid=True, runtime_initialized=True,
            integrity_check_ok=True, foreign_key_check_ok=True,
            business_checked=True, business_ok=True,
            schema_fingerprint_matches_runtime=True,
        )
        _expect(report["business_violations"] == {}, "legal business violations")
        _expect(report["business_checks_total"] == len(BUSINESS_CHECKS) == 18, "business check count")
        summary["legal_state_reports_ok"] = 1
        summary["business_relation_checks_passed"] = report["business_checks_total"]
        checks["v25_nonempty_legal_state_passes_all_checks"] = True
        # inspect local-control completed silent shape and supporting rows
        conn = cd.connect_readonly(base, timeout=SQLITE_TIMEOUT_SECONDS)
        try:
            turn = conn.execute(
                "SELECT session,state,message FROM turns WHERE operation='op-local-silent'"
            ).fetchone()
            terminals = conn.execute(
                "SELECT entry_key,kind,state FROM conversation_history "
                "WHERE operation='op-local-silent' AND kind='terminal'"
            ).fetchall()
            assistants = conn.execute(
                "SELECT count(*) FROM conversation_history "
                "WHERE operation='op-local-silent' AND kind='assistant'"
            ).fetchone()[0]
            queued = conn.execute(
                "SELECT count(*) FROM queue WHERE operation='op-local-silent'"
            ).fetchone()[0]
            _expect(
                tuple(turn) == ("local-control", "completed", None)
                and [tuple(r) for r in terminals] == [("terminal:completed", "terminal", "completed")]
                and assistants == 0
                and queued == 0,
                "local-control silent shape mismatch",
            )
            scope_row = conn.execute(
                "SELECT q.conversation_id,q.context_generation,q.context_session,q.withdrawn_at,"
                "d.context_generation,d.state,h.entry_key,h.kind,e.occurred_at,e.received_at "
                "FROM conversation_turns q JOIN conversations d ON d.id=q.conversation_id "
                "JOIN conversation_history h ON h.operation=q.operation AND h.kind='user' "
                "JOIN experience_sources e ON e.turn_id=q.id "
                "WHERE q.operation='op-local-silent'"
            ).fetchone()
            expires_row = conn.execute(
                "SELECT p.expires_at,i.expires_at FROM local_auto_followup_plans p "
                "JOIN local_auto_followup_items i USING(owner_id,character_id,plan_key) "
                "WHERE p.plan_key='plan-local' AND i.position=1"
            ).fetchone()
            _expect(
                tuple(scope_row) == (
                    "conv-local-silent", 1, None, None, 1, "active",
                    "user", "user", 1730000001001, 1730000001001,
                )
                and tuple(expires_row) == (
                    1730000001300 + 604800000,
                    1730000001300 + 604800000,
                ),
                "local-control key/state/expiry alignment mismatch",
            )
            tombstone = conn.execute("SELECT count(*) FROM memory_tombstones").fetchone()[0]
            suppressed = conn.execute("SELECT count(*) FROM memory_suppressed_sources").fetchone()[0]
            revoked = conn.execute(
                "SELECT count(*) FROM perception_grants WHERE status='revoked'"
            ).fetchone()[0]
            proactive = conn.execute(
                "SELECT count(*) FROM proactive_followups"
            ).fetchone()[0]
            plan_item = conn.execute(
                "SELECT (SELECT count(*) FROM local_auto_followup_plans),"
                "(SELECT count(*) FROM local_auto_followup_items)"
            ).fetchone()
            _expect(
                tombstone == 1 and suppressed == 1 and revoked == 1
                and proactive >= 1 and tuple(plan_item) == (1, 1),
                "legal fixture relations mismatch",
            )
        finally:
            conn.close()
        summary["local_control_silent_accepted"] = 1
        summary["tombstone_revocation_proactive_checks"] = 4
        checks["local_control_completed_silent_shape_not_rejected"] = True
        checks["memory_tombstone_revocation_and_proactive_relations_pass"] = True
        # generalization: valid extra scope/rows with new IDs still pass
        generalized = _mutate_database(
            ws, base, "legal-generalized",
            [],
        )
        conn = sqlite3.connect(str(generalized), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            owner_id, owner_actor_id = _auth_owner_ids(conn)
            conn.execute("BEGIN IMMEDIATE")
            _augment_second_scope_valid(conn, owner_id, owner_actor_id)
            conn.commit()
            _expect(
                [tuple(r) for r in conn.execute("PRAGMA integrity_check").fetchall()] == [("ok",)]
                and not conn.execute("PRAGMA foreign_key_check").fetchall(),
                "generalized fixture health",
            )
        finally:
            conn.close()
        gen_report = _audit_expect(
            ws, generalized, classification="runtime_a94_complete", ok=True,
            structure_valid=True, runtime_initialized=True,
            business_checked=True, business_ok=True,
        )
        _expect(gen_report["business_violations"] == {}, "generalized business failed")
        summary["generalized_extra_rows_checks"] = 1
        checks["relational_audit_generalizes_beyond_fixed_rows"] = True
        owner_probe = cd.connect_readonly(base, timeout=SQLITE_TIMEOUT_SECONDS)
        try:
            owner_id = str(owner_probe.execute("SELECT id FROM owners").fetchone()[0])
        finally:
            owner_probe.close()
        variants = 0
        # 非空主动跟进关联行：原触发器更新至终态，清理投递事件后重开仍接受回执并保留全部明细
        linked = _setup_linked_followup_event(ws, base, "legal-linked-event")
        linked_report = _audit_expect(
            ws, linked, classification="runtime_a94_complete", ok=True,
            structure_valid=True, runtime_initialized=True,
            business_checked=True, business_ok=True,
        )
        _expect(linked_report["business_violations"] == {}, "linked followup event invalid")
        before_item, before_plan, before_events, before_items = _followup_item_snapshot(linked)
        _expect(
            before_item[0] == "evt-auto-follow"
            and before_item[2] == "suppressed"
            and before_item[3] == "user_interaction"
            and before_events == 1
            and before_items == 1,
            "linked followup event shape mismatch",
        )
        pruned = _mutate_database(
            ws, linked, "legal-pruned-event",
            [("DELETE FROM proactive_events WHERE event_id=?", ("evt-auto-follow",))],
        )
        pruned_report = _audit_expect(
            ws, pruned, classification="runtime_a94_complete", ok=True,
            structure_valid=True, runtime_initialized=True,
            business_checked=True, business_ok=True,
        )
        _expect(pruned_report["business_violations"] == {}, "pruned followup receipt rejected")
        after_item, after_plan, after_events, after_items = _followup_item_snapshot(pruned)
        _expect(
            after_item == before_item
            and after_plan == before_plan
            and after_events == 0
            and after_items == before_items == 1,
            "pruned followup receipt details changed",
        )
        summary["pruned_followup_receipts_accepted"] = 1
        summary["pruned_followup_receipt_details_preserved"] = 1
        # 事件仍在但错归属/错原因/与回执不一致时仍拒绝
        general_linked = _setup_linked_followup_event(
            ws, generalized, "generalized-linked-event"
        )
        _expect(
            _audit_expect(
                ws, general_linked, classification="runtime_a94_complete", ok=True,
                business_checked=True, business_ok=True,
            )["business_violations"] == {},
            "generalized linked event invalid",
        )
        mismatched = [
            (
                "wrong-scope",
                general_linked,
                "UPDATE proactive_events SET owner_id=?,character_id='char-beta-synthetic',"
                "conversation_id='conv-beta-synthetic' WHERE event_id='evt-auto-follow'",
                (owner_id,),
            ),
            (
                "wrong-reason",
                linked,
                "UPDATE proactive_events SET reason='memory_followup' "
                "WHERE event_id='evt-auto-follow'",
                (),
            ),
            (
                "mismatched-receipt",
                linked,
                "UPDATE proactive_events SET displayed_at=displayed_at+1 "
                "WHERE event_id='evt-auto-follow'",
                (),
            ),
        ]
        for idx, (label, source, sql, params) in enumerate(mismatched):
            bad_event = _mutate_database(ws, source, f"corrupt-followup-{idx}", [(sql, params)])
            bad_event_report = audit_database_file(ws, bad_event)
            _expect(
                bad_event_report["ok"] is False
                and bad_event_report["classification"] == "runtime_a94_complete"
                and bad_event_report["integrity_check_ok"] is True
                and bad_event_report["foreign_key_check_ok"] is True
                and bad_event_report["business_checked"] is True
                and bad_event_report["business_ok"] is False
                and "local_auto_followup_relation" in bad_event_report["business_violations"],
                "mismatched existing followup event not detected",
            )
            _expect(
                bad_event_report["source_unchanged"] is True
                and bad_event_report["sidecars_absent"] is True,
                "mismatched followup audit source changed",
            )
            variants += 1
            summary["mismatched_followup_event_variants_detected"] += 1
        checks["proactive_receipt_pruning_and_event_consistency"] = True
        # corruption variants (4 cross-scope/dependency, 3 terminal/local-control)
        # cross-character actor scope: mutate created_by to another character's actor
        cross_actor = _mutate_database(
            ws, generalized, "corrupt-cross-actor",
            [(
                "UPDATE memory_versions SET created_by='actor-beta-character' "
                "WHERE memory_id='mem-active' AND version=2",
                (),
            )],
        )
        actor_report = audit_database_file(ws, cross_actor)
        _expect(
            actor_report["ok"] is False
            and actor_report["classification"] == "runtime_a94_complete"
            and actor_report["integrity_check_ok"] is True
            and actor_report["foreign_key_check_ok"] is True
            and actor_report["business_checked"] is True
            and actor_report["business_ok"] is False
            and "memory_actor_scope" in actor_report["business_violations"],
            "cross-actor corruption not detected",
        )
        _expect(actor_report["source_unchanged"] is True and actor_report["sidecars_absent"] is True, "bad source")
        variants += 1
        summary["cross_scope_corruption_variants_detected"] += 1
        cross_variants = [
            (
                "tombstone-review",
                [
                    (
                        "UPDATE memory_tombstones SET review_id='review-accept' "
                        "WHERE memory_id='mem-forgotten'",
                        (),
                    )
                ],
                "tombstone_review_relation",
            ),
            (
                "tombstone-invalidation",
                [
                    (
                        "DELETE FROM memory_invalidations WHERE memory_id='mem-forgotten' "
                        "AND reason='forgotten'",
                        (),
                    )
                ],
                "tombstone_invalidation_relation",
            ),
            (
                "memory-active",
                [
                    (
                        "UPDATE memory_versions SET status='historical' "
                        "WHERE memory_id='mem-active' AND version=2",
                        (),
                    )
                ],
                "memory_active_version",
            ),
        ]
        owner_id = ""
        conn_ro = cd.connect_readonly(base, timeout=SQLITE_TIMEOUT_SECONDS)
        try:
            owner_id = str(conn_ro.execute("SELECT id FROM owners").fetchone()[0])
        finally:
            conn_ro.close()
        for idx, (label, sqls, expected_code) in enumerate(cross_variants):
            statements = [
                (sql, tuple(owner_id if p == "__OWNER__" else p for p in params))
                for sql, params in sqls
            ]
            bad = _mutate_database(ws, base, f"corrupt-cross-{idx}", statements)
            bad_report = audit_database_file(ws, bad)
            _expect(
                bad_report["ok"] is False
                and bad_report["classification"] == "runtime_a94_complete"
                and bad_report["integrity_check_ok"] is True
                and bad_report["foreign_key_check_ok"] is True
                and bad_report["business_checked"] is True
                and bad_report["business_ok"] is False
                and expected_code in bad_report["business_violations"],
                "cross-scope corruption not detected",
            )
            _expect(bad_report["source_unchanged"] is True and bad_report["sidecars_absent"] is True, "bad source")
            variants += 1
            summary["cross_scope_corruption_variants_detected"] += 1
        term_variants = [
            (
                "queue-local-control",
                [
                    (
                        "INSERT INTO queue(position,operation) VALUES("
                        "(SELECT coalesce(max(position),0)+1 FROM queue),'op-local-silent')",
                        (),
                    )
                ],
                "queue_terminal_local_control_relation",
            ),
            (
                "remove-terminal",
                [
                    (
                        "DELETE FROM conversation_history WHERE operation='op-local-silent' "
                        "AND kind='terminal'",
                        (),
                    )
                ],
                "turn_terminal_relation",
            ),
            (
                "terminal-state",
                [
                    (
                        "UPDATE conversation_history SET state='failed' WHERE seq=4 "
                        "AND operation='op-hist-2' AND kind='terminal'",
                        (),
                    )
                ],
                "terminal_receipt_relation",
            ),
        ]
        for idx, (label, sqls, expected_code) in enumerate(term_variants):
            bad = _mutate_database(ws, base, f"corrupt-term-{idx}", sqls)
            bad_report = audit_database_file(ws, bad)
            _expect(
                bad_report["ok"] is False
                and bad_report["classification"] == "runtime_a94_complete"
                and bad_report["business_checked"] is True
                and bad_report["business_ok"] is False
                and expected_code in bad_report["business_violations"],
                "termination corruption not detected",
            )
            variants += 1
            summary["termination_corruption_variants_detected"] += 1
        summary["corruption_variants_detected"] = variants
        _expect(variants == 10, "corruption variant count")
        checks["cross_scope_memory_and_source_corruptions_detected"] = True
        checks["terminal_queue_and_local_control_dependency_corruptions_detected"] = True
        protected_ok = all(cd.sha256_file(path) == sha for path, sha in protected)
        _expect(protected_ok and _sidecars_absent(base), "business source changed")
        summary["source_preservation_checks"] = 3
        checks["audit_failures_do_not_change_source_or_existing_results"] = True
    finally:
        checks["cleanup_ok"] = _cleanup_workspace(ws)
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _summary_success_valid(name: str, summary: dict[str, int]) -> bool:
    expected: dict[str, dict[str, int]] = {
        SCENARIO_NAMES[0]: {
            "reference_versions_verified": 6,
            "manifest_hash_checks": 2,
            "a94_source_hashes_verified": 1,
            "pure_sql_fingerprints_verified": 6,
            "runtime_indexes_expected": 2,
            "runtime_indexes_exact": 2,
            "runtime_descriptor_fields_verified": 15,
            "pure_baseline_not_runtime_initialized": 1,
            "runtime_reports_complete": 1,
            "deterministic_reuse_checks": 2,
        },
        SCENARIO_NAMES[1]: {
            "structural_variants_audited": 22,
            "runtime_partial_detected": 1,
            "runtime_abnormal_detected": 5,
            "schema_missing_detected": 2,
            "schema_extra_detected": 4,
            "schema_mismatch_detected": 4,
            "version_mismatch_detected": 2,
            "unknown_version_detected": 1,
            "unknown_schema_detected": 1,
            "foreign_key_violation_detected": 1,
            "integrity_failure_detected": 1,
            "protected_sources_unchanged": 3,
            "legacy_checks_passed": 2,
        },
        SCENARIO_NAMES[2]: {
            "legal_state_reports_ok": 1,
            "local_control_silent_accepted": 1,
            "tombstone_revocation_proactive_checks": 4,
            "business_relation_checks_passed": 18,
            "generalized_extra_rows_checks": 1,
            "pruned_followup_receipts_accepted": 1,
            "pruned_followup_receipt_details_preserved": 1,
            "mismatched_followup_event_variants_detected": 3,
            "cross_scope_corruption_variants_detected": 4,
            "termination_corruption_variants_detected": 3,
            "corruption_variants_detected": 10,
            "source_preservation_checks": 3,
        },
    }
    return summary == expected.get(name)


def _scenario_failure(name: str) -> dict[str, Any]:
    checks = {key: False for key in SCENARIO_CHECKS[name]}
    summary = {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]}
    return {"passed": False, "checks": checks, "summary": summary}


def validate_app_schema_audit_report(report: Any) -> None:
    keys = {
        "format", "format_version", "synthetic_only", "test_only", "status",
        "scenarios", "redaction_policy", "cleanup", "duration_ms", "limits",
    }
    if type(report) is not dict or set(report) != keys:
        raise AppSchemaAuditError("report fields invalid")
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
        raise AppSchemaAuditError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise AppSchemaAuditError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise AppSchemaAuditError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise AppSchemaAuditError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise AppSchemaAuditError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise AppSchemaAuditError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if not _is_nonneg_int(summary[key]):
                raise AppSchemaAuditError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise AppSchemaAuditError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise AppSchemaAuditError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise AppSchemaAuditError("report cleanup invalid")
    if report["status"] != (
        "ok" if all_passed and cleanup["workspace_removed"] else "failed"
    ):
        raise AppSchemaAuditError("report status mismatch")
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    raw_tokens = (
        "owner-alpha", "character-alpha", "owner-", "char-", "conv-", "mem-",
        "evt-", "op-", "secret-", "aetheria_m0", "history_search_", "SELECT ",
        "CREATE ", "sqlite", "synthetic-not", "synthetic-sentinel",
    )
    if (
        "/" in serialized or "\\" in serialized or "\x00" in serialized
        or any(ord(ch) < 32 for ch in serialized)
        or any(token in serialized for token in raw_tokens)
    ):
        raise AppSchemaAuditError("report contains raw content or path")


def _failure_report() -> dict[str, Any]:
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


def run_app_schema_audit_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        (SCENARIO_NAMES[0], _scenario_reference),
        (SCENARIO_NAMES[1], _scenario_structural),
        (SCENARIO_NAMES[2], _scenario_business),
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
    validate_app_schema_audit_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_app_schema_audit_drill.py",
        prune=lambda: cd.prune_runtime_root(RUNTIME_DIR),
    )


class _SanitizedArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliUsageError("invalid arguments")


def build_parser() -> argparse.ArgumentParser:
    parser = _SanitizedArgumentParser(
        allow_abbrev=False,
        description=(
            "D32 A 系列应用数据结构兼容性只读审计演练；仅本地自建合成工作区，"
            "无外部路径或任意命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D32 结构兼容性审计 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D32 专项单元测试"
    )
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    try:
        args = build_parser().parse_args(args_list)
    except CliUsageError:
        report = _failure_report()
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
        return 2
    if args.command == "test":
        if getattr(args, "json", False):
            return cd.run_unittest_cli(
                HERE,
                "test_app_schema_audit_drill.py",
                prune=lambda: cd.prune_runtime_root(RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_app_schema_audit_drill()
    except Exception:
        report = _failure_report()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
