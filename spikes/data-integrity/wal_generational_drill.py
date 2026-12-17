#!/usr/bin/env python3
"""D20 WAL 多读者分代快照与检查点推进演练。

仅在工具自建牺牲 WAL 副本上使用真实独立 SQLite 连接：固定 A/B 两代读视图、
提交 C，检查三代同时可见；真实 PASSIVE/TRUNCATE 检查点边界推进、乱序释放旧
读者不能越过更老读者、全部释放后 WAL 截断；独立副本对照自动 checkpoint 开/关
的实际主库/帧/只读效果。进程崩溃与读写锁语义仅限固定合成模型。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import stat
import struct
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
import maintenance_drill as mt  # noqa: E402
import wal_crash_drill as d19  # noqa: E402
import wal_snapshot_drill as d16  # noqa: E402
import logical_consistency_drill as d17  # noqa: E402
import fts_diagnostic_drill as d18  # noqa: E402

REPORT_FORMAT = "u-aetheria.wal-generational-checkpoint-report-v1"
REPORT_VERSION = 1
SCENARIO_NAMES = (
    "generational_views_and_ordered_checkpoint",
    "out_of_order_reader_release_guard",
    "autocheckpoint_off_on_contrast",
)
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
SCRATCH_ITEMS = 12
GENERATION_A = "A"
GENERATION_B = "B"
GENERATION_C = "C"
C_REVISIONS = {
    (mt.SCOPES[0][0], mt.SCOPES[0][1], 1): 3,
    (mt.SCOPES[1][0], mt.SCOPES[1][1], 2): 3,
    (mt.SCOPES[2][0], mt.SCOPES[2][1], 3): 2,
}
C_SEARCH_TEXTS = {
    (mt.SCOPES[0][0], mt.SCOPES[0][1], 1): "activeitem1 scope0 revisedtoken genctoken",
    (mt.SCOPES[1][0], mt.SCOPES[1][1], 2): "activeitem2 scope1 genctoken",
    (mt.SCOPES[2][0], mt.SCOPES[2][1], 3): "activeitem3 scope2 genctoken",
}
WAL_MAGIC_LE = 0x377F0682
WAL_MAGIC_BE = 0x377F0683
WAL_HEADER_BYTES = 32
WAL_FRAME_HEADER_BYTES = 24
TRUNCATE_BUSY_TIMEOUT_SECONDS = 0.25
TRUNCATE_MAX_ELAPSED_SECONDS = 2.0
AUTOCHECKPOINT_THRESHOLD = 1
TIMEOUT_LIMIT = 5.0
SCENARIO_CHECKS = {
    "generational_views_and_ordered_checkpoint": (
        "readers_a_b_c_distinct_generations",
        "views_match_versions_tombstones_and_match",
        "interrupted_passive_retry_no_state_change",
        "passive_boundary_advances_after_release",
        "truncate_blocked_busy_while_reader_remains",
        "final_truncate_zero_wal_truncated",
        "reopen_c_and_d16_d17_d18_consistent",
        "source_baselines_sentinel_protected",
        "cleanup_ok",
    ),
    "out_of_order_reader_release_guard": (
        "initial_passive_stays_at_oldest_boundary",
        "release_newer_reader_cannot_cross_older",
        "truncate_blocked_busy_while_older_remains",
        "older_release_advances_checkpoint",
        "final_truncate_zero_wal_truncated",
        "reopen_c_and_d16_d17_d18_consistent",
        "source_baselines_sentinel_protected",
        "cleanup_ok",
    ),
    "autocheckpoint_off_on_contrast": (
        "auto_off_main_unchanged_and_wal_frames_present",
        "auto_on_main_changed_by_real_autocheckpoint",
        "normal_readers_see_b_both_cases",
        "immutable_main_reads_show_a_off_b_on",
        "sources_baselines_sentinel_protected",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "generational_views_and_ordered_checkpoint": (
        "total_wal_frames",
        "reader_b_boundary_frames",
        "passive_checkpointed_initial",
        "passive_checkpointed_after_a",
        "passive_checkpointed_after_b",
        "truncate_blocked_busy_count",
        "final_truncate_busy",
        "final_truncate_log",
        "final_truncate_checkpointed",
        "final_wal_frames",
        "c_active_rows",
        "c_deleted_rows",
        "c_tombstones",
        "c_fts_rows",
        "duplicate_tombstones",
    ),
    "out_of_order_reader_release_guard": (
        "total_wal_frames",
        "passive_initial",
        "passive_after_release_newer",
        "passive_after_release_older",
        "truncate_blocked_busy_count",
        "final_truncate_busy",
        "final_wal_frames",
        "c_active_rows",
        "c_deleted_rows",
        "c_tombstones",
        "c_fts_rows",
        "duplicate_tombstones",
    ),
    "autocheckpoint_off_on_contrast": (
        "auto_off_main_changed",
        "auto_on_main_changed",
        "auto_off_wal_frames",
        "auto_on_wal_frames",
        "auto_off_immutable_active",
        "auto_on_immutable_active",
        "auto_off_immutable_deleted",
        "auto_on_immutable_deleted",
        "auto_off_normal_active",
        "auto_on_normal_active",
    ),
}


SCENARIO_SUMMARY_TYPES: dict[str, dict[str, type]] = {
    "generational_views_and_ordered_checkpoint": {
        key: int for key in SCENARIO_SUMMARY_KEYS["generational_views_and_ordered_checkpoint"]
    },
    "out_of_order_reader_release_guard": {
        key: int for key in SCENARIO_SUMMARY_KEYS["out_of_order_reader_release_guard"]
    },
    "autocheckpoint_off_on_contrast": {
        **{
            key: int
            for key in SCENARIO_SUMMARY_KEYS["autocheckpoint_off_on_contrast"]
        },
        "auto_off_main_changed": bool,
        "auto_on_main_changed": bool,
    },
}
FIXED_LIMITS = [
    "synthetic_d07_wal_model_only",
    "generation_views_and_checkpoint_boundaries_only",
    "manual_autocheckpoint_contrast_not_production_policy",
    "reports_never_include_raw_rows_ids_paths_sql_or_errors",
]


class GenCheckpointError(Exception):
    """D20 公共脱敏错误基类。"""


class GenValidationError(GenCheckpointError):
    pass


class GenSafetyError(GenCheckpointError):
    pass


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _is_hex64(value: Any) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and all(ch in "0123456789abcdef" for ch in value)
    )


def _is_utc_timestamp(value: Any) -> bool:
    return (
        type(value) is str
        and len(value) == 20
        and value[4] == "-"
        and value[7] == "-"
        and value[10] == "T"
        and value[13] == ":"
        and value[16] == ":"
        and value[19] == "Z"
        and value[:4].isdigit()
        and value[5:7].isdigit()
        and value[8:10].isdigit()
        and value[11:13].isdigit()
        and value[14:16].isdigit()
        and value[17:19].isdigit()
    )


def _create_contexts(ws: lc.Workspace) -> dict[str, dict[str, Any]]:
    contexts = d19._create_contexts(ws)
    baseline_c, digest_c, watermark_c = d17.create_trusted_logical_baseline(
        ws,
        item_count_per_scope=SCRATCH_ITEMS,
        deleted_every=7,
        name="baseline-c",
        trusted_revisions=C_REVISIONS,
        trusted_search_texts=C_SEARCH_TEXTS,
    )
    expected_c = d18.build_expected_fts_model(
        item_count_per_scope=SCRATCH_ITEMS,
        deleted_every=7,
        trusted_revisions=C_REVISIONS,
        trusted_search_texts=C_SEARCH_TEXTS,
    )
    contexts[GENERATION_C] = {
        "baseline_path": baseline_c,
        "baseline_digest": digest_c,
        "baseline_watermark": watermark_c,
        "fts_trusted": {
            "baseline_digest": digest_c,
            "baseline_watermark": watermark_c,
            "fts_expected": expected_c,
        },
    }
    return contexts


def create_generational_workspace(
    owned_workspaces: list[Path] | None = None,
) -> tuple[lc.Workspace, dict[str, dict[str, Any]]]:
    ws = lc.Workspace.create()
    if owned_workspaces is not None:
        owned_workspaces.append(ws.root)
    try:
        mt.create_synthetic_source(
            ws,
            item_count_per_scope=SCRATCH_ITEMS,
            deleted_every=0,
            with_fts=True,
        )
        contexts = _create_contexts(ws)
        return ws, contexts
    except BaseException:
        ws.cleanup()
        raise


def _guard_bound_handle(handle: Any) -> tuple[dict[str, Any], Path, Path, sqlite3.Connection]:
    if type(handle) is not dict:
        raise GenValidationError("bound case handle required")
    try:
        return d19._guard_checkpoint_handle(handle)
    except d19.CrashValidationError:
        raise GenValidationError("bound case handle invalid") from None
    except d19.CrashSafetyError:
        raise GenSafetyError("bound case handle unsafe") from None


def _guard_idle_keeper(
    handle: Any,
) -> tuple[dict[str, Any], Path, Path, sqlite3.Connection]:
    checked, wal, shm, keeper = _guard_bound_handle(handle)
    try:
        if keeper.in_transaction:
            raise GenSafetyError("bound connection busy")
    except sqlite3.Error:
        raise GenSafetyError("bound connection invalid") from None
    return checked, wal, shm, keeper


def _generation_state(conn: sqlite3.Connection) -> str:
    try:
        active = int(conn.execute("SELECT COUNT(*) FROM items WHERE state='active'").fetchone()[0])
        deleted = int(conn.execute("SELECT COUNT(*) FROM items WHERE state='deleted'").fetchone()[0])
        tombstones = int(conn.execute("SELECT COUNT(*) FROM deletions").fetchone()[0])
        duplicate_tombstones = int(
            conn.execute(
                "SELECT COUNT(*) FROM (SELECT owner_id,character_id,item_id,COUNT(*) AS c "
                "FROM deletions GROUP BY owner_id,character_id,item_id HAVING COUNT(*) > 1)"
            ).fetchone()[0]
        )
        fts_rows = int(conn.execute("SELECT COUNT(*) FROM items_fts").fetchone()[0])
        item1_row = conn.execute(
            "SELECT version, search_text FROM items WHERE owner_id=? AND character_id=? AND item_id=1",
            mt.SCOPES[0],
        ).fetchone()
        item2_row = conn.execute(
            "SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=2",
            mt.SCOPES[1],
        ).fetchone()
        item3_row = conn.execute(
            "SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=3",
            mt.SCOPES[2],
        ).fetchone()
        item7_deleted = int(
            conn.execute("SELECT COUNT(*) FROM items WHERE item_id=7 AND state='deleted'").fetchone()[0]
        )
        match_revised = int(
            conn.execute(
                "SELECT COUNT(*) FROM items_fts WHERE items_fts MATCH ?",
                ("revisedtoken",),
            ).fetchone()[0]
        )
        match_genc = int(
            conn.execute(
                "SELECT COUNT(*) FROM items_fts WHERE items_fts MATCH ?",
                ("genctoken",),
            ).fetchone()[0]
        )
    except (sqlite3.Error, TypeError, ValueError):
        raise GenSafetyError("generation state inspection failed") from None
    if (
        duplicate_tombstones != 0
        or item1_row is None
        or len(item1_row) != 2
        or item2_row is None
        or item3_row is None
    ):
        return "conflict"
    s0 = mt.SCOPES[0]
    s1 = mt.SCOPES[1]
    s2 = mt.SCOPES[2]
    canonical1 = mt._search_text(0, 1, mt._kind(1))
    b_search = d19.TRUSTED_SEARCH_TEXTS[(s0[0], s0[1], 1)]
    c_search = C_SEARCH_TEXTS[(s0[0], s0[1], 1)]
    v1, v2, v3 = int(item1_row[0]), int(item2_row[0]), int(item3_row[0])
    signature = (
        active,
        deleted,
        tombstones,
        fts_rows,
        v1,
        v2,
        v3,
        item7_deleted,
        match_revised,
        match_genc,
        item1_row[1],
    )
    if signature == (72, 0, 0, 72, 1, 1, 1, 0, 0, 0, canonical1):
        return "a"
    if signature == (66, 6, 6, 66, 2, 2, 1, 6, 1, 0, b_search):
        return "b"
    if signature == (66, 6, 6, 66, 3, 3, 2, 6, 1, 3, c_search):
        return "c"
    return "conflict"


def _invoke_generation_hook(fault_hook: Any | None, stage: str) -> None:
    if fault_hook is None:
        return
    try:
        fault_hook(stage)
    except KeyboardInterrupt:
        raise
    except BaseException:
        raise GenSafetyError("generation commit aborted") from None


def _apply_generation_b(
    handle: Any, *, fault_hook: Any | None = None
) -> dict[str, Any]:
    _checked, _wal, _shm, keeper = _guard_idle_keeper(handle)
    if _generation_state(keeper) != "a":
        raise GenSafetyError("generation b requires prior generation a")
    rollback_needed = False

    def hook(stage: str) -> None:
        if stage == "after_commit":
            return
        _invoke_generation_hook(fault_hook, stage)

    try:
        d19._apply_generation_b_steps(
            keeper, crash_callback=hook if fault_hook is not None else None
        )
    except KeyboardInterrupt:
        rollback_needed = True
        try:
            if keeper.in_transaction:
                keeper.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    except GenCheckpointError:
        rollback_needed = True
        try:
            if keeper.in_transaction:
                keeper.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    except BaseException:
        rollback_needed = True
        try:
            if keeper.in_transaction:
                keeper.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise GenSafetyError("generation commit aborted") from None
    if rollback_needed:
        raise GenSafetyError("generation commit aborted")
    _guard_idle_keeper(handle)
    if _generation_state(keeper) != "b":
        raise GenSafetyError("generation b post state mismatch")
    return {"generation": GENERATION_B, "committed": True}


def _apply_generation_c(
    handle: Any, *, fault_hook: Any | None = None
) -> dict[str, Any]:
    _checked, _wal, _shm, keeper = _guard_idle_keeper(handle)
    if _generation_state(keeper) != "b":
        raise GenSafetyError("generation c requires prior generation b")
    try:
        keeper.execute("BEGIN IMMEDIATE")
        try:
            if _generation_state(keeper) != "b":
                raise GenSafetyError("generation c requires prior generation b")
            _invoke_generation_hook(fault_hook, "after_begin")
            for scope_index, item_id, revision in (
                (0, 1, 3),
                (1, 2, 3),
                (2, 3, 2),
            ):
                owner, character = mt.SCOPES[scope_index]
                key = (owner, character, item_id)
                kind = mt._kind(item_id)
                payload = mt._payload((owner, character), item_id, revision)
                search_text = C_SEARCH_TEXTS[key]
                updated_at = mt._updated_at(scope_index, item_id, revision - 1)
                cursor = keeper.execute(
                    "UPDATE items SET kind=?, payload=?, search_text=?, "
                    "version=?, updated_at=? WHERE owner_id=? AND "
                    "character_id=? AND item_id=? AND state='active'",
                    (
                        kind,
                        payload,
                        search_text,
                        revision,
                        updated_at,
                        owner,
                        character,
                        item_id,
                    ),
                )
                if cursor.rowcount != 1:
                    raise GenSafetyError("generation c update target mismatch")
                _invoke_generation_hook(fault_hook, "after_item_update")
                deleted = keeper.execute(
                    "DELETE FROM items_fts WHERE owner_id=? AND "
                    "character_id=? AND item_id=?",
                    (owner, character, item_id),
                )
                if deleted.rowcount != 1:
                    raise GenSafetyError("generation c FTS target mismatch")
                keeper.execute(
                    "INSERT INTO items_fts(owner_id,character_id,item_id,"
                    "token_text) VALUES(?,?,?,?)",
                    (owner, character, item_id, search_text),
                )
                _invoke_generation_hook(fault_hook, "after_fts_update")
            _invoke_generation_hook(fault_hook, "before_commit")
            keeper.execute("COMMIT")
        except BaseException:
            try:
                if keeper.in_transaction:
                    keeper.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            raise
    except KeyboardInterrupt:
        raise
    except GenCheckpointError:
        raise
    except sqlite3.Error:
        raise GenSafetyError("generation c commit failed") from None
    except BaseException:
        raise GenSafetyError("generation c commit aborted") from None
    _guard_idle_keeper(handle)
    if _generation_state(keeper) != "c":
        raise GenSafetyError("generation c post state mismatch")
    return {"generation": GENERATION_C, "committed": True}


def _read_wal_frames(handle: Any) -> dict[str, int]:
    checked, wal, _shm, _keeper = _guard_bound_handle(handle)
    try:
        st = os.lstat(wal)
    except OSError:
        raise GenSafetyError("WAL frame file unavailable") from None
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
    ):
        raise GenSafetyError("WAL frame file unsafe")
    size = int(st.st_size)
    if size == 0:
        return {"frames": 0, "bytes": 0, "page_size": 0}
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(wal, flags)
    except OSError:
        raise GenSafetyError("WAL frame file unreadable") from None
    try:
        raw = b""
        while len(raw) < size:
            chunk = os.read(fd, min(1024 * 1024, size - len(raw)))
            if not chunk:
                break
            raw += chunk
    except OSError:
        raise GenSafetyError("WAL frame read failed") from None
    finally:
        os.close(fd)
    if len(raw) < WAL_HEADER_BYTES:
        raise GenSafetyError("WAL header incomplete")
    try:
        magic, _fmt, page_size, _ckpt, _s1, _s2, _c1, _c2 = struct.unpack(
            ">IIIIIIII", raw[:WAL_HEADER_BYTES]
        )
    except struct.error:
        raise GenSafetyError("WAL header malformed") from None
    if magic not in (WAL_MAGIC_LE, WAL_MAGIC_BE):
        raise GenSafetyError("WAL header magic invalid")
    if (
        page_size < 512
        or page_size > 65536
        or (page_size & (page_size - 1)) != 0
    ):
        raise GenSafetyError("WAL page size invalid")
    frame_size = WAL_FRAME_HEADER_BYTES + page_size
    if (len(raw) - WAL_HEADER_BYTES) % frame_size != 0:
        raise GenSafetyError("WAL frame length invalid")
    frames = (len(raw) - WAL_HEADER_BYTES) // frame_size
    return {"frames": frames, "bytes": size, "page_size": page_size}


def _validate_checkpoint_row(row: Any, *, mode: str) -> tuple[int, int, int]:
    if (
        type(row) is not tuple
        or len(row) != 3
        or not all(type(value) is int for value in row)
    ):
        raise GenSafetyError("checkpoint result malformed")
    busy, log_frames, checkpointed = row
    if mode == "PASSIVE":
        if busy != 0 or log_frames < 0 or checkpointed < 0:
            raise GenSafetyError("passive checkpoint result invalid")
        if checkpointed > log_frames or (log_frames == 0 and checkpointed != 0):
            raise GenSafetyError("passive checkpoint boundary invalid")
        return busy, log_frames, checkpointed
    if mode == "TRUNCATE":
        try:
            return d19._validate_checkpoint_row(row)
        except d19.CrashSafetyError:
            raise GenSafetyError("truncate checkpoint result invalid") from None
    raise GenValidationError("checkpoint mode invalid")


def _passive_checkpoint(handle: Any, *, fault_hook: Any | None = None) -> dict[str, Any]:
    checked, wal, shm, keeper = _guard_idle_keeper(handle)
    main_before = d19._hash_regular(checked["case_path"])
    if fault_hook is not None:
        fault_hook("before_checkpoint")
    checked, wal, shm, keeper_after = _guard_idle_keeper(handle)
    if keeper_after is not keeper or handle.get("keeper") is not keeper:
        raise GenSafetyError("bound connection changed")
    try:
        if keeper_after.in_transaction:
            raise GenSafetyError("bound connection busy")
        row = keeper_after.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
    except GenCheckpointError:
        raise
    except sqlite3.Error:
        raise GenSafetyError("passive checkpoint failed") from None
    busy, log_frames, checkpointed = _validate_checkpoint_row(row, mode="PASSIVE")
    try:
        wal_frames = _read_wal_frames(handle)["frames"]
    except GenCheckpointError:
        raise
    main_after = d19._hash_regular(checked["case_path"])
    return {
        "mode": "PASSIVE",
        "busy": busy,
        "log": log_frames,
        "checkpointed": checkpointed,
        "wal_frames": wal_frames,
        "main_sha_changed": main_after != main_before,
    }


def _truncate_checkpoint(handle: Any, *, fault_hook: Any | None = None) -> dict[str, Any]:
    if type(handle) is not dict:
        raise GenValidationError("bound case handle required")
    try:
        result = d19._checkpoint_truncate_attempt(
            handle,
            timeout=TRUNCATE_BUSY_TIMEOUT_SECONDS,
            max_seconds=TRUNCATE_MAX_ELAPSED_SECONDS,
            fault_hook=fault_hook,
        )
    except d19.CrashValidationError:
        raise GenValidationError("truncate checkpoint arguments invalid") from None
    except d19.CrashSafetyError:
        raise GenSafetyError("truncate checkpoint failed") from None
    return result


def _set_autocheckpoint(handle: Any, threshold: int) -> int:
    if type(threshold) is not int or threshold < 0 or threshold > 1000:
        raise GenValidationError("invalid autocheckpoint threshold")
    checked, _wal, _shm, keeper = _guard_idle_keeper(handle)
    try:
        keeper.execute(f"PRAGMA wal_autocheckpoint={threshold}")
        row = keeper.execute("PRAGMA wal_autocheckpoint").fetchone()
    except sqlite3.Error:
        raise GenSafetyError("autocheckpoint setting failed") from None
    if type(row) is not tuple or len(row) != 1 or type(row[0]) is not int:
        raise GenSafetyError("autocheckpoint readback invalid")
    if row[0] != threshold:
        raise GenSafetyError("autocheckpoint setting mismatch")
    return row[0]


def _open_readonly(handle: Any, *, immutable: bool = False, timeout: float = 0.25) -> sqlite3.Connection:
    checked, _wal, _shm, _keeper = _guard_bound_handle(handle)
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or timeout <= 0
        or timeout > TIMEOUT_LIMIT
    ):
        raise GenValidationError("invalid readonly timeout")
    case_path: Path = checked["case_path"]
    try:
        if immutable:
            uri = case_path.as_uri() + "?mode=ro&immutable=1"
            conn = sqlite3.connect(uri, uri=True, timeout=float(timeout))
        else:
            conn = cd.connect_readonly(case_path, timeout=float(timeout))
        conn.execute("PRAGMA busy_timeout=250")
    except sqlite3.Error:
        raise GenSafetyError("readonly connection failed") from None
    return conn


def _validate_generation(
    ws: lc.Workspace,
    db_path: Path,
    contexts: dict[str, dict[str, Any]],
    generation: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if generation not in contexts:
        raise GenValidationError("invalid generation")
    ctx = contexts[generation]
    report17 = d17.diagnose_logical_database(
        ws,
        db_path,
        baseline_path=ctx["baseline_path"],
        trusted_digest=ctx["baseline_digest"],
        trusted_watermark=ctx["baseline_watermark"],
    )
    d17.validate_logical_report(report17)
    report18 = d18.diagnose_fts_database(
        ws,
        db_path,
        baseline_path=ctx["baseline_path"],
        trusted=ctx["fts_trusted"],
    )
    d18.validate_fts_report(report18)
    return report17, report18


def _capture_final_c(
    ws: lc.Workspace,
    case_path: Path,
    contexts: dict[str, dict[str, Any]],
    name: str,
) -> tuple[Any, dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    snapshot = d16.capture_wal_snapshot(ws, case_path, name)
    d16.validate_snapshot_report(snapshot.report)
    c17, c18 = _validate_generation(ws, snapshot.path, contexts, GENERATION_C)
    a17, a18 = _validate_generation(ws, snapshot.path, contexts, GENERATION_A)
    b17, b18 = _validate_generation(ws, snapshot.path, contexts, GENERATION_B)
    if not (
        c17["health"] == "healthy"
        and c18["health"] == "healthy"
        and a17["health"] == "inconsistent"
        and a18["health"] == "inconsistent"
        and b17["health"] == "inconsistent"
        and b18["health"] == "inconsistent"
    ):
        raise GenSafetyError("final generation validation mismatch")
    return snapshot, c17, c18, a18, b18


def _count_duplicate_tombstones(db_path: Path) -> int:
    conn = cd.connect_readonly(db_path)
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM ("
            "SELECT owner_id,character_id,item_id,COUNT(*) AS c "
            "FROM deletions GROUP BY owner_id,character_id,item_id "
            "HAVING COUNT(*) > 1)"
        ).fetchone()
        return int(row[0]) if row is not None else 0
    except sqlite3.Error:
        raise GenSafetyError("tombstone inspection failed") from None
    finally:
        conn.close()


def _view_metrics(conn: sqlite3.Connection, scope_index: int = 0) -> dict[str, int]:
    owner, character = mt.SCOPES[scope_index]
    try:
        active = int(
            conn.execute("SELECT COUNT(*) FROM items WHERE state='active'").fetchone()[0]
        )
        deleted = int(
            conn.execute("SELECT COUNT(*) FROM items WHERE state='deleted'").fetchone()[0]
        )
        tombstones = int(conn.execute("SELECT COUNT(*) FROM deletions").fetchone()[0])
        fts_rows = int(conn.execute("SELECT COUNT(*) FROM items_fts").fetchone()[0])
        item1 = conn.execute(
            "SELECT version, payload, search_text, state FROM items "
            "WHERE owner_id=? AND character_id=? AND item_id=1",
            (owner, character),
        ).fetchone()
        item2 = conn.execute(
            "SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=2",
            (owner, character),
        ).fetchone()
        item3 = conn.execute(
            "SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=3",
            (owner, character),
        ).fetchone()
        item7 = conn.execute(
            "SELECT state, version FROM items WHERE owner_id=? AND character_id=? AND item_id=7",
            (owner, character),
        ).fetchone()
        match_item7 = int(
            conn.execute(
                "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
                "AND items_fts MATCH ?",
                (owner, character, "scope0 AND activeitem7"),
            ).fetchone()[0]
        )
        match_revised = int(
            conn.execute(
                "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
                "AND items_fts MATCH ?",
                (owner, character, "revisedtoken"),
            ).fetchone()[0]
        )
        match_genc = int(
            conn.execute(
                "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
                "AND items_fts MATCH ?",
                (owner, character, "genctoken"),
            ).fetchone()[0]
        )
        cross_scope_item2 = conn.execute(
            "SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=2",
            mt.SCOPES[1],
        ).fetchone()
        scope0_item2 = conn.execute(
            "SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=2",
            mt.SCOPES[0],
        ).fetchone()
        scope2_item3 = conn.execute(
            "SELECT version FROM items WHERE owner_id=? AND character_id=? AND item_id=3",
            mt.SCOPES[2],
        ).fetchone()
        return {
            "active": active,
            "deleted": deleted,
            "tombstones": tombstones,
            "fts_rows": fts_rows,
            "item1_version": int(item1[0]) if item1 is not None else 0,
            "item2_version": int(item2[0]) if item2 is not None else 0,
            "item3_version": int(item3[0]) if item3 is not None else 0,
            "item7_active": 1 if item7 is not None and item7[0] == "active" else 0,
            "item7_version": int(item7[1]) if item7 is not None else 0,
            "match_item7": match_item7,
            "match_revised": match_revised,
            "match_genc": match_genc,
            "scope1_item2_version": int(cross_scope_item2[0]) if cross_scope_item2 is not None else 0,
            "scope0_item2_version": int(scope0_item2[0]) if scope0_item2 is not None else 0,
            "scope2_item3_version": int(scope2_item3[0]) if scope2_item3 is not None else 0,
        }
    except (sqlite3.Error, TypeError, ValueError):
        raise GenSafetyError("view metrics failed") from None


def _close_quietly(conn: sqlite3.Connection | None) -> None:
    if conn is None:
        return
    try:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass
    try:
        conn.close()
    except sqlite3.Error:
        pass


def _cleanup_handle(handle: dict[str, Any] | None) -> bool:
    if handle is None:
        return True
    try:
        d19._refresh_case_sidecar_identities(handle)
    except Exception:
        pass
    try:
        return bool(d19._cleanup_case(handle))
    except Exception:
        return False


def _cases_recycled(ws: lc.Workspace) -> bool:
    cases = ws.work_root / d19.CASES_DIR_NAME
    if not os.path.lexists(cases):
        return True
    try:
        return not any(cases.iterdir())
    except OSError:
        return False


def _scenario_ordered(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    ws, contexts = create_generational_workspace(owned_workspaces)
    handle: dict[str, Any] | None = None
    reader_a = reader_b = reader_c = reopened = None
    try:
        source_sha = d19._hash_regular(ws.source_path)
        baseline_hashes = d19._baseline_hashes(contexts)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        handle = d19._create_wal_case(ws, "genorder")
        case_path = handle["case_path"]
        # Reader A pinned at generation A before any commit.
        reader_a = _open_readonly(handle)
        reader_a.execute("BEGIN")
        a_before = _view_metrics(reader_a)
        _apply_generation_b(handle)
        b_frames = _read_wal_frames(handle)["frames"]
        # Reader B pinned at generation B before C commit.
        reader_b = _open_readonly(handle)
        reader_b.execute("BEGIN")
        b_before = _view_metrics(reader_b)
        _apply_generation_c(handle)
        total_frames = _read_wal_frames(handle)["frames"]
        reader_c = _open_readonly(handle)
        reader_c.execute("BEGIN")
        c_metrics = _view_metrics(reader_c)
        a_after = _view_metrics(reader_a)
        b_after = _view_metrics(reader_b)
        readers_ok = bool(
            a_before == a_after
            and a_after["active"] == 72
            and a_after["deleted"] == 0
            and a_after["tombstones"] == 0
            and a_after["fts_rows"] == 72
            and a_after["item1_version"] == 1
            and a_after["item7_active"] == 1
            and a_after["match_item7"] == 1
            and a_after["match_revised"] == 0
            and a_after["match_genc"] == 0
            and b_before == b_after
            and b_after["active"] == 66
            and b_after["deleted"] == 6
            and b_after["tombstones"] == 6
            and b_after["fts_rows"] == 66
            and b_after["item1_version"] == 2
            and b_after["item2_version"] == 1
            and b_after["item3_version"] == 1
            and b_after["item7_active"] == 0
            and b_after["item7_version"] == 2
            and b_after["match_item7"] == 0
            and b_after["match_revised"] == 1
            and b_after["match_genc"] == 0
            and b_after["scope1_item2_version"] == 2
            and b_after["scope0_item2_version"] == 1
            and b_after["scope2_item3_version"] == 1
            and c_metrics["active"] == 66
            and c_metrics["deleted"] == 6
            and c_metrics["tombstones"] == 6
            and c_metrics["fts_rows"] == 66
            and c_metrics["item1_version"] == 3
            and c_metrics["item2_version"] == 1
            and c_metrics["item3_version"] == 1
            and c_metrics["item7_active"] == 0
            and c_metrics["item7_version"] == 2
            and c_metrics["match_item7"] == 0
            and c_metrics["match_revised"] == 1
            and c_metrics["match_genc"] == 1
            and c_metrics["scope1_item2_version"] == 3
            and c_metrics["scope0_item2_version"] == 1
            and c_metrics["scope2_item3_version"] == 2
        )
        checks = {key: False for key in SCENARIO_CHECKS["generational_views_and_ordered_checkpoint"]}
        checks["readers_a_b_c_distinct_generations"] = bool(
            total_frames > b_frames > 0 and readers_ok
        )
        checks["views_match_versions_tombstones_and_match"] = bool(
            a_after["item7_active"] == 1
            and b_after["item7_active"] == 0
            and c_metrics["match_revised"] == 1
            and c_metrics["match_genc"] == 1
            and b_after["match_genc"] == 0
            and a_after["match_revised"] == 0
        )
        main_sha_pre = d19._hash_regular(case_path)

        def interrupt_hook(stage: str) -> None:
            if stage == "before_checkpoint":
                raise KeyboardInterrupt()

        interrupted = False
        try:
            _passive_checkpoint(handle, fault_hook=interrupt_hook)
        except KeyboardInterrupt:
            interrupted = True
        checks["interrupted_passive_retry_no_state_change"] = bool(
            interrupted
            and d19._hash_regular(case_path) == main_sha_pre
            and _read_wal_frames(handle)["frames"] == total_frames
            and _view_metrics(reader_a) == a_after
            and _view_metrics(reader_b) == b_after
            and _view_metrics(reader_c) == c_metrics
        )
        p0 = _passive_checkpoint(handle)
        t_block1 = _truncate_checkpoint(handle)
        checks["passive_boundary_advances_after_release"] = False
        checks["truncate_blocked_busy_while_reader_remains"] = bool(
            t_block1["busy"] == 1
            and t_block1["log"] == total_frames
            and 0 <= t_block1["checkpointed"] < total_frames
            and _read_wal_frames(handle)["frames"] == total_frames
        )
        # Release oldest A first while B/C remain -> progress to B boundary.
        _close_quietly(reader_a)
        reader_a = None
        p1 = _passive_checkpoint(handle)
        t_block2 = _truncate_checkpoint(handle)
        blocked_count = int(t_block1["busy"] == 1) + int(t_block2["busy"] == 1)
        checks["truncate_blocked_busy_while_reader_remains"] = bool(
            checks["truncate_blocked_busy_while_reader_remains"]
            and t_block2["busy"] == 1
            and t_block2["checkpointed"] < total_frames
        )
        _close_quietly(reader_b)
        reader_b = None
        p2 = _passive_checkpoint(handle)
        t_block3 = _truncate_checkpoint(handle)
        blocked_count += int(t_block3["busy"] == 1)
        checks["truncate_blocked_busy_while_reader_remains"] = bool(
            checks["truncate_blocked_busy_while_reader_remains"]
            and t_block3["busy"] == 1
            and t_block3["checkpointed"] == total_frames
        )
        checks["passive_boundary_advances_after_release"] = bool(
            p0["busy"] == 0
            and p0["log"] == total_frames
            and p0["checkpointed"] == 0
            and p0["wal_frames"] == total_frames
            and p0["main_sha_changed"] is False
            and p1["busy"] == 0
            and p1["log"] == total_frames
            and p1["checkpointed"] == b_frames
            and p1["wal_frames"] == total_frames
            and p1["main_sha_changed"] is True
            and p2["busy"] == 0
            and p2["log"] == total_frames
            and p2["checkpointed"] == total_frames
            and p2["wal_frames"] == total_frames
            and p2["main_sha_changed"] is True
            and _view_metrics(reader_c) == c_metrics
        )
        _close_quietly(reader_c)
        reader_c = None
        final = _truncate_checkpoint(handle)
        final_frames = _read_wal_frames(handle)["frames"]
        checks["final_truncate_zero_wal_truncated"] = bool(
            final["busy"] == 0
            and final["log"] == 0
            and final["checkpointed"] == 0
            and final_frames == 0
        )
        # Close all connections (including keeper), reopen read-only, validate C.
        try:
            keeper = handle.get("keeper")
            if keeper is not None:
                keeper.close()
                handle["keeper"] = None
        except sqlite3.Error:
            raise GenSafetyError("keeper close failed") from None
        reopened = cd.connect_readonly(case_path, timeout=0.25)
        reopened.execute("PRAGMA busy_timeout=250")
        re_metrics = _view_metrics(reopened)
        snap, c17, c18, a18, b18 = _capture_final_c(
            ws, case_path, contexts, "genorder-final-c"
        )
        duplicate_tombstones = _count_duplicate_tombstones(snap.path)
        checks["reopen_c_and_d16_d17_d18_consistent"] = bool(
            re_metrics["active"] == 66
            and re_metrics["deleted"] == 6
            and re_metrics["tombstones"] == 6
            and re_metrics["fts_rows"] == 66
            and re_metrics["item1_version"] == 3
            and re_metrics["match_item7"] == 0
            and re_metrics["match_revised"] == 1
            and re_metrics["match_genc"] == 1
            and snap.report["health"] == "healthy"
            and c17["health"] == "healthy"
            and c18["health"] == "healthy"
            and c18["database"]["observed_index_rows"] == 66
            and c18["database"]["query_mismatch_count"] == 0
            and c18["database"]["query_error_count"] == 0
            and c18["database"]["deleted_recall_leak_count"] == 0
            and c18["database"]["observed_query_count"]
            == c18["database"]["expected_query_count"]
            and a18["health"] == "inconsistent"
            and b18["health"] == "inconsistent"
            and duplicate_tombstones == 0
        )
        _close_quietly(reopened)
        reopened = None
        cleanup_ok = _cleanup_handle(handle)
        if cleanup_ok:
            handle = None
        checks["cleanup_ok"] = bool(cleanup_ok and _cases_recycled(ws))
        checks["source_baselines_sentinel_protected"] = bool(
            d19._hash_regular(ws.source_path) == source_sha
            and d19._hash_regular(sentinel) == sentinel_sha
            and d19._baseline_hashes(contexts) == baseline_hashes
        )
        summary = {
            "total_wal_frames": int(total_frames),
            "reader_b_boundary_frames": int(b_frames),
            "passive_checkpointed_initial": int(p0["checkpointed"]),
            "passive_checkpointed_after_a": int(p1["checkpointed"]),
            "passive_checkpointed_after_b": int(p2["checkpointed"]),
            "truncate_blocked_busy_count": int(blocked_count),
            "final_truncate_busy": int(final["busy"]),
            "final_truncate_log": int(final["log"]),
            "final_truncate_checkpointed": int(final["checkpointed"]),
            "final_wal_frames": int(final_frames),
            "c_active_rows": int(c_metrics["active"]),
            "c_deleted_rows": int(c_metrics["deleted"]),
            "c_tombstones": int(c_metrics["tombstones"]),
            "c_fts_rows": int(c_metrics["fts_rows"]),
            "duplicate_tombstones": int(duplicate_tombstones),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        for conn in (reader_a, reader_b, reader_c, reopened):
            _close_quietly(conn)
        if handle is not None:
            _cleanup_handle(handle)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_out_of_order(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    ws, contexts = create_generational_workspace(owned_workspaces)
    handle: dict[str, Any] | None = None
    reader_a = reader_b = reader_c = reopened = None
    try:
        source_sha = d19._hash_regular(ws.source_path)
        baseline_hashes = d19._baseline_hashes(contexts)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        handle = d19._create_wal_case(ws, "genoutoforder")
        case_path = handle["case_path"]
        reader_a = _open_readonly(handle)
        reader_a.execute("BEGIN")
        a_metrics = _view_metrics(reader_a)
        _apply_generation_b(handle)
        reader_b = _open_readonly(handle)
        reader_b.execute("BEGIN")
        b_metrics = _view_metrics(reader_b)
        _apply_generation_c(handle)
        total_frames = _read_wal_frames(handle)["frames"]
        reader_c = _open_readonly(handle)
        reader_c.execute("BEGIN")
        c_metrics = _view_metrics(reader_c)
        p0 = _passive_checkpoint(handle)
        t0 = _truncate_checkpoint(handle)
        # Release newer B first while older A remains pinned.
        _close_quietly(reader_b)
        reader_b = None
        p1 = _passive_checkpoint(handle)
        t1 = _truncate_checkpoint(handle)
        main_after_newer = d19._hash_regular(case_path)
        checks = {key: False for key in SCENARIO_CHECKS["out_of_order_reader_release_guard"]}
        checks["initial_passive_stays_at_oldest_boundary"] = bool(
            p0["busy"] == 0
            and p0["log"] == total_frames
            and p0["checkpointed"] == 0
            and p0["wal_frames"] == total_frames
            and p0["main_sha_changed"] is False
            and _view_metrics(reader_a) == a_metrics
            and _view_metrics(reader_c) == c_metrics
        )
        checks["release_newer_reader_cannot_cross_older"] = bool(
            p1["busy"] == 0
            and p1["log"] == total_frames
            and p1["checkpointed"] == 0
            and p1["wal_frames"] == total_frames
            and p1["main_sha_changed"] is False
        )
        checks["truncate_blocked_busy_while_older_remains"] = bool(
            t0["busy"] == 1 and t1["busy"] == 1
            and t0["log"] == total_frames
            and t1["log"] == total_frames
            and 0 <= t1["checkpointed"] < total_frames
        )
        # Release older A while C pinned at end -> checkpoint can advance to total.
        _close_quietly(reader_a)
        reader_a = None
        p2 = _passive_checkpoint(handle)
        main_after_older = d19._hash_regular(case_path)
        checks["older_release_advances_checkpoint"] = bool(
            p2["busy"] == 0
            and p2["log"] == total_frames
            and p2["checkpointed"] == total_frames
            and p2["wal_frames"] == total_frames
            and p2["main_sha_changed"] is True
            and main_after_older != main_after_newer
            and _view_metrics(reader_c) == c_metrics
        )
        t2 = _truncate_checkpoint(handle)
        checks["truncate_blocked_busy_while_older_remains"] = bool(
            checks["truncate_blocked_busy_while_older_remains"]
            and t2["busy"] == 1
            and t2["checkpointed"] == total_frames
        )
        _close_quietly(reader_c)
        reader_c = None
        final = _truncate_checkpoint(handle)
        final_frames = _read_wal_frames(handle)["frames"]
        checks["final_truncate_zero_wal_truncated"] = bool(
            final["busy"] == 0
            and final["log"] == 0
            and final["checkpointed"] == 0
            and final_frames == 0
        )
        keeper = handle.get("keeper")
        if keeper is not None:
            keeper.close()
            handle["keeper"] = None
        reopened = cd.connect_readonly(case_path, timeout=0.25)
        reopened.execute("PRAGMA busy_timeout=250")
        re_metrics = _view_metrics(reopened)
        snap, c17, c18, a18, b18 = _capture_final_c(
            ws, case_path, contexts, "genoutoforder-final-c"
        )
        duplicate_tombstones = _count_duplicate_tombstones(snap.path)
        checks["reopen_c_and_d16_d17_d18_consistent"] = bool(
            re_metrics["active"] == 66
            and re_metrics["deleted"] == 6
            and re_metrics["tombstones"] == 6
            and re_metrics["fts_rows"] == 66
            and re_metrics["item1_version"] == 3
            and re_metrics["match_item7"] == 0
            and re_metrics["match_revised"] == 1
            and re_metrics["match_genc"] == 1
            and snap.report["health"] == "healthy"
            and c17["health"] == "healthy"
            and c18["health"] == "healthy"
            and c18["database"]["observed_index_rows"] == 66
            and c18["database"]["query_mismatch_count"] == 0
            and c18["database"]["query_error_count"] == 0
            and c18["database"]["deleted_recall_leak_count"] == 0
            and a18["health"] == "inconsistent"
            and b18["health"] == "inconsistent"
            and duplicate_tombstones == 0
        )
        _close_quietly(reopened)
        reopened = None
        cleanup_ok = _cleanup_handle(handle)
        if cleanup_ok:
            handle = None
        checks["cleanup_ok"] = bool(cleanup_ok and _cases_recycled(ws))
        checks["source_baselines_sentinel_protected"] = bool(
            d19._hash_regular(ws.source_path) == source_sha
            and d19._hash_regular(sentinel) == sentinel_sha
            and d19._baseline_hashes(contexts) == baseline_hashes
        )
        summary = {
            "total_wal_frames": int(total_frames),
            "passive_initial": int(p0["checkpointed"]),
            "passive_after_release_newer": int(p1["checkpointed"]),
            "passive_after_release_older": int(p2["checkpointed"]),
            "truncate_blocked_busy_count": int(
                int(t0["busy"] == 1) + int(t1["busy"] == 1) + int(t2["busy"] == 1)
            ),
            "final_truncate_busy": int(final["busy"]),
            "final_wal_frames": int(final_frames),
            "c_active_rows": int(c_metrics["active"]),
            "c_deleted_rows": int(c_metrics["deleted"]),
            "c_tombstones": int(c_metrics["tombstones"]),
            "c_fts_rows": int(c_metrics["fts_rows"]),
            "duplicate_tombstones": int(duplicate_tombstones),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        for conn in (reader_a, reader_b, reader_c, reopened):
            _close_quietly(conn)
        if handle is not None:
            _cleanup_handle(handle)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_autocheckpoint(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    ws, contexts = create_generational_workspace(owned_workspaces)
    off: dict[str, Any] | None = None
    on: dict[str, Any] | None = None
    connections: list[sqlite3.Connection] = []
    try:
        source_sha = d19._hash_regular(ws.source_path)
        baseline_hashes = d19._baseline_hashes(contexts)
        sentinel, sentinel_sha = d19._write_existing_sentinel(ws)
        off = d19._create_wal_case(ws, "auto-off")
        on = d19._create_wal_case(ws, "auto-on")
        off_main_before = d19._hash_regular(off["case_path"])
        on_main_before = d19._hash_regular(on["case_path"])
        off_frames_before = _read_wal_frames(off)["frames"]
        on_frames_before = _read_wal_frames(on)["frames"]
        auto_on_setting = _set_autocheckpoint(on, AUTOCHECKPOINT_THRESHOLD)
        _apply_generation_b(off)
        _apply_generation_b(on)
        off_main_after = d19._hash_regular(off["case_path"])
        on_main_after = d19._hash_regular(on["case_path"])
        off_frames = _read_wal_frames(off)["frames"]
        on_frames = _read_wal_frames(on)["frames"]
        ro_off = _open_readonly(off)
        connections.append(ro_off)
        ro_on = _open_readonly(on)
        connections.append(ro_on)
        off_normal = _view_metrics(ro_off)
        on_normal = _view_metrics(ro_on)
        imm_off = _open_readonly(off, immutable=True)
        connections.append(imm_off)
        imm_on = _open_readonly(on, immutable=True)
        connections.append(imm_on)
        off_imm = _view_metrics(imm_off)
        on_imm = _view_metrics(imm_on)
        for conn in connections:
            _close_quietly(conn)
        connections.clear()
        checks = {key: False for key in SCENARIO_CHECKS["autocheckpoint_off_on_contrast"]}
        checks["auto_off_main_unchanged_and_wal_frames_present"] = bool(
            off_main_before == off_main_after
            and off_frames_before == 0
            and off_frames > 0
        )
        checks["auto_on_main_changed_by_real_autocheckpoint"] = bool(
            auto_on_setting == AUTOCHECKPOINT_THRESHOLD
            and on_main_before != on_main_after
            and on_frames_before == 0
            and on_main_after != off_main_after
        )
        checks["normal_readers_see_b_both_cases"] = bool(
            off_normal["active"] == 66
            and off_normal["deleted"] == 6
            and off_normal["item1_version"] == 2
            and off_normal["item7_active"] == 0
            and off_normal["match_revised"] == 1
            and on_normal["active"] == 66
            and on_normal["deleted"] == 6
            and on_normal["item1_version"] == 2
            and on_normal["item7_active"] == 0
            and on_normal["match_revised"] == 1
        )
        checks["immutable_main_reads_show_a_off_b_on"] = bool(
            off_imm["active"] == 72
            and off_imm["deleted"] == 0
            and off_imm["item1_version"] == 1
            and off_imm["item7_active"] == 1
            and off_imm["match_revised"] == 0
            and on_imm["active"] == 66
            and on_imm["deleted"] == 6
            and on_imm["item1_version"] == 2
            and on_imm["item7_active"] == 0
            and on_imm["match_revised"] == 1
        )
        off_cleanup = _cleanup_handle(off)
        if off_cleanup:
            off = None
        on_cleanup = _cleanup_handle(on)
        if on_cleanup:
            on = None
        checks["cleanup_ok"] = bool(
            off_cleanup and on_cleanup and _cases_recycled(ws)
        )
        checks["sources_baselines_sentinel_protected"] = bool(
            d19._hash_regular(ws.source_path) == source_sha
            and d19._hash_regular(sentinel) == sentinel_sha
            and d19._baseline_hashes(contexts) == baseline_hashes
        )
        summary = {
            "auto_off_main_changed": bool(off_main_before != off_main_after),
            "auto_on_main_changed": bool(on_main_before != on_main_after),
            "auto_off_wal_frames": int(off_frames),
            "auto_on_wal_frames": int(on_frames),
            "auto_off_immutable_active": int(off_imm["active"]),
            "auto_on_immutable_active": int(on_imm["active"]),
            "auto_off_immutable_deleted": int(off_imm["deleted"]),
            "auto_on_immutable_deleted": int(on_imm["deleted"]),
            "auto_off_normal_active": int(off_normal["active"]),
            "auto_on_normal_active": int(on_normal["active"]),
        }
        return {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        for conn in connections:
            _close_quietly(conn)
        if off is not None:
            _cleanup_handle(off)
        if on is not None:
            _cleanup_handle(on)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {
            key: (False if SCENARIO_SUMMARY_TYPES[name][key] is bool else 0)
            for key in SCENARIO_SUMMARY_KEYS[name]
        },
    }


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "generational_views_and_ordered_checkpoint":
        return bool(
            summary["total_wal_frames"] > 0
            and 0 < summary["reader_b_boundary_frames"] < summary["total_wal_frames"]
            and summary["passive_checkpointed_initial"] == 0
            and summary["passive_checkpointed_after_a"]
            == summary["reader_b_boundary_frames"]
            and summary["passive_checkpointed_after_b"]
            == summary["total_wal_frames"]
            and summary["truncate_blocked_busy_count"] == 3
            and summary["final_truncate_busy"] == 0
            and summary["final_truncate_log"] == 0
            and summary["final_truncate_checkpointed"] == 0
            and summary["final_wal_frames"] == 0
            and summary["c_active_rows"] == 66
            and summary["c_deleted_rows"] == 6
            and summary["c_tombstones"] == 6
            and summary["c_fts_rows"] == 66
            and summary["duplicate_tombstones"] == 0
        )
    if name == "out_of_order_reader_release_guard":
        return bool(
            summary["total_wal_frames"] > 0
            and summary["passive_initial"] == 0
            and summary["passive_after_release_newer"] == 0
            and summary["passive_after_release_older"]
            == summary["total_wal_frames"]
            and summary["truncate_blocked_busy_count"] == 3
            and summary["final_truncate_busy"] == 0
            and summary["final_wal_frames"] == 0
            and summary["c_active_rows"] == 66
            and summary["c_deleted_rows"] == 6
            and summary["c_tombstones"] == 6
            and summary["c_fts_rows"] == 66
            and summary["duplicate_tombstones"] == 0
        )
    if name == "autocheckpoint_off_on_contrast":
        return bool(
            summary["auto_off_main_changed"] is False
            and summary["auto_on_main_changed"] is True
            and summary["auto_off_wal_frames"] > 0
            and summary["auto_on_wal_frames"] >= 0
            and summary["auto_on_wal_frames"]
            <= summary["auto_off_wal_frames"]
            and summary["auto_off_immutable_active"] == 72
            and summary["auto_on_immutable_active"] == 66
            and summary["auto_off_immutable_deleted"] == 0
            and summary["auto_on_immutable_deleted"] == 6
            and summary["auto_off_normal_active"] == 66
            and summary["auto_on_normal_active"] == 66
        )
    return False


def validate_generational_report(report: Any) -> None:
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
        raise GenValidationError("report fields invalid")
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
        raise GenValidationError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise GenValidationError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise GenValidationError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise GenValidationError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise GenValidationError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise GenValidationError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            expected_type = SCENARIO_SUMMARY_TYPES[name][key]
            value = summary[key]
            if expected_type is bool:
                if type(value) is not bool:
                    raise GenValidationError("scenario summary bool type invalid")
            else:
                if not _is_nonneg_int(value):
                    raise GenValidationError("scenario summary int type invalid")
        if item["passed"] is not all(checks.values()):
            raise GenValidationError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise GenValidationError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise GenValidationError("report cleanup invalid")
    if report["status"] != ("ok" if all_passed and cleanup["workspace_removed"] else "failed"):
        raise GenValidationError("report status mismatch")
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    if (
        "/" in serialized
        or "\\" in serialized
        or "\x00" in serialized
        or any(ord(ch) < 32 for ch in serialized)
        or any(
            token in serialized
            for token in (
                "owner-alpha",
                "activeitem",
                "revisedtoken",
                "genctoken",
                "SELECT ",
                "sqlite",
            )
        )
    ):
        raise GenValidationError("report contains raw text or path")


def _failure_report(exc: BaseException) -> dict[str, Any]:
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


def run_wal_generational_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        ("generational_views_and_ordered_checkpoint", _scenario_ordered),
        ("out_of_order_reader_release_guard", _scenario_out_of_order),
        ("autocheckpoint_off_on_contrast", _scenario_autocheckpoint),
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
        if all(
            scenarios[name]["passed"] is True
            for name in SCENARIO_NAMES
        )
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
    validate_generational_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_wal_generational_drill.py",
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
            "D20 WAL 多读者分代快照与检查点推进演练；仅自建合成副本，"
            "无外部路径/命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D20 分代快照/检查点 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D20 专项单元测试"
    )
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON"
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
                "test_wal_generational_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_wal_generational_drill()
    except Exception as exc:  # noqa: BLE001 - sanitized failure JSON
        report = _failure_report(exc)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
