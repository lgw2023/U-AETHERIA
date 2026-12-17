#!/usr/bin/env python3
"""Host-only dual-store reconciliation acceptance and maintenance CLI.

Two runnable modes:

1. ``--output PATH`` (no --store/--history): runs a self-contained synthetic
   acceptance suite with real child processes for crash windows, active
   guards, concurrent repair attempts and interrupted repairs, plus preview,
   apply, idempotence, legacy v1/v2, quota, conflict, permission and
   Runtime/Manager/Core restart checks.  Writes JSON evidence to ``PATH``.

2. ``--store HOST --history COLD [--apply] [--request-id ID ...]``:
   host maintenance preview (default read-only) or explicit repair of an
   existing pair.  JSON goes to ``--output`` when supplied, otherwise stdout.

All synthetic fixtures are local and self-owned under a private 0700
directory removed on exit.  Reports never contain tool mappings, managed
request ids, fingerprints, bindings, permissions, tokens or result bodies.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

TOOL_ID = "reconcile.tool"
TOOL_ID_OTHER = "reconcile.other"
PERMISSION = "reconcile.run"
CORE_SCOPE = "reconcile-scope"
CORE_OP = "reconcile-op"
CORE_CALL = "call-1"
PAGE_SIZE = 1024
CRASH_EXIT = 77


def _path_identity(path: str) -> tuple[int, int] | None:
    try:
        info = os.stat(path)
    except OSError:
        return None
    return (int(info.st_dev), int(info.st_ino))


def _protected_output_paths(
    store_path: str, history_path: str
) -> list[str]:
    protected: list[str] = []
    for raw in (store_path, history_path):
        base = os.path.abspath(raw)
        for suffix in ("", "-wal", "-journal", "-shm", ".reliable.lock"):
            protected.append(base + suffix)
    return protected


def _validate_output_target(
    path: Path | str, protected_paths: list[str] | tuple[str, ...] = ()
) -> str:
    abs_path = os.path.abspath(str(path))
    if os.path.islink(abs_path):
        raise ValueError("output target must not be a symlink")
    if os.path.exists(abs_path) and not os.path.isfile(abs_path):
        raise ValueError("output target must be a file path")
    parent = os.path.dirname(abs_path) or "."
    ancestor = parent
    while (
        ancestor
        and not os.path.exists(ancestor)
        and os.path.dirname(ancestor) != ancestor
    ):
        ancestor = os.path.dirname(ancestor)
    if ancestor and not os.path.isdir(ancestor):
        raise ValueError(
            "output parent path is not a directory"
        )
    out_real = os.path.realpath(abs_path)
    out_identity = _path_identity(abs_path)
    for protected in protected_paths:
        protected_abs = os.path.abspath(protected)
        if protected_abs == abs_path:
            raise ValueError(
                "output target conflicts with an input store/sidecar"
            )
        if os.path.realpath(protected) == out_real:
            raise ValueError(
                "output target aliases an input store/sidecar"
            )
        if out_identity is not None:
            protected_identity = _path_identity(protected)
            if (
                protected_identity is not None
                and protected_identity == out_identity
            ):
                raise ValueError(
                    "output target is a hardlink to an input store/sidecar"
                )
    return abs_path


def _write_json(
    path: Path,
    data: Any,
    *,
    protected_paths: list[str] | tuple[str, ...] = (),
) -> None:
    abs_path = _validate_output_target(path, protected_paths)
    parent = os.path.dirname(abs_path) or "."
    os.makedirs(parent, exist_ok=True)
    payload = json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    fd = -1
    tmp_path: str | None = None
    try:
        fd, tmp_path = tempfile.mkstemp(
            prefix="." + os.path.basename(abs_path) + ".",
            suffix=".tmp",
            dir=parent,
        )
        tmp_real = os.path.realpath(tmp_path)
        tmp_identity = _path_identity(tmp_path)
        for protected in protected_paths:
            if (
                os.path.abspath(protected) == tmp_path
                or os.path.realpath(protected) == tmp_real
                or (
                    tmp_identity is not None
                    and _path_identity(protected) == tmp_identity
                )
            ):
                raise ValueError(
                    "temporary output path conflicts with an input store"
                )
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            fd = -1
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        # Re-check immediately before replace against symlink/alias swaps.
        _validate_output_target(abs_path, protected_paths)
        os.replace(tmp_path, abs_path)
        tmp_path = None
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(b"ready")
        handle.flush()
        os.fsync(handle.fileno())


def _wait_for(path: Path, timeout_s: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if path.exists():
            return True
        time.sleep(0.005)
    return path.exists()


def _fingerprint(value: int = 1) -> str:
    canonical = json.dumps(
        {"value": value},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _file_sha(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _append_side_effect(
    directory: Path, request_id: str, value: int
) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (request_id + ".effects")
    line = (
        json.dumps(
            {
                "request_id": request_id,
                "pid": os.getpid(),
                "value": value,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
    fd = os.open(
        str(path),
        os.O_WRONLY | os.O_CREAT | os.O_APPEND,
        0o600,
    )
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)


def _effect_count(directory: Path, request_id: str) -> int:
    path = directory / (request_id + ".effects")
    if not path.exists():
        return 0
    with path.open("rb") as handle:
        return sum(1 for _ in handle)


def _child(args: list[str]) -> int:
    import tools_runtime as tr

    mode = args[0]
    if mode == "crash_dual":
        (
            host_path,
            cold_path,
            request_id,
            effects_dir,
            result_file,
            crash_step,
        ) = args[1:7]
        host = tr.SqliteStore(
            host_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            busy_timeout_s=8.0,
        )
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=8.0,
        )

        def hook(step: str, rid: str) -> None:
            if step == crash_step:
                os._exit(CRASH_EXIT)

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            _append_side_effect(
                Path(effects_dir), request_id, 1
            )
            return {"value": 1}

        runtime = tr.ToolRuntime(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
            reliable_step_hook=hook,
        )
        runtime.register_plugin(
            tr.PluginSpec(
                "reconcile-crash-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Synthetic reconcile tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=3.0,
                    ),
                ),
            )
        )
        runtime.start_plugin("reconcile-crash-plugin")
        receipt = runtime.invoke(
            tr.ToolRequest(
                request_id, TOOL_ID, {"value": 1}
            ),
            tr.Authorization.of(PERMISSION),
        )
        _write_json(
            Path(result_file),
            {
                "crash_not_triggered": True,
                "status": receipt.status,
                "code": receipt.code,
            },
        )
        cold.close()
        return 9

    if mode == "hold_claim":
        (
            cold_path,
            max_pages,
            request_id,
            ready_file,
            release_file,
            timeout_s,
        ) = args[1:7]
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=int(max_pages),
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=8.0,
        )
        claim = cold.claim_reliable(
            request_id=request_id,
            tool_id=TOOL_ID,
            fingerprint=_fingerprint(),
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        if claim.kind != "claimed":
            cold.close()
            return 8
        _touch(Path(ready_file))
        if not _wait_for(Path(release_file), float(timeout_s)):
            cold.close()
            return 4
        # Exit without finishing: the guard is released by process exit and
        # the durable row remains claimed.
        cold.close()
        return 0

    if mode == "reconcile_apply":
        (
            host_path,
            cold_path,
            request_id,
            result_file,
            barrier_file,
        ) = args[1:6]
        host = tr.SqliteStore(
            host_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            busy_timeout_s=8.0,
        )
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            reliable_history=True,
            busy_timeout_s=8.0,
        )
        _touch(Path(str(result_file) + ".ready"))
        if barrier_file and not _wait_for(
            Path(barrier_file), 8.0
        ):
            cold.close()
            return 4
        report = tr.reconcile_dual_stores(
            host,
            cold,
            apply=True,
            request_ids=[request_id],
        )
        cold.close()
        _write_json(Path(result_file), report)
        return 0

    if mode == "repair_crash":
        (
            host_path,
            cold_path,
            request_id,
            result_file,
            crash_mode,
        ) = args[1:6]
        host = tr.SqliteStore(
            host_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            busy_timeout_s=8.0,
        )
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            reliable_history=True,
            busy_timeout_s=8.0,
        )
        import tools_runtime.reconcile as reconcile_module

        if crash_mode == "before_update":
            def crash_update(*args: Any, **kwargs: Any) -> bool:
                os._exit(CRASH_EXIT)

            tr.SqliteHistoryStore._update_claimed_row_locked = (  # type: ignore[assignment]
                crash_update
            )
        elif crash_mode == "after_update":
            original_repair = (
                reconcile_module._apply_host_terminal_claim_locked
            )

            def crash_after(
                *args: Any, **kwargs: Any
            ) -> str:
                result = original_repair(
                    *args, **kwargs
                )
                os._exit(CRASH_EXIT)
                return result

            reconcile_module._apply_host_terminal_claim_locked = (  # type: ignore[assignment]
                crash_after
            )
        else:
            cold.close()
            return 2
        report = tr.reconcile_dual_stores(
            host,
            cold,
            apply=True,
            request_ids=[request_id],
        )
        cold.close()
        _write_json(
            Path(result_file),
            {"crash_not_triggered": True, "report": report},
        )
        return 9

    if mode == "inspect":
        (
            host_path,
            cold_path,
            request_id,
            effects_dir,
            result_file,
            socket_path,
        ) = args[1:7]
        host = tr.SqliteStore(
            host_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            busy_timeout_s=8.0,
        )
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            reliable_history=True,
            busy_timeout_s=8.0,
        )

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            _append_side_effect(
                Path(effects_dir),
                request_id,
                int(arguments["value"]),
            )
            return {"value": arguments["value"]}

        runtime = tr.ToolRuntime(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        runtime.register_plugin(
            tr.PluginSpec(
                "reconcile-inspect-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Synthetic inspect tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=2.0,
                    ),
                ),
            )
        )
        runtime.start_plugin("reconcile-inspect-plugin")
        auth = tr.Authorization.of(PERMISSION)
        queried = runtime.query_receipt(
            request_id, TOOL_ID, auth
        )
        replay = runtime.invoke(
            tr.ToolRequest(
                request_id, TOOL_ID, {"value": 1}
            ),
            auth,
        )
        conflict = runtime.invoke(
            tr.ToolRequest(
                request_id, TOOL_ID, {"value": 2}
            ),
            auth,
        )
        manager = tr.AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=4,
            max_tracked_tasks=8,
            history_store=cold,
            history_keep_terminal=0,
        )
        manager_view = manager.query_task(
            request_id, TOOL_ID, auth
        )
        service = tr.LocalCoreService(
            socket_path,
            runtime,
            manager,
            tr.CoreHostBinding(CORE_SCOPE, auth),
            max_connections=4,
            route_cache_limit=16,
        )
        service.start()
        core = tr.SyntheticCore(
            socket_path, request_timeout_s=3.0
        )
        try:
            core_raw = core.query_task(
                CORE_OP, CORE_CALL
            )
        finally:
            core.close()
            service.stop(timeout_s=1.0)
            manager.shutdown(timeout_s=1.0)
        core_result = (
            core_raw.get("result", {})
            if isinstance(core_raw, dict)
            else {}
        )
        host_row = host.lookup_invocation(request_id)
        cold_row = cold.lookup_record(request_id)
        cold.close()
        _write_json(
            Path(result_file),
            {
                "runtime_query": {
                    "state": queried.state,
                    "status": queried.status,
                    "code": queried.code,
                    "result_available": queried.result_available,
                },
                "runtime_replay": {
                    "status": replay.status,
                    "code": replay.code,
                    "result_present": replay.result is not None,
                },
                "runtime_conflict": {
                    "status": conflict.status,
                    "code": conflict.code,
                },
                "manager_query": {
                    "state": manager_view.state,
                    "status": manager_view.status,
                    "code": manager_view.code,
                    "cold_history": manager_view.cold_history,
                    "result_available": manager_view.result_available,
                    "receipt_present": manager_view.receipt is not None,
                },
                "core_query": {
                    "ok": bool(core_raw.get("ok")),
                    "state": core_result.get("state"),
                    "status": core_result.get("status"),
                    "code": core_result.get("code"),
                    "evidence": core_result.get("evidence"),
                    "receipt_present": core_result.get("receipt") is not None,
                    "result_available": core_result.get(
                        "result_available"
                    ),
                },
                "host_row": (
                    {
                        "phase": host_row.phase,
                        "outcome_code": host_row.outcome_code,
                        "ownership": host_row.ownership,
                    }
                    if host_row is not None
                    else None
                ),
                "cold_row": (
                    {
                        "receipt_status": cold_row.receipt_status,
                        "receipt_code": cold_row.receipt_code,
                        "ownership": cold_row.ownership,
                        "result_not_stored": cold_row.receipt_status
                        == "terminal_summary",
                    }
                    if cold_row is not None
                    else None
                ),
            },
        )
        return 0
    return 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Host-only conservative dual-store reconciliation preview/repair "
            "CLI and synthetic acceptance runner."
        )
    )
    parser.add_argument(
        "--output",
        help=(
            "JSON output path. Required for the synthetic acceptance mode; "
            "optional in --store/--history maintenance mode (stdout default)."
        ),
    )
    parser.add_argument("--store", help="Host SQLite store path.")
    parser.add_argument(
        "--history", help="Cold history SQLite store path."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Explicitly apply safe repairs (default is read-only preview).",
    )
    parser.add_argument(
        "--request-id",
        action="append",
        default=None,
        help="Explicit bounded request id to inspect/repair (repeatable).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=256,
        help="Bounded scan/explicit id limit (default: 256).",
    )
    parser.add_argument(
        "--offset",
        type=int,
        default=0,
        help="Initial merged skip offset; streams bounded memory, no 4096 cap (default: 0).",
    )
    parser.add_argument(
        "--after",
        help="Desensitized rc1:<host>:<history>:<merged> next cursor or legacy id.",
    )
    parser.add_argument(
        "--child-timeout",
        type=float,
        default=12.0,
        help="Per-child timeout in seconds (default: 12).",
    )
    return parser


def _maintenance_error_report(
    args: argparse.Namespace, code: str, reason: str
) -> dict[str, Any]:
    return {
        "tool": "dual_store_reconcile",
        "schema_version": 1,
        "status": "blocked",
        "mode": "apply" if args.apply else "preview",
        "apply_requested": bool(args.apply),
        "read_only": not args.apply,
        "applied": False,
        "authority": "host_sqlite_terminal",
        "pairing": "host_supplied_same_domain_required",
        "error_code": code,
        "errors": [{"code": code, "reason": reason}],
        "scan": {
            "limit": args.limit,
            "offset": (
                args.offset
                if args.request_id is None and args.after is None
                else None
            ),
            "scanned": 0,
            "truncated": False,
            "next_offset": None,
            "next_cursor": None,
            "scope": (
                "request_ids" if args.request_id else "scan"
            ),
        },
        "counts": {
            "consistent": 0,
            "repairable": 0,
            "repaired": 0,
            "skipped_total": 0,
            "skipped": {},
        },
        "entries": [],
    }


def _run_maintenance(args: argparse.Namespace) -> int:
    import tools_runtime as tr

    store_path = os.path.abspath(args.store)
    history_path = os.path.abspath(args.history)
    protected = _protected_output_paths(
        store_path, history_path
    )
    output_path: Path | None = None
    if args.output:
        output_path = Path(args.output).expanduser()
        if not output_path.is_absolute():
            output_path = (
                Path.cwd() / output_path
            ).resolve()
        try:
            _validate_output_target(output_path, protected)
        except ValueError:
            report = _maintenance_error_report(
                args, "INVALID_ARGUMENT", "unsafe_output_target"
            )
            print(
                json.dumps(
                    report,
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
            )
            return 2

    report: dict[str, Any] | None = None
    exit_code = 1
    if not os.path.isfile(store_path) or not os.path.isfile(
        history_path
    ):
        report = _maintenance_error_report(
            args, "STORAGE_UNAVAILABLE", "store_missing"
        )
    else:
        try:
            host_info = os.stat(store_path)
            history_info = os.stat(history_path)
        except OSError:
            host_info = history_info = None
        if (
            os.path.realpath(store_path)
            == os.path.realpath(history_path)
            or (
                host_info is not None
                and history_info is not None
                and host_info.st_dev == history_info.st_dev
                and host_info.st_ino == history_info.st_ino
            )
        ):
            report = _maintenance_error_report(
                args, "INVALID_ARGUMENT", "same_store_file"
            )
        elif not stat.S_ISREG(host_info.st_mode) or not stat.S_ISREG(
            history_info.st_mode
        ):
            report = _maintenance_error_report(
                args, "STORAGE_UNAVAILABLE", "store_not_regular"
            )
        elif host_info.st_size == 0 or history_info.st_size == 0:
            report = _maintenance_error_report(
                args, "STORE_UNTRUSTED", "zero_byte_store"
            )
        else:
            cold: Any = None
            try:
                # Validate host format via the no-side-effect read-only
                # handle first, even for --apply, so unsupported/corrupt
                # WAL-format files cannot create sidecars before blocking.
                host = tr.SqliteStore.open_existing_readonly(
                    store_path
                )
                host._reconcile_validate_existing()
                if args.apply:
                    host = tr.SqliteStore(store_path)
                cold = tr.SqliteHistoryStore.open_existing(
                    history_path,
                    writable=bool(args.apply),
                    busy_timeout_s=5.0,
                )
                report = tr.reconcile_dual_stores(
                    host,
                    cold,
                    apply=bool(args.apply),
                    request_ids=args.request_id,
                    limit=args.limit,
                    offset=args.offset,
                    after=args.after,
                )
                exit_code = (
                    0 if report.get("status") == "ok" else 1
                )
            except tr.StoreError as exc:
                report = _maintenance_error_report(
                    args,
                    exc.code,
                    "unsafe_or_unsupported_store",
                )
            except (ValueError, TypeError):
                report = _maintenance_error_report(
                    args, "INVALID_ARGUMENT", "invalid_argument"
                )
                exit_code = 2
            except Exception:
                report = _maintenance_error_report(
                    args, "STORAGE_UNAVAILABLE", "storage_error"
                )
            finally:
                if cold is not None:
                    try:
                        cold.close()
                    except Exception:
                        pass
    assert report is not None
    text = json.dumps(
        report,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    if output_path is not None:
        try:
            _write_json(
                output_path,
                report,
                protected_paths=protected,
            )
        except (OSError, ValueError):
            # Never fall back to writing an unsafe target; stdout is safe.
            print(text)
            return 2
    else:
        print(text)
    return exit_code

def main(argv: list[str] | None = None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if raw_args and raw_args[0] == "--_child":
        try:
            return _child(raw_args[1:])
        except BaseException as exc:
            print(
                json.dumps(
                    {
                        "child_error": type(exc).__name__,
                        "message": str(exc),
                    }
                ),
                file=sys.stderr,
            )
            return 9
    parser = _build_parser()
    try:
        args = parser.parse_args(raw_args)
    except SystemExit as exc:
        return int(exc.code or 2)
    if args.store or args.history:
        if not args.store or not args.history:
            print(
                "--store and --history must be provided together",
                file=sys.stderr,
            )
            return 2
        if args.request_id is not None and not args.request_id:
            return 2
        return _run_maintenance(args)
    if not args.output:
        print(
            "acceptance mode requires --output",
            file=sys.stderr,
        )
        return 2
    return _run_acceptance(args)


def _run_acceptance(args: argparse.Namespace) -> int:
    import tools_runtime as tr
    from tools_runtime.history_store import (
        _CLAIM_MESSAGE,
        _CONFLICT_MESSAGE,
        _LEGACY_CLAIM_MESSAGE,
        _RECLAIMED_SUMMARY_MESSAGE,
        _sqlite_record_payload_size,
        _UNKNOWN_MESSAGE,
    )
    from tools_runtime.store import _TABLE_DDL_V1

    output_path = Path(args.output).expanduser()
    if not output_path.is_absolute():
        output_path = (Path.cwd() / output_path).resolve()
    run_root = Path(
        tempfile.mkdtemp(prefix=".rc", dir=str(ROOT_DIR))
    )
    os.chmod(run_root, 0o700)
    if str(output_path).startswith(
        str(run_root.resolve()) + os.sep
    ):
        shutil.rmtree(run_root, ignore_errors=True)
        print(
            "--output must not be inside the acceptance run directory",
            file=sys.stderr,
        )
        return 2
    started_at = time.time()
    checks: list[dict[str, Any]] = []
    failed_checks: list[str] = []
    children: list[dict[str, Any]] = []
    cleanup_errors: list[str] = []
    lingering: list[int] = []
    phases: dict[str, Any] = {}
    active_procs: list[subprocess.Popen[Any]] = []
    stores_to_close: list[Any] = []

    def check(condition: bool, name: str, detail: Any = None) -> bool:
        ok = bool(condition)
        checks.append(
            {"name": name, "ok": ok, "detail": detail}
        )
        if not ok:
            failed_checks.append(name)
        return ok

    script = Path(__file__).resolve()
    env = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
    }

    def spawn(
        child_args: list[str],
        name: str,
        *,
        expect_exit: int | None = 0,
        timeout: float | None = None,
    ) -> tuple[int, dict[str, Any] | None, str, str]:
        timeout_s = (
            args.child_timeout if timeout is None else timeout
        )
        proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(script),
                "--_child",
                *child_args,
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        active_procs.append(proc)
        try:
            out, err = proc.communicate(timeout=timeout_s)
            rc = int(proc.returncode)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
            rc = -9
        try:
            active_procs.remove(proc)
        except ValueError:
            pass
        children.append(
            {
                "name": name,
                "pid": int(proc.pid),
                "exit_code": rc,
            }
        )
        if expect_exit is not None:
            check(
                rc == expect_exit,
                f"child.{name}.exit_code",
                {"exit_code": rc, "stderr_tail": (err or "")[-160:]},
            )
        return rc, out, err, ""

    def make_pair(
        name: str,
        *,
        cold_pages: int = 128,
        host_timeout: float = 5.0,
        cold_timeout: float = 5.0,
    ) -> tuple[Any, Any]:
        host_path = str(run_root / f"{name}-h.sqlite3")
        cold_path = str(run_root / f"{name}-c.sqlite3")
        host = tr.SqliteStore(
            host_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            busy_timeout_s=host_timeout,
        )
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=cold_pages,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=cold_timeout,
        )
        stores_to_close.append(cold)
        binding = tr.pair_runtime_domains(
            host, cold, allow_legacy=True
        )
        if binding.get("status") != "ok":
            raise AssertionError(
                f"pair binding failed: {binding!r}"
            )
        return host, cold

    def host_terminal(
        host: Any,
        rid: str,
        *,
        tool_id: str = TOOL_ID,
        fingerprint: str | None = None,
        ownership: str = "unmanaged",
        outcome: str = "OK",
    ) -> None:
        fp = fingerprint or _fingerprint()
        claimed = host.claim(
            rid, tool_id, fp, ownership=ownership
        )
        if claimed.kind != "claimed":
            raise AssertionError(f"host claim failed: {claimed}")
        host.finish_terminal(
            rid,
            tool_id,
            fp,
            outcome,
            ownership=ownership,
        )

    def cold_claim(
        cold: Any,
        rid: str,
        *,
        tool_id: str = TOOL_ID,
        fingerprint: str | None = None,
        ownership: str = "unmanaged",
        source: str = "runtime",
        permissions: frozenset[str] | None = None,
        manager_binding: bytes | None = None,
        grant_binding: bytes | None = None,
    ) -> bytes:
        fp = fingerprint or _fingerprint()
        if source == "runtime":
            permissions = None
        elif permissions is None:
            permissions = frozenset({PERMISSION})
        result = cold.claim_reliable(
            request_id=rid,
            tool_id=tool_id,
            fingerprint=fp,
            ownership=ownership,
            manager_binding=manager_binding,
            grant_binding=grant_binding,
            required_permissions=permissions,
            source=source,
        )
        if result.kind != "claimed" or result.claim_token is None:
            raise AssertionError(f"cold claim failed: {result}")
        return result.claim_token

    def raw_rows(path: str | Path, table: str) -> list[tuple[Any, ...]]:
        conn = sqlite3.connect(str(path))
        try:
            return [
                tuple(row)
                for row in conn.execute(
                    f"SELECT * FROM {table} ORDER BY request_id"
                ).fetchall()
            ]
        finally:
            conn.close()

    current_phase = "setup"
    try:
        # --------------------------------------------------------------
        # Phase 1: real child crash after host terminal before cold
        # finish -> read-only preview -> explicit repair -> restart
        # Runtime/Manager/Core checks.
        # --------------------------------------------------------------
        current_phase = "crash_window_preview_apply_restart"
        rid = tr.derive_core_request_id(
            CORE_SCOPE, CORE_OP, CORE_CALL
        )
        host_path = str(run_root / "p1-h.sqlite3")
        cold_path = str(run_root / "p1-c.sqlite3")
        effects = run_root / "p1-effects"
        crash_result = run_root / "p1-crash.json"
        crash_rc, _, _, _ = spawn(
            [
                "crash_dual",
                host_path,
                cold_path,
                rid,
                str(effects),
                str(crash_result),
                "after_sqlite_terminal_before_cold_finish",
            ],
            "crash-window",
            expect_exit=CRASH_EXIT,
        )
        host = tr.SqliteStore(
            host_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        cold = tr.SqliteHistoryStore(
            cold_path,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        stores_to_close.append(cold)
        host_row = host._lookup_consistency_for_host(rid)
        cold_status = cold.lookup_reliable_status(rid)
        check(
            host_row is not None
            and host_row.phase == "terminal"
            and host_row.outcome_code == "OK"
            and cold_status == "claimed"
            and _effect_count(effects, rid) == 1,
            "crash_window.expected_host_terminal_cold_claimed",
            {
                "host_phase": (
                    host_row.phase if host_row is not None else None
                ),
                "cold_status": cold_status,
                "effects": _effect_count(effects, rid),
            },
        )
        host_before = raw_rows(host_path, "tool_requests")
        cold_before = raw_rows(cold_path, "cold_history")
        host_sha = _file_sha(host_path)
        cold_sha = _file_sha(cold_path)
        preview = tr.reconcile_dual_stores(host, cold)
        check(
            preview["status"] == "ok"
            and preview["read_only"] is True
            and preview["applied"] is False
            and preview["counts"]["repairable"] == 1
            and preview["counts"]["repaired"] == 0
            and preview["entries"][0]["action"] == "would_repair"
            and _file_sha(host_path) == host_sha
            and _file_sha(cold_path) == cold_sha
            and raw_rows(host_path, "tool_requests") == host_before
            and raw_rows(cold_path, "cold_history") == cold_before,
            "crash_window.preview_read_only_repairable",
            {
                "counts": preview["counts"],
                "status": preview["status"],
            },
        )
        applied = tr.reconcile_dual_stores(
            host, cold, apply=True
        )
        second = tr.reconcile_dual_stores(
            host, cold, apply=True
        )
        check(
            applied["status"] == "ok"
            and applied["read_only"] is False
            and applied["applied"] is True
            and applied["counts"]["repaired"] == 1
            and applied["entries"][0]["action"] == "repaired"
            and cold.lookup_reliable_status(rid)
            == "terminal_summary"
            and raw_rows(host_path, "tool_requests") == host_before
            and second["status"] == "ok"
            and second["counts"]["consistent"] == 1
            and second["counts"]["repaired"] == 0
            and second["counts"]["repairable"] == 0,
            "crash_window.apply_idempotent_and_host_unchanged",
            {
                "apply": applied["counts"],
                "second": second["counts"],
            },
        )
        cold_row = cold.lookup_record(rid)
        check(
            cold_row is not None
            and cold_row.receipt_status == "terminal_summary"
            and cold_row.receipt_code == "OK"
            and cold_row.receipt_message
            == _RECLAIMED_SUMMARY_MESSAGE,
            "crash_window.cold_terminal_summary",
        )
        # Reuse the same effects directory so an accidental inspect-side
        # handler execution would increment the independently observed count.
        inspect_result = run_root / "p1-inspect.json"
        inspect_rc, _, _, _ = spawn(
            [
                "inspect",
                host_path,
                cold_path,
                rid,
                str(effects),
                str(inspect_result),
                str(run_root / "s1"),
            ],
            "inspect-after-repair",
            expect_exit=0,
        )
        inspect_data: dict[str, Any] = {}
        if inspect_result.exists():
            inspect_data = json.loads(
                inspect_result.read_text(encoding="utf-8")
            )
        runtime_query = inspect_data.get("runtime_query", {})
        runtime_replay = inspect_data.get("runtime_replay", {})
        runtime_conflict = inspect_data.get(
            "runtime_conflict", {}
        )
        manager_query = inspect_data.get("manager_query", {})
        core_query = inspect_data.get("core_query", {})
        check(
            runtime_query.get("state") == "terminal"
            and runtime_query.get("status") == "ok"
            and runtime_query.get("code") == "OK"
            and runtime_replay.get("status")
            == "terminal_summary"
            and runtime_replay.get("code") == "OK"
            and runtime_replay.get("result_present") is False
            and runtime_conflict.get("code") == "REQUEST_CONFLICT"
            and manager_query.get("state") == "terminal"
            and manager_query.get("code") == "OK"
            and manager_query.get("cold_history") is True
            and manager_query.get("result_available") is False
            and core_query.get("ok") is True
            and core_query.get("state") == "terminal"
            and core_query.get("code") == "OK"
            and core_query.get("evidence") == "persistent"
            and core_query.get("receipt_present") is False
            and core_query.get("result_available") is False
            and inspect_data.get("host_row", {}).get("outcome_code")
            == "OK"
            and inspect_data.get("cold_row", {}).get(
                "receipt_status"
            )
            == "terminal_summary"
            and _effect_count(effects, rid) == 1,
            "crash_window.restart_runtime_manager_core_semantics",
            {
                "runtime_query": runtime_query,
                "runtime_replay": runtime_replay,
                "runtime_conflict": runtime_conflict,
                "manager_query": manager_query,
                "core_query": core_query,
                "effects": _effect_count(effects, rid),
            },
        )
        crash_summary = {
            "crash_exit_code": crash_rc,
            "preview_counts": preview["counts"],
            "apply_counts": applied["counts"],
            "second_counts": second["counts"],
            "inspect": inspect_data,
            "effect_count": _effect_count(effects, rid),
        }
        crash_child_exit_codes = [
            child["exit_code"]
            for child in children
            if child.get("name") == "crash-window"
        ]
        inspect_child_exit_codes = [
            child["exit_code"]
            for child in children
            if child.get("name") == "inspect-after-repair"
        ]
        check(
            crash_summary["crash_exit_code"] == CRASH_EXIT
            and crash_rc == CRASH_EXIT
            and crash_child_exit_codes == [CRASH_EXIT]
            and crash_summary["crash_exit_code"]
            == crash_child_exit_codes[0]
            and inspect_rc == 0
            and inspect_child_exit_codes == [0],
            "crash_window.crash_exit_code_matches_child",
            {
                "summary_exit_code": crash_summary[
                    "crash_exit_code"
                ],
                "child_exit_codes": crash_child_exit_codes,
                "inspect_exit_code": inspect_rc,
                "inspect_child_exit_codes": (
                    inspect_child_exit_codes
                ),
            },
        )
        phases["crash_window_preview_apply_restart"] = crash_summary

        # --------------------------------------------------------------
        # Phase 2: cold-only crash window (host row missing) must never be
        # guessed, repaired or replayed.
        # --------------------------------------------------------------
        current_phase = "cold_only_no_guess"
        cold_only_rid = "cold-only-unsafe"
        co_host = str(run_root / "p2-h.sqlite3")
        co_cold = str(run_root / "p2-c.sqlite3")
        co_effects = run_root / "p2-effects"
        co_crash_result = run_root / "p2-crash.json"
        _co_crash_rc, _, _, _ = spawn(
            [
                "crash_dual",
                co_host,
                co_cold,
                cold_only_rid,
                str(co_effects),
                str(co_crash_result),
                "after_cold_claim_before_sqlite_claim",
            ],
            "crash-cold-only",
            expect_exit=CRASH_EXIT,
        )
        co_host_store = tr.SqliteStore(
            co_host,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        co_cold_store = tr.SqliteHistoryStore(
            co_cold,
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        stores_to_close.append(co_cold_store)
        co_preview = tr.reconcile_dual_stores(
            co_host_store, co_cold_store
        )
        co_apply = tr.reconcile_dual_stores(
            co_host_store, co_cold_store, apply=True
        )
        check(
            co_host_store.lookup_invocation(cold_only_rid) is None
            and co_cold_store.lookup_reliable_status(cold_only_rid)
            == "claimed"
            and _effect_count(co_effects, cold_only_rid) == 0
            and co_preview["status"] == "ok"
            and co_preview["counts"]["repairable"] == 0
            and co_preview["counts"]["skipped"].get(
                "host_missing:unmanaged", 0
            )
            == 1
            and co_apply["counts"]["repaired"] == 0
            and co_cold_store.lookup_reliable_status(cold_only_rid)
            == "claimed",
            "cold_only.no_guess_no_repair_zero_effect",
            {
                "preview": co_preview["counts"],
                "apply": co_apply["counts"],
                "effects": _effect_count(co_effects, cold_only_rid),
            },
        )
        phases["cold_only_no_guess"] = {
            "preview_counts": co_preview["counts"],
            "apply_counts": co_apply["counts"],
            "effects": _effect_count(co_effects, cold_only_rid),
        }

        # --------------------------------------------------------------
        # Phase 3: active guard refusal, host/cold busy, concurrent apply.
        # --------------------------------------------------------------
        current_phase = "active_busy_concurrent"
        active_rid = "active-guard-row"
        ah, ac = make_pair("p3-active")
        host_terminal(ah, active_rid, fingerprint=_fingerprint())
        hold_ready = run_root / "p3-ready"
        hold_release = run_root / "p3-release"
        hold_proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(script),
                "--_child",
                "hold_claim",
                ac.path,
                "128",
                active_rid,
                str(hold_ready),
                str(hold_release),
                str(args.child_timeout),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        active_procs.append(hold_proc)
        check(
            _wait_for(hold_ready, args.child_timeout),
            "active.child_ready",
        )
        active_preview = tr.reconcile_dual_stores(
            ah, ac, request_ids=[active_rid]
        )
        active_apply = tr.reconcile_dual_stores(
            ah, ac, apply=True, request_ids=[active_rid]
        )
        check(
            active_preview["entries"][0]["category"]
            == "active_execution"
            and active_preview["counts"]["repairable"] == 0
            and active_apply["counts"]["repaired"] == 0
            and ac.lookup_reliable_status(active_rid) == "claimed",
            "active.preview_apply_refused",
            {
                "preview": active_preview["counts"],
                "apply": active_apply["counts"],
            },
        )
        _touch(hold_release)
        out, err = hold_proc.communicate(timeout=args.child_timeout)
        try:
            active_procs.remove(hold_proc)
        except ValueError:
            pass
        children.append(
            {
                "name": "hold-claim",
                "pid": int(hold_proc.pid),
                "exit_code": int(hold_proc.returncode),
            }
        )
        check(
            hold_proc.returncode == 0,
            "active.child_exit_code",
            {"exit_code": hold_proc.returncode},
        )
        after_release = tr.reconcile_dual_stores(
            ah, ac, apply=True, request_ids=[active_rid]
        )
        check(
            after_release["counts"]["repaired"] == 1
            and ac.lookup_reliable_status(active_rid)
            == "terminal_summary",
            "active.release_then_repair",
            {"apply": after_release["counts"]},
        )

        # Host busy.
        busy_host, busy_cold = make_pair(
            "p3-busy-host",
            host_timeout=0.05,
            cold_timeout=0.05,
        )
        busy_rid = "busy-host-row"
        host_terminal(
            busy_host, busy_rid, fingerprint=_fingerprint()
        )
        token = cold_claim(
            busy_cold,
            busy_rid,
            fingerprint=_fingerprint(),
        )
        busy_cold.release_claim_guard(busy_rid, token)
        external = sqlite3.connect(busy_host.path)
        try:
            external.execute("BEGIN IMMEDIATE")
            busy_result = tr.reconcile_dual_stores(
                busy_host,
                busy_cold,
                apply=True,
                request_ids=[busy_rid],
            )
        finally:
            external.execute("ROLLBACK")
            external.close()
        check(
            busy_result["status"] == "busy"
            and busy_result["counts"]["repaired"] == 0
            and busy_cold.lookup_reliable_status(busy_rid)
            == "claimed",
            "busy.host_refused_no_repair",
            {
                "status": busy_result["status"],
                "counts": busy_result["counts"],
            },
        )
        busy_retry = tr.reconcile_dual_stores(
            busy_host,
            busy_cold,
            apply=True,
            request_ids=[busy_rid],
        )
        check(
            busy_retry["counts"]["repaired"] == 1,
            "busy.host_retry_repairs",
        )

        # Cold history busy.
        cbusy_host, cbusy_cold = make_pair(
            "p3-busy-cold",
            host_timeout=0.05,
            cold_timeout=0.05,
        )
        cbusy_rid = "busy-cold-row"
        host_terminal(
            cbusy_host, cbusy_rid, fingerprint=_fingerprint()
        )
        token = cold_claim(
            cbusy_cold,
            cbusy_rid,
            fingerprint=_fingerprint(),
        )
        cbusy_cold.release_claim_guard(cbusy_rid, token)
        external = sqlite3.connect(cbusy_cold.path)
        try:
            external.execute("BEGIN IMMEDIATE")
            cbusy_result = tr.reconcile_dual_stores(
                cbusy_host,
                cbusy_cold,
                apply=True,
                request_ids=[cbusy_rid],
            )
        finally:
            external.execute("ROLLBACK")
            external.close()
        check(
            cbusy_result["status"] == "busy"
            and cbusy_result["counts"]["repaired"] == 0
            and cbusy_cold.lookup_reliable_status(cbusy_rid)
            == "claimed",
            "busy.cold_refused_no_repair",
            {"status": cbusy_result["status"]},
        )
        cbusy_retry = tr.reconcile_dual_stores(
            cbusy_host,
            cbusy_cold,
            apply=True,
            request_ids=[cbusy_rid],
        )
        check(
            cbusy_retry["counts"]["repaired"] == 1,
            "busy.cold_retry_repairs",
        )

        # Concurrent appliers on one repairable pair.
        conc_rid = "concurrent-repair-row"
        conc_host, conc_cold = make_pair("p3-conc")
        host_terminal(conc_host, conc_rid, fingerprint=_fingerprint())
        token = cold_claim(
            conc_cold, conc_rid, fingerprint=_fingerprint()
        )
        conc_cold.release_claim_guard(conc_rid, token)
        barrier = run_root / "p3-barrier"
        conc_results = [
            run_root / "p3-conc-0.json",
            run_root / "p3-conc-1.json",
        ]
        conc_procs = []
        for index, result_file in enumerate(conc_results):
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(script),
                    "--_child",
                    "reconcile_apply",
                    conc_host.path,
                    conc_cold.path,
                    conc_rid,
                    str(result_file),
                    str(barrier),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            active_procs.append(proc)
            conc_procs.append(proc)
        deadline = time.monotonic() + args.child_timeout
        while time.monotonic() < deadline:
            if all(
                Path(str(r) + ".ready").exists()
                or p.poll() is not None
                for r, p in zip(conc_results, conc_procs)
            ):
                break
            time.sleep(0.01)
        _touch(barrier)
        conc_data: list[dict[str, Any]] = []
        for index, (proc, result_file) in enumerate(
            zip(conc_procs, conc_results)
        ):
            out, err = proc.communicate(
                timeout=args.child_timeout
            )
            try:
                active_procs.remove(proc)
            except ValueError:
                pass
            children.append(
                {
                    "name": f"concurrent-apply-{index}",
                    "pid": int(proc.pid),
                    "exit_code": int(proc.returncode),
                }
            )
            check(
                proc.returncode == 0,
                f"concurrent.child_{index}_exit",
                {
                    "exit_code": proc.returncode,
                    "stderr_tail": (err or "")[-160:],
                },
            )
            if result_file.exists():
                conc_data.append(
                    json.loads(
                        result_file.read_text(encoding="utf-8")
                    )
                )
        check(
            len(conc_data) == 2
            and sum(
                item["counts"]["repaired"] for item in conc_data
            )
            == 1
            and sum(
                item["counts"]["consistent"] for item in conc_data
            )
            <= 1
            and conc_cold.lookup_reliable_status(conc_rid)
            == "terminal_summary",
            "concurrent.exactly_one_repair",
            {
                "counts": [item["counts"] for item in conc_data],
            },
        )
        phases["active_busy_concurrent"] = {
            "active_preview": active_preview["counts"],
            "active_apply": active_apply["counts"],
            "after_release": after_release["counts"],
            "host_busy_status": busy_result["status"],
            "host_busy_retry": busy_retry["counts"],
            "cold_busy_status": cbusy_result["status"],
            "cold_busy_retry": cbusy_retry["counts"],
            "concurrent_counts": [item["counts"] for item in conc_data],
        }

        # --------------------------------------------------------------
        # Phase 4: real child interrupted during repair (before update and
        # after cold commit before host transaction unwind).
        # --------------------------------------------------------------
        current_phase = "repair_crash_recovery"
        before_rid = "repair-crash-before"
        bh_host, bh_cold = make_pair("p4-before")
        host_terminal(bh_host, before_rid, fingerprint=_fingerprint())
        token = cold_claim(
            bh_cold, before_rid, fingerprint=_fingerprint()
        )
        bh_cold.release_claim_guard(before_rid, token)
        _before_crash_rc, _, _, _ = spawn(
            [
                "repair_crash",
                bh_host.path,
                bh_cold.path,
                before_rid,
                str(run_root / "p4-before-result.json"),
                "before_update",
            ],
            "repair-crash-before-update",
            expect_exit=CRASH_EXIT,
        )
        before_preview = tr.reconcile_dual_stores(
            bh_host, bh_cold, request_ids=[before_rid]
        )
        before_status_after_child = (
            bh_cold.lookup_reliable_status(before_rid)
        )
        before_apply = tr.reconcile_dual_stores(
            bh_host,
            bh_cold,
            apply=True,
            request_ids=[before_rid],
        )
        before_status_after_repair = (
            bh_cold.lookup_reliable_status(before_rid)
        )
        check(
            before_status_after_child == "claimed"
            and before_preview["counts"]["repairable"] == 1
            and before_apply["counts"]["repaired"] == 1
            and before_status_after_repair == "terminal_summary",
            "repair_crash.before_update_retry_succeeds",
            {
                "preview": before_preview["counts"],
                "apply": before_apply["counts"],
                "status_after_child": before_status_after_child,
                "status_after_repair": before_status_after_repair,
            },
        )

        after_rid = "repair-crash-after"
        af_host, af_cold = make_pair("p4-after")
        host_terminal(af_host, after_rid, fingerprint=_fingerprint())
        token = cold_claim(
            af_cold, after_rid, fingerprint=_fingerprint()
        )
        af_cold.release_claim_guard(after_rid, token)
        _after_crash_rc, _, _, _ = spawn(
            [
                "repair_crash",
                af_host.path,
                af_cold.path,
                after_rid,
                str(run_root / "p4-after-result.json"),
                "after_update",
            ],
            "repair-crash-after-update",
            expect_exit=CRASH_EXIT,
        )
        after_preview = tr.reconcile_dual_stores(
            af_host, af_cold, request_ids=[after_rid]
        )
        after_apply = tr.reconcile_dual_stores(
            af_host,
            af_cold,
            apply=True,
            request_ids=[after_rid],
        )
        check(
            af_cold.lookup_reliable_status(after_rid)
            == "terminal_summary"
            and after_preview["counts"]["consistent"] == 1
            and after_preview["counts"]["repairable"] == 0
            and after_apply["counts"]["repaired"] == 0
            and after_apply["counts"]["consistent"] == 1,
            "repair_crash.after_update_commit_visible_idempotent",
            {
                "preview": after_preview["counts"],
                "apply": after_apply["counts"],
            },
        )
        phases["repair_crash_recovery"] = {
            "before_update": {
                "preview": before_preview["counts"],
                "apply": before_apply["counts"],
            },
            "after_update": {
                "preview": after_preview["counts"],
                "apply": after_apply["counts"],
            },
        }

        # --------------------------------------------------------------
        # Phase 5: legacy v1/v2 and tight-quota in-place repair.
        # --------------------------------------------------------------
        current_phase = "legacy_v1_v2_and_quota"
        legacy_rid = "legacy-claim-message"
        lh_host, lh_cold = make_pair("p5-legacy")
        host_terminal(lh_host, legacy_rid, fingerprint=_fingerprint())
        token = cold_claim(
            lh_cold, legacy_rid, fingerprint=_fingerprint()
        )
        lh_cold.release_claim_guard(legacy_rid, token)
        raw = sqlite3.connect(lh_cold.path)
        try:
            raw.execute(
                "UPDATE cold_history SET receipt_message = ? "
                "WHERE request_id = ?",
                (_LEGACY_CLAIM_MESSAGE, legacy_rid),
            )
            raw.commit()
            columns = ", ".join(
                [
                    "request_id", "tool_id", "fingerprint", "ownership",
                    "manager_binding", "grant_binding",
                    "required_permissions", "receipt_status",
                    "receipt_code", "receipt_message", "reclaimed",
                    "cancel_requested", "completed_seq", "source",
                    "claim_token_hash", "terminal_padding",
                ]
            )
            row_before = raw.execute(
                f"SELECT {columns} FROM cold_history "
                "WHERE request_id = ?",
                (legacy_rid,),
            ).fetchone()
        finally:
            raw.close()
        payload_before = _sqlite_record_payload_size(
            tuple(row_before)
        )
        legacy_apply = tr.reconcile_dual_stores(
            lh_host,
            lh_cold,
            apply=True,
            request_ids=[legacy_rid],
        )
        raw = sqlite3.connect(lh_cold.path)
        try:
            row_after = raw.execute(
                f"SELECT {columns} FROM cold_history "
                "WHERE request_id = ?",
                (legacy_rid,),
            ).fetchone()
        finally:
            raw.close()
        payload_after = _sqlite_record_payload_size(
            tuple(row_after)
        )
        check(
            legacy_apply["counts"]["repaired"] == 1
            and payload_after == payload_before
            and row_after[15] is not None
            and lh_cold.lookup_reliable_status(legacy_rid)
            == "terminal_summary",
            "legacy.old_v2_claim_message_same_payload_repair",
            {
                "payload_before": payload_before,
                "payload_after": payload_after,
            },
        )
        v1_path = str(run_root / "p5-v1.sqlite3")
        raw = sqlite3.connect(v1_path)
        try:
            raw.execute(_TABLE_DDL_V1)
            raw.execute("PRAGMA user_version = 1")
            raw.execute(
                "INSERT INTO tool_requests "
                "(request_id, tool_id, fingerprint, phase, outcome_code) "
                "VALUES ('v1-row', ?, ?, 'terminal', 'OK')",
                (TOOL_ID, _fingerprint()),
            )
            raw.commit()
        finally:
            raw.close()
        v1_host = tr.SqliteStore(v1_path)
        v1_cold = tr.SqliteHistoryStore(
            str(run_root / "p5-v1-cold.sqlite3"),
            page_size=PAGE_SIZE,
            max_pages=64,
            reliable_history=False,
        )
        stores_to_close.append(v1_cold)
        v1_cold.insert(
            tr.ColdHistoryRecord(
                request_id="v1-cold",
                tool_id=TOOL_ID,
                fingerprint=_fingerprint(),
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                receipt_status="terminal_summary",
                receipt_code="OK",
                receipt_message=_RECLAIMED_SUMMARY_MESSAGE,
                reclaimed=True,
                cancel_requested=False,
                completed_seq=None,
                source="runtime",
            )
        )
        v1_binding = tr.pair_runtime_domains(
            v1_host, v1_cold, allow_legacy=True
        )
        if v1_binding.get("status") != "ok":
            raise AssertionError(
                f"legacy v1 pair binding failed: {v1_binding!r}"
            )
        v1_preview = tr.reconcile_dual_stores(
            v1_host,
            v1_cold,
            request_ids=["v1-row", "v1-cold"],
        )
        v1_apply = tr.reconcile_dual_stores(
            v1_host,
            v1_cold,
            apply=True,
            request_ids=["v1-row", "v1-cold"],
        )
        check(
            v1_preview["counts"]["repairable"] == 0
            and v1_preview["counts"]["skipped"].get(
                "legacy_host_entry", 0
            )
            == 1
            and v1_apply["counts"]["repaired"] == 0
            and v1_cold.schema_version == 1,
            "legacy.v1_entries_skipped_not_migrated",
            {"preview": v1_preview["counts"]},
        )
        # Tight quota in-place repair (short 1024-byte page store).
        qh, qc = make_pair("p5-quota", cold_pages=10)
        target = "quota-target"
        tokens: dict[str, bytes] = {}
        tokens[target] = cold_claim(
            qc, target, fingerprint=_fingerprint(1)
        )
        for index in range(80):
            qid = f"quota-{index:03d}"
            try:
                tokens[qid] = cold_claim(
                    qc,
                    qid,
                    fingerprint=_fingerprint(index + 2),
                )
            except tr.StoreCapacityError:
                break
        for qid, token in tokens.items():
            qc.release_claim_guard(qid, token)
        host_terminal(
            qh,
            target,
            fingerprint=_fingerprint(1),
            outcome="CANCELLED",
        )
        q_before = qc.stats()
        q_apply = tr.reconcile_dual_stores(
            qh,
            qc,
            apply=True,
            request_ids=[target],
        )
        q_after = qc.stats()
        q_row = qc.lookup_record(target)
        check(
            q_before["can_accept_new"] is False
            and q_apply["counts"]["repaired"] == 1
            and q_after["page_count"] == q_before["page_count"]
            and q_after["page_count"] <= 10
            and q_after["claim_rows"]
            == q_before["claim_rows"] - 1
            and q_row is not None
            and q_row.receipt_code == "CANCELLED"
            and q_row.cancel_requested is True,
            "quota.in_place_repair_no_new_page",
            {
                "before_pages": q_before["page_count"],
                "after_pages": q_after["page_count"],
                "before_claims": q_before["claim_rows"],
                "after_claims": q_after["claim_rows"],
            },
        )
        phases["legacy_v1_v2_and_quota"] = {
            "legacy_payload_before": payload_before,
            "legacy_payload_after": payload_after,
            "legacy_apply": legacy_apply["counts"],
            "v1_preview": v1_preview["counts"],
            "v1_apply": v1_apply["counts"],
            "quota_before": {
                "pages": q_before["page_count"],
                "claims": q_before["claim_rows"],
            },
            "quota_after": {
                "pages": q_after["page_count"],
                "claims": q_after["claim_rows"],
            },
        }

        # --------------------------------------------------------------
        # Phase 6: conflicts, managed privacy/permission snapshot, Core
        # isolation, bounded scan and corrupted store fail-closed.
        # --------------------------------------------------------------
        current_phase = "conflicts_managed_and_bounded"
        ch, cc = make_pair("p6-conflicts")
        fp = _fingerprint()
        conflict_ids = [
            "c-tool",
            "c-fp",
            "c-ownership",
            "c-unknown",
            "c-outcome",
        ]
        host_terminal(ch, "c-tool", tool_id=TOOL_ID, fingerprint=fp)
        token = cold_claim(
            cc,
            "c-tool",
            tool_id=TOOL_ID_OTHER,
            fingerprint=fp,
        )
        cc.release_claim_guard("c-tool", token)
        host_terminal(ch, "c-fp", fingerprint=fp)
        token = cold_claim(
            cc, "c-fp", fingerprint=_fingerprint(99)
        )
        cc.release_claim_guard("c-fp", token)
        host_terminal(
            ch, "c-ownership", fingerprint=fp, ownership="managed"
        )
        token = cold_claim(
            cc, "c-ownership", fingerprint=fp
        )
        cc.release_claim_guard("c-ownership", token)
        host_terminal(ch, "c-unknown", fingerprint=fp)
        cc.insert(
            tr.ColdHistoryRecord(
                request_id="c-unknown",
                tool_id=TOOL_ID,
                fingerprint=fp,
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                receipt_status="unknown",
                receipt_code="OUTCOME_UNKNOWN",
                receipt_message=_UNKNOWN_MESSAGE,
                reclaimed=True,
                cancel_requested=False,
                completed_seq=None,
                source="runtime",
            )
        )
        host_terminal(ch, "c-outcome", fingerprint=fp)
        cc.insert(
            tr.ColdHistoryRecord(
                request_id="c-outcome",
                tool_id=TOOL_ID,
                fingerprint=fp,
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                receipt_status="terminal_summary",
                receipt_code="TOOL_FAILED",
                receipt_message=_RECLAIMED_SUMMARY_MESSAGE,
                reclaimed=True,
                cancel_requested=False,
                completed_seq=None,
                source="runtime",
            )
        )
        conflict_before_cold = raw_rows(cc.path, "cold_history")
        conflict_preview = tr.reconcile_dual_stores(
            ch, cc, request_ids=conflict_ids
        )
        conflict_apply = tr.reconcile_dual_stores(
            ch,
            cc,
            apply=True,
            request_ids=conflict_ids,
        )
        rendered_conflict = json.dumps(
            conflict_apply, sort_keys=True
        )
        check(
            conflict_preview["counts"]["repairable"] == 0
            and conflict_apply["counts"]["repaired"] == 0
            and raw_rows(cc.path, "cold_history")
            == conflict_before_cold
            and conflict_preview["counts"]["skipped"].get(
                "tool_mismatch", 0
            )
            >= 1
            and conflict_preview["counts"]["skipped"].get(
                "fingerprint_mismatch", 0
            )
            >= 1
            and conflict_preview["counts"]["skipped"].get(
                "ownership_mismatch", 0
            )
            >= 1
            and conflict_preview["counts"]["skipped"].get(
                "explicit_unknown_preserved", 0
            )
            >= 1
            and conflict_preview["counts"]["skipped"].get(
                "terminal_outcome_conflict", 0
            )
            >= 1
            and TOOL_ID not in rendered_conflict
            and TOOL_ID_OTHER not in rendered_conflict
            and fp not in rendered_conflict
            and "c-ownership" not in rendered_conflict,
            "conflicts.skip_preserve_and_redact",
            {"preview": conflict_preview["counts"]},
        )

        # Tampered permission snapshot fails closed.
        corrupt_host, corrupt_cold = make_pair("p6-corrupt")
        corrupt_rid = "tampered-permissions"
        host_terminal(
            corrupt_host,
            corrupt_rid,
            fingerprint=fp,
            ownership="managed",
        )
        token = cold_claim(
            corrupt_cold,
            corrupt_rid,
            fingerprint=fp,
            ownership="managed",
            source="manager",
            permissions=frozenset({PERMISSION}),
            manager_binding=b"m" * 32,
            grant_binding=b"g" * 32,
        )
        corrupt_cold.release_claim_guard(corrupt_rid, token)
        raw = sqlite3.connect(corrupt_cold.path)
        try:
            raw.execute(
                "UPDATE cold_history SET required_permissions = ? "
                "WHERE request_id = ?",
                ("not-json", corrupt_rid),
            )
            raw.commit()
        finally:
            raw.close()
        corrupt_before = raw_rows(
            corrupt_cold.path, "cold_history"
        )
        corrupt_apply = tr.reconcile_dual_stores(
            corrupt_host,
            corrupt_cold,
            apply=True,
            request_ids=[corrupt_rid],
        )
        check(
            corrupt_apply["status"] == "blocked"
            and corrupt_apply["error_code"] == "STORE_UNTRUSTED"
            and corrupt_apply["counts"]["repaired"] == 0
            and raw_rows(corrupt_cold.path, "cold_history")
            == corrupt_before,
            "conflicts.tampered_permissions_blocked",
            {
                "status": corrupt_apply["status"],
                "error_code": corrupt_apply.get("error_code"),
            },
        )

        # Managed privacy + permission snapshot preserved + Manager query.
        mh, mc = make_pair("p6-managed")
        m_calls: list[int] = []

        def m_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            m_calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        m_runtime = tr.ToolRuntime(
            store=mh,
            history_store=mc,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        m_runtime.register_plugin(
            tr.PluginSpec(
                "managed-reconcile-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Synthetic managed tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        m_handler,
                        default_timeout_s=2.0,
                    ),
                ),
            )
        )
        m_runtime.start_plugin("managed-reconcile-plugin")
        manager = tr.AsyncTaskManager(
            m_runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=4,
            max_tracked_tasks=8,
            history_store=mc,
            history_keep_terminal=0,
        )
        grant = manager.issue_task_authorization(
            tr.Authorization.of(PERMISSION),
            name="reconcile-managed",
        )
        managed_rid = "managed-secret-id-7721"
        m_fp = _fingerprint()
        m_binding = manager._manager_binding
        g_binding = manager._manager_grant_binding(
            grant.grant_id
        )
        host_terminal(
            mh,
            managed_rid,
            fingerprint=m_fp,
            ownership="managed",
        )
        token = cold_claim(
            mc,
            managed_rid,
            fingerprint=m_fp,
            ownership="managed",
            source="manager",
            permissions=frozenset({PERMISSION}),
            manager_binding=m_binding,
            grant_binding=g_binding,
        )
        mc.release_claim_guard(managed_rid, token)
        managed_preview = tr.reconcile_dual_stores(
            mh, mc, request_ids=[managed_rid]
        )
        managed_apply = tr.reconcile_dual_stores(
            mh,
            mc,
            apply=True,
            request_ids=[managed_rid],
        )
        rendered_managed = json.dumps(
            managed_apply, sort_keys=True
        )
        managed_row = mc.lookup_record(managed_rid)
        auth = tr.Authorization.of(PERMISSION)
        denied = manager.query_task(
            managed_rid, TOOL_ID, auth
        )
        own_view = manager.query_task(
            managed_rid, TOOL_ID, grant
        )
        check(
            managed_preview["counts"]["repairable"] == 1
            and managed_apply["counts"]["repaired"] == 1
            and managed_preview["entries"][0]["request_id"] is None
            and all(
                secret not in rendered_managed
                for secret in (
                    managed_rid,
                    TOOL_ID,
                    m_fp,
                    m_binding.hex(),
                    g_binding.hex(),
                    PERMISSION,
                    grant.grant_id,
                )
            )
            and managed_row is not None
            and managed_row.ownership == "managed"
            and managed_row.source == "manager"
            and managed_row.required_permissions
            == frozenset({PERMISSION})
            and managed_row.manager_binding == m_binding
            and managed_row.grant_binding == g_binding
            and denied.code == "PERMISSION_DENIED"
            and own_view.state == "terminal"
            and own_view.code == "OK"
            and own_view.cold_history is True
            and own_view.result_available is False
            and m_calls == [],
            "managed.preserve_privacy_and_permission_isolation",
            {
                "preview": managed_preview["counts"],
                "apply": managed_apply["counts"],
                "own_code": own_view.code,
                "denied_code": denied.code,
            },
        )
        manager.shutdown(timeout_s=1.0)
        check(
            not hasattr(m_runtime, "reconcile_dual_stores")
            and not hasattr(manager, "reconcile_dual_stores")
            and not hasattr(tr.LocalCoreService, "reconcile_dual_stores")
            and not hasattr(tr.SyntheticCore, "reconcile_dual_stores"),
            "core_ipc.no_repair_surface",
        )

        # Bounded scan and cursor.
        scan_ids = [f"scan-{i:02d}" for i in range(5)]
        sh, sc = make_pair("p6-scan")
        for sid in scan_ids:
            host_terminal(sh, sid, fingerprint=fp)
            token = cold_claim(sc, sid, fingerprint=fp)
            sc.release_claim_guard(sid, token)
        s1 = tr.reconcile_dual_stores(sh, sc, limit=2)
        cursor = s1["entries"][-1]["request_id"]
        s2 = tr.reconcile_dual_stores(
            sh, sc, limit=2, after=cursor
        )
        cursor = s2["entries"][-1]["request_id"]
        s3 = tr.reconcile_dual_stores(
            sh, sc, limit=2, after=cursor
        )
        check(
            s1["scan"]["scanned"] == 2
            and len(s1["entries"]) == 2
            and s1["scan"]["truncated"] is True
            and s2["scan"]["scanned"] == 2
            and s2["scan"]["truncated"] is True
            and s3["scan"]["scanned"] == 1
            and s3["scan"]["truncated"] is False
            and sum(
                item["counts"]["repairable"]
                for item in (s1, s2, s3)
            )
            == 5,
            "bounded.grouped_repairable_scan",
            {
                "scanned": [
                    s1["scan"]["scanned"],
                    s2["scan"]["scanned"],
                    s3["scan"]["scanned"],
                ]
            },
        )
        phases["conflicts_managed_and_bounded"] = {
            "conflict_preview": conflict_preview["counts"],
            "conflict_apply": conflict_apply["counts"],
            "corrupt_status": corrupt_apply["status"],
            "managed_preview": managed_preview["counts"],
            "managed_apply": managed_apply["counts"],
            "bounded_scan": {
                "first": s1["scan"],
                "second": s2["scan"],
                "third": s3["scan"],
            },
        }
    except BaseException as exc:
        failed_checks.append(f"exception:{current_phase}")
        cleanup_errors.append(
            f"exception:{current_phase}:{type(exc).__name__}:{exc}"
        )
        phases.setdefault("failure", {})[
            "phase"
        ] = current_phase
        phases["failure"]["error"] = (
            f"{type(exc).__name__}: {exc}"
        )
    finally:
        for proc in list(active_procs):
            try:
                if proc.poll() is None:
                    proc.kill()
                proc.communicate(timeout=2.0)
            except Exception:
                pass
            if proc.poll() is None:
                lingering.append(int(proc.pid))
        for pid in lingering:
            cleanup_errors.append(f"lingering_child:{pid}")
        for store in stores_to_close:
            try:
                store.close()
            except Exception as exc:
                cleanup_errors.append(
                    f"store_close:{type(exc).__name__}:{exc}"
                )
        temp_removed = False
        try:
            shutil.rmtree(run_root)
            temp_removed = not run_root.exists()
        except OSError as exc:
            cleanup_errors.append(
                f"temp_cleanup:{type(exc).__name__}:{exc}"
            )
    check(
        temp_removed and not lingering and not cleanup_errors,
        "cleanup.temp_dir_and_children_removed",
        {
            "temp_dir_removed": temp_removed,
            "lingering_children": lingering,
            "errors": list(cleanup_errors),
        },
    )
    status = (
        "passed"
        if not failed_checks and not cleanup_errors
        else "failed"
    )
    evidence = {
        "tool": "reconcile_acceptance",
        "schema_version": 1,
        "status": status,
        "checks_passed": sum(1 for item in checks if item["ok"]),
        "checks_total": len(checks),
        "judgment": {
            "status": status,
            "failed_checks": failed_checks,
            "failure": (
                None
                if status == "passed"
                else {
                    "failed_checks": failed_checks,
                    "exception": phases.get("failure"),
                }
            ),
        },
        "parameters": {
            "child_timeout_s": args.child_timeout,
            "page_size": PAGE_SIZE,
        },
        "environment": {
            "python": sys.version.split()[0],
            "executable_kind": "local_synthetic_subprocess",
        },
        "phases": phases,
        "actual_child_processes": len(
            [c for c in children if c.get("pid")]
        ),
        "children": children,
        "cleanup": {
            "temp_dir_removed": temp_removed,
            "lingering_children": lingering,
            "errors": cleanup_errors,
        },
        "elapsed_s": round(time.time() - started_at, 3),
        "started_at_utc": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime(started_at)
        ),
        "finished_at_utc": time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime()
        ),
    }
    try:
        _write_json(output_path, evidence)
    except OSError as exc:
        print(f"cannot write evidence: {exc}", file=sys.stderr)
        return 2
    if status == "passed":
        print(
            "reconcile_acceptance: passed "
            f"checks={evidence['checks_passed']} "
            f"elapsed={evidence['elapsed_s']:.3f}s "
            f"evidence={output_path}"
        )
        return 0
    print(
        "reconcile_acceptance: failed "
        f"checks={evidence['checks_passed']}/{evidence['checks_total']} "
        f"failed={failed_checks} evidence={output_path}",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
