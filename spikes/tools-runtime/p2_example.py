"""Local synthetic example for P2 process execution backend."""

from __future__ import annotations

import json
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from tools_runtime import (
    AsyncTaskManager,
    Authorization,
    ParamSpec,
    PluginSpec,
    ProcessExecutor,
    ProcessPluginSpec,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
)

ROOT = Path(__file__).resolve().parent


def _plain(value: Any) -> Any:
    if hasattr(value, "to_dict"):
        return _plain(value.to_dict())
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _show(label: str, value: Any) -> None:
    print(
        f"{label}: "
        f"{json.dumps(_plain(value), ensure_ascii=False, sort_keys=True)}"
    )


class _ControlledRuntimeClock:
    """Freeze runtime._monotonic until the synthetic child signals ready."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = 0.0
        self._real_origin: float | None = None
        self._patch: Any = None

    def __enter__(self) -> "_ControlledRuntimeClock":
        from unittest import mock

        import tools_runtime.runtime as runtime_module

        self._patch = mock.patch.object(
            runtime_module, "_monotonic", self.now
        )
        self._patch.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._patch is not None:
            self._patch.stop()
            self._patch = None

    def now(self) -> float:
        with self._lock:
            if self._real_origin is None:
                return self._value
            return self._value + (time.monotonic() - self._real_origin)

    def release(self, advance_s: float = 1.0) -> None:
        with self._lock:
            if self._real_origin is not None:
                return
            self._value += advance_s
            self._real_origin = time.monotonic()


def _wait_trace_count(
    path: Path, count: int, *, timeout: float = 3.0
) -> list[str]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            lines = []
        if len(lines) >= count:
            return lines
        time.sleep(0.01)
    raise RuntimeError(f"synthetic child did not write readiness trace {count}")


def _trace_lines(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def main() -> int:
    executor = ProcessExecutor(
        max_processes=2,
        max_input_bytes=4096,
        max_output_bytes=4096,
        max_stderr_bytes=512,
        terminate_grace_s=0.05,
        close_timeout_s=2.0,
    )
    trace_dir = tempfile.TemporaryDirectory(prefix="p2-example-")
    trace_path = Path(trace_dir.name) / "trace.txt"
    manager = None
    try:
        raw_handler = executor.bind_plugin(
            ProcessPluginSpec(
                name="example",
                module="process_example_plugin",
                handler="handler",
                search_paths=(str(ROOT),),
            )
        )

        def host_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            injected = dict(arguments)
            injected["_host_trace_path"] = str(trace_path)
            return raw_handler(injected, context)

        runtime = ToolRuntime(cleanup_grace_s=0.5)
        runtime.register_plugin(
            PluginSpec(
                plugin_id="p2.demo",
                tools=(
                    ToolSpec(
                        tool_id="p2.echo",
                        description="Process-backed synthetic echo.",
                        parameters={
                            "text": ParamSpec("string", required=False),
                            "mode": ParamSpec("string", required=False),
                        },
                        permissions=frozenset({"p2.run"}),
                        handler=host_handler,
                        default_timeout_s=2.0,
                    ),
                ),
            )
        )
        runtime.start_plugin("p2.demo")
        auth = Authorization.of("p2.run")

        echoed = runtime.invoke(
            ToolRequest("p2-echo-1", "p2.echo", {"text": "hello"}),
            auth,
        )
        _show("echo_ok", echoed)
        duplicate = runtime.invoke(
            ToolRequest("p2-echo-1", "p2.echo", {"text": "hello"}),
            auth,
        )
        _show(
            "duplicate_no_replay",
            {
                "same_receipt": duplicate.to_dict() == echoed.to_dict(),
                "stats": executor.stats(),
            },
        )

        catalog_fields = sorted(
            runtime.list_tools(auth)[0]["parameters"]["fields"]
        )
        if catalog_fields != ["mode", "text"]:
            raise RuntimeError(
                f"unexpected exposed tool fields: {catalog_fields}"
            )
        forged_trace_path = Path(trace_dir.name) / "forged.log"
        started_before_forged = executor.stats().started
        forged = runtime.invoke(
            ToolRequest(
                "p2-forged-trace",
                "p2.echo",
                {
                    "mode": "hold",
                    "trace_path": str(forged_trace_path),
                },
            ),
            auth,
        )
        _show("forged_trace_path_rejected", forged)
        if (
            (forged.status, forged.code)
            != ("invalid", "INVALID_ARGUMENTS")
            or executor.stats().started != started_before_forged
            or forged_trace_path.exists()
        ):
            raise RuntimeError(
                "forged trace_path was not rejected with zero execution"
            )

        timeout_trace_line = len(_trace_lines(trace_path)) + 1
        with _ControlledRuntimeClock() as clock:
            holder: dict[str, Any] = {}

            def invoke_timeout() -> None:
                try:
                    holder["receipt"] = runtime.invoke(
                        ToolRequest(
                            "p2-timeout",
                            "p2.echo",
                            {"mode": "hold"},
                        ),
                        auth,
                        timeout_s=0.15,
                    )
                except BaseException as exc:
                    holder["error"] = exc

            timeout_thread = threading.Thread(target=invoke_timeout)
            timeout_thread.start()
            lines = _wait_trace_count(trace_path, timeout_trace_line)
            if not lines[-1].endswith(" hold"):
                raise RuntimeError(
                    f"timeout child trace not ready: {lines[-1]}"
                )
            clock.release(advance_s=1.0)
            timeout_thread.join(3.0)
            if timeout_thread.is_alive():
                raise RuntimeError("timeout invoke thread did not finish")
            if "error" in holder:
                raise holder["error"]
            timed_out = holder["receipt"]
        _show("timeout_force_killed", timed_out)
        _show("after_timeout_stats", executor.stats())
        recovered = runtime.invoke(
            ToolRequest("p2-recover", "p2.echo", {"text": "slot recovered"}),
            auth,
        )
        _show("slot_recovered", recovered)

        manager = AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=1.0,
        )
        cancel_trace_line = len(_trace_lines(trace_path)) + 1
        submitted = manager.submit_task(
            ToolRequest(
                "p2-cancel",
                "p2.echo",
                {"mode": "hold"},
            ),
            auth,
        )
        _show("async_submitted", submitted)
        lines = _wait_trace_count(trace_path, cancel_trace_line)
        if not lines[-1].endswith(" hold"):
            raise RuntimeError(
                f"async cancel child trace not ready: {lines[-1]}"
            )
        _show(
            "async_cancel",
            manager.cancel_task("p2-cancel", "p2.echo", auth),
        )
        cancelled = manager.wait_task(
            "p2-cancel", "p2.echo", auth, timeout_s=3.0
        )
        _show(
            "async_cancelled",
            {
                "state": cancelled.state,
                "code": cancelled.code,
                "stats": executor.stats(),
            },
        )
        _show("manager_shutdown", manager.shutdown(timeout_s=1.0))
        manager = None

        crashed = runtime.invoke(
            ToolRequest("p2-crash", "p2.echo", {"mode": "crash"}),
            auth,
        )
        _show("crash_unknown", crashed)
        crashed_again = runtime.invoke(
            ToolRequest("p2-crash", "p2.echo", {"mode": "crash"}),
            auth,
        )
        _show(
            "crash_retry_no_replay",
            {
                "code": crashed_again.code,
                "result": crashed_again.result,
                "stats": executor.stats(),
            },
        )
        failed = runtime.invoke(
            ToolRequest("p2-fail", "p2.echo", {"mode": "fail"}),
            auth,
        )
        _show(
            "sanitized_failure",
            {
                "receipt": failed.to_dict(),
                "raw_stack_leaked": "EXAMPLE_RAW_STACK_DETAIL"
                in json.dumps(failed.to_dict()),
            },
        )
        _show("final_stats", executor.stats())
        _show("close_receipt", executor.close(timeout_s=1.0))
        _show("repeated_close", executor.close(timeout_s=1.0))
        return 0
    finally:
        if manager is not None:
            manager.shutdown(timeout_s=1.0)
        executor.close(timeout_s=1.0)
        trace_dir.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
