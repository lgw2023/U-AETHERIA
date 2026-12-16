#!/usr/bin/env python3
"""D16 自建自持 WAL 连接的隔离一致快照诊断。

复用 D07 合成模型、D15 只读诊断与 D10 公共构件。快照读取仅使用 SQLite 只读连接
固定读事务，通过 SQLite backup API 从固定视图复制到本工具工作区内的单一副本；
不复制主文件拼 sidecar，不执行 checkpoint，不手改源 sidecar。源库由测试/演练
自建并保持写入连接，所有路径均来自工具工作区，CLI 不接收外部路径。
"""
from __future__ import annotations

import argparse
import copy
import dataclasses
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import maintenance_drill as mt  # noqa: E402
import health_drill as h  # noqa: E402

REPORT_FORMAT = "u-aetheria.wal-snapshot-drill-report-v1"
REPORT_VERSION = 1
SNAPSHOT_REPORT_FORMAT = "u-aetheria.wal-snapshot-report-v1"
SNAPSHOT_REPORT_VERSION = 1
SNAPSHOT_REPORT_KIND = "wal_isolated_snapshot"
EXPECTED_SCHEMA_VERSION = 1
EXPECTED_TABLES = h.EXPECTED_TABLES
WAL_SOURCE_FORMAT = mt.MODEL_FORMAT
SNAPSHOT_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
SNAPSHOT_STAGING_PREFIX = ".staging-d16-"
REPORT_STAGING_PREFIX = ".staging-d16-report-"
SQLITE_TIMEOUT_SECONDS = 0.25
BACKUP_TIMEOUT_SECONDS = 0.25
DEFAULT_ITEM_COUNT_PER_SCOPE = 12
DEFAULT_DELETED_EVERY = 7
DEFAULT_REVISION_SCOPE_INDEX = 0
DEFAULT_REVISION_ITEM_ID = 1
DEFAULT_REVISION = 2
UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
REDACTION_POLICY = "metadata_only_no_raw_content_no_ids_no_paths_no_sql_no_errors"

SCENARIO_NAMES = (
    "wal_snapshot_isolation",
    "d15_snapshot_diagnosis",
    "source_path_and_failure_protection",
    "busy_timeout_and_cleanup",
)

SNAPSHOT_REPORT_KEYS = {
    "format",
    "format_version",
    "synthetic_only",
    "test_only",
    "report_kind",
    "generated_at",
    "health",
    "healthy",
    "source_protection",
    "snapshot",
    "diagnosis",
    "redaction",
}
SOURCE_PROTECTION_KEYS = {
    "journal_mode",
    "source_main_sha256_before",
    "source_main_sha256_after",
    "source_wal_sha256_before",
    "source_wal_sha256_after",
    "source_main_unchanged",
    "source_wal_unchanged",
    "shm_policy",
    "checkpoint_performed",
    "source_sidecars_manually_edited",
    "snapshot_mechanism",
}
SNAPSHOT_KEYS = {
    "sha256",
    "size_bytes",
    "journal_mode",
    "sidecars_absent",
    "rows",
    "content_digest",
    "version_sum",
}
SNAPSHOT_ROW_KEYS = {
    "items",
    "active_items",
    "deleted_items",
    "deletion_rows",
}
REDACTION_KEYS = {
    "policy",
    "raw_content_exported",
    "item_or_scope_ids_exported",
    "sql_or_exception_text_exported",
    "absolute_paths_exported",
}


class WalSnapshotError(Exception):
    """D16 快照诊断安全失败（消息不含原始数据、路径或异常文本）。"""


class WalSnapshotSafetyError(WalSnapshotError):
    """路径/来源/别名/源库保护失败。"""


class WalSnapshotBusyError(WalSnapshotError):
    """SQLite backup 忙锁或超时（有界）。"""


class WalSnapshotValidationError(WalSnapshotError):
    """快照或结构化报告校验失败。"""


@dataclasses.dataclass
class SnapshotResult:
    path: Path
    report: dict[str, Any]


def _valid_timeout(value: Any, *, name: str, maximum: float = 5.0) -> float:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(float(value))
        or value <= 0
        or value > maximum
    ):
        raise WalSnapshotValidationError(f"invalid {name}")
    return float(value)


def _trusted_revision_values(
    scope_index: int, scope: tuple[str, str], item_id: int, revision: int
) -> tuple[str, str, str, int, int]:
    """D07 模型的确定性可信修订：版本=r、payload rev=r、updated_at 偏移 r-1。

    D17 的逻辑基线使用同一公开约定，用于 D16 隔离快照的联验；不读取/回显源值。
    """
    kind = mt._kind(item_id)
    payload = mt._payload(scope, item_id, revision)
    search_text = mt._search_text(scope_index, item_id, kind)
    updated_at = mt._updated_at(scope_index, item_id, max(0, revision - 1))
    return kind, payload, search_text, revision, updated_at


def _connect_rw(path: Path | str, *, timeout: float = SQLITE_TIMEOUT_SECONDS) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=float(timeout))
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def guard_wal_source(ws: lc.Workspace, source_path: Path | str) -> Path:
    """逐层拒绝链接/越界后校验 WAL 源文件与 sidecar 别名安全。"""
    guarded, state = h._guard_database_path(ws, source_path)
    if state != "ok" or guarded is None:
        raise WalSnapshotSafetyError("synthetic WAL source path is unsafe or missing")
    for suffix in cd.SIDECAR_SUFFIXES:
        sidecar = Path(str(guarded) + suffix)
        try:
            st = os.lstat(sidecar)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise WalSnapshotSafetyError("synthetic WAL sidecar guard failed") from exc
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
        ):
            raise WalSnapshotSafetyError("synthetic WAL sidecar alias is unsafe")
    wal_path = Path(str(guarded) + "-wal")
    shm_path = Path(str(guarded) + "-shm")
    journal_path = Path(str(guarded) + "-journal")
    if os.path.lexists(journal_path):
        raise WalSnapshotSafetyError("synthetic WAL source has unsuitable journal")
    for label_path in (wal_path, shm_path):
        if not os.path.lexists(label_path):
            raise WalSnapshotSafetyError("synthetic WAL source sidecar missing")
        try:
            side_st = os.lstat(label_path)
        except OSError as exc:
            raise WalSnapshotSafetyError("synthetic WAL sidecar unavailable") from exc
        if (
            stat.S_ISLNK(side_st.st_mode)
            or not stat.S_ISREG(side_st.st_mode)
            or side_st.st_nlink != 1
        ):
            raise WalSnapshotSafetyError("synthetic WAL sidecar alias is unsafe")
    return guarded


def _bound_identity(path: Path, *, label: str) -> tuple[int, int]:
    try:
        st = os.lstat(path)
    except OSError as exc:
        raise WalSnapshotSafetyError(f"{label} missing or unsafe") from exc
    if (
        stat.S_ISLNK(st.st_mode)
        or not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
    ):
        raise WalSnapshotSafetyError(f"{label} alias or type is unsafe")
    return (st.st_dev, st.st_ino)


class WalSource:
    """工具自建且自持写入连接的 WAL 源库；连接关闭前保持未 checkpoint 状态。"""

    def __init__(
        self,
        ws: lc.Workspace,
        conn: sqlite3.Connection,
        *,
        scope_index: int,
        item_id: int,
        revision: int,
        item_count_per_scope: int,
        deleted_every: int,
        baseline_stats: dict[str, Any],
        main_sha_before_commit: str,
        main_sha_after_commit: str,
        wal_bytes_after_commit: int,
    ):
        self.ws = ws
        self.conn = conn
        self.source_path = ws.source_path
        self.scope_index = scope_index
        self.scope = mt.SCOPES[scope_index]
        self.item_id = item_id
        self.revision = revision
        self.item_count_per_scope = item_count_per_scope
        self.deleted_every = deleted_every
        self.baseline_stats = baseline_stats
        self.main_sha_before_commit = main_sha_before_commit
        self.main_sha_after_commit = main_sha_after_commit
        self.wal_bytes_after_commit = wal_bytes_after_commit
        self._closed = False

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self.conn.close()
            except sqlite3.Error:
                pass

    def __enter__(self) -> "WalSource":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


def create_wal_snapshot_workspace() -> lc.Workspace:
    return lc.Workspace.create()


def _read_view_stats(conn: sqlite3.Connection) -> dict[str, Any]:
    active = int(
        conn.execute("SELECT COUNT(*) FROM items WHERE state='active'").fetchone()[0]
    )
    deleted = int(
        conn.execute("SELECT COUNT(*) FROM items WHERE state='deleted'").fetchone()[0]
    )
    deletion_rows = int(
        conn.execute("SELECT COUNT(*) FROM deletions").fetchone()[0]
    )
    version_sum = int(conn.execute("SELECT COALESCE(SUM(version),0) FROM items").fetchone()[0])
    return {
        "items": active + deleted,
        "active_items": active,
        "deleted_items": deleted,
        "deletion_rows": deletion_rows,
        "version_sum": version_sum,
        "content_digest": mt._content_digest(conn),
    }


def create_wal_source(
    ws: lc.Workspace,
    *,
    item_count_per_scope: int = DEFAULT_ITEM_COUNT_PER_SCOPE,
    deleted_every: int = DEFAULT_DELETED_EVERY,
    scope_index: int = DEFAULT_REVISION_SCOPE_INDEX,
    item_id: int = DEFAULT_REVISION_ITEM_ID,
    revision: int = DEFAULT_REVISION,
) -> WalSource:
    """用 D07 模型新建合成库，切 WAL 并由工具自持连接提交一条未 checkpoint 修订。"""
    if (
        not cd.is_int(item_count_per_scope)
        or item_count_per_scope <= 0
        or not cd.is_int(deleted_every)
        or deleted_every < 0
        or not cd.is_int(scope_index)
        or scope_index < 0
        or scope_index >= mt.SCOPE_COUNT
        or not cd.is_int(item_id)
        or item_id <= 0
        or item_id > item_count_per_scope
        or not cd.is_int(revision)
        or revision < 1
        or revision > 1_000_000
    ):
        raise WalSnapshotValidationError("invalid synthetic WAL source parameters")
    if deleted_every and item_id % deleted_every == 0:
        raise WalSnapshotValidationError("trusted WAL revision requires an active item")
    mt.create_synthetic_source(
        ws,
        item_count_per_scope=item_count_per_scope,
        deleted_every=deleted_every,
        with_fts=False,
    )
    scope = mt.SCOPES[scope_index]
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect_rw(ws.source_path)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA wal_autocheckpoint=0")
        conn.execute(
            "SELECT COUNT(*) FROM items WHERE owner_id=? AND character_id=? AND state='active'",
            (scope[0], scope[1]),
        ).fetchone()
        baseline_stats = _read_view_stats(conn)
        main_before = cd.sha256_file(ws.source_path)
        kind, payload, search_text, version, updated_at = _trusted_revision_values(
            scope_index, scope, item_id, revision
        )
        conn.execute("BEGIN IMMEDIATE")
        try:
            updated = conn.execute(
                "UPDATE items SET kind=?, payload=?, search_text=?, state='active', "
                "version=?, updated_at=? WHERE owner_id=? AND character_id=? "
                "AND item_id=? AND state='active'",
                (
                    kind,
                    payload,
                    search_text,
                    version,
                    updated_at,
                    scope[0],
                    scope[1],
                    item_id,
                ),
            )
            if updated.rowcount != 1:
                raise WalSnapshotSafetyError("trusted WAL revision target missing")
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        main_after = cd.sha256_file(ws.source_path)
        wal_path = Path(str(ws.source_path) + "-wal")
        if not os.path.lexists(wal_path):
            raise WalSnapshotSafetyError("WAL sidecar missing after trusted commit")
        wal_st = os.lstat(wal_path)
        if (
            stat.S_ISLNK(wal_st.st_mode)
            or not stat.S_ISREG(wal_st.st_mode)
            or wal_st.st_nlink != 1
        ):
            raise WalSnapshotSafetyError("WAL sidecar alias is unsafe")
        shm_path = Path(str(ws.source_path) + "-shm")
        if not os.path.lexists(shm_path):
            raise WalSnapshotSafetyError("WAL SHM sidecar missing")
        shm_st = os.lstat(shm_path)
        if (
            stat.S_ISLNK(shm_st.st_mode)
            or not stat.S_ISREG(shm_st.st_mode)
            or shm_st.st_nlink != 1
        ):
            raise WalSnapshotSafetyError("WAL SHM sidecar alias is unsafe")
        return WalSource(
            ws,
            conn,
            scope_index=scope_index,
            item_id=item_id,
            revision=revision,
            item_count_per_scope=item_count_per_scope,
            deleted_every=deleted_every,
            baseline_stats=baseline_stats,
            main_sha_before_commit=main_before,
            main_sha_after_commit=main_after,
            wal_bytes_after_commit=int(wal_st.st_size),
        )
    except BaseException:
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
        raise


class WalSnapshotSession:
    """固定只读事务读视图的会话；支持多轮/多发隔离快照。"""

    def __init__(
        self,
        ws: lc.Workspace,
        source_path: Path | str,
        *,
        timeout: float = SQLITE_TIMEOUT_SECONDS,
    ):
        self.ws = ws
        timeout = _valid_timeout(timeout, name="timeout")
        self._source_path = guard_wal_source(ws, source_path)
        self._wal_path = Path(str(self._source_path) + "-wal")
        self._shm_path = Path(str(self._source_path) + "-shm")
        self._journal_path = Path(str(self._source_path) + "-journal")
        self._bound_identities = {
            "main": _bound_identity(self._source_path, label="source main"),
            "wal": _bound_identity(self._wal_path, label="source WAL"),
            "shm": _bound_identity(self._shm_path, label="source SHM"),
        }
        self._conn: sqlite3.Connection | None = None
        try:
            conn = cd.connect_readonly(self._source_path, timeout=timeout)
            self._conn = conn
            mode_row = conn.execute("PRAGMA journal_mode").fetchone()
            if mode_row is None or str(mode_row[0]).lower() != "wal":
                raise WalSnapshotSafetyError("source is not in WAL mode")
            conn.execute("BEGIN")
            meta_rows = conn.execute(
                "SELECT key,value FROM maint_meta WHERE key IN ('format','workspace_id','nonce')"
            ).fetchall()
            meta = {str(row[0]): row[1] for row in meta_rows}
            if (
                set(meta) != {"format", "workspace_id", "nonce"}
                or meta.get("format") != WAL_SOURCE_FORMAT
                or meta.get("workspace_id") != ws.workspace_id
                or meta.get("nonce") != ws.nonce
            ):
                raise WalSnapshotSafetyError("source authority metadata mismatch")
            version_row = conn.execute("PRAGMA user_version").fetchone()
            if (
                version_row is None
                or not cd.is_int(int(version_row[0]))
                or int(version_row[0]) != EXPECTED_SCHEMA_VERSION
            ):
                raise WalSnapshotSafetyError("source schema version mismatch")
            table_names = {
                str(row[0])
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if not set(EXPECTED_TABLES).issubset(table_names):
                raise WalSnapshotSafetyError("source required tables missing")
            conn.execute("SELECT COUNT(*) FROM items").fetchone()
            self._verify_source_binding()
            self._fixed = True
        except BaseException:
            if self._conn is not None:
                try:
                    if self._conn.in_transaction:
                        self._conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                try:
                    self._conn.close()
                except sqlite3.Error:
                    pass
                self._conn = None
            raise

    @property
    def source_path(self) -> Path:
        return self._source_path

    @property
    def closed(self) -> bool:
        return self._conn is None

    def _verify_source_binding(self) -> None:
        """复核工具自持源主库/WAL/SHM 仍为初始化时的普通无别名同一 inode。

        固定视图建立后由调用方在每次哈希前及捕获期间复核；SQLite 自身读锁可能
        改写 SHM 内容，但不得缺失、替换、变链接或使用 rollback journal。
        """
        if os.path.lexists(self._journal_path):
            raise WalSnapshotSafetyError("synthetic WAL source has unsuitable journal")
        for label, path in (
            ("main", self._source_path),
            ("wal", self._wal_path),
            ("shm", self._shm_path),
        ):
            identity = _bound_identity(path, label=f"source {label}")
            if identity != self._bound_identities[label]:
                raise WalSnapshotSafetyError(f"source {label} identity changed")
        try:
            mode_row = self._require_open().execute("PRAGMA journal_mode").fetchone()
        except sqlite3.Error as exc:
            raise WalSnapshotSafetyError("source journal mode unavailable") from exc
        if mode_row is None or str(mode_row[0]).lower() != "wal":
            raise WalSnapshotSafetyError("source is not in WAL mode")

    def _hash_bound_source(self, label: str, path: Path) -> str:
        self._verify_source_binding()
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, flags)
        except OSError as exc:
            raise WalSnapshotSafetyError(f"source {label} cannot be opened safely") from exc
        try:
            st = os.fstat(fd)
            if (
                not stat.S_ISREG(st.st_mode)
                or st.st_nlink != 1
                or (st.st_dev, st.st_ino) != self._bound_identities[label]
            ):
                raise WalSnapshotSafetyError(f"source {label} identity changed")
            digest = hashlib.sha256()
            while True:
                chunk = os.read(fd, 1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
            return digest.hexdigest()
        except OSError as exc:
            raise WalSnapshotSafetyError(f"source {label} hash failed") from exc
        finally:
            os.close(fd)

    def snapshot_stats(self) -> dict[str, Any]:
        if self._conn is None:
            raise WalSnapshotValidationError("snapshot session is closed")
        self._verify_source_binding()
        try:
            return _read_view_stats(self._conn)
        except sqlite3.Error as exc:
            raise WalSnapshotSafetyError("cannot read fixed snapshot view") from exc

    def _require_open(self) -> sqlite3.Connection:
        if self._conn is None:
            raise WalSnapshotValidationError("snapshot session is closed")
        return self._conn

    def capture(
        self,
        name: str,
        *,
        backup_timeout_seconds: float = BACKUP_TIMEOUT_SECONDS,
        fault_hook: Callable[[str], None] | None = None,
    ) -> SnapshotResult:
        if not isinstance(name, str) or not SNAPSHOT_NAME_RE.fullmatch(name):
            raise WalSnapshotValidationError("invalid snapshot name")
        backup_timeout = _valid_timeout(
            backup_timeout_seconds, name="backup_timeout_seconds"
        )
        conn = self._require_open()
        target = self.ws.work_root / f"snapshot-{name}.sqlite3"
        staging = self.ws.work_root / f"{SNAPSHOT_STAGING_PREFIX}snapshot-{name}.sqlite3"
        target = cd.guard_direct_child_target(
            self.ws.root,
            self.ws.work_root,
            target,
            WalSnapshotSafetyError,
            sidecar_suffixes=cd.SIDECAR_SUFFIXES,
        )
        staging = cd.guard_direct_child_target(
            self.ws.root,
            self.ws.work_root,
            staging,
            WalSnapshotSafetyError,
            sidecar_suffixes=cd.SIDECAR_SUFFIXES,
        )
        created_identity: tuple[int, int] | None = None
        published = False
        dest_conn: sqlite3.Connection | None = None
        staging_created = False

        def assert_staging_clean() -> None:
            try:
                st = os.lstat(staging)
            except OSError as exc:
                raise WalSnapshotSafetyError("snapshot staging missing") from exc
            if (
                stat.S_ISLNK(st.st_mode)
                or not stat.S_ISREG(st.st_mode)
                or st.st_nlink != 1
                or created_identity is None
                or (st.st_dev, st.st_ino) != created_identity
            ):
                raise WalSnapshotSafetyError("snapshot staging replaced or aliased")
            for suffix in cd.SIDECAR_SUFFIXES:
                if os.path.lexists(str(staging) + suffix):
                    raise WalSnapshotSafetyError("snapshot staging sidecar collision")

        try:
            try:
                fd = os.open(
                    staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
                )
                try:
                    created_stat = os.fstat(fd)
                    if not stat.S_ISREG(created_stat.st_mode):
                        raise WalSnapshotSafetyError(
                            "snapshot staging is not a regular file"
                        )
                    created_identity = (created_stat.st_dev, created_stat.st_ino)
                finally:
                    os.close(fd)
            except FileExistsError as exc:
                raise WalSnapshotSafetyError("snapshot staging collision") from exc
            except OSError as exc:
                raise WalSnapshotSafetyError("snapshot staging unavailable") from exc
            staging_created = True
            assert_staging_clean()
            if fault_hook is not None:
                fault_hook("staging_reserved")
            assert_staging_clean()

            self._verify_source_binding()
            main_before = self._hash_bound_source("main", self._source_path)
            wal_before = self._hash_bound_source("wal", self._wal_path)
            view_stats = self.snapshot_stats()
            deadline = time.monotonic() + backup_timeout
            dest_conn = sqlite3.connect(
                str(staging), isolation_level=None, timeout=backup_timeout
            )
            dest_conn.execute(f"PRAGMA busy_timeout={int(backup_timeout * 1000)}")

            def progress(status: int, _remaining: int, _total: int) -> None:
                if (
                    status in (cd.SQLITE_BUSY, cd.SQLITE_LOCKED)
                    and time.monotonic() >= deadline
                ):
                    raise WalSnapshotBusyError("snapshot backup busy timeout")

            try:
                conn.backup(dest_conn, pages=-1, progress=progress, sleep=0.01)
            except WalSnapshotBusyError:
                raise
            except sqlite3.Error as exc:
                text = str(exc).lower()
                if "locked" in text or "busy" in text:
                    raise WalSnapshotBusyError("snapshot backup busy timeout") from exc
                raise WalSnapshotSafetyError("snapshot backup failed") from exc
            try:
                normalized = dest_conn.execute("PRAGMA journal_mode=DELETE").fetchone()
            except sqlite3.Error as exc:
                raise WalSnapshotSafetyError("snapshot normalization failed") from exc
            if normalized is None or str(normalized[0]).lower() != "delete":
                raise WalSnapshotValidationError("snapshot journal mode invalid")
            dest_conn.close()
            dest_conn = None

            if fault_hook is not None:
                fault_hook("after_backup")
            assert_staging_clean()
            self._verify_source_binding()
            main_after = self._hash_bound_source("main", self._source_path)
            wal_after = self._hash_bound_source("wal", self._wal_path)
            if main_after != main_before or wal_after != wal_before:
                raise WalSnapshotSafetyError("source changed during snapshot capture")
            staging_stat = os.lstat(staging)
            if (
                stat.S_ISLNK(staging_stat.st_mode)
                or not stat.S_ISREG(staging_stat.st_mode)
                or staging_stat.st_nlink != 1
                or (staging_stat.st_dev, staging_stat.st_ino) != created_identity
            ):
                raise WalSnapshotSafetyError("snapshot staging changed")
            for suffix in cd.SIDECAR_SUFFIXES:
                if os.path.lexists(str(staging) + suffix):
                    raise WalSnapshotValidationError("snapshot staging left sidecar")
            snapshot_sha = cd.sha256_file(staging)
            snapshot_size = int(staging_stat.st_size)
            staging_diag = h.diagnose_database(
                self.ws,
                staging,
                expected_schema_version=EXPECTED_SCHEMA_VERSION,
                expected_tables=EXPECTED_TABLES,
            )
            h.validate_diagnostic_report(staging_diag)
            if (
                staging_diag["health"] != "healthy"
                or staging_diag["healthy"] is not True
                or staging_diag["faults"] != []
                or staging_diag["checks"]["integrity_check"] != "pass"
                or staging_diag["checks"]["foreign_key_check"] != "pass"
                or staging_diag["database"]["schema_version"] != EXPECTED_SCHEMA_VERSION
                or staging_diag["database"]["expected_tables_missing"] != 0
                or staging_diag["database"]["journal_mode"] != "delete"
                or staging_diag["database"]["source_sha256"] != snapshot_sha
                or staging_diag["database"]["source_unchanged"] is not True
            ):
                raise WalSnapshotValidationError(
                    "isolated snapshot failed D15 diagnosis"
                )
            check_conn = cd.connect_readonly(staging, timeout=SQLITE_TIMEOUT_SECONDS)
            try:
                copy_stats = _read_view_stats(check_conn)
            finally:
                check_conn.close()
            if copy_stats != view_stats:
                raise WalSnapshotValidationError(
                    "isolated snapshot differs from fixed read view"
                )
            if fault_hook is not None:
                fault_hook("before_publish")
            assert_staging_clean()
            staging_stat = os.lstat(staging)
            if (
                stat.S_ISLNK(staging_stat.st_mode)
                or not stat.S_ISREG(staging_stat.st_mode)
                or staging_stat.st_nlink != 1
                or (staging_stat.st_dev, staging_stat.st_ino) != created_identity
                or cd.sha256_file(staging) != snapshot_sha
            ):
                raise WalSnapshotSafetyError("snapshot staging replaced or tampered")
            for suffix in cd.SIDECAR_SUFFIXES:
                if os.path.lexists(str(staging) + suffix):
                    raise WalSnapshotValidationError("snapshot staging left sidecar")
            target = cd.guard_direct_child_target(
                self.ws.root,
                self.ws.work_root,
                target,
                WalSnapshotSafetyError,
                sidecar_suffixes=cd.SIDECAR_SUFFIXES,
            )
            try:
                cd.publish_hardlink_no_overwrite(staging, target)
            except FileExistsError as exc:
                raise WalSnapshotSafetyError(
                    "refusing to overwrite existing snapshot"
                ) from exc
            published = True
            try:
                target_stat = os.lstat(target)
                staging_link_stat = os.lstat(staging)
            except OSError as exc:
                raise WalSnapshotSafetyError("published snapshot link missing") from exc
            if (
                stat.S_ISLNK(target_stat.st_mode)
                or not stat.S_ISREG(target_stat.st_mode)
                or stat.S_ISLNK(staging_link_stat.st_mode)
                or not stat.S_ISREG(staging_link_stat.st_mode)
                or (target_stat.st_dev, target_stat.st_ino) != created_identity
                or (staging_link_stat.st_dev, staging_link_stat.st_ino)
                != created_identity
                or target_stat.st_nlink != 2
                or staging_link_stat.st_nlink != 2
            ):
                raise WalSnapshotSafetyError("published snapshot identity mismatch")
            os.unlink(staging)
            cd.fsync_dir(self.ws.work_root)
            final_stat = os.lstat(target)
            if (
                stat.S_ISLNK(final_stat.st_mode)
                or not stat.S_ISREG(final_stat.st_mode)
                or final_stat.st_nlink != 1
                or (final_stat.st_dev, final_stat.st_ino) != created_identity
                or cd.sha256_file(target) != snapshot_sha
            ):
                raise WalSnapshotSafetyError("published snapshot changed")
            for suffix in cd.SIDECAR_SUFFIXES:
                if os.path.lexists(str(target) + suffix):
                    raise WalSnapshotValidationError("published snapshot has sidecar")
            if fault_hook is not None:
                fault_hook("after_publish")
            report = _build_snapshot_report(
                source_main_before=main_before,
                source_main_after=main_after,
                source_wal_before=wal_before,
                source_wal_after=wal_after,
                snapshot_sha=snapshot_sha,
                snapshot_size=snapshot_size,
                view_stats=view_stats,
                diagnosis=staging_diag,
            )
            validate_snapshot_report(report)
            return SnapshotResult(path=target, report=report)
        except BaseException:
            if dest_conn is not None:
                try:
                    dest_conn.close()
                except sqlite3.Error:
                    pass
            if published and created_identity is not None:
                try:
                    st = os.lstat(target)
                    if (
                        stat.S_ISREG(st.st_mode)
                        and not stat.S_ISLNK(st.st_mode)
                        and (st.st_dev, st.st_ino) == created_identity
                    ):
                        os.unlink(target)
                        cd.fsync_dir(self.ws.work_root)
                except OSError:
                    pass
            if staging_created and created_identity is not None:
                try:
                    st = os.lstat(staging)
                    if (
                        stat.S_ISREG(st.st_mode)
                        and not stat.S_ISLNK(st.st_mode)
                        and st.st_nlink == 1
                        and (st.st_dev, st.st_ino) == created_identity
                    ):
                        os.unlink(staging)
                except OSError:
                    pass
            raise

    def close(self) -> None:
        conn = self._conn
        self._conn = None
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

    def __enter__(self) -> "WalSnapshotSession":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


def open_wal_snapshot(
    ws: lc.Workspace,
    source_path: Path | str,
    *,
    timeout: float = SQLITE_TIMEOUT_SECONDS,
) -> WalSnapshotSession:
    return WalSnapshotSession(ws, source_path, timeout=timeout)


def capture_wal_snapshot(
    ws: lc.Workspace,
    source_path: Path | str,
    name: str,
    *,
    timeout: float = SQLITE_TIMEOUT_SECONDS,
    backup_timeout_seconds: float = BACKUP_TIMEOUT_SECONDS,
    fault_hook: Callable[[str], None] | None = None,
) -> SnapshotResult:
    with open_wal_snapshot(ws, source_path, timeout=timeout) as session:
        return session.capture(
            name,
            backup_timeout_seconds=backup_timeout_seconds,
            fault_hook=fault_hook,
        )


def diagnose_wal_snapshot(
    ws: lc.Workspace,
    snapshot_path: Path | str,
    *,
    timeout: float = SQLITE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """对 D16 隔离单库副本执行 D15 只读诊断并返回严格校验后的诊断报告。"""
    report = h.diagnose_database(
        ws,
        snapshot_path,
        expected_schema_version=EXPECTED_SCHEMA_VERSION,
        expected_tables=EXPECTED_TABLES,
        sqlite_timeout=float(_valid_timeout(timeout, name="timeout")),
    )
    h.validate_diagnostic_report(report)
    return report


def _build_snapshot_report(
    *,
    source_main_before: str,
    source_main_after: str,
    source_wal_before: str,
    source_wal_after: str,
    snapshot_sha: str,
    snapshot_size: int,
    view_stats: dict[str, Any],
    diagnosis: dict[str, Any],
) -> dict[str, Any]:
    return {
        "format": SNAPSHOT_REPORT_FORMAT,
        "format_version": SNAPSHOT_REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "report_kind": SNAPSHOT_REPORT_KIND,
        "generated_at": cd.utc_now(),
        "health": "healthy",
        "healthy": True,
        "source_protection": {
            "journal_mode": "wal",
            "source_main_sha256_before": source_main_before,
            "source_main_sha256_after": source_main_after,
            "source_wal_sha256_before": source_wal_before,
            "source_wal_sha256_after": source_wal_after,
            "source_main_unchanged": source_main_before == source_main_after,
            "source_wal_unchanged": source_wal_before == source_wal_after,
            "shm_policy": "sqlite_shared_memory_locking_only",
            "checkpoint_performed": False,
            "source_sidecars_manually_edited": False,
            "snapshot_mechanism": "sqlite_backup_from_fixed_read_transaction",
        },
        "snapshot": {
            "sha256": snapshot_sha,
            "size_bytes": snapshot_size,
            "journal_mode": "delete",
            "sidecars_absent": True,
            "rows": {
                "items": view_stats["items"],
                "active_items": view_stats["active_items"],
                "deleted_items": view_stats["deleted_items"],
                "deletion_rows": view_stats["deletion_rows"],
            },
            "content_digest": view_stats["content_digest"],
            "version_sum": view_stats["version_sum"],
        },
        "diagnosis": copy.deepcopy(diagnosis),
        "redaction": {
            "policy": REDACTION_POLICY,
            "raw_content_exported": False,
            "item_or_scope_ids_exported": False,
            "sql_or_exception_text_exported": False,
            "absolute_paths_exported": False,
        },
    }


def _validate_snapshot_report_inner(report: Any) -> None:
    if type(report) is not dict or set(report) != SNAPSHOT_REPORT_KEYS:
        raise WalSnapshotValidationError("snapshot report fields invalid")
    if (
        type(report["format"]) is not str
        or report["format"] != SNAPSHOT_REPORT_FORMAT
        or type(report["format_version"]) is not int
        or report["format_version"] != SNAPSHOT_REPORT_VERSION
        or report["synthetic_only"] is not True
        or report["test_only"] is not True
        or type(report["report_kind"]) is not str
        or report["report_kind"] != SNAPSHOT_REPORT_KIND
        or type(report["health"]) is not str
        or report["health"] != "healthy"
        or report["healthy"] is not True
    ):
        raise WalSnapshotValidationError("snapshot report header invalid")
    created = report["generated_at"]
    if type(created) is not str or not UTC_RE.fullmatch(created):
        raise WalSnapshotValidationError("snapshot timestamp invalid")
    try:
        datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError as exc:
        raise WalSnapshotValidationError("snapshot timestamp invalid") from exc
    sp = report["source_protection"]
    if type(sp) is not dict or set(sp) != SOURCE_PROTECTION_KEYS:
        raise WalSnapshotValidationError("source protection fields invalid")
    if (
        type(sp["journal_mode"]) is not str
        or sp["journal_mode"] != "wal"
        or sp["source_main_unchanged"] is not True
        or sp["source_wal_unchanged"] is not True
        or type(sp["shm_policy"]) is not str
        or sp["shm_policy"] != "sqlite_shared_memory_locking_only"
        or sp["checkpoint_performed"] is not False
        or sp["source_sidecars_manually_edited"] is not False
        or type(sp["snapshot_mechanism"]) is not str
        or sp["snapshot_mechanism"]
        != "sqlite_backup_from_fixed_read_transaction"
    ):
        raise WalSnapshotValidationError("source protection values invalid")
    for key in (
        "source_main_sha256_before",
        "source_main_sha256_after",
        "source_wal_sha256_before",
        "source_wal_sha256_after",
    ):
        if type(sp[key]) is not str or not HEX64_RE.fullmatch(sp[key]):
            raise WalSnapshotValidationError("source digest invalid")
    if (
        sp["source_main_sha256_before"] != sp["source_main_sha256_after"]
        or sp["source_wal_sha256_before"] != sp["source_wal_sha256_after"]
    ):
        raise WalSnapshotValidationError("source digest changed in report")
    snap = report["snapshot"]
    if type(snap) is not dict or set(snap) != SNAPSHOT_KEYS:
        raise WalSnapshotValidationError("snapshot fields invalid")
    if (
        type(snap["sha256"]) is not str
        or not HEX64_RE.fullmatch(snap["sha256"])
        or type(snap["size_bytes"]) is not int
        or isinstance(snap["size_bytes"], bool)
        or snap["size_bytes"] <= 0
        or type(snap["journal_mode"]) is not str
        or snap["journal_mode"] != "delete"
        or snap["sidecars_absent"] is not True
        or type(snap["content_digest"]) is not str
        or not HEX64_RE.fullmatch(snap["content_digest"])
        or type(snap["version_sum"]) is not int
        or isinstance(snap["version_sum"], bool)
        or snap["version_sum"] < 0
    ):
        raise WalSnapshotValidationError("snapshot values invalid")
    rows = snap["rows"]
    if type(rows) is not dict or set(rows) != SNAPSHOT_ROW_KEYS:
        raise WalSnapshotValidationError("snapshot row fields invalid")
    for key in SNAPSHOT_ROW_KEYS:
        value = rows[key]
        if type(value) is not int or value < 0:
            raise WalSnapshotValidationError("snapshot row count invalid")
    if rows["items"] != rows["active_items"] + rows["deleted_items"]:
        raise WalSnapshotValidationError("snapshot row counts inconsistent")
    diagnosis = report["diagnosis"]
    h.validate_diagnostic_report(diagnosis)
    if (
        diagnosis["health"] != "healthy"
        or diagnosis["healthy"] is not True
        or diagnosis["database"]["source_sha256"] != snap["sha256"]
        or diagnosis["database"]["size_bytes"] != snap["size_bytes"]
        or diagnosis["database"]["journal_mode"] != "delete"
        or diagnosis["database"]["source_unchanged"] is not True
    ):
        raise WalSnapshotValidationError("snapshot diagnosis mismatch")
    redaction = report["redaction"]
    if type(redaction) is not dict or set(redaction) != REDACTION_KEYS:
        raise WalSnapshotValidationError("snapshot redaction fields invalid")
    if (
        type(redaction["policy"]) is not str
        or redaction["policy"] != REDACTION_POLICY
        or redaction["raw_content_exported"] is not False
        or redaction["item_or_scope_ids_exported"] is not False
        or redaction["sql_or_exception_text_exported"] is not False
        or redaction["absolute_paths_exported"] is not False
    ):
        raise WalSnapshotValidationError("snapshot redaction values invalid")
    try:
        serialized = json.dumps(
            report, ensure_ascii=False, sort_keys=True, allow_nan=False
        )
    except (TypeError, ValueError, OverflowError) as exc:
        raise WalSnapshotValidationError("snapshot report serialization invalid") from exc
    if any(token in serialized for token in ("/", "\\", "\x00")):
        raise WalSnapshotValidationError("snapshot report contains path/control chars")


def validate_snapshot_report(report: Any) -> None:
    try:
        _validate_snapshot_report_inner(report)
    except WalSnapshotValidationError:
        raise
    except Exception as exc:
        raise WalSnapshotValidationError("invalid snapshot report structure") from exc


def write_snapshot_report(
    ws: lc.Workspace,
    name: str,
    report: dict[str, Any],
    *,
    fault_hook: Callable[[str], None] | None = None,
) -> Path:
    if not isinstance(name, str) or not SNAPSHOT_NAME_RE.fullmatch(name):
        raise WalSnapshotValidationError("invalid report name")
    validate_snapshot_report(report)
    target = ws.work_root / f"snapshot-report-{name}.json"
    target = cd.guard_direct_child_target(
        ws.root, ws.work_root, target, WalSnapshotSafetyError, sidecar_suffixes=()
    )
    staging = ws.work_root / f"{REPORT_STAGING_PREFIX}report-{name}.json"
    staging = cd.guard_direct_child_target(
        ws.root, ws.work_root, staging, WalSnapshotSafetyError, sidecar_suffixes=()
    )
    data = cd.json_bytes(report)
    created_identity: tuple[int, int] | None = None
    published = False
    try:
        try:
            fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError as exc:
            raise WalSnapshotSafetyError("report staging collision") from exc
        except OSError as exc:
            raise WalSnapshotSafetyError("report staging unavailable") from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise WalSnapshotSafetyError("report staging not regular")
            created_identity = (st.st_dev, st.st_ino)
            with os.fdopen(fd, "wb") as handle:
                fd = -1
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except BaseException:
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
            raise
        if fault_hook is not None:
            fault_hook("after_staging_write")
        try:
            st = os.lstat(staging)
            target = cd.guard_direct_child_target(
                ws.root, ws.work_root, target, WalSnapshotSafetyError, sidecar_suffixes=()
            )
        except OSError as exc:
            raise WalSnapshotSafetyError("report staging missing") from exc
        if (
            stat.S_ISLNK(st.st_mode)
            or not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or (st.st_dev, st.st_ino) != created_identity
        ):
            raise WalSnapshotSafetyError("report staging replaced or aliased")
        if staging.read_bytes() != data:
            raise WalSnapshotSafetyError("report staging content changed")
        try:
            cd.publish_hardlink_no_overwrite(staging, target)
        except FileExistsError as exc:
            raise WalSnapshotSafetyError("refusing to overwrite existing report") from exc
        published = True
        try:
            tst = os.lstat(target)
            sst = os.lstat(staging)
        except OSError as exc:
            raise WalSnapshotSafetyError("published report link missing") from exc
        if (
            stat.S_ISLNK(tst.st_mode)
            or not stat.S_ISREG(tst.st_mode)
            or (tst.st_dev, tst.st_ino) != created_identity
            or (sst.st_dev, sst.st_ino) != created_identity
            or tst.st_nlink != 2
            or sst.st_nlink != 2
        ):
            raise WalSnapshotSafetyError("published report link mismatch")
        os.unlink(staging)
        cd.fsync_dir(ws.work_root)
        final_st = os.lstat(target)
        if (
            stat.S_ISLNK(final_st.st_mode)
            or not stat.S_ISREG(final_st.st_mode)
            or final_st.st_nlink != 1
            or (final_st.st_dev, final_st.st_ino) != created_identity
            or target.read_bytes() != data
        ):
            raise WalSnapshotSafetyError("published report changed")
        parsed = cd.strict_json_loads(target.read_text(encoding="utf-8"))
        validate_snapshot_report(parsed)
        if fault_hook is not None:
            fault_hook("after_publish")
        return target
    except BaseException:
        if published and created_identity is not None:
            try:
                st = os.lstat(target)
                if (
                    stat.S_ISREG(st.st_mode)
                    and not stat.S_ISLNK(st.st_mode)
                    and (st.st_dev, st.st_ino) == created_identity
                ):
                    os.unlink(target)
                    cd.fsync_dir(ws.work_root)
            except OSError:
                pass
        if created_identity is not None:
            try:
                st = os.lstat(staging)
                if (
                    stat.S_ISREG(st.st_mode)
                    and not stat.S_ISLNK(st.st_mode)
                    and st.st_nlink == 1
                    and (st.st_dev, st.st_ino) == created_identity
                ):
                    os.unlink(staging)
            except OSError:
                pass
        raise


def _cleanup_snapshot_workspaces(workspaces: list[lc.Workspace], sources: list[WalSource]) -> dict[str, Any]:
    for source in sources:
        source.close()
    for ws in workspaces:
        try:
            ws.cleanup()
        except Exception:
            pass
    cd.prune_runtime_root(lc.RUNTIME_DIR)
    return {
        "workspace_removed": all(not os.path.lexists(ws.root) for ws in workspaces),
        "cleanup_scope": "current_drill_workspaces_only",
    }


def _scenario_isolation() -> dict[str, Any]:
    ws = create_wal_snapshot_workspace()
    source: WalSource | None = None
    checks: dict[str, bool] = {}
    try:
        source = create_wal_source(ws)
        checks["uncheckpointed_main_stable"] = (
            source.main_sha_before_commit == source.main_sha_after_commit
            and source.wal_bytes_after_commit > 0
        )
        raw_path = ws.work_root / "raw-main-only.sqlite3"
        raw_path = cd.guard_direct_child_target(
            ws.root, ws.work_root, raw_path, WalSnapshotSafetyError, sidecar_suffixes=()
        )
        with open(source.source_path, "rb") as src_f, open(raw_path, "xb") as dst_f:
            while True:
                chunk = src_f.read(1024 * 1024)
                if not chunk:
                    break
                dst_f.write(chunk)
            dst_f.flush()
            os.fsync(dst_f.fileno())
        raw_conn = cd.connect_readonly(raw_path, timeout=SQLITE_TIMEOUT_SECONDS)
        try:
            raw_stats = _read_view_stats(raw_conn)
        finally:
            raw_conn.close()
        checks["raw_main_does_not_include_uncheckpointed_revision"] = (
            raw_stats["version_sum"] == source.baseline_stats["version_sum"]
            and raw_stats["content_digest"] == source.baseline_stats["content_digest"]
        )
        with open_wal_snapshot(ws, source.source_path) as session:
            view_stats = session.snapshot_stats()
            checks["uncheckpointed_committed_visible_in_fixed_view"] = (
                view_stats["version_sum"] == source.baseline_stats["version_sum"] + 1
                and view_stats["content_digest"]
                != source.baseline_stats["content_digest"]
            )
            commit_event = threading.Event()
            commit_errors: list[BaseException] = []
            scope2 = mt.SCOPES[1]
            kind2, payload2, search2, version2, updated2 = _trusted_revision_values(
                1, scope2, 2, 2
            )

            def concurrent_commit() -> None:
                writer2: sqlite3.Connection | None = None
                try:
                    commit_event.wait(timeout=5.0)
                    writer2 = _connect_rw(source.source_path)
                    writer2.execute("PRAGMA wal_autocheckpoint=0")
                    writer2.execute("BEGIN IMMEDIATE")
                    writer2.execute(
                        "UPDATE items SET kind=?, payload=?, search_text=?, version=?, "
                        "updated_at=? WHERE owner_id=? AND character_id=? AND item_id=? "
                        "AND state='active'",
                        (
                            kind2,
                            payload2,
                            search2,
                            version2,
                            updated2,
                            scope2[0],
                            scope2[1],
                            2,
                        ),
                    )
                    writer2.execute("COMMIT")
                except BaseException as exc:  # noqa: BLE001 - thread failure capture
                    commit_errors.append(exc)
                finally:
                    if writer2 is not None:
                        try:
                            writer2.close()
                        except sqlite3.Error:
                            pass

            thread = threading.Thread(target=concurrent_commit, daemon=True)
            thread.start()
            commit_event.set()
            thread.join(timeout=5.0)
            checks["independent_commit_completed"] = (
                not thread.is_alive() and not commit_errors
            )
            checks["fixed_view_hides_post_snapshot_commit"] = (
                session.snapshot_stats() == view_stats
            )
            uncommitted = _connect_rw(source.source_path)
            uncommitted.execute("PRAGMA wal_autocheckpoint=0")
            scope3 = mt.SCOPES[2]
            kind3, payload3, search3, version3, updated3 = _trusted_revision_values(
                2, scope3, 3, 2
            )
            uncommitted.execute("BEGIN IMMEDIATE")
            uncommitted.execute(
                "UPDATE items SET kind=?, payload=?, search_text=?, version=?, "
                "updated_at=? WHERE owner_id=? AND character_id=? AND item_id=? "
                "AND state='active'",
                (
                    kind3,
                    payload3,
                    search3,
                    version3,
                    updated3,
                    scope3[0],
                    scope3[1],
                    3,
                ),
            )
            try:
                checks["uncommitted_changes_hidden"] = (
                    session.snapshot_stats() == view_stats
                )
                fixed = session.capture("snapshot-a")
                validate_snapshot_report(fixed.report)
                checks["snapshot_a_matches_fixed_view"] = (
                    fixed.report["snapshot"]["content_digest"]
                    == view_stats["content_digest"]
                    and fixed.report["snapshot"]["version_sum"]
                    == view_stats["version_sum"]
                )
            finally:
                uncommitted.execute("ROLLBACK")
                uncommitted.close()
        with open_wal_snapshot(ws, source.source_path) as session_next:
            next_stats = session_next.snapshot_stats()
            checks["next_round_sees_post_snapshot_commit"] = (
                next_stats["version_sum"] == view_stats["version_sum"] + 1
                and next_stats["content_digest"] != view_stats["content_digest"]
            )
            checks["next_round_still_hides_rolled_back"] = (
                next_stats["version_sum"] == view_stats["version_sum"] + 1
            )
            next_snapshot = session_next.capture("snapshot-b")
            validate_snapshot_report(next_snapshot.report)
            checks["snapshot_b_matches_next_view"] = (
                next_snapshot.report["snapshot"]["content_digest"]
                == next_stats["content_digest"]
                and next_snapshot.report["snapshot"]["version_sum"]
                == next_stats["version_sum"]
            )
        checks["source_main_unchanged"] = (
            cd.sha256_file(source.source_path) == source.main_sha_after_commit
        )
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        if source is not None:
            source.close()
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_d15_diagnosis() -> dict[str, Any]:
    ws = create_wal_snapshot_workspace()
    source: WalSource | None = None
    checks: dict[str, bool] = {}
    try:
        source = create_wal_source(ws)
        source_main_sha = cd.sha256_file(source.source_path)
        source_wal_sha = cd.sha256_file(Path(str(source.source_path) + "-wal"))
        direct = h.diagnose_database(
            ws,
            source.source_path,
            expected_schema_version=EXPECTED_SCHEMA_VERSION,
            expected_tables=EXPECTED_TABLES,
        )
        h.validate_diagnostic_report(direct)
        checks["d15_still_rejects_direct_wal"] = (
            direct["health"] == "unhealthy"
            and direct["healthy"] is False
            and "unsupported_journal_mode" in [f["code"] for f in direct["faults"]]
            and direct["checks"]["readonly_open"] == "skipped"
        )
        checks["d15_direct_reject_does_not_modify_source"] = (
            cd.sha256_file(source.source_path) == source_main_sha
            and cd.sha256_file(Path(str(source.source_path) + "-wal"))
            == source_wal_sha
        )
        result = capture_wal_snapshot(ws, source.source_path, "diagnosis-a")
        validate_snapshot_report(result.report)
        checks["snapshot_report_valid"] = True
        checks["source_protection_report"] = (
            result.report["source_protection"]["source_main_unchanged"] is True
            and result.report["source_protection"]["source_wal_unchanged"] is True
            and result.report["source_protection"]["checkpoint_performed"] is False
            and result.report["source_protection"][
                "source_sidecars_manually_edited"
            ]
            is False
        )
        published_report = write_snapshot_report(ws, "diagnosis-a", result.report)
        parsed = cd.strict_json_loads(published_report.read_text(encoding="utf-8"))
        validate_snapshot_report(parsed)
        diag = diagnose_wal_snapshot(ws, result.path)
        checks["snapshot_d15_healthy"] = (
            diag["health"] == "healthy"
            and diag["healthy"] is True
            and diag["database"]["integrity_check"] == "ok"
            and diag["database"]["foreign_key_check"] == "ok"
            and diag["database"]["journal_mode"] == "delete"
            and diag["database"]["source_sha256"]
            == result.report["snapshot"]["sha256"]
        )
        checks["snapshot_single_file_no_sidecars"] = True
        for suffix in cd.SIDECAR_SUFFIXES:
            if os.path.lexists(str(result.path) + suffix):
                checks["snapshot_single_file_no_sidecars"] = False
        serialized = json.dumps(result.report, ensure_ascii=False, sort_keys=True)
        checks["snapshot_report_no_path_no_raw"] = (
            "/" not in serialized
            and "\\" not in serialized
            and "owner-alpha" not in serialized
            and "payload-owner" not in serialized
            and "activeitem" not in serialized
        )
        checks["source_main_wal_preserved"] = (
            cd.sha256_file(source.source_path) == source_main_sha
            and cd.sha256_file(Path(str(source.source_path) + "-wal"))
            == source_wal_sha
        )
        checks["shm_policy_explicit"] = (
            result.report["source_protection"]["shm_policy"]
            == "sqlite_shared_memory_locking_only"
        )
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        if source is not None:
            source.close()
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_source_path_and_failure() -> dict[str, Any]:
    ws = create_wal_snapshot_workspace()
    other_ws = create_wal_snapshot_workspace()
    source: WalSource | None = None
    checks: dict[str, bool] = {}
    try:
        source = create_wal_source(ws)
        existing = capture_wal_snapshot(ws, source.source_path, "existing")
        existing_bytes = existing.path.read_bytes()
        existing_sha = cd.sha256_file(existing.path)
        source_main_sha = cd.sha256_file(source.source_path)
        source_wal_sha = cd.sha256_file(Path(str(source.source_path) + "-wal"))

        # Path alias/outside/foreign workspace rejections.
        link = ws.work_root / "source-link.sqlite3"
        os.symlink(source.source_path, link)
        try:
            rejected_link = False
            try:
                capture_wal_snapshot(ws, link, "reject-link")
            except WalSnapshotError:
                rejected_link = True
            checks["symlink_source_rejected"] = rejected_link
        finally:
            link.unlink()

        hard = ws.work_root / "source-hardlink.sqlite3"
        os.link(source.source_path, hard)
        try:
            rejected_hard = False
            try:
                capture_wal_snapshot(ws, hard, "reject-hard")
            except WalSnapshotError:
                rejected_hard = True
            checks["hardlink_source_rejected"] = rejected_hard
        finally:
            hard.unlink()

        outside_parent = ws.work_root / "outside-parent"
        os.symlink(ws.root.parent, outside_parent)
        try:
            rejected_outside = False
            try:
                capture_wal_snapshot(
                    ws, outside_parent / "nonexistent-d16.sqlite3", "reject-outside"
                )
            except WalSnapshotError:
                rejected_outside = True
            checks["outside_parent_link_rejected"] = rejected_outside
        finally:
            outside_parent.unlink()

        mt.create_synthetic_source(
            other_ws, item_count_per_scope=4, deleted_every=2, with_fts=False
        )
        foreign = ws.work_root / "foreign-source.sqlite3"
        foreign = cd.guard_direct_child_target(
            ws.root, ws.work_root, foreign, WalSnapshotSafetyError, sidecar_suffixes=()
        )
        with open(other_ws.source_path, "rb") as sf, open(foreign, "xb") as df:
            while True:
                chunk = sf.read(1024 * 1024)
                if not chunk:
                    break
                df.write(chunk)
            df.flush()
            os.fsync(df.fileno())
        rejected_foreign = False
        try:
            capture_wal_snapshot(ws, foreign, "reject-foreign")
        except WalSnapshotError:
            rejected_foreign = True
        checks["foreign_workspace_source_rejected"] = rejected_foreign

        # Existing target protection.
        rejected_overwrite = False
        try:
            capture_wal_snapshot(ws, source.source_path, "existing")
        except WalSnapshotError:
            rejected_overwrite = True
        checks["existing_snapshot_not_overwritten"] = (
            rejected_overwrite
            and existing.path.read_bytes() == existing_bytes
            and cd.sha256_file(existing.path) == existing_sha
        )

        # Staging collision.
        collision = ws.work_root / f"{SNAPSHOT_STAGING_PREFIX}snapshot-collision.sqlite3"
        collision.write_bytes(b"PREEXISTING-STAGING")
        rejected_collision = False
        try:
            capture_wal_snapshot(ws, source.source_path, "collision")
        except WalSnapshotError:
            rejected_collision = True
        checks["staging_collision_preserved"] = (
            rejected_collision
            and collision.read_bytes() == b"PREEXISTING-STAGING"
            and not os.path.lexists(ws.work_root / "snapshot-collision.sqlite3")
        )
        collision.unlink()

        # Injection failures/interruption cleanup.
        def fail_after_backup(stage: str) -> None:
            if stage == "after_backup":
                raise WalSnapshotSafetyError("injected failure")

        rejected_after_backup = False
        try:
            capture_wal_snapshot(
                ws, source.source_path, "inject-backup", fault_hook=fail_after_backup
            )
        except WalSnapshotError:
            rejected_after_backup = True
        checks["after_backup_failure_cleans_staging"] = (
            rejected_after_backup
            and not os.path.lexists(ws.work_root / "snapshot-inject-backup.sqlite3")
            and not any(
                entry.name.startswith(f"{SNAPSHOT_STAGING_PREFIX}snapshot-inject-backup")
                for entry in ws.work_root.iterdir()
            )
        )

        interrupted = False
        try:
            capture_wal_snapshot(
                ws,
                source.source_path,
                "interrupt",
                fault_hook=lambda stage: (_ for _ in ()).throw(KeyboardInterrupt())
                if stage == "after_backup"
                else None,
            )
        except KeyboardInterrupt:
            interrupted = True
        except BaseException:
            interrupted = False
        checks["keyboard_interrupt_cleans_own_staging"] = (
            interrupted
            and not os.path.lexists(ws.work_root / "snapshot-interrupt.sqlite3")
            and not any(
                entry.name.startswith(f"{SNAPSHOT_STAGING_PREFIX}snapshot-interrupt")
                for entry in ws.work_root.iterdir()
            )
        )

        def replace_with_symlink(stage: str) -> None:
            if stage == "before_publish":
                path = ws.work_root / f"{SNAPSHOT_STAGING_PREFIX}snapshot-replace.sqlite3"
                path.unlink()
                os.symlink(existing.path, path)

        rejected_replace = False
        try:
            capture_wal_snapshot(
                ws,
                source.source_path,
                "replace",
                fault_hook=replace_with_symlink,
            )
        except WalSnapshotError:
            rejected_replace = True
        checks["staging_replacement_rejected"] = (
            rejected_replace
            and not os.path.lexists(ws.work_root / "snapshot-replace.sqlite3")
            and (ws.work_root / f"{SNAPSHOT_STAGING_PREFIX}snapshot-replace.sqlite3").is_symlink()
            and cd.sha256_file(existing.path) == existing_sha
        )
        (ws.work_root / f"{SNAPSHOT_STAGING_PREFIX}snapshot-replace.sqlite3").unlink()

        def swap_target_then_fail(stage: str) -> None:
            if stage == "after_publish":
                target = ws.work_root / "snapshot-swap.sqlite3"
                os.unlink(target)
                os.link(existing.path, target)
                raise WalSnapshotSafetyError("injected post-publish swap")

        rejected_swap = False
        try:
            capture_wal_snapshot(
                ws, source.source_path, "swap", fault_hook=swap_target_then_fail
            )
        except WalSnapshotError:
            rejected_swap = True
        swapped = ws.work_root / "snapshot-swap.sqlite3"
        checks["post_publish_failure_protects_existing"] = (
            rejected_swap
            and os.path.lexists(swapped)
            and cd.sha256_file(swapped) == existing_sha
        )
        if os.path.lexists(swapped):
            swapped.unlink()
        checks["existing_after_failures_preserved"] = (
            existing.path.read_bytes() == existing_bytes
            and cd.sha256_file(existing.path) == existing_sha
            and os.lstat(existing.path).st_nlink == 1
        )
        checks["source_protected_after_failures"] = (
            cd.sha256_file(source.source_path) == source_main_sha
            and cd.sha256_file(Path(str(source.source_path) + "-wal"))
            == source_wal_sha
            and source.wal_bytes_after_commit > 0
        )

        # Pre-existing and mid-injection sidecar collisions for all suffixes.
        sidecar_guard_ok = True
        for suffix in cd.SIDECAR_SUFFIXES:
            label = suffix[1:]
            pre_name = f"side-pre-{label}"
            pre_staging = (
                ws.work_root
                / f"{SNAPSHOT_STAGING_PREFIX}snapshot-{pre_name}.sqlite3"
            )
            pre_side = Path(str(pre_staging) + suffix)
            pre_side.write_bytes(b"PRESENT-SIDECAR")
            try:
                rejected = False
                try:
                    capture_wal_snapshot(ws, source.source_path, pre_name)
                except WalSnapshotError:
                    rejected = True
                sidecar_guard_ok = sidecar_guard_ok and rejected
                sidecar_guard_ok = sidecar_guard_ok and (
                    pre_side.read_bytes() == b"PRESENT-SIDECAR"
                )
                sidecar_guard_ok = sidecar_guard_ok and (
                    not os.path.lexists(ws.work_root / f"snapshot-{pre_name}.sqlite3")
                )
            finally:
                pre_side.unlink()

            mid_name = f"side-mid-{label}"
            mid_staging = (
                ws.work_root
                / f"{SNAPSHOT_STAGING_PREFIX}snapshot-{mid_name}.sqlite3"
            )
            mid_side = Path(str(mid_staging) + suffix)

            def inject_sidecar(
                stage: str, _side=mid_side
            ) -> None:
                if stage == "staging_reserved":
                    _side.write_bytes(b"INJECTED-SIDECAR")

            rejected_mid = False
            try:
                capture_wal_snapshot(
                    ws,
                    source.source_path,
                    mid_name,
                    fault_hook=inject_sidecar,
                )
            except WalSnapshotError:
                rejected_mid = True
            sidecar_guard_ok = sidecar_guard_ok and rejected_mid
            sidecar_guard_ok = sidecar_guard_ok and (
                mid_side.read_bytes() == b"INJECTED-SIDECAR"
            )
            sidecar_guard_ok = sidecar_guard_ok and (
                not os.path.lexists(ws.work_root / f"snapshot-{mid_name}.sqlite3")
            )
            mid_side.unlink()
        checks["staging_sidecar_collisions_rejected"] = sidecar_guard_ok

        # Source path re-binding after fixed view is rejected without touching
        # sentinel target; main/SHM/WAL identity checks use bound inodes.
        source_symlink_ok = False
        source_main_backup = ws.source_path.parent / "source-main-orig.sqlite3"
        with open_wal_snapshot(ws, source.source_path) as session:
            def rebind_source(stage: str) -> None:
                if stage == "staging_reserved":
                    os.replace(source.source_path, source_main_backup)
                    os.symlink(existing.path, source.source_path)

            try:
                try:
                    session.capture("rebind-source", fault_hook=rebind_source)
                except WalSnapshotError:
                    source_symlink_ok = True
                source_symlink_ok = source_symlink_ok and (
                    not os.path.lexists(ws.work_root / "snapshot-rebind-source.sqlite3")
                )
                source_symlink_ok = source_symlink_ok and (
                    existing.path.read_bytes() == existing_bytes
                )
            finally:
                if os.path.islink(source.source_path):
                    os.unlink(source.source_path)
                if os.path.lexists(source_main_backup):
                    os.replace(source_main_backup, source.source_path)
        checks["source_rebinding_rejected"] = source_symlink_ok

        # Concurrent commit inside the capture hash window fails safely.
        scope1 = mt.SCOPES[1]
        values = _trusted_revision_values(1, scope1, 2, 2)
        hash_window_ok = False
        with open_wal_snapshot(ws, source.source_path) as session:
            def write_in_hash_window(stage: str) -> None:
                if stage == "after_backup":
                    writer = _connect_rw(source.source_path)
                    try:
                        writer.execute("PRAGMA wal_autocheckpoint=0")
                        writer.execute("BEGIN IMMEDIATE")
                        writer.execute(
                            "UPDATE items SET kind=?, payload=?, search_text=?, version=?, "
                            "updated_at=? WHERE owner_id=? AND character_id=? AND item_id=? "
                            "AND state='active'",
                            (*values, scope1[0], scope1[1], 2),
                        )
                        writer.execute("COMMIT")
                    finally:
                        writer.close()

            try:
                try:
                    session.capture(
                        "hash-window", fault_hook=write_in_hash_window
                    )
                except WalSnapshotError:
                    hash_window_ok = True
                hash_window_ok = hash_window_ok and (
                    not os.path.lexists(ws.work_root / "snapshot-hash-window.sqlite3")
                )
                hash_window_ok = hash_window_ok and (
                    not any(
                        entry.name.startswith(
                            f"{SNAPSHOT_STAGING_PREFIX}snapshot-hash-window"
                        )
                        for entry in ws.work_root.iterdir()
                    )
                )
                hash_window_ok = hash_window_ok and (
                    existing.path.read_bytes() == existing_bytes
                    and cd.sha256_file(existing.path) == existing_sha
                )
            finally:
                pass
        checks["hash_window_concurrent_write_fails_safe"] = hash_window_ok

        # Report writer overwrite/failure protection.
        report_path = write_snapshot_report(ws, "existing-report", existing.report)
        report_bytes = report_path.read_bytes()
        report_overwrite_rejected = False
        try:
            write_snapshot_report(ws, "existing-report", existing.report)
        except WalSnapshotError:
            report_overwrite_rejected = True
        checks["existing_report_protected"] = (
            report_overwrite_rejected and report_path.read_bytes() == report_bytes
        )
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        if source is not None:
            source.close()
        ws.cleanup()
        other_ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _scenario_busy_timeout() -> dict[str, Any]:
    ws = create_wal_snapshot_workspace()
    source: WalSource | None = None
    checks: dict[str, bool] = {}
    lock_conn: sqlite3.Connection | None = None
    try:
        source = create_wal_source(ws)
        existing = capture_wal_snapshot(ws, source.source_path, "existing")
        existing_sha = cd.sha256_file(existing.path)
        source_main_sha = cd.sha256_file(source.source_path)
        source_wal_sha = cd.sha256_file(Path(str(source.source_path) + "-wal"))
        staging = ws.work_root / f"{SNAPSHOT_STAGING_PREFIX}snapshot-busy.sqlite3"

        def lock_destination(stage: str) -> None:
            nonlocal lock_conn
            if stage == "staging_reserved":
                lock_conn = sqlite3.connect(str(staging), isolation_level=None)
                lock_conn.execute("PRAGMA journal_mode=DELETE")
                lock_conn.execute("CREATE TABLE held(x INTEGER)")
                lock_conn.execute("INSERT INTO held VALUES(1)")
                lock_conn.execute("BEGIN EXCLUSIVE")

        started = time.monotonic()
        busy_error = False
        try:
            capture_wal_snapshot(
                ws,
                source.source_path,
                "busy",
                backup_timeout_seconds=0.15,
                fault_hook=lock_destination,
            )
        except WalSnapshotBusyError:
            busy_error = True
        elapsed = time.monotonic() - started
        checks["backup_busy_bounded"] = busy_error and elapsed < 2.0
        if lock_conn is not None:
            try:
                lock_conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            lock_conn.close()
            lock_conn = None
        checks["busy_cleanup"] = (
            not os.path.lexists(ws.work_root / "snapshot-busy.sqlite3")
            and not os.path.lexists(staging)
            and not any(
                os.path.lexists(str(staging) + suffix) for suffix in cd.SIDECAR_SUFFIXES
            )
        )
        checks["busy_protects_existing"] = cd.sha256_file(existing.path) == existing_sha
        checks["busy_protects_source"] = (
            cd.sha256_file(source.source_path) == source_main_sha
            and cd.sha256_file(Path(str(source.source_path) + "-wal"))
            == source_wal_sha
        )
        return {"passed": all(checks.values()), "checks": checks}
    finally:
        if lock_conn is not None:
            try:
                lock_conn.close()
            except sqlite3.Error:
                pass
        if source is not None:
            source.close()
        ws.cleanup()
        cd.prune_runtime_root(lc.RUNTIME_DIR)


def _cleanup_info(workspaces: list[lc.Workspace], sources: list[WalSource]) -> dict[str, Any]:
    return _cleanup_snapshot_workspaces(workspaces, sources)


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
        "limits": ["failed_run_is_not_a_snapshot_pass"],
    }


def run_wal_snapshot_drill() -> dict[str, Any]:
    started = time.perf_counter()
    scenarios: dict[str, Any] = {}
    for name, func in (
        ("wal_snapshot_isolation", _scenario_isolation),
        ("d15_snapshot_diagnosis", _scenario_d15_diagnosis),
        ("source_path_and_failure_protection", _scenario_source_path_and_failure),
        ("busy_timeout_and_cleanup", _scenario_busy_timeout),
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
        if all(scenarios.get(name, {}).get("passed") is True for name in SCENARIO_NAMES)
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
        "cleanup": cleanup,
        "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "limits": [
            "synthetic_sqlite_small_dataset_only",
            "isolated_snapshot_not_direct_wal_mutation",
            "reports_never_include_raw_rows_ids_paths_or_sql",
        ],
    }


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_wal_snapshot_drill.py",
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
            "D16 自建 WAL 源库的隔离一致快照诊断；仅操作工具自建合成工作区，"
            "无外部路径/命令参数，不直接诊断 WAL 或修改源库。"
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D16 WAL 隔离快照 JSON 演练")
    test_parser = subparsers.add_parser(
        "test", allow_abbrev=False, help="运行 D16 专项单元测试"
    )
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON（默认输出不变）"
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
                "test_wal_snapshot_drill.py",
                prune=lambda: cd.prune_runtime_root(lc.RUNTIME_DIR),
                json_output=True,
            )
        return run_unit_tests()
    try:
        report = run_wal_snapshot_drill()
    except Exception as exc:  # noqa: BLE001 - sanitized failure JSON
        report = _failure_report(exc)
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
