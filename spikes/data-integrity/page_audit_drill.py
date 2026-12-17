#!/usr/bin/env python3
"""D28 增量分页源端一致性审计演练（仅本地合成夹具）。

直接加固 D25 真实 fetch_page：在 D26 同一读事务内复用 D27 全流审计
（账本/事件/规范 payload/投影/水位/代次/校验点），再从已审计的同一行集
切片签发 page/cursor；首页、中间页、尾部空页、重复读取、清理后增量均
不能绕过本页之外的源损坏。失败稳定返回 resync_required+snapshot_required
（或固定安全错误），无 page/events/next_cursor/绑定、不推进接收端、不改源
或刷新证据。仅合成小表，不另造协议或签发函数。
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

REPORT_FORMAT = "u-aetheria.page-audit-report-v1"
REPORT_VERSION = 1
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
SCENARIO_NAMES = (
    "page_flow_duplicates_cleanup_and_incremental",
    "expanded_page_audit_detects_local_bypass_corruptions",
    "page_isolation_concurrency_interrupt_and_cleanup_boundaries",
)
SCENARIO_CHECKS = {
    "page_flow_duplicates_cleanup_and_incremental": (
        "first_middle_tail_and_repeated_pages_match_audited_view",
        "duplicate_events_and_tombstones_apply_without_extra_effect",
        "cleanup_old_cursor_resync_snapshot_and_incremental_pages",
        "corrupted_out_of_page_row_after_cleanup_rejected",
        "receiver_projection_matches_independent_rows",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "expanded_page_audit_detects_local_bypass_corruptions": (
        "payload_hash_and_identity_metadata_corruptions_rejected_for_page_and_snapshot",
        "history_ledger_projection_and_checkpoint_corruptions_rejected",
        "watermark_and_generation_corruptions_rejected_without_page_or_source_refresh",
        "out_of_page_gap_rejected_without_page_or_receiver_advance",
        "restored_stream_pages_snapshot_and_receiver_unchanged",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "page_isolation_concurrency_interrupt_and_cleanup_boundaries": (
        "empty_stream_pages_and_snapshot_repeated_reads_audited",
        "multi_scope_cleanup_incremental_and_isolation_under_corruption",
        "read_hook_error_and_interrupt_release_locks_without_pages",
        "caller_transaction_rejected_without_rollback",
        "paused_reader_old_view_blocks_writer_then_new_pages_audited",
        "no_lock_journal_registration_or_sidecar_residue",
        "receiver_projection_matches_actual_rows",
        "source_anchors_protected",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "page_flow_duplicates_cleanup_and_incremental": (
        "valid_pages_accepted",
        "repeated_pages_matched",
        "tail_empty_pages_accepted",
        "duplicate_events_applied_without_extra_effect",
        "cleanup_resync_rejections",
        "snapshot_recoveries",
        "out_of_page_after_cleanup_rejections",
        "incremental_pages_applied",
        "receiver_projection_rows",
        "receiver_dedup_rows",
    ),
    "expanded_page_audit_detects_local_bypass_corruptions": (
        "corruption_cases_rejected",
        "payload_hash_failures_detected",
        "event_identity_or_metadata_failures_detected",
        "history_ledger_failures_detected",
        "projection_failures_detected",
        "checkpoint_failures_detected",
        "watermark_failures_detected",
        "generation_failures_detected",
        "out_of_page_gap_failures_detected",
        "snapshot_path_failures",
        "restored_resume_pages",
        "restored_resume_snapshots",
    ),
    "page_isolation_concurrency_interrupt_and_cleanup_boundaries": (
        "empty_pages_accepted",
        "empty_snapshots_accepted",
        "isolated_scope_pages_applied",
        "cross_scope_corruptions_detected",
        "isolated_scope_pages_after_corruption",
        "read_interruptions_released",
        "caller_guard_rejections",
        "concurrent_old_view_pages",
        "busy_writer_rejections",
        "retry_commits",
        "new_page_requests",
        "receiver_projection_rows",
        "receiver_dedup_rows",
    ),
}
FIXED_LIMITS = [
    "page_audit_synthetic_local_fixture_only",
    "extra_full_retained_scan_per_page_not_production_performance_policy",
    "does_not_cover_coordinated_whole_store_rewrite_or_auto_repair",
    "reports_never_include_raw_content_ids_keys_paths_sql_or_errors",
]
PAGE_ERROR_KEYS = {"ok", "code", "http_status", "retryable", "snapshot_required"}
PAGE_OK_FIELDS = {
    "ok",
    "code",
    "http_status",
    "retryable",
    "server_instance_id",
    "instance_generation",
    "events",
    "next_cursor",
    "has_more",
    "page_size",
    "deletion_watermark",
    "page_binding",
}


class PageAuditError(Exception):
    """D28 公共脱敏错误基类（不携带原始数据或异常文本）。"""


def _expect(condition: Any, message: str) -> None:
    if condition is not True:
        raise PageAuditError(message)


def _new_scenario(name: str) -> tuple[dict[str, bool], dict[str, int]]:
    return (
        {key: False for key in SCENARIO_CHECKS[name]},
        {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    )


def _ctx_params(instance: str, auth: dict[str, Any]) -> tuple[Any, ...]:
    return (
        instance,
        auth["owner_id"],
        auth["character_id"],
        auth["pairing_id"],
        auth["stream_scope"],
    )


def _expect_page_rejected(
    stream: dict[str, Any],
    conn: sqlite3.Connection,
    context: dict[str, Any],
    *,
    cursor: Any = None,
    page_size: int = 2,
) -> None:
    digest_before = d27._file_digest(stream["path"])
    result = d25.fetch_page(
        stream, conn, context, cursor=cursor, page_size=page_size
    )
    digest_after = d27._file_digest(stream["path"])
    _expect(
        type(result) is dict
        and result.get("ok") is False
        and result.get("code") == "resync_required"
        and result.get("snapshot_required") is True
        and set(result) <= PAGE_ERROR_KEYS
        and digest_before == digest_after
        and not conn.in_transaction
        and d27._sidecars_absent(stream["path"]),
        "page audit rejection not stable or leaked page fields",
    )


def _expect_page_safety_failure(
    stream: dict[str, Any],
    conn: sqlite3.Connection,
    context: dict[str, Any],
    *,
    cursor: Any = None,
    page_size: int = 2,
) -> None:
    digest_before = d27._file_digest(stream["path"])
    try:
        d25.fetch_page(
            stream, conn, context, cursor=cursor, page_size=page_size
        )
    except d25.PaginationSafetyError:
        pass
    else:
        raise PageAuditError("page safety corruption not rejected")
    _expect(
        d27._file_digest(stream["path"]) == digest_before
        and not conn.in_transaction
        and d27._sidecars_absent(stream["path"]),
        "page safety rejection not read-only or left transaction",
    )


def _expect_snapshot_rejected(
    stream: dict[str, Any],
    conn: sqlite3.Connection,
    context: dict[str, Any],
    *,
    safety: bool = False,
) -> str:
    if safety:
        d27._expect_snapshot_safety_failure(stream, conn, context)
        return "safety"
    return d27._expect_snapshot_failure(
        stream,
        conn,
        context,
        expected_codes=("schema_validation_failed", "event_conflict", "payload_too_large"),
    )


def _receiver_rows(
    conn: sqlite3.Connection, auth: dict[str, Any]
) -> tuple[int, int, int]:
    rows = conn.execute(
        "SELECT COUNT(*) FROM projection_entities WHERE owner_id=? "
        "AND character_id=? AND pairing_id=? AND stream_scope=?",
        (auth["owner_id"], auth["character_id"], auth["pairing_id"], auth["stream_scope"]),
    ).fetchone()[0]
    dedup = conn.execute(
        "SELECT COUNT(*) FROM event_dedup WHERE owner_id=? AND character_id=? "
        "AND pairing_id=? AND stream_scope=?",
        (auth["owner_id"], auth["character_id"], auth["pairing_id"], auth["stream_scope"]),
    ).fetchone()[0]
    state = conn.execute(
        "SELECT COUNT(*) FROM sync_state WHERE owner_id=? AND character_id=? "
        "AND pairing_id=? AND stream_scope=?",
        (auth["owner_id"], auth["character_id"], auth["pairing_id"], auth["stream_scope"]),
    ).fetchone()[0]
    return int(rows), int(dedup), int(state)


def _scenario_page_flow(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "page_flow_duplicates_cleanup_and_incremental"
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
        instance, _ = d27._stream_instance(wc)
        params = _ctx_params(instance, ctx)
        d27._seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-bdel", "entity.deleted", "ent-b", 2, None),
                ("evt-bdel2", "entity.deleted", "ent-b", 3, None),
                ("evt-a3", "entity.upsert", "ent-a", 3, "four"),
            ],
        )
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        _expect(
            p1["ok"] is True and [e["sequence_no"] for e in p1["events"]] == [1, 2]
            and p1["has_more"] is True and set(p1) == PAGE_OK_FIELDS,
            "first page mismatch",
        )
        summary["valid_pages_accepted"] += 1
        p2 = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        _expect(
            p2["ok"] is True and [e["sequence_no"] for e in p2["events"]] == [3, 4]
            and p2["has_more"] is True,
            "middle page duplicate mismatch",
        )
        summary["valid_pages_accepted"] += 1
        p2_repeat = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        _expect(p2_repeat == p2, "repeated page differs")
        summary["valid_pages_accepted"] += 1
        summary["repeated_pages_matched"] += 1
        p3 = d25.fetch_page(stream, wc, ctx, cursor=p2["next_cursor"], page_size=2)
        _expect(
            p3["ok"] is True and [e["sequence_no"] for e in p3["events"]] == [5, 6],
            "tombstone middle page mismatch",
        )
        summary["valid_pages_accepted"] += 1
        p4 = d25.fetch_page(stream, wc, ctx, cursor=p3["next_cursor"], page_size=2)
        _expect(
            p4["ok"] is True and [e["sequence_no"] for e in p4["events"]] == [7]
            and p4["has_more"] is False,
            "tail page mismatch",
        )
        summary["valid_pages_accepted"] += 1
        p5 = d25.fetch_page(stream, wc, ctx, cursor=p4["next_cursor"], page_size=2)
        _expect(
            p5["ok"] is True and p5["events"] == [] and p5["has_more"] is False
            and p5["next_cursor"] == p4["next_cursor"],
            "empty tail page mismatch",
        )
        summary["valid_pages_accepted"] += 1
        summary["tail_empty_pages_accepted"] += 1
        duplicate_total = 0
        for page in (p1, p2, p3, p4):
            apply = d25.apply_page(receiver, rc, ctx, page)
            _expect(apply["ok"] is True, "page apply failed")
            duplicate_total += apply["duplicates"]
        _expect(
            duplicate_total == 1
            and _receiver_rows(rc, ctx) == (2, 6, 1)
            and d25.entity_state(receiver, rc, ctx, "ent-a")["version"] == 3
            and d25.entity_state(receiver, rc, ctx, "ent-b")["state"] == "deleted",
            "duplicate or tombstone projection mismatch",
        )
        summary["duplicate_events_applied_without_extra_effect"] += 1

        d25.set_deletion_watermark(stream, wc, ctx, 3, purge_events=True)
        _expect_page_rejected(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        summary["cleanup_resync_rejections"] += 1
        snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            snap["ok"] is True
            and snap["snapshot"]["captured_sequence_no"] == 7
            and snap["snapshot"]["deletion_watermark"] == 3,
            "snapshot after cleanup failed",
        )
        _expect(d25.apply_snapshot(receiver, rc, ctx, snap["snapshot"])["ok"] is True, "snapshot apply failed")
        summary["snapshot_recoveries"] += 1

        saved4 = d27._event_row(wc, instance, ctx, 4)
        swapped = d25._canonical_bytes(
            {"entity_id": "ent-a", "version": 9, "value": "swapped"}
        ).decode("utf-8")
        swapped_hash = d25._payload_hash(
            {"entity_id": "ent-a", "version": 9, "value": "swapped"}
        )
        wc.execute(
            "UPDATE stream_events SET payload_json=?,payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=4",
            (swapped, swapped_hash) + params,
        )
        _expect_page_rejected(stream, wc, ctx, cursor=snap["snapshot"]["next_cursor"], page_size=2)
        _expect_snapshot_rejected(stream, wc, ctx)
        summary["out_of_page_after_cleanup_rejections"] += 1
        wc.execute(
            "UPDATE stream_events SET payload_json=?,payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=4",
            (saved4[8], saved4[9]) + params,
        )
        tail_after_cleanup = d25.fetch_page(
            stream, wc, ctx, cursor=snap["snapshot"]["next_cursor"], page_size=2
        )
        _expect(
            tail_after_cleanup["ok"] is True and tail_after_cleanup["events"] == [],
            "cleanup tail page failed after restore",
        )
        summary["valid_pages_accepted"] += 1
        summary["tail_empty_pages_accepted"] += 1
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=4, value="five", event_id="evt-a8", sequence_no=8,
        )
        inc = d25.fetch_page(
            stream, wc, ctx, cursor=snap["snapshot"]["next_cursor"], page_size=2
        )
        _expect(
            inc["ok"] is True and [e["sequence_no"] for e in inc["events"]] == [8]
            and inc["deletion_watermark"] == 3,
            "incremental page after cleanup failed",
        )
        summary["valid_pages_accepted"] += 1
        _expect(d25.apply_page(receiver, rc, ctx, inc)["ok"] is True, "incremental apply failed")
        summary["incremental_pages_applied"] += 1
        rows, dedup, state = _receiver_rows(rc, ctx)
        _expect(
            (rows, dedup, state) == (2, 7, 1)
            and d25.entity_state(receiver, rc, ctx, "ent-a")["value"] == "five",
            "final receiver rows mismatch",
        )
        summary["receiver_projection_rows"] = rows
        summary["receiver_dedup_rows"] = dedup
        checks["first_middle_tail_and_repeated_pages_match_audited_view"] = True
        checks["duplicate_events_and_tombstones_apply_without_extra_effect"] = True
        checks["cleanup_old_cursor_resync_snapshot_and_incremental_pages"] = True
        checks["corrupted_out_of_page_row_after_cleanup_rejected"] = True
        checks["receiver_projection_matches_independent_rows"] = True
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_corruptions(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "expanded_page_audit_detects_local_bypass_corruptions"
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
        d27._seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
            ],
        )
        instance, _ = d27._stream_instance(wc)
        params = _ctx_params(instance, ctx)
        base_page = d25.fetch_page(stream, wc, ctx, page_size=2)
        _expect(base_page["ok"] is True, "baseline page failed")
        _expect(d25.apply_page(receiver, rc, ctx, base_page)["ok"] is True, "baseline apply failed")
        receiver_digest = d27._file_digest(receiver["path"])
        receiver_before = _receiver_rows(rc, ctx)
        saved_event = d27._event_row(wc, instance, ctx, 4)
        saved_entity = d27._entity_row(wc, instance, ctx, "ent-a")
        saved_cp = d27._checkpoint_row(wc, instance, ctx)
        saved_ledger_hash = wc.execute(
            "SELECT payload_hash FROM stream_event_identities WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-b2'",
            params,
        ).fetchone()[0]
        saved_stream = wc.execute(
            "SELECT instance_generation,deletion_watermark FROM stream_streams "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=?",
            params,
        ).fetchone()

        def restore_event(row: tuple[Any, ...]) -> None:
            d27._insert_event_row(wc, instance, ctx, row) if not wc.execute(
                "SELECT 1 FROM stream_events WHERE server_instance_id=? AND owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=?",
                params + (row[0],),
            ).fetchone() else None
            wc.execute(
                "UPDATE stream_events SET event_id=?,event_type=?,source_principal_id=?,"
                "source_instance_id=?,permission_version=?,occurred_at=?,received_at=?,"
                "payload_json=?,payload_hash=? WHERE server_instance_id=? AND owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=?",
                row[1:] + params + (row[0],),
            )

        def check_corruptions(categories: tuple[str, ...], safety: bool = False) -> None:
            _expect_page_rejected(stream, wc, ctx, page_size=2)
            _expect_snapshot_rejected(stream, wc, ctx, safety=safety)
            summary["corruption_cases_rejected"] += 1
            summary["snapshot_path_failures"] += 1
            for key in categories:
                summary[key] += 1

        # Payload and hash replaced together with another valid pair outside the page.
        swapped_payload = d25._canonical_bytes(
            {"entity_id": "ent-b", "version": 9, "value": "valid-pair"}
        ).decode("utf-8")
        swapped_hash = d25._payload_hash(
            {"entity_id": "ent-b", "version": 9, "value": "valid-pair"}
        )
        wc.execute(
            "UPDATE stream_events SET payload_json=?,payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=4",
            (swapped_payload, swapped_hash) + params,
        )
        check_corruptions(("payload_hash_failures_detected",))
        wc.execute(
            "UPDATE stream_events SET payload_json=?,payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=4",
            (saved_event[8], saved_event[9]) + params,
        )
        # Event id replacement.
        wc.execute(
            "UPDATE stream_events SET event_id='evt-b2b' WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=4",
            params,
        )
        check_corruptions(("event_identity_or_metadata_failures_detected",))
        restore_event(saved_event)
        # Format-valid permission version metadata.
        wc.execute(
            "UPDATE stream_events SET permission_version=7 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=4",
            params,
        )
        check_corruptions(("event_identity_or_metadata_failures_detected",))
        restore_event(saved_event)
        # History ledger corruption outside the page.
        wc.execute(
            "UPDATE stream_event_identities SET payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-b2'",
            ("f" * 64,) + params,
        )
        check_corruptions(("history_ledger_failures_detected",))
        wc.execute(
            "UPDATE stream_event_identities SET payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-b2'",
            (saved_ledger_hash,) + params,
        )
        # Snapshot final-state regression to an older valid-hash version.
        old_hash = d25._payload_hash({"entity_id": "ent-a", "version": 1, "value": "one"})
        wc.execute(
            "UPDATE stream_snapshot_entities SET version=1,state='active',value='one',"
            "last_event_id='evt-a1',last_sequence_no=1,last_event_type='entity.upsert',"
            "last_payload_hash=? WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            (old_hash,) + params,
        )
        check_corruptions(("projection_failures_detected",))
        wc.execute(
            "UPDATE stream_snapshot_entities SET version=?,state=?,value=?,"
            "last_event_id=?,last_sequence_no=?,last_event_type=?,last_payload_hash=? "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            saved_entity[1:] + params,
        )
        # Checkpoint corruption.
        d27._set_checkpoint_digest(wc, instance, ctx, "0" * 64)
        check_corruptions(("checkpoint_failures_detected",))
        d27._set_checkpoint_digest(wc, instance, ctx, str(saved_cp[4]))
        # Watermark metadata corruption.
        wc.execute(
            "UPDATE stream_streams SET deletion_watermark=2 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        check_corruptions(("watermark_failures_detected",))
        wc.execute(
            "UPDATE stream_streams SET deletion_watermark=0 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        # Stream row generation corruption (fixed safety failure, snapshot too).
        wc.execute(
            "UPDATE stream_streams SET instance_generation=9 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        _expect_page_safety_failure(stream, wc, ctx, page_size=2)
        _expect_snapshot_rejected(stream, wc, ctx, safety=True)
        summary["corruption_cases_rejected"] += 1
        summary["snapshot_path_failures"] += 1
        summary["generation_failures_detected"] += 1
        wc.execute(
            "UPDATE stream_streams SET instance_generation=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            (saved_stream[0],) + params,
        )
        # Out-of-page missing row.
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=4",
            params,
        )
        check_corruptions(("out_of_page_gap_failures_detected",))
        d27._insert_event_row(wc, instance, ctx, saved_event)
        # Restored stream resumes both page and snapshot without auto repair side effects.
        restored_page = d25.fetch_page(stream, wc, ctx, page_size=2)
        _expect(restored_page["ok"] is True and restored_page["events"] == base_page["events"], "restored page failed")
        summary["restored_resume_pages"] += 1
        restored_snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(restored_snap["ok"] is True and restored_snap["snapshot"]["captured_sequence_no"] == 4, "restored snapshot failed")
        summary["restored_resume_snapshots"] += 1
        _expect(
            _receiver_rows(rc, ctx) == receiver_before
            and d27._file_digest(receiver["path"]) == receiver_digest,
            "receiver advanced or changed during failed audits",
        )
        checks["payload_hash_and_identity_metadata_corruptions_rejected_for_page_and_snapshot"] = True
        checks["history_ledger_projection_and_checkpoint_corruptions_rejected"] = True
        checks["watermark_and_generation_corruptions_rejected_without_page_or_source_refresh"] = True
        checks["out_of_page_gap_rejected_without_page_or_receiver_advance"] = True
        checks["restored_stream_pages_snapshot_and_receiver_unchanged"] = True
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_boundaries(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "page_isolation_concurrency_interrupt_and_cleanup_boundaries"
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
        empty_page = d25.fetch_page(stream, wc, ctx, page_size=2)
        _expect(
            empty_page["ok"] is True and empty_page["events"] == []
            and empty_page["has_more"] is False and set(empty_page) == PAGE_OK_FIELDS,
            "empty stream page failed",
        )
        _expect(
            d25.fetch_page(stream, wc, ctx, page_size=2) == empty_page,
            "empty stream repeated page differs",
        )
        summary["empty_pages_accepted"] += 2
        empty_snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            empty_snap["ok"] is True
            and empty_snap["snapshot"]["captured_sequence_no"] == 0
            and empty_snap["snapshot"]["entities"] == []
            and empty_snap["snapshot"]["event_ledger"] == [],
            "empty stream snapshot failed",
        )
        summary["empty_snapshots_accepted"] += 1
        d27._seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
            ],
        )
        d27._seed(
            stream, wc, profile,
            [
                ("evt-p1", "entity.upsert", "ent-p", 1, "p-one"),
                ("evt-p2", "entity.upsert", "ent-p", 2, "p-two"),
            ],
        )
        instance, _ = d27._stream_instance(wc)
        params = _ctx_params(instance, ctx)
        d25.set_deletion_watermark(stream, wc, profile, 1, purge_events=True)
        profile_snap = d25.fetch_snapshot(stream, wc, profile)
        _expect(
            profile_snap["ok"] is True
            and profile_snap["snapshot"]["captured_sequence_no"] == 2
            and profile_snap["snapshot"]["deletion_watermark"] == 1,
            "profile snapshot after cleanup failed",
        )
        d25.append_event(
            stream, wc, profile, event_type="entity.upsert", entity_id="ent-p",
            version=3, value="p-three", event_id="evt-p3", sequence_no=3,
        )
        profile_page = d25.fetch_page(
            stream, wc, profile, cursor=profile_snap["snapshot"]["next_cursor"], page_size=2
        )
        _expect(
            profile_page["ok"] is True
            and [e["sequence_no"] for e in profile_page["events"]] == [3],
            "profile incremental page failed",
        )
        _expect(d25.apply_snapshot(receiver, rc, profile, profile_snap["snapshot"])["ok"] is True, "profile snapshot apply failed")
        _expect(d25.apply_page(receiver, rc, profile, profile_page)["ok"] is True, "profile page apply failed")
        summary["isolated_scope_pages_applied"] += 1
        profile_snap_after = d25.fetch_snapshot(stream, wc, profile)
        profile_receiver_before = _receiver_rows(rc, profile)

        saved4 = d27._event_row(wc, instance, ctx, 4)
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=4",
            params,
        )
        _expect_page_rejected(stream, wc, ctx, page_size=2)
        _expect_snapshot_rejected(stream, wc, ctx)
        _expect(
            d25.fetch_snapshot(stream, wc, profile) == profile_snap_after
            and d25.fetch_page(
                stream, wc, profile,
                cursor=profile_snap["snapshot"]["next_cursor"], page_size=2,
            ) == profile_page
            and _receiver_rows(rc, profile) == profile_receiver_before,
            "main corruption leaked into profile scope",
        )
        summary["cross_scope_corruptions_detected"] += 1
        summary["isolated_scope_pages_after_corruption"] += 1
        d27._insert_event_row(wc, instance, ctx, saved4)

        def read_error(stage: str) -> None:
            if stage == "after_events":
                raise RuntimeError("secret-page-error")

        try:
            d25.fetch_page(stream, wc, ctx, page_size=2, read_hook=read_error)
        except d25.PaginationSafetyError:
            pass
        else:
            raise PageAuditError("read hook error not raised")
        summary["read_interruptions_released"] += 1
        _expect(
            not wc.in_transaction and d27._sidecars_absent(stream["path"]),
            "read hook error leaked transaction",
        )

        def read_interrupt(stage: str) -> None:
            if stage == "after_state":
                raise KeyboardInterrupt

        try:
            d25.fetch_page(stream, wc, ctx, page_size=2, read_hook=read_interrupt)
        except KeyboardInterrupt:
            pass
        else:
            raise PageAuditError("read hook interrupt not propagated")
        summary["read_interruptions_released"] += 1
        _expect(
            not wc.in_transaction and d27._sidecars_absent(stream["path"]),
            "read hook interrupt leaked transaction",
        )
        caller = d25.open_connection(stream)
        try:
            caller.execute("BEGIN")
            caller.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            try:
                d25.fetch_page(stream, caller, ctx, page_size=2)
            except d25.PaginationSafetyError:
                pass
            else:
                raise PageAuditError("caller transaction not rejected")
            summary["caller_guard_rejections"] += 1
            _expect(caller.in_transaction, "caller transaction rolled back")
        finally:
            if caller.in_transaction:
                caller.execute("ROLLBACK")
            d25.close_connection(caller)

        baseline = d25.fetch_page(stream, wc, ctx, page_size=2)
        _expect(baseline["ok"] is True, "concurrent baseline page failed")
        thread, paused, release, state = d26._spawn_reader(
            stream, ctx, "page", pause_stage="after_state", page_size=2
        )
        try:
            _expect(paused.is_set(), "page reader did not pause")
            exc, elapsed, value = d26._busy_attempt(
                lambda: d25.append_event(
                    stream, wc, ctx, event_type="entity.upsert",
                    entity_id="ent-a", version=3, value="five",
                    event_id="evt-a5", sequence_no=5,
                )
            )
            _expect(
                isinstance(exc, d25.PaginationBusyError)
                and value is None
                and d26.BUSY_WAIT_MIN_SECONDS <= elapsed <= d26.BUSY_WAIT_MAX_SECONDS
                and paused.is_set() and not wc.in_transaction
                and d27._sidecars_absent(stream["path"]),
                "writer not bounded busy during reader page audit",
            )
            summary["busy_writer_rejections"] += 1
        finally:
            done = d26._finish_reader(thread, release, state)
        _expect(
            done.get("error") is None
            and done["result"] == baseline
            and done.get("stages") == [
                "after_cursor_key", "after_instance", "after_state",
                "after_events", "before_return",
            ]
            and done.get("in_transaction_after") is False,
            "paused reader page did not keep single audited view",
        )
        summary["concurrent_old_view_pages"] += 1
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=3, value="five", event_id="evt-a5", sequence_no=5,
        )
        summary["retry_commits"] += 1
        p2_new = d25.fetch_page(stream, wc, ctx, cursor=baseline["next_cursor"], page_size=2)
        _expect(
            p2_new["ok"] is True and [e["sequence_no"] for e in p2_new["events"]] == [3, 4],
            "new middle page after commit failed",
        )
        p3_new = d25.fetch_page(stream, wc, ctx, cursor=p2_new["next_cursor"], page_size=2)
        _expect(
            p3_new["ok"] is True and [e["sequence_no"] for e in p3_new["events"]] == [5],
            "new tail page after commit failed",
        )
        summary["new_page_requests"] += 2
        for page in (baseline, p2_new, p3_new):
            _expect(d25.apply_page(receiver, rc, ctx, page)["ok"] is True, "main page apply failed")
        rows, dedup, state_rows = _receiver_rows(rc, ctx)
        _expect(
            (rows, dedup, state_rows) == (2, 5, 1)
            and d25.entity_state(receiver, rc, ctx, "ent-a")["value"] == "five",
            "final main receiver rows mismatch",
        )
        summary["receiver_projection_rows"] = rows
        summary["receiver_dedup_rows"] = dedup
        _expect(
            not wc.in_transaction and len(d25._WRITE_TX_REGISTRY) == 0
            and d27._sidecars_absent(stream["path"]),
            "lock registration or sidecar residue",
        )
        checks["empty_stream_pages_and_snapshot_repeated_reads_audited"] = True
        checks["multi_scope_cleanup_incremental_and_isolation_under_corruption"] = True
        checks["read_hook_error_and_interrupt_release_locks_without_pages"] = True
        checks["caller_transaction_rejected_without_rollback"] = True
        checks["paused_reader_old_view_blocks_writer_then_new_pages_audited"] = True
        checks["no_lock_journal_registration_or_sidecar_residue"] = True
        checks["receiver_projection_matches_actual_rows"] = True
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "page_flow_duplicates_cleanup_and_incremental":
        return bool(
            summary["valid_pages_accepted"] == 8
            and summary["repeated_pages_matched"] == 1
            and summary["tail_empty_pages_accepted"] == 2
            and summary["duplicate_events_applied_without_extra_effect"] == 1
            and summary["cleanup_resync_rejections"] == 1
            and summary["snapshot_recoveries"] == 1
            and summary["out_of_page_after_cleanup_rejections"] == 1
            and summary["incremental_pages_applied"] == 1
            and summary["receiver_projection_rows"] == 2
            and summary["receiver_dedup_rows"] == 7
        )
    if name == "expanded_page_audit_detects_local_bypass_corruptions":
        return bool(
            summary["corruption_cases_rejected"] == 9
            and summary["payload_hash_failures_detected"] == 1
            and summary["event_identity_or_metadata_failures_detected"] == 2
            and summary["history_ledger_failures_detected"] == 1
            and summary["projection_failures_detected"] == 1
            and summary["checkpoint_failures_detected"] == 1
            and summary["watermark_failures_detected"] == 1
            and summary["generation_failures_detected"] == 1
            and summary["out_of_page_gap_failures_detected"] == 1
            and summary["snapshot_path_failures"] == 9
            and summary["restored_resume_pages"] == 1
            and summary["restored_resume_snapshots"] == 1
        )
    if name == "page_isolation_concurrency_interrupt_and_cleanup_boundaries":
        return bool(
            summary["empty_pages_accepted"] == 2
            and summary["empty_snapshots_accepted"] == 1
            and summary["isolated_scope_pages_applied"] == 1
            and summary["cross_scope_corruptions_detected"] == 1
            and summary["isolated_scope_pages_after_corruption"] == 1
            and summary["read_interruptions_released"] == 2
            and summary["caller_guard_rejections"] == 1
            and summary["concurrent_old_view_pages"] == 1
            and summary["busy_writer_rejections"] == 1
            and summary["retry_commits"] == 1
            and summary["new_page_requests"] == 2
            and summary["receiver_projection_rows"] == 2
            and summary["receiver_dedup_rows"] == 5
        )
    return False


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    }


def validate_page_audit_report(report: Any) -> None:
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
        raise PageAuditError("report fields invalid")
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
        raise PageAuditError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise PageAuditError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise PageAuditError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise PageAuditError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise PageAuditError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise PageAuditError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if not d25._is_nonneg_int(summary[key]):
                raise PageAuditError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise PageAuditError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise PageAuditError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise PageAuditError("report cleanup invalid")
    if report["status"] != (
        "ok" if all_passed and cleanup["workspace_removed"] else "failed"
    ):
        raise PageAuditError("report status mismatch")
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
        raise PageAuditError("report contains raw content or path")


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


def run_page_audit_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        ("page_flow_duplicates_cleanup_and_incremental", _scenario_page_flow),
        ("expanded_page_audit_detects_local_bypass_corruptions", _scenario_corruptions),
        ("page_isolation_concurrency_interrupt_and_cleanup_boundaries", _scenario_boundaries),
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
    validate_page_audit_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_page_audit_drill.py",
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
            "D28 增量分页源端一致性审计演练；仅本地自建合成工作区，"
            "无外部路径或任意命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D28 分页审计 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D28 专项单元测试"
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
                "test_page_audit_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_page_audit_drill()
    except Exception:
        report = _failure_report()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
