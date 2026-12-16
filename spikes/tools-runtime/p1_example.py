"""Local synthetic example for P1 task authorizations and resources."""

from __future__ import annotations

import json
import threading
import time
from typing import Any

from tools_runtime import (
    AsyncTaskManager,
    Authorization,
    ParamSpec,
    PluginSpec,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
)


class _ManualClock:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = 0.0

    def __call__(self) -> float:
        with self._lock:
            return self._value

    def advance(self, delta: float) -> None:
        with self._lock:
            self._value += delta


def _show(label: str, value: Any) -> None:
    if hasattr(value, "to_dict"):
        value = value.to_dict()
    print(f"{label}: {json.dumps(value, ensure_ascii=False, sort_keys=True)}")


def _wait_clean(manager: AsyncTaskManager) -> None:
    deadline = time.monotonic() + 2.0
    while manager.stats().cleaning_tasks:
        if time.monotonic() >= deadline:
            raise RuntimeError("task cleanup did not settle")
        time.sleep(0.001)


def main() -> int:
    calls: list[int] = []
    runtime = ToolRuntime()
    runtime.register_plugin(
        PluginSpec(
            plugin_id="p1.demo",
            tools=(
                ToolSpec(
                    tool_id="p1.echo",
                    description="Synthetic value echo.",
                    parameters={"value": ParamSpec("integer")},
                    permissions=frozenset({"p1.run"}),
                    handler=lambda arguments, context: (
                        calls.append(arguments["value"])
                        or {
                            "value": arguments["value"],
                            "payload": "synthetic" * 4,
                        }
                    ),
                    default_timeout_s=2.0,
                ),
            ),
        )
    )
    runtime.start_plugin("p1.demo")
    clock = _ManualClock()
    manager = AsyncTaskManager(
        runtime,
        max_concurrency=1,
        max_queue_size=1,
        max_terminal_history=1,
        max_tracked_tasks=4,
        clock=clock,
        shutdown_timeout_s=1.0,
    )
    auth = Authorization.of("p1.run")
    try:
        grant_a = manager.issue_task_authorization(auth, name="ops")
        grant_b = manager.issue_task_authorization(auth, name="ops")
        _show(
            "issued",
            {
                "a": grant_a.grant_id,
                "b": grant_b.grant_id,
                "same_name_isolated": grant_a.grant_id != grant_b.grant_id,
            },
        )
        manager.submit_task(
            ToolRequest("req-1", "p1.echo", {"value": 1}), grant_a
        )
        first = manager.wait_task(
            "req-1", "p1.echo", grant_a, timeout_s=3.0
        )
        _wait_clean(manager)
        _show(
            "first_ok",
            {
                "code": first.code,
                "value": first.receipt.result["value"],  # type: ignore[union-attr]
                "calls": list(calls),
            },
        )
        _show(
            "cross_grant_query",
            manager.query_task("req-1", "p1.echo", grant_b),
        )
        _show(
            "cross_grant_duplicate",
            manager.submit_task(
                ToolRequest("req-1", "p1.echo", {"value": 1}), grant_b
            ),
        )

        manager.submit_task(
            ToolRequest("req-2", "p1.echo", {"value": 2}), grant_a
        )
        manager.wait_task("req-2", "p1.echo", grant_a, timeout_s=3.0)
        _wait_clean(manager)
        _show(
            "auto_reclaimed",
            manager.query_task("req-1", "p1.echo", grant_a),
        )
        duplicate = manager.submit_task(
            ToolRequest("req-1", "p1.echo", {"value": 1}), grant_a
        )
        _show(
            "reclaimed_duplicate_no_replay",
            {
                "duplicate": duplicate.duplicate,
                "reclaimed": duplicate.reclaimed,
                "result_available": duplicate.result_available,
                "calls": list(calls),
            },
        )

        revoked = manager.revoke_task_authorization(grant_a)
        _show("revoked", revoked)
        _show(
            "revoked_query",
            manager.query_task("req-2", "p1.echo", grant_a),
        )
        replacement = manager.issue_task_authorization(auth, name="ops")
        _show(
            "replacement_cannot_recover_old_task",
            manager.query_task("req-2", "p1.echo", replacement),
        )
        manager.submit_task(
            ToolRequest("req-3", "p1.echo", {"value": 3}), replacement
        )
        manager.wait_task(
            "req-3", "p1.echo", replacement, timeout_s=3.0
        )
        _wait_clean(manager)

        expiring = manager.issue_task_authorization(
            auth, name="short", expires_in_s=5.0
        )
        clock.advance(5.0)
        _show("maintain_after_expiry", manager.maintain())
        _show(
            "expired_submit_rejected",
            manager.submit_task(
                ToolRequest("req-expired", "p1.echo", {"value": 9}),
                expiring,
            ),
        )

        manager.submit_task(
            ToolRequest("req-4", "p1.echo", {"value": 4}), replacement
        )
        manager.wait_task(
            "req-4", "p1.echo", replacement, timeout_s=3.0
        )
        _wait_clean(manager)
        _show(
            "capacity_rejected",
            manager.submit_task(
                ToolRequest("req-5", "p1.echo", {"value": 5}),
                replacement,
            ),
        )
        _show("reclaim", manager.reclaim(keep_terminal=0))
        _show(
            "reclaimed_last",
            manager.query_task("req-4", "p1.echo", replacement),
        )
        _show("stats", manager.stats())
        _show("shutdown", manager.shutdown(timeout_s=1.0))
        print(f"handler_calls: {json.dumps(calls)}")
        return 0
    finally:
        manager.shutdown(timeout_s=1.0)


if __name__ == "__main__":
    raise SystemExit(main())
