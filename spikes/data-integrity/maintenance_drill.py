#!/usr/bin/env python3
"""D07 大规模合成基准 + D08 多代备份轮转 + D09 合成索引维护演练。

仅操作本工具在 spikes/data-integrity/.runtime/life-* 创建的临时合成工作区；
不访问真实库/外部路径，不修改应用 schema 或任何正式策略。所有保留数量、
字节预算、工作负载与阈值均是实验参数，不代表生产保留期或性能承诺。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import resource
import shutil
import sqlite3
import stat
import subprocess
import sys
import threading
import time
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

SCOPES = (
    ("owner-alpha", "char-alpha"),
    ("owner-alpha", "char-beta"),
    ("owner-beta", "char-alpha"),
    ("owner-beta", "char-beta"),
    ("owner-gamma", "char-alpha"),
    ("owner-gamma", "char-beta"),
)
SCOPE_COUNT = len(SCOPES)
MODEL_FORMAT = "u-aetheria.maintenance-synthetic-model-v1"
BACKUP_FORMAT = "u-aetheria.maintenance.backup-v1"
BACKUP_FORMAT_VERSION = 1
REPORT_FORMAT = "u-aetheria.maintenance-drill-report-v1"
BENCHMARK_FORMAT = "u-aetheria.maintenance-benchmark-report-v1"
STAGING_PREFIX = lc.STAGING_PREFIX
BACKUP_NAME_RE = re.compile(r"^backup-g(\d{3})\.(sqlite3|json)$")
FULL_BENCHMARK_ROWS_PER_SCOPE = 20000
FULL_BENCHMARK_ROW_COUNT = FULL_BENCHMARK_ROWS_PER_SCOPE * SCOPE_COUNT  # 120000
FULL_BENCHMARK_READS = 1200
FULL_BENCHMARK_WRITES = 240
SMALL_BENCHMARK_ROWS_PER_SCOPE = 300
SMALL_BENCHMARK_READS = 48
SMALL_BENCHMARK_WRITES = 12
BENCHMARK_SYNC_TIMEOUT_SECONDS = 5.0
BENCHMARK_JOIN_TIMEOUT_SECONDS = 30.0
D08_BASE_ROWS_PER_SCOPE = 12
D09_ROWS_PER_SCOPE = 280
D09_QUERY_SAMPLES = 20
INDEX_QUERY_LIMIT = 40
D09_QUERY_SCOPE = SCOPES[0]
D09_QUERY_START = 1_700_000_000_000 + 20_000
D09_QUERY_END = 1_700_000_000_000 + 200_000
D09_REQUIRED_INDEX = "idx_items_scope_state_updated"
D09_UNRELATED_INDEX = "idx_items_kind"
D09_FTS_TABLE = "items_fts"
D09_DELETED_TOKEN = "deletedstaletoken"
REQUIRED_INDEX_SQL = (
    f"CREATE INDEX {D09_REQUIRED_INDEX} ON items("
    "owner_id, character_id, state, updated_at, item_id)"
)
UNRELATED_INDEX_SQL = (
    f"CREATE INDEX {D09_UNRELATED_INDEX} ON items(owner_id, character_id, kind)"
)
FTS_DDL = (
    f"CREATE VIRTUAL TABLE {D09_FTS_TABLE} USING fts5("
    "owner_id UNINDEXED, character_id UNINDEXED, item_id UNINDEXED, "
    "token_text, tokenize='unicode61')"
)
MODEL_TABLES_SQL = """
CREATE TABLE maint_meta(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE items(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    item_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    payload TEXT,
    search_text TEXT,
    state TEXT NOT NULL CHECK(state IN ('active','deleted')),
    version INTEGER NOT NULL CHECK(version > 0),
    updated_at INTEGER NOT NULL,
    PRIMARY KEY(owner_id, character_id, item_id)
);
CREATE TABLE deletions(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    item_id INTEGER NOT NULL,
    deleted_at INTEGER NOT NULL,
    operation_id TEXT NOT NULL,
    PRIMARY KEY(owner_id, character_id, item_id),
    FOREIGN KEY(owner_id, character_id, item_id)
        REFERENCES items(owner_id, character_id, item_id)
);
""" + UNRELATED_INDEX_SQL + ";\n" + REQUIRED_INDEX_SQL + ";\n"
BACKUP_META_KEYS = {
    "format",
    "format_version",
    "workspace_id",
    "nonce",
    "seq",
    "database_file",
    "sha256",
    "size_bytes",
    "sqlite_user_version",
    "schema_fingerprint",
    "integrity_check",
    "foreign_key_check",
    "content_digest",
    "active_rows",
    "deleted_rows",
    "deletion_rows",
    "restore_probe_ok",
    "created_at",
}
INDEX_QUERY_SQL = (
    "SELECT item_id, kind, updated_at, version FROM items "
    "WHERE owner_id=? AND character_id=? AND state='active' "
    "AND updated_at>=? AND updated_at<=? "
    "ORDER BY updated_at ASC, item_id ASC LIMIT ?"
)
CHILD_TIMEOUT_SECONDS = 15.0
INDEX_CHILD_EXIT = 91


class MaintenanceError(Exception):
    """维护演练的一般失败。"""


class SafetyBoundaryError(MaintenanceError):
    """路径、覆盖、别名或链接边界被触发。"""


class StorageSpaceError(MaintenanceError):
    """运行前空间预检不足。"""


class BackupError(MaintenanceError):
    """备份创建/验证失败。"""


class BackupVerificationError(BackupError):
    """备份摘要、结构、完整性、内容或恢复探针校验失败。"""


class RetentionError(MaintenanceError):
    """备份保留轮转策略/安全拒绝。"""


class RetentionBudgetError(RetentionError):
    """保留集合超出字节预算。"""


class RetentionInterrupted(RetentionError):
    """轮转中断（可由测试钩子注入，重试可继续）。"""


class RestoreError(MaintenanceError):
    """从合成备份隔离恢复失败。"""


class IndexMaintenanceError(MaintenanceError):
    """索引维护失败/中断。"""


class BenchmarkError(MaintenanceError):
    """合成基准运行或结果断言失败。"""


_FTS5_CACHE: bool | None = None
_SCHEMA_FP_CACHE: str | None = None


def _json_bytes(obj: Any) -> bytes:
    return cd.json_bytes(obj)


def _sha256_text(value: str) -> str:
    return cd.sha256_bytes(value.encode("utf-8"))


def _rows_digest(rows: list[tuple[Any, ...]]) -> str:
    digest = hashlib.sha256()
    for row in rows:
        digest.update(
            json.dumps(
                [md._encode_sql_value(v) for v in row],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        digest.update(b"\n")
    return digest.hexdigest()


def _guard_ws_file(ws: lc.Workspace, path: Path | str, what: str) -> Path:
    return cd.guard_workspace_file(ws.root, path, what, SafetyBoundaryError)


def _guard_absent_target(ws: lc.Workspace, parent: Path, target: Path) -> Path:
    return cd.guard_direct_child_target(
        ws.root, parent, target, SafetyBoundaryError
    )


def _connect_ro(path: Path) -> sqlite3.Connection:
    return cd.connect_readonly(path, timeout=md.SQLITE_TIMEOUT_SECONDS)


def _free_bytes(ws: lc.Workspace, hook: Callable[[], int] | None) -> int:
    if hook is not None:
        return int(hook())
    return int(shutil.disk_usage(ws.root).free)


def _check_space(
    ws: lc.Workspace, required_bytes: int, *, free_bytes_hook: Callable[[], int] | None = None
) -> dict[str, int]:
    if not cd.is_int(required_bytes) or required_bytes < 0:
        raise MaintenanceError("space requirement must be a non-negative integer")
    free = _free_bytes(ws, free_bytes_hook)
    if free < required_bytes:
        raise StorageSpaceError(
            f"insufficient free space: need {required_bytes} bytes, available {free}"
        )
    return {"required_bytes": required_bytes, "available_bytes": free}


def _model_schema_fp() -> str:
    global _SCHEMA_FP_CACHE
    if _SCHEMA_FP_CACHE is None:
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(MODEL_TABLES_SQL)
            _SCHEMA_FP_CACHE = md._schema_fingerprint(conn)
        finally:
            conn.close()
    return _SCHEMA_FP_CACHE


def _fts5_available() -> bool:
    global _FTS5_CACHE
    if _FTS5_CACHE is None:
        conn = sqlite3.connect(":memory:")
        try:
            conn.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
            _FTS5_CACHE = True
        except sqlite3.OperationalError:
            _FTS5_CACHE = False
        finally:
            conn.close()
    return _FTS5_CACHE


def _connect_rw(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _kind(item_id: int) -> str:
    return ("note", "memory", "task")[item_id % 3]


def _payload(scope: tuple[str, str], item_id: int, revision: int = 1) -> str:
    return f"payload-{scope[0]}-{scope[1]}-item{item_id}-rev{revision}"


def _search_text(scope_index: int, item_id: int, kind: str) -> str:
    return f"activeitem{item_id} scope{scope_index} kind{kind}"


def _updated_at(scope_index: int, item_id: int, revision: int = 0) -> int:
    return 1_700_000_000_000 + item_id * 1000 + scope_index * 10 + revision * 10_000_000


def _scope_index(scope: tuple[str, str]) -> int:
    return SCOPES.index(scope)


def _fts_table_exists(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT sql FROM sqlite_schema WHERE type='table' AND name=?",
        (D09_FTS_TABLE,),
    ).fetchone()
    return (
        row is not None
        and isinstance(row[0], str)
        and "fts5" in row[0].lower()
    )


def _rebuild_fts(conn: sqlite3.Connection) -> None:
    if not _fts5_available():
        return
    conn.execute(f"DROP TABLE IF EXISTS {D09_FTS_TABLE}")
    conn.execute(FTS_DDL)
    conn.execute(
        f"INSERT INTO {D09_FTS_TABLE}(owner_id,character_id,item_id,token_text) "
        "SELECT owner_id,character_id,item_id,search_text FROM items "
        "WHERE state='active'"
    )


def _fts_expected_rows(conn: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return sorted(
        conn.execute(
            "SELECT owner_id,character_id,item_id,search_text FROM items "
            "WHERE state='active' ORDER BY owner_id,character_id,item_id"
        ).fetchall()
    )


def _fts_health(conn: sqlite3.Connection) -> dict[str, Any]:
    if not _fts5_available():
        return {
            "available": False,
            "tested": False,
            "status": "unavailable",
            "expected_rows": None,
            "indexed_rows": None,
            "matches_expected": None,
            "expected_digest": None,
            "indexed_digest": None,
        }
    expected = _fts_expected_rows(conn)
    expected_digest = _rows_digest(expected)
    if not _fts_table_exists(conn):
        return {
            "available": True,
            "tested": True,
            "status": "missing",
            "expected_rows": len(expected),
            "indexed_rows": 0,
            "matches_expected": False,
            "expected_digest": expected_digest,
            "indexed_digest": None,
        }
    try:
        indexed = sorted(
            conn.execute(
                f"SELECT owner_id,character_id,item_id,token_text FROM {D09_FTS_TABLE}"
            ).fetchall()
        )
    except sqlite3.Error as exc:
        return {
            "available": True,
            "tested": True,
            "status": "unreadable",
            "expected_rows": len(expected),
            "indexed_rows": None,
            "matches_expected": False,
            "expected_digest": expected_digest,
            "indexed_digest": None,
            "error": type(exc).__name__,
        }
    indexed_digest = _rows_digest(indexed)
    healthy = indexed == expected
    return {
        "available": True,
        "tested": True,
        "status": "healthy" if healthy else "stale",
        "expected_rows": len(expected),
        "indexed_rows": len(indexed),
        "matches_expected": healthy,
        "expected_digest": expected_digest,
        "indexed_digest": indexed_digest,
    }


def _content_digest(conn: sqlite3.Connection) -> str:
    digest = hashlib.sha256()
    for row in conn.execute(
        "SELECT owner_id,character_id,item_id,kind,payload,search_text,state,version,updated_at "
        "FROM items ORDER BY owner_id,character_id,item_id"
    ):
        digest.update(
            json.dumps(
                [md._encode_sql_value(v) for v in row],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        digest.update(b"\n")
    digest.update(b"--deletions--\n")
    for row in conn.execute(
        "SELECT owner_id,character_id,item_id,deleted_at,operation_id "
        "FROM deletions ORDER BY owner_id,character_id,item_id"
    ):
        digest.update(
            json.dumps(
                [md._encode_sql_value(v) for v in row],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        digest.update(b"\n")
    return digest.hexdigest()


def _data_counts(conn: sqlite3.Connection) -> dict[str, int]:
    active = int(
        conn.execute("SELECT COUNT(*) FROM items WHERE state='active'").fetchone()[0]
    )
    deleted = int(
        conn.execute("SELECT COUNT(*) FROM items WHERE state='deleted'").fetchone()[0]
    )
    deletion_rows = int(conn.execute("SELECT COUNT(*) FROM deletions").fetchone()[0])
    total = active + deleted
    return {
        "total_rows": total,
        "active_rows": active,
        "deleted_rows": deleted,
        "deletion_rows": deletion_rows,
    }


def _validate_data_consistency(conn: sqlite3.Connection) -> dict[str, int]:
    if conn.execute(
        "SELECT COUNT(*) FROM items WHERE state='deleted' "
        "AND (payload IS NOT NULL OR search_text IS NOT NULL)"
    ).fetchone()[0]:
        raise MaintenanceError("deleted item still has content")
    if conn.execute(
        "SELECT COUNT(*) FROM items WHERE state='active' "
        "AND (payload IS NULL OR search_text IS NULL)"
    ).fetchone()[0]:
        raise MaintenanceError("active item missing content")
    if conn.execute(
        "SELECT COUNT(*) FROM items i JOIN deletions d "
        "ON (i.owner_id,i.character_id,i.item_id)=(d.owner_id,d.character_id,d.item_id) "
        "WHERE i.state<>'deleted' OR i.payload IS NOT NULL OR i.search_text IS NOT NULL"
    ).fetchone()[0]:
        raise MaintenanceError("deleted item/deletion ledger mismatch")
    if conn.execute(
        "SELECT COUNT(*) FROM deletions d LEFT JOIN items i "
        "ON (i.owner_id,i.character_id,i.item_id)=(d.owner_id,d.character_id,d.item_id) "
        "WHERE i.item_id IS NULL"
    ).fetchone()[0]:
        raise MaintenanceError("deletion ledger references missing item")
    if conn.execute(
        "SELECT COUNT(*) FROM items i LEFT JOIN deletions d "
        "ON (i.owner_id,i.character_id,i.item_id)=(d.owner_id,d.character_id,d.item_id) "
        "WHERE i.state='deleted' AND d.item_id IS NULL"
    ).fetchone()[0]:
        raise MaintenanceError("deleted item lacks deletion ledger row")
    return _data_counts(conn)


def _checks(conn: sqlite3.Connection) -> dict[str, Any]:
    integrity, fk = cd.sqlite_health(conn)
    if integrity != ["ok"]:
        raise MaintenanceError("integrity_check failed")
    if fk:
        raise MaintenanceError("foreign_key_check failed")
    return {"integrity_check": "ok", "foreign_key_check": "ok"}


def create_synthetic_source(
    ws: lc.Workspace,
    *,
    item_count_per_scope: int,
    deleted_every: int = 0,
    with_fts: bool = False,
    free_bytes_hook: Callable[[], int] | None = None,
) -> dict[str, Any]:
    if (
        not cd.is_int(item_count_per_scope)
        or item_count_per_scope <= 0
        or not cd.is_int(deleted_every)
        or deleted_every < 0
    ):
        raise MaintenanceError("invalid synthetic source size")
    if os.path.lexists(ws.source_path):
        raise SafetyBoundaryError("synthetic source already exists")
    rows_total = item_count_per_scope * SCOPE_COUNT
    _check_space(
        ws,
        rows_total * 320 + 2 * 1024 * 1024,
        free_bytes_hook=free_bytes_hook,
    )
    conn = _connect_rw(ws.source_path)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("PRAGMA user_version=1")
        conn.executescript(MODEL_TABLES_SQL)
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany(
            "INSERT INTO maint_meta(key,value) VALUES(?,?)",
            (
                ("format", MODEL_FORMAT),
                ("workspace_id", ws.workspace_id),
                ("nonce", ws.nonce),
            ),
        )
        item_rows: list[tuple[Any, ...]] = []
        deletion_rows: list[tuple[Any, ...]] = []
        for scope_index, (owner, character) in enumerate(SCOPES):
            scope = (owner, character)
            for item_id in range(1, item_count_per_scope + 1):
                kind = _kind(item_id)
                updated = _updated_at(scope_index, item_id)
                if deleted_every and item_id % deleted_every == 0:
                    item_rows.append(
                        (owner, character, item_id, kind, None, None, "deleted", 2, updated)
                    )
                    deletion_rows.append(
                        (owner, character, item_id, updated, f"del-{scope_index}-{item_id}")
                    )
                else:
                    item_rows.append(
                        (
                            owner,
                            character,
                            item_id,
                            kind,
                            _payload(scope, item_id),
                            _search_text(scope_index, item_id, kind),
                            "active",
                            1,
                            updated,
                        )
                    )
        conn.executemany(
            "INSERT INTO items(owner_id,character_id,item_id,kind,payload,"
            "search_text,state,version,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            item_rows,
        )
        if deletion_rows:
            conn.executemany(
                "INSERT INTO deletions(owner_id,character_id,item_id,deleted_at,operation_id) "
                "VALUES(?,?,?,?,?)",
                deletion_rows,
            )
        if with_fts and _fts5_available():
            conn.execute(FTS_DDL)
            conn.execute(
                f"INSERT INTO {D09_FTS_TABLE}(owner_id,character_id,item_id,token_text) "
                "SELECT owner_id,character_id,item_id,search_text FROM items "
                "WHERE state='active'"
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
    cd.fsync_file(ws.source_path)
    return inspect_source(ws, with_fts=bool(with_fts and _fts5_available()))


def _validate_source_meta(conn: sqlite3.Connection, ws: lc.Workspace) -> None:
    meta = dict(conn.execute("SELECT key,value FROM maint_meta").fetchall())
    if (
        meta.get("format") != MODEL_FORMAT
        or meta.get("workspace_id") != ws.workspace_id
        or meta.get("nonce") != ws.nonce
    ):
        raise MaintenanceError("source authority meta mismatch")


def inspect_source(ws: lc.Workspace, *, with_fts: bool = False) -> dict[str, Any]:
    source = _guard_ws_file(ws, ws.source_path, "synthetic source")
    for suffix in cd.SIDECAR_SUFFIXES:
        if os.path.lexists(str(source) + suffix):
            raise MaintenanceError("synthetic source has unexpected sidecar")
    conn = _connect_ro(source)
    try:
        _validate_source_meta(conn, ws)
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        schema_fp = md._schema_fingerprint(conn)
        if version != 1:
            raise MaintenanceError("synthetic source schema/version mismatch")
        if with_fts:
            _validate_core_schema(conn)
            health = _detect_index_health(conn)
            if (
                health["required_btree"]["status"] != "present"
                or health["unrelated_btree"]["status"] != "present"
            ):
                raise MaintenanceError("synthetic source indexes mismatch")
            if _fts5_available() and health["fts5"]["status"] != "healthy":
                raise MaintenanceError("synthetic source FTS index unhealthy")
        elif schema_fp != _model_schema_fp():
            raise MaintenanceError("synthetic source schema/version mismatch")
        _checks(conn)
        counts = _validate_data_consistency(conn)
        digest = _content_digest(conn)
        fts = _fts_health(conn)
        return {
            "counts": counts,
            "content_digest": digest,
            "schema_fingerprint": schema_fp,
            "sqlite_user_version": version,
            "fts5": fts,
        }
    finally:
        conn.close()


def _online_backup(src_conn: sqlite3.Connection, dest_path: Path) -> None:
    if os.path.lexists(dest_path):
        raise SafetyBoundaryError("backup destination already exists")
    try:
        mode = cd.sqlite_online_backup(
            src_conn,
            dest_path,
            pages=-1,
            sleep_seconds=0.01,
            busy_timeout_seconds=5.0,
            normalize_journal_mode=True,
            chmod_mode=0o600,
            fsync=True,
        )
    except cd.SqliteBackupBusyError as exc:
        raise BackupError(
            "SQLite online backup remained busy; giving up without publishing"
        ) from exc
    if mode != "delete":
        raise BackupError("could not normalize backup journal mode")


def _online_backup_from_file(
    src_path: Path, dest_path: Path, *, immutable_src: bool = True
) -> None:
    src = _connect_ro(src_path)
    try:
        _online_backup(src, dest_path)
    finally:
        src.close()


def _percentile_ms(samples_ns: list[int], pct: float) -> float:
    if not samples_ns:
        raise BenchmarkError("no latency samples")
    ordered = sorted(samples_ns)
    rank = max(1, math.ceil(pct / 100.0 * len(ordered)))
    return ordered[rank - 1] / 1_000_000.0


def _latency_summary(samples_ns: list[int]) -> dict[str, Any]:
    return {
        "unit": "ms",
        "samples": len(samples_ns),
        "percentile_method": "nearest_rank",
        "p50_ms": round(_percentile_ms(samples_ns, 50), 6),
        "p95_ms": round(_percentile_ms(samples_ns, 95), 6),
        "p99_ms": round(_percentile_ms(samples_ns, 99), 6),
        "min_ms": round(min(samples_ns) / 1_000_000.0, 6),
        "max_ms": round(max(samples_ns) / 1_000_000.0, 6),
        "mean_ms": round(sum(samples_ns) / len(samples_ns) / 1_000_000.0, 6),
    }


def _peak_rss_info() -> dict[str, Any]:
    raw = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    system = platform.system()
    if system == "Darwin":
        raw_unit = "bytes"
        bytes_value = raw
        note = "macOS ru_maxrss is bytes"
    elif system == "Linux":
        raw_unit = "kib"
        bytes_value = raw * 1024
        note = "Linux ru_maxrss is KiB; converted to bytes"
    else:
        raw_unit = "platform_units"
        bytes_value = None
        note = f"unrecognized platform {system}; raw ru_maxrss retained"
    return {
        "raw_value": raw,
        "raw_unit": raw_unit,
        "bytes": bytes_value,
        "platform": system,
        "measurement": "resource.getrusage(RUSAGE_SELF).ru_maxrss",
        "note": note,
    }


def _choose_active_item(item_count: int, deleted_every: int, offset: int = 0) -> int:
    candidate = ((offset % item_count) + 1)
    if deleted_every:
        while candidate % deleted_every == 0:
            candidate = candidate % item_count + 1
    return candidate


def _run_benchmark_workspace(
    ws: lc.Workspace,
    *,
    rows_per_scope: int,
    read_queries: int,
    write_updates: int,
    scale_mode: str,
    free_bytes_hook: Callable[[], int] | None = None,
    _fault_mode: str | None = None,
) -> dict[str, Any]:
    if (
        not cd.is_int(read_queries)
        or read_queries < 4
        or not cd.is_int(write_updates)
        or write_updates < 2
    ):
        raise BenchmarkError("fixed benchmark requires >=4 reads and >=2 writes")
    rows_total = rows_per_scope * SCOPE_COUNT
    total_required = rows_total * 1024 + 16 * 1024 * 1024
    space = _check_space(ws, total_required, free_bytes_hook=free_bytes_hook)
    deleted_every = 11 if rows_total >= 100000 else 7
    create_synthetic_source(
        ws,
        item_count_per_scope=rows_per_scope,
        deleted_every=deleted_every,
        with_fts=False,
        free_bytes_hook=free_bytes_hook,
    )
    source_before = inspect_source(ws)
    db_path = ws.source_path
    writer = sqlite3.connect(
        str(db_path), isolation_level=None, check_same_thread=False, timeout=10
    )
    reader = sqlite3.connect(
        str(db_path), isolation_level=None, check_same_thread=False, timeout=10
    )
    backup_path = _guard_absent_target(
        ws, ws.work_root, ws.work_root / "benchmark-backup.sqlite3"
    )
    restore_path = _guard_absent_target(
        ws, ws.work_root, ws.work_root / "benchmark-restore.sqlite3"
    )
    try:
        writer.execute("PRAGMA journal_mode=WAL")
        if str(writer.execute("PRAGMA journal_mode").fetchone()[0]).lower() != "wal":
            raise BenchmarkError("WAL journal mode not enabled")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("PRAGMA synchronous=NORMAL")
        writer.execute("PRAGMA busy_timeout=5000")
        reader.execute("PRAGMA query_only=ON")
        reader.execute("PRAGMA wal_autocheckpoint=0")
        reader.execute("PRAGMA busy_timeout=5000")
        wal_path = Path(str(db_path) + "-wal")
        wal_before_workload = wal_path.stat().st_size if wal_path.exists() else 0

        fixed_read_queries = read_queries - 2  # two handshake reads are counted separately
        read_specs: list[dict[str, Any]] = []
        for sample_index in range(fixed_read_queries):
            scope = SCOPES[sample_index % SCOPE_COUNT]
            scope_index = _scope_index(scope)
            query_kind = sample_index % 4
            if query_kind == 0:
                item_id = _choose_active_item(rows_per_scope, deleted_every, sample_index)
                expected = reader.execute(
                    "SELECT owner_id,character_id,item_id,kind,state FROM items "
                    "WHERE owner_id=? AND character_id=? AND item_id=?",
                    (*scope, item_id),
                ).fetchone()
                if expected is None:
                    raise BenchmarkError("point baseline missing")
                read_specs.append(
                    {
                        "type": "point",
                        "scope": scope,
                        "item_id": item_id,
                        "expected": expected,
                    }
                )
            elif query_kind == 1:
                expected = int(
                    reader.execute(
                        "SELECT COUNT(*) FROM items WHERE owner_id=? AND character_id=? "
                        "AND state='active'",
                        scope,
                    ).fetchone()[0]
                )
                read_specs.append(
                    {"type": "active_count", "scope": scope, "expected": expected}
                )
            elif query_kind == 2:
                pattern = f"%scope{scope_index}%"
                expected = tuple(
                    row[0]
                    for row in reader.execute(
                        "SELECT item_id FROM items WHERE owner_id=? AND character_id=? "
                        "AND state='active' AND search_text LIKE ? "
                        "ORDER BY item_id LIMIT 40",
                        (*scope, pattern),
                    ).fetchall()
                )
                if not expected:
                    raise BenchmarkError("filtered search baseline unexpectedly empty")
                read_specs.append(
                    {
                        "type": "filtered_search",
                        "scope": scope,
                        "pattern": pattern,
                        "expected": expected,
                    }
                )
            else:
                start = _updated_at(scope_index, 1, 0) + 5_000
                end = start + rows_per_scope * 500
                expected = tuple(
                    reader.execute(
                        "SELECT COUNT(*), COALESCE(MAX(updated_at),0) FROM items "
                        "WHERE owner_id=? AND character_id=? AND state='active' "
                        "AND updated_at BETWEEN ? AND ?",
                        (*scope, start, end),
                    ).fetchone()
                )
                read_specs.append(
                    {
                        "type": "updated_range",
                        "scope": scope,
                        "start": start,
                        "end": end,
                        "expected": expected,
                    }
                )
        baseline_digest = _sha256_text(
            json.dumps(
                [[spec["type"], spec["expected"]] for spec in read_specs],
                ensure_ascii=False,
                separators=(",", ":"),
                default=lambda value: list(value)
                if isinstance(value, tuple)
                else str(value),
            )
        )

        write_plan: list[tuple[tuple[tuple[str, str], int], int, str]] = []
        expected_versions: dict[tuple[str, str, int], int] = {}
        for write_index in range(write_updates):
            scope = SCOPES[write_index % SCOPE_COUNT]
            item_id = _choose_active_item(rows_per_scope, deleted_every, write_index)
            increment = expected_versions.get((*scope, item_id), 0) + 1
            expected_versions[(*scope, item_id)] = increment
            payload = _payload(scope, item_id, 1000 + write_index)
            write_plan.append((((scope, item_id)), increment, payload))
        expected_final: dict[tuple[str, str, int], tuple[str, int]] = {}
        for key, increment in expected_versions.items():
            scope = key[:2]
            item_id = key[2]
            last_payload = next(
                payload
                for ((plan_scope, plan_item_id), plan_increment, payload) in reversed(write_plan)
                if (plan_scope, plan_item_id) == (scope, item_id)
                and plan_increment == increment
            )
            initial = int(
                reader.execute(
                    "SELECT version FROM items WHERE owner_id=? AND character_id=? "
                    "AND item_id=? AND state='active'",
                    (*scope, item_id),
                ).fetchone()[0]
            )
            expected_final[key] = (last_payload, initial + increment)
        (handshake_scope, handshake_item_id), _handshake_inc, handshake_payload = write_plan[0]
        handshake_key = (handshake_scope[0], handshake_scope[1], handshake_item_id)
        handshake_row = reader.execute(
            "SELECT version,payload,state FROM items WHERE owner_id=? AND character_id=? "
            "AND item_id=?",
            (*handshake_scope, handshake_item_id),
        ).fetchone()
        if handshake_row is None or handshake_row[2] != "active":
            raise BenchmarkError("handshake row missing")
        handshake_initial_version = int(handshake_row[0])
        handshake_initial_payload = handshake_row[1]
        handshake_new_version = handshake_initial_version + 1

        abort_event = threading.Event()
        tx_open_event = threading.Event()
        precommit_done_event = threading.Event()
        commit_done_event = threading.Event()
        barrier = threading.Barrier(2)
        origin_ns = time.perf_counter_ns()
        errors: list[str] = []
        timeline_ns: dict[str, int] = {}
        read_latencies_ns: list[int] = []
        write_tx_latencies_ns: list[int] = []
        thread_results: dict[str, dict[str, int]] = {}

        def wake_all() -> None:
            abort_event.set()
            tx_open_event.set()
            precommit_done_event.set()
            commit_done_event.set()

        def wait_event(event: threading.Event, name: str) -> None:
            if abort_event.is_set():
                raise BenchmarkError(f"benchmark aborted before {name}")
            if not event.wait(timeout=BENCHMARK_SYNC_TIMEOUT_SECONDS):
                raise BenchmarkError(f"synchronization timeout waiting for {name}")
            if abort_event.is_set():
                raise BenchmarkError(f"benchmark aborted after {name}")

        def writer_worker() -> None:
            try:
                barrier.wait(timeout=BENCHMARK_SYNC_TIMEOUT_SECONDS)
                if _fault_mode == "writer_fail_after_barrier":
                    raise BenchmarkError("simulated_writer_failure")
                writer_start_ns = time.perf_counter_ns()
                timeline_ns["writer_start"] = writer_start_ns
                scope, item_id = handshake_scope, handshake_item_id
                begin_ns = time.perf_counter_ns()
                writer.execute("BEGIN IMMEDIATE")
                update_t0 = time.perf_counter_ns()
                rowcount = writer.execute(
                    "UPDATE items SET payload=?, version=version+1 "
                    "WHERE owner_id=? AND character_id=? AND item_id=? AND state='active'",
                    (handshake_payload, scope[0], scope[1], item_id),
                ).rowcount
                update_t1 = time.perf_counter_ns()
                if rowcount != 1:
                    raise BenchmarkError("handshake write did not update exactly one row")
                timeline_ns["writer_first_update_end"] = update_t1
                tx_open_event.set()
                wait_start = time.perf_counter_ns()
                wait_event(precommit_done_event, "reader precommit read")
                wait_end = time.perf_counter_ns()
                writer_sync_wait_ns = wait_end - wait_start
                timeline_ns["writer_commit_start"] = time.perf_counter_ns()
                commit_t0 = time.perf_counter_ns()
                writer.execute("COMMIT")
                commit_t1 = time.perf_counter_ns()
                if writer.in_transaction:
                    raise BenchmarkError("handshake commit left transaction open")
                timeline_ns["writer_first_commit_end"] = commit_t1
                commit_done_event.set()
                handshake_open_to_commit_ns = commit_t1 - begin_ns
                handshake_update_ns = update_t1 - update_t0
                handshake_commit_ns = commit_t1 - commit_t0
                for index, ((scope, item_id), _increment, payload) in enumerate(
                    write_plan[1:], start=1
                ):
                    if abort_event.is_set():
                        raise BenchmarkError("benchmark aborted during writer workload")
                    t0 = time.perf_counter_ns()
                    writer.execute("BEGIN IMMEDIATE")
                    rowcount = writer.execute(
                        "UPDATE items SET payload=?, version=version+1 "
                        "WHERE owner_id=? AND character_id=? AND item_id=? AND state='active'",
                        (payload, scope[0], scope[1], item_id),
                    ).rowcount
                    if rowcount != 1:
                        raise BenchmarkError("benchmark write did not update exactly one row")
                    writer.execute("COMMIT")
                    t1 = time.perf_counter_ns()
                    write_tx_latencies_ns.append(t1 - t0)
                    timeline_ns["writer_last_commit_end"] = t1
                writer_end_ns = time.perf_counter_ns()
                writer_window_ns = writer_end_ns - writer_start_ns
                thread_results["writer"] = {
                    "start_ns": writer_start_ns,
                    "end_ns": writer_end_ns,
                    "window_ns": writer_window_ns,
                    "sync_wait_ns": writer_sync_wait_ns,
                    "active_ns": writer_window_ns - writer_sync_wait_ns,
                    "handshake_open_to_commit_ns": handshake_open_to_commit_ns,
                    "handshake_update_ns": handshake_update_ns,
                    "handshake_commit_ns": handshake_commit_ns,
                    "handshake_sync_wait_ns": writer_sync_wait_ns,
                }
            except BaseException as exc:  # noqa: BLE001
                errors.append(f"writer:{type(exc).__name__}:{exc}")
                wake_all()
            finally:
                try:
                    if writer.in_transaction:
                        writer.rollback()
                except sqlite3.Error:
                    pass

        def reader_worker() -> None:
            try:
                barrier.wait(timeout=BENCHMARK_SYNC_TIMEOUT_SECONDS)
                if _fault_mode == "reader_fail_after_barrier":
                    raise BenchmarkError("simulated_reader_failure")
                reader_start_ns = time.perf_counter_ns()
                timeline_ns["reader_start"] = reader_start_ns
                reader_sync_wait_ns = 0
                wait_start = time.perf_counter_ns()
                wait_event(tx_open_event, "writer transaction open")
                wait_end = time.perf_counter_ns()
                reader_sync_wait_ns += wait_end - wait_start
                timeline_ns["reader_precommit_wait_end"] = wait_end
                timeline_ns["reader_precommit_read_start"] = time.perf_counter_ns()
                t0 = time.perf_counter_ns()
                row = reader.execute(
                    "SELECT version,payload,state FROM items WHERE owner_id=? "
                    "AND character_id=? AND item_id=?",
                    (*handshake_scope, handshake_item_id),
                ).fetchone()
                t1 = time.perf_counter_ns()
                read_latencies_ns.append(t1 - t0)
                timeline_ns["reader_precommit_read_end"] = t1
                if row != (
                    handshake_initial_version,
                    handshake_initial_payload,
                    "active",
                ):
                    raise BenchmarkError(
                        "precommit cross-connection read did not observe old committed value"
                    )
                precommit_done_event.set()
                wait_start = time.perf_counter_ns()
                wait_event(commit_done_event, "writer first commit")
                wait_end = time.perf_counter_ns()
                reader_sync_wait_ns += wait_end - wait_start
                timeline_ns["reader_postcommit_wait_end"] = wait_end
                timeline_ns["reader_postcommit_read_start"] = time.perf_counter_ns()
                t0 = time.perf_counter_ns()
                row = reader.execute(
                    "SELECT version,payload,state FROM items WHERE owner_id=? "
                    "AND character_id=? AND item_id=?",
                    (*handshake_scope, handshake_item_id),
                ).fetchone()
                t1 = time.perf_counter_ns()
                read_latencies_ns.append(t1 - t0)
                timeline_ns["reader_postcommit_read_end"] = t1
                if row != (handshake_new_version, handshake_payload, "active"):
                    raise BenchmarkError(
                        "postcommit cross-connection read did not observe new committed value"
                    )
                for index, spec in enumerate(read_specs):
                    if abort_event.is_set():
                        raise BenchmarkError("benchmark aborted during reader workload")
                    t0 = time.perf_counter_ns()
                    scope = spec["scope"]
                    if spec["type"] == "point":
                        result: Any = reader.execute(
                            "SELECT owner_id,character_id,item_id,kind,state FROM items "
                            "WHERE owner_id=? AND character_id=? AND item_id=?",
                            (*scope, spec["item_id"]),
                        ).fetchone()
                    elif spec["type"] == "active_count":
                        result = int(
                            reader.execute(
                                "SELECT COUNT(*) FROM items WHERE owner_id=? "
                                "AND character_id=? AND state='active'",
                                scope,
                            ).fetchone()[0]
                        )
                    elif spec["type"] == "filtered_search":
                        result = tuple(
                            row[0]
                            for row in reader.execute(
                                "SELECT item_id FROM items WHERE owner_id=? "
                                "AND character_id=? AND state='active' "
                                "AND search_text LIKE ? ORDER BY item_id LIMIT 40",
                                (*scope, spec["pattern"]),
                            ).fetchall()
                        )
                    else:
                        result = tuple(
                            reader.execute(
                                "SELECT COUNT(*), COALESCE(MAX(updated_at),0) FROM items "
                                "WHERE owner_id=? AND character_id=? AND state='active' "
                                "AND updated_at BETWEEN ? AND ?",
                                (*scope, spec["start"], spec["end"]),
                            ).fetchone()
                        )
                    t1 = time.perf_counter_ns()
                    read_latencies_ns.append(t1 - t0)
                    if result != spec["expected"]:
                        raise BenchmarkError(
                            f"read result mismatch at sample {index} ({spec['type']})"
                        )
                    if index == len(read_specs) - 1:
                        timeline_ns["reader_last_read_end"] = t1
                reader_end_ns = time.perf_counter_ns()
                if "reader_last_read_end" not in timeline_ns:
                    timeline_ns["reader_last_read_end"] = timeline_ns[
                        "reader_postcommit_read_end"
                    ]
                thread_results["reader"] = {
                    "start_ns": reader_start_ns,
                    "end_ns": reader_end_ns,
                    "window_ns": reader_end_ns - reader_start_ns,
                    "sync_wait_ns": reader_sync_wait_ns,
                    "active_ns": (reader_end_ns - reader_start_ns) - reader_sync_wait_ns,
                }
            except BaseException as exc:  # noqa: BLE001
                errors.append(f"reader:{type(exc).__name__}:{exc}")
                wake_all()

        writer_thread = threading.Thread(target=writer_worker, daemon=True)
        reader_thread = threading.Thread(target=reader_worker, daemon=True)
        writer_thread.start()
        reader_thread.start()
        writer_thread.join(timeout=BENCHMARK_JOIN_TIMEOUT_SECONDS)
        reader_thread.join(timeout=BENCHMARK_JOIN_TIMEOUT_SECONDS)
        if writer_thread.is_alive() or reader_thread.is_alive():
            wake_all()
            raise BenchmarkError("concurrent benchmark thread join timeout")
        if errors:
            raise BenchmarkError("; ".join(errors))
        if len(read_latencies_ns) != read_queries:
            raise BenchmarkError("not all read samples completed")
        if len(write_tx_latencies_ns) != write_updates - 1:
            raise BenchmarkError("not all write transaction samples completed")
        required_timeline = (
            "writer_start",
            "writer_first_update_end",
            "reader_start",
            "reader_precommit_read_start",
            "reader_precommit_read_end",
            "writer_commit_start",
            "writer_first_commit_end",
            "reader_postcommit_read_start",
            "reader_postcommit_read_end",
            "reader_last_read_end",
            "writer_last_commit_end",
        )
        if any(key not in timeline_ns for key in required_timeline):
            raise BenchmarkError("incomplete handshake timeline")
        precommit_before_commit = (
            timeline_ns["reader_precommit_read_start"]
            >= timeline_ns["writer_first_update_end"]
            and timeline_ns["reader_precommit_read_end"]
            <= timeline_ns["writer_commit_start"]
        )
        commit_inside_reader_window = (
            timeline_ns["reader_start"]
            <= timeline_ns["writer_commit_start"]
            <= timeline_ns["writer_first_commit_end"]
            <= timeline_ns["reader_last_read_end"]
        )
        postcommit_after_commit = (
            timeline_ns["reader_postcommit_read_start"]
            >= timeline_ns["writer_first_commit_end"]
            and timeline_ns["reader_postcommit_read_end"]
            <= timeline_ns["reader_last_read_end"]
        )
        if not (
            precommit_before_commit
            and commit_inside_reader_window
            and postcommit_after_commit
        ):
            raise BenchmarkError("read/write handshake timeline invariant failed")

        for key, (expected_payload, expected_version) in expected_final.items():
            scope, item_id = key[:2], key[2]
            row = reader.execute(
                "SELECT payload,version,state FROM items WHERE owner_id=? "
                "AND character_id=? AND item_id=?",
                (*scope, item_id),
            ).fetchone()
            if row != (expected_payload, expected_version, "active"):
                raise BenchmarkError("final written state mismatch")
        counts_after_workload = _validate_data_consistency(reader)
        if counts_after_workload != source_before["counts"]:
            raise BenchmarkError("workload changed active/deleted row counts")

        wal_after_workload = wal_path.stat().st_size if wal_path.exists() else 0
        checkpoint_row = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        wal_after_checkpoint = wal_path.stat().st_size if wal_path.exists() else 0
        if wal_after_workload <= 0 or wal_after_checkpoint >= wal_after_workload:
            raise BenchmarkError("WAL growth/checkpoint invariant failed")

        backup_start = time.perf_counter_ns()
        _online_backup(writer, backup_path)
        backup_ms = (time.perf_counter_ns() - backup_start) / 1_000_000.0
        restore_start = time.perf_counter_ns()
        _online_backup_from_file(backup_path, restore_path)
        restore_ms = (time.perf_counter_ns() - restore_start) / 1_000_000.0
        backup_conn = _connect_ro(backup_path)
        restore_conn = _connect_ro(restore_path)
        try:
            source_digest = _content_digest(reader)
            backup_digest = _content_digest(backup_conn)
            restored_digest = _content_digest(restore_conn)
            if not (source_digest == backup_digest == restored_digest):
                raise BenchmarkError("backup/restore content digest mismatch")
            _checks(backup_conn)
            _checks(restore_conn)
            if _validate_data_consistency(backup_conn) != counts_after_workload:
                raise BenchmarkError("backup counts mismatch")
            if _validate_data_consistency(restore_conn) != counts_after_workload:
                raise BenchmarkError("restore counts mismatch")
            backup_size = backup_path.stat().st_size
            restore_size = restore_path.stat().st_size
        finally:
            backup_conn.close()
            restore_conn.close()

        reader_result = thread_results["reader"]
        writer_result = thread_results["writer"]
        timeline_relative_ns = {
            key: int(value - origin_ns) for key, value in timeline_ns.items()
        }
        reader_start = reader_result["start_ns"]
        writer_start = writer_result["start_ns"]
        timeline_relative_ns["reader_start"] = int(reader_start - origin_ns)
        timeline_relative_ns["writer_start"] = int(writer_start - origin_ns)
        q_latency = _latency_summary(read_latencies_ns)
        q_latency["measurement_scope"] = (
            "per query SQLite execute+fetch; result assertion and coordination waits excluded"
        )
        w_latency = _latency_summary(write_tx_latencies_ns)
        w_latency["measurement_scope"] = (
            "per steady-state BEGIN IMMEDIATE+UPDATE+COMMIT; handshake transaction and coordination waits excluded"
        )
        return {
            "platform": {
                "python_version": platform.python_version(),
                "python_implementation": platform.python_implementation(),
                "python_full": sys.version.split()[0],
                "sys_platform": sys.platform,
                "os": platform.system(),
                "machine": platform.machine(),
                "sqlite_version": sqlite3.sqlite_version,
            },
            "scale": {
                "mode": scale_mode,
                "rows_per_scope": rows_per_scope,
                "scope_count": SCOPE_COUNT,
                "total_rows": rows_total,
                "active_rows": counts_after_workload["active_rows"],
                "deleted_rows": counts_after_workload["deleted_rows"],
                "deletion_ledger_rows": counts_after_workload["deletion_rows"],
                "owners": len({scope[0] for scope in SCOPES}),
                "characters": len({scope[1] for scope in SCOPES}),
                "same_ids_across_scopes": True,
                "full_scale_min_100000_rows": rows_total >= 100000,
                "scale_note": (
                    "full benchmark command: fixed 120000-row workload"
                    if rows_total >= 100000
                    else "drill/smoke scale only; full benchmark command uses fixed 120000 rows"
                ),
            },
            "workload": {
                "fixed": True,
                "read_queries": read_queries,
                "fixed_read_queries": fixed_read_queries,
                "handshake_reads": 2,
                "write_updates": write_updates,
                "write_transaction_samples": len(write_tx_latencies_ns),
                "query_types": {
                    "handshake_precommit": 1,
                    "handshake_postcommit": 1,
                    "point": sum(1 for s in read_specs if s["type"] == "point"),
                    "active_count": sum(1 for s in read_specs if s["type"] == "active_count"),
                    "filtered_search": sum(1 for s in read_specs if s["type"] == "filtered_search"),
                    "updated_range": sum(1 for s in read_specs if s["type"] == "updated_range"),
                },
                "write_operation": "single-row UPDATE payload/version on active rows; state/scope/search_text/updated_at unchanged",
                "journal_mode": "WAL",
                "independent_connections": True,
                "no_artificial_sleep": True,
                "handshake_timeline_ns_relative_to_origin": timeline_relative_ns,
                "handshake_invariants": {
                    "precommit_old_value_verified": True,
                    "postcommit_new_value_verified": True,
                    "precommit_read_done_before_commit": True,
                    "first_commit_inside_reader_window": True,
                    "postcommit_read_done_after_commit": True,
                    "precommit_old_version": handshake_initial_version,
                    "postcommit_new_version": handshake_new_version,
                },
                "query_results_verified_against_baseline": True,
                "query_result_digest": baseline_digest,
                "final_written_rows_verified": len(expected_final),
            },
            "synchronization": {
                "method": "barrier_and_event_handshake_with_timeouts_no_sleep",
                "timeout_seconds": BENCHMARK_SYNC_TIMEOUT_SECONDS,
                "coordination_wait_definition": (
                    "explicit event waits for handshake; excluded from query_latency, "
                    "write_transaction_latency and active throughput windows"
                ),
                "reader_sync_wait_ms": round(reader_result["sync_wait_ns"] / 1_000_000.0, 6),
                "writer_sync_wait_ms": round(writer_result["sync_wait_ns"] / 1_000_000.0, 6),
                "reader_window_ms": round(reader_result["window_ns"] / 1_000_000.0, 6),
                "writer_window_ms": round(writer_result["window_ns"] / 1_000_000.0, 6),
                "reader_active_window_ms": round(reader_result["active_ns"] / 1_000_000.0, 6),
                "writer_active_window_ms": round(writer_result["active_ns"] / 1_000_000.0, 6),
                "handshake_writer_transaction": {
                    "open_to_commit_ms_includes_coordination": round(
                        writer_result["handshake_open_to_commit_ns"] / 1_000_000.0, 6
                    ),
                    "coordination_wait_ms": round(
                        writer_result["handshake_sync_wait_ns"] / 1_000_000.0, 6
                    ),
                    "update_sql_ms": round(
                        writer_result["handshake_update_ns"] / 1_000_000.0, 6
                    ),
                    "commit_sql_ms": round(
                        writer_result["handshake_commit_ns"] / 1_000_000.0, 6
                    ),
                    "excluded_from_write_transaction_latency": True,
                },
                "timeline_ms": {
                    key: round(value / 1_000_000.0, 6)
                    for key, value in timeline_relative_ns.items()
                },
            },
            "query_latency": q_latency,
            "write_transaction_latency": w_latency,
            "throughput": {
                "read_samples": read_queries,
                "write_updates": write_updates,
                "read_throughput_definition": "read_queries / reader active window excluding explicit synchronization waits",
                "write_throughput_definition": "write_updates / writer active window excluding explicit synchronization waits",
                "reader_elapsed_ms": round(reader_result["window_ns"] / 1_000_000.0, 6),
                "writer_elapsed_ms": round(writer_result["window_ns"] / 1_000_000.0, 6),
                "reader_active_ms": round(reader_result["active_ns"] / 1_000_000.0, 6),
                "writer_active_ms": round(writer_result["active_ns"] / 1_000_000.0, 6),
                "read_throughput_qps": round(
                    read_queries / (reader_result["active_ns"] / 1e9), 3
                ),
                "write_throughput_updates_per_sec": round(
                    write_updates / (writer_result["active_ns"] / 1e9), 3
                ),
            },
            "wal": {
                "unit": "bytes",
                "journal_mode": "WAL",
                "autocheckpoint": 0,
                "bytes_before_workload": wal_before_workload,
                "bytes_after_workload": wal_after_workload,
                "growth_bytes": wal_after_workload - wal_before_workload,
                "bytes_after_checkpoint": wal_after_checkpoint,
                "checkpoint_mode": "TRUNCATE",
                "checkpoint_busy": int(checkpoint_row[0]),
                "checkpoint_log_pages": int(checkpoint_row[1]),
                "checkpoint_checkpointed_pages": int(checkpoint_row[2]),
            },
            "backup_restore": {
                "backup_api": "sqlite3.Connection.backup",
                "restore_method": "independent SQLite online backup to new isolated file",
                "backup_ms": round(backup_ms, 6),
                "restore_ms": round(restore_ms, 6),
                "backup_size_bytes": backup_size,
                "restore_size_bytes": restore_size,
                "source_content_digest": source_digest,
                "backup_content_digest": backup_digest,
                "restored_content_digest": restored_digest,
                "content_digest_match": True,
                "backup_integrity_check": "ok",
                "restore_integrity_check": "ok",
                "foreign_key_check": "ok",
                "source_unchanged_content_digest": _content_digest(writer) == source_digest,
            },
            "process_peak_rss": _peak_rss_info(),
            "preflight_space": space,
            "notes": [
                "fixed_synthetic_workload_no_performance_thresholds",
                "timings_include_local_os_page_cache_warm_run",
                "rss_is_process_peak_as_reported_by_platform_rusage",
                "all_content_digests_verified_no_raw_records_in_report",
                "d09_small_scale_results_are_separate_from_d07_120000_row_benchmark",
            ],
            "synthetic_only": True,
            "test_only_model": True,
            "status": "ok",
        }
    except BaseException:
        try:
            if writer.in_transaction:
                writer.rollback()
        except sqlite3.Error:
            pass
        raise
    finally:
        reader.close()
        writer.close()


def run_benchmark(
    *,
    full_scale: bool = True,
    free_bytes_hook: Callable[[], int] | None = None,
    _fault_mode: str | None = None,
) -> dict[str, Any]:
    ws = lc.Workspace.create()
    try:
        if full_scale:
            return _run_benchmark_workspace(
                ws,
                rows_per_scope=FULL_BENCHMARK_ROWS_PER_SCOPE,
                read_queries=FULL_BENCHMARK_READS,
                write_updates=FULL_BENCHMARK_WRITES,
                scale_mode="full_fixed_120000_rows",
                free_bytes_hook=free_bytes_hook,
                _fault_mode=_fault_mode,
            )
        return _run_benchmark_workspace(
            ws,
            rows_per_scope=SMALL_BENCHMARK_ROWS_PER_SCOPE,
            read_queries=SMALL_BENCHMARK_READS,
            write_updates=SMALL_BENCHMARK_WRITES,
            scale_mode="drill_smoke_small",
            free_bytes_hook=free_bytes_hook,
            _fault_mode=_fault_mode,
        )
    finally:
        ws.cleanup()


# ---- D08: synthetic multi-generation backups, retention rotation, isolated restore ----

def _validate_seq(seq: Any) -> int:
    if not cd.is_int(seq) or seq < 1 or seq > 999:
        raise BackupError("backup sequence must be an integer in 1..999")
    return int(seq)


def backup_db_path(ws: lc.Workspace, seq: int) -> Path:
    return ws.export_root / f"backup-g{seq:03d}.sqlite3"


def backup_meta_path(ws: lc.Workspace, seq: int) -> Path:
    return ws.export_root / f"backup-g{seq:03d}.json"


def _pair_bytes(ws: lc.Workspace, seq: int) -> int:
    total = 0
    for path in (backup_db_path(ws, seq), backup_meta_path(ws, seq)):
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode) and not os.path.islink(path):
            total += int(st.st_size)
    return total


def _unlink_if_owned(path: Path, identity: tuple[int, int] | None) -> None:
    if identity is None or not os.path.lexists(path):
        return
    try:
        st = os.lstat(path)
        if (
            stat.S_ISREG(st.st_mode)
            and not stat.S_ISLNK(st.st_mode)
            and (st.st_dev, st.st_ino) == identity
        ):
            os.unlink(path)
    except OSError:
        pass


def _scan_exports(ws: lc.Workspace) -> dict[str, Any]:
    root = ws.export_root
    if os.path.islink(root) or not root.is_dir():
        raise SafetyBoundaryError("workspace exports directory is unsafe")
    result: dict[str, Any] = {
        "recognized": {},
        "staging": [],
        "unknown": [],
        "incomplete": [],
        "unsafe": [],
    }
    seq_entries: dict[int, dict[str, dict[str, Any]]] = {}
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        name = entry.name
        if name.startswith(STAGING_PREFIX):
            result["staging"].append(name)
            continue
        match = BACKUP_NAME_RE.match(name)
        if match is None:
            result["unknown"].append(name)
            continue
        seq = int(match.group(1))
        kind = match.group(2)
        canonical_db = f"backup-g{seq:03d}.sqlite3"
        canonical_meta = f"backup-g{seq:03d}.json"
        if seq < 1 or seq > 999 or name not in {canonical_db, canonical_meta}:
            result["unknown"].append(name)
            continue
        try:
            st = os.lstat(entry)
        except OSError:
            result["unknown"].append(name)
            continue
        if not stat.S_ISREG(st.st_mode) or os.path.islink(entry) or st.st_nlink != 1:
            result["unsafe"].append(
                {
                    "name": name,
                    "seq": seq,
                    "reason": "symlink_or_alias",
                    "bytes": int(st.st_size) if stat.S_ISREG(st.st_mode) else 0,
                }
            )
            continue
        seq_entries.setdefault(seq, {})[kind] = {
            "path": entry,
            "name": name,
            "bytes": int(st.st_size),
        }
    unsafe_seqs = {int(item["seq"]) for item in result["unsafe"]}
    for seq, files in sorted(seq_entries.items()):
        if seq in unsafe_seqs:
            for kind in sorted(files):
                info = files[kind]
                result["incomplete"].append(
                    {
                        "seq": seq,
                        "files": [info["name"]],
                        "bytes": info["bytes"],
                        "missing": None,
                        "reason": "unsafe_pair",
                    }
                )
            continue
        if set(files) == {"sqlite3", "json"}:
            result["recognized"][seq] = {
                kind: info["path"] for kind, info in files.items()
            }
        else:
            result["incomplete"].append(
                {
                    "seq": seq,
                    "files": sorted(info["name"] for info in files.values()),
                    "bytes": sum(info["bytes"] for info in files.values()),
                    "missing": sorted({"sqlite3", "json"} - set(files))[0],
                    "reason": "missing_pair",
                }
            )
    return result


def _inspect_backup_db(ws: lc.Workspace, path: Path, seq: int) -> dict[str, Any]:
    conn = _connect_ro(path)
    try:
        _validate_source_meta(conn, ws)
        backup_seq = conn.execute(
            "SELECT value FROM maint_meta WHERE key='backup_seq'"
        ).fetchone()
        if backup_seq is None or backup_seq[0] != str(seq):
            raise BackupVerificationError("backup sequence meta mismatch")
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        schema_fp = md._schema_fingerprint(conn)
        if version != 1 or schema_fp != _model_schema_fp():
            raise BackupVerificationError("backup schema/version mismatch")
        _checks(conn)
        counts = _validate_data_consistency(conn)
        digest = _content_digest(conn)
        return {
            "sqlite_user_version": version,
            "schema_fingerprint": schema_fp,
            "counts": counts,
            "content_digest": digest,
        }
    except MaintenanceError as exc:
        if isinstance(exc, BackupVerificationError):
            raise
        raise BackupVerificationError(str(exc)) from exc
    except sqlite3.Error as exc:
        raise BackupVerificationError(f"backup SQLite verification failed: {exc}") from exc
    finally:
        conn.close()


def _restore_probe(db_path: Path, facts: dict[str, Any]) -> None:
    src = _connect_ro(db_path)
    mem = sqlite3.connect(":memory:")
    try:
        src.backup(mem)
        integrity = [str(row[0]) for row in mem.execute("PRAGMA integrity_check").fetchall()]
        if integrity != ["ok"] or mem.execute("PRAGMA foreign_key_check").fetchall():
            raise BackupVerificationError("restore probe integrity/foreign key failed")
        counts = _validate_data_consistency(mem)
        if counts != facts["counts"] or _content_digest(mem) != facts["content_digest"]:
            raise BackupVerificationError("restore probe content mismatch")
    except MaintenanceError as exc:
        if isinstance(exc, BackupVerificationError):
            raise
        raise BackupVerificationError(str(exc)) from exc
    except sqlite3.Error as exc:
        raise BackupVerificationError(f"restore probe failed: {exc}") from exc
    finally:
        mem.close()
        src.close()


def verify_backup(ws: lc.Workspace, seq: int, *, probe_restore: bool = False) -> dict[str, Any]:
    seq = _validate_seq(seq)
    db_path = backup_db_path(ws, seq)
    meta_path = backup_meta_path(ws, seq)
    try:
        _guard_ws_file(ws, db_path, "backup database")
        _guard_ws_file(ws, meta_path, "backup metadata")
        if db_path.parent != ws.export_root or meta_path.parent != ws.export_root:
            raise BackupVerificationError("backup path escapes exports")
        for suffix in cd.SIDECAR_SUFFIXES:
            if os.path.lexists(str(db_path) + suffix):
                raise BackupVerificationError("backup has unexpected sidecar")
        try:
            meta = cd.strict_json_loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise BackupVerificationError(f"backup metadata unreadable: {exc}") from exc
        if not isinstance(meta, dict) or set(meta) != BACKUP_META_KEYS:
            raise BackupVerificationError("backup metadata fields invalid")
        if (
            meta.get("format") != BACKUP_FORMAT
            or not cd.is_int(meta.get("format_version"))
            or meta.get("format_version") != BACKUP_FORMAT_VERSION
            or meta.get("workspace_id") != ws.workspace_id
            or meta.get("nonce") != ws.nonce
            or not cd.is_int(meta.get("seq"))
            or meta.get("seq") != seq
            or meta.get("database_file") != db_path.name
            or not cd.is_int(meta.get("sqlite_user_version"))
            or meta.get("sqlite_user_version") != 1
            or meta.get("schema_fingerprint") != _model_schema_fp()
            or meta.get("integrity_check") != "ok"
            or meta.get("foreign_key_check") != "ok"
            or meta.get("restore_probe_ok") is not True
            or not isinstance(meta.get("created_at"), str)
            or not isinstance(meta.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", meta["sha256"])
            or not isinstance(meta.get("content_digest"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", meta["content_digest"])
            or not all(
                cd.is_int(meta.get(key)) and meta[key] >= 0
                for key in ("size_bytes", "active_rows", "deleted_rows", "deletion_rows")
            )
        ):
            raise BackupVerificationError("backup metadata identity/format mismatch")
        st = os.lstat(db_path)
        if st.st_size != meta["size_bytes"] or cd.sha256_file(db_path) != meta["sha256"]:
            raise BackupVerificationError("backup size/sha256 mismatch")
        facts = _inspect_backup_db(ws, db_path, seq)
        if (
            facts["content_digest"] != meta["content_digest"]
            or facts["counts"]["active_rows"] != meta["active_rows"]
            or facts["counts"]["deleted_rows"] != meta["deleted_rows"]
            or facts["counts"]["deletion_rows"] != meta["deletion_rows"]
        ):
            raise BackupVerificationError("backup content/count metadata mismatch")
        if probe_restore:
            _restore_probe(db_path, facts)
        return {
            "seq": seq,
            "database_file": db_path.name,
            "sha256": meta["sha256"],
            "size_bytes": meta["size_bytes"],
            "content_digest": meta["content_digest"],
            "active_rows": meta["active_rows"],
            "deleted_rows": meta["deleted_rows"],
            "deletion_rows": meta["deletion_rows"],
            "restore_probe_ok": True if probe_restore else meta["restore_probe_ok"],
            "probe_performed_now": probe_restore,
            "created_at": meta["created_at"],
        }
    except BackupVerificationError:
        raise
    except SafetyBoundaryError as exc:
        raise BackupVerificationError(str(exc)) from exc
    except (OSError, sqlite3.Error, MaintenanceError) as exc:
        raise BackupVerificationError(str(exc)) from exc


def create_backup(
    ws: lc.Workspace,
    seq: int,
    *,
    probe_restore: bool = True,
    fault_hook: Callable[[str, Path], None] | None = None,
    free_bytes_hook: Callable[[], int] | None = None,
) -> dict[str, Any]:
    seq = _validate_seq(seq)
    source = _guard_ws_file(ws, ws.source_path, "synthetic source")
    final_db = backup_db_path(ws, seq)
    final_meta = backup_meta_path(ws, seq)
    if os.path.lexists(final_db) or os.path.lexists(final_meta):
        raise BackupError("backup generation already exists")
    inspect_source(ws)
    _check_space(
        ws,
        source.stat().st_size * 3 + 2 * 1024 * 1024,
        free_bytes_hook=free_bytes_hook,
    )
    suffix = uuid.uuid4().hex
    staging_db = ws.export_root / f"{STAGING_PREFIX}backup-g{seq:03d}-{suffix}.sqlite3"
    staging_meta = ws.export_root / f"{STAGING_PREFIX}backup-g{seq:03d}-{suffix}.json"
    published_db = False
    published_meta = False
    db_identity: tuple[int, int] | None = None
    meta_identity: tuple[int, int] | None = None
    try:
        _guard_absent_target(ws, ws.export_root, staging_db)
        _guard_absent_target(ws, ws.export_root, staging_meta)
        _online_backup_from_file(source, staging_db)
        conn = _connect_rw(staging_db)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO maint_meta(key,value) VALUES('backup_seq',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(seq),),
            )
            conn.commit()
        finally:
            conn.close()
        cd.fsync_file(staging_db)
        if fault_hook is not None:
            fault_hook("after_copy", staging_db)
        facts = _inspect_backup_db(ws, staging_db, seq)
        probe_ok = False
        if probe_restore:
            _restore_probe(staging_db, facts)
            probe_ok = True
        meta = {
            "format": BACKUP_FORMAT,
            "format_version": BACKUP_FORMAT_VERSION,
            "workspace_id": ws.workspace_id,
            "nonce": ws.nonce,
            "seq": seq,
            "database_file": final_db.name,
            "sha256": cd.sha256_file(staging_db),
            "size_bytes": staging_db.stat().st_size,
            "sqlite_user_version": facts["sqlite_user_version"],
            "schema_fingerprint": facts["schema_fingerprint"],
            "integrity_check": "ok",
            "foreign_key_check": "ok",
            "content_digest": facts["content_digest"],
            "active_rows": facts["counts"]["active_rows"],
            "deleted_rows": facts["counts"]["deleted_rows"],
            "deletion_rows": facts["counts"]["deletion_rows"],
            "restore_probe_ok": probe_ok,
            "created_at": cd.utc_now(),
        }
        cd.write_bytes_exclusive(staging_meta, cd.json_bytes(meta))
        cd.fsync_file(staging_meta)
        if fault_hook is not None:
            fault_hook("after_verify", staging_db)
        _guard_absent_target(ws, ws.export_root, final_db)
        _guard_absent_target(ws, ws.export_root, final_meta)
        db_st = os.lstat(staging_db)
        db_identity = (db_st.st_dev, db_st.st_ino)
        cd.publish_hardlink_no_overwrite(staging_db, final_db)
        published_db = True
        try:
            meta_st = os.lstat(staging_meta)
            meta_identity = (meta_st.st_dev, meta_st.st_ino)
            cd.publish_hardlink_no_overwrite(staging_meta, final_meta)
            published_meta = True
        except BaseException:
            if published_db:
                _unlink_if_owned(final_db, db_identity)
            published_db = False
            raise
        for path in (staging_db, staging_meta):
            if os.path.lexists(path):
                os.unlink(path)
        cd.fsync_dir(ws.export_root)
        result = verify_backup(ws, seq, probe_restore=False)
        result["restore_probe_ok"] = probe_ok
        return result
    except BaseException as exc:
        if published_meta:
            _unlink_if_owned(final_meta, meta_identity)
        if published_db:
            _unlink_if_owned(final_db, db_identity)
        if isinstance(exc, MaintenanceError):
            raise
        if isinstance(exc, (OSError, sqlite3.Error)):
            raise BackupError(f"backup creation failed: {type(exc).__name__}") from exc
        raise
    finally:
        for path in (staging_db, staging_meta):
            if os.path.lexists(path):
                cd.remove_path(path)


def _evaluate_backups(
    ws: lc.Workspace,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    scan = _scan_exports(ws)
    usable: list[dict[str, Any]] = []
    corrupt: list[dict[str, Any]] = []
    for seq in sorted(scan["recognized"], reverse=True):
        try:
            facts = verify_backup(ws, seq, probe_restore=False)
        except BackupError as exc:
            corrupt.append({"seq": int(seq), "error_class": type(exc).__name__})
            continue
        usable.append(facts)
    usable.sort(key=lambda row: int(row["seq"]), reverse=True)
    return scan, usable, corrupt


ROTATION_INTENT_NAME = "rotation-intent.json"
ROTATION_INTENT_FORMAT = "u-aetheria.maintenance.rotation-intent-v1"
ROTATION_INTENT_VERSION = 1
ROTATION_INTENT_KEYS = {"format", "format_version", "workspace_id", "nonce", "pending"}


def _rotation_intent_path(ws: lc.Workspace) -> Path:
    return ws.work_root / ROTATION_INTENT_NAME


def _read_rotation_intent(ws: lc.Workspace) -> dict[str, Any]:
    path = _rotation_intent_path(ws)
    if not os.path.lexists(path):
        return {"present": False, "valid": True, "entries": [], "error": None}
    try:
        guarded = _guard_ws_file(ws, path, "rotation intent")
        raw = cd.strict_json_loads(guarded.read_text(encoding="utf-8"))
        if not isinstance(raw, dict) or set(raw) != ROTATION_INTENT_KEYS:
            raise ValueError("rotation intent keys invalid")
        if (
            raw.get("format") != ROTATION_INTENT_FORMAT
            or not cd.is_int(raw.get("format_version"))
            or raw.get("format_version") != ROTATION_INTENT_VERSION
            or raw.get("workspace_id") != ws.workspace_id
            or raw.get("nonce") != ws.nonce
            or not isinstance(raw.get("pending"), list)
        ):
            raise ValueError("rotation intent identity invalid")
        entries: list[dict[str, Any]] = []
        seen_seqs: set[int] = set()
        for entry in raw["pending"]:
            if not isinstance(entry, dict) or set(entry) != {"seq", "files"}:
                raise ValueError("rotation intent entry invalid")
            seq = entry.get("seq")
            if not cd.is_int(seq) or seq < 1 or seq > 999 or seq in seen_seqs:
                raise ValueError("rotation intent seq invalid")
            seen_seqs.add(seq)
            files = entry.get("files")
            expected_names = {
                f"backup-g{seq:03d}.sqlite3",
                f"backup-g{seq:03d}.json",
            }
            if not isinstance(files, dict) or set(files) != expected_names:
                raise ValueError("rotation intent files invalid")
            clean_files: dict[str, dict[str, Any]] = {}
            for name, expected in files.items():
                if (
                    not isinstance(expected, dict)
                    or set(expected) != {"sha256", "size_bytes"}
                    or not isinstance(expected.get("sha256"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", expected["sha256"])
                    or not cd.is_int(expected.get("size_bytes"))
                    or expected["size_bytes"] < 0
                ):
                    raise ValueError("rotation intent file metadata invalid")
                clean_files[name] = {
                    "sha256": expected["sha256"],
                    "size_bytes": int(expected["size_bytes"]),
                }
            entries.append({"seq": int(seq), "files": clean_files})
        return {"present": True, "valid": True, "entries": entries, "error": None}
    except (
        OSError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        ValueError,
        MaintenanceError,
    ) as exc:
        return {
            "present": True,
            "valid": False,
            "entries": [],
            "error": type(exc).__name__,
        }


def _write_rotation_intent(ws: lc.Workspace, seq: int) -> None:
    files: dict[str, dict[str, Any]] = {}
    for path in (backup_db_path(ws, seq), backup_meta_path(ws, seq)):
        guarded = _guard_ws_file(ws, path, "rotation backup")
        st = os.lstat(guarded)
        if not stat.S_ISREG(st.st_mode) or os.path.islink(guarded) or st.st_nlink != 1:
            raise RetentionError("refusing intent for symlink/aliased backup")
        files[guarded.name] = {
            "sha256": cd.sha256_file(guarded),
            "size_bytes": int(st.st_size),
        }
    payload = {
        "format": ROTATION_INTENT_FORMAT,
        "format_version": ROTATION_INTENT_VERSION,
        "workspace_id": ws.workspace_id,
        "nonce": ws.nonce,
        "pending": [{"seq": seq, "files": files}],
    }
    path = _rotation_intent_path(ws)
    temp = ws.work_root / f"{STAGING_PREFIX}intent-{uuid.uuid4().hex}.json"
    try:
        _guard_absent_target(ws, ws.work_root, temp)
        cd.write_bytes_exclusive(temp, cd.json_bytes(payload))
        cd.fsync_file(temp)
        if os.path.lexists(path):
            _guard_ws_file(ws, path, "rotation intent")
        os.replace(temp, path)
        cd.fsync_dir(ws.work_root)
    finally:
        if os.path.lexists(temp):
            cd.remove_path(temp)


def _clear_rotation_intent(ws: lc.Workspace) -> bool:
    path = _rotation_intent_path(ws)
    if not os.path.lexists(path):
        return False
    guarded = _guard_ws_file(ws, path, "rotation intent")
    st = os.lstat(guarded)
    if not stat.S_ISREG(st.st_mode) or os.path.islink(guarded) or st.st_nlink != 1:
        raise RetentionError("refusing to remove unsafe rotation intent")
    os.unlink(guarded)
    cd.fsync_dir(ws.work_root)
    return True


def _resolve_rotation_intent(
    ws: lc.Workspace, scan: dict[str, Any]
) -> dict[str, Any]:
    intent = _read_rotation_intent(ws)
    result: dict[str, Any] = {
        "present": intent["present"],
        "valid": intent["valid"],
        "approved": {},
        "stale_complete_seqs": [],
        "stale_empty_seqs": [],
        "error": intent["error"],
    }
    if not intent["present"]:
        return result
    if not intent["valid"]:
        return result
    for entry in intent["entries"]:
        seq = int(entry["seq"])
        existing: list[dict[str, Any]] = []
        bad = False
        for name, expected in sorted(entry["files"].items()):
            path = ws.export_root / name
            if not os.path.lexists(path):
                continue
            try:
                guarded = _guard_ws_file(ws, path, "rotation intent residue")
                st = os.lstat(guarded)
                if (
                    not stat.S_ISREG(st.st_mode)
                    or os.path.islink(guarded)
                    or st.st_nlink != 1
                    or st.st_size != expected["size_bytes"]
                    or cd.sha256_file(guarded) != expected["sha256"]
                    or guarded.parent != ws.export_root
                ):
                    bad = True
                    break
                existing.append(
                    {
                        "name": name,
                        "path": guarded,
                        "bytes": int(st.st_size),
                        "sha256": expected["sha256"],
                        "size_bytes": expected["size_bytes"],
                    }
                )
            except (OSError, MaintenanceError):
                bad = True
                break
        if bad:
            result["valid"] = False
            result["error"] = "rotation_intent_residue_mismatch"
            result["approved"] = {}
            return result
        if len(existing) == 2:
            result["stale_complete_seqs"].append(seq)
        elif len(existing) == 1:
            existing_entry = existing[0]
            if existing_entry["name"] not in {
                f"backup-g{seq:03d}.sqlite3",
                f"backup-g{seq:03d}.json",
            }:
                result["valid"] = False
                result["error"] = "rotation_intent_name_mismatch"
                result["approved"] = {}
                return result
            result["approved"][seq] = {
                "seq": seq,
                "files": existing,
                "bytes": existing_entry["bytes"],
                "approved_for_cleanup": True,
            }
        else:
            result["stale_empty_seqs"].append(seq)
    return result


def _cleanup_approved_residue(
    ws: lc.Workspace, entry: dict[str, Any]
) -> int:
    freed = 0
    for item in entry["files"]:
        path = item["path"]
        guarded = _guard_ws_file(ws, path, "approved rotation residue")
        if guarded.parent != ws.export_root:
            raise RetentionError("approved residue escapes exports")
        st = os.lstat(guarded)
        if (
            not stat.S_ISREG(st.st_mode)
            or os.path.islink(guarded)
            or st.st_nlink != 1
            or st.st_size != item["size_bytes"]
            or cd.sha256_file(guarded) != item["sha256"]
        ):
            raise RetentionError("approved residue changed; refusing cleanup")
        os.unlink(guarded)
        freed += int(st.st_size)
        cd.fsync_dir(ws.export_root)
    _clear_rotation_intent(ws)
    return freed


def preview_rotation(
    ws: lc.Workspace, *, max_keep: int = 2, max_bytes: int = 0
) -> dict[str, Any]:
    if not cd.is_int(max_keep) or max_keep < 2:
        raise RetentionError("max_keep must be an integer >= 2 (latest + fallback)")
    if not cd.is_int(max_bytes) or max_bytes < 0:
        raise RetentionError("max_bytes must be a non-negative integer")
    scan, usable, corrupt = _evaluate_backups(ws)
    if not usable:
        raise RetentionError("no usable synthetic backup to retain")
    intent = _resolve_rotation_intent(ws, scan)
    approved = intent["approved"] if intent["valid"] else {}
    incomplete_entries: list[dict[str, Any]] = []
    approved_cleanup_bytes = 0
    preserved_incomplete_bytes = 0
    for entry in scan["incomplete"]:
        seq = int(entry["seq"])
        approved_entry = approved.get(seq)
        names = sorted(entry["files"])
        approved_here = bool(
            approved_entry is not None
            and names == sorted(item["name"] for item in approved_entry["files"])
        )
        incomplete_entries.append(
            {
                "seq": seq,
                "files": names,
                "bytes": int(entry["bytes"]),
                "approved_for_cleanup": approved_here,
                "reason": entry.get("reason"),
            }
        )
        if approved_here:
            approved_cleanup_bytes += int(entry["bytes"])
        else:
            preserved_incomplete_bytes += int(entry["bytes"])
    if intent["valid"] and approved:
        complete_approved_seqs = {
            item["seq"]
            for item in incomplete_entries
            if item["approved_for_cleanup"]
        }
        if not set(approved) <= complete_approved_seqs:
            intent["valid"] = False
            intent["error"] = "approved_residue_not_in_incomplete_scan"
            approved = {}
            preserved_incomplete_bytes = 0
            approved_cleanup_bytes = 0
            incomplete_entries = []
            for entry in scan["incomplete"]:
                incomplete_entries.append(
                    {
                        "seq": int(entry["seq"]),
                        "files": sorted(entry["files"]),
                        "bytes": int(entry["bytes"]),
                        "approved_for_cleanup": False,
                        "reason": entry.get("reason"),
                    }
                )
                preserved_incomplete_bytes += int(entry["bytes"])
    keep = usable[: min(max_keep, len(usable))]
    keep_seqs = {int(row["seq"]) for row in keep}
    delete_rows = sorted(
        (row for row in usable if int(row["seq"]) not in keep_seqs),
        key=lambda row: int(row["seq"]),
    )
    corrupt_seqs = sorted({int(row["seq"]) for row in corrupt})
    kept_bytes = sum(_pair_bytes(ws, seq) for seq in keep_seqs)
    corrupt_bytes = sum(_pair_bytes(ws, seq) for seq in corrupt_seqs)
    unsafe_bytes = sum(int(item.get("bytes", 0)) for item in scan["unsafe"])
    required_bytes = (
        kept_bytes
        + corrupt_bytes
        + preserved_incomplete_bytes
        + unsafe_bytes
    )
    delete_pair_bytes = sum(_pair_bytes(ws, int(row["seq"])) for row in delete_rows)
    delete_bytes = delete_pair_bytes + approved_cleanup_bytes
    current_canonical_bytes = (
        sum(_pair_bytes(ws, seq) for seq in scan["recognized"])
        + sum(int(entry["bytes"]) for entry in scan["incomplete"])
        + unsafe_bytes
    )
    canonical_seqs = (
        set(scan["recognized"])
        | {int(entry["seq"]) for entry in scan["incomplete"]}
        | {int(entry["seq"]) for entry in scan["unsafe"]}
    )
    latest_canonical_seq = max(canonical_seqs) if canonical_seqs else None
    usable_seqs = {int(row["seq"]) for row in usable}
    blockers: list[str] = []
    if scan["unsafe"]:
        blockers.append("unsafe_alias_or_symlink")
    if not intent["valid"]:
        blockers.append("invalid_rotation_intent")
    if any(not item["approved_for_cleanup"] for item in incomplete_entries):
        blockers.append("unapproved_incomplete_generation")
    if latest_canonical_seq is None or latest_canonical_seq not in usable_seqs:
        blockers.append("latest_generation_incomplete_or_corrupt")
    within_budget = required_bytes <= max_bytes
    safety_reasons = sorted(set(blockers))
    if not within_budget:
        blockers = safety_reasons + ["budget_insufficient"]
    else:
        blockers = safety_reasons
    safety_ok = not safety_reasons
    latest_seq = int(usable[0]["seq"])
    fallback_seq = int(usable[1]["seq"]) if len(usable) >= 2 else None
    return {
        "max_keep": max_keep,
        "max_bytes": max_bytes,
        "newest_usable_seq": latest_seq,
        "fallback_usable_seq": fallback_seq,
        "kept_generations": sorted(keep_seqs, reverse=True),
        "delete_generations": sorted(int(row["seq"]) for row in delete_rows),
        "preserved_corrupt_generations": corrupt_seqs,
        "kept_bytes": kept_bytes,
        "preserved_corrupt_bytes": corrupt_bytes,
        "preserved_incomplete_bytes": preserved_incomplete_bytes,
        "preserved_unsafe_bytes": unsafe_bytes,
        "approved_cleanup_residue_bytes": approved_cleanup_bytes,
        "required_bytes": required_bytes,
        "current_recognized_bytes": current_canonical_bytes,
        "delete_bytes": delete_bytes,
        "budget_range_bytes": {
            "required_retained": required_bytes,
            "current_canonical": current_canonical_bytes,
            "planned_delete": delete_bytes,
            "approved_cleanup_residue": approved_cleanup_bytes,
        },
        "within_budget": within_budget,
        "safety_ok": safety_ok,
        "blocking_reasons": blockers,
        "safe_to_rotate": safety_ok and within_budget,
        "kept_includes_newest_and_fallback": (
            int(keep[0]["seq"]) == latest_seq
            and (fallback_seq is None or fallback_seq in keep_seqs)
        ),
        "incomplete_generations": incomplete_entries,
        "incomplete_bytes": sum(int(item["bytes"]) for item in incomplete_entries),
        "incomplete_entry_count": len(incomplete_entries),
        "rotation_intent": {
            "present": intent["present"],
            "valid": intent["valid"],
            "error": intent["error"],
            "stale_complete_seqs": intent["stale_complete_seqs"],
            "stale_empty_seqs": intent["stale_empty_seqs"],
            "approved_cleanup_seqs": sorted(approved),
        },
        "unknown_entry_count": len(scan["unknown"]),
        "staging_entry_count": len(scan["staging"]),
        "unsafe_entry_count": len(scan["unsafe"]),
    }


def _safe_remove_backup_pair(
    ws: lc.Workspace,
    seq: int,
    *,
    unlink_hook: Callable[[int, str], None] | None = None,
) -> None:
    paths = (backup_db_path(ws, seq), backup_meta_path(ws, seq))
    for path in paths:
        guarded = _guard_ws_file(ws, path, "rotation backup")
        if guarded.parent != ws.export_root:
            raise RetentionError("rotation path escapes exports")
        st = os.lstat(guarded)
        if not stat.S_ISREG(st.st_mode) or os.path.islink(guarded) or st.st_nlink != 1:
            raise RetentionError("refusing to delete symlink/aliased backup")
    _write_rotation_intent(ws, seq)
    for path in paths:
        guarded = _guard_ws_file(ws, path, "rotation backup")
        if guarded.parent != ws.export_root:
            raise RetentionError("rotation path escapes exports")
        st = os.lstat(guarded)
        if not stat.S_ISREG(st.st_mode) or os.path.islink(guarded) or st.st_nlink != 1:
            raise RetentionError("refusing to delete symlink/aliased backup")
        os.unlink(guarded)
        cd.fsync_dir(ws.export_root)
        if unlink_hook is not None:
            unlink_hook(seq, guarded.name)
    _clear_rotation_intent(ws)


def rotate_backups(
    ws: lc.Workspace,
    *,
    max_keep: int = 2,
    max_bytes: int,
    delete_hook: Callable[[int, int], None] | None = None,
    unlink_hook: Callable[[int, str], None] | None = None,
    free_bytes_hook: Callable[[], int] | None = None,
) -> dict[str, Any]:
    _check_space(ws, 256 * 1024, free_bytes_hook=free_bytes_hook)
    preview = preview_rotation(ws, max_keep=max_keep, max_bytes=max_bytes)
    if not preview["safe_to_rotate"]:
        reasons = preview["blocking_reasons"]
        if "unsafe_alias_or_symlink" in reasons:
            raise RetentionError("symlink/alias backup entries present; refusing rotation")
        if "invalid_rotation_intent" in reasons:
            raise RetentionError("rotation intent cannot be verified; refusing rotation")
        if "latest_generation_incomplete_or_corrupt" in reasons:
            raise BackupVerificationError(
                "latest recognized backup is incomplete or corrupt; refusing rotation"
            )
        if "unapproved_incomplete_generation" in reasons:
            raise RetentionError(
                "unapproved incomplete backup generation present; refusing rotation"
            )
        if "budget_insufficient" in reasons:
            raise RetentionBudgetError(
                f"required retained bytes {preview['required_bytes']} exceed max_bytes {max_bytes}"
            )
        raise RetentionError("rotation blocked by safety checks")
    if not preview["kept_includes_newest_and_fallback"]:
        raise RetentionError("retention plan does not retain newest and fallback")
    scan = _scan_exports(ws)
    intent = _resolve_rotation_intent(ws, scan)
    if not intent["valid"]:
        raise RetentionError("rotation intent cannot be verified; refusing rotation")
    cleaned_incomplete: list[int] = []
    cleaned_incomplete_bytes = 0
    stale_cleared = False
    for seq in sorted(intent["approved"]):
        cleaned_incomplete_bytes += _cleanup_approved_residue(
            ws, intent["approved"][seq]
        )
        cleaned_incomplete.append(seq)
    if intent["stale_complete_seqs"] or intent["stale_empty_seqs"]:
        stale_cleared = _clear_rotation_intent(ws)
    verified_newest = verify_backup(
        ws, preview["newest_usable_seq"], probe_restore=True
    )
    if not verified_newest["restore_probe_ok"]:
        raise BackupVerificationError("newest backup restore probe failed before rotation")
    usable_seqs = {
        int(row["seq"])
        for row in _evaluate_backups(ws)[1]
    }
    deleted: list[int] = []
    freed = cleaned_incomplete_bytes
    for seq in preview["delete_generations"]:
        if seq in preview["kept_generations"] or seq not in usable_seqs:
            raise RetentionError("refusing unsafe deletion plan")
        freed += _pair_bytes(ws, seq)
        _safe_remove_backup_pair(ws, seq, unlink_hook=unlink_hook)
        deleted.append(seq)
        if delete_hook is not None:
            delete_hook(seq, len(deleted))
    kept_after = [
        verify_backup(ws, seq, probe_restore=True)
        for seq in preview["kept_generations"]
    ]
    if len(kept_after) != len(preview["kept_generations"]):
        raise RetentionError("retained backup verification failed after rotation")
    return {
        "deleted_generations": deleted,
        "freed_bytes": freed,
        "cleaned_incomplete_generations": cleaned_incomplete,
        "cleaned_incomplete_bytes": cleaned_incomplete_bytes,
        "stale_intent_cleared": stale_cleared,
        "kept_generations": preview["kept_generations"],
        "retained_bytes": sum(_pair_bytes(ws, seq) for seq in preview["kept_generations"]),
        "budget_bytes": max_bytes,
        "within_budget": preview["required_bytes"] <= max_bytes,
        "newest_restore_probe_ok": True,
        "fallback_retained": preview["fallback_usable_seq"] in preview["kept_generations"]
        if preview["fallback_usable_seq"] is not None
        else True,
        "corrupt_generations_preserved": preview["preserved_corrupt_generations"],
        "preserved_incomplete_generations": [
            item["seq"]
            for item in preview["incomplete_generations"]
            if not item["approved_for_cleanup"]
        ],
        "unknown_entry_count": preview["unknown_entry_count"],
        "staging_entry_count": preview["staging_entry_count"],
        "unsafe_entry_count": preview["unsafe_entry_count"],
        "idempotent_no_deletion": not deleted and not cleaned_incomplete,
    }


def _append_active_items(
    conn: sqlite3.Connection, item_ids: list[int], *, revision: int
) -> None:
    started = False
    try:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
            started = True
        for scope_index, scope in enumerate(SCOPES):
            for item_id in item_ids:
                kind = _kind(item_id)
                conn.execute(
                    "INSERT INTO items(owner_id,character_id,item_id,kind,payload,"
                    "search_text,state,version,updated_at) VALUES(?,?,?,?,?,?, 'active',1,?)",
                    (
                        scope[0],
                        scope[1],
                        item_id,
                        kind,
                        _payload(scope, item_id, revision),
                        _search_text(scope_index, item_id, kind),
                        _updated_at(scope_index, item_id, revision),
                    ),
                )
        if started:
            conn.commit()
    except BaseException:
        if started and conn.in_transaction:
            conn.rollback()
        raise


def _delete_active_items(
    conn: sqlite3.Connection,
    targets: list[tuple[tuple[str, str], int]],
    *,
    operation_id: str,
    deleted_at: int,
) -> None:
    if not cd.is_int(deleted_at) or deleted_at < 0:
        raise MaintenanceError("invalid deletion timestamp")
    started = False
    try:
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
            started = True
        for scope, item_id in targets:
            if scope not in SCOPES:
                raise MaintenanceError("deletion target scope outside synthetic model")
            cursor = conn.execute(
                "UPDATE items SET state='deleted',payload=NULL,search_text=NULL,"
                "version=version+1,updated_at=? WHERE owner_id=? AND character_id=? "
                "AND item_id=? AND state='active'",
                (deleted_at, scope[0], scope[1], item_id),
            )
            if cursor.rowcount != 1:
                raise MaintenanceError("deletion target missing or already deleted")
            conn.execute(
                "INSERT INTO deletions(owner_id,character_id,item_id,deleted_at,operation_id) "
                "VALUES(?,?,?,?,?)",
                (scope[0], scope[1], item_id, deleted_at, operation_id),
            )
        if started:
            conn.commit()
    except BaseException:
        if started and conn.in_transaction:
            conn.rollback()
        raise


def initialize_d08_generations(ws: lc.Workspace) -> dict[str, Any]:
    """Create four sequential synthetic generations and verified backups."""
    create_synthetic_source(
        ws,
        item_count_per_scope=D08_BASE_ROWS_PER_SCOPE,
        deleted_every=0,
        with_fts=False,
    )
    create_backup(ws, 1)
    conn = _connect_rw(ws.source_path)
    try:
        _append_active_items(conn, [13, 14, 15, 16], revision=2)
    finally:
        conn.close()
    create_backup(ws, 2)
    conn = _connect_rw(ws.source_path)
    try:
        _delete_active_items(
            conn,
            [(SCOPES[0], 3), (SCOPES[1], 4)],
            operation_id="del-gen3",
            deleted_at=1_800_000_000_000,
        )
        _append_active_items(conn, [17, 18], revision=3)
    finally:
        conn.close()
    create_backup(ws, 3)
    conn = _connect_rw(ws.source_path)
    try:
        _append_active_items(conn, [19, 20, 21], revision=4)
    finally:
        conn.close()
    create_backup(ws, 4)
    return {
        "source": inspect_source(ws),
        "backups": [
            verify_backup(ws, seq, probe_restore=False) for seq in (1, 2, 3, 4)
        ],
    }


def advance_d08_generation5(ws: lc.Workspace) -> dict[str, Any]:
    """Advance current authority with gen5 deletions/appends; backups are created separately."""
    conn = _connect_rw(ws.source_path)
    try:
        _delete_active_items(
            conn,
            [(SCOPES[0], 5), (SCOPES[2], 6)],
            operation_id="del-gen5",
            deleted_at=1_800_000_005_000,
        )
        _append_active_items(conn, [22, 23, 24], revision=5)
    finally:
        conn.close()
    return inspect_source(ws)


def _current_deletions(conn: sqlite3.Connection) -> dict[tuple[str, str, int], tuple[int, str]]:
    return {
        (row[0], row[1], int(row[2])): (int(row[3]), row[4])
        for row in conn.execute(
            "SELECT owner_id,character_id,item_id,deleted_at,operation_id "
            "FROM deletions ORDER BY owner_id,character_id,item_id"
        )
    }


def _read_current_deletions(ws: lc.Workspace) -> dict[tuple[str, str, int], tuple[int, str]]:
    source = _guard_ws_file(ws, ws.source_path, "synthetic authority")
    conn = _connect_ro(source)
    try:
        return _current_deletions(conn)
    finally:
        conn.close()


def _expected_restored_state(
    backup_conn: sqlite3.Connection,
    current_deletions: dict[tuple[str, str, int], tuple[int, str]],
) -> dict[str, Any]:
    digest = hashlib.sha256()
    active = 0
    deleted = 0
    present_items: set[tuple[str, str, int]] = set()
    for row in backup_conn.execute(
        "SELECT owner_id,character_id,item_id,kind,payload,search_text,state,version,updated_at "
        "FROM items ORDER BY owner_id,character_id,item_id"
    ):
        owner, character, item_id = row[0], row[1], int(row[2])
        key = (owner, character, item_id)
        present_items.add(key)
        values = list(row)
        if key in current_deletions and row[6] == "active":
            deleted_at = current_deletions[key][0]
            values = [owner, character, item_id, row[3], None, None, "deleted", int(row[7]) + 1, deleted_at]
        if values[6] == "active":
            active += 1
        else:
            deleted += 1
        digest.update(
            json.dumps(
                [md._encode_sql_value(v) for v in values],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        digest.update(b"\n")
    digest.update(b"--deletions--\n")
    deletion_rows = 0
    for key in sorted(current_deletions):
        if key not in present_items:
            continue
        deleted_at, operation_id = current_deletions[key]
        deletion_rows += 1
        digest.update(
            json.dumps(
                [
                    md._encode_sql_value(value)
                    for value in (key[0], key[1], key[2], deleted_at, operation_id)
                ],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        digest.update(b"\n")
    return {
        "content_digest": digest.hexdigest(),
        "counts": {
            "total_rows": active + deleted,
            "active_rows": active,
            "deleted_rows": deleted,
            "deletion_rows": deletion_rows,
        },
        "present_item_count": len(present_items),
    }


def _validate_restored_db(
    ws: lc.Workspace,
    path: Path,
    selected_seq: int,
    current_deletions: dict[tuple[str, str, int], tuple[int, str]],
) -> dict[str, Any]:
    guarded = _guard_ws_file(ws, path, "restored database")
    conn = _connect_ro(guarded)
    backup_conn = None
    try:
        _validate_source_meta(conn, ws)
        backup_seq = conn.execute(
            "SELECT value FROM maint_meta WHERE key='backup_seq'"
        ).fetchone()
        if backup_seq is None or backup_seq[0] != str(selected_seq):
            raise RestoreError("restored generation seq marker mismatch")
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        schema_fp = md._schema_fingerprint(conn)
        if version != 1 or schema_fp != _model_schema_fp():
            raise RestoreError("restored schema/version mismatch")
        _checks(conn)
        counts = _validate_data_consistency(conn)
        if conn.execute(
            "SELECT COUNT(*) FROM items WHERE state='deleted' AND "
            "(payload IS NOT NULL OR search_text IS NOT NULL)"
        ).fetchone()[0]:
            raise RestoreError("deleted content present in restored copy")
        restored_deletions = _current_deletions(conn)
        if not set(restored_deletions) <= set(current_deletions):
            raise RestoreError("restored deletion ledger exceeds current authority")
        for key in current_deletions:
            row = conn.execute(
                "SELECT state,payload,search_text FROM items WHERE owner_id=? "
                "AND character_id=? AND item_id=?",
                key,
            ).fetchone()
            if row is not None and row != ("deleted", None, None):
                raise RestoreError("current deleted content still active in restored copy")
        backup_conn = _connect_ro(backup_db_path(ws, selected_seq))
        expected = _expected_restored_state(backup_conn, current_deletions)
    finally:
        if backup_conn is not None:
            backup_conn.close()
        conn.close()
    conn = _connect_ro(guarded)
    try:
        actual_digest = _content_digest(conn)
        actual_counts = _data_counts(conn)
        restored_deletions = _current_deletions(conn)
        expected_deleted_keys = set(current_deletions) & {
            (row[0], row[1], int(row[2]))
            for row in conn.execute("SELECT owner_id,character_id,item_id FROM items")
        }
        if actual_digest != expected["content_digest"] or actual_counts != expected["counts"]:
            raise RestoreError("restored content does not match selected generation plus current deletions")
        if set(restored_deletions) != expected_deleted_keys:
            raise RestoreError("restored deletion ledger mismatch")
        return {
            "sqlite_user_version": version,
            "schema_fingerprint": schema_fp,
            "integrity_check": "ok",
            "foreign_key_check": "ok",
            "restored_content_digest": actual_digest,
            "expected_content_digest": expected["content_digest"],
            "restored_counts": actual_counts,
            "selected_generation": selected_seq,
            "current_deletion_rows": len(current_deletions),
            "restored_deletion_rows": len(restored_deletions),
            "current_deletion_items_absent_in_selected_generation": len(
                set(current_deletions)
                - {
                    (row[0], row[1], int(row[2]))
                    for row in conn.execute("SELECT owner_id,character_id,item_id FROM items")
                }
            ),
            "deleted_content_absent": True,
        }
    finally:
        conn.close()


def restore_backup(
    ws: lc.Workspace,
    target_name: str,
    *,
    generation: int | None = None,
    fault_hook: Callable[[str, Path], None] | None = None,
    free_bytes_hook: Callable[[], int] | None = None,
) -> dict[str, Any]:
    if not isinstance(target_name, str) or not lc.SAFE_NAME_RE.fullmatch(target_name):
        raise SafetyBoundaryError("restore target name must be simple [a-z0-9-]")
    source = _guard_ws_file(ws, ws.source_path, "synthetic authority")
    source_sha_before = cd.sha256_file(source)
    inspect_source(ws)
    current_deletions = _read_current_deletions(ws)
    auth_conn = _connect_ro(source)
    try:
        counts_auth = _validate_data_consistency(auth_conn)
    finally:
        auth_conn.close()
    skipped: list[int] = []
    if generation is not None:
        selected = verify_backup(ws, generation, probe_restore=True)
    else:
        scan = _scan_exports(ws)
        selected = None
        for seq in sorted(scan["recognized"], reverse=True):
            try:
                facts = verify_backup(ws, seq, probe_restore=True)
            except BackupError:
                skipped.append(int(seq))
                continue
            selected = facts
            break
        if selected is None:
            raise RestoreError("no verified usable backup available for restore")
    selected_seq = int(selected["seq"])
    backup_db = backup_db_path(ws, selected_seq)
    backup_meta = backup_meta_path(ws, selected_seq)
    backup_sha_before = cd.sha256_file(backup_db)
    backup_meta_sha_before = cd.sha256_file(backup_meta)
    target = _guard_absent_target(
        ws, ws.import_root, ws.import_root / f"{target_name}.sqlite3"
    )
    _check_space(
        ws,
        backup_db.stat().st_size * 3 + 2 * 1024 * 1024,
        free_bytes_hook=free_bytes_hook,
    )
    staging = ws.import_root / f"{STAGING_PREFIX}restore-{uuid.uuid4().hex}.partial"
    published = False
    published_inode: int | None = None
    try:
        _guard_absent_target(ws, ws.import_root, staging)
        _online_backup_from_file(backup_db, staging)
        conn = _connect_rw(staging)
        try:
            conn.execute("BEGIN IMMEDIATE")
            backup_deletions = _current_deletions(conn)
            if not set(backup_deletions) <= set(current_deletions):
                raise RestoreError(
                    "selected backup deletion ledger is not covered by current authority"
                )
            applied = 0
            already_present = 0
            absent = 0
            for key, (deleted_at, operation_id) in sorted(current_deletions.items()):
                row = conn.execute(
                    "SELECT state FROM items WHERE owner_id=? AND character_id=? AND item_id=?",
                    key,
                ).fetchone()
                if row is None:
                    absent += 1
                    continue
                if key in backup_deletions:
                    already_present += 1
                    continue
                cursor = conn.execute(
                    "UPDATE items SET state='deleted',payload=NULL,search_text=NULL,"
                    "version=version+1,updated_at=? WHERE owner_id=? AND character_id=? "
                    "AND item_id=? AND state='active'",
                    (deleted_at, *key),
                )
                if cursor.rowcount != 1:
                    raise RestoreError("failed to apply current deletion overlay")
                conn.execute(
                    "INSERT INTO deletions(owner_id,character_id,item_id,deleted_at,operation_id) "
                    "VALUES(?,?,?,?,?)",
                    (*key, deleted_at, operation_id),
                )
                applied += 1
            _validate_data_consistency(conn)
            if conn.execute(
                "SELECT COUNT(*) FROM items WHERE state='deleted' AND "
                "(payload IS NOT NULL OR search_text IS NOT NULL)"
            ).fetchone()[0]:
                raise RestoreError("deleted content resurrection during overlay")
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()
        cd.fsync_file(staging)
        if fault_hook is not None:
            fault_hook("after_overlay", staging)
        validated = _validate_restored_db(ws, staging, selected_seq, current_deletions)
        if (
            cd.sha256_file(source) != source_sha_before
            or cd.sha256_file(backup_db) != backup_sha_before
            or cd.sha256_file(backup_meta) != backup_meta_sha_before
        ):
            raise RestoreError("source or selected backup changed during restore")
        _guard_absent_target(ws, ws.import_root, target)
        try:
            cd.publish_hardlink_no_overwrite(staging, target)
        except FileExistsError as exc:
            raise SafetyBoundaryError("restore target already exists") from exc
        published = True
        published_inode = os.lstat(target).st_ino
        os.unlink(staging)
        cd.fsync_dir(ws.import_root)
        post = _validate_restored_db(ws, target, selected_seq, current_deletions)
        if cd.sha256_file(source) != source_sha_before:
            raise RestoreError("source changed during restore publish")
        if (
            cd.sha256_file(backup_db) != backup_sha_before
            or cd.sha256_file(backup_meta) != backup_meta_sha_before
        ):
            raise RestoreError("selected backup changed during restore publish")
        return {
            "target_name": target.name,
            "target_sha256": cd.sha256_file(target),
            "selected_generation": selected_seq,
            "selected_fallback": bool(skipped),
            "skipped_corrupt_generations": skipped,
            "selected_backup_sha256": selected["sha256"],
            "selected_backup_content_digest": selected["content_digest"],
            "restored_content_digest": post["restored_content_digest"],
            "expected_content_digest": post["expected_content_digest"],
            "restored_counts": post["restored_counts"],
            "current_authority_counts": counts_auth,
            "current_deletion_rows": len(current_deletions),
            "applied_current_deletions": applied,
            "already_present_deletions": already_present,
            "deletions_for_items_absent_in_selected_generation": absent,
            "restored_deletion_rows": post["restored_deletion_rows"],
            "deleted_content_absent": post["deleted_content_absent"],
            "current_deletion_ledger_applied": True,
            "source_unchanged": True,
            "selected_backup_unchanged": True,
            "integrity_check": post["integrity_check"],
            "foreign_key_check": post["foreign_key_check"],
            "synthetic_current_deletion_authority_only": True,
            "production_note": "real restore requires D05 trusted current deletion/revocation authority verification",
        }
    except BaseException:
        if published and published_inode is not None and os.path.lexists(target):
            try:
                st = os.lstat(target)
                if stat.S_ISREG(st.st_mode) and not os.path.islink(target) and st.st_ino == published_inode:
                    os.unlink(target)
                    cd.fsync_dir(ws.import_root)
            except OSError:
                pass
        raise
    finally:
        if os.path.lexists(staging):
            cd.remove_path(staging)



# ---- D09: isolated-copy index maintenance (composite B-tree, ANALYZE, optional FTS5) ----

ITEM_COLUMNS = (
    "owner_id",
    "character_id",
    "item_id",
    "kind",
    "payload",
    "search_text",
    "state",
    "version",
    "updated_at",
)
DELETION_COLUMNS = (
    "owner_id",
    "character_id",
    "item_id",
    "deleted_at",
    "operation_id",
)
META_COLUMNS = ("key", "value")
REQUIRED_INDEX_COLUMNS = (
    "owner_id",
    "character_id",
    "state",
    "updated_at",
    "item_id",
)
UNRELATED_INDEX_COLUMNS = ("owner_id", "character_id", "kind")


def _table_columns(conn: sqlite3.Connection, table: str) -> tuple[str, ...]:
    return tuple(row[1] for row in conn.execute(f'PRAGMA table_info("{table}")'))


def _index_columns(conn: sqlite3.Connection, name: str) -> tuple[str, ...]:
    rows = sorted(
        conn.execute(f'PRAGMA index_info("{name}")').fetchall(),
        key=lambda row: row[0],
    )
    return tuple(row[2] for row in rows)


def _index_sql(conn: sqlite3.Connection, name: str) -> str | None:
    row = conn.execute(
        "SELECT sql FROM sqlite_schema WHERE type='index' AND name=?", (name,)
    ).fetchone()
    return None if row is None else row[0]


def _validate_core_schema(conn: sqlite3.Connection) -> None:
    required_tables = {
        "maint_meta": META_COLUMNS,
        "items": ITEM_COLUMNS,
        "deletions": DELETION_COLUMNS,
    }
    for table, columns in required_tables.items():
        exists = conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if exists is None or _table_columns(conn, table) != columns:
            raise MaintenanceError(f"synthetic model table/columns mismatch: {table}")


def _index_status(
    conn: sqlite3.Connection, name: str, expected_columns: tuple[str, ...]
) -> dict[str, Any]:
    sql = _index_sql(conn, name)
    present = sql is not None
    actual_columns = _index_columns(conn, name) if present else ()
    matches = present and actual_columns == expected_columns
    return {
        "name": name,
        "present": present,
        "columns_match": matches,
        "expected_columns": list(expected_columns),
        "actual_columns": list(actual_columns),
        "status": "present" if matches else ("missing" if not present else "mismatch"),
    }


def _detect_index_health(conn: sqlite3.Connection) -> dict[str, Any]:
    return {
        "required_btree": _index_status(
            conn, D09_REQUIRED_INDEX, REQUIRED_INDEX_COLUMNS
        ),
        "unrelated_btree": _index_status(
            conn, D09_UNRELATED_INDEX, UNRELATED_INDEX_COLUMNS
        ),
        "fts5": _fts_health(conn),
    }


def _explain_query(
    conn: sqlite3.Connection, sql: str, params: tuple[Any, ...]
) -> list[str]:
    rows = conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
    return [str(row[3]) for row in rows]


def _execute_index_query(
    conn: sqlite3.Connection, params: tuple[Any, ...]
) -> list[tuple[Any, ...]]:
    return [
        tuple(row)
        for row in conn.execute(INDEX_QUERY_SQL, params).fetchall()
    ]


def _measure_index_query_ns(
    conn: sqlite3.Connection,
    params: tuple[Any, ...],
    expected_rows: list[tuple[Any, ...]],
    samples: int,
) -> list[int]:
    latencies: list[int] = []
    for _ in range(samples):
        t0 = time.perf_counter_ns()
        rows = _execute_index_query(conn, params)
        t1 = time.perf_counter_ns()
        if rows != expected_rows:
            raise IndexMaintenanceError("index query results changed during timing")
        latencies.append(t1 - t0)
    return latencies


def _latency_summary_before_after(samples_ns: list[int]) -> dict[str, Any]:
    return {
        "unit": "ms",
        "samples": len(samples_ns),
        "percentile_method": "nearest_rank",
        "p50_ms": round(_percentile_ms(samples_ns, 50), 6),
        "p95_ms": round(_percentile_ms(samples_ns, 95), 6),
        "mean_ms": round(sum(samples_ns) / len(samples_ns) / 1_000_000.0, 6),
        "min_ms": round(min(samples_ns) / 1_000_000.0, 6),
        "max_ms": round(max(samples_ns) / 1_000_000.0, 6),
    }


def _validate_maintained_database(
    ws: lc.Workspace,
    path: Path,
    *,
    expected_content_digest: str,
    expected_counts: dict[str, int],
    query_params: tuple[Any, ...],
    expected_query_digest: str,
) -> dict[str, Any]:
    guarded = _guard_ws_file(ws, path, "maintained database")
    conn = _connect_ro(guarded)
    try:
        _validate_source_meta(conn, ws)
        if int(conn.execute("PRAGMA user_version").fetchone()[0]) != 1:
            raise IndexMaintenanceError("maintained database user_version mismatch")
        _validate_core_schema(conn)
        _checks(conn)
        counts = _validate_data_consistency(conn)
        if counts != expected_counts:
            raise IndexMaintenanceError("maintained database row counts changed")
        digest = _content_digest(conn)
        if digest != expected_content_digest:
            raise IndexMaintenanceError("maintained database logical content changed")
        health = _detect_index_health(conn)
        if health["required_btree"]["status"] != "present":
            raise IndexMaintenanceError("required composite B-tree index missing/mismatched")
        if health["unrelated_btree"]["status"] != "present":
            raise IndexMaintenanceError("unrelated B-tree index was not preserved")
        query_rows = _execute_index_query(conn, query_params)
        if _rows_digest(query_rows) != expected_query_digest:
            raise IndexMaintenanceError("maintained database query results changed")
        deleted_in_scope = {
            int(row[0])
            for row in conn.execute(
                "SELECT item_id FROM items WHERE owner_id=? AND character_id=? "
                "AND state='deleted' AND updated_at>=? AND updated_at<=?",
                (
                    query_params[0],
                    query_params[1],
                    query_params[2],
                    query_params[3],
                ),
            )
        }
        if any(int(row[0]) in deleted_in_scope for row in query_rows):
            raise IndexMaintenanceError("deleted item returned by index query")
        stats_rows = int(
            conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='sqlite_stat1'"
            ).fetchone()[0]
        )
        analyze_stat_rows = (
            int(conn.execute("SELECT COUNT(*) FROM sqlite_stat1").fetchone()[0])
            if stats_rows
            else 0
        )
        if analyze_stat_rows <= 0:
            raise IndexMaintenanceError("ANALYZE did not populate sqlite_stat1")
        fts_result: dict[str, Any]
        if _fts5_available():
            fts = _fts_health(conn)
            if fts["status"] != "healthy":
                raise IndexMaintenanceError(
                    f"FTS5 index not healthy after maintenance: {fts['status']}"
                )
            deleted_recall = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM {D09_FTS_TABLE} WHERE {D09_FTS_TABLE} MATCH ?",
                    (D09_DELETED_TOKEN,),
                ).fetchone()[0]
            )
            if deleted_recall != 0:
                raise IndexMaintenanceError("deleted token recalled by FTS5 after rebuild")
            active_counts = {
                str(scope_index): int(
                    conn.execute(
                        f"SELECT COUNT(*) FROM {D09_FTS_TABLE} "
                        f"WHERE {D09_FTS_TABLE} MATCH ?",
                        (f"scope{scope_index}",),
                    ).fetchone()[0]
                )
                for scope_index in range(SCOPE_COUNT)
            }
            expected_active_counts = {
                str(scope_index): int(
                    conn.execute(
                        "SELECT COUNT(*) FROM items WHERE owner_id=? AND character_id=? "
                        "AND state='active'",
                        scope,
                    ).fetchone()[0]
                )
                for scope_index, scope in enumerate(SCOPES)
            }
            if active_counts != expected_active_counts:
                raise IndexMaintenanceError("FTS5 active token counts mismatch")
            fts_result = {
                "available": True,
                "tested": True,
                "status": "healthy",
                "deleted_token_recall": deleted_recall,
                "active_scope_token_counts_verified": True,
                "indexed_rows": fts["indexed_rows"],
                "expected_rows": fts["expected_rows"],
            }
        else:
            fts_result = {
                "available": False,
                "tested": False,
                "status": "unavailable",
                "deleted_token_recall": None,
                "active_scope_token_counts_verified": None,
            }
        return {
            "integrity_check": "ok",
            "foreign_key_check": "ok",
            "counts": counts,
            "content_digest": digest,
            "query_digest": _rows_digest(query_rows),
            "required_index": health["required_btree"],
            "unrelated_index": health["unrelated_btree"],
            "analyze_stat_rows": analyze_stat_rows,
            "fts5": fts_result,
        }
    except MaintenanceError:
        raise
    except sqlite3.Error as exc:
        raise IndexMaintenanceError(f"maintained database verification failed: {exc}") from exc
    finally:
        conn.close()


def setup_d09_workspace(ws: lc.Workspace) -> dict[str, Any]:
    create_synthetic_source(
        ws,
        item_count_per_scope=D09_ROWS_PER_SCOPE,
        deleted_every=9,
        with_fts=True,
    )
    return {
        "source": inspect_source(ws, with_fts=True),
        "fts5_available": _fts5_available(),
    }


def maintain_indices(
    ws: lc.Workspace,
    target_name: str,
    *,
    simulate_missing_composite: bool = True,
    simulate_fts: str = "stale",
    query_samples: int = D09_QUERY_SAMPLES,
    fault_hook: Callable[[str, Path], None] | None = None,
    before_publish_hook: Callable[[Path], None] | None = None,
    free_bytes_hook: Callable[[], int] | None = None,
) -> dict[str, Any]:
    if not isinstance(target_name, str) or not lc.SAFE_NAME_RE.fullmatch(target_name):
        raise SafetyBoundaryError("maintenance target name must be simple [a-z0-9-]")
    if simulate_fts not in ("none", "stale", "missing"):
        raise IndexMaintenanceError("invalid simulated FTS state")
    if not cd.is_int(query_samples) or query_samples <= 0:
        raise IndexMaintenanceError("query_samples must be a positive integer")
    source = _guard_ws_file(ws, ws.source_path, "synthetic source")
    source_sha_before = cd.sha256_file(source)
    source_info = inspect_source(ws, with_fts=True)
    source_counts = source_info["counts"]
    source_content_digest = source_info["content_digest"]
    target = _guard_absent_target(
        ws, ws.import_root, ws.import_root / f"{target_name}.sqlite3"
    )
    _check_space(
        ws,
        source.stat().st_size * 3 + 2 * 1024 * 1024,
        free_bytes_hook=free_bytes_hook,
    )
    staging = ws.work_root / f"{STAGING_PREFIX}index-{uuid.uuid4().hex}.partial"
    published = False
    published_inode: int | None = None
    completed = False
    conn: sqlite3.Connection | None = None
    try:
        _guard_absent_target(ws, ws.work_root, staging)
        _online_backup_from_file(source, staging)
        conn = _connect_rw(staging)
        if simulate_missing_composite:
            conn.execute(f"DROP INDEX IF EXISTS {D09_REQUIRED_INDEX}")
            conn.commit()
        if _fts5_available() and simulate_fts != "none":
            if simulate_fts == "missing":
                conn.execute(f"DROP TABLE IF EXISTS {D09_FTS_TABLE}")
                conn.commit()
            elif _fts_table_exists(conn):
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    f"DELETE FROM {D09_FTS_TABLE} WHERE rowid = "
                    f"(SELECT MIN(rowid) FROM {D09_FTS_TABLE})"
                )
                deleted_row = conn.execute(
                    "SELECT owner_id,character_id,item_id FROM items "
                    "WHERE state='deleted' ORDER BY owner_id,character_id,item_id LIMIT 1"
                ).fetchone()
                if deleted_row is not None:
                    conn.execute(
                        f"INSERT INTO {D09_FTS_TABLE}(owner_id,character_id,item_id,token_text) "
                        "VALUES(?,?,?,?)",
                        (*deleted_row, D09_DELETED_TOKEN),
                    )
                conn.commit()
        detection_before = _detect_index_health(conn)
        unrelated_sql_before = _index_sql(conn, D09_UNRELATED_INDEX)
        unrelated_columns_before = _index_columns(conn, D09_UNRELATED_INDEX)
        query_params: tuple[Any, ...] = (
            D09_QUERY_SCOPE[0],
            D09_QUERY_SCOPE[1],
            D09_QUERY_START,
            D09_QUERY_END,
            INDEX_QUERY_LIMIT,
        )
        baseline_rows = _execute_index_query(conn, query_params)
        if not baseline_rows:
            raise IndexMaintenanceError("fixed index query returned no rows")
        query_digest = _rows_digest(baseline_rows)
        deleted_in_scope = {
            int(row[0])
            for row in conn.execute(
                "SELECT item_id FROM items WHERE owner_id=? AND character_id=? "
                "AND state='deleted' AND updated_at>=? AND updated_at<=?",
                (
                    query_params[0],
                    query_params[1],
                    query_params[2],
                    query_params[3],
                ),
            )
        }
        if any(int(row[0]) in deleted_in_scope for row in baseline_rows):
            raise IndexMaintenanceError("baseline query returned deleted row")
        plan_before = _explain_query(conn, INDEX_QUERY_SQL, query_params)
        before_latency_ns = _measure_index_query_ns(
            conn, query_params, baseline_rows, query_samples
        )
        logical_before = _content_digest(conn)
        counts_before = _validate_data_consistency(conn)
        fts_status_before = detection_before["fts5"]["status"]
        fts_deleted_recall_before = None
        if (
            _fts5_available()
            and detection_before["fts5"]["tested"]
            and detection_before["fts5"]["status"] != "unavailable"
            and _fts_table_exists(conn)
        ):
            try:
                fts_deleted_recall_before = int(
                    conn.execute(
                        f"SELECT COUNT(*) FROM {D09_FTS_TABLE} "
                        f"WHERE {D09_FTS_TABLE} MATCH ?",
                        (D09_DELETED_TOKEN,),
                    ).fetchone()[0]
                )
            except sqlite3.Error:
                fts_deleted_recall_before = None
        rebuilt_btree = False
        rebuilt_fts = False
        conn.execute("BEGIN IMMEDIATE")
        try:
            health = _detect_index_health(conn)
            if health["required_btree"]["status"] != "present":
                conn.execute(f"DROP INDEX IF EXISTS {D09_REQUIRED_INDEX}")
                conn.execute(REQUIRED_INDEX_SQL)
                rebuilt_btree = True
            if _fts5_available() and health["fts5"]["status"] != "healthy":
                _rebuild_fts(conn)
                rebuilt_fts = True
            if fault_hook is not None:
                fault_hook("after_rebuild_before_analyze", staging)
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
        conn.execute("ANALYZE")
        if fault_hook is not None:
            fault_hook("after_analyze_before_publish", staging)
        detection_after = _detect_index_health(conn)
        if detection_after["required_btree"]["status"] != "present":
            raise IndexMaintenanceError("required composite index rebuild did not converge")
        if detection_after["unrelated_btree"]["status"] != "present":
            raise IndexMaintenanceError("unrelated index missing after maintenance")
        if (
            _index_sql(conn, D09_UNRELATED_INDEX) != unrelated_sql_before
            or _index_columns(conn, D09_UNRELATED_INDEX) != unrelated_columns_before
        ):
            raise IndexMaintenanceError("unrelated index definition changed")
        plan_after = _explain_query(conn, INDEX_QUERY_SQL, query_params)
        after_rows = _execute_index_query(conn, query_params)
        if after_rows != baseline_rows:
            raise IndexMaintenanceError("query results changed after maintenance")
        after_latency_ns = _measure_index_query_ns(
            conn, query_params, baseline_rows, query_samples
        )
        logical_after = _content_digest(conn)
        counts_after = _validate_data_consistency(conn)
        if logical_after != logical_before or counts_after != counts_before:
            raise IndexMaintenanceError("index maintenance changed logical data")
        _checks(conn)
        conn.close()
        conn = None
        cd.fsync_file(staging)
        validated = _validate_maintained_database(
            ws,
            staging,
            expected_content_digest=source_content_digest,
            expected_counts=source_counts,
            query_params=query_params,
            expected_query_digest=query_digest,
        )
        if before_publish_hook is not None:
            before_publish_hook(staging)
        _guard_absent_target(ws, ws.import_root, target)
        try:
            cd.publish_hardlink_no_overwrite(staging, target)
        except FileExistsError as exc:
            raise SafetyBoundaryError("index maintenance target already exists") from exc
        published = True
        published_inode = os.lstat(target).st_ino
        os.unlink(staging)
        cd.fsync_dir(ws.import_root)
        post = _validate_maintained_database(
            ws,
            target,
            expected_content_digest=source_content_digest,
            expected_counts=source_counts,
            query_params=query_params,
            expected_query_digest=query_digest,
        )
        if cd.sha256_file(source) != source_sha_before:
            raise IndexMaintenanceError("source changed during index maintenance")
        source_check_conn = _connect_ro(source)
        try:
            source_index_after = _detect_index_health(source_check_conn)
            if source_index_after["required_btree"]["status"] != "present":
                raise IndexMaintenanceError("source index unexpectedly changed")
            if source_index_after["fts5"]["status"] not in ("healthy", "unavailable"):
                raise IndexMaintenanceError("source FTS unexpectedly changed")
        finally:
            source_check_conn.close()
        completed = True
        return {
            "target_name": target.name,
            "target_sha256": cd.sha256_file(target),
            "scale": {
                "mode": "d09_isolated_index_maintenance_small",
                "rows_per_scope": D09_ROWS_PER_SCOPE,
                "scope_count": SCOPE_COUNT,
                "total_rows": counts_after["total_rows"],
                "scale_note": (
                    "D09 uses a 1680-row synthetic model; "
                    "separate from D07 fixed 120000-row benchmark"
                ),
            },
            "source_unchanged": True,
            "source_content_digest": source_content_digest,
            "source_sha256": source_sha_before,
            "logical_data_digest_before": logical_before,
            "logical_data_digest_after": logical_after,
            "logical_data_unchanged": True,
            "counts": counts_after,
            "detection_before": detection_before,
            "detection_after": detection_after,
            "required_btree_rebuilt": rebuilt_btree,
            "unrelated_index_preserved": True,
            "unrelated_index": detection_after["unrelated_btree"],
            "explain_query_plan_before": plan_before,
            "explain_query_plan_after": plan_after,
            "query_plan_uses_required_index_after": any(
                D09_REQUIRED_INDEX in line for line in plan_after
            ),
            "query_plan_used_required_index_before": any(
                D09_REQUIRED_INDEX in line for line in plan_before
            ),
            "query_results_identical": True,
            "query_result_digest": query_digest,
            "query_deleted_rows_returned": 0,
            "deleted_filter_verified": True,
            "query_latency_before": _latency_summary_before_after(before_latency_ns),
            "query_latency_after": _latency_summary_before_after(after_latency_ns),
            "analyze_executed": True,
            "analyze_stat_rows": validated["analyze_stat_rows"],
            "fts5_available": _fts5_available(),
            "fts5_tested": _fts5_available(),
            "fts_status_before": fts_status_before,
            "fts_status_after": detection_after["fts5"]["status"],
            "fts_rebuilt": rebuilt_fts,
            "fts_deleted_token_recall_before": fts_deleted_recall_before,
            "fts_deleted_token_recall_after": validated["fts5"]["deleted_token_recall"],
            "fts_deleted_recall_verified": (
                validated["fts5"]["deleted_token_recall"] == 0
                if _fts5_available()
                else None
            ),
            "fts_active_scope_token_counts_verified": validated["fts5"][
                "active_scope_token_counts_verified"
            ],
            "fts5_skipped_reason": (
                None if _fts5_available() else "sqlite build lacks fts5"
            ),
            "integrity_check": "ok",
            "foreign_key_check": "ok",
            "simulation": {
                "missing_composite": bool(simulate_missing_composite),
                "fts": simulate_fts if _fts5_available() else "unavailable_skipped",
            },
            "report_policy": "no_raw_records_only_counts_digests_plans_and_latencies",
            "synthetic_only": True,
            "test_only_model": True,
        }
    except MaintenanceError:
        raise
    except sqlite3.Error as exc:
        raise IndexMaintenanceError(f"index maintenance failed: {exc}") from exc
    finally:
        if conn is not None:
            try:
                if conn.in_transaction:
                    conn.rollback()
            except sqlite3.Error:
                pass
            conn.close()
        if os.path.lexists(staging):
            cd.remove_path(staging)
        if published and not completed and published_inode is not None and os.path.lexists(target):
            try:
                st = os.lstat(target)
                if (
                    stat.S_ISREG(st.st_mode)
                    and not os.path.islink(target)
                    and st.st_ino == published_inode
                ):
                    os.unlink(target)
                    cd.fsync_dir(ws.import_root)
            except OSError:
                pass


# ---- drill scenarios, CLI, tests ----

def _drill_d07() -> dict[str, Any]:
    report = run_benchmark(full_scale=False)
    handshake = report["workload"]["handshake_invariants"]
    return {
        **report,
        "scenario_checks": {
            "fixed_workload": True,
            "no_artificial_sleep": report["workload"]["no_artificial_sleep"],
            "concurrent_read_write_overlap": all(
                (
                    handshake["precommit_read_done_before_commit"],
                    handshake["first_commit_inside_reader_window"],
                    handshake["postcommit_read_done_after_commit"],
                )
            ),
            "query_results_verified": report["workload"][
                "query_results_verified_against_baseline"
            ],
            "wal_checkpoint_shrunk": report["wal"]["bytes_after_checkpoint"]
            < report["wal"]["bytes_after_workload"],
            "backup_restore_digest_match": report["backup_restore"][
                "content_digest_match"
            ],
            "full_command_scale_rows": FULL_BENCHMARK_ROW_COUNT,
            "full_command_min_100000": FULL_BENCHMARK_ROW_COUNT >= 100000,
        },
    }


def _drill_d08() -> dict[str, Any]:
    ws = lc.Workspace.create()
    try:
        generations = initialize_d08_generations(ws)
        advance_d08_generation5(ws)
        new_backup = create_backup(ws, 5, probe_restore=True)
        source_sha = cd.sha256_file(ws.source_path)
        unknown = ws.export_root / "unknown-note.txt"
        unknown.write_bytes(b"keep-unknown")
        staging_marker = ws.export_root / (STAGING_PREFIX + "active-rotation-marker.partial")
        staging_marker.write_bytes(b"keep-staging")
        preview = preview_rotation(ws, max_keep=2, max_bytes=10**9)
        budget_refused = False
        try:
            rotate_backups(ws, max_keep=2, max_bytes=max(0, preview["required_bytes"] - 1))
        except RetentionBudgetError:
            budget_refused = True
        else:
            raise MaintenanceError("budget refusal did not trigger")
        rotation = rotate_backups(
            ws, max_keep=2, max_bytes=preview["required_bytes"]
        )
        if not unknown.is_file() or not staging_marker.is_file():
            raise RetentionError("rotation touched unknown/staging entries")
        idempotent = rotate_backups(
            ws, max_keep=2, max_bytes=preview["required_bytes"]
        )
        if idempotent["deleted_generations"]:
            raise RetentionError("second rotation was not idempotent")
        corrupt_path = backup_db_path(ws, 5)
        raw = bytearray(corrupt_path.read_bytes())
        raw[len(raw) // 2] ^= 0xFF
        corrupt_path.write_bytes(bytes(raw))
        tamper_detected = False
        try:
            verify_backup(ws, 5, probe_restore=True)
        except BackupVerificationError:
            tamper_detected = True
        else:
            raise MaintenanceError("corrupted latest backup was not detected")
        restore = restore_backup(ws, "fallback-restore")
        if restore["selected_generation"] != 4 or not restore["selected_fallback"]:
            raise RestoreError("restore did not fall back to generation 4")
        source_unchanged = cd.sha256_file(ws.source_path) == source_sha
        if not source_unchanged:
            raise RestoreError("source changed during D08 drill")
        return {
            "generations": [
                {
                    "seq": row["seq"],
                    "sha256": row["sha256"],
                    "content_digest": row["content_digest"],
                    "active_rows": row["active_rows"],
                    "deleted_rows": row["deleted_rows"],
                    "deletion_rows": row["deletion_rows"],
                }
                for row in generations["backups"] + [new_backup]
            ],
            "preview": preview,
            "budget_insufficient_refused": budget_refused,
            "rotation": rotation,
            "rotation_idempotent": True,
            "unknown_and_staging_preserved": True,
            "latest_tamper_detected": tamper_detected,
            "restore": restore,
            "source_unchanged": source_unchanged,
            "synthetic_only": True,
            "test_only_model": True,
            "limits": [
                "retention_parameters_are_test_only",
                "current_deletion_authority_is_synthetic",
                "real_restore_requires_D05_authority_verification",
            ],
        }
    finally:
        ws.cleanup()


def _drill_d09() -> dict[str, Any]:
    ws = lc.Workspace.create()
    try:
        setup = setup_d09_workspace(ws)
        result = maintain_indices(
            ws,
            "maintained",
            simulate_missing_composite=True,
            simulate_fts="stale",
            query_samples=D09_QUERY_SAMPLES,
        )
        failure_detected = False
        retry_ok = False
        def fail_hook(stage: str, path: Path) -> None:
            if stage == "after_rebuild_before_analyze":
                raise IndexMaintenanceError("simulated index maintenance failure")
        try:
            maintain_indices(
                ws,
                "failed-maintenance",
                simulate_missing_composite=True,
                simulate_fts="stale",
                query_samples=3,
                fault_hook=fail_hook,
            )
        except IndexMaintenanceError:
            failure_detected = True
        if os.path.lexists(ws.import_root / "failed-maintenance.sqlite3"):
            raise IndexMaintenanceError("failed maintenance published a target")
        if any(
            entry.name.startswith(STAGING_PREFIX)
            for entry in ws.work_root.iterdir()
            if entry.name.startswith(STAGING_PREFIX)
        ):
            raise IndexMaintenanceError("failed maintenance left staging residue")
        retry = maintain_indices(
            ws,
            "retry-maintained",
            simulate_missing_composite=True,
            simulate_fts="stale",
            query_samples=3,
        )
        retry_ok = retry["source_unchanged"] and retry["query_plan_uses_required_index_after"]
        return {
            "scale": {
                "mode": "d09_isolated_index_maintenance_small",
                "rows_per_scope": D09_ROWS_PER_SCOPE,
                "scope_count": SCOPE_COUNT,
                "total_rows": setup["source"]["counts"]["total_rows"],
                "scale_note": (
                    "D09 uses a 1680-row synthetic model; "
                    "separate from D07 fixed 120000-row benchmark"
                ),
            },
            "setup": {
                "rows_per_scope": D09_ROWS_PER_SCOPE,
                "total_rows": setup["source"]["counts"]["total_rows"],
                "active_rows": setup["source"]["counts"]["active_rows"],
                "deleted_rows": setup["source"]["counts"]["deleted_rows"],
                "fts5_available": setup["fts5_available"],
                "scale": {
                    "mode": "d09_isolated_index_maintenance_small",
                    "total_rows": setup["source"]["counts"]["total_rows"],
                    "scale_note": (
                        "D09 uses a 1680-row synthetic model; "
                        "separate from D07 fixed 120000-row benchmark"
                    ),
                },
            },
            "maintenance": result,
            "failure_rejected": failure_detected,
            "retry_succeeded": retry_ok,
            "synthetic_only": True,
            "test_only_model": True,
            "limits": [
                "isolated_copy_only_not_production_indexes",
                "fts5_tested_only_when_available",
            ],
        }
    finally:
        ws.cleanup()


def run_maintenance_drill() -> dict[str, Any]:
    scenarios: tuple[tuple[str, Callable[[], dict[str, Any]]], ...] = (
        ("d07_benchmark", _drill_d07),
        ("d08_backup_rotation", _drill_d08),
        ("d09_index_maintenance", _drill_d09),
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
        except Exception as exc:  # noqa: BLE001
            report["status"] = "failed"
            report["scenarios"][name] = {
                "passed": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
        else:
            report["scenarios"][name] = {"passed": True, **detail}
    cd.prune_runtime_root(lc.RUNTIME_DIR)
    return report


def run_full_benchmark() -> dict[str, Any]:
    result = run_benchmark(full_scale=True)
    cd.prune_runtime_root(lc.RUNTIME_DIR)
    return {
        "format": BENCHMARK_FORMAT,
        "status": "ok",
        "synthetic_only": True,
        "test_only_model": True,
        "metrics": result,
    }


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_maintenance_drill.py",
        prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "D07/D08/D09 合成维护演练：大规模 WAL 基准、多代备份轮转、隔离副本索引维护。"
            "只操作工具生成的临时合成工作区，无外部路径参数。"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D07/D08/D09 JSON 演练（快速小规模）")
    test_parser = subparsers.add_parser("test", help="运行 D07/D08/D09 专项单元测试")
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON（默认输出不变）"
    )
    subparsers.add_parser(
        "benchmark", help="运行固定 120000 行完整规模基准并输出 JSON"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "drill":
            report = run_maintenance_drill()
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if report["status"] == "ok" else 1
        if args.command == "benchmark":
            report = run_full_benchmark()
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if report["status"] == "ok" else 1
        if args.command == "test":
            if getattr(args, "json", False):
                return cd.run_unittest_cli(
                    HERE,
                    "test_maintenance_drill.py",
                    prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                    json_output=True,
                )
            return run_unit_tests()
    finally:
        cd.prune_runtime_root(lc.RUNTIME_DIR)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
