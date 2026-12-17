#!/usr/bin/env python3
"""D24 幂等受理与 Outbox/Inbox 跨库交接的真实进程崩溃/冷恢复演练。

复用 D22/D23 合成小表、事务与故障点：受控子进程在固定故障点写到达标记后
os._exit，父进程在子进程运行期间不持有任何数据库连接；退出后先核对标记，
再仅通过本轮签发且锚定的 store handle 对同一发送/接收库执行受控热日志恢复
并重开，不重建库或用正常关闭伪装。仅本地合成流程，不是断电/生产 exactly-once。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import signal
import sqlite3
import stat
import subprocess
import sys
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
import outbox_inbox_drill as d23  # noqa: E402

REPORT_FORMAT = "u-aetheria.crash-idempotency-report-v1"
REPORT_VERSION = 1
SCENARIO_NAMES = (
    "sender_crash_atomicity_and_response_recovery",
    "receiver_crash_receipt_loss_and_reconcile",
    "crash_boundary_safety_and_cleanup",
)
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"

CHILD_ENV_FLAG = "AETHERIA_D24_CRASH_CHILD"
CHILD_ENV_ROOT = "AETHERIA_D24_WORKSPACE_ROOT"
CHILD_ENV_CASE = "AETHERIA_D24_CASE_ID"
CHILD_ENV_STAGE = "AETHERIA_D24_CRASH_STAGE"
CHILD_ALLOWED_ENV = {
    CHILD_ENV_FLAG,
    CHILD_ENV_ROOT,
    CHILD_ENV_CASE,
    CHILD_ENV_STAGE,
    "PYTHONDONTWRITEBYTECODE",
    "PYTHONNOUSERSITE",
    "LC_CTYPE",
    "__CF_USER_TEXT_ENCODING",
}
CHILD_EXIT_CODE = 73
CHILD_ERROR_EXIT_CODE = 64
CHILD_TIMEOUT_SECONDS = 5.0
CHILD_KILL_WAIT_SECONDS = 2.0
CASE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
MARKER_PREFIX = "crash-marker-"
MARKER_SUFFIX = ".txt"
MARKER_MAX_BYTES = 128
STORE_NAME = "d24"
STORE_ROLES = ("sender", "receiver")

CRASH_KEY = "demo-001"
CRASH_REQUEST_ID = "req-demo"
CRASH_RESOURCE_ID = "note-024"
CRASH_KEY_NEW = "demo-002"
CRASH_KEY_ALLOWED = "demo-003"
CRASH_PAYLOAD = {
    "resource_id": CRASH_RESOURCE_ID,
    "expected_version": 0,
    "kind": "note",
    "title": "Synthetic Crash",
    "tags": ["a"],
}

SENDER_PRECOMMIT_POINTS = (
    "after_begin",
    "after_resource_write",
    "after_operation_write",
    "after_ledger_write",
    "after_outbox_write",
    "before_commit",
)
SENDER_WRITE_POINTS = SENDER_PRECOMMIT_POINTS + ("after_commit",)
RECEIVER_PRECOMMIT_POINTS = (
    "receiver_after_begin",
    "receiver_after_inbox",
    "receiver_after_effect",
    "receiver_before_commit",
)
DELIVERY_POINTS = (
    "after_sender_unknown",
) + RECEIVER_PRECOMMIT_POINTS + (
    "after_receiver_commit",
)
COMPLETE_POINT = "after_completion"
CRASH_STAGES = SENDER_WRITE_POINTS + DELIVERY_POINTS + (COMPLETE_POINT,)

SENDER_SNAPSHOT_KEYS = (
    "resources",
    "ledger",
    "operations",
    "outbox",
    "resource_version",
    "resource_active",
    "operation_status",
    "outbox_status",
    "receipt_present",
    "receipt_valid",
    "identity_ok",
)
RECEIVER_SNAPSHOT_KEYS = (
    "inbox",
    "effects",
    "evidence_status_applied",
    "effect_id_match",
    "effect_value_match",
)
SNAPSHOT_KEYS = {"sender": SENDER_SNAPSHOT_KEYS, "receiver": RECEIVER_SNAPSHOT_KEYS}

SCENARIO_CHECKS = {
    "sender_crash_atomicity_and_response_recovery": (
        "precommit_markers_and_crash_exit_proven",
        "precommit_rollback_all_tables_each_stage",
        "precommit_retry_same_key_creates_once",
        "after_commit_marker_and_reopen_state",
        "after_commit_same_key_recovers_original_operation",
        "after_commit_delivery_once_and_duplicate_no_effect",
        "source_anchors_existing_result_protected",
        "cleanup_ok",
    ),
    "receiver_crash_receipt_loss_and_reconcile": (
        "claim_crash_unknown_rows_without_receiver_effect",
        "claim_unknown_no_auto_replay_or_new_key",
        "receiver_precommit_markers_and_rollback_each_stage",
        "receiver_precommit_unknown_no_auto_replay_or_new_key",
        "receipt_lost_child_marker_and_committed_evidence",
        "receipt_lost_reconcile_completes_exactly_once",
        "post_completion_reopen_duplicate_reconcile_no_effect",
        "source_anchors_existing_result_protected",
        "cleanup_ok",
    ),
    "crash_boundary_safety_and_cleanup": (
        "invalid_child_root_env_argv_stage_rejected",
        "marker_and_sidecar_links_rejected",
        "handle_mismatch_and_sidecar_rejected",
        "timeout_reaped_without_marker_or_state_change",
        "live_parent_connection_blocks_spawn",
        "source_anchors_and_local_sentinels_protected",
        "cleanup_only_owned_workspace_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "sender_crash_atomicity_and_response_recovery": (
        "precommit_stages_verified",
        "precommit_zero_rows_stages",
        "precommit_retry_once_stages",
        "after_commit_resources",
        "after_commit_operations",
        "after_commit_ledger",
        "after_commit_outbox",
        "after_commit_replays_original",
        "after_commit_delivered_effects",
        "after_commit_duplicate_effects",
    ),
    "receiver_crash_receipt_loss_and_reconcile": (
        "claim_unknown_stages",
        "receiver_precommit_stages",
        "receiver_precommit_zero_rows_stages",
        "receipt_lost_receiver_effects",
        "receipt_lost_reconciled",
        "receipt_lost_effects_after_reconcile",
        "post_completion_effects",
        "post_completion_duplicate_reconciles",
    ),
    "crash_boundary_safety_and_cleanup": (
        "bad_child_invocations_rejected",
        "marker_link_rejections",
        "journal_link_rejections",
        "sidecar_rejections",
        "handle_mismatch_rejections",
        "timeout_reaped",
        "parent_connection_guard_rejections",
        "local_sentinels_intact",
    ),
}
FIXED_LIMITS = [
    "synthetic_anchored_workspace_and_fixed_d24_stores_only",
    "controlled_os_exit_child_no_external_paths_or_arbitrary_commands",
    "parent_has_no_live_db_connections_during_child_execution",
    "process_crash_not_power_loss_or_production_exactly_once",
]

FIXED_ENVELOPE_CACHE: dict[str, Any] | None = None


class CrashDrillError(Exception):
    """D24 公共脱敏错误基类。"""


class CrashValidationError(CrashDrillError):
    pass


class CrashSafetyError(CrashDrillError):
    pass


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _crash_context() -> dict[str, Any]:
    return d22.make_context("owner-alpha", "principal-alpha", "character-alpha")


def _fixed_envelope() -> dict[str, Any]:
    global FIXED_ENVELOPE_CACHE
    if FIXED_ENVELOPE_CACHE is not None:
        return dict(FIXED_ENVELOPE_CACHE)
    key_digest = d22._validate_key(CRASH_KEY)
    _normalized, _canonical_bytes, payload_hash, payload_json = d22._normalize_payload(
        "create_resource", CRASH_PAYLOAD
    )
    scope = d22.operation_scope_for("character-alpha")
    op_id = d23._expected_operation_id(
        "owner-alpha", "principal-alpha", scope, key_digest
    )
    event_id = d23._expected_event_id(op_id, payload_hash)
    envelope = {
        "event_id": event_id,
        "operation_id": op_id,
        "owner_id": "owner-alpha",
        "character_id": "character-alpha",
        "operation_scope": scope,
        "resource_id": CRASH_RESOURCE_ID,
        "event_type": "resource.created",
        "payload_hash": payload_hash,
        "payload_json": payload_json,
    }
    FIXED_ENVELOPE_CACHE = dict(envelope)
    return dict(envelope)


def _fixed_identity() -> dict[str, Any]:
    env = _fixed_envelope()
    return {
        "key_digest": d22._validate_key(CRASH_KEY),
        "payload_hash": env["payload_hash"],
        "payload_json": env["payload_json"],
        "operation_id": env["operation_id"],
        "event_id": env["event_id"],
        "effect_id": d23._receiver_effect_id(env),
        "scope": env["operation_scope"],
        "owner": env["owner_id"],
        "principal": "principal-alpha",
        "character": env["character_id"],
        "resource_id": env["resource_id"],
        "event_type": env["event_type"],
    }


def _marker_bytes(stage: str, case_id: str) -> bytes:
    return f"stage={stage}\ncase={case_id}\n".encode("ascii")


def _marker_path(
    ws: lc.Workspace, case_id: str, *, must_not_exist: bool = True
) -> Path:
    if type(ws) is not lc.Workspace:
        raise CrashValidationError("workspace required")
    if type(case_id) is not str or not CASE_ID_RE.fullmatch(case_id):
        raise CrashValidationError("case id invalid")
    d22.workspace_ok(ws)
    try:
        work_st = os.lstat(ws.work_root)
    except OSError:
        raise CrashSafetyError("workspace work directory unavailable") from None
    if (
        stat.S_ISLNK(work_st.st_mode)
        or not stat.S_ISDIR(work_st.st_mode)
        or Path(os.path.realpath(ws.work_root)) != ws.work_root
    ):
        raise CrashSafetyError("workspace work directory unsafe")
    target = ws.work_root / f"{MARKER_PREFIX}{case_id}{MARKER_SUFFIX}"
    if target.parent != ws.work_root:
        raise CrashSafetyError("marker path unsafe")
    if must_not_exist:
        return cd.guard_direct_child_target(
            ws.root,
            ws.work_root,
            target,
            CrashSafetyError,
            sidecar_suffixes=(),
        )
    if os.path.lexists(target):
        try:
            st = os.lstat(target)
        except OSError:
            raise CrashSafetyError("marker unavailable") from None
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or st.st_size > MARKER_MAX_BYTES
        ):
            raise CrashSafetyError("marker alias unsafe")
    return target


def _read_marker(ws: lc.Workspace, case_id: str, stage: str) -> bool:
    if stage not in CRASH_STAGES:
        return False
    try:
        marker = _marker_path(ws, case_id, must_not_exist=False)
        if not os.path.lexists(marker):
            return False
        st = os.lstat(marker)
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or st.st_size > MARKER_MAX_BYTES
        ):
            return False
        data = marker.read_bytes()
        return data == _marker_bytes(stage, case_id)
    except (CrashDrillError, OSError):
        return False


def _remove_owned_marker(
    ws: lc.Workspace, case_id: str, stage: str
) -> bool:
    try:
        marker = _marker_path(ws, case_id, must_not_exist=False)
    except CrashDrillError:
        return False
    if not os.path.lexists(marker):
        return True
    try:
        st = os.lstat(marker)
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or st.st_size > MARKER_MAX_BYTES
            or marker.read_bytes() != _marker_bytes(stage, case_id)
        ):
            return False
        os.unlink(marker)
        cd.fsync_dir(ws.work_root)
        return True
    except (CrashDrillError, OSError):
        return False


def _assert_no_parent_connections(
    ws: lc.Workspace, handles: tuple[dict[str, Any], ...]
) -> None:
    tokens = {
        handle.get("token")
        for handle in handles
        if type(handle) is dict and "token" in handle
    }
    for entry in d22._CONNECTION_REGISTRY.values():
        if (
            isinstance(entry, tuple)
            and len(entry) == 3
            and (entry[0] in tokens or entry[1].parent == ws.work_root)
        ):
            raise CrashSafetyError("parent has a live database connection")


def _child_adopt_store(ws: lc.Workspace, role: str) -> dict[str, Any]:
    if role not in STORE_ROLES:
        raise CrashValidationError("store role invalid")
    d22.workspace_ok(ws)
    try:
        work_st = os.lstat(ws.work_root)
    except OSError:
        raise CrashSafetyError("workspace work directory unavailable") from None
    if (
        stat.S_ISLNK(work_st.st_mode)
        or not stat.S_ISDIR(work_st.st_mode)
        or Path(os.path.realpath(ws.work_root)) != ws.work_root
    ):
        raise CrashSafetyError("workspace work directory unsafe")
    path = ws.work_root / f"{role}-{STORE_NAME}.sqlite3"
    try:
        st = os.lstat(path)
    except OSError:
        raise CrashSafetyError("anchored store missing") from None
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
        or Path(os.path.realpath(path)) != path
    ):
        raise CrashSafetyError("anchored store identity unsafe")
    for suffix in cd.SIDECAR_SUFFIXES:
        if os.path.lexists(str(path) + suffix):
            raise CrashSafetyError("anchored store sidecar present")
    handle = {
        "ws": ws,
        "name": STORE_NAME,
        "role": role,
        "path": path,
        "dir_identity": (work_st.st_dev, work_st.st_ino),
        "main_identity": (st.st_dev, st.st_ino),
        "token": object(),
    }
    d22._STORE_REGISTRY[handle["token"]] = handle
    conn = None
    try:
        conn = d22.open_connection(handle)
    except Exception:
        d22._STORE_REGISTRY.pop(handle["token"], None)
        raise CrashSafetyError("anchored store authority mismatch") from None
    finally:
        if conn is not None:
            d22.close_connection(conn)
    return handle


def _child_mark_and_exit(ws: lc.Workspace, case_id: str, stage: str) -> None:
    try:
        marker = _marker_path(ws, case_id, must_not_exist=True)
        data = _marker_bytes(stage, case_id)
        fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)
        cd.fsync_dir(ws.work_root)
    except BaseException:
        os._exit(CHILD_ERROR_EXIT_CODE)
    os._exit(CHILD_EXIT_CODE)


def _child_main_from_env(argv: list[str]) -> None:
    if argv:
        os._exit(CHILD_ERROR_EXIT_CODE)
    try:
        if os.environ.get(CHILD_ENV_FLAG) != "1":
            os._exit(CHILD_ERROR_EXIT_CODE)
        if any(key not in CHILD_ALLOWED_ENV for key in os.environ):
            os._exit(CHILD_ERROR_EXIT_CODE)
        root_value = os.environ.get(CHILD_ENV_ROOT, "")
        case_id = os.environ.get(CHILD_ENV_CASE, "")
        stage = os.environ.get(CHILD_ENV_STAGE, "")
        if (
            not root_value
            or "\x00" in root_value
            or len(root_value) > 4096
            or not CASE_ID_RE.fullmatch(case_id)
            or stage not in CRASH_STAGES
        ):
            os._exit(CHILD_ERROR_EXIT_CODE)
        root_path = Path(os.path.abspath(root_value))
        if root_path != Path(root_value) or root_path.name.find(lc.WORKSPACE_PREFIX) != 0:
            os._exit(CHILD_ERROR_EXIT_CODE)
        ws = lc.Workspace.open(root_path)
        d22.workspace_ok(ws)
        sender = _child_adopt_store(ws, "sender")
        receiver = _child_adopt_store(ws, "receiver")
        if stage in SENDER_WRITE_POINTS:
            sender_conn = d22.open_connection(sender)

            def hook_sender(at: str) -> None:
                if at == stage:
                    _child_mark_and_exit(ws, case_id, stage)

            result = d22.accept_write(
                sender,
                sender_conn,
                _crash_context(),
                idempotency_key=CRASH_KEY,
                request_id=CRASH_REQUEST_ID,
                operation="create_resource",
                payload=CRASH_PAYLOAD,
                fault_hook=hook_sender,
            )
            if not (result.get("ok") and result.get("created")):
                os._exit(CHILD_ERROR_EXIT_CODE)
            os._exit(CHILD_ERROR_EXIT_CODE)
        sender_conn = d22.open_connection(sender)
        receiver_conn = d22.open_connection(receiver)
        envelope = _fixed_envelope()
        if stage == COMPLETE_POINT:
            result = d23.deliver_event(
                sender,
                sender_conn,
                receiver,
                receiver_conn,
                envelope["event_id"],
            )
            if not (result.get("ok") and result.get("delivered")):
                os._exit(CHILD_ERROR_EXIT_CODE)
            _child_mark_and_exit(ws, case_id, stage)
        def hook_delivery(at: str) -> None:
            if at == stage:
                _child_mark_and_exit(ws, case_id, stage)
        result = d23.deliver_event(
            sender,
            sender_conn,
            receiver,
            receiver_conn,
            envelope["event_id"],
            fault_hook=hook_delivery,
        )
        if not result.get("ok"):
            os._exit(CHILD_ERROR_EXIT_CODE)
        os._exit(CHILD_ERROR_EXIT_CODE)
    except BaseException:
        os._exit(CHILD_ERROR_EXIT_CODE)


def _child_environment(
    ws: lc.Workspace, case_id: str, stage: str
) -> dict[str, str]:
    if type(case_id) is not str or not CASE_ID_RE.fullmatch(case_id):
        raise CrashValidationError("case id invalid")
    if stage not in CRASH_STAGES:
        raise CrashValidationError("crash stage invalid")
    d22.workspace_ok(ws)
    return {
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        CHILD_ENV_FLAG: "1",
        CHILD_ENV_ROOT: str(ws.root),
        CHILD_ENV_CASE: case_id,
        CHILD_ENV_STAGE: stage,
    }


def _validate_timeout(timeout: Any) -> float:
    if (
        type(timeout) not in (int, float)
        or isinstance(timeout, bool)
        or not math.isfinite(float(timeout))
        or timeout <= 0
        or timeout > CHILD_TIMEOUT_SECONDS
    ):
        raise CrashValidationError("crash timeout invalid")
    return float(timeout)


def _kill_and_reap(proc: subprocess.Popen[bytes]) -> bool:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.communicate(timeout=CHILD_KILL_WAIT_SECONDS)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=CHILD_KILL_WAIT_SECONDS)
        except subprocess.TimeoutExpired:
            return False
    return proc.returncode is not None


def _run_child_raw(
    env: dict[str, str],
    argv: list[str] | None = None,
    *,
    cwd: str,
    timeout: float = CHILD_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    timeout = _validate_timeout(timeout)
    cmd = [sys.executable, "-B", "-W", "error", str(Path(__file__).resolve())]
    if argv:
        cmd = cmd + list(argv)
    started = time.monotonic()
    try:
        proc = subprocess.Popen(
            cmd,
            env=env,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except (OSError, ValueError):
        return {
            "timed_out": False,
            "reaped": False,
            "returncode": None,
            "stdout_bytes": 0,
            "stderr_bytes": 0,
            "duration_ms": round((time.monotonic() - started) * 1000.0, 3),
        }
    timed_out = False
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        returncode = proc.returncode
        reaped = returncode is not None
    except subprocess.TimeoutExpired:
        timed_out = True
        reaped = _kill_and_reap(proc)
        returncode = proc.returncode
        try:
            stdout, stderr = proc.communicate(timeout=0.1)
        except subprocess.TimeoutExpired:
            stdout, stderr = b"", b""
    except BaseException:
        _kill_and_reap(proc)
        raise
    return {
        "timed_out": bool(timed_out),
        "reaped": bool(reaped),
        "returncode": returncode,
        "stdout_bytes": len(stdout or b""),
        "stderr_bytes": len(stderr or b""),
        "duration_ms": round((time.monotonic() - started) * 1000.0, 3),
    }


def _run_child_process(
    ws: lc.Workspace,
    case_id: str,
    stage: str,
    *,
    timeout: float = CHILD_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    timeout = _validate_timeout(timeout)
    env = _child_environment(ws, case_id, stage)
    return _run_child_raw(env, cwd=str(ws.root), timeout=timeout)


def _spawn_crash_child(
    ws: lc.Workspace,
    case_id: str,
    stage: str,
    *,
    handles: tuple[dict[str, Any], ...],
    timeout: float = CHILD_TIMEOUT_SECONDS,
) -> None:
    _validate_timeout(timeout)
    if stage not in CRASH_STAGES:
        raise CrashValidationError("crash stage invalid")
    _assert_no_parent_connections(ws, handles)
    result = _run_child_process(ws, case_id, stage, timeout=timeout)
    _assert_no_parent_connections(ws, handles)
    if result["timed_out"]:
        if not result["reaped"]:
            raise CrashSafetyError("crash child timeout reap failed")
        raise CrashSafetyError("crash child timed out")
    if not result["reaped"]:
        raise CrashSafetyError("crash child not reaped")
    if result["stdout_bytes"] or result["stderr_bytes"]:
        raise CrashSafetyError("crash child output unexpected")
    if result["returncode"] != CHILD_EXIT_CODE:
        raise CrashSafetyError("crash child failed before fault point")


def _guard_recovery_handle(handle: Any) -> dict[str, Any]:
    if type(handle) is not dict or set(handle) != d22.HANDLE_KEYS:
        raise CrashValidationError("bound store handle required")
    ws = handle["ws"]
    opened = d22.workspace_ok(ws)
    role = handle["role"]
    if role not in STORE_ROLES or handle["name"] != STORE_NAME:
        raise CrashSafetyError("store handle identity invalid")
    if handle["path"] != ws.work_root / f"{role}-{STORE_NAME}.sqlite3":
        raise CrashSafetyError("store path mismatch")
    token = handle["token"]
    if type(token) is not object or d22._STORE_REGISTRY.get(token) is not handle:
        raise CrashSafetyError("store handle not issued by this run")
    try:
        work_st = os.lstat(ws.work_root)
        main_st = os.lstat(handle["path"])
    except OSError:
        raise CrashSafetyError("store files unavailable") from None
    if (
        stat.S_ISLNK(work_st.st_mode)
        or not stat.S_ISDIR(work_st.st_mode)
        or Path(os.path.realpath(ws.work_root)) != ws.work_root
        or (work_st.st_dev, work_st.st_ino) != handle["dir_identity"]
    ):
        raise CrashSafetyError("workspace work identity unsafe")
    path = handle["path"]
    if (
        stat.S_ISLNK(main_st.st_mode)
        or not stat.S_ISREG(main_st.st_mode)
        or main_st.st_nlink != 1
        or (main_st.st_dev, main_st.st_ino) != handle["main_identity"]
        or Path(os.path.realpath(path)) != path
    ):
        raise CrashSafetyError("synthetic store identity or alias unsafe")
    for suffix in ("-wal", "-shm"):
        if os.path.lexists(str(path) + suffix):
            raise CrashSafetyError("store sidecar unsafe")
    journal = Path(str(path) + "-journal")
    if os.path.lexists(journal):
        try:
            j_st = os.lstat(journal)
        except OSError:
            raise CrashSafetyError("store journal unavailable") from None
        if (
            stat.S_ISLNK(j_st.st_mode)
            or not stat.S_ISREG(j_st.st_mode)
            or j_st.st_nlink != 1
            or journal.parent != path.parent
            or Path(os.path.realpath(journal.parent)) != path.parent
        ):
            raise CrashSafetyError("store journal alias unsafe")
    if opened.nonce != ws.nonce:
        raise CrashSafetyError("workspace identity mismatch")
    return handle


def _recover_reopen_store(handle: dict[str, Any]) -> sqlite3.Connection:
    checked = _guard_recovery_handle(handle)
    path = checked["path"]
    journal = Path(str(path) + "-journal")
    if os.path.lexists(journal):
        try:
            pre_st = os.lstat(journal)
        except OSError:
            raise CrashSafetyError("store journal unavailable") from None
        journal_identity = (pre_st.st_dev, pre_st.st_ino)
        recovery = None
        try:
            recovery = sqlite3.connect(
                path.as_uri() + "?mode=rw",
                uri=True,
                isolation_level=None,
                timeout=0.5,
            )
            recovery.execute("PRAGMA busy_timeout=500")
            recovery.execute("PRAGMA foreign_keys=ON")
            rows = recovery.execute("PRAGMA database_list").fetchall()
            files = [
                row[2]
                for row in rows
                if type(row) is tuple and len(row) == 3 and row[1] == "main"
            ]
            if (
                len(files) != 1
                or type(files[0]) is not str
                or Path(os.path.abspath(files[0])) != path
            ):
                raise CrashSafetyError("recovery connection mismatch")
            recovery.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            recovery.execute("BEGIN IMMEDIATE")
            recovery.execute("ROLLBACK")
        except CrashDrillError:
            raise
        except (sqlite3.Error, TypeError, ValueError, UnicodeError):
            raise CrashSafetyError("store hot journal recovery failed") from None
        finally:
            if recovery is not None:
                try:
                    recovery.close()
                except sqlite3.Error:
                    pass
        if os.path.lexists(journal):
            # SQLite already processed hot journal recovery above. A remaining
            # journal from our crashed small transaction has an inert zero
            # header and was never hot; remove only this verified owned file.
            try:
                st_after = os.lstat(journal)
                header = journal.read_bytes()[:8]
            except OSError:
                raise CrashSafetyError("store journal recovery failed") from None
            if (
                stat.S_ISLNK(st_after.st_mode)
                or not stat.S_ISREG(st_after.st_mode)
                or st_after.st_nlink != 1
                or (st_after.st_dev, st_after.st_ino) != journal_identity
                or len(header) != 8
                or header != b"\x00" * 8
            ):
                raise CrashSafetyError("store journal recovery failed")
            try:
                os.unlink(journal)
                cd.fsync_dir(path.parent)
            except OSError:
                raise CrashSafetyError("store journal recovery failed") from None
    try:
        return d22.open_connection(checked)
    except d22.ContractError:
        raise CrashSafetyError("store reopen rejected") from None


def _close_conns(conns: list[sqlite3.Connection]) -> None:
    while conns:
        d22.close_connection(conns.pop())


def _sender_snapshot(handle: dict[str, Any], conn: sqlite3.Connection) -> dict[str, Any]:
    counts = d22.table_counts(handle, conn)
    envelope = _fixed_envelope()
    ident = _fixed_identity()
    try:
        res_rows = conn.execute(
            "SELECT owner_id,character_id,resource_id,kind,title,tags_json,version,state "
            "FROM synthetic_resources ORDER BY owner_id,character_id,resource_id"
        ).fetchall()
        op_rows = conn.execute(
            "SELECT owner_id,principal_id,character_id,operation_scope,operation_type,"
            "payload_hash,resource_id,status FROM operations ORDER BY operation_id"
        ).fetchall()
        ledger_rows = conn.execute(
            "SELECT owner_id,principal_id,operation_scope,key_digest,payload_hash,"
            "operation_id,resource_id FROM idempotency_ledger ORDER BY operation_id"
        ).fetchall()
        outbox_rows = conn.execute(
            "SELECT event_id,operation_id,owner_id,principal_id,character_id,"
            "operation_scope,resource_id,event_type,payload_hash,payload_json,"
            "status,receipt_json,receipt_digest FROM outbox_events ORDER BY event_id"
        ).fetchall()
    except (sqlite3.Error, TypeError, ValueError, UnicodeError):
        raise CrashSafetyError("sender snapshot query failed") from None
    identity_ok = True
    resource_version = 0
    resource_active = False
    if len(res_rows) == 1 and type(res_rows[0]) is tuple and len(res_rows[0]) == 8:
        row = res_rows[0]
        if (
            row[0] != ident["owner"]
            or row[1] != ident["character"]
            or row[2] != ident["resource_id"]
            or row[3] != CRASH_PAYLOAD["kind"]
            or row[4] != CRASH_PAYLOAD["title"]
            or row[5] != '["a"]'
            or type(row[6]) is not int
            or row[6] < 1
            or type(row[7]) is not str
        ):
            identity_ok = False
        resource_version = row[6] if type(row[6]) is int and row[6] >= 0 else 0
        resource_active = row[7] == "active" if type(row[7]) is str else False
        if resource_version != 1 or not resource_active:
            identity_ok = False
    elif len(res_rows) != 0:
        identity_ok = False
    op_status = "none"
    if len(op_rows) == 1 and type(op_rows[0]) is tuple and len(op_rows[0]) == 8:
        row = op_rows[0]
        if (
            row[0] != ident["owner"]
            or row[1] != ident["principal"]
            or row[2] != ident["character"]
            or row[3] != ident["scope"]
            or row[4] != "create_resource"
            or row[5] != ident["payload_hash"]
            or row[6] != ident["resource_id"]
            or row[7] not in ("accepted", "completed", "unknown")
        ):
            identity_ok = False
        op_status = row[7] if type(row[7]) is str and row[7] in (
            "accepted", "completed", "unknown"
        ) else "invalid"
    elif len(op_rows) != 0:
        identity_ok = False
        op_status = "invalid"
    if len(ledger_rows) == 1 and type(ledger_rows[0]) is tuple and len(ledger_rows[0]) == 7:
        row = ledger_rows[0]
        if (
            row[0] != ident["owner"]
            or row[1] != ident["principal"]
            or row[2] != ident["scope"]
            or row[3] != ident["key_digest"]
            or row[4] != ident["payload_hash"]
            or row[5] != ident["operation_id"]
            or row[6] != ident["resource_id"]
        ):
            identity_ok = False
    elif len(ledger_rows) != 0:
        identity_ok = False
    outbox_status = "none"
    receipt_present = False
    receipt_valid = False
    if len(outbox_rows) == 1 and type(outbox_rows[0]) is tuple and len(outbox_rows[0]) == 13:
        row = outbox_rows[0]
        if (
            row[0] != ident["event_id"]
            or row[1] != ident["operation_id"]
            or row[2] != ident["owner"]
            or row[3] != ident["principal"]
            or row[4] != ident["character"]
            or row[5] != ident["scope"]
            or row[6] != ident["resource_id"]
            or row[7] != ident["event_type"]
            or row[8] != ident["payload_hash"]
            or row[9] != ident["payload_json"]
            or row[10] not in ("pending", "delivered", "unknown")
            or (row[11] is not None and type(row[11]) is not str)
            or (row[12] is not None and type(row[12]) is not str)
        ):
            identity_ok = False
        outbox_status = row[10] if type(row[10]) is str and row[10] in (
            "pending", "delivered", "unknown"
        ) else "invalid"
        receipt_present = row[11] is not None or row[12] is not None
        if receipt_present:
            fake_row = {
                **envelope,
                "receipt_json": row[11],
                "receipt_digest": row[12],
            }
            receipt_valid = d23._stored_receipt_valid(fake_row, envelope)
    elif len(outbox_rows) != 0:
        identity_ok = False
        outbox_status = "invalid"
    if (
        counts["synthetic_resources"] != len(res_rows)
        or counts["operations"] != len(op_rows)
        or counts["idempotency_ledger"] != len(ledger_rows)
        or counts["outbox_events"] != len(outbox_rows)
    ):
        identity_ok = False
    return {
        "resources": counts["synthetic_resources"],
        "ledger": counts["idempotency_ledger"],
        "operations": counts["operations"],
        "outbox": counts["outbox_events"],
        "resource_version": resource_version,
        "resource_active": bool(resource_active),
        "operation_status": op_status,
        "outbox_status": outbox_status,
        "receipt_present": bool(receipt_present),
        "receipt_valid": bool(receipt_valid),
        "identity_ok": bool(identity_ok),
    }


def _receiver_snapshot(handle: dict[str, Any], conn: sqlite3.Connection) -> dict[str, Any]:
    counts = d22.table_counts(handle, conn)
    ident = _fixed_identity()
    try:
        inbox_rows = conn.execute(
            "SELECT event_id,operation_id,owner_id,character_id,operation_scope,"
            "resource_id,event_type,payload_hash,payload_json,effect_id,status,"
            "received_at FROM inbox_events ORDER BY event_id"
        ).fetchall()
        effect_rows = conn.execute(
            "SELECT effect_id,event_id,operation_id,owner_id,character_id,"
            "operation_scope,resource_id,payload_hash,effect_value_json "
            "FROM receiver_effects ORDER BY event_id"
        ).fetchall()
    except (sqlite3.Error, TypeError, ValueError, UnicodeError):
        raise CrashSafetyError("receiver snapshot query failed") from None
    status_ok = True
    id_match = True
    value_match = True
    if len(inbox_rows) == 1 and type(inbox_rows[0]) is tuple and len(inbox_rows[0]) == 12:
        row = inbox_rows[0]
        if (
            row[0] != ident["event_id"]
            or row[1] != ident["operation_id"]
            or row[2] != ident["owner"]
            or row[3] != ident["character"]
            or row[4] != ident["scope"]
            or row[5] != ident["resource_id"]
            or row[6] != ident["event_type"]
            or row[7] != ident["payload_hash"]
            or row[8] != ident["payload_json"]
            or row[9] != ident["effect_id"]
            or row[10] != "applied"
            or not isinstance(row[11], str)
        ):
            status_ok = False
        if row[9] != ident["effect_id"]:
            id_match = False
        if row[8] != ident["payload_json"]:
            value_match = False
    elif len(inbox_rows) != 0:
        status_ok = id_match = value_match = False
    if len(effect_rows) == 1 and type(effect_rows[0]) is tuple and len(effect_rows[0]) == 9:
        row = effect_rows[0]
        if (
            row[0] != ident["effect_id"]
            or row[1] != ident["event_id"]
            or row[2] != ident["operation_id"]
            or row[3] != ident["owner"]
            or row[4] != ident["character"]
            or row[5] != ident["scope"]
            or row[6] != ident["resource_id"]
            or row[7] != ident["payload_hash"]
            or row[8] != ident["payload_json"]
        ):
            id_match = value_match = False
    elif len(effect_rows) != 0:
        id_match = value_match = False
    if (
        counts["inbox_events"] != len(inbox_rows)
        or counts["receiver_effects"] != len(effect_rows)
        or len(inbox_rows) != len(effect_rows)
    ):
        status_ok = id_match = value_match = False
    return {
        "inbox": counts["inbox_events"],
        "effects": counts["receiver_effects"],
        "evidence_status_applied": bool(status_ok),
        "effect_id_match": bool(id_match),
        "effect_value_match": bool(value_match),
    }


def _expected_snapshot(stage: str) -> tuple[dict[str, Any], dict[str, Any]]:
    if stage not in CRASH_STAGES:
        raise CrashValidationError("crash stage invalid")
    sender = {
        "resources": 0,
        "ledger": 0,
        "operations": 0,
        "outbox": 0,
        "resource_version": 0,
        "resource_active": False,
        "operation_status": "none",
        "outbox_status": "none",
        "receipt_present": False,
        "receipt_valid": False,
        "identity_ok": True,
    }
    receiver = {
        "inbox": 0,
        "effects": 0,
        "evidence_status_applied": True,
        "effect_id_match": True,
        "effect_value_match": True,
    }
    if stage in SENDER_PRECOMMIT_POINTS:
        return sender, receiver
    sender.update(
        resources=1,
        ledger=1,
        operations=1,
        outbox=1,
        resource_version=1,
        resource_active=True,
    )
    if stage == "after_commit":
        sender.update(operation_status="accepted", outbox_status="pending")
        return sender, receiver
    sender.update(operation_status="unknown", outbox_status="unknown")
    if stage == "after_sender_unknown" or stage in RECEIVER_PRECOMMIT_POINTS:
        return sender, receiver
    receiver.update(inbox=1, effects=1)
    if stage == "after_receiver_commit":
        return sender, receiver
    if stage == COMPLETE_POINT:
        sender.update(
            operation_status="completed",
            outbox_status="delivered",
            receipt_present=True,
            receipt_valid=True,
        )
        return sender, receiver
    raise CrashValidationError("crash stage invalid")


def _create_crash_workspace(
    owned_workspaces: list[Path] | None = None,
) -> tuple[lc.Workspace, dict[str, tuple[Path, str]], dict[str, Any], dict[str, Any]]:
    ws = d22.create_contract_workspace(owned_workspaces)
    try:
        anchors = d22.create_workspace_anchors(ws)
        sender = d22.create_store(ws, STORE_NAME, role="sender")
        receiver = d22.create_store(ws, STORE_NAME, role="receiver")
    except BaseException:
        try:
            ws.cleanup()
        except Exception:
            pass
        raise
    return ws, anchors, sender, receiver


def _seed_pending_event(sender: dict[str, Any]) -> None:
    conn = None
    try:
        conn = d22.open_connection(sender)
        result = d22.accept_write(
            sender,
            conn,
            _crash_context(),
            idempotency_key=CRASH_KEY,
            request_id=CRASH_REQUEST_ID,
            operation="create_resource",
            payload=CRASH_PAYLOAD,
        )
        ident = _fixed_identity()
        if not (
            result.get("ok")
            and result.get("created")
            and result.get("operation_id") == ident["operation_id"]
            and result.get("resource_id") == ident["resource_id"]
        ):
            raise CrashSafetyError("pending seed failed")
    finally:
        if conn is not None:
            d22.close_connection(conn)


def _case_cleanup(
    ws: lc.Workspace | None,
    sender: dict[str, Any] | None,
    receiver: dict[str, Any] | None,
    case_id: str,
    stage: str,
) -> bool:
    marker_ok = True
    if ws is not None:
        marker_ok = _remove_owned_marker(ws, case_id, stage)
    s_ok = d22.cleanup_store(sender) if sender is not None else True
    r_ok = d22.cleanup_store(receiver) if receiver is not None else True
    ws_ok = True
    if ws is not None:
        try:
            if os.path.lexists(ws.root):
                ws.cleanup()
        except Exception:
            ws_ok = False
    cd.prune_runtime_root(lc.RUNTIME_DIR)
    return bool(marker_ok and s_ok and r_ok and ws_ok)


def _prove_child(
    ws: lc.Workspace,
    case_id: str,
    stage: str,
    handles: tuple[dict[str, Any], ...],
) -> None:
    _spawn_crash_child(ws, case_id, stage, handles=handles)
    if not _read_marker(ws, case_id, stage):
        raise CrashSafetyError("crash marker invalid")


def _precommit_sender_case(
    stage: str, owned_workspaces: list[Path] | None
) -> dict[str, Any]:
    ws = sender = receiver = None
    conn = None
    try:
        ws, anchors, sender, receiver = _create_crash_workspace(owned_workspaces)
        _prove_child(ws, "sender-pre", stage, (sender, receiver))
        conn = _recover_reopen_store(sender)
        ssnap = _sender_snapshot(sender, conn)
        _close_conns([conn])
        conn = None
        conn = _recover_reopen_store(receiver)
        rsnap = _receiver_snapshot(receiver, conn)
        _close_conns([conn])
        conn = None
        exp_s, exp_r = _expected_snapshot(stage)
        snap_ok = ssnap == exp_s and rsnap == exp_r
        conn = _recover_reopen_store(sender)
        retry = d22.accept_write(
            sender,
            conn,
            _crash_context(),
            idempotency_key=CRASH_KEY,
            request_id=CRASH_REQUEST_ID,
            operation="create_resource",
            payload=CRASH_PAYLOAD,
        )
        retry_snap = _sender_snapshot(sender, conn)
        _close_conns([conn])
        conn = None
        exp_after, exp_r0 = _expected_snapshot("after_commit")
        retry_ok = bool(
            retry.get("ok")
            and retry.get("created")
            and retry.get("operation_id") == _fixed_identity()["operation_id"]
            and retry_snap == exp_after
        )
        conn = _recover_reopen_store(receiver)
        rsnap_retry = _receiver_snapshot(receiver, conn)
        _close_conns([conn])
        conn = None
        retry_ok = retry_ok and rsnap_retry == exp_r0
        anchors_ok = d22.verify_workspace_anchors(anchors)
        result = {
            "snap_ok": bool(snap_ok),
            "retry_ok": bool(retry_ok),
            "anchors_ok": bool(anchors_ok),
            "sender_snapshot": ssnap,
            "receiver_snapshot": rsnap,
        }
        return result
    finally:
        _close_conns([conn] if conn is not None else [])
        cleanup_ok = _case_cleanup(ws, sender, receiver, "sender-pre", stage)
        if "result" in locals() and isinstance(result, dict):
            result["cleanup_ok"] = bool(cleanup_ok)


def _sender_after_commit_case(owned_workspaces: list[Path] | None) -> dict[str, Any]:
    ws = sender = receiver = None
    conns: list[sqlite3.Connection] = []
    try:
        ws, anchors, sender, receiver = _create_crash_workspace(owned_workspaces)
        _prove_child(ws, "sender-commit", "after_commit", (sender, receiver))
        sconn = _recover_reopen_store(sender)
        conns.append(sconn)
        rconn = _recover_reopen_store(receiver)
        conns.append(rconn)
        exp_s, exp_r = _expected_snapshot("after_commit")
        reopen_ok = (
            _sender_snapshot(sender, sconn) == exp_s
            and _receiver_snapshot(receiver, rconn) == exp_r
        )
        replay = d22.accept_write(
            sender,
            sconn,
            _crash_context(),
            idempotency_key=CRASH_KEY,
            request_id="req-demo-replay",
            operation="create_resource",
            payload=CRASH_PAYLOAD,
        )
        ident = _fixed_identity()
        replay_ok = bool(
            replay.get("ok")
            and replay.get("replayed") is True
            and replay.get("created") is False
            and replay.get("http_status") == 200
            and replay.get("operation_id") == ident["operation_id"]
            and replay.get("resource_version") == 1
            and _sender_snapshot(sender, sconn) == exp_s
        )
        env = _fixed_envelope()
        delivered = d23.deliver_event(
            sender, sconn, receiver, rconn, env["event_id"]
        )
        exp_final_s, exp_final_r = _expected_snapshot(COMPLETE_POINT)
        delivered_ok = bool(
            delivered.get("ok")
            and delivered.get("delivered") is True
            and _sender_snapshot(sender, sconn) == exp_final_s
            and _receiver_snapshot(receiver, rconn) == exp_final_r
        )
        dup = d23.deliver_event(
            sender, sconn, receiver, rconn, env["event_id"]
        )
        dup_ok = bool(
            dup.get("ok")
            and dup.get("duplicate") is True
            and _sender_snapshot(sender, sconn) == exp_final_s
            and _receiver_snapshot(receiver, rconn) == exp_final_r
        )
        _close_conns(conns)
        anchors_ok = d22.verify_workspace_anchors(anchors)
        result = {
            "reopen_ok": bool(reopen_ok),
            "replay_ok": bool(replay_ok),
            "delivered_ok": bool(delivered_ok),
            "dup_ok": bool(dup_ok),
            "anchors_ok": bool(anchors_ok),
        }
        return result
    finally:
        _close_conns(conns)
        cleanup_ok = _case_cleanup(ws, sender, receiver, "sender-commit", "after_commit")
        if "result" in locals() and isinstance(result, dict):
            result["cleanup_ok"] = bool(cleanup_ok)


def _delivery_case(
    stage: str, case_id: str, owned_workspaces: list[Path] | None
) -> dict[str, Any]:
    ws = sender = receiver = None
    conns: list[sqlite3.Connection] = []
    try:
        ws, anchors, sender, receiver = _create_crash_workspace(owned_workspaces)
        _seed_pending_event(sender)
        _prove_child(ws, case_id, stage, (sender, receiver))
        sconn = _recover_reopen_store(sender)
        conns.append(sconn)
        rconn = _recover_reopen_store(receiver)
        conns.append(rconn)
        exp_s, exp_r = _expected_snapshot(stage)
        snap_ok = (
            _sender_snapshot(sender, sconn) == exp_s
            and _receiver_snapshot(receiver, rconn) == exp_r
        )
        result: dict[str, Any] = {"snap_ok": bool(snap_ok)}
        env = _fixed_envelope()
        if stage == "after_sender_unknown" or stage in RECEIVER_PRECOMMIT_POINTS:
            due = d23.deliver_due(sender, sconn, receiver, rconn)
            again = d23.deliver_event(
                sender, sconn, receiver, rconn, env["event_id"]
            )
            rec = d23.reconcile_unknown(
                sender, sconn, receiver, rconn, env["event_id"]
            )
            blocked = d22.accept_write(
                sender,
                sconn,
                _crash_context(),
                idempotency_key=CRASH_KEY_NEW,
                request_id="req-demo-blocked",
                operation="update_resource",
                payload={
                    "resource_id": CRASH_RESOURCE_ID,
                    "expected_version": 1,
                    "title": "Blocked",
                },
            )
            result["unknown_ok"] = bool(
                due.get("attempted") == 0
                and again.get("code") == "outcome_unknown"
                and rec.get("code") == "unknown_unresolved"
                and blocked.get("code") == "state_conflict"
                and _sender_snapshot(sender, sconn) == exp_s
                and _receiver_snapshot(receiver, rconn) == exp_r
            )
        elif stage == "after_receiver_commit":
            due = d23.deliver_due(sender, sconn, receiver, rconn)
            again = d23.deliver_event(
                sender, sconn, receiver, rconn, env["event_id"]
            )
            rec1 = d23.reconcile_unknown(
                sender, sconn, receiver, rconn, env["event_id"]
            )
            exp_final_s, exp_final_r = _expected_snapshot(COMPLETE_POINT)
            rec_ok = bool(
                due.get("attempted") == 0
                and again.get("code") == "outcome_unknown"
                and rec1.get("ok")
                and rec1.get("reconciled") is True
                and rec1.get("already_delivered") is False
                and _sender_snapshot(sender, sconn) == exp_final_s
                and _receiver_snapshot(receiver, rconn) == exp_final_r
            )
            rec2 = d23.reconcile_unknown(
                sender, sconn, receiver, rconn, env["event_id"]
            )
            rec2_ok = bool(
                rec2.get("ok")
                and rec2.get("already_delivered") is True
                and _receiver_snapshot(receiver, rconn) == exp_final_r
            )
            allowed = d22.accept_write(
                sender,
                sconn,
                _crash_context(),
                idempotency_key=CRASH_KEY_ALLOWED,
                request_id="req-demo-allowed",
                operation="update_resource",
                payload={
                    "resource_id": CRASH_RESOURCE_ID,
                    "expected_version": 1,
                    "title": "Allowed",
                },
            )
            allowed_ok = bool(
                allowed.get("ok")
                and allowed.get("resource_version") == 2
                and _receiver_snapshot(receiver, rconn) == exp_final_r
            )
            result.update(rec_ok=bool(rec_ok), rec2_ok=rec2_ok, allowed_ok=allowed_ok)
        else:
            rec1 = d23.reconcile_unknown(
                sender, sconn, receiver, rconn, env["event_id"]
            )
            dup = d23.deliver_event(
                sender, sconn, receiver, rconn, env["event_id"]
            )
            rec2 = d23.reconcile_unknown(
                sender, sconn, receiver, rconn, env["event_id"]
            )
            post_ok = bool(
                rec1.get("ok")
                and rec1.get("already_delivered") is True
                and dup.get("ok")
                and dup.get("duplicate") is True
                and rec2.get("ok")
                and rec2.get("already_delivered") is True
                and _sender_snapshot(sender, sconn) == exp_s
                and _receiver_snapshot(receiver, rconn) == exp_r
            )
            _close_conns(conns)
            sconn2 = _recover_reopen_store(sender)
            conns.append(sconn2)
            rconn2 = _recover_reopen_store(receiver)
            conns.append(rconn2)
            rec3 = d23.reconcile_unknown(
                sender, sconn2, receiver, rconn2, env["event_id"]
            )
            post_ok = post_ok and bool(
                rec3.get("ok")
                and rec3.get("already_delivered") is True
                and _sender_snapshot(sender, sconn2) == exp_s
                and _receiver_snapshot(receiver, rconn2) == exp_r
            )
            result["post_ok"] = post_ok
        _close_conns(conns)
        result["anchors_ok"] = d22.verify_workspace_anchors(anchors)
        result["cleanup_ok"] = True
        return result
    finally:
        _close_conns(conns)
        cleanup_ok = _case_cleanup(ws, sender, receiver, case_id, stage)
        if "result" in locals() and isinstance(result, dict):
            result["cleanup_ok"] = bool(result.get("cleanup_ok", True) and cleanup_ok)


def _scenario_sender_crash(owned_workspaces: list[Path] | None = None) -> dict[str, Any]:
    checks = {key: False for key in SCENARIO_CHECKS["sender_crash_atomicity_and_response_recovery"]}
    precommit_verified = 0
    precommit_zero = 0
    precommit_retry = 0
    anchors_ok = True
    cleanup_ok = True
    for stage in SENDER_PRECOMMIT_POINTS:
        case = _precommit_sender_case(stage, owned_workspaces)
        cleanup_ok = cleanup_ok and bool(case.get("cleanup_ok", True))
        if case["snap_ok"]:
            precommit_zero += 1
            precommit_verified += 1
        if case["retry_ok"]:
            precommit_retry += 1
        anchors_ok = anchors_ok and case["anchors_ok"]
    commit = _sender_after_commit_case(owned_workspaces)
    anchors_ok = anchors_ok and commit["anchors_ok"]
    cleanup_ok = cleanup_ok and bool(commit.get("cleanup_ok", True))
    checks["precommit_markers_and_crash_exit_proven"] = bool(precommit_verified == len(SENDER_PRECOMMIT_POINTS))
    checks["precommit_rollback_all_tables_each_stage"] = bool(precommit_zero == len(SENDER_PRECOMMIT_POINTS))
    checks["precommit_retry_same_key_creates_once"] = bool(precommit_retry == len(SENDER_PRECOMMIT_POINTS))
    checks["after_commit_marker_and_reopen_state"] = bool(commit["reopen_ok"])
    checks["after_commit_same_key_recovers_original_operation"] = bool(commit["replay_ok"])
    checks["after_commit_delivery_once_and_duplicate_no_effect"] = bool(
        commit["delivered_ok"] and commit["dup_ok"]
    )
    checks["source_anchors_existing_result_protected"] = bool(anchors_ok)
    checks["cleanup_ok"] = bool(cleanup_ok)
    ident = _fixed_identity()
    summary = {
        "precommit_stages_verified": int(precommit_verified),
        "precommit_zero_rows_stages": int(precommit_zero),
        "precommit_retry_once_stages": int(precommit_retry),
        "after_commit_resources": 1 if commit["reopen_ok"] else 0,
        "after_commit_operations": 1 if commit["reopen_ok"] else 0,
        "after_commit_ledger": 1 if commit["reopen_ok"] else 0,
        "after_commit_outbox": 1 if commit["reopen_ok"] else 0,
        "after_commit_replays_original": 1 if commit["replay_ok"] else 0,
        "after_commit_delivered_effects": 1 if commit["delivered_ok"] else 0,
        "after_commit_duplicate_effects": 0 if commit["dup_ok"] else 1,
    }
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_receiver_crash(owned_workspaces: list[Path] | None = None) -> dict[str, Any]:
    checks = {key: False for key in SCENARIO_CHECKS["receiver_crash_receipt_loss_and_reconcile"]}
    anchors_ok = True
    cleanup_ok = True
    claim = _delivery_case("after_sender_unknown", "claim-unknown", owned_workspaces)
    anchors_ok = anchors_ok and claim.get("anchors_ok", False)
    cleanup_ok = cleanup_ok and bool(claim.get("cleanup_ok", True))
    claim_unknown_rows = bool(claim.get("snap_ok"))
    claim_no_replay = bool(claim.get("unknown_ok"))
    precommit_zero = 0
    precommit_unknowns = 0
    precommit_cleanup = True
    for stage in RECEIVER_PRECOMMIT_POINTS:
        case = _delivery_case(stage, "receiver-pre", owned_workspaces)
        cleanup_ok = cleanup_ok and bool(case.get("cleanup_ok", True))
        if case.get("snap_ok") and case.get("unknown_ok"):
            precommit_zero += 1
            precommit_unknowns += 1
        anchors_ok = anchors_ok and case.get("anchors_ok", False)
    lost = _delivery_case("after_receiver_commit", "receipt-lost", owned_workspaces)
    anchors_ok = anchors_ok and lost.get("anchors_ok", False)
    cleanup_ok = cleanup_ok and bool(lost.get("cleanup_ok", True))
    complete = _delivery_case(COMPLETE_POINT, "post-complete", owned_workspaces)
    anchors_ok = anchors_ok and complete.get("anchors_ok", False)
    cleanup_ok = cleanup_ok and bool(complete.get("cleanup_ok", True))
    checks["claim_crash_unknown_rows_without_receiver_effect"] = bool(claim_unknown_rows)
    checks["claim_unknown_no_auto_replay_or_new_key"] = bool(claim_no_replay)
    checks["receiver_precommit_markers_and_rollback_each_stage"] = bool(
        precommit_zero == len(RECEIVER_PRECOMMIT_POINTS)
    )
    checks["receiver_precommit_unknown_no_auto_replay_or_new_key"] = bool(
        precommit_unknowns == len(RECEIVER_PRECOMMIT_POINTS)
    )
    checks["receipt_lost_child_marker_and_committed_evidence"] = bool(
        lost.get("snap_ok")
    )
    checks["receipt_lost_reconcile_completes_exactly_once"] = bool(
        lost.get("rec_ok") and lost.get("rec2_ok") and lost.get("allowed_ok")
    )
    checks["post_completion_reopen_duplicate_reconcile_no_effect"] = bool(
        complete.get("snap_ok") and complete.get("post_ok")
    )
    checks["source_anchors_existing_result_protected"] = bool(anchors_ok)
    checks["cleanup_ok"] = bool(cleanup_ok)
    summary = {
        "claim_unknown_stages": 1 if claim_unknown_rows else 0,
        "receiver_precommit_stages": int(precommit_unknowns),
        "receiver_precommit_zero_rows_stages": int(precommit_zero),
        "receipt_lost_receiver_effects": 1 if lost.get("snap_ok") else 0,
        "receipt_lost_reconciled": 1 if lost.get("rec_ok") else 0,
        "receipt_lost_effects_after_reconcile": 1 if (lost.get("rec_ok") and lost.get("rec2_ok")) else 0,
        "post_completion_effects": 1 if complete.get("snap_ok") and complete.get("post_ok") else 0,
        "post_completion_duplicate_reconciles": 2 if complete.get("post_ok") else 0,
    }
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_boundary_safety(owned_workspaces: list[Path] | None = None) -> dict[str, Any]:
    checks = {key: False for key in SCENARIO_CHECKS["crash_boundary_safety_and_cleanup"]}
    ws = sender = receiver = None
    conns: list[sqlite3.Connection] = []
    cleanup_ok = True
    try:
        ws, anchors, sender, receiver = _create_crash_workspace(owned_workspaces)
        sender_path = sender["path"]
        receiver_path = receiver["path"]
        existing_anchor = anchors["existing_result"][0]
        existing_before = cd.sha256_file(existing_anchor)
        local_sentinel = ws.work_root / "local-sentinel-d24.txt"
        local_data = b"synthetic-local-sentinel-d24\n"
        cd.write_bytes_exclusive(local_sentinel, local_data)
        # Invalid child invocations: bad root, missing flag, extra env, bad stage/case, argv.
        rejected = 0
        bad_cases = []
        base_env = _child_environment(ws, "bad-case", "after_begin")
        bad_cases.append(
            ({**base_env, CHILD_ENV_ROOT: str(ws.work_root)}, [], str(ws.root))
        )
        no_flag = dict(base_env)
        no_flag.pop(CHILD_ENV_FLAG)
        bad_cases.append((no_flag, [], str(ws.root)))
        bad_cases.append(({**base_env, "EXTRA_ENV": "1"}, [], str(ws.root)))
        bad_cases.append(({**base_env, CHILD_ENV_STAGE: "invalid"}, [], str(ws.root)))
        bad_cases.append(({**base_env, CHILD_ENV_CASE: "../escape"}, [], str(ws.root)))
        bad_cases.append((base_env, ["--extra"], str(ws.root)))
        for env, argv, cwd in bad_cases:
            child = _run_child_raw(env, argv, cwd=cwd, timeout=2.0)
            if (
                not child["timed_out"]
                and child["reaped"]
                and child["returncode"] == CHILD_ERROR_EXIT_CODE
                and child["stdout_bytes"] == 0
                and child["stderr_bytes"] == 0
            ):
                rejected += 1
        marker_absent = not os.path.lexists(
            ws.work_root / f"{MARKER_PREFIX}bad-case{MARKER_SUFFIX}"
        )
        # Marker link rejection.
        marker_link = ws.work_root / f"{MARKER_PREFIX}alias{MARKER_SUFFIX}"
        os.symlink(existing_anchor, marker_link)
        marker_rejections = 0
        try:
            _marker_path(ws, "alias", must_not_exist=True)
        except CrashSafetyError:
            marker_rejections += 1
        self_marker_target_ok = cd.sha256_file(existing_anchor) == existing_before
        os.unlink(marker_link)
        # Journal symlink rejection with no deletion/following.
        journal_link = Path(str(sender_path) + "-journal")
        os.symlink(existing_anchor, journal_link)
        journal_rejections = 0
        try:
            _recover_reopen_store(sender)
        except CrashSafetyError:
            journal_rejections += 1
        journal_not_followed = (
            os.path.islink(journal_link)
            and cd.sha256_file(existing_anchor) == existing_before
        )
        os.unlink(journal_link)
        # WAL sidecar rejection and cleanup protection.
        wal = Path(str(receiver_path) + "-wal")
        cd.write_bytes_exclusive(wal, b"x")
        sidecar_rejections = 0
        try:
            _recover_reopen_store(receiver)
        except CrashSafetyError:
            sidecar_rejections += 1
        cleanup_protected = not d22.cleanup_store(receiver) and receiver_path.exists()
        os.unlink(wal)
        # Copied/mismatched handle rejection.
        copied = dict(sender)
        copied["path"] = ws.work_root / "other.sqlite3"
        mismatch_rejections = 0
        try:
            _recover_reopen_store(copied)
        except CrashSafetyError:
            mismatch_rejections += 1
        # Timeout child reaped, no marker/state change.
        timeout_result = _run_child_process(
            ws, "timeout", "after_begin", timeout=0.0001
        )
        timeout_ok = bool(
            timeout_result["timed_out"]
            and timeout_result["reaped"]
            and timeout_result["duration_ms"] <= 2500.0
            and not os.path.lexists(
                ws.work_root / f"{MARKER_PREFIX}timeout{MARKER_SUFFIX}"
            )
        )
        # Parent live connection blocks spawn.
        conns.append(d22.open_connection(sender))
        guard_rejections = 0
        try:
            _spawn_crash_child(
                ws, "guard-case", "after_begin", handles=(sender, receiver)
            )
        except CrashSafetyError:
            guard_rejections += 1
        _close_conns(conns)
        # Verify stores still empty and can reopen after all child rejections/timeout.
        conn = _recover_reopen_store(sender)
        conns.append(conn)
        rconn = _recover_reopen_store(receiver)
        conns.append(rconn)
        empty_after = bool(
            _sender_snapshot(sender, conn) == _expected_snapshot("after_begin")[0]
            and _receiver_snapshot(receiver, rconn) == _expected_snapshot("after_begin")[1]
        )
        _close_conns(conns)
        sentinel_ok = bool(
            local_sentinel.read_bytes() == local_data
            and cd.sha256_file(existing_anchor) == existing_before
            and d22.verify_workspace_anchors(anchors)
            and self_marker_target_ok
            and journal_not_followed
        )
        checks["invalid_child_root_env_argv_stage_rejected"] = bool(
            rejected == len(bad_cases) and marker_absent
        )
        checks["marker_and_sidecar_links_rejected"] = bool(
            marker_rejections == 1
            and journal_rejections == 1
            and self_marker_target_ok
            and journal_not_followed
        )
        checks["handle_mismatch_and_sidecar_rejected"] = bool(
            mismatch_rejections == 1
            and sidecar_rejections == 1
            and cleanup_protected
        )
        checks["timeout_reaped_without_marker_or_state_change"] = bool(timeout_ok and empty_after)
        checks["live_parent_connection_blocks_spawn"] = bool(guard_rejections == 1)
        checks["source_anchors_and_local_sentinels_protected"] = bool(sentinel_ok)
        checks["cleanup_only_owned_workspace_ok"] = True
        summary = {
            "bad_child_invocations_rejected": int(rejected),
            "marker_link_rejections": int(marker_rejections),
            "journal_link_rejections": int(journal_rejections),
            "sidecar_rejections": int(sidecar_rejections),
            "handle_mismatch_rejections": int(mismatch_rejections),
            "timeout_reaped": 1 if timeout_ok else 0,
            "parent_connection_guard_rejections": int(guard_rejections),
            "local_sentinels_intact": 3 if sentinel_ok else 0,
        }
        result = {"passed": all(checks.values()), "checks": checks, "summary": summary}
    finally:
        _close_conns(conns)
        cleanup_ok = _case_cleanup(ws, sender, receiver, "no-marker", "after_begin")
        if "checks" in locals():
            checks["cleanup_only_owned_workspace_ok"] = bool(
                checks.get("cleanup_only_owned_workspace_ok") and cleanup_ok
            )
            if "result" in locals() and isinstance(result, dict):
                result["passed"] = all(checks.values())
    return result


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "sender_crash_atomicity_and_response_recovery":
        return bool(
            summary["precommit_stages_verified"] == 6
            and summary["precommit_zero_rows_stages"] == 6
            and summary["precommit_retry_once_stages"] == 6
            and summary["after_commit_resources"] == 1
            and summary["after_commit_operations"] == 1
            and summary["after_commit_ledger"] == 1
            and summary["after_commit_outbox"] == 1
            and summary["after_commit_replays_original"] == 1
            and summary["after_commit_delivered_effects"] == 1
            and summary["after_commit_duplicate_effects"] == 0
        )
    if name == "receiver_crash_receipt_loss_and_reconcile":
        return bool(
            summary["claim_unknown_stages"] == 1
            and summary["receiver_precommit_stages"] == 4
            and summary["receiver_precommit_zero_rows_stages"] == 4
            and summary["receipt_lost_receiver_effects"] == 1
            and summary["receipt_lost_reconciled"] == 1
            and summary["receipt_lost_effects_after_reconcile"] == 1
            and summary["post_completion_effects"] == 1
            and summary["post_completion_duplicate_reconciles"] == 2
        )
    if name == "crash_boundary_safety_and_cleanup":
        return bool(
            summary["bad_child_invocations_rejected"] == 6
            and summary["marker_link_rejections"] == 1
            and summary["journal_link_rejections"] == 1
            and summary["sidecar_rejections"] == 1
            and summary["handle_mismatch_rejections"] == 1
            and summary["timeout_reaped"] == 1
            and summary["parent_connection_guard_rejections"] == 1
            and summary["local_sentinels_intact"] == 3
        )
    return False


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    }


def validate_crash_idempotency_report(report: Any) -> None:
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
        raise CrashValidationError("report fields invalid")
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
        raise CrashValidationError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise CrashValidationError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise CrashValidationError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise CrashValidationError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise CrashValidationError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise CrashValidationError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if not _is_nonneg_int(summary[key]):
                raise CrashValidationError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise CrashValidationError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise CrashValidationError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise CrashValidationError("report cleanup invalid")
    if report["status"] != (
        "ok" if all_passed and cleanup["workspace_removed"] else "failed"
    ):
        raise CrashValidationError("report status mismatch")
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
                "principal-alpha",
                "character-alpha",
                "note-024",
                "demo-001",
                "Synthetic Crash",
                "SELECT ",
                "sqlite",
            )
        )
    ):
        raise CrashValidationError("report contains raw content or path")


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


def run_crash_idempotency_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        (
            "sender_crash_atomicity_and_response_recovery",
            _scenario_sender_crash,
        ),
        (
            "receiver_crash_receipt_loss_and_reconcile",
            _scenario_receiver_crash,
        ),
        (
            "crash_boundary_safety_and_cleanup",
            _scenario_boundary_safety,
        ),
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
    validate_crash_idempotency_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_crash_idempotency_drill.py",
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
            "D24 幂等受理与 Outbox/Inbox 进程崩溃冷恢复演练；仅自建工作区与"
            "受控子进程，无外部路径/命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D24 崩溃冷恢复 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D24 专项单元测试"
    )
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args_list = list(sys.argv[1:] if argv is None else argv)
    if any(
        key in os.environ
        for key in (CHILD_ENV_FLAG, CHILD_ENV_ROOT, CHILD_ENV_CASE, CHILD_ENV_STAGE)
    ):
        _child_main_from_env(args_list)
        os._exit(CHILD_ERROR_EXIT_CODE)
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
                "test_crash_idempotency_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_crash_idempotency_drill()
    except Exception:
        report = _failure_report()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
