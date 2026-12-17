#!/usr/bin/env python3
"""D30 有界批量分页演练（仅本地受控合成夹具）。

在 D25 真实分页/审计逻辑上增加内部批量调用：单个短读事务内完成一次完整
流审计，并从同一已审计行集按原 page 格式/绑定/游标语义连续构造最多
MAX_BATCH_PAGES 页，事务结束即释放。每批仍全量审计，无跨事务缓存；
损坏整批拒绝、无部分结果/成功游标；只有已提交页的游标可用于断点续传。
本演练复用 D25/D26/D27/D29 夹具，不改变旧 fetch_page 入口或正式契约。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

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
import receiver_audit_drill as d29  # noqa: E402

REPORT_FORMAT = "u-aetheria.batch-page-report-v1"
REPORT_VERSION = 1
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
SCENARIO_NAMES = (
    "batch_matches_sequential_baseline_and_audit_cost",
    "batch_boundaries_has_more_and_whole_batch_rejections",
    "batch_partial_apply_reopen_response_loss_and_cleanup",
)
SCENARIO_CHECKS = {
    "batch_matches_sequential_baseline_and_audit_cost": (
        "sequential_baseline_and_batch_pages_field_equal",
        "page_sequence_and_has_more_match_sequential",
        "instrumented_audit_calls_and_scanned_rows_reduced",
        "receiver_projection_dedup_sync_checkpoint_match_expected",
        "valid_later_duplicate_skipped_preserving_history",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "batch_boundaries_has_more_and_whole_batch_rejections": (
        "empty_stream_exact_and_tail_partial_has_more",
        "cap_truncation_and_continuation_has_more",
        "strict_parameter_and_cursor_validation",
        "invalid_cursor_and_cross_scope_rejected",
        "out_of_batch_corruption_rejects_whole_batch_without_payload",
        "next_batch_reaudits_new_commit_and_between_batch_corruption",
        "watermark_cleanup_and_generation_stale_cursors_rejected",
        "dual_connection_batch_handoff_bounded_and_clean",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "batch_partial_apply_reopen_response_loss_and_cleanup": (
        "partial_pages_committed_and_reopen_resumed_from_committed_cursor",
        "partial_resume_matches_sequential_baseline",
        "response_loss_commit_replay_and_batch_continuation",
        "cross_scope_receiver_rows_preserved",
        "final_receiver_projection_dedup_sync_checkpoint_match_expected",
        "source_anchors_protected",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "batch_matches_sequential_baseline_and_audit_cost": (
        "total_events",
        "page_size",
        "batch_max_pages",
        "baseline_pages",
        "batch_count",
        "baseline_audit_calls",
        "batch_audit_calls",
        "baseline_query_calls",
        "batch_query_calls",
        "baseline_scanned_event_rows",
        "batch_scanned_event_rows",
        "baseline_scanned_total_rows",
        "batch_scanned_total_rows",
        "audit_rows_per_call",
        "baseline_duration_us",
        "batch_duration_us",
        "duplicate_events_skipped",
        "receiver_projection_rows",
        "receiver_dedup_rows",
        "receiver_checkpoint_rows",
    ),
    "batch_boundaries_has_more_and_whole_batch_rejections": (
        "empty_stream_batches",
        "exact_full_batches",
        "tail_partial_batches",
        "cap_truncation_batches",
        "tail_empty_batches",
        "invalid_parameter_rejections",
        "invalid_cursor_rejections",
        "cross_scope_cursor_rejections",
        "whole_batch_corruptions_rejected",
        "reaudit_after_commit_checks",
        "reaudit_after_between_corruption_checks",
        "old_cursor_rejections",
        "cleanup_snapshot_batches",
        "stale_generation_cursor_rejections",
        "generation_switches",
        "writer_busy_blocked",
        "paused_batch_views",
        "writer_retry_commits",
        "post_commit_batches",
    ),
    "batch_partial_apply_reopen_response_loss_and_cleanup": (
        "pages_committed",
        "partial_resume_pages",
        "partial_resume_baseline_matches",
        "response_loss_commits",
        "response_loss_replays",
        "reopen_cycles",
        "profile_unchanged_checks",
        "final_projection_rows",
        "final_dedup_rows",
        "final_checkpoint_rows",
    ),
}
FIXED_LIMITS = [
    "synthetic_local_fixture_only",
    "each_batch_still_scans_whole_scope_once_and_no_cross_batch_cache",
    "only_committed_page_cursors_resume_no_production_protocol_or_external_paths",
    "reports_never_include_raw_content_ids_keys_paths_sql_or_errors",
]


class BatchPageError(Exception):
    """D30 公共脱敏错误基类（不携带原始数据或异常文本）。"""


def _expect(condition: Any, message: str) -> None:
    if condition is not True:
        raise BatchPageError(message)


def _new_scenario(name: str) -> tuple[dict[str, bool], dict[str, int]]:
    return (
        {key: False for key in SCENARIO_CHECKS[name]},
        {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    )


def _page_sequences(batch: dict[str, Any]) -> list[list[int]]:
    return [[e["sequence_no"] for e in page["events"]] for page in batch["pages"]]


def _error_fields_ok(result: Any, code: str, status: int) -> bool:
    allowed = {"ok", "code", "http_status", "retryable", "snapshot_required"}
    return bool(
        type(result) is dict
        and result.get("ok") is False
        and result.get("code") == code
        and result.get("http_status") == status
        and set(result) <= allowed
        and "pages" not in result
        and "next_cursor" not in result
        and "has_more" not in result
    )


def _instrument_audit() -> tuple[dict[str, int], Callable[[], None]]:
    counts = {
        "audit_calls": 0,
        "query_calls": 0,
        "scanned_event_rows": 0,
        "scanned_total_rows": 0,
        "first_total_rows": 0,
    }
    original_audit = d25._audit_stream_rows
    original_query = d25._query_stream_audit_rows

    def wrapped_query(*args: Any, **kwargs: Any) -> Any:
        result = original_query(*args, **kwargs)
        counts["query_calls"] += 1
        return result

    def wrapped_audit(*args: Any, **kwargs: Any) -> Any:
        entity_rows = args[6]
        ledger_rows = args[7]
        event_rows = args[8]
        total = len(entity_rows) + len(ledger_rows) + len(event_rows)
        counts["audit_calls"] += 1
        counts["scanned_event_rows"] += len(event_rows)
        counts["scanned_total_rows"] += total
        if counts["first_total_rows"] == 0:
            counts["first_total_rows"] = total
        return original_audit(*args, **kwargs)

    d25._audit_stream_rows = wrapped_audit
    d25._query_stream_audit_rows = wrapped_query

    def restore() -> None:
        d25._audit_stream_rows = original_audit
        d25._query_stream_audit_rows = original_query

    return counts, restore


def spawn_batch_reader(
    stream: dict[str, Any],
    context: dict[str, Any],
    *,
    pause_stage: str,
    cursor: Any = None,
    page_size: int = 2,
    max_pages: int = 2,
    timeout: float = d26.HANDSHAKE_TIMEOUT_SECONDS,
) -> tuple[threading.Thread, threading.Event, threading.Event, dict[str, Any]]:
    state: dict[str, Any] = {}
    paused = threading.Event()
    release = threading.Event()

    def hook(stage: str) -> None:
        state.setdefault("stages", []).append(stage)
        if stage == pause_stage:
            paused.set()
            if not release.wait(timeout):
                raise d25.PaginationSafetyError("synthetic batch read handshake timeout")

    def run() -> None:
        conn: sqlite3.Connection | None = None
        try:
            conn = d25.open_connection(stream)
            state["result"] = d25.fetch_page_batch(
                stream,
                conn,
                context,
                cursor=cursor,
                page_size=page_size,
                max_pages=max_pages,
                read_hook=hook,
            )
        except BaseException as exc:
            state["error"] = exc
        finally:
            if conn is not None:
                try:
                    state["in_transaction_after"] = bool(conn.in_transaction)
                except Exception:
                    state["in_transaction_after"] = True
                d25.close_connection(conn)
            if not paused.is_set():
                paused.set()

    thread = threading.Thread(target=run)
    thread.start()
    if not paused.wait(timeout):
        release.set()
        thread.join(timeout)
        raise BatchPageError("batch reader handshake timeout")
    return thread, paused, release, state


def finish_batch_reader(
    thread: threading.Thread,
    release: threading.Event,
    state: dict[str, Any],
    *,
    timeout: float = d26.HANDSHAKE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    release.set()
    thread.join(timeout)
    if thread.is_alive():
        raise BatchPageError("batch reader thread unfinished")
    return state


def _scenario_baseline(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "batch_matches_sequential_baseline_and_audit_cost"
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
        entities = ("ent-a", "ent-b", "ent-c", "ent-d", "ent-e", "ent-f")
        specs: list[tuple[Any, ...]] = []
        for entity_id in entities:
            short = entity_id.split("-")[1]
            for version in range(1, 11):
                specs.append(
                    (
                        f"evt-{short}-{version:02d}",
                        "entity.upsert",
                        entity_id,
                        version,
                        f"value-{short}-{version:02d}",
                    )
                )
        _expect(len(specs) == 60, "fixture size")
        d27._seed(stream, wc, ctx, specs)
        summary["total_events"] = len(specs)
        summary["page_size"] = 2
        summary["batch_max_pages"] = 4

        baseline_pages: list[dict[str, Any]] = []
        baseline_counts, restore_baseline = _instrument_audit()
        started = time.perf_counter_ns()
        try:
            cursor: Any = None
            while True:
                page = d25.fetch_page(stream, wc, ctx, cursor=cursor, page_size=2)
                _expect(page["ok"] is True, "baseline page failed")
                baseline_pages.append(page)
                cursor = page["next_cursor"]
                if page["has_more"] is False:
                    break
        finally:
            restore_baseline()
        summary["baseline_duration_us"] = (
            time.perf_counter_ns() - started
        ) // 1000
        summary["baseline_pages"] = len(baseline_pages)
        summary["baseline_audit_calls"] = baseline_counts["audit_calls"]
        summary["baseline_query_calls"] = baseline_counts["query_calls"]
        summary["baseline_scanned_event_rows"] = baseline_counts["scanned_event_rows"]
        summary["baseline_scanned_total_rows"] = baseline_counts["scanned_total_rows"]

        batch_pages: list[dict[str, Any]] = []
        batches = 0
        batch_counts, restore_batch = _instrument_audit()
        started = time.perf_counter_ns()
        try:
            cursor = None
            while True:
                batch = d25.fetch_page_batch(
                    stream, wc, ctx, cursor=cursor, page_size=2, max_pages=4
                )
                _expect(batch["ok"] is True, "batch fetch failed")
                batches += 1
                batch_pages.extend(batch["pages"])
                cursor = batch["next_cursor"]
                if batch["has_more"] is False:
                    break
        finally:
            restore_batch()
        summary["batch_duration_us"] = (
            time.perf_counter_ns() - started
        ) // 1000
        summary["batch_count"] = batches
        summary["batch_audit_calls"] = batch_counts["audit_calls"]
        summary["batch_query_calls"] = batch_counts["query_calls"]
        summary["batch_scanned_event_rows"] = batch_counts["scanned_event_rows"]
        summary["batch_scanned_total_rows"] = batch_counts["scanned_total_rows"]
        summary["audit_rows_per_call"] = batch_counts["first_total_rows"]
        _expect(
            baseline_counts["first_total_rows"] == batch_counts["first_total_rows"],
            "audit row scan basis changed",
        )
        _expect(
            batch_pages == baseline_pages,
            "batch pages differ from sequential baseline",
        )
        _expect(
            [_page_sequences({"pages": [page]}) for page in batch_pages]
            == [[[e["sequence_no"] for e in page["events"]]] for page in baseline_pages],
            "page sequence mismatch",
        )
        checks["sequential_baseline_and_batch_pages_field_equal"] = True
        checks["page_sequence_and_has_more_match_sequential"] = True
        _expect(
            baseline_counts["audit_calls"] == summary["baseline_pages"]
            and batch_counts["audit_calls"] == batches
            and baseline_counts["query_calls"] == summary["baseline_pages"]
            and batch_counts["query_calls"] == batches
            and baseline_counts["scanned_event_rows"]
            == summary["baseline_pages"] * summary["total_events"]
            and batch_counts["scanned_event_rows"]
            == batches * summary["total_events"]
            and baseline_counts["scanned_total_rows"]
            == baseline_counts["audit_calls"] * baseline_counts["first_total_rows"]
            and batch_counts["scanned_total_rows"]
            == batch_counts["audit_calls"] * batch_counts["first_total_rows"]
            and batch_counts["audit_calls"] < baseline_counts["audit_calls"]
            and batch_counts["scanned_event_rows"]
            < baseline_counts["scanned_event_rows"]
            and batch_counts["scanned_total_rows"]
            < baseline_counts["scanned_total_rows"]
            and summary["baseline_duration_us"] >= 0
            and summary["batch_duration_us"] >= 0,
            "instrumented audit call/row counts invalid",
        )
        checks["instrumented_audit_calls_and_scanned_rows_reduced"] = True

        for page in batch_pages:
            applied = d25.apply_page(receiver, rc, ctx, page)
            _expect(applied["ok"] is True, "receiver apply failed")
        counts = d29._receiver_counts(rc, ctx)
        state = d25.receiver_state(receiver, rc, ctx)
        cp = d29._checkpoint_row(rc, ctx)
        _expect(
            counts == (1, 6, 60, 1)
            and state["last_sequence_no"] == 60
            and state["deletion_watermark"] == 0
            and state["instance_generation"] == 1
            and cp is not None
            and (cp[2], cp[3], cp[4], cp[7], cp[8], cp[9], cp[10])
            == (1, 60, 0, 6, 6, 0, 60),
            "receiver state after batch apply mismatch",
        )
        for entity_id in entities:
            short = entity_id.split("-")[1]
            ent = d25.entity_state(receiver, rc, ctx, entity_id)
            _expect(
                ent["version"] == 10
                and ent["state"] == "active"
                and ent["value"] == f"value-{short}-10",
                "receiver entity content mismatch",
            )
        summary["receiver_projection_rows"] = counts[1]
        summary["receiver_dedup_rows"] = counts[2]
        summary["receiver_checkpoint_rows"] = counts[3]
        checks["receiver_projection_dedup_sync_checkpoint_match_expected"] = True

        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert",
            entity_id="ent-a",
            version=10,
            value="value-a-10",
            event_id="evt-a-10",
            sequence_no=61,
        )
        dup_batch = d25.fetch_page_batch(
            stream, wc, ctx, cursor=cursor, page_size=2, max_pages=2
        )
        _expect(
            dup_batch["ok"] is True
            and _page_sequences(dup_batch) == [[61]]
            and dup_batch["has_more"] is False,
            "duplicate batch page mismatch",
        )
        dup_apply = d25.apply_page(receiver, rc, ctx, dup_batch["pages"][0])
        _expect(
            dup_apply["ok"] is True
            and dup_apply["applied"] == 0
            and dup_apply["duplicates"] == 1
            and d25.receiver_state(receiver, rc, ctx)["last_sequence_no"] == 61
            and d29._receiver_counts(rc, ctx) == (1, 6, 60, 1),
            "valid duplicate not skipped correctly",
        )
        summary["duplicate_events_skipped"] = dup_apply["duplicates"]
        checks["valid_later_duplicate_skipped_preserving_history"] = True
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_boundaries(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "batch_boundaries_has_more_and_whole_batch_rejections"
    checks, summary = _new_scenario(name)
    ws, anchors, stream, receiver = d25.create_d25_workspace(owned_workspaces)
    wc: sqlite3.Connection | None = None
    try:
        wc = d25.open_connection(stream)
        ctx = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        profile = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "profile.events"
        )
        empty = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=3
        )
        _expect(
            empty["ok"] is True
            and len(empty["pages"]) == 1
            and empty["pages"][0]["events"] == []
            and empty["has_more"] is False
            and empty["pages"][0]["has_more"] is False
            and empty["next_cursor"] == empty["pages"][0]["next_cursor"],
            "empty stream batch mismatch",
        )
        summary["empty_stream_batches"] += 1
        d27._seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
                ("evt-a3", "entity.upsert", "ent-a", 3, "five"),
                ("evt-b3", "entity.upsert", "ent-b", 3, "six"),
            ],
        )
        d27._seed(
            stream, wc, profile,
            [("evt-p1", "entity.upsert", "ent-p", 1, "p-one")],
        )
        exact_batch = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=d25.MAX_BATCH_PAGES
        )
        _expect(
            exact_batch["ok"] is True
            and _page_sequences(exact_batch) == [[1, 2], [3, 4], [5, 6]]
            and [p["has_more"] for p in exact_batch["pages"]] == [True, True, False]
            and exact_batch["has_more"] is False,
            "exact full pages batch mismatch",
        )
        summary["exact_full_batches"] += 1
        tail_partial = d25.fetch_page_batch(
            stream, wc, ctx, page_size=4, max_pages=3
        )
        _expect(
            tail_partial["ok"] is True
            and _page_sequences(tail_partial) == [[1, 2, 3, 4], [5, 6]]
            and [p["has_more"] for p in tail_partial["pages"]] == [True, False]
            and tail_partial["has_more"] is False,
            "tail partial pages batch mismatch",
        )
        summary["tail_partial_batches"] += 1
        cap1 = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=2
        )
        _expect(
            cap1["ok"] is True
            and _page_sequences(cap1) == [[1, 2], [3, 4]]
            and [p["has_more"] for p in cap1["pages"]] == [True, True]
            and cap1["has_more"] is True,
            "cap first batch mismatch",
        )
        summary["cap_truncation_batches"] += 1
        cap2 = d25.fetch_page_batch(
            stream, wc, ctx, cursor=cap1["next_cursor"], page_size=2, max_pages=2
        )
        _expect(
            cap2["ok"] is True
            and _page_sequences(cap2) == [[5, 6]]
            and cap2["pages"][0]["has_more"] is False
            and cap2["has_more"] is False
            and cap1["pages"] + cap2["pages"] == exact_batch["pages"],
            "cap continuation batch mismatch",
        )
        summary["cap_truncation_batches"] += 1
        tail_empty = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=exact_batch["next_cursor"], page_size=2, max_pages=5,
        )
        _expect(
            tail_empty["ok"] is True
            and len(tail_empty["pages"]) == 1
            and tail_empty["pages"][0]["events"] == []
            and tail_empty["pages"][0]["has_more"] is False
            and tail_empty["has_more"] is False
            and tail_empty["next_cursor"] == exact_batch["next_cursor"],
            "tail empty page batch mismatch",
        )
        summary["tail_empty_batches"] += 1

        parameter_cases = (
            (2, 0), (2, -1), (2, d25.MAX_BATCH_PAGES + 1),
            (2, True), (2, False), (2, 2.0), (2, "2"), (2, None),
            (0, 2), (-1, 2), (d25.MAX_PAGE_SIZE + 1, 2),
            (True, 2), (2.0, 2), ("2", 2),
        )
        for page_size, max_pages in parameter_cases:
            result = d25.fetch_page_batch(
                stream, wc, ctx, page_size=page_size, max_pages=max_pages
            )
            _expect(
                _error_fields_ok(result, "invalid_request", 400)
                and not wc.in_transaction,
                "exception parameter not rejected",
            )
            summary["invalid_parameter_rejections"] += 1
        for bad_cursor in ("cur.bad", 123):
            result = d25.fetch_page_batch(
                stream, wc, ctx, cursor=bad_cursor, page_size=2, max_pages=2
            )
            _expect(
                _error_fields_ok(result, "resync_required", 409)
                and result.get("snapshot_required") is True
                and not wc.in_transaction,
                "invalid cursor not rejected",
            )
            summary["invalid_cursor_rejections"] += 1
        profile_page = d25.fetch_page(stream, wc, profile, page_size=2)
        _expect(profile_page["ok"] is True, "profile page failed")
        cross = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=profile_page["next_cursor"], page_size=2, max_pages=2,
        )
        _expect(
            _error_fields_ok(cross, "resync_required", 409)
            and cross.get("snapshot_required") is True
            and not wc.in_transaction,
            "cross scope cursor not rejected",
        )
        summary["cross_scope_cursor_rejections"] += 1

        saved_event = wc.execute(
            "SELECT * FROM stream_events WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND sequence_no=5",
            d29._scope_params(ctx),
        ).fetchone()
        source_digest = d27._file_digest(stream["path"])
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE owner_id=? AND "
            "character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=5",
            ('{"entity_id":"ent-a"}',) + d29._scope_params(ctx),
        )
        corrupt_result = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=2
        )
        _expect(
            _error_fields_ok(corrupt_result, "resync_required", 409)
            and corrupt_result.get("snapshot_required") is True
            and d27._file_digest(stream["path"]) != source_digest
            and not wc.in_transaction
            and d27._sidecars_absent(stream["path"]),
            "out-of-batch corruption not rejected as whole batch",
        )
        summary["whole_batch_corruptions_rejected"] += 1
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE owner_id=? AND "
            "character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=5",
            (saved_event[13],) + d29._scope_params(ctx),
        )
        saved_identity = wc.execute(
            "SELECT payload_hash FROM stream_event_identities WHERE owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND event_id='evt-a2'",
            d29._scope_params(ctx),
        ).fetchone()
        wc.execute(
            "UPDATE stream_event_identities SET payload_hash=? WHERE owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND event_id='evt-a2'",
            ("0" * 64,) + d29._scope_params(ctx),
        )
        batch_reject = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=3
        )
        _expect(
            _error_fields_ok(batch_reject, "resync_required", 409)
            and batch_reject.get("snapshot_required") is True
            and not wc.in_transaction,
            "identity corruption not rejected as whole batch",
        )
        summary["whole_batch_corruptions_rejected"] += 1
        wc.execute(
            "UPDATE stream_event_identities SET payload_hash=? WHERE owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND event_id='evt-a2'",
            (saved_identity[0],) + d29._scope_params(ctx),
        )
        restored = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=d25.MAX_BATCH_PAGES
        )
        _expect(restored == exact_batch, "restored batch differs from baseline")

        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-a", version=4,
            value="seven", event_id="evt-a4",
        )
        summary["reaudit_after_commit_checks"] += 1
        after_commit = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=exact_batch["next_cursor"], page_size=2, max_pages=2,
        )
        _expect(
            after_commit["ok"] is True
            and _page_sequences(after_commit) == [[7]]
            and after_commit["has_more"] is False,
            "new commit not seen by next batch",
        )
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE owner_id=? AND "
            "character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=5",
            ('{"entity_id":"ent-a"}',) + d29._scope_params(ctx),
        )
        between_reject = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=exact_batch["next_cursor"], page_size=2, max_pages=2,
        )
        _expect(
            _error_fields_ok(between_reject, "resync_required", 409)
            and between_reject.get("snapshot_required") is True
            and not wc.in_transaction,
            "between-batch corruption not rejected",
        )
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE owner_id=? AND "
            "character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=5",
            (saved_event[13],) + d29._scope_params(ctx),
        )
        after_between = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=exact_batch["next_cursor"], page_size=2, max_pages=2,
        )
        _expect(
            after_between["ok"] is True and _page_sequences(after_between) == [[7]],
            "re-audit after between-batch corruption failed",
        )
        summary["reaudit_after_between_corruption_checks"] += 1

        old_cursor = after_commit["next_cursor"]
        d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
        for kwargs in (
            {"cursor": old_cursor},
            {"cursor": None},
        ):
            rejected = d25.fetch_page_batch(
                stream, wc, ctx, page_size=2, max_pages=2, **kwargs
            )
            _expect(
                _error_fields_ok(rejected, "resync_required", 409)
                and rejected.get("snapshot_required") is True
                and not wc.in_transaction,
                "cleanup stale batch cursor not rejected",
            )
            summary["old_cursor_rejections"] += 1
        snap = d25.fetch_snapshot(stream, wc, ctx)
        _expect(
            snap["ok"] is True and snap["snapshot"]["deletion_watermark"] == 2,
            "cleanup snapshot failed",
        )
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-a", version=5,
            value="eight", event_id="evt-a5",
        )
        clean_batch = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=snap["snapshot"]["next_cursor"], page_size=2, max_pages=2,
        )
        _expect(
            clean_batch["ok"] is True
            and _page_sequences(clean_batch) == [[8]]
            and clean_batch["has_more"] is False,
            "cleanup snapshot cursor batch failed",
        )
        summary["cleanup_snapshot_batches"] += 1

        old_gen_cursor = clean_batch["next_cursor"]
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        stale_reject = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=old_gen_cursor, page_size=2, max_pages=2,
        )
        _expect(
            _error_fields_ok(stale_reject, "resync_required", 409)
            and stale_reject.get("snapshot_required") is True
            and not wc.in_transaction,
            "old generation cursor not rejected",
        )
        summary["stale_generation_cursor_rejections"] += 1
        new_gen_empty = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=2
        )
        _expect(
            new_gen_empty["ok"] is True
            and new_gen_empty["pages"][0]["events"] == []
            and new_gen_empty["server_instance_id"] == "srv-instance-2"
            and new_gen_empty["instance_generation"] == 2
            and new_gen_empty["has_more"] is False,
            "gen2 empty batch mismatch",
        )
        summary["generation_switches"] += 1
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-x", version=1,
            value="gen2-one", event_id="evt-g1", sequence_no=1,
        )

        thread, paused, release, state = spawn_batch_reader(
            stream, ctx, pause_stage="after_state", page_size=2, max_pages=2
        )
        _expect(paused.is_set(), "batch reader not paused")
        exc, elapsed, value = d26._busy_attempt(
            lambda: d25.append_event(
                stream, wc, ctx,
                event_type="entity.upsert", entity_id="ent-y", version=1,
                value="gen2-two", event_id="evt-g2", sequence_no=2,
            )
        )
        _expect(
            d26._busy_wait_ok(exc, elapsed)
            and value is None
            and paused.is_set()
            and not wc.in_transaction,
            "writer did not busy-wait bounded on batch reader",
        )
        summary["writer_busy_blocked"] += 1
        done = finish_batch_reader(thread, release, state)
        paused_result = done.get("result")
        _expect(
            done.get("error") is None
            and done.get("in_transaction_after") is False
            and paused_result is not None
            and paused_result["ok"] is True
            and _page_sequences(paused_result) == [[1]],
            "paused batch reader view invalid",
        )
        summary["paused_batch_views"] += 1
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-y", version=1,
            value="gen2-two", event_id="evt-g2", sequence_no=2,
        )
        summary["writer_retry_commits"] += 1
        committed_batch = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=paused_result["next_cursor"], page_size=2, max_pages=2,
        )
        _expect(
            committed_batch["ok"] is True
            and _page_sequences(committed_batch) == [[2]]
            and committed_batch["has_more"] is False,
            "post-handoff batch did not see commit",
        )
        summary["post_commit_batches"] += 1
        checks["empty_stream_exact_and_tail_partial_has_more"] = True
        checks["cap_truncation_and_continuation_has_more"] = True
        checks["strict_parameter_and_cursor_validation"] = True
        checks["invalid_cursor_and_cross_scope_rejected"] = True
        checks["out_of_batch_corruption_rejects_whole_batch_without_payload"] = True
        checks["next_batch_reaudits_new_commit_and_between_batch_corruption"] = True
        checks["watermark_cleanup_and_generation_stale_cursors_rejected"] = True
        checks["dual_connection_batch_handoff_bounded_and_clean"] = True
        _expect(
            not wc.in_transaction
            and len(d25._WRITE_TX_REGISTRY) == 0
            and d27._sidecars_absent(stream["path"]),
            "source lock or write residue",
        )
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_partial_apply(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "batch_partial_apply_reopen_response_loss_and_cleanup"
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
        specs: list[tuple[Any, ...]] = []
        for version in range(1, 7):
            specs.append((f"evt-a{version}", "entity.upsert", "ent-a", version, f"value-a-{version}"))
            specs.append((f"evt-b{version}", "entity.upsert", "ent-b", version, f"value-b-{version}"))
        d27._seed(stream, wc, ctx, specs)
        profile_spec = [("evt-p1", "entity.upsert", "ent-p", 1, "profile-value")]
        d27._seed(stream, wc, profile, profile_spec)
        profile_page = d25.fetch_page(stream, wc, profile, page_size=2)
        _expect(
            d25.apply_page(receiver, rc, profile, profile_page)["ok"] is True,
            "profile apply failed",
        )
        profile_saved = d29._dump_scope(rc, profile)
        baseline: list[dict[str, Any]] = []
        cursor: Any = None
        while True:
            page = d25.fetch_page(stream, wc, ctx, cursor=cursor, page_size=2)
            _expect(page["ok"] is True, "baseline page failed")
            baseline.append(page)
            cursor = page["next_cursor"]
            if page["has_more"] is False:
                break
        _expect(len(baseline) == 6, "baseline page count")

        batch1 = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=3
        )
        _expect(
            batch1["ok"] is True
            and batch1["pages"] == baseline[:3]
            and batch1["has_more"] is True
            and len(batch1["pages"]) == 3,
            "initial batch mismatch",
        )
        for page in batch1["pages"][:2]:
            _expect(d25.apply_page(receiver, rc, ctx, page)["ok"] is True, "partial apply failed")
            summary["pages_committed"] += 1
        _expect(
            d25.receiver_state(receiver, rc, ctx)["last_sequence_no"] == 4
            and d29._dump_scope(rc, profile) == profile_saved,
            "partial apply state mismatch",
        )
        summary["profile_unchanged_checks"] += 1
        d25.close_connection(wc)
        d25.close_connection(rc)
        wc = d25.open_connection(stream)
        rc = d25.open_connection(receiver)
        summary["reopen_cycles"] += 1
        resume_cursor = batch1["pages"][1]["next_cursor"]
        batch2 = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=resume_cursor, page_size=2, max_pages=2,
        )
        _expect(
            batch2["ok"] is True
            and batch2["pages"] == baseline[2:4]
            and batch2["has_more"] is True,
            "partial resume batch mismatch",
        )
        for page in batch2["pages"]:
            _expect(d25.apply_page(receiver, rc, ctx, page)["ok"] is True, "resume apply failed")
            summary["pages_committed"] += 1
            summary["partial_resume_pages"] += 1
        summary["partial_resume_baseline_matches"] += 1
        _expect(
            d25.receiver_state(receiver, rc, ctx)["last_sequence_no"] == 8
            and d29._dump_scope(rc, profile) == profile_saved,
            "resume receiver state mismatch",
        )
        summary["profile_unchanged_checks"] += 1

        batch3 = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=batch2["pages"][-1]["next_cursor"], page_size=2, max_pages=2,
        )
        _expect(
            batch3["ok"] is True
            and batch3["pages"] == baseline[4:6]
            and batch3["has_more"] is False,
            "final batch mismatch",
        )

        def after_commit(stage: str) -> None:
            if stage == "after_commit":
                raise RuntimeError("secret-batch-response-lost")

        lost = d25.apply_page(
            receiver, rc, ctx, batch3["pages"][0], fault_hook=after_commit
        )
        _expect(
            lost["ok"] is False and lost["code"] == "synthetic_failure"
            and "secret-batch-response-lost" not in json.dumps(lost),
            "response loss failure classification",
        )
        summary["response_loss_commits"] += 1
        summary["pages_committed"] += 1
        committed_dump = d29._dump_scope(rc, ctx)
        _expect(
            d25.receiver_state(receiver, rc, ctx)["last_sequence_no"] == 10
            and d29._dump_scope(rc, profile) == profile_saved,
            "response loss not committed or profile changed",
        )
        summary["profile_unchanged_checks"] += 1
        d25.close_connection(rc)
        rc = d25.open_connection(receiver)
        summary["reopen_cycles"] += 1
        replay = d25.apply_page(receiver, rc, ctx, batch3["pages"][0])
        _expect(
            replay["ok"] is True and replay["replayed"] is True
            and replay["applied"] == 0 and replay["duplicates"] == 2
            and d29._dump_scope(rc, ctx) == committed_dump,
            "response loss replay mismatch",
        )
        summary["response_loss_replays"] += 1
        batch4 = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=batch3["pages"][0]["next_cursor"], page_size=2, max_pages=2,
        )
        _expect(
            batch4["ok"] is True
            and batch4["pages"] == baseline[5:6]
            and batch4["has_more"] is False,
            "response loss continuation batch mismatch",
        )
        _expect(
            d25.apply_page(receiver, rc, ctx, batch4["pages"][0])["ok"] is True,
            "final page apply failed",
        )
        summary["pages_committed"] += 1
        counts = d29._receiver_counts(rc, ctx)
        state = d25.receiver_state(receiver, rc, ctx)
        cp = d29._checkpoint_row(rc, ctx)
        ent_a = d25.entity_state(receiver, rc, ctx, "ent-a")
        ent_b = d25.entity_state(receiver, rc, ctx, "ent-b")
        _expect(
            counts == (1, 2, 12, 1)
            and state["last_sequence_no"] == 12
            and ent_a["value"] == "value-a-6"
            and ent_b["value"] == "value-b-6"
            and cp is not None
            and (cp[2], cp[3], cp[7], cp[8], cp[9], cp[10])
            == (1, 12, 2, 2, 0, 12)
            and d29._dump_scope(rc, profile) == profile_saved,
            "final receiver tables or profile mismatch",
        )
        summary["profile_unchanged_checks"] += 1
        summary["final_projection_rows"] = counts[1]
        summary["final_dedup_rows"] = counts[2]
        summary["final_checkpoint_rows"] = counts[3]
        checks["partial_pages_committed_and_reopen_resumed_from_committed_cursor"] = True
        checks["partial_resume_matches_sequential_baseline"] = True
        checks["response_loss_commit_replay_and_batch_continuation"] = True
        checks["cross_scope_receiver_rows_preserved"] = True
        checks["final_receiver_projection_dedup_sync_checkpoint_match_expected"] = True
        checks["source_anchors_protected"] = d22.verify_workspace_anchors(anchors)
    finally:
        checks["cleanup_ok"] = d27._cleanup_case(ws, stream, receiver, [wc, rc])
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "batch_matches_sequential_baseline_and_audit_cost":
        total = summary["total_events"]
        pages = summary["baseline_pages"]
        batches = summary["batch_count"]
        per_call = summary["audit_rows_per_call"]
        return bool(
            total == 60
            and summary["page_size"] == 2
            and summary["batch_max_pages"] == 4
            and pages == 30
            and batches == 8
            and per_call >= total
            and summary["baseline_audit_calls"] == pages
            and summary["batch_audit_calls"] == batches
            and summary["baseline_query_calls"] == pages
            and summary["batch_query_calls"] == batches
            and summary["baseline_scanned_event_rows"] == pages * total
            and summary["batch_scanned_event_rows"] == batches * total
            and summary["baseline_scanned_total_rows"] == pages * per_call
            and summary["batch_scanned_total_rows"] == batches * per_call
            and summary["batch_audit_calls"] < summary["baseline_audit_calls"]
            and summary["batch_scanned_event_rows"]
            < summary["baseline_scanned_event_rows"]
            and summary["batch_scanned_total_rows"]
            < summary["baseline_scanned_total_rows"]
            and summary["duplicate_events_skipped"] == 1
            and summary["receiver_projection_rows"] == 6
            and summary["receiver_dedup_rows"] == 60
            and summary["receiver_checkpoint_rows"] == 1
        )
    if name == "batch_boundaries_has_more_and_whole_batch_rejections":
        return bool(
            summary["empty_stream_batches"] == 1
            and summary["exact_full_batches"] == 1
            and summary["tail_partial_batches"] == 1
            and summary["cap_truncation_batches"] == 2
            and summary["tail_empty_batches"] == 1
            and summary["invalid_parameter_rejections"] == 14
            and summary["invalid_cursor_rejections"] == 2
            and summary["cross_scope_cursor_rejections"] == 1
            and summary["whole_batch_corruptions_rejected"] == 2
            and summary["reaudit_after_commit_checks"] == 1
            and summary["reaudit_after_between_corruption_checks"] == 1
            and summary["old_cursor_rejections"] == 2
            and summary["cleanup_snapshot_batches"] == 1
            and summary["stale_generation_cursor_rejections"] == 1
            and summary["generation_switches"] == 1
            and summary["writer_busy_blocked"] == 1
            and summary["paused_batch_views"] == 1
            and summary["writer_retry_commits"] == 1
            and summary["post_commit_batches"] == 1
        )
    if name == "batch_partial_apply_reopen_response_loss_and_cleanup":
        return bool(
            summary["pages_committed"] == 6
            and summary["partial_resume_pages"] == 2
            and summary["partial_resume_baseline_matches"] == 1
            and summary["response_loss_commits"] == 1
            and summary["response_loss_replays"] == 1
            and summary["reopen_cycles"] == 2
            and summary["profile_unchanged_checks"] == 4
            and summary["final_projection_rows"] == 2
            and summary["final_dedup_rows"] == 12
            and summary["final_checkpoint_rows"] == 1
        )
    return False


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    }


def validate_batch_page_report(report: Any) -> None:
    keys = {
        "format", "format_version", "synthetic_only", "test_only", "status",
        "scenarios", "redaction_policy", "cleanup", "duration_ms", "limits",
    }
    if type(report) is not dict or set(report) != keys:
        raise BatchPageError("report fields invalid")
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
        raise BatchPageError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise BatchPageError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise BatchPageError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise BatchPageError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise BatchPageError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise BatchPageError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if not d25._is_nonneg_int(summary[key]):
                raise BatchPageError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise BatchPageError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise BatchPageError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise BatchPageError("report cleanup invalid")
    if report["status"] != (
        "ok" if all_passed and cleanup["workspace_removed"] else "failed"
    ):
        raise BatchPageError("report status mismatch")
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    raw_tokens = (
        "owner-alpha", "character-alpha", "pairing-alpha", "principal-alpha",
        "source-01", "evt-", "ent-", "srv-", "cur.", "secret-",
        "SELECT ", "sqlite", "synthetic_failure",
    )
    if (
        "/" in serialized or "\\" in serialized or "\x00" in serialized
        or any(ord(ch) < 32 for ch in serialized)
        or any(token in serialized for token in raw_tokens)
    ):
        raise BatchPageError("report contains raw content or path")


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


def run_batch_page_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        ("batch_matches_sequential_baseline_and_audit_cost", _scenario_baseline),
        ("batch_boundaries_has_more_and_whole_batch_rejections", _scenario_boundaries),
        ("batch_partial_apply_reopen_response_loss_and_cleanup", _scenario_partial_apply),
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
    validate_batch_page_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_batch_page_drill.py",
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
            "D30 有界批量分页演练；仅本地自建合成工作区，"
            "无外部路径或任意命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D30 批量分页 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D30 专项单元测试"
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
                "test_batch_page_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_batch_page_drill()
    except Exception:
        report = _failure_report()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
