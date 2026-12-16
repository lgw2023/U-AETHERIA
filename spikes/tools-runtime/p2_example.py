"""Local synthetic example for P2 process execution backend."""

from __future__ import annotations

import json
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


def _wait_live_child(executor: ProcessExecutor) -> None:
    deadline = time.monotonic() + 2.0
    while executor.stats().live_children == 0:
        if time.monotonic() >= deadline:
            raise RuntimeError("synthetic child did not start")
        time.sleep(0.005)


def main() -> int:
    executor = ProcessExecutor(
        max_processes=2,
        max_input_bytes=4096,
        max_output_bytes=4096,
        max_stderr_bytes=512,
        terminate_grace_s=0.05,
        close_timeout_s=2.0,
    )
    manager = None
    try:
        handler = executor.bind_plugin(
            ProcessPluginSpec(
                name="example",
                module="process_example_plugin",
                handler="handler",
                search_paths=(str(ROOT),),
            )
        )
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
                        handler=handler,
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

        timed_out = runtime.invoke(
            ToolRequest("p2-timeout", "p2.echo", {"mode": "hold"}),
            auth,
            timeout_s=0.15,
        )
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
        submitted = manager.submit_task(
            ToolRequest("p2-cancel", "p2.echo", {"mode": "hold"}),
            auth,
        )
        _show("async_submitted", submitted)
        _wait_live_child(executor)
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


if __name__ == "__main__":
    raise SystemExit(main())
