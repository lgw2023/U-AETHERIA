from __future__ import annotations

import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from durable_test_support import (  # noqa: E402
    AUTH,
    ControlledRuntimeClock,
    append_count,
    async_call,
    count_lines,
    join_call,
    make_spec,
    start_plugin,
)
from tools_runtime import (  # noqa: E402
    CancellationToken,
    SqliteStore,
    StoreUnavailableError,
    ToolRequest,
    ToolRuntime,
)


class DurableExecutionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.db = self.tmp / "runtime.sqlite3"

    def _runtime(self) -> ToolRuntime:
        return ToolRuntime(store=SqliteStore(self.db))

    def test_claim_precedes_handler_and_success_reopens_as_summary(self) -> None:
        calls: list[int] = []
        observed: dict[str, Any] = {}

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
            conn = sqlite3.connect(self.db)
            try:
                observed["row"] = conn.execute(
                    "SELECT phase, outcome_code FROM tool_requests "
                    "WHERE request_id = ?",
                    ("req-success",),
                ).fetchone()
            finally:
                conn.close()
            calls.append(arguments["value"])
            return {"value": arguments["value"], "items": [1, 2]}

        runtime1 = self._runtime()
        start_plugin(runtime1, make_spec(handler=handler))
        request = ToolRequest("req-success", "demo.count", {"value": 7})
        receipt = runtime1.invoke(request, AUTH)
        self.assertEqual((receipt.status, receipt.code), ("ok", "OK"))
        self.assertEqual(receipt.result, {"value": 7, "items": [1, 2]})
        self.assertEqual(observed["row"], ("claimed", None))
        self.assertEqual(calls, [7])

        same_instance = runtime1.invoke(request, AUTH)
        self.assertEqual(same_instance.result, receipt.result)
        self.assertIsNot(same_instance.result, receipt.result)
        self.assertEqual(calls, [7])

        query = runtime1.query_receipt("req-success", "demo.count", AUTH)
        self.assertEqual(
            (query.state, query.status, query.code, query.result_available),
            ("terminal", "ok", "OK", False),
        )
        self.assertEqual(
            query.message, "Persisted terminal summary; result body is not stored."
        )
        self.assertNotIn("items", query.to_dict())

        calls2: list[int] = []

        def handler2(arguments: dict[str, Any], context: Any) -> dict[str, Any]:
            calls2.append(arguments["value"])
            return {"value": arguments["value"]}

        runtime2 = self._runtime()
        start_plugin(runtime2, make_spec(handler=handler2))
        reopened_query = runtime2.query_receipt("req-success", "demo.count", AUTH)
        self.assertEqual(reopened_query, query)

        replayed = runtime2.invoke(request, AUTH)
        self.assertEqual(
            (replayed.status, replayed.code, replayed.result),
            ("terminal_summary", "OK", None),
        )
        self.assertEqual(
            replayed.message,
            "Persisted terminal summary; result body is not stored.",
        )
        self.assertEqual(calls2, [])
        self.assertEqual(calls, [7])

        conflict = runtime2.invoke(
            ToolRequest("req-success", "demo.count", {"value": 8}), AUTH
        )
        self.assertEqual(
            (conflict.status, conflict.code),
            ("conflict", "REQUEST_CONFLICT"),
        )
        self.assertEqual(calls2, [])

    def test_failure_reopens_with_terminal_summary_without_reexecution(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(arguments["value"])
            raise RuntimeError("synthetic failure")

        runtime1 = self._runtime()
        start_plugin(runtime1, make_spec(handler=handler))
        request = ToolRequest("req-fail", "demo.count", {"value": 1})
        failed = runtime1.invoke(request, AUTH)
        self.assertEqual((failed.status, failed.code), ("failed", "TOOL_FAILED"))
        self.assertEqual(calls, [1])

        calls2: list[int] = []

        def handler2(arguments: dict[str, Any], context: Any) -> Any:
            calls2.append(arguments["value"])
            return {"value": arguments["value"]}

        runtime2 = self._runtime()
        start_plugin(runtime2, make_spec(handler=handler2))
        query = runtime2.query_receipt("req-fail", "demo.count", AUTH)
        self.assertEqual(
            (query.state, query.status, query.code, query.result_available),
            ("terminal", "failed", "TOOL_FAILED", False),
        )
        retry = runtime2.invoke(request, AUTH)
        self.assertEqual(
            (retry.status, retry.code, retry.result),
            ("terminal_summary", "TOOL_FAILED", None),
        )
        self.assertEqual(calls2, [])
        self.assertEqual(calls, [1])

    def test_timeout_and_cancel_summaries_preserve_side_effect_ambiguity(self) -> None:
        side_effects = 0
        started = threading.Event()

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            nonlocal side_effects
            side_effects += 1
            if arguments["value"] == 1:
                started.set()
                context.cancellation.wait(1.0)
            return {"committed": True}

        runtime1 = self._runtime()
        start_plugin(runtime1, make_spec(handler=handler))
        timeout_req = ToolRequest("req-timeout", "demo.count", {"value": 1})
        with ControlledRuntimeClock() as clock:
            thread, box = async_call(
                lambda: runtime1.invoke(timeout_req, AUTH, timeout_s=0.03)
            )
            self.assertTrue(started.wait(2.0))
            self.assertEqual(side_effects, 1)
            clock.release()
            timed_out = join_call(self, thread, box)
        self.assertEqual((timed_out.status, timed_out.code), ("timeout", "TIMEOUT"))
        self.assertEqual(side_effects, 1)

        token = CancellationToken()
        token.cancel("user")
        cancelled_req = ToolRequest("req-cancel", "demo.count", {"value": 2})
        cancelled = runtime1.invoke(
            cancelled_req, AUTH, timeout_s=1.0, cancel_token=token
        )
        self.assertEqual(
            (cancelled.status, cancelled.code), ("cancelled", "CANCELLED")
        )
        self.assertEqual(side_effects, 1)

        runtime2 = self._runtime()
        start_plugin(
            runtime2,
            make_spec(
                handler=lambda arguments, context: {"unexpected": True}
            ),
        )
        timeout_query = runtime2.query_receipt("req-timeout", "demo.count", AUTH)
        self.assertEqual(
            (timeout_query.state, timeout_query.status, timeout_query.code),
            ("terminal", "timeout", "TIMEOUT"),
        )
        timeout_retry = runtime2.invoke(timeout_req, AUTH, timeout_s=1.0)
        self.assertEqual(
            (timeout_retry.status, timeout_retry.code, timeout_retry.result),
            ("terminal_summary", "TIMEOUT", None),
        )
        cancel_query = runtime2.query_receipt("req-cancel", "demo.count", AUTH)
        self.assertEqual(
            (cancel_query.state, cancel_query.status, cancel_query.code),
            ("terminal", "cancelled", "CANCELLED"),
        )
        cancel_retry = runtime2.invoke(cancelled_req, AUTH)
        self.assertEqual(
            (cancel_retry.status, cancel_retry.code),
            ("terminal_summary", "CANCELLED"),
        )
        self.assertEqual(side_effects, 1)

    def test_independent_instances_race_without_holding_db_lock_during_handler(self) -> None:
        calls: list[int] = []
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, int]:
            calls.append(arguments["value"])
            if arguments["value"] == 99:
                started.set()
                release.wait(3.0)
            return {"value": arguments["value"]}

        runtime1 = self._runtime()
        runtime2 = self._runtime()
        start_plugin(runtime1, make_spec(handler=handler))
        start_plugin(runtime2, make_spec(handler=handler))

        race_request = ToolRequest("req-race", "demo.count", {"value": 99})
        thread, box = async_call(
            lambda: runtime1.invoke(race_request, AUTH, timeout_s=5.0)
        )
        self.assertTrue(started.wait(2.0))
        self.assertEqual(calls, [99])

        unknown_query = runtime2.query_receipt("req-race", "demo.count", AUTH)
        self.assertEqual(
            (unknown_query.state, unknown_query.status, unknown_query.code),
            ("unknown", "unknown", "OUTCOME_UNKNOWN"),
        )
        unknown = runtime2.invoke(race_request, AUTH, timeout_s=5.0)
        self.assertEqual(
            (unknown.status, unknown.code, unknown.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        self.assertEqual(calls, [99])
        again = runtime2.invoke(race_request, AUTH, timeout_s=5.0)
        self.assertEqual(again.code, "OUTCOME_UNKNOWN")
        self.assertEqual(calls, [99])

        other = runtime2.invoke(
            ToolRequest("req-other", "demo.count", {"value": 5}),
            AUTH,
            timeout_s=1.0,
        )
        self.assertEqual((other.status, other.code), ("ok", "OK"))
        self.assertEqual(other.result, {"value": 5})
        self.assertEqual(calls, [99, 5])

        release.set()
        winner = join_call(self, thread, box)
        self.assertEqual((winner.status, winner.code), ("ok", "OK"))
        self.assertEqual(winner.result, {"value": 99})

        replayed = runtime2.invoke(race_request, AUTH)
        self.assertEqual(
            (replayed.status, replayed.code, replayed.result),
            ("terminal_summary", "OK", None),
        )
        terminal = runtime2.query_receipt("req-race", "demo.count", AUTH)
        self.assertEqual(
            (terminal.state, terminal.status, terminal.code),
            ("terminal", "ok", "OK"),
        )
        self.assertEqual(calls, [99, 5])

    def test_terminal_write_failure_returns_unknown_and_never_reexecutes(self) -> None:
        count_path = self.tmp / "count.log"

        def handler(arguments: dict[str, Any], context: Any) -> dict[str, bool]:
            append_count(count_path)
            return {"counted": True}

        store1 = SqliteStore(self.db)
        runtime1 = ToolRuntime(store=store1)
        start_plugin(runtime1, make_spec(handler=handler))
        request = ToolRequest("req-write-fail", "demo.count", {"value": 1})
        finish_calls: list[tuple[str, str, str, str, str | None]] = []

        def fail_finish(
            request_id: str,
            tool_id: str,
            fingerprint: str,
            outcome_code: str,
            *,
            ownership: str | None = None,
        ) -> None:
            # Explicit signature plus recorded call proves the runtime reached
            # the intended store failure point with the new ownership keyword,
            # rather than a signature TypeError being swallowed as failure.
            finish_calls.append(
                (
                    request_id,
                    tool_id,
                    fingerprint,
                    outcome_code,
                    ownership,
                )
            )
            raise StoreUnavailableError()

        with mock.patch.object(
            store1, "finish_terminal", side_effect=fail_finish
        ):
            failed_write = runtime1.invoke(request, AUTH)
        self.assertEqual(
            (failed_write.status, failed_write.code, failed_write.result),
            ("unknown", "TERMINAL_WRITE_FAILED", None),
        )
        self.assertEqual(count_lines(count_path), 1)
        self.assertEqual(len(finish_calls), 1)
        (
            finish_request_id,
            finish_tool_id,
            finish_fingerprint,
            finish_outcome,
            finish_ownership,
        ) = finish_calls[0]
        self.assertEqual(
            (
                finish_request_id,
                finish_tool_id,
                finish_outcome,
                finish_ownership,
            ),
            ("req-write-fail", "demo.count", "OK", "unmanaged"),
        )
        self.assertEqual(len(finish_fingerprint), 64)
        self.assertTrue(
            all(
                ch in "0123456789abcdef"
                for ch in finish_fingerprint
            )
        )
        claimed_row = store1.lookup_invocation("req-write-fail")
        self.assertIsNotNone(claimed_row)
        assert claimed_row is not None
        self.assertEqual(
            (
                claimed_row.tool_id,
                claimed_row.fingerprint,
                claimed_row.phase,
                claimed_row.outcome_code,
                claimed_row.ownership,
            ),
            (
                "demo.count",
                finish_fingerprint,
                "claimed",
                None,
                "unmanaged",
            ),
        )

        query1 = runtime1.query_receipt("req-write-fail", "demo.count", AUTH)
        self.assertEqual((query1.state, query1.code), ("unknown", "OUTCOME_UNKNOWN"))
        local_retry = runtime1.invoke(request, AUTH)
        self.assertEqual(local_retry.code, "TERMINAL_WRITE_FAILED")
        self.assertEqual(count_lines(count_path), 1)

        runtime2 = self._runtime()
        start_plugin(runtime2, make_spec(handler=handler))
        retry = runtime2.invoke(request, AUTH)
        self.assertEqual(
            (retry.status, retry.code, retry.result),
            ("unknown", "OUTCOME_UNKNOWN", None),
        )
        self.assertEqual(count_lines(count_path), 1)
        query2 = runtime2.query_receipt("req-write-fail", "demo.count", AUTH)
        self.assertEqual(
            (query2.state, query2.status, query2.code),
            ("unknown", "unknown", "OUTCOME_UNKNOWN"),
        )

    def test_disable_inflight_persists_plugin_stopped_and_cleans_up(self) -> None:
        count_path = self.tmp / "count.log"
        started = threading.Event()
        cleaned = threading.Event()

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            append_count(count_path)
            started.set()
            try:
                context.cancellation.wait(2.0)
                return {"done": True}
            finally:
                cleaned.set()

        runtime1 = self._runtime()
        start_plugin(runtime1, make_spec(handler=handler))
        request = ToolRequest("req-stop", "demo.count", {"value": 1})
        thread, box = async_call(
            lambda: runtime1.invoke(request, AUTH, timeout_s=5.0)
        )
        self.assertTrue(started.wait(2.0))
        disabled = runtime1.disable_plugin("demo")
        self.assertEqual(
            (disabled.status, disabled.code, disabled.state),
            ("ok", "DISABLED", "disabled"),
        )
        outcome = join_call(self, thread, box)
        self.assertEqual(
            (outcome.status, outcome.code), ("cancelled", "PLUGIN_STOPPED")
        )
        self.assertTrue(cleaned.is_set())
        self.assertEqual(count_lines(count_path), 1)

        runtime2 = self._runtime()
        start_plugin(runtime2, make_spec(handler=handler))
        query = runtime2.query_receipt("req-stop", "demo.count", AUTH)
        self.assertEqual(
            (query.state, query.status, query.code),
            ("terminal", "cancelled", "PLUGIN_STOPPED"),
        )
        retry = runtime2.invoke(request, AUTH)
        self.assertEqual(
            (retry.status, retry.code, retry.result),
            ("terminal_summary", "PLUGIN_STOPPED", None),
        )
        self.assertEqual(count_lines(count_path), 1)


if __name__ == "__main__":
    unittest.main()
