#!/usr/bin/env python3
"""D10 共用合成演练基础构件（无反向模块依赖）。

只提供通用、可审查的本地文件/SQLite/工作区/测试结果辅助函数；各演练模块保留
自己的业务 schema、异常类型、锁与发布后清理约定。所有路径参数仅由本工具调用，
CLI 不接收用户路径。
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import io
import json
import math
import os
import re
import secrets
import shutil
import sqlite3
import stat
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from typing import Any, Callable

SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")
SQLITE_READONLY_TIMEOUT_SECONDS = 5.0
SQLITE_BUSY = 5
SQLITE_LOCKED = 6
UNITTEST_REPORT_FORMAT = "u-aetheria.unittest-report-v1"
UNITTEST_REPORT_VERSION = 1


class CommonDrillError(Exception):
    """共用基础层失败。"""


class SqliteBackupBusyError(CommonDrillError):
    """SQLite 在线备份在限定时限内持续忙锁。"""

    def __init__(self, timeout_seconds: float, status: int):
        super().__init__(
            f"SQLite online backup remained busy for more than {timeout_seconds:.2f}s "
            f"(status={status})"
        )
        self.timeout_seconds = timeout_seconds
        self.status = status


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path | str, *, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def fsync_file(path: Path | str) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def fsync_dir(path: Path | str) -> None:
    fsync_file(path)


def json_bytes(obj: Any) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode(
        "utf-8"
    )


def strict_json_loads(text: str) -> Any:
    """拒绝重复键、NaN/Infinity 与非有限/越界数值。"""

    def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        obj: dict[str, Any] = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"duplicate JSON key: {key!r}")
            obj[key] = value
        return obj

    def reject_constant(token: str) -> Any:
        raise ValueError(f"invalid JSON constant: {token}")

    def parse_finite_float(token: str) -> float:
        value = float(token)
        if not math.isfinite(value):
            raise ValueError("non-finite JSON number")
        return value

    def parse_bounded_int(token: str) -> int:
        value = int(token)
        if value < -(2**63) or value > 2**63 - 1:
            raise ValueError("JSON integer overflow")
        return value

    return json.loads(
        text,
        object_pairs_hook=reject_duplicate_keys,
        parse_constant=reject_constant,
        parse_float=parse_finite_float,
        parse_int=parse_bounded_int,
    )


def is_int(value: Any) -> bool:
    """严格整数：排除 True/False 冒充 1/0。"""
    return isinstance(value, int) and not isinstance(value, bool)


def write_bytes_exclusive(path: Path | str, data: bytes, mode: int = 0o600) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def write_bytes_replace(path: Path | str, data: bytes, mode: int = 0o600) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def write_json_exclusive(path: Path | str, data: dict[str, Any]) -> None:
    with open(path, "x", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def lstat_regular_no_alias(
    path: Path | str, what: str, error_cls: type[Exception]
) -> os.stat_result:
    try:
        st = os.lstat(path)
    except FileNotFoundError as exc:
        raise error_cls(f"{what} does not exist") from exc
    if stat.S_ISLNK(st.st_mode):
        raise error_cls(f"{what} must not be a symlink")
    if not stat.S_ISREG(st.st_mode):
        raise error_cls(f"{what} must be a regular file")
    if st.st_nlink != 1:
        raise error_cls(f"{what} must not be a hardlink/alias (nlink={st.st_nlink})")
    return st


def remove_path(path: Path | str) -> None:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode):
        shutil.rmtree(path)
    else:
        os.unlink(path)


def prune_runtime_root(runtime_dir: Path | str) -> None:
    try:
        Path(runtime_dir).rmdir()
    except OSError:
        pass


def create_runtime_workspace(
    runtime_dir: Path,
    *,
    prefix: str,
    subdirs: tuple[str, ...],
    manifest_name: str,
    manifest_format: str,
    manifest_version: int,
    error_cls: type[Exception],
) -> tuple[Path, dict[str, Any]]:
    if runtime_dir.is_symlink():
        raise error_cls("runtime directory must not be a symlink")
    runtime_dir.mkdir(mode=0o700, exist_ok=True)
    if not runtime_dir.is_dir():
        raise error_cls("runtime path is not a directory")
    root = Path(tempfile.mkdtemp(prefix=prefix, dir=str(runtime_dir)))
    try:
        os.chmod(root, 0o700)
        for sub in subdirs:
            (root / sub).mkdir(mode=0o700)
        manifest = {
            "format": manifest_format,
            "format_version": manifest_version,
            "synthetic_only": True,
            "workspace_id": uuid.uuid4().hex,
            "nonce": secrets.token_hex(16),
            "created_at": utc_now(),
        }
        write_json_exclusive(root / manifest_name, manifest)
        fsync_dir(root)
        return root, manifest
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise


def open_runtime_workspace(
    root: Path | str,
    *,
    runtime_dir: Path,
    prefix: str | None,
    manifest_name: str,
    manifest_format: str,
    manifest_version: int,
    subdirs: tuple[str, ...],
    error_cls: type[Exception],
    outside_message: str = "workspace is outside the managed runtime directory",
) -> tuple[Path, dict[str, Any]]:
    candidate = Path(root)
    if not candidate.is_absolute():
        raise error_cls("workspace path must be absolute")
    if os.path.islink(candidate):
        raise error_cls("workspace root must not be a symlink")
    real = Path(os.path.realpath(candidate))
    runtime_real = Path(os.path.realpath(runtime_dir))
    if real.parent != runtime_real or (
        prefix is not None and not real.name.startswith(prefix)
    ):
        raise error_cls(outside_message)
    if not real.is_dir():
        raise error_cls("workspace does not exist")
    manifest_path = real / manifest_name
    lstat_regular_no_alias(manifest_path, "workspace manifest", error_cls)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise error_cls(f"invalid workspace manifest: {exc}") from exc
    required = {
        "format",
        "format_version",
        "synthetic_only",
        "workspace_id",
        "nonce",
        "created_at",
    }
    if not isinstance(manifest, dict) or set(manifest) != required:
        raise error_cls("workspace manifest has unexpected fields")
    if (
        manifest.get("format") != manifest_format
        or not is_int(manifest.get("format_version"))
        or manifest.get("format_version") != manifest_version
        or manifest.get("synthetic_only") is not True
        or not isinstance(manifest.get("workspace_id"), str)
        or not re.fullmatch(r"[0-9a-f]{32}", manifest["workspace_id"])
        or not isinstance(manifest.get("nonce"), str)
        or not re.fullmatch(r"[0-9a-f]{32}", manifest["nonce"])
        or not isinstance(manifest.get("created_at"), str)
    ):
        raise error_cls("workspace manifest values are invalid")
    for sub in subdirs:
        sub_path = real / sub
        if os.path.islink(sub_path) or not sub_path.is_dir():
            raise error_cls(f"workspace subdirectory is unsafe: {sub}")
    return real, manifest


def guard_workspace_file(
    ws_root: Path | str,
    path: Path | str,
    what: str,
    error_cls: type[Exception],
) -> Path:
    candidate = Path(path)
    if not candidate.is_absolute():
        raise error_cls(f"{what} path must be absolute")
    p = Path(os.path.abspath(candidate))
    if os.path.islink(p):
        raise error_cls(f"{what} must not be a symlink")
    root_real = Path(os.path.realpath(ws_root))
    if not Path(os.path.realpath(p)).is_relative_to(root_real):
        raise error_cls(f"{what} is outside the workspace")
    lstat_regular_no_alias(p, what, error_cls)
    return p


def guard_direct_child_target(
    ws_root: Path | str,
    parent: Path | str,
    target: Path | str,
    error_cls: type[Exception],
    *,
    sidecar_suffixes: tuple[str, ...] = SIDECAR_SUFFIXES,
) -> Path:
    parent_path = Path(parent)
    if os.path.islink(parent_path) or Path(os.path.realpath(parent_path)) != parent_path:
        raise error_cls("output parent directory is unsafe")
    if parent_path.parent != Path(ws_root):
        raise error_cls("output parent escapes workspace")
    t = Path(os.path.abspath(target))
    if t.parent != parent_path:
        raise error_cls("output target escapes parent directory")
    if os.path.lexists(t):
        raise error_cls(f"refusing to overwrite existing target: {t.name}")
    for suffix in sidecar_suffixes:
        if os.path.lexists(str(t) + suffix):
            raise error_cls(f"refusing target with leftover sidecar ({suffix})")
    return t


def publish_hardlink_no_overwrite(
    staging: Path | str, target: Path | str, *, fsync_parent: bool = True
) -> None:
    staging_path = Path(staging)
    target_path = Path(target)
    staging_stat = os.lstat(staging_path)
    os.link(staging_path, target_path)
    try:
        if fsync_parent:
            fsync_dir(target_path.parent)
    except BaseException:
        try:
            target_stat = os.lstat(target_path)
            if (
                stat.S_ISREG(target_stat.st_mode)
                and not stat.S_ISLNK(target_stat.st_mode)
                and (target_stat.st_dev, target_stat.st_ino)
                == (staging_stat.st_dev, staging_stat.st_ino)
            ):
                os.unlink(target_path)
        except OSError:
            pass
        raise


def connect_readonly(
    path: Path | str, *, timeout: float = SQLITE_READONLY_TIMEOUT_SECONDS
) -> sqlite3.Connection:
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True, timeout=timeout)


def sqlite_health(conn: sqlite3.Connection) -> tuple[list[str], list[list[Any]]]:
    integrity = [str(row[0]) for row in conn.execute("PRAGMA integrity_check").fetchall()]
    foreign_keys = [
        list(row) for row in conn.execute("PRAGMA foreign_key_check").fetchall()
    ]
    return integrity, foreign_keys


def sqlite_online_backup(
    source_conn: sqlite3.Connection,
    destination: Path | str,
    *,
    pages: int = -1,
    sleep_seconds: float = 0.01,
    busy_timeout_seconds: float = SQLITE_READONLY_TIMEOUT_SECONDS,
    progress_hook: Callable[[int, int, int], None] | None = None,
    destination_foreign_keys: bool = False,
    normalize_journal_mode: bool = False,
    chmod_mode: int | None = None,
    fsync: bool = False,
) -> str | None:
    dest_path = Path(destination)
    if os.path.lexists(dest_path):
        raise CommonDrillError("backup destination already exists")
    started = time.monotonic()
    deadline = started + busy_timeout_seconds
    dest = sqlite3.connect(str(dest_path), isolation_level=None)
    try:
        if destination_foreign_keys:
            dest.execute("PRAGMA foreign_keys=ON")

        def progress(status: int, remaining: int, total: int) -> None:
            if status in (SQLITE_BUSY, SQLITE_LOCKED) and time.monotonic() >= deadline:
                raise SqliteBackupBusyError(busy_timeout_seconds, status)
            if progress_hook is not None:
                progress_hook(status, remaining, total)

        source_conn.backup(
            dest,
            pages=pages,
            progress=progress,
            sleep=sleep_seconds,
        )
        mode: str | None = None
        if normalize_journal_mode:
            mode = (
                str(dest.execute("PRAGMA journal_mode=DELETE").fetchone()[0]).lower()
            )
        if chmod_mode is not None:
            os.chmod(dest_path, chmod_mode)
    finally:
        dest.close()
    if fsync:
        fsync_file(dest_path)
    return mode


def _unittest_run_suite(
    suite: unittest.TestSuite,
    *,
    emit_text: bool,
    verbosity: int,
    stream: Any | None,
    suite_label: str,
) -> dict[str, Any]:
    started = time.perf_counter()

    class StructuredTextTestResult(unittest.TextTestResult):
        def __init__(self, *args: Any, **kwargs: Any):
            super().__init__(*args, **kwargs)
            self.started_ids: list[str] = []

        def startTest(self, test: unittest.TestCase) -> None:
            super().startTest(test)
            self.started_ids.append(test.id())

    output_stream = stream if emit_text else io.StringIO()
    runner = unittest.TextTestRunner(
        stream=output_stream,
        verbosity=verbosity,
        resultclass=StructuredTextTestResult,
    )
    result = runner.run(suite)
    duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
    successful = bool(result.wasSuccessful())
    tests_run = int(result.testsRun)
    failures = len(result.failures)
    errors = len(result.errors)
    skipped = len(result.skipped)
    expected_failures = len(result.expectedFailures)
    unexpected_successes = len(result.unexpectedSuccesses)
    tests_passed = max(
        0,
        tests_run
        - failures
        - errors
        - skipped
        - expected_failures
        - unexpected_successes,
    )
    report = {
        "format": UNITTEST_REPORT_FORMAT,
        "format_version": UNITTEST_REPORT_VERSION,
        "suite": suite_label,
        "status": "ok" if successful else "failed",
        "ok": successful,
        "exit_code": 0 if successful else 1,
        "successful": successful,
        "tests_run": tests_run,
        "tests_passed": tests_passed,
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
        "expected_failures": expected_failures,
        "unexpected_successes": unexpected_successes,
        "failed_tests": [test.id() for test, _ in result.failures],
        "error_tests": [test.id() for test, _ in result.errors],
        "skipped_tests": [test.id() for test, _ in result.skipped],
        "duration_ms": duration_ms,
    }
    return report


def run_unittest_suite(
    suite: unittest.TestSuite,
    *,
    emit_text: bool = True,
    verbosity: int = 2,
    stream: Any | None = None,
    suite_label: str = "suite",
) -> dict[str, Any]:
    return _unittest_run_suite(
        suite,
        emit_text=emit_text,
        verbosity=verbosity,
        stream=stream,
        suite_label=suite_label,
    )


def run_unittest_discovery(
    start_dir: Path | str,
    pattern: str,
    *,
    top_level_dir: Path | str | None = None,
    emit_text: bool = True,
    verbosity: int = 2,
    stream: Any | None = None,
) -> dict[str, Any]:
    loader = unittest.TestLoader()
    suite = loader.discover(
        str(start_dir),
        pattern=pattern,
        top_level_dir=str(top_level_dir or start_dir),
    )
    return run_unittest_suite(
        suite,
        emit_text=emit_text,
        verbosity=verbosity,
        stream=stream,
        suite_label=Path(pattern).name,
    )


def run_unittest_cli(
    start_dir: Path | str,
    pattern: str,
    *,
    top_level_dir: Path | str | None = None,
    json_output: bool = False,
    prune: Callable[[], None] | None = None,
    verbosity: int = 2,
) -> int:
    try:
        report = run_unittest_discovery(
            start_dir,
            pattern,
            top_level_dir=top_level_dir,
            emit_text=not json_output,
            verbosity=verbosity,
        )
    finally:
        if prune is not None:
            prune()
    if json_output:
        print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0 if report["successful"] else 1
