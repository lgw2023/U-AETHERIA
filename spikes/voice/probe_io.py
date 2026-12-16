"""Shared safe output reservation and exclusive artifact publication.

Used by the V04 TTS probe and V05 ASR probe. The output directory is reserved
before network use with an O_EXCL lock file; pre-existing protected artifact
names (regular files, directories, valid or dangling symlinks) are refused and
never removed/overwritten. Final artifacts are published with atomic no-replace
hard-link semantics; cleanup only removes files whose inode still belongs to
the current run.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from typing import Dict, List, Optional, Sequence, Tuple
import wave


class OutputPathError(RuntimeError):
    """Safe output-path refusal; code is a fixed non-sensitive token."""

    _CODES = frozenset(
        {
            "output_conflict",
            "output_busy",
            "output_path_invalid",
            "output_write_failed",
        }
    )

    def __init__(self, code: str) -> None:
        self.code = code if code in self._CODES else "output_path_invalid"
        super().__init__(self.code)


class OutputReservation:
    """Directory lock plus ownership-safe cleanup tracking for one probe run."""

    def __init__(
        self,
        output_dir: Path,
        lock_path: Path,
        lock_identity: Tuple[int, int],
    ) -> None:
        self.output_dir = output_dir
        self.lock_path = lock_path
        self.lock_identity = lock_identity
        self.created_files: List[Tuple[Path, Tuple[int, int]]] = []
        self._released = False

    @property
    def released(self) -> bool:
        return self._released

    def track_created(self, path: Path, identity: Tuple[int, int]) -> None:
        self.created_files.append((path, identity))

    def cleanup_created_files(self) -> None:
        for path, identity in reversed(self.created_files):
            unlink_if_same_identity(path, identity)
        self.created_files.clear()

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        unlink_if_same_identity(self.lock_path, self.lock_identity)


def stat_identity(stat_result: os.stat_result) -> Tuple[int, int]:
    return (int(stat_result.st_dev), int(stat_result.st_ino))


def unlink_if_same_identity(path: Path, identity: Optional[Tuple[int, int]]) -> bool:
    if identity is None:
        return False
    try:
        current = os.lstat(path)
    except OSError:
        return False
    if stat_identity(current) != identity:
        return False
    try:
        os.unlink(path)
        return True
    except OSError:
        return False


def prepare_output_dir(
    output_dir: Path,
    *,
    protected_names: Sequence[str],
    lock_name: str,
) -> OutputReservation:
    """Reserve an explicit output directory before any credential/network use.

    Never deletes or replaces existing history. Refuses existing protected
    artifacts (regular files, directories, or symlinks including dangling
    symlinks) and refuses a concurrent/stale probe lock. Acquires the lock with
    O_EXCL so two runs in the same directory cannot both enter the probe.
    """

    if not isinstance(output_dir, Path):
        output_dir = Path(output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        if not output_dir.is_dir():
            raise OutputPathError("output_path_invalid")
    except OutputPathError:
        raise
    except OSError:
        raise OutputPathError("output_path_invalid") from None

    lock_path = output_dir / lock_name
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise OutputPathError("output_busy") from None
    except OSError:
        raise OutputPathError("output_path_invalid") from None

    lock_identity: Optional[Tuple[int, int]] = None
    try:
        try:
            lock_identity = stat_identity(os.fstat(fd))
        finally:
            os.close(fd)
        for name in protected_names:
            target = output_dir / name
            try:
                os.lstat(target)
            except FileNotFoundError:
                continue
            except OSError:
                raise OutputPathError("output_path_invalid") from None
            raise OutputPathError("output_conflict")
        return OutputReservation(output_dir, lock_path, lock_identity)
    except Exception as exc:
        if lock_identity is not None:
            unlink_if_same_identity(lock_path, lock_identity)
        if isinstance(exc, OutputPathError):
            raise
        raise OutputPathError("output_path_invalid") from None


def publish_temp_exclusive(
    temp_path: Path,
    final_path: Path,
    temp_identity: Tuple[int, int],
) -> Tuple[int, int]:
    """Atomically publish a temp file only if final_path does not exist."""

    try:
        os.link(str(temp_path), str(final_path))
    except FileExistsError:
        raise OutputPathError("output_conflict") from None
    except OSError:
        raise OutputPathError("output_write_failed") from None
    return temp_identity


def atomic_write_bytes_exclusive(final_path: Path, data: bytes) -> Tuple[int, int]:
    fd, temp_name = tempfile.mkstemp(
        prefix=".probe_", suffix=".tmp", dir=str(final_path.parent)
    )
    temp_path = Path(temp_name)
    temp_identity: Optional[Tuple[int, int]] = None
    fd_open = True
    try:
        temp_identity = stat_identity(os.fstat(fd))
        with os.fdopen(fd, "wb") as handle:
            fd_open = False
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        return publish_temp_exclusive(temp_path, final_path, temp_identity)
    finally:
        if fd_open:
            try:
                os.close(fd)
            except OSError:
                pass
        unlink_if_same_identity(temp_path, temp_identity)


def atomic_write_json_exclusive(
    final_path: Path, payload: Dict[str, object]
) -> Tuple[int, int]:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    return atomic_write_bytes_exclusive(final_path, text.encode("utf-8"))


def atomic_write_wav_exclusive(
    final_path: Path,
    pcm: bytes,
    *,
    sample_rate: int = 24000,
) -> Tuple[int, int]:
    fd, temp_name = tempfile.mkstemp(
        prefix=".probe_", suffix=".wav.tmp", dir=str(final_path.parent)
    )
    temp_path = Path(temp_name)
    temp_identity: Optional[Tuple[int, int]] = None
    try:
        temp_identity = stat_identity(os.fstat(fd))
        os.close(fd)
        fd = -1
        with wave.open(temp_name, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(sample_rate)
            wav_file.writeframes(pcm)
        return publish_temp_exclusive(temp_path, final_path, temp_identity)
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        unlink_if_same_identity(temp_path, temp_identity)


class SafeArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that never echoes arbitrary argv values on errors."""

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        sys.stderr.write("probe_cli_error=invalid_arguments\n")
        raise SystemExit(2)
