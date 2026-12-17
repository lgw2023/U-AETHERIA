#!/usr/bin/env python3
"""D25 增量事件分页接收与快照恢复合成契约演练。

依据 docs/api/engineering-contract-standard.md §5 与 data-contracts /
event-envelope 契约，在自建合成权威事件流与独立 SQLite 接收投影上演练：
不透明 cursor 绑定 owner+character+pairing+查询范围+server_instance_id，
流内 sequence_no / event_id / 实体 version 分离，分页推进/重开/同页重放/
乱序/缺页/重复/删除/版本与 tombstone 守卫/resync_required/可信快照恢复，
以及数据+去重+游标同事务原子持久化与故障回滚。仅为本地合成夹具，不是生产协议。
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import math
import os
import re
import sqlite3
import stat
import sys
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import idempotent_write_drill as d22  # noqa: E402

REPORT_FORMAT = "u-aetheria.pagination-recovery-report-v1"
REPORT_VERSION = 1
SCENARIO_NAMES = (
    "paged_incremental_replay_and_reopen",
    "resync_required_and_snapshot_recovery",
    "scope_version_tombstone_and_atomic_boundaries",
)
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"
STORE_FORMAT = "u-aetheria.synthetic-pagination-store-v1"
STORE_FORMAT_VERSION = "1"
STORE_SCHEMA_VERSION = "1"
SNAPSHOT_FORMAT = "u-aetheria.synthetic-event-snapshot-v1"
SNAPSHOT_VERSION = 1
AUDIT_VERSION = "1"
RECEIVER_AUDIT_VERSION = "1"
STORE_NAME = "d25"
STORE_ROLES = ("stream", "receiver")
STORE_HANDLE_KEYS = {
    "ws",
    "name",
    "role",
    "path",
    "dir_identity",
    "main_identity",
    "token",
}
EVENT_TYPES = ("entity.upsert", "entity.deleted")
SNAPSHOT_ENTITY_FIELDS = {
    "entity_id",
    "version",
    "state",
    "value",
    "last_event_id",
    "last_sequence_no",
    "last_event_type",
    "last_payload_hash",
}
LEDGER_FIELDS = {"event_id", "event_type", "payload_hash", "sequence_no"}
SNAPSHOT_FIELDS = {
    "format",
    "format_version",
    "owner_id",
    "character_id",
    "pairing_id",
    "stream_scope",
    "server_instance_id",
    "instance_generation",
    "captured_sequence_no",
    "deletion_watermark",
    "entities",
    "event_ledger",
    "next_cursor",
    "snapshot_digest",
}
PAGE_FIELDS = {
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
PAGE_BODY_FIELDS = PAGE_FIELDS - {"page_binding"}
PAGE_ITEM_FIELDS = {"sequence_no", "envelope"}
ENVELOPE_FIELDS = {
    "schema_version",
    "event_id",
    "event_type",
    "source",
    "owner_id",
    "character_id",
    "permission_version",
    "occurred_at",
    "received_at",
    "payload",
    "payload_hash",
}
CURSOR_FIELDS = {
    "v",
    "owner_id",
    "character_id",
    "pairing_id",
    "stream_scope",
    "server_instance_id",
    "instance_generation",
    "after_sequence_no",
    "deletion_watermark",
}
CONTEXT_KEYS = {
    "owner_id",
    "character_id",
    "pairing_id",
    "stream_scope",
    "permission_version",
    "permission_active",
}
OWNER_CHARACTERS = {
    "owner-alpha": ("character-alpha", "character-alpha-2"),
    "owner-beta": ("character-beta",),
}
PAIRINGS = {
    "pairing-alpha": (
        "owner-alpha",
        "character-alpha",
        ("memory.events", "profile.events"),
    ),
    "pairing-alpha-2": (
        "owner-alpha",
        "character-alpha",
        ("memory.events",),
    ),
    "pairing-char2": (
        "owner-alpha",
        "character-alpha-2",
        ("memory.events",),
    ),
    "pairing-beta": (
        "owner-beta",
        "character-beta",
        ("memory.events",),
    ),
}
ENTITY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,31}$")
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
INSTANCE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,31}$")
SOURCE_INSTANCE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,47}$")
PRINCIPAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,47}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HEX32_RE = re.compile(r"^[0-9a-f]{32}$")
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$")
SCH_VERSION_RE = re.compile(r"^1\..*$")
CURSOR_TOKEN_RE = re.compile(r"^cur\.[A-Za-z0-9_-]+\.[0-9a-f]{32}$")
SQLITE_INT_MAX = 2**63 - 1
MAX_PAGE_SIZE = 5
MAX_PAGE_SIZE_DEFAULT = 2
BEGIN_RETRY_TOTAL_SECONDS = 0.5
MAX_SNAPSHOT_ENTITIES = 32
MAX_SNAPSHOT_LEDGER = 64
MAX_BATCH_PAGES = 8
CURSOR_MAX_LENGTH = 512
STORE_SCHEMA_TIMEOUT = 0.5
SNAPSHOT_FIXED_TIME = "2026-01-01T00:00:00Z"

SCENARIO_CHECKS = {
    "paged_incremental_replay_and_reopen": (
        "pages_apply_in_order_actual_rows_match",
        "close_reopen_resumes_and_replay_no_effect",
        "empty_tail_page_duplicate_keeps_cursor",
        "cursor_opaque_distinct_from_event_and_entity_version",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "resync_required_and_snapshot_recovery": (
        "out_of_order_page_requires_snapshot_no_partial_apply",
        "trusted_snapshot_restores_current_projection_and_cursor",
        "stale_cross_scope_invalid_snapshot_rejected_no_regress",
        "duplicate_snapshot_no_change_and_incremental_after_snapshot",
        "deletion_watermark_gap_resync_and_snapshot_resume",
        "server_instance_rotation_resync_and_new_generation_snapshot",
        "source_anchors_protected",
        "cleanup_ok",
    ),
    "scope_version_tombstone_and_atomic_boundaries": (
        "stale_update_and_tombstone_resurrect_rejected_actual_rows_unchanged",
        "same_page_replay_and_same_event_duplicate_no_extra_effect",
        "same_id_different_hash_and_digest_mismatch_conflict_rollback",
        "mid_page_fault_rolls_back_data_dedup_cursor_and_retry_once",
        "response_lost_after_commit_reopen_replay_no_duplicate",
        "snapshot_mid_fault_rolls_back_and_retry_succeeds",
        "different_scopes_cursors_and_projections_isolated",
        "source_anchors_protected",
        "cleanup_ok",
    ),
}
SCENARIO_SUMMARY_KEYS = {
    "paged_incremental_replay_and_reopen": (
        "pages_applied",
        "events_applied",
        "dedup_rows",
        "projection_rows",
        "active_rows",
        "deleted_rows",
        "replay_applied",
        "replay_duplicates",
        "tail_page_events",
        "state_rows",
    ),
    "resync_required_and_snapshot_recovery": (
        "out_of_order_resync",
        "snapshots_applied",
        "stale_snapshot_rejections",
        "invalid_snapshot_rejections",
        "cross_scope_snapshot_rejections",
        "duplicate_snapshot_replays",
        "incremental_after_snapshot",
        "watermark_resync",
        "instance_rotation_resync",
        "new_generation_projection_rows",
        "snapshot_history_identities",
    ),
    "scope_version_tombstone_and_atomic_boundaries": (
        "stale_update_rejections",
        "tombstone_resurrect_rejections",
        "same_event_conflicts",
        "digest_mismatch_rejections",
        "duplicate_event_no_effect",
        "fault_rollback_pages",
        "response_lost_replays",
        "snapshot_fault_rollbacks",
        "replay_conflict_rejections",
        "cross_scope_page_binding_rejections",
        "cross_scope_cursor_rejections",
        "scope_projection_rows_isolated",
    ),
}
FIXED_LIMITS = [
    "synthetic_local_authoritative_stream_and_receiver_projection_only",
    "not_production_event_schema_policy_or_exactly_once_delivery",
    "cursor_fixture_digest_key_is_tool_generated_synthetic_not_credentials",
    "reports_never_include_raw_content_ids_keys_paths_sql_or_errors",
]

STREAM_SCHEMA_SQL = """
CREATE TABLE contract_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE stream_streams(
    server_instance_id TEXT NOT NULL,
    instance_generation INTEGER NOT NULL,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    pairing_id TEXT NOT NULL,
    stream_scope TEXT NOT NULL,
    max_sequence_no INTEGER NOT NULL,
    deletion_watermark INTEGER NOT NULL,
    PRIMARY KEY(server_instance_id,owner_id,character_id,pairing_id,stream_scope)
);
CREATE TABLE stream_events(
    server_instance_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    pairing_id TEXT NOT NULL,
    stream_scope TEXT NOT NULL,
    sequence_no INTEGER NOT NULL,
    event_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    source_principal_id TEXT NOT NULL,
    source_instance_id TEXT NOT NULL,
    permission_version INTEGER NOT NULL,
    occurred_at TEXT NOT NULL,
    received_at TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    PRIMARY KEY(server_instance_id,owner_id,character_id,pairing_id,stream_scope,sequence_no)
);
CREATE TABLE stream_event_identities(
    server_instance_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    pairing_id TEXT NOT NULL,
    stream_scope TEXT NOT NULL,
    event_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    sequence_no INTEGER NOT NULL,
    PRIMARY KEY(server_instance_id,owner_id,character_id,pairing_id,stream_scope,event_id)
);
CREATE TABLE stream_audit_checkpoints(
    server_instance_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    pairing_id TEXT NOT NULL,
    stream_scope TEXT NOT NULL,
    instance_generation INTEGER NOT NULL,
    audit_version TEXT NOT NULL,
    max_sequence_no INTEGER NOT NULL,
    deletion_watermark INTEGER NOT NULL,
    digest TEXT NOT NULL,
    identity_count INTEGER NOT NULL,
    retained_event_count INTEGER NOT NULL,
    entity_count INTEGER NOT NULL,
    PRIMARY KEY(server_instance_id,owner_id,character_id,pairing_id,stream_scope)
);
CREATE TABLE stream_snapshot_entities(
    server_instance_id TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    pairing_id TEXT NOT NULL,
    stream_scope TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    state TEXT NOT NULL,
    value TEXT NOT NULL,
    last_event_id TEXT NOT NULL,
    last_sequence_no INTEGER NOT NULL,
    last_event_type TEXT NOT NULL,
    last_payload_hash TEXT NOT NULL,
    PRIMARY KEY(server_instance_id,owner_id,character_id,pairing_id,stream_scope,entity_id)
);
CREATE TABLE receiver_progress_acks(
    workspace_digest TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    pairing_id TEXT NOT NULL,
    stream_scope TEXT NOT NULL,
    ack_version TEXT NOT NULL,
    server_instance_id TEXT NOT NULL,
    instance_generation INTEGER NOT NULL,
    last_sequence_no INTEGER NOT NULL,
    deletion_watermark INTEGER NOT NULL,
    cursor_digest TEXT NOT NULL,
    state_digest TEXT NOT NULL,
    ack_digest TEXT NOT NULL,
    PRIMARY KEY(workspace_digest,owner_id,character_id,pairing_id,stream_scope)
);
"""
RECEIVER_SCHEMA_SQL = """
CREATE TABLE contract_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE projection_entities(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    pairing_id TEXT NOT NULL,
    stream_scope TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    state TEXT NOT NULL,
    value TEXT NOT NULL,
    last_event_id TEXT NOT NULL,
    last_sequence_no INTEGER NOT NULL,
    last_event_type TEXT NOT NULL,
    last_payload_hash TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(owner_id,character_id,pairing_id,stream_scope,entity_id)
);
CREATE TABLE event_dedup(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    pairing_id TEXT NOT NULL,
    stream_scope TEXT NOT NULL,
    event_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    sequence_no INTEGER NOT NULL,
    applied_at TEXT NOT NULL,
    PRIMARY KEY(owner_id,character_id,pairing_id,stream_scope,event_id)
);
CREATE TABLE sync_state(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    pairing_id TEXT NOT NULL,
    stream_scope TEXT NOT NULL,
    server_instance_id TEXT NOT NULL,
    instance_generation INTEGER NOT NULL,
    last_sequence_no INTEGER NOT NULL,
    deletion_watermark INTEGER NOT NULL,
    cursor TEXT NOT NULL,
    last_snapshot_digest TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(owner_id,character_id,pairing_id,stream_scope)
);
CREATE TABLE receiver_audit_checkpoints(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    pairing_id TEXT NOT NULL,
    stream_scope TEXT NOT NULL,
    audit_version TEXT NOT NULL,
    server_instance_id TEXT NOT NULL,
    instance_generation INTEGER NOT NULL,
    last_sequence_no INTEGER NOT NULL,
    deletion_watermark INTEGER NOT NULL,
    cursor_digest TEXT NOT NULL,
    state_digest TEXT NOT NULL,
    projection_count INTEGER NOT NULL,
    active_count INTEGER NOT NULL,
    deleted_count INTEGER NOT NULL,
    dedup_count INTEGER NOT NULL,
    PRIMARY KEY(owner_id,character_id,pairing_id,stream_scope)
);
"""

_STORE_REGISTRY: dict[object, dict[str, Any]] = {}
_CONNECTION_REGISTRY: dict[int, tuple[object, Path, sqlite3.Connection]] = {}
_WRITE_TX_REGISTRY: dict[int, dict[str, Any]] = {}
_STATE_LOCK = threading.Lock()


class PaginationDrillError(Exception):
    """D25 公共脱敏错误基类。"""


class PaginationValidationError(PaginationDrillError):
    pass


class PaginationSafetyError(PaginationDrillError):
    pass


class PaginationBusyError(PaginationSafetyError):
    """有界 SQLite 锁等待/冲突（固定脱敏信息，不携带原始错误文本）。"""


def _sqlite_error(exc: sqlite3.Error, message: str) -> PaginationSafetyError:
    code = getattr(exc, "sqlite_errorcode", None)
    name = getattr(exc, "sqlite_errorname", None)
    if code in (5, 6) or name in ("SQLITE_BUSY", "SQLITE_LOCKED"):
        return PaginationBusyError(message)
    return PaginationSafetyError(message)


class _RequestError(Exception):
    def __init__(
        self, code: str, http_status: int, retryable: bool = False, snapshot: bool = False
    ):
        super().__init__(code)
        self.code = code
        self.http_status = http_status
        self.retryable = retryable
        self.snapshot_required = snapshot


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def _is_pos_int(value: Any) -> bool:
    return type(value) is int and value >= 1


def _is_hex64(value: Any) -> bool:
    return type(value) is str and HEX64_RE.fullmatch(value) is not None


def _is_utc(value: Any) -> bool:
    return type(value) is str and UTC_RE.fullmatch(value) is not None


def _error_result(exc: _RequestError) -> dict[str, Any]:
    result: dict[str, Any] = {
        "ok": False,
        "code": exc.code,
        "http_status": exc.http_status,
        "retryable": exc.retryable,
    }
    if exc.snapshot_required:
        result["snapshot_required"] = True
    return result


def _resync_error() -> _RequestError:
    return _RequestError("resync_required", 409, False, True)


def _snapshot_required_error() -> dict[str, Any]:
    return _error_result(_resync_error())


def make_context(
    owner_id: str,
    character_id: str,
    pairing_id: str,
    stream_scope: str,
    *,
    permission_version: int = 1,
    permission_active: bool = True,
) -> dict[str, Any]:
    return {
        "owner_id": owner_id,
        "character_id": character_id,
        "pairing_id": pairing_id,
        "stream_scope": stream_scope,
        "permission_version": permission_version,
        "permission_active": permission_active,
    }


def validate_context(context: Any) -> dict[str, Any]:
    if type(context) is not dict or set(context) != CONTEXT_KEYS:
        raise _RequestError("unauthenticated", 401, False)
    owner = context["owner_id"]
    character = context["character_id"]
    pairing = context["pairing_id"]
    scope = context["stream_scope"]
    pv = context["permission_version"]
    active = context["permission_active"]
    if (
        type(owner) is not str
        or type(character) is not str
        or type(pairing) is not str
        or type(scope) is not str
        or owner not in OWNER_CHARACTERS
        or pairing not in PAIRINGS
    ):
        raise _RequestError("unauthenticated", 401, False)
    if type(pv) is not int or isinstance(pv, bool) or pv < 1 or pv > 1_000_000:
        raise _RequestError("unauthenticated", 401, False)
    if type(active) is not bool:
        raise _RequestError("unauthenticated", 401, False)
    p_owner, p_character, allowed_scopes = PAIRINGS[pairing]
    if (
        character not in OWNER_CHARACTERS[owner]
        or p_owner != owner
        or p_character != character
        or scope not in allowed_scopes
    ):
        raise _RequestError("permission_denied", 403, False)
    if active is not True:
        raise _RequestError("permission_denied", 403, False)
    return {
        "owner_id": owner,
        "character_id": character,
        "pairing_id": pairing,
        "stream_scope": scope,
        "permission_version": pv,
    }


def _canonical_bytes(value: Any) -> bytes:
    try:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
    except (UnicodeError, RecursionError, ValueError, TypeError):
        raise PaginationSafetyError("canonical encoding failed") from None


def _payload_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_bytes(payload)).hexdigest()


def _validate_text_value(value: Any) -> str | None:
    if (
        type(value) is not str
        or not value
        or len(value) > 64
        or any(
            ord(ch) < 32 or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF
            for ch in value
        )
    ):
        return None
    try:
        normalized = unicodedata.normalize("NFC", value)
        normalized.encode("utf-8")
    except (UnicodeError, RecursionError, ValueError):
        return None
    return normalized if len(normalized) <= 64 else None


def _encode_cursor(
    cursor_key: str,
    context: dict[str, Any],
    server_instance_id: str,
    instance_generation: int,
    after_sequence_no: int,
    deletion_watermark: int,
) -> str:
    payload = {
        "v": 1,
        "owner_id": context["owner_id"],
        "character_id": context["character_id"],
        "pairing_id": context["pairing_id"],
        "stream_scope": context["stream_scope"],
        "server_instance_id": server_instance_id,
        "instance_generation": instance_generation,
        "after_sequence_no": after_sequence_no,
        "deletion_watermark": deletion_watermark,
    }
    body = _canonical_bytes(payload)
    encoded = base64.urlsafe_b64encode(body).decode("ascii").rstrip("=")
    sig = hmac.new(
        cursor_key.encode("utf-8"), body, hashlib.sha256
    ).hexdigest()[:32]
    return f"cur.{encoded}.{sig}"


def _page_binding(
    cursor_key: str, context: dict[str, Any], page: dict[str, Any]
) -> str:
    body = {key: page[key] for key in PAGE_BODY_FIELDS}
    body["owner_id"] = context["owner_id"]
    body["character_id"] = context["character_id"]
    body["pairing_id"] = context["pairing_id"]
    body["stream_scope"] = context["stream_scope"]
    return hmac.new(
        cursor_key.encode("utf-8"), _canonical_bytes(body), hashlib.sha256
    ).hexdigest()


def _parse_ledger(value: Any, captured_sequence_no: int) -> list[dict[str, Any]] | None:
    if type(value) is not list or len(value) > MAX_SNAPSHOT_LEDGER:
        return None
    ledger: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    previous_seq: int | None = None
    for item in value:
        if type(item) is not dict or set(item) != LEDGER_FIELDS:
            return None
        event_id = item["event_id"]
        event_type = item["event_type"]
        payload_hash = item["payload_hash"]
        sequence_no = item["sequence_no"]
        if (
            type(event_id) is not str
            or not EVENT_ID_RE.fullmatch(event_id)
            or event_type not in EVENT_TYPES
            or not _is_hex64(payload_hash)
            or not _is_pos_int(sequence_no)
            or sequence_no > captured_sequence_no
            or event_id in seen_ids
            or (previous_seq is not None and sequence_no <= previous_seq)
        ):
            return None
        seen_ids.add(event_id)
        previous_seq = sequence_no
        ledger.append(
            {
                "event_id": event_id,
                "event_type": event_type,
                "payload_hash": payload_hash,
                "sequence_no": sequence_no,
            }
        )
    if captured_sequence_no > 0 and not ledger:
        return None
    if captured_sequence_no == 0 and ledger:
        return None
    return ledger


def _decode_cursor(cursor: Any, cursor_key: str) -> dict[str, Any] | None:
    if (
        type(cursor) is not str
        or not cursor
        or len(cursor) > CURSOR_MAX_LENGTH
        or CURSOR_TOKEN_RE.fullmatch(cursor) is None
    ):
        return None
    parts = cursor.split(".")
    encoded = parts[1]
    if len(encoded) % 4 == 1:
        return None
    try:
        body = base64.b64decode(
            encoded.encode("ascii") + b"=" * ((-len(encoded)) % 4),
            altchars=b"-_",
            validate=True,
        )
        canonical = base64.urlsafe_b64encode(body).decode("ascii").rstrip("=")
        if canonical != encoded:
            return None
        expected = hmac.new(
            cursor_key.encode("utf-8"), body, hashlib.sha256
        ).hexdigest()[:32]
        if not hmac.compare_digest(parts[2], expected):
            return None
        payload = cd.strict_json_loads(body.decode("utf-8"))
        if _canonical_bytes(payload) != body:
            return None
    except (ValueError, TypeError, UnicodeError, RecursionError, OSError):
        return None
    if type(payload) is not dict or set(payload) != CURSOR_FIELDS:
        return None
    if (
        type(payload["v"]) is not int
        or payload["v"] != 1
        or type(payload["owner_id"]) is not str
        or type(payload["character_id"]) is not str
        or type(payload["pairing_id"]) is not str
        or type(payload["stream_scope"]) is not str
        or type(payload["server_instance_id"]) is not str
        or not INSTANCE_ID_RE.fullmatch(payload["server_instance_id"])
        or not _is_pos_int(payload["instance_generation"])
        or not _is_nonneg_int(payload["after_sequence_no"])
        or not _is_nonneg_int(payload["deletion_watermark"])
        or payload["deletion_watermark"] > payload["after_sequence_no"]
    ):
        return None
    return payload


def _cursor_binding_matches(
    payload: dict[str, Any],
    context: dict[str, Any],
    *,
    server_instance_id: str | None = None,
    instance_generation: int | None = None,
) -> bool:
    if (
        payload["owner_id"] != context["owner_id"]
        or payload["character_id"] != context["character_id"]
        or payload["pairing_id"] != context["pairing_id"]
        or payload["stream_scope"] != context["stream_scope"]
    ):
        return False
    if server_instance_id is not None and payload["server_instance_id"] != server_instance_id:
        return False
    if instance_generation is not None and payload["instance_generation"] != instance_generation:
        return False
    return True


def _guard_no_symlink_chain(path: Path) -> None:
    current = Path(os.path.abspath(path))
    while True:
        try:
            st = os.lstat(current)
        except OSError:
            raise PaginationSafetyError("workspace directory unavailable") from None
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise PaginationSafetyError("workspace directory unsafe")
        if Path(os.path.realpath(current)) != current:
            raise PaginationSafetyError("workspace parent symlink unsafe")
        if current.parent == current:
            break
        current = current.parent


def workspace_ok(ws: Any) -> lc.Workspace:
    if not isinstance(ws, lc.Workspace):
        raise PaginationValidationError("workspace required")
    root = ws.root
    if not isinstance(root, Path) or not root.is_absolute():
        raise PaginationSafetyError("workspace path invalid")
    _guard_no_symlink_chain(root)
    try:
        opened = lc.Workspace.open(root)
    except Exception:
        raise PaginationSafetyError("workspace invalid") from None
    if (
        opened.root != root
        or opened.workspace_id != ws.workspace_id
        or opened.nonce != ws.nonce
        or not root.name.startswith(lc.WORKSPACE_PREFIX)
    ):
        raise PaginationSafetyError("workspace identity mismatch")
    return opened


def _guard_sidecars_none(path: Path) -> bool:
    for suffix in cd.SIDECAR_SUFFIXES:
        if os.path.lexists(str(path) + suffix):
            return False
    return True


def _guard_sidecars_guard(handle: dict[str, Any], path: Path) -> bool:
    for suffix in ("-wal", "-shm"):
        if os.path.lexists(str(path) + suffix):
            return False
    journal = Path(str(path) + "-journal")
    if not os.path.lexists(journal):
        return True
    try:
        st = os.lstat(journal)
        main_st = os.lstat(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
        or st.st_uid != os.geteuid()
        or main_st.st_uid != os.geteuid()
        or st.st_dev != main_st.st_dev
        or journal.parent != path.parent
        or Path(os.path.realpath(journal.parent)) != path.parent
        or Path(os.path.realpath(journal)) != journal
    ):
        return False
    identity = (st.st_dev, st.st_ino)
    token = handle["token"]
    with _STATE_LOCK:
        records = list(_WRITE_TX_REGISTRY.values())
        for record in records:
            if (
                record.get("token") is not token
                or record.get("path") != path
                or record.get("journal_identity") != identity
            ):
                continue
            entry = _CONNECTION_REGISTRY.get(record.get("conn_id"))
            if (
                isinstance(entry, tuple)
                and len(entry) == 3
                and entry[0] is token
                and entry[1] == path
            ):
                return True
    return False


def _verify_store_meta(conn: sqlite3.Connection, handle: dict[str, Any]) -> None:
    try:
        rows = conn.execute(
            "SELECT key,value FROM contract_meta ORDER BY key"
        ).fetchall()
    except sqlite3.Error as exc:
        raise _sqlite_error(exc, "store metadata unreadable") from None
    meta = {
        str(row[0]): row[1]
        for row in rows
        if type(row) is tuple and len(row) == 2
    }
    ws = handle["ws"]
    role = handle["role"]
    expected_keys = {
        "format",
        "format_version",
        "schema_version",
        "workspace_id",
        "nonce",
        "role",
        "cursor_key",
    }
    if role == "stream":
        expected_keys |= {"server_instance_id", "instance_generation"}
    if (
        len(rows) != len(expected_keys)
        or set(meta) != expected_keys
        or meta.get("format") != STORE_FORMAT
        or meta.get("format_version") != STORE_FORMAT_VERSION
        or meta.get("schema_version") != STORE_SCHEMA_VERSION
        or meta.get("workspace_id") != ws.workspace_id
        or meta.get("nonce") != ws.nonce
        or meta.get("role") != role
        or type(meta.get("cursor_key")) is not str
        or not HEX32_RE.fullmatch(meta.get("cursor_key", ""))
    ):
        raise PaginationSafetyError("store authority metadata mismatch")
    if role == "stream":
        try:
            generation = int(meta.get("instance_generation", ""))
        except ValueError:
            raise PaginationSafetyError("store instance metadata mismatch") from None
        if (
            not INSTANCE_ID_RE.fullmatch(meta.get("server_instance_id", ""))
            or generation < 1
            or str(generation) != meta.get("instance_generation")
        ):
            raise PaginationSafetyError("store instance metadata mismatch")


def create_d25_workspace(
    owned_workspaces: list[Path] | None = None,
) -> tuple[lc.Workspace, dict[str, tuple[Path, str]], dict[str, Any], dict[str, Any]]:
    ws = d22.create_contract_workspace(owned_workspaces)
    try:
        anchors = d22.create_workspace_anchors(ws)
        cursor_key = os.urandom(16).hex()
        stream = _create_store(
            ws,
            "stream",
            cursor_key=cursor_key,
            server_instance_id="srv-instance-1",
            instance_generation=1,
        )
        receiver = _create_store(ws, "receiver", cursor_key=cursor_key)
    except BaseException:
        try:
            ws.cleanup()
        except Exception:
            pass
        raise
    return ws, anchors, stream, receiver


def _create_store(
    ws: lc.Workspace,
    role: str,
    *,
    cursor_key: str,
    server_instance_id: str | None = None,
    instance_generation: int | None = None,
) -> dict[str, Any]:
    workspace_ok(ws)
    if role not in STORE_ROLES:
        raise PaginationValidationError("store role invalid")
    if type(cursor_key) is not str or not HEX32_RE.fullmatch(cursor_key):
        raise PaginationValidationError("cursor key invalid")
    if role == "stream":
        if (
            type(server_instance_id) is not str
            or not INSTANCE_ID_RE.fullmatch(server_instance_id)
            or not _is_pos_int(instance_generation)
        ):
            raise PaginationValidationError("stream instance invalid")
    path = ws.work_root / f"{role}-{STORE_NAME}.sqlite3"
    target = cd.guard_direct_child_target(
        ws.root,
        ws.work_root,
        path,
        PaginationSafetyError,
        sidecar_suffixes=cd.SIDECAR_SUFFIXES,
    )
    try:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        raise PaginationSafetyError("cannot create synthetic store") from None
    os.close(fd)
    main_identity: tuple[int, int] | None = None
    try:
        st = os.lstat(target)
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise PaginationSafetyError("synthetic store alias unsafe")
        main_identity = (st.st_dev, st.st_ino)
        conn = sqlite3.connect(str(target), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.executescript(
                STREAM_SCHEMA_SQL if role == "stream" else RECEIVER_SCHEMA_SQL
            )
            conn.execute("BEGIN IMMEDIATE")
            meta = {
                "format": STORE_FORMAT,
                "format_version": STORE_FORMAT_VERSION,
                "schema_version": STORE_SCHEMA_VERSION,
                "workspace_id": ws.workspace_id,
                "nonce": ws.nonce,
                "role": role,
                "cursor_key": cursor_key,
            }
            if role == "stream":
                meta["server_instance_id"] = server_instance_id
                meta["instance_generation"] = str(instance_generation)
            conn.executemany(
                "INSERT INTO contract_meta(key,value) VALUES(?,?)",
                sorted(meta.items()),
            )
            conn.execute("COMMIT")
        finally:
            conn.close()
        work_st = os.lstat(ws.work_root)
        if stat.S_ISLNK(work_st.st_mode) or not stat.S_ISDIR(work_st.st_mode):
            raise PaginationSafetyError("workspace work directory unsafe")
        if not _guard_sidecars_none(target):
            raise PaginationSafetyError("synthetic store sidecar collision")
        handle = {
            "ws": ws,
            "name": STORE_NAME,
            "role": role,
            "path": target,
            "dir_identity": (work_st.st_dev, work_st.st_ino),
            "main_identity": main_identity,
            "token": object(),
        }
        with _STATE_LOCK:
            _STORE_REGISTRY[handle["token"]] = handle
        return handle
    except BaseException:
        if main_identity is not None:
            try:
                st = os.lstat(target)
                if (
                    stat.S_ISREG(st.st_mode)
                    and not stat.S_ISLNK(st.st_mode)
                    and (st.st_dev, st.st_ino) == main_identity
                ):
                    os.unlink(target)
            except OSError:
                pass
        raise


def guard_store(handle: Any) -> dict[str, Any]:
    if type(handle) is not dict:
        raise PaginationValidationError("bound store handle required")
    if set(handle) != STORE_HANDLE_KEYS:
        raise PaginationSafetyError("store handle fields invalid")
    ws = handle["ws"]
    opened = workspace_ok(ws)
    role = handle["role"]
    name = handle["name"]
    if role not in STORE_ROLES or name != STORE_NAME:
        raise PaginationSafetyError("store handle identity invalid")
    if handle["path"] != ws.work_root / f"{role}-{name}.sqlite3":
        raise PaginationSafetyError("store path mismatch")
    try:
        work_st = os.lstat(ws.work_root)
    except OSError:
        raise PaginationSafetyError("workspace work unavailable") from None
    if (
        stat.S_ISLNK(work_st.st_mode)
        or not stat.S_ISDIR(work_st.st_mode)
        or Path(os.path.realpath(ws.work_root)) != ws.work_root
        or (work_st.st_dev, work_st.st_ino) != handle["dir_identity"]
    ):
        raise PaginationSafetyError("workspace work identity unsafe")
    path = handle["path"]
    try:
        st = os.lstat(path)
    except OSError:
        raise PaginationSafetyError("synthetic store unavailable") from None
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
        or (st.st_dev, st.st_ino) != handle["main_identity"]
        or Path(os.path.realpath(path)) != path
        or not _guard_sidecars_guard(handle, path)
    ):
        raise PaginationSafetyError("synthetic store identity or alias unsafe")
    token = handle["token"]
    with _STATE_LOCK:
        registered = _STORE_REGISTRY.get(token)
    if type(token) is not object or registered is not handle:
        raise PaginationSafetyError("store handle not issued by this run")
    if opened.nonce != ws.nonce:
        raise PaginationSafetyError("workspace identity mismatch")
    return handle


def open_connection(handle: Any, *, timeout: float = 0.25) -> sqlite3.Connection:
    checked = guard_store(handle)
    if (
        type(timeout) not in (int, float)
        or isinstance(timeout, bool)
        or not math.isfinite(float(timeout))
        or timeout <= 0
        or timeout > 2.0
    ):
        raise PaginationValidationError("invalid connection timeout")
    try:
        conn = sqlite3.connect(
            checked["path"].as_uri() + "?mode=rw",
            uri=True,
            isolation_level=None,
            timeout=float(timeout),
        )
    except sqlite3.Error as exc:
        raise _sqlite_error(exc, "synthetic connection failed") from None
    busy_ms = max(1, int(round(float(timeout) * 1000)))
    try:
        conn.execute(f"PRAGMA busy_timeout={busy_ms}")
        busy_row = conn.execute("PRAGMA busy_timeout").fetchone()
        if (
            type(busy_row) is not tuple
            or len(busy_row) != 1
            or type(busy_row[0]) is not int
            or busy_row[0] != busy_ms
        ):
            raise PaginationSafetyError("synthetic store busy timeout mismatch")
        conn.execute("PRAGMA foreign_keys=ON")
        rows = conn.execute("PRAGMA database_list").fetchall()
        files = [
            row[2]
            for row in rows
            if type(row) is tuple and len(row) == 3 and row[1] == "main"
        ]
        if (
            len(files) != 1
            or type(files[0]) is not str
            or Path(os.path.abspath(files[0])) != checked["path"]
        ):
            raise PaginationSafetyError("connection not bound to synthetic store")
        mode = conn.execute("PRAGMA journal_mode").fetchone()
        if type(mode) is not tuple or len(mode) != 1 or str(mode[0]).lower() != "delete":
            raise PaginationSafetyError("synthetic store journal mode mismatch")
        _verify_store_meta(conn, checked)
        with _STATE_LOCK:
            _CONNECTION_REGISTRY[id(conn)] = (checked["token"], checked["path"], conn)
    except PaginationDrillError:
        try:
            conn.close()
        except sqlite3.Error:
            pass
        raise
    except sqlite3.Error as exc:
        try:
            conn.close()
        except sqlite3.Error:
            pass
        raise _sqlite_error(exc, "synthetic connection invalid") from None
    except (TypeError, ValueError, OSError):
        try:
            conn.close()
        except sqlite3.Error:
            pass
        raise PaginationSafetyError("synthetic connection invalid") from None
    return conn


def guard_connection(
    handle: Any, conn: Any, *, expected_role: str | None = None
) -> dict[str, Any]:
    checked = guard_store(handle)
    if not isinstance(conn, sqlite3.Connection):
        raise PaginationValidationError("controlled connection required")
    with _STATE_LOCK:
        entry = _CONNECTION_REGISTRY.get(id(conn))
    if (
        not isinstance(entry, tuple)
        or len(entry) != 3
        or entry[0] is not checked["token"]
        or entry[1] != checked["path"]
        or entry[2] is not conn
    ):
        raise PaginationSafetyError("connection not issued for this store")
    if expected_role is not None and checked["role"] != expected_role:
        raise PaginationValidationError("store role mismatch")
    try:
        rows = conn.execute("PRAGMA database_list").fetchall()
        files = [
            row[2]
            for row in rows
            if type(row) is tuple and len(row) == 3 and row[1] == "main"
        ]
        if (
            len(files) != 1
            or type(files[0]) is not str
            or Path(os.path.abspath(files[0])) != checked["path"]
        ):
            raise PaginationSafetyError("connection bound store mismatch")
        conn.execute("SELECT 1").fetchone()
        _verify_store_meta(conn, checked)
    except PaginationDrillError:
        raise
    except sqlite3.Error as exc:
        raise _sqlite_error(exc, "controlled connection invalid") from None
    except (TypeError, ValueError, UnicodeError):
        raise PaginationSafetyError("controlled connection invalid") from None
    return checked


def _require_idle_store_conn(
    handle: Any, conn: Any, expected_role: str
) -> dict[str, Any]:
    checked = guard_connection(handle, conn, expected_role=expected_role)
    if conn.in_transaction:
        raise PaginationSafetyError("connection must be idle")
    return checked


def close_connection(conn: sqlite3.Connection | None) -> None:
    if conn is None:
        return
    _clear_write_transaction(conn)
    with _STATE_LOCK:
        _CONNECTION_REGISTRY.pop(id(conn), None)
    try:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass
    try:
        conn.close()
    except sqlite3.Error:
        pass


def cleanup_store(handle: dict[str, Any] | None) -> bool:
    if handle is None:
        return True
    if type(handle) is not dict:
        return False
    token = handle.get("token")
    with _STATE_LOCK:
        open_conn = any(
            entry[0] is token for entry in _CONNECTION_REGISTRY.values()
        )
    if open_conn:
        return False
    try:
        checked = guard_store(handle)
    except PaginationDrillError:
        return False
    path = checked["path"]
    try:
        st = os.lstat(path)
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or (st.st_dev, st.st_ino) != checked["main_identity"]
            or not _guard_sidecars_none(path)
        ):
            return False
        os.unlink(path)
        cd.fsync_dir(path.parent)
    except OSError:
        return False
    with _STATE_LOCK:
        _STORE_REGISTRY.pop(token, None)
    return True


def _invoke_hook(fault_hook: Any | None, stage: str) -> None:
    if fault_hook is None:
        return
    try:
        fault_hook(stage)
    except KeyboardInterrupt:
        raise
    except BaseException:
        raise PaginationSafetyError("synthetic transaction aborted") from None


def _rollback_quietly(conn: sqlite3.Connection) -> None:
    try:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
    except sqlite3.Error:
        pass
    finally:
        _clear_write_transaction(conn)


def _clear_write_transaction(conn: sqlite3.Connection) -> None:
    with _STATE_LOCK:
        _WRITE_TX_REGISTRY.pop(id(conn), None)


def _register_write_transaction(conn: sqlite3.Connection) -> None:
    with _STATE_LOCK:
        entry = _CONNECTION_REGISTRY.get(id(conn))
        if (
            not isinstance(entry, tuple)
            or len(entry) != 3
            or entry[2] is not conn
            or id(conn) in _WRITE_TX_REGISTRY
        ):
            raise PaginationSafetyError("synthetic write transaction not registered")
        _WRITE_TX_REGISTRY[id(conn)] = {
            "conn_id": id(conn),
            "token": entry[0],
            "path": entry[1],
            "journal_identity": None,
        }


def _note_write_journal(conn: sqlite3.Connection) -> None:
    with _STATE_LOCK:
        record = _WRITE_TX_REGISTRY.get(id(conn))
        entry = _CONNECTION_REGISTRY.get(id(conn))
        if (
            record is None
            or not isinstance(entry, tuple)
            or len(entry) != 3
            or entry[2] is not conn
            or entry[0] is not record["token"]
            or entry[1] != record["path"]
        ):
            raise PaginationSafetyError("synthetic write journal not tracked")
        path = record["path"]
    try:
        main_st = os.lstat(path)
    except OSError:
        raise PaginationSafetyError("synthetic store unavailable") from None
    journal = Path(str(path) + "-journal")
    if not os.path.lexists(journal):
        with _STATE_LOCK:
            active = _WRITE_TX_REGISTRY.get(id(conn))
            if active is record:
                active["journal_identity"] = None
        return
    try:
        st = os.lstat(journal)
    except OSError:
        raise PaginationSafetyError("synthetic store journal unavailable") from None
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
        or st.st_uid != os.geteuid()
        or main_st.st_uid != os.geteuid()
        or st.st_dev != main_st.st_dev
        or journal.parent != path.parent
        or Path(os.path.realpath(journal.parent)) != path.parent
        or Path(os.path.realpath(journal)) != journal
    ):
        raise PaginationSafetyError("synthetic store journal unsafe")
    with _STATE_LOCK:
        active = _WRITE_TX_REGISTRY.get(id(conn))
        if active is not record:
            raise PaginationSafetyError("synthetic write transaction ended")
        active["journal_identity"] = (st.st_dev, st.st_ino)


def _commit_write_transaction(conn: sqlite3.Connection) -> None:
    conn.execute("COMMIT")
    _clear_write_transaction(conn)


def _begin_immediate(conn: sqlite3.Connection) -> None:
    # Single SQLite wait is bounded by this connection's PRAGMA busy_timeout
    # (from open_connection(timeout=...)); this loop adds a separate upper
    # retry budget BEGIN_RETRY_TOTAL_SECONDS checked between failed attempts.
    # A single attempt may still consume up to the connection timeout, so the
    # loop wall-clock bound is at most approximately budget + single-timeout.
    if conn.in_transaction:
        raise PaginationSafetyError("connection must be idle")
    started = time.monotonic()
    while True:
        try:
            conn.execute("BEGIN IMMEDIATE")
            try:
                _register_write_transaction(conn)
            except BaseException:
                _rollback_quietly(conn)
                raise
            return
        except sqlite3.Error as exc:
            code = getattr(exc, "sqlite_errorcode", None)
            name = getattr(exc, "sqlite_errorname", None)
            if code == sqlite3.SQLITE_BUSY and name == "SQLITE_BUSY":
                elapsed = time.monotonic() - started
                if elapsed >= BEGIN_RETRY_TOTAL_SECONDS:
                    raise PaginationBusyError(
                        "synthetic transaction retry budget exhausted"
                    ) from None
                sleep_for = min(0.01, BEGIN_RETRY_TOTAL_SECONDS - elapsed)
                if sleep_for > 0:
                    time.sleep(sleep_for)
                continue
            raise _sqlite_error(exc, "cannot begin synthetic transaction") from None


def _begin_read_transaction(conn: sqlite3.Connection) -> None:
    if conn.in_transaction:
        raise PaginationSafetyError("connection must be idle")
    try:
        conn.execute("BEGIN")
    except sqlite3.Error as exc:
        raise _sqlite_error(exc, "synthetic read transaction failed") from None


def _invoke_read_hook(read_hook: Callable[[str], Any] | None, stage: str) -> None:
    if read_hook is None:
        return
    try:
        read_hook(stage)
    except KeyboardInterrupt:
        raise
    except BaseException:
        raise PaginationSafetyError("synthetic read aborted") from None


def _store_meta(conn: sqlite3.Connection, key: str) -> str:
    try:
        row = conn.execute(
            "SELECT value FROM contract_meta WHERE key=?", (key,)
        ).fetchone()
    except sqlite3.Error as exc:
        raise _sqlite_error(exc, "store metadata unreadable") from None
    if row is None or type(row) is not tuple or len(row) != 1 or type(row[0]) is not str:
        raise PaginationSafetyError("store metadata missing")
    return row[0]


def _stream_instance(conn: sqlite3.Connection) -> tuple[str, int]:
    instance_id = _store_meta(conn, "server_instance_id")
    try:
        generation = int(_store_meta(conn, "instance_generation"))
    except ValueError:
        raise PaginationSafetyError("stream instance invalid") from None
    if not INSTANCE_ID_RE.fullmatch(instance_id) or generation < 1:
        raise PaginationSafetyError("stream instance invalid")
    return instance_id, generation


def _stream_state(
    conn: sqlite3.Connection,
    instance_id: str,
    context: dict[str, Any],
) -> tuple[int, int]:
    current_instance, current_generation = _stream_instance(conn)
    if current_instance != instance_id:
        raise PaginationSafetyError("stream instance invalid")
    try:
        row = conn.execute(
            "SELECT instance_generation,max_sequence_no,deletion_watermark "
            "FROM stream_streams WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=?",
            (
                instance_id,
                context["owner_id"],
                context["character_id"],
                context["pairing_id"],
                context["stream_scope"],
            ),
        ).fetchone()
    except sqlite3.Error as exc:
        raise _sqlite_error(exc, "stream state query failed") from None
    if row is None:
        return 0, 0
    if (
        type(row) is not tuple
        or len(row) != 3
        or not _is_pos_int(row[0])
        or row[0] != current_generation
        or not _is_nonneg_int(row[1])
        or not _is_nonneg_int(row[2])
        or row[1] > SQLITE_INT_MAX
        or row[2] > SQLITE_INT_MAX
        or row[2] > row[1]
    ):
        raise PaginationSafetyError("stream state invalid")
    return row[1], row[2]


def _validate_envelope(
    envelope: Any, context: dict[str, Any]
) -> tuple[_RequestError | None, dict[str, Any] | None]:
    try:
        if type(envelope) is not dict or set(envelope) != ENVELOPE_FIELDS:
            return _RequestError("schema_validation_failed", 400), None
        if (
            type(envelope["schema_version"]) is not str
            or not SCH_VERSION_RE.fullmatch(envelope["schema_version"])
            or type(envelope["event_id"]) is not str
            or not EVENT_ID_RE.fullmatch(envelope["event_id"])
            or envelope["event_type"] not in EVENT_TYPES
            or type(envelope["owner_id"]) is not str
            or type(envelope["character_id"]) is not str
            or not _is_nonneg_int(envelope["permission_version"])
            or not _is_utc(envelope["occurred_at"])
            or not _is_utc(envelope["received_at"])
            or not _is_hex64(envelope["payload_hash"])
        ):
            return _RequestError("schema_validation_failed", 400), None
        source = envelope["source"]
        if (
            type(source) is not dict
            or set(source) != {"principal_id", "instance_id"}
            or type(source["principal_id"]) is not str
            or not PRINCIPAL_RE.fullmatch(source["principal_id"])
            or type(source["instance_id"]) is not str
            or not SOURCE_INSTANCE_RE.fullmatch(source["instance_id"])
        ):
            return _RequestError("schema_validation_failed", 400), None
        if (
            envelope["owner_id"] != context["owner_id"]
            or envelope["character_id"] != context["character_id"]
        ):
            return _RequestError("permission_denied", 403), None
        payload = envelope["payload"]
        if type(payload) is not dict:
            return _RequestError("schema_validation_failed", 400), None
        if envelope["event_type"] == "entity.upsert":
            if set(payload) != {"entity_id", "version", "value"}:
                return _RequestError("schema_validation_failed", 400), None
            value = _validate_text_value(payload["value"])
            if value is None:
                return _RequestError("schema_validation_failed", 400), None
            state = "active"
        else:
            if set(payload) != {"entity_id", "version"}:
                return _RequestError("schema_validation_failed", 400), None
            value = ""
            state = "deleted"
        entity_id = payload["entity_id"]
        version = payload["version"]
        if (
            type(entity_id) is not str
            or not ENTITY_ID_RE.fullmatch(entity_id)
            or not _is_pos_int(version)
            or version > SQLITE_INT_MAX
        ):
            return _RequestError("schema_validation_failed", 400), None
        normalized_payload = (
            {"entity_id": entity_id, "version": version, "value": value}
            if state == "active"
            else {"entity_id": entity_id, "version": version}
        )
        payload_json = _canonical_bytes(normalized_payload).decode("utf-8")
        computed_hash = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        if computed_hash != envelope["payload_hash"]:
            return _RequestError("schema_validation_failed", 400), None
        return None, {
            "event_id": envelope["event_id"],
            "event_type": envelope["event_type"],
            "entity_id": entity_id,
            "version": version,
            "state": state,
            "value": value,
            "payload_json": payload_json,
            "payload_hash": computed_hash,
            "envelope": dict(envelope),
        }
    except PaginationDrillError:
        return _RequestError("schema_validation_failed", 400), None
    except (UnicodeError, RecursionError, ValueError, TypeError, KeyError):
        return _RequestError("schema_validation_failed", 400), None


def _append_event(
    stream_handle: dict[str, Any],
    stream_conn: sqlite3.Connection,
    context: dict[str, Any],
    *,
    event_type: str,
    entity_id: str,
    version: int,
    value: str | None = None,
    event_id: str | None = None,
    sequence_no: int | None = None,
    source_principal_id: str = "principal-alpha",
    source_instance_id: str = "source-01",
    permission_version: int = 1,
    write_hook: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    _require_idle_store_conn(stream_handle, stream_conn, "stream")
    auth = validate_context(context)
    try:
        _begin_immediate(stream_conn)
        instance_id, generation = _stream_instance(stream_conn)
        max_seq, _watermark = _stream_state(stream_conn, instance_id, auth)
        if sequence_no is None:
            sequence_no = max_seq + 1
        if not _is_pos_int(sequence_no) or sequence_no != max_seq + 1:
            raise PaginationValidationError("stream sequence must be contiguous")
        if event_id is None:
            event_id = "evt-" + hashlib.sha256(
                f"{instance_id}|{auth['owner_id']}|{auth['character_id']}|"
                f"{auth['pairing_id']}|{auth['stream_scope']}|{sequence_no}".encode(
                    "utf-8"
                )
            ).hexdigest()[:12]
        if event_type not in EVENT_TYPES:
            raise PaginationValidationError("event type invalid")
        raw_payload: dict[str, Any] = {
            "entity_id": entity_id,
            "version": version,
        }
        if event_type == "entity.upsert":
            if value is None:
                raise PaginationValidationError("upsert value required")
            raw_payload["value"] = value
        envelope = {
            "schema_version": "1.0",
            "event_id": event_id,
            "event_type": event_type,
            "source": {
                "principal_id": source_principal_id,
                "instance_id": source_instance_id,
            },
            "owner_id": auth["owner_id"],
            "character_id": auth["character_id"],
            "permission_version": permission_version,
            "occurred_at": SNAPSHOT_FIXED_TIME,
            "received_at": SNAPSHOT_FIXED_TIME,
            "payload": raw_payload,
            "payload_hash": "0" * 64,
        }
        payload_json = _canonical_bytes(
            {
                "entity_id": entity_id,
                "version": version,
                **({"value": value} if event_type == "entity.upsert" else {}),
            }
        ).decode("utf-8")
        envelope["payload_hash"] = hashlib.sha256(
            payload_json.encode("utf-8")
        ).hexdigest()
        error, info = _validate_envelope(envelope, auth)
        if error is not None or info is None:
            raise PaginationValidationError("synthetic event invalid")
        global_identities = stream_conn.execute(
            "SELECT DISTINCT event_type,payload_hash FROM stream_event_identities "
            "WHERE event_id=?",
            (event_id,),
        ).fetchall()
        if any(
            type(row) is not tuple
            or len(row) != 2
            or row[0] != event_type
            or row[1] != info["payload_hash"]
            for row in global_identities
        ):
            raise PaginationValidationError("authoritative stream event identity conflict")
        current_identity = stream_conn.execute(
            "SELECT event_type,payload_hash FROM stream_event_identities WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id=?",
            (
                instance_id,
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
                event_id,
            ),
        ).fetchone()
        if current_identity is None:
            identity_count = stream_conn.execute(
                "SELECT COUNT(*) FROM stream_event_identities WHERE "
                "server_instance_id=? AND owner_id=? AND character_id=? "
                "AND pairing_id=? AND stream_scope=?",
                (
                    instance_id,
                    auth["owner_id"],
                    auth["character_id"],
                    auth["pairing_id"],
                    auth["stream_scope"],
                ),
            ).fetchone()
            if (
                identity_count is None
                or type(identity_count) is not tuple
                or len(identity_count) != 1
                or not _is_nonneg_int(identity_count[0])
                or identity_count[0] >= MAX_SNAPSHOT_LEDGER
            ):
                raise PaginationValidationError("synthetic event identity bound exceeded")
        _ensure_stream_audit_before_write(stream_conn, instance_id, generation, auth)
        stream_conn.execute(
            "INSERT INTO stream_event_identities(server_instance_id,owner_id,"
            "character_id,pairing_id,stream_scope,event_id,event_type,"
            "payload_hash,sequence_no) VALUES(?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(server_instance_id,owner_id,character_id,pairing_id,"
            "stream_scope,event_id) DO NOTHING",
            (
                instance_id,
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
                event_id,
                event_type,
                info["payload_hash"],
                sequence_no,
            ),
        )
        stream_conn.execute(
            "INSERT INTO stream_events(server_instance_id,owner_id,character_id,"
            "pairing_id,stream_scope,sequence_no,event_id,event_type,"
            "source_principal_id,source_instance_id,permission_version,"
            "occurred_at,received_at,payload_json,payload_hash) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                instance_id,
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
                sequence_no,
                event_id,
                event_type,
                source_principal_id,
                source_instance_id,
                permission_version,
                SNAPSHOT_FIXED_TIME,
                SNAPSHOT_FIXED_TIME,
                info["payload_json"],
                info["payload_hash"],
            ),
        )
        stream_conn.execute(
            "INSERT INTO stream_streams(server_instance_id,instance_generation,"
            "owner_id,character_id,pairing_id,stream_scope,max_sequence_no,"
            "deletion_watermark) VALUES(?,?,?,?,?,?,?,?) "
            "ON CONFLICT(server_instance_id,owner_id,character_id,pairing_id,stream_scope) "
            "DO UPDATE SET max_sequence_no=excluded.max_sequence_no,"
            "instance_generation=excluded.instance_generation",
            (
                instance_id,
                generation,
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
                sequence_no,
                _watermark,
            ),
        )
        # Update authoritative synthetic snapshot state (stale events ignored).
        entity_row = stream_conn.execute(
            "SELECT version,state FROM stream_snapshot_entities "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id=?",
            (
                instance_id,
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
                entity_id,
            ),
        ).fetchone()
        should_apply = False
        if entity_row is None:
            should_apply = True
        else:
            cur_version, cur_state = entity_row[0], entity_row[1]
            if version > cur_version and not (
                cur_state == "deleted" and info["state"] == "active"
            ):
                should_apply = True
        if should_apply:
            stream_conn.execute(
                "INSERT INTO stream_snapshot_entities(server_instance_id,owner_id,"
                "character_id,pairing_id,stream_scope,entity_id,version,state,value,"
                "last_event_id,last_sequence_no,last_event_type,last_payload_hash) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(server_instance_id,owner_id,character_id,pairing_id,"
                "stream_scope,entity_id) DO UPDATE SET version=excluded.version,"
                "state=excluded.state,value=excluded.value,"
                "last_event_id=excluded.last_event_id,"
                "last_sequence_no=excluded.last_sequence_no,"
                "last_event_type=excluded.last_event_type,"
                "last_payload_hash=excluded.last_payload_hash",
                (
                    instance_id,
                    auth["owner_id"],
                    auth["character_id"],
                    auth["pairing_id"],
                    auth["stream_scope"],
                    entity_id,
                    version,
                    info["state"],
                    info["value"],
                    event_id,
                    sequence_no,
                    event_type,
                    info["payload_hash"],
                ),
            )
        _refresh_stream_audit_checkpoint(stream_conn, instance_id, generation, auth)
        _note_write_journal(stream_conn)
        _invoke_hook(write_hook, "before_commit")
        _commit_write_transaction(stream_conn)
        return envelope
    except KeyboardInterrupt:
        _rollback_quietly(stream_conn)
        raise
    except PaginationDrillError:
        _rollback_quietly(stream_conn)
        raise
    except sqlite3.Error as exc:
        _rollback_quietly(stream_conn)
        raise _sqlite_error(exc, "synthetic stream fixture write failed") from None
    except _RequestError:
        _rollback_quietly(stream_conn)
        raise PaginationSafetyError("synthetic stream audit failed") from None
    except BaseException:
        _rollback_quietly(stream_conn)
        raise PaginationSafetyError("synthetic stream write failed") from None


def append_event(
    stream_handle: dict[str, Any],
    stream_conn: sqlite3.Connection,
    context: dict[str, Any],
    *,
    event_type: str,
    entity_id: str,
    version: int,
    value: str | None = None,
    event_id: str | None = None,
    sequence_no: int | None = None,
    write_hook: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    return _append_event(
        stream_handle,
        stream_conn,
        context,
        event_type=event_type,
        entity_id=entity_id,
        version=version,
        value=value,
        event_id=event_id,
        sequence_no=sequence_no,
        write_hook=write_hook,
    )


def set_deletion_watermark(
    stream_handle: dict[str, Any],
    stream_conn: sqlite3.Connection,
    context: dict[str, Any],
    watermark: int,
    *,
    purge_events: bool = True,
    write_hook: Callable[[str], Any] | None = None,
) -> int:
    _require_idle_store_conn(stream_handle, stream_conn, "stream")
    auth = validate_context(context)
    if not _is_nonneg_int(watermark):
        raise PaginationValidationError("deletion watermark invalid")
    try:
        _begin_immediate(stream_conn)
        instance_id, generation = _stream_instance(stream_conn)
        max_seq, current = _stream_state(stream_conn, instance_id, auth)
        if watermark < current or watermark > max_seq:
            raise PaginationValidationError("deletion watermark discontinuity")
        _ensure_stream_audit_before_write(stream_conn, instance_id, generation, auth)
        stream_conn.execute(
            "UPDATE stream_streams SET deletion_watermark=? "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=?",
            (
                watermark,
                instance_id,
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
            ),
        )
        if purge_events:
            stream_conn.execute(
                "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no<=?",
                (
                    instance_id,
                    auth["owner_id"],
                    auth["character_id"],
                    auth["pairing_id"],
                    auth["stream_scope"],
                    watermark,
                ),
            )
        _refresh_stream_audit_checkpoint(stream_conn, instance_id, generation, auth)
        _note_write_journal(stream_conn)
        _invoke_hook(write_hook, "before_commit")
        _commit_write_transaction(stream_conn)
        return watermark
    except KeyboardInterrupt:
        _rollback_quietly(stream_conn)
        raise
    except PaginationDrillError:
        _rollback_quietly(stream_conn)
        raise
    except sqlite3.Error as exc:
        _rollback_quietly(stream_conn)
        raise _sqlite_error(exc, "synthetic watermark fixture write failed") from None
    except _RequestError:
        _rollback_quietly(stream_conn)
        raise PaginationSafetyError("synthetic stream audit failed") from None
    except BaseException:
        _rollback_quietly(stream_conn)
        raise PaginationSafetyError("synthetic stream write failed") from None


def rotate_server_instance(
    stream_handle: dict[str, Any],
    stream_conn: sqlite3.Connection,
    new_instance_id: str,
    *,
    write_hook: Callable[[str], Any] | None = None,
) -> int:
    _require_idle_store_conn(stream_handle, stream_conn, "stream")
    if type(new_instance_id) is not str or not INSTANCE_ID_RE.fullmatch(new_instance_id):
        raise PaginationValidationError("server instance id invalid")
    try:
        _begin_immediate(stream_conn)
        _instance_id, generation = _stream_instance(stream_conn)
        new_generation = generation + 1
        stream_conn.execute(
            "UPDATE contract_meta SET value=? WHERE key='server_instance_id'",
            (new_instance_id,),
        )
        stream_conn.execute(
            "UPDATE contract_meta SET value=? WHERE key='instance_generation'",
            (str(new_generation),),
        )
        _note_write_journal(stream_conn)
        _invoke_hook(write_hook, "before_commit")
        _commit_write_transaction(stream_conn)
        return new_generation
    except KeyboardInterrupt:
        _rollback_quietly(stream_conn)
        raise
    except PaginationDrillError:
        _rollback_quietly(stream_conn)
        raise
    except sqlite3.Error as exc:
        _rollback_quietly(stream_conn)
        raise _sqlite_error(exc, "synthetic instance rotation failed") from None


def _stream_row_to_envelope(
    row: tuple[Any, ...], context: dict[str, Any]
) -> tuple[_RequestError | None, dict[str, Any] | None]:
    if type(row) is not tuple or len(row) != 10:
        return _RequestError("schema_validation_failed", 400), None
    (
        sequence_no,
        event_id,
        event_type,
        source_principal_id,
        source_instance_id,
        permission_version,
        occurred_at,
        received_at,
        payload_json,
        payload_hash,
    ) = row
    if (
        not _is_pos_int(sequence_no)
        or type(payload_json) is not str
        or not _is_hex64(payload_hash)
    ):
        return _RequestError("schema_validation_failed", 400), None
    try:
        payload = cd.strict_json_loads(payload_json)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        return _RequestError("schema_validation_failed", 400), None
    envelope = {
        "schema_version": "1.0",
        "event_id": event_id,
        "event_type": event_type,
        "source": {
            "principal_id": source_principal_id,
            "instance_id": source_instance_id,
        },
        "owner_id": context["owner_id"],
        "character_id": context["character_id"],
        "permission_version": permission_version,
        "occurred_at": occurred_at,
        "received_at": received_at,
        "payload": payload,
        "payload_hash": payload_hash,
    }
    error, info = _validate_envelope(envelope, context)
    if error is not None or info is None:
        return error or _RequestError("schema_validation_failed", 400), None
    if info["payload_json"] != payload_json:
        return _RequestError("schema_validation_failed", 400), None
    return None, {"sequence_no": sequence_no, "envelope": envelope}


def _audit_error() -> _RequestError:
    return _RequestError("schema_validation_failed", 400, False)


def _normalize_audit_entities(
    rows: list[tuple[Any, ...]], ledger_by_id: dict[str, dict[str, Any]], max_seq: int
) -> list[dict[str, Any]]:
    if len(rows) > MAX_SNAPSHOT_ENTITIES:
        raise _RequestError("payload_too_large", 413, False)
    entities: list[dict[str, Any]] = []
    seen_events: set[str] = set()
    previous_id: str | None = None
    for row in rows:
        if type(row) is not tuple or len(row) != 8:
            raise _audit_error()
        (
            entity_id,
            version,
            state,
            value,
            last_event_id,
            last_sequence_no,
            last_event_type,
            last_payload_hash,
        ) = row
        if (
            type(entity_id) is not str
            or not ENTITY_ID_RE.fullmatch(entity_id)
            or (previous_id is not None and entity_id <= previous_id)
            or not _is_pos_int(version)
            or version > SQLITE_INT_MAX
            or state not in ("active", "deleted")
            or type(value) is not str
            or type(last_event_id) is not str
            or not EVENT_ID_RE.fullmatch(last_event_id)
            or not _is_pos_int(last_sequence_no)
            or last_sequence_no > max_seq
            or last_event_type not in EVENT_TYPES
            or not _is_hex64(last_payload_hash)
            or last_event_id in seen_events
        ):
            raise _audit_error()
        if state == "active":
            normalized = _validate_text_value(value)
            if normalized is None or normalized != value or last_event_type != "entity.upsert":
                raise _audit_error()
        elif value != "" or last_event_type != "entity.deleted":
            raise _audit_error()
        expected_payload = {"entity_id": entity_id, "version": version}
        if state == "active":
            expected_payload["value"] = value
        if _payload_hash(expected_payload) != last_payload_hash:
            raise _audit_error()
        ledger_entry = ledger_by_id.get(last_event_id)
        if (
            ledger_entry is None
            or ledger_entry["event_type"] != last_event_type
            or ledger_entry["payload_hash"] != last_payload_hash
            or ledger_entry["sequence_no"] != last_sequence_no
        ):
            raise _audit_error()
        seen_events.add(last_event_id)
        previous_id = entity_id
        entities.append(
            {
                "entity_id": entity_id,
                "version": version,
                "state": state,
                "value": value,
                "last_event_id": last_event_id,
                "last_sequence_no": last_sequence_no,
                "last_event_type": last_event_type,
                "last_payload_hash": last_payload_hash,
            }
        )
    return entities


def _audit_stream_rows(
    conn: sqlite3.Connection,
    instance_id: str,
    generation: int,
    auth: dict[str, Any],
    max_seq: int,
    watermark: int,
    entity_rows: list[tuple[Any, ...]],
    ledger_rows: list[tuple[Any, ...]],
    event_rows: list[tuple[Any, ...]],
    *,
    verify_checkpoint: bool,
) -> dict[str, Any]:
    if not _is_nonneg_int(max_seq) or not _is_nonneg_int(watermark):
        raise _audit_error()
    if max_seq > SQLITE_INT_MAX or watermark > SQLITE_INT_MAX:
        raise _RequestError("payload_too_large", 413, False)
    if watermark > max_seq:
        raise _audit_error()
    raw_ledger: list[dict[str, Any]] = []
    for row in ledger_rows:
        if type(row) is not tuple or len(row) != 4:
            raise _audit_error()
        raw_ledger.append(
            {
                "event_id": row[0],
                "event_type": row[1],
                "payload_hash": row[2],
                "sequence_no": row[3],
            }
        )
    ledger = _parse_ledger(raw_ledger, max_seq)
    if ledger is None:
        raise _RequestError("payload_too_large", 413, False)
    ledger_by_id = {entry["event_id"]: entry for entry in ledger}
    retained: list[dict[str, Any]] = []
    retained_rows: list[tuple[Any, ...]] = []
    previous_seq = 0
    for row in event_rows:
        if type(row) is not tuple or len(row) != 10:
            raise _audit_error()
        sequence_no, event_id, event_type = row[0], row[1], row[2]
        payload_hash = row[9]
        if not _is_pos_int(sequence_no):
            raise _audit_error()
        if sequence_no > SQLITE_INT_MAX:
            raise _RequestError("payload_too_large", 413, False)
        if sequence_no <= previous_seq or sequence_no > max_seq:
            raise _audit_error()
        previous_seq = sequence_no
        entry = ledger_by_id.get(event_id)
        if (
            entry is None
            or entry["event_type"] != event_type
            or entry["payload_hash"] != payload_hash
        ):
            raise _RequestError("event_conflict", 409, False)
        error, item = _stream_row_to_envelope(row, auth)
        if error is not None or item is None:
            raise _audit_error()
        if entry["sequence_no"] > sequence_no:
            raise _audit_error()
        retained.append(
            {
                "sequence_no": sequence_no,
                "event_id": event_id,
                "event_type": event_type,
                "source_principal_id": row[3],
                "source_instance_id": row[4],
                "permission_version": row[5],
                "occurred_at": row[6],
                "received_at": row[7],
                "payload_hash": payload_hash,
            }
        )
        retained_rows.append(row)
    entities = _normalize_audit_entities(entity_rows, ledger_by_id, max_seq)
    retained_by_seq = {entry["sequence_no"]: entry for entry in retained}
    tail_count = 0
    for entry in retained:
        sequence_no = entry["sequence_no"]
        if sequence_no > watermark:
            if sequence_no != watermark + 1 + tail_count:
                raise _audit_error()
            tail_count += 1
    if tail_count != max_seq - watermark:
        raise _audit_error()
    if watermark == 0:
        expected_ledger: list[dict[str, Any]] = []
        seen: dict[str, dict[str, Any]] = {}
        for entry in retained:
            event_id = entry["event_id"]
            prior = seen.get(event_id)
            if prior is not None:
                if (
                    prior["event_type"] != entry["event_type"]
                    or prior["payload_hash"] != entry["payload_hash"]
                ):
                    raise _RequestError("event_conflict", 409, False)
                continue
            normalized = {
                key: entry[key]
                for key in ("event_id", "event_type", "payload_hash", "sequence_no")
            }
            seen[event_id] = normalized
            expected_ledger.append(normalized)
        if expected_ledger != ledger:
            raise _audit_error()
        derived: dict[str, dict[str, Any]] = {}
        for row, entry in zip(retained_rows, retained):
            error, item = _stream_row_to_envelope(row, auth)
            if error is not None or item is None:
                raise _audit_error()
            payload = item["envelope"]["payload"]
            entity_id = payload["entity_id"]
            version = payload["version"]
            state = "active" if entry["event_type"] == "entity.upsert" else "deleted"
            value = payload["value"] if state == "active" else ""
            current = derived.get(entity_id)
            should_apply = current is None or (
                version > current["version"]
                and not (current["state"] == "deleted" and state == "active")
            )
            if should_apply:
                derived[entity_id] = {
                    "entity_id": entity_id,
                    "version": version,
                    "state": state,
                    "value": value,
                    "last_event_id": entry["event_id"],
                    "last_sequence_no": entry["sequence_no"],
                    "last_event_type": entry["event_type"],
                    "last_payload_hash": entry["payload_hash"],
                }
        if [derived[key] for key in sorted(derived)] != entities:
            raise _audit_error()
    else:
        for entry in ledger:
            if entry["sequence_no"] > watermark:
                retained_entry = retained_by_seq.get(entry["sequence_no"])
                if (
                    retained_entry is None
                    or retained_entry["event_id"] != entry["event_id"]
                    or retained_entry["event_type"] != entry["event_type"]
                    or retained_entry["payload_hash"] != entry["payload_hash"]
                ):
                    raise _audit_error()
            else:
                retained_entry = retained_by_seq.get(entry["sequence_no"])
                if retained_entry is not None and (
                    retained_entry["event_id"] != entry["event_id"]
                    or retained_entry["event_type"] != entry["event_type"]
                    or retained_entry["payload_hash"] != entry["payload_hash"]
                ):
                    raise _audit_error()
    body = {
        "audit_version": AUDIT_VERSION,
        "server_instance_id": instance_id,
        "instance_generation": generation,
        "owner_id": auth["owner_id"],
        "character_id": auth["character_id"],
        "pairing_id": auth["pairing_id"],
        "stream_scope": auth["stream_scope"],
        "max_sequence_no": max_seq,
        "deletion_watermark": watermark,
        "event_ledger": ledger,
        "retained_events": retained,
        "entities": entities,
    }
    digest = hashlib.sha256(_canonical_bytes(body)).hexdigest()
    checkpoint_exists = False
    if verify_checkpoint:
        checkpoint_rows = conn.execute(
            "SELECT instance_generation,audit_version,max_sequence_no,"
            "deletion_watermark,digest,identity_count,retained_event_count,"
            "entity_count FROM stream_audit_checkpoints "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=?",
            (
                instance_id,
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
            ),
        ).fetchall()
        if len(checkpoint_rows) > 1:
            raise _audit_error()
        empty_state = (
            max_seq == 0
            and watermark == 0
            and not ledger
            and not retained
            and not entities
        )
        if checkpoint_rows:
            row = checkpoint_rows[0]
            if (
                type(row) is not tuple
                or len(row) != 8
                or type(row[0]) is not int
                or row[0] != generation
                or type(row[1]) is not str
                or row[1] != AUDIT_VERSION
                or type(row[2]) is not int
                or row[2] != max_seq
                or type(row[3]) is not int
                or row[3] != watermark
                or type(row[4]) is not str
                or row[4] != digest
                or type(row[5]) is not int
                or row[5] != len(ledger)
                or type(row[6]) is not int
                or row[6] != len(retained)
                or type(row[7]) is not int
                or row[7] != len(entities)
            ):
                raise _audit_error()
            checkpoint_exists = True
        elif not empty_state:
            raise _audit_error()
    return {
        "ledger": ledger,
        "entities": entities,
        "retained": retained,
        "digest": digest,
        "max_sequence_no": max_seq,
        "deletion_watermark": watermark,
        "checkpoint_exists": checkpoint_exists,
    }


def _query_stream_audit_rows(
    conn: sqlite3.Connection, instance_id: str, auth: dict[str, Any]
) -> tuple[list[Any], list[Any], list[Any]]:
    params = (
        instance_id,
        auth["owner_id"],
        auth["character_id"],
        auth["pairing_id"],
        auth["stream_scope"],
    )
    entity_rows = conn.execute(
        "SELECT entity_id,version,state,value,last_event_id,last_sequence_no,"
        "last_event_type,last_payload_hash FROM stream_snapshot_entities "
        "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
        "AND pairing_id=? AND stream_scope=? ORDER BY entity_id",
        params,
    ).fetchall()
    ledger_rows = conn.execute(
        "SELECT event_id,event_type,payload_hash,sequence_no FROM "
        "stream_event_identities WHERE server_instance_id=? AND owner_id=? "
        "AND character_id=? AND pairing_id=? AND stream_scope=? "
        "ORDER BY sequence_no,event_id",
        params,
    ).fetchall()
    event_rows = conn.execute(
        "SELECT sequence_no,event_id,event_type,source_principal_id,"
        "source_instance_id,permission_version,occurred_at,received_at,"
        "payload_json,payload_hash FROM stream_events WHERE "
        "server_instance_id=? AND owner_id=? AND character_id=? "
        "AND pairing_id=? AND stream_scope=? ORDER BY sequence_no",
        params,
    ).fetchall()
    return entity_rows, ledger_rows, event_rows


def _audit_stream_transaction(
    conn: sqlite3.Connection,
    instance_id: str,
    generation: int,
    auth: dict[str, Any],
    *,
    verify_checkpoint: bool,
) -> dict[str, Any]:
    max_seq, watermark = _stream_state(conn, instance_id, auth)
    entity_rows, ledger_rows, event_rows = _query_stream_audit_rows(
        conn, instance_id, auth
    )
    return _audit_stream_rows(
        conn,
        instance_id,
        generation,
        auth,
        max_seq,
        watermark,
        entity_rows,
        ledger_rows,
        event_rows,
        verify_checkpoint=verify_checkpoint,
    )


def _ensure_stream_audit_before_write(
    conn: sqlite3.Connection, instance_id: str, generation: int, auth: dict[str, Any]
) -> None:
    try:
        _audit_stream_transaction(
            conn, instance_id, generation, auth, verify_checkpoint=True
        )
    except _RequestError:
        raise PaginationSafetyError("synthetic stream audit failed") from None


def _refresh_stream_audit_checkpoint(
    conn: sqlite3.Connection, instance_id: str, generation: int, auth: dict[str, Any]
) -> None:
    try:
        audit = _audit_stream_transaction(
            conn, instance_id, generation, auth, verify_checkpoint=False
        )
    except _RequestError:
        raise PaginationSafetyError("synthetic stream audit failed") from None
    conn.execute(
        "INSERT INTO stream_audit_checkpoints(server_instance_id,owner_id,"
        "character_id,pairing_id,stream_scope,instance_generation,audit_version,"
        "max_sequence_no,deletion_watermark,digest,identity_count,"
        "retained_event_count,entity_count) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(server_instance_id,owner_id,character_id,pairing_id,"
        "stream_scope) DO UPDATE SET instance_generation=excluded.instance_generation,"
        "audit_version=excluded.audit_version,max_sequence_no=excluded.max_sequence_no,"
        "deletion_watermark=excluded.deletion_watermark,digest=excluded.digest,"
        "identity_count=excluded.identity_count,"
        "retained_event_count=excluded.retained_event_count,"
        "entity_count=excluded.entity_count",
        (
            instance_id,
            auth["owner_id"],
            auth["character_id"],
            auth["pairing_id"],
            auth["stream_scope"],
            generation,
            AUDIT_VERSION,
            audit["max_sequence_no"],
            audit["deletion_watermark"],
            audit["digest"],
            len(audit["ledger"]),
            len(audit["retained"]),
            len(audit["entities"]),
        ),
    )


def _page_from_audited_rows(
    cursor_key: str,
    auth: dict[str, Any],
    instance_id: str,
    generation: int,
    watermark: int,
    event_rows: list[tuple[Any, ...]],
    after_seq: int,
    page_size: int,
    max_seq: int,
) -> dict[str, Any]:
    page_rows: list[tuple[Any, ...]] = []
    for row in event_rows:
        if row[0] > after_seq:
            page_rows.append(row)
            if len(page_rows) > page_size:
                break
    expected = after_seq + 1
    items: list[dict[str, Any]] = []
    for row in page_rows[:page_size]:
        if type(row) is not tuple or len(row) != 10 or row[0] != expected:
            raise _resync_error()
        error, item = _stream_row_to_envelope(row, auth)
        if error is not None or item is None:
            raise _resync_error()
        items.append(item)
        expected += 1
    if len(page_rows) <= page_size:
        if not items and after_seq < max_seq:
            raise _resync_error()
        if items and items[-1]["sequence_no"] < max_seq:
            raise _resync_error()
    if not items and after_seq != max_seq:
        raise _resync_error()
    next_after = items[-1]["sequence_no"] if items else after_seq
    next_cursor = _encode_cursor(
        cursor_key,
        auth,
        instance_id,
        generation,
        next_after,
        watermark,
    )
    page = {
        "ok": True,
        "code": "ok",
        "http_status": 200,
        "retryable": False,
        "server_instance_id": instance_id,
        "instance_generation": generation,
        "events": items,
        "next_cursor": next_cursor,
        "has_more": len(page_rows) > page_size,
        "page_size": page_size,
        "deletion_watermark": watermark,
    }
    page["page_binding"] = _page_binding(cursor_key, auth, page)
    return page


def fetch_page(
    stream_handle: dict[str, Any],
    stream_conn: sqlite3.Connection,
    context: Any,
    *,
    cursor: Any = None,
    page_size: int = MAX_PAGE_SIZE_DEFAULT,
    read_hook: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    _require_idle_store_conn(stream_handle, stream_conn, "stream")
    try:
        auth = validate_context(context)
        if (
            type(page_size) is not int
            or isinstance(page_size, bool)
            or page_size < 1
            or page_size > MAX_PAGE_SIZE
        ):
            raise _RequestError("invalid_request", 400, False)
    except _RequestError as exc:
        return _error_result(exc)
    try:
        _begin_read_transaction(stream_conn)
        cursor_key = _store_meta(stream_conn, "cursor_key")
        _invoke_read_hook(read_hook, "after_cursor_key")
        instance_id, generation = _stream_instance(stream_conn)
        _invoke_read_hook(read_hook, "after_instance")
        max_seq, watermark = _stream_state(stream_conn, instance_id, auth)
        _invoke_read_hook(read_hook, "after_state")
        if cursor is None:
            if watermark > 0:
                return _snapshot_required_error()
            after_seq = 0
        else:
            decoded = _decode_cursor(cursor, cursor_key)
            if decoded is None:
                return _snapshot_required_error()
            if not _cursor_binding_matches(
                decoded,
                auth,
                server_instance_id=instance_id,
                instance_generation=generation,
            ):
                return _snapshot_required_error()
            if (
                decoded["deletion_watermark"] != watermark
                or decoded["after_sequence_no"] < watermark
                or decoded["after_sequence_no"] > max_seq
            ):
                return _snapshot_required_error()
            after_seq = decoded["after_sequence_no"]
        try:
            entity_rows, ledger_rows, event_rows = _query_stream_audit_rows(
                stream_conn, instance_id, auth
            )
        except sqlite3.Error as exc:
            raise _sqlite_error(exc, "stream page query failed") from None
        _invoke_read_hook(read_hook, "after_events")
        try:
            _audit_stream_rows(
                stream_conn,
                instance_id,
                generation,
                auth,
                max_seq,
                watermark,
                entity_rows,
                ledger_rows,
                event_rows,
                verify_checkpoint=True,
            )
        except _RequestError:
            return _snapshot_required_error()
        try:
            page = _page_from_audited_rows(
                cursor_key,
                auth,
                instance_id,
                generation,
                watermark,
                event_rows,
                after_seq,
                page_size,
                max_seq,
            )
        except _RequestError:
            return _snapshot_required_error()
        _invoke_read_hook(read_hook, "before_return")
        return page
    except KeyboardInterrupt:
        _rollback_quietly(stream_conn)
        raise
    except PaginationDrillError:
        _rollback_quietly(stream_conn)
        raise
    except sqlite3.Error as exc:
        _rollback_quietly(stream_conn)
        raise _sqlite_error(exc, "stream page read failed") from None
    finally:
        if stream_conn.in_transaction:
            _rollback_quietly(stream_conn)


def fetch_page_batch(
    stream_handle: dict[str, Any],
    stream_conn: sqlite3.Connection,
    context: Any,
    *,
    cursor: Any = None,
    page_size: int = MAX_PAGE_SIZE_DEFAULT,
    max_pages: int = MAX_BATCH_PAGES,
    read_hook: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    _require_idle_store_conn(stream_handle, stream_conn, "stream")
    try:
        auth = validate_context(context)
        if (
            type(page_size) is not int
            or isinstance(page_size, bool)
            or page_size < 1
            or page_size > MAX_PAGE_SIZE
        ):
            raise _RequestError("invalid_request", 400, False)
        if (
            type(max_pages) is not int
            or isinstance(max_pages, bool)
            or max_pages < 1
            or max_pages > MAX_BATCH_PAGES
        ):
            raise _RequestError("invalid_request", 400, False)
    except _RequestError as exc:
        return _error_result(exc)
    try:
        _begin_read_transaction(stream_conn)
        cursor_key = _store_meta(stream_conn, "cursor_key")
        _invoke_read_hook(read_hook, "after_cursor_key")
        instance_id, generation = _stream_instance(stream_conn)
        _invoke_read_hook(read_hook, "after_instance")
        max_seq, watermark = _stream_state(stream_conn, instance_id, auth)
        _invoke_read_hook(read_hook, "after_state")
        if cursor is None:
            if watermark > 0:
                return _snapshot_required_error()
            after_seq = 0
        else:
            decoded = _decode_cursor(cursor, cursor_key)
            if decoded is None:
                return _snapshot_required_error()
            if not _cursor_binding_matches(
                decoded,
                auth,
                server_instance_id=instance_id,
                instance_generation=generation,
            ):
                return _snapshot_required_error()
            if (
                decoded["deletion_watermark"] != watermark
                or decoded["after_sequence_no"] < watermark
                or decoded["after_sequence_no"] > max_seq
            ):
                return _snapshot_required_error()
            after_seq = decoded["after_sequence_no"]
        try:
            entity_rows, ledger_rows, event_rows = _query_stream_audit_rows(
                stream_conn, instance_id, auth
            )
        except sqlite3.Error as exc:
            raise _sqlite_error(exc, "stream page batch query failed") from None
        _invoke_read_hook(read_hook, "after_events")
        try:
            _audit_stream_rows(
                stream_conn,
                instance_id,
                generation,
                auth,
                max_seq,
                watermark,
                entity_rows,
                ledger_rows,
                event_rows,
                verify_checkpoint=True,
            )
        except _RequestError:
            return _snapshot_required_error()
        pages: list[dict[str, Any]] = []
        next_after = after_seq
        while len(pages) < max_pages:
            try:
                page = _page_from_audited_rows(
                    cursor_key,
                    auth,
                    instance_id,
                    generation,
                    watermark,
                    event_rows,
                    next_after,
                    page_size,
                    max_seq,
                )
            except _RequestError:
                return _snapshot_required_error()
            pages.append(page)
            if not page["has_more"]:
                break
            if page["events"]:
                next_after = page["events"][-1]["sequence_no"]
            else:
                break
        _invoke_read_hook(read_hook, "before_return")
        return {
            "ok": True,
            "code": "ok",
            "http_status": 200,
            "retryable": False,
            "server_instance_id": instance_id,
            "instance_generation": generation,
            "page_size": page_size,
            "max_pages": max_pages,
            "pages": pages,
            "has_more": bool(pages) and pages[-1]["has_more"],
            "next_cursor": pages[-1]["next_cursor"],
        }
    except KeyboardInterrupt:
        _rollback_quietly(stream_conn)
        raise
    except PaginationDrillError:
        _rollback_quietly(stream_conn)
        raise
    except sqlite3.Error as exc:
        _rollback_quietly(stream_conn)
        raise _sqlite_error(exc, "stream page batch read failed") from None
    except BaseException:
        _rollback_quietly(stream_conn)
        raise PaginationSafetyError("synthetic page batch aborted") from None
    finally:
        if stream_conn.in_transaction:
            _rollback_quietly(stream_conn)


def _snapshot_digest(cursor_key: str, body: dict[str, Any]) -> str:
    canonical = _canonical_bytes(body)
    return hashlib.sha256(
        cursor_key.encode("utf-8") + b"|" + canonical
    ).hexdigest()


def fetch_snapshot(
    stream_handle: dict[str, Any],
    stream_conn: sqlite3.Connection,
    context: Any,
    *,
    read_hook: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    _require_idle_store_conn(stream_handle, stream_conn, "stream")
    try:
        auth = validate_context(context)
    except _RequestError as exc:
        return _error_result(exc)
    try:
        _begin_read_transaction(stream_conn)
        cursor_key = _store_meta(stream_conn, "cursor_key")
        _invoke_read_hook(read_hook, "after_cursor_key")
        instance_id, generation = _stream_instance(stream_conn)
        _invoke_read_hook(read_hook, "after_instance")
        max_seq, watermark = _stream_state(stream_conn, instance_id, auth)
        _invoke_read_hook(read_hook, "after_state")
        rows = stream_conn.execute(
            "SELECT entity_id,version,state,value,last_event_id,last_sequence_no,"
            "last_event_type,last_payload_hash FROM stream_snapshot_entities "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? ORDER BY entity_id",
            (
                instance_id,
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
            ),
        ).fetchall()
        _invoke_read_hook(read_hook, "after_entities")
        ledger_rows = stream_conn.execute(
            "SELECT event_id,event_type,payload_hash,sequence_no FROM "
            "stream_event_identities WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? "
            "ORDER BY sequence_no,event_id",
            (
                instance_id,
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
            ),
        ).fetchall()
        _invoke_read_hook(read_hook, "after_ledger")
        event_rows = stream_conn.execute(
            "SELECT sequence_no,event_id,event_type,source_principal_id,"
            "source_instance_id,permission_version,occurred_at,received_at,"
            "payload_json,payload_hash FROM stream_events WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? ORDER BY sequence_no",
            (
                instance_id,
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
            ),
        ).fetchall()
        _invoke_read_hook(read_hook, "after_event_rows")
        try:
            audit = _audit_stream_rows(
                stream_conn,
                instance_id,
                generation,
                auth,
                max_seq,
                watermark,
                rows,
                ledger_rows,
                event_rows,
                verify_checkpoint=True,
            )
        except _RequestError as exc:
            return _error_result(exc)
        ledger = audit["ledger"]
        entities = audit["entities"]
        next_cursor = _encode_cursor(
            cursor_key, auth, instance_id, generation, max_seq, watermark
        )
        body = {
            "format": SNAPSHOT_FORMAT,
            "format_version": SNAPSHOT_VERSION,
            "owner_id": auth["owner_id"],
            "character_id": auth["character_id"],
            "pairing_id": auth["pairing_id"],
            "stream_scope": auth["stream_scope"],
            "server_instance_id": instance_id,
            "instance_generation": generation,
            "captured_sequence_no": max_seq,
            "deletion_watermark": watermark,
            "entities": entities,
            "event_ledger": ledger,
            "next_cursor": next_cursor,
        }
        snapshot = {**body, "snapshot_digest": _snapshot_digest(cursor_key, body)}
        _invoke_read_hook(read_hook, "before_return")
        return {
            "ok": True,
            "code": "ok",
            "http_status": 200,
            "retryable": False,
            "snapshot": snapshot,
        }
    except KeyboardInterrupt:
        _rollback_quietly(stream_conn)
        raise
    except PaginationDrillError:
        _rollback_quietly(stream_conn)
        raise
    except sqlite3.Error as exc:
        _rollback_quietly(stream_conn)
        raise _sqlite_error(exc, "snapshot read failed") from None
    finally:
        if stream_conn.in_transaction:
            _rollback_quietly(stream_conn)


def _validate_page_for_context(
    page: Any, context: dict[str, Any], cursor_key: str
) -> dict[str, Any]:
    if type(page) is not dict or set(page) != PAGE_FIELDS:
        raise _RequestError("schema_validation_failed", 400)
    if (
        page["ok"] is not True
        or type(page["code"]) is not str
        or page["code"] != "ok"
        or type(page["http_status"]) is not int
        or page["http_status"] != 200
        or page["retryable"] is not False
        or type(page["page_binding"]) is not str
        or HEX64_RE.fullmatch(page["page_binding"]) is None
        or type(page["server_instance_id"]) is not str
        or not INSTANCE_ID_RE.fullmatch(page["server_instance_id"])
        or not _is_pos_int(page["instance_generation"])
        or not _is_nonneg_int(page["deletion_watermark"])
        or type(page["has_more"]) is not bool
        or not _is_pos_int(page["page_size"])
        or page["page_size"] > MAX_PAGE_SIZE
        or type(page["events"]) is not list
        or len(page["events"]) > page["page_size"]
        or type(page["next_cursor"]) is not str
    ):
        raise _RequestError("schema_validation_failed", 400)
    cursor = _decode_cursor(page["next_cursor"], cursor_key)
    if cursor is None:
        raise _resync_error()
    if not _cursor_binding_matches(
        cursor,
        context,
        server_instance_id=page["server_instance_id"],
        instance_generation=page["instance_generation"],
    ):
        raise _resync_error()
    if cursor["deletion_watermark"] != page["deletion_watermark"]:
        raise _RequestError("schema_validation_failed", 400)
    events: list[dict[str, Any]] = []
    previous_seq = 0
    for index, item in enumerate(page["events"]):
        if type(item) is not dict or set(item) != PAGE_ITEM_FIELDS:
            raise _RequestError("schema_validation_failed", 400)
        sequence_no = item["sequence_no"]
        if not _is_pos_int(sequence_no):
            raise _RequestError("schema_validation_failed", 400)
        if index == 0:
            if sequence_no < 1:
                raise _RequestError("schema_validation_failed", 400)
        elif sequence_no != previous_seq + 1:
            raise _resync_error()
        error, info = _validate_envelope(item["envelope"], context)
        if error is not None:
            raise error
        if info is None:
            raise _RequestError("schema_validation_failed", 400)
        events.append({"sequence_no": sequence_no, **info})
        previous_seq = sequence_no
    if events:
        if cursor["after_sequence_no"] != events[-1]["sequence_no"]:
            raise _RequestError("schema_validation_failed", 400)
        if cursor["deletion_watermark"] > cursor["after_sequence_no"]:
            raise _RequestError("schema_validation_failed", 400)
    binding_ok = hmac.compare_digest(
        page["page_binding"], _page_binding(cursor_key, context, page)
    )
    return {
        "server_instance_id": page["server_instance_id"],
        "instance_generation": page["instance_generation"],
        "deletion_watermark": page["deletion_watermark"],
        "events": events,
        "next_cursor": page["next_cursor"],
        "cursor_after_sequence_no": cursor["after_sequence_no"],
        "has_more": page["has_more"],
        "binding_ok": binding_ok,
    }


def _sync_state_row(conn: sqlite3.Connection, context: dict[str, Any]) -> dict[str, Any] | None:
    try:
        row = conn.execute(
            "SELECT server_instance_id,instance_generation,last_sequence_no,"
            "deletion_watermark,cursor,last_snapshot_digest,updated_at "
            "FROM sync_state WHERE owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            (
                context["owner_id"],
                context["character_id"],
                context["pairing_id"],
                context["stream_scope"],
            ),
        ).fetchone()
    except sqlite3.Error:
        raise PaginationSafetyError("sync state query failed") from None
    if row is None:
        return None
    if (
        type(row) is not tuple
        or len(row) != 7
        or type(row[0]) is not str
        or not INSTANCE_ID_RE.fullmatch(row[0])
        or not _is_pos_int(row[1])
        or not _is_nonneg_int(row[2])
        or not _is_nonneg_int(row[3])
        or type(row[4]) is not str
        or (row[5] is not None and type(row[5]) is not str)
        or type(row[6]) is not str
    ):
        raise PaginationSafetyError("sync state row invalid")
    return {
        "server_instance_id": row[0],
        "instance_generation": row[1],
        "last_sequence_no": row[2],
        "deletion_watermark": row[3],
        "cursor": row[4],
        "last_snapshot_digest": row[5],
        "updated_at": row[6],
    }


def _dedup_row(
    conn: sqlite3.Connection, context: dict[str, Any], event_id: str
) -> tuple[str, str, int] | None:
    try:
        row = conn.execute(
            "SELECT event_type,payload_hash,sequence_no FROM event_dedup "
            "WHERE owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id=?",
            (
                context["owner_id"],
                context["character_id"],
                context["pairing_id"],
                context["stream_scope"],
                event_id,
            ),
        ).fetchone()
    except sqlite3.Error:
        raise PaginationSafetyError("dedup query failed") from None
    if row is None:
        return None
    if (
        type(row) is not tuple
        or len(row) != 3
        or row[0] not in EVENT_TYPES
        or not _is_hex64(row[1])
        or not _is_pos_int(row[2])
    ):
        raise PaginationSafetyError("dedup row invalid")
    return row[0], row[1], row[2]


def _entity_row(
    conn: sqlite3.Connection, context: dict[str, Any], entity_id: str
) -> dict[str, Any] | None:
    try:
        row = conn.execute(
            "SELECT version,state,value,last_event_id,last_sequence_no,"
            "last_event_type,last_payload_hash FROM projection_entities "
            "WHERE owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND entity_id=?",
            (
                context["owner_id"],
                context["character_id"],
                context["pairing_id"],
                context["stream_scope"],
                entity_id,
            ),
        ).fetchone()
    except sqlite3.Error:
        raise PaginationSafetyError("projection query failed") from None
    if row is None:
        return None
    if (
        type(row) is not tuple
        or len(row) != 7
        or not _is_pos_int(row[0])
        or row[1] not in ("active", "deleted")
        or type(row[2]) is not str
        or type(row[3]) is not str
        or not _is_pos_int(row[4])
        or row[5] not in EVENT_TYPES
        or not _is_hex64(row[6])
    ):
        raise PaginationSafetyError("projection row invalid")
    return {
        "version": row[0],
        "state": row[1],
        "value": row[2],
        "last_event_id": row[3],
        "last_sequence_no": row[4],
        "last_event_type": row[5],
        "last_payload_hash": row[6],
    }


def _receiver_scope_params(auth: dict[str, Any]) -> tuple[Any, ...]:
    return (
        auth["owner_id"],
        auth["character_id"],
        auth["pairing_id"],
        auth["stream_scope"],
    )


def _receiver_cursor_digest(cursor: str) -> str:
    return hashlib.sha256(cursor.encode("utf-8")).hexdigest()


def _receiver_audit_digest(
    auth: dict[str, Any],
    sync: dict[str, Any],
    projections: list[dict[str, Any]],
    dedups: list[dict[str, Any]],
) -> str:
    body = {
        "audit_version": RECEIVER_AUDIT_VERSION,
        "owner_id": auth["owner_id"],
        "character_id": auth["character_id"],
        "pairing_id": auth["pairing_id"],
        "stream_scope": auth["stream_scope"],
        "sync_state": {
            "server_instance_id": sync["server_instance_id"],
            "instance_generation": sync["instance_generation"],
            "last_sequence_no": sync["last_sequence_no"],
            "deletion_watermark": sync["deletion_watermark"],
            "cursor": sync["cursor"],
            "last_snapshot_digest": sync["last_snapshot_digest"],
            "updated_at": sync["updated_at"],
        },
        "projection_entities": projections,
        "event_dedup": dedups,
    }
    return hashlib.sha256(_canonical_bytes(body)).hexdigest()


def _audit_receiver_scope(
    conn: sqlite3.Connection,
    auth: dict[str, Any],
    cursor_key: str,
    *,
    verify_checkpoint: bool,
) -> dict[str, Any]:
    params = _receiver_scope_params(auth)
    try:
        sync_row = conn.execute(
            "SELECT server_instance_id,instance_generation,last_sequence_no,"
            "deletion_watermark,cursor,last_snapshot_digest,updated_at FROM "
            "sync_state WHERE owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        ).fetchone()
        projection_raw = conn.execute(
            "SELECT entity_id,version,state,value,last_event_id,last_sequence_no,"
            "last_event_type,last_payload_hash,updated_at FROM projection_entities "
            "WHERE owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "ORDER BY entity_id",
            params,
        ).fetchall()
        dedup_raw = conn.execute(
            "SELECT event_id,event_type,payload_hash,sequence_no,applied_at FROM "
            "event_dedup WHERE owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? ORDER BY event_id",
            params,
        ).fetchall()
        checkpoint_raw = conn.execute(
            "SELECT audit_version,server_instance_id,instance_generation,"
            "last_sequence_no,deletion_watermark,cursor_digest,state_digest,"
            "projection_count,active_count,deleted_count,dedup_count FROM "
            "receiver_audit_checkpoints WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=?",
            params,
        ).fetchone()
    except sqlite3.Error:
        raise PaginationSafetyError("receiver audit query failed") from None
    if sync_row is None:
        if projection_raw or dedup_raw or checkpoint_raw is not None:
            raise _resync_error()
        return {"empty": True, "sync": None, "projections": [], "dedups": []}
    if (
        type(sync_row) is not tuple
        or len(sync_row) != 7
        or type(sync_row[0]) is not str
        or not INSTANCE_ID_RE.fullmatch(sync_row[0])
        or not _is_pos_int(sync_row[1])
        or sync_row[1] > SQLITE_INT_MAX
        or not _is_nonneg_int(sync_row[2])
        or sync_row[2] > SQLITE_INT_MAX
        or not _is_nonneg_int(sync_row[3])
        or sync_row[3] > SQLITE_INT_MAX
        or sync_row[3] > sync_row[2]
        or type(sync_row[4]) is not str
        or (sync_row[5] is not None and not _is_hex64(sync_row[5]))
        or not _is_utc(sync_row[6])
    ):
        raise _resync_error()
    sync = {
        "server_instance_id": sync_row[0],
        "instance_generation": sync_row[1],
        "last_sequence_no": sync_row[2],
        "deletion_watermark": sync_row[3],
        "cursor": sync_row[4],
        "last_snapshot_digest": sync_row[5],
        "updated_at": sync_row[6],
    }
    decoded = _decode_cursor(sync["cursor"], cursor_key)
    if (
        decoded is None
        or not _cursor_binding_matches(
            decoded,
            auth,
            server_instance_id=sync["server_instance_id"],
            instance_generation=sync["instance_generation"],
        )
        or decoded["after_sequence_no"] != sync["last_sequence_no"]
        or decoded["deletion_watermark"] != sync["deletion_watermark"]
    ):
        raise _resync_error()
    if len(dedup_raw) > MAX_SNAPSHOT_LEDGER or len(projection_raw) > MAX_SNAPSHOT_ENTITIES:
        raise _resync_error()
    if sync["last_sequence_no"] > 0 and not dedup_raw:
        raise _resync_error()
    dedups: list[dict[str, Any]] = []
    dedup_by_id: dict[str, dict[str, Any]] = {}
    seen_sequences: set[int] = set()
    for row in dedup_raw:
        if type(row) is not tuple or len(row) != 5:
            raise _resync_error()
        event_id, event_type, payload_hash, sequence_no, applied_at = row
        if (
            type(event_id) is not str
            or not EVENT_ID_RE.fullmatch(event_id)
            or event_type not in EVENT_TYPES
            or not _is_hex64(payload_hash)
            or not _is_pos_int(sequence_no)
            or sequence_no > SQLITE_INT_MAX
            or sequence_no > sync["last_sequence_no"]
            or sequence_no in seen_sequences
            or not _is_utc(applied_at)
            or event_id in dedup_by_id
        ):
            raise _resync_error()
        normalized = {
            "event_id": event_id,
            "event_type": event_type,
            "payload_hash": payload_hash,
            "sequence_no": sequence_no,
            "applied_at": applied_at,
        }
        dedups.append(normalized)
        dedup_by_id[event_id] = normalized
        seen_sequences.add(sequence_no)
    projections: list[dict[str, Any]] = []
    previous_id: str | None = None
    seen_events: set[str] = set()
    for row in projection_raw:
        if type(row) is not tuple or len(row) != 9:
            raise _resync_error()
        (
            entity_id,
            version,
            state_name,
            value,
            last_event_id,
            last_sequence_no,
            last_event_type,
            last_payload_hash,
            updated_at,
        ) = row
        if (
            type(entity_id) is not str
            or not ENTITY_ID_RE.fullmatch(entity_id)
            or (previous_id is not None and entity_id <= previous_id)
            or not _is_pos_int(version)
            or version > SQLITE_INT_MAX
            or state_name not in ("active", "deleted")
            or type(value) is not str
            or type(last_event_id) is not str
            or not EVENT_ID_RE.fullmatch(last_event_id)
            or not _is_pos_int(last_sequence_no)
            or last_sequence_no > SQLITE_INT_MAX
            or last_sequence_no > sync["last_sequence_no"]
            or last_event_type not in EVENT_TYPES
            or not _is_hex64(last_payload_hash)
            or not _is_utc(updated_at)
            or last_event_id in seen_events
        ):
            raise _resync_error()
        if state_name == "active":
            normalized_value = _validate_text_value(value)
            if normalized_value is None or normalized_value != value or last_event_type != "entity.upsert":
                raise _resync_error()
        elif value != "" or last_event_type != "entity.deleted":
            raise _resync_error()
        expected_payload = {"entity_id": entity_id, "version": version}
        if state_name == "active":
            expected_payload["value"] = value
        if _payload_hash(expected_payload) != last_payload_hash:
            raise _resync_error()
        dedup_entry = dedup_by_id.get(last_event_id)
        if (
            dedup_entry is None
            or dedup_entry["event_type"] != last_event_type
            or dedup_entry["payload_hash"] != last_payload_hash
            or dedup_entry["sequence_no"] != last_sequence_no
        ):
            raise _resync_error()
        normalized = {
            "entity_id": entity_id,
            "version": version,
            "state": state_name,
            "value": value,
            "last_event_id": last_event_id,
            "last_sequence_no": last_sequence_no,
            "last_event_type": last_event_type,
            "last_payload_hash": last_payload_hash,
            "updated_at": updated_at,
        }
        projections.append(normalized)
        previous_id = entity_id
        seen_events.add(last_event_id)
    active_count = sum(1 for row in projections if row["state"] == "active")
    digest = _receiver_audit_digest(auth, sync, projections, dedups)
    cursor_digest = _receiver_cursor_digest(sync["cursor"])
    if verify_checkpoint:
        if (
            type(checkpoint_raw) is not tuple
            or len(checkpoint_raw) != 11
            or type(checkpoint_raw[0]) is not str
            or checkpoint_raw[0] != RECEIVER_AUDIT_VERSION
            or type(checkpoint_raw[1]) is not str
            or checkpoint_raw[1] != sync["server_instance_id"]
            or type(checkpoint_raw[2]) is not int
            or checkpoint_raw[2] != sync["instance_generation"]
            or type(checkpoint_raw[3]) is not int
            or checkpoint_raw[3] != sync["last_sequence_no"]
            or type(checkpoint_raw[4]) is not int
            or checkpoint_raw[4] != sync["deletion_watermark"]
            or type(checkpoint_raw[5]) is not str
            or checkpoint_raw[5] != cursor_digest
            or type(checkpoint_raw[6]) is not str
            or checkpoint_raw[6] != digest
            or type(checkpoint_raw[7]) is not int
            or checkpoint_raw[7] != len(projections)
            or type(checkpoint_raw[8]) is not int
            or checkpoint_raw[8] != active_count
            or type(checkpoint_raw[9]) is not int
            or checkpoint_raw[9] != len(projections) - active_count
            or type(checkpoint_raw[10]) is not int
            or checkpoint_raw[10] != len(dedups)
        ):
            raise _resync_error()
    return {
        "empty": False,
        "sync": sync,
        "projections": projections,
        "dedups": dedups,
        "digest": digest,
        "cursor_digest": cursor_digest,
        "active_count": active_count,
    }


def _refresh_receiver_audit_checkpoint(
    conn: sqlite3.Connection,
    auth: dict[str, Any],
    cursor_key: str,
) -> None:
    try:
        audit = _audit_receiver_scope(
            conn, auth, cursor_key, verify_checkpoint=False
        )
    except _RequestError:
        raise PaginationSafetyError("synthetic receiver audit failed") from None
    if audit.get("empty") is not True and audit["sync"] is not None:
        sync = audit["sync"]
        conn.execute(
            "INSERT INTO receiver_audit_checkpoints(owner_id,character_id,"
            "pairing_id,stream_scope,audit_version,server_instance_id,"
            "instance_generation,last_sequence_no,deletion_watermark,"
            "cursor_digest,state_digest,projection_count,active_count,"
            "deleted_count,dedup_count) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(owner_id,character_id,pairing_id,stream_scope) DO UPDATE SET "
            "audit_version=excluded.audit_version,"
            "server_instance_id=excluded.server_instance_id,"
            "instance_generation=excluded.instance_generation,"
            "last_sequence_no=excluded.last_sequence_no,"
            "deletion_watermark=excluded.deletion_watermark,"
            "cursor_digest=excluded.cursor_digest,"
            "state_digest=excluded.state_digest,"
            "projection_count=excluded.projection_count,"
            "active_count=excluded.active_count,"
            "deleted_count=excluded.deleted_count,"
            "dedup_count=excluded.dedup_count",
            _receiver_scope_params(auth)
            + (
                RECEIVER_AUDIT_VERSION,
                sync["server_instance_id"],
                sync["instance_generation"],
                sync["last_sequence_no"],
                sync["deletion_watermark"],
                audit["cursor_digest"],
                audit["digest"],
                len(audit["projections"]),
                audit["active_count"],
                len(audit["projections"]) - audit["active_count"],
                len(audit["dedups"]),
            ),
        )
        return
    raise PaginationSafetyError("synthetic receiver audit failed")


def _write_sync_state(
    conn: sqlite3.Connection,
    context: dict[str, Any],
    *,
    server_instance_id: str,
    instance_generation: int,
    last_sequence_no: int,
    deletion_watermark: int,
    cursor: str,
    snapshot_digest: str | None,
) -> None:
    conn.execute(
        "INSERT INTO sync_state(owner_id,character_id,pairing_id,stream_scope,"
        "server_instance_id,instance_generation,last_sequence_no,"
        "deletion_watermark,cursor,last_snapshot_digest,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(owner_id,character_id,pairing_id,stream_scope) DO UPDATE SET "
        "server_instance_id=excluded.server_instance_id,"
        "instance_generation=excluded.instance_generation,"
        "last_sequence_no=excluded.last_sequence_no,"
        "deletion_watermark=excluded.deletion_watermark,"
        "cursor=excluded.cursor,"
        "last_snapshot_digest=excluded.last_snapshot_digest,"
        "updated_at=excluded.updated_at",
        (
            context["owner_id"],
            context["character_id"],
            context["pairing_id"],
            context["stream_scope"],
            server_instance_id,
            instance_generation,
            last_sequence_no,
            deletion_watermark,
            cursor,
            snapshot_digest,
            cd.utc_now(),
        ),
    )


def _page_success(
    *,
    applied: int,
    duplicates: int,
    replayed: bool,
    next_cursor: str,
    last_sequence_no: int,
    deletion_watermark: int,
) -> dict[str, Any]:
    return {
        "ok": True,
        "code": "ok",
        "http_status": 200,
        "retryable": False,
        "applied": applied,
        "duplicates": duplicates,
        "replayed": replayed,
        "next_cursor": next_cursor,
        "last_sequence_no": last_sequence_no,
        "deletion_watermark": deletion_watermark,
    }


def apply_page(
    receiver_handle: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    context: Any,
    page: Any,
    *,
    fault_hook: Callable[[str], Any] | None = None,
    pre_apply_guard: Callable[[sqlite3.Connection], Any] | None = None,
) -> dict[str, Any]:
    _require_idle_store_conn(receiver_handle, receiver_conn, "receiver")
    try:
        auth = validate_context(context)
        cursor_key = _store_meta(receiver_conn, "cursor_key")
        parsed = _validate_page_for_context(page, auth, cursor_key)
    except _RequestError as exc:
        return _error_result(exc)
    failure = {
        "ok": False,
        "code": "synthetic_failure",
        "http_status": 500,
        "retryable": False,
    }
    try:
        _begin_immediate(receiver_conn)
        _audit_receiver_scope(receiver_conn, auth, cursor_key, verify_checkpoint=True)
        if pre_apply_guard is not None:
            pre_apply_guard(receiver_conn)
        state = _sync_state_row(receiver_conn, auth)
        events = parsed["events"]
        after = parsed["cursor_after_sequence_no"]
        next_cursor = parsed["next_cursor"]
        instance_id = parsed["server_instance_id"]
        generation = parsed["instance_generation"]
        watermark = parsed["deletion_watermark"]
        if state is not None:
            if (
                state["server_instance_id"] != instance_id
                or state["instance_generation"] != generation
                or state["deletion_watermark"] != watermark
                or after < state["last_sequence_no"]
            ):
                raise _resync_error()
            if not events:
                if after != state["last_sequence_no"]:
                    raise _resync_error()
                if next_cursor != state["cursor"]:
                    raise _resync_error()
                if parsed["binding_ok"] is not True:
                    raise _resync_error()
                _rollback_quietly(receiver_conn)
                return _page_success(
                    applied=0,
                    duplicates=0,
                    replayed=True,
                    next_cursor=state["cursor"],
                    last_sequence_no=state["last_sequence_no"],
                    deletion_watermark=state["deletion_watermark"],
                )
            first_seq = events[0]["sequence_no"]
            last_seq = events[-1]["sequence_no"]
            if last_seq <= state["last_sequence_no"]:
                if next_cursor != state["cursor"]:
                    raise _resync_error()
                missing = False
                for event in events:
                    dedup = _dedup_row(receiver_conn, auth, event["event_id"])
                    if dedup is None:
                        missing = True
                    elif (
                        dedup[0] != event["event_type"]
                        or dedup[1] != event["payload_hash"]
                    ):
                        raise _RequestError("event_conflict", 409, False)
                if parsed["binding_ok"] is not True or missing:
                    raise _resync_error()
                _rollback_quietly(receiver_conn)
                return _page_success(
                    applied=0,
                    duplicates=len(events),
                    replayed=True,
                    next_cursor=state["cursor"],
                    last_sequence_no=state["last_sequence_no"],
                    deletion_watermark=state["deletion_watermark"],
                )
            if first_seq != state["last_sequence_no"] + 1:
                raise _resync_error()
        else:
            if watermark != 0:
                raise _resync_error()
            if events:
                if events[0]["sequence_no"] != 1:
                    raise _resync_error()
            elif after != 0:
                raise _resync_error()
        _invoke_hook(fault_hook, "after_begin")
        applied = 0
        duplicates = 0
        for event in events:
            existing_dedup = _dedup_row(receiver_conn, auth, event["event_id"])
            if existing_dedup is not None:
                if (
                    existing_dedup[0] != event["event_type"]
                    or existing_dedup[1] != event["payload_hash"]
                ):
                    raise _RequestError("event_conflict", 409, False)
                duplicates += 1
                continue
            entity = _entity_row(receiver_conn, auth, event["entity_id"])
            version = event["version"]
            state_name = event["state"]
            if entity is not None:
                if version < entity["version"] or version == entity["version"]:
                    raise _RequestError("version_conflict", 409, False)
                if entity["state"] == "deleted" and state_name == "active":
                    raise _RequestError("state_conflict", 409, False)
            receiver_conn.execute(
                "INSERT INTO projection_entities(owner_id,character_id,pairing_id,"
                "stream_scope,entity_id,version,state,value,last_event_id,"
                "last_sequence_no,last_event_type,last_payload_hash,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(owner_id,character_id,pairing_id,stream_scope,entity_id) "
                "DO UPDATE SET version=excluded.version,state=excluded.state,"
                "value=excluded.value,last_event_id=excluded.last_event_id,"
                "last_sequence_no=excluded.last_sequence_no,"
                "last_event_type=excluded.last_event_type,"
                "last_payload_hash=excluded.last_payload_hash,"
                "updated_at=excluded.updated_at",
                (
                    auth["owner_id"],
                    auth["character_id"],
                    auth["pairing_id"],
                    auth["stream_scope"],
                    event["entity_id"],
                    version,
                    state_name,
                    event["value"],
                    event["event_id"],
                    event["sequence_no"],
                    event["event_type"],
                    event["payload_hash"],
                    cd.utc_now(),
                ),
            )
            receiver_conn.execute(
                "INSERT INTO event_dedup(owner_id,character_id,pairing_id,"
                "stream_scope,event_id,event_type,payload_hash,sequence_no,applied_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    auth["owner_id"],
                    auth["character_id"],
                    auth["pairing_id"],
                    auth["stream_scope"],
                    event["event_id"],
                    event["event_type"],
                    event["payload_hash"],
                    event["sequence_no"],
                    cd.utc_now(),
                ),
            )
            _note_write_journal(receiver_conn)
            applied += 1
            _invoke_hook(fault_hook, "after_event_apply")
        if parsed["binding_ok"] is not True:
            raise _resync_error()
        _write_sync_state(
            receiver_conn,
            auth,
            server_instance_id=instance_id,
            instance_generation=generation,
            last_sequence_no=after,
            deletion_watermark=watermark,
            cursor=next_cursor,
            snapshot_digest=None,
        )
        try:
            _refresh_receiver_audit_checkpoint(receiver_conn, auth, cursor_key)
        except _RequestError:
            raise PaginationSafetyError("synthetic receiver audit failed") from None
        _note_write_journal(receiver_conn)
        _invoke_hook(fault_hook, "before_commit")
        _commit_write_transaction(receiver_conn)
    except KeyboardInterrupt:
        _rollback_quietly(receiver_conn)
        raise
    except _RequestError as exc:
        _rollback_quietly(receiver_conn)
        return _error_result(exc)
    except PaginationDrillError:
        _rollback_quietly(receiver_conn)
        return failure
    except sqlite3.Error:
        _rollback_quietly(receiver_conn)
        return failure
    except BaseException:
        _rollback_quietly(receiver_conn)
        return failure
    try:
        _invoke_hook(fault_hook, "after_commit")
    except PaginationDrillError:
        return failure
    return _page_success(
        applied=applied,
        duplicates=duplicates,
        replayed=False,
        next_cursor=next_cursor,
        last_sequence_no=after,
        deletion_watermark=watermark,
    )


def _validate_snapshot(
    snapshot: Any, context: dict[str, Any], cursor_key: str
) -> dict[str, Any]:
    if type(snapshot) is not dict or set(snapshot) != SNAPSHOT_FIELDS:
        raise _RequestError("schema_validation_failed", 400)
    if (
        type(snapshot["format"]) is not str
        or snapshot["format"] != SNAPSHOT_FORMAT
        or type(snapshot["format_version"]) is not int
        or snapshot["format_version"] != SNAPSHOT_VERSION
        or type(snapshot["owner_id"]) is not str
        or type(snapshot["character_id"]) is not str
        or type(snapshot["pairing_id"]) is not str
        or type(snapshot["stream_scope"]) is not str
        or type(snapshot["server_instance_id"]) is not str
        or not INSTANCE_ID_RE.fullmatch(snapshot["server_instance_id"])
        or not _is_pos_int(snapshot["instance_generation"])
        or not _is_nonneg_int(snapshot["captured_sequence_no"])
        or not _is_nonneg_int(snapshot["deletion_watermark"])
        or snapshot["deletion_watermark"] > snapshot["captured_sequence_no"]
        or type(snapshot["entities"]) is not list
        or len(snapshot["entities"]) > MAX_SNAPSHOT_ENTITIES
        or type(snapshot["event_ledger"]) is not list
        or type(snapshot["next_cursor"]) is not str
        or not _is_hex64(snapshot["snapshot_digest"])
    ):
        raise _RequestError("schema_validation_failed", 400)
    if (
        snapshot["owner_id"] != context["owner_id"]
        or snapshot["character_id"] != context["character_id"]
        or snapshot["pairing_id"] != context["pairing_id"]
        or snapshot["stream_scope"] != context["stream_scope"]
    ):
        raise _resync_error()
    cursor = _decode_cursor(snapshot["next_cursor"], cursor_key)
    if cursor is None:
        raise _resync_error()
    if not _cursor_binding_matches(
        cursor,
        context,
        server_instance_id=snapshot["server_instance_id"],
        instance_generation=snapshot["instance_generation"],
    ):
        raise _resync_error()
    if (
        cursor["after_sequence_no"] != snapshot["captured_sequence_no"]
        or cursor["deletion_watermark"] != snapshot["deletion_watermark"]
    ):
        raise _RequestError("schema_validation_failed", 400)
    ledger = _parse_ledger(snapshot["event_ledger"], snapshot["captured_sequence_no"])
    if ledger is None:
        raise _RequestError("schema_validation_failed", 400)
    ledger_by_id = {entry["event_id"]: entry for entry in ledger}
    entities: list[dict[str, Any]] = []
    seen_entities: set[str] = set()
    seen_events: set[str] = set()
    previous_id: str | None = None
    for entity in snapshot["entities"]:
        if type(entity) is not dict or set(entity) != SNAPSHOT_ENTITY_FIELDS:
            raise _RequestError("schema_validation_failed", 400)
        entity_id = entity["entity_id"]
        version = entity["version"]
        state = entity["state"]
        value = entity["value"]
        last_event_id = entity["last_event_id"]
        last_sequence_no = entity["last_sequence_no"]
        last_event_type = entity["last_event_type"]
        last_payload_hash = entity["last_payload_hash"]
        if (
            type(entity_id) is not str
            or not ENTITY_ID_RE.fullmatch(entity_id)
            or (previous_id is not None and entity_id <= previous_id)
            or not _is_pos_int(version)
            or version > SQLITE_INT_MAX
            or state not in ("active", "deleted")
            or type(value) is not str
            or type(last_event_id) is not str
            or not EVENT_ID_RE.fullmatch(last_event_id)
            or not _is_pos_int(last_sequence_no)
            or last_sequence_no > snapshot["captured_sequence_no"]
            or last_event_type not in EVENT_TYPES
            or not _is_hex64(last_payload_hash)
        ):
            raise _RequestError("schema_validation_failed", 400)
        if state == "active":
            normalized = _validate_text_value(value)
            if normalized is None or normalized != value or last_event_type != "entity.upsert":
                raise _RequestError("schema_validation_failed", 400)
        else:
            if value != "" or last_event_type != "entity.deleted":
                raise _RequestError("schema_validation_failed", 400)
        expected_payload = {"entity_id": entity_id, "version": version}
        if state == "active":
            expected_payload["value"] = value
        if _payload_hash(expected_payload) != last_payload_hash:
            raise _RequestError("schema_validation_failed", 400)
        ledger_entry = ledger_by_id.get(last_event_id)
        if (
            ledger_entry is None
            or ledger_entry["event_type"] != last_event_type
            or ledger_entry["payload_hash"] != last_payload_hash
            or ledger_entry["sequence_no"] != last_sequence_no
        ):
            raise _RequestError("schema_validation_failed", 400)
        if entity_id in seen_entities or last_event_id in seen_events:
            raise _RequestError("schema_validation_failed", 400)
        seen_entities.add(entity_id)
        seen_events.add(last_event_id)
        previous_id = entity_id
        entities.append(dict(entity))
    body = {key: snapshot[key] for key in SNAPSHOT_FIELDS if key != "snapshot_digest"}
    if _snapshot_digest(cursor_key, body) != snapshot["snapshot_digest"]:
        raise _RequestError("schema_validation_failed", 400)
    return {
        "owner_id": snapshot["owner_id"],
        "character_id": snapshot["character_id"],
        "pairing_id": snapshot["pairing_id"],
        "stream_scope": snapshot["stream_scope"],
        "server_instance_id": snapshot["server_instance_id"],
        "instance_generation": snapshot["instance_generation"],
        "captured_sequence_no": snapshot["captured_sequence_no"],
        "deletion_watermark": snapshot["deletion_watermark"],
        "entities": entities,
        "event_ledger": ledger,
        "next_cursor": snapshot["next_cursor"],
        "snapshot_digest": snapshot["snapshot_digest"],
    }


def _snapshot_success(
    *,
    replayed: bool,
    applied_entities: int,
    next_cursor: str,
    captured_sequence_no: int,
) -> dict[str, Any]:
    return {
        "ok": True,
        "code": "ok",
        "http_status": 200,
        "retryable": False,
        "applied_snapshot": True,
        "replayed": replayed,
        "applied_entities": applied_entities,
        "next_cursor": next_cursor,
        "captured_sequence_no": captured_sequence_no,
    }


def apply_snapshot(
    receiver_handle: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    context: Any,
    snapshot: Any,
    *,
    fault_hook: Callable[[str], Any] | None = None,
    pre_apply_guard: Callable[[sqlite3.Connection], Any] | None = None,
) -> dict[str, Any]:
    _require_idle_store_conn(receiver_handle, receiver_conn, "receiver")
    try:
        auth = validate_context(context)
        cursor_key = _store_meta(receiver_conn, "cursor_key")
        parsed = _validate_snapshot(snapshot, auth, cursor_key)
    except _RequestError as exc:
        return _error_result(exc)
    failure = {
        "ok": False,
        "code": "synthetic_failure",
        "http_status": 500,
        "retryable": False,
    }
    try:
        _begin_immediate(receiver_conn)
        _audit_receiver_scope(receiver_conn, auth, cursor_key, verify_checkpoint=True)
        if pre_apply_guard is not None:
            pre_apply_guard(receiver_conn)
        state = _sync_state_row(receiver_conn, auth)
        replay_same = False
        if state is not None:
            generation = parsed["instance_generation"]
            if generation < state["instance_generation"]:
                raise _resync_error()
            if generation == state["instance_generation"]:
                if parsed["server_instance_id"] != state["server_instance_id"]:
                    raise _resync_error()
                if parsed["captured_sequence_no"] < state["last_sequence_no"]:
                    raise _resync_error()
                if parsed["deletion_watermark"] < state["deletion_watermark"]:
                    raise _resync_error()
                replay_same = bool(
                    parsed["snapshot_digest"] == state["last_snapshot_digest"]
                    and parsed["captured_sequence_no"] == state["last_sequence_no"]
                    and parsed["next_cursor"] == state["cursor"]
                )
                existing_dedup_rows = receiver_conn.execute(
                    "SELECT event_id,event_type,payload_hash,sequence_no "
                    "FROM event_dedup WHERE owner_id=? AND character_id=? "
                    "AND pairing_id=? AND stream_scope=? ORDER BY sequence_no",
                    (
                        auth["owner_id"],
                        auth["character_id"],
                        auth["pairing_id"],
                        auth["stream_scope"],
                    ),
                ).fetchall()
                ledger_by_id = {
                    entry["event_id"]: entry for entry in parsed["event_ledger"]
                }
                for row in existing_dedup_rows:
                    if (
                        type(row) is not tuple
                        or len(row) != 4
                        or type(row[0]) is not str
                        or row[1] not in EVENT_TYPES
                        or not _is_hex64(row[2])
                        or not _is_pos_int(row[3])
                    ):
                        raise PaginationSafetyError("dedup row invalid")
                    entry = ledger_by_id.get(row[0])
                    if (
                        entry is None
                        or entry["event_type"] != row[1]
                        or entry["payload_hash"] != row[2]
                        or entry["sequence_no"] != row[3]
                    ):
                        raise _resync_error()
                existing_rows = receiver_conn.execute(
                    "SELECT entity_id,version,state,value,last_event_id,"
                    "last_sequence_no,last_event_type,last_payload_hash "
                    "FROM projection_entities WHERE owner_id=? AND character_id=? "
                    "AND pairing_id=? AND stream_scope=? ORDER BY entity_id",
                    (
                        auth["owner_id"],
                        auth["character_id"],
                        auth["pairing_id"],
                        auth["stream_scope"],
                    ),
                ).fetchall()
                existing: dict[str, tuple[Any, ...]] = {
                    row[0]: row for row in existing_rows
                }
                snapshot_map = {e["entity_id"]: e for e in parsed["entities"]}
                for entity_id, row in existing.items():
                    snap = snapshot_map.get(entity_id)
                    if snap is None:
                        raise _resync_error()
                    if snap["version"] < row[1]:
                        raise _resync_error()
                    if snap["version"] == row[1] and (
                        snap["state"] != row[2]
                        or snap["value"] != row[3]
                        or snap["last_event_id"] != row[4]
                        or snap["last_payload_hash"] != row[7]
                    ):
                        raise _resync_error()
                    if row[2] == "deleted" and snap["state"] == "active":
                        raise _resync_error()
        _invoke_hook(fault_hook, "after_begin")
        receiver_conn.execute(
            "DELETE FROM projection_entities WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=?",
            (
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
            ),
        )
        receiver_conn.execute(
            "DELETE FROM event_dedup WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=?",
            (
                auth["owner_id"],
                auth["character_id"],
                auth["pairing_id"],
                auth["stream_scope"],
            ),
        )
        _note_write_journal(receiver_conn)
        _invoke_hook(fault_hook, "snapshot_after_clear")
        now = cd.utc_now()
        for entity in parsed["entities"]:
            receiver_conn.execute(
                "INSERT INTO projection_entities(owner_id,character_id,pairing_id,"
                "stream_scope,entity_id,version,state,value,last_event_id,"
                "last_sequence_no,last_event_type,last_payload_hash,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    auth["owner_id"],
                    auth["character_id"],
                    auth["pairing_id"],
                    auth["stream_scope"],
                    entity["entity_id"],
                    entity["version"],
                    entity["state"],
                    entity["value"],
                    entity["last_event_id"],
                    entity["last_sequence_no"],
                    entity["last_event_type"],
                    entity["last_payload_hash"],
                    now,
                ),
            )
        for entry in parsed["event_ledger"]:
            receiver_conn.execute(
                "INSERT INTO event_dedup(owner_id,character_id,pairing_id,"
                "stream_scope,event_id,event_type,payload_hash,sequence_no,applied_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    auth["owner_id"],
                    auth["character_id"],
                    auth["pairing_id"],
                    auth["stream_scope"],
                    entry["event_id"],
                    entry["event_type"],
                    entry["payload_hash"],
                    entry["sequence_no"],
                    now,
                ),
            )
        _write_sync_state(
            receiver_conn,
            auth,
            server_instance_id=parsed["server_instance_id"],
            instance_generation=parsed["instance_generation"],
            last_sequence_no=parsed["captured_sequence_no"],
            deletion_watermark=parsed["deletion_watermark"],
            cursor=parsed["next_cursor"],
            snapshot_digest=parsed["snapshot_digest"],
        )
        try:
            _refresh_receiver_audit_checkpoint(receiver_conn, auth, cursor_key)
        except _RequestError:
            raise PaginationSafetyError("synthetic receiver audit failed") from None
        _note_write_journal(receiver_conn)
        _invoke_hook(fault_hook, "snapshot_after_insert")
        _invoke_hook(fault_hook, "before_commit")
        _commit_write_transaction(receiver_conn)
    except KeyboardInterrupt:
        _rollback_quietly(receiver_conn)
        raise
    except _RequestError as exc:
        _rollback_quietly(receiver_conn)
        return _error_result(exc)
    except PaginationDrillError:
        _rollback_quietly(receiver_conn)
        return failure
    except sqlite3.Error:
        _rollback_quietly(receiver_conn)
        return failure
    except BaseException:
        _rollback_quietly(receiver_conn)
        return failure
    try:
        _invoke_hook(fault_hook, "after_commit")
    except PaginationDrillError:
        return failure
    return _snapshot_success(
        replayed=replay_same,
        applied_entities=0 if replay_same else len(parsed["entities"]),
        next_cursor=parsed["next_cursor"],
        captured_sequence_no=parsed["captured_sequence_no"],
    )


def receiver_state(
    receiver_handle: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    context: Any,
) -> dict[str, Any]:
    _require_idle_store_conn(receiver_handle, receiver_conn, "receiver")
    auth = validate_context(context)
    rows = receiver_conn.execute(
        "SELECT state,COUNT(*) FROM projection_entities WHERE owner_id=? "
        "AND character_id=? AND pairing_id=? AND stream_scope=? GROUP BY state",
        (
            auth["owner_id"],
            auth["character_id"],
            auth["pairing_id"],
            auth["stream_scope"],
        ),
    ).fetchall()
    counts = {"active": 0, "deleted": 0}
    for row in rows:
        if row[0] not in counts or not _is_nonneg_int(row[1]):
            raise PaginationSafetyError("projection counts invalid")
        counts[row[0]] = row[1]
    dedup = receiver_conn.execute(
        "SELECT COUNT(*) FROM event_dedup WHERE owner_id=? AND character_id=? "
        "AND pairing_id=? AND stream_scope=?",
        (
            auth["owner_id"],
            auth["character_id"],
            auth["pairing_id"],
            auth["stream_scope"],
        ),
    ).fetchone()
    sync = _sync_state_row(receiver_conn, auth)
    return {
        "projection_rows": counts["active"] + counts["deleted"],
        "active_rows": counts["active"],
        "deleted_rows": counts["deleted"],
        "dedup_rows": dedup[0] if dedup is not None else -1,
        "state_rows": 1 if sync is not None else 0,
        "last_sequence_no": sync["last_sequence_no"] if sync else 0,
        "deletion_watermark": sync["deletion_watermark"] if sync else 0,
        "instance_generation": sync["instance_generation"] if sync else 0,
        "server_instance_id": sync["server_instance_id"] if sync else "",
        "cursor_present": bool(sync and sync["cursor"]),
        "cursor": sync["cursor"] if sync else "",
    }


def entity_state(
    receiver_handle: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    context: Any,
    entity_id: str,
) -> dict[str, Any] | None:
    _require_idle_store_conn(receiver_handle, receiver_conn, "receiver")
    auth = validate_context(context)
    if type(entity_id) is not str or not ENTITY_ID_RE.fullmatch(entity_id):
        raise PaginationValidationError("entity id invalid")
    return _entity_row(receiver_conn, auth, entity_id)


def sync_state(
    receiver_handle: dict[str, Any],
    receiver_conn: sqlite3.Connection,
    context: Any,
) -> dict[str, Any] | None:
    _require_idle_store_conn(receiver_handle, receiver_conn, "receiver")
    auth = validate_context(context)
    return _sync_state_row(receiver_conn, auth)


def _expect(condition: Any, message: str) -> None:
    if condition is not True:
        raise PaginationSafetyError(message)


def _file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        while True:
            chunk = fp.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _cleanup_case(
    ws: lc.Workspace,
    stream: dict[str, Any] | None,
    receiver: dict[str, Any] | None,
    conns: list[sqlite3.Connection | None],
) -> bool:
    for conn in conns:
        close_connection(conn)
    ok = True
    if receiver is not None:
        ok = cleanup_store(receiver) and ok
    if stream is not None:
        ok = cleanup_store(stream) and ok
    try:
        ws.cleanup()
    except Exception:
        ok = False
    if os.path.lexists(ws.root):
        ok = False
    return ok


def _new_scenario(name: str) -> tuple[dict[str, bool], dict[str, int]]:
    return (
        {key: False for key in SCENARIO_CHECKS[name]},
        {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    )


def _scenario_paged_reopen(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "paged_incremental_replay_and_reopen"
    checks, summary = _new_scenario(name)
    ws, anchors, stream, receiver = create_d25_workspace(owned_workspaces)
    sc: sqlite3.Connection | None = None
    rc: sqlite3.Connection | None = None
    cleanup_ok = False
    try:
        ctx = make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        sc = open_connection(stream)
        for seq, spec in enumerate(
            (
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-a2", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a3", "entity.upsert", "ent-a", 2, "one2"),
                ("evt-a4", "entity.upsert", "ent-b", 2, "two2"),
                ("evt-a5", "entity.deleted", "ent-a", 3, None),
                ("evt-a6", "entity.upsert", "ent-c", 1, "three"),
            ),
            1,
        ):
            event_id, event_type, entity_id, version, value = spec
            append_event(
                stream,
                sc,
                ctx,
                event_type=event_type,
                entity_id=entity_id,
                version=version,
                value=value,
                event_id=event_id,
                sequence_no=seq,
            )
        source_before = _file_digest(stream["path"])
        rc = open_connection(receiver)
        p1 = fetch_page(stream, sc, ctx, page_size=2)
        _expect(p1["ok"] is True and len(p1["events"]) == 2, "page1 fetch failed")
        _expect(p1["events"][0]["sequence_no"] == 1 and p1["events"][1]["sequence_no"] == 2, "page1 order")
        cursor = p1["next_cursor"]
        _expect(
            type(cursor) is str
            and cursor.startswith("cur.")
            and cursor not in {"evt-a1", "evt-a2", "ent-a", "1", "2"}
            and len(cursor) > 24,
            "cursor not opaque",
        )
        a1 = apply_page(receiver, rc, ctx, p1)
        _expect(a1["ok"] is True and a1["applied"] == 2 and a1["duplicates"] == 0, "page1 apply")
        st1 = receiver_state(receiver, rc, ctx)
        _expect(
            st1["projection_rows"] == 2
            and st1["active_rows"] == 2
            and st1["deleted_rows"] == 0
            and st1["dedup_rows"] == 2
            and st1["last_sequence_no"] == 2
            and st1["state_rows"] == 1
            and st1["cursor"] == cursor,
            "page1 actual rows",
        )
        _expect(entity_state(receiver, rc, ctx, "ent-a")["value"] == "one", "ent-a v1")
        _expect(entity_state(receiver, rc, ctx, "ent-b")["value"] == "two", "ent-b v1")
        close_connection(rc)
        rc = open_connection(receiver)
        p2 = fetch_page(stream, sc, ctx, cursor=cursor, page_size=2)
        _expect(p2["ok"] is True and len(p2["events"]) == 2, "page2 fetch failed")
        a2 = apply_page(receiver, rc, ctx, p2)
        _expect(a2["ok"] is True and a2["applied"] == 2 and a2["replayed"] is False, "page2 apply")
        st2 = receiver_state(receiver, rc, ctx)
        _expect(
            st2["projection_rows"] == 2
            and st2["active_rows"] == 2
            and st2["dedup_rows"] == 4
            and st2["last_sequence_no"] == 4
            and entity_state(receiver, rc, ctx, "ent-a")["version"] == 2
            and entity_state(receiver, rc, ctx, "ent-a")["value"] == "one2"
            and entity_state(receiver, rc, ctx, "ent-b")["version"] == 2
            and entity_state(receiver, rc, ctx, "ent-b")["value"] == "two2",
            "page2 actual rows",
        )
        replay_before = receiver_state(receiver, rc, ctx)
        replay_entity_before = entity_state(receiver, rc, ctx, "ent-a")
        replay = apply_page(receiver, rc, ctx, p2)
        replay_after = receiver_state(receiver, rc, ctx)
        _expect(
            replay["ok"] is True
            and replay["replayed"] is True
            and replay["applied"] == 0
            and replay["duplicates"] == 2
            and replay_after == replay_before
            and entity_state(receiver, rc, ctx, "ent-a") == replay_entity_before,
            "same-page replay no effect",
        )
        p3 = fetch_page(stream, sc, ctx, cursor=p2["next_cursor"], page_size=2)
        _expect(p3["ok"] is True and len(p3["events"]) == 2, "page3 fetch failed")
        a3 = apply_page(receiver, rc, ctx, p3)
        _expect(a3["ok"] is True and a3["applied"] == 2 and a3["replayed"] is False, "page3 apply")
        close_connection(rc)
        rc = open_connection(receiver)
        st3 = receiver_state(receiver, rc, ctx)
        _expect(
            st3["projection_rows"] == 3
            and st3["active_rows"] == 2
            and st3["deleted_rows"] == 1
            and st3["dedup_rows"] == 6
            and st3["last_sequence_no"] == 6
            and st3["state_rows"] == 1
            and st3["cursor"] == p3["next_cursor"],
            "page3 actual rows",
        )
        ent_a = entity_state(receiver, rc, ctx, "ent-a")
        ent_c = entity_state(receiver, rc, ctx, "ent-c")
        _expect(
            ent_a is not None
            and ent_a["version"] == 3
            and ent_a["state"] == "deleted"
            and ent_a["value"] == ""
            and ent_a["last_event_id"] == "evt-a5"
            and ent_c is not None
            and ent_c["state"] == "active"
            and ent_c["value"] == "three",
            "tombstone and entity rows",
        )
        tail = fetch_page(stream, sc, ctx, cursor=p3["next_cursor"], page_size=2)
        _expect(
            tail["ok"] is True
            and tail["events"] == []
            and tail["has_more"] is False
            and tail["next_cursor"] == p3["next_cursor"],
            "tail page fetch",
        )
        tail_before = receiver_state(receiver, rc, ctx)
        tail_res = apply_page(receiver, rc, ctx, tail)
        _expect(
            tail_res["ok"] is True
            and tail_res["replayed"] is True
            and tail_res["applied"] == 0
            and tail_res["last_sequence_no"] == 6
            and receiver_state(receiver, rc, ctx) == tail_before,
            "tail page duplicate",
        )
        source_after = _file_digest(stream["path"])
        anchors_ok = (
            source_before == source_after
            and d22.verify_workspace_anchors(anchors) is True
        )
        final_state = receiver_state(receiver, rc, ctx)
        summary.update(
            {
                "pages_applied": 3,
                "events_applied": 6,
                "dedup_rows": final_state["dedup_rows"],
                "projection_rows": final_state["projection_rows"],
                "active_rows": final_state["active_rows"],
                "deleted_rows": final_state["deleted_rows"],
                "replay_applied": replay["applied"],
                "replay_duplicates": replay["duplicates"],
                "tail_page_events": len(tail["events"]),
                "state_rows": final_state["state_rows"],
            }
        )
        checks.update(
            {
                "pages_apply_in_order_actual_rows_match": True,
                "close_reopen_resumes_and_replay_no_effect": True,
                "empty_tail_page_duplicate_keeps_cursor": True,
                "cursor_opaque_distinct_from_event_and_entity_version": True,
                "source_anchors_protected": anchors_ok,
            }
        )
    except Exception:
        pass
    finally:
        cleanup_ok = _cleanup_case(ws, stream, receiver, [sc, rc])
        checks["cleanup_ok"] = cleanup_ok
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_resync_snapshot(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "resync_required_and_snapshot_recovery"
    checks, summary = _new_scenario(name)
    ws, anchors, stream, receiver = create_d25_workspace(owned_workspaces)
    sc: sqlite3.Connection | None = None
    rc: sqlite3.Connection | None = None
    cleanup_ok = False
    try:
        ctx = make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        profile_ctx = make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "profile.events"
        )
        sc = open_connection(stream)
        rc = open_connection(receiver)
        append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-a", version=1, value="one", event_id="evt-r1", sequence_no=1)
        append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-b", version=1, value="two", event_id="evt-r2", sequence_no=2)
        old_snapshot = fetch_snapshot(stream, sc, ctx)["snapshot"]
        append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-a", version=2, value="one2", event_id="evt-r3", sequence_no=3)
        append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-b", version=2, value="two2", event_id="evt-r4", sequence_no=4)
        append_event(stream, sc, ctx, event_type="entity.deleted", entity_id="ent-a", version=3, event_id="evt-r5", sequence_no=5)
        append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-c", version=1, value="three", event_id="evt-r6", sequence_no=6)
        append_event(stream, sc, profile_ctx, event_type="entity.upsert", entity_id="ent-p", version=1, value="profile", event_id="evt-p1", sequence_no=1)
        p1 = fetch_page(stream, sc, ctx, page_size=2)
        a1 = apply_page(receiver, rc, ctx, p1)
        _expect(a1["ok"] and a1["last_sequence_no"] == 2, "p1 apply")
        p2 = fetch_page(stream, sc, ctx, cursor=p1["next_cursor"], page_size=2)
        p3 = fetch_page(stream, sc, ctx, cursor=p2["next_cursor"], page_size=2)
        _expect(
            p2["events"][0]["sequence_no"] == 3
            and p3["events"][0]["sequence_no"] == 5,
            "pagination fixtures",
        )
        before_bad = receiver_state(receiver, rc, ctx)
        bad = apply_page(receiver, rc, ctx, p3)
        _expect(
            bad["ok"] is False
            and bad["code"] == "resync_required"
            and bad.get("snapshot_required") is True
            and receiver_state(receiver, rc, ctx) == before_bad,
            "out of order page",
        )
        summary["out_of_order_resync"] += 1
        source_before_ops = _file_digest(stream["path"])
        snap_res = fetch_snapshot(stream, sc, ctx)
        _expect(
            snap_res["ok"] is True
            and snap_res["snapshot"]["captured_sequence_no"] == 6
            and len(snap_res["snapshot"]["event_ledger"]) == 6,
            "current snapshot",
        )
        cur_snapshot = snap_res["snapshot"]
        summary["snapshot_history_identities"] = len(cur_snapshot["event_ledger"])
        applied_snap = apply_snapshot(receiver, rc, ctx, cur_snapshot)
        _expect(
            applied_snap["ok"] is True
            and applied_snap["replayed"] is False
            and applied_snap["captured_sequence_no"] == 6,
            "snapshot apply",
        )
        summary["snapshots_applied"] += 1
        snap_state = receiver_state(receiver, rc, ctx)
        _expect(
            snap_state["projection_rows"] == 3
            and snap_state["active_rows"] == 2
            and snap_state["deleted_rows"] == 1
            and snap_state["dedup_rows"] == 6
            and snap_state["last_sequence_no"] == 6
            and snap_state["cursor"] == cur_snapshot["next_cursor"],
            "snapshot actual rows",
        )
        _expect(entity_state(receiver, rc, ctx, "ent-a")["state"] == "deleted", "snapshot tombstone")
        stale_before = receiver_state(receiver, rc, ctx)
        stale_entity_before = entity_state(receiver, rc, ctx, "ent-a")
        stale = apply_snapshot(receiver, rc, ctx, old_snapshot)
        _expect(
            stale["ok"] is False
            and stale["code"] == "resync_required"
            and stale.get("snapshot_required") is True
            and receiver_state(receiver, rc, ctx) == stale_before
            and entity_state(receiver, rc, ctx, "ent-a") == stale_entity_before,
            "stale snapshot",
        )
        summary["stale_snapshot_rejections"] += 1
        profile_snapshot = fetch_snapshot(stream, sc, profile_ctx)["snapshot"]
        cross_a = apply_snapshot(receiver, rc, ctx, profile_snapshot)
        cross_b = apply_snapshot(receiver, rc, profile_ctx, cur_snapshot)
        _expect(
            cross_a["ok"] is False
            and cross_a["code"] == "resync_required"
            and cross_b["ok"] is False
            and cross_b["code"] == "resync_required"
            and receiver_state(receiver, rc, ctx) == stale_before,
            "cross scope snapshot",
        )
        summary["cross_scope_snapshot_rejections"] += 2
        tampered_value = json.loads(json.dumps(cur_snapshot))
        tampered_value["entities"][0]["value"] = "tampered"
        tampered_digest = json.loads(json.dumps(cur_snapshot))
        tampered_digest["snapshot_digest"] = "0" * 64
        inv_a = apply_snapshot(receiver, rc, ctx, tampered_value)
        inv_b = apply_snapshot(receiver, rc, ctx, tampered_digest)
        _expect(
            inv_a["ok"] is False
            and inv_a["code"] == "schema_validation_failed"
            and inv_b["ok"] is False
            and inv_b["code"] == "schema_validation_failed"
            and receiver_state(receiver, rc, ctx) == stale_before,
            "invalid snapshot",
        )
        summary["invalid_snapshot_rejections"] += 2
        dup_snap = apply_snapshot(receiver, rc, ctx, cur_snapshot)
        _expect(
            dup_snap["ok"] is True
            and dup_snap["replayed"] is True
            and dup_snap["applied_entities"] == 0
            and receiver_state(receiver, rc, ctx) == stale_before,
            "duplicate snapshot",
        )
        summary["duplicate_snapshot_replays"] += 1
        _expect(_file_digest(stream["path"]) == source_before_ops, "receiver operations mutated source")
        append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-d", version=1, value="four", event_id="evt-r7", sequence_no=7)
        p7 = fetch_page(stream, sc, ctx, cursor=cur_snapshot["next_cursor"], page_size=2)
        _expect(p7["ok"] and len(p7["events"]) == 1 and p7["events"][0]["sequence_no"] == 7, "post snapshot page")
        a7 = apply_page(receiver, rc, ctx, p7)
        _expect(a7["ok"] and a7["applied"] == 1 and a7["last_sequence_no"] == 7, "post snapshot apply")
        summary["incremental_after_snapshot"] += 1
        state7 = receiver_state(receiver, rc, ctx)
        _expect(
            state7["projection_rows"] == 4
            and state7["active_rows"] == 3
            and state7["dedup_rows"] == 7
            and entity_state(receiver, rc, ctx, "ent-d")["value"] == "four",
            "post snapshot rows",
        )
        set_deletion_watermark(stream, sc, ctx, 5, purge_events=True)
        wm_reject = fetch_page(stream, sc, ctx, cursor=a7["next_cursor"], page_size=2)
        _expect(
            wm_reject["ok"] is False
            and wm_reject["code"] == "resync_required"
            and wm_reject.get("snapshot_required") is True
            and receiver_state(receiver, rc, ctx) == state7,
            "watermark gap",
        )
        summary["watermark_resync"] += 1
        wm_snapshot = fetch_snapshot(stream, sc, ctx)["snapshot"]
        _expect(
            wm_snapshot["captured_sequence_no"] == 7
            and wm_snapshot["deletion_watermark"] == 5,
            "watermark snapshot",
        )
        wm_snap_res = apply_snapshot(receiver, rc, ctx, wm_snapshot)
        _expect(wm_snap_res["ok"] is True and wm_snap_res["replayed"] is False, "watermark snapshot apply")
        summary["snapshots_applied"] += 1
        wm_state = receiver_state(receiver, rc, ctx)
        _expect(
            wm_state["last_sequence_no"] == 7
            and wm_state["deletion_watermark"] == 5
            and wm_state["projection_rows"] == 4
            and wm_state["dedup_rows"] == 7,
            "watermark state",
        )
        stale_watermark = apply_snapshot(receiver, rc, ctx, cur_snapshot)
        _expect(
            stale_watermark["ok"] is False
            and stale_watermark["code"] == "resync_required"
            and wm_state == receiver_state(receiver, rc, ctx),
            "stale snapshot after watermark",
        )
        summary["stale_snapshot_rejections"] += 1
        append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-d", version=2, value="four2", event_id="evt-r8", sequence_no=8)
        p8 = fetch_page(stream, sc, ctx, cursor=wm_snapshot["next_cursor"], page_size=2)
        _expect(p8["ok"] and len(p8["events"]) == 1 and p8["events"][0]["sequence_no"] == 8, "watermark incremental page")
        a8 = apply_page(receiver, rc, ctx, p8)
        _expect(
            a8["ok"]
            and a8["applied"] == 1
            and a8["last_sequence_no"] == 8
            and a8["deletion_watermark"] == 5
            and entity_state(receiver, rc, ctx, "ent-d")["value"] == "four2",
            "watermark incremental apply",
        )
        summary["incremental_after_snapshot"] += 1
        state8 = receiver_state(receiver, rc, ctx)
        _expect(state8["dedup_rows"] == 8, "post watermark ledger rows")
        new_generation = rotate_server_instance(stream, sc, "srv-instance-2")
        _expect(new_generation == 2, "rotate instance")
        template_ctx = make_context("owner-alpha", "character-alpha", "pairing-alpha", "memory.events")
        rot_reject = fetch_page(stream, sc, template_ctx, cursor=a8["next_cursor"], page_size=2)
        _expect(
            rot_reject["ok"] is False
            and rot_reject["code"] == "resync_required"
            and rot_reject.get("snapshot_required") is True
            and receiver_state(receiver, rc, ctx) == state8,
            "instance rotation cursor",
        )
        summary["instance_rotation_resync"] += 1
        new_snap = fetch_snapshot(stream, sc, ctx)["snapshot"]
        _expect(
            new_snap["instance_generation"] == 2
            and new_snap["captured_sequence_no"] == 0
            and new_snap["entities"] == []
            and new_snap["event_ledger"] == [],
            "new instance snapshot",
        )
        new_snap_res = apply_snapshot(receiver, rc, ctx, new_snap)
        _expect(new_snap_res["ok"] is True and new_snap_res["replayed"] is False, "new instance snapshot apply")
        summary["snapshots_applied"] += 1
        new_state = receiver_state(receiver, rc, ctx)
        _expect(
            new_state["instance_generation"] == 2
            and new_state["projection_rows"] == 0
            and new_state["dedup_rows"] == 0
            and new_state["last_sequence_no"] == 0,
            "new generation reset",
        )
        old_gen = apply_snapshot(receiver, rc, ctx, wm_snapshot)
        _expect(
            old_gen["ok"] is False
            and old_gen["code"] == "resync_required"
            and old_gen.get("snapshot_required") is True
            and receiver_state(receiver, rc, ctx) == new_state,
            "old generation snapshot",
        )
        summary["stale_snapshot_rejections"] += 1
        append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-new", version=1, value="fresh", event_id="evt-n1", sequence_no=1)
        pn = fetch_page(stream, sc, ctx, cursor=new_snap["next_cursor"], page_size=2)
        _expect(
            pn["ok"] is True
            and len(pn["events"]) == 1
            and pn["events"][0]["sequence_no"] == 1
            and pn["server_instance_id"] == "srv-instance-2",
            "new instance page",
        )
        an = apply_page(receiver, rc, ctx, pn)
        _expect(an["ok"] is True and an["applied"] == 1 and an["last_sequence_no"] == 1, "new instance apply")
        final_state = receiver_state(receiver, rc, ctx)
        _expect(
            final_state["projection_rows"] == 1
            and final_state["active_rows"] == 1
            and final_state["dedup_rows"] == 1
            and entity_state(receiver, rc, ctx, "ent-new")["value"] == "fresh"
            and entity_state(receiver, rc, ctx, "ent-a") is None,
            "new generation actual rows",
        )
        summary["new_generation_projection_rows"] = final_state["projection_rows"]
        # Fixture writes happen after mutations; anchors must remain intact.
        checks.update(
            {
                "out_of_order_page_requires_snapshot_no_partial_apply": True,
                "trusted_snapshot_restores_current_projection_and_cursor": True,
                "stale_cross_scope_invalid_snapshot_rejected_no_regress": True,
                "duplicate_snapshot_no_change_and_incremental_after_snapshot": True,
                "deletion_watermark_gap_resync_and_snapshot_resume": True,
                "server_instance_rotation_resync_and_new_generation_snapshot": True,
                "source_anchors_protected": d22.verify_workspace_anchors(anchors) is True,
            }
        )
    except Exception:
        pass
    finally:
        cleanup_ok = _cleanup_case(ws, stream, receiver, [sc, rc])
        checks["cleanup_ok"] = cleanup_ok
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _scenario_scope_atomicity(
    owned_workspaces: list[Path] | None = None,
) -> dict[str, Any]:
    name = "scope_version_tombstone_and_atomic_boundaries"
    checks, summary = _new_scenario(name)
    ws, anchors, stream, receiver = create_d25_workspace(owned_workspaces)
    sc: sqlite3.Connection | None = None
    rc: sqlite3.Connection | None = None
    cleanup_ok = False
    try:
        ctx = make_context("owner-alpha", "character-alpha", "pairing-alpha", "memory.events")
        profile_ctx = make_context("owner-alpha", "character-alpha", "pairing-alpha", "profile.events")
        pair2_ctx = make_context("owner-alpha", "character-alpha", "pairing-alpha-2", "memory.events")
        char2_ctx = make_context("owner-alpha", "character-alpha-2", "pairing-char2", "memory.events")
        beta_ctx = make_context("owner-beta", "character-beta", "pairing-beta", "memory.events")
        sc = open_connection(stream)
        for seq, spec in enumerate(
            (
                ("evt-m1", "entity.upsert", "ent-m", 1, "m1"),
                ("evt-m2", "entity.upsert", "ent-m", 2, "m2"),
                ("evt-m3", "entity.upsert", "ent-m", 3, "m3"),
                ("evt-m4", "entity.upsert", "ent-m", 4, "m4"),
                ("evt-m5", "entity.upsert", "ent-m", 5, "m5"),
                ("evt-m6", "entity.upsert", "ent-n", 1, "n1"),
            ),
            1,
        ):
            event_id, event_type, entity_id, version, value = spec
            append_event(stream, sc, ctx, event_type=event_type, entity_id=entity_id, version=version, value=value, event_id=event_id, sequence_no=seq)
        for seq, spec in enumerate(
            (
                ("evt-u1", "entity.upsert", "ent-m", 1, "one"),
                ("evt-u2", "entity.upsert", "ent-m", 2, "two"),
                ("evt-u3", "entity.upsert", "ent-m", 1, "stale-old"),
            ),
            1,
        ):
            event_id, event_type, entity_id, version, value = spec
            append_event(stream, sc, profile_ctx, event_type=event_type, entity_id=entity_id, version=version, value=value, event_id=event_id, sequence_no=seq)
        for seq, spec in enumerate(
            (
                ("evt-t1", "entity.upsert", "ent-t", 1, "active", None),
                ("evt-t2", "entity.deleted", "ent-t", 2, None, None),
                ("evt-t3", "entity.upsert", "ent-t", 3, "resurrect", None),
            ),
            1,
        ):
            event_id, event_type, entity_id, version, value, _ = spec
            append_event(stream, sc, pair2_ctx, event_type=event_type, entity_id=entity_id, version=version, value=value, event_id=event_id, sequence_no=seq)
        append_event(stream, sc, char2_ctx, event_type="entity.upsert", entity_id="ent-i", version=1, value="isolated", event_id="evt-i1", sequence_no=1)
        source_before = _file_digest(stream["path"])
        rc = open_connection(receiver)
        p1 = fetch_page(stream, sc, ctx, page_size=2)
        main_cursor = p1["next_cursor"]
        r1 = apply_page(receiver, rc, ctx, p1)
        _expect(r1["ok"] and r1["applied"] == 2 and r1["last_sequence_no"] == 2, "main p1")
        main_p1_state = receiver_state(receiver, rc, ctx)
        main_p1_entity = entity_state(receiver, rc, ctx, "ent-m")
        _expect(
            main_p1_state["projection_rows"] == 1
            and main_p1_state["dedup_rows"] == 2
            and main_p1_entity["version"] == 2
            and main_p1_entity["value"] == "m2",
            "main p1 rows",
        )
        replay = apply_page(receiver, rc, ctx, p1)
        _expect(
            replay["ok"]
            and replay["replayed"] is True
            and replay["applied"] == 0
            and replay["duplicates"] == 2
            and receiver_state(receiver, rc, ctx) == main_p1_state,
            "main p1 replay",
        )
        profile_probe = fetch_page(stream, sc, profile_ctx, page_size=2)
        pair2_probe = fetch_page(stream, sc, pair2_ctx, page_size=2)
        for other_ctx, probe in (
            (profile_ctx, profile_probe),
            (pair2_ctx, pair2_probe),
        ):
            other_before = receiver_state(receiver, rc, other_ctx)
            attack_page = json.loads(json.dumps(p1))
            attack_page["next_cursor"] = probe["next_cursor"]
            attack_res = apply_page(receiver, rc, other_ctx, attack_page)
            _expect(
                attack_res["ok"] is False
                and attack_res["code"] == "resync_required"
                and attack_res.get("snapshot_required") is True
                and receiver_state(receiver, rc, other_ctx) == other_before,
                "page scope binding rejects swapped cursor",
            )
            summary["cross_scope_page_binding_rejections"] += 1
        replay_conflict = json.loads(json.dumps(p1))
        replay_conflict["events"][1]["envelope"]["payload"]["value"] = "m2-changed"
        replay_conflict["events"][1]["envelope"]["payload_hash"] = _payload_hash(
            replay_conflict["events"][1]["envelope"]["payload"]
        )
        replay_conflict_res = apply_page(receiver, rc, ctx, replay_conflict)
        _expect(
            replay_conflict_res["ok"] is False
            and replay_conflict_res["code"] == "event_conflict"
            and receiver_state(receiver, rc, ctx) == main_p1_state
            and entity_state(receiver, rc, ctx, "ent-m") == main_p1_entity,
            "committed page replay hash conflict",
        )
        summary["replay_conflict_rejections"] += 1
        p2 = fetch_page(stream, sc, ctx, cursor=main_cursor, page_size=2)
        _expect(p2["ok"] and [e["sequence_no"] for e in p2["events"]] == [3, 4], "main p2")
        conflict_page = json.loads(json.dumps(p2))
        conflict_page["events"][0]["envelope"]["event_id"] = "evt-m1"
        conflict_res = apply_page(receiver, rc, ctx, conflict_page)
        _expect(
            conflict_res["ok"] is False
            and conflict_res["code"] == "event_conflict"
            and receiver_state(receiver, rc, ctx) == main_p1_state
            and entity_state(receiver, rc, ctx, "ent-m") == main_p1_entity,
            "same id different hash conflict",
        )
        summary["same_event_conflicts"] += 1
        digest_page = json.loads(json.dumps(p2))
        digest_page["events"][0]["envelope"]["payload"]["value"] = "tampered"
        digest_res = apply_page(receiver, rc, ctx, digest_page)
        _expect(
            digest_res["ok"] is False
            and digest_res["code"] == "schema_validation_failed"
            and receiver_state(receiver, rc, ctx) == main_p1_state,
            "payload digest mismatch",
        )
        summary["digest_mismatch_rejections"] += 1
        def fail_after_first(stage: str) -> None:
            if stage == "after_event_apply":
                raise RuntimeError("synthetic failure secret-marker")
        fault_res = apply_page(receiver, rc, ctx, p2, fault_hook=fail_after_first)
        _expect(
            fault_res["ok"] is False
            and fault_res["code"] == "synthetic_failure"
            and "secret-marker" not in json.dumps(fault_res)
            and receiver_state(receiver, rc, ctx) == main_p1_state
            and entity_state(receiver, rc, ctx, "ent-m") == main_p1_entity,
            "mid page fault rollback",
        )
        summary["fault_rollback_pages"] += 1
        p2_res = apply_page(receiver, rc, ctx, p2)
        _expect(p2_res["ok"] and p2_res["applied"] == 2 and p2_res["last_sequence_no"] == 4, "retry p2")
        p3 = fetch_page(stream, sc, ctx, cursor=p2["next_cursor"], page_size=2)
        _expect(p3["ok"] and [e["sequence_no"] for e in p3["events"]] == [5, 6], "main p3")
        def fail_after_commit(stage: str) -> None:
            if stage == "after_commit":
                raise RuntimeError("response lost secret-marker")
        lost_res = apply_page(receiver, rc, ctx, p3, fault_hook=fail_after_commit)
        _expect(lost_res["ok"] is False and lost_res["code"] == "synthetic_failure", "after commit failure result")
        committed_state = receiver_state(receiver, rc, ctx)
        _expect(
            committed_state["last_sequence_no"] == 6
            and committed_state["projection_rows"] == 2
            and committed_state["dedup_rows"] == 6
            and entity_state(receiver, rc, ctx, "ent-m")["value"] == "m5",
            "after commit committed rows",
        )
        close_connection(rc)
        rc = open_connection(receiver)
        lost_replay = apply_page(receiver, rc, ctx, p3)
        _expect(
            lost_replay["ok"]
            and lost_replay["replayed"] is True
            and lost_replay["applied"] == 0
            and lost_replay["duplicates"] == 2
            and receiver_state(receiver, rc, ctx) == committed_state,
            "after commit replay",
        )
        summary["response_lost_replays"] += 1
        _expect(_file_digest(stream["path"]) == source_before, "receiver operations mutated source")
        append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-m", version=5, value="m5", event_id="evt-m5", sequence_no=7)
        source_before = _file_digest(stream["path"])
        dup_page = fetch_page(stream, sc, ctx, cursor=p3["next_cursor"], page_size=2)
        _expect(
            dup_page["ok"] is True
            and len(dup_page["events"]) == 1
            and dup_page["events"][0]["sequence_no"] == 7
            and dup_page["events"][0]["envelope"]["event_id"] == "evt-m5",
            "duplicate event page",
        )
        dup_before = receiver_state(receiver, rc, ctx)
        dup_ent_before = entity_state(receiver, rc, ctx, "ent-m")
        dup_res = apply_page(receiver, rc, ctx, dup_page)
        dup_state = receiver_state(receiver, rc, ctx)
        _expect(
            dup_res["ok"] is True
            and dup_res["applied"] == 0
            and dup_res["duplicates"] == 1
            and dup_res["replayed"] is False
            and dup_state["last_sequence_no"] == 7
            and dup_state["projection_rows"] == dup_before["projection_rows"]
            and dup_state["dedup_rows"] == dup_before["dedup_rows"]
            and entity_state(receiver, rc, ctx, "ent-m") == dup_ent_before,
            "duplicate event no extra effect",
        )
        summary["duplicate_event_no_effect"] = 1
        profile_p1 = fetch_page(stream, sc, profile_ctx, page_size=2)
        pr1 = apply_page(receiver, rc, profile_ctx, profile_p1)
        _expect(pr1["ok"] and pr1["applied"] == 2 and pr1["last_sequence_no"] == 2, "profile p1")
        profile_p2 = fetch_page(stream, sc, profile_ctx, cursor=profile_p1["next_cursor"], page_size=2)
        _expect(profile_p2["ok"] and [e["sequence_no"] for e in profile_p2["events"]] == [3], "profile p2")
        profile_before = receiver_state(receiver, rc, profile_ctx)
        profile_entity_before = entity_state(receiver, rc, profile_ctx, "ent-m")
        _expect(
            profile_before["projection_rows"] == 1
            and profile_before["dedup_rows"] == 2
            and profile_entity_before["version"] == 2
            and profile_entity_before["value"] == "two",
            "profile rows",
        )
        stale_res = apply_page(receiver, rc, profile_ctx, profile_p2)
        _expect(
            stale_res["ok"] is False
            and stale_res["code"] == "version_conflict"
            and receiver_state(receiver, rc, profile_ctx) == profile_before
            and entity_state(receiver, rc, profile_ctx, "ent-m") == profile_entity_before,
            "stale update rejected",
        )
        summary["stale_update_rejections"] += 1
        profile_snapshot = fetch_snapshot(stream, sc, profile_ctx)["snapshot"]
        _expect(
            profile_snapshot["captured_sequence_no"] == 3
            and len(profile_snapshot["entities"]) == 1
            and profile_snapshot["entities"][0]["version"] == 2,
            "authoritative profile snapshot",
        )
        def fail_snapshot(stage: str) -> None:
            if stage == "snapshot_after_insert":
                raise RuntimeError("snapshot fault secret-marker")
        snap_fault = apply_snapshot(receiver, rc, profile_ctx, profile_snapshot, fault_hook=fail_snapshot)
        _expect(
            snap_fault["ok"] is False
            and snap_fault["code"] == "synthetic_failure"
            and receiver_state(receiver, rc, profile_ctx) == profile_before
            and entity_state(receiver, rc, profile_ctx, "ent-m") == profile_entity_before,
            "snapshot fault rollback",
        )
        summary["snapshot_fault_rollbacks"] += 1
        profile_snap_res = apply_snapshot(receiver, rc, profile_ctx, profile_snapshot)
        _expect(profile_snap_res["ok"] is True and profile_snap_res["replayed"] is False, "profile snapshot apply")
        profile_after = receiver_state(receiver, rc, profile_ctx)
        _expect(
            profile_after["projection_rows"] == 1
            and profile_after["dedup_rows"] == 3
            and profile_after["last_sequence_no"] == 3
            and entity_state(receiver, rc, profile_ctx, "ent-m")["version"] == 2
            and entity_state(receiver, rc, profile_ctx, "ent-m")["value"] == "two",
            "profile snapshot actual rows",
        )
        pair_p1 = fetch_page(stream, sc, pair2_ctx, page_size=2)
        pt1 = apply_page(receiver, rc, pair2_ctx, pair_p1)
        _expect(pt1["ok"] and pt1["applied"] == 2 and pt1["last_sequence_no"] == 2, "pair2 p1")
        pair_p2 = fetch_page(stream, sc, pair2_ctx, cursor=pair_p1["next_cursor"], page_size=2)
        _expect(pair_p2["ok"] and [e["sequence_no"] for e in pair_p2["events"]] == [3], "pair2 p2")
        pair_before = receiver_state(receiver, rc, pair2_ctx)
        pair_entity_before = entity_state(receiver, rc, pair2_ctx, "ent-t")
        _expect(
            pair_before["deleted_rows"] == 1
            and pair_entity_before["state"] == "deleted"
            and pair_entity_before["version"] == 2,
            "pair2 tombstone rows",
        )
        resurrect = apply_page(receiver, rc, pair2_ctx, pair_p2)
        _expect(
            resurrect["ok"] is False
            and resurrect["code"] == "state_conflict"
            and receiver_state(receiver, rc, pair2_ctx) == pair_before
            and entity_state(receiver, rc, pair2_ctx, "ent-t") == pair_entity_before,
            "tombstone resurrect rejected",
        )
        summary["tombstone_resurrect_rejections"] += 1
        char_p1 = fetch_page(stream, sc, char2_ctx, page_size=2)
        ci = apply_page(receiver, rc, char2_ctx, char_p1)
        _expect(ci["ok"] and ci["applied"] == 1 and receiver_state(receiver, rc, char2_ctx)["projection_rows"] == 1, "char2 apply")
        cross_rejections = 0
        for other_ctx in (profile_ctx, pair2_ctx, char2_ctx, beta_ctx):
            before_other = receiver_state(receiver, rc, other_ctx)
            cross_fetch = fetch_page(stream, sc, other_ctx, cursor=main_cursor, page_size=2)
            _expect(
                cross_fetch["ok"] is False
                and cross_fetch["code"] == "resync_required"
                and cross_fetch.get("snapshot_required") is True
                and receiver_state(receiver, rc, other_ctx) == before_other,
                "cross scope cursor fetch",
            )
            cross_rejections += 1
        unknown_cursor = fetch_page(stream, sc, ctx, cursor="cur.unknown.bad", page_size=2)
        _expect(
            unknown_cursor["ok"] is False
            and unknown_cursor["code"] == "resync_required"
            and unknown_cursor.get("snapshot_required") is True,
            "unknown cursor",
        )
        profile_before_cross = receiver_state(receiver, rc, profile_ctx)
        cross_apply = apply_page(receiver, rc, profile_ctx, p2)
        _expect(
            cross_apply["ok"] is False
            and cross_apply["code"] == "resync_required"
            and receiver_state(receiver, rc, profile_ctx) == profile_before_cross,
            "cross scope page apply",
        )
        cross_rejections += 1
        summary["cross_scope_cursor_rejections"] = cross_rejections
        main_final = receiver_state(receiver, rc, ctx)
        profile_final = receiver_state(receiver, rc, profile_ctx)
        pair_final = receiver_state(receiver, rc, pair2_ctx)
        char_final = receiver_state(receiver, rc, char2_ctx)
        main_ent = entity_state(receiver, rc, ctx, "ent-m")
        profile_ent = entity_state(receiver, rc, profile_ctx, "ent-m")
        pair_ent = entity_state(receiver, rc, pair2_ctx, "ent-t")
        char_ent = entity_state(receiver, rc, char2_ctx, "ent-i")
        _expect(
            main_final["projection_rows"] == 2
            and main_final["dedup_rows"] == 6
            and main_final["last_sequence_no"] == 7
            and main_ent["version"] == 5
            and main_ent["value"] == "m5"
            and profile_final["projection_rows"] == 1
            and profile_final["dedup_rows"] == 3
            and profile_final["last_sequence_no"] == 3
            and profile_ent["version"] == 2
            and profile_ent["value"] == "two"
            and pair_final["projection_rows"] == 1
            and pair_final["deleted_rows"] == 1
            and pair_final["dedup_rows"] == 2
            and pair_ent["state"] == "deleted"
            and char_final["projection_rows"] == 1
            and char_ent["state"] == "active"
            and char_ent["value"] == "isolated",
            "scope projections isolated",
        )
        summary["scope_projection_rows_isolated"] = 4
        _expect(source_before == _file_digest(stream["path"]), "source unchanged")
        checks.update(
            {
                "stale_update_and_tombstone_resurrect_rejected_actual_rows_unchanged": True,
                "same_page_replay_and_same_event_duplicate_no_extra_effect": True,
                "same_id_different_hash_and_digest_mismatch_conflict_rollback": True,
                "mid_page_fault_rolls_back_data_dedup_cursor_and_retry_once": True,
                "response_lost_after_commit_reopen_replay_no_duplicate": True,
                "snapshot_mid_fault_rolls_back_and_retry_succeeds": True,
                "different_scopes_cursors_and_projections_isolated": True,
                "source_anchors_protected": d22.verify_workspace_anchors(anchors) is True,
            }
        )
    except Exception:
        pass
    finally:
        cleanup_ok = _cleanup_case(ws, stream, receiver, [sc, rc])
        checks["cleanup_ok"] = cleanup_ok
    return {"passed": all(checks.values()), "checks": checks, "summary": summary}


def _summary_success_valid(name: str, summary: dict[str, Any]) -> bool:
    if name == "paged_incremental_replay_and_reopen":
        return bool(
            summary["pages_applied"] == 3
            and summary["events_applied"] == 6
            and summary["dedup_rows"] == 6
            and summary["projection_rows"] == 3
            and summary["active_rows"] == 2
            and summary["deleted_rows"] == 1
            and summary["replay_applied"] == 0
            and summary["replay_duplicates"] == 2
            and summary["tail_page_events"] == 0
            and summary["state_rows"] == 1
        )
    if name == "resync_required_and_snapshot_recovery":
        return bool(
            summary["out_of_order_resync"] == 1
            and summary["snapshots_applied"] == 3
            and summary["stale_snapshot_rejections"] == 3
            and summary["invalid_snapshot_rejections"] == 2
            and summary["cross_scope_snapshot_rejections"] == 2
            and summary["duplicate_snapshot_replays"] == 1
            and summary["incremental_after_snapshot"] == 2
            and summary["watermark_resync"] == 1
            and summary["instance_rotation_resync"] == 1
            and summary["new_generation_projection_rows"] == 1
            and summary["snapshot_history_identities"] == 6
        )
    if name == "scope_version_tombstone_and_atomic_boundaries":
        return bool(
            summary["stale_update_rejections"] == 1
            and summary["tombstone_resurrect_rejections"] == 1
            and summary["same_event_conflicts"] == 1
            and summary["digest_mismatch_rejections"] == 1
            and summary["duplicate_event_no_effect"] == 1
            and summary["fault_rollback_pages"] == 1
            and summary["response_lost_replays"] == 1
            and summary["snapshot_fault_rollbacks"] == 1
            and summary["replay_conflict_rejections"] == 1
            and summary["cross_scope_page_binding_rejections"] == 2
            and summary["cross_scope_cursor_rejections"] == 5
            and summary["scope_projection_rows_isolated"] == 4
        )
    return False


def _scenario_failure(name: str) -> dict[str, Any]:
    return {
        "passed": False,
        "checks": {key: False for key in SCENARIO_CHECKS[name]},
        "summary": {key: 0 for key in SCENARIO_SUMMARY_KEYS[name]},
    }


def validate_pagination_recovery_report(report: Any) -> None:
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
        raise PaginationValidationError("report fields invalid")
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
        raise PaginationValidationError("report header invalid")
    scenarios = report["scenarios"]
    if type(scenarios) is not dict or set(scenarios) != set(SCENARIO_NAMES):
        raise PaginationValidationError("report scenarios invalid")
    all_passed = True
    for name in SCENARIO_NAMES:
        item = scenarios[name]
        if type(item) is not dict or set(item) != {"passed", "checks", "summary"}:
            raise PaginationValidationError("scenario fields invalid")
        if type(item["passed"]) is not bool:
            raise PaginationValidationError("scenario passed type invalid")
        checks = item["checks"]
        if (
            type(checks) is not dict
            or set(checks) != set(SCENARIO_CHECKS[name])
            or not all(type(checks[key]) is bool for key in SCENARIO_CHECKS[name])
        ):
            raise PaginationValidationError("scenario checks invalid")
        summary = item["summary"]
        if type(summary) is not dict or set(summary) != set(SCENARIO_SUMMARY_KEYS[name]):
            raise PaginationValidationError("scenario summary invalid")
        for key in SCENARIO_SUMMARY_KEYS[name]:
            if not _is_nonneg_int(summary[key]):
                raise PaginationValidationError("scenario summary type invalid")
        if item["passed"] is not all(checks.values()):
            raise PaginationValidationError("scenario passed/checks mismatch")
        if item["passed"] is True:
            if not _summary_success_valid(name, summary):
                raise PaginationValidationError("scenario summary success value invalid")
        else:
            all_passed = False
    cleanup = report["cleanup"]
    if (
        type(cleanup) is not dict
        or set(cleanup) != {"workspace_removed", "cleanup_scope"}
        or type(cleanup["workspace_removed"]) is not bool
        or cleanup["cleanup_scope"] != "current_drill_workspaces_only"
    ):
        raise PaginationValidationError("report cleanup invalid")
    if report["status"] != (
        "ok" if all_passed and cleanup["workspace_removed"] else "failed"
    ):
        raise PaginationValidationError("report status mismatch")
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
        "secret-marker",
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
        raise PaginationValidationError("report contains raw content or path")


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


def run_pagination_recovery_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    owned_workspaces: list[Path] = []
    for name, func in (
        ("paged_incremental_replay_and_reopen", _scenario_paged_reopen),
        ("resync_required_and_snapshot_recovery", _scenario_resync_snapshot),
        ("scope_version_tombstone_and_atomic_boundaries", _scenario_scope_atomicity),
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
    validate_pagination_recovery_report(report)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_pagination_recovery_drill.py",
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
            "D25 增量事件分页接收与快照恢复合成演练；仅自建本地合成工作区，"
            "无外部路径或任意命令参数。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D25 分页与快照恢复 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D25 专项单元测试"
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
                "test_pagination_recovery_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_pagination_recovery_drill()
    except Exception:
        report = _failure_report()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
