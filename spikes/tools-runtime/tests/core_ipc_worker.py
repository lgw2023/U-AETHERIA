"""Synthetic Core subprocess worker for cross-process IPC tests."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools_runtime import SyntheticCore  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) != 7 or argv[0] != "echo":
        return 2
    socket_path = argv[1]
    tool_id = argv[2]
    operation = argv[3]
    tool_call_id = argv[4]
    arguments = json.loads(argv[5])
    max_frame_bytes = int(argv[6])
    core = SyntheticCore(
        socket_path,
        max_frame_bytes=max_frame_bytes,
        request_timeout_s=2.0,
    )
    try:
        listed = core.list_tools()
        submitted = core.submit_task(
            operation, tool_call_id, tool_id, arguments
        )
        queries = []
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            queried = core.query_task(operation, tool_call_id)
            queries.append(queried)
            result = queried.get("result")
            state = result.get("state") if isinstance(result, dict) else None
            if state in (
                "terminal",
                "unknown",
                "not_found",
                "denied",
                "storage_error",
            ):
                break
            time.sleep(0.02)
        core.close()
        core.reconnect()
        after = core.query_task(operation, tool_call_id)
        print(
            json.dumps(
                {
                    "listed": listed,
                    "submitted": submitted,
                    "queries": queries,
                    "after": after,
                },
                ensure_ascii=False,
                sort_keys=True,
            )
        )
        return 0
    finally:
        core.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
