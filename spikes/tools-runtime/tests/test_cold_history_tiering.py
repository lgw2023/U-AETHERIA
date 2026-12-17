from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent
for _entry in (str(TESTS_DIR), str(ROOT_DIR)):
    if _entry not in os.sys.path:
        os.sys.path.insert(0, _entry)

from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    CoreHostBinding,
    LocalCoreService,
    ParamSpec,
    PluginSpec,
    SqliteHistoryStore,
    SqliteStore,
    StoreCapacityError,
    StoreError,
    StoreUnavailableError,
    StoreUntrustedError,
    SyntheticCore,
    ToolExecutionError,
    ToolReceipt,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
    derive_core_request_id,
)
from tools_runtime.history_store import (  # noqa: E402
    ColdHistoryRecord,
    ColdInvocation,
)
from durable_test_support import (  # noqa: E402
    AUTH as DEMO_AUTH,
    async_call,
    join_call,
    make_spec,
    start_plugin,
)

AUTH = Authorization.of("tier.run")
OTHER_AUTH = Authorization.of("other.run")
TOOL_ID = "tier.count"
PERMISSION = "tier.run"
RESULT_SECRET = "RESULT_SECRET_BODY_SHOULD_NOT_PERSIST"
ARG_SECRET = "ARG_SECRET_BODY_SHOULD_NOT_PERSIST"


def _store_lookup_checked(test: Any, store: SqliteHistoryStore, request_id: str) -> Any:
    test.assertIsInstance(store, SqliteHistoryStore)
    return store.lookup_record(request_id)


class _ColdBase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.mkdtemp(prefix=".c", dir=str(ROOT_DIR))
        os.chmod(tmp, 0o700)
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        self.tmp = Path(tmp)
        self.managers: list[AsyncTaskManager] = []
        self.services: list[LocalCoreService] = []
        self.cores: list[SyntheticCore] = []
        self._socket_counter = 0

    def _history_store(self, name: str = "history.sqlite3", **options: Any) -> SqliteHistoryStore:
        options.setdefault("page_size", 1024)
        options.setdefault("max_pages", 256)
        options.setdefault("insert_headroom_pages", 2)
        options.setdefault("journal_reserve_pages", 2)
        return SqliteHistoryStore(str(self.tmp / name), **options)

    def _runtime(
        self,
        handler: Any,
        *,
        history_store: SqliteHistoryStore | None = None,
        store: SqliteStore | None = None,
        tool_id: str = TOOL_ID,
        permission: str = PERMISSION,
        plugin_id: str = "tier-plugin",
        parameters: dict[str, ParamSpec] | None = None,
        **options: Any,
    ) -> ToolRuntime:
        if history_store is not None:
            options.setdefault("history_store", history_store)
        runtime = ToolRuntime(store=store, **options)
        if parameters is None:
            parameters = {
                "value": ParamSpec("integer"),
                "note": ParamSpec("string", required=False),
            }
        spec = PluginSpec(
            plugin_id,
            (
                ToolSpec(
                    tool_id,
                    "Synthetic tier tool.",
                    parameters,
                    frozenset({permission}) if permission else frozenset(),
                    handler,
                    default_timeout_s=3.0,
                ),
            ),
        )
        start_plugin(runtime, spec)
        return runtime

    def _manager(self, runtime: ToolRuntime, **options: Any) -> AsyncTaskManager:
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=options.pop("max_concurrency", 2),
            max_queue_size=options.pop("max_queue_size", 8),
            shutdown_timeout_s=options.pop("shutdown_timeout_s", 1.0),
            **options,
        )
        self.managers.append(manager)

        def cleanup() -> None:
            try:
                manager.shutdown(timeout_s=1.0)
            except Exception:
                pass

        self.addCleanup(cleanup)
        return manager

    def _service(self, socket_name: str, runtime: ToolRuntime, manager: AsyncTaskManager, binding: CoreHostBinding) -> LocalCoreService:
        self._socket_counter += 1
        service = LocalCoreService(
            str(self.tmp / f"s{self._socket_counter}"),
            runtime,
            manager,
            binding,
        )
        self.services.append(service)

        def cleanup() -> None:
            try:
                service.stop(timeout_s=1.0)
            except Exception:
                pass

        self.addCleanup(cleanup)
        service.start()
        return service

    def _core(self, service: LocalCoreService) -> SyntheticCore:
        core = SyntheticCore(service.socket_path)
        self.cores.append(core)

        def cleanup() -> None:
            try:
                core.close()
            except Exception:
                pass

        self.addCleanup(cleanup)
        return core

    @staticmethod
    def _wait_until(predicate: Any, timeout: float = 3.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.01)
        if not predicate():
            raise AssertionError("condition did not become true")

    def _manager_record(self, rid: str, value: int = 1, *, tool_id: str = TOOL_ID, ownership: str = "unmanaged") -> ColdHistoryRecord:
        fingerprint = hashlib.sha256(
            json.dumps({"value": value}, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        managed = ownership == "managed"
        return ColdHistoryRecord(
            request_id=rid,
            tool_id=tool_id,
            fingerprint=fingerprint,
            ownership=ownership,
            manager_binding=hashlib.sha256(b"manager" + rid.encode()).digest() if managed else None,
            grant_binding=hashlib.sha256(b"grant" + rid.encode()).digest() if managed else None,
            required_permissions=frozenset({PERMISSION}),
            receipt_status="terminal_summary",
            receipt_code="OK",
            receipt_message="Terminal summary after result reclamation; result body is not stored.",
            reclaimed=True,
            cancel_requested=False,
            completed_seq=1,
            source="manager",
        )


class ColdHistoryStoreTests(_ColdBase):
    def test_schema_validation_projection_duplicate_conflict_and_tamper(self) -> None:
        path = str(self.tmp / "store.sqlite3")
        store = SqliteHistoryStore(path, page_size=1024, max_pages=64)
        unmanaged = self._manager_record("req-unmanaged-1")
        managed = self._manager_record("req-managed-1", ownership="managed")
        self.assertEqual(store.insert(unmanaged), "inserted")
        self.assertEqual(store.insert(unmanaged), "existing")
        conflict = replace(unmanaged, receipt_code="TOOL_FAILED")
        self.assertEqual(store.insert(conflict), "conflict")
        self.assertEqual(store.lookup_record("req-unmanaged-1"), unmanaged)
        self.assertEqual(store.insert(managed), "inserted")
        self.assertEqual(store.lookup_record("req-managed-1"), managed)
        projection = store.lookup_invocation("req-unmanaged-1")
        self.assertEqual(
            projection,
            ColdInvocation(
                tool_id=TOOL_ID,
                fingerprint=unmanaged.fingerprint,
                ownership="unmanaged",
                receipt_status="terminal_summary",
                receipt_code="OK",
                source="manager",
            ),
        )
        managed_projection = store.lookup_invocation("req-managed-1")
        self.assertEqual(managed_projection.ownership, "managed")
        self.assertIsNone(managed_projection.tool_id)
        self.assertIsNone(managed_projection.fingerprint)
        self.assertIsNone(managed_projection.receipt_status)
        self.assertIsNone(managed_projection.receipt_code)
        self.assertIsNone(managed_projection.source)
        self.assertEqual(store.lookup_tool_id("req-unmanaged-1"), TOOL_ID)
        self.assertIsNone(store.lookup_tool_id("req-managed-1"))
        stats = store.stats()
        self.assertEqual(stats["row_count"], 2)
        self.assertEqual(stats["schema_version"], 1)
        self.assertEqual(stats["journal_mode"], "delete")
        self.assertEqual(stats["auto_vacuum"], 2)
        self.assertEqual(stats["temp_store_boundary"], "MEMORY")
        self.assertGreaterEqual(stats["page_count"], 3)

        invalid = replace(unmanaged, fingerprint="0" * 16)
        with self.assertRaises(ValueError):
            store.insert(invalid)
        with self.assertRaises(ValueError):
            store.insert(replace(unmanaged, ownership="managed"))
        with self.assertRaises(ValueError):
            store.insert(replace(managed, manager_binding=None))
        with self.assertRaises(ValueError):
            store.insert(replace(unmanaged, required_permissions=None))
        with self.assertRaises(ValueError):
            store.insert(replace(unmanaged, receipt_code="BAD"))
        with self.assertRaises(ValueError):
            store.insert(replace(unmanaged, source="runtime"))

        # Direct SQLite tampering with receipt fields fails closed.
        raw = sqlite3.connect(path)
        try:
            raw.execute(
                "UPDATE cold_history SET receipt_status='terminal_summary', "
                "receipt_code='BAD_CODE' WHERE request_id='req-unmanaged-1'"
            )
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(StoreUntrustedError):
            store.lookup_record("req-unmanaged-1")
        # Restore valid row, then tamper the schema/version.
        raw = sqlite3.connect(path)
        try:
            raw.execute(
                "UPDATE cold_history SET receipt_code='OK' WHERE request_id='req-unmanaged-1'"
            )
            raw.execute("CREATE TABLE extra_object (x INTEGER)")
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(StoreUntrustedError):
            store.lookup_record("req-managed-1")
        with self.assertRaises(StoreUntrustedError):
            store.can_accept_new()
        with self.assertRaises(StoreUntrustedError):
            SqliteHistoryStore(path, page_size=1024, max_pages=64)
        os.unlink(path)
        with self.assertRaises(StoreUnavailableError):
            store.lookup_record("req-unmanaged-1")
        # A fresh store recreates only its own new empty file after tamper cleanup.
        fresh = SqliteHistoryStore(path, page_size=1024, max_pages=64)
        self.assertEqual(fresh.count(), 0)

        bad_path = str(self.tmp / "missing-parent" / "store.sqlite3")
        with self.assertRaises(StoreUnavailableError):
            SqliteHistoryStore(bad_path)
        with self.assertRaises(ValueError):
            SqliteHistoryStore(":memory:")
        with self.assertRaises(ValueError):
            SqliteHistoryStore(path, page_size=1234)
        with self.assertRaises(ValueError):
            SqliteHistoryStore(path, max_pages=0)
        with self.assertRaises(ValueError):
            SqliteHistoryStore(path, page_size=1024, max_bytes=1024)

    def test_capacity_pages_bytes_duplicates_and_concurrent_inserts(self) -> None:
        store = SqliteHistoryStore(
            str(self.tmp / "cap.sqlite3"),
            page_size=1024,
            max_pages=14,
            insert_headroom_pages=1,
            journal_reserve_pages=2,
        )
        fp = hashlib.sha256(b"x").hexdigest()
        ids = [
            "req-" + hashlib.sha256(str(i).encode()).hexdigest()[:16]
            for i in range(200)
        ]
        random.Random(11).shuffle(ids)
        inserted: list[str] = []
        rejected = 0
        lock = threading.Lock()

        def worker(rid: str) -> None:
            record = replace(
                self._manager_record(rid),
                fingerprint=fp,
                completed_seq=1,
            )
            try:
                outcome = store.insert(record)
            except StoreCapacityError:
                nonlocal rejected
                with lock:
                    rejected += 1
                return
            self.assertEqual(outcome, "inserted")
            with lock:
                inserted.append(rid)

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(worker, ids[:80]))
        stats = store.stats()
        self.assertGreater(rejected, 0)
        self.assertGreater(len(inserted), 0)
        self.assertEqual(stats["row_count"], len(inserted))
        self.assertEqual(stats["capacity_rejections"], rejected)
        self.assertLessEqual(stats["page_count"], stats["effective_page_limit"])
        self.assertFalse(stats["can_accept_new"])
        for rid in inserted:
            self.assertIsNotNone(store.lookup_record(rid))
        # Existing exact rows remain readable/replayable while full; conflicts
        # and new identities do not silently evict old evidence.
        first = self._manager_record(inserted[0])
        # Derive the exact stored record fields used by the worker.
        stored = store.lookup_record(inserted[0])
        self.assertIsNotNone(stored)
        self.assertEqual(store.insert(stored), "existing")
        self.assertEqual(
            store.insert(replace(stored, receipt_code="TOOL_FAILED")),
            "conflict",
        )
        with self.assertRaises(StoreCapacityError):
            store.insert(self._manager_record("req-new-while-full"))
        self.assertEqual(store.stats()["row_count"], len(inserted))

        # Byte-budget enforcement mirrors page-level admission.
        byte_store = SqliteHistoryStore(
            str(self.tmp / "bytes.sqlite3"),
            page_size=1024,
            max_bytes=13 * 1024,
            insert_headroom_pages=1,
            journal_reserve_pages=2,
        )
        byte_inserted = 0
        for i in range(100):
            rid = f"byte-{i:04d}"
            try:
                byte_store.insert(
                    replace(self._manager_record(rid), completed_seq=i)
                )
            except StoreCapacityError:
                break
            byte_inserted += 1
            bstats = byte_store.stats()
            self.assertLessEqual(
                bstats["file_bytes"] + bstats["journal_reserve_bytes"],
                bstats["max_bytes"],
            )
        self.assertGreater(byte_inserted, 0)
        self.assertFalse(byte_store.stats()["can_accept_new"])
        self.assertEqual(byte_store.stats()["row_count"], byte_inserted)

    def test_maintenance_vacuum_sidecar_low_disk_and_set_limits_recovery(self) -> None:
        path = str(self.tmp / "maint.sqlite3")
        store = SqliteHistoryStore(
            path,
            page_size=1024,
            max_pages=30,
            insert_headroom_pages=2,
            journal_reserve_pages=2,
        )
        ids = [
            "req-" + hashlib.sha256(str(i).encode()).hexdigest()[:16]
            for i in range(300)
        ]
        random.Random(7).shuffle(ids)
        count = 0
        for rid in ids:
            try:
                store.insert(
                    replace(self._manager_record(rid), completed_seq=count)
                )
            except StoreCapacityError:
                break
            count += 1
        before = store.stats()
        self.assertGreater(count, 20)
        self.assertFalse(before["can_accept_new"])
        self.assertFalse(before["capacity_rejections"] == 0)
        with open(path + "-wal", "wb") as handle:
            handle.write(b"w" * 512)
        with open(path + "-shm", "wb") as handle:
            handle.write(b"s" * 256)
        with mock.patch(
            "tools_runtime.history_store.free_disk_bytes",
            return_value=0,
        ):
            with self.assertRaises(StoreUnavailableError):
                store.maintenance(vacuum=True)
        self.assertEqual(store.stats()["row_count"], count)
        result = store.maintenance(vacuum=True, clean_sidecars=True)
        self.assertTrue(result["rows_preserved"])
        self.assertEqual(result["rows_before"], count)
        self.assertEqual(result["rows_after"], count)
        self.assertEqual(
            result["row_digest_before"], result["row_digest_after"]
        )
        self.assertTrue(result["integrity_ok"])
        self.assertGreater(result["vacuum_temp_space_required_bytes"], 0)
        self.assertLessEqual(
            result["after"]["page_count"], result["before"]["page_count"]
        )
        self.assertTrue(result["after"]["can_accept_new"])
        self.assertGreater(result["reclaimed_pages"], 0)
        self.assertGreater(result["reclaimed_bytes"], 0)
        self.assertEqual(result["sidecars_removed"], {})
        self.assertEqual(result["sidecar_handling"], "sqlite")
        self.assertEqual(
            result["sidecar_cleanup_skipped"],
            "delegated_to_sqlite",
        )
        self.assertEqual(result["status"], "ok")
        self.assertFalse(result["busy"])
        self.assertFalse(result["concurrent_change"])
        self.assertTrue(result["maintenance_performed"])
        self.assertEqual(
            result["after"]["max_bytes_scope"],
            "primary_db_pages_plus_journal_reserve_estimate",
        )
        self.assertEqual(
            result["after"]["sidecar_bytes_scope"],
            "observed_only_not_a_hard_limit",
        )
        self.assertFalse(result["after"]["sidecar_bytes_hard_limited"])
        self.assertFalse(result["after"]["vacuum_temp_hard_limited"])
        # Every existing record is still present with its exact digest.
        for rid in ids[:count]:
            self.assertIsNotNone(store.lookup_record(rid))
        new_record = self._manager_record("req-after-vacuum")
        self.assertEqual(store.insert(new_record), "inserted")
        self.assertEqual(store.stats()["row_count"], count + 1)

        # Raise limits explicitly for a second safe recovery path.
        updated = store.set_limits(max_pages=60)
        self.assertEqual(updated["max_pages"], 60)
        self.assertTrue(updated["can_accept_new"])
        self.assertEqual(store.insert(self._manager_record("req-after-limit")), "inserted")
        self.assertEqual(store.stats()["row_count"], count + 2)
        current_pages = store.stats()["page_count"]
        with self.assertRaises(ValueError):
            store.set_limits(max_pages=max(1, current_pages - 1))
        with self.assertRaises(ValueError):
            store.set_limits()
        with self.assertRaises(ValueError):
            store.set_limits(max_bytes=100)

    def test_maintenance_reports_busy_against_uncommitted_writer(self) -> None:
        path = str(self.tmp / "busy.sqlite3")
        store = SqliteHistoryStore(
            path,
            page_size=1024,
            max_pages=30,
            busy_timeout_s=0.05,
        )
        record = self._manager_record("req-busy-base")
        self.assertEqual(store.insert(record), "inserted")
        external = sqlite3.connect(
            path, isolation_level=None, timeout=1.0
        )
        try:
            external.execute("BEGIN IMMEDIATE")
            # Hold a real uncommitted write transaction; maintenance must
            # not delete its active journal or race it.
            external.execute(
                "UPDATE cold_history SET cancel_requested = cancel_requested"
            )
            journal = path + "-journal"
            had_journal = os.path.exists(journal)
            for vacuum in (False, True):
                result = store.maintenance(
                    vacuum=vacuum, clean_sidecars=True
                )
                self.assertTrue(result["busy"])
                self.assertEqual(result["status"], "busy")
                self.assertFalse(result["maintenance_performed"])
                self.assertIsNone(result["rows_preserved"])
                self.assertEqual(result["sidecars_removed"], {})
                if had_journal:
                    self.assertTrue(os.path.exists(journal))
                    self.assertGreater(
                        os.path.getsize(journal), 0
                    )
            external.execute("ROLLBACK")
        finally:
            external.close()
        after = store.maintenance(vacuum=True)
        self.assertEqual(after["status"], "ok")
        self.assertTrue(after["rows_preserved"])
        self.assertEqual(after["rows_after"], 1)
        with self.assertRaises(ValueError):
            store.set_limits(max_pages=1)

    def test_maintenance_vacuum_busy_store_does_not_delete_sidecars(self) -> None:
        path = str(self.tmp / "busy-store.sqlite3")
        store = SqliteStore(
            path,
            busy_timeout_s=0.05,
        )
        request_id = "req-busy-store"
        tool_id = "demo.count"
        fingerprint = hashlib.sha256(b"busy").hexdigest()
        store.claim(request_id, tool_id, fingerprint)
        store.finish_terminal(
            request_id, tool_id, fingerprint, "OK"
        )
        external = sqlite3.connect(
            path, isolation_level=None, timeout=1.0
        )
        try:
            external.execute("BEGIN IMMEDIATE")
            external.execute(
                "UPDATE tool_requests SET outcome_code = outcome_code"
            )
            for vacuum in (False, True):
                result = store.maintenance(
                    vacuum=vacuum, clean_sidecars=True
                )
                self.assertTrue(result["busy"])
                self.assertEqual(result["status"], "busy")
                self.assertFalse(result["maintenance_performed"])
                self.assertIsNone(result["rows_preserved"])
                self.assertEqual(result["sidecars_removed"], {})
            external.execute("ROLLBACK")
        finally:
            external.close()
        after = store.maintenance(vacuum=True)
        self.assertEqual(after["status"], "ok")
        self.assertTrue(after["rows_preserved"])
        self.assertEqual(after["rows_after"], 1)

    def test_fixed_receipt_messages_are_enforced_on_write_and_read(self) -> None:
        path = str(self.tmp / "messages.sqlite3")
        store = SqliteHistoryStore(path, page_size=1024, max_pages=32)
        base = self._manager_record("req-msg-ok")
        self.assertEqual(store.insert(base), "inserted")
        leaked = "ARBITRARY_SECRET_OR_BODY_TEXT"
        for status, code in (
            ("terminal_summary", "OK"),
            ("unknown", "OUTCOME_UNKNOWN"),
            ("conflict", "REQUEST_CONFLICT"),
            ("storage_error", "STORE_UNTRUSTED"),
        ):
            bad = replace(
                base,
                request_id=f"req-bad-{status}",
                receipt_status=status,
                receipt_code=code,
                receipt_message=leaked,
            )
            with self.assertRaises(ValueError):
                store.insert(bad)
        # Fixed summary text variants are accepted; output-body text is not.
        summary_variant = replace(
            base,
            request_id="req-msg-variant",
            receipt_message=(
                "Persisted terminal summary; result body is not stored."
            ),
        )
        self.assertEqual(store.insert(summary_variant), "inserted")
        # A direct on-disk tamper of receipt_message must fail closed on read.
        raw = sqlite3.connect(path)
        try:
            raw.execute(
                "UPDATE cold_history SET receipt_message = ? "
                "WHERE request_id = ?",
                (leaked, "req-msg-ok"),
            )
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(StoreUntrustedError):
            store.lookup_record("req-msg-ok")

        # Runtime fallback also fails closed without returning the tampered
        # text or executing the handler.
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        runtime = self._runtime(handler, history_store=store)
        receipt = runtime.invoke(
            ToolRequest("req-msg-ok", TOOL_ID, {"value": 1}),
            AUTH,
        )
        self.assertEqual(
            (receipt.status, receipt.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        self.assertNotIn(leaked, repr(receipt))
        self.assertEqual(calls, [])


    def test_two_history_store_instances_concurrent_inserts_linearize(self) -> None:
        path = str(self.tmp / "multi.sqlite3")
        store_a = SqliteHistoryStore(
            path,
            page_size=1024,
            max_pages=20,
            insert_headroom_pages=2,
            journal_reserve_pages=2,
        )
        store_b = SqliteHistoryStore(
            path,
            page_size=1024,
            max_pages=20,
            insert_headroom_pages=2,
            journal_reserve_pages=2,
        )
        ids = [
            "req-" + hashlib.sha256(str(i).encode()).hexdigest()[:16]
            for i in range(100)
        ]
        random.Random(17).shuffle(ids)
        lock = threading.Lock()
        inserted: list[str] = []
        rejected = 0

        def worker(index: int) -> None:
            rid = ids[index]
            store = store_a if index % 2 == 0 else store_b
            record = self._manager_record(rid)
            try:
                outcome = store.insert(record)
            except StoreCapacityError:
                nonlocal rejected
                with lock:
                    rejected += 1
                return
            self.assertEqual(outcome, "inserted")
            with lock:
                inserted.append(rid)

        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(worker, range(len(ids))))
        self.assertGreater(len(inserted), 10)
        self.assertGreater(rejected, 0)
        stats_a = store_a.stats()
        stats_b = store_b.stats()
        self.assertEqual(stats_a["row_count"], len(inserted))
        self.assertEqual(stats_b["row_count"], len(inserted))
        self.assertLessEqual(
            stats_a["page_count"], stats_a["effective_page_limit"]
        )
        for rid in inserted:
            self.assertEqual(store_a.lookup_record(rid), self._manager_record(rid))
            self.assertEqual(store_b.lookup_record(rid), self._manager_record(rid))
        first_in_inserted = inserted[0]
        self.assertEqual(
            store_b.insert(self._manager_record(first_in_inserted)),
            "existing",
        )
        self.assertEqual(
            store_b.insert(
                replace(
                    self._manager_record(first_in_inserted),
                    receipt_code="TOOL_FAILED",
                )
            ),
            "conflict",
        )


class ManagerAndRuntimeColdTests(_ColdBase):
    def test_multi_round_hot_swap_query_duplicate_conflict_cancel_and_no_bodies(self) -> None:
        calls: list[int] = []
        lock = threading.Lock()

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            with lock:
                calls.append(int(arguments["value"]))
            return {
                "value": int(arguments["value"]),
                "secret": RESULT_SECRET,
            }

        history = self._history_store("tier.sqlite3", max_pages=200)
        runtime = self._runtime(handler, history_store=history)
        manager = self._manager(
            runtime,
            max_concurrency=2,
            max_queue_size=4,
            max_terminal_history=2,
            max_tracked_tasks=6,
            seal_terminal_tasks=True,
            history_keep_terminal=2,
        )
        hot_peak = 0
        for i in range(18):
            rid = f"tier-req-{i:03d}"
            submitted = manager.submit_task(
                ToolRequest(rid, TOOL_ID, {"value": i, "note": ARG_SECRET}),
                AUTH,
            )
            self.assertTrue(submitted.accepted)
            done = manager.wait_task(rid, TOOL_ID, AUTH, timeout_s=3.0)
            self.assertEqual((done.status, done.code), ("ok", "OK"))
            self.assertEqual(done.receipt.result["secret"], RESULT_SECRET)
            manager.maintain()
            hot_peak = max(hot_peak, manager.stats().tracked_tasks)
        self.assertLessEqual(hot_peak, 6)
        self.assertEqual(len(calls), 18)
        # The two newest terminal tasks remain hot until explicitly spilled.
        self.assertEqual(manager.stats().cold_history_rows, 16)
        self.assertEqual(manager.stats().tracked_tasks, 2)
        spill = manager.spill_history(keep_terminal=0)
        self.assertTrue(spill["enabled"])
        self.assertEqual(spill["spilled"], 2)
        stats = manager.stats()
        self.assertEqual(stats.tracked_tasks, 0)
        self.assertEqual(stats.cold_history_rows, 18)
        self.assertEqual(stats.cold_spilled_tasks_total, 18)
        self.assertEqual(history.count(), 18)

        old = "tier-req-000"
        q = manager.query_task(old, TOOL_ID, AUTH)
        self.assertEqual(
            (
                q.state,
                q.status,
                q.code,
                q.accepted,
                q.cold_history,
                q.result_available,
                q.reclaimed,
            ),
            (
                "terminal",
                "terminal_summary",
                "OK",
                True,
                True,
                False,
                True,
            ),
        )
        self.assertIsNotNone(q.receipt)
        self.assertIsNone(q.receipt.result)
        dup = manager.submit_task(
            ToolRequest(old, TOOL_ID, {"value": 0, "note": ARG_SECRET}),
            AUTH,
        )
        self.assertTrue(dup.accepted and dup.duplicate and dup.cold_history)
        self.assertEqual(dup.code, "OK")
        conflict = manager.submit_task(
            ToolRequest(old, TOOL_ID, {"value": 999}),
            AUTH,
        )
        self.assertFalse(conflict.accepted)
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        denied = manager.query_task(old, TOOL_ID, OTHER_AUTH)
        self.assertEqual((denied.state, denied.code), ("denied", "PERMISSION_DENIED"))
        wrong_tool = manager.query_task(old, "tier.other", AUTH)
        self.assertEqual(wrong_tool.code, "REQUEST_NOT_FOUND")
        waited = manager.wait_task(old, TOOL_ID, AUTH, timeout_s=1.0)
        self.assertTrue(waited.cold_history)
        self.assertEqual(waited.code, "OK")
        cancelled = manager.cancel_task(old, TOOL_ID, AUTH)
        self.assertTrue(cancelled.cold_history)
        self.assertEqual(cancelled.code, "OK")
        self.assertEqual(len(calls), 18)
        final_stats = manager.stats()
        self.assertEqual(final_stats.cold_duplicates_total, 1)
        self.assertEqual(final_stats.cold_conflicts_total, 1)

        record = history.lookup_record(old)
        self.assertIsNotNone(record)
        self.assertEqual(record.receipt_code, "OK")
        self.assertEqual(record.required_permissions, frozenset({PERMISSION}))
        raw = Path(history.path).read_bytes()
        self.assertNotIn(ARG_SECRET.encode(), raw)
        self.assertNotIn(RESULT_SECRET.encode(), raw)
        self.assertNotIn(b'"note"', raw)
        self.assertNotIn(b'"value"', raw)

    def test_waiter_inflight_cleaning_and_queued_cancel_are_safe(self) -> None:
        hold_started = threading.Event()
        hold_release = threading.Event()
        hold_calls: list[int] = []
        echo_calls: list[int] = []

        def hold_handler(arguments: dict[str, Any], context: Any) -> Any:
            hold_calls.append(int(arguments["value"]))
            hold_started.set()
            hold_release.wait(4.0)
            return {"value": int(arguments["value"])}

        def echo_handler(arguments: dict[str, Any], context: Any) -> Any:
            echo_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        history = self._history_store("waiter.sqlite3", max_pages=100)
        runtime = self._runtime(
            hold_handler,
            history_store=history,
            tool_id="tier.hold",
            plugin_id="hold-plugin",
        )
        # Add the echo tool to the same plugin.
        runtime.register_plugin(
            PluginSpec(
                "echo-plugin",
                (
                    ToolSpec(
                        "tier.echo",
                        "Echo.",
                        {"value": ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        echo_handler,
                    ),
                ),
            )
        )
        self.assertEqual(runtime.start_plugin("echo-plugin").code, "STARTED")
        manager = self._manager(
            runtime,
            max_concurrency=1,
            max_queue_size=4,
            max_terminal_history=0,
            max_tracked_tasks=4,
            history_keep_terminal=0,
        )
        hold_id = "hold-req-1"
        first = manager.submit_task(
            ToolRequest(hold_id, "tier.hold", {"value": 1}), AUTH
        )
        self.assertTrue(first.accepted)
        self.assertTrue(hold_started.wait(2.0))
        queued_id = "queued-cancel-req"
        second = manager.submit_task(
            ToolRequest(queued_id, "tier.echo", {"value": 2}), AUTH
        )
        self.assertTrue(second.accepted)
        self.assertEqual(second.state, "queued")
        cancelled = manager.cancel_task(queued_id, "tier.echo", AUTH)
        self.assertEqual(
            (cancelled.state, cancelled.status, cancelled.code, cancelled.cancel_requested),
            ("terminal", "terminal_summary", "CANCELLED", True),
        )
        self.assertTrue(cancelled.cold_history)
        self.assertEqual(echo_calls, [])
        self.assertIsNotNone(history.lookup_record(queued_id))

        # A waiter on the running task is not cleared while running.
        wait_thread, wait_box = async_call(
            lambda: manager.wait_task(
                hold_id, "tier.hold", AUTH, timeout_s=3.0
            )
        )
        self._wait_until(lambda: manager.stats().waiting_tasks >= 1)
        while_spill = manager.spill_history(keep_terminal=0)
        self.assertGreaterEqual(while_spill["skipped_active"], 1)
        self.assertEqual(manager.stats().running_tasks, 1)
        hold_release.set()
        waited = join_call(self, wait_thread, wait_box)
        self.assertEqual((waited.status, waited.code), ("ok", "OK"))
        self.assertEqual(waited.receipt.result["value"], 1)
        self.assertEqual(hold_calls, [1])
        self.assertEqual(echo_calls, [])
        self._wait_until(
            lambda: manager.stats().cold_history_rows >= 2
            and manager.stats().tracked_tasks == 0
        )
        cold_hold = manager.query_task(hold_id, "tier.hold", AUTH)
        self.assertTrue(cold_hold.cold_history)
        self.assertEqual(cold_hold.code, "OK")
        self.assertIsNone(cold_hold.receipt.result)

        # A timed-out task whose handler still runs is cleaning and is not
        # spilled until the worker has actually exited.
        timeout_release = threading.Event()
        timeout_started = threading.Event()

        def stubborn(arguments: dict[str, Any], context: Any) -> Any:
            timeout_started.set()
            timeout_release.wait(4.0)
            return {"value": 9}

        rt2 = self._runtime(
            stubborn,
            history_store=history,
            tool_id="tier.stubborn",
            plugin_id="stubborn-plugin",
            cleanup_grace_s=0.05,
        )
        mgr2 = self._manager(
            rt2,
            max_concurrency=1,
            max_queue_size=2,
            max_terminal_history=0,
            history_keep_terminal=0,
            max_tracked_tasks=2,
        )
        timeout_id = "timeout-req-1"
        self.assertTrue(
            mgr2.submit_task(
                ToolRequest(timeout_id, "tier.stubborn", {"value": 9}),
                AUTH,
                timeout_s=0.05,
            ).accepted
        )
        self.assertTrue(timeout_started.wait(2.0))
        terminal = mgr2.wait_task(timeout_id, "tier.stubborn", AUTH, timeout_s=2.0)
        self.assertEqual(terminal.code, "TIMEOUT")
        skipped = mgr2.spill_history(keep_terminal=0)
        self.assertGreaterEqual(skipped["skipped_cleaning"], 1)
        self.assertEqual(mgr2.stats().tracked_tasks, 1)
        timeout_release.set()
        self._wait_until(
            lambda: mgr2.stats().tracked_tasks == 0
            and manager.stats().cold_history_rows >= 3
        )
        cold_timeout = mgr2.query_task(timeout_id, "tier.stubborn", AUTH)
        self.assertTrue(cold_timeout.cold_history)
        self.assertEqual(cold_timeout.code, "TIMEOUT")
        self.assertIsNone(cold_timeout.receipt.result)

    def test_runtime_direct_spill_restart_cold_fallback_and_unavailable_fail_closed(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"]), "secret": RESULT_SECRET}

        history = self._history_store("direct.sqlite3", max_pages=128)
        runtime = self._runtime(
            handler,
            history_store=history,
            history_keep_terminal=0,
        )
        runtime.register_plugin(
            PluginSpec(
                "other-plugin",
                (
                    ToolSpec(
                        "tier.other",
                        "Other.",
                        {"value": ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        handler,
                    ),
                ),
            )
        )
        self.assertEqual(runtime.start_plugin("other-plugin").code, "STARTED")
        rid = "direct-req-1"
        first = runtime.invoke(
            ToolRequest(rid, TOOL_ID, {"value": 5, "note": ARG_SECRET}),
            AUTH,
        )
        self.assertEqual((first.status, first.code), ("ok", "OK"))
        self.assertEqual(first.result["secret"], RESULT_SECRET)
        self.assertEqual(runtime.retention_stats()["cached_requests"], 0)
        self.assertEqual(runtime.retention_stats()["cold_spilled_requests_total"], 1)
        self.assertEqual(len(calls), 1)
        duplicate = runtime.invoke(
            ToolRequest(rid, TOOL_ID, {"value": 5, "note": ARG_SECRET}),
            AUTH,
        )
        self.assertEqual(
            (duplicate.status, duplicate.code, duplicate.result),
            ("terminal_summary", "OK", None),
        )
        conflict = runtime.invoke(
            ToolRequest(rid, TOOL_ID, {"value": 6}), AUTH
        )
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        wrong_tool = runtime.invoke(
            ToolRequest(rid, "tier.other", {"value": 5}), AUTH
        )
        self.assertEqual(wrong_tool.code, "REQUEST_CONFLICT")
        denied = runtime.invoke(
            ToolRequest(rid, TOOL_ID, {"value": 5}), OTHER_AUTH
        )
        self.assertEqual(denied.code, "PERMISSION_DENIED")
        q = runtime.query_receipt(rid, TOOL_ID, AUTH)
        self.assertEqual(
            (q.state, q.status, q.code, q.result_available),
            ("terminal", "ok", "OK", False),
        )
        self.assertNotIn(RESULT_SECRET, json.dumps(q.to_dict()))
        self.assertEqual(len(calls), 1)

        # Independent runtime restart reads the durable cold tier by current
        # raw Authorization permissions and never replays the handler.
        restart_calls: list[int] = []

        def restart_handler(arguments: dict[str, Any], context: Any) -> Any:
            restart_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        runtime2 = self._runtime(
            restart_handler,
            history_store=history,
            plugin_id="restart-plugin",
        )
        q2 = runtime2.query_receipt(rid, TOOL_ID, AUTH)
        self.assertEqual((q2.state, q2.status, q2.code), ("terminal", "ok", "OK"))
        denied2 = runtime2.query_receipt(rid, TOOL_ID, OTHER_AUTH)
        self.assertEqual((denied2.state, denied2.code), ("denied", "PERMISSION_DENIED"))
        dup2 = runtime2.invoke(
            ToolRequest(rid, TOOL_ID, {"value": 5, "note": ARG_SECRET}), AUTH
        )
        self.assertEqual((dup2.status, dup2.code), ("terminal_summary", "OK"))
        con2 = runtime2.invoke(
            ToolRequest(rid, TOOL_ID, {"value": 9}), AUTH
        )
        self.assertEqual(con2.code, "REQUEST_CONFLICT")
        self.assertEqual(restart_calls, [])

        # Storage loss/tamper fails closed before executing any handler.
        os.unlink(history.path)
        unavailable = runtime2.invoke(
            ToolRequest(rid, TOOL_ID, {"value": 5}), AUTH
        )
        self.assertEqual(
            (unavailable.status, unavailable.code),
            ("storage_error", "STORAGE_UNAVAILABLE"),
        )
        q3 = runtime2.query_receipt(rid, TOOL_ID, AUTH)
        self.assertEqual(q3.state, "storage_error")
        self.assertEqual(q3.code, "STORAGE_UNAVAILABLE")
        self.assertEqual(restart_calls, [])

    def test_managed_isolation_restart_revocation_and_no_credentials(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        history = self._history_store("managed.sqlite3", max_pages=256)
        runtime = self._runtime(handler, history_store=history)
        manager = self._manager(
            runtime,
            max_concurrency=2,
            max_queue_size=4,
            max_tracked_tasks=8,
            max_terminal_history=1,
            history_keep_terminal=1,
            seal_terminal_tasks=True,
            compact_retired_grants=True,
            max_retired_grants=16,
        )
        grant = manager.issue_task_authorization(AUTH, name="managed-tier")
        for i in range(5):
            rid = f"managed-req-{i}"
            self.assertTrue(
                manager.submit_task(
                    ToolRequest(rid, TOOL_ID, {"value": i}), grant
                ).accepted
            )
            done = manager.wait_task(rid, TOOL_ID, grant, timeout_s=3.0)
            self.assertEqual(done.code, "OK")
            manager.maintain()
        manager.spill_history(keep_terminal=0)
        stats = manager.stats()
        self.assertEqual(stats.cold_spilled_tasks_total, 5)
        self.assertEqual(stats.tracked_tasks, 0)
        old = "managed-req-0"
        q = manager.query_task(old, TOOL_ID, grant)
        self.assertEqual(
            (q.state, q.status, q.code, q.accepted, q.cold_history),
            ("terminal", "terminal_summary", "OK", True, True),
        )
        raw = manager.query_task(old, TOOL_ID, AUTH)
        self.assertEqual((raw.state, raw.code), ("denied", "PERMISSION_DENIED"))
        other_grant = manager.issue_task_authorization(AUTH, name="other")
        wrong_grant = manager.query_task(old, TOOL_ID, other_grant)
        self.assertEqual(wrong_grant.code, "PERMISSION_DENIED")
        dup = manager.submit_task(
            ToolRequest(old, TOOL_ID, {"value": 0}), grant
        )
        self.assertTrue(dup.accepted and dup.duplicate and dup.cold_history)
        conflict = manager.submit_task(
            ToolRequest(old, TOOL_ID, {"value": 99}), grant
        )
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(len(calls), 5)
        self.assertEqual(manager.revoke_task_authorization(grant).code, "REVOKED")
        revoked_q = manager.query_task(old, TOOL_ID, grant)
        self.assertEqual(revoked_q.code, "PERMISSION_DENIED")
        self.assertEqual(manager.query_task(old, TOOL_ID, grant).state, "denied")

        # Fresh manager/runtime on the same cold store cannot read managed
        # summaries with raw auth or a new grant; identity collision is
        # rejected before execution.
        fresh_calls: list[int] = []

        def fresh_handler(arguments: dict[str, Any], context: Any) -> Any:
            fresh_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        runtime2 = self._runtime(
            fresh_handler,
            history_store=history,
            plugin_id="fresh-plugin",
        )
        manager2 = self._manager(
            runtime2,
            max_concurrency=2,
            max_queue_size=4,
            max_tracked_tasks=8,
            history_store=history,
        )
        new_grant = manager2.issue_task_authorization(AUTH, name="fresh")
        fresh_grant_q = manager2.query_task(old, TOOL_ID, new_grant)
        self.assertEqual(
            (fresh_grant_q.state, fresh_grant_q.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        fresh_raw_q = manager2.query_task(old, TOOL_ID, AUTH)
        self.assertEqual(fresh_raw_q.code, "REQUEST_NOT_FOUND")
        old_grant_q = manager2.query_task(old, TOOL_ID, grant)
        self.assertEqual(old_grant_q.code, "PERMISSION_DENIED")
        fresh_submit = manager2.submit_task(
            ToolRequest(old, TOOL_ID, {"value": 0}), new_grant
        )
        self.assertFalse(fresh_submit.accepted)
        self.assertEqual(fresh_submit.code, "REQUEST_CONFLICT")
        raw_submit = manager2.submit_task(
            ToolRequest(old, TOOL_ID, {"value": 0}), AUTH
        )
        self.assertFalse(raw_submit.accepted)
        self.assertEqual(raw_submit.code, "PERMISSION_DENIED")
        self.assertEqual(
            runtime2.query_receipt(old, TOOL_ID, AUTH).state,
            "not_found",
        )
        self.assertEqual(
            runtime2.invoke(
                ToolRequest(old, TOOL_ID, {"value": 0}), AUTH
            ).code,
            "REQUEST_CONFLICT",
        )
        self.assertEqual(fresh_calls, [])
        # Cold database stores only hashed bindings, never grant credentials.
        raw_db = Path(history.path).read_bytes()
        self.assertNotIn(grant.grant_id.encode(), raw_db)
        self.assertNotIn(new_grant.grant_id.encode(), raw_db)
        self.assertNotIn(manager._manager_nonce.encode(), raw_db)
        record = history.lookup_record(old)
        self.assertEqual(record.ownership, "managed")
        self.assertEqual(len(record.manager_binding), 32)
        self.assertEqual(len(record.grant_binding), 32)

    def test_unknown_failure_write_failed_and_conflict_boundaries(self) -> None:
        def unknown_handler(arguments: dict[str, Any], context: Any) -> Any:
            raise ToolExecutionError("OUTCOME_UNKNOWN")

        def failed_handler(arguments: dict[str, Any], context: Any) -> Any:
            raise ToolExecutionError("TOOL_FAILED")

        history = self._history_store("unknown.sqlite3", max_pages=128)
        runtime = self._runtime(
            unknown_handler,
            history_store=history,
            tool_id="tier.unknown",
            plugin_id="unknown-plugin",
            history_keep_terminal=1,
        )
        runtime.register_plugin(
            PluginSpec(
                "failed-plugin",
                (
                    ToolSpec(
                        "tier.fail",
                        "Fail.",
                        {"value": ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        failed_handler,
                    ),
                ),
            )
        )
        self.assertEqual(runtime.start_plugin("failed-plugin").code, "STARTED")
        manager = self._manager(
            runtime,
            max_concurrency=2,
            max_queue_size=4,
            max_tracked_tasks=8,
            max_terminal_history=0,
            history_keep_terminal=0,
        )
        unknown_id = "unknown-req-1"
        self.assertTrue(
            manager.submit_task(
                ToolRequest(unknown_id, "tier.unknown", {"value": 1}), AUTH
            ).accepted
        )
        unknown_done = manager.wait_task(
            unknown_id, "tier.unknown", AUTH, timeout_s=3.0
        )
        self.assertEqual((unknown_done.status, unknown_done.code), ("unknown", "OUTCOME_UNKNOWN"))
        fail_id = "fail-req-1"
        self.assertTrue(
            manager.submit_task(
                ToolRequest(fail_id, "tier.fail", {"value": 2}), AUTH
            ).accepted
        )
        fail_done = manager.wait_task(fail_id, "tier.fail", AUTH, timeout_s=3.0)
        self.assertEqual(fail_done.code, "TOOL_FAILED")
        manager.spill_history(keep_terminal=0)
        uq = manager.query_task(unknown_id, "tier.unknown", AUTH)
        self.assertTrue(uq.cold_history)
        self.assertEqual(
            (uq.state, uq.status, uq.code),
            ("terminal", "unknown", "OUTCOME_UNKNOWN"),
        )
        fq = manager.query_task(fail_id, "tier.fail", AUTH)
        self.assertTrue(fq.cold_history)
        self.assertEqual(
            (fq.state, fq.status, fq.code),
            ("terminal", "terminal_summary", "TOOL_FAILED"),
        )
        rq = runtime.query_receipt(unknown_id, "tier.unknown", AUTH)
        self.assertEqual((rq.state, rq.status, rq.code), ("unknown", "unknown", "OUTCOME_UNKNOWN"))

        # Persistent claimed (Unknown) evidence is also preserved through the
        # cold tier without writing a terminal SQLite row or replaying.
        p_calls: list[int] = []

        def persistent_unknown(arguments: dict[str, Any], context: Any) -> Any:
            p_calls.append(int(arguments["value"]))
            raise ToolExecutionError("OUTCOME_UNKNOWN")

        p_store = SqliteStore(str(self.tmp / "punknown.sqlite3"), busy_timeout_s=0.2)
        p_history = self._history_store("punknown-history.sqlite3", max_pages=128)
        p_runtime = self._runtime(
            persistent_unknown,
            history_store=p_history,
            store=p_store,
            tool_id="tier.punknown",
            plugin_id="punknown-plugin",
        )
        p_manager = self._manager(
            p_runtime,
            max_concurrency=1,
            max_queue_size=2,
            max_tracked_tasks=4,
            max_terminal_history=0,
            history_keep_terminal=0,
        )
        p_id = "persistent-unknown-req"
        self.assertTrue(
            p_manager.submit_task(
                ToolRequest(p_id, "tier.punknown", {"value": 41}), AUTH
            ).accepted
        )
        p_done = p_manager.wait_task(p_id, "tier.punknown", AUTH, timeout_s=3.0)
        self.assertEqual((p_done.status, p_done.code), ("unknown", "OUTCOME_UNKNOWN"))
        p_manager.spill_history(keep_terminal=0)
        stored_row = p_store.lookup_invocation(p_id)
        self.assertIsNotNone(stored_row)
        self.assertEqual(stored_row.phase, "claimed")
        self.assertIsNone(stored_row.outcome_code)
        self.assertEqual(stored_row.ownership, "unmanaged")
        p_cold_q = p_manager.query_task(p_id, "tier.punknown", AUTH)
        self.assertTrue(p_cold_q.cold_history)
        self.assertEqual(
            (p_cold_q.state, p_cold_q.status, p_cold_q.code),
            ("terminal", "unknown", "OUTCOME_UNKNOWN"),
        )
        p_cold_dup = p_manager.submit_task(
            ToolRequest(p_id, "tier.punknown", {"value": 41}), AUTH
        )
        self.assertTrue(p_cold_dup.accepted and p_cold_dup.duplicate and p_cold_dup.cold_history)
        self.assertEqual(p_cold_dup.code, "OUTCOME_UNKNOWN")
        p_invoke_dup = p_runtime.invoke(
            ToolRequest(p_id, "tier.punknown", {"value": 41}), AUTH
        )
        self.assertEqual(
            (p_invoke_dup.status, p_invoke_dup.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self.assertEqual(p_calls, [41])

        # Conflict task (runtime direct record mismatch) is conservatively
        # retained hot and not silently migrated to the cold tier.
        direct_id = "conflict-direct-req"
        direct = runtime.invoke(
            ToolRequest(direct_id, "tier.unknown", {"value": 3}), AUTH
        )
        self.assertEqual(direct.code, "OUTCOME_UNKNOWN")
        conflict_id = "conflict-task-req"
        # Use a fresh manager/runtime with no pre-existing direct record and
        # inject the conflict through runtime duplicate semantics by creating
        # the direct record first in the same runtime.
        direct_id2 = "conflict-task-req"
        direct2 = runtime.invoke(
            ToolRequest(direct_id2, "tier.fail", {"value": 4}), AUTH
        )
        self.assertEqual(direct2.code, "TOOL_FAILED")
        conflict_manager = self._manager(
            runtime,
            max_concurrency=2,
            max_queue_size=4,
            max_tracked_tasks=8,
            max_terminal_history=0,
            history_keep_terminal=0,
        )
        self.assertTrue(
            conflict_manager.submit_task(
                ToolRequest(direct_id2, "tier.fail", {"value": 999}), AUTH
            ).accepted
        )
        conflict_done = conflict_manager.wait_task(
            direct_id2, "tier.fail", AUTH, timeout_s=3.0
        )
        self.assertEqual(conflict_done.code, "REQUEST_CONFLICT")
        skipped = conflict_manager.spill_history(keep_terminal=0)
        self.assertGreaterEqual(skipped["skipped"], 1)
        self.assertEqual(conflict_manager.stats().tracked_tasks, 1)
        conflict_hot = conflict_manager.query_task(
            direct_id2, "tier.fail", AUTH
        )
        self.assertEqual(conflict_hot.code, "REQUEST_CONFLICT")
        self.assertFalse(conflict_hot.cold_history)
        self.assertIsNone(history.lookup_record(direct_id2))

        # TERMINAL_WRITE_FAILED evidence is preserved through the cold tier
        # and replay never re-executes the handler.
        write_calls: list[int] = []

        def write_handler(arguments: dict[str, Any], context: Any) -> Any:
            write_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        sql_store = SqliteStore(str(self.tmp / "writefail.sqlite3"), busy_timeout_s=0.2)
        write_history = self._history_store("writefail-history.sqlite3", max_pages=128)
        write_runtime = self._runtime(
            write_handler,
            history_store=write_history,
            store=sql_store,
            tool_id="tier.write",
            plugin_id="write-plugin",
        )
        write_manager = self._manager(
            write_runtime,
            max_concurrency=1,
            max_queue_size=2,
            max_tracked_tasks=4,
            max_terminal_history=0,
            history_keep_terminal=0,
        )
        write_id = "write-fail-req"
        with mock.patch.object(
            sql_store,
            "finish_terminal",
            side_effect=StoreUnavailableError(),
        ):
            self.assertTrue(
                write_manager.submit_task(
                    ToolRequest(write_id, "tier.write", {"value": 7}),
                    AUTH,
                ).accepted
            )
            write_done = write_manager.wait_task(
                write_id, "tier.write", AUTH, timeout_s=3.0
            )
        self.assertEqual(
            (write_done.status, write_done.code),
            ("unknown", "TERMINAL_WRITE_FAILED"),
        )
        write_manager.spill_history(keep_terminal=0)
        wq = write_manager.query_task(write_id, "tier.write", AUTH)
        self.assertTrue(wq.cold_history)
        self.assertEqual(
            (wq.state, wq.status, wq.code),
            ("terminal", "unknown", "TERMINAL_WRITE_FAILED"),
        )
        wdup = write_manager.submit_task(
            ToolRequest(write_id, "tier.write", {"value": 7}), AUTH
        )
        self.assertTrue(wdup.accepted and wdup.duplicate and wdup.cold_history)
        self.assertEqual(wdup.code, "TERMINAL_WRITE_FAILED")
        self.assertEqual(write_calls, [7])

    def test_cold_capacity_exhaustion_old_replay_maintenance_and_recovery(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        history = self._history_store(
            "capacity.sqlite3",
            max_pages=16,
            insert_headroom_pages=1,
        )
        runtime = self._runtime(handler, history_store=history)
        manager = self._manager(
            runtime,
            max_concurrency=2,
            max_queue_size=8,
            max_tracked_tasks=8,
            max_terminal_history=0,
            history_keep_terminal=0,
        )
        ids = [
            "req-" + hashlib.sha256(str(i).encode()).hexdigest()[:16]
            for i in range(120)
        ]
        random.Random(3).shuffle(ids)
        accepted: list[tuple[str, int]] = []
        rejected_status: Any = None
        for index, rid in enumerate(ids):
            submitted = manager.submit_task(
                ToolRequest(rid, TOOL_ID, {"value": index}), AUTH
            )
            if not submitted.accepted:
                rejected_status = submitted
                break
            accepted.append((rid, index))
            done = manager.wait_task(rid, TOOL_ID, AUTH, timeout_s=3.0)
            self.assertEqual(done.code, "OK")
            manager.maintain()
        self.assertIsNotNone(rejected_status)
        self.assertEqual(rejected_status.code, "CAPACITY_EXCEEDED")
        self.assertEqual(rejected_status.state, "rejected")
        expected_executions = len(accepted)
        self.assertEqual(len(calls), expected_executions)
        stats = manager.stats()
        self.assertGreaterEqual(stats.cold_capacity_rejections_total, 1)
        self.assertEqual(stats.cold_history_rows, expected_executions)
        self.assertEqual(history.count(), expected_executions)
        self.assertFalse(history.stats()["can_accept_new"])

        old_rid, old_value = accepted[0]
        old_q = manager.query_task(old_rid, TOOL_ID, AUTH)
        self.assertTrue(old_q.cold_history)
        self.assertEqual(old_q.code, "OK")
        old_dup = manager.submit_task(
            ToolRequest(old_rid, TOOL_ID, {"value": old_value}), AUTH
        )
        self.assertTrue(old_dup.accepted and old_dup.duplicate)
        old_conflict = manager.submit_task(
            ToolRequest(old_rid, TOOL_ID, {"value": old_value + 10000}), AUTH
        )
        self.assertEqual(old_conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(len(calls), expected_executions)

        maintenance_before = history.stats()
        maintenance = history.maintenance(vacuum=True, clean_sidecars=True)
        self.assertTrue(maintenance["rows_preserved"])
        self.assertEqual(maintenance["rows_after"], expected_executions)
        self.assertGreater(maintenance["reclaimed_pages"], 0)
        self.assertTrue(maintenance["after"]["can_accept_new"])
        self.assertEqual(
            maintenance["row_digest_before"],
            maintenance["row_digest_after"],
        )
        new_rid = "req-after-maintenance"
        after_maintenance = manager.submit_task(
            ToolRequest(new_rid, TOOL_ID, {"value": 9000}), AUTH
        )
        self.assertTrue(after_maintenance.accepted)
        done = manager.wait_task(new_rid, TOOL_ID, AUTH, timeout_s=3.0)
        self.assertEqual(done.code, "OK")
        self.assertEqual(len(calls), expected_executions + 1)
        # Raising the quota recovers capacity for further new identities.
        before_limits = history.stats()["max_pages"]
        history.set_limits(max_pages=48)
        self.assertGreater(history.stats()["max_pages"], before_limits)
        second_rid = "req-after-limit-increase"
        after_limit = manager.submit_task(
            ToolRequest(second_rid, TOOL_ID, {"value": 9001}), AUTH
        )
        self.assertTrue(after_limit.accepted)
        done = manager.wait_task(second_rid, TOOL_ID, AUTH, timeout_s=3.0)
        self.assertEqual(done.code, "OK")
        self.assertEqual(len(calls), expected_executions + 2)
        self.assertIsNotNone(
            history.lookup_record(old_rid)
        )
        self.assertEqual(
            history.count(), expected_executions + 2
        )
        self.assertGreaterEqual(
            history.stats()["page_count"],
            maintenance_before["page_count"] - 1,
        )

    def test_storage_unavailable_tamper_and_capacity_failure_keep_hot_and_recover(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        history_path = str(self.tmp / "inject.sqlite3")
        history = SqliteHistoryStore(
            history_path,
            page_size=1024,
            max_pages=64,
            insert_headroom_pages=1,
            journal_reserve_pages=2,
        )
        runtime = self._runtime(handler, history_store=history)
        manager = self._manager(
            runtime,
            max_concurrency=2,
            max_queue_size=4,
            max_tracked_tasks=4,
            max_terminal_history=0,
            history_keep_terminal=0,
        )
        for i in range(3):
            rid = f"inject-req-{i}"
            self.assertTrue(
                manager.submit_task(
                    ToolRequest(rid, TOOL_ID, {"value": i}), AUTH
                ).accepted
            )
            done = manager.wait_task(rid, TOOL_ID, AUTH, timeout_s=3.0)
            self.assertEqual(done.code, "OK")
        manager.spill_history(keep_terminal=0)
        self.assertEqual(len(calls), 3)

        # Injected cold-store failure keeps the hot record and refuses a new
        # identity before executing its handler.
        with mock.patch.object(
            history,
            "insert",
            side_effect=StoreCapacityError(),
        ):
            self.assertTrue(
                manager.submit_task(
                    ToolRequest("inject-hot-req", TOOL_ID, {"value": 50}),
                    AUTH,
                ).accepted
            )
            hot_done = manager.wait_task(
                "inject-hot-req", TOOL_ID, AUTH, timeout_s=3.0
            )
            self.assertEqual(hot_done.code, "OK")
            # Spilling the new hot task hits the injected capacity error.
            manager.spill_history(keep_terminal=0)
            hot_q = manager.query_task(
                "inject-hot-req", TOOL_ID, AUTH
            )
            self.assertTrue(hot_q.cold_history is False)
            self.assertEqual(hot_q.code, "OK")
            self.assertEqual(len(calls), 4)
            self.assertGreaterEqual(
                manager.stats().cold_spill_failures_total, 1
            )
        # Cold store becomes untrusted: reads, queries and new submits fail
        # closed, while the hot record in memory is not lost.
        raw = sqlite3.connect(history_path)
        try:
            raw.execute("CREATE TABLE tampered (x INTEGER)")
            raw.commit()
        finally:
            raw.close()
        corrupted_q = manager.query_task(
            "inject-req-0", TOOL_ID, AUTH
        )
        self.assertEqual(
            (corrupted_q.state, corrupted_q.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        corrupt_submit = manager.submit_task(
            ToolRequest("inject-new-after-tamper", TOOL_ID, {"value": 70}),
            AUTH,
        )
        self.assertFalse(corrupt_submit.accepted)
        self.assertEqual(corrupt_submit.state, "storage_error")
        self.assertEqual(corrupt_submit.code, "STORE_UNTRUSTED")
        self.assertEqual(len(calls), 4)
        self.assertEqual(manager.stats().cold_history_error, "STORE_UNTRUSTED")
        # Hot in-memory task is still queryable even with cold corruption.
        hot_still = manager.query_task(
            "inject-hot-req", TOOL_ID, AUTH
        )
        self.assertFalse(hot_still.cold_history)
        self.assertEqual(hot_still.code, "OK")

        # Recover safely on a clean cold store after replacing the tampered file.
        # Use a fresh store path by rewriting the file from scratch is not
        # possible without losing evidence; instead test explicit recovery by
        # deleting the tampered file and creating a fresh cold store on a
        # manager restart (documented safe recovery).
        os.unlink(history_path)
        fresh_history = SqliteHistoryStore(
            history_path,
            page_size=1024,
            max_pages=64,
            insert_headroom_pages=1,
            journal_reserve_pages=2,
        )
        fresh_calls: list[int] = []

        def fresh_handler(arguments: dict[str, Any], context: Any) -> Any:
            fresh_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        runtime2 = self._runtime(
            fresh_handler,
            history_store=fresh_history,
            plugin_id="recover-plugin",
        )
        manager2 = self._manager(
            runtime2,
            max_concurrency=2,
            max_queue_size=4,
            max_tracked_tasks=4,
            max_terminal_history=0,
            history_keep_terminal=0,
            history_store=fresh_history,
        )
        recovered = manager2.submit_task(
            ToolRequest("recover-req-1", TOOL_ID, {"value": 88}),
            AUTH,
        )
        self.assertTrue(recovered.accepted)
        done = manager2.wait_task(
            "recover-req-1", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        self.assertEqual(fresh_calls, [88])
        self.assertIsNotNone(fresh_history.lookup_record("recover-req-1"))

    def test_sqlite_store_capacity_manager_rejection_replay_maintenance_and_recovery(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        sql_path = str(self.tmp / "store-capacity.sqlite3")
        sql_store = SqliteStore(
            sql_path,
            busy_timeout_s=0.2,
            page_size=1024,
            max_pages=16,
            insert_headroom_pages=1,
            journal_reserve_pages=2,
        )
        runtime = self._runtime(handler, store=sql_store)
        manager = self._manager(
            runtime,
            max_concurrency=1,
            max_queue_size=8,
            max_tracked_tasks=128,
            max_terminal_history=64,
        )
        ids = [
            "req-" + hashlib.sha256(str(i).encode()).hexdigest()[:16]
            for i in range(120)
        ]
        random.Random(4).shuffle(ids)
        accepted: list[tuple[str, int]] = []
        rejection: Any = None
        for index, rid in enumerate(ids):
            submitted = manager.submit_task(
                ToolRequest(rid, TOOL_ID, {"value": index}), AUTH
            )
            if not submitted.accepted:
                rejection = submitted
                break
            accepted.append((rid, index))
            done = manager.wait_task(rid, TOOL_ID, AUTH, timeout_s=3.0)
            self.assertEqual(done.code, "OK")
        self.assertIsNotNone(rejection)
        self.assertEqual(rejection.code, "CAPACITY_EXCEEDED")
        self.assertGreaterEqual(manager.stats().store_capacity_rejections_total, 1)
        self.assertEqual(len(calls), len(accepted))
        store_stats = sql_store.capacity_stats()
        self.assertFalse(store_stats["can_accept_new"])
        self.assertGreater(store_stats["capacity_rejections"], 0)
        self.assertLessEqual(
            store_stats["page_count"], store_stats["effective_page_limit"]
        )
        old_rid, old_value = accepted[0]
        old_q = manager.query_task(old_rid, TOOL_ID, AUTH)
        self.assertEqual((old_q.state, old_q.code), ("terminal", "OK"))
        # Duplicate/replay of an already persisted identity remains valid even
        # while new identities are rejected.
        old_dup = manager.submit_task(
            ToolRequest(old_rid, TOOL_ID, {"value": old_value}), AUTH
        )
        self.assertTrue(old_dup.accepted and old_dup.duplicate)
        self.assertEqual(old_dup.code, "OK")
        old_conflict = manager.submit_task(
            ToolRequest(old_rid, TOOL_ID, {"value": old_value + 999}), AUTH
        )
        self.assertEqual(old_conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(len(calls), len(accepted))
        maintenance = sql_store.maintenance(vacuum=True, clean_sidecars=True)
        self.assertTrue(maintenance["rows_preserved"])
        self.assertEqual(maintenance["rows_after"], len(accepted))
        sql_store.set_limits(max_pages=48)
        self.assertTrue(sql_store.capacity_stats()["can_accept_new"])
        new_rid = "req-sqlite-after-limit"
        new_submit = manager.submit_task(
            ToolRequest(new_rid, TOOL_ID, {"value": 5000}), AUTH
        )
        self.assertTrue(new_submit.accepted)
        done = manager.wait_task(new_rid, TOOL_ID, AUTH, timeout_s=3.0)
        self.assertEqual(done.code, "OK")
        self.assertEqual(len(calls), len(accepted) + 1)
        self.assertEqual(
            manager.query_task(new_rid, TOOL_ID, AUTH).code, "OK"
        )

    def test_concurrent_persistent_claims_do_not_exceed_capacity(self) -> None:
        path = str(self.tmp / "concurrent.sqlite3")
        calls: list[int] = []
        lock = threading.Lock()

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            with lock:
                calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        store_a = SqliteStore(
            path,
            busy_timeout_s=2.0,
            page_size=1024,
            max_pages=8,
            insert_headroom_pages=1,
            journal_reserve_pages=2,
        )
        store_b = SqliteStore(
            path,
            busy_timeout_s=2.0,
            page_size=1024,
            max_pages=8,
            insert_headroom_pages=1,
            journal_reserve_pages=2,
        )
        runtime = self._runtime(
            handler, store=store_a, cleanup_grace_s=0.2
        )
        ids = [
            "req-" + hashlib.sha256(str(i).encode()).hexdigest()[:16]
            for i in range(100)
        ]
        outcomes: list[str | None] = [None] * len(ids)

        def invoke_one(index: int) -> None:
            rid = ids[index]
            receipt = runtime.invoke(
                ToolRequest(rid, TOOL_ID, {"value": index}), AUTH
            )
            with lock:
                outcomes[index] = receipt.code
            self.assertIn(
                receipt.code,
                ("OK", "STORAGE_CAPACITY", "STORAGE_UNAVAILABLE"),
            )
            if receipt.code == "STORAGE_CAPACITY":
                self.assertEqual(receipt.status, "storage_error")

        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(invoke_one, range(100)))
        stats = store_b.capacity_stats()
        self.assertLessEqual(
            stats["page_count"], stats["effective_page_limit"]
        )
        ok_count = outcomes.count("OK")
        self.assertGreater(ok_count, 0)
        self.assertEqual(len(calls), ok_count)
        self.assertGreater(outcomes.count("STORAGE_CAPACITY"), 0)
        for index, outcome in enumerate(outcomes):
            if outcome == "STORAGE_CAPACITY":
                self.assertNotIn(index, calls)
        # A second connection instance sees every committed claim and rejects
        # new claims without clobbering old evidence.
        for index in range(100):
            rid = ids[index]
            stored = store_b.lookup_invocation(rid)
            if outcomes[index] == "OK":
                self.assertIsNotNone(stored)
                self.assertEqual(stored.phase, "terminal")
            else:
                self.assertIsNone(stored)
        with self.assertRaises(StoreCapacityError):
            store_b.claim(
                "req-new-after-concurrent",
                TOOL_ID,
                hashlib.sha256(b"new").hexdigest(),
            )


class CoreIpcColdHistoryTests(_ColdBase):
    def _core_binding(self, service: LocalCoreService) -> SyntheticCore:
        return self._core(service)

    def test_core_ipc_cold_query_duplicate_conflict_cancel_unknown_and_restart(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            if arguments.get("note") == "unknown":
                raise ToolExecutionError("OUTCOME_UNKNOWN")
            return {"value": int(arguments["value"])}

        history = self._history_store("core.sqlite3", max_pages=256)
        runtime = self._runtime(handler, history_store=history)
        manager = self._manager(
            runtime,
            max_concurrency=2,
            max_queue_size=4,
            max_tracked_tasks=16,
            max_terminal_history=None,
            history_keep_terminal=1,
        )
        service = self._service(
            "core.sock",
            runtime,
            manager,
            CoreHostBinding("core-scope", AUTH),
        )
        core = self._core_binding(service)
        submitted = core.submit_task(
            "core-op", "call-1", TOOL_ID, {"value": 7}
        )
        self.assertTrue(submitted["ok"] and submitted["result"]["accepted"])
        self.assertEqual(submitted["result"]["evidence"], "process")
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            q = core.query_task("core-op", "call-1")
            if q["result"]["state"] == "terminal":
                break
            time.sleep(0.01)
        self.assertEqual(q["result"]["state"], "terminal")
        self.assertEqual(q["result"]["evidence"], "process")
        manager.maintain()
        manager.spill_history(keep_terminal=0)
        cold_q = core.query_task("core-op", "call-1")
        self.assertEqual(
            (
                cold_q["result"]["state"],
                cold_q["result"]["status"],
                cold_q["result"]["code"],
                cold_q["result"]["evidence"],
                cold_q["result"]["accepted"],
                cold_q["result"]["receipt"],
                cold_q["result"]["reclaimed"],
            ),
            (
                "terminal",
                "terminal_summary",
                "OK",
                "persistent",
                False,
                None,
                True,
            ),
        )
        dup = core.submit_task("core-op", "call-1", TOOL_ID, {"value": 7})
        self.assertEqual(
            (
                dup["result"]["state"],
                dup["result"]["code"],
                dup["result"]["accepted"],
                dup["result"]["duplicate"],
                dup["result"]["evidence"],
                dup["result"]["receipt"],
            ),
            ("terminal", "OK", False, True, "persistent", None),
        )
        conflict = core.submit_task("core-op", "call-1", TOOL_ID, {"value": 8})
        self.assertEqual(
            (
                conflict["result"]["state"],
                conflict["result"]["code"],
                conflict["result"]["evidence"],
            ),
            ("rejected", "REQUEST_CONFLICT", "none"),
        )
        cancelled = core.cancel_task("core-op", "call-1")
        self.assertEqual(
            (
                cancelled["result"]["state"],
                cancelled["result"]["code"],
                cancelled["result"]["evidence"],
            ),
            ("terminal", "OK", "persistent"),
        )
        # Unknown cold history is surfaced as persistent_unknown.
        submitted_u = core.submit_task(
            "core-op",
            "call-unknown",
            TOOL_ID,
            {"value": 9, "note": "unknown"},
        )
        self.assertTrue(submitted_u["result"]["accepted"])
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            qu = core.query_task("core-op", "call-unknown")
            if qu["result"]["state"] == "terminal":
                break
            time.sleep(0.01)
        manager.maintain()
        manager.spill_history(keep_terminal=0)
        unknown_q = core.query_task("core-op", "call-unknown")
        self.assertEqual(
            (
                unknown_q["result"]["state"],
                unknown_q["result"]["code"],
                unknown_q["result"]["evidence"],
                unknown_q["result"]["accepted"],
                unknown_q["result"]["receipt"],
            ),
            ("unknown", "OUTCOME_UNKNOWN", "persistent_unknown", False, None),
        )
        self.assertEqual(len(calls), 2)

        # Independent Core/runtime/manager restart on the same cold store.
        restart_calls: list[int] = []

        def restart_handler(arguments: dict[str, Any], context: Any) -> Any:
            restart_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        runtime2 = self._runtime(
            restart_handler,
            history_store=history,
            plugin_id="core-restart-plugin",
        )
        manager2 = self._manager(
            runtime2,
            max_concurrency=2,
            max_queue_size=4,
            max_tracked_tasks=16,
            max_terminal_history=None,
            history_keep_terminal=1,
            history_store=history,
        )
        service2 = self._service(
            "core2.sock",
            runtime2,
            manager2,
            CoreHostBinding("core-scope", AUTH),
        )
        core2 = self._core_binding(service2)
        restart_q = core2.query_task("core-op", "call-1")
        self.assertEqual(
            (
                restart_q["result"]["state"],
                restart_q["result"]["code"],
                restart_q["result"]["evidence"],
                restart_q["result"]["receipt"],
            ),
            ("terminal", "OK", "persistent", None),
        )
        restart_dup = core2.submit_task(
            "core-op", "call-1", TOOL_ID, {"value": 7}
        )
        self.assertEqual(
            (
                restart_dup["result"]["state"],
                restart_dup["result"]["duplicate"],
                restart_dup["result"]["evidence"],
            ),
            ("terminal", True, "persistent"),
        )
        restart_conflict = core2.submit_task(
            "core-op", "call-1", TOOL_ID, {"value": 8}
        )
        self.assertEqual(
            restart_conflict["result"]["code"], "REQUEST_CONFLICT"
        )
        self.assertEqual(restart_calls, [])

    def test_core_ipc_managed_cold_isolation_and_storage_failure(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        history = self._history_store("corem.sqlite3", max_pages=256)
        runtime = self._runtime(handler, history_store=history)
        manager = self._manager(
            runtime,
            max_concurrency=2,
            max_queue_size=4,
            max_tracked_tasks=8,
            max_terminal_history=0,
            history_keep_terminal=0,
            history_store=history,
            compact_retired_grants=True,
            max_retired_grants=8,
        )
        grant = manager.issue_task_authorization(AUTH, name="core-managed")
        managed_service = self._service(
            "managed.sock",
            runtime,
            manager,
            CoreHostBinding("managed-scope", grant),
        )
        managed_core = self._core_binding(managed_service)
        raw_service = self._service(
            "raw.sock",
            runtime,
            manager,
            CoreHostBinding("managed-scope", AUTH),
        )
        raw_core = self._core_binding(raw_service)
        submitted = managed_core.submit_task(
            "managed-op", "call-1", TOOL_ID, {"value": 3}
        )
        self.assertTrue(submitted["result"]["accepted"])
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            q = managed_core.query_task("managed-op", "call-1")
            if q["result"]["state"] == "terminal":
                break
            time.sleep(0.01)
        manager.maintain()
        manager.spill_history(keep_terminal=0)
        managed_q = managed_core.query_task("managed-op", "call-1")
        self.assertEqual(
            (
                managed_q["result"]["state"],
                managed_q["result"]["code"],
                managed_q["result"]["evidence"],
                managed_q["result"]["accepted"],
            ),
            ("terminal", "OK", "persistent", False),
        )
        raw_q = raw_core.query_task("managed-op", "call-1")
        self.assertEqual(
            (
                raw_q["result"]["state"],
                raw_q["result"]["code"],
                raw_q["result"]["evidence"],
            ),
            ("denied", "PERMISSION_DENIED", "none"),
        )
        raw_dup = raw_core.submit_task(
            "managed-op", "call-1", TOOL_ID, {"value": 3}
        )
        self.assertEqual(raw_dup["result"]["code"], "PERMISSION_DENIED")
        self.assertEqual(len(calls), 1)
        self.assertEqual(
            manager.revoke_task_authorization(grant).code, "REVOKED"
        )
        revoked_q = managed_core.query_task("managed-op", "call-1")
        self.assertEqual(revoked_q["result"]["state"], "denied")

        # Fresh manager/runtime/Core service on the same cold store.
        fresh_calls: list[int] = []

        def fresh_handler(arguments: dict[str, Any], context: Any) -> Any:
            fresh_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        runtime2 = self._runtime(
            fresh_handler,
            history_store=history,
            plugin_id="fresh-core-plugin",
        )
        manager2 = self._manager(
            runtime2,
            max_concurrency=2,
            max_queue_size=4,
            max_tracked_tasks=8,
            max_terminal_history=0,
            history_keep_terminal=0,
            history_store=history,
        )
        new_grant = manager2.issue_task_authorization(AUTH, name="fresh-core")
        fresh_managed_service = self._service(
            "fresh-managed.sock",
            runtime2,
            manager2,
            CoreHostBinding("managed-scope", new_grant),
        )
        fresh_managed_core = self._core_binding(fresh_managed_service)
        fresh_raw_service = self._service(
            "fresh-raw.sock",
            runtime2,
            manager2,
            CoreHostBinding("managed-scope", AUTH),
        )
        fresh_raw_core = self._core_binding(fresh_raw_service)
        self.assertEqual(
            fresh_managed_core.query_task("managed-op", "call-1")["result"][
                "state"
            ],
            "not_found",
        )
        self.assertEqual(
            fresh_raw_core.query_task("managed-op", "call-1")["result"][
                "state"
            ],
            "not_found",
        )
        cross_submit = fresh_managed_core.submit_task(
            "managed-op", "call-1", TOOL_ID, {"value": 3}
        )
        self.assertEqual(
            cross_submit["result"]["code"], "REQUEST_CONFLICT"
        )
        fresh_raw_submit = fresh_raw_core.submit_task(
            "managed-op", "call-1", TOOL_ID, {"value": 3}
        )
        self.assertEqual(
            fresh_raw_submit["result"]["code"], "PERMISSION_DENIED"
        )
        self.assertEqual(fresh_calls, [])

        # Cold storage corruption maps to Core storage_error without handler
        # execution or tool identity leakage.
        raw = sqlite3.connect(history.path)
        try:
            raw.execute("CREATE TABLE bad_core (x INTEGER)")
            raw.commit()
        finally:
            raw.close()
        corrupt_q = fresh_raw_core.query_task("managed-op", "call-1")
        self.assertEqual(
            (
                corrupt_q["result"]["state"],
                corrupt_q["result"]["code"],
                corrupt_q["result"]["evidence"],
                corrupt_q["result"]["tool_id"],
            ),
            ("storage_error", "STORE_UNTRUSTED", "none", None),
        )
        corrupt_submit = fresh_raw_core.submit_task(
            "managed-op", "call-new", TOOL_ID, {"value": 77}
        )
        self.assertFalse(corrupt_submit["result"]["accepted"])
        self.assertEqual(corrupt_submit["result"]["state"], "storage_error")
        self.assertEqual(fresh_calls, [])


    def test_core_ipc_full_capacity_persistent_replay_and_mismatch_fail_closed(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        def fingerprint(value: int) -> str:
            return hashlib.sha256(
                json.dumps(
                    {"value": value},
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()

        scope = "core-full-scope"
        old_op, old_call = "op-old", "call-old"
        old_rid = derive_core_request_id(scope, old_op, old_call)
        mismatch_op, mismatch_call = "op-mismatch", "call-mismatch"
        mismatch_rid = derive_core_request_id(
            scope, mismatch_op, mismatch_call
        )
        new_op, new_call = "op-new", "call-new"
        new_rid = derive_core_request_id(scope, new_op, new_call)

        store = SqliteStore(
            str(self.tmp / "core-full-store.sqlite3"),
            page_size=1024,
            max_pages=16,
            insert_headroom_pages=1,
            journal_reserve_pages=2,
            busy_timeout_s=0.2,
        )
        store.claim(old_rid, TOOL_ID, fingerprint(1))
        store.finish_terminal(
            old_rid, TOOL_ID, fingerprint(1), "OK"
        )
        store.claim(mismatch_rid, TOOL_ID, fingerprint(5))
        store.finish_terminal(
            mismatch_rid, TOOL_ID, fingerprint(5), "OK"
        )
        filler = 0
        while store.can_accept_new() and filler < 1000:
            rid = f"core-sql-fill-{filler}"
            fp = hashlib.sha256(rid.encode()).hexdigest()
            try:
                store.claim(rid, TOOL_ID, fp)
                store.finish_terminal(rid, TOOL_ID, fp, "OK")
            except StoreCapacityError:
                break
            filler += 1
        self.assertFalse(store.can_accept_new())

        history = self._history_store(
            "core-full-history.sqlite3",
            max_pages=12,
            insert_headroom_pages=1,
        )
        mismatch_cold = replace(
            self._manager_record(mismatch_rid, value=5),
            receipt_code="TOOL_FAILED",
        )
        self.assertEqual(
            history.insert(mismatch_cold), "inserted"
        )
        for i in range(5000):
            rid = f"core-hist-fill-{i}"
            record = replace(
                self._manager_record(rid, value=7000 + i),
                completed_seq=1000 + i,
            )
            try:
                history.insert(record)
            except StoreCapacityError:
                break
        self.assertFalse(history.stats()["can_accept_new"])

        runtime = self._runtime(
            handler, history_store=history, store=store
        )
        manager = self._manager(
            runtime,
            max_concurrency=1,
            max_queue_size=4,
            max_tracked_tasks=8,
            max_terminal_history=0,
            history_keep_terminal=0,
            history_store=history,
        )
        service = self._service(
            "corefull.sock",
            runtime,
            manager,
            CoreHostBinding(scope, AUTH),
        )
        core = self._core_binding(service)
        submitted = core.submit_task(
            old_op, old_call, TOOL_ID, {"value": 1}
        )
        self.assertTrue(submitted["result"]["accepted"])
        deadline = time.monotonic() + 3.0
        old_view: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            old_view = core.query_task(old_op, old_call)
            if old_view["result"]["state"] == "terminal":
                break
            time.sleep(0.01)
        assert old_view is not None
        self.assertEqual(
            (
                old_view["result"]["state"],
                old_view["result"]["code"],
                old_view["result"]["receipt"]["status"],
                old_view["result"]["receipt"]["result"],
            ),
            ("terminal", "OK", "terminal_summary", None),
        )
        self.assertEqual(calls, [])

        mismatch_view = core.query_task(
            mismatch_op, mismatch_call
        )
        self.assertEqual(
            (
                mismatch_view["result"]["state"],
                mismatch_view["result"]["code"],
                mismatch_view["result"]["evidence"],
            ),
            ("storage_error", "STORE_UNTRUSTED", "none"),
        )
        self.assertEqual(calls, [])

        new_submit = core.submit_task(
            new_op, new_call, TOOL_ID, {"value": 99}
        )
        self.assertFalse(new_submit["result"]["accepted"])
        self.assertEqual(
            new_submit["result"]["code"], "CAPACITY_EXCEEDED"
        )
        self.assertEqual(calls, [])

        # Raising both quotas permits the new Core identity once.
        store.set_limits(max_pages=64)
        history.set_limits(max_pages=64)
        self.assertTrue(history.stats()["can_accept_new"])
        recovered_submit = core.submit_task(
            new_op, new_call, TOOL_ID, {"value": 99}
        )
        self.assertTrue(recovered_submit["result"]["accepted"])
        deadline = time.monotonic() + 3.0
        recovered: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            recovered = core.query_task(new_op, new_call)
            if recovered["result"]["state"] in (
                "terminal",
                "unknown",
            ):
                break
            time.sleep(0.01)
        assert recovered is not None
        self.assertEqual(
            recovered["result"]["code"], "OK"
        )
        self.assertEqual(calls, [99])


class RetentionTierCliTests(_ColdBase):
    @staticmethod
    def _value_fingerprint(value: int) -> str:
        return hashlib.sha256(
            json.dumps(
                {"value": value},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()

    def test_runtime_direct_cold_full_blocks_new_before_handler_and_recovers(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        history = self._history_store(
            "direct-full.sqlite3",
            max_pages=12,
            insert_headroom_pages=1,
        )
        inserted: list[tuple[str, int]] = []
        for i in range(100):
            rid = f"direct-old-{i}"
            record = replace(
                self._manager_record(rid, value=i),
                completed_seq=i,
            )
            try:
                history.insert(record)
            except StoreCapacityError:
                break
            inserted.append((rid, i))
        self.assertGreater(len(inserted), 0)
        self.assertFalse(history.stats()["can_accept_new"])

        runtime = self._runtime(handler, history_store=history)
        new_receipt = runtime.invoke(
            ToolRequest("direct-new-full", TOOL_ID, {"value": 999}),
            AUTH,
        )
        self.assertEqual(
            (new_receipt.status, new_receipt.code),
            ("storage_error", "STORAGE_CAPACITY"),
        )
        self.assertEqual(calls, [])
        self.assertIsNone(
            history.lookup_record("direct-new-full")
        )
        self.assertEqual(
            runtime.retention_stats()["cached_requests"], 0
        )

        old_rid, old_value = inserted[0]
        q = runtime.query_receipt(old_rid, TOOL_ID, AUTH)
        self.assertEqual(
            (q.state, q.status, q.code, q.result_available),
            ("terminal", "ok", "OK", False),
        )
        dup = runtime.invoke(
            ToolRequest(old_rid, TOOL_ID, {"value": old_value}),
            AUTH,
        )
        self.assertEqual(
            (dup.status, dup.code, dup.result),
            ("terminal_summary", "OK", None),
        )
        conflict = runtime.invoke(
            ToolRequest(old_rid, TOOL_ID, {"value": old_value + 1000}),
            AUTH,
        )
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, [])

        # Restart: existing cold identities replay even while full; a new
        # identity fails closed before the handler.
        runtime2 = self._runtime(
            handler,
            history_store=history,
            plugin_id="direct-full-restart",
        )
        self.assertEqual(
            runtime2.query_receipt(old_rid, TOOL_ID, AUTH).code,
            "OK",
        )
        dup2 = runtime2.invoke(
            ToolRequest(old_rid, TOOL_ID, {"value": old_value}),
            AUTH,
        )
        self.assertEqual(
            (dup2.status, dup2.code), ("terminal_summary", "OK")
        )
        full2 = runtime2.invoke(
            ToolRequest("direct-new-full-2", TOOL_ID, {"value": 1000}),
            AUTH,
        )
        self.assertEqual(
            (full2.status, full2.code),
            ("storage_error", "STORAGE_CAPACITY"),
        )
        self.assertEqual(calls, [])

        maintenance = history.maintenance(vacuum=True)
        self.assertTrue(maintenance["rows_preserved"])
        if not history.stats()["can_accept_new"]:
            history.set_limits(max_pages=64)
        self.assertTrue(history.stats()["can_accept_new"])
        recovered = runtime2.invoke(
            ToolRequest("direct-recovered", TOOL_ID, {"value": 1001}),
            AUTH,
        )
        self.assertEqual(
            (recovered.status, recovered.code),
            ("ok", "OK"),
        )
        self.assertEqual(recovered.result, {"value": 1001})
        self.assertEqual(calls, [1001])

    def test_queued_worker_capacity_check_and_cancel_priority(self) -> None:
        target_calls: list[int] = []
        blocker_started = threading.Event()
        blocker_release = threading.Event()

        def blocker(arguments: dict[str, Any], context: Any) -> Any:
            blocker_started.set()
            blocker_release.wait(4.0)
            return {"value": int(arguments["value"])}

        def target(arguments: dict[str, Any], context: Any) -> Any:
            target_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        history = self._history_store(
            "queue-cap.sqlite3",
            max_pages=12,
            insert_headroom_pages=1,
        )
        runtime = ToolRuntime(history_store=history)
        start_plugin(
            runtime,
            PluginSpec(
                "queue-cap-plugin",
                (
                    ToolSpec(
                        "tier.block",
                        "Hold worker.",
                        {"value": ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        blocker,
                        default_timeout_s=5.0,
                    ),
                    ToolSpec(
                        TOOL_ID,
                        "Target.",
                        {
                            "value": ParamSpec("integer"),
                            "note": ParamSpec("string", required=False),
                        },
                        frozenset({PERMISSION}),
                        target,
                        default_timeout_s=3.0,
                    ),
                ),
            ),
        )
        manager = self._manager(
            runtime,
            max_concurrency=1,
            max_queue_size=4,
            max_tracked_tasks=8,
            max_terminal_history=0,
            history_keep_terminal=0,
        )
        self.assertTrue(
            manager.submit_task(
                ToolRequest("q-block", "tier.block", {"value": 1}),
                AUTH,
            ).accepted
        )
        self.assertTrue(blocker_started.wait(2.0))
        self.assertTrue(
            manager.submit_task(
                ToolRequest("q-target", TOOL_ID, {"value": 2}),
                AUTH,
            ).accepted
        )
        self.assertTrue(
            manager.submit_task(
                ToolRequest("q-cancel", TOOL_ID, {"value": 3}),
                AUTH,
            ).accepted
        )
        cancelled = manager.cancel_task(
            "q-cancel", TOOL_ID, AUTH
        )
        self.assertEqual(
            (cancelled.state, cancelled.status, cancelled.code),
            ("terminal", "terminal_summary", "CANCELLED"),
        )
        self.assertEqual(target_calls, [])

        for i in range(5000):
            rid = f"queue-fill-{i}"
            record = replace(
                self._manager_record(rid, value=5000 + i),
                completed_seq=2000 + i,
            )
            try:
                history.insert(record)
            except StoreCapacityError:
                break
        self.assertFalse(history.stats()["can_accept_new"])
        blocker_release.set()
        blocker_done = manager.wait_task(
            "q-block", "tier.block", AUTH, timeout_s=3.0
        )
        self.assertEqual(blocker_done.code, "OK")
        done = manager.wait_task(
            "q-target", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual(
            (done.status, done.code),
            ("storage_error", "STORAGE_CAPACITY"),
        )
        self.assertEqual(target_calls, [])
        self.assertIsNone(history.lookup_record("q-target"))

    def test_full_cold_and_sqlite_replay_old_identities_without_execution(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        def fingerprint(value: int) -> str:
            return self._value_fingerprint(value)

        store = SqliteStore(
            str(self.tmp / "replay-store.sqlite3"),
            page_size=1024,
            max_pages=16,
            insert_headroom_pages=2,
            journal_reserve_pages=2,
            busy_timeout_s=0.2,
        )
        store.claim("old-terminal", TOOL_ID, fingerprint(1))
        store.finish_terminal(
            "old-terminal", TOOL_ID, fingerprint(1), "OK"
        )
        store.claim("old-unknown", TOOL_ID, fingerprint(2))
        store.claim(
            "old-managed",
            TOOL_ID,
            fingerprint(3),
            ownership="managed",
        )
        store.finish_terminal(
            "old-managed",
            TOOL_ID,
            fingerprint(3),
            "OK",
            ownership="managed",
        )
        store.claim("old-mismatch", TOOL_ID, fingerprint(4))
        store.finish_terminal(
            "old-mismatch", TOOL_ID, fingerprint(4), "OK"
        )
        filler = 0
        while store.can_accept_new() and filler < 500:
            rid = f"sql-fill-{filler}"
            fp = fingerprint(5000 + filler)
            try:
                store.claim(rid, TOOL_ID, fp)
                store.finish_terminal(rid, TOOL_ID, fp, "OK")
            except StoreCapacityError:
                break
            filler += 1
        self.assertGreater(filler, 0)
        self.assertFalse(store.can_accept_new())

        history = self._history_store(
            "replay-history.sqlite3",
            max_pages=10,
            insert_headroom_pages=1,
        )
        for i in range(1000):
            rid = f"hist-fill-{i}"
            record = replace(
                self._manager_record(rid, value=9000 + i),
                completed_seq=3000 + i,
            )
            try:
                history.insert(record)
            except StoreCapacityError:
                break
        self.assertFalse(history.stats()["can_accept_new"])

        runtime = self._runtime(
            handler,
            history_store=history,
            store=store,
        )
        manager = self._manager(
            runtime,
            max_concurrency=1,
            max_queue_size=8,
            max_tracked_tasks=16,
            max_terminal_history=0,
            history_keep_terminal=0,
        )
        # Existing SQLite terminal replay despite both stores being full.
        submitted = manager.submit_task(
            ToolRequest(
                "old-terminal", TOOL_ID, {"value": 1}
            ),
            AUTH,
        )
        self.assertTrue(submitted.accepted)
        done = manager.wait_task(
            "old-terminal", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        self.assertIsNone(done.receipt.result if done.receipt else None)
        self.assertEqual(calls, [])

        # Existing SQLite claimed/Unknown replays Unknown without execution.
        submitted = manager.submit_task(
            ToolRequest("old-unknown", TOOL_ID, {"value": 2}),
            AUTH,
        )
        self.assertTrue(submitted.accepted)
        done = manager.wait_task(
            "old-unknown", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual(done.code, "OUTCOME_UNKNOWN")
        self.assertEqual(calls, [])

        # Different arguments conflict without execution.
        submitted = manager.submit_task(
            ToolRequest(
                "old-mismatch", TOOL_ID, {"value": 999}
            ),
            AUTH,
        )
        self.assertTrue(submitted.accepted)
        done = manager.wait_task(
            "old-mismatch", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual(done.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, [])

        # A managed SQLite identity is protected from raw replay.
        submitted = manager.submit_task(
            ToolRequest("old-managed", TOOL_ID, {"value": 3}),
            AUTH,
        )
        self.assertTrue(submitted.accepted)
        done = manager.wait_task(
            "old-managed", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual(done.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, [])

        # A genuinely new identity is still rejected while both are full.
        new = manager.submit_task(
            ToolRequest("new-both-full", TOOL_ID, {"value": 77}),
            AUTH,
        )
        self.assertFalse(new.accepted)
        self.assertEqual(new.code, "CAPACITY_EXCEEDED")
        self.assertEqual(calls, [])

        # Restart with SQLite room but cold still full: old persistent
        # identities replay; new identity rejects on history capacity.
        store.set_limits(max_pages=64)
        runtime2 = self._runtime(
            handler,
            history_store=history,
            store=store,
            plugin_id="replay-restart",
        )
        manager2 = self._manager(
            runtime2,
            max_concurrency=1,
            max_queue_size=8,
            max_tracked_tasks=16,
            max_terminal_history=0,
            history_keep_terminal=0,
        )
        old_again = manager2.submit_task(
            ToolRequest(
                "old-terminal", TOOL_ID, {"value": 1}
            ),
            AUTH,
        )
        self.assertTrue(old_again.accepted)
        old_done = manager2.wait_task(
            "old-terminal", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual(old_done.code, "OK")
        self.assertEqual(calls, [])
        cold_full = manager2.submit_task(
            ToolRequest("new-cold-full", TOOL_ID, {"value": 78}),
            AUTH,
        )
        self.assertFalse(cold_full.accepted)
        self.assertEqual(cold_full.code, "CAPACITY_EXCEEDED")
        self.assertIn("history", cold_full.message.lower())
        self.assertEqual(calls, [])

        # Recovering cold capacity allows a new identity to execute once.
        history.set_limits(max_pages=64)
        self.assertTrue(history.stats()["can_accept_new"])
        recovered = manager2.submit_task(
            ToolRequest("new-recovered", TOOL_ID, {"value": 79}),
            AUTH,
        )
        self.assertTrue(recovered.accepted)
        recovered_done = manager2.wait_task(
            "new-recovered", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual(recovered_done.code, "OK")
        self.assertEqual(calls, [79])

    def test_cross_store_consistency_rejects_mismatches_and_preserves_managed(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        def fingerprint(value: int) -> str:
            return self._value_fingerprint(value)

        store = SqliteStore(
            str(self.tmp / "consistency-store.sqlite3"),
            busy_timeout_s=0.2,
        )
        history = self._history_store(
            "consistency-history.sqlite3", max_pages=256
        )
        runtime = self._runtime(
            handler, history_store=history, store=store
        )
        manager = self._manager(
            runtime,
            max_concurrency=1,
            max_queue_size=4,
            max_tracked_tasks=16,
            max_terminal_history=1,
            history_keep_terminal=1,
        )

        def cold_record(
            rid: str,
            value: int,
            *,
            status: str = "terminal_summary",
            code: str = "OK",
            ownership: str = "unmanaged",
        ) -> ColdHistoryRecord:
            base = self._manager_record(
                rid, value=value, ownership=ownership
            )
            return replace(
                base,
                receipt_status=status,
                receipt_code=code,
            )

        # SQLite claimed/Unknown + cold terminal summary is inconsistent.
        store.claim("x-claimed", TOOL_ID, fingerprint(2))
        self.assertEqual(
            history.insert(cold_record("x-claimed", 2)), "inserted"
        )
        q = runtime.query_receipt("x-claimed", TOOL_ID, AUTH)
        self.assertEqual(
            (q.state, q.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        mq = manager.query_task("x-claimed", TOOL_ID, AUTH)
        self.assertEqual(
            (mq.state, mq.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        inv = runtime.invoke(
            ToolRequest("x-claimed", TOOL_ID, {"value": 2}),
            AUTH,
        )
        self.assertEqual(
            (inv.status, inv.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        sub = manager.submit_task(
            ToolRequest("x-claimed", TOOL_ID, {"value": 2}),
            AUTH,
        )
        self.assertFalse(sub.accepted)
        self.assertEqual(
            (sub.state, sub.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        self.assertEqual(calls, [])

        # SQLite terminal OK + cold terminal different outcome.
        store.claim("x-outcome", TOOL_ID, fingerprint(3))
        store.finish_terminal(
            "x-outcome", TOOL_ID, fingerprint(3), "OK"
        )
        history.insert(
            cold_record("x-outcome", 3, code="TOOL_FAILED")
        )
        self.assertEqual(
            runtime.query_receipt("x-outcome", TOOL_ID, AUTH).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(
            manager.query_task("x-outcome", TOOL_ID, AUTH).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(
            runtime.invoke(
                ToolRequest("x-outcome", TOOL_ID, {"value": 3}),
                AUTH,
            ).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(calls, [])

        # SQLite fingerprint A + cold fingerprint B.
        store.claim("x-fp", TOOL_ID, fingerprint(4))
        store.finish_terminal(
            "x-fp", TOOL_ID, fingerprint(4), "OK"
        )
        history.insert(cold_record("x-fp", 5))
        self.assertEqual(
            runtime.query_receipt("x-fp", TOOL_ID, AUTH).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(
            runtime.invoke(
                ToolRequest("x-fp", TOOL_ID, {"value": 5}),
                AUTH,
            ).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(
            manager.query_task("x-fp", TOOL_ID, AUTH).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(
            manager.submit_task(
                ToolRequest("x-fp", TOOL_ID, {"value": 5}),
                AUTH,
            ).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(calls, [])

        # SQLite managed identity cannot be shadowed by an unmanaged cold row.
        store.claim(
            "x-managed-shadow",
            TOOL_ID,
            fingerprint(6),
            ownership="managed",
        )
        store.finish_terminal(
            "x-managed-shadow",
            TOOL_ID,
            fingerprint(6),
            "OK",
            ownership="managed",
        )
        history.insert(cold_record("x-managed-shadow", 6))
        rq = runtime.query_receipt(
            "x-managed-shadow", TOOL_ID, AUTH
        )
        self.assertEqual(
            (rq.state, rq.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        ri = runtime.invoke(
            ToolRequest(
                "x-managed-shadow", TOOL_ID, {"value": 6}
            ),
            AUTH,
        )
        self.assertEqual(
            (ri.status, ri.code), ("conflict", "REQUEST_CONFLICT")
        )
        mq = manager.query_task(
            "x-managed-shadow", TOOL_ID, AUTH
        )
        self.assertEqual(
            (mq.state, mq.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        ms = manager.submit_task(
            ToolRequest(
                "x-managed-shadow", TOOL_ID, {"value": 6}
            ),
            AUTH,
        )
        self.assertFalse(ms.accepted)
        self.assertEqual(
            (ms.state, ms.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        self.assertEqual(calls, [])

        # Legitimate both-store managed evidence is consistent and readable
        # only by the owning manager + matching grant; a later mismatch fails.
        grant = manager.issue_task_authorization(
            AUTH, name="both-store-managed"
        )
        self.assertTrue(
            manager.submit_task(
                ToolRequest(
                    "x-managed-legit",
                    TOOL_ID,
                    {"value": 7},
                ),
                grant,
            ).accepted
        )
        legit_done = manager.wait_task(
            "x-managed-legit", TOOL_ID, grant, timeout_s=3.0
        )
        self.assertEqual(legit_done.code, "OK")
        self.assertEqual(calls, [7])
        manager.spill_history(keep_terminal=0)
        legit_cold = history.lookup_record("x-managed-legit")
        self.assertIsNotNone(legit_cold)
        self.assertEqual(legit_cold.ownership, "managed")
        legit_q = manager.query_task(
            "x-managed-legit", TOOL_ID, grant
        )
        self.assertEqual(
            (
                legit_q.state,
                legit_q.code,
                legit_q.cold_history,
            ),
            ("terminal", "OK", True),
        )
        self.assertEqual(
            manager.query_task(
                "x-managed-legit", TOOL_ID, AUTH
            ).code,
            "PERMISSION_DENIED",
        )
        self.assertEqual(
            runtime.query_receipt(
                "x-managed-legit", TOOL_ID, AUTH
            ).state,
            "not_found",
        )
        self.assertEqual(
            runtime.invoke(
                ToolRequest(
                    "x-managed-legit",
                    TOOL_ID,
                    {"value": 7},
                ),
                AUTH,
            ).code,
            "REQUEST_CONFLICT",
        )

        fresh_runtime = self._runtime(
            handler,
            history_store=history,
            store=store,
            plugin_id="consistency-fresh",
        )
        fresh_manager = self._manager(
            fresh_runtime,
            max_concurrency=1,
            max_queue_size=4,
            max_tracked_tasks=8,
            history_keep_terminal=0,
            history_store=history,
        )
        self.assertIsNone(
            fresh_manager.task_tool_id("x-managed-legit")
        )
        new_grant = fresh_manager.issue_task_authorization(
            AUTH, name="fresh-managed"
        )
        self.assertEqual(
            fresh_manager.query_task(
                "x-managed-legit", TOOL_ID, new_grant
            ).state,
            "not_found",
        )
        self.assertEqual(
            fresh_manager.query_task(
                "x-managed-legit", TOOL_ID, AUTH
            ).state,
            "not_found",
        )

        raw = sqlite3.connect(str(self.tmp / "consistency-store.sqlite3"))
        try:
            raw.execute(
                "UPDATE tool_requests SET outcome_code = 'TOOL_FAILED' "
                "WHERE request_id = ?",
                ("x-managed-legit",),
            )
            raw.commit()
        finally:
            raw.close()
        mismatch_q = manager.query_task(
            "x-managed-legit", TOOL_ID, grant
        )
        self.assertEqual(
            (mismatch_q.state, mismatch_q.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        self.assertEqual(calls, [7])

    def test_spill_consistency_keeps_hot_when_sqlite_row_mismatches(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        store = SqliteStore(
            str(self.tmp / "spill-consistency-store.sqlite3"),
            busy_timeout_s=0.2,
        )
        history = self._history_store(
            "spill-consistency-history.sqlite3", max_pages=64
        )
        runtime = self._runtime(
            handler, history_store=history, store=store
        )
        manager = self._manager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            max_tracked_tasks=4,
            history_keep_terminal=1,
        )
        rid = "spill-mismatch"
        self.assertTrue(
            manager.submit_task(
                ToolRequest(rid, TOOL_ID, {"value": 8}), AUTH
            ).accepted
        )
        done = manager.wait_task(rid, TOOL_ID, AUTH, timeout_s=3.0)
        self.assertEqual(done.code, "OK")
        raw = sqlite3.connect(
            str(self.tmp / "spill-consistency-store.sqlite3")
        )
        try:
            raw.execute(
                "UPDATE tool_requests SET outcome_code = 'TOOL_FAILED' "
                "WHERE request_id = ?",
                (rid,),
            )
            raw.commit()
        finally:
            raw.close()
        spilled = manager.spill_history(keep_terminal=0)
        self.assertGreaterEqual(spilled["skipped"], 1)
        self.assertIsNone(history.lookup_record(rid))
        hot = manager.query_task(rid, TOOL_ID, AUTH)
        self.assertFalse(hot.cold_history)
        self.assertEqual(hot.code, "OK")
        self.assertEqual(calls, [8])

    def test_runtime_historical_permission_downgrade_blocks_manager_cold_access(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        history = self._history_store(
            "historical-perm.sqlite3", max_pages=64
        )
        runtime = self._runtime(handler, history_store=history)
        manager = self._manager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            max_tracked_tasks=4,
            history_keep_terminal=0,
        )
        rid = "historic-req"
        self.assertTrue(
            manager.submit_task(
                ToolRequest(rid, TOOL_ID, {"value": 1}), AUTH
            ).accepted
        )
        done = manager.wait_task(rid, TOOL_ID, AUTH, timeout_s=3.0)
        self.assertEqual(done.code, "OK")
        manager.spill_history(keep_terminal=0)
        self.assertEqual(calls, [1])
        self.assertEqual(
            history.lookup_record(rid).required_permissions,
            frozenset({PERMISSION}),
        )

        weak_auth = Authorization.of("tier.weak")
        both_auth = Authorization.of("tier.weak", PERMISSION)
        weak_calls: list[int] = []

        def weak_handler(arguments: dict[str, Any], context: Any) -> Any:
            weak_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        weak_runtime = self._runtime(
            weak_handler,
            history_store=history,
            permission="tier.weak",
            plugin_id="weak-plugin",
        )
        denied_q = weak_runtime.query_receipt(
            rid, TOOL_ID, weak_auth
        )
        self.assertEqual(
            (denied_q.state, denied_q.code),
            ("denied", "PERMISSION_DENIED"),
        )
        denied_i = weak_runtime.invoke(
            ToolRequest(rid, TOOL_ID, {"value": 1}),
            weak_auth,
        )
        self.assertEqual(
            (denied_i.status, denied_i.code),
            ("denied", "PERMISSION_DENIED"),
        )
        self.assertEqual(
            weak_runtime.query_receipt(rid, TOOL_ID, both_auth).code,
            "OK",
        )
        dup = weak_runtime.invoke(
            ToolRequest(rid, TOOL_ID, {"value": 1}),
            both_auth,
        )
        self.assertEqual(
            (dup.status, dup.code), ("terminal_summary", "OK")
        )

        weak_manager = self._manager(
            weak_runtime,
            max_concurrency=1,
            max_queue_size=2,
            max_tracked_tasks=4,
        )
        mdenied = weak_manager.query_task(rid, TOOL_ID, weak_auth)
        self.assertEqual(
            (mdenied.state, mdenied.code),
            ("denied", "PERMISSION_DENIED"),
        )
        mok = weak_manager.query_task(rid, TOOL_ID, both_auth)
        self.assertEqual(
            (mok.state, mok.code, mok.cold_history),
            ("terminal", "OK", True),
        )
        sub_denied = weak_manager.submit_task(
            ToolRequest(rid, TOOL_ID, {"value": 1}),
            weak_auth,
        )
        self.assertFalse(sub_denied.accepted)
        self.assertEqual(sub_denied.code, "PERMISSION_DENIED")
        sub_dup = weak_manager.submit_task(
            ToolRequest(rid, TOOL_ID, {"value": 1}),
            both_auth,
        )
        self.assertTrue(sub_dup.accepted and sub_dup.duplicate)
        self.assertEqual(sub_dup.code, "OK")
        self.assertEqual(weak_calls, [])

    def test_cold_auth_strict_types_tool_leak_and_task_tool_id_hiding(self) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        class FakeAllows:
            def allows(self, permissions: Any) -> bool:
                return True

        history = self._history_store(
            "auth-strict.sqlite3", max_pages=128
        )
        runtime = self._runtime(handler, history_store=history)
        manager = self._manager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            max_tracked_tasks=4,
            history_keep_terminal=0,
        )
        grant = manager.issue_task_authorization(
            AUTH, name="auth-strict-grant"
        )
        managed_rid = "auth-managed"
        self.assertTrue(
            manager.submit_task(
                ToolRequest(
                    managed_rid, TOOL_ID, {"value": 1}
                ),
                grant,
            ).accepted
        )
        done = manager.wait_task(
            managed_rid, TOOL_ID, grant, timeout_s=3.0
        )
        self.assertEqual(done.code, "OK")
        manager.spill_history(keep_terminal=0)
        self.assertEqual(
            manager.task_tool_id(managed_rid), TOOL_ID
        )
        raw_rid = "auth-raw"
        self.assertEqual(
            history.insert(
                self._manager_record(raw_rid, value=2)
            ),
            "inserted",
        )

        fresh_calls: list[int] = []

        def fresh_handler(arguments: dict[str, Any], context: Any) -> Any:
            fresh_calls.append(int(arguments["value"]))
            return {"value": int(arguments["value"])}

        fresh_runtime = self._runtime(
            fresh_handler,
            history_store=history,
            plugin_id="auth-strict-fresh",
        )
        fresh_manager = self._manager(
            fresh_runtime,
            max_concurrency=1,
            max_queue_size=2,
            max_tracked_tasks=4,
            history_keep_terminal=0,
            history_store=history,
        )
        self.assertIsNone(fresh_manager.task_tool_id(managed_rid))
        new_grant = fresh_manager.issue_task_authorization(
            AUTH, name="auth-strict-new-grant"
        )

        # Managed cold row is uniformly hidden across wrong/correct tools
        # and never crashes on None/fake authorization objects.
        for auth in (None, FakeAllows()):
            for tool_id in (TOOL_ID, "tier.other"):
                result = fresh_manager.query_task(
                    managed_rid, tool_id, auth
                )
                self.assertEqual(
                    (result.state, result.code),
                    ("denied", "PERMISSION_DENIED"),
                )
                submitted = fresh_manager.submit_task(
                    ToolRequest(managed_rid, tool_id, {"value": 1}),
                    auth,
                )
                self.assertFalse(submitted.accepted)
                self.assertEqual(
                    submitted.code, "PERMISSION_DENIED"
                )
        raw_correct = fresh_manager.query_task(
            managed_rid, TOOL_ID, AUTH
        )
        raw_wrong = fresh_manager.query_task(
            managed_rid, "tier.other", AUTH
        )
        self.assertEqual(
            (raw_correct.state, raw_correct.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        self.assertEqual(
            (raw_wrong.state, raw_wrong.code),
            ("not_found", "REQUEST_NOT_FOUND"),
        )
        for tool_id in (TOOL_ID, "tier.other"):
            self.assertEqual(
                fresh_manager.query_task(
                    managed_rid, tool_id, new_grant
                ).state,
                "not_found",
            )
            self.assertEqual(
                fresh_manager.query_task(
                    managed_rid, tool_id, grant
                ).code,
                "PERMISSION_DENIED",
            )
            self.assertEqual(
                fresh_manager.submit_task(
                    ToolRequest(
                        managed_rid, tool_id, {"value": 1}
                    ),
                    new_grant,
                ).code,
                "REQUEST_CONFLICT",
            )
            self.assertEqual(
                fresh_manager.submit_task(
                    ToolRequest(
                        managed_rid, tool_id, {"value": 1}
                    ),
                    AUTH,
                ).code,
                "PERMISSION_DENIED",
            )

        # Unmanaged cold rows deny uniformly for insufficient permission
        # regardless of whether the tool id matches.
        empty = Authorization()
        for tool_id in (TOOL_ID, "tier.other"):
            result = fresh_manager.query_task(
                raw_rid, tool_id, empty
            )
            self.assertEqual(
                (result.state, result.code),
                ("denied", "PERMISSION_DENIED"),
            )
            result = fresh_manager.query_task(
                raw_rid, tool_id, None
            )
            self.assertEqual(
                (result.state, result.code),
                ("denied", "PERMISSION_DENIED"),
            )
            result = fresh_manager.query_task(
                raw_rid, tool_id, FakeAllows()
            )
            self.assertEqual(
                (result.state, result.code),
                ("denied", "PERMISSION_DENIED"),
            )
        self.assertEqual(
            fresh_manager.query_task(
                raw_rid, TOOL_ID, AUTH
            ).code,
            "OK",
        )
        self.assertEqual(
            fresh_manager.query_task(
                raw_rid, "tier.other", AUTH
            ).state,
            "not_found",
        )
        self.assertEqual(
            fresh_manager.submit_task(
                ToolRequest(raw_rid, TOOL_ID, {"value": 2}),
                None,
            ).code,
            "PERMISSION_DENIED",
        )
        self.assertEqual(
            fresh_manager.submit_task(
                ToolRequest(raw_rid, TOOL_ID, {"value": 2}),
                FakeAllows(),
            ).code,
            "PERMISSION_DENIED",
        )
        dup = fresh_manager.submit_task(
            ToolRequest(raw_rid, TOOL_ID, {"value": 2}),
            AUTH,
        )
        self.assertTrue(dup.accepted and dup.duplicate)
        self.assertEqual(dup.code, "OK")
        self.assertEqual(fresh_calls, [])
        self.assertEqual(calls, [1])

    def test_specialized_acceptance_cli_passes_with_json_evidence(self) -> None:
        output = self.tmp / "retention-tier-evidence.json"
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = str(ROOT_DIR)
        env["TMPDIR"] = str(self.tmp)
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error::ResourceWarning",
                str(ROOT_DIR / "retention_tier_acceptance.py"),
                "--output",
                str(output),
                "--rounds",
                "4",
                "--tasks-per-round",
                "2",
                "--hot-limit",
                "4",
                "--hot-keep",
                "1",
            ],
            cwd=str(ROOT_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(
            result.returncode,
            0,
            f"stdout={result.stdout}\nstderr={result.stderr}",
        )
        evidence = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(evidence["status"], "passed")
        self.assertIsNone(evidence["judgment"]["failure"])
        self.assertGreater(evidence["checks_passed"], 100)
        phases = evidence["phases"]
        tiering = phases["tiering"]
        self.assertLessEqual(tiering["hot_peak_tracked"], 4)
        self.assertGreater(tiering["cold_history_rows"], 0)
        self.assertGreater(tiering["cold_spilled_tasks_total"], 0)
        self.assertEqual(
            tiering["handler_executions"],
            tiering["expected_handler_executions"],
        )
        cold_capacity = phases["cold_capacity_recovery"]
        self.assertEqual(
            cold_capacity["rejection_code"], "CAPACITY_EXCEEDED"
        )
        self.assertTrue(
            cold_capacity["maintenance"]["rows_preserved"]
        )
        self.assertGreater(
            cold_capacity["maintenance"]["reclaimed_pages"], 0
        )
        self.assertTrue(
            cold_capacity["old_duplicate_still_works"]
        )
        self.assertEqual(
            cold_capacity["old_conflict_rejected"],
            "REQUEST_CONFLICT",
        )
        sql_capacity = phases["sqlite_store_capacity_recovery"]
        self.assertEqual(
            sql_capacity["rejection_code"], "CAPACITY_EXCEEDED"
        )
        self.assertTrue(
            sql_capacity["maintenance"]["rows_preserved"]
        )
        self.assertTrue(sql_capacity["old_duplicate"])
        self.assertTrue(evidence["cleanup"]["temp_dir_removed"])
        self.assertEqual(evidence["cleanup"]["errors"], [])
        self.assertEqual(evidence["cleanup"]["lingering_threads"], [])


if __name__ == "__main__":
    unittest.main()
