#!/usr/bin/env python3
"""D34 完整个人资料备份与隔离恢复演练（仅合成 v25 资料与合成资源替身）。

只读静态核对 A 线 e04de671 的 v25 数据结构与仓库角色/资源清单契约；使用 D02
固定迁移 SQL 001..025、D32 结构/业务只读审计与 D33 受控工作区/无覆盖文件发布
辅助，在本轮工具自建 `.runtime/sch-*` 工作区中提供：
- 多角色、共享依赖、v25 纯 SQL/runtime 索引合成资料及合成外部资源包；
- SQLite backup API 一致快照（含已提交 WAL、不含未提交事务）、资源/DB 采集变更检测；
- 完整归档（DB 快照 + 逐表逐列/哈希 + 资源包/绑定清单 + 水印 + 脱敏预览边界）；
- 源库/源资源不可用后仅凭归档恢复到全新隔离工作区，逐表逐列与资源字节核对、
  D32 审计/完整性/外键与脱敏预览；缺少可信最新水位保持隔离、永不离线激活；
- 缺漏/多余/错绑/损坏/混包/链接逃逸/旁文件/空间不足/中断/发布竞争拒绝与安全清理。

不实现或臆造备份加密、恢复密钥、角色导出或 A 线策略；凭据、设备私钥、OS 权限、
DSH profile 与配对密钥不进入归档；产物仅为合成验证证据，不代表产品激活/RPO/RTO。
"""
from __future__ import annotations

import argparse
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
import unicodedata
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import migration_drill as md  # noqa: E402
import app_schema_audit_drill as d32  # noqa: E402
import historical_migration_drill as d33  # noqa: E402

RUNTIME_DIR = HERE / ".runtime"
REFERENCE_MANIFEST_PATH = HERE / "profile_backup_reference_manifest.json"
REFERENCE_MANIFEST_SHA256 = "a2dc27ddc9693139afde4dbcd468d93980fccddf549de4876a3abff698f5d15c"
A_LINE_COMMIT = "e04de671fca0961a0f0e6965db975058d27978b7"
A94_SCHEMA_COMMIT = "ba770e6bdaa7450894c1a955e8fd58af5f41fa7e"
SCHEMA_VERSION = 25
ARCHIVE_FORMAT = "u-aetheria.profile-backup-archive-v1"
ARCHIVE_VERSION = 1
REPORT_FORMAT = "u-aetheria.profile-backup-report-v1"
REPORT_VERSION = 1
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
POLICY_NAME = "synthetic_local_test_only_no_encryption_no_activation"
SAFE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SAFE_KEY_RE = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,95}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
UUID_HEX_RE = re.compile(r"^[0-9a-f]{32}$")
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$")
SQLITE_TIMEOUT_SECONDS = 0.5
SPACE_COPIES = 4
SPACE_HEADROOM_BYTES = 1024 * 1024
MAX_PACKAGE_FILES = 2048
MAX_FILE_BYTES = 100663296
MAX_PACKAGE_BYTES = 402653184
ALLOWED_MEDIA_EXT = (".json", ".moc3", ".png", ".jpg", ".jpeg")
ALLOWED_TARGETS = ("ios-simulator-local", "macos-local", "test")
SENSITIVE_PATH_TOKENS = (
    "credential", "secret", "private_key", "private-key", "token", "pairing",
)
EXCLUDED_CATEGORIES = (
    "credentials",
    "provider_api_keys",
    "refresh_tokens",
    "device_private_keys",
    "os_permissions",
    "dsh_profile",
    "device_pairings",
)
DATA_CATEGORIES = (
    "characters_and_profiles",
    "persona_history",
    "conversation_history",
    "memories_sources_and_tombstones",
    "relationships",
    "permission_revocation_watermarks",
    "external_profile_resources",
)
PACKAGE_MANIFEST_KEYS = frozenset({
    "schema", "package_id", "package_version", "publisher", "entrypoints",
    "files", "size", "dependencies", "runtime_compatibility",
    "platform_compatibility", "capabilities", "license", "rights_evidence",
    "distribution_targets", "content_rating",
})
ARCHIVE_MANIFEST_KEYS = frozenset({
    "format", "format_version", "archive_id", "exported_at", "synthetic_only",
    "schema_version", "a_line_reference", "version_info", "host_instance_id",
    "scope", "character_versions", "database", "resources", "watermarks",
    "missing_dependencies",
})
VERSION_INFO = {
    "application_version": {"status": "not_applicable_synthetic_workspace", "value": None},
    "core_version": {"status": "not_applicable_synthetic_workspace", "value": None},
    "api_version": {"status": "not_applicable_synthetic_workspace", "value": None},
    "dsh_version": {"status": "not_applicable_synthetic_workspace", "value": None},
    "profile_fixture_version": {"status": "synthetic_fixture_contract", "value": "D34-profile-fixture-1"},
    "version_probe_performed": False,
}
VERSION_INFO_KEYS = frozenset(VERSION_INFO)
CHARACTER_VERSION_KEYS = frozenset({
    "character_id", "profile_version", "persona_versions", "latest_persona_version",
})
SYNTHETIC_CAPABILITY_KEYS = frozenset({
    "synthetic_fixture", "outfit_id", "mapping_version",
})
DATABASE_MANIFEST_KEYS = frozenset({
    "path", "sha256", "size_bytes", "schema_version", "structure_mode",
    "schema_fingerprint", "row_digest", "table_count", "tables",
    "integrity_check", "foreign_key_check", "wal_consistent_snapshot",
    "journal_mode_normalized",
})
TABLE_ENTRY_KEYS = frozenset({"name", "columns", "row_count", "rows_sha256"})
RESOURCES_MANIFEST_KEYS = frozenset({
    "packages", "bindings", "package_count", "file_count", "total_bytes",
    "shared_package_refs",
})
BINDING_KEYS = frozenset({
    "character_id", "profile_version", "model_ref", "outfit_ref",
    "outfit_generation", "active_binding_generation", "active_outfit_id",
    "active_package_id", "active_package_version", "active_entry_route",
    "active_digest", "active_mapping_version", "active_selection_id",
})
WATERMARK_KEYS = frozenset({
    "tombstone_max_seq", "tombstone_count", "tombstone_by_character",
    "suppressed_source_rows", "revoked_perception_grant_rows",
    "revoked_perception_grant_max_version",
    "granted_or_paused_perception_grant_rows", "memory_review_max_seq",
})
SCOPE_KEYS = frozenset({
    "kind", "owner_ids", "character_ids", "data_categories",
    "excluded_categories",
})
A_LINE_REFERENCE_KEYS = frozenset({
    "a_line_commit", "a94_schema_commit", "store_version",
})
SCENARIO_NAMES = (
    "profile_full_backup_isolated_restore_pure_wal",
    "profile_runtime_index_backup_restore_preview_and_quarantine",
    "profile_backup_rejections_integrity_and_publish_competition",
)
SCENARIO_CHECKS = {
    SCENARIO_NAMES[0]: (
        "reference_manifest_and_a_line_contract_verified",
        "pure_v25_multi_role_fixture_and_resource_closure_verified",
        "wal_consistent_snapshot_committed_only",
        "archive_manifest_hash_database_and_resources_verified",
        "source_db_and_resources_unavailable_fresh_workspace_restore",
        "restored_tables_columns_resources_bytes_and_d32_audit_match",
        "sanitized_preview_quarantined_no_offline_activation",
        "archive_version_info_persona_profile_and_historical_binding_verified",
        "cleanup_ok",
    ),
    SCENARIO_NAMES[1]: (
        "runtime_v25_multi_role_fixture_and_shared_resources_verified",
        "runtime_archive_and_restored_d32_runtime_audit_verified",
        "runtime_source_unavailable_fresh_workspace_restore_verified",
        "preview_missing_trusted_watermark_quarantined",
        "preview_trusted_newer_tombstone_and_revocation_quarantined",
        "preview_trusted_equal_still_no_offline_activation",
        "preview_older_mixed_digest_equal_and_newer_watermarks_identifiable_quarantined",
        "all_watermark_variants_restored_isolated_with_scope_merge_unverified",
        "historical_grants_not_activated_and_watermarks_not_resurrected",
        "cleanup_ok",
    ),
    SCENARIO_NAMES[2]: (
        "missing_extra_wrong_binding_corrupt_mixed_archives_rejected",
        "manifest_duplicate_nonfinite_type_and_hash_tamper_rejected",
        "path_escape_symlink_hardlink_sidecar_sensitive_file_rejected",
        "source_change_during_capture_aborted_without_publish",
        "space_insufficient_interrupted_and_partial_publish_cleanup",
        "publish_competition_preserves_late_result_and_unrelated_sidecar",
        "source_existing_results_sentinel_and_cleanup_boundaries_preserved",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    SCENARIO_NAMES[0]: (
        "pure_reference_checks",
        "pure_backup_archives_verified",
        "pure_wal_committed_snapshots_verified",
        "pure_fresh_restores_verified",
        "pure_full_table_column_row_checks",
        "pure_resource_files_byte_verified",
        "pure_binding_closure_checks",
        "pure_preview_quarantine_checks",
        "pure_d32_audits_passed",
        "pure_source_unavailable_checks",
        "pure_persona_profile_version_checks",
    ),
    SCENARIO_NAMES[1]: (
        "runtime_archives_verified",
        "runtime_fresh_restores_verified",
        "runtime_d32_runtime_audits_passed",
        "runtime_shared_package_checks",
        "runtime_missing_watermark_preview_checks",
        "runtime_newer_tombstone_preview_checks",
        "runtime_newer_revocation_preview_checks",
        "runtime_equal_watermark_preview_checks",
        "runtime_older_watermark_preview_checks",
        "runtime_mixed_watermark_preview_checks",
        "runtime_quarantined_restore_variants_verified",
        "runtime_historical_grant_no_activation_checks",
        "runtime_source_unavailable_checks",
        "runtime_persona_profile_version_checks",
    ),
    SCENARIO_NAMES[2]: (
        "negative_archive_variants",
        "negative_resource_variants",
        "negative_manifest_json_variants",
        "negative_path_link_sidecar_variants",
        "source_change_capture_variants",
        "space_preflight_failures",
        "interruption_and_partial_publish_variants",
        "publish_competition_variants",
        "protected_result_hash_checks",
        "sentinel_workspace_checks",
        "staging_sidecar_residue_checks",
    ),
}
FIXED_LIMITS = [
    "synthetic_local_v25_fixture_and_synthetic_resource_standins_only_no_real_assets_or_private_data",
    "no_encryption_or_recovery_key_format_implemented_od030_remains_open_no_offline_activation",
    "full_personal_backup_model_not_single_role_export_d35_not_diagnostic_bundle_not_product_policy",
    "sha256_manifest_checks_detect_corruption_not_signatures_no_cross_file_or_power_loss_atomicity",
]


class ProfileBackupError(Exception):
    """D34 脱敏错误基类；不外泄原始内容、路径或异常文本。"""


class SafetyBoundaryError(ProfileBackupError):
    pass


class PreflightError(ProfileBackupError):
    pass


class DiskSpaceError(PreflightError):
    pass


class SourceChangedError(PreflightError):
    pass


class ResourceError(ProfileBackupError):
    pass


class BindingConflictError(ResourceError):
    pass


class ArchiveVerificationError(ProfileBackupError):
    pass


class RestoreError(ProfileBackupError):
    pass


class CliUsageError(ProfileBackupError):
    pass


def _utc_now() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _valid_utc_timestamp(value: Any) -> bool:
    if type(value) is not str or UTC_RE.fullmatch(value) is None:
        return False
    import datetime as _dt
    try:
        parsed = _dt.datetime.fromisoformat(value[:-1] + "+00:00")
    except ValueError:
        return False
    return (
        parsed.tzinfo is not None
        and parsed.utcoffset() == _dt.timedelta(0)
        and 2000 <= parsed.year <= 9999
    )


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _strict_sha(value: Any, what: str = "sha256") -> str:
    if type(value) is not str or SHA256_RE.fullmatch(value) is None:
        raise ProfileBackupError(f"{what} invalid")
    return value


def _strict_uuid_hex(value: Any, what: str = "uuid") -> str:
    if type(value) is not str or UUID_HEX_RE.fullmatch(value) is None:
        raise BindingConflictError(f"{what} invalid")
    return value


def _expect(condition: Any, message: str) -> None:
    if condition is not True:
        raise ProfileBackupError(message)


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _safe_archive_name(name: Any) -> str:
    if type(name) is not str or SAFE_NAME_RE.fullmatch(name) is None:
        raise SafetyBoundaryError("archive or restore name invalid")
    return name


def _safe_id(value: Any, what: str = "id") -> str:
    if type(value) is not str or SAFE_ID_RE.fullmatch(value) is None:
        raise ProfileBackupError(f"{what} invalid")
    return value


def _safe_key(value: Any, what: str = "key") -> str:
    if type(value) is not str or SAFE_KEY_RE.fullmatch(value) is None:
        raise ProfileBackupError(f"{what} invalid")
    return value


def _safe_relative_path(value: Any, what: str = "resource path") -> str:
    if type(value) is not str or not value or len(value) > 512:
        raise ResourceError(f"{what} invalid")
    if value != unicodedata.normalize("NFC", value):
        raise ResourceError(f"{what} must be NFC")
    if (
        "\\" in value
        or value.startswith("/")
        or any(c in value for c in "%?#:\x00")
        or any(ord(c) < 32 for c in value)
    ):
        raise ResourceError(f"{what} unsafe")
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ResourceError(f"{what} unsafe segment")
    lower = value.lower()
    if any(token in lower for token in SENSITIVE_PATH_TOKENS):
        raise ResourceError(f"{what} sensitive or excluded")
    suffix = Path(parts[-1]).suffix.lower()
    if suffix not in ALLOWED_MEDIA_EXT:
        raise ResourceError(f"{what} extension not allowed")
    return value


def _safe_package_ref(value: Any, what: str = "package ref") -> tuple[str, str]:
    if type(value) is not str or value.count("@") != 1:
        raise BindingConflictError(f"{what} invalid")
    pkg, ver = value.split("@", 1)
    return _safe_key(pkg, what), _safe_key(ver, what)


# ---- D34 static reference manifest / A-line e04 contract ----
def _validate_reference_manifest(obj: Any) -> dict[str, Any]:
    expected_keys = {
        "format", "format_version", "synthetic_only", "a_line_commit",
        "a94_schema_commit", "store_version", "d32_reference_manifest_sha256",
        "v25_user_table_count", "v25_total_table_count_with_sqlite_sequence",
        "schema_source_files", "contract_files_sha256",
        "a_line_contract_files_sha256", "a_line_contract_checks",
        "a_line_static_facts",
        "db_resource_binding_tables", "db_resource_binding_fields",
        "production_asset_tables_in_001_025", "asset_manifest_source",
        "excluded_categories", "encryption_status", "gaps",
    }
    if type(obj) is not dict or set(obj) != expected_keys:
        raise ProfileBackupError("reference manifest fields invalid")
    expected_a_line_files = {
        "aetheria_m0/core.py",
        "aetheria_m0/identity.py",
        "aetheria_m0/outfits.py",
    }
    expected_a_line_checks = [
        "core_generation_lines_90_92_uuid4_hex",
        "identity_new_id_uuid4_hex",
        "outfits_profile_package_ticket_fields",
        "outfits_lease_selection_new_id_uuid4_hex",
        "outfits_begin_increments_generation",
        "outfits_cancel_preserves_old_active",
        "outfits_frame_retains_historical_active_binding",
        "outfits_routes_logical_and_non_ascii",
    ]
    expected_facts = {
        "core_epoch_format": "uuid4_hex_32_lowercase",
        "lease_format": "uuid4_hex_32_lowercase",
        "selection_id_format": "uuid4_hex_32_lowercase",
        "outfit_profile": "desktop-pet",
        "outfit_ticket_fields": [
            "character_id", "profile_id", "core_epoch", "lease", "outfit_id",
            "package_id", "package_version", "digest", "entry_route",
            "mapping_version", "binding_generation", "selection_id",
        ],
        "outfit_package_fields": [
            "outfit_id", "package_id", "package_version", "digest",
            "entry_route", "mapping_version",
        ],
        "routes_include_logical_non_file_routes": True,
        "routes_include_non_ascii_paths": True,
        "historical_active_binding_generation_may_be_less_than_current_generation": True,
        "backup_restore_does_not_reactivate_leases_or_activate_outfits": True,
        "d34_synthetic_mapping_only": True,
        "current_worktree_core_identity_outfits_not_used_for_a_line_reference": True,
    }
    if (
        obj["format"] != "u-aetheria.profile-backup-reference-manifest-v1"
        or type(obj["format_version"]) is not int
        or obj["format_version"] != 1
        or obj["synthetic_only"] is not True
        or obj["a_line_commit"] != A_LINE_COMMIT
        or obj["a94_schema_commit"] != A94_SCHEMA_COMMIT
        or type(obj["store_version"]) is not int
        or obj["store_version"] != SCHEMA_VERSION
        or obj["d32_reference_manifest_sha256"] != d32.REFERENCE_MANIFEST_SHA256
        or type(obj["v25_user_table_count"]) is not int
        or obj["v25_user_table_count"] != 97
        or type(obj["v25_total_table_count_with_sqlite_sequence"]) is not int
        or obj["v25_total_table_count_with_sqlite_sequence"] != 98
        or type(obj["schema_source_files"]) is not list
        or len(obj["schema_source_files"]) != 27
        or any(type(x) is not str for x in obj["schema_source_files"])
        or type(obj["contract_files_sha256"]) is not dict
        or type(obj["a_line_contract_files_sha256"]) is not dict
        or set(obj["a_line_contract_files_sha256"]) != expected_a_line_files
        or obj["a_line_contract_checks"] != expected_a_line_checks
        or obj["a_line_static_facts"] != expected_facts
        or obj["db_resource_binding_tables"] != ["character_profiles", "pet_outfits"]
        or obj["db_resource_binding_fields"] != {
            "character_profiles": ["model_ref", "outfit_ref"],
            "pet_outfits": ["active"],
        }
        or obj["production_asset_tables_in_001_025"] is not False
        or obj["excluded_categories"] != list(EXCLUDED_CATEGORIES)
        or type(obj["gaps"]) is not list
        or not obj["gaps"]
        or any(type(x) is not str or not x for x in obj["gaps"])
    ):
        raise ProfileBackupError("reference manifest values invalid")
    for mapping in (obj["contract_files_sha256"], obj["a_line_contract_files_sha256"]):
        for rel, sha in mapping.items():
            if type(rel) is not str or not rel or rel.startswith("/") or ".." in rel:
                raise ProfileBackupError("reference contract path invalid")
            if type(sha) is not str or SHA256_RE.fullmatch(sha) is None:
                raise ProfileBackupError("reference contract hash invalid")
    if set(obj["contract_files_sha256"]) != {
        "docs/operations/backup-and-restore.md",
        "docs/operations/backup-encryption-and-recovery-policy.md",
        "docs/database/data-lifecycle.md",
        "docs/database/migration-policy.md",
        "docs/database/deletion-and-propagation-matrix.md",
        "docs/database/data-dictionary.md",
        "docs/specifications/asset-pipeline.md",
        "docs/decisions/0018-avatar-assets-and-packaging.md",
        "spikes/avatar/asset-package.schema.json",
        "spikes/avatar/assets.py",
    }:
        raise ProfileBackupError("reference contract file set invalid")
    return obj


def load_reference_manifest(path: Path | str = REFERENCE_MANIFEST_PATH) -> dict[str, Any]:
    try:
        raw = Path(path).read_bytes()
        if _sha256_bytes(raw) != REFERENCE_MANIFEST_SHA256:
            raise ProfileBackupError("reference manifest hash drift")
        obj = cd.strict_json_loads(raw.decode("utf-8"))
        return _validate_reference_manifest(obj)
    except ProfileBackupError:
        raise
    except Exception as exc:
        raise ProfileBackupError("reference manifest unreadable") from exc


def _git_show_bytes(rel_path: str, commit: str = A_LINE_COMMIT) -> bytes | None:
    if type(rel_path) is not str or rel_path.startswith("/") or ".." in rel_path:
        return None
    env = {
        **os.environ,
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_TERMINAL_PROMPT": "0",
    }
    try:
        proc = subprocess.run(
            [
                "git", "-c", "protocol.allow=never", "-c", "protocol.ext.allow=never",
                "show", f"{commit}:{rel_path}",
            ],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def _verify_a_line_contract_anchors(
    manifest: dict[str, Any], blobs: dict[str, bytes]
) -> dict[str, bool]:
    checks = {name: False for name in manifest["a_line_contract_checks"]}
    core = blobs.get("aetheria_m0/core.py")
    identity = blobs.get("aetheria_m0/identity.py")
    outfits = blobs.get("aetheria_m0/outfits.py")
    if core is not None:
        try:
            core_lines = core.decode("utf-8").splitlines()
            checks["core_generation_lines_90_92_uuid4_hex"] = (
                len(core_lines) >= 92
                and core_lines[89].strip() == "self.generation = uuid.uuid4().hex"
                and core_lines[90].strip() == "self.presentation_deliveries = {}"
                and core_lines[91].strip() == "self.outfits = Outfits(store, self.generation)"
            )
        except UnicodeDecodeError:
            pass
    if identity is not None:
        try:
            text = identity.decode("utf-8")
            checks["identity_new_id_uuid4_hex"] = bool(
                re.search(r"def new_id\(\):\n    return uuid4\(\)\.hex\n", text)
            )
        except UnicodeDecodeError:
            pass
    if outfits is not None:
        try:
            text = outfits.decode("utf-8")
            checks["outfits_profile_package_ticket_fields"] = (
                'PROFILE = "desktop-pet"' in text
                and 'TICKET = LEASE | set(package("base")) | {"binding_generation", "selection_id"}' in text
                and all(
                    f"{key}=" in text
                    for key in manifest["a_line_static_facts"]["outfit_package_fields"]
                )
            )
            checks["outfits_lease_selection_new_id_uuid4_hex"] = (
                "lease = self.leases[character] = new_id()" in text
                and "selection_id=new_id()" in text
            )
            checks["outfits_begin_increments_generation"] = (
                "generation=generation+1" in text
                and "binding_generation=generation" in text
                and "RETURNING generation" in text
            )
            checks["outfits_cancel_preserves_old_active"] = bool(
                re.search(
                    r'if method == "outfit_cancel":\s+del self\.pending\[character\]\s+return \{"cancelled": True\}',
                    text,
                )
            )
            checks["outfits_frame_retains_historical_active_binding"] = (
                'if type(fields["binding_generation"]) is not int:' in text
                and 'if method == "outfit_frame" and active and fields == active["ticket"]:' in text
                and 'if fields["binding_generation"] == latest:' in text
                and "UPDATE pet_outfits SET active=?" in text
            )
            package_routes = re.findall(
                r'^\s+"(?:base|work)": \("([^"]+)", "([0-9a-f]{64})"\),?$',
                text,
                flags=re.MULTILINE,
            )
            default_match = re.search(
                r'DEFAULT_PORTRAIT\s*=\s*\("([^"]+)",\s*"([0-9a-f]{64})"\)',
                text,
                flags=re.MULTILINE,
            )
            logical_routes = (
                len(package_routes) == 2
                and all(
                    "/" in route
                    and not route.lower().endswith(ALLOWED_MEDIA_EXT)
                    for route, _digest in package_routes
                )
            )
            non_ascii_route = bool(
                default_match
                and any(ord(ch) > 127 for ch in default_match.group(1))
                and default_match.group(1).lower().endswith(ALLOWED_MEDIA_EXT)
            )
            checks["outfits_routes_logical_and_non_ascii"] = (
                logical_routes and non_ascii_route
            )
        except UnicodeDecodeError:
            pass
    return checks


def verify_reference(*, check_git: bool = True) -> dict[str, Any]:
    manifest = load_reference_manifest()
    issues: list[str] = []
    d32_report = d32.verify_reference(check_git=check_git)
    if d32_report.get("ok") is not True:
        issues.append("d32_a94_reference_drift")
    manifest_raw = REFERENCE_MANIFEST_PATH.read_bytes()
    if _sha256_bytes(manifest_raw) != REFERENCE_MANIFEST_SHA256:
        issues.append("manifest_hash_drift")
    schema_hash_matches = 0
    for rel in manifest["schema_source_files"]:
        expected = d32.load_reference_manifest()["source_files"].get(rel)
        if expected is None:
            issues.append("schema_source_missing_in_d32_manifest")
            break
        if check_git:
            data = _git_show_bytes(rel, A_LINE_COMMIT)
            if data is None or _sha256_bytes(data) != expected:
                issues.append("a_line_e04_schema_source_drift")
                break
            schema_hash_matches += 1
        # 当前工作树仅核对结构相关迁移/history_search；store.py 由 D32 静态校验。
        if rel != "aetheria_m0/store.py":
            try:
                if cd.sha256_file(REPO_ROOT / rel) != expected:
                    issues.append("working_tree_schema_source_drift")
                    break
            except OSError:
                issues.append("working_tree_schema_source_missing")
                break
    contract_verified = 0
    a_line_blobs: dict[str, bytes] = {}
    for rel, expected in manifest["contract_files_sha256"].items():
        try:
            current = cd.sha256_file(REPO_ROOT / rel)
        except OSError:
            current = ""
        if current != expected:
            issues.append("working_tree_contract_file_drift")
            break
        if check_git:
            data = _git_show_bytes(rel, A_LINE_COMMIT)
            if data is None or _sha256_bytes(data) != expected:
                issues.append("a_line_e04_contract_file_drift")
                break
        contract_verified += 1
    a_line_files_verified = 0
    for rel, expected in manifest["a_line_contract_files_sha256"].items():
        if not check_git:
            continue
        data = _git_show_bytes(rel, A_LINE_COMMIT)
        if data is None or _sha256_bytes(data) != expected:
            issues.append("a_line_e04_contract_file_drift")
            continue
        a_line_blobs[rel] = data
        a_line_files_verified += 1
    a_line_anchor_checks: dict[str, bool] = {}
    if check_git and len(a_line_blobs) == len(manifest["a_line_contract_files_sha256"]):
        try:
            a_line_anchor_checks = _verify_a_line_contract_anchors(manifest, a_line_blobs)
        except Exception:
            a_line_anchor_checks = {}
        if set(a_line_anchor_checks) != set(manifest["a_line_contract_checks"]) or not all(
            a_line_anchor_checks.values()
        ):
            issues.append("a_line_contract_anchor_drift")
    else:
        issues.append("a_line_contract_anchors_unverified")
    if not check_git:
        issues.append("a_line_git_reference_unverified")
    ref25 = d32.build_schema_reference(25)
    if (
        ref25["counts"]["user_tables"] != manifest["v25_user_table_count"]
        or ref25["counts"]["tables"] != manifest["v25_total_table_count_with_sqlite_sequence"]
    ):
        issues.append("v25_reference_table_count_drift")
    return {
        "ok": not issues,
        "manifest_sha256_verified": "manifest_hash_drift" not in issues,
        "a_line_commit": manifest["a_line_commit"],
        "a94_schema_commit": manifest["a94_schema_commit"],
        "store_version": manifest["store_version"],
        "schema_files_verified": schema_hash_matches if check_git else 0,
        "contract_files_verified": contract_verified,
        "a_line_contract_files_verified": a_line_files_verified,
        "a_line_contract_checks_verified": sum(
            1 for ok in a_line_anchor_checks.values() if ok is True
        ),
        "a_line_contract_anchors_verified": bool(
            a_line_anchor_checks
            and set(a_line_anchor_checks) == set(manifest["a_line_contract_checks"])
            and all(a_line_anchor_checks.values())
        ),
        "a_line_static_facts": dict(manifest["a_line_static_facts"]),
        "git_verified": bool(check_git and not any("git" in i or "drift" in i for i in issues)),
        "d32_reference_ok": d32_report.get("ok") is True,
        "production_asset_tables_absent": manifest["production_asset_tables_in_001_025"] is False,
        "encryption_status": manifest["encryption_status"],
        "gaps": list(manifest["gaps"]),
        "issues": sorted(set(issues)),
    }


# ---- 受控工作区目录、无覆盖目录发布与安全文件读写 ----
def _workspace_reopen(ws: d32.Workspace) -> d32.Workspace:
    try:
        opened = d32.Workspace.open(ws.root)
    except d32.SafetyBoundaryError as exc:
        raise SafetyBoundaryError("workspace boundary invalid") from exc
    if opened.workspace_id != ws.workspace_id or opened.nonce != ws.nonce:
        raise SafetyBoundaryError("workspace identity changed")
    return opened


def _guard_direct_file(
    ws: d32.Workspace, path: Path, what: str, *, require_exists: bool = True
) -> Path:
    try:
        return d33._guard_file(ws, path, what, require_exists=require_exists)
    except d33.HistoricalMigrationError as exc:
        raise SafetyBoundaryError(f"{what} boundary unsafe") from exc
    except d32.SafetyBoundaryError as exc:
        raise SafetyBoundaryError(f"{what} boundary unsafe") from exc


def _direct_workspace_file(
    ws: d32.Workspace, name: str, what: str, *, require_exists: bool = True
) -> Path:
    if not SAFE_NAME_RE.fullmatch(name):
        raise SafetyBoundaryError(f"{what} name invalid")
    return _guard_direct_file(ws, ws.db_root / f"{name}.sqlite3", what, require_exists=require_exists)


def _guard_extra_dir(
    ws: d32.Workspace,
    path: Path,
    what: str,
    *,
    create: bool = False,
) -> Path:
    opened = _workspace_reopen(ws)
    candidate = Path(os.path.abspath(str(path)))
    if candidate.parent != opened.root or candidate.name in ("", ".", ".."):
        raise SafetyBoundaryError(f"{what} outside workspace root")
    if candidate.name.startswith("."):
        raise SafetyBoundaryError(f"{what} hidden name invalid")
    if os.path.lexists(candidate):
        st = os.lstat(candidate)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise SafetyBoundaryError(f"{what} must be a real directory")
        return candidate
    if not create:
        raise SafetyBoundaryError(f"{what} missing")
    try:
        os.mkdir(candidate, 0o700)
    except FileExistsError as exc:
        raise SafetyBoundaryError(f"{what} appeared concurrently") from exc
    st = os.lstat(candidate)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise SafetyBoundaryError(f"{what} unsafe")
    return candidate


def _safe_tree_relpath(value: Any, what: str = "tree path") -> str:
    if type(value) is not str or not value or len(value) > 700:
        raise SafetyBoundaryError(f"{what} invalid")
    if value != unicodedata.normalize("NFC", value):
        raise SafetyBoundaryError(f"{what} must be NFC")
    if (
        value.startswith("/")
        or "\\" in value
        or any(c in value for c in "%?#:\x00")
        or any(ord(c) < 32 for c in value)
    ):
        raise SafetyBoundaryError(f"{what} unsafe")
    parts = value.split("/")
    if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
        raise SafetyBoundaryError(f"{what} unsafe segment")
    return value


def _read_file_nofollow(
    path: Path,
    what: str,
    *,
    expected_sha256: str | None = None,
    expected_size: int | None = None,
) -> bytes:
    try:
        before = os.lstat(path)
    except OSError as exc:
        raise ResourceError(f"{what} missing") from exc
    if (
        stat.S_ISLNK(before.st_mode)
        or not stat.S_ISREG(before.st_mode)
        or before.st_nlink != 1
    ):
        raise SafetyBoundaryError(f"{what} must be single-link regular file")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise SafetyBoundaryError(f"{what} cannot be opened safely") from exc
    try:
        opened = os.fstat(fd)
        if (
            not stat.S_ISREG(opened.st_mode)
            or (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino)
        ):
            raise SafetyBoundaryError(f"{what} identity changed before read")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(fd, 1024 * 256)
            if not chunk:
                break
            chunks.append(chunk)
        data = b"".join(chunks)
    finally:
        os.close(fd)
    try:
        after = os.lstat(path)
    except OSError as exc:
        raise SafetyBoundaryError(f"{what} disappeared during read") from exc
    if (
        stat.S_ISLNK(after.st_mode)
        or not stat.S_ISREG(after.st_mode)
        or after.st_nlink != 1
        or (after.st_dev, after.st_ino, after.st_size)
        != (before.st_dev, before.st_ino, before.st_size)
        or len(data) != before.st_size
    ):
        raise SafetyBoundaryError(f"{what} changed during read")
    if expected_size is not None and len(data) != expected_size:
        raise ResourceError(f"{what} size mismatch")
    if expected_sha256 is not None and _sha256_bytes(data) != expected_sha256:
        raise ResourceError(f"{what} hash mismatch")
    return data


def _scan_safe_tree(root: Path, what: str) -> tuple[set[str], dict[str, dict[str, Any]]]:
    try:
        st = os.lstat(root)
    except OSError as exc:
        raise ProfileBackupError(f"{what} missing") from exc
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
        raise SafetyBoundaryError(f"{what} must be real directory")
    dirs: set[str] = set()
    files: dict[str, dict[str, Any]] = {}
    stack: list[tuple[Path, str]] = [(root, "")]
    while stack:
        current, prefix = stack.pop()
        try:
            entries = sorted(os.scandir(current), key=lambda e: e.name)
        except OSError as exc:
            raise ProfileBackupError(f"{what} unreadable") from exc
        for entry in entries:
            name = entry.name
            if name in ("", ".", "..") or name.startswith("."):
                raise ResourceError(f"{what} hidden or sidecar entry")
            if any(name.endswith(s) for s in ("-wal", "-shm", "-journal")):
                raise ResourceError(f"{what} sidecar pollution")
            rel = f"{prefix}{name}"
            try:
                est = os.lstat(entry.path)
            except OSError as exc:
                raise ProfileBackupError(f"{what} entry disappeared") from exc
            if stat.S_ISLNK(est.st_mode):
                raise SafetyBoundaryError(f"{what} symlink rejected")
            if stat.S_ISDIR(est.st_mode):
                dirs.add(rel)
                stack.append((Path(entry.path), rel + "/"))
            elif stat.S_ISREG(est.st_mode):
                if est.st_nlink != 1:
                    raise SafetyBoundaryError(f"{what} hardlink rejected")
                files[rel] = {
                    "size": est.st_size,
                    "identity": (est.st_dev, est.st_ino),
                }
            else:
                raise SafetyBoundaryError(f"{what} special file rejected")
    return dirs, files


class _OwnedTree:
    """本轮自建目录树；只按身份清理本轮创建项，保留迟到文件/无关 sidecar。"""

    def __init__(self, root: Path):
        parent = root.parent
        pst = os.lstat(parent)
        if stat.S_ISLNK(pst.st_mode) or not stat.S_ISDIR(pst.st_mode):
            raise SafetyBoundaryError("staging parent unsafe")
        if os.path.lexists(root):
            raise SafetyBoundaryError("staging root already exists")
        try:
            os.mkdir(root, 0o700)
        except FileExistsError as exc:
            raise SafetyBoundaryError("staging root appeared concurrently") from exc
        st = os.lstat(root)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise SafetyBoundaryError("staging root unsafe")
        self.root = root
        self.root_identity = (st.st_dev, st.st_ino)
        self.dirs: list[tuple[Path, tuple[int, int]]] = [(root, self.root_identity)]
        self.files: list[tuple[Path, str, tuple[int, int]]] = []
        self._file_rels: set[str] = set()

    def _tracked_dir(self, path: Path) -> bool:
        for known, identity in self.dirs:
            if known == path:
                st = os.lstat(path)
                return (
                    not stat.S_ISLNK(st.st_mode)
                    and stat.S_ISDIR(st.st_mode)
                    and (st.st_dev, st.st_ino) == identity
                )
        return False

    def ensure_dir(self, rel: str) -> Path:
        rel = _safe_tree_relpath(rel, "staging dir")
        current = self.root
        prefix = ""
        for part in rel.split("/"):
            prefix = f"{prefix}/{part}" if prefix else part
            current = self.root / prefix
            if current in {p for p, _ in self.dirs}:
                if not self._tracked_dir(current):
                    raise SafetyBoundaryError("staging dir identity changed")
                continue
            if os.path.lexists(current):
                raise SafetyBoundaryError("staging dir conflict")
            try:
                os.mkdir(current, 0o700)
            except FileExistsError as exc:
                raise SafetyBoundaryError("staging dir conflict") from exc
            st = os.lstat(current)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                raise SafetyBoundaryError("staging dir unsafe")
            self.dirs.append((current, (st.st_dev, st.st_ino)))
        return current

    def write_file(self, rel: str, data: bytes) -> tuple[Path, tuple[int, int]]:
        rel = _safe_tree_relpath(rel, "staging file")
        if rel in self._file_rels:
            raise SafetyBoundaryError("staging duplicate file")
        if "/" in rel:
            parent_rel = rel.rsplit("/", 1)[0]
            parent = self.ensure_dir(parent_rel)
        else:
            parent = self.root
        if not self._tracked_dir(parent):
            raise SafetyBoundaryError("staging parent identity changed")
        target = parent / rel.rsplit("/", 1)[-1]
        if os.path.lexists(target) or d32._present_sidecars(target):
            raise SafetyBoundaryError("staging file already exists or has sidecar")
        fd: int | None = None
        identity: tuple[int, int] | None = None
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(target, flags, 0o600)
            st = os.fstat(fd)
            identity = (st.st_dev, st.st_ino)
            view = memoryview(data)
            total = 0
            while total < len(view):
                written = os.write(fd, view[total:])
                if type(written) is not int or written <= 0:
                    raise OSError("short write")
                total += written
            if total != len(view):
                raise OSError("short write")
            os.fsync(fd)
            os.close(fd)
            fd = None
            os.chmod(target, 0o600)
            after = os.lstat(target)
            if (
                stat.S_ISLNK(after.st_mode)
                or not stat.S_ISREG(after.st_mode)
                or after.st_nlink != 1
                or (after.st_dev, after.st_ino) != identity
                or after.st_size != len(data)
                or cd.sha256_file(target) != _sha256_bytes(data)
            ):
                raise SafetyBoundaryError("staging written file verification failed")
            self.files.append((target, rel, identity))
            self._file_rels.add(rel)
            return target, identity
        except BaseException:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            if identity is not None:
                _cleanup_owned_path(target, identity)
            raise

    def cleanup(self) -> bool:
        for path, _rel, identity in reversed(self.files):
            _cleanup_owned_path(path, identity)
        for path, identity in reversed(self.dirs):
            try:
                st = os.lstat(path)
                if (
                    stat.S_ISLNK(st.st_mode)
                    or not stat.S_ISDIR(st.st_mode)
                    or (st.st_dev, st.st_ino) != identity
                ):
                    continue
                os.rmdir(path)
            except OSError:
                pass
        return not os.path.lexists(self.root)


def _cleanup_owned_path(path: Path, identity: tuple[int, int] | None) -> bool:
    try:
        if identity is None:
            return False
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            return False
        if (st.st_dev, st.st_ino) != identity:
            return False
        os.unlink(path)
        try:
            cd.fsync_dir(path.parent)
        except OSError:
            pass
        return True
    except OSError:
        return False


class _PublishedTree:
    def __init__(
        self,
        root: Path,
        root_identity: tuple[int, int],
        dirs: list[tuple[Path, tuple[int, int]]],
        files: list[tuple[Path, tuple[int, int]]],
    ):
        self.root = root
        self.root_identity = root_identity
        self.dirs = dirs
        self.files = files

    def cleanup(self) -> bool:
        for path, identity in reversed(self.files):
            _cleanup_owned_path(path, identity)
        for path, identity in reversed(self.dirs):
            try:
                if path == self.root:
                    st = os.lstat(path)
                    if (
                        stat.S_ISLNK(st.st_mode)
                        or not stat.S_ISDIR(st.st_mode)
                        or (st.st_dev, st.st_ino) != identity
                    ):
                        continue
                    os.rmdir(path)
                else:
                    st = os.lstat(path)
                    if (
                        stat.S_ISLNK(st.st_mode)
                        or not stat.S_ISDIR(st.st_mode)
                        or (st.st_dev, st.st_ino) != identity
                    ):
                        continue
                    os.rmdir(path)
            except OSError:
                pass
        return not os.path.lexists(self.root)


def _publish_tree_no_overwrite(
    staging: _OwnedTree,
    final_root: Path,
    *,
    hook: Any = None,
) -> _PublishedTree:
    if os.path.lexists(final_root):
        raise SafetyBoundaryError("publish target already exists")
    parent = final_root.parent
    pst = os.lstat(parent)
    if stat.S_ISLNK(pst.st_mode) or not stat.S_ISDIR(pst.st_mode):
        raise SafetyBoundaryError("publish parent unsafe")
    try:
        os.mkdir(final_root, 0o700)
    except FileExistsError as exc:
        raise SafetyBoundaryError("publish target appeared concurrently") from exc
    root_st = os.lstat(final_root)
    if stat.S_ISLNK(root_st.st_mode) or not stat.S_ISDIR(root_st.st_mode):
        raise SafetyBoundaryError("publish root unsafe")
    root_id = (root_st.st_dev, root_st.st_ino)
    tracked_dirs: list[tuple[Path, tuple[int, int]]] = [(final_root, root_id)]
    published_files: list[tuple[Path, tuple[int, int]]] = []
    try:
        for staging_path, rel, staging_identity in sorted(staging.files, key=lambda x: x[1]):
            if hook is not None:
                hook("before_link", rel)
            st_root = os.lstat(final_root)
            if (
                stat.S_ISLNK(st_root.st_mode)
                or not stat.S_ISDIR(st_root.st_mode)
                or (st_root.st_dev, st_root.st_ino) != root_id
            ):
                raise SafetyBoundaryError("publish root identity changed")
            target = final_root / rel
            parent_dir = final_root
            prefix = ""
            if "/" in rel:
                for part in rel.rsplit("/", 1)[0].split("/"):
                    prefix = f"{prefix}/{part}" if prefix else part
                    parent_dir = final_root / prefix
                    if parent_dir in {p for p, _ in tracked_dirs}:
                        st = os.lstat(parent_dir)
                        known_id = next(i for p, i in tracked_dirs if p == parent_dir)
                        if (
                            stat.S_ISLNK(st.st_mode)
                            or not stat.S_ISDIR(st.st_mode)
                            or (st.st_dev, st.st_ino) != known_id
                        ):
                            raise SafetyBoundaryError("publish dir identity changed")
                        continue
                    if os.path.lexists(parent_dir):
                        raise SafetyBoundaryError("publish dir conflict")
                    try:
                        os.mkdir(parent_dir, 0o700)
                    except FileExistsError as exc:
                        raise SafetyBoundaryError("publish dir conflict") from exc
                    st = os.lstat(parent_dir)
                    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                        raise SafetyBoundaryError("publish dir unsafe")
                    tracked_dirs.append((parent_dir, (st.st_dev, st.st_ino)))
            if os.path.lexists(target) or d32._present_sidecars(target):
                raise SafetyBoundaryError("publish target exists or has sidecar")
            try:
                cd.publish_hardlink_no_overwrite(staging_path, target)
            except FileExistsError as exc:
                raise SafetyBoundaryError("publish target appeared concurrently") from exc
            except OSError as exc:
                raise SafetyBoundaryError("publish link failed") from exc
            linked_id = (os.lstat(target).st_dev, os.lstat(target).st_ino)
            if linked_id != staging_identity:
                raise SafetyBoundaryError("publish identity mismatch")
            published_files.append((target, linked_id))
            if d32._present_sidecars(target):
                raise SafetyBoundaryError("publish target sidecar appeared")
        cd.fsync_dir(final_root)
        return _PublishedTree(final_root, root_id, tracked_dirs, published_files)
    except BaseException:
        pub = _PublishedTree(final_root, root_id, tracked_dirs, published_files)
        pub.cleanup()
        raise


# ---- 资源包/归档清单严格校验 ----
def validate_package_manifest(obj: Any) -> dict[str, Any]:
    if type(obj) is not dict or set(obj) != PACKAGE_MANIFEST_KEYS:
        raise ResourceError("package manifest fields invalid")
    if (
        type(obj["schema"]) is not int
        or obj["schema"] != 1
        or type(obj["package_id"]) is not str
        or type(obj["package_version"]) is not str
    ):
        raise ResourceError("package identity invalid")
    _safe_key(obj["package_id"], "package_id")
    _safe_key(obj["package_version"], "package_version")
    for key in ("publisher", "license", "rights_evidence", "content_rating"):
        if type(obj[key]) is not str or not obj[key].strip() or len(obj[key]) > 512:
            raise ResourceError("package text field invalid")
    entry = obj["entrypoints"]
    if type(entry) is not dict or set(entry) != {"model"} or type(entry["model"]) is not str:
        raise ResourceError("package entrypoints invalid")
    model_path = _safe_relative_path(entry["model"], "package entrypoint")
    files = obj["files"]
    if type(files) is not dict or not 1 <= len(files) <= MAX_PACKAGE_FILES:
        raise ResourceError("package files invalid")
    normalized_seen: set[str] = set()
    total = 0
    for rel, meta in files.items():
        safe_rel = _safe_relative_path(rel, "package file")
        folded = safe_rel.casefold()
        if folded in normalized_seen:
            raise ResourceError("package duplicate normalized path")
        normalized_seen.add(folded)
        if type(meta) is not dict or set(meta) != {"size", "sha256"}:
            raise ResourceError("package file meta invalid")
        if (
            type(meta["size"]) is not int
            or meta["size"] < 0
            or meta["size"] > MAX_FILE_BYTES
            or type(meta["sha256"]) is not str
            or SHA256_RE.fullmatch(meta["sha256"]) is None
        ):
            raise ResourceError("package file size or hash invalid")
        total += meta["size"]
    if model_path not in files:
        raise ResourceError("package entrypoint not in files")
    if (
        type(obj["size"]) is not int
        or obj["size"] < 1
        or obj["size"] > MAX_PACKAGE_BYTES
        or obj["size"] != total
    ):
        raise ResourceError("package total size invalid")
    if obj["dependencies"] != [] or obj["runtime_compatibility"] != "spike-b-1":
        raise ResourceError("package dependency or runtime compatibility invalid")
    for key in ("platform_compatibility", "distribution_targets"):
        values = obj[key]
        if (
            type(values) is not list
            or not values
            or any(type(v) is not str or v not in ALLOWED_TARGETS for v in values)
            or len(set(values)) != len(values)
        ):
            raise ResourceError("package compatibility or distribution targets invalid")
    capabilities = obj["capabilities"]
    if (
        type(capabilities) is not dict
        or set(capabilities) != SYNTHETIC_CAPABILITY_KEYS
        or any(
            type(capabilities[key]) is not str
            or SAFE_KEY_RE.fullmatch(capabilities[key]) is None
            for key in SYNTHETIC_CAPABILITY_KEYS
        )
    ):
        raise ResourceError("package synthetic capabilities invalid")
    return copy.deepcopy(obj)


def _validate_binding_object(binding: Any) -> dict[str, Any]:
    if type(binding) is not dict or set(binding) != BINDING_KEYS:
        raise BindingConflictError("binding fields invalid")
    _safe_id(binding["character_id"], "binding character")
    if not _is_nonneg_int(binding["profile_version"]) or binding["profile_version"] < 1:
        raise BindingConflictError("binding profile version invalid")
    for key in ("model_ref", "outfit_ref"):
        value = binding[key]
        if value is not None:
            if type(value) is not str:
                raise BindingConflictError("binding ref type invalid")
            _safe_package_ref(value, "binding ref")
    if not _is_nonneg_int(binding["outfit_generation"]):
        raise BindingConflictError("binding generation invalid")
    active_keys = (
        "active_binding_generation", "active_outfit_id",
        "active_package_id", "active_package_version", "active_entry_route",
        "active_digest", "active_mapping_version", "active_selection_id",
    )
    active_vals = [binding[k] for k in active_keys]
    if all(v is None for v in active_vals):
        pass
    elif any(v is None for v in active_vals):
        raise BindingConflictError("binding active fields incomplete")
    else:
        if binding["outfit_generation"] < 1:
            raise BindingConflictError("binding active without pet generation")
        active_gen = binding["active_binding_generation"]
        if (
            type(active_gen) is not int
            or active_gen < 1
            or active_gen > binding["outfit_generation"]
        ):
            raise BindingConflictError("active binding generation future zero or invalid")
        _safe_key(binding["active_outfit_id"], "active outfit")
        _safe_key(binding["active_package_id"], "active package")
        _safe_key(binding["active_package_version"], "active package version")
        _safe_relative_path(binding["active_entry_route"], "active route")
        _strict_sha(binding["active_digest"], "active digest")
        _safe_key(binding["active_mapping_version"], "active mapping version")
        _strict_uuid_hex(binding["active_selection_id"], "active selection")
    return binding


def validate_archive_manifest(obj: Any) -> dict[str, Any]:
    if type(obj) is not dict or set(obj) != ARCHIVE_MANIFEST_KEYS:
        raise ArchiveVerificationError("archive manifest fields invalid")
    if (
        obj["format"] != ARCHIVE_FORMAT
        or type(obj["format_version"]) is not int
        or obj["format_version"] != ARCHIVE_VERSION
        or type(obj["archive_id"]) is not str
        or HEX32_RE.fullmatch(obj["archive_id"]) is None
        or not _valid_utc_timestamp(obj["exported_at"])
        or obj["synthetic_only"] is not True
        or type(obj["schema_version"]) is not int
        or obj["schema_version"] != SCHEMA_VERSION
        or type(obj["host_instance_id"]) is not str
        or HEX32_RE.fullmatch(obj["host_instance_id"]) is None
    ):
        raise ArchiveVerificationError("archive manifest header invalid")
    ref = obj["a_line_reference"]
    if (
        type(ref) is not dict
        or set(ref) != A_LINE_REFERENCE_KEYS
        or ref["a_line_commit"] != A_LINE_COMMIT
        or ref["a94_schema_commit"] != A94_SCHEMA_COMMIT
        or type(ref["store_version"]) is not int
        or ref["store_version"] != SCHEMA_VERSION
    ):
        raise ArchiveVerificationError("archive a_line reference invalid")
    scope = obj["scope"]
    if type(scope) is not dict or set(scope) != SCOPE_KEYS:
        raise ArchiveVerificationError("archive scope invalid")
    if scope["kind"] != "full_personal_profile":
        raise ArchiveVerificationError("archive scope kind invalid")
    for key in ("owner_ids", "character_ids"):
        values = scope[key]
        if (
            type(values) is not list
            or not values
            or any(type(v) is not str for v in values)
            or sorted(set(values)) != values
        ):
            raise ArchiveVerificationError("archive scope ids invalid")
        for value in values:
            _safe_id(value, "scope id")
    if scope["character_ids"] == []:
        raise ArchiveVerificationError("archive scope has no characters")
    if scope["data_categories"] != list(DATA_CATEGORIES):
        raise ArchiveVerificationError("archive data categories invalid")
    if scope["excluded_categories"] != list(EXCLUDED_CATEGORIES):
        raise ArchiveVerificationError("archive excluded categories invalid")
    vi = obj["version_info"]
    if type(vi) is not dict or set(vi) != VERSION_INFO_KEYS:
        raise ArchiveVerificationError("archive version_info fields invalid")
    for key in (
        "application_version", "core_version", "api_version", "dsh_version",
        "profile_fixture_version",
    ):
        entry = vi[key]
        expected_entry = VERSION_INFO[key]
        if (
            type(entry) is not dict
            or set(entry) != {"status", "value"}
            or type(entry["status"]) is not str
            or entry["status"] != expected_entry["status"]
            or type(entry["value"]) is not type(expected_entry["value"])
            or entry["value"] != expected_entry["value"]
        ):
            raise ArchiveVerificationError("archive version_info value invalid or fabricated")
    if (
        type(vi["version_probe_performed"]) is not bool
        or vi["version_probe_performed"] is not False
    ):
        raise ArchiveVerificationError("archive version probe must be explicitly not performed")
    character_versions = obj["character_versions"]
    if type(character_versions) is not list or not character_versions:
        raise ArchiveVerificationError("archive character versions invalid")
    version_characters: list[str] = []
    for record in character_versions:
        if type(record) is not dict or set(record) != CHARACTER_VERSION_KEYS:
            raise ArchiveVerificationError("archive character version entry fields invalid")
        cid = record["character_id"]
        _safe_id(cid, "character version id")
        profile_version = record["profile_version"]
        persona_versions = record["persona_versions"]
        latest = record["latest_persona_version"]
        if (
            type(cid) is not str
            or not _is_nonneg_int(profile_version)
            or profile_version < 1
            or type(persona_versions) is not list
            or not persona_versions
            or any(not _is_nonneg_int(v) or v < 1 for v in persona_versions)
            or persona_versions != list(range(1, len(persona_versions) + 1))
            or not _is_nonneg_int(latest)
            or latest != persona_versions[-1]
        ):
            raise ArchiveVerificationError("archive character version values invalid")
        version_characters.append(cid)
    if version_characters != sorted(set(version_characters)) or set(version_characters) != set(scope["character_ids"]):
        raise ArchiveVerificationError("archive character version characters mismatch")
    db = obj["database"]
    if type(db) is not dict or set(db) != DATABASE_MANIFEST_KEYS:
        raise ArchiveVerificationError("archive database fields invalid")
    if (
        db["path"] != "database/profile.sqlite3"
        or type(db["sha256"]) is not str
        or SHA256_RE.fullmatch(db["sha256"]) is None
        or not _is_nonneg_int(db["size_bytes"])
        or db["size_bytes"] <= 0
        or type(db["schema_version"]) is not int
        or db["schema_version"] != SCHEMA_VERSION
        or db["structure_mode"] not in ("pure_sql_baseline", "runtime_a94_complete")
        or type(db["schema_fingerprint"]) is not str
        or SHA256_RE.fullmatch(db["schema_fingerprint"]) is None
        or type(db["row_digest"]) is not str
        or SHA256_RE.fullmatch(db["row_digest"]) is None
        or not _is_nonneg_int(db["table_count"])
        or db["table_count"] < 1
        or db["integrity_check"] != "ok"
        or db["foreign_key_check"] != "ok"
        or db["wal_consistent_snapshot"] is not True
        or db["journal_mode_normalized"] is not True
        or type(db["tables"]) is not list
        or len(db["tables"]) != db["table_count"]
    ):
        raise ArchiveVerificationError("archive database values invalid")
    table_names: list[str] = []
    for entry in db["tables"]:
        if type(entry) is not dict or set(entry) != TABLE_ENTRY_KEYS:
            raise ArchiveVerificationError("archive table entry invalid")
        name = entry["name"]
        columns = entry["columns"]
        if (
            type(name) is not str
            or not name
            or type(columns) is not list
            or not columns
            or any(type(c) is not str or not c for c in columns)
            or len(set(columns)) != len(columns)
            or not _is_nonneg_int(entry["row_count"])
            or type(entry["rows_sha256"]) is not str
            or SHA256_RE.fullmatch(entry["rows_sha256"]) is None
        ):
            raise ArchiveVerificationError("archive table entry values invalid")
        table_names.append(name)
    if table_names != sorted(set(table_names)):
        raise ArchiveVerificationError("archive table list ordering invalid")
    res = obj["resources"]
    if type(res) is not dict or set(res) != RESOURCES_MANIFEST_KEYS:
        raise ArchiveVerificationError("archive resources fields invalid")
    packages = res["packages"]
    if type(packages) is not list or not packages:
        raise ArchiveVerificationError("archive packages invalid")
    package_keys: list[tuple[str, str]] = []
    file_keys: set[str] = set()
    total_files = 0
    total_bytes = 0
    for package in packages:
        validate_package_manifest(package)
        key = (package["package_id"], package["package_version"])
        package_keys.append(key)
        for rel, meta in package["files"].items():
            archive_rel = f"resources/packages/{key[0]}/{key[1]}/{rel}"
            if archive_rel in file_keys:
                raise ArchiveVerificationError("duplicate archive resource path")
            file_keys.add(archive_rel)
            total_files += 1
            total_bytes += meta["size"]
    if package_keys != sorted(set(package_keys)):
        raise ArchiveVerificationError("archive package ordering invalid")
    if (
        type(res["package_count"]) is not int
        or type(res["file_count"]) is not int
        or type(res["total_bytes"]) is not int
        or res["package_count"] != len(packages)
        or res["file_count"] != total_files
        or res["total_bytes"] != total_bytes
    ):
        raise ArchiveVerificationError("archive resource counts invalid")
    bindings = res["bindings"]
    if (
        type(bindings) is not list
        or not bindings
        or any(type(b) is not dict for b in bindings)
    ):
        raise ArchiveVerificationError("archive bindings invalid")
    for binding in bindings:
        _validate_binding_object(binding)
    if [b["character_id"] for b in bindings] != sorted(
        {b["character_id"] for b in bindings}
    ):
        raise ArchiveVerificationError("archive binding ordering invalid")
    if set(b["character_id"] for b in bindings) != set(scope["character_ids"]):
        raise ArchiveVerificationError("archive binding characters mismatch")
    computed_refs: dict[str, int] = {}
    for binding in bindings:
        refs: set[tuple[str, str]] = set()
        for key in ("model_ref", "outfit_ref"):
            if binding[key] is not None:
                refs.add(_safe_package_ref(binding[key], "binding ref"))
        if binding["active_package_id"] is not None:
            refs.add((binding["active_package_id"], binding["active_package_version"]))
        for pkg, ver in refs:
            computed_refs[f"{pkg}@{ver}"] = computed_refs.get(f"{pkg}@{ver}", 0) + 1
    if set(computed_refs) != {f"{p}@{v}" for p, v in package_keys}:
        raise ArchiveVerificationError("archive package closure mismatch")
    expected_shared = sorted(ref for ref, count in computed_refs.items() if count > 1)
    if res["shared_package_refs"] != expected_shared:
        raise ArchiveVerificationError("archive shared package refs invalid")
    wm = obj["watermarks"]
    if type(wm) is not dict or set(wm) != WATERMARK_KEYS:
        raise ArchiveVerificationError("archive watermarks fields invalid")
    for key in (
        "tombstone_max_seq", "tombstone_count", "suppressed_source_rows",
        "revoked_perception_grant_rows", "revoked_perception_grant_max_version",
        "granted_or_paused_perception_grant_rows", "memory_review_max_seq",
    ):
        if not _is_nonneg_int(wm[key]):
            raise ArchiveVerificationError("archive watermark type invalid")
    tbc = wm["tombstone_by_character"]
    if (
        type(tbc) is not list
        or any(
            type(item) is not list
            or len(item) != 2
            or type(item[0]) is not str
            or not _is_nonneg_int(item[1])
            for item in tbc
        )
        or [i[0] for i in tbc] != sorted({i[0] for i in tbc})
    ):
        raise ArchiveVerificationError("archive tombstone watermark invalid")
    if type(obj["missing_dependencies"]) is not list or any(
        type(v) is not str for v in obj["missing_dependencies"]
    ):
        raise ArchiveVerificationError("archive missing dependencies invalid")
    return obj


def _parse_package_manifest_bytes(raw: bytes, expected_name: tuple[str, str]) -> dict[str, Any]:
    try:
        obj = cd.strict_json_loads(raw.decode("utf-8"))
        package = validate_package_manifest(obj)
    except ResourceError:
        raise
    except Exception as exc:
        raise ResourceError("package manifest JSON invalid") from exc
    if (package["package_id"], package["package_version"]) != expected_name:
        raise ResourceError("package manifest identity mismatch")
    return package


def _scan_resources_root(root: Path) -> dict[str, Any]:
    dirs, tree_files = _scan_safe_tree(root, "resources")
    required_dirs = {"manifests", "files"}
    if not required_dirs.issubset(dirs):
        raise ResourceError("resource directories missing")
    if any(not rel.startswith(("manifests/", "files/")) for rel in tree_files):
        raise ResourceError("resource top-level file invalid")
    manifests: dict[tuple[str, str], tuple[dict[str, Any], str]] = {}
    for rel, info in tree_files.items():
        if not rel.startswith("manifests/"):
            continue
        rest = rel[len("manifests/"):]
        if "/" in rest or not rest.endswith(".json"):
            raise ResourceError("resource manifest layout invalid")
        stem = rest[:-5]
        if stem.count("@") != 1:
            raise ResourceError("resource manifest name invalid")
        pkg, ver = stem.split("@", 1)
        _safe_key(pkg, "package_id")
        _safe_key(ver, "package_version")
        data = _read_file_nofollow(
            root / rel, "resource manifest",
            expected_size=info["size"],
        )
        package = _parse_package_manifest_bytes(data, (pkg, ver))
        if (pkg, ver) in manifests:
            raise ResourceError("duplicate resource package manifest")
        manifests[(pkg, ver)] = (package, _sha256_bytes(data))
    if not manifests:
        raise ResourceError("resource package manifests missing")
    if any(d.startswith("manifests/") for d in dirs):
        raise ResourceError("resource manifest subdirectory rejected")
    declared_files: dict[str, tuple[tuple[str, str], str, dict[str, Any]]] = {}
    for (pkg, ver), (package, _mhash) in manifests.items():
        for rel_path, meta in package["files"].items():
            archive_rel = f"files/{pkg}/{ver}/{rel_path}"
            if archive_rel in declared_files:
                raise ResourceError("duplicate resource file")
            declared_files[archive_rel] = ((pkg, ver), rel_path, meta)
    file_rel_paths = {rel for rel in tree_files if rel.startswith("files/")}
    if file_rel_paths != set(declared_files):
        raise ResourceError("resource files missing or extra")
    expected_dirs = {"manifests", "files"}
    for rel in set(declared_files) | {
        f"manifests/{pkg}@{ver}.json" for pkg, ver in manifests
    }:
        parts = rel.split("/")
        for idx in range(1, len(parts)):
            expected_dirs.add("/".join(parts[:idx]))
    if dirs != expected_dirs:
        raise ResourceError("resource directories missing or extra")
    file_data: dict[tuple[str, str, str], bytes] = {}
    signature_rows: list[list[Any]] = []
    for archive_rel in sorted(declared_files):
        (pkg, ver), rel_path, meta = declared_files[archive_rel]
        info = tree_files[archive_rel]
        data = _read_file_nofollow(
            root / archive_rel, "resource file",
            expected_sha256=meta["sha256"], expected_size=meta["size"],
        )
        file_data[(pkg, ver, rel_path)] = data
        signature_rows.append([
            archive_rel, meta["size"], meta["sha256"],
            info["identity"][0], info["identity"][1],
        ])
    for (pkg, ver), (_package, mhash) in sorted(manifests.items()):
        signature_rows.append([
            f"manifests/{pkg}@{ver}.json", mhash,
        ])
    signature = _sha256_bytes(
        json.dumps(signature_rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    return {
        "root": root,
        "manifests": manifests,
        "file_data": file_data,
        "files_meta": declared_files,
        "signature": signature,
    }


def _scan_source_resources(ws: d32.Workspace) -> dict[str, Any]:
    root = _guard_extra_dir(ws, ws.root / "source_resources", "source resources")
    return _scan_resources_root(root)


# ---- Snapshot inspection, synthetic multi-role fixture and resource stand-ins ----
def _digest_value(value: Any) -> Any:
    if value is None:
        return ["n", None]
    if isinstance(value, bytes):
        return ["b", value.hex()]
    if isinstance(value, bool):
        return ["i", int(value)]
    if isinstance(value, int):
        return ["i", value]
    if isinstance(value, float):
        return ["f", repr(value)]
    if isinstance(value, str):
        return ["s", value]
    raise ProfileBackupError("unsupported SQLite value in synthetic fixture")


def _table_facts(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    tables = [
        str(r[0])
        for r in conn.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"
        ).fetchall()
    ]
    entries: list[dict[str, Any]] = []
    for table in tables:
        quoted = table.replace('"', '""')
        columns = [
            str(r[1])
            for r in conn.execute(f'PRAGMA table_info("{quoted}")').fetchall()
        ]
        col_sql = ",".join(f'"{c.replace(chr(34), chr(34) * 2)}"' for c in columns)
        rows = conn.execute(f'SELECT {col_sql} FROM "{quoted}"').fetchall()
        encoded = sorted(
            json.dumps(
                [_digest_value(v) for v in row],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            for row in rows
        )
        rows_sha = _sha256_bytes(json.dumps(encoded, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        entries.append({
            "name": table,
            "columns": columns,
            "row_count": len(rows),
            "rows_sha256": rows_sha,
        })
    return entries


def _row_digest_from_tables(tables: list[dict[str, Any]]) -> str:
    payload = [
        [entry["name"], entry["columns"], entry["row_count"], entry["rows_sha256"]]
        for entry in tables
    ]
    return _sha256_bytes(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )


def _extract_watermarks(conn: sqlite3.Connection) -> dict[str, Any]:
    tomb_rows = conn.execute(
        "SELECT character_id,max(seq) FROM memory_tombstones "
        "GROUP BY character_id ORDER BY character_id"
    ).fetchall()
    tomb_max = conn.execute("SELECT coalesce(max(seq),0) FROM memory_tombstones").fetchone()[0]
    tomb_count = conn.execute("SELECT count(*) FROM memory_tombstones").fetchone()[0]
    suppressed = conn.execute("SELECT count(*) FROM memory_suppressed_sources").fetchone()[0]
    revoked_rows, revoked_max = conn.execute(
        "SELECT count(*), coalesce(max(version),0) FROM perception_grants WHERE status='revoked'"
    ).fetchone()
    granted_paused = conn.execute(
        "SELECT count(*) FROM perception_grants WHERE status IN ('granted','paused')"
    ).fetchone()[0]
    review_max = conn.execute("SELECT coalesce(max(seq),0) FROM memory_reviews").fetchone()[0]
    return {
        "tombstone_max_seq": int(tomb_max),
        "tombstone_count": int(tomb_count),
        "tombstone_by_character": [[str(c), int(m)] for c, m in tomb_rows],
        "suppressed_source_rows": int(suppressed),
        "revoked_perception_grant_rows": int(revoked_rows),
        "revoked_perception_grant_max_version": int(revoked_max),
        "granted_or_paused_perception_grant_rows": int(granted_paused),
        "memory_review_max_seq": int(review_max),
    }


def _extract_scope_and_bindings(
    conn: sqlite3.Connection,
) -> tuple[list[str], list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    owners = [str(r[0]) for r in conn.execute("SELECT id FROM owners ORDER BY id").fetchall()]
    chars = conn.execute(
        "SELECT id,owner_id,state,permission_version FROM characters ORDER BY id"
    ).fetchall()
    if not owners or not chars:
        raise BindingConflictError("profile fixture has no owner or character")
    for cid, owner_id, state, permission_version in chars:
        _safe_id(cid, "character id")
        if owner_id not in owners or state not in ("active", "archived") or type(permission_version) is not int or permission_version < 1:
            raise BindingConflictError("character row invalid")
    profiles_raw = conn.execute(
        "SELECT character_id,owner_id,version,display_name,description,language,model_ref,outfit_ref,updated_at "
        "FROM character_profiles ORDER BY character_id"
    ).fetchall()
    profiles: dict[str, dict[str, Any]] = {}
    for row in profiles_raw:
        cid, owner_id, version, display, description, language, model_ref, outfit_ref, updated_at = row
        if (
            type(version) is not int or version < 1
            or type(display) is not str or not display
            or type(description) is not str
            or type(language) is not str or not language
            or type(updated_at) is not int or updated_at < 0
            or any(r is not None and type(r) is not str for r in (model_ref, outfit_ref))
        ):
            raise BindingConflictError("character profile fields invalid")
        if model_ref is not None:
            _safe_package_ref(model_ref, "model_ref")
        if outfit_ref is not None:
            _safe_package_ref(outfit_ref, "outfit_ref")
        profiles[cid] = {
            "owner_id": owner_id,
            "version": version,
            "model_ref": model_ref,
            "outfit_ref": outfit_ref,
        }
    char_ids = [str(row[0]) for row in chars]
    if set(profiles) != set(char_ids):
        raise BindingConflictError("character profile missing or orphan")
    pet_rows = conn.execute(
        "SELECT character_id,profile_id,generation,active FROM pet_outfits ORDER BY character_id,profile_id"
    ).fetchall()
    pets: dict[str, dict[str, Any]] = {}
    for cid, profile_id, generation, active in pet_rows:
        if cid not in profiles or profile_id != "desktop-pet":
            raise BindingConflictError("pet outfit profile invalid")
        if type(generation) is not int or generation < 1:
            raise BindingConflictError("pet outfit generation invalid")
        if active is not None and type(active) is not str:
            raise BindingConflictError("pet outfit active type invalid")
        if cid in pets:
            raise BindingConflictError("duplicate pet outfit row")
        pets[cid] = {"generation": generation, "active": active}
    ticket_keys = {
        "character_id", "profile_id", "core_epoch", "lease", "outfit_id",
        "package_id", "package_version", "digest", "entry_route",
        "mapping_version", "binding_generation", "selection_id",
    }
    bindings: list[dict[str, Any]] = []
    for cid in char_ids:
        profile = profiles[cid]
        pet = pets.get(cid)
        generation = pet["generation"] if pet else 0
        active_obj: dict[str, Any] | None = None
        if pet and pet["active"] is not None:
            try:
                active_obj = cd.strict_json_loads(pet["active"])
            except Exception as exc:
                raise BindingConflictError("pet outfit active JSON invalid") from exc
            if (
                type(active_obj) is not dict
                or set(active_obj) != {"ticket", "activated_at"}
                or type(active_obj["activated_at"]) is not int
                or active_obj["activated_at"] < 1
                or type(active_obj["ticket"]) is not dict
            ):
                raise BindingConflictError("pet outfit active shape invalid")
            ticket = active_obj["ticket"]
            if type(ticket) is not dict or set(ticket) != ticket_keys:
                raise BindingConflictError("pet outfit ticket fields invalid")
            if (
                ticket["character_id"] != cid
                or ticket["profile_id"] != "desktop-pet"
                or type(ticket["digest"]) is not str
                or SHA256_RE.fullmatch(ticket["digest"]) is None
                or type(ticket["entry_route"]) is not str
            ):
                raise BindingConflictError("pet outfit ticket values invalid")
            _strict_uuid_hex(ticket["core_epoch"], "ticket core_epoch")
            _strict_uuid_hex(ticket["lease"], "ticket lease")
            _strict_uuid_hex(ticket["selection_id"], "ticket selection_id")
            for key in ("outfit_id", "package_id", "package_version", "mapping_version"):
                _safe_key(ticket[key], f"ticket {key}")
            _safe_relative_path(ticket["entry_route"], "ticket entry route")
            binding_generation = ticket["binding_generation"]
            if (
                type(binding_generation) is not int
                or binding_generation < 1
                or binding_generation > generation
            ):
                raise BindingConflictError(
                    "ticket binding_generation future zero or non-integer"
                )
            if profile["outfit_ref"] is not None:
                if _safe_package_ref(profile["outfit_ref"]) != (
                    ticket["package_id"], ticket["package_version"]
                ):
                    raise BindingConflictError("profile outfit_ref conflicts with active ticket")
        binding = {
            "character_id": cid,
            "profile_version": profile["version"],
            "model_ref": profile["model_ref"],
            "outfit_ref": profile["outfit_ref"],
            "outfit_generation": generation,
            "active_binding_generation": (
                active_obj["ticket"]["binding_generation"] if active_obj else None
            ),
            "active_outfit_id": active_obj["ticket"]["outfit_id"] if active_obj else None,
            "active_package_id": active_obj["ticket"]["package_id"] if active_obj else None,
            "active_package_version": active_obj["ticket"]["package_version"] if active_obj else None,
            "active_entry_route": active_obj["ticket"]["entry_route"] if active_obj else None,
            "active_digest": active_obj["ticket"]["digest"] if active_obj else None,
            "active_mapping_version": active_obj["ticket"]["mapping_version"] if active_obj else None,
            "active_selection_id": active_obj["ticket"]["selection_id"] if active_obj else None,
        }
        _validate_binding_object(binding)
        bindings.append(binding)
    persona_rows = conn.execute(
        "SELECT character_id,version FROM persona_versions ORDER BY character_id,version"
    ).fetchall()
    persona_map: dict[str, list[int]] = {}
    for raw_cid, raw_version in persona_rows:
        cid = str(raw_cid)
        if cid not in profiles or type(raw_version) is not int or raw_version < 1:
            raise BindingConflictError("persona version row invalid")
        persona_map.setdefault(cid, []).append(raw_version)
    character_versions: list[dict[str, Any]] = []
    for cid in char_ids:
        versions = persona_map.get(cid, [])
        if not versions or versions != list(range(1, len(versions) + 1)):
            raise BindingConflictError("persona versions missing or non-contiguous")
        character_versions.append({
            "character_id": cid,
            "profile_version": profiles[cid]["version"],
            "persona_versions": list(versions),
            "latest_persona_version": versions[-1],
        })
    return owners, char_ids, bindings, character_versions


def _verify_bindings_against_packages(
    bindings: list[dict[str, Any]],
    packages: dict[tuple[str, str], dict[str, Any]],
) -> dict[str, Any]:
    ref_counts: dict[str, int] = {}
    for package in packages.values():
        validate_package_manifest(package)
    for binding in bindings:
        _validate_binding_object(binding)
        refs: set[tuple[str, str]] = set()
        if binding["model_ref"] is not None:
            refs.add(_safe_package_ref(binding["model_ref"], "model_ref"))
        if binding["outfit_ref"] is not None:
            refs.add(_safe_package_ref(binding["outfit_ref"], "outfit_ref"))
        if binding["active_package_id"] is not None:
            active_ref = (binding["active_package_id"], binding["active_package_version"])
            refs.add(active_ref)
            package = packages.get(active_ref)
            if package is None:
                raise BindingConflictError("active outfit package missing")
            capabilities = package["capabilities"]
            if (
                capabilities["outfit_id"] != binding["active_outfit_id"]
                or capabilities["mapping_version"] != binding["active_mapping_version"]
            ):
                raise BindingConflictError("active outfit id or mapping version mismatch")
            model = package["entrypoints"]["model"]
            if model != binding["active_entry_route"]:
                raise BindingConflictError("active outfit entry route mismatch")
            meta = package["files"].get(model)
            if meta is None or meta["sha256"] != binding["active_digest"]:
                raise BindingConflictError("active outfit digest mismatch")
            if binding["outfit_ref"] is not None and _safe_package_ref(binding["outfit_ref"]) != active_ref:
                raise BindingConflictError("outfit ref and active package mismatch")
        for ref in refs:
            if ref not in packages:
                raise BindingConflictError("referenced resource package missing")
            key = f"{ref[0]}@{ref[1]}"
            ref_counts[key] = ref_counts.get(key, 0) + 1
    referenced = {f"{p}@{v}" for p, v in packages}
    if set(ref_counts) != referenced:
        raise BindingConflictError("resource package closure has missing or extra packages")
    shared = sorted(ref for ref, count in ref_counts.items() if count > 1)
    return {"referenced": sorted(referenced), "shared": shared}


def inspect_snapshot_database(ws: d32.Workspace, db_path: Path) -> dict[str, Any]:
    """对直接 dbs/ 下的 v25 快照做 D32 审计与逐表逐列/绑定/水印提取。"""
    guarded = _direct_workspace_file(ws, db_path.stem, "inspect snapshot", require_exists=True)
    if guarded != db_path:
        raise SafetyBoundaryError("snapshot path not canonical")
    if d32._present_sidecars(guarded):
        raise SafetyBoundaryError("snapshot sidecar pollution")
    audit = d32.audit_database_file(ws, guarded, expected_version=25)
    if (
        audit["ok"] is not True
        or audit["classification"] not in ("pure_sql_baseline", "runtime_a94_complete")
        or not audit["business_checked"]
        or audit["business_ok"] is not True
        or audit["product_activation"] is not False
        or audit["in_place_upgrade"] is not False
        or audit["integrity_check_ok"] is not True
        or audit["foreign_key_check_ok"] is not True
    ):
        raise ArchiveVerificationError("snapshot D32 audit failed")
    before = cd.sha256_file(guarded)
    try:
        conn = d32.open_controlled_connection(ws, guarded)
    except d32.SafetyBoundaryError as exc:
        raise SafetyBoundaryError("controlled snapshot connection rejected") from exc
    try:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version != 25:
            raise ArchiveVerificationError("snapshot user_version invalid")
        integrity = [tuple(r) for r in conn.execute("PRAGMA integrity_check").fetchall()]
        if integrity != [("ok",)]:
            raise ArchiveVerificationError("snapshot integrity_check failed")
        if conn.execute("PRAGMA foreign_key_check").fetchall():
            raise ArchiveVerificationError("snapshot foreign_key_check failed")
        snapshot_schema = d32._snapshot_schema(conn)
        tables = _table_facts(conn)
        owners, chars, bindings, character_versions = _extract_scope_and_bindings(conn)
        watermarks = _extract_watermarks(conn)
        persona_versions = int(conn.execute("SELECT count(*) FROM persona_versions").fetchone()[0])
        history_rows = int(conn.execute("SELECT count(*) FROM conversation_history").fetchone()[0])
        memory_versions = int(conn.execute("SELECT count(*) FROM memory_versions").fetchone()[0])
        memory_tombstones = int(conn.execute("SELECT count(*) FROM memory_tombstones").fetchone()[0])
        relationship_rows = int(conn.execute("SELECT count(*) FROM relationships").fetchone()[0])
        active_chars = int(conn.execute("SELECT count(*) FROM characters WHERE state='active'").fetchone()[0])
        archived_chars = int(conn.execute("SELECT count(*) FROM characters WHERE state='archived'").fetchone()[0])
        historical_auth = int(conn.execute(
            "SELECT (SELECT count(*) FROM reflection_grants WHERE enabled=1)"
            " + (SELECT count(*) FROM continuous_grants WHERE enabled=1)"
            " + (SELECT count(*) FROM reflection_text_grants WHERE enabled=1)"
            " + (SELECT count(*) FROM perception_grants WHERE status IN ('granted','paused'))"
            " + (SELECT count(*) FROM social_use WHERE enabled=1)"
        ).fetchone()[0])
    except ProfileBackupError:
        raise
    except d32.AppSchemaAuditError as exc:
        raise ArchiveVerificationError("snapshot controlled read failed") from exc
    except sqlite3.Error as exc:
        raise ArchiveVerificationError("snapshot SQLite read failed") from exc
    finally:
        conn.close()
    if cd.sha256_file(guarded) != before or d32._present_sidecars(guarded):
        raise SafetyBoundaryError("snapshot changed during inspection")
    return {
        "schema_version": version,
        "structure_mode": audit["classification"],
        "schema_fingerprint": snapshot_schema["fingerprint"],
        "tables": tables,
        "row_digest": _row_digest_from_tables(tables),
        "table_count": len(tables),
        "sha256": before,
        "size_bytes": os.lstat(guarded).st_size,
        "owner_ids": owners,
        "character_ids": chars,
        "character_versions": character_versions,
        "bindings": bindings,
        "watermarks": watermarks,
        "counts": {
            "character_count": len(chars),
            "active_character_count": active_chars,
            "archived_character_count": archived_chars,
            "persona_versions_count": persona_versions,
            "conversation_history_rows": history_rows,
            "memory_versions_rows": memory_versions,
            "memory_tombstone_rows": memory_tombstones,
            "relationship_rows": relationship_rows,
            "historical_authorization_rows": historical_auth,
        },
    }


def _synthetic_uuid_hex(tag: str) -> str:
    raw = _sha256_bytes(("synthetic-uuid4-" + tag).encode("utf-8"))
    return raw[:12] + "4" + raw[13:16] + "8" + raw[17:32]


def _synthetic_package_specs() -> list[dict[str, Any]]:
    def pkg(
        pid: str,
        entry: str,
        files: dict[str, bytes],
        capability: str,
        outfit_id: str,
        mapping_version: str,
    ) -> dict[str, Any]:
        file_meta = {}
        total = 0
        for rel, data in files.items():
            safe_rel = _safe_relative_path(rel, "synthetic resource")
            file_meta[safe_rel] = {
                "size": len(data),
                "sha256": _sha256_bytes(data),
            }
            total += len(data)
        return {
            "schema": 1,
            "package_id": pid,
            "package_version": "1",
            "publisher": "synthetic-test-publisher",
            "entrypoints": {"model": entry},
            "files": file_meta,
            "size": total,
            "dependencies": [],
            "runtime_compatibility": "spike-b-1",
            "platform_compatibility": ["test"],
            "capabilities": {
                "synthetic_fixture": capability,
                "outfit_id": outfit_id,
                "mapping_version": mapping_version,
            },
            "license": "LicenseRef-Synthetic-Test-Only",
            "rights_evidence": "synthetic-test-standin-no-real-asset",
            "distribution_targets": ["test"],
            "content_rating": "synthetic-test-only",
        }
    shared_files = {
        "model/model.model3.json": b'{"Version":3,"SyntheticStandin":"shared-model"}\n',
        "textures/shared.png": b"SYNTHETIC-PNG-STANDIN-shared-texture-not-real-asset",
    }
    alpha_files = {
        "outfit/alpha.png": b"SYNTHETIC-PNG-STANDIN-alpha-outfit-not-real-asset",
    }
    beta_files = {
        "outfit/beta.png": b"SYNTHETIC-PNG-STANDIN-beta-outfit-not-real-asset",
    }
    return [
        {
            "manifest": pkg(
                "syn-shared-pet", "model/model.model3.json", shared_files,
                "shared-model", "synthetic-shared-model", "synthetic-model-1",
            ),
            "data": shared_files,
        },
        {
            "manifest": pkg(
                "syn-alpha-outfit", "outfit/alpha.png", alpha_files,
                "alpha-outfit", "synthetic-alpha-outfit", "synthetic-static-1",
            ),
            "data": alpha_files,
        },
        {
            "manifest": pkg(
                "syn-beta-outfit", "outfit/beta.png", beta_files,
                "beta-outfit", "synthetic-beta-outfit", "synthetic-static-1",
            ),
            "data": beta_files,
        },
    ]


def _write_source_resource_tree(ws: d32.Workspace, specs: list[dict[str, Any]]) -> dict[str, Any]:
    root = _guard_extra_dir(ws, ws.root / "source_resources", "source resources", create=True)
    if os.listdir(root):
        raise ResourceError("source resources root not empty")
    tree = _OwnedTree(root) if False else None  # root already created; use direct safe writers below
    manifests = {}
    file_data = {}
    for spec in specs:
        manifest = validate_package_manifest(spec["manifest"])
        pid, ver = manifest["package_id"], manifest["package_version"]
        manifests[(pid, ver)] = manifest
        file_data[(pid, ver)] = dict(spec["data"])
    # exact expected dirs/files under freshly created root
    expected: list[tuple[str, bytes]] = []
    for (pid, ver), manifest in sorted(manifests.items()):
        raw = (
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")
        expected.append((f"manifests/{pid}@{ver}.json", raw))
        for rel_path in sorted(manifest["files"]):
            expected.append((f"files/{pid}/{ver}/{rel_path}", file_data[(pid, ver)][rel_path]))
    # create dirs recursively with O_EXCL inside root (owned by fixture; workspace cleanup removes)
    for rel, _data in expected:
        cur = root
        for part in rel.split("/")[:-1]:
            cur = cur / part
            if not os.path.lexists(cur):
                try:
                    os.mkdir(cur, 0o700)
                except FileExistsError as exc:
                    raise SafetyBoundaryError("source resource dir race") from exc
            st = os.lstat(cur)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
                raise SafetyBoundaryError("source resource dir unsafe")
    for rel, data in expected:
        target = root / rel
        if os.path.lexists(target) or d32._present_sidecars(target):
            raise SafetyBoundaryError("source resource file exists")
        fd: int | None = None
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(target, flags, 0o600)
            view = memoryview(data)
            total = 0
            while total < len(view):
                written = os.write(fd, view[total:])
                if type(written) is not int or written <= 0:
                    raise OSError("short write")
                total += written
            os.fsync(fd)
            os.close(fd)
            fd = None
            os.chmod(target, 0o600)
        except BaseException:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
            raise
    scan = _scan_source_resources(ws)
    return scan


def _augment_profile_database(
    ws: d32.Workspace,
    db_path: Path,
    resource_packages: dict[tuple[str, str], dict[str, Any]],
) -> None:
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=DELETE")
        owner_id, owner_actor = conn.execute(
            "SELECT o.id,a.id FROM owners o JOIN actors a ON a.owner_id=o.id AND a.kind='owner'"
        ).fetchone()
        alpha = "char-alpha"
        beta = "char-beta"
        alpha_actor = d33.md.ACTOR_CHAR_ID
        beta_actor = "actor-char-beta"
        alpha_conv = d33.md.CONV_ID
        beta_conv = "conv-beta"
        conn.execute("BEGIN IMMEDIATE")
        # 第二角色：触发器自动创建 personas/persona_versions v1
        conn.execute(
            "INSERT INTO characters(id,owner_id,state,permission_version,created_at) "
            "VALUES(?,?,'active',2,1700000010000)",
            (beta, owner_id),
        )
        conn.execute(
            "INSERT INTO actors(id,owner_id,character_id,kind) VALUES(?,?,?,'character')",
            (beta_actor, owner_id, beta),
        )
        # 人格版本：两侧均存在 v2 编辑历史
        conn.execute(
            "INSERT INTO persona_versions(owner_id,character_id,version,parent_version,"
            "restored_from,candidate_id,action,created_by,created_at) "
            "VALUES(?,?,2,1,NULL,NULL,'edit',?,1700000010200)",
            (owner_id, alpha, owner_actor),
        )
        conn.execute(
            "INSERT INTO persona_field_values(owner_id,character_id,version,field_id,"
            "field_version,value,origin_version) VALUES(?,?,2,'values',1,?,1)",
            (owner_id, alpha, '{"text":"合成角色阿尔法价值 v2"}'),
        )
        conn.execute(
            "INSERT INTO persona_change_history(owner_id,character_id,version,field_id) "
            "VALUES(?,?,2,'values')",
            (owner_id, alpha),
        )
        conn.execute(
            "INSERT INTO persona_versions(owner_id,character_id,version,parent_version,"
            "restored_from,candidate_id,action,created_by,created_at) "
            "VALUES(?,?,3,2,NULL,NULL,'edit',?,1700000010250)",
            (owner_id, alpha, owner_actor),
        )
        conn.execute(
            "INSERT INTO persona_field_values(owner_id,character_id,version,field_id,"
            "field_version,value,origin_version) VALUES(?,?,3,'values',1,?,2)",
            (owner_id, alpha, '{"text":"合成角色阿尔法价值 v3"}'),
        )
        conn.execute(
            "INSERT INTO persona_change_history(owner_id,character_id,version,field_id) "
            "VALUES(?,?,3,'values')",
            (owner_id, alpha),
        )
        conn.execute(
            "INSERT INTO persona_field_values(owner_id,character_id,version,field_id,"
            "field_version,value,origin_version) VALUES(?,?,1,'values',1,?,1)",
            (owner_id, beta, '{"text":"合成角色贝塔价值 v1"}'),
        )
        conn.execute(
            "INSERT INTO persona_versions(owner_id,character_id,version,parent_version,"
            "restored_from,candidate_id,action,created_by,created_at) "
            "VALUES(?,?,2,1,NULL,NULL,'edit',?,1700000010200)",
            (owner_id, beta, owner_actor),
        )
        conn.execute(
            "INSERT INTO persona_field_values(owner_id,character_id,version,field_id,"
            "field_version,value,origin_version) VALUES(?,?,2,'values',1,?,1)",
            (owner_id, beta, '{"text":"合成角色贝塔价值 v2"}'),
        )
        conn.execute(
            "INSERT INTO persona_change_history(owner_id,character_id,version,field_id) "
            "VALUES(?,?,2,'values')",
            (owner_id, beta),
        )
        for char_id, key in ((alpha, "persona-alpha-edit"), (beta, "persona-beta-edit")):
            conn.execute(
                "INSERT INTO persona_reviews(owner_id,character_id,request_key,request_hash,"
                "candidate_id,action,result,created_by,created_at) VALUES"
                "(?,?,?,?,NULL,'edit',?,?,1700000010300)",
                (owner_id, char_id, key, "hash-" + key, '{"ok":true}', owner_actor),
            )
            conn.execute(
                "INSERT INTO persona_locks(owner_id,character_id,field_id,locked,updated_by,updated_at) "
                "VALUES(?,?,'values',0,?,1700000010300)",
                (owner_id, char_id, owner_actor),
            )
        conn.execute(
            "INSERT INTO persona_reviews(owner_id,character_id,request_key,request_hash,"
            "candidate_id,action,result,created_by,created_at) VALUES"
            "(?,?,?,?,NULL,'edit',?,?,1700000010300)",
            (
                owner_id, alpha, "persona-alpha-edit-3", "hash-persona-alpha-edit-3",
                '{"ok":true}', owner_actor,
            ),
        )
        shared_manifest = resource_packages[("syn-shared-pet", "1")]
        alpha_manifest = resource_packages[("syn-alpha-outfit", "1")]
        beta_manifest = resource_packages[("syn-beta-outfit", "1")]
        profiles = {
            alpha: (2, "合成角色阿尔法", "合成档案阿尔法", "syn-shared-pet@1", "syn-alpha-outfit@1", 1700000010400),
            beta: (3, "合成角色贝塔", "合成档案贝塔", "syn-shared-pet@1", "syn-beta-outfit@1", 1700000010400),
        }
        core_epoch = _synthetic_uuid_hex("core-epoch")
        for cid, (version, name, desc, model_ref, outfit_ref, updated_at) in profiles.items():
            conn.execute(
                "INSERT INTO character_profiles(character_id,owner_id,version,display_name,"
                "description,language,model_ref,outfit_ref,updated_at) "
                "VALUES(?,?,?,?,?,'zh',?,?,?)",
                (cid, owner_id, version, name, desc, model_ref, outfit_ref, updated_at),
            )
            package = alpha_manifest if cid == alpha else beta_manifest
            # beta 的 pet_outfits.generation=2（曾 outfit_begin 后取消），active 仍保留
            # binding_generation=1 的历史有效票，与当前 generation 不同但合法。
            pet_generation = 1 if cid == alpha else 2
            ticket = {
                "character_id": cid,
                "profile_id": "desktop-pet",
                "core_epoch": core_epoch,
                "lease": _synthetic_uuid_hex("lease-" + cid),
                "outfit_id": package["capabilities"]["outfit_id"],
                "package_id": package["package_id"],
                "package_version": package["package_version"],
                "digest": package["files"][package["entrypoints"]["model"]]["sha256"],
                "entry_route": package["entrypoints"]["model"],
                "mapping_version": package["capabilities"]["mapping_version"],
                "binding_generation": 1,
                "selection_id": _synthetic_uuid_hex("selection-" + cid),
            }
            active = {"ticket": ticket, "activated_at": 1700000010450}
            conn.execute(
                "INSERT INTO pet_outfits(character_id,profile_id,generation,active) "
                "VALUES(?,'desktop-pet',?,?)",
                (cid, pet_generation, json.dumps(active, ensure_ascii=False, separators=(",", ":"), sort_keys=True)),
            )
        # 贝塔会话/历史/来源事件（seq 5..8）
        conn.execute(
            "INSERT INTO conversations(id,owner_id,character_id,state,version,created_at,"
            "title,metadata_revision,context_generation,context_boundary) "
            "VALUES(?,?,?,'active',3,1700000010100,'合成贝塔对话',2,2,1)",
            (beta_conv, owner_id, beta),
        )
        conn.execute(
            "INSERT INTO operations(id,input,fixture_point,fixture_call) VALUES"
            "('op-beta-1','合成贝塔问题一：喜欢什么？',NULL,NULL),"
            "('op-beta-2','合成贝塔问题二：完成',NULL,NULL)"
        )
        conn.execute(
            "INSERT INTO conversation_turns(id,operation,owner_id,character_id,"
            "conversation_id,interrupt,context_session,withdrawn_at,context_generation) "
            "VALUES('turn-beta-1','op-beta-1',?,?,?,0,NULL,NULL,2)",
            (owner_id, beta, beta_conv),
        )
        conn.execute(
            "INSERT INTO conversation_history(seq,operation,entry_key,kind,source,"
            "native_session,native_id,native_seq,content,state) VALUES"
            "(5,'op-beta-1','user:1','user','core','sess-beta','msg-beta-1',1,"
            "'合成贝塔问题一：喜欢什么？',NULL),"
            "(6,'op-beta-1','assistant:1','assistant','core','sess-beta','msg-beta-2',2,"
            "'合成贝塔回答一：喜欢合成茶。',NULL),"
            "(7,'op-beta-2','user:1','user','core','sess-beta','msg-beta-3',3,"
            "'合成贝塔问题二：完成',NULL),"
            "(8,'op-beta-2','terminal:completed','terminal','core','sess-beta',"
            "'msg-beta-4',4,NULL,'completed')"
        )
        conn.execute(
            "INSERT INTO experience_sources(source_event_id,message_id,history_seq,"
            "operation,owner_id,character_id,actor_id,subject_actor_id,conversation_id,"
            "turn_id,occurred_at,received_at,timestamp_source) VALUES"
            "('beta-evt-1','beta-msg-1',5,'op-beta-1',?,?,?,?,?, 'turn-beta-1',"
            "1730000001200,1730000001201,'core_received'),"
            "('beta-evt-2','beta-msg-2',6,'op-beta-1',?,?,?,?,?, 'turn-beta-1',"
            "1730000001300,1730000001301,'dsh_event')",
            (
                owner_id, beta, owner_actor, owner_actor, beta_conv,
                owner_id, beta, owner_actor, owner_actor, beta_conv,
            ),
        )
        conn.execute(
            "INSERT INTO memory_subjects(owner_id,character_id,id,kind,actor_id,label,created_at) VALUES"
            "(?,?,?,'owner',?,NULL,1700000010000),"
            "(?,?,?,'character',?,NULL,1700000010000)",
            (owner_id, beta, owner_actor, owner_actor, owner_id, beta, beta_actor, beta_actor),
        )
        conn.execute(
            "INSERT INTO memory_evidence(id,owner_id,character_id,source_event_id,"
            "permission_version,visibility_scope,granted_by,granted_at) VALUES"
            "('beta-ev-1',?,?,'beta-evt-1',1,'character_private',?,1730000001400),"
            "('beta-ev-2',?,?,'beta-evt-2',2,'character_private',?,1730000001410)",
            (owner_id, beta, owner_actor, owner_id, beta, owner_actor),
        )
        conn.execute(
            "INSERT INTO memory_items(id,owner_id,character_id,subject_actor_id,"
            "memory_type,topic,visibility_scope) VALUES"
            "('beta-active',?,?,?,'fact','preference.tea','character_private'),"
            "('beta-forgotten',?,?,?,'fact','preference.old','character_private'),"
            "('mem-rel-alpha',?,?,?,'summary','relationship.alpha','character_private'),"
            "('mem-rel-beta',?,?,?,'summary','relationship.beta','character_private')",
            (
                owner_id, beta, beta_actor,
                owner_id, beta, beta_actor,
                owner_id, alpha, owner_actor,
                owner_id, beta, owner_actor,
            ),
        )
        def ins_memory_review(
            rid: str, char_id: str, request_key: str, memory_id: str,
            action: str, result: str, created_at: int,
        ) -> None:
            conn.execute(
                "INSERT INTO memory_reviews(id,owner_id,character_id,request_key,request_hash,"
                "candidate_id,memory_id,action,result,created_by,created_at) "
                "VALUES(?,?,?,?,?,NULL,?,?,?,?,?)",
                (
                    rid, owner_id, char_id, request_key, "hash-" + request_key,
                    memory_id, action, result, owner_actor, created_at,
                ),
            )
        ins_memory_review("beta-review-accept", beta, "beta-req-accept", "beta-active", "accept", '{"ok":true}', 1730000000500)
        ins_memory_review("beta-review-forget", beta, "beta-req-forget", "beta-forgotten", "forget", '{"ok":true}', 1730000000600)
        ins_memory_review("beta-review-update", beta, "beta-req-update", "beta-active", "update", '{"ok":true}', 1730000000700)
        ins_memory_review("beta-rel-review", beta, "beta-rel-req", "mem-rel-beta", "accept", '{"ok":true}', 1730000000700)
        ins_memory_review("alpha-rel-review", alpha, "alpha-rel-req", "mem-rel-alpha", "accept", '{"ok":true}', 1730000000700)
        conn.execute(
            "INSERT INTO memory_versions(owner_id,character_id,memory_id,version,content,"
            "sensitivity,permission_version,occurred_at,received_at,valid_from,valid_until,"
            "confidence,importance,status,change_reason,review_id,created_by,created_at) VALUES"
            "(?,?,'beta-active',1,'合成贝塔偏好：合成茶','ordinary',1,1730000000500,"
            "1730000000501,1730000000500,NULL,0.9,0.8,'historical','accepted',"
            "'beta-review-accept',?,1730000000500),"
            "(?,?,'beta-active',2,'合成贝塔偏好：无糖合成茶','ordinary',2,1730000000700,"
            "1730000000701,1730000000700,NULL,0.95,0.8,'active','user_correction',"
            "'beta-review-update',?,1730000000700),"
            "(?,?,'beta-forgotten',1,'合成贝塔已遗忘：旧偏好','ordinary',1,1730000000600,"
            "1730000000601,1730000000600,NULL,0.8,0.7,'active','accepted',"
            "'beta-review-forget',?,1730000000600),"
            "(?,?,'mem-rel-alpha',1,'合成关系证据记忆A','ordinary',2,1730000000700,"
            "1730000000701,1730000000700,NULL,0.9,0.7,'active','accepted',"
            "'alpha-rel-review',?,1730000000700),"
            "(?,?,'mem-rel-beta',1,'合成关系证据记忆B','ordinary',2,1730000000700,"
            "1730000000701,1730000000700,NULL,0.9,0.7,'active','accepted',"
            "'beta-rel-review',?,1730000000700)",
            (
                owner_id, beta, owner_actor,
                owner_id, beta, owner_actor,
                owner_id, beta, owner_actor,
                owner_id, alpha, owner_actor,
                owner_id, beta, owner_actor,
            ),
        )
        conn.execute(
            "INSERT INTO memory_source_links(owner_id,character_id,memory_id,version,evidence_id) VALUES"
            "(?,?,'beta-active',1,'beta-ev-1'),"
            "(?,?,'beta-active',2,'beta-ev-1'),"
            "(?,?,'beta-active',2,'beta-ev-2'),"
            "(?,?,'beta-forgotten',1,'beta-ev-2'),"
            "(?,?,'mem-rel-alpha',1,'ev-1'),"
            "(?,?,'mem-rel-alpha',1,'ev-2'),"
            "(?,?,'mem-rel-beta',1,'beta-ev-1'),"
            "(?,?,'mem-rel-beta',1,'beta-ev-2')",
            (
                owner_id, beta, owner_id, beta, owner_id, beta, owner_id, beta,
                owner_id, alpha, owner_id, alpha, owner_id, beta, owner_id, beta,
            ),
        )
        cur = conn.execute(
            "INSERT INTO memory_tombstones(owner_id,character_id,memory_id,review_id,created_at) "
            "VALUES(?,?,'beta-forgotten','beta-review-forget',1730000000600)",
            (owner_id, beta),
        )
        beta_tomb_seq = cur.lastrowid
        conn.execute(
            "INSERT INTO memory_suppressed_sources(owner_id,character_id,evidence_id,tombstone_seq) "
            "VALUES(?,?,'beta-ev-2',?)",
            (owner_id, beta, beta_tomb_seq),
        )
        conn.execute(
            "INSERT INTO memory_invalidations(owner_id,character_id,memory_id,version,reason,created_at) VALUES"
            "(?,?,'beta-active',1,'superseded',1730000000700),"
            "(?,?,'beta-forgotten',1,'forgotten',1730000000600)",
            (owner_id, beta, owner_id, beta),
        )
        # 多角色关系与非空证据（每个关系候选至少两条证据链接）
        for cid, conv_id, mem_rel, active_id in (
            (alpha, alpha_conv, "mem-rel-alpha", "ev-1"),
            (beta, beta_conv, "mem-rel-beta", "beta-ev-1"),
        ):
            conn.execute(
                "INSERT INTO relationship_scopes(owner_id,character_id,scope_id,conversation_id) "
                "VALUES(?,?,'character_private',NULL)",
                (owner_id, cid),
            )
            conn.execute(
                "INSERT INTO relationships(owner_id,character_id,subject_actor_id,scope_id) "
                "VALUES(?,?,?,'character_private')",
                (owner_id, cid, owner_actor),
            )
            conn.execute(
                "INSERT INTO relationship_versions(owner_id,character_id,subject_actor_id,"
                "scope_id,version,parent_version,created_at) "
                "VALUES(?,?,?,'character_private',1,NULL,1700000009000)",
                (owner_id, cid, owner_actor),
            )
            set_id = f"rel-evset-{cid}"
            cand_id = f"rel-cand-{cid}"
            conn.execute(
                "INSERT INTO social_evidence_sets(id,owner_id,character_id,subject_actor_id,"
                "purpose,memory_id,memory_version,permission_version,authorized_by,authorized_at) "
                "VALUES(?,?,?,?,'relationship',?,1,2,?,1730000000900)",
                (set_id, owner_id, cid, owner_actor, mem_rel, owner_actor),
            )
            ev_ids = ("ev-1", "ev-2") if cid == alpha else ("beta-ev-1", "beta-ev-2")
            src_ids = ("evt-hist-1", "evt-hist-2") if cid == alpha else ("beta-evt-1", "beta-evt-2")
            for ev_id, src_id in zip(ev_ids, src_ids):
                conn.execute(
                    "INSERT INTO social_evidence_links(evidence_set_id,owner_id,character_id,"
                    "memory_id,memory_version,evidence_id,source_event_id) "
                    "VALUES(?,?,?,?,1,?,?)",
                    (set_id, owner_id, cid, mem_rel, ev_id, src_id),
                )
            conn.execute(
                "INSERT INTO relationship_candidates(id,owner_id,character_id,subject_actor_id,"
                "scope_id,dimension,base_version,evidence_set_id,purpose,suggestion,reason,"
                "extractor,model,rules_version,status,created_at) "
                "VALUES(?,?,?,?,'character_private','familiarity',0,?,'relationship',"
                "'合成关系候选','合成关系理由','synthetic-relation','none','syn-rel-1',"
                "'accepted',1730000000910)",
                (cand_id, owner_id, cid, owner_actor, set_id),
            )
            conn.execute(
                "INSERT INTO relationship_events(owner_id,character_id,subject_actor_id,"
                "scope_id,version,dimension,action,candidate_id) "
                "VALUES(?,?,?,'character_private',1,'familiarity','accept',?)",
                (owner_id, cid, owner_actor, cand_id),
            )
            conn.execute(
                "INSERT INTO relationship_reviews(owner_id,character_id,request_key,"
                "request_hash,action,candidate_id,actor_id,result,created_at) "
                "VALUES(?,?,?,?,'accept',?,?,'{\"ok\":true}',1730000000920)",
                (owner_id, cid, f"rel-review-{cid}", f"hash-rel-{cid}", cand_id, owner_actor),
            )
            conn.execute(
                "INSERT INTO relationship_consumption(owner_id,character_id,subject_actor_id,"
                "scope_id,dimension,source_event_id,candidate_id) "
                "VALUES(?,?,?,'character_private','familiarity',?,?)",
                (owner_id, cid, owner_actor, src_ids[0], cand_id),
            )
        # 额外历史权限行（授予/暂停）与基础 seed 的撤权行并存；恢复后不得产生现行授权。
        conn.execute(
            "INSERT INTO perception_grants(permission_id,owner_id,data_category,status,version,"
            "purpose,recipient,capture_scope,changed_at,expires_at) VALUES"
            "('perm-hist-granted',?,'idle_state','granted',2,'local_capture',"
            "'local_core','active_login_session',1730000000850,1730000099999)",
            (owner_id,),
        )
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def create_profile_fixture(ws: d32.Workspace, *, runtime: bool = False) -> dict[str, Any]:
    """创建非空 v25 多角色/共享资源合成资料与外部资源替身。"""
    if type(runtime) is not bool:
        raise ProfileBackupError("runtime flag invalid")
    source_name = "profile-source"
    source_db = ws.db_root / f"{source_name}.sqlite3"
    if os.path.lexists(source_db) or os.path.lexists(ws.root / "source_resources"):
        raise SafetyBoundaryError("profile fixture destination already exists")
    try:
        d33.create_historical_source(
            ws, 25, "runtime_indexes" if runtime else "pure", source_name
        )
    except d33.HistoricalMigrationError as exc:
        raise ProfileBackupError("profile base fixture creation failed") from exc
    try:
        resource_scan = _write_source_resource_tree(ws, _synthetic_package_specs())
        packages = {key: value[0] for key, value in resource_scan["manifests"].items()}
        _augment_profile_database(ws, source_db, packages)
    except BaseException:
        # 自建合成夹具失败时清理由本函数创建的固定路径（身份/类型仍检查）
        for suffix in ("-wal", "-shm", "-journal"):
            side = Path(str(source_db) + suffix)
            if os.path.lexists(side):
                try:
                    st = os.lstat(side)
                    if stat.S_ISREG(st.st_mode) and not stat.S_ISLNK(st.st_mode) and st.st_nlink == 1:
                        os.unlink(side)
                except OSError:
                    pass
        try:
            if os.path.lexists(source_db):
                st = os.lstat(source_db)
                if stat.S_ISREG(st.st_mode) and not stat.S_ISLNK(st.st_mode):
                    os.unlink(source_db)
        except OSError:
            pass
        try:
            import shutil as _shutil
            if os.path.lexists(ws.root / "source_resources"):
                _shutil.rmtree(ws.root / "source_resources")
        except OSError:
            pass
        raise
    return {
        "source_db": source_db,
        "source_resource_root": ws.root / "source_resources",
        "source_sha256": cd.sha256_file(source_db),
        "runtime": runtime,
        "resource_packages": sorted(f"{p}@{v}" for p, v in packages),
    }


def begin_wal_capture_transaction(
    source_db: Path,
    *,
    committed_description: str,
    uncommitted_description: str,
) -> sqlite3.Connection:
    """打开 WAL 写连接：提交一条合法更新并保留一条未提交更新供一致快照验证。"""
    conn = sqlite3.connect(str(source_db), isolation_level=None, timeout=SQLITE_TIMEOUT_SECONDS)
    conn.execute("PRAGMA foreign_keys=ON")
    mode = str(conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]).lower()
    if mode != "wal":
        conn.close()
        raise ProfileBackupError("WAL mode could not be established")
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(
        "UPDATE character_profiles SET description=?,updated_at=updated_at+1 "
        "WHERE character_id='char-beta'",
        (committed_description,),
    )
    conn.execute("COMMIT")
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(
        "UPDATE character_profiles SET description=?,updated_at=updated_at+1 "
        "WHERE character_id='char-beta'",
        (uncommitted_description,),
    )
    return conn


# ---- 一致快照采集、完整归档验证、预览与隔离恢复 ----
def _source_db_signature(ws: d32.Workspace, source_db: Path) -> dict[str, Any]:
    guarded = _guard_direct_file(ws, source_db, "source profile database", require_exists=True)
    if guarded != source_db:
        raise SafetyBoundaryError("source profile database path invalid")
    st = os.lstat(guarded)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise SafetyBoundaryError("source profile database must be single-link regular file")
    sidecars: dict[str, tuple[int, int]] = {}
    for suffix in ("-journal", "-wal", "-shm"):
        side = Path(str(guarded) + suffix)
        if not os.path.lexists(side):
            continue
        sst = os.lstat(side)
        if stat.S_ISLNK(sst.st_mode) or not stat.S_ISREG(sst.st_mode) or sst.st_nlink != 1:
            raise SafetyBoundaryError("source database sidecar unsafe")
        if suffix == "-journal":
            raise ResourceError("source rollback journal sidecar rejected")
        sidecars[suffix] = (sst.st_dev, sst.st_ino)
    if "-shm" in sidecars and "-wal" not in sidecars:
        raise ResourceError("source shm sidecar without WAL rejected")
    if sidecars:
        try:
            check_conn = cd.connect_readonly(guarded, timeout=SQLITE_TIMEOUT_SECONDS)
            try:
                mode = str(check_conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            finally:
                check_conn.close()
        except sqlite3.Error as exc:
            raise PreflightError("source WAL sidecars cannot be validated") from exc
        if mode != "wal":
            raise ResourceError("source database sidecars do not match WAL mode")
    db_sha = cd.sha256_file(guarded)
    wal_path = Path(str(guarded) + "-wal")
    wal_sha = cd.sha256_file(wal_path) if wal_path.exists() else None
    wal_st = os.lstat(wal_path) if wal_path.exists() else None
    return {
        "db_sha": db_sha,
        "db_size": st.st_size,
        "db_identity": (st.st_dev, st.st_ino),
        "wal_sha": wal_sha,
        "wal_size": wal_st.st_size if wal_st else 0,
        "wal_identity": (wal_st.st_dev, wal_st.st_ino) if wal_st else None,
        "sidecar_suffixes": sorted(sidecars),
    }


def _source_signature_verified(ws: d32.Workspace, source_db: Path) -> dict[str, Any]:
    try:
        return _source_db_signature(ws, source_db)
    except ProfileBackupError as exc:
        raise SourceChangedError("source database changed or became unsafe") from exc


def _same_source_signature(before: dict[str, Any], after: dict[str, Any]) -> bool:
    return (
        before["db_sha"] == after["db_sha"]
        and before["db_size"] == after["db_size"]
        and before["db_identity"] == after["db_identity"]
        and before["wal_sha"] == after["wal_sha"]
        and before["wal_size"] == after["wal_size"]
        and before["wal_identity"] == after["wal_identity"]
    )


def _check_free_space(
    ws: d32.Workspace, free_bytes_fn: Any, required_bytes: int
) -> int:
    if free_bytes_fn is None:
        try:
            free = shutil.disk_usage(ws.root).free
        except OSError as exc:
            raise PreflightError("workspace free space unavailable") from exc
    else:
        if not callable(free_bytes_fn):
            raise PreflightError("free space probe invalid")
        try:
            free = free_bytes_fn()
        except Exception as exc:
            raise PreflightError("free space probe failed") from exc
        if type(free) is not int or free < 0:
            raise PreflightError("free space probe invalid value")
    if free < required_bytes:
        raise DiskSpaceError("insufficient free space for synthetic profile operation")
    return free


def _expected_archive_layout(manifest: dict[str, Any]) -> tuple[set[str], set[str], set[str]]:
    files = {"manifest.json", "manifest.sha256", "database/profile.sqlite3"}
    resource_files: set[str] = set()
    for package in manifest["resources"]["packages"]:
        pid = package["package_id"]
        ver = package["package_version"]
        for rel in package["files"]:
            path = f"resources/packages/{pid}/{ver}/{rel}"
            files.add(path)
            resource_files.add(path)
    dirs: set[str] = set()
    for file_path in files:
        parts = file_path.split("/")
        for idx in range(1, len(parts)):
            dirs.add("/".join(parts[:idx]))
    return files, dirs, resource_files


def _call_hook(hook: Any, stage: str, *args: Any) -> None:
    if hook is not None:
        hook(stage, *args)


def _build_archive_manifest(
    ws: d32.Workspace,
    snap: dict[str, Any],
    packages: list[dict[str, Any]],
    bindings: list[dict[str, Any]],
    shared_refs: list[str],
) -> dict[str, Any]:
    file_count = sum(len(p["files"]) for p in packages)
    total_bytes = sum(p["size"] for p in packages)
    manifest = {
        "format": ARCHIVE_FORMAT,
        "format_version": ARCHIVE_VERSION,
        "archive_id": os.urandom(16).hex(),
        "exported_at": _utc_now(),
        "synthetic_only": True,
        "schema_version": SCHEMA_VERSION,
        "a_line_reference": {
            "a_line_commit": A_LINE_COMMIT,
            "a94_schema_commit": A94_SCHEMA_COMMIT,
            "store_version": SCHEMA_VERSION,
        },
        "version_info": copy.deepcopy(VERSION_INFO),
        "host_instance_id": ws.workspace_id,
        "scope": {
            "kind": "full_personal_profile",
            "owner_ids": list(snap["owner_ids"]),
            "character_ids": list(snap["character_ids"]),
            "data_categories": list(DATA_CATEGORIES),
            "excluded_categories": list(EXCLUDED_CATEGORIES),
        },
        "character_versions": copy.deepcopy(snap["character_versions"]),
        "database": {
            "path": "database/profile.sqlite3",
            "sha256": snap["sha256"],
            "size_bytes": snap["size_bytes"],
            "schema_version": snap["schema_version"],
            "structure_mode": snap["structure_mode"],
            "schema_fingerprint": snap["schema_fingerprint"],
            "row_digest": snap["row_digest"],
            "table_count": snap["table_count"],
            "tables": copy.deepcopy(snap["tables"]),
            "integrity_check": "ok",
            "foreign_key_check": "ok",
            "wal_consistent_snapshot": True,
            "journal_mode_normalized": True,
        },
        "resources": {
            "packages": copy.deepcopy(packages),
            "bindings": copy.deepcopy(bindings),
            "package_count": len(packages),
            "file_count": file_count,
            "total_bytes": total_bytes,
            "shared_package_refs": list(shared_refs),
        },
        "watermarks": copy.deepcopy(snap["watermarks"]),
        "missing_dependencies": [],
    }
    validate_archive_manifest(manifest)
    return manifest


def verify_profile_archive(ws: d32.Workspace, archive_name: str) -> dict[str, Any]:
    _safe_archive_name(archive_name)
    archives_root = _guard_extra_dir(ws, ws.root / "archives", "profile archives")
    archive_dir = archives_root / archive_name
    if not os.path.lexists(archive_dir):
        raise ArchiveVerificationError("profile archive missing")
    try:
        info = _verify_archive_dir(ws, archive_dir, allow_staging=False)
    except ArchiveVerificationError:
        raise
    except ProfileBackupError as exc:
        raise ArchiveVerificationError("profile archive invalid") from exc
    return info


def _verify_archive_dir(
    ws: d32.Workspace,
    archive_dir: Path,
    *,
    allow_staging: bool = False,
) -> dict[str, Any]:
    archives_root = _guard_extra_dir(ws, ws.root / "archives", "profile archives")
    if archive_dir.parent != archives_root:
        raise SafetyBoundaryError("archive outside profile archives root")
    if not allow_staging and (
        archive_dir.name.startswith(".") or SAFE_NAME_RE.fullmatch(archive_dir.name) is None
    ):
        raise ArchiveVerificationError("profile archive name invalid")
    dirs_before, files_before = _scan_safe_tree(archive_dir, "profile archive")
    if "manifest.sha256" not in files_before or "manifest.json" not in files_before:
        raise ArchiveVerificationError("archive manifest files missing")
    manifest_bytes = _read_file_nofollow(
        archive_dir / "manifest.json", "archive manifest",
        expected_size=files_before["manifest.json"]["size"],
    )
    sha_bytes = _read_file_nofollow(
        archive_dir / "manifest.sha256", "archive manifest hash",
        expected_size=files_before["manifest.sha256"]["size"],
    )
    manifest_sha = _sha256_bytes(manifest_bytes)
    if sha_bytes != (manifest_sha + "\n").encode("ascii"):
        raise ArchiveVerificationError("archive manifest checksum mismatch")
    try:
        manifest_obj = cd.strict_json_loads(manifest_bytes.decode("utf-8"))
    except Exception as exc:
        raise ArchiveVerificationError("archive manifest JSON invalid") from exc
    manifest = validate_archive_manifest(manifest_obj)
    if manifest["missing_dependencies"] != []:
        raise ArchiveVerificationError("archive missing dependencies not empty")
    expected_files, expected_dirs, resource_files = _expected_archive_layout(manifest)
    if set(files_before) != expected_files or dirs_before != expected_dirs:
        raise ArchiveVerificationError("archive tree has missing or extra entries")
    db_rel = "database/profile.sqlite3"
    db_bytes = _read_file_nofollow(
        archive_dir / db_rel, "archive database snapshot",
        expected_sha256=manifest["database"]["sha256"],
        expected_size=manifest["database"]["size_bytes"],
    )
    packages: dict[tuple[str, str], dict[str, Any]] = {}
    for package in manifest["resources"]["packages"]:
        packages[(package["package_id"], package["package_version"])] = copy.deepcopy(package)
        pid, ver = package["package_id"], package["package_version"]
        for rel, meta in package["files"].items():
            rel_archive = f"resources/packages/{pid}/{ver}/{rel}"
            data = _read_file_nofollow(
                archive_dir / rel_archive, "archive resource file",
                expected_sha256=meta["sha256"], expected_size=meta["size"],
            )
            if len(data) != meta["size"] or _sha256_bytes(data) != meta["sha256"]:
                raise ArchiveVerificationError("archive resource byte check failed")
    tmp_name = f"pver-{os.urandom(6).hex()}"
    tmp_db = ws.db_root / f"{tmp_name}.sqlite3"
    tmp_id: tuple[int, int] | None = None
    try:
        try:
            tmp_db, tmp_id = d33._write_owned_file(ws, tmp_db, db_bytes, "archive verify database")
        except d33.HistoricalMigrationError as exc:
            raise ArchiveVerificationError("archive database staging failed") from exc
        facts = inspect_snapshot_database(ws, tmp_db)
    finally:
        if tmp_id is not None:
            d33._cleanup_owned_path(ws, tmp_db, tmp_id, "archive verify database cleanup")
    dbm = manifest["database"]
    if (
        facts["sha256"] != dbm["sha256"]
        or facts["size_bytes"] != dbm["size_bytes"]
        or facts["schema_version"] != dbm["schema_version"]
        or facts["structure_mode"] != dbm["structure_mode"]
        or facts["schema_fingerprint"] != dbm["schema_fingerprint"]
        or facts["row_digest"] != dbm["row_digest"]
        or facts["table_count"] != dbm["table_count"]
        or facts["tables"] != dbm["tables"]
    ):
        raise ArchiveVerificationError("archive database manifest mismatch")
    if (
        facts["owner_ids"] != manifest["scope"]["owner_ids"]
        or facts["character_ids"] != manifest["scope"]["character_ids"]
        or facts["character_versions"] != manifest["character_versions"]
        or facts["watermarks"] != manifest["watermarks"]
        or facts["bindings"] != manifest["resources"]["bindings"]
    ):
        raise ArchiveVerificationError("archive scope versions bindings or watermarks mismatch")
    try:
        closure = _verify_bindings_against_packages(facts["bindings"], packages)
    except BindingConflictError as exc:
        raise ArchiveVerificationError("archive binding closure invalid") from exc
    resource_meta = manifest["resources"]
    if (
        resource_meta["package_count"] != len(packages)
        or resource_meta["file_count"] != len(resource_files)
        or resource_meta["total_bytes"] != sum(m["size"] for p in packages.values() for m in p["files"].values())
        or resource_meta["shared_package_refs"] != closure["shared"]
    ):
        raise ArchiveVerificationError("archive resource metadata mismatch")
    dirs_after, files_after = _scan_safe_tree(archive_dir, "profile archive")
    if dirs_after != dirs_before or files_after != files_before:
        raise ArchiveVerificationError("archive changed during verification")
    return {
        "archive_name": archive_dir.name,
        "archive_dir": archive_dir,
        "manifest": manifest,
        "manifest_sha256": manifest_sha,
        "database": facts,
        "packages": packages,
        "resources": {
            "package_count": len(packages),
            "file_count": len(resource_files),
            "total_bytes": resource_meta["total_bytes"],
            "shared_package_refs": list(closure["shared"]),
            "resource_files": sorted(resource_files),
        },
        "db_bytes": db_bytes,
    }


def create_profile_backup(
    ws: d32.Workspace,
    archive_name: str,
    *,
    free_bytes_fn: Any = None,
    hook: Any = None,
) -> dict[str, Any]:
    _safe_archive_name(archive_name)
    source_db = _direct_workspace_file(
        ws, "profile-source", "source profile database", require_exists=True
    )
    source_sig = _source_db_signature(ws, source_db)
    resource_scan = _scan_source_resources(ws)
    total_resource_bytes = sum(
        m["size"] for pkg, ver in resource_scan["manifests"]
        for m in resource_scan["manifests"][(pkg, ver)][0]["files"].values()
    )
    required = (
        (source_sig["db_size"] + source_sig["wal_size"] + total_resource_bytes)
        * SPACE_COPIES + SPACE_HEADROOM_BYTES
    )
    _check_free_space(ws, free_bytes_fn, required)
    archives_root_existed = os.path.lexists(ws.root / "archives")
    archives_root = _guard_extra_dir(
        ws, ws.root / "archives", "profile archives", create=True
    )
    archives_root_st = None if archives_root_existed else os.lstat(archives_root)
    final_dir = archives_root / archive_name
    if os.path.lexists(final_dir):
        raise SafetyBoundaryError("profile archive target already exists")
    stage_tree: _OwnedTree | None = None
    published: _PublishedTree | None = None
    snap_path: Path | None = None
    snap_id: tuple[int, int] | None = None
    success = False
    try:
        _call_hook(hook, "before_snapshot")
        snap_name = f"psnap-{os.urandom(6).hex()}"
        snap_path = ws.db_root / f"{snap_name}.sqlite3"
        try:
            snap_path, snap_id = d33._sqlite_backup_to_owned(
                ws, source_db, snap_path, "profile snapshot staging",
                error_cls=d33.BackupVerificationError,
            )
        except d33.HistoricalMigrationError as exc:
            raise ProfileBackupError("consistent snapshot failed") from exc
        _call_hook(hook, "after_snapshot")
        if not _same_source_signature(source_sig, _source_signature_verified(ws, source_db)):
            raise SourceChangedError("source database changed during snapshot capture")
        snap = inspect_snapshot_database(ws, snap_path)
        # 资源绑定/闭合在快照上计算，避免源库采集期间漂移。
        packages_map = {
            key: value[0] for key, value in resource_scan["manifests"].items()
        }
        closure = _verify_bindings_against_packages(snap["bindings"], packages_map)
        packages_sorted = [copy.deepcopy(packages_map[k]) for k in sorted(packages_map)]
        stage_tree = _OwnedTree(
            archives_root / f".staging-{archive_name}-{os.urandom(6).hex()}"
        )
        # 先写 SQLite 快照到归档暂存
        snap_bytes = _read_file_nofollow(
            snap_path, "snapshot staging read",
            expected_sha256=snap["sha256"], expected_size=snap["size_bytes"],
        )
        stage_tree.write_file("database/profile.sqlite3", snap_bytes)
        # 读取并写资源文件（重新读取核对源资源未变化）
        for package in packages_sorted:
            pid, ver = package["package_id"], package["package_version"]
            for rel_path in sorted(package["files"]):
                meta = package["files"][rel_path]
                data = _read_file_nofollow(
                    resource_scan["root"] / "files" / pid / ver / rel_path,
                    "source resource capture",
                    expected_sha256=meta["sha256"], expected_size=meta["size"],
                )
                stage_tree.write_file(
                    f"resources/packages/{pid}/{ver}/{rel_path}", data
                )
        manifest = _build_archive_manifest(
            ws, snap, packages_sorted, snap["bindings"], closure["shared"]
        )
        manifest_bytes = (
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")
        stage_tree.write_file("manifest.json", manifest_bytes)
        stage_tree.write_file("manifest.sha256", (_sha256_bytes(manifest_bytes) + "\n").encode("ascii"))
        _call_hook(hook, "after_resources")
        # 资源重新扫描签名核对（含清单与文件身份）
        try:
            res_after = _scan_source_resources(ws)
        except ProfileBackupError as exc:
            raise SourceChangedError("source resources changed during capture") from exc
        if res_after["signature"] != resource_scan["signature"]:
            raise SourceChangedError("source resources changed during capture")
        if not _same_source_signature(source_sig, _source_signature_verified(ws, source_db)):
            raise SourceChangedError("source database changed during capture")
        _call_hook(hook, "before_publish")
        if not _same_source_signature(source_sig, _source_signature_verified(ws, source_db)):
            raise SourceChangedError("source database changed before publish")
        try:
            res_before_publish = _scan_source_resources(ws)
        except ProfileBackupError as exc:
            raise SourceChangedError("source resources changed before publish") from exc
        if res_before_publish["signature"] != resource_scan["signature"]:
            raise SourceChangedError("source resources changed before publish")
        stage_info = _verify_archive_dir(ws, stage_tree.root, allow_staging=True)
        if stage_info["manifest_sha256"] != _sha256_bytes(manifest_bytes):
            raise ArchiveVerificationError("staged archive manifest drift")
        published = _publish_tree_no_overwrite(stage_tree, final_dir, hook=hook)
        if not stage_tree.cleanup():
            raise SafetyBoundaryError("staging residue after publish")
        stage_tree = None
        final_info = _verify_archive_dir(ws, final_dir, allow_staging=False)
        if final_info["manifest_sha256"] != _sha256_bytes(manifest_bytes):
            raise ArchiveVerificationError("published archive manifest drift")
        if not _same_source_signature(source_sig, _source_signature_verified(ws, source_db)):
            raise SourceChangedError("source database changed during publish")
        try:
            res_after_publish = _scan_source_resources(ws)
        except ProfileBackupError as exc:
            raise SourceChangedError("source resources changed during publish") from exc
        if res_after_publish["signature"] != resource_scan["signature"]:
            raise SourceChangedError("source resources changed during publish")
        success = True
        return {
            "archive_name": archive_name,
            "archive_dir": final_dir,
            "manifest": manifest,
            "manifest_sha256": _sha256_bytes(manifest_bytes),
            "database": final_info["database"],
            "resources": final_info["resources"],
            "source_sha256": source_sig["db_sha"],
        }
    except ProfileBackupError:
        raise
    except Exception as exc:
        raise ProfileBackupError("profile backup failed") from exc
    finally:
        if not success and published is not None:
            published.cleanup()
        if stage_tree is not None:
            stage_tree.cleanup()
        if snap_id is not None and snap_path is not None:
            d33._cleanup_owned_path(ws, snap_path, snap_id, "profile snapshot cleanup")
        if not success and archives_root_st is not None:
            try:
                root_now = os.lstat(archives_root)
                if (
                    stat.S_ISDIR(root_now.st_mode)
                    and (root_now.st_dev, root_now.st_ino)
                    == (archives_root_st.st_dev, archives_root_st.st_ino)
                    and not os.listdir(archives_root)
                ):
                    os.rmdir(archives_root)
            except OSError:
                pass


def _watermark_quarantine_state(
    manifest: dict[str, Any], trusted_watermarks: Any
) -> dict[str, Any]:
    wm = manifest["watermarks"]
    archive_tomb = wm["tombstone_max_seq"]
    archive_rev = wm["revoked_perception_grant_max_version"]
    supplied = trusted_watermarks is not None
    relation = "missing"
    tomb_comparison = "missing"
    rev_comparison = "missing"
    digest_equal = False
    newer_count = 0
    older_count = 0
    mixed_count = 0
    reasons: list[str] = []
    if not supplied:
        reasons.append("missing_trusted_latest_watermark")
    else:
        if (
            type(trusted_watermarks) is not dict
            or set(trusted_watermarks) != {
                "tombstone_max_seq", "revoked_perception_grant_max_version",
            }
            or not _is_nonneg_int(trusted_watermarks["tombstone_max_seq"])
            or not _is_nonneg_int(trusted_watermarks["revoked_perception_grant_max_version"])
        ):
            raise RestoreError("trusted watermark input invalid")
        trusted_tomb = trusted_watermarks["tombstone_max_seq"]
        trusted_rev = trusted_watermarks["revoked_perception_grant_max_version"]
        if trusted_tomb > archive_tomb:
            tomb_comparison = "newer"
            newer_count += 1
            reasons.append("newer_trusted_tombstone_watermark")
        elif trusted_tomb < archive_tomb:
            tomb_comparison = "older"
            older_count += 1
            reasons.append("older_trusted_tombstone_watermark")
        else:
            tomb_comparison = "equal"
        if trusted_rev > archive_rev:
            rev_comparison = "newer"
            newer_count += 1
            reasons.append("newer_trusted_revocation_watermark")
        elif trusted_rev < archive_rev:
            rev_comparison = "older"
            older_count += 1
            reasons.append("older_trusted_revocation_watermark")
        else:
            rev_comparison = "equal"
        digest_equal = tomb_comparison == "equal" and rev_comparison == "equal"
        if newer_count and older_count:
            relation = "trusted_mixed"
            mixed_count = 1
            reasons.append("mixed_trusted_watermark_directions")
        elif newer_count:
            relation = "trusted_newer"
        elif older_count:
            relation = "trusted_older"
        else:
            relation = "digest_equal"
            reasons.append("global_watermark_digest_equal_scope_merge_unverified")
    reasons.append("scope_watermark_merge_unverified")
    return {
        "trusted_watermark_supplied": supplied,
        "trusted_watermark_relation": relation,
        "trusted_watermark_digest_equal": digest_equal,
        "watermark_tombstone_comparison": tomb_comparison,
        "watermark_revocation_comparison": rev_comparison,
        "newer_watermark_conflict_count": newer_count,
        "older_watermark_conflict_count": older_count,
        "mixed_watermark_conflict_count": mixed_count,
        "scope_watermark_merged": False,
        "scope_watermark_merge_verified": False,
        "per_character_watermark_verified": False,
        "requires_watermark_merge": True,
        "quarantine_reasons": reasons,
        "quarantined": True,
    }


def _sanitized_restore_preview(
    manifest: dict[str, Any],
    facts: dict[str, Any],
    trusted_watermarks: Any,
) -> dict[str, Any]:
    qs = _watermark_quarantine_state(manifest, trusted_watermarks)
    counts = facts["counts"]
    res = manifest["resources"]
    return {
        "character_count": counts["character_count"],
        "active_character_count": counts["active_character_count"],
        "archived_character_count": counts["archived_character_count"],
        "persona_versions_count": counts["persona_versions_count"],
        "conversation_history_rows": counts["conversation_history_rows"],
        "memory_versions_rows": counts["memory_versions_rows"],
        "memory_tombstone_rows": counts["memory_tombstone_rows"],
        "relationship_rows": counts["relationship_rows"],
        "historical_authorization_rows": counts["historical_authorization_rows"],
        "resource_package_count": res["package_count"],
        "resource_file_count": res["file_count"],
        "resource_total_bytes": res["total_bytes"],
        "missing_resource_count": 0,
        "missing_dependency_count": len(manifest["missing_dependencies"]),
        "binding_conflict_count": 0,
        "corrupt_resource_count": 0,
        "extra_resource_file_count": 0,
        "watermark_tombstone_max_seq": facts["watermarks"]["tombstone_max_seq"],
        "watermark_revoked_grant_max_version": facts["watermarks"]["revoked_perception_grant_max_version"],
        "trusted_watermark_supplied": qs["trusted_watermark_supplied"],
        "trusted_watermark_relation": qs["trusted_watermark_relation"],
        "trusted_watermark_digest_equal": qs["trusted_watermark_digest_equal"],
        "watermark_tombstone_comparison": qs["watermark_tombstone_comparison"],
        "watermark_revocation_comparison": qs["watermark_revocation_comparison"],
        "newer_watermark_conflict_count": qs["newer_watermark_conflict_count"],
        "older_watermark_conflict_count": qs["older_watermark_conflict_count"],
        "mixed_watermark_conflict_count": qs["mixed_watermark_conflict_count"],
        "scope_watermark_merged": False,
        "scope_watermark_merge_verified": False,
        "scope_watermark_verification_pending": True,
        "authority_verification_pending": True,
        "per_character_watermark_verified": False,
        "requires_watermark_merge": True,
        "quarantined": True,
        "status": "quarantined",
        "quarantine_reason_count": len(qs["quarantine_reasons"]),
        "quarantine_reasons": list(qs["quarantine_reasons"]),
        "restorable": False,
        "restore_integrity_verified": True,
        "activation_allowed": False,
        "offline_activation": False,
        "activation_requires_user_confirmation": True,
        "requires_permission_reauthorization": True,
        "requires_pairing_reestablishment": True,
        "historical_grants_activated": False,
        "effective_authorization_after_restore": 0,
        "deleted_or_revoked_resurrected": False,
        "authority_verified": False,
        "version_info_marked_not_applicable": True,
        "version_probe_performed": False,
        "character_version_records_verified": True,
        "synthetic_route_mapping_only": True,
        "historical_lease_reactivated": False,
        "outfit_activation_performed": False,
        "credentials_excluded": True,
        "credentials_included": False,
        "synthetic_only": True,
    }


def preview_profile_archive(
    ws: d32.Workspace,
    archive_name: str,
    *,
    trusted_watermarks: Any = None,
) -> dict[str, Any]:
    _safe_archive_name(archive_name)
    archives_root = _guard_extra_dir(ws, ws.root / "archives", "profile archives")
    archive_dir = archives_root / archive_name
    if not os.path.lexists(archive_dir):
        raise ArchiveVerificationError("profile archive missing")
    try:
        dirs, files = _scan_safe_tree(archive_dir, "profile archive preview")
    except ProfileBackupError as exc:
        raise ArchiveVerificationError("archive tree unsafe in preview") from exc
    if "manifest.json" not in files or "manifest.sha256" not in files:
        raise ArchiveVerificationError("archive manifest unavailable for preview")
    manifest_bytes = _read_file_nofollow(
        archive_dir / "manifest.json", "archive manifest preview",
        expected_size=files["manifest.json"]["size"],
    )
    sha_bytes = _read_file_nofollow(
        archive_dir / "manifest.sha256", "archive manifest hash preview",
        expected_size=files["manifest.sha256"]["size"],
    )
    if sha_bytes != (_sha256_bytes(manifest_bytes) + "\n").encode("ascii"):
        raise ArchiveVerificationError("archive manifest checksum mismatch in preview")
    try:
        manifest = validate_archive_manifest(
            cd.strict_json_loads(manifest_bytes.decode("utf-8"))
        )
    except ArchiveVerificationError:
        raise
    except Exception as exc:
        raise ArchiveVerificationError("archive manifest invalid in preview") from exc
    expected_files, expected_dirs, resource_files = _expected_archive_layout(manifest)
    missing_resource_count = sum(1 for rel in resource_files if rel not in files)
    extra_resource_count = sum(
        1 for rel in set(files) - expected_files if rel.startswith("resources/")
    )
    missing_file_count = len(expected_files - set(files))
    missing_dir_count = len(expected_dirs - dirs)
    packages: dict[tuple[str, str], dict[str, Any]] = {}
    for package in manifest["resources"]["packages"]:
        packages[(package["package_id"], package["package_version"])] = copy.deepcopy(package)
    binding_conflicts = 0
    try:
        _verify_bindings_against_packages(manifest["resources"]["bindings"], packages)
    except BindingConflictError:
        binding_conflicts += 1
    corrupt_resource_count = 0
    for package in manifest["resources"]["packages"]:
        pid, ver = package["package_id"], package["package_version"]
        for rel, meta in package["files"].items():
            path = f"resources/packages/{pid}/{ver}/{rel}"
            if path not in files:
                continue
            try:
                _read_file_nofollow(
                    archive_dir / path, "archive resource preview",
                    expected_sha256=meta["sha256"], expected_size=meta["size"],
                )
            except ProfileBackupError:
                corrupt_resource_count += 1
    corrupt_db_count = 0
    if "database/profile.sqlite3" in files:
        try:
            _read_file_nofollow(
                archive_dir / "database/profile.sqlite3", "archive database preview",
                expected_sha256=manifest["database"]["sha256"],
                expected_size=manifest["database"]["size_bytes"],
            )
        except ProfileBackupError:
            corrupt_db_count += 1
    else:
        corrupt_db_count = 1
    qs = _watermark_quarantine_state(manifest, trusted_watermarks)
    missing_deps = len(manifest["missing_dependencies"])
    content_ok = (
        missing_resource_count == 0
        and extra_resource_count == 0
        and missing_file_count == 0
        and missing_dir_count == 0
        and binding_conflicts == 0
        and corrupt_resource_count == 0
        and corrupt_db_count == 0
        and missing_deps == 0
    )
    reasons = list(qs["quarantine_reasons"])
    if not content_ok:
        reasons.append("archive_content_conflict_or_missing")
    return {
        "preview_kind": "archive_metadata_only",
        "scope_character_count": len(manifest["scope"]["character_ids"]),
        "resource_package_count": manifest["resources"]["package_count"],
        "resource_file_count": manifest["resources"]["file_count"],
        "resource_total_bytes": manifest["resources"]["total_bytes"],
        "missing_resource_count": missing_resource_count,
        "missing_file_count": missing_file_count,
        "missing_dir_count": missing_dir_count,
        "extra_resource_file_count": extra_resource_count,
        "binding_conflict_count": binding_conflicts,
        "corrupt_resource_count": corrupt_resource_count,
        "corrupt_database_count": corrupt_db_count,
        "missing_dependency_count": missing_deps,
        "watermark_tombstone_max_seq": manifest["watermarks"]["tombstone_max_seq"],
        "watermark_revoked_grant_max_version": manifest["watermarks"]["revoked_perception_grant_max_version"],
        "trusted_watermark_supplied": qs["trusted_watermark_supplied"],
        "trusted_watermark_relation": qs["trusted_watermark_relation"],
        "trusted_watermark_digest_equal": qs["trusted_watermark_digest_equal"],
        "watermark_tombstone_comparison": qs["watermark_tombstone_comparison"],
        "watermark_revocation_comparison": qs["watermark_revocation_comparison"],
        "newer_watermark_conflict_count": qs["newer_watermark_conflict_count"],
        "older_watermark_conflict_count": qs["older_watermark_conflict_count"],
        "mixed_watermark_conflict_count": qs["mixed_watermark_conflict_count"],
        "scope_watermark_merged": False,
        "scope_watermark_merge_verified": False,
        "scope_watermark_verification_pending": True,
        "authority_verification_pending": True,
        "per_character_watermark_verified": False,
        "quarantined": True,
        "requires_watermark_merge": True,
        "status": "quarantined",
        "quarantine_reason_count": len(reasons),
        "quarantine_reasons": reasons,
        "restorable": False,
        "restore_integrity_verified": content_ok,
        "activation_allowed": False,
        "offline_activation": False,
        "activation_requires_user_confirmation": True,
        "requires_permission_reauthorization": True,
        "requires_pairing_reestablishment": True,
        "historical_grants_activated": False,
        "effective_authorization_after_restore": 0,
        "deleted_or_revoked_resurrected": False,
        "authority_verified": False,
        "version_info_marked_not_applicable": True,
        "version_probe_performed": False,
        "character_version_records_verified": content_ok,
        "synthetic_route_mapping_only": True,
        "historical_lease_reactivated": False,
        "outfit_activation_performed": False,
        "credentials_excluded": True,
        "credentials_included": False,
        "synthetic_only": True,
    }


def _archive_bytes_for_restore(
    ws: d32.Workspace, archive_info: dict[str, Any]
) -> tuple[bytes, dict[str, bytes]]:
    archive_dir = archive_info["archive_dir"]
    manifest = archive_info["manifest"]
    db_bytes = _read_file_nofollow(
        archive_dir / "database/profile.sqlite3", "restore archive database read",
        expected_sha256=manifest["database"]["sha256"],
        expected_size=manifest["database"]["size_bytes"],
    )
    resource_bytes: dict[str, bytes] = {}
    for package in manifest["resources"]["packages"]:
        pid, ver = package["package_id"], package["package_version"]
        for rel, meta in package["files"].items():
            path = f"resources/packages/{pid}/{ver}/{rel}"
            data = _read_file_nofollow(
                archive_dir / path, "restore archive resource read",
                expected_sha256=meta["sha256"], expected_size=meta["size"],
            )
            resource_bytes[f"files/{pid}/{ver}/{rel}"] = data
    return db_bytes, resource_bytes


def restore_profile_archive(
    ws: d32.Workspace,
    archive_name: str,
    restore_name: str,
    *,
    trusted_watermarks: Any = None,
    free_bytes_fn: Any = None,
    hook: Any = None,
) -> dict[str, Any]:
    _safe_archive_name(archive_name)
    _safe_archive_name(restore_name)
    archive_info = verify_profile_archive(ws, archive_name)
    manifest = archive_info["manifest"]
    db_bytes, resource_file_bytes = _archive_bytes_for_restore(ws, archive_info)
    db_size = len(db_bytes)
    resource_total = sum(len(v) for v in resource_file_bytes.values())
    manifest_resources_total = manifest["resources"]["total_bytes"]
    if sum(len(v) for v in resource_file_bytes.values()) != manifest_resources_total:
        raise RestoreError("restore resource total mismatch")
    _check_free_space(
        ws, free_bytes_fn, (db_size + resource_total) * 2 + SPACE_HEADROOM_BYTES
    )
    restored_db = ws.db_root / f"{restore_name}.sqlite3"
    if len(Path(f"{restore_name}.sqlite3").stem) > 40:
        restored_db = ws.db_root / f"restored-{restore_name}.sqlite3"
    if not SAFE_NAME_RE.fullmatch(restored_db.stem):
        raise SafetyBoundaryError("restore database name invalid")
    if os.path.lexists(restored_db) or d32._present_sidecars(restored_db):
        raise SafetyBoundaryError("restore database target already exists")
    restored_root_existed = os.path.lexists(ws.root / "restored_resources")
    restored_parent = _guard_extra_dir(
        ws, ws.root / "restored_resources", "restored resources root", create=True
    )
    restored_parent_st = None if restored_root_existed else os.lstat(restored_parent)
    restored_resources = restored_parent / restore_name
    if os.path.lexists(restored_resources):
        raise SafetyBoundaryError("restore resources target already exists")
    stage_tree: _OwnedTree | None = None
    published_resources: _PublishedTree | None = None
    stage_db: Path | None = None
    stage_db_id: tuple[int, int] | None = None
    published_db_id: tuple[int, int] | None = None
    success = False
    try:
        # 暂存恢复数据库（直接 dbs/ 供 D32 审计）与资源目录树。
        stage_name = f"srest-{os.urandom(6).hex()}"
        stage_db = ws.db_root / f"{stage_name}.sqlite3"
        try:
            stage_db, stage_db_id = d33._write_owned_file(
                ws, stage_db, db_bytes, "restore staging database"
            )
        except d33.HistoricalMigrationError as exc:
            raise RestoreError("restore database staging failed") from exc
        facts = inspect_snapshot_database(ws, stage_db)
        if (
            facts["sha256"] != manifest["database"]["sha256"]
            or facts["size_bytes"] != manifest["database"]["size_bytes"]
            or facts["tables"] != manifest["database"]["tables"]
            or facts["row_digest"] != manifest["database"]["row_digest"]
            or facts["schema_fingerprint"] != manifest["database"]["schema_fingerprint"]
            or facts["structure_mode"] != manifest["database"]["structure_mode"]
            or facts["bindings"] != manifest["resources"]["bindings"]
            or facts["watermarks"] != manifest["watermarks"]
            or facts["character_versions"] != manifest["character_versions"]
            or facts["owner_ids"] != manifest["scope"]["owner_ids"]
            or facts["character_ids"] != manifest["scope"]["character_ids"]
        ):
            raise RestoreError("restored database facts mismatch manifest")
        packages_map = archive_info["packages"]
        try:
            closure = _verify_bindings_against_packages(facts["bindings"], packages_map)
        except BindingConflictError as exc:
            raise RestoreError("restored resource closure invalid") from exc
        if closure["shared"] != manifest["resources"]["shared_package_refs"]:
            raise RestoreError("restored shared resource refs mismatch")
        stage_tree = _OwnedTree(
            restored_parent / f".staging-{restore_name}-{os.urandom(6).hex()}"
        )
        # 重建外部资源目录：manifests/ + files/（与源资源根布局一致）
        for package in manifest["resources"]["packages"]:
            pid, ver = package["package_id"], package["package_version"]
            raw_manifest = (
                json.dumps(package, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            ).encode("utf-8")
            stage_tree.write_file(f"manifests/{pid}@{ver}.json", raw_manifest)
            for rel in sorted(package["files"]):
                data = resource_file_bytes[f"files/{pid}/{ver}/{rel}"]
                stage_tree.write_file(f"files/{pid}/{ver}/{rel}", data)
        # 仅检查已暂存资源根（不发布）
        staged_resources = _scan_resources_root(stage_tree.root)
        if (
            {k: v[0] for k, v in staged_resources["manifests"].items()}
            != packages_map
        ):
            raise RestoreError("staged restore package manifests mismatch")
        preview = _sanitized_restore_preview(manifest, facts, trusted_watermarks)
        _call_hook(hook, "after_staging")
        _call_hook(hook, "before_publish")
        if os.path.lexists(restored_db) or d32._present_sidecars(restored_db):
            raise SafetyBoundaryError("restore database target appeared concurrently")
        if os.path.lexists(restored_resources):
            raise SafetyBoundaryError("restore resources target appeared concurrently")
        # 先发布资源目录树，再发布数据库；任一步失败仅清理本轮身份一致项。
        try:
            published_resources = _publish_tree_no_overwrite(
                stage_tree, restored_resources, hook=hook
            )
        except ProfileBackupError:
            raise
        if not stage_tree.cleanup():
            raise SafetyBoundaryError("restore resources staging residue")
        stage_tree = None
        # 资源树去除 manifest.json 外部元文件后校验（restored_resources 内只有 manifests/files）
        try:
            verified_resources = _scan_resources_root(restored_resources)
        except ProfileBackupError as exc:
            raise RestoreError("restored resources verification failed") from exc
        if (
            {k: v[0] for k, v in verified_resources["manifests"].items()}
            != packages_map
        ):
            raise RestoreError("restored resources manifests mismatch")
        try:
            published_db_id = d33._publish_owned_file(
                ws, stage_db, restored_db, "restore database publish"
            )
        except d33.HistoricalMigrationError as exc:
            raise RestoreError("restore database publication failed") from exc
        # 移除暂存硬链接使发布后数据库恢复单链接，再进行 D32 审计。
        if not d33._cleanup_owned_path(ws, stage_db, stage_db_id, "restore stage db cleanup"):
            raise RestoreError("restore staging cleanup failed")
        stage_db = None
        stage_db_id = None
        # D32 审计发布后的隔离数据库
        final_facts = inspect_snapshot_database(ws, restored_db)
        if (
            final_facts["sha256"] != manifest["database"]["sha256"]
            or final_facts["size_bytes"] != manifest["database"]["size_bytes"]
            or final_facts["tables"] != manifest["database"]["tables"]
            or final_facts["row_digest"] != manifest["database"]["row_digest"]
            or final_facts["schema_fingerprint"] != manifest["database"]["schema_fingerprint"]
            or final_facts["structure_mode"] != manifest["database"]["structure_mode"]
            or final_facts["bindings"] != manifest["resources"]["bindings"]
            or final_facts["watermarks"] != manifest["watermarks"]
            or final_facts["character_versions"] != manifest["character_versions"]
        ):
            raise RestoreError("restored database final facts mismatch")
        # 资源引用/字节再核对
        for package in manifest["resources"]["packages"]:
            pid, ver = package["package_id"], package["package_version"]
            for rel, meta in package["files"].items():
                data = _read_file_nofollow(
                    restored_resources / "files" / pid / ver / rel,
                    "restored resource byte verify",
                    expected_sha256=meta["sha256"], expected_size=meta["size"],
                )
                if _sha256_bytes(data) != meta["sha256"]:
                    raise RestoreError("restored resource hash mismatch")
        success = True
        return {
            "archive_name": archive_name,
            "restore_name": restore_name,
            "restored_db": restored_db,
            "restored_resources": restored_resources,
            "preview": preview,
            "manifest_sha256": archive_info["manifest_sha256"],
            "database": final_facts,
            "resource_files_verified": sum(
                1 for p in manifest["resources"]["packages"] for _ in p["files"]
            ),
            "status": preview["status"],
            "quarantined": preview["quarantined"],
            "requires_watermark_merge": preview["requires_watermark_merge"],
            "trusted_watermark_relation": preview["trusted_watermark_relation"],
            "trusted_watermark_digest_equal": preview["trusted_watermark_digest_equal"],
            "scope_watermark_merged": False,
            "scope_watermark_merge_verified": False,
            "scope_watermark_verification_pending": True,
            "authority_verification_pending": True,
            "per_character_watermark_verified": False,
            "authority_verified": False,
            "activation_allowed": False,
            "offline_activation": False,
            "synthetic_route_mapping_only": True,
            "historical_lease_reactivated": False,
            "outfit_activation_performed": False,
            "product_activation": False,
            "in_place_upgrade": False,
        }
    except ProfileBackupError:
        raise
    except Exception as exc:
        raise RestoreError("isolated profile restore failed") from exc
    finally:
        if not success:
            if published_resources is not None:
                published_resources.cleanup()
            if published_db_id is not None:
                # 发布后的 DB 身份等于暂存链接身份；清理仅按该身份。
                d33._cleanup_owned_path(ws, restored_db, published_db_id, "restore db cleanup")
            if stage_tree is not None:
                stage_tree.cleanup()
            if stage_db_id is not None and stage_db is not None:
                d33._cleanup_owned_path(ws, stage_db, stage_db_id, "restore stage db cleanup")
            if restored_parent_st is not None:
                try:
                    root_now = os.lstat(restored_parent)
                    if (
                        stat.S_ISDIR(root_now.st_mode)
                        and (root_now.st_dev, root_now.st_ino)
                        == (restored_parent_st.st_dev, restored_parent_st.st_ino)
                        and not os.listdir(restored_parent)
                    ):
                        os.rmdir(restored_parent)
                except OSError:
                    pass
        else:
            if stage_db_id is not None and stage_db is not None:
                d33._cleanup_owned_path(ws, stage_db, stage_db_id, "restore stage db cleanup")


def copy_profile_archive(
    source_ws: d32.Workspace,
    source_name: str,
    dest_ws: d32.Workspace,
    dest_name: str | None = None,
) -> dict[str, Any]:
    """把已验证归档按字节复制到另一个本轮工作区（用于源不可用后的隔离恢复证明）。"""
    _safe_archive_name(source_name)
    target_name = source_name if dest_name is None else dest_name
    _safe_archive_name(target_name)
    info = verify_profile_archive(source_ws, source_name)
    manifest = info["manifest"]
    expected_files, _dirs, _res = _expected_archive_layout(manifest)
    dest_archives_existed = os.path.lexists(dest_ws.root / "archives")
    dest_archives = _guard_extra_dir(
        dest_ws, dest_ws.root / "archives", "destination archives", create=True
    )
    dest_archives_st = None if dest_archives_existed else os.lstat(dest_archives)
    final_dir = dest_archives / target_name
    if os.path.lexists(final_dir):
        raise SafetyBoundaryError("destination archive exists")
    stage: _OwnedTree | None = None
    published: _PublishedTree | None = None
    success = False
    try:
        stage = _OwnedTree(
            dest_archives / f".staging-copy-{target_name}-{os.urandom(6).hex()}"
        )
        for rel in sorted(expected_files):
            data = _read_file_nofollow(info["archive_dir"] / rel, "archive copy source")
            stage.write_file(rel, data)
        # 字节复核：清单/manifest sha 与数据库/资源哈希都由目的验证再校一次。
        published = _publish_tree_no_overwrite(stage, final_dir)
        if not stage.cleanup():
            raise SafetyBoundaryError("archive copy staging residue")
        stage = None
        dest_info = verify_profile_archive(dest_ws, target_name)
        if dest_info["manifest_sha256"] != info["manifest_sha256"]:
            raise ArchiveVerificationError("copied archive manifest drift")
        success = True
        return dest_info
    except ProfileBackupError:
        raise
    except Exception as exc:
        raise ProfileBackupError("profile archive copy failed") from exc
    finally:
        if not success and published is not None:
            published.cleanup()
        if stage is not None:
            stage.cleanup()
        if not success and dest_archives_st is not None:
            try:
                root_now = os.lstat(dest_archives)
                if (
                    stat.S_ISDIR(root_now.st_mode)
                    and (root_now.st_dev, root_now.st_ino)
                    == (dest_archives_st.st_dev, dest_archives_st.st_ino)
                    and not os.listdir(dest_archives)
                ):
                    os.rmdir(dest_archives)
            except OSError:
                pass


def make_source_fixture_unavailable(ws: d32.Workspace) -> dict[str, bool]:
    """仅在合成工作区移除本轮夹具源库/源资源，验证恢复只依赖归档。"""
    source_db = _direct_workspace_file(
        ws, "profile-source", "source profile database", require_exists=False
    )
    resource_root = _guard_extra_dir(
        ws, ws.root / "source_resources", "source resources"
    )
    _scan_safe_tree(resource_root, "source resources removal")
    for suffix in ("-journal", "-wal", "-shm"):
        side = Path(str(source_db) + suffix)
        if os.path.lexists(side):
            sst = os.lstat(side)
            if stat.S_ISLNK(sst.st_mode) or not stat.S_ISREG(sst.st_mode):
                raise SafetyBoundaryError("source sidecar unsafe for removal")
            os.unlink(side)
    if os.path.lexists(source_db):
        st = os.lstat(source_db)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise SafetyBoundaryError("source database unsafe for removal")
        os.unlink(source_db)
    shutil.rmtree(resource_root)
    return {
        "source_db_absent": not os.path.lexists(source_db),
        "source_resources_absent": not os.path.lexists(resource_root),
    }


# ---- 脱敏演练场景、报告校验与 CLI ----
def _new_scenario(name: str) -> tuple[dict[str, bool], dict[str, int]]:
    return (
        {key: False for key in SCENARIO_CHECKS[name]},
        {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    )


def _expect_reject(operation: Any, expected_errors: tuple[type[BaseException], ...], msg: str) -> None:
    try:
        operation()
    except expected_errors:
        return
    raise ProfileBackupError(msg)


def _tree_hash(root: Path) -> str:
    rows: list[list[Any]] = []
    for cur, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        files.sort()
        base = Path(cur)
        rel_base = "" if base == root else base.relative_to(root).as_posix()
        for name in files:
            p = base / name
            rel = f"{rel_base}/{name}" if rel_base else name
            rows.append([rel, cd.sha256_file(p), os.lstat(p).st_size])
        for name in dirs:
            p = base / name
            rel = f"{rel_base}/{name}" if rel_base else name
            st = os.lstat(p)
            if stat.S_ISLNK(st.st_mode):
                raise ProfileBackupError("variant tree contains symlink")
            rows.append([rel + "/", "dir", 0])
    return _sha256_bytes(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _clone_variant(ws: d32.Workspace, base_name: str, variant_name: str) -> Path:
    copy_profile_archive(ws, base_name, ws, variant_name)
    return ws.root / "archives" / variant_name


def _rewrite_manifest(archive_dir: Path, manifest_obj: dict[str, Any]) -> None:
    raw = (json.dumps(manifest_obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    (archive_dir / "manifest.json").write_bytes(raw)
    (archive_dir / "manifest.sha256").write_bytes((_sha256_bytes(raw) + "\n").encode("ascii"))


def _write_variant_file(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        view = memoryview(data)
        total = 0
        while total < len(view):
            n = os.write(fd, view[total:])
            if type(n) is not int or n <= 0:
                raise OSError("short write")
            total += n
        os.fsync(fd)
    finally:
        os.close(fd)


def _scenario_pure_profile_flow(owned: list[Path]) -> dict[str, Any]:
    name = SCENARIO_NAMES[0]
    checks, summary = _new_scenario(name)
    ws = d32.Workspace.create()
    owned.append(ws.root)
    fresh: d32.Workspace | None = None
    try:
        ref = verify_reference()
        if not ref["ok"] or not ref["manifest_sha256_verified"] or not ref["production_asset_tables_absent"]:
            raise ProfileBackupError("A-line reference verification failed")
        summary["pure_reference_checks"] += 1
        fixture = create_profile_fixture(ws, runtime=False)
        source_db = fixture["source_db"]
        source_sig_before = _source_db_signature(ws, source_db)
        res_before = _scan_source_resources(ws)
        # 夹具与资源闭合（两角色共享 syn-shared-pet@1，多资源包）
        facts_pre = inspect_snapshot_database(ws, source_db)
        packages_pre = {k: v[0] for k, v in res_before["manifests"].items()}
        closure_pre = _verify_bindings_against_packages(facts_pre["bindings"], packages_pre)
        if (
            facts_pre["structure_mode"] != "pure_sql_baseline"
            or len(facts_pre["character_ids"]) != 2
            or len(facts_pre["owner_ids"]) != 1
            or facts_pre["counts"]["persona_versions_count"] != 5
            or facts_pre["character_versions"] != [
                {"character_id": "char-alpha", "profile_version": 2, "persona_versions": [1, 2, 3], "latest_persona_version": 3},
                {"character_id": "char-beta", "profile_version": 3, "persona_versions": [1, 2], "latest_persona_version": 2},
            ]
            or facts_pre["bindings"][1]["outfit_generation"] != 2
            or facts_pre["bindings"][1]["active_binding_generation"] != 1
            or facts_pre["counts"]["conversation_history_rows"] < 8
            or facts_pre["counts"]["memory_versions_rows"] < 8
            or facts_pre["counts"]["relationship_rows"] != 2
            or facts_pre["watermarks"]["tombstone_max_seq"] != 2
            or facts_pre["watermarks"]["revoked_perception_grant_max_version"] != 3
            or facts_pre["watermarks"]["revoked_perception_grant_rows"] != 1
            or facts_pre["watermarks"]["granted_or_paused_perception_grant_rows"] != 1
            or facts_pre["watermarks"]["memory_review_max_seq"] < 8
            or closure_pre["shared"] != ["syn-shared-pet@1"]
            or len(closure_pre["referenced"]) != 3
        ):
            raise ProfileBackupError("pure v25 multi-role fixture facts invalid")
        summary["pure_binding_closure_checks"] += 1
        # WAL 已提交更新 + 未提交事务期间采集一致快照
        committed_marker = "合成已提交-WAL-快照-标记"
        uncommitted_marker = "合成未提交-事务-不得进入快照"
        wal = begin_wal_capture_transaction(
            source_db,
            committed_description=committed_marker,
            uncommitted_description=uncommitted_marker,
        )
        sig_wal = _source_db_signature(ws, source_db)
        try:
            backup = create_profile_backup(ws, "pure-backup")
            sig_after_wal = _source_db_signature(ws, source_db)
        finally:
            wal.rollback()
            wal.close()
        manifest = backup["manifest"]
        if (
            manifest["format"] != ARCHIVE_FORMAT
            or manifest["schema_version"] != 25
            or manifest["a_line_reference"]["a_line_commit"] != A_LINE_COMMIT
            or manifest["scope"]["character_ids"] != ["char-alpha", "char-beta"]
            or manifest["scope"]["excluded_categories"] != list(EXCLUDED_CATEGORIES)
            or manifest["database"]["wal_consistent_snapshot"] is not True
            or manifest["database"]["journal_mode_normalized"] is not True
            or manifest["database"]["table_count"] != 98
            or manifest["resources"]["package_count"] != 3
            or manifest["resources"]["file_count"] != 4
            or manifest["resources"]["total_bytes"] != 196
            or manifest["resources"]["shared_package_refs"] != ["syn-shared-pet@1"]
            or len(manifest["resources"]["bindings"]) != 2
            or manifest["missing_dependencies"] != []
            or manifest["watermarks"]["tombstone_max_seq"] != 2
            or manifest["watermarks"]["revoked_perception_grant_max_version"] != 3
            or manifest["version_info"] != VERSION_INFO
            or manifest["character_versions"] != facts_pre["character_versions"]
            or manifest["resources"]["bindings"][1]["outfit_generation"] != 2
            or manifest["resources"]["bindings"][1]["active_binding_generation"] != 1
        ):
            raise ProfileBackupError("pure archive manifest facts invalid")
        summary["pure_persona_profile_version_checks"] += 1
        summary["pure_backup_archives_verified"] += 1
        summary["pure_binding_closure_checks"] += 1
        # 源签名在正常 WAL 未提交事务下保持稳定
        if not _same_source_signature(sig_wal, sig_after_wal):
            raise SourceChangedError("source signature drifted during WAL capture")
        summary["pure_wal_committed_snapshots_verified"] += 1
        # 校验归档 + 无信任水位预览保持隔离
        verified = verify_profile_archive(ws, "pure-backup")
        if verified["database"]["row_digest"] != manifest["database"]["row_digest"]:
            raise ArchiveVerificationError("pure archive row digest mismatch")
        preview = preview_profile_archive(ws, "pure-backup")
        if (
            preview["missing_resource_count"] != 0
            or preview["binding_conflict_count"] != 0
            or preview["quarantined"] is not True
            or preview["trusted_watermark_relation"] != "missing"
            or preview["activation_allowed"] is not False
            or preview["offline_activation"] is not False
            or preview["historical_grants_activated"] is not False
            or preview["restorable"] is not False
            or preview["requires_watermark_merge"] is not True
            or preview["authority_verified"] is not False
            or preview["scope_watermark_merged"] is not False
            or preview["scope_watermark_merge_verified"] is not False
            or preview["version_info_marked_not_applicable"] is not True
            or preview["version_probe_performed"] is not False
            or preview["character_version_records_verified"] is not True
        ):
            raise ProfileBackupError("pure archive preview quarantine invalid")
        summary["pure_preview_quarantine_checks"] += 1
        summary["pure_backup_archives_verified"] += 1
        summary["pure_d32_audits_passed"] += 1
        # 仅凭归档复制到全新隔离工作区，源库/源资源不可用
        fresh = d32.Workspace.create()
        owned.append(fresh.root)
        copy_profile_archive(ws, "pure-backup", fresh, "copied-pure")
        summary["pure_backup_archives_verified"] += 1
        unavail = make_source_fixture_unavailable(ws)
        if not unavail["source_db_absent"] or not unavail["source_resources_absent"]:
            raise SafetyBoundaryError("synthetic source unavailable step failed")
        summary["pure_source_unavailable_checks"] += 1
        restored = restore_profile_archive(fresh, "copied-pure", "restored-pure")
        restored_db = restored["restored_db"]
        restored_resources = restored["restored_resources"]
        # 逐表逐列与 manifest 核对（database facts + 表/列数量）
        if (
            restored["database"]["sha256"] != manifest["database"]["sha256"]
            or restored["database"]["tables"] != manifest["database"]["tables"]
            or restored["database"]["row_digest"] != manifest["database"]["row_digest"]
            or restored["database"]["table_count"] != 98
            or restored["database"]["structure_mode"] != "pure_sql_baseline"
        ):
            raise RestoreError("restored pure database table/column mismatch")
        summary["pure_full_table_column_row_checks"] += restored["database"]["table_count"]
        # 验证恢复后的快照描述（已提交更新在、未提交事务不在）
        try:
            conn = d32.open_controlled_connection(fresh, restored_db)
            try:
                value = conn.execute(
                    "SELECT description FROM character_profiles WHERE character_id='char-beta'"
                ).fetchone()[0]
            finally:
                conn.close()
        except d32.SafetyBoundaryError as exc:
            raise RestoreError("restored database controlled read rejected") from exc
        if value != committed_marker or value == uncommitted_marker:
            raise RestoreError("restored WAL consistent snapshot content mismatch")
        summary["pure_wal_committed_snapshots_verified"] += 1
        summary["pure_fresh_restores_verified"] += 1
        summary["pure_d32_audits_passed"] += 1
        summary["pure_d32_audits_passed"] += 1
        # 恢复资源根逐文件字节与绑定闭合
        scan_restored = _scan_resources_root(restored_resources)
        restored_packages = {k: v[0] for k, v in scan_restored["manifests"].items()}
        if restored_packages != {
            (p["package_id"], p["package_version"]): p
            for p in manifest["resources"]["packages"]
        }:
            raise RestoreError("restored resource package manifests mismatch")
        closure_restored = _verify_bindings_against_packages(
            restored["database"]["bindings"], restored_packages
        )
        if (
            closure_restored["shared"] != ["syn-shared-pet@1"]
            or len(closure_restored["referenced"]) != 3
        ):
            raise RestoreError("restored resource closure mismatch")
        # 逐资源文件原始字节核对（与归档 manifest 哈希/大小一致）
        for (pid, ver), package in restored_packages.items():
            for rel, meta in package["files"].items():
                data = (restored_resources / "files" / pid / ver / rel).read_bytes()
                if len(data) != meta["size"] or _sha256_bytes(data) != meta["sha256"]:
                    raise RestoreError("restored resource byte mismatch")
                summary["pure_resource_files_byte_verified"] += 1
        summary["pure_binding_closure_checks"] += 1
        rp = restored["preview"]
        if (
            rp["missing_resource_count"] != 0
            or rp["binding_conflict_count"] != 0
            or rp["resource_file_count"] != 4
            or rp["character_count"] != 2
            or rp["quarantined"] is not True
            or rp["trusted_watermark_relation"] != "missing"
            or rp["activation_allowed"] is not False
            or rp["offline_activation"] is not False
            or rp["requires_permission_reauthorization"] is not True
            or rp["requires_pairing_reestablishment"] is not True
            or rp["historical_grants_activated"] is not False
            or rp["effective_authorization_after_restore"] != 0
            or rp["deleted_or_revoked_resurrected"] is not False
            or rp["credentials_excluded"] is not True
            or rp["credentials_included"] is not False
            or rp["watermark_tombstone_max_seq"] != 2
            or rp["watermark_revoked_grant_max_version"] != 3
            or rp["restorable"] is not False
            or rp["requires_watermark_merge"] is not True
            or rp["authority_verified"] is not False
            or rp["scope_watermark_merged"] is not False
            or rp["scope_watermark_merge_verified"] is not False
            or restored["database"]["character_versions"] != manifest["character_versions"]
            or restored["database"]["bindings"][1]["active_binding_generation"] != 1
            or restored["database"]["bindings"][1]["outfit_generation"] != 2
        ):
            raise RestoreError("restored pure preview invalid")
        # 恢复库水印/删除/撤权历史未复活
        try:
            conn = d32.open_controlled_connection(fresh, restored_db)
            try:
                tomb = conn.execute("SELECT count(*),max(seq) FROM memory_tombstones").fetchone()
                sup = conn.execute("SELECT count(*) FROM memory_suppressed_sources").fetchone()[0]
                rev = conn.execute(
                    "SELECT count(*),max(version) FROM perception_grants WHERE status='revoked'"
                ).fetchone()
                inval = conn.execute("SELECT count(*) FROM memory_invalidations WHERE reason IN ('forgotten','superseded')").fetchone()[0]
            finally:
                conn.close()
        except d32.SafetyBoundaryError as exc:
            raise RestoreError("restored watermark read rejected") from exc
        if tomb != (2, 2) or sup != 2 or rev != (1, 3) or inval < 3:
            raise RestoreError("restored tombstone/revocation history changed")
        summary["pure_preview_quarantine_checks"] += 1
        _ = source_sig_before
        checks["reference_manifest_and_a_line_contract_verified"] = True
        checks["pure_v25_multi_role_fixture_and_resource_closure_verified"] = True
        checks["wal_consistent_snapshot_committed_only"] = True
        checks["archive_manifest_hash_database_and_resources_verified"] = True
        checks["source_db_and_resources_unavailable_fresh_workspace_restore"] = True
        checks["restored_tables_columns_resources_bytes_and_d32_audit_match"] = True
        checks["sanitized_preview_quarantined_no_offline_activation"] = True
        checks["archive_version_info_persona_profile_and_historical_binding_verified"] = True
        checks["cleanup_ok"] = True
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        try:
            if fresh is not None:
                fresh.cleanup()
        finally:
            ws.cleanup()
            if ws.root.exists() or (fresh is not None and fresh.root.exists()):
                raise SafetyBoundaryError("scenario workspace cleanup incomplete")


def _scenario_runtime_profile_flow(owned: list[Path]) -> dict[str, Any]:
    name = SCENARIO_NAMES[1]
    checks, summary = _new_scenario(name)
    ws = d32.Workspace.create()
    owned.append(ws.root)
    fresh: d32.Workspace | None = None
    try:
        fixture = create_profile_fixture(ws, runtime=True)
        facts_pre = inspect_snapshot_database(ws, fixture["source_db"])
        scan_pre = _scan_source_resources(ws)
        packages_pre = {k: v[0] for k, v in scan_pre["manifests"].items()}
        closure_pre = _verify_bindings_against_packages(facts_pre["bindings"], packages_pre)
        if (
            facts_pre["structure_mode"] != "runtime_a94_complete"
            or closure_pre["shared"] != ["syn-shared-pet@1"]
            or len(facts_pre["character_ids"]) != 2
        ):
            raise ProfileBackupError("runtime fixture facts invalid")
        summary["runtime_shared_package_checks"] += 1
        backup = create_profile_backup(ws, "runtime-backup")
        manifest = backup["manifest"]
        if (
            manifest["database"]["structure_mode"] != "runtime_a94_complete"
            or manifest["database"]["table_count"] != 98
            or manifest["resources"]["shared_package_refs"] != ["syn-shared-pet@1"]
        ):
            raise ArchiveVerificationError("runtime archive manifest invalid")
        summary["runtime_archives_verified"] += 1
        verify_profile_archive(ws, "runtime-backup")
        summary["runtime_archives_verified"] += 1
        summary["runtime_d32_runtime_audits_passed"] += 1
        if (
            manifest["version_info"] != VERSION_INFO
            or manifest["character_versions"] != facts_pre["character_versions"]
            or manifest["resources"]["bindings"][1]["outfit_generation"] != 2
            or manifest["resources"]["bindings"][1]["active_binding_generation"] != 1
            or facts_pre["character_versions"][0]["profile_version"] == facts_pre["character_versions"][0]["latest_persona_version"]
            or facts_pre["character_versions"][1]["profile_version"] == facts_pre["character_versions"][1]["latest_persona_version"]
        ):
            raise ProfileBackupError("runtime version info or persona profile version contract invalid")
        summary["runtime_persona_profile_version_checks"] += 1
        # 缺失可信最新水位 -> 隔离
        p_missing = preview_profile_archive(ws, "runtime-backup")
        if (
            p_missing["quarantined"] is not True
            or p_missing["trusted_watermark_relation"] != "missing"
            or p_missing["activation_allowed"] is not False
            or p_missing["offline_activation"] is not False
            or p_missing["restorable"] is not False
            or p_missing["restore_integrity_verified"] is not True
            or p_missing["requires_watermark_merge"] is not True
            or p_missing["authority_verified"] is not False
            or p_missing["scope_watermark_merged"] is not False
            or p_missing["scope_watermark_merge_verified"] is not False
            or "missing_trusted_latest_watermark" not in p_missing["quarantine_reasons"]
            or "scope_watermark_merge_unverified" not in p_missing["quarantine_reasons"]
        ):
            raise RestoreError("missing trusted watermark preview not quarantined")
        summary["runtime_missing_watermark_preview_checks"] += 1
        # 更新的墓碑水位 -> 冲突/隔离
        p_tomb = preview_profile_archive(
            ws, "runtime-backup",
            trusted_watermarks={"tombstone_max_seq": 3, "revoked_perception_grant_max_version": 3},
        )
        if (
            p_tomb["quarantined"] is not True
            or p_tomb["trusted_watermark_relation"] != "trusted_newer"
            or p_tomb["newer_watermark_conflict_count"] != 1
            or p_tomb["older_watermark_conflict_count"] != 0
            or p_tomb["mixed_watermark_conflict_count"] != 0
            or p_tomb["activation_allowed"] is not False
            or p_tomb["restorable"] is not False
            or "newer_trusted_tombstone_watermark" not in p_tomb["quarantine_reasons"]
        ):
            raise RestoreError("newer tombstone preview invalid")
        summary["runtime_newer_tombstone_preview_checks"] += 1
        # 更新的撤权水位 -> 冲突/隔离
        p_rev = preview_profile_archive(
            ws, "runtime-backup",
            trusted_watermarks={"tombstone_max_seq": 2, "revoked_perception_grant_max_version": 4},
        )
        if (
            p_rev["quarantined"] is not True
            or p_rev["trusted_watermark_relation"] != "trusted_newer"
            or p_rev["newer_watermark_conflict_count"] != 1
            or p_rev["older_watermark_conflict_count"] != 0
            or p_rev["activation_allowed"] is not False
            or p_rev["restorable"] is not False
            or "newer_trusted_revocation_watermark" not in p_rev["quarantine_reasons"]
        ):
            raise RestoreError("newer revocation preview invalid")
        summary["runtime_newer_revocation_preview_checks"] += 1
        # 更旧水位输入 (0,0) 必须可辨识并保持隔离
        p_older = preview_profile_archive(
            ws, "runtime-backup",
            trusted_watermarks={"tombstone_max_seq": 0, "revoked_perception_grant_max_version": 0},
        )
        if (
            p_older["quarantined"] is not True
            or p_older["trusted_watermark_relation"] != "trusted_older"
            or p_older["trusted_watermark_digest_equal"] is not False
            or p_older["newer_watermark_conflict_count"] != 0
            or p_older["older_watermark_conflict_count"] != 2
            or p_older["mixed_watermark_conflict_count"] != 0
            or p_older["watermark_tombstone_comparison"] != "older"
            or p_older["watermark_revocation_comparison"] != "older"
            or p_older["restorable"] is not False
            or p_older["requires_watermark_merge"] is not True
            or p_older["authority_verified"] is not False
            or p_older["activation_allowed"] is not False
            or "older_trusted_tombstone_watermark" not in p_older["quarantine_reasons"]
            or "older_trusted_revocation_watermark" not in p_older["quarantine_reasons"]
        ):
            raise RestoreError("older trusted watermark preview invalid")
        summary["runtime_older_watermark_preview_checks"] += 1
        # 混合方向（墓碑更新、撤权更旧）必须可辨识并保持隔离
        p_mixed = preview_profile_archive(
            ws, "runtime-backup",
            trusted_watermarks={"tombstone_max_seq": 3, "revoked_perception_grant_max_version": 1},
        )
        if (
            p_mixed["quarantined"] is not True
            or p_mixed["trusted_watermark_relation"] != "trusted_mixed"
            or p_mixed["trusted_watermark_digest_equal"] is not False
            or p_mixed["newer_watermark_conflict_count"] != 1
            or p_mixed["older_watermark_conflict_count"] != 1
            or p_mixed["mixed_watermark_conflict_count"] != 1
            or p_mixed["watermark_tombstone_comparison"] != "newer"
            or p_mixed["watermark_revocation_comparison"] != "older"
            or p_mixed["restorable"] is not False
            or p_mixed["requires_watermark_merge"] is not True
            or p_mixed["authority_verified"] is not False
            or p_mixed["activation_allowed"] is not False
            or "mixed_trusted_watermark_directions" not in p_mixed["quarantine_reasons"]
            or "newer_trusted_tombstone_watermark" not in p_mixed["quarantine_reasons"]
            or "older_trusted_revocation_watermark" not in p_mixed["quarantine_reasons"]
        ):
            raise RestoreError("mixed trusted watermark preview invalid")
        summary["runtime_mixed_watermark_preview_checks"] += 1
        # 全局两项相等仅报告摘要相等，仍不得解除隔离/宣称已合并
        p_equal = preview_profile_archive(
            ws, "runtime-backup",
            trusted_watermarks={"tombstone_max_seq": 2, "revoked_perception_grant_max_version": 3},
        )
        if (
            p_equal["quarantined"] is not True
            or p_equal["trusted_watermark_relation"] != "digest_equal"
            or p_equal["trusted_watermark_digest_equal"] is not True
            or p_equal["newer_watermark_conflict_count"] != 0
            or p_equal["older_watermark_conflict_count"] != 0
            or p_equal["mixed_watermark_conflict_count"] != 0
            or p_equal["restorable"] is not False
            or p_equal["requires_watermark_merge"] is not True
            or p_equal["authority_verified"] is not False
            or p_equal["scope_watermark_merged"] is not False
            or p_equal["scope_watermark_merge_verified"] is not False
            or p_equal["per_character_watermark_verified"] is not False
            or p_equal["activation_allowed"] is not False
            or p_equal["offline_activation"] is not False
            or p_equal["historical_grants_activated"] is not False
            or "global_watermark_digest_equal_scope_merge_unverified" not in p_equal["quarantine_reasons"]
            or "scope_watermark_merge_unverified" not in p_equal["quarantine_reasons"]
        ):
            raise RestoreError("equal trusted watermark preview invalid")
        summary["runtime_equal_watermark_preview_checks"] += 1
        # 隔离工作区恢复：缺失/更旧/混合/相等/更新五种输入均须隔离、绝不激活
        fresh = d32.Workspace.create()
        owned.append(fresh.root)
        copy_profile_archive(ws, "runtime-backup", fresh, "copied-runtime")
        summary["runtime_archives_verified"] += 1
        make_source_fixture_unavailable(ws)
        summary["runtime_source_unavailable_checks"] += 1
        restore_variants = (
            ("restored-missing", None, "missing", 0, 0, 0, False),
            ("restored-older", {"tombstone_max_seq": 0, "revoked_perception_grant_max_version": 0}, "trusted_older", 0, 2, 0, False),
            ("restored-mixed", {"tombstone_max_seq": 3, "revoked_perception_grant_max_version": 1}, "trusted_mixed", 1, 1, 1, False),
            ("restored-equal", {"tombstone_max_seq": 2, "revoked_perception_grant_max_version": 3}, "digest_equal", 0, 0, 0, True),
            ("restored-newer", {"tombstone_max_seq": 3, "revoked_perception_grant_max_version": 4}, "trusted_newer", 2, 0, 0, False),
        )
        first_restored: dict[str, Any] | None = None
        for restore_name, trusted, relation, new_c, old_c, mix_c, digest_eq in restore_variants:
            restored = restore_profile_archive(
                fresh, "copied-runtime", restore_name, trusted_watermarks=trusted
            )
            if first_restored is None:
                first_restored = restored
            if (
                restored["database"]["structure_mode"] != "runtime_a94_complete"
                or restored["database"]["sha256"] != manifest["database"]["sha256"]
                or restored["database"]["tables"] != manifest["database"]["tables"]
                or restored["database"]["row_digest"] != manifest["database"]["row_digest"]
                or restored["database"]["table_count"] != 98
                or restored["database"]["character_versions"] != manifest["character_versions"]
                or restored["database"]["watermarks"]["tombstone_max_seq"] != 2
                or restored["database"]["watermarks"]["revoked_perception_grant_max_version"] != 3
            ):
                raise RestoreError("runtime restored database mismatch")
            rp = restored["preview"]
            if (
                restored["status"] != "quarantined"
                or restored["quarantined"] is not True
                or restored["requires_watermark_merge"] is not True
                or restored["trusted_watermark_relation"] != relation
                or restored["trusted_watermark_digest_equal"] is not digest_eq
                or restored["scope_watermark_merged"] is not False
                or restored["scope_watermark_merge_verified"] is not False
                or restored["per_character_watermark_verified"] is not False
                or restored["authority_verified"] is not False
                or restored["activation_allowed"] is not False
                or restored["offline_activation"] is not False
                or rp["quarantined"] is not True
                or rp["trusted_watermark_relation"] != relation
                or rp["trusted_watermark_digest_equal"] is not digest_eq
                or rp["newer_watermark_conflict_count"] != new_c
                or rp["older_watermark_conflict_count"] != old_c
                or rp["mixed_watermark_conflict_count"] != mix_c
                or rp["restorable"] is not False
                or rp["restore_integrity_verified"] is not True
                or rp["requires_watermark_merge"] is not True
                or rp["scope_watermark_merged"] is not False
                or rp["scope_watermark_merge_verified"] is not False
                or rp["per_character_watermark_verified"] is not False
                or rp["authority_verified"] is not False
                or rp["activation_allowed"] is not False
                or rp["offline_activation"] is not False
                or rp["historical_grants_activated"] is not False
                or rp["effective_authorization_after_restore"] != 0
                or rp["watermark_tombstone_max_seq"] != 2
                or rp["watermark_revoked_grant_max_version"] != 3
                or "scope_watermark_merge_unverified" not in rp["quarantine_reasons"]
                or rp["version_info_marked_not_applicable"] is not True
                or rp["version_probe_performed"] is not False
                or rp["character_version_records_verified"] is not True
            ):
                raise RestoreError("runtime quarantined restore preview invalid")
            if relation == "digest_equal" and (
                "global_watermark_digest_equal_scope_merge_unverified" not in rp["quarantine_reasons"]
            ):
                raise RestoreError("equal restore digest reason missing")
            summary["runtime_fresh_restores_verified"] += 1
            summary["runtime_d32_runtime_audits_passed"] += 3
            summary["runtime_quarantined_restore_variants_verified"] += 1
        restored = first_restored
        if restored is None:
            raise RestoreError("no restored runtime variant")
        # runtime 两索引仍在（恢复结构指纹已覆盖，再显式核对名称）
        conn = d32.open_controlled_connection(fresh, restored["restored_db"])
        try:
            idx = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_schema WHERE type='index' "
                    "AND name IN ('history_search_role','history_search_chat')"
                ).fetchall()
            }
            tomb = conn.execute("SELECT count(*) FROM memory_tombstones").fetchone()[0]
            revoked = conn.execute(
                "SELECT status,version FROM perception_grants WHERE permission_id='perm-hist-revoked'"
            ).fetchone()
            hist_grant = conn.execute(
                "SELECT count(*) FROM perception_grants WHERE status IN ('granted','paused')"
            ).fetchone()[0]
        finally:
            conn.close()
        if (
            idx != {"history_search_role", "history_search_chat"}
            or tomb != 2
            or revoked != ("revoked", 3)
            or hist_grant != 1
        ):
            raise RestoreError("runtime indexes or watermark history mismatch")
        summary["runtime_historical_grant_no_activation_checks"] += 1
        checks["runtime_v25_multi_role_fixture_and_shared_resources_verified"] = True
        checks["runtime_archive_and_restored_d32_runtime_audit_verified"] = True
        checks["runtime_source_unavailable_fresh_workspace_restore_verified"] = True
        checks["preview_missing_trusted_watermark_quarantined"] = True
        checks["preview_trusted_newer_tombstone_and_revocation_quarantined"] = True
        checks["preview_trusted_equal_still_no_offline_activation"] = True
        checks["preview_older_mixed_digest_equal_and_newer_watermarks_identifiable_quarantined"] = True
        checks["all_watermark_variants_restored_isolated_with_scope_merge_unverified"] = True
        checks["historical_grants_not_activated_and_watermarks_not_resurrected"] = True
        checks["cleanup_ok"] = True
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        try:
            if fresh is not None:
                fresh.cleanup()
        finally:
            ws.cleanup()
            if ws.root.exists() or (fresh is not None and fresh.root.exists()):
                raise SafetyBoundaryError("runtime scenario workspace cleanup incomplete")


def _scenario_rejections(owned: list[Path]) -> dict[str, Any]:
    name = SCENARIO_NAMES[2]
    checks, summary = _new_scenario(name)
    sentinel_ws = d32.Workspace.create()
    owned.append(sentinel_ws.root)
    sentinel_file = d32._create_json_sentinel(
        sentinel_ws, "sentinel.json", {"synthetic": True, "keep": True}
    )
    sentinel_sha = cd.sha256_file(sentinel_file)
    ws = d32.Workspace.create()
    owned.append(ws.root)
    ws_neg: d32.Workspace | None = None
    ws_change: d32.Workspace | None = None
    try:
        # 基础合法归档与既有保护结果
        fixture = create_profile_fixture(ws, runtime=False)
        source_db = fixture["source_db"]
        source_res_sha = _scan_source_resources(ws)["signature"]
        source_db_sha = cd.sha256_file(source_db)
        base_backup = create_profile_backup(ws, "base-backup")
        base_archive = ws.root / "archives" / "base-backup"
        base_tree_sha = _tree_hash(base_archive)
        sentinel_in_ws = ws.root / "workspace-keep-synthetic.txt"
        _write_variant_file(sentinel_in_ws, b"synthetic-workspace-sentinel-keep")
        sentinel_in_ws_sha = cd.sha256_file(sentinel_in_ws)
        # 1) 缺漏资源文件
        v = _clone_variant(ws, "base-backup", "v-missing-resource")
        os.unlink(v / "resources/packages/syn-shared-pet/1/textures/shared.png")
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-missing-resource"),
            (ArchiveVerificationError,),
            "missing resource archive accepted",
        )
        pv = preview_profile_archive(ws, "v-missing-resource")
        if (
            pv["missing_resource_count"] != 1
            or pv["restorable"] is not False
            or pv["quarantined"] is not True
            or pv["activation_allowed"] is not False
        ):
            raise ProfileBackupError("missing resource preview invalid")
        summary["negative_resource_variants"] += 1
        summary["negative_archive_variants"] += 1
        # 2) 资源字节损坏/混包资源
        v = _clone_variant(ws, "base-backup", "v-corrupt-resource")
        target = v / "resources/packages/syn-alpha-outfit/1/outfit/alpha.png"
        _write_variant_file(target, target.read_bytes() + b"tamper")
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-corrupt-resource"),
            (ArchiveVerificationError,),
            "corrupt resource accepted",
        )
        pv = preview_profile_archive(ws, "v-corrupt-resource")
        if pv["corrupt_resource_count"] < 1 or pv["restorable"] is not False:
            raise ProfileBackupError("corrupt resource preview invalid")
        summary["negative_resource_variants"] += 1
        # 3) 多余文件
        v = _clone_variant(ws, "base-backup", "v-extra-file")
        _write_variant_file(v / "resources/packages/syn-shared-pet/1/extra.png", b"extra")
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-extra-file"),
            (ArchiveVerificationError,),
            "extra archive file accepted",
        )
        pv = preview_profile_archive(ws, "v-extra-file")
        if pv["extra_resource_file_count"] < 1 or pv["restorable"] is not False:
            raise ProfileBackupError("extra file preview invalid")
        summary["negative_resource_variants"] += 1
        # 4) 错绑（digest 与包文件不一致但清单重签名）
        v = _clone_variant(ws, "base-backup", "v-wrong-binding")
        mobj = json.loads((v / "manifest.json").read_bytes().decode("utf-8"))
        mobj["resources"]["bindings"][0]["active_digest"] = "0" * 64
        _rewrite_manifest(v, mobj)
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-wrong-binding"),
            (ArchiveVerificationError,),
            "wrong binding accepted",
        )
        pv = preview_profile_archive(ws, "v-wrong-binding")
        if pv["binding_conflict_count"] < 1 or pv["restorable"] is not False:
            raise ProfileBackupError("wrong binding preview invalid")
        summary["negative_resource_variants"] += 1
        # 5) 损坏数据库字节
        v = _clone_variant(ws, "base-backup", "v-corrupt-db")
        dbp = v / "database/profile.sqlite3"
        _write_variant_file(dbp, dbp.read_bytes() + b"x")
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-corrupt-db"),
            (ArchiveVerificationError,),
            "corrupt archive database accepted",
        )
        pv = preview_profile_archive(ws, "v-corrupt-db")
        if pv["corrupt_database_count"] < 1 or pv["restorable"] is not False:
            raise ProfileBackupError("corrupt db preview invalid")
        summary["negative_archive_variants"] += 1
        # 6) 混包（DB 来自另一份归档）
        other_ws = d32.Workspace.create()
        owned.append(other_ws.root)
        try:
            create_profile_fixture(other_ws, runtime=True)
            create_profile_backup(other_ws, "other-backup")
            other_db = other_ws.root / "archives" / "other-backup" / "database/profile.sqlite3"
            v = _clone_variant(ws, "base-backup", "v-mixed-db")
            _write_variant_file(v / "database/profile.sqlite3", other_db.read_bytes())
            _expect_reject(
                lambda: verify_profile_archive(ws, "v-mixed-db"),
                (ArchiveVerificationError,),
                "mixed database archive accepted",
            )
            summary["negative_archive_variants"] += 1
        finally:
            other_ws.cleanup()
        # 7) 清单重复键/NaN/错类型/哈希/缺字段
        def make_manifest_variant(vname: str, mutator: Any, update_sha: bool = True) -> Path:
            vdir = _clone_variant(ws, "base-backup", vname)
            raw = (vdir / "manifest.json").read_bytes().decode("utf-8")
            new_raw = mutator(raw)
            (vdir / "manifest.json").write_bytes(new_raw.encode("utf-8"))
            if update_sha:
                (vdir / "manifest.sha256").write_bytes(
                    (_sha256_bytes(new_raw.encode("utf-8")) + "\n").encode("ascii")
                )
            return vdir
        make_manifest_variant(
            "v-dup-key",
            lambda s: s.replace('"schema_version": 25,', '"schema_version": 25, "schema_version": 25,', 1),
        )
        for vname in ("v-dup-key",):
            _expect_reject(
                lambda: verify_profile_archive(ws, vname),
                (ArchiveVerificationError,),
                "duplicate key manifest accepted",
            )
            summary["negative_manifest_json_variants"] += 1
        make_manifest_variant(
            "v-nan",
            lambda s: s.replace('"total_bytes": 196', '"total_bytes": NaN', 1),
        )
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-nan"),
            (ArchiveVerificationError,),
            "NaN manifest accepted",
        )
        summary["negative_manifest_json_variants"] += 1
        make_manifest_variant(
            "v-bad-type",
            lambda s: s.replace('"schema_version": 25,', '"schema_version": true,', 1),
        )
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-bad-type"),
            (ArchiveVerificationError,),
            "bad type manifest accepted",
        )
        summary["negative_manifest_json_variants"] += 1
        make_manifest_variant(
            "v-bad-sha",
            lambda s: s.replace('"schema_version": 25,', '"schema_version": 25, ', 1),
            update_sha=False,
        )
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-bad-sha"),
            (ArchiveVerificationError,),
            "manifest sha tamper accepted",
        )
        summary["negative_manifest_json_variants"] += 1
        vdir = _clone_variant(ws, "base-backup", "v-missing-field")
        mobj = json.loads((vdir / "manifest.json").read_bytes().decode("utf-8"))
        mobj.pop("watermarks")
        _rewrite_manifest(vdir, mobj)
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-missing-field"),
            (ArchiveVerificationError,),
            "missing manifest field accepted",
        )
        summary["negative_manifest_json_variants"] += 1
        # 8) 路径穿越/符号链接/硬链接/旁文件/敏感文件名
        vdir = _clone_variant(ws, "base-backup", "v-traversal")
        mobj = json.loads((vdir / "manifest.json").read_bytes().decode("utf-8"))
        p0 = mobj["resources"]["packages"][0]
        rel0 = next(iter(p0["files"]))
        bad_rel = "../escape.png"
        p0["files"][bad_rel] = p0["files"].pop(rel0)
        _rewrite_manifest(vdir, mobj)
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-traversal"),
            (ArchiveVerificationError, ProfileBackupError),
            "traversal manifest accepted",
        )
        summary["negative_path_link_sidecar_variants"] += 1
        vdir = _clone_variant(ws, "base-backup", "v-symlink")
        symlink_path = vdir / "resources/packages/syn-shared-pet/1/textures/evil.png"
        os.symlink(sentinel_file, symlink_path)
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-symlink"),
            (ArchiveVerificationError, ProfileBackupError),
            "archive symlink accepted",
        )
        summary["negative_path_link_sidecar_variants"] += 1
        vdir = _clone_variant(ws, "base-backup", "v-hardlink")
        outside = ws.root / "outside-link-target.png"
        _write_variant_file(outside, b"outside-hardlink-target")
        hard_path = vdir / "resources/packages/syn-shared-pet/1/textures/shared.png"
        os.unlink(hard_path)
        os.link(outside, hard_path)
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-hardlink"),
            (ArchiveVerificationError, ProfileBackupError),
            "archive hardlink accepted",
        )
        if cd.sha256_file(outside) != _sha256_bytes(b"outside-hardlink-target"):
            raise SafetyBoundaryError("outside hardlink target changed")
        summary["negative_path_link_sidecar_variants"] += 1
        vdir = _clone_variant(ws, "base-backup", "v-sidecar")
        _write_variant_file(vdir / "database/profile.sqlite3-wal", b"sidecar")
        _expect_reject(
            lambda: verify_profile_archive(ws, "v-sidecar"),
            (ArchiveVerificationError, ProfileBackupError),
            "archive sidecar accepted",
        )
        summary["negative_path_link_sidecar_variants"] += 1
        # 源资源敏感/多余文件拒绝（独立夹具工作区）
        ws_neg = d32.Workspace.create()
        owned.append(ws_neg.root)
        create_profile_fixture(ws_neg, runtime=False)
        bad_src = ws_neg.root / "source_resources/files/syn-shared-pet/1/model/credential.json"
        _write_variant_file(bad_src, b'{"secret":"synthetic-not-real"}')
        _expect_reject(
            lambda: create_profile_backup(ws_neg, "src-bad"),
            (ProfileBackupError,),
            "source sensitive extra file accepted",
        )
        if (ws_neg.root / "archives" / "src-bad").exists():
            raise SafetyBoundaryError("source rejection published archive")
        summary["negative_resource_variants"] += 1
        summary["negative_path_link_sidecar_variants"] += 1
        # 9) 源采集期间变化（资源变化 / DB 提交变化）
        ws_change = d32.Workspace.create()
        owned.append(ws_change.root)
        create_profile_fixture(ws_change, runtime=False)
        change_src = ws_change.root / "source_resources/files/syn-shared-pet/1/textures/shared.png"

        def mutate_resource_hook(stage: str, *args: Any) -> None:
            if stage == "after_resources":
                _write_variant_file(change_src, change_src.read_bytes() + b"changed")

        _expect_reject(
            lambda: create_profile_backup(ws_change, "change-res", hook=mutate_resource_hook),
            (SourceChangedError, ProfileBackupError),
            "source resource change during capture accepted",
        )
        if (
            (ws_change.root / "archives" / "change-res").exists()
            or list((ws_change.root / "archives").glob(".*"))
            or any(ws_change.db_root.glob("psnap-*.sqlite3"))
        ):
            raise SafetyBoundaryError("source change capture left residue")
        summary["source_change_capture_variants"] += 1
        # DB 提交变化必须在快照后检测拒绝
        ws_db_change = d32.Workspace.create()
        owned.append(ws_db_change.root)
        try:
            create_profile_fixture(ws_db_change, runtime=False)
            db_change_path = ws_db_change.db_root / "profile-source.sqlite3"

            def mutate_db_hook(stage: str, *args: Any) -> None:
                if stage == "after_snapshot":
                    c2 = sqlite3.connect(str(db_change_path), isolation_level=None, timeout=0.5)
                    try:
                        c2.execute("UPDATE character_profiles SET description='合成采集期间提交变更' WHERE character_id='char-alpha'")
                    finally:
                        c2.close()

            _expect_reject(
                lambda: create_profile_backup(ws_db_change, "change-db", hook=mutate_db_hook),
                (SourceChangedError, ProfileBackupError),
                "source DB change during capture accepted",
            )
            if (ws_db_change.root / "archives" / "change-db").exists():
                raise SafetyBoundaryError("DB change rejection published archive")
            summary["source_change_capture_variants"] += 1
        finally:
            ws_db_change.cleanup()
        # 10) 空间不足预检（备份与恢复）
        _expect_reject(
            lambda: create_profile_backup(ws, "space-backup", free_bytes_fn=lambda: 1),
            (DiskSpaceError,),
            "insufficient space backup accepted",
        )
        if (ws.root / "archives" / "space-backup").exists():
            raise SafetyBoundaryError("space backup published archive")
        summary["space_preflight_failures"] += 1
        _expect_reject(
            lambda: restore_profile_archive(
                ws, "base-backup", "space-restore", free_bytes_fn=lambda: 1
            ),
            (DiskSpaceError,),
            "insufficient space restore accepted",
        )
        if (ws.db_root / "space-restore.sqlite3").exists() or (
            ws.root / "restored_resources" / "space-restore"
        ).exists():
            raise SafetyBoundaryError("space restore left target")
        summary["space_preflight_failures"] += 1
        # 11) 中断与部分发布清理（捕获中断、发布中断、恢复中断、恢复部分竞争）
        def interrupt_hook(stage: str, *args: Any) -> None:
            if stage == "after_resources":
                raise RuntimeError("synthetic interrupt")

        _expect_reject(
            lambda: create_profile_backup(ws, "int-capture", hook=interrupt_hook),
            (ProfileBackupError,),
            "interrupted capture accepted",
        )
        if (ws.root / "archives" / "int-capture").exists() or list(
            (ws.root / "archives").glob(".*")
        ) or any(ws.db_root.glob("psnap-*.sqlite3")):
            raise SafetyBoundaryError("interrupted capture left residue")
        summary["interruption_and_partial_publish_variants"] += 1

        def interrupt_publish_hook(stage: str, *args: Any) -> None:
            if stage == "before_link":
                raise RuntimeError("synthetic publish interrupt")

        _expect_reject(
            lambda: create_profile_backup(ws, "int-publish", hook=interrupt_publish_hook),
            (ProfileBackupError,),
            "interrupted publish accepted",
        )
        if (ws.root / "archives" / "int-publish").exists() or list(
            (ws.root / "archives").glob(".*")
        ):
            raise SafetyBoundaryError("interrupted publish left target residue")
        summary["interruption_and_partial_publish_variants"] += 1

        def interrupt_restore_hook(stage: str, *args: Any) -> None:
            if stage == "after_staging":
                raise RuntimeError("synthetic restore interrupt")

        _expect_reject(
            lambda: restore_profile_archive(
                ws, "base-backup", "int-restore", hook=interrupt_restore_hook
            ),
            (ProfileBackupError,),
            "interrupted restore accepted",
        )
        if (
            (ws.db_root / "int-restore.sqlite3").exists()
            or (ws.root / "restored_resources" / "int-restore").exists()
            or any(ws.db_root.glob("srest-*.sqlite3"))
        ):
            raise SafetyBoundaryError("interrupted restore left residue")
        summary["interruption_and_partial_publish_variants"] += 1

        late_restore_db = ws.db_root / "partial-restore.sqlite3"
        triggered = {"done": False}

        def partial_publish_hook(stage: str, *args: Any) -> None:
            if stage == "before_link" and not triggered["done"]:
                triggered["done"] = True
                _write_variant_file(late_restore_db, b"synthetic-late-db-conflict")

        _expect_reject(
            lambda: restore_profile_archive(
                ws, "base-backup", "partial-restore", hook=partial_publish_hook
            ),
            (RestoreError, ProfileBackupError),
            "partial restore publish accepted",
        )
        if (
            (ws.root / "restored_resources" / "partial-restore").exists()
            or not late_restore_db.exists()
            or late_restore_db.read_bytes() != b"synthetic-late-db-conflict"
            or any(ws.db_root.glob("srest-*.sqlite3"))
        ):
            raise SafetyBoundaryError("partial restore publish cleanup boundary failed")
        summary["interruption_and_partial_publish_variants"] += 1
        os.unlink(late_restore_db)
        # 12) 发布竞争（同名已有归档、迟到目标目录、迟到旁文件保留、恢复迟到目标）
        _expect_reject(
            lambda: create_profile_backup(ws, "base-backup"),
            (SafetyBoundaryError, ProfileBackupError),
            "existing archive overwritten",
        )
        if _tree_hash(base_archive) != base_tree_sha:
            raise SafetyBoundaryError("existing archive changed on competition")
        summary["publish_competition_variants"] += 1
        summary["protected_result_hash_checks"] += 1

        def late_archive_dir_hook(stage: str, *args: Any) -> None:
            if stage == "before_publish":
                p = ws.root / "archives" / "race-archive"
                os.mkdir(p)
                _write_variant_file(p / "late.txt", b"synthetic-late-archive")

        _expect_reject(
            lambda: create_profile_backup(ws, "race-archive", hook=late_archive_dir_hook),
            (ProfileBackupError,),
            "late archive directory overwritten",
        )
        if not (ws.root / "archives/race-archive/late.txt").exists() or list(
            (ws.root / "archives").glob(".staging-*")
        ):
            raise SafetyBoundaryError("late archive directory not preserved safely")
        summary["publish_competition_variants"] += 1

        def late_archive_file_hook(stage: str, *args: Any) -> None:
            if stage == "before_link":
                _write_variant_file(
                    ws.root / "archives" / "race-file/late-sidecar.txt",
                    b"synthetic-late-file",
                )

        _expect_reject(
            lambda: create_profile_backup(ws, "race-file", hook=late_archive_file_hook),
            (ProfileBackupError,),
            "late archive file accepted",
        )
        late_file = ws.root / "archives/race-file/late-sidecar.txt"
        if not late_file.exists() or late_file.read_bytes() != b"synthetic-late-file":
            raise SafetyBoundaryError("late archive file not preserved")
        if list((ws.root / "archives/race-file").glob("manifest.json")):
            raise SafetyBoundaryError("partial archive files left beside late file")
        summary["publish_competition_variants"] += 1
        # 恢复迟到目标目录保护
        late_res_dir = ws.root / "restored_resources" / "race-restore"

        def late_restore_dir_hook(stage: str, *args: Any) -> None:
            if stage == "before_publish":
                late_res_dir.mkdir(parents=True, exist_ok=True)
                _write_variant_file(late_res_dir / "late.txt", b"synthetic-late-restore")

        _expect_reject(
            lambda: restore_profile_archive(
                ws, "base-backup", "race-restore", hook=late_restore_dir_hook
            ),
            (RestoreError, ProfileBackupError),
            "late restore directory overwritten",
        )
        if (
            not (late_res_dir / "late.txt").exists()
            or (ws.db_root / "race-restore.sqlite3").exists()
        ):
            raise SafetyBoundaryError("late restore target not preserved")
        summary["publish_competition_variants"] += 1
        # 13) 源/既有结果/sentinel 与清理边界
        if (
            cd.sha256_file(source_db) != source_db_sha
            or _scan_source_resources(ws)["signature"] != source_res_sha
            or _tree_hash(base_archive) != base_tree_sha
            or cd.sha256_file(sentinel_in_ws) != sentinel_in_ws_sha
            or base_backup["manifest_sha256"] != _sha256_bytes((base_archive / "manifest.json").read_bytes())
        ):
            raise SafetyBoundaryError("protected source archive or sentinel changed")
        summary["protected_result_hash_checks"] += 3
        # 清理当前演练工作区不得影响独立 sentinel 工作区
        ws_neg.cleanup()
        ws_neg = None
        if not sentinel_file.exists() or cd.sha256_file(sentinel_file) != sentinel_sha:
            raise SafetyBoundaryError("unrelated sentinel workspace changed")
        if not sentinel_in_ws.exists():
            raise SafetyBoundaryError("workspace sentinel disappeared before cleanup")
        summary["sentinel_workspace_checks"] += 1
        # 无残锁/无暂存/sidecar 残留
        if any(ws.db_root.glob("psnap-*.sqlite3")) or any(ws.db_root.glob("sver-*.sqlite3")):
            raise SafetyBoundaryError("temporary database residue")
        if any(p.name.startswith(".") for p in (ws.root / "archives").iterdir()):
            raise SafetyBoundaryError("archive staging residue")
        summary["staging_sidecar_residue_checks"] += 1
        checks["missing_extra_wrong_binding_corrupt_mixed_archives_rejected"] = True
        checks["manifest_duplicate_nonfinite_type_and_hash_tamper_rejected"] = True
        checks["path_escape_symlink_hardlink_sidecar_sensitive_file_rejected"] = True
        checks["source_change_during_capture_aborted_without_publish"] = True
        checks["space_insufficient_interrupted_and_partial_publish_cleanup"] = True
        checks["publish_competition_preserves_late_result_and_unrelated_sidecar"] = True
        checks["source_existing_results_sentinel_and_cleanup_boundaries_preserved"] = True
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        try:
            if ws_neg is not None:
                ws_neg.cleanup()
            if ws_change is not None:
                ws_change.cleanup()
        finally:
            try:
                ws.cleanup()
            finally:
                sentinel_ws.cleanup()
                if not ws.root.exists() and not ws_neg and not ws_change and not sentinel_ws.root.exists():
                    pass
                if ws.root.exists() or (ws_neg is not None and ws_neg.root.exists()) or sentinel_ws.root.exists():
                    raise SafetyBoundaryError("rejection scenario workspace cleanup incomplete")


EXPECTED_SCENARIO_SUMMARIES: dict[str, dict[str, int]] = {
    SCENARIO_NAMES[0]: {
        "pure_reference_checks": 1,
        "pure_backup_archives_verified": 3,
        "pure_wal_committed_snapshots_verified": 2,
        "pure_fresh_restores_verified": 1,
        "pure_full_table_column_row_checks": 98,
        "pure_resource_files_byte_verified": 4,
        "pure_binding_closure_checks": 3,
        "pure_preview_quarantine_checks": 2,
        "pure_d32_audits_passed": 3,
        "pure_source_unavailable_checks": 1,
        "pure_persona_profile_version_checks": 1,
    },
    SCENARIO_NAMES[1]: {
        "runtime_archives_verified": 3,
        "runtime_fresh_restores_verified": 5,
        "runtime_d32_runtime_audits_passed": 16,
        "runtime_shared_package_checks": 1,
        "runtime_missing_watermark_preview_checks": 1,
        "runtime_newer_tombstone_preview_checks": 1,
        "runtime_newer_revocation_preview_checks": 1,
        "runtime_equal_watermark_preview_checks": 1,
        "runtime_older_watermark_preview_checks": 1,
        "runtime_mixed_watermark_preview_checks": 1,
        "runtime_quarantined_restore_variants_verified": 5,
        "runtime_historical_grant_no_activation_checks": 1,
        "runtime_source_unavailable_checks": 1,
        "runtime_persona_profile_version_checks": 1,
    },
    SCENARIO_NAMES[2]: {
        "negative_archive_variants": 3,
        "negative_resource_variants": 5,
        "negative_manifest_json_variants": 5,
        "negative_path_link_sidecar_variants": 5,
        "source_change_capture_variants": 2,
        "space_preflight_failures": 2,
        "interruption_and_partial_publish_variants": 4,
        "publish_competition_variants": 4,
        "protected_result_hash_checks": 4,
        "sentinel_workspace_checks": 1,
        "staging_sidecar_residue_checks": 1,
    },
}


def _summary_success_valid(name: str, summary: dict[str, int]) -> bool:
    expected = EXPECTED_SCENARIO_SUMMARIES.get(name)
    return expected is None or summary == expected


def _scenario_failure(name: str) -> dict[str, Any]:
    checks = {key: False for key in SCENARIO_CHECKS[name]}
    summary = {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]}
    return {"passed": False, "checks": checks, "summary": summary}


def validate_profile_backup_report(report: Any) -> None:
    keys = {
        "format", "format_version", "synthetic_only", "test_only", "status",
        "scenarios", "redaction_policy", "cleanup", "duration_ms", "limits",
    }
    if type(report) is not dict or set(report) != keys:
        raise ProfileBackupError("report fields invalid")
    if (
        report["format"] != REPORT_FORMAT
        or type(report["format_version"]) is not int
        or report["format_version"] != REPORT_VERSION
        or report["synthetic_only"] is not True
        or report["test_only"] is not True
        or report["status"] not in ("ok", "failed")
        or report["redaction_policy"] != REDACTION_POLICY
        or type(report["duration_ms"]) is not int and type(report["duration_ms"]) is not float
        or isinstance(report["duration_ms"], bool)
        or not math.isfinite(float(report["duration_ms"]))
        or report["duration_ms"] < 0
        or type(report["limits"]) is not list
        or report["limits"] != list(FIXED_LIMITS)
    ):
        raise ProfileBackupError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise ProfileBackupError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise ProfileBackupError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise ProfileBackupError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise ProfileBackupError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise ProfileBackupError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if d32._is_nonneg_int(summary[key]) is not True:
                raise ProfileBackupError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise ProfileBackupError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise ProfileBackupError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise ProfileBackupError("report cleanup invalid")
    if report["status"] != (
        "ok" if all_passed and cleanup["workspace_removed"] else "failed"
    ):
        raise ProfileBackupError("report status mismatch")
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    raw_tokens = (
        "char-alpha", "char-beta", "syn-", "profile-source", "source_resources",
        "restored_resources", ".sqlite3", "SELECT ", "CREATE ", "sqlite",
        "owner-", "mem-", "conv-", "evt-", "op-", "synthetic-alpha", "合成", "\\",
    )
    if (
        "/" in serialized or "\\" in serialized or "\x00" in serialized
        or any(ord(ch) < 32 or ord(ch) > 126 for ch in serialized)
        or any(token in serialized for token in raw_tokens)
    ):
        raise ProfileBackupError("report contains raw content or path")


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


def run_profile_backup_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        (SCENARIO_NAMES[0], _scenario_pure_profile_flow),
        (SCENARIO_NAMES[1], _scenario_runtime_profile_flow),
        (SCENARIO_NAMES[2], _scenario_rejections),
    ):
        try:
            scenarios[name] = func(owned_workspaces)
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
    validate_profile_backup_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_profile_backup_drill.py",
        prune=lambda: cd.prune_runtime_root(d32.RUNTIME_DIR),
    )


class _SanitizedArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliUsageError("invalid arguments")


def build_parser() -> argparse.ArgumentParser:
    parser = _SanitizedArgumentParser(
        allow_abbrev=False,
        description=(
            "D34 完整个人资料备份与隔离恢复演练；仅本轮合成 v25 工作区与合成资源替身，"
            "无外部路径或任意命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D34 个人资料备份恢复 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D34 专项单元测试"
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
                "test_profile_backup_drill.py",
                prune=lambda: cd.prune_runtime_root(d32.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_profile_backup_drill()
    except Exception:
        report = _failure_report()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
