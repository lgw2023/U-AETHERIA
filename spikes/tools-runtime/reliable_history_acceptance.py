#!/usr/bin/env python3
"""Real local multiprocess acceptance for the reliable cold-history path.

Produces auditable JSON evidence for:
- same-identity cross-process claim race (at most one handler execution);
- small-quota cross-process contention with claim reservations, rejection of
  new identities while full, replay/conflict of old identities and explicit
  expansion recovery;
- synthetic crash points in a child process (after claim before handler,
  after handler before terminal write, after terminal write), cold-only and
  dual-store, restart Unknown/terminal verification and safe recovery;
- temporary child/directory cleanup.

All processes and files are local synthetic fixtures under a self-owned 0700
directory removed on exit. No network or real user data is accessed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

TOOL_ID = "reliable.count"
PERMISSION = "reliable.run"
PAGE_SIZE = 1024
CRASH_EXIT = 77


def _write_json(path: Path, data: Any) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ),
        encoding="utf-8",
    )
    os.replace(tmp, path)


def _touch(path: Path) -> None:
    with open(path, "wb") as handle:
        handle.write(b"ready")
        handle.flush()
        os.fsync(handle.fileno())


def _wait_for(path: Path, timeout_s: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if path.exists():
            return True
        time.sleep(0.005)
    return path.exists()


def _append_side_effect(
    directory: Path, request_id: str, value: int
) -> None:
    """Auditable external synthetic side-effect counter (one line per run)."""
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
    """Internal child entrypoint. Emits JSON to a caller-supplied file."""
    import tools_runtime as tr

    mode = args[0]
    if mode in ("race", "quota"):
        (
            mode,
            store_path,
            max_pages,
            request_id,
            effects_dir,
            result_file,
            barrier_file,
            hold_file,
            timeout_s,
        ) = args
        max_pages_i = int(max_pages)
        timeout = float(timeout_s)
        effects = Path(effects_dir)
        result = Path(result_file)
        barrier = Path(barrier_file)
        hold = Path(hold_file) if hold_file else None
        store = tr.SqliteHistoryStore(
            store_path,
            page_size=PAGE_SIZE,
            max_pages=max_pages_i,
            journal_reserve_pages=2,
            insert_headroom_pages=1,
            reliable_history=True,
            busy_timeout_s=8.0,
        )

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            _append_side_effect(effects, request_id, value)
            if hold is not None:
                _wait_for(hold, timeout)
            return {"value": value}

        runtime = tr.ToolRuntime(
            history_store=store,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        runtime.register_plugin(
            tr.PluginSpec(
                "reliable-child-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Reliable child tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=timeout,
                    ),
                ),
            )
        )
        started = runtime.start_plugin("reliable-child-plugin")
        if started.code != "STARTED":
            _write_json(
                result,
                {
                    "request_id": request_id,
                    "error": "plugin_start_failed",
                    "code": started.code,
                },
            )
            return 3
        _touch(Path(str(result_file) + ".ready"))
        if not _wait_for(barrier, timeout):
            _write_json(
                result,
                {
                    "request_id": request_id,
                    "error": "barrier_timeout",
                },
            )
            return 4
        receipt = runtime.invoke(
            tr.ToolRequest(
                request_id, TOOL_ID, {"value": 1}
            ),
            tr.Authorization.of(PERMISSION),
        )
        _write_json(
            result,
            {
                "request_id": request_id,
                "pid": os.getpid(),
                "status": receipt.status,
                "code": receipt.code,
                "message": receipt.message,
                "result_present": receipt.result is not None,
                "reliable_stats": store.stats(),
                "runtime_stats": runtime.retention_stats(),
            },
        )
        return 0
    if mode == "crash":
        (
            mode,
            store_path,
            sqlite_path,
            max_pages,
            request_id,
            effects_dir,
            result_file,
            crash_step,
            dual_mode,
        ) = args
        store = tr.SqliteHistoryStore(
            store_path,
            page_size=PAGE_SIZE,
            max_pages=int(max_pages),
            journal_reserve_pages=2,
            insert_headroom_pages=1,
            reliable_history=True,
            busy_timeout_s=8.0,
        )
        sql_store = None
        if dual_mode == "dual":
            sql_store = tr.SqliteStore(
                sqlite_path,
                page_size=PAGE_SIZE,
                max_pages=int(max_pages),
                journal_reserve_pages=2,
                insert_headroom_pages=1,
                busy_timeout_s=8.0,
            )
        effects = Path(effects_dir)

        def hook(step: str, rid: str) -> None:
            if step == crash_step:
                os._exit(CRASH_EXIT)

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            _append_side_effect(effects, request_id, 1)
            return {"value": 1}

        runtime = tr.ToolRuntime(
            store=sql_store,
            history_store=store,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
            reliable_step_hook=hook,
        )
        runtime.register_plugin(
            tr.PluginSpec(
                "reliable-child-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Reliable child tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=3.0,
                    ),
                ),
            )
        )
        runtime.start_plugin("reliable-child-plugin")
        receipt = runtime.invoke(
            tr.ToolRequest(request_id, TOOL_ID, {"value": 1}),
            tr.Authorization.of(PERMISSION),
        )
        _write_json(
            Path(result_file),
            {
                "request_id": request_id,
                "status": receipt.status,
                "code": receipt.code,
            },
        )
        return 0
    if mode == "migrate_race":
        (
            mode,
            store_path,
            max_pages,
            request_id,
            effects_dir,
            result_file,
            barrier_file,
            ready_file,
            handle_mode,
            timeout_s,
        ) = args
        store = tr.SqliteHistoryStore(
            store_path,
            page_size=PAGE_SIZE,
            max_pages=int(max_pages),
            journal_reserve_pages=2,
            insert_headroom_pages=1,
            reliable_history=(handle_mode == "reliable"),
            busy_timeout_s=8.0,
        )
        opened_schema_version = store.schema_version
        effects = Path(effects_dir)

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            _append_side_effect(
                effects, request_id, int(arguments["value"])
            )
            return {"value": int(arguments["value"])}

        runtime = tr.ToolRuntime(
            history_store=store,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        runtime.register_plugin(
            tr.PluginSpec(
                "reliable-child-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Reliable child tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=float(timeout_s),
                    ),
                ),
            )
        )
        runtime.start_plugin("reliable-child-plugin")
        _touch(Path(ready_file))
        if not _wait_for(Path(barrier_file), float(timeout_s)):
            _write_json(
                Path(result_file),
                {"error": "barrier_timeout"},
            )
            return 4
        effective_before = store.reliable_history
        receipt = runtime.invoke(
            tr.ToolRequest(
                request_id, TOOL_ID, {"value": 1}
            ),
            tr.Authorization.of(PERMISSION),
        )
        _write_json(
            Path(result_file),
            {
                "pid": os.getpid(),
                "handle_mode": handle_mode,
                "opened_schema_version": opened_schema_version,
                "effective_reliable_before_invoke": effective_before,
                "effective_reliable_after": store.reliable_history,
                "schema_version": store.schema_version,
                "status": receipt.status,
                "code": receipt.code,
                "message": receipt.message,
                "result_present": receipt.result is not None,
                "cold_stats": store.stats(),
            },
        )
        return 0
    if mode == "crash_manager":
        (
            mode,
            store_path,
            sqlite_path,
            max_pages,
            request_id,
            effects_dir,
            result_file,
            crash_step,
        ) = args
        store = tr.SqliteHistoryStore(
            store_path,
            page_size=PAGE_SIZE,
            max_pages=int(max_pages),
            journal_reserve_pages=2,
            insert_headroom_pages=1,
            reliable_history=True,
            busy_timeout_s=8.0,
        )
        sql_store = tr.SqliteStore(
            sqlite_path,
            page_size=PAGE_SIZE,
            max_pages=int(max_pages),
            journal_reserve_pages=2,
            insert_headroom_pages=1,
            busy_timeout_s=8.0,
        )
        effects = Path(effects_dir)

        def hook(step: str, rid: str) -> None:
            if step == crash_step:
                os._exit(CRASH_EXIT)

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            _append_side_effect(
                effects, request_id, int(arguments["value"])
            )
            return {"value": int(arguments["value"])}

        runtime = tr.ToolRuntime(
            store=sql_store,
            history_store=store,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
            reliable_step_hook=hook,
        )
        runtime.register_plugin(
            tr.PluginSpec(
                "reliable-child-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Reliable child tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=3.0,
                    ),
                ),
            )
        )
        runtime.start_plugin("reliable-child-plugin")
        manager = tr.AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=0,
            max_tracked_tasks=4,
            history_store=store,
            history_keep_terminal=0,
        )
        submitted = manager.submit_task(
            tr.ToolRequest(
                request_id, TOOL_ID, {"value": 1}
            ),
            tr.Authorization.of(PERMISSION),
        )
        deadline = time.monotonic() + 8.0
        terminal_view = None
        while time.monotonic() < deadline:
            try:
                terminal_view = manager.query_task(
                    request_id,
                    TOOL_ID,
                    tr.Authorization.of(PERMISSION),
                )
            except Exception:
                terminal_view = None
            if (
                terminal_view is not None
                and getattr(terminal_view, "state", None)
                in ("terminal", "unknown")
            ):
                break
            time.sleep(0.01)
        try:
            manager.shutdown(timeout_s=1.0)
        except Exception:
            pass
        _write_json(
            Path(result_file),
            {
                "submitted": submitted.accepted,
                "crash_not_triggered": True,
                "state": getattr(
                    terminal_view, "state", None
                ),
                "code": getattr(terminal_view, "code", None),
            },
        )
        return 0
    if mode == "probe":
        (
            mode,
            store_path,
            max_pages,
            request_id,
            effects_dir,
            result_file,
        ) = args
        store = tr.SqliteHistoryStore(
            store_path,
            page_size=PAGE_SIZE,
            max_pages=int(max_pages),
            journal_reserve_pages=2,
            insert_headroom_pages=1,
            reliable_history=True,
            busy_timeout_s=8.0,
        )

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            _append_side_effect(
                Path(effects_dir), request_id, 1
            )
            return {"value": 1}

        runtime = tr.ToolRuntime(
            history_store=store,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        runtime.register_plugin(
            tr.PluginSpec(
                "reliable-child-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Reliable child tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=3.0,
                    ),
                ),
            )
        )
        runtime.start_plugin("reliable-child-plugin")
        receipt = runtime.invoke(
            tr.ToolRequest(request_id, TOOL_ID, {"value": 1}),
            tr.Authorization.of(PERMISSION),
        )
        _write_json(
            Path(result_file),
            {
                "request_id": request_id,
                "status": receipt.status,
                "code": receipt.code,
                "result_present": receipt.result is not None,
            },
        )
        return 0
    if mode == "inspect":
        (
            mode,
            store_path,
            sqlite_path,
            request_id,
            effects_dir,
            result_file,
        ) = args[:6]
        core_socket = args[6] if len(args) > 6 else ""
        core_scope = args[7] if len(args) > 7 else ""
        core_op = args[8] if len(args) > 8 else ""
        core_call = args[9] if len(args) > 9 else ""
        store = tr.SqliteHistoryStore(
            store_path,
            page_size=PAGE_SIZE,
            max_pages=512,
            reliable_history=True,
            busy_timeout_s=8.0,
        )
        effects = Path(effects_dir)
        sql_store = None
        if sqlite_path:
            sql_store = tr.SqliteStore(
                sqlite_path,
                page_size=PAGE_SIZE,
                max_pages=512,
                busy_timeout_s=8.0,
            )

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            _append_side_effect(
                effects, request_id, int(arguments["value"])
            )
            return {"value": int(arguments["value"])}

        runtime = tr.ToolRuntime(
            store=sql_store,
            history_store=store,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        runtime.register_plugin(
            tr.PluginSpec(
                "reliable-child-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Reliable child tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                        default_timeout_s=3.0,
                    ),
                ),
            )
        )
        runtime.start_plugin("reliable-child-plugin")
        manager = tr.AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=0,
            max_tracked_tasks=4,
            history_store=store,
            history_keep_terminal=0,
        )
        auth = tr.Authorization.of(PERMISSION)
        q = runtime.query_receipt(
            request_id, TOOL_ID, auth
        )
        query_view = {
            "state": q.state,
            "status": q.status,
            "code": q.code,
            "message": q.message,
            "result_available": q.result_available,
        }
        manager_view: dict[str, Any]
        try:
            task_view = manager.query_task(
                request_id, TOOL_ID, auth
            )
            task_receipt = getattr(
                task_view, "receipt", None
            )
            manager_view = {
                "state": getattr(task_view, "state", None),
                "status": getattr(task_view, "status", None),
                "code": getattr(task_view, "code", None),
                "accepted": getattr(
                    task_view, "accepted", None
                ),
                "cold_history": getattr(
                    task_view, "cold_history", None
                ),
                "duplicate": getattr(
                    task_view, "duplicate", None
                ),
                "reclaimed": getattr(
                    task_view, "reclaimed", None
                ),
                "receipt_present": (
                    task_receipt is not None
                ),
                "receipt_result_present": (
                    getattr(task_receipt, "result", None)
                    is not None
                    if task_receipt is not None
                    else False
                ),
            }
        except Exception as exc:
            manager_view = {
                "error": type(exc).__name__
            }
        core_view: dict[str, Any] | None = None
        if core_socket:
            service = None
            core = None
            try:
                service = tr.LocalCoreService(
                    core_socket,
                    runtime,
                    manager,
                    tr.CoreHostBinding(core_scope, auth),
                )
                service.start()
                core = tr.SyntheticCore(service.socket_path)
                response = core.query_task(
                    core_op, core_call
                )
                result = (
                    response.get("result")
                    if isinstance(response, dict)
                    else None
                )
                if isinstance(result, dict):
                    receipt = result.get("receipt")
                    core_view = {
                        "ok": response.get("ok"),
                        "state": result.get("state"),
                        "status": result.get("status"),
                        "code": result.get("code"),
                        "evidence": result.get("evidence"),
                        "accepted": result.get("accepted"),
                        "reclaimed": result.get("reclaimed"),
                        "result_available": result.get(
                            "result_available"
                        ),
                        "receipt_present": receipt is not None,
                        "receipt_result_present": (
                            isinstance(receipt, dict)
                            and receipt.get("result") is not None
                        ),
                        "message": result.get("message"),
                    }
                else:
                    core_view = {
                        "ok": response.get("ok")
                        if isinstance(response, dict)
                        else None,
                        "error": response.get("error")
                        if isinstance(response, dict)
                        else None,
                    }
            except Exception as exc:
                core_view = {
                    "error": type(exc).__name__
                }
            finally:
                if core is not None:
                    try:
                        core.close()
                    except Exception:
                        pass
                if service is not None:
                    try:
                        service.stop(timeout_s=1.0)
                    except Exception:
                        pass
        same = runtime.invoke(
            tr.ToolRequest(
                request_id, TOOL_ID, {"value": 1}
            ),
            auth,
        )
        conflict = runtime.invoke(
            tr.ToolRequest(
                request_id, TOOL_ID, {"value": 999}
            ),
            auth,
        )
        recheck = runtime.query_receipt(
            request_id, TOOL_ID, auth
        )
        try:
            manager.shutdown(timeout_s=1.0)
        except Exception:
            pass
        _write_json(
            Path(result_file),
            {
                "request_id": request_id,
                "query_before": query_view,
                "manager_query": manager_view,
                "core_query": core_view,
                "invoke_status": same.status,
                "invoke_code": same.code,
                "invoke_result_present": same.result is not None,
                "invoke_message": same.message,
                "conflict_status": conflict.status,
                "conflict_code": conflict.code,
                "conflict_result_present": (
                    conflict.result is not None
                ),
                "query_after": {
                    "state": recheck.state,
                    "status": recheck.status,
                    "code": recheck.code,
                },
                "durable_status": store.lookup_reliable_status(
                    request_id
                ),
                "effect_count": _effect_count(
                    effects, request_id
                ),
                "cold_stats": store.stats(),
                "sqlite_stats": (
                    sql_store.capacity_stats()
                    if sql_store is not None
                    else None
                ),
                "host_invocation": (
                    (
                        lambda stored: {
                            "phase": stored.phase,
                            "outcome_code": stored.outcome_code,
                            "ownership": stored.ownership,
                            "tool_id": stored.tool_id,
                        }
                        if stored is not None
                        else None
                    )(
                        sql_store.lookup_invocation(
                            request_id
                        )
                    )
                    if sql_store is not None
                    else None
                ),
            },
        )
        return 0
    return 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Reliable cold-history multiprocess race, small-quota contention "
            "and synthetic crash acceptance; writes JSON evidence to --output."
        )
    )
    parser.add_argument(
        "--output", required=True, help="Evidence JSON path outside the run dir."
    )
    parser.add_argument(
        "--contenders",
        type=int,
        default=4,
        help="Processes racing on the same identity (default: 4).",
    )
    parser.add_argument(
        "--quota-contenders",
        type=int,
        default=16,
        help="Processes racing for a small quota (default: 16).",
    )
    parser.add_argument(
        "--quota-max-pages",
        type=int,
        default=18,
        help="Small reliable store page quota (default: 18).",
    )
    parser.add_argument(
        "--child-timeout",
        type=float,
        default=12.0,
        help="Per-child timeout in seconds (default: 12).",
    )
    return parser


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
    if args.contenders < 2 or args.quota_contenders < 2:
        print("contenders must be >= 2", file=sys.stderr)
        return 2
    if args.quota_max_pages < 12:
        print("quota_max_pages must be >= 12", file=sys.stderr)
        return 2
    if not args.child_timeout > 0:
        print("child_timeout must be positive", file=sys.stderr)
        return 2
    output_path = Path(args.output).expanduser()
    if not output_path.is_absolute():
        output_path = (Path.cwd() / output_path).resolve()
    run_root = Path(
        tempfile.mkdtemp(
            prefix=".rh", dir=str(ROOT_DIR)
        )
    )
    os.chmod(run_root, 0o700)
    if str(output_path).startswith(str(run_root.resolve()) + os.sep):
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
    phase_data: dict[str, Any] = {}

    def check(condition: bool, name: str, detail: Any = None) -> bool:
        ok = bool(condition)
        checks.append(
            {"name": name, "ok": ok, "detail": detail}
        )
        if not ok:
            failed_checks.append(name)
        return ok

    script = Path(__file__).resolve()
    active_procs: list[subprocess.Popen[Any]] = []

    def child_run(
        child_args: list[str],
        name: str,
        *,
        result_file: Path | None = None,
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
            env={
                **os.environ,
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        )
        active_procs.append(proc)
        try:
            out, err = proc.communicate(timeout=timeout_s)
            rc = int(proc.returncode)
        except subprocess.TimeoutExpired:
            proc.kill()
            out, err = proc.communicate()
            rc = -9
        finally:
            try:
                active_procs.remove(proc)
            except ValueError:
                pass
        data = None
        if result_file is not None and result_file.exists():
            try:
                data = json.loads(
                    result_file.read_text(encoding="utf-8")
                )
            except Exception as exc:
                cleanup_errors.append(
                    f"result_parse:{name}:{type(exc).__name__}"
                )
        entry = {
            "name": name,
            "pid": proc.pid,
            "exit_code": rc,
            "result_present": data is not None,
            "stderr_tail": (err or "")[-200:],
            "stdout_tail": (out or "")[-200:],
        }
        children.append(entry)
        return rc, data, out or "", err or ""

    try:
        import tools_runtime as tr

        # ------------------------------------------------------------------
        # Phase 1: same-identity cross-process race with a held handler.
        # ------------------------------------------------------------------
        current_phase = "same_identity_race"
        race_dir = run_root / "race"
        race_dir.mkdir(mode=0o700)
        race_store = race_dir / "history.sqlite3"
        race_effects = race_dir / "effects"
        race_barrier = race_dir / "barrier"
        race_hold = race_dir / "release"
        race_rid = "race-request-0001"
        race_results: list[dict[str, Any]] = []
        race_procs: list[tuple[subprocess.Popen[Any], Path, str]] = []
        for index in range(args.contenders):
            rid = race_rid
            result_file = race_dir / f"race-result-{index}.json"
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(script),
                    "--_child",
                    "race",
                    str(race_store),
                    "128",
                    rid,
                    str(race_effects),
                    str(result_file),
                    str(race_barrier),
                    str(race_hold),
                    str(args.child_timeout),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env={
                    **os.environ,
                    "PYTHONDONTWRITEBYTECODE": "1",
                },
            )
            active_procs.append(proc)
            race_procs.append((proc, result_file, rid))
        ready_deadline = time.monotonic() + args.child_timeout
        while time.monotonic() < ready_deadline:
            if all(
                (race_dir / f"race-result-{i}.json.ready").exists()
                or race_procs[i][0].poll() is not None
                for i in range(args.contenders)
            ):
                break
            time.sleep(0.01)
        _touch(race_barrier)
        # Wait until the winner's side effect is visible while it holds the
        # claim, so other contenders deterministically observe claimed/Unknown.
        effects_path = race_effects / (race_rid + ".effects")
        deadline = time.monotonic() + args.child_timeout
        while time.monotonic() < deadline and not effects_path.exists():
            # If the winner already exited there is no point waiting longer.
            if all(proc.poll() is not None for proc, _, _ in race_procs):
                break
            time.sleep(0.01)
        # Let other contenders attempt their claims and exit before releasing
        # the held handler.
        release_deadline = time.monotonic() + args.child_timeout
        while time.monotonic() < release_deadline:
            alive = [
                proc
                for proc, result_file, _ in race_procs
                if proc.poll() is None
                and not effects_path.exists()
            ]
            if len(alive) <= 1:
                break
            # Handler winner is alive; other contenders should exit quickly.
            if effects_path.exists():
                break
            time.sleep(0.01)
        # Give contenders a bounded moment to hit the claimed row/exit.
        time.sleep(0.25)
        _touch(race_hold)
        for proc, result_file, rid in race_procs:
            try:
                out, err = proc.communicate(
                    timeout=args.child_timeout
                )
                rc = int(proc.returncode)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate()
                rc = -9
            try:
                active_procs.remove(proc)
            except ValueError:
                pass
            data = None
            if result_file.exists():
                data = json.loads(
                    result_file.read_text(encoding="utf-8")
                )
            entry = {
                "name": f"race-{result_file.stem}",
                "pid": proc.pid,
                "exit_code": rc,
                "stderr_tail": (err or "")[-200:],
                "stdout_tail": (out or "")[-200:],
            }
            children.append(entry)
            if isinstance(data, dict):
                race_results.append(data)
        race_effects_count = _effect_count(race_effects, race_rid)
        race_codes = [r.get("code") for r in race_results]
        race_stats = tr.SqliteHistoryStore(
            str(race_store),
            page_size=PAGE_SIZE,
            max_pages=128,
            reliable_history=True,
        ).stats()
        check(
            len(race_results) == args.contenders,
            "race.all_children_reported",
            {"results": len(race_results), "expected": args.contenders},
        )
        check(
            race_effects_count == 1,
            "race.exactly_one_side_effect",
            {"effects": race_effects_count},
        )
        check(
            race_codes.count("OK") == 1,
            "race.exactly_one_executor",
            {"codes": race_codes},
        )
        check(
            all(
                code in ("OK", "OUTCOME_UNKNOWN", "TERMINAL_WRITE_FAILED", "REQUEST_CONFLICT")
                for code in race_codes
            ),
            "race.all_outcomes_are_safe",
            {"codes": race_codes},
        )
        check(
            race_stats["claim_rows"] == 0
            and race_stats["terminal_rows"] == 1
            and race_stats["row_count"] == 1,
            "race.single_terminal_row",
            {
                "row_count": race_stats["row_count"],
                "claim_rows": race_stats["claim_rows"],
                "terminal_rows": race_stats["terminal_rows"],
            },
        )
        # Fresh-process read-only/requery check (no handler re-execution).
        race_inspect_result = race_dir / "race-inspect.json"
        inspect_rc, inspect_data, _, _ = child_run(
            [
                "inspect",
                str(race_store),
                "",
                race_rid,
                str(race_effects),
                str(race_inspect_result),
            ],
            "race-inspect",
            result_file=race_inspect_result,
        )
        check(
            inspect_rc == 0
            and isinstance(inspect_data, dict)
            and inspect_data["query_before"]["state"] == "terminal"
            and inspect_data["query_before"]["code"] == "OK"
            and inspect_data["invoke_status"] == "terminal_summary"
            and inspect_data["invoke_code"] == "OK"
            and inspect_data["invoke_result_present"] is False
            and inspect_data["effect_count"] == 1,
            "race.requery_terminal_no_reexecution",
            {
                "exit_code": inspect_rc,
                "data": inspect_data,
            },
        )
        phase_data["same_identity_race"] = {
            "contenders": args.contenders,
            "children": [
                {
                    "pid": child["pid"],
                    "exit_code": child["exit_code"],
                }
                for child in children
                if child["name"].startswith("race-")
                and child["name"] != "race-inspect"
            ],
            "submissions": args.contenders,
            "executions": race_effects_count,
            "executor_code": "OK",
            "other_outcomes": [
                code for code in race_codes if code != "OK"
            ],
            "results": [
                {
                    "pid": item.get("pid"),
                    "status": item.get("status"),
                    "code": item.get("code"),
                    "message": item.get("message"),
                    "result_present": item.get("result_present"),
                }
                for item in race_results
            ],
            "requery": {
                "query_before": inspect_data.get("query_before")
                if isinstance(inspect_data, dict)
                else None,
                "invoke_status": inspect_data.get(
                    "invoke_status"
                )
                if isinstance(inspect_data, dict)
                else None,
                "invoke_code": inspect_data.get(
                    "invoke_code"
                )
                if isinstance(inspect_data, dict)
                else None,
                "effect_count": inspect_data.get(
                    "effect_count"
                )
                if isinstance(inspect_data, dict)
                else None,
            },
            "db": {
                "row_count": race_stats["row_count"],
                "claim_rows": race_stats["claim_rows"],
                "terminal_rows": race_stats["terminal_rows"],
                "page_count": race_stats["page_count"],
                "file_bytes": race_stats["file_bytes"],
                "max_pages": race_stats["max_pages"],
                "can_accept_new": race_stats["can_accept_new"],
            },
        }

        # ------------------------------------------------------------------
        # Phase 2: small-quota cross-process contention with held claims.
        # ------------------------------------------------------------------
        current_phase = "small_quota_contention"
        quota_dir = run_root / "quota"
        quota_dir.mkdir(mode=0o700)
        quota_store = quota_dir / "history.sqlite3"
        quota_effects = quota_dir / "effects"
        quota_barrier = quota_dir / "barrier"
        quota_hold = quota_dir / "release"
        quota_results: dict[str, dict[str, Any]] = {}
        quota_procs: list[tuple[subprocess.Popen[Any], str, Path]] = []
        quota_rids = [
            f"quota-request-{i:04d}"
            for i in range(args.quota_contenders)
        ]
        for index, rid in enumerate(quota_rids):
            result_file = quota_dir / f"quota-result-{index}.json"
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    str(script),
                    "--_child",
                    "quota",
                    str(quota_store),
                    str(args.quota_max_pages),
                    rid,
                    str(quota_effects),
                    str(result_file),
                    str(quota_barrier),
                    str(quota_hold),
                    str(args.child_timeout),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env={
                    **os.environ,
                    "PYTHONDONTWRITEBYTECODE": "1",
                },
            )
            active_procs.append(proc)
            quota_procs.append((proc, rid, result_file))
        ready_deadline = time.monotonic() + args.child_timeout
        while time.monotonic() < ready_deadline:
            if all(
                (quota_dir / f"quota-result-{i}.json.ready").exists()
                or quota_procs[i][0].poll() is not None
                for i in range(args.quota_contenders)
            ):
                break
            time.sleep(0.01)
        _touch(quota_barrier)
        # Wait until every child either recorded a side effect (accepted,
        # handler waiting on release) or exited (rejected).
        settled_deadline = time.monotonic() + args.child_timeout
        while time.monotonic() < settled_deadline:
            settled = 0
            for proc, rid, result_file in quota_procs:
                if (
                    (quota_effects / (rid + ".effects")).exists()
                    or proc.poll() is not None
                ):
                    settled += 1
            if settled == args.quota_contenders:
                break
            time.sleep(0.01)
        accepted_rids = [
            rid
            for rid in quota_rids
            if (quota_effects / (rid + ".effects")).exists()
        ]
        rejected_rids = [
            rid
            for rid, (proc, _, _) in zip(quota_rids, quota_procs)
            if rid not in accepted_rids and proc.poll() is not None
        ]
        quota_in_progress_stats = tr.SqliteHistoryStore(
            str(quota_store),
            page_size=PAGE_SIZE,
            max_pages=args.quota_max_pages,
            reliable_history=True,
        ).stats()
        # Probe a new identity while accepted handlers hold their padded
        # reservations: must be rejected with zero side effects.
        probe_rid = "quota-probe-new"
        probe_effects = quota_effects
        probe_result = quota_dir / "quota-probe.json"
        probe_rc, probe_data, _, _ = child_run(
            [
                "probe",
                str(quota_store),
                str(args.quota_max_pages),
                probe_rid,
                str(probe_effects),
                str(probe_result),
            ],
            "quota-probe",
            result_file=probe_result,
        )
        check(
            probe_rc == 0
            and isinstance(probe_data, dict)
            and probe_data.get("code") == "STORAGE_CAPACITY"
            and probe_data.get("status") == "storage_error"
            and not (quota_effects / (probe_rid + ".effects")).exists(),
            "quota.new_identity_rejected_zero_side_effect",
            {
                "exit_code": probe_rc,
                "data": probe_data,
                "probe_effect_count": _effect_count(
                    quota_effects, probe_rid
                ),
            },
        )
        # Old claimed identities remain queryable/Unknown and conflicts are
        # resolved without any additional handler execution.
        quota_runtime_store = tr.SqliteHistoryStore(
            str(quota_store),
            page_size=PAGE_SIZE,
            max_pages=args.quota_max_pages,
            reliable_history=True,
            busy_timeout_s=8.0,
        )

        def _noop_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            raise AssertionError("handler must not execute")

        quota_runtime = tr.ToolRuntime(
            history_store=quota_runtime_store,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        quota_runtime.register_plugin(
            tr.PluginSpec(
                "quota-probe-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "No-op probe tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        _noop_handler,
                        default_timeout_s=3.0,
                    ),
                ),
            )
        )
        quota_runtime.start_plugin("quota-probe-plugin")
        old_rid = accepted_rids[0] if accepted_rids else quota_rids[0]
        old_query = quota_runtime.query_receipt(
            old_rid, TOOL_ID, tr.Authorization.of(PERMISSION)
        )
        old_dup = quota_runtime.invoke(
            tr.ToolRequest(
                old_rid, TOOL_ID, {"value": 1}
            ),
            tr.Authorization.of(PERMISSION),
        )
        old_conflict = quota_runtime.invoke(
            tr.ToolRequest(
                old_rid, TOOL_ID, {"value": 999}
            ),
            tr.Authorization.of(PERMISSION),
        )
        check(
            len(accepted_rids) > 0
            and len(rejected_rids) > 0
            and quota_in_progress_stats["claim_rows"]
            == len(accepted_rids),
            "quota.contention_partitions_claims_and_rejections",
            {
                "accepted": len(accepted_rids),
                "rejected": len(rejected_rids),
                "claim_rows": quota_in_progress_stats[
                    "claim_rows"
                ],
                "max_pages": args.quota_max_pages,
                "page_count": quota_in_progress_stats[
                    "page_count"
                ],
            },
        )
        check(
            quota_in_progress_stats["page_count"]
            <= args.quota_max_pages
            and quota_in_progress_stats["file_bytes"]
            <= args.quota_max_pages * PAGE_SIZE,
            "quota.within_hard_page_and_byte_budget",
            {
                "page_count": quota_in_progress_stats[
                    "page_count"
                ],
                "file_bytes": quota_in_progress_stats[
                    "file_bytes"
                ],
                "max_pages": args.quota_max_pages,
                "page_size": PAGE_SIZE,
            },
        )
        check(
            old_query.state == "unknown"
            and old_query.code == "OUTCOME_UNKNOWN"
            and old_dup.code in (
                "OUTCOME_UNKNOWN",
                "TERMINAL_WRITE_FAILED",
                "REQUEST_CONFLICT",
            )
            and old_conflict.code == "REQUEST_CONFLICT"
            and _effect_count(quota_effects, old_rid) == 1,
            "quota.old_claimed_query_duplicate_conflict_no_reexecution",
            {
                "old_rid": old_rid,
                "query_state": old_query.state,
                "query_code": old_query.code,
                "duplicate_code": old_dup.code,
                "conflict_code": old_conflict.code,
                "effect_count": _effect_count(
                    quota_effects, old_rid
                ),
            },
        )
        # Release accepted handlers, then verify terminal replay and quota
        # expansion recovery.
        _touch(quota_hold)
        quota_terminal_results: list[dict[str, Any]] = []
        for proc, rid, result_file in quota_procs:
            try:
                out, err = proc.communicate(
                    timeout=args.child_timeout
                )
                rc = int(proc.returncode)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate()
                rc = -9
            try:
                active_procs.remove(proc)
            except ValueError:
                pass
            data = None
            if result_file.exists():
                data = json.loads(
                    result_file.read_text(encoding="utf-8")
                )
            entry = {
                "name": f"quota-{rid}",
                "pid": proc.pid,
                "exit_code": rc,
                "stderr_tail": (err or "")[-200:],
                "stdout_tail": (out or "")[-200:],
            }
            children.append(entry)
            if isinstance(data, dict):
                quota_terminal_results.append(data)
        quota_terminal_stats = tr.SqliteHistoryStore(
            str(quota_store),
            page_size=PAGE_SIZE,
            max_pages=args.quota_max_pages,
            reliable_history=True,
        ).stats()
        quota_total_effects = sum(
            _effect_count(quota_effects, rid)
            for rid in quota_rids
        )
        quota_codes = [
            item.get("code")
            for item in quota_terminal_results
        ]
        check(
            len(quota_terminal_results)
            == args.quota_contenders
            and quota_codes.count("OK") == len(accepted_rids)
            and quota_codes.count("STORAGE_CAPACITY")
            == len(rejected_rids)
            and quota_total_effects == len(accepted_rids)
            and quota_terminal_stats["claim_rows"] == 0
            and quota_terminal_stats["row_count"]
            == len(accepted_rids),
            "quota.accepted_terminal_rejected_zero_effect",
            {
                "results": len(quota_terminal_results),
                "ok": quota_codes.count("OK"),
                "capacity_rejected": quota_codes.count(
                    "STORAGE_CAPACITY"
                ),
                "other_codes": [
                    code
                    for code in quota_codes
                    if code
                    not in ("OK", "STORAGE_CAPACITY")
                ],
                "effects": quota_total_effects,
                "accepted": len(accepted_rids),
                "rejected": len(rejected_rids),
                "row_count": quota_terminal_stats["row_count"],
                "claim_rows": quota_terminal_stats["claim_rows"],
            },
        )
        # Old terminal replay/conflict after completion.
        old_terminal_query = quota_runtime.query_receipt(
            old_rid, TOOL_ID, tr.Authorization.of(PERMISSION)
        )
        old_terminal_dup = quota_runtime.invoke(
            tr.ToolRequest(
                old_rid, TOOL_ID, {"value": 1}
            ),
            tr.Authorization.of(PERMISSION),
        )
        old_terminal_conflict = quota_runtime.invoke(
            tr.ToolRequest(
                old_rid, TOOL_ID, {"value": 999}
            ),
            tr.Authorization.of(PERMISSION),
        )
        check(
            old_terminal_query.state == "terminal"
            and old_terminal_query.code == "OK"
            and old_terminal_dup.status == "terminal_summary"
            and old_terminal_dup.code == "OK"
            and old_terminal_conflict.code == "REQUEST_CONFLICT"
            and _effect_count(quota_effects, old_rid) == 1,
            "quota.terminal_old_replay_and_conflict_no_reexecution",
            {
                "query_state": old_terminal_query.state,
                "query_code": old_terminal_query.code,
                "duplicate_status": old_terminal_dup.status,
                "duplicate_code": old_terminal_dup.code,
                "conflict_code": old_terminal_conflict.code,
            },
        )
        # Explicit expansion recovers capacity for a new identity.
        expanded_limit = args.quota_max_pages * 3
        quota_runtime_store.set_limits(max_pages=expanded_limit)
        expanded_rid = "quota-after-expansion"
        expanded_result = quota_dir / "quota-expanded.json"
        expanded_rc, expanded_data, _, _ = child_run(
            [
                "probe",
                str(quota_store),
                str(expanded_limit),
                expanded_rid,
                str(quota_effects),
                str(expanded_result),
            ],
            "quota-expanded",
            result_file=expanded_result,
        )
        expanded_stats = tr.SqliteHistoryStore(
            str(quota_store),
            page_size=PAGE_SIZE,
            max_pages=expanded_limit,
            reliable_history=True,
        ).stats()
        check(
            expanded_rc == 0
            and isinstance(expanded_data, dict)
            and expanded_data.get("code") == "OK"
            and _effect_count(
                quota_effects, expanded_rid
            )
            == 1
            and expanded_stats["row_count"]
            == len(accepted_rids) + 1,
            "quota.expansion_recovers_new_identity",
            {
                "exit_code": expanded_rc,
                "data": expanded_data,
                "row_count": expanded_stats["row_count"],
                "max_pages": expanded_stats["max_pages"],
            },
        )
        phase_data["small_quota_contention"] = {
            "contenders": args.quota_contenders,
            "max_pages": args.quota_max_pages,
            "page_size": PAGE_SIZE,
            "accepted": len(accepted_rids),
            "capacity_rejected": len(rejected_rids),
            "dispatched_handlers": quota_total_effects,
            "submissions": args.quota_contenders,
            "probe_new_identity": probe_data,
            "in_progress_db": {
                "row_count": quota_in_progress_stats[
                    "row_count"
                ],
                "claim_rows": quota_in_progress_stats[
                    "claim_rows"
                ],
                "terminal_rows": quota_in_progress_stats[
                    "terminal_rows"
                ],
                "page_count": quota_in_progress_stats[
                    "page_count"
                ],
                "file_bytes": quota_in_progress_stats[
                    "file_bytes"
                ],
                "can_accept_new": quota_in_progress_stats[
                    "can_accept_new"
                ],
            },
            "terminal_db": {
                "row_count": quota_terminal_stats["row_count"],
                "claim_rows": quota_terminal_stats["claim_rows"],
                "terminal_rows": quota_terminal_stats[
                    "terminal_rows"
                ],
                "page_count": quota_terminal_stats["page_count"],
                "file_bytes": quota_terminal_stats["file_bytes"],
                "can_accept_new": quota_terminal_stats[
                    "can_accept_new"
                ],
            },
            "expansion": {
                "new_max_pages": expanded_limit,
                "row_count": expanded_stats["row_count"],
                "page_count": expanded_stats["page_count"],
                "file_bytes": expanded_stats["file_bytes"],
                "code": expanded_data.get("code")
                if isinstance(expanded_data, dict)
                else None,
            },
            "children": [
                {
                    "pid": child["pid"],
                    "exit_code": child["exit_code"],
                }
                for child in children
                if child["name"].startswith("quota-")
            ],
        }

        # ------------------------------------------------------------------
        # Phase 3: migration + pre-migration v1 handle real cross-process race.
        # ------------------------------------------------------------------
        current_phase = "migration_and_unflagged_handles"
        mig_dir = run_root / "migration"
        mig_dir.mkdir(mode=0o700)
        mig_store = mig_dir / "history.sqlite3"
        seed_store = tr.SqliteHistoryStore(
            str(mig_store),
            page_size=PAGE_SIZE,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=1,
            reliable_history=False,
            busy_timeout_s=8.0,
        )
        seed_schema = seed_store.schema_version
        mig_effects = mig_dir / "effects"
        mig_barrier = mig_dir / "barrier"
        mig_rid = "migration-race-0001"
        old_ready = mig_dir / "old.ready"
        rel_ready = mig_dir / "rel.ready"
        old_result = mig_dir / "old.json"
        rel_result = mig_dir / "rel.json"
        old_proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(script),
                "--_child",
                "migrate_race",
                str(mig_store),
                "128",
                mig_rid,
                str(mig_effects),
                str(old_result),
                str(mig_barrier),
                str(old_ready),
                "old",
                str(args.child_timeout),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={
                **os.environ,
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        )
        active_procs.append(old_proc)
        old_ready_ok = _wait_for(
            old_ready, args.child_timeout
        )
        rel_proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(script),
                "--_child",
                "migrate_race",
                str(mig_store),
                "128",
                mig_rid,
                str(mig_effects),
                str(rel_result),
                str(mig_barrier),
                str(rel_ready),
                "reliable",
                str(args.child_timeout),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={
                **os.environ,
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        )
        active_procs.append(rel_proc)
        rel_ready_ok = _wait_for(
            rel_ready, args.child_timeout
        )
        _touch(mig_barrier)
        mig_data: dict[str, dict[str, Any]] = {}
        for label, proc, result_file in (
            ("migration-old", old_proc, old_result),
            ("migration-reliable", rel_proc, rel_result),
        ):
            try:
                out, err = proc.communicate(
                    timeout=args.child_timeout
                )
                rc = int(proc.returncode)
            except subprocess.TimeoutExpired:
                proc.kill()
                out, err = proc.communicate()
                rc = -9
            try:
                active_procs.remove(proc)
            except ValueError:
                pass
            data = None
            if result_file.exists():
                data = json.loads(
                    result_file.read_text(encoding="utf-8")
                )
            children.append(
                {
                    "name": label,
                    "pid": proc.pid,
                    "exit_code": rc,
                    "stderr_tail": (err or "")[-200:],
                    "stdout_tail": (out or "")[-200:],
                }
            )
            if isinstance(data, dict):
                mig_data[label] = data
        mig_effects_count = _effect_count(
            mig_effects, mig_rid
        )
        migrated_stats = tr.SqliteHistoryStore(
            str(mig_store),
            page_size=PAGE_SIZE,
            max_pages=128,
            reliable_history=True,
            busy_timeout_s=8.0,
        ).stats()
        seed_effective = seed_store.reliable_history
        seed_schema_after = seed_store.schema_version
        old_data = mig_data.get("migration-old", {})
        rel_data = mig_data.get("migration-reliable", {})
        mig_statuses = [
            old_data.get("status"),
            rel_data.get("status"),
        ]
        check(
            seed_schema == 1
            and old_ready_ok
            and rel_ready_ok
            and old_data.get("opened_schema_version") == 1
            and old_data.get(
                "effective_reliable_before_invoke"
            )
            is True
            and old_data.get("effective_reliable_after")
            is True
            and old_data.get("schema_version") == 2
            and rel_data.get("schema_version") == 2
            and seed_effective is True
            and seed_schema_after == 2,
            "migration.pre_migration_handle_forces_reliable",
            {
                "seed_schema": seed_schema,
                "seed_schema_after": seed_schema_after,
                "seed_effective": seed_effective,
                "old": old_data,
                "reliable": rel_data,
            },
        )
        check(
            mig_effects_count == 1
            and mig_statuses.count("ok") == 1
            and all(
                status
                in (
                    "ok",
                    "unknown",
                    "terminal_summary",
                    "rejected",
                )
                for status in mig_statuses
            ),
            "migration.concurrent_handles_single_execution",
            {
                "effects": mig_effects_count,
                "statuses": mig_statuses,
                "codes": [
                    old_data.get("code"),
                    rel_data.get("code"),
                ],
            },
        )
        check(
            migrated_stats["schema_version"] == 2
            and migrated_stats["row_count"] == 1
            and migrated_stats["claim_rows"] == 0
            and migrated_stats["terminal_rows"] == 1,
            "migration.single_terminal_row_preserved",
            {
                "schema_version": migrated_stats[
                    "schema_version"
                ],
                "row_count": migrated_stats["row_count"],
                "claim_rows": migrated_stats["claim_rows"],
            },
        )
        phase_data["migration_and_unflagged_handles"] = {
            "children": [
                {
                    "pid": child["pid"],
                    "exit_code": child["exit_code"],
                }
                for child in children
                if child["name"] in (
                    "migration-old",
                    "migration-reliable",
                )
            ],
            "seed_schema": seed_schema,
            "seed_schema_after": seed_schema_after,
            "seed_effective_reliable": seed_effective,
            "old_handle": {
                "opened_schema_version": old_data.get(
                    "opened_schema_version"
                ),
                "effective_reliable_before_invoke": old_data.get(
                    "effective_reliable_before_invoke"
                ),
                "effective_reliable_after": old_data.get(
                    "effective_reliable_after"
                ),
                "status": old_data.get("status"),
                "code": old_data.get("code"),
            },
            "reliable_handle": {
                "opened_schema_version": rel_data.get(
                    "opened_schema_version"
                ),
                "effective_reliable_before_invoke": rel_data.get(
                    "effective_reliable_before_invoke"
                ),
                "status": rel_data.get("status"),
                "code": rel_data.get("code"),
            },
            "submissions": 2,
            "executions": mig_effects_count,
            "db": {
                "schema_version": migrated_stats[
                    "schema_version"
                ],
                "row_count": migrated_stats["row_count"],
                "claim_rows": migrated_stats["claim_rows"],
                "terminal_rows": migrated_stats[
                    "terminal_rows"
                ],
                "page_count": migrated_stats["page_count"],
                "file_bytes": migrated_stats["file_bytes"],
            },
        }

        # ------------------------------------------------------------------
        # Phase 4: in-flight process claim vs seal refusal + maintenance.
        # ------------------------------------------------------------------
        current_phase = "inflight_maintenance_and_seal"
        inflight_dir = run_root / "inflight"
        inflight_dir.mkdir(mode=0o700)
        inflight_store_path = inflight_dir / "history.sqlite3"
        inflight_effects = inflight_dir / "effects"
        inflight_barrier = inflight_dir / "barrier"
        inflight_hold = inflight_dir / "release"
        inflight_rid = "inflight-request-0001"
        inflight_result = inflight_dir / "child.json"
        inflight_proc = subprocess.Popen(
            [
                sys.executable,
                "-B",
                str(script),
                "--_child",
                "race",
                str(inflight_store_path),
                "64",
                inflight_rid,
                str(inflight_effects),
                str(inflight_result),
                str(inflight_barrier),
                str(inflight_hold),
                str(args.child_timeout),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={
                **os.environ,
                "PYTHONDONTWRITEBYTECODE": "1",
            },
        )
        active_procs.append(inflight_proc)
        inflight_ready = _wait_for(
            Path(str(inflight_result) + ".ready"),
            args.child_timeout,
        )
        _touch(inflight_barrier)
        inflight_effect_path = (
            inflight_effects / (inflight_rid + ".effects")
        )
        inflight_started = _wait_for(
            inflight_effect_path, args.child_timeout
        )
        parent_inflight_store = tr.SqliteHistoryStore(
            str(inflight_store_path),
            page_size=PAGE_SIZE,
            max_pages=64,
            journal_reserve_pages=2,
            insert_headroom_pages=1,
            reliable_history=True,
            busy_timeout_s=8.0,
        )
        inflight_stats_before = parent_inflight_store.stats()
        seal_noarg = parent_inflight_store.seal_unknown_claims()
        seal_explicit = parent_inflight_store.seal_unknown_claims(
            [inflight_rid]
        )
        inflight_status_before_release = (
            parent_inflight_store.lookup_reliable_status(
                inflight_rid
            )
        )
        inflight_maint = parent_inflight_store.maintenance(
            vacuum=True
        )
        inflight_status_after_maint = (
            parent_inflight_store.lookup_reliable_status(
                inflight_rid
            )
        )
        _touch(inflight_hold)
        try:
            out, err = inflight_proc.communicate(
                timeout=args.child_timeout
            )
            inflight_rc = int(inflight_proc.returncode)
        except subprocess.TimeoutExpired:
            inflight_proc.kill()
            out, err = inflight_proc.communicate()
            inflight_rc = -9
        try:
            active_procs.remove(inflight_proc)
        except ValueError:
            pass
        inflight_data = None
        if inflight_result.exists():
            inflight_data = json.loads(
                inflight_result.read_text(encoding="utf-8")
            )
        children.append(
            {
                "name": "inflight-child",
                "pid": inflight_proc.pid,
                "exit_code": inflight_rc,
                "stderr_tail": (err or "")[-200:],
                "stdout_tail": (out or "")[-200:],
            }
        )
        inflight_final_stats = (
            parent_inflight_store.stats()
        )
        inflight_final_record = (
            parent_inflight_store.lookup_record(
                inflight_rid
            )
        )
        inflight_final_status = (
            parent_inflight_store.lookup_reliable_status(
                inflight_rid
            )
        )
        inflight_effects_count = _effect_count(
            inflight_effects, inflight_rid
        )
        check(
            inflight_ready
            and inflight_started
            and inflight_stats_before["claim_rows"] == 1
            and inflight_status_before_release == "claimed"
            and seal_noarg == 0
            and seal_explicit == 0
            and inflight_status_after_maint == "claimed",
            "inflight.active_claim_blocks_bulk_and_explicit_seal",
            {
                "claim_rows": inflight_stats_before[
                    "claim_rows"
                ],
                "seal_noarg": seal_noarg,
                "seal_explicit": seal_explicit,
                "status_before_release": inflight_status_before_release,
                "status_after_maintenance": inflight_status_after_maint,
            },
        )
        check(
            inflight_maint["status"] == "ok"
            and inflight_maint["rows_before"] == 1
            and inflight_maint["rows_after"] == 1
            and inflight_maint["rows_preserved"] is True
            and inflight_maint["row_digest_before"]
            == inflight_maint["row_digest_after"],
            "inflight.maintenance_preserves_active_claim",
            {
                "status": inflight_maint.get("status"),
                "rows_before": inflight_maint.get(
                    "rows_before"
                ),
                "rows_after": inflight_maint.get("rows_after"),
                "reclaimed_pages": inflight_maint.get(
                    "reclaimed_pages"
                ),
            },
        )
        check(
            inflight_rc == 0
            and isinstance(inflight_data, dict)
            and inflight_data.get("code") == "OK"
            and inflight_data.get("status") == "ok"
            and inflight_effects_count == 1
            and inflight_final_status == "terminal_summary"
            and inflight_final_record is not None
            and inflight_final_record.receipt_code == "OK"
            and inflight_final_stats["claim_rows"] == 0
            and inflight_final_stats["terminal_rows"] == 1
            and inflight_final_stats["row_count"] == 1,
            "inflight.active_handler_finishes_normally_once",
            {
                "exit_code": inflight_rc,
                "code": inflight_data.get("code")
                if isinstance(inflight_data, dict)
                else None,
                "effects": inflight_effects_count,
                "final_status": inflight_final_status,
            },
        )
        phase_data["inflight_maintenance_and_seal"] = {
            "child": {
                "pid": inflight_proc.pid,
                "exit_code": inflight_rc,
            },
            "claim_rows_active": inflight_stats_before[
                "claim_rows"
            ],
            "seal_noarg": seal_noarg,
            "seal_explicit": seal_explicit,
            "status_before_release": inflight_status_before_release,
            "status_after_maintenance": inflight_status_after_maint,
            "maintenance": {
                "status": inflight_maint.get("status"),
                "rows_before": inflight_maint.get(
                    "rows_before"
                ),
                "rows_after": inflight_maint.get("rows_after"),
                "rows_preserved": inflight_maint.get(
                    "rows_preserved"
                ),
                "reclaimed_pages": inflight_maint.get(
                    "reclaimed_pages"
                ),
                "reclaimed_bytes": inflight_maint.get(
                    "reclaimed_bytes"
                ),
            },
            "final": {
                "status": inflight_final_status,
                "effects": inflight_effects_count,
                "row_count": inflight_final_stats[
                    "row_count"
                ],
                "claim_rows": inflight_final_stats[
                    "claim_rows"
                ],
                "terminal_rows": inflight_final_stats[
                    "terminal_rows"
                ],
                "page_count": inflight_final_stats[
                    "page_count"
                ],
                "file_bytes": inflight_final_stats[
                    "file_bytes"
                ],
            },
        }

        # ------------------------------------------------------------------
        # Phase 3: synthetic crash points (cold-only + dual store modes).
        # ------------------------------------------------------------------
        current_phase = "synthetic_crash_recovery"
        crash_points = (
            ("before_handler", 0),
            ("before_terminal_write", 1),
            ("after_terminal_write", 1),
        )
        crash_phase: dict[str, Any] = {}
        for dual in (False, True):
            mode_name = "dual_store" if dual else "cold_only"
            mode_results: dict[str, Any] = {}
            for crash_step, expected_effects in crash_points:
                label = f"{mode_name}.{crash_step}"
                cdir = run_root / f"crash-{mode_name}-{crash_step}"
                cdir.mkdir(mode=0o700)
                cstore = cdir / "history.sqlite3"
                csql = cdir / "store.sqlite3"
                ceffects = cdir / "effects"
                crid = f"crash-{mode_name}-{crash_step}"
                crash_result = cdir / "crash-result.json"
                rc, data, _, _ = child_run(
                    [
                        "crash",
                        str(cstore),
                        str(csql) if dual else "",
                        "64",
                        crid,
                        str(ceffects),
                        str(crash_result),
                        crash_step,
                        "dual" if dual else "cold",
                    ],
                    f"crash-{label}",
                    result_file=crash_result,
                )
                crash_effects = _effect_count(ceffects, crid)
                store_after_crash = tr.SqliteHistoryStore(
                    str(cstore),
                    page_size=PAGE_SIZE,
                    max_pages=64,
                    reliable_history=True,
                )
                after_stats = store_after_crash.stats()
                durable_status_after_crash = (
                    store_after_crash.lookup_reliable_status(
                        crid
                    )
                )
                sql_stats = None
                host_phase = None
                if dual:
                    sql_store = tr.SqliteStore(
                        str(csql),
                        page_size=PAGE_SIZE,
                        max_pages=64,
                    )
                    sql_stats = sql_store.capacity_stats()
                    stored = sql_store.lookup_invocation(crid)
                    host_phase = (
                        stored.phase if stored is not None else None
                    )
                inspect_result = cdir / "inspect.json"
                inspect_rc, inspect_data, _, _ = child_run(
                    [
                        "inspect",
                        str(cstore),
                        str(csql) if dual else "",
                        crid,
                        str(ceffects),
                        str(inspect_result),
                    ],
                    f"inspect-{label}",
                    result_file=inspect_result,
                )
                inspect_effects = (
                    inspect_data.get("effect_count")
                    if isinstance(inspect_data, dict)
                    else None
                )
                if crash_step == "after_terminal_write":
                    expected_query_state = "terminal"
                    expected_query_code = "OK"
                    expected_invoke_status = (
                        "terminal_summary"
                    )
                    expected_invoke_code = "OK"
                elif crash_step == "before_terminal_write":
                    expected_query_state = "unknown"
                    expected_query_code = "OUTCOME_UNKNOWN"
                    expected_invoke_code = "OUTCOME_UNKNOWN"
                    expected_invoke_status = (
                        "unknown"
                    )
                else:
                    expected_query_state = "unknown"
                    expected_query_code = "OUTCOME_UNKNOWN"
                    expected_invoke_code = "OUTCOME_UNKNOWN"
                    expected_invoke_status = (
                        "unknown"
                    )
                if crash_step == "after_terminal_write":
                    expected_after_claim = 0
                    expected_after_terminal = 1
                    expected_durable_status = (
                        "terminal_summary"
                    )
                else:
                    expected_after_claim = 1
                    expected_after_terminal = 0
                    expected_durable_status = "claimed"
                check(
                    rc == CRASH_EXIT
                    and crash_effects == expected_effects
                    and after_stats["claim_rows"]
                    == expected_after_claim
                    and after_stats["terminal_rows"]
                    == expected_after_terminal
                    and after_stats["row_count"] == 1
                    and durable_status_after_crash
                    == expected_durable_status,
                    f"crash.{label}.persisted_expected_state",
                    {
                        "exit_code": rc,
                        "effects": crash_effects,
                        "claim_rows": after_stats["claim_rows"],
                        "terminal_rows": after_stats[
                            "terminal_rows"
                        ],
                        "row_count": after_stats["row_count"],
                        "durable_status": durable_status_after_crash,
                    },
                )
                if dual:
                    check(
                        host_phase
                        == (
                            "terminal"
                            if crash_step
                            == "after_terminal_write"
                            else "claimed"
                        ),
                        f"crash.{label}.sqlite_host_expected_phase",
                        {
                            "host_phase": host_phase,
                            "claim_rows": after_stats[
                                "claim_rows"
                            ],
                        },
                    )
                check(
                    inspect_rc == 0
                    and isinstance(inspect_data, dict)
                    and inspect_data["query_before"]["state"]
                    == expected_query_state
                    and inspect_data["query_before"]["code"]
                    == expected_query_code
                    and inspect_data["invoke_status"]
                    == expected_invoke_status
                    and inspect_data["invoke_code"]
                    == expected_invoke_code
                    and inspect_effects == expected_effects,
                    f"crash.{label}.restart_no_reexecution",
                    {
                        "exit_code": inspect_rc,
                        "query_before": inspect_data.get(
                            "query_before"
                        )
                        if isinstance(inspect_data, dict)
                        else None,
                        "invoke_status": inspect_data.get(
                            "invoke_status"
                        )
                        if isinstance(inspect_data, dict)
                        else None,
                        "invoke_code": inspect_data.get(
                            "invoke_code"
                        )
                        if isinstance(inspect_data, dict)
                        else None,
                        "effect_count": inspect_effects,
                    },
                )
                sealed = 0
                seal_noarg = store_after_crash.seal_unknown_claims()
                if crash_step != "after_terminal_write":
                    sealed = store_after_crash.seal_unknown_claims(
                        [crid]
                    )
                    post_seal = store_after_crash.stats()
                    sealed_check = (
                        seal_noarg == 0
                        and sealed == 1
                        and post_seal["claim_rows"] == 0
                        and post_seal["unknown_rows"] == 1
                        and store_after_crash.lookup_reliable_status(
                            crid
                        )
                        == "unknown"
                    )
                else:
                    post_seal = after_stats
                    sealed_check = (
                        seal_noarg == 0
                        and sealed == 0
                        and store_after_crash.lookup_reliable_status(
                            crid
                        )
                        == "terminal_summary"
                    )
                check(
                    sealed_check,
                    f"crash.{label}.safe_unknown_recovery",
                    {
                        "seal_noarg": seal_noarg,
                        "sealed": sealed,
                        "claim_rows": post_seal.get("claim_rows"),
                        "unknown_rows": post_seal.get(
                            "unknown_rows"
                        ),
                    },
                )
                # After sealing/recovery, retry still must not execute.
                retry_result = cdir / "retry.json"
                retry_rc, retry_data, _, _ = child_run(
                    [
                        "inspect",
                        str(cstore),
                        str(csql) if dual else "",
                        crid,
                        str(ceffects),
                        str(retry_result),
                    ],
                    f"retry-{label}",
                    result_file=retry_result,
                )
                retry_code = (
                    retry_data.get("invoke_code")
                    if isinstance(retry_data, dict)
                    else None
                )
                check(
                    retry_rc == 0
                    and isinstance(retry_data, dict)
                    and retry_data["query_before"]["state"]
                    == (
                        "terminal"
                        if crash_step
                        == "after_terminal_write"
                        else "unknown"
                    )
                    and retry_code == expected_invoke_code
                    and retry_data.get("effect_count")
                    == expected_effects,
                    f"crash.{label}.post_recovery_retry_no_reexecution",
                    {
                        "exit_code": retry_rc,
                        "invoke_code": retry_code,
                        "effect_count": retry_data.get(
                            "effect_count"
                        )
                        if isinstance(retry_data, dict)
                        else None,
                    },
                )
                maint = None
                post_vacuum_db = None
                if crash_step != "after_terminal_write":
                    maint = store_after_crash.maintenance(
                        vacuum=True
                    )
                    post_vacuum_store = store_after_crash.stats()
                    post_vacuum_db = {
                        "row_count": post_vacuum_store[
                            "row_count"
                        ],
                        "claim_rows": post_vacuum_store[
                            "claim_rows"
                        ],
                        "unknown_rows": post_vacuum_store[
                            "unknown_rows"
                        ],
                        "page_count": post_vacuum_store[
                            "page_count"
                        ],
                        "file_bytes": post_vacuum_store[
                            "file_bytes"
                        ],
                        "can_accept_new": post_vacuum_store[
                            "can_accept_new"
                        ],
                    }
                    check(
                        maint["rows_preserved"] is True
                        and maint["rows_after"] == 1
                        and maint["status"] == "ok"
                        and maint["row_digest_before"]
                        == maint["row_digest_after"],
                        f"crash.{label}.maintenance_preserves_unknown",
                        {
                            "rows": maint["rows_after"],
                            "status": maint["status"],
                            "reclaimed_pages": maint[
                                "reclaimed_pages"
                            ],
                        },
                    )
                mode_results[crash_step] = {
                    "crash_child_exit": rc,
                    "effects_before_restart": crash_effects,
                    "durable_status_after_crash": durable_status_after_crash,
                    "db_after_crash": {
                        "row_count": after_stats["row_count"],
                        "claim_rows": after_stats["claim_rows"],
                        "terminal_rows": after_stats[
                            "terminal_rows"
                        ],
                        "unknown_rows": after_stats[
                            "unknown_rows"
                        ],
                        "page_count": after_stats["page_count"],
                        "file_bytes": after_stats["file_bytes"],
                        "can_accept_new": after_stats[
                            "can_accept_new"
                        ],
                    },
                    "sqlite_host_phase": host_phase,
                    "sqlite_stats": sql_stats,
                    "restart_inspect": {
                        "exit_code": inspect_rc,
                        "query_before": inspect_data.get(
                            "query_before"
                        )
                        if isinstance(inspect_data, dict)
                        else None,
                        "invoke_status": inspect_data.get(
                            "invoke_status"
                        )
                        if isinstance(inspect_data, dict)
                        else None,
                        "invoke_code": inspect_data.get(
                            "invoke_code"
                        )
                        if isinstance(inspect_data, dict)
                        else None,
                        "effect_count": inspect_effects,
                    },
                    "recovery": {
                        "sealed_unknown": sealed,
                        "post_recovery_status": store_after_crash.lookup_reliable_status(
                            crid
                        ),
                        "post_recovery_db": {
                            "row_count": post_seal.get(
                                "row_count"
                            ),
                            "claim_rows": post_seal.get(
                                "claim_rows"
                            ),
                            "unknown_rows": post_seal.get(
                                "unknown_rows"
                            ),
                            "page_count": post_seal.get(
                                "page_count"
                            ),
                            "file_bytes": post_seal.get(
                                "file_bytes"
                            ),
                        },
                        "retry_invoke_code": retry_code,
                        "retry_effect_count": (
                            retry_data.get("effect_count")
                            if isinstance(retry_data, dict)
                            else None
                        ),
                        "post_vacuum_db": post_vacuum_db,
                        "maintenance": (
                            {
                                "status": maint["status"],
                                "rows_before": maint[
                                    "rows_before"
                                ],
                                "rows_after": maint["rows_after"],
                                "rows_preserved": maint[
                                    "rows_preserved"
                                ],
                                "reclaimed_pages": maint[
                                    "reclaimed_pages"
                                ],
                                "reclaimed_bytes": maint[
                                    "reclaimed_bytes"
                                ],
                                "page_count_after": (
                                    post_vacuum_db["page_count"]
                                    if post_vacuum_db
                                    else None
                                ),
                                "file_bytes_after": (
                                    post_vacuum_db["file_bytes"]
                                    if post_vacuum_db
                                    else None
                                ),
                            }
                            if maint is not None
                            else None
                        ),
                    },
                }
            crash_phase[mode_name] = mode_results
        phase_data["synthetic_crash_recovery"] = crash_phase

        # ------------------------------------------------------------------
        # Phase 5: dual-store intermediate crash windows with Runtime,
        # Manager and Core query-path verification across two restarts.
        # ------------------------------------------------------------------
        current_phase = "dual_intermediate_windows"
        dual_windows: dict[str, Any] = {}
        window_specs = (
            (
                "runtime.cold_claim_before_sqlite_claim",
                "runtime",
                "after_cold_claim_before_sqlite_claim",
                0,
            ),
            (
                "runtime.sqlite_finish_before_cold_finish",
                "runtime",
                "after_sqlite_terminal_before_cold_finish",
                1,
            ),
            (
                "manager.cold_claim_before_sqlite_claim",
                "manager",
                "after_cold_claim_before_sqlite_claim",
                0,
            ),
            (
                "manager.sqlite_finish_before_cold_finish",
                "manager",
                "after_sqlite_terminal_before_cold_finish",
                1,
            ),
        )
        for w_index, (
            window_name,
            path_kind,
            crash_step,
            expected_effects,
        ) in enumerate(window_specs):
            wdir = run_root / f"dw{w_index}"
            wdir.mkdir(mode=0o700)
            wstore = wdir / "history.sqlite3"
            wsql = wdir / "store.sqlite3"
            weffects = wdir / "effects"
            if path_kind == "manager":
                scope = f"dual-scope-{w_index}"
                op = f"dual-op-{w_index}"
                call = f"dual-call-{w_index}"
                wrid = tr.derive_core_request_id(
                    scope, op, call
                )
            else:
                scope = op = call = ""
                wrid = f"dual-runtime-window-{w_index}"
            crash_result = wdir / "crash.json"
            if path_kind == "manager":
                crash_args = [
                    "crash_manager",
                    str(wstore),
                    str(wsql),
                    "64",
                    wrid,
                    str(weffects),
                    str(crash_result),
                    crash_step,
                ]
            else:
                crash_args = [
                    "crash",
                    str(wstore),
                    str(wsql),
                    "64",
                    wrid,
                    str(weffects),
                    str(crash_result),
                    crash_step,
                    "dual",
                ]
            child_slice_start = len(children)
            crash_rc, _, _, _ = child_run(
                crash_args,
                f"dual-crash-{window_name}",
                result_file=crash_result,
            )
            crash_effects = _effect_count(
                weffects, wrid
            )
            cold_store = tr.SqliteHistoryStore(
                str(wstore),
                page_size=PAGE_SIZE,
                max_pages=64,
                reliable_history=True,
                busy_timeout_s=8.0,
            )
            sql_store = tr.SqliteStore(
                str(wsql),
                page_size=PAGE_SIZE,
                max_pages=64,
                busy_timeout_s=8.0,
            )
            after_cold = cold_store.stats()
            durable_after = (
                cold_store.lookup_reliable_status(wrid)
            )
            host_projection = (
                sql_store.lookup_invocation(wrid)
            )
            host_phase_after = getattr(
                host_projection, "phase", None
            )
            host_outcome_after = getattr(
                host_projection, "outcome_code", None
            )
            conservative = (
                crash_step
                == "after_sqlite_terminal_before_cold_finish"
            )
            expected_host_phase = (
                "terminal" if conservative else None
            )
            check(
                crash_rc == CRASH_EXIT
                and crash_effects == expected_effects
                and durable_after == "claimed"
                and after_cold["row_count"] == 1
                and after_cold["claim_rows"] == 1
                and host_phase_after == expected_host_phase
                and (
                    not conservative
                    or host_outcome_after == "OK"
                ),
                f"dual_window.{window_name}.crash_state",
                {
                    "exit_code": crash_rc,
                    "effects": crash_effects,
                    "durable_status": durable_after,
                    "host_phase": host_phase_after,
                    "host_outcome": host_outcome_after,
                    "claim_rows": after_cold["claim_rows"],
                    "row_count": after_cold["row_count"],
                },
            )

            def _window_inspect(
                inspect_path: Path,
                label: str,
                socket_name: str,
            ) -> tuple[int, dict[str, Any] | None]:
                inspect_args = [
                    "inspect",
                    str(wstore),
                    str(wsql),
                    wrid,
                    str(weffects),
                    str(inspect_path),
                ]
                if path_kind == "manager":
                    inspect_args.extend(
                        [
                            str(run_root / socket_name),
                            scope,
                            op,
                            call,
                        ]
                    )
                rc, data, _, _ = child_run(
                    inspect_args,
                    label,
                    result_file=inspect_path,
                )
                return rc, data

            inspect1_result = wdir / "inspect1.json"
            i1_rc, i1_data = _window_inspect(
                inspect1_result,
                f"dual-inspect1-{window_name}",
                f"d{w_index}.sock",
            )
            i1_effects = (
                i1_data.get("effect_count")
                if isinstance(i1_data, dict)
                else None
            )
            if conservative:
                runtime_ok = (
                    isinstance(i1_data, dict)
                    and i1_data["query_before"]["state"]
                    == "storage_error"
                    and i1_data["query_before"]["code"]
                    == "STORE_UNTRUSTED"
                    and i1_data["invoke_code"]
                    == "STORE_UNTRUSTED"
                    and i1_data["conflict_code"]
                    == "STORE_UNTRUSTED"
                )
            else:
                runtime_ok = (
                    isinstance(i1_data, dict)
                    and i1_data["query_before"]["state"]
                    == "unknown"
                    and i1_data["query_before"]["code"]
                    == "OUTCOME_UNKNOWN"
                    and i1_data["invoke_status"]
                    == "unknown"
                    and i1_data["invoke_code"]
                    == "OUTCOME_UNKNOWN"
                    and i1_data["conflict_code"]
                    == "REQUEST_CONFLICT"
                )
            manager_ok = True
            core_ok = True
            if isinstance(i1_data, dict):
                manager_view = i1_data.get(
                    "manager_query", {}
                )
                if path_kind == "manager":
                    if conservative:
                        manager_ok = (
                            manager_view.get("state")
                            == "storage_error"
                            and manager_view.get("code")
                            == "STORE_UNTRUSTED"
                            and manager_view.get(
                                "receipt_present"
                            )
                            is False
                        )
                    else:
                        manager_ok = (
                            manager_view.get("state")
                            == "terminal"
                            and manager_view.get("status")
                            == "unknown"
                            and manager_view.get("code")
                            == "OUTCOME_UNKNOWN"
                            and manager_view.get(
                                "cold_history"
                            )
                            is True
                            and manager_view.get(
                                "receipt_result_present"
                            )
                            is False
                        )
                else:
                    manager_ok = not (
                        manager_view.get("state")
                        == "terminal"
                        and manager_view.get("code")
                        == "OK"
                    )
                core_view = i1_data.get("core_query")
                if path_kind == "manager":
                    if conservative:
                        core_ok = (
                            isinstance(core_view, dict)
                            and core_view.get("state")
                            == "storage_error"
                            and core_view.get("code")
                            == "STORE_UNTRUSTED"
                            and core_view.get("evidence")
                            == "none"
                            and core_view.get(
                                "receipt_present"
                            )
                            is False
                            and core_view.get(
                                "receipt_result_present"
                            )
                            is False
                        )
                    else:
                        core_ok = (
                            isinstance(core_view, dict)
                            and core_view.get("state")
                            == "unknown"
                            and core_view.get("code")
                            == "OUTCOME_UNKNOWN"
                            and core_view.get("evidence")
                            == "persistent_unknown"
                            and core_view.get(
                                "receipt_present"
                            )
                            is False
                            and core_view.get(
                                "receipt_result_present"
                            )
                            is False
                        )
                else:
                    core_ok = core_view is None
            check(
                i1_rc == 0
                and isinstance(i1_data, dict)
                and i1_effects == expected_effects
                and i1_data.get(
                    "invoke_result_present"
                )
                is False
                and i1_data.get(
                    "conflict_result_present"
                )
                is False
                and i1_data.get("durable_status")
                == "claimed"
                and runtime_ok
                and manager_ok
                and core_ok,
                f"dual_window.{window_name}.restart_query_paths_conservative",
                {
                    "exit_code": i1_rc,
                    "effects": i1_effects,
                    "runtime": (
                        {
                            "query": i1_data.get(
                                "query_before"
                            ),
                            "invoke_status": i1_data.get(
                                "invoke_status"
                            ),
                            "invoke_code": i1_data.get(
                                "invoke_code"
                            ),
                            "conflict_code": i1_data.get(
                                "conflict_code"
                            ),
                        }
                        if isinstance(i1_data, dict)
                        else None
                    ),
                    "manager": i1_data.get("manager_query")
                    if isinstance(i1_data, dict)
                    else None,
                    "core": i1_data.get("core_query")
                    if isinstance(i1_data, dict)
                    else None,
                },
            )
            cold_maint = cold_store.maintenance(
                vacuum=True
            )
            sql_maint = sql_store.maintenance(
                vacuum=True
            )
            host_after_maint = (
                sql_store.lookup_invocation(wrid)
            )
            check(
                cold_maint["status"] == "ok"
                and cold_maint["rows_preserved"] is True
                and cold_maint["rows_before"] == 1
                and cold_maint["rows_after"] == 1
                and cold_maint["row_digest_before"]
                == cold_maint["row_digest_after"]
                and cold_store.lookup_reliable_status(wrid)
                == "claimed"
                and sql_maint["status"] == "ok"
                and sql_maint["rows_preserved"] is True
                and sql_maint["rows_after"]
                == (1 if conservative else 0)
                and sql_maint["row_digest_before"]
                == sql_maint["row_digest_after"]
                and (
                    getattr(host_after_maint, "phase", None)
                    == expected_host_phase
                ),
                f"dual_window.{window_name}.maintenance_preserves_state",
                {
                    "cold": {
                        "status": cold_maint.get("status"),
                        "rows_before": cold_maint.get(
                            "rows_before"
                        ),
                        "rows_after": cold_maint.get(
                            "rows_after"
                        ),
                        "rows_preserved": cold_maint.get(
                            "rows_preserved"
                        ),
                        "reclaimed_pages": cold_maint.get(
                            "reclaimed_pages"
                        ),
                    },
                    "sqlite": {
                        "status": sql_maint.get("status"),
                        "rows_before": sql_maint.get(
                            "rows_before"
                        ),
                        "rows_after": sql_maint.get(
                            "rows_after"
                        ),
                        "rows_preserved": sql_maint.get(
                            "rows_preserved"
                        ),
                        "reclaimed_pages": sql_maint.get(
                            "reclaimed_pages"
                        ),
                    },
                },
            )
            inspect2_result = wdir / "inspect2.json"
            i2_rc, i2_data = _window_inspect(
                inspect2_result,
                f"dual-inspect2-{window_name}",
                f"e{w_index}.sock",
            )
            i2_effects = (
                i2_data.get("effect_count")
                if isinstance(i2_data, dict)
                else None
            )
            i2_invoke_code = (
                i2_data.get("invoke_code")
                if isinstance(i2_data, dict)
                else None
            )
            i2_query = (
                i2_data.get("query_before")
                if isinstance(i2_data, dict)
                else None
            )
            check(
                i2_rc == 0
                and isinstance(i2_data, dict)
                and i2_effects == expected_effects
                and i2_invoke_code
                == (
                    "STORE_UNTRUSTED"
                    if conservative
                    else "OUTCOME_UNKNOWN"
                )
                and i2_query is not None
                and i2_query.get("state")
                == (
                    "storage_error"
                    if conservative
                    else "unknown"
                )
                and i2_query.get("code")
                == (
                    "STORE_UNTRUSTED"
                    if conservative
                    else "OUTCOME_UNKNOWN"
                )
                and i2_data.get("durable_status")
                == "claimed",
                f"dual_window.{window_name}.second_restart_no_reexecution",
                {
                    "exit_code": i2_rc,
                    "effects": i2_effects,
                    "invoke_code": i2_invoke_code,
                    "query": i2_query,
                },
            )
            dual_windows[window_name] = {
                "execution_path": path_kind,
                "crash_step": crash_step,
                "children": [
                    {
                        "name": child["name"],
                        "pid": child["pid"],
                        "exit_code": child["exit_code"],
                    }
                    for child in children[
                        child_slice_start:
                    ]
                ],
                "crash": {
                    "exit_code": crash_rc,
                    "effects": crash_effects,
                    "durable_status_after": durable_after,
                    "host_phase_after": host_phase_after,
                    "host_outcome_after": host_outcome_after,
                    "db": {
                        "row_count": after_cold[
                            "row_count"
                        ],
                        "claim_rows": after_cold[
                            "claim_rows"
                        ],
                        "terminal_rows": after_cold[
                            "terminal_rows"
                        ],
                        "page_count": after_cold[
                            "page_count"
                        ],
                        "file_bytes": after_cold[
                            "file_bytes"
                        ],
                    },
                },
                "inspect_first": {
                    "exit_code": i1_rc,
                    "query_before": i1_data.get(
                        "query_before"
                    )
                    if isinstance(i1_data, dict)
                    else None,
                    "manager_query": i1_data.get(
                        "manager_query"
                    )
                    if isinstance(i1_data, dict)
                    else None,
                    "core_query": i1_data.get(
                        "core_query"
                    )
                    if isinstance(i1_data, dict)
                    else None,
                    "invoke_status": i1_data.get(
                        "invoke_status"
                    )
                    if isinstance(i1_data, dict)
                    else None,
                    "invoke_code": i1_data.get(
                        "invoke_code"
                    )
                    if isinstance(i1_data, dict)
                    else None,
                    "conflict_code": i1_data.get(
                        "conflict_code"
                    )
                    if isinstance(i1_data, dict)
                    else None,
                    "effect_count": i1_effects,
                },
                "maintenance": {
                    "cold_status": cold_maint.get(
                        "status"
                    ),
                    "cold_rows_after": cold_maint.get(
                        "rows_after"
                    ),
                    "cold_rows_preserved": cold_maint.get(
                        "rows_preserved"
                    ),
                    "cold_reclaimed_pages": cold_maint.get(
                        "reclaimed_pages"
                    ),
                    "cold_reclaimed_bytes": cold_maint.get(
                        "reclaimed_bytes"
                    ),
                    "sqlite_status": sql_maint.get(
                        "status"
                    ),
                    "sqlite_rows_before": sql_maint.get(
                        "rows_before"
                    ),
                    "sqlite_rows_after": sql_maint.get(
                        "rows_after"
                    ),
                    "sqlite_rows_preserved": sql_maint.get(
                        "rows_preserved"
                    ),
                },
                "inspect_second": {
                    "exit_code": i2_rc,
                    "query_before": i2_query,
                    "invoke_code": i2_invoke_code,
                    "effect_count": i2_effects,
                    "durable_status": i2_data.get(
                        "durable_status"
                    )
                    if isinstance(i2_data, dict)
                    else None,
                },
            }
        phase_data["dual_intermediate_windows"] = dual_windows

    except BaseException as exc:
        failed_checks.append(f"exception:{current_phase}")
        cleanup_errors.append(
            f"exception:{current_phase}:{type(exc).__name__}:{exc}"
        )
        phase_data.setdefault("failure", {})[
            "phase"
        ] = current_phase
        phase_data["failure"]["error"] = (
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
                lingering.append(proc.pid)
        for pid in lingering:
            cleanup_errors.append(f"lingering_child:{pid}")
        temp_removed = False
        try:
            shutil.rmtree(run_root)
            temp_removed = not run_root.exists()
        except OSError as exc:
            cleanup_errors.append(
                f"temp_cleanup:{type(exc).__name__}:{exc}"
            )
    check(
        temp_removed
        and not lingering
        and not cleanup_errors,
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
        "tool": "reliable_history_acceptance",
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
                    "exception": phase_data.get("failure"),
                    "failed_checks": failed_checks,
                }
            ),
        },
        "parameters": {
            "contenders": args.contenders,
            "quota_contenders": args.quota_contenders,
            "quota_max_pages": args.quota_max_pages,
            "child_timeout_s": args.child_timeout,
            "page_size": PAGE_SIZE,
        },
        "environment": {
            "python": sys.version.split()[0],
            "executable_kind": "local_synthetic_subprocess",
        },
        "phases": phase_data,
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
        output_path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(output_path, evidence)
    except OSError as exc:
        print(f"cannot write evidence: {exc}", file=sys.stderr)
        return 2
    if status == "passed":
        print(
            "reliable_history_acceptance: passed "
            f"checks={evidence['checks_passed']} "
            f"elapsed={evidence['elapsed_s']:.3f}s "
            f"evidence={output_path}"
        )
        return 0
    print(
        "reliable_history_acceptance: failed "
        f"checks={evidence['checks_passed']}/{evidence['checks_total']} "
        f"failed={failed_checks} evidence={output_path}",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
