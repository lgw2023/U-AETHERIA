"""Local synthetic Core <-> T service cross-process example."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    CoreHostBinding,
    LocalCoreService,
    ParamSpec,
    PluginSpec,
    ProcessExecutor,
    ProcessPluginSpec,
    SyntheticCore,
    ToolRuntime,
    ToolSpec,
)
import tools_runtime.local_ipc as local_ipc  # noqa: E402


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


def _count_lines(path: Path) -> int:
    try:
        return len(path.read_text(encoding="utf-8").splitlines())
    except FileNotFoundError:
        return 0


def _wait_terminal(
    core: SyntheticCore,
    operation: str,
    tool_call_id: str,
    *,
    wait_for_not_found: bool = False,
    timeout: float = 5.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = core.query_task(operation, tool_call_id)
        result = last.get("result")
        state = result.get("state") if isinstance(result, dict) else None
        if state in ("terminal", "unknown", "denied", "storage_error"):
            return last
        if state == "not_found" and not wait_for_not_found:
            return last
        time.sleep(0.02)
    raise RuntimeError(f"synthetic task did not settle: {last}")


def _core_child(socket_path: str, marker_path: str) -> int:
    operation = "core-example-op"
    core = SyntheticCore(
        socket_path,
        max_frame_bytes=65536,
        request_timeout_s=3.0,
    )
    try:
        listed = core.list_tools()
        echo_submit = core.submit_task(
            operation,
            "call-echo-1",
            "core.echo",
            {
                "mode": "echo",
                "text": "hello from synthetic Core",
            },
        )
        echo_done = _wait_terminal(core, operation, "call-echo-1")
        echo_again = core.query_task(operation, "call-echo-1")

        hold_submit = core.submit_task(
            operation,
            "call-hold-1",
            "core.echo",
            {"mode": "hold"},
        )
        deadline = time.monotonic() + 5.0
        while (
            _count_lines(Path(marker_path)) < 2
            and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        cancel_response = core.cancel_task(operation, "call-hold-1")
        hold_done = _wait_terminal(core, operation, "call-hold-1")

        core.close()
        core.reconnect()
        reconnected = core.query_task(operation, "call-echo-1")

        raw_socket = local_ipc.connect_unix_socket(
            socket_path, timeout_s=2.0
        )
        try:
            lost_frame = local_ipc.encode_json_payload(
                {
                    "version": 1,
                    "message_id": "core-example-lost-reply",
                    "method": "submit_task",
                    "operation": operation,
                    "tool_call_id": "call-lost-1",
                    "tool_id": "core.echo",
                    "arguments": {
                        "mode": "echo",
                        "text": "reply dropped on purpose",
                    },
                },
                max_bytes=65536,
            )
            local_ipc.send_frame(
                raw_socket, lost_frame, timeout_s=2.0
            )
        finally:
            raw_socket.close()
        lost_done = _wait_terminal(
            core, operation, "call-lost-1", wait_for_not_found=True
        )

        forged_path = str(Path(marker_path).with_name("forged.log"))
        forged_submit = core.submit_task(
            operation,
            "call-forged-trace",
            "core.echo",
            {
                "mode": "echo",
                "text": "forged trace_path must be rejected",
                "trace_path": forged_path,
            },
        )
        forged_view = forged_submit["result"]
        forged_rejected = (
            forged_submit.get("ok") is True
            and forged_view.get("accepted") is False
            and forged_view.get("state") == "rejected"
            and forged_view.get("code") == "INVALID_ARGUMENTS"
            and forged_view.get("evidence") == "none"
            and forged_view.get("receipt") is None
        )
        forged_query = core.query_task(
            operation, "call-forged-trace"
        )
        forged_query_state = forged_query["result"]["state"]

        summary = {
            "listed_tools": [
                item["tool_id"] for item in listed["result"]
            ],
            "listed_parameter_fields": sorted(
                listed["result"][0]["parameters"]["fields"]
            ),
            "echo_submit_code": echo_submit["result"]["code"],
            "echo_done_code": echo_done["result"]["code"],
            "echo_receipt": echo_done["result"]["receipt"],
            "echo_evidence": echo_done["result"]["evidence"],
            "echo_query_message_ids_differ": (
                echo_done["message_id"] != echo_again["message_id"]
            ),
            "reconnected_receipt_matches": (
                reconnected["result"]["receipt"]
                == echo_done["result"]["receipt"]
            ),
            "hold_submit_code": hold_submit["result"]["code"],
            "cancel_requested": cancel_response["result"][
                "cancel_requested"
            ],
            "hold_terminal_code": hold_done["result"]["code"],
            "hold_terminal_evidence": hold_done["result"]["evidence"],
            "lost_reply_terminal_code": lost_done["result"]["code"],
            "lost_reply_receipt": lost_done["result"]["receipt"],
            "lost_reply_evidence": lost_done["result"]["evidence"],
            "forged_trace_path_rejected": forged_rejected,
            "forged_trace_path_code": forged_view.get("code"),
            "forged_trace_path_query_state": forged_query_state,
        }
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
        return 0
    finally:
        core.close()


def _service_main() -> int:
    with tempfile.TemporaryDirectory(
        prefix=".ce-", dir=str(ROOT)
    ) as temp_dir:
        os.chmod(temp_dir, 0o700)
        tmp = Path(temp_dir)
        socket_path = str(tmp / "core.sock")
        trace = tmp / "trace.log"
        ready_marker = tmp / "ready.log"
        executor = ProcessExecutor(
            max_processes=2,
            max_input_bytes=4096,
            max_output_bytes=4096,
            max_stderr_bytes=512,
            terminate_grace_s=0.05,
            close_timeout_s=1.0,
        )
        manager: AsyncTaskManager | None = None
        service: LocalCoreService | None = None
        try:
            raw_handler = executor.bind_plugin(
                ProcessPluginSpec(
                    "core-example",
                    "process_example_plugin",
                    "handler",
                    (str(ROOT),),
                )
            )

            def host_handler(
                arguments: dict[str, Any], context: Any
            ) -> Any:
                injected = dict(arguments)
                injected["_host_trace_path"] = str(trace)
                injected["_host_ready_path"] = str(ready_marker)
                return raw_handler(injected, context)

            runtime = ToolRuntime(cleanup_grace_s=0.5)
            runtime.register_plugin(
                PluginSpec(
                    "core-example-plugin",
                    (
                        ToolSpec(
                            "core.echo",
                            "Synthetic process-backed echo.",
                            {
                                "text": ParamSpec(
                                    "string", required=False
                                ),
                                "mode": ParamSpec(
                                    "string", required=False
                                ),
                            },
                            frozenset({"core.run"}),
                            host_handler,
                            default_timeout_s=2.0,
                        ),
                    ),
                )
            )
            runtime.start_plugin("core-example-plugin")
            manager = AsyncTaskManager(
                runtime,
                max_concurrency=2,
                max_queue_size=4,
                shutdown_timeout_s=1.0,
            )
            binding = CoreHostBinding(
                "scope-core-example", Authorization.of("core.run")
            )
            service = LocalCoreService(
                socket_path,
                runtime,
                manager,
                binding,
                max_frame_bytes=65536,
                frame_timeout_s=2.0,
                io_timeout_s=1.0,
            )
            service.start()
            env = dict(os.environ)
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            completed = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-W",
                    "error::ResourceWarning",
                    str(Path(__file__).resolve()),
                    "--core-child",
                    socket_path,
                    str(ready_marker),
                ],
                capture_output=True,
                text=True,
                timeout=15.0,
                env=env,
                check=False,
            )
            if completed.returncode != 0:
                print(completed.stdout)
                print(completed.stderr, file=sys.stderr)
                raise RuntimeError(
                    f"synthetic Core child exited {completed.returncode}"
                )
            child_summary = json.loads(completed.stdout)
            _show("core_child_summary", child_summary)
            if (
                child_summary.get("forged_trace_path_rejected")
                is not True
                or child_summary.get("forged_trace_path_code")
                != "INVALID_ARGUMENTS"
                or child_summary.get("forged_trace_path_query_state")
                != "not_found"
                or child_summary.get("listed_parameter_fields")
                != ["mode", "text"]
                or (tmp / "forged.log").exists()
            ):
                raise RuntimeError(
                    "forged trace_path validation failed"
                )
            lines = (
                trace.read_text(encoding="utf-8").splitlines()
                if trace.exists()
                else []
            )
            pids = [int(line.split(" ", 1)[0]) for line in lines]
            modes = [line.split(" ", 1)[1] for line in lines]
            if modes != ["echo", "hold", "echo"]:
                raise RuntimeError(
                    f"unexpected synthetic child trace modes: {modes}"
                )
            reaped = True
            for pid in pids:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    continue
                reaped = False
            _show(
                "process_children",
                {
                    "count": len(pids),
                    "modes": modes,
                    "all_pids_reaped": reaped,
                    "executor_stats": executor.stats(),
                },
            )
            _show(
                "service_shutdown",
                service.stop(timeout_s=1.0),
            )
            service = None
            _show(
                "manager_shutdown",
                manager.shutdown(timeout_s=1.0),
            )
            manager = None
            _show(
                "executor_close",
                executor.close(timeout_s=1.0),
            )
            return 0
        finally:
            if service is not None:
                service.stop(timeout_s=1.0)
            if manager is not None:
                manager.shutdown(timeout_s=1.0)
            executor.close(timeout_s=1.0)


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[0] == "--core-child":
        return _core_child(argv[1], argv[2])
    if argv:
        return 2
    return _service_main()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
