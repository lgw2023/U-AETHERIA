#!/usr/bin/env python3
"""D19 WAL 事务崩溃原子性演练。

固定合成写入子进程在事务多个中间点、COMMIT 前、COMMIT 成功返回后立即
os._exit。只对本次自建牺牲工作副本注入；基准源/已有结果不动。崩溃后通过
D16 只读固定视图快照隔离 WAL，再用 D17+D18 独立 A/B 信任预期验证全部旧态
或全部新态；另测重试、再次打开幂等及非原子拆分反例。进程崩溃非断电。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import subprocess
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
import health_drill as h  # noqa: E402
import wal_snapshot_drill as d16  # noqa: E402
import logical_consistency_drill as d17  # noqa: E402
import fts_diagnostic_drill as d18  # noqa: E402

REPORT_FORMAT = "u-aetheria.wal-crash-drill-report-v1"
REPORT_VERSION = 1
CASE_FORMAT = "u-aetheria.wal-crash-case-report-v1"
CASE_VERSION = 1
CASE_KIND = "wal_crash_atomicity_case"
CHILD_ENV_FLAG = "AETHERIA_D19_CRASH_CHILD"
CHILD_ENV_ROOT = "AETHERIA_D19_WORKSPACE_ROOT"
CHILD_ENV_CASE = "AETHERIA_D19_CASE_ID"
CHILD_ENV_POINT = "AETHERIA_D19_CRASH_POINT"
CHILD_ENV_COLD = "AETHERIA_D19_COLD_CHILD"
CHILD_ALLOWED_ENV = {
    CHILD_ENV_FLAG,
    CHILD_ENV_ROOT,
    CHILD_ENV_CASE,
    CHILD_ENV_POINT,
    CHILD_ENV_COLD,
    "PYTHONDONTWRITEBYTECODE",
    "PYTHONNOUSERSITE",
    "LC_CTYPE",
    "__CF_USER_TEXT_ENCODING",
}
CHILD_EXIT_CODE = 73
CHILD_ERROR_EXIT_CODE = 64
CHILD_TIMEOUT_SECONDS = 5.0
CHECKPOINT_BUSY_TIMEOUT_SECONDS = 0.25
CHECKPOINT_MAX_SECONDS = 2.0
MARKER_NAME = "crash-marker.txt"
MARKER_MAX_BYTES = 256
CASES_DIR_NAME = "cases"
CASE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
SNAPSHOT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
_CHECKPOINT_HANDLE_REGISTRY: dict[object, dict[str, Any]] = {}

SCRATCH_ITEMS = 12
SCOPE_COUNT = len(mt.SCOPES)
GENERATION_A = "A"
GENERATION_B = "B"
CRASH_POINTS = (
    "after_begin",
    "after_item_update",
    "after_fts_update",
    "after_tombstone_insert",
    "after_fts_delete",
    "before_commit",
    "after_commit",
)
UPDATE_KEYS = {
    (mt.SCOPES[0][0], mt.SCOPES[0][1], 1),
    (mt.SCOPES[1][0], mt.SCOPES[1][1], 2),
}
TRUSTED_REVISIONS: dict[tuple[str, str, int], int] = {
    (mt.SCOPES[0][0], mt.SCOPES[0][1], 1): 2,
    (mt.SCOPES[1][0], mt.SCOPES[1][1], 2): 2,
}
TRUSTED_SEARCH_TEXTS: dict[tuple[str, str, int], str] = {
    (mt.SCOPES[0][0], mt.SCOPES[0][1], 1): "activeitem1 scope0 revisedtoken",
}
DELETED_ITEM_ID = 7

SCENARIO_NAMES = (
    "crash_precommit_old_state",
    "crash_after_commit_new_state",
    "retry_reopen_idempotence",
    "non_atomic_split_and_safety",
    "cold_reopen_and_write_replay_boundary",
    "reader_blocks_checkpoint_recovery",
)

CASE_CHECK_KEYS = (
    "marker_reached",
    "crash_exit",
    "wal_sidecars_present",
    "main_file_unchanged",
    "snapshot_captured",
    "expected_state_verified",
    "opposite_baseline_rejected",
    "source_protected",
    "existing_result_protected",
    "cleanup_ok",
)
CASE_REPORT_KEYS = {
    "format",
    "format_version",
    "synthetic_only",
    "test_only",
    "report_kind",
    "generated_at",
    "case_id",
    "crash_point",
    "expected_generation",
    "marker_ok",
    "marker_stage",
    "commit_returned",
    "wal_present",
    "wal_uncheckpointed_commit",
    "main_file_unchanged",
    "source_unchanged",
    "existing_result_unchanged",
    "expected_d17_health",
    "expected_d18_health",
    "opposite_d17_health",
    "opposite_d18_health",
    "duplicate_tombstones",
    "deleted_recall_leaks",
    "index_row_drift_rows",
    "cleanup_ok",
    "checks",
    "passed",
}


class CrashDiagnosticError(Exception):
    """D19 安全失败（消息不含原值、ID、路径、SQL 或异常文本）。"""


class CrashValidationError(CrashDiagnosticError):
    pass


class CrashSafetyError(CrashDiagnosticError):
    pass


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _is_hex64(value: Any) -> bool:
    return type(value) is str and bool(HEX64_RE.fullmatch(value))


def _is_utc_timestamp(value: Any) -> bool:
    if type(value) is not str or not UTC_RE.fullmatch(value):
        return False
    try:
        from datetime import datetime

        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


def _hash_regular(path: Path) -> str:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise CrashSafetyError("synthetic file unavailable") from exc
    try:
        st = os.fstat(fd)
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
        ):
            raise CrashSafetyError("synthetic file alias unsafe")
        digest = hashlib.sha256()
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
        return digest.hexdigest()
    except OSError as exc:
        raise CrashSafetyError("synthetic file read failed") from exc
    finally:
        os.close(fd)


def _create_contexts(
    ws: lc.Workspace,
) -> dict[str, dict[str, Any]]:
    baseline_a, digest_a, watermark_a = d17.create_trusted_logical_baseline(
        ws,
        item_count_per_scope=SCRATCH_ITEMS,
        deleted_every=0,
        name="baseline-a",
    )
    expected_a = d18.build_expected_fts_model(
        item_count_per_scope=SCRATCH_ITEMS, deleted_every=0
    )
    baseline_b, digest_b, watermark_b = d17.create_trusted_logical_baseline(
        ws,
        item_count_per_scope=SCRATCH_ITEMS,
        deleted_every=DELETED_ITEM_ID,
        name="baseline-b",
        trusted_revisions=TRUSTED_REVISIONS,
        trusted_search_texts=TRUSTED_SEARCH_TEXTS,
    )
    expected_b = d18.build_expected_fts_model(
        item_count_per_scope=SCRATCH_ITEMS,
        deleted_every=DELETED_ITEM_ID,
        trusted_revisions=TRUSTED_REVISIONS,
        trusted_search_texts=TRUSTED_SEARCH_TEXTS,
    )
    return {
        GENERATION_A: {
            "baseline_path": baseline_a,
            "baseline_digest": digest_a,
            "baseline_watermark": watermark_a,
            "fts_trusted": {
                "baseline_digest": digest_a,
                "baseline_watermark": watermark_a,
                "fts_expected": expected_a,
            },
        },
        GENERATION_B: {
            "baseline_path": baseline_b,
            "baseline_digest": digest_b,
            "baseline_watermark": watermark_b,
            "fts_trusted": {
                "baseline_digest": digest_b,
                "baseline_watermark": watermark_b,
                "fts_expected": expected_b,
            },
        },
    }


def create_crash_workspace() -> tuple[lc.Workspace, dict[str, dict[str, Any]]]:
    ws = lc.Workspace.create()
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


def _ensure_cases_root(ws: lc.Workspace) -> Path:
    cases = ws.work_root / CASES_DIR_NAME
    if not os.path.lexists(cases):
        try:
            os.mkdir(cases, 0o700)
        except FileExistsError:
            pass
        except OSError as exc:
            raise CrashSafetyError("cannot create case root") from exc
    try:
        st = os.lstat(cases)
    except OSError as exc:
        raise CrashSafetyError("case root unavailable") from exc
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISDIR(st.st_mode)
        or cases.parent != ws.work_root
    ):
        raise CrashSafetyError("case root unsafe")
    return cases


def _create_case_base(ws: lc.Workspace, case_id: str) -> dict[str, Any]:
    if type(case_id) is not str or not CASE_ID_RE.fullmatch(case_id):
        raise CrashValidationError("invalid case id")
    cases = _ensure_cases_root(ws)
    case_dir = cases / f"case-{case_id}"
    try:
        os.mkdir(case_dir, 0o700)
    except FileExistsError as exc:
        raise CrashSafetyError("case directory collision") from exc
    except OSError as exc:
        raise CrashSafetyError("cannot create case directory") from exc
    dir_identity: tuple[int, int] | None = None
    main_identity: tuple[int, int] | None = None
    base: dict[str, Any] = {
        "ws": ws,
        "case_id": case_id,
        "case_dir": case_dir,
        "dir_identity": None,
        "case_path": case_dir / "synthetic.sqlite3",
        "main_identity": None,
        "sidecar_identities": {},
        "keeper": None,
        "cold": False,
    }
    try:
        st = os.lstat(case_dir)
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISDIR(st.st_mode)
            or case_dir.parent != cases
        ):
            raise CrashSafetyError("case directory unsafe")
        dir_identity = (st.st_dev, st.st_ino)
        base["dir_identity"] = dir_identity
        case_path = base["case_path"]
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        src_fd = os.open(ws.source_path, flags)
        try:
            src_st = os.fstat(src_fd)
            if (
                stat.S_ISLNK(src_st.st_mode)
                or not stat.S_ISREG(src_st.st_mode)
                or src_st.st_nlink != 1
            ):
                raise CrashSafetyError("baseline source alias unsafe")
            dst_fd = os.open(
                case_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
            )
            try:
                dst_st = os.fstat(dst_fd)
                if not stat.S_ISREG(dst_st.st_mode) or dst_st.st_nlink != 1:
                    raise CrashSafetyError("case copy unsafe")
                main_identity = (dst_st.st_dev, dst_st.st_ino)
                base["main_identity"] = main_identity
                with os.fdopen(dst_fd, "wb") as dst_f:
                    dst_fd = -1
                    while True:
                        chunk = os.read(src_fd, 64 * 1024)
                        if not chunk:
                            break
                        dst_f.write(chunk)
                    dst_f.flush()
                    os.fsync(dst_f.fileno())
            finally:
                if dst_fd >= 0:
                    try:
                        os.close(dst_fd)
                    except OSError:
                        pass
        finally:
            os.close(src_fd)
        cd.fsync_dir(case_dir)
        return base
    except BaseException:
        if dir_identity is not None:
            _cleanup_case_dir(
                case_dir,
                dir_identity,
                expected_main_identity=main_identity,
                sidecar_identities={},
            )
        raise


def _create_wal_case(ws: lc.Workspace, case_id: str) -> dict[str, Any]:
    base = _create_case_base(ws, case_id)
    case_path: Path = base["case_path"]
    keeper: sqlite3.Connection | None = None
    try:
        keeper = sqlite3.connect(
            str(case_path), isolation_level=None, timeout=0.25
        )
        keeper.execute("PRAGMA busy_timeout=250")
        keeper.execute("PRAGMA foreign_keys=ON")
        mode = keeper.execute("PRAGMA journal_mode=WAL").fetchone()
        if mode is None or str(mode[0]).lower() != "wal":
            raise CrashSafetyError("sacrificial case not in WAL mode")
        keeper.execute("PRAGMA wal_autocheckpoint=0")
        keeper.execute("PRAGMA synchronous=FULL")
        keeper.execute("SELECT count(*) FROM maint_meta").fetchone()
        sidecars, side_state = h._guard_sidecars(case_path)
        if (
            side_state != "ok"
            or sidecars["-wal"] is None
            or sidecars["-shm"] is None
            or sidecars["-journal"] is not None
        ):
            raise CrashSafetyError("sacrificial case sidecars unavailable")
        sidecar_identities: dict[str, tuple[int, int]] = {}
        for suffix in ("-wal", "-shm"):
            sidecar = Path(str(case_path) + suffix)
            side_st = os.lstat(sidecar)
            if (
                stat.S_ISLNK(side_st.st_mode)
                or not stat.S_ISREG(side_st.st_mode)
                or side_st.st_nlink != 1
            ):
                raise CrashSafetyError("sacrificial case sidecar alias")
            sidecar_identities[sidecar.name] = (
                side_st.st_dev,
                side_st.st_ino,
            )
        checkpoint_binding = {
            "keeper": keeper,
            "ws": ws,
            "case_path": case_path,
            "dir_identity": base["dir_identity"],
            "main_identity": base["main_identity"],
            "sidecar_identities": dict(sidecar_identities),
            "token": object(),
        }
        base.update(
            {
                "keeper": keeper,
                "main_sha": _hash_regular(case_path),
                "wal_sha": _hash_regular(Path(str(case_path) + "-wal")),
                "sidecar_identities": sidecar_identities,
                "cold": False,
                "checkpoint_binding": checkpoint_binding,
            }
        )
        _CHECKPOINT_HANDLE_REGISTRY[checkpoint_binding["token"]] = base
        return base
    except BaseException:
        if keeper is not None:
            try:
                keeper.close()
            except sqlite3.Error:
                pass
        base["keeper"] = None
        _cleanup_case(base)
        raise


def _create_cold_wal_copy(ws: lc.Workspace, case_id: str) -> dict[str, Any]:
    """自建 WAL 模式牺牲副本后干净关闭初始化连接，不保留任何 keeper。"""
    base = _create_case_base(ws, case_id)
    case_path: Path = base["case_path"]
    setup: sqlite3.Connection | None = None
    try:
        setup = sqlite3.connect(
            str(case_path), isolation_level=None, timeout=0.25
        )
        setup.execute("PRAGMA busy_timeout=250")
        setup.execute("PRAGMA foreign_keys=ON")
        mode = setup.execute("PRAGMA journal_mode=WAL").fetchone()
        if mode is None or str(mode[0]).lower() != "wal":
            raise CrashSafetyError("cold case not in WAL mode")
        setup.execute("PRAGMA wal_autocheckpoint=0")
        setup.execute("PRAGMA synchronous=FULL")
        setup.execute("SELECT count(*) FROM maint_meta").fetchone()
        setup.close()
        setup = None
        sidecars, side_state = h._guard_sidecars(case_path)
        if side_state != "ok" or any(
            value is not None for value in sidecars.values()
        ):
            raise CrashSafetyError("cold case left sidecars before child")
        with open(case_path, "rb") as handle:
            header = handle.read(100)
        if (
            len(header) < 100
            or header[: len(h.SQLITE_MAGIC)] != h.SQLITE_MAGIC
            or header[18] != 2
            or header[19] != 2
        ):
            raise CrashSafetyError("cold case header not WAL")
        base.update(
            {
                "keeper": None,
                "main_sha": _hash_regular(case_path),
                "wal_sha": None,
                "sidecar_identities": {},
                "cold": True,
            }
        )
        return base
    except BaseException:
        if setup is not None:
            try:
                setup.close()
            except sqlite3.Error:
                pass
        base["keeper"] = None
        _cleanup_case(base)
        raise


def _marker_owned(marker: Path) -> bool:
    try:
        st = os.lstat(marker)
    except OSError:
        return False
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
        or st.st_size > MARKER_MAX_BYTES
    ):
        return False
    try:
        text = marker.read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return False
    return bool(
        re.fullmatch(
            "stage=(after_begin|after_item_update|after_fts_update|"
            "after_tombstone_insert|after_fts_delete|before_commit|after_commit)\n"
            "commit_returned=[01]\n",
            text,
        )
    )


def _cleanup_case_dir(
    case_dir: Path,
    dir_identity: tuple[int, int],
    *,
    expected_main_identity: tuple[int, int] | None = None,
    sidecar_identities: dict[str, tuple[int, int]] | None = None,
) -> bool:
    """只回收已识别且有身份证据的本次副本/sidecar/marker；保护碰撞/未识别项。"""
    try:
        st = os.lstat(case_dir)
    except OSError:
        return False
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISDIR(st.st_mode)
        or (st.st_dev, st.st_ino) != dir_identity
    ):
        return False
    try:
        entries = list(case_dir.iterdir())
    except OSError:
        return False
    sidecars = sidecar_identities or {}
    main_name = "synthetic.sqlite3"
    sidecar_names = {
        main_name + suffix for suffix in cd.SIDECAR_SUFFIXES
    }
    ok = True
    for entry in entries:
        try:
            if entry.name == main_name:
                if expected_main_identity is None:
                    ok = False
                    continue
                est = os.lstat(entry)
                if (
                    stat.S_ISREG(est.st_mode)
                    and not stat.S_ISLNK(est.st_mode)
                    and est.st_nlink == 1
                    and (est.st_dev, est.st_ino) == expected_main_identity
                ):
                    os.unlink(entry)
                else:
                    ok = False
            elif entry.name in sidecar_names:
                ident = sidecars.get(entry.name)
                if ident is None:
                    ok = False
                    continue
                est = os.lstat(entry)
                if (
                    stat.S_ISREG(est.st_mode)
                    and not stat.S_ISLNK(est.st_mode)
                    and est.st_nlink == 1
                    and (est.st_dev, est.st_ino) == ident
                ):
                    os.unlink(entry)
                else:
                    ok = False
            elif entry.name == MARKER_NAME:
                if _marker_owned(entry):
                    os.unlink(entry)
                else:
                    ok = False
            else:
                # 未识别项/碰撞项一律保留。
                ok = False
        except OSError:
            ok = False
    try:
        os.rmdir(case_dir)
    except OSError:
        return False
    try:
        cd.fsync_dir(case_dir.parent)
    except OSError:
        return False
    return ok


def _cleanup_case(handle: dict[str, Any]) -> bool:
    binding = handle.get("checkpoint_binding")
    if isinstance(binding, dict):
        token = binding.get("token")
        if _CHECKPOINT_HANDLE_REGISTRY.get(token) is handle:
            del _CHECKPOINT_HANDLE_REGISTRY[token]
    keeper = handle.get("keeper")
    if keeper is not None:
        try:
            keeper.close()
        except sqlite3.Error:
            pass
        handle["keeper"] = None
    return _cleanup_case_dir(
        handle["case_dir"],
        handle["dir_identity"],
        expected_main_identity=handle.get("main_identity"),
        sidecar_identities=handle.get("sidecar_identities", {}),
    )


def _prune_cases_root(ws: lc.Workspace) -> bool:
    cases = ws.work_root / CASES_DIR_NAME
    try:
        st = os.lstat(cases)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            return False
        if any(cases.iterdir()):
            return False
        os.rmdir(cases)
        cd.fsync_dir(ws.work_root)
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


def _apply_item_updates(conn: sqlite3.Connection) -> None:
    for scope_index, item_id, revision in (
        (0, 1, 2),
        (1, 2, 2),
    ):
        owner, character = mt.SCOPES[scope_index]
        key = (owner, character, item_id)
        kind = mt._kind(item_id)
        payload = mt._payload((owner, character), item_id, revision)
        if key in TRUSTED_SEARCH_TEXTS:
            search_text = TRUSTED_SEARCH_TEXTS[key]
        else:
            search_text = mt._search_text(scope_index, item_id, kind)
        updated_at = mt._updated_at(
            scope_index, item_id, max(0, revision - 1)
        )
        cursor = conn.execute(
            "UPDATE items SET kind=?, payload=?, search_text=?, version=?, "
            "updated_at=? WHERE owner_id=? AND character_id=? AND item_id=? "
            "AND state='active'",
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
            raise CrashSafetyError("synthetic update target mismatch")


def _apply_fts_updates(conn: sqlite3.Connection) -> None:
    for scope_index, item_id in ((0, 1), (1, 2)):
        owner, character = mt.SCOPES[scope_index]
        key = (owner, character, item_id)
        kind = mt._kind(item_id)
        if key in TRUSTED_SEARCH_TEXTS:
            token_text = TRUSTED_SEARCH_TEXTS[key]
        else:
            token_text = mt._search_text(scope_index, item_id, kind)
        cursor = conn.execute(
            "DELETE FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=?",
            (owner, character, item_id),
        )
        if cursor.rowcount != 1:
            raise CrashSafetyError("synthetic FTS update target mismatch")
        conn.execute(
            "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) "
            "VALUES(?,?,?,?)",
            (owner, character, item_id, token_text),
        )


def _apply_deletions(conn: sqlite3.Connection) -> None:
    for scope_index, (owner, character) in enumerate(mt.SCOPES):
        updated_at = mt._updated_at(scope_index, DELETED_ITEM_ID)
        cursor = conn.execute(
            "UPDATE items SET payload=NULL, search_text=NULL, state='deleted', "
            "version=2, updated_at=? WHERE owner_id=? AND character_id=? "
            "AND item_id=? AND state='active'",
            (updated_at, owner, character, DELETED_ITEM_ID),
        )
        if cursor.rowcount != 1:
            raise CrashSafetyError("synthetic delete target mismatch")
        existing = conn.execute(
            "SELECT COUNT(*) FROM deletions WHERE owner_id=? AND character_id=? "
            "AND item_id=?",
            (owner, character, DELETED_ITEM_ID),
        ).fetchone()[0]
        if existing != 0:
            raise CrashSafetyError("synthetic deletion ledger collision")
        conn.execute(
            "INSERT INTO deletions(owner_id,character_id,item_id,deleted_at,"
            "operation_id) VALUES(?,?,?,?,?)",
            (
                owner,
                character,
                DELETED_ITEM_ID,
                updated_at,
                f"del-{scope_index}-{DELETED_ITEM_ID}",
            ),
        )


def _apply_fts_deletes(conn: sqlite3.Connection) -> None:
    for owner, character in mt.SCOPES:
        cursor = conn.execute(
            "DELETE FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=?",
            (owner, character, DELETED_ITEM_ID),
        )
        if cursor.rowcount != 1:
            raise CrashSafetyError("synthetic FTS delete target mismatch")


def _apply_generation_b_steps(
    conn: sqlite3.Connection,
    crash_callback: Any | None = None,
) -> None:
    conn.execute("BEGIN IMMEDIATE")
    if crash_callback is not None:
        crash_callback("after_begin")
    _apply_item_updates(conn)
    if crash_callback is not None:
        crash_callback("after_item_update")
    _apply_fts_updates(conn)
    if crash_callback is not None:
        crash_callback("after_fts_update")
    _apply_deletions(conn)
    if crash_callback is not None:
        crash_callback("after_tombstone_insert")
    _apply_fts_deletes(conn)
    if crash_callback is not None:
        crash_callback("after_fts_delete")
    if crash_callback is not None:
        crash_callback("before_commit")
    conn.execute("COMMIT")
    if crash_callback is not None:
        crash_callback("after_commit")


def _apply_split_nonatomic(conn: sqlite3.Connection) -> None:
    """反例：只提交更新与 FTS 更新，拆分删除/墓碑与 FTS 删除。"""
    conn.execute("BEGIN IMMEDIATE")
    _apply_item_updates(conn)
    _apply_fts_updates(conn)
    conn.execute("COMMIT")


def _child_marker_path(case_dir: Path) -> Path:
    return case_dir / MARKER_NAME


def _child_mark_and_exit(
    case_dir: Path,
    point: str,
    commit_returned: bool,
) -> None:
    data = (
        f"stage={point}\ncommit_returned={'1' if commit_returned else '0'}\n"
    ).encode("ascii")
    marker = _child_marker_path(case_dir)
    try:
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        os._exit(CHILD_ERROR_EXIT_CODE)
    try:
        os.write(fd, data)
        os.fsync(fd)
    finally:
        os.close(fd)
    try:
        cd.fsync_dir(case_dir)
    except OSError:
        os._exit(CHILD_ERROR_EXIT_CODE)
    os._exit(CHILD_EXIT_CODE)


def _child_environment(
    ws: lc.Workspace,
    case_id: str,
    crash_point: str,
    *,
    cold: bool = False,
) -> dict[str, str]:
    """固定最小环境：不继承父进程额外变量（凭据/日志/路径等）。"""
    return {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        CHILD_ENV_FLAG: "1",
        CHILD_ENV_ROOT: str(ws.root),
        CHILD_ENV_CASE: case_id,
        CHILD_ENV_POINT: crash_point,
        CHILD_ENV_COLD: "1" if cold else "0",
    }


def _expected_generation_a_rows() -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    item_rows: list[tuple[Any, ...]] = []
    fts_rows: list[tuple[Any, ...]] = []
    for scope_index, (owner, character) in enumerate(mt.SCOPES):
        for item_id in range(1, SCRATCH_ITEMS + 1):
            kind = mt._kind(item_id)
            payload = mt._payload((owner, character), item_id, 1)
            search_text = mt._search_text(scope_index, item_id, kind)
            updated_at = mt._updated_at(scope_index, item_id)
            item_rows.append(
                (
                    owner,
                    character,
                    item_id,
                    kind,
                    payload,
                    search_text,
                    "active",
                    1,
                    updated_at,
                )
            )
            fts_rows.append((owner, character, item_id, search_text))
    item_rows.sort(key=lambda row: (row[0], row[1], row[2]))
    fts_rows.sort(key=lambda row: (row[0], row[1], row[2]))
    return item_rows, fts_rows


def _child_guard_dir(parent: Path, path: Path) -> None:
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise CrashSafetyError("case directory unavailable") from exc
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISDIR(st.st_mode)
        or path.parent != parent
    ):
        raise CrashSafetyError("case directory unsafe")


def _child_guard_case_path(
    ws: lc.Workspace, case_id: str, *, cold: bool = False
) -> tuple[Path, Path]:
    if type(case_id) is not str or not CASE_ID_RE.fullmatch(case_id):
        raise CrashValidationError("invalid child case id")
    cases_dir = ws.work_root / CASES_DIR_NAME
    _child_guard_dir(ws.work_root, cases_dir)
    case_dir = cases_dir / f"case-{case_id}"
    _child_guard_dir(cases_dir, case_dir)
    case_path = case_dir / "synthetic.sqlite3"
    try:
        st = os.lstat(case_path)
    except OSError as exc:
        raise CrashSafetyError("case database unavailable") from exc
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
    ):
        raise CrashSafetyError("case database alias unsafe")
    if case_path == ws.source_path:
        raise CrashSafetyError("case database is baseline source")
    for suffix in cd.SIDECAR_SUFFIXES:
        sidecar = Path(str(case_path) + suffix)
        if suffix == "-journal":
            if os.path.lexists(sidecar):
                raise CrashSafetyError("case has unsuitable journal")
            continue
        if cold:
            # 冷重开：写进程必须是最后一个连接，主进程不得留 keeper 或残留 sidecar。
            if os.path.lexists(sidecar):
                raise CrashSafetyError("cold case has existing WAL sidecar")
            continue
        try:
            side_st = os.lstat(sidecar)
        except OSError as exc:
            raise CrashSafetyError("case WAL sidecar missing") from exc
        if (
            stat.S_ISLNK(side_st.st_mode)
            or not stat.S_ISREG(side_st.st_mode)
            or side_st.st_nlink != 1
        ):
            raise CrashSafetyError("case WAL sidecar alias unsafe")
    try:
        with open(case_path, "rb") as handle:
            header = handle.read(100)
    except OSError as exc:
        raise CrashSafetyError("case header unreadable") from exc
    if (
        len(header) < 100
        or header[: len(h.SQLITE_MAGIC)] != h.SQLITE_MAGIC
        or header[18] != 2
        or header[19] != 2
    ):
        raise CrashSafetyError("case is not a safe WAL database")
    return case_dir, case_path


def _child_validate_case(
    conn: sqlite3.Connection,
    ws: lc.Workspace,
    case_path: Path,
) -> None:
    """在写入前严格核查完整代 A：全部作用域/行/墓碑/索引/schema。"""
    mode = conn.execute("PRAGMA journal_mode").fetchone()
    if mode is None or str(mode[0]).lower() != "wal":
        raise CrashSafetyError("case journal mode mismatch")
    version_row = conn.execute("PRAGMA user_version").fetchone()
    if version_row is None or version_row[0] != d17.EXPECTED_SCHEMA_VERSION:
        raise CrashSafetyError("case schema version mismatch")
    try:
        meta_rows = conn.execute(
            "SELECT key,value FROM maint_meta ORDER BY key"
        ).fetchall()
    except sqlite3.Error as exc:
        raise CrashSafetyError("case metadata unreadable") from exc
    meta = {str(row[0]): row[1] for row in meta_rows}
    if (
        len(meta_rows) != 3
        or set(meta) != {"format", "workspace_id", "nonce"}
        or meta.get("format") != mt.MODEL_FORMAT
        or meta.get("workspace_id") != ws.workspace_id
        or meta.get("nonce") != ws.nonce
    ):
        raise CrashSafetyError("case authority metadata mismatch")
    try:
        d18.validate_fixed_fts_schema(conn)
    except (d18.FtsValidationError, sqlite3.Error) as exc:
        raise CrashSafetyError("case fixed FTS schema mismatch") from exc
    expected_items, expected_fts = _expected_generation_a_rows()
    try:
        fetched_items = conn.execute(
            "SELECT owner_id,character_id,item_id,kind,payload,search_text,"
            "state,version,updated_at FROM items"
        ).fetchall()
        fetched_deletions = conn.execute(
            "SELECT owner_id,character_id,item_id,deleted_at,operation_id "
            "FROM deletions"
        ).fetchall()
        fetched_fts = conn.execute(
            "SELECT owner_id,character_id,item_id,token_text FROM items_fts"
        ).fetchall()
    except sqlite3.Error as exc:
        raise CrashSafetyError("case data unreadable") from exc
    if fetched_deletions:
        raise CrashSafetyError("case generation deletions not empty")
    fetched_items_sorted = sorted(
        (tuple(row) for row in fetched_items),
        key=lambda row: (row[0], row[1], row[2]),
    )
    fetched_fts_sorted = sorted(
        (tuple(row) for row in fetched_fts),
        key=lambda row: (row[0], row[1], row[2]),
    )
    if fetched_items_sorted != expected_items:
        raise CrashSafetyError("case full items mismatch")
    if fetched_fts_sorted != expected_fts:
        raise CrashSafetyError("case full FTS index mismatch")
    if case_path == ws.source_path:
        raise CrashSafetyError("case database is baseline source")


def _child_cleanup_cold_validation_sidecars(case_path: Path) -> None:
    """冷校验失败时仅移除本次只读验证在空 case 上生成的普通 sidecar。"""
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(case_path) + suffix)
        try:
            st = os.lstat(sidecar)
        except OSError:
            continue
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
        ):
            continue
        try:
            os.unlink(sidecar)
        except OSError:
            pass


def _child_main_from_env(argv: list[str] | None = None) -> None:
    if argv:
        os._exit(CHILD_ERROR_EXIT_CODE)
    conn: sqlite3.Connection | None = None
    cold = False
    validation_phase = False
    try:
        if os.environ.get(CHILD_ENV_FLAG) != "1":
            os._exit(CHILD_ERROR_EXIT_CODE)
        if any(key not in CHILD_ALLOWED_ENV for key in os.environ):
            os._exit(CHILD_ERROR_EXIT_CODE)
        root_value = os.environ.get(CHILD_ENV_ROOT, "")
        case_id = os.environ.get(CHILD_ENV_CASE, "")
        point = os.environ.get(CHILD_ENV_POINT, "")
        cold_value = os.environ.get(CHILD_ENV_COLD, "0")
        if (
            not root_value
            or "\x00" in root_value
            or len(root_value) > 4096
            or not CASE_ID_RE.fullmatch(case_id)
            or point not in CRASH_POINTS
            or cold_value not in ("0", "1")
        ):
            os._exit(CHILD_ERROR_EXIT_CODE)
        cold = cold_value == "1"
        ws = lc.Workspace.open(root_value)
        case_dir, case_path = _child_guard_case_path(ws, case_id, cold=cold)
        # 变更前只读连接严格校验完整代 A；不写任何表/索引/事务。
        validation_phase = True
        ro = cd.connect_readonly(case_path, timeout=0.25)
        try:
            _child_validate_case(ro, ws, case_path)
        finally:
            try:
                ro.close()
            except sqlite3.Error:
                pass
        validation_phase = False
        conn = sqlite3.connect(
            str(case_path), isolation_level=None, timeout=0.25
        )
        conn.execute("PRAGMA busy_timeout=250")
        conn.execute("PRAGMA foreign_keys=ON")
        keeper_mode = conn.execute("PRAGMA journal_mode").fetchone()
        if keeper_mode is None or str(keeper_mode[0]).lower() != "wal":
            raise CrashSafetyError("case journal mode changed")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute("PRAGMA synchronous=FULL")

        def crash_at(stage: str) -> None:
            if stage == point:
                _child_mark_and_exit(
                    case_dir, point, commit_returned=(point == "after_commit")
                )

        _apply_generation_b_steps(conn, crash_at)
        try:
            conn.close()
        except sqlite3.Error:
            pass
        conn = None
        os._exit(CHILD_ERROR_EXIT_CODE)
    except BaseException:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        if cold and validation_phase:
            try:
                case_dir_ref = locals().get("case_dir")
                case_path_ref = locals().get("case_path")
                if isinstance(case_path_ref, Path):
                    _child_cleanup_cold_validation_sidecars(case_path_ref)
            except Exception:  # noqa: BLE001
                pass
        os._exit(CHILD_ERROR_EXIT_CODE)


def _read_marker(
    handle: dict[str, Any], crash_point: str
) -> tuple[bool, str | None, bool]:
    marker = _child_marker_path(handle["case_dir"])
    try:
        st = os.lstat(marker)
    except OSError:
        return False, None, False
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
        or st.st_size > MARKER_MAX_BYTES
    ):
        return False, None, False
    try:
        text = marker.read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return False, None, False
    expected_commit = crash_point == "after_commit"
    expected = (
        f"stage={crash_point}\ncommit_returned={'1' if expected_commit else '0'}\n"
    )
    if text != expected:
        return False, None, False
    return True, crash_point, expected_commit


def _spawn_crash_child(
    ws: lc.Workspace,
    case_id: str,
    crash_point: str,
    *,
    timeout: float = CHILD_TIMEOUT_SECONDS,
    cold: bool = False,
) -> None:
    if type(case_id) is not str or not CASE_ID_RE.fullmatch(case_id):
        raise CrashValidationError("invalid crash case id")
    if type(crash_point) is not str or crash_point not in CRASH_POINTS:
        raise CrashValidationError("invalid crash point")
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(float(timeout))
        or timeout <= 0
        or timeout > CHILD_TIMEOUT_SECONDS
    ):
        raise CrashValidationError("invalid crash timeout")
    env = _child_environment(ws, case_id, crash_point, cold=cold)
    cmd = [sys.executable, "-B", "-W", "error", str(Path(__file__).resolve())]
    try:
        result = subprocess.run(
            cmd,
            env=env,
            cwd=str(ws.root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=float(timeout),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise CrashSafetyError("crash child timed out") from exc
    except OSError as exc:
        raise CrashSafetyError("crash child execution failed") from exc
    if result.returncode != CHILD_EXIT_CODE:
        raise CrashSafetyError("crash child failed before fault point")
    if result.stdout or result.stderr:
        raise CrashSafetyError("crash child output unexpected")


def _validate_snapshot(
    ws: lc.Workspace,
    snapshot_path: Path,
    contexts: dict[str, dict[str, Any]],
    generation: str,
    label: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if generation not in contexts:
        raise CrashValidationError("invalid generation")
    ctx = contexts[generation]
    logical_report = d17.diagnose_logical_database(
        ws,
        snapshot_path,
        baseline_path=ctx["baseline_path"],
        trusted_digest=ctx["baseline_digest"],
        trusted_watermark=ctx["baseline_watermark"],
    )
    d17.validate_logical_report(logical_report)
    fts_report = d18.diagnose_fts_database(
        ws,
        snapshot_path,
        baseline_path=ctx["baseline_path"],
        trusted=ctx["fts_trusted"],
    )
    d18.validate_fts_report(fts_report)
    return logical_report, fts_report


def _capture_and_validate(
    ws: lc.Workspace,
    case_path: Path,
    contexts: dict[str, dict[str, Any]],
    generation: str,
    snapshot_name: str,
) -> tuple[Any, dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    if (
        type(snapshot_name) is not str
        or not SNAPSHOT_NAME_RE.fullmatch(snapshot_name)
    ):
        raise CrashValidationError("invalid snapshot name")
    snapshot = d16.capture_wal_snapshot(ws, case_path, snapshot_name)
    d16.validate_snapshot_report(snapshot.report)
    expected17, expected18 = _validate_snapshot(
        ws, snapshot.path, contexts, generation, "expected"
    )
    opposite = GENERATION_B if generation == GENERATION_A else GENERATION_A
    opposite17, opposite18 = _validate_snapshot(
        ws, snapshot.path, contexts, opposite, "opposite"
    )
    return snapshot, expected17, expected18, opposite17, opposite18


def _count_duplicate_tombstones(snapshot_path: Path) -> int:
    conn = cd.connect_readonly(snapshot_path)
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM ("
            "SELECT owner_id,character_id,item_id,COUNT(*) AS c "
            "FROM deletions GROUP BY owner_id,character_id,item_id "
            "HAVING COUNT(*) > 1)"
        ).fetchone()
        return int(row[0]) if row is not None else 0
    except sqlite3.Error as exc:
        raise CrashSafetyError("cannot inspect tombstones") from exc
    finally:
        conn.close()


def _build_case_report(
    *,
    handle: dict[str, Any],
    crash_point: str,
    marker_ok: bool,
    marker_stage: str | None,
    commit_returned: bool,
    wal_present: bool,
    wal_uncheckpointed_commit: bool,
    main_file_unchanged: bool,
    source_unchanged: bool,
    existing_result_unchanged: bool,
    expected17: dict[str, Any],
    expected18: dict[str, Any],
    opposite17: dict[str, Any],
    opposite18: dict[str, Any],
    duplicate_tombstones: int,
    cleanup_ok: bool,
    snapshot_captured: bool,
) -> dict[str, Any]:
    expected_generation = (
        GENERATION_B if crash_point == "after_commit" else GENERATION_A
    )
    expected_d17_health = expected17["health"]
    expected_d18_health = expected18["health"]
    opposite_d17_health = opposite17["health"]
    opposite_d18_health = opposite18["health"]
    deleted_recall_leaks = expected18["database"]["deleted_recall_leak_count"]
    if deleted_recall_leaks is None:
        deleted_recall_leaks = 0
    missing = expected18["database"]["missing_index_rows"] or 0
    stale = expected18["database"]["stale_index_rows"] or 0
    extra = expected18["database"]["extra_index_rows"] or 0
    duplicate = expected18["database"]["duplicate_index_rows"] or 0
    index_row_drift_rows = missing + stale + extra + duplicate
    expected_state_verified = bool(
        expected_d17_health == "healthy"
        and expected_d18_health == "healthy"
        and duplicate_tombstones == 0
        and deleted_recall_leaks == 0
        and index_row_drift_rows == 0
    )
    opposite_rejected = bool(
        opposite_d17_health == "inconsistent"
        and opposite_d18_health == "inconsistent"
        and opposite17["fault_count"] > 0
        and opposite18["fault_count"] > 0
    )
    checks = {
        "marker_reached": bool(marker_ok),
        "crash_exit": bool(marker_ok),
        "wal_sidecars_present": bool(wal_present),
        "main_file_unchanged": bool(main_file_unchanged),
        "snapshot_captured": bool(snapshot_captured),
        "expected_state_verified": expected_state_verified,
        "opposite_baseline_rejected": opposite_rejected,
        "source_protected": bool(source_unchanged),
        "existing_result_protected": bool(existing_result_unchanged),
        "cleanup_ok": bool(cleanup_ok),
    }
    report = {
        "format": CASE_FORMAT,
        "format_version": CASE_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "report_kind": CASE_KIND,
        "generated_at": cd.utc_now(),
        "case_id": handle["case_id"],
        "crash_point": crash_point,
        "expected_generation": expected_generation,
        "marker_ok": bool(marker_ok),
        "marker_stage": marker_stage,
        "commit_returned": bool(commit_returned),
        "wal_present": bool(wal_present),
        "wal_uncheckpointed_commit": bool(wal_uncheckpointed_commit),
        "main_file_unchanged": bool(main_file_unchanged),
        "source_unchanged": bool(source_unchanged),
        "existing_result_unchanged": bool(existing_result_unchanged),
        "expected_d17_health": expected_d17_health,
        "expected_d18_health": expected_d18_health,
        "opposite_d17_health": opposite_d17_health,
        "opposite_d18_health": opposite_d18_health,
        "duplicate_tombstones": duplicate_tombstones,
        "deleted_recall_leaks": deleted_recall_leaks,
        "index_row_drift_rows": index_row_drift_rows,
        "cleanup_ok": bool(cleanup_ok),
        "checks": checks,
        "passed": all(checks.values()),
    }
    validate_crash_case_report(report)
    return report


def _run_crash_case(
    ws: lc.Workspace,
    contexts: dict[str, dict[str, Any]],
    case_id: str,
    crash_point: str,
    *,
    existing_result_path: Path | None = None,
    existing_result_sha: str | None = None,
    source_sha: str | None = None,
    cleanup: bool = True,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if source_sha is None:
        source_sha = _hash_regular(ws.source_path)
    if existing_result_path is not None and existing_result_sha is None:
        existing_result_sha = _hash_regular(existing_result_path)
    handle = _create_wal_case(ws, case_id)
    report: dict[str, Any] | None = None
    try:
        _spawn_crash_child(ws, case_id, crash_point)
        marker_ok, marker_stage, commit_returned = _read_marker(
            handle, crash_point
        )
        sidecars, side_state = h._guard_sidecars(handle["case_path"])
        wal_present = bool(
            side_state == "ok"
            and sidecars.get("-wal") is not None
            and sidecars.get("-shm") is not None
            and sidecars.get("-journal") is None
        )
        main_after = _hash_regular(handle["case_path"])
        main_file_unchanged = main_after == handle["main_sha"]
        test_snapshot, expected17, expected18, opposite17, opposite18 = (
            _capture_and_validate(
                ws,
                handle["case_path"],
                contexts,
                (
                    GENERATION_B
                    if crash_point == "after_commit"
                    else GENERATION_A
                ),
                f"{case_id}-e",
            )
        )
        duplicate_tombstones = _count_duplicate_tombstones(test_snapshot.path)
        wal_sha = _hash_regular(Path(str(handle["case_path"]) + "-wal"))
        wal_uncheckpointed_commit = bool(
            crash_point == "after_commit"
            and marker_ok
            and commit_returned
            and wal_present
            and main_file_unchanged
            and sidecars.get("-wal", 0) > 0
            and wal_sha != handle["wal_sha"]
        )
        source_unchanged = _hash_regular(ws.source_path) == source_sha
        existing_unchanged = (
            True
            if existing_result_path is None
            else _hash_regular(existing_result_path) == existing_result_sha
        )
        cleanup_ok = False
        if cleanup:
            cleanup_ok = _cleanup_case(handle)
            if cleanup_ok:
                _prune_cases_root(ws)
        else:
            cleanup_ok = True
        report = _build_case_report(
            handle=handle,
            crash_point=crash_point,
            marker_ok=marker_ok,
            marker_stage=marker_stage,
            commit_returned=commit_returned,
            wal_present=wal_present,
            wal_uncheckpointed_commit=wal_uncheckpointed_commit,
            main_file_unchanged=main_file_unchanged,
            source_unchanged=source_unchanged,
            existing_result_unchanged=existing_unchanged,
            expected17=expected17,
            expected18=expected18,
            opposite17=opposite17,
            opposite18=opposite18,
            duplicate_tombstones=duplicate_tombstones,
            cleanup_ok=cleanup_ok,
            snapshot_captured=True,
        )
        return report, (handle if not cleanup else None)
    finally:
        if cleanup:
            _cleanup_case(handle)


def validate_crash_case_report(report: Any) -> None:
    if type(report) is not dict or set(report) != CASE_REPORT_KEYS:
        raise CrashValidationError("case report fields invalid")
    if (
        type(report["format"]) is not str
        or report["format"] != CASE_FORMAT
        or type(report["format_version"]) is not int
        or report["format_version"] != CASE_VERSION
        or report["synthetic_only"] is not True
        or report["test_only"] is not True
        or type(report["report_kind"]) is not str
        or report["report_kind"] != CASE_KIND
        or not _is_utc_timestamp(report["generated_at"])
        or type(report["case_id"]) is not str
        or not CASE_ID_RE.fullmatch(report["case_id"])
        or type(report["crash_point"]) is not str
        or report["crash_point"] not in CRASH_POINTS
        or type(report["expected_generation"]) is not str
        or report["expected_generation"] not in (GENERATION_A, GENERATION_B)
    ):
        raise CrashValidationError("case report header invalid")
    for key in (
        "marker_ok",
        "commit_returned",
        "wal_present",
        "wal_uncheckpointed_commit",
        "main_file_unchanged",
        "source_unchanged",
        "existing_result_unchanged",
        "cleanup_ok",
        "passed",
    ):
        if type(report[key]) is not bool:
            raise CrashValidationError("case report bool invalid")
    if report["marker_stage"] is not None and (
        type(report["marker_stage"]) is not str
        or report["marker_stage"] not in CRASH_POINTS
    ):
        raise CrashValidationError("case marker stage invalid")
    health_values = {"healthy", "inconsistent", "rejected", "unsupported"}
    for key in (
        "expected_d17_health",
        "expected_d18_health",
        "opposite_d17_health",
        "opposite_d18_health",
    ):
        if type(report[key]) is not str or report[key] not in health_values:
            raise CrashValidationError("case health enum invalid")
    for key in (
        "duplicate_tombstones",
        "deleted_recall_leaks",
        "index_row_drift_rows",
    ):
        if not _is_nonneg_int(report[key]):
            raise CrashValidationError("case count invalid")
    checks = report["checks"]
    if type(checks) is not dict or set(checks) != set(CASE_CHECK_KEYS):
        raise CrashValidationError("case checks fields invalid")
    if not all(type(checks[key]) is bool for key in CASE_CHECK_KEYS):
        raise CrashValidationError("case check type invalid")
    expected_generation = (
        GENERATION_B if report["crash_point"] == "after_commit" else GENERATION_A
    )
    if report["expected_generation"] != expected_generation:
        raise CrashValidationError("case generation mismatch")
    if report["marker_ok"]:
        if report["marker_stage"] != report["crash_point"]:
            raise CrashValidationError("case marker stage mismatch")
        if report["commit_returned"] is not (
            report["crash_point"] == "after_commit"
        ):
            raise CrashValidationError("case commit flag mismatch")
    else:
        if report["marker_stage"] is not None or report["commit_returned"] is not False:
            raise CrashValidationError("case marker failure shape invalid")
    if report["wal_uncheckpointed_commit"]:
        if not (
            report["crash_point"] == "after_commit"
            and report["wal_present"]
            and report["main_file_unchanged"]
            and report["marker_ok"]
            and report["commit_returned"]
        ):
            raise CrashValidationError("uncheckpointed WAL commit claim invalid")
    if report["crash_point"] == "after_commit" and report["marker_ok"] and report["wal_present"]:
        if not report["wal_uncheckpointed_commit"]:
            raise CrashValidationError("after commit WAL commit missing")
    if checks["marker_reached"] != report["marker_ok"]:
        raise CrashValidationError("marker check mismatch")
    if checks["crash_exit"] != report["marker_ok"]:
        raise CrashValidationError("crash exit check mismatch")
    if checks["wal_sidecars_present"] != report["wal_present"]:
        raise CrashValidationError("wal check mismatch")
    if checks["main_file_unchanged"] != report["main_file_unchanged"]:
        raise CrashValidationError("main unchanged check mismatch")
    if checks["source_protected"] != report["source_unchanged"]:
        raise CrashValidationError("source protected check mismatch")
    if checks["existing_result_protected"] != report["existing_result_unchanged"]:
        raise CrashValidationError("existing result check mismatch")
    if checks["cleanup_ok"] != report["cleanup_ok"]:
        raise CrashValidationError("cleanup check mismatch")
    counts_zero = (
        report["duplicate_tombstones"] == 0
        and report["deleted_recall_leaks"] == 0
        and report["index_row_drift_rows"] == 0
    )
    expected_healthy = (
        report["expected_d17_health"] == "healthy"
        and report["expected_d18_health"] == "healthy"
        and counts_zero
    )
    if checks["expected_state_verified"] != expected_healthy:
        raise CrashValidationError("expected state check mismatch")
    opposite_rejected = (
        report["opposite_d17_health"] == "inconsistent"
        and report["opposite_d18_health"] == "inconsistent"
    )
    if checks["opposite_baseline_rejected"] != opposite_rejected:
        raise CrashValidationError("opposite baseline check mismatch")
    if report["passed"] is not all(checks.values()):
        raise CrashValidationError("passed flag mismatch")
    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
    if (
        "/" in serialized
        or "\\\\" in serialized
        or "\\x00" in serialized
        or "SELECT" in serialized
        or "owned" in serialized
        or any(ord(ch) < 32 for ch in serialized)
    ):
        raise CrashValidationError("case report contains unsafe text")
    if "owner-alpha" in serialized or "activeitem" in serialized:
        raise CrashValidationError("case report contains raw model values")


def _write_existing_sentinel(ws: lc.Workspace) -> tuple[Path, str]:
    sentinel = ws.work_root / "existing-result.json"
    if os.path.lexists(sentinel):
        raise CrashSafetyError("existing sentinel collision")
    data = b'{"sentinel":true}\n'
    target = cd.guard_direct_child_target(
        ws.root, ws.work_root, sentinel, CrashSafetyError, sidecar_suffixes=()
    )
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as exc:
        raise CrashSafetyError("cannot create existing sentinel") from exc
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    cd.fsync_dir(ws.work_root)
    return target, _hash_regular(target)


def _baseline_hashes(contexts: dict[str, dict[str, Any]]) -> dict[str, str]:
    return {
        key: _hash_regular(ctx["baseline_path"])
        for key, ctx in contexts.items()
    }


def _refresh_case_sidecar_identities(handle: dict[str, Any]) -> None:
    """仅记录当前普通无别名 WAL/SHM 身份；碰撞/链接不记录、不覆盖。"""
    identities: dict[str, tuple[int, int]] = {}
    case_path: Path = handle["case_path"]
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(case_path) + suffix)
        try:
            st = os.lstat(sidecar)
        except OSError:
            continue
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
        ):
            continue
        identities[sidecar.name] = (st.st_dev, st.st_ino)
    handle["sidecar_identities"] = identities


def _cold_pre_reopen_check(
    handle: dict[str, Any], crash_point: str
) -> dict[str, Any]:
    """父进程首次重开任何 SQLite 连接前只做文件级 marker/主库/WAL 核对。"""
    marker_ok, marker_stage, commit_returned = _read_marker(
        handle, crash_point
    )
    case_path: Path = handle["case_path"]
    try:
        main_st = os.lstat(case_path)
    except OSError:
        raise CrashSafetyError("cold case main missing")
    if (
        stat.S_ISLNK(main_st.st_mode)
        or not stat.S_ISREG(main_st.st_mode)
        or main_st.st_nlink != 1
    ):
        raise CrashSafetyError("cold case main unsafe")
    main_unchanged = _hash_regular(case_path) == handle["main_sha"]
    sidecars: dict[str, tuple[int, int]] = {}
    sizes: dict[str, int] = {}
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(case_path) + suffix)
        try:
            st = os.lstat(sidecar)
        except OSError as exc:
            raise CrashSafetyError("cold case WAL sidecar missing") from exc
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
        ):
            raise CrashSafetyError("cold case WAL sidecar unsafe")
        sidecars[sidecar.name] = (st.st_dev, st.st_ino)
        sizes[sidecar.name] = int(st.st_size)
    if os.path.lexists(Path(str(case_path) + "-journal")):
        raise CrashSafetyError("cold case has journal")
    handle["sidecar_identities"] = sidecars
    wal_size = sizes.get("synthetic.sqlite3-wal", 0)
    return {
        "marker_ok": marker_ok,
        "marker_stage": marker_stage,
        "commit_returned": commit_returned,
        "main_unchanged": main_unchanged,
        "main_sha": _hash_regular(case_path),
        "wal_present": True,
        "wal_size": wal_size,
        "shm_present": True,
        "wal_sha": _hash_regular(Path(str(case_path) + "-wal")),
    }


def _capture_cold_validate(
    ws: lc.Workspace,
    case_path: Path,
    contexts: dict[str, dict[str, Any]],
    generation: str,
    snapshot_name: str,
) -> tuple[Any, dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]]:
    snapshot = d16.capture_wal_snapshot(ws, case_path, snapshot_name)
    d16.validate_snapshot_report(snapshot.report)
    if snapshot.report["health"] != "healthy":
        raise CrashSafetyError("cold snapshot unhealthy")
    expected17, expected18 = _validate_snapshot(
        ws, snapshot.path, contexts, generation, "expected"
    )
    opposite = GENERATION_B if generation == GENERATION_A else GENERATION_A
    opposite17, opposite18 = _validate_snapshot(
        ws, snapshot.path, contexts, opposite, "opposite"
    )
    return snapshot, expected17, expected18, opposite17, opposite18


def _scenario_precommit() -> dict[str, Any]:
    ws, contexts = create_crash_workspace()
    try:
        source_sha = _hash_regular(ws.source_path)
        baseline_hashes = _baseline_hashes(contexts)
        sentinel, sentinel_sha = _write_existing_sentinel(ws)
        cases: list[dict[str, Any]] = []
        checks: dict[str, bool] = {}
        for index, point in enumerate(
            (
                "after_begin",
                "after_item_update",
                "after_fts_update",
                "after_tombstone_insert",
                "after_fts_delete",
                "before_commit",
            )
        ):
            report, _ = _run_crash_case(
                ws,
                contexts,
                f"pre{index}",
                point,
                existing_result_path=sentinel,
                existing_result_sha=sentinel_sha,
                source_sha=source_sha,
                cleanup=True,
            )
            cases.append(report)
            checks[f"{point}_old_state_verified"] = bool(
                report["passed"]
                and report["expected_generation"] == GENERATION_A
                and report["expected_d17_health"] == "healthy"
                and report["expected_d18_health"] == "healthy"
                and report["marker_ok"]
                and report["commit_returned"] is False
                and report["wal_present"]
                and report["main_file_unchanged"]
                and report["source_unchanged"]
                and report["existing_result_unchanged"]
                and report["duplicate_tombstones"] == 0
                and report["deleted_recall_leaks"] == 0
                and report["index_row_drift_rows"] == 0
                and report["cleanup_ok"]
            )
        checks["all_precommit_states_old"] = len(cases) == 6 and all(
            report["passed"] for report in cases
        )
        checks["source_and_existing_preserved"] = (
            _hash_regular(ws.source_path) == source_sha
            and _hash_regular(sentinel) == sentinel_sha
            and _baseline_hashes(contexts) == baseline_hashes
        )
        checks["cases_recycled"] = not any(
            (ws.work_root / CASES_DIR_NAME).iterdir()
            if os.path.lexists(ws.work_root / CASES_DIR_NAME)
            else []
        )
        return {"passed": all(checks.values()), "checks": checks, "cases": cases}
    finally:
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_after_commit() -> dict[str, Any]:
    ws, contexts = create_crash_workspace()
    try:
        source_sha = _hash_regular(ws.source_path)
        baseline_hashes = _baseline_hashes(contexts)
        sentinel, sentinel_sha = _write_existing_sentinel(ws)
        report, _ = _run_crash_case(
            ws,
            contexts,
            "commit",
            "after_commit",
            existing_result_path=sentinel,
            existing_result_sha=sentinel_sha,
            source_sha=source_sha,
            cleanup=True,
        )
        checks = {
            "after_commit_new_state_verified": bool(
                report["passed"]
                and report["expected_generation"] == GENERATION_B
                and report["marker_ok"]
                and report["commit_returned"] is True
                and report["wal_present"]
                and report["wal_uncheckpointed_commit"] is True
                and report["main_file_unchanged"]
                and report["expected_d17_health"] == "healthy"
                and report["expected_d18_health"] == "healthy"
                and report["opposite_d17_health"] == "inconsistent"
                and report["opposite_d18_health"] == "inconsistent"
                and report["duplicate_tombstones"] == 0
                and report["deleted_recall_leaks"] == 0
                and report["index_row_drift_rows"] == 0
            ),
            "source_and_existing_preserved": (
                _hash_regular(ws.source_path) == source_sha
                and _hash_regular(sentinel) == sentinel_sha
                and _baseline_hashes(contexts) == baseline_hashes
            ),
            "cases_recycled": not any(
                (ws.work_root / CASES_DIR_NAME).iterdir()
                if os.path.lexists(ws.work_root / CASES_DIR_NAME)
                else []
            ),
        }
        return {"passed": all(checks.values()), "checks": checks, "cases": [report]}
    finally:
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_retry_idempotence() -> dict[str, Any]:
    ws, contexts = create_crash_workspace()
    handle: dict[str, Any] | None = None
    try:
        source_sha = _hash_regular(ws.source_path)
        baseline_hashes = _baseline_hashes(contexts)
        sentinel, sentinel_sha = _write_existing_sentinel(ws)
        handle = _create_wal_case(ws, "retry")
        _spawn_crash_child(ws, "retry", "before_commit")
        marker_ok, marker_stage, commit_returned = _read_marker(
            handle, "before_commit"
        )
        snap_a, a17, a18, b17_old, b18_old = _capture_and_validate(
            ws, handle["case_path"], contexts, GENERATION_A, "retry-a"
        )
        old_verified = (
            marker_ok
            and marker_stage == "before_commit"
            and commit_returned is False
            and a17["health"] == "healthy"
            and a18["health"] == "healthy"
            and b17_old["health"] == "inconsistent"
            and b18_old["health"] == "inconsistent"
        )
        # Retry the fixed transaction normally on the same sacrificial case.
        writer = sqlite3.connect(
            str(handle["case_path"]), isolation_level=None, timeout=0.25
        )
        try:
            writer.execute("PRAGMA busy_timeout=250")
            writer.execute("PRAGMA foreign_keys=ON")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            _apply_generation_b_steps(writer)
        finally:
            writer.close()
        wal_after_retry = _hash_regular(Path(str(handle["case_path"]) + "-wal"))
        snap_b1, b17_1, b18_1, a17_1, a18_1 = _capture_and_validate(
            ws, handle["case_path"], contexts, GENERATION_B, "retry-b1"
        )
        snap_b2, b17_2, b18_2, a17_2, a18_2 = _capture_and_validate(
            ws, handle["case_path"], contexts, GENERATION_B, "retry-b2"
        )
        new_verified = (
            b17_1["health"] == "healthy"
            and b18_1["health"] == "healthy"
            and b17_2["health"] == "healthy"
            and b18_2["health"] == "healthy"
            and a17_1["health"] == "inconsistent"
            and a18_1["health"] == "inconsistent"
            and a17_2["health"] == "inconsistent"
            and a18_2["health"] == "inconsistent"
        )
        idempotent = (
            b17_1["baseline"]["digest"] == b17_2["baseline"]["digest"]
            and b18_1["database"]["observed_index_digest"]
            == b18_2["database"]["observed_index_digest"]
            and b18_1["database"]["observed_query_digest"]
            == b18_2["database"]["observed_query_digest"]
            and snap_b1.report["snapshot"]["sha256"]
            == snap_b2.report["snapshot"]["sha256"]
            and snap_b1.report["snapshot"]["content_digest"]
            == snap_b2.report["snapshot"]["content_digest"]
            and _hash_regular(handle["case_path"]) == handle["main_sha"]
            and _hash_regular(Path(str(handle["case_path"]) + "-wal"))
            == wal_after_retry
        )
        # Reopen the immutable old snapshot once more for repeatable verification.
        a17_repeat, a18_repeat = _validate_snapshot(
            ws, snap_a.path, contexts, GENERATION_A, "repeat"
        )
        old_repeatable = (
            a17_repeat["health"] == "healthy"
            and a18_repeat["health"] == "healthy"
            and a18_repeat["database"]["observed_query_digest"]
            == a18["database"]["observed_query_digest"]
        )
        cleanup_ok = _cleanup_case(handle)
        handle = None
        checks = {
            "precommit_old_state_verified": old_verified,
            "retry_commits_new_state": new_verified,
            "reopen_idempotent": idempotent,
            "old_snapshot_repeatable": old_repeatable,
            "cleanup_ok": cleanup_ok,
            "source_and_existing_preserved": (
                _hash_regular(ws.source_path) == source_sha
                and _hash_regular(sentinel) == sentinel_sha
                and _baseline_hashes(contexts) == baseline_hashes
            ),
            "cases_recycled": not any(
                (ws.work_root / CASES_DIR_NAME).iterdir()
                if os.path.lexists(ws.work_root / CASES_DIR_NAME)
                else []
            ),
        }
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        if handle is not None:
            _cleanup_case(handle)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _run_raw_child(
    ws: lc.Workspace,
    case_id: str,
    crash_point: str,
) -> subprocess.CompletedProcess[bytes]:
    env = _child_environment(ws, case_id, crash_point)
    cmd = [sys.executable, "-B", "-W", "error", str(Path(__file__).resolve())]
    return subprocess.run(
        cmd,
        env=env,
        cwd=str(ws.root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=CHILD_TIMEOUT_SECONDS,
        check=False,
    )


def _scenario_split_and_safety() -> dict[str, Any]:
    ws, contexts = create_crash_workspace()
    handle: dict[str, Any] | None = None
    alias_dir: Path | None = None
    alias_identity: tuple[int, int] | None = None
    try:
        source_sha = _hash_regular(ws.source_path)
        baseline_hashes = _baseline_hashes(contexts)
        sentinel, sentinel_sha = _write_existing_sentinel(ws)
        # Non-atomic split counterexample committed normally.
        handle = _create_wal_case(ws, "split")
        writer = sqlite3.connect(
            str(handle["case_path"]), isolation_level=None, timeout=0.25
        )
        try:
            writer.execute("PRAGMA busy_timeout=250")
            writer.execute("PRAGMA foreign_keys=ON")
            writer.execute("PRAGMA wal_autocheckpoint=0")
            _apply_split_nonatomic(writer)
        finally:
            writer.close()
        snap, a17, a18, b17, b18 = _capture_and_validate(
            ws, handle["case_path"], contexts, GENERATION_A, "split-a"
        )
        split_detected = (
            a17["health"] == "inconsistent"
            and a18["health"] == "inconsistent"
            and b17["health"] == "inconsistent"
            and b18["health"] == "inconsistent"
            and b18["database"]["deleted_recall_leak_count"] > 0
        )
        b_index_drift = bool(
            (b18["database"]["extra_index_rows"] or 0)
            + (b18["database"]["stale_index_rows"] or 0)
            + (b18["database"]["missing_index_rows"] or 0)
            + (b18["database"]["duplicate_index_rows"] or 0)
            > 0
        )
        split_detected = split_detected and b_index_drift
        # D17/D18 must still reject direct WAL source (snapshot boundary preserved).
        wal_rejected = False
        try:
            direct17 = d17.diagnose_logical_database(
                ws,
                handle["case_path"],
                baseline_path=contexts[GENERATION_B]["baseline_path"],
                trusted_digest=contexts[GENERATION_B]["baseline_digest"],
                trusted_watermark=contexts[GENERATION_B]["baseline_watermark"],
            )
            direct18 = d18.diagnose_fts_database(
                ws,
                handle["case_path"],
                baseline_path=contexts[GENERATION_B]["baseline_path"],
                trusted=contexts[GENERATION_B]["fts_trusted"],
            )
            d17.validate_logical_report(direct17)
            d18.validate_fts_report(direct18)
            wal_rejected = (
                direct17["health"] == "rejected"
                and "unsupported_sidecar" in [f["code"] for f in direct17["faults"]]
                and direct18["health"] == "rejected"
                and [f["code"] for f in direct18["faults"]] == ["unsupported_sidecar"]
            )
        except Exception:  # noqa: BLE001
            wal_rejected = False
        cleanup_ok = _cleanup_case(handle)
        handle = None
        # Direct child safety rejections: invalid point/root, case symlink.
        invalid_point = _run_raw_child(ws, "missing", "not-a-point")
        invalid_root_env = _child_environment(ws, "missing", "before_commit")
        invalid_root_env[CHILD_ENV_ROOT] = str(ws.work_root)
        invalid_root = subprocess.run(
            [sys.executable, "-B", "-W", "error", str(Path(__file__).resolve())],
            env=invalid_root_env,
            cwd=str(ws.root),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=CHILD_TIMEOUT_SECONDS,
            check=False,
        )
        cases = _ensure_cases_root(ws)
        alias_dir = cases / "case-alias"
        os.mkdir(alias_dir, 0o700)
        alias_st = os.lstat(alias_dir)
        alias_identity = (alias_st.st_dev, alias_st.st_ino)
        os.symlink(ws.source_path, alias_dir / "synthetic.sqlite3")
        alias_result = _run_raw_child(ws, "alias", "before_commit")
        alias_marker_absent = not os.path.lexists(alias_dir / MARKER_NAME)
        os.unlink(alias_dir / "synthetic.sqlite3")
        os.rmdir(alias_dir)
        cd.fsync_dir(cases)
        alias_cleanup = True
        alias_dir = None
        alias_identity = None
        _prune_cases_root(ws)
        child_safety = (
            invalid_point.returncode != CHILD_EXIT_CODE
            and invalid_point.returncode != 0
            and not invalid_point.stdout
            and not invalid_point.stderr
            and invalid_root.returncode != CHILD_EXIT_CODE
            and invalid_root.returncode != 0
            and not invalid_root.stdout
            and not invalid_root.stderr
            and alias_result.returncode != CHILD_EXIT_CODE
            and alias_result.returncode != 0
            and not alias_result.stdout
            and not alias_result.stderr
            and alias_marker_absent
            and alias_cleanup
            and 0 < CHILD_TIMEOUT_SECONDS <= 5.0
        )
        checks = {
            "non_atomic_split_detected": split_detected,
            "direct_wal_rejected_by_d17_d18": wal_rejected,
            "child_fixed_entry_rejections": child_safety,
            "source_and_existing_preserved": (
                _hash_regular(ws.source_path) == source_sha
                and _hash_regular(sentinel) == sentinel_sha
                and _baseline_hashes(contexts) == baseline_hashes
            ),
            "cases_recycled": cleanup_ok
            and not any(
                (ws.work_root / CASES_DIR_NAME).iterdir()
                if os.path.lexists(ws.work_root / CASES_DIR_NAME)
                else []
            ),
        }
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        if handle is not None:
            _cleanup_case(handle)
        if alias_dir is not None and alias_identity is not None:
            _cleanup_case_dir(alias_dir, alias_identity)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


CHECKPOINT_HANDLE_KEYS = frozenset(
    {
        "ws",
        "case_id",
        "case_dir",
        "dir_identity",
        "case_path",
        "main_identity",
        "sidecar_identities",
        "keeper",
        "cold",
        "main_sha",
        "wal_sha",
        "checkpoint_binding",
    }
)
CHECKPOINT_BINDING_KEYS = frozenset(
    {
        "keeper",
        "ws",
        "case_path",
        "dir_identity",
        "main_identity",
        "sidecar_identities",
        "token",
    }
)
CHECKPOINT_SIDECAR_NAMES = frozenset(
    {"synthetic.sqlite3-wal", "synthetic.sqlite3-shm"}
)


def _is_identity_pair(value: Any) -> bool:
    return (
        type(value) is tuple
        and len(value) == 2
        and all(type(part) is int and part >= 0 for part in value)
    )


def _guard_checkpoint_dir_chain(path: Path) -> None:
    """工作区及其全部父级目录必须是真实无链接目录。"""
    try:
        current = Path(os.path.abspath(path))
    except (TypeError, ValueError):
        raise CrashSafetyError("checkpoint directory unsafe") from None
    while True:
        try:
            st = os.lstat(current)
        except OSError:
            raise CrashSafetyError("checkpoint directory unavailable") from None
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise CrashSafetyError("checkpoint directory symlink unsafe")
        if Path(os.path.realpath(current)) != current:
            raise CrashSafetyError("checkpoint directory chain symlink unsafe")
        if current.parent == current:
            break
        current = current.parent


def _guard_checkpoint_handle(
    handle: Any,
) -> tuple[dict[str, Any], Path, Path, sqlite3.Connection]:
    """只接受本轮 _create_wal_case 绑定且未被替换的 handle。"""
    if type(handle) is not dict:
        raise CrashValidationError("checkpoint requires bound case handle")
    if set(handle) != CHECKPOINT_HANDLE_KEYS:
        raise CrashSafetyError("checkpoint handle fields invalid")
    ws = handle["ws"]
    if not isinstance(ws, lc.Workspace):
        raise CrashSafetyError("checkpoint workspace invalid")
    if handle["cold"] is not False:
        raise CrashSafetyError("checkpoint handle not warm case")
    case_id = handle["case_id"]
    if type(case_id) is not str or not CASE_ID_RE.fullmatch(case_id):
        raise CrashSafetyError("checkpoint case id invalid")
    root = ws.root
    if not isinstance(root, Path) or not root.is_absolute():
        raise CrashSafetyError("checkpoint workspace path invalid")
    _guard_checkpoint_dir_chain(root)
    try:
        opened = lc.Workspace.open(root)
    except Exception:
        raise CrashSafetyError("checkpoint workspace invalid") from None
    if (
        opened.root != root
        or opened.workspace_id != ws.workspace_id
        or opened.nonce != ws.nonce
        or root.name == ""
        or not root.name.startswith(lc.WORKSPACE_PREFIX)
    ):
        raise CrashSafetyError("checkpoint workspace identity mismatch")
    work_root = ws.work_root
    cases_dir = work_root / CASES_DIR_NAME
    expected_case_dir = cases_dir / f"case-{case_id}"
    expected_case_path = expected_case_dir / "synthetic.sqlite3"
    if (
        handle["case_dir"] != expected_case_dir
        or handle["case_path"] != expected_case_path
        or handle["case_path"] == ws.source_path
        or expected_case_dir.parent != cases_dir
        or cases_dir.parent != work_root
    ):
        raise CrashSafetyError("checkpoint case path mismatch")
    dir_identity = handle["dir_identity"]
    main_identity = handle["main_identity"]
    if not _is_identity_pair(dir_identity) or not _is_identity_pair(main_identity):
        raise CrashSafetyError("checkpoint identity invalid")
    sidecar_identities = handle["sidecar_identities"]
    if (
        type(sidecar_identities) is not dict
        or set(sidecar_identities) != CHECKPOINT_SIDECAR_NAMES
        or not all(_is_identity_pair(v) for v in sidecar_identities.values())
    ):
        raise CrashSafetyError("checkpoint sidecar identities invalid")
    for label, directory in (
        ("work", work_root),
        ("cases", cases_dir),
        ("case", expected_case_dir),
    ):
        _guard_checkpoint_dir_chain(directory)
        try:
            dst = os.lstat(directory)
        except OSError:
            raise CrashSafetyError(f"checkpoint {label} directory unavailable") from None
        if stat.S_ISLNK(dst.st_mode) or not stat.S_ISDIR(dst.st_mode):
            raise CrashSafetyError(f"checkpoint {label} directory unsafe")
        if Path(os.path.realpath(directory)) != directory:
            raise CrashSafetyError(f"checkpoint {label} directory symlink")
        if label == "case" and (dst.st_dev, dst.st_ino) != dir_identity:
            raise CrashSafetyError("checkpoint case directory identity mismatch")
    case_path = expected_case_path
    try:
        main_st = os.lstat(case_path)
    except OSError:
        raise CrashSafetyError("checkpoint case unavailable") from None
    if (
        stat.S_ISLNK(main_st.st_mode)
        or not stat.S_ISREG(main_st.st_mode)
        or main_st.st_nlink != 1
        or (main_st.st_dev, main_st.st_ino) != main_identity
        or Path(os.path.realpath(case_path)) != case_path
    ):
        raise CrashSafetyError("checkpoint case identity or alias unsafe")
    if os.path.lexists(Path(str(case_path) + "-journal")):
        raise CrashSafetyError("checkpoint case journal unsafe")
    wal = Path(str(case_path) + "-wal")
    shm = Path(str(case_path) + "-shm")
    for sidecar, expected_name in ((wal, "synthetic.sqlite3-wal"), (shm, "synthetic.sqlite3-shm")):
        try:
            side_st = os.lstat(sidecar)
        except OSError:
            raise CrashSafetyError("checkpoint WAL sidecar unavailable") from None
        if (
            stat.S_ISLNK(side_st.st_mode)
            or not stat.S_ISREG(side_st.st_mode)
            or side_st.st_nlink != 1
            or (side_st.st_dev, side_st.st_ino)
            != sidecar_identities[expected_name]
            or Path(os.path.realpath(sidecar)) != sidecar
        ):
            raise CrashSafetyError("checkpoint WAL sidecar identity or alias unsafe")
    binding = handle["checkpoint_binding"]
    if (
        type(binding) is not dict
        or set(binding) != CHECKPOINT_BINDING_KEYS
        or binding.get("ws") is not ws
        or binding.get("case_path") != case_path
        or binding.get("dir_identity") != dir_identity
        or binding.get("main_identity") != main_identity
        or binding.get("sidecar_identities") != sidecar_identities
        or type(binding.get("token")) is not object
        or _CHECKPOINT_HANDLE_REGISTRY.get(binding.get("token")) is not handle
    ):
        raise CrashSafetyError("checkpoint binding mismatch")
    keeper = handle["keeper"]
    if not isinstance(keeper, sqlite3.Connection):
        raise CrashSafetyError("checkpoint keeper invalid")
    if binding.get("keeper") is not keeper:
        raise CrashSafetyError("checkpoint keeper replaced")
    try:
        if keeper.in_transaction:
            raise CrashSafetyError("checkpoint keeper in transaction")
        database_rows = keeper.execute("PRAGMA database_list").fetchall()
        main_files = [
            row[2]
            for row in database_rows
            if type(row) is tuple
            and len(row) == 3
            and row[1] == "main"
        ]
        if (
            len(main_files) != 1
            or type(main_files[0]) is not str
            or not main_files[0]
            or Path(os.path.abspath(main_files[0])) != case_path
        ):
            raise CrashSafetyError("checkpoint keeper not bound to case")
        mode = keeper.execute("PRAGMA journal_mode").fetchone()
        if (
            type(mode) is not tuple
            or len(mode) != 1
            or str(mode[0]).lower() != "wal"
        ):
            raise CrashSafetyError("checkpoint keeper not WAL mode")
        meta_rows = keeper.execute(
            "SELECT key,value FROM maint_meta ORDER BY key"
        ).fetchall()
        meta = {str(row[0]): row[1] for row in meta_rows}
        if (
            len(meta_rows) != 3
            or set(meta) != {"format", "workspace_id", "nonce"}
            or meta.get("format") != mt.MODEL_FORMAT
            or meta.get("workspace_id") != ws.workspace_id
            or meta.get("nonce") != ws.nonce
        ):
            raise CrashSafetyError("checkpoint keeper authority mismatch")
    except CrashSafetyError:
        raise
    except (sqlite3.Error, TypeError, ValueError, OSError):
        raise CrashSafetyError("checkpoint keeper invalid") from None
    try:
        with open(case_path, "rb") as file_handle:
            header = file_handle.read(100)
    except OSError:
        raise CrashSafetyError("checkpoint case header unavailable") from None
    if (
        len(header) < 100
        or header[: len(h.SQLITE_MAGIC)] != h.SQLITE_MAGIC
        or header[18] != 2
        or header[19] != 2
    ):
        raise CrashSafetyError("checkpoint case not WAL database")
    return handle, wal, shm, keeper


def _validate_checkpoint_row(row: Any) -> tuple[int, int, int]:
    """拒绝畸形帧；成功 TRUNCATE 必须严格返回 0/0/0。"""
    if (
        type(row) is not tuple
        or len(row) != 3
        or not all(type(value) is int for value in row)
    ):
        raise CrashSafetyError("checkpoint result malformed")
    busy, log_frames, checkpointed = row
    if busy == 0:
        if log_frames != 0 or checkpointed != 0:
            raise CrashSafetyError("checkpoint success frames invalid")
    elif busy == 1:
        if log_frames <= 0 or checkpointed < 0 or checkpointed > log_frames:
            raise CrashSafetyError("checkpoint busy frames invalid")
    else:
        raise CrashSafetyError("checkpoint result invalid")
    return busy, log_frames, checkpointed


def _checkpoint_truncate_attempt(
    handle: dict[str, Any],
    *,
    timeout: float = CHECKPOINT_BUSY_TIMEOUT_SECONDS,
    max_seconds: float = CHECKPOINT_MAX_SECONDS,
    fault_hook: Any | None = None,
) -> dict[str, Any]:
    """在已绑定 keeper 上真实执行 TRUNCATE checkpoint。

    timeout 控制 SQLite busy_timeout（等锁上限）；max_seconds 只是 SQLite 调用
    返回后的耗时验收阈值，不会中断同步执行的 SQLite 调用。
    """
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(float(timeout))
        or timeout <= 0
        or timeout > CHECKPOINT_MAX_SECONDS
    ):
        raise CrashValidationError("invalid checkpoint timeout")
    if (
        not isinstance(max_seconds, (int, float))
        or isinstance(max_seconds, bool)
        or not math.isfinite(float(max_seconds))
        or max_seconds <= 0
        or max_seconds > CHECKPOINT_MAX_SECONDS * 2
        or timeout > max_seconds
    ):
        raise CrashValidationError("invalid checkpoint max time")
    if type(handle) is not dict:
        raise CrashValidationError("checkpoint requires bound case handle")
    _guard_checkpoint_handle(handle)
    keeper = handle["keeper"]
    if fault_hook is not None:
        fault_hook("before_checkpoint")
    # fault_hook 返回后、执行 checkpoint 前再次完整复核 handle/身份/keeper。
    _, wal, shm, keeper_after = _guard_checkpoint_handle(handle)
    if keeper_after is not keeper or handle.get("keeper") is not keeper:
        raise CrashSafetyError("checkpoint keeper changed after hook")
    try:
        if keeper_after.in_transaction:
            raise CrashSafetyError("checkpoint keeper in transaction")
        wal_size_before = int(os.lstat(wal).st_size)
        shm_st = os.lstat(shm)
        if (
            stat.S_ISLNK(shm_st.st_mode)
            or not stat.S_ISREG(shm_st.st_mode)
            or shm_st.st_nlink != 1
        ):
            raise CrashSafetyError("checkpoint SHM unsafe")
        main_sha_before = _hash_regular(handle["case_path"])
    except CrashSafetyError:
        raise
    except (OSError, ValueError, TypeError):
        raise CrashSafetyError("checkpoint WAL state unavailable") from None
    try:
        keeper_after.execute(
            f"PRAGMA busy_timeout={max(1, int(round(float(timeout) * 1000)))}"
        )
    except sqlite3.Error:
        raise CrashSafetyError("checkpoint connection failed") from None
    started = time.monotonic()
    try:
        row = keeper_after.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
    except sqlite3.Error:
        raise CrashSafetyError("checkpoint execution failed") from None
    except OSError:
        raise CrashSafetyError("checkpoint I/O failed") from None
    elapsed = time.monotonic() - started
    if elapsed > float(max_seconds):
        raise CrashSafetyError("checkpoint elapsed exceeded acceptance threshold")
    busy, log_frames, checkpointed = _validate_checkpoint_row(row)
    if fault_hook is not None:
        fault_hook("after_checkpoint")
    wal_exists = os.path.lexists(wal)
    wal_size_after = 0
    if wal_exists:
        try:
            wal_st = os.lstat(wal)
        except OSError:
            raise CrashSafetyError("checkpoint WAL unavailable") from None
        if (
            stat.S_ISLNK(wal_st.st_mode)
            or not stat.S_ISREG(wal_st.st_mode)
            or wal_st.st_nlink != 1
        ):
            raise CrashSafetyError("checkpoint WAL alias unsafe")
        wal_size_after = int(wal_st.st_size)
    if busy == 0:
        if wal_exists and wal_size_after != 0:
            raise CrashSafetyError("checkpoint success WAL not truncated")
    else:
        if not wal_exists or wal_size_after <= 0:
            raise CrashSafetyError("checkpoint busy WAL state invalid")
    try:
        main_st_after = os.lstat(handle["case_path"])
    except OSError:
        raise CrashSafetyError("checkpoint case unavailable") from None
    if (
        stat.S_ISLNK(main_st_after.st_mode)
        or not stat.S_ISREG(main_st_after.st_mode)
        or main_st_after.st_nlink != 1
        or (main_st_after.st_dev, main_st_after.st_ino)
        != handle["main_identity"]
    ):
        raise CrashSafetyError("checkpoint case identity changed")
    main_sha_after = _hash_regular(handle["case_path"])
    return {
        "busy": busy,
        "log": log_frames,
        "checkpointed": checkpointed,
        "elapsed_ms": round(elapsed * 1000.0, 3),
        "wal_present": bool(wal_exists),
        "wal_size_before": wal_size_before,
        "wal_size": wal_size_after,
        "main_unchanged": main_sha_after == main_sha_before,
        "main_sha": main_sha_after,
    }


def _scenario_cold_reopen() -> dict[str, Any]:
    ws, contexts = create_crash_workspace()
    handles: list[dict[str, Any]] = []
    writers: list[sqlite3.Connection] = []
    try:
        source_sha = _hash_regular(ws.source_path)
        baseline_hashes = _baseline_hashes(contexts)
        sentinel, sentinel_sha = _write_existing_sentinel(ws)
        checks: dict[str, bool] = {}
        cases: list[dict[str, Any]] = []

        # ---- Cold pre-COMMIT: last connection dies via os._exit; no keeper ----
        pre = _create_cold_wal_copy(ws, "coldpre")
        handles.append(pre)
        _spawn_crash_child(ws, "coldpre", "before_commit", cold=True)
        pre_check = _cold_pre_reopen_check(pre, "before_commit")
        pre_marker_ok = bool(
            pre_check["marker_ok"]
            and pre_check["marker_stage"] == "before_commit"
            and pre_check["commit_returned"] is False
            and pre_check["main_unchanged"]
            and pre_check["wal_present"]
            and pre_check["shm_present"]
        )
        snap_pre1, pre17, pre18, pre_opp17, pre_opp18 = (
            _capture_cold_validate(
                ws, pre["case_path"], contexts, GENERATION_A, "coldpre-e1"
            )
        )
        snap_pre2, pre17_2, pre18_2, pre_opp17_2, pre_opp18_2 = (
            _capture_cold_validate(
                ws, pre["case_path"], contexts, GENERATION_A, "coldpre-e2"
            )
        )
        pre_reopen_ok = bool(
            pre17["health"] == "healthy"
            and pre18["health"] == "healthy"
            and pre_opp17["health"] == "inconsistent"
            and pre_opp18["health"] == "inconsistent"
            and pre17_2["health"] == "healthy"
            and pre18_2["health"] == "healthy"
            and snap_pre1.report["snapshot"]["content_digest"]
            == snap_pre2.report["snapshot"]["content_digest"]
            and snap_pre1.report["snapshot"]["sha256"]
            == snap_pre2.report["snapshot"]["sha256"]
            and pre18["database"]["observed_query_digest"]
            == pre18_2["database"]["observed_query_digest"]
            and _hash_regular(pre["case_path"]) == pre_check["main_sha"]
            and _hash_regular(Path(str(pre["case_path"]) + "-wal"))
            == pre_check["wal_sha"]
        )
        # Rollback verified old A; retry actual write B on same sacrificial copy.
        writer = sqlite3.connect(
            str(pre["case_path"]), isolation_level=None, timeout=0.25
        )
        writers.append(writer)
        writer.execute("PRAGMA busy_timeout=250")
        writer.execute("PRAGMA foreign_keys=ON")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("PRAGMA synchronous=FULL")
        _apply_generation_b_steps(writer)
        _refresh_case_sidecar_identities(pre)
        snap_pre_b1, pre_b17, pre_b18, pre_b_opp17, pre_b_opp18 = (
            _capture_cold_validate(
                ws, pre["case_path"], contexts, GENERATION_B, "coldpre-b1"
            )
        )
        snap_pre_b2, pre_b17_2, pre_b18_2, _, _ = (
            _capture_cold_validate(
                ws, pre["case_path"], contexts, GENERATION_B, "coldpre-b2"
            )
        )
        pre_retry_ok = bool(
            pre_b17["health"] == "healthy"
            and pre_b18["health"] == "healthy"
            and pre_b_opp17["health"] == "inconsistent"
            and pre_b_opp18["health"] == "inconsistent"
            and pre_b17_2["health"] == "healthy"
            and pre_b18_2["health"] == "healthy"
            and snap_pre_b1.report["snapshot"]["content_digest"]
            == snap_pre_b2.report["snapshot"]["content_digest"]
            and snap_pre_b1.report["snapshot"]["sha256"]
            == snap_pre_b2.report["snapshot"]["sha256"]
            and pre_b18["database"]["observed_query_digest"]
            == pre_b18_2["database"]["observed_query_digest"]
            and pre_b18["database"]["deleted_recall_leak_count"] == 0
        )
        writer.close()
        writers.remove(writer)
        _refresh_case_sidecar_identities(pre)
        pre_cleanup = _cleanup_case(pre)
        if pre_cleanup:
            handles.remove(pre)
        pre_case_report = _build_case_report(
            handle=pre,
            crash_point="before_commit",
            marker_ok=pre_check["marker_ok"],
            marker_stage=pre_check["marker_stage"],
            commit_returned=pre_check["commit_returned"],
            wal_present=pre_check["wal_present"],
            wal_uncheckpointed_commit=False,
            main_file_unchanged=pre_check["main_unchanged"],
            source_unchanged=_hash_regular(ws.source_path) == source_sha,
            existing_result_unchanged=_hash_regular(sentinel)
            == sentinel_sha,
            expected17=pre17,
            expected18=pre18,
            opposite17=pre_opp17,
            opposite18=pre_opp18,
            duplicate_tombstones=_count_duplicate_tombstones(snap_pre1.path),
            cleanup_ok=pre_cleanup,
            snapshot_captured=True,
        )
        cases.append(pre_case_report)
        checks["cold_precommit_marker_main_wal_pre_reopen"] = pre_marker_ok
        checks["cold_precommit_read_idempotent_and_old_a"] = pre_reopen_ok
        checks["cold_precommit_retry_after_rollback_commits_b"] = pre_retry_ok
        checks["cold_precommit_case_cleanup"] = pre_cleanup

        # ---- Cold post-COMMIT: last connection dies via os._exit; no keeper ----
        post = _create_cold_wal_copy(ws, "coldpost")
        handles.append(post)
        _spawn_crash_child(ws, "coldpost", "after_commit", cold=True)
        post_check = _cold_pre_reopen_check(post, "after_commit")
        post_marker_ok = bool(
            post_check["marker_ok"]
            and post_check["marker_stage"] == "after_commit"
            and post_check["commit_returned"] is True
            and post_check["main_unchanged"]
            and post_check["wal_present"]
            and post_check["wal_size"] > 0
            and post_check["shm_present"]
        )
        snap_post1, post17, post18, post_opp17, post_opp18 = (
            _capture_cold_validate(
                ws, post["case_path"], contexts, GENERATION_B, "coldpost-e1"
            )
        )
        snap_post2, post17_2, post18_2, _, _ = (
            _capture_cold_validate(
                ws, post["case_path"], contexts, GENERATION_B, "coldpost-e2"
            )
        )
        post_reopen_ok = bool(
            post17["health"] == "healthy"
            and post18["health"] == "healthy"
            and post_opp17["health"] == "inconsistent"
            and post_opp18["health"] == "inconsistent"
            and post17_2["health"] == "healthy"
            and post18_2["health"] == "healthy"
            and snap_post1.report["snapshot"]["content_digest"]
            == snap_post2.report["snapshot"]["content_digest"]
            and snap_post1.report["snapshot"]["sha256"]
            == snap_post2.report["snapshot"]["sha256"]
            and post18["database"]["observed_query_digest"]
            == post18_2["database"]["observed_query_digest"]
            and post18["database"]["deleted_recall_leak_count"] == 0
            and _hash_regular(post["case_path"]) == post_check["main_sha"]
            and _hash_regular(Path(str(post["case_path"]) + "-wal"))
            == post_check["wal_sha"]
        )
        # Read/reopen idempotence is NOT write replay: duplicate write must fail
        # safely and rollback without changing committed B.
        replay_writer = sqlite3.connect(
            str(post["case_path"]), isolation_level=None, timeout=0.25
        )
        writers.append(replay_writer)
        replay_writer.execute("PRAGMA busy_timeout=250")
        replay_writer.execute("PRAGMA foreign_keys=ON")
        replay_writer.execute("PRAGMA wal_autocheckpoint=0")
        repeat_write_rejected = False
        try:
            _apply_generation_b_steps(replay_writer)
        except CrashSafetyError:
            repeat_write_rejected = True
        finally:
            try:
                if replay_writer.in_transaction:
                    replay_writer.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        _refresh_case_sidecar_identities(post)
        snap_post_replay, post_r17, post_r18, post_ropp17, post_ropp18 = (
            _capture_cold_validate(
                ws, post["case_path"], contexts, GENERATION_B, "coldpost-b1"
            )
        )
        post_replay_ok = bool(
            repeat_write_rejected
            and post_r17["health"] == "healthy"
            and post_r18["health"] == "healthy"
            and post_ropp17["health"] == "inconsistent"
            and post_ropp18["health"] == "inconsistent"
            and snap_post_replay.report["snapshot"]["content_digest"]
            == snap_post1.report["snapshot"]["content_digest"]
            and post_r18["database"]["observed_query_digest"]
            == post18["database"]["observed_query_digest"]
            and post_r18["database"]["deleted_recall_leak_count"] == 0
        )
        replay_writer.close()
        writers.remove(replay_writer)
        _refresh_case_sidecar_identities(post)
        post_cleanup = _cleanup_case(post)
        if post_cleanup:
            handles.remove(post)
        post_case_report = _build_case_report(
            handle=post,
            crash_point="after_commit",
            marker_ok=post_check["marker_ok"],
            marker_stage=post_check["marker_stage"],
            commit_returned=post_check["commit_returned"],
            wal_present=post_check["wal_present"],
            wal_uncheckpointed_commit=bool(
                post_check["marker_ok"]
                and post_check["commit_returned"]
                and post_check["wal_present"]
                and post_check["main_unchanged"]
            ),
            main_file_unchanged=post_check["main_unchanged"],
            source_unchanged=_hash_regular(ws.source_path) == source_sha,
            existing_result_unchanged=_hash_regular(sentinel)
            == sentinel_sha,
            expected17=post17,
            expected18=post18,
            opposite17=post_opp17,
            opposite18=post_opp18,
            duplicate_tombstones=_count_duplicate_tombstones(snap_post1.path),
            cleanup_ok=post_cleanup,
            snapshot_captured=True,
        )
        cases.append(post_case_report)
        checks["cold_after_commit_marker_main_wal_pre_reopen"] = (
            post_marker_ok
        )
        checks["cold_after_commit_read_idempotent_and_new_b"] = post_reopen_ok
        checks["cold_after_commit_repeat_write_rejected_not_read_replay"] = (
            post_replay_ok
        )
        checks["cold_after_commit_case_cleanup"] = post_cleanup
        checks["source_baseline_existing_preserved"] = bool(
            _hash_regular(ws.source_path) == source_sha
            and _hash_regular(sentinel) == sentinel_sha
            and _baseline_hashes(contexts) == baseline_hashes
        )
        checks["cases_recycled"] = not any(
            (ws.work_root / CASES_DIR_NAME).iterdir()
            if os.path.lexists(ws.work_root / CASES_DIR_NAME)
            else []
        )
        return {
            "passed": all(checks.values()),
            "checks": checks,
            "cases": cases,
        }
    finally:
        for writer in writers:
            try:
                if writer.in_transaction:
                    writer.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            try:
                writer.close()
            except sqlite3.Error:
                pass
        for handle in handles:
            _cleanup_case(handle)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_reader_blocks_checkpoint_recovery() -> dict[str, Any]:
    ws, contexts = create_crash_workspace()
    handle: dict[str, Any] | None = None
    old_reader: sqlite3.Connection | None = None
    new_reader: sqlite3.Connection | None = None
    reopened: sqlite3.Connection | None = None
    lock_conn: sqlite3.Connection | None = None
    try:
        source_sha = _hash_regular(ws.source_path)
        baseline_hashes = _baseline_hashes(contexts)
        sentinel, sentinel_sha = _write_existing_sentinel(ws)
        handle = _create_wal_case(ws, "walblock")
        case_path: Path = handle["case_path"]
        scope0 = mt.SCOPES[0]
        scope1 = mt.SCOPES[1]
        # Fix an old reader snapshot of generation A before B is committed.
        old_reader = cd.connect_readonly(
            case_path, timeout=d16.SQLITE_TIMEOUT_SECONDS
        )
        old_reader.execute("BEGIN")
        old_pre_active = old_reader.execute(
            "SELECT COUNT(*) FROM items WHERE state='active'"
        ).fetchone()[0]
        old_pre_deleted = old_reader.execute(
            "SELECT COUNT(*) FROM items WHERE state='deleted'"
        ).fetchone()[0]
        old_pre_deletions = old_reader.execute(
            "SELECT COUNT(*) FROM deletions"
        ).fetchone()[0]
        old_pre_fts = old_reader.execute(
            "SELECT COUNT(*) FROM items_fts"
        ).fetchone()[0]
        old_pre_item7 = old_reader.execute(
            "SELECT state FROM items WHERE owner_id=? AND character_id=? AND item_id=7",
            (scope0[0], scope0[1]),
        ).fetchone()
        old_pre_item1 = old_reader.execute(
            "SELECT version, search_text FROM items WHERE owner_id=? AND character_id=? AND item_id=1",
            (scope0[0], scope0[1]),
        ).fetchone()
        old_pre_deleted_match = old_reader.execute(
            "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
            "AND items_fts MATCH ?",
            (scope0[0], scope0[1], "scope0 AND activeitem7"),
        ).fetchone()[0]
        old_pre_revised_match = old_reader.execute(
            "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
            "AND items_fts MATCH ?",
            (scope0[0], scope0[1], "revisedtoken"),
        ).fetchone()[0]
        old_pre_ok = bool(
            old_pre_active == 72
            and old_pre_deleted == 0
            and old_pre_deletions == 0
            and old_pre_fts == 72
            and old_pre_item7 == ("active",)
            and old_pre_item1 is not None
            and old_pre_item1[0] == 1
            and old_pre_deleted_match == 1
            and old_pre_revised_match == 0
        )
        # Existing child after_commit writes/commits B and os._exit; keeper and
        # old reader stay alive, so WAL contains committed B frames.
        _spawn_crash_child(ws, "walblock", "after_commit")
        marker_ok, marker_stage, commit_returned = _read_marker(
            handle, "after_commit"
        )
        old_post_active = old_reader.execute(
            "SELECT COUNT(*) FROM items WHERE state='active'"
        ).fetchone()[0]
        old_post_deleted = old_reader.execute(
            "SELECT COUNT(*) FROM items WHERE state='deleted'"
        ).fetchone()[0]
        old_post_deletions = old_reader.execute(
            "SELECT COUNT(*) FROM deletions"
        ).fetchone()[0]
        old_post_item7 = old_reader.execute(
            "SELECT state FROM items WHERE owner_id=? AND character_id=? AND item_id=7",
            (scope0[0], scope0[1]),
        ).fetchone()
        old_post_deleted_match = old_reader.execute(
            "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
            "AND items_fts MATCH ?",
            (scope0[0], scope0[1], "scope0 AND activeitem7"),
        ).fetchone()[0]
        old_reader_still_a = bool(
            old_post_active == 72
            and old_post_deleted == 0
            and old_post_deletions == 0
            and old_post_item7 == ("active",)
            and old_post_deleted_match == 1
        )
        new_reader = cd.connect_readonly(
            case_path, timeout=d16.SQLITE_TIMEOUT_SECONDS
        )
        new_active = new_reader.execute(
            "SELECT COUNT(*) FROM items WHERE state='active'"
        ).fetchone()[0]
        new_deleted = new_reader.execute(
            "SELECT COUNT(*) FROM items WHERE state='deleted'"
        ).fetchone()[0]
        new_deletions = new_reader.execute(
            "SELECT COUNT(*) FROM deletions"
        ).fetchone()[0]
        new_fts = new_reader.execute(
            "SELECT COUNT(*) FROM items_fts"
        ).fetchone()[0]
        new_item7 = new_reader.execute(
            "SELECT state FROM items WHERE owner_id=? AND character_id=? AND item_id=7",
            (scope0[0], scope0[1]),
        ).fetchone()
        new_item1 = new_reader.execute(
            "SELECT version, search_text FROM items WHERE owner_id=? AND character_id=? AND item_id=1",
            (scope0[0], scope0[1]),
        ).fetchone()
        new_deleted_match = new_reader.execute(
            "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
            "AND items_fts MATCH ?",
            (scope0[0], scope0[1], "scope0 AND activeitem7"),
        ).fetchone()[0]
        new_revised_match = new_reader.execute(
            "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
            "AND items_fts MATCH ?",
            (scope0[0], scope0[1], "revisedtoken"),
        ).fetchone()[0]
        old_a_and_new_b = bool(
            old_pre_ok
            and marker_ok
            and marker_stage == "after_commit"
            and commit_returned is True
            and old_reader_still_a
            and new_active == 66
            and new_deleted == 6
            and new_deletions == 6
            and new_fts == 66
            and new_item7 == ("deleted",)
            and new_item1 is not None
            and new_item1[0] == 2
            and new_deleted_match == 0
            and new_revised_match == 1
        )
        # Controlled interruption during checkpoint attempt must close its
        # connection, leave old/new readers and WAL intact, and be retryable.
        def interrupt_checkpoint(stage: str) -> None:
            if stage == "before_checkpoint":
                raise KeyboardInterrupt()

        interruption_ok = False
        try:
            _checkpoint_truncate_attempt(
                handle, fault_hook=interrupt_checkpoint
            )
        except KeyboardInterrupt:
            interruption_ok = True
        old_after_interrupt = old_reader.execute(
            "SELECT COUNT(*) FROM items WHERE state='active'"
        ).fetchone()[0]
        new_after_interrupt = new_reader.execute(
            "SELECT COUNT(*) FROM items WHERE state='active'"
        ).fetchone()[0]
        try:
            wal_size_interrupted = int(os.lstat(Path(str(case_path) + "-wal")).st_size)
        except OSError:
            wal_size_interrupted = 0
        interrupted_cleanup = bool(
            interruption_ok
            and old_after_interrupt == 72
            and new_after_interrupt == 66
            and wal_size_interrupted > 0
        )
        # Real bounded TRUNCATE checkpoint attempt while old reader still open.
        blocked = _checkpoint_truncate_attempt(
            handle,
            timeout=CHECKPOINT_BUSY_TIMEOUT_SECONDS,
            max_seconds=CHECKPOINT_MAX_SECONDS,
        )
        old_after_blocked = old_reader.execute(
            "SELECT COUNT(*) FROM items WHERE state='active'"
        ).fetchone()[0]
        new_after_blocked = new_reader.execute(
            "SELECT COUNT(*) FROM items WHERE state='active'"
        ).fetchone()[0]
        blocked_ok = bool(
            blocked["busy"] == 1
            and blocked["log"] > 0
            and 0 <= blocked["checkpointed"] < blocked["log"]
            and blocked["wal_present"] is True
            and blocked["wal_size_before"] > 0
            and blocked["wal_size"] == blocked["wal_size_before"]
            and blocked["main_unchanged"] is True
            and blocked["elapsed_ms"]
            <= CHECKPOINT_MAX_SECONDS * 1000.0
            and old_after_blocked == 72
            and new_after_blocked == 66
        )
        # Release old reader, retry TRUNCATE; WAL must actually truncate.
        old_reader.execute("ROLLBACK")
        old_reader.close()
        old_reader = None
        retried = _checkpoint_truncate_attempt(
            handle,
            timeout=CHECKPOINT_BUSY_TIMEOUT_SECONDS,
            max_seconds=CHECKPOINT_MAX_SECONDS,
        )
        retry_ok = bool(
            retried["busy"] == 0
            and retried["log"] == 0
            and retried["checkpointed"] == 0
            and retried["elapsed_ms"] <= CHECKPOINT_MAX_SECONDS * 1000.0
            and (
                retried["wal_present"] is False
                or retried["wal_size"] == 0
            )
        )
        # D16 snapshot + D17/D18 independent B healthy/A inconsistent + MATCH.
        snap_b, b17, b18, opp17, opp18 = _capture_and_validate(
            ws, case_path, contexts, GENERATION_B, "walblock-b"
        )
        duplicate_tombstones = _count_duplicate_tombstones(snap_b.path)
        validation_ok = bool(
            snap_b.report["health"] == "healthy"
            and b17["health"] == "healthy"
            and b18["health"] == "healthy"
            and opp17["health"] == "inconsistent"
            and opp18["health"] == "inconsistent"
            and b18["database"]["query_error_count"] == 0
            and b18["database"]["query_mismatch_count"] == 0
            and b18["database"]["deleted_recall_leak_count"] == 0
            and b18["database"]["observed_query_count"]
            == b18["database"]["expected_query_count"]
            and b18["database"]["observed_index_rows"] == 66
            and duplicate_tombstones == 0
        )
        # Close all connections (including keeper), then reopen and verify B,
        # real MATCH/deletion results and absence of residual locks.
        new_reader.close()
        new_reader = None
        keeper = handle.get("keeper")
        if keeper is not None:
            keeper.close()
            handle["keeper"] = None
        reopened = cd.connect_readonly(
            case_path, timeout=d16.SQLITE_TIMEOUT_SECONDS
        )
        re_active = reopened.execute(
            "SELECT COUNT(*) FROM items WHERE state='active'"
        ).fetchone()[0]
        re_deleted = reopened.execute(
            "SELECT COUNT(*) FROM items WHERE state='deleted'"
        ).fetchone()[0]
        re_deletions = reopened.execute(
            "SELECT COUNT(*) FROM deletions"
        ).fetchone()[0]
        re_fts = reopened.execute(
            "SELECT COUNT(*) FROM items_fts"
        ).fetchone()[0]
        re_item7 = reopened.execute(
            "SELECT state FROM items WHERE owner_id=? AND character_id=? AND item_id=7",
            (scope0[0], scope0[1]),
        ).fetchone()
        re_deleted_match = reopened.execute(
            "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
            "AND items_fts MATCH ?",
            (scope0[0], scope0[1], "scope0 AND activeitem7"),
        ).fetchone()[0]
        re_revised_match = reopened.execute(
            "SELECT COUNT(*) FROM items_fts WHERE owner_id=? AND character_id=? "
            "AND items_fts MATCH ?",
            (scope0[0], scope0[1], "revisedtoken"),
        ).fetchone()[0]
        # Also prove no residual write lock with a fresh connection.
        lock_conn = sqlite3.connect(
            str(case_path), isolation_level=None, timeout=0.25
        )
        lock_conn.execute("PRAGMA busy_timeout=250")
        lock_conn.execute("BEGIN IMMEDIATE")
        lock_conn.execute("ROLLBACK")
        lock_conn.close()
        lock_conn = None
        reopened_ok = bool(
            re_active == 66
            and re_deleted == 6
            and re_deletions == 6
            and re_fts == 66
            and re_item7 == ("deleted",)
            and re_deleted_match == 0
            and re_revised_match == 1
            and _hash_regular(case_path) == retried["main_sha"]
        )
        reopened.close()
        reopened = None
        _refresh_case_sidecar_identities(handle)
        cleanup_ok = _cleanup_case(handle)
        if cleanup_ok:
            handle = None
        checks = {
            "old_reader_fixed_a_new_reader_b": old_a_and_new_b,
            "interrupted_checkpoint_cleanup_and_retryable": interrupted_cleanup,
            "checkpoint_truncate_blocked_busy_with_wal_intact": blocked_ok,
            "checkpoint_truncate_succeeds_after_release": retry_ok,
            "d16_d17_d18_validate_b_without_loss_or_deleted_recall": validation_ok,
            "closed_reopen_confirms_b_match_and_deletion": reopened_ok,
            "no_residual_lock": bool(lock_conn is None),
            "cleanup_ok": cleanup_ok,
            "source_baseline_existing_preserved": bool(
                _hash_regular(ws.source_path) == source_sha
                and _hash_regular(sentinel) == sentinel_sha
                and _baseline_hashes(contexts) == baseline_hashes
            ),
            "cases_recycled": not any(
                (ws.work_root / CASES_DIR_NAME).iterdir()
                if os.path.lexists(ws.work_root / CASES_DIR_NAME)
                else []
            ),
        }
        summary = {
            "blocked_busy": int(blocked["busy"]),
            "blocked_log_frames": int(blocked["log"]),
            "blocked_checkpointed_frames": int(blocked["checkpointed"]),
            "blocked_wal_bytes": int(blocked["wal_size"]),
            "blocked_elapsed_ms": float(blocked["elapsed_ms"]),
            "blocked_elapsed_acceptance_ok": bool(
                blocked["elapsed_ms"] <= CHECKPOINT_MAX_SECONDS * 1000.0
            ),
            "retry_busy": int(retried["busy"]),
            "retry_log_frames": int(retried["log"]),
            "retry_checkpointed_frames": int(retried["checkpointed"]),
            "retry_wal_bytes": int(retried["wal_size"]),
            "retry_elapsed_ms": float(retried["elapsed_ms"]),
            "retry_elapsed_acceptance_ok": bool(
                retried["elapsed_ms"] <= CHECKPOINT_MAX_SECONDS * 1000.0
            ),
            "duplicate_tombstones": int(duplicate_tombstones),
            "observed_index_rows": int(b18["database"]["observed_index_rows"]),
            "deleted_recall_leaks": int(b18["database"]["deleted_recall_leak_count"]),
        }
        return {
            "passed": all(checks.values()),
            "checks": checks,
            "checkpoint": summary,
        }
    finally:
        for conn in (old_reader, new_reader, reopened, lock_conn):
            if conn is not None:
                try:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
        if handle is not None:
            _cleanup_case(handle)
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _failure_report(exc: BaseException) -> dict[str, Any]:
    return {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "status": "failed",
        "scenarios": {
            name: {"passed": False, "error_type": type(exc).__name__}
            for name in SCENARIO_NAMES
        },
        "error_type": type(exc).__name__,
        "limits": ["failed_run_is_not_a_crash_atomicity_pass"],
    }


def run_wal_crash_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    for name, func in (
        ("crash_precommit_old_state", _scenario_precommit),
        ("crash_after_commit_new_state", _scenario_after_commit),
        ("retry_reopen_idempotence", _scenario_retry_idempotence),
        ("non_atomic_split_and_safety", _scenario_split_and_safety),
        ("cold_reopen_and_write_replay_boundary", _scenario_cold_reopen),
        ("reader_blocks_checkpoint_recovery", _scenario_reader_blocks_checkpoint_recovery),
    ):
        try:
            scenarios[name] = func()
        except Exception as exc:  # noqa: BLE001 - sanitized scenario failure
            scenarios[name] = {"passed": False, "error_type": type(exc).__name__}
    cleanup = {
        "workspace_removed": not os.path.lexists(lc.RUNTIME_DIR)
        or all(
            not entry.name.startswith(lc.WORKSPACE_PREFIX)
            for entry in lc.RUNTIME_DIR.iterdir()
        ),
        "cleanup_scope": "current_drill_workspaces_only",
    }
    status = (
        "ok"
        if all(
            scenarios.get(name, {}).get("passed") is True
            for name in SCENARIO_NAMES
        )
        and cleanup["workspace_removed"]
        else "failed"
    )
    return {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "status": status,
        "scenarios": scenarios,
        "redaction_policy": REDACTION_POLICY,
        "cleanup": cleanup,
        "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "limits": [
            "synthetic_d07_wal_model_only",
            "os_exit_process_crash_not_power_loss_or_kernel_crash",
            "child_runs_fixed_entry_on_owned_sacrificial_wal_copy_only",
            "reports_never_include_raw_rows_ids_paths_sql_or_errors",
        ],
    }


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_wal_crash_drill.py",
        prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
    )


class CliUsageError(Exception):
    """CLI 参数错误（不输出/不回显原始参数）。"""


class _SanitizedArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise CliUsageError("invalid arguments")


def build_parser() -> argparse.ArgumentParser:
    parser = _SanitizedArgumentParser(
        allow_abbrev=False,
        description=(
            "D19 WAL 事务崩溃原子性演练：固定子进程在自建牺牲副本的事务中间点/"
            "COMMIT 前后 os._exit，D16 快照+D17/D18 校验 A/B；无外部路径/命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D19 WAL 崩溃原子性 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D19 专项单元测试"
    )
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON（默认输出不变）"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    if os.environ.get(CHILD_ENV_FLAG) == "1":
        _child_main_from_env(list(sys.argv[1:] if argv is None else argv))
        return CHILD_ERROR_EXIT_CODE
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
                "test_wal_crash_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_wal_crash_drill()
    except Exception as exc:  # noqa: BLE001 - sanitized failure JSON
        report = _failure_report(exc)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
