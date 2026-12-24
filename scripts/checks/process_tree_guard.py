#!/usr/bin/env python3
"""W13 dev-only process-tree & zero-orphan guard (zero bytes in .app bundle).

Inspects only caller-registered root PIDs and their owned descendants without
enumerating all system processes or scraping command lines / environment vars.
Uses libproc BSD info on macOS (verifying pre/post start timestamps against PID
reuse) and /proc/<pid>/task/*/children on Linux.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Sequence

MAX_ROOTS = 32
MAX_PROCESSES = 192
MAX_DEPTH = 24
PROC_PIDTBSDINFO = 3


class _ProcBsdInfo(ctypes.Structure):
    _fields_ = [
        ("pbi_flags", ctypes.c_uint32),
        ("pbi_status", ctypes.c_uint32),
        ("pbi_xstatus", ctypes.c_uint32),
        ("pbi_pid", ctypes.c_uint32),
        ("pbi_ppid", ctypes.c_uint32),
        ("pbi_uid", ctypes.c_uint32),
        ("pbi_gid", ctypes.c_uint32),
        ("pbi_ruid", ctypes.c_uint32),
        ("pbi_rgid", ctypes.c_uint32),
        ("pbi_svuid", ctypes.c_uint32),
        ("pbi_svgid", ctypes.c_uint32),
        ("rfu_1", ctypes.c_uint32),
        ("_comm_pad", ctypes.c_char * 16),
        ("_name_pad", ctypes.c_char * 32),
        ("pbi_nfiles", ctypes.c_uint32),
        ("pbi_pgid", ctypes.c_uint32),
        ("pbi_pjobc", ctypes.c_uint32),
        ("e_tdev", ctypes.c_uint32),
        ("e_tpgid", ctypes.c_uint32),
        ("pbi_nice", ctypes.c_int32),
        ("pbi_start_tvsec", ctypes.c_uint64),
        ("pbi_start_tvusec", ctypes.c_uint64),
    ]


def _load_darwin_libproc() -> Any | None:
    if sys.platform != "darwin":
        return None
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    lib.proc_pidinfo.restype = ctypes.c_int
    lib.proc_listchildpids.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
    lib.proc_listchildpids.restype = ctypes.c_int
    return lib


_DARWIN_LIBPROC = _load_darwin_libproc()


def _darwin_node_info(pid: int) -> tuple[int, int, str] | None:
    assert _DARWIN_LIBPROC is not None
    info = _ProcBsdInfo()
    expected = ctypes.sizeof(info)
    got = _DARWIN_LIBPROC.proc_pidinfo(pid, PROC_PIDTBSDINFO, 0, ctypes.byref(info), expected)
    if got != expected or int(info.pbi_pid) != pid:
        return None
    if int(info.pbi_uid) != os.getuid():
        return None
    token = f"{int(info.pbi_start_tvsec)}:{int(info.pbi_start_tvusec)}"
    return int(info.pbi_pid), int(info.pbi_ppid), token


def _darwin_children(pid: int) -> list[int]:
    assert _DARWIN_LIBPROC is not None
    buf_type = ctypes.c_int * 256
    buf = buf_type()
    res = _DARWIN_LIBPROC.proc_listchildpids(pid, ctypes.byref(buf), ctypes.sizeof(buf))
    if res <= 0:
        return []
    count = min(256, res // ctypes.sizeof(ctypes.c_int) if res > 256 else res)
    return [int(buf[i]) for i in range(count) if int(buf[i]) > 0]


def _linux_node_info(pid: int) -> tuple[int, int, str] | None:
    proc_dir = Path(f"/proc/{pid}")
    try:
        st = proc_dir.lstat()
        if st.st_uid != os.getuid():
            return None
        stat_bytes = (proc_dir / "stat").read_bytes()
    except OSError:
        return None
    rparen = stat_bytes.rfind(b")")
    if rparen < 0:
        return None
    fields = stat_bytes[rparen + 2 :].decode("ascii", errors="replace").split()
    if len(fields) < 20:
        return None
    state = fields[0]
    if state == "Z":
        return None
    ppid = int(fields[1])
    start_ticks = fields[19]
    return pid, ppid, start_ticks


def _linux_children(pid: int) -> list[int]:
    children: set[int] = set()
    task_root = Path(f"/proc/{pid}/task")
    try:
        for entry in task_root.iterdir():
            raw = (entry / "children").read_text(encoding="ascii").strip()
            if raw:
                for token in raw.split():
                    val = int(token)
                    if val > 0:
                        children.add(val)
    except OSError:
        return []
    return sorted(children)


def probe_pid_identity(pid: int) -> tuple[int, int, str] | None:
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    if _DARWIN_LIBPROC is not None:
        return _darwin_node_info(pid)
    if sys.platform.startswith("linux"):
        return _linux_node_info(pid)
    try:
        os.kill(pid, 0)
        return (pid, 0, "posix")
    except ProcessLookupError:
        return None
    except PermissionError:
        return None


def _list_children(pid: int) -> list[int]:
    if _DARWIN_LIBPROC is not None:
        return _darwin_children(pid)
    if sys.platform.startswith("linux"):
        return _linux_children(pid)
    return []


def snapshot_process_tree(roots: Sequence[int]) -> dict[str, Any]:
    """Capture a redacted, start-token-verified descendant snapshot for owned roots."""
    unique_roots: list[int] = []
    for raw in roots:
        if isinstance(raw, bool) or not isinstance(raw, int) or raw <= 0:
            raise ValueError(f"Invalid root PID: {raw}")
        if raw not in unique_roots:
            unique_roots.append(raw)
    if len(unique_roots) > MAX_ROOTS:
        raise ValueError("Too many root PIDs")

    visited: set[int] = set()
    records: list[dict[str, Any]] = []
    queue: list[tuple[int, int | None, int]] = [(r, None, 0) for r in unique_roots]

    while queue and len(records) < MAX_PROCESSES:
        pid, expected_ppid, depth = queue.pop(0)
        if pid in visited or depth > MAX_DEPTH:
            continue
        before = probe_pid_identity(pid)
        if before is None:
            continue
        _, ppid, start_token = before
        if expected_ppid is not None and ppid != expected_ppid:
            continue
        kids = _list_children(pid)
        after = probe_pid_identity(pid)
        if after is None or after[2] != start_token:
            continue
        visited.add(pid)
        records.append(
            {
                "pid": pid,
                "ppid": ppid,
                "depth": depth,
                "start_token": start_token,
            }
        )
        for child in kids:
            if child not in visited:
                queue.append((child, pid, depth + 1))

    return {
        "schema": "u-aetheria.process-tree-snapshot-v1",
        "captured_monotonic_ms": int(time.monotonic_ns() // 1_000_000),
        "roots": unique_roots,
        "alive_count": len(records),
        "processes": records,
    }


class ProcessTreeWatch:
    """Tracks registered roots and all observed descendants to verify clean teardown."""

    def __init__(self, roots: Sequence[int] = ()) -> None:
        self._tracked: dict[int, str] = {}
        if roots:
            self.observe(roots)

    def observe(self, roots: Sequence[int]) -> dict[str, Any]:
        snap = snapshot_process_tree(roots)
        for proc in snap["processes"]:
            self._tracked[proc["pid"]] = proc["start_token"]
        return snap

    def surviving(self) -> list[dict[str, Any]]:
        alive: list[dict[str, Any]] = []
        for pid, expected_token in sorted(self._tracked.items()):
            current = probe_pid_identity(pid)
            if current is not None and current[2] == expected_token:
                alive.append({"pid": pid, "ppid": current[1], "start_token": current[2]})
        return alive

    def assert_all_reaped(self, *, timeout_s: float = 1.0) -> None:
        deadline = time.monotonic() + max(0.0, timeout_s)
        while True:
            rem = self.surviving()
            if not rem or time.monotonic() >= deadline:
                if rem:
                    pids = [item["pid"] for item in rem]
                    raise AssertionError(f"Unreaped tracked processes detected: {pids}")
                return
            time.sleep(0.02)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", nargs="+", type=int, help="Capture redacted descendant tree for root PIDs")
    parser.add_argument("--assert-gone", nargs="+", type=int, help="Verify all listed PIDs have exited")
    parser.add_argument("--timeout", type=float, default=1.0, help="Grace window in seconds for --assert-gone")
    args = parser.parse_args(argv)

    if not args.snapshot and not args.assert_gone:
        parser.error("Specify --snapshot or --assert-gone")

    if args.snapshot:
        print(json.dumps(snapshot_process_tree(args.snapshot), sort_keys=True))
    if args.assert_gone:
        deadline = time.monotonic() + max(0.0, args.timeout)
        while True:
            alive = [pid for pid in args.assert_gone if probe_pid_identity(pid) is not None]
            if not alive:
                break
            if time.monotonic() >= deadline:
                print(json.dumps({"ok": False, "surviving_pids": alive}, sort_keys=True))
                return 1
            time.sleep(0.02)
        print(json.dumps({"ok": True, "surviving_pids": []}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
