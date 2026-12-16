#!/usr/bin/env python3
"""D05 删除/撤权传播与旧备份防复活 + D06 恢复链路故障注入演练。

仅测试用途：在 spikes/data-integrity/.runtime/life-* 工具工作区内使用小型合成
SQLite 表和合成事件；不运行 Host/Core，不读取真实数据，不决定正式保留/权限策略。
信任假设：当前工作区内由本工具创建并带 authority_meta 账本摘要的源库是唯一
可信的当前删除/撤权权威；旧快照只作为经受哈希/结构/完整性校验的旧数据来源，
不能覆盖权威账本；无法核实权威时拒绝发布。本工具不做真实激活，也不承诺物理擦除。
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import unittest
import uuid
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import migration_drill as md  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import common_drill as cd  # noqa: E402

SCOPE_A = (lc.OWNER_ID, lc.CHAR_ID)
SCOPE_B = (lc.OTHER_OWNER_ID, lc.OTHER_OWNER_CHAR_ID)
SCOPES = (SCOPE_A, SCOPE_B)
SCOPE_LABELS = {SCOPE_A: "A", SCOPE_B: "B"}

SENTINEL_DELETED = "D05-DELETED-SOURCE-SENTINEL"
SENTINEL_DERIVED = "D05-DERIVED-CONTENT-SENTINEL"
SENTINEL_UNRELATED = "D05-UNRELATED-CONTENT-SENTINEL"
SENTINEL_OTHER_SCOPE = "D05-OTHER-SCOPE-CONTENT-SENTINEL"
CONTENT_SENTINELS = (
    SENTINEL_DELETED,
    SENTINEL_DERIVED,
    SENTINEL_UNRELATED,
    SENTINEL_OTHER_SCOPE,
)

AUTHORITY_FORMAT = "u-aetheria.recovery-drill-authority-v1"
SNAPSHOT_META_FORMAT = "u-aetheria.recovery-drill-snapshot-v1"
REPORT_FORMAT = "u-aetheria.recovery-drill-report-v1"
SNAPSHOT_NAME = "legacy-snapshot.sqlite3"
SNAPSHOT_META_NAME = "legacy-snapshot.json"
STAGING_PREFIX = lc.STAGING_PREFIX
IMPORT_INTERRUPT_EXIT = 96
AFTER_COMMIT_EXIT = 97
AFTER_PUBLISH_EXIT = 98
CHILD_TIMEOUT_SECONDS = 15.0
SNAPSHOT_META_KEYS = {
    "format",
    "format_version",
    "workspace_id",
    "nonce",
    "schema_version",
    "schema_fingerprint",
    "sha256",
    "size_bytes",
    "ledger_digest",
    "scope_watermarks",
    "created_at",
}
AUTHORITY_META_KEYS = {"format", "workspace_id", "nonce", "scopes", "ledger_digest"}
EXPECTED_ACTIVE_SEARCH = {
    "A": ["doc-unrelated"],
    "B": ["doc-direct", "doc-shared", "doc-unrelated"],
}
EXPECTED_AUTHORITY_ACTIVE_GRANTS = {
    "A": ["grant-unrelated"],
    "B": ["grant-main", "grant-old", "grant-unrelated"],
}
EXPECTED_AUTHORITY_ACTIVE_PAIRINGS = {
    "A": ["pair-unrelated"],
    "B": ["pair-main", "pair-unrelated"],
}
EXPECTED_AUTHORITY_PENDING_QUEUES = {
    "A": ["queue-unrelated-b"],
    "B": [
        "queue-direct",
        "queue-shared",
        "queue-source",
        "queue-unrelated-a",
        "queue-unrelated-b",
    ],
}
EXPECTED_AUTHORITY_VALID_CACHES = {
    "A": ["device-b/cache-device-b"],
    "B": [
        "device-a/cache-direct",
        "device-a/cache-shared",
        "device-a/cache-source",
        "device-b/cache-device-b",
    ],
}
EXPECTED_RECOVERED_EMPTY_SCOPE_MAP = {"A": [], "B": []}
BUSINESS_TABLES = (
    "sources",
    "evidences",
    "memories",
    "memory_evidences",
    "search_docs",
    "summaries",
    "context_items",
)
AUTH_STATE_TABLES = (
    "permission_grants",
    "pairings",
    "device_cache",
    "queue_items",
)
ISOLATION_SCHEMA_COLUMNS = (
    "owner_id",
    "character_id",
    "item_type",
    "item_id",
    "action",
    "reason",
)
RECEIPT_SCHEMA_COLUMNS = (
    "owner_id",
    "character_id",
    "operation_id",
    "kind",
    "target_type",
    "target_id",
    "recorded_at",
    "record_version",
    "authority_digest",
)
CURRENT_EVENTS = (
    {
        "operation_id": "op-delete-src-main",
        "owner_id": SCOPE_A[0],
        "character_id": SCOPE_A[1],
        "kind": "delete",
        "target_type": "source",
        "target_id": "src-main",
        "created_at": 1700000000200,
        "record_version": 2,
    },
    {
        "operation_id": "op-revoke-grant-main",
        "owner_id": SCOPE_A[0],
        "character_id": SCOPE_A[1],
        "kind": "revoke",
        "target_type": "grant",
        "target_id": "grant-main",
        "created_at": 1700000000200,
        "permission_version": 2,
        "record_version": 2,
    },
    {
        "operation_id": "op-revoke-pair-main",
        "owner_id": SCOPE_A[0],
        "character_id": SCOPE_A[1],
        "kind": "revoke",
        "target_type": "pairing",
        "target_id": "pair-main",
        "created_at": 1700000000300,
        "permission_version": 3,
        "record_version": 5,
    },
)
HISTORICAL_EVENTS = (
    {
        "operation_id": "op-hist-delete",
        "owner_id": SCOPE_A[0],
        "character_id": SCOPE_A[1],
        "kind": "delete",
        "target_type": "source",
        "target_id": "src-hist-deleted",
        "created_at": 1500000000100,
        "record_version": 1,
    },
    {
        "operation_id": "op-hist-revoke",
        "owner_id": SCOPE_A[0],
        "character_id": SCOPE_A[1],
        "kind": "revoke",
        "target_type": "grant",
        "target_id": "grant-old",
        "created_at": 1500000000200,
        "permission_version": 1,
        "record_version": 1,
    },
)

SCHEMA_V1_SQL = """
CREATE TABLE authority_meta(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE scope_watermarks(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    tombstone_watermark INTEGER NOT NULL,
    permission_watermark INTEGER NOT NULL,
    PRIMARY KEY(owner_id, character_id)
);
CREATE TABLE operations(
    operation_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('delete','revoke')),
    target_type TEXT NOT NULL CHECK(target_type IN ('source','grant','pairing')),
    target_id TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    record_version INTEGER NOT NULL CHECK(record_version > 0)
);
CREATE TABLE tombstones(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    target_type TEXT NOT NULL CHECK(target_type = 'source'),
    target_id TEXT NOT NULL,
    deleted_at INTEGER NOT NULL,
    operation_id TEXT NOT NULL REFERENCES operations(operation_id),
    record_version INTEGER NOT NULL CHECK(record_version > 0),
    PRIMARY KEY(owner_id, character_id, target_type, target_id)
);
CREATE TABLE revocations(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    subject_type TEXT NOT NULL CHECK(subject_type IN ('grant','pairing')),
    subject_id TEXT NOT NULL,
    revoked_at INTEGER NOT NULL,
    permission_version INTEGER NOT NULL CHECK(permission_version > 0),
    operation_id TEXT NOT NULL REFERENCES operations(operation_id),
    record_version INTEGER NOT NULL CHECK(record_version > 0),
    PRIMARY KEY(owner_id, character_id, subject_type, subject_id)
);
CREATE TABLE sources(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    content TEXT,
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('active','deleted')),
    PRIMARY KEY(owner_id, character_id, source_id)
);
CREATE TABLE evidences(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('active','invalidated')),
    PRIMARY KEY(owner_id, character_id, evidence_id),
    FOREIGN KEY(owner_id, character_id, source_id)
        REFERENCES sources(owner_id, character_id, source_id)
);
CREATE TABLE memories(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    content TEXT,
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('active','invalidated')),
    PRIMARY KEY(owner_id, character_id, memory_id)
);
CREATE TABLE memory_evidences(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    evidence_id TEXT NOT NULL,
    PRIMARY KEY(owner_id, character_id, memory_id, evidence_id),
    FOREIGN KEY(owner_id, character_id, memory_id)
        REFERENCES memories(owner_id, character_id, memory_id),
    FOREIGN KEY(owner_id, character_id, evidence_id)
        REFERENCES evidences(owner_id, character_id, evidence_id)
);
CREATE TABLE search_docs(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    doc_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    content TEXT,
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('active','invalidated')),
    PRIMARY KEY(owner_id, character_id, doc_id),
    FOREIGN KEY(owner_id, character_id, memory_id)
        REFERENCES memories(owner_id, character_id, memory_id)
);
CREATE TABLE summaries(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    summary_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    content TEXT,
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('active','invalidated')),
    PRIMARY KEY(owner_id, character_id, summary_id),
    FOREIGN KEY(owner_id, character_id, memory_id)
        REFERENCES memories(owner_id, character_id, memory_id)
);
CREATE TABLE context_items(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    context_id TEXT NOT NULL,
    memory_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('active','invalidated')),
    PRIMARY KEY(owner_id, character_id, context_id),
    FOREIGN KEY(owner_id, character_id, memory_id)
        REFERENCES memories(owner_id, character_id, memory_id)
);
CREATE TABLE queue_items(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    queue_id TEXT NOT NULL,
    target_type TEXT NOT NULL CHECK(target_type IN ('source','memory')),
    target_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('pending','cancelled')),
    PRIMARY KEY(owner_id, character_id, queue_id)
);
CREATE TABLE device_cache(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    cache_key TEXT NOT NULL,
    target_type TEXT NOT NULL CHECK(target_type IN ('source','memory')),
    target_id TEXT NOT NULL,
    content TEXT,
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('valid','invalidated')),
    PRIMARY KEY(owner_id, character_id, device_id, cache_key)
);
CREATE TABLE permission_grants(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    grant_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('active','revoked')),
    PRIMARY KEY(owner_id, character_id, grant_id)
);
CREATE TABLE pairings(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    pairing_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version > 0),
    state TEXT NOT NULL CHECK(state IN ('paired','revoked')),
    PRIMARY KEY(owner_id, character_id, pairing_id),
    UNIQUE(owner_id, character_id, device_id)
);
"""

RECEIPT_SCHEMA_SQL = """
CREATE TABLE recovery_receipts(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id TEXT NOT NULL,
    recorded_at INTEGER NOT NULL,
    record_version INTEGER NOT NULL,
    authority_digest TEXT NOT NULL,
    PRIMARY KEY(owner_id, character_id, operation_id),
    FOREIGN KEY(operation_id) REFERENCES operations(operation_id)
);
"""
ISOLATION_SCHEMA_SQL = """
CREATE TABLE recovery_isolation(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    item_type TEXT NOT NULL CHECK(item_type IN ('grant','pairing','device_cache','queue')),
    item_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('removed','unavailable')),
    reason TEXT NOT NULL CHECK(reason IN ('requires_reauthorization','no_active_pairing')),
    PRIMARY KEY(owner_id, character_id, item_type, item_id)
);
"""


class RecoveryError(Exception):
    """D05/D06 恢复演练的一般失败。"""


class SafetyBoundaryError(RecoveryError):
    """路径、覆盖、链接或目标边界被触发。"""


class AuthorityVerificationError(RecoveryError):
    """当前权威缺失、无法核实、损坏或账本不一致。"""


class AuthorityRollbackError(AuthorityVerificationError):
    """当前权威比旧快照或基准账本回退/漏单。"""


class AuthorityScopeError(AuthorityVerificationError):
    """权威账本作用域或操作范围错配。"""


class SnapshotVerificationError(RecoveryError):
    """旧快照/旧备份校验失败。"""


class OperationConflictError(RecoveryError):
    """重复 operation_id 携带冲突内容。"""


class RecoveryVerificationError(RecoveryError):
    """恢复结果语义、关系或账本校验失败。"""


class RecoveryStagingWriteError(RecoveryError):
    """暂存副本实际写入阶段失败（ENOSPC/EIO 等模拟）。"""

    def __init__(self, message: str, *, error_category: str, errno_value: int | None):
        super().__init__(message)
        self.error_category = error_category
        self.errno_value = errno_value
        self.cause_type = "OSError"


class RecoveryExecutionError(RecoveryError):
    """恢复事务内 SQLite 写入/提交失败。"""

    def __init__(
        self,
        message: str,
        *,
        sqlite_errorcode: int | None,
        sqlite_errorname: str | None,
        cause_type: str,
    ):
        super().__init__(message)
        self.sqlite_errorcode = sqlite_errorcode
        self.sqlite_errorname = sqlite_errorname
        self.cause_type = cause_type
        self.error_category = sqlite_errorname or "SQLiteError"


def _scope_in_known(owner: Any, character: Any) -> bool:
    return (owner, character) in SCOPES


def _guard_ws_file(ws: lc.Workspace, path: Path | str, what: str) -> Path:
    return cd.guard_workspace_file(ws.root, path, what, SafetyBoundaryError)


def _guard_target_absent(ws: lc.Workspace, target: Path) -> Path:
    return cd.guard_direct_child_target(
        ws.root, ws.import_root, target, SafetyBoundaryError
    )


def _connect_ro(path: Path) -> sqlite3.Connection:
    return cd.connect_readonly(path, timeout=md.SQLITE_TIMEOUT_SECONDS)


def _guard_existing_target(ws: lc.Workspace, target_name: str) -> Path:
    if not isinstance(target_name, str) or not lc.SAFE_NAME_RE.fullmatch(target_name):
        raise SafetyBoundaryError("recovery target name must be simple [a-z0-9-]")
    target = target_path(ws, target_name)
    if target.parent != ws.import_root:
        raise SafetyBoundaryError("recovery target escapes imports directory")
    for suffix in cd.SIDECAR_SUFFIXES:
        if os.path.lexists(str(target) + suffix):
            raise SafetyBoundaryError(
                f"refusing recovered target with leftover sidecar ({suffix})"
            )
    return _guard_ws_file(ws, target, "recovered target")


def _scopes_json() -> str:
    return json.dumps(
        [[owner, character] for owner, character in SCOPES],
        ensure_ascii=False,
        separators=(",", ":"),
    )


def _schema_fp(sql: str) -> str:
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(sql)
        return md._schema_fingerprint(conn)
    finally:
        conn.close()


def _v1_schema_fp() -> str:
    return _schema_fp(SCHEMA_V1_SQL)


def _target_schema_fp() -> str:
    return _schema_fp(SCHEMA_V1_SQL + RECEIPT_SCHEMA_SQL + ISOLATION_SCHEMA_SQL)


def snapshot_path(ws: lc.Workspace) -> Path:
    return ws.work_root / SNAPSHOT_NAME


def snapshot_meta_path(ws: lc.Workspace) -> Path:
    return ws.work_root / SNAPSHOT_META_NAME


def target_path(ws: lc.Workspace, target_name: str) -> Path:
    return ws.import_root / f"{target_name}.sqlite3"


def _watermarks_list(watermarks: dict[tuple[str, str], tuple[int, int]]) -> list[dict[str, Any]]:
    return [
        {
            "owner_id": owner,
            "character_id": character,
            "tombstone_watermark": watermarks[(owner, character)][0],
            "permission_watermark": watermarks[(owner, character)][1],
        }
        for owner, character in sorted(watermarks)
    ]


def _ledger_digest(conn: sqlite3.Connection) -> str:
    parts: dict[str, Any] = {}
    specs = (
        (
            "operations",
            "operation_id,owner_id,character_id,kind,target_type,target_id,created_at,record_version",
            "operation_id",
        ),
        (
            "tombstones",
            "owner_id,character_id,target_type,target_id,deleted_at,operation_id,record_version",
            "owner_id,character_id,target_type,target_id",
        ),
        (
            "revocations",
            "owner_id,character_id,subject_type,subject_id,revoked_at,permission_version,operation_id,record_version",
            "owner_id,character_id,subject_type,subject_id",
        ),
    )
    try:
        for table, cols, order in specs:
            parts[table] = [
                list(row)
                for row in conn.execute(
                    f"SELECT {cols} FROM {table} ORDER BY {order}"
                ).fetchall()
            ]
    except sqlite3.Error as exc:
        raise AuthorityVerificationError(f"cannot read authority ledger: {exc}") from exc
    encoded = json.dumps(
        parts, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return cd.sha256_bytes(encoded)


def _refresh_authority_meta(conn: sqlite3.Connection) -> str:
    digest = _ledger_digest(conn)
    conn.execute(
        "UPDATE authority_meta SET value=? WHERE key='ledger_digest'", (digest,)
    )
    return digest


def _initial_content(scope: tuple[str, str], kind: str, key: str) -> str:
    if scope == SCOPE_A:
        if kind in ("source-deleted", "derived-deleted", "cache-deleted"):
            return f"{SENTINEL_DELETED if kind == 'source-deleted' else SENTINEL_DERIVED}:{key}"
        return f"{SENTINEL_UNRELATED}:{key}"
    return f"{SENTINEL_OTHER_SCOPE}:{key}"


def _insert_scope_fixture(
    conn: sqlite3.Connection, scope: tuple[str, str]
) -> None:
    owner, character = scope
    # sources / evidences / memories
    sources = (
        ("src-main", "source-deleted", 1, "active"),
        ("src-secondary", "secondary", 1, "active"),
        ("src-unrelated", "unrelated", 1, "active"),
    )
    for source_id, kind, version, state in sources:
        content = (
            f"{SENTINEL_OTHER_SCOPE}:{source_id}"
            if scope == SCOPE_B
            else (
                _initial_content(scope, "source-deleted", source_id)
                if source_id == "src-main"
                else (
                    f"{SENTINEL_UNRELATED}:{source_id}"
                    if kind == "unrelated"
                    else f"secondary-active:{source_id}"
                )
            )
        )
        conn.execute(
            "INSERT INTO sources(owner_id,character_id,source_id,content,version,state) "
            "VALUES(?,?,?,?,?,?)",
            (owner, character, source_id, content, version, state),
        )
    evidences = (
        ("ev-main", "src-main"),
        ("ev-secondary", "src-secondary"),
        ("ev-unrelated", "src-unrelated"),
    )
    for evidence_id, source_id in evidences:
        conn.execute(
            "INSERT INTO evidences(owner_id,character_id,evidence_id,source_id,version,state) "
            "VALUES(?,?,?,?,1,'active')",
            (owner, character, evidence_id, source_id),
        )
    memories = (
        ("mem-direct", "direct", "derived-deleted"),
        ("mem-shared", "shared", "derived-deleted"),
        ("mem-unrelated", "unrelated", "unrelated"),
    )
    for memory_id, key, kind in memories:
        content = _initial_content(scope, kind, key)
        conn.execute(
            "INSERT INTO memories(owner_id,character_id,memory_id,content,version,state) "
            "VALUES(?,?,?,?,1,'active')",
            (owner, character, memory_id, content),
        )
    for memory_id, evidence_id in (
        ("mem-direct", "ev-main"),
        ("mem-shared", "ev-main"),
        ("mem-shared", "ev-secondary"),
        ("mem-unrelated", "ev-unrelated"),
    ):
        conn.execute(
            "INSERT INTO memory_evidences(owner_id,character_id,memory_id,evidence_id) "
            "VALUES(?,?,?,?)",
            (owner, character, memory_id, evidence_id),
        )
    for doc_id, memory_id, kind in (
        ("doc-direct", "mem-direct", "derived-deleted"),
        ("doc-shared", "mem-shared", "derived-deleted"),
        ("doc-unrelated", "mem-unrelated", "unrelated"),
    ):
        conn.execute(
            "INSERT INTO search_docs(owner_id,character_id,doc_id,memory_id,content,version,state) "
            "VALUES(?,?,?,?,?,1,'active')",
            (owner, character, doc_id, memory_id, _initial_content(scope, kind, doc_id)),
        )
    for summary_id, memory_id, kind in (
        ("sum-direct", "mem-direct", "derived-deleted"),
        ("sum-shared", "mem-shared", "derived-deleted"),
        ("sum-unrelated", "mem-unrelated", "unrelated"),
    ):
        conn.execute(
            "INSERT INTO summaries(owner_id,character_id,summary_id,memory_id,content,version,state) "
            "VALUES(?,?,?,?,?,1,'active')",
            (
                owner,
                character,
                summary_id,
                memory_id,
                _initial_content(scope, kind, summary_id),
            ),
        )
    for context_id, memory_id in (
        ("ctx-direct", "mem-direct"),
        ("ctx-shared", "mem-shared"),
        ("ctx-unrelated", "mem-unrelated"),
    ):
        conn.execute(
            "INSERT INTO context_items(owner_id,character_id,context_id,memory_id,version,state) "
            "VALUES(?,?,?,?,1,'active')",
            (owner, character, context_id, memory_id),
        )
    for queue_id, target_type, target_id, device_id in (
        ("queue-source", "source", "src-main", "device-a"),
        ("queue-direct", "memory", "mem-direct", "device-a"),
        ("queue-shared", "memory", "mem-shared", "device-a"),
        ("queue-unrelated-a", "memory", "mem-unrelated", "device-a"),
        ("queue-unrelated-b", "memory", "mem-unrelated", "device-b"),
    ):
        conn.execute(
            "INSERT INTO queue_items(owner_id,character_id,queue_id,target_type,target_id,"
            "device_id,version,state) VALUES(?,?,?,?,?,?,1,'pending')",
            (owner, character, queue_id, target_type, target_id, device_id),
        )
    for device_id, cache_key, target_type, target_id, kind in (
        ("device-a", "cache-source", "source", "src-main", "cache-deleted"),
        ("device-a", "cache-direct", "memory", "mem-direct", "derived-deleted"),
        ("device-a", "cache-shared", "memory", "mem-shared", "derived-deleted"),
        ("device-b", "cache-device-b", "memory", "mem-unrelated", "unrelated"),
    ):
        conn.execute(
            "INSERT INTO device_cache(owner_id,character_id,device_id,cache_key,"
            "target_type,target_id,content,version,state) VALUES(?,?,?,?,?,?,?,1,'valid')",
            (
                owner,
                character,
                device_id,
                cache_key,
                target_type,
                target_id,
                _initial_content(scope, kind, cache_key),
            ),
        )
    for grant_id, state in (
        ("grant-main", "active"),
        ("grant-unrelated", "active"),
        ("grant-old", "active"),
    ):
        conn.execute(
            "INSERT INTO permission_grants(owner_id,character_id,grant_id,version,state) "
            "VALUES(?,?,?,1,?)",
            (owner, character, grant_id, state),
        )
    for pairing_id, device_id in (
        ("pair-main", "device-a"),
        ("pair-unrelated", "device-b"),
    ):
        conn.execute(
            "INSERT INTO pairings(owner_id,character_id,pairing_id,device_id,version,state) "
            "VALUES(?,?,?,?,1,'paired')",
            (owner, character, pairing_id, device_id),
        )


def _apply_delete_propagation(
    conn: sqlite3.Connection, owner: str, character: str, source_id: str
) -> None:
    scope = (owner, character)
    conn.execute(
        "UPDATE sources SET state='deleted', content=NULL, version=version+1 "
        "WHERE owner_id=? AND character_id=? AND source_id=? "
        "AND (state<>'deleted' OR content IS NOT NULL)",
        (owner, character, source_id),
    )
    conn.execute(
        "UPDATE evidences SET state='invalidated', version=version+1 "
        "WHERE owner_id=? AND character_id=? AND source_id=? AND state='active'",
        (owner, character, source_id),
    )
    affected_memories = [
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT me.memory_id FROM memory_evidences me "
            "JOIN evidences e ON (e.owner_id,e.character_id,e.evidence_id)="
            "(me.owner_id,me.character_id,me.evidence_id) "
            "WHERE me.owner_id=? AND me.character_id=? AND e.source_id=? "
            "ORDER BY me.memory_id",
            (owner, character, source_id),
        ).fetchall()
    ]
    if affected_memories:
        placeholders = ",".join("?" for _ in affected_memories)
        base = [owner, character, *affected_memories]
        conn.execute(
            f"UPDATE memories SET state='invalidated', content=NULL, version=version+1 "
            f"WHERE owner_id=? AND character_id=? AND memory_id IN ({placeholders}) "
            "AND state='active'",
            base,
        )
        for table, has_content in (
            ("search_docs", True),
            ("summaries", True),
            ("context_items", False),
        ):
            content_sql = ", content=NULL" if has_content else ""
            conn.execute(
                f"UPDATE {table} SET state='invalidated'{content_sql}, version=version+1 "
                f"WHERE owner_id=? AND character_id=? AND memory_id IN ({placeholders}) "
                "AND state='active'",
                base,
            )
    # source/memory-targeted queue cancellation for this scope only
    params: list[Any] = [owner, character, source_id]
    clause = "(target_type='source' AND target_id=?)"
    if affected_memories:
        clause += f" OR (target_type='memory' AND target_id IN ({','.join('?' for _ in affected_memories)}))"
        params.extend(affected_memories)
    conn.execute(
        f"UPDATE queue_items SET state='cancelled', version=version+1 "
        f"WHERE owner_id=? AND character_id=? AND state='pending' AND ({clause})",
        params,
    )
    params_cache: list[Any] = [owner, character, source_id]
    clause_cache = "(target_type='source' AND target_id=?)"
    if affected_memories:
        clause_cache += f" OR (target_type='memory' AND target_id IN ({','.join('?' for _ in affected_memories)}))"
        params_cache.extend(affected_memories)
    conn.execute(
        f"UPDATE device_cache SET state='invalidated', content=NULL, version=version+1 "
        f"WHERE owner_id=? AND character_id=? AND state='valid' AND ({clause_cache})",
        params_cache,
    )
    # scope guard (used by tests/validator)
    if scope not in SCOPES:
        raise RecoveryVerificationError("delete propagation scope outside fixture")


def _apply_revocation_propagation(
    conn: sqlite3.Connection,
    owner: str,
    character: str,
    subject_type: str,
    subject_id: str,
    record_version: int,
) -> None:
    if subject_type == "grant":
        cursor = conn.execute(
            "UPDATE permission_grants SET state='revoked', "
            "version=CASE WHEN version < ? THEN ? ELSE version END "
            "WHERE owner_id=? AND character_id=? AND grant_id=?",
            (record_version, record_version, owner, character, subject_id),
        )
        if cursor.rowcount != 1:
            raise RecoveryVerificationError("revocation grant target missing")
    elif subject_type == "pairing":
        device_row = conn.execute(
            "SELECT device_id FROM pairings WHERE owner_id=? AND character_id=? "
            "AND pairing_id=?",
            (owner, character, subject_id),
        ).fetchone()
        if device_row is None:
            raise RecoveryVerificationError("revocation pairing target missing")
        device_id = device_row[0]
        cursor = conn.execute(
            "UPDATE pairings SET state='revoked', "
            "version=CASE WHEN version < ? THEN ? ELSE version END "
            "WHERE owner_id=? AND character_id=? AND pairing_id=?",
            (record_version, record_version, owner, character, subject_id),
        )
        if cursor.rowcount != 1:
            raise RecoveryVerificationError("revocation pairing target missing")
        conn.execute(
            "UPDATE device_cache SET state='invalidated', content=NULL, version=version+1 "
            "WHERE owner_id=? AND character_id=? AND device_id=? AND state='valid'",
            (owner, character, device_id),
        )
        conn.execute(
            "UPDATE queue_items SET state='cancelled', version=version+1 "
            "WHERE owner_id=? AND character_id=? AND device_id=? AND state='pending'",
            (owner, character, device_id),
        )
    else:
        raise RecoveryVerificationError("unknown revocation subject type")


def apply_operation(conn: sqlite3.Connection, operation: dict[str, Any]) -> dict[str, Any]:
    """将一条显式合成删除/撤权操作应用到权威库；同 operation_id 幂等。"""
    required = {
        "operation_id",
        "owner_id",
        "character_id",
        "kind",
        "target_type",
        "target_id",
        "created_at",
        "record_version",
    }
    if not isinstance(operation, dict):
        raise RecoveryError("operation must be an object")
    kind = operation.get("kind")
    if kind == "revoke":
        required = required | {"permission_version"}
    if set(operation) != required:
        raise RecoveryError("operation fields invalid")
    if not all(isinstance(operation[k], str) and operation[k] for k in ("operation_id", "owner_id", "character_id", "kind", "target_type", "target_id")):
        raise RecoveryError("operation string field invalid")
    if not cd.is_int(operation["created_at"]) or operation["created_at"] < 0:
        raise RecoveryError("operation created_at invalid")
    if not cd.is_int(operation["record_version"]) or operation["record_version"] <= 0:
        raise RecoveryError("operation record_version invalid")
    if kind == "revoke" and (
        not cd.is_int(operation.get("permission_version"))
        or operation["permission_version"] <= 0
    ):
        raise RecoveryError("operation permission_version invalid")
    owner, character = operation["owner_id"], operation["character_id"]
    if not _scope_in_known(owner, character):
        raise AuthorityScopeError("operation scope outside trusted fixture scopes")
    if kind == "delete" and operation["target_type"] != "source":
        raise RecoveryError("delete operation must target a source")
    if kind == "revoke" and operation["target_type"] not in ("grant", "pairing"):
        raise RecoveryError("revoke operation must target grant/pairing")
    if kind not in ("delete", "revoke"):
        raise RecoveryError("operation kind invalid")
    started = False
    try:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
            started = True
        existing = conn.execute(
            "SELECT owner_id,character_id,kind,target_type,target_id,created_at,record_version "
            "FROM operations WHERE operation_id=?",
            (operation["operation_id"],),
        ).fetchone()
        expected = (
            owner,
            character,
            kind,
            operation["target_type"],
            operation["target_id"],
            operation["created_at"],
            operation["record_version"],
        )
        if existing is not None:
            if tuple(existing) == expected:
                if started:
                    conn.rollback()
                return {"operation_id": operation["operation_id"], "result": "duplicate_noop"}
            raise OperationConflictError(
                f"operation_id conflict: {operation['operation_id']}"
            )
        conn.execute(
            "INSERT INTO operations(operation_id,owner_id,character_id,kind,"
            "target_type,target_id,created_at,record_version) VALUES(?,?,?,?,?,?,?,?)",
            (
                operation["operation_id"],
                owner,
                character,
                kind,
                operation["target_type"],
                operation["target_id"],
                operation["created_at"],
                operation["record_version"],
            ),
        )
        if kind == "delete":
            conn.execute(
                "INSERT INTO tombstones(owner_id,character_id,target_type,target_id,"
                "deleted_at,operation_id,record_version) VALUES(?,?,?,?,?,?,?)",
                (
                    owner,
                    character,
                    "source",
                    operation["target_id"],
                    operation["created_at"],
                    operation["operation_id"],
                    operation["record_version"],
                ),
            )
            _apply_delete_propagation(conn, owner, character, operation["target_id"])
            conn.execute(
                "INSERT INTO scope_watermarks(owner_id,character_id,tombstone_watermark,"
                "permission_watermark) VALUES(?,?,?,0) "
                "ON CONFLICT(owner_id,character_id) DO UPDATE SET "
                "tombstone_watermark=MAX(tombstone_watermark, excluded.tombstone_watermark)",
                (owner, character, operation["created_at"]),
            )
        else:
            conn.execute(
                "INSERT INTO revocations(owner_id,character_id,subject_type,subject_id,"
                "revoked_at,permission_version,operation_id,record_version) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (
                    owner,
                    character,
                    operation["target_type"],
                    operation["target_id"],
                    operation["created_at"],
                    operation["permission_version"],
                    operation["operation_id"],
                    operation["record_version"],
                ),
            )
            _apply_revocation_propagation(
                conn,
                owner,
                character,
                operation["target_type"],
                operation["target_id"],
                operation["record_version"],
            )
            conn.execute(
                "INSERT INTO scope_watermarks(owner_id,character_id,tombstone_watermark,"
                "permission_watermark) VALUES(?,?,0,?) "
                "ON CONFLICT(owner_id,character_id) DO UPDATE SET "
                "permission_watermark=MAX(permission_watermark, excluded.permission_watermark)",
                (owner, character, operation["created_at"]),
            )
        _refresh_authority_meta(conn)
        if started:
            conn.commit()
        return {
            "operation_id": operation["operation_id"],
            "result": "applied",
            "kind": kind,
            "target_type": operation["target_type"],
            "target_id": operation["target_id"],
        }
    except BaseException:
        if started and conn.in_transaction:
            conn.rollback()
        raise


def _connect_rw(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _create_initial_authority(ws: lc.Workspace) -> None:
    if os.path.lexists(ws.source_path):
        raise SafetyBoundaryError("recovery authority source already exists")
    conn = _connect_rw(ws.source_path)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA user_version=1")
        conn.executescript(SCHEMA_V1_SQL)
        conn.execute("BEGIN IMMEDIATE")
        for scope in SCOPES:
            _insert_scope_fixture(conn, scope)
            conn.execute(
                "INSERT INTO scope_watermarks(owner_id,character_id,tombstone_watermark,"
                "permission_watermark) VALUES(?,?,0,0)",
                scope,
            )
        # historical scope A records use the same operation/propagation path
        for operation in HISTORICAL_EVENTS:
            apply_operation(conn, operation)
        meta_values = {
            "format": AUTHORITY_FORMAT,
            "workspace_id": ws.workspace_id,
            "nonce": ws.nonce,
            "scopes": _scopes_json(),
        }
        digest = _ledger_digest(conn)
        meta_values["ledger_digest"] = digest
        conn.executemany(
            "INSERT INTO authority_meta(key,value) VALUES(?,?)",
            sorted(meta_values.items()),
        )
        conn.commit()
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        conn.close()
        if os.path.lexists(ws.source_path):
            cd.remove_path(ws.source_path)
        raise
    conn.close()


def _ledger_rows(
    conn: sqlite3.Connection,
) -> tuple[dict[str, dict[str, Any]], dict[tuple[str, str, str, str], dict[str, Any]], dict[tuple[str, str, str, str], dict[str, Any]]]:
    operations = {
        row[0]: {
            "operation_id": row[0],
            "owner_id": row[1],
            "character_id": row[2],
            "kind": row[3],
            "target_type": row[4],
            "target_id": row[5],
            "created_at": int(row[6]),
            "record_version": int(row[7]),
        }
        for row in conn.execute(
            "SELECT operation_id,owner_id,character_id,kind,target_type,target_id,"
            "created_at,record_version FROM operations"
        )
    }
    tombstones = {
        (row[0], row[1], row[2], row[3]): {
            "owner_id": row[0],
            "character_id": row[1],
            "target_type": row[2],
            "target_id": row[3],
            "deleted_at": int(row[4]),
            "operation_id": row[5],
            "record_version": int(row[6]),
        }
        for row in conn.execute(
            "SELECT owner_id,character_id,target_type,target_id,deleted_at,"
            "operation_id,record_version FROM tombstones"
        )
    }
    revocations = {
        (row[0], row[1], row[2], row[3]): {
            "owner_id": row[0],
            "character_id": row[1],
            "subject_type": row[2],
            "subject_id": row[3],
            "revoked_at": int(row[4]),
            "permission_version": int(row[5]),
            "operation_id": row[6],
            "record_version": int(row[7]),
        }
        for row in conn.execute(
            "SELECT owner_id,character_id,subject_type,subject_id,revoked_at,"
            "permission_version,operation_id,record_version FROM revocations"
        )
    }
    return operations, tombstones, revocations


def _fetch_table_rows(conn: sqlite3.Connection, table: str) -> dict[str, Any]:
    columns = [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]
    rows = [
        dict(zip(columns, row))
        for row in conn.execute(f'SELECT * FROM "{table}"')
    ]
    return {"columns": columns, "rows": rows}


def _canonical_table_rows(table_data: dict[str, Any]) -> list[str]:
    columns = table_data["columns"]
    return sorted(
        json.dumps(
            [md._encode_sql_value(row.get(col)) for col in columns],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        for row in table_data["rows"]
    )


def _read_ledger_state(
    ws: lc.Workspace,
    path: Path,
    *,
    error_cls: type[RecoveryError],
    label: str,
    authority_scope_errors: bool,
) -> dict[str, Any]:
    db_path = _guard_ws_file(ws, path, f"{label} database")
    for suffix in ("-wal", "-shm", "-journal"):
        if os.path.lexists(str(db_path) + suffix):
            raise error_cls(f"{label} has unexpected sidecar: {suffix}")
    try:
        conn = _connect_ro(db_path)
    except sqlite3.Error as exc:
        raise error_cls(f"{label} unreadable: {exc}") from exc
    try:
        try:
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            schema_fp = md._schema_fingerprint(conn)
            integrity = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
            fk = conn.execute("PRAGMA foreign_key_check").fetchall()
            meta = dict(conn.execute("SELECT key,value FROM authority_meta").fetchall())
            if version != 1 or schema_fp != _v1_schema_fp() or integrity != ["ok"] or fk:
                raise error_cls(f"{label} structure/integrity verification failed")
            if set(meta) != AUTHORITY_META_KEYS:
                raise error_cls(f"{label} authority_meta missing/unverifiable")
            if (
                meta.get("format") != AUTHORITY_FORMAT
                or meta.get("workspace_id") != ws.workspace_id
                or meta.get("nonce") != ws.nonce
                or meta.get("scopes") != _scopes_json()
            ):
                raise error_cls(f"{label} authority_meta identity/scope mismatch")
            try:
                parsed_scopes = cd.strict_json_loads(meta["scopes"])
            except ValueError as exc:
                raise error_cls(f"{label} scopes unverifiable: {exc}") from exc
            if parsed_scopes != [list(scope) for scope in SCOPES]:
                if authority_scope_errors:
                    raise AuthorityScopeError(f"{label} trusted scopes mismatch")
                raise error_cls(f"{label} scopes mismatch")
            actual_digest = _ledger_digest(conn)
            if meta.get("ledger_digest") != actual_digest:
                raise error_cls(f"{label} ledger digest mismatch (unverifiable)")
            operations, tombstones, revocations = _ledger_rows(conn)
            for key in tombstones:
                if (key[0], key[1]) not in SCOPES:
                    raise AuthorityScopeError(f"{label} tombstone scope mismatch")
            for key in revocations:
                if (key[0], key[1]) not in SCOPES:
                    raise AuthorityScopeError(f"{label} revocation scope mismatch")
            for operation in operations.values():
                if (operation["owner_id"], operation["character_id"]) not in SCOPES:
                    raise AuthorityScopeError(f"{label} operation scope mismatch")
                if operation["kind"] == "delete" and operation["target_type"] != "source":
                    raise error_cls(f"{label} delete operation target mismatch")
                if operation["kind"] == "revoke" and operation["target_type"] not in ("grant", "pairing"):
                    raise error_cls(f"{label} revoke operation target mismatch")
            delete_ops = {op_id for op_id, op in operations.items() if op["kind"] == "delete"}
            revoke_ops = {op_id for op_id, op in operations.items() if op["kind"] == "revoke"}
            tombstone_ops = set()
            for row in tombstones.values():
                op = operations.get(row["operation_id"])
                if op is None:
                    raise error_cls(f"{label} tombstone references missing operation")
                if (
                    op["kind"] != "delete"
                    or op["owner_id"] != row["owner_id"]
                    or op["character_id"] != row["character_id"]
                    or op["target_type"] != row["target_type"]
                    or op["target_id"] != row["target_id"]
                    or op["created_at"] != row["deleted_at"]
                    or op["record_version"] != row["record_version"]
                ):
                    if (op["owner_id"], op["character_id"]) != (row["owner_id"], row["character_id"]):
                        raise AuthorityScopeError(f"{label} tombstone/operation scope mismatch")
                    raise error_cls(f"{label} tombstone does not match operation")
                tombstone_ops.add(row["operation_id"])
            revocation_ops = set()
            for row in revocations.values():
                op = operations.get(row["operation_id"])
                if op is None:
                    raise error_cls(f"{label} revocation references missing operation")
                if (
                    op["kind"] != "revoke"
                    or op["owner_id"] != row["owner_id"]
                    or op["character_id"] != row["character_id"]
                    or op["target_type"] != row["subject_type"]
                    or op["target_id"] != row["subject_id"]
                    or op["created_at"] != row["revoked_at"]
                    or op["record_version"] != row["record_version"]
                ):
                    if (op["owner_id"], op["character_id"]) != (row["owner_id"], row["character_id"]):
                        raise AuthorityScopeError(f"{label} revocation/operation scope mismatch")
                    raise error_cls(f"{label} revocation does not match operation")
                revocation_ops.add(row["operation_id"])
            if tombstone_ops != delete_ops or revocation_ops != revoke_ops:
                raise error_cls(f"{label} operation/ledger one-to-one mismatch")
            if (
                len({row["operation_id"] for row in tombstones.values()}) != len(tombstones)
                or len({row["operation_id"] for row in revocations.values()}) != len(revocations)
            ):
                raise error_cls(f"{label} duplicate operation/ledger references")
            scope_watermarks = {}
            if int(conn.execute("SELECT COUNT(*) FROM scope_watermarks").fetchone()[0]) != len(SCOPES):
                raise error_cls(f"{label} unexpected scope watermark rows")
            for owner, character in SCOPES:
                row = conn.execute(
                    "SELECT tombstone_watermark,permission_watermark FROM scope_watermarks "
                    "WHERE owner_id=? AND character_id=?",
                    (owner, character),
                ).fetchone()
                if row is None:
                    raise error_cls(f"{label} missing scope watermark")
                scope_watermarks[(owner, character)] = (int(row[0]), int(row[1]))
            if len(scope_watermarks) != len(SCOPES):
                raise error_cls(f"{label} unexpected scope watermark rows")
            for scope in SCOPES:
                expected_tomb = max(
                    (r["deleted_at"] for r in tombstones.values() if (r["owner_id"], r["character_id"]) == scope),
                    default=0,
                )
                expected_perm = max(
                    (r["revoked_at"] for r in revocations.values() if (r["owner_id"], r["character_id"]) == scope),
                    default=0,
                )
                if scope_watermarks[scope] != (expected_tomb, expected_perm):
                    raise AuthorityRollbackError(
                        f"{label} scope watermark mismatch/rollback for scope {scope[0]}:{scope[1]}"
                    )
            return {
                "path": db_path,
                "sha256": cd.sha256_file(db_path),
                "size_bytes": db_path.stat().st_size,
                "schema_fingerprint": schema_fp,
                "authority_meta": meta,
                "ledger_digest": actual_digest,
                "operations": operations,
                "tombstones": tombstones,
                "revocations": revocations,
                "scope_watermarks": scope_watermarks,
                "tables": {
                    table: _fetch_table_rows(conn, table)
                    for table in BUSINESS_TABLES + AUTH_STATE_TABLES
                },
            }
        except (AuthorityVerificationError, SnapshotVerificationError):
            raise
        except sqlite3.Error as exc:
            raise error_cls(f"{label} SQLite verification failed: {exc}") from exc
    finally:
        conn.close()


def _validate_authority(ws: lc.Workspace) -> dict[str, Any]:
    if not os.path.lexists(ws.source_path):
        raise AuthorityVerificationError("authority source missing/unverifiable")
    if os.path.islink(ws.source_path):
        raise SafetyBoundaryError("authority source must not be a symlink")
    return _read_ledger_state(
        ws,
        ws.source_path,
        error_cls=AuthorityVerificationError,
        label="authority",
        authority_scope_errors=True,
    )


def _validate_snapshot(ws: lc.Workspace) -> dict[str, Any]:
    meta_file = snapshot_meta_path(ws)
    snap_file = snapshot_path(ws)
    if not os.path.lexists(meta_file) or not os.path.lexists(snap_file):
        raise SnapshotVerificationError("legacy snapshot backup missing")
    _guard_ws_file(ws, meta_file, "snapshot meta")
    try:
        meta = cd.strict_json_loads(meta_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise SnapshotVerificationError(f"snapshot meta unreadable: {exc}") from exc
    if not isinstance(meta, dict) or set(meta) != SNAPSHOT_META_KEYS:
        raise SnapshotVerificationError("snapshot meta fields invalid")
    if (
        meta.get("format") != SNAPSHOT_META_FORMAT
        or meta.get("format_version") != 1
        or meta.get("workspace_id") != ws.workspace_id
        or meta.get("nonce") != ws.nonce
        or meta.get("schema_version") != 1
        or meta.get("schema_fingerprint") != _v1_schema_fp()
        or not cd.is_int(meta.get("size_bytes"))
        or meta.get("size_bytes") < 0
        or not isinstance(meta.get("sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", meta["sha256"])
    ):
        raise SnapshotVerificationError("snapshot meta identity/format mismatch")
    state = _read_ledger_state(
        ws,
        snap_file,
        error_cls=SnapshotVerificationError,
        label="snapshot",
        authority_scope_errors=False,
    )
    if snap_file.stat().st_size != meta["size_bytes"] or state["sha256"] != meta["sha256"]:
        raise SnapshotVerificationError("snapshot file size/sha256 mismatch")
    if (
        meta.get("ledger_digest") != state["ledger_digest"]
        or meta.get("scope_watermarks") != _watermarks_list(state["scope_watermarks"])
    ):
        raise SnapshotVerificationError("snapshot metadata ledger/watermark mismatch")
    return state


def _create_snapshot(ws: lc.Workspace) -> dict[str, Any]:
    snap_file = snapshot_path(ws)
    meta_file = snapshot_meta_path(ws)
    if os.path.lexists(snap_file) or os.path.lexists(meta_file):
        raise SafetyBoundaryError("legacy snapshot already exists")
    staging = ws.work_root / f"{STAGING_PREFIX}snapshot-{uuid.uuid4().hex}.sqlite3"
    try:
        conn = _connect_rw(ws.source_path)
        try:
            conn.execute("VACUUM INTO ?", (str(staging),))
        finally:
            conn.close()
        state = _read_ledger_state(
            ws,
            staging,
            error_cls=SnapshotVerificationError,
            label="snapshot",
            authority_scope_errors=False,
        )
        cd.fsync_file(staging)
        os.rename(staging, snap_file)
        cd.fsync_dir(ws.work_root)
        meta = {
            "format": SNAPSHOT_META_FORMAT,
            "format_version": 1,
            "workspace_id": ws.workspace_id,
            "nonce": ws.nonce,
            "schema_version": 1,
            "schema_fingerprint": _v1_schema_fp(),
            "sha256": state["sha256"],
            "size_bytes": state["size_bytes"],
            "ledger_digest": state["ledger_digest"],
            "scope_watermarks": _watermarks_list(state["scope_watermarks"]),
            "created_at": cd.utc_now(),
        }
        cd.write_bytes_exclusive(meta_file, cd.json_bytes(meta))
        cd.fsync_file(meta_file)
        cd.fsync_dir(ws.work_root)
        return state
    except BaseException:
        if os.path.lexists(staging):
            cd.remove_path(staging)
        if os.path.lexists(meta_file):
            cd.remove_path(meta_file)
        if os.path.lexists(snap_file):
            cd.remove_path(snap_file)
        raise
    finally:
        if os.path.lexists(staging):
            cd.remove_path(staging)


def initialize_recovery_fixture(ws: lc.Workspace) -> dict[str, Any]:
    """创建含真实行数据的初始权威库、旧 SQLite 快照，再应用当前删除/撤权事件。"""
    if os.path.lexists(ws.source_path) or os.path.lexists(snapshot_path(ws)):
        raise SafetyBoundaryError("recovery workspace already initialized")
    _create_initial_authority(ws)
    snapshot_state = _create_snapshot(ws)
    authority_initial = _validate_authority(ws)
    if authority_initial["ledger_digest"] != snapshot_state["ledger_digest"]:
        raise RecoveryVerificationError("initial snapshot/authority ledger mismatch")
    conn = _connect_rw(ws.source_path)
    try:
        for operation in CURRENT_EVENTS:
            apply_operation(conn, operation)
    finally:
        conn.close()
    authority_state = _validate_authority(ws)
    _check_authority_covers_snapshot(snapshot_state, authority_state)
    return {
        "snapshot": snapshot_state,
        "authority": authority_state,
    }


def _check_authority_covers_snapshot(
    snapshot_state: dict[str, Any], authority_state: dict[str, Any]
) -> None:
    snap_wm = snapshot_state["scope_watermarks"]
    auth_wm = authority_state["scope_watermarks"]
    if set(snap_wm) != set(auth_wm):
        raise AuthorityScopeError("authority/snapshot scope set mismatch")
    for scope in SCOPES:
        if auth_wm[scope][0] < snap_wm[scope][0] or auth_wm[scope][1] < snap_wm[scope][1]:
            raise AuthorityRollbackError(
                f"authority watermark rollback for scope {scope[0]}:{scope[1]}"
            )
    for key, snap_row in sorted(snapshot_state["tombstones"].items()):
        auth_row = authority_state["tombstones"].get(key)
        if auth_row is None:
            raise AuthorityRollbackError(
                f"authority missing snapshot tombstone {key[2]}:{key[3]}"
            )
        if (
            auth_row["deleted_at"] < snap_row["deleted_at"]
            or auth_row["record_version"] < snap_row["record_version"]
        ):
            raise AuthorityRollbackError(
                f"authority tombstone rollback {key[2]}:{key[3]}"
            )
    for key, snap_row in sorted(snapshot_state["revocations"].items()):
        auth_row = authority_state["revocations"].get(key)
        if auth_row is None:
            raise AuthorityRollbackError(
                f"authority missing snapshot revocation {key[2]}:{key[3]}"
            )
        if (
            auth_row["revoked_at"] < snap_row["revoked_at"]
            or auth_row["permission_version"] < snap_row["permission_version"]
            or auth_row["record_version"] < snap_row["record_version"]
        ):
            raise AuthorityRollbackError(
                f"authority revocation rollback {key[2]}:{key[3]}"
            )
    for op_id, snap_op in snapshot_state["operations"].items():
        auth_op = authority_state["operations"].get(op_id)
        if auth_op is None:
            raise AuthorityRollbackError(f"authority missing snapshot operation {op_id}")
        if auth_op != snap_op:
            raise AuthorityRollbackError(f"authority operation drift {op_id}")


def _copy_snapshot_staged(
    src: Path,
    dest: Path,
    *,
    expected_sha: str,
    expected_size: int,
    fault_hook: Callable[[Path, int, int], None] | None = None,
) -> None:
    digest = hashlib.sha256()
    written = 0
    chunk_no = 0
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as out_handle, open(src, "rb") as in_handle:
            while True:
                chunk = in_handle.read(4096)
                if not chunk:
                    break
                out_handle.write(chunk)
                digest.update(chunk)
                written += len(chunk)
                chunk_no += 1
                if fault_hook is not None:
                    fault_hook(dest, chunk_no, written)
            out_handle.flush()
            os.fsync(out_handle.fileno())
    except OSError as exc:
        category = errno.errorcode.get(exc.errno, str(exc.errno)) if exc.errno else "EIO"
        raise RecoveryStagingWriteError(
            f"recovery staging write failed: {category}",
            error_category=category,
            errno_value=exc.errno,
        ) from exc
    if written != expected_size or digest.hexdigest() != expected_sha:
        raise SnapshotVerificationError("staged snapshot copy digest/size mismatch")


def _semantic_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    def scalar(sql: str, params: tuple[Any, ...] = ()) -> int:
        return int(conn.execute(sql, params).fetchone()[0])

    active_search: dict[str, list[str]] = {}
    active_grants: dict[str, list[str]] = {}
    active_pairings: dict[str, list[str]] = {}
    pending_queues: dict[str, list[str]] = {}
    valid_caches: dict[str, list[str]] = {}
    for owner, character in SCOPES:
        label = SCOPE_LABELS[(owner, character)]
        active_search[label] = [
            row[0]
            for row in conn.execute(
                "SELECT doc_id FROM search_docs WHERE owner_id=? AND character_id=? "
                "AND state='active' ORDER BY doc_id",
                (owner, character),
            )
        ]
        active_grants[label] = [
            row[0]
            for row in conn.execute(
                "SELECT grant_id FROM permission_grants WHERE owner_id=? AND character_id=? "
                "AND state='active' ORDER BY grant_id",
                (owner, character),
            )
        ]
        active_pairings[label] = [
            row[0]
            for row in conn.execute(
                "SELECT pairing_id FROM pairings WHERE owner_id=? AND character_id=? "
                "AND state='paired' ORDER BY pairing_id",
                (owner, character),
            )
        ]
        pending_queues[label] = [
            row[0]
            for row in conn.execute(
                "SELECT queue_id FROM queue_items WHERE owner_id=? AND character_id=? "
                "AND state='pending' ORDER BY queue_id",
                (owner, character),
            )
        ]
        valid_caches[label] = [
            f"{row[0]}/{row[1]}"
            for row in conn.execute(
                "SELECT device_id,cache_key FROM device_cache WHERE owner_id=? "
                "AND character_id=? AND state='valid' ORDER BY device_id,cache_key",
                (owner, character),
            )
        ]
    deleted_hits = 0
    derived_hits = 0
    for table in ("sources", "memories", "search_docs", "summaries", "device_cache"):
        for row in conn.execute(f'SELECT content FROM "{table}" WHERE content IS NOT NULL'):
            text = row[0]
            if SENTINEL_DELETED in text:
                deleted_hits += 1
            if SENTINEL_DERIVED in text:
                derived_hits += 1
    unrelated_business_ok = (
        scalar(
            "SELECT COUNT(*) FROM sources WHERE owner_id=? AND character_id=? AND source_id='src-unrelated' "
            "AND state='active' AND content LIKE ?",
            (*SCOPE_A, f"%{SENTINEL_UNRELATED}%"),
        )
        == 1
        and scalar(
            "SELECT COUNT(*) FROM memories WHERE owner_id=? AND character_id=? AND memory_id='mem-unrelated' "
            "AND state='active' AND content LIKE ?",
            (*SCOPE_A, f"%{SENTINEL_UNRELATED}%"),
        )
        == 1
        and scalar(
            "SELECT COUNT(*) FROM search_docs WHERE owner_id=? AND character_id=? "
            "AND doc_id='doc-unrelated' AND state='active' AND content LIKE ?",
            (*SCOPE_A, f"%{SENTINEL_UNRELATED}%"),
        )
        == 1
        and scalar(
            "SELECT COUNT(*) FROM summaries WHERE owner_id=? AND character_id=? "
            "AND summary_id='sum-unrelated' AND state='active' AND content LIKE ?",
            (*SCOPE_A, f"%{SENTINEL_UNRELATED}%"),
        )
        == 1
        and scalar(
            "SELECT COUNT(*) FROM context_items WHERE owner_id=? AND character_id=? "
            "AND context_id='ctx-unrelated' AND state='active'",
            SCOPE_A,
        )
        == 1
    )
    other_scope_business_ok = True
    for table, expected_count in (
        ("sources", 3),
        ("evidences", 3),
        ("memories", 3),
        ("search_docs", 3),
        ("summaries", 3),
        ("context_items", 3),
    ):
        if scalar(
            f'SELECT COUNT(*) FROM "{table}" WHERE owner_id=? AND character_id=? AND state=?',
            (*SCOPE_B, "active"),
        ) != expected_count:
            other_scope_business_ok = False
    if scalar(
        "SELECT COUNT(*) FROM memory_evidences WHERE owner_id=? AND character_id=?",
        SCOPE_B,
    ) != 4:
        other_scope_business_ok = False
    for table in ("sources", "memories", "search_docs", "summaries"):
        if scalar(
            f'SELECT COUNT(*) FROM "{table}" WHERE owner_id=? AND character_id=? '
            "AND state='active' AND content IS NOT NULL",
            SCOPE_B,
        ) != 3:
            other_scope_business_ok = False
    if scalar(
        "SELECT COUNT(*) FROM tombstones WHERE owner_id=? AND character_id=?",
        SCOPE_B,
    ) or scalar(
        "SELECT COUNT(*) FROM revocations WHERE owner_id=? AND character_id=?",
        SCOPE_B,
    ):
        other_scope_business_ok = False
    if scalar(
        "SELECT COUNT(*) FROM sources WHERE owner_id=? AND character_id=? AND source_id='src-unrelated' "
        "AND state='active' AND content=?",
        (*SCOPE_B, f"{SENTINEL_OTHER_SCOPE}:src-unrelated"),
    ) != 1:
        other_scope_business_ok = False
    active_memory_linked_to_deleted_source = scalar(
        "SELECT COUNT(DISTINCT m.memory_id) FROM memories m "
        "JOIN memory_evidences me ON (me.owner_id,me.character_id,me.memory_id)="
        "(m.owner_id,m.character_id,m.memory_id) "
        "JOIN evidences e ON (e.owner_id,e.character_id,e.evidence_id)="
        "(me.owner_id,me.character_id,me.evidence_id) "
        "JOIN sources s ON (s.owner_id,s.character_id,s.source_id)="
        "(e.owner_id,e.character_id,e.source_id) "
        "WHERE m.state='active' AND (e.state<>'active' OR s.state<>'active')"
    )
    active_derived_for_inactive_memory = sum(
        scalar(
            f'SELECT COUNT(*) FROM "{table}" d JOIN memories m '
            "ON (m.owner_id,m.character_id,m.memory_id)=(d.owner_id,d.character_id,d.memory_id) "
            "WHERE d.state='active' AND m.state<>'active'"
        )
        for table in ("search_docs", "summaries", "context_items")
    )
    pending_queue_for_inactive_target = scalar(
        "SELECT COUNT(*) FROM queue_items q WHERE q.state='pending' AND ("
        "(q.target_type='source' AND EXISTS(SELECT 1 FROM sources s WHERE "
        "(s.owner_id,s.character_id,s.source_id)=(q.owner_id,q.character_id,q.target_id) "
        "AND s.state<>'active')) OR "
        "(q.target_type='memory' AND EXISTS(SELECT 1 FROM memories m WHERE "
        "(m.owner_id,m.character_id,m.memory_id)=(q.owner_id,q.character_id,q.target_id) "
        "AND m.state<>'active')))"
    )
    invalidated_rows_with_content = sum(
        scalar(
            f'SELECT COUNT(*) FROM "{table}" WHERE state IN (\'deleted\',\'invalidated\') '
            "AND content IS NOT NULL"
        )
        for table in ("sources", "memories", "search_docs", "summaries", "device_cache")
    )
    minimal_tables_ok = True
    for table in (
        "tombstones",
        "revocations",
        "operations",
        "recovery_receipts",
        "recovery_isolation",
    ):
        try:
            cols = {row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')}
        except sqlite3.Error:
            cols = set()
        if table in ("recovery_receipts", "recovery_isolation") and not cols:
            continue
        if not cols or cols & {"content", "text", "payload", "body"}:
            minimal_tables_ok = False
    return {
        "active_search_docs": active_search,
        "active_grants": active_grants,
        "active_pairings": active_pairings,
        "pending_queues": pending_queues,
        "valid_caches": valid_caches,
        "deleted_content_logically_absent": deleted_hits == 0,
        "deleted_derived_content_logically_absent": derived_hits == 0,
        "unrelated_business_preserved": unrelated_business_ok,
        "other_scope_business_preserved": other_scope_business_ok,
        "active_memory_linked_to_deleted_source": active_memory_linked_to_deleted_source,
        "active_derived_for_inactive_memory": active_derived_for_inactive_memory,
        "pending_queue_for_inactive_target": pending_queue_for_inactive_target,
        "invalidated_rows_with_content": invalidated_rows_with_content,
        "minimal_tombstone_ledger_tables": minimal_tables_ok,
    }


def _snapshot_has_old_content(conn: sqlite3.Connection) -> bool:
    for table, cols in (
        ("sources", "source_id,content"),
        ("memories", "memory_id,content"),
        ("search_docs", "doc_id,content"),
        ("summaries", "summary_id,content"),
        ("device_cache", "cache_key,content"),
    ):
        rows = conn.execute(f'SELECT content FROM "{table}" WHERE content IS NOT NULL').fetchall()
        texts = [row[0] for row in rows]
        if any(SENTINEL_DELETED in text for text in texts) or any(
            SENTINEL_DERIVED in text for text in texts
        ):
            return True
    return False


def _semantic_matches_expected(
    semantic: dict[str, Any], *, recovered: bool = False
) -> bool:
    expected_grants = (
        EXPECTED_RECOVERED_EMPTY_SCOPE_MAP
        if recovered
        else EXPECTED_AUTHORITY_ACTIVE_GRANTS
    )
    expected_pairings = (
        EXPECTED_RECOVERED_EMPTY_SCOPE_MAP
        if recovered
        else EXPECTED_AUTHORITY_ACTIVE_PAIRINGS
    )
    expected_queues = (
        EXPECTED_RECOVERED_EMPTY_SCOPE_MAP
        if recovered
        else EXPECTED_AUTHORITY_PENDING_QUEUES
    )
    expected_caches = (
        EXPECTED_RECOVERED_EMPTY_SCOPE_MAP
        if recovered
        else EXPECTED_AUTHORITY_VALID_CACHES
    )
    return (
        semantic["active_search_docs"] == EXPECTED_ACTIVE_SEARCH
        and semantic["active_grants"] == expected_grants
        and semantic["active_pairings"] == expected_pairings
        and semantic["pending_queues"] == expected_queues
        and semantic["valid_caches"] == expected_caches
        and semantic["deleted_content_logically_absent"]
        and semantic["deleted_derived_content_logically_absent"]
        and semantic["unrelated_business_preserved"]
        and semantic["other_scope_business_preserved"]
        and semantic["active_memory_linked_to_deleted_source"] == 0
        and semantic["active_derived_for_inactive_memory"] == 0
        and semantic["pending_queue_for_inactive_target"] == 0
        and semantic["invalidated_rows_with_content"] == 0
        and semantic["minimal_tombstone_ledger_tables"]
    )


def verify_propagation_state(ws: lc.Workspace) -> dict[str, Any]:
    """验证 D05 权威库当前传播状态（不改写库）。"""
    authority_state = _validate_authority(ws)
    snapshot_state = _validate_snapshot(ws)
    _check_authority_covers_snapshot(snapshot_state, authority_state)
    conn = _connect_ro(ws.source_path)
    try:
        semantic = _semantic_summary(conn)
        if not _semantic_matches_expected(semantic):
            raise RecoveryVerificationError(f"propagation invariants failed: {semantic}")
        row_states = {}
        for table, expected in (
            ("sources", {"src-main": "deleted", "src-secondary": "active", "src-unrelated": "active"}),
            ("evidences", {"ev-main": "invalidated", "ev-secondary": "active", "ev-unrelated": "active"}),
            ("memories", {"mem-direct": "invalidated", "mem-shared": "invalidated", "mem-unrelated": "active"}),
            ("search_docs", {"doc-direct": "invalidated", "doc-shared": "invalidated", "doc-unrelated": "active"}),
            ("summaries", {"sum-direct": "invalidated", "sum-shared": "invalidated", "sum-unrelated": "active"}),
            ("context_items", {"ctx-direct": "invalidated", "ctx-shared": "invalidated", "ctx-unrelated": "active"}),
        ):
            key_col = {
                "sources": "source_id",
                "evidences": "evidence_id",
                "memories": "memory_id",
                "search_docs": "doc_id",
                "summaries": "summary_id",
                "context_items": "context_id",
            }[table]
            actual = {
                row[0]: row[1]
                for row in conn.execute(
                    f'SELECT {key_col},state FROM "{table}" WHERE owner_id=? AND character_id=?',
                    SCOPE_A,
                )
            }
            if actual != expected:
                raise RecoveryVerificationError(f"scope A state mismatch for {table}")
            row_states[table] = actual
        if {
            row[0]: (row[1], row[2])
            for row in conn.execute(
                "SELECT grant_id,state,version FROM permission_grants WHERE owner_id=? AND character_id=?",
                SCOPE_A,
            )
        } != {
            "grant-main": ("revoked", 2),
            "grant-unrelated": ("active", 1),
            "grant-old": ("revoked", 1),
        }:
            raise RecoveryVerificationError("grant state/version overlay mismatch")
        if {
            row[0]: (row[1], row[2])
            for row in conn.execute(
                "SELECT pairing_id,state,version FROM pairings WHERE owner_id=? AND character_id=?",
                SCOPE_A,
            )
        } != {"pair-main": ("revoked", 5), "pair-unrelated": ("paired", 1)}:
            raise RecoveryVerificationError("pairing state/version overlay mismatch")
        queue = {
            row[0]: (row[1], row[2])
            for row in conn.execute(
                "SELECT queue_id,state,version FROM queue_items WHERE owner_id=? AND character_id=?",
                SCOPE_A,
            )
        }
        if queue != {
            "queue-source": ("cancelled", 2),
            "queue-direct": ("cancelled", 2),
            "queue-shared": ("cancelled", 2),
            "queue-unrelated-a": ("cancelled", 2),
            "queue-unrelated-b": ("pending", 1),
        }:
            raise RecoveryVerificationError("queue propagation mismatch")
        cache = {
            (row[0], row[1]): (row[2], row[3])
            for row in conn.execute(
                "SELECT device_id,cache_key,state,version FROM device_cache "
                "WHERE owner_id=? AND character_id=?",
                SCOPE_A,
            )
        }
        if cache != {
            ("device-a", "cache-source"): ("invalidated", 2),
            ("device-a", "cache-direct"): ("invalidated", 2),
            ("device-a", "cache-shared"): ("invalidated", 2),
            ("device-b", "cache-device-b"): ("valid", 1),
        }:
            raise RecoveryVerificationError("device cache propagation mismatch")
        scope_a_tombstones = {
            row[0] for row in conn.execute(
                "SELECT target_id FROM tombstones WHERE owner_id=? AND character_id=?",
                SCOPE_A,
            )
        }
        scope_a_revocations = {
            (row[0], row[1]) for row in conn.execute(
                "SELECT subject_type,subject_id FROM revocations WHERE owner_id=? AND character_id=?",
                SCOPE_A,
            )
        }
        if scope_a_tombstones != {"src-hist-deleted", "src-main"} or scope_a_revocations != {
            ("grant", "grant-old"),
            ("grant", "grant-main"),
            ("pairing", "pair-main"),
        }:
            raise RecoveryVerificationError("ledger target set mismatch")
    finally:
        conn.close()
    snap_conn = _connect_ro(snapshot_path(ws))
    try:
        old_has_deleted = _snapshot_has_old_content(snap_conn)
    finally:
        snap_conn.close()
    if not old_has_deleted:
        raise SnapshotVerificationError("old snapshot did not contain pre-deletion synthetic data")
    return {
        "propagation": semantic,
        "scope_a_row_states": row_states,
        "scope_a_tombstones": sorted(scope_a_tombstones),
        "scope_a_revocations": sorted([list(v) for v in scope_a_revocations]),
        "scope_watermarks": {
            SCOPE_LABELS[scope]: list(authority_state["scope_watermarks"][scope])
            for scope in SCOPES
        },
        "authority_digest": authority_state["ledger_digest"],
        "snapshot_sha256": snapshot_state["sha256"],
        "old_snapshot_had_deleted_content": old_has_deleted,
        "tombstones_minimal_no_content_columns": bool(
            semantic["minimal_tombstone_ledger_tables"]
        ),
        "real_activation": False,
        "physical_erase_promised": False,
    }


def _expected_recovered_table_data(
    authority_state: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """根据当前权威状态和明确隔离规则构造恢复副本的逐表预期结果。"""
    source = authority_state["tables"]
    expected: dict[str, dict[str, Any]] = {}
    for table in BUSINESS_TABLES:
        expected[table] = {
            "columns": list(source[table]["columns"]),
            "rows": [dict(row) for row in source[table]["rows"]],
        }
    isolation_rows: list[dict[str, Any]] = []
    expected["permission_grants"] = {
        "columns": list(source["permission_grants"]["columns"]),
        "rows": [],
    }
    for row in source["permission_grants"]["rows"]:
        if row["state"] == "active":
            isolation_rows.append(
                {
                    "owner_id": row["owner_id"],
                    "character_id": row["character_id"],
                    "item_type": "grant",
                    "item_id": row["grant_id"],
                    "action": "removed",
                    "reason": "requires_reauthorization",
                }
            )
        else:
            expected["permission_grants"]["rows"].append(dict(row))
    expected["pairings"] = {
        "columns": list(source["pairings"]["columns"]),
        "rows": [],
    }
    removed_devices: set[tuple[str, str, str]] = set()
    for row in source["pairings"]["rows"]:
        if row["state"] == "paired":
            isolation_rows.append(
                {
                    "owner_id": row["owner_id"],
                    "character_id": row["character_id"],
                    "item_type": "pairing",
                    "item_id": row["pairing_id"],
                    "action": "removed",
                    "reason": "requires_reauthorization",
                }
            )
            removed_devices.add(
                (row["owner_id"], row["character_id"], row["device_id"])
            )
        else:
            expected["pairings"]["rows"].append(dict(row))
    expected["device_cache"] = {
        "columns": list(source["device_cache"]["columns"]),
        "rows": [],
    }
    for row in source["device_cache"]["rows"]:
        item = dict(row)
        if (
            (item["owner_id"], item["character_id"], item["device_id"])
            in removed_devices
            and item["state"] == "valid"
        ):
            item["state"] = "invalidated"
            item["content"] = None
            item["version"] = int(item["version"]) + 1
            isolation_rows.append(
                {
                    "owner_id": item["owner_id"],
                    "character_id": item["character_id"],
                    "item_type": "device_cache",
                    "item_id": f"{item['device_id']}/{item['cache_key']}",
                    "action": "unavailable",
                    "reason": "no_active_pairing",
                }
            )
        expected["device_cache"]["rows"].append(item)
    expected["queue_items"] = {
        "columns": list(source["queue_items"]["columns"]),
        "rows": [],
    }
    for row in source["queue_items"]["rows"]:
        item = dict(row)
        if (
            (item["owner_id"], item["character_id"], item["device_id"])
            in removed_devices
            and item["state"] == "pending"
        ):
            item["state"] = "cancelled"
            item["version"] = int(item["version"]) + 1
            isolation_rows.append(
                {
                    "owner_id": item["owner_id"],
                    "character_id": item["character_id"],
                    "item_type": "queue",
                    "item_id": item["queue_id"],
                    "action": "unavailable",
                    "reason": "no_active_pairing",
                }
            )
        expected["queue_items"]["rows"].append(item)
    isolation_rows.sort(
        key=lambda row: (
            row["owner_id"],
            row["character_id"],
            row["item_type"],
            row["item_id"],
        )
    )
    expected["recovery_isolation"] = {
        "columns": list(ISOLATION_SCHEMA_COLUMNS),
        "rows": isolation_rows,
    }
    expected["recovery_receipts"] = {
        "columns": list(RECEIPT_SCHEMA_COLUMNS),
        "rows": [
            {
                "owner_id": op["owner_id"],
                "character_id": op["character_id"],
                "operation_id": op["operation_id"],
                "kind": op["kind"],
                "target_type": op["target_type"],
                "target_id": op["target_id"],
                "recorded_at": op["created_at"],
                "record_version": op["record_version"],
                "authority_digest": authority_state["ledger_digest"],
            }
            for op in sorted(
                authority_state["operations"].values(),
                key=lambda row: row["operation_id"],
            )
        ],
    }
    return expected


def _assert_recovered_table(
    conn: sqlite3.Connection,
    table: str,
    expected_data: dict[str, Any],
    message: str,
) -> None:
    actual = _fetch_table_rows(conn, table)
    if actual["columns"] != expected_data["columns"]:
        raise RecoveryVerificationError(f"{message}: {table} columns mismatch")
    if _canonical_table_rows(actual) != _canonical_table_rows(expected_data):
        raise RecoveryVerificationError(f"{message}: {table} rows mismatch")


def _isolation_breakdown(isolation_rows: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "grants_removed": sum(1 for r in isolation_rows if r["item_type"] == "grant"),
        "pairings_removed": sum(1 for r in isolation_rows if r["item_type"] == "pairing"),
        "caches_made_unavailable": sum(
            1 for r in isolation_rows if r["item_type"] == "device_cache"
        ),
        "queues_cancelled": sum(1 for r in isolation_rows if r["item_type"] == "queue"),
    }


def _revoked_auth_preserved(
    expected_tables: dict[str, dict[str, Any]],
) -> dict[str, dict[str, list[Any]]]:
    summary: dict[str, dict[str, list[Any]]] = {
        "revoked_grants_preserved": {"A": [], "B": []},
        "revoked_pairings_preserved": {"A": [], "B": []},
    }
    for row in expected_tables["permission_grants"]["rows"]:
        label = SCOPE_LABELS[(row["owner_id"], row["character_id"])]
        summary["revoked_grants_preserved"][label].append(
            [row["grant_id"], int(row["version"])]
        )
    for row in expected_tables["pairings"]["rows"]:
        label = SCOPE_LABELS[(row["owner_id"], row["character_id"])]
        summary["revoked_pairings_preserved"][label].append(
            [row["pairing_id"], int(row["version"])]
        )
    for key in summary:
        for label in summary[key]:
            summary[key][label].sort()
    return summary


def _apply_recovery_isolation(conn: sqlite3.Connection) -> None:
    """恢复副本隔离：移除全部活跃授权/配对，使关联缓存与队列不可用，不改账本。"""
    for owner, character, grant_id in conn.execute(
        "SELECT owner_id,character_id,grant_id FROM permission_grants "
        "WHERE state='active' ORDER BY owner_id,character_id,grant_id"
    ).fetchall():
        conn.execute(
            "INSERT INTO recovery_isolation(owner_id,character_id,item_type,"
            "item_id,action,reason) VALUES(?,?,?,?,?,?)",
            (
                owner,
                character,
                "grant",
                grant_id,
                "removed",
                "requires_reauthorization",
            ),
        )
        conn.execute(
            "DELETE FROM permission_grants WHERE owner_id=? AND character_id=? "
            "AND grant_id=? AND state='active'",
            (owner, character, grant_id),
        )
    removed_devices: set[tuple[str, str, str]] = set()
    for owner, character, pairing_id, device_id in conn.execute(
        "SELECT owner_id,character_id,pairing_id,device_id FROM pairings "
        "WHERE state='paired' ORDER BY owner_id,character_id,pairing_id"
    ).fetchall():
        conn.execute(
            "INSERT INTO recovery_isolation(owner_id,character_id,item_type,"
            "item_id,action,reason) VALUES(?,?,?,?,?,?)",
            (
                owner,
                character,
                "pairing",
                pairing_id,
                "removed",
                "requires_reauthorization",
            ),
        )
        conn.execute(
            "DELETE FROM pairings WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND state='paired'",
            (owner, character, pairing_id),
        )
        removed_devices.add((owner, character, device_id))
    for owner, character, device_id in sorted(removed_devices):
        for (cache_key,) in conn.execute(
            "SELECT cache_key FROM device_cache WHERE owner_id=? AND character_id=? "
            "AND device_id=? AND state='valid' ORDER BY cache_key",
            (owner, character, device_id),
        ).fetchall():
            conn.execute(
                "INSERT INTO recovery_isolation(owner_id,character_id,item_type,"
                "item_id,action,reason) VALUES(?,?,?,?,?,?)",
                (
                    owner,
                    character,
                    "device_cache",
                    f"{device_id}/{cache_key}",
                    "unavailable",
                    "no_active_pairing",
                ),
            )
            conn.execute(
                "UPDATE device_cache SET state='invalidated', content=NULL, "
                "version=version+1 WHERE owner_id=? AND character_id=? "
                "AND device_id=? AND cache_key=? AND state='valid'",
                (owner, character, device_id, cache_key),
            )
        for (queue_id,) in conn.execute(
            "SELECT queue_id FROM queue_items WHERE owner_id=? AND character_id=? "
            "AND device_id=? AND state='pending' ORDER BY queue_id",
            (owner, character, device_id),
        ).fetchall():
            conn.execute(
                "INSERT INTO recovery_isolation(owner_id,character_id,item_type,"
                "item_id,action,reason) VALUES(?,?,?,?,?,?)",
                (
                    owner,
                    character,
                    "queue",
                    queue_id,
                    "unavailable",
                    "no_active_pairing",
                ),
            )
            conn.execute(
                "UPDATE queue_items SET state='cancelled', version=version+1 "
                "WHERE owner_id=? AND character_id=? AND queue_id=? AND state='pending'",
                (owner, character, queue_id),
            )


def _validate_recovered_database(
    ws: lc.Workspace,
    path: Path,
    authority_state: dict[str, Any],
    snapshot_state: dict[str, Any],
) -> dict[str, Any]:
    db_path = _guard_ws_file(ws, path, "recovered database")
    conn = _connect_ro(db_path)
    try:
        try:
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            schema_fp = md._schema_fingerprint(conn)
            integrity = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
            fk = conn.execute("PRAGMA foreign_key_check").fetchall()
            if (
                version != 2
                or schema_fp != _target_schema_fp()
                or integrity != ["ok"]
                or fk
            ):
                raise RecoveryVerificationError(
                    "recovered database version/schema/integrity/foreign key check failed"
                )
            meta = dict(conn.execute("SELECT key,value FROM authority_meta").fetchall())
            if meta != authority_state["authority_meta"]:
                raise RecoveryVerificationError("recovered authority_meta mismatch")
            watermarks = {
                (row[0], row[1]): (int(row[2]), int(row[3]))
                for row in conn.execute(
                    "SELECT owner_id,character_id,tombstone_watermark,permission_watermark "
                    "FROM scope_watermarks"
                )
            }
            if watermarks != authority_state["scope_watermarks"]:
                raise RecoveryVerificationError("recovered scope watermark mismatch")
            operations, tombstones, revocations = _ledger_rows(conn)
            if (
                operations != authority_state["operations"]
                or tombstones != authority_state["tombstones"]
                or revocations != authority_state["revocations"]
            ):
                raise RecoveryVerificationError("recovered ledger does not equal trusted authority ledger")
            expected = _expected_recovered_table_data(authority_state)
            business_ok = True
            for table in BUSINESS_TABLES:
                _assert_recovered_table(
                    conn,
                    table,
                    expected[table],
                    "recovered business table mismatch",
                )
            auth_ok = True
            for table in AUTH_STATE_TABLES:
                _assert_recovered_table(
                    conn,
                    table,
                    expected[table],
                    "recovered authorization isolation table mismatch",
                )
            for table in ("recovery_receipts", "recovery_isolation"):
                _assert_recovered_table(
                    conn,
                    table,
                    expected[table],
                    "recovered target-only table mismatch",
                )
            active_grants_total = int(
                conn.execute(
                    "SELECT COUNT(*) FROM permission_grants WHERE state='active'"
                ).fetchone()[0]
            )
            paired_pairings_total = int(
                conn.execute(
                    "SELECT COUNT(*) FROM pairings WHERE state='paired'"
                ).fetchone()[0]
            )
            pending_queues_total = int(
                conn.execute(
                    "SELECT COUNT(*) FROM queue_items WHERE state='pending'"
                ).fetchone()[0]
            )
            valid_caches_total = int(
                conn.execute(
                    "SELECT COUNT(*) FROM device_cache WHERE state='valid'"
                ).fetchone()[0]
            )
            if (
                active_grants_total
                or paired_pairings_total
                or pending_queues_total
                or valid_caches_total
            ):
                raise RecoveryVerificationError(
                    "recovered database retains active authorization/cache/queue: "
                    f"grants={active_grants_total} pairings={paired_pairings_total} "
                    f"queues={pending_queues_total} caches={valid_caches_total}"
                )
            semantic = _semantic_summary(conn)
            if not _semantic_matches_expected(semantic, recovered=True):
                raise RecoveryVerificationError(
                    f"recovered semantic invariants failed: {semantic}"
                )
            revoked_summary = _revoked_auth_preserved(expected)
            isolation_rows = expected["recovery_isolation"]["rows"]
            return {
                "sqlite_user_version": version,
                "schema_fingerprint": schema_fp,
                "integrity_check": "ok",
                "foreign_key_check": "ok",
                "tombstones": len(tombstones),
                "revocations": len(revocations),
                "operations": len(operations),
                "recovery_receipts": len(expected["recovery_receipts"]["rows"]),
                "isolation_items": len(isolation_rows),
                "isolation_breakdown": _isolation_breakdown(isolation_rows),
                "ledger_digest": authority_state["ledger_digest"],
                "recovered_matches_expected_state": True,
                "ledger_matches_authority": True,
                "business_tables_match_authority": business_ok,
                "authorization_isolation_matches_expected": auth_ok,
                "recovered_active_grants": semantic["active_grants"],
                "recovered_active_pairings": semantic["active_pairings"],
                "recovered_pending_queues": semantic["pending_queues"],
                "recovered_valid_caches": semantic["valid_caches"],
                "revoked_grants_preserved": revoked_summary["revoked_grants_preserved"],
                "revoked_pairings_preserved": revoked_summary[
                    "revoked_pairings_preserved"
                ],
                "historical_authorization_not_reactivated": (
                    active_grants_total == 0 and paired_pairings_total == 0
                ),
                "unpaired_caches_and_queues_unavailable": (
                    pending_queues_total == 0 and valid_caches_total == 0
                ),
                "semantic": semantic,
                "snapshot_sha256": snapshot_state["sha256"],
                "real_activation": False,
            }
        except (RecoveryError, sqlite3.Error) as exc:
            if isinstance(exc, RecoveryError):
                raise
            raise RecoveryVerificationError(
                f"recovered database verification failed: {exc}"
            ) from exc
    finally:
        conn.close()


def recover_snapshot(
    ws: lc.Workspace,
    target_name: str,
    *,
    configure_connection_hook: Callable[[sqlite3.Connection], None] | None = None,
    staging_write_hook: Callable[[Path, int, int], None] | None = None,
    pre_commit_hook: Callable[[Path], None] | None = None,
    after_commit_hook: Callable[[Path], None] | None = None,
    after_publish_hook: Callable[[Path], None] | None = None,
) -> dict[str, Any]:
    """校验旧快照与可信当前权威，在隔离副本逐项覆盖后不覆盖发布恢复目标。"""
    if not isinstance(target_name, str) or not lc.SAFE_NAME_RE.fullmatch(target_name):
        raise SafetyBoundaryError("recovery target name must be simple [a-z0-9-]")
    authority_state = _validate_authority(ws)
    snapshot_state = _validate_snapshot(ws)
    _check_authority_covers_snapshot(snapshot_state, authority_state)
    authority_sha_before = authority_state["sha256"]
    snapshot_sha_before = snapshot_state["sha256"]
    snap_file = snapshot_path(ws)
    target = _guard_target_absent(ws, target_path(ws, target_name))
    staging = ws.import_root / (
        f"{STAGING_PREFIX}recovery-{uuid.uuid4().hex}.partial"
    )
    published = False
    published_inode: int | None = None
    try:
        _copy_snapshot_staged(
            snap_file,
            staging,
            expected_sha=snapshot_sha_before,
            expected_size=snapshot_state["size_bytes"],
            fault_hook=staging_write_hook,
        )
        conn = sqlite3.connect(str(staging), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            if configure_connection_hook is not None:
                configure_connection_hook(conn)
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(RECEIPT_SCHEMA_SQL)
                conn.execute(ISOLATION_SCHEMA_SQL)
                if not conn.in_transaction:
                    raise RecoveryExecutionError(
                        "receipt schema script closed transaction",
                        sqlite_errorcode=None,
                        sqlite_errorname=None,
                        cause_type="RecoveryExecutionError",
                    )
                for op in sorted(
                    authority_state["operations"].values(),
                    key=lambda row: row["operation_id"],
                ):
                    conn.execute(
                        "INSERT INTO operations(operation_id,owner_id,character_id,kind,"
                        "target_type,target_id,created_at,record_version) "
                        "VALUES(?,?,?,?,?,?,?,?) "
                        "ON CONFLICT(operation_id) DO UPDATE SET "
                        "owner_id=excluded.owner_id,character_id=excluded.character_id,"
                        "kind=excluded.kind,target_type=excluded.target_type,"
                        "target_id=excluded.target_id,created_at=excluded.created_at,"
                        "record_version=excluded.record_version",
                        (
                            op["operation_id"],
                            op["owner_id"],
                            op["character_id"],
                            op["kind"],
                            op["target_type"],
                            op["target_id"],
                            op["created_at"],
                            op["record_version"],
                        ),
                    )
                for key, row in sorted(authority_state["tombstones"].items()):
                    conn.execute(
                        "INSERT INTO tombstones(owner_id,character_id,target_type,"
                        "target_id,deleted_at,operation_id,record_version) "
                        "VALUES(?,?,?,?,?,?,?) "
                        "ON CONFLICT(owner_id,character_id,target_type,target_id) "
                        "DO UPDATE SET deleted_at=excluded.deleted_at,"
                        "operation_id=excluded.operation_id,"
                        "record_version=excluded.record_version",
                        (
                            row["owner_id"],
                            row["character_id"],
                            row["target_type"],
                            row["target_id"],
                            row["deleted_at"],
                            row["operation_id"],
                            row["record_version"],
                        ),
                    )
                    _apply_delete_propagation(
                        conn, row["owner_id"], row["character_id"], row["target_id"]
                    )
                for key, row in sorted(authority_state["revocations"].items()):
                    conn.execute(
                        "INSERT INTO revocations(owner_id,character_id,subject_type,"
                        "subject_id,revoked_at,permission_version,operation_id,"
                        "record_version) VALUES(?,?,?,?,?,?,?,?) "
                        "ON CONFLICT(owner_id,character_id,subject_type,subject_id) "
                        "DO UPDATE SET revoked_at=excluded.revoked_at,"
                        "permission_version=excluded.permission_version,"
                        "operation_id=excluded.operation_id,"
                        "record_version=excluded.record_version",
                        (
                            row["owner_id"],
                            row["character_id"],
                            row["subject_type"],
                            row["subject_id"],
                            row["revoked_at"],
                            row["permission_version"],
                            row["operation_id"],
                            row["record_version"],
                        ),
                    )
                    _apply_revocation_propagation(
                        conn,
                        row["owner_id"],
                        row["character_id"],
                        row["subject_type"],
                        row["subject_id"],
                        row["record_version"],
                    )
                conn.execute("DELETE FROM scope_watermarks")
                conn.executemany(
                    "INSERT INTO scope_watermarks(owner_id,character_id,"
                    "tombstone_watermark,permission_watermark) VALUES(?,?,?,?)",
                    [
                        (
                            owner,
                            character,
                            authority_state["scope_watermarks"][(owner, character)][0],
                            authority_state["scope_watermarks"][(owner, character)][1],
                        )
                        for owner, character in SCOPES
                    ],
                )
                conn.execute("DELETE FROM authority_meta")
                conn.executemany(
                    "INSERT INTO authority_meta(key,value) VALUES(?,?)",
                    sorted(authority_state["authority_meta"].items()),
                )
                for op in sorted(
                    authority_state["operations"].values(),
                    key=lambda row: row["operation_id"],
                ):
                    conn.execute(
                        "INSERT INTO recovery_receipts(owner_id,character_id,operation_id,"
                        "kind,target_type,target_id,recorded_at,record_version,"
                        "authority_digest) VALUES(?,?,?,?,?,?,?,?,?)",
                        (
                            op["owner_id"],
                            op["character_id"],
                            op["operation_id"],
                            op["kind"],
                            op["target_type"],
                            op["target_id"],
                            op["created_at"],
                            op["record_version"],
                            authority_state["ledger_digest"],
                        ),
                    )
                _apply_recovery_isolation(conn)
                conn.execute("PRAGMA user_version=2")
                if conn.execute("PRAGMA foreign_key_check").fetchall():
                    raise RecoveryVerificationError("recovery staging foreign key check failed")
                if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                    raise RecoveryVerificationError("recovery staging integrity check failed")
                if pre_commit_hook is not None:
                    pre_commit_hook(staging)
                conn.commit()
            except BaseException as exc:
                if conn.in_transaction:
                    conn.rollback()
                if isinstance(exc, sqlite3.Error):
                    raise RecoveryExecutionError(
                        f"recovery transaction failed: {getattr(exc, 'sqlite_errorname', type(exc).__name__)}",
                        sqlite_errorcode=getattr(exc, "sqlite_errorcode", None),
                        sqlite_errorname=getattr(exc, "sqlite_errorname", None),
                        cause_type=type(exc).__name__,
                    ) from exc
                raise
        finally:
            conn.close()
        cd.fsync_file(staging)
        if after_commit_hook is not None:
            after_commit_hook(staging)
        staged_facts = _validate_recovered_database(
            ws, staging, authority_state, snapshot_state
        )
        if cd.sha256_file(ws.source_path) != authority_sha_before:
            raise RecoveryVerificationError("authority source changed during recovery")
        if cd.sha256_file(snap_file) != snapshot_sha_before:
            raise SnapshotVerificationError("legacy snapshot changed during recovery")
        _guard_target_absent(ws, target_path(ws, target_name))
        try:
            cd.publish_hardlink_no_overwrite(staging, target)
        except FileExistsError as exc:
            raise SafetyBoundaryError(
                f"refusing to overwrite existing recovery target: {target.name}"
            ) from exc
        published = True
        published_inode = os.lstat(target).st_ino
        if after_publish_hook is not None:
            after_publish_hook(target)
        os.unlink(staging)
        cd.fsync_dir(ws.import_root)
        post_facts = _validate_recovered_database(
            ws, target, authority_state, snapshot_state
        )
        if cd.sha256_file(ws.source_path) != authority_sha_before:
            raise RecoveryVerificationError("authority source changed during target publish")
        if cd.sha256_file(snap_file) != snapshot_sha_before:
            raise SnapshotVerificationError("legacy snapshot changed during target publish")
        for suffix in cd.SIDECAR_SUFFIXES:
            if os.path.lexists(str(target) + suffix):
                raise RecoveryVerificationError("recovered target has unexpected sidecar")
        return {
            "target_name": target.name,
            "target_sha256": cd.sha256_file(target),
            "snapshot_sha256": snapshot_sha_before,
            "authority_sha256": authority_sha_before,
            "snapshot_unchanged": True,
            "authority_unchanged": True,
            "published_once": True,
            "per_record_overlay": True,
            "authorization_isolation_applied": True,
            "isolation_policy": "remove_all_active_authorizations_and_pairings_requires_reauthorization",
            "recovery_receipts": post_facts["recovery_receipts"],
            "isolation_items": post_facts["isolation_items"],
            "isolation_breakdown": post_facts["isolation_breakdown"],
            "tombstones": post_facts["tombstones"],
            "revocations": post_facts["revocations"],
            "ledger_digest": post_facts["ledger_digest"],
            "recovered_matches_expected_state": post_facts[
                "recovered_matches_expected_state"
            ],
            "ledger_matches_authority": post_facts["ledger_matches_authority"],
            "business_tables_match_authority": post_facts[
                "business_tables_match_authority"
            ],
            "authorization_isolation_matches_expected": post_facts[
                "authorization_isolation_matches_expected"
            ],
            "active_search_docs": post_facts["semantic"]["active_search_docs"],
            "recovered_active_grants": post_facts["recovered_active_grants"],
            "recovered_active_pairings": post_facts["recovered_active_pairings"],
            "recovered_pending_queues": post_facts["recovered_pending_queues"],
            "recovered_valid_caches": post_facts["recovered_valid_caches"],
            "revoked_grants_preserved": post_facts["revoked_grants_preserved"],
            "revoked_pairings_preserved": post_facts["revoked_pairings_preserved"],
            "deleted_content_not_resurrected": post_facts["semantic"]["deleted_content_logically_absent"],
            "derived_content_not_resurrected": post_facts["semantic"]["deleted_derived_content_logically_absent"],
            "historical_authorization_not_reactivated": post_facts[
                "historical_authorization_not_reactivated"
            ],
            "unpaired_caches_and_queues_unavailable": post_facts[
                "unpaired_caches_and_queues_unavailable"
            ],
            "unrelated_business_preserved": post_facts["semantic"][
                "unrelated_business_preserved"
            ],
            "other_scope_business_preserved": post_facts["semantic"][
                "other_scope_business_preserved"
            ],
            "integrity_check": post_facts["integrity_check"],
            "foreign_key_check": post_facts["foreign_key_check"],
            "real_activation": False,
            "physical_erase_promised": False,
        }
    except BaseException:
        if os.path.lexists(staging):
            cd.remove_path(staging)
        if published and published_inode is not None and os.path.lexists(target):
            keep_target = False
            try:
                target_stat = os.lstat(target)
                if (
                    stat.S_ISREG(target_stat.st_mode)
                    and not os.path.islink(target)
                    and target_stat.st_ino == published_inode
                ):
                    _validate_recovered_database(
                        ws, target, authority_state, snapshot_state
                    )
                    keep_target = True
            except BaseException:
                keep_target = False
            if not keep_target:
                try:
                    target_stat = os.lstat(target)
                    if (
                        stat.S_ISREG(target_stat.st_mode)
                        and not os.path.islink(target)
                        and target_stat.st_ino == published_inode
                    ):
                        os.unlink(target)
                        cd.fsync_dir(ws.import_root)
                except OSError:
                    pass
        raise


def verify_recovered_target(ws: lc.Workspace, target_name: str) -> dict[str, Any]:
    authority_state = _validate_authority(ws)
    snapshot_state = _validate_snapshot(ws)
    _check_authority_covers_snapshot(snapshot_state, authority_state)
    target = _guard_existing_target(ws, target_name)
    facts = _validate_recovered_database(ws, target, authority_state, snapshot_state)
    return {
        "target_name": target.name,
        "target_sha256": cd.sha256_file(target),
        "target_nlink": os.lstat(target).st_nlink,
        "schema_fingerprint": facts["schema_fingerprint"],
        "recovered_matches_expected_state": facts[
            "recovered_matches_expected_state"
        ],
        "ledger_matches_authority": facts["ledger_matches_authority"],
        "business_tables_match_authority": facts["business_tables_match_authority"],
        "authorization_isolation_matches_expected": facts[
            "authorization_isolation_matches_expected"
        ],
        "recovered_active_grants": facts["recovered_active_grants"],
        "recovered_active_pairings": facts["recovered_active_pairings"],
        "recovered_pending_queues": facts["recovered_pending_queues"],
        "recovered_valid_caches": facts["recovered_valid_caches"],
        "revoked_grants_preserved": facts["revoked_grants_preserved"],
        "revoked_pairings_preserved": facts["revoked_pairings_preserved"],
        "isolation_items": facts["isolation_items"],
        "isolation_breakdown": facts["isolation_breakdown"],
        "historical_authorization_not_reactivated": facts[
            "historical_authorization_not_reactivated"
        ],
        "unpaired_caches_and_queues_unavailable": facts[
            "unpaired_caches_and_queues_unavailable"
        ],
        "semantic": facts["semantic"],
        "recovery_receipts": facts["recovery_receipts"],
    }


def _cleanup_workspace(ws: lc.Workspace) -> None:
    ws.cleanup()


def _drill_d05_propagation_recovery() -> dict[str, Any]:
    ws = lc.Workspace.create()
    try:
        initialize_recovery_fixture(ws)
        source_before = cd.sha256_file(ws.source_path)
        snapshot_before = md._tree_snapshot(ws.work_root)
        propagation = verify_propagation_state(ws)
        authority_before = _validate_authority(ws)
        recovered = recover_snapshot(ws, "recovered")
        target = target_path(ws, "recovered")
        target_before = cd.sha256_file(target)
        reopened = verify_recovered_target(ws, "recovered")
        if cd.sha256_file(ws.source_path) != source_before:
            raise RecoveryVerificationError("authority source changed after recovery")
        if md._tree_snapshot(ws.work_root) != snapshot_before:
            raise SnapshotVerificationError("old snapshot changed after recovery")
        if cd.sha256_file(target) != target_before:
            raise RecoveryVerificationError("recovered target changed after verification")
        with self_check_snapshot(ws) as snap_conn:
            if not _snapshot_has_old_content(snap_conn):
                raise SnapshotVerificationError("snapshot lacks old synthetic content")
        return {
            "events": [
                {
                    "operation_id": op["operation_id"],
                    "scope": SCOPE_LABELS[(op["owner_id"], op["character_id"])],
                    "kind": op["kind"],
                    "target_type": op["target_type"],
                    "target_id": op["target_id"],
                    "record_version": op["record_version"],
                    "created_at": op["created_at"],
                }
                for op in CURRENT_EVENTS
            ],
            "propagation": propagation["propagation"],
            "scope_a_row_states": propagation["scope_a_row_states"],
            "scope_a_tombstones": propagation["scope_a_tombstones"],
            "scope_a_revocations": propagation["scope_a_revocations"],
            "scope_watermarks": propagation["scope_watermarks"],
            "authority_digest": authority_before["ledger_digest"],
            "snapshot_sha256": propagation["snapshot_sha256"],
            "old_snapshot_had_deleted_content": propagation["old_snapshot_had_deleted_content"],
            "tombstones_minimal_no_content_columns": propagation["tombstones_minimal_no_content_columns"],
            "recovery": recovered,
            "target_reverified": reopened,
            "source_unchanged": True,
            "snapshot_unchanged": True,
            "target_unchanged": True,
            "trust_assumptions": [
                "workspace_created_synthetic_authority_with_authority_meta_digest_is_trusted",
                "old_snapshot_is_untrusted_data_source_verified_by_hash_schema_integrity",
                "missing_or_unverifiable_authority_must_reject_publish",
                "no_real_activation_no_physical_erase_promise",
            ],
            "real_activation": False,
            "physical_erase_promised": False,
        }
    finally:
        _cleanup_workspace(ws)


class self_check_snapshot:
    """Tiny read-only context manager used by drill/test for old snapshot inspection."""

    def __init__(self, ws: lc.Workspace):
        self.ws = ws
        self.conn: sqlite3.Connection | None = None

    def __enter__(self) -> sqlite3.Connection:
        self.conn = _connect_ro(snapshot_path(self.ws))
        return self.conn

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        if self.conn is not None:
            self.conn.close()
        return False


def _run_child(
    script: str, args: list[str], *, timeout: float = CHILD_TIMEOUT_SECONDS
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.Popen(
        [sys.executable, "-B", "-W", "error", "-c", script, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.communicate(timeout=5.0)
        except subprocess.TimeoutExpired:
            pass
        raise RecoveryError(
            f"recovery child process timed out after {timeout:g}s and was killed"
        )
    return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)


def _drill_d05_rejections() -> dict[str, Any]:
    results: dict[str, Any] = {"rejected": {}, "details": {}}

    def fresh() -> lc.Workspace:
        ws = lc.Workspace.create()
        initialize_recovery_fixture(ws)
        return ws

    def expect_reject(
        label: str,
        mutate: Callable[[lc.Workspace], None],
        error_type: type[RecoveryError],
        *,
        pre_recover: bool = True,
    ) -> None:
        ws = fresh()
        try:
            if pre_recover:
                recover_snapshot(ws, "existing-success")
            existing_files = {
                p.name: cd.sha256_file(p)
                for p in ws.import_root.iterdir()
                if p.is_file()
            }
            snapshot_before = md._tree_snapshot(ws.work_root)
            mutate(ws)
            source_sha = cd.sha256_file(ws.source_path) if os.path.lexists(ws.source_path) else None
            snapshot_after_mutation = md._tree_snapshot(ws.work_root)
            try:
                recover_snapshot(ws, "should-not-publish")
            except error_type as exc:
                results["rejected"][label] = True
                results["details"][label] = {
                    "error_class": type(exc).__name__,
                    "category": getattr(exc, "error_category", type(exc).__name__),
                }
            except RecoveryError as exc:
                raise RecoveryVerificationError(
                    f"{label}: unexpected rejection type {type(exc).__name__}: {exc}"
                ) from exc
            else:
                raise RecoveryVerificationError(f"{label}: rejection scenario published target")
            if os.path.lexists(target_path(ws, "should-not-publish")):
                raise RecoveryVerificationError(f"{label}: target was published")
            if any(p.name.startswith(STAGING_PREFIX) for p in ws.import_root.iterdir()):
                raise RecoveryVerificationError(f"{label}: staging residue remains")
            if source_sha is not None and cd.sha256_file(ws.source_path) != source_sha:
                raise RecoveryVerificationError(f"{label}: authority changed by rejected recovery")
            if md._tree_snapshot(ws.work_root) != snapshot_after_mutation:
                raise RecoveryVerificationError(f"{label}: snapshot changed by rejected recovery")
            for name, sha in existing_files.items():
                if cd.sha256_file(ws.import_root / name) != sha:
                    raise RecoveryVerificationError(f"{label}: existing result changed")
            results["details"][label]["no_target_published"] = True
            results["details"][label]["existing_preserved"] = True
        finally:
            ws.cleanup()

    # 1. authority missing
    expect_reject(
        "authority_missing",
        lambda ws: cd.remove_path(ws.source_path),
        AuthorityVerificationError,
    )
    # 2. authority ledger unverifiable/tampered
    def tamper_meta(ws: lc.Workspace) -> None:
        conn = _connect_rw(ws.source_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("UPDATE authority_meta SET value=? WHERE key='ledger_digest'", ("0" * 64,))
            conn.commit()
        finally:
            conn.close()

    expect_reject("authority_unverifiable", tamper_meta, AuthorityVerificationError)
    # 3. rollback at same max watermark: drop historical snapshot tombstone+operation
    def rollback_same_max(ws: lc.Workspace) -> None:
        conn = _connect_rw(ws.source_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM tombstones WHERE operation_id='op-hist-delete'")
            conn.execute("DELETE FROM operations WHERE operation_id='op-hist-delete'")
            _refresh_authority_meta(conn)
            conn.commit()
        finally:
            conn.close()
        _validate_authority(ws)  # 自洽且最大水位仍为当前值
        conn = _connect_ro(ws.source_path)
        try:
            if int(conn.execute("SELECT tombstone_watermark FROM scope_watermarks WHERE owner_id=? AND character_id=?", SCOPE_A).fetchone()[0]) != 1700000000200:
                raise RecoveryVerificationError("same-max rollback probe max watermark changed")
        finally:
            conn.close()

    expect_reject(
        "rollback_same_max_missing_single",
        rollback_same_max,
        AuthorityRollbackError,
    )
    # 3b. rollback at same max permission watermark: drop historical snapshot revocation+operation
    def rollback_same_max_revocation(ws: lc.Workspace) -> None:
        conn = _connect_rw(ws.source_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM revocations WHERE operation_id='op-hist-revoke'")
            conn.execute("DELETE FROM operations WHERE operation_id='op-hist-revoke'")
            _refresh_authority_meta(conn)
            conn.commit()
        finally:
            conn.close()
        _validate_authority(ws)
        conn = _connect_ro(ws.source_path)
        try:
            if int(conn.execute(
                "SELECT permission_watermark FROM scope_watermarks WHERE owner_id=? AND character_id=?",
                SCOPE_A,
            ).fetchone()[0]) != 1700000000300:
                raise RecoveryVerificationError("same-max revocation probe watermark changed")
        finally:
            conn.close()

    expect_reject(
        "rollback_same_max_missing_revocation",
        rollback_same_max_revocation,
        AuthorityRollbackError,
    )
    # 3c. explicit scope watermark regression
    def watermark_rollback(ws: lc.Workspace) -> None:
        conn = _connect_rw(ws.source_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE scope_watermarks SET tombstone_watermark=1600000000000 "
                "WHERE owner_id=? AND character_id=?",
                SCOPE_A,
            )
            conn.commit()
        finally:
            conn.close()

    expect_reject("watermark_rollback", watermark_rollback, AuthorityRollbackError)
    # 4. scope mismatch: tombstone scope changed away from its operation scope
    def scope_mismatch(ws: lc.Workspace) -> None:
        conn = _connect_rw(ws.source_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE tombstones SET character_id=? WHERE operation_id='op-delete-src-main'",
                (SCOPE_B[1],),
            )
            _refresh_authority_meta(conn)
            conn.commit()
        finally:
            conn.close()

    expect_reject("scope_mismatch", scope_mismatch, AuthorityScopeError)
    # 5. corrupted authority file
    def corrupt_authority(ws: lc.Workspace) -> None:
        raw = bytearray(ws.source_path.read_bytes())
        raw[len(raw) // 2] ^= 0xFF
        ws.source_path.write_bytes(bytes(raw))

    expect_reject("corrupted_authority", corrupt_authority, AuthorityVerificationError)
    # 6. corrupted snapshot file
    def corrupt_snapshot(ws: lc.Workspace) -> None:
        snap = snapshot_path(ws)
        raw = bytearray(snap.read_bytes())
        raw[len(raw) // 2] ^= 0xFF
        snap.write_bytes(bytes(raw))

    expect_reject("corrupted_snapshot", corrupt_snapshot, SnapshotVerificationError)
    # 7. target overwrite/sidecar rejections with existing result preserved
    ws = fresh()
    try:
        recover_snapshot(ws, "existing-success")
        existing = target_path(ws, "existing-success")
        existing_sha = cd.sha256_file(existing)
        occupied = target_path(ws, "occupied")
        occupied.write_bytes(b"KEEP")
        try:
            recover_snapshot(ws, "occupied")
        except SafetyBoundaryError as exc:
            results["rejected"]["existing_target_overwrite"] = True
            results["details"]["existing_target_overwrite"] = {
                "error_class": type(exc).__name__,
                "category": getattr(exc, "error_category", type(exc).__name__),
                "no_target_published": True,
                "existing_preserved": True,
            }
        else:
            raise RecoveryVerificationError("existing target overwritten")
        if occupied.read_bytes() != b"KEEP":
            raise RecoveryVerificationError("existing target was modified")
        sidecar_target = target_path(ws, "sidecar")
        sidecar = Path(str(sidecar_target) + "-wal")
        sidecar.write_bytes(b"STALE")
        try:
            recover_snapshot(ws, "sidecar")
        except SafetyBoundaryError as exc:
            results["rejected"]["target_sidecar"] = True
            results["details"]["target_sidecar"] = {
                "error_class": type(exc).__name__,
                "category": getattr(exc, "error_category", type(exc).__name__),
                "no_target_published": True,
                "existing_preserved": True,
            }
        else:
            raise RecoveryVerificationError("sidecar target was accepted")
        if os.path.lexists(sidecar_target) or sidecar.read_bytes() != b"STALE":
            raise RecoveryVerificationError("sidecar guard modified files")
        if cd.sha256_file(existing) != existing_sha:
            raise RecoveryVerificationError("existing successful target changed")
        results["details"]["existing_target_and_sidecar"] = {
            "existing_preserved": True,
            "no_target_published": True,
        }
    finally:
        ws.cleanup()
    results["rejected_count"] = len(results["rejected"])
    results["all_rejected"] = all(results["rejected"].values())
    return results


def _drill_d06_fault_recovery() -> dict[str, Any]:
    ws = lc.Workspace.create()
    try:
        initialize_recovery_fixture(ws)
        initial_authority = _validate_authority(ws)
        initial_snapshot = _validate_snapshot(ws)
        authority_digest_before = initial_authority["ledger_digest"]
        snapshot_sha_before = initial_snapshot["sha256"]
        recover_snapshot(ws, "existing-success")
        existing = target_path(ws, "existing-success")
        source_sha = cd.sha256_file(ws.source_path)
        snapshot_tree = md._tree_snapshot(ws.work_root)
        existing_sha = cd.sha256_file(existing)
        invariants = {
            "authority_unchanged": lambda: cd.sha256_file(ws.source_path) == source_sha,
            "snapshot_unchanged": lambda: md._tree_snapshot(ws.work_root) == snapshot_tree,
            "existing_result_unchanged": lambda: cd.sha256_file(existing) == existing_sha,
        }
        steps: list[dict[str, Any]] = []

        def assert_invariants() -> None:
            for name, check in invariants.items():
                if not check():
                    raise RecoveryVerificationError(f"invariant broken: {name}")

        def assert_no_staging_and_no_target(name: str) -> None:
            if os.path.lexists(target_path(ws, name)):
                raise RecoveryVerificationError(f"{name}: target published on failure")
            if any(p.name.startswith(STAGING_PREFIX) for p in ws.import_root.iterdir()):
                raise RecoveryVerificationError(f"{name}: staging residue remains")

        # 1) real SQLITE_FULL on temporary staging DB via max_page_count
        full_probe: dict[str, int] = {}

        def configure_full(conn: sqlite3.Connection) -> None:
            page_count = int(conn.execute("PRAGMA page_count").fetchone()[0])
            conn.execute(f"PRAGMA max_page_count={page_count}")
            full_probe["page_count"] = page_count
            full_probe["max_page_count"] = int(
                conn.execute("PRAGMA max_page_count").fetchone()[0]
            )

        full_error: RecoveryExecutionError | None = None
        try:
            recover_snapshot(
                ws, "failed-sqlite-full", configure_connection_hook=configure_full
            )
        except RecoveryExecutionError as exc:
            full_error = exc
        else:
            raise RecoveryVerificationError("SQLITE_FULL injection did not fail")
        if (
            full_error.sqlite_errorcode != 13
            or full_error.sqlite_errorname != "SQLITE_FULL"
        ):
            raise RecoveryVerificationError(
                f"unexpected SQLite error: {full_error.sqlite_errorcode} / {full_error.sqlite_errorname}"
            )
        assert_no_staging_and_no_target("failed-sqlite-full")
        assert_invariants()
        steps.append(
            {
                "step": "sqlite_full",
                "stage": "recovery_transaction_writes",
                "error_class": full_error.cause_type,
                "error_category": full_error.error_category,
                "sqlite_errorcode": full_error.sqlite_errorcode,
                "sqlite_errorname": full_error.sqlite_errorname,
                "temporary_staging_db": {
                    "page_count": full_probe["page_count"],
                    "max_page_count": full_probe["max_page_count"],
                },
                "target_published": False,
                "staging_cleaned": True,
            }
        )

        # 2) ENOSPC during actual staging copy write
        def enospc_hook(dest: Path, chunk_no: int, written: int) -> None:
            raise OSError(errno.ENOSPC, "simulated ENOSPC during staging copy")

        write_error: RecoveryStagingWriteError | None = None
        try:
            recover_snapshot(
                ws, "failed-enospc", staging_write_hook=enospc_hook
            )
        except RecoveryStagingWriteError as exc:
            write_error = exc
        else:
            raise RecoveryVerificationError("ENOSPC injection did not fail")
        if write_error.error_category != "ENOSPC" or write_error.errno_value != errno.ENOSPC:
            raise RecoveryVerificationError("unexpected ENOSPC error metadata")
        assert_no_staging_and_no_target("failed-enospc")
        assert_invariants()
        steps.append(
            {
                "step": "staging_write_enospc",
                "stage": "staging_copy_write",
                "error_class": write_error.cause_type,
                "error_category": write_error.error_category,
                "errno": write_error.errno_value,
                "target_published": False,
                "staging_cleaned": True,
            }
        )

        # 3) subprocess interruption inside transaction before commit
        def run_child(target_name: str, hook_kw: str, exit_code: int) -> subprocess.CompletedProcess[str]:
            script = (
                "import os, sys\n"
                "sys.dont_write_bytecode = True\n"
                "sys.path.insert(0, sys.argv[1])\n"
                "import recovery_drill as r\n"
                "ws = r.lc.Workspace.open(sys.argv[2])\n"
                "def hook(path):\n"
                "    os._exit(int(sys.argv[4]))\n"
                f"r.recover_snapshot(ws, sys.argv[3], {hook_kw}=hook)\n"
                "os._exit(0)\n"
            )
            return _run_child(
                script, [str(HERE), str(ws.root), target_name, str(exit_code)]
            )

        tx_proc = run_child("interrupted-transaction", "pre_commit_hook", IMPORT_INTERRUPT_EXIT)
        if tx_proc.returncode != IMPORT_INTERRUPT_EXIT:
            raise RecoveryVerificationError(
                f"transaction interruption child rc={tx_proc.returncode}: {tx_proc.stderr.strip()}"
            )
        if os.path.lexists(target_path(ws, "interrupted-transaction")):
            raise RecoveryVerificationError("transaction interruption published target")
        residue_tx = [
            p for p in ws.import_root.iterdir() if p.name.startswith(STAGING_PREFIX)
        ]
        if not residue_tx:
            raise RecoveryVerificationError("expected staging residue after transaction interruption")
        assert_invariants()
        reopened = lc.Workspace.open(ws.root)
        removed_tx = reopened.cleanup_staging()
        if not removed_tx or reopened.cleanup_staging():
            raise RecoveryVerificationError("transaction interruption cleanup not precise/idempotent")
        assert_invariants()
        steps.append(
            {
                "step": "interrupt_in_transaction",
                "stage": "before_commit",
                "exit_code": tx_proc.returncode,
                "target_published": False,
                "staging_residue_detected": True,
                "staging_cleaned": True,
                "cleanup_idempotent": True,
            }
        )

        # 4) subprocess interruption after commit before publish validation
        commit_proc = run_child("interrupted-after-commit", "after_commit_hook", AFTER_COMMIT_EXIT)
        if commit_proc.returncode != AFTER_COMMIT_EXIT:
            raise RecoveryVerificationError(
                f"after-commit interruption child rc={commit_proc.returncode}: {commit_proc.stderr.strip()}"
            )
        if os.path.lexists(target_path(ws, "interrupted-after-commit")):
            raise RecoveryVerificationError("after-commit interruption published target")
        residue_commit = [
            p for p in ws.import_root.iterdir() if p.name.startswith(STAGING_PREFIX)
        ]
        if not residue_commit:
            raise RecoveryVerificationError("expected staging residue after after-commit interruption")
        assert_invariants()
        reopened = lc.Workspace.open(ws.root)
        removed_commit = reopened.cleanup_staging()
        if not removed_commit or reopened.cleanup_staging():
            raise RecoveryVerificationError("after-commit cleanup not precise/idempotent")
        assert_invariants()
        steps.append(
            {
                "step": "interrupt_after_commit_before_publish",
                "stage": "after_commit_before_publish",
                "exit_code": commit_proc.returncode,
                "target_published": False,
                "staging_residue_detected": True,
                "staging_cleaned": True,
                "cleanup_idempotent": True,
            }
        )

        # 5) post-publish interruption: published target stays intact after cleanup
        pub_proc = run_child("post-publish-boundary", "after_publish_hook", AFTER_PUBLISH_EXIT)
        if pub_proc.returncode != AFTER_PUBLISH_EXIT:
            raise RecoveryVerificationError(
                f"post-publish interruption child rc={pub_proc.returncode}: {pub_proc.stderr.strip()}"
            )
        post_target = target_path(ws, "post-publish-boundary")
        if not post_target.is_file():
            raise RecoveryVerificationError("post-publish interruption removed successful target")
        residue_pub = [
            p for p in ws.import_root.iterdir() if p.name.startswith(STAGING_PREFIX)
        ]
        if len(residue_pub) != 1:
            raise RecoveryVerificationError("expected one post-publish staging hardlink")
        if (
            not os.path.samefile(post_target, residue_pub[0])
            or post_target.stat().st_nlink != 2
        ):
            raise RecoveryVerificationError("post-publish target/staging hardlink mismatch")
        assert_invariants()
        reopened = lc.Workspace.open(ws.root)
        removed_pub_1 = reopened.cleanup_staging()
        removed_pub_2 = reopened.cleanup_staging()
        if len(removed_pub_1) != 1 or removed_pub_2:
            raise RecoveryVerificationError("post-publish cleanup not precise/idempotent")
        if not post_target.is_file() or post_target.stat().st_nlink != 1:
            raise RecoveryVerificationError("post-publish cleanup damaged published target")
        post_verified = verify_recovered_target(reopened, "post-publish-boundary")
        assert_invariants()
        steps.append(
            {
                "step": "interrupt_after_publish",
                "stage": "after_publish_before_unlink_staging",
                "exit_code": pub_proc.returncode,
                "published_target_preserved": True,
                "staging_residue_detected": True,
                "staging_cleaned": True,
                "cleanup_idempotent": True,
                "target_nlink_after_cleanup": post_verified["target_nlink"],
                "target_reverified": True,
                "target_sha256": post_verified["target_sha256"],
            }
        )

        # 6) retry succeeds after cleanup; existing successful target stays
        retry = recover_snapshot(reopened, "retried-success")
        assert_invariants()
        retried_verified = verify_recovered_target(reopened, "retried-success")
        existing_verified = verify_recovered_target(reopened, "existing-success")
        authority_verified = _validate_authority(reopened)
        snapshot_verified = _validate_snapshot(reopened)
        steps.append(
            {
                "step": "retry_after_faults",
                "target_name": retry["target_name"],
                "retry_ok": True,
                "target_sha256": retry["target_sha256"],
                "target_reverified": bool(
                    retried_verified["recovered_matches_expected_state"]
                ),
            }
        )
        return {
            "steps": steps,
            "invariants": {
                "authority_unchanged": invariants["authority_unchanged"](),
                "snapshot_unchanged": invariants["snapshot_unchanged"](),
                "existing_result_unchanged": invariants["existing_result_unchanged"](),
                "no_half_published_target": True,
                "post_publish_success_target_not_deleted": True,
                "retry_succeeded": True,
            },
            "verification": {
                "authority_reverified": authority_verified["ledger_digest"]
                == authority_digest_before,
                "snapshot_reverified": snapshot_verified["sha256"]
                == snapshot_sha_before,
                "existing_target_reverified": bool(
                    existing_verified["recovered_matches_expected_state"]
                ),
                "existing_target_sha256": existing_verified["target_sha256"],
                "existing_target_historical_authorization_not_reactivated": bool(
                    existing_verified["historical_authorization_not_reactivated"]
                ),
                "existing_target_isolation_items": existing_verified["isolation_items"],
                "retry_target_reverified": bool(
                    retried_verified["recovered_matches_expected_state"]
                ),
                "retry_target_sha256": retried_verified["target_sha256"],
                "retry_target_historical_authorization_not_reactivated": bool(
                    retried_verified["historical_authorization_not_reactivated"]
                ),
                "published_boundary_target_sha256": post_verified["target_sha256"],
                "published_boundary_target_reverified": bool(
                    post_verified["recovered_matches_expected_state"]
                ),
                "published_boundary_target_historical_authorization_not_reactivated": bool(
                    post_verified["historical_authorization_not_reactivated"]
                ),
                "published_boundary_target_isolation_items": post_verified[
                    "isolation_items"
                ],
                "no_failure_target_published": all(
                    not os.path.lexists(target_path(ws, name))
                    for name in (
                        "failed-sqlite-full",
                        "failed-enospc",
                        "interrupted-transaction",
                        "interrupted-after-commit",
                    )
                ),
                "successful_targets_preserved": [
                    existing.name,
                    "post-publish-boundary.sqlite3",
                    retry["target_name"],
                ],
            },
            "simulation_scope": {
                "sqlite_full": "real_SQLITE_FULL_error_code_13_on_temp_staging_db_via_max_page_count",
                "enospc": "injected_OSError_ENOSPC_at_actual_staging_write_step",
                "interruption": "subprocess_os_exit_at_deterministic_boundaries",
                "disk_filled": False,
                "real_permissions_touched": False,
            },
            "real_activation": False,
            "physical_erase_promised": False,
        }
    finally:
        ws.cleanup()


def run_recovery_drill() -> dict[str, Any]:
    scenarios: tuple[tuple[str, Callable[[], dict[str, Any]]], ...] = (
        ("d05_propagation_recovery", _drill_d05_propagation_recovery),
        ("d05_authority_rejections", _drill_d05_rejections),
        ("d06_fault_recovery", _drill_d06_fault_recovery),
    )
    report: dict[str, Any] = {
        "format": REPORT_FORMAT,
        "synthetic_only": True,
        "test_only_model": True,
        "status": "ok",
        "scenarios": {},
    }
    for name, runner in scenarios:
        try:
            detail = runner()
        except Exception as exc:  # noqa: BLE001 - drill reports failures
            report["status"] = "failed"
            report["scenarios"][name] = {
                "passed": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
        else:
            report["scenarios"][name] = {"passed": True, **detail}
    cd.prune_runtime_root(lc.RUNTIME_DIR)
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_recovery_drill.py",
        prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "D05/D06 合成演练：删除/撤权传播、旧快照防复活、恢复链路故障注入。"
            "只操作工具生成的临时合成工作区，无外部路径参数。"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D05/D06 JSON 演练")
    test_parser = subparsers.add_parser("test", help="运行 D05/D06 专项单元测试")
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON（默认输出不变）"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "drill":
            report = run_recovery_drill()
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if report["status"] == "ok" else 1
        if args.command == "test":
            if getattr(args, "json", False):
                return cd.run_unittest_cli(
                    HERE,
                    "test_recovery_drill.py",
                    prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                    json_output=True,
                )
            return run_unit_tests()
    finally:
        cd.prune_runtime_root(lc.RUNTIME_DIR)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
