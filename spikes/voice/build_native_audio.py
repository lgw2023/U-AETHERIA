#!/usr/bin/env python3
"""Build the V06 macOS offline AVAudioEngine helper into an explicit build dir.

Defaults to spikes/voice/.build_v06 (gitignored). All temporary files and the
Swift module cache are confined to the build directory. No network, package
manager, installation, or third-party dependency is used.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

_HERE = Path(__file__).resolve().parent
DEFAULT_BUILD_DIR = _HERE / ".build_v06"
SOURCE_NAME = "native_audio_renderer.swift"
HELPER_NAME = "macos_audio_renderer"


def _swiftc_path() -> str:
    found = shutil.which("swiftc")
    if found:
        return found
    xcrun = shutil.which("xcrun")
    if xcrun:
        result = subprocess.run(
            [xcrun, "--find", "swiftc"],
            check=False,
            capture_output=True,
            text=True,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    raise RuntimeError("swiftc not found (Swift toolchain is required to build V06)")


def build_native_helper(
    *,
    build_dir: str | os.PathLike[str] | None = None,
    source: str | os.PathLike[str] | None = None,
    verbose: bool = False,
) -> Path:
    build_path = (
        Path(build_dir).expanduser().resolve()
        if build_dir is not None
        else DEFAULT_BUILD_DIR.resolve()
    )
    source_path = (
        Path(source).expanduser().resolve()
        if source is not None
        else (_HERE / SOURCE_NAME).resolve()
    )
    if not source_path.is_file():
        raise FileNotFoundError(f"Swift helper source not found: {source_path}")
    build_path.mkdir(parents=True, exist_ok=True)
    cache_dir = build_path / "module-cache"
    tmp_dir = build_path / "tmp"
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir.mkdir(parents=True, exist_ok=True)
    output_path = build_path / HELPER_NAME
    tmp_output = build_path / f".{HELPER_NAME}.building"
    if tmp_output.exists():
        tmp_output.unlink()
    swiftc = _swiftc_path()
    env = dict(os.environ)
    env["TMPDIR"] = str(tmp_dir)
    env["CLANG_MODULE_CACHE_PATH"] = str(cache_dir)
    env["SWIFT_MODULECACHE_PATH"] = str(cache_dir)
    command = [
        swiftc,
        "-O",
        "-module-cache-path",
        str(cache_dir),
        "-framework",
        "AVFoundation",
        "-framework",
        "Foundation",
        str(source_path),
        "-o",
        str(tmp_output),
    ]
    if verbose:
        print("build_native_audio: " + " ".join(command))
    result = subprocess.run(
        command,
        check=False,
        cwd=str(build_path),
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        if tmp_output.exists():
            tmp_output.unlink()
        detail = (result.stderr or result.stdout or "").strip()
        if len(detail) > 1200:
            detail = detail[-1200:]
        raise RuntimeError(f"swiftc failed (exit {result.returncode}): {detail}")
    tmp_output.chmod(0o755)
    os.replace(tmp_output, output_path)
    return output_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build V06 native offline audio helper")
    parser.add_argument(
        "--build-dir",
        default=str(DEFAULT_BUILD_DIR),
        help="explicit SSD1 build/cache directory (default: spikes/voice/.build_v06)",
    )
    parser.add_argument("--source", default=str(_HERE / SOURCE_NAME))
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)
    try:
        output = build_native_helper(
            build_dir=args.build_dir, source=args.source, verbose=args.verbose
        )
    except Exception as exc:
        print(f"native_build_failed: {exc}", file=sys.stderr)
        return 1
    print(f"native_build_ok helper={output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
