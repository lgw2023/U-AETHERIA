#!/usr/bin/env python3
"""D27 权威事件与快照一致性审计演练（仅本地合成夹具）。

在 D25 真实 fetch_snapshot 的单一读事务内，校验当前实例/范围/水位、
保留事件连续性与规范 payload 摘要、历史身份账本首见序号/类型/摘要关系、
实体最终状态与 tombstone；无裁剪时从真实事件独立推导预期，清理后的历史
由事务内持久化校验点摘要证明（不保留已清理原文）。源损坏时稳定拒绝签发，
无写入、无游标推进；不覆盖整库协同改写，不自动修复。仅合成小表。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import idempotent_write_drill as d22  # noqa: E402
import pagination_recovery_drill as d25  # noqa: E402

REPORT_FORMAT = "u-aetheria.snapshot-audit-report-v1"
REPORT_VERSION = 1
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
SCENARIO_NAMES = (
    "cleanup_checkpoint_and_corruption_detection",
    "bounded_evidence_scope_and_instance_isolation",
    "failure_rollback_recovery_and_cleanup_boundaries",
)
SCENARIO_CHECKS = {
    "cleanup_checkpoint_and_corruption_detection": (
        "no_cleanup_derivation_handles_duplicate_stale_and_tombstone_updates",
        "missing_event_and_payload_corruption_rejected_without_snapshot",
        "projection_missing_and_valid_hash_rollback_rejected",
        "history_ledger_first_sequence_relationship_rejected",
        "checkpoint_tampering_rejected",
        "truncated_projection_payload_and_gap_rejected",
        "retained_event_metadata_and_huge_upper_bound_safely_rejected",
        "corrupt_then_watermark_advance_cannot_refresh_or_mask",
        "multiple_cleanups_and_watermark_without_purge_audited",
        "receiver_and_source_anchors_protected",
        "cleanup_ok",
    ),
    "bounded_evidence_scope_and_instance_isolation": (
        "multi_round_cleanup_reopen_and_append_audited",
        "bounded_checkpoint_digest_and_counts_retain_no_purged_payload",
        "cleaned_prefix_not_flagged_and_post_watermark_gap_detected",
        "cross_scope_corruption_isolated_and_other_scope_audited",
        "instance_rotation_keeps_generation_evidence_separate",
        "new_generation_empty_and_populated_snapshots_audited",
        "stream_row_generation_mismatch_rejected_without_refresh",
        "receiver_and_source_anchors_protected",
        "cleanup_ok",
    ),
    "failure_rollback_recovery_and_cleanup_boundaries": (
        "write_hook_error_and_interrupt_rollback_checkpoint_atomically",
        "read_hook_error_and_interrupt_rollback_release_locks_readonly",
        "stale_checkpoint_refuses_write_without_refreshing_evidence",
        "failed_audit_is_readonly_and_preserves_corrupt_source",
        "caller_transaction_rejected_without_rollback",
        "restored_source_resumes_audit_snapshot_and_incremental_projection",
        "refresh_stage_internal_failures_rollback_and_release_registration",
        "source_anchors_protected",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "cleanup_checkpoint_and_corruption_detection": (
        "valid_snapshots_accepted",
        "corruption_cases_rejected",
        "payload_failures_detected",
        "projection_failures_detected",
        "history_relation_failures_detected",
        "gap_failures_detected",
        "checkpoint_failures_detected",
        "metadata_failures_detected",
        "upper_bound_failures_detected",
        "watermark_masking_rejections",
        "receiver_projection_rows",
    ),
    "bounded_evidence_scope_and_instance_isolation": (
        "cleanup_rounds_verified",
        "purged_raw_rows_absent",
        "evidence_bounded_checks",
        "cross_scope_corruptions_detected",
        "post_watermark_gaps_detected",
        "isolated_valid_snapshots",
        "instance_checkpoints_isolated",
        "instance_snapshots_accepted",
        "generation_mismatches_rejected",
    ),
    "failure_rollback_recovery_and_cleanup_boundaries": (
        "write_aborts_rolled_back",
        "read_aborts_released",
        "stale_checkpoint_write_refusals",
        "nonidle_caller_rejections",
        "failed_reads_readonly",
        "restored_snapshots_accepted",
        "refresh_failures_rolled_back",
        "incremental_pages_applied",
        "final_projection_rows",
        "receiver_state_rows",
    ),
}
FIXED_LIMITS = [
    "synthetic_local_fixture_only",
    "bounded_checkpoint_evidence_not_production_protocol_or_sla",
    "does_not_cover_coordinated_whole_store_rewrite_or_auto_repair",
    "reports_never_include_raw_content_ids_keys_paths_sql_or_errors",
]


class SnapshotAuditError(Exception):
    """D27 公共脱敏错误基类（不携带原始数据或异常文本）。"""


def _expect(condition: Any, message: str) -> None:
    if condition is not True:
        raise SnapshotAuditError(message)


def _sidecars_absent(path: Path) -> bool:
    return all(
        not os.path.lexists(str(path) + suffix) for suffix in cd.SIDECAR_SUFFIXES
    )


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _new_scenario(name: str) -> tuple[dict[str, bool], dict[str, int]]:
    return (
        {key: False for key in SCENARIO_CHECKS[name]},
        {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    )


def _cleanup_case(
    ws: lc.Workspace,
    stream: dict[str, Any] | None,
    receiver: dict[str, Any] | None,
    conns: list[sqlite3.Connection | None],
) -> bool:
    seen: set[int] = set()
    for conn in conns:
        if conn is None or id(conn) in seen:
            continue
        seen.add(id(conn))
        d25.close_connection(conn)
    ok = True
    if receiver is not None:
        ok = d25.cleanup_store(receiver) and ok
    if stream is not None:
        ok = d25.cleanup_store(stream) and ok
    try:
        ws.cleanup()
    except Exception:
        ok = False
    if os.path.lexists(ws.root):
        ok = False
    return ok


def _ctx_params(instance: str, auth: dict[str, Any]) -> tuple[Any, ...]:
    return (
        instance,
        auth["owner_id"],
        auth["character_id"],
        auth["pairing_id"],
        auth["stream_scope"],
    )


def _stream_instance(conn: sqlite3.Connection) -> tuple[str, int]:
    return d25._stream_instance(conn)


def _event_row(conn: sqlite3.Connection, instance: str, auth: dict[str, Any], seq: int) -> tuple[Any, ...]:
    row = conn.execute(
        "SELECT sequence_no,event_id,event_type,source_principal_id,"
        "source_instance_id,permission_version,occurred_at,received_at,"
        "payload_json,payload_hash FROM stream_events WHERE "
        "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
        "AND stream_scope=? AND sequence_no=?",
        _ctx_params(instance, auth) + (seq,),
    ).fetchone()
    _expect(type(row) is tuple and len(row) == 10, "missing synthetic event row")
    return row


def _insert_event_row(
    conn: sqlite3.Connection, instance: str, auth: dict[str, Any], row: tuple[Any, ...]
) -> None:
    conn.execute(
        "INSERT INTO stream_events(server_instance_id,owner_id,character_id,"
        "pairing_id,stream_scope,sequence_no,event_id,event_type,"
        "source_principal_id,source_instance_id,permission_version,occurred_at,"
        "received_at,payload_json,payload_hash) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        _ctx_params(instance, auth) + row,
    )


def _entity_row(
    conn: sqlite3.Connection, instance: str, auth: dict[str, Any], entity_id: str
) -> tuple[Any, ...]:
    row = conn.execute(
        "SELECT entity_id,version,state,value,last_event_id,last_sequence_no,"
        "last_event_type,last_payload_hash FROM stream_snapshot_entities WHERE "
        "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
        "AND stream_scope=? AND entity_id=?",
        _ctx_params(instance, auth) + (entity_id,),
    ).fetchone()
    _expect(type(row) is tuple and len(row) == 8, "missing synthetic entity row")
    return row


def _insert_entity_row(
    conn: sqlite3.Connection, instance: str, auth: dict[str, Any], row: tuple[Any, ...]
) -> None:
    conn.execute(
        "INSERT INTO stream_snapshot_entities(server_instance_id,owner_id,"
        "character_id,pairing_id,stream_scope,entity_id,version,state,value,"
        "last_event_id,last_sequence_no,last_event_type,last_payload_hash) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        _ctx_params(instance, auth) + row,
    )


def _checkpoint_row(
    conn: sqlite3.Connection, instance: str, auth: dict[str, Any]
) -> tuple[Any, ...] | None:
    row = conn.execute(
        "SELECT instance_generation,audit_version,max_sequence_no,deletion_watermark,"
        "digest,identity_count,retained_event_count,entity_count FROM "
        "stream_audit_checkpoints WHERE server_instance_id=? AND owner_id=? "
        "AND character_id=? AND pairing_id=? AND stream_scope=?",
        _ctx_params(instance, auth),
    ).fetchone()
    if row is None:
        return None
    _expect(type(row) is tuple and len(row) == 8, "invalid checkpoint row")
    return row


def _set_checkpoint_digest(
    conn: sqlite3.Connection, instance: str, auth: dict[str, Any], digest: str
) -> None:
    conn.execute(
        "UPDATE stream_audit_checkpoints SET digest=? WHERE server_instance_id=? "
        "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
        (digest,) + _ctx_params(instance, auth),
    )


def _receiver_counts(
    conn: sqlite3.Connection, auth: dict[str, Any]
) -> tuple[int, int]:
    params = (
        auth["owner_id"],
        auth["character_id"],
        auth["pairing_id"],
        auth["stream_scope"],
    )
    entities = conn.execute(
        "SELECT COUNT(*) FROM projection_entities WHERE owner_id=? "
        "AND character_id=? AND pairing_id=? AND stream_scope=?",
        params,
    ).fetchone()
    states = conn.execute(
        "SELECT COUNT(*) FROM sync_state WHERE owner_id=? AND character_id=? "
        "AND pairing_id=? AND stream_scope=?",
        params,
    ).fetchone()
    _expect(
        type(entities) is tuple
        and len(entities) == 1
        and type(entities[0]) is int
        and type(states) is tuple
        and len(states) == 1
        and type(states[0]) is int,
        "receiver counts unavailable",
    )
    return entities[0], states[0]


def _expect_snapshot_failure(
    stream: dict[str, Any],
    conn: sqlite3.Connection,
    context: dict[str, Any],
    *,
    expected_codes: tuple[str, ...] = ("schema_validation_failed",),
) -> str:
    digest_before = _file_digest(stream["path"])
    result = d25.fetch_snapshot(stream, conn, context)
    digest_after = _file_digest(stream["path"])
    _expect(
        type(result) is dict
        and result.get("ok") is False
        and "snapshot" not in result
        and result.get("code") in expected_codes
        and digest_before == digest_after
        and not conn.in_transaction
        and _sidecars_absent(stream["path"]),
        "snapshot audit failure not stable and read-only",
    )
    return str(result["code"])


def _expect_snapshot_safety_failure(
    stream: dict[str, Any],
    conn: sqlite3.Connection,
    context: dict[str, Any],
) -> None:
    digest_before = _file_digest(stream["path"])
    try:
        d25.fetch_snapshot(stream, conn, context)
    except d25.PaginationSafetyError:
        pass
    else:
        raise SnapshotAuditError("stream generation or state corruption not rejected")
    _expect(
        _file_digest(stream["path"]) == digest_before
        and not conn.in_transaction
        and _sidecars_absent(stream["path"]),
        "safety rejection not read-only or left transaction",
    )


def _seed(
    stream: dict[str, Any],
    conn: sqlite3.Connection,
    context: dict[str, Any],
    specs: list[tuple[Any, ...]],
) -> None:
    for spec in specs:
        event_id, event_type, entity_id, version, value = spec
        kwargs: dict[str, Any] = {
            "event_type": event_type,
            "entity_id": entity_id,
            "version": version,
            "event_id": event_id,
        }
        if event_type == "entity.upsert":
            kwargs["value"] = value
        d25.append_event(stream, conn, context, **kwargs)


def _scenario_cleanup_and_detection(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "cleanup_checkpoint_and_corruption_detection"
    checks, summary = _new_scenario(name)
    ws, anchors, stream, receiver = d25.create_d25_workspace(owned_workspaces)
    wc: sqlite3.Connection | None = None
    rc: sqlite3.Connection | None = None
    try:
        wc = d25.open_connection(stream)
        rc = d25.open_connection(receiver)
        ctx = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        instance, _ = _stream_instance(wc)
        params = _ctx_params(instance, ctx)
        _seed(
            stream,
            wc,
            ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-aold", "entity.upsert", "ent-a", 1, "stale"),
                ("evt-bdel", "entity.deleted", "ent-b", 2, None),
                ("evt-bdel2", "entity.deleted", "ent-b", 3, None),
                ("evt-bres", "entity.upsert", "ent-b", 4, "resurrect"),
            ],
        )
        snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(snap["ok"] is True, "baseline audited snapshot failed")
        entities = {e["entity_id"]: e for e in snap["snapshot"]["entities"]}
        _expect(
            set(entities) == {"ent-a", "ent-b"}
            and entities["ent-a"]["version"] == 2
            and entities["ent-a"]["state"] == "active"
            and entities["ent-a"]["value"] == "three"
            and entities["ent-a"]["last_event_id"] == "evt-a2"
            and entities["ent-a"]["last_sequence_no"] == 3
            and entities["ent-b"]["version"] == 3
            and entities["ent-b"]["state"] == "deleted"
            and entities["ent-b"]["value"] == ""
            and entities["ent-b"]["last_event_id"] == "evt-bdel2"
            and entities["ent-b"]["last_sequence_no"] == 7
            and len(snap["snapshot"]["event_ledger"]) == 7,
            "derived snapshot entities or ledger mismatch",
        )
        summary["valid_snapshots_accepted"] += 1
        applied = d25.apply_snapshot(receiver, rc, ctx, snap["snapshot"])
        _expect(applied["ok"] is True, "baseline snapshot apply failed")
        receiver_digest = _file_digest(receiver["path"])
        counts = _receiver_counts(rc, ctx)
        _expect(counts == (2, 1), "receiver projection rows mismatch")
        summary["receiver_projection_rows"] = counts[0]

        saved8 = _event_row(wc, instance, ctx, 8)
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=8",
            params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["gap_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        _insert_event_row(wc, instance, ctx, saved8)
        _expect(d25.fetch_snapshot(stream, wc, ctx)["ok"] is True, "restored gap snapshot failed")
        summary["valid_snapshots_accepted"] += 1

        saved_payload3 = wc.execute(
            "SELECT payload_json FROM stream_events WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=3",
            params,
        ).fetchone()[0]
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=3",
            ('{"entity_id":"ent-a","version":2,"value":"tampered"}',) + params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["payload_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=3",
            (saved_payload3,) + params,
        )

        saved_entity_a = _entity_row(wc, instance, ctx, "ent-a")
        wc.execute(
            "DELETE FROM stream_snapshot_entities WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND entity_id='ent-a'",
            params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["projection_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        _insert_entity_row(wc, instance, ctx, saved_entity_a)
        old_entity = (
            "ent-a", 1, "active", "one", "evt-a1", 1, "entity.upsert",
            d25._payload_hash({"entity_id": "ent-a", "version": 1, "value": "one"}),
        )
        wc.execute(
            "UPDATE stream_snapshot_entities SET version=?,state=?,value=?,"
            "last_event_id=?,last_sequence_no=?,last_event_type=?,last_payload_hash=? "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            old_entity[1:] + params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["projection_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        wc.execute(
            "UPDATE stream_snapshot_entities SET version=?,state=?,value=?,"
            "last_event_id=?,last_sequence_no=?,last_event_type=?,last_payload_hash=? "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            saved_entity_a[1:] + params,
        )

        wc.execute(
            "UPDATE stream_event_identities SET sequence_no=4 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-a1'",
            params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["history_relation_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        wc.execute(
            "UPDATE stream_event_identities SET sequence_no=1 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-a1'",
            params,
        )

        checkpoint = _checkpoint_row(wc, instance, ctx)
        _expect(checkpoint is not None, "baseline checkpoint missing")
        _set_checkpoint_digest(wc, instance, ctx, "0" * 64)
        _expect_snapshot_failure(stream, wc, ctx)
        summary["checkpoint_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        _set_checkpoint_digest(wc, instance, ctx, str(checkpoint[4]))
        saved_meta = wc.execute(
            "SELECT source_principal_id,source_instance_id,permission_version,"
            "occurred_at,received_at FROM stream_events WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=3",
            params,
        ).fetchone()
        wc.execute(
            "UPDATE stream_events SET source_principal_id=?,source_instance_id=?,"
            "permission_version=?,occurred_at=?,received_at=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=3",
            ("principal-beta", "source-02", 7, "2026-01-02T00:00:00Z",
             "2026-01-03T00:00:00Z") + params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["metadata_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        wc.execute(
            "UPDATE stream_events SET source_principal_id=?,source_instance_id=?,"
            "permission_version=?,occurred_at=?,received_at=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=3",
            saved_meta + params,
        )
        wc.execute(
            "UPDATE stream_streams SET max_sequence_no=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            (d25.SQLITE_INT_MAX,) + params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["upper_bound_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        wc.execute(
            "UPDATE stream_streams SET max_sequence_no=8 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        _expect(d25.fetch_snapshot(stream, wc, ctx)["ok"] is True, "metadata restore failed")

        d25.set_deletion_watermark(stream, wc, ctx, 4, purge_events=True)
        snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            snap["ok"] is True
            and snap["snapshot"]["captured_sequence_no"] == 8
            and snap["snapshot"]["deletion_watermark"] == 4
            and [e["entity_id"] for e in snap["snapshot"]["entities"]] == ["ent-a", "ent-b"]
            and [e["version"] for e in snap["snapshot"]["entities"]] == [2, 3],
            "truncated valid snapshot failed",
        )
        summary["valid_snapshots_accepted"] += 1
        _expect(
            wc.execute(
                "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no<=4",
                params,
            ).fetchone()
            == (0,),
            "purged prefix rows remain",
        )

        wc.execute(
            "UPDATE stream_snapshot_entities SET version=?,state=?,value=?,"
            "last_event_id=?,last_sequence_no=?,last_event_type=?,last_payload_hash=? "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            old_entity[1:] + params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["projection_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        wc.execute(
            "UPDATE stream_snapshot_entities SET version=?,state=?,value=?,"
            "last_event_id=?,last_sequence_no=?,last_event_type=?,last_payload_hash=? "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            saved_entity_a[1:] + params,
        )

        saved_payload6 = wc.execute(
            "SELECT payload_json FROM stream_events WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=6",
            params,
        ).fetchone()[0]
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=6",
            ('{"entity_id":"ent-b","version":9}',) + params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["payload_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=6",
            (saved_payload6,) + params,
        )

        saved7 = _event_row(wc, instance, ctx, 7)
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=7",
            params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["gap_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        _insert_event_row(wc, instance, ctx, saved7)

        checkpoint = _checkpoint_row(wc, instance, ctx)
        _expect(checkpoint is not None and checkpoint[3] == 4, "truncated checkpoint missing")
        _set_checkpoint_digest(wc, instance, ctx, "1" * 64)
        _expect_snapshot_failure(stream, wc, ctx)
        summary["checkpoint_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        _set_checkpoint_digest(wc, instance, ctx, str(checkpoint[4]))
        saved_meta6 = wc.execute(
            "SELECT source_principal_id,source_instance_id,permission_version,"
            "occurred_at,received_at FROM stream_events WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=6",
            params,
        ).fetchone()
        wc.execute(
            "UPDATE stream_events SET source_instance_id='source-02',"
            "permission_version=9,occurred_at='2026-01-04T00:00:00Z' WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=6",
            params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["metadata_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        wc.execute(
            "UPDATE stream_events SET source_principal_id=?,source_instance_id=?,"
            "permission_version=?,occurred_at=?,received_at=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=6",
            saved_meta6 + params,
        )

        saved6 = _event_row(wc, instance, ctx, 6)
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=6",
            params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["gap_failures_detected"] += 1
        summary["corruption_cases_rejected"] += 1
        before_digest = _checkpoint_row(wc, instance, ctx)[4]
        try:
            d25.set_deletion_watermark(stream, wc, ctx, 7, purge_events=True)
        except d25.PaginationSafetyError:
            pass
        else:
            raise SnapshotAuditError("corrupt watermark advance not rejected")
        _expect(
            not wc.in_transaction
            and wc.execute(
                "SELECT deletion_watermark FROM stream_streams WHERE "
                "server_instance_id=? AND owner_id=? AND character_id=? "
                "AND pairing_id=? AND stream_scope=?",
                params,
            ).fetchone()
            == (4,)
            and _checkpoint_row(wc, instance, ctx)[4] == before_digest
            and wc.execute(
                "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no=6",
                params,
            ).fetchone()
            == (0,),
            "corrupt watermark attempt masked gap or refreshed evidence",
        )
        summary["watermark_masking_rejections"] += 1
        _insert_event_row(wc, instance, ctx, saved6)
        _expect(d25.fetch_snapshot(stream, wc, ctx)["ok"] is True, "restored masked snapshot failed")
        summary["valid_snapshots_accepted"] += 1

        d25.set_deletion_watermark(stream, wc, ctx, 7, purge_events=True)
        snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            snap["ok"] is True
            and snap["snapshot"]["deletion_watermark"] == 7
            and snap["snapshot"]["captured_sequence_no"] == 8,
            "second cleanup snapshot failed",
        )
        summary["valid_snapshots_accepted"] += 1
        d25.set_deletion_watermark(stream, wc, ctx, 8, purge_events=False)
        snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            snap["ok"] is True
            and snap["snapshot"]["deletion_watermark"] == 8
            and wc.execute(
                "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                params,
            ).fetchone()
            == (1,),
            "watermark without purge snapshot failed",
        )
        summary["valid_snapshots_accepted"] += 1
        _expect(
            _file_digest(receiver["path"]) == receiver_digest
            and _receiver_counts(rc, ctx) == counts,
            "failed audits altered receiver",
        )
        checks["no_cleanup_derivation_handles_duplicate_stale_and_tombstone_updates"] = True
        checks["missing_event_and_payload_corruption_rejected_without_snapshot"] = True
        checks["projection_missing_and_valid_hash_rollback_rejected"] = True
        checks["history_ledger_first_sequence_relationship_rejected"] = True
        checks["checkpoint_tampering_rejected"] = True
        checks["truncated_projection_payload_and_gap_rejected"] = True
        checks["retained_event_metadata_and_huge_upper_bound_safely_rejected"] = True
        checks["corrupt_then_watermark_advance_cannot_refresh_or_mask"] = True
        checks["multiple_cleanups_and_watermark_without_purge_audited"] = True
        checks["receiver_and_source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = _cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_evidence_isolation(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "bounded_evidence_scope_and_instance_isolation"
    checks, summary = _new_scenario(name)
    ws, anchors, stream, receiver = d25.create_d25_workspace(owned_workspaces)
    conns: list[sqlite3.Connection | None] = []
    try:
        wc = d25.open_connection(stream)
        rc = d25.open_connection(receiver)
        conns.extend([wc, rc])
        ctx = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        profile = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "profile.events"
        )
        instance, _ = _stream_instance(wc)
        params = _ctx_params(instance, ctx)
        profile_params = _ctx_params(instance, profile)
        _seed(
            stream,
            wc,
            ctx,
            [
                ("evt-m1", "entity.upsert", "ent-a", 1, "purged-one-marker"),
                ("evt-m2", "entity.upsert", "ent-b", 1, "purged-two-marker"),
                ("evt-m3", "entity.upsert", "ent-a", 2, "mid-three-marker"),
                ("evt-m4", "entity.deleted", "ent-b", 2, None),
                ("evt-m5", "entity.upsert", "ent-a", 3, "mid-five-marker"),
                ("evt-m6", "entity.deleted", "ent-b", 3, None),
            ],
        )
        d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=4, value="kept-seven", event_id="evt-m7", sequence_no=7,
        )
        d25.set_deletion_watermark(stream, wc, ctx, 5, purge_events=True)
        summary["cleanup_rounds_verified"] += 2
        d25.close_connection(wc)
        conns[0] = None
        wc = d25.open_connection(stream)
        conns.append(wc)
        snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            snap["ok"] is True
            and snap["snapshot"]["captured_sequence_no"] == 7
            and snap["snapshot"]["deletion_watermark"] == 5
            and len(snap["snapshot"]["entities"]) == 2
            and snap["snapshot"]["entities"][0]["entity_id"] == "ent-a"
            and snap["snapshot"]["entities"][0]["version"] == 4
            and snap["snapshot"]["entities"][0]["value"] == "kept-seven"
            and snap["snapshot"]["entities"][1]["state"] == "deleted"
            and snap["snapshot"]["entities"][1]["version"] == 3
            and len(snap["snapshot"]["event_ledger"]) == 7,
            "multi-round cleanup snapshot mismatch",
        )
        retained = wc.execute(
            "SELECT sequence_no FROM stream_events WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "ORDER BY sequence_no",
            params,
        ).fetchall()
        purged = wc.execute(
            "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no<=5",
            params,
        ).fetchone()
        _expect(
            retained == [(6,), (7,)] and purged == (0,),
            "purged prefix retained or tail missing",
        )
        summary["purged_raw_rows_absent"] += 1
        checkpoint = _checkpoint_row(wc, instance, ctx)
        identity_rows = wc.execute(
            "SELECT event_id,event_type,payload_hash,sequence_no FROM "
            "stream_event_identities WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=?",
            params,
        ).fetchall()
        evidence_text = repr(checkpoint) + repr(identity_rows)
        _expect(
            checkpoint is not None
            and checkpoint[0] == 1
            and checkpoint[1] == d25.AUDIT_VERSION
            and checkpoint[2] == 7
            and checkpoint[3] == 5
            and type(checkpoint[4]) is str
            and len(checkpoint[4]) == 64
            and checkpoint[5] == 7
            and checkpoint[6] == 2
            and checkpoint[7] == 2
            and "purged-" not in evidence_text
            and "mid-three-marker" not in evidence_text
            and "mid-five-marker" not in evidence_text
            and len(repr(checkpoint)) < 512,
            "checkpoint evidence not bounded or leaks purged payload",
        )
        summary["evidence_bounded_checks"] += 1

        _seed(
            stream,
            wc,
            profile,
            [
                ("evt-p1", "entity.upsert", "ent-p", 1, "profile-one"),
                ("evt-p2", "entity.upsert", "ent-p", 2, "profile-two"),
            ],
        )
        d25.set_deletion_watermark(stream, wc, profile, 1, purge_events=True)
        summary["cleanup_rounds_verified"] += 1
        profile_snap = d25.fetch_snapshot(stream, wc, profile)
        _expect(
            profile_snap["ok"] is True
            and profile_snap["snapshot"]["captured_sequence_no"] == 2
            and profile_snap["snapshot"]["deletion_watermark"] == 1
            and len(profile_snap["snapshot"]["entities"]) == 1
            and profile_snap["snapshot"]["entities"][0]["version"] == 2
            and profile_snap["snapshot"]["entities"][0]["value"] == "profile-two",
            "profile scope snapshot failed",
        )
        summary["isolated_valid_snapshots"] += 1
        saved7 = _event_row(wc, instance, ctx, 7)
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=7",
            params,
        )
        _expect_snapshot_failure(stream, wc, ctx)
        summary["post_watermark_gaps_detected"] += 1
        summary["cross_scope_corruptions_detected"] += 1
        profile_after = d25.fetch_snapshot(stream, wc, profile)
        _expect(profile_after == profile_snap, "cross-scope corruption leaked to profile scope")
        summary["isolated_valid_snapshots"] += 1
        _insert_event_row(wc, instance, ctx, saved7)
        _expect(d25.fetch_snapshot(stream, wc, ctx)["ok"] is True, "main restore failed")

        old_main_cp = _checkpoint_row(wc, instance, ctx)
        old_profile_cp = _checkpoint_row(wc, instance, profile)
        _expect(
            old_main_cp is not None
            and old_profile_cp is not None
            and old_main_cp[4] != old_profile_cp[4],
            "scope checkpoint separation unclear",
        )
        old_main_digest = old_main_cp[4]
        receiver_digest = _file_digest(receiver["path"])
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        gen2, generation = _stream_instance(wc)
        _expect(gen2 == "srv-instance-2" and generation == 2, "instance rotation failed")
        empty = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            empty["ok"] is True
            and empty["snapshot"]["captured_sequence_no"] == 0
            and empty["snapshot"]["deletion_watermark"] == 0
            and empty["snapshot"]["entities"] == []
            and empty["snapshot"]["event_ledger"] == [],
            "new generation empty snapshot failed",
        )
        summary["instance_snapshots_accepted"] += 1
        _expect(
            _checkpoint_row(wc, gen2, ctx) is None
            and _checkpoint_row(wc, instance, ctx)[4] == old_main_digest
            and _checkpoint_row(wc, instance, profile) is not None,
            "old or new generation checkpoint isolation failed",
        )
        summary["instance_checkpoints_isolated"] += 1
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=1, value="newgen-one", event_id="evt-g1", sequence_no=1,
        )
        new_snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            new_snap["ok"] is True
            and new_snap["snapshot"]["captured_sequence_no"] == 1
            and new_snap["snapshot"]["entities"][0]["value"] == "newgen-one"
            and _checkpoint_row(wc, gen2, ctx)[4] != old_main_digest,
            "new generation populated snapshot failed",
        )
        summary["instance_snapshots_accepted"] += 1
        gen2_checkpoint = _checkpoint_row(wc, gen2, ctx)
        wc.execute(
            "UPDATE stream_streams SET instance_generation=9 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            _ctx_params(gen2, ctx),
        )
        _expect_snapshot_safety_failure(stream, wc, ctx)
        try:
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
                version=2, value="newgen-two", event_id="evt-g2", sequence_no=2,
            )
        except d25.PaginationSafetyError:
            pass
        else:
            raise SnapshotAuditError("generation mismatch allowed append")
        _expect(
            not wc.in_transaction
            and len(d25._WRITE_TX_REGISTRY) == 0
            and _checkpoint_row(wc, gen2, ctx) == gen2_checkpoint
            and wc.execute(
                "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                _ctx_params(gen2, ctx),
            ).fetchone()
            == (1,)
            and _sidecars_absent(stream["path"]),
            "generation mismatch refreshed evidence or leaked transaction",
        )
        wc.execute(
            "UPDATE stream_streams SET instance_generation=2 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            _ctx_params(gen2, ctx),
        )
        _expect(d25.fetch_snapshot(stream, wc, ctx)["ok"] is True, "generation restore failed")
        summary["generation_mismatches_rejected"] += 1
        _expect(
            _file_digest(receiver["path"]) == receiver_digest,
            "receiver altered by audit scenarios",
        )
        checks["multi_round_cleanup_reopen_and_append_audited"] = True
        checks["bounded_checkpoint_digest_and_counts_retain_no_purged_payload"] = True
        checks["cleaned_prefix_not_flagged_and_post_watermark_gap_detected"] = True
        checks["cross_scope_corruption_isolated_and_other_scope_audited"] = True
        checks["instance_rotation_keeps_generation_evidence_separate"] = True
        checks["new_generation_empty_and_populated_snapshots_audited"] = True
        checks["stream_row_generation_mismatch_rejected_without_refresh"] = True
        checks["receiver_and_source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = _cleanup_case(ws, stream, receiver, conns)
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_failure_boundaries(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "failure_rollback_recovery_and_cleanup_boundaries"
    checks, summary = _new_scenario(name)
    ws, anchors, stream, receiver = d25.create_d25_workspace(owned_workspaces)
    conns: list[sqlite3.Connection | None] = []
    try:
        wc = d25.open_connection(stream)
        rc = d25.open_connection(receiver)
        conns.extend([wc, rc])
        ctx = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        instance, _ = _stream_instance(wc)
        params = _ctx_params(instance, ctx)
        _seed(
            stream,
            wc,
            ctx,
            [
                ("evt-s1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-s2", "entity.upsert", "ent-b", 1, "two"),
                ("evt-s3", "entity.upsert", "ent-a", 2, "three"),
            ],
        )
        initial = d25.fetch_snapshot(stream, wc, ctx)
        _expect(initial["ok"] is True, "initial snapshot failed")
        initial_checkpoint = _checkpoint_row(wc, instance, ctx)
        original_refresh = d25._refresh_stream_audit_checkpoint
        try:
            def fail_refresh_request(*args: Any, **kwargs: Any) -> None:
                raise d25._RequestError("schema_validation_failed", 400, False)

            d25._refresh_stream_audit_checkpoint = fail_refresh_request
            try:
                d25.append_event(
                    stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
                    version=3, value="four", event_id="evt-s4", sequence_no=4,
                )
            except d25.PaginationSafetyError:
                pass
            else:
                raise SnapshotAuditError("refresh request failure not rejected")
            summary["refresh_failures_rolled_back"] += 1
            _expect(
                not wc.in_transaction
                and len(d25._WRITE_TX_REGISTRY) == 0
                and _checkpoint_row(wc, instance, ctx) == initial_checkpoint
                and wc.execute(
                    "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                    "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                    params,
                ).fetchone()
                == (3,)
                and _sidecars_absent(stream["path"]),
                "refresh request failure left partial state or registration",
            )

            def fail_refresh_internal(*args: Any, **kwargs: Any) -> None:
                raise RuntimeError("secret-refresh-marker")

            d25._refresh_stream_audit_checkpoint = fail_refresh_internal
            try:
                d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
            except d25.PaginationSafetyError:
                pass
            else:
                raise SnapshotAuditError("refresh internal failure not rejected")
            summary["refresh_failures_rolled_back"] += 1
            _expect(
                not wc.in_transaction
                and len(d25._WRITE_TX_REGISTRY) == 0
                and _checkpoint_row(wc, instance, ctx) == initial_checkpoint
                and wc.execute(
                    "SELECT deletion_watermark FROM stream_streams WHERE "
                    "server_instance_id=? AND owner_id=? AND character_id=? "
                    "AND pairing_id=? AND stream_scope=?",
                    params,
                ).fetchone()
                == (0,)
                and wc.execute(
                    "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                    "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                    params,
                ).fetchone()
                == (3,)
                and _sidecars_absent(stream["path"]),
                "refresh internal failure left partial state or registration",
            )
        finally:
            d25._refresh_stream_audit_checkpoint = original_refresh

        def abort_hook(stage: str) -> None:
            if stage == "before_commit":
                raise RuntimeError("secret-hook-marker")

        try:
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
                version=3, value="four", event_id="evt-s4", sequence_no=4,
                write_hook=abort_hook,
            )
        except d25.PaginationSafetyError:
            pass
        else:
            raise SnapshotAuditError("append abort not rejected")
        summary["write_aborts_rolled_back"] += 1
        _expect(
            not wc.in_transaction
            and _checkpoint_row(wc, instance, ctx) == initial_checkpoint
            and wc.execute(
                "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                params,
            ).fetchone()
            == (3,),
            "append abort left partial state",
        )

        def interrupt_hook(stage: str) -> None:
            if stage == "before_commit":
                raise KeyboardInterrupt

        try:
            d25.set_deletion_watermark(
                stream, wc, ctx, 2, purge_events=True, write_hook=interrupt_hook
            )
        except KeyboardInterrupt:
            pass
        else:
            raise SnapshotAuditError("watermark interrupt not propagated")
        summary["write_aborts_rolled_back"] += 1
        _expect(
            not wc.in_transaction
            and _checkpoint_row(wc, instance, ctx) == initial_checkpoint
            and wc.execute(
                "SELECT deletion_watermark FROM stream_streams WHERE "
                "server_instance_id=? AND owner_id=? AND character_id=? "
                "AND pairing_id=? AND stream_scope=?",
                params,
            ).fetchone()
            == (0,)
            and wc.execute(
                "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                params,
            ).fetchone()
            == (3,),
            "watermark interrupt left partial state or checkpoint",
        )

        def read_error(stage: str) -> None:
            if stage == "after_event_rows":
                raise RuntimeError("secret-read-marker")

        source_digest = _file_digest(stream["path"])
        try:
            d25.fetch_snapshot(stream, wc, ctx, read_hook=read_error)
        except d25.PaginationSafetyError:
            pass
        else:
            raise SnapshotAuditError("read hook error not raised")
        summary["read_aborts_released"] += 1
        _expect(
            not wc.in_transaction
            and _file_digest(stream["path"]) == source_digest
            and _sidecars_absent(stream["path"]),
            "read hook error did not release read-only transaction",
        )

        def read_interrupt(stage: str) -> None:
            if stage == "after_entities":
                raise KeyboardInterrupt

        try:
            d25.fetch_snapshot(stream, wc, ctx, read_hook=read_interrupt)
        except KeyboardInterrupt:
            pass
        else:
            raise SnapshotAuditError("read interrupt not propagated")
        summary["read_aborts_released"] += 1
        _expect(
            not wc.in_transaction
            and _file_digest(stream["path"]) == source_digest
            and _sidecars_absent(stream["path"]),
            "read interrupt did not release read-only transaction",
        )

        checkpoint = _checkpoint_row(wc, instance, ctx)
        _set_checkpoint_digest(wc, instance, ctx, "2" * 64)
        try:
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
                version=3, value="four", event_id="evt-s4", sequence_no=4,
            )
        except d25.PaginationSafetyError:
            pass
        else:
            raise SnapshotAuditError("stale checkpoint write not refused")
        summary["stale_checkpoint_write_refusals"] += 1
        _expect(
            not wc.in_transaction
            and _checkpoint_row(wc, instance, ctx)[4] == "2" * 64
            and wc.execute(
                "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                params,
            ).fetchone()
            == (3,),
            "stale checkpoint was refreshed or partial write remained",
        )
        _set_checkpoint_digest(wc, instance, ctx, str(checkpoint[4]))

        caller = d25.open_connection(stream)
        conns.append(caller)
        try:
            caller.execute("BEGIN")
            caller.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            try:
                d25.fetch_snapshot(stream, caller, ctx)
            except d25.PaginationSafetyError:
                pass
            else:
                raise SnapshotAuditError("caller transaction not rejected")
            summary["nonidle_caller_rejections"] += 1
            _expect(caller.in_transaction, "caller transaction was rolled back")
        finally:
            if caller.in_transaction:
                caller.execute("ROLLBACK")
            d25.close_connection(caller)
            conns.remove(caller)

        saved_payload2 = wc.execute(
            "SELECT payload_json FROM stream_events WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=2",
            params,
        ).fetchone()[0]
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=2",
            ('{"entity_id":"ent-b","version":1,"value":"damaged"}',) + params,
        )
        corrupt_digest = _file_digest(stream["path"])
        receiver_digest = _file_digest(receiver["path"])
        _expect_snapshot_failure(stream, wc, ctx)
        summary["failed_reads_readonly"] += 1
        _expect(
            _file_digest(stream["path"]) == corrupt_digest
            and _file_digest(receiver["path"]) == receiver_digest
            and wc.execute(
                "SELECT payload_json FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no=2",
                params,
            ).fetchone()[0]
            != saved_payload2,
            "failed audit repaired source or altered receiver",
        )
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=2",
            (saved_payload2,) + params,
        )
        restored = d25.fetch_snapshot(stream, wc, ctx)
        _expect(restored["ok"] is True, "restored source snapshot failed")
        summary["restored_snapshots_accepted"] += 1
        applied = d25.apply_snapshot(receiver, rc, ctx, restored["snapshot"])
        _expect(applied["ok"] is True, "restored snapshot apply failed")
        _expect(_receiver_counts(rc, ctx) == (2, 1), "receiver initial rows mismatch")
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=3, value="four", event_id="evt-s4", sequence_no=4,
        )
        page = d25.fetch_page(
            stream, wc, ctx, cursor=restored["snapshot"]["next_cursor"], page_size=2
        )
        _expect(
            page["ok"] is True
            and [event["sequence_no"] for event in page["events"]] == [4],
            "incremental page after restore failed",
        )
        applied_page = d25.apply_page(receiver, rc, ctx, page)
        _expect(applied_page["ok"] is True, "incremental page apply failed")
        summary["incremental_pages_applied"] += 1
        counts = _receiver_counts(rc, ctx)
        _expect(counts == (2, 1), "final receiver row counts mismatch")
        summary["final_projection_rows"] = counts[0]
        summary["receiver_state_rows"] = counts[1]
        checks["write_hook_error_and_interrupt_rollback_checkpoint_atomically"] = True
        checks["read_hook_error_and_interrupt_rollback_release_locks_readonly"] = True
        checks["stale_checkpoint_refuses_write_without_refreshing_evidence"] = True
        checks["failed_audit_is_readonly_and_preserves_corrupt_source"] = True
        checks["caller_transaction_rejected_without_rollback"] = True
        checks["restored_source_resumes_audit_snapshot_and_incremental_projection"] = True
        checks["refresh_stage_internal_failures_rollback_and_release_registration"] = True
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = _cleanup_case(ws, stream, receiver, conns)
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "cleanup_checkpoint_and_corruption_detection":
        return bool(
            summary["valid_snapshots_accepted"] == 6
            and summary["corruption_cases_rejected"] == 14
            and summary["payload_failures_detected"] == 2
            and summary["projection_failures_detected"] == 3
            and summary["history_relation_failures_detected"] == 1
            and summary["gap_failures_detected"] == 3
            and summary["checkpoint_failures_detected"] == 2
            and summary["metadata_failures_detected"] == 2
            and summary["upper_bound_failures_detected"] == 1
            and summary["watermark_masking_rejections"] == 1
            and summary["receiver_projection_rows"] == 2
        )
    if name == "bounded_evidence_scope_and_instance_isolation":
        return bool(
            summary["cleanup_rounds_verified"] == 3
            and summary["purged_raw_rows_absent"] == 1
            and summary["evidence_bounded_checks"] == 1
            and summary["cross_scope_corruptions_detected"] == 1
            and summary["post_watermark_gaps_detected"] == 1
            and summary["isolated_valid_snapshots"] == 2
            and summary["instance_checkpoints_isolated"] == 1
            and summary["instance_snapshots_accepted"] == 2
            and summary["generation_mismatches_rejected"] == 1
        )
    if name == "failure_rollback_recovery_and_cleanup_boundaries":
        return bool(
            summary["write_aborts_rolled_back"] == 2
            and summary["read_aborts_released"] == 2
            and summary["stale_checkpoint_write_refusals"] == 1
            and summary["nonidle_caller_rejections"] == 1
            and summary["failed_reads_readonly"] == 1
            and summary["restored_snapshots_accepted"] == 1
            and summary["refresh_failures_rolled_back"] == 2
            and summary["incremental_pages_applied"] == 1
            and summary["final_projection_rows"] == 2
            and summary["receiver_state_rows"] == 1
        )
    return False


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    }


def validate_snapshot_audit_report(report: Any) -> None:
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
        raise SnapshotAuditError("report fields invalid")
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
        raise SnapshotAuditError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise SnapshotAuditError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise SnapshotAuditError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise SnapshotAuditError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise SnapshotAuditError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise SnapshotAuditError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if not d25._is_nonneg_int(summary[key]):
                raise SnapshotAuditError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise SnapshotAuditError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise SnapshotAuditError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise SnapshotAuditError("report cleanup invalid")
    if report["status"] != (
        "ok" if all_passed and cleanup["workspace_removed"] else "failed"
    ):
        raise SnapshotAuditError("report status mismatch")
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    raw_tokens = (
        "owner-alpha",
        "character-alpha",
        "pairing-alpha",
        "principal-alpha",
        "source-01",
        "evt-",
        "ent-",
        "srv-",
        "cur.",
        "secret-",
        "SELECT ",
        "sqlite",
        "synthetic_failure",
    )
    if (
        "/" in serialized
        or "\\" in serialized
        or "\x00" in serialized
        or any(ord(ch) < 32 for ch in serialized)
        or any(token in serialized for token in raw_tokens)
    ):
        raise SnapshotAuditError("report contains raw content or path")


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


def run_snapshot_audit_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        ("cleanup_checkpoint_and_corruption_detection", _scenario_cleanup_and_detection),
        ("bounded_evidence_scope_and_instance_isolation", _scenario_evidence_isolation),
        ("failure_rollback_recovery_and_cleanup_boundaries", _scenario_failure_boundaries),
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
    validate_snapshot_audit_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_snapshot_audit_drill.py",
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
            "D27 权威事件与快照一致性审计演练；仅本地自建合成工作区，"
            "无外部路径或任意命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D27 快照审计 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D27 专项单元测试"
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
                "test_snapshot_audit_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_snapshot_audit_drill()
    except Exception:
        report = _failure_report()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
