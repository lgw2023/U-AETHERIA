#!/usr/bin/env python3
"""SQLite 一致性检查、可验证备份与隔离恢复演练（仅合成库）。

安全边界：
- CLI 不接收任何数据库或目录路径参数。
- 所有数据库都在本目录下的 .runtime/ws-* 中由本工具生成。
- 数据库内含与 workspace.json 匹配的合成标记；源库路径固定为
  source/source.sqlite3，恢复目标只能是 restore/ 下的直接子文件。
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime as _dt
import errno
import fcntl
import hashlib
import json
import os
import re
import secrets
import select
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from typing import Any, Callable, Iterator

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
RUNTIME_DIR = HERE / ".runtime"

SYNTHETIC_FORMAT = "u-aetheria-sqlite-drill-synthetic-v1"
WORKSPACE_FORMAT = "u-aetheria-sqlite-drill-workspace"
BACKUP_FORMAT = "u-aetheria-sqlite-drill-backup"
REPORT_FORMAT = "u-aetheria-sqlite-drill-report-v1"
FORMAT_VERSION = 1

BACKUP_DB_NAME = "backup.sqlite3"
BACKUP_META_NAME = "backup.json"
WORKSPACE_LOCK_NAME = ".lock"
SAFE_BACKUP_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
SAFE_RESTORE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.sqlite3$")
STAGING_BACKUP_PREFIX = ".staging-backup-"
STAGING_RESTORE_PREFIX = ".staging-restore-"
SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")

SQLITE_BUSY = 5
SQLITE_LOCKED = 6
SQLITE_TIMEOUT_SECONDS = 0.25
BACKUP_BUSY_TIMEOUT_SECONDS = 0.5
BACKUP_BUSY_SLEEP_SECONDS = 0.01
CHILD_TIMEOUT_SECONDS = 10.0
PUBLISH_CRASH_BACKUP_CODE = 91
PUBLISH_CRASH_RESTORE_CODE = 92

PAGE_SIZE = 1024
BASE_PARENT_COUNT = 3
BASE_CHILD_COUNT = 40
WAL_COMMITTED_IDS = (1001, 1002)
WAL_CHILD_COUNT = BASE_CHILD_COUNT + len(WAL_COMMITTED_IDS)
WAL_UNCOMMITTED_ID = 9999
FK_ORPHAN_ID = 7777
FK_ORPHAN_PARENT_ID = 4242


class DrillError(Exception):
    """演练中的一般失败。"""


class SafetyError(DrillError):
    """路径、覆盖、来源或别名安全边界被触发。"""


class VerificationError(DrillError):
    """一致性、摘要、元数据或合成数据校验失败。"""


class DrillInterrupted(DrillError):
    """测试注入的中断信号。"""


class WorkspaceBusyError(DrillError):
    """另一进程持有同一合成工作区的变更锁。"""


class SqliteBusyError(DrillError):
    """SQLite 在线备份在限定时间内持续忙锁。"""


@dataclasses.dataclass
class CheckResult:
    ok: bool
    integrity: list[str]
    foreign_keys: list[list[Any]]
    synthetic_ok: bool | None
    error: str | None
    database: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "integrity": list(self.integrity),
            "foreign_key_violations": len(self.foreign_keys),
            "foreign_keys": self.foreign_keys,
            "synthetic_ok": self.synthetic_ok,
            "error": self.error,
            "database": self.database,
        }


@dataclasses.dataclass
class BackupVerification:
    ok: bool
    errors: list[str]
    path: Path
    metadata: dict[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "errors": list(self.errors),
            "backup": self.path.name,
            "sha256": self.metadata.get("sha256") if self.metadata else None,
        }


@dataclasses.dataclass
class BackupResult:
    path: Path
    metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "backup": self.path.name,
            "sha256": self.metadata["sha256"],
            "size": self.metadata["database_size_bytes"],
            "row_counts": self.metadata["synthetic_summary"]["row_counts"],
        }


@dataclasses.dataclass
class RestoreResult:
    target: Path
    sha256: str
    summary: dict[str, Any]
    check: CheckResult

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target.name,
            "sha256": self.sha256,
            "check": self.check.to_dict(),
            "synthetic_summary": self.summary,
        }


def _utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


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
        raise SafetyError(f"{what} does not exist") from exc
    if stat.S_ISLNK(st.st_mode):
        raise SafetyError(f"{what} must not be a symlink")
    if not stat.S_ISREG(st.st_mode):
        raise SafetyError(f"{what} must be a regular file")
    if st.st_nlink != 1:
        raise SafetyError(f"{what} must not be a hardlink/alias (nlink={st.st_nlink})")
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
    """工具创建的合成演练工作区。"""

    MANIFEST_NAME = "workspace.json"

    def __init__(self, root: Path, manifest: dict[str, Any]):
        self.root = root
        self.manifest = manifest
        self.workspace_id = manifest["workspace_id"]
        self.nonce = manifest["nonce"]

    @property
    def manifest_path(self) -> Path:
        return self.root / self.MANIFEST_NAME

    @property
    def source_path(self) -> Path:
        return self.root / "source" / "source.sqlite3"

    @property
    def backup_root(self) -> Path:
        return self.root / "backups"

    @property
    def restore_root(self) -> Path:
        return self.root / "restore"

    @property
    def lock_path(self) -> Path:
        return self.root / WORKSPACE_LOCK_NAME

    @classmethod
    def create(cls) -> "Workspace":
        if RUNTIME_DIR.is_symlink():
            raise SafetyError("runtime directory must not be a symlink")
        RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
        if not RUNTIME_DIR.is_dir():
            raise SafetyError("runtime path is not a directory")
        root = Path(tempfile.mkdtemp(prefix="ws-", dir=str(RUNTIME_DIR)))
        try:
            os.chmod(root, 0o700)
            for sub in ("source", "backups", "restore"):
                (root / sub).mkdir(mode=0o700)
            manifest = {
                "format": WORKSPACE_FORMAT,
                "format_version": FORMAT_VERSION,
                "synthetic_only": True,
                "workspace_id": uuid.uuid4().hex,
                "nonce": secrets.token_hex(16),
                "created_at": _utc_now(),
            }
            _write_json_exclusive(root / cls.MANIFEST_NAME, manifest)
            _fsync_dir(root)
            return cls(root, manifest)
        except BaseException:
            shutil.rmtree(root, ignore_errors=True)
            raise

    @classmethod
    def open(cls, root: Path | str) -> "Workspace":
        candidate = Path(root)
        if not candidate.is_absolute():
            raise SafetyError("workspace path must be absolute")
        if os.path.islink(candidate):
            raise SafetyError("workspace root must not be a symlink")
        real = Path(os.path.realpath(candidate))
        runtime_real = Path(os.path.realpath(RUNTIME_DIR))
        if real.parent != runtime_real:
            raise SafetyError("workspace is outside the managed runtime directory")
        if not real.is_dir():
            raise SafetyError("workspace does not exist")
        manifest_path = real / cls.MANIFEST_NAME
        _lstat_regular_no_alias(manifest_path, "workspace manifest")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SafetyError(f"invalid workspace manifest: {exc}") from exc
        required = {
            "format",
            "format_version",
            "synthetic_only",
            "workspace_id",
            "nonce",
            "created_at",
        }
        if not isinstance(manifest, dict) or set(manifest) != required:
            raise SafetyError("workspace manifest has unexpected fields")
        if (
            manifest.get("format") != WORKSPACE_FORMAT
            or manifest.get("format_version") != FORMAT_VERSION
            or manifest.get("synthetic_only") is not True
            or not isinstance(manifest.get("workspace_id"), str)
            or not re.fullmatch(r"[0-9a-f]{32}", manifest["workspace_id"])
            or not isinstance(manifest.get("nonce"), str)
            or not re.fullmatch(r"[0-9a-f]{32}", manifest["nonce"])
            or not isinstance(manifest.get("created_at"), str)
        ):
            raise SafetyError("workspace manifest values are invalid")
        for sub in ("source", "backups", "restore"):
            sub_path = real / sub
            if os.path.islink(sub_path) or not sub_path.is_dir():
                raise SafetyError(f"workspace subdirectory is unsafe: {sub}")
        return cls(real, manifest)

    @contextlib.contextmanager
    def lock(self) -> Iterator[None]:
        """获取本工作区的非阻塞独占变更锁；冲突立即明确拒绝。"""
        opened = Workspace.open(self.root)
        lock_path = opened.lock_path
        if os.path.islink(lock_path):
            raise SafetyError("workspace lock must not be a symlink")
        if os.path.lexists(lock_path):
            _lstat_regular_no_alias(lock_path, "workspace lock")
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            fd = os.open(lock_path, flags, 0o600)
        except OSError as exc:
            raise SafetyError(f"cannot open workspace lock: {exc}") from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise SafetyError(
                    "workspace lock must be a regular file without aliases"
                )
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                busy_errnos = {
                    errno.EACCES,
                    errno.EAGAIN,
                    getattr(errno, "EWOULDBLOCK", errno.EAGAIN),
                }
                if exc.errno in busy_errnos:
                    raise WorkspaceBusyError(
                        "workspace is busy: another backup/restore/cleanup "
                        "holds the mutation lock"
                    ) from exc
                raise
            try:
                yield
            finally:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
        finally:
            os.close(fd)

    def _cleanup_staging_locked(self) -> list[str]:
        opened = Workspace.open(self.root)
        removed: list[str] = []
        for base in (opened.backup_root, opened.restore_root):
            if os.path.islink(base) or not base.is_dir():
                raise SafetyError("workspace subdirectory is unsafe")
            for entry in sorted(base.iterdir()):
                if entry.name.startswith(STAGING_BACKUP_PREFIX) or entry.name.startswith(
                    STAGING_RESTORE_PREFIX
                ):
                    _remove_path(entry)
                    removed.append(str(entry.relative_to(opened.root)))
        return removed

    def cleanup_staging(self) -> list[str]:
        """仅清理本工作区中可识别的遗留暂存项；活跃操作时拒绝执行。"""
        opened = Workspace.open(self.root)
        with opened.lock():
            return opened._cleanup_staging_locked()

    def cleanup(self) -> None:
        if not os.path.lexists(self.root):
            prune_runtime_root()
            return
        opened = Workspace.open(self.root)
        if opened.workspace_id != self.workspace_id or opened.nonce != self.nonce:
            raise SafetyError("workspace identity changed; refusing cleanup")
        with opened.lock():
            opened._cleanup_staging_locked()
            shutil.rmtree(opened.root)
        prune_runtime_root()


def _ensure_new_source(ws: Workspace) -> None:
    if os.path.lexists(ws.source_path) or os.path.islink(ws.source_path):
        raise SafetyError("synthetic source already exists")
    if os.path.islink(ws.source_path.parent) or not ws.source_path.parent.is_dir():
        raise SafetyError("source directory is unsafe")


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE drill_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE parents(id INTEGER PRIMARY KEY, label TEXT NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE children("
        "id INTEGER PRIMARY KEY, "
        "parent_id INTEGER NOT NULL REFERENCES parents(id), "
        "payload TEXT NOT NULL)"
    )


def _child_payload(child_id: int) -> str:
    return f"child-{child_id:04d}-" + ("x" * 200)


def _insert_base_rows(conn: sqlite3.Connection, ws: Workspace) -> None:
    conn.executemany(
        "INSERT INTO drill_meta(key, value) VALUES(?, ?)",
        (
            ("format", SYNTHETIC_FORMAT),
            ("synthetic", "true"),
            ("nonce", ws.nonce),
        ),
    )
    conn.executemany(
        "INSERT INTO parents(id, label) VALUES(?, ?)",
        ((1, "aurora"), (2, "basalt"), (3, "cinder")),
    )
    conn.executemany(
        "INSERT INTO children(id, parent_id, payload) VALUES(?, ?, ?)",
        (
            (child_id, ((child_id - 1) % BASE_PARENT_COUNT) + 1, _child_payload(child_id))
            for child_id in range(1, BASE_CHILD_COUNT + 1)
        ),
    )


def seed_source(ws: Workspace, journal_mode: str = "DELETE") -> None:
    """生成普通合成源库。"""
    _ensure_new_source(ws)
    mode = journal_mode.upper()
    if mode not in ("DELETE", "WAL"):
        raise DrillError("unsupported synthetic journal mode")
    conn = sqlite3.connect(ws.source_path)
    try:
        conn.execute(f"PRAGMA page_size={PAGE_SIZE}")
        active = conn.execute(f"PRAGMA journal_mode={mode}").fetchone()[0]
        if str(active).lower() != mode.lower():
            raise DrillError(f"could not set journal_mode={mode}")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA user_version=1")
        conn.execute("BEGIN")
        _create_schema(conn)
        _insert_base_rows(conn, ws)
        conn.commit()
    finally:
        conn.close()


class WalWriteSession:
    """构造 WAL 场景：已提交内容留在 WAL，同时保持一个未提交写事务。"""

    def __init__(self, ws: Workspace):
        self.ws = ws
        self.committed: sqlite3.Connection | None = None
        self.uncommitted: sqlite3.Connection | None = None

    @property
    def wal_path(self) -> Path:
        return self.ws.source_path.with_name(self.ws.source_path.name + "-wal")

    def __enter__(self) -> "WalWriteSession":
        _ensure_new_source(self.ws)
        conn = sqlite3.connect(self.ws.source_path)
        try:
            conn.execute(f"PRAGMA page_size={PAGE_SIZE}")
            active = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            if str(active).lower() != "wal":
                raise DrillError("could not enable WAL")
            conn.execute("PRAGMA wal_autocheckpoint=0")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA user_version=1")
            conn.execute("BEGIN")
            _create_schema(conn)
            _insert_base_rows(conn, self.ws)
            conn.executemany(
                "INSERT INTO children(id, parent_id, payload) VALUES(?, ?, ?)",
                (
                    (1001, 1, "wal-committed-1"),
                    (1002, 2, "wal-committed-2"),
                ),
            )
            conn.commit()
            self.committed = conn
            uncommitted = sqlite3.connect(self.ws.source_path)
            try:
                uncommitted.execute("PRAGMA wal_autocheckpoint=0")
                uncommitted.execute("BEGIN IMMEDIATE")
                uncommitted.execute(
                    "INSERT INTO children(id, parent_id, payload) VALUES(?, ?, ?)",
                    (WAL_UNCOMMITTED_ID, 1, "UNCOMMITTED-MUST-NOT-APPEAR"),
                )
            except BaseException:
                uncommitted.close()
                raise
            self.uncommitted = uncommitted
            return self
        except BaseException:
            conn.close()
            self.committed = None
            raise

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        if self.uncommitted is not None:
            try:
                self.uncommitted.rollback()
            finally:
                self.uncommitted.close()
                self.uncommitted = None
        if self.committed is not None:
            self.committed.close()
            self.committed = None
        return False


def _require_source_file(ws: Workspace) -> Path:
    _guard_workspace_db(ws, ws.source_path)
    with open(ws.source_path, "rb") as handle:
        header = handle.read(16)
    if header != b"SQLite format 3\x00":
        raise SafetyError("synthetic source is not a SQLite database")
    return ws.source_path


def inject_corruption(ws: Workspace) -> None:
    """在保持文件长度不变的情况下破坏中间页。"""
    path = _require_source_file(ws)
    size = path.stat().st_size
    offset = 2 * PAGE_SIZE
    if size <= offset + 4 * PAGE_SIZE:
        raise DrillError("synthetic database is too small for corruption injection")
    with open(path, "r+b") as handle:
        handle.seek(offset)
        handle.write(b"\xa5" * (4 * PAGE_SIZE))
        handle.flush()
        os.fsync(handle.fileno())


def inject_truncation(ws: Workspace) -> None:
    """截断合成库到原始大小的一半。"""
    path = _require_source_file(ws)
    size = path.stat().st_size
    new_size = max(PAGE_SIZE, size // 2)
    if new_size >= size:
        raise DrillError("synthetic database is too small for truncation injection")
    with open(path, "r+b") as handle:
        handle.truncate(new_size)
        handle.flush()
        os.fsync(handle.fileno())


def inject_foreign_key_orphan(ws: Workspace) -> None:
    """写入一个违反外键约束的合成孤儿行。"""
    _require_source_file(ws)
    conn = sqlite3.connect(ws.source_path)
    try:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute(
            "INSERT INTO children(id, parent_id, payload) VALUES(?, ?, ?)",
            (FK_ORPHAN_ID, FK_ORPHAN_PARENT_ID, "orphan-fk-row"),
        )
        conn.commit()
    finally:
        conn.close()


def _open_readonly(path: Path) -> sqlite3.Connection:
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=SQLITE_TIMEOUT_SECONDS)


def _verify_synthetic_identity(ws: Workspace, conn: sqlite3.Connection) -> None:
    try:
        rows = conn.execute("SELECT key, value FROM drill_meta").fetchall()
    except sqlite3.Error as exc:
        raise SafetyError(
            f"not a tool-generated synthetic database: {type(exc).__name__}: {exc}"
        ) from exc
    meta = dict(rows)
    if (
        meta.get("format") != SYNTHETIC_FORMAT
        or meta.get("synthetic") != "true"
        or meta.get("nonce") != ws.nonce
    ):
        raise SafetyError(
            "database provenance check failed: not the synthetic database for this workspace"
        )


def _synthetic_summary(ws: Workspace, conn: sqlite3.Connection) -> dict[str, Any]:
    _verify_synthetic_identity(ws, conn)
    digest = hashlib.sha256()
    counts: dict[str, int] = {}
    specs = (("drill_meta", "key"), ("parents", "id"), ("children", "id"))
    try:
        for table, order_column in specs:
            rows = [
                list(row)
                for row in conn.execute(
                    f'SELECT * FROM "{table}" ORDER BY "{order_column}"'
                ).fetchall()
            ]
            counts[table] = len(rows)
            encoded = json.dumps(
                {"table": table, "rows": rows},
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
            digest.update(encoded)
            digest.update(b"\n")
        user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    except sqlite3.Error as exc:
        raise SafetyError(f"cannot read synthetic dataset: {exc}") from exc
    return {
        "format": SYNTHETIC_FORMAT,
        "nonce": ws.nonce,
        "row_counts": counts,
        "dataset_sha256": digest.hexdigest(),
        "sqlite_user_version": user_version,
    }


def _run_raw_checks(
    conn: sqlite3.Connection,
) -> tuple[list[str], list[list[Any]], str | None]:
    errors: list[str] = []
    integrity: list[str] = []
    try:
        for row in conn.execute("PRAGMA integrity_check").fetchall():
            if len(row) == 1:
                integrity.append(str(row[0]))
            else:
                integrity.append("|".join(str(value) for value in row))
    except sqlite3.Error as exc:
        errors.append(f"integrity_check error: {type(exc).__name__}: {exc}")
    foreign_keys: list[list[Any]] = []
    try:
        for row in conn.execute("PRAGMA foreign_key_check").fetchall():
            foreign_keys.append([value for value in row])
    except sqlite3.Error as exc:
        errors.append(f"foreign_key_check error: {type(exc).__name__}: {exc}")
    return integrity, foreign_keys, "; ".join(errors) if errors else None


def _probe_database(
    ws: Workspace, path: Path, *, require_synthetic_raise: bool
) -> tuple[CheckResult, dict[str, Any] | None, dict[str, int] | None]:
    try:
        conn = _open_readonly(path)
    except sqlite3.Error as exc:
        result = CheckResult(
            False,
            [],
            [],
            None,
            f"open error: {type(exc).__name__}: {exc}",
            Path(path).name,
        )
        return result, None, None
    try:
        integrity, foreign_keys, raw_error = _run_raw_checks(conn)
        facts: dict[str, int] | None = None
        facts_error: str | None = None
        try:
            facts = {
                "page_size": int(conn.execute("PRAGMA page_size").fetchone()[0]),
                "page_count": int(conn.execute("PRAGMA page_count").fetchone()[0]),
                "user_version": int(conn.execute("PRAGMA user_version").fetchone()[0]),
            }
        except sqlite3.Error as exc:
            facts_error = f"pragma inspection error: {type(exc).__name__}: {exc}"
        raw_ok = (
            raw_error is None
            and facts_error is None
            and integrity == ["ok"]
            and not foreign_keys
        )
        if raw_ok:
            try:
                _verify_synthetic_identity(ws, conn)
                summary = _synthetic_summary(ws, conn)
            except (SafetyError, sqlite3.Error) as exc:
                if require_synthetic_raise:
                    raise SafetyError(str(exc)) from exc
                result = CheckResult(
                    False,
                    integrity,
                    foreign_keys,
                    False,
                    str(exc),
                    Path(path).name,
                )
                return result, None, facts
            result = CheckResult(True, integrity, foreign_keys, True, None, Path(path).name)
            return result, summary, facts
        if raw_error is None:
            if facts_error is not None:
                error = facts_error
            elif integrity != ["ok"]:
                rendered = "; ".join(integrity[:5]) or "empty result"
                error = f"integrity_check failed: {rendered}"
            else:
                error = f"foreign_key_check returned {len(foreign_keys)} violation(s)"
        else:
            error = raw_error
        result = CheckResult(
            False, integrity, foreign_keys, None, error, Path(path).name
        )
        return result, None, facts
    finally:
        conn.close()


def _guard_workspace_db(ws: Workspace, path: Path | str) -> Path:
    candidate = Path(path)
    if not candidate.is_absolute():
        raise SafetyError("database path must be absolute")
    p = Path(os.path.abspath(candidate))
    if os.path.islink(p):
        raise SafetyError("database path must not be a symlink")
    root_real = Path(os.path.realpath(ws.root))
    real = Path(os.path.realpath(p))
    if not real.is_relative_to(root_real):
        raise SafetyError("database path is outside the tool workspace")
    if p == ws.source_path:
        pass
    elif (
        p.parent == ws.restore_root
        and SAFE_RESTORE_NAME_RE.fullmatch(p.name)
        and not p.name.startswith(STAGING_RESTORE_PREFIX)
    ):
        pass
    else:
        raise SafetyError("database path is not source or a restored database")
    _lstat_regular_no_alias(p, "workspace database")
    return p


def check_database(ws: Workspace, path: Path | str | None = None) -> CheckResult:
    """只读执行 integrity_check、foreign_key_check 与合成来源检查。"""
    db_path = _guard_workspace_db(ws, ws.source_path if path is None else path)
    result, _summary, _facts = _probe_database(
        ws, db_path, require_synthetic_raise=True
    )
    return result


def _validate_backup_name(name: str) -> None:
    if not isinstance(name, str) or not SAFE_BACKUP_NAME_RE.fullmatch(name):
        raise SafetyError(
            "backup name must match [a-z0-9][a-z0-9-]{0,39} (no path separators)"
        )


def _validate_backup_dir_path(
    ws: Workspace, backup_dir: Path, *, allow_staging: bool
) -> Path:
    candidate = Path(backup_dir)
    if not candidate.is_absolute():
        raise SafetyError("backup path must be absolute")
    p = Path(os.path.abspath(candidate))
    if os.path.islink(p):
        raise SafetyError("backup path must not be a symlink")
    parent = p.parent
    if (
        parent != ws.backup_root
        or os.path.islink(parent)
        or Path(os.path.realpath(parent)) != Path(os.path.realpath(ws.backup_root))
    ):
        raise SafetyError("backup path must be a direct child of workspace backups")
    if allow_staging:
        if not p.name.startswith(STAGING_BACKUP_PREFIX):
            raise SafetyError("invalid backup staging path")
    else:
        if not SAFE_BACKUP_NAME_RE.fullmatch(p.name):
            raise SafetyError("invalid backup name")
    if os.path.lexists(p):
        if os.path.islink(p):
            raise SafetyError("backup path must not be a symlink")
        if not p.is_dir():
            raise SafetyError("backup path is not a directory")
        backup_root_real = Path(os.path.realpath(ws.backup_root))
        if not Path(os.path.realpath(p)).is_relative_to(backup_root_real):
            raise SafetyError("backup directory escapes workspace backups")
    return p


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _verify_backup_directory(
    ws: Workspace, backup_dir: Path, *, allow_staging: bool
) -> BackupVerification:
    backup_dir = _validate_backup_dir_path(ws, backup_dir, allow_staging=allow_staging)
    errors: list[str] = []
    if not backup_dir.exists():
        return BackupVerification(False, ["backup directory not found"], backup_dir, None)
    entries = {entry.name: entry for entry in backup_dir.iterdir()}
    expected_names = {BACKUP_DB_NAME, BACKUP_META_NAME}
    for missing in sorted(expected_names - set(entries)):
        errors.append(f"missing backup file: {missing}")
    for extra in sorted(set(entries) - expected_names):
        errors.append(f"unexpected file in backup: {extra}")

    meta_path = entries.get(BACKUP_META_NAME)
    db_path = entries.get(BACKUP_DB_NAME)
    meta_usable = False
    if meta_path is not None:
        try:
            st = os.lstat(meta_path)
            if stat.S_ISLNK(st.st_mode):
                raise SafetyError("backup metadata must not be a symlink")
            if not stat.S_ISREG(st.st_mode):
                errors.append("backup metadata is not a regular file")
            elif st.st_nlink != 1:
                raise SafetyError("backup metadata must not be a hardlink/alias")
            else:
                meta_usable = True
        except FileNotFoundError:
            errors.append("backup metadata disappeared during verification")

    db_usable = False
    if db_path is not None:
        try:
            st = os.lstat(db_path)
            if stat.S_ISLNK(st.st_mode):
                raise SafetyError("backup database must not be a symlink")
            if not stat.S_ISREG(st.st_mode):
                errors.append("backup database is not a regular file")
            elif st.st_nlink != 1:
                raise SafetyError("backup database must not be a hardlink/alias")
            else:
                db_usable = True
        except FileNotFoundError:
            errors.append("backup database disappeared during verification")

    meta: dict[str, Any] | None = None
    if meta_usable:
        try:
            parsed = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(f"backup metadata unreadable: {exc}")
        else:
            if isinstance(parsed, dict):
                meta = parsed
            else:
                errors.append("backup metadata is not a JSON object")

    if meta is not None:
        if meta.get("format") != BACKUP_FORMAT:
            errors.append("backup metadata format mismatch")
        if meta.get("format_version") != FORMAT_VERSION:
            errors.append("backup metadata format_version mismatch")
        if meta.get("synthetic_only") is not True:
            errors.append("backup metadata synthetic_only must be true")
        if meta.get("workspace_id") != ws.workspace_id:
            errors.append("backup metadata workspace_id mismatch")
        if meta.get("nonce") != ws.nonce:
            errors.append("backup metadata nonce mismatch")
        if meta.get("database_file") != BACKUP_DB_NAME:
            errors.append("backup metadata database_file mismatch")
        if meta.get("digest_algorithm") != "sha256":
            errors.append("backup metadata digest_algorithm must be sha256")
        recorded_sha = meta.get("sha256")
        recorded_sha_valid = (
            isinstance(recorded_sha, str)
            and re.fullmatch(r"[0-9a-f]{64}", recorded_sha) is not None
        )
        if not recorded_sha_valid:
            errors.append("backup metadata sha256 is invalid")
        recorded_size = meta.get("database_size_bytes")
        recorded_size_valid = _is_int(recorded_size) and recorded_size > 0
        if not recorded_size_valid:
            errors.append("backup metadata database_size_bytes is invalid")
        if meta.get("integrity_check") != "ok":
            errors.append("backup metadata integrity_check is not ok")
        if meta.get("foreign_key_check") != "ok":
            errors.append("backup metadata foreign_key_check is not ok")
        for key in ("page_size", "page_count", "sqlite_user_version"):
            if not _is_int(meta.get(key)):
                errors.append(f"backup metadata {key} is invalid")
        recorded_summary = meta.get("synthetic_summary")
        if not isinstance(recorded_summary, dict):
            errors.append("backup metadata synthetic_summary is invalid")
            recorded_summary = None
        if not isinstance(meta.get("created_at"), str):
            errors.append("backup metadata created_at is invalid")
    else:
        recorded_sha = None
        recorded_sha_valid = False
        recorded_size = None
        recorded_size_valid = False
        recorded_summary = None

    if db_usable:
        try:
            actual_size = db_path.stat().st_size
            actual_sha = _sha256_file(db_path)
        except OSError as exc:
            errors.append(f"cannot read backup database: {exc}")
        else:
            if recorded_sha_valid and actual_sha != recorded_sha:
                errors.append("backup database sha256 mismatch")
            if recorded_size_valid and actual_size != recorded_size:
                errors.append("backup database size mismatch")
            check, summary, facts = _probe_database(
                ws, db_path, require_synthetic_raise=False
            )
            if not check.ok:
                errors.append(
                    "backup database consistency check failed: "
                    + (check.error or "unknown failure")
                )
            else:
                if recorded_summary is not None and summary != recorded_summary:
                    errors.append("backup metadata synthetic_summary mismatch")
                if facts is None:
                    errors.append("backup database facts unavailable")
                else:
                    if _is_int(meta.get("page_size") if meta else None) and (
                        facts["page_size"] != meta.get("page_size")
                    ):
                        errors.append("backup metadata page_size mismatch")
                    if _is_int(meta.get("page_count") if meta else None) and (
                        facts["page_count"] != meta.get("page_count")
                    ):
                        errors.append("backup metadata page_count mismatch")
                    if _is_int(meta.get("sqlite_user_version") if meta else None) and (
                        facts["user_version"] != meta.get("sqlite_user_version")
                    ):
                        errors.append("backup metadata sqlite_user_version mismatch")

    try:
        after_names = {entry.name for entry in backup_dir.iterdir()}
    except OSError as exc:
        errors.append(f"cannot relist backup directory: {exc}")
        after_names = set()
    if after_names != set(entries):
        errors.append("backup directory contents changed during verification")

    return BackupVerification(
        ok=not errors, errors=errors, path=backup_dir, metadata=meta
    )


def verify_backup(ws: Workspace, name: str = "backup") -> BackupVerification:
    """校验工具生成的备份；失败返回 ok=False 并列出错误。"""
    _validate_backup_name(name)
    backup_dir = _validate_backup_dir_path(
        ws, ws.backup_root / name, allow_staging=False
    )
    if not os.path.lexists(backup_dir):
        return BackupVerification(False, ["backup directory not found"], backup_dir, None)
    return _verify_backup_directory(ws, backup_dir, allow_staging=False)


def backup_database(
    ws: Workspace,
    name: str = "backup",
    *,
    _progress_hook: Callable[[int, int, int], None] | None = None,
    _before_copy_hook: Callable[[], None] | None = None,
    _after_publish_hook: Callable[[], None] | None = None,
) -> BackupResult:
    """在线备份合成源库；验证通过后原子发布，失败不留下可用结果。"""
    _validate_backup_name(name)
    with ws.lock():
        return _backup_database_locked(
            ws,
            name,
            _progress_hook=_progress_hook,
            _before_copy_hook=_before_copy_hook,
            _after_publish_hook=_after_publish_hook,
        )


def _backup_database_locked(
    ws: Workspace,
    name: str,
    *,
    _progress_hook: Callable[[int, int, int], None] | None = None,
    _before_copy_hook: Callable[[], None] | None = None,
    _after_publish_hook: Callable[[], None] | None = None,
) -> BackupResult:
    final_dir = _validate_backup_dir_path(
        ws, ws.backup_root / name, allow_staging=False
    )
    if os.path.lexists(final_dir):
        raise SafetyError(f"refusing to overwrite existing backup target: {name}")
    source_check = check_database(ws)
    if not source_check.ok:
        raise VerificationError(
            "synthetic source check failed: " + (source_check.error or "unknown failure")
        )
    if _before_copy_hook is not None:
        _before_copy_hook()
    staging: Path | None = Path(
        tempfile.mkdtemp(prefix=STAGING_BACKUP_PREFIX, dir=str(ws.backup_root))
    )
    staged_db = staging / BACKUP_DB_NAME
    try:
        source_conn = _open_readonly(ws.source_path)
        try:
            try:
                source_journal_mode = str(
                    source_conn.execute("PRAGMA journal_mode").fetchone()[0]
                )
            except sqlite3.Error:
                source_journal_mode = "unknown"
            dest_conn = sqlite3.connect(str(staged_db))
            try:
                started = time.monotonic()
                busy_deadline = started + BACKUP_BUSY_TIMEOUT_SECONDS

                def progress(status: int, remaining: int, total: int) -> None:
                    if status in (SQLITE_BUSY, SQLITE_LOCKED) and (
                        time.monotonic() >= busy_deadline
                    ):
                        raise SqliteBusyError(
                            "SQLite online backup remained busy for more than "
                            f"{BACKUP_BUSY_TIMEOUT_SECONDS:.2f}s "
                            f"(status={status}); giving up without publishing"
                        )
                    if _progress_hook is not None:
                        _progress_hook(status, remaining, total)

                source_conn.backup(
                    dest_conn,
                    pages=1,
                    progress=progress,
                    sleep=BACKUP_BUSY_SLEEP_SECONDS,
                )
                normalized = dest_conn.execute(
                    "PRAGMA journal_mode=DELETE"
                ).fetchone()[0]
                if str(normalized).lower() != "delete":
                    raise DrillError("could not normalize backup journal mode")
            finally:
                dest_conn.close()
        finally:
            source_conn.close()
        os.chmod(staged_db, 0o600)
        entries = sorted(entry.name for entry in staging.iterdir())
        if entries != [BACKUP_DB_NAME]:
            raise VerificationError(
                f"staged backup has unexpected files: {entries}"
            )
        _fsync_file(staged_db)
        check, summary, facts = _probe_database(
            ws, staged_db, require_synthetic_raise=False
        )
        if not check.ok or summary is None or facts is None:
            raise VerificationError(
                "staged backup verification failed: "
                + (check.error or "missing database facts")
            )
        size = staged_db.stat().st_size
        digest = _sha256_file(staged_db)
        metadata: dict[str, Any] = {
            "format": BACKUP_FORMAT,
            "format_version": FORMAT_VERSION,
            "synthetic_only": True,
            "created_at": _utc_now(),
            "workspace_id": ws.workspace_id,
            "nonce": ws.nonce,
            "database_file": BACKUP_DB_NAME,
            "database_size_bytes": size,
            "digest_algorithm": "sha256",
            "sha256": digest,
            "page_size": facts["page_size"],
            "page_count": facts["page_count"],
            "sqlite_user_version": facts["user_version"],
            "integrity_check": "ok",
            "foreign_key_check": "ok",
            "synthetic_summary": summary,
            "source": {
                "synthetic": True,
                "journal_mode": source_journal_mode,
                "backup_api": "sqlite3.Connection.backup (SQLite Online Backup API)",
            },
        }
        meta_path = staging / BACKUP_META_NAME
        _write_json_exclusive(meta_path, metadata)
        _fsync_file(meta_path)
        _fsync_dir(staging)
        staged_verification = _verify_backup_directory(
            ws, staging, allow_staging=True
        )
        if not staged_verification.ok:
            raise VerificationError(
                "staged backup verification failed: "
                + "; ".join(staged_verification.errors)
            )
        if os.path.lexists(final_dir):
            raise SafetyError(f"refusing to overwrite existing backup target: {name}")
        os.rename(staging, final_dir)
        staging = None
        _fsync_dir(ws.backup_root)
        if _after_publish_hook is not None:
            _after_publish_hook()
        published = verify_backup(ws, name)
        if not published.ok:
            _remove_path(final_dir)
            _fsync_dir(ws.backup_root)
            raise VerificationError(
                "published backup verification failed: "
                + "; ".join(published.errors)
            )
        return BackupResult(final_dir, published.metadata or metadata)
    except BaseException:
        if staging is not None and os.path.lexists(staging):
            _remove_path(staging)
        raise


def _validate_restore_target(ws: Workspace, target: Path | str) -> Path:
    candidate = Path(target)
    if not candidate.is_absolute():
        raise SafetyError("restore target must be absolute")
    t = Path(os.path.abspath(candidate))
    source = ws.source_path
    alias_of_source = False
    if t == source or os.path.realpath(t) == os.path.realpath(source):
        alias_of_source = True
    elif os.path.lexists(t):
        try:
            if os.path.samefile(t, source):
                alias_of_source = True
        except OSError:
            pass
    if alias_of_source:
        raise SafetyError(
            "refusing to restore over the original source database or its alias"
        )
    if os.path.lexists(t):
        st = os.lstat(t)
        if stat.S_ISLNK(st.st_mode):
            raise SafetyError("refusing restore to existing symlink target")
        if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
            raise SafetyError("refusing restore to existing hardlink/alias target")
        raise SafetyError("refusing to overwrite existing restore target")
    for suffix in SIDECAR_SUFFIXES:
        if os.path.lexists(str(t) + suffix):
            raise SafetyError(
                f"refusing restore: leftover SQLite sidecar exists ({suffix})"
            )
    if t.parent != ws.restore_root or os.path.islink(ws.restore_root):
        raise SafetyError(
            "restore target must be a direct child of workspace restore directory"
        )
    if Path(os.path.realpath(t.parent)) != Path(os.path.realpath(ws.restore_root)):
        raise SafetyError("restore target parent is not a safe workspace directory")
    if not SAFE_RESTORE_NAME_RE.fullmatch(t.name):
        raise SafetyError("restore target name must be a simple *.sqlite3 filename")
    return t


def _default_restore_target(ws: Workspace) -> Path:
    return ws.restore_root / f"restored-{uuid.uuid4().hex[:12]}.sqlite3"


def restore_backup(
    ws: Workspace,
    backup_name: str = "backup",
    target_path: Path | str | None = None,
    *,
    _before_publish_hook: Callable[[], None] | None = None,
    _after_publish_hook: Callable[[], None] | None = None,
) -> RestoreResult:
    """隔离恢复备份到新位置，验证数据并禁止覆盖任何已有目标。"""
    with ws.lock():
        return _restore_backup_locked(
            ws,
            backup_name,
            target_path,
            _before_publish_hook=_before_publish_hook,
            _after_publish_hook=_after_publish_hook,
        )


def _restore_backup_locked(
    ws: Workspace,
    backup_name: str,
    target_path: Path | str | None,
    *,
    _before_publish_hook: Callable[[], None] | None = None,
    _after_publish_hook: Callable[[], None] | None = None,
) -> RestoreResult:
    verification = verify_backup(ws, backup_name)
    if not verification.ok or verification.metadata is None:
        raise VerificationError(
            "backup verification failed: " + "; ".join(verification.errors)
        )
    meta = verification.metadata
    backup_dir = ws.backup_root / backup_name
    backup_db = backup_dir / BACKUP_DB_NAME
    _lstat_regular_no_alias(backup_db, "backup database")
    target = (
        _default_restore_target(ws)
        if target_path is None
        else Path(target_path)
    )
    target = _validate_restore_target(ws, target)
    expected_sha = meta["sha256"]
    expected_summary = meta["synthetic_summary"]
    expected_size = meta["database_size_bytes"]
    staging = ws.restore_root / (
        f"{STAGING_RESTORE_PREFIX}{uuid.uuid4().hex}.partial"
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
        if size != expected_size or digest.hexdigest() != expected_sha:
            raise VerificationError(
                "restored staging copy failed size/digest verification"
            )
        _fsync_file(staging)
        check, summary, facts = _probe_database(
            ws, staging, require_synthetic_raise=False
        )
        if not check.ok or summary is None or facts is None:
            raise VerificationError(
                "restored staging database failed consistency verification: "
                + (check.error or "missing database facts")
            )
        if (
            summary != expected_summary
            or facts["page_size"] != meta["page_size"]
            or facts["page_count"] != meta["page_count"]
            or facts["user_version"] != meta["sqlite_user_version"]
        ):
            raise VerificationError(
                "restored staging database failed synthetic data verification"
            )
        if _before_publish_hook is not None:
            _before_publish_hook()
        _validate_restore_target(ws, target)
        try:
            os.link(staging, target)
        except FileExistsError as exc:
            raise SafetyError(
                "refusing to overwrite existing restore target (appeared during restore)"
            ) from exc
        published = True
        st = os.lstat(target)
        published_identity = (st.st_dev, st.st_ino)
        _fsync_dir(ws.restore_root)
        if _after_publish_hook is not None:
            _after_publish_hook()
        os.unlink(staging)
        _fsync_dir(ws.restore_root)
        post_check = check_database(ws, target)
        if not post_check.ok:
            raise VerificationError(
                "post-publish restored database check failed: "
                + (post_check.error or "unknown failure")
            )
        conn = _open_readonly(target)
        try:
            _verify_synthetic_identity(ws, conn)
            summary = _synthetic_summary(ws, conn)
        finally:
            conn.close()
        actual_sha = _sha256_file(target)
        actual_size = target.stat().st_size
        if (
            summary != expected_summary
            or actual_sha != expected_sha
            or actual_size != expected_size
        ):
            raise VerificationError(
                "post-publish restored database failed synthetic data/digest verification"
            )
        leftovers = [
            suffix
            for suffix in SIDECAR_SUFFIXES
            if os.path.lexists(str(target) + suffix)
        ]
        if leftovers:
            raise VerificationError(
                "restored database has unexpected SQLite sidecar files: "
                + ", ".join(leftovers)
            )
        return RestoreResult(
            target=target,
            sha256=actual_sha,
            summary=summary,
            check=post_check,
        )
    except BaseException:
        if published and os.path.lexists(target) and not os.path.islink(target):
            try:
                st = os.lstat(target)
                if published_identity == (st.st_dev, st.st_ino):
                    os.unlink(target)
                    _fsync_dir(ws.restore_root)
            except OSError:
                pass
        if os.path.lexists(staging):
            _remove_path(staging)
        raise


def _source_file_hashes(ws: Workspace) -> dict[str, str]:
    result: dict[str, str] = {}
    for suffix in ("", "-wal"):
        path = Path(str(ws.source_path) + suffix)
        if path.is_file():
            result[path.name] = _sha256_file(path)
    return result


def _tree_snapshot(path: Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    if not os.path.lexists(path):
        return snapshot
    if path.is_file():
        return {path.name: _sha256_file(path)}
    for item in sorted(path.rglob("*")):
        if item.is_file() and not item.is_symlink():
            snapshot[str(item.relative_to(path))] = _sha256_file(item)
    return snapshot


def _restored_facts(ws: Workspace, path: Path) -> dict[str, Any]:
    conn = _open_readonly(path)
    try:
        counts = {
            table: int(
                conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            )
            for table in ("drill_meta", "parents", "children")
        }
        nonce = conn.execute(
            "SELECT value FROM drill_meta WHERE key='nonce'"
        ).fetchone()[0]
        ids = [
            int(row[0])
            for row in conn.execute(
                "SELECT id FROM children WHERE id IN (1001, 1002, 9999) ORDER BY id"
            ).fetchall()
        ]
        return {"counts": counts, "nonce": nonce, "special_ids": ids}
    finally:
        conn.close()


def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _start_child_script(script: str, args: list[str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-B", "-c", script, *args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        env=_child_env(),
    )


def _run_child_script(
    script: str, args: list[str], timeout: float = CHILD_TIMEOUT_SECONDS
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", "-c", script, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        env=_child_env(),
        check=False,
    )


def _read_child_line(
    proc: subprocess.Popen[str], timeout: float = CHILD_TIMEOUT_SECONDS
) -> str:
    if proc.stdout is None:
        raise DrillError("child stdout pipe is unavailable")
    ready, _, _ = select.select([proc.stdout], [], [], timeout)
    if not ready:
        raise DrillError(f"timed out after {timeout:.1f}s waiting for child process")
    line = proc.stdout.readline()
    if line == "":
        rc = proc.poll()
        if rc is None:
            try:
                rc = proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                rc = None
        stderr = ""
        if proc.stderr is not None and proc.poll() is not None:
            try:
                stderr = proc.stderr.read().strip()
            except OSError:
                stderr = ""
        raise DrillError(
            f"child process ended before expected output (returncode={rc}): {stderr}"
        )
    return line.rstrip("\r\n")


def _send_child_line(proc: subprocess.Popen[str], line: str) -> None:
    if proc.stdin is None:
        raise DrillError("child stdin pipe is unavailable")
    try:
        proc.stdin.write(line + "\n")
        proc.stdin.flush()
    except BrokenPipeError as exc:
        raise DrillError("child process exited before receiving gate release") from exc


def _terminate_child(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                pass
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


_CHILD_HEADER = """\
import json, os, select, sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
import integrity_drill as d
ws = d.Workspace.open(sys.argv[2])
"""

_GATE_FUNCTION = """\
def wait_gate():
    print("READY", flush=True)
    ready, _, _ = select.select([sys.stdin], [], [], 10.0)
    if not ready:
        raise d.DrillInterrupted("gate timeout")
    if sys.stdin.readline().strip() != "GO":
        raise d.DrillInterrupted("gate abort")
"""


def _gated_backup_child_script() -> str:
    return (
        _CHILD_HEADER
        + _GATE_FUNCTION
        + """\
state = {"gated": False}
def hook(status, remaining, total):
    if not state["gated"] and remaining < total:
        state["gated"] = True
        wait_gate()
try:
    result = d.backup_database(ws, sys.argv[3], _progress_hook=hook)
except BaseException as exc:
    print(f"ERR {type(exc).__name__}: {exc}", flush=True)
    raise SystemExit(1)
print("OK " + result.metadata["sha256"], flush=True)
"""
    )


def _contend_backup_child_script() -> str:
    return (
        _CHILD_HEADER
        + """\
name = sys.argv[3]
out = {}
try:
    d.backup_database(ws, name)
    out["backup"] = "unexpected-success"
except d.WorkspaceBusyError:
    out["backup"] = "busy"
except d.DrillError as exc:
    out["backup"] = type(exc).__name__
try:
    ws.cleanup_staging()
    out["cleanup_staging"] = "unexpected-success"
except d.WorkspaceBusyError:
    out["cleanup_staging"] = "busy"
except d.DrillError as exc:
    out["cleanup_staging"] = type(exc).__name__
out["active_backup_staging"] = len(
    list(ws.backup_root.glob(d.STAGING_BACKUP_PREFIX + "*"))
)
out["published"] = os.path.lexists(ws.backup_root / name)
print(json.dumps(out), flush=True)
"""
    )


def _gated_restore_child_script() -> str:
    return (
        _CHILD_HEADER
        + _GATE_FUNCTION
        + """\
try:
    result = d.restore_backup(
        ws, sys.argv[3], sys.argv[4], _before_publish_hook=wait_gate
    )
except BaseException as exc:
    print(f"ERR {type(exc).__name__}: {exc}", flush=True)
    raise SystemExit(1)
print("OK " + result.sha256, flush=True)
"""
    )


def _contend_restore_child_script() -> str:
    return (
        _CHILD_HEADER
        + """\
backup_name, target = sys.argv[3], sys.argv[4]
out = {}
try:
    d.restore_backup(ws, backup_name, target)
    out["restore"] = "unexpected-success"
except d.WorkspaceBusyError:
    out["restore"] = "busy"
except d.DrillError as exc:
    out["restore"] = type(exc).__name__
try:
    ws.cleanup_staging()
    out["cleanup_staging"] = "unexpected-success"
except d.WorkspaceBusyError:
    out["cleanup_staging"] = "busy"
except d.DrillError as exc:
    out["cleanup_staging"] = type(exc).__name__
out["active_restore_staging"] = len(
    list(ws.restore_root.glob(d.STAGING_RESTORE_PREFIX + "*"))
)
out["target_exists"] = os.path.lexists(target)
print(json.dumps(out), flush=True)
"""
    )


def _post_publish_backup_child_script() -> str:
    return (
        _CHILD_HEADER
        + f"""\
d.backup_database(
    ws,
    sys.argv[3],
    _after_publish_hook=lambda: os._exit({PUBLISH_CRASH_BACKUP_CODE}),
)
os._exit(0)
"""
    )


def _post_publish_restore_child_script() -> str:
    return (
        _CHILD_HEADER
        + f"""\
d.restore_backup(
    ws,
    sys.argv[3],
    sys.argv[4],
    _after_publish_hook=lambda: os._exit({PUBLISH_CRASH_RESTORE_CODE}),
)
os._exit(0)
"""
    )


def _drill_normal() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        seed_source(ws)
        before = _source_file_hashes(ws)
        initial = check_database(ws)
        if not initial.ok:
            raise DrillError(f"normal source check failed: {initial.error}")
        backup = backup_database(ws, "backup")
        verification = verify_backup(ws, "backup")
        if not verification.ok:
            raise DrillError(
                "normal backup verification failed: "
                + "; ".join(verification.errors)
            )
        backup_before = _tree_snapshot(ws.backup_root / "backup")
        restored = restore_backup(ws, "backup")
        facts = _restored_facts(ws, restored.target)
        if facts["counts"] != {"drill_meta": 3, "parents": 3, "children": BASE_CHILD_COUNT}:
            raise DrillError(f"unexpected restored row counts: {facts['counts']}")
        if facts["nonce"] != ws.nonce:
            raise DrillError("restored synthetic nonce mismatch")
        if _source_file_hashes(ws) != before:
            raise DrillError("source database changed during normal drill")
        if _tree_snapshot(ws.backup_root / "backup") != backup_before:
            raise DrillError("published backup changed during restore")
        if list(ws.restore_root.glob(f"{STAGING_RESTORE_PREFIX}*")):
            raise DrillError("restore staging residue remains")
        return {
            "check_ok": True,
            "backup_sha256": backup.metadata["sha256"],
            "restore_sha256": restored.sha256,
            "row_counts": facts["counts"],
            "source_unchanged": True,
        }
    finally:
        ws.cleanup()


def _drill_wal() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        with WalWriteSession(ws) as session:
            wal_size = session.wal_path.stat().st_size
            if wal_size <= 0:
                raise DrillError("WAL file is unexpectedly empty")
            before = _source_file_hashes(ws)
            initial = check_database(ws)
            if not initial.ok:
                raise DrillError(f"WAL source check failed: {initial.error}")
            backup_database(ws, "wal")
            verification = verify_backup(ws, "wal")
            if not verification.ok or verification.metadata is None:
                raise DrillError(
                    "WAL backup verification failed: "
                    + "; ".join(verification.errors)
                )
            if verification.metadata["source"]["journal_mode"] != "wal":
                raise DrillError("backup metadata did not record WAL source")
            restored = restore_backup(ws, "wal")
            facts = _restored_facts(ws, restored.target)
            if facts["counts"]["children"] != WAL_CHILD_COUNT:
                raise DrillError(
                    f"WAL restore row count mismatch: {facts['counts']}"
                )
            if facts["special_ids"] != [1001, 1002]:
                raise DrillError(
                    f"WAL restore committed/uncommitted mismatch: {facts['special_ids']}"
                )
            if session.uncommitted is None or (
                session.uncommitted.execute(
                    "SELECT COUNT(*) FROM children WHERE id=?",
                    (WAL_UNCOMMITTED_ID,),
                ).fetchone()[0]
                != 1
            ):
                raise DrillError("uncommitted writer did not hold its row")
            if _source_file_hashes(ws) != before:
                raise DrillError("WAL source bytes changed during backup/restore")
        post = check_database(ws)
        if not post.ok:
            raise DrillError(f"WAL source check after session failed: {post.error}")
        facts_after = _restored_facts(ws, ws.source_path)
        if facts_after["special_ids"] != [1001, 1002]:
            raise DrillError(
                f"source after WAL session has unexpected special ids: {facts_after['special_ids']}"
            )
        return {
            "check_ok": True,
            "wal_size_bytes": wal_size,
            "committed_included": True,
            "uncommitted_excluded": True,
            "row_counts": facts["counts"],
            "source_unchanged": True,
        }
    finally:
        ws.cleanup()


def _expect_backup_rejected(ws: Workspace, name: str) -> None:
    try:
        backup_database(ws, name)
    except DrillError:
        pass
    else:
        raise DrillError(f"backup unexpectedly succeeded for {name}")
    if os.path.lexists(ws.backup_root / name):
        raise DrillError(f"rejected backup published a result: {name}")
    leftovers = list(ws.backup_root.glob(f"{STAGING_BACKUP_PREFIX}*"))
    if leftovers:
        raise DrillError(f"rejected backup left staging residue: {leftovers}")


def _drill_corrupt() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        seed_source(ws)
        inject_corruption(ws)
        before = _source_file_hashes(ws)
        result = check_database(ws)
        if result.ok:
            raise DrillError("corrupted database was reported as healthy")
        _expect_backup_rejected(ws, "corrupt")
        if _source_file_hashes(ws) != before:
            raise DrillError("corrupted source was modified by check/backup")
        return {
            "check_ok": False,
            "backup_rejected": True,
            "no_published_backup": True,
            "source_unchanged": True,
            "detected": result.error,
        }
    finally:
        ws.cleanup()


def _drill_truncated() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        seed_source(ws)
        inject_truncation(ws)
        before = _source_file_hashes(ws)
        result = check_database(ws)
        if result.ok:
            raise DrillError("truncated database was reported as healthy")
        _expect_backup_rejected(ws, "truncated")
        if _source_file_hashes(ws) != before:
            raise DrillError("truncated source was modified by check/backup")
        return {
            "check_ok": False,
            "backup_rejected": True,
            "no_published_backup": True,
            "source_unchanged": True,
            "detected": result.error,
        }
    finally:
        ws.cleanup()


def _drill_foreign_key() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        seed_source(ws)
        inject_foreign_key_orphan(ws)
        before = _source_file_hashes(ws)
        result = check_database(ws)
        if result.ok:
            raise DrillError("foreign key anomaly was reported as healthy")
        if result.integrity != ["ok"]:
            raise DrillError(
                f"expected integrity_check ok before FK check: {result.integrity}"
            )
        if not result.foreign_keys:
            raise DrillError("foreign_key_check did not report the orphan row")
        _expect_backup_rejected(ws, "fk")
        if _source_file_hashes(ws) != before:
            raise DrillError("source was modified by FK check/backup")
        return {
            "check_ok": False,
            "integrity_check": "ok",
            "foreign_key_violations": len(result.foreign_keys),
            "backup_rejected": True,
            "no_published_backup": True,
        }
    finally:
        ws.cleanup()


def _drill_interrupted() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        seed_source(ws)
        backup_database(ws, "keep")
        keep_before = _tree_snapshot(ws.backup_root / "keep")
        source_before = _source_file_hashes(ws)

        def backup_hook(status: int, remaining: int, total: int) -> None:
            if remaining < total:
                raise DrillInterrupted("injected backup interruption")

        try:
            backup_database(ws, "interrupted", _progress_hook=backup_hook)
        except DrillInterrupted:
            pass
        else:
            raise DrillError("injected backup interruption did not abort")
        if os.path.lexists(ws.backup_root / "interrupted"):
            raise DrillError("interrupted backup was published")
        if list(ws.backup_root.glob(f"{STAGING_BACKUP_PREFIX}*")):
            raise DrillError("interrupted backup left staging residue")

        target = ws.restore_root / "interrupted.sqlite3"

        def restore_hook() -> None:
            raise DrillInterrupted("injected restore interruption")

        try:
            restore_backup(
                ws, "keep", target, _before_publish_hook=restore_hook
            )
        except DrillInterrupted:
            pass
        else:
            raise DrillError("injected restore interruption did not abort")
        if os.path.lexists(target) or list(
            ws.restore_root.glob(f"{STAGING_RESTORE_PREFIX}*")
        ):
            raise DrillError("interrupted restore published or left residue")
        if _tree_snapshot(ws.backup_root / "keep") != keep_before:
            raise DrillError("existing backup changed after interruption")
        if _source_file_hashes(ws) != source_before:
            raise DrillError("source changed after interruption")
        if not verify_backup(ws, "keep").ok:
            raise DrillError("existing backup no longer verifies")
        restored = restore_backup(ws, "keep", target)
        if not restored.check.ok:
            raise DrillError("restore after interruption failed")
        return {
            "backup_interrupted_not_published": True,
            "restore_interrupted_not_published": True,
            "existing_backup_unchanged": True,
            "source_unchanged": True,
            "recovery_restore_ok": True,
        }
    finally:
        ws.cleanup()


def _expect_safety_refusal(call: Callable[[], Any], label: str) -> None:
    try:
        call()
    except SafetyError:
        return
    except DrillError as exc:
        raise DrillError(f"{label} raised {type(exc).__name__}, expected SafetyError") from exc
    raise DrillError(f"{label} was not refused")


def _drill_overwrite_refusal() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        seed_source(ws)
        backup_database(ws, "keep")
        source_before = _source_file_hashes(ws)
        backup_before = _tree_snapshot(ws.backup_root / "keep")
        existing = ws.restore_root / "occupied.sqlite3"
        existing.write_bytes(b"KEEP-ME")
        alias_dir = ws.restore_root / "aliasdir"
        os.symlink(ws.restore_root, alias_dir)
        symlink_target = ws.restore_root / "symlink.sqlite3"
        os.symlink(ws.source_path, symlink_target)
        hardlink_target = ws.restore_root / "hardlink.sqlite3"
        os.link(ws.source_path, hardlink_target)
        sidecar_target = ws.restore_root / "sidecar.sqlite3"
        sidecar_path = Path(str(sidecar_target) + "-wal")
        sidecar_path.write_bytes(b"STALE-WAL")
        refusals = {
            "source": lambda: restore_backup(ws, "keep", ws.source_path),
            "source_alias_path": lambda: restore_backup(
                ws, "keep", ws.restore_root / ".." / "source" / "source.sqlite3"
            ),
            "existing_target": lambda: restore_backup(ws, "keep", existing),
            "symlink_target": lambda: restore_backup(ws, "keep", symlink_target),
            "hardlink_target": lambda: restore_backup(ws, "keep", hardlink_target),
            "sidecar_leftover": lambda: restore_backup(ws, "keep", sidecar_target),
            "outside_restore_dir": lambda: restore_backup(
                ws, "keep", ws.root / "outside.sqlite3"
            ),
            "symlink_parent": lambda: restore_backup(
                ws, "keep", alias_dir / "nested.sqlite3"
            ),
            "existing_backup": lambda: backup_database(ws, "keep"),
        }
        for label, call in refusals.items():
            _expect_safety_refusal(call, label)
        if existing.read_bytes() != b"KEEP-ME":
            raise DrillError("existing restore target was modified")
        if sidecar_path.read_bytes() != b"STALE-WAL":
            raise DrillError("leftover sidecar was modified")
        if not os.path.islink(symlink_target):
            raise DrillError("symlink restore target was modified")
        if not os.path.samefile(hardlink_target, ws.source_path):
            raise DrillError("hardlink alias relationship changed")
        os.unlink(hardlink_target)
        if _source_file_hashes(ws) != source_before:
            raise DrillError("source changed after overwrite refusals")
        if _tree_snapshot(ws.backup_root / "keep") != backup_before:
            raise DrillError("existing backup changed after refusals")
        restored = restore_backup(ws, "keep")
        if not restored.check.ok:
            raise DrillError("valid restore failed after refusals")
        return {
            "refused_cases": len(refusals),
            "source_unchanged": True,
            "existing_targets_unchanged": True,
            "valid_restore_ok": True,
        }
    finally:
        ws.cleanup()


def _child_json_output(proc: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    if proc.returncode != 0:
        raise DrillError(
            f"child process failed with rc={proc.returncode}: {proc.stderr.strip()}"
        )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        raise DrillError("child process produced no JSON output")
    try:
        parsed = json.loads(lines[-1])
    except json.JSONDecodeError as exc:
        raise DrillError(f"invalid child JSON output: {lines[-1]!r}") from exc
    if not isinstance(parsed, dict):
        raise DrillError("child JSON output is not an object")
    return parsed


def _drill_concurrent_backup() -> dict[str, Any]:
    ws = Workspace.create()
    proc: subprocess.Popen[str] | None = None
    try:
        seed_source(ws)
        backup_database(ws, "keep")
        source_before = _source_file_hashes(ws)
        keep_before = _tree_snapshot(ws.backup_root / "keep")
        proc = _start_child_script(
            _gated_backup_child_script(),
            [str(HERE), str(ws.root), "race"],
        )
        try:
            line = _read_child_line(proc)
            if line != "READY":
                raise DrillError(f"backup winner did not reach READY: {line!r}")
            active = list(ws.backup_root.glob(f"{STAGING_BACKUP_PREFIX}*"))
            if len(active) != 1:
                raise DrillError(f"active backup staging count mismatch: {len(active)}")
            contender = _child_json_output(
                _run_child_script(
                    _contend_backup_child_script(),
                    [str(HERE), str(ws.root), "race"],
                )
            )
            if (
                contender.get("backup") != "busy"
                or contender.get("cleanup_staging") != "busy"
                or contender.get("active_backup_staging") != 1
                or contender.get("published") is not False
            ):
                raise DrillError(f"unexpected backup contender result: {contender}")
            if len(list(ws.backup_root.glob(f"{STAGING_BACKUP_PREFIX}*"))) != 1:
                raise DrillError("contender cleared active backup staging")
            _send_child_line(proc, "GO")
            line = _read_child_line(proc)
            if not line.startswith("OK "):
                raise DrillError(f"backup winner failed: {line!r}")
            winner_sha = line[3:]
            rc = proc.wait(timeout=CHILD_TIMEOUT_SECONDS)
            if rc != 0:
                raise DrillError(f"backup winner exited with rc={rc}")
        finally:
            _terminate_child(proc)
            proc = None
        verification = verify_backup(ws, "race")
        if not verification.ok or verification.metadata is None:
            raise DrillError(
                "race backup verification failed: " + "; ".join(verification.errors)
            )
        if verification.metadata["sha256"] != winner_sha:
            raise DrillError("winner digest does not match published backup metadata")
        published_dir = ws.backup_root / "race"
        if sorted(p.name for p in published_dir.iterdir()) != [
            "backup.json",
            "backup.sqlite3",
        ]:
            raise DrillError("race backup published with unexpected entries")
        if (published_dir / "backup.sqlite3").stat().st_nlink != 1:
            raise DrillError("race backup database link count is not 1")
        if list(ws.backup_root.glob(f"{STAGING_BACKUP_PREFIX}*")):
            raise DrillError("race backup left staging residue")
        race_before = _tree_snapshot(published_dir)
        _expect_safety_refusal(
            lambda: backup_database(ws, "race"), "post-completion same-name backup"
        )
        if _tree_snapshot(published_dir) != race_before:
            raise DrillError("post-completion backup attempt overwrote published data")
        if _source_file_hashes(ws) != source_before:
            raise DrillError("source changed during concurrent backup drill")
        if _tree_snapshot(ws.backup_root / "keep") != keep_before:
            raise DrillError("existing backup changed during concurrent backup drill")
        return {
            "winner_sha256": winner_sha,
            "loser_error": "WorkspaceBusyError",
            "active_staging_preserved": True,
            "only_one_published": True,
            "post_completion_refused": True,
            "source_unchanged": True,
            "existing_backup_unchanged": True,
        }
    finally:
        if proc is not None:
            _terminate_child(proc)
        ws.cleanup()


def _drill_concurrent_restore() -> dict[str, Any]:
    ws = Workspace.create()
    proc: subprocess.Popen[str] | None = None
    try:
        seed_source(ws)
        backup_database(ws, "keep")
        source_before = _source_file_hashes(ws)
        backup_before = _tree_snapshot(ws.backup_root / "keep")
        verification = verify_backup(ws, "keep")
        if not verification.ok or verification.metadata is None:
            raise DrillError("restore race setup backup failed verification")
        expected_sha = verification.metadata["sha256"]
        target = ws.restore_root / "race.sqlite3"
        proc = _start_child_script(
            _gated_restore_child_script(),
            [str(HERE), str(ws.root), "keep", str(target)],
        )
        try:
            line = _read_child_line(proc)
            if line != "READY":
                raise DrillError(f"restore winner did not reach READY: {line!r}")
            if os.path.lexists(target):
                raise DrillError("gated restore published before release")
            active = list(ws.restore_root.glob(f"{STAGING_RESTORE_PREFIX}*"))
            if len(active) != 1:
                raise DrillError(f"active restore staging count mismatch: {len(active)}")
            contender = _child_json_output(
                _run_child_script(
                    _contend_restore_child_script(),
                    [str(HERE), str(ws.root), "keep", str(target)],
                )
            )
            if (
                contender.get("restore") != "busy"
                or contender.get("cleanup_staging") != "busy"
                or contender.get("active_restore_staging") != 1
                or contender.get("target_exists") is not False
            ):
                raise DrillError(f"unexpected restore contender result: {contender}")
            if len(list(ws.restore_root.glob(f"{STAGING_RESTORE_PREFIX}*"))) != 1:
                raise DrillError("contender cleared active restore staging")
            if os.path.lexists(target):
                raise DrillError("contender published restore target")
            _send_child_line(proc, "GO")
            line = _read_child_line(proc)
            if not line.startswith("OK "):
                raise DrillError(f"restore winner failed: {line!r}")
            winner_sha = line[3:]
            rc = proc.wait(timeout=CHILD_TIMEOUT_SECONDS)
            if rc != 0:
                raise DrillError(f"restore winner exited with rc={rc}")
        finally:
            _terminate_child(proc)
            proc = None
        if winner_sha != expected_sha:
            raise DrillError("restore winner digest mismatch")
        if not os.path.isfile(target) or target.stat().st_nlink != 1:
            raise DrillError("restore race target missing or has unexpected link count")
        if _sha256_file(target) != expected_sha:
            raise DrillError("restore race target digest mismatch")
        check = check_database(ws, target)
        if not check.ok:
            raise DrillError(f"restore race target check failed: {check.error}")
        for suffix in SIDECAR_SUFFIXES:
            if os.path.lexists(str(target) + suffix):
                raise DrillError("restore race target has unexpected sidecar")
        if list(ws.restore_root.glob(f"{STAGING_RESTORE_PREFIX}*")):
            raise DrillError("restore race left staging residue")
        target_before = _sha256_file(target)
        _expect_safety_refusal(
            lambda: restore_backup(ws, "keep", target),
            "post-completion same-target restore",
        )
        if _sha256_file(target) != target_before:
            raise DrillError("post-completion restore attempt overwrote target")
        if _source_file_hashes(ws) != source_before:
            raise DrillError("source changed during concurrent restore drill")
        if _tree_snapshot(ws.backup_root / "keep") != backup_before:
            raise DrillError("existing backup changed during concurrent restore drill")
        return {
            "winner_sha256": winner_sha,
            "loser_error": "WorkspaceBusyError",
            "active_staging_preserved": True,
            "only_one_published": True,
            "post_completion_refused": True,
            "source_unchanged": True,
            "existing_backup_unchanged": True,
        }
    finally:
        if proc is not None:
            _terminate_child(proc)
        ws.cleanup()


def _drill_sqlite_busy() -> dict[str, Any]:
    ws = Workspace.create()
    holder: dict[str, sqlite3.Connection] = {}
    try:
        seed_source(ws)
        backup_database(ws, "keep")
        source_before = _source_file_hashes(ws)
        keep_before = _tree_snapshot(ws.backup_root / "keep")

        def lock_source():
            conn = sqlite3.connect(ws.source_path, isolation_level=None)
            try:
                conn.execute("BEGIN EXCLUSIVE")
            except BaseException:
                conn.close()
                raise
            holder["conn"] = conn

        started = time.monotonic()
        try:
            backup_database(ws, "busy", _before_copy_hook=lock_source)
        except SqliteBusyError:
            pass
        except DrillError as exc:
            raise DrillError(
                f"expected SqliteBusyError, got {type(exc).__name__}: {exc}"
            ) from exc
        else:
            raise DrillError("backup unexpectedly succeeded under exclusive SQLite lock")
        finally:
            locker = holder.pop("conn", None)
            if locker is not None:
                try:
                    locker.rollback()
                finally:
                    locker.close()
        busy_seconds = time.monotonic() - started
        if busy_seconds > 5.0:
            raise DrillError(
                f"SQLite busy backup exceeded bounded wait: {busy_seconds:.2f}s"
            )
        if os.path.lexists(ws.backup_root / "busy"):
            raise DrillError("SQLite busy backup published a result")
        if list(ws.backup_root.glob(f"{STAGING_BACKUP_PREFIX}*")):
            raise DrillError("SQLite busy backup left staging residue")
        if _source_file_hashes(ws) != source_before:
            raise DrillError("source changed during SQLite busy backup")
        if _tree_snapshot(ws.backup_root / "keep") != keep_before:
            raise DrillError("existing backup changed during SQLite busy backup")

        locker = sqlite3.connect(ws.source_path, isolation_level=None)
        try:
            locker.execute("BEGIN EXCLUSIVE")
            started_check = time.monotonic()
            check = check_database(ws)
            check_seconds = time.monotonic() - started_check
        finally:
            locker.rollback()
            locker.close()
        if check.ok:
            raise DrillError("check_database succeeded under exclusive SQLite lock")
        if check_seconds > 5.0:
            raise DrillError(
                f"SQLite busy check exceeded bounded wait: {check_seconds:.2f}s"
            )

        retry = backup_database(ws, "busy")
        if not verify_backup(ws, "busy").ok:
            raise DrillError("backup retry after SQLite busy failed verification")
        if retry.metadata["sha256"] != verify_backup(ws, "busy").metadata["sha256"]:
            raise DrillError("backup retry digest mismatch")
        if _source_file_hashes(ws) != source_before:
            raise DrillError("source changed after SQLite busy retry")
        if _tree_snapshot(ws.backup_root / "keep") != keep_before:
            raise DrillError("existing backup changed after SQLite busy retry")
        return {
            "busy_backup_rejected": True,
            "busy_backup_seconds": round(busy_seconds, 3),
            "check_under_busy_ok": False,
            "check_seconds": round(check_seconds, 3),
            "bounded": True,
            "no_publish": True,
            "retry_ok": True,
            "source_unchanged": True,
            "existing_backup_unchanged": True,
        }
    finally:
        locker = holder.pop("conn", None)
        if locker is not None:
            try:
                locker.rollback()
            finally:
                locker.close()
        ws.cleanup()


def _drill_post_publish_interrupt() -> dict[str, Any]:
    ws = Workspace.create()
    try:
        seed_source(ws)
        backup_database(ws, "keep")
        source_before = _source_file_hashes(ws)
        keep_before = _tree_snapshot(ws.backup_root / "keep")
        keep_meta = verify_backup(ws, "keep").metadata
        if keep_meta is None:
            raise DrillError("keep backup metadata unavailable")
        expected_sha = keep_meta["sha256"]

        crashed_backup = _run_child_script(
            _post_publish_backup_child_script(),
            [str(HERE), str(ws.root), "published"],
        )
        if crashed_backup.returncode != PUBLISH_CRASH_BACKUP_CODE:
            raise DrillError(
                "backup publish crash child returned "
                f"{crashed_backup.returncode}: {crashed_backup.stderr.strip()}"
            )
        reopened = Workspace.open(ws.root)
        published_dir = reopened.backup_root / "published"
        if not published_dir.is_dir():
            raise DrillError("backup interrupted after publish is missing")
        verification = verify_backup(reopened, "published")
        if not verification.ok or verification.metadata is None:
            raise DrillError(
                "post-publish backup failed verification: "
                + "; ".join(verification.errors)
            )
        published_db = published_dir / BACKUP_DB_NAME
        if verification.metadata["sha256"] != _sha256_file(published_db):
            raise DrillError("post-publish backup digest mismatch")
        if (
            published_db.stat().st_nlink != 1
            or (published_dir / BACKUP_META_NAME).stat().st_nlink != 1
        ):
            raise DrillError("post-publish backup file link count is not 1")
        published_before = _tree_snapshot(published_dir)
        cleanup_backup_1 = reopened.cleanup_staging()
        cleanup_backup_2 = reopened.cleanup_staging()
        if cleanup_backup_1 or cleanup_backup_2:
            raise DrillError("repeated cleanup removed published backup residue")
        if _tree_snapshot(published_dir) != published_before:
            raise DrillError("repeated cleanup altered published backup")
        if not verify_backup(reopened, "published").ok:
            raise DrillError("published backup invalid after repeated cleanup")
        _expect_safety_refusal(
            lambda: backup_database(reopened, "published"),
            "backup crash retry using existing name",
        )
        if _tree_snapshot(published_dir) != published_before:
            raise DrillError("refused retry altered published backup")
        backup_database(reopened, "after-crash")
        if not verify_backup(reopened, "after-crash").ok:
            raise DrillError("new backup after publish crash failed verification")
        if _tree_snapshot(published_dir) != published_before:
            raise DrillError("new backup altered earlier published backup")

        target = reopened.restore_root / "published.sqlite3"
        crashed_restore = _run_child_script(
            _post_publish_restore_child_script(),
            [str(HERE), str(reopened.root), "keep", str(target)],
        )
        if crashed_restore.returncode != PUBLISH_CRASH_RESTORE_CODE:
            raise DrillError(
                "restore publish crash child returned "
                f"{crashed_restore.returncode}: {crashed_restore.stderr.strip()}"
            )
        if not target.is_file():
            raise DrillError("restore interrupted between link and unlink lost target")
        stagings = sorted(reopened.restore_root.glob(f"{STAGING_RESTORE_PREFIX}*"))
        if len(stagings) != 1:
            raise DrillError(f"expected one restore staging hardlink, got {len(stagings)}")
        staging = stagings[0]
        if (
            not os.path.samefile(target, staging)
            or target.stat().st_nlink != 2
            or staging.stat().st_nlink != 2
        ):
            raise DrillError("restore publish crash did not leave expected hardlink pair")
        if _sha256_file(target) != expected_sha:
            raise DrillError("restore publish crash target digest mismatch")
        if _restored_facts(ws, target)["counts"]["children"] != BASE_CHILD_COUNT:
            raise DrillError("restore publish crash target synthetic data mismatch")

        reopened_after_restore = Workspace.open(ws.root)
        removed_restore_1 = reopened_after_restore.cleanup_staging()
        if len(removed_restore_1) != 1:
            raise DrillError(
                f"restore staging cleanup removed unexpected entries: {removed_restore_1}"
            )
        if os.path.lexists(staging) or not target.is_file():
            raise DrillError("restore staging cleanup damaged target or left staging")
        if target.stat().st_nlink != 1:
            raise DrillError("target link count did not return to 1 after cleanup")
        target_after_cleanup = _sha256_file(target)
        if target_after_cleanup != expected_sha:
            raise DrillError("target digest changed after staging cleanup")
        post_check = check_database(reopened_after_restore, target)
        if not post_check.ok:
            raise DrillError(f"cleaned restore target check failed: {post_check.error}")
        removed_restore_2 = reopened_after_restore.cleanup_staging()
        if removed_restore_2:
            raise DrillError(
                f"repeated restore cleanup removed unexpected entries: {removed_restore_2}"
            )
        if target.stat().st_nlink != 1 or _sha256_file(target) != target_after_cleanup:
            raise DrillError("repeated cleanup altered final restore target")
        for suffix in SIDECAR_SUFFIXES:
            if os.path.lexists(str(target) + suffix):
                raise DrillError("final restore target has unexpected sidecar")
        _expect_safety_refusal(
            lambda: restore_backup(reopened_after_restore, "keep", target),
            "restore crash retry using existing target",
        )
        if _sha256_file(target) != expected_sha:
            raise DrillError("refused retry overwrote restored target")
        retried_restore = restore_backup(reopened_after_restore, "keep")
        if not retried_restore.check.ok:
            raise DrillError("new restore after crash cleanup failed")
        if _source_file_hashes(ws) != source_before:
            raise DrillError("source changed during post-publish interruption drill")
        if _tree_snapshot(ws.backup_root / "keep") != keep_before:
            raise DrillError("existing backup changed during post-publish interruption")
        if _tree_snapshot(published_dir) != published_before:
            raise DrillError("published backup changed after post-publish interruption")
        return {
            "backup_published_survived_crash": True,
            "backup_reopen_verified": True,
            "backup_repeated_cleanup_noop": True,
            "backup_retry_new_name_ok": True,
            "restore_crashed_between_link_and_unlink": True,
            "restore_crash_hardlink_nlink": 2,
            "restore_cleanup_removed_staging_only": True,
            "restore_repeated_cleanup_noop": True,
            "final_target_nlink": 1,
            "final_target_verified": True,
            "restore_retry_new_target_ok": True,
            "source_unchanged": True,
            "existing_backup_unchanged": True,
        }
    finally:
        ws.cleanup()


def run_acceptance_drill() -> dict[str, Any]:
    scenarios: tuple[tuple[str, Callable[[], dict[str, Any]]], ...] = (
        ("normal", _drill_normal),
        ("wal", _drill_wal),
        ("corrupt", _drill_corrupt),
        ("truncated", _drill_truncated),
        ("foreign_key", _drill_foreign_key),
        ("interrupted", _drill_interrupted),
        ("overwrite_refusal", _drill_overwrite_refusal),
        ("concurrent_backup", _drill_concurrent_backup),
        ("concurrent_restore", _drill_concurrent_restore),
        ("sqlite_busy", _drill_sqlite_busy),
        ("post_publish_interrupt", _drill_post_publish_interrupt),
    )
    report: dict[str, Any] = {
        "format": REPORT_FORMAT,
        "synthetic_only": True,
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
        str(HERE), pattern="test_integrity_drill.py", top_level_dir=str(HERE)
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    prune_runtime_root()
    return 0 if result.wasSuccessful() else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "SQLite 一致性检查、可验证备份与隔离恢复演练。"
            "仅处理本工具在 spikes/data-integrity/.runtime/ 生成的临时合成库；"
            "不提供任何外部数据库/目录路径参数。"
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("drill", help="执行完整合成演练并输出 JSON 报告")
    subparsers.add_parser("test", help="运行内置单元测试")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "drill":
            report = run_acceptance_drill()
            print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
            return 0 if report["status"] == "ok" else 1
        if args.command == "test":
            return run_unit_tests()
    finally:
        prune_runtime_root()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
