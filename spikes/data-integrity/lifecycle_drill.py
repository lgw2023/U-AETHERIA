#!/usr/bin/env python3
"""D03 合成数据导出/隔离导入 + D04 副本空间回收演练。

仅测试用途：
- 本模块定义的导出包是 *test-only* 固定目录/JSON/JSONL 格式，不是
  docs/specifications/portable-export.md 提案的正式格式，禁止与正式包混用。
- 仅操作本工具在 spikes/data-integrity/.runtime/life-* 生成的临时合成库与合成包；
  CLI 不接收外部数据库/包/目录路径。不运行 Host/Core，不读取真实或日用数据。
"""
from __future__ import annotations

import argparse
import dataclasses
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
from typing import Any, Callable

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import migration_drill as md  # noqa: E402

RUNTIME_DIR = md.RUNTIME_DIR
WORKSPACE_PREFIX = "life-"
WORKSPACE_MANIFEST_NAME = "lifecycle-workspace.json"
SOURCE_META_NAME = "source-meta.json"
STAGING_PREFIX = ".staging-"
SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")

TEST_FORMAT_ID = "u-aetheria.test-only.d03-fixture-export"
TEST_FORMAT_STATUS = "test-only-not-a-production-format"
TEST_FORMAT_VERSION = 1
TEST_EXPORT_KIND = "test_only_personal_archive"
TEST_USER_VERSION = 1
REPORT_FORMAT = "u-aetheria-lifecycle-dry-run-report-v1"
WORKSPACE_FORMAT = "u-aetheria-lifecycle-drill-workspace-v1"
SOURCE_META_FORMAT = "u-aetheria-lifecycle-synthetic-source-v1"
SAFE_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
CHILD_TIMEOUT_SECONDS = 15.0
IMPORT_INTERRUPT_EXIT_CODE = 95
OPTIMIZE_INTERRUPT_EXIT_CODE = 94
FILL_ROW_COUNT = 450
FILL_PAYLOAD_LENGTH = 700
SPACE_HEADROOM_BYTES = 1024 * 1024

OWNER_ID = "owner-alpha"
CHAR_ID = "char-alpha"
OTHER_CHAR_ID = "char-alpha-2"
OTHER_OWNER_ID = "owner-beta"
OTHER_OWNER_CHAR_ID = "char-beta"
DISPOSABLE_TABLE = "disposable_fill"

SENTINEL_CREDENTIAL = "SENTINEL-CREDENTIAL-SECRET-DO-NOT-EXPORT"
SENTINEL_RESTRICTED = "SENTINEL-RESTRICTED-MEMORY-DO-NOT-EXPORT"
SENTINEL_DELETED = "SENTINEL-DELETED-CONTENT-DO-NOT-EXPORT"
SENTINEL_OTHER_CHAR = "SENTINEL-OTHER-CHAR-DO-NOT-EXPORT"
SENTINEL_OTHER_OWNER = "SENTINEL-OTHER-OWNER-DO-NOT-EXPORT"
SENTINEL_GRANT = "SENTINEL-GRANT-STATE-DO-NOT-EXPORT"
EXCLUDED_SENTINELS = (
    SENTINEL_CREDENTIAL,
    SENTINEL_RESTRICTED,
    SENTINEL_DELETED,
    SENTINEL_OTHER_CHAR,
    SENTINEL_OTHER_OWNER,
    SENTINEL_GRANT,
)
ALLOWED_CONTENT_STRINGS = (
    "合成所有者 Alpha",
    "合成角色 Alpha",
    "合成联系人一",
    "合成记忆：偏好乌龙茶",
    "合成记忆：常读科幻小说",
)

ALLOWED_FIELDS: dict[str, tuple[str, ...]] = {
    "owner": ("owner_id", "display_name"),
    "character": ("character_id", "owner_id", "display_name", "state", "updated_at"),
    "contact": ("id", "owner_id", "character_id", "name", "relation", "updated_at"),
    "memory": ("id", "owner_id", "character_id", "kind", "content", "version", "updated_at"),
    "tombstone": ("owner_id", "character_id", "entity_type", "entity_id", "deleted_at"),
}
PAYLOAD_FILES: tuple[str, ...] = (
    "owner/owner.json",
    "characters/character.json",
    "data/contacts.jsonl",
    "data/memories.jsonl",
    "tombstones/tombstones.jsonl",
)
CHECKSUMS_FILE = "checksums/sha256sums.txt"
MANIFEST_FILE = "manifest.json"
EXPECTED_DIRS = {"owner", "characters", "data", "tombstones", "checksums"}
EXPECTED_FILES = set(PAYLOAD_FILES) | {CHECKSUMS_FILE, MANIFEST_FILE}
EXCLUDED_CATEGORIES = (
    "sensitive_credentials",
    "permission_grants",
    "restricted_memories",
    "deleted_memories",
    "other_scopes",
    "disposable_fill",
)
INCLUDED_CATEGORIES = ("owner", "characters", "contacts", "memories", "tombstones")

MANIFEST_KEYS = {
    "format_id",
    "format_status",
    "format_version",
    "export_kind",
    "export_id",
    "created_at",
    "owner_scope",
    "character_ids",
    "included_categories",
    "excluded_categories",
    "allowed_fields",
    "counts",
    "payload_size_bytes",
    "files",
    "payload_sha256",
    "tombstone_watermark",
}

SOURCE_SCHEMA_SQL = """
CREATE TABLE owners(
    owner_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL
);
CREATE TABLE characters(
    character_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(owner_id),
    display_name TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('active','archived')),
    updated_at INTEGER NOT NULL,
    UNIQUE(owner_id, character_id)
);
CREATE TABLE contacts(
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    name TEXT NOT NULL,
    relation TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    FOREIGN KEY(owner_id, character_id) REFERENCES characters(owner_id, character_id)
);
CREATE INDEX contacts_character ON contacts(character_id, updated_at);
CREATE TABLE memories(
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('fact','preference','summary')),
    content TEXT NOT NULL,
    sensitivity TEXT NOT NULL CHECK(sensitivity IN ('ordinary','restricted')),
    status TEXT NOT NULL CHECK(status IN ('active','deleted')),
    version INTEGER NOT NULL CHECK(version > 0),
    updated_at INTEGER NOT NULL,
    FOREIGN KEY(owner_id, character_id) REFERENCES characters(owner_id, character_id)
);
CREATE INDEX memories_character ON memories(character_id, updated_at);
CREATE TABLE tombstones(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    entity_type TEXT NOT NULL CHECK(entity_type IN ('memory','contact')),
    entity_id TEXT NOT NULL,
    deleted_at INTEGER NOT NULL,
    PRIMARY KEY(character_id, entity_type, entity_id),
    FOREIGN KEY(owner_id, character_id) REFERENCES characters(owner_id, character_id)
);
CREATE INDEX tombstones_character ON tombstones(character_id, deleted_at);
CREATE TABLE sensitive_credentials(
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    label TEXT NOT NULL,
    secret TEXT NOT NULL
);
CREATE TABLE permission_grants(
    grant_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    category TEXT NOT NULL,
    status TEXT NOT NULL,
    version INTEGER NOT NULL
);
CREATE TABLE disposable_fill(
    id INTEGER PRIMARY KEY,
    data TEXT NOT NULL
);
"""

IMPORT_SCHEMA_SQL = """
CREATE TABLE import_meta(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE owners(
    owner_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL
);
CREATE TABLE characters(
    character_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL REFERENCES owners(owner_id),
    display_name TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('active','archived')),
    updated_at INTEGER NOT NULL,
    UNIQUE(owner_id, character_id)
);
CREATE TABLE contacts(
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    name TEXT NOT NULL,
    relation TEXT NOT NULL,
    updated_at INTEGER NOT NULL,
    FOREIGN KEY(owner_id, character_id) REFERENCES characters(owner_id, character_id)
);
CREATE INDEX contacts_character ON contacts(character_id, updated_at);
CREATE TABLE memories(
    id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('fact','preference','summary')),
    content TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version > 0),
    updated_at INTEGER NOT NULL,
    FOREIGN KEY(owner_id, character_id) REFERENCES characters(owner_id, character_id)
);
CREATE INDEX memories_character ON memories(character_id, updated_at);
CREATE TABLE tombstones(
    owner_id TEXT NOT NULL,
    character_id TEXT NOT NULL,
    entity_type TEXT NOT NULL CHECK(entity_type IN ('memory','contact')),
    entity_id TEXT NOT NULL,
    deleted_at INTEGER NOT NULL,
    PRIMARY KEY(character_id, entity_type, entity_id),
    FOREIGN KEY(owner_id, character_id) REFERENCES characters(owner_id, character_id)
);
CREATE INDEX tombstones_character ON tombstones(character_id, deleted_at);
"""


class LifecycleError(Exception):
    """D03/D04 合成链路的一般失败。"""


class SafetyBoundaryError(LifecycleError):
    """路径、覆盖、链接、来源或清理安全边界被触发。"""


class PackageFormatError(LifecycleError):
    """测试导出包格式标识/版本/清单结构错误。"""


class PackageValidationError(LifecycleError):
    """测试导出包校验、摘要、字段、作用域、关系或水位错误。"""


class ImportExecutionError(LifecycleError):
    """隔离导入事务或发布校验失败。"""


class StorageSpaceError(LifecycleError):
    """D03/D04 预检可用空间不足。"""


class OptimizationError(LifecycleError):
    """D04 空间回收/构建/校验失败。"""


class LifecycleInterrupted(LifecycleError):
    """测试注入的导出/导入/优化中断。"""


@dataclasses.dataclass
class ValidatedPackage:
    manifest: dict[str, Any]
    owner: dict[str, Any]
    character: dict[str, Any]
    contacts: list[dict[str, Any]]
    memories: list[dict[str, Any]]
    tombstones: list[dict[str, Any]]
    path: Path

    @property
    def counts(self) -> dict[str, int]:
        manifest_counts = self.manifest["counts"]
        return {
            "owner": 1,
            "characters": 1,
            "contacts": len(self.contacts),
            "memories": len(self.memories),
            "tombstones": len(self.tombstones),
            "manifest": manifest_counts,
        }


def _prune_runtime_root() -> None:
    md.prune_runtime_root()


def _json_bytes(obj: Any) -> bytes:
    return (
        json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def _is_int(value: Any) -> bool:
    """严格整数：排除 True/False 冒充 1/0。"""
    return isinstance(value, int) and not isinstance(value, bool)


def _strict_json_loads(text: str) -> Any:
    """拒绝任意层级 JSON 对象重复键，避免 json.loads 静默覆盖。"""

    def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate JSON key: {key!r}")
            obj[key] = value
        return obj

    return json.loads(text, object_pairs_hook=reject_duplicate_keys)


def _jsonl_bytes(rows: list[dict[str, Any]]) -> bytes:
    return "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        + "\n"
        for row in rows
    ).encode("utf-8")


def _write_bytes_exclusive(path: Path, data: bytes, mode: int = 0o600) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _write_bytes_replace(path: Path, data: bytes, mode: int = 0o600) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _scan_package_tree(package_dir: Path) -> None:
    if os.path.islink(package_dir) or not package_dir.is_dir():
        raise SafetyBoundaryError("package path must be a non-symlink directory")
    files: set[str] = set()
    dirs: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(package_dir, followlinks=False):
        base = Path(dirpath)
        for name in dirnames:
            entry = base / name
            if os.path.islink(entry):
                raise SafetyBoundaryError("package must not contain symlinks")
            if not entry.is_dir():
                raise SafetyBoundaryError("package directory entry is not a directory")
            dirs.add(str(entry.relative_to(package_dir)))
        for name in filenames:
            entry = base / name
            try:
                st = os.lstat(entry)
            except FileNotFoundError as exc:
                raise SafetyBoundaryError("package file disappeared during scan") from exc
            if stat.S_ISLNK(st.st_mode):
                raise SafetyBoundaryError("package must not contain symlinks")
            if not stat.S_ISREG(st.st_mode):
                raise SafetyBoundaryError("package must contain only regular files")
            if st.st_nlink != 1:
                raise SafetyBoundaryError("package files must not be hardlink aliases")
            files.add(str(entry.relative_to(package_dir)))
    if dirs != EXPECTED_DIRS:
        raise PackageValidationError(
            f"package directory set mismatch: extra={sorted(dirs - EXPECTED_DIRS)}, "
            f"missing={sorted(EXPECTED_DIRS - dirs)}"
        )
    if files != EXPECTED_FILES:
        raise PackageValidationError(
            f"package file set mismatch: extra={sorted(files - EXPECTED_FILES)}, "
            f"missing={sorted(EXPECTED_FILES - files)}"
        )


class Workspace:
    """D03/D04 共用临时合成工作区。"""

    def __init__(self, root: Path, manifest: dict[str, Any]):
        self.root = root
        self.manifest = manifest
        self.workspace_id = manifest["workspace_id"]
        self.nonce = manifest["nonce"]

    @property
    def manifest_path(self) -> Path:
        return self.root / WORKSPACE_MANIFEST_NAME

    @property
    def source_meta_path(self) -> Path:
        return self.root / SOURCE_META_NAME

    @property
    def source_path(self) -> Path:
        return self.root / "source" / "synthetic.sqlite3"

    @property
    def export_root(self) -> Path:
        return self.root / "exports"

    @property
    def package_root(self) -> Path:
        return self.root / "packages"

    @property
    def import_root(self) -> Path:
        return self.root / "imports"

    @property
    def optimized_root(self) -> Path:
        return self.root / "optimized"

    @property
    def work_root(self) -> Path:
        return self.root / "work"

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
            for sub in ("source", "exports", "packages", "imports", "optimized", "work"):
                (root / sub).mkdir(mode=0o700)
            manifest = {
                "format": WORKSPACE_FORMAT,
                "format_version": 1,
                "synthetic_only": True,
                "workspace_id": uuid.uuid4().hex,
                "nonce": secrets.token_hex(16),
                "created_at": md._utc_now(),
            }
            md._write_json_exclusive(root / WORKSPACE_MANIFEST_NAME, manifest)
            md._fsync_dir(root)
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
            raise SafetyBoundaryError("workspace is outside the managed runtime directory")
        if not real.is_dir():
            raise SafetyBoundaryError("workspace does not exist")
        md._lstat_regular_no_alias(real / WORKSPACE_MANIFEST_NAME, "workspace manifest")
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
        for sub in ("source", "exports", "packages", "imports", "optimized", "work"):
            sub_path = real / sub
            if os.path.islink(sub_path) or not sub_path.is_dir():
                raise SafetyBoundaryError(f"workspace subdirectory is unsafe: {sub}")
        return cls(real, manifest)

    def cleanup_staging(self) -> list[str]:
        """只清理当前工作区内 .staging-* 暂存项，不触碰已发布结果或其他工作区。"""
        opened = Workspace.open(self.root)
        removed: list[str] = []
        for base in (
            opened.work_root,
            opened.export_root,
            opened.package_root,
            opened.import_root,
            opened.optimized_root,
        ):
            if os.path.islink(base) or not base.is_dir():
                raise SafetyBoundaryError("workspace subdirectory is unsafe")
            for entry in sorted(base.iterdir()):
                if entry.name.startswith(STAGING_PREFIX):
                    md._remove_path(entry)
                    removed.append(str(entry.relative_to(opened.root)))
        return removed

    def cleanup(self) -> None:
        if not os.path.lexists(self.root):
            _prune_runtime_root()
            return
        opened = Workspace.open(self.root)
        if opened.workspace_id != self.workspace_id or opened.nonce != self.nonce:
            raise SafetyBoundaryError("workspace identity changed; refusing cleanup")
        opened.cleanup_staging()
        shutil.rmtree(opened.root)
        _prune_runtime_root()


def _guard_workspace_file(ws: Workspace, path: Path | str, what: str) -> Path:
    candidate = Path(path)
    if not candidate.is_absolute():
        raise SafetyBoundaryError(f"{what} path must be absolute")
    p = Path(os.path.abspath(candidate))
    if os.path.islink(p):
        raise SafetyBoundaryError(f"{what} must not be a symlink")
    root_real = Path(os.path.realpath(ws.root))
    if not Path(os.path.realpath(p)).is_relative_to(root_real):
        raise SafetyBoundaryError(f"{what} is outside the workspace")
    md._lstat_regular_no_alias(p, what)
    return p


def _guard_direct_child_target(ws: Workspace, parent: Path, target: Path) -> Path:
    if os.path.islink(parent) or Path(os.path.realpath(parent)) != parent:
        raise SafetyBoundaryError("output parent directory is unsafe")
    if parent.parent != ws.root:
        raise SafetyBoundaryError("output parent escapes workspace")
    t = Path(os.path.abspath(target))
    if t.parent != parent:
        raise SafetyBoundaryError("output target escapes parent directory")
    if os.path.lexists(t):
        raise SafetyBoundaryError(f"refusing to overwrite existing target: {t.name}")
    for suffix in SIDECAR_SUFFIXES:
        if os.path.lexists(str(t) + suffix):
            raise SafetyBoundaryError(f"refusing target with leftover sidecar ({suffix})")
    return t


def _source_schema_fingerprint() -> str:
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(SOURCE_SCHEMA_SQL)
        return md._schema_fingerprint(conn)
    finally:
        conn.close()


def _import_schema_fingerprint() -> str:
    conn = sqlite3.connect(":memory:")
    try:
        conn.executescript(IMPORT_SCHEMA_SQL)
        return md._schema_fingerprint(conn)
    finally:
        conn.close()


def _validate_integrity_fk(conn: sqlite3.Connection, label: str) -> dict[str, Any]:
    try:
        integrity = [
            str(row[0]) for row in conn.execute("PRAGMA integrity_check").fetchall()
        ]
        fk = conn.execute("PRAGMA foreign_key_check").fetchall()
    except sqlite3.Error as exc:
        raise LifecycleError(f"{label}: SQLite check failed: {exc}") from exc
    if integrity != ["ok"]:
        raise LifecycleError(f"{label}: integrity_check failed: {integrity[:5]}")
    if fk:
        raise LifecycleError(f"{label}: foreign_key_check returned {len(fk)} row(s)")
    return {"integrity_check": "ok", "foreign_key_check": "ok"}


def _validate_source(ws: Workspace) -> dict[str, Any]:
    md._lstat_regular_no_alias(ws.source_meta_path, "source meta")
    try:
        meta = _strict_json_loads(ws.source_meta_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise SafetyBoundaryError(f"invalid source meta: {exc}") from exc
    required = {
        "format",
        "format_version",
        "workspace_id",
        "nonce",
        "owner_scope",
        "character_ids",
        "schema_fingerprint",
        "tombstone_watermark",
    }
    if not isinstance(meta, dict) or set(meta) != required:
        raise SafetyBoundaryError("source meta has unexpected fields")
    if (
        meta.get("format") != SOURCE_META_FORMAT
        or not _is_int(meta.get("format_version"))
        or meta.get("format_version") != 1
        or meta.get("workspace_id") != ws.workspace_id
        or meta.get("nonce") != ws.nonce
        or meta.get("owner_scope") != OWNER_ID
        or meta.get("character_ids") != [CHAR_ID]
        or meta.get("schema_fingerprint") != _source_schema_fingerprint()
        or not _is_int(meta.get("tombstone_watermark"))
        or meta.get("tombstone_watermark") < 0
    ):
        raise SafetyBoundaryError("source meta does not match this synthetic test model")
    source = _guard_workspace_file(ws, ws.source_path, "synthetic source database")
    try:
        conn = md._connect_ro(source)
    except sqlite3.Error as exc:
        raise LifecycleError(f"cannot open synthetic source: {exc}") from exc
    try:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version != TEST_USER_VERSION:
            raise LifecycleError("synthetic source user_version mismatch")
        if md._schema_fingerprint(conn) != _source_schema_fingerprint():
            raise LifecycleError("synthetic source schema mismatch")
        checks = _validate_integrity_fk(conn, "synthetic source")
        scope_tombstones = {
            (entity_type, entity_id): int(deleted_at)
            for entity_type, entity_id, deleted_at in conn.execute(
                "SELECT entity_type, entity_id, deleted_at FROM tombstones "
                "WHERE owner_id=? AND character_id=? ORDER BY entity_type, entity_id",
                (OWNER_ID, CHAR_ID),
            ).fetchall()
        }
        watermark = max(scope_tombstones.values(), default=0)
        if watermark != meta["tombstone_watermark"]:
            raise LifecycleError("synthetic source tombstone watermark mismatch")
        return {
            "meta": meta,
            "path": str(source),
            "size_bytes": source.stat().st_size,
            "sha256": md._sha256_file(source),
            "scope_tombstones": scope_tombstones,
            "tombstone_watermark": watermark,
            **checks,
        }
    finally:
        conn.close()


def create_synthetic_source(ws: Workspace) -> dict[str, Any]:
    """生成 D03/D04 共用的、仅测试用的小型合成库（含可丢弃填充）。"""
    opened = Workspace.open(ws.root)
    if os.path.lexists(ws.source_path) or os.path.lexists(ws.source_meta_path):
        raise SafetyBoundaryError("synthetic source already exists")
    conn = sqlite3.connect(ws.source_path, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute(f"PRAGMA user_version={TEST_USER_VERSION}")
        conn.executescript(SOURCE_SCHEMA_SQL)
        conn.execute("BEGIN IMMEDIATE")
        conn.executemany(
            "INSERT INTO owners(owner_id,display_name) VALUES(?,?)",
            ((OWNER_ID, "合成所有者 Alpha"), (OTHER_OWNER_ID, "其他作用域所有者")),
        )
        conn.executemany(
            "INSERT INTO characters(character_id,owner_id,display_name,state,updated_at) "
            "VALUES(?,?,?,'active',?)",
            (
                (CHAR_ID, OWNER_ID, "合成角色 Alpha", 1700000000010),
                (OTHER_CHAR_ID, OWNER_ID, "同 Owner 第二角色", 1700000000020),
                (OTHER_OWNER_CHAR_ID, OTHER_OWNER_ID, "其他作用域角色", 1700000000030),
            ),
        )
        conn.executemany(
            "INSERT INTO contacts(id,owner_id,character_id,name,relation,updated_at) "
            "VALUES(?,?,?,?,?,?)",
            (
                ("contact-1", OWNER_ID, CHAR_ID, "合成联系人一", "friend", 1700000000110),
                ("contact-other-char", OWNER_ID, OTHER_CHAR_ID, SENTINEL_OTHER_CHAR, "friend", 1700000000120),
                ("contact-other-owner", OTHER_OWNER_ID, OTHER_OWNER_CHAR_ID, SENTINEL_OTHER_OWNER, "friend", 1700000000130),
            ),
        )
        conn.executemany(
            "INSERT INTO memories(id,owner_id,character_id,kind,content,sensitivity,status,version,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (
                ("mem-1", OWNER_ID, CHAR_ID, "preference", "合成记忆：偏好乌龙茶", "ordinary", "active", 2, 1700000000100),
                ("mem-2", OWNER_ID, CHAR_ID, "fact", "合成记忆：常读科幻小说", "ordinary", "active", 1, 1700000000200),
                ("mem-restricted", OWNER_ID, CHAR_ID, "summary", SENTINEL_RESTRICTED, "restricted", "active", 1, 1700000000300),
                ("mem-deleted", OWNER_ID, CHAR_ID, "preference", SENTINEL_DELETED, "ordinary", "deleted", 3, 1700000000400),
                ("mem-other-char", OWNER_ID, OTHER_CHAR_ID, "fact", SENTINEL_OTHER_CHAR, "ordinary", "active", 1, 1700000000500),
                ("mem-other-owner", OTHER_OWNER_ID, OTHER_OWNER_CHAR_ID, "fact", SENTINEL_OTHER_OWNER, "ordinary", "active", 1, 1700000000600),
            ),
        )
        conn.executemany(
            "INSERT INTO tombstones(owner_id,character_id,entity_type,entity_id,deleted_at) "
            "VALUES(?,?,?,?,?)",
            (
                (OWNER_ID, CHAR_ID, "memory", "mem-deleted", 1700000000900),
                (OWNER_ID, CHAR_ID, "contact", "contact-deleted", 1700000000800),
                (OWNER_ID, OTHER_CHAR_ID, "memory", "mem-other-deleted", 1700000000999),
            ),
        )
        conn.execute(
            "INSERT INTO sensitive_credentials(id,owner_id,label,secret) VALUES(?,?,?,?)",
            ("cred-1", OWNER_ID, "provider_key", SENTINEL_CREDENTIAL),
        )
        conn.execute(
            "INSERT INTO permission_grants(grant_id,owner_id,character_id,category,status,version) "
            "VALUES(?,?,?,?,?,?)",
            ("grant-1", OWNER_ID, CHAR_ID, SENTINEL_GRANT, "granted", 7),
        )
        conn.executemany(
            f"INSERT INTO {DISPOSABLE_TABLE}(id,data) VALUES(?,?)",
            (
                (index, f"FILL-{index:04d}-" + ("z" * FILL_PAYLOAD_LENGTH))
                for index in range(FILL_ROW_COUNT)
            ),
        )
        conn.commit()
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        conn.close()
        for path in (ws.source_path, ws.source_meta_path):
            if os.path.lexists(path):
                md._remove_path(path)
        raise
    conn.close()
    meta = {
        "format": SOURCE_META_FORMAT,
        "format_version": 1,
        "workspace_id": opened.workspace_id,
        "nonce": opened.nonce,
        "owner_scope": OWNER_ID,
        "character_ids": [CHAR_ID],
        "schema_fingerprint": _source_schema_fingerprint(),
        "tombstone_watermark": 1700000000900,
    }
    md._write_json_exclusive(ws.source_meta_path, meta)
    md._fsync_file(ws.source_meta_path)
    md._fsync_dir(ws.root)
    return _validate_source(ws)


def _simulate_source_deletion(
    ws: Workspace,
    entity_type: str,
    entity_id: str,
    deleted_at: int,
    *,
    mark_memory_deleted: bool = False,
) -> dict[str, Any]:
    """仅测试/演练用：在合成源库同作用域模拟后续删除并推进水位。"""
    if entity_type not in ("memory", "contact") or not isinstance(entity_id, str):
        raise LifecycleError("invalid synthetic deletion target")
    if not _is_int(deleted_at) or deleted_at < 0:
        raise LifecycleError("invalid synthetic deletion timestamp")
    _validate_source(ws)
    conn = sqlite3.connect(ws.source_path, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        if mark_memory_deleted:
            if entity_type != "memory":
                raise LifecycleError("only memories can be marked deleted")
            cursor = conn.execute(
                "UPDATE memories SET status='deleted' "
                "WHERE owner_id=? AND character_id=? AND id=?",
                (OWNER_ID, CHAR_ID, entity_id),
            )
            if cursor.rowcount != 1:
                raise LifecycleError("synthetic memory not found for deletion update")
        conn.execute(
            "INSERT INTO tombstones(owner_id,character_id,entity_type,entity_id,deleted_at) "
            "VALUES(?,?,?,?,?) ON CONFLICT(character_id,entity_type,entity_id) "
            "DO UPDATE SET deleted_at=excluded.deleted_at",
            (OWNER_ID, CHAR_ID, entity_type, entity_id, deleted_at),
        )
        conn.commit()
        watermark = int(
            conn.execute(
                "SELECT coalesce(max(deleted_at),0) FROM tombstones "
                "WHERE owner_id=? AND character_id=?",
                (OWNER_ID, CHAR_ID),
            ).fetchone()[0]
        )
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()
    meta = _strict_json_loads(ws.source_meta_path.read_text(encoding="utf-8"))
    meta["tombstone_watermark"] = watermark
    _write_bytes_replace(ws.source_meta_path, _json_bytes(meta))
    md._fsync_file(ws.source_meta_path)
    md._fsync_dir(ws.root)
    return _validate_source(ws)


def _load_source_rows(conn: sqlite3.Connection) -> dict[str, Any]:
    try:
        owner = conn.execute(
            "SELECT owner_id, display_name FROM owners WHERE owner_id=?",
            (OWNER_ID,),
        ).fetchone()
        character = conn.execute(
            "SELECT character_id, owner_id, display_name, state, updated_at "
            "FROM characters WHERE owner_id=? AND character_id=?",
            (OWNER_ID, CHAR_ID),
        ).fetchone()
        contacts = [
            tuple(row)
            for row in conn.execute(
                "SELECT id, owner_id, character_id, name, relation, updated_at "
                "FROM contacts WHERE owner_id=? AND character_id=? ORDER BY id",
                (OWNER_ID, CHAR_ID),
            )
        ]
        memories = [
            tuple(row)
            for row in conn.execute(
                "SELECT id, owner_id, character_id, kind, content, version, updated_at "
                "FROM memories WHERE owner_id=? AND character_id=? "
                "AND sensitivity='ordinary' AND status='active' ORDER BY id",
                (OWNER_ID, CHAR_ID),
            )
        ]
        tombstones = [
            tuple(row)
            for row in conn.execute(
                "SELECT owner_id, character_id, entity_type, entity_id, deleted_at "
                "FROM tombstones WHERE owner_id=? AND character_id=? "
                "ORDER BY entity_type, entity_id",
                (OWNER_ID, CHAR_ID),
            )
        ]
    except sqlite3.Error as exc:
        raise LifecycleError(f"cannot read synthetic export rows: {exc}") from exc
    if owner is None or character is None:
        raise LifecycleError("synthetic source lacks the selected export scope")
    return {
        "owner": dict(zip(ALLOWED_FIELDS["owner"], owner)),
        "character": dict(zip(ALLOWED_FIELDS["character"], character)),
        "contacts": [dict(zip(ALLOWED_FIELDS["contact"], row)) for row in contacts],
        "memories": [dict(zip(ALLOWED_FIELDS["memory"], row)) for row in memories],
        "tombstones": [dict(zip(ALLOWED_FIELDS["tombstone"], row)) for row in tombstones],
    }


def _payload_files(payload: dict[str, Any]) -> dict[str, bytes]:
    return {
        "owner/owner.json": _json_bytes(payload["owner"]),
        "characters/character.json": _json_bytes(payload["character"]),
        "data/contacts.jsonl": _jsonl_bytes(payload["contacts"]),
        "data/memories.jsonl": _jsonl_bytes(payload["memories"]),
        "tombstones/tombstones.jsonl": _jsonl_bytes(payload["tombstones"]),
    }


def _integrity_for_files(files: dict[str, bytes]) -> tuple[dict[str, dict[str, Any]], bytes, str]:
    meta: dict[str, dict[str, Any]] = {}
    lines = []
    for rel in sorted(files):
        data = files[rel]
        sha = md._sha256_bytes(data)
        meta[rel] = {"size": len(data), "sha256": sha}
        lines.append(f"{sha}  {rel}\n")
    checksums = "".join(lines).encode("utf-8")
    payload_sha = md._sha256_bytes(checksums)
    return meta, checksums, payload_sha


def _build_manifest(payload: dict[str, Any], files: dict[str, bytes]) -> dict[str, Any]:
    files_meta, checksums, payload_sha = _integrity_for_files(files)
    watermark = max((row["deleted_at"] for row in payload["tombstones"]), default=0)
    export_seed = json.dumps(
        {
            "owner_scope": OWNER_ID,
            "character_ids": [CHAR_ID],
            "payload_sha256": payload_sha,
            "tombstone_watermark": watermark,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return {
        "format_id": TEST_FORMAT_ID,
        "format_status": TEST_FORMAT_STATUS,
        "format_version": TEST_FORMAT_VERSION,
        "export_kind": TEST_EXPORT_KIND,
        "export_id": "test-" + md._sha256_bytes(export_seed)[:16],
        "created_at": md._utc_now(),
        "owner_scope": OWNER_ID,
        "character_ids": [CHAR_ID],
        "included_categories": list(INCLUDED_CATEGORIES),
        "excluded_categories": list(EXCLUDED_CATEGORIES),
        "allowed_fields": {key: list(value) for key, value in ALLOWED_FIELDS.items()},
        "counts": {
            "owner": 1,
            "characters": 1,
            "contacts": len(payload["contacts"]),
            "memories": len(payload["memories"]),
            "tombstones": len(payload["tombstones"]),
        },
        "payload_size_bytes": sum(len(data) for data in files.values()),
        "files": files_meta,
        "payload_sha256": payload_sha,
        "tombstone_watermark": watermark,
    }


def preview_export(ws: Workspace) -> dict[str, Any]:
    """导出前预览：仅统计/大小/水位，不返回任何内容字段。"""
    _validate_source(ws)
    conn = md._connect_ro(ws.source_path)
    try:
        payload = _load_source_rows(conn)
        files = _payload_files(payload)
        manifest = _build_manifest(payload, files)
        excluded_counts = {
            "sensitive_credentials": conn.execute(
                "SELECT COUNT(*) FROM sensitive_credentials"
            ).fetchone()[0],
            "permission_grants": conn.execute(
                "SELECT COUNT(*) FROM permission_grants"
            ).fetchone()[0],
            "restricted_memories": conn.execute(
                "SELECT COUNT(*) FROM memories WHERE sensitivity='restricted'"
            ).fetchone()[0],
            "deleted_memories": conn.execute(
                "SELECT COUNT(*) FROM memories WHERE status='deleted'"
            ).fetchone()[0],
            "other_scope_records": conn.execute(
                "SELECT COUNT(*) FROM ("
                "SELECT owner_id,character_id FROM contacts "
                "WHERE NOT (owner_id=? AND character_id=?) "
                "UNION ALL SELECT owner_id,character_id FROM memories "
                "WHERE NOT (owner_id=? AND character_id=?) "
                "UNION ALL SELECT owner_id,character_id FROM tombstones "
                "WHERE owner_id<>? OR character_id<>?)",
                (OWNER_ID, CHAR_ID, OWNER_ID, CHAR_ID, OWNER_ID, CHAR_ID),
            ).fetchone()[0],
            "disposable_fill": conn.execute(
                f"SELECT COUNT(*) FROM {DISPOSABLE_TABLE}"
            ).fetchone()[0],
        }
    finally:
        conn.close()
    return {
        "format_id": TEST_FORMAT_ID,
        "format_status": TEST_FORMAT_STATUS,
        "format_version": TEST_FORMAT_VERSION,
        "export_kind": TEST_EXPORT_KIND,
        "owner_scope": OWNER_ID,
        "character_ids": [CHAR_ID],
        "included_categories": list(INCLUDED_CATEGORIES),
        "excluded_categories": list(EXCLUDED_CATEGORIES),
        "counts": manifest["counts"],
        "payload_size_bytes": manifest["payload_size_bytes"],
        "tombstone_watermark": manifest["tombstone_watermark"],
        "excluded_counts": excluded_counts,
        "contains_content": False,
    }


def _write_package_tree(package_dir: Path, payload: dict[str, Any], files: dict[str, bytes]) -> dict[str, Any]:
    package_dir.mkdir(mode=0o700)
    for sub in sorted(EXPECTED_DIRS):
        (package_dir / sub).mkdir(mode=0o700)
    manifest = _build_manifest(payload, files)
    for rel, data in files.items():
        _write_bytes_exclusive(package_dir / rel, data)
    _, checksums, _ = _integrity_for_files(files)
    _write_bytes_exclusive(package_dir / CHECKSUMS_FILE, checksums)
    _write_bytes_exclusive(package_dir / MANIFEST_FILE, _json_bytes(manifest))
    for dirpath, _dirnames, _filenames in os.walk(package_dir):
        md._fsync_dir(Path(dirpath))
    return manifest


def _guard_package_path(
    ws: Workspace, package_dir: Path | str, *, allow_staging: bool = False
) -> Path:
    candidate = Path(package_dir)
    if not candidate.is_absolute():
        raise SafetyBoundaryError("package path must be absolute")
    p = Path(os.path.abspath(candidate))
    if os.path.islink(p):
        raise SafetyBoundaryError("package path must not be a symlink")
    allowed_parents = (ws.export_root, ws.package_root)
    if p.parent not in allowed_parents:
        raise SafetyBoundaryError("package must be a direct child of workspace exports/packages")
    if os.path.islink(p.parent) or Path(os.path.realpath(p.parent)) != p.parent:
        raise SafetyBoundaryError("package parent directory is unsafe")
    if p.parent.parent != ws.root:
        raise SafetyBoundaryError("package parent escapes workspace")
    if not p.is_dir():
        raise SafetyBoundaryError("package directory not found")
    if not allow_staging and not SAFE_NAME_RE.fullmatch(p.name):
        raise SafetyBoundaryError("package name must be simple [a-z0-9-]")
    return p


def _assert_no_sentinels(package_dir: Path) -> None:
    for path in sorted(package_dir.rglob("*")):
        if path.is_file() and not path.is_symlink():
            raw = path.read_bytes()
            for sentinel in EXCLUDED_SENTINELS:
                if sentinel.encode("utf-8") in raw:
                    raise PackageValidationError("excluded sentinel content leaked into package")


def validate_package(
    ws: Workspace, package_dir: Path | str, *, allow_staging: bool = False
) -> ValidatedPackage:
    """严格校验仅测试用途的固定目录/JSON/JSONL 导出包。"""
    pkg = _guard_package_path(ws, package_dir, allow_staging=allow_staging)
    _scan_package_tree(pkg)
    raw_manifest = (pkg / MANIFEST_FILE).read_bytes()
    try:
        manifest = _strict_json_loads(raw_manifest.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise PackageFormatError(f"manifest is not valid JSON: {exc}") from exc
    if not isinstance(manifest, dict) or set(manifest) != MANIFEST_KEYS:
        raise PackageFormatError("manifest fields do not match test-only schema")
    if manifest.get("format_id") != TEST_FORMAT_ID:
        raise PackageFormatError("unknown or non-test-only export format_id")
    if manifest.get("format_status") != TEST_FORMAT_STATUS:
        raise PackageFormatError("export package is not marked test-only")
    if not _is_int(manifest.get("format_version")):
        raise PackageFormatError("manifest format_version must be an integer")
    if manifest.get("format_version") != TEST_FORMAT_VERSION:
        raise PackageFormatError(
            f"unsupported test export format_version: {manifest.get('format_version')!r}"
        )
    if manifest.get("export_kind") != TEST_EXPORT_KIND:
        raise PackageFormatError("unsupported test export kind")
    if manifest.get("owner_scope") != OWNER_ID or manifest.get("character_ids") != [CHAR_ID]:
        raise PackageValidationError("package scope is outside the declared test scope")
    if manifest.get("included_categories") != list(INCLUDED_CATEGORIES):
        raise PackageFormatError("included_categories mismatch")
    if manifest.get("excluded_categories") != list(EXCLUDED_CATEGORIES):
        raise PackageFormatError("excluded_categories mismatch")
    if manifest.get("allowed_fields") != {
        key: list(value) for key, value in ALLOWED_FIELDS.items()
    }:
        raise PackageFormatError("allowed_fields whitelist mismatch")
    if not isinstance(manifest.get("export_id"), str) or not manifest["export_id"].startswith("test-"):
        raise PackageFormatError("invalid test export_id")
    if not isinstance(manifest.get("created_at"), str):
        raise PackageFormatError("invalid created_at")
    files_meta = manifest.get("files")
    if not isinstance(files_meta, dict):
        raise PackageFormatError("manifest files map invalid")
    if set(files_meta) != set(PAYLOAD_FILES):
        raise PackageValidationError("manifest files map does not match fixed payload files")
    for rel, entry in files_meta.items():
        if (
            not isinstance(entry, dict)
            or set(entry) != {"size", "sha256"}
            or not _is_int(entry.get("size"))
            or entry["size"] < 0
            or not isinstance(entry.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])
        ):
            raise PackageFormatError(f"manifest files entry invalid for {rel}")
    if not _is_int(manifest.get("tombstone_watermark")):
        raise PackageFormatError("manifest tombstone_watermark must be an integer")
    if manifest["tombstone_watermark"] < 0:
        raise PackageValidationError("invalid tombstone_watermark")
    counts = manifest.get("counts")
    if not isinstance(counts, dict) or set(counts) != {
        "owner",
        "characters",
        "contacts",
        "memories",
        "tombstones",
    } or not all(_is_int(value) and value >= 0 for value in counts.values()):
        raise PackageFormatError("manifest counts must be non-negative integers")
    if not _is_int(manifest.get("payload_size_bytes")) or manifest["payload_size_bytes"] < 0:
        raise PackageFormatError("manifest payload_size_bytes must be a non-negative integer")
    if not isinstance(manifest.get("payload_sha256"), str) or not re.fullmatch(
        r"[0-9a-f]{64}", manifest["payload_sha256"]
    ):
        raise PackageFormatError("manifest payload_sha256 invalid")

    def parse_json(rel: str) -> Any:
        try:
            return _strict_json_loads((pkg / rel).read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            raise PackageValidationError(f"{rel} is not valid JSON: {exc}") from exc

    def parse_jsonl(rel: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        try:
            lines = (pkg / rel).read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError as exc:
            raise PackageValidationError(f"{rel} is not UTF-8: {exc}") from exc
        for index, line in enumerate(lines, start=1):
            if not line.strip():
                raise PackageValidationError(f"{rel}:{index}: blank JSONL line")
            try:
                row = _strict_json_loads(line)
            except (json.JSONDecodeError, ValueError) as exc:
                raise PackageValidationError(f"{rel}:{index}: invalid JSON: {exc}") from exc
            if not isinstance(row, dict):
                raise PackageValidationError(f"{rel}:{index}: JSONL row is not an object")
            rows.append(row)
        return rows

    def check_fields(category: str, row: dict[str, Any], label: str) -> None:
        expected = set(ALLOWED_FIELDS[category])
        actual = set(row)
        if actual != expected:
            extra = sorted(actual - expected)
            missing = sorted(expected - actual)
            raise PackageValidationError(
                f"{label}: field whitelist mismatch extra={extra} missing={missing}"
            )
        for field in sorted(expected):
            value = row[field]
            if field in ("updated_at", "version", "deleted_at"):
                if not _is_int(value):
                    raise PackageValidationError(
                        f"{label}: {field} must be an integer (booleans not accepted)"
                    )
            elif not isinstance(value, str):
                raise PackageValidationError(f"{label}: {field} must be a string")

    owner = parse_json("owner/owner.json")
    character = parse_json("characters/character.json")
    contacts = parse_jsonl("data/contacts.jsonl")
    memories = parse_jsonl("data/memories.jsonl")
    tombstones = parse_jsonl("tombstones/tombstones.jsonl")
    if not isinstance(owner, dict) or not isinstance(character, dict):
        raise PackageValidationError("owner/character JSON must be objects")
    check_fields("owner", owner, "owner")
    check_fields("character", character, "character")
    if owner["owner_id"] != OWNER_ID or character["owner_id"] != OWNER_ID:
        raise PackageValidationError("owner/character scope mismatch")
    if character["character_id"] != CHAR_ID:
        raise PackageValidationError("character scope mismatch")
    if character["state"] not in ("active", "archived"):
        raise PackageValidationError("character state invalid")
    contact_ids: set[str] = set()
    for index, row in enumerate(contacts, start=1):
        check_fields("contact", row, f"contacts[{index}]")
        if row["owner_id"] != OWNER_ID or row["character_id"] != CHAR_ID:
            raise PackageValidationError("cross-scope contact record")
        if not isinstance(row["id"], str) or row["id"] in contact_ids:
            raise PackageValidationError("duplicate contact id")
        contact_ids.add(row["id"])
    memory_ids: set[str] = set()
    for index, row in enumerate(memories, start=1):
        check_fields("memory", row, f"memories[{index}]")
        if row["owner_id"] != OWNER_ID or row["character_id"] != CHAR_ID:
            raise PackageValidationError("cross-scope memory record")
        if not isinstance(row["id"], str) or row["id"] in memory_ids:
            raise PackageValidationError("duplicate memory id")
        if row["kind"] not in ("fact", "preference", "summary"):
            raise PackageValidationError("memory kind invalid")
        if row["version"] <= 0:
            raise PackageValidationError("memory version invalid")
        memory_ids.add(row["id"])
    tombstone_keys: set[tuple[str, str]] = set()
    max_deleted = 0
    for index, row in enumerate(tombstones, start=1):
        check_fields("tombstone", row, f"tombstones[{index}]")
        if row["owner_id"] != OWNER_ID or row["character_id"] != CHAR_ID:
            raise PackageValidationError("cross-scope tombstone record")
        if row["entity_type"] not in ("memory", "contact") or not isinstance(
            row["entity_id"], str
        ):
            raise PackageValidationError("invalid tombstone entry")
        if row["deleted_at"] < 0:
            raise PackageValidationError("invalid tombstone deleted_at")
        key = (row["entity_type"], row["entity_id"])
        if key in tombstone_keys:
            raise PackageValidationError("duplicate tombstone record")
        tombstone_keys.add(key)
        max_deleted = max(max_deleted, row["deleted_at"])
    tombstoned_memories = {eid for kind, eid in tombstone_keys if kind == "memory"}
    tombstoned_contacts = {eid for kind, eid in tombstone_keys if kind == "contact"}
    if memory_ids & tombstoned_memories:
        raise PackageValidationError(
            "deleted content resurrection detected: active memory is tombstoned"
        )
    if contact_ids & tombstoned_contacts:
        raise PackageValidationError(
            "deleted content resurrection detected: active contact is tombstoned"
        )
    if manifest["tombstone_watermark"] != max_deleted:
        raise PackageValidationError(
            "tombstone watermark rollback/mismatch: manifest does not match tombstone records"
        )
    source_info = _validate_source(ws)
    baseline = source_info["scope_tombstones"]
    baseline_watermark = source_info["tombstone_watermark"]
    baseline_deleted_memories = {
        entity_id for entity_type, entity_id in baseline if entity_type == "memory"
    }
    baseline_deleted_contacts = {
        entity_id for entity_type, entity_id in baseline if entity_type == "contact"
    }
    if memory_ids & baseline_deleted_memories:
        raise PackageValidationError(
            "deleted content resurrection against local source tombstone baseline"
        )
    if contact_ids & baseline_deleted_contacts:
        raise PackageValidationError(
            "deleted content resurrection against local source tombstone baseline"
        )
    if manifest["tombstone_watermark"] < baseline_watermark:
        raise PackageValidationError(
            "tombstone watermark rollback against local source baseline"
        )
    tombstone_map = {
        (row["entity_type"], row["entity_id"]): row["deleted_at"]
        for row in tombstones
    }
    for key in sorted(baseline):
        baseline_time = baseline[key]
        if key not in tombstone_map:
            raise PackageValidationError(
                "package missing current local tombstone: "
                f"{key[0]}:{key[1]}"
            )
        if tombstone_map[key] < baseline_time:
            raise PackageValidationError(
                "package tombstone rolled back against local source baseline: "
                f"{key[0]}:{key[1]}"
            )
    actual_counts = {
        "owner": 1,
        "characters": 1,
        "contacts": len(contacts),
        "memories": len(memories),
        "tombstones": len(tombstones),
    }
    if counts != actual_counts:
        raise PackageValidationError(
            f"manifest counts mismatch: expected {counts}, got {actual_counts}"
        )

    payload_files = {rel: (pkg / rel).read_bytes() for rel in PAYLOAD_FILES}
    expected_meta, expected_checksums, expected_payload_sha = _integrity_for_files(
        payload_files
    )
    if manifest["files"] != expected_meta:
        raise PackageValidationError("payload file size/sha256 manifest mismatch")
    if manifest["payload_size_bytes"] != sum(len(v) for v in payload_files.values()):
        raise PackageValidationError("payload_size_bytes mismatch")
    if manifest["payload_sha256"] != expected_payload_sha:
        raise PackageValidationError("payload_sha256 mismatch")
    try:
        actual_checksums = (pkg / CHECKSUMS_FILE).read_bytes()
    except OSError as exc:
        raise PackageValidationError(f"cannot read checksums file: {exc}") from exc
    if actual_checksums != expected_checksums:
        raise PackageValidationError("sha256sums.txt mismatch or tampering")
    _assert_no_sentinels(pkg)
    return ValidatedPackage(
        manifest=manifest,
        owner=owner,
        character=character,
        contacts=contacts,
        memories=memories,
        tombstones=tombstones,
        path=pkg,
    )


def export_package(
    ws: Workspace,
    name: str,
    *,
    _before_publish_hook: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """从合成源库导出仅测试格式包；校验通过后原子发布，失败不残留。"""
    if not SAFE_NAME_RE.fullmatch(name):
        raise SafetyBoundaryError("export name must be simple [a-z0-9-]")
    source_info = _validate_source(ws)
    source_before = source_info["sha256"]
    final_dir = _guard_direct_child_target(ws, ws.export_root, ws.export_root / name)
    staging: Path | None = ws.export_root / (f"{STAGING_PREFIX}export-{uuid.uuid4().hex}")
    try:
        conn = md._connect_ro(ws.source_path)
        try:
            payload = _load_source_rows(conn)
        finally:
            conn.close()
        files = _payload_files(payload)
        _write_package_tree(staging, payload, files)
        staged = validate_package(ws, staging, allow_staging=True)
        if md._sha256_file(ws.source_path) != source_before:
            raise LifecycleError("source changed during export")
        if _before_publish_hook is not None:
            _before_publish_hook()
        _guard_direct_child_target(ws, ws.export_root, ws.export_root / name)
        os.rename(staging, final_dir)
        staging = None
        md._fsync_dir(ws.export_root)
        published = validate_package(ws, final_dir)
        if md._sha256_file(ws.source_path) != source_before:
            md._remove_path(final_dir)
            md._fsync_dir(ws.export_root)
            raise LifecycleError("source changed during export publish")
        return {
            "export_name": name,
            "export_id": published.manifest["export_id"],
            "format_id": published.manifest["format_id"],
            "format_status": published.manifest["format_status"],
            "format_version": published.manifest["format_version"],
            "counts": published.manifest["counts"],
            "payload_size_bytes": published.manifest["payload_size_bytes"],
            "payload_sha256": published.manifest["payload_sha256"],
            "tombstone_watermark": published.manifest["tombstone_watermark"],
            "package_files": len(EXPECTED_FILES),
            "source_unchanged": True,
            "source_sha256": source_before,
        }
    except BaseException:
        if staging is not None and os.path.lexists(staging):
            md._remove_path(staging)
        raise


def _import_schema_tables() -> set[str]:
    return {
        "import_meta",
        "owners",
        "characters",
        "contacts",
        "memories",
        "tombstones",
    }


def _validate_imported_database(
    ws: Workspace, path: Path, package: ValidatedPackage
) -> dict[str, Any]:
    db_path = _guard_workspace_file(ws, path, "imported database")
    try:
        conn = md._connect_ro(db_path)
    except sqlite3.Error as exc:
        raise ImportExecutionError(f"cannot open imported database: {exc}") from exc
    try:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version != TEST_USER_VERSION:
            raise ImportExecutionError("imported database user_version mismatch")
        if md._schema_fingerprint(conn) != _import_schema_fingerprint():
            raise ImportExecutionError("imported database schema does not match test import schema")
        checks = _validate_integrity_fk(conn, "imported database")
        manifest = package.manifest
        meta = dict(conn.execute("SELECT key,value FROM import_meta").fetchall())
        expected_meta = {
            "format_id": TEST_FORMAT_ID,
            "format_version": str(TEST_FORMAT_VERSION),
            "export_id": manifest["export_id"],
            "tombstone_watermark": str(manifest["tombstone_watermark"]),
            "owner_scope": OWNER_ID,
            "character_ids": json.dumps([CHAR_ID], separators=(",", ":")),
        }
        if meta != expected_meta:
            raise ImportExecutionError("imported metadata mismatch")
        owner_rows = [
            dict(zip(("owner_id", "display_name"), row))
            for row in conn.execute("SELECT owner_id, display_name FROM owners ORDER BY owner_id")
        ]
        if owner_rows != [package.owner]:
            raise ImportExecutionError("imported owner mismatch")
        character_rows = [
            dict(zip(ALLOWED_FIELDS["character"], row))
            for row in conn.execute(
                "SELECT character_id, owner_id, display_name, state, updated_at "
                "FROM characters ORDER BY character_id"
            )
        ]
        if character_rows != [package.character]:
            raise ImportExecutionError("imported character mismatch")
        contact_rows = [
            dict(zip(ALLOWED_FIELDS["contact"], row))
            for row in conn.execute(
                "SELECT id, owner_id, character_id, name, relation, updated_at "
                "FROM contacts ORDER BY id"
            )
        ]
        memory_rows = [
            dict(zip(ALLOWED_FIELDS["memory"], row))
            for row in conn.execute(
                "SELECT id, owner_id, character_id, kind, content, version, updated_at "
                "FROM memories ORDER BY id"
            )
        ]
        tombstone_rows = [
            dict(zip(ALLOWED_FIELDS["tombstone"], row))
            for row in conn.execute(
                "SELECT owner_id, character_id, entity_type, entity_id, deleted_at "
                "FROM tombstones ORDER BY entity_type, entity_id"
            )
        ]
        if contact_rows != package.contacts:
            raise ImportExecutionError("imported contacts mismatch")
        if memory_rows != package.memories:
            raise ImportExecutionError("imported memories mismatch")
        if tombstone_rows != package.tombstones:
            raise ImportExecutionError("imported tombstones mismatch")
        max_deleted = max((row["deleted_at"] for row in tombstone_rows), default=0)
        if max_deleted != manifest["tombstone_watermark"]:
            raise ImportExecutionError("imported tombstone watermark mismatch")
        tombstoned_memories = {
            row["entity_id"] for row in tombstone_rows if row["entity_type"] == "memory"
        }
        if {row["id"] for row in memory_rows} & tombstoned_memories:
            raise ImportExecutionError("imported deleted content resurrected")
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        if tables != _import_schema_tables():
            raise ImportExecutionError("imported database contains unexpected tables")
        raw = db_path.read_bytes()
        for sentinel in EXCLUDED_SENTINELS:
            if sentinel.encode("utf-8") in raw:
                raise ImportExecutionError("excluded sentinel leaked into imported database")
        return {
            "sqlite_user_version": version,
            "schema_fingerprint": md._schema_fingerprint(conn),
            "counts": dict(manifest["counts"]),
            "tombstone_watermark": manifest["tombstone_watermark"],
            "export_id": manifest["export_id"],
            **checks,
        }
    finally:
        conn.close()


def import_package(
    ws: Workspace,
    package_dir: Path | str,
    target_name: str,
    *,
    _before_publish_hook: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """严格校验合成包后暂存事务导入全新隔离库，通过才不覆盖发布。"""
    if not SAFE_NAME_RE.fullmatch(target_name):
        raise SafetyBoundaryError("import target name must be simple [a-z0-9-]")
    package = validate_package(ws, package_dir)
    package_before = md._tree_snapshot(package.path)
    target_path = _guard_direct_child_target(
        ws, ws.import_root, ws.import_root / f"{target_name}.sqlite3"
    )
    staging = ws.import_root / (
        f"{STAGING_PREFIX}import-{uuid.uuid4().hex}.partial"
    )
    published = False
    published_identity: tuple[int, int] | None = None
    try:
        conn = sqlite3.connect(str(staging), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(f"PRAGMA user_version={TEST_USER_VERSION}")
            conn.executescript(IMPORT_SCHEMA_SQL)
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO owners(owner_id,display_name) VALUES(?,?)",
                (package.owner["owner_id"], package.owner["display_name"]),
            )
            conn.execute(
                "INSERT INTO characters(character_id,owner_id,display_name,state,updated_at) "
                "VALUES(?,?,?,?,?)",
                (
                    package.character["character_id"],
                    package.character["owner_id"],
                    package.character["display_name"],
                    package.character["state"],
                    package.character["updated_at"],
                ),
            )
            conn.executemany(
                "INSERT INTO contacts(id,owner_id,character_id,name,relation,updated_at) "
                "VALUES(?,?,?,?,?,?)",
                [
                    (
                        row["id"],
                        row["owner_id"],
                        row["character_id"],
                        row["name"],
                        row["relation"],
                        row["updated_at"],
                    )
                    for row in package.contacts
                ],
            )
            conn.executemany(
                "INSERT INTO memories(id,owner_id,character_id,kind,content,version,updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                [
                    (
                        row["id"],
                        row["owner_id"],
                        row["character_id"],
                        row["kind"],
                        row["content"],
                        row["version"],
                        row["updated_at"],
                    )
                    for row in package.memories
                ],
            )
            conn.executemany(
                "INSERT INTO tombstones(owner_id,character_id,entity_type,entity_id,deleted_at) "
                "VALUES(?,?,?,?,?)",
                [
                    (
                        row["owner_id"],
                        row["character_id"],
                        row["entity_type"],
                        row["entity_id"],
                        row["deleted_at"],
                    )
                    for row in package.tombstones
                ],
            )
            meta_rows = {
                "format_id": TEST_FORMAT_ID,
                "format_version": str(TEST_FORMAT_VERSION),
                "export_id": package.manifest["export_id"],
                "tombstone_watermark": str(package.manifest["tombstone_watermark"]),
                "owner_scope": OWNER_ID,
                "character_ids": json.dumps([CHAR_ID], separators=(",", ":")),
            }
            conn.executemany(
                "INSERT INTO import_meta(key,value) VALUES(?,?)",
                sorted(meta_rows.items()),
            )
            fk_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
            if fk_rows:
                raise ImportExecutionError("import foreign_key_check failed before commit")
            integrity = conn.execute("PRAGMA integrity_check").fetchall()
            if integrity != [("ok",)]:
                raise ImportExecutionError("import integrity_check failed before commit")
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()
        md._fsync_file(staging)
        staged_facts = _validate_imported_database(ws, staging, package)
        if md._tree_snapshot(package.path) != package_before:
            raise ImportExecutionError("source package changed during import")
        if _before_publish_hook is not None:
            _before_publish_hook()
        _guard_direct_child_target(
            ws, ws.import_root, ws.import_root / f"{target_name}.sqlite3"
        )
        try:
            os.link(staging, target_path)
        except FileExistsError as exc:
            raise SafetyBoundaryError("refusing to overwrite existing import target") from exc
        published = True
        stat_result = os.lstat(target_path)
        published_identity = (stat_result.st_dev, stat_result.st_ino)
        md._fsync_dir(ws.import_root)
        os.unlink(staging)
        md._fsync_dir(ws.import_root)
        post = _validate_imported_database(ws, target_path, package)
        if md._tree_snapshot(package.path) != package_before:
            raise ImportExecutionError("source package changed during import publish")
        for suffix in SIDECAR_SUFFIXES:
            if os.path.lexists(str(target_path) + suffix):
                raise ImportExecutionError("imported database has unexpected sidecar")
        return {
            "target_name": target_path.name,
            "target_sha256": md._sha256_file(target_path),
            "export_id": package.manifest["export_id"],
            "source_package_unchanged": True,
            "schema_fingerprint": post["schema_fingerprint"],
            "counts": post["counts"],
            "tombstone_watermark": post["tombstone_watermark"],
            "integrity_check": post["integrity_check"],
            "foreign_key_check": post["foreign_key_check"],
            "validated_before_publish": True,
        }
    except BaseException:
        if published and os.path.lexists(target_path) and not os.path.islink(target_path):
            try:
                stat_result = os.lstat(target_path)
                if published_identity == (stat_result.st_dev, stat_result.st_ino):
                    os.unlink(target_path)
                    md._fsync_dir(ws.import_root)
            except OSError:
                pass
        if os.path.lexists(staging):
            md._remove_path(staging)
        raise


def _logical_snapshot(conn: sqlite3.Connection, excluded_table: str | None = None) -> str:
    tables = [
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        if row[0] != excluded_table
    ]
    digest = hashlib.sha256()
    for table in tables:
        columns = sorted(
            row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')
        )
        quoted = ",".join(f'"{col}"' for col in columns)
        rows = conn.execute(f'SELECT {quoted} FROM "{table}"').fetchall()
        encoded_rows = sorted(
            json.dumps(
                [md._encode_sql_value(value) for value in row],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            for row in rows
        )
        digest.update(
            json.dumps([table, columns], ensure_ascii=False, separators=(",", ":")).encode()
        )
        digest.update(b"\n")
        for encoded in encoded_rows:
            digest.update(encoded.encode("utf-8"))
            digest.update(b"\n")
    return digest.hexdigest()


def _db_metrics(path: Path) -> dict[str, int]:
    conn = md._connect_ro(path)
    try:
        return {
            "file_size_bytes": path.stat().st_size,
            "page_size": int(conn.execute("PRAGMA page_size").fetchone()[0]),
            "page_count": int(conn.execute("PRAGMA page_count").fetchone()[0]),
            "freelist_count": int(conn.execute("PRAGMA freelist_count").fetchone()[0]),
            "user_version": int(conn.execute("PRAGMA user_version").fetchone()[0]),
        }
    finally:
        conn.close()


def _validate_compacted_database(
    ws: Workspace, path: Path, source_schema_fp: str, source_snapshot: str
) -> dict[str, Any]:
    db_path = _guard_workspace_file(ws, path, "optimized database")
    conn = md._connect_ro(db_path)
    try:
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if version != TEST_USER_VERSION:
            raise OptimizationError("optimized database user_version mismatch")
        if md._schema_fingerprint(conn) != source_schema_fp:
            raise OptimizationError("optimized database schema/indexes mismatch")
        checks = _validate_integrity_fk(conn, "optimized database")
        if _logical_snapshot(conn, excluded_table=DISPOSABLE_TABLE) != source_snapshot:
            raise OptimizationError("optimized database logical records/relations changed")
        leftover_fill = conn.execute(f"SELECT COUNT(*) FROM {DISPOSABLE_TABLE}").fetchone()[0]
        if leftover_fill != 0:
            raise OptimizationError("disposable filler not fully removed from work copy")
        watermark = int(
            conn.execute("SELECT coalesce(max(deleted_at),0) FROM tombstones").fetchone()[0]
        )
        indexes = [
            tuple(row)
            for row in conn.execute(
                "SELECT name, tbl_name FROM sqlite_schema WHERE type='index' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        metrics = _db_metrics(db_path)
        if metrics["freelist_count"] != 0:
            raise OptimizationError("optimized database still has freelist pages")
        return {
            "schema_fingerprint": md._schema_fingerprint(conn),
            "indexes": [list(row) for row in indexes],
            "index_count": len(indexes),
            "tombstone_watermark": watermark,
            "disposable_fill_rows": leftover_fill,
            "metrics": metrics,
            **checks,
        }
    finally:
        conn.close()


def optimize_storage(
    ws: Workspace,
    target_name: str,
    *,
    free_bytes_fn: Callable[[Path], int] | None = None,
    _after_vacuum_hook: Callable[[Path], None] | None = None,
    _before_publish_hook: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """在副本上删除仅测试用填充行并用 VACUUM INTO 回收空间，验证后发布。"""
    if not SAFE_NAME_RE.fullmatch(target_name):
        raise SafetyBoundaryError("optimized target name must be simple [a-z0-9-]")
    source_info = _validate_source(ws)
    source_before = source_info["sha256"]
    source_size = source_info["size_bytes"]
    target_path = _guard_direct_child_target(
        ws, ws.optimized_root, ws.optimized_root / f"{target_name}.sqlite3"
    )
    required_free = source_size * 2 + SPACE_HEADROOM_BYTES
    free = (
        int(free_bytes_fn(ws.work_root))
        if free_bytes_fn is not None
        else int(shutil.disk_usage(ws.work_root).free)
    )
    if free < required_free:
        raise StorageSpaceError(
            f"insufficient free space for compaction copy: need {required_free}, have {free}"
        )
    source_conn = md._connect_ro(ws.source_path)
    try:
        source_schema_fp = md._schema_fingerprint(source_conn)
        source_snapshot = _logical_snapshot(source_conn, excluded_table=DISPOSABLE_TABLE)
    finally:
        source_conn.close()
    source_metrics = _db_metrics(ws.source_path)
    staging: Path | None = Path(
        tempfile.mkdtemp(prefix=STAGING_PREFIX + "optimize-", dir=str(ws.work_root))
    )
    working = staging / "working.sqlite3"
    optimized = staging / "optimized.sqlite3"
    published = False
    published_identity: tuple[int, int] | None = None
    try:
        raw = ws.source_path.read_bytes()
        if md._sha256_bytes(raw) != source_before:
            raise OptimizationError("source changed before copy")
        _write_bytes_exclusive(working, raw)
        md._fsync_file(working)
        conn = sqlite3.connect(str(working), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(f"DELETE FROM {DISPOSABLE_TABLE}")
            if conn.execute(f"SELECT COUNT(*) FROM {DISPOSABLE_TABLE}").fetchone()[0] != 0:
                raise OptimizationError("disposable filler deletion incomplete")
            conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()
        before_copy_metrics = _db_metrics(working)
        if before_copy_metrics["freelist_count"] <= 0:
            raise OptimizationError("disposable filler deletion did not create free pages")
        entries = sorted(p.name for p in staging.iterdir())
        if entries != ["working.sqlite3"]:
            raise OptimizationError(f"unexpected optimize staging files before VACUUM: {entries}")
        conn = sqlite3.connect(str(working), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("VACUUM INTO ?", (str(optimized),))
        finally:
            conn.close()
        entries = sorted(p.name for p in staging.iterdir())
        if entries != ["optimized.sqlite3", "working.sqlite3"]:
            raise OptimizationError(f"unexpected optimize staging files after VACUUM: {entries}")
        md._fsync_file(optimized)
        if _after_vacuum_hook is not None:
            _after_vacuum_hook(optimized)
        staged = _validate_compacted_database(
            ws, optimized, source_schema_fp, source_snapshot
        )
        after_metrics = staged["metrics"]
        if not (
            after_metrics["file_size_bytes"] < before_copy_metrics["file_size_bytes"]
            and after_metrics["page_count"] < before_copy_metrics["page_count"]
            and after_metrics["file_size_bytes"] < source_size
        ):
            raise OptimizationError(
                "VACUUM sample did not demonstrate measurable space reduction"
            )
        if md._sha256_file(ws.source_path) != source_before:
            raise OptimizationError("source changed during optimization")
        if _before_publish_hook is not None:
            _before_publish_hook()
        _guard_direct_child_target(
            ws, ws.optimized_root, ws.optimized_root / f"{target_name}.sqlite3"
        )
        try:
            os.link(optimized, target_path)
        except FileExistsError as exc:
            raise SafetyBoundaryError("refusing to overwrite optimized target") from exc
        published = True
        stat_result = os.lstat(target_path)
        published_identity = (stat_result.st_dev, stat_result.st_ino)
        md._fsync_dir(ws.optimized_root)
        shutil.rmtree(staging)
        staging = None
        md._fsync_dir(ws.optimized_root)
        post = _validate_compacted_database(
            ws, target_path, source_schema_fp, source_snapshot
        )
        if md._sha256_file(ws.source_path) != source_before:
            raise OptimizationError("source changed during optimized target publish")
        post_metrics = post["metrics"]
        if (
            post_metrics["file_size_bytes"] != after_metrics["file_size_bytes"]
            or post_metrics["page_count"] != after_metrics["page_count"]
            or post_metrics["freelist_count"] != 0
        ):
            raise OptimizationError("published optimized metrics mismatch")
        return {
            "target_name": target_path.name,
            "target_sha256": md._sha256_file(target_path),
            "source_sha256": source_before,
            "source_size_bytes": source_size,
            "source_page_count": source_metrics["page_count"],
            "before_vacuum_size_bytes": before_copy_metrics["file_size_bytes"],
            "before_vacuum_page_count": before_copy_metrics["page_count"],
            "optimized_size_bytes": post_metrics["file_size_bytes"],
            "optimized_page_count": post_metrics["page_count"],
            "reclaimed_bytes": before_copy_metrics["file_size_bytes"]
            - post_metrics["file_size_bytes"],
            "reclaimed_pages": before_copy_metrics["page_count"]
            - post_metrics["page_count"],
            "page_size": post_metrics["page_size"],
            "freelist_count_before": before_copy_metrics["freelist_count"],
            "freelist_count_after": post_metrics["freelist_count"],
            "schema_fingerprint": post["schema_fingerprint"],
            "index_count": post["index_count"],
            "indexes": post["indexes"],
            "tombstone_watermark": post["tombstone_watermark"],
            "logical_records_preserved": True,
            "structure_and_indexes_preserved": True,
            "integrity_check": post["integrity_check"],
            "foreign_key_check": post["foreign_key_check"],
            "source_unchanged": True,
            "used_disposable_fill_only": True,
            "deleted_core_records": 0,
        }
    except BaseException:
        if published and os.path.lexists(target_path) and not os.path.islink(target_path):
            try:
                stat_result = os.lstat(target_path)
                if published_identity == (stat_result.st_dev, stat_result.st_ino):
                    os.unlink(target_path)
                    md._fsync_dir(ws.optimized_root)
            except OSError:
                pass
        if staging is not None and os.path.lexists(staging):
            md._remove_path(staging)
        raise


def _copy_package_for_tamper(ws: Workspace, source_name: str, dest_name: str) -> Path:
    dest = ws.package_root / dest_name
    if os.path.lexists(dest):
        raise SafetyBoundaryError("tamper package target already exists")
    shutil.copytree(ws.export_root / source_name, dest)
    return dest


def _run_child_script(script: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [sys.executable, "-B", "-W", "error", "-c", script, *args],
        capture_output=True,
        text=True,
        timeout=CHILD_TIMEOUT_SECONDS,
        env=env,
        check=False,
    )


def _drill_d03_export_import() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        create_synthetic_source(ws)
        source_sha = md._sha256_file(ws.source_path)
        preview = preview_export(ws)
        preview_text = json.dumps(preview, ensure_ascii=False)
        for secret in (*EXCLUDED_SENTINELS, *ALLOWED_CONTENT_STRINGS):
            if secret in preview_text:
                raise PackageValidationError("preview leaked content or excluded sentinel")
        export_info = export_package(ws, "shared-export")
        package_dir = ws.export_root / "shared-export"
        package_sha_before = md._tree_snapshot(package_dir)
        for path in sorted(package_dir.rglob("*")):
            if path.is_file() and not path.is_symlink():
                raw = path.read_bytes()
                for sentinel in EXCLUDED_SENTINELS:
                    if sentinel.encode("utf-8") in raw:
                        raise PackageValidationError("exported package leaked excluded sentinel")
        validated = validate_package(ws, package_dir)
        if validated.manifest["tombstone_watermark"] != 1700000000900:
            raise PackageValidationError("unexpected exported tombstone watermark")
        imported = import_package(ws, package_dir, "shared-import")
        target = ws.import_root / "shared-import.sqlite3"
        target_sha = md._sha256_file(target)
        if imported["tombstone_watermark"] != 1700000000900:
            raise ImportExecutionError("imported tombstone watermark mismatch")
        if imported["counts"] != validated.manifest["counts"]:
            raise ImportExecutionError("imported counts mismatch")
        if md._sha256_file(ws.source_path) != source_sha:
            raise LifecycleError("source changed during D03 export/import drill")
        if md._tree_snapshot(package_dir) != package_sha_before:
            raise PackageValidationError("export package changed during import")
        second = import_package(ws, package_dir, "shared-import-copy")
        if second["target_sha256"] != target_sha:
            raise ImportExecutionError("repeated isolated import digest differs")
        if md._tree_snapshot(package_dir) != package_sha_before:
            raise PackageValidationError("package changed during repeated import")
        if md._sha256_file(ws.source_path) != source_sha:
            raise LifecycleError("source changed after repeated import")
        return {
            "preview_contains_content": False,
            "preview_counts": preview["counts"],
            "excluded_counts": preview["excluded_counts"],
            "export": export_info,
            "validated_counts": validated.manifest["counts"],
            "import": imported,
            "repeated_import_same_digest": True,
            "source_unchanged": True,
            "package_unchanged": True,
            "format_status": TEST_FORMAT_STATUS,
        }
    finally:
        ws.cleanup()


def _drill_d03_rejections() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        create_synthetic_source(ws)
        export_package(ws, "clean")
        clean_dir = ws.export_root / "clean"
        rejected: dict[str, bool] = {}

        def expect_reject(
            label: str,
            package_dir: Path,
            error_types: tuple[type, ...],
            message_contains: str | None = None,
        ) -> None:
            target_name = "rej-" + label.replace("_", "-")
            captured: Exception | None = None
            try:
                validate_package(ws, package_dir)
            except error_types as exc:
                captured = exc
            else:
                raise PackageValidationError(f"tampered package was accepted: {label}")
            if message_contains is not None and message_contains not in str(captured):
                raise LifecycleError(
                    f"unexpected rejection reason for {label}: {captured}"
                )
            try:
                import_package(ws, package_dir, target_name)
            except error_types:
                pass
            else:
                raise ImportExecutionError(f"tampered package was imported: {label}")
            if os.path.lexists(ws.import_root / f"{target_name}.sqlite3"):
                raise ImportExecutionError("rejected import published a target")
            rejected[label] = True

        # wrong format version
        bad = _copy_package_for_tamper(ws, "clean", "bad-version")
        manifest = json.loads((bad / MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["format_version"] = 2
        (bad / MANIFEST_FILE).write_bytes(_json_bytes(manifest))
        expect_reject("format_version", bad, (PackageFormatError,))
        # official format id must not be accepted
        bad = _copy_package_for_tamper(ws, "clean", "official-id")
        manifest = json.loads((bad / MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["format_id"] = "uaetheria.portable-export"
        (bad / MANIFEST_FILE).write_bytes(_json_bytes(manifest))
        expect_reject("official_format_id", bad, (PackageFormatError,))
        # payload tamper
        bad = _copy_package_for_tamper(ws, "clean", "tampered-payload")
        target_file = bad / "data/contacts.jsonl"
        target_file.write_bytes(target_file.read_bytes().replace(b"contact-1", b"contact-X", 1))
        expect_reject("payload_tamper", bad, (PackageValidationError,))
        # missing file
        bad = _copy_package_for_tamper(ws, "clean", "missing-file")
        (bad / "data/contacts.jsonl").unlink()
        expect_reject("missing_file", bad, (PackageValidationError,))
        # extra file
        bad = _copy_package_for_tamper(ws, "clean", "extra-file")
        (bad / "secrets.json").write_bytes(b'{"secret":"x"}\n')
        expect_reject("extra_file", bad, (PackageValidationError,))
        # extra field
        bad = _copy_package_for_tamper(ws, "clean", "extra-field")
        contact_line = json.loads((bad / "data/contacts.jsonl").read_text(encoding="utf-8").splitlines()[0])
        contact_line["secret"] = "should-not-be-allowed"
        (bad / "data/contacts.jsonl").write_bytes(_jsonl_bytes([contact_line]))
        expect_reject("extra_field", bad, (PackageValidationError,))
        # duplicate record
        bad = _copy_package_for_tamper(ws, "clean", "duplicate")
        line = (bad / "data/contacts.jsonl").read_text(encoding="utf-8").splitlines()[0]
        (bad / "data/contacts.jsonl").write_text(line + "\n" + line + "\n", encoding="utf-8")
        expect_reject("duplicate_record", bad, (PackageValidationError,))
        # cross-scope record
        bad = _copy_package_for_tamper(ws, "clean", "cross-scope")
        row = json.loads((bad / "data/memories.jsonl").read_text(encoding="utf-8").splitlines()[0])
        row["owner_id"] = OTHER_OWNER_ID
        lines = [json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))]
        (bad / "data/memories.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        expect_reject("cross_scope", bad, (PackageValidationError,))
        # tombstone watermark rollback
        bad = _copy_package_for_tamper(ws, "clean", "watermark-rollback")
        manifest = json.loads((bad / MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["tombstone_watermark"] = 1700000000800
        (bad / MANIFEST_FILE).write_bytes(_json_bytes(manifest))
        expect_reject("tombstone_rollback", bad, (PackageValidationError,))
        # duplicate JSON keys (manifest and JSONL) must not silently overwrite
        bad = _copy_package_for_tamper(ws, "clean", "duplicate-manifest-key")
        raw = (bad / MANIFEST_FILE).read_text(encoding="utf-8")
        needle = '"format_version": 1,'
        if needle not in raw:
            raise LifecycleError("manifest fixture missing format_version line")
        (bad / MANIFEST_FILE).write_text(
            raw.replace(needle, needle + '\n  "format_version": 1,', 1),
            encoding="utf-8",
        )
        expect_reject(
            "duplicate_manifest_key",
            bad,
            (PackageFormatError,),
            "duplicate JSON key",
        )
        bad = _copy_package_for_tamper(ws, "clean", "duplicate-jsonl-key")
        path = bad / "data/contacts.jsonl"
        raw = path.read_text(encoding="utf-8")
        needle = '"id":"contact-1"'
        if needle not in raw:
            raise LifecycleError("contact fixture missing id key")
        path.write_text(
            raw.replace(needle, '"id":"contact-1","id":"contact-2"', 1),
            encoding="utf-8",
        )
        expect_reject(
            "duplicate_jsonl_key",
            bad,
            (PackageValidationError,),
            "duplicate JSON key",
        )
        # booleans must not masquerade as integers via True == 1
        bad = _copy_package_for_tamper(ws, "clean", "boolean-version")
        manifest = json.loads((bad / MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["format_version"] = True
        (bad / MANIFEST_FILE).write_bytes(_json_bytes(manifest))
        expect_reject(
            "boolean_manifest_version",
            bad,
            (PackageFormatError,),
            "must be an integer",
        )
        bad = _copy_package_for_tamper(ws, "clean", "boolean-count")
        manifest = json.loads((bad / MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["counts"]["owner"] = True
        (bad / MANIFEST_FILE).write_bytes(_json_bytes(manifest))
        expect_reject(
            "boolean_manifest_count",
            bad,
            (PackageFormatError,),
            "non-negative integers",
        )
        bad = _copy_package_for_tamper(ws, "clean", "boolean-record-version")
        path = bad / "data/memories.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for row in rows:
            if row["id"] == "mem-2":
                row["version"] = True
        path.write_bytes(_jsonl_bytes(rows))
        expect_reject(
            "boolean_record_version",
            bad,
            (PackageValidationError,),
            "must be an integer",
        )
        # deleted content resurrection (tombstoned entity added as active record)
        bad = _copy_package_for_tamper(ws, "clean", "resurrection")
        active_line = (
            '{"character_id":"char-alpha","content":"'
            + "复活内容"
            + '","id":"mem-deleted","kind":"preference","owner_id":"owner-alpha",'
            '"updated_at":1700000001000,"version":1}\n'
        )
        (bad / "data/memories.jsonl").write_bytes(
            (bad / "data/memories.jsonl").read_bytes() + active_line.encode("utf-8")
        )
        expect_reject("deleted_resurrection", bad, (PackageValidationError,))
        # symlink entry
        bad = _copy_package_for_tamper(ws, "clean", "symlink")
        os.symlink(bad / "data/contacts.jsonl", bad / "data/links.jsonl")
        expect_reject("symlink_link", bad, (SafetyBoundaryError, PackageValidationError))
        # symlink package root outside tool roots
        link_pkg = ws.package_root / "link-package"
        os.symlink(clean_dir, link_pkg)
        try:
            validate_package(ws, link_pkg)
        except SafetyBoundaryError:
            rejected["package_symlink"] = True
        else:
            raise PackageValidationError("symlink package path was accepted")

        # 真正自洽旧包回放：源库后续删除 mem-2（同一水位 900）并标记删除，
        # 旧包仍完全自洽且 max 时间未变，但本地基准必须拒绝复活已删 ID。
        clean_before = md._tree_snapshot(clean_dir)
        _simulate_source_deletion(
            ws, "memory", "mem-2", 1700000000900, mark_memory_deleted=True
        )
        source_after_deletion = md._sha256_file(ws.source_path)
        try:
            validate_package(ws, clean_dir)
        except PackageValidationError as exc:
            if "resurrection" not in str(exc):
                raise LifecycleError(f"unexpected baseline rejection: {exc}") from exc
        else:
            raise PackageValidationError("self-consistent old package was accepted")
        try:
            import_package(ws, clean_dir, "rej-old-self-consistent")
        except PackageValidationError:
            pass
        else:
            raise ImportExecutionError("self-consistent old package was imported")
        if os.path.lexists(ws.import_root / "rej-old-self-consistent.sqlite3"):
            raise ImportExecutionError("old-package replay published target")
        if list(ws.import_root.glob(STAGING_PREFIX + "*")):
            raise ImportExecutionError("old-package replay left staging")
        if md._sha256_file(ws.source_path) != source_after_deletion:
            raise LifecycleError("source changed during old-package replay")
        if md._tree_snapshot(clean_dir) != clean_before:
            raise PackageValidationError("old package changed during replay rejection")
        rejected["self_consistent_old_package_replay"] = True
        export_package(ws, "updated-export")
        updated_pkg = ws.export_root / "updated-export"
        updated_validated = validate_package(ws, updated_pkg)
        if (
            updated_validated.manifest["counts"]["memories"] != 1
            or updated_validated.manifest["counts"]["tombstones"] != 3
            or updated_validated.manifest["tombstone_watermark"] != 1700000000900
        ):
            raise PackageValidationError("updated package counts/watermark mismatch")
        updated_import = import_package(ws, updated_pkg, "updated-import")
        if (
            updated_import["counts"]["memories"] != 1
            or updated_import["tombstone_watermark"] != 1700000000900
        ):
            raise ImportExecutionError("updated package import mismatch")

        # 同一最大水位下漏掉新增墓碑：旧包水位仍为 900 且自洽，也必须拒绝。
        updated_before = md._tree_snapshot(updated_pkg)
        _simulate_source_deletion(ws, "contact", "contact-later", 1700000000900)
        source_after_same_max = md._sha256_file(ws.source_path)
        try:
            validate_package(ws, updated_pkg)
        except PackageValidationError as exc:
            if "missing current local tombstone" not in str(exc):
                raise LifecycleError(f"unexpected same-max rejection: {exc}") from exc
        else:
            raise PackageValidationError("same-max omission package was accepted")
        try:
            import_package(ws, updated_pkg, "rej-same-max-missing")
        except PackageValidationError:
            pass
        else:
            raise ImportExecutionError("same-max omission package was imported")
        if os.path.lexists(ws.import_root / "rej-same-max-missing.sqlite3"):
            raise ImportExecutionError("same-max rejection published target")
        if list(ws.import_root.glob(STAGING_PREFIX + "*")):
            raise ImportExecutionError("same-max rejection left staging")
        if md._sha256_file(ws.source_path) != source_after_same_max:
            raise LifecycleError("source changed during same-max rejection")
        if md._tree_snapshot(updated_pkg) != updated_before:
            raise PackageValidationError("updated package changed during same-max rejection")
        rejected["same_max_tombstone_omission"] = True
        export_package(ws, "final-export")
        final_pkg = ws.export_root / "final-export"
        final_validated = validate_package(ws, final_pkg)
        if (
            final_validated.manifest["counts"]["tombstones"] != 4
            or final_validated.manifest["tombstone_watermark"] != 1700000000900
        ):
            raise PackageValidationError("final updated package mismatch")
        final_import = import_package(ws, final_pkg, "final-import")
        if final_import["tombstone_watermark"] != 1700000000900:
            raise ImportExecutionError("final updated import mismatch")
        if md._sha256_file(ws.source_path) != source_after_same_max:
            raise LifecycleError("source changed during final package export/import")
        allowed_imports = {"updated-import.sqlite3", "final-import.sqlite3"}
        actual_imports = {
            p.name for p in ws.import_root.iterdir() if p.is_file()
        }
        if actual_imports != allowed_imports:
            raise ImportExecutionError(
                f"unexpected import outputs from rejection drill: {actual_imports}"
            )
        if list(ws.import_root.glob(STAGING_PREFIX + "*")):
            raise ImportExecutionError("rejection drill left import staging")
        return {
            "rejected_cases": rejected,
            "rejected_count": len(rejected),
            "self_consistent_old_package_rejected": True,
            "same_max_tombstone_omission_rejected": True,
            "duplicate_json_keys_rejected": True,
            "boolean_integers_rejected": True,
            "new_package_after_source_deletion_ok": True,
            "new_package_after_same_max_tombstone_ok": True,
            "no_rejected_import_published": True,
            "source_unchanged": True,
            "old_package_unchanged": True,
        }
    finally:
        ws.cleanup()


def _drill_d03_interruption() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        create_synthetic_source(ws)
        source_sha = md._sha256_file(ws.source_path)
        export_package(ws, "existing-export")
        export_before = md._tree_snapshot(ws.export_root / "existing-export")

        def fail_export() -> None:
            raise LifecycleInterrupted("injected export interruption")

        try:
            export_package(ws, "interrupted-export", _before_publish_hook=fail_export)
        except LifecycleInterrupted:
            pass
        else:
            raise LifecycleError("export interruption did not abort")
        if os.path.lexists(ws.export_root / "interrupted-export"):
            raise LifecycleError("interrupted export was published")
        if list(ws.export_root.glob(STAGING_PREFIX + "*")):
            raise LifecycleError("interrupted export left staging residue")
        if md._tree_snapshot(ws.export_root / "existing-export") != export_before:
            raise LifecycleError("existing export changed after export failure")

        child_code = (
            "import os, sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import lifecycle_drill as lc\n"
            "ws = lc.Workspace.open(sys.argv[2])\n"
            "pkg = ws.export_root / sys.argv[3]\n"
            "def hook():\n"
            "    os._exit(lc.IMPORT_INTERRUPT_EXIT_CODE)\n"
            "lc.import_package(ws, pkg, sys.argv[4], _before_publish_hook=hook)\n"
            "os._exit(0)\n"
        )
        proc = _run_child_script(
            child_code,
            [str(HERE), str(ws.root), "existing-export", "interrupted-import"],
        )
        if proc.returncode != IMPORT_INTERRUPT_EXIT_CODE:
            raise LifecycleError(
                f"import interruption child returned {proc.returncode}: {proc.stderr.strip()}"
            )
        if os.path.lexists(ws.import_root / "interrupted-import.sqlite3"):
            raise LifecycleError("interrupted import published target")
        residue = list(ws.import_root.glob(STAGING_PREFIX + "*"))
        if not residue:
            raise LifecycleError("expected import staging residue after kill")
        reopened = Workspace.open(ws.root)
        removed_1 = reopened.cleanup_staging()
        removed_2 = reopened.cleanup_staging()
        if not removed_1 or removed_2:
            raise LifecycleError("import staging cleanup not precise/idempotent")
        if md._sha256_file(ws.source_path) != source_sha:
            raise LifecycleError("source changed during D03 interruption")
        if md._tree_snapshot(ws.export_root / "existing-export") != export_before:
            raise LifecycleError("existing export changed during D03 interruption")
        retried = import_package(reopened, ws.export_root / "existing-export", "retried-import")
        return {
            "export_failure_no_publish": True,
            "export_staging_cleaned": True,
            "import_interruption_exit_code": proc.returncode,
            "import_no_publish": True,
            "import_staging_cleaned_first": removed_1,
            "import_cleanup_second_empty": True,
            "retry_import_ok": True,
            "retried_target_sha256": retried["target_sha256"],
            "source_unchanged": True,
            "existing_export_unchanged": True,
        }
    finally:
        ws.cleanup()


def _drill_d04_space_reclaim() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        create_synthetic_source(ws)
        source_sha = md._sha256_file(ws.source_path)
        source_size = ws.source_path.stat().st_size
        result = optimize_storage(ws, "compacted")
        if md._sha256_file(ws.source_path) != source_sha:
            raise OptimizationError("source changed during D04 drill")
        target = ws.optimized_root / "compacted.sqlite3"
        if not target.is_file() or target.stat().st_nlink != 1:
            raise OptimizationError("optimized target missing or alias")
        for suffix in SIDECAR_SUFFIXES:
            if os.path.lexists(str(target) + suffix):
                raise OptimizationError("optimized target has sidecar")
        if result["source_size_bytes"] != source_size:
            raise OptimizationError("source size metric mismatch")
        return {
            "source_size_bytes": result["source_size_bytes"],
            "before_vacuum_size_bytes": result["before_vacuum_size_bytes"],
            "optimized_size_bytes": result["optimized_size_bytes"],
            "reclaimed_bytes": result["reclaimed_bytes"],
            "source_page_count": result["source_page_count"],
            "before_vacuum_page_count": result["before_vacuum_page_count"],
            "optimized_page_count": result["optimized_page_count"],
            "reclaimed_pages": result["reclaimed_pages"],
            "page_size": result["page_size"],
            "freelist_count_before": result["freelist_count_before"],
            "freelist_count_after": result["freelist_count_after"],
            "schema_and_indexes_preserved": True,
            "index_count": result["index_count"],
            "logical_records_preserved": True,
            "tombstone_watermark": result["tombstone_watermark"],
            "integrity_check": result["integrity_check"],
            "foreign_key_check": result["foreign_key_check"],
            "source_unchanged": True,
            "used_disposable_fill_only": True,
            "deleted_core_records": 0,
            "target_sha256": result["target_sha256"],
        }
    finally:
        ws.cleanup()


def _drill_d04_rejections_and_interruption() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        create_synthetic_source(ws)
        source_sha = md._sha256_file(ws.source_path)
        # insufficient space
        try:
            optimize_storage(ws, "no-space", free_bytes_fn=lambda _p: 0)
        except StorageSpaceError:
            pass
        else:
            raise OptimizationError("insufficient space was accepted")
        if os.path.lexists(ws.optimized_root / "no-space.sqlite3"):
            raise OptimizationError("space preflight failure published target")
        if list(ws.work_root.iterdir()):
            raise OptimizationError("space preflight failure left work residue")
        # corrupt staged optimized copy via hook
        def corrupt_optimized(path: Path) -> None:
            data = bytearray(path.read_bytes())
            data[4096] ^= 0xFF
            path.write_bytes(bytes(data))

        try:
            optimize_storage(ws, "corrupt-copy", _after_vacuum_hook=corrupt_optimized)
        except LifecycleError:
            pass
        else:
            raise OptimizationError("corrupted optimized copy was accepted")
        if os.path.lexists(ws.optimized_root / "corrupt-copy.sqlite3"):
            raise OptimizationError("corrupted optimized copy was published")
        if list(ws.work_root.glob(STAGING_PREFIX + "*")):
            raise OptimizationError("corrupted optimize left staging residue")
        if md._sha256_file(ws.source_path) != source_sha:
            raise OptimizationError("source changed after failed optimization")
        # existing target refuses overwrite
        existing = ws.optimized_root / "occupied.sqlite3"
        existing.write_bytes(b"KEEP-EXISTING")
        try:
            optimize_storage(ws, "occupied")
        except SafetyBoundaryError:
            pass
        else:
            raise OptimizationError("existing optimized target was overwritten")
        if existing.read_bytes() != b"KEEP-EXISTING":
            raise OptimizationError("existing optimized target was modified")
        # deterministic child interruption between validation and publish
        child_code = (
            "import os, sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import lifecycle_drill as lc\n"
            "ws = lc.Workspace.open(sys.argv[2])\n"
            "def hook():\n"
            "    os._exit(lc.OPTIMIZE_INTERRUPT_EXIT_CODE)\n"
            "lc.optimize_storage(ws, sys.argv[3], _before_publish_hook=hook)\n"
            "os._exit(0)\n"
        )
        proc = _run_child_script(
            child_code, [str(HERE), str(ws.root), "interrupted-optimize"]
        )
        if proc.returncode != OPTIMIZE_INTERRUPT_EXIT_CODE:
            raise OptimizationError(
                f"optimize interruption child returned {proc.returncode}: {proc.stderr.strip()}"
            )
        if os.path.lexists(ws.optimized_root / "interrupted-optimize.sqlite3"):
            raise OptimizationError("interrupted optimization published target")
        residue = list(ws.work_root.glob(STAGING_PREFIX + "*"))
        if not residue:
            raise OptimizationError("expected optimize staging residue after kill")
        if md._sha256_file(ws.source_path) != source_sha:
            raise OptimizationError("source changed during interrupted optimization")
        if existing.read_bytes() != b"KEEP-EXISTING":
            raise OptimizationError("existing optimized target changed during interruption")
        reopened = Workspace.open(ws.root)
        removed_1 = reopened.cleanup_staging()
        removed_2 = reopened.cleanup_staging()
        if not removed_1 or removed_2:
            raise OptimizationError("optimize staging cleanup not precise/idempotent")
        retry = optimize_storage(reopened, "retried")
        if md._sha256_file(ws.source_path) != source_sha:
            raise OptimizationError("source changed during D04 retry")
        if existing.read_bytes() != b"KEEP-EXISTING":
            raise OptimizationError("existing optimized target changed during D04 retry")
        return {
            "insufficient_space_rejected": True,
            "corrupted_staged_copy_rejected": True,
            "corrupted_no_publish": True,
            "existing_target_refused": True,
            "optimize_interruption_exit_code": proc.returncode,
            "interruption_no_publish": True,
            "staging_cleaned_first": removed_1,
            "cleanup_second_empty": True,
            "retry_ok": True,
            "retry_reclaimed_bytes": retry["reclaimed_bytes"],
            "retry_target_sha256": retry["target_sha256"],
            "source_unchanged": True,
            "existing_target_unchanged": True,
        }
    finally:
        ws.cleanup()


def run_lifecycle_drill() -> dict[str, Any]:
    scenarios: tuple[tuple[str, Callable[[], dict[str, Any]]], ...] = (
        ("d03_export_import", _drill_d03_export_import),
        ("d03_rejections", _drill_d03_rejections),
        ("d03_interruption", _drill_d03_interruption),
        ("d04_space_reclaim", _drill_d04_space_reclaim),
        ("d04_rejections_interruption", _drill_d04_rejections_and_interruption),
    )
    report: dict[str, Any] = {
        "format": REPORT_FORMAT,
        "synthetic_only": True,
        "test_only_format": True,
        "format_status": TEST_FORMAT_STATUS,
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
    _prune_runtime_root()
    return report


def run_unit_tests() -> int:
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    loader = unittest.TestLoader()
    suite = loader.discover(
        str(HERE), pattern="test_lifecycle_drill.py", top_level_dir=str(HERE)
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    _prune_runtime_root()
    return 0 if result.wasSuccessful() else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "D03/D04 合成链路演练：仅测试格式的导出/隔离导入与 SQLite 副本空间回收。"
            "只操作工具生成的临时合成工作区，无外部路径参数。"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="运行 D03+D04 JSON 演练")
    subparsers.add_parser("test", help="运行 D03/D04 专项单元测试")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "drill":
            report = run_lifecycle_drill()
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if report["status"] == "ok" else 1
        if args.command == "test":
            return run_unit_tests()
    finally:
        _prune_runtime_root()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
