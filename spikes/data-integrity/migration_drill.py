#!/usr/bin/env python3
"""D02 隔离迁移演练（仅合成库 + 实际编号 SQL）。

安全边界：
- CLI 不接收任何路径参数；工作区由本工具创建在 .runtime/mig-*。
- 旧版库由本工具执行仓库实际迁移 SQL 001..025 到新建临时库后注入合成样例；
  不运行 Host/Core、不初始化业务服务、不改仓库 SQL 或应用 schema。
- 所有迁移只发生在工作区隔离副本；通过验证后才发布到 targets/ 下的新目标。
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import dataclasses
import datetime as _dt
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
MIGRATIONS_DIR = REPO_ROOT / "aetheria_m0" / "migrations"
MANIFEST_PATH = HERE / "migration_manifest.json"
RUNTIME_DIR = HERE / ".runtime"
WORKSPACE_PREFIX = "mig-"
WORKSPACE_MANIFEST_NAME = "migration-workspace.json"
FIXTURE_NAME = "fixture.json"
STAGING_PREFIX = ".staging-"
SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")

TARGET_VERSION = 25
SUPPORTED_UPGRADE_FROM = (23, 24)
SUPPORTED_SOURCE_VERSIONS = (23, 24, 25)
REPORT_FORMAT = "u-aetheria-isolated-migration-drill-report-v1"
WORKSPACE_FORMAT = "u-aetheria-migration-drill-workspace-v1"
FIXTURE_FORMAT = "u-aetheria-migration-drill-fixture-v1"
MANIFEST_FORMAT = "u-aetheria-sqlite-migration-manifest-v1"
BACKUP_FORMAT = "u-aetheria-migration-drill-backup-v1"
SAFE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
CHILD_TIMEOUT_SECONDS = 15.0
MIGRATION_INTERRUPT_EXIT_CODE = 93
SPACE_REQUIRED_COPIES = 6
SPACE_HEADROOM_BYTES = 1024 * 1024
SQLITE_TIMEOUT_SECONDS = 0.5

CHAR_ID = "char-alpha"
ACTOR_CHAR_ID = "actor-char-alpha"
CONV_ID = "conv-main"
MEM_ACTIVE_ID = "mem-active"
MEM_FORGOTTEN_ID = "mem-forgotten"

EXPECTED_HISTORY = (
    (1, "op-hist-1", "user:1", "user", "合成历史问题一：偏好什么茶？", None),
    (2, "op-hist-1", "assistant:1", "assistant", "合成历史回答一：偏好乌龙茶。", None),
    (3, "op-hist-2", "user:1", "user", "合成历史问题二：已撤回", None),
    (4, "op-hist-2", "terminal:completed", "terminal", None, "completed"),
)
EXPECTED_MEM_VERSIONS = (
    ("mem-active", 1, "合成历史偏好：乌龙茶", "historical", 1, "review-accept"),
    (
        "mem-active",
        2,
        "合成历史偏好：乌龙茶（无糖）",
        "active",
        2,
        "review-update",
    ),
    (
        "mem-forgotten",
        1,
        "合成已遗忘记忆：偏好米饭",
        "active",
        1,
        "review-forget",
    ),
)


class MigrationDrillError(Exception):
    """D02 隔离迁移演练的一般失败。"""


class SafetyBoundaryError(MigrationDrillError):
    """路径、来源、覆盖或清理边界被触发。"""


class ManifestError(MigrationDrillError):
    """迁移清单缺失、缺号、多号或 SQL SHA-256 漂移。"""


class UnsupportedVersionError(MigrationDrillError):
    """未知未来版本或不在支持范围内的源版本。"""


class IncompatibleSchemaError(MigrationDrillError):
    """声明版本与实际结构不一致。"""


class DiskSpaceError(MigrationDrillError):
    """迁移前可用空间不足。"""


class BackupVerificationError(MigrationDrillError):
    """已发布或暂存备份未通过校验。"""


class DatabaseVerificationError(MigrationDrillError):
    """SQLite 完整性、外键、合成数据或快照校验失败。"""


class MigrationExecutionError(MigrationDrillError):
    """某一步迁移 SQL/验证失败并已回滚该步事务。"""


class MigrationInterrupted(MigrationDrillError):
    """测试注入的迁移中断。"""


@dataclasses.dataclass(frozen=True)
class MigrationStep:
    number: int
    filename: str
    sha256: str
    sql: str

    @property
    def from_version(self) -> int:
        return self.number - 1

    @property
    def to_version(self) -> int:
        return self.number


@dataclasses.dataclass(frozen=True)
class MigrationCatalog:
    target_version: int
    supported_upgrade_from: tuple[int, ...]
    idempotent_version: int
    steps: tuple[MigrationStep, ...]
    migrations_dir: Path
    manifest_path: Path
    manifest_digest: str

    def step(self, number: int) -> MigrationStep:
        for step in self.steps:
            if step.number == number:
                return step
        raise ManifestError(f"missing migration step {number:03d}")

    @property
    def supported_source_versions(self) -> tuple[int, ...]:
        return tuple(sorted({*self.supported_upgrade_from, self.idempotent_version}))


@dataclasses.dataclass
class BackupVerification:
    ok: bool
    errors: list[str]
    path: Path
    metadata: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": list(self.errors),
            "backup": self.path.name,
            "sha256": self.metadata.get("sha256") if self.metadata else None,
        }


@dataclasses.dataclass
class PreflightResult:
    source_version: int
    source_sha256: str
    source_size_bytes: int
    required_free_bytes: int
    free_bytes: int
    schema_fingerprint: str
    legacy_snapshot_sha256: str
    steps: list[int]
    fixture: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_version": self.source_version,
            "source_sha256": self.source_sha256,
            "source_size_bytes": self.source_size_bytes,
            "required_free_bytes": self.required_free_bytes,
            "free_bytes": self.free_bytes,
            "schema_fingerprint": self.schema_fingerprint,
            "legacy_snapshot_sha256": self.legacy_snapshot_sha256,
            "steps": list(self.steps),
        }


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _fsync_file(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _write_json_exclusive(path: Path, data: dict[str, Any]) -> None:
    with open(path, "x", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def _lstat_regular_no_alias(path: Path, what: str) -> os.stat_result:
    try:
        st = os.lstat(path)
    except FileNotFoundError as exc:
        raise SafetyBoundaryError(f"{what} does not exist") from exc
    if stat.S_ISLNK(st.st_mode):
        raise SafetyBoundaryError(f"{what} must not be a symlink")
    if not stat.S_ISREG(st.st_mode):
        raise SafetyBoundaryError(f"{what} must be a regular file")
    if st.st_nlink != 1:
        raise SafetyBoundaryError(f"{what} must not be a hardlink/alias (nlink={st.st_nlink})")
    return st


def _remove_path(path: Path) -> None:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode):
        shutil.rmtree(path)
    else:
        os.unlink(path)


def prune_runtime_root() -> None:
    try:
        RUNTIME_DIR.rmdir()
    except OSError:
        pass


class Workspace:
    """D02 隔离迁移工作区。"""

    def __init__(self, root: Path, manifest: dict[str, Any]):
        self.root = root
        self.manifest = manifest
        self.workspace_id = manifest["workspace_id"]
        self.nonce = manifest["nonce"]

    @property
    def manifest_path(self) -> Path:
        return self.root / WORKSPACE_MANIFEST_NAME

    @property
    def fixture_path(self) -> Path:
        return self.root / FIXTURE_NAME

    @property
    def source_path(self) -> Path:
        return self.root / "source" / "legacy.sqlite3"

    @property
    def backup_root(self) -> Path:
        return self.root / "backups"

    @property
    def work_root(self) -> Path:
        return self.root / "work"

    @property
    def target_root(self) -> Path:
        return self.root / "targets"

    @property
    def restore_root(self) -> Path:
        return self.root / "restores"

    @classmethod
    def create(cls) -> "Workspace":
        if RUNTIME_DIR.is_symlink():
            raise SafetyBoundaryError("runtime directory must not be a symlink")
        RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
        if not RUNTIME_DIR.is_dir():
            raise SafetyBoundaryError("runtime path is not a directory")
        root = Path(tempfile.mkdtemp(prefix=WORKSPACE_PREFIX, dir=str(RUNTIME_DIR)))
        try:
            os.chmod(root, 0o700)
            for sub in ("source", "backups", "work", "targets", "restores"):
                (root / sub).mkdir(mode=0o700)
            manifest = {
                "format": WORKSPACE_FORMAT,
                "format_version": 1,
                "synthetic_only": True,
                "workspace_id": uuid.uuid4().hex,
                "nonce": secrets.token_hex(16),
                "created_at": _utc_now(),
            }
            _write_json_exclusive(root / WORKSPACE_MANIFEST_NAME, manifest)
            _fsync_dir(root)
            return cls(root, manifest)
        except BaseException:
            shutil.rmtree(root, ignore_errors=True)
            raise

    @classmethod
    def open(cls, root: Path | str) -> "Workspace":
        candidate = Path(root)
        if not candidate.is_absolute():
            raise SafetyBoundaryError("workspace path must be absolute")
        if os.path.islink(candidate):
            raise SafetyBoundaryError("workspace root must not be a symlink")
        real = Path(os.path.realpath(candidate))
        runtime_real = Path(os.path.realpath(RUNTIME_DIR))
        if real.parent != runtime_real or not real.name.startswith(WORKSPACE_PREFIX):
            raise SafetyBoundaryError("workspace is outside the managed migration runtime")
        if not real.is_dir():
            raise SafetyBoundaryError("workspace does not exist")
        _lstat_regular_no_alias(real / WORKSPACE_MANIFEST_NAME, "workspace manifest")
        try:
            manifest = json.loads(
                (real / WORKSPACE_MANIFEST_NAME).read_text(encoding="utf-8")
            )
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SafetyBoundaryError(f"invalid workspace manifest: {exc}") from exc
        required = {
            "format",
            "format_version",
            "synthetic_only",
            "workspace_id",
            "nonce",
            "created_at",
        }
        if not isinstance(manifest, dict) or set(manifest) != required:
            raise SafetyBoundaryError("workspace manifest has unexpected fields")
        if (
            manifest.get("format") != WORKSPACE_FORMAT
            or manifest.get("format_version") != 1
            or manifest.get("synthetic_only") is not True
            or not isinstance(manifest.get("workspace_id"), str)
            or not re.fullmatch(r"[0-9a-f]{32}", manifest["workspace_id"])
            or not isinstance(manifest.get("nonce"), str)
            or not re.fullmatch(r"[0-9a-f]{32}", manifest["nonce"])
            or not isinstance(manifest.get("created_at"), str)
        ):
            raise SafetyBoundaryError("workspace manifest values are invalid")
        for sub in ("source", "backups", "work", "targets", "restores"):
            sub_path = real / sub
            if os.path.islink(sub_path) or not sub_path.is_dir():
                raise SafetyBoundaryError(f"workspace subdirectory is unsafe: {sub}")
        return cls(real, manifest)

    def cleanup_staging(self) -> list[str]:
        """只清理当前工作区内可识别的隐藏迁移/备份/恢复暂存项。"""
        opened = Workspace.open(self.root)
        removed: list[str] = []
        for base in (
            opened.work_root,
            opened.backup_root,
            opened.target_root,
            opened.restore_root,
        ):
            if os.path.islink(base) or not base.is_dir():
                raise SafetyBoundaryError("workspace subdirectory is unsafe")
            for entry in sorted(base.iterdir()):
                if entry.name.startswith(STAGING_PREFIX):
                    _remove_path(entry)
                    removed.append(str(entry.relative_to(opened.root)))
        return removed

    def cleanup(self) -> None:
        if not os.path.lexists(self.root):
            prune_runtime_root()
            return
        opened = Workspace.open(self.root)
        if opened.workspace_id != self.workspace_id or opened.nonce != self.nonce:
            raise SafetyBoundaryError("workspace identity changed; refusing cleanup")
        opened.cleanup_staging()
        shutil.rmtree(opened.root)
        prune_runtime_root()


def _guard_workspace_file(ws: Workspace, path: Path | str, what: str = "workspace file") -> Path:
    candidate = Path(path)
    if not candidate.is_absolute():
        raise SafetyBoundaryError(f"{what} path must be absolute")
    p = Path(os.path.abspath(candidate))
    if os.path.islink(p):
        raise SafetyBoundaryError(f"{what} must not be a symlink")
    root_real = Path(os.path.realpath(ws.root))
    real = Path(os.path.realpath(p))
    if not real.is_relative_to(root_real):
        raise SafetyBoundaryError(f"{what} is outside the workspace")
    _lstat_regular_no_alias(p, what)
    return p


def _connect_ro(path: Path) -> sqlite3.Connection:
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=SQLITE_TIMEOUT_SECONDS)


def load_migration_catalog(
    migrations_dir: Path | str | None = None,
    manifest_path: Path | str | None = None,
) -> MigrationCatalog:
    """读取并校验固定编号/哈希清单的迁移 SQL。"""
    mdir = Path(migrations_dir) if migrations_dir is not None else MIGRATIONS_DIR
    mpath = Path(manifest_path) if manifest_path is not None else MANIFEST_PATH
    try:
        manifest_bytes = mpath.read_bytes()
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManifestError(f"cannot read migration manifest: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ManifestError("migration manifest must be a JSON object")
    expected_keys = {
        "format",
        "format_version",
        "target_version",
        "supported_upgrade_from",
        "idempotent_version",
        "migrations",
    }
    if set(manifest) != expected_keys:
        raise ManifestError("migration manifest has unexpected fields")
    if (
        manifest.get("format") != MANIFEST_FORMAT
        or manifest.get("format_version") != 1
        or manifest.get("target_version") != TARGET_VERSION
        or manifest.get("supported_upgrade_from") != list(SUPPORTED_UPGRADE_FROM)
        or manifest.get("idempotent_version") != TARGET_VERSION
    ):
        raise ManifestError("migration manifest header mismatch")
    entries = manifest.get("migrations")
    if not isinstance(entries, list) or len(entries) != TARGET_VERSION:
        raise ManifestError("migration manifest must list exactly 25 migrations")
    if not mdir.is_dir():
        raise ManifestError(f"migration directory not found: {mdir.name}")
    steps: list[MigrationStep] = []
    expected_names: set[str] = set()
    for index, entry in enumerate(entries, start=1):
        if not isinstance(entry, dict) or set(entry) != {"number", "filename", "sha256"}:
            raise ManifestError(f"invalid migration manifest entry at {index}")
        number = entry.get("number")
        filename = entry.get("filename")
        sha = entry.get("sha256")
        if number != index or not isinstance(filename, str) or not isinstance(sha, str):
            raise ManifestError(f"migration numbering/drift at entry {index}")
        expected_filename = f"{number:03d}.sql"
        if filename != expected_filename or not SHA256_RE.fullmatch(sha):
            raise ManifestError(f"migration filename/hash format invalid: {filename!r}")
        expected_names.add(filename)
        sql_path = mdir / filename
        if os.path.islink(sql_path):
            raise ManifestError(f"migration SQL must not be a symlink: {filename}")
        try:
            st = os.lstat(sql_path)
        except FileNotFoundError as exc:
            raise ManifestError(f"missing migration SQL: {filename}") from exc
        if not stat.S_ISREG(st.st_mode):
            raise ManifestError(f"migration SQL is not a regular file: {filename}")
        data = sql_path.read_bytes()
        actual_sha = _sha256_bytes(data)
        if actual_sha != sha:
            raise ManifestError(
                f"migration SQL hash drift for {filename}: expected {sha}, got {actual_sha}"
            )
        try:
            sql = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ManifestError(f"migration SQL is not UTF-8: {filename}") from exc
        steps.append(
            MigrationStep(
                number=number,
                filename=filename,
                sha256=sha,
                sql=sql,
            )
        )
    try:
        actual_sql = {
            entry.name
            for entry in mdir.iterdir()
            if entry.name.endswith(".sql")
        }
    except OSError as exc:
        raise ManifestError(f"cannot list migration directory: {exc}") from exc
    missing = expected_names - actual_sql
    extra = actual_sql - expected_names
    if missing:
        raise ManifestError(f"missing migration files: {sorted(missing)}")
    if extra:
        raise ManifestError(f"unlisted migration files: {sorted(extra)}")
    return MigrationCatalog(
        target_version=TARGET_VERSION,
        supported_upgrade_from=SUPPORTED_UPGRADE_FROM,
        idempotent_version=TARGET_VERSION,
        steps=tuple(steps),
        migrations_dir=mdir,
        manifest_path=mpath,
        manifest_digest=_sha256_bytes(manifest_bytes),
    )


def _schema_fingerprint(conn: sqlite3.Connection) -> str:
    rows = [
        list(row)
        for row in conn.execute(
            "SELECT type, name, tbl_name, coalesce(sql, '') "
            "FROM sqlite_schema ORDER BY type, name, tbl_name"
        ).fetchall()
    ]
    encoded = json.dumps(
        rows, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return _sha256_bytes(encoded)


def _user_table_columns(conn: sqlite3.Connection) -> dict[str, tuple[str, ...]]:
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_schema "
            "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    ]
    result: dict[str, tuple[str, ...]] = {}
    for table in tables:
        cols = tuple(row[1] for row in conn.execute(f'PRAGMA table_info("{table}")'))
        result[table] = cols
    return result


_REFERENCE_CACHE: dict[tuple[str, int], tuple[str, dict[str, tuple[str, ...]]]] = {}


def _apply_single_step(
    conn: sqlite3.Connection,
    step: MigrationStep,
    *,
    sql_override: str | None = None,
    step_hook: Callable[[int, str], None] | None = None,
) -> None:
    before = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if before != step.from_version:
        raise MigrationExecutionError(
            f"migration {step.number:03d} expected user_version {step.from_version}, got {before}"
        )
    sql = step.sql if sql_override is None else sql_override
    if step_hook is not None:
        step_hook(step.number, "before_sql")
    try:
        conn.executescript("BEGIN IMMEDIATE;\n" + sql + "\n")
        if step_hook is not None:
            step_hook(step.number, "after_sql")
        if not conn.in_transaction:
            raise MigrationExecutionError(
                f"migration {step.number:03d} did not leave an open transaction"
            )
        fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk_rows:
            raise MigrationExecutionError(
                f"migration {step.number:03d} foreign_key_check failed: {len(fk_rows)} row(s)"
            )
        integrity_rows = conn.execute("PRAGMA integrity_check").fetchall()
        if integrity_rows != [("ok",)]:
            raise MigrationExecutionError(
                f"migration {step.number:03d} integrity_check failed: {integrity_rows[:3]}"
            )
        conn.execute(f"PRAGMA user_version={step.number}")
        if step_hook is not None:
            step_hook(step.number, "before_commit")
        conn.commit()
    except BaseException as exc:
        try:
            conn.rollback()
        except sqlite3.Error:
            pass
        if isinstance(exc, (MigrationDrillError, KeyboardInterrupt, SystemExit)):
            raise
        raise MigrationExecutionError(
            f"migration {step.number:03d} failed and was rolled back: {exc}"
        ) from exc
    if int(conn.execute("PRAGMA user_version").fetchone()[0]) != step.number:
        raise MigrationExecutionError(
            f"migration {step.number:03d} did not commit user_version={step.number}"
        )


def _reference_info(
    catalog: MigrationCatalog, version: int
) -> tuple[str, dict[str, tuple[str, ...]]]:
    key = (catalog.manifest_digest, version)
    cached = _REFERENCE_CACHE.get(key)
    if cached is not None:
        return cached
    if not 1 <= version <= catalog.target_version:
        raise ManifestError(f"reference version out of range: {version}")
    conn = sqlite3.connect(":memory:", isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        for step in catalog.steps[:version]:
            _apply_single_step(conn, step)
        info = (_schema_fingerprint(conn), _user_table_columns(conn))
    finally:
        conn.close()
    _REFERENCE_CACHE[key] = info
    return info


def _encode_sql_value(value: Any) -> Any:
    if value is None:
        return ["n", None]
    if isinstance(value, bool):
        return ["i", int(value)]
    if isinstance(value, int):
        return ["i", value]
    if isinstance(value, float):
        return ["f", repr(value)]
    if isinstance(value, str):
        return ["s", value]
    if isinstance(value, bytes):
        return ["b", base64.b64encode(value).decode("ascii")]
    raise DatabaseVerificationError(f"unsupported SQLite value type: {type(value).__name__}")


def legacy_snapshot_sha256(
    conn: sqlite3.Connection, source_version: int, catalog: MigrationCatalog
) -> str:
    """按源版本表结构对旧表/旧列做确定性快照，忽略目标新增列/新表。"""
    _, tables = _reference_info(catalog, source_version)
    digest = hashlib.sha256()
    try:
        for table in sorted(tables):
            columns = sorted(tables[table])
            quoted_cols = ",".join(f'"{col}"' for col in columns)
            rows = conn.execute(
                f'SELECT {quoted_cols} FROM "{table}"'
            ).fetchall()
            encoded_rows = sorted(
                json.dumps(
                    [_encode_sql_value(v) for v in row],
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                for row in rows
            )
            header = json.dumps(
                [table, columns], ensure_ascii=False, separators=(",", ":")
            )
            digest.update(header.encode("utf-8"))
            digest.update(b"\n")
            for encoded in encoded_rows:
                digest.update(encoded.encode("utf-8"))
                digest.update(b"\n")
    except sqlite3.Error as exc:
        raise DatabaseVerificationError(f"cannot snapshot legacy tables: {exc}") from exc
    return digest.hexdigest()


def _expect(label: str, actual: Any, expected: Any) -> None:
    if actual != expected:
        raise DatabaseVerificationError(
            f"fixture/watermark mismatch for {label}: expected {expected!r}, got {actual!r}"
        )


def _validate_fixture_explicit(
    conn: sqlite3.Connection, target_version: int, spec: dict[str, Any]
) -> None:
    """校验合成历史数据、墓碑、撤权/版本水位及目标新增列默认值。"""
    try:
        owner = spec["owner_id"]
        owner_actor = spec["owner_actor_id"]
        installation = spec["installation_id"]
        _expect(
            "owners",
            [tuple(r) for r in conn.execute("SELECT id, local_slot FROM owners")],
            [(owner, 1)],
        )
        _expect(
            "actors",
            [
                tuple(r)
                for r in conn.execute(
                    "SELECT id, kind, character_id FROM actors "
                    "WHERE owner_id=? ORDER BY id",
                    (owner,),
                )
            ],
            sorted(
                [
                    (owner_actor, "owner", None),
                    (ACTOR_CHAR_ID, "character", CHAR_ID),
                ]
            ),
        )
        _expect(
            "perception_installations",
            [tuple(r) for r in conn.execute(
                "SELECT owner_id, installation_id FROM perception_installations"
            )],
            [(owner, installation)],
        )
        _expect(
            "characters",
            [tuple(r) for r in conn.execute(
                "SELECT owner_id, state, permission_version FROM characters WHERE id=?",
                (CHAR_ID,),
            )],
            [(owner, "active", 2)],
        )
        _expect(
            "conversations",
            [tuple(r) for r in conn.execute(
                "SELECT owner_id, character_id, state, version, context_generation, "
                "context_boundary, title, metadata_revision FROM conversations WHERE id=?",
                (CONV_ID,),
            )],
            [(owner, CHAR_ID, "active", 3, 2, 1, "合成历史对话", 2)],
        )
        _expect(
            "conversation_turns",
            [tuple(r) for r in conn.execute(
                "SELECT id, operation, interrupt, withdrawn_at, context_generation "
                "FROM conversation_turns ORDER BY id"
            )],
            [
                ("turn-hist-1", "op-hist-1", 0, None, 2),
                ("turn-hist-2", "op-hist-2", 1, 1730000000900, 2),
            ],
        )
        _expect(
            "conversation_history",
            [tuple(r) for r in conn.execute(
                "SELECT seq, operation, entry_key, kind, content, state "
                "FROM conversation_history ORDER BY seq"
            )],
            list(EXPECTED_HISTORY),
        )
        _expect(
            "experience_sources",
            [tuple(r) for r in conn.execute(
                "SELECT source_event_id, message_id, history_seq, operation, actor_id, "
                "subject_actor_id, conversation_id, turn_id, timestamp_source "
                "FROM experience_sources ORDER BY source_event_id"
            )],
            [
                (
                    "evt-hist-1",
                    "hist-msg-1",
                    1,
                    "op-hist-1",
                    owner_actor,
                    owner_actor,
                    CONV_ID,
                    "turn-hist-1",
                    "core_received",
                ),
                (
                    "evt-hist-2",
                    "hist-msg-2",
                    2,
                    "op-hist-1",
                    owner_actor,
                    owner_actor,
                    CONV_ID,
                    "turn-hist-1",
                    "dsh_event",
                ),
            ],
        )
        _expect(
            "memory_subjects",
            [tuple(r) for r in conn.execute(
                "SELECT id, kind, actor_id FROM memory_subjects ORDER BY id"
            )],
            sorted(
                [
                    (owner_actor, "owner", owner_actor),
                    (ACTOR_CHAR_ID, "character", ACTOR_CHAR_ID),
                ]
            ),
        )
        _expect(
            "memory_evidence",
            [tuple(r) for r in conn.execute(
                "SELECT id, source_event_id, permission_version, granted_by "
                "FROM memory_evidence ORDER BY id"
            )],
            [
                ("ev-1", "evt-hist-1", 1, owner_actor),
                ("ev-2", "evt-hist-2", 2, owner_actor),
            ],
        )
        _expect(
            "memory_items",
            [tuple(r) for r in conn.execute(
                "SELECT id, subject_actor_id, memory_type, topic, visibility_scope "
                "FROM memory_items ORDER BY id"
            )],
            [
                (
                    MEM_ACTIVE_ID,
                    owner_actor,
                    "fact",
                    "preference.drink",
                    "character_private",
                ),
                (
                    MEM_FORGOTTEN_ID,
                    ACTOR_CHAR_ID,
                    "fact",
                    "preference.food",
                    "character_private",
                ),
            ],
        )
        _expect(
            "memory_reviews",
            [tuple(r) for r in conn.execute(
                "SELECT seq, id, memory_id, action FROM memory_reviews ORDER BY seq"
            )],
            [
                (1, "review-accept", MEM_ACTIVE_ID, "accept"),
                (2, "review-forget", MEM_FORGOTTEN_ID, "forget"),
                (3, "review-update", MEM_ACTIVE_ID, "update"),
            ],
        )
        _expect(
            "memory_versions",
            [tuple(r) for r in conn.execute(
                "SELECT memory_id, version, content, status, permission_version, review_id "
                "FROM memory_versions ORDER BY memory_id, version"
            )],
            sorted(
                [
                    (
                        MEM_ACTIVE_ID,
                        1,
                        "合成历史偏好：乌龙茶",
                        "historical",
                        1,
                        "review-accept",
                    ),
                    (
                        MEM_ACTIVE_ID,
                        2,
                        "合成历史偏好：乌龙茶（无糖）",
                        "active",
                        2,
                        "review-update",
                    ),
                    (
                        MEM_FORGOTTEN_ID,
                        1,
                        "合成已遗忘记忆：偏好米饭",
                        "active",
                        1,
                        "review-forget",
                    ),
                ]
            ),
        )
        _expect(
            "memory_source_links",
            [tuple(r) for r in conn.execute(
                "SELECT memory_id, version, evidence_id FROM memory_source_links "
                "ORDER BY memory_id, version, evidence_id"
            )],
            [
                (MEM_ACTIVE_ID, 1, "ev-1"),
                (MEM_ACTIVE_ID, 2, "ev-1"),
                (MEM_ACTIVE_ID, 2, "ev-2"),
                (MEM_FORGOTTEN_ID, 1, "ev-2"),
            ],
        )
        tomb_seq = spec["tombstone_seq"]
        _expect(
            "memory_tombstones",
            [tuple(r) for r in conn.execute(
                "SELECT seq, memory_id, review_id, created_at FROM memory_tombstones"
            )],
            [(tomb_seq, MEM_FORGOTTEN_ID, "review-forget", 1730000000600)],
        )
        _expect(
            "memory_suppressed_sources",
            [tuple(r) for r in conn.execute(
                "SELECT evidence_id, tombstone_seq FROM memory_suppressed_sources"
            )],
            [("ev-2", tomb_seq)],
        )
        _expect(
            "memory_invalidations",
            [tuple(r) for r in conn.execute(
                "SELECT seq, memory_id, version, reason, created_at "
                "FROM memory_invalidations ORDER BY seq"
            )],
            [
                (1, MEM_ACTIVE_ID, 1, "superseded", 1730000000700),
                (2, MEM_FORGOTTEN_ID, 1, "forgotten", 1730000000600),
            ],
        )
        _expect(
            "sqlite_sequence",
            [
                tuple(r)
                for r in conn.execute(
                    "SELECT name, seq FROM sqlite_sequence ORDER BY name"
                )
            ],
            [("memory_invalidations", 2), ("memory_reviews", 3), ("memory_tombstones", tomb_seq)],
        )
        _expect(
            "perception_grants",
            [tuple(r) for r in conn.execute(
                "SELECT permission_id, data_category, status, version, changed_at "
                "FROM perception_grants"
            )],
            [("perm-frontmost-revoked", "frontmost_app", "revoked", 3, 1730000000800)],
        )
        _expect(
            "proactive_settings",
            [tuple(r) for r in conn.execute(
                "SELECT owner_id, character_id, version, enabled, frequency, quiet_start, "
                "quiet_end, paused_until, next_due, content_mode, grant_id "
                "FROM proactive_settings"
            )],
            [
                (
                    owner,
                    CHAR_ID,
                    5,
                    1,
                    "hourly",
                    60,
                    120,
                    1730000010000,
                    1730000002000,
                    "local",
                    None,
                )
            ],
        )
        setting_cols = [
            row[1] for row in conn.execute("PRAGMA table_info(proactive_settings)")
        ]
        if target_version >= 24:
            if spec["start_version"] == 23:
                expected_pacing = 0
            else:
                expected_pacing = spec["adaptive_pacing_existing"]
            _expect(
                "proactive_settings.adaptive_pacing",
                conn.execute(
                    "SELECT adaptive_pacing FROM proactive_settings WHERE owner_id=? AND character_id=?",
                    (owner, CHAR_ID),
                ).fetchone()[0],
                expected_pacing,
            )
            _expect(
                "adaptive_pacing target expectation",
                expected_pacing,
                spec["expected_adaptive_pacing_after_25"]
                if target_version == 25
                else expected_pacing,
            )
        else:
            _expect("proactive_settings has no adaptive_pacing at v23", "adaptive_pacing" in setting_cols, False)
        _expect(
            "proactive_followups",
            [tuple(r) for r in conn.execute(
                "SELECT request_key, permission_version, conversation_version, "
                "context_generation, memory_id, memory_version, authorized_at, expires_at, "
                "offered_event_id FROM proactive_followups"
            )],
            [
                (
                    "followup-hist",
                    2,
                    3,
                    2,
                    MEM_ACTIVE_ID,
                    2,
                    1730000001000,
                    1730600001000,
                    None,
                )
            ],
        )
        if target_version >= 25:
            for table in ("local_auto_followup_plans", "local_auto_followup_items"):
                _expect(
                    f"new table {table} empty",
                    conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0],
                    0,
                )
    except sqlite3.Error as exc:
        raise DatabaseVerificationError(f"fixture query failed: {exc}") from exc


def load_fixture_spec(ws: Workspace) -> dict[str, Any]:
    _lstat_regular_no_alias(ws.fixture_path, "fixture spec")
    try:
        spec = json.loads(ws.fixture_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SafetyBoundaryError(f"invalid fixture spec: {exc}") from exc
    required = {
        "format",
        "format_version",
        "workspace_id",
        "nonce",
        "start_version",
        "owner_id",
        "owner_actor_id",
        "installation_id",
        "character_id",
        "conversation_id",
        "tombstone_seq",
        "adaptive_pacing_existing",
        "expected_adaptive_pacing_after_25",
        "legacy_snapshot_sha256",
        "schema_fingerprint",
        "watermarks",
    }
    if not isinstance(spec, dict) or set(spec) != required:
        raise SafetyBoundaryError("fixture spec has unexpected fields")
    if (
        spec.get("format") != FIXTURE_FORMAT
        or spec.get("format_version") != 1
        or spec.get("workspace_id") != ws.workspace_id
        or spec.get("nonce") != ws.nonce
        or spec.get("start_version") not in SUPPORTED_SOURCE_VERSIONS
        or spec.get("character_id") != CHAR_ID
        or spec.get("conversation_id") != CONV_ID
        or not isinstance(spec.get("legacy_snapshot_sha256"), str)
        or not SHA256_RE.fullmatch(spec["legacy_snapshot_sha256"])
        or not isinstance(spec.get("schema_fingerprint"), str)
        or not SHA256_RE.fullmatch(spec["schema_fingerprint"])
    ):
        raise SafetyBoundaryError("fixture spec values are invalid")
    return spec


def _insert_fixture_rows(
    conn: sqlite3.Connection, ws: Workspace, start_version: int
) -> dict[str, Any]:
    try:
        owner_id, owner_actor_id = conn.execute(
            "SELECT o.id, a.id FROM owners o JOIN actors a ON a.owner_id=o.id "
            "AND a.kind='owner'"
        ).fetchone()
        installation_id = conn.execute(
            "SELECT installation_id FROM perception_installations WHERE owner_id=?",
            (owner_id,),
        ).fetchone()[0]
    except sqlite3.Error as exc:
        raise DatabaseVerificationError(f"migration baseline lacks expected seed rows: {exc}") from exc
    adaptive_existing = None if start_version == 23 else (1 if start_version == 24 else 0)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO characters(id,owner_id,state,permission_version,created_at) "
            "VALUES(?,?, 'active', 2, 1700000000000)",
            (CHAR_ID, owner_id),
        )
        conn.execute(
            "INSERT INTO actors(id,owner_id,character_id,kind) "
            "VALUES(?,?,?,'character')",
            (ACTOR_CHAR_ID, owner_id, CHAR_ID),
        )
        conn.execute(
            "INSERT INTO conversations(id,owner_id,character_id,state,version,created_at,"
            "title,metadata_revision,context_generation,context_boundary) "
            "VALUES(?,?,?,'active',3,1700000000100,'合成历史对话',2,2,1)",
            (CONV_ID, owner_id, CHAR_ID),
        )
        conn.execute(
            "INSERT INTO operations(id,input,fixture_point,fixture_call) VALUES"
            "('op-hist-1','合成历史问题一：偏好什么茶？',NULL,NULL),"
            "('op-hist-2','合成历史问题二：已撤回',NULL,NULL)"
        )
        conn.execute(
            "INSERT INTO conversation_turns(id,operation,owner_id,character_id,"
            "conversation_id,interrupt,context_session,withdrawn_at,context_generation) "
            "VALUES('turn-hist-1','op-hist-1',?,?,'conv-main',0,NULL,NULL,2),"
            "('turn-hist-2','op-hist-2',?,?,'conv-main',1,NULL,1730000000900,2)",
            (owner_id, CHAR_ID, owner_id, CHAR_ID),
        )
        conn.execute(
            "INSERT INTO conversation_history(seq,operation,entry_key,kind,source,"
            "native_session,native_id,native_seq,content,state) VALUES"
            "(1,'op-hist-1','user:1','user','core','sess-hist','msg-hist-1',1,"
            "'合成历史问题一：偏好什么茶？',NULL),"
            "(2,'op-hist-1','assistant:1','assistant','core','sess-hist','msg-hist-2',2,"
            "'合成历史回答一：偏好乌龙茶。',NULL),"
            "(3,'op-hist-2','user:1','user','core','sess-hist','msg-hist-3',3,"
            "'合成历史问题二：已撤回',NULL),"
            "(4,'op-hist-2','terminal:completed','terminal','core','sess-hist',"
            "'msg-hist-4',4,NULL,'completed')"
        )
        conn.execute(
            "INSERT INTO experience_sources(source_event_id,message_id,history_seq,"
            "operation,owner_id,character_id,actor_id,subject_actor_id,conversation_id,"
            "turn_id,occurred_at,received_at,timestamp_source) VALUES"
            "('evt-hist-1','hist-msg-1',1,'op-hist-1',?,? ,?,?,'conv-main','turn-hist-1',"
            "1730000000200,1730000000201,'core_received'),"
            "('evt-hist-2','hist-msg-2',2,'op-hist-1',?,? ,?,?,'conv-main','turn-hist-1',"
            "1730000000300,1730000000301,'dsh_event')",
            (
                owner_id,
                CHAR_ID,
                owner_actor_id,
                owner_actor_id,
                owner_id,
                CHAR_ID,
                owner_actor_id,
                owner_actor_id,
            ),
        )
        conn.execute(
            "INSERT INTO memory_subjects(owner_id,character_id,id,kind,actor_id,label,created_at) "
            "VALUES(?,? ,?,'owner',?,NULL,1700000000000)",
            (owner_id, CHAR_ID, owner_actor_id, owner_actor_id),
        )
        conn.execute(
            "INSERT INTO memory_subjects(owner_id,character_id,id,kind,actor_id,label,created_at) "
            "VALUES(?,? ,?,'character',?,NULL,1700000000000)",
            (owner_id, CHAR_ID, ACTOR_CHAR_ID, ACTOR_CHAR_ID),
        )
        conn.execute(
            "INSERT INTO memory_evidence(id,owner_id,character_id,source_event_id,"
            "permission_version,visibility_scope,granted_by,granted_at) VALUES"
            "('ev-1',?,?,'evt-hist-1',1,'character_private',?,1730000000400),"
            "('ev-2',?,?,'evt-hist-2',2,'character_private',?,1730000000410)",
            (owner_id, CHAR_ID, owner_actor_id, owner_id, CHAR_ID, owner_actor_id),
        )
        conn.execute(
            "INSERT INTO memory_items(id,owner_id,character_id,subject_actor_id,"
            "memory_type,topic,visibility_scope) VALUES"
            "('mem-active',?,?,?,'fact','preference.drink','character_private'),"
            "('mem-forgotten',?,?,?,'fact','preference.food','character_private')",
            (owner_id, CHAR_ID, owner_actor_id, owner_id, CHAR_ID, ACTOR_CHAR_ID),
        )
        conn.execute(
            "INSERT INTO memory_reviews(id,owner_id,character_id,request_key,request_hash,"
            "candidate_id,memory_id,action,result,created_by,created_at) VALUES"
            "('review-accept',?,?,'req-accept-1','hash-accept',NULL,'mem-active',"
            "'accept','{\"ok\":true}',?,1730000000500),"
            "('review-forget',?,?,'req-forget-2','hash-forget',NULL,'mem-forgotten',"
            "'forget','{\"ok\":true}',?,1730000000600),"
            "('review-update',?,?,'req-update-3','hash-update',NULL,'mem-active',"
            "'update','{\"ok\":true}',?,1730000000700)",
            (
                owner_id,
                CHAR_ID,
                owner_actor_id,
                owner_id,
                CHAR_ID,
                owner_actor_id,
                owner_id,
                CHAR_ID,
                owner_actor_id,
            ),
        )
        conn.execute(
            "INSERT INTO memory_versions(owner_id,character_id,memory_id,version,content,"
            "sensitivity,permission_version,occurred_at,received_at,valid_from,valid_until,"
            "confidence,importance,status,change_reason,review_id,created_by,created_at) VALUES"
            "(?,?,'mem-active',1,'合成历史偏好：乌龙茶','ordinary',1,1730000000500,"
            "1730000000501,1730000000500,NULL,0.9,0.8,'historical','accepted',"
            "'review-accept',?,1730000000500),"
            "(?,?,'mem-active',2,'合成历史偏好：乌龙茶（无糖）','ordinary',2,1730000000700,"
            "1730000000701,1730000000700,NULL,0.95,0.8,'active','user_correction',"
            "'review-update',?,1730000000700),"
            "(?,?,'mem-forgotten',1,'合成已遗忘记忆：偏好米饭','ordinary',1,1730000000600,"
            "1730000000601,1730000000600,NULL,0.8,0.7,'active','accepted',"
            "'review-forget',?,1730000000600)",
            (
                owner_id,
                CHAR_ID,
                owner_actor_id,
                owner_id,
                CHAR_ID,
                owner_actor_id,
                owner_id,
                CHAR_ID,
                owner_actor_id,
            ),
        )
        conn.execute(
            "INSERT INTO memory_source_links(owner_id,character_id,memory_id,version,evidence_id) VALUES"
            "(?,?,'mem-active',1,'ev-1'),"
            "(?,?,'mem-active',2,'ev-1'),"
            "(?,?,'mem-active',2,'ev-2'),"
            "(?,?,'mem-forgotten',1,'ev-2')",
            (owner_id, CHAR_ID, owner_id, CHAR_ID, owner_id, CHAR_ID, owner_id, CHAR_ID),
        )
        cur = conn.execute(
            "INSERT INTO memory_tombstones(owner_id,character_id,memory_id,review_id,created_at) "
            "VALUES(?,?,'mem-forgotten','review-forget',1730000000600)",
            (owner_id, CHAR_ID),
        )
        tombstone_seq = cur.lastrowid
        conn.execute(
            "INSERT INTO memory_suppressed_sources(owner_id,character_id,evidence_id,tombstone_seq) "
            "VALUES(?,?,'ev-2',?)",
            (owner_id, CHAR_ID, tombstone_seq),
        )
        conn.execute(
            "INSERT INTO memory_invalidations(owner_id,character_id,memory_id,version,reason,created_at) VALUES"
            "(?,?,'mem-active',1,'superseded',1730000000700),"
            "(?,?,'mem-forgotten',1,'forgotten',1730000000600)",
            (owner_id, CHAR_ID, owner_id, CHAR_ID),
        )
        conn.execute(
            "INSERT INTO perception_grants(permission_id,owner_id,data_category,status,version,"
            "purpose,recipient,capture_scope,changed_at,expires_at) VALUES"
            "('perm-frontmost-revoked',?,'frontmost_app','revoked',3,'local_capture',"
            "'local_core','active_login_session',1730000000800,1730000099999)",
            (owner_id,),
        )
        if start_version == 23:
            conn.execute(
                "INSERT INTO proactive_settings(owner_id,character_id,version,enabled,"
                "frequency,quiet_start,quiet_end,paused_until,next_due,content_mode,grant_id) "
                "VALUES(?,?,5,1,'hourly',60,120,1730000010000,1730000002000,'local',NULL)",
                (owner_id, CHAR_ID),
            )
        else:
            conn.execute(
                "INSERT INTO proactive_settings(owner_id,character_id,version,enabled,"
                "frequency,quiet_start,quiet_end,paused_until,next_due,content_mode,grant_id,"
                "adaptive_pacing) VALUES(?,?,5,1,'hourly',60,120,1730000010000,"
                "1730000002000,'local',NULL,?)",
                (owner_id, CHAR_ID, adaptive_existing),
            )
        conn.execute(
            "INSERT INTO proactive_followups(owner_id,character_id,conversation_id,"
            "request_key,permission_version,conversation_version,context_generation,"
            "memory_id,memory_version,authorized_at,expires_at,offered_event_id) VALUES"
            "(?,?,'conv-main','followup-hist',2,3,2,'mem-active',2,"
            "1730000001000,1730600001000,NULL)",
            (owner_id, CHAR_ID),
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return {
        "owner_id": owner_id,
        "owner_actor_id": owner_actor_id,
        "installation_id": installation_id,
        "tombstone_seq": tombstone_seq,
        "adaptive_pacing_existing": adaptive_existing,
    }


def create_legacy_fixture(
    ws: Workspace,
    start_version: int,
    catalog: MigrationCatalog | None = None,
) -> dict[str, Any]:
    """执行实际 SQL 001..start_version 到新合成库并写入非空合成样例。"""
    catalog = catalog or load_migration_catalog()
    if start_version not in SUPPORTED_SOURCE_VERSIONS:
        raise UnsupportedVersionError(
            f"source version {start_version} not supported; expected one of {SUPPORTED_SOURCE_VERSIONS}"
        )
    opened = Workspace.open(ws.root)
    if opened.workspace_id != ws.workspace_id or opened.nonce != ws.nonce:
        raise SafetyBoundaryError("workspace identity mismatch")
    if os.path.lexists(ws.source_path) or os.path.lexists(ws.fixture_path):
        raise SafetyBoundaryError("synthetic legacy source or fixture already exists")
    conn = sqlite3.connect(ws.source_path, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=DELETE")
        for step in catalog.steps[:start_version]:
            _apply_single_step(conn, step)
        ids = _insert_fixture_rows(conn, ws, start_version)
        expected_fp, _ = _reference_info(catalog, start_version)
        actual_fp = _schema_fingerprint(conn)
        if actual_fp != expected_fp:
            raise IncompatibleSchemaError(
                "fresh synthetic source schema does not match reference SQL chain"
            )
        snapshot = legacy_snapshot_sha256(conn, start_version, catalog)
        spec: dict[str, Any] = {
            "format": FIXTURE_FORMAT,
            "format_version": 1,
            "workspace_id": ws.workspace_id,
            "nonce": ws.nonce,
            "start_version": start_version,
            "owner_id": ids["owner_id"],
            "owner_actor_id": ids["owner_actor_id"],
            "installation_id": ids["installation_id"],
            "character_id": CHAR_ID,
            "conversation_id": CONV_ID,
            "tombstone_seq": ids["tombstone_seq"],
            "adaptive_pacing_existing": ids["adaptive_pacing_existing"],
            "expected_adaptive_pacing_after_25": (
                0 if start_version == 23 else ids["adaptive_pacing_existing"]
            ),
            "legacy_snapshot_sha256": snapshot,
            "schema_fingerprint": expected_fp,
            "watermarks": {
                "character_permission_version": 2,
                "conversation_version": 3,
                "settings_version": 5,
                "tombstone_seq": ids["tombstone_seq"],
                "memory_reviews_seq": 3,
                "memory_invalidations_seq": 2,
                "revoked_grant_version": 3,
                "withdrawn_at": 1730000000900,
                "adaptive_pacing": ids["adaptive_pacing_existing"],
            },
        }
        _validate_fixture_explicit(conn, start_version, spec)
        if legacy_snapshot_sha256(conn, start_version, catalog) != snapshot:
            raise DatabaseVerificationError("fixture snapshot changed during creation")
    finally:
        conn.close()
    _write_json_exclusive(ws.fixture_path, spec)
    _fsync_file(ws.fixture_path)
    _fsync_dir(ws.root)
    return spec


def inspect_database_file(
    ws: Workspace,
    path: Path | str,
    catalog: MigrationCatalog,
    spec: dict[str, Any],
    expected_version: int,
) -> dict[str, Any]:
    """只读校验版本、结构、完整性、外键、合成数据与旧数据快照。"""
    db_path = _guard_workspace_file(ws, path, "migration database")
    try:
        conn = _connect_ro(db_path)
    except sqlite3.Error as exc:
        raise DatabaseVerificationError(f"cannot open database: {exc}") from exc
    try:
        try:
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        except sqlite3.Error as exc:
            raise DatabaseVerificationError(f"cannot read schema version: {exc}") from exc
        if version != expected_version:
            raise DatabaseVerificationError(
                f"unexpected sqlite user_version: expected {expected_version}, got {version}"
            )
        expected_fp, _ = _reference_info(catalog, expected_version)
        try:
            actual_fp = _schema_fingerprint(conn)
        except sqlite3.Error as exc:
            raise IncompatibleSchemaError(f"cannot read schema: {exc}") from exc
        if actual_fp != expected_fp:
            raise IncompatibleSchemaError(
                f"schema fingerprint mismatch at v{expected_version}: expected {expected_fp}, got {actual_fp}"
            )
        integrity: list[str] = []
        fk_rows: list[Any] = []
        errors: list[str] = []
        try:
            integrity = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
        except sqlite3.Error as exc:
            errors.append(f"integrity_check error: {exc}")
        try:
            fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
        except sqlite3.Error as exc:
            errors.append(f"foreign_key_check error: {exc}")
        if errors:
            raise DatabaseVerificationError("; ".join(errors))
        if integrity != ["ok"]:
            raise DatabaseVerificationError(f"integrity_check failed: {integrity[:5]}")
        if fk_rows:
            raise DatabaseVerificationError(
                f"foreign_key_check returned {len(fk_rows)} violation(s)"
            )
        _validate_fixture_explicit(conn, expected_version, spec)
        actual_snapshot = legacy_snapshot_sha256(
            conn, spec["start_version"], catalog
        )
        if actual_snapshot != spec["legacy_snapshot_sha256"]:
            raise DatabaseVerificationError(
                "legacy data/tombstone/permission watermark regression detected"
            )
        if expected_version >= 25:
            for table in ("local_auto_followup_plans", "local_auto_followup_items"):
                count = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
                if count != 0:
                    raise DatabaseVerificationError(f"new table {table} is not empty")
        return {
            "sqlite_user_version": version,
            "schema_fingerprint": actual_fp,
            "integrity_check": "ok",
            "foreign_key_check": "ok",
            "legacy_snapshot_sha256": actual_snapshot,
        }
    finally:
        conn.close()


def check_preconditions(
    ws: Workspace,
    catalog: MigrationCatalog,
    *,
    free_bytes_fn: Callable[[Path], int] | None = None,
) -> PreflightResult:
    """迁移前检查空间、版本、结构、合成数据与旧行快照。"""
    spec = load_fixture_spec(ws)
    source = _guard_workspace_file(ws, ws.source_path, "synthetic legacy source")
    source_size = source.stat().st_size
    source_sha = _sha256_file(source)
    required = source_size * SPACE_REQUIRED_COPIES + SPACE_HEADROOM_BYTES
    free = (
        int(free_bytes_fn(ws.root))
        if free_bytes_fn is not None
        else int(shutil.disk_usage(ws.root).free)
    )
    if free < required:
        raise DiskSpaceError(
            f"insufficient free space before migration: need {required} bytes, have {free}"
        )
    try:
        conn = _connect_ro(source)
    except sqlite3.Error as exc:
        raise DatabaseVerificationError(f"cannot open synthetic source: {exc}") from exc
    try:
        try:
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        except sqlite3.Error as exc:
            raise DatabaseVerificationError(f"cannot read source version: {exc}") from exc
        if version > catalog.target_version:
            raise UnsupportedVersionError(
                f"future schema version {version} is newer than target {catalog.target_version}"
            )
        if version not in SUPPORTED_SOURCE_VERSIONS:
            raise UnsupportedVersionError(
                f"unsupported source schema version {version}; supported={SUPPORTED_SOURCE_VERSIONS}"
            )
        if version != spec["start_version"]:
            raise IncompatibleSchemaError(
                f"source version {version} does not match fixture version {spec['start_version']}"
            )
        expected_fp, _ = _reference_info(catalog, version)
        try:
            actual_fp = _schema_fingerprint(conn)
        except sqlite3.Error as exc:
            raise IncompatibleSchemaError(f"cannot inspect source schema: {exc}") from exc
        if actual_fp != expected_fp or spec["schema_fingerprint"] != expected_fp:
            raise IncompatibleSchemaError(
                f"source schema at v{version} does not match fresh reference structure"
            )
        integrity: list[str] = []
        fk_rows: list[Any] = []
        errors: list[str] = []
        try:
            integrity = [str(r[0]) for r in conn.execute("PRAGMA integrity_check").fetchall()]
        except sqlite3.Error as exc:
            errors.append(f"integrity_check error: {exc}")
        try:
            fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
        except sqlite3.Error as exc:
            errors.append(f"foreign_key_check error: {exc}")
        if errors:
            raise DatabaseVerificationError("; ".join(errors))
        if integrity != ["ok"]:
            raise DatabaseVerificationError(f"source integrity_check failed: {integrity[:5]}")
        if fk_rows:
            raise DatabaseVerificationError(
                f"source foreign_key_check returned {len(fk_rows)} violation(s)"
            )
        _validate_fixture_explicit(conn, version, spec)
        snapshot = legacy_snapshot_sha256(conn, version, catalog)
        if snapshot != spec["legacy_snapshot_sha256"]:
            raise DatabaseVerificationError(
                "source synthetic fixture was altered or watermark regressed"
            )
        steps = [
            step.number
            for step in catalog.steps
            if step.number > version and step.number <= catalog.target_version
        ]
        return PreflightResult(
            source_version=version,
            source_sha256=source_sha,
            source_size_bytes=source_size,
            required_free_bytes=required,
            free_bytes=free,
            schema_fingerprint=actual_fp,
            legacy_snapshot_sha256=snapshot,
            steps=steps,
            fixture=spec,
        )
    finally:
        conn.close()


def _validate_backup_directory(
    ws: Workspace,
    backup_dir: Path,
    catalog: MigrationCatalog,
    spec: dict[str, Any],
) -> BackupVerification:
    errors: list[str] = []
    if not backup_dir.is_dir():
        return BackupVerification(False, ["backup directory not found"], backup_dir, None)
    entries = {entry.name: entry for entry in backup_dir.iterdir()}
    expected_names = {"backup.sqlite3", "backup.json"}
    for missing in sorted(expected_names - set(entries)):
        errors.append(f"missing backup file: {missing}")
    for extra in sorted(set(entries) - expected_names):
        errors.append(f"unexpected file in backup: {extra}")
    meta: dict[str, Any] | None = None
    meta_path = entries.get("backup.json")
    if meta_path is not None:
        try:
            st = os.lstat(meta_path)
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise SafetyBoundaryError("backup metadata must be a regular file without aliases")
            parsed = json.loads(meta_path.read_text(encoding="utf-8"))
            if not isinstance(parsed, dict):
                errors.append("backup metadata is not a JSON object")
            else:
                meta = parsed
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(f"backup metadata unreadable: {exc}")
    if meta is not None:
        if meta.get("format") != BACKUP_FORMAT or meta.get("format_version") != 1:
            errors.append("backup metadata format mismatch")
        if meta.get("synthetic_only") is not True:
            errors.append("backup metadata synthetic_only must be true")
        if meta.get("workspace_id") != ws.workspace_id or meta.get("nonce") != ws.nonce:
            errors.append("backup metadata workspace identity mismatch")
        if meta.get("database_file") != "backup.sqlite3":
            errors.append("backup metadata database_file mismatch")
        if meta.get("digest_algorithm") != "sha256":
            errors.append("backup metadata digest_algorithm must be sha256")
        if not isinstance(meta.get("sha256"), str) or not SHA256_RE.fullmatch(meta["sha256"]):
            errors.append("backup metadata sha256 invalid")
        if not isinstance(meta.get("database_size_bytes"), int):
            errors.append("backup metadata size invalid")
        if meta.get("sqlite_user_version") != spec["start_version"]:
            errors.append("backup metadata source version mismatch")
        if meta.get("schema_fingerprint") != spec["schema_fingerprint"]:
            errors.append("backup metadata schema fingerprint mismatch")
        if meta.get("legacy_snapshot_sha256") != spec["legacy_snapshot_sha256"]:
            errors.append("backup metadata legacy snapshot mismatch")
        if meta.get("migration_manifest_sha256") != catalog.manifest_digest:
            errors.append("backup metadata migration manifest mismatch")
        if meta.get("watermarks") != spec["watermarks"]:
            errors.append("backup metadata watermark mismatch")
        fixture_sha = _sha256_file(ws.fixture_path)
        if meta.get("fixture_sha256") != fixture_sha:
            errors.append("fixture spec hash changed after backup")
    db_path = entries.get("backup.sqlite3")
    if db_path is not None:
        try:
            st = os.lstat(db_path)
            if stat.S_ISLNK(st.st_mode):
                raise SafetyBoundaryError("backup database must not be a symlink")
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise SafetyBoundaryError("backup database must be a regular file without aliases")
            actual_size = db_path.stat().st_size
            actual_sha = _sha256_file(db_path)
            if meta and isinstance(meta.get("database_size_bytes"), int) and actual_size != meta["database_size_bytes"]:
                errors.append("backup database size mismatch")
            if meta and isinstance(meta.get("sha256"), str) and actual_sha != meta["sha256"]:
                errors.append("backup database sha256 mismatch")
            try:
                facts = inspect_database_file(ws, db_path, catalog, spec, spec["start_version"])
            except MigrationDrillError as exc:
                errors.append(f"backup database verification failed: {exc}")
            else:
                if meta and meta.get("sqlite_user_version") != facts["sqlite_user_version"]:
                    errors.append("backup metadata/version mismatch")
        except (OSError, SafetyBoundaryError) as exc:
            errors.append(f"backup database unreadable: {exc}")
    try:
        after_names = {entry.name for entry in backup_dir.iterdir()}
    except OSError as exc:
        errors.append(f"cannot relist backup directory: {exc}")
        after_names = set()
    if after_names != set(entries):
        errors.append("backup directory changed during verification")
    return BackupVerification(ok=not errors, errors=errors, path=backup_dir, metadata=meta)


def verify_backup(
    ws: Workspace,
    name: str,
    catalog: MigrationCatalog,
) -> BackupVerification:
    """校验已发布备份的摘要、元数据、结构、合成数据与旧快照。"""
    if not isinstance(name, str) or not SAFE_NAME_RE.fullmatch(name):
        raise SafetyBoundaryError("backup name must be simple [a-z0-9-] without separators")
    spec = load_fixture_spec(ws)
    backup_dir = ws.backup_root / name
    if os.path.islink(backup_dir):
        raise SafetyBoundaryError("backup path must not be a symlink")
    if backup_dir.exists() and not backup_dir.is_dir():
        raise SafetyBoundaryError("backup path is not a directory")
    if not backup_dir.is_relative_to(ws.backup_root):
        raise SafetyBoundaryError("backup path escapes workspace")
    return _validate_backup_directory(ws, backup_dir, catalog, spec)


def create_verified_backup(
    ws: Workspace,
    name: str,
    catalog: MigrationCatalog | None = None,
) -> dict[str, Any]:
    """对通过预检的合成旧库做在线备份；验证通过后原子发布。"""
    catalog = catalog or load_migration_catalog()
    if not isinstance(name, str) or not SAFE_NAME_RE.fullmatch(name):
        raise SafetyBoundaryError("backup name must be simple [a-z0-9-] without separators")
    preflight = check_preconditions(ws, catalog)
    spec = preflight.fixture
    final_dir = ws.backup_root / name
    if os.path.lexists(final_dir):
        raise SafetyBoundaryError(f"refusing to overwrite existing backup target: {name}")
    staging: Path | None = Path(
        tempfile.mkdtemp(prefix=STAGING_PREFIX + "backup-", dir=str(ws.backup_root))
    )
    try:
        staged_db = staging / "backup.sqlite3"
        source_conn = _connect_ro(ws.source_path)
        try:
            dest_conn = sqlite3.connect(str(staged_db))
            try:
                dest_conn.execute("PRAGMA foreign_keys=ON")
                source_conn.backup(dest_conn, pages=1)
                mode = dest_conn.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
                if str(mode).lower() != "delete":
                    raise MigrationDrillError("could not normalize backup journal mode")
            finally:
                dest_conn.close()
        finally:
            source_conn.close()
        os.chmod(staged_db, 0o600)
        entries = sorted(p.name for p in staging.iterdir())
        if entries != ["backup.sqlite3"]:
            raise BackupVerificationError(f"staged backup has unexpected files: {entries}")
        _fsync_file(staged_db)
        facts = inspect_database_file(
            ws, staged_db, catalog, spec, spec["start_version"]
        )
        size = staged_db.stat().st_size
        digest = _sha256_file(staged_db)
        metadata: dict[str, Any] = {
            "format": BACKUP_FORMAT,
            "format_version": 1,
            "synthetic_only": True,
            "created_at": _utc_now(),
            "workspace_id": ws.workspace_id,
            "nonce": ws.nonce,
            "database_file": "backup.sqlite3",
            "database_size_bytes": size,
            "digest_algorithm": "sha256",
            "sha256": digest,
            "sqlite_user_version": facts["sqlite_user_version"],
            "schema_fingerprint": facts["schema_fingerprint"],
            "legacy_snapshot_sha256": facts["legacy_snapshot_sha256"],
            "fixture_sha256": _sha256_file(ws.fixture_path),
            "migration_manifest_sha256": catalog.manifest_digest,
            "watermarks": spec["watermarks"],
            "integrity_check": "ok",
            "foreign_key_check": "ok",
            "source": {
                "synthetic": True,
                "backup_api": "sqlite3.Connection.backup (SQLite Online Backup API)",
            },
        }
        meta_path = staging / "backup.json"
        _write_json_exclusive(meta_path, metadata)
        _fsync_file(meta_path)
        _fsync_dir(staging)
        staged_check = _validate_backup_directory(ws, staging, catalog, spec)
        if not staged_check.ok:
            raise BackupVerificationError(
                "staged backup verification failed: " + "; ".join(staged_check.errors)
            )
        if os.path.lexists(final_dir):
            raise SafetyBoundaryError(f"refusing to overwrite existing backup target: {name}")
        os.rename(staging, final_dir)
        staging = None
        _fsync_dir(ws.backup_root)
        published = verify_backup(ws, name, catalog)
        if not published.ok:
            _remove_path(final_dir)
            _fsync_dir(ws.backup_root)
            raise BackupVerificationError(
                "published backup verification failed: " + "; ".join(published.errors)
            )
        return published.metadata or metadata
    except BaseException:
        if staging is not None and os.path.lexists(staging):
            _remove_path(staging)
        raise


def apply_migration_chain(
    conn: sqlite3.Connection,
    catalog: MigrationCatalog,
    *,
    sql_overrides: dict[int, str] | None = None,
    step_hook: Callable[[int, str], None] | None = None,
) -> list[int]:
    """在给定连接上按步事务迁移；失败步骤回滚，不到目标则抛错。"""
    conn.execute("PRAGMA foreign_keys=ON")
    current = int(conn.execute("PRAGMA user_version").fetchone()[0])
    if current > catalog.target_version:
        raise UnsupportedVersionError(
            f"future schema version {current} > target {catalog.target_version}"
        )
    if current not in SUPPORTED_SOURCE_VERSIONS:
        raise UnsupportedVersionError(f"unsupported source version {current}")
    applied: list[int] = []
    for step in catalog.steps:
        if step.number <= current:
            continue
        if step.number > catalog.target_version:
            break
        override = None if sql_overrides is None else sql_overrides.get(step.number)
        _apply_single_step(
            conn, step, sql_override=override, step_hook=step_hook
        )
        applied.append(step.number)
    return applied


def _guard_publish_target(ws: Workspace, parent: Path, target: Path) -> Path:
    if not SAFE_NAME_RE.fullmatch(target.stem) or target.suffix != ".sqlite3":
        raise SafetyBoundaryError("target name must be simple [a-z0-9-].sqlite3")
    if os.path.islink(parent) or parent.resolve() != parent:
        raise SafetyBoundaryError("target parent directory is unsafe")
    if parent.parent.resolve() != ws.root.resolve():
        raise SafetyBoundaryError("target parent escapes workspace")
    t = Path(os.path.abspath(target))
    if t.parent != parent:
        raise SafetyBoundaryError("target path escapes target directory")
    if os.path.lexists(t):
        raise SafetyBoundaryError(f"refusing to overwrite existing target: {t.name}")
    for suffix in SIDECAR_SUFFIXES:
        if os.path.lexists(str(t) + suffix):
            raise SafetyBoundaryError(f"refusing target with leftover sidecar ({suffix})")
    return t


def run_isolated_migration(
    ws: Workspace,
    backup_name: str,
    target_name: str,
    catalog: MigrationCatalog | None = None,
    *,
    sql_overrides: dict[int, str] | None = None,
    step_hook: Callable[[int, str], None] | None = None,
    after_migration_hook: Callable[[Path], None] | None = None,
    free_bytes_fn: Callable[[Path], int] | None = None,
) -> dict[str, Any]:
    """从已验证备份复制隔离副本，按步迁移并验证通过后发布新目标。"""
    catalog = catalog or load_migration_catalog()
    spec = load_fixture_spec(ws)
    preflight = check_preconditions(ws, catalog, free_bytes_fn=free_bytes_fn)
    target_path = _guard_publish_target(
        ws, ws.target_root, ws.target_root / f"{target_name}.sqlite3"
    )
    backup_check = verify_backup(ws, backup_name, catalog)
    if not backup_check.ok or backup_check.metadata is None:
        raise BackupVerificationError(
            "backup verification failed before migration: " + "; ".join(backup_check.errors)
        )
    meta = backup_check.metadata
    if meta["sqlite_user_version"] != preflight.source_version:
        raise BackupVerificationError("backup version does not match preflight source version")
    if meta["legacy_snapshot_sha256"] != preflight.legacy_snapshot_sha256:
        raise BackupVerificationError("backup legacy snapshot does not match source preflight")
    backup_db = ws.backup_root / backup_name / "backup.sqlite3"
    _lstat_regular_no_alias(backup_db, "backup database")
    backup_tree_before = _tree_snapshot(ws.backup_root / backup_name)
    staging: Path | None = Path(
        tempfile.mkdtemp(prefix=STAGING_PREFIX + "migration-", dir=str(ws.work_root))
    )
    working_db = staging / "working.sqlite3"
    published = False
    published_identity: tuple[int, int] | None = None
    try:
        digest = hashlib.sha256()
        size = 0
        fd = os.open(working_db, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as out_handle, open(backup_db, "rb") as in_handle:
            while True:
                chunk = in_handle.read(1024 * 1024)
                if not chunk:
                    break
                out_handle.write(chunk)
                digest.update(chunk)
                size += len(chunk)
            out_handle.flush()
            os.fsync(out_handle.fileno())
        if size != meta["database_size_bytes"] or digest.hexdigest() != meta["sha256"]:
            raise BackupVerificationError("isolated working copy digest/size mismatch")
        _fsync_file(working_db)
        inspect_database_file(ws, working_db, catalog, spec, preflight.source_version)
        conn = sqlite3.connect(str(working_db), isolation_level=None, timeout=SQLITE_TIMEOUT_SECONDS)
        try:
            applied = apply_migration_chain(
                conn,
                catalog,
                sql_overrides=sql_overrides,
                step_hook=step_hook,
            )
        finally:
            conn.close()
        if after_migration_hook is not None:
            after_migration_hook(working_db)
        entries = sorted(p.name for p in staging.iterdir())
        if entries != ["working.sqlite3"]:
            raise MigrationExecutionError(
                f"migration staging has unexpected files after migration: {entries}"
            )
        final_facts = inspect_database_file(
            ws, working_db, catalog, spec, catalog.target_version
        )
        if applied != preflight.steps:
            raise MigrationExecutionError(
                f"applied migration steps mismatch: expected {preflight.steps}, got {applied}"
            )
        if _sha256_file(ws.source_path) != preflight.source_sha256:
            raise DatabaseVerificationError("source changed during isolated migration")
        if _tree_snapshot(ws.backup_root / backup_name) != backup_tree_before:
            raise BackupVerificationError("backup changed during isolated migration")
        _guard_publish_target(
            ws, ws.target_root, ws.target_root / f"{target_name}.sqlite3"
        )
        try:
            os.link(working_db, target_path)
        except FileExistsError as exc:
            raise SafetyBoundaryError(
                f"refusing to overwrite existing target: {target_path.name}"
            ) from exc
        published = True
        st = os.lstat(target_path)
        published_identity = (st.st_dev, st.st_ino)
        _fsync_dir(ws.target_root)
        os.unlink(working_db)
        _fsync_dir(ws.target_root)
        shutil.rmtree(staging)
        staging = None
        post_facts = inspect_database_file(
            ws, target_path, catalog, spec, catalog.target_version
        )
        target_sha = _sha256_file(target_path)
        if _sha256_file(ws.source_path) != preflight.source_sha256:
            raise DatabaseVerificationError("source changed during target publish")
        if _tree_snapshot(ws.backup_root / backup_name) != backup_tree_before:
            raise BackupVerificationError("backup changed during target publish")
        return {
            "source_version": preflight.source_version,
            "target_version": catalog.target_version,
            "applied_steps": applied,
            "applied_step_hashes": [
                {"number": number, "sha256": catalog.step(number).sha256}
                for number in applied
            ],
            "migration_manifest_sha256": catalog.manifest_digest,
            "idempotent_noop": not applied,
            "backup_name": backup_name,
            "backup_sha256": meta["sha256"],
            "target_name": target_path.name,
            "target_sha256": target_sha,
            "schema_fingerprint": post_facts["schema_fingerprint"],
            "schema_matches_fresh_25": True,
            "legacy_snapshot_sha256": post_facts["legacy_snapshot_sha256"],
            "integrity_check": post_facts["integrity_check"],
            "foreign_key_check": post_facts["foreign_key_check"],
            "source_unchanged": True,
            "backup_unchanged": True,
            "target_watermarks": {
                "character_permission_version": 2,
                "conversation_version": 3,
                "settings_version": 5,
                "tombstone_seq": spec["tombstone_seq"],
                "revoked_grant_version": 3,
                "adaptive_pacing": (
                    0
                    if spec["start_version"] == 23
                    else spec["adaptive_pacing_existing"]
                ),
            },
        }
    except BaseException:
        if published and os.path.lexists(target_path) and not os.path.islink(target_path):
            try:
                st = os.lstat(target_path)
                if published_identity == (st.st_dev, st.st_ino):
                    os.unlink(target_path)
                    _fsync_dir(ws.target_root)
            except OSError:
                pass
        if staging is not None and os.path.lexists(staging):
            _remove_path(staging)
        raise


def restore_from_backup(
    ws: Workspace,
    backup_name: str,
    restore_name: str,
    catalog: MigrationCatalog | None = None,
) -> dict[str, Any]:
    """从已验证备份独立恢复旧版到 restores/ 下的新目标（不覆盖）。"""
    catalog = catalog or load_migration_catalog()
    spec = load_fixture_spec(ws)
    backup_check = verify_backup(ws, backup_name, catalog)
    if not backup_check.ok or backup_check.metadata is None:
        raise BackupVerificationError(
            "backup verification failed before restore: " + "; ".join(backup_check.errors)
        )
    meta = backup_check.metadata
    restore_path = _guard_publish_target(
        ws, ws.restore_root, ws.restore_root / f"{restore_name}.sqlite3"
    )
    backup_db = ws.backup_root / backup_name / "backup.sqlite3"
    _lstat_regular_no_alias(backup_db, "backup database")
    backup_tree_before = _tree_snapshot(ws.backup_root / backup_name)
    staging = ws.restore_root / (
        f"{STAGING_PREFIX}restore-{uuid.uuid4().hex}.partial"
    )
    published = False
    published_identity: tuple[int, int] | None = None
    try:
        digest = hashlib.sha256()
        size = 0
        fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as out_handle, open(backup_db, "rb") as in_handle:
            while True:
                chunk = in_handle.read(1024 * 1024)
                if not chunk:
                    break
                out_handle.write(chunk)
                digest.update(chunk)
                size += len(chunk)
            out_handle.flush()
            os.fsync(out_handle.fileno())
        if size != meta["database_size_bytes"] or digest.hexdigest() != meta["sha256"]:
            raise BackupVerificationError("restored staging size/digest mismatch")
        _fsync_file(staging)
        facts = inspect_database_file(
            ws, staging, catalog, spec, meta["sqlite_user_version"]
        )
        if facts["legacy_snapshot_sha256"] != meta["legacy_snapshot_sha256"]:
            raise BackupVerificationError("restored legacy snapshot mismatch")
        _guard_publish_target(
            ws, ws.restore_root, ws.restore_root / f"{restore_name}.sqlite3"
        )
        try:
            os.link(staging, restore_path)
        except FileExistsError as exc:
            raise SafetyBoundaryError(
                f"refusing to overwrite existing restore target: {restore_path.name}"
            ) from exc
        published = True
        st = os.lstat(restore_path)
        published_identity = (st.st_dev, st.st_ino)
        _fsync_dir(ws.restore_root)
        os.unlink(staging)
        _fsync_dir(ws.restore_root)
        post = inspect_database_file(
            ws, restore_path, catalog, spec, meta["sqlite_user_version"]
        )
        restored_sha = _sha256_file(restore_path)
        if restored_sha != meta["sha256"]:
            raise BackupVerificationError("restored file digest mismatch")
        if _tree_snapshot(ws.backup_root / backup_name) != backup_tree_before:
            raise BackupVerificationError("backup changed during restore")
        return {
            "restore_name": restore_path.name,
            "source_version": meta["sqlite_user_version"],
            "sha256": restored_sha,
            "schema_fingerprint": post["schema_fingerprint"],
            "legacy_snapshot_sha256": post["legacy_snapshot_sha256"],
            "integrity_check": post["integrity_check"],
            "foreign_key_check": post["foreign_key_check"],
            "schema_matches_fresh_old": True,
            "backup_unchanged": True,
        }
    except BaseException:
        if published and os.path.lexists(restore_path) and not os.path.islink(restore_path):
            try:
                st = os.lstat(restore_path)
                if published_identity == (st.st_dev, st.st_ino):
                    os.unlink(restore_path)
                    _fsync_dir(ws.restore_root)
            except OSError:
                pass
        if os.path.lexists(staging):
            _remove_path(staging)
        raise


def _tree_snapshot(path: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    if not path.exists():
        return snapshot
    for item in sorted(path.rglob("*")):
        if item.is_file() and not item.is_symlink():
            snapshot[str(item.relative_to(path))] = _sha256_file(item)
    return snapshot


def _file_hash(path: Path) -> str:
    return _sha256_file(path)


def _run_end_to_end_case(start_version: int) -> dict[str, Any]:
    catalog = load_migration_catalog()
    ws = Workspace.create()
    try:
        spec = create_legacy_fixture(ws, start_version, catalog)
        source_before = _file_hash(ws.source_path)
        preflight = check_preconditions(ws, catalog)
        if preflight.source_version != start_version:
            raise MigrationDrillError("preflight version mismatch")
        meta = create_verified_backup(ws, "legacy", catalog)
        backup_check = verify_backup(ws, "legacy", catalog)
        if not backup_check.ok:
            raise BackupVerificationError("; ".join(backup_check.errors))
        backup_before = _tree_snapshot(ws.backup_root / "legacy")
        migration = run_isolated_migration(ws, "legacy", "migrated", catalog)
        target_before = _file_hash(ws.target_root / "migrated.sqlite3")
        restored = restore_from_backup(
            ws, "legacy", f"legacy-v{start_version}-restored", catalog
        )
        if restored["source_version"] != start_version:
            raise MigrationDrillError("old-version restore returned wrong version")
        if _file_hash(ws.source_path) != source_before:
            raise DatabaseVerificationError("source changed during end-to-end drill")
        if _tree_snapshot(ws.backup_root / "legacy") != backup_before:
            raise BackupVerificationError("backup changed during end-to-end drill")
        if _file_hash(ws.target_root / "migrated.sqlite3") != target_before:
            raise DatabaseVerificationError("migrated target changed after restore test")
        if _file_hash(ws.restore_root / f"legacy-v{start_version}-restored.sqlite3") != meta["sha256"]:
            raise BackupVerificationError("restored old-version digest mismatch")
        return {
            "source_version": start_version,
            "target_version": 25,
            "applied_steps": migration["applied_steps"],
            "applied_step_hashes": migration["applied_step_hashes"],
            "migration_manifest_sha256": catalog.manifest_digest,
            "backup_sha256": meta["sha256"],
            "target_sha256": migration["target_sha256"],
            "old_restore_version": restored["source_version"],
            "old_restore_sha256": restored["sha256"],
            "schema_matches_fresh_25": migration["schema_matches_fresh_25"],
            "schema_matches_fresh_old": restored["schema_matches_fresh_old"],
            "legacy_snapshot_sha256": migration["legacy_snapshot_sha256"],
            "adaptive_pacing": migration["target_watermarks"]["adaptive_pacing"],
            "integrity_check": migration["integrity_check"],
            "foreign_key_check": migration["foreign_key_check"],
            "source_unchanged": True,
            "backup_unchanged": True,
            "backup_verified": True,
            "old_version_restorable": True,
        }
    finally:
        ws.cleanup()


def _drill_v23() -> dict[str, Any]:
    return _run_end_to_end_case(23)


def _drill_v24() -> dict[str, Any]:
    return _run_end_to_end_case(24)


def _drill_v25_idempotent() -> dict[str, Any]:
    catalog = load_migration_catalog()
    ws = Workspace.create()
    try:
        create_legacy_fixture(ws, 25, catalog)
        source_before = _file_hash(ws.source_path)
        check_preconditions(ws, catalog)
        meta = create_verified_backup(ws, "legacy", catalog)
        backup_before = _tree_snapshot(ws.backup_root / "legacy")
        first = run_isolated_migration(ws, "legacy", "migrated-a", catalog)
        if first["applied_steps"] or not first["idempotent_noop"]:
            raise MigrationDrillError("v25 rerun applied SQL or was not idempotent")
        target_a = ws.target_root / "migrated-a.sqlite3"
        target_a_before = _file_hash(target_a)
        # 同目标重跑必须拒绝覆盖（由 _guard_publish_target 验证）。
        try:
            run_isolated_migration(ws, "legacy", "migrated-a", catalog)
        except SafetyBoundaryError:
            pass
        else:
            raise MigrationDrillError("v25 rerun overwrote existing target")
        if _file_hash(target_a) != target_a_before:
            raise DatabaseVerificationError("existing v25 target changed after rerun refusal")
        second = run_isolated_migration(ws, "legacy", "migrated-b", catalog)
        if first["applied_steps"] or second["applied_steps"]:
            raise MigrationDrillError("v25 second rerun was not idempotent")
        if second["target_sha256"] != meta["sha256"] or first["target_sha256"] != meta["sha256"]:
            raise DatabaseVerificationError("v25 idempotent target digest differs from source backup")
        if _file_hash(ws.source_path) != source_before:
            raise DatabaseVerificationError("v25 source changed during idempotent reruns")
        if _tree_snapshot(ws.backup_root / "legacy") != backup_before:
            raise BackupVerificationError("v25 backup changed during idempotent reruns")
        restored = restore_from_backup(ws, "legacy", "v25-restored", catalog)
        if restored["source_version"] != 25 or restored["sha256"] != meta["sha256"]:
            raise DatabaseVerificationError("v25 backup restore verification failed")
        return {
            "source_version": 25,
            "applied_steps_first": first["applied_steps"],
            "applied_steps_second": second["applied_steps"],
            "idempotent": True,
            "target_a_unchanged_after_rerun_refusal": True,
            "target_sha256_matches_source_backup": True,
            "source_unchanged": True,
            "backup_unchanged": True,
            "backup_verified": True,
            "restore_ok": True,
        }
    finally:
        ws.cleanup()


def _drill_sql_failure_recover() -> dict[str, Any]:
    catalog = load_migration_catalog()
    ws = Workspace.create()
    try:
        spec = create_legacy_fixture(ws, 24, catalog)
        check_preconditions(ws, catalog)
        meta = create_verified_backup(ws, "legacy", catalog)
        source_before = _file_hash(ws.source_path)
        backup_before = _tree_snapshot(ws.backup_root / "legacy")
        bad_sql = (
            catalog.step(25).sql
            + "\nCREATE TABLE injected_rollback_marker(x INTEGER);\n"
            + "SELECT * FROM injected_missing_table;\n"
        )
        try:
            run_isolated_migration(
                ws,
                "legacy",
                "failed-target",
                catalog,
                sql_overrides={25: bad_sql},
            )
        except MigrationExecutionError as exc:
            failure = str(exc)
        else:
            raise MigrationDrillError("migration SQL failure was not rejected")
        failed_target = ws.target_root / "failed-target.sqlite3"
        if os.path.lexists(failed_target):
            raise MigrationDrillError("failed migration published a target")
        if list(ws.work_root.glob(STAGING_PREFIX + "*")):
            raise MigrationDrillError("failed migration left work staging")
        if list(ws.target_root.glob(STAGING_PREFIX + "*")):
            raise MigrationDrillError("failed migration left target staging")
        if _file_hash(ws.source_path) != source_before:
            raise DatabaseVerificationError("source changed after failed migration")
        if _tree_snapshot(ws.backup_root / "legacy") != backup_before:
            raise BackupVerificationError("backup changed after failed migration")
        restored = restore_from_backup(ws, "legacy", "recovered-v24", catalog)
        if restored["source_version"] != 24 or restored["sha256"] != meta["sha256"]:
            raise DatabaseVerificationError("old version restore after failure mismatch")
        retry = run_isolated_migration(ws, "legacy", "retried", catalog)
        if retry["applied_steps"] != [25]:
            raise MigrationDrillError(f"retry applied unexpected steps: {retry['applied_steps']}")
        if _file_hash(ws.source_path) != source_before:
            raise DatabaseVerificationError("source changed after retry")
        if _tree_snapshot(ws.backup_root / "legacy") != backup_before:
            raise BackupVerificationError("backup changed after retry")
        return {
            "sql_failure_rejected": True,
            "error": failure,
            "no_target_published": True,
            "staging_cleaned": True,
            "old_version_restore_version": restored["source_version"],
            "old_version_restore_sha256": restored["sha256"],
            "retry_applied_steps": retry["applied_steps"],
            "retry_target_sha256": retry["target_sha256"],
            "source_unchanged": True,
            "backup_unchanged": True,
        }
    finally:
        ws.cleanup()


def _drill_deterministic_interruption() -> dict[str, Any]:
    catalog = load_migration_catalog()
    ws = Workspace.create()
    try:
        create_legacy_fixture(ws, 24, catalog)
        check_preconditions(ws, catalog)
        meta = create_verified_backup(ws, "legacy", catalog)
        source_before = _file_hash(ws.source_path)
        backup_before = _tree_snapshot(ws.backup_root / "legacy")
        child_code = (
            "import os, sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import migration_drill as m\n"
            "ws = m.Workspace.open(sys.argv[2])\n"
            "catalog = m.load_migration_catalog()\n"
            "def hook(version, phase):\n"
            "    if version == 25 and phase == 'before_commit':\n"
            "        os._exit(m.MIGRATION_INTERRUPT_EXIT_CODE)\n"
            "m.run_isolated_migration(ws, sys.argv[3], sys.argv[4], catalog, step_hook=hook)\n"
            "os._exit(0)\n"
        )
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                child_code,
                str(HERE),
                str(ws.root),
                "legacy",
                "interrupted-target",
            ],
            capture_output=True,
            text=True,
            timeout=CHILD_TIMEOUT_SECONDS,
            env=env,
            check=False,
        )
        if proc.returncode != MIGRATION_INTERRUPT_EXIT_CODE:
            raise MigrationDrillError(
                f"interruption child returned {proc.returncode}: {proc.stderr.strip()}"
            )
        if os.path.lexists(ws.target_root / "interrupted-target.sqlite3"):
            raise MigrationDrillError("interrupted migration published target")
        residue = list(ws.work_root.glob(STAGING_PREFIX + "*"))
        if not residue:
            raise MigrationDrillError("expected identifiable work staging residue after kill")
        if _file_hash(ws.source_path) != source_before:
            raise DatabaseVerificationError("source changed during interrupted migration")
        if _tree_snapshot(ws.backup_root / "legacy") != backup_before:
            raise BackupVerificationError("backup changed during interrupted migration")
        reopened = Workspace.open(ws.root)
        removed_first = reopened.cleanup_staging()
        removed_second = reopened.cleanup_staging()
        if not removed_first or removed_second:
            raise MigrationDrillError(
                f"staging cleanup not precise/idempotent: {removed_first} / {removed_second}"
            )
        if os.path.lexists(ws.target_root / "interrupted-target.sqlite3"):
            raise MigrationDrillError("cleanup or retry target unexpectedly exists")
        restored = restore_from_backup(reopened, "legacy", "recovered-old", catalog)
        if restored["source_version"] != 24 or restored["sha256"] != meta["sha256"]:
            raise DatabaseVerificationError("old version restore after interruption mismatch")
        retry = run_isolated_migration(reopened, "legacy", "retried", catalog)
        if retry["applied_steps"] != [25]:
            raise MigrationDrillError(f"retry applied unexpected steps: {retry['applied_steps']}")
        if _file_hash(ws.source_path) != source_before:
            raise DatabaseVerificationError("source changed after interrupted retry")
        if _tree_snapshot(ws.backup_root / "legacy") != backup_before:
            raise BackupVerificationError("backup changed after interrupted retry")
        return {
            "interruption_exit_code": proc.returncode,
            "no_target_published": True,
            "staging_residue_detected": True,
            "cleanup_removed_first": removed_first,
            "cleanup_second_empty": True,
            "old_version_restore_version": restored["source_version"],
            "old_version_restore_sha256": restored["sha256"],
            "retry_applied_steps": retry["applied_steps"],
            "retry_target_sha256": retry["target_sha256"],
            "source_unchanged": True,
            "backup_unchanged": True,
        }
    finally:
        ws.cleanup()


def _drill_rejections() -> dict[str, Any]:
    catalog = load_migration_catalog()
    result: dict[str, Any] = {}
    # future version
    ws = Workspace.create()
    try:
        create_legacy_fixture(ws, 25, catalog)
        conn = sqlite3.connect(ws.source_path)
        conn.execute("PRAGMA user_version=26")
        conn.commit()
        conn.close()
        try:
            check_preconditions(ws, catalog)
        except UnsupportedVersionError:
            result["future_version_rejected"] = True
        else:
            raise MigrationDrillError("future version was accepted")
    finally:
        ws.cleanup()
    # wrong version (v24 schema claims v25)
    ws = Workspace.create()
    try:
        create_legacy_fixture(ws, 24, catalog)
        conn = sqlite3.connect(ws.source_path)
        conn.execute("PRAGMA user_version=25")
        conn.commit()
        conn.close()
        try:
            check_preconditions(ws, catalog)
        except IncompatibleSchemaError:
            result["incompatible_structure_rejected"] = True
        else:
            raise MigrationDrillError("wrong-version schema was accepted")
    finally:
        ws.cleanup()
    # tampered backup
    ws = Workspace.create()
    try:
        create_legacy_fixture(ws, 24, catalog)
        check_preconditions(ws, catalog)
        create_verified_backup(ws, "legacy", catalog)
        source_before = _file_hash(ws.source_path)
        backup_db = ws.backup_root / "legacy" / "backup.sqlite3"
        data = bytearray(backup_db.read_bytes())
        data[len(data) // 2] ^= 0x01
        backup_db.write_bytes(bytes(data))
        tampered_sha = _sha256_file(backup_db)
        if verify_backup(ws, "legacy", catalog).ok:
            raise MigrationDrillError("tampered backup verified as clean")
        try:
            run_isolated_migration(ws, "legacy", "tampered-target", catalog)
        except BackupVerificationError:
            pass
        else:
            raise MigrationDrillError("tampered backup migration was not rejected")
        if os.path.lexists(ws.target_root / "tampered-target.sqlite3"):
            raise MigrationDrillError("tampered backup migration published target")
        if _sha256_file(ws.source_path) != source_before:
            raise DatabaseVerificationError("source changed after tampered backup rejection")
        if _sha256_file(backup_db) != tampered_sha:
            raise DatabaseVerificationError("tampered backup modified by tool")
        result["tampered_backup_rejected"] = True
        result["tampered_backup_no_publish"] = True
    finally:
        ws.cleanup()
    # corrupted source
    ws = Workspace.create()
    try:
        create_legacy_fixture(ws, 24, catalog)
        source = ws.source_path
        size = source.stat().st_size
        with open(source, "r+b") as handle:
            handle.seek(4096)
            handle.write(b"\xa5" * min(2048, size - 4096))
            handle.flush()
            os.fsync(handle.fileno())
        source_sha = _sha256_file(source)
        try:
            check_preconditions(ws, catalog)
        except (DatabaseVerificationError, IncompatibleSchemaError):
            result["corrupted_source_rejected"] = True
        else:
            raise MigrationDrillError("corrupted source was accepted")
        if list(ws.backup_root.iterdir()) or list(ws.target_root.iterdir()):
            raise MigrationDrillError("corrupted source produced backup/target")
        if _sha256_file(source) != source_sha:
            raise DatabaseVerificationError("corrupted source modified by tool")
    finally:
        ws.cleanup()
    # insufficient disk space
    ws = Workspace.create()
    try:
        create_legacy_fixture(ws, 24, catalog)
        try:
            check_preconditions(ws, catalog, free_bytes_fn=lambda _p: 0)
        except DiskSpaceError:
            result["insufficient_space_rejected"] = True
        else:
            raise MigrationDrillError("insufficient disk space was accepted")
        if list(ws.backup_root.iterdir()) or list(ws.target_root.iterdir()):
            raise MigrationDrillError("preflight failure produced backup/target")
    finally:
        ws.cleanup()
    return result


def run_migration_drill() -> dict[str, Any]:
    scenarios: tuple[tuple[str, Callable[[], dict[str, Any]]], ...] = (
        ("v23_to_25", _drill_v23),
        ("v24_to_25", _drill_v24),
        ("v25_idempotent", _drill_v25_idempotent),
        ("sql_failure_rollback_recover", _drill_sql_failure_recover),
        ("deterministic_interruption_recover", _drill_deterministic_interruption),
        ("rejections", _drill_rejections),
    )
    report: dict[str, Any] = {
        "format": REPORT_FORMAT,
        "synthetic_only": True,
        "sql_layer_only": True,
        "status": "ok",
        "scenarios": {},
    }
    for name, runner in scenarios:
        try:
            detail = runner()
        except Exception as exc:  # noqa: BLE001 - drill reports all failures
            report["status"] = "failed"
            report["scenarios"][name] = {
                "passed": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
        else:
            report["scenarios"][name] = {"passed": True, **detail}
    prune_runtime_root()
    return report


def run_unit_tests() -> int:
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    loader = unittest.TestLoader()
    suite = loader.discover(
        str(HERE), pattern="test_migration_drill.py", top_level_dir=str(HERE)
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    prune_runtime_root()
    return 0 if result.wasSuccessful() else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "D02 隔离迁移演练：读取仓库实际编号 SQL 001..025 与 SHA-256 清单，"
            "仅在工具生成的临时合成工作区验证 SQL 迁移层。无外部路径参数。"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="执行隔离迁移 JSON 演练")
    subparsers.add_parser("test", help="运行 D02 单元测试")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "drill":
            report = run_migration_drill()
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if report["status"] == "ok" else 1
        if args.command == "test":
            return run_unit_tests()
    finally:
        prune_runtime_root()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
