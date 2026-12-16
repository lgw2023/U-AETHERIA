from __future__ import annotations

import sys
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from durable_test_support import (  # noqa: E402
    AUTH,
    join_call,
    make_spec,
    start_plugin,
)
from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    ParamSpec,
    PluginSpec,
    SqliteStore,
    TaskAuthorization,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
)


class ManualClock:
    def __init__(self, start: float = 0.0) -> None:
        self._lock = threading.Lock()
        self._value = float(start)

    def __call__(self) -> float:
        with self._lock:
            return self._value

    def advance(self, delta: float) -> None:
        with self._lock:
            self._value += float(delta)


class AsyncGrantTests(unittest.TestCase):
    def _runtime(
        self, handler: Any, *, cleanup_grace_s: float = 0.5
    ) -> ToolRuntime:
        runtime = ToolRuntime(cleanup_grace_s=cleanup_grace_s)
        start_plugin(
            runtime,
            make_spec(
                handler=handler,
                parameters={"value": ParamSpec("integer")},
            ),
        )
        return runtime

    def _manager(
        self,
        runtime: ToolRuntime,
        *,
        max_concurrency: int = 1,
        max_queue_size: int = 2,
        clock: Any = None,
        max_tracked_tasks: int | None = None,
    ) -> AsyncTaskManager:
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=max_concurrency,
            max_queue_size=max_queue_size,
            shutdown_timeout_s=0.2,
            max_tracked_tasks=max_tracked_tasks,
            clock=clock,
        )
        self.addCleanup(lambda: manager.shutdown(timeout_s=0.2))
        return manager

    @staticmethod
    def _wait_settled(manager: AsyncTaskManager, request_id: str) -> None:
        with manager._cond:
            settled = manager._cond.wait_for(
                lambda: (
                    request_id in manager._tasks
                    and manager._tasks[request_id].state == "terminal"
                    and manager._tasks[request_id].cleaned
                ),
                timeout=3.0,
            )
        if not settled:
            raise AssertionError(f"task {request_id} did not settle")

    def test_authorization_contract_validation_and_revocation_ids(self) -> None:
        runtime = self._runtime(
            lambda arguments, context: {"value": arguments["value"]}
        )
        manager = self._manager(runtime)

        invalid_auth = Authorization(("bad permission!",))
        with self.assertRaises(ValueError):
            manager.issue_task_authorization(invalid_auth)
        with self.assertRaises(ValueError):
            manager.issue_task_authorization(AUTH, name="")
        with self.assertRaises(ValueError):
            manager.issue_task_authorization(AUTH, name=123)  # type: ignore[arg-type]
        for bad_expiry in (0, -1, True, float("inf"), float("nan")):
            with self.assertRaises(ValueError):
                manager.issue_task_authorization(
                    AUTH, expires_in_s=bad_expiry  # type: ignore[arg-type]
                )

        grant = manager.issue_task_authorization(
            AUTH, name="same-name", expires_in_s=30.0
        )
        self.assertIsInstance(grant, TaskAuthorization)
        self.assertEqual(grant.name, "same-name")
        self.assertEqual(grant.permissions, AUTH.permissions)
        self.assertIsNotNone(grant.expires_at)

        other_runtime = self._runtime(
            lambda arguments, context: {"value": arguments["value"]}
        )
        other_manager = self._manager(other_runtime)
        other_grant = other_manager.issue_task_authorization(AUTH)
        self.assertEqual(
            manager.revoke_task_authorization(other_grant).code,
            "GRANT_NOT_FOUND",
        )
        self.assertEqual(
            manager.revoke_task_authorization(other_grant.grant_id).code,
            "GRANT_NOT_FOUND",
        )
        self.assertEqual(
            manager.revoke_task_authorization("missing-grant").code,
            "GRANT_NOT_FOUND",
        )
        forged = TaskAuthorization(
            grant_id=grant.grant_id,
            name=grant.name,
            authorization=AUTH,
            expires_at=grant.expires_at,
            _manager_token=object(),
        )
        self.assertEqual(
            manager.revoke_task_authorization(forged).code,
            "GRANT_NOT_FOUND",
        )
        rejected = manager.submit_task(
            ToolRequest("req-forged", "demo.count", {"value": 1}),
            forged,
        )
        self.assertFalse(rejected.accepted)
        self.assertEqual(rejected.code, "PERMISSION_DENIED")

        first = manager.revoke_task_authorization(grant)
        self.assertEqual(
            (first.status, first.code, first.revoked), ("ok", "REVOKED", True)
        )
        second = manager.revoke_task_authorization(grant)
        self.assertEqual(
            (second.status, second.code, second.revoked),
            ("ok", "ALREADY_REVOKED", True),
        )
        self.assertEqual(
            manager.revoke_task_authorization(grant.grant_id).code,
            "ALREADY_REVOKED",
        )

        # Legacy calls and legacy task visibility remain unchanged, while a
        # TaskAuthorization cannot read or operate a legacy task.
        legacy_submit = manager.submit_task(
            ToolRequest("req-legacy", "demo.count", {"value": 7}), AUTH
        )
        self.assertTrue(legacy_submit.accepted)
        legacy = manager.wait_task(
            "req-legacy", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(legacy.code, "OK")
        self.assertEqual(legacy.receipt.result, {"value": 7})  # type: ignore[union-attr]
        live = manager.issue_task_authorization(AUTH, name="new-name")
        self.assertEqual(
            manager.query_task("req-legacy", "demo.count", live).code,
            "PERMISSION_DENIED",
        )
        self.assertEqual(
            manager.wait_task(
                "req-legacy", "demo.count", live, timeout_s=0.1
            ).code,
            "PERMISSION_DENIED",
        )
        self.assertEqual(
            manager.cancel_task("req-legacy", "demo.count", live).code,
            "PERMISSION_DENIED",
        )
        legacy_dup = manager.submit_task(
            ToolRequest("req-legacy", "demo.count", {"value": 7}), live
        )
        self.assertFalse(legacy_dup.accepted)
        self.assertEqual(legacy_dup.code, "PERMISSION_DENIED")
        self.assertEqual(
            manager.query_task("req-legacy", "demo.count", AUTH).code, "OK"
        )
        manager.shutdown()
        with self.assertRaises(ValueError):
            manager.issue_task_authorization(AUTH)

    def test_revoke_queued_running_and_same_name_grant_isolation(self) -> None:
        started = threading.Event()
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = arguments["value"]
            calls.append(value)
            if value == 1:
                started.set()
                if context.cancellation.wait(3.0):
                    raise RuntimeError("cancelled cooperatively")
            return {"value": value}

        runtime = self._runtime(handler)
        clock = ManualClock()
        manager = self._manager(
            runtime, max_concurrency=1, max_queue_size=2, clock=clock
        )
        grant = manager.issue_task_authorization(AUTH, name="ops")
        same_name = manager.issue_task_authorization(AUTH, name="ops")
        other = manager.issue_task_authorization(AUTH, name="other")

        first = manager.submit_task(
            ToolRequest("req-1", "demo.count", {"value": 1}), grant
        )
        self.assertTrue(first.accepted)
        self.assertTrue(started.wait(2.0))
        second = manager.submit_task(
            ToolRequest("req-2", "demo.count", {"value": 2}), grant
        )
        self.assertTrue(second.accepted)
        self.assertEqual(second.state, "queued")

        # Cross-grant and raw-Authorization isolation on running/queued work.
        for request_id in ("req-1", "req-2"):
            for wrong in (same_name, other, AUTH):
                self.assertEqual(
                    manager.query_task(
                        request_id, "demo.count", wrong
                    ).code,
                    "PERMISSION_DENIED",
                )
                self.assertEqual(
                    manager.cancel_task(
                        request_id, "demo.count", wrong
                    ).code,
                    "PERMISSION_DENIED",
                )
                self.assertEqual(
                    manager.wait_task(
                        request_id, "demo.count", wrong, timeout_s=0.1
                    ).code,
                    "PERMISSION_DENIED",
                )
        wrong_dup = manager.submit_task(
            ToolRequest("req-1", "demo.count", {"value": 1}), same_name
        )
        self.assertFalse(wrong_dup.accepted)
        self.assertEqual(wrong_dup.code, "PERMISSION_DENIED")
        self.assertEqual(calls, [1])

        receipt = manager.revoke_task_authorization(grant)
        self.assertEqual(
            (
                receipt.code,
                receipt.canceled_queued,
                receipt.canceled_running,
            ),
            ("REVOKED", 1, 1),
        )
        self._wait_settled(manager, "req-1")
        self._wait_settled(manager, "req-2")
        self.assertEqual(calls, [1])

        for request_id in ("req-1", "req-2"):
            for wrong in (grant, same_name, other, AUTH):
                self.assertEqual(
                    manager.query_task(
                        request_id, "demo.count", wrong
                    ).code,
                    "PERMISSION_DENIED",
                )
                self.assertEqual(
                    manager.wait_task(
                        request_id, "demo.count", wrong, timeout_s=0.1
                    ).code,
                    "PERMISSION_DENIED",
                )
                self.assertEqual(
                    manager.cancel_task(
                        request_id, "demo.count", wrong
                    ).code,
                    "PERMISSION_DENIED",
                )
        for wrong in (grant, same_name, other, AUTH):
            duplicate = manager.submit_task(
                ToolRequest("req-1", "demo.count", {"value": 1}), wrong
            )
            self.assertFalse(duplicate.accepted)
            self.assertEqual(duplicate.code, "PERMISSION_DENIED")
        rejected_new = manager.submit_task(
            ToolRequest("req-new-revoked", "demo.count", {"value": 1}),
            grant,
        )
        self.assertFalse(rejected_new.accepted)
        self.assertEqual(rejected_new.code, "PERMISSION_DENIED")

        # A fresh same-name authorization must not recover the old task or its
        # result, and can still run a distinct new request.
        replacement = manager.issue_task_authorization(AUTH, name="ops")
        old = manager.query_task(
            "req-1", "demo.count", replacement
        )
        self.assertEqual(old.code, "PERMISSION_DENIED")
        old_dup = manager.submit_task(
            ToolRequest("req-1", "demo.count", {"value": 1}), replacement
        )
        self.assertFalse(old_dup.accepted)
        self.assertEqual(old_dup.code, "PERMISSION_DENIED")
        fresh = manager.submit_task(
            ToolRequest("req-fresh", "demo.count", {"value": 3}),
            replacement,
        )
        self.assertTrue(fresh.accepted)
        done = manager.wait_task(
            "req-fresh", "demo.count", replacement, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        self.assertEqual(done.receipt.result, {"value": 3})  # type: ignore[union-attr]
        stats = manager.stats()
        self.assertEqual(stats.revoked_grants, 1)
        self.assertEqual(stats.active_grants, 3)
        self.assertEqual(calls, [1, 3])

    def test_expiry_enforcement_wait_visibility_and_new_submission(self) -> None:
        started = threading.Event()
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = arguments["value"]
            calls.append(value)
            if value == 1:
                started.set()
                context.cancellation.wait(3.0)
            return {"value": value}

        runtime = self._runtime(handler)
        clock = ManualClock()
        manager = self._manager(
            runtime, max_concurrency=1, max_queue_size=1, clock=clock
        )
        grant = manager.issue_task_authorization(
            AUTH, name="expiring", expires_in_s=5.0
        )
        self.assertEqual(grant.expires_at, 5.0)

        self.assertTrue(
            manager.submit_task(
                ToolRequest("req-exp-1", "demo.count", {"value": 1}),
                grant,
            ).accepted
        )
        self.assertTrue(started.wait(2.0))
        self.assertTrue(
            manager.submit_task(
                ToolRequest("req-exp-2", "demo.count", {"value": 2}),
                grant,
            ).accepted
        )

        waiter_thread, waiter_box = (
            None,
            None,
        )
        from durable_test_support import async_call

        waiter_thread, waiter_box = async_call(
            lambda: manager.wait_task(
                "req-exp-1", "demo.count", grant, timeout_s=3.0
            )
        )
        with manager._cond:
            self.assertTrue(
                manager._cond.wait_for(
                    lambda: manager._tasks["req-exp-1"].waiters > 0,
                    timeout=2.0,
                )
            )

        clock.advance(5.0)
        stats = manager.maintain()
        self.assertEqual(stats.expired_grants, 1)
        self.assertEqual(stats.active_grants, 0)

        waited = join_call(self, waiter_thread, waiter_box)
        self.assertEqual(
            (waited.state, waited.code, waited.receipt),
            ("denied", "PERMISSION_DENIED", None),
        )
        self._wait_settled(manager, "req-exp-1")
        self._wait_settled(manager, "req-exp-2")
        self.assertEqual(calls, [1])

        for request_id in ("req-exp-1", "req-exp-2"):
            for auth in (grant, AUTH):
                self.assertEqual(
                    manager.query_task(
                        request_id, "demo.count", auth
                    ).code,
                    "PERMISSION_DENIED",
                )
                self.assertEqual(
                    manager.cancel_task(
                        request_id, "demo.count", auth
                    ).code,
                    "PERMISSION_DENIED",
                )
                self.assertEqual(
                    manager.wait_task(
                        request_id, "demo.count", auth, timeout_s=0.1
                    ).code,
                    "PERMISSION_DENIED",
                )
        expired_submit = manager.submit_task(
            ToolRequest("req-exp-new", "demo.count", {"value": 3}),
            grant,
        )
        self.assertFalse(expired_submit.accepted)
        self.assertEqual(expired_submit.code, "PERMISSION_DENIED")
        expired_dup = manager.submit_task(
            ToolRequest("req-exp-1", "demo.count", {"value": 1}),
            grant,
        )
        self.assertFalse(expired_dup.accepted)
        self.assertEqual(expired_dup.code, "PERMISSION_DENIED")

        replacement = manager.issue_task_authorization(
            AUTH, name="expiring"
        )
        self.assertEqual(
            manager.query_task(
                "req-exp-1", "demo.count", replacement
            ).code,
            "PERMISSION_DENIED",
        )
        self.assertFalse(
            manager.submit_task(
                ToolRequest("req-exp-1", "demo.count", {"value": 1}),
                replacement,
            ).accepted
        )
        self.assertTrue(
            manager.submit_task(
                ToolRequest("req-exp-3", "demo.count", {"value": 3}),
                replacement,
            ).accepted
        )
        done = manager.wait_task(
            "req-exp-3", "demo.count", replacement, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        self.assertEqual(calls, [1, 3])

    def test_revoke_during_sqlite_claim_prevents_execution_and_persists_cancel(
        self,
    ) -> None:
        for mode in ("revoke", "expire"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp_dir:
                db = Path(temp_dir) / "claim.sqlite3"
                store = SqliteStore(db)
                calls: list[int] = []

                def handler(arguments: dict[str, Any], context: Any) -> Any:
                    calls.append(arguments["value"])
                    return {"value": arguments["value"]}

                runtime = ToolRuntime(store=store)
                start_plugin(
                    runtime,
                    make_spec(
                        handler=handler,
                        parameters={"value": ParamSpec("integer")},
                    ),
                )
                clock = ManualClock()
                manager = self._manager(
                    runtime,
                    max_concurrency=1,
                    max_queue_size=1,
                    clock=clock,
                )
                entered = threading.Event()
                release = threading.Event()
                self.addCleanup(release.set)
                original_claim = store.claim

                def delayed_claim(*args: Any, **kwargs: Any) -> Any:
                    entered.set()
                    if not release.wait(3.0):
                        raise AssertionError("claim release timed out")
                    return original_claim(*args, **kwargs)

                store.claim = delayed_claim  # type: ignore[method-assign]
                grant = manager.issue_task_authorization(
                    AUTH,
                    name="claim-grant",
                    expires_in_s=5.0 if mode == "expire" else None,
                )
                self.assertTrue(
                    manager.submit_task(
                        ToolRequest("req-claim", "demo.count", {"value": 1}),
                        grant,
                    ).accepted
                )
                self.assertTrue(entered.wait(2.0))
                if mode == "revoke":
                    receipt = manager.revoke_task_authorization(grant)
                    self.assertEqual(
                        (receipt.code, receipt.canceled_running),
                        ("REVOKED", 1),
                    )
                else:
                    clock.advance(5.0)
                    self.assertEqual(manager.maintain().expired_grants, 1)
                # Authorization revocation/expiry must not wait for the
                # blocked SQLite claim or handler start.
                self.assertFalse(calls)
                release.set()
                self._wait_settled(manager, "req-claim")
                self.assertEqual(calls, [])
                # Managed rows are ownership-protected in SQLite: the
                # store lookup API no longer exposes their outcome without
                # in-process grant ownership. Persistence is checked via raw
                # SQLite in the trusted test harness.
                lookup = store.lookup("req-claim", "demo.count")
                self.assertEqual(
                    (lookup.kind, lookup.outcome_code, lookup.ownership),
                    ("protected", None, "managed"),
                )
                conn = sqlite3.connect(db)
                try:
                    row = conn.execute(
                        "SELECT phase, outcome_code, ownership "
                        "FROM tool_requests WHERE request_id = ?",
                        ("req-claim",),
                    ).fetchone()
                finally:
                    conn.close()
                self.assertEqual(
                    row, ("terminal", "CANCELLED", "managed")
                )
                self.assertEqual(
                    manager.query_task(
                        "req-claim", "demo.count", grant
                    ).code,
                    "PERMISSION_DENIED",
                )
                replacement = manager.issue_task_authorization(
                    AUTH, name="claim-grant"
                )
                self.assertFalse(
                    manager.submit_task(
                        ToolRequest(
                            "req-claim", "demo.count", {"value": 1}
                        ),
                        replacement,
                    ).accepted
                )
                self.assertEqual(manager.shutdown(timeout_s=0.2).code, "SHUTDOWN_COMPLETE")
                self.assertEqual(calls, [])

                # Fresh runtime/raw Authorization must not observe the
                # persisted managed summary; the v2 ownership marker makes
                # the SQLite row protected and the handler never replays.
                fresh_calls: list[int] = []
                fresh_runtime = ToolRuntime(store=SqliteStore(db))
                start_plugin(
                    fresh_runtime,
                    make_spec(
                        handler=lambda args, ctx: fresh_calls.append(
                            args["value"]
                        )
                        or {"value": args["value"]},
                        parameters={"value": ParamSpec("integer")},
                    ),
                )
                fresh_manager = self._manager(
                    fresh_runtime, max_concurrency=1, max_queue_size=1
                )
                self.assertTrue(
                    fresh_manager.submit_task(
                        ToolRequest(
                            "req-claim", "demo.count", {"value": 1}
                        ),
                        AUTH,
                    ).accepted
                )
                summary = fresh_manager.wait_task(
                    "req-claim", "demo.count", AUTH, timeout_s=3.0
                )
                self.assertEqual(
                    (summary.status, summary.code),
                    ("conflict", "REQUEST_CONFLICT"),
                )
                assert summary.receipt is not None
                self.assertIsNone(summary.receipt.result)
                self.assertEqual(
                    fresh_runtime.query_receipt(
                        "req-claim", "demo.count", AUTH
                    ).state,
                    "not_found",
                )
                self.assertEqual(fresh_calls, [])

    def test_blocking_cancellation_callback_does_not_block_revoke_or_release_slot(
        self,
    ) -> None:
        started = threading.Event()
        callback_entered = threading.Event()
        callback_release = threading.Event()
        self.addCleanup(callback_release.set)
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = arguments["value"]
            calls.append(value)
            if value == 1:
                started.set()

                def blocking_callback() -> None:
                    callback_entered.set()
                    callback_release.wait(3.0)

                context.cancellation.add_callback(blocking_callback)
                context.cancellation.wait(3.0)
            return {"value": value}

        runtime = self._runtime(handler)
        manager = self._manager(
            runtime, max_concurrency=1, max_queue_size=1
        )
        grant = manager.issue_task_authorization(AUTH)
        self.assertTrue(
            manager.submit_task(
                ToolRequest("req-block", "demo.count", {"value": 1}),
                grant,
            ).accepted
        )
        self.assertTrue(started.wait(2.0))
        receipt = manager.revoke_task_authorization(grant)
        self.assertEqual(
            (receipt.code, receipt.canceled_running),
            ("REVOKED", 1),
        )
        self.assertTrue(callback_entered.wait(2.0))
        with manager._cond:
            self.assertTrue(
                manager._cond.wait_for(
                    lambda: manager._tasks["req-block"].state == "terminal",
                    timeout=2.0,
                )
            )
        # Handler exited, but the blocked cancellation callback keeps the slot
        # quarantined until it returns.
        self.assertFalse(callback_release.is_set())
        self.assertGreaterEqual(manager.stats().cleaning_tasks, 1)
        self.assertEqual(manager.stats().active_dispatches, 1)
        next_grant = manager.issue_task_authorization(AUTH)
        self.assertTrue(
            manager.submit_task(
                ToolRequest("req-next", "demo.count", {"value": 2}),
                next_grant,
            ).accepted
        )
        self.assertEqual(
            manager.query_task(
                "req-next", "demo.count", next_grant
            ).state,
            "queued",
        )
        self.assertEqual(calls, [1])
        callback_release.set()
        self._wait_settled(manager, "req-block")
        done = manager.wait_task(
            "req-next", "demo.count", next_grant, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        self.assertEqual(calls, [1, 2])
        self.assertEqual(
            manager.query_task(
                "req-block", "demo.count", grant
            ).code,
            "PERMISSION_DENIED",
        )
        self.assertEqual(len(manager._workers), 1)
        self.assertEqual(len(manager._cancel_workers), 1)

    def test_queued_revocation_and_expiry_release_queue_capacity(self) -> None:
        for mode in ("revoke", "expire"):
            with self.subTest(mode=mode):
                started = threading.Event()
                release = threading.Event()
                self.addCleanup(release.set)
                calls: list[int] = []

                def handler(arguments: dict[str, Any], context: Any) -> Any:
                    value = arguments["value"]
                    calls.append(value)
                    if value == 1:
                        started.set()
                        release.wait(3.0)
                    return {"value": value}

                runtime = self._runtime(handler)
                clock = ManualClock()
                manager = self._manager(
                    runtime,
                    max_concurrency=1,
                    max_queue_size=1,
                    clock=clock,
                )
                running_grant = manager.issue_task_authorization(AUTH)
                queued_grant = manager.issue_task_authorization(
                    AUTH,
                    name="queued",
                    expires_in_s=5.0 if mode == "expire" else None,
                )
                next_grant = manager.issue_task_authorization(AUTH)
                self.assertTrue(
                    manager.submit_task(
                        ToolRequest("req-run", "demo.count", {"value": 1}),
                        running_grant,
                    ).accepted
                )
                self.assertTrue(started.wait(2.0))
                self.assertTrue(
                    manager.submit_task(
                        ToolRequest(
                            "req-queued", "demo.count", {"value": 2}
                        ),
                        queued_grant,
                    ).accepted
                )
                full = manager.submit_task(
                    ToolRequest("req-next", "demo.count", {"value": 3}),
                    next_grant,
                )
                self.assertFalse(full.accepted)
                self.assertEqual(full.code, "QUEUE_FULL")
                if mode == "revoke":
                    receipt = manager.revoke_task_authorization(queued_grant)
                    self.assertEqual(
                        (receipt.code, receipt.canceled_queued), ("REVOKED", 1)
                    )
                else:
                    clock.advance(5.0)
                    self.assertEqual(manager.maintain().expired_grants, 1)
                stats = manager.stats()
                self.assertEqual(
                    (stats.running_tasks, stats.queued_tasks), (1, 0)
                )
                accepted = manager.submit_task(
                    ToolRequest("req-next", "demo.count", {"value": 3}),
                    next_grant,
                )
                self.assertTrue(accepted.accepted)
                self.assertEqual(accepted.state, "queued")
                self._wait_settled(manager, "req-queued")
                release.set()
                first = manager.wait_task(
                    "req-run", "demo.count", running_grant, timeout_s=3.0
                )
                self.assertEqual(first.code, "OK")
                third = manager.wait_task(
                    "req-next", "demo.count", next_grant, timeout_s=3.0
                )
                self.assertEqual(third.code, "OK")
                self.assertEqual(calls, [1, 3])
                for auth in (queued_grant, next_grant, AUTH):
                    self.assertEqual(
                        manager.query_task(
                            "req-queued", "demo.count", auth
                        ).code,
                        "PERMISSION_DENIED",
                    )
                self.assertEqual(
                    manager.query_task(
                        "req-queued", "demo.count", running_grant
                    ).code,
                    "PERMISSION_DENIED",
                )

    def test_wrong_tool_and_mismatched_grant_do_not_leak_or_cancel(self) -> None:
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            if arguments["value"] == 1:
                started.set()
                release.wait(3.0)
            return {"value": arguments["value"]}

        runtime = self._runtime(handler)
        other_plugin = PluginSpec(
            plugin_id="other",
            tools=(
                ToolSpec(
                    tool_id="other.tool",
                    description="Synthetic other tool.",
                    parameters={"value": ParamSpec("integer")},
                    permissions=frozenset({"other.run"}),
                    handler=lambda arguments, context: {
                        "value": arguments["value"]
                    },
                ),
            ),
        )
        start_plugin(runtime, other_plugin)
        manager = self._manager(
            runtime, max_concurrency=1, max_queue_size=1
        )
        grant = manager.issue_task_authorization(AUTH)
        self.assertTrue(
            manager.submit_task(
                ToolRequest("req-owned", "demo.count", {"value": 1}),
                grant,
            ).accepted
        )
        self.assertTrue(started.wait(2.0))
        for method in (
            manager.query_task,
            manager.cancel_task,
        ):
            mismatched = method("req-owned", "other.tool", grant)
            self.assertEqual(
                (mismatched.state, mismatched.code),
                ("not_found", "REQUEST_NOT_FOUND"),
            )
        mismatched_wait = manager.wait_task(
            "req-owned", "other.tool", grant, timeout_s=0.1
        )
        self.assertEqual(
            (mismatched_wait.state, mismatched_wait.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        # The wrong-tool cancel did not cancel the actual task.
        still_running = manager.query_task(
            "req-owned", "demo.count", grant
        )
        self.assertEqual(still_running.state, "running")
        self.assertFalse(still_running.cancel_requested)
        self.assertEqual(
            manager.query_task(
                "req-owned", "demo.count", Authorization.of("other.run")
            ).code,
            "PERMISSION_DENIED",
        )
        manager.revoke_task_authorization(grant)
        for tool_id in ("demo.count", "other.tool"):
            for method in (
                manager.query_task,
                manager.cancel_task,
            ):
                denied = method("req-owned", tool_id, grant)
                self.assertEqual(
                    (denied.state, denied.code),
                    ("denied", "PERMISSION_DENIED"),
                )
        self.assertEqual(
            manager.query_task(
                "req-owned", "other.tool", AUTH
            ).code,
            "PERMISSION_DENIED",
        )
        release.set()
        self._wait_settled(manager, "req-owned")

    def test_monitor_thread_auto_expires_running_task(self) -> None:
        started = threading.Event()
        cancelled = threading.Event()
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            started.set()
            if context.cancellation.wait(3.0):
                cancelled.set()
            return {"value": arguments["value"]}

        runtime = self._runtime(handler)
        manager = self._manager(runtime)
        grant = manager.issue_task_authorization(
            AUTH, name="monitor", expires_in_s=0.05
        )
        self.assertTrue(
            manager.submit_task(
                ToolRequest("req-monitor", "demo.count", {"value": 1}),
                grant,
            ).accepted
        )
        self.assertTrue(started.wait(2.0))
        self.assertTrue(cancelled.wait(2.0))
        self._wait_settled(manager, "req-monitor")
        self.assertEqual(
            manager.query_task(
                "req-monitor", "demo.count", grant
            ).code,
            "PERMISSION_DENIED",
        )
        self.assertEqual(manager.stats().expired_grants, 1)
        self.assertEqual(calls, [1])

    def test_revoke_uncooperative_thread_holds_slot_until_exit(self) -> None:
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = arguments["value"]
            calls.append(value)
            if value == 1:
                started.set()
                release.wait(3.0)
            return {"value": value}

        runtime = self._runtime(handler, cleanup_grace_s=0.05)
        manager = self._manager(
            runtime, max_concurrency=1, max_queue_size=1
        )
        old_grant = manager.issue_task_authorization(AUTH)
        next_grant = manager.issue_task_authorization(AUTH)
        self.assertTrue(
            manager.submit_task(
                ToolRequest("req-hold", "demo.count", {"value": 1}),
                old_grant,
            ).accepted
        )
        self.assertTrue(started.wait(2.0))
        receipt = manager.revoke_task_authorization(old_grant)
        self.assertEqual(
            (receipt.code, receipt.canceled_running), ("REVOKED", 1)
        )
        with manager._cond:
            self.assertTrue(
                manager._cond.wait_for(
                    lambda: manager._tasks["req-hold"].state == "terminal",
                    timeout=2.0,
                )
            )
        self.assertEqual(manager.stats().active_dispatches, 1)
        self.assertGreaterEqual(manager.stats().cleaning_tasks, 1)
        self.assertTrue(
            manager.submit_task(
                ToolRequest("req-next", "demo.count", {"value": 2}),
                next_grant,
            ).accepted
        )
        self.assertEqual(
            manager.query_task(
                "req-next", "demo.count", next_grant
            ).state,
            "queued",
        )
        self.assertEqual(calls, [1])
        release.set()
        done = manager.wait_task(
            "req-next", "demo.count", next_grant, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        self.assertEqual(calls, [1, 2])
        self._wait_settled(manager, "req-hold")
        self.assertEqual(
            manager.cancel_task(
                "req-hold", "demo.count", old_grant
            ).code,
            "PERMISSION_DENIED",
        )

    def test_reclaimed_governed_task_keeps_grant_binding_and_no_replay(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"], "payload": "q" * 32}

        runtime = self._runtime(handler)
        manager = self._manager(runtime)
        old_grant = manager.issue_task_authorization(AUTH, name="ops")
        self.assertTrue(
            manager.submit_task(
                ToolRequest("req-owned", "demo.count", {"value": 1}),
                old_grant,
            ).accepted
        )
        done = manager.wait_task(
            "req-owned", "demo.count", old_grant, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        self._wait_settled(manager, "req-owned")
        reclaimed = manager.reclaim(keep_terminal=0)
        self.assertEqual(reclaimed.compacted_tasks, 1)
        summary = manager.query_task(
            "req-owned", "demo.count", old_grant
        )
        self.assertEqual(
            (
                summary.state,
                summary.code,
                summary.result_available,
                summary.reclaimed,
            ),
            ("terminal", "OK", False, True),
        )
        assert summary.receipt is not None
        self.assertIsNone(summary.receipt.result)
        duplicate = manager.submit_task(
            ToolRequest("req-owned", "demo.count", {"value": 1}),
            old_grant,
        )
        self.assertTrue(duplicate.duplicate)
        self.assertTrue(duplicate.reclaimed)
        self.assertEqual(duplicate.code, "OK")
        replacement = manager.issue_task_authorization(AUTH, name="ops")
        for auth in (replacement, AUTH):
            self.assertEqual(
                manager.query_task(
                    "req-owned", "demo.count", auth
                ).code,
                "PERMISSION_DENIED",
            )
            self.assertEqual(
                manager.cancel_task(
                    "req-owned", "demo.count", auth
                ).code,
                "PERMISSION_DENIED",
            )
            self.assertEqual(
                manager.wait_task(
                    "req-owned", "demo.count", auth, timeout_s=0.1
                ).code,
                "PERMISSION_DENIED",
            )
            denied_dup = manager.submit_task(
                ToolRequest("req-owned", "demo.count", {"value": 1}),
                auth,
            )
            self.assertFalse(denied_dup.accepted)
            self.assertEqual(denied_dup.code, "PERMISSION_DENIED")
        manager.revoke_task_authorization(old_grant)
        for auth in (old_grant, replacement, AUTH):
            self.assertEqual(
                manager.query_task(
                    "req-owned", "demo.count", auth
                ).code,
                "PERMISSION_DENIED",
            )
        self.assertEqual(calls, [1])

    def test_cross_manager_and_runtime_caches_do_not_leak_governed_result(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            return {"value": arguments["value"], "payload": "secret" * 4}

        runtime = self._runtime(handler)
        first_manager = self._manager(runtime)
        first_grant = first_manager.issue_task_authorization(
            AUTH, name="shared"
        )
        first_manager.submit_task(
            ToolRequest("req-shared", "demo.count", {"value": 1}),
            first_grant,
        )
        first = first_manager.wait_task(
            "req-shared", "demo.count", first_grant, timeout_s=3.0
        )
        self.assertEqual(first.code, "OK")
        self._wait_settled(first_manager, "req-shared")

        second_manager = self._manager(runtime)
        second_grant = second_manager.issue_task_authorization(
            AUTH, name="shared"
        )
        self.assertEqual(
            second_manager.query_task(
                "req-shared", "demo.count", second_grant
            ).code,
            "REQUEST_NOT_FOUND",
        )
        self.assertTrue(
            second_manager.submit_task(
                ToolRequest("req-shared", "demo.count", {"value": 1}),
                second_grant,
            ).accepted
        )
        blocked = second_manager.wait_task(
            "req-shared", "demo.count", second_grant, timeout_s=3.0
        )
        self.assertEqual(
            (blocked.status, blocked.code), ("conflict", "REQUEST_CONFLICT")
        )
        assert blocked.receipt is not None
        self.assertIsNone(blocked.receipt.result)
        self.assertEqual(calls, [1])
        self.assertEqual(
            second_manager.query_task(
                "req-shared", "demo.count", AUTH
            ).code,
            "PERMISSION_DENIED",
        )

        # Direct runtime raw-Authorization access cannot read the governed
        # result body or terminal summary through the in-memory cache.
        direct_query = runtime.query_receipt(
            "req-shared", "demo.count", AUTH
        )
        self.assertEqual(
            (direct_query.state, direct_query.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        direct_invoke = runtime.invoke(
            ToolRequest("req-shared", "demo.count", {"value": 1}), AUTH
        )
        self.assertEqual(
            (direct_invoke.status, direct_invoke.code),
            ("conflict", "REQUEST_CONFLICT"),
        )
        self.assertIsNone(direct_invoke.result)
        self.assertEqual(calls, [1])
        raw_manager = self._manager(runtime)
        raw_submit = raw_manager.submit_task(
            ToolRequest("req-shared", "demo.count", {"value": 1}), AUTH
        )
        self.assertTrue(raw_submit.accepted)
        raw_done = raw_manager.wait_task(
            "req-shared", "demo.count", AUTH, timeout_s=3.0
        )
        self.assertEqual(
            (raw_done.status, raw_done.code), ("conflict", "REQUEST_CONFLICT")
        )
        self.assertIsNone(raw_done.receipt.result)  # type: ignore[union-attr]
        self.assertEqual(
            raw_manager.query_task(
                "req-shared", "demo.count", AUTH
            ).code,
            "REQUEST_CONFLICT",
        )
        # Non-owner reclaim from both rejected managers must leave the
        # governed owner's runtime record and result intact.
        self.assertEqual(
            second_manager.reclaim(keep_terminal=0).compacted_runtime_requests,
            0,
        )
        self.assertEqual(
            raw_manager.reclaim(keep_terminal=0).compacted_runtime_requests,
            0,
        )
        self.assertFalse(runtime._requests["req-shared"].compacted)
        first_still = first_manager.query_task(
            "req-shared", "demo.count", first_grant
        )
        self.assertTrue(first_still.result_available)
        assert first_still.receipt is not None
        self.assertEqual(first_still.receipt.result["value"], 1)
        self.assertEqual(calls, [1])


if __name__ == "__main__":
    unittest.main()
