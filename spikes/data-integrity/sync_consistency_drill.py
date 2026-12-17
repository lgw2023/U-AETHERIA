#!/usr/bin/env python3
"""D26 事件同步读取一致性与并发交接演练。

直接复用并加固 D25 实际 fetch_page/fetch_snapshot 与合成流写函数：
读取响应在单一 SQLite 读事务内完成，多 SELECT 之间发生真实写事务时仍对应
同一已提交视图；双受控连接确定性握手验证旧视图、真实 SQLITE_BUSY 阻塞、
解锁后提交成功、水位/实例切换旧游标 resync 与快照安全恢复；同时验证
读/写钩子错误与中断、调用方事务保护、锁超时、清理与脱敏。仅本地合成夹具。
"""
from __future__ import annotations

import argparse
import hashlib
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

REPORT_FORMAT = "u-aetheria.sync-consistency-report-v1"
REPORT_VERSION = 1
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
SCENARIO_NAMES = (
    "page_view_consistency_and_writer_handoff",
    "snapshot_watermark_rotation_view_consistency",
    "lock_timeout_error_interrupt_and_cleanup_boundaries",
)
SCENARIO_CHECKS = {
    "page_view_consistency_and_writer_handoff": (
        "paused_reader_saw_single_committed_view_during_writer_attempt",
        "writer_blocked_on_reader_read_lock_with_real_busy_wait_then_retry_committed",
        "uncommitted_writer_append_hidden_from_concurrent_reader",
        "next_requests_see_new_commits_and_actual_projection_rows",
        "read_transactions_released_and_no_sidecars_left",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "snapshot_watermark_rotation_view_consistency": (
        "snapshot_paused_read_busy_writer_keeps_single_committed_view",
        "snapshot_uncommitted_watermark_hidden_from_reader",
        "watermark_change_old_cursor_resync_and_snapshot_recovery",
        "page_paused_read_rotation_writer_busy_keeps_single_committed_view",
        "uncommitted_rotation_hidden_and_new_generation_recovery",
        "subsequent_incremental_pages_and_projection_consistent",
        "read_transactions_released_and_no_sidecars_left",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "lock_timeout_error_interrupt_and_cleanup_boundaries": (
        "read_hook_error_and_interrupt_rollback_release_locks",
        "write_hook_error_and_interrupt_rollback_no_partial_state",
        "caller_transactions_rejected_without_rollback_and_sentinel_preserved",
        "exclusive_lock_bounded_busy_timeout_then_unlock_success",
        "unowned_plain_journal_rejected_without_delete_and_read_tx_preserved",
        "no_partial_write_lock_leak_or_sidecar_residue",
        "source_anchors_protected",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "page_view_consistency_and_writer_handoff": (
        "paused_page_views",
        "writer_busy_blocked",
        "writer_retry_commit",
        "uncommitted_append_hidden",
        "new_page_requests",
        "receiver_projection_rows",
        "receiver_state_rows",
    ),
    "snapshot_watermark_rotation_view_consistency": (
        "snapshot_views_matched_baseline",
        "page_views_matched_baseline",
        "busy_writers_blocked",
        "uncommitted_writes_hidden",
        "old_cursor_resync",
        "snapshots_recovered",
        "incremental_pages_applied",
        "final_projection_rows",
    ),
    "lock_timeout_error_interrupt_and_cleanup_boundaries": (
        "read_hook_interruptions_released",
        "write_hook_aborts_rolled_back",
        "caller_transaction_guards",
        "lock_timeout_busy_observed",
        "unlock_then_success",
        "unowned_journal_rejections",
        "final_projection_rows",
    ),
}
FIXED_LIMITS = [
    "synthetic_local_dual_connection_drill_only",
    "rollback_journal_delete_mode_bounded_busy_timeout_not_production_policy",
    "sync_consistency_not_production_exactly_once_or_sla",
    "reports_never_include_raw_content_ids_keys_paths_sql_or_errors",
]
BUSY_WAIT_MIN_SECONDS = 0.10
BUSY_WAIT_MAX_SECONDS = 2.0
HANDSHAKE_TIMEOUT_SECONDS = 5.0


class SyncConsistencyError(Exception):
    """D26 公共脱敏错误基类（不携带原始数据或异常文本）。"""


def _expect(condition: Any, message: str) -> None:
    if condition is not True:
        raise SyncConsistencyError(message)


def _sidecars_absent(path: Path) -> bool:
    return all(
        not os.path.lexists(str(path) + suffix) for suffix in cd.SIDECAR_SUFFIXES
    )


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
    for conn in conns:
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


def _spawn_reader(
    stream: dict[str, Any],
    context: dict[str, Any],
    kind: str,
    *,
    pause_stage: str,
    cursor: Any = None,
    page_size: int = 2,
    timeout: float = HANDSHAKE_TIMEOUT_SECONDS,
) -> tuple[threading.Thread, threading.Event, threading.Event, dict[str, Any]]:
    state: dict[str, Any] = {}
    paused = threading.Event()
    release = threading.Event()

    def hook(stage: str) -> None:
        stages = state.setdefault("stages", [])
        stages.append(stage)
        if stage == pause_stage:
            paused.set()
            if not release.wait(timeout):
                raise d25.PaginationSafetyError("synthetic read handshake timeout")

    def run() -> None:
        conn: sqlite3.Connection | None = None
        try:
            conn = d25.open_connection(stream)
            if kind == "page":
                state["result"] = d25.fetch_page(
                    stream,
                    conn,
                    context,
                    cursor=cursor,
                    page_size=page_size,
                    read_hook=hook,
                )
            else:
                state["result"] = d25.fetch_snapshot(
                    stream, conn, context, read_hook=hook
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
        raise SyncConsistencyError("reader handshake timeout")
    return thread, paused, release, state


def _finish_reader(
    thread: threading.Thread,
    release: threading.Event,
    state: dict[str, Any],
    *,
    timeout: float = HANDSHAKE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    release.set()
    thread.join(timeout)
    if thread.is_alive():
        raise SyncConsistencyError("reader thread unfinished")
    return state


def _spawn_uncommitted_writer(
    stream: dict[str, Any],
    action: Callable[[sqlite3.Connection, Callable[[str], None]], Any],
    *,
    timeout: float = HANDSHAKE_TIMEOUT_SECONDS,
) -> tuple[threading.Thread, threading.Event, threading.Event, dict[str, Any]]:
    state: dict[str, Any] = {}
    staged = threading.Event()
    release = threading.Event()

    def hook(stage: str) -> None:
        if stage == "before_commit":
            staged.set()
            if not release.wait(timeout):
                raise d25.PaginationSafetyError("synthetic write handshake timeout")

    def run() -> None:
        conn: sqlite3.Connection | None = None
        try:
            conn = d25.open_connection(stream)
            state["result"] = action(conn, hook)
        except BaseException as exc:
            state["error"] = exc
        finally:
            if conn is not None:
                try:
                    state["in_transaction_after"] = bool(conn.in_transaction)
                except Exception:
                    state["in_transaction_after"] = True
                d25.close_connection(conn)
            if not staged.is_set():
                staged.set()

    thread = threading.Thread(target=run)
    thread.start()
    if not staged.wait(timeout):
        release.set()
        thread.join(timeout)
        raise SyncConsistencyError("writer handshake timeout")
    return thread, staged, release, state


def _finish_writer(
    thread: threading.Thread,
    release: threading.Event,
    state: dict[str, Any],
    *,
    timeout: float = HANDSHAKE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    release.set()
    thread.join(timeout)
    if thread.is_alive():
        raise SyncConsistencyError("writer thread unfinished")
    return state


def _busy_attempt(
    action: Callable[[], Any],
) -> tuple[d25.PaginationBusyError | None, float, Any | None]:
    started = time.perf_counter()
    try:
        value = action()
    except d25.PaginationBusyError as exc:
        return exc, time.perf_counter() - started, None
    except BaseException as exc:
        return None, time.perf_counter() - started, exc
    return None, time.perf_counter() - started, value


def _busy_wait_ok(exc: Any, elapsed: float) -> bool:
    return bool(
        isinstance(exc, d25.PaginationBusyError)
        and BUSY_WAIT_MIN_SECONDS <= elapsed <= BUSY_WAIT_MAX_SECONDS
    )


def _seed_basic(
    stream: dict[str, Any],
    conn: sqlite3.Connection,
    context: dict[str, Any],
    count: int = 3,
) -> None:
    specs = (
        ("evt-s1", "entity.upsert", "ent-a", 1, "one"),
        ("evt-s2", "entity.upsert", "ent-b", 1, "two"),
        ("evt-s3", "entity.upsert", "ent-a", 2, "three"),
        ("evt-s4", "entity.upsert", "ent-b", 2, "four"),
        ("evt-s5", "entity.upsert", "ent-a", 3, "five"),
    )
    for sequence_no, spec in enumerate(specs[:count], 1):
        event_id, event_type, entity_id, version, value = spec
        d25.append_event(
            stream,
            conn,
            context,
            event_type=event_type,
            entity_id=entity_id,
            version=version,
            value=value,
            event_id=event_id,
            sequence_no=sequence_no,
        )


def _scenario_page_consistency(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "page_view_consistency_and_writer_handoff"
    checks, summary = _new_scenario(name)
    ws, anchors, stream, receiver = d25.create_d25_workspace(owned_workspaces)
    wc: sqlite3.Connection | None = None
    rc: sqlite3.Connection | None = None
    cleanup_ok = False
    try:
        ctx = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        wc = d25.open_connection(stream)
        _seed_basic(stream, wc, ctx, count=2)
        baseline = d25.fetch_page(stream, wc, ctx, page_size=2)
        _expect(baseline["ok"] is True and len(baseline["events"]) == 2, "baseline page")
        thread, paused, release, state = _spawn_reader(
            stream, ctx, "page", pause_stage="after_state", page_size=2
        )
        _expect(paused.is_set(), "reader paused")
        exc, elapsed, value = _busy_attempt(
            lambda: d25.append_event(
                stream,
                wc,
                ctx,
                event_type="entity.upsert",
                entity_id="ent-a",
                version=2,
                value="three",
                event_id="evt-s3",
                sequence_no=3,
            )
        )
        _expect(
            _busy_wait_ok(exc, elapsed)
            and value is None
            and paused.is_set()
            and not wc.in_transaction,
            "writer busy wait while reader paused",
        )
        summary["writer_busy_blocked"] += 1
        state_done = _finish_reader(thread, release, state)
        _expect(
            state_done.get("error") is None
            and state_done.get("result") == baseline
            and state_done.get("in_transaction_after") is False,
            "reader old committed page",
        )
        summary["paused_page_views"] += 1
        d25.append_event(
            stream,
            wc,
            ctx,
            event_type="entity.upsert",
            entity_id="ent-a",
            version=2,
            value="three",
            event_id="evt-s3",
            sequence_no=3,
        )
        summary["writer_retry_commit"] += 1
        p3 = d25.fetch_page(
            stream, wc, ctx, cursor=baseline["next_cursor"], page_size=2
        )
        _expect(
            p3["ok"] is True
            and [e["sequence_no"] for e in p3["events"]] == [3]
            and p3["next_cursor"] != baseline["next_cursor"],
            "next page sees committed append",
        )
        summary["new_page_requests"] += 1
        tail_before = d25.fetch_page(
            stream, wc, ctx, cursor=p3["next_cursor"], page_size=2
        )
        wthread, _staged, wrelease, wstate = _spawn_uncommitted_writer(
            stream,
            lambda conn, hook: d25.append_event(
                stream,
                conn,
                ctx,
                event_type="entity.upsert",
                entity_id="ent-c",
                version=1,
                value="four",
                event_id="evt-s4",
                sequence_no=4,
                write_hook=hook,
            ),
        )
        rc = d25.open_connection(stream)
        uncommitted_view = d25.fetch_page(
            stream, rc, ctx, cursor=p3["next_cursor"], page_size=2
        )
        _expect(
            uncommitted_view == tail_before,
            "uncommitted append hidden from reader",
        )
        summary["paused_page_views"] += 1
        summary["uncommitted_append_hidden"] += 1
        d25.close_connection(rc)
        rc = None
        wdone = _finish_writer(wthread, wrelease, wstate)
        _expect(
            wdone.get("error") is None
            and wdone.get("in_transaction_after") is False,
            "uncommitted writer commit",
        )
        p4 = d25.fetch_page(
            stream, wc, ctx, cursor=p3["next_cursor"], page_size=2
        )
        _expect(
            p4["ok"] is True
            and [e["sequence_no"] for e in p4["events"]] == [4],
            "next request sees committed append",
        )
        summary["new_page_requests"] += 1
        rc = d25.open_connection(receiver)
        for page in (baseline, p3, p4):
            applied = d25.apply_page(receiver, rc, ctx, page)
            _expect(applied["ok"] is True, "receiver page apply")
        final_state = d25.receiver_state(receiver, rc, ctx)
        _expect(
            final_state["projection_rows"] == 3
            and final_state["active_rows"] == 3
            and final_state["dedup_rows"] == 4
            and final_state["last_sequence_no"] == 4
            and final_state["state_rows"] == 1
            and d25.entity_state(receiver, rc, ctx, "ent-a")["value"] == "three"
            and d25.entity_state(receiver, rc, ctx, "ent-b")["value"] == "two"
            and d25.entity_state(receiver, rc, ctx, "ent-c")["value"] == "four",
            "actual projection rows",
        )
        summary["receiver_projection_rows"] = final_state["projection_rows"]
        summary["receiver_state_rows"] = final_state["state_rows"]
        _expect(
            _sidecars_absent(stream["path"])
            and _sidecars_absent(receiver["path"])
            and not wc.in_transaction
            and not rc.in_transaction,
            "no sidecar or live transaction",
        )
        checks.update(
            {
                "paused_reader_saw_single_committed_view_during_writer_attempt": True,
                "writer_blocked_on_reader_read_lock_with_real_busy_wait_then_retry_committed": True,
                "uncommitted_writer_append_hidden_from_concurrent_reader": True,
                "next_requests_see_new_commits_and_actual_projection_rows": True,
                "read_transactions_released_and_no_sidecars_left": True,
                "source_anchors_protected": d22.verify_workspace_anchors(anchors) is True,
            }
        )
    except Exception:
        pass
    finally:
        cleanup_ok = _cleanup_case(ws, stream, receiver, [wc, rc])
        checks["cleanup_ok"] = cleanup_ok
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_snapshot_views(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "snapshot_watermark_rotation_view_consistency"
    checks, summary = _new_scenario(name)
    ws, anchors, stream, receiver = d25.create_d25_workspace(owned_workspaces)
    wc: sqlite3.Connection | None = None
    rc: sqlite3.Connection | None = None
    cleanup_ok = False
    try:
        ctx = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        wc = d25.open_connection(stream)
        _seed_basic(stream, wc, ctx, count=3)
        baseline_snapshot = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        rc = d25.open_connection(receiver)
        _expect(d25.apply_snapshot(receiver, rc, ctx, baseline_snapshot)["ok"], "baseline snapshot")
        # Paused snapshot reader blocks watermark writer commit with real busy wait.
        thread, paused, release, state = _spawn_reader(
            stream, ctx, "snapshot", pause_stage="after_entities"
        )
        exc, elapsed, value = _busy_attempt(
            lambda: d25.set_deletion_watermark(stream, wc, ctx, 2)
        )
        _expect(
            _busy_wait_ok(exc, elapsed)
            and value is None
            and paused.is_set()
            and not wc.in_transaction,
            "watermark writer busy wait",
        )
        summary["busy_writers_blocked"] += 1
        done = _finish_reader(thread, release, state)
        _expect(
            done.get("error") is None
            and done.get("result", {}).get("snapshot") == baseline_snapshot
            and done.get("in_transaction_after") is False,
            "paused snapshot old committed view",
        )
        summary["snapshot_views_matched_baseline"] += 1
        d25.set_deletion_watermark(stream, wc, ctx, 2)
        old_page = d25.fetch_page(
            stream, wc, ctx, cursor=baseline_snapshot["next_cursor"], page_size=2
        )
        _expect(
            old_page["ok"] is False
            and old_page["code"] == "resync_required"
            and old_page.get("snapshot_required") is True,
            "old cursor resync after watermark",
        )
        summary["old_cursor_resync"] += 1
        snap_wm2 = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        _expect(
            snap_wm2["deletion_watermark"] == 2
            and snap_wm2["captured_sequence_no"] == 3
            and len(snap_wm2["event_ledger"]) == 3,
            "watermark snapshot",
        )
        _expect(d25.apply_snapshot(receiver, rc, ctx, snap_wm2)["ok"], "watermark snapshot apply")
        summary["snapshots_recovered"] += 1
        d25.append_event(stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a", version=3, value="four", event_id="evt-s4", sequence_no=4)
        p4 = d25.fetch_page(stream, wc, ctx, cursor=snap_wm2["next_cursor"], page_size=2)
        _expect(p4["ok"] and [e["sequence_no"] for e in p4["events"]] == [4], "watermark incremental page")
        _expect(d25.apply_page(receiver, rc, ctx, p4)["ok"], "watermark incremental apply")
        summary["incremental_pages_applied"] += 1
        # Paused uncommitted watermark writer: reader still sees old committed snapshot.
        before_wm3 = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        wthread, _staged, wrelease, wstate = _spawn_uncommitted_writer(
            stream,
            lambda conn, hook: d25.set_deletion_watermark(
                stream, conn, ctx, 3, write_hook=hook
            ),
        )
        reader_conn = d25.open_connection(stream)
        try:
            reader_snapshot = d25.fetch_snapshot(stream, reader_conn, ctx)["snapshot"]
        finally:
            d25.close_connection(reader_conn)
        _expect(reader_snapshot == before_wm3, "uncommitted watermark hidden from snapshot reader")
        summary["snapshot_views_matched_baseline"] += 1
        summary["uncommitted_writes_hidden"] += 1
        wdone = _finish_writer(wthread, wrelease, wstate)
        _expect(wdone.get("error") is None and wdone.get("in_transaction_after") is False, "uncommitted watermark commit")
        old_page2 = d25.fetch_page(stream, wc, ctx, cursor=before_wm3["next_cursor"], page_size=2)
        _expect(old_page2["ok"] is False and old_page2["code"] == "resync_required", "old cursor resync after watermark 3")
        summary["old_cursor_resync"] += 1
        snap_wm3 = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        _expect(snap_wm3["deletion_watermark"] == 3 and snap_wm3["captured_sequence_no"] == 4, "watermark3 snapshot")
        _expect(d25.apply_snapshot(receiver, rc, ctx, snap_wm3)["ok"], "watermark3 snapshot apply")
        summary["snapshots_recovered"] += 1
        d25.append_event(stream, wc, ctx, event_type="entity.upsert", entity_id="ent-b", version=2, value="five", event_id="evt-s5", sequence_no=5)
        p5 = d25.fetch_page(stream, wc, ctx, cursor=snap_wm3["next_cursor"], page_size=2)
        _expect(p5["ok"] and [e["sequence_no"] for e in p5["events"]] == [5], "watermark3 incremental page")
        _expect(d25.apply_page(receiver, rc, ctx, p5)["ok"], "watermark3 incremental apply")
        summary["incremental_pages_applied"] += 1
        # Paused uncommitted instance rotation hidden from snapshot reader.
        before_rotate = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        wthread, _staged, wrelease, wstate = _spawn_uncommitted_writer(
            stream,
            lambda conn, hook: d25.rotate_server_instance(
                stream, conn, "srv-instance-2", write_hook=hook
            ),
        )
        reader_conn = d25.open_connection(stream)
        try:
            reader_rotated = d25.fetch_snapshot(stream, reader_conn, ctx)["snapshot"]
        finally:
            d25.close_connection(reader_conn)
        _expect(reader_rotated == before_rotate, "uncommitted rotation hidden from snapshot reader")
        summary["snapshot_views_matched_baseline"] += 1
        summary["uncommitted_writes_hidden"] += 1
        wdone = _finish_writer(wthread, wrelease, wstate)
        _expect(wdone.get("error") is None and wdone.get("result") == 2 and wdone.get("in_transaction_after") is False, "uncommitted rotation commit")
        old_rot = d25.fetch_page(stream, wc, ctx, cursor=before_rotate["next_cursor"], page_size=2)
        _expect(old_rot["ok"] is False and old_rot["code"] == "resync_required", "old cursor resync after rotation")
        summary["old_cursor_resync"] += 1
        snap_gen2 = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        _expect(
            snap_gen2["instance_generation"] == 2
            and snap_gen2["captured_sequence_no"] == 0
            and snap_gen2["event_ledger"] == [],
            "generation2 snapshot",
        )
        _expect(d25.apply_snapshot(receiver, rc, ctx, snap_gen2)["ok"], "generation2 snapshot apply")
        summary["snapshots_recovered"] += 1
        d25.append_event(stream, wc, ctx, event_type="entity.upsert", entity_id="ent-new", version=1, value="fresh", event_id="evt-n1", sequence_no=1)
        pn = d25.fetch_page(stream, wc, ctx, cursor=snap_gen2["next_cursor"], page_size=2)
        _expect(pn["ok"] and pn["events"][0]["sequence_no"] == 1, "generation2 incremental page")
        _expect(d25.apply_page(receiver, rc, ctx, pn)["ok"], "generation2 incremental apply")
        summary["incremental_pages_applied"] += 1
        # Paused page reader blocks rotation writer commit; next request sees new generation.
        baseline_page_gen2 = d25.fetch_page(stream, wc, ctx, page_size=2)
        thread, paused, release, state = _spawn_reader(
            stream, ctx, "page", pause_stage="after_state", page_size=2
        )
        exc, elapsed, value = _busy_attempt(
            lambda: d25.rotate_server_instance(stream, wc, "srv-instance-3")
        )
        _expect(
            _busy_wait_ok(exc, elapsed)
            and value is None
            and paused.is_set()
            and not wc.in_transaction,
            "rotation writer busy wait",
        )
        summary["busy_writers_blocked"] += 1
        done = _finish_reader(thread, release, state)
        _expect(
            done.get("error") is None
            and done.get("result") == baseline_page_gen2
            and done.get("in_transaction_after") is False,
            "paused page old instance view",
        )
        summary["page_views_matched_baseline"] += 1
        d25.rotate_server_instance(stream, wc, "srv-instance-3")
        old_rot2 = d25.fetch_page(stream, wc, ctx, cursor=baseline_page_gen2["next_cursor"], page_size=2)
        _expect(old_rot2["ok"] is False and old_rot2["code"] == "resync_required", "old cursor resync after gen3")
        summary["old_cursor_resync"] += 1
        snap_gen3 = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        _expect(
            snap_gen3["instance_generation"] == 3
            and snap_gen3["captured_sequence_no"] == 0
            and snap_gen3["event_ledger"] == [],
            "generation3 snapshot",
        )
        _expect(d25.apply_snapshot(receiver, rc, ctx, snap_gen3)["ok"], "generation3 snapshot apply")
        summary["snapshots_recovered"] += 1
        d25.append_event(stream, wc, ctx, event_type="entity.upsert", entity_id="ent-final", version=1, value="final", event_id="evt-f1", sequence_no=1)
        pf = d25.fetch_page(stream, wc, ctx, cursor=snap_gen3["next_cursor"], page_size=2)
        _expect(pf["ok"] and pf["events"][0]["sequence_no"] == 1, "generation3 incremental page")
        _expect(d25.apply_page(receiver, rc, ctx, pf)["ok"], "generation3 incremental apply")
        summary["incremental_pages_applied"] += 1
        final_state = d25.receiver_state(receiver, rc, ctx)
        _expect(
            final_state["projection_rows"] == 1
            and final_state["dedup_rows"] == 1
            and final_state["last_sequence_no"] == 1
            and d25.entity_state(receiver, rc, ctx, "ent-final")["value"] == "final",
            "final generation projection",
        )
        summary["final_projection_rows"] = final_state["projection_rows"]
        _expect(
            _sidecars_absent(stream["path"])
            and _sidecars_absent(receiver["path"])
            and not wc.in_transaction
            and not rc.in_transaction,
            "no sidecar or live transaction",
        )
        checks.update(
            {
                "snapshot_paused_read_busy_writer_keeps_single_committed_view": True,
                "snapshot_uncommitted_watermark_hidden_from_reader": True,
                "watermark_change_old_cursor_resync_and_snapshot_recovery": True,
                "page_paused_read_rotation_writer_busy_keeps_single_committed_view": True,
                "uncommitted_rotation_hidden_and_new_generation_recovery": True,
                "subsequent_incremental_pages_and_projection_consistent": True,
                "read_transactions_released_and_no_sidecars_left": True,
                "source_anchors_protected": d22.verify_workspace_anchors(anchors) is True,
            }
        )
    except Exception:
        pass
    finally:
        cleanup_ok = _cleanup_case(ws, stream, receiver, [wc, rc])
        checks["cleanup_ok"] = cleanup_ok
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_lock_boundaries(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "lock_timeout_error_interrupt_and_cleanup_boundaries"
    checks, summary = _new_scenario(name)
    ws, anchors, stream, receiver = d25.create_d25_workspace(owned_workspaces)
    wc: sqlite3.Connection | None = None
    rc: sqlite3.Connection | None = None
    cleanup_ok = False
    try:
        ctx = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        wc = d25.open_connection(stream)
        _seed_basic(stream, wc, ctx, count=2)
        # Read hook error / interrupt rollback releases SHARED lock.
        def read_error(stage: str) -> None:
            if stage == "after_state":
                raise RuntimeError("secret-read-marker")
        exc: BaseException | None = None
        try:
            d25.fetch_page(stream, wc, ctx, page_size=2, read_hook=read_error)
        except BaseException as caught:
            exc = caught
        _expect(
            isinstance(exc, d25.PaginationSafetyError)
            and not isinstance(exc, d25.PaginationBusyError)
            and "secret-read-marker" not in str(exc)
            and not wc.in_transaction
            and _sidecars_absent(stream["path"]),
            "read hook error rollback",
        )
        summary["read_hook_interruptions_released"] += 1
        def read_interrupt(stage: str) -> None:
            if stage == "after_entities":
                raise KeyboardInterrupt()
        try:
            d25.fetch_snapshot(stream, wc, ctx, read_hook=read_interrupt)
            interrupted = False
        except KeyboardInterrupt:
            interrupted = True
        _expect(
            interrupted and not wc.in_transaction and _sidecars_absent(stream["path"]),
            "read hook interrupt rollback",
        )
        summary["read_hook_interruptions_released"] += 1
        # Read transaction alone must not legitimize an unrelated plain journal sidecar.
        read_probe = d25.open_connection(stream)
        read_probe.execute("BEGIN")
        read_probe.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
        journal_path = Path(str(stream["path"]) + "-journal")
        _expect(
            not os.path.lexists(journal_path),
            "read transaction does not own a SQLite journal",
        )
        fd = os.open(journal_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, b"synthetic-unowned-journal")
        finally:
            os.close(fd)
        try:
            rejected_unowned = False
            try:
                d25.fetch_page(stream, read_probe, ctx, page_size=2)
            except d25.PaginationSafetyError:
                rejected_unowned = True
            _expect(
                rejected_unowned
                and read_probe.in_transaction
                and journal_path.read_bytes() == b"synthetic-unowned-journal",
                "unowned journal rejected without deletion",
            )
            summary["unowned_journal_rejections"] += 1
        finally:
            read_probe.execute("ROLLBACK")
            d25.close_connection(read_probe)
            if os.path.lexists(journal_path):
                os.unlink(journal_path)
        _expect(_sidecars_absent(stream["path"]), "probe journal removed")
        d25.append_event(stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a", version=3, value="three", event_id="evt-s3", sequence_no=3)
        # Write hook error / interrupt rollback leaves no partial state.
        def write_error(stage: str) -> None:
            if stage == "before_commit":
                raise RuntimeError("secret-write-marker")
        exc = None
        try:
            d25.append_event(
                stream, wc, ctx,
                event_type="entity.upsert", entity_id="ent-a", version=4, value="four",
                event_id="evt-s4", sequence_no=4, write_hook=write_error,
            )
        except BaseException as caught:
            exc = caught
        _expect(
            isinstance(exc, d25.PaginationSafetyError)
            and "secret-write-marker" not in str(exc)
            and not wc.in_transaction
            and _sidecars_absent(stream["path"]),
            "append hook rollback",
        )
        snap_after_abort = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        _expect(snap_after_abort["captured_sequence_no"] == 3, "append abort no partial sequence")
        summary["write_hook_aborts_rolled_back"] += 1
        d25.append_event(stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a", version=4, value="four", event_id="evt-s4", sequence_no=4)
        def write_interrupt(stage: str) -> None:
            if stage == "before_commit":
                raise KeyboardInterrupt()
        try:
            d25.set_deletion_watermark(stream, wc, ctx, 2, write_hook=write_interrupt)
            interrupted = False
        except KeyboardInterrupt:
            interrupted = True
        _expect(
            interrupted and not wc.in_transaction and _sidecars_absent(stream["path"]),
            "watermark hook interrupt rollback",
        )
        snap_wm_abort = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        _expect(snap_wm_abort["deletion_watermark"] == 0, "watermark abort no partial watermark")
        summary["write_hook_aborts_rolled_back"] += 1
        d25.set_deletion_watermark(stream, wc, ctx, 2)
        exc = None
        try:
            d25.rotate_server_instance(stream, wc, "srv-instance-2", write_hook=write_error)
        except BaseException as caught:
            exc = caught
        _expect(
            isinstance(exc, d25.PaginationSafetyError)
            and "secret-write-marker" not in str(exc)
            and not wc.in_transaction
            and _sidecars_absent(stream["path"]),
            "rotation hook rollback",
        )
        snap_rot_abort = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        _expect(
            snap_rot_abort["instance_generation"] == 1
            and snap_rot_abort["server_instance_id"] == "srv-instance-1",
            "rotation abort no partial instance",
        )
        summary["write_hook_aborts_rolled_back"] += 1
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        d25.append_event(stream, wc, ctx, event_type="entity.upsert", entity_id="ent-new", version=1, value="fresh", event_id="evt-n1", sequence_no=1)
        # Caller transaction guard rejects sync operations without rolling back caller.
        rc = d25.open_connection(stream)
        rc.execute("BEGIN IMMEDIATE")
        rc.execute("CREATE TABLE caller_sentinel(v TEXT)")
        rc.execute("INSERT INTO caller_sentinel VALUES('keep')")
        for action in (
            lambda: d25.fetch_page(stream, rc, ctx, page_size=2),
            lambda: d25.fetch_snapshot(stream, rc, ctx),
            lambda: d25.append_event(stream, rc, ctx, event_type="entity.upsert", entity_id="ent-x", version=1, value="x", event_id="evt-x1", sequence_no=2),
        ):
            guarded = False
            try:
                action()
            except d25.PaginationSafetyError:
                guarded = True
            _expect(
                guarded
                and rc.in_transaction
                and rc.execute("SELECT v FROM caller_sentinel").fetchall() == [("keep",)],
                "caller transaction preserved",
            )
            summary["caller_transaction_guards"] += 1
        rc.execute("ROLLBACK")
        _expect(not rc.in_transaction, "caller rollback")
        # Exclusive lock timeout is bounded by real SQLite busy wait; unlock restores reads.
        d25.close_connection(rc)
        rc = None
        other_reader = d25.open_connection(stream)
        wc.execute("BEGIN EXCLUSIVE")
        exc2, elapsed2, value2 = _busy_attempt(
            lambda: d25.fetch_page(stream, other_reader, ctx, page_size=2)
        )
        _expect(
            _busy_wait_ok(exc2, elapsed2)
            and value2 is None
            and not other_reader.in_transaction
            and wc.in_transaction,
            "exclusive lock bounded busy timeout",
        )
        summary["lock_timeout_busy_observed"] += 1
        wc.execute("ROLLBACK")
        _expect(not wc.in_transaction, "writer lock rollback")
        unlocked = d25.fetch_page(stream, other_reader, ctx, page_size=2)
        _expect(
            unlocked["ok"] is True
            and len(unlocked["events"]) == 1
            and unlocked["server_instance_id"] == "srv-instance-2"
            and not other_reader.in_transaction,
            "reader success after unlock",
        )
        summary["unlock_then_success"] += 1
        d25.close_connection(other_reader)
        rc = d25.open_connection(receiver)
        final_snapshot = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        _expect(d25.apply_snapshot(receiver, rc, ctx, final_snapshot)["ok"], "final snapshot apply")
        final_state = d25.receiver_state(receiver, rc, ctx)
        _expect(
            final_state["projection_rows"] == 1
            and final_state["dedup_rows"] == 1
            and d25.entity_state(receiver, rc, ctx, "ent-new")["value"] == "fresh",
            "final receiver rows",
        )
        summary["final_projection_rows"] = final_state["projection_rows"]
        _expect(
            _sidecars_absent(stream["path"])
            and _sidecars_absent(receiver["path"])
            and not wc.in_transaction
            and not rc.in_transaction,
            "no residue",
        )
        checks.update(
            {
                "read_hook_error_and_interrupt_rollback_release_locks": True,
                "write_hook_error_and_interrupt_rollback_no_partial_state": True,
                "caller_transactions_rejected_without_rollback_and_sentinel_preserved": True,
                "exclusive_lock_bounded_busy_timeout_then_unlock_success": True,
                "unowned_plain_journal_rejected_without_delete_and_read_tx_preserved": True,
                "no_partial_write_lock_leak_or_sidecar_residue": True,
                "source_anchors_protected": d22.verify_workspace_anchors(anchors) is True,
            }
        )
    except Exception:
        pass
    finally:
        cleanup_ok = _cleanup_case(ws, stream, receiver, [wc, rc])
        checks["cleanup_ok"] = cleanup_ok
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "page_view_consistency_and_writer_handoff":
        return bool(
            summary["paused_page_views"] == 2
            and summary["writer_busy_blocked"] == 1
            and summary["writer_retry_commit"] == 1
            and summary["uncommitted_append_hidden"] == 1
            and summary["new_page_requests"] == 2
            and summary["receiver_projection_rows"] == 3
            and summary["receiver_state_rows"] == 1
        )
    if name == "snapshot_watermark_rotation_view_consistency":
        return bool(
            summary["snapshot_views_matched_baseline"] == 3
            and summary["page_views_matched_baseline"] == 1
            and summary["busy_writers_blocked"] == 2
            and summary["uncommitted_writes_hidden"] == 2
            and summary["old_cursor_resync"] == 4
            and summary["snapshots_recovered"] == 4
            and summary["incremental_pages_applied"] == 4
            and summary["final_projection_rows"] == 1
        )
    if name == "lock_timeout_error_interrupt_and_cleanup_boundaries":
        return bool(
            summary["read_hook_interruptions_released"] == 2
            and summary["write_hook_aborts_rolled_back"] == 3
            and summary["caller_transaction_guards"] == 3
            and summary["lock_timeout_busy_observed"] == 1
            and summary["unlock_then_success"] == 1
            and summary["unowned_journal_rejections"] == 1
            and summary["final_projection_rows"] == 1
        )
    return False


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    }


def validate_sync_consistency_report(report: Any) -> None:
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
        raise SyncConsistencyError("report fields invalid")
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
        raise SyncConsistencyError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise SyncConsistencyError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise SyncConsistencyError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise SyncConsistencyError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise SyncConsistencyError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise SyncConsistencyError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if not d25._is_nonneg_int(summary[key]):
                raise SyncConsistencyError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise SyncConsistencyError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise SyncConsistencyError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise SyncConsistencyError("report cleanup invalid")
    if report["status"] != (
        "ok" if all_passed and cleanup["workspace_removed"] else "failed"
    ):
        raise SyncConsistencyError("report status mismatch")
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
        raise SyncConsistencyError("report contains raw content or path")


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


def run_sync_consistency_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        ("page_view_consistency_and_writer_handoff", _scenario_page_consistency),
        ("snapshot_watermark_rotation_view_consistency", _scenario_snapshot_views),
        ("lock_timeout_error_interrupt_and_cleanup_boundaries", _scenario_lock_boundaries),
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
    validate_sync_consistency_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_sync_consistency_drill.py",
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
            "D26 事件同步读取一致性与并发交接演练；仅本地自建合成工作区，"
            "无外部路径或任意命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D26 读取一致性与并发交接 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D26 专项单元测试"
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
                "test_sync_consistency_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_sync_consistency_drill()
    except Exception:
        report = _failure_report()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
