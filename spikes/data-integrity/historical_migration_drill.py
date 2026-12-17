#!/usr/bin/env python3
"""D33 历史非空合成资料 v20..v25 升级、回滚与独立恢复演练。

仅用项目固定迁移 SQL 001..025 在 D32 受控自建合成工作区中复现 v20..v25
历史非空旧库（含版本特有观察/反思、cognition/continuous、local discovery、
proactive followups、adaptive_pacing、v25 主动计划及终态回执）。复用 D32
只读结构参考与 D29/D32 工作区边界，D02 固定清单与单步事务；不导入或运行
任何 aetheria_m0 应用模块、业务服务、Host/Core 或真实数据。每个步骤前先做
空间/结构/完整性预检，创建独立哈希备份，从备份独立还原旧版并升级，与正常
升级对照；对 021..025 注入事务内 SQL 失败/中断验证回滚与重试；仅前向 SQL，
不降级、不覆盖源、不自动激活或原地升级。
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
import app_schema_audit_drill as d32  # noqa: E402

HISTORICAL_VERSIONS = (20, 21, 22, 23, 24, 25)
TARGET_VERSION = 25
RUNTIME_INDEX_NAMES = ("history_search_role", "history_search_chat")
BACKUP_FORMAT = "u-aetheria.historical-migration-backup-v1"
REPORT_FORMAT = "u-aetheria.historical-migration-report-v1"
REPORT_VERSION = 1
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
SAFE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SPACE_REQUIRED_COPIES = 6
SPACE_HEADROOM_BYTES = 1024 * 1024
SQLITE_TIMEOUT_SECONDS = 0.5
SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")
MANIFEST_FIXED_KEY_FIELDS = (
    "format", "format_version", "synthetic_only", "workspace_id", "nonce",
    "source_version", "structure_mode", "database_file", "size_bytes", "sha256",
    "schema_fingerprint", "legacy_snapshot_sha256", "watermarks",
    "migration_manifest_sha256", "integrity_check", "foreign_key_check", "created_at",
)
FEATURE_TABLES = {
    "role_observations": 20,
    "reflection_grants": 20,
    "reflection_attempts": 20,
    "reflection_evidence_review": 20,
    "reflection_text_grants": 20,
    "cognition_scopes": 21,
    "continuous_grants": 21,
    "cognition_opportunities": 21,
    "continuous_attempts": 21,
    "continuous_results": 21,
    "local_discovery_spans": 22,
    "local_discovery_metrics": 22,
    "proactive_followups": 23,
    "local_auto_followup_plans": 25,
    "local_auto_followup_items": 25,
}
EXPECTED_FEATURE_COUNTS = {
    "role_observations": 1,
    "reflection_grants": 1,
    "reflection_attempts": 1,
    "reflection_evidence_review": 1,
    "reflection_text_grants": 1,
    "cognition_scopes": 1,
    "continuous_grants": 1,
    "cognition_opportunities": 1,
    "continuous_attempts": 1,
    "continuous_results": 1,
    "local_discovery_spans": 1,
    "local_discovery_metrics": 1,
    "proactive_followups": 1,
    "local_auto_followup_plans": 1,
    "local_auto_followup_items": 1,
}
SCENARIO_NAMES = (
    "historical_migration_matrix_backup_restore_and_equivalence",
    "historical_runtime_indexes_step_faults_and_interruptions",
    "historical_rejection_corruption_preflight_and_cleanup",
)
SCENARIO_CHECKS = {
    SCENARIO_NAMES[0]: (
        "reference_and_migration_catalog_verified",
        "space_structure_and_integrity_preflights_passed",
        "verified_old_backups_and_hashes",
        "independent_restores_match_old_version_data",
        "normal_and_restored_upgrades_equivalent",
        "pure_sql_and_initialized_runtime_index_structure_verified",
        "v25_rerun_idempotent_and_watermarks_preserved",
        "cleanup_ok",
    ),
    SCENARIO_NAMES[1]: (
        "historical_runtime_index_backup_restore_and_upgrade_preserved",
        "historical_runtime_indexes_verified_and_reinit_idempotent",
        "step_fault_matrix_rolled_back_to_prior_version_and_rows",
        "fault_retries_complete_to_v25_and_d32_audit",
        "interruptions_rollback_and_retry",
        "source_backup_and_repo_sql_unchanged",
        "cleanup_ok",
    ),
    SCENARIO_NAMES[2]: (
        "future_unsupported_forged_version_rejections",
        "wrong_same_name_partial_extra_objects_rejected_before_backup",
        "integrity_foreign_key_watermark_and_space_preflight_rejections",
        "corrupted_backup_and_watermark_regression_rejections",
        "overwrite_link_sidecar_existing_result_and_sentinel_protection",
        "no_staging_sidecar_or_lock_residue",
        "cleanup_ok",
    ),
}
# Summary keys filled by actual measured counters in scenario functions; exact values
# are validated by _summary_success_valid after a successful run.
SCENARIO_SUMMARY_KEYS = {
    SCENARIO_NAMES[0]: (
        "start_versions_covered",
        "preflights_passed",
        "pure_backups_verified",
        "normal_source_isolated_copies_verified",
        "old_restores_verified",
        "source_unavailable_restores_verified",
        "hidden_source_restore_recoveries_verified",
        "normal_upgrades_verified",
        "restored_upgrades_verified",
        "upgrade_equivalences_verified",
        "steps_applied_total",
        "runtime_index_initializations_verified",
        "runtime_reinit_idempotent_verified",
        "d32_v25_audits_passed",
        "v25_idempotent_reruns",
        "watermark_families_verified",
        "protected_hashes_verified",
    ),
    SCENARIO_NAMES[1]: (
        "historical_runtime_versions_covered",
        "runtime_preflights_passed",
        "runtime_backups_verified",
        "runtime_normal_source_isolated_copies_verified",
        "runtime_old_restores_verified",
        "runtime_source_unavailable_restores_verified",
        "runtime_hidden_source_recoveries_verified",
        "runtime_upgrades_verified",
        "runtime_restored_upgrades_verified",
        "runtime_upgrade_equivalences_verified",
        "runtime_steps_applied_total",
        "runtime_index_preservation_checks",
        "runtime_reinit_idempotent_checks",
        "fault_injected_cases",
        "fault_rollback_verified",
        "fault_prior_committed_steps_verified",
        "fault_retries_completed",
        "interruption_cases",
        "interruption_rollback_verified",
        "interruption_retries_completed",
        "source_backup_sql_unchanged_checks",
    ),
    SCENARIO_NAMES[2]: (
        "negative_version_variants",
        "negative_structure_variants",
        "preflight_health_variants",
        "space_preflight_failures",
        "corrupted_backup_variants",
        "overwrite_link_sidecar_refusals",
        "protected_hash_checks",
        "sentinel_workspace_preserved_checks",
        "staging_sidecar_lock_checks",
    ),
}
FIXED_LIMITS = [
    "synthetic_local_fixed_migration_sql_only_v20_to_v25_no_app_import_or_real_data",
    "historical_compatibility_model_not_claim_of_all_historical_app_releases_supported",
    "compatibility_evidence_is_not_product_activation_or_in_place_upgrade",
    "no_sql_downgrade_no_source_overwrite_no_auto_repair_no_network_or_production_sla",
]


class HistoricalMigrationError(Exception):
    """D33 公共脱敏错误基类；不携带原始内容、路径或异常文本。"""


class SafetyBoundaryError(HistoricalMigrationError):
    pass


class DiskSpaceError(HistoricalMigrationError):
    pass


class PreflightError(HistoricalMigrationError):
    pass


class UnsupportedVersionError(PreflightError):
    pass


class StructureMismatchError(PreflightError):
    pass


class BackupVerificationError(HistoricalMigrationError):
    pass


class MigrationExecutionError(HistoricalMigrationError):
    pass


class CliUsageError(HistoricalMigrationError):
    pass


def _expect(condition: Any, message: str) -> None:
    if condition is not True:
        raise HistoricalMigrationError(message)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _new_scenario(name: str) -> tuple[dict[str, bool], dict[str, int]]:
    return (
        {key: False for key in SCENARIO_CHECKS[name]},
        {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    )


def _catalog() -> Any:
    return md.load_migration_catalog()


def _fingerprint_objects(objects: dict[tuple[str, str], dict[str, str]]) -> str:
    rows = [
        [obj["type"], obj["name"], obj["table"], obj["sql"]]
        for obj in sorted(
            objects.values(),
            key=lambda o: (o["type"], o["name"], o["table"]),
        )
    ]
    encoded = json.dumps(
        rows, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return _sha256_bytes(encoded)


def expected_snapshot(version: int, runtime_indexes: bool) -> dict[str, Any]:
    """基于 D32 v20..v25 结构参考构造纯 SQL/带合法运行时索引的期望快照。"""
    if version not in HISTORICAL_VERSIONS:
        raise HistoricalMigrationError("historical version invalid")
    pure = d32.build_schema_reference(version)
    if not runtime_indexes:
        return pure
    rt25 = d32.build_schema_reference(25, runtime=True)
    objects = copy.deepcopy(pure["objects"])
    for name in RUNTIME_INDEX_NAMES:
        key = ("index", name)
        if key not in rt25["objects"]:
            raise HistoricalMigrationError("runtime reference index missing")
        objects[key] = copy.deepcopy(rt25["objects"][key])
    tables = copy.deepcopy(pure["tables"])
    indexes = copy.deepcopy(pure["indexes"])
    for name in RUNTIME_INDEX_NAMES:
        indexes[name] = copy.deepcopy(rt25["runtime_expected"][name])
    counts = copy.deepcopy(pure["counts"])
    counts["indexes"] += len(RUNTIME_INDEX_NAMES)
    counts["explicit_indexes"] += len(RUNTIME_INDEX_NAMES)
    return {
        "version": version,
        "runtime": True,
        "fingerprint": _fingerprint_objects(objects),
        "objects": objects,
        "tables": tables,
        "indexes": indexes,
        "counts": counts,
        "runtime_expected": copy.deepcopy(rt25["runtime_expected"]),
    }


def _columns_equal(target_tables: dict[str, Any], pure_tables: dict[str, Any]) -> bool:
    if set(target_tables) != set(pure_tables):
        return False
    for table, info in pure_tables.items():
        if target_tables[table]["columns"] != info["columns"]:
            return False
    return True


def verify_structure_snapshot(
    snapshot: dict[str, Any],
    version: int,
    runtime_indexes: bool,
) -> dict[str, Any]:
    pure = d32.build_schema_reference(version)
    expected = expected_snapshot(version, runtime_indexes)
    issues: list[str] = []
    target_objects = snapshot["objects"]
    target_base = {
        key: obj for key, obj in target_objects.items()
        if not (key[0] == "index" and key[1] in RUNTIME_INDEX_NAMES)
    }
    if target_base != pure["objects"]:
        if set(target_base) - set(pure["objects"]):
            issues.append("extra_base_object")
        if set(pure["objects"]) - set(target_base):
            issues.append("missing_base_object")
        if set(target_base) & set(pure["objects"]):
            if any(
                target_base[k] != pure["objects"][k]
                for k in set(target_base) & set(pure["objects"])
            ):
                issues.append("base_definition_mismatch")
    if not _columns_equal(snapshot["tables"], pure["tables"]):
        issues.append("column_definition_mismatch")
    runtime_expected = d32.build_schema_reference(25, runtime=True)["runtime_expected"]
    if runtime_indexes:
        runtime_names = set(RUNTIME_INDEX_NAMES)
        expected_keys = set(pure["objects"]) | {("index", n) for n in runtime_names}
        if set(target_objects) != expected_keys:
            if set(target_objects) - expected_keys:
                issues.append("extra_runtime_object")
            if expected_keys - set(target_objects):
                issues.append("missing_runtime_index")
        for name in RUNTIME_INDEX_NAMES:
            desc = snapshot["indexes"].get(name)
            if desc is None or not d32._descriptor_matches(desc, runtime_expected[name]):
                issues.append("runtime_index_descriptor_mismatch")
                break
            if desc.get("table") != runtime_expected[name]["table"]:
                issues.append("runtime_index_table_mismatch")
                break
    else:
        if set(target_objects) != set(pure["objects"]):
            if set(target_objects) - set(pure["objects"]):
                issues.append("extra_runtime_or_unknown_object")
            if set(pure["objects"]) - set(target_objects):
                issues.append("missing_object")
        if snapshot["fingerprint"] != pure["fingerprint"]:
            issues.append("pure_fingerprint_mismatch")
    strict_fp = snapshot["fingerprint"] == expected["fingerprint"]
    base_fp = _fingerprint_objects(target_base) == pure["fingerprint"]
    return {
        "ok": not issues,
        "strict_fingerprint_match": strict_fp,
        "base_fingerprint_match": base_fp,
        "issues": sorted(set(issues)),
        "mode": "runtime_indexes" if runtime_indexes else "pure",
        "version": version,
    }


def _row_digest_value(value: Any) -> Any:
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
    raise HistoricalMigrationError("unsupported synthetic sqlite value")


def full_rows_digest(conn: Any) -> str:
    """对所有现存表（含 sqlite_sequence）的完整行内容做确定性摘要。"""
    tables = [
        str(r[0])
        for r in conn.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"
        ).fetchall()
    ]
    digest = hashlib.sha256()
    for table in tables:
        quoted = table.replace('"', '""')
        cols = [
            str(r[1])
            for r in conn.execute(f'PRAGMA table_info("{quoted}")').fetchall()
        ]
        digest.update(json.dumps([table, cols], separators=(",", ":")).encode("utf-8"))
        col_sql = ",".join(f'"{c.replace(chr(34), chr(34)*2)}"' for c in cols)
        rows = conn.execute(f'SELECT {col_sql} FROM "{quoted}"').fetchall()
        encoded = sorted(
            json.dumps(
                [_row_digest_value(v) for v in row],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            for row in rows
        )
        for line in encoded:
            digest.update(line.encode("utf-8"))
    return digest.hexdigest()


def _has_table_column(conn: Any, table: str, column: str) -> bool:
    return any(
        str(r[1]) == column
        for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()
    )


def watermark_facts(conn: Any) -> dict[str, Any]:
    def scalar(sql: str) -> Any:
        row = conn.execute(sql).fetchone()
        return None if row is None else row[0]

    adaptive = (
        scalar("SELECT adaptive_pacing FROM proactive_settings WHERE character_id='char-alpha'")
        if _has_table_column(conn, "proactive_settings", "adaptive_pacing")
        else None
    )
    return {
        "tombstone_rows": int(scalar("SELECT count(*) FROM memory_tombstones")),
        "tombstone_seq": scalar("SELECT max(seq) FROM memory_tombstones"),
        "suppressed_rows": int(scalar("SELECT count(*) FROM memory_suppressed_sources")),
        "suppressed_tombstone_seq": scalar(
            "SELECT max(tombstone_seq) FROM memory_suppressed_sources"
        ),
        "invalidation_rows": int(scalar("SELECT count(*) FROM memory_invalidations")),
        "invalidation_max_seq": scalar("SELECT max(seq) FROM memory_invalidations"),
        "review_rows": int(scalar("SELECT count(*) FROM memory_reviews")),
        "review_max_seq": scalar("SELECT max(seq) FROM memory_reviews"),
        "revoked_grant_rows": int(
            scalar("SELECT count(*) FROM perception_grants WHERE status='revoked'")
        ),
        "revoked_grant_version": scalar(
            "SELECT max(version) FROM perception_grants WHERE status='revoked'"
        ),
        "settings_version": scalar(
            "SELECT version FROM proactive_settings WHERE character_id='char-alpha'"
        ),
        "adaptive_pacing": adaptive,
        "memory_active_version": scalar(
            "SELECT max(version) FROM memory_versions "
            "WHERE memory_id='mem-active' AND status='active'"
        ),
        "memory_versions": int(scalar("SELECT count(*) FROM memory_versions")),
        "memory_source_links": int(scalar("SELECT count(*) FROM memory_source_links")),
        "local_control_receipt": scalar(
            "SELECT event_id FROM local_auto_followup_items WHERE plan_key='plan-hist'"
        )
        if _has_table_column(conn, "local_auto_followup_items", "plan_key")
        else None,
    }


def expected_watermarks(start_version: int, db_version: int) -> dict[str, Any]:
    adaptive = None if db_version < 24 else (0 if start_version <= 23 else 1)
    # intermediate versions before 25 do not yet have local_auto_followup_items/plan rows
    receipt = (
        "evt-auto-hist"
        if start_version == 25 and db_version == 25
        else None
    )
    return {
        "tombstone_rows": 1,
        "tombstone_seq": 1,
        "suppressed_rows": 1,
        "suppressed_tombstone_seq": 1,
        "invalidation_rows": 2,
        "invalidation_max_seq": 2,
        "review_rows": 3,
        "review_max_seq": 3,
        "revoked_grant_rows": 1,
        "revoked_grant_version": 3,
        "settings_version": 5,
        "adaptive_pacing": adaptive,
        "memory_active_version": 2,
        "memory_versions": 3,
        "memory_source_links": 4,
        "local_control_receipt": receipt,
    }


def _feature_counts(conn: Any, start_version: int, db_version: int) -> dict[str, int]:
    out: dict[str, int] = {}
    for table, intro in FEATURE_TABLES.items():
        if intro > db_version:
            continue
        exists = conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if exists is None:
            out[table] = -1
            continue
        count = int(conn.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0])
        out[table] = count
    return out


def verify_fixture_data(
    conn: Any,
    start_version: int,
    db_version: int,
) -> dict[str, Any]:
    issues: list[str] = []
    facts = watermark_facts(conn)
    expected = expected_watermarks(start_version, db_version)
    if facts != expected:
        issues.append("watermark_or_old_row_mismatch")
    counts = _feature_counts(conn, start_version, db_version)
    for table, intro in FEATURE_TABLES.items():
        if intro > db_version:
            continue
        expected_count = EXPECTED_FEATURE_COUNTS[table] if intro <= start_version else 0
        if counts.get(table) != expected_count:
            issues.append("feature_row_count_mismatch")
            break
    if start_version >= 21 and db_version >= 21:
        row = conn.execute(
            "SELECT a.status,g.enabled,o.status FROM continuous_attempts a "
            "JOIN continuous_grants g ON g.id=a.grant_id "
            "JOIN cognition_opportunities o ON o.source_event_id=a.source_event_id "
            "WHERE a.request_key='req-cont-1' AND a.attempt_id='att-cont-1'"
        ).fetchone()
        if row is None or tuple(row) != ("unknown", 1, "pending"):
            issues.append("continuous_unknown_or_grant_mismatch")
    if start_version >= 22 and db_version >= 22:
        row = conn.execute(
            "SELECT s.start,s.end,m.model_kind,m.core_validated "
            "FROM local_discovery_spans s JOIN local_discovery_metrics m "
            "ON m.attempt_id='att-cont-1' WHERE s.evidence_id='ev-1'"
        ).fetchone()
        if row is None or tuple(row) != (0, 4, "no_candidate", 0):
            issues.append("local_discovery_row_mismatch")
    if start_version >= 23 and db_version >= 23:
        row = conn.execute(
            "SELECT request_key,memory_id,memory_version FROM proactive_followups "
            "WHERE request_key='followup-hist'"
        ).fetchone()
        if row is None or tuple(row) != ("followup-hist", "mem-active", 2):
            issues.append("proactive_followup_row_mismatch")
    if start_version == 25 and db_version >= 25:
        row = conn.execute(
            "SELECT p.plan_key,p.state,i.position,i.topic,i.event_id,i.admitted_at,"
            "i.delivery,i.outcome,i.displayed_at,i.settled_at,i.expires_at,p.expires_at "
            "FROM local_auto_followup_plans p JOIN local_auto_followup_items i "
            "ON p.owner_id=i.owner_id AND p.character_id=i.character_id "
            "AND p.plan_key=i.plan_key WHERE p.plan_key='plan-hist'"
        ).fetchone()
        if row is None or tuple(row) != (
            "plan-hist", "active", 1, "preference.drink", "evt-auto-hist",
            1730000001400, "suppressed", "user_interaction", 1730000001450,
            1730000001460, 1730000001300 + 604800000, 1730000001300 + 604800000,
        ):
            issues.append("v25_plan_or_receipt_mismatch")
        event = conn.execute(
            "SELECT count(*) FROM proactive_events WHERE event_id='evt-auto-hist'"
        ).fetchone()[0]
        if int(event) != 0:
            issues.append("v25_pruned_receipt_event_not_pruned")
    return {"ok": not issues, "issues": sorted(set(issues)), "facts": facts, "counts": counts}


def _insert_common_rows(conn: sqlite3.Connection, owner_id: str, owner_actor_id: str) -> None:
    char_id = md.CHAR_ID
    conv_id = md.CONV_ID
    owner = owner_id
    actor_owner = owner_actor_id
    char_actor = md.ACTOR_CHAR_ID
    conn.execute(
        "INSERT INTO characters(id,owner_id,state,permission_version,created_at) "
        "VALUES(?,?,'active',2,1700000000000)",
        (char_id, owner),
    )
    conn.execute(
        "INSERT INTO actors(id,owner_id,character_id,kind) VALUES(?,?,?,'character')",
        (char_actor, owner, char_id),
    )
    # characters 触发器自动创建 personas 与 persona_versions v1（真实 A94 结构行为）
    conn.execute(
        "INSERT INTO persona_field_values(owner_id,character_id,version,field_id,"
        "field_version,value,origin_version) VALUES(?,?,1,'values',1,?,1)",
        (owner, char_id, '{"text":"合成角色价值"}'),
    )
    conn.execute(
        "INSERT INTO conversations(id,owner_id,character_id,state,version,created_at,"
        "title,metadata_revision,context_generation,context_boundary) "
        "VALUES(?,?,?,'active',3,1700000000100,'合成历史对话',2,2,1)",
        (conv_id, owner, char_id),
    )
    conn.execute(
        "INSERT INTO operations(id,input,fixture_point,fixture_call) VALUES"
        "('op-hist-1','合成历史问题一：偏好什么茶？',NULL,NULL),"
        "('op-hist-2','合成历史问题二：已撤回',NULL,NULL)"
    )
    conn.execute(
        "INSERT INTO conversation_turns(id,operation,owner_id,character_id,"
        "conversation_id,interrupt,context_session,withdrawn_at,context_generation) "
        "VALUES('turn-hist-1','op-hist-1',?,?,'conv-main',0,NULL,NULL,2),"
        "('turn-hist-2','op-hist-2',?,?,'conv-main',1,NULL,1730000000900,2)",
        (owner, char_id, owner, char_id),
    )
    conn.execute(
        "INSERT INTO conversation_history(seq,operation,entry_key,kind,source,"
        "native_session,native_id,native_seq,content,state) VALUES"
        "(1,'op-hist-1','user:1','user','core','sess-hist','msg-hist-1',1,"
        "'合成历史问题一：偏好什么茶？',NULL),"
        "(2,'op-hist-1','assistant:1','assistant','core','sess-hist','msg-hist-2',2,"
        "'合成历史回答一：偏好乌龙茶。',NULL),"
        "(3,'op-hist-2','user:1','user','core','sess-hist','msg-hist-3',3,"
        "'合成历史问题二：已撤回',NULL),"
        "(4,'op-hist-2','terminal:completed','terminal','core','sess-hist',"
        "'msg-hist-4',4,NULL,'completed')"
    )
    conn.execute(
        "INSERT INTO experience_sources(source_event_id,message_id,history_seq,"
        "operation,owner_id,character_id,actor_id,subject_actor_id,conversation_id,"
        "turn_id,occurred_at,received_at,timestamp_source) VALUES"
        "('evt-hist-1','hist-msg-1',1,'op-hist-1',?,?,?,?,'conv-main','turn-hist-1',"
        "1730000000200,1730000000201,'core_received'),"
        "('evt-hist-2','hist-msg-2',2,'op-hist-1',?,?,?,?,'conv-main','turn-hist-1',"
        "1730000000300,1730000000301,'dsh_event')",
        (
            owner, char_id, actor_owner, actor_owner,
            owner, char_id, actor_owner, actor_owner,
        ),
    )
    conn.execute(
        "INSERT INTO memory_subjects(owner_id,character_id,id,kind,actor_id,label,created_at) "
        "VALUES(?,?,?,'owner',?,NULL,1700000000000)",
        (owner, char_id, actor_owner, actor_owner),
    )
    conn.execute(
        "INSERT INTO memory_subjects(owner_id,character_id,id,kind,actor_id,label,created_at) "
        "VALUES(?,?,?,'character',?,NULL,1700000000000)",
        (owner, char_id, char_actor, char_actor),
    )
    conn.execute(
        "INSERT INTO memory_evidence(id,owner_id,character_id,source_event_id,"
        "permission_version,visibility_scope,granted_by,granted_at) VALUES"
        "('ev-1',?,?,'evt-hist-1',1,'character_private',?,1730000000400),"
        "('ev-2',?,?,'evt-hist-2',2,'character_private',?,1730000000410)",
        (owner, char_id, actor_owner, owner, char_id, actor_owner),
    )
    conn.execute(
        "INSERT INTO memory_candidates(id,owner_id,character_id,subject_actor_id,"
        "subject_kind,memory_type,topic,content,sensitivity,visibility_scope,"
        "permission_version,occurred_at,received_at,confidence,importance,"
        "explicit_request,version,status,signature,base_version,memory_id,created_by,created_at) "
        "VALUES('cand-obs',?,?,?,'character','fact','preference.drink','合成观察候选',"
        "'ordinary','character_private',2,1730000000350,1730000000351,0.8,0.7,0,1,"
        "'pending','sig-obs-1',0,NULL,?,1730000000352)",
        (owner, char_id, char_actor, actor_owner),
    )
    conn.execute(
        "INSERT INTO memory_items(id,owner_id,character_id,subject_actor_id,"
        "memory_type,topic,visibility_scope) VALUES"
        "('mem-active',?,?,?,'fact','preference.drink','character_private'),"
        "('mem-forgotten',?,?,?,'fact','preference.food','character_private')",
        (owner, char_id, char_actor, owner, char_id, char_actor),
    )
    conn.execute(
        "INSERT INTO memory_reviews(id,owner_id,character_id,request_key,request_hash,"
        "candidate_id,memory_id,action,result,created_by,created_at) VALUES"
        "('review-accept',?,?,'req-accept-1','hash-accept',NULL,'mem-active',"
        "'accept',?,?,1730000000500),"
        "('review-forget',?,?,'req-forget-2','hash-forget',NULL,'mem-forgotten',"
        "'forget',?,?,1730000000600),"
        "('review-update',?,?,'req-update-3','hash-update',NULL,'mem-active',"
        "'update',?,?,1730000000700)",
        (
            owner, char_id, '{"ok":true}', actor_owner,
            owner, char_id, '{"ok":true}', actor_owner,
            owner, char_id, '{"ok":true}', actor_owner,
        ),
    )
    conn.execute(
        "INSERT INTO memory_versions(owner_id,character_id,memory_id,version,content,"
        "sensitivity,permission_version,occurred_at,received_at,valid_from,valid_until,"
        "confidence,importance,status,change_reason,review_id,created_by,created_at) VALUES"
        "(?,?,'mem-active',1,'合成历史偏好：乌龙茶','ordinary',1,1730000000500,"
        "1730000000501,1730000000500,NULL,0.9,0.8,'historical','accepted',"
        "'review-accept',?,1730000000500),"
        "(?,?,'mem-active',2,'合成历史偏好：乌龙茶（无糖）','ordinary',2,1730000000700,"
        "1730000000701,1730000000700,NULL,0.95,0.8,'active','user_correction',"
        "'review-update',?,1730000000700),"
        "(?,?,'mem-forgotten',1,'合成已遗忘记忆：偏好米饭','ordinary',1,1730000000600,"
        "1730000000601,1730000000600,NULL,0.8,0.7,'active','accepted',"
        "'review-forget',?,1730000000600)",
        (
            owner, char_id, actor_owner,
            owner, char_id, actor_owner,
            owner, char_id, actor_owner,
        ),
    )
    conn.execute(
        "INSERT INTO memory_source_links(owner_id,character_id,memory_id,version,evidence_id) VALUES"
        "(?,?,'mem-active',1,'ev-1'),"
        "(?,?,'mem-active',2,'ev-1'),"
        "(?,?,'mem-active',2,'ev-2'),"
        "(?,?,'mem-forgotten',1,'ev-2')",
        (owner, char_id, owner, char_id, owner, char_id, owner, char_id),
    )
    cur = conn.execute(
        "INSERT INTO memory_tombstones(owner_id,character_id,memory_id,review_id,created_at) "
        "VALUES(?,?,'mem-forgotten','review-forget',1730000000600)",
        (owner, char_id),
    )
    tombstone_seq = cur.lastrowid
    conn.execute(
        "INSERT INTO memory_suppressed_sources(owner_id,character_id,evidence_id,tombstone_seq) "
        "VALUES(?,?,'ev-2',?)",
        (owner, char_id, tombstone_seq),
    )
    conn.execute(
        "INSERT INTO memory_invalidations(owner_id,character_id,memory_id,version,reason,created_at) VALUES"
        "(?,?,'mem-active',1,'superseded',1730000000700),"
        "(?,?,'mem-forgotten',1,'forgotten',1730000000600)",
        (owner, char_id, owner, char_id),
    )
    conn.execute(
        "INSERT INTO perception_grants(permission_id,owner_id,data_category,status,version,"
        "purpose,recipient,capture_scope,changed_at,expires_at) VALUES"
        "('perm-hist-revoked',?,'frontmost_app','revoked',3,'local_capture',"
        "'local_core','active_login_session',1730000000800,1730000099999)",
        (owner,),
    )
    conn.execute(
        "INSERT INTO proactive_settings(owner_id,character_id,version,enabled,"
        "frequency,quiet_start,quiet_end,paused_until,next_due,content_mode,grant_id) "
        "VALUES(?,?,5,1,'hourly',60,120,1730000010000,1730000002000,'local',NULL)",
        (owner, char_id),
    )
    conn.execute(
        "INSERT INTO proactive_events(event_id,owner_id,character_id,conversation_id,"
        "permission_version,conversation_version,context_generation,settings_version,"
        "surface_id,policy_version,reason,message,due_at,created_at,expires_at,status,"
        "outcome,displayed_at,settled_at,stages,content_mode) VALUES"
        "('evt-proactive-1',?,?,'conv-main',2,3,2,5,'surface-hist',1,"
        "'scheduled_check_in','合成主动消息',1730000002100,1730000002050,"
        "1730000002700,'suppressed','paused_hour',NULL,1730000002060,NULL,'local')",
        (owner, char_id),
    )


def _insert_observation_reflection_rows(conn: sqlite3.Connection, owner_id: str, owner_actor_id: str) -> None:
    char_id = md.CHAR_ID
    owner, actor_owner, char_actor = owner_id, owner_actor_id, md.ACTOR_CHAR_ID
    quote = "合成观察"
    conn.execute(
        "INSERT INTO role_observations(evidence_id,candidate_id,owner_id,character_id,"
        "confirmed_by,start,end,quote,rules_version) VALUES('ev-1','cand-obs',?,?,?,"
        "0,?,?,'rules-obs-1')",
        (owner, char_id, actor_owner, len(quote), quote),
    )
    conn.execute(
        "INSERT INTO reflection_grants(id,owner_id,character_id,binding_hash,binding,"
        "budget_id,max_calls,enabled) VALUES('refl-grant-1',?,?,'binding-hash','{}',"
        "'budget-refl-1',2,1)",
        (owner, char_id),
    )
    conn.execute(
        "INSERT INTO evolution_candidates(id,owner_id,character_id,subject_actor_id,"
        "base_persona_version,permission_version,visibility_scope,confidence,extractor,"
        "model,rules_version,reason,signature,status,version,created_at) "
        "VALUES('evo-cand-1',?,?,?,1,2,'character_private',0.6,'persona_reflection',"
        "'none','rules-refl-1','合成反思候选','sig-evo-1','pending',1,1730000000450)",
        (owner, char_id, char_actor),
    )
    conn.execute(
        "INSERT INTO evolution_candidate_changes(owner_id,character_id,candidate_id,"
        "field_id,suggested_value,edited_value) VALUES(?,?,'evo-cand-1','values',"
        "?,NULL)",
        (owner, char_id, '{"text":"合成反思"}'),
    )
    conn.execute(
        "INSERT INTO evolution_evidence(owner_id,character_id,candidate_id,field_id,"
        "memory_id,memory_version,evidence_id,source_event_id,authorized_by) "
        "VALUES(?,?,'evo-cand-1','values','mem-active',2,'ev-1','evt-hist-1',?)",
        (owner, char_id, actor_owner),
    )
    conn.execute(
        "INSERT INTO reflection_attempts(request_key,attempt_id,grant_id,owner_id,"
        "character_id,conversation_id,field_id,persona_version,renderer_pid,selection,"
        "preview,input_hash,expires_at,status,admitted_at,sent_at,candidate_id) "
        "VALUES('req-refl-1','att-refl-1','refl-grant-1',?,?,'conv-main','values',1,"
        "1001,'selected','合成反思预览','hash-input-refl',NULL,'admitted',"
        "1730000000460,NULL,'evo-cand-1')",
        (owner, char_id),
    )
    conn.execute(
        "INSERT INTO reflection_evidence_review(owner_id,character_id,candidate_id,"
        "evidence_id,preview_number,model_cited) VALUES(?,?,'evo-cand-1','ev-1',1,1)",
        (owner, char_id),
    )
    conn.execute(
        "INSERT INTO reflection_text_grants(owner_id,character_id,field_id,origin_version,"
        "receipt,binding_hash,content_hash,enabled) VALUES(?,?,'values',1,"
        "'receipt-refl-1','binding-hash','content-hash',1)",
        (owner, char_id),
    )


def _insert_cognition_continuous_rows(conn: sqlite3.Connection, owner_id: str, owner_actor_id: str) -> None:
    char_id = md.CHAR_ID
    owner = owner_id
    conn.execute(
        "INSERT INTO cognition_scopes(id,owner_id,character_id,conversation_id,"
        "permission_version,conversation_version,context_generation,mode,after_seq,"
        "opened_at,actor_id) VALUES('cog-scope-1',?,?,'conv-main',2,3,2,'local',"
        "1,1730000000470,?)",
        (owner, char_id, owner_actor_id),
    )
    conn.execute(
        "INSERT INTO continuous_grants(id,scope_id,binding_hash,binding,max_calls,"
        "starts_at,expires_at,after_seq,enabled) VALUES('cont-grant-1','cog-scope-1',"
        "'binding-hash','{}',5,1730000000000,1739999999999,0,1)"
    )
    conn.execute(
        "INSERT INTO cognition_opportunities(source_event_id,scope_id,character_id,"
        "kind,topic,rules,source_hash,created_at,expires_at,status,grant_id) "
        "VALUES('evt-hist-2','cog-scope-1',?,'observation','preference.drink',"
        "'rules-cog-1','hash-source-1',1730000000480,1730000005000,'pending',"
        "'cont-grant-1')",
        (char_id,),
    )
    conn.execute(
        "INSERT INTO continuous_attempts(request_key,attempt_id,grant_id,"
        "source_event_id,input_hash,host_epoch,status,admitted_at,sent_at) "
        "VALUES('req-cont-1','att-cont-1','cont-grant-1','evt-hist-2',"
        "'hash-input-cont','host-hist-1','unknown',1730000000490,NULL)"
    )
    conn.execute(
        "INSERT INTO continuous_results(evidence_id,attempt_id,candidate_id,model,"
        "rules_version,quote,proposed_value,qualifiers) "
        "VALUES('ev-1','att-cont-1','cand-obs','none','rules-cog-1','合成观察',"
        "NULL,NULL)"
    )


def _insert_discovery_rows(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO local_discovery_spans(evidence_id,start,end) "
        "VALUES('ev-1',0,4)"
    )
    conn.execute(
        "INSERT INTO local_discovery_metrics(attempt_id,model_kind,core_validated) "
        "VALUES('att-cont-1','no_candidate',0)"
    )


def _insert_proactive_followup_row(conn: sqlite3.Connection, owner_id: str) -> None:
    conn.execute(
        "INSERT INTO proactive_followups(owner_id,character_id,conversation_id,"
        "request_key,permission_version,conversation_version,context_generation,"
        "memory_id,memory_version,authorized_at,expires_at,offered_event_id) VALUES"
        "(?,?,'conv-main','followup-hist',2,3,2,'mem-active',2,1730000001000,"
        "1730600001000,NULL)",
        (owner_id, md.CHAR_ID),
    )


def _insert_v25_followup_receipt(conn: sqlite3.Connection, owner_id: str) -> None:
    char_id = md.CHAR_ID
    owner = owner_id
    authorized_at = 1730000001300
    expires_at = authorized_at + 604800000
    conn.execute(
        "INSERT INTO local_auto_followup_plans(owner_id,character_id,conversation_id,"
        "plan_key,permission_version,conversation_version,context_generation,"
        "authorized_at,expires_at,state) VALUES(?,?,'conv-main','plan-hist',2,3,2,?,?, 'active')",
        (owner, char_id, authorized_at, expires_at),
    )
    conn.execute(
        "INSERT INTO local_auto_followup_items(owner_id,character_id,plan_key,position,"
        "memory_id,memory_version,topic,expires_at,retired,event_id,admitted_at,"
        "delivery,outcome,displayed_at,settled_at) VALUES"
        "(?,?,'plan-hist',1,'mem-active',2,'preference.drink',?,NULL,'evt-auto-hist',"
        "1730000001400,'pending',NULL,NULL,NULL)",
        (owner, char_id, expires_at),
    )
    conn.execute(
        "INSERT INTO proactive_events(event_id,owner_id,character_id,conversation_id,"
        "permission_version,conversation_version,context_generation,settings_version,"
        "surface_id,policy_version,reason,message,due_at,created_at,expires_at,status,"
        "outcome,displayed_at,settled_at,stages,content_mode) VALUES"
        "('evt-auto-hist',?,?,'conv-main',2,3,2,5,'surface-hist',1,"
        "'memory_auto_followup','合成自动跟进',1730000001400,1730000001400,"
        "1730000001600,'pending',NULL,NULL,NULL,NULL,'local')",
        (owner, char_id),
    )
    conn.execute(
        "UPDATE proactive_events SET status='suppressed',outcome='user_interaction',"
        "displayed_at=1730000001450,settled_at=1730000001460 "
        "WHERE event_id='evt-auto-hist'"
    )
    conn.execute("DELETE FROM proactive_events WHERE event_id='evt-auto-hist'")


def _insert_historical_rows(conn: sqlite3.Connection, start_version: int) -> None:
    row = conn.execute(
        "SELECT o.id,a.id FROM owners o JOIN actors a ON a.owner_id=o.id AND a.kind='owner'"
    ).fetchone()
    if row is None:
        raise HistoricalMigrationError("synthetic owner seed missing")
    owner_id, owner_actor_id = str(row[0]), str(row[1])
    _insert_common_rows(conn, owner_id, owner_actor_id)
    _insert_observation_reflection_rows(conn, owner_id, owner_actor_id)
    if start_version >= 21:
        _insert_cognition_continuous_rows(conn, owner_id, owner_actor_id)
    if start_version >= 22:
        _insert_discovery_rows(conn)
    if start_version >= 23:
        _insert_proactive_followup_row(conn, owner_id)
    if start_version >= 24:
        conn.execute(
            "UPDATE proactive_settings SET adaptive_pacing=1 WHERE character_id='char-alpha'"
        )
    if start_version >= 25:
        _insert_v25_followup_receipt(conn, owner_id)


def create_historical_source(
    ws: d32.Workspace,
    start_version: int,
    structure_mode: str,
    name: str,
) -> Path:
    if type(start_version) is not int or start_version not in HISTORICAL_VERSIONS:
        raise HistoricalMigrationError("historical version invalid")
    if structure_mode not in ("pure", "runtime_indexes"):
        raise HistoricalMigrationError("structure mode invalid")
    if not SAFE_NAME_RE.fullmatch(name):
        raise SafetyBoundaryError("synthetic db name invalid")
    path = _ensure_absent(ws, ws.db_root / f"{name}.sqlite3", "historical source")
    identity: tuple[int, int] | None = None
    fd: int | None = None
    conn: sqlite3.Connection | None = None
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        st = os.fstat(fd)
        identity = (st.st_dev, st.st_ino)
        os.close(fd)
        fd = None
        conn = sqlite3.connect(str(path), isolation_level=None)
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=DELETE")
        for step in _catalog().steps[:start_version]:
            md._apply_single_step(conn, step)
        conn.execute("BEGIN IMMEDIATE")
        _insert_historical_rows(conn, start_version)
        conn.commit()
        if structure_mode == "runtime_indexes":
            for item in d32._manifest()["runtime_indexes"]:
                conn.execute(item["create_sql"])
        conn.close()
        conn = None
        if d32._present_sidecars(path):
            raise SafetyBoundaryError("historical source sidecar residue")
        os.chmod(path, 0o600)
        after = os.lstat(path)
        if (
            stat.S_ISLNK(after.st_mode)
            or not stat.S_ISREG(after.st_mode)
            or (after.st_dev, after.st_ino) != identity
            or after.st_nlink != 1
        ):
            raise SafetyBoundaryError("historical source identity changed")
        return path
    except BaseException:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if conn is not None:
            try:
                if conn.in_transaction:
                    conn.rollback()
            except sqlite3.Error:
                pass
            try:
                conn.close()
            except sqlite3.Error:
                pass
        _cleanup_owned_path(ws, path, identity, "historical source cleanup")
        raise


def _guard_file(ws: d32.Workspace, path: Path | str, what: str, *, require_exists: bool = True) -> Path:
    try:
        return d32._guard_workspace_file(ws, path, what, require_exists=require_exists)
    except d32.SafetyBoundaryError as exc:
        raise SafetyBoundaryError(f"{what} violates workspace boundary") from exc


def _utc_now() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _db_file(ws: d32.Workspace, name: str, what: str, *, require_exists: bool = True) -> Path:
    if not SAFE_NAME_RE.fullmatch(name):
        raise SafetyBoundaryError(f"{what} name invalid")
    return _guard_file(
        ws, ws.db_root / f"{name}.sqlite3", what, require_exists=require_exists
    )


def _meta_file(ws: d32.Workspace, name: str, what: str, *, require_exists: bool = True) -> Path:
    if not SAFE_NAME_RE.fullmatch(name):
        raise SafetyBoundaryError(f"{what} name invalid")
    return _guard_file(
        ws, ws.work_root / f"{name}.json", what, require_exists=require_exists
    )


def _guard_publish_target(ws: d32.Workspace, path: Path, what: str) -> Path:
    parent = path.parent
    if parent not in (ws.db_root, ws.work_root):
        raise SafetyBoundaryError(f"{what} parent outside workspace directories")
    try:
        return cd.guard_direct_child_target(
            ws.root, parent, path, SafetyBoundaryError
        )
    except SafetyBoundaryError:
        raise
    except Exception as exc:
        raise SafetyBoundaryError(f"{what} target boundary unsafe") from exc


def _ensure_absent(ws: d32.Workspace, path: Path, what: str) -> Path:
    return _guard_publish_target(ws, path, what)


def _file_identity(path: Path) -> tuple[int, int] | None:
    try:
        st = os.lstat(path)
    except OSError:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return None
    return (st.st_dev, st.st_ino)


def _cleanup_owned_path(
    ws: d32.Workspace, path: Path, identity: tuple[int, int] | None, what: str = "owned file"
) -> bool:
    """仅删除本轮创建且仍是同一普通文件的路径；不触碰任何 sidecar 或迟到结果。"""
    try:
        if identity is None or path.parent not in (ws.db_root, ws.work_root):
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


def _remove_own_file(ws: d32.Workspace, path: Path, what: str = "staging") -> None:
    guarded = _guard_file(ws, path, what, require_exists=False)
    if os.path.lexists(guarded):
        st = os.lstat(guarded)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise SafetyBoundaryError("staging file unsafe")
        os.unlink(guarded)
        # 不清任何 sidecar：迟到或无关 sidecar 必须保留。


def _write_all_fd(fd: int, data: bytes) -> None:
    view = memoryview(data)
    total = 0
    while total < len(view):
        written = os.write(fd, view[total:])
        if type(written) is not int or written <= 0:
            raise OSError("short write")
        total += written
    if total != len(view):
        raise OSError("short write")


def _write_owned_file(
    ws: d32.Workspace, path: Path, data: bytes, what: str
) -> tuple[Path, tuple[int, int]]:
    guarded = _ensure_absent(ws, path, what)
    identity: tuple[int, int] | None = None
    fd: int | None = None
    try:
        fd = os.open(guarded, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        st = os.fstat(fd)
        identity = (st.st_dev, st.st_ino)
        _write_all_fd(fd, data)
        os.fsync(fd)
        os.close(fd)
        fd = None
        after = os.lstat(guarded)
        if (
            stat.S_ISLNK(after.st_mode)
            or not stat.S_ISREG(after.st_mode)
            or (after.st_dev, after.st_ino) != identity
            or after.st_size != len(data)
        ):
            raise SafetyBoundaryError(f"{what} write identity or size mismatch")
        return guarded, identity
    except BaseException:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        _cleanup_owned_path(ws, guarded, identity, what)
        raise


def _copy_owned_file(
    ws: d32.Workspace, source: Path, dest: Path, what: str
) -> dict[str, Any]:
    src = _guard_file(ws, source, "copy source", require_exists=True)
    if src.parent != ws.db_root or d32._present_sidecars(src):
        raise SafetyBoundaryError("copy source path or sidecar unsafe")
    dst = _ensure_absent(ws, dest, what)
    before = cd.sha256_file(src)
    data = src.read_bytes()
    if _sha256_bytes(data) != before:
        raise SafetyBoundaryError("copy source changed during read")
    fd: int | None = None
    identity: tuple[int, int] | None = None
    try:
        fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        st = os.fstat(fd)
        identity = (st.st_dev, st.st_ino)
        _write_all_fd(fd, data)
        os.fsync(fd)
        os.close(fd)
        fd = None
        after = os.lstat(dst)
        if (
            stat.S_ISLNK(after.st_mode)
            or not stat.S_ISREG(after.st_mode)
            or (after.st_dev, after.st_ino) != identity
            or after.st_size != len(data)
            or cd.sha256_file(dst) != before
        ):
            raise SafetyBoundaryError("copy write identity, size or hash mismatch")
        return {"path": dst, "identity": identity, "sha256": before}
    except BaseException:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        _cleanup_owned_path(ws, dst, identity, what)
        raise


def _copy_own_bytes(ws: d32.Workspace, source: Path, dest: Path, what: str) -> str:
    return str(_copy_owned_file(ws, source, dest, what)["sha256"])


def _sqlite_backup_to_owned(
    ws: d32.Workspace,
    source_path: Path,
    stage_path: Path,
    what: str,
    *,
    error_cls: type[HistoricalMigrationError] = BackupVerificationError,
) -> tuple[Path, tuple[int, int]]:
    """O_EXCL 预占暂存文件后以 SQLite backup API 写入；不覆盖迟到结果。"""
    guarded = _ensure_absent(ws, stage_path, what)
    reserved_id: tuple[int, int] | None = None
    fd: int | None = None
    try:
        fd = os.open(guarded, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
        st = os.fstat(fd)
        reserved_id = (st.st_dev, st.st_ino)
        os.close(fd)
        fd = None
        try:
            src_conn = cd.connect_readonly(source_path, timeout=SQLITE_TIMEOUT_SECONDS)
        except sqlite3.Error as exc:
            raise error_cls("backup source cannot be opened") from exc
        dest: sqlite3.Connection | None = None
        try:
            dest = sqlite3.connect(
                str(guarded), isolation_level=None, timeout=SQLITE_TIMEOUT_SECONDS
            )
            dest.execute("PRAGMA foreign_keys=ON")
            deadline = time.monotonic() + SQLITE_TIMEOUT_SECONDS
            def progress(status: int, remaining: int, total: int) -> None:
                if status in (cd.SQLITE_BUSY, cd.SQLITE_LOCKED) and time.monotonic() >= deadline:
                    raise error_cls("sqlite backup busy")
            src_conn.backup(dest, pages=1, progress=progress, sleep=0.01)
            dest.execute("PRAGMA journal_mode=DELETE")
        except HistoricalMigrationError:
            raise
        except sqlite3.Error as exc:
            raise error_cls("sqlite backup failed") from exc
        finally:
            if dest is not None:
                try:
                    dest.close()
                except sqlite3.Error:
                    pass
            try:
                src_conn.close()
            except sqlite3.Error:
                pass
        if d32._present_sidecars(guarded):
            raise error_cls("backup staging sidecar residue")
        os.chmod(guarded, 0o600)
        with open(guarded, "rb") as handle:
            os.fsync(handle.fileno())
        after = os.lstat(guarded)
        if (
            stat.S_ISLNK(after.st_mode)
            or not stat.S_ISREG(after.st_mode)
            or (after.st_dev, after.st_ino) != reserved_id
        ):
            raise SafetyBoundaryError("backup staging identity changed")
        return guarded, reserved_id
    except BaseException as exc:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        _cleanup_owned_path(ws, guarded, reserved_id, what)
        if isinstance(exc, (HistoricalMigrationError, KeyboardInterrupt, SystemExit)):
            raise
        raise error_cls("sqlite backup staging write failed") from exc


def _publish_owned_file(
    ws: d32.Workspace, staging: Path, target: Path, what: str
) -> tuple[int, int]:
    staging_guarded = _guard_file(ws, staging, "publish staging", require_exists=True)
    if staging_guarded.parent not in (ws.db_root, ws.work_root):
        raise SafetyBoundaryError("publish staging outside workspace directories")
    st = os.lstat(staging_guarded)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise SafetyBoundaryError("publish staging must be regular single-link file")
    if d32._present_sidecars(staging_guarded):
        raise SafetyBoundaryError("publish staging has sidecar residue")
    staging_identity = (st.st_dev, st.st_ino)
    target_guarded = _guard_publish_target(ws, target, what)
    try:
        cd.publish_hardlink_no_overwrite(staging_guarded, target_guarded)
    except FileExistsError as exc:
        raise SafetyBoundaryError(f"{what} target already exists") from exc
    linked_identity = _file_identity(target_guarded)
    try:
        if linked_identity != staging_identity:
            raise SafetyBoundaryError(f"{what} publication identity mismatch")
        if d32._present_sidecars(target_guarded):
            raise SafetyBoundaryError(f"{what} target sidecar appeared during publish")
        return linked_identity
    except BaseException:
        _cleanup_owned_path(ws, target_guarded, staging_identity, f"{what} cleanup")
        raise


def _guard_existing_owned(
    ws: d32.Workspace, path: Path, identity: tuple[int, int], what: str, *, expected_nlink: int = 1
) -> Path:
    guarded = _guard_file(ws, path, what, require_exists=True)
    st = os.lstat(guarded)
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or (st.st_dev, st.st_ino) != identity
        or st.st_nlink != expected_nlink
    ):
        raise SafetyBoundaryError(f"{what} identity or link count changed")
    return guarded


def _inspect_database(
    ws: d32.Workspace,
    path: Path,
    *,
    error_cls: type[HistoricalMigrationError] = PreflightError,
    legacy_version: int | None = None,
    start_version_for_fixture: int | None = None,
) -> dict[str, Any]:
    target = _guard_file(ws, path, "historical database", require_exists=True)
    if target.parent != ws.db_root:
        raise SafetyBoundaryError("historical database outside workspace db root")
    if d32._present_sidecars(target):
        raise SafetyBoundaryError("historical database has sidecar residue")
    before = cd.sha256_file(target)
    try:
        conn = d32.open_controlled_connection(ws, target)
    except SafetyBoundaryError:
        raise
    except d32.SafetyBoundaryError as exc:
        raise SafetyBoundaryError("controlled connection boundary violation") from exc
    except d32.AppSchemaAuditError as exc:
        raise error_cls("database cannot be opened") from exc
    except sqlite3.Error as exc:
        raise error_cls("database cannot be opened") from exc
    try:
        try:
            user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            integrity_rows = [
                tuple(r) for r in conn.execute("PRAGMA integrity_check").fetchall()
            ]
            integrity_ok = integrity_rows == [("ok",)]
            fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
            fk_count = len(fk_rows)
            snapshot = d32._snapshot_schema(conn)
            legacy = (
                md.legacy_snapshot_sha256(conn, legacy_version, _catalog())
                if legacy_version is not None
                else None
            )
            fixture = (
                verify_fixture_data(conn, start_version_for_fixture, user_version)
                if start_version_for_fixture is not None
                else None
            )
        except sqlite3.Error as exc:
            raise error_cls("database inspection failed") from exc
        except HistoricalMigrationError:
            raise
        except Exception as exc:
            raise error_cls("database inspection failed") from exc
    finally:
        conn.close()
    after = cd.sha256_file(target)
    if before != after or d32._present_sidecars(target):
        raise SafetyBoundaryError("historical database changed during read")
    return {
        "user_version": user_version,
        "integrity_ok": integrity_ok,
        "foreign_key_errors": fk_count,
        "snapshot": snapshot,
        "legacy_snapshot_sha256": legacy,
        "fixture": fixture,
        "fixture_ok": None if fixture is None else bool(fixture["ok"]),
        "fixture_issues": [] if fixture is None else list(fixture["issues"]),
        "fixture_facts": None if fixture is None else fixture["facts"],
        "fixture_counts": None if fixture is None else fixture["counts"],
        "sha256": before,
        "size_bytes": os.lstat(target).st_size,
    }


def preflight(
    ws: d32.Workspace,
    source_path: Path | str,
    *,
    free_bytes_fn: Any = None,
) -> dict[str, Any]:
    """空间/结构/完整性/旧资料语义预检；未通过前不创建备份或升级副本。"""
    source = _guard_file(ws, source_path, "historical source", require_exists=True)
    if source.parent != ws.db_root:
        raise SafetyBoundaryError("historical source outside workspace db root")
    if d32._present_sidecars(source):
        raise SafetyBoundaryError("historical source has sidecar residue")
    size = os.lstat(source).st_size
    required = size * SPACE_REQUIRED_COPIES + SPACE_HEADROOM_BYTES
    free = (
        int(free_bytes_fn(ws.root))
        if free_bytes_fn is not None
        else int(shutil.disk_usage(ws.root).free)
    )
    if free < required:
        raise DiskSpaceError("insufficient synthetic workspace free space")
    base = _inspect_database(ws, source, error_cls=PreflightError)
    version = base["user_version"]
    if version > TARGET_VERSION:
        raise UnsupportedVersionError("future version unsupported")
    if version not in HISTORICAL_VERSIONS:
        raise UnsupportedVersionError("historical version unsupported")
    pure_check = verify_structure_snapshot(base["snapshot"], version, False)
    if pure_check["ok"]:
        mode = "pure"
        structure_report = pure_check
    else:
        runtime_check = verify_structure_snapshot(base["snapshot"], version, True)
        if runtime_check["ok"]:
            mode = "runtime_indexes"
            structure_report = runtime_check
        else:
            raise StructureMismatchError(
                "forged/unsupported schema structure or unknown extra objects"
            )
    if not base["integrity_ok"] or base["foreign_key_errors"]:
        raise PreflightError("integrity or foreign key preflight failed")
    full = _inspect_database(
        ws,
        source,
        error_cls=PreflightError,
        legacy_version=version,
        start_version_for_fixture=version,
    )
    if full["sha256"] != base["sha256"] or full["user_version"] != version:
        raise SafetyBoundaryError("historical source changed during preflight")
    if not full["fixture_ok"]:
        raise PreflightError("historical synthetic fixture watermark or row preflight failed")
    return {
        "source_version": version,
        "start_version": version,
        "structure_mode": mode,
        "source_path": source,
        "source_sha256": full["sha256"],
        "source_size": size,
        "required_free_bytes": required,
        "free_bytes_at_check": free,
        "schema_fingerprint": base["snapshot"]["fingerprint"],
        "strict_fingerprint": bool(structure_report["strict_fingerprint_match"]),
        "structure_report": structure_report,
        "legacy_snapshot_sha256": full["legacy_snapshot_sha256"],
        "watermarks": full["fixture_facts"],
        "feature_counts": full["fixture_counts"],
        "steps": list(range(version + 1, TARGET_VERSION + 1)),
        "integrity_ok": True,
        "foreign_key_errors": 0,
    }


WATERMARK_INT_FIELDS = (
    "tombstone_rows",
    "tombstone_seq",
    "suppressed_rows",
    "suppressed_tombstone_seq",
    "invalidation_rows",
    "invalidation_max_seq",
    "review_rows",
    "review_max_seq",
    "revoked_grant_rows",
    "revoked_grant_version",
    "settings_version",
    "memory_active_version",
    "memory_versions",
    "memory_source_links",
)
WATERMARK_OPTIONAL_FIELDS = ("adaptive_pacing", "local_control_receipt")
WATERMARK_KEYS = frozenset((*WATERMARK_INT_FIELDS, *WATERMARK_OPTIONAL_FIELDS))
WORKSPACE_HEX_RE = re.compile(r"^[0-9a-f]{32}$")
UTC_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$"
)
DB_FILE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}\.sqlite3$")


def _valid_utc_timestamp(value: Any) -> bool:
    if type(value) is not str or UTC_TIMESTAMP_RE.fullmatch(value) is None:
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


def _valid_watermarks(value: Any) -> bool:
    if type(value) is not dict or set(value) != set(WATERMARK_KEYS):
        return False
    for key in WATERMARK_INT_FIELDS:
        item = value[key]
        if type(item) is not int or item < 0:
            return False
    adaptive = value["adaptive_pacing"]
    if adaptive is not None and (type(adaptive) is not int or adaptive not in (0, 1)):
        return False
    receipt = value["local_control_receipt"]
    if receipt is not None:
        if (
            type(receipt) is not str
            or not receipt
            or len(receipt) > 64
            or any(ord(ch) < 33 or ch in "/\\" for ch in receipt)
        ):
            return False
    return True


def _metadata_structure(meta: Any) -> dict[str, Any]:
    if type(meta) is not dict or tuple(sorted(meta)) != tuple(sorted(MANIFEST_FIXED_KEY_FIELDS)):
        raise BackupVerificationError("backup metadata fields invalid")
    if (
        type(meta["format"]) is not str
        or meta["format"] != BACKUP_FORMAT
        or type(meta["format_version"]) is not int
        or meta["format_version"] != 1
        or meta["synthetic_only"] is not True
        or type(meta["integrity_check"]) is not str
        or meta["integrity_check"] != "ok"
        or type(meta["foreign_key_check"]) is not str
        or meta["foreign_key_check"] != "ok"
        or type(meta["source_version"]) is not int
        or meta["source_version"] not in HISTORICAL_VERSIONS
        or type(meta["structure_mode"]) is not str
        or meta["structure_mode"] not in ("pure", "runtime_indexes")
        or type(meta["database_file"]) is not str
        or DB_FILE_RE.fullmatch(meta["database_file"]) is None
        or type(meta["size_bytes"]) is not int
        or meta["size_bytes"] <= 0
        or type(meta["sha256"]) is not str
        or SHA256_RE.fullmatch(meta["sha256"]) is None
        or type(meta["schema_fingerprint"]) is not str
        or SHA256_RE.fullmatch(meta["schema_fingerprint"]) is None
        or type(meta["legacy_snapshot_sha256"]) is not str
        or SHA256_RE.fullmatch(meta["legacy_snapshot_sha256"]) is None
        or type(meta["migration_manifest_sha256"]) is not str
        or SHA256_RE.fullmatch(meta["migration_manifest_sha256"]) is None
        or type(meta["workspace_id"]) is not str
        or WORKSPACE_HEX_RE.fullmatch(meta["workspace_id"]) is None
        or type(meta["nonce"]) is not str
        or WORKSPACE_HEX_RE.fullmatch(meta["nonce"]) is None
        or not _valid_utc_timestamp(meta["created_at"])
        or not _valid_watermarks(meta["watermarks"])
    ):
        raise BackupVerificationError("backup metadata values invalid")
    return meta


def verify_historical_backup(
    ws: d32.Workspace,
    backup_name: str,
    *,
    expected_start_version: int | None = None,
    expected_mode: str | None = None,
    expected_source_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    backup_db = _db_file(ws, backup_name, "backup database")
    meta_path = _meta_file(ws, backup_name, "backup metadata")
    if d32._present_sidecars(backup_db):
        raise BackupVerificationError("backup has sidecar residue")
    try:
        meta_bytes = meta_path.read_bytes()
        meta_text = meta_bytes.decode("utf-8")
        meta = _metadata_structure(cd.strict_json_loads(meta_text))
    except BackupVerificationError:
        raise
    except (UnicodeDecodeError, ValueError, TypeError, RecursionError, OSError) as exc:
        raise BackupVerificationError("backup metadata unreadable or invalid") from exc
    if meta["workspace_id"] != ws.workspace_id or meta["nonce"] != ws.nonce:
        raise BackupVerificationError("backup workspace binding mismatch")
    if meta["database_file"] != f"{backup_name}.sqlite3":
        raise BackupVerificationError("backup database filename mismatch")
    if meta["migration_manifest_sha256"] != _catalog().manifest_digest:
        raise BackupVerificationError("backup migration manifest digest mismatch")
    if expected_start_version is not None and meta["source_version"] != expected_start_version:
        raise BackupVerificationError("backup version mismatch")
    if expected_mode is not None and meta["structure_mode"] != expected_mode:
        raise BackupVerificationError("backup structure mode mismatch")
    before_sha = cd.sha256_file(backup_db)
    if before_sha != meta["sha256"] or os.lstat(backup_db).st_size != meta["size_bytes"]:
        raise BackupVerificationError("backup file hash mismatch")
    inspected = _inspect_database(
        ws,
        backup_db,
        error_cls=BackupVerificationError,
        legacy_version=meta["source_version"],
        start_version_for_fixture=meta["source_version"],
    )
    if inspected["user_version"] != meta["source_version"]:
        raise BackupVerificationError("backup schema version mismatch")
    if not inspected["integrity_ok"] or inspected["foreign_key_errors"]:
        raise BackupVerificationError("backup integrity or foreign key check failed")
    runtime_mode = meta["structure_mode"] == "runtime_indexes"
    structure = verify_structure_snapshot(
        inspected["snapshot"],
        meta["source_version"],
        runtime_mode,
    )
    if not structure["ok"] or not structure["strict_fingerprint_match"]:
        raise BackupVerificationError("backup structure verification failed")
    actual_fp = inspected["snapshot"]["fingerprint"]
    reference_fp = expected_snapshot(meta["source_version"], runtime_mode)["fingerprint"]
    if meta["schema_fingerprint"] != actual_fp:
        raise BackupVerificationError("backup schema fingerprint does not match actual snapshot")
    if meta["schema_fingerprint"] != reference_fp or actual_fp != reference_fp:
        raise BackupVerificationError("backup schema fingerprint does not match reference")
    if not inspected["fixture_ok"]:
        raise BackupVerificationError("backup fixture watermark or row verification failed")
    if inspected["legacy_snapshot_sha256"] != meta["legacy_snapshot_sha256"]:
        raise BackupVerificationError("backup legacy snapshot digest mismatch")
    if inspected["fixture_facts"] != meta["watermarks"]:
        raise BackupVerificationError("backup watermark metadata mismatch")
    if expected_source_info is not None:
        if type(expected_source_info) is not dict:
            raise BackupVerificationError("preflight source evidence invalid")
        expected_keys = (
            "source_version",
            "structure_mode",
            "schema_fingerprint",
            "legacy_snapshot_sha256",
            "watermarks",
        )
        if any(key not in expected_source_info for key in expected_keys):
            raise BackupVerificationError("preflight source evidence incomplete")
        if (
            type(expected_source_info["source_version"]) is not int
            or expected_source_info["source_version"] != meta["source_version"]
            or type(expected_source_info["structure_mode"]) is not str
            or expected_source_info["structure_mode"] != meta["structure_mode"]
            or type(expected_source_info["schema_fingerprint"]) is not str
            or SHA256_RE.fullmatch(expected_source_info["schema_fingerprint"]) is None
            or expected_source_info["schema_fingerprint"] != meta["schema_fingerprint"]
            or type(expected_source_info["legacy_snapshot_sha256"]) is not str
            or SHA256_RE.fullmatch(expected_source_info["legacy_snapshot_sha256"]) is None
            or expected_source_info["legacy_snapshot_sha256"] != meta["legacy_snapshot_sha256"]
            or not _valid_watermarks(expected_source_info["watermarks"])
            or expected_source_info["watermarks"] != meta["watermarks"]
        ):
            raise BackupVerificationError("backup does not match preflight source evidence")
    after_sha = cd.sha256_file(backup_db)
    if after_sha != before_sha or d32._present_sidecars(backup_db):
        raise SafetyBoundaryError("backup changed during verification")
    return {
        "backup_name": backup_name,
        "backup_path": backup_db,
        "metadata_path": meta_path,
        "metadata": meta,
        "metadata_sha256": _sha256_bytes(meta_bytes),
        "backup_sha256": before_sha,
        "source_version": meta["source_version"],
        "structure_mode": meta["structure_mode"],
        "schema_fingerprint": meta["schema_fingerprint"],
        "legacy_snapshot_sha256": meta["legacy_snapshot_sha256"],
        "watermarks": meta["watermarks"],
        "fixture_counts": inspected["fixture_counts"],
        "structure_report": structure,
    }


def _write_exclusive_file(ws: d32.Workspace, path: Path, data: bytes, what: str) -> Path:
    guarded, _identity = _write_owned_file(ws, path, data, what)
    return guarded


def _unlink_owned_required(
    ws: d32.Workspace, path: Path, identity: tuple[int, int] | None, what: str
) -> None:
    if not os.path.lexists(path):
        return
    if not _cleanup_owned_path(ws, path, identity, what):
        raise SafetyBoundaryError(f"{what} identity changed or removal failed")
    if os.path.lexists(path):
        raise SafetyBoundaryError(f"{what} removal incomplete")


def create_historical_backup(
    ws: d32.Workspace,
    source_path: Path | str,
    backup_name: str,
    preflight_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not SAFE_NAME_RE.fullmatch(backup_name):
        raise SafetyBoundaryError("backup name invalid")
    source = _guard_file(ws, source_path, "historical source", require_exists=True)
    if source.parent != ws.db_root or d32._present_sidecars(source):
        raise SafetyBoundaryError("historical source path or sidecar unsafe")
    preflight_info = preflight_info or preflight(ws, source)
    source_sha = cd.sha256_file(source)
    if source_sha != preflight_info.get("source_sha256"):
        raise SafetyBoundaryError("source changed before backup")
    backup_db = _ensure_absent(
        ws, ws.db_root / f"{backup_name}.sqlite3", "backup database"
    )
    meta_path = _ensure_absent(
        ws, ws.work_root / f"{backup_name}.json", "backup metadata"
    )
    stage_name = f"s-b-{backup_name}"[:40]
    if not SAFE_NAME_RE.fullmatch(stage_name):
        raise SafetyBoundaryError("backup staging name invalid")
    stage_db = ws.db_root / f"{stage_name}.sqlite3"
    stage_meta = ws.work_root / f"{stage_name}.json"
    stage_db_id: tuple[int, int] | None = None
    stage_meta_id: tuple[int, int] | None = None
    published_db_id: tuple[int, int] | None = None
    published_meta_id: tuple[int, int] | None = None
    try:
        stage_db, stage_db_id = _sqlite_backup_to_owned(
            ws, source, stage_db, "backup staging db"
        )
        if cd.sha256_file(source) != source_sha or d32._present_sidecars(source):
            raise SafetyBoundaryError("source changed during backup")
        if d32._present_sidecars(stage_db):
            raise BackupVerificationError("backup staging sidecar residue")
        inspected = _inspect_database(
            ws,
            stage_db,
            error_cls=BackupVerificationError,
            legacy_version=preflight_info["source_version"],
            start_version_for_fixture=preflight_info["source_version"],
        )
        if inspected["user_version"] != preflight_info["source_version"]:
            raise BackupVerificationError("backup version mismatch")
        if not inspected["integrity_ok"] or inspected["foreign_key_errors"]:
            raise BackupVerificationError("backup integrity check failed")
        runtime_mode = preflight_info["structure_mode"] == "runtime_indexes"
        structure = verify_structure_snapshot(
            inspected["snapshot"], preflight_info["source_version"], runtime_mode
        )
        reference_fp = expected_snapshot(
            preflight_info["source_version"], runtime_mode
        )["fingerprint"]
        if (
            not structure["ok"]
            or not structure["strict_fingerprint_match"]
            or inspected["snapshot"]["fingerprint"] != reference_fp
        ):
            raise BackupVerificationError("backup structure mismatch")
        if (
            not inspected["fixture_ok"]
            or inspected["legacy_snapshot_sha256"] != preflight_info["legacy_snapshot_sha256"]
            or inspected["fixture_facts"] != preflight_info["watermarks"]
            or inspected["snapshot"]["fingerprint"] != preflight_info["schema_fingerprint"]
        ):
            raise BackupVerificationError("backup data or watermark mismatch")
        meta = {
            "format": BACKUP_FORMAT,
            "format_version": 1,
            "synthetic_only": True,
            "workspace_id": ws.workspace_id,
            "nonce": ws.nonce,
            "source_version": preflight_info["source_version"],
            "structure_mode": preflight_info["structure_mode"],
            "database_file": f"{backup_name}.sqlite3",
            "size_bytes": os.lstat(stage_db).st_size,
            "sha256": cd.sha256_file(stage_db),
            "schema_fingerprint": inspected["snapshot"]["fingerprint"],
            "legacy_snapshot_sha256": inspected["legacy_snapshot_sha256"],
            "watermarks": inspected["fixture_facts"],
            "migration_manifest_sha256": _catalog().manifest_digest,
            "integrity_check": "ok",
            "foreign_key_check": "ok",
            "created_at": _utc_now(),
        }
        meta_bytes = (
            json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")
        stage_meta, stage_meta_id = _write_owned_file(
            ws, stage_meta, meta_bytes, "backup staging metadata"
        )
        # 两文件分别无覆盖发布；不声称跨文件或断电原子性；失败仅按身份清理本项目创建项。
        published_db_id = _publish_owned_file(ws, stage_db, backup_db, "backup database")
        published_meta_id = _publish_owned_file(ws, stage_meta, meta_path, "backup metadata")
        _unlink_owned_required(ws, stage_db, stage_db_id, "backup staging db cleanup")
        _unlink_owned_required(ws, stage_meta, stage_meta_id, "backup staging metadata cleanup")
        stage_db_id = None
        stage_meta_id = None
        _guard_existing_owned(ws, backup_db, published_db_id, "backup database", expected_nlink=1)
        _guard_existing_owned(ws, meta_path, published_meta_id, "backup metadata", expected_nlink=1)
        info = verify_historical_backup(
            ws,
            backup_name,
            expected_start_version=preflight_info["source_version"],
            expected_mode=preflight_info["structure_mode"],
            expected_source_info=preflight_info,
        )
        if cd.sha256_file(source) != source_sha or d32._present_sidecars(source):
            raise SafetyBoundaryError("source changed after backup verification")
        return info
    except BaseException as exc:
        for path, identity, label in (
            (stage_meta, stage_meta_id, "backup staging metadata cleanup"),
            (stage_db, stage_db_id, "backup staging db cleanup"),
            (meta_path, published_meta_id, "published metadata cleanup"),
            (backup_db, published_db_id, "published backup cleanup"),
        ):
            try:
                _cleanup_owned_path(ws, path, identity, label)
            except Exception:
                pass
        if isinstance(exc, (HistoricalMigrationError, KeyboardInterrupt, SystemExit)):
            raise
        raise BackupVerificationError("historical backup creation failed") from exc


def restore_historical_backup(
    ws: d32.Workspace,
    backup_name: str,
    restore_name: str,
    *,
    expected_start_version: int | None = None,
) -> dict[str, Any]:
    if not SAFE_NAME_RE.fullmatch(restore_name):
        raise SafetyBoundaryError("restore name invalid")
    backup = verify_historical_backup(
        ws, backup_name, expected_start_version=expected_start_version
    )
    restore_db = _ensure_absent(
        ws, ws.db_root / f"{restore_name}.sqlite3", "restore database"
    )
    stage_name = f"s-r-{restore_name}"[:40]
    if not SAFE_NAME_RE.fullmatch(stage_name):
        raise SafetyBoundaryError("restore staging name invalid")
    stage_db = ws.db_root / f"{stage_name}.sqlite3"
    stage_id: tuple[int, int] | None = None
    published_id: tuple[int, int] | None = None
    try:
        stage_db, stage_id = _sqlite_backup_to_owned(
            ws, backup["backup_path"], stage_db, "restore staging db"
        )
        if d32._present_sidecars(stage_db):
            raise SafetyBoundaryError("restore staging has sidecar residue")
        inspected = _inspect_database(
            ws,
            stage_db,
            error_cls=BackupVerificationError,
            legacy_version=backup["source_version"],
            start_version_for_fixture=backup["source_version"],
        )
        runtime_mode = backup["structure_mode"] == "runtime_indexes"
        structure = verify_structure_snapshot(
            inspected["snapshot"], backup["source_version"], runtime_mode
        )
        reference_fp = expected_snapshot(
            backup["source_version"], runtime_mode
        )["fingerprint"]
        if (
            inspected["user_version"] != backup["source_version"]
            or not inspected["integrity_ok"]
            or inspected["foreign_key_errors"]
            or not inspected["fixture_ok"]
            or inspected["legacy_snapshot_sha256"] != backup["legacy_snapshot_sha256"]
            or inspected["fixture_facts"] != backup["watermarks"]
            or not structure["ok"]
            or not structure["strict_fingerprint_match"]
            or inspected["snapshot"]["fingerprint"] != backup["schema_fingerprint"]
            or inspected["snapshot"]["fingerprint"] != reference_fp
        ):
            raise BackupVerificationError("restored old version verification failed")
        restored_sha = cd.sha256_file(stage_db)
        if cd.sha256_file(backup["backup_path"]) != backup["backup_sha256"]:
            raise SafetyBoundaryError("backup changed during restore")
        published_id = _publish_owned_file(ws, stage_db, restore_db, "restore database")
        _unlink_owned_required(ws, stage_db, stage_id, "restore staging cleanup")
        stage_id = None
        _guard_existing_owned(ws, restore_db, published_id, "restore database", expected_nlink=1)
        if (
            cd.sha256_file(backup["backup_path"]) != backup["backup_sha256"]
            or d32._present_sidecars(backup["backup_path"])
        ):
            raise SafetyBoundaryError("backup changed during restore publish")
        published = _inspect_database(
            ws,
            restore_db,
            error_cls=BackupVerificationError,
            legacy_version=backup["source_version"],
            start_version_for_fixture=backup["source_version"],
        )
        if (
            published["sha256"] != restored_sha
            or published["legacy_snapshot_sha256"] != backup["legacy_snapshot_sha256"]
            or published["fixture_facts"] != backup["watermarks"]
            or not published["fixture_ok"]
            or published["snapshot"]["fingerprint"] != reference_fp
        ):
            raise BackupVerificationError("published restore verification failed")
        _guard_existing_owned(ws, restore_db, published_id, "restore database", expected_nlink=1)
        return {
            "restore_name": restore_name,
            "restore_path": restore_db,
            "restore_version": backup["source_version"],
            "restore_sha256": restored_sha,
            "backup_name": backup_name,
            "backup_sha256": backup["backup_sha256"],
            "structure_mode": backup["structure_mode"],
            "schema_fingerprint": backup["schema_fingerprint"],
            "legacy_snapshot_sha256": backup["legacy_snapshot_sha256"],
            "watermarks": backup["watermarks"],
            "fixture_counts": inspected["fixture_counts"],
            "backup_metadata_sha256": backup["metadata_sha256"],
        }
    except BaseException as exc:
        for path, identity, label in (
            (stage_db, stage_id, "restore staging cleanup"),
            (restore_db, published_id, "restore cleanup"),
        ):
            try:
                _cleanup_owned_path(ws, path, identity, label)
            except Exception:
                pass
        if isinstance(exc, (HistoricalMigrationError, KeyboardInterrupt, SystemExit)):
            raise
        raise BackupVerificationError("historical restore failed") from exc


def _expected_contract(expected_info: Any) -> dict[str, Any]:
    if type(expected_info) is not dict:
        raise BackupVerificationError("expected evidence must be a dict")
    version = expected_info.get("start_version")
    if version is None:
        version = expected_info.get("source_version")
    if version is None:
        version = expected_info.get("restore_version")
    if type(version) is not int or version not in HISTORICAL_VERSIONS:
        raise BackupVerificationError("expected version invalid")
    mode = expected_info.get("structure_mode")
    if type(mode) is not str or mode not in ("pure", "runtime_indexes"):
        raise BackupVerificationError("expected structure mode invalid")
    legacy = expected_info.get("legacy_snapshot_sha256")
    if type(legacy) is not str or SHA256_RE.fullmatch(legacy) is None:
        raise BackupVerificationError("expected legacy snapshot evidence invalid")
    watermarks = expected_info.get("watermarks")
    if not _valid_watermarks(watermarks):
        raise BackupVerificationError("expected watermark evidence invalid")
    reference_fp = expected_snapshot(version, mode == "runtime_indexes")["fingerprint"]
    supplied_fp = expected_info.get("schema_fingerprint")
    if supplied_fp is not None:
        if (
            type(supplied_fp) is not str
            or SHA256_RE.fullmatch(supplied_fp) is None
            or supplied_fp != reference_fp
        ):
            raise BackupVerificationError("expected schema fingerprint evidence invalid")
    return {
        "version": version,
        "mode": mode,
        "legacy_snapshot_sha256": legacy,
        "watermarks": watermarks,
        "schema_fingerprint": reference_fp,
    }


def _resolve_base_sha(
    expected_info: Any,
    base: Path,
    expected_base_sha256: str | None,
) -> str:
    if expected_base_sha256 is not None:
        if (
            type(expected_base_sha256) is not str
            or SHA256_RE.fullmatch(expected_base_sha256) is None
        ):
            raise BackupVerificationError("base hash evidence invalid")
        return expected_base_sha256
    if type(expected_info) is not dict:
        raise BackupVerificationError("base hash evidence missing")
    base_abs = os.path.abspath(str(base))
    path_pairs = (
        ("source_path", "source_sha256"),
        ("backup_path", "backup_sha256"),
        ("restore_path", "restore_sha256"),
    )
    matched: list[str] = []
    hashes: list[str] = []
    for path_key, hash_key in path_pairs:
        raw_path = expected_info.get(path_key)
        raw_hash = expected_info.get(hash_key)
        if raw_path is not None and raw_hash is not None:
            if type(raw_hash) is not str or SHA256_RE.fullmatch(raw_hash) is None:
                raise BackupVerificationError("base hash evidence invalid")
            hashes.append(raw_hash)
            if os.path.abspath(str(raw_path)) == base_abs:
                matched.append(raw_hash)
        elif raw_hash is not None:
            if type(raw_hash) is not str or SHA256_RE.fullmatch(raw_hash) is None:
                raise BackupVerificationError("base hash evidence invalid")
            hashes.append(raw_hash)
    unique_matched = set(matched)
    if unique_matched:
        if len(unique_matched) != 1:
            raise BackupVerificationError("base hash evidence ambiguous")
        return unique_matched.pop()
    unique_hashes = set(hashes)
    if len(unique_hashes) == 1:
        return unique_hashes.pop()
    raise BackupVerificationError("base hash evidence missing or ambiguous")


def upgrade_isolated(
    ws: d32.Workspace,
    base_db_path: Path | str,
    target_name: str,
    *,
    expected_info: dict[str, Any],
    expected_base_sha256: str | None = None,
) -> dict[str, Any]:
    if not SAFE_NAME_RE.fullmatch(target_name):
        raise SafetyBoundaryError("target name invalid")
    base = _guard_file(ws, base_db_path, "upgrade base", require_exists=True)
    if base.parent != ws.db_root or d32._present_sidecars(base):
        raise SafetyBoundaryError("upgrade base path or sidecar unsafe")
    contract = _expected_contract(expected_info)
    start_version = contract["version"]
    mode = contract["mode"]
    bound_sha = _resolve_base_sha(expected_info, base, expected_base_sha256)
    before_base_sha = cd.sha256_file(base)
    if before_base_sha != bound_sha:
        raise BackupVerificationError("upgrade base hash evidence mismatch")
    base_inspected = _inspect_database(
        ws,
        base,
        error_cls=BackupVerificationError,
        legacy_version=start_version,
        start_version_for_fixture=start_version,
    )
    base_structure = verify_structure_snapshot(
        base_inspected["snapshot"], start_version, mode == "runtime_indexes"
    )
    if (
        base_inspected["user_version"] != start_version
        or not base_inspected["integrity_ok"]
        or base_inspected["foreign_key_errors"]
        or not base_inspected["fixture_ok"]
        or base_inspected["legacy_snapshot_sha256"] != contract["legacy_snapshot_sha256"]
        or base_inspected["fixture_facts"] != contract["watermarks"]
        or not base_structure["ok"]
        or not base_structure["strict_fingerprint_match"]
        or base_inspected["snapshot"]["fingerprint"] != contract["schema_fingerprint"]
    ):
        raise BackupVerificationError("upgrade base verification failed")
    target_db = _ensure_absent(
        ws, ws.db_root / f"{target_name}.sqlite3", "upgrade target"
    )
    stage_name = f"s-t-{target_name}"[:40]
    if not SAFE_NAME_RE.fullmatch(stage_name):
        raise SafetyBoundaryError("upgrade staging name invalid")
    stage_db = ws.db_root / f"{stage_name}.sqlite3"
    stage_id: tuple[int, int] | None = None
    published_id: tuple[int, int] | None = None
    try:
        stage_info = _copy_owned_file(ws, base, stage_db, "isolated upgrade staging")
        stage_db = stage_info["path"]
        stage_id = stage_info["identity"]
        if stage_info["sha256"] != bound_sha:
            raise BackupVerificationError("isolated upgrade copy hash mismatch")
        if cd.sha256_file(base) != bound_sha or d32._present_sidecars(base):
            raise SafetyBoundaryError("upgrade base changed during copy")
        conn = sqlite3.connect(str(stage_db), isolation_level=None)
        applied: list[int] = []
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=DELETE")
            if int(conn.execute("PRAGMA user_version").fetchone()[0]) != start_version:
                raise MigrationExecutionError("isolated copy starts at wrong version")
            catalog = _catalog()
            for step in catalog.steps[:TARGET_VERSION]:
                if step.number <= start_version:
                    continue
                md._apply_single_step(conn, step)
                applied.append(step.number)
                current = int(conn.execute("PRAGMA user_version").fetchone()[0])
                if current != step.number:
                    raise MigrationExecutionError("step user_version mismatch")
                step_snapshot = d32._snapshot_schema(conn)
                if not verify_structure_snapshot(
                    step_snapshot, current, mode == "runtime_indexes"
                )["ok"]:
                    raise MigrationExecutionError("step structure mismatch")
                if not verify_fixture_data(conn, start_version, current)["ok"]:
                    raise MigrationExecutionError("step fixture data mismatch")
            integrity_rows = [
                tuple(r) for r in conn.execute("PRAGMA integrity_check").fetchall()
            ]
            if integrity_rows != [("ok",)] or conn.execute("PRAGMA foreign_key_check").fetchall():
                raise MigrationExecutionError("upgraded database health check failed")
            legacy_final = md.legacy_snapshot_sha256(conn, start_version, catalog)
            if legacy_final != contract["legacy_snapshot_sha256"]:
                raise MigrationExecutionError("old rows changed during upgrade")
            if int(conn.execute("PRAGMA user_version").fetchone()[0]) != TARGET_VERSION:
                raise MigrationExecutionError("upgraded database target version mismatch")
        finally:
            conn.close()
        if d32._present_sidecars(stage_db):
            raise MigrationExecutionError("upgrade staging sidecar residue")
        final_inspected = _inspect_database(
            ws,
            stage_db,
            error_cls=MigrationExecutionError,
            legacy_version=start_version,
            start_version_for_fixture=start_version,
        )
        expected_class = (
            "runtime_a94_complete" if mode == "runtime_indexes" else "pure_sql_baseline"
        )
        final_structure = verify_structure_snapshot(
            final_inspected["snapshot"], TARGET_VERSION, mode == "runtime_indexes"
        )
        final_reference_fp = expected_snapshot(
            TARGET_VERSION, mode == "runtime_indexes"
        )["fingerprint"]
        audit = d32.audit_database_file(ws, stage_db, expected_version=25)
        if (
            final_inspected["user_version"] != 25
            or not final_inspected["integrity_ok"]
            or final_inspected["foreign_key_errors"]
            or not final_inspected["fixture_ok"]
            or final_inspected["legacy_snapshot_sha256"] != contract["legacy_snapshot_sha256"]
            or not final_structure["ok"]
            or not final_structure["strict_fingerprint_match"]
            or final_inspected["snapshot"]["fingerprint"] != final_reference_fp
            or not audit["ok"]
            or audit["classification"] != expected_class
            or not audit["business_checked"]
            or audit["business_ok"] is not True
            or audit["product_activation"] is not False
            or audit["in_place_upgrade"] is not False
        ):
            raise MigrationExecutionError("upgraded target verification failed")
        if cd.sha256_file(stage_db) != final_inspected["sha256"]:
            raise SafetyBoundaryError("upgrade staging changed during verification")
        published_id = _publish_owned_file(ws, stage_db, target_db, "upgrade target")
        _unlink_owned_required(ws, stage_db, stage_id, "upgrade staging cleanup")
        stage_id = None
        _guard_existing_owned(ws, target_db, published_id, "upgrade target", expected_nlink=1)
        if cd.sha256_file(base) != bound_sha or d32._present_sidecars(base):
            raise SafetyBoundaryError("upgrade base changed during publish")
        publish_sha = cd.sha256_file(target_db)
        target_audit = d32.audit_database_file(ws, target_db, expected_version=25)
        if not target_audit["ok"] or target_audit["classification"] != expected_class:
            raise MigrationExecutionError("published target verification failed")
        _guard_existing_owned(ws, target_db, published_id, "upgrade target", expected_nlink=1)
        return {
            "target_name": target_name,
            "target_path": target_db,
            "start_version": start_version,
            "target_version": TARGET_VERSION,
            "structure_mode": mode,
            "applied_steps": applied,
            "target_sha256": publish_sha,
            "schema_fingerprint": final_inspected["snapshot"]["fingerprint"],
            "legacy_snapshot_sha256": final_inspected["legacy_snapshot_sha256"],
            "watermarks": final_inspected["fixture_facts"],
            "fixture_counts": final_inspected["fixture_counts"],
            "structure_report": verify_structure_snapshot(
                final_inspected["snapshot"], TARGET_VERSION, mode == "runtime_indexes"
            ),
            "d32_audit": target_audit,
            "source_sha256": bound_sha,
            "base_sha256": bound_sha,
        }
    except BaseException as exc:
        for path, identity, label in (
            (stage_db, stage_id, "upgrade staging cleanup"),
            (target_db, published_id, "upgrade published cleanup"),
        ):
            try:
                _cleanup_owned_path(ws, path, identity, label)
            except Exception:
                pass
        if isinstance(exc, (HistoricalMigrationError, KeyboardInterrupt, SystemExit)):
            raise
        raise MigrationExecutionError("isolated upgrade failed") from exc


def _full_rows_digest_file(
    ws: d32.Workspace,
    path: Path,
    *,
    error_cls: type[HistoricalMigrationError] = MigrationExecutionError,
) -> str:
    target = _guard_file(ws, path, "data digest database", require_exists=True)
    if target.parent != ws.db_root or d32._present_sidecars(target):
        raise SafetyBoundaryError("data digest target path or sidecar unsafe")
    before = cd.sha256_file(target)
    try:
        conn = d32.open_controlled_connection(ws, target)
    except sqlite3.Error as exc:
        raise error_cls("database unreadable for digest") from exc
    try:
        try:
            digest = full_rows_digest(conn)
        except sqlite3.Error as exc:
            raise error_cls("row digest failed") from exc
    finally:
        conn.close()
    if cd.sha256_file(target) != before or d32._present_sidecars(target):
        raise SafetyBoundaryError("database changed during data digest")
    return digest


def initialize_runtime_indexes(
    ws: d32.Workspace,
    source_target_path: Path | str,
    target_name: str,
    *,
    expected_info: dict[str, Any],
) -> dict[str, Any]:
    """对已验证 v25 目标副本安全建模 A94 prepare_indexes 的静态初始化与幂等重跑。"""
    if not SAFE_NAME_RE.fullmatch(target_name):
        raise SafetyBoundaryError("initialized target name invalid")
    source = _guard_file(ws, source_target_path, "index init source", require_exists=True)
    if source.parent != ws.db_root or d32._present_sidecars(source):
        raise SafetyBoundaryError("index init source path or sidecar unsafe")
    contract = _expected_contract(expected_info)
    start_version = contract["version"]
    mode = contract["mode"]
    source_inspected = _inspect_database(
        ws,
        source,
        error_cls=MigrationExecutionError,
        legacy_version=start_version,
        start_version_for_fixture=start_version,
    )
    source_structure = verify_structure_snapshot(
        source_inspected["snapshot"], TARGET_VERSION, mode == "runtime_indexes"
    )
    source_ref_fp = expected_snapshot(
        TARGET_VERSION, mode == "runtime_indexes"
    )["fingerprint"]
    if (
        source_inspected["user_version"] != TARGET_VERSION
        or not source_inspected["integrity_ok"]
        or source_inspected["foreign_key_errors"]
        or not source_inspected["fixture_ok"]
        or source_inspected["legacy_snapshot_sha256"] != contract["legacy_snapshot_sha256"]
        or not source_structure["ok"]
        or not source_structure["strict_fingerprint_match"]
        or source_inspected["snapshot"]["fingerprint"] != source_ref_fp
    ):
        raise MigrationExecutionError("index init source verification failed")
    target_db = _ensure_absent(
        ws, ws.db_root / f"{target_name}.sqlite3", "initialized target"
    )
    stage_name = f"s-i-{target_name}"[:40]
    if not SAFE_NAME_RE.fullmatch(stage_name):
        raise SafetyBoundaryError("initialized target staging name invalid")
    stage_db = ws.db_root / f"{stage_name}.sqlite3"
    source_sha = cd.sha256_file(source)
    stage_id: tuple[int, int] | None = None
    published_id: tuple[int, int] | None = None
    try:
        stage_info = _copy_owned_file(ws, source, stage_db, "initialized target staging")
        stage_db = stage_info["path"]
        stage_id = stage_info["identity"]
        if stage_info["sha256"] != source_sha:
            raise SafetyBoundaryError("initialized staging source hash mismatch")
        before_rows = _full_rows_digest_file(ws, stage_db)
        manifest_defs = d32._manifest()["runtime_indexes"]
        conn = sqlite3.connect(str(stage_db), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute("BEGIN IMMEDIATE")
            for item in manifest_defs:
                conn.execute(item["create_sql"])
            conn.commit()
        except BaseException:
            try:
                conn.rollback()
            except sqlite3.Error:
                pass
            raise
        finally:
            conn.close()
        if d32._present_sidecars(stage_db):
            raise MigrationExecutionError("initialized target sidecar residue")
        first_sha = cd.sha256_file(stage_db)
        inspected = _inspect_database(
            ws,
            stage_db,
            error_cls=MigrationExecutionError,
            legacy_version=start_version,
            start_version_for_fixture=start_version,
        )
        structure = verify_structure_snapshot(inspected["snapshot"], TARGET_VERSION, True)
        runtime_ref_fp = expected_snapshot(TARGET_VERSION, True)["fingerprint"]
        d32_audit = d32.audit_database_file(ws, stage_db, expected_version=25)
        if (
            not inspected["integrity_ok"]
            or inspected["foreign_key_errors"]
            or not inspected["fixture_ok"]
            or inspected["legacy_snapshot_sha256"] != contract["legacy_snapshot_sha256"]
            or not structure["ok"]
            or not structure["strict_fingerprint_match"]
            or inspected["snapshot"]["fingerprint"] != runtime_ref_fp
            or not d32_audit["ok"]
            or d32_audit["classification"] != "runtime_a94_complete"
            or not d32_audit["business_checked"]
            or d32_audit["business_ok"] is not True
            or _full_rows_digest_file(ws, stage_db) != before_rows
        ):
            raise MigrationExecutionError("initialized target verification failed")
        published_id = _publish_owned_file(ws, stage_db, target_db, "initialized target")
        _unlink_owned_required(ws, stage_db, stage_id, "initialized staging cleanup")
        stage_id = None
        _guard_existing_owned(ws, target_db, published_id, "initialized target", expected_nlink=1)
        if cd.sha256_file(target_db) != first_sha:
            raise MigrationExecutionError("published initialized target hash mismatch")
        target_inspected = _inspect_database(
            ws,
            target_db,
            error_cls=MigrationExecutionError,
            legacy_version=start_version,
            start_version_for_fixture=start_version,
        )
        target_audit = d32.audit_database_file(ws, target_db, expected_version=25)
        if (
            target_inspected["snapshot"]["fingerprint"] != runtime_ref_fp
            or target_inspected["legacy_snapshot_sha256"] != contract["legacy_snapshot_sha256"]
            or not target_audit["ok"]
            or target_audit["classification"] != "runtime_a94_complete"
            or not target_audit["business_checked"]
            or target_audit["business_ok"] is not True
        ):
            raise MigrationExecutionError("published initialized target verification failed")
        # 幂等重跑：相同静态 IF NOT EXISTS 定义再次执行不应改变结构/数据/文件哈希
        _guard_existing_owned(ws, target_db, published_id, "initialized target", expected_nlink=1)
        conn = sqlite3.connect(str(target_db), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=DELETE")
            conn.execute("BEGIN IMMEDIATE")
            for item in manifest_defs:
                conn.execute(item["create_sql"])
            conn.commit()
        finally:
            conn.close()
        _guard_existing_owned(ws, target_db, published_id, "initialized target", expected_nlink=1)
        second_sha = cd.sha256_file(target_db)
        after_reinit = _inspect_database(
            ws,
            target_db,
            error_cls=MigrationExecutionError,
            legacy_version=start_version,
            start_version_for_fixture=start_version,
        )
        reinit_audit = d32.audit_database_file(ws, target_db, expected_version=25)
        reinit_structure = verify_structure_snapshot(
            after_reinit["snapshot"], TARGET_VERSION, True
        )
        idempotent = (
            second_sha == first_sha
            and after_reinit["snapshot"]["fingerprint"] == inspected["snapshot"]["fingerprint"]
            and after_reinit["legacy_snapshot_sha256"] == contract["legacy_snapshot_sha256"]
            and reinit_structure["ok"]
            and reinit_structure["strict_fingerprint_match"]
            and reinit_audit["ok"]
            and reinit_audit["classification"] == "runtime_a94_complete"
        )
        if not idempotent:
            raise MigrationExecutionError("runtime index initialization rerun not idempotent")
        if cd.sha256_file(source) != source_sha or d32._present_sidecars(source):
            raise SafetyBoundaryError("index init source changed")
        _guard_existing_owned(ws, target_db, published_id, "initialized target", expected_nlink=1)
        return {
            "target_name": target_name,
            "target_path": target_db,
            "start_version": start_version,
            "source_mode": mode,
            "initialized_sha256": first_sha,
            "reinitialized_sha256": second_sha,
            "idempotent": True,
            "schema_fingerprint": inspected["snapshot"]["fingerprint"],
            "strict_fingerprint": structure["strict_fingerprint_match"],
            "legacy_snapshot_sha256": inspected["legacy_snapshot_sha256"],
            "d32_audit": d32_audit,
            "reinit_audit": reinit_audit,
        }
    except BaseException as exc:
        for path, identity, label in (
            (stage_db, stage_id, "initialized staging cleanup"),
            (target_db, published_id, "initialized target cleanup"),
        ):
            try:
                _cleanup_owned_path(ws, path, identity, label)
            except Exception:
                pass
        if isinstance(exc, (HistoricalMigrationError, KeyboardInterrupt, SystemExit)):
            raise
        raise MigrationExecutionError("runtime index initialization failed") from exc


def _fault_step_case(
    ws: d32.Workspace,
    base_db_path: Path,
    *,
    expected_info: dict[str, Any],
    step_number: int,
    work_name: str,
    fault_kind: str,
    expected_base_sha256: str | None = None,
) -> dict[str, Any]:
    if not SAFE_NAME_RE.fullmatch(work_name):
        raise SafetyBoundaryError("fault work name invalid")
    if step_number not in range(21, 26):
        raise MigrationExecutionError("fault step invalid")
    contract = _expected_contract(expected_info)
    start_version = contract["version"]
    if step_number <= start_version:
        raise MigrationExecutionError("fault step not applicable")
    mode = contract["mode"]
    catalog = _catalog()
    step = catalog.steps[step_number - 1]
    base = _guard_file(ws, base_db_path, "fault base", require_exists=True)
    if base.parent != ws.db_root or d32._present_sidecars(base):
        raise SafetyBoundaryError("fault base path or sidecar unsafe")
    bound_sha = _resolve_base_sha(expected_info, base, expected_base_sha256)
    base_before = cd.sha256_file(base)
    if base_before != bound_sha:
        raise BackupVerificationError("fault base hash evidence mismatch")
    base_inspected = _inspect_database(
        ws,
        base,
        error_cls=BackupVerificationError,
        legacy_version=start_version,
        start_version_for_fixture=start_version,
    )
    base_structure = verify_structure_snapshot(
        base_inspected["snapshot"], start_version, mode == "runtime_indexes"
    )
    if (
        base_inspected["user_version"] != start_version
        or not base_inspected["integrity_ok"]
        or base_inspected["foreign_key_errors"]
        or not base_inspected["fixture_ok"]
        or base_inspected["legacy_snapshot_sha256"] != contract["legacy_snapshot_sha256"]
        or base_inspected["fixture_facts"] != contract["watermarks"]
        or not base_structure["ok"]
        or not base_structure["strict_fingerprint_match"]
        or base_inspected["snapshot"]["fingerprint"] != contract["schema_fingerprint"]
    ):
        raise MigrationExecutionError("fault base verification failed")
    work_db = ws.db_root / f"{work_name}.sqlite3"
    work_id: tuple[int, int] | None = None
    try:
        work_info = _copy_owned_file(ws, base, work_db, "fault work copy")
        work_db = work_info["path"]
        work_id = work_info["identity"]
        if work_info["sha256"] != bound_sha:
            raise MigrationExecutionError("fault work copy hash mismatch")
        if cd.sha256_file(base) != bound_sha or d32._present_sidecars(base):
            raise SafetyBoundaryError("fault base changed during copy")
        conn = sqlite3.connect(str(work_db), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA journal_mode=DELETE")
            for s in range(start_version + 1, step_number):
                md._apply_single_step(conn, catalog.steps[s - 1])
                if int(conn.execute("PRAGMA user_version").fetchone()[0]) != s:
                    raise MigrationExecutionError("fault prior step version mismatch")
                if not verify_structure_snapshot(
                    d32._snapshot_schema(conn), s, mode == "runtime_indexes"
                )["ok"] or not verify_fixture_data(conn, start_version, s)["ok"]:
                    raise MigrationExecutionError("fault prior step state mismatch")
            prior_committed = step_number - 1 - start_version
            before_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if before_version != step_number - 1:
                raise MigrationExecutionError("fault pre-state version mismatch")
            before_snapshot = d32._snapshot_schema(conn)
            before_fingerprint = before_snapshot["fingerprint"]
            before_legacy = md.legacy_snapshot_sha256(conn, step_number - 1, catalog)
            before_rows = full_rows_digest(conn)
            before_facts = watermark_facts(conn)
            before_in_tx = conn.in_transaction
            if fault_kind == "sql_failure":
                missing_table = f"synthetic_missing_upgrade_fixture_{step_number}"
                override = step.sql + f"\nSELECT * FROM {missing_table};"
                if not override.startswith(step.sql + "\n"):
                    raise MigrationExecutionError("fault sql override invalid")
                try:
                    md._apply_single_step(conn, step, sql_override=override)
                except md.MigrationExecutionError as exc:
                    cause = exc.__cause__
                    if (
                        not isinstance(cause, sqlite3.OperationalError)
                        or "no such table" not in str(cause)
                        or missing_table not in str(cause)
                    ):
                        raise MigrationExecutionError(
                            "unexpected sql fault exception"
                        ) from exc
                except Exception as exc:
                    raise MigrationExecutionError("unexpected fault exception") from exc
                else:
                    raise MigrationExecutionError(
                        "transactional sql failure was not injected"
                    )
            elif fault_kind in ("interrupt_after_sql", "interrupt_before_commit"):
                stage_name = (
                    "after_sql" if fault_kind == "interrupt_after_sql" else "before_commit"
                )
                fired: list[tuple[int, str]] = []
                def hook(number: int, stage: str) -> None:
                    if number == step_number and stage == stage_name:
                        fired.append((number, stage))
                        raise KeyboardInterrupt("synthetic interrupt")
                try:
                    md._apply_single_step(conn, step, step_hook=hook)
                except KeyboardInterrupt as exc:
                    if (
                        str(exc) != "synthetic interrupt"
                        or fired != [(step_number, stage_name)]
                    ):
                        raise MigrationExecutionError(
                            "unexpected interruption exception"
                        ) from exc
                except Exception as exc:
                    raise MigrationExecutionError("unexpected fault exception") from exc
                else:
                    raise MigrationExecutionError(
                        "transaction interruption was not injected"
                    )
            else:
                raise MigrationExecutionError("fault kind invalid")
            if conn.in_transaction:
                raise MigrationExecutionError("failed step left active transaction")
            if int(conn.execute("PRAGMA user_version").fetchone()[0]) != before_version:
                raise MigrationExecutionError("failed step changed user_version")
            after_snapshot = d32._snapshot_schema(conn)
            if (
                after_snapshot["fingerprint"] != before_fingerprint
                or after_snapshot["objects"] != before_snapshot["objects"]
                or full_rows_digest(conn) != before_rows
                or md.legacy_snapshot_sha256(conn, step_number - 1, catalog) != before_legacy
                or watermark_facts(conn) != before_facts
                or not verify_structure_snapshot(
                    after_snapshot, before_version, mode == "runtime_indexes"
                )["ok"]
                or not verify_fixture_data(conn, start_version, before_version)["ok"]
            ):
                raise MigrationExecutionError("failed step rollback state mismatch")
            if before_in_tx:
                raise MigrationExecutionError("pre-failure connection was already in transaction")
            for s in range(step_number, TARGET_VERSION + 1):
                md._apply_single_step(conn, catalog.steps[s - 1])
                if int(conn.execute("PRAGMA user_version").fetchone()[0]) != s:
                    raise MigrationExecutionError("retry step version mismatch")
                if not verify_structure_snapshot(
                    d32._snapshot_schema(conn), s, mode == "runtime_indexes"
                )["ok"] or not verify_fixture_data(conn, start_version, s)["ok"]:
                    raise MigrationExecutionError("retry step state mismatch")
            if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise MigrationExecutionError("retry integrity check failed")
            if conn.execute("PRAGMA foreign_key_check").fetchall():
                raise MigrationExecutionError("retry foreign key check failed")
            if md.legacy_snapshot_sha256(conn, start_version, catalog) != expected_info["legacy_snapshot_sha256"]:
                raise MigrationExecutionError("retry old row preservation failed")
        finally:
            if conn.in_transaction:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
            conn.close()
        if d32._present_sidecars(work_db):
            raise MigrationExecutionError("fault work sidecar residue")
        final_inspected = _inspect_database(
            ws,
            work_db,
            error_cls=MigrationExecutionError,
            legacy_version=start_version,
            start_version_for_fixture=start_version,
        )
        expected_class = (
            "runtime_a94_complete" if mode == "runtime_indexes" else "pure_sql_baseline"
        )
        audit = d32.audit_database_file(ws, work_db, expected_version=25)
        if (
            not final_inspected["integrity_ok"]
            or final_inspected["foreign_key_errors"]
            or not final_inspected["fixture_ok"]
            or not audit["ok"]
            or audit["classification"] != expected_class
            or not audit["business_checked"]
            or audit["business_ok"] is not True
        ):
            raise MigrationExecutionError("fault retry final verification failed")
        if (
            cd.sha256_file(base) != bound_sha
            or d32._present_sidecars(base)
            or final_inspected["legacy_snapshot_sha256"] != contract["legacy_snapshot_sha256"]
        ):
            raise MigrationExecutionError("fault base changed or old rows lost")
        result = {
            "fault_kind": fault_kind,
            "step_number": step_number,
            "start_version": start_version,
            "structure_mode": mode,
            "prior_committed_steps": prior_committed,
            "rolled_back": True,
            "retried_to_v25": True,
            "final_classification": audit["classification"],
        }
        if not _cleanup_owned_path(ws, work_db, work_id, "fault work cleanup"):
            raise MigrationExecutionError("fault work cleanup identity mismatch")
        if os.path.lexists(work_db) or d32._present_sidecars(work_db):
            raise MigrationExecutionError("fault work cleanup residue")
        return result
    except BaseException:
        try:
            _cleanup_owned_path(ws, work_db, work_id, "fault work failure cleanup")
        except Exception:
            pass
        raise


def _equivalence_check(
    ws: d32.Workspace,
    path_a: Path,
    path_b: Path,
    *,
    start_version: int,
    structure_mode: str,
) -> dict[str, Any]:
    info_a = _inspect_database(
        ws, path_a, error_cls=MigrationExecutionError,
        legacy_version=start_version, start_version_for_fixture=start_version,
    )
    info_b = _inspect_database(
        ws, path_b, error_cls=MigrationExecutionError,
        legacy_version=start_version, start_version_for_fixture=start_version,
    )
    rows_a = _full_rows_digest_file(ws, path_a)
    rows_b = _full_rows_digest_file(ws, path_b)
    audit_a = d32.audit_database_file(ws, path_a, expected_version=25)
    audit_b = d32.audit_database_file(ws, path_b, expected_version=25)
    expected_class = (
        "runtime_a94_complete" if structure_mode == "runtime_indexes" else "pure_sql_baseline"
    )
    ok = (
        info_a["user_version"] == info_b["user_version"] == 25
        and info_a["snapshot"]["fingerprint"] == info_b["snapshot"]["fingerprint"]
        and info_a["legacy_snapshot_sha256"] == info_b["legacy_snapshot_sha256"]
        and info_a["fixture_facts"] == info_b["fixture_facts"]
        and info_a["fixture_counts"] == info_b["fixture_counts"]
        and rows_a == rows_b
        and info_a["integrity_ok"] and info_b["integrity_ok"]
        and not info_a["foreign_key_errors"] and not info_b["foreign_key_errors"]
        and info_a["fixture_ok"] and info_b["fixture_ok"]
        and audit_a["ok"] and audit_b["ok"]
        and audit_a["classification"] == audit_b["classification"] == expected_class
        and audit_a["business_ok"] is True and audit_b["business_ok"] is True
    )
    if not ok:
        raise MigrationExecutionError("normal and restored upgrade equivalence failed")
    return {
        "equivalent": True,
        "schema_fingerprint": info_a["snapshot"]["fingerprint"],
        "legacy_snapshot_sha256": info_a["legacy_snapshot_sha256"],
        "rows_digest": rows_a,
        "classification": expected_class,
    }


def _hide_source_for_restore(
    ws: d32.Workspace, source_path: Path, hidden_name: str
) -> dict[str, Any]:
    """仅在本轮工作区把自建源硬链接移开（不覆盖迟到目标）并记录可恢复身份。"""
    if not SAFE_NAME_RE.fullmatch(hidden_name):
        raise SafetyBoundaryError("hidden source name invalid")
    source = _guard_file(ws, source_path, "historical source", require_exists=True)
    if source.parent != ws.db_root or d32._present_sidecars(source):
        raise SafetyBoundaryError("historical source path or sidecar unsafe")
    hidden = _ensure_absent(
        ws, ws.db_root / f"{hidden_name}.sqlite3", "hidden source target"
    )
    st = os.lstat(source)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise SafetyBoundaryError("historical source must be single-link regular file")
    source_id = (st.st_dev, st.st_ino)
    source_sha = cd.sha256_file(source)
    try:
        cd.publish_hardlink_no_overwrite(source, hidden)
    except FileExistsError as exc:
        raise SafetyBoundaryError("hidden source target already exists") from exc
    try:
        if _file_identity(hidden) != source_id or cd.sha256_file(hidden) != source_sha:
            raise SafetyBoundaryError("hidden source copy identity mismatch")
        if d32._present_sidecars(hidden):
            raise SafetyBoundaryError("hidden source sidecar appeared")
        if os.lstat(source).st_nlink != 2:
            raise SafetyBoundaryError("hidden source link count mismatch")
        os.unlink(source)
        cd.fsync_dir(ws.db_root)
        if os.path.lexists(source) or _file_identity(hidden) != source_id:
            raise SafetyBoundaryError("source could not be hidden safely")
        if cd.sha256_file(hidden) != source_sha or d32._present_sidecars(hidden):
            raise SafetyBoundaryError("hidden source changed")
        return {
            "source_path": source,
            "hidden_path": hidden,
            "identity": source_id,
            "sha256": source_sha,
        }
    except BaseException:
        # 若已建立本次硬链接且身份仍一致，恢复源或移除重复隐藏链接；不触碰迟到文件。
        try:
            if _file_identity(hidden) == source_id:
                if not os.path.lexists(source):
                    cd.publish_hardlink_no_overwrite(hidden, source)
                    if _file_identity(source) == source_id:
                        _cleanup_owned_path(ws, hidden, source_id, "hidden source rollback")
                elif _file_identity(source) == source_id:
                    _cleanup_owned_path(ws, hidden, source_id, "hidden source duplicate cleanup")
        except Exception:
            pass
        raise


def _restore_hidden_source(ws: d32.Workspace, token: dict[str, Any]) -> dict[str, Any]:
    source = Path(token["source_path"])
    hidden = Path(token["hidden_path"])
    identity = token["identity"]
    expected_sha = token["sha256"]
    hidden_guarded = _guard_file(ws, hidden, "hidden source", require_exists=True)
    if (
        hidden_guarded.parent != ws.db_root
        or _file_identity(hidden_guarded) != identity
        or os.lstat(hidden_guarded).st_nlink != 1
        or cd.sha256_file(hidden_guarded) != expected_sha
        or d32._present_sidecars(hidden_guarded)
    ):
        raise SafetyBoundaryError("hidden source identity changed before restore")
    if os.path.lexists(source):
        raise SafetyBoundaryError("source path appeared while hidden; refusing overwrite")
    if d32._present_sidecars(source):
        raise SafetyBoundaryError("source sidecar appeared while hidden")
    try:
        cd.publish_hardlink_no_overwrite(hidden_guarded, source)
    except FileExistsError as exc:
        raise SafetyBoundaryError("source path appeared while hidden") from exc
    published_id = _file_identity(source)
    if published_id != identity:
        _cleanup_owned_path(ws, source, identity, "restored source cleanup")
        raise SafetyBoundaryError("restored source identity mismatch")
    if d32._present_sidecars(source):
        _cleanup_owned_path(ws, source, identity, "restored source cleanup")
        raise SafetyBoundaryError("restored source sidecar appeared")
    _unlink_owned_required(ws, hidden, identity, "hidden source cleanup")
    cd.fsync_dir(ws.db_root)
    if (
        _file_identity(source) != identity
        or os.lstat(source).st_nlink != 1
        or cd.sha256_file(source) != expected_sha
        or d32._present_sidecars(source)
    ):
        raise SafetyBoundaryError("restored source verification failed")
    return {"source_path": source, "sha256": expected_sha, "recovered": True}


def _scenario_matrix(owned: list[Path]) -> dict[str, Any]:
    name = SCENARIO_NAMES[0]
    checks, summary = _new_scenario(name)
    ws = d32.Workspace.create()
    owned.append(ws.root)
    try:
        manifest = d32.load_reference_manifest()
        catalog = _catalog()
        if (
            manifest.get("format") == "u-aetheria.app-schema-reference-manifest-v1"
            and manifest.get("a94_store_version") == TARGET_VERSION
            and catalog.target_version == TARGET_VERSION
            and len(catalog.steps) == TARGET_VERSION
            and catalog.manifest_digest
        ):
            for version in HISTORICAL_VERSIONS:
                pure = d32.build_schema_reference(version)
                if pure["version"] != version or not pure["fingerprint"]:
                    raise HistoricalMigrationError("D32 reference version missing")
                rt_expected = expected_snapshot(version, True)
                if (
                    rt_expected["fingerprint"]
                    != expected_snapshot(version, True)["fingerprint"]
                ):
                    raise HistoricalMigrationError("runtime expected snapshot unstable")
            checks["reference_and_migration_catalog_verified"] = True
        for start in HISTORICAL_VERSIONS:
            source = create_historical_source(ws, start, "pure", f"src-v{start}-p")
            source_sha = cd.sha256_file(source)
            pf = preflight(ws, source)
            if (
                pf["source_version"] != start
                or pf["structure_mode"] != "pure"
                or pf["steps"] != list(range(start + 1, TARGET_VERSION + 1))
                or not pf["strict_fingerprint"]
                or not pf["integrity_ok"]
                or pf["foreign_key_errors"] != 0
                or pf["required_free_bytes"] <= pf["source_size"]
                or pf["source_sha256"] != source_sha
            ):
                raise HistoricalMigrationError("pure preflight verification failed")
            summary["preflights_passed"] += 1
            backup = create_historical_backup(ws, source, f"b-v{start}-p", pf)
            if (
                backup["source_version"] != start
                or backup["structure_mode"] != "pure"
                or backup["backup_sha256"] != cd.sha256_file(backup["backup_path"])
            ):
                raise HistoricalMigrationError("backup verification failed")
            summary["pure_backups_verified"] += 1
            # 正常路径从原始源的隔离副本升级；副本字节须与预检源哈希一致
            iso_info = _copy_owned_file(
                ws, source, ws.db_root / f"iso-v{start}-p.sqlite3", "isolated source copy"
            )
            if (
                iso_info["sha256"] != source_sha
                or cd.sha256_file(iso_info["path"]) != source_sha
                or cd.sha256_file(source) != source_sha
            ):
                raise HistoricalMigrationError("isolated source copy verification failed")
            summary["normal_source_isolated_copies_verified"] += 1
            expected_steps = list(range(start + 1, TARGET_VERSION + 1))
            normal = upgrade_isolated(
                ws,
                iso_info["path"],
                f"t-v{start}-p",
                expected_info=pf,
                expected_base_sha256=source_sha,
            )
            if (
                normal["applied_steps"] != expected_steps
                or normal["source_sha256"] != source_sha
                or normal["d32_audit"]["classification"] != "pure_sql_baseline"
                or normal["d32_audit"]["ok"] is not True
                or normal["d32_audit"]["business_ok"] is not True
            ):
                raise HistoricalMigrationError("normal pure upgrade verification failed")
            summary["normal_upgrades_verified"] += 1
            summary["steps_applied_total"] += len(normal["applied_steps"])
            # 模拟原始源不可用：受控硬链接移开且安全恢复，期间仅从已验备份独立恢复并升级
            hidden = _hide_source_for_restore(ws, source, f"hid-v{start}-p")
            try:
                if os.path.lexists(source):
                    raise SafetyBoundaryError("source still present while hidden")
                restored = restore_historical_backup(
                    ws, f"b-v{start}-p", f"r-v{start}-p"
                )
                if (
                    restored["restore_version"] != start
                    or restored["backup_sha256"] != backup["backup_sha256"]
                    or restored["restore_sha256"] != cd.sha256_file(restored["restore_path"])
                    or os.path.lexists(source)
                ):
                    raise HistoricalMigrationError("old restore verification failed")
                summary["old_restores_verified"] += 1
                restored_upgrade = upgrade_isolated(
                    ws,
                    restored["restore_path"],
                    f"t-v{start}-r",
                    expected_info=pf,
                    expected_base_sha256=restored["restore_sha256"],
                )
                if (
                    restored_upgrade["applied_steps"] != expected_steps
                    or os.path.lexists(source)
                ):
                    raise HistoricalMigrationError("restored upgrade steps mismatch")
                summary["restored_upgrades_verified"] += 1
                summary["source_unavailable_restores_verified"] += 1
                _equivalence_check(
                    ws,
                    normal["target_path"],
                    restored_upgrade["target_path"],
                    start_version=start,
                    structure_mode="pure",
                )
                summary["upgrade_equivalences_verified"] += 1
            finally:
                recovered = _restore_hidden_source(ws, hidden)
                if recovered["sha256"] != source_sha or cd.sha256_file(source) != source_sha:
                    raise SafetyBoundaryError("hidden source recovery mismatch")
                summary["hidden_source_restore_recoveries_verified"] += 1
            facts = normal["watermarks"]
            if (
                facts["tombstone_seq"] != 1
                or facts["revoked_grant_version"] != 3
                or facts["settings_version"] != 5
            ):
                raise HistoricalMigrationError("watermark preservation failed")
            summary["watermark_families_verified"] += 3
            expected_adaptive = 0 if start <= 23 else 1
            if facts["adaptive_pacing"] != expected_adaptive:
                raise HistoricalMigrationError("adaptive_pacing expectation failed")
            for table, intro in FEATURE_TABLES.items():
                expected_count = EXPECTED_FEATURE_COUNTS[table] if intro <= start else 0
                if normal["fixture_counts"].get(table) != expected_count:
                    raise HistoricalMigrationError("feature table initial/preserved count mismatch")
            init = initialize_runtime_indexes(
                ws, normal["target_path"], f"i-v{start}-p", expected_info=pf
            )
            if (
                not init["idempotent"]
                or init["d32_audit"]["classification"] != "runtime_a94_complete"
                or init["d32_audit"]["ok"] is not True
                or init["d32_audit"]["business_ok"] is not True
            ):
                raise HistoricalMigrationError("runtime initialization verification failed")
            summary["runtime_index_initializations_verified"] += 1
            summary["runtime_reinit_idempotent_verified"] += 1
            summary["d32_v25_audits_passed"] += 3
            if start == TARGET_VERSION:
                rerun = upgrade_isolated(
                    ws,
                    backup["backup_path"],
                    "t-v25-rerun",
                    expected_info=pf,
                    expected_base_sha256=backup["backup_sha256"],
                )
                if rerun["applied_steps"] != []:
                    raise HistoricalMigrationError("v25 rerun applied steps")
                _equivalence_check(
                    ws,
                    normal["target_path"],
                    rerun["target_path"],
                    start_version=start,
                    structure_mode="pure",
                )
                summary["v25_idempotent_reruns"] += 1
            if (
                cd.sha256_file(source) != source_sha
                or cd.sha256_file(backup["backup_path"]) != backup["backup_sha256"]
                or cd.sha256_file(restored["restore_path"]) != restored["restore_sha256"]
                or d32._present_sidecars(source)
                or d32._present_sidecars(backup["backup_path"])
                or d32._present_sidecars(restored["restore_path"])
            ):
                raise SafetyBoundaryError("protected source/backup/restore changed")
            summary["protected_hashes_verified"] += 3
            summary["start_versions_covered"] += 1
        checks["space_structure_and_integrity_preflights_passed"] = True
        checks["verified_old_backups_and_hashes"] = True
        checks["independent_restores_match_old_version_data"] = True
        checks["normal_and_restored_upgrades_equivalent"] = True
        checks["pure_sql_and_initialized_runtime_index_structure_verified"] = True
        checks["v25_rerun_idempotent_and_watermarks_preserved"] = True
        checks["cleanup_ok"] = True
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        ws.cleanup()
        if ws.root.exists():
            raise SafetyBoundaryError("owned workspace cleanup incomplete")


def _scenario_runtime_faults(owned: list[Path]) -> dict[str, Any]:
    name = SCENARIO_NAMES[1]
    checks, summary = _new_scenario(name)
    ws = d32.Workspace.create()
    owned.append(ws.root)
    try:
        catalog = _catalog()
        initial_manifest_digest = catalog.manifest_digest
        runtime_pf: dict[int, dict[str, Any]] = {}
        runtime_backup: dict[int, dict[str, Any]] = {}
        for start in HISTORICAL_VERSIONS:
            source = create_historical_source(ws, start, "runtime_indexes", f"src-v{start}-r")
            source_sha = cd.sha256_file(source)
            pf = preflight(ws, source)
            if (
                pf["source_version"] != start
                or pf["structure_mode"] != "runtime_indexes"
                or pf["steps"] != list(range(start + 1, TARGET_VERSION + 1))
                or not pf["strict_fingerprint"]
                or pf["source_sha256"] != source_sha
            ):
                raise HistoricalMigrationError("runtime preflight verification failed")
            runtime_pf[start] = pf
            summary["runtime_preflights_passed"] += 1
            backup_name = f"b-v{start}-r"
            backup = create_historical_backup(ws, source, backup_name, pf)
            runtime_backup[start] = backup
            if (
                backup["source_version"] != start
                or backup["structure_mode"] != "runtime_indexes"
                or backup["backup_sha256"] != cd.sha256_file(backup["backup_path"])
            ):
                raise HistoricalMigrationError("runtime backup verification failed")
            summary["runtime_backups_verified"] += 1
            iso_info = _copy_owned_file(
                ws, source, ws.db_root / f"iso-v{start}-r.sqlite3", "runtime isolated source copy"
            )
            if (
                iso_info["sha256"] != source_sha
                or cd.sha256_file(iso_info["path"]) != source_sha
                or cd.sha256_file(source) != source_sha
            ):
                raise HistoricalMigrationError("runtime isolated source copy verification failed")
            summary["runtime_normal_source_isolated_copies_verified"] += 1
            expected_steps = list(range(start + 1, TARGET_VERSION + 1))
            normal = upgrade_isolated(
                ws,
                iso_info["path"],
                f"t-v{start}-rt",
                expected_info=pf,
                expected_base_sha256=source_sha,
            )
            if (
                normal["applied_steps"] != expected_steps
                or normal["source_sha256"] != source_sha
                or normal["d32_audit"]["classification"] != "runtime_a94_complete"
                or normal["d32_audit"]["ok"] is not True
                or normal["d32_audit"]["business_ok"] is not True
                or not normal["structure_report"]["ok"]
                or not normal["structure_report"]["strict_fingerprint_match"]
            ):
                raise HistoricalMigrationError("runtime target verification failed")
            summary["runtime_upgrades_verified"] += 1
            summary["runtime_steps_applied_total"] += len(normal["applied_steps"])
            preserved = verify_structure_snapshot(
                _inspect_database(
                    ws,
                    normal["target_path"],
                    error_cls=MigrationExecutionError,
                    legacy_version=start,
                    start_version_for_fixture=start,
                )["snapshot"],
                TARGET_VERSION,
                True,
            )
            if (
                not preserved["ok"]
                or not preserved["strict_fingerprint_match"]
            ):
                raise HistoricalMigrationError("runtime index preservation check failed")
            summary["runtime_index_preservation_checks"] += 1
            hidden = _hide_source_for_restore(ws, source, f"hid-v{start}-r")
            try:
                if os.path.lexists(source):
                    raise SafetyBoundaryError("runtime source still present while hidden")
                restored = restore_historical_backup(ws, backup_name, f"r-v{start}-r")
                if (
                    restored["restore_version"] != start
                    or restored["structure_mode"] != "runtime_indexes"
                    or os.path.lexists(source)
                ):
                    raise HistoricalMigrationError("runtime old restore verification failed")
                summary["runtime_old_restores_verified"] += 1
                restored_upgrade = upgrade_isolated(
                    ws,
                    restored["restore_path"],
                    f"t-v{start}-rr",
                    expected_info=pf,
                    expected_base_sha256=restored["restore_sha256"],
                )
                if (
                    restored_upgrade["applied_steps"] != expected_steps
                    or os.path.lexists(source)
                ):
                    raise HistoricalMigrationError("runtime restored steps mismatch")
                summary["runtime_restored_upgrades_verified"] += 1
                summary["runtime_source_unavailable_restores_verified"] += 1
                _equivalence_check(
                    ws,
                    normal["target_path"],
                    restored_upgrade["target_path"],
                    start_version=start,
                    structure_mode="runtime_indexes",
                )
                summary["runtime_upgrade_equivalences_verified"] += 1
            finally:
                recovered = _restore_hidden_source(ws, hidden)
                if recovered["sha256"] != source_sha or cd.sha256_file(source) != source_sha:
                    raise SafetyBoundaryError("runtime hidden source recovery mismatch")
                summary["runtime_hidden_source_recoveries_verified"] += 1
            init = initialize_runtime_indexes(
                ws, normal["target_path"], f"i-v{start}-r", expected_info=pf
            )
            if (
                not init["idempotent"]
                or init["initialized_sha256"] != init["reinitialized_sha256"]
                or init["d32_audit"]["classification"] != "runtime_a94_complete"
                or init["d32_audit"]["ok"] is not True
                or init["d32_audit"]["business_ok"] is not True
            ):
                raise HistoricalMigrationError("runtime reinit verification failed")
            summary["runtime_reinit_idempotent_checks"] += 1
            if (
                cd.sha256_file(source) != source_sha
                or cd.sha256_file(backup["backup_path"]) != backup["backup_sha256"]
                or cd.sha256_file(restored["restore_path"]) != restored["restore_sha256"]
                or d32._present_sidecars(source)
                or d32._present_sidecars(backup["backup_path"])
            ):
                raise SafetyBoundaryError("runtime protected files changed")
            summary["source_backup_sql_unchanged_checks"] += 3
            summary["historical_runtime_versions_covered"] += 1
        # 为事务故障矩阵准备纯 SQL 旧备份（v20..v24）
        pure_pf: dict[int, dict[str, Any]] = {}
        pure_backup: dict[int, dict[str, Any]] = {}
        for start in (20, 21, 22, 23, 24):
            source = create_historical_source(ws, start, "pure", f"src-v{start}-p")
            source_sha = cd.sha256_file(source)
            pf = preflight(ws, source)
            backup = create_historical_backup(ws, source, f"b-v{start}-p", pf)
            pure_pf[start] = pf
            pure_backup[start] = backup
            if (
                cd.sha256_file(source) != source_sha
                or cd.sha256_file(backup["backup_path"]) != backup["backup_sha256"]
            ):
                raise SafetyBoundaryError("fault prerequisite backup changed")
            summary["source_backup_sql_unchanged_checks"] += 2
        # 021..025 每个适用起点、纯 SQL 与历史运行时索引副本均注入真实 SQL 失败
        for mode in ("pure", "runtime_indexes"):
            for start in (20, 21, 22, 23, 24):
                pf = pure_pf[start] if mode == "pure" else runtime_pf[start]
                backup_info = (
                    pure_backup[start] if mode == "pure" else runtime_backup[start]
                )
                base_path = backup_info["backup_path"]
                for step in range(start + 1, TARGET_VERSION + 1):
                    result = _fault_step_case(
                        ws,
                        base_path,
                        expected_info=pf,
                        step_number=step,
                        work_name=f"f-{mode[:1]}-v{start}-s{step}",
                        fault_kind="sql_failure",
                        expected_base_sha256=backup_info["backup_sha256"],
                    )
                    if not result["rolled_back"] or not result["retried_to_v25"]:
                        raise MigrationExecutionError("fault case result invalid")
                    summary["fault_injected_cases"] += 1
                    summary["fault_rollback_verified"] += 1
                    summary["fault_prior_committed_steps_verified"] += result[
                        "prior_committed_steps"
                    ]
                    summary["fault_retries_completed"] += 1
                    summary["source_backup_sql_unchanged_checks"] += 1
        # 中断：事务内 after_sql / before_commit 各覆盖，纯 SQL 与运行时索引副本
        interruption_specs = (
            ("pure", 20, 22, "interrupt_after_sql", "i-p-v20-s22"),
            ("pure", 24, 25, "interrupt_before_commit", "i-p-v24-s25"),
            ("runtime_indexes", 22, 24, "interrupt_after_sql", "i-r-v22-s24"),
        )
        for mode, start, step, kind, work_name in interruption_specs:
            pf = pure_pf[start] if mode == "pure" else runtime_pf[start]
            backup_info = (
                pure_backup[start] if mode == "pure" else runtime_backup[start]
            )
            result = _fault_step_case(
                ws,
                backup_info["backup_path"],
                expected_info=pf,
                step_number=step,
                work_name=work_name,
                fault_kind=kind,
                expected_base_sha256=backup_info["backup_sha256"],
            )
            if not result["rolled_back"] or not result["retried_to_v25"]:
                raise MigrationExecutionError("interruption result invalid")
            summary["interruption_cases"] += 1
            summary["interruption_rollback_verified"] += 1
            summary["interruption_retries_completed"] += 1
            summary["source_backup_sql_unchanged_checks"] += 1
        fresh_catalog = md.load_migration_catalog()
        if fresh_catalog.manifest_digest != initial_manifest_digest:
            raise HistoricalMigrationError("repository migration sql changed")
        summary["source_backup_sql_unchanged_checks"] += 1
        checks["historical_runtime_index_backup_restore_and_upgrade_preserved"] = True
        checks["historical_runtime_indexes_verified_and_reinit_idempotent"] = True
        checks["step_fault_matrix_rolled_back_to_prior_version_and_rows"] = True
        checks["fault_retries_complete_to_v25_and_d32_audit"] = True
        checks["interruptions_rollback_and_retry"] = True
        checks["source_backup_and_repo_sql_unchanged"] = True
        checks["cleanup_ok"] = True
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        ws.cleanup()
        if ws.root.exists():
            raise SafetyBoundaryError("owned workspace cleanup incomplete")


def _expect_reject(
    operation: Any,
    expected_errors: tuple[type[BaseException], ...],
    message: str,
) -> None:
    try:
        operation()
    except expected_errors:
        return
    raise HistoricalMigrationError(message)


def _scenario_rejections(owned: list[Path]) -> dict[str, Any]:
    name = SCENARIO_NAMES[2]
    checks, summary = _new_scenario(name)
    ws = d32.Workspace.create()
    owned.append(ws.root)
    sentinel_ws = d32.Workspace.create()
    try:
        sentinel_file = d32._create_json_sentinel(
            sentinel_ws, "sentinel.json", {"synthetic": True, "keep": True}
        )
        sentinel_sha = cd.sha256_file(sentinel_file)
        src20 = create_historical_source(ws, 20, "pure", "src-v20-p")
        src24 = create_historical_source(ws, 24, "pure", "src-v24-p")
        src25 = create_historical_source(ws, 25, "pure", "src-v25-p")
        base_hashes = {
            src20.name: cd.sha256_file(src20),
            src24.name: cd.sha256_file(src24),
            src25.name: cd.sha256_file(src25),
        }
        # 1) 未来/不支持/伪造 user_version
        version_cases = (
            (src25, "neg-future", 26, UnsupportedVersionError),
            (src20, "neg-old", 19, UnsupportedVersionError),
            (src24, "neg-forged25", 25, StructureMismatchError),
            (src20, "neg-forged21", 21, StructureMismatchError),
        )
        for source, variant_name, forged, err in version_cases:
            before = cd.sha256_file(source)
            target = d32._mutate_database(
                ws, source, variant_name, [], user_version=forged
            )
            _expect_reject(lambda p=target: preflight(ws, p), (err,), "version forgery accepted")
            if cd.sha256_file(source) != before or cd.sha256_file(target) == before:
                raise SafetyBoundaryError("version negative source changed")
            summary["negative_version_variants"] += 1
            summary["protected_hash_checks"] += 1
        # 2) 同名错误索引、部分索引、未知附加对象
        defs = {
            item["name"]: item["create_sql"]
            for item in d32._manifest()["runtime_indexes"]
        }
        role_sql = defs["history_search_role"]
        chat_sql = defs["history_search_chat"]
        wrong_role = {
            "neg-wpred": (
                "CREATE INDEX history_search_role ON experience_sources"
                "(owner_id,character_id,history_seq) WHERE message_id IS NULL",
                chat_sql,
            ),
            "neg-wcols": (
                "CREATE INDEX history_search_role ON experience_sources"
                "(owner_id,character_id,message_id,history_seq) "
                "WHERE message_id IS NOT NULL",
                chat_sql,
            ),
            "neg-wuniq": (
                "CREATE UNIQUE INDEX history_search_role ON experience_sources"
                "(owner_id,character_id,history_seq) WHERE message_id IS NOT NULL",
                chat_sql,
            ),
            "neg-wtable": (
                "CREATE INDEX history_search_role ON conversations"
                "(owner_id,character_id,id) WHERE id IS NOT NULL",
                chat_sql,
            ),
            "neg-partial": (role_sql,),
            "neg-extra-idx": (
                role_sql, chat_sql,
                "CREATE INDEX extra_unknown_idx ON operations(id)",
            ),
            "neg-extra-trg": (
                role_sql, chat_sql,
                "CREATE TRIGGER extra_unknown_trg AFTER INSERT ON operations "
                "BEGIN SELECT 1; END",
            ),
            "neg-extra-tbl": (
                role_sql, chat_sql,
                "CREATE TABLE extra_unknown_table(id TEXT PRIMARY KEY)",
            ),
            "neg-extra-col": (
                role_sql, chat_sql,
                "ALTER TABLE operations ADD COLUMN extra_unknown_col TEXT",
            ),
        }
        for variant_name, statements in wrong_role.items():
            source_sha = cd.sha256_file(src24)
            target = d32._mutate_database(
                ws, src24, variant_name, [(s, ()) for s in statements]
            )
            _expect_reject(
                lambda p=target: preflight(ws, p),
                (StructureMismatchError, PreflightError),
                "tampered runtime/extra object accepted",
            )
            if cd.sha256_file(src24) != source_sha:
                raise SafetyBoundaryError("structure negative base changed")
            summary["negative_structure_variants"] += 1
            summary["protected_hash_checks"] += 1
        # 3) 完整性/外键/旧行水位预检拒绝
        fk_bad = d32._mutate_database(
            ws,
            src24,
            "neg-fk",
            [(
                "INSERT INTO conversation_history(seq,operation,entry_key,kind,source,"
                "native_session,native_id,native_seq,content,state) VALUES"
                "(999,'missing-op','k','user','core','s','id',9,'x',NULL)",
                (),
            )],
            foreign_keys=False,
        )
        source_sha = cd.sha256_file(src24)
        _expect_reject(
            lambda: preflight(ws, fk_bad), (PreflightError,), "foreign key negative accepted"
        )
        summary["preflight_health_variants"] += 1
        summary["protected_hash_checks"] += 1
        corrupt_src = d32._copy_database(ws, src24, "neg-corrupt-src")
        data = bytearray(corrupt_src.read_bytes())
        data[4096] ^= 0xFF
        corrupt_src.write_bytes(bytes(data))
        _expect_reject(
            lambda: preflight(ws, corrupt_src),
            (PreflightError, HistoricalMigrationError),
            "corrupt source accepted",
        )
        summary["preflight_health_variants"] += 1
        summary["protected_hash_checks"] += 1
        tap = d32._mutate_database(
            ws,
            src24,
            "neg-tamper-water",
            [("UPDATE perception_grants SET version=2", ())],
        )
        _expect_reject(
            lambda: preflight(ws, tap), (PreflightError,), "source watermark regression accepted"
        )
        if cd.sha256_file(src24) != source_sha:
            raise SafetyBoundaryError("preflight health base changed")
        summary["preflight_health_variants"] += 1
        summary["protected_hash_checks"] += 1
        # 4) 空间预检失败
        _expect_reject(
            lambda: preflight(ws, src24, free_bytes_fn=lambda _root: 1),
            (DiskSpaceError,),
            "insufficient space accepted",
        )
        summary["space_preflight_failures"] += 1
        summary["protected_hash_checks"] += 1
        # 5) 独立备份损坏/哈希/水位回退/侧车拒绝
        src22 = create_historical_source(ws, 22, "pure", "src-v22-p")
        pf22 = preflight(ws, src22)
        valid_backup = create_historical_backup(ws, src22, "b-clean", pf22)
        valid_meta = copy.deepcopy(valid_backup["metadata"])
        valid_db_path = valid_backup["backup_path"]

        def write_backup_variant(
            variant_name: str,
            *,
            db_transform: Any = None,
            meta_transform: Any = None,
            db_mutate: Any = None,
            sidecar: bool = False,
        ) -> str:
            db_path = _ensure_absent(ws, ws.db_root / f"{variant_name}.sqlite3", "variant backup")
            _copy_own_bytes(ws, valid_db_path, db_path, "variant backup copy")
            meta = copy.deepcopy(valid_meta)
            meta["database_file"] = f"{variant_name}.sqlite3"
            if db_mutate is not None:
                conn = sqlite3.connect(str(db_path), isolation_level=None)
                try:
                    conn.execute("PRAGMA foreign_keys=ON")
                    db_mutate(conn)
                finally:
                    conn.close()
                conn = cd.connect_readonly(db_path)
                try:
                    meta["size_bytes"] = os.lstat(db_path).st_size
                    meta["sha256"] = cd.sha256_file(db_path)
                    meta["legacy_snapshot_sha256"] = md.legacy_snapshot_sha256(
                        conn, 22, _catalog()
                    )
                    meta["watermarks"] = watermark_facts(conn)
                finally:
                    conn.close()
            if db_transform is not None:
                data = bytearray(db_path.read_bytes())
                db_transform(data)
                db_path.write_bytes(bytes(data))
            if meta_transform is not None:
                meta_transform(meta)
            meta_path = ws.work_root / f"{variant_name}.json"
            _write_exclusive_file(
                ws,
                meta_path,
                (json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"),
                "variant metadata",
            )
            if sidecar:
                side_link = Path(str(db_path) + "-wal")
                if os.path.lexists(side_link):
                    raise SafetyBoundaryError("variant sidecar exists")
                os.symlink("missing-sidecar.sqlite3-wal", side_link)
            return variant_name

        def flip_bytes(data: bytearray) -> None:
            data[4096] ^= 0xAA

        corrupt_names = [
            write_backup_variant("cb-byte", db_transform=flip_bytes),
            write_backup_variant(
                "cb-hash",
                meta_transform=lambda m: m.__setitem__("sha256", "0" * 64),
            ),
            write_backup_variant(
                "cb-water",
                meta_transform=lambda m: m["watermarks"].__setitem__(
                    "revoked_grant_version", 2
                ),
            ),
            write_backup_variant(
                "cb-dbwater",
                db_mutate=lambda conn: conn.execute(
                    "UPDATE perception_grants SET version=2"
                ),
            ),
            write_backup_variant("cb-side", sidecar=True),
        ]
        for variant_name in corrupt_names:
            _expect_reject(
                lambda n=variant_name: verify_historical_backup(ws, n),
                (BackupVerificationError, HistoricalMigrationError),
                "corrupted backup variant accepted",
            )
            summary["corrupted_backup_variants"] += 1
        # 损坏备份不得被独立恢复（不生成恢复目标）
        _expect_reject(
            lambda: restore_historical_backup(ws, "cb-dbwater", "r-bad"),
            (BackupVerificationError, HistoricalMigrationError),
            "corrupted backup restored",
        )
        if os.path.lexists(ws.db_root / "r-bad.sqlite3"):
            raise SafetyBoundaryError("corrupt restore left target")
        summary["protected_hash_checks"] += 1
        # 6) 覆盖/链接/侧车/既有结果/无归属工作区保护
        def unlink_own_test_path(path: Path) -> None:
            if path.parent not in (ws.db_root, ws.work_root):
                raise SafetyBoundaryError("test path outside workspace")
            if os.path.lexists(path):
                os.unlink(path)

        before22 = cd.sha256_file(src22)
        link_path = ws.db_root / "neg-link.sqlite3"
        os.symlink(src22, link_path)
        _expect_reject(
            lambda: preflight(ws, link_path), (SafetyBoundaryError,), "symlink source accepted"
        )
        if cd.sha256_file(src22) != before22:
            raise SafetyBoundaryError("symlink test changed source")
        unlink_own_test_path(link_path)
        summary["overwrite_link_sidecar_refusals"] += 1
        summary["protected_hash_checks"] += 1
        hard_path = ws.db_root / "neg-hard.sqlite3"
        os.link(src22, hard_path)
        try:
            _expect_reject(
                lambda: preflight(ws, hard_path),
                (SafetyBoundaryError,),
                "hardlink source accepted",
            )
        finally:
            unlink_own_test_path(hard_path)
        if cd.sha256_file(src22) != before22:
            raise SafetyBoundaryError("hardlink test changed source")
        summary["overwrite_link_sidecar_refusals"] += 1
        summary["protected_hash_checks"] += 1
        side_src = _copy_own_bytes(ws, src22, ws.db_root / "neg-side.sqlite3", "sidecar source")
        side_path = ws.db_root / "neg-side.sqlite3-wal"
        os.symlink("missing-wal.sqlite3", side_path)
        _expect_reject(
            lambda: preflight(ws, ws.db_root / "neg-side.sqlite3"),
            (SafetyBoundaryError,),
            "source sidecar accepted",
        )
        unlink_own_test_path(side_path)
        _remove_own_file(ws, ws.db_root / "neg-side.sqlite3", "sidecar source cleanup")
        if cd.sha256_file(src22) != before22:
            raise SafetyBoundaryError("sidecar test changed source")
        summary["overwrite_link_sidecar_refusals"] += 1
        summary["protected_hash_checks"] += 1
        # backup DB/metadata 已存在
        existing_backup = d32._write_synthetic_bytes(ws, "b-exist.sqlite3", b"existing-backup")
        existing_backup_sha = cd.sha256_file(existing_backup)
        _expect_reject(
            lambda: create_historical_backup(ws, src22, "b-exist", pf22),
            (SafetyBoundaryError,),
            "existing backup db overwritten",
        )
        if (
            cd.sha256_file(existing_backup) != existing_backup_sha
            or cd.sha256_file(src22) != before22
        ):
            raise SafetyBoundaryError("existing backup refusal changed protected file")
        summary["overwrite_link_sidecar_refusals"] += 1
        summary["protected_hash_checks"] += 2
        existing_meta_path = ws.work_root / "b-existm.json"
        _write_exclusive_file(ws, existing_meta_path, b'{"keep":true}\n', "existing metadata")
        existing_meta_sha = cd.sha256_file(existing_meta_path)
        _expect_reject(
            lambda: create_historical_backup(ws, src22, "b-existm", pf22),
            (SafetyBoundaryError,),
            "existing backup metadata overwritten",
        )
        if (
            cd.sha256_file(existing_meta_path) != existing_meta_sha
            or cd.sha256_file(src22) != before22
        ):
            raise SafetyBoundaryError("existing metadata refusal changed protected file")
        summary["overwrite_link_sidecar_refusals"] += 1
        summary["protected_hash_checks"] += 2
        # restore/target 已存在
        existing_restore = d32._write_synthetic_bytes(ws, "r-exist.sqlite3", b"existing-restore")
        existing_restore_sha = cd.sha256_file(existing_restore)
        backup_clean_sha = cd.sha256_file(valid_db_path)
        _expect_reject(
            lambda: restore_historical_backup(ws, "b-clean", "r-exist"),
            (SafetyBoundaryError,),
            "existing restore target overwritten",
        )
        if (
            cd.sha256_file(existing_restore) != existing_restore_sha
            or cd.sha256_file(valid_db_path) != backup_clean_sha
        ):
            raise SafetyBoundaryError("restore refusal changed protected file")
        summary["overwrite_link_sidecar_refusals"] += 1
        summary["protected_hash_checks"] += 2
        existing_target = d32._write_synthetic_bytes(ws, "t-exist.sqlite3", b"existing-target")
        existing_target_sha = cd.sha256_file(existing_target)
        _expect_reject(
            lambda: upgrade_isolated(
                ws, valid_db_path, "t-exist", expected_info=pf22,
                expected_base_sha256=valid_backup["backup_sha256"],
            ),
            (SafetyBoundaryError,),
            "existing upgrade target overwritten",
        )
        if (
            cd.sha256_file(existing_target) != existing_target_sha
            or cd.sha256_file(valid_db_path) != backup_clean_sha
        ):
            raise SafetyBoundaryError("upgrade refusal changed protected file")
        summary["overwrite_link_sidecar_refusals"] += 1
        summary["protected_hash_checks"] += 2
        # 无归属工作区路径不应被本次工作区打开/备份
        outside = d32._write_synthetic_bytes(sentinel_ws, "outside.sqlite3", b"outside-sentinel")
        outside_sha = cd.sha256_file(outside)
        _expect_reject(
            lambda: preflight(ws, outside), (SafetyBoundaryError,), "outside workspace accepted"
        )
        if cd.sha256_file(outside) != outside_sha:
            raise SafetyBoundaryError("outside workspace sentinel changed")
        summary["overwrite_link_sidecar_refusals"] += 1
        summary["protected_hash_checks"] += 1
        # 备份目标侧车拒绝
        backup_side = ws.db_root / "b-side.sqlite3-wal"
        os.symlink("missing-backup-wal.sqlite3", backup_side)
        _expect_reject(
            lambda: create_historical_backup(ws, src22, "b-side", pf22),
            (SafetyBoundaryError,),
            "backup destination sidecar accepted",
        )
        unlink_own_test_path(backup_side)
        if cd.sha256_file(src22) != before22:
            raise SafetyBoundaryError("backup sidecar refusal changed source")
        summary["overwrite_link_sidecar_refusals"] += 1
        summary["protected_hash_checks"] += 1
        # 来源与既有结果哈希仍未变化
        for path in (src20, src24, src25):
            if cd.sha256_file(path) != base_hashes[path.name]:
                raise SafetyBoundaryError("negative source base changed")
            summary["protected_hash_checks"] += 1
        if cd.sha256_file(sentinel_file) != sentinel_sha or not sentinel_ws.root.is_dir():
            raise SafetyBoundaryError("unrelated sentinel workspace not preserved")
        summary["sentinel_workspace_preserved_checks"] += 1
        # 7) 无暂存/侧车/锁残留（先检查，再由 finally 清理自有工作区）
        db_entries = sorted(p.name for p in ws.db_root.iterdir())
        work_entries = sorted(p.name for p in ws.work_root.iterdir())
        if any(
            name.startswith(("s-", "f-", "stage-", "."))
            for name in db_entries + work_entries
        ):
            raise HistoricalMigrationError("staging residue remained after refusals")
        summary["staging_sidecar_lock_checks"] += 1
        for path in (src20, src22, src24, src25, valid_db_path):
            if d32._present_sidecars(path):
                raise HistoricalMigrationError("sidecar residue remained on published db")
        summary["staging_sidecar_lock_checks"] += 1
        # 既有负例侧车和变异文件属于测试夹具；验证无 staging 锁后随自有工作区清理
        checks["future_unsupported_forged_version_rejections"] = True
        checks["wrong_same_name_partial_extra_objects_rejected_before_backup"] = True
        checks["integrity_foreign_key_watermark_and_space_preflight_rejections"] = True
        checks["corrupted_backup_and_watermark_regression_rejections"] = True
        checks["overwrite_link_sidecar_existing_result_and_sentinel_protection"] = True
        checks["no_staging_sidecar_or_lock_residue"] = True
        checks["cleanup_ok"] = True
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        try:
            sentinel_ws.cleanup()
        finally:
            ws.cleanup()
            if ws.root.exists() or sentinel_ws.root.exists():
                raise SafetyBoundaryError("owned test workspace cleanup incomplete")


EXPECTED_SCENARIO_SUMMARIES: dict[str, dict[str, int]] = {
    SCENARIO_NAMES[0]: {
        "start_versions_covered": 6,
        "preflights_passed": 6,
        "pure_backups_verified": 6,
        "normal_source_isolated_copies_verified": 6,
        "old_restores_verified": 6,
        "source_unavailable_restores_verified": 6,
        "hidden_source_restore_recoveries_verified": 6,
        "normal_upgrades_verified": 6,
        "restored_upgrades_verified": 6,
        "upgrade_equivalences_verified": 6,
        "steps_applied_total": 15,
        "runtime_index_initializations_verified": 6,
        "runtime_reinit_idempotent_verified": 6,
        "d32_v25_audits_passed": 18,
        "v25_idempotent_reruns": 1,
        "watermark_families_verified": 18,
        "protected_hashes_verified": 18,
    },
    SCENARIO_NAMES[1]: {
        "historical_runtime_versions_covered": 6,
        "runtime_preflights_passed": 6,
        "runtime_backups_verified": 6,
        "runtime_normal_source_isolated_copies_verified": 6,
        "runtime_old_restores_verified": 6,
        "runtime_source_unavailable_restores_verified": 6,
        "runtime_hidden_source_recoveries_verified": 6,
        "runtime_upgrades_verified": 6,
        "runtime_restored_upgrades_verified": 6,
        "runtime_upgrade_equivalences_verified": 6,
        "runtime_steps_applied_total": 15,
        "runtime_index_preservation_checks": 6,
        "runtime_reinit_idempotent_checks": 6,
        "fault_injected_cases": 30,
        "fault_rollback_verified": 30,
        "fault_prior_committed_steps_verified": 40,
        "fault_retries_completed": 30,
        "interruption_cases": 3,
        "interruption_rollback_verified": 3,
        "interruption_retries_completed": 3,
        "source_backup_sql_unchanged_checks": 62,
    },
    SCENARIO_NAMES[2]: {
        "negative_version_variants": 4,
        "negative_structure_variants": 9,
        "preflight_health_variants": 3,
        "space_preflight_failures": 1,
        "corrupted_backup_variants": 5,
        "overwrite_link_sidecar_refusals": 9,
        "protected_hash_checks": 34,
        "sentinel_workspace_preserved_checks": 1,
        "staging_sidecar_lock_checks": 2,
    },
}


def _summary_success_valid(name: str, summary: dict[str, int]) -> bool:
    return summary == EXPECTED_SCENARIO_SUMMARIES.get(name)


def _scenario_failure(name: str) -> dict[str, Any]:
    checks = {key: False for key in SCENARIO_CHECKS[name]}
    summary = {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]}
    return {"passed": False, "checks": checks, "summary": summary}


def validate_historical_migration_report(report: Any) -> None:
    keys = {
        "format", "format_version", "synthetic_only", "test_only", "status",
        "scenarios", "redaction_policy", "cleanup", "duration_ms", "limits",
    }
    if type(report) is not dict or set(report) != keys:
        raise HistoricalMigrationError("report fields invalid")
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
        raise HistoricalMigrationError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise HistoricalMigrationError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise HistoricalMigrationError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise HistoricalMigrationError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise HistoricalMigrationError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise HistoricalMigrationError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if d32._is_nonneg_int(summary[key]) is not True:
                raise HistoricalMigrationError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise HistoricalMigrationError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise HistoricalMigrationError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise HistoricalMigrationError("report cleanup invalid")
    if report["status"] != (
        "ok" if all_passed and cleanup["workspace_removed"] else "failed"
    ):
        raise HistoricalMigrationError("report status mismatch")
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    raw_tokens = (
        "owner-alpha", "character-alpha", "owner-", "char-", "conv-", "mem-",
        "evt-", "op-", "secret-", "aetheria_m0", "history_search_", "SELECT ",
        "CREATE ", "sqlite", "synthetic-not", "synthetic-sentinel", "plan-hist",
        "req-cont-1", "att-cont-1", "src-v", "backup-", "\\",
    )
    if (
        "/" in serialized or "\\" in serialized or "\x00" in serialized
        or any(ord(ch) < 32 for ch in serialized)
        or any(token in serialized for token in raw_tokens)
    ):
        raise HistoricalMigrationError("report contains raw content or path")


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


def run_historical_migration_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        (SCENARIO_NAMES[0], _scenario_matrix),
        (SCENARIO_NAMES[1], _scenario_runtime_faults),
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
    validate_historical_migration_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_historical_migration_drill.py",
        prune=lambda: cd.prune_runtime_root(d32.RUNTIME_DIR),
    )


class _SanitizedArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliUsageError("invalid arguments")


def build_parser() -> argparse.ArgumentParser:
    parser = _SanitizedArgumentParser(
        allow_abbrev=False,
        description=(
            "D33 历史非空合成资料 v20..v25 升级、回滚与独立恢复演练；"
            "仅本地自建合成工作区，无外部路径或任意命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D33 历史迁移 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D33 专项单元测试"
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
                "test_historical_migration_drill.py",
                prune=lambda: cd.prune_runtime_root(d32.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_historical_migration_drill()
    except Exception:
        report = _failure_report()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
