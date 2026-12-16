"""Minimal local durable recovery demo using a temporary SQLite database."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from tools_runtime import (
    Authorization,
    ParamSpec,
    PluginSpec,
    SqliteStore,
    ToolReceipt,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
)


def append_count(path: Path) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, b"x\n")
    finally:
        os.close(fd)


def read_count(path: Path) -> int:
    if not path.exists():
        return 0
    return len(path.read_text(encoding="utf-8").splitlines())


def make_spec(count_path: Path, *, crash: bool = False) -> PluginSpec:
    def handler(arguments, context):
        append_count(count_path)
        if crash:
            os._exit(23)
        return {"counted": True, "value": arguments["value"]}

    return PluginSpec(
        plugin_id="demo",
        tools=(
            ToolSpec(
                tool_id="demo.count",
                description="Synthetic counter; no external side effects.",
                parameters={"value": ParamSpec("integer")},
                permissions=frozenset({"demo.run"}),
                handler=handler,
                default_timeout_s=5.0,
            ),
        ),
    )


def start(runtime: ToolRuntime, spec: PluginSpec) -> None:
    registered = runtime.register_plugin(spec)
    if registered.code != "PLUGIN_REGISTERED":
        raise RuntimeError(f"registration failed: {registered}")
    started = runtime.start_plugin(spec.plugin_id)
    if started.code != "STARTED":
        raise RuntimeError(f"start failed: {started}")


def emit(label: str, receipt: ToolReceipt) -> None:
    print(
        f"{label}: "
        + json.dumps(receipt.to_dict(), ensure_ascii=False, sort_keys=True)
    )


def run_crash_child(db_path: Path, count_path: Path, request_id: str) -> int:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    completed = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve()),
            "--crash-child",
            str(db_path),
            str(count_path),
            request_id,
        ],
        check=False,
        env=env,
        timeout=15,
    )
    return completed.returncode


def main(argv: list[str]) -> int:
    if len(argv) == 5 and argv[1] == "--crash-child":
        db_path, count_path, request_id = argv[2:5]
        runtime = ToolRuntime(store=SqliteStore(db_path))
        start(runtime, make_spec(Path(count_path), crash=True))
        runtime.invoke(
            ToolRequest(request_id, "demo.count", {"value": 1}),
            Authorization.of("demo.run"),
            timeout_s=5.0,
        )
        return 24

    with tempfile.TemporaryDirectory() as temp_dir:
        tmp = Path(temp_dir)
        db_path = tmp / "demo.sqlite3"
        count_path = tmp / "count.log"
        crash_count = tmp / "crash-count.log"
        auth = Authorization.of("demo.run")

        runtime1 = ToolRuntime(store=SqliteStore(db_path))
        start(runtime1, make_spec(count_path))
        request = ToolRequest("req-durable-1", "demo.count", {"value": 1})
        emit("first invoke", runtime1.invoke(request, auth))
        emit("same-instance retry", runtime1.invoke(request, auth))
        print("synthetic count after same-instance retry:", read_count(count_path))

        runtime2 = ToolRuntime(store=SqliteStore(db_path))
        start(runtime2, make_spec(count_path))
        query = runtime2.query_receipt("req-durable-1", "demo.count", auth)
        print(
            "query after reopen: "
            + json.dumps(query.to_dict(), ensure_ascii=False, sort_keys=True)
        )
        emit("new-instance retry", runtime2.invoke(request, auth))
        emit(
            "conflict with different args",
            runtime2.invoke(
                ToolRequest("req-durable-1", "demo.count", {"value": 2}), auth
            ),
        )
        denied_query = runtime2.query_receipt(
            "req-durable-1", "demo.count", Authorization()
        )
        print(
            "query without permission: "
            + json.dumps(denied_query.to_dict(), ensure_ascii=False, sort_keys=True)
        )
        print("synthetic count after restart retry:", read_count(count_path))

        crash_request_id = "req-durable-crash"
        exit_code = run_crash_child(db_path, crash_count, crash_request_id)
        print(
            "crash child exit:",
            exit_code,
            "synthetic count:",
            read_count(crash_count),
        )
        runtime3 = ToolRuntime(store=SqliteStore(db_path))
        start(runtime3, make_spec(crash_count))
        crash_request = ToolRequest(
            crash_request_id, "demo.count", {"value": 1}
        )
        emit("retry after crash", runtime3.invoke(crash_request, auth))
        crash_query = runtime3.query_receipt(
            crash_request_id, "demo.count", auth
        )
        print(
            "query after crash: "
            + json.dumps(crash_query.to_dict(), ensure_ascii=False, sort_keys=True)
        )
        print("synthetic count after crash retry:", read_count(crash_count))
        if exit_code != 23 or read_count(crash_count) != 1:
            return 1
        if read_count(count_path) != 1:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
