"""Stage-15 domain-I/O fairness, cancellation/close and CLI regressions."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools_runtime as tr  # noqa: E402
from tools_runtime.models import CancellationToken  # noqa: E402
from tools_runtime.store import (  # noqa: E402
    _FairRWGate,
    _wait_cancellation_scope,
    StoreWaitCancelled,
)

TOOL_ID = "diag.echo"
PERMISSION = "diag.run"
HOST_BYTES = 8 * 1024 * 1024
HOST_PAGES = 2048
COLD_BYTES = 32 * 1024 * 1024
COLD_PAGES = 8192


def _wait_until(predicate: Any, timeout_s: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.002)
    return bool(predicate())


def _wait_manager_idle(manager: Any, timeout_s: float = 2.0) -> bool:
    def idle() -> bool:
        stats = manager.stats().to_dict()
        return (
            stats.get("queued_tasks", 0) == 0
            and stats.get("running_tasks", 0) == 0
            and stats.get("active_dispatches", 0) == 0
            and stats.get("cleaning_tasks", 0) == 0
        )

    return _wait_until(idle, timeout_s)


class DomainIOConcurrencyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(
            tempfile.mkdtemp(prefix=".dic-", dir=str(ROOT))
        )
        os.chmod(self.tmp, 0o700)
        self._stores: list[Any] = []
        self._managers: list[Any] = []
        self._services: list[Any] = []
        self._clients: list[Any] = []

    def tearDown(self) -> None:
        for client in reversed(self._clients):
            try:
                client.close()
            except Exception:
                pass
        for service in reversed(self._services):
            try:
                service.stop(timeout_s=0.5)
            except Exception:
                pass
        for manager in reversed(self._managers):
            try:
                manager.shutdown(timeout_s=0.5)
            except Exception:
                pass
        for store in reversed(self._stores):
            try:
                store.close()
            except Exception:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _pair(
        self,
        label: str,
        *,
        handler: Any | None = None,
        max_read_connections: int | None = None,
        manager_max_concurrency: int = 1,
        with_manager: bool = False,
    ) -> dict[str, Any]:
        directory = self.tmp / label
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        host_options: dict[str, Any] = {
            "page_size": 4096,
            "max_bytes": HOST_BYTES,
            "max_pages": HOST_PAGES,
            "journal_reserve_pages": 8,
            "insert_headroom_pages": 2,
            "busy_timeout_s": 0.05,
        }
        if max_read_connections is not None:
            host_options["max_domain_read_connections"] = (
                max_read_connections
            )
        host = tr.SqliteStore(str(directory / "host.sqlite3"), **host_options)
        cold = tr.SqliteHistoryStore(
            str(directory / "cold.sqlite3"),
            page_size=4096,
            max_bytes=COLD_BYTES,
            max_pages=COLD_PAGES,
            journal_reserve_pages=8,
            insert_headroom_pages=2,
            reliable_history=True,
            busy_timeout_s=0.05,
        )
        self._stores.extend((host, cold))
        bind = tr.pair_runtime_domains(host, cold)
        self.assertEqual(bind.get("status"), "ok")
        counts: dict[int, int] = {}
        lock = threading.Lock()
        entered = threading.Event()

        def default_handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            with lock:
                counts[value] = counts.get(value, 0) + 1
            if value == -1:
                entered.set()
                context.cancellation.wait(2.0)
            return {"value": value}

        runtime = tr.ToolRuntime(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
            max_full_receipts=64,
            seal_compacted_requests=True,
            evict_durable_requests=True,
        )
        reg = runtime.register_plugin(
            tr.PluginSpec(
                f"{label}-plugin",
                (
                    tr.ToolSpec(
                        TOOL_ID,
                        "Synthetic test tool.",
                        {"value": tr.ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler if handler is not None else default_handler,
                    ),
                ),
            )
        )
        self.assertEqual(reg.code, "PLUGIN_REGISTERED")
        self.assertEqual(
            runtime.start_plugin(f"{label}-plugin").code, "STARTED"
        )
        auth = tr.Authorization.of(PERMISSION)
        manager = None
        if with_manager:
            manager = tr.AsyncTaskManager(
                runtime,
                max_concurrency=manager_max_concurrency,
                max_queue_size=8,
                shutdown_timeout_s=1.0,
                max_terminal_history=32,
                seal_terminal_tasks=True,
                compact_retired_grants=True,
                max_retired_grants=2048,
                max_tracked_tasks=128,
                history_store=cold,
                history_keep_terminal=8,
            )
            self._managers.append(manager)
        return {
            "directory": directory,
            "host": host,
            "cold": cold,
            "runtime": runtime,
            "manager": manager,
            "auth": auth,
            "counts": counts,
            "count_lock": lock,
            "entered": entered,
        }

    def test_fair_gate_fifo_reader_batch_writer_exclusive_and_stats(self) -> None:
        gate = _FairRWGate(max_readers=2)
        main_cm = gate.write()
        main_cm.__enter__()
        log: list[str] = []
        log_lock = threading.Lock()
        entered_events = {
            name: threading.Event()
            for name in ("r1", "r2", "w2", "r3")
        }
        release_events = {
            name: threading.Event()
            for name in ("r1", "r2", "w2", "r3")
        }
        done_events = {
            name: threading.Event()
            for name in ("r1", "r2", "w2", "r3")
        }
        threads: list[threading.Thread] = []

        def waiter(name: str, kind: str) -> None:
            try:
                cm = gate.read() if kind == "read" else gate.write()
                with cm:
                    with log_lock:
                        log.append(name)
                    entered_events[name].set()
                    release_events.get(name, threading.Event()).wait(3.0)
            finally:
                done_events[name].set()

        try:
            expected_queued = 0
            for name, kind in (
                ("r1", "read"),
                ("r2", "read"),
                ("w2", "write"),
                ("r3", "read"),
            ):
                thread = threading.Thread(
                    target=waiter, args=(name, kind), daemon=True
                )
                threads.append(thread)
                thread.start()
                expected_queued += 1
                self.assertTrue(
                    _wait_until(
                        lambda n=expected_queued: gate.stats()["queued"] == n
                    )
                )
            main_cm.__exit__(None, None, None)
            main_cm = None
            self.assertTrue(entered_events["r1"].wait(1.0))
            self.assertTrue(entered_events["r2"].wait(1.0))
            self.assertTrue(
                _wait_until(
                    lambda: gate.stats()["max_concurrent_readers"] == 2
                )
            )
            self.assertFalse(entered_events["w2"].is_set())
            self.assertFalse(entered_events["r3"].is_set())
            release_events["r1"].set()
            self.assertTrue(done_events["r1"].wait(1.0))
            time.sleep(0.03)
            self.assertFalse(entered_events["w2"].is_set())
            self.assertFalse(entered_events["r3"].is_set())
            release_events["r2"].set()
            self.assertTrue(entered_events["w2"].wait(1.0))
            self.assertFalse(entered_events["r3"].is_set())
            release_events["w2"].set()
            self.assertTrue(entered_events["r3"].wait(1.0))
            release_events["r3"].set()
            self.assertTrue(done_events["r3"].wait(1.0))
            for thread in threads:
                thread.join(timeout=1.0)
                self.assertFalse(thread.is_alive())
            self.assertEqual(log[:2], log[:2])
            self.assertEqual(set(log[:2]), {"r1", "r2"})
            self.assertEqual(log[2:], ["w2", "r3"])
            stats = gate.stats()
            self.assertEqual(stats["max_queued"], 4)
            self.assertEqual(stats["max_concurrent_readers"], 2)
            self.assertNotIn("fifo", stats)
            self.assertEqual(
                stats["fairness_mode"], "fifo_min_ticket_checked"
            )
            self.assertIn("fairness_scope", stats)
            self.assertEqual(stats["fairness_violations"], 0)
            self.assertEqual(stats["fairness_violation_samples"], [])
            self.assertEqual(stats["fairness_checked_grants"], 4)
            self.assertEqual(stats["queued_grants"], 4)
            samples = stats["grant_order_samples"]
            self.assertEqual(len(samples), 4)
            self.assertEqual(
                [sample["ticket"] for sample in samples], [1, 2, 3, 4]
            )
            self.assertTrue(
                all(sample["order_ok"] is True for sample in samples)
            )
            self.assertEqual(stats["active_readers"], 0)
            self.assertFalse(stats["writer_active"])
            self.assertEqual(stats["queued"], 0)
            self.assertGreaterEqual(stats["readers_acquired"], 3)
            self.assertGreaterEqual(stats["writers_acquired"], 2)
        finally:
            if main_cm is not None:
                main_cm.__exit__(None, None, None)
            for event in release_events.values():
                event.set()
            for thread in threads:
                thread.join(timeout=1.0)

    def test_fair_gate_cancellation_and_wait_scope_wake_without_grant(self) -> None:
        gate = _FairRWGate(max_readers=2)
        main_cm = gate.write()
        main_cm.__enter__()
        entered = threading.Event()
        outcome: dict[str, Any] = {}

        def cancelled_reader() -> None:
            token = CancellationToken()
            outcome["token"] = token
            try:
                with _wait_cancellation_scope(token):
                    with gate.read():
                        entered.set()
            except BaseException as exc:
                outcome["error_type"] = type(exc).__name__
                outcome["reason"] = getattr(exc, "reason", None)
                outcome["wait_cancelled"] = getattr(
                    exc, "wait_cancelled", False
                )

        thread = threading.Thread(target=cancelled_reader, daemon=True)
        try:
            thread.start()
            self.assertTrue(_wait_until(lambda: gate.stats()["queued"] == 1))
            token = outcome["token"]
            started = time.perf_counter()
            token.cancel("test-cancel")
            thread.join(timeout=1.0)
            elapsed = time.perf_counter() - started
            self.assertFalse(thread.is_alive())
            self.assertLess(elapsed, 0.5)
            self.assertFalse(entered.is_set())
            self.assertEqual(outcome["error_type"], StoreWaitCancelled.__name__)
            self.assertEqual(outcome["reason"], "test-cancel")
            self.assertTrue(outcome["wait_cancelled"])
            stats = gate.stats()
            self.assertEqual(stats["canceled_waiters"], 1)
            self.assertEqual(stats["queued"], 0)
            self.assertEqual(stats["active_readers"], 0)

            # Pre-cancelled token fails immediately without enqueue/grant.
            already = CancellationToken()
            already.cancel("pre-cancelled")
            with self.assertRaises(StoreWaitCancelled) as ctx:
                with _wait_cancellation_scope(already):
                    with gate.write():
                        pass
            self.assertEqual(ctx.exception.reason, "pre-cancelled")
            self.assertEqual(gate.stats()["active_readers"], 0)
            self.assertEqual(gate.stats()["queued"], 0)
        finally:
            main_cm.__exit__(None, None, None)
            if "token" in outcome:
                outcome["token"].cancel("test-cleanup")
            thread.join(timeout=1.0)
        with gate.read():
            pass
        stats = gate.stats()
        self.assertEqual(stats["canceled_waiters"], 1)
        self.assertEqual(stats["aborted_waiters"], 0)
        self.assertEqual(stats["queued"], 0)
        self.assertFalse(stats["writer_active"])
        self.assertEqual(stats["active_readers"], 0)

    def test_bounded_read_pool_reuses_connections_and_close_invalidates_all(self) -> None:
        ctx = self._pair("pool", max_read_connections=4)
        host = ctx["host"]
        # Initialize database page size through a real claim/finish pair.
        self.assertEqual(
            host.claim("pool-init", TOOL_ID, "a" * 64).kind, "claimed"
        )
        host.finish_terminal("pool-init", TOOL_ID, "a" * 64, "OK")
        barrier = threading.Barrier(4)
        release = threading.Event()
        conns: list[Any] = []
        errors: list[str] = []
        lock = threading.Lock()

        def reader() -> None:
            try:
                with host._domain_readonly_connection() as conn:
                    with lock:
                        conns.append(conn)
                    barrier.wait(timeout=2.0)
                    release.wait(2.0)
            except BaseException as exc:
                with lock:
                    errors.append(type(exc).__name__)

        threads = [
            threading.Thread(target=reader, daemon=True) for _ in range(4)
        ]
        try:
            for thread in threads:
                thread.start()
            self.assertTrue(
                _wait_until(
                    lambda: host.domain_io_gate_stats()[
                        "active_readers"
                    ]
                    == 4
                )
            )
            stats = host.domain_io_gate_stats()
            self.assertEqual(stats["max_concurrent_readers"], 4)
            self.assertEqual(stats["read_pool_size"], 4)
            self.assertEqual(stats["read_slots_in_use"], 4)
            self.assertEqual(stats["read_connections_created"], 4)
            self.assertEqual(stats["read_connections_cached"], 4)
            self.assertEqual(len(set(id(c) for c in conns)), 4)
            # close() while readers are active returns immediately and marks
            # active slots close-on-release without closing underneath them.
            started = time.perf_counter()
            host.close()
            self.assertLess(time.perf_counter() - started, 0.1)
            release.set()
            for thread in threads:
                thread.join(timeout=1.0)
                self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            after = host.domain_io_gate_stats()
            self.assertEqual(after["read_slots_in_use"], 0)
            self.assertEqual(after["read_connections_cached"], 0)
            self.assertEqual(after["read_connections_closed"], 4)
            for conn in conns:
                with self.assertRaises(sqlite3.ProgrammingError):
                    conn.execute("SELECT 1")
            # Reuse after close opens a fresh slot0 connection.
            with host._domain_readonly_connection() as fresh:
                self.assertEqual(
                    fresh.execute("SELECT 1").fetchone()[0], 1
                )
            self.assertGreaterEqual(
                host.domain_io_gate_stats()["read_connections_cached"], 1
            )
        finally:
            release.set()
            for thread in threads:
                thread.join(timeout=1.0)

    def test_store_close_wakes_queued_query_then_recovers(self) -> None:
        ctx = self._pair("storeclose", with_manager=False)
        host = ctx["host"]
        runtime = ctx["runtime"]
        auth = ctx["auth"]
        warm = runtime.invoke(
            tr.ToolRequest("sc-warm", TOOL_ID, {"value": 0}), auth
        )
        self.assertEqual((warm.status, warm.code), ("ok", "OK"))
        with ctx["count_lock"]:
            ctx["counts"].clear()
        original = host._finish_terminal_impl
        entered = threading.Event()
        release = threading.Event()
        fired = {"value": False}

        def slow_finish(*args: Any, **kwargs: Any) -> Any:
            if not fired["value"]:
                fired["value"] = True
                conn = sqlite3.connect(host.path, timeout=5.0)
                try:
                    conn.execute("BEGIN EXCLUSIVE")
                    entered.set()
                    release.wait(3.0)
                finally:
                    conn.rollback()
                    conn.close()
            return original(*args, **kwargs)

        host._finish_terminal_impl = slow_finish  # type: ignore[method-assign]
        writer_box: dict[str, Any] = {}
        reader_box: dict[str, Any] = {}

        def writer() -> None:
            receipt = runtime.invoke(
                tr.ToolRequest("sc-slow", TOOL_ID, {"value": 1}), auth
            )
            writer_box["status"] = receipt.status
            writer_box["code"] = receipt.code

        def reader() -> None:
            query = runtime.query_receipt("sc-warm", TOOL_ID, auth)
            reader_box["state"] = query.state
            reader_box["code"] = query.code

        writer_thread = threading.Thread(target=writer, daemon=True)
        reader_thread = threading.Thread(target=reader, daemon=True)
        try:
            writer_thread.start()
            self.assertTrue(entered.wait(2.0))
            reader_thread.start()
            self.assertTrue(
                _wait_until(
                    lambda: host.domain_io_gate_stats()["queued"] == 1
                )
            )
            started = time.perf_counter()
            host.close()
            close_elapsed = time.perf_counter() - started
            reader_thread.join(timeout=0.5)
            self.assertFalse(reader_thread.is_alive())
            self.assertLess(close_elapsed, 0.1)
            self.assertEqual(
                (reader_box.get("state"), reader_box.get("code")),
                ("storage_error", "STORAGE_UNAVAILABLE"),
            )
            release.set()
            writer_thread.join(timeout=2.0)
            self.assertFalse(writer_thread.is_alive())
            self.assertEqual(
                (writer_box.get("status"), writer_box.get("code")),
                ("ok", "OK"),
            )
            stats = host.domain_io_gate_stats()
            self.assertGreaterEqual(stats["aborted_waiters"], 1)
            self.assertEqual(stats["read_slots_in_use"], 0)
            self.assertFalse(stats["writer_active"])
            with ctx["count_lock"]:
                self.assertEqual(ctx["counts"], {1: 1})
            recovered = runtime.query_receipt("sc-warm", TOOL_ID, auth)
            self.assertEqual(
                (recovered.state, recovered.code), ("terminal", "OK")
            )
        finally:
            release.set()
            if hasattr(host, "_finish_terminal_impl"):
                host.__dict__.pop("_finish_terminal_impl", None)
            writer_thread.join(timeout=1.0)
            reader_thread.join(timeout=1.0)

    def test_core_stop_cancels_blocked_query_cleanly(self) -> None:
        ctx = self._pair("corestop", with_manager=True)
        host = ctx["host"]
        manager = ctx["manager"]
        runtime = ctx["runtime"]
        auth = ctx["auth"]
        sock = str(self.tmp / "c.sock")
        service = tr.LocalCoreService(
            sock,
            runtime,
            manager,
            tr.CoreHostBinding("test-core", auth),
            max_frame_bytes=65536,
            max_connections=4,
            frame_timeout_s=2.0,
            io_timeout_s=1.0,
        )
        service.start()
        self._services.append(service)
        client = tr.SyntheticCore(sock, request_timeout_s=1.5)
        self._clients.append(client)
        operation = "test-core-op"
        warm = client.submit_task(operation, "warm", TOOL_ID, {"value": 0})
        self.assertTrue(warm.get("ok") and warm["result"]["accepted"])
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            view = client.query_task(operation, "warm").get("result", {})
            if view.get("state") == "terminal":
                break
            time.sleep(0.005)
        self.assertEqual(
            (view.get("state"), view.get("status"), view.get("code")),
            ("terminal", "ok", "OK"),
        )
        original = host._finish_terminal_impl
        entered = threading.Event()
        release = threading.Event()
        fired = {"value": False}

        def slow_finish(*args: Any, **kwargs: Any) -> Any:
            if not fired["value"]:
                fired["value"] = True
                conn = sqlite3.connect(host.path, timeout=5.0)
                try:
                    conn.execute("BEGIN EXCLUSIVE")
                    entered.set()
                    release.wait(3.0)
                finally:
                    conn.rollback()
                    conn.close()
            return original(*args, **kwargs)

        host._finish_terminal_impl = slow_finish  # type: ignore[method-assign]
        slow_thread = threading.Thread(
            target=lambda: client.submit_task(
                operation, "slow", TOOL_ID, {"value": 1}
            ),
            daemon=True,
        )
        query_outcome: dict[str, Any] = {}

        def blocked_query() -> None:
            try:
                query_outcome["response"] = client.query_task(
                    operation, "warm"
                )
            except BaseException as exc:
                query_outcome["error_type"] = type(exc).__name__

        query_thread = threading.Thread(target=blocked_query, daemon=True)
        try:
            slow_thread.start()
            self.assertTrue(entered.wait(2.0))
            query_thread.start()
            time.sleep(0.04)
            self.assertTrue(query_thread.is_alive())
            started = time.perf_counter()
            receipt = service.stop(timeout_s=0.3)
            elapsed = time.perf_counter() - started
            self.assertEqual(
                (receipt.status, receipt.code), ("ok", "CLOSED")
            )
            self.assertEqual(receipt.active_connections, 0)
            self.assertEqual(receipt.lingering_threads, 0)
            self.assertLess(elapsed, 0.5)
            query_thread.join(timeout=0.5)
            self.assertFalse(query_thread.is_alive())
            release.set()
            slow_thread.join(timeout=2.0)
            self.assertFalse(slow_thread.is_alive())
            self.assertTrue(_wait_manager_idle(manager, 2.0))
            lingering_core = [
                thread.name
                for thread in threading.enumerate()
                if thread is not threading.main_thread()
                and thread.is_alive()
                and "core-ipc" in thread.name
            ]
            self.assertEqual(lingering_core, [])
        finally:
            release.set()
            if hasattr(host, "_finish_terminal_impl"):
                host.__dict__.pop("_finish_terminal_impl", None)
            try:
                service.stop(timeout_s=0.5)
            except Exception:
                pass
            client.close()
            slow_thread.join(timeout=1.0)
            query_thread.join(timeout=1.0)
            manager.shutdown(timeout_s=1.0)

    def test_manager_shutdown_wakes_blocked_query_and_recovers(self) -> None:
        ctx = self._pair("mgclose", with_manager=True)
        host = ctx["host"]
        manager = ctx["manager"]
        runtime = ctx["runtime"]
        auth = ctx["auth"]
        submitted = manager.submit_task(
            tr.ToolRequest("mg-warm", TOOL_ID, {"value": 0}), auth
        )
        self.assertTrue(submitted.accepted)
        warm = manager.wait_task("mg-warm", TOOL_ID, auth, timeout_s=2.0)
        self.assertEqual((warm.state, warm.code), ("terminal", "OK"))
        original = host._finish_terminal_impl
        entered = threading.Event()
        release = threading.Event()
        fired = {"value": False}

        def slow_finish(*args: Any, **kwargs: Any) -> Any:
            if not fired["value"]:
                fired["value"] = True
                conn = sqlite3.connect(host.path, timeout=5.0)
                try:
                    conn.execute("BEGIN EXCLUSIVE")
                    entered.set()
                    release.wait(3.0)
                finally:
                    conn.rollback()
                    conn.close()
            return original(*args, **kwargs)

        host._finish_terminal_impl = slow_finish  # type: ignore[method-assign]
        writer_box: dict[str, Any] = {}
        query_box: dict[str, Any] = {}

        def writer() -> None:
            receipt = runtime.invoke(
                tr.ToolRequest("mg-slow-writer", TOOL_ID, {"value": 1}),
                auth,
            )
            writer_box["status"] = receipt.status
            writer_box["code"] = receipt.code

        def reader() -> None:
            status = manager.query_task("mg-warm", TOOL_ID, auth)
            query_box["state"] = status.state
            query_box["code"] = status.code

        writer_thread = threading.Thread(target=writer, daemon=True)
        reader_thread = threading.Thread(target=reader, daemon=True)
        try:
            writer_thread.start()
            self.assertTrue(entered.wait(2.0))
            reader_thread.start()
            time.sleep(0.04)
            self.assertTrue(reader_thread.is_alive())
            started = time.perf_counter()
            shutdown = manager.shutdown(timeout_s=0.4)
            elapsed = time.perf_counter() - started
            self.assertEqual(
                (shutdown.status, shutdown.code),
                ("ok", "SHUTDOWN_COMPLETE"),
            )
            self.assertLess(elapsed, 0.6)
            reader_thread.join(timeout=0.5)
            self.assertFalse(reader_thread.is_alive())
            self.assertEqual(
                (query_box.get("state"), query_box.get("code")),
                ("storage_error", "STORAGE_UNAVAILABLE"),
            )
            release.set()
            writer_thread.join(timeout=2.0)
            self.assertFalse(writer_thread.is_alive())
            self.assertEqual(
                (writer_box.get("status"), writer_box.get("code")),
                ("ok", "OK"),
            )
            after_shutdown = manager.query_task("mg-warm", TOOL_ID, auth)
            self.assertEqual(
                (after_shutdown.state, after_shutdown.code),
                ("terminal", "OK"),
            )
        finally:
            release.set()
            if hasattr(host, "_finish_terminal_impl"):
                host.__dict__.pop("_finish_terminal_impl", None)
            writer_thread.join(timeout=1.0)
            reader_thread.join(timeout=1.0)
            manager.shutdown(timeout_s=1.0)

    def test_inflight_grant_revoke_running_handler_persists_cancel_no_replay(self) -> None:
        ctx = self._pair("revoke", with_manager=True)
        host = ctx["host"]
        manager = ctx["manager"]
        auth = ctx["auth"]
        grant = manager.issue_task_authorization(auth, name="test-grant")
        request_id = "revoke-running-1"
        submitted = manager.submit_task(
            tr.ToolRequest(request_id, TOOL_ID, {"value": -1}), grant
        )
        self.assertTrue(submitted.accepted)
        self.assertTrue(ctx["entered"].wait(2.0))
        revoke = manager.revoke_task_authorization(grant)
        self.assertEqual((revoke.code, revoke.canceled_running), ("REVOKED", 1))
        self.assertTrue(_wait_manager_idle(manager, 2.0))
        denied = manager.query_task(request_id, TOOL_ID, grant)
        self.assertEqual(
            (denied.state, denied.code), ("denied", "PERMISSION_DENIED")
        )
        raw_query = manager.query_task(request_id, TOOL_ID, auth)
        self.assertIn(raw_query.state, ("not_found", "denied"))
        conn = sqlite3.connect(host.path)
        try:
            row = conn.execute(
                "SELECT phase, outcome_code, ownership FROM tool_requests "
                "WHERE request_id = ?",
                (request_id,),
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row, ("terminal", "CANCELLED", "managed"))
        with ctx["count_lock"]:
            self.assertEqual(ctx["counts"].get(-1), 1)
        replacement = manager.issue_task_authorization(
            auth, name="test-grant-2"
        )
        replay = manager.submit_task(
            tr.ToolRequest(request_id, TOOL_ID, {"value": -1}),
            replacement,
        )
        self.assertFalse(replay.accepted)
        with ctx["count_lock"]:
            self.assertEqual(ctx["counts"].get(-1), 1)

    def test_fair_gate_negative_out_of_order_grant_detected(self) -> None:
        gate = _FairRWGate(max_readers=2)
        main_cm = gate.write()
        main_cm.__enter__()
        entered = {
            name: threading.Event() for name in ("r1", "r2")
        }
        release = {
            name: threading.Event() for name in ("r1", "r2")
        }
        errors: list[str] = []

        def reader(name: str) -> None:
            try:
                with gate.read():
                    entered[name].set()
                    release[name].wait(2.0)
            except BaseException as exc:
                errors.append(type(exc).__name__)

        threads = [
            threading.Thread(target=reader, args=(name,), daemon=True)
            for name in ("r1", "r2")
        ]
        original_pop = gate._pop_front_locked
        try:
            for expected_queued, thread in enumerate(threads, start=1):
                thread.start()
                self.assertTrue(
                    _wait_until(
                        lambda n=expected_queued: gate.stats()["queued"] == n
                    )
                )

            def reversed_pop() -> Any:
                waiter = gate._queue.pop()
                if waiter.kind == "read":
                    gate._queued_readers -= 1
                else:
                    gate._queued_writers -= 1
                return waiter

            gate._pop_front_locked = reversed_pop  # type: ignore[method-assign]
            main_cm.__exit__(None, None, None)
            main_cm = None
            self.assertTrue(entered["r1"].wait(1.0))
            self.assertTrue(entered["r2"].wait(1.0))
            stats = gate.stats()
            self.assertEqual(stats["fairness_violations"], 1)
            self.assertEqual(stats["fairness_checked_grants"], 2)
            self.assertEqual(stats["queued_grants"], 2)
            self.assertEqual(
                [s["ticket"] for s in stats["grant_order_samples"]],
                [2, 1],
            )
            self.assertEqual(
                [s["order_ok"] for s in stats["grant_order_samples"]],
                [False, True],
            )
            self.assertEqual(len(stats["fairness_violation_samples"]), 1)
            violation = stats["fairness_violation_samples"][0]
            self.assertEqual(violation["granted_ticket"], 2)
            self.assertEqual(violation["expected_min_ticket"], 1)
            # Restore real pop and prove subsequent operations are healthy.
            gate._pop_front_locked = original_pop  # type: ignore[method-assign]
            release["r1"].set()
            release["r2"].set()
            for thread in threads:
                thread.join(timeout=1.0)
                self.assertFalse(thread.is_alive())
            self.assertEqual(errors, [])
            with gate.write():
                pass
            self.assertEqual(gate.stats()["queued"], 0)
            self.assertFalse(gate.stats()["writer_active"])
            self.assertEqual(gate.stats()["active_readers"], 0)
        finally:
            if main_cm is not None:
                main_cm.__exit__(None, None, None)
            gate._pop_front_locked = original_pop  # type: ignore[method-assign]
            for event in release.values():
                event.set()
            for thread in threads:
                thread.join(timeout=1.0)

    def test_cancel_head_writer_dispatches_queued_reader_immediately(self) -> None:
        gate = _FairRWGate(max_readers=2)
        main_cm = gate.read()
        main_cm.__enter__()
        token = CancellationToken()
        writer_entered = threading.Event()
        writer_outcome: dict[str, Any] = {}
        reader_entered = threading.Event()
        reader_release = threading.Event()

        def writer() -> None:
            try:
                with _wait_cancellation_scope(token):
                    with gate.write():
                        writer_entered.set()
            except BaseException as exc:
                writer_outcome["type"] = type(exc).__name__
                writer_outcome["reason"] = getattr(exc, "reason", None)

        def reader() -> None:
            with gate.read():
                reader_entered.set()
                reader_release.wait(2.0)

        writer_thread = threading.Thread(target=writer, daemon=True)
        reader_thread = threading.Thread(target=reader, daemon=True)
        try:
            writer_thread.start()
            self.assertTrue(
                _wait_until(lambda: gate.stats()["queued_writers"] == 1)
            )
            reader_thread.start()
            self.assertTrue(
                _wait_until(lambda: gate.stats()["queued"] == 2)
            )
            self.assertEqual(gate.stats()["active_readers"], 1)
            self.assertEqual(gate.stats()["queued_readers"], 1)
            self.assertFalse(reader_entered.is_set())
            token.cancel("cancel-head-writer")
            writer_thread.join(timeout=1.0)
            self.assertFalse(writer_thread.is_alive())
            self.assertEqual(
                writer_outcome.get("type"), StoreWaitCancelled.__name__
            )
            self.assertEqual(writer_outcome.get("reason"), "cancel-head-writer")
            self.assertFalse(writer_entered.is_set())
            # The reader behind the canceled writer must be granted while the
            # original active reader is still held (spare reader capacity=2).
            self.assertTrue(reader_entered.wait(0.5))
            stats = gate.stats()
            self.assertEqual(stats["active_readers"], 2)
            self.assertEqual(stats["queued"], 0)
            self.assertEqual(stats["queued_writers"], 0)
            self.assertEqual(stats["queued_readers"], 0)
            self.assertEqual(stats["fairness_violations"], 0)
            self.assertEqual(
                stats["fairness_checked_grants"], stats["queued_grants"]
            )
            self.assertEqual(stats["canceled_waiters"], 1)
            reader_release.set()
            reader_thread.join(timeout=1.0)
            self.assertFalse(reader_thread.is_alive())
            main_cm.__exit__(None, None, None)
            main_cm = None
            self.assertTrue(
                _wait_until(
                    lambda: gate.stats()["active_readers"] == 0
                )
            )
            with gate.write():
                pass
            self.assertFalse(gate.stats()["writer_active"])
        finally:
            if main_cm is not None:
                main_cm.__exit__(None, None, None)
            token.cancel("cleanup")
            reader_release.set()
            writer_thread.join(timeout=1.0)
            reader_thread.join(timeout=1.0)

    def test_cancel_and_grant_race_cleanup_across_repetitions(self) -> None:
        for iteration in range(25):
            with self.subTest(iteration=iteration):
                gate = _FairRWGate(max_readers=1)
                read_cm = gate.read()
                read_cm.__enter__()
                token = CancellationToken()
                writer_outcome: dict[str, Any] = {}
                writer_entered = threading.Event()
                reader_entered = threading.Event()
                reader_release = threading.Event()

                def writer() -> None:
                    try:
                        with _wait_cancellation_scope(token):
                            with gate.write():
                                writer_entered.set()
                                time.sleep(0.001)
                        writer_outcome["result"] = "granted"
                    except StoreWaitCancelled:
                        writer_outcome["result"] = "cancelled"
                    except BaseException as exc:
                        writer_outcome["result"] = type(exc).__name__

                def reader() -> None:
                    with gate.read():
                        reader_entered.set()
                        reader_release.wait(2.0)

                wthread = threading.Thread(target=writer, daemon=True)
                rthread = threading.Thread(target=reader, daemon=True)
                barrier = threading.Barrier(2)
                cancel_error: list[str] = []
                release_error: list[str] = []

                def do_cancel() -> None:
                    try:
                        barrier.wait(timeout=2.0)
                        token.cancel("race-cancel")
                    except BaseException as exc:
                        cancel_error.append(type(exc).__name__)

                def do_release() -> None:
                    try:
                        barrier.wait(timeout=2.0)
                        read_cm.__exit__(None, None, None)
                    except BaseException as exc:
                        release_error.append(type(exc).__name__)

                cthread = threading.Thread(target=do_cancel, daemon=True)
                relthread = threading.Thread(target=do_release, daemon=True)
                released = False
                try:
                    wthread.start()
                    self.assertTrue(
                        _wait_until(
                            lambda: gate.stats()["queued_writers"] == 1
                        )
                    )
                    rthread.start()
                    self.assertTrue(
                        _wait_until(lambda: gate.stats()["queued"] == 2)
                    )
                    cthread.start()
                    relthread.start()
                    cthread.join(timeout=2.0)
                    relthread.join(timeout=2.0)
                    released = True
                    self.assertTrue(reader_entered.wait(1.0))
                    reader_release.set()
                    wthread.join(timeout=1.0)
                    rthread.join(timeout=1.0)
                    self.assertFalse(wthread.is_alive())
                    self.assertFalse(rthread.is_alive())
                    self.assertEqual(cancel_error, [])
                    self.assertEqual(release_error, [])
                    self.assertIn(
                        writer_outcome.get("result"),
                        ("granted", "cancelled"),
                    )
                    if writer_outcome.get("result") == "cancelled":
                        self.assertFalse(writer_entered.is_set())
                    self.assertTrue(
                        _wait_until(
                            lambda: gate.stats()["active_readers"] == 0
                        )
                    )
                    stats = gate.stats()
                    self.assertEqual(stats["queued"], 0)
                    self.assertEqual(stats["queued_readers"], 0)
                    self.assertEqual(stats["queued_writers"], 0)
                    self.assertFalse(stats["writer_active"])
                    self.assertEqual(stats["active_readers"], 0)
                    self.assertEqual(stats["fairness_violations"], 0)
                    self.assertEqual(
                        stats["fairness_checked_grants"],
                        stats["queued_grants"],
                    )
                    with gate.write():
                        pass
                finally:
                    if not released:
                        try:
                            read_cm.__exit__(None, None, None)
                        except Exception:
                            pass
                    token.cancel("cleanup")
                    reader_release.set()
                    for th in (wthread, rthread, cthread, relthread):
                        th.join(timeout=1.0)

    def test_acquire_wait_interrupted_removes_waiter_and_continues(self) -> None:
        interrupt_entered = threading.Event()
        interrupt_release = threading.Event()

        class _InterruptEvent(threading.Event):
            def wait(self, timeout: float | None = None) -> bool:
                interrupt_entered.set()
                interrupt_release.wait(2.0)
                raise KeyboardInterrupt("injected-wait-interrupt")

        class _InterruptGate(_FairRWGate):
            def _new_waiter_event(self) -> threading.Event:
                if threading.current_thread().name == "interrupt-writer":
                    return _InterruptEvent()
                return threading.Event()

        gate = _InterruptGate(max_readers=2)
        main_cm = gate.read()
        main_cm.__enter__()
        captured: dict[str, Any] = {}
        reader_entered = threading.Event()
        reader_release = threading.Event()

        def writer() -> None:
            try:
                with gate.write():
                    captured["writer_acquired"] = True
            except BaseException as exc:
                captured["writer_error"] = type(exc).__name__

        def reader() -> None:
            with gate.read():
                reader_entered.set()
                reader_release.wait(2.0)

        wthread = threading.Thread(
            target=writer, name="interrupt-writer", daemon=True
        )
        rthread = threading.Thread(
            target=reader, name="interrupt-reader", daemon=True
        )
        try:
            wthread.start()
            self.assertTrue(
                _wait_until(lambda: gate.stats()["queued_writers"] == 1)
            )
            rthread.start()
            self.assertTrue(
                _wait_until(lambda: gate.stats()["queued"] == 2)
            )
            self.assertTrue(interrupt_entered.wait(1.0))
            interrupt_release.set()
            wthread.join(timeout=1.0)
            self.assertFalse(wthread.is_alive())
            self.assertEqual(
                captured.get("writer_error"), "KeyboardInterrupt"
            )
            self.assertNotIn("writer_acquired", captured)
            # Removing the interrupted queued head dispatches the reader
            # behind it while the original active reader is still held.
            self.assertTrue(reader_entered.wait(0.5))
            stats = gate.stats()
            self.assertEqual(stats["active_readers"], 2)
            self.assertEqual(stats["queued"], 0)
            self.assertEqual(stats["queued_writers"], 0)
            self.assertFalse(stats["writer_active"])
            self.assertEqual(stats["fairness_violations"], 0)
            self.assertGreaterEqual(stats["canceled_waiters"], 1)
            reader_release.set()
            rthread.join(timeout=1.0)
            self.assertFalse(rthread.is_alive())
            main_cm.__exit__(None, None, None)
            main_cm = None
            self.assertTrue(
                _wait_until(lambda: gate.stats()["active_readers"] == 0)
            )
            with gate.write():
                pass
            self.assertEqual(gate.stats()["queued"], 0)
            self.assertFalse(gate.stats()["writer_active"])
        finally:
            if main_cm is not None:
                main_cm.__exit__(None, None, None)
            read_cm = None
            interrupt_release.set()
            reader_release.set()
            wthread.join(timeout=1.0)
            if rthread.ident is not None:
                rthread.join(timeout=1.0)

    def test_acquire_interrupted_after_grant_rolls_back_and_dispatches(self) -> None:
        class _RaiseAfterWakeEvent(threading.Event):
            def wait(self, timeout: float | None = None) -> bool:
                result = super().wait(timeout)
                if result:
                    raise KeyboardInterrupt("injected-after-grant")
                return result

        class _InterruptGate(_FairRWGate):
            def _new_waiter_event(self) -> threading.Event:
                if threading.current_thread().name == "interrupt-writer":
                    return _RaiseAfterWakeEvent()
                return threading.Event()

        gate = _InterruptGate(max_readers=1)
        main_cm = gate.write()
        main_cm.__enter__()
        captured: dict[str, Any] = {}
        reader_entered = threading.Event()
        reader_release = threading.Event()

        def writer() -> None:
            try:
                with gate.write():
                    captured["writer_acquired"] = True
            except BaseException as exc:
                captured["writer_error"] = type(exc).__name__

        def reader() -> None:
            with gate.read():
                reader_entered.set()
                reader_release.wait(2.0)

        wthread = threading.Thread(
            target=writer, name="interrupt-writer", daemon=True
        )
        rthread = threading.Thread(
            target=reader, name="interrupt-reader", daemon=True
        )
        try:
            wthread.start()
            self.assertTrue(
                _wait_until(lambda: gate.stats()["queued_writers"] == 1)
            )
            rthread.start()
            self.assertTrue(
                _wait_until(lambda: gate.stats()["queued"] == 2)
            )
            main_cm.__exit__(None, None, None)
            main_cm = None
            self.assertTrue(reader_entered.wait(1.0))
            wthread.join(timeout=1.0)
            self.assertFalse(wthread.is_alive())
            self.assertEqual(
                captured.get("writer_error"), "KeyboardInterrupt"
            )
            self.assertNotIn("writer_acquired", captured)
            stats = gate.stats()
            self.assertEqual(stats["active_readers"], 1)
            self.assertFalse(stats["writer_active"])
            self.assertEqual(stats["queued"], 0)
            self.assertEqual(stats["fairness_violations"], 0)
            self.assertEqual(
                stats["fairness_checked_grants"], stats["queued_grants"]
            )
            reader_release.set()
            rthread.join(timeout=1.0)
            self.assertTrue(
                _wait_until(lambda: gate.stats()["active_readers"] == 0)
            )
            with gate.write():
                pass
            self.assertEqual(gate.stats()["queued"], 0)
            self.assertFalse(gate.stats()["writer_active"])
        finally:
            if main_cm is not None:
                main_cm.__exit__(None, None, None)
            reader_release.set()
            wthread.join(timeout=1.0)
            rthread.join(timeout=1.0)

    def test_cli_fairness_and_sample_integrity_helpers_reject_negative_cases(self) -> None:
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "domain_io_concurrency_diagnostics_testmod",
            str(ROOT / "domain_io_concurrency_diagnostics.py"),
        )
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        valid_fairness = {
            "available": True,
            "mode": "fifo_min_ticket_checked",
            "scope": "ticket verification",
            "queued_grants": 3,
            "checked_grants": 3,
            "violations": 0,
            "sample_limit": 16,
            "samples": [
                {"ticket": 1, "kind": "read", "order_ok": True},
                {"ticket": 2, "kind": "write", "order_ok": True},
                {"ticket": 3, "kind": "read", "order_ok": True},
            ],
            "violation_samples": [],
        }
        self.assertTrue(mod._fairness_evidence_ok(valid_fairness))
        for mutation in (
            lambda d: d.update(samples=[d["samples"][1], d["samples"][0], d["samples"][2]]),
            lambda d: d.update(violations=1),
            lambda d: d.update(violation_samples=[{"granted_ticket": 2}]),
            lambda d: d.update(checked_grants=2),
            lambda d: d.update(queued_grants=0, checked_grants=0),
            lambda d: d.update(samples=[]),
            lambda d: d.update(samples=[dict(s, order_ok=False) for s in d["samples"]]),
            lambda d: d.update(available=False),
        ):
            candidate = dict(valid_fairness)
            candidate["samples"] = [dict(s) for s in valid_fairness["samples"]]
            mutation(candidate)
            self.assertFalse(
                mod._fairness_evidence_ok(candidate), candidate
            )
        reader_row = {
            "worker": 0,
            "started": True,
            "progressed": True,
            "attempted": 2,
            "completed": 2,
            "exceptions": 0,
            "outcome_errors": 0,
            "latency_samples": 2,
            "done_time_samples": 2,
            "first_completion_s": 0.001,
            "last_completion_s": 0.002,
            "max_gap_ms": 1.0,
        }
        writer_row = dict(
            reader_row,
            worker=0,
            attempted=1,
            completed=1,
            latency_samples=1,
            done_time_samples=1,
        )
        valid_integrity = {
            "expected_rows": {
                "readers": 1,
                "writers": 1,
                "writes_per_writer": 1,
            },
            "readers": [reader_row],
            "writers": [writer_row],
            "totals": {
                "read_attempted": 2,
                "read_completed": 2,
                "read_exceptions": 0,
                "write_attempted": 1,
                "write_completed": 1,
                "write_exceptions": 0,
                "latency_samples": 3,
                "done_time_samples": 3,
            },
            "workers_accounted": True,
            "sample_counts_exact": True,
            "each_worker_progressed": True,
            "sample_digest_sha256": "0" * 64,
            "errors": {
                "total": 0,
                "by_kind": {},
                "details": [],
                "details_limit": 32,
                "details_truncated": False,
            },
        }
        self.assertTrue(mod._sample_integrity_ok(valid_integrity))

        def clone_integrity() -> dict[str, Any]:
            return json.loads(json.dumps(valid_integrity))

        # Negative: aggregate total is nonzero but one reader made no progress
        # (starvation hidden by aggregate must be rejected).
        starved = clone_integrity()
        starved["readers"].append(
            dict(
                reader_row,
                worker=1,
                started=True,
                progressed=False,
                attempted=0,
                completed=0,
                latency_samples=0,
                done_time_samples=0,
                first_completion_s=None,
                last_completion_s=None,
            )
        )
        starved["expected_rows"]["readers"] = 2
        self.assertFalse(mod._sample_integrity_ok(starved))
        # Negative: dropped latency sample.
        dropped = clone_integrity()
        dropped["readers"][0]["latency_samples"] = 1
        dropped["totals"]["latency_samples"] = 2
        self.assertFalse(mod._sample_integrity_ok(dropped))
        # Negative: accounting mismatch.
        mismatch = clone_integrity()
        mismatch["readers"][0]["attempted"] = 3
        self.assertFalse(mod._sample_integrity_ok(mismatch))
        # Negative: omitted error from details/by_kind/total.
        error = clone_integrity()
        error["errors"] = {
            "total": 1,
            "by_kind": {"read_exception": 1},
            "details": ["read_exception:RuntimeError"],
            "details_limit": 32,
            "details_truncated": False,
        }
        self.assertFalse(mod._sample_integrity_ok(error))
        truncated = clone_integrity()
        truncated["errors"] = {
            "total": 2,
            "by_kind": {"read_exception": 2},
            "details": ["read_exception:RuntimeError"],
            "details_limit": 1,
            "details_truncated": True,
        }
        self.assertFalse(mod._sample_integrity_ok(truncated))
        # Negative: writer count below expected.
        writer_short = clone_integrity()
        writer_short["expected_rows"]["writes_per_writer"] = 2
        self.assertFalse(mod._sample_integrity_ok(writer_short))

    def test_store_close_waits_for_metadata_lock_but_wakes_gate_waiter(self) -> None:
        ctx = self._pair("closebound", with_manager=False)
        host = ctx["host"]
        runtime = ctx["runtime"]
        auth = ctx["auth"]
        warm = runtime.invoke(
            tr.ToolRequest("cb-warm", TOOL_ID, {"value": 0}), auth
        )
        self.assertEqual((warm.status, warm.code), ("ok", "OK"))
        with ctx["count_lock"]:
            ctx["counts"].clear()
        original = host._finish_terminal_impl
        slow_entered = threading.Event()
        slow_release = threading.Event()
        fired = {"value": False}

        def slow_finish(*args: Any, **kwargs: Any) -> Any:
            if not fired["value"]:
                fired["value"] = True
                conn = sqlite3.connect(host.path, timeout=5.0)
                try:
                    conn.execute("BEGIN EXCLUSIVE")
                    slow_entered.set()
                    slow_release.wait(3.0)
                finally:
                    conn.rollback()
                    conn.close()
            return original(*args, **kwargs)

        host._finish_terminal_impl = slow_finish  # type: ignore[method-assign]
        writer_box: dict[str, Any] = {}
        reader_box: dict[str, Any] = {}

        def writer() -> None:
            receipt = runtime.invoke(
                tr.ToolRequest("cb-slow", TOOL_ID, {"value": 1}), auth
            )
            writer_box["status"] = receipt.status
            writer_box["code"] = receipt.code

        def reader() -> None:
            query = runtime.query_receipt("cb-warm", TOOL_ID, auth)
            reader_box["state"] = query.state
            reader_box["code"] = query.code

        meta_acquired = threading.Event()
        meta_release = threading.Event()

        def hold_metadata_lock() -> None:
            with host._domain_read_lock:
                meta_acquired.set()
                meta_release.wait(3.0)

        meta_thread = threading.Thread(
            target=hold_metadata_lock, daemon=True
        )
        writer_thread = threading.Thread(target=writer, daemon=True)
        reader_thread = threading.Thread(target=reader, daemon=True)
        close_result: dict[str, Any] = {}

        def close_store() -> None:
            started = time.perf_counter()
            host.close()
            close_result["elapsed_s"] = time.perf_counter() - started

        close_thread = threading.Thread(target=close_store, daemon=True)
        try:
            writer_thread.start()
            self.assertTrue(slow_entered.wait(2.0))
            reader_thread.start()
            self.assertTrue(
                _wait_until(lambda: host.domain_io_gate_stats()["queued"] == 1)
            )
            # Simulate a slot build/probe holding _domain_read_lock.
            meta_thread.start()
            self.assertTrue(meta_acquired.wait(1.0))
            close_thread.start()
            time.sleep(0.05)
            # close() blocks on _domain_read_lock while slot build/probe runs,
            # but abort_waiters() already woke the gate waiter.
            self.assertTrue(close_thread.is_alive())
            reader_thread.join(timeout=0.5)
            self.assertFalse(reader_thread.is_alive())
            self.assertEqual(
                (reader_box.get("state"), reader_box.get("code")),
                ("storage_error", "STORAGE_UNAVAILABLE"),
            )
            self.assertTrue(close_thread.is_alive())
            meta_release.set()
            close_thread.join(timeout=1.0)
            self.assertFalse(close_thread.is_alive())
            self.assertGreaterEqual(close_result.get("elapsed_s", 0.0), 0.04)
            slow_release.set()
            writer_thread.join(timeout=2.0)
            self.assertEqual(
                (writer_box.get("status"), writer_box.get("code")),
                ("ok", "OK"),
            )
            with ctx["count_lock"]:
                self.assertEqual(ctx["counts"], {1: 1})
            recovered = runtime.query_receipt("cb-warm", TOOL_ID, auth)
            self.assertEqual(
                (recovered.state, recovered.code), ("terminal", "OK")
            )
            stats = host.domain_io_gate_stats()
            self.assertEqual(stats["active_readers"], 0)
            self.assertEqual(stats["queued"], 0)
            self.assertFalse(stats["writer_active"])
            self.assertEqual(stats["read_slots_in_use"], 0)
        finally:
            meta_release.set()
            slow_release.set()
            if hasattr(host, "_finish_terminal_impl"):
                host.__dict__.pop("_finish_terminal_impl", None)
            meta_thread.join(timeout=1.0)
            writer_thread.join(timeout=1.0)
            reader_thread.join(timeout=1.0)
            close_thread.join(timeout=1.0)

    def test_manager_shutdown_timeout_retires_scope_not_completion(self) -> None:
        entered = threading.Event()
        release = threading.Event()

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            if value == 2:
                entered.set()
                release.wait(3.0)
            return {"value": value}

        ctx = self._pair(
            "mstimeout",
            handler=handler,
            manager_max_concurrency=1,
            with_manager=True,
        )
        manager = ctx["manager"]
        auth = ctx["auth"]
        submitted = manager.submit_task(
            tr.ToolRequest("mst-warm", TOOL_ID, {"value": 0}), auth
        )
        self.assertTrue(submitted.accepted)
        warm = manager.wait_task("mst-warm", TOOL_ID, auth, timeout_s=2.0)
        self.assertEqual((warm.state, warm.code), ("terminal", "OK"))
        blocked = manager.submit_task(
            tr.ToolRequest("mst-block", TOOL_ID, {"value": 2}), auth
        )
        self.assertTrue(blocked.accepted)
        self.assertTrue(entered.wait(2.0))
        try:
            partial = manager.shutdown(timeout_s=0.05)
            self.assertEqual(
                (partial.status, partial.code),
                ("timeout", "SHUTDOWN_TIMEOUT"),
            )
            self.assertGreaterEqual(partial.unfinished_tasks, 1)
            self.assertGreaterEqual(partial.lingering_workers, 1)
            self.assertTrue(manager.closed)
            # Scope retirement is not completion: post-timeout query still
            # works normally rather than being poisoned by the canceled token.
            after = manager.query_task("mst-warm", TOOL_ID, auth)
            self.assertEqual(
                (after.state, after.status, after.code),
                ("terminal", "ok", "OK"),
            )
            rejected = manager.submit_task(
                tr.ToolRequest("mst-after", TOOL_ID, {"value": 3}), auth
            )
            self.assertFalse(rejected.accepted)
            self.assertEqual(rejected.code, "SHUTTING_DOWN")
            self.assertTrue(manager._shutdown_scope_retired)
        finally:
            release.set()
        self.assertTrue(_wait_manager_idle(manager, 2.0))
        complete = manager.shutdown(timeout_s=1.0)
        self.assertEqual(
            (complete.status, complete.code),
            ("ok", "SHUTDOWN_COMPLETE"),
        )
        self.assertEqual(complete.unfinished_tasks, 0)
        self.assertEqual(complete.lingering_workers, 0)

    def test_domain_io_concurrency_cli_smoke_sanitized(self) -> None:
        out_path = self.tmp / "cli-smoke.json"
        command = [
            sys.executable,
            "-B",
            "-W",
            "error::ResourceWarning",
            str(ROOT / "domain_io_concurrency_diagnostics.py"),
            "--output",
            str(out_path),
            "--readers",
            "2",
            "--writers",
            "1",
            "--writes-per-writer",
            "2",
            "--slow-commit-ms",
            "15",
            "--slow-commit-every",
            "1",
            "--collector-rounds",
            "2",
            "--collector-workers",
            "1",
            "--invariants-invokes",
            "2",
            "--invariants-queries",
            "2",
        ]
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=60.0,
            env=env,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        raw = out_path.read_text()
        evidence = json.loads(raw)
        self.assertEqual(evidence["status"], "passed")
        self.assertEqual(evidence["failed_checks"], [])
        phases = evidence["phases"]
        for name in (
            "invariants",
            "slow_commit_manager",
            "cross_instance_external_lock",
            "manager_core_ipc",
            "collector_only_recovery_submit",
            "rss_attribution",
        ):
            self.assertEqual(phases[name]["status"], "passed", name)
        inv = phases["invariants"]
        self.assertEqual(inv["invoke_counts"]["validate_runtime_domain_calls"], 14)
        self.assertEqual(inv["invoke_counts"]["expected_host_lock_checks"], 4)
        self.assertEqual(inv["invoke_counts"]["expected_history_lock_checks"], 4)
        self.assertEqual(inv["query_counts"]["validate_runtime_domain_calls"], 6)
        slow = phases["slow_commit_manager"]
        self.assertEqual(slow["write_latency_ms"]["count"], 2)
        self.assertEqual(slow["read_latency_ms"]["count"], slow["throughput"]["reads_total"])
        self.assertGreater(slow["read_latency_ms"]["count"], 0)
        fairness = slow["starvation"]["gate_fairness"]
        self.assertTrue(fairness["available"])
        self.assertEqual(fairness["mode"], "fifo_min_ticket_checked")
        self.assertEqual(fairness["violations"], 0)
        self.assertEqual(fairness["violation_samples"], [])
        self.assertGreater(fairness["queued_grants"], 0)
        self.assertEqual(
            fairness["checked_grants"], fairness["queued_grants"]
        )
        self.assertGreater(len(fairness["samples"]), 0)
        sample_tickets = [s["ticket"] for s in fairness["samples"]]
        self.assertEqual(sample_tickets, sorted(set(sample_tickets)))
        self.assertTrue(
            all(s["order_ok"] is True for s in fairness["samples"])
        )
        gate_after = slow["starvation"]["gate_after"]
        self.assertEqual(gate_after["active_readers"], 0)
        self.assertEqual(gate_after["queued"], 0)
        self.assertFalse(gate_after["writer_active"])
        self.assertEqual(gate_after["read_slots_in_use"], 0)
        self.assertGreaterEqual(gate_after["read_pool_size"], 1)
        gate_cleanup = slow["gate_cleanup"]
        self.assertTrue(gate_cleanup["available"])
        self.assertEqual(gate_cleanup["active_readers"], 0)
        self.assertEqual(gate_cleanup["queued"], 0)
        self.assertFalse(gate_cleanup["writer_active"])
        self.assertEqual(gate_cleanup["read_slots_in_use"], 0)
        self.assertEqual(gate_cleanup["read_connections_cached"], 0)
        integrity = slow["sample_integrity"]
        self.assertTrue(integrity["workers_accounted"])
        self.assertTrue(integrity["sample_counts_exact"])
        self.assertTrue(integrity["each_worker_progressed"])
        self.assertEqual(len(integrity["readers"]), 2)
        self.assertEqual(len(integrity["writers"]), 1)
        self.assertTrue(
            all(row["completed"] >= 1 for row in integrity["readers"])
        )
        writer_row = integrity["writers"][0]
        self.assertEqual(writer_row["attempted"], 2)
        self.assertEqual(writer_row["completed"], 2)
        self.assertEqual(writer_row["exceptions"], 0)
        self.assertEqual(integrity["errors"]["total"], 0)
        self.assertRegex(integrity["sample_digest_sha256"], r"^[0-9a-f]{64}$")
        locks = phases["cross_instance_external_lock"]
        self.assertTrue(locks["external_process_lock"]["child"]["reaped"])
        self.assertEqual(locks["external_process_lock"]["child"]["returncode"], 0)
        ipc = phases["manager_core_ipc"]
        for sub in (
            "core_stop_under_blocked_query",
            "store_close_wakes_waiters",
            "manager_shutdown_cancels_blocked_query",
            "revoke_cancel_recovery",
        ):
            self.assertEqual(ipc[sub]["status"], "passed", sub)
        collector = phases["collector_only_recovery_submit"]
        self.assertEqual(collector["rounds_completed"], 2)
        self.assertEqual(collector["recovery_submit_failures_total"], 0)
        self.assertFalse(collector["reproduced"])
        rss = phases["rss_attribution"]
        for mode in (
            "baseline",
            "runtime_memory",
            "sqlite_workload",
            "sqlite_pagecache",
            "combined_governed",
        ):
            self.assertIn(mode, rss["modes"])
        self.assertTrue(rss["boundaries"])
        cleanup = evidence["cleanup"]
        self.assertTrue(cleanup["temp_dir_removed"])
        self.assertEqual(cleanup["baseline_fds"], cleanup["final_fds"])
        self.assertEqual(cleanup["lingering_threads"], [])
        self.assertEqual(cleanup["errors"], [])
        for forbidden in (
            str(ROOT),
            ".dc-",
            ".dic-",
            "slow-w-",
            "diag-managed-revoke",
            "diag-cancel-op",
            "/tmp/",
        ):
            self.assertNotIn(forbidden, raw)


if __name__ == "__main__":
    unittest.main()
