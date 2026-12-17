#!/usr/bin/env python3
"""D31 接收库整体回退检测与同步进度对账演练（仅本地合成夹具）。

在接收端以外的受控合成源端库独立表保存每范围最后确认进度的固定大小
摘要/必要元数据（不存原始事件或游标）。D31 受控入口在接收端写事务内先与
既有确认对账，阻止整体回退被后续写入/新快照覆盖；接收提交后再以独立源端
事务重读已提交、D29 审计通过的接收状态单调确认进度；提交与上报不假设跨库
原子性。原有离线 D25 apply_page/apply_snapshot 入口保持不变，仅 D31 入口
具有额外保证。两库协同回退/改写以及无确认区间为明确盲区，不自动修复。
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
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
import snapshot_audit_drill as d27  # noqa: E402
import receiver_audit_drill as d29  # noqa: E402

REPORT_FORMAT = "u-aetheria.progress-reconciliation-report-v1"
REPORT_VERSION = 1
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
PROGRESS_TABLE = "receiver_progress_acks"
ACK_VERSION = "1"
PROGRESS_STATUSES = (
    "confirmed",
    "advanced",
    "initialized",
    "uninitialized",
    "unacknowledged_progress",
    "rollback_detected",
    "state_conflict",
    "ack_corrupt",
    "binding_mismatch",
    "source_boundary_regressed",
    "source_boundary_changed",
    "receiver_state_invalid",
    "progress_unconfirmed",
    "rolled_back",
    "committed_unconfirmed",
    "indeterminate",
    "committed_confirmed",
    "precheck_blocked",
)
SCENARIO_NAMES = (
    "progress_advance_replay_snapshot_and_batch_partial",
    "progress_rollback_ack_corruption_and_safe_stop",
    "progress_scope_isolation_unknown_outcome_and_fault_boundaries",
)
SCENARIO_CHECKS = {
    "progress_advance_replay_snapshot_and_batch_partial": (
        "uninitialized_reconcile_marks_blind_spot",
        "controlled_pages_initialize_and_advance_ack",
        "same_position_replay_and_equivalent_snapshot_accepted_without_rewrite",
        "prefetched_batch_tail_not_confirmed_and_reopen_resumes",
        "final_receiver_rows_and_ack_match_independent_expectation",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "progress_rollback_ack_corruption_and_safe_stop": (
        "ack_corruption_and_state_conflict_rejected_without_overwrite",
        "rolled_back_receiver_passes_d29_but_d31_detects_rollback",
        "rollback_blocks_page_write_and_progress_report",
        "rollback_blocks_new_generation_snapshot_overwrite",
        "external_restore_resumes_and_legal_generation_switch_advances",
        "final_receiver_rows_and_ack_match_expected",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "progress_scope_isolation_unknown_outcome_and_fault_boundaries": (
        "cross_scope_ack_rows_and_receiver_rows_isolated",
        "batch_partial_apply_prefetched_tail_not_confirmed",
        "progress_before_commit_failure_reconciles_and_confirms",
        "progress_after_commit_response_loss_reopens_confirmed",
        "receiver_response_loss_and_progress_interrupt_recover_without_duplicates",
        "caller_transactions_preserved_and_no_lock_residue",
        "cleanup_watermark_snapshot_advances_and_profile_ack_corruption_isolated",
        "final_rows_ack_and_cleanup_ok",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "progress_advance_replay_snapshot_and_batch_partial": (
        "uninitialized_reconciles",
        "initialized_acks",
        "advanced_acks",
        "pages_applied",
        "same_position_replays",
        "equivalent_snapshots",
        "snapshot_replays",
        "confirmed_unchanged",
        "prefetched_tail_not_confirmed",
        "reopen_confirmed",
        "final_projection_rows",
        "final_dedup_rows",
        "final_ack_rows",
        "final_ack_sequence",
    ),
    "progress_rollback_ack_corruption_and_safe_stop": (
        "setup_pages_applied",
        "ack_corruption_detected",
        "state_conflict_detected",
        "ack_not_overwritten_checks",
        "d29_self_audit_passed_on_rollback",
        "rollback_detected",
        "blocked_writes",
        "blocked_reports",
        "snapshot_overwrite_blocked",
        "external_restore_resumed",
        "normal_switch_advances",
        "generation_switches",
        "resumed_pages",
        "final_receiver_projection_rows",
        "final_receiver_dedup_rows",
        "final_ack_generation",
        "final_ack_sequence",
    ),
    "progress_scope_isolation_unknown_outcome_and_fault_boundaries": (
        "initial_pages_applied",
        "prefetched_batch_tail_not_confirmed",
        "reopen_confirmed",
        "progress_before_commit_unconfirmed",
        "unacknowledged_reconciles",
        "recovered_confirmations",
        "progress_after_commit_loss",
        "ack_loss_reconcile_confirmed",
        "receiver_response_loss_recovery",
        "progress_interrupt_recoveries",
        "caller_transaction_guards",
        "cleanup_snapshots_advanced",
        "scope_isolation_checks",
        "profile_ack_corrupt_detected",
        "final_main_ack_sequence",
        "final_main_ack_watermark",
        "final_main_ack_rows",
        "final_receiver_projection_rows",
        "final_receiver_dedup_rows",
    ),
}
FIXED_LIMITS = [
    "synthetic_local_fixture_only_offline_d25_api_unchanged",
    "progress_ack_lives_in_source_store_and_does_not_detect_coordinated_two_store_rollback",
    "no_prior_ack_or_unreported_interval_is_a_marked_detection_blind_spot",
    "no_auto_repair_no_external_protocol_no_production_sla_reports_are_redacted",
]


class ProgressReconciliationError(Exception):
    """D31 公共脱敏错误基类（不携带原始数据或异常文本）。"""


def _expect(condition: Any, message: str) -> None:
    if condition is not True:
        raise ProgressReconciliationError(message)


def _new_scenario(name: str) -> tuple[dict[str, bool], dict[str, int]]:
    return (
        {key: False for key in SCENARIO_CHECKS[name]},
        {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    )


class _ProgressFailure(Exception):
    def __init__(
        self,
        status: str,
        code: str,
        http_status: int,
        *,
        snapshot_required: bool = False,
        source_view: dict[str, Any] | None = None,
        receiver_progress: dict[str, Any] | None = None,
        acknowledged_progress: dict[str, Any] | None = None,
    ):
        super().__init__(status)
        self.status = status
        self.code = code
        self.http_status = http_status
        self.snapshot_required = snapshot_required
        self.source_view = source_view
        self.receiver_progress = receiver_progress
        self.acknowledged_progress = acknowledged_progress


def _progress_meta(progress: dict[str, Any] | None) -> dict[str, Any] | None:
    if progress is None:
        return None
    return {
        "instance_generation": progress["instance_generation"],
        "last_sequence_no": progress["last_sequence_no"],
        "deletion_watermark": progress["deletion_watermark"],
        "cursor_digest": progress["cursor_digest"],
        "state_digest": progress["state_digest"],
    }


def _source_boundary_public(source: dict[str, Any] | None) -> dict[str, Any] | None:
    if source is None:
        return None
    return {
        "instance_generation": source["instance_generation"],
        "max_sequence_no": source["max_sequence_no"],
        "deletion_watermark": source["deletion_watermark"],
    }


def _result(
    *,
    ok: bool,
    code: str,
    http_status: int,
    status: str,
    safe_to_proceed: bool | None = None,
    changed: bool = False,
    ack_written: bool = False,
    rollback_detected: bool = False,
    detection_blind_spot: bool = False,
    blind_spot_reason: str | None = None,
    unacknowledged_progress: bool = False,
    snapshot_required: bool = False,
    receiver_progress: dict[str, Any] | None = None,
    acknowledged_progress: dict[str, Any] | None = None,
    source_boundary: dict[str, Any] | None = None,
    retryable: bool = False,
) -> dict[str, Any]:
    if safe_to_proceed is None:
        safe_to_proceed = ok
    return {
        "ok": ok,
        "code": code,
        "http_status": http_status,
        "retryable": retryable,
        "safe_to_proceed": safe_to_proceed,
        "status": status,
        "changed": changed,
        "ack_written": ack_written,
        "rollback_detected": rollback_detected,
        "detection_blind_spot": detection_blind_spot,
        "blind_spot_reason": blind_spot_reason,
        "unacknowledged_progress": unacknowledged_progress,
        "snapshot_required": snapshot_required,
        "receiver_progress": _progress_meta(receiver_progress),
        "acknowledged_progress": _progress_meta(acknowledged_progress),
        "source_boundary": _source_boundary_public(source_boundary),
    }


def _failure_result(
    exc: _ProgressFailure,
    *,
    changed: bool = False,
    ack_written: bool = False,
    blind_spot_reason: str | None = None,
) -> dict[str, Any]:
    rollback = exc.status == "rollback_detected"
    return _result(
        ok=False,
        code=exc.code,
        http_status=exc.http_status,
        status=exc.status,
        safe_to_proceed=False,
        changed=changed,
        ack_written=ack_written,
        rollback_detected=rollback,
        detection_blind_spot=blind_spot_reason is not None,
        blind_spot_reason=blind_spot_reason,
        unacknowledged_progress=exc.status == "source_boundary_changed"
        and exc.receiver_progress is not None,
        snapshot_required=exc.snapshot_required,
        receiver_progress=exc.receiver_progress,
        acknowledged_progress=exc.acknowledged_progress,
        source_boundary=exc.source_view,
    )


def _context_error_result(exc: d25._RequestError) -> dict[str, Any]:
    return _result(
        ok=False,
        code=exc.code,
        http_status=exc.http_status,
        status="invalid_context",
        safe_to_proceed=False,
        snapshot_required=exc.snapshot_required,
        retryable=exc.retryable,
    )


def _workspace_digest(meta: dict[str, str]) -> str:
    return hashlib.sha256(
        d25._canonical_bytes(
            {
                "v": 1,
                "workspace_id": meta["workspace_id"],
                "nonce": meta["nonce"],
            }
        )
    ).hexdigest()


def _read_meta(conn: sqlite3.Connection) -> dict[str, str]:
    return {
        "workspace_id": d25._store_meta(conn, "workspace_id"),
        "nonce": d25._store_meta(conn, "nonce"),
        "cursor_key": d25._store_meta(conn, "cursor_key"),
    }


def _read_source_view(conn: sqlite3.Connection, auth: dict[str, Any]) -> dict[str, Any]:
    instance_id, generation = d25._stream_instance(conn)
    max_seq, watermark = d25._stream_state(conn, instance_id, auth)
    return {
        "server_instance_id": instance_id,
        "instance_generation": generation,
        "max_sequence_no": max_seq,
        "deletion_watermark": watermark,
    }


def _cursor_digest(
    cursor_key: str,
    auth: dict[str, Any],
    instance_id: str,
    generation: int,
    sequence_no: int,
    watermark: int,
) -> str:
    token = d25._encode_cursor(
        cursor_key, auth, instance_id, generation, sequence_no, watermark
    )
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _ack_record_digest(
    cursor_key: str,
    auth: dict[str, Any],
    workspace_digest: str,
    server_instance_id: str,
    instance_generation: int,
    last_sequence_no: int,
    deletion_watermark: int,
    cursor_digest: str,
    state_digest: str,
) -> str:
    body = {
        "v": 1,
        "workspace_digest": workspace_digest,
        "owner_id": auth["owner_id"],
        "character_id": auth["character_id"],
        "pairing_id": auth["pairing_id"],
        "stream_scope": auth["stream_scope"],
        "ack_version": ACK_VERSION,
        "server_instance_id": server_instance_id,
        "instance_generation": instance_generation,
        "last_sequence_no": last_sequence_no,
        "deletion_watermark": deletion_watermark,
        "cursor_digest": cursor_digest,
        "state_digest": state_digest,
    }
    return hmac.new(
        cursor_key.encode("utf-8"),
        d25._canonical_bytes(body),
        hashlib.sha256,
    ).hexdigest()


def _read_ack(
    conn: sqlite3.Connection,
    auth: dict[str, Any],
    workspace_digest: str,
    cursor_key: str,
    source_view: dict[str, Any],
) -> dict[str, Any] | None:
    params = d29._scope_params(auth)
    try:
        rows = conn.execute(
            "SELECT workspace_digest,owner_id,character_id,pairing_id,"
            "stream_scope,ack_version,server_instance_id,instance_generation,"
            "last_sequence_no,deletion_watermark,cursor_digest,state_digest,"
            "ack_digest FROM "
            f"{PROGRESS_TABLE} WHERE owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? ORDER BY workspace_digest",
            params,
        ).fetchall()
    except sqlite3.Error:
        raise _ProgressFailure(
            "ack_corrupt",
            "progress_ack_corrupt",
            409,
            source_view=source_view,
        ) from None
    if not rows:
        return None
    if len(rows) != 1:
        raise _ProgressFailure(
            "ack_corrupt",
            "progress_ack_corrupt",
            409,
            source_view=source_view,
        )
    row = rows[0]
    if type(row) is not tuple or len(row) != 13:
        raise _ProgressFailure(
            "ack_corrupt", "progress_ack_corrupt", 409, source_view=source_view
        )
    (
        row_workspace,
        owner,
        character,
        pairing,
        scope,
        ack_version,
        server_instance_id,
        instance_generation,
        last_sequence_no,
        deletion_watermark,
        cursor_digest,
        state_digest,
        ack_digest,
    ) = row
    if (
        row_workspace != workspace_digest
        or owner != auth["owner_id"]
        or character != auth["character_id"]
        or pairing != auth["pairing_id"]
        or scope != auth["stream_scope"]
        or ack_version != ACK_VERSION
        or type(server_instance_id) is not str
        or not d25.INSTANCE_ID_RE.fullmatch(server_instance_id)
        or type(instance_generation) is not int
        or isinstance(instance_generation, bool)
        or instance_generation < 1
        or instance_generation > d25.SQLITE_INT_MAX
        or type(last_sequence_no) is not int
        or isinstance(last_sequence_no, bool)
        or last_sequence_no < 0
        or last_sequence_no > d25.SQLITE_INT_MAX
        or type(deletion_watermark) is not int
        or isinstance(deletion_watermark, bool)
        or deletion_watermark < 0
        or deletion_watermark > last_sequence_no
        or type(cursor_digest) is not str
        or not d25._is_hex64(cursor_digest)
        or type(state_digest) is not str
        or not d25._is_hex64(state_digest)
        or type(ack_digest) is not str
        or not d25._is_hex64(ack_digest)
    ):
        raise _ProgressFailure(
            "ack_corrupt", "progress_ack_corrupt", 409, source_view=source_view
        )
    expected_cursor_digest = _cursor_digest(
        cursor_key,
        auth,
        server_instance_id,
        instance_generation,
        last_sequence_no,
        deletion_watermark,
    )
    if cursor_digest != expected_cursor_digest:
        raise _ProgressFailure(
            "ack_corrupt", "progress_ack_corrupt", 409, source_view=source_view
        )
    expected_ack_digest = _ack_record_digest(
        cursor_key,
        auth,
        workspace_digest,
        server_instance_id,
        instance_generation,
        last_sequence_no,
        deletion_watermark,
        cursor_digest,
        state_digest,
    )
    if not hmac.compare_digest(ack_digest, expected_ack_digest):
        raise _ProgressFailure(
            "ack_corrupt", "progress_ack_corrupt", 409, source_view=source_view
        )
    return {
        "server_instance_id": server_instance_id,
        "instance_generation": instance_generation,
        "last_sequence_no": last_sequence_no,
        "deletion_watermark": deletion_watermark,
        "cursor_digest": cursor_digest,
        "state_digest": state_digest,
        "workspace_digest": workspace_digest,
    }


def _semantic_state_digest(
    auth: dict[str, Any],
    sync: dict[str, Any],
    cursor_digest: str,
    projections: list[dict[str, Any]],
    dedups: list[dict[str, Any]],
) -> str:
    body = {
        "v": 1,
        "owner_id": auth["owner_id"],
        "character_id": auth["character_id"],
        "pairing_id": auth["pairing_id"],
        "stream_scope": auth["stream_scope"],
        "server_instance_id": sync["server_instance_id"],
        "instance_generation": sync["instance_generation"],
        "last_sequence_no": sync["last_sequence_no"],
        "deletion_watermark": sync["deletion_watermark"],
        "cursor_digest": cursor_digest,
        "projections": [
            {
                "entity_id": row["entity_id"],
                "version": row["version"],
                "state": row["state"],
                "value": row["value"],
                "last_event_id": row["last_event_id"],
                "last_sequence_no": row["last_sequence_no"],
                "last_event_type": row["last_event_type"],
                "last_payload_hash": row["last_payload_hash"],
            }
            for row in projections
        ],
        "dedups": [
            {
                "event_id": row["event_id"],
                "event_type": row["event_type"],
                "payload_hash": row["payload_hash"],
                "sequence_no": row["sequence_no"],
            }
            for row in dedups
        ],
    }
    return hashlib.sha256(d25._canonical_bytes(body)).hexdigest()


def _read_receiver_progress(
    rc: sqlite3.Connection,
    auth: dict[str, Any],
    receiver_cursor_key: str,
    source_view: dict[str, Any],
    ack_meta: dict[str, Any] | None,
) -> dict[str, Any] | None:
    try:
        audit = d25._audit_receiver_scope(
            rc, auth, receiver_cursor_key, verify_checkpoint=True
        )
    except (d25._RequestError, d25.PaginationDrillError):
        raise _ProgressFailure(
            "receiver_state_invalid",
            "receiver_state_invalid",
            409,
            snapshot_required=True,
            source_view=source_view,
            acknowledged_progress=ack_meta,
        ) from None
    if audit.get("empty") is True:
        return None
    sync = audit["sync"]
    canonical = d25._encode_cursor(
        receiver_cursor_key,
        auth,
        sync["server_instance_id"],
        sync["instance_generation"],
        sync["last_sequence_no"],
        sync["deletion_watermark"],
    )
    if sync["cursor"] != canonical:
        raise _ProgressFailure(
            "receiver_state_invalid",
            "receiver_state_invalid",
            409,
            snapshot_required=True,
            source_view=source_view,
            acknowledged_progress=ack_meta,
        )
    state_digest = _semantic_state_digest(
        auth,
        sync,
        audit["cursor_digest"],
        audit["projections"],
        audit["dedups"],
    )
    return {
        "server_instance_id": sync["server_instance_id"],
        "instance_generation": sync["instance_generation"],
        "last_sequence_no": sync["last_sequence_no"],
        "deletion_watermark": sync["deletion_watermark"],
        "cursor": sync["cursor"],
        "cursor_digest": audit["cursor_digest"],
        "state_digest": state_digest,
    }


def _collect_progress(
    stream_handle: dict[str, Any],
    wc: sqlite3.Connection,
    receiver_handle: dict[str, Any],
    rc: sqlite3.Connection,
    auth: dict[str, Any],
    *,
    source_in_tx: bool,
    receiver_in_tx: bool,
) -> dict[str, Any]:
    if not source_in_tx:
        d25._begin_read_transaction(wc)
    source_view: dict[str, Any] | None = None
    try:
        try:
            source_meta = _read_meta(wc)
            source_cursor_key = source_meta["cursor_key"]
            source_view = _read_source_view(wc, auth)
            workspace_digest = _workspace_digest(source_meta)
            ack = _read_ack(
                wc, auth, workspace_digest, source_cursor_key, source_view
            )
        except _ProgressFailure as exc:
            if exc.source_view is None and source_view is not None:
                exc.source_view = source_view
            raise
    finally:
        if not source_in_tx and wc.in_transaction:
            d25._rollback_quietly(wc)
    if not receiver_in_tx:
        d25._begin_read_transaction(rc)
    try:
        try:
            receiver_meta = _read_meta(rc)
            candidate = _read_receiver_progress(
                rc,
                auth,
                receiver_meta["cursor_key"],
                source_view,
                _progress_meta(ack),
            )
        except _ProgressFailure as exc:
            if exc.source_view is None:
                exc.source_view = source_view
            if exc.acknowledged_progress is None:
                exc.acknowledged_progress = _progress_meta(ack)
            raise
    finally:
        if not receiver_in_tx and rc.in_transaction:
            d25._rollback_quietly(rc)
    if (
        receiver_meta["workspace_id"] != source_meta["workspace_id"]
        or receiver_meta["nonce"] != source_meta["nonce"]
        or receiver_meta["cursor_key"] != source_meta["cursor_key"]
    ):
        raise _ProgressFailure(
            "binding_mismatch",
            "progress_binding_mismatch",
            409,
            source_view=source_view,
            receiver_progress=_progress_meta(candidate),
            acknowledged_progress=_progress_meta(ack),
        )
    return {
        "source_meta": source_meta,
        "source_cursor_key": source_cursor_key,
        "source_view": source_view,
        "workspace_digest": workspace_digest,
        "ack": ack,
        "candidate": candidate,
    }


def _validate_candidate_source(
    candidate: dict[str, Any],
    source_view: dict[str, Any],
    auth: dict[str, Any],
    source_cursor_key: str,
    *,
    require_current: bool,
    ack_meta: dict[str, Any] | None = None,
) -> _ProgressFailure | None:
    expected_cursor_digest = _cursor_digest(
        source_cursor_key,
        auth,
        candidate["server_instance_id"],
        candidate["instance_generation"],
        candidate["last_sequence_no"],
        candidate["deletion_watermark"],
    )
    if candidate["cursor_digest"] != expected_cursor_digest:
        return _ProgressFailure(
            "binding_mismatch",
            "progress_binding_mismatch",
            409,
            source_view=source_view,
            receiver_progress=_progress_meta(candidate),
            acknowledged_progress=ack_meta,
        )
    if candidate["instance_generation"] > source_view["instance_generation"]:
        return _ProgressFailure(
            "source_boundary_regressed",
            "source_boundary_regressed",
            409,
            source_view=source_view,
            receiver_progress=_progress_meta(candidate),
            acknowledged_progress=ack_meta,
        )
    if candidate["instance_generation"] == source_view["instance_generation"]:
        if candidate["server_instance_id"] != source_view["server_instance_id"]:
            return _ProgressFailure(
                "binding_mismatch",
                "progress_binding_mismatch",
                409,
                source_view=source_view,
                receiver_progress=_progress_meta(candidate),
                acknowledged_progress=ack_meta,
            )
        if (
            candidate["last_sequence_no"] > source_view["max_sequence_no"]
            or candidate["deletion_watermark"] > source_view["deletion_watermark"]
        ):
            return _ProgressFailure(
                "source_boundary_regressed",
                "source_boundary_regressed",
                409,
                source_view=source_view,
                receiver_progress=_progress_meta(candidate),
                acknowledged_progress=ack_meta,
            )
    if require_current and (
        candidate["instance_generation"] != source_view["instance_generation"]
        or candidate["server_instance_id"] != source_view["server_instance_id"]
        or candidate["deletion_watermark"] != source_view["deletion_watermark"]
        or candidate["last_sequence_no"] > source_view["max_sequence_no"]
    ):
        return _ProgressFailure(
            "source_boundary_changed",
            "source_boundary_changed",
            409,
            snapshot_required=True,
            source_view=source_view,
            receiver_progress=_progress_meta(candidate),
            acknowledged_progress=ack_meta,
        )
    return None


def _validate_ack_source(
    ack: dict[str, Any],
    source_view: dict[str, Any],
    candidate_meta: dict[str, Any] | None = None,
) -> _ProgressFailure | None:
    if ack["instance_generation"] > source_view["instance_generation"]:
        return _ProgressFailure(
            "source_boundary_regressed",
            "source_boundary_regressed",
            409,
            source_view=source_view,
            receiver_progress=candidate_meta,
            acknowledged_progress=_progress_meta(ack),
        )
    if ack["instance_generation"] == source_view["instance_generation"]:
        if ack["server_instance_id"] != source_view["server_instance_id"]:
            return _ProgressFailure(
                "binding_mismatch",
                "progress_binding_mismatch",
                409,
                source_view=source_view,
                receiver_progress=candidate_meta,
                acknowledged_progress=_progress_meta(ack),
            )
        if (
            ack["last_sequence_no"] > source_view["max_sequence_no"]
            or ack["deletion_watermark"] > source_view["deletion_watermark"]
        ):
            return _ProgressFailure(
                "source_boundary_regressed",
                "source_boundary_regressed",
                409,
                source_view=source_view,
                receiver_progress=candidate_meta,
                acknowledged_progress=_progress_meta(ack),
            )
    return None


def _evaluate_progress(
    collected: dict[str, Any],
    auth: dict[str, Any],
    *,
    mode: str,
    blind_spot_context: tuple[bool, str | None] | None = None,
) -> tuple[dict[str, Any], bool]:
    source_view = collected["source_view"]
    source_cursor_key = collected["source_cursor_key"]
    ack = collected["ack"]
    candidate = collected["candidate"]
    cand_meta = _progress_meta(candidate)
    ack_meta = _progress_meta(ack)

    failure = _validate_ack_source(ack, source_view, cand_meta) if ack else None
    if failure is None and candidate is not None:
        failure = _validate_candidate_source(
            candidate,
            source_view,
            auth,
            source_cursor_key,
            require_current=False,
            ack_meta=ack_meta,
        )
    if failure is not None:
        return _failure_result(failure), False

    if ack is None:
        if candidate is None:
            if mode == "confirm":
                return (
                    _result(
                        ok=True,
                        code="ok",
                        http_status=200,
                        status="uninitialized",
                        safe_to_proceed=True,
                        detection_blind_spot=True,
                        blind_spot_reason="no_acknowledged_progress",
                        source_boundary=source_view,
                    ),
                    False,
                )
            return (
                _result(
                    ok=True,
                    code="ok",
                    http_status=200,
                    status="uninitialized",
                    safe_to_proceed=True,
                    detection_blind_spot=True,
                    blind_spot_reason="no_acknowledged_progress",
                    source_boundary=source_view,
                ),
                False,
            )
        if mode == "reconcile":
            return (
                _result(
                    ok=True,
                    code="ok",
                    http_status=200,
                    status="uninitialized",
                    safe_to_proceed=True,
                    detection_blind_spot=True,
                    blind_spot_reason="no_prior_acknowledgment",
                    unacknowledged_progress=True,
                    receiver_progress=cand_meta,
                    source_boundary=source_view,
                ),
                False,
            )
        boundary = _validate_candidate_source(
            candidate,
            source_view,
            auth,
            source_cursor_key,
            require_current=True,
            ack_meta=ack_meta,
        )
        if boundary is not None:
            if blind_spot_context is not None:
                boundary.blind_spot_reason = blind_spot_context[1]
            return _failure_result(boundary, blind_spot_reason="source_boundary_changed"), False
        blind, reason = (
            blind_spot_context
            if blind_spot_context is not None
            else (True, "no_prior_acknowledgment")
        )
        return (
            _result(
                ok=True,
                code="ok",
                http_status=200,
                status="initialized",
                safe_to_proceed=True,
                changed=True,
                ack_written=True,
                detection_blind_spot=blind,
                blind_spot_reason=reason,
                unacknowledged_progress=True,
                receiver_progress=cand_meta,
                acknowledged_progress=cand_meta,
                source_boundary=source_view,
            ),
            True,
        )

    if candidate is None:
        return (
            _failure_result(
                _ProgressFailure(
                    "rollback_detected",
                    "progress_rollback_detected",
                    409,
                    source_view=source_view,
                    acknowledged_progress=ack_meta,
                )
            ),
            False,
        )
    if candidate["instance_generation"] < ack["instance_generation"]:
        return (
            _failure_result(
                _ProgressFailure(
                    "rollback_detected",
                    "progress_rollback_detected",
                    409,
                    source_view=source_view,
                    receiver_progress=cand_meta,
                    acknowledged_progress=ack_meta,
                )
            ),
            False,
        )
    if candidate["instance_generation"] == ack["instance_generation"]:
        if candidate["server_instance_id"] != ack["server_instance_id"]:
            return (
                _failure_result(
                    _ProgressFailure(
                        "state_conflict",
                        "progress_state_conflict",
                        409,
                        source_view=source_view,
                        receiver_progress=cand_meta,
                        acknowledged_progress=ack_meta,
                    )
                ),
                False,
            )
        if (
            candidate["deletion_watermark"] < ack["deletion_watermark"]
            or candidate["last_sequence_no"] < ack["last_sequence_no"]
        ):
            return (
                _failure_result(
                    _ProgressFailure(
                        "rollback_detected",
                        "progress_rollback_detected",
                        409,
                        source_view=source_view,
                        receiver_progress=cand_meta,
                        acknowledged_progress=ack_meta,
                    )
                ),
                False,
            )
        ahead = (
            candidate["deletion_watermark"] > ack["deletion_watermark"]
            or candidate["last_sequence_no"] > ack["last_sequence_no"]
        )
    else:
        ahead = True
    if not ahead:
        if (
            candidate["cursor_digest"] != ack["cursor_digest"]
            or candidate["state_digest"] != ack["state_digest"]
        ):
            return (
                _failure_result(
                    _ProgressFailure(
                        "state_conflict",
                        "progress_state_conflict",
                        409,
                        source_view=source_view,
                        receiver_progress=cand_meta,
                        acknowledged_progress=ack_meta,
                    )
                ),
                False,
            )
        if mode == "reconcile":
            return (
                _result(
                    ok=True,
                    code="ok",
                    http_status=200,
                    status="confirmed",
                    safe_to_proceed=True,
                    receiver_progress=cand_meta,
                    acknowledged_progress=ack_meta,
                    source_boundary=source_view,
                ),
                False,
            )
        boundary = _validate_candidate_source(
            candidate,
            source_view,
            auth,
            source_cursor_key,
            require_current=True,
            ack_meta=ack_meta,
        )
        if boundary is not None:
            return _failure_result(boundary), False
        blind, reason = blind_spot_context if blind_spot_context is not None else (False, None)
        return (
            _result(
                ok=True,
                code="ok",
                http_status=200,
                status="confirmed",
                safe_to_proceed=True,
                detection_blind_spot=blind,
                blind_spot_reason=reason,
                receiver_progress=cand_meta,
                acknowledged_progress=ack_meta,
                source_boundary=source_view,
            ),
            False,
        )
    if mode == "reconcile":
        return (
            _result(
                ok=True,
                code="ok",
                http_status=200,
                status="unacknowledged_progress",
                safe_to_proceed=True,
                detection_blind_spot=True,
                blind_spot_reason="unacknowledged_progress",
                unacknowledged_progress=True,
                receiver_progress=cand_meta,
                acknowledged_progress=ack_meta,
                source_boundary=source_view,
            ),
            False,
        )
    boundary = _validate_candidate_source(
        candidate,
        source_view,
        auth,
        source_cursor_key,
        require_current=True,
        ack_meta=ack_meta,
    )
    if boundary is not None:
        return (
            _failure_result(boundary, blind_spot_reason="source_boundary_changed"),
            False,
        )
    blind, reason = (
        blind_spot_context
        if blind_spot_context is not None
        else (True, "unacknowledged_progress")
    )
    return (
        _result(
            ok=True,
            code="ok",
            http_status=200,
            status="advanced",
            safe_to_proceed=True,
            changed=True,
            ack_written=True,
            detection_blind_spot=blind,
            blind_spot_reason=reason,
            unacknowledged_progress=True,
            receiver_progress=cand_meta,
            acknowledged_progress=cand_meta,
            source_boundary=source_view,
        ),
        True,
    )


def _guard_pair(
    stream: Any,
    stream_conn: Any,
    receiver: Any,
    receiver_conn: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    stream_h = d25._require_idle_store_conn(stream, stream_conn, "stream")
    receiver_h = d25._require_idle_store_conn(receiver, receiver_conn, "receiver")
    return stream_h, receiver_h


def reconcile_progress(
    stream: dict[str, Any],
    stream_conn: sqlite3.Connection,
    receiver: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    context: Any,
) -> dict[str, Any]:
    stream_h, receiver_h = _guard_pair(stream, stream_conn, receiver, receiver_conn)
    try:
        auth = d25.validate_context(context)
    except d25._RequestError as exc:
        return _context_error_result(exc)
    try:
        collected = _collect_progress(
            stream_h,
            stream_conn,
            receiver_h,
            receiver_conn,
            auth,
            source_in_tx=False,
            receiver_in_tx=False,
        )
        result, _ = _evaluate_progress(collected, auth, mode="reconcile")
        return result
    except _ProgressFailure as exc:
        return _failure_result(exc)
    except KeyboardInterrupt:
        raise
    except BaseException:
        return _result(
            ok=False,
            code="progress_unconfirmed",
            http_status=500,
            status="progress_unconfirmed",
            safe_to_proceed=False,
            detection_blind_spot=True,
            blind_spot_reason="reconcile_internal_failure",
        )


def _confirm_failure_after_decision(
    collected: dict[str, Any],
    *,
    ack_written: bool,
    changed: bool,
    reason: str,
) -> dict[str, Any]:
    candidate = collected["candidate"]
    ack = collected["ack"]
    return _result(
        ok=False,
        code="progress_unconfirmed",
        http_status=500,
        status="progress_unconfirmed",
        safe_to_proceed=False,
        changed=changed,
        ack_written=ack_written,
        detection_blind_spot=True,
        blind_spot_reason=reason,
        unacknowledged_progress=True,
        receiver_progress=_progress_meta(candidate),
        acknowledged_progress=_progress_meta(candidate if ack_written else ack),
        source_boundary=collected["source_view"],
    )


def _confirm_core(
    stream: dict[str, Any],
    stream_conn: sqlite3.Connection,
    receiver: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    context: Any,
    *,
    fault_hook: Any = None,
    blind_spot_context: tuple[bool, str | None] | None = None,
) -> dict[str, Any]:
    try:
        auth = d25.validate_context(context)
    except d25._RequestError as exc:
        return _context_error_result(exc)
    try:
        d25._begin_immediate(stream_conn)
        try:
            collected = _collect_progress(
                stream,
                stream_conn,
                receiver,
                receiver_conn,
                auth,
                source_in_tx=True,
                receiver_in_tx=False,
            )
        except _ProgressFailure as exc:
            d25._rollback_quietly(stream_conn)
            return _failure_result(exc)
        result, need_write = _evaluate_progress(
            collected,
            auth,
            mode="confirm",
            blind_spot_context=blind_spot_context,
        )
        if not result["ok"] or not need_write:
            d25._commit_write_transaction(stream_conn)
            return result
        candidate = collected["candidate"]
        assert candidate is not None
        committed = False
        ack_digest = _ack_record_digest(
            collected["source_cursor_key"],
            auth,
            collected["workspace_digest"],
            candidate["server_instance_id"],
            candidate["instance_generation"],
            candidate["last_sequence_no"],
            candidate["deletion_watermark"],
            candidate["cursor_digest"],
            candidate["state_digest"],
        )
        try:
            d25._invoke_hook(fault_hook, "after_compare")
            stream_conn.execute(
                f"INSERT INTO {PROGRESS_TABLE}(workspace_digest,owner_id,"
                "character_id,pairing_id,stream_scope,ack_version,"
                "server_instance_id,instance_generation,last_sequence_no,"
                "deletion_watermark,cursor_digest,state_digest,ack_digest) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(workspace_digest,owner_id,character_id,pairing_id,"
                "stream_scope) DO UPDATE SET ack_version=excluded.ack_version,"
                "server_instance_id=excluded.server_instance_id,"
                "instance_generation=excluded.instance_generation,"
                "last_sequence_no=excluded.last_sequence_no,"
                "deletion_watermark=excluded.deletion_watermark,"
                "cursor_digest=excluded.cursor_digest,"
                "state_digest=excluded.state_digest,"
                "ack_digest=excluded.ack_digest",
                (
                    collected["workspace_digest"],
                    auth["owner_id"],
                    auth["character_id"],
                    auth["pairing_id"],
                    auth["stream_scope"],
                    ACK_VERSION,
                    candidate["server_instance_id"],
                    candidate["instance_generation"],
                    candidate["last_sequence_no"],
                    candidate["deletion_watermark"],
                    candidate["cursor_digest"],
                    candidate["state_digest"],
                    ack_digest,
                ),
            )
            d25._note_write_journal(stream_conn)
            d25._invoke_hook(fault_hook, "before_commit")
            d25._commit_write_transaction(stream_conn)
            committed = True
        except KeyboardInterrupt:
            if not committed and stream_conn.in_transaction:
                d25._rollback_quietly(stream_conn)
            raise
        except d25.PaginationDrillError:
            if not committed and stream_conn.in_transaction:
                d25._rollback_quietly(stream_conn)
            return _confirm_failure_after_decision(
                collected,
                ack_written=committed,
                changed=committed,
                reason=(
                    "confirmation_response_lost"
                    if committed
                    else "confirmation_aborted"
                ),
            )
        except sqlite3.Error:
            if not committed and stream_conn.in_transaction:
                d25._rollback_quietly(stream_conn)
            return _confirm_failure_after_decision(
                collected,
                ack_written=False,
                changed=False,
                reason="confirmation_sqlite_failure",
            )
        try:
            d25._invoke_hook(fault_hook, "after_commit")
        except KeyboardInterrupt:
            raise
        except d25.PaginationDrillError:
            return _confirm_failure_after_decision(
                collected,
                ack_written=True,
                changed=True,
                reason="confirmation_response_lost",
            )
        return result
    except KeyboardInterrupt:
        if stream_conn.in_transaction:
            d25._rollback_quietly(stream_conn)
        raise
    except _ProgressFailure as exc:
        if stream_conn.in_transaction:
            d25._rollback_quietly(stream_conn)
        return _failure_result(exc)
    except BaseException:
        if stream_conn.in_transaction:
            d25._rollback_quietly(stream_conn)
        return _result(
            ok=False,
            code="progress_unconfirmed",
            http_status=500,
            status="progress_unconfirmed",
            safe_to_proceed=False,
            detection_blind_spot=True,
            blind_spot_reason="confirmation_internal_failure",
        )
    finally:
        if stream_conn.in_transaction:
            d25._rollback_quietly(stream_conn)


def confirm_progress(
    stream: dict[str, Any],
    stream_conn: sqlite3.Connection,
    receiver: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    context: Any,
    *,
    fault_hook: Any = None,
) -> dict[str, Any]:
    stream_h, receiver_h = _guard_pair(stream, stream_conn, receiver, receiver_conn)
    return _confirm_core(
        stream_h,
        stream_conn,
        receiver_h,
        receiver_conn,
        context,
        fault_hook=fault_hook,
        blind_spot_context=None,
    )


def _boundary_failure(
    status: str,
    code: str,
    source_view: dict[str, Any],
    *,
    snapshot_required: bool = False,
    receiver_progress: dict[str, Any] | None = None,
    acknowledged_progress: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return _result(
        ok=False,
        code=code,
        http_status=409,
        status=status,
        safe_to_proceed=False,
        snapshot_required=snapshot_required,
        receiver_progress=receiver_progress,
        acknowledged_progress=acknowledged_progress,
        source_boundary=source_view,
    )


def _check_page_boundary(
    page: Any,
    source_view: dict[str, Any],
    auth: dict[str, Any],
    source_cursor_key: str,
) -> dict[str, Any] | None:
    if type(page) is not dict:
        return None
    for key in (
        "server_instance_id",
        "instance_generation",
        "deletion_watermark",
        "next_cursor",
    ):
        if key not in page:
            return None
    server_instance_id = page["server_instance_id"]
    generation = page["instance_generation"]
    watermark = page["deletion_watermark"]
    next_cursor = page["next_cursor"]
    if (
        type(server_instance_id) is not str
        or type(generation) is not int
        or isinstance(generation, bool)
        or type(watermark) is not int
        or isinstance(watermark, bool)
        or type(next_cursor) is not str
    ):
        return None
    if (
        server_instance_id != source_view["server_instance_id"]
        or generation != source_view["instance_generation"]
        or watermark != source_view["deletion_watermark"]
    ):
        return _boundary_failure(
            "source_boundary_changed",
            "source_boundary_changed",
            source_view,
            snapshot_required=True,
        )
    decoded = d25._decode_cursor(next_cursor, source_cursor_key)
    if decoded is None:
        return None
    if (
        not d25._cursor_binding_matches(
            decoded,
            auth,
            server_instance_id=server_instance_id,
            instance_generation=generation,
        )
        or decoded["deletion_watermark"] != watermark
        or next_cursor
        != d25._encode_cursor(
            source_cursor_key,
            auth,
            server_instance_id,
            generation,
            decoded["after_sequence_no"],
            watermark,
        )
    ):
        return _boundary_failure(
            "binding_mismatch",
            "progress_binding_mismatch",
            source_view,
        )
    if decoded["after_sequence_no"] > source_view["max_sequence_no"]:
        return _boundary_failure(
            "source_boundary_regressed",
            "source_boundary_regressed",
            source_view,
        )
    if decoded["after_sequence_no"] < watermark:
        return None
    return None


def _check_snapshot_boundary(
    snapshot: Any,
    source_view: dict[str, Any],
    auth: dict[str, Any],
    source_cursor_key: str,
) -> dict[str, Any] | None:
    if type(snapshot) is not dict:
        return None
    for key in (
        "server_instance_id",
        "instance_generation",
        "deletion_watermark",
        "captured_sequence_no",
        "next_cursor",
    ):
        if key not in snapshot:
            return None
    server_instance_id = snapshot["server_instance_id"]
    generation = snapshot["instance_generation"]
    watermark = snapshot["deletion_watermark"]
    captured = snapshot["captured_sequence_no"]
    next_cursor = snapshot["next_cursor"]
    if (
        type(server_instance_id) is not str
        or type(generation) is not int
        or isinstance(generation, bool)
        or type(watermark) is not int
        or isinstance(watermark, bool)
        or type(captured) is not int
        or isinstance(captured, bool)
        or type(next_cursor) is not str
    ):
        return None
    if (
        server_instance_id != source_view["server_instance_id"]
        or generation != source_view["instance_generation"]
        or watermark != source_view["deletion_watermark"]
    ):
        return _boundary_failure(
            "source_boundary_changed",
            "source_boundary_changed",
            source_view,
            snapshot_required=True,
        )
    if captured < 0 or captured > source_view["max_sequence_no"]:
        return _boundary_failure(
            "source_boundary_regressed",
            "source_boundary_regressed",
            source_view,
        )
    token = d25._encode_cursor(
        source_cursor_key,
        auth,
        server_instance_id,
        generation,
        captured,
        watermark,
    )
    if next_cursor != token:
        return _boundary_failure(
            "binding_mismatch",
            "progress_binding_mismatch",
            source_view,
        )
    return None


def _observe_after_apply(
    stream_handle: dict[str, Any],
    stream_conn: sqlite3.Connection,
    receiver_handle: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    auth: dict[str, Any],
) -> dict[str, Any]:
    try:
        collected = _collect_progress(
            stream_handle,
            stream_conn,
            receiver_handle,
            receiver_conn,
            auth,
            source_in_tx=False,
            receiver_in_tx=False,
        )
        reconciled, _ = _evaluate_progress(collected, auth, mode="reconcile")
        return {
            "ok": True,
            "reconcile": reconciled,
            "receiver_progress": _progress_meta(collected["candidate"]),
            "acknowledged_progress": _progress_meta(collected["ack"]),
            "source_boundary": _source_boundary_public(collected["source_view"]),
            "snapshot_required": reconciled["snapshot_required"],
            "unacknowledged_progress": reconciled["unacknowledged_progress"],
            "detection_blind_spot": reconciled["detection_blind_spot"],
            "blind_spot_reason": reconciled["blind_spot_reason"],
            "rollback_detected": reconciled["rollback_detected"],
        }
    except _ProgressFailure as exc:
        receiver_meta = _progress_meta(exc.receiver_progress)
        ack_meta = _progress_meta(exc.acknowledged_progress)
        return {
            "ok": False,
            "failure_status": exc.status,
            "failure_code": exc.code,
            "snapshot_required": exc.snapshot_required,
            "receiver_progress": receiver_meta,
            "acknowledged_progress": ack_meta,
            "source_boundary": _source_boundary_public(exc.source_view),
            "rollback_detected": exc.status == "rollback_detected",
            "unacknowledged_progress": bool(
                receiver_meta is not None and receiver_meta != ack_meta
            ),
        }
    except KeyboardInterrupt:
        raise
    except BaseException:
        return {
            "ok": False,
            "failure_status": "observation_failed",
            "failure_code": "progress_unconfirmed",
            "snapshot_required": False,
            "receiver_progress": None,
            "acknowledged_progress": None,
            "source_boundary": None,
            "rollback_detected": False,
            "unacknowledged_progress": False,
        }


def _controlled_failure(
    precheck: dict[str, Any],
    *,
    apply_result: dict[str, Any] | None,
    confirmation: dict[str, Any] | None,
    receiver_committed: bool,
    progress_confirmed: bool = False,
    apply_outcome: str = "precheck_blocked",
    receiver_commit_state: str = "not_committed",
) -> dict[str, Any]:
    result = {
        "ok": False,
        "code": precheck["code"],
        "http_status": precheck["http_status"],
        "retryable": False,
        "precheck": precheck,
        "apply": apply_result,
        "confirmation": confirmation,
        "receiver_committed": receiver_committed,
        "receiver_commit_state": receiver_commit_state,
        "apply_outcome": apply_outcome,
        "progress_confirmed": progress_confirmed,
        "blind_retry_allowed": False,
        "safe_to_proceed": False,
        "status": precheck["status"],
        "changed": precheck["changed"],
        "ack_written": precheck["ack_written"],
        "rollback_detected": precheck["rollback_detected"],
        "detection_blind_spot": precheck["detection_blind_spot"],
        "blind_spot_reason": precheck["blind_spot_reason"],
        "unacknowledged_progress": precheck["unacknowledged_progress"],
        "snapshot_required": precheck["snapshot_required"],
        "receiver_progress": precheck["receiver_progress"],
        "acknowledged_progress": precheck["acknowledged_progress"],
        "source_boundary": precheck["source_boundary"],
    }
    return result


def _controlled_apply_failure(
    precheck: dict[str, Any],
    apply_result: dict[str, Any],
    *,
    observed: dict[str, Any],
    hook_committed: bool,
) -> dict[str, Any]:
    snapshot_required = bool(
        apply_result.get("snapshot_required") is True
        or observed.get("snapshot_required") is True
    )
    if observed.get("ok") is True:
        rec = observed["reconcile"]
        observed_receiver = observed["receiver_progress"]
        observed_ack = observed["acknowledged_progress"]
        observed_source = observed["source_boundary"]
        same_as_precheck = observed_receiver == precheck["receiver_progress"]
        if hook_committed:
            outcome = "committed_unconfirmed"
            commit_state = "committed"
            receiver_committed: bool | None = True
            status = "committed_unconfirmed"
            unacknowledged = bool(
                rec["unacknowledged_progress"] or observed_receiver != observed_ack
            )
            blind = True
            blind_reason = "receiver_committed_unconfirmed"
            rollback = bool(rec["rollback_detected"])
        elif rec["ok"] is True and same_as_precheck:
            outcome = "rolled_back"
            commit_state = "rolled_back"
            receiver_committed = False
            status = "rolled_back"
            unacknowledged = bool(rec["unacknowledged_progress"])
            blind = bool(rec["detection_blind_spot"])
            blind_reason = rec["blind_spot_reason"]
            rollback = bool(rec["rollback_detected"])
        else:
            outcome = "indeterminate"
            commit_state = "indeterminate"
            receiver_committed = None
            status = "indeterminate"
            unacknowledged = bool(
                rec["unacknowledged_progress"] or observed_receiver != observed_ack
            )
            blind = True
            blind_reason = "apply_outcome_indeterminate"
            rollback = bool(rec["rollback_detected"])
    else:
        observed_receiver = observed.get("receiver_progress")
        observed_ack = observed.get("acknowledged_progress")
        observed_source = observed.get("source_boundary")
        rollback = bool(observed.get("rollback_detected", False))
        if hook_committed:
            outcome = "committed_unconfirmed"
            commit_state = "committed"
            receiver_committed = True
            status = "committed_unconfirmed"
            unacknowledged = True
            blind = True
            blind_reason = "receiver_committed_unconfirmed"
        else:
            outcome = "indeterminate"
            commit_state = "indeterminate"
            receiver_committed = None
            status = "indeterminate"
            unacknowledged = bool(
                observed_receiver is not None and observed_receiver != observed_ack
            )
            blind = True
            blind_reason = "apply_outcome_indeterminate"
    return {
        "ok": False,
        "code": apply_result.get("code", "synthetic_failure"),
        "http_status": apply_result.get("http_status", 500),
        "retryable": apply_result.get("retryable", False),
        "precheck": precheck,
        "apply": apply_result,
        "confirmation": None,
        "receiver_committed": receiver_committed,
        "receiver_commit_state": commit_state,
        "apply_outcome": outcome,
        "progress_confirmed": False,
        "blind_retry_allowed": False,
        "safe_to_proceed": False,
        "status": status,
        "changed": False,
        "ack_written": False,
        "rollback_detected": rollback,
        "detection_blind_spot": blind,
        "blind_spot_reason": blind_reason,
        "unacknowledged_progress": unacknowledged,
        "snapshot_required": snapshot_required,
        "receiver_progress": observed_receiver,
        "acknowledged_progress": observed_ack,
        "source_boundary": observed_source,
    }


def _controlled_confirm_failure(
    precheck: dict[str, Any],
    apply_result: dict[str, Any],
    confirmation: dict[str, Any],
) -> dict[str, Any]:
    result = _controlled_failure(
        precheck,
        apply_result=apply_result,
        confirmation=confirmation,
        receiver_committed=True,
    )
    result["ok"] = False
    result["code"] = confirmation["code"]
    result["http_status"] = confirmation["http_status"]
    result["retryable"] = confirmation["retryable"]
    result["status"] = confirmation["status"]
    result["changed"] = confirmation["changed"]
    result["ack_written"] = confirmation["ack_written"]
    result["rollback_detected"] = confirmation["rollback_detected"]
    result["detection_blind_spot"] = confirmation["detection_blind_spot"]
    result["blind_spot_reason"] = confirmation["blind_spot_reason"]
    result["unacknowledged_progress"] = confirmation["unacknowledged_progress"]
    result["snapshot_required"] = confirmation["snapshot_required"]
    result["receiver_progress"] = confirmation["receiver_progress"]
    result["acknowledged_progress"] = confirmation["acknowledged_progress"]
    result["source_boundary"] = confirmation["source_boundary"]
    result["apply_outcome"] = "committed_unconfirmed"
    result["receiver_commit_state"] = "committed"
    result["blind_retry_allowed"] = False
    return result


def _controlled_apply(
    stream: dict[str, Any],
    stream_conn: sqlite3.Connection,
    receiver: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    context: Any,
    item: Any,
    *,
    is_snapshot: bool,
    apply_fault_hook: Any = None,
    progress_fault_hook: Any = None,
) -> dict[str, Any]:
    stream_h, receiver_h = _guard_pair(stream, stream_conn, receiver, receiver_conn)
    try:
        auth = d25.validate_context(context)
    except d25._RequestError as exc:
        failure = _context_error_result(exc)
        result = _controlled_failure(
            failure, apply_result=None, confirmation=None, receiver_committed=False
        )
        result["code"] = exc.code
        result["http_status"] = exc.http_status
        result["retryable"] = exc.retryable
        return result
    boundary_check = _check_snapshot_boundary if is_snapshot else _check_page_boundary
    try:
        collected = _collect_progress(
            stream_h,
            stream_conn,
            receiver_h,
            receiver_conn,
            auth,
            source_in_tx=False,
            receiver_in_tx=False,
        )
        precheck, _ = _evaluate_progress(collected, auth, mode="reconcile")
        if not precheck["ok"]:
            return _controlled_failure(
                precheck, apply_result=None, confirmation=None, receiver_committed=False
            )
        boundary = boundary_check(
            item, collected["source_view"], auth, collected["source_cursor_key"]
        )
        if boundary is not None:
            return _controlled_failure(
                boundary, apply_result=None, confirmation=None, receiver_committed=False
            )
    except _ProgressFailure as exc:
        return _controlled_failure(
            _failure_result(exc),
            apply_result=None,
            confirmation=None,
            receiver_committed=False,
        )
    except KeyboardInterrupt:
        raise
    except BaseException:
        return _controlled_failure(
            _result(
                ok=False,
                code="progress_unconfirmed",
                http_status=500,
                status="progress_unconfirmed",
                safe_to_proceed=False,
                detection_blind_spot=True,
                blind_spot_reason="precheck_internal_failure",
            ),
            apply_result=None,
            confirmation=None,
            receiver_committed=False,
        )
    guard_state: dict[str, Any] = {}

    def guard(conn: sqlite3.Connection) -> None:
        try:
            inside = _collect_progress(
                stream_h,
                stream_conn,
                receiver_h,
                conn,
                auth,
                source_in_tx=False,
                receiver_in_tx=True,
            )
            checked, _ = _evaluate_progress(inside, auth, mode="reconcile")
            guard_state["precheck"] = checked
            if not checked["ok"]:
                raise d25._RequestError(
                    checked["code"],
                    checked["http_status"],
                    False,
                    checked["snapshot_required"],
                )
            item_boundary = boundary_check(
                item, inside["source_view"], auth, inside["source_cursor_key"]
            )
            if item_boundary is not None:
                guard_state["precheck"] = item_boundary
                raise d25._RequestError(
                    item_boundary["code"],
                    item_boundary["http_status"],
                    False,
                    item_boundary["snapshot_required"],
                )
        except _ProgressFailure as exc:
            failed = _failure_result(exc)
            guard_state["precheck"] = failed
            raise d25._RequestError(
                failed["code"], failed["http_status"], False, failed["snapshot_required"]
            ) from None
        except KeyboardInterrupt:
            raise
        except d25._RequestError:
            raise
        except BaseException:
            failed = _result(
                ok=False,
                code="progress_unconfirmed",
                http_status=500,
                status="progress_unconfirmed",
                safe_to_proceed=False,
                detection_blind_spot=True,
                blind_spot_reason="precheck_internal_failure",
            )
            guard_state["precheck"] = failed
            raise d25._RequestError("progress_unconfirmed", 500) from None

    commit_evidence = {"after_commit": False}

    def tracked_apply_hook(stage: str) -> None:
        if stage == "after_commit":
            commit_evidence["after_commit"] = True
        if apply_fault_hook is not None:
            apply_fault_hook(stage)

    apply_func = d25.apply_snapshot if is_snapshot else d25.apply_page
    apply_result = apply_func(
        receiver_h,
        receiver_conn,
        context,
        item,
        fault_hook=tracked_apply_hook,
        pre_apply_guard=guard,
    )
    if guard_state.get("precheck", {}).get("ok") is False:
        return _controlled_failure(
            guard_state["precheck"],
            apply_result=apply_result,
            confirmation=None,
            receiver_committed=False,
            apply_outcome="precheck_blocked",
            receiver_commit_state="not_committed",
        )
    if not apply_result.get("ok"):
        effective_precheck = guard_state.get("precheck", precheck)
        observed = _observe_after_apply(
            stream_h, stream_conn, receiver_h, receiver_conn, auth
        )
        return _controlled_apply_failure(
            effective_precheck,
            apply_result,
            observed=observed,
            hook_committed=commit_evidence["after_commit"],
        )
    if "precheck" in guard_state:
        precheck = guard_state["precheck"]
    confirmation = _confirm_core(
        stream_h,
        stream_conn,
        receiver_h,
        receiver_conn,
        context,
        fault_hook=progress_fault_hook,
        blind_spot_context=(
            precheck["detection_blind_spot"],
            precheck["blind_spot_reason"],
        ),
    )
    if not confirmation["ok"]:
        return _controlled_confirm_failure(precheck, apply_result, confirmation)
    result = dict(apply_result)
    result.update(
        {
            "precheck": precheck,
            "apply": apply_result,
            "confirmation": confirmation,
            "receiver_committed": True,
            "receiver_commit_state": "committed",
            "apply_outcome": "committed_confirmed",
            "progress_confirmed": True,
            "blind_retry_allowed": False,
            "safe_to_proceed": True,
            "status": confirmation["status"],
            "changed": confirmation["changed"],
            "ack_written": confirmation["ack_written"],
            "rollback_detected": False,
            "detection_blind_spot": confirmation["detection_blind_spot"],
            "blind_spot_reason": confirmation["blind_spot_reason"],
            "unacknowledged_progress": confirmation["unacknowledged_progress"],
            "snapshot_required": False,
            "receiver_progress": confirmation["receiver_progress"],
            "acknowledged_progress": confirmation["acknowledged_progress"],
            "source_boundary": confirmation["source_boundary"],
        }
    )
    return result


def apply_page_reconciled(
    stream: dict[str, Any],
    stream_conn: sqlite3.Connection,
    receiver: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    context: Any,
    page: Any,
    *,
    apply_fault_hook: Any = None,
    progress_fault_hook: Any = None,
) -> dict[str, Any]:
    return _controlled_apply(
        stream,
        stream_conn,
        receiver,
        receiver_conn,
        context,
        page,
        is_snapshot=False,
        apply_fault_hook=apply_fault_hook,
        progress_fault_hook=progress_fault_hook,
    )


def apply_snapshot_reconciled(
    stream: dict[str, Any],
    stream_conn: sqlite3.Connection,
    receiver: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    context: Any,
    snapshot: Any,
    *,
    apply_fault_hook: Any = None,
    progress_fault_hook: Any = None,
) -> dict[str, Any]:
    return _controlled_apply(
        stream,
        stream_conn,
        receiver,
        receiver_conn,
        context,
        snapshot,
        is_snapshot=True,
        apply_fault_hook=apply_fault_hook,
        progress_fault_hook=progress_fault_hook,
    )


def _dump_ack_rows(
    conn: sqlite3.Connection, auth: dict[str, Any]
) -> list[tuple[Any, ...]]:
    return conn.execute(
        f"SELECT * FROM {PROGRESS_TABLE} WHERE owner_id=? AND character_id=? "
        "AND pairing_id=? AND stream_scope=? ORDER BY workspace_digest",
        d29._scope_params(auth),
    ).fetchall()


def _restore_rows_transaction(
    conn: sqlite3.Connection,
    auth: dict[str, Any],
    table: str,
    saved: dict[str, list[tuple[Any, ...]]] | list[tuple[Any, ...]],
) -> None:
    if conn.in_transaction:
        raise ProgressReconciliationError("fixture connection must be idle")
    conn.execute("BEGIN IMMEDIATE")
    try:
        if isinstance(saved, dict):
            d29._restore_scope(conn, auth, saved)
        else:
            conn.execute(
                f"DELETE FROM {table} WHERE owner_id=? AND character_id=? "
                "AND pairing_id=? AND stream_scope=?",
                d29._scope_params(auth),
            )
            if saved:
                width = len(saved[0])
                marks = ",".join("?" * width)
                conn.executemany(
                    f"INSERT INTO {table} VALUES({marks})", saved
                )
        conn.execute("COMMIT")
    except BaseException:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def _restore_ack_rows(
    conn: sqlite3.Connection,
    auth: dict[str, Any],
    rows: list[tuple[Any, ...]],
) -> None:
    _restore_rows_transaction(conn, auth, PROGRESS_TABLE, rows)


def _restore_receiver_scope(
    conn: sqlite3.Connection,
    auth: dict[str, Any],
    saved: dict[str, list[tuple[Any, ...]]],
) -> None:
    _restore_rows_transaction(conn, auth, "", saved)


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "progress_advance_replay_snapshot_and_batch_partial":
        return bool(
            summary["uninitialized_reconciles"] == 1
            and summary["initialized_acks"] == 1
            and summary["advanced_acks"] == 3
            and summary["pages_applied"] == 4
            and summary["same_position_replays"] == 1
            and summary["equivalent_snapshots"] == 1
            and summary["snapshot_replays"] == 1
            and summary["confirmed_unchanged"] == 3
            and summary["prefetched_tail_not_confirmed"] == 1
            and summary["reopen_confirmed"] == 1
            and summary["final_projection_rows"] == 2
            and summary["final_dedup_rows"] == 8
            and summary["final_ack_rows"] == 1
            and summary["final_ack_sequence"] == 8
        )
    if name == "progress_rollback_ack_corruption_and_safe_stop":
        return bool(
            summary["setup_pages_applied"] == 4
            and summary["ack_corruption_detected"] == 2
            and summary["state_conflict_detected"] == 1
            and summary["ack_not_overwritten_checks"] == 3
            and summary["d29_self_audit_passed_on_rollback"] == 1
            and summary["rollback_detected"] == 1
            and summary["blocked_writes"] == 2
            and summary["blocked_reports"] == 1
            and summary["snapshot_overwrite_blocked"] == 1
            and summary["external_restore_resumed"] == 1
            and summary["normal_switch_advances"] == 1
            and summary["generation_switches"] == 1
            and summary["resumed_pages"] == 1
            and summary["final_receiver_projection_rows"] == 1
            and summary["final_receiver_dedup_rows"] == 1
            and summary["final_ack_generation"] == 2
            and summary["final_ack_sequence"] == 1
        )
    if name == "progress_scope_isolation_unknown_outcome_and_fault_boundaries":
        return bool(
            summary["initial_pages_applied"] == 2
            and summary["prefetched_batch_tail_not_confirmed"] == 1
            and summary["reopen_confirmed"] == 1
            and summary["progress_before_commit_unconfirmed"] == 1
            and summary["unacknowledged_reconciles"] == 3
            and summary["recovered_confirmations"] == 3
            and summary["progress_after_commit_loss"] == 1
            and summary["ack_loss_reconcile_confirmed"] == 1
            and summary["receiver_response_loss_recovery"] == 1
            and summary["progress_interrupt_recoveries"] == 1
            and summary["caller_transaction_guards"] == 6
            and summary["cleanup_snapshots_advanced"] == 1
            and summary["scope_isolation_checks"] == 4
            and summary["profile_ack_corrupt_detected"] == 1
            and summary["final_main_ack_sequence"] == 11
            and summary["final_main_ack_watermark"] == 2
            and summary["final_main_ack_rows"] == 2
            and summary["final_receiver_projection_rows"] == 2
            and summary["final_receiver_dedup_rows"] == 11
        )
    return False


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    }


def _scenario_flow(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "progress_advance_replay_snapshot_and_batch_partial"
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
        specs = []
        for version in range(1, 3):
            specs.append((f"evt-a{version}", "entity.upsert", "ent-a", version, f"va-{version}"))
            specs.append((f"evt-b{version}", "entity.upsert", "ent-b", version, f"vb-{version}"))
        d27._seed(stream, wc, ctx, specs)
        initial = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            initial["ok"] is True
            and initial["status"] == "uninitialized"
            and initial["detection_blind_spot"] is True
            and initial["blind_spot_reason"] == "no_acknowledged_progress"
            and initial["changed"] is False
            and initial["acknowledged_progress"] is None
            and _dump_ack_rows(wc, ctx) == [],
            "initial reconcile mismatch",
        )
        summary["uninitialized_reconciles"] += 1
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        p2 = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        r1 = apply_page_reconciled(stream, wc, receiver, rc, ctx, p1)
        _expect(
            r1["ok"] is True
            and r1["status"] == "initialized"
            and r1["changed"] is True
            and r1["ack_written"] is True
            and r1["detection_blind_spot"] is True
            and r1["blind_spot_reason"] == "no_acknowledged_progress"
            and r1["acknowledged_progress"]["last_sequence_no"] == 2,
            "first controlled page ack mismatch",
        )
        summary["initialized_acks"] += 1
        summary["pages_applied"] += 1
        ack = _dump_ack_rows(wc, ctx)
        _expect(
            len(ack) == 1
            and len(ack[0]) == 13
            and ack[0][5] == ACK_VERSION
            and ack[0][7] == 1
            and ack[0][8] == 2
            and ack[0][9] == 0
            and len(ack[0][10]) == 64
            and len(ack[0][11]) == 64
            and len(ack[0][12]) == 64,
            "initial ack row mismatch",
        )
        r2 = apply_page_reconciled(stream, wc, receiver, rc, ctx, p2)
        _expect(
            r2["ok"] is True
            and r2["status"] == "advanced"
            and r2["changed"] is True
            and r2["detection_blind_spot"] is False
            and r2["acknowledged_progress"]["last_sequence_no"] == 4,
            "second page advance mismatch",
        )
        summary["advanced_acks"] += 1
        summary["pages_applied"] += 1
        ack_before = _dump_ack_rows(wc, ctx)
        replay = apply_page_reconciled(stream, wc, receiver, rc, ctx, p2)
        _expect(
            replay["ok"] is True
            and replay["apply"]["replayed"] is True
            and replay["apply"]["applied"] == 0
            and replay["apply"]["duplicates"] == 2
            and replay["confirmation"]["status"] == "confirmed"
            and replay["confirmation"]["changed"] is False
            and replay["confirmation"]["ack_written"] is False
            and replay["detection_blind_spot"] is False
            and _dump_ack_rows(wc, ctx) == ack_before,
            "same position replay mismatch",
        )
        summary["same_position_replays"] += 1
        summary["confirmed_unchanged"] += 1
        snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(snap["ok"] is True, "snapshot fetch failed")
        snap_res = apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, snap["snapshot"]
        )
        _expect(
            snap_res["ok"] is True
            and snap_res["confirmation"]["status"] == "confirmed"
            and snap_res["confirmation"]["changed"] is False
            and snap_res["confirmation"]["ack_written"] is False
            and snap_res["detection_blind_spot"] is False
            and snap_res["acknowledged_progress"]["state_digest"]
            == r2["acknowledged_progress"]["state_digest"]
            and _dump_ack_rows(wc, ctx) == ack_before,
            "equivalent snapshot not accepted without rewrite",
        )
        summary["equivalent_snapshots"] += 1
        summary["confirmed_unchanged"] += 1
        snap_replay = apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, snap["snapshot"]
        )
        _expect(
            snap_replay["ok"] is True
            and snap_replay["apply"]["replayed"] is True
            and snap_replay["confirmation"]["status"] == "confirmed"
            and snap_replay["confirmation"]["changed"] is False
            and _dump_ack_rows(wc, ctx) == ack_before,
            "snapshot replay not accepted",
        )
        summary["snapshot_replays"] += 1
        summary["confirmed_unchanged"] += 1
        more = []
        for version in range(3, 5):
            more.append((f"evt-a{version}", "entity.upsert", "ent-a", version, f"va-{version}"))
            more.append((f"evt-b{version}", "entity.upsert", "ent-b", version, f"vb-{version}"))
        d27._seed(stream, wc, ctx, more)
        batch = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=p2["next_cursor"], page_size=2, max_pages=2,
        )
        _expect(
            batch["ok"] is True and len(batch["pages"]) == 2,
            "batch fetch failed",
        )
        still = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            still["ok"] is True
            and still["status"] == "confirmed"
            and still["receiver_progress"]["last_sequence_no"] == 4
            and still["acknowledged_progress"]["last_sequence_no"] == 4
            and _dump_ack_rows(wc, ctx) == ack_before,
            "prefetched batch tail leaked into confirmation",
        )
        summary["prefetched_tail_not_confirmed"] += 1
        r3 = apply_page_reconciled(stream, wc, receiver, rc, ctx, batch["pages"][0])
        _expect(
            r3["ok"] is True
            and r3["status"] == "advanced"
            and r3["acknowledged_progress"]["last_sequence_no"] == 6,
            "batch first page apply mismatch",
        )
        summary["advanced_acks"] += 1
        summary["pages_applied"] += 1
        d25.close_connection(wc)
        d25.close_connection(rc)
        wc = d25.open_connection(stream)
        rc = d25.open_connection(receiver)
        reopened = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            reopened["ok"] is True
            and reopened["status"] == "confirmed"
            and reopened["acknowledged_progress"]["last_sequence_no"] == 6,
            "reopen confirmation mismatch",
        )
        summary["reopen_confirmed"] += 1
        r4 = apply_page_reconciled(stream, wc, receiver, rc, ctx, batch["pages"][1])
        _expect(
            r4["ok"] is True
            and r4["status"] == "advanced"
            and r4["acknowledged_progress"]["last_sequence_no"] == 8,
            "batch second page apply mismatch",
        )
        summary["advanced_acks"] += 1
        summary["pages_applied"] += 1
        counts = d29._receiver_counts(rc, ctx)
        state = d25.receiver_state(receiver, rc, ctx)
        ack_final = _dump_ack_rows(wc, ctx)
        _expect(
            counts == (1, 2, 8, 1)
            and state["last_sequence_no"] == 8
            and d25.entity_state(receiver, rc, ctx, "ent-a")["value"] == "va-4"
            and d25.entity_state(receiver, rc, ctx, "ent-b")["value"] == "vb-4"
            and len(ack_final) == 1
            and ack_final[0][8] == 8
            and ack_final[0][9] == 0,
            "final receiver or ack mismatch",
        )
        summary["final_projection_rows"] = counts[1]
        summary["final_dedup_rows"] = counts[2]
        summary["final_ack_rows"] = len(ack_final)
        summary["final_ack_sequence"] = ack_final[0][8]
        checks["uninitialized_reconcile_marks_blind_spot"] = True
        checks["controlled_pages_initialize_and_advance_ack"] = True
        checks["same_position_replay_and_equivalent_snapshot_accepted_without_rewrite"] = True
        checks["prefetched_batch_tail_not_confirmed_and_reopen_resumes"] = True
        checks["final_receiver_rows_and_ack_match_independent_expectation"] = True
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_rollback(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "progress_rollback_ack_corruption_and_safe_stop"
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
        specs = []
        for version in range(1, 5):
            specs.append((f"evt-a{version}", "entity.upsert", "ent-a", version, f"va-{version}"))
            specs.append((f"evt-b{version}", "entity.upsert", "ent-b", version, f"vb-{version}"))
        d27._seed(stream, wc, ctx, specs)
        pages = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=4
        )
        _expect(pages["ok"] is True and len(pages["pages"]) == 4, "setup batch")
        rollback_dump = None
        final_dump = None
        for index, page in enumerate(pages["pages"]):
            res = apply_page_reconciled(stream, wc, receiver, rc, ctx, page)
            _expect(res["ok"] is True, "setup controlled apply failed")
            summary["setup_pages_applied"] += 1
            if index == 1:
                rollback_dump = d29._dump_scope(rc, ctx)
            if index == 3:
                final_dump = d29._dump_scope(rc, ctx)
        assert rollback_dump is not None and final_dump is not None
        ack_saved = _dump_ack_rows(wc, ctx)
        _expect(
            len(ack_saved) == 1 and ack_saved[0][8] == 8,
            "setup ack invalid",
        )
        params = d29._scope_params(ctx)
        # ack cursor digest corruption
        wc.execute(
            f"UPDATE {PROGRESS_TABLE} SET cursor_digest=? WHERE owner_id=? AND "
            "character_id=? AND pairing_id=? AND stream_scope=?",
            ("0" * 64,) + params,
        )
        tampered = _dump_ack_rows(wc, ctx)
        rec = reconcile_progress(stream, wc, receiver, rc, ctx)
        blocked = apply_page_reconciled(stream, wc, receiver, rc, ctx, pages["pages"][0])
        conf = confirm_progress(stream, wc, receiver, rc, ctx)
        _expect(
            rec["ok"] is False
            and rec["status"] == "ack_corrupt"
            and rec["code"] == "progress_ack_corrupt"
            and blocked["ok"] is False
            and blocked["code"] == "progress_ack_corrupt"
            and conf["ok"] is False
            and conf["code"] == "progress_ack_corrupt"
            and _dump_ack_rows(wc, ctx) == tampered,
            "ack cursor corruption handling mismatch",
        )
        summary["ack_corruption_detected"] += 1
        summary["ack_not_overwritten_checks"] += 1
        _restore_ack_rows(wc, ctx, ack_saved)
        # duplicate ack row from foreign workspace
        foreign = list(ack_saved[0])
        foreign[0] = "f" * 64
        wc.execute(
            f"INSERT INTO {PROGRESS_TABLE} VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            tuple(foreign),
        )
        tampered = _dump_ack_rows(wc, ctx)
        rec = reconcile_progress(stream, wc, receiver, rc, ctx)
        blocked = apply_page_reconciled(stream, wc, receiver, rc, ctx, pages["pages"][0])
        conf = confirm_progress(stream, wc, receiver, rc, ctx)
        _expect(
            rec["code"] == "progress_ack_corrupt"
            and blocked["code"] == "progress_ack_corrupt"
            and conf["code"] == "progress_ack_corrupt"
            and _dump_ack_rows(wc, ctx) == tampered,
            "duplicate foreign ack not rejected",
        )
        summary["ack_corruption_detected"] += 1
        summary["ack_not_overwritten_checks"] += 1
        _restore_ack_rows(wc, ctx, ack_saved)
        # ack state digest contradiction with complete valid record evidence
        new_state_digest = "b" * 64
        new_ack_digest = _ack_record_digest(
            d25._store_meta(wc, "cursor_key"),
            ctx,
            ack_saved[0][0],
            ack_saved[0][6],
            ack_saved[0][7],
            ack_saved[0][8],
            ack_saved[0][9],
            ack_saved[0][10],
            new_state_digest,
        )
        wc.execute(
            f"UPDATE {PROGRESS_TABLE} SET state_digest=?,ack_digest=? WHERE "
            "owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
            (new_state_digest, new_ack_digest) + params,
        )
        tampered = _dump_ack_rows(wc, ctx)
        rec = reconcile_progress(stream, wc, receiver, rc, ctx)
        blocked = apply_page_reconciled(stream, wc, receiver, rc, ctx, pages["pages"][0])
        conf = confirm_progress(stream, wc, receiver, rc, ctx)
        _expect(
            rec["status"] == "state_conflict"
            and rec["code"] == "progress_state_conflict"
            and blocked["status"] == "state_conflict"
            and conf["status"] == "state_conflict"
            and _dump_ack_rows(wc, ctx) == tampered,
            "ack state conflict not rejected",
        )
        summary["state_conflict_detected"] += 1
        summary["ack_not_overwritten_checks"] += 1
        _restore_ack_rows(wc, ctx, ack_saved)
        # whole receiver rollback fixture (transactional rows only)
        _restore_receiver_scope(rc, ctx, rollback_dump)
        cursor_key = d25._store_meta(rc, "cursor_key")
        audit = d25._audit_receiver_scope(
            rc, ctx, cursor_key, verify_checkpoint=True
        )
        _expect(
            audit.get("empty") is False
            and audit["sync"]["last_sequence_no"] == 4,
            "rolled back receiver failed d29 self-check",
        )
        summary["d29_self_audit_passed_on_rollback"] += 1
        rec = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            rec["ok"] is False
            and rec["status"] == "rollback_detected"
            and rec["code"] == "progress_rollback_detected"
            and rec["rollback_detected"] is True
            and rec["acknowledged_progress"]["last_sequence_no"] == 8
            and rec["receiver_progress"]["last_sequence_no"] == 4
            and _dump_ack_rows(wc, ctx) == ack_saved,
            "rollback not detected correctly",
        )
        summary["rollback_detected"] += 1
        rollback_receiver = d29._dump_scope(rc, ctx)
        blocked = apply_page_reconciled(stream, wc, receiver, rc, ctx, pages["pages"][2])
        _expect(
            blocked["ok"] is False
            and blocked["status"] == "rollback_detected"
            and blocked["code"] == "progress_rollback_detected"
            and blocked["receiver_committed"] is False
            and _dump_scope(rc, ctx) == rollback_receiver
            and _dump_ack_rows(wc, ctx) == ack_saved,
            "rollback did not block page write",
        )
        summary["blocked_writes"] += 1
        conf = confirm_progress(stream, wc, receiver, rc, ctx)
        _expect(
            conf["ok"] is False
            and conf["status"] == "rollback_detected"
            and _dump_ack_rows(wc, ctx) == ack_saved
            and _dump_scope(rc, ctx) == rollback_receiver,
            "rollback did not block progress report",
        )
        summary["blocked_reports"] += 1
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        gen2_snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            gen2_snap["ok"] is True
            and gen2_snap["snapshot"]["instance_generation"] == 2,
            "gen2 snapshot fetch failed",
        )
        blocked_snap = apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, gen2_snap["snapshot"]
        )
        _expect(
            blocked_snap["ok"] is False
            and blocked_snap["status"] == "rollback_detected"
            and _dump_scope(rc, ctx) == rollback_receiver
            and _dump_ack_rows(wc, ctx) == ack_saved,
            "rollback trace overwritten by new snapshot",
        )
        summary["blocked_writes"] += 1
        summary["snapshot_overwrite_blocked"] += 1
        _restore_receiver_scope(rc, ctx, final_dump)
        restored = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            restored["ok"] is True and restored["status"] == "confirmed",
            "external restore did not reconcile",
        )
        summary["external_restore_resumed"] += 1
        switched = apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, gen2_snap["snapshot"]
        )
        _expect(
            switched["ok"] is True
            and switched["status"] == "advanced"
            and switched["acknowledged_progress"]["instance_generation"] == 2
            and switched["acknowledged_progress"]["last_sequence_no"] == 0,
            "legal generation switch did not advance ack",
        )
        summary["normal_switch_advances"] += 1
        summary["generation_switches"] += 1
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-a", version=1,
            value="gen2-one", event_id="evt-g1", sequence_no=1,
        )
        gen2_page = d25.fetch_page(
            stream, wc, ctx,
            cursor=gen2_snap["snapshot"]["next_cursor"], page_size=2,
        )
        resumed = apply_page_reconciled(
            stream, wc, receiver, rc, ctx, gen2_page
        )
        _expect(
            resumed["ok"] is True and resumed["apply"]["applied"] == 1,
            "restored receiver could not resume gen2 page",
        )
        summary["resumed_pages"] += 1
        counts = d29._receiver_counts(rc, ctx)
        ack_final = _dump_ack_rows(wc, ctx)
        _expect(
            counts == (1, 1, 1, 1)
            and d25.entity_state(receiver, rc, ctx, "ent-a")["value"] == "gen2-one"
            and len(ack_final) == 1
            and ack_final[0][7] == 2
            and ack_final[0][8] == 1,
            "final restored receiver or ack mismatch",
        )
        summary["final_receiver_projection_rows"] = counts[1]
        summary["final_receiver_dedup_rows"] = counts[2]
        summary["final_ack_generation"] = ack_final[0][7]
        summary["final_ack_sequence"] = ack_final[0][8]
        checks["ack_corruption_and_state_conflict_rejected_without_overwrite"] = True
        checks["rolled_back_receiver_passes_d29_but_d31_detects_rollback"] = True
        checks["rollback_blocks_page_write_and_progress_report"] = True
        checks["rollback_blocks_new_generation_snapshot_overwrite"] = True
        checks["external_restore_resumes_and_legal_generation_switch_advances"] = True
        checks["final_receiver_rows_and_ack_match_expected"] = True
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _dump_scope(
    conn: sqlite3.Connection, auth: dict[str, Any]
) -> dict[str, list[tuple[Any, ...]]]:
    return d29._dump_scope(conn, auth)


def _scenario_boundaries(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "progress_scope_isolation_unknown_outcome_and_fault_boundaries"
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
        specs = []
        for version in range(1, 5):
            specs.append((f"evt-a{version}", "entity.upsert", "ent-a", version, f"va-{version}"))
            specs.append((f"evt-b{version}", "entity.upsert", "ent-b", version, f"vb-{version}"))
        d27._seed(stream, wc, ctx, specs)
        d27._seed(
            stream, wc, profile,
            [
                ("evt-p1", "entity.upsert", "ent-p", 1, "p-one"),
                ("evt-p2", "entity.upsert", "ent-p", 2, "p-two"),
            ],
        )
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        p2 = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        for page in (p1, p2):
            _expect(
                apply_page_reconciled(stream, wc, receiver, rc, ctx, page)["ok"]
                is True,
                "initial main apply failed",
            )
            summary["initial_pages_applied"] += 1
        main_ack_before_profile = _dump_ack_rows(wc, ctx)
        prof_page = d25.fetch_page(stream, wc, profile, page_size=2)
        prof_apply = apply_page_reconciled(
            stream, wc, receiver, rc, profile, prof_page
        )
        _expect(prof_apply["ok"] is True, "profile apply failed")
        _expect(
            _dump_ack_rows(wc, ctx) == main_ack_before_profile,
            "profile apply changed main ack",
        )
        summary["scope_isolation_checks"] += 1
        profile_ack = _dump_ack_rows(wc, profile)
        _expect(len(profile_ack) == 1, "profile ack missing")
        batch = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=p2["next_cursor"], page_size=2, max_pages=2,
        )
        _expect(batch["ok"] is True and len(batch["pages"]) == 2, "batch fetch failed")
        b1 = apply_page_reconciled(
            stream, wc, receiver, rc, ctx, batch["pages"][0]
        )
        _expect(
            b1["ok"] is True
            and b1["acknowledged_progress"]["last_sequence_no"] == 6,
            "partial batch apply failed",
        )
        partial = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            partial["ok"] is True
            and partial["status"] == "confirmed"
            and partial["receiver_progress"]["last_sequence_no"] == 6
            and partial["acknowledged_progress"]["last_sequence_no"] == 6
            and _dump_ack_rows(wc, profile) == profile_ack,
            "prefetched batch tail confirmed or profile changed",
        )
        summary["prefetched_batch_tail_not_confirmed"] += 1
        summary["scope_isolation_checks"] += 1
        d25.close_connection(wc)
        d25.close_connection(rc)
        wc = d25.open_connection(stream)
        rc = d25.open_connection(receiver)
        reopened = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            reopened["ok"] is True and reopened["status"] == "confirmed",
            "reopen reconcile failed",
        )
        summary["reopen_confirmed"] += 1
        # progress before_commit failure after receiver commit
        def fail_progress_commit(stage: str) -> None:
            if stage == "before_commit":
                raise RuntimeError("secret-progress-failure")

        lost_progress = apply_page_reconciled(
            stream, wc, receiver, rc, ctx, batch["pages"][1],
            progress_fault_hook=fail_progress_commit,
        )
        _expect(
            lost_progress["ok"] is False
            and lost_progress["code"] == "progress_unconfirmed"
            and lost_progress["receiver_committed"] is True
            and lost_progress["progress_confirmed"] is False
            and lost_progress["confirmation"]["ack_written"] is False
            and "secret-progress-failure" not in json.dumps(lost_progress)
            and d25.receiver_state(receiver, rc, ctx)["last_sequence_no"] == 8
            and _dump_ack_rows(wc, ctx)[0][8] == 6
            and not wc.in_transaction
            and len(d25._WRITE_TX_REGISTRY) == 0
            and d27._sidecars_absent(stream["path"]),
            "progress before_commit failure handling mismatch",
        )
        summary["progress_before_commit_unconfirmed"] += 1
        unack = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            unack["ok"] is True
            and unack["status"] == "unacknowledged_progress"
            and unack["detection_blind_spot"] is True
            and unack["unacknowledged_progress"] is True
            and unack["acknowledged_progress"]["last_sequence_no"] == 6
            and unack["receiver_progress"]["last_sequence_no"] == 8,
            "unacknowledged reconcile mismatch",
        )
        summary["unacknowledged_reconciles"] += 1
        recovered = confirm_progress(stream, wc, receiver, rc, ctx)
        _expect(
            recovered["ok"] is True
            and recovered["status"] == "advanced"
            and recovered["changed"] is True
            and recovered["detection_blind_spot"] is True
            and recovered["acknowledged_progress"]["last_sequence_no"] == 8
            and _dump_ack_rows(wc, ctx)[0][8] == 8,
            "confirm recovery mismatch",
        )
        summary["recovered_confirmations"] += 1
        # progress after_commit response loss
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-a", version=5,
            value="va-5", event_id="evt-a5", sequence_no=9,
        )
        p9 = d25.fetch_page(
            stream, wc, ctx, cursor=batch["next_cursor"], page_size=2
        )
        _expect(
            p9["ok"] is True
            and [e["sequence_no"] for e in p9["events"]] == [9],
            "page 9 fetch failed",
        )
        def fail_after_commit(stage: str) -> None:
            if stage == "after_commit":
                raise RuntimeError("secret-progress-response-lost")

        lost_ack = apply_page_reconciled(
            stream, wc, receiver, rc, ctx, p9,
            progress_fault_hook=fail_after_commit,
        )
        _expect(
            lost_ack["ok"] is False
            and lost_ack["code"] == "progress_unconfirmed"
            and lost_ack["receiver_committed"] is True
            and lost_ack["confirmation"]["ack_written"] is True
            and "secret-progress-response-lost" not in json.dumps(lost_ack)
            and d25.receiver_state(receiver, rc, ctx)["last_sequence_no"] == 9
            and _dump_ack_rows(wc, ctx)[0][8] == 9,
            "progress after_commit response loss mismatch",
        )
        summary["progress_after_commit_loss"] += 1
        confirmed = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            confirmed["ok"] is True
            and confirmed["status"] == "confirmed"
            and confirmed["acknowledged_progress"]["last_sequence_no"] == 9,
            "ack response loss not confirmed on reopen",
        )
        summary["ack_loss_reconcile_confirmed"] += 1
        # receiver apply after_commit response loss
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-a", version=6,
            value="va-6", event_id="evt-a6", sequence_no=10,
        )
        p10 = d25.fetch_page(
            stream, wc, ctx, cursor=p9["next_cursor"], page_size=2
        )
        _expect(
            p10["ok"] is True
            and [e["sequence_no"] for e in p10["events"]] == [10],
            "page 10 fetch failed",
        )
        def fail_apply_after_commit(stage: str) -> None:
            if stage == "after_commit":
                raise RuntimeError("secret-apply-response-lost")

        lost_apply = apply_page_reconciled(
            stream, wc, receiver, rc, ctx, p10,
            apply_fault_hook=fail_apply_after_commit,
        )
        _expect(
            lost_apply["ok"] is False
            and lost_apply["code"] == "synthetic_failure"
            and lost_apply["apply_outcome"] == "committed_unconfirmed"
            and lost_apply["receiver_commit_state"] == "committed"
            and lost_apply["receiver_committed"] is True
            and lost_apply["progress_confirmed"] is False
            and lost_apply["confirmation"] is None
            and lost_apply["blind_retry_allowed"] is False
            and lost_apply["receiver_progress"]["last_sequence_no"] == 10
            and lost_apply["acknowledged_progress"]["last_sequence_no"] == 9
            and lost_apply["unacknowledged_progress"] is True
            and lost_apply["detection_blind_spot"] is True
            and "secret-apply-response-lost" not in json.dumps(lost_apply)
            and d25.receiver_state(receiver, rc, ctx)["last_sequence_no"] == 10
            and _dump_ack_rows(wc, ctx)[0][8] == 9,
            "receiver apply response loss mismatch",
        )
        unack2 = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            unack2["ok"] is True
            and unack2["status"] == "unacknowledged_progress"
            and unack2["acknowledged_progress"]["last_sequence_no"] == 9
            and unack2["receiver_progress"]["last_sequence_no"] == 10,
            "receiver response loss reconcile mismatch",
        )
        summary["unacknowledged_reconciles"] += 1
        replay10 = apply_page_reconciled(
            stream, wc, receiver, rc, ctx, p10
        )
        _expect(
            replay10["ok"] is True
            and replay10["apply"]["replayed"] is True
            and replay10["apply"]["applied"] == 0
            and replay10["apply"]["duplicates"] == 1
            and replay10["acknowledged_progress"]["last_sequence_no"] == 10
            and d29._receiver_counts(rc, ctx) == (1, 2, 10, 1),
            "receiver response loss replay duplicate effect",
        )
        summary["recovered_confirmations"] += 1
        summary["receiver_response_loss_recovery"] += 1
        # progress interruption before_commit
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-a", version=7,
            value="va-7", event_id="evt-a7", sequence_no=11,
        )
        p11 = d25.fetch_page(
            stream, wc, ctx, cursor=p10["next_cursor"], page_size=2
        )
        _expect(
            p11["ok"] is True
            and [e["sequence_no"] for e in p11["events"]] == [11],
            "page 11 fetch failed",
        )
        def interrupt_progress(stage: str) -> None:
            if stage == "before_commit":
                raise KeyboardInterrupt

        try:
            apply_page_reconciled(
                stream, wc, receiver, rc, ctx, p11,
                progress_fault_hook=interrupt_progress,
            )
        except KeyboardInterrupt:
            pass
        else:
            raise ProgressReconciliationError("progress interrupt not propagated")
        _expect(
            not wc.in_transaction
            and len(d25._WRITE_TX_REGISTRY) == 0
            and d27._sidecars_absent(stream["path"])
            and d25.receiver_state(receiver, rc, ctx)["last_sequence_no"] == 11
            and _dump_ack_rows(wc, ctx)[0][8] == 10,
            "progress interrupt residue or state mismatch",
        )
        summary["progress_interrupt_recoveries"] += 1
        unack3 = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            unack3["ok"] is True
            and unack3["status"] == "unacknowledged_progress"
            and unack3["acknowledged_progress"]["last_sequence_no"] == 10
            and unack3["receiver_progress"]["last_sequence_no"] == 11,
            "interrupt reconcile mismatch",
        )
        summary["unacknowledged_reconciles"] += 1
        replay11 = apply_page_reconciled(
            stream, wc, receiver, rc, ctx, p11
        )
        _expect(
            replay11["ok"] is True
            and replay11["apply"]["replayed"] is True
            and replay11["apply"]["applied"] == 0
            and replay11["acknowledged_progress"]["last_sequence_no"] == 11,
            "interrupt replay mismatch",
        )
        summary["recovered_confirmations"] += 1
        # caller transaction protection
        caller_src = d25.open_connection(stream)
        caller_rc = d25.open_connection(receiver)
        try:
            caller_src.execute("BEGIN")
            caller_src.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            for call in (
                lambda: reconcile_progress(stream, caller_src, receiver, rc, ctx),
                lambda: confirm_progress(stream, caller_src, receiver, rc, ctx),
                lambda: apply_page_reconciled(
                    stream, caller_src, receiver, rc, ctx, p11
                ),
            ):
                try:
                    call()
                except d25.PaginationSafetyError:
                    pass
                else:
                    raise ProgressReconciliationError("source caller tx not rejected")
                summary["caller_transaction_guards"] += 1
                _expect(caller_src.in_transaction, "source caller tx rolled back")
            caller_rc.execute("BEGIN")
            caller_rc.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            for call in (
                lambda: reconcile_progress(stream, wc, receiver, caller_rc, ctx),
                lambda: confirm_progress(stream, wc, receiver, caller_rc, ctx),
                lambda: apply_page_reconciled(
                    stream, wc, receiver, caller_rc, ctx, p11
                ),
            ):
                try:
                    call()
                except d25.PaginationSafetyError:
                    pass
                else:
                    raise ProgressReconciliationError("receiver caller tx not rejected")
                summary["caller_transaction_guards"] += 1
                _expect(caller_rc.in_transaction, "receiver caller tx rolled back")
        finally:
            if caller_src.in_transaction:
                caller_src.execute("ROLLBACK")
            if caller_rc.in_transaction:
                caller_rc.execute("ROLLBACK")
            d25.close_connection(caller_src)
            d25.close_connection(caller_rc)
        # cleanup watermark snapshot advances ack
        d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
        snap_clean = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            snap_clean["ok"] is True
            and snap_clean["snapshot"]["deletion_watermark"] == 2,
            "cleanup snapshot fetch failed",
        )
        clean_res = apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, snap_clean["snapshot"]
        )
        _expect(
            clean_res["ok"] is True
            and clean_res["status"] == "advanced"
            and clean_res["acknowledged_progress"]["last_sequence_no"] == 11
            and clean_res["acknowledged_progress"]["deletion_watermark"] == 2,
            "cleanup snapshot did not advance ack",
        )
        summary["cleanup_snapshots_advanced"] += 1
        _expect(
            _dump_ack_rows(wc, profile) == profile_ack,
            "profile ack changed by main cleanup",
        )
        summary["scope_isolation_checks"] += 1
        # profile ack corruption isolated from main scope
        wc.execute(
            f"UPDATE {PROGRESS_TABLE} SET cursor_digest=? WHERE owner_id=? AND "
            "character_id=? AND pairing_id=? AND stream_scope=?",
            ("0" * 64,) + d29._scope_params(profile),
        )
        main_ok = reconcile_progress(stream, wc, receiver, rc, ctx)
        _expect(
            main_ok["ok"] is True and main_ok["status"] == "confirmed",
            "profile ack corruption affected main scope",
        )
        summary["scope_isolation_checks"] += 1
        profile_bad = reconcile_progress(stream, wc, receiver, rc, profile)
        _expect(
            profile_bad["ok"] is False
            and profile_bad["status"] == "ack_corrupt",
            "profile ack corruption not detected",
        )
        summary["profile_ack_corrupt_detected"] += 1
        _restore_ack_rows(wc, profile, profile_ack)
        profile_ok = reconcile_progress(stream, wc, receiver, rc, profile)
        _expect(profile_ok["ok"] is True, "profile ack restore failed")
        counts = d29._receiver_counts(rc, ctx)
        ack_rows = wc.execute(
            f"SELECT stream_scope,instance_generation,last_sequence_no,"
            f"deletion_watermark FROM {PROGRESS_TABLE} ORDER BY stream_scope"
        ).fetchall()
        _expect(
            counts == (1, 2, 11, 1)
            and len(ack_rows) == 2
            and ack_rows[0][1] == 1
            and ack_rows[0][2] == 11
            and ack_rows[0][3] == 2
            and d25.entity_state(receiver, rc, ctx, "ent-a")["value"] == "va-7",
            "final boundary counters mismatch",
        )
        summary["final_main_ack_sequence"] = 11
        summary["final_main_ack_watermark"] = 2
        summary["final_main_ack_rows"] = len(ack_rows)
        summary["final_receiver_projection_rows"] = counts[1]
        summary["final_receiver_dedup_rows"] = counts[2]
        checks["cross_scope_ack_rows_and_receiver_rows_isolated"] = True
        checks["batch_partial_apply_prefetched_tail_not_confirmed"] = True
        checks["progress_before_commit_failure_reconciles_and_confirms"] = True
        checks["progress_after_commit_response_loss_reopens_confirmed"] = True
        checks["receiver_response_loss_and_progress_interrupt_recover_without_duplicates"] = True
        checks["caller_transactions_preserved_and_no_lock_residue"] = True
        checks["cleanup_watermark_snapshot_advances_and_profile_ack_corruption_isolated"] = True
        checks["final_rows_ack_and_cleanup_ok"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def validate_progress_reconciliation_report(report: Any) -> None:
    keys = {
        "format", "format_version", "synthetic_only", "test_only", "status",
        "scenarios", "redaction_policy", "cleanup", "duration_ms", "limits",
    }
    if type(report) is not dict or set(report) != keys:
        raise ProgressReconciliationError("report fields invalid")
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
        raise ProgressReconciliationError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise ProgressReconciliationError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise ProgressReconciliationError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise ProgressReconciliationError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise ProgressReconciliationError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise ProgressReconciliationError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if not d25._is_nonneg_int(summary[key]):
                raise ProgressReconciliationError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise ProgressReconciliationError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise ProgressReconciliationError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise ProgressReconciliationError("report cleanup invalid")
    if report["status"] != (
        "ok" if all_passed and cleanup["workspace_removed"] else "failed"
    ):
        raise ProgressReconciliationError("report status mismatch")
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    raw_tokens = (
        "owner-alpha", "character-alpha", "pairing-alpha", "principal-alpha",
        "source-01", "evt-", "ent-", "srv-", "cur.", "secret-",
        "SELECT ", "sqlite", "synthetic_failure", "va-", "vb-", "gen2-one",
    )
    if (
        "/" in serialized or "\\" in serialized or "\x00" in serialized
        or any(ord(ch) < 32 for ch in serialized)
        or any(token in serialized for token in raw_tokens)
    ):
        raise ProgressReconciliationError("report contains raw content or path")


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


def run_progress_reconciliation_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        ("progress_advance_replay_snapshot_and_batch_partial", _scenario_flow),
        ("progress_rollback_ack_corruption_and_safe_stop", _scenario_rollback),
        ("progress_scope_isolation_unknown_outcome_and_fault_boundaries", _scenario_boundaries),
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
    validate_progress_reconciliation_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_progress_reconciliation_drill.py",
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
            "D31 接收库整体回退检测与同步进度对账演练；仅本地自建合成工作区，"
            "无外部路径或任意命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D31 进度对账 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D31 专项单元测试"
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
                "test_progress_reconciliation_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_progress_reconciliation_drill()
    except Exception:
        report = _failure_report()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
