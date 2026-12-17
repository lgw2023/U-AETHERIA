#!/usr/bin/env python3
"""D29 接收端本地一致性审计演练（仅本地合成夹具）。

直接加固 D25 真实 apply_page/apply_snapshot：在同一接收端写事务内、任何修改与
成功返回（含同页重放/尾部空页/快照重放）前校验范围原状态、持久游标规范编码、
sync_state、实体版本/终态/最后事件/实际内容摘要与历史去重首见关系，并核对
按范围有界的 receiver_audit_checkpoints 摘要/计数/元数据。损坏拒绝且不刷新，
不返回成功游标；初始空库、空页、清理后快照、代次切换、合法旧事件及后来同 ID
重复均合法。承认全部记录连同证据整体回滚/协同改写无法仅靠本地识别。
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
import sync_consistency_drill as d26  # noqa: E402
import snapshot_audit_drill as d27  # noqa: E402

REPORT_FORMAT = "u-aetheria.receiver-audit-report-v1"
REPORT_VERSION = 1
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
SCENARIO_NAMES = (
    "receiver_apply_replay_cleanup_and_generation_switch",
    "receiver_corruption_rejected_without_refresh_and_external_restore",
    "receiver_scope_isolation_refresh_failure_interrupt_and_cleanup",
)
SCENARIO_CHECKS = {
    "receiver_apply_replay_cleanup_and_generation_switch": (
        "initial_pages_create_checkpoint_and_actual_rows",
        "same_page_tail_empty_and_reopen_replays_audited",
        "snapshot_apply_and_replay_audited",
        "cleanup_snapshot_duplicate_event_and_old_history_audited",
        "generation_switch_replaces_scope_and_checkpoint",
        "receiver_evidence_is_bounded_and_has_no_raw_content",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "receiver_corruption_rejected_without_refresh_and_external_restore": (
        "projection_missing_rollback_and_mismatched_content_rejected",
        "dedup_history_loss_and_orphan_rejected",
        "cursor_and_checkpoint_corruption_rejected",
        "overlimit_and_bad_type_rejected_safely",
        "snapshot_cannot_overwrite_corruption_or_refresh_evidence",
        "external_restore_resumes_original_cursor_and_snapshot",
        "other_scope_and_source_unchanged",
        "cleanup_ok",
    ),
    "receiver_scope_isolation_refresh_failure_interrupt_and_cleanup": (
        "fault_hook_error_and_interrupt_rollback_data_and_checkpoint",
        "response_loss_commit_reopen_replay_audited",
        "checkpoint_refresh_failure_rolls_back_entire_transaction",
        "other_connection_continues_after_refresh_failure",
        "caller_transactions_rejected_without_rollback",
        "continuation_snapshot_and_pages_projection_matches",
        "source_anchors_protected",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "receiver_apply_replay_cleanup_and_generation_switch": (
        "initial_pages_applied",
        "replays_verified",
        "snapshot_applications",
        "snapshot_replays",
        "duplicate_events_skipped",
        "incremental_pages_applied",
        "legal_old_history_preserved",
        "generation_switches",
        "final_projection_rows",
        "final_dedup_rows",
        "final_checkpoint_rows",
    ),
    "receiver_corruption_rejected_without_refresh_and_external_restore": (
        "corruption_cases_rejected",
        "projection_failures_detected",
        "dedup_history_failures_detected",
        "cursor_sync_failures_detected",
        "checkpoint_failures_detected",
        "overlimit_or_type_failures_detected",
        "snapshot_overwrite_prevented",
        "cross_scope_integrity_checks",
        "external_restore_resumed_pages",
        "external_restore_resumed_snapshots",
        "restored_projection_rows",
        "restored_dedup_rows",
    ),
    "receiver_scope_isolation_refresh_failure_interrupt_and_cleanup": (
        "fault_interruptions_rolled_back",
        "response_loss_commits",
        "response_loss_replays",
        "refresh_failures_rolled_back",
        "caller_transaction_guards",
        "new_connection_continuations",
        "final_projection_rows",
        "final_dedup_rows",
        "final_checkpoint_rows",
    ),
}
FIXED_LIMITS = [
    "receiver_audit_synthetic_local_fixture_only",
    "local_checkpoint_cannot_detect_coordinated_rollback_or_rewrite_of_all_records_and_evidence",
    "no_external_trusted_state_auto_repair_or_production_protocol",
    "reports_never_include_raw_content_ids_keys_paths_sql_or_errors",
]
SCOPE_TABLES = (
    "sync_state",
    "projection_entities",
    "event_dedup",
    "receiver_audit_checkpoints",
)


class ReceiverAuditError(Exception):
    """D29 公共脱敏错误基类（不携带原始数据或异常文本）。"""


def _expect(condition: Any, message: str) -> None:
    if condition is not True:
        raise ReceiverAuditError(message)


def _new_scenario(name: str) -> tuple[dict[str, bool], dict[str, int]]:
    return (
        {key: False for key in SCENARIO_CHECKS[name]},
        {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    )


def _scope_params(auth: dict[str, Any]) -> tuple[Any, ...]:
    return d25._receiver_scope_params(auth)


def _dump_scope(conn: sqlite3.Connection, auth: dict[str, Any]) -> dict[str, list[tuple[Any, ...]]]:
    params = _scope_params(auth)
    order = {
        "sync_state": "owner_id,character_id,pairing_id,stream_scope",
        "projection_entities": "owner_id,character_id,pairing_id,stream_scope,entity_id",
        "event_dedup": "owner_id,character_id,pairing_id,stream_scope,event_id",
        "receiver_audit_checkpoints": "owner_id,character_id,pairing_id,stream_scope",
    }
    result: dict[str, list[tuple[Any, ...]]] = {}
    for table in SCOPE_TABLES:
        result[table] = conn.execute(
            f"SELECT * FROM {table} WHERE owner_id=? AND character_id=? "
            f"AND pairing_id=? AND stream_scope=? ORDER BY {order[table]}",
            params,
        ).fetchall()
    return result


def _restore_scope(
    conn: sqlite3.Connection,
    auth: dict[str, Any],
    saved: dict[str, list[tuple[Any, ...]]],
) -> None:
    params = _scope_params(auth)
    for table in reversed(SCOPE_TABLES):
        conn.execute(
            f"DELETE FROM {table} WHERE owner_id=? AND character_id=? "
            f"AND pairing_id=? AND stream_scope=?",
            params,
        )
    for table in SCOPE_TABLES:
        rows = saved.get(table, [])
        if not rows:
            continue
        width = len(rows[0])
        marks = ",".join("?" * width)
        conn.executemany(
            f"INSERT INTO {table} VALUES({marks})",
            rows,
        )


def _receiver_counts(
    conn: sqlite3.Connection, auth: dict[str, Any]
) -> tuple[int, int, int, int]:
    params = _scope_params(auth)
    counts = []
    for table in SCOPE_TABLES:
        row = conn.execute(
            f"SELECT COUNT(*) FROM {table} WHERE owner_id=? AND character_id=? "
            f"AND pairing_id=? AND stream_scope=?",
            params,
        ).fetchone()
        counts.append(int(row[0]))
    return counts[0], counts[1], counts[2], counts[3]


def _checkpoint_row(conn: sqlite3.Connection, auth: dict[str, Any]) -> tuple[Any, ...] | None:
    row = conn.execute(
        "SELECT audit_version,server_instance_id,instance_generation,"
        "last_sequence_no,deletion_watermark,cursor_digest,state_digest,"
        "projection_count,active_count,deleted_count,dedup_count FROM "
        "receiver_audit_checkpoints WHERE owner_id=? AND character_id=? "
        "AND pairing_id=? AND stream_scope=?",
        _scope_params(auth),
    ).fetchone()
    if row is None:
        return None
    _expect(type(row) is tuple and len(row) == 11, "checkpoint row invalid")
    return row


def _expect_apply_rejected(
    receiver: dict[str, Any],
    rc: sqlite3.Connection,
    ctx: dict[str, Any],
    item: Any,
    *,
    snapshot: bool = False,
) -> None:
    digest_before = d27._file_digest(receiver["path"])
    if snapshot:
        result = d25.apply_snapshot(receiver, rc, ctx, item)
    else:
        result = d25.apply_page(receiver, rc, ctx, item)
    digest_after = d27._file_digest(receiver["path"])
    _expect(
        type(result) is dict
        and result.get("ok") is False
        and result.get("code") == "resync_required"
        and result.get("snapshot_required") is True
        and set(result) <= {"ok", "code", "http_status", "retryable", "snapshot_required"}
        and "next_cursor" not in result
        and digest_before == digest_after
        and not rc.in_transaction
        and d27._sidecars_absent(receiver["path"]),
        "receiver audit rejection not stable or leaked success cursor",
    )


def _expect_apply_failure(
    receiver: dict[str, Any],
    rc: sqlite3.Connection,
    ctx: dict[str, Any],
    item: Any,
    *,
    snapshot: bool = False,
    fault_hook: Any = None,
) -> dict[str, Any]:
    if snapshot:
        result = d25.apply_snapshot(receiver, rc, ctx, item, fault_hook=fault_hook)
    else:
        result = d25.apply_page(receiver, rc, ctx, item, fault_hook=fault_hook)
    _expect(
        type(result) is dict
        and result.get("ok") is False
        and result.get("code") == "synthetic_failure"
        and "next_cursor" not in result
        and not rc.in_transaction
        and d27._sidecars_absent(receiver["path"]),
        "receiver refresh/fault failure not stable",
    )
    return result


def _seed_source(
    stream: dict[str, Any],
    wc: sqlite3.Connection,
    ctx: dict[str, Any],
) -> None:
    d27._seed(
        stream, wc, ctx,
        [
            ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
            ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
            ("evt-bdel", "entity.deleted", "ent-b", 2, None),
        ],
    )


def _scenario_flow(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "receiver_apply_replay_cleanup_and_generation_switch"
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
        _seed_source(stream, wc, ctx)
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        p2 = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        _expect(
            d25.apply_page(receiver, rc, ctx, p1)["ok"] is True,
            "initial page one failed",
        )
        summary["initial_pages_applied"] += 1
        cp = _checkpoint_row(rc, ctx)
        _expect(
            cp is not None
            and cp[0] == d25.RECEIVER_AUDIT_VERSION
            and cp[3] == 2,
            "checkpoint initial",
        )
        _expect(_receiver_counts(rc, ctx) == (1, 2, 2, 1), "receiver counts after page one")
        _expect(
            d25.apply_page(receiver, rc, ctx, p2)["ok"] is True,
            "initial page two failed",
        )
        summary["initial_pages_applied"] += 1
        _expect(_receiver_counts(rc, ctx) == (1, 2, 4, 1), "receiver counts after page two")
        replay = d25.apply_page(receiver, rc, ctx, p2)
        _expect(
            replay["ok"] is True and replay["replayed"] is True
            and replay["applied"] == 0 and replay["duplicates"] == 2,
            "same page replay failed",
        )
        summary["replays_verified"] += 1
        tail = d25.fetch_page(stream, wc, ctx, cursor=p2["next_cursor"], page_size=2)
        tail_apply = d25.apply_page(receiver, rc, ctx, tail)
        _expect(
            tail_apply["ok"] is True and tail_apply["replayed"] is True
            and tail_apply["applied"] == 0 and tail_apply["duplicates"] == 0,
            "tail empty page replay failed",
        )
        summary["replays_verified"] += 1
        d25.close_connection(rc)
        rc = d25.open_connection(receiver)
        reopen_replay = d25.apply_page(receiver, rc, ctx, p2)
        _expect(
            reopen_replay["ok"] is True and reopen_replay["replayed"] is True,
            "reopen replay failed",
        )
        summary["replays_verified"] += 1

        snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(snap["ok"] is True, "snapshot fetch failed")
        applied_snap = d25.apply_snapshot(receiver, rc, ctx, snap["snapshot"])
        _expect(
            applied_snap["ok"] is True and applied_snap["replayed"] is False
            and applied_snap["applied_entities"] == 2,
            "snapshot apply failed",
        )
        summary["snapshot_applications"] += 1
        replay_snap = d25.apply_snapshot(receiver, rc, ctx, snap["snapshot"])
        _expect(
            replay_snap["ok"] is True and replay_snap["replayed"] is True
            and replay_snap["applied_entities"] == 0,
            "snapshot replay failed",
        )
        summary["snapshot_replays"] += 1

        d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
        snap_clean = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            snap_clean["ok"] is True
            and snap_clean["snapshot"]["deletion_watermark"] == 2,
            "cleanup snapshot fetch failed",
        )
        applied_clean = d25.apply_snapshot(receiver, rc, ctx, snap_clean["snapshot"])
        _expect(applied_clean["ok"] is True, "cleanup snapshot apply failed")
        summary["snapshot_applications"] += 1
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=2, value="three", event_id="evt-a2", sequence_no=5,
        )
        dup_page = d25.fetch_page(
            stream, wc, ctx, cursor=snap_clean["snapshot"]["next_cursor"], page_size=2
        )
        _expect(
            dup_page["ok"] is True and [e["sequence_no"] for e in dup_page["events"]] == [5],
            "duplicate source page failed",
        )
        dup_apply = d25.apply_page(receiver, rc, ctx, dup_page)
        _expect(
            dup_apply["ok"] is True and dup_apply["applied"] == 0
            and dup_apply["duplicates"] == 1 and dup_apply["replayed"] is False,
            "later duplicate event id not skipped",
        )
        summary["duplicate_events_skipped"] += 1
        old_dedup = rc.execute(
            "SELECT event_id FROM event_dedup WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? ORDER BY sequence_no",
            _scope_params(ctx),
        ).fetchall()
        _expect(
            [row[0] for row in old_dedup]
            == ["evt-a1", "evt-b1", "evt-a2", "evt-bdel"],
            "legal old history lost after duplicate",
        )
        summary["legal_old_history_preserved"] += 1
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=3, value="four", event_id="evt-a3", sequence_no=6,
        )
        inc = d25.fetch_page(
            stream, wc, ctx, cursor=dup_page["next_cursor"], page_size=2
        )
        inc_apply = d25.apply_page(receiver, rc, ctx, inc)
        _expect(
            inc_apply["ok"] is True and inc_apply["applied"] == 1
            and inc_apply["last_sequence_no"] == 6,
            "incremental page after cleanup failed",
        )
        summary["incremental_pages_applied"] += 1
        _expect(
            d25.entity_state(receiver, rc, ctx, "ent-a")["value"] == "four"
            and d25.entity_state(receiver, rc, ctx, "ent-b")["state"] == "deleted",
            "receiver projection after cleanup mismatch",
        )

        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        gen2_snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            gen2_snap["ok"] is True
            and gen2_snap["snapshot"]["instance_generation"] == 2
            and gen2_snap["snapshot"]["captured_sequence_no"] == 0,
            "gen2 empty snapshot failed",
        )
        gen2_apply = d25.apply_snapshot(receiver, rc, ctx, gen2_snap["snapshot"])
        _expect(
            gen2_apply["ok"] is True and gen2_apply["applied_entities"] == 0,
            "gen2 snapshot apply failed",
        )
        summary["snapshot_applications"] += 1
        summary["generation_switches"] += 1
        _expect(_receiver_counts(rc, ctx) == (1, 0, 0, 1), "gen2 empty state mismatch")
        cp = _checkpoint_row(rc, ctx)
        _expect(
            cp is not None and cp[2] == 2 and cp[3] == 0 and cp[7] == 0 and cp[10] == 0,
            "gen2 checkpoint mismatch",
        )
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=1, value="gen2-one", event_id="evt-g1", sequence_no=1,
        )
        gen2_page = d25.fetch_page(
            stream, wc, ctx, cursor=gen2_snap["snapshot"]["next_cursor"], page_size=2
        )
        gen2_page_apply = d25.apply_page(receiver, rc, ctx, gen2_page)
        _expect(
            gen2_page_apply["ok"] is True and gen2_page_apply["applied"] == 1,
            "gen2 page apply failed",
        )
        summary["incremental_pages_applied"] += 1
        _expect(
            _receiver_counts(rc, ctx) == (1, 1, 1, 1)
            and d25.entity_state(receiver, rc, ctx, "ent-a")["value"] == "gen2-one",
            "gen2 final receiver state mismatch",
        )
        cp = _checkpoint_row(rc, ctx)
        _expect(
            cp is not None
            and cp[0] == d25.RECEIVER_AUDIT_VERSION
            and cp[1] == "srv-instance-2"
            and cp[2] == 2
            and cp[3] == 1
            and cp[7] == 1 and cp[8] == 1 and cp[9] == 0 and cp[10] == 1
            and len(cp[6]) == 64 and len(cp[5]) == 64,
            "gen2 checkpoint evidence invalid",
        )
        checkpoint_text = repr(cp) + repr(_dump_scope(rc, ctx)["receiver_audit_checkpoints"])
        for raw in ("ent-", "evt-", "gen2-one", "cur."):
            _expect(raw not in checkpoint_text, "checkpoint stores raw content")
        summary["final_projection_rows"] = 1
        summary["final_dedup_rows"] = 1
        summary["final_checkpoint_rows"] = 1
        checks["initial_pages_create_checkpoint_and_actual_rows"] = True
        checks["same_page_tail_empty_and_reopen_replays_audited"] = True
        checks["snapshot_apply_and_replay_audited"] = True
        checks["cleanup_snapshot_duplicate_event_and_old_history_audited"] = True
        checks["generation_switch_replaces_scope_and_checkpoint"] = True
        checks["receiver_evidence_is_bounded_and_has_no_raw_content"] = True
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_corruptions(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "receiver_corruption_rejected_without_refresh_and_external_restore"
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
        profile = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "profile.events"
        )
        d27._seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
                ("evt-a3", "entity.upsert", "ent-a", 3, "five"),
            ],
        )
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        p2 = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        p3 = d25.fetch_page(stream, wc, ctx, cursor=p2["next_cursor"], page_size=2)
        for page in (p1, p2, p3):
            _expect(d25.apply_page(receiver, rc, ctx, page)["ok"] is True, "setup apply failed")
        d27._seed(
            stream, wc, profile,
            [("evt-p1", "entity.upsert", "ent-p", 1, "p-one")],
        )
        prof_page = d25.fetch_page(stream, wc, profile, page_size=2)
        _expect(d25.apply_page(receiver, rc, profile, prof_page)["ok"] is True, "profile apply failed")
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=4, value="six", event_id="evt-a4", sequence_no=6,
        )
        p_next = d25.fetch_page(
            stream, wc, ctx, cursor=p3["next_cursor"], page_size=2
        )
        _expect(
            p_next["ok"] is True and [e["sequence_no"] for e in p_next["events"]] == [6],
            "next page fetch failed",
        )
        snap_next = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            snap_next["ok"] is True
            and snap_next["snapshot"]["captured_sequence_no"] == 6,
            "next snapshot fetch failed",
        )
        saved = _dump_scope(rc, ctx)
        profile_saved = _dump_scope(rc, profile)
        source_rows = wc.execute(
            "SELECT * FROM stream_events ORDER BY server_instance_id,owner_id,"
            "character_id,pairing_id,stream_scope,sequence_no"
        ).fetchall()

        def run_case(category: str | None, inject) -> None:
            inject()
            tampered = _dump_scope(rc, ctx)
            _expect_apply_rejected(receiver, rc, ctx, p_next)
            _expect_apply_rejected(receiver, rc, ctx, snap_next["snapshot"], snapshot=True)
            _expect(
                _dump_scope(rc, ctx) == tampered,
                "failed audit refreshed or altered corrupted receiver",
            )
            _expect(
                _dump_scope(rc, profile) == profile_saved
                and wc.execute(
                    "SELECT * FROM stream_events ORDER BY server_instance_id,"
                    "owner_id,character_id,pairing_id,stream_scope,sequence_no"
                ).fetchall()
                == source_rows,
                "other scope or source mutated during rejection",
            )
            _restore_scope(rc, ctx, saved)
            summary["corruption_cases_rejected"] += 1
            summary["snapshot_overwrite_prevented"] += 1
            summary["cross_scope_integrity_checks"] += 1
            if category is not None:
                summary[category] += 1

        # 1 projection missing
        run_case(
            "projection_failures_detected",
            lambda: rc.execute(
                "DELETE FROM projection_entities WHERE owner_id=? AND character_id=? "
                "AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
                _scope_params(ctx),
            ),
        )
        # 2 projection rollback to older valid event/hash
        old_hash = d25._payload_hash({"entity_id": "ent-a", "version": 1, "value": "one"})
        run_case(
            "projection_failures_detected",
            lambda: rc.execute(
                "UPDATE projection_entities SET version=1,state='active',value='one',"
                "last_event_id='evt-a1',last_sequence_no=1,last_event_type='entity.upsert',"
                "last_payload_hash=? WHERE owner_id=? AND character_id=? AND pairing_id=? "
                "AND stream_scope=? AND entity_id='ent-a'",
                (old_hash,) + _scope_params(ctx),
            ),
        )
        # 3 format-correct mismatched content in projection+dedup
        forged_hash = d25._payload_hash({"entity_id": "ent-a", "version": 3, "value": "forged"})
        def inject_mismatch() -> None:
            rc.execute(
                "UPDATE projection_entities SET value='forged',last_payload_hash=? "
                "WHERE owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND entity_id='ent-a'",
                (forged_hash,) + _scope_params(ctx),
            )
            rc.execute(
                "UPDATE event_dedup SET payload_hash=? WHERE owner_id=? AND character_id=? "
                "AND pairing_id=? AND stream_scope=? AND event_id='evt-a3'",
                (forged_hash,) + _scope_params(ctx),
            )
        run_case("projection_failures_detected", inject_mismatch)
        # 4 historical unreferenced dedup loss
        run_case(
            "dedup_history_failures_detected",
            lambda: rc.execute(
                "DELETE FROM event_dedup WHERE owner_id=? AND character_id=? "
                "AND pairing_id=? AND stream_scope=? AND event_id='evt-a1'",
                _scope_params(ctx),
            ),
        )
        # 5 orphan dedup row beyond state sequence
        run_case(
            "dedup_history_failures_detected",
            lambda: rc.execute(
                "INSERT INTO event_dedup(owner_id,character_id,pairing_id,stream_scope,"
                "event_id,event_type,payload_hash,sequence_no,applied_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                _scope_params(ctx)
                + ("evt-orph", "entity.upsert", "a" * 64, 99, d25.SNAPSHOT_FIXED_TIME),
            ),
        )
        # 6 persisted cursor/state corruption
        run_case(
            "cursor_sync_failures_detected",
            lambda: rc.execute(
                "UPDATE sync_state SET cursor='cur.bad' WHERE owner_id=? AND "
                "character_id=? AND pairing_id=? AND stream_scope=?",
                _scope_params(ctx),
            ),
        )
        # 7 checkpoint digest corruption
        run_case(
            "checkpoint_failures_detected",
            lambda: rc.execute(
                "UPDATE receiver_audit_checkpoints SET state_digest=? WHERE "
                "owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                ("0" * 64,) + _scope_params(ctx),
            ),
        )
        # 8 overlimit / bad integer type
        run_case(
            "overlimit_or_type_failures_detected",
            lambda: rc.execute(
                "UPDATE event_dedup SET sequence_no=? WHERE owner_id=? AND "
                "character_id=? AND pairing_id=? AND stream_scope=? AND event_id='evt-a1'",
                (d25.SQLITE_INT_MAX,) + _scope_params(ctx),
            ),
        )
        # Restored receiver resumes using original cursor and snapshot.
        restored_page = d25.apply_page(receiver, rc, ctx, p_next)
        _expect(
            restored_page["ok"] is True and restored_page["applied"] == 1
            and restored_page["last_sequence_no"] == 6,
            "restored page did not continue",
        )
        summary["external_restore_resumed_pages"] += 1
        restored_snap = d25.apply_snapshot(receiver, rc, ctx, snap_next["snapshot"])
        _expect(restored_snap["ok"] is True, "restored snapshot did not apply")
        summary["external_restore_resumed_snapshots"] += 1
        counts = _receiver_counts(rc, ctx)
        _expect(counts == (1, 2, 6, 1), "restored receiver counts mismatch")
        summary["restored_projection_rows"] = counts[1]
        summary["restored_dedup_rows"] = counts[2]
        checks["projection_missing_rollback_and_mismatched_content_rejected"] = True
        checks["dedup_history_loss_and_orphan_rejected"] = True
        checks["cursor_and_checkpoint_corruption_rejected"] = True
        checks["overlimit_and_bad_type_rejected_safely"] = True
        checks["snapshot_cannot_overwrite_corruption_or_refresh_evidence"] = True
        checks["external_restore_resumes_original_cursor_and_snapshot"] = True
        checks["other_scope_and_source_unchanged"] = True
        _expect(d22.verify_workspace_anchors(anchors), "anchors")
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_boundaries(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "receiver_scope_isolation_refresh_failure_interrupt_and_cleanup"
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
        _seed_source(stream, wc, ctx)
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        p2 = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        _expect(d25.apply_page(receiver, rc, ctx, p1)["ok"] is True, "setup p1 apply failed")
        snap = d25.fetch_snapshot(stream, wc, ctx)
        saved = _dump_scope(rc, ctx)
        for snapshot_mode, stage in ((False, "before_commit"), (True, "snapshot_after_insert")):
            def hook(current: str, target: str = stage) -> None:
                if current == target:
                    raise RuntimeError("secret-fault-marker")
            item = snap["snapshot"] if snapshot_mode else p2
            result = _expect_apply_failure(
                receiver, rc, ctx, item, snapshot=snapshot_mode, fault_hook=hook
            )
            _expect("secret-fault-marker" not in json.dumps(result), "fault leak")
            _expect(_dump_scope(rc, ctx) == saved, "fault rolled back state/checkpoint mismatch")
            summary["fault_interruptions_rolled_back"] += 1

        def interrupt_page(stage: str) -> None:
            if stage == "after_begin":
                raise KeyboardInterrupt

        try:
            d25.apply_page(receiver, rc, ctx, p2, fault_hook=interrupt_page)
        except KeyboardInterrupt:
            pass
        else:
            raise ReceiverAuditError("page interrupt not propagated")
        summary["fault_interruptions_rolled_back"] += 1
        _expect(
            not rc.in_transaction and _dump_scope(rc, ctx) == saved
            and len(d25._WRITE_TX_REGISTRY) == 0
            and d27._sidecars_absent(receiver["path"]),
            "page interrupt rollback/registration mismatch",
        )

        def interrupt_snapshot(stage: str) -> None:
            if stage == "after_begin":
                raise KeyboardInterrupt

        try:
            d25.apply_snapshot(
                receiver, rc, ctx, snap["snapshot"], fault_hook=interrupt_snapshot
            )
        except KeyboardInterrupt:
            pass
        else:
            raise ReceiverAuditError("snapshot interrupt not propagated")
        summary["fault_interruptions_rolled_back"] += 1
        _expect(
            not rc.in_transaction and _dump_scope(rc, ctx) == saved
            and len(d25._WRITE_TX_REGISTRY) == 0
            and d27._sidecars_absent(receiver["path"]),
            "snapshot interrupt rollback/registration mismatch",
        )

        def after_commit(stage: str) -> None:
            if stage == "after_commit":
                raise RuntimeError("secret-response-lost")

        # after_commit error: commit happened inside apply_page, result failure but state committed.
        lost_result = d25.apply_page(receiver, rc, ctx, p2, fault_hook=after_commit)
        _expect(
            lost_result["ok"] is False and lost_result["code"] == "synthetic_failure"
            and "secret-response-lost" not in json.dumps(lost_result),
            "response loss not reported as failure",
        )
        summary["response_loss_commits"] += 1
        committed = _dump_scope(rc, ctx)
        _expect(committed != saved and _receiver_counts(rc, ctx)[0:3] == (1, 2, 4), "response loss not committed")
        d25.close_connection(rc)
        rc = d25.open_connection(receiver)
        replay = d25.apply_page(receiver, rc, ctx, p2)
        _expect(
            replay["ok"] is True and replay["replayed"] is True
            and replay["applied"] == 0 and replay["duplicates"] == 2,
            "reopen replay after response loss failed",
        )
        summary["response_loss_replays"] += 1
        _expect(_dump_scope(rc, ctx) == committed, "replay modified committed state")

        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=3, value="five", event_id="evt-a5", sequence_no=5,
        )
        p3 = d25.fetch_page(stream, wc, ctx, cursor=p2["next_cursor"], page_size=2)
        snap3 = d25.fetch_snapshot(stream, wc, ctx)
        before_refresh = _dump_scope(rc, ctx)
        original_refresh = d25._refresh_receiver_audit_checkpoint
        try:
            def fail_request(*args: Any, **kwargs: Any) -> None:
                raise d25._RequestError("schema_validation_failed", 400, False)

            d25._refresh_receiver_audit_checkpoint = fail_request
            _expect_apply_failure(receiver, rc, ctx, p3)
            _expect(
                _dump_scope(rc, ctx) == before_refresh
                and len(d25._WRITE_TX_REGISTRY) == 0
                and d27._sidecars_absent(receiver["path"]),
                "refresh request failure did not rollback page",
            )
            summary["refresh_failures_rolled_back"] += 1

            def fail_internal(*args: Any, **kwargs: Any) -> None:
                raise RuntimeError("secret-refresh-marker")

            d25._refresh_receiver_audit_checkpoint = fail_internal
            failed_snapshot = _expect_apply_failure(
                receiver, rc, ctx, snap3["snapshot"], snapshot=True
            )
            _expect(
                "secret-refresh-marker" not in json.dumps(failed_snapshot)
                and _dump_scope(rc, ctx) == before_refresh
                and len(d25._WRITE_TX_REGISTRY) == 0
                and d27._sidecars_absent(receiver["path"]),
                "refresh internal failure leaked or left partial state",
            )
            summary["refresh_failures_rolled_back"] += 1
        finally:
            d25._refresh_receiver_audit_checkpoint = original_refresh

        rc2 = d25.open_connection(receiver)
        try:
            applied_p3 = d25.apply_page(receiver, rc2, ctx, p3)
            _expect(
                applied_p3["ok"] is True and applied_p3["applied"] == 1,
                "other connection could not continue",
            )
            summary["new_connection_continuations"] += 1
        finally:
            d25.close_connection(rc2)

        caller = d25.open_connection(receiver)
        try:
            caller.execute("BEGIN")
            caller.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            for item, is_snapshot in ((p3, False), (snap3["snapshot"], True)):
                try:
                    if is_snapshot:
                        d25.apply_snapshot(receiver, caller, ctx, item)
                    else:
                        d25.apply_page(receiver, caller, ctx, item)
                except d25.PaginationSafetyError:
                    pass
                else:
                    raise ReceiverAuditError("caller transaction not rejected")
                summary["caller_transaction_guards"] += 1
                _expect(caller.in_transaction, "caller transaction rolled back")
        finally:
            if caller.in_transaction:
                caller.execute("ROLLBACK")
            d25.close_connection(caller)

        snap_applied = d25.apply_snapshot(receiver, rc, ctx, snap3["snapshot"])
        _expect(snap_applied["ok"] is True, "continuation snapshot failed")
        counts = _receiver_counts(rc, ctx)
        _expect(
            counts == (1, 2, 5, 1)
            and d25.entity_state(receiver, rc, ctx, "ent-a")["value"] == "five",
            "continuation final rows mismatch",
        )
        summary["final_projection_rows"] = counts[1]
        summary["final_dedup_rows"] = counts[2]
        summary["final_checkpoint_rows"] = counts[3]
        checks["fault_hook_error_and_interrupt_rollback_data_and_checkpoint"] = True
        checks["response_loss_commit_reopen_replay_audited"] = True
        checks["checkpoint_refresh_failure_rolls_back_entire_transaction"] = True
        checks["other_connection_continues_after_refresh_failure"] = True
        checks["caller_transactions_rejected_without_rollback"] = True
        checks["continuation_snapshot_and_pages_projection_matches"] = True
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "receiver_apply_replay_cleanup_and_generation_switch":
        return bool(
            summary["initial_pages_applied"] == 2
            and summary["replays_verified"] == 3
            and summary["snapshot_applications"] == 3
            and summary["snapshot_replays"] == 1
            and summary["duplicate_events_skipped"] == 1
            and summary["incremental_pages_applied"] == 2
            and summary["legal_old_history_preserved"] == 1
            and summary["generation_switches"] == 1
            and summary["final_projection_rows"] == 1
            and summary["final_dedup_rows"] == 1
            and summary["final_checkpoint_rows"] == 1
        )
    if name == "receiver_corruption_rejected_without_refresh_and_external_restore":
        return bool(
            summary["corruption_cases_rejected"] == 8
            and summary["projection_failures_detected"] == 3
            and summary["dedup_history_failures_detected"] == 2
            and summary["cursor_sync_failures_detected"] == 1
            and summary["checkpoint_failures_detected"] == 1
            and summary["overlimit_or_type_failures_detected"] == 1
            and summary["snapshot_overwrite_prevented"] == 8
            and summary["cross_scope_integrity_checks"] == 8
            and summary["external_restore_resumed_pages"] == 1
            and summary["external_restore_resumed_snapshots"] == 1
            and summary["restored_projection_rows"] == 2
            and summary["restored_dedup_rows"] == 6
        )
    if name == "receiver_scope_isolation_refresh_failure_interrupt_and_cleanup":
        return bool(
            summary["fault_interruptions_rolled_back"] == 4
            and summary["response_loss_commits"] == 1
            and summary["response_loss_replays"] == 1
            and summary["refresh_failures_rolled_back"] == 2
            and summary["caller_transaction_guards"] == 2
            and summary["new_connection_continuations"] == 1
            and summary["final_projection_rows"] == 2
            and summary["final_dedup_rows"] == 5
            and summary["final_checkpoint_rows"] == 1
        )
    return False


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    }


def validate_receiver_audit_report(report: Any) -> None:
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
        raise ReceiverAuditError("report fields invalid")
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
        raise ReceiverAuditError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise ReceiverAuditError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise ReceiverAuditError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise ReceiverAuditError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise ReceiverAuditError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise ReceiverAuditError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if not d25._is_nonneg_int(summary[key]):
                raise ReceiverAuditError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise ReceiverAuditError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise ReceiverAuditError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise ReceiverAuditError("report cleanup invalid")
    if report["status"] != (
        "ok" if all_passed and cleanup["workspace_removed"] else "failed"
    ):
        raise ReceiverAuditError("report status mismatch")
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
        raise ReceiverAuditError("report contains raw content or path")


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


def run_receiver_audit_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        ("receiver_apply_replay_cleanup_and_generation_switch", _scenario_flow),
        ("receiver_corruption_rejected_without_refresh_and_external_restore", _scenario_corruptions),
        ("receiver_scope_isolation_refresh_failure_interrupt_and_cleanup", _scenario_boundaries),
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
    validate_receiver_audit_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_receiver_audit_drill.py",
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
            "D29 接收端本地一致性审计演练；仅本地自建合成工作区，"
            "无外部路径或任意命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D29 接收端审计 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D29 专项单元测试"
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
                "test_receiver_audit_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_receiver_audit_drill()
    except Exception:
        report = _failure_report()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
