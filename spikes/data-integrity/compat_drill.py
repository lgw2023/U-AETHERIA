#!/usr/bin/env python3
"""D13 跨版本备份兼容与迁移恢复联合演练（基于 D02 真实 001..025 合成链）。

覆盖非空 v23/v24/v25 的旧版备份 → 源库缺失时独立恢复旧版 → 从恢复产物迁移至
v25 → 再次备份/独立恢复/幂等校验 → 结构/业务数据/墓碑/撤权/新增列默认值比对，
并包含跨 Python 进程交接、拒绝场景与迁移中断重试。仅操作工具自建 mig-* 工作区。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import migration_drill as md  # noqa: E402

REPORT_FORMAT = "u-aetheria.compat-drill-report-v1"
REPORT_VERSION = 1
COMPAT_BACKUP_FORMAT = "u-aetheria.compat-v25-backup-v1"
COMPAT_BACKUP_VERSION = 1
SUPPORTED_VERSIONS = (23, 24, 25)
STAGING_PREFIX = ".staging-compat-"
CHILD_TIMEOUT_SECONDS = 60.0
CURRENT_PYTHON_VERSION = platform.python_version()
CURRENT_SQLITE_VERSION = sqlite3.sqlite_version
SCENARIO_NAMES = (
    "v23_roundtrip",
    "v24_roundtrip",
    "v25_roundtrip",
    "rejections",
    "interruption_retry",
)
TARGET_BACKUP_META_KEYS = {
    "format",
    "format_version",
    "synthetic_only",
    "created_at",
    "workspace_id",
    "nonce",
    "database_file",
    "database_size_bytes",
    "digest_algorithm",
    "sha256",
    "sqlite_user_version",
    "schema_fingerprint",
    "legacy_snapshot_sha256",
    "legacy_source_version",
    "applied_steps",
    "migration_manifest_sha256",
    "watermarks",
    "integrity_check",
    "foreign_key_check",
    "offline_only",
    "activation_performed",
}


class CompatDrillError(Exception):
    """D13 跨版本联合演练失败。"""


_PROBE_CODE = (
    "import json,platform,sqlite3,sys\n"
    "print(json.dumps({'python_version':platform.python_version(),"
    "'sqlite_version':sqlite3.sqlite_version,'minor':list(sys.version_info[:2])}))\n"
)
_CHILD_CODE = (
    "import json,sys\n"
    "sys.dont_write_bytecode = True\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import compat_drill as c\n"
    "print(json.dumps(c._child_roundtrip_json(sys.argv[2], int(sys.argv[3]), *sys.argv[4:]),"
    " ensure_ascii=False, sort_keys=True))\n"
)
_DISTINCT_UNSET = object()
_DISTINCT_CACHE: Any = _DISTINCT_UNSET


def _probe_python(path: str) -> dict[str, Any] | None:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        proc = subprocess.run(
            [path, "-B", "-W", "error", "-c", _PROBE_CODE],
            capture_output=True,
            text=True,
            timeout=10.0,
            env=env,
            check=False,
        )
        if proc.returncode != 0:
            return None
        info = cd.strict_json_loads(proc.stdout)
        if (
            not isinstance(info, dict)
            or not isinstance(info.get("python_version"), str)
            or not isinstance(info.get("sqlite_version"), str)
            or not isinstance(info.get("minor"), list)
            or len(info["minor"]) != 2
        ):
            return None
        return info
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def find_distinct_python() -> tuple[str, dict[str, Any]] | None:
    global _DISTINCT_CACHE
    if _DISTINCT_CACHE is not _DISTINCT_UNSET:
        return _DISTINCT_CACHE
    current_minor = list(sys.version_info[:2])
    candidates: list[str] = []
    for name in ("python3.12", "python3"):
        path = shutil.which(name)
        if path and path not in candidates:
            candidates.append(path)
    for path in candidates:
        info = _probe_python(path)
        if info is not None and info["minor"] != current_minor:
            _DISTINCT_CACHE = (path, info)
            return _DISTINCT_CACHE
    _DISTINCT_CACHE = None
    return None


def _safe_name(name: str) -> str:
    if not isinstance(name, str) or not md.SAFE_NAME_RE.fullmatch(name):
        raise CompatDrillError("name must be simple [a-z0-9-] without separators")
    return name


def _strict_json_equal(left: Any, right: Any) -> bool:
    """严格 JSON 值比较：拒绝 bool 冒充 int、float 冒充 int 与键类型/集合变化。"""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return set(left) == set(right) and all(
            _strict_json_equal(left[key], right[key]) for key in left
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(
            _strict_json_equal(a, b) for a, b in zip(left, right)
        )
    if isinstance(left, (str, int, float, bool, type(None))):
        return left == right
    return False


def _expected_steps(start_version: int) -> list[int]:
    return [number for number in range(start_version + 1, md.TARGET_VERSION + 1)]


def _copy_file_verified(
    src: Path, dest: Path, *, expected_sha: str, expected_size: int
) -> None:
    digest = hashlib.sha256()
    size = 0
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as out_handle, open(src, "rb") as in_handle:
            while True:
                chunk = in_handle.read(1024 * 1024)
                if not chunk:
                    break
                out_handle.write(chunk)
                digest.update(chunk)
                size += len(chunk)
            out_handle.flush()
            os.fsync(out_handle.fileno())
    except BaseException:
        if os.path.lexists(dest):
            cd.remove_path(dest)
        raise
    if size != expected_size or digest.hexdigest() != expected_sha:
        cd.remove_path(dest)
        raise CompatDrillError("copied file digest/size mismatch")


def _online_copy(source: Path, dest: Path) -> None:
    if os.path.lexists(dest):
        raise CompatDrillError("staging database path already exists")
    src = cd.connect_readonly(source, timeout=md.SQLITE_TIMEOUT_SECONDS)
    try:
        try:
            mode = cd.sqlite_online_backup(
                src,
                dest,
                pages=1,
                sleep_seconds=0.01,
                busy_timeout_seconds=md.SQLITE_TIMEOUT_SECONDS,
                normalize_journal_mode=True,
                chmod_mode=0o600,
                fsync=True,
            )
        except cd.SqliteBackupBusyError as exc:
            raise CompatDrillError("online backup remained busy") from exc
    finally:
        src.close()
    if mode != "delete":
        raise CompatDrillError("could not normalize copied database journal mode")


def _remove_staging_dir(path: Path | None) -> None:
    if path is not None and os.path.lexists(path):
        cd.remove_path(path)


def migrate_restored_product(
    ws: md.Workspace,
    restored_path: Path,
    start_version: int,
    target_name: str,
    catalog: md.MigrationCatalog,
    spec: dict[str, Any],
    *,
    step_hook: Callable[[int, str], None] | None = None,
) -> dict[str, Any]:
    """从隔离恢复出的旧版产物按真实 SQL 链迁移到 v25；不依赖原始源库。"""
    if start_version not in SUPPORTED_VERSIONS:
        raise md.UnsupportedVersionError(f"unsupported source version {start_version}")
    _safe_name(target_name)
    restored = md._guard_workspace_file(ws, restored_path, "restored legacy product")
    target_path = md._guard_publish_target(
        ws, ws.target_root, ws.target_root / f"{target_name}.sqlite3"
    )
    restored_sha_before = cd.sha256_file(restored)
    old_facts = md.inspect_database_file(ws, restored, catalog, spec, start_version)
    if old_facts["legacy_snapshot_sha256"] != spec["legacy_snapshot_sha256"]:
        raise md.DatabaseVerificationError("restored legacy snapshot mismatch")
    if cd.sha256_file(restored) != restored_sha_before:
        raise md.DatabaseVerificationError("restored legacy product changed during preflight")
    staging: Path | None = Path(
        tempfile.mkdtemp(prefix=STAGING_PREFIX + "migrate-", dir=str(ws.work_root))
    )
    working_db = staging / "working.sqlite3"
    published = False
    published_identity: tuple[int, int] | None = None
    try:
        _online_copy(restored, working_db)
        md.inspect_database_file(ws, working_db, catalog, spec, start_version)
        conn = sqlite3.connect(
            str(working_db), isolation_level=None, timeout=md.SQLITE_TIMEOUT_SECONDS
        )
        try:
            applied = md.apply_migration_chain(conn, catalog, step_hook=step_hook)
        finally:
            conn.close()
        if applied != _expected_steps(start_version):
            raise CompatDrillError("migration applied steps mismatch")
        final_facts = md.inspect_database_file(
            ws, working_db, catalog, spec, md.TARGET_VERSION
        )
        _guard_again = md._guard_publish_target(
            ws, ws.target_root, ws.target_root / f"{target_name}.sqlite3"
        )
        working_stat = os.lstat(working_db)
        try:
            cd.publish_hardlink_no_overwrite(working_db, _guard_again)
        except FileExistsError as exc:
            raise md.SafetyBoundaryError(
                f"refusing to overwrite existing target: {target_path.name}"
            ) from exc
        published = True
        published_identity = (working_stat.st_dev, working_stat.st_ino)
        os.unlink(working_db)
        cd.fsync_dir(ws.target_root)
        _remove_staging_dir(staging)
        staging = None
        post = md.inspect_database_file(
            ws, target_path, catalog, spec, md.TARGET_VERSION
        )
        target_sha = cd.sha256_file(target_path)
        if cd.sha256_file(restored) != restored_sha_before:
            raise md.DatabaseVerificationError("restored product changed during migration")
        return {
            "target_name": target_path.name,
            "target_sha256": target_sha,
            "start_version": start_version,
            "target_version": md.TARGET_VERSION,
            "applied_steps": applied,
            "applied_step_hashes": [
                {"number": number, "sha256": catalog.step(number).sha256}
                for number in applied
            ],
            "schema_fingerprint": post["schema_fingerprint"],
            "legacy_snapshot_sha256": post["legacy_snapshot_sha256"],
            "integrity_check": post["integrity_check"],
            "foreign_key_check": post["foreign_key_check"],
            "restored_product_unchanged": True,
            "source_absent_during_migration": not os.path.lexists(ws.source_path),
            "migrated_from_restored_product": True,
        }
    except BaseException:
        if published and os.path.lexists(target_path) and not os.path.islink(target_path):
            try:
                st = os.lstat(target_path)
                if published_identity == (st.st_dev, st.st_ino):
                    os.unlink(target_path)
                    cd.fsync_dir(ws.target_root)
            except OSError:
                pass
        _remove_staging_dir(staging)
        raise


def _target_backup_dir(ws: md.Workspace, name: str) -> Path:
    _safe_name(name)
    backup_dir = ws.backup_root / name
    if os.path.islink(backup_dir):
        raise md.SafetyBoundaryError("target backup path must not be a symlink")
    if backup_dir.exists() and not backup_dir.is_dir():
        raise md.SafetyBoundaryError("target backup path is not a directory")
    if not backup_dir.is_relative_to(ws.backup_root):
        raise md.SafetyBoundaryError("target backup path escapes workspace")
    return backup_dir


def create_target_backup(
    ws: md.Workspace,
    name: str,
    target_path: Path,
    start_version: int,
    catalog: md.MigrationCatalog,
    spec: dict[str, Any],
    applied_steps: list[int],
) -> dict[str, Any]:
    """对迁移后的 v25 目标做独立可验证备份（拒绝覆盖）。"""
    final_dir = _target_backup_dir(ws, name)
    if os.path.lexists(final_dir):
        raise md.SafetyBoundaryError(f"refusing to overwrite existing backup target: {name}")
    target = md._guard_workspace_file(ws, target_path, "migrated target")
    target_sha_before = cd.sha256_file(target)
    staging: Path | None = Path(
        tempfile.mkdtemp(
            prefix=STAGING_PREFIX + "backup-", dir=str(ws.backup_root)
        )
    )
    try:
        staged_db = staging / "backup.sqlite3"
        _online_copy(target, staged_db)
        facts = md.inspect_database_file(ws, staged_db, catalog, spec, md.TARGET_VERSION)
        meta = {
            "format": COMPAT_BACKUP_FORMAT,
            "format_version": COMPAT_BACKUP_VERSION,
            "synthetic_only": True,
            "created_at": cd.utc_now(),
            "workspace_id": ws.workspace_id,
            "nonce": ws.nonce,
            "database_file": "backup.sqlite3",
            "database_size_bytes": staged_db.stat().st_size,
            "digest_algorithm": "sha256",
            "sha256": cd.sha256_file(staged_db),
            "sqlite_user_version": md.TARGET_VERSION,
            "schema_fingerprint": facts["schema_fingerprint"],
            "legacy_snapshot_sha256": facts["legacy_snapshot_sha256"],
            "legacy_source_version": start_version,
            "applied_steps": list(applied_steps),
            "migration_manifest_sha256": catalog.manifest_digest,
            "watermarks": spec["watermarks"],
            "integrity_check": "ok",
            "foreign_key_check": "ok",
            "offline_only": True,
            "activation_performed": False,
        }
        meta_path = staging / "backup.json"
        cd.write_json_exclusive(meta_path, meta)
        cd.fsync_file(meta_path)
        cd.fsync_dir(staging)
        staged_verify = _verify_target_backup_dir(
            ws, staging, catalog, spec, start_version
        )
        if not staged_verify["ok"]:
            raise CompatDrillError("staged v25 backup verification failed")
        if os.path.lexists(final_dir):
            raise md.SafetyBoundaryError(f"refusing to overwrite existing backup target: {name}")
        final_stat = os.lstat(staging)
        os.rename(staging, final_dir)
        staging = None
        cd.fsync_dir(ws.backup_root)
        published = verify_target_backup(ws, name, catalog, spec, start_version)
        if not published["ok"]:
            try:
                st = os.lstat(final_dir)
                if (st.st_dev, st.st_ino) == (final_stat.st_dev, final_stat.st_ino):
                    cd.remove_path(final_dir)
            except OSError:
                pass
            raise CompatDrillError("published v25 backup verification failed")
        if cd.sha256_file(target) != target_sha_before:
            raise CompatDrillError("migrated target changed during v25 backup")
        return {
            "backup_name": name,
            "sha256": published["metadata"]["sha256"],
            "size_bytes": published["metadata"]["database_size_bytes"],
            "sqlite_user_version": md.TARGET_VERSION,
            "schema_fingerprint": published["metadata"]["schema_fingerprint"],
            "legacy_source_version": start_version,
            "applied_steps": list(applied_steps),
            "target_unchanged": True,
        }
    except BaseException:
        _remove_staging_dir(staging)
        raise


def _verify_target_backup_dir(
    ws: md.Workspace,
    backup_dir: Path,
    catalog: md.MigrationCatalog,
    spec: dict[str, Any],
    start_version: int,
) -> dict[str, Any]:
    errors: list[str] = []
    if not backup_dir.is_dir() or os.path.islink(backup_dir):
        return {"ok": False, "errors": ["backup directory missing or unsafe"], "metadata": None, "facts": None}
    entries = {entry.name: entry for entry in backup_dir.iterdir()}
    expected_names = {"backup.sqlite3", "backup.json"}
    if set(entries) != expected_names:
        errors.append("backup directory entries mismatch")
    meta: dict[str, Any] | None = None
    meta_path = entries.get("backup.json")
    if meta_path is not None:
        try:
            st = os.lstat(meta_path)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise md.SafetyBoundaryError("backup metadata unsafe")
            parsed = cd.strict_json_loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(parsed, dict) or set(parsed) != TARGET_BACKUP_META_KEYS:
                errors.append("backup metadata fields invalid")
            else:
                meta = parsed
        except (OSError, UnicodeDecodeError, ValueError, md.MigrationDrillError) as exc:
            errors.append(f"backup metadata unreadable: {type(exc).__name__}")
    facts: dict[str, Any] | None = None
    db_path = entries.get("backup.sqlite3")
    if db_path is not None:
        try:
            st = os.lstat(db_path)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise md.SafetyBoundaryError("backup database unsafe")
        except (OSError, md.MigrationDrillError):
            errors.append("backup database unsafe")
            db_path = None
    if meta is not None:
        if (
            meta.get("format") != COMPAT_BACKUP_FORMAT
            or not cd.is_int(meta.get("format_version"))
            or meta.get("format_version") != COMPAT_BACKUP_VERSION
            or meta.get("synthetic_only") is not True
            or meta.get("workspace_id") != ws.workspace_id
            or meta.get("nonce") != ws.nonce
            or meta.get("database_file") != "backup.sqlite3"
            or meta.get("digest_algorithm") != "sha256"
            or not isinstance(meta.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", meta["sha256"])
            or not cd.is_int(meta.get("database_size_bytes"))
            or meta["database_size_bytes"] <= 0
            or not cd.is_int(meta.get("sqlite_user_version"))
            or meta["sqlite_user_version"] != md.TARGET_VERSION
            or not cd.is_int(meta.get("legacy_source_version"))
            or meta["legacy_source_version"] != start_version
            or not isinstance(meta.get("legacy_snapshot_sha256"), str)
            or meta["legacy_snapshot_sha256"] != spec["legacy_snapshot_sha256"]
            or meta.get("migration_manifest_sha256") != catalog.manifest_digest
            or not _strict_json_equal(meta.get("watermarks"), spec["watermarks"])
            or meta.get("integrity_check") != "ok"
            or meta.get("foreign_key_check") != "ok"
            or meta.get("offline_only") is not True
            or meta.get("activation_performed") is not False
            or not isinstance(meta.get("created_at"), str)
            or not isinstance(meta.get("applied_steps"), list)
            or any(not cd.is_int(n) for n in meta["applied_steps"])
            or meta["applied_steps"] != _expected_steps(start_version)
            or not isinstance(meta.get("schema_fingerprint"), str)
        ):
            errors.append("backup metadata values invalid")
    if db_path is not None and meta is not None and not errors:
        try:
            if (
                db_path.stat().st_size != meta["database_size_bytes"]
                or cd.sha256_file(db_path) != meta["sha256"]
            ):
                errors.append("backup database hash/size mismatch")
            else:
                facts = md.inspect_database_file(
                    ws, db_path, catalog, spec, md.TARGET_VERSION
                )
                if facts["schema_fingerprint"] != meta["schema_fingerprint"]:
                    errors.append("backup schema fingerprint mismatch")
        except (OSError, md.MigrationDrillError) as exc:
            errors.append(f"backup database verification failed: {type(exc).__name__}")
    return {
        "ok": not errors,
        "errors": errors,
        "metadata": meta,
        "facts": facts,
    }


def verify_target_backup(
    ws: md.Workspace,
    name: str,
    catalog: md.MigrationCatalog,
    spec: dict[str, Any],
    start_version: int,
) -> dict[str, Any]:
    backup_dir = _target_backup_dir(ws, name)
    return _verify_target_backup_dir(ws, backup_dir, catalog, spec, start_version)


def restore_target_backup(
    ws: md.Workspace,
    backup_name: str,
    restore_name: str,
    catalog: md.MigrationCatalog,
    spec: dict[str, Any],
    start_version: int,
) -> dict[str, Any]:
    """独立重开恢复迁移后的 v25 备份到隔离新文件（拒绝覆盖）。"""
    _safe_name(restore_name)
    verified = verify_target_backup(ws, backup_name, catalog, spec, start_version)
    if not verified["ok"] or verified["metadata"] is None:
        raise CompatDrillError("v25 backup verification failed before restore")
    meta = verified["metadata"]
    backup_dir = ws.backup_root / backup_name
    backup_db = backup_dir / "backup.sqlite3"
    backup_tree_before = md._tree_snapshot(backup_dir)
    restore_path = md._guard_publish_target(
        ws, ws.restore_root, ws.restore_root / f"{restore_name}.sqlite3"
    )
    staging: Path | None = ws.restore_root / (
        f"{STAGING_PREFIX}restore-{os.getpid()}-{time.monotonic_ns()}.sqlite3"
    )
    published = False
    published_identity: tuple[int, int] | None = None
    try:
        _copy_file_verified(
            backup_db,
            staging,
            expected_sha=meta["sha256"],
            expected_size=meta["database_size_bytes"],
        )
        md.inspect_database_file(ws, staging, catalog, spec, md.TARGET_VERSION)
        md._guard_publish_target(
            ws, ws.restore_root, ws.restore_root / f"{restore_name}.sqlite3"
        )
        staging_stat = os.lstat(staging)
        try:
            cd.publish_hardlink_no_overwrite(staging, restore_path)
        except FileExistsError as exc:
            raise md.SafetyBoundaryError(
                f"refusing to overwrite existing restore target: {restore_path.name}"
            ) from exc
        published = True
        published_identity = (staging_stat.st_dev, staging_stat.st_ino)
        os.unlink(staging)
        cd.fsync_dir(ws.restore_root)
        post = md.inspect_database_file(
            ws, restore_path, catalog, spec, md.TARGET_VERSION
        )
        restored_sha = cd.sha256_file(restore_path)
        if restored_sha != meta["sha256"]:
            raise CompatDrillError("restored v25 file hash mismatch")
        if md._tree_snapshot(backup_dir) != backup_tree_before:
            raise CompatDrillError("v25 backup changed during restore")
        return {
            "restore_name": restore_path.name,
            "sha256": restored_sha,
            "sqlite_user_version": md.TARGET_VERSION,
            "schema_fingerprint": post["schema_fingerprint"],
            "legacy_snapshot_sha256": post["legacy_snapshot_sha256"],
            "integrity_check": post["integrity_check"],
            "foreign_key_check": post["foreign_key_check"],
            "backup_unchanged": True,
        }
    except BaseException:
        if published and os.path.lexists(restore_path) and not os.path.islink(restore_path):
            try:
                st = os.lstat(restore_path)
                if published_identity == (st.st_dev, st.st_ino):
                    os.unlink(restore_path)
                    cd.fsync_dir(ws.restore_root)
            except OSError:
                pass
        if os.path.lexists(staging):
            cd.remove_path(staging)
        raise


def _table_columns_digest(conn: sqlite3.Connection, tables: list[str]) -> str:
    payload = []
    for table in tables:
        cols = [
            [row[1], str(row[2]), int(row[3]), int(row[5])]
            for row in conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        ]
        payload.append([table, cols])
    return cd.sha256_bytes(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )


def _business_data_digest(conn: sqlite3.Connection, tables: list[str]) -> tuple[str, int]:
    digest = hashlib.sha256()
    total_rows = 0
    for table in tables:
        info = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        cols = [str(row[1]) for row in info]
        pk_cols = [str(row[1]) for row in sorted(info, key=lambda r: r[5]) if int(row[5]) > 0]
        order_cols = pk_cols if pk_cols else cols
        order_sql = ",".join(f'"{col}"' for col in order_cols)
        rows = conn.execute(f'SELECT * FROM "{table}" ORDER BY {order_sql}').fetchall()
        digest.update(
            json.dumps(
                [table, cols],
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        digest.update(b"\n")
        for row in rows:
            digest.update(
                json.dumps(
                    [md._encode_sql_value(value) for value in row],
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            digest.update(b"\n")
            total_rows += 1
    return digest.hexdigest(), total_rows


def _semantic_snapshot(
    ws: md.Workspace,
    db_path: Path,
    catalog: md.MigrationCatalog,
    spec: dict[str, Any],
    start_version: int,
) -> dict[str, Any]:
    facts = md.inspect_database_file(ws, db_path, catalog, spec, md.TARGET_VERSION)
    conn = cd.connect_readonly(db_path, timeout=md.SQLITE_TIMEOUT_SECONDS)
    try:
        tables = [
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        table_columns_sha = _table_columns_digest(conn, tables)
        business_sha, total_rows = _business_data_digest(conn, tables)
        tombstones = [
            list(row)
            for row in conn.execute(
                "SELECT owner_id,character_id,memory_id,review_id,created_at "
                "FROM memory_tombstones ORDER BY owner_id,character_id,memory_id"
            ).fetchall()
        ]
        suppressed = [
            list(row)
            for row in conn.execute(
                "SELECT owner_id,character_id,evidence_id,tombstone_seq "
                "FROM memory_suppressed_sources ORDER BY owner_id,character_id,evidence_id"
            ).fetchall()
        ]
        invalidations = [
            list(row)
            for row in conn.execute(
                "SELECT owner_id,character_id,memory_id,version,reason,created_at "
                "FROM memory_invalidations ORDER BY owner_id,character_id,memory_id,version"
            ).fetchall()
        ]
        revocation_rows = [
            list(row)
            for row in conn.execute(
                "SELECT permission_id,owner_id,status,version FROM perception_grants "
                "ORDER BY permission_id"
            ).fetchall()
        ]
        withdrawn_rows = [
            list(row)
            for row in conn.execute(
                "SELECT id,withdrawn_at FROM conversation_turns ORDER BY id"
            ).fetchall()
        ]
        setting_cols = [
            list(row)
            for row in conn.execute("PRAGMA table_info(proactive_settings)").fetchall()
        ]
        pacing_col = next((row for row in setting_cols if row[1] == "adaptive_pacing"), None)
        pacing_row = conn.execute(
            "SELECT adaptive_pacing FROM proactive_settings WHERE owner_id=? "
            "AND character_id=?",
            (spec["owner_id"], spec["character_id"]),
        ).fetchone()
        if pacing_row is None or pacing_col is None:
            raise CompatDrillError("adaptive_pacing column/row missing")
        adaptive_pacing_value = int(pacing_row[0])
        adaptive_default = str(pacing_col[4]) if pacing_col[4] is not None else None
        new_tables_counts = {
            table: int(conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
            for table in ("local_auto_followup_plans", "local_auto_followup_items")
        }
        expected_pacing = 0 if start_version == 23 else int(spec["adaptive_pacing_existing"])
        return {
            "target_version": facts["sqlite_user_version"],
            "schema_fingerprint": facts["schema_fingerprint"],
            "legacy_snapshot_sha256": facts["legacy_snapshot_sha256"],
            "integrity_check": facts["integrity_check"],
            "foreign_key_check": facts["foreign_key_check"],
            "table_count": len(tables),
            "table_columns_sha256": table_columns_sha,
            "business_data_sha256": business_sha,
            "total_rows": total_rows,
            "tombstones": {
                "row_count": len(tombstones),
                "suppressed_source_count": len(suppressed),
                "invalidation_count": len(invalidations),
                "sha256": cd.sha256_bytes(
                    json.dumps(
                        [tombstones, suppressed, invalidations],
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ).encode("utf-8")
                ),
                "tombstone_seq": int(spec["tombstone_seq"]),
            },
            "revocations": {
                "row_count": len(revocation_rows),
                "sha256": cd.sha256_bytes(
                    json.dumps(
                        revocation_rows, ensure_ascii=False, separators=(",", ":")
                    ).encode("utf-8")
                ),
                "revoked_grant_version": int(
                    spec["watermarks"]["revoked_grant_version"]
                ),
            },
            "withdrawn_at": {
                "sha256": cd.sha256_bytes(
                    json.dumps(
                        withdrawn_rows, ensure_ascii=False, separators=(",", ":")
                    ).encode("utf-8")
                ),
                "expected_withdrawn_at": int(spec["watermarks"]["withdrawn_at"]),
            },
            "watermarks": dict(spec["watermarks"]),
            "new_column_defaults": {
                "column": "proactive_settings.adaptive_pacing",
                "sql_default": adaptive_default,
                "value": adaptive_pacing_value,
                "expected_value": expected_pacing,
                "matches_expected": adaptive_pacing_value == expected_pacing,
                "new_v25_tables_empty": all(v == 0 for v in new_tables_counts.values()),
                "new_v25_table_counts": new_tables_counts,
            },
        }
    finally:
        conn.close()


def _idempotence_check(
    ws: md.Workspace,
    source_path: Path,
    catalog: md.MigrationCatalog,
    spec: dict[str, Any],
    start_version: int,
) -> dict[str, Any]:
    source = md._guard_workspace_file(ws, source_path, "v25 restore for idempotence")
    staging: Path | None = Path(
        tempfile.mkdtemp(prefix=STAGING_PREFIX + "idem-", dir=str(ws.work_root))
    )
    try:
        working = staging / "working.sqlite3"
        _online_copy(source, working)
        before = _semantic_snapshot(ws, working, catalog, spec, start_version)
        conn = sqlite3.connect(
            str(working), isolation_level=None, timeout=md.SQLITE_TIMEOUT_SECONDS
        )
        try:
            applied = md.apply_migration_chain(conn, catalog)
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            fk = conn.execute("PRAGMA foreign_key_check").fetchall()
            integrity = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
        finally:
            conn.close()
        after = _semantic_snapshot(ws, working, catalog, spec, start_version)
        return {
            "applied_steps": applied,
            "sqlite_user_version": version,
            "business_data_digest_unchanged": before["business_data_sha256"]
            == after["business_data_sha256"],
            "schema_digest_unchanged": before["schema_fingerprint"]
            == after["schema_fingerprint"],
            "integrity_check": "ok" if integrity == ["ok"] else "failed",
            "foreign_key_check": "ok" if not fk else "failed",
        }
    finally:
        _remove_staging_dir(staging)


def _child_roundtrip_json(
    root: str,
    start_version: int,
    legacy_backup: str,
    restored_name: str,
    migrated_name: str,
    v25_backup_name: str,
    v25_restore_name: str,
    repeated_restore_name: str,
    repeated_migrate_name: str,
) -> dict[str, Any]:
    ws = md.Workspace.open(root)
    catalog = md.load_migration_catalog()
    spec = md.load_fixture_spec(ws)
    if os.path.lexists(ws.source_path):
        raise CompatDrillError("child handoff expects original source unavailable")
    old_restore = md.restore_from_backup(ws, legacy_backup, restored_name, catalog)
    old_path = ws.restore_root / f"{restored_name}.sqlite3"
    migrated = migrate_restored_product(
        ws, old_path, start_version, migrated_name, catalog, spec
    )
    migrated_path = ws.target_root / f"{migrated_name}.sqlite3"
    target_backup = create_target_backup(
        ws,
        v25_backup_name,
        migrated_path,
        start_version,
        catalog,
        spec,
        migrated["applied_steps"],
    )
    v25_restored = restore_target_backup(
        ws, v25_backup_name, v25_restore_name, catalog, spec, start_version
    )
    idem = _idempotence_check(
        ws, ws.restore_root / f"{v25_restore_name}.sqlite3", catalog, spec, start_version
    )
    repeated_old = md.restore_from_backup(
        ws, legacy_backup, repeated_restore_name, catalog
    )
    repeated_migrated = migrate_restored_product(
        ws,
        ws.restore_root / f"{repeated_restore_name}.sqlite3",
        start_version,
        repeated_migrate_name,
        catalog,
        spec,
    )
    return {
        "ok": True,
        "python_version": platform.python_version(),
        "sqlite_version": sqlite3.sqlite_version,
        "start_version": start_version,
        "old_restore_sha256": old_restore["sha256"],
        "migration_applied_steps": migrated["applied_steps"],
        "migrated_target_sha256": migrated["target_sha256"],
        "target_backup_sha256": target_backup["sha256"],
        "v25_restore_sha256": v25_restored["sha256"],
        "idempotence": idem,
        "repeated_old_restore_sha256": repeated_old["sha256"],
        "repeated_migrated_target_sha256": repeated_migrated["target_sha256"],
    }


def _run_cross_python_child(
    ws: md.Workspace,
    start_version: int,
    names: dict[str, str],
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    distinct = find_distinct_python()
    parent = {
        "available": distinct is not None,
        "handoff_performed": False,
        "parent_python_version": CURRENT_PYTHON_VERSION,
        "parent_sqlite_version": CURRENT_SQLITE_VERSION,
        "child_python_version": None,
        "child_sqlite_version": None,
        "python_versions_differ": False,
        "sqlite_versions_differ": False,
        "child_exit_code": None,
        "child_python_probe_version": None,
    }
    if distinct is None:
        return None, parent
    path, probed = distinct
    parent["child_python_probe_version"] = probed["python_version"]
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    argv = [
        path,
        "-B",
        "-W",
        "error",
        "-c",
        _CHILD_CODE,
        str(HERE),
        str(ws.root),
        str(start_version),
        names["legacy_backup"],
        names["restored"],
        names["migrated"],
        names["v25_backup"],
        names["v25_restore"],
        names["repeat_restore"],
        names["repeat_migrate"],
    ]
    try:
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=CHILD_TIMEOUT_SECONDS,
            env=env,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CompatDrillError(
            f"cross-python child execution failed: {type(exc).__name__}"
        ) from exc
    parent["child_exit_code"] = proc.returncode
    if proc.returncode != 0:
        raise CompatDrillError(f"cross-python child exited nonzero: {proc.returncode}")
    try:
        child = cd.strict_json_loads(proc.stdout)
    except (ValueError, TypeError, RecursionError) as exc:
        raise CompatDrillError("cross-python child returned invalid JSON") from exc
    if not isinstance(child, dict) or child.get("ok") is not True:
        raise CompatDrillError("cross-python child reported failure")
    parent["handoff_performed"] = True
    parent["child_python_version"] = str(child["python_version"])
    parent["child_sqlite_version"] = str(child["sqlite_version"])
    parent["python_versions_differ"] = (
        str(parent["parent_python_version"]).split(".")[:2]
        != str(parent["child_python_version"]).split(".")[:2]
    )
    parent["sqlite_versions_differ"] = (
        str(parent["parent_sqlite_version"]) != str(parent["child_sqlite_version"])
    )
    return child, parent


def _roundtrip_case(
    start_version: int,
    catalog: md.MigrationCatalog,
    *,
    cross_python: bool = True,
) -> dict[str, Any]:
    ws = md.Workspace.create()
    names = {
        "legacy_backup": f"legacy-v{start_version}",
        "restored": f"restored-v{start_version}",
        "migrated": f"migrated-v{start_version}",
        "v25_backup": f"v25-backup-v{start_version}",
        "v25_restore": f"v25-restore-v{start_version}",
        "repeat_restore": f"restored-again-v{start_version}",
        "repeat_migrate": f"migrated-again-v{start_version}",
    }
    result: dict[str, Any] = {}
    try:
        spec = md.create_legacy_fixture(ws, start_version, catalog)
        preflight = md.check_preconditions(ws, catalog)
        legacy_meta = md.create_verified_backup(
            ws, names["legacy_backup"], catalog
        )
        legacy_check = md.verify_backup(ws, names["legacy_backup"], catalog)
        if not legacy_check.ok:
            raise CompatDrillError("legacy backup verification failed")
        legacy_backup_dir = ws.backup_root / names["legacy_backup"]
        legacy_tree_before = md._tree_snapshot(legacy_backup_dir)
        legacy_sha = cd.sha256_file(legacy_backup_dir / "backup.sqlite3")
        source_sha = cd.sha256_file(ws.source_path)
        fixture_sha = cd.sha256_file(ws.fixture_path)
        os.unlink(ws.source_path)
        cd.fsync_dir(ws.source_path.parent)
        if os.path.lexists(ws.source_path):
            raise CompatDrillError("failed to simulate unavailable original source")
        child_info, cross_info = (None, None)
        if cross_python:
            child_info, cross_info = _run_cross_python_child(ws, start_version, names)
        if child_info is None:
            child_info = _child_roundtrip_json(
                str(ws.root),
                start_version,
                names["legacy_backup"],
                names["restored"],
                names["migrated"],
                names["v25_backup"],
                names["v25_restore"],
                names["repeat_restore"],
                names["repeat_migrate"],
            )
            cross_info = {
                "available": False,
                "handoff_performed": False,
                "parent_python_version": CURRENT_PYTHON_VERSION,
                "parent_sqlite_version": CURRENT_SQLITE_VERSION,
                "child_python_version": CURRENT_PYTHON_VERSION,
                "child_sqlite_version": CURRENT_SQLITE_VERSION,
                "python_versions_differ": False,
                "sqlite_versions_differ": False,
                "child_exit_code": None,
                "child_python_probe_version": None,
                "same_process_fallback": True,
            }
        old_restore_path = ws.restore_root / f"{names['restored']}.sqlite3"
        migrated_path = ws.target_root / f"{names['migrated']}.sqlite3"
        v25_restore_path = ws.restore_root / f"{names['v25_restore']}.sqlite3"
        repeated_old_path = ws.restore_root / f"{names['repeat_restore']}.sqlite3"
        repeated_migrated_path = ws.target_root / f"{names['repeat_migrate']}.sqlite3"
        source_unavailable = not os.path.lexists(ws.source_path)
        restored_facts = md.inspect_database_file(
            ws, old_restore_path, catalog, spec, start_version
        )
        old_restore_sha = cd.sha256_file(old_restore_path)
        migrated_facts = md.inspect_database_file(
            ws, migrated_path, catalog, spec, md.TARGET_VERSION
        )
        migrated_snapshot = _semantic_snapshot(
            ws, migrated_path, catalog, spec, start_version
        )
        target_backup_check = verify_target_backup(
            ws, names["v25_backup"], catalog, spec, start_version
        )
        v25_restored_facts = md.inspect_database_file(
            ws, v25_restore_path, catalog, spec, md.TARGET_VERSION
        )
        v25_restored_snapshot = _semantic_snapshot(
            ws, v25_restore_path, catalog, spec, start_version
        )
        repeated_old_facts = md.inspect_database_file(
            ws, repeated_old_path, catalog, spec, start_version
        )
        repeated_old_sha = cd.sha256_file(repeated_old_path)
        repeated_migrated_facts = md.inspect_database_file(
            ws, repeated_migrated_path, catalog, spec, md.TARGET_VERSION
        )
        repeated_migrated_snapshot = _semantic_snapshot(
            ws, repeated_migrated_path, catalog, spec, start_version
        )
        idem = _idempotence_check(
            ws, v25_restore_path, catalog, spec, start_version
        )
        legacy_check_after = md.verify_backup(ws, names["legacy_backup"], catalog)
        comparisons = {
            "legacy_backup_verified": bool(legacy_check_after.ok),
            "legacy_backup_unchanged": md._tree_snapshot(legacy_backup_dir)
            == legacy_tree_before
            and cd.sha256_file(legacy_backup_dir / "backup.sqlite3") == legacy_sha,
            "fixture_spec_unchanged": cd.sha256_file(ws.fixture_path) == fixture_sha,
            "source_unavailable": source_unavailable,
            "old_restore_version_matches": restored_facts["sqlite_user_version"]
            == start_version,
            "old_restore_sha_matches_backup": old_restore_sha
            == legacy_meta["sha256"],
            "migrated_target_version_25": migrated_facts["sqlite_user_version"] == 25,
            "target_backup_verified": bool(target_backup_check["ok"]),
            "v25_restore_version_25": v25_restored_facts["sqlite_user_version"] == 25,
            "schema_equal": migrated_snapshot["schema_fingerprint"]
            == v25_restored_snapshot["schema_fingerprint"],
            "table_columns_equal": migrated_snapshot["table_columns_sha256"]
            == v25_restored_snapshot["table_columns_sha256"],
            "business_data_equal": migrated_snapshot["business_data_sha256"]
            == v25_restored_snapshot["business_data_sha256"],
            "legacy_snapshot_equal": migrated_snapshot["legacy_snapshot_sha256"]
            == spec["legacy_snapshot_sha256"],
            "tombstones_equal": migrated_snapshot["tombstones"]
            == v25_restored_snapshot["tombstones"]
            and migrated_snapshot["tombstones"]["sha256"]
            == v25_restored_snapshot["tombstones"]["sha256"]
            and migrated_snapshot["tombstones"]["row_count"] >= 1,
            "revocations_equal": migrated_snapshot["revocations"]
            == v25_restored_snapshot["revocations"]
            and migrated_snapshot["revocations"]["sha256"]
            == v25_restored_snapshot["revocations"]["sha256"]
            and migrated_snapshot["revocations"]["revoked_grant_version"]
            == int(spec["watermarks"]["revoked_grant_version"]),
            "withdrawn_at_equal": migrated_snapshot["withdrawn_at"]
            == v25_restored_snapshot["withdrawn_at"]
            and migrated_snapshot["withdrawn_at"]["sha256"]
            == v25_restored_snapshot["withdrawn_at"]["sha256"],
            "watermarks_equal": migrated_snapshot["watermarks"]
            == v25_restored_snapshot["watermarks"]
            == spec["watermarks"],
            "new_column_defaults_equal": migrated_snapshot["new_column_defaults"]
            == v25_restored_snapshot["new_column_defaults"]
            and migrated_snapshot["new_column_defaults"]["matches_expected"]
            and migrated_snapshot["new_column_defaults"]["new_v25_tables_empty"],
            "idempotent_noop": idem["applied_steps"] == []
            and idem["sqlite_user_version"] == 25
            and idem["business_data_digest_unchanged"]
            and idem["schema_digest_unchanged"]
            and idem["integrity_check"] == "ok"
            and idem["foreign_key_check"] == "ok",
            "old_restore_repeat_verified": repeated_old_facts["sqlite_user_version"]
            == start_version
            and repeated_old_sha == legacy_meta["sha256"],
            "repeated_migration_snapshot_equal": repeated_migrated_facts[
                "sqlite_user_version"
            ] == 25
            and repeated_migrated_snapshot == migrated_snapshot,
        }
        if not all(comparisons.values()):
            failed = [name for name, ok in comparisons.items() if not ok]
            raise CompatDrillError(
                "compatibility roundtrip invariants failed: " + ",".join(failed)
            )
        offline_guard = {
            "source_database_unavailable": True,
            "offline_validation_only": True,
            "latest_deletion_revocation_authority_verified": False,
            "activation_allowed": False,
            "activation_performed": False,
            "no_activation": True,
            "unsupported_without_authority": True,
            "authority_status": "unsupported_without_live_authority",
            "activation_blocked_reason": (
                "offline restore cannot verify latest deletion/revocation authority; "
                "activation is forbidden"
            ),
            "real_business_activation": False,
        }
        result = {
            "passed": True,
            "start_version": start_version,
            "target_version": md.TARGET_VERSION,
            "preflight_source_version": preflight.source_version,
            "legacy_backup_name": names["legacy_backup"],
            "migration_applied_steps": [
                int(number) for number in child_info["migration_applied_steps"]
            ],
            "migration_applied_step_hashes": [
                {"number": number, "sha256": catalog.step(number).sha256}
                for number in child_info["migration_applied_steps"]
            ],
            "comparisons": comparisons,
            "target_backup_metadata": {
                "format": target_backup_check["metadata"]["format"],
                "format_version": target_backup_check["metadata"]["format_version"],
                "sqlite_user_version": target_backup_check["metadata"][
                    "sqlite_user_version"
                ],
                "sha256": target_backup_check["metadata"]["sha256"],
                "size_bytes": target_backup_check["metadata"]["database_size_bytes"],
            },
            "snapshot_summary": {
                "table_count": migrated_snapshot["table_count"],
                "total_rows": migrated_snapshot["total_rows"],
                "schema_fingerprint": migrated_snapshot["schema_fingerprint"],
                "table_columns_sha256": migrated_snapshot["table_columns_sha256"],
                "business_data_sha256": migrated_snapshot["business_data_sha256"],
                "legacy_snapshot_sha256": migrated_snapshot["legacy_snapshot_sha256"],
                "tombstones": migrated_snapshot["tombstones"],
                "revocations": migrated_snapshot["revocations"],
                "withdrawn_at": migrated_snapshot["withdrawn_at"],
                "new_column_defaults": migrated_snapshot["new_column_defaults"],
                "watermarks": migrated_snapshot["watermarks"],
            },
            "idempotence": idem,
            "offline_activation_guard": offline_guard,
            "cross_python": cross_info,
        }
    finally:
        ws.cleanup()
    result["workspace_removed"] = not os.path.lexists(ws.root)
    return result


def _raises(exc_types: tuple[type[BaseException], ...], fn: Callable[[], Any]) -> bool:
    try:
        fn()
    except exc_types:
        return True
    return False


def run_rejections(catalog: md.MigrationCatalog) -> dict[str, Any]:
    ws = md.Workspace.create()
    ws_b = md.Workspace.create()
    ws_c = md.Workspace.create()
    result: dict[str, Any] = {}
    try:
        spec_a = md.create_legacy_fixture(ws, 23, catalog)
        md.create_verified_backup(ws, "legacy-v23", catalog)
        legacy_tree = md._tree_snapshot(ws.backup_root / "legacy-v23")
        os.unlink(ws.source_path)
        cd.fsync_dir(ws.source_path.parent)

        spec_b = md.create_legacy_fixture(ws_b, 23, catalog)
        md.create_verified_backup(ws_b, "own-v23", catalog)
        shutil.copytree(
            ws.backup_root / "legacy-v23", ws_b.backup_root / "stranger"
        )
        cross_workspace_rejected = not md.verify_backup(ws_b, "stranger", catalog).ok

        shutil.copytree(ws_b.backup_root / "own-v23", ws_b.backup_root / "mislabel")
        meta_path = ws_b.backup_root / "mislabel" / "backup.json"
        meta = cd.strict_json_loads(meta_path.read_text(encoding="utf-8"))
        meta["sqlite_user_version"] = 24
        meta_path.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        version_mislabel_rejected = not md.verify_backup(
            ws_b, "mislabel", catalog
        ).ok

        shutil.copytree(ws_b.backup_root / "own-v23", ws_b.backup_root / "corrupt")
        corrupt_db = ws_b.backup_root / "corrupt" / "backup.sqlite3"
        raw = bytearray(corrupt_db.read_bytes())
        raw[len(raw) // 2] ^= 0xFF
        corrupt_db.write_bytes(bytes(raw))
        corrupt_backup_rejected = not md.verify_backup(ws_b, "corrupt", catalog).ok

        shutil.copytree(ws_b.backup_root / "own-v23", ws_b.backup_root / "missingmeta")
        (ws_b.backup_root / "missingmeta" / "backup.json").unlink()
        missing_metadata_rejected = not md.verify_backup(
            ws_b, "missingmeta", catalog
        ).ok

        future_path = ws_b.work_root / "future.sqlite3"
        shutil.copyfile(ws_b.source_path, future_path)
        conn = sqlite3.connect(str(future_path), isolation_level=None)
        try:
            conn.execute("PRAGMA user_version=26")
        finally:
            conn.close()

        def _future_migrate():
            conn2 = sqlite3.connect(str(future_path), isolation_level=None)
            try:
                md.apply_migration_chain(conn2, catalog)
            finally:
                conn2.close()

        future_version_rejected = _raises(
            (md.UnsupportedVersionError,), _future_migrate
        )

        spec_c = md.create_legacy_fixture(ws_c, 25, catalog)
        v25_exp = md.inspect_database_file(
            ws_c, ws_c.source_path, catalog, spec_c, md.TARGET_VERSION
        )
        downgrade_label_path = ws_c.work_root / "labeled-v23.sqlite3"
        shutil.copyfile(ws_c.source_path, downgrade_label_path)
        conn = sqlite3.connect(str(downgrade_label_path), isolation_level=None)
        try:
            conn.execute("PRAGMA user_version=23")
        finally:
            conn.close()

        def _inspect_labeled_v23():
            md.inspect_database_file(
                ws_c, downgrade_label_path, catalog, spec_c, 23
            )

        downgrade_label_rejected = _raises(
            (md.DatabaseVerificationError, md.IncompatibleSchemaError),
            _inspect_labeled_v23,
        )

        idem_path = ws_c.work_root / "v25-idem.sqlite3"
        shutil.copyfile(ws_c.source_path, idem_path)
        conn = sqlite3.connect(str(idem_path), isolation_level=None)
        try:
            applied = md.apply_migration_chain(conn, catalog)
            version_after = int(conn.execute("PRAGMA user_version").fetchone()[0])
        finally:
            conn.close()
        no_downgrade = applied == [] and version_after == 25

        tomb_path = ws_c.work_root / "rollback-tombstone.sqlite3"
        shutil.copyfile(ws_c.source_path, tomb_path)
        conn = sqlite3.connect(str(tomb_path), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute("DELETE FROM memory_tombstones")
            conn.commit()
        finally:
            conn.close()

        def _inspect_tombstone_rollback():
            md.inspect_database_file(
                ws_c, tomb_path, catalog, spec_c, md.TARGET_VERSION
            )

        tombstone_rollback_rejected = _raises(
            (md.DatabaseVerificationError, md.IncompatibleSchemaError),
            _inspect_tombstone_rollback,
        )

        rev_path = ws_c.work_root / "rollback-revocation.sqlite3"
        shutil.copyfile(ws_c.source_path, rev_path)
        conn = sqlite3.connect(str(rev_path), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute(
                "UPDATE perception_grants SET version=2 WHERE status='revoked'"
            )
            conn.commit()
        finally:
            conn.close()

        def _inspect_revocation_rollback():
            md.inspect_database_file(
                ws_c, rev_path, catalog, spec_c, md.TARGET_VERSION
            )

        revocation_rollback_rejected = _raises(
            (md.DatabaseVerificationError, md.IncompatibleSchemaError),
            _inspect_revocation_rollback,
        )

        restored = md.restore_from_backup(ws, "legacy-v23", "existing", catalog)
        existing_path = ws.restore_root / "existing.sqlite3"
        existing_sha = cd.sha256_file(existing_path)
        overwrite_restore_rejected = _raises(
            (md.SafetyBoundaryError,),
            lambda: md.restore_from_backup(
                ws, "legacy-v23", "existing", catalog
            ),
        ) and cd.sha256_file(existing_path) == existing_sha
        migrated = migrate_restored_product(
            ws, existing_path, 23, "existing-target", catalog, spec_a
        )
        target_path = ws.target_root / "existing-target.sqlite3"
        target_sha = cd.sha256_file(target_path)
        overwrite_target_rejected = _raises(
            (md.SafetyBoundaryError,),
            lambda: migrate_restored_product(
                ws, existing_path, 23, "existing-target", catalog, spec_a
            ),
        ) and cd.sha256_file(target_path) == target_sha
        checks = {
            "future_version_rejected": future_version_rejected,
            "version_mislabel_rejected": version_mislabel_rejected,
            "corrupt_backup_rejected": corrupt_backup_rejected,
            "missing_metadata_rejected": missing_metadata_rejected,
            "cross_workspace_backup_rejected": cross_workspace_rejected,
            "tombstone_rollback_rejected": tombstone_rollback_rejected,
            "revocation_rollback_rejected": revocation_rollback_rejected,
            "downgrade_rejected": bool(
                downgrade_label_rejected and no_downgrade
            ),
            "overwrite_restore_rejected": overwrite_restore_rejected,
            "overwrite_migration_target_rejected": overwrite_target_rejected,
            "legacy_backup_unchanged": md._tree_snapshot(
                ws.backup_root / "legacy-v23"
            )
            == legacy_tree,
        }
        result = {
            "passed": all(checks.values()),
            "checks": checks,
            "old_version_still_restorable": bool(
                restored["source_version"] == 23
                and migrated["applied_steps"] == [24, 25]
                and v25_exp["sqlite_user_version"] == 25
            ),
            "fixture_b_version": spec_b["start_version"],
        }
    finally:
        for item in (ws, ws_b, ws_c):
            item.cleanup()
        if result:
            result["workspaces_removed"] = all(
                not os.path.lexists(item.root) for item in (ws, ws_b, ws_c)
            )
            result["workspace_removal_scope"] = "own_workspaces_only"
    return result


def run_interruption_retry(catalog: md.MigrationCatalog) -> dict[str, Any]:
    ws = md.Workspace.create()
    result: dict[str, Any] = {}
    try:
        spec = md.create_legacy_fixture(ws, 23, catalog)
        md.create_verified_backup(ws, "legacy-v23", catalog)
        legacy_tree = md._tree_snapshot(ws.backup_root / "legacy-v23")
        os.unlink(ws.source_path)
        cd.fsync_dir(ws.source_path.parent)
        md.restore_from_backup(ws, "legacy-v23", "interrupt-old", catalog)
        restored_path = ws.restore_root / "interrupt-old.sqlite3"
        restored_sha = cd.sha256_file(restored_path)
        target_name = "interrupted-target"
        target_path = ws.target_root / f"{target_name}.sqlite3"

        def hook(number: int, stage: str) -> None:
            if number == 24 and stage == "after_sql":
                raise md.MigrationInterrupted(
                    "injected compatibility migration interruption"
                )

        interrupted = _raises(
            (md.MigrationInterrupted,),
            lambda: migrate_restored_product(
                ws, restored_path, 23, target_name, catalog, spec, step_hook=hook
            ),
        )
        target_absent_after_interrupt = not os.path.lexists(target_path)
        staging_clean = not any(
            entry.name.startswith(md.STAGING_PREFIX)
            for root_dir in (ws.work_root, ws.target_root, ws.restore_root)
            for entry in root_dir.iterdir()
        )
        old_backup_verified = md.verify_backup(ws, "legacy-v23", catalog).ok
        legacy_unchanged = md._tree_snapshot(ws.backup_root / "legacy-v23") == legacy_tree
        restored_unchanged = (
            cd.sha256_file(restored_path) == restored_sha
            and md.inspect_database_file(ws, restored_path, catalog, spec, 23)[
                "sqlite_user_version"
            ]
            == 23
        )
        retry = migrate_restored_product(
            ws, restored_path, 23, target_name, catalog, spec
        )
        retry_ok = bool(
            retry["applied_steps"] == [24, 25]
            and md.inspect_database_file(
                ws, target_path, catalog, spec, md.TARGET_VERSION
            )["sqlite_user_version"]
            == 25
        )
        old_restore_again = md.restore_from_backup(
            ws, "legacy-v23", "interrupt-old-again", catalog
        )
        checks = {
            "interruption_observed": interrupted,
            "target_absent_after_interrupt": target_absent_after_interrupt,
            "staging_clean_after_interrupt": staging_clean,
            "legacy_backup_verified": old_backup_verified,
            "legacy_backup_unchanged": legacy_unchanged,
            "restored_old_unchanged": restored_unchanged,
            "retry_succeeded": retry_ok,
            "old_backup_still_restorable": bool(
                old_restore_again["source_version"] == 23
                and old_restore_again["sha256"] == restored_sha
            ),
        }
        result = {
            "passed": all(checks.values()),
            "checks": checks,
            "source_still_absent": not os.path.lexists(ws.source_path),
            "retry_applied_steps": retry["applied_steps"],
        }
    finally:
        ws.cleanup()
        if result:
            result["workspace_removed"] = not os.path.lexists(ws.root)
            result["workspace_removal_scope"] = "own_workspace_only"
    return result


def run_compat_drill() -> dict[str, Any]:
    started = time.perf_counter()
    catalog = md.load_migration_catalog()
    report: dict[str, Any] = {
        "format": REPORT_FORMAT,
        "format_version": REPORT_VERSION,
        "synthetic_only": True,
        "test_only": True,
        "status": "ok",
        "scenarios": {},
    }
    cross_handoffs: dict[str, Any] = {}
    for start_version in SUPPORTED_VERSIONS:
        scenario_name = f"v{start_version}_roundtrip"
        try:
            detail = _roundtrip_case(start_version, catalog, cross_python=True)
            report["scenarios"][scenario_name] = detail
            cross_handoffs[scenario_name] = detail["cross_python"]
        except Exception as exc:  # noqa: BLE001 - report scenario failure
            report["status"] = "failed"
            report["scenarios"][scenario_name] = {
                "passed": False,
                "start_version": start_version,
                "error_type": type(exc).__name__,
            }
    try:
        rejection = run_rejections(catalog)
        report["scenarios"]["rejections"] = rejection
        if not rejection["passed"]:
            report["status"] = "failed"
    except Exception as exc:  # noqa: BLE001
        report["status"] = "failed"
        report["scenarios"]["rejections"] = {
            "passed": False,
            "error_type": type(exc).__name__,
        }
    try:
        interruption = run_interruption_retry(catalog)
        report["scenarios"]["interruption_retry"] = interruption
        if not interruption["passed"]:
            report["status"] = "failed"
    except Exception as exc:  # noqa: BLE001
        report["status"] = "failed"
        report["scenarios"]["interruption_retry"] = {
            "passed": False,
            "error_type": type(exc).__name__,
        }
    report["cross_python_roundtrip"] = cross_handoffs
    own_checks: dict[str, bool] = {}
    for name in SCENARIO_NAMES:
        detail = report["scenarios"].get(name, {})
        if name == "rejections":
            own_checks[name] = bool(detail.get("workspaces_removed"))
        else:
            own_checks[name] = bool(detail.get("workspace_removed"))
    own_removed = (
        len(own_checks) == len(SCENARIO_NAMES) and all(own_checks.values())
    )
    report["cleanup"] = {
        "cleanup_scope": "own_case_workspaces_only",
        "own_workspaces_removed": own_removed,
        "case_workspace_checks": own_checks,
        "other_workspaces_counted_or_touched": False,
    }
    if not own_removed:
        report["status"] = "failed"
    report["duration_ms"] = round((time.perf_counter() - started) * 1000.0, 3)
    report["limits"] = [
        "synthetic_001_to_025_fixture_only_not_real_data",
        "offline_restore_cannot_verify_latest_authority_activation_forbidden",
        "cross_python_requires_python3.12_and_default_python3_installed",
    ]
    return report


def run_unit_tests() -> int:
    return cd.run_unittest_cli(
        HERE,
        "test_compat_drill.py",
        prune=md.prune_runtime_root,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "D13 跨版本备份兼容与迁移恢复联合演练：基于 D02 真实 SQL 001..025"
            " 的隔离合成链，跨 Python 版本交接与离线禁止激活校验；无外部路径参数。"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 v23/v24/v25 联合往返、拒绝与中断重试演练")
    test_parser = subparsers.add_parser("test", help="运行 D13 专项单元测试")
    test_parser.add_argument(
        "--json", action="store_true", help="输出结构化 unittest JSON（默认输出不变）"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "test":
        if getattr(args, "json", False):
            return cd.run_unittest_cli(
                HERE,
                "test_compat_drill.py",
                prune=md.prune_runtime_root,
                json_output=True,
            )
        return run_unit_tests()
    report = run_compat_drill()
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
