from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    CoreHostBinding,
    CoreToolContract,
    LocalCoreService,
    ParamSpec,
    PluginSpec,
    ProcessExecutor,
    ProcessPluginSpec,
    SqliteStore,
    StoreUntrustedError,
    SyntheticCore,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
    derive_core_request_id,
)
from tools_runtime.store import _TABLE_DDL_V1  # noqa: E402

AUTH = Authorization.of("demo.run")


class _Recorder:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.calls: list[tuple[str, int]] = []

    def hit(self, tag: str, value: int) -> int:
        with self.lock:
            self.calls.append((tag, value))
            return len(self.calls)

    def count(self, tag: str | None = None) -> int:
        with self.lock:
            if tag is None:
                return len(self.calls)
            return sum(1 for item_tag, _ in self.calls if item_tag == tag)


class ManagedSqliteIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp_path = tempfile.mkdtemp(prefix=".mi-", dir=str(ROOT_DIR))
        os.chmod(tmp_path, 0o700)
        self.addCleanup(
            lambda: shutil.rmtree(tmp_path, ignore_errors=True)
        )
        self.tmp = Path(tmp_path)
        self._socket_counter = 0

    def _socket_path(self) -> str:
        self._socket_counter += 1
        return str(self.tmp / f"s{self._socket_counter}")

    def _make_runtime(
        self,
        tools: list[ToolSpec],
        *,
        store: SqliteStore | None,
        cleanup_grace_s: float = 0.5,
    ) -> ToolRuntime:
        runtime = ToolRuntime(
            cleanup_grace_s=cleanup_grace_s, store=store
        )
        registered = runtime.register_plugin(
            PluginSpec("mi-plugin", tuple(tools))
        )
        self.assertEqual(registered.code, "PLUGIN_REGISTERED")
        self.assertEqual(runtime.start_plugin("mi-plugin").code, "STARTED")
        return runtime

    def _make_manager(
        self,
        runtime: ToolRuntime,
        *,
        max_concurrency: int = 2,
        max_queue_size: int = 4,
        max_terminal_history: int | None = None,
    ) -> AsyncTaskManager:
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=max_concurrency,
            max_queue_size=max_queue_size,
            shutdown_timeout_s=1.0,
            max_terminal_history=max_terminal_history,
        )
        self.addCleanup(
            lambda: self._quiet_shutdown(manager)
        )
        return manager

    @staticmethod
    def _quiet_shutdown(manager: AsyncTaskManager) -> None:
        try:
            manager.shutdown(timeout_s=1.0)
        except Exception:
            pass

    def _new_service(
        self,
        runtime: ToolRuntime,
        manager: AsyncTaskManager,
        binding: CoreHostBinding,
    ) -> LocalCoreService:
        service = LocalCoreService(
            self._socket_path(),
            runtime,
            manager,
            binding,
        )
        self.addCleanup(
            lambda: self._quiet_stop(service)
        )
        service.start()
        return service

    @staticmethod
    def _quiet_stop(service: LocalCoreService) -> None:
        try:
            service.stop(timeout_s=1.0)
        except Exception:
            pass

    def _core(self, service: LocalCoreService) -> SyntheticCore:
        core = SyntheticCore(
            service.socket_path,
            max_frame_bytes=65536,
            request_timeout_s=3.0,
        )
        self.addCleanup(core.close)
        return core

    def _wait_core(
        self,
        core: SyntheticCore,
        operation: str,
        tool_call_id: str,
        *,
        timeout: float = 3.0,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last: dict[str, Any] = {}
        while time.monotonic() < deadline:
            last = core.query_task(operation, tool_call_id)
            view = last.get("result")
            if isinstance(view, dict) and view.get("state") in (
                "terminal",
                "unknown",
                "not_found",
                "denied",
                "storage_error",
            ):
                return last
            time.sleep(0.01)
        raise AssertionError(f"task did not settle: {last}")

    @staticmethod
    def _secret_tool(
        tag: str, recorder: _Recorder
    ) -> ToolSpec:
        def handler(arguments: dict[str, Any], context: Any) -> Any:
            index = recorder.hit(tag, int(arguments["value"]))
            return {
                "value": arguments["value"],
                "secret": "MANAGED_RESULT_SECRET",
                "call": index,
            }

        return ToolSpec(
            "demo.secret",
            "Secret",
            {"value": ParamSpec("integer", required=False)},
            frozenset({"demo.run"}),
            handler,
        )

    @staticmethod
    def _other_tool(tag: str, recorder: _Recorder) -> ToolSpec:
        def handler(arguments: dict[str, Any], context: Any) -> Any:
            index = recorder.hit(tag, int(arguments.get("value", 0)))
            return {"value": arguments.get("value", 0), "call": index}

        return ToolSpec(
            "demo.other",
            "Other",
            {"value": ParamSpec("integer", required=False)},
            frozenset({"demo.run"}),
            handler,
        )

    # ------------------------------------------------------------------

    def test_v2_ownership_schema_and_atomic_claim_rules(self) -> None:
        db = self.tmp / "claims.sqlite3"
        store = SqliteStore(db)
        fp_a = "a" * 64
        fp_b = "b" * 64

        claimed = store.claim(
            "req-managed", "demo.secret", fp_a, ownership="managed"
        )
        self.assertEqual(
            (claimed.kind, claimed.outcome_code, claimed.ownership),
            ("claimed", None, "managed"),
        )
        for tool_id, fingerprint, ownership in (
            ("demo.secret", fp_a, "unmanaged"),
            ("demo.secret", fp_a, "managed"),
            ("demo.other", fp_b, "unmanaged"),
        ):
            result = store.claim(
                "req-managed",
                tool_id,
                fingerprint,
                ownership=ownership,
            )
            self.assertEqual(
                (result.kind, result.outcome_code, result.ownership),
                ("protected", None, "managed"),
            )
        lookup = store.lookup("req-managed", "demo.secret")
        self.assertEqual(
            (lookup.kind, lookup.outcome_code, lookup.ownership),
            ("protected", None, "managed"),
        )
        self.assertEqual(
            store.lookup("req-managed", "demo.other"),
            lookup,
        )
        invocation = store.lookup_invocation("req-managed")
        self.assertIsNotNone(invocation)
        assert invocation is not None
        self.assertEqual(
            (
                invocation.tool_id,
                invocation.fingerprint,
                invocation.phase,
                invocation.outcome_code,
                invocation.ownership,
            ),
            (None, None, None, None, "managed"),
        )
        self.assertIsNone(store.lookup_tool_id("req-managed"))

        # finish_terminal's legacy default/None only matches unmanaged rows.
        # It must never wildcard-complete a managed claimed row.
        for kwargs in (
            {},
            {"ownership": None},
            {"ownership": "unmanaged"},
        ):
            with self.assertRaises(StoreUntrustedError):
                store.finish_terminal(
                    "req-managed",
                    "demo.secret",
                    fp_a,
                    "OK",
                    **kwargs,
                )
            conn = sqlite3.connect(db)
            try:
                still_claimed = conn.execute(
                    "SELECT phase, outcome_code, ownership "
                    "FROM tool_requests WHERE request_id = ?",
                    ("req-managed",),
                ).fetchone()
            finally:
                conn.close()
            self.assertEqual(
                still_claimed, ("claimed", None, "managed")
            )
        with self.assertRaises(ValueError):
            store.finish_terminal(
                "req-managed",
                "demo.secret",
                fp_a,
                "OK",
                ownership="legacy",
            )
        store.finish_terminal(
            "req-managed",
            "demo.secret",
            fp_a,
            "OK",
            ownership="managed",
        )
        self.assertEqual(
            (
                store.lookup("req-managed", "demo.secret").kind,
                store.lookup("req-managed", "demo.secret").outcome_code,
            ),
            ("protected", None),
        )

        raw = store.claim("req-raw", "demo.secret", fp_b)
        self.assertEqual(
            (raw.kind, raw.outcome_code, raw.ownership),
            ("claimed", None, "unmanaged"),
        )
        managed_against_raw = store.claim(
            "req-raw",
            "demo.secret",
            fp_b,
            ownership="managed",
        )
        self.assertEqual(
            (
                managed_against_raw.kind,
                managed_against_raw.outcome_code,
                managed_against_raw.ownership,
            ),
            ("conflict", None, "unmanaged"),
        )
        raw_lookup = store.lookup("req-raw", "demo.secret")
        self.assertEqual(
            (raw_lookup.kind, raw_lookup.outcome_code, raw_lookup.ownership),
            ("unknown", None, "unmanaged"),
        )
        self.assertEqual(
            store.lookup_tool_id("req-raw"), "demo.secret"
        )
        conflict = store.claim(
            "req-raw", "demo.secret", fp_a
        )
        self.assertEqual(
            (conflict.kind, conflict.ownership),
            ("conflict", "unmanaged"),
        )
        with self.assertRaises(StoreUntrustedError):
            store.finish_terminal(
                "req-raw",
                "demo.secret",
                fp_b,
                "OK",
                ownership="managed",
            )
        # Legacy 4-argument calls (and explicit None) remain compatible only
        # for unmanaged rows.
        store.finish_terminal(
            "req-raw", "demo.secret", fp_b, "OK"
        )
        terminal = store.lookup("req-raw", "demo.secret")
        self.assertEqual(
            (terminal.kind, terminal.outcome_code, terminal.ownership),
            ("terminal", "OK", "unmanaged"),
        )
        raw_none = store.claim(
            "req-raw-none", "demo.secret", fp_a
        )
        self.assertEqual(
            (raw_none.kind, raw_none.ownership),
            ("claimed", "unmanaged"),
        )
        store.finish_terminal(
            "req-raw-none",
            "demo.secret",
            fp_a,
            "OK",
            ownership=None,
        )
        none_terminal = store.lookup(
            "req-raw-none", "demo.secret"
        )
        self.assertEqual(
            (
                none_terminal.kind,
                none_terminal.outcome_code,
                none_terminal.ownership,
            ),
            ("terminal", "OK", "unmanaged"),
        )
        with self.assertRaises(ValueError):
            store.claim(
                "req-bad", "demo.secret", fp_a, ownership="legacy"
            )

        conn = sqlite3.connect(db)
        try:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            rows = conn.execute(
                "SELECT request_id, ownership, phase, outcome_code "
                "FROM tool_requests ORDER BY request_id"
            ).fetchall()
        finally:
            conn.close()
        self.assertEqual(version, 2)
        self.assertEqual(
            rows,
            [
                ("req-managed", "managed", "terminal", "OK"),
                ("req-raw", "unmanaged", "terminal", "OK"),
                ("req-raw-none", "unmanaged", "terminal", "OK"),
            ],
        )

    def test_managed_restart_blocks_direct_runtime_manager_and_store_paths(
        self,
    ) -> None:
        db = self.tmp / "direct.sqlite3"
        rec1 = _Recorder()
        runtime1 = self._make_runtime(
            [
                self._secret_tool("r1.secret", rec1),
                self._other_tool("r1.other", rec1),
            ],
            store=SqliteStore(db),
        )
        manager1 = self._make_manager(runtime1)
        grant1 = manager1.issue_task_authorization(AUTH)
        request = ToolRequest(
            "req-direct-managed", "demo.secret", {"value": 7}
        )
        self.assertTrue(
            manager1.submit_task(request, grant1).accepted
        )
        done1 = manager1.wait_task(
            "req-direct-managed",
            "demo.secret",
            grant1,
            timeout_s=3.0,
        )
        self.assertEqual(
            (
                done1.status,
                done1.code,
                done1.receipt.result["secret"],  # type: ignore[union-attr,index]
            ),
            ("ok", "OK", "MANAGED_RESULT_SECRET"),
        )
        self.assertEqual(rec1.calls, [("r1.secret", 7)])
        manager1.shutdown(timeout_s=1.0)

        rec2 = _Recorder()
        runtime2 = self._make_runtime(
            [
                self._secret_tool("r2.secret", rec2),
                self._other_tool("r2.other", rec2),
            ],
            store=SqliteStore(db),
        )
        raw_query = runtime2.query_receipt(
            "req-direct-managed", "demo.secret", AUTH
        )
        self.assertEqual(
            (
                raw_query.state,
                raw_query.code,
                raw_query.result_available,
            ),
            ("not_found", "REQUEST_NOT_FOUND", False),
        )
        no_permission_query = runtime2.query_receipt(
            "req-direct-managed", "demo.secret", Authorization()
        )
        self.assertEqual(
            (no_permission_query.state, no_permission_query.code),
            ("denied", "PERMISSION_DENIED"),
        )
        for tool_id, arguments in (
            ("demo.secret", {"value": 7}),
            ("demo.secret", {"value": 999}),
            ("demo.other", {"value": 7}),
        ):
            denied = runtime2.invoke(
                ToolRequest(
                    "req-direct-managed", tool_id, arguments
                ),
                AUTH,
            )
            self.assertEqual(
                (denied.status, denied.code, denied.result),
                ("conflict", "REQUEST_CONFLICT", None),
            )
        no_permission = runtime2.invoke(request, Authorization())
        self.assertEqual(
            (no_permission.status, no_permission.code),
            ("denied", "PERMISSION_DENIED"),
        )
        self.assertEqual(rec2.count(), 0)

        manager2 = self._make_manager(runtime2)
        self.assertEqual(
            manager2.query_task(
                "req-direct-managed", "demo.secret", AUTH
            ).state,
            "not_found",
        )
        self.assertEqual(
            manager2.wait_task(
                "req-direct-managed",
                "demo.secret",
                AUTH,
                timeout_s=0.1,
            ).state,
            "not_found",
        )
        self.assertEqual(
            manager2.cancel_task(
                "req-direct-managed", "demo.secret", AUTH
            ).state,
            "not_found",
        )
        submitted_raw = manager2.submit_task(request, AUTH)
        self.assertTrue(submitted_raw.accepted)
        raw_done = manager2.wait_task(
            "req-direct-managed",
            "demo.secret",
            AUTH,
            timeout_s=3.0,
        )
        self.assertEqual(
            (raw_done.status, raw_done.code), ("conflict", "REQUEST_CONFLICT")
        )
        assert raw_done.receipt is not None
        self.assertIsNone(raw_done.receipt.result)
        self.assertEqual(
            runtime2.query_receipt(
                "req-direct-managed", "demo.secret", AUTH
            ).state,
            "not_found",
        )
        self.assertEqual(rec2.count(), 0)

        grant_new = manager2.issue_task_authorization(
            AUTH, name="same-name-grant"
        )
        self.assertEqual(
            (
                manager2.query_task(
                    "req-direct-managed", "demo.secret", grant_new
                ).state,
                manager2.query_task(
                    "req-direct-managed", "demo.secret", grant_new
                ).code,
            ),
            ("denied", "PERMISSION_DENIED"),
        )
        self.assertEqual(
            (
                manager2.cancel_task(
                    "req-direct-managed", "demo.secret", grant_new
                ).state,
                manager2.cancel_task(
                    "req-direct-managed", "demo.secret", grant_new
                ).code,
            ),
            ("denied", "PERMISSION_DENIED"),
        )
        denied_dup = manager2.submit_task(request, grant_new)
        self.assertFalse(denied_dup.accepted)
        self.assertEqual(
            (denied_dup.state, denied_dup.code),
            ("rejected", "PERMISSION_DENIED"),
        )

        rec3 = _Recorder()
        runtime3 = self._make_runtime(
            [self._secret_tool("r3.secret", rec3)],
            store=SqliteStore(db),
        )
        manager3 = self._make_manager(runtime3)
        grant_new3 = manager3.issue_task_authorization(
            AUTH, name="same-name-grant"
        )
        self.assertEqual(
            manager3.query_task(
                "req-direct-managed", "demo.secret", grant_new3
            ).state,
            "not_found",
        )
        self.assertEqual(
            manager3.cancel_task(
                "req-direct-managed", "demo.secret", grant_new3
            ).state,
            "not_found",
        )
        self.assertTrue(
            manager3.submit_task(request, grant_new3).accepted
        )
        conflict_new = manager3.wait_task(
            "req-direct-managed",
            "demo.secret",
            grant_new3,
            timeout_s=3.0,
        )
        self.assertEqual(
            (conflict_new.status, conflict_new.code),
            ("conflict", "REQUEST_CONFLICT"),
        )
        assert conflict_new.receipt is not None
        self.assertIsNone(conflict_new.receipt.result)
        self.assertEqual(rec2.count(), 0)
        self.assertEqual(rec3.count(), 0)

        store2 = SqliteStore(db)
        lookup2 = store2.lookup("req-direct-managed", "demo.secret")
        self.assertEqual(
            (lookup2.kind, lookup2.outcome_code, lookup2.ownership),
            ("protected", None, "managed"),
        )
        self.assertIsNone(store2.lookup_tool_id("req-direct-managed"))
        conn = sqlite3.connect(db)
        try:
            row = conn.execute(
                "SELECT phase, outcome_code, ownership "
                "FROM tool_requests WHERE request_id = ?",
                ("req-direct-managed",),
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(
            row, ("terminal", "OK", "managed")
        )
        self.assertNotIn(
            "MANAGED_RESULT_SECRET",
            json.dumps(
                (
                    raw_query.to_dict(),
                    raw_done.to_dict(),
                    conflict_new.to_dict(),
                )
            ),
        )

    def test_managed_restart_blocks_core_ipc_and_async_fallback(
        self,
    ) -> None:
        db = self.tmp / "ipc.sqlite3"
        rec1 = _Recorder()
        runtime1 = self._make_runtime(
            [
                self._secret_tool("ipc1.secret", rec1),
                self._other_tool("ipc1.other", rec1),
            ],
            store=SqliteStore(db),
        )
        manager1 = self._make_manager(runtime1)
        grant1 = manager1.issue_task_authorization(AUTH)
        service1 = self._new_service(
            runtime1,
            manager1,
            CoreHostBinding("scope-mi-ipc", grant1),
        )
        core1 = self._core(service1)
        self.assertTrue(
            core1.submit_task(
                "op-mi",
                "call-1",
                "demo.secret",
                {"value": 11},
            )["result"]["accepted"]
        )
        done1 = self._wait_core(core1, "op-mi", "call-1")
        self.assertEqual(
            (
                done1["result"]["code"],
                done1["result"]["receipt"]["result"]["secret"],
            ),
            ("OK", "MANAGED_RESULT_SECRET"),
        )
        self.assertEqual(rec1.count(), 1)
        core1.close()
        self.assertEqual(service1.stop(timeout_s=1.0).code, "CLOSED")
        manager1.shutdown(timeout_s=1.0)

        rec2 = _Recorder()
        runtime2 = self._make_runtime(
            [
                self._secret_tool("ipc2.secret", rec2),
                self._other_tool("ipc2.other", rec2),
            ],
            store=SqliteStore(db),
        )
        manager2 = self._make_manager(runtime2)
        service2 = self._new_service(
            runtime2,
            manager2,
            CoreHostBinding("scope-mi-ipc", AUTH),
        )
        core2 = self._core(service2)
        query_raw = core2.query_task("op-mi", "call-1")
        self.assertEqual(
            (
                query_raw["result"]["state"],
                query_raw["result"]["code"],
                query_raw["result"]["evidence"],
                query_raw["result"]["receipt"],
                query_raw["result"]["tool_id"],
                query_raw["result"]["result_available"],
            ),
            (
                "not_found",
                "REQUEST_NOT_FOUND",
                "none",
                None,
                None,
                False,
            ),
        )
        cancel_raw = core2.cancel_task("op-mi", "call-1")
        self.assertEqual(
            (
                cancel_raw["result"]["state"],
                cancel_raw["result"]["code"],
                cancel_raw["result"]["evidence"],
                cancel_raw["result"]["receipt"],
            ),
            ("not_found", "REQUEST_NOT_FOUND", "none", None),
        )
        for tool_id, arguments in (
            ("demo.secret", {"value": 11}),
            ("demo.secret", {"value": 999}),
            ("demo.other", {"value": 11}),
        ):
            rejected = core2.submit_task(
                "op-mi", "call-1", tool_id, arguments
            )
            view = rejected["result"]
            self.assertEqual(
                (
                    view["accepted"],
                    view["state"],
                    view["code"],
                    view["evidence"],
                    view["receipt"],
                ),
                (
                    False,
                    "rejected",
                    "PERMISSION_DENIED",
                    "none",
                    None,
                ),
            )
        self.assertEqual(
            core2.query_task("op-mi", "call-1")["result"]["state"],
            "not_found",
        )
        self.assertEqual(rec2.count(), 0)
        self.assertNotIn(
            "MANAGED_RESULT_SECRET",
            json.dumps(
                (query_raw, cancel_raw, rejected)
            ),
        )

        contract_no_perm = CoreToolContract(runtime2, manager2)
        no_perm_query = contract_no_perm.handle(
            {
                "version": 1,
                "message_id": "m-no-perm-q",
                "method": "query_task",
                "operation": "op-mi",
                "tool_call_id": "call-1",
            },
            CoreHostBinding("scope-mi-ipc", Authorization()),
        )
        self.assertEqual(
            (
                no_perm_query["result"]["state"],
                no_perm_query["result"]["code"],
                no_perm_query["result"]["evidence"],
            ),
            ("not_found", "REQUEST_NOT_FOUND", "none"),
        )
        no_perm_submit = contract_no_perm.handle(
            {
                "version": 1,
                "message_id": "m-no-perm-s",
                "method": "submit_task",
                "operation": "op-mi",
                "tool_call_id": "call-1",
                "tool_id": "demo.secret",
                "arguments": {"value": 11},
            },
            CoreHostBinding("scope-mi-ipc", Authorization()),
        )
        self.assertEqual(
            (
                no_perm_submit["result"]["accepted"],
                no_perm_submit["result"]["state"],
                no_perm_submit["result"]["code"],
                no_perm_submit["result"]["evidence"],
            ),
            (False, "rejected", "PERMISSION_DENIED", "none"),
        )
        self.assertEqual(rec2.count(), 0)

        request_id = derive_core_request_id("scope-mi-ipc", "op-mi", "call-1")
        manager3 = self._make_manager(runtime2)
        grant3 = manager3.issue_task_authorization(
            AUTH, name="same-name-grant"
        )
        contract3 = CoreToolContract(runtime2, manager3)
        self.assertEqual(
            contract3.handle(
                {
                    "version": 1,
                    "message_id": "m-g3-q",
                    "method": "query_task",
                    "operation": "op-mi",
                    "tool_call_id": "call-1",
                },
                CoreHostBinding("scope-mi-ipc", grant3),
            )["result"]["state"],
            "not_found",
        )
        self.assertTrue(
            manager3.submit_task(
                ToolRequest(
                    request_id, "demo.secret", {"value": 11}
                ),
                grant3,
            ).accepted
        )
        conflict3 = manager3.wait_task(
            request_id,
            "demo.secret",
            grant3,
            timeout_s=3.0,
        )
        self.assertEqual(
            (conflict3.status, conflict3.code),
            ("conflict", "REQUEST_CONFLICT"),
        )
        assert conflict3.receipt is not None
        self.assertIsNone(conflict3.receipt.result)
        conflict_view = contract3.handle(
            {
                "version": 1,
                "message_id": "m-g3-q2",
                "method": "query_task",
                "operation": "op-mi",
                "tool_call_id": "call-1",
            },
            CoreHostBinding("scope-mi-ipc", grant3),
        )
        self.assertEqual(
            (
                conflict_view["result"]["status"],
                conflict_view["result"]["code"],
                conflict_view["result"]["evidence"],
            ),
            ("conflict", "REQUEST_CONFLICT", "process"),
        )
        self.assertEqual(rec2.count(), 0)
        core2.close()
        self.assertEqual(service2.stop(timeout_s=1.0).code, "CLOSED")

    def test_managed_sqlite_process_backend_no_replay_across_restart(
        self,
    ) -> None:
        db = self.tmp / "process.sqlite3"
        trace1 = self.tmp / "trace1.log"
        trace2 = self.tmp / "trace2.log"
        executor1 = ProcessExecutor(
            max_processes=1,
            max_input_bytes=4096,
            max_output_bytes=4096,
            max_stderr_bytes=512,
            terminate_grace_s=0.05,
            close_timeout_s=1.0,
        )
        self.addCleanup(lambda: executor1.close(timeout_s=1.0))
        handler1 = executor1.bind_plugin(
            ProcessPluginSpec(
                "mi-proc-1",
                "process_synthetic_plugin",
                "handler",
                (str(TESTS_DIR),),
            )
        )
        runtime1 = self._make_runtime(
            [
                ToolSpec(
                    "demo.proc",
                    "Proc",
                    {
                        "mode": ParamSpec("string", required=False),
                        "value": ParamSpec("integer", required=False),
                        "trace_path": ParamSpec("string", required=False),
                    },
                    frozenset({"demo.run"}),
                    handler1,
                )
            ],
            store=SqliteStore(db),
        )
        manager1 = self._make_manager(runtime1, max_concurrency=1)
        grant1 = manager1.issue_task_authorization(AUTH)
        args1 = {
            "mode": "clean",
            "value": 7,
            "trace_path": str(trace1),
        }
        request = ToolRequest(
            "req-proc-managed", "demo.proc", args1
        )
        self.assertTrue(
            manager1.submit_task(request, grant1).accepted
        )
        done1 = manager1.wait_task(
            "req-proc-managed",
            "demo.proc",
            grant1,
            timeout_s=3.0,
        )
        self.assertEqual(
            (done1.status, done1.code, done1.receipt.result),  # type: ignore[union-attr]
            ("ok", "OK", {"value": 7, "mode": "clean"}),
        )
        self.assertEqual(
            len(trace1.read_text(encoding="utf-8").splitlines()), 1
        )
        stats1 = executor1.stats()
        self.assertEqual(
            (stats1.started, stats1.exited, stats1.active, stats1.live_children),
            (1, 1, 0, 0),
        )
        manager1.shutdown(timeout_s=1.0)
        self.assertEqual(executor1.close(timeout_s=1.0).code, "CLOSED")

        executor2 = ProcessExecutor(
            max_processes=1,
            max_input_bytes=4096,
            max_output_bytes=4096,
            max_stderr_bytes=512,
            terminate_grace_s=0.05,
            close_timeout_s=1.0,
        )
        self.addCleanup(lambda: executor2.close(timeout_s=1.0))
        handler2 = executor2.bind_plugin(
            ProcessPluginSpec(
                "mi-proc-2",
                "process_synthetic_plugin",
                "handler",
                (str(TESTS_DIR),),
            )
        )
        runtime2 = self._make_runtime(
            [
                ToolSpec(
                    "demo.proc",
                    "Proc",
                    {
                        "mode": ParamSpec("string", required=False),
                        "value": ParamSpec("integer", required=False),
                        "trace_path": ParamSpec("string", required=False),
                    },
                    frozenset({"demo.run"}),
                    handler2,
                )
            ],
            store=SqliteStore(db),
        )
        args2 = {
            "mode": "clean",
            "value": 7,
            "trace_path": str(trace2),
        }
        direct = runtime2.invoke(
            ToolRequest("req-proc-managed", "demo.proc", args2),
            AUTH,
        )
        self.assertEqual(
            (direct.status, direct.code, direct.result),
            ("conflict", "REQUEST_CONFLICT", None),
        )
        wrong = runtime2.invoke(
            ToolRequest(
                "req-proc-managed",
                "demo.proc",
                {
                    "mode": "clean",
                    "value": 999,
                    "trace_path": str(trace2),
                },
            ),
            AUTH,
        )
        self.assertEqual(
            (wrong.status, wrong.code, wrong.result),
            ("conflict", "REQUEST_CONFLICT", None),
        )
        manager2 = self._make_manager(runtime2, max_concurrency=1)
        grant_new = manager2.issue_task_authorization(
            AUTH, name="same-name-grant"
        )
        self.assertTrue(
            manager2.submit_task(
                ToolRequest("req-proc-managed", "demo.proc", args2),
                grant_new,
            ).accepted
        )
        conflict_new = manager2.wait_task(
            "req-proc-managed",
            "demo.proc",
            grant_new,
            timeout_s=3.0,
        )
        self.assertEqual(
            (conflict_new.status, conflict_new.code),
            ("conflict", "REQUEST_CONFLICT"),
        )
        assert conflict_new.receipt is not None
        self.assertIsNone(conflict_new.receipt.result)
        self.assertFalse(trace2.exists())
        stats2 = executor2.stats()
        self.assertEqual(
            (stats2.started, stats2.exited, stats2.active, stats2.live_children),
            (0, 0, 0, 0),
        )
        conn = sqlite3.connect(db)
        try:
            row = conn.execute(
                "SELECT phase, outcome_code, ownership "
                "FROM tool_requests WHERE request_id = ?",
                ("req-proc-managed",),
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row, ("terminal", "OK", "managed"))
        self.assertEqual(
            len(trace1.read_text(encoding="utf-8").splitlines()), 1
        )

    def test_v1_legacy_records_migrate_without_fabricated_ownership_and_fail_closed(
        self,
    ) -> None:
        db = self.tmp / "legacy-v1.sqlite3"
        fp_a = "a" * 64
        fp_b = "b" * 64
        conn = sqlite3.connect(db)
        try:
            conn.execute(_TABLE_DDL_V1)
            conn.execute(
                "INSERT INTO tool_requests VALUES (?, ?, ?, 'terminal', 'OK')",
                ("req-old-ok", "demo.secret", fp_a),
            )
            conn.execute(
                "INSERT INTO tool_requests VALUES (?, ?, ?, 'claimed', NULL)",
                ("req-old-claimed", "demo.secret", fp_b),
            )
            conn.execute("PRAGMA user_version = 1")
            conn.commit()
        finally:
            conn.close()

        store = SqliteStore(db)
        self.assertEqual(
            store.lookup("req-old-ok", "demo.secret").kind, "legacy"
        )
        self.assertEqual(
            store.lookup("req-old-ok", "demo.other").kind, "legacy"
        )
        invocation = store.lookup_invocation("req-old-ok")
        assert invocation is not None
        self.assertEqual(
            (
                invocation.tool_id,
                invocation.fingerprint,
                invocation.ownership,
            ),
            (None, None, "legacy"),
        )
        self.assertIsNone(store.lookup_tool_id("req-old-ok"))
        for kwargs in (
            {},
            {"ownership": None},
            {"ownership": "unmanaged"},
            {"ownership": "managed"},
        ):
            with self.assertRaises(StoreUntrustedError):
                store.finish_terminal(
                    "req-old-claimed",
                    "demo.secret",
                    fp_b,
                    "OK",
                    **kwargs,
                )

        rec = _Recorder()
        runtime = self._make_runtime(
            [self._secret_tool("legacy.secret", rec)],
            store=SqliteStore(db),
        )
        old_ok_query = runtime.query_receipt(
            "req-old-ok", "demo.secret", AUTH
        )
        old_claimed_query = runtime.query_receipt(
            "req-old-claimed", "demo.secret", AUTH
        )
        for query in (old_ok_query, old_claimed_query):
            self.assertEqual(
                (
                    query.state,
                    query.code,
                    query.result_available,
                ),
                ("storage_error", "STORE_UNTRUSTED", False),
            )
        self.assertEqual(rec.count(), 0)
        conn = sqlite3.connect(db)
        try:
            self.assertEqual(
                conn.execute("PRAGMA user_version").fetchone()[0], 1
            )
            self.assertEqual(
                [
                    row[1]
                    for row in conn.execute(
                        "PRAGMA table_info(tool_requests)"
                    )
                ],
                [
                    "request_id",
                    "tool_id",
                    "fingerprint",
                    "phase",
                    "outcome_code",
                ],
            )
        finally:
            conn.close()

        replay_old = runtime.invoke(
            ToolRequest(
                "req-old-ok", "demo.secret", {"value": 1}
            ),
            AUTH,
        )
        self.assertEqual(
            (replay_old.status, replay_old.code, replay_old.result),
            ("storage_error", "STORE_UNTRUSTED", None),
        )
        self.assertEqual(rec.count(), 0)
        conn = sqlite3.connect(db)
        try:
            self.assertEqual(
                conn.execute("PRAGMA user_version").fetchone()[0], 2
            )
            rows = conn.execute(
                "SELECT request_id, phase, outcome_code, ownership "
                "FROM tool_requests ORDER BY request_id"
            ).fetchall()
        finally:
            conn.close()
        self.assertEqual(
            rows,
            [
                ("req-old-claimed", "claimed", None, None),
                ("req-old-ok", "terminal", "OK", None),
            ],
        )
        for kwargs in (
            {},
            {"ownership": None},
            {"ownership": "unmanaged"},
            {"ownership": "managed"},
        ):
            with self.assertRaises(StoreUntrustedError):
                store.finish_terminal(
                    "req-old-claimed",
                    "demo.secret",
                    fp_b,
                    "OK",
                    **kwargs,
                )
        conn = sqlite3.connect(db)
        try:
            self.assertEqual(
                conn.execute(
                    "SELECT phase, outcome_code, ownership "
                    "FROM tool_requests WHERE request_id = ?",
                    ("req-old-claimed",),
                ).fetchone(),
                ("claimed", None, None),
            )
        finally:
            conn.close()
        still_legacy = runtime.invoke(
            ToolRequest(
                "req-old-claimed", "demo.secret", {"value": 2}
            ),
            AUTH,
        )
        self.assertEqual(
            (still_legacy.status, still_legacy.code, still_legacy.result),
            ("storage_error", "STORE_UNTRUSTED", None),
        )
        self.assertEqual(rec.count(), 0)

        fresh = runtime.invoke(
            ToolRequest(
                "req-new-unmanaged", "demo.secret", {"value": 3}
            ),
            AUTH,
        )
        self.assertEqual(
            (fresh.status, fresh.code, fresh.result["value"]),  # type: ignore[index]
            ("ok", "OK", 3),
        )
        self.assertEqual(rec.count("legacy.secret"), 1)
        manager = self._make_manager(runtime)
        grant = manager.issue_task_authorization(AUTH)
        self.assertTrue(
            manager.submit_task(
                ToolRequest(
                    "req-new-managed", "demo.secret", {"value": 4}
                ),
                grant,
            ).accepted
        )
        managed = manager.wait_task(
            "req-new-managed",
            "demo.secret",
            grant,
            timeout_s=3.0,
        )
        self.assertEqual(
            (managed.status, managed.code), ("ok", "OK")
        )
        self.assertEqual(
            runtime.query_receipt(
                "req-new-managed", "demo.secret", AUTH
            ).state,
            "not_found",
        )
        self.assertEqual(
            runtime.invoke(
                ToolRequest(
                    "req-new-managed", "demo.secret", {"value": 4}
                ),
                AUTH,
            ).code,
            "REQUEST_CONFLICT",
        )
        self.assertEqual(rec.count("legacy.secret"), 2)
        conn = sqlite3.connect(db)
        try:
            ownerships = dict(
                conn.execute(
                    "SELECT request_id, ownership FROM tool_requests"
                ).fetchall()
            )
        finally:
            conn.close()
        self.assertIsNone(ownerships["req-old-ok"])
        self.assertIsNone(ownerships["req-old-claimed"])
        self.assertEqual(ownerships["req-new-unmanaged"], "unmanaged")
        self.assertEqual(ownerships["req-new-managed"], "managed")

    def test_concurrent_claims_preserve_atomic_ownership_and_one_execution(
        self,
    ) -> None:
        db = self.tmp / "concurrent.sqlite3"
        calls: list[tuple[str, int]] = []
        call_lock = threading.Lock()

        def make_runtime(tag: str) -> ToolRuntime:
            def handler(
                arguments: dict[str, Any], context: Any
            ) -> Any:
                with call_lock:
                    calls.append((tag, int(arguments["value"])))
                return {"tag": tag, "value": arguments["value"]}

            return self._make_runtime(
                [
                    ToolSpec(
                        "demo.count",
                        "Count",
                        {"value": ParamSpec("integer", required=False)},
                        frozenset({"demo.run"}),
                        handler,
                    )
                ],
                store=SqliteStore(db),
            )

        raw_runtime = make_runtime("raw")
        managed_runtime = make_runtime("managed")
        managed_manager = self._make_manager(managed_runtime)
        managed_grant = managed_manager.issue_task_authorization(AUTH)
        barrier = threading.Barrier(2)
        raw_box: dict[str, Any] = {}
        managed_box: dict[str, Any] = {}

        def run_raw() -> None:
            barrier.wait(timeout=2.0)
            raw_box["result"] = raw_runtime.invoke(
                ToolRequest(
                    "req-race-raw-managed",
                    "demo.count",
                    {"value": 1},
                ),
                AUTH,
            )

        def run_managed() -> None:
            barrier.wait(timeout=2.0)
            managed_manager.submit_task(
                ToolRequest(
                    "req-race-raw-managed",
                    "demo.count",
                    {"value": 1},
                ),
                managed_grant,
            )
            managed_box["result"] = managed_manager.wait_task(
                "req-race-raw-managed",
                "demo.count",
                managed_grant,
                timeout_s=3.0,
            )

        raw_thread = threading.Thread(target=run_raw)
        managed_thread = threading.Thread(target=run_managed)
        raw_thread.start()
        managed_thread.start()
        raw_thread.join(4.0)
        managed_thread.join(4.0)
        self.assertFalse(raw_thread.is_alive())
        self.assertFalse(managed_thread.is_alive())
        self.assertEqual(len(calls), 1)
        raw_result = raw_box["result"]
        managed_result = managed_box["result"]
        if raw_result.code == "OK":
            self.assertEqual(
                (managed_result.status, managed_result.code),
                ("conflict", "REQUEST_CONFLICT"),
            )
            expected_ownership = "unmanaged"
        else:
            self.assertEqual(
                (raw_result.status, raw_result.code),
                ("conflict", "REQUEST_CONFLICT"),
            )
            self.assertEqual(managed_result.code, "OK")
            expected_ownership = "managed"
        conn = sqlite3.connect(db)
        try:
            row = conn.execute(
                "SELECT ownership FROM tool_requests WHERE request_id = ?",
                ("req-race-raw-managed",),
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row, (expected_ownership,))
        self.assertEqual(managed_manager.query_task(
            "req-race-raw-managed", "demo.count", AUTH
        ).state, "denied")
        self.assertEqual(managed_manager.query_task(
            "req-race-raw-managed", "demo.count", AUTH
        ).code, "PERMISSION_DENIED")

        runtime_a = make_runtime("managed-a")
        runtime_b = make_runtime("managed-b")
        manager_a = self._make_manager(runtime_a)
        manager_b = self._make_manager(runtime_b)
        grant_a = manager_a.issue_task_authorization(AUTH)
        grant_b = manager_b.issue_task_authorization(AUTH)
        barrier2 = threading.Barrier(2)
        boxes: dict[str, Any] = {}

        def run_managed_side(
            key: str,
            runtime: ToolRuntime,
            manager: AsyncTaskManager,
            grant: Any,
        ) -> None:
            barrier2.wait(timeout=2.0)
            manager.submit_task(
                ToolRequest(
                    "req-race-managed-managed",
                    "demo.count",
                    {"value": 2},
                ),
                grant,
            )
            boxes[key] = manager.wait_task(
                "req-race-managed-managed",
                "demo.count",
                grant,
                timeout_s=3.0,
            )

        threads = [
            threading.Thread(
                target=run_managed_side,
                args=("a", runtime_a, manager_a, grant_a),
            ),
            threading.Thread(
                target=run_managed_side,
                args=("b", runtime_b, manager_b, grant_b),
            ),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(4.0)
            self.assertFalse(thread.is_alive())
        self.assertEqual(len(calls), 2)
        codes = sorted(
            (boxes["a"].status, boxes["b"].status)
        )
        self.assertEqual(codes, ["conflict", "ok"])
        conn = sqlite3.connect(db)
        try:
            row = conn.execute(
                "SELECT ownership FROM tool_requests WHERE request_id = ?",
                ("req-race-managed-managed",),
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row, ("managed",))

        runtime_r1 = make_runtime("raw-1")
        runtime_r2 = make_runtime("raw-2")
        barrier3 = threading.Barrier(2)
        raw_boxes: dict[str, Any] = {}

        def run_raw_side(
            key: str, runtime: ToolRuntime
        ) -> None:
            barrier3.wait(timeout=2.0)
            raw_boxes[key] = runtime.invoke(
                ToolRequest(
                    "req-race-raw-raw",
                    "demo.count",
                    {"value": 3},
                ),
                AUTH,
            )

        raw_threads = [
            threading.Thread(
                target=run_raw_side, args=("a", runtime_r1)
            ),
            threading.Thread(
                target=run_raw_side, args=("b", runtime_r2)
            ),
        ]
        for thread in raw_threads:
            thread.start()
        for thread in raw_threads:
            thread.join(4.0)
            self.assertFalse(thread.is_alive())
        self.assertEqual(len(calls), 3)
        self.assertEqual(
            sum(1 for box in raw_boxes.values() if box.status == "ok"),
            1,
        )
        for box in raw_boxes.values():
            self.assertIn(
                (box.status, box.code),
                (
                    ("ok", "OK"),
                    ("terminal_summary", "OK"),
                    ("unknown", "OUTCOME_UNKNOWN"),
                ),
            )
        manager_a.shutdown(timeout_s=1.0)
        manager_b.shutdown(timeout_s=1.0)
        managed_manager.shutdown(timeout_s=1.0)

    def test_ownership_tamper_storage_error_rejects_without_success(
        self,
    ) -> None:
        db = self.tmp / "tamper.sqlite3"
        rec1 = _Recorder()
        runtime1 = self._make_runtime(
            [self._secret_tool("tamper.r1", rec1)],
            store=SqliteStore(db),
        )
        manager1 = self._make_manager(runtime1)
        grant1 = manager1.issue_task_authorization(AUTH)
        self.assertTrue(
            manager1.submit_task(
                ToolRequest(
                    "req-tamper", "demo.secret", {"value": 5}
                ),
                grant1,
            ).accepted
        )
        done = manager1.wait_task(
            "req-tamper", "demo.secret", grant1, timeout_s=3.0
        )
        self.assertEqual((done.status, done.code), ("ok", "OK"))
        self.assertEqual(rec1.count(), 1)
        manager1.shutdown(timeout_s=1.0)

        conn = sqlite3.connect(db)
        try:
            conn.execute("PRAGMA ignore_check_constraints = ON")
            conn.execute(
                "UPDATE tool_requests SET ownership = ? WHERE request_id = ?",
                ("corrupt", "req-tamper"),
            )
            conn.commit()
        finally:
            conn.close()
        store = SqliteStore(db)
        with self.assertRaises(StoreUntrustedError):
            store.lookup("req-tamper", "demo.secret")
        with self.assertRaises(StoreUntrustedError):
            store.lookup_invocation("req-tamper")
        with self.assertRaises(StoreUntrustedError):
            store.claim(
                "req-tamper",
                "demo.secret",
                "b" * 64,
                ownership="unmanaged",
            )

        rec2 = _Recorder()
        runtime2 = self._make_runtime(
            [self._secret_tool("tamper.r2", rec2)],
            store=SqliteStore(db),
        )
        refused = runtime2.invoke(
            ToolRequest(
                "req-tamper", "demo.secret", {"value": 5}
            ),
            AUTH,
        )
        self.assertEqual(
            (refused.status, refused.code, refused.result),
            ("storage_error", "STORE_UNTRUSTED", None),
        )
        query = runtime2.query_receipt(
            "req-tamper", "demo.secret", AUTH
        )
        self.assertEqual(
            (query.state, query.code, query.result_available),
            ("storage_error", "STORE_UNTRUSTED", False),
        )
        manager2 = self._make_manager(runtime2)
        grant2 = manager2.issue_task_authorization(AUTH)
        self.assertTrue(
            manager2.submit_task(
                ToolRequest(
                    "req-tamper", "demo.secret", {"value": 5}
                ),
                grant2,
            ).accepted
        )
        refused_task = manager2.wait_task(
            "req-tamper", "demo.secret", grant2, timeout_s=3.0
        )
        self.assertEqual(
            (refused_task.status, refused_task.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        assert refused_task.receipt is not None
        self.assertIsNone(refused_task.receipt.result)
        self.assertEqual(rec2.count(), 0)
        conn = sqlite3.connect(db)
        try:
            ownership = conn.execute(
                "SELECT ownership FROM tool_requests WHERE request_id = ?",
                ("req-tamper",),
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(ownership, ("corrupt",))


if __name__ == "__main__":
    unittest.main()
